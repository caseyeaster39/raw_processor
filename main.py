"""RAW Processor: batch-convert camera RAW files to JPG, sorted into monthly folders.

Run with no arguments for the interactive menu, or see `python main.py --help`.
"""
import argparse
import json
import logging
import os
import shutil
import signal
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass, field

import exifread
import rawpy
from PIL import Image

# exifread logs "File format not recognized" for some files; failures are reported in the summary.
logging.getLogger('exifread').setLevel(logging.CRITICAL)

APP_NAME = 'raw_processor'
COMPRESSOR_FOLDER = 'compressor'
MEMORIES_FOLDER = 'memories'
DEFAULT_JOBS = max(1, min(4, os.cpu_count() or 1))  # each worker can use ~0.5 GB for a large RAW

# RAW formats LibRaw (via rawpy) can decode. Matched case-insensitively.
RAW_EXTENSIONS = {
    '.nef', '.nrw',          # Nikon
    '.cr2', '.cr3', '.crw',  # Canon
    '.arw', '.srf', '.sr2',  # Sony
    '.raf',                  # Fujifilm
    '.orf',                  # Olympus / OM System
    '.rw2',                  # Panasonic
    '.pef',                  # Pentax
    '.srw',                  # Samsung
    '.dng',                  # Adobe / many phones and cameras
}
SIDECAR_EXTENSIONS = {'.xmp'}

JPEG_QUALITY = 92
UNDATED_FOLDER = 'undated'

# EXIF tag ids
TAG_ORIENTATION = 0x0112
TAG_EXIF_IFD = 0x8769
TAG_GPS_IFD = 0x8825
TAG_INTEROP_IFD = 0xA005
TAG_MAKER_NOTE = 0x927C
# Descriptive IFD0 tags worth carrying over. Structural tags (strip offsets, sizes,
# compression, ...) describe the RAW file's own layout and must not be copied.
IFD0_TAGS_TO_COPY = {
    0x010E,  # ImageDescription
    0x010F,  # Make
    0x0110,  # Model
    0x0131,  # Software
    0x0132,  # DateTime
    0x013B,  # Artist
    0x8298,  # Copyright
}
MAX_EXIF_BYTES = 65000  # a JPEG APP1 segment holds at most ~64 KiB


class UserError(Exception):
    """A problem the user can fix. Printed as a plain message, without a traceback."""


# --------------------------------------------------------------------------------------
# Saved directories
# --------------------------------------------------------------------------------------

def default_config_path():
    if os.name == 'nt':
        base = os.environ.get('APPDATA') or os.path.expanduser('~')
    else:
        base = os.environ.get('XDG_CONFIG_HOME') or os.path.expanduser('~/.config')
    return os.path.join(base, APP_NAME, 'directories.json')


# Where older versions of this script kept the list (relative to where it was run from).
LEGACY_CONFIG_PATHS = [
    os.path.join(os.getcwd(), 'cache', 'dir_store.json'),
    os.path.join(os.path.dirname(os.path.abspath(__file__)), 'cache', 'dir_store.json'),
]


def _is_valid_directory_map(data):
    return isinstance(data, dict) and all(isinstance(k, str) and isinstance(v, str)
                                          for k, v in data.items())


class DirectoryStore:
    """The saved photo directories: alias -> absolute path, stored as JSON."""

    def __init__(self, path, migrate_legacy=False):
        self.path = path
        self.directories = {}
        if not os.path.exists(path) and migrate_legacy:
            self._migrate_legacy()
        if os.path.exists(path):
            self._load()

    def _load(self):
        try:
            with open(self.path, encoding='utf-8') as fin:
                data = json.load(fin)
        except (ValueError, OSError) as e:
            raise UserError(f"Your saved directories file can't be read:\n  {self.path}\n  ({e})\n"
                            "Fix or delete that file, then run the script again.")
        if not _is_valid_directory_map(data):
            raise UserError(f"Your saved directories file has unexpected contents:\n  {self.path}\n"
                            "It should map names to folder paths. Fix or delete it, then try again.")
        self.directories = data

    def _migrate_legacy(self):
        for legacy in LEGACY_CONFIG_PATHS:
            try:
                with open(legacy, encoding='utf-8') as fin:
                    data = json.load(fin)
            except (OSError, ValueError):
                continue
            if _is_valid_directory_map(data) and data:
                self.directories = data
                self.save()
                print(f"Moved your saved directories from {legacy}\n  to {self.path}\n")
                return

    def save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        temp_path = self.path + '.tmp'
        with open(temp_path, 'w', encoding='utf-8') as fout:
            json.dump(self.directories, fout, indent=2)
        os.replace(temp_path, self.path)  # atomic: a crash never leaves a half-written file

    def add(self, alias, folder):
        self.directories[alias] = folder
        self.save()

    def remove(self, alias):
        del self.directories[alias]
        self.save()


def normalize_folder(text):
    """Turn pasted input into an absolute path: trims spaces and surrounding quotes, expands ~."""
    text = text.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in '"\'':
        text = text[1:-1]
    return os.path.abspath(os.path.expanduser(text))


# --------------------------------------------------------------------------------------
# Finding work
# --------------------------------------------------------------------------------------

def find_compressor_folders(root, warnings):
    """All folders named `compressor` (any letter case) under root. Doesn't follow symlinks,
    skips hidden folders, and records unreadable folders in `warnings` instead of crashing."""
    if os.path.basename(os.path.normpath(root)).lower() == COMPRESSOR_FOLDER:
        return [root]
    found = []

    def on_error(error):
        warnings.append(f"Couldn't read {error.filename}: {error.strerror}")

    for dirpath, dirnames, _ in os.walk(root, onerror=on_error):
        searchable = []
        for name in sorted(dirnames, key=str.lower):
            if name.startswith('.'):
                continue
            if name.lower() == COMPRESSOR_FOLDER:
                found.append(os.path.join(dirpath, name))
            else:
                searchable.append(name)
        dirnames[:] = searchable
    return found


def count_raw_files(folder):
    try:
        return sum(1 for name in os.listdir(folder) if is_raw_file(name))
    except OSError:
        return 0


def discover(targets, warnings):
    """targets: list of (label, path). Returns [(label, [compressor folders with RAW files])].

    A folder reachable from more than one target (the same directory saved twice, or a
    parent and its subfolder both saved) is listed only once, under the first target.
    """
    groups, seen = [], set()
    for label, path in targets:
        if not os.path.isdir(path):
            warnings.append(f"{label}: {path} was not found. Is the drive connected?")
            continue
        folders = []
        for folder in find_compressor_folders(path, warnings):
            key = os.path.normcase(os.path.realpath(folder))
            if key not in seen and count_raw_files(folder):
                seen.add(key)
                folders.append(folder)
        groups.append((label, folders))
    return groups


def is_raw_file(filename):
    return os.path.splitext(filename)[1].lower() in RAW_EXTENSIONS


def read_capture_month(exif_tags):
    """Return 'YYYY-MM' from the RAW's EXIF tags, or None if no usable date is present."""
    for key in ('EXIF DateTimeOriginal', 'Image DateTime'):
        if key not in exif_tags:
            continue
        date_part = str(exif_tags[key]).strip().split(' ')[0]
        pieces = date_part.split(':')
        if len(pieces) < 2 or not (pieces[0].isdigit() and pieces[1].isdigit()):
            continue
        year, month = int(pieces[0]), int(pieces[1])
        if year > 0 and 1 <= month <= 12:
            return f"{year:04d}-{month:02d}"
    return None


def build_jpeg_exif(raw_path, exif_tags):
    """Build EXIF for the output JPG so capture date, camera, lens, exposure and GPS survive.

    Most RAW formats are TIFF-based, so Pillow can read their full EXIF. If it can't
    (e.g. CR3, RAF), fall back to the basic text tags exifread already found.
    Orientation is always reset to normal because rawpy has already rotated the pixels.
    """
    exif = Image.Exif()
    try:
        # Parse the TIFF structure directly rather than via Image.open(), which would
        # reject RAW image data it can't decode even though the tags are readable.
        with open(raw_path, 'rb') as fin:
            src_exif = Image.Exif()
            src_exif.load(fin.read())
        for tag in IFD0_TAGS_TO_COPY:
            if tag in src_exif:
                exif[tag] = src_exif[tag]
        exif_ifd = {tag: value for tag, value in src_exif.get_ifd(TAG_EXIF_IFD).items()
                    if tag not in (TAG_MAKER_NOTE, TAG_INTEROP_IFD)}
        gps_ifd = dict(src_exif.get_ifd(TAG_GPS_IFD))
        if exif_ifd:
            exif.get_ifd(TAG_EXIF_IFD).update(exif_ifd)
        if gps_ifd:
            exif.get_ifd(TAG_GPS_IFD).update(gps_ifd)
        exif[TAG_ORIENTATION] = 1
        if len(exif.tobytes()) <= MAX_EXIF_BYTES:
            return exif
    except Exception:
        pass  # fall through to the basic tags below

    exif = Image.Exif()
    basic_ifd0 = {'Image Make': 0x010F, 'Image Model': 0x0110, 'Image DateTime': 0x0132}
    basic_exif_ifd = {'EXIF DateTimeOriginal': 0x9003, 'EXIF DateTimeDigitized': 0x9004}
    for name, tag in basic_ifd0.items():
        if name in exif_tags:
            exif[tag] = str(exif_tags[name]).strip()
    for name, tag in basic_exif_ifd.items():
        if name in exif_tags:
            exif.get_ifd(TAG_EXIF_IFD)[tag] = str(exif_tags[name]).strip()
    exif[TAG_ORIENTATION] = 1
    return exif


def unique_path(path, reserved=()):
    """Return `path`, or `name_1.jpg`, `name_2.jpg`, ... if it exists or is reserved. Never overwrites."""
    base, ext = os.path.splitext(path)
    candidate, n = path, 1
    while os.path.exists(candidate) or candidate in reserved:
        candidate = f"{base}_{n}{ext}"
        n += 1
    return candidate


def read_exif_tags(raw_path):
    try:
        with open(raw_path, 'rb') as fin:
            return exifread.process_file(fin, details=False, stop_tag='EXIF DateTimeOriginal')
    except Exception:
        return {}


def _clean(value):
    return str(value).strip().strip('\x00').strip() if value is not None else ''


def raw_identity(exif_tags):
    """(capture time, camera model) of a RAW file, or None if it has no capture time."""
    taken = _clean(exif_tags.get('EXIF DateTimeOriginal'))
    return (taken, _clean(exif_tags.get('Image Model'))) if taken else None


def jpg_identity(jpg_path):
    """The same identity, read from a JPG this script wrote earlier. None if unreadable."""
    try:
        with Image.open(jpg_path) as image:
            exif = image.getexif()
            taken = _clean(exif.get_ifd(TAG_EXIF_IFD).get(0x9003))  # DateTimeOriginal
            return (taken, _clean(exif.get(0x0110))) if taken else None  # Model
    except Exception:
        return None


@dataclass
class Job:
    raw_path: str
    jpg_path: str
    raw_size: int
    result_path: str = None  # set when the JPG was written and verified
    error: str = None
    already_done: bool = False  # converted by an earlier run


@dataclass
class FolderPlan:
    folder: str
    files: list               # every file name in the folder, for sidecar matching
    jobs: list = field(default_factory=list)


def plan_folder(folder, reserved):
    """Decide where each RAW file in `folder` will be written, without changing anything.

    Output names are chosen here, in one place, so parallel workers can never pick the same
    name. `reserved` collects every name chosen so far in this batch.

    If a JPG with the same name (or name_1, name_2, ...) already exists and has the same
    capture time and camera model, an earlier run already converted this file, so it is
    not converted again.
    """
    files = sorted(os.listdir(folder))
    memories_dir = os.path.join(os.path.dirname(folder), MEMORIES_FOLDER)
    plan = FolderPlan(folder, files)
    for name in files:
        raw_path = os.path.join(folder, name)
        if not is_raw_file(name) or not os.path.isfile(raw_path):
            continue
        exif_tags = read_exif_tags(raw_path)
        month = read_capture_month(exif_tags) or UNDATED_FOLDER
        identity = raw_identity(exif_tags)
        base = os.path.join(memories_dir, month, os.path.splitext(name)[0])
        candidate, n, previous = f"{base}.jpg", 1, None
        while os.path.exists(candidate) or candidate in reserved:
            if (identity and candidate not in reserved
                    and jpg_identity(candidate) == identity):
                previous = candidate
                break
            candidate = f"{base}_{n}.jpg"
            n += 1
        reserved.add(candidate)
        job = Job(raw_path, candidate, os.path.getsize(raw_path))
        if previous:
            job.result_path, job.already_done = previous, True
        plan.jobs.append(job)
    return plan


# --------------------------------------------------------------------------------------
# Converting (runs in worker processes)
# --------------------------------------------------------------------------------------

def convert_one(raw_path, jpg_path, quality):
    """Convert one RAW file to a verified JPG. Returns the path written; raises on any failure."""
    exif_tags = read_exif_tags(raw_path)
    with rawpy.imread(raw_path) as raw:
        rgb = raw.postprocess(use_camera_wb=True)
    image = Image.fromarray(rgb)
    exif = build_jpeg_exif(raw_path, exif_tags)

    os.makedirs(os.path.dirname(jpg_path), exist_ok=True)
    # Write to a temporary name first so an interruption never leaves a half-written JPG
    # that looks finished.
    temp_path = jpg_path + '.part'
    try:
        image.save(temp_path, format='JPEG', quality=quality, exif=exif.tobytes())
        with Image.open(temp_path) as check:
            check.load()  # fully decode: catches truncated or corrupt output
            if check.size != image.size:
                raise IOError(f"written JPG is {check.size}, expected {image.size}")
        final_path = unique_path(jpg_path)  # in case something appeared there meanwhile
        os.rename(temp_path, final_path)
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)
    return final_path


def describe_error(error):
    if isinstance(error, (rawpy.LibRawFileUnsupportedError, rawpy.LibRawIOError,
                          rawpy.LibRawDataError)):
        return "not a readable RAW file (corrupt, incomplete, or an unsupported camera)"
    if isinstance(error, (MemoryError, rawpy.LibRawUnsufficientMemoryError)):
        return "ran out of memory (try fewer parallel jobs, e.g. --jobs 1)"
    if isinstance(error, OSError) and error.strerror:
        return f"{error.strerror}: {error.filename}" if error.filename else error.strerror
    return f"{type(error).__name__}: {error}"


def convert_job(raw_path, jpg_path, quality):
    """Worker entry point. Returns (jpg_path, None) on success or (None, message) on failure."""
    try:
        return convert_one(raw_path, jpg_path, quality), None
    except Exception as e:
        return None, describe_error(e)


def _init_worker():
    # Ctrl+C is handled by the main process, which lets files in progress finish cleanly.
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    # LibRaw prints its own messages straight to stderr, which garbles the progress line.
    # Errors are still reported through describe_error().
    devnull = os.open(os.devnull, os.O_WRONLY)
    os.dup2(devnull, 2)


# --------------------------------------------------------------------------------------
# Output helpers
# --------------------------------------------------------------------------------------

def format_size(num_bytes):
    for unit in ('B', 'KB', 'MB', 'GB'):
        if num_bytes < 1024 or unit == 'GB':
            return f"{num_bytes:.0f} {unit}" if unit == 'B' else f"{num_bytes:.1f} {unit}"
        num_bytes /= 1024


def format_duration(seconds):
    seconds = int(round(seconds))
    if seconds < 60:
        return f"{seconds}s"
    minutes, seconds = divmod(seconds, 60)
    if minutes < 60:
        return f"{minutes}m {seconds:02d}s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h {minutes:02d}m"


class Progress:
    """A single updating progress line with an estimate of time remaining."""

    def __init__(self, total):
        self.total = total
        self.done = 0
        self.start = time.monotonic()
        self.enabled = sys.stdout.isatty()

    def _write(self, text):
        width = shutil.get_terminal_size((80, 20)).columns - 1
        sys.stdout.write('\r' + text[:width].ljust(width))
        sys.stdout.flush()

    def show(self, label=''):
        if not self.enabled:
            return
        elapsed = time.monotonic() - self.start
        eta = f"about {format_duration(elapsed / self.done * (self.total - self.done))} left" \
            if self.done else "estimating time..."
        filled = int(20 * self.done / self.total)
        self._write(f"[{'#' * filled}{'-' * (20 - filled)}] {self.done}/{self.total}  {eta}  {label}")

    def step(self, label):
        self.done += 1
        self.show(label)

    def close(self):
        if self.enabled:
            self._write('')
            sys.stdout.write('\r')


def relative_to(path, start):
    try:
        return os.path.relpath(path, start)
    except ValueError:  # different drives on Windows
        return path


# --------------------------------------------------------------------------------------
# The batch
# --------------------------------------------------------------------------------------

def ask_yes_no(prompt):
    answer = input(prompt).strip().lower()
    while answer not in ('y', 'n', 'yes', 'no'):
        answer = input("Please enter y or n:\n").strip().lower()
    return answer in ('y', 'yes')


def find_sidecars_to_delete(files, converted_raws):
    """Sidecars (e.g. Adobe Bridge .xmp) belonging only to RAWs that converted successfully.

    Matches both `IMG.xmp` and `IMG.NEF.xmp` naming. A sidecar is kept if any RAW it might
    belong to was not converted, and sidecars with no matching RAW are never touched.
    """
    converted = set(converted_raws)
    raws_by_key = {}
    for file in files:
        if is_raw_file(file):
            raws_by_key.setdefault(os.path.splitext(file)[0].lower(), []).append(file)
            raws_by_key.setdefault(file.lower(), []).append(file)

    sidecars = []
    for file in files:
        stem, ext = os.path.splitext(file)
        if ext.lower() not in SIDECAR_EXTENSIONS:
            continue
        owners = raws_by_key.get(stem.lower())
        if owners and all(owner in converted for owner in owners):
            sidecars.append(file)
    return sidecars


def print_plan(plans):
    total_jobs = sum(len(p.jobs) for p in plans)
    total_size = sum(j.raw_size for p in plans for j in p.jobs)
    print("\nDry run: nothing will be converted or deleted.\n")
    for plan in plans:
        sidecars = find_sidecars_to_delete(plan.files, [os.path.basename(j.raw_path) for j in plan.jobs])
        print(f"{plan.folder}  ({len(plan.jobs)} RAW file(s))")
        parent = os.path.dirname(plan.folder)
        for job in plan.jobs:
            note = '  (already converted earlier, will not be redone)' if job.already_done else ''
            print(f"   {os.path.basename(job.raw_path)} -> {relative_to(job.jpg_path, parent)}{note}")
        if sidecars:
            print(f"   + {len(sidecars)} .xmp sidecar file(s) would be deleted along with their RAW files")
        print()
    print(f"Total: {total_jobs} RAW file(s), {format_size(total_size)}, in {len(plans)} folder(s).")


def run_batch(folders, quality=JPEG_QUALITY, jobs=DEFAULT_JOBS, delete_mode='ask', dry_run=False):
    """Convert every RAW file in `folders`, then delete originals per `delete_mode`.

    delete_mode: 'ask' (one question at the end), 'yes' (delete without asking) or 'no'.
    Returns True if every file converted.
    """
    reserved = set()
    plans = [plan for plan in (plan_folder(f, reserved) for f in folders) if plan.jobs]
    all_jobs = [job for plan in plans for job in plan.jobs]
    if not all_jobs:
        print("No RAW files found in the selected folders.")
        return True
    if dry_run:
        print_plan(plans)
        return True

    earlier = [job for job in all_jobs if job.already_done]
    to_convert = [job for job in all_jobs if not job.already_done]
    if earlier:
        print(f"\n{len(earlier)} RAW file(s) were already converted by an earlier run and will be skipped.")
    start = time.monotonic()
    if to_convert:
        convert_all(to_convert, quality, jobs, len(plans))

    converted = [job for job in to_convert if job.result_path]
    failed = [job for job in to_convert if not job.result_path]
    jpg_size = sum(os.path.getsize(job.result_path) for job in converted)
    print("\n==================== Summary ====================")
    if to_convert:
        print(f"Converted {len(converted)} of {len(to_convert)} RAW file(s) in "
              f"{format_duration(time.monotonic() - start)}.")
    if earlier:
        print(f"Skipped {len(earlier)} already converted earlier.")
    if converted:
        raw_size = sum(job.raw_size for job in converted)
        print(f"RAW files: {format_size(raw_size)}  ->  JPG files: {format_size(jpg_size)}")
        for plan in plans:
            done = sum(1 for job in plan.jobs if job.result_path and not job.already_done)
            if done:
                print(f"   {done} saved under {os.path.join(os.path.dirname(plan.folder), MEMORIES_FOLDER)}")
    if failed:
        print(f"\n{len(failed)} file(s) could not be converted and will be kept:")
        for job in failed:
            print(f"   ! {job.raw_path}\n     {job.error}")
    print("=================================================\n")

    offer_deletion(plans, delete_mode)
    return not failed


def convert_all(jobs_to_run, quality, jobs, folder_count):
    """Convert in parallel worker processes, filling in each job's result_path or error."""
    print(f"\nConverting {len(jobs_to_run)} RAW file(s) from {folder_count} folder(s) "
          f"using {jobs} parallel job(s). Press Ctrl+C to stop.")
    progress = Progress(len(jobs_to_run))
    progress.show()
    with ProcessPoolExecutor(max_workers=jobs, initializer=_init_worker) as pool:
        futures = {pool.submit(convert_job, job.raw_path, job.jpg_path, quality): job
                   for job in jobs_to_run}
        try:
            for future in as_completed(futures):
                job = futures[future]
                job.result_path, job.error = future.result()
                progress.step(os.path.basename(job.raw_path))
        except KeyboardInterrupt:
            progress.close()
            print("\nStopping: letting the files in progress finish. No RAW files will be deleted.")
            for future in futures:
                future.cancel()
            raise
    progress.close()


def offer_deletion(plans, delete_mode):
    to_delete = []
    for plan in plans:
        # Re-check that each JPG is still there right before deleting its RAW file.
        converted = [os.path.basename(job.raw_path) for job in plan.jobs
                     if job.result_path and os.path.isfile(job.result_path)]
        sidecars = find_sidecars_to_delete(plan.files, converted)
        to_delete += [os.path.join(plan.folder, name) for name in converted + sidecars]
    raw_count = sum(1 for path in to_delete if is_raw_file(path))
    if not raw_count:
        return
    sidecar_count = len(to_delete) - raw_count
    total_size = sum(os.path.getsize(path) for path in to_delete if os.path.exists(path))
    what = f"{raw_count} RAW file(s) that converted successfully"
    if sidecar_count:
        what += f" and {sidecar_count} matching .xmp sidecar file(s)"

    if delete_mode == 'no':
        print("Kept all RAW files. Run with --delete-originals to remove them.")
        return
    if delete_mode == 'ask' and not ask_yes_no(
            f"Delete the {what}? This frees {format_size(total_size)}. "
            f"Files that failed are always kept. (y/n)\n"):
        print("Kept all RAW files.")
        return

    deleted, freed = 0, 0
    for path in to_delete:
        try:
            size = os.path.getsize(path)
            os.remove(path)
            deleted += 1
            freed += size
        except OSError as e:
            print(f"Error deleting {path}: {e.strerror}.")
    print(f"Deleted {deleted} file(s), freeing {format_size(freed)}.")


# --------------------------------------------------------------------------------------
# Interactive menu
# --------------------------------------------------------------------------------------

def parse_selection(text, count):
    """Parse '1 3 5', '1,3', '2-4' or 'a'/'all'. Returns sorted unique numbers; empty means cancel.
    Raises ValueError with a readable message for anything else."""
    text = text.strip().lower()
    if not text:
        return []
    if text in ('a', 'all'):
        return list(range(1, count + 1))
    chosen = set()
    for token in text.replace(',', ' ').split():
        try:
            if '-' in token:
                low, high = (int(part) for part in token.split('-', 1))
            else:
                low = high = int(token)
        except ValueError:
            raise ValueError(f'"{token}" is not a number or range like 2-4')
        if low > high:
            low, high = high, low
        if low < 1 or high > count:
            raise ValueError(f'"{token}" is outside 1-{count}')
        chosen.update(range(low, high + 1))
    return sorted(chosen)


def print_directories(store):
    print("\nSaved photo directories:")
    for alias, folder in store.directories.items():
        missing = '' if os.path.isdir(folder) else '   (not found: is the drive connected?)'
        print(f"   {alias}: {folder}{missing}")
    print()


def prompt_add_directory(store):
    while True:
        text = input("Paste the full path of a folder to search (or press Enter to cancel):\n")
        if not text.strip():
            return
        folder = normalize_folder(text)
        if os.path.isdir(folder):
            break
        print(f"That folder doesn't exist or isn't a folder: {folder}")
    for alias, existing in store.directories.items():
        if os.path.normcase(existing) == os.path.normcase(folder):
            print(f"That folder is already saved as \"{alias}\".\n")
            return
    default_alias = os.path.basename(folder.rstrip(os.sep)) or folder
    while True:
        alias = input(f"Name for this folder (press Enter for \"{default_alias}\"):\n").strip() or default_alias
        if alias not in store.directories:
            break
        if ask_yes_no(f"\"{alias}\" already points to {store.directories[alias]}. Replace it? (y/n)\n"):
            break
    store.add(alias, folder)
    print(f"Saved \"{alias}\": {folder}\n")


def prompt_remove_directory(store):
    if not store.directories:
        print("There are no saved directories to remove.\n")
        return
    print_directories(store)
    while True:
        alias = input("Type the name to remove (or press Enter to cancel):\n").strip()
        if not alias:
            return
        if alias in store.directories:
            store.remove(alias)
            print(f"Removed \"{alias}\". No files were changed.\n")
            return
        print(f"No saved directory is named \"{alias}\".")


def prompt_select_folders(store):
    warnings = []
    groups = discover(list(store.directories.items()), warnings)
    for warning in warnings:
        print(f"Warning: {warning}")
    numbered = []
    for alias, folders in groups:
        if not folders:
            continue
        print(f"\n{alias}:")
        for folder in folders:
            numbered.append(folder)
            parent = os.path.basename(os.path.dirname(folder))
            print(f"   {len(numbered)}. {parent}  ({count_raw_files(folder)} RAW file(s))")
    if not numbered:
        print(f"\nNo \"{COMPRESSOR_FOLDER}\" folders with RAW files were found. Create a folder named "
              f"\"{COMPRESSOR_FOLDER}\" inside one of your saved directories and put RAW files in it.\n")
        return []
    print()
    while True:
        text = input("Which folders? Enter numbers (e.g. 1 3 5 or 2-4), \"a\" for all, "
                     "or press Enter to cancel:\n")
        try:
            return [numbered[i - 1] for i in parse_selection(text, len(numbered))]
        except ValueError as e:
            print(f"Invalid selection: {e}.")


MENU = """What would you like to do?
   1. Convert RAW files
   2. Preview a conversion (dry run, changes nothing)
   3. Add a photo directory
   4. Remove a photo directory
   5. Exit
"""


def interactive(store):
    if not store.directories:
        print("You haven't saved a photo directory yet. The script searches it, and every folder "
              f"inside it, for folders named \"{COMPRESSOR_FOLDER}\".")
        prompt_add_directory(store)
        if not store.directories:
            print("No saved directories, exiting.")
            return
    print_directories(store)
    while True:
        choice = input(MENU).strip().lower()
        if choice in ('1', '2'):
            folders = prompt_select_folders(store)
            if folders:
                run_batch(folders, dry_run=(choice == '2'))
                print()
        elif choice == '3':
            prompt_add_directory(store)
        elif choice == '4':
            prompt_remove_directory(store)
        elif choice in ('5', 'q', 'quit', 'exit'):
            return
        else:
            print("Please enter a number from 1 to 5.\n")


# --------------------------------------------------------------------------------------
# Command line
# --------------------------------------------------------------------------------------

def build_parser():
    parser = argparse.ArgumentParser(
        prog='raw_processor',
        description="Convert RAW photos in folders named \"compressor\" to JPGs, sorted into "
                    "memories/YYYY-MM folders. Run with no command for the interactive menu.")
    parser.add_argument('--config', metavar='FILE',
                        help=f"saved directories file (default: {default_config_path()})")
    commands = parser.add_subparsers(dest='command', metavar='COMMAND')

    convert = commands.add_parser(
        'convert', help='convert RAW files',
        description="Convert RAW files. TARGETs can be saved directory names or folder paths; "
                    "each is searched for \"compressor\" folders. With no TARGET, every saved "
                    "directory is used.")
    convert.add_argument('targets', nargs='*', metavar='TARGET')
    convert.add_argument('-n', '--dry-run', action='store_true',
                         help='show what would be converted and deleted, without changing anything')
    deletion = convert.add_mutually_exclusive_group()
    deletion.add_argument('--delete-originals', action='store_true',
                          help='delete RAW files (and their .xmp sidecars) that converted successfully, '
                               'without asking')
    deletion.add_argument('--keep-originals', action='store_true',
                          help="keep all RAW files and don't ask")
    convert.add_argument('-q', '--quality', type=int, default=JPEG_QUALITY,
                         help=f'JPG quality from 1 to 95 (default: {JPEG_QUALITY})')
    convert.add_argument('-j', '--jobs', type=int, default=DEFAULT_JOBS,
                         help=f'files to convert at the same time (default: {DEFAULT_JOBS})')

    commands.add_parser('list', help='list saved directories')
    add = commands.add_parser('add', help='save a directory to search')
    add.add_argument('path')
    add.add_argument('--name', help='name for it (default: the folder name)')
    remove = commands.add_parser('remove', help='forget a saved directory (no files are changed)')
    remove.add_argument('name')
    return parser


def resolve_targets(store, names):
    if not names:
        if not store.directories:
            raise UserError("No saved directories. Add one with `add PATH`, or name a folder to convert.")
        return list(store.directories.items())
    targets = []
    for name in names:
        if name in store.directories:
            targets.append((name, store.directories[name]))
        else:
            folder = normalize_folder(name)
            if not os.path.isdir(folder):
                raise UserError(f"\"{name}\" is neither a saved directory name nor an existing folder.")
            targets.append((name, folder))
    return targets


def command_convert(store, args):
    if not 1 <= args.quality <= 95:
        raise UserError("--quality must be between 1 and 95.")
    if args.jobs < 1:
        raise UserError("--jobs must be at least 1.")
    warnings = []
    groups = discover(resolve_targets(store, args.targets), warnings)
    for warning in warnings:
        print(f"Warning: {warning}")
    folders = [folder for _, group in groups for folder in group]
    if not folders:
        print(f"No \"{COMPRESSOR_FOLDER}\" folders with RAW files were found.")
        return 0
    if args.delete_originals:
        delete_mode = 'yes'
    elif args.keep_originals or not sys.stdin.isatty():
        delete_mode = 'no'
    else:
        delete_mode = 'ask'
    ok = run_batch(folders, quality=args.quality, jobs=args.jobs,
                   delete_mode=delete_mode, dry_run=args.dry_run)
    return 0 if ok else 1


def command_add(store, args):
    folder = normalize_folder(args.path)
    if not os.path.isdir(folder):
        raise UserError(f"Not a folder: {folder}")
    for existing_alias, existing in store.directories.items():
        if os.path.normcase(existing) == os.path.normcase(folder):
            print(f"That folder is already saved as \"{existing_alias}\".")
            return 0
    alias = args.name or os.path.basename(folder.rstrip(os.sep)) or folder
    if alias in store.directories:
        raise UserError(f"\"{alias}\" is already saved for {store.directories[alias]}. "
                        "Pick another name with --name, or remove it first.")
    store.add(alias, folder)
    print(f"Saved \"{alias}\": {folder}")
    return 0


def command_remove(store, args):
    if args.name not in store.directories:
        raise UserError(f"No saved directory is named \"{args.name}\".")
    store.remove(args.name)
    print(f"Removed \"{args.name}\". No files were changed.")
    return 0


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        store = DirectoryStore(args.config or default_config_path(),
                               migrate_legacy=args.config is None)
        if args.command == 'convert':
            return command_convert(store, args)
        if args.command == 'add':
            return command_add(store, args)
        if args.command == 'remove':
            return command_remove(store, args)
        if args.command == 'list':
            if store.directories:
                print_directories(store)
            else:
                print("No saved directories. Add one with `add PATH`.")
            return 0
        interactive(store)
        return 0
    except UserError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2
    except (KeyboardInterrupt, EOFError):
        print("\nCancelled. Converted JPGs were kept and no RAW files were deleted by this step.")
        return 130


if __name__ == '__main__':
    sys.exit(main())

"""Deciding, before anything is changed, where each RAW file's JPG will go."""
import os
from dataclasses import dataclass, field

from .constants import MEMORIES_FOLDER, SIDECAR_EXTENSIONS, UNDATED_FOLDER
from .discovery import is_raw_file
from .metadata import jpg_identity, raw_identity, read_capture_month, read_exif_tags


def unique_path(path, reserved=()):
    """Return `path`, or `name_1.jpg`, `name_2.jpg`, ... if it exists or is reserved. Never overwrites."""
    base, ext = os.path.splitext(path)
    candidate, n = path, 1
    while os.path.exists(candidate) or candidate in reserved:
        candidate = f"{base}_{n}{ext}"
        n += 1
    return candidate


def claim_path(path):
    """Create an empty file at `path`, or `name_1.jpg`, `name_2.jpg`, ... if taken, and return it.

    Creation is exclusive (O_EXCL), so the check and the claim are one step: even another
    process writing the same folder at the same moment can't get the same name.
    """
    base, ext = os.path.splitext(path)
    candidate, n = path, 1
    while True:
        try:
            os.close(os.open(candidate, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            return candidate
        except FileExistsError:
            candidate = f"{base}_{n}{ext}"
            n += 1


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

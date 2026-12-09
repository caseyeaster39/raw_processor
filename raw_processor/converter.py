"""Converting a single RAW file to a verified JPG. Runs in worker processes."""
import os
import signal
import tempfile

import rawpy
from PIL import Image

from .metadata import build_jpeg_exif, read_exif_tags
from .planning import TEMP_PREFIX, TEMP_SUFFIX, claim_path


def convert_one(raw_path, jpg_path, quality):
    """Convert one RAW file to a verified JPG. Returns the path written; raises on any failure."""
    exif_tags = read_exif_tags(raw_path)
    with rawpy.imread(raw_path) as raw:
        rgb = raw.postprocess(use_camera_wb=True)
    image = Image.fromarray(rgb)
    exif = build_jpeg_exif(raw_path, exif_tags)

    out_dir = os.path.dirname(jpg_path)
    os.makedirs(out_dir, exist_ok=True)
    # Write to a uniquely named temporary file first, so an interruption never leaves a
    # half-written JPG that looks finished, and two runs at once never share a temp file.
    fd, temp_path = tempfile.mkstemp(prefix=TEMP_PREFIX, suffix=TEMP_SUFFIX, dir=out_dir)
    os.close(fd)
    final_path = None
    try:
        image.save(temp_path, format='JPEG', quality=quality, exif=exif.tobytes())
        with Image.open(temp_path) as check:
            check.load()  # fully decode: catches truncated or corrupt output
            if check.size != image.size:
                raise IOError(f"written JPG is {check.size}, expected {image.size}")
        # Claim the final name by creating it exclusively, then move the JPG onto our own
        # claim. Nothing else can take the name in between, so another file is never overwritten.
        final_path = claim_path(jpg_path)
        os.replace(temp_path, final_path)
    except BaseException:
        if final_path and os.path.exists(final_path) and os.path.getsize(final_path) == 0:
            os.remove(final_path)  # our empty claim; the move never happened
        raise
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


def init_worker():
    # Ctrl+C is handled by the main process, which lets files in progress finish cleanly.
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    # LibRaw prints its own messages straight to stderr, which garbles the progress line.
    # Errors are still reported through describe_error().
    devnull = os.open(os.devnull, os.O_WRONLY)
    os.dup2(devnull, 2)

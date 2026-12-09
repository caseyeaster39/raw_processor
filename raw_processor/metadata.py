"""Reading capture dates from RAW files and building EXIF for the JPGs."""
import logging

import exifread
from PIL import Image

# exifread logs "File format not recognized" for some files; failures are reported in the summary.
logging.getLogger('exifread').setLevel(logging.CRITICAL)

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


def read_exif_tags(raw_path):
    try:
        with open(raw_path, 'rb') as fin:
            return exifread.process_file(fin, details=False, stop_tag='EXIF DateTimeOriginal')
    except Exception:
        return {}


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

"""Finding `compressor` folders and the RAW files in them."""
import os

from .constants import COMPRESSOR_FOLDER, RAW_EXTENSIONS


def is_raw_file(filename):
    return os.path.splitext(filename)[1].lower() in RAW_EXTENSIONS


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

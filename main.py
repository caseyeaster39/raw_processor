import os
import json
import rawpy
import exifread

from PIL import Image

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


def get_stored_directories():
    try:
        with open('./cache/dir_store.json', 'r') as fin:
            path_dict = json.load(fin)
            if not path_dict:
                path_dict = empty_json_handler()
    except FileNotFoundError:
        path_dict = empty_json_handler()
    if path_dict:
        print('\n##################################################')
        print('The following directories are available for search:')
        for alias, directory in path_dict.items():
            print(f'\t{alias}: {directory}')
        print('##################################################\n')
    return path_dict


def empty_json_handler():
    path_dict = {}
    valid_input = False
    user_in = None
    while not valid_input:
        if not user_in:
            user_in = input("You have not yet saved a photography directory. Would you like to add one? "
                            "(y,n)\n").lower()
        else:
            user_in = input("Invalid input, please enter y or n:\n").lower()
        if user_in == 'y':
            valid_input = True
            path_dict = add_new_directory()
        elif user_in == 'n':
            valid_input = True
    return path_dict


def user_actions(directories):
    done = False
    user_option_prompt = "You have the following options (enter corresponding number):\n" \
                         "\t1. Select existing paths for conversion.\n" \
                         "\t2. Add another path to the search directory.\n" \
                         "\t3. Remove an existing path from the search directory.\n" \
                         "\t4. Exit script.\n"
    while not done:
        user_action = input(user_option_prompt)
        if user_action == '1':
            compressor_dirs = get_compressor_dirs(directories)
            selected_dirs = path_selection(compressor_dirs)
            if selected_dirs:
                for directory in selected_dirs:
                    raw_to_jpg(directory)
                print("\n########################################################################################")
                print(f"Conversion complete on selected directories:")
                for directory in selected_dirs:
                    print(f" -> {os.path.split(directory)[0]}")
                print("########################################################################################\n")
        elif user_action == '2':
            add_new_directory(directories)
        elif user_action == '3':
            remove_directory()
        elif user_action == '4':
            done = True
        else:
            print("\nInvalid input, please enter the number corresponding to your choice.\n")


def add_new_directory(path_dict=None):
    path_dict = path_dict if path_dict else {}
    folder = input("Please copy the full directory here:\n")
    while not os.path.exists(folder):
        folder = input("Invalid path; please try again. Otherwise, hit return to exit:\n")
        if not folder:
            break
    if folder:
        folder_alias = input(f"You are adding {folder} to your stored directories.\n"
                             f"What name would you like to give this directory?\n")
        path_dict[folder_alias] = folder
        with open('./cache/dir_store.json', 'w') as fout:
            json.dump(path_dict, fout)
    return path_dict


def remove_directory():
    with open('./cache/dir_store.json', 'r') as fin:
        path_dict = json.load(fin)

    print('\n##################################################')
    print('Which directory would you like to remove?')
    for alias, directory in path_dict.items():
        print(f'\t{alias}: {directory}')
    print('##################################################\n')

    valid_input = False
    while not valid_input:
        to_remove = input("Please type an alias to delete the entry from storage, or press return to exit.\n")
        if to_remove in path_dict:
            del path_dict[to_remove]
            valid_input = True
        elif to_remove == "":
            valid_input = True
        else:
            print("Alias not found in storage.")

    with open('./cache/dir_store.json', 'w') as fout:
        json.dump(path_dict, fout)


def get_compressor_dirs(directories):
    compressor_paths = {}
    for alias, directory in directories.items():
        compressor_paths[alias] = do_search(directory)
    return compressor_paths


def do_search(directory, compressor_paths=None):
    compressor_paths = compressor_paths if compressor_paths else []
    files = os.listdir(directory)
    for file in files:
        abs_path = os.path.join(directory, file)
        if file == 'compressor':
            compressor_paths.append(abs_path)
        elif os.path.isdir(abs_path):
            compressor_paths = do_search(abs_path, compressor_paths)
    return compressor_paths


def path_selection(image_dirs):
    dir_lookup = {}
    to_be_compressed = []
    dir_index = 0

    print("Directories available for conversion:")
    for alias, directory_list in image_dirs.items():
        print(f" -> {alias}")
        for directory in directory_list:
            dir_index += 1
            dir_lookup[dir_index] = directory
            compressor_parent_folder = os.path.split(os.path.split(directory)[0])[-1]
            print(f"\t{dir_index}. {compressor_parent_folder}")
    print("===================================================================\n")
    print("Which directories would you like to select? Press return to cancel.")
    valid_input = False
    while not valid_input:
        user_choice = input("Enter the numbers corresponding to your selection (space separated), "
                            "or just enter \"A\" to select them all.\n").lower().split()
        if user_choice == ['a']:
            valid_input = True
            for _, dir_list in image_dirs.items():
                for directory in dir_list:
                    to_be_compressed.append(directory)
        elif user_choice == ['']:
            valid_input = True
        else:
            try:
                entries = [int(entry) for entry in user_choice]
            except TypeError:
                print(f"Invalid input:\n -> {user_choice}\n"
                      f"Please enter space-separated integers corresponding to available choices.")
                break

            for entry in entries:
                if entry > dir_index:
                    print(f"No entry found for \"{entry}\"")
                    break
                else:
                    to_be_compressed.append(dir_lookup[entry])
            valid_input = True
    return to_be_compressed


def ask_yes_no(prompt):
    answer = input(prompt).strip().lower()
    while answer not in ('y', 'n'):
        answer = input("Please enter y or n:\n").strip().lower()
    return answer == 'y'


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


def unique_path(path):
    """Return `path`, or `name_1.jpg`, `name_2.jpg`, ... if it is already taken. Never overwrites."""
    base, ext = os.path.splitext(path)
    candidate, n = path, 1
    while os.path.exists(candidate):
        candidate = f"{base}_{n}{ext}"
        n += 1
    return candidate


def convert_one(raw_path, memories_dir):
    """Convert one RAW file to a verified JPG. Returns the JPG path; raises on any failure."""
    with open(raw_path, 'rb') as fin:
        exif_tags = exifread.process_file(fin, details=False, stop_tag='EXIF DateTimeOriginal')
    month = read_capture_month(exif_tags) or UNDATED_FOLDER
    out_dir = os.path.join(memories_dir, month)
    os.makedirs(out_dir, exist_ok=True)

    with rawpy.imread(raw_path) as raw:
        rgb = raw.postprocess(use_camera_wb=True)
    image = Image.fromarray(rgb)
    exif = build_jpeg_exif(raw_path, exif_tags)

    stem = os.path.splitext(os.path.basename(raw_path))[0]
    final_path = unique_path(os.path.join(out_dir, f"{stem}.jpg"))
    # Write to a temporary name first so an interruption never leaves a half-written JPG
    # that looks finished.
    temp_path = final_path + '.part'
    try:
        image.save(temp_path, format='JPEG', quality=JPEG_QUALITY, exif=exif.tobytes())
        with Image.open(temp_path) as check:
            check.load()  # fully decode: catches truncated or corrupt output
            if check.size != image.size:
                raise IOError(f"written JPG is {check.size}, expected {image.size}")
        final_path = unique_path(final_path)
        os.rename(temp_path, final_path)
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)
    return final_path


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


def raw_to_jpg(compression_path):
    files = sorted(os.listdir(compression_path))
    raw_files = [file for file in files if is_raw_file(file)]
    compression_parent = os.path.split(compression_path)[0]
    if not raw_files:
        print(f"\nNo RAW files found in {compression_path}, skipping.\n")
        return

    memories_dir = os.path.join(compression_parent, "memories")
    converted, failed = [], []
    total = len(raw_files)
    print("\n###########################################################")
    print(f"Running converter on {compression_parent}.")
    for i, file in enumerate(raw_files, start=1):
        print(f"\r\033[K -> Converting file {i}/{total}: {file}", end='', flush=True)
        try:
            convert_one(os.path.join(compression_path, file), memories_dir)
            converted.append(file)
        except Exception as e:
            failed.append((file, e))
    print(f"\r\033[KConversion done for {compression_parent}: "
          f"{len(converted)} converted, {len(failed)} failed.")
    for file, error in failed:
        print(f"   ! {file}: {type(error).__name__}: {error}")
    print("###########################################################\n")

    if not converted:
        print("Nothing was converted, so no files will be deleted.\n")
        return

    sidecars = find_sidecars_to_delete(files, converted)
    prompt = f"Delete the {len(converted)} RAW file(s) that were converted successfully"
    if sidecars:
        prompt += f" (and {len(sidecars)} matching .xmp sidecar file(s))"
    prompt += f" from {compression_path}?"
    if failed:
        prompt += f"\nThe {len(failed)} file(s) that failed will be kept."
    if not ask_yes_no(prompt + " (y/n)\n"):
        print(f"Continuing without deletion in {compression_path}...")
        return

    deleted = 0
    for file in converted + sidecars:
        try:
            os.remove(os.path.join(compression_path, file))
            deleted += 1
        except OSError as e:
            print(f"Error deleting {e.filename}: {e.strerror}.")
    print(f"Deleted {deleted} file(s) from {compression_path}")


def main():
    image_dirs = get_stored_directories()
    if image_dirs:
        user_actions(image_dirs)
    else:
        print("No stored directories, exiting script...")


if __name__ == '__main__':
    main()

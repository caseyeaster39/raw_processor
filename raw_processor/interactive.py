"""The interactive menu."""
import os

from .batch import run_batch
from .constants import COMPRESSOR_FOLDER
from .config import normalize_folder
from .discovery import count_raw_files, discover
from .output import ask_yes_no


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

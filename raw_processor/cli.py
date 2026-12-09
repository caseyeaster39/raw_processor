"""Command-line entry point."""
import argparse
import os
import sys

from . import __version__
from .batch import run_batch
from .config import DirectoryStore, default_config_path, normalize_folder
from .constants import COMPRESSOR_FOLDER, DEFAULT_JOBS, JPEG_QUALITY
from .discovery import discover
from .errors import UserError
from .interactive import interactive, print_directories


def build_parser():
    parser = argparse.ArgumentParser(
        prog='raw_processor',
        description="Convert RAW photos in folders named \"compressor\" to JPGs, sorted into "
                    "memories/YYYY-MM folders. Run with no command for the interactive menu.")
    parser.add_argument('--version', action='version', version=f'%(prog)s {__version__}')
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
                          help='delete RAW files (and their .xmp sidecars) that converted successfully in this run, '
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

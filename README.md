## RAW-Processor
A Python script I use to batch-convert my old RAW images to JPG and sort them into folders by the month each photo was taken.

The script can delete the RAW files after converting them; that is its purpose. The first time you use it, try it on a small, backed-up set of images, or start with a dry run (see below), which changes nothing.

### Setup
Requires Python 3.11 or newer. Pick one:

- **Install it as a command:** `pipx install .` (or `pip install .`) from this folder. Then run `raw-processor` from anywhere.
- **Run from this folder:** `pipenv install`, then `pipenv run python main.py`. Or `pip install -e .`, then `python main.py`.

The examples below use `python main.py`; `raw-processor` and `python -m raw_processor` work the same way. `--version` shows the version.

### How it works
1. Save one or more photo directories. Each can be as high-level as you like: the script searches it and every folder inside it.
2. Inside those directories, create folders named `compressor` wherever you want, and put the RAW files you want converted into them.
3. Run a conversion. For each `compressor` folder, the JPGs go in a `memories/YYYY-MM/` folder next to it:

```
Vacation 2019/
├── compressor/          <- put RAW files here
└── memories/
    ├── 2019-07/         <- JPGs, by month taken
    └── undated/         <- photos with no readable date
```

### Interactive menu
Run `python main.py` with no arguments. The first time, it asks for a photo directory. After that, you can convert, preview a conversion (dry run), and add or remove saved directories from the menu.

When you choose folders, you can enter numbers like `1 3 5`, ranges like `2-4`, or `a` for all of them. The script converts everything first, then asks once whether to delete the originals, so you can leave a large batch running unattended.

### Command line
```
python main.py add ~/Pictures --name Pictures       # save a directory
python main.py list                                 # show saved directories
python main.py remove Pictures                      # forget one (no files are changed)

python main.py convert --dry-run                    # show what would happen; changes nothing
python main.py convert                              # convert all saved directories, then ask about deletion
python main.py convert Pictures ~/Desktop/shoot     # only these saved names or folder paths
python main.py convert --delete-originals           # delete converted RAW files without asking
python main.py convert --keep-originals             # never delete, don't ask
python main.py convert --quality 95 --jobs 2        # JPG quality (1-95, default 92) and parallel jobs
```
Run `python main.py convert --help` for details. `convert` exits with code 1 if any file failed to convert, so you can use it in scripts. When it isn't run in an interactive terminal, RAW files are kept unless you pass `--delete-originals`.

### What the conversion does
- Finds RAW files in any `compressor` folder (any letter case), matching these extensions in any letter case: NEF, NRW, CR2, CR3, CRW, ARW, SRF, SR2, RAF, ORF, RW2, PEF, SRW and DNG.
- Converts several files at once (up to 4 by default). A progress bar shows the time remaining. Press Ctrl+C to stop: files in progress finish cleanly and nothing is deleted.
- Copies the photo's EXIF data into the JPG: capture date, camera, lens, exposure settings and GPS. Orientation is reset to normal because the pixels are already rotated.
- Never overwrites a JPG. If the name is taken, it saves `name_1.jpg`, `name_2.jpg` and so on.
- Can be run again safely. If an existing JPEG matches the name, capture time and camera model, the RAW is skipped and kept. Photos with no capture date can't be matched this way, so they are converted again under a new name.
- Recovers from crashes and power cuts. A JPG only gets its final name once it's complete. On the next run, unfinished files left by the interrupted run are removed, as long as they're more than an hour old, and the affected photos are converted again.
- Checks each JPG by reading it back before counting it as converted. If a file can't be converted, it is skipped and listed in the summary at the end, and the rest of the batch continues.

### Deletion
Only RAW files whose JPG was written and checked in the current run can be deleted, along with their `.xmp` sidecars (`IMG.xmp` or `IMG.NEF.xmp`). A matching JPEG is enough to skip conversion, not enough to delete the RAW. Skipped or failed files and their sidecars are kept, as are sidecars with no matching RAW.

### Where settings are stored
Saved directories are kept in `~/.config/raw_processor/directories.json` (`%APPDATA%\raw_processor\directories.json` on Windows). The first time you run this version, a list saved by an older version in `cache/dir_store.json` is copied there automatically. Use `--config FILE` to use a different file.

### Development
Install with the test dependencies and run the tests:
```
pip install -e ".[test]"
python -m pytest
```
The tests build small, real DNG files, so they need no sample photos. GitHub Actions runs them on Linux, macOS and Windows for every push.

| Module | What it does |
| --- | --- |
| `cli.py` | Command-line options and entry point |
| `interactive.py` | The menu |
| `config.py` | Saved directories |
| `discovery.py` | Finding `compressor` folders and RAW files |
| `planning.py` | Choosing output names and which sidecars belong to which RAW, before anything changes |
| `metadata.py` | Capture dates and EXIF copying |
| `converter.py` | Converting one file (runs in worker processes) |
| `batch.py` | Running a batch: convert, summarize, delete |
| `output.py` | Progress line and terminal helpers |

If you use this and have any issues, feel free to reach out to me. I made this for myself, so I haven't tested it on other devices (especially other operating systems).

# ***Incomplete***

## RAW-Processor
A python script I use to batch-convert all my obsolete .RAW images to .jpg and store in folders named by date the image was taken.

When running for the first time, verify the procedure on a small subset of your images, which should be backed up. I have not had any problems, but the script does delete the .RAW images after conversion--that is its purpose, after all.

Rough procedure (more detailed to come)
- Run script -> add parent directory(ies) containing .RAW files
> This can be as top-level as you want. This is the directory where the script will begin its search. Any child directories will be discovered.
- Exit script. In any child directory(ies) you wish, add a folder named "compressor". Put any .RAW images for conversion into the compressor folder. This can be done in as many locations as you want, as long as you are within one of your listed parent directories.
- Run the script again and follow prompts for conversion.

### What the conversion does
- Finds RAW files in any `compressor` folder, matching extensions in any letter case: NEF, NRW, CR2, CR3, CRW, ARW, SRF, SR2, RAF, ORF, RW2, PEF, SRW and DNG.
- Saves each one as a JPG (quality 92) in `memories/YYYY-MM/` next to the `compressor` folder, using the date the photo was taken. Photos with no readable date go in `memories/undated/`.
- Copies the photo's EXIF data into the JPG: capture date, camera, lens, exposure settings and GPS. Orientation is reset to normal because the pixels are already rotated.
- Never overwrites a JPG. If the name is taken, it saves `name_1.jpg`, `name_2.jpg` and so on.
- Checks each JPG by reading it back before counting it as converted. If a file can't be converted, it is skipped and listed at the end, and the rest of the batch continues.

### Deletion
After converting a folder, the script asks before deleting anything. Only RAW files whose JPG was written and checked are deleted, plus `.xmp` sidecar files (`IMG.xmp` or `IMG.NEF.xmp`) that belong to them. Failed files, their sidecars, sidecars with no matching RAW, and all other files are kept.

If you use this and have any issues, feel free to reach out to me. I made this for myself, so I haven't tested it on other devices (especially other operating systems).

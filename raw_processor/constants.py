"""Settings shared across the package."""
import os

APP_NAME = 'raw_processor'
COMPRESSOR_FOLDER = 'compressor'
MEMORIES_FOLDER = 'memories'
UNDATED_FOLDER = 'undated'
JPEG_QUALITY = 92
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

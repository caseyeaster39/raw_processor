"""Run RAW Processor from a checkout: `python main.py` (same as `python -m raw_processor`)."""
import sys

from raw_processor.cli import main

if __name__ == '__main__':
    sys.exit(main())

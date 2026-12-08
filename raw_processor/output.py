"""Terminal output: sizes, durations, the progress line and yes/no questions."""
import os
import shutil
import sys
import time


def format_size(num_bytes):
    for unit in ('B', 'KB', 'MB', 'GB'):
        if num_bytes < 1024 or unit == 'GB':
            return f"{num_bytes:.0f} {unit}" if unit == 'B' else f"{num_bytes:.1f} {unit}"
        num_bytes /= 1024


def format_duration(seconds):
    seconds = int(round(seconds))
    if seconds < 60:
        return f"{seconds}s"
    minutes, seconds = divmod(seconds, 60)
    if minutes < 60:
        return f"{minutes}m {seconds:02d}s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h {minutes:02d}m"


class Progress:
    """A single updating progress line with an estimate of time remaining."""

    def __init__(self, total):
        self.total = total
        self.done = 0
        self.start = time.monotonic()
        self.enabled = sys.stdout.isatty()

    def _write(self, text):
        width = shutil.get_terminal_size((80, 20)).columns - 1
        sys.stdout.write('\r' + text[:width].ljust(width))
        sys.stdout.flush()

    def show(self, label=''):
        if not self.enabled:
            return
        elapsed = time.monotonic() - self.start
        eta = f"about {format_duration(elapsed / self.done * (self.total - self.done))} left" \
            if self.done else "estimating time..."
        filled = int(20 * self.done / self.total)
        self._write(f"[{'#' * filled}{'-' * (20 - filled)}] {self.done}/{self.total}  {eta}  {label}")

    def step(self, label):
        self.done += 1
        self.show(label)

    def close(self):
        if self.enabled:
            self._write('')
            sys.stdout.write('\r')


def relative_to(path, start):
    try:
        return os.path.relpath(path, start)
    except ValueError:  # different drives on Windows
        return path


def ask_yes_no(prompt):
    answer = input(prompt).strip().lower()
    while answer not in ('y', 'n', 'yes', 'no'):
        answer = input("Please enter y or n:\n").strip().lower()
    return answer in ('y', 'yes')

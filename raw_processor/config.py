"""The saved photo directories and where they are stored."""
import json
import os

from .constants import APP_NAME
from .errors import UserError


def default_config_path():
    if os.name == 'nt':
        base = os.environ.get('APPDATA') or os.path.expanduser('~')
    else:
        base = os.environ.get('XDG_CONFIG_HOME') or os.path.expanduser('~/.config')
    return os.path.join(base, APP_NAME, 'directories.json')


# Where versions before 2.0 kept the list: ./cache, relative to where the script was run from,
# or next to main.py.
LEGACY_CONFIG_PATHS = [
    os.path.join(os.getcwd(), 'cache', 'dir_store.json'),
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'cache', 'dir_store.json'),
]


def _is_valid_directory_map(data):
    return isinstance(data, dict) and all(isinstance(k, str) and isinstance(v, str)
                                          for k, v in data.items())


class DirectoryStore:
    """The saved photo directories: alias -> absolute path, stored as JSON."""

    def __init__(self, path, migrate_legacy=False):
        self.path = path
        self.directories = {}
        if not os.path.exists(path) and migrate_legacy:
            self._migrate_legacy()
        if os.path.exists(path):
            self._load()

    def _load(self):
        try:
            with open(self.path, encoding='utf-8') as fin:
                data = json.load(fin)
        except (ValueError, OSError) as e:
            raise UserError(f"Your saved directories file can't be read:\n  {self.path}\n  ({e})\n"
                            "Fix or delete that file, then run the script again.")
        if not _is_valid_directory_map(data):
            raise UserError(f"Your saved directories file has unexpected contents:\n  {self.path}\n"
                            "It should map names to folder paths. Fix or delete it, then try again.")
        self.directories = data

    def _migrate_legacy(self):
        for legacy in LEGACY_CONFIG_PATHS:
            try:
                with open(legacy, encoding='utf-8') as fin:
                    data = json.load(fin)
            except (OSError, ValueError):
                continue
            if _is_valid_directory_map(data) and data:
                self.directories = data
                self.save()
                print(f"Moved your saved directories from {legacy}\n  to {self.path}\n")
                return

    def save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        temp_path = self.path + '.tmp'
        with open(temp_path, 'w', encoding='utf-8') as fout:
            json.dump(self.directories, fout, indent=2)
        os.replace(temp_path, self.path)  # atomic: a crash never leaves a half-written file

    def add(self, alias, folder):
        self.directories[alias] = folder
        self.save()

    def remove(self, alias):
        del self.directories[alias]
        self.save()


def normalize_folder(text):
    """Turn pasted input into an absolute path: trims spaces and surrounding quotes, expands ~."""
    text = text.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in '"\'':
        text = text[1:-1]
    return os.path.abspath(os.path.expanduser(text))

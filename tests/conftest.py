import os

import pytest

from raw_processor import config

from .dng import write_dng


@pytest.fixture(autouse=True)
def isolated_config(tmp_path, monkeypatch):
    """Never read or write the real saved-directories file, or migrate a real legacy one."""
    home = tmp_path / 'config-home'
    monkeypatch.setenv('XDG_CONFIG_HOME', str(home))
    monkeypatch.setenv('APPDATA', str(home))
    monkeypatch.setattr(config, 'LEGACY_CONFIG_PATHS', [])
    return home


@pytest.fixture
def make_raw():
    """make_raw(path, **options) writes a small decodable DNG (any extension) and returns its path."""
    def make(path, **options):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        return write_dng(str(path), **options)
    return make


@pytest.fixture
def make_file():
    def make(path, content=b'x'):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'wb') as fout:
            fout.write(content)
        return str(path)
    return make


def files_under(root):
    """Every file under root, as sorted forward-slash relative paths."""
    found = []
    for dirpath, _, names in os.walk(root):
        for name in names:
            found.append(os.path.relpath(os.path.join(dirpath, name), root).replace(os.sep, '/'))
    return sorted(found)

import json
import os

import pytest

from raw_processor import config
from raw_processor.config import DirectoryStore, default_config_path, normalize_folder
from raw_processor.errors import UserError


def test_default_path_uses_config_home(isolated_config):
    assert default_config_path().startswith(str(isolated_config))
    assert default_config_path().endswith(os.path.join('raw_processor', 'directories.json'))


def test_missing_file_means_no_directories(tmp_path):
    store = DirectoryStore(str(tmp_path / 'nope' / 'dirs.json'))
    assert store.directories == {}
    assert not (tmp_path / 'nope').exists()  # loading never creates anything


def test_add_and_remove_persist(tmp_path):
    path = tmp_path / 'sub' / 'dirs.json'
    DirectoryStore(str(path)).add('pics', '/photos')
    assert json.loads(path.read_text()) == {'pics': '/photos'}
    assert not (tmp_path / 'sub' / 'dirs.json.tmp').exists()
    store = DirectoryStore(str(path))
    store.remove('pics')
    assert DirectoryStore(str(path)).directories == {}


@pytest.mark.parametrize('content', ['{broken', '["a", "b"]', '{"a": 1}', ''])
def test_damaged_file_gives_clear_error(tmp_path, content):
    path = tmp_path / 'dirs.json'
    path.write_text(content)
    with pytest.raises(UserError, match='Fix or delete'):
        DirectoryStore(str(path))


def test_legacy_file_is_migrated(tmp_path, monkeypatch, capsys):
    legacy = tmp_path / 'cache' / 'dir_store.json'
    legacy.parent.mkdir()
    legacy.write_text(json.dumps({'old': '/photos'}))
    monkeypatch.setattr(config, 'LEGACY_CONFIG_PATHS', [str(tmp_path / 'missing.json'), str(legacy)])
    new = tmp_path / 'new' / 'directories.json'

    assert DirectoryStore(str(new), migrate_legacy=True).directories == {'old': '/photos'}
    assert json.loads(new.read_text()) == {'old': '/photos'}
    assert legacy.exists()  # the old file is left alone
    assert 'Moved your saved directories' in capsys.readouterr().out


def test_no_migration_unless_asked(tmp_path, monkeypatch):
    legacy = tmp_path / 'dir_store.json'
    legacy.write_text(json.dumps({'old': '/photos'}))
    monkeypatch.setattr(config, 'LEGACY_CONFIG_PATHS', [str(legacy)])
    assert DirectoryStore(str(tmp_path / 'new.json')).directories == {}


@pytest.mark.parametrize('text', ['  "{p}"  ', "'{p}'", '{p}'])
def test_normalize_folder_strips_quotes_and_spaces(tmp_path, text):
    assert normalize_folder(text.format(p=tmp_path)) == str(tmp_path)


def test_normalize_folder_expands_home():
    assert normalize_folder('~/x') == os.path.join(os.path.expanduser('~'), 'x')

import json

import pytest

from raw_processor import __version__
from raw_processor.cli import main


@pytest.fixture
def cli(tmp_path):
    config = tmp_path / 'dirs.json'
    return lambda *args: main(['--config', str(config), *args]), config


def test_version(capsys):
    with pytest.raises(SystemExit) as exit_info:
        main(['--version'])
    assert exit_info.value.code == 0 and __version__ in capsys.readouterr().out


def test_add_list_remove(cli, tmp_path, capsys):
    run, config = cli
    (tmp_path / 'Pictures').mkdir()
    assert run('add', str(tmp_path / 'Pictures')) == 0
    assert json.loads(config.read_text()) == {'Pictures': str(tmp_path / 'Pictures')}
    assert run('add', str(tmp_path / 'Pictures'), '--name', 'Other') == 0
    assert 'already saved as "Pictures"' in capsys.readouterr().out
    assert run('list') == 0 and 'Pictures:' in capsys.readouterr().out
    assert run('remove', 'Pictures') == 0
    assert json.loads(config.read_text()) == {}


@pytest.mark.parametrize('args, message', [
    (['add', '/definitely/not/here'], 'Not a folder'),
    (['remove', 'nope'], 'No saved directory'),
    (['convert'], 'No saved directories'),
    (['convert', 'nosuch'], 'neither a saved directory'),
    (['convert', '.', '--quality', '0'], '--quality must be'),
    (['convert', '.', '--jobs', '0'], '--jobs must be'),
])
def test_user_errors_exit_2(cli, args, message, capsys):
    run, _ = cli
    assert run(*args) == 2
    assert message in capsys.readouterr().err


def test_damaged_config_exits_2(cli, capsys):
    run, config = cli
    config.write_text('{nope')
    assert run('list') == 2
    assert 'Fix or delete' in capsys.readouterr().err


def test_convert_saved_name_and_flags(cli, tmp_path, make_raw, make_file):
    run, _ = cli
    folder = tmp_path / 'lib' / 'shoot' / 'compressor'
    make_raw(folder / 'a.NEF')
    run('add', str(tmp_path / 'lib'), '--name', 'lib')

    assert run('convert', 'lib', '--dry-run') == 0
    assert not (folder.parent / 'memories').exists()

    assert run('convert', 'lib', '--keep-originals') == 0
    assert (folder / 'a.NEF').exists() and (folder.parent / 'memories' / '2019-07' / 'a.jpg').exists()

    make_raw(folder / 'b.NEF', seed=1)
    assert run('convert', 'lib', '--delete-originals') == 0
    assert (folder / 'a.NEF').exists()  # skipped because its JPEG already existed
    assert not (folder / 'b.NEF').exists()  # verified in this run

    make_file(folder / 'bad.NEF', b'junk')
    assert run('convert', str(folder), '--delete-originals') == 1  # a path works too
    assert (folder / 'bad.NEF').exists()


def test_convert_keeps_originals_when_not_interactive(cli, tmp_path, make_raw, monkeypatch):
    run, _ = cli
    make_raw(tmp_path / 'shoot' / 'compressor' / 'a.NEF')
    monkeypatch.setattr('sys.stdin.isatty', lambda: False)
    assert run('convert', str(tmp_path / 'shoot')) == 0
    assert (tmp_path / 'shoot' / 'compressor' / 'a.NEF').exists()


def test_ctrl_c_and_ctrl_d_exit_cleanly(cli, monkeypatch, capsys):
    run, _ = cli
    for error in (KeyboardInterrupt, EOFError):
        def interrupted(prompt=''):
            raise error
        monkeypatch.setattr('builtins.input', interrupted)
        assert run() == 130
        assert 'Cancelled' in capsys.readouterr().out

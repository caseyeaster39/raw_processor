import builtins
import json

from raw_processor.cli import main

from .conftest import files_under


def scripted(monkeypatch, replies):
    replies = iter(replies)
    prompts = []

    def fake_input(prompt=''):
        prompts.append(prompt)
        return next(replies)
    monkeypatch.setattr(builtins, 'input', fake_input)
    return prompts


def test_full_session(tmp_path, make_raw, monkeypatch, capsys):
    lib = tmp_path / 'lib'
    for shoot in ['s1', 's2', 's3']:
        make_raw(lib / shoot / 'compressor' / 'a.NEF')
    config = tmp_path / 'dirs.json'
    scripted(monkeypatch, [
        str(tmp_path / 'missing'), f'"{lib}"', '',  # first run: bad path, then quoted path, default name
        '9',                                        # invalid menu choice
        '2', 'a',                                   # dry run of everything
        '1', '1-x', '1 3', 'y',                     # convert 1 and 3 (after a bad selection), delete
        '4', 'nope', 'lib',                         # remove (after a wrong name)
        '5',
    ])

    assert main(['--config', str(config)]) == 0

    out = capsys.readouterr().out
    assert "doesn't exist" in out and 'Please enter a number' in out
    assert 'Dry run' in out and 'Invalid selection' in out and 'Deleted 2 file(s)' in out
    assert files_under(lib) == [
        's1/memories/2019-07/a.jpg', 's2/compressor/a.NEF', 's3/memories/2019-07/a.jpg']
    assert json.loads(config.read_text()) == {}


def test_first_run_can_be_declined(tmp_path, monkeypatch, capsys):
    scripted(monkeypatch, [''])
    assert main(['--config', str(tmp_path / 'dirs.json')]) == 0
    assert 'No saved directories, exiting' in capsys.readouterr().out
    assert not (tmp_path / 'dirs.json').exists()


def test_no_compressor_folders_explains_what_to_do(tmp_path, monkeypatch, capsys):
    (tmp_path / 'lib').mkdir()
    config = tmp_path / 'dirs.json'
    config.write_text(json.dumps({'lib': str(tmp_path / 'lib')}))
    scripted(monkeypatch, ['1', '5'])
    assert main(['--config', str(config)]) == 0
    assert 'Create a folder named "compressor"' in capsys.readouterr().out

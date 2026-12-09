import builtins
import os
import time

import pytest
from PIL import Image

from raw_processor.batch import run_batch
from raw_processor.converter import convert_job
from raw_processor.metadata import TAG_EXIF_IFD
from raw_processor.planning import plan_folder

from .conftest import files_under


@pytest.fixture
def shoot(tmp_path, make_raw, make_file):
    folder = tmp_path / 'shoot' / 'compressor'
    make_raw(folder / 'a.NEF')
    make_raw(folder / 'b.dng', seed=1)
    make_raw(folder / 'nodate.DNG', taken=None, with_exif=False)
    make_file(folder / 'bad.CR2', b'not a raw file')
    for name in ['a.xmp', 'b.dng.xmp', 'bad.xmp', 'orphan.xmp', 'notes.txt']:
        make_file(folder / name)
    return folder


def answer(monkeypatch, *replies):
    replies = iter(replies)
    monkeypatch.setattr(builtins, 'input', lambda prompt='': next(replies))


@pytest.mark.parametrize('jobs', [1, 3])
def test_converts_and_deletes_only_what_succeeded(shoot, jobs):
    ok = run_batch([str(shoot)], jobs=jobs, delete_mode='yes')

    assert ok is False  # bad.CR2 failed
    assert files_under(shoot.parent) == [
        'compressor/bad.CR2', 'compressor/bad.xmp', 'compressor/notes.txt', 'compressor/orphan.xmp',
        'memories/2019-07/a.jpg', 'memories/2019-07/b.jpg', 'memories/undated/nodate.jpg']


def test_output_jpg_has_exif_and_quality(shoot):
    run_batch([str(shoot)], quality=80, delete_mode='no')
    with Image.open(shoot.parent / 'memories' / '2019-07' / 'a.jpg') as jpg:
        assert jpg.format == 'JPEG' and jpg.size == (64, 48)
        assert jpg.getexif().get_ifd(TAG_EXIF_IFD)[0x9003] == '2019:07:14 10:22:33'


def test_keep_mode_deletes_nothing(shoot, capsys):
    before = files_under(shoot)
    run_batch([str(shoot)], delete_mode='no')
    assert files_under(shoot) == before
    assert 'Kept all RAW files' in capsys.readouterr().out


@pytest.mark.parametrize('replies, deleted', [(['y'], True), (['n'], False), (['maybe', 'yes'], True)])
def test_ask_mode_asks_once(shoot, monkeypatch, replies, deleted):
    answer(monkeypatch, *replies)
    run_batch([str(shoot)], delete_mode='ask')
    assert (shoot / 'a.NEF').exists() is not deleted
    assert (shoot / 'bad.CR2').exists()


def test_dry_run_changes_nothing(shoot, capsys):
    before = files_under(shoot.parent)
    assert run_batch([str(shoot)], dry_run=True, delete_mode='yes') is True
    assert files_under(shoot.parent) == before
    out = capsys.readouterr().out
    assert 'Dry run' in out and 'a.NEF -> memories' in out and 'Total: 4 RAW file(s)' in out


def test_rerun_skips_earlier_output(shoot, capsys):
    run_batch([str(shoot)], delete_mode='no')
    capsys.readouterr()
    run_batch([str(shoot)], delete_mode='yes')
    out = capsys.readouterr().out
    assert 'Skipped and kept 2 RAW file(s) with matching JPEGs' in out
    # Dated photos are recognized and not duplicated. A photo with no capture time can't be
    # matched to its earlier JPG, so it is converted again under a new name (known limitation).
    assert files_under(shoot.parent / 'memories') == [
        '2019-07/a.jpg', '2019-07/b.jpg', 'undated/nodate.jpg', 'undated/nodate_1.jpg']
    assert (shoot / 'a.NEF').exists()
    assert (shoot / 'a.xmp').exists()
    assert (shoot / 'b.dng').exists()
    assert (shoot / 'b.dng.xmp').exists()
    assert not (shoot / 'nodate.DNG').exists()


@pytest.mark.parametrize('dry_run', [False, True])
def test_false_jpeg_match_keeps_raw_and_sidecar(tmp_path, make_raw, make_file, capsys, dry_run):
    shoot = tmp_path / 'shoot' / 'compressor'
    raw = shoot / 'a.DNG'
    sidecar = shoot / 'a.xmp'
    make_raw(raw, seed=1)
    make_file(sidecar, b'original sidecar')
    other_raw = tmp_path / 'other' / 'a.DNG'
    make_raw(other_raw, seed=2)
    assert raw.read_bytes() != other_raw.read_bytes()

    jpeg = shoot.parent / 'memories' / '2019-07' / 'a.jpg'
    result, error = convert_job(str(other_raw), str(jpeg), 90)
    assert error is None and result == str(jpeg)
    before = raw.read_bytes(), sidecar.read_bytes(), jpeg.read_bytes()

    job, = plan_folder(str(shoot), set()).jobs
    assert job.already_done and job.result_path == str(jpeg)

    assert run_batch([str(shoot)], dry_run=dry_run, delete_mode='yes') is True
    if dry_run:
        assert '.xmp sidecar file(s)' not in capsys.readouterr().out
    assert (raw.read_bytes(), sidecar.read_bytes(), jpeg.read_bytes()) == before


def test_existing_jpgs_are_never_overwritten(shoot, make_file):
    make_file(shoot.parent / 'memories' / '2019-07' / 'a.jpg', b'precious')
    run_batch([str(shoot)], delete_mode='no')
    assert (shoot.parent / 'memories' / '2019-07' / 'a.jpg').read_bytes() == b'precious'
    assert (shoot.parent / 'memories' / '2019-07' / 'a_1.jpg').exists()


def test_failed_conversion_leaves_no_partial_file(tmp_path, make_file):
    bad = make_file(tmp_path / 'bad.NEF', b'junk')
    target = tmp_path / 'out' / 'bad.jpg'
    path, error = convert_job(bad, str(target), 90)
    assert path is None and 'not a readable RAW file' in error
    assert not target.exists() and not (tmp_path / 'out' / 'bad.jpg.part').exists()


def test_nothing_to_do(tmp_path, capsys):
    (tmp_path / 'compressor').mkdir()
    assert run_batch([str(tmp_path / 'compressor')]) is True
    assert 'No RAW files found' in capsys.readouterr().out


def test_file_that_appears_after_planning_is_not_overwritten(tmp_path, make_raw, make_file):
    # Simulates another program (or a second run) creating the JPG between planning and saving.
    raw = make_raw(tmp_path / 'compressor' / 'a.NEF')
    target = tmp_path / 'memories' / 'a.jpg'
    make_file(target, b'written by someone else')
    path, error = convert_job(raw, str(target), 90)
    assert error is None and path == str(tmp_path / 'memories' / 'a_1.jpg')
    assert target.read_bytes() == b'written by someone else'


def test_failed_move_leaves_no_empty_or_partial_files(tmp_path, make_raw, monkeypatch):
    raw = make_raw(tmp_path / 'compressor' / 'a.NEF')
    out = tmp_path / 'memories'

    def broken_replace(src, dst):
        raise OSError(28, 'No space left on device')
    monkeypatch.setattr('raw_processor.converter.os.replace', broken_replace)
    path, error = convert_job(raw, str(out / 'a.jpg'), 90)
    assert path is None and 'No space left' in error
    assert files_under(out) == []


def _age(path, hours=2):
    old = time.time() - hours * 3600
    os.utime(path, (old, old))


def test_retry_after_crash_cleans_up_and_reuses_names(tmp_path, make_raw, make_file):
    # The state a hard crash can leave: an unfinished temp file and an empty claimed name.
    folder = tmp_path / 'shoot' / 'compressor'
    make_raw(folder / 'a.NEF')
    make_raw(folder / 'b.NEF', seed=1)
    month = tmp_path / 'shoot' / 'memories' / '2019-07'
    for leftover, content in [('.raw_processor-x1.part', b'partial'), ('a.jpg', b'')]:
        _age(make_file(month / leftover, content))
    fresh = make_file(month / '.raw_processor-other-run.part', b'still being written')

    run_batch([str(folder)], delete_mode='no')

    assert files_under(month) == ['.raw_processor-other-run.part', 'a.jpg', 'b.jpg']
    assert os.path.getsize(month / 'a.jpg') > 0
    assert open(fresh, 'rb').read() == b'still being written'


def test_dry_run_reports_leftovers_without_removing(tmp_path, make_raw, make_file, capsys):
    folder = tmp_path / 'shoot' / 'compressor'
    make_raw(folder / 'a.NEF')
    leftover = make_file(tmp_path / 'shoot' / 'memories' / '2019-07' / 'a.jpg', b'')
    _age(leftover)
    run_batch([str(folder)], dry_run=True)
    assert os.path.exists(leftover)
    assert 'Would remove 1 unfinished file(s)' in capsys.readouterr().out


def test_temp_files_use_a_recognizable_name(tmp_path, make_raw, monkeypatch):
    raw = make_raw(tmp_path / 'compressor' / 'a.NEF')
    seen = []
    real_replace = os.replace
    monkeypatch.setattr('raw_processor.converter.os.replace',
                        lambda src, dst: (seen.append(os.path.basename(src)), real_replace(src, dst)))
    convert_job(raw, str(tmp_path / 'memories' / 'a.jpg'), 90)
    assert seen[0].startswith('.raw_processor-') and seen[0].endswith('.part')

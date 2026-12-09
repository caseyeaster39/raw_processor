import os

import pytest

from raw_processor.discovery import discover, find_compressor_folders, is_raw_file


@pytest.mark.parametrize('name, expected', [
    ('a.NEF', True), ('a.nef', True), ('a.Cr3', True), ('a.dng', True), ('a.ARW', True),
    ('a.jpg', False), ('a.xmp', False), ('nef', False), ('a.NEF.xmp', False),
])
def test_is_raw_file(name, expected):
    assert is_raw_file(name) is expected


def make_tree(root, *folders):
    for folder in folders:
        os.makedirs(os.path.join(root, folder), exist_ok=True)


def rel(root, paths):
    return [os.path.relpath(p, root).replace(os.sep, '/') for p in paths]


def test_finds_compressor_folders_at_any_depth_and_case(tmp_path):
    make_tree(tmp_path, 'a/compressor', 'b/Compressor', 'c/deep/er/COMPRESSOR', 'd/other')
    (tmp_path / 'e').mkdir()
    (tmp_path / 'e' / 'compressor').write_text('a file, not a folder')
    assert rel(tmp_path, find_compressor_folders(str(tmp_path), [])) == [
        'a/compressor', 'b/Compressor', 'c/deep/er/COMPRESSOR']


def test_skips_hidden_folders_and_does_not_search_inside_compressor(tmp_path):
    make_tree(tmp_path, '.hidden/compressor', 'a/compressor/compressor')
    assert rel(tmp_path, find_compressor_folders(str(tmp_path), [])) == ['a/compressor']


def test_target_can_be_a_compressor_folder(tmp_path):
    make_tree(tmp_path, 'x/compressor')
    target = str(tmp_path / 'x' / 'compressor')
    assert find_compressor_folders(target, []) == [target]


def test_does_not_follow_symlink_loops(tmp_path):
    make_tree(tmp_path, 'a/compressor')
    try:
        os.symlink(tmp_path, tmp_path / 'a' / 'loop', target_is_directory=True)
    except OSError:
        pytest.skip('symlinks not permitted here')
    assert rel(tmp_path, find_compressor_folders(str(tmp_path), [])) == ['a/compressor']


def test_discover_skips_empty_folders_and_dedupes_overlaps(tmp_path, make_file):
    make_file(tmp_path / 'lib' / 'trip' / 'compressor' / 'a.NEF')
    make_file(tmp_path / 'lib' / 'party' / 'compressor' / 'notes.txt')
    lib, trip = str(tmp_path / 'lib'), str(tmp_path / 'lib' / 'trip')
    groups = discover([('lib', lib), ('again', lib), ('trip', trip)], [])
    assert [(label, rel(tmp_path, folders)) for label, folders in groups] == [
        ('lib', ['lib/trip/compressor']), ('again', []), ('trip', [])]


def test_discover_warns_about_missing_directories(tmp_path):
    warnings = []
    assert discover([('gone', str(tmp_path / 'unplugged'))], warnings) == []
    assert 'gone' in warnings[0] and 'drive connected' in warnings[0]

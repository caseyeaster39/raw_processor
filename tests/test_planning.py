import os

from raw_processor.planning import claim_path, find_sidecars_to_delete, plan_folder, unique_path


def test_unique_path_never_reuses_a_name(tmp_path):
    taken = tmp_path / 'a.jpg'
    taken.write_text('x')
    assert unique_path(str(tmp_path / 'b.jpg')) == str(tmp_path / 'b.jpg')
    assert unique_path(str(taken)) == str(tmp_path / 'a_1.jpg')
    assert unique_path(str(taken), reserved={str(tmp_path / 'a_1.jpg')}) == str(tmp_path / 'a_2.jpg')


def names(plan, root):
    return [(os.path.basename(j.raw_path), os.path.relpath(j.jpg_path, root).replace(os.sep, '/'),
             j.already_done) for j in plan.jobs]


def test_plan_sorts_by_month_and_avoids_clashes(tmp_path, make_raw, make_file):
    folder = tmp_path / 'shoot' / 'compressor'
    make_raw(folder / 'IMG_1.NEF')
    make_raw(folder / 'IMG_1.DNG')                  # same name, different format
    make_raw(folder / 'old.dng', taken='2001:02:03 04:05:06')
    make_raw(folder / 'nodate.dng', taken=None, with_exif=False)
    make_file(folder / 'notes.txt')
    make_file(tmp_path / 'shoot' / 'memories' / '2019-07' / 'IMG_1.jpg', b'someone else')

    plan = plan_folder(str(folder), set())

    assert names(plan, tmp_path / 'shoot') == [
        ('IMG_1.DNG', 'memories/2019-07/IMG_1_1.jpg', False),
        ('IMG_1.NEF', 'memories/2019-07/IMG_1_2.jpg', False),
        ('nodate.dng', 'memories/undated/nodate.jpg', False),
        ('old.dng', 'memories/2001-02/old.jpg', False),
    ]
    assert not (tmp_path / 'shoot' / 'memories' / 'undated').exists()  # planning changes nothing


def test_plan_recognizes_earlier_output(tmp_path, make_raw):
    from raw_processor.converter import convert_one
    folder = tmp_path / 'compressor'
    raw = make_raw(folder / 'a.dng')
    earlier = convert_one(raw, str(tmp_path / 'memories' / '2019-07' / 'a.jpg'), 90)

    plan = plan_folder(str(folder), set())
    assert plan.jobs[0].already_done and plan.jobs[0].result_path == earlier

    # A different photo that happens to have the same file name is not mistaken for it.
    os.remove(raw)
    make_raw(folder / 'a.dng', taken='2019:07:20 12:00:00')
    plan = plan_folder(str(folder), set())
    assert not plan.jobs[0].already_done
    assert plan.jobs[0].jpg_path.endswith('a_1.jpg')


def test_sidecars_follow_only_converted_raws():
    files = ['a.NEF', 'a.xmp', 'b.NEF', 'b.NEF.XMP', 'c.NEF', 'c.xmp',
             'orphan.xmp', 'd.NEF', 'd.CR2', 'd.xmp', 'notes.txt']
    assert sorted(find_sidecars_to_delete(files, ['a.NEF', 'b.NEF', 'd.NEF'])) == ['a.xmp', 'b.NEF.XMP']
    assert sorted(find_sidecars_to_delete(files, ['d.NEF', 'd.CR2'])) == ['d.xmp']


def test_claim_path_is_exclusive(tmp_path):
    first = claim_path(str(tmp_path / 'a.jpg'))
    second = claim_path(str(tmp_path / 'a.jpg'))
    assert first == str(tmp_path / 'a.jpg') and second == str(tmp_path / 'a_1.jpg')
    assert os.path.getsize(first) == 0

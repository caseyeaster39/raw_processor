import pytest
from PIL import Image

from raw_processor.metadata import (
    TAG_EXIF_IFD, TAG_GPS_IFD, TAG_MAKER_NOTE, TAG_ORIENTATION, build_jpeg_exif, raw_identity,
    read_capture_month, read_exif_tags)


@pytest.mark.parametrize('tags, expected', [
    ({'EXIF DateTimeOriginal': '2019:07:14 10:22:33'}, '2019-07'),
    ({'EXIF DateTimeOriginal': '2019:07:14 10:22:33', 'Image DateTime': '2020:01:01 00:00:00'}, '2019-07'),
    ({'Image DateTime': '2020:12:01 08:00:00'}, '2020-12'),
    ({'EXIF DateTimeOriginal': '0000:00:00 00:00:00', 'Image DateTime': '2021:03:04 05:06:07'}, '2021-03'),
    ({'EXIF DateTimeOriginal': '0000:00:00 00:00:00'}, None),
    ({'EXIF DateTimeOriginal': '2019:13:01 00:00:00'}, None),
    ({'EXIF DateTimeOriginal': 'garbage'}, None),
    ({}, None),
])
def test_read_capture_month(tags, expected):
    assert read_capture_month(tags) == expected


def test_reads_tags_from_a_raw_file(tmp_path, make_raw):
    tags = read_exif_tags(make_raw(tmp_path / 'a.dng'))
    assert read_capture_month(tags) == '2019-07'
    assert raw_identity(tags) == ('2019:07:14 10:22:33', 'TestCam 1')


def test_unreadable_file_gives_no_tags(tmp_path):
    path = tmp_path / 'junk.NEF'
    path.write_bytes(b'not a raw file')
    assert read_capture_month(read_exif_tags(str(path))) is None
    assert raw_identity({}) is None


def test_build_exif_copies_metadata(tmp_path, make_raw):
    raw = make_raw(tmp_path / 'a.dng')
    exif = build_jpeg_exif(raw, read_exif_tags(raw))
    # Round-trip through a real JPG to be sure it is written correctly.
    jpg = tmp_path / 'out.jpg'
    Image.new('RGB', (8, 8)).save(jpg, exif=exif.tobytes())
    written = Image.open(jpg).getexif()
    exif_ifd = written.get_ifd(TAG_EXIF_IFD)
    assert written[0x010F] == 'TestMake' and written[0x0110] == 'TestCam 1'
    assert written[TAG_ORIENTATION] == 1
    assert exif_ifd[0x9003] == '2019:07:14 10:22:33'
    assert exif_ifd[0x8827] == 400 and exif_ifd[0xA434] == 'Test 50mm f/1.8'
    assert float(exif_ifd[0x829A]) == pytest.approx(1 / 250)
    assert TAG_MAKER_NOTE not in exif_ifd
    assert dict(written.get_ifd(TAG_GPS_IFD))[1] == 'N'
    assert 0x0111 not in written  # structural RAW tags (StripOffsets) are not copied


def test_build_exif_falls_back_for_non_tiff_raws(tmp_path):
    path = tmp_path / 'x.RAF'
    path.write_bytes(b'FUJIFILMCCD-RAW ' * 8)
    tags = {'Image Make': 'FUJIFILM', 'EXIF DateTimeOriginal': '2018:01:02 03:04:05'}
    exif = build_jpeg_exif(str(path), tags)
    assert exif[0x010F] == 'FUJIFILM'
    assert exif.get_ifd(TAG_EXIF_IFD)[0x9003] == '2018:01:02 03:04:05'
    assert exif[TAG_ORIENTATION] == 1

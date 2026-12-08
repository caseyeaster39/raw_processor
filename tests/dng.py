"""Write small but real DNG files for tests.

Each file is a little-endian TIFF with a Bayer (CFA) image that LibRaw can decode, plus an
EXIF sub-IFD (capture time, exposure, lens, a fake MakerNote) and a GPS sub-IFD.
"""
import struct

import numpy as np

_TYPES = {'BYTE': (1, 'B'), 'ASCII': (2, None), 'SHORT': (3, 'H'), 'LONG': (4, 'I'),
          'RATIONAL': (5, 'II'), 'UNDEFINED': (7, 'B'), 'SRATIONAL': (10, 'ii')}
_IFD_SPACE = 1024  # bytes reserved for each IFD and its values


def _encode(typ, values):
    if typ == 'ASCII':
        data = values.encode() + b'\0'
        return data, len(data)
    fmt = _TYPES[typ][1]
    if typ in ('RATIONAL', 'SRATIONAL'):
        return b''.join(struct.pack('<' + fmt, *v) for v in values), len(values)
    return struct.pack(f'<{len(values)}{fmt}', *values), len(values)


def _ifd(entries, offset):
    entries = sorted(entries)
    data_offset = offset + 2 + 12 * len(entries) + 4
    table, extra = struct.pack('<H', len(entries)), b''
    for tag, typ, values in entries:
        data, count = _encode(typ, values)
        type_id = _TYPES[typ][0]
        if len(data) <= 4:
            table += struct.pack('<HHI', tag, type_id, count) + data.ljust(4, b'\0')
        else:
            table += struct.pack('<HHII', tag, type_id, count, data_offset + len(extra))
            extra += data + (b'\0' if len(data) % 2 else b'')
    block = table + struct.pack('<I', 0) + extra
    assert len(block) <= _IFD_SPACE
    return block.ljust(_IFD_SPACE, b'\0')


def write_dng(path, taken='2019:07:14 10:22:33', model='TestCam 1', with_exif=True,
              with_gps=True, width=64, height=48, seed=0):
    """Write a DNG. `taken=None` leaves out every date tag."""
    ifd0_at, exif_at, gps_at = 8, 8 + _IFD_SPACE, 8 + 2 * _IFD_SPACE
    pixels_at = 8 + 3 * _IFD_SPACE
    pixels = np.random.default_rng(seed).integers(1000, 3000, (height, width)).astype('<u2').tobytes()
    ifd0 = [
        (254, 'LONG', [0]), (256, 'LONG', [width]), (257, 'LONG', [height]),
        (258, 'SHORT', [16]), (259, 'SHORT', [1]), (262, 'SHORT', [32803]),
        (271, 'ASCII', 'TestMake'), (272, 'ASCII', model), (273, 'LONG', [pixels_at]),
        (274, 'SHORT', [1]), (277, 'SHORT', [1]), (278, 'LONG', [height]),
        (279, 'LONG', [len(pixels)]), (284, 'SHORT', [1]),
        (33421, 'SHORT', [2, 2]), (33422, 'BYTE', [0, 1, 1, 2]),
        (50706, 'BYTE', [1, 4, 0, 0]), (50708, 'ASCII', model),
        (50721, 'SRATIONAL', [(1, 1), (0, 1), (0, 1), (0, 1), (1, 1), (0, 1), (0, 1), (0, 1), (1, 1)]),
        (50728, 'RATIONAL', [(1, 2), (1, 1), (1, 2)]), (50778, 'SHORT', [21]),
    ]
    if taken:
        ifd0.append((306, 'ASCII', taken))
    if with_exif:
        ifd0.append((34665, 'LONG', [exif_at]))
    if with_gps:
        ifd0.append((34853, 'LONG', [gps_at]))
    exif = [(33434, 'RATIONAL', [(1, 250)]), (33437, 'RATIONAL', [(28, 10)]),
            (34855, 'SHORT', [400]), (42036, 'ASCII', 'Test 50mm f/1.8'),
            (37500, 'UNDEFINED', [7] * 300)]  # MakerNote
    if taken:
        exif.append((36867, 'ASCII', taken))
    gps = [(1, 'ASCII', 'N'), (2, 'RATIONAL', [(45, 1), (30, 1), (0, 1)])]

    with open(path, 'wb') as fout:
        fout.write(b'II*\0' + struct.pack('<I', ifd0_at))
        fout.write(_ifd(ifd0, ifd0_at) + _ifd(exif, exif_at) + _ifd(gps, gps_at))
        fout.write(pixels)
    return path

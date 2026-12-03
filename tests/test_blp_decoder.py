"""BLP1 JPEG framing and channel-order regressions (no Blender required)."""
import importlib.util
import io
import os
import struct
import sys
from collections import namedtuple
from unittest.mock import MagicMock, patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
try:
    from PIL import Image
    from PIL.JpegImagePlugin import JpegImageFile
    HAS_PILLOW = True
except ImportError:
    HAS_PILLOW = False
    # Only the framing/fake-decode tests run without Pillow.
    import types
    pil = types.ModuleType('PIL')
    pil.Image, pil.ImageOps = MagicMock(), MagicMock()
    jpeg = types.ModuleType('PIL.JpegImagePlugin')
    jpeg.JpegImageFile = object
    sys.modules.update({'PIL': pil, 'PIL.Image': pil.Image,
                        'PIL.ImageOps': pil.ImageOps, 'PIL.JpegImagePlugin': jpeg})
spec = importlib.util.spec_from_file_location(
    'wc3_blp_test', os.path.join(ROOT, 'io_scene_warcraft_3', 'blp.py'))
blp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(blp)


def synthetic_jpeg(component_ids):
    ids = tuple(component_ids)
    payload = bytes([8, 0, 1, 0, 1, len(ids)])
    payload += b''.join(bytes((cid, 0x11, 0)) for cid in ids)
    return b'\xff\xd8\xff\xc0' + struct.pack('>H', len(payload) + 2) + payload + b'\xff\xd9'


def make_blp(jpeg, alpha_bits=8, width=1, height=1):
    return (b'BLP1' + struct.pack('<6I', 0, alpha_bits, width, height, 4, 1)
            + struct.pack('<16I', 160, *([0] * 15))
            + struct.pack('<16I', len(jpeg), *([0] * 15))
            + struct.pack('<I', 0) + jpeg)


def test_component_ids_are_read_from_sof():
    for ids in ((1, 2, 3, 4), (0, 1, 2, 3), (1, 2, 3)):
        assert blp._jpeg_component_ids(synthetic_jpeg(ids)) == ids
    for data in (b'', b'bad jpeg', b'\xff\xd8\xff\xc0\x00\x40', synthetic_jpeg((1, 2, 3, 4))[:12]):
        assert blp._jpeg_component_ids(data) is None


def test_layout_matches_godot_not_component_id_conjecture():
    for ids in ((1, 2, 3, 4), (0, 1, 2, 3)):
        assert blp.jpeg_channel_layout(ids) == ('bgra', False)
    assert blp.jpeg_channel_layout((1, 2, 3)) is None


def test_raw_jpeg_ignores_only_adobe_color_transform():
    adobe = b'\xff\xee\x00\x0eAdobe\x00\x64\x00\x00\x00\x00\x02'
    keep = b'\xff\xe1\x00\x07Exif!'
    scan = b'\xff\xda\x00\x02entropy' + adobe + b'\xff\xd9'
    data = b'\xff\xd8' + keep + adobe + scan
    assert blp._jpeg_without_adobe_transform(data) == b'\xff\xd8' + keep + scan
    for malformed in (b'', b'not jpeg', b'\xff\xd8\xff\xee\x00\x40Adobe'):
        assert blp._jpeg_without_adobe_transform(malformed) == malformed


def test_decode_requests_non_inverted_pillow_planes():
    Tile = namedtuple('Tile', 'codec_name extents offset args')

    class FakeJpeg:
        mode = 'CMYK'
        tile_type = tuple
        def __init__(self, stream):
            parts = ('jpeg', (0, 0, 1, 1), 0, ('CMYK;I', ''))
            self.tile = [parts if self.tile_type is tuple else self.tile_type(*parts)]
        def split(self):
            tile = self.tile[0]
            args = tile.args if hasattr(tile, 'args') else tile[3]
            assert args == ('CMYK', ''), 'disable Pillow Adobe auto-inversion before decoding'
            return ('B', 'G', 'R', 'A')

    class FakeImage:
        @staticmethod
        def new(*args):
            return 'OPAQUE'
        @staticmethod
        def merge(mode, channels):
            return tuple(channels)

    for tile_type in (tuple, Tile):
        FakeJpeg.tile_type = tile_type
        with patch.object(blp, 'JpegImageFile', FakeJpeg), patch.object(blp, 'Image', FakeImage):
            for ids in ((1, 2, 3, 4), (0, 1, 2, 3)):
                assert blp.decode_blp(make_blp(synthetic_jpeg(ids))) == ('R', 'G', 'B', 'A')
                assert blp.decode_blp(make_blp(synthetic_jpeg(ids), 0)) == ('R', 'G', 'B', 'OPAQUE')


def test_real_jpeg_planes():
    if not HAS_PILLOW:
        print('SKIP real JPEG: run this test in Blender bundled Python for Pillow coverage')
        return
    buffer = io.BytesIO()
    Image.new('CMYK', (8, 8), (40, 80, 160, 0)).save(buffer, 'JPEG', quality=100, subsampling=0)
    original = buffer.getvalue()
    app14 = original.find(b'\xff\xee\x00\x0eAdobe')
    assert app14 >= 0, 'fixture encoder must include an Adobe APP14 marker'
    # wc3render strips Adobe APP metadata: the four planes are literal B,G,R,A,
    # regardless of whether a JPEG encoder labels the components CMYK or YCCK.
    for transform in (None, 0, 2):
        data = bytearray(original)
        if transform is None:
            del data[app14:app14 + 16]
        else:
            data[app14 + 15] = transform
        for ids in ((0, 1, 2, 3), (1, 2, 3, 4)):
            jpeg = bytearray(data)
            for marker, start, stride in ((b'\xff\xc0', 10, 3), (b'\xff\xda', 5, 2)):
                offset = jpeg.index(marker)
                for index, component in enumerate(ids):
                    jpeg[offset + start + index * stride] = component
            pixels = blp.decode_blp(make_blp(bytes(jpeg), width=8, height=8))
            assert all(abs(a - b) <= 2 for a, b in zip(pixels.getpixel((0, 0)), (95, 175, 215, 255))), (transform, pixels.getpixel((0, 0)))
            pixels = blp.decode_blp(make_blp(bytes(jpeg), 0, 8, 8))
            assert pixels.getpixel((0, 0))[3] == 255


if __name__ == '__main__':
    test_component_ids_are_read_from_sof()
    test_layout_matches_godot_not_component_id_conjecture()
    test_raw_jpeg_ignores_only_adobe_color_transform()
    test_decode_requests_non_inverted_pillow_planes()
    test_real_jpeg_planes()
    print('PASS BLP decoder')

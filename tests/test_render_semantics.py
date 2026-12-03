"""Pure Python regression tests for WC3 render semantics.

These tests intentionally avoid Blender and exercise the decoder/material mapping helpers.
"""
import os
import sys
import types
from unittest.mock import MagicMock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

# blp.py imports Pillow at module scope; the helper tests do not require decoding.
for name in ('bpy', 'bpy.props', 'bpy.types', 'bpy.utils', 'bpy_extras', 'bpy_extras.io_utils', 'mathutils', 'bmesh'):
    sys.modules.setdefault(name, MagicMock())
if 'io_scene_warcraft_3' not in sys.modules:
    package = types.ModuleType('io_scene_warcraft_3')
    package.__path__ = [os.path.join(ROOT, 'io_scene_warcraft_3')]
    sys.modules['io_scene_warcraft_3'] = package
if 'PIL' not in sys.modules:
    pil = types.ModuleType('PIL')
    pil.Image = MagicMock()
    pil.ImageOps = MagicMock()
    jpeg = types.ModuleType('PIL.JpegImagePlugin')
    jpeg.JpegImageFile = object
    sys.modules['PIL'] = pil
    sys.modules['PIL.Image'] = pil.Image
    sys.modules['PIL.ImageOps'] = pil.ImageOps
    sys.modules['PIL.JpegImagePlugin'] = jpeg

from io_scene_warcraft_3 import blp  # noqa: E402


def check(condition, message):
    if not condition:
        raise AssertionError(message)


def test_jpeg_channel_layouts():
    # The Godot adapter treats both sets of component IDs as literal BGRA.
    check(blp.jpeg_channel_layout((1, 2, 3, 4)) == ('bgra', False),
          'BGRA JPEG planes must not depend on component names')
    check(blp.jpeg_channel_layout((0, 1, 2, 3)) == ('bgra', False),
          'Pillow inversion must be disabled for all four-plane BLPs')
    check(blp.jpeg_channel_layout((1, 2, 3)) is None,
          'unsupported JPEG component counts must be rejected')


def test_filter_mode_semantics():
    from io_scene_warcraft_3 import importer
    check(abs(importer.WC3_ALPHA_KEY_REF - (75.0 / 255.0)) < 1e-9,
          'alpha key reference must match wc3render')
    expected = {
        0: 'opaque', 1: 'alpha_key', 2: 'blend',
        3: 'add', 4: 'add', 5: 'modulate', 6: 'modulate_2x',
    }
    for mode, name in expected.items():
        check(importer.filter_mode_semantics(mode) == name,
              f'filter mode {mode} mapping')
    check(importer.filter_mode_semantics(999) == 'opaque',
          'unknown filter modes must fail safe to opaque')


def test_material_mode_settings_match_godot():
    from io_scene_warcraft_3 import importer
    expected = {
        0: ('opaque', 'MIX'),
        1: ('alpha_key', 'MIX'),
        2: ('blend', 'MIX'),
        3: ('add', 'ADD'),
        4: ('add', 'ADD'),
        5: ('modulate', 'MULTIPLY'),
        6: ('modulate_2x', 'MULTIPLY_2X'),
    }
    for mode, (family, equation) in expected.items():
        settings = importer.material_mode_settings(mode)
        check(settings['family'] == family, f'filter {mode} family')
        check(settings['equation'] == equation, f'filter {mode} equation')
    check(importer.material_mode_settings(1)['alpha_threshold'] == importer.WC3_ALPHA_KEY_REF,
          'alpha key material setting must use WC3 cutoff')


def test_alpha_key_boundary_is_inclusive():
    from io_scene_warcraft_3 import importer
    # Godot's shader discards only alpha values strictly below 75/255.
    check(not importer.alpha_key_visible(74.0 / 255.0),
          'alpha below WC3 key must be discarded')
    check(importer.alpha_key_visible(75.0 / 255.0),
          'alpha at WC3 key must remain visible')
    check(importer.alpha_key_visible(1.0),
          'opaque alpha must remain visible')


def test_texture_animation_transform_uses_uv_center():
    from io_scene_warcraft_3 import importer
    # Identity leaves UVs unchanged; translation is applied in UV space.
    check(importer.transform_texture_uv((0.0, 0.0), (0.0, 0.0), 0.0,
                                        (1.0, 1.0)) == (0.0, 0.0),
          'identity TXAN must preserve UV')
    center = importer.transform_texture_uv((0.5, 0.5), (0.1, -0.2), 0.0,
                                           (2.0, 0.5))
    check(abs(center[0] - 0.6) < 1e-7 and abs(center[1] - 0.3) < 1e-7,
          'TXAN translation must be measured around UV center')


    # Godot's actual coefficients are R * S (scale first), not S * R.
    import math
    rotated = importer.transform_texture_uv((1.0, 0.5), rotation=math.pi / 2,
                                            scale=(2.0, 0.5))
    check(abs(rotated[0] - 0.5) < 1e-7 and abs(rotated[1] - 1.5) < 1e-7,
          'TXAN non-uniform scale must precede rotation')
    check(importer.transform_texture_uv((0.2, 0.3), scale=(0.0, 0.0)) == (0.2, 0.3),
          'wc3render substitutes unit scale for zero TXAN axes')


if __name__ == '__main__':
    test_jpeg_channel_layouts()
    test_filter_mode_semantics()
    test_material_mode_settings_match_godot()
    test_alpha_key_boundary_is_inclusive()
    test_texture_animation_transform_uses_uv_center()
    print('PASS')

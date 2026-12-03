"""Binary layout regressions for classic and Reforged MDX, no Blender required.

The fixtures follow MPQMaster MdxBinaryReader and mdx-m3-viewer layouts:
MODL is 80-byte name + 260-byte animation filename in every tested version;
TANG counts float4 elements, SKIN counts bytes; collision IDs are 0/1/2/3
for box/plane/sphere/cylinder. HD skinning/shaders are not renderer parity tests.
"""
import os
import struct
import sys
import types
from unittest.mock import MagicMock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
for name in ('bpy', 'bpy.props', 'bpy.types', 'bpy.utils', 'bpy_extras', 'mathutils',
             'bpy.ops', 'bpy.path', 'bpy.app', 'bpy.context'):
    sys.modules.setdefault(name, MagicMock())
package = types.ModuleType('io_scene_warcraft_3')
package.__path__ = [os.path.join(ROOT, 'io_scene_warcraft_3')]
sys.modules['io_scene_warcraft_3'] = package
from io_scene_warcraft_3 import parser
parser.importer.load_warcraft_3_model = lambda model, props: model


def chunk(tag, body):
    return tag.encode('ascii') + struct.pack('<I', len(body)) + body


def gpart(tag, count, data):
    return tag.encode('ascii') + struct.pack('<I', count) + data


def build_geoset(version):
    body = gpart('VRTX', 3, struct.pack('<9f', 0, 0, 0, 1, 0, 0, 0, 1, 0))
    body += gpart('NRMS', 3, struct.pack('<9f', 0, 0, 1, 0, 0, 1, 0, 0, 1))
    body += gpart('PTYP', 1, struct.pack('<I', 4))
    body += gpart('PCNT', 1, struct.pack('<I', 3))
    body += gpart('PVTX', 3, struct.pack('<3H', 0, 1, 2))
    body += gpart('GNDX', 3, bytes((0, 0, 1)))
    body += gpart('MTGC', 2, struct.pack('<2I', 1, 1))
    body += gpart('MATS', 2, struct.pack('<2I', 0, 1))
    body += struct.pack('<3I', 0, 0, 0)
    if version >= 900:
        body += struct.pack('<I', 0) + b'geoset-name'.ljust(80, b'\x00')
    body += struct.pack('<7f', 10., -1, -1, -1, 1, 1, 1)
    body += struct.pack('<I', 0)
    if version >= 900:
        body += gpart('TANG', 3, struct.pack('<12f', *([1.] * 12)))
        body += gpart('SKIN', 24, bytes((0, 1, 0, 0, 255, 0, 0, 0)) * 3)
    body += gpart('UVAS', 1, gpart('UVBS', 3, struct.pack('<6f', 0, 0, 1, 0, .5, 1)))
    return struct.pack('<I', len(body) + 4) + body


def build_material(version, modern_v900=False):
    layer = struct.pack('<5If', 2, 0, 0, 0xffffffff, 0, .25)
    if version >= 900:
        layer += struct.pack('<f', 1.5)
    if version >= 1000 or modern_v900:
        layer += struct.pack('<5f', .3, .4, .5, .6, .7)
    layer += b'KMTA' + struct.pack('<3IIf', 1, 0, 0xffffffff, 100, .5)
    layer = struct.pack('<I', len(layer) + 4) + layer
    material = struct.pack('<2I', 0, 0)
    if version >= 900:
        material += b'Shader_SD'.ljust(80, b'\x00')
    material += b'LAYS' + struct.pack('<I', 1) + layer
    return struct.pack('<I', len(material) + 4) + material


def collision(name, node_id, kind, vertices, radius=None):
    node = name.encode('ascii').ljust(80, b'\x00') + struct.pack('<3I', node_id, 0xffffffff, 0x2000)
    body = struct.pack('<I', len(node) + 4) + node + struct.pack('<I', kind)
    body += b''.join(struct.pack('<3f', *v) for v in vertices)
    if radius is not None:
        body += struct.pack('<f', radius)
    return body


def build_mdx(version):
    model = b'ReforgedModel'.ljust(80, b'\x00') + b'Animations\\test.mdx'.ljust(260, b'\x00')
    model += struct.pack('<7fI', 1, 0, 0, 0, 0, 0, 0, 150)
    geoa = struct.pack('<IfI3fI', 28, 1., 0, .1, .2, .3, 0)
    shapes = collision('sphere', 0, 2, [(1., 2., 3.)], 5.)
    shapes += collision('box', 1, 0, [(0., 0., 0.), (1., 1., 1.)])
    shapes += collision('cylinder', 2, 3, [(0., 0., 0.), (0., 0., 2.)], 3.)
    shapes += collision('plane', 3, 1, [(-1., -1., 0.), (1., 1., 0.)])
    return (b'MDLX' + chunk('VERS', struct.pack('<I', version)) + chunk('MODL', model)
            + chunk('GEOS', build_geoset(version)) + chunk('MTLS', build_material(version))
            + chunk('GEOA', geoa) + chunk('CLID', shapes))


def test_version(version):
    model = parser.parse_mdx(build_mdx(version), None)
    assert model.version == version
    assert model.name == 'ReforgedModel'
    mesh = model.meshes[0]
    assert mesh.triangles == [(0, 1, 2)]
    assert mesh.vertices[1] == (1., 0., 0.)
    assert mesh.uv_sets == [[(0., 1.), (1., 1.), (.5, 0.)]], mesh.uv_sets
    assert mesh.vertex_groups == [[0], [0], [1]], mesh.vertex_groups
    layer = model.materials[0].layers[0]
    assert layer.filter_mode == 2 and abs(layer.alpha - .25) < 1e-6
    assert layer.material_alpha.values == [.5]
    if version >= 900:
        assert model.materials[0].shader == 'Shader_SD'
        assert abs(layer.emissive_gain - 1.5) < 1e-6
    if version >= 1000:
        assert all(abs(a-b) < 1e-6 for a, b in zip(layer.fresnel_color, (.3, .4, .5)))
        assert abs(layer.fresnel_opacity - .6) < 1e-6
        assert abs(layer.fresnel_team_color - .7) < 1e-6
    assert all(abs(a-b) < 1e-6 for a, b in zip(model.geoset_animations[0].color, (.1, .2, .3)))
    shapes = model.collision_shapes
    assert [s.shape_type for s in shapes] == [2, 0, 3, 1]
    assert [len(s.vertices) for s in shapes] == [1, 2, 2, 2]
    assert shapes[0].bounds_radius == 5. and shapes[2].bounds_radius == 3.
    assert shapes[0].vertices == [(1., 2., 3.)]
    print('PASS synthetic MDX v{}'.format(version))


if __name__ == '__main__':
    for version in (900, 1000, 800):
        test_version(version)
    print('PASS 3 version layouts including 4 collision forms')
    # Current mdx-m3-viewer deliberately writes the full 24-byte extension for
    # every version >800, while historical v900 writers emit only emissive gain.
    modern = parser.parse_layers(build_material(900, modern_v900=True)[92:], 900)[0]
    assert modern.material_alpha is not None, 'full v900 fields hid the following KMTA'
    assert modern.material_alpha.values == [.5], modern.material_alpha.values
    assert abs(modern.fresnel_opacity - .6) < 1e-6
    print('PASS modern v900 full layer extension retains following KMTA')

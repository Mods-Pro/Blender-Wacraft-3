"""PRE2 additive texture-alpha regression in a real 96x96 EEVEE EXR.

The particle path uses the source PRE2 enum and vertex colors.  The two cards
are identical except for texture alpha: zero coverage must contribute nothing,
while texture alpha .5 times segment/vertex alpha .5 contributes .25 green.
"""
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace

import bpy

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from io_scene_warcraft_3 import particles


def _image(name, alpha):
    from PIL import Image
    directory=tempfile.mkdtemp(prefix='wc3_pre2_texture_')
    path=os.path.join(directory,name+'.png')
    Image.new('RGBA',(2,2),(0,255,0,round(alpha*255))).save(path)
    image=bpy.data.images.load(path,check_existing=False)
    image.name=name
    image.pack()
    return image


def _emitter(name, mode=1):
    return SimpleNamespace(filter_mode=mode, node=SimpleNamespace(name=name))


def _card(name, material, x):
    mesh = bpy.data.meshes.new(name + 'Mesh')
    mesh.from_pydata(((-.45, -.45, 0), (.45, -.45, 0),
                     (.45, .45, 0), (-.45, .45, 0)), (), ((0, 1, 2, 3),))
    mesh.update()
    uv = mesh.uv_layers.new(name='UVMap')
    for loop in uv.data:
        loop.uv = (0.5, 0.5)
    colors = mesh.color_attributes.new(name='WC3ParticleColor',
                                       type='FLOAT_COLOR', domain='CORNER')
    for color in colors.data:
        color.color = (1.0, 1.0, 1.0, 0.5)
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    obj.location.x = x
    mesh.materials.append(material)
    return obj


class PRE2TextureAlphaRenderTests(unittest.TestCase):
    def setUp(self):
        bpy.ops.object.select_all(action='SELECT')
        bpy.ops.object.delete(use_global=False)
        scene = bpy.context.scene
        scene.render.engine = next(
            key for key in ('BLENDER_EEVEE_NEXT', 'BLENDER_EEVEE')
            if key in scene.render.bl_rna.properties['engine'].enum_items.keys())
        scene.render.resolution_x = scene.render.resolution_y = 96
        scene.render.resolution_percentage = 100
        scene.render.image_settings.file_format = 'OPEN_EXR'
        scene.render.image_settings.color_depth = '32'
        scene.view_settings.view_transform = 'Standard'
        scene.render.film_transparent = False
        world = bpy.data.worlds.new('PRE2TextureAlphaWorld')
        world.use_nodes = True
        world.node_tree.nodes['Background'].inputs['Color'].default_value = (0, 0, 0, 1)
        world.node_tree.nodes['Background'].inputs['Strength'].default_value = 1
        scene.world = world
        camera = bpy.data.objects.new('PRE2TextureAlphaCamera',
                                      bpy.data.cameras.new('PRE2TextureAlphaCamera'))
        scene.collection.objects.link(camera)
        camera.location = (0, 0, 3)
        camera.data.type = 'ORTHO'
        camera.data.ortho_scale = 3.0
        scene.camera = camera

    def test_pre2_mode1_uses_texture_alpha_with_segment_alpha(self):
        zero = particles._new_material(_emitter('zero'), _image('PRE2Zero', 0.0), 0)
        half = particles._new_material(_emitter('half'), _image('PRE2Half', 0.5), 1)
        self.assertEqual(zero['wc3_particle_filter_mode'], 1)
        _card('PRE2ZeroCard', zero, -.6)
        _card('PRE2HalfCard', half, .6)

        scene = bpy.context.scene
        with tempfile.TemporaryDirectory(prefix='wc3_pre2_alpha_') as directory:
            scene.render.filepath = os.path.join(directory, 'pre2_texture_alpha.exr')
            bpy.ops.render.render(write_still=True)
            result = bpy.data.images.load(scene.render.filepath, check_existing=False)
            pixels = list(result.pixels)
            bpy.data.images.remove(result)

        def pixel(x, y=48):
            return pixels[(y * 96 + x) * 4:(y * 96 + x) * 4 + 3]

        zero_pixel, half_pixel = pixel(29), pixel(67)
        print('PRE2_TEXTURE_ALPHA_PIXELS', zero_pixel, half_pixel)
        self.assertLess(max(zero_pixel), 0.01,
                        'texture RGB with alpha 0 must not contribute')
        self.assertAlmostEqual(half_pixel[0], 0.0, delta=.01)
        self.assertAlmostEqual(half_pixel[1], .25, delta=.03,
                               msg='texture alpha .5 * segment alpha .5 must be .25 green')
        self.assertAlmostEqual(half_pixel[2], 0.0, delta=.01)
        self.assertEqual(particles.material_filter_mode(1),3)

    def test_geoset_mode3_still_ignores_texture_alpha(self):
        from io_scene_warcraft_3 import classes, importer
        source=classes.WarCraft3Material();layer=classes.WarCraft3Layer()
        layer.filter_mode=3;layer.shading_flags=0x11;source.layers=[layer]
        mat=importer.create_warcraft3_material(source,0,[_image('GeosetZeroAlpha',0)])
        self.assertEqual(mat['wc3_filter_mode'],3)
        _card('GeosetZeroAlphaCard',mat,0)
        with tempfile.TemporaryDirectory(prefix='wc3_geoset_alpha_') as directory:
            bpy.context.scene.render.filepath=os.path.join(directory,'geoset.exr')
            bpy.ops.render.render(write_still=True)
            im=bpy.data.images.load(bpy.context.scene.render.filepath,check_existing=False)
            green=im.pixels[(48*96+48)*4+1];bpy.data.images.remove(im)
        self.assertAlmostEqual(green,0.,delta=.03,msg='EEVEE premultiplies unconnected-alpha texture Color, do not multiply texture alpha twice')


if __name__ == '__main__':
    unittest.main(argv=[sys.argv[0]], verbosity=2)

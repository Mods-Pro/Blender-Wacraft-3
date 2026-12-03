"""Pixel regression for WC3 additive previews in EEVEE.
Run: blender --background --python-exit-code 1 --python tests/test_effects_render.py
"""
import os
import sys
import unittest

import bpy

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from io_scene_warcraft_3 import classes, importer


class AdditiveRenderTests(unittest.TestCase):
    def test_additive_keeps_emission_and_background(self):
        bpy.ops.object.select_all(action='SELECT')
        bpy.ops.object.delete(use_global=False)
        scene = bpy.context.scene
        scene.render.engine = 'CYCLES' if '--cycles' in sys.argv else next(
            key for key in ('BLENDER_EEVEE_NEXT', 'BLENDER_EEVEE')
            if key in scene.render.bl_rna.properties['engine'].enum_items.keys())
        scene.render.resolution_x = scene.render.resolution_y = 32
        scene.render.resolution_percentage = 100
        scene.render.image_settings.file_format = 'OPEN_EXR'
        scene.view_settings.view_transform = 'Standard'
        world = bpy.data.worlds.new('AdditiveTestWorld')
        world.use_nodes = True
        world.node_tree.nodes['Background'].inputs[0].default_value = (.1, .1, .1, 1)
        world.node_tree.nodes['Background'].inputs[1].default_value = 1
        scene.world = world
        cam = bpy.data.objects.new('AdditiveTestCamera', bpy.data.cameras.new('AdditiveTestCamera'))
        scene.collection.objects.link(cam)
        cam.location = (0, 0, 3)
        cam.data.type = 'ORTHO'
        cam.data.ortho_scale = 2
        scene.camera = cam
        bpy.ops.mesh.primitive_plane_add(size=1)
        obj = bpy.context.object
        source = classes.WarCraft3Material()
        layer = classes.WarCraft3Layer()
        layer.filter_mode = 3
        layer.alpha = .5
        layer.shading_flags = 0x11
        source.layers = [layer]
        image = bpy.data.images.new('AdditiveTestTexture', width=2, height=2, alpha=True)
        image.pixels[:] = [1, 0, 0, 1] * 4
        mat = importer.create_warcraft3_material(source, 0, [image])
        obj.data.materials.append(mat)
        obj.color = (1, 1, 1, 1)
        # EXR readback avoids display transform, render slots and empty Render Result pixels.
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            scene.render.filepath = os.path.join(d, 'additive.exr')
            bpy.ops.render.render(write_still=True)
            result = bpy.data.images.load(scene.render.filepath)
            p = list(result.pixels)
            center = p[(16 * 32 + 16)*4:][:3]
            corner = p[:3]
            bpy.data.images.remove(result)
        print('ADDITIVE_PIXEL', scene.render.engine, mat.surface_render_method, center, corner)
        self.assertGreater(center[0] - corner[0], .4, 'EEVEE must not discard zero-coverage additive emission')
        self.assertAlmostEqual(center[1], corner[1], delta=.015, msg='Additive red must not darken the green background')
        self.assertAlmostEqual(center[2], corner[2], delta=.015)


if __name__ == '__main__':
    unittest.main(argv=[sys.argv[0]])

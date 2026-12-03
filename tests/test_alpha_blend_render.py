"""EEVEE regression for WC3 FilterMode 2 alpha coverage.

Run in isolation with Blender: --background --python-exit-code 1 --python <this file>.
"""
import os
import sys
import tempfile
import unittest

import bpy

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from io_scene_warcraft_3 import classes, importer


class AlphaBlendRenderTests(unittest.TestCase):
    def test_filter_mode_2_has_continuous_alpha_coverage(self):
        bpy.ops.object.select_all(action='SELECT')
        bpy.ops.object.delete(use_global=False)
        scene = bpy.context.scene
        scene.render.engine = next(
            key for key in ('BLENDER_EEVEE_NEXT', 'BLENDER_EEVEE')
            if key in scene.render.bl_rna.properties['engine'].enum_items.keys())
        scene.render.resolution_x = scene.render.resolution_y = 96
        scene.render.resolution_percentage = 100
        scene.render.image_settings.file_format = 'OPEN_EXR'
        scene.view_settings.view_transform = 'Standard'
        scene.render.film_transparent = False

        world = bpy.data.worlds.new('AlphaBlendTestWorld')
        world.use_nodes = True
        background = world.node_tree.nodes['Background']
        background.inputs['Color'].default_value = (0.0, 0.0, 1.0, 1.0)
        background.inputs['Strength'].default_value = 1.0
        scene.world = world

        camera = bpy.data.objects.new(
            'AlphaBlendTestCamera', bpy.data.cameras.new('AlphaBlendTestCamera'))
        scene.collection.objects.link(camera)
        camera.location = (0, 0, 3)
        camera.data.type = 'ORTHO'
        camera.data.ortho_scale = 2
        scene.camera = camera

        bpy.ops.mesh.primitive_plane_add(size=1)
        card = bpy.context.object
        source = classes.WarCraft3Material()
        layer = classes.WarCraft3Layer()
        layer.filter_mode = 2
        layer.alpha = 0.5
        layer.shading_flags = 0x11  # unshaded and two-sided
        source.layers = [layer]
        image = bpy.data.images.new('AlphaBlendTestTexture', 2, 2, alpha=True)
        image.pixels[:] = [1.0, 0.0, 0.0, 0.5] * 4
        material = importer.create_warcraft3_material(source, 0, [image])
        default_method = material.surface_render_method
        card.data.materials.append(material)
        card.color = (1.0, 1.0, 1.0, 1.0)

        with tempfile.TemporaryDirectory(prefix='wc3_alpha_blend_') as directory:
            rendered = {}
            for method in ('DITHERED', 'BLENDED'):
                material.surface_render_method = method
                scene.render.filepath = os.path.join(directory, method + '.exr')
                bpy.ops.render.render(write_still=True)
                result = bpy.data.images.load(scene.render.filepath, check_existing=False)
                pixels = list(result.pixels)
                # Sample the flat center of the quad, away from its silhouette.
                colors = [pixels[(y * 96 + x) * 4:(y * 96 + x) * 4 + 3]
                          for y in range(32, 64) for x in range(32, 64)]
                rendered[method] = colors
                bpy.data.images.remove(result)

        red_ranges = {method: max(p[0] for p in colors) - min(p[0] for p in colors)
                      for method, colors in rendered.items()}
        print('ALPHA_BLEND_RED_RANGES', red_ranges,
              'MATERIAL_DEFAULT', default_method)
        self.assertGreater(red_ranges['DITHERED'], 0.10,
                           'DITHERED control should reproduce visible stippling')
        self.assertEqual(default_method, 'BLENDED',
                         'FilterMode 2 defaults to continuous alpha blending')
        self.assertLess(red_ranges[default_method], 0.08,
                        'WC3 FilterMode 2 coverage must be smooth, not stippled')
        mean = [sum(pixel[channel] for pixel in rendered[default_method]) /
                len(rendered['BLENDED']) for channel in range(3)]
        self.assertAlmostEqual(mean[0], 0.25, delta=0.03)
        self.assertAlmostEqual(mean[2], 0.75, delta=0.03)
        material.surface_render_method = default_method


if __name__ == '__main__':
    unittest.main(argv=[sys.argv[0]])

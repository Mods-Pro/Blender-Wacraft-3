"""BoneGuard PRE2 texture families must survive import, simulation and EEVEE render.

Fixture-backed Blender 5.2 integration regression. Uses Work/boneguard.mdx and its
FrozenFire.blp, RingSmoke.blp assets; verifies actual rendered RGB contribution by
ablation (not only importer success or object counts).
"""
import json
import os
from pathlib import Path
import sys
import unittest

import bpy
from mathutils import Vector

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import io_scene_warcraft_3 as addon
from io_scene_warcraft_3 import classes, parser, particles

FIXTURE = Path(os.environ.get('WC3_WORK_DIR', ROOT.parent / 'Work')) / 'boneguard.mdx'
OUT = ROOT / 'tests/artifacts/boneguard_effect_render'


class BoneGuardEffectRenderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        addon.register()
        bpy.ops.object.select_all(action='SELECT')
        bpy.ops.object.delete(use_global=False)
        cls.scene = bpy.context.scene
        cls.scene.render.fps = 30
        props = classes.MDXImportProperties()
        props.mdx_file_path = str(FIXTURE)
        props.texture_search_dir = ''
        props.import_particles = True
        props.calculate_frame_time()
        cls.armature = parser.load_mdx(props)
        cls.emitters = [o for o in cls.scene.objects if o.get('wc3_type') == 'emitter']
        cls.families = {
            name: [cls.scene.objects[o['wc3_preview_object']] for o in cls.emitters
                   if str(o.get('wc3_texture', '')).lower().startswith(name.lower())]
            for name in ('FrozenFire', 'RingSmoke')
        }
        wc3 = cls.armature.data.warcraft_3
        stand_index = next(i for i, item in enumerate(wc3.sequencesList) if item.name == 'Stand')
        wc3.sequencesListIndex = stand_index
        cls.scene.frame_set(24)
        bpy.context.view_layer.update()

        cls.scene.render.engine = next(
            key for key in ('BLENDER_EEVEE_NEXT', 'BLENDER_EEVEE')
            if key in cls.scene.render.bl_rna.properties['engine'].enum_items.keys())
        cls.scene.render.resolution_x = cls.scene.render.resolution_y = 256
        cls.scene.render.resolution_percentage = 100
        cls.scene.render.image_settings.file_format = 'OPEN_EXR'
        cls.scene.view_settings.view_transform = 'Standard'
        cls.scene.render.film_transparent = False
        world = bpy.data.worlds.new('BoneGuardEffectRegressionWorld')
        world.use_nodes = True
        world.node_tree.nodes['Background'].inputs[0].default_value = (.035, .035, .035, 1)
        world.node_tree.nodes['Background'].inputs[1].default_value = 1
        cls.scene.world = world

        geosets = [o for o in cls.scene.objects if o.get('wc3_geoset_id') is not None]
        points = [obj.matrix_world @ Vector(co) for obj in geosets for co in obj.bound_box]
        low = Vector(tuple(min(point[i] for point in points) for i in range(3)))
        high = Vector(tuple(max(point[i] for point in points) for i in range(3)))
        center = (low + high) * .5
        camera = bpy.data.objects.new('BoneGuardEffectRegressionCamera',
                                      bpy.data.cameras.new('BoneGuardEffectRegressionCamera'))
        cls.scene.collection.objects.link(camera)
        camera.location = center + Vector((18, -25, 14))
        camera.rotation_euler = (center - camera.location).to_track_quat('-Z', 'Y').to_euler()
        camera.data.type = 'ORTHO'
        camera.data.ortho_scale = max(high-low) * 1.15
        cls.scene.camera = camera
        light = bpy.data.objects.new('BoneGuardEffectRegressionLight',
                                     bpy.data.lights.new('BoneGuardEffectRegressionLight', 'AREA'))
        cls.scene.collection.objects.link(light)
        light.location = center + Vector((5, -12, 18))
        light.rotation_euler = (center - light.location).to_track_quat('-Z', 'Y').to_euler()
        light.data.energy, light.data.shape, light.data.size = 1800, 'DISK', 12

        particles.reset_scene(cls.scene)
        particles.update_scene(cls.scene, view_rotation=camera.matrix_world.to_quaternion())
        OUT.mkdir(parents=True, exist_ok=True)

    @classmethod
    def render_pixels(cls, label, hidden_families=()):
        for family, objects in cls.families.items():
            for obj in objects:
                obj.hide_render = family in hidden_families
        cls.scene.render.filepath = str(OUT / f'{label}.exr')
        bpy.ops.render.render(write_still=True)
        image = bpy.data.images.load(cls.scene.render.filepath, check_existing=False)
        pixels = list(image.pixels)
        bpy.data.images.remove(image)
        return pixels

    def test_both_authored_particle_textures_change_rendered_pixels(self):
        self.assertTrue(FIXTURE.is_file(), str(FIXTURE))
        self.assertEqual(len(self.emitters), 23)
        self.assertEqual(len(self.families['FrozenFire']), 17)
        self.assertEqual(len(self.families['RingSmoke']), 6)
        self.assertEqual(self.armature.animation_data.action.get('wc3_sequence_name'), 'Stand')
        self.assertEqual(self.armature.animation_data.action.get('wc3_armature_name'), self.armature.name)
        self.assertEqual(self.scene.frame_end, round(self.armature.animation_data.action.frame_range[1]))

        for family, objects in self.families.items():
            for preview in objects:
                images = [node.image for mat in preview.data.materials
                          for node in mat.node_tree.nodes
                          if node.type == 'TEX_IMAGE' and node.image is not None]
                self.assertEqual(len(images), 1, preview.name)
                self.assertTrue(images[0].name.lower().startswith(family.lower()))
                self.assertNotIn('_placeholder', images[0].name.lower())
                self.assertEqual(tuple(images[0].size), (256, 256))
                self.assertTrue(images[0].packed_file)

        serials = {obj['wc3_preview_object']:
                   self.scene.objects[obj['wc3_preview_object']].get('wc3_update_serial', 0)
                   for obj in self.emitters}
        self.scene.frame_set(12)
        bpy.context.view_layer.update()
        particles.update_scene(self.scene, view_rotation=self.scene.camera.matrix_world.to_quaternion())
        self.scene.frame_set(24)
        bpy.context.view_layer.update()
        particles.update_scene(self.scene, view_rotation=self.scene.camera.matrix_world.to_quaternion())
        changed = [key for key, previous in serials.items()
                   if self.scene.objects[key].get('wc3_update_serial', 0) > previous]
        self.assertEqual(len(changed), 23, 'emitter previews did not all update over animation frames')

        full = self.render_pixels('full')
        deltas = {}
        for family in self.families:
            without_family = self.render_pixels('without_'+family, (family,))
            channel_deltas = [max(abs(a-b) for a, b in zip(full[i:i+3], without_family[i:i+3]))
                              for i in range(0, len(full), 4)]
            deltas[family] = {
                'emitters': sum(1 for obj in self.emitters
                                if str(obj.get('wc3_texture', '')).lower().startswith(family.lower())),
                'quads': sum(len(obj.data.polygons) for obj in self.families[family]),
                'pixels_delta_gt_1e-4': sum(delta > 1e-4 for delta in channel_deltas),
                'max_rgb_delta': max(channel_deltas),
            }
            self.assertGreater(deltas[family]['pixels_delta_gt_1e-4'], 128,
                               family+' has no substantial effect on rendered RGB pixels')
            self.assertGreater(deltas[family]['max_rgb_delta'], .01, family)
        (OUT/'results.json').write_text(json.dumps(deltas, indent=2), encoding='utf-8')


if __name__ == '__main__':
    unittest.main(argv=[sys.argv[0]], verbosity=2)

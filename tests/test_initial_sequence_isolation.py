"""The first active sequence must belong to the newly imported model.

Run: blender --background --factory-startup --python-exit-code 1 --python tests/test_initial_sequence_isolation.py
"""
from pathlib import Path
import sys
import unittest

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import io_scene_warcraft_3 as addon
from io_scene_warcraft_3 import classes, importer


def source(duration=1000, sequence_name='Attack'):
    model = classes.WarCraft3Model()
    model.name = 'InitialSequenceIsolation'
    bone = classes.WarCraft3Bone()
    bone.node = classes.WarCraft3Node()
    bone.node.id, bone.node.name, bone.node.parent = 0, 'Root', -1
    track = classes.WarCraft3GeosetTransformation()
    track.times, track.values = [1000, 1000+duration], [(0, 0, 0), (1, 0, 0)]
    track.tracks_count, track.interpolation_type = 2, 1
    bone.node.translations = track
    model.nodes, model.pivot_points = [bone], [(0, 0, 0)]
    if sequence_name is not None:
        sequence = classes.WarCraft3Sequence()
        sequence.name = sequence_name
        sequence.interval_start, sequence.interval_end = 1000, 1000+duration
        model.sequences = [sequence]
    return model


def load(duration=1000, sequence_name='Attack'):
    props = classes.MDXImportProperties()
    props.import_particles = False
    props.calculate_frame_time()
    return importer.load_warcraft_3_model(source(duration, sequence_name), props)


class InitialSequenceIsolationTests(unittest.TestCase):
    def setUp(self):
        bpy.ops.object.select_all(action='SELECT')
        bpy.ops.object.delete(use_global=False)
        for action in list(bpy.data.actions):
            bpy.data.actions.remove(action)
        self.scene = bpy.context.scene
        self.scene.render.fps, self.scene.render.fps_base = 30, 1.0
        self.scene.frame_start, self.scene.frame_end = 0, 30

    def assert_own_initial_action_and_range(self, armature, end):
        action = armature.animation_data.action
        self.assertEqual(action.get('wc3_armature_name'), armature.name)
        self.assertEqual((self.scene.frame_start, self.scene.frame_end), (0, end))
        self.assertEqual(self.scene.frame_current, 0)
        self.assertEqual(self.scene.frame_end, round(action.frame_range[1]))

    def user_action(self, name, end):
        obj = bpy.data.objects.new('UserAnimationOwner', None)
        self.scene.collection.objects.link(obj)
        action = bpy.data.actions.new(name)
        curve = importer.create_fcurve(action, obj, 'location', 0)
        curve.keyframe_points.insert(0, 0)
        curve.keyframe_points.insert(end, 1)
        action.use_fake_user = True
        return obj, action

    def test_same_named_model_does_not_shorten_new_initial_timeline(self):
        first = load(1000)
        first_action = first.animation_data.action
        self.assert_own_initial_action_and_range(first, 30)
        second = load(3000)
        self.assertEqual(second.animation_data.action.get('wc3_sequence_name'), 'Attack')
        self.assert_own_initial_action_and_range(second, 90)
        self.assertEqual(first.animation_data.action, first_action)

    def test_duplicate_source_sequence_names_keep_first_action_range(self):
        model = source(1000)
        duplicate = classes.WarCraft3Sequence()
        duplicate.name = 'Attack'
        duplicate.interval_start, duplicate.interval_end = 1000, 4000
        model.sequences.append(duplicate)
        props = classes.MDXImportProperties()
        props.import_particles = False
        props.calculate_frame_time()
        armature = importer.load_warcraft_3_model(model, props)
        first_item = armature.data.warcraft_3.sequencesList[1]
        self.assertEqual(armature.animation_data.action, bpy.data.actions[first_item.action_name])
        self.assert_own_initial_action_and_range(armature, 30)

    def test_untagged_user_action_is_not_used_for_initial_timeline(self):
        user_obj, user_action = self.user_action('Attack', 177)
        armature = load(1000)
        self.assert_own_initial_action_and_range(armature, 30)
        self.assertEqual(bpy.data.actions.get('Attack'), user_action)
        self.assertEqual(user_obj.animation_data.action, user_action)

    def test_unanimated_fallback_ignores_foreign_named_action(self):
        user_obj, user_action = self.user_action('#UNANIMATED', 177)
        armature = load(sequence_name=None)
        self.assertEqual(armature.animation_data.action.get('wc3_sequence_name'), '#UNANIMATED')
        self.assert_own_initial_action_and_range(armature, 0)
        self.assertEqual(user_obj.animation_data.action, user_action)


if __name__ == '__main__':
    addon.register()
    unittest.main(argv=[sys.argv[0]], verbosity=2)

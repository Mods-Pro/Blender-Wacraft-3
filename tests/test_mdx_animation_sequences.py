"""Salvation Spire animation import regressions.

Run inside Blender 5.2:
  blender --background --python-exit-code 1 --python tests/test_mdx_animation_sequences.py
"""
import math
import os
import sys
import unittest

import bpy

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import io_scene_warcraft_3 as addon
from io_scene_warcraft_3 import classes, importer, parser

FIXTURE = os.path.join(os.environ.get('WC3_WORK_DIR', os.path.join(os.path.dirname(ROOT), 'Work')), '2.mdx')
EXPECTED_SEQUENCES = {
    "Birth": (0, 90000, 1),
    "Death": (100000, 105000, 1),
    "Stand": (110000, 112000, 0),
    "Spell Second": (116000, 118000, 1),
    "Portrait": (120000, 122000, 0),
    "Spell First": (126000, 128000, 1),
    "Stand Work": (130000, 132000, 0),
}


def read_source_sequences():
    props = classes.MDXImportProperties()
    props.mdx_file_path = FIXTURE
    props.texture_search_dir = os.path.dirname(FIXTURE)
    props.calculate_frame_time()
    original = importer.load_warcraft_3_model
    importer.load_warcraft_3_model = lambda model, _props: model
    try:
        model = parser.load_mdx(props)
    finally:
        importer.load_warcraft_3_model = original
    return {s.name: (s.interval_start, s.interval_end, s.flags) for s in model.sequences}


class SalvationSpireAnimationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        addon.register()
        bpy.ops.object.select_all(action="SELECT")
        bpy.ops.object.delete(use_global=False)
        props = classes.MDXImportProperties()
        props.mdx_file_path = FIXTURE
        props.texture_search_dir = os.path.dirname(FIXTURE)
        props.use_custom_fps = True
        props.fps = 30
        props.calculate_frame_time()
        cls.source = read_source_sequences()
        cls.armature = parser.load_mdx(props)
        cls.scene = bpy.context.scene
        bpy.context.view_layer.objects.active = cls.armature
        cls.armature.select_set(True)

    def test_every_source_sequence_has_action_with_expected_duration(self):
        self.assertEqual(self.source, EXPECTED_SEQUENCES)
        wc3 = self.armature.data.warcraft_3
        imported = {item.name: bpy.data.actions.get(item.action_name) for item in wc3.sequencesList if item.name != "#UNANIMATED"}
        self.assertEqual(set(imported), set(EXPECTED_SEQUENCES))
        for name, (start, end, _flags) in EXPECTED_SEQUENCES.items():
            action = imported[name]
            self.assertIsNotNone(action, name)
            self.assertEqual(action.get("wc3_sequence_name"), name)
            self.assertEqual(action.get("wc3_sequence_flags"), EXPECTED_SEQUENCES[name][2])
            self.assertGreater(sum(len(fc.keyframe_points) for fc in importer._iter_action_fcurves(action)), 0)
            expected_end = round((end - start) / (1000.0 / 30.0))
            self.assertEqual(tuple(round(v, 4) for v in action.frame_range), (0.0, float(expected_end)), name)

    def test_sequence_selector_assigns_each_action(self):
        wc3 = self.armature.data.warcraft_3
        for index, item in enumerate(wc3.sequencesList):
            wc3.sequencesListIndex = index
            self.assertIs(self.armature.animation_data.action, bpy.data.actions[item.action_name], item.name)
            self.assertEqual(self.scene.frame_end, round(bpy.data.actions[item.action_name].frame_range[1]), item.name)

    def test_looping_sequences_repeat_when_action_reaches_end(self):
        """WC3 flags=0 means looping; Blender actions need CYCLES modifiers."""
        wc3 = self.armature.data.warcraft_3
        for item in wc3.sequencesList:
            if item.name == "#UNANIMATED" or EXPECTED_SEQUENCES[item.name][2] != 0:
                continue
            action = bpy.data.actions[item.action_name]
            curves = list(importer._iter_action_fcurves(action))
            self.assertTrue(curves, item.name)
            self.assertTrue(
                any(mod.type == "CYCLES" for fc in curves for mod in fc.modifiers),
                f"looping sequence {item.name!r} has no CYCLES modifier",
            )


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]])

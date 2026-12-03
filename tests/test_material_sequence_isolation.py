"""Separate imports must own and switch independent shader actions."""
import os
import sys
import unittest

import bpy

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from io_scene_warcraft_3 import classes, importer
import io_scene_warcraft_3 as addon


def build_model():
    model = classes.WarCraft3Model()
    model.name = 'SameModel'
    for name, start in (('Birth', 0), ('Stand', 10000)):
        sequence = classes.WarCraft3Sequence()
        sequence.name, sequence.interval_start, sequence.interval_end = name, start, start+1000
        model.sequences.append(sequence)
    layer = classes.WarCraft3Layer()
    track = classes.WarCraft3GeosetTransformation()
    track.times, track.values, track.tracks_count = [0, 1000, 10000, 11000], [1., 1., 0., 0.], 4
    track.interpolation_type = 1
    layer.material_alpha = track
    material = classes.WarCraft3Material()
    material.layers = [layer]
    model.materials = [material]
    mat = importer.create_warcraft3_material(material, 0, [], model=model)
    bpy.ops.mesh.primitive_plane_add()
    bpy.context.object.data.materials.append(mat)
    arm, names = importer.create_armature_object(model, [], 1.)
    importer.create_armature_actions(arm, model, 1000/30, names)
    importer.animate_material_layers(model, [mat], 1000/30, arm)
    return model, arm, mat


def select(arm, sequence):
    wc3 = arm.data.warcraft_3
    wc3.sequencesListIndex = next(i for i, s in enumerate(wc3.sequencesList) if s.name == sequence)


def alpha(model, mat):
    return mat.node_tree.nodes[model.alpha_node_map[0][0]].inputs[1].default_value


class MaterialIsolationTests(unittest.TestCase):
    def test_same_named_imports_switch_only_own_shader(self):
        first, arm1, mat1 = build_model()
        second, arm2, mat2 = build_model()
        self.assertNotEqual(mat1.as_pointer(), mat2.as_pointer())
        select(arm1, 'Birth')
        select(arm2, 'Stand')
        bpy.context.scene.frame_set(0)
        bpy.context.view_layer.update()
        self.assertAlmostEqual(alpha(first, mat1), 1.)
        self.assertAlmostEqual(alpha(second, mat2), 0.)
        other_action = mat2.node_tree.animation_data.action
        select(arm1, 'Stand')
        bpy.context.view_layer.update()
        self.assertAlmostEqual(alpha(first, mat1), 0.)
        self.assertEqual(mat2.node_tree.animation_data.action, other_action)
        self.assertAlmostEqual(alpha(second, mat2), 0.)
        importer.purge_orphaned_wc3_actions()
        self.assertTrue(other_action.name in bpy.data.actions)


if __name__ == '__main__':
    addon.register()
    unittest.main(argv=[sys.argv[0]])

"""Export must not advance the expensive, non-exported PRE2 preview."""
import os
import sys
import unittest
from unittest.mock import patch
from types import SimpleNamespace

import bpy

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tests'))
from test_particles import build
from io_scene_warcraft_3 import operators, particles


class ExportPreviewTests(unittest.TestCase):
    def setUp(self):
        bpy.ops.object.select_all(action='SELECT')
        bpy.ops.object.delete(use_global=False)
        self.scene = bpy.context.scene
        self.scene.render.fps = 30
        self.scene.frame_start = 0
        self.scene.frame_end = 30
        self.scene.frame_set(0)
        particles._reset_after_load_or_undo()

    def exercise_export(self, failure=False):
        obj, _ = build(rate=60, lifetime=.5)
        preview = bpy.data.objects[obj['wc3_preview_object']]
        particles.update_scene(self.scene)
        initial = preview['wc3_update_serial']
        op = SimpleNamespace(filepath=os.path.join(ROOT, 'unused.glb'),
                             skipHiddenSpellMeshes=False, skipOutlineShells=False,
                             skipStackedHaloClouds=False, exportCamerasAndLights=False,
                             exportAnimations=False, report=lambda *_: None)
        sampled = []
        def export_stub(**kwargs):
            sampled.append(True)
            for frame in (1, 5, 10):
                self.scene.frame_set(frame)
                particles.update_scene(self.scene)
            self.assertEqual(preview['wc3_update_serial'], initial,
                             'glTF sampling should not rebuild preview particle meshes')
            if failure:
                raise RuntimeError('intentional export failure')
            return {'FINISHED'}
        ops = SimpleNamespace(object=bpy.ops.object,
                              export_scene=SimpleNamespace(gltf=export_stub))
        with patch.object(bpy, 'ops', ops), patch.object(operators, 'postprocess_wc3_glb'):
            result = operators._export_glb_core(op, bpy.context)
        self.assertEqual(sampled, [True], 'exporter sampling stub must be exercised')
        self.assertEqual(result, {'CANCELLED'} if failure else {'FINISHED'})
        self.scene.frame_set(11)
        particles.update_scene(self.scene)
        self.assertGreater(preview['wc3_update_serial'], initial,
                           'preview updates must resume after export, including errors')

    def test_export_suspends_preview_sampling_and_resumes(self):
        self.exercise_export()

    def test_export_failure_restores_preview_updates(self):
        self.exercise_export(failure=True)


if __name__ == '__main__':
    unittest.main(argv=[sys.argv[0]])

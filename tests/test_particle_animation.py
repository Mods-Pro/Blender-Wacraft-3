"""Time-domain PRE2 regressions; run inside headless Blender."""
import importlib
import math
import os
import sys
import unittest

import bpy
from mathutils import Matrix, Quaternion, Vector

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tests'))
from test_particles import build
from io_scene_warcraft_3 import particles


class ParticleAnimationTests(unittest.TestCase):
    def setUp(self):
        if bpy.context.object and bpy.context.object.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        bpy.ops.object.select_all(action='SELECT')
        bpy.ops.object.delete(use_global=False)
        self.scene = bpy.context.scene
        self.scene.render.fps = 30
        self.scene.frame_start, self.scene.frame_end = 0, 40
        self.scene.frame_set(0)
        self.scene.gravity = (0,0,-9.81)

    def preview(self, obj):
        return bpy.data.objects[obj['wc3_preview_object']]

    def test_initial_idle_is_prewarmed_and_no_sparse_frame_dropout(self):
        obj, _ = build(rate=60, lifetime=.5)
        self.scene.render.fps = 30
        counts=[]
        for frame in (0,1,20,40,0,1,400,0):
            self.scene.frame_set(frame)
            particles.update_scene(self.scene)
            counts.append(len(self.preview(obj).data.polygons))
        self.assertGreaterEqual(min(counts), 29, counts)
        self.assertLessEqual(max(counts), 31, counts)

    def test_fixed_step_cone_and_gravity_not_blender_random_force(self):
        self.assertTrue(hasattr(particles, 'ParticleSimulation'), 'native Newton cache is not a continuous PRE2 runtime')
        meta={'wc3_life_span':2.,'wc3_emission_rate':0.,'wc3_speed':2.,
              'wc3_gravity':4.,'wc3_width':0.,'wc3_length':0.,'wc3_variation':0.,
              'wc3_latitude':0.,'wc3_node_flags':0x80000,'wc3_global_scale':1.,'wc3_seed':17}
        sim=particles.ParticleSimulation(meta)
        sim.spawn(0.,Matrix.Identity(4))
        sim.advance(.25,Matrix.Identity(4))
        p=sim.alive[0]
        self.assertAlmostEqual(p['position'].z,2*.25-.5*4*.25**2,delta=1e-6)
        self.assertAlmostEqual(p['velocity'].z,1.,delta=1e-6)
        self.assertAlmostEqual(p['position'].x,0.,delta=1e-7)
        # Source-local smoke must follow its bone, unlike world-space stars.
        placement=Matrix.Translation((10,2,3))
        self.assertAlmostEqual(sim.world_position(p,placement).x,10.)
        world=particles.ParticleSimulation(dict(meta,wc3_node_flags=0))
        world.spawn(0.,Matrix.Identity(4))
        world.advance(.25,Matrix.Identity(4))
        self.assertAlmostEqual(world.world_position(world.alive[0],placement).x,0.)

    def test_simulation_is_independent_of_frame_sampling_and_reproducible(self):
        self.assertTrue(hasattr(particles,'ParticleSimulation'))
        meta={'wc3_life_span':.6,'wc3_emission_rate':50.,'wc3_speed':.9,
              'wc3_gravity':1.8,'wc3_width':1.5,'wc3_length':1.5,'wc3_variation':.4,
              'wc3_latitude':40.,'wc3_node_flags':0x80000,'wc3_global_scale':.03,'wc3_seed':23}
        a,b=particles.ParticleSimulation(meta),particles.ParticleSimulation(meta)
        matrix=Matrix.Identity(4)
        for i in range(1,121): a.advance(i/120,matrix)
        b.advance(1.,matrix)
        self.assertEqual(len(a.alive),len(b.alive))
        self.assertGreaterEqual(len(a.alive),29)
        for p,q in zip(a.alive,b.alive):
            self.assertLess((p['position']-q['position']).length,1e-6)
            self.assertAlmostEqual(p['born'],q['born'])
        self.assertGreater(max(abs(p['velocity'].x) for p in a.alive),0.01)

    def test_loop_clock_advances_instead_of_resetting_and_pause_freezes(self):
        self.assertTrue(hasattr(particles,'PlaybackClock'))
        clock=particles.PlaybackClock()
        times=[clock.sample(f,0,40,30,True) for f in [38,39,40,0,1]]
        deltas=[b-a for a,b in zip(times,times[1:])]
        for d in deltas:self.assertAlmostEqual(d,1/30,delta=1e-7)
        t=clock.sample(1,0,40,30,False)
        self.assertAlmostEqual(clock.sample(1,0,40,30,False),t)
        # Explicit scrubbing is deterministic absolute time, not mistaken for a loop.
        self.assertAlmostEqual(clock.sample(20,0,40,30,False),20/30)
        self.assertAlmostEqual(clock.sample(0,0,40,30,False),0)

    def test_finished_import_has_no_stale_unscaled_birth_positions(self):
        import tempfile
        from io_scene_warcraft_3 import classes, importer, parser
        import io_scene_warcraft_3 as addon
        addon.register()
        props=classes.MDXImportProperties()
        props.mdx_file_path=os.path.join(os.environ.get('WC3_WORK_DIR',os.path.join(os.path.dirname(ROOT),'Work')),'2 (95).mdx')
        props.texture_search_dir=os.path.dirname(props.mdx_file_path)
        props.calculate_frame_time()
        arm=parser.load_mdx(props)
        for obj in self.scene.objects:
            if not obj.get('wc3_preview_object') or obj.parent != arm:
                continue
            preview=bpy.data.objects[obj['wc3_preview_object']]
            self.assertTrue(preview.data.vertices)
            extent=max(v.co.length for v in preview.data.vertices)
            self.assertLess(extent,15.,(obj.name,extent))

    def test_purple_alpha_blend_and_unchanged_frame_do_not_rebuild_mesh(self):
        obj,_=build(rate=50,lifetime=.6,mode=0)
        particles.update_scene(self.scene)
        preview=self.preview(obj)
        self.assertEqual(preview.data.materials[0].surface_render_method,'BLENDED')
        self.assertIn('wc3_update_serial',preview)
        before=preview['wc3_update_serial']
        particles.update_scene(self.scene)
        self.assertEqual(preview['wc3_update_serial'],before,'timer must not rebuild identical frame/pose/view')
        rotation=Quaternion((0,0,1),.35)@Quaternion((1,0,0),.8)
        particles.update_scene(self.scene,view_rotation=rotation)
        self.assertGreater(preview['wc3_update_serial'],before)


if __name__=='__main__':
    unittest.main(argv=[sys.argv[0]])

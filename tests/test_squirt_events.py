"""PRE2 Squirt key-event sampling regressions; run inside headless Blender."""
import json
import os
import sys
import unittest

import bpy
from mathutils import Matrix

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tests'))
from test_particles import build
from io_scene_warcraft_3 import particles


class SquirtEventTests(unittest.TestCase):
    def setUp(self):
        bpy.ops.object.select_all(action='SELECT')
        bpy.ops.object.delete(use_global=False)
        self.scene = bpy.context.scene
        self.scene.render.fps = 30
        self.scene.frame_start = 1
        self.scene.frame_set(1)

    def sampler(self, obj, times, values, global_id=-1, globals_=(), duration=40,
                start=0, flags=0):
        obj['wc3_squirt'] = 1
        obj['wc3_particle_tracks'] = json.dumps({'emission_rate': {
            'times': times, 'values': values, 'interpolation_type': 0,
            'global_sequence_id': global_id}})
        parent = obj.parent
        parent['wc3_particle_sequences'] = json.dumps([['Stand', start, start + duration, flags]])
        parent['wc3_particle_global_sequences'] = list(globals_)
        parent.animation_data_create()
        action = bpy.data.actions.new('SquirtStand')
        action['wc3_sequence_name'] = 'Stand'
        action['wc3_sequence_flags'] = flags
        parent.animation_data.action = action
        return particles._sampler(obj, self.scene, 0.0)

    def test_real_sampler_enumerates_every_crossed_key_on_multiple_local_loops(self):
        obj, _ = build(rate=0, lifetime=2)
        sampler = self.sampler(obj, [5, 10, 15], [2, 2, 1], duration=20)
        self.assertTrue(hasattr(sampler, 'events_between'))
        events = sampler.events_between(0.0, 0.041, include_start=True)
        self.assertEqual([event[1] for event in events], [2, 2, 1, 2, 2, 1])
        self.assertEqual([round(event[2], 3) for event in events],
                         [.005, .010, .015, .025, .030, .035])
        sim = particles.ParticleSimulation(obj)
        sim.advance(.041, Matrix.Identity(4), sampler)
        self.assertEqual(sim.serial, 10)
        self.assertEqual(sorted(round(p['born'], 3) for p in sim.alive),
                         [.005, .005, .010, .010, .015, .025, .025, .030, .030, .035])

    def test_sequence_end_key_is_not_replayed_after_loop_wrap(self):
        obj, _ = build(rate=0, lifetime=2)
        sampler = self.sampler(obj, [5, 20], [1, 7], duration=20)
        events = sampler.events_between(0.0, 0.041, include_start=True)
        self.assertEqual([event[1] for event in events], [1, 1])
        self.assertEqual([round(event[2], 3) for event in events], [.005, .025])

    def test_squirt_without_rate_keys_uses_continuous_constant_emission(self):
        obj, _ = build(rate=60, lifetime=2)
        sampler = self.sampler(obj, [], [], duration=100)
        obj['wc3_particle_tracks'] = '{}'
        sampler = particles._sampler(obj, self.scene, 0.0)
        self.assertTrue(sampler(.01).get('wc3_squirt_continuous', False))
        sim = particles.ParticleSimulation(obj)
        sim.advance(.05, Matrix.Identity(4), sampler)
        self.assertEqual(sim.serial, 3)

    def test_nonloop_clip_emits_terminal_key_once_without_replay(self):
        obj, _ = build(rate=0, lifetime=2)
        sampler = self.sampler(obj, [5, 20], [2, 7], duration=20, flags=1)
        events = sampler.events_between(0.0, .061, include_start=True)
        self.assertEqual([event[1] for event in events], [2, 7])
        self.assertEqual([round(event[2], 3) for event in events], [.005, .020])
        sim = particles.ParticleSimulation(obj)
        sim.advance(.061, Matrix.Identity(4), sampler)
        self.assertEqual(sim.serial, 9)

    def test_nonloop_clip_clamps_local_track_values_at_end(self):
        obj, _ = build(rate=0, lifetime=2)
        sampler = self.sampler(obj, [0, 10, 20], [1, 4, 7], duration=20, flags=1)
        self.assertEqual(sampler(.021)['wc3_emission_rate'], 7)

    def test_time_zero_key_does_not_leak_into_other_sequence(self):
        obj, _ = build(rate=0, lifetime=2)
        sampler = self.sampler(obj, [0, 105], [99, 2], start=100, duration=20)
        events = sampler.events_between(0.0, .041, include_start=True)
        self.assertEqual([event[1] for event in events], [2, 2])
        self.assertEqual([round(event[2], 3) for event in events], [.005, .025])
        self.assertEqual(sampler(0)['wc3_emission_rate'], 2)

    def test_sequence_with_no_local_keys_uses_static_rate(self):
        obj, _ = build(rate=3, lifetime=2)
        sampler = self.sampler(obj, [0, 5], [99, 20], start=100, duration=20)
        self.assertEqual(sampler(.001)['wc3_emission_rate'], 3)
        self.assertEqual(sampler.events_between(0, .041, include_start=True), [])

    def test_empty_rate_track_on_squirt_uses_static_continuous_rate(self):
        obj, _ = build(rate=60, lifetime=2)
        sampler = self.sampler(obj, [], [], duration=100)
        self.assertTrue(sampler(.01).get('wc3_squirt_continuous', False))
        sim = particles.ParticleSimulation(obj)
        sim.advance(.05, Matrix.Identity(4), sampler)
        self.assertEqual(sim.serial, 3)

    def _play_across_scene_loop(self, flags):
        obj, _ = build(rate=0, lifetime=2)
        self.sampler(obj, [0, 500, 990, 1000], [2, 3, 5, 7],
                     duration=1000, flags=flags)
        self.scene.frame_start, self.scene.frame_end = 1, 31
        self.scene.frame_set(1)
        particles.reset_scene(self.scene)
        window = type('PlaybackWindow', (), {})()
        window.scene = self.scene
        window.screen = type('PlaybackScreen', (), {'is_animation_playing': True})()
        real_bpy = particles.bpy
        particles.bpy = type('BlenderProxy', (), {
            'context': type('PlaybackContext', (), {
                'window_manager': type('WindowManager', (), {'windows': [window]})()})(),
            'app': real_bpy.app, 'data': real_bpy.data})()
        snapshots = {}
        key = (self.scene.as_pointer(), obj.as_pointer())
        try:
            for frame in list(range(1, 32)) + [1]:
                self.scene.frame_set(frame)
                before = particles._STATES[key].serial if key in particles._STATES else 0
                particles.update_scene(self.scene)
                after = particles._STATES[key].serial
                snapshots[frame if frame != 1 or not snapshots else 32] = after-before
        finally:
            particles.bpy = real_bpy
        return particles._STATES[key], snapshots
    def test_looping_local_squirt_events_do_not_replay_when_scene_wraps(self):
        sim, snapshots = self._play_across_scene_loop(flags=0)
        self.assertEqual(snapshots[31], 7)
        self.assertEqual(snapshots[32], 0)
        self.assertEqual(sim.serial, 12)

    def test_nonlooping_local_squirt_does_not_replay_at_scene_wrap(self):
        sim, snapshots = self._play_across_scene_loop(flags=1)
        self.assertEqual(snapshots[31], 12)
        self.assertEqual(snapshots[32], 0)
        self.assertEqual(sim.serial, 17)

    def test_global_sequence_emission_on_squirt_stays_continuous(self):
        obj, _ = build(rate=0, lifetime=2)
        sampler = self.sampler(obj, [0, 90], [60, 60], global_id=0,
                               globals_=(100,), duration=40)
        self.assertTrue(sampler(.01).get('wc3_squirt_continuous', False))
        sim = particles.ParticleSimulation(obj)
        sim.advance(.05, Matrix.Identity(4), sampler)
        self.assertEqual(sim.serial, 3)


if __name__ == '__main__':
    unittest.main(argv=[sys.argv[0]])

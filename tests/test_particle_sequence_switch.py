"""PRE2 sequence switches must invalidate only the changed model's state."""
import json
import os
import sys
import unittest

import bpy

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tests'))
from test_particles import build
from io_scene_warcraft_3 import particles


class ParticleSequenceSwitchTests(unittest.TestCase):
    def setUp(self):
        bpy.ops.object.select_all(action='SELECT')
        bpy.ops.object.delete(use_global=False)
        self.scene = bpy.context.scene
        self.scene.render.fps = 30
        self.scene.frame_start, self.scene.frame_end = 0, 30
        self.scene.frame_set(1)
        particles.reset_scene(self.scene)

    def emitter(self):
        obj, _ = build(rate=0, lifetime=2)
        obj['wc3_squirt'] = 1
        obj['wc3_particle_tracks'] = json.dumps({'emission_rate': {
            'times': [1000, 3000], 'values': [2, 7],
            'interpolation_type': 0, 'global_sequence_id': -1}})
        obj.parent['wc3_particle_sequences'] = json.dumps([
            ['Stand', 1000, 2000, 0], ['Spell', 3000, 4000, 1]])
        obj.parent.animation_data_create()
        self.activate(obj, 'Stand')
        return obj

    def activate(self, obj, name):
        action = bpy.data.actions.new(name)
        action['wc3_sequence_name'] = name
        action['wc3_sequence_flags'] = int(name == 'Spell')
        obj.parent.animation_data.action = action

    def state(self, obj):
        return particles._STATES[(self.scene.as_pointer(), obj.as_pointer())]

    def test_same_frame_sequence_switch_rebuilds_from_selected_clip(self):
        obj = self.emitter()
        particles.update_scene(self.scene)
        old = self.state(obj)
        self.assertEqual(old.serial, 2)
        self.activate(obj, 'Spell')
        particles.update_scene(self.scene)
        self.assertEqual(self.state(obj).serial, 7)
        self.assertIsNot(self.state(obj), old)

    def test_shared_parent_emitters_share_time_but_reset_own_simulations(self):
        first, second = self.emitter(), self.emitter()
        second.parent = first.parent
        particles.update_scene(self.scene)
        self.assertEqual([self.state(o).serial for o in (first, second)], [2, 2])
        self.assertAlmostEqual(self.state(first).target, self.state(second).target)
        self.activate(first, 'Spell')
        particles.update_scene(self.scene)
        self.assertEqual([self.state(o).serial for o in (first, second)], [7, 7])
        clock_key = (self.scene.as_pointer(), first.parent.as_pointer())
        self.assertAlmostEqual(particles._CLOCKS[clock_key].time, 1/30)

    def test_action_switch_resets_clock_after_unwrapped_playback(self):
        clock = particles.PlaybackClock()
        times = [clock.sample(f, 0, 30, 30, True, 'Stand') for f in (29, 30, 0, 1)]
        self.assertAlmostEqual(times[-1], 32/30)
        self.assertAlmostEqual(clock.sample(1, 0, 30, 30, True, 'Spell'), 1/30)
        self.assertAlmostEqual(clock.sample(1, 0, 30, 30, True, 'Spell'), 1/30)

    def test_second_model_sequence_switch_is_not_hidden_by_first_emitter(self):
        first, second = self.emitter(), self.emitter()
        particles.update_scene(self.scene)
        first_state, second_state = self.state(first), self.state(second)
        self.assertEqual(second_state.serial, 2)
        self.activate(second, 'Spell')
        particles.update_scene(self.scene)
        self.assertEqual(self.state(second).serial, 7)
        self.assertIsNot(self.state(second), second_state)
        self.assertIs(self.state(first), first_state)
        self.assertEqual(first_state.serial, 2)


if __name__ == '__main__':
    unittest.main(argv=[sys.argv[0]])

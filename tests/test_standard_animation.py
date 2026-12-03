"""Exact/dense standard skeletal animation regressions (run inside Blender).

blender --background --factory-startup --disable-autoexec --threads 2 \
    --python-exit-code 1 --python tests/test_standard_animation.py
"""
import importlib
import json
import math
import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

import bpy
from mathutils import Euler, Quaternion

ROOT = Path(os.environ.get('WC3_ADDON_ROOT', Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(ROOT))
import io_scene_warcraft_3 as addon
from io_scene_warcraft_3 import classes, importer


def sampler():
    try:
        module = importlib.import_module('io_scene_warcraft_3.glb_animation')
    except ModuleNotFoundError:
        raise AssertionError('temporary sampled_skeletal_actions implementation is missing') from None
    return module.sampled_skeletal_actions


def curve(action, owner, path, axis, values, interpolation='BEZIER'):
    fc = importer.create_fcurve(action, owner, path, axis)
    for frame, value in values:
        key = fc.keyframe_points.insert(frame, value)
        key.interpolation = interpolation
        key.handle_left_type = key.handle_right_type = 'FREE'
        key.handle_left = (frame - .31, value - .13)
        key.handle_right = (frame + .37, value + .29)
    fc.update()
    return fc


def new_action(arm, name, end=9., channel='armature', owner=None):
    action = bpy.data.actions.new(name)
    action.use_fake_user = True
    action['wc3_armature_name'] = owner or arm.name
    action['wc3_sequence_name'] = name
    if channel is not None:
        action['wc3_channel'] = channel
    action['glb_sequence_duration_frames'] = 8.4
    for axis in range(3):
        curve(action, arm, 'pose.bones["Root"].rotation_euler', axis,
              [(0., axis * .03), (1.3, .7 + axis * .21), (end, 2.1 - axis * .4)])
    fc = curve(action, arm, 'pose.bones["Root"].location', 0, [(0., 0.), (end, 2.)])
    fc.modifiers.new('CYCLES')
    return action


def fixture():
    bpy.ops.object.select_all(action='SELECT')
    bpy.ops.object.delete(use_global=False)
    for action in list(bpy.data.actions):
        bpy.data.actions.remove(action)
    armdata = bpy.data.armatures.new('ExactRig')
    arm = bpy.data.objects.new('ExactRig', armdata)
    bpy.context.collection.objects.link(arm)
    bpy.context.view_layer.objects.active = arm
    arm.select_set(True)
    bpy.ops.object.mode_set(mode='EDIT')
    for name, x in [('Root', 0), ('Unused', 1)]:
        bone = armdata.edit_bones.new(name)
        bone.head, bone.tail = (x, 0, 0), (x, 1, 0)
    bpy.ops.object.mode_set(mode='OBJECT')
    arm.pose.bones['Root'].rotation_mode = 'XYZ'
    first = new_action(arm, 'First')
    second = new_action(arm, 'Second', channel=None)  # legacy skeletal tag
    foreign = new_action(arm, 'Foreign', owner='OtherRig')
    shader = new_action(arm, 'Shader', channel='shader')
    child = bpy.data.actions.new('Child')
    child['wc3_armature_name'] = arm.name  # default channel must NOT imply skeleton
    curve(child, arm, 'location', 0, [(0., 0.), (99., 3.)])
    data = arm.animation_data
    for i, action in enumerate((first, second, foreign)):
        track = data.nla_tracks.new()
        track.name = 'OriginalTrack' + str(i)
        strip = track.strips.new(action.name, 0, action)
        track.mute = i == 1
        strip.mute = i == 2
    data.nla_tracks[0].is_solo = True
    data.action = first
    bpy.context.scene.render.fps, bpy.context.scene.render.fps_base = 30, 1.
    bpy.context.scene.frame_start, bpy.context.scene.frame_end = 2, 77
    bpy.context.scene.frame_set(3, subframe=.375)
    arm.pose.bones['Unused'].location = (.3, .2, .1)
    bpy.context.view_layer.update()
    return arm, first, second


def simple_rna(item):
    result = []
    for prop in item.bl_rna.properties:
        if prop.identifier == 'rna_type' or prop.type in {'POINTER', 'COLLECTION'}:
            continue
        value = getattr(item, prop.identifier)
        if getattr(prop, 'is_array', False):
            value = tuple(value)
        result.append((prop.identifier, value))
    return tuple(result)


def action_snapshot(action):
    return (tuple(action.frame_range), action.use_frame_range,
            tuple((fc.data_path, fc.array_index, fc.mute, fc.extrapolation,
                   tuple(simple_rna(k) for k in fc.keyframe_points),
                   tuple(simple_rna(m) for m in fc.modifiers))
                  for fc in importer._iter_action_fcurves(action)))


def scene_snapshot(arm):
    data, scene = arm.animation_data, bpy.context.scene
    return {
        'action': data.action.as_pointer() if data.action else None,
        'slot': data.action_slot.as_pointer() if getattr(data, 'action_slot', None) else None,
        'tracks': tuple((t.as_pointer(), t.name, t.mute, t.is_solo,
                         tuple((s.as_pointer(), s.name, s.mute, s.action.as_pointer(),
                                getattr(s, 'action_slot_handle', None)) for s in t.strips))
                        for t in data.nla_tracks),
        'use_nla': data.use_nla,
        'frame': (scene.frame_current, scene.frame_subframe, scene.frame_start, scene.frame_end),
        'bones': tuple((b.name, b.rotation_mode, tuple(b.location), tuple(b.rotation_euler),
                        tuple(b.rotation_quaternion), tuple(b.rotation_axis_angle), tuple(b.scale),
                        tuple(v for row in b.matrix_basis for v in row)) for b in arm.pose.bones),
        'actions': tuple(sorted(a.name for a in bpy.data.actions)),
    }


def temp_curves(action, bone='Root', prop='rotation_quaternion'):
    return sorted((fc for fc in importer._iter_action_fcurves(action)
                   if fc.data_path == 'pose.bones["' + bone + '"].' + prop),
                  key=lambda fc: fc.array_index)


def glb(path):
    raw = Path(path).read_bytes()
    magic, version, size = struct.unpack_from('<III', raw)
    assert (magic, version, size) == (0x46546C67, 2, len(raw))
    n, kind = struct.unpack_from('<II', raw, 12)
    assert kind == 0x4E4F534A
    doc = json.loads(raw[20:20+n])
    binary = raw[28+n:]
    return doc, binary


def accessor(doc, binary, index):
    item = doc['accessors'][index]
    view = doc['bufferViews'][item['bufferView']]
    components = {'SCALAR': 1, 'VEC3': 3, 'VEC4': 4}[item['type']]
    assert item['componentType'] == 5126
    start = view.get('byteOffset', 0) + item.get('byteOffset', 0)
    stride = view.get('byteStride', components * 4)
    return [struct.unpack_from('<' + 'f' * components, binary, start + i * stride)
            for i in range(item['count'])]


def stock_export(path):
    result = bpy.ops.export_scene.gltf(
        filepath=str(path), export_format='GLB', use_selection=True,
        export_animations=True, export_animation_mode='ACTIONS',
        export_force_sampling=False, export_anim_single_armature=False,
        export_frame_range=False, export_optimize_animation_size=False,
        export_yup=False, export_extras=False)
    assert result == {'FINISHED'}
    return glb(path)


class ExactSkeletalTests(unittest.TestCase):
    def setUp(self):
        self.arm, self.first, self.second = fixture()

    def test_temporary_dense_quaternion_actions_crop_exact_end_without_source_edits(self):
        original = {a.name: action_snapshot(a) for a in bpy.data.actions}
        before = scene_snapshot(self.arm)
        source_rot = temp_curves(self.first, prop='rotation_euler')
        with sampler()(self.arm) as prepared:
            self.assertEqual(set(prepared), {'keep_animations', 'animation_names'})
            self.assertEqual(set(prepared['animation_names'].values()), {'First', 'Second'})
            self.assertEqual(set(prepared['keep_animations']), set(prepared['animation_names']))
            for name in prepared['keep_animations']:
                self.assertNotIn(name, original)
                action = bpy.data.actions[name]
                curves = list(importer._iter_action_fcurves(action))
                self.assertEqual(len(curves), 10, 'sample only the animated bone; complete its TRS')
                self.assertTrue(all(fc.data_path.startswith('pose.bones["Root"]') for fc in curves))
                rotations = temp_curves(action)
                self.assertEqual(len(rotations), 4)
                times = [k.co.x for k in rotations[0].keyframe_points]
                self.assertAlmostEqual(times[0], 0.)
                self.assertAlmostEqual(times[-1], 8.4, places=5)
                self.assertFalse(any(t > 8.40001 for t in times), 'rounded padding must be cropped')
                for frame in (0., .25, .5, 1.25, 1.3, 8.25, 8.4):
                    self.assertTrue(any(abs(t-frame) < 1e-5 for t in times), frame)
                self.assertTrue(all(k.interpolation == 'LINEAR' for fc in curves for k in fc.keyframe_points))
                self.assertTrue(all(len(fc.modifiers) == 0 for fc in curves))
                quats = [Quaternion(tuple(fc.evaluate(t) for fc in rotations)) for t in times]
                self.assertTrue(all(a.dot(b) >= 0 for a, b in zip(quats, quats[1:])))
                if prepared['animation_names'][name] == 'First':
                    for t in (.25, 1.3, 4.75, 8.4):
                        expected = Euler(tuple(fc.evaluate(t) for fc in source_rot), 'XYZ').to_quaternion()
                        actual = Quaternion(tuple(fc.evaluate(t) for fc in rotations)).normalized()
                        self.assertLess(actual.rotation_difference(expected).angle, 1e-4, t)
                self.assertEqual({a.name: action_snapshot(a) for a in bpy.data.actions if a.name in original}, original)
            self.assertTrue(all(s.mute for t in list(self.arm.animation_data.nla_tracks)[:3] for s in t.strips))
        self.assertEqual(scene_snapshot(self.arm), before)
        self.assertEqual({a.name: action_snapshot(a) for a in bpy.data.actions}, original)

    def test_yield_exception_restores_action_slot_nla_bones_frame_and_curves(self):
        before = scene_snapshot(self.arm)
        original = {a.name: action_snapshot(a) for a in bpy.data.actions}
        with self.assertRaisesRegex(RuntimeError, 'caller failed'):
            with sampler()(self.arm):
                self.arm.pose.bones['Root'].location = (19., 2., 1.)
                self.arm.pose.bones['Unused'].rotation_mode = 'ZYX'
                bpy.context.scene.frame_set(27, subframe=.625)
                raise RuntimeError('caller failed')
        self.assertEqual(scene_snapshot(self.arm), before)
        self.assertEqual({a.name: action_snapshot(a) for a in bpy.data.actions}, original)

    def test_preparation_exception_removes_partial_actions_and_tracks(self):
        before = scene_snapshot(self.arm)
        original = {a.name: action_snapshot(a) for a in bpy.data.actions}
        real_create, calls = importer.create_fcurve, []
        def fail_second_action(*args, **kwargs):
            calls.append(args[0])
            if len(calls) == 14:
                raise RuntimeError('preparation failed')
            return real_create(*args, **kwargs)
        prepare = sampler()
        with patch.object(importer, 'create_fcurve', fail_second_action):
            with self.assertRaisesRegex(RuntimeError, 'preparation failed'):
                with prepare(self.arm):
                    self.fail('preparation must fail before yield')
        self.assertEqual(scene_snapshot(self.arm), before)
        self.assertEqual({a.name: action_snapshot(a) for a in bpy.data.actions}, original)

    def test_old_actions_use_actual_range_not_guessed_padding(self):
        del self.first['glb_sequence_duration_frames']
        with sampler()(self.arm, export_all=False) as prepared:
            action = bpy.data.actions[prepared['keep_animations'][0]]
            self.assertAlmostEqual(max(k.co.x for fc in importer._iter_action_fcurves(action)
                                       for k in fc.keyframe_points), 9.)

    def test_muted_bone_constraint_fails_clearly_instead_of_integer_sampling(self):
        self.arm.pose.bones['Root'].constraints.new('COPY_LOCATION').mute = True
        before = scene_snapshot(self.arm)
        with self.assertRaisesRegex(RuntimeError, '(?i)constraint'):
            with sampler()(self.arm):
                self.fail('constraints trigger stock integer baking even when muted')
        self.assertEqual(scene_snapshot(self.arm), before)

    def test_actual_glb_preserves_fractional_rotations_and_active_clip_isolation(self):
        before = scene_snapshot(self.arm)
        source_rot = temp_curves(self.first, prop='rotation_euler')
        with tempfile.TemporaryDirectory() as folder:
            with sampler()(self.arm, export_all=False) as prepared:
                self.assertEqual(list(prepared['animation_names'].values()), ['First'])
                doc, binary = stock_export(Path(folder) / 'active.glb')
                animations = doc.get('animations', [])
                self.assertEqual([a['name'] for a in animations], prepared['keep_animations'])
                animation = animations[0]
                rotations = [c for c in animation['channels'] if c['target']['path'] == 'rotation'
                             and doc['nodes'][c['target']['node']]['name'] == 'Root']
                self.assertEqual(len(rotations), 1)
                sample = animation['samplers'][rotations[0]['sampler']]
                self.assertEqual(sample['interpolation'], 'LINEAR')
                times = [v[0] for v in accessor(doc, binary, sample['input'])]
                values = accessor(doc, binary, sample['output'])
                self.assertAlmostEqual(times[-1], .28, places=6)
                for frame in (.25, 1.3, 4.75, 8.4):
                    i = min(range(len(times)), key=lambda j: abs(times[j]-frame/30.))
                    self.assertAlmostEqual(times[i], frame/30., places=6)
                    x, y, z, w = values[i]
                    actual = Quaternion((w, x, y, z))
                    expected = Euler(tuple(fc.evaluate(frame) for fc in source_rot), 'XYZ').to_quaternion()
                    self.assertLess(actual.rotation_difference(expected).angle, 1e-4, frame)
                self.assertGreater(len(times), 34)
        self.assertEqual(scene_snapshot(self.arm), before)

    def test_near_authored_and_uniform_times_keep_their_own_values_in_actual_glb(self):
        # BoneGuard Death's LINEAR frame 191.49 was merged with frame 191.5
        # by FCurve.update(), retaining the earlier time but the later value.
        action = bpy.data.actions.new('NearCoincidentLinear')
        action['wc3_armature_name'] = self.arm.name
        action['wc3_channel'] = 'armature'
        action['glb_sequence_duration_frames'] = 2.
        fc = curve(action, self.arm, 'pose.bones["Root"].location', 0,
                   [(0., 0.), (1.49, 149000.), (2., 200000.)], 'LINEAR')
        self.arm.animation_data.action = action
        before = action_snapshot(action)
        state = scene_snapshot(self.arm)
        with tempfile.TemporaryDirectory() as folder:
            with sampler()(self.arm, export_all=False) as prepared:
                dense = bpy.data.actions[prepared['keep_animations'][0]]
                translation = temp_curves(dense, prop='location')[0]
                times = [k.co.x for k in translation.keyframe_points]
                self.assertTrue(any(abs(t-1.49)<1e-6 for t in times))
                self.assertFalse(any(abs(t-1.5)<1e-6 for t in times))
                self.assertTrue(all(b-a >= .019999 for a,b in zip(times,times[1:])))
                translation.update()  # later Blender updates must not change retained values
                for key in translation.keyframe_points:
                    self.assertAlmostEqual(key.co.y, fc.evaluate(key.co.x), delta=.05)
                doc, binary = stock_export(Path(folder) / 'near-coincident.glb')
                animation = doc['animations'][0]
                channel = next(c for c in animation['channels'] if c['target']['path']=='translation'
                               and doc['nodes'][c['target']['node']]['name']=='Root')
                sample = animation['samplers'][channel['sampler']]
                exported_times = [v[0]*30. for v in accessor(doc, binary, sample['input'])]
                values = accessor(doc, binary, sample['output'])
                for frame in (1.2725, 1.375, 1.49, 1.495, 1.5, 1.75):
                    i = max(i for i,t in enumerate(exported_times) if t <= frame + 1e-6)
                    j = min(i+1, len(exported_times)-1)
                    mix = (frame-exported_times[i])/(exported_times[j]-exported_times[i]) if i!=j else 0.
                    actual = values[i][0] + (values[j][0]-values[i][0])*mix
                    self.assertAlmostEqual(actual, fc.evaluate(frame), delta=.1, msg=str(frame))
        self.assertEqual(action_snapshot(action), before)
        self.assertEqual(scene_snapshot(self.arm), state)

    def test_full_operator_long_clip_keeps_collision_safe_source_values(self):
        from types import SimpleNamespace
        from io_scene_warcraft_3 import operators
        action = bpy.data.actions.new('LongNearCoincidentLinear')
        action['wc3_armature_name'] = self.arm.name
        action['wc3_channel'] = 'armature'
        action['glb_sequence_duration_frames'] = 255.03
        fc = curve(action, self.arm, 'pose.bones["Root"].location', 0,
                   [(0., 0.), (190.47, 152473.), (191.49, 154166.),
                    (192.54, 155859.), (255.03, 256616.)], 'LINEAR')
        self.arm.animation_data.action = action
        mesh = bpy.data.meshes.new('LongClipMesh')
        mesh.from_pydata([(0,0,0),(1,0,0),(0,0,1)], [], [(0,1,2)])
        ob = bpy.data.objects.new('LongClipMesh', mesh)
        bpy.context.collection.objects.link(ob)
        ob.parent = self.arm
        group = ob.vertex_groups.new(name='Root')
        group.add([0,1,2], 1., 'REPLACE')
        ob.modifiers.new('Skin','ARMATURE').object = self.arm
        mat = bpy.data.materials.new('LongClipMaterial')
        mat.use_nodes = True
        mesh.materials.append(mat)
        before, state = action_snapshot(action), scene_snapshot(self.arm)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'full-operator-long.glb'
            op = SimpleNamespace(filepath=str(path), exportAnimations=True, exportAllActions=False,
                                 skipHiddenSpellMeshes=False, skipOutlineShells=False,
                                 skipStackedHaloClouds=False, exportCamerasAndLights=False,
                                 report=lambda *_: None)
            self.assertEqual(operators._export_glb_core(op,bpy.context), {'FINISHED'})
            doc, binary = glb(path)
            self.assertEqual([a['name'] for a in doc['animations']], [action.name])
            animation = doc['animations'][0]
            channel = next(c for c in animation['channels'] if c['target']['path']=='translation'
                           and doc['nodes'][c['target']['node']]['name']=='Root')
            sample = animation['samplers'][channel['sampler']]
            times = [v[0]*30. for v in accessor(doc,binary,sample['input'])]
            values = accessor(doc,binary,sample['output'])
            self.assertTrue(all(b-a > .01998 for a,b in zip(times,times[1:])),
                            'exported samples must remain safe under Blender near-key merging')
            self.assertTrue(any(abs(t-191.49)<2e-5 for t in times))
            self.assertAlmostEqual(times[-1],255.03,places=4)
            for frame in (191.2725,191.375,191.49,191.495,191.5,191.75):
                i = max(i for i,t in enumerate(times) if t<=frame)
                j = i+1
                mix = (frame-times[i])/(times[j]-times[i])
                actual = values[i][0]+(values[j][0]-values[i][0])*mix
                self.assertAlmostEqual(actual,fc.evaluate(frame),delta=.1,msg=str(frame))
            self.assertEqual(action_snapshot(action),before)
            self.assertEqual(scene_snapshot(self.arm),state)
            prior_actions = set(bpy.data.actions)
            self.assertEqual(bpy.ops.import_scene.gltf(filepath=str(path)), {'FINISHED'})
            imported = next(a for a in bpy.data.actions if a not in prior_actions
                            and any(c.data_path.endswith('.location') for c in importer._iter_action_fcurves(a)))
            recovered = next(c for c in importer._iter_action_fcurves(imported)
                             if c.data_path.endswith('.location') and c.array_index==0)
            for frame in (191.2725,191.375,191.49,191.5,191.75):
                self.assertAlmostEqual(recovered.evaluate(frame),fc.evaluate(frame),delta=.1,msg=str(frame))

    def test_multislot_action_is_rejected_without_foreign_channels_or_state_changes(self):
        from types import SimpleNamespace
        from io_scene_warcraft_3 import operators
        action = bpy.data.actions.new('DisjointSlotChannels')
        action['wc3_armature_name'] = self.arm.name
        action['wc3_channel'] = 'armature'
        action['glb_sequence_duration_frames'] = 2.
        own = action.slots.new('OBJECT', self.arm.name)
        other = action.slots.new('OBJECT', 'UnrelatedRig')
        strip = action.layers.new('Layer').strips.new(type='KEYFRAME')
        for slot, axis, value in ((own, 0, 3.), (other, 1, 999.)):
            fc = strip.channelbag(slot, ensure=True).fcurves.new(
                'pose.bones["Root"].location', index=axis)
            fc.keyframe_points.insert(0., value)
            fc.keyframe_points.insert(2., value)
            fc.update()
        self.arm.animation_data.action = action
        self.arm.animation_data.action_slot = own
        before = scene_snapshot(self.arm)
        original = action_snapshot(action)
        with tempfile.TemporaryDirectory() as folder:
            for export_all in (False, True):
                with self.subTest(export_all=export_all):
                    path = Path(folder) / ('slots-' + str(export_all) + '.glb')
                    reports = []
                    op = SimpleNamespace(filepath=str(path), exportAnimations=True,
                                         exportAllActions=export_all,
                                         report=lambda level, message: reports.append(message))
                    self.assertEqual(operators._export_glb_core(op, bpy.context), {'CANCELLED'})
                    self.assertTrue(any('slot' in message.lower() for message in reports), reports)
                    self.assertFalse(path.exists(), 'unsupported slots must not silently serialize')
                    self.assertEqual(scene_snapshot(self.arm), before)
                    self.assertEqual(action_snapshot(action), original)

    def test_no_skeletal_curves_is_empty_but_hides_original_active_action(self):
        self.arm.animation_data.action = bpy.data.actions['Child']
        before = scene_snapshot(self.arm)
        with sampler()(self.arm, export_all=False) as prepared:
            self.assertEqual(prepared, {'keep_animations': [], 'animation_names': {}})
            self.assertIsNone(self.arm.animation_data.action)
            self.assertTrue(all(s.mute for t in self.arm.animation_data.nla_tracks for s in t.strips))
        self.assertEqual(scene_snapshot(self.arm), before)


class ImportedDurationTests(unittest.TestCase):
    def test_new_import_records_unrounded_duration_without_changing_preview_range(self):
        fixture()
        model = classes.WarCraft3Model()
        model.name = 'FractionalImport'
        bone = classes.WarCraft3Bone()
        bone.node = classes.WarCraft3Node()
        bone.node.id, bone.node.name, bone.node.parent = 0, 'ImportedRoot', -1
        track = classes.WarCraft3GeosetTransformation()
        track.times, track.values = [1000, 1200], [(0., 0., 0.), (1., 0., 0.)]
        track.tracks_count, track.interpolation_type = 2, 1
        bone.node.translations = track
        model.nodes, model.pivot_points = [bone], [(0., 0., 0.)]
        sequence = classes.WarCraft3Sequence()
        sequence.name, sequence.interval_start, sequence.interval_end = 'Short', 1000, 1280
        model.sequences = [sequence]
        arm, names = importer.create_armature_object(model, [], 1.)
        importer.create_armature_actions(arm, model, 1000./30., names)
        action = next(a for a in bpy.data.actions if a.get('wc3_armature_name') == arm.name
                      and a.get('wc3_sequence_name') == 'Short')
        self.assertAlmostEqual(action.get('glb_sequence_duration_frames', -1), 8.4)
        self.assertEqual(tuple(action.frame_range), (0., 8.), 'preview padding/range must remain unchanged')
        item = next(s for s in arm.data.warcraft_3.sequencesList if s.name == 'Short')
        self.assertAlmostEqual(getattr(item, 'glb_sequence_duration_frames', -1), 8.4, places=5)


if __name__ == '__main__':
    addon.register()
    unittest.main(argv=[sys.argv[0]], verbosity=2)

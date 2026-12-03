"""Temporary, dense local-bone TRS Actions for the stock glTF direct-key path.

The caller must export ACTIONS with force_sampling, anim_single_armature,
frame_range and animation-size optimization disabled, then filter/rename using
the yielded names. No source FCurve, handle, modifier or preview range is edited.
"""
from array import array
from bisect import bisect_left
from contextlib import contextmanager
import math
import operator

import bpy
from mathutils import Euler, Matrix, Quaternion, Vector

from . import importer


_TRS_SIZES = {'location': 3, 'rotation_euler': 3,
              'rotation_quaternion': 4, 'rotation_axis_angle': 4, 'scale': 3}
_IDENTITY = Matrix.Identity(4)


def _skeletal_curves(action, armature):
    """Resolve actual pose-bone channels, never child/shader Actions by default."""
    if (action.get('wc3_armature_name') != armature.name or
            action.get('wc3_channel', 'armature') != 'armature' or
            action.get('wc3_sequence_name') == '#UNANIMATED' or
            action.name.startswith('#UNANIMATED')):
        return {}
    # Imported clips have one slot. Combining arbitrary channelbags would apply
    # another object's disjoint axes to this rig. Reject rather than guess.
    if len(getattr(action, 'slots', ())) > 1:
        raise RuntimeError('Skeletal GLB export does not support multi-slot Actions: ' + action.name)
    bones = {}
    for fc in importer._iter_action_fcurves(action):
        path, _, prop = fc.data_path.rpartition('.')
        if (not path.startswith('pose.bones[') or prop not in _TRS_SIZES or
                not fc.keyframe_points or fc.mute or
                not 0 <= fc.array_index < _TRS_SIZES[prop]):
            continue
        try:
            bone = armature.path_resolve(path)
        except (ValueError, KeyError):
            continue
        if not isinstance(bone, bpy.types.PoseBone):
            continue
        channels = bones.setdefault(bone.name, {})
        key = (prop, fc.array_index)
        if key in channels:
            raise RuntimeError('Cannot export ambiguous skeletal channels in Action ' + action.name)
        channels[key] = fc
    return bones


def _sample_times(action, bones, samples_per_frame):
    """Retain collision-safe times: exact boundaries, authored keys, then grid.

    Blender update/reimport can merge keys within 0.01 frame and transfer a later
    value onto an earlier timestamp. A conservative 0.02-frame separation avoids
    that corruption. Near an authored key we omit a grid point, not move either
    point's value. Near-coincident authored keys are deterministically thinned;
    exact clip boundaries take precedence. Values are evaluated after selection.
    """
    duration = action.get('glb_sequence_duration_frames')
    if duration is None:
        start, end = map(float, action.frame_range)
    else:
        if not isinstance(duration, (int, float)) or not math.isfinite(duration) or duration < 0:
            raise RuntimeError('Invalid exact sequence duration on Action ' + action.name)
        start, end = 0., float(duration)
    if not (math.isfinite(start) and math.isfinite(end)) or end <= start:
        raise RuntimeError('Direct skeletal export requires a positive clip duration: ' + action.name)
    # Work at Blender's float32 key precision BEFORE resolving collisions.
    terminal = array('f', [end-start])[0]
    separation = .02
    if terminal < separation:
        raise RuntimeError('Clip duration is below collision-safe key spacing (0.02 frame): ' + action.name)
    authored = sorted(set(array('f', (float(k.co.x)-start for channels in bones.values()
                                    for fc in channels.values() for k in fc.keyframe_points
                                    if start <= k.co.x <= end))))
    anchors = [0.]
    for time in authored:
        if time-anchors[-1] >= separation and terminal-time >= separation:
            anchors.append(time)
    anchors.append(terminal)
    # The sorted anchor list makes grid filtering O(n log n), even for the long
    # birth clips. Do not compare every sample with every other sample.
    grid = []
    last_grid = -math.inf
    for time in array('f', (i / samples_per_frame
                            for i in range(math.floor((end-start)*samples_per_frame) + 1))):
        i = bisect_left(anchors, time)
        if (i == 0 or i == len(anchors) or time-anchors[i-1] < separation or
                anchors[i]-time < separation or time-last_grid < separation):
            continue
        grid.append(time)
        last_grid = time
    return start, end, sorted(anchors + grid)


def _values(channels, prop, defaults, frame):
    return tuple(channels[(prop, i)].evaluate(frame) if (prop, i) in channels else value
                 for i, value in enumerate(defaults))


def _write_curve(action, armature, path, axis, times, values):
    fc = importer.create_fcurve(action, armature, path, axis)
    points = fc.keyframe_points
    points.add(len(times))
    coordinates = array('f', (component for pair in zip(times, values) for component in pair))
    points.foreach_set('co', coordinates)
    # Bulk interpolation avoids a Python/RNA call for every dense sample.
    linear = bpy.types.Keyframe.bl_rna.properties['interpolation'].enum_items['LINEAR'].value
    points.foreach_set('interpolation', array('i', [linear]) * len(times))
    # Retained samples are at least 0.02 frame apart, so later Blender/export
    # or stock-reimport updates cannot merge a grid value into an authored key.
    fc.update()


def _fill_action(temporary, armature, bones, source_modes, start, end, times):
    for bone_name, channels in bones.items():
        location, rotation, scale = [], [], []
        previous = None
        mode = source_modes[bone_name]
        for i, time in enumerate(times):
            # Evaluate the true final time, not a rounded/padded source endpoint.
            frame = end if i == len(times)-1 else start + time
            location.append(_values(channels, 'location', (0., 0., 0.), frame))
            scale.append(_values(channels, 'scale', (1., 1., 1.), frame))
            if mode == 'QUATERNION':
                quat = Quaternion(_values(channels, 'rotation_quaternion', (1., 0., 0., 0.), frame))
                if quat.magnitude == 0:
                    quat = Quaternion()
                else:
                    quat.normalize()
            elif mode == 'AXIS_ANGLE':
                angle, x, y, z = _values(channels, 'rotation_axis_angle', (0., 0., 1., 0.), frame)
                axis = Vector((x, y, z))
                quat = Quaternion(axis, angle) if axis.length_squared else Quaternion()
            else:
                quat = Euler(_values(channels, 'rotation_euler', (0., 0., 0.), frame), mode).to_quaternion()
            if previous is not None and quat.dot(previous) < 0:
                quat.negate()
            previous = quat.copy()
            rotation.append(tuple(quat))
        path = armature.pose.bones[bone_name].path_from_id()
        for prop, values, axes in (('location', location, 3),
                                   ('rotation_quaternion', rotation, 4), ('scale', scale, 3)):
            for axis in range(axes):
                _write_curve(temporary, armature, path + '.' + prop, axis, times,
                             (value[axis] for value in values))


def _bone_state(armature):
    return [(bone, bone.rotation_mode, bone.matrix_basis.copy(),
             tuple(bone.location), tuple(bone.rotation_euler), tuple(bone.rotation_quaternion),
             tuple(bone.rotation_axis_angle), tuple(bone.scale)) for bone in armature.pose.bones]


@contextmanager
def sampled_skeletal_actions(armature, export_all=True, samples_per_frame=4):
    """Yield stock-glTF clip filtering/renaming data, restoring even failed prep.

    Source local FCurves (including Euler/BEZIER handles and modifiers) are
    evaluated directly at collision-safe quarter-frames/authored times and the
    exact end. Boundaries win over authored times, which win over grid times.
    Missing bone channels are neutral, like the importer's sequence reset, not
    taken from the currently previewed pose. Only keyed bones are densely baked.
    The outer exporter is responsible for suspending particle/preview callbacks.

    Constraints are intentionally rejected, including muted ones: stock glTF
    otherwise silently switches these curves back to integer-frame baking.
    """
    prepared = {'keep_animations': [], 'animation_names': {}}
    try:
        samples_per_frame = operator.index(samples_per_frame)
    except TypeError:
        raise ValueError('samples_per_frame must be a positive integer') from None
    if samples_per_frame < 1:
        raise ValueError('samples_per_frame must be a positive integer')
    if armature is None or armature.type != 'ARMATURE':
        yield prepared
        return

    had_animation_data = armature.animation_data is not None
    data = armature.animation_data
    original_action = data.action if data else None
    original_slot = getattr(data, 'action_slot', None)
    candidates = list(bpy.data.actions) if export_all else ([original_action] if original_action else [])
    actions = [(action, bones) for action in candidates
               if (bones := _skeletal_curves(action, armature))]
    if actions:
        constrained = [bone.name for bone in armature.pose.bones if bone.constraints]
        if constrained:
            raise RuntimeError('Exact skeletal GLB export cannot preserve constraints (even muted): ' +
                               ', '.join(constrained[:8]))
        if data and any(fc.data_path.startswith('pose.bones[') for fc in data.drivers):
            raise RuntimeError('Exact skeletal GLB export cannot preserve driven bone channels')
    if not had_animation_data and not actions:
        yield prepared
        return

    scene = bpy.context.scene
    original_frame = (scene.frame_current, scene.frame_subframe, scene.frame_start, scene.frame_end)
    bone_state = _bone_state(armature)
    source_modes = {bone.name: mode for bone, mode, *_ in bone_state}
    tracks = [(track, track.mute, track.is_solo, [(strip, strip.mute) for strip in track.strips])
              for track in data.nla_tracks] if data else []
    original_use_nla = data.use_nla if data else True
    original_tweak = data.use_tweak_mode if data else False
    temporary_actions, temporary_tracks = [], []
    try:
        if data is None:
            data = armature.animation_data_create()
        data.use_tweak_mode = False
        data.action = None
        data.use_nla = False
        for track, _, _, strips in tracks:
            track.mute = True
            track.is_solo = False
            # ACTIONS discovery tests strip.mute, not track.mute, in stock glTF.
            for strip, _ in strips:
                strip.mute = True
        for bone, *_ in bone_state:
            bone.matrix_basis = _IDENTITY
        for source, bones in actions:
            start, end, times = _sample_times(source, bones, samples_per_frame)
            if len(times) < 2:
                raise RuntimeError('Clip duration is below Blender keyframe precision: ' + source.name)
            temporary = bpy.data.actions.new('__WC3_GLB__' + source.name)
            temporary_actions.append(temporary)  # own it before any fallible preparation
            _fill_action(temporary, armature, bones, source_modes, start, end, times)
            track = data.nla_tracks.new()
            temporary_tracks.append(track)
            track.name = temporary.name
            strip = track.strips.new(temporary.name, 0, temporary)
            if hasattr(strip, 'action_slot'):
                strip.action_slot = data.action_slot
            track.mute = True  # no scene blending, but discoverable by stock ACTIONS
            strip.mute = False
            prepared['keep_animations'].append(track.name)
            prepared['animation_names'][track.name] = source.name
            for bone_name in bones:
                armature.pose.bones[bone_name].rotation_mode = 'QUATERNION'
        # The NLA track names above control stock ACTIONS output. An active source
        # Action would bypass isolation; an active temp would be gathered twice.
        data.action = None
        yield prepared
    finally:
        # Do not let cleanup of one stage prevent the remaining restoration.
        try:
            if data:
                data.use_tweak_mode = False
                data.action = None
            for track in reversed(temporary_tracks):
                data.nla_tracks.remove(track)
        finally:
            try:
                for action in reversed(temporary_actions):
                    bpy.data.actions.remove(action)
            finally:
                try:
                    # Setting is_solo=False on ANY track clears the solo track
                    # globally in Blender. Restore true flags only after muting.
                    for track, mute, solo, strips in tracks:
                        track.mute = mute
                        for strip, strip_mute in strips:
                            strip.mute = strip_mute
                    for track, _, solo, _ in tracks:
                        if solo:
                            track.is_solo = True
                    data.action = original_action
                    if hasattr(data, 'action_slot'):
                        data.action_slot = original_slot
                    data.use_nla = original_use_nla
                    data.use_tweak_mode = original_tweak
                finally:
                    try:
                        frame, subframe, first, last = original_frame
                        scene.frame_start, scene.frame_end = first, last
                        if scene.frame_current != frame or scene.frame_subframe != subframe:
                            scene.frame_set(frame, subframe=subframe)
                    finally:
                        for bone, mode, basis, loc, euler, quat, axis_angle, scale in bone_state:
                            bone.rotation_mode = mode
                            bone.matrix_basis = basis
                            # Matrix decomposition can perturb even unchanged Euler
                            # values. Restore all raw representations exactly too.
                            bone.location, bone.rotation_euler = loc, euler
                            bone.rotation_quaternion, bone.rotation_axis_angle = quat, axis_angle
                            bone.scale = scale
                        if not had_animation_data:
                            armature.animation_data_clear()

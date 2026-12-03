"""Value oracle for 2.mdx Galaxy rotation and KMTA, not framebuffer parity."""
from bisect import bisect_right
import math
import os
from pathlib import Path
import sys

import bpy
from mathutils import Quaternion

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
import io_scene_warcraft_3 as addon
from io_scene_warcraft_3 import classes, importer
from verify_render_fixture import source_model


def reference(track, absolute_ms, start, end, default):
    # Independent value oracle for STEP/LINEAR source tracks only.
    assert track.interpolation_type in (0, 1)
    pairs = sorted((t, v) for t, v in zip(track.times, track.values) if start <= t <= end)
    if not pairs:
        return default
    index = bisect_right([t for t, _ in pairs], absolute_ms)-1
    if index < 0:
        return pairs[0][1]
    if index == len(pairs)-1 or track.interpolation_type == 0:
        return pairs[index][1]
    ta, va = pairs[index]
    tb, vb = pairs[index+1]
    amount = (absolute_ms-ta)/(tb-ta)
    if isinstance(va, (float, int)):
        return va*(1-amount)+vb*amount
    return tuple(Quaternion(va).slerp(Quaternion(vb), amount))


addon.register()
props = classes.MDXImportProperties()
props.mdx_file_path = str(Path(os.environ.get('WC3_WORK_DIR', ROOT.parent / 'Work')) / '2.mdx')
props.texture_search_dir = os.path.dirname(props.mdx_file_path)
props.use_custom_fps, props.fps = True, 30
props.calculate_frame_time()
model = source_model(props)
arm = importer.load_warcraft_3_model(model, props)
sequence = next(s for s in model.sequences if s.name == 'Stand')
wc3 = arm.data.warcraft_3
wc3.sequencesListIndex = next(i for i, s in enumerate(wc3.sequencesList) if s.name == 'Stand')
galaxy = next(n for n in model.nodes if n.node.name == 'Galaxy')
rotation = galaxy.node.rotations
bone = arm.pose.bones['Galaxy']
checks = 0
for frame in (0., 1.5, 15., 30., 45., 59.):
    integer = math.floor(frame)
    bpy.context.scene.frame_set(integer, subframe=frame-integer)
    bpy.context.view_layer.update()
    period = model.global_sequences[rotation.global_sequence_id]
    expected = reference(rotation, frame*props.frame_time % period, 0, period, (1., 0., 0., 0.))
    actual_q = bone.rotation_euler.to_quaternion().normalized()
    expected_q = Quaternion(expected).normalized()
    difference = 2*math.acos(min(abs(actual_q.dot(expected_q)), 1.0))
    assert difference < .001, (frame, 'Galaxy angle difference', difference)
    seen = set()
    for material_index, material in enumerate(model.materials):
        mat = model.bpy_materials[material_index]
        if not mat.users:
            continue  # Unreferenced source materials are not evaluated by Blender.
        for layer_index, layer in enumerate(material.layers):
            track = layer.material_alpha
            if not track or not track.times or track.interpolation_type not in (0, 1):
                continue
            name = model.alpha_node_map.get(material_index, {}).get(layer_index)
            if not name or (material_index, name) in seen:
                continue
            seen.add((material_index, name))
            g = track.global_sequence_id
            global_ = isinstance(g, int) and 0 <= g < len(model.global_sequences)
            if global_:
                start, end = 0, model.global_sequences[g]
                ms = frame*props.frame_time % end
            else:
                start, end = sequence.interval_start, sequence.interval_end
                ms = start+frame*props.frame_time
            expected_alpha = reference(track, ms, start, end, layer.alpha)
            actual = mat.node_tree.nodes[name].inputs[1].default_value
            assert abs(actual-expected_alpha) < 2e-5, (frame, material_index, layer_index, actual, expected_alpha, mat.users, mat.node_tree.animation_data.action.name, [(f.data_path, f.evaluate(frame)) for f in importer._iter_action_fcurves(mat.node_tree.animation_data.action) if name in f.data_path])
            checks += 1
assert checks >= 60, checks
print('SALVATION_VALUE_ORACLE_OK Galaxy6 alpha_samples', checks)

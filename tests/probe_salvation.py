"""Source-backed animation diagnostic for Salvation Spire (not a parity test)."""
import json
import os
import sys
from pathlib import Path
import bpy
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
import io_scene_warcraft_3 as addon
from io_scene_warcraft_3 import classes, importer
from verify_render_fixture import source_model
addon.register()
p = classes.MDXImportProperties()
p.mdx_file_path = str(Path(os.environ.get('WC3_WORK_DIR', ROOT.parent / 'Work')) / '2.mdx')
p.texture_search_dir = os.path.dirname(p.mdx_file_path)
p.use_custom_fps = True
p.fps = 30
p.calculate_frame_time()
model = source_model(p)
rows = []
for n in model.nodes:
    for channel in ('translations', 'rotations', 'scalings'):
        t = getattr(n.node, channel)
        if t:
            rows.append({'node': n.node.name, 'channel': channel, 'global': t.global_sequence_id,
                         'interpolation': t.interpolation_type, 'times': t.times[:5], 'count': len(t.times)})
print('SOURCE_DIAGNOSTIC', json.dumps({'name': model.name, 'globals': model.global_sequences,
    'materials': [{'layers': [{'global': getattr(x.material_alpha, 'global_sequence_id', None),
                  'interpolation': getattr(x.material_alpha, 'interpolation_type', None),
                  'keys': len(x.material_alpha.times) if x.material_alpha else 0,
                  'texture_animation': x.texture_animation_id} for x in m.layers]} for m in model.materials],
    'nodes': rows, 'ribbons': len(model.ribbon_emitters),
    'emitters': len(model.particle_emitters_2)}, default=str))
arm = importer.load_warcraft_3_model(model, p)
wc3 = arm.data.warcraft_3
wc3.sequencesListIndex = next(i for i, s in enumerate(wc3.sequencesList) if s.name == 'Stand')
name = next(n.node.name for n in model.nodes if 'Galaxy' in n.node.name)
bone = arm.pose.bones.get(name)
if bone is None:
    name = next(b.name for b in arm.pose.bones if 'Galaxy' in b.name)
    bone = arm.pose.bones[name]
values = []
for frame in (0, 30, 59):
    bpy.context.scene.frame_set(frame)
    values.append((frame, tuple(bone.rotation_euler)))
assert values[0][1] != values[-1][1], ('frozen Galaxy', name, values)
print('GALAXY_VALUES', name, values)
print('PROBE_OK', arm.name)

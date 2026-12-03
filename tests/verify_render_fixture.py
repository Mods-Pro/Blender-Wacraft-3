"""Fixture-level material regression report and reproducible Blender preview.

blender --background --python-exit-code 1 --python tests/verify_render_fixture.py
  -- --render [--output <directory>]
Preview comparison is qualitative: lights, particles and frame clocks differ.
"""
import argparse
import json
import math
import os
from pathlib import Path
import sys
import tempfile

import bpy
from mathutils import Vector

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import io_scene_warcraft_3 as addon
from io_scene_warcraft_3 import classes, importer, parser, blp


def source_model(properties):
    original = importer.load_warcraft_3_model
    try:
        importer.load_warcraft_3_model = lambda model, props: model
        return parser.load_mdx(properties)
    finally:
        importer.load_warcraft_3_model = original


def verify(properties):
    model = source_model(properties)
    assert (len(model.meshes), len(model.materials), len(model.textures),
            len(model.particle_emitters_2), len(model.sequences)) == (18, 7, 12, 17, 11)
    arm = importer.load_warcraft_3_model(model, properties)
    rows = []
    for index, (source, mat) in enumerate(zip(model.materials, model.bpy_materials)):
        nodes = mat.node_tree.nodes
        assert len(mat.get('wc3_sec_layers', [])) == len(source.layers) - 1
        for layer_index, layer in enumerate(source.layers):
            for prefix in ('LayerImage', 'LayerAlpha', 'LayerUV'):
                assert nodes.get(f'{prefix}_Mat{index}_L{layer_index}'), (index, layer_index, prefix)
            if layer.texture_animation_id is not None:
                assert nodes.get(f'Mapping_Mat{index}_L{layer_index}')
        rows.append({'material_index': index, 'layers': len(source.layers),
                     'filter_modes': [layer.filter_mode for layer in source.layers],
                     'secondary_metadata': [dict(info) for info in mat.get('wc3_sec_layers', [])]})
    scroll_mat = model.bpy_materials[2]
    curves = list(importer._iter_action_fcurves(scroll_mat.node_tree.animation_data.action))
    scroll = next(fc for fc in curves if 'Mapping_Mat2_L2' in fc.data_path and fc.array_index == 0)
    assert abs(scroll.evaluate(3000 / properties.frame_time) + 0.5) < 1e-5
    assert len(scroll.modifiers) == 1
    # Inspect both file decoding AND the cached images assigned to real nodes.
    samples = []
    for slot, expected in ((0, (215, 219, 220, 33)), (3, (66, 151, 237, 255))):
        path = Path(properties.mdx_file_path).with_name(f'2 (95)_{slot}.blp')
        decoded = blp.decode_blp(str(path))
        pixel = decoded.getpixel((0, 0))
        assert max(abs(a - b) for a, b in zip(pixel, expected)) <= 2, (path, pixel)
        image = model.bpy_images[slot]
        _ = image.pixels[:4]  # Packed image buffers are loaded lazily after scene construction.
        assert image.has_data and image.packed_file and len(image.pixels) > 0, (image.name, image.size[:], image.has_data, bool(image.packed_file), image.get('wc3_cache_png'), image.filepath)
        assert '_bgra3_' in image.get('wc3_cache_png', ''), 'stale PNG cache must not mask decoder fix'
        samples.append({'texture': path.name, 'rgba_0_0': pixel, 'cache': image['wc3_cache_png']})
    meshes = [obj for obj in bpy.data.objects if obj.type == 'MESH']
    counts = {'mesh_objects': len(meshes), 'materials': len(bpy.data.materials),
              'images': len(bpy.data.images), 'armatures': len(bpy.data.armatures),
              'actions': len(bpy.data.actions),
              'particle_modifiers': sum(mod.type == 'PARTICLE_SYSTEM' for obj in meshes for mod in obj.modifiers),
              'source_geosets': len(model.meshes), 'source_layers': sum(len(mat.layers) for mat in model.materials)}
    # Default-scene smoke baseline includes a Cube; this isolated scene does not.
    assert counts['mesh_objects'] == 52 and counts['particle_modifiers'] == 17, counts
    assert counts['materials'] >= 24 and counts['images'] >= 12 and counts['actions'] >= 60, counts
    return arm, {'counts': counts, 'materials': rows, 'texture_samples': samples,
                 'limits': ['Single-surface layers approximate per-pass depth/culling.',
                            'Additive/modulate preview is not exact framebuffer blending.',
                            'Preview cameras roughly match; animation clocks/lighting/particles differ.']}


def preview(arm, output, engine='BLENDER_EEVEE'):
    scene = bpy.context.scene
    scene.render.engine = engine
    scene.cycles.samples = 16
    scene.render.resolution_x, scene.render.resolution_y = 1152, 648
    scene.render.resolution_percentage = 100
    scene.view_settings.view_transform = 'Standard'
    # Godot g=(-y,z,-x), Blender b=(y,-x,z)*scale after importer rotation.
    def convert(g):
        return Vector((-g[0], g[2], g[1])) * 0.03
    eye = convert((185.8337097, 161.934082, 356.9291077))
    focus = convert((0.0, 82.08, 0.0))
    camera = bpy.data.objects.new('VerificationCamera', bpy.data.cameras.new('VerificationCamera'))
    scene.collection.objects.link(camera)
    camera.location = eye
    camera.rotation_euler = (focus - eye).to_track_quat('-Z', 'Y').to_euler()
    camera.data.sensor_fit = 'VERTICAL'
    camera.data.sensor_height = 32
    camera.data.lens = 16 / math.tan(math.radians(75 / 2))
    camera.data.clip_end = 500
    scene.camera = camera
    world = bpy.data.worlds.new('VerificationWorld')
    world.use_nodes = True
    world.node_tree.nodes['Background'].inputs['Color'].default_value = (0.09, 0.09, 0.11, 1)
    world.node_tree.nodes['Background'].inputs['Strength'].default_value = 0.65
    scene.world = world
    sun = bpy.data.objects.new('VerificationSun', bpy.data.lights.new('VerificationSun', 'SUN'))
    scene.collection.objects.link(sun)
    sun.rotation_euler = (math.radians(35), math.radians(-30), math.radians(-25))
    sun.data.energy = 1.5
    bpy.ops.mesh.primitive_plane_add(size=90)
    ground = bpy.context.object
    ground.name = 'VerificationGround'
    mat = bpy.data.materials.new('VerificationGround')
    mat.diffuse_color = (0.14, 0.14, 0.17, 1)
    ground.data.materials.append(mat)
    scene.frame_set(0)
    scene.render.filepath = str(output / 'blender_stand.png')
    bpy.ops.render.render(write_still=True)


def main():
    args = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    cli = argparse.ArgumentParser()
    cli.add_argument('--render', action='store_true')
    cli.add_argument('--engine', choices=('BLENDER_EEVEE', 'CYCLES'), default='BLENDER_EEVEE',
                     help='EEVEE is the raster reference; Cycles is a diagnostic, not parity.')
    cli.add_argument('--output', default=str(ROOT / 'tests/artifacts/wc3_render_parity'))
    options = cli.parse_args(args)
    output = Path(options.output)
    output.mkdir(parents=True, exist_ok=True)
    # Blender's exporter mixes separators on a \\?\ temp path; use a normal local path.
    tempfile.tempdir = str(output)
    addon.register()
    bpy.ops.object.select_all(action='SELECT')
    bpy.ops.object.delete(use_global=False)
    properties = classes.MDXImportProperties()
    properties.mdx_file_path = str(Path(os.environ.get('WC3_WORK_DIR', ROOT.parent / 'Work')) / '2 (95).mdx')
    properties.texture_search_dir = str(Path(properties.mdx_file_path).parent)
    properties.calculate_frame_time()
    arm, report = verify(properties)
    report['preview'] = {
        'engine': options.engine,
        'blender_version': bpy.app.version_string,
        'animation': arm.animation_data.action.name,
        'frame': 0,
        'resolution': [1152, 648],
        'rendered': options.render,
        'reference': 'godot_stand_reference.png (read-only capture, stale_frame=true)',
        'comparison': 'Qualitative only: camera roughly matched; clocks, lighting and particles not synchronized.'
    }
    (output / 'fixture_report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print('FIXTURE_RENDER_ASSERTIONS_PASS', json.dumps(report['counts']))
    if options.render:
        preview(arm, output, options.engine)


if __name__ == '__main__':
    main()

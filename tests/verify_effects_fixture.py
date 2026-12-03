"""Render-ablation proof for HeroMoonPriestess glow and PRE2 stars.
blender --background --python-exit-code 1 --python tests/verify_effects_fixture.py
"""
import json
import os
from pathlib import Path
import sys
import tempfile

import bpy
from mathutils import Vector

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT/'tests'))
import io_scene_warcraft_3 as addon
from io_scene_warcraft_3 import classes, importer, particles
from verify_render_fixture import source_model


def main():
    output = ROOT/'tests/artifacts/wc3_particles'
    output.mkdir(parents=True, exist_ok=True)
    tempfile.tempdir = str(output)
    addon.register()
    bpy.ops.object.select_all(action='SELECT')
    bpy.ops.object.delete(use_global=False)
    props = classes.MDXImportProperties()
    props.mdx_file_path = str(Path(os.environ.get('WC3_WORK_DIR', ROOT.parent / 'Work')) / '2 (95).mdx')
    props.texture_search_dir = str(Path(props.mdx_file_path).parent)
    props.calculate_frame_time()
    model = source_model(props)
    arm = importer.load_warcraft_3_model(model, props)
    scene = bpy.context.scene
    scene.render.engine = next(k for k in ('BLENDER_EEVEE_NEXT', 'BLENDER_EEVEE')
                               if k in scene.render.bl_rna.properties['engine'].enum_items.keys())
    scene.render.resolution_x, scene.render.resolution_y = 768, 768
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = 'PNG'
    scene.view_settings.view_transform = 'Standard'
    camera = bpy.data.objects.new('EffectsCamera', bpy.data.cameras.new('EffectsCamera'))
    scene.collection.objects.link(camera)
    camera.location = (10,-14,8)
    focus = Vector((0, .5, 2.5))
    camera.rotation_euler = (focus-camera.location).to_track_quat('-Z','Y').to_euler()
    camera.data.type, camera.data.ortho_scale = 'ORTHO', 11
    scene.camera = camera
    world = bpy.data.worlds.new('EffectsWorld')
    world.use_nodes = True
    world.node_tree.nodes['Background'].inputs['Color'].default_value = (.07,.07,.08,1)
    world.node_tree.nodes['Background'].inputs['Strength'].default_value = 1
    scene.world = world
    sun = bpy.data.objects.new('EffectsSun', bpy.data.lights.new('EffectsSun','SUN'))
    scene.collection.objects.link(sun)
    sun.rotation_euler = (.5,-.5,-.5)
    sun.data.energy = 2
    for frame in range(25):
        scene.frame_set(frame)
    particles.update_scene(scene)
    previews = [bpy.data.objects[o['wc3_preview_object']] for o in scene.objects if o.get('wc3_preview_object')]
    emitters = [o for o in scene.objects if o.get('wc3_preview_object')]
    stars = [bpy.data.objects[o['wc3_preview_object']] for o in emitters if '(95)_7' in o.get('wc3_texture','')]
    assert len(stars)==5
    assert all(len(o.data.polygons)>0 for o in stars)
    glow = next(o for o in scene.objects if o.get('wc3_geoset_id',-1)==17)
    assert glow.data.materials[0].surface_render_method == 'BLENDED'

    def render(name):
        scene.render.filepath = str(output/(name+'.png'))
        bpy.ops.render.render(write_still=True)
        image = bpy.data.images.load(scene.render.filepath, check_existing=False)
        pixels = list(image.pixels)
        bpy.data.images.remove(image)
        return pixels

    full = render('effects_stand_24')
    glow.hide_render = True
    no_glow = render('effects_without_glow')
    glow.hide_render = False
    for obj in stars:
        obj.hide_render = True
    no_stars = render('effects_without_stars')
    for obj in stars:
        obj.hide_render = False
    def difference(a,b):
        changed, energy = 0,0
        for i in range(0,len(a),4):
            d = max(abs(a[i+j]-b[i+j]) for j in range(3))
            changed += d > 2/255
            energy += d
        return {'changed_pixels':changed,'difference_sum':energy}
    glow_diff, star_diff = difference(full,no_glow), difference(full,no_stars)
    assert glow_diff['changed_pixels'] > 100, glow_diff
    assert star_diff['changed_pixels'] > 50, star_diff
    report = {
        'blender':bpy.app.version_string, 'engine':scene.render.engine,
        'animation':arm.animation_data.action.name, 'frame':scene.frame_current,
        'glow':glow_diff, 'stars':star_diff,
        'emitters':len(emitters), 'star_emitters':len(stars),
        'preview_quads':sum(len(o.data.polygons) for o in previews),
        'star_quads':sum(len(o.data.polygons) for o in stars),
        'images':[i.name for i in bpy.data.images if '(95)' in i.name],
        'limitations':'Native Blender Newton preview; not WC3 framebuffer/timing parity. Source alpha unmodified; no bloom boost.'}
    (output/'effects_report.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print('EFFECTS_FIXTURE_PASS',json.dumps(report))


if __name__=='__main__':
    main()

"""Multi-loop PRE2 numerical continuity + visual animation proof in Blender."""
import json
import math
import os
from pathlib import Path
import sys
import tempfile
import time

import bpy
from mathutils import Vector

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'tests'))
import io_scene_warcraft_3 as addon
from io_scene_warcraft_3 import classes,importer,particles
from verify_render_fixture import source_model


def main():
    out=ROOT/'tests/artifacts/wc3_particle_animation'
    out.mkdir(parents=True,exist_ok=True);tempfile.tempdir=str(out)
    addon.register()
    bpy.ops.object.select_all(action='SELECT');bpy.ops.object.delete(use_global=False)
    scene=bpy.context.scene;scene.render.fps=30
    props=classes.MDXImportProperties();props.mdx_file_path=str(Path(os.environ.get('WC3_WORK_DIR', ROOT.parent / 'Work')) / '2 (95).mdx')
    props.texture_search_dir=str(Path(props.mdx_file_path).parent);props.calculate_frame_time()
    model=source_model(props);arm=importer.load_warcraft_3_model(model,props)
    scene.render.engine=next(k for k in ('BLENDER_EEVEE_NEXT','BLENDER_EEVEE') if k in scene.render.bl_rna.properties['engine'].enum_items.keys())
    scene.render.resolution_x=scene.render.resolution_y=512;scene.render.resolution_percentage=100
    scene.view_settings.view_transform='Standard'
    camera=bpy.data.objects.new('AnimationProofCamera',bpy.data.cameras.new('AnimationProofCamera'))
    scene.collection.objects.link(camera);camera.location=(10,-14,8)
    camera.rotation_euler=(Vector((0,.5,2.5))-camera.location).to_track_quat('-Z','Y').to_euler()
    camera.data.type='ORTHO';camera.data.ortho_scale=11;scene.camera=camera
    world=bpy.data.worlds.new('AnimationProofWorld');world.use_nodes=True
    world.node_tree.nodes['Background'].inputs[0].default_value=(.07,.07,.08,1)
    world.node_tree.nodes['Background'].inputs[1].default_value=1;scene.world=world
    sun=bpy.data.objects.new('AnimationProofSun',bpy.data.lights.new('AnimationProofSun','SUN'))
    scene.collection.objects.link(sun);sun.rotation_euler=(.5,-.5,-.5);sun.data.energy=2
    emitters=[o for o in scene.objects if o.get('wc3_preview_object')]
    stars=[o for o in emitters if '(95)_7' in o.get('wc3_texture','')]
    smoke=[o for o in emitters if o.get('wc3_emitter_name','').startswith('smoke')]
    # Exercise the actual update path with the same monotonic unwrapped time a
    # live PlaybackClock supplies; Blender background has no playing window.
    NativeClock=particles.PlaybackClock
    class ContinuousClock(NativeClock):
        def sample(self,frame,start,end,fps,playing,sequence=None):
            return super().sample(frame,start,end,fps,True,sequence)
    particles._CLOCKS.clear();particles.PlaybackClock=ContinuousClock
    rows=[];captures={0:'initial',39:'before_loop',40:'last_frame',41:'after_loop',42:'next_frame',82:'second_loop'}
    times=[];previous={};same_ids=[];image_paths=[]
    try:
        for tick in range(124):
            frame=tick%41
            t=time.perf_counter();scene.frame_set(frame);particles.update_scene(scene)
            times.append((time.perf_counter()-t)*1000)
            state={}
            for o in emitters:
                sim=particles._STATES[(scene.as_pointer(),o.as_pointer())]
                for p in sim.alive:
                    state[(o.name,p['id'])]=sim.world_position(p,particles._placement(o)).copy()
            common=set(state)&set(previous)
            if tick in (41,82,123):
                movement=[(state[k]-previous[k]).length for k in common]
                same_ids.append({'tick':tick,'surviving_ids':len(common),'max_world_displacement':max(movement,default=0)})
            row={'tick':tick,'frame':frame,
                 'stars':sum(len(bpy.data.objects[o['wc3_preview_object']].data.polygons) for o in stars),
                 'smoke':sum(len(bpy.data.objects[o['wc3_preview_object']].data.polygons) for o in smoke),
                 'quads':sum(len(bpy.data.objects[o['wc3_preview_object']].data.polygons) for o in emitters)}
            rows.append(row);previous=state
            if tick in captures:
                # Rendering intentionally uses the same forced playback phase in
                # this proof, so the captured frames straddle one continuous run.
                scene.render.filepath=str(out/(captures[tick]+'.png'))
                bpy.ops.render.render(write_still=True);image_paths.append(scene.render.filepath)
        assert min(r['stars'] for r in rows)>=53,rows
        assert min(r['smoke'] for r in rows)>=130,rows
        assert all(r['surviving_ids']>200 for r in same_ids),same_ids
        assert all(r['max_world_displacement']<.8 for r in same_ids),same_ids
        assert any(o['wc3_node_flags']&0x80000 for o in smoke)
        assert all(bpy.data.objects[o['wc3_preview_object']].data.materials[0].surface_render_method=='BLENDED' for o in smoke if o['wc3_filter_mode'] in (0,1))
        from PIL import Image,ImageDraw
        images=[Image.open(path).convert('RGB') for path in image_paths]
        sheet=Image.new('RGB',(512*3,536*2),(25,25,25));draw=ImageDraw.Draw(sheet)
        for i,(path,image) in enumerate(zip(image_paths,images)):
            x,y=(i%3)*512,(i//3)*536;sheet.paste(image,(x,y));draw.text((x+8,y+514),Path(path).stem,fill=(255,255,255))
        sheet.save(out/'continuity_contact_sheet.png')
        report={'blender':bpy.app.version_string,'fps':30,'loops':3,'frames':len(rows),
                'stars_range':[min(r['stars'] for r in rows),max(r['stars'] for r in rows)],
                'smoke_range':[min(r['smoke'] for r in rows),max(r['smoke'] for r in rows)],
                'loop_survivors':same_ids,'frame_update_ms_average':sum(times)/len(times),
                'modelspace_smoke':[o.name for o in smoke if o['wc3_node_flags']&0x80000],
                'samples':rows,'limits':'Deterministic120Hz preview/prewarm, not bit-identical WC3 RNG or bone animation.'}
        (out/'continuity_report.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
        print('PARTICLE_CONTINUITY_FIXTURE_PASS',json.dumps({k:v for k,v in report.items() if k!='samples'}))
    finally:
        particles.PlaybackClock=NativeClock


if __name__=='__main__':main()

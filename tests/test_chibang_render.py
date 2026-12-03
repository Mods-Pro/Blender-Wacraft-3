"""Actual Chibang fixture regression: continuous alpha AND authored layer order.
WC3_WORK_DIR selects the asset directory; WC3_TEST_ARTIFACTS selects evidence output.
"""
import hashlib
import json
import math
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import bpy
from mathutils import Vector

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,os.environ.get('WC3_ADDON_ROOT',str(ROOT)))
import io_scene_warcraft_3 as addon
from io_scene_warcraft_3 import classes, importer, parser
WORK=Path(os.environ.get('WC3_WORK_DIR',r'D:/Program Files/war3edit/Work'))
OUT=Path(os.environ.get('WC3_TEST_ARTIFACTS',str(ROOT/'tests/artifacts/chibang')))


class ChibangRenderTests(unittest.TestCase):
    def test_full_import_retains_dark_wings_without_stipple_or_wrong_layer_whitening(self):
        mdx=WORK/'chibang1.mdx'
        self.assertEqual(hashlib.sha256(mdx.read_bytes()).hexdigest(),
                         'df6a0e55d0748bec62f9f890085c3a8a95a827c974ee76c6623dd22a471b2b9c')
        bpy.ops.object.select_all(action='SELECT');bpy.ops.object.delete(use_global=False)
        scene=bpy.context.scene;scene.render.fps=24
        props=classes.MDXImportProperties();props.mdx_file_path=str(mdx);props.calculate_frame_time()
        with patch.object(parser.importer,'load_warcraft_3_model',side_effect=lambda model,_props:model):
            model=parser.load_mdx(props)
        source_meshes=list(model.meshes)
        arm=importer.load_warcraft_3_model(model,props)
        self.assertEqual(list(model.meshes),source_meshes)
        meshes=sorted((o for o in scene.objects if o.type=='MESH'),key=lambda o:o['wc3_geoset_id'])
        self.assertEqual([len(o.data.vertices) for o in meshes],[1352,139,24,216,152])
        self.assertEqual([len(o.data.polygons) for o in meshes],[1380,232,28,192,136])
        self.assertEqual(len(model.bpy_images),4)
        self.assertEqual([tuple(i.size) for i in model.bpy_images],[(384,384),(512,512),(128,256),(512,256)])
        self.assertFalse(any('placeholder' in i.name.lower() for i in model.bpy_images))
        for index,obj in enumerate(meshes):
            self.assertEqual(obj.parent,arm)
            self.assertEqual(obj.data.materials[0]['wc3_mat_index'],model.meshes[index].material_id)
            self.assertEqual(obj.data.materials[0].surface_render_method,'BLENDED')
            for vertex,source in zip(obj.data.vertices,model.meshes[index].vertices):
                self.assertLess(max(abs(a-b) for a,b in zip(vertex.co,source)),1e-6)
            for loop in obj.data.loops:
                expected=model.meshes[index].uvs[loop.vertex_index]
                self.assertLess(max(abs(a-b) for a,b in zip(obj.data.uv_layers[0].data[loop.index].uv,expected)),1e-6)
        stand_index=next(i for i,s in enumerate(arm.data.warcraft_3.sequencesList) if s.name=='stand')
        arm.data.warcraft_3.sequencesListIndex=stand_index
        for frame in (0,23,46):
            scene.frame_set(frame);bpy.context.view_layer.update()
            self.assertEqual(arm.animation_data.action.get('wc3_sequence_name'),'stand')
            for obj in meshes:
                evaluated=obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
                self.assertTrue(all(math.isfinite(v) for vertex in evaluated.data.vertices for v in vertex.co))
        scene.frame_set(0);bpy.context.view_layer.update()
        points=[o.matrix_world@Vector(co) for o in meshes for co in o.bound_box]
        low=Vector(tuple(min(p[i] for p in points) for i in range(3)))
        high=Vector(tuple(max(p[i] for p in points) for i in range(3)))
        center=(low+high)*.5
        camera=bpy.data.objects.new('ChibangTestCamera',bpy.data.cameras.new('ChibangTestCamera'))
        scene.collection.objects.link(camera);scene.camera=camera
        camera.data.type='ORTHO';camera.data.ortho_scale=max(high-low)*1.3
        scene.render.engine=next(k for k in ('BLENDER_EEVEE_NEXT','BLENDER_EEVEE')
                                 if k in scene.render.bl_rna.properties['engine'].enum_items.keys())
        scene.render.resolution_x=scene.render.resolution_y=384;scene.render.resolution_percentage=100
        scene.render.image_settings.file_format='OPEN_EXR';scene.render.image_settings.color_depth='32'
        scene.view_settings.view_transform='Standard';scene.render.film_transparent=False
        world=bpy.data.worlds.new('ChibangTestWorld')
        world.node_tree.nodes['Background'].inputs['Color'].default_value=(.08,.08,.08,1)
        world.node_tree.nodes['Background'].inputs['Strength'].default_value=1
        scene.world=world
        OUT.mkdir(parents=True,exist_ok=True)
        report={'fixture':str(mdx),'importer_sha256':hashlib.sha256(Path(importer.__file__).read_bytes()).hexdigest(),'renders':{}}
        for view,offset in (('front',(0,-25,3)),('oblique',(8,-25,6))):
            camera.location=center+Vector(offset);camera.rotation_euler=(center-camera.location).to_track_quat('-Z','Y').to_euler()
            bpy.context.view_layer.update()
            scene.render.filepath=str(OUT/(view+'.exr'));bpy.ops.render.render(write_still=True)
            image=bpy.data.images.load(scene.render.filepath,check_existing=False)
            try:
                pixels=list(image.pixels)
                def gray(x,y):
                    pos=((383-y)*384+x)*4
                    return sum(pixels[pos:pos+3])/3
                def metrics(rect):
                    x0,y0,x1,y1=rect
                    values=[gray(x,y) for y in range(y0,y1) for x in range(x0,x1)]
                    lap=[gray(x,y)-(gray(x-1,y)+gray(x+1,y)+gray(x,y-1)+gray(x,y+1))/4
                         for y in range(y0+1,y1-1) for x in range(x0+1,x1-1)]
                    return {'mean':sum(values)/len(values),'roughness':math.sqrt(sum(v*v for v in lap)/len(lap))}
                report['renders'][view]={name:metrics(rect) for name,rect in {
                    'halo':(76,155,97,190),'left_wing':(117,185,159,244),'right_wing':(225,185,267,244)}.items()}
                scene.render.image_settings.file_format='PNG';image.save_render(str(OUT/(view+'.png')),scene=scene)
                scene.render.image_settings.file_format='OPEN_EXR'
            finally:
                bpy.data.images.remove(image)
        (OUT/'metrics.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
        print('CHIBANG_FIXTURE_METRICS',json.dumps(report))
        front=report['renders']['front'];oblique=report['renders']['oblique']
        # Broad fixture guards, not a claim of pixel-perfect Warcraft rendering.
        self.assertLess(front['halo']['roughness'],.008,'ordinary alpha halo must not be stippled')
        self.assertLess(front['left_wing']['mean'],.35,'wrong overlay order whitens the left wing')
        self.assertLess(front['right_wing']['mean'],.35,'wrong overlay order whitens the right wing')
        self.assertLess(oblique['left_wing']['mean'],.4,'priority must survive a second camera angle')
        self.assertLess(oblique['right_wing']['mean'],.48,'priority must survive a second camera angle')
        self.assertGreater(front['halo']['mean'],.1,'do not pass by hiding the authored halo')
        self.assertGreater(front['left_wing']['mean'],.09,'do not pass by hiding the entire model')


if __name__=='__main__':
    addon.register()
    unittest.main(argv=[sys.argv[0]],verbosity=2)

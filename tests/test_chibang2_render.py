"""Actual Chibang2 palette/alpha fixture; no geometry/asset workarounds."""
import hashlib,json,math,os,sys,unittest
from pathlib import Path
from unittest.mock import patch
import bpy
from mathutils import Vector
from PIL import Image
ROOT=Path(os.environ.get('WC3_ADDON_ROOT',Path(__file__).resolve().parents[1]));sys.path.insert(0,str(ROOT))
import io_scene_warcraft_3 as addon
from io_scene_warcraft_3 import importer,classes,parser,particles,utils
from io_scene_warcraft_3 import color_preview
WORK=Path(os.environ.get('WC3_WORK_DIR',ROOT.parent/'Work'))
if not WORK.is_dir():WORK=Path(r'D:/Program Files/war3edit/Work')
DATA=Path(os.environ.get('WC3_RESOURCE_DIR',ROOT.parent/'Data'))
OUT=Path(os.environ.get('WC3_TEST_ARTIFACTS',ROOT/'.test-artifacts'))/'chibang2';OUT.mkdir(parents=True,exist_ok=True)
class Chibang2Tests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  fixture=WORK/'chibang2.mdx'
  if not fixture.is_file() or not (DATA/'Textures/Star8.blp').is_file():raise unittest.SkipTest('requires chibang2 and configured WC3_RESOURCE_DIR/Textures/Star8.blp')
  assert hashlib.sha256(fixture.read_bytes()).hexdigest()=='e020de539aec65f3207958b07a5f828debc2b8976862f2f3684e7cd1a9ca598a'
  addon.register();bpy.ops.object.select_all(action='SELECT');bpy.ops.object.delete(use_global=False)
  cls.scene=bpy.context.scene;cls.scene.render.fps=24
  p=classes.MDXImportProperties();p.mdx_file_path=str(fixture);p.texture_search_dir=str(DATA);p.calculate_frame_time()
  with patch.object(parser.importer,'load_warcraft_3_model',side_effect=lambda m,p:m):cls.model=parser.load_mdx(p)
  cls.arm=importer.load_warcraft_3_model(cls.model,p);cls.meshes=[o for o in cls.scene.objects if o.get('wc3_geoset_id') is not None];cls.markers=[o for o in cls.scene.objects if o.get('wc3_type')=='emitter']
  cls.geometry={o.name:hashlib.sha256(str([tuple(v.co) for v in o.data.vertices]).encode()).hexdigest() for o in cls.meshes}
  color_preview.apply_scene_profile(cls.scene,True)
 def test_source_texture_alpha_and_animation_are_retained(self):
  self.assertEqual((len(self.meshes),len(self.markers)),(7,66))
  images=self.model.bpy_images;self.assertEqual(len(images),9);self.assertFalse(any('placeholder' in i.name for i in images))
  self.assertTrue(all(i.colorspace_settings.name=='sRGB' for i in images))
  for obj in self.markers:
   mat=bpy.data.objects[obj['wc3_preview_object']].active_material
   self.assertEqual(mat['wc3_particle_filter_mode'],1)
   self.assertEqual(mat['wc3_filter_mode'],3,'preserve original PRE2 additive identity; actual alpha equation has pixel regression')
  for obj in self.meshes:
   source=self.model.meshes[obj['wc3_geoset_id']]
   for vertex,raw in zip(obj.data.vertices,source.vertices):self.assertLess((vertex.co-Vector(raw)).length,1e-6)
   for uv in obj.data.uv_layers[0].data:self.assertTrue(all(math.isfinite(x) for x in uv.uv))
  wc3=self.arm.data.warcraft_3
  for index,item in enumerate(wc3.sequencesList):
   wc3.sequencesListIndex=index;utils.set_animation(wc3,bpy.context)
   for f in (0,12,24):
    self.scene.frame_set(f);bpy.context.view_layer.update()
    for obj in self.meshes:
     for r in obj.matrix_world:self.assertTrue(all(math.isfinite(v) for v in r))
    for obj in self.meshes:
     tree=obj.active_material.node_tree
     if tree.get('wc3_armature_name') and tree.animation_data and tree.animation_data.action:
      if item.name!='#UNANIMATED':self.assertEqual(tree.animation_data.action.get('wc3_sequence_name'),item.name,'preview material must switch owned authored shader action')
  wc3.sequencesListIndex=1;utils.set_animation(wc3,bpy.context)
 def test_actual_render_uses_alpha_and_keeps_color(self):
  s=self.scene;s.render.engine=next(x for x in ('BLENDER_EEVEE_NEXT','BLENDER_EEVEE') if x in s.render.bl_rna.properties['engine'].enum_items.keys());s.render.resolution_x=s.render.resolution_y=384;s.render.resolution_percentage=100;s.render.dither_intensity=0
  s.render.image_settings.file_format='PNG';s.render.image_settings.color_mode='RGBA';s.render.image_settings.color_depth='8'
  world=bpy.data.worlds.new('Chibang2FixtureWorld');world.node_tree.nodes['Background'].inputs[0].default_value=(.03,.035,.045,1);world.node_tree.nodes['Background'].inputs[1].default_value=1;s.world=world
  cam=bpy.data.objects.new('Chibang2FixtureCam',bpy.data.cameras.new('Chibang2FixtureCam'));s.collection.objects.link(cam);s.camera=cam;cam.data.type='ORTHO'
  points=[o.matrix_world@Vector(c) for o in self.meshes for c in o.bound_box];low=Vector(tuple(min(p[i] for p in points) for i in range(3)));high=Vector(tuple(max(p[i] for p in points) for i in range(3)));center=(low+high)*.5;cam.data.ortho_scale=max(high-low)*1.35
  metrics={}
  for name,offset in (('front',(0,-25,3)),('oblique',(8,-25,6))):
   cam.location=center+Vector(offset);cam.rotation_euler=(center-cam.location).to_track_quat('-Z','Y').to_euler()
   for frame in (0,12,24):
    s.frame_set(frame);bpy.context.view_layer.update();particles.update_scene(s,view_rotation=cam.matrix_world.to_quaternion());s.render.filepath=str(OUT/f'{name}-{frame}.png');bpy.ops.render.render(write_still=True)
    with Image.open(s.render.filepath) as im:
     pix=list(im.convert('RGB').getdata());visible=[p for p in pix if max(p)>65];sat=[(max(p)-min(p))/max(max(p),1) for p in visible];teal=sum(1 for r,g,b in pix if 20<r<95 and 60<g<175 and 65<b<180 and max(r,g,b)-min(r,g,b)<95)
     metrics[f'{name}-{frame}']={'visible':len(visible),'saturation':sum(sat)/len(sat),'flat_teal':teal}
     self.assertGreater(len(visible),6000);self.assertGreater(sum(sat)/len(sat),.32)
  (OUT/'metrics.json').write_text(json.dumps(metrics,indent=2),encoding='utf8')
  print('CHIBANG2_RENDER',json.dumps(metrics))
  for obj in self.meshes:self.assertEqual(hashlib.sha256(str([tuple(v.co) for v in obj.data.vertices]).encode()).hexdigest(),self.geometry[obj.name])

if __name__=='__main__':
 result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Chibang2Tests))
 if not result.wasSuccessful():raise SystemExit(1)

"""Full GLB export of a profiled multi-layer fixture must preserve export and slots."""
import hashlib,json,os,struct,sys,tempfile,unittest
from pathlib import Path
import bpy
ROOT=Path(os.environ.get('WC3_ADDON_ROOT',Path(__file__).resolve().parents[1]));sys.path.insert(0,str(ROOT))
import io_scene_warcraft_3 as addon
from io_scene_warcraft_3 import classes,importer,parser,color_preview
from unittest.mock import patch
from types import SimpleNamespace
WORK=Path(os.environ.get('WC3_WORK_DIR',r'D:/Program Files/war3edit/Work'))

def json_glb(path):
 data=Path(path).read_bytes();size,tag=struct.unpack_from('<II',data,12)
 assert tag==0x4e4f534a,'missing GLB JSON chunk'
 doc=json.loads(data[20:20+size]);offset=20+size
 assert offset+8<=len(data),'missing embedded BIN chunk'
 length,tag=struct.unpack_from('<II',data,offset)
 assert tag==0x004e4942,'missing GLB BIN chunk'
 binary=data[offset+8:offset+8+length]
 # Detect false greens where both exports silently dropped all source textures.
 assert doc.get('images'),'no embedded texture images were exported'
 image_hashes=[]
 for image in doc['images']:
  assert 'bufferView' in image,'expected an embedded GLB texture'
  view=doc['bufferViews'][image['bufferView']];start=view.get('byteOffset',0);end=start+view['byteLength']
  payload=binary[start:end]
  assert len(payload)==view['byteLength'] and len(payload)>16,'empty/missing texture bytes'
  assert image.get('mimeType') in ('image/png','image/jpeg'),'unexpected texture encoding'
  image_hashes.append(hashlib.sha256(payload).hexdigest())
 for texture in doc.get('textures',[]):
  assert 0<=texture['source']<len(doc['images']),'invalid texture source'
 doc['_embedded_image_hashes']=image_hashes
 return doc
def signature(doc):
 return {'embedded_image_hashes':doc['_embedded_image_hashes'], 'meshes':[(len(m['primitives']),[p.get('attributes') for p in m['primitives']]) for m in doc['meshes']], 'materials':[{'alpha':m.get('alphaMode'),'double':m.get('doubleSided'),'extras':{k:v for k,v in m.get('extras',{}).items() if k.startswith('wc3_') and 'name' not in k},'pbr':m.get('pbrMetallicRoughness'),'emissive':m.get('emissiveFactor')} for m in doc['materials']]}
class PreviewExportTests(unittest.TestCase):
 def test_multilayer_export_equivalent_with_profile_and_restores_on_failure(self):
  path=WORK/'chibang2.mdx'
  if not path.is_file():self.skipTest('requires actual Chibang2 fixture')
  addon.register();bpy.ops.object.select_all(action='SELECT');bpy.ops.object.delete(use_global=False)
  props=classes.MDXImportProperties();props.mdx_file_path=str(path);props.texture_search_dir=os.environ.get('WC3_RESOURCE_DIR',str(ROOT.parent/'Data'));props.import_particles=False;props.calculate_frame_time()
  arm=parser.load_mdx(props)
  from io_scene_warcraft_3 import operators
  scene=bpy.context.scene
  (ROOT/'.test-artifacts').mkdir(exist_ok=True)
  with tempfile.TemporaryDirectory(dir=str(ROOT/'.test-artifacts')) as folder:
   op=SimpleNamespace(filepath=str(Path(folder)/'baseline.glb'),skipHiddenSpellMeshes=False,skipOutlineShells=False,skipStackedHaloClouds=False,exportCamerasAndLights=False,exportAllActions=True,report=lambda *_:None)
   result=operators._export_glb_core(op,bpy.context);self.assertEqual(result,{'FINISHED'});before=signature(json_glb(op.filepath))
   color_preview.apply_scene_profile(scene,True)
   slots={o.name:[(s.link,s.material) for s in o.material_slots] for o in scene.objects if o.type=='MESH'}
   op.filepath=str(Path(folder)/'profile.glb');result=operators._export_glb_core(op,bpy.context);self.assertEqual(result,{'FINISHED'});after=signature(json_glb(op.filepath))
   (ROOT/'.test-artifacts/color-export-before.json').write_text(json.dumps(before,indent=2))
   (ROOT/'.test-artifacts/color-export-after.json').write_text(json.dumps(after,indent=2))
   self.assertEqual(after,before,'Standard preview must not change glTF material/layer export')
   self.assertTrue(scene.get('wc3_color_preview'));self.assertEqual(scene.view_settings.view_transform,'Standard')
   for name,mats in slots.items():self.assertEqual([(s.link,s.material) for s in bpy.data.objects[name].material_slots],mats)
   real_ops=bpy.ops
   def fail(**kwargs):raise RuntimeError('intentional export failure')
   fake=SimpleNamespace(object=real_ops.object,export_scene=SimpleNamespace(gltf=fail))
   with patch.object(bpy,'ops',fake):self.assertEqual(operators._export_glb_core(op,bpy.context),{'CANCELLED'})
   for name,mats in slots.items():self.assertEqual([(s.link,s.material) for s in bpy.data.objects[name].material_slots],mats)
   self.assertEqual(scene.view_settings.view_transform,'Standard')
   color_preview.apply_scene_profile(scene,False)
if __name__=='__main__':
 result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(PreviewExportTests))
 if not result.wasSuccessful():raise SystemExit(1)

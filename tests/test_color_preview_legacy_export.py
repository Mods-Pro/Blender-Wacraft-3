"""Direction-D compatibility of source export after legacy slot migration."""
import hashlib,json,os,struct,sys,tempfile,unittest
from pathlib import Path
import bpy
ROOT=Path(os.environ.get('WC3_ADDON_ROOT',Path(__file__).resolve().parents[1]));sys.path.insert(0,str(ROOT))
import io_scene_warcraft_3 as addon
from io_scene_warcraft_3 import classes,parser,color_preview
from types import SimpleNamespace
WORK=Path(os.environ.get('WC3_WORK_DIR',r'D:/Program Files/war3edit/Work'))

def export_signature(path):
 data=Path(path).read_bytes();size,tag=struct.unpack_from('<II',data,12);assert tag==0x4e4f534a
 doc=json.loads(data[20:20+size]);offset=20+size;length,tag=struct.unpack_from('<II',data,offset);assert tag==0x004e4942
 binary=data[offset+8:offset+8+length];assert doc.get('images')
 hashes=[]
 for image in doc['images']:
  view=doc['bufferViews'][image['bufferView']];start=view.get('byteOffset',0);payload=binary[start:start+view['byteLength']]
  assert len(payload)>16 and len(payload)==view['byteLength'];hashes.append(hashlib.sha256(payload).hexdigest())
 return {'images':hashes,'mesh_primitives':[(len(m['primitives']),[p.get('attributes') for p in m['primitives']]) for m in doc['meshes']],
         'materials':[{'alpha':m.get('alphaMode'),'double':m.get('doubleSided'),'extras':{k:v for k,v in m.get('extras',{}).items() if k.startswith('wc3_') and 'name' not in k},'pbr':m.get('pbrMetallicRoughness'),'emissive':m.get('emissiveFactor')} for m in doc['materials']]}
class LegacyExportTests(unittest.TestCase):
 def test_data_drift_fallback_object_override_exports_source_for_secondary_layers(self):
  mdx=WORK/'chibang2.mdx'
  if not mdx.is_file():self.skipTest('requires actual Chibang2 fixture')
  addon.register();bpy.ops.object.select_all(action='SELECT');bpy.ops.object.delete(use_global=False)
  props=classes.MDXImportProperties();props.mdx_file_path=str(mdx);props.texture_search_dir=os.environ.get('WC3_RESOURCE_DIR',str(ROOT.parent/'Data'));props.import_particles=False;props.calculate_frame_time();parser.load_mdx(props)
  from io_scene_warcraft_3 import operators
  scene=bpy.context.scene;target=next(o for o in scene.objects if o.type=='MESH' and o.material_slots and o.material_slots[0].material and o.material_slots[0].material.get('wc3_sec_layers'))
  source=target.data.materials[0]
  (ROOT/'.test-artifacts').mkdir(exist_ok=True)
  with tempfile.TemporaryDirectory(dir=str(ROOT/'.test-artifacts')) as folder:
   op=SimpleNamespace(filepath=str(Path(folder)/'source.glb'),skipHiddenSpellMeshes=False,skipOutlineShells=False,skipStackedHaloClouds=False,exportCamerasAndLights=False,exportAllActions=False,report=lambda *_:None)
   self.assertEqual(operators._export_glb_core(op,bpy.context),{'FINISHED'});expected=export_signature(op.filepath)
   decoy=source.copy();decoy.name='LegacyDataDriftDecoy';target.data.materials[0]=decoy
   legacy=source.copy();legacy.name='LegacyRawPreviewCopy';legacy['wc3_color_preview_source']=source;legacy['wc3_color_preview_scene']=scene
   target['wc3_color_preview_links']=json.dumps({'0':'DATA'});slot=target.material_slots[0];slot.link='OBJECT';slot.material=legacy
   settings=color_preview._settings(scene);scene['wc3_color_preview_state']=json.dumps({'settings':settings});scene['wc3_color_preview']=True;scene.view_settings.view_transform='Raw'
   color_preview.apply_scene_profile(scene,True)
   self.assertEqual(slot.link,'OBJECT');self.assertIs(slot.material,source)
   op.filepath=str(Path(folder)/'migrated.glb');self.assertEqual(operators._export_glb_core(op,bpy.context),{'FINISHED'})
   self.assertEqual(export_signature(op.filepath),expected)
   color_preview.apply_scene_profile(scene,False);self.assertIs(slot.material,source)
   target.data.materials[0]=source;bpy.data.materials.remove(decoy);bpy.data.materials.remove(legacy)
if __name__=='__main__':
 result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(LegacyExportTests))
 if not result.wasSuccessful():raise SystemExit(1)

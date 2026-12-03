"""Value-level regression: local shader time and globals longer than a clip."""
import os,sys,unittest,math
import bpy
ROOT=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0,ROOT)
from io_scene_warcraft_3 import classes,importer,utils

def use_material(mat):
 bpy.ops.mesh.primitive_plane_add();bpy.context.object.data.materials.append(mat)

def track(times,values,global_id=None,interpolation=1):
 t=classes.WarCraft3GeosetTransformation();t.times=times;t.values=values;t.tracks_count=len(times);t.global_sequence_id=global_id;t.interpolation_type=interpolation;return t

def seq(name,start,end):
 s=classes.WarCraft3Sequence();s.name=name;s.interval_start=start;s.interval_end=end;return s

class SamplingTests(unittest.TestCase):
 def setUp(self):
  bpy.ops.object.select_all(action='SELECT');bpy.ops.object.delete(use_global=False)
  for a in list(bpy.data.actions):bpy.data.actions.remove(a)
 def test_global_track_interpolates_clip_boundary_before_next_authored_key(self):
  t=track([0,3000,6000,9000],[(0.,),(3.,),(6.,),(0.,)],0)
  keys=list(importer._iter_track_keyframes(t,110000,112000,1000/30,[9000]))
  self.assertGreater(len(keys),1,'global Galaxy rotation is frozen: next key lies beyond short Stand clip')
  self.assertAlmostEqual(keys[-1][0],60)
  self.assertAlmostEqual(keys[-1][1][0],2)
 def test_fractional_key_times_are_not_rounded_to_whole_frames(self):
  t=track([0,50,100],[0.,1.,0.])
  self.assertEqual(list(importer._iter_track_keyframes(t,0,100,1000/30,[]))[1][0],1.5)
 def test_material_alpha_uses_selected_sequence_and_repeats_global_period(self):
  model=classes.WarCraft3Model();model.name='Sampling';model.sequences=[seq('Birth',0,90000),seq('Stand',110000,112000)];model.global_sequences=[3000]
  material=classes.WarCraft3Material();a=classes.WarCraft3Layer();a.alpha=1.;a.material_alpha=track([0,90000,110000,111000,112000],[1.,1.,0.,1.,0.]);material.layers=[a];model.materials=[material]
  mat=importer.create_warcraft3_material(material,0,[],model=model);use_material(mat)
  arm,names=importer.create_armature_object(model,[],1.)
  importer.create_armature_actions(arm,model,1000/30,names)
  importer.animate_material_layers(model,[mat],1000/30)
  wc3=arm.data.warcraft_3
  wc3.sequencesListIndex=next(i for i,s in enumerate(wc3.sequencesList) if s.name=='Stand')
  bpy.context.scene.frame_set(0);bpy.context.view_layer.update()
  node=mat.node_tree.nodes[model.alpha_node_map[0][0]]
  self.assertAlmostEqual(node.inputs[1].default_value,0.,places=5,msg='Stand must not sample Birth alpha at authored time zero')
  bpy.context.scene.frame_set(30);bpy.context.view_layer.update();self.assertAlmostEqual(node.inputs[1].default_value,1.,places=5)
 def test_global_alpha_keeps_pulsing_after_first_period(self):
  model=classes.WarCraft3Model();model.sequences=[seq('Birth',0,90000)];model.global_sequences=[3000]
  material=classes.WarCraft3Material();a=classes.WarCraft3Layer();a.material_alpha=track([0,1500,3000],[0.,1.,0.],0);material.layers=[a];model.materials=[material]
  mat=importer.create_warcraft3_material(material,0,[],model=model);use_material(mat);importer.animate_material_layers(model,[mat],1000/30)
  bpy.context.scene.frame_set(135);bpy.context.view_layer.update()
  node=mat.node_tree.nodes[model.alpha_node_map[0][0]]
  self.assertAlmostEqual(node.inputs[1].default_value,1.,places=5)

 def test_global_quaternion_sampling_uses_parser_wxyz_order(self):
  from mathutils import Quaternion
  a=Quaternion((1.,0.,0.,0.));b=Quaternion((0.,0.,0.,1.))
  t=track([0,3000],[tuple(a),tuple(b)],0)
  keys=list(importer._iter_track_keyframes(t,110000,112000,1000/30,[9000]))
  actual=Quaternion(keys[-1][1]);expected=a.slerp(b,2/3)
  self.assertLess(actual.rotation_difference(expected).angle,1e-5)
 def test_importing_another_model_does_not_purge_shader_actions(self):
  model=classes.WarCraft3Model();model.name='PreserveShader';model.sequences=[seq('Birth',0,2000),seq('Stand',110000,112000)]
  arm,names=importer.create_armature_object(model,[],1.);importer.create_armature_actions(arm,model,1000/30,names)
  layer=classes.WarCraft3Layer();layer.filter_mode=3;layer.material_alpha=track([0,1000,110000,111000],[1.,0.,0.,1.])
  material=classes.WarCraft3Material();material.layers=[layer];model.materials=[material]
  mat=importer.create_warcraft3_material(material,0,[],model=model);use_material(mat)
  importer.animate_material_layers(model,[mat],1000/30)
  before={a.name for a in bpy.data.actions if a.get('wc3_channel')=='shader'}
  importer.purge_orphaned_wc3_actions()
  self.assertEqual(before,{a.name for a in bpy.data.actions if a.get('wc3_channel')=='shader'})

 def test_sequence_shader_action_keeps_texture_animation(self):
  model=classes.WarCraft3Model();model.name='TextureAndAlpha';model.sequences=[seq('Birth',0,2000),seq('Stand',110000,112000)];model.global_sequences=[3000]
  material=classes.WarCraft3Material();layer=classes.WarCraft3Layer();layer.texture_animation_id=0
  layer.material_alpha=track([0,2000,110000,112000],[1.,0.,0.,1.]);material.layers=[layer];model.materials=[material]
  tx=classes.WarCraft3TextureAnimation();tx.translations=track([0,1500,3000],[(0.,0.,0.),(1.,0.,0.),(0.,0.,0.)],0);model.texture_animations=[tx]
  mat=importer.create_warcraft3_material(material,0,[],model=model);use_material(mat)
  arm,names=importer.create_armature_object(model,[],1.);importer.create_armature_actions(arm,model,1000/30,names)
  importer.animate_texture_animations(model,[mat],1000/30);importer.animate_material_layers(model,[mat],1000/30,arm)
  wc3=arm.data.warcraft_3;wc3.sequencesListIndex=next(i for i,s in enumerate(wc3.sequencesList) if s.name=='Stand')
  bpy.context.scene.frame_set(45);bpy.context.view_layer.update()
  self.assertAlmostEqual(mat.node_tree.nodes['Mapping_Mat0_L0'].inputs['Location'].default_value[0],1.,places=5)

 def test_geoset_missing_sequence_keys_use_static_alpha(self):
  model=classes.WarCraft3Model();model.sequences=[seq('Stand',110000,112000)]
  geo=classes.WarCraft3GeosetAnimation();geo.geoset_id=0;geo.alpha=.7;geo.animation_alpha=track([0,1000],[0.,1.]);model.geoset_animations=[geo]
  bpy.ops.mesh.primitive_plane_add();obj=bpy.context.object
  importer.create_object_actions(model,[obj],1000/30)
  action=next(a for a in bpy.data.actions if a.get('wc3_sequence_name')=='Stand')
  curve=next(c for c in importer._iter_action_fcurves(action) if c.array_index==3)
  self.assertAlmostEqual(curve.evaluate(30),.7,places=5)
 def test_geoset_global_alpha_runs_in_short_sequence(self):
  model=classes.WarCraft3Model();model.sequences=[seq('Stand',110000,112000)];model.global_sequences=[3000]
  geo=classes.WarCraft3GeosetAnimation();geo.geoset_id=0;geo.animation_alpha=track([0,1500,3000],[0.,1.,0.],0);model.geoset_animations=[geo]
  bpy.ops.mesh.primitive_plane_add();obj=bpy.context.object
  importer.create_object_actions(model,[obj],1000/30)
  action=next(a for a in bpy.data.actions if a.get('wc3_sequence_name')=='Stand')
  curve=next(c for c in importer._iter_action_fcurves(action) if c.array_index==3)
  self.assertAlmostEqual(curve.evaluate(45),1.,places=5)

if __name__=='__main__':
 import io_scene_warcraft_3
 io_scene_warcraft_3.register()
 unittest.main(argv=[sys.argv[0]])

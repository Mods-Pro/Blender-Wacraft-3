"""Real pixels: opt-in WC3 gamma preview, reversible and scene-isolated."""
import importlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
import bpy
from PIL import Image
ROOT=Path(os.environ.get('WC3_ADDON_ROOT',Path(__file__).resolve().parents[1]));sys.path.insert(0,str(ROOT))
from io_scene_warcraft_3 import classes,importer,operators
try:
    preview=importlib.import_module('io_scene_warcraft_3.color_preview')
except ModuleNotFoundError:
    preview=None

class ColorPreviewTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(preview,'WC3 scene color profile is missing')
        self.old=bpy.context.window.scene
        self.scene=bpy.data.scenes.new('ColorPreviewTest');bpy.context.window.scene=self.scene
        s=self.scene;s.render.engine=next(x for x in ('BLENDER_EEVEE_NEXT','BLENDER_EEVEE') if x in s.render.bl_rna.properties['engine'].enum_items.keys())
        s.render.resolution_x=s.render.resolution_y=96;s.render.resolution_percentage=100;s.render.dither_intensity=0
        s.view_settings.view_transform='AgX';s.view_settings.look='None';s.view_settings.exposure=0;s.view_settings.gamma=1;s.view_settings.use_curve_mapping=False
        s.render.image_settings.file_format='PNG';s.render.image_settings.color_mode='RGBA';s.render.image_settings.color_depth='8'
        self.temp=tempfile.TemporaryDirectory();self.folder=Path(self.temp.name)
        self.world=bpy.data.worlds.new('PaletteWorld');self.world.node_tree.nodes['Background'].inputs[0].default_value=(.1,.2,.3,1);self.world.node_tree.nodes['Background'].inputs[1].default_value=1;s.world=self.world
        cam=bpy.data.objects.new('PaletteCam',bpy.data.cameras.new('PaletteCam'));s.collection.objects.link(cam);cam.location=(0,0,3);cam.data.type='ORTHO';cam.data.ortho_scale=2;s.camera=cam
        bpy.ops.mesh.primitive_plane_add(size=4);self.obj=bpy.context.object
    def tearDown(self):
        if not hasattr(self,'scene'):return
        bpy.context.window.scene=self.old;bpy.data.scenes.remove(self.scene)
        self.temp.cleanup()
    def material(self,rgba=(128,64,16,255),mode=0,layer_alpha=1):
        if self.scene.get('wc3_color_preview'):
            preview.apply_scene_profile(self.scene,False)
        path=self.folder/(str(rgba)+'.png');Image.new('RGBA',(2,2),rgba).save(path)
        image=bpy.data.images.load(str(path));source=classes.WarCraft3Material();layer=classes.WarCraft3Layer();layer.shading_flags=0x11;layer.filter_mode=mode;layer.alpha=layer_alpha;source.layers=[layer]
        mat=importer.create_warcraft3_material(source,0,[image]);self.obj.data.materials.clear();self.obj.data.materials.append(mat);self.obj.material_slots[0].link='DATA';self.obj.color=(1,1,1,1)
        return mat,image
    def pixel(self,name):
        self.scene.render.filepath=str(self.folder/(name+'.png'));bpy.ops.render.render(write_still=True)
        with Image.open(self.scene.render.filepath) as im:return im.getpixel((48,48))[:3]
    def assertRGB(self,actual,expected,tol=2):
        for a,b in zip(actual,expected):self.assertAlmostEqual(a,b,delta=tol,msg=(actual,expected))
    def test_default_standard_preserves_source_and_matches_source_palette(self):
        for index,rgb in enumerate(((128,64,16),(255,192,0),(0,192,255),(32,64,255),(3,8,12))):
            mat,image=self.material((*rgb,255))
            before=self.links(mat.node_tree)
            counts=(len(bpy.data.materials),len(bpy.data.node_groups))
            preview.apply_scene_profile(self.scene,True)
            self.assertEqual(self.scene.view_settings.view_transform,'Standard')
            self.assertEqual(self.scene.get('wc3_color_preview_profile'),'STANDARD')
            self.assertIs(self.obj.active_material,mat)
            self.assertEqual(self.obj.material_slots[0].link,'DATA')
            self.assertEqual(self.links(mat.node_tree),before)
            self.assertEqual((len(bpy.data.materials),len(bpy.data.node_groups)),counts)
            self.assertRGB(self.pixel('standard-palette-'+str(index)),rgb)
            self.assertEqual(image.colorspace_settings.name,'sRGB')

    def test_standard_retains_linear_alpha_tint_blend_equation(self):
        mat,image=self.material((128,64,16,128),mode=2,layer_alpha=.5)
        self.obj.color=(.5,.25,1,.5)
        links_before=self.links(mat.node_tree)
        preview.apply_scene_profile(self.scene,True)
        self.assertIs(self.obj.active_material,mat)
        self.assertEqual(self.links(mat.node_tree),links_before)
        self.assertFalse(any(n.get('wc3_sd_color_transfer') for n in mat.node_tree.nodes))
        alpha=(128/255)*.5*.5
        expected=[]
        for x,t,bg in zip((128,64,16),(.5,.25,1),(.1,.2,.3)):
            e=x/255
            linear=e/12.92 if e<=.04045 else ((e+.055)/1.055)**2.4
            v=linear*t*alpha+bg*(1-alpha)
            encoded=12.92*v if v<=.0031308 else 1.055*v**(1/2.4)-.055
            expected.append(255*encoded)
        self.assertRGB(self.pixel('standard-linear-blend'),expected)
        self.assertEqual(image.colorspace_settings.name,'sRGB')

    def test_legacy_raw_copies_migrate_to_source_without_touching_other_scene(self):
        mat,_=self.material()
        before=self.links(mat.node_tree)
        self.scene.view_settings.exposure=.75
        saved=preview._settings(self.scene)
        copy=mat.copy();copy['wc3_color_preview_source']=mat;copy['wc3_color_preview_scene']=self.scene
        transfer=copy.node_tree.nodes.new('ShaderNodeGroup');transfer.node_tree=self.legacy_group();transfer['wc3_sd_color_transfer']=True
        self.obj['wc3_color_preview_links']=json.dumps({'0':'DATA'})
        self.obj.material_slots[0].link='OBJECT';self.obj.material_slots[0].material=copy
        self.scene['wc3_color_preview_state']=json.dumps({'settings':saved});self.scene['wc3_color_preview']=True;self.scene.view_settings.view_transform='Raw'
        other=bpy.data.scenes.new('LegacyOtherScene');other_obj=self.obj.copy();other_obj.data=self.obj.data;other.collection.objects.link(other_obj)
        other_copy=copy.copy();other_copy['wc3_color_preview_scene']=other
        other_obj.material_slots[0].material=other_copy;other.view_settings.view_transform='Raw'
        other_links=self.links(other_copy.node_tree)
        try:
            preview.apply_scene_profile(self.scene,True)
            self.assertIs(self.obj.active_material,mat)
            self.assertEqual(self.obj.material_slots[0].link,'DATA')
            self.assertEqual(self.scene.view_settings.view_transform,'Standard')
            self.assertEqual(json.loads(self.scene['wc3_color_preview_state'])['settings'],saved)
            self.assertIs(other_obj.active_material,other_copy)
            self.assertEqual(self.links(other_copy.node_tree),other_links)
            self.assertEqual(other.view_settings.view_transform,'Raw')
            self.assertEqual(self.links(mat.node_tree),before)
            preview.apply_scene_profile(self.scene,False)
            self.assertEqual(preview._settings(self.scene),saved)
        finally:
            bpy.data.objects.remove(other_obj,do_unlink=True);bpy.data.scenes.remove(other)

    @staticmethod
    def links(tree):
        return sorted((l.from_node.name,l.from_socket.identifier,l.to_node.name,l.to_socket.identifier) for l in tree.links)

    @staticmethod
    def legacy_group():
        # Frozen production-v1 topology: Color sockets plus SeparateXYZ/CombineXYZ.
        g=bpy.data.node_groups.new('LegacyColorTransferFixture','ShaderNodeTree')
        g['wc3_sd_color_transfer']=True
        g.interface.new_socket(name='Color',in_out='INPUT',socket_type='NodeSocketColor')
        g.interface.new_socket(name='Color',in_out='OUTPUT',socket_type='NodeSocketColor')
        n,l=g.nodes,g.links
        inp=n.new('NodeGroupInput');out=n.new('NodeGroupOutput')
        split=n.new('ShaderNodeSeparateXYZ');combine=n.new('ShaderNodeCombineXYZ')
        l.new(inp.outputs['Color'],split.inputs[0])
        for i in range(3):
            low=n.new('ShaderNodeMath');low.operation='MULTIPLY';low.inputs[1].default_value=12.92
            power=n.new('ShaderNodeMath');power.operation='POWER';power.inputs[1].default_value=1/2.4
            high=n.new('ShaderNodeMath');high.operation='MULTIPLY_ADD';high.inputs[1].default_value=1.055;high.inputs[2].default_value=-.055
            gate=n.new('ShaderNodeMath');gate.operation='LESS_THAN';gate.inputs[1].default_value=.0031308
            mix=n.new('ShaderNodeMix');mix.data_type='FLOAT'
            l.new(split.outputs[i],low.inputs[0]);l.new(split.outputs[i],power.inputs[0]);l.new(split.outputs[i],gate.inputs[0]);l.new(power.outputs[0],high.inputs[0])
            l.new(gate.outputs[0],mix.inputs[0]);l.new(high.outputs[0],mix.inputs[2]);l.new(low.outputs[0],mix.inputs[3]);l.new(mix.outputs[0],combine.inputs[i])
        l.new(combine.outputs[0],out.inputs['Color'])
        return g

    def test_repeated_toggles_restore_graph_display_and_export_input(self):
        mat,image=self.material();s=self.scene
        s.view_settings.exposure=.75;s.view_settings.gamma=1.1;s.view_settings.use_curve_mapping=True
        before=(s.view_settings.view_transform,s.view_settings.look,s.view_settings.exposure,s.view_settings.gamma,s.view_settings.use_curve_mapping)
        nodes=len(mat.node_tree.nodes);links=len(mat.node_tree.links)
        for _ in range(3):
            preview.apply_scene_profile(s,True);active=self.obj.active_material;count=len(active.node_tree.nodes);preview.apply_scene_profile(s,True)
            self.assertEqual(len(self.obj.active_material.node_tree.nodes),count,'idempotent enable must not stack transfer nodes')
            self.assertEqual(s.view_settings.view_transform,'Standard')
            flat=operators._flatten_wc3_material(self.obj.material_slots[0].material)
            self.assertIs(next(n.image for n in flat.node_tree.nodes if n.type=='TEX_IMAGE'),image)
            self.assertEqual(image.colorspace_settings.name,'sRGB')
            bpy.data.materials.remove(flat)
            preview.apply_scene_profile(s,False)
            self.assertEqual((s.view_settings.view_transform,s.view_settings.look,s.view_settings.exposure,s.view_settings.gamma,s.view_settings.use_curve_mapping),before)
            self.assertEqual((len(mat.node_tree.nodes),len(mat.node_tree.links)),(nodes,links))
    def test_disable_reenable_never_creates_material_or_transfer_copies(self):
        mat,_=self.material()
        before=self.links(mat.node_tree)
        counts=(len(bpy.data.materials),len(bpy.data.node_groups))
        for _ in range(4):
            preview.apply_scene_profile(self.scene,True)
            self.assertIs(self.obj.active_material,mat)
            self.assertEqual(self.scene.view_settings.view_transform,'Standard')
            preview.apply_scene_profile(self.scene,False)
            self.assertEqual(self.scene.view_settings.view_transform,'AgX')
            self.assertEqual(self.links(mat.node_tree),before)
            self.assertEqual((len(bpy.data.materials),len(bpy.data.node_groups)),counts)

    def test_material_and_mesh_shared_with_other_scene_are_not_mutated(self):
        mat,image=self.material();other=bpy.data.scenes.new('OtherColorScene');other_obj=bpy.data.objects.new('OtherColorObj',self.obj.data);other.collection.objects.link(other_obj)
        before_nodes=len(mat.node_tree.nodes);view=other.view_settings.view_transform
        try:
            preview.apply_scene_profile(self.scene,True)
            self.assertIs(other_obj.active_material,mat);self.assertIs(self.obj.active_material,mat)
            self.assertEqual(len(mat.node_tree.nodes),before_nodes);self.assertEqual(other.view_settings.view_transform,view)
            self.assertIs(self.obj.data,other_obj.data,'do not duplicate source geometry to isolate material')
            preview.apply_scene_profile(self.scene,False)
            self.assertIs(self.obj.active_material,mat);self.assertEqual(self.obj.material_slots[0].link,'DATA')
        finally:bpy.data.objects.remove(other_obj,do_unlink=True);bpy.data.scenes.remove(other)
    def test_preview_material_switches_owned_shader_action(self):
        import io_scene_warcraft_3 as addon
        from io_scene_warcraft_3 import utils
        addon.register()
        model=classes.WarCraft3Model();model.name='ColorShaderOwner'
        for name,start in (('Birth',0),('Stand',10000)):
            seq=classes.WarCraft3Sequence();seq.name=name;seq.interval_start=start;seq.interval_end=start+1000;model.sequences.append(seq)
        layer=classes.WarCraft3Layer();layer.filter_mode=2;layer.shading_flags=1
        track=classes.WarCraft3GeosetTransformation();track.times=[0,1000,10000,11000];track.values=[1.,1.,0.,0.];track.tracks_count=4;track.interpolation_type=1;layer.material_alpha=track
        source=classes.WarCraft3Material();source.layers=[layer];model.materials=[source]
        image=bpy.data.images.new('ColorShaderImage',2,2);mat=importer.create_warcraft3_material(source,0,[image],model=model);self.obj.data.materials.append(mat)
        arm,names=importer.create_armature_object(model,[],1.);importer.create_armature_actions(arm,model,1000/24,names);importer.animate_material_layers(model,[mat],1000/24,arm)
        color_name=model.alpha_node_map[0][0];preview.apply_scene_profile(self.scene,True);copy=self.obj.active_material
        for name,expected in (('Birth',1.),('Stand',0.),('Birth',1.)):
            arm.data.warcraft_3.sequencesListIndex=next(i for i,x in enumerate(arm.data.warcraft_3.sequencesList) if x.name==name);utils.set_animation(arm.data.warcraft_3,bpy.context);self.scene.frame_set(0);bpy.context.view_layer.update()
            self.assertAlmostEqual(copy.node_tree.nodes[color_name].inputs[1].default_value,expected,msg='source shader must follow owned sequence changes')
        preview.apply_scene_profile(self.scene,False)
    def test_preview_material_restores_after_renames_and_duplicates(self):
        mat,image=self.material();preview.apply_scene_profile(self.scene,True)
        copy=self.obj.active_material
        clone=self.obj.copy();self.scene.collection.objects.link(clone)
        self.obj.name='RenamedWC3Object';mat.name='RenamedSourceMaterial';copy.name='RenamedSourceAgain'
        preview.apply_scene_profile(self.scene,False)
        self.assertIs(self.obj.active_material,mat,'renamed original must restore source')
        self.assertIs(clone.active_material,mat,'duplicates made in preview must restore source')
        self.assertEqual(self.obj.material_slots[0].link,'DATA');self.assertEqual(clone.material_slots[0].link,'DATA')
        self.assertEqual(self.scene.view_settings.view_transform,'AgX')
    def test_same_object_linked_in_two_scenes_rejected_without_changes(self):
        mat,_=self.material();other=bpy.data.scenes.new('SharedObjectScene');other.collection.objects.link(self.obj)
        count=len(mat.node_tree.nodes);view=self.scene.view_settings.view_transform
        try:
            with self.assertRaises(ValueError):preview.apply_scene_profile(self.scene,True)
            self.assertFalse(self.scene.get('wc3_color_preview',False));self.assertEqual(len(mat.node_tree.nodes),count);self.assertEqual(self.scene.view_settings.view_transform,view)
        finally:bpy.data.scenes.remove(other)

if __name__=='__main__':
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(ColorPreviewTests))
    if not result.wasSuccessful():raise SystemExit(1)

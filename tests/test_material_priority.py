"""WC3 priority-plane submission order must survive Blender's equal-origin sorting.
Run with Blender --background --factory-startup --python-exit-code 1 --python <file>.
"""
import os
from pathlib import Path
import sys
import tempfile
import unittest
import bpy

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from io_scene_warcraft_3 import classes, importer


def model_with_cards(definitions):
    model=classes.WarCraft3Model()
    model.name='PriorityCards'
    for index,(mode,priority,z) in enumerate(definitions):
        material=classes.WarCraft3Material()
        material.priority_plane=priority
        layer=classes.WarCraft3Layer()
        layer.filter_mode=mode;layer.alpha=.5;layer.shading_flags=0x11
        material.layers=[layer]
        model.materials.append(material)
        mesh=classes.WarCraft3Mesh()
        mesh.name=f'Card{index}'
        mesh.material_id=index
        mesh.vertices=[(-.6,-.6,z),(.6,-.6,z),(.6,.6,z),(-.6,.6,z)]
        mesh.triangles=[(0,1,2),(0,2,3)]
        mesh.uvs=[(0,0),(1,0),(1,1),(0,1)]
        mesh.vertex_groups_ids=[]
        model.meshes.append(mesh)
    return model


class MaterialPriorityTests(unittest.TestCase):
    def setUp(self):
        bpy.ops.object.select_all(action='SELECT')
        bpy.ops.object.delete(use_global=False)

    def test_creation_order_uses_priority_then_filter_mode_but_returns_source_order(self):
        # Intentionally shuffled. Equal-priority equal-mode entries must remain stable.
        definitions=[(2,1,.2),(3,0,0),(2,0,-.2),(2,0,-.3),(0,9,.4)]
        model=model_with_cards(definitions)
        original_meshes=list(model.meshes)
        animated=classes.WarCraft3GeosetAnimation()
        animated.geoset_id=0;animated.color=(.2,.3,.4);animated.alpha=.6
        model.geoset_animations=[animated]
        objects=importer.create_mesh_objects(model,classes.MDXImportProperties())
        created=[o['wc3_geoset_id'] for o in bpy.context.scene.objects
                 if o.type=='MESH' and 'wc3_geoset_id' in o]
        self.assertEqual(created,[4,2,3,1,0],
                         'equal-origin transparent geosets must be submitted by WC3 priority/mode')
        self.assertEqual([o['wc3_geoset_id'] for o in objects],list(range(5)),
                         'GEOA, armature bindings and exporter require source-indexed return values')
        self.assertEqual(list(model.meshes),original_meshes,'do not reorder the source model')
        for index,obj in enumerate(objects):
            self.assertEqual(obj.data.materials[0]['wc3_mat_index'],index)
            self.assertAlmostEqual(obj.data.vertices[0].co.z,definitions[index][2])
        for actual,expected in zip(objects[0].color,(.2,.3,.4,.6)):
            self.assertAlmostEqual(actual,expected,places=6)

    def test_equal_origin_alpha_geosets_render_in_authored_priority_order(self):
        scene=bpy.context.scene
        scene.render.engine=next(k for k in ('BLENDER_EEVEE_NEXT','BLENDER_EEVEE')
                                 if k in scene.render.bl_rna.properties['engine'].enum_items.keys())
        scene.render.resolution_x=scene.render.resolution_y=96
        scene.render.resolution_percentage=100
        scene.render.image_settings.file_format='OPEN_EXR'
        scene.view_settings.view_transform='Standard'
        world=bpy.data.worlds.new('PriorityWorld')
        world.node_tree.nodes['Background'].inputs['Color'].default_value=(0,0,1,1)
        world.node_tree.nodes['Background'].inputs['Strength'].default_value=1
        scene.world=world
        camera=bpy.data.objects.new('PriorityCamera',bpy.data.cameras.new('PriorityCamera'))
        scene.collection.objects.link(camera)
        camera.location=(0,0,3);camera.data.type='ORTHO';camera.data.ortho_scale=2
        scene.camera=camera
        # Source geoset 0 is in front but must be submitted AFTER priority-zero geoset 1.
        model=model_with_cards([(2,1,.2),(2,0,-.2)])
        objects=importer.create_mesh_objects(model,classes.MDXImportProperties())
        for obj,color in zip(objects,((1,0,0,1),(0,1,0,1))):
            obj.color=color
            self.assertEqual(tuple(obj.location),(0,0,0),'no origin or vertex offsets as sorting hacks')
        with tempfile.TemporaryDirectory(prefix='wc3_priority_') as directory:
            scene.render.filepath=os.path.join(directory,'priority.exr')
            bpy.ops.render.render(write_still=True)
            image=bpy.data.images.load(scene.render.filepath,check_existing=False)
            try:
                pixels=list(image.pixels)
                samples=[pixels[(y*96+x)*4:(y*96+x)*4+3]
                         for y in range(32,64) for x in range(32,64)]
            finally:
                bpy.data.images.remove(image)
        means=[sum(p[c] for p in samples)/len(samples) for c in range(3)]
        ranges=[max(p[c] for p in samples)-min(p[c] for p in samples) for c in range(3)]
        print('PRIORITY_ALPHA_MEAN_RANGE',means,ranges)
        for actual,expected in zip(means,(.5,.25,.25)):
            self.assertAlmostEqual(actual,expected,delta=.03,
                                   msg='red priority-one must composite over green priority-zero')
        self.assertLess(max(ranges),.08,'priority fix must retain continuous alpha coverage')


if __name__=='__main__':
    unittest.main(argv=[sys.argv[0]],verbosity=2)

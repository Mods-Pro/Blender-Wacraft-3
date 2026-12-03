"""Full import keeps GEOA and bone identity when geoset construction is reordered."""
from pathlib import Path
import sys
import unittest
import bpy
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import io_scene_warcraft_3 as addon
from io_scene_warcraft_3 import classes, importer


class PriorityAnimationIdentityTests(unittest.TestCase):
    def test_reordered_submission_does_not_exchange_animated_geoset_channels(self):
        bpy.ops.object.select_all(action='SELECT');bpy.ops.object.delete(use_global=False)
        scene=bpy.context.scene;scene.render.fps=30
        model=classes.WarCraft3Model();model.name='PriorityIdentity'
        bone=classes.WarCraft3Bone();bone.node=classes.WarCraft3Node()
        bone.node.id=0;bone.node.name='Root';bone.node.parent=-1
        model.nodes=[bone];model.pivot_points=[(0,0,0)]
        sequence=classes.WarCraft3Sequence();sequence.name='Stand'
        sequence.interval_start=1000;sequence.interval_end=2000;model.sequences=[sequence]
        for index,priority in enumerate((1,0)):
            material=classes.WarCraft3Material();material.priority_plane=priority
            layer=classes.WarCraft3Layer();layer.filter_mode=2;material.layers=[layer]
            model.materials.append(material)
            mesh=classes.WarCraft3Mesh();mesh.name=f'Source{index}';mesh.material_id=index
            mesh.vertices=[(index,0,0),(index+1,0,0),(index,1,0)]
            mesh.triangles=[(0,1,2)];mesh.uvs=[(0,0),(1,0),(0,1)]
            mesh.vertex_groups_ids=[0];mesh.vertex_groups=[[0],[0],[0]]
            model.meshes.append(mesh)
            animation=classes.WarCraft3GeosetAnimation();animation.geoset_id=index
            animation.alpha=.2+index*.5
            track=classes.WarCraft3GeosetTransformation()
            track.times=[1000,2000];track.values=[.2+index*.5,.4+index*.5]
            track.tracks_count=2;track.interpolation_type=1;animation.animation_alpha=track
            model.geoset_animations.append(animation)
        props=classes.MDXImportProperties();props.import_particles=False;props.calculate_frame_time()
        arm=importer.load_warcraft_3_model(model,props)
        objects={o['wc3_geoset_id']:o for o in scene.objects if 'wc3_geoset_id' in o}
        for frame in (0,15,30):
            scene.frame_set(frame);bpy.context.view_layer.update()
            for index,obj in objects.items():
                self.assertEqual(obj.parent,arm)
                self.assertEqual(obj.data.materials[0]['wc3_mat_index'],index)
                self.assertAlmostEqual(obj.data.vertices[0].co.x,index)
                self.assertAlmostEqual(obj.color[3],.2+index*.5+.2*frame/30,places=5)
                self.assertEqual(obj.animation_data.action.get('wc3_object_name'),obj.name)
                self.assertEqual(obj.animation_data.action.get('wc3_armature_name'),arm.name)
                self.assertEqual(obj.vertex_groups[0].name,'Root')
                self.assertAlmostEqual(obj.data.vertices[0].groups[0].weight,1.)


if __name__=='__main__':
    addon.register()
    unittest.main(argv=[sys.argv[0]],verbosity=2)

"""Headless regressions for the one self-contained, standard glTF 2.0 export."""
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from contextlib import contextmanager

import bpy

ROOT = Path(os.environ.get('WC3_ADDON_ROOT', Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(ROOT))
from tools.run_tests import conventional_path
import io_scene_warcraft_3 as addon
from io_scene_warcraft_3 import classes, importer, operators

# Blender initializes tempfile before the script. Image/gltf APIs cannot consume
# the host's extended-length Windows prefix (even if TEMP was later replaced).
TEMP_ROOT = conventional_path(Path(os.environ.get('WC3_TEST_TEMP', tempfile.gettempdir())))
TEMP_ROOT.mkdir(parents=True, exist_ok=True)
tempfile.tempdir = str(TEMP_ROOT)


def read_glb(path):
    raw = Path(path).read_bytes()
    magic, version, size = struct.unpack_from('<III', raw, 0)
    assert magic == 0x46546c67 and version == 2 and size == len(raw) and size % 4 == 0
    length, kind = struct.unpack_from('<II', raw, 12)
    assert kind == 0x4e4f534a and length % 4 == 0
    return json.loads(raw[20:20 + length])


def write_glb(path, doc):
    chunk = json.dumps(doc).encode('utf8')
    chunk += b' ' * (-len(chunk) % 4)
    binary = b'\x01\x02\x03\x04'
    Path(path).write_bytes(struct.pack('<III', 0x46546c67, 2, 28 + len(chunk) + len(binary))
                           + struct.pack('<II', len(chunk), 0x4e4f534a) + chunk
                           + struct.pack('<II', len(binary), 0x004e4942) + binary)


def rows(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from rows(child)
    elif isinstance(value, list):
        for child in value:
            yield from rows(child)


def scene_fixture():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    addon.register()
    armdata = bpy.data.armatures.new('Rig')
    arm = bpy.data.objects.new('Rig', armdata)
    bpy.context.collection.objects.link(arm)
    bpy.context.view_layer.objects.active = arm
    arm.select_set(True)
    bpy.ops.object.mode_set(mode='EDIT')
    bone = armdata.edit_bones.new('Root')
    bone.head = (0, 0, 0)
    bone.tail = (0, 1, 0)
    bpy.ops.object.mode_set(mode='OBJECT')
    mesh = bpy.data.meshes.new('BodyMesh')
    mesh.from_pydata([(0, 0, 0), (1, 0, 0), (0, 0, 1)], [], [(0, 1, 2)])
    mesh.update()
    for name, offset in (('UVMap', 0), ('UVMap.001', .25)):
        uv = mesh.uv_layers.new(name=name)
        for point, value in zip(uv.data, ((offset, 0), (1, offset), (0, 1))):
            point.uv = value
    ob = bpy.data.objects.new('Body', mesh)
    bpy.context.collection.objects.link(ob)
    ob.parent = arm
    group = ob.vertex_groups.new(name='Root')
    group.add([0, 1, 2], 1.0, 'REPLACE')
    mod = ob.modifiers.new('Armature', 'ARMATURE')
    mod.object = arm
    img = bpy.data.images.new('EmbeddedTexture', 2, 2, alpha=True)
    img.pixels[:] = [1, .4, .1, .5] * 4
    img.pack()
    mat = bpy.data.materials.new('SourceStandard')
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    bsdf = nt.nodes.new('ShaderNodeBsdfPrincipled')
    bsdf.inputs['Roughness'].default_value = .23
    bsdf.inputs['Metallic'].default_value = .61
    tex = nt.nodes.new('ShaderNodeTexImage')
    tex.image = img
    nt.links.new(tex.outputs['Color'], bsdf.inputs['Base Color'])
    nt.links.new(tex.outputs['Alpha'], bsdf.inputs['Alpha'])
    nt.links.new(bsdf.outputs['BSDF'], out.inputs['Surface'])
    mat['wc3_test_metadata'] = {'private': 'must not serialize'}
    ob.data.materials.append(mat)
    action = add_action(arm, 'Stand')
    arm.animation_data_create()
    arm.animation_data.action = action
    arm.animation_data.action_slot = action.slots[0]
    marker = bpy.data.objects.new('W3_Emitter_Secret', None)
    bpy.context.collection.objects.link(marker)
    marker.parent = arm
    marker['wc3_type'] = 'emitter'
    marker['wc3_emitter_payload'] = {'rate': 99}
    return arm, ob, action


def add_action(arm, name, owner=None):
    action = bpy.data.actions.new(name)
    action['wc3_armature_name'] = owner or arm.name
    action['wc3_sequence_name'] = name
    action['wc3_channel'] = 'armature'
    slot = action.slots.new('OBJECT', arm.name)
    layer = action.layers.new('Layer')
    strip = layer.strips.new(type='KEYFRAME')
    bag = strip.channelbag(slot, ensure=True)
    for axis in range(3):
        fc = bag.fcurves.new('pose.bones["Root"].location', index=axis)
        fc.keyframe_points.insert(0, 0)
        fc.keyframe_points.insert(1, 1 if axis == 0 else 0)
    action.use_fake_user = True
    if owner is None:
        seq = arm.data.warcraft_3.sequencesList.add()
        seq.name = name
        seq.action_name = action.name
    return action


def wc3_material(ob, definitions):
    """(filter mode, alpha, UV index, shading flags), using the real importer."""
    source = classes.WarCraft3Material()
    images = []
    for index, (mode, alpha, uv, flags) in enumerate(definitions):
        layer = classes.WarCraft3Layer()
        layer.filter_mode, layer.alpha = mode, alpha
        layer.coord_id, layer.shading_flags, layer.texture_id = uv, flags, index
        source.layers.append(layer)
        image = bpy.data.images.new('LayerTexture' + str(index), 2, 2, alpha=True)
        image.pixels[:] = [.2, .4, .6, .5] * 4
        image.pack()
        images.append(image)
    material = importer.create_warcraft3_material(source, 0, images)
    ob.data.materials.clear()
    ob.data.materials.append(material)
    return material


def make_op(path, all_actions=True, **kwargs):
    options = dict(filepath=str(path), skipHiddenSpellMeshes=False, skipOutlineShells=False,
                   skipStackedHaloClouds=False, exportCamerasAndLights=False,
                   exportAllActions=all_actions, report=lambda *_: None)
    options.update(kwargs)
    return SimpleNamespace(**options)


def source_state(arm):
    scene = bpy.context.scene
    return dict(
        active=bpy.context.view_layer.objects.active,
        selected={o.name for o in bpy.context.selected_objects},
        frame=(scene.frame_current, scene.frame_subframe, scene.frame_start, scene.frame_end),
        action=arm.animation_data.action,
        slot=arm.animation_data.action_slot,
        nla=[(t.name, t.mute, [(s.name, s.mute, s.action) for s in t.strips])
             for t in arm.animation_data.nla_tracks],
        objects={o.name: (o.data, o.parent, o.parent_type, o.parent_bone,
                          tuple(v for row in o.matrix_parent_inverse for v in row),
                          tuple(o.matrix_basis[i][j] for i in range(4) for j in range(4)),
                          [(s.link, s.material) for s in o.material_slots], repr(dict(o.items())))
                 for o in scene.objects},
        datablocks={name: set(block.name for block in getattr(bpy.data, name))
                    for name in ('objects', 'meshes', 'materials', 'actions', 'images')})


class StandardGLBTests(unittest.TestCase):
    def export(self, path, all_actions=True, **kwargs):
        self.assertEqual(operators._export_glb_core(make_op(path, all_actions, **kwargs), bpy.context), {'FINISHED'})
        return read_glb(path)

    def test_standard_glb_has_no_extras_or_effect_markers(self):
        arm, ob, _ = scene_fixture()
        for name in ('W3_Ribbon_Secret', 'W3_Event_Secret', 'W3_Collision_Secret'):
            marker = bpy.data.objects.new(name, None)
            bpy.context.collection.objects.link(marker)
            marker.parent = arm
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'standard.glb'
            doc = self.export(path, exportCamerasAndLights=True)
            self.assertTrue(doc.get('meshes'))
            self.assertTrue(doc.get('skins'))
            self.assertTrue(doc.get('images'))
            self.assertTrue(all('bufferView' in image and 'uri' not in image for image in doc['images']))
            self.assertTrue(doc.get('animations'))
            self.assertFalse(any(n.get('name', '').startswith(('W3_Emitter_', 'W3_Ribbon_', 'W3_Event_', 'W3_Collision_'))
                                 for n in doc.get('nodes', [])))
            self.assertFalse(any('extras' in row for row in rows(doc)), 'no custom payload anywhere in the GLB')
            self.assertEqual(set(p.name for p in Path(folder).iterdir()), {'standard.glb'})
            self.assertIs(ob.data.materials[0], bpy.data.materials['SourceStandard'])

    def test_active_only_exports_current_owned_animation_with_original_name(self):
        arm, _, action = scene_fixture()
        add_action(arm, 'Walk')
        add_action(arm, 'Foreign', owner='AnotherRig')
        with tempfile.TemporaryDirectory() as folder:
            doc = self.export(Path(folder) / 'active.glb', False)
            self.assertEqual([a['name'] for a in doc.get('animations', [])], [action.name])

    def test_supported_alpha_policy_keeps_zero_tint_and_authored_mask_cutoff(self):
        for mode, alpha in ((0, 0), (1, 0), (1, .8), (2, 0), (2, .4)):
            with self.subTest(mode=mode, alpha=alpha):
                _, ob, _ = scene_fixture()
                wc3_material(ob, [(mode, alpha, 0, 0)])
                ob.color = (.2, .4, .6, .5)
                with tempfile.TemporaryDirectory() as folder:
                    doc = self.export(Path(folder) / 'alpha.glb')
                self.assertEqual(len(doc['materials']), 1)
                material = doc['materials'][0]
                self.assertEqual(material.get('alphaMode', 'OPAQUE'), ('OPAQUE', 'MASK', 'BLEND')[mode])
                self.assertFalse(material.get('doubleSided', False))
                factor = material['pbrMetallicRoughness']['baseColorFactor']
                for actual, expected in zip(factor, (.2, .4, .6, 1 if mode == 0 else alpha * .5)):
                    self.assertAlmostEqual(actual, expected, places=6)
                self.assertIn('baseColorTexture', material['pbrMetallicRoughness'])
                if mode == 1:
                    self.assertAlmostEqual(material['alphaCutoff'], 75 / 255, places=7)
                else:
                    self.assertNotIn('alphaCutoff', material)

    def test_supported_layers_keep_their_own_uv_and_static_tint(self):
        _, ob, _ = scene_fixture()
        wc3_material(ob, [(1, .8, 1, 0), (2, .3, 0, 0x11), (3, .9, 1, 0x11)])
        ob.color = (.25, .5, .75, .5)
        with tempfile.TemporaryDirectory() as folder:
            doc = self.export(Path(folder) / 'layers.glb')
        self.assertEqual(len(doc['meshes'][0]['primitives']), 2)
        self.assertEqual(len(doc['materials']), 2)
        self.assertEqual(len(doc['images']), 2, 'unsupported additive image must not be serialized')
        for mode, uv, alpha, double in (('MASK', 1, .4, False), ('BLEND', 0, .15, True)):
            material = next(m for m in doc['materials'] if m.get('alphaMode') == mode)
            pbr = material['pbrMetallicRoughness']
            self.assertEqual(pbr['baseColorTexture'].get('texCoord', 0), uv)
            for actual, expected in zip(pbr['baseColorFactor'], (.25, .5, .75, alpha)):
                self.assertAlmostEqual(actual, expected, places=6)
            self.assertEqual(material.get('doubleSided', False), double)
        unlit = next(m for m in doc['materials'] if m.get('alphaMode') == 'BLEND')
        self.assertIn('KHR_materials_unlit', unlit.get('extensions', {}))

    def test_unsupported_only_meshes_are_omitted_not_made_opaque(self):
        for mode in range(3, 7):
            with self.subTest(mode=mode):
                _, ob, _ = scene_fixture()
                wc3_material(ob, [(mode, 1, 0, 0)])
                with tempfile.TemporaryDirectory() as folder:
                    doc = self.export(Path(folder) / 'unsupported.glb')
                self.assertFalse(doc.get('meshes'), 'no unsupported source fallback may reach the serializer')
                self.assertFalse(doc.get('materials'))
                self.assertFalse(doc.get('images'))

    def test_unsupported_base_does_not_drop_supported_secondary(self):
        _, ob, _ = scene_fixture()
        wc3_material(ob, [(5, 1, 0, 0), (2, .25, 1, 0)])
        with tempfile.TemporaryDirectory() as folder:
            doc = self.export(Path(folder) / 'secondary.glb')
        self.assertEqual(len(doc['meshes'][0]['primitives']), 1)
        self.assertEqual(len(doc['materials']), 1)
        material = doc['materials'][0]
        self.assertEqual(material['alphaMode'], 'BLEND')
        self.assertAlmostEqual(material['pbrMetallicRoughness']['baseColorFactor'][3], .25)
        self.assertEqual(material['pbrMetallicRoughness']['baseColorTexture'].get('texCoord', 0), 1)

    def test_mixed_material_slots_keep_non_wc3_pbr_and_only_duplicate_their_own_faces(self):
        _, ob, _ = scene_fixture()
        regular = ob.data.materials[0]
        wc3_material(ob, [(0, 1, 0, 0), (2, .4, 1, 0)])
        source = ob.data
        source.clear_geometry()
        source.from_pydata([(0, 0, 0), (1, 0, 0), (0, 0, 1), (2, 0, 0), (3, 0, 0), (2, 0, 1)], [], [(0, 1, 2), (3, 4, 5)])
        source.materials.append(regular)
        source.polygons[1].material_index = 1
        source.update()
        with tempfile.TemporaryDirectory() as folder:
            doc = self.export(Path(folder) / 'mixed.glb')
        primitives = doc['meshes'][0]['primitives']
        self.assertEqual(len(primitives), 3)
        self.assertEqual(sorted(doc['accessors'][p['indices']]['count'] for p in primitives), [3, 3, 3])
        material = next(m for m in doc['materials'] if m['name'] == regular.name)
        self.assertAlmostEqual(material['pbrMetallicRoughness']['metallicFactor'], .61, places=6)
        self.assertAlmostEqual(material['pbrMetallicRoughness']['roughnessFactor'], .23, places=6)
        self.assertIs(ob.data, source)
        self.assertIs(ob.data.materials[1], regular)

    def test_non_wc3_material_reaches_serializer_unchanged(self):
        _, ob, _ = scene_fixture()
        original = ob.data.materials[0]
        seen = []
        def export_stub(**kwargs):
            seen.append(ob.material_slots[0].material)
            return {'FINISHED'}
        fake_ops = SimpleNamespace(object=bpy.ops.object, export_scene=SimpleNamespace(gltf=export_stub))
        with patch.object(bpy, 'ops', fake_ops), patch.object(operators, 'postprocess_wc3_glb'):
            self.assertEqual(operators._export_glb_core(make_op('unused.glb', exportAnimations=False), bpy.context), {'FINISHED'})
        self.assertEqual(seen, [original])

    def setup_transaction(self):
        arm, ob, _ = scene_fixture()
        material = wc3_material(ob, [(0, 1, 0, 0), (2, .4, 1, 0)])
        ob.material_slots[0].link = 'OBJECT'
        ob.material_slots[0].material = material
        ob.parent = None  # Armature-modified, but parented by the user elsewhere / not at all.
        bpy.data.actions.new('#UNANIMATED').use_fake_user = True
        scene = bpy.context.scene
        scene.frame_set(7, subframe=.25)
        for obj in scene.objects:
            obj.select_set(False)
        ob.select_set(True)
        bpy.context.view_layer.objects.active = ob
        return arm, source_state(arm)

    def test_preparation_failure_restores_every_source_datablock_and_context(self):
        arm, before = self.setup_transaction()
        with patch.object(operators, '_flatten_wc3_sec_layer', side_effect=RuntimeError('intentional preparation failure')):
            self.assertEqual(operators._export_glb_core(make_op('unused.glb', exportAnimations=False), bpy.context), {'CANCELLED'})
        self.assertEqual(source_state(arm), before)

    def test_export_failure_restores_selection_mesh_slots_parenting_action_slot_and_frame(self):
        arm, before = self.setup_transaction()
        seen = []
        def export_stub(**kwargs):
            seen.append(kwargs)
            bpy.context.scene.frame_start = 2
            bpy.context.scene.frame_end = 99
            bpy.context.scene.frame_set(42, subframe=.5)
            arm.animation_data.action = None
            raise RuntimeError('intentional serialization failure')
        fake_ops = SimpleNamespace(object=bpy.ops.object, export_scene=SimpleNamespace(gltf=export_stub))
        with patch.object(bpy, 'ops', fake_ops):
            self.assertEqual(operators._export_glb_core(make_op('unused.glb', exportAnimations=False), bpy.context), {'CANCELLED'})
        self.assertEqual(len(seen), 1, 'animation-disabled exports must still call glTF')
        for name in ('export_extras', 'export_force_sampling', 'export_frame_range', 'export_anim_single_armature', 'export_optimize_animation_size'):
            self.assertIs(seen[0][name], False, name)
        self.assertEqual(seen[0]['export_animation_mode'], 'ACTIONS')
        self.assertEqual(source_state(arm), before)

    def test_postprocess_failure_restores_every_source_datablock_and_context(self):
        arm, before = self.setup_transaction()
        def export_stub(**kwargs):
            bpy.context.scene.frame_set(42)
            return {'FINISHED'}
        fake_ops = SimpleNamespace(object=bpy.ops.object, export_scene=SimpleNamespace(gltf=export_stub))
        with patch.object(bpy, 'ops', fake_ops), patch.object(operators, 'postprocess_wc3_glb', side_effect=RuntimeError('intentional postprocess failure')):
            self.assertEqual(operators._export_glb_core(make_op('unused.glb', exportAnimations=False), bpy.context), {'CANCELLED'})
        self.assertEqual(source_state(arm), before)

    def test_sampling_preparation_failure_is_inside_the_export_transaction(self):
        arm, before = self.setup_transaction()
        @contextmanager
        def fail(*args, **kwargs):
            raise RuntimeError('intentional sampling preparation failure')
            yield
        module = SimpleNamespace(sampled_skeletal_actions=fail)
        fake_ops = SimpleNamespace(object=bpy.ops.object, export_scene=SimpleNamespace(gltf=lambda **_: {'FINISHED'}))
        with patch.dict(sys.modules, {'io_scene_warcraft_3.glb_animation': module}), patch.object(bpy, 'ops', fake_ops), patch.object(operators, 'postprocess_wc3_glb'):
            self.assertEqual(operators._export_glb_core(make_op('unused.glb'), bpy.context), {'CANCELLED'})
        self.assertEqual(source_state(arm), before)

    def test_postprocess_uses_in_memory_standard_policy_and_renames_owned_clips(self):
        doc = {'asset': {'version': '2.0', 'extras': {'wc3_private': True}},
               'materials': [{'name': 'Temporary', 'extras': {'wc3_filter_mode': 4},
                              'pbrMetallicRoughness': {'baseColorTexture': {'index': 0}}},
                             {'name': 'Ordinary', 'pbrMetallicRoughness': {'metallicFactor': .7}}],
               'animations': [{'name': 'Sampled'}, {'name': 'Foreign'}]}
        policy = {'Temporary': {'alphaMode': 'BLEND', 'baseColorFactor': [.2, .4, .6, 0], 'doubleSided': False}}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'post.glb'
            write_glb(path, doc)
            self.assertTrue(operators.postprocess_wc3_glb(path, keep_animations=['Sampled'],
                                                       animation_names={'Sampled': 'Stand'}, material_policy=policy))
            result = read_glb(path)
            self.assertEqual(result['animations'], [{'name': 'Stand'}])
            self.assertEqual(result['materials'][0]['pbrMetallicRoughness']['baseColorFactor'][3], 0)
            self.assertEqual(result['materials'][1], doc['materials'][1], 'ordinary PBR must not be coerced')
            self.assertFalse(any('extras' in row for row in rows(result)))
            self.assertEqual(Path(path).read_bytes()[-4:], b'\x01\x02\x03\x04')
            self.assertTrue(operators.postprocess_wc3_glb(path, keep_animations=[]))
            self.assertNotIn('animations', read_glb(path), 'no prepared clips means no exported animations')

    def test_outline_exclusion_is_opt_in(self):
        prop = bpy.ops.warcraft_3.export_glb.get_rna_type().properties['skipOutlineShells']
        self.assertFalse(prop.default)


if __name__ == '__main__':
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(StandardGLBTests))
    if not result.wasSuccessful():
        raise SystemExit(1)

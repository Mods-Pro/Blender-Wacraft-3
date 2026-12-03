"""Headless integration checks for real Blender WC3 material nodes.
Run with blender --background --python-exit-code 1 --python tests/test_material_nodes.py.
"""
import math
import os
import sys
from types import SimpleNamespace

import bpy

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from io_scene_warcraft_3 import classes, importer


def track(values, times=(0, 1000), interpolation_type=1):
    return SimpleNamespace(values=values, times=list(times), tracks_count=len(values),
                           interpolation_type=interpolation_type, global_sequence_id=None)


def build(layers):
    source = classes.WarCraft3Material()
    source.layers = layers
    model = classes.WarCraft3Model()
    model.materials = [source]
    model.texture_animations = [classes.WarCraft3TextureAnimation()]
    image = bpy.data.images.new('TestTexture', width=2, height=2, alpha=True)
    image.pixels[:] = [0.2, 0.4, 0.6, 0.5] * 4
    mat = importer.create_warcraft3_material(source, 0, [image], model=model)
    return mat, model


def layer(mode=2, alpha=1.0, flags=0, coord=0, animated=False):
    result = classes.WarCraft3Layer()
    result.filter_mode = mode
    result.alpha = alpha
    result.shading_flags = flags
    result.coord_id = coord
    result.texture_animation_id = 0 if animated else None
    return result


def test_alpha_key_has_real_binary_node():
    mat, _ = build([layer(1, 0.8)])
    nodes = mat.node_tree.nodes
    cutoff = nodes.get('AlphaKey_Mat0_L0')
    assert cutoff is not None, 'Blender 5.x needs shader-node cutoff (no alpha_threshold API)'
    assert cutoff.operation == 'LESS_THAN'
    assert abs(cutoff.inputs[1].default_value - 75 / 255) < 1e-7
    invert = nodes.get('AlphaKeyVisible_Mat0_L0')
    assert invert and invert.operation == 'SUBTRACT'
    assert any(link.from_node == cutoff and link.to_node == invert for link in mat.node_tree.links)
    assert mat['wc3_depth_write']


def test_every_layer_has_own_texture_alpha_and_uv():
    layers = [layer(0), layer(3, 0.2, 17), layer(2, 0.5, 1, 1, True)]
    mat, model = build(layers)
    nodes = mat.node_tree.nodes
    for index in range(3):
        assert nodes.get(f'LayerImage_Mat0_L{index}'), f'dropped texture at layer {index}'
        assert nodes.get(f'LayerAlpha_Mat0_L{index}'), f'dropped alpha at layer {index}'
    assert nodes['LayerUV_Mat0_L2'].uv_map == 'UVMap.001'
    secondaries = mat['wc3_sec_layers']
    assert len(secondaries) == 2
    assert secondaries[1]['coord_id'] == 1
    assert secondaries[1]['texture_animation_id'] == 0
    assert nodes.get('UVCenter_Mat0_L2') and nodes.get('UVRestore_Mat0_L2')
    assert nodes['UVCenter_Mat0_L2'].inputs[1].default_value[:2] == (-0.5, -0.5)
    assert nodes['UVRestore_Mat0_L2'].inputs[1].default_value[:2] == (0.5, 0.5)
    model.texture_animations[0].translations = track([(0, 0, 0), (0.1, 0.2, 0)])
    model.texture_animations[0].scalings = track([(1, 1, 1), (2, 0.5, 1)])
    model.texture_animations[0].rotations = track([(1, 0, 0, 0), (math.sqrt(0.5), 0, 0, math.sqrt(0.5))])
    importer.animate_texture_animations(model, [mat], 1000 / 30)
    curves = list(importer._iter_action_fcurves(mat.node_tree.animation_data.action))
    assert any('Rotation' in fc.data_path or 'inputs[2]' in fc.data_path for fc in curves), 'KTAR missing'
    assert all(not curve.modifiers for curve in curves), 'non-global TXAN must not cycle through unrelated sequences'
    mapping = nodes['Mapping_Mat0_L2']
    assert abs(mapping.inputs['Location'].default_value[1] + 0.2) < 1e-6
    assert abs(mapping.inputs['Rotation'].default_value[2] + math.pi / 2) < 1e-6
    assert mapping.inputs['Scale'].default_value[:2] == (2.0, 0.5)


def test_alpha_blend_uses_continuous_transparency_not_dithering():
    # FilterMode 2 requires smooth coverage for ordinary alpha blending.
    mat, _ = build([layer(2)])
    assert mat.surface_render_method == 'BLENDED', (
        'FilterMode 2 must use continuous alpha blending, not EEVEE dithering')


def test_all_modes_keep_culling_alpha_and_animation():
    for mode in range(7):
        definition = layer(mode, 0.4, 0, 1, True)
        definition.material_alpha = track([0.4, 0.8])
        mat, model = build([definition])
        assert mat.use_backface_culling, f'mode {mode} must respect single-sided flag'
        assert mat.node_tree.nodes.get('LayerAlpha_Mat0_L0'), f'mode {mode} lost KMTA'
        assert mat.node_tree.nodes.get('Mapping_Mat0_L0'), f'mode {mode} lost TXAN'
        assert mat.node_tree.nodes['LayerUV_Mat0_L0'].uv_map == 'UVMap.001'
        assert mat['wc3_blend_family'] == importer.filter_mode_semantics(mode)
        expected_method = 'BLENDED' if mode in (2, 3, 4) else 'DITHERED'
        assert mat.surface_render_method == expected_method, (mode, mat.surface_render_method)
        importer.animate_material_layers(model, [mat], 1000 / 30)
        assert mat.node_tree.animation_data and mat.node_tree.animation_data.action
    mat, _ = build([layer(0, flags=1)])
    assert mat.node_tree.nodes.get('LayerEmission_Mat0_L0'), 'unshaded base must actually use emission'


def test_mesh_preserves_all_uv_sets():
    model = classes.WarCraft3Model()
    model.name = 'UVRegression'
    source = classes.WarCraft3Mesh()
    source.name = 'MultiUV'
    source.vertices = [(0, 0, 0), (1, 0, 0), (0, 1, 0)]
    source.triangles = [(0, 1, 2)]
    source.uvs = [(0, 0), (1, 0), (0, 1)]
    source.uv_sets = [source.uvs, [(0.2, 0.3), (0.4, 0.5), (0.6, 0.7)]]
    source.vertex_groups_ids = []
    model.meshes = [source]
    objects = importer.create_mesh_objects(model, classes.MDXImportProperties())
    mesh = objects[0].data
    assert len(mesh.uv_layers) == 2, 'CoordId requires all parsed UV sets, not only UV0'
    assert mesh.uv_layers[1].name == 'UVMap.001'
    assert abs(mesh.uv_layers[1].data[0].uv.x - 0.2) < 1e-6


def test_opaque_honors_geoset_visibility_without_texture_alpha():
    mat, _ = build([layer(0, 0.1)])
    nodes = mat.node_tree.nodes
    visibility = nodes.get('GeosetVisible_Mat0_L0')
    assert visibility and visibility.operation == 'GREATER_THAN', 'opaque geosets must still hide at GEOA alpha=0'
    assert abs(visibility.inputs[1].default_value - 0.004) < 1e-7
    links = mat.node_tree.links
    assert any(link.from_node.type == 'OBJECT_INFO' and link.to_node == visibility for link in links)
    assert not any(link.from_node.type == 'TEX_IMAGE' and link.to_node == visibility for link in links)
    assert nodes.get('OpaqueFade_Mat0_L0'), 'opaque layers must fade when combined alpha drops below .99'


def test_global_texture_cycle_preserves_endpoint():
    mat, model = build([layer(2, animated=True)])
    model.global_sequences = [6000]
    translation = track([(-1, 0, 0), (0, 0, 0)], (0, 6000))
    translation.global_sequence_id = 0
    model.texture_animations[0].translations = translation
    importer.animate_texture_animations(model, [mat], 1000 / 30)
    curves = list(importer._iter_action_fcurves(mat.node_tree.animation_data.action))
    curve = next(fc for fc in curves if fc.array_index == 0)
    assert abs(curve.evaluate(90) + 0.5) < 1e-6, 'global UV scroll must not lose its final key'
    assert abs(curve.keyframe_points[-1].co.y) < 1e-6, 'authored cycle endpoint must not be overwritten'
    assert len(curve.modifiers) == 1 and curve.modifiers[0].type == 'CYCLES'

def test_global_texture_cycle_uses_full_period_with_nonzero_first_key():
    mat, model = build([layer(2, animated=True)])
    model.global_sequences = [6000]
    translation = track([(0.0, 0, 0), (1.0, 0, 0)], times=(1000, 4000))
    translation.global_sequence_id = 0
    model.texture_animations[0].translations = translation
    importer.animate_texture_animations(model, [mat], 1000 / 30)
    curves = list(importer._iter_action_fcurves(mat.node_tree.animation_data.action))
    curve = next(fc for fc in curves if 'inputs[1].default_value' in fc.data_path and fc.array_index == 0)
    assert abs(curve.keyframe_points[0].co.x) < 1e-6, 'global cycle must start at zero'
    assert abs(curve.keyframe_points[-1].co.x - 180) < 1e-6
    for frame, expected in ((0, 1 / 3), (15, 1 / 6), (30, 0), (75, .5), (120, 1), (150, 2 / 3), (180, 1 / 3)):
        assert abs(curve.evaluate(frame) - expected) < 1e-5, (frame, curve.evaluate(frame), expected)
    # Global sequences evaluate time modulo their authored duration, not the span between keys.
    assert abs(curve.evaluate(30) - curve.evaluate(210)) < 1e-6, (
        'global cycle must repeat at 6000 ms even if the first key is later than zero',
        curve.evaluate(30), curve.evaluate(210))


def test_global_texture_cycle_step_and_single_key():
    for values, times, expected in (
            ([(0, 0, 0), (1, 0, 0)], (1000, 4000), ((0, 1), (15, 1), (30, 0), (119, 0), (120, 1), (210, 0))),
            ([(.25, 0, 0)], (2000,), ((0, .25), (60, .25), (180, .25), (240, .25)))):
        mat, model = build([layer(2, animated=True)])
        model.global_sequences = [6000]
        translation = track(values, times, interpolation_type=0)
        translation.global_sequence_id = 0
        model.texture_animations[0].translations = translation
        importer.animate_texture_animations(model, [mat], 1000 / 30)
        curve = next(fc for fc in importer._iter_action_fcurves(mat.node_tree.animation_data.action)
                     if fc.array_index == 0)
        for frame, value in expected:
            assert abs(curve.evaluate(frame) - value) < 1e-6, (frame, curve.evaluate(frame), value)


def test_global_texture_cycle_excludes_keys_outside_duration():
    mat, model = build([layer(2, animated=True)])
    model.global_sequences = [6000]
    translation = track([(99, 0, 0), (0, 0, 0), (1, 0, 0), (99, 0, 0)],
                        times=(-1000, 1000, 4000, 7000))
    translation.global_sequence_id = 0
    model.texture_animations[0].translations = translation
    importer.animate_texture_animations(model, [mat], 1000 / 30)
    curve = next(fc for fc in importer._iter_action_fcurves(mat.node_tree.animation_data.action)
                 if fc.array_index == 0)
    assert [round(point.co.x) for point in curve.keyframe_points] == [0, 30, 120, 180]
    assert abs(curve.evaluate(0) - 1 / 3) < 1e-6


def test_export_preserves_supported_base_filter_mode_without_payload():
    from io_scene_warcraft_3 import operators
    for mode in range(7):
        mat, _ = build([layer(mode, flags=1), layer(3, .2, flags=1)])
        policy = {}
        flat = operators._flatten_wc3_material(mat, material_policy=policy)
        if mode in (3, 4, 5, 6):
            assert flat is None, f'unsupported mode {mode} must not become ordinary alpha/PBR'
            assert not policy
            continue
        try:
            assert not any(key.startswith('wc3_') for key in flat.keys())
            assert policy[flat.name]['alphaMode'] == ('OPAQUE', 'MASK', 'BLEND')[mode]
            assert policy[flat.name]['unlit']
            assert next(n for n in flat.node_tree.nodes if n.type == 'UVMAP').uv_map == 'UVMap'
            if mode == 1:
                assert abs(policy[flat.name]['alphaCutoff'] - 75 / 255) < 1e-7
        finally:
            bpy.data.materials.remove(flat)
    # Legacy imported additive scenes must be omitted, never opaque-fallbacked.
    legacy, _ = build([layer(3, flags=1)])
    del legacy['wc3_filter_mode']
    assert operators._flatten_wc3_material(legacy) is None


def test_export_respects_imported_outline_tag():
    from io_scene_warcraft_3 import operators
    mat, _ = build([layer(2, flags=1)])
    obj = bpy.data.objects.new('TaggedOutlineTest', bpy.data.meshes.new('TaggedOutlineTest'))
    obj.data.materials.append(mat)
    obj['wc3_is_outline_shell'] = True
    assert operators._is_blender_obj_outline_shell(obj)


def main():
    tests = [test_alpha_key_has_real_binary_node, test_every_layer_has_own_texture_alpha_and_uv,
             test_alpha_blend_uses_continuous_transparency_not_dithering,
             test_all_modes_keep_culling_alpha_and_animation, test_mesh_preserves_all_uv_sets,
             test_opaque_honors_geoset_visibility_without_texture_alpha,
             test_global_texture_cycle_preserves_endpoint,
             test_global_texture_cycle_uses_full_period_with_nonzero_first_key,
             test_global_texture_cycle_step_and_single_key,
             test_global_texture_cycle_excludes_keys_outside_duration,
             test_export_preserves_supported_base_filter_mode_without_payload,
             test_export_respects_imported_outline_tag]
    failures = []
    for test in tests:
        try:
            test()
            print('PASS', test.__name__)
        except Exception as exc:
            failures.append(f'{test.__name__}: {exc}')
            print('FAIL', failures[-1])
    assert not failures, '\n'.join(failures)


if __name__ == '__main__':
    main()

import bpy
import bmesh
import os
import json
import struct
from . import classes
from . import constants
from . import parser
from . import importer
from . import utils
from bpy_extras import io_utils


GLB_MAGIC = 0x46546C67        # b'glTF'
JSON_CHUNK_TYPE = 0x4E4F534A  # b'JSON'
BIN_CHUNK_TYPE = 0x004E4942   # b'BIN\x00'


def postprocess_wc3_glb(glb_path, keep_animations=None, use_khr_emissive_strength=True):
    """
    Open an exported .glb file, parse its JSON chunk, enforce exact glTF 2.0 material
    properties (`alphaMode`, `alphaCutoff`, `doubleSided`, `pbrMetallicRoughness`,
    `emissiveTexture`, `emissiveFactor`, `KHR_materials_emissive_strength`)
    from each material's `extras`, and write the valid 4-byte-aligned .glb back to disk.
    """
    with open(glb_path, 'rb') as f:
        data = f.read()

    if len(data) < 20:
        return False

    magic, version, total_len = struct.unpack_from('<3I', data, 0)
    if magic != GLB_MAGIC or version != 2:
        return False

    offset = 12
    chunks = []
    json_obj = None
    json_chunk_idx = -1

    while offset + 8 <= len(data):
        chunk_len, chunk_type = struct.unpack_from('<2I', data, offset)
        offset += 8
        chunk_bytes = data[offset : offset + chunk_len]
        offset += chunk_len
        if chunk_type == JSON_CHUNK_TYPE and json_obj is None:
            json_str = chunk_bytes.decode('utf-8').rstrip(' \t\r\n\x00')
            json_obj = json.loads(json_str)
            json_chunk_idx = len(chunks)
        chunks.append([chunk_type, chunk_bytes])

    if json_obj is None or json_chunk_idx < 0:
        return False

    if keep_animations is not None:
        json_obj['animations'] = [a for a in json_obj.get('animations', [])
                                  if a.get('name') in keep_animations]

    extensions_used = set(json_obj.get('extensionsUsed', []))
    materials = json_obj.get('materials', [])

    for mat in materials:
        extras = mat.get('extras')
        if not isinstance(extras, dict):
            continue

        filter_mode = extras.get('wc3_filter_mode', None)
        if filter_mode is None:
            continue
        filter_mode = int(filter_mode)
        unshaded = bool(extras.get('wc3_unshaded', False))
        two_sided = bool(extras.get('wc3_two_sided', False))
        layer_alpha = float(extras.get('wc3_layer_alpha', 1.0))
        self_illum = float(extras.get('wc3_self_illum', 0.0))
        tint = extras.get('wc3_tint', [1.0, 1.0, 1.0, 1.0])
        if not isinstance(tint, (list, tuple)) or len(tint) < 4:
            tint = [1.0, 1.0, 1.0, layer_alpha]

        mat['doubleSided'] = bool(two_sided)

        pbr = mat.setdefault('pbrMetallicRoughness', {})
        pbr['metallicFactor'] = 0.0
        pbr['roughnessFactor'] = 0.85

        base_tex_info = pbr.get('baseColorTexture')
        emis_tex_info = mat.get('emissiveTexture')
        tex_info = base_tex_info or emis_tex_info

        if tex_info and 'baseColorTexture' not in pbr:
            pbr['baseColorTexture'] = dict(tex_info)

        if filter_mode == 0:
            mat['alphaMode'] = 'OPAQUE'
            mat.pop('alphaCutoff', None)
            pbr['baseColorFactor'] = [
                float(tint[0]),
                float(tint[1]),
                float(tint[2]),
                1.0
            ]
        elif filter_mode == 1:
            mat['alphaMode'] = 'MASK'
            mat['alphaCutoff'] = 0.5
            pbr['baseColorFactor'] = [
                float(tint[0]),
                float(tint[1]),
                float(tint[2]),
                1.0
            ]
        elif filter_mode == 2:
            mat['alphaMode'] = 'BLEND'
            mat.pop('alphaCutoff', None)
            pbr['baseColorFactor'] = [
                float(tint[0]),
                float(tint[1]),
                float(tint[2]),
                float(max(min(tint[3], 1.0), 0.05))
            ]
        elif filter_mode in (3, 4):
            mat['alphaMode'] = 'BLEND'
            mat['doubleSided'] = True
            mat.pop('alphaCutoff', None)
            # Additive layer: exact tint and layer alpha ride on baseColorFactor, the texture on emission.
            pbr['baseColorFactor'] = [
                float(tint[0]),
                float(tint[1]),
                float(tint[2]),
                float(layer_alpha)
            ]
            if tex_info:
                mat['emissiveTexture'] = dict(tex_info)
            mat['emissiveFactor'] = [1.0, 1.0, 1.0]
            if use_khr_emissive_strength:
                ext = mat.setdefault('extensions', {})
                ext['KHR_materials_emissive_strength'] = {'emissiveStrength': 1.0}
                extensions_used.add('KHR_materials_emissive_strength')
        elif filter_mode in (5, 6):
            mat['alphaMode'] = 'BLEND'
            mat['doubleSided'] = True
            mat.pop('alphaCutoff', None)
            pbr['baseColorFactor'] = [
                float(tint[0]),
                float(tint[1]),
                float(tint[2]),
                float(max(min(tint[3], 1.0), 0.05))
            ]

        if filter_mode not in (3, 4) and tex_info:
            if unshaded:
                mat['emissiveTexture'] = dict(tex_info)
                mat['emissiveFactor'] = [0.5, 0.5, 0.5]
            elif self_illum > 0.01:
                s_val = float(max(min(self_illum, 1.0), 0.0))
                mat['emissiveTexture'] = dict(tex_info)
                mat['emissiveFactor'] = [s_val, s_val, s_val]

    if extensions_used:
        json_obj['extensionsUsed'] = sorted(extensions_used)

    new_json_bytes = json.dumps(json_obj, separators=(',', ':')).encode('utf-8')
    pad_len = (4 - (len(new_json_bytes) % 4)) % 4
    if pad_len > 0:
        new_json_bytes += b' ' * pad_len

    chunks[json_chunk_idx][1] = new_json_bytes

    new_total_len = 12 + sum(8 + len(c[1]) for c in chunks)
    out = bytearray()
    out += struct.pack('<3I', GLB_MAGIC, 2, new_total_len)
    for c_type, c_bytes in chunks:
        out += struct.pack('<2I', len(c_bytes), c_type)
        out += c_bytes

    with open(glb_path, 'wb') as f:
        f.write(out)

    return True


def find_scene_armature(context):
    arm = utils.get_armature_from_context(context)
    if arm and arm.type == 'ARMATURE':
        return arm
    for obj in context.selected_objects:
        if obj.type == 'ARMATURE':
            return obj
    for obj in context.scene.objects:
        if obj.type == 'ARMATURE':
            return obj
    return None


class WarCraft3OperatorImportMDX(bpy.types.Operator, io_utils.ImportHelper):
    bl_idname = 'warcraft_3.import_mdx'
    bl_label = 'Import *.mdx / *.mdl'
    bl_description = 'Import *.mdx (binary) and *.mdl (text) files (3d models of WarCraft 3)'
    bl_options = {'UNDO'}

    filename_ext = '.mdx'
    filter_glob: bpy.props.StringProperty(default='*.mdx;*.mdl', options={'HIDDEN'})
    filepath: bpy.props.StringProperty(name='File Path', maxlen=1024, default='')
    textureSearchDir: bpy.props.StringProperty(
        name='Texture Folder',
        description='Optional directory to search for .blp / image textures',
        maxlen=1024,
        default='',
        subtype='DIR_PATH'
    )
    autoImportTextures: bpy.props.BoolProperty(
        name='Auto Import Textures (.blp)',
        description='Automatically find, convert and load .blp textures',
        default=True
    )
    importParticles: bpy.props.BoolProperty(
        name='Convert Particle Emitters',
        description='Convert Warcraft 3 ParticleEmitter2 into functional Blender particle systems',
        default=True
    )
    useCustomFPS: bpy.props.BoolProperty(name='Use Custom FPS', default=False)
    animationFPS: bpy.props.FloatProperty(name='Animation FPS', default=30.0, min=1.0, max=1000.0)
    globalScale: bpy.props.FloatProperty(
        name='Global Scale',
        default=0.03,
        min=0.0001,
        max=1000.0,
        description="Scale the model on import (0.03 is good for Warcraft III models)"
    )
    boneSize: bpy.props.FloatProperty(name='Bone Size', default=5.0, min=0.0001, max=1000.0)
    teamColor: bpy.props.FloatVectorProperty(
        name='Team Color',
        default=constants.TEAM_COLORS['RED'],
        min=0.0,
        max=1.0,
        size=3,
        subtype='COLOR',
        precision=3
    )
    setTeamColor: bpy.props.EnumProperty(
        items=[
            ('RED', 'Red', ''),
            ('DARK_BLUE', 'Dark Blue', ''),
            ('TURQUOISE', 'Turquoise', ''),
            ('VIOLET', 'Violet', ''),
            ('YELLOW', 'Yellow', ''),
            ('ORANGE', 'Orange', ''),
            ('GREEN', 'Green', ''),
            ('PINK', 'Pink', ''),
            ('GREY', 'Grey', ''),
            ('BLUE', 'Blue', ''),
            ('DARK_GREEN', 'Dark Green', ''),
            ('BROWN', 'Brown', ''),
            ('BLACK', 'Black', '')
        ],
        name='Set Team Color',
        update=utils.set_team_color_property,
        default='RED'
    )

    def draw(self, context):
        layout = self.layout
        layout.prop(self, 'autoImportTextures')
        if self.autoImportTextures:
            layout.prop(self, 'textureSearchDir')
        layout.prop(self, 'importParticles')

        layout.separator()
        split = layout.split(factor=0.9)
        subSplit = split.split(factor=0.5)
        subSplit.label(text='Team Color:')
        subSplit.prop(self, 'setTeamColor', text='')
        split.prop(self, 'teamColor', text='')
        layout.prop(self, 'globalScale')
        layout.prop(self, 'boneSize')
        layout.prop(self, 'useCustomFPS')
        if self.useCustomFPS:
            layout.prop(self, 'animationFPS')

    def execute(self, context):
        importProperties = classes.MDXImportProperties()
        importProperties.mdx_file_path = str(self.filepath)
        importProperties.texture_search_dir = str(self.textureSearchDir)
        importProperties.auto_import_textures = bool(self.autoImportTextures)
        importProperties.import_particles = bool(self.importParticles)
        importProperties.set_team_color = str(self.setTeamColor)
        importProperties.bone_size = float(self.boneSize)
        importProperties.use_custom_fps = bool(self.useCustomFPS)
        importProperties.fps = float(self.animationFPS)
        importProperties.global_scale = float(self.globalScale)
        importProperties.calculate_frame_time()
        try:
            parser.load_mdx(importProperties)
        except Exception as e:
            self.report({'ERROR'}, f"Failed to import MDX/MDL: {e}")
            import traceback
            traceback.print_exc()
            return {'CANCELLED'}

        for area in context.screen.areas:
            if area.type == 'VIEW_3D':
                for space in area.spaces:
                    if space.type == 'VIEW_3D':
                        space.shading.type = 'MATERIAL'

        return {'FINISHED'}

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}


class WarCraft3OperatorAddSequenceToArmature(bpy.types.Operator):
    bl_idname = 'warcraft_3.add_sequence_to_armature'
    bl_label = 'WarCraft 3 Add Sequence to Armature'
    bl_description = 'WarCraft 3 Add Sequence to Armature'
    bl_options = {'UNDO'}

    def execute(self, context):
        arm = find_scene_armature(context)
        if arm and arm.type == 'ARMATURE':
            warcraft3data = arm.data.warcraft_3
            sequence = warcraft3data.sequencesList.add()
            sequence.name = '#UNANIMATED'
        return {'FINISHED'}


class WarCraft3OperatorRemoveSequenceToArmature(bpy.types.Operator):
    bl_idname = 'warcraft_3.remove_sequence_to_armature'
    bl_label = 'WarCraft 3 Remove Sequence to Armature'
    bl_description = 'WarCraft 3 Remove Sequence to Armature'
    bl_options = {'UNDO'}

    def execute(self, context):
        arm = find_scene_armature(context)
        if arm and arm.type == 'ARMATURE':
            warcraft3data = arm.data.warcraft_3
            if 0 <= warcraft3data.sequencesListIndex < len(warcraft3data.sequencesList):
                warcraft3data.sequencesList.remove(warcraft3data.sequencesListIndex)
        return {'FINISHED'}


class WarCraft3OperatorUpdateBoneSettings(bpy.types.Operator):
    bl_idname = 'warcraft_3.update_bone_settings'
    bl_label = 'WarCraft 3 Update Bone Settings'
    bl_description = 'WarCraft 3 Update Bone Settings'
    bl_options = {'UNDO'}

    def execute(self, context):
        arm = find_scene_armature(context)
        if arm and arm.type == 'ARMATURE':
            for bone in arm.data.bones:
                nodeType = getattr(bone.warcraft_3, 'nodeType', None)
                if not nodeType:
                    continue
                collection_name = nodeType.lower() + 's'
                bone_collection = arm.data.collections.get(collection_name)
                if not bone_collection:
                    if nodeType in {'BONE', 'ATTACHMENT', 'COLLISION_SHAPE', 'EVENT', 'HELPER', 'EMITTER', 'RIBBON', 'LIGHT'}:
                        bone_collection = arm.data.collections.new(collection_name)
                if bone_collection:
                    bone_collection.assign(bone)
        return {'FINISHED'}


class WarCraft3OperatorPushToNLA(bpy.types.Operator):
    bl_idname = 'warcraft_3.push_to_nla'
    bl_label = 'Push All Sequences to NLA'
    bl_description = 'Create NLA tracks for each animation sequence so they are easily accessible in the NLA Editor and exportable to glTF/Godot'
    bl_options = {'UNDO'}

    includeUnanimated: bpy.props.BoolProperty(
        name='Include #UNANIMATED Track',
        default=False
    )

    def execute(self, context):
        arm = find_scene_armature(context)
        if not arm:
            self.report({'WARNING'}, "No Warcraft 3 armature found")
            return {'CANCELLED'}
        if not arm.animation_data:
            arm.animation_data_create()

        wc3 = getattr(arm.data, 'warcraft_3', None)
        if not wc3 or not wc3.sequencesList:
            self.report({'WARNING'}, "No animation sequences found on armature")
            return {'CANCELLED'}

        for track in list(arm.animation_data.nla_tracks):
            arm.animation_data.nla_tracks.remove(track)
        for child in arm.children:
            if child.animation_data:
                for track in list(child.animation_data.nla_tracks):
                    child.animation_data.nla_tracks.remove(track)
                if child.type == 'MESH':
                    child.animation_data.action = None

        created = 0
        for seq in wc3.sequencesList:
            if not seq.name:
                continue
            if seq.name == '#UNANIMATED' and not self.includeUnanimated:
                continue
            act = bpy.data.actions.get(seq.name)
            if not act:
                for a in bpy.data.actions:
                    if a.get('wc3_armature_name') == arm.name and a.get('wc3_sequence_name') == seq.name and not a.get('wc3_object_name'):
                        act = a
                        break
            if not act:
                continue
            track = arm.animation_data.nla_tracks.new()
            track.name = seq.name
            start_frame = int(round(act.frame_range[0])) if hasattr(act, 'frame_range') else 0
            strip = track.strips.new(seq.name, start_frame, act)
            if hasattr(strip, 'action_slot') and strip.action_slot is None:
                if hasattr(strip, 'action_suitable_slots') and len(strip.action_suitable_slots) > 0:
                    strip.action_slot = strip.action_suitable_slots[0]
                elif hasattr(act, 'slots') and len(act.slots) > 0:
                    strip.action_slot = act.slots[0]
            track.mute = False
            created += 1

        self.report({'INFO'}, f"Pushed {created} animation sequences to NLA tracks on {arm.name}")
        return {'FINISHED'}


def _additive_mask_image(img):
    """Copy `img` with alpha replaced by its own luminance.

    glTF has no additive mode, and a WarCraft 3 additive layer ignores its alpha channel
    (it is usually opaque black outside the glow). Without this an engine that only knows
    alpha blending paints those dark regions over the scene instead of adding light.
    """
    name = img.name + '_addmask'
    derived = bpy.data.images.get(name)
    if derived is not None:
        return derived
    width, height = max(int(img.size[0]), 1), max(int(img.size[1]), 1)
    derived = bpy.data.images.new(name, width, height, alpha=True)
    derived.colorspace_settings.name = img.colorspace_settings.name
    src = img.pixels[:]
    rgba = list(zip(src[0::4], src[1::4], src[2::4]))
    derived.pixels[:] = [value for r, g, b in rgba
                         for value in (r, g, b, min(r * 0.299 + g * 0.587 + b * 0.114, 1.0))]
    return derived


def _flatten_wc3_material(src, obj_color=(1.0, 1.0, 1.0, 1.0)):
    """
    Build a Lossless glTF material preserving exact WC3 data in `extras`:
    - Base Color = texture (tinted if obj_color is not white)
    - Alpha = texture.Alpha * layer_alpha (NO SQUARING, NO FAKE ALPHA!)
    - Emission Color = texture.Color with strength 1.0 for additive/unshaded
    - `extras`: full WC3 parameters (wc3_blend, wc3_filter_mode, wc3_layer_alpha, wc3_tint, wc3_unshaded, wc3_two_sided)
    """
    if not src or not src.use_nodes:
        return None
    nodes = src.node_tree.nodes
    img = None
    for n in nodes:
        if n.type == 'TEX_IMAGE' and n.image:
            img = n.image
            break
    if img is None:
        return None

    filter_mode = int(src.get('wc3_filter_mode', 0))
    unshaded = bool(src.get('wc3_unshaded', False))
    two_sided = bool(src.get('wc3_two_sided', not src.use_backface_culling))
    is_additive = (filter_mode in (3, 4))
    # Explicit source metadata is authoritative. An unshaded opaque base plus
    # an additive overlay also has ADD_SHADER and no Principled preview node.
    if not is_additive and 'wc3_filter_mode' not in src:
        has_add = any(n.type == 'ADD_SHADER' for n in nodes)
        has_bsdf = any(n.type == 'BSDF_PRINCIPLED' for n in nodes)
        if has_add and not has_bsdf:
            is_additive = True
            filter_mode = 3

    flat = bpy.data.materials.new('GLTF_' + src.name)
    flat.use_nodes = True
    fn = flat.node_tree.nodes
    fl = flat.node_tree.links
    fn.clear()

    out = fn.new('ShaderNodeOutputMaterial')
    out.location = (400, 0)
    bsdf = fn.new('ShaderNodeBsdfPrincipled')
    bsdf.location = (100, 0)
    if 'Roughness' in bsdf.inputs:
        bsdf.inputs['Roughness'].default_value = 0.85
    if 'Metallic' in bsdf.inputs:
        bsdf.inputs['Metallic'].default_value = 0.0
    if 'Specular IOR Level' in bsdf.inputs:
        bsdf.inputs['Specular IOR Level'].default_value = 0.0

    tex = fn.new('ShaderNodeTexImage')
    tex.image = _additive_mask_image(img) if is_additive else img
    tex.location = (-350, 0)

    tint_rgb = (float(obj_color[0]), float(obj_color[1]), float(obj_color[2]))
    obj_a = float(obj_color[3]) if len(obj_color) > 3 else 1.0
    src_a = float(src.get('wc3_layer_alpha', 1.0))
    layer_alpha = src_a * obj_a

    is_tinted = abs(tint_rgb[0] - 1.0) + abs(tint_rgb[1] - 1.0) + abs(tint_rgb[2] - 1.0) > 0.01

    if is_tinted:
        mix = fn.new('ShaderNodeMix')
        mix.data_type = 'RGBA'
        mix.blend_type = 'MULTIPLY'
        mix.inputs[6].default_value = (tint_rgb[0], tint_rgb[1], tint_rgb[2], 1.0)
        fl.new(tex.outputs['Color'], mix.inputs[7])
        fl.new(mix.outputs[2], bsdf.inputs['Base Color'])
    else:
        fl.new(tex.outputs['Color'], bsdf.inputs['Base Color'])

    # Alpha: exact texture alpha * layer alpha (NO SQUARING!)
    if layer_alpha < 0.999:
        mul = fn.new('ShaderNodeMath')
        mul.operation = 'MULTIPLY'
        mul.location = (-100, -150)
        mul.inputs[1].default_value = layer_alpha
        fl.new(tex.outputs['Alpha'], mul.inputs[0])
        fl.new(mul.outputs['Value'], bsdf.inputs['Alpha'])
    elif filter_mode == 1:
        rnd = fn.new('ShaderNodeMath')
        rnd.operation = 'ROUND'
        fl.new(tex.outputs['Alpha'], rnd.inputs[0])
        fl.new(rnd.outputs['Value'], bsdf.inputs['Alpha'])
    else:
        fl.new(tex.outputs['Alpha'], bsdf.inputs['Alpha'])

    # Emission for unshaded or additive
    if is_additive or unshaded:
        fl.new(tex.outputs['Color'], bsdf.inputs['Emission Color'])
        bsdf.inputs['Emission Strength'].default_value = 1.0

    fl.new(bsdf.outputs['BSDF'], out.inputs['Surface'])

    flat.use_backface_culling = False if (two_sided or is_additive) else True
    if is_additive or filter_mode in (2, 5, 6):
        if hasattr(flat, 'blend_method'): flat.blend_method = 'BLEND'
        if hasattr(flat, 'surface_render_method'): flat.surface_render_method = 'BLENDED'
    elif filter_mode == 1:
        if hasattr(flat, 'blend_method'): flat.blend_method = 'CLIP'
        if hasattr(flat, 'alpha_threshold'): flat.alpha_threshold = 0.5

    flat['wc3_layer_index'] = 0
    flat['wc3_filter_mode'] = int(filter_mode)
    flat['wc3_blend'] = importer.FILTER_MODE_NAMES.get(filter_mode, 'additive' if is_additive else 'blend')
    flat['wc3_layer_alpha'] = float(layer_alpha)
    flat['wc3_tint'] = [float(tint_rgb[0]), float(tint_rgb[1]), float(tint_rgb[2]), float(layer_alpha)]
    flat['wc3_unshaded'] = bool(unshaded or is_additive)
    flat['wc3_two_sided'] = bool(two_sided or is_additive)
    return flat


def _flatten_wc3_sec_layer(tex_img, sec_info, obj_color, mat_name="GLTF_Sec"):
    """Build a glTF material for a secondary material layer (layer > 1) in lossless mode."""
    flat = bpy.data.materials.new(mat_name)
    flat.use_nodes = True
    fn = flat.node_tree.nodes
    fl = flat.node_tree.links
    fn.clear()

    out = fn.new('ShaderNodeOutputMaterial')
    out.location = (400, 0)
    bsdf = fn.new('ShaderNodeBsdfPrincipled')
    bsdf.location = (100, 0)
    if 'Roughness' in bsdf.inputs: bsdf.inputs['Roughness'].default_value = 0.85
    if 'Metallic' in bsdf.inputs: bsdf.inputs['Metallic'].default_value = 0.0
    if 'Specular IOR Level' in bsdf.inputs: bsdf.inputs['Specular IOR Level'].default_value = 0.0

    filter_mode = int(sec_info.get('filter_mode', 3))

    tex = fn.new('ShaderNodeTexImage')
    tex.image = _additive_mask_image(tex_img) if filter_mode in (3, 4) else tex_img
    tex.location = (-350, 0)

    fl.new(tex.outputs['Color'], bsdf.inputs['Base Color'])

    sec_alpha = float(sec_info.get('alpha', 1.0))
    obj_a = float(obj_color[3]) if len(obj_color) > 3 else 1.0
    effective_alpha = sec_alpha * obj_a

    if effective_alpha < 0.999:
        mul = fn.new('ShaderNodeMath')
        mul.operation = 'MULTIPLY'
        mul.location = (-100, -150)
        mul.inputs[1].default_value = effective_alpha
        fl.new(tex.outputs['Alpha'], mul.inputs[0])
        fl.new(mul.outputs['Value'], bsdf.inputs['Alpha'])
    else:
        fl.new(tex.outputs['Alpha'], bsdf.inputs['Alpha'])

    is_additive = filter_mode in (3, 4)
    is_unshaded = bool(sec_info.get('unshaded', False)) or is_additive
    if is_additive or is_unshaded:
        fl.new(tex.outputs['Color'], bsdf.inputs['Emission Color'])
        bsdf.inputs['Emission Strength'].default_value = 1.0

    fl.new(bsdf.outputs['BSDF'], out.inputs['Surface'])

    flat.use_backface_culling = False
    if hasattr(flat, 'blend_method'): flat.blend_method = 'BLEND'
    if hasattr(flat, 'surface_render_method'): flat.surface_render_method = 'BLENDED'

    flat['wc3_layer_index'] = int(sec_info.get('layer_index', 1))
    flat['wc3_filter_mode'] = filter_mode
    flat['wc3_blend'] = importer.FILTER_MODE_NAMES.get(filter_mode, 'additive' if is_additive else 'blend')
    flat['wc3_layer_alpha'] = float(sec_alpha)
    flat['wc3_tint'] = [float(obj_color[0]), float(obj_color[1]), float(obj_color[2]), float(effective_alpha)]
    flat['wc3_unshaded'] = bool(is_unshaded)
    flat['wc3_two_sided'] = bool(sec_info.get('two_sided', True))
    return flat


def _is_blender_obj_halo_cloud(obj):
    """
    Check if a Blender Mesh Object is a stacked additive halo quad cloud (like Geoset 17 in
    HeroMoonPriestess: 84 vertices = 21 disconnected 4-vertex quads with an Additive material).
    Works both on newly imported models (`wc3_is_halo_cloud`) and existing `.blend` scenes.
    """
    if bool(obj.get('wc3_is_halo_cloud', False)):
        return True
    mesh = getattr(obj, 'data', None)
    if not mesh or not hasattr(mesh, 'vertices') or not hasattr(mesh, 'polygons'):
        return False
    v_cnt = len(mesh.vertices)
    p_cnt = len(mesh.polygons)
    if v_cnt >= 16 and (v_cnt % 4 == 0) and p_cnt == (v_cnt // 2):
        for slot in obj.material_slots:
            mat = slot.material
            if not mat:
                continue
            if mat.get('wc3_filter_mode') in (3, 4):
                return True
            if mat.use_nodes and mat.node_tree:
                n_types = {n.type for n in mat.node_tree.nodes}
                if 'ADD_SHADER' in n_types and 'BSDF_PRINCIPLED' not in n_types:
                    return True
    return False


def _is_blender_obj_outline_shell(obj):
    """
    Check if a Blender Mesh Object is an inverted-hull toon outline shell (like Geosets 10, 11, 12, 13
    in HeroMoonPriestess). Works both on newly imported models (`wc3_is_outline_shell`) and existing
    `.blend` scenes.
    """
    if bool(obj.get('wc3_is_outline_shell', False)):
        return True
    for slot in obj.material_slots:
        mat = slot.material
        if not mat:
            continue
        if not mat.use_backface_culling:
            continue
        is_blend = (
            mat.get('wc3_filter_mode') == 2
            or getattr(mat, 'blend_method', '') == 'BLEND'
            or getattr(mat, 'surface_render_method', '') == 'BLENDED'
        )
        if is_blend and mat.use_nodes and mat.node_tree:
            # Check if it's a single-texture unshaded blend shell with backface culling enabled
            tex_nodes = [n for n in mat.node_tree.nodes if n.type == 'TEX_IMAGE' and n.image]
            bsdf_nodes = [n for n in mat.node_tree.nodes if n.type == 'BSDF_PRINCIPLED']
            if len(tex_nodes) == 1 and len(bsdf_nodes) == 1:
                bsdf = bsdf_nodes[0]
                emis_in = bsdf.inputs.get('Emission Color') if hasattr(bsdf.inputs, 'get') else None
                if bool(mat.get('wc3_unshaded', False)) or (emis_in and getattr(emis_in, 'is_linked', False)):
                    return True
    return False


def _prepare_export_meshes(context, arm, export_set):
    """
    Industry-standard Lossless export preparation:
    1. Emitters -> Empty markers parented to bones with full particle extras.
    2. Multi-layer Geosets -> Multi-primitive mesh (1 geoset -> N primitives in glTF!).
    3. Materials -> Exact WC3 properties (no fake alpha, no squaring, exact layerAlpha in extras).
    """
    swaps = []
    temp_materials = []
    temp_meshes = []
    temp_empties = []
    by_key = {}

    for child in list(arm.children):
        if child.name.startswith('W3_Inst_'):
            continue
        if child.name.startswith('W3_Emitter_'):
            empty = bpy.data.objects.new(child.name, None)
            empty.parent = arm
            empty.parent_type = child.parent_type
            empty.parent_bone = child.parent_bone
            empty.location = child.location
            empty.rotation_euler = child.rotation_euler
            empty.scale = child.scale
            for k, v in child.items():
                if not k.startswith('_'):
                    empty[k] = v
            context.scene.collection.objects.link(empty)
            export_set.add(empty)
            temp_empties.append(empty)

    for obj in list(export_set):
        if obj.type != 'MESH':
            continue

        orig_mesh = obj.data
        if not orig_mesh or not obj.material_slots:
            continue

        src = obj.material_slots[0].material
        if not src or not src.use_nodes:
            continue

        col = tuple(obj.color) if hasattr(obj, 'color') else (1.0, 1.0, 1.0, 1.0)
        sec_layers = src.get('wc3_sec_layers', [])

        key0 = (src.name, "L0", round(col[0], 3), round(col[1], 3), round(col[2], 3), round(col[3], 3))
        flat0 = by_key.get(key0)
        if flat0 is None:
            flat0 = _flatten_wc3_material(src, col)
            by_key[key0] = flat0
            if flat0:
                temp_materials.append(flat0)

        if not sec_layers:
            if flat0:
                slot = obj.material_slots[0]
                swaps.append((obj, 0, slot.material))
                slot.material = flat0
                obj['wc3_blend'] = flat0.get('wc3_blend', 'none')
                obj['wc3_color'] = [float(c) for c in col]
        else:
            copy_mesh = orig_mesh.copy()
            copy_mesh.materials.clear()
            copy_mesh.materials.append(flat0 if flat0 else src)

            sec_mats = []
            for sec_idx, sec_info in enumerate(sec_layers, start=1):
                sec_tex_name = sec_info.get('tex_name', '')
                sec_img = bpy.data.images.get(sec_tex_name)
                if not sec_img:
                    continue
                sec_key = (src.name, f"L{sec_idx}", sec_img.name, round(col[0], 3), round(col[1], 3), round(col[2], 3))
                sec_flat = by_key.get(sec_key)
                if sec_flat is None:
                    sec_flat = _flatten_wc3_sec_layer(sec_img, sec_info, col, mat_name=f"GLTF_{src.name}_L{sec_idx}")
                    by_key[sec_key] = sec_flat
                    if sec_flat:
                        temp_materials.append(sec_flat)
                if sec_flat:
                    copy_mesh.materials.append(sec_flat)
                    sec_mats.append((len(copy_mesh.materials) - 1, sec_flat))

            if sec_mats:
                bm = bmesh.new()
                bm.from_mesh(copy_mesh)
                base_geom = bm.faces[:] + bm.verts[:] + bm.edges[:]
                for slot_idx, _ in sec_mats:
                    dup = bmesh.ops.duplicate(bm, geom=base_geom)
                    dup_faces = [e for e in dup['geom'] if isinstance(e, bmesh.types.BMFace)]
                    for f in dup_faces:
                        f.material_index = slot_idx
                bm.to_mesh(copy_mesh)
                bm.free()

            obj.data = copy_mesh
            temp_meshes.append((obj, orig_mesh, copy_mesh))
            # Legacy migration can preserve an OBJECT override when its shared
            # DATA slot no longer contains the authoritative source. That
            # override would mask the flattened base material on this mesh copy.
            base_slot = obj.material_slots[0] if obj.material_slots else None
            if base_slot and base_slot.link == 'OBJECT' and flat0:
                swaps.append((obj, 0, base_slot.material))
                base_slot.material = flat0
            obj['wc3_blend'] = flat0.get('wc3_blend', 'none') if flat0 else 'none'
            obj['wc3_color'] = [float(c) for c in col]

    return swaps, temp_materials, temp_meshes, temp_empties


def _export_glb_core(operator, context):
    from . import particles, color_preview
    with particles.suspend_updates(), color_preview.suspend_for_export(context.scene):
        return _export_glb_core_impl(operator, context)


def _export_glb_core_impl(operator, context):
    print(f"[_export_glb_core] filepath='{operator.filepath}'")
    arm = find_scene_armature(context)
    if not arm:
        operator.report({'ERROR'}, "No Armature found in scene to export")
        return {'CANCELLED'}

    context.view_layer.objects.active = arm

    for obj in context.scene.objects:
        if obj.type == 'MESH':
            for mod in obj.modifiers:
                if mod.type == 'ARMATURE' and mod.object == arm:
                    if obj.parent != arm:
                        obj.parent = arm
                        obj.matrix_parent_inverse = arm.matrix_world.inverted()

    export_set = {arm}
    for child in list(arm.children):
        if child.name.startswith('W3_Inst_') or child.name.startswith('W3_Emitter_'):
            continue
        if child.type == 'MESH':
            if getattr(operator, 'skipHiddenSpellMeshes', True) and float(child.get('wc3_max_alpha', 1.0)) < 0.02:
                continue
            if getattr(operator, 'skipOutlineShells', False) and _is_blender_obj_outline_shell(child):
                continue
            if getattr(operator, 'skipStackedHaloClouds', False) and _is_blender_obj_halo_cloud(child):
                continue
            export_set.add(child)
        elif getattr(operator, 'exportCamerasAndLights', False) and child.type in {'CAMERA', 'LIGHT', 'EMPTY'}:
            export_set.add(child)

    saved_action = arm.animation_data.action if arm.animation_data else None

    # Remove temporary #UNANIMATED action if present so only real sequences export
    unanim = bpy.data.actions.get('#UNANIMATED')
    if unanim:
        try:
            bpy.data.actions.remove(unanim)
        except Exception:
            pass

    swaps = []
    temp_materials = []
    temp_meshes = []
    temp_empties = []

    swaps, temp_materials, temp_meshes, temp_empties = _prepare_export_meshes(context, arm, export_set)

    bpy.ops.object.select_all(action='DESELECT')
    for obj in export_set:
        obj.select_set(True)
    context.view_layer.objects.active = arm

    # ACTIONS mode exports every action in the .blend, including sequences of other
    # models in the file, so keep only the ones tagged for the armature being exported.
    keep_animations = [a.name for a in bpy.data.actions if a.get('wc3_armature_name') == arm.name]

    try:
        bpy.ops.export_scene.gltf(
            filepath=operator.filepath,
            export_format='GLB',
            use_selection=True,
            export_animation_mode='ACTIONS' if getattr(operator, 'exportAllActions', True) else 'ACTIVE_ACTIONS',
            export_anim_slide_to_zero=True,
            export_optimize_animation_size=False,
            export_image_format='AUTO',
            export_materials='EXPORT',
            export_cameras=bool(getattr(operator, 'exportCamerasAndLights', False)),
            export_apply=False,
            export_extras=True,
        )
        postprocess_wc3_glb(operator.filepath, keep_animations=keep_animations,
                            use_khr_emissive_strength=True)
        operator.report({'INFO'}, f"Successfully exported GLB: {os.path.basename(operator.filepath)}")
        result = {'FINISHED'}
    except Exception as e:
        operator.report({'ERROR'}, f"Failed to export GLB: {e}")
        import traceback
        traceback.print_exc()
        result = {'CANCELLED'}
    finally:
        if arm.animation_data and saved_action:
            arm.animation_data.action = saved_action
        for obj, idx, src in swaps:
            try:
                obj.material_slots[idx].material = src
            except Exception:
                pass
        for obj, orig_mesh, copy_mesh in temp_meshes:
            try:
                obj.data = orig_mesh
                bpy.data.meshes.remove(copy_mesh, do_unlink=True)
            except Exception:
                pass
        for tmp_mat in temp_materials:
            try:
                bpy.data.materials.remove(tmp_mat, do_unlink=True)
            except Exception:
                pass
        for empty in temp_empties:
            try:
                bpy.data.objects.remove(empty, do_unlink=True)
            except Exception:
                pass
        for img in [i for i in bpy.data.images if i.name.endswith('_addmask') and i.users == 0]:
            try:
                bpy.data.images.remove(img)
            except Exception:
                pass

    return result


class WARCRAFT_3_OT_export_glb(bpy.types.Operator, io_utils.ExportHelper):
    bl_idname = 'warcraft_3.export_glb'
    bl_label = 'WarCraft 3 (.glb)'
    bl_description = 'Export one engine-ready glTF 2.0 file: per-layer primitives, PBR emissive glow, every animation sequence and emitter marker nodes for Godot, Unity and Unreal'
    bl_options = {'UNDO'}

    filename_ext = '.glb'
    filter_glob: bpy.props.StringProperty(default='*.glb', options={'HIDDEN'})
    filepath: bpy.props.StringProperty(name='File Path', maxlen=1024, default='')

    exportAllActions: bpy.props.BoolProperty(
        name='Export All Animation Sequences',
        description='Export all model sequences as separate animations for Godot AnimationPlayer & Blender',
        default=True
    )
    skipStackedHaloClouds: bpy.props.BoolProperty(
        name='Exclude Stacked Additive Halo Quads',
        description='Exclude Geosets composed of dozens of intersecting Additive Halo Quads',
        default=False
    )
    skipOutlineShells: bpy.props.BoolProperty(
        name='Exclude Inverted-Hull Rim Shells',
        description='Exclude inverted-hull toon outline shell Geosets',
        default=True
    )
    skipHiddenSpellMeshes: bpy.props.BoolProperty(
        name='Exclude Hidden / Unanimated Effect Meshes',
        description='Exclude Geosets whose alpha is 0 across all animations',
        default=True
    )
    exportCamerasAndLights: bpy.props.BoolProperty(
        name='Export WC3 Portrait Cameras & Lights',
        description='Include WarCraft 3 portrait camera and light objects in the exported .glb',
        default=False
    )

    def execute(self, context):
        return _export_glb_core(self, context)

    def invoke(self, context, event):
        arm = find_scene_armature(context)
        if arm:
            safe_name = "".join(c for c in arm.name.replace(' Nodes', '') if c.isalnum() or c in ('_', '-'))
            if not safe_name:
                safe_name = "warcraft_model"
            self.filepath = safe_name + ".glb"
        return super().invoke(context, event)


WarCraft3OperatorExportGLB = WARCRAFT_3_OT_export_glb


class WarCraft3OperatorCleanBoneShapes(bpy.types.Operator):
    bl_idname = 'warcraft_3.clean_bone_shapes'
    bl_label = 'Fix glTF Display (Hide Spheres)'
    bl_description = 'Remove Icosphere bone shapes created by Blender when re-importing glTF, fix EEVEE Next BLENDED materials, and populate sequence list from NLA tracks'
    bl_options = {'UNDO'}

    def execute(self, context):
        cleaned_bones = 0
        arm = find_scene_armature(context)
        armatures = [arm] if arm else [o for o in context.scene.objects if o.type == 'ARMATURE']

        for a in armatures:
            a.data.display_type = 'STICK'
            for b in a.pose.bones:
                if b.custom_shape:
                    b.custom_shape = None
                    cleaned_bones += 1

            if hasattr(a.data, 'warcraft_3') and a.animation_data and a.animation_data.nla_tracks:
                wc3 = a.data.warcraft_3
                if len(wc3.sequencesList) == 0:
                    for track in a.animation_data.nla_tracks:
                        if track.strips:
                            strip = track.strips[0]
                            if strip.action:
                                item = wc3.sequencesList.add()
                                item.name = track.name
                                item.action_name = strip.action.name
                    if len(wc3.sequencesList) > 0:
                        wc3.sequencesListIndex = 0

        for obj in list(bpy.data.objects):
            if obj.type == 'MESH' and 'icosphere' in obj.name.lower():
                in_use = any(b.custom_shape == obj for a in bpy.data.objects if a.type == 'ARMATURE' for b in a.pose.bones)
                if not in_use:
                    bpy.data.objects.remove(obj, do_unlink=True)
            elif obj.type == 'MESH':
                for slot in obj.material_slots:
                    mat = slot.material
                    if mat and mat.get('wc3_filter_mode', 0) >= 2:
                        if hasattr(mat, 'surface_render_method'):
                            mat.surface_render_method = 'BLENDED'

        for area in context.screen.areas:
            if area.type == 'VIEW_3D':
                for space in area.spaces:
                    if space.type == 'VIEW_3D' and space.shading.type == 'SOLID':
                        space.shading.type = 'MATERIAL'

        self.report({'INFO'}, f"Cleaned {cleaned_bones} bone shapes and restored animation list!")
        return {'FINISHED'}


class WarCraft3OperatorConvertParticles(bpy.types.Operator):
    bl_idname = 'warcraft_3.convert_particle_emitters'
    bl_label = 'Convert WC3 Particle Emitters'
    bl_description = 'Convert or rebuild Warcraft 3 ParticleEmitter2 into functional Blender particle systems'
    bl_options = {'UNDO'}

    def execute(self, context):
        arm = find_scene_armature(context)
        if not arm or arm.type != 'ARMATURE':
            self.report({'WARNING'}, "No WarCraft 3 armature found")
            return {'CANCELLED'}

        model = importer.WC3_EMITTERS_CACHE.get(arm.name)
        if not model or not hasattr(model, 'nodes'):
            self.report({'WARNING'}, 'Re-import the MDX/MDL to rebuild its particle preview')
            return {'CANCELLED'}
        bone_names = [b.name for b in arm.data.bones]
        g_scale = arm.get('wc3_global_scale', 0.03)
        col = bpy.data.collections.get(arm.get('wc3_particle_collection', ''))
        if col:
            for obj in list(col.objects):
                bpy.data.objects.remove(obj, do_unlink=True)
            bpy.data.collections.remove(col)
        created = importer.create_particle_emitter_systems(
            model, arm, bone_names, model.bpy_images, g_scale)
        from . import particles
        particles.update_scene(context.scene)
        self.report({'INFO'}, f"Converted {len(created)} particle emitter systems in 'WarCraft 3 Particles' collection")
        return {'FINISHED'}


class WarCraft3OperatorToggleParticles(bpy.types.Operator):
    bl_idname = 'warcraft_3.toggle_particles'
    bl_label = 'Toggle Particle Visibility'
    bl_description = 'Show or hide the WarCraft 3 Particles collection in viewport'
    bl_options = {'UNDO'}

    def execute(self, context):
        arm = find_scene_armature(context)
        col = bpy.data.collections.get(arm.get('wc3_particle_collection', 'WarCraft 3 Particles')) if arm else None
        if not col:
            self.report({'WARNING'}, "No 'WarCraft 3 Particles' collection found")
            return {'CANCELLED'}
        col.hide_viewport = not col.hide_viewport
        col.hide_render = col.hide_viewport
        status = "Hidden" if col.hide_viewport else "Visible"
        self.report({'INFO'}, f"WarCraft 3 Particles is now {status}")
        return {'FINISHED'}

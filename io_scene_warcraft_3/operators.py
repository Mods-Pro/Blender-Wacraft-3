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


def postprocess_wc3_glb(glb_path, keep_animations=None, use_khr_emissive_strength=True,
                        material_policy=None, animation_names=None):
    """Apply transient standard policy and clip filtering; write aligned GLB.

    The historical name/third argument remain compatible. Source extras are
    never consulted: policy is an in-memory map keyed by exported material name.
    """
    with open(glb_path, 'rb') as stream:
        data = stream.read()
    if len(data) < 20:
        return False
    magic, version, total_len = struct.unpack_from('<3I', data)
    if magic != GLB_MAGIC or version != 2 or total_len != len(data):
        return False
    chunks, json_obj, json_index, offset = [], None, -1, 12
    while offset + 8 <= len(data):
        length, kind = struct.unpack_from('<2I', data, offset)
        offset += 8
        if length % 4 or offset + length > len(data):
            return False
        chunk = data[offset:offset + length]
        offset += length
        if kind == JSON_CHUNK_TYPE and json_obj is None:
            json_obj = json.loads(chunk.decode('utf8').rstrip(' \t\r\n\x00'))
            json_index = len(chunks)
        chunks.append([kind, chunk])
    if json_obj is None or offset != len(data):
        return False
    if keep_animations is not None:
        keep = set(keep_animations)
        clips = [a for a in json_obj.get('animations', []) if a.get('name') in keep]
        if clips:
            json_obj['animations'] = clips
        else:
            json_obj.pop('animations', None)
    for clip in json_obj.get('animations', []):
        if clip.get('name') in (animation_names or {}):
            clip['name'] = animation_names[clip['name']]
    used = set(json_obj.get('extensionsUsed', []))
    for mat in json_obj.get('materials', []):
        policy = (material_policy or {}).get(mat.get('name'))
        if policy is None:
            continue  # Ordinary Blender PBR materials are not coerced.
        mat['alphaMode'] = policy['alphaMode']
        mat['doubleSided'] = policy['doubleSided']
        if policy['alphaMode'] == 'MASK':
            mat['alphaCutoff'] = policy.get('alphaCutoff', 75 / 255)
        else:
            mat.pop('alphaCutoff', None)
        pbr = mat.setdefault('pbrMetallicRoughness', {})
        pbr.update(baseColorFactor=list(policy['baseColorFactor']), metallicFactor=0.0, roughnessFactor=0.85)
        if policy.get('unlit'):
            mat.setdefault('extensions', {})['KHR_materials_unlit'] = {}
            used.add('KHR_materials_unlit')
    if used:
        json_obj['extensionsUsed'] = sorted(used)

    def strip_extras(value):
        if isinstance(value, dict):
            value.pop('extras', None)
            for child in value.values():
                strip_extras(child)
        elif isinstance(value, list):
            for child in value:
                strip_extras(child)
    strip_extras(json_obj)
    chunk = json.dumps(json_obj, separators=(',', ':')).encode('utf8')
    chunks[json_index][1] = chunk + b' ' * (-len(chunk) % 4)
    out = bytearray(struct.pack('<3I', GLB_MAGIC, 2, 12 + sum(8 + len(c[1]) for c in chunks)))
    for kind, chunk in chunks:
        out += struct.pack('<2I', len(chunk), kind) + chunk
    with open(glb_path, 'wb') as stream:
        stream.write(out)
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


def _wc3_material_mode(src):
    """Identify imported/legacy WC3 materials, not ordinary custom-property users."""
    if src is None:
        return None
    if 'wc3_filter_mode' in src:
        return int(src['wc3_filter_mode'])
    if not any(key in src for key in ('wc3_layer_alpha', 'wc3_sec_layers', 'wc3_mat_index', 'wc3_unshaded')):
        return None
    nodes = src.node_tree.nodes if src.use_nodes and src.node_tree else []
    if any(n.type == 'ADD_SHADER' for n in nodes) and not any(n.type == 'BSDF_PRINCIPLED' for n in nodes):
        return 3
    return 0


def _standard_layer_material(image, info, obj_color, name, material_policy=None):
    """Flatten only modes 0/1/2. Framebuffer add/modulate have no glTF fallback."""
    mode = int(info.get('filter_mode', 0))
    if mode not in (0, 1, 2):
        return None
    clamp = lambda value: max(0.0, min(1.0, float(value)))
    tint = [clamp(c) for c in obj_color[:3]]
    alpha = clamp(float(info.get('alpha', 1.0)) * (float(obj_color[3]) if len(obj_color) > 3 else 1.0))
    policy = {'alphaMode': ('OPAQUE', 'MASK', 'BLEND')[mode],
              'baseColorFactor': tint + [1.0 if mode == 0 else alpha],
              'doubleSided': bool(info.get('two_sided', False)),
              'unlit': bool(info.get('unshaded', False))}
    if mode == 1:
        policy['alphaCutoff'] = 75 / 255
    flat = bpy.data.materials.new(name)
    try:
        flat.use_nodes = True
        nodes, links = flat.node_tree.nodes, flat.node_tree.links
        nodes.clear()
        out = nodes.new('ShaderNodeOutputMaterial')
        bsdf = nodes.new('ShaderNodeBsdfPrincipled')
        bsdf.inputs['Roughness'].default_value = 0.85
        bsdf.inputs['Metallic'].default_value = 0.0
        if 'Specular IOR Level' in bsdf.inputs:
            bsdf.inputs['Specular IOR Level'].default_value = 0.0
        bsdf.inputs['Base Color'].default_value = (*tint, 1.0)
        # A zero multiplier can cause stock glTF to discard the texture. Policy
        # supplies its exact zero after serialization; no serialized extras needed.
        graph_alpha = alpha if alpha > 0 else 1.0
        bsdf.inputs['Alpha'].default_value = 1.0 if mode == 0 else graph_alpha
        if image is not None:
            tex = nodes.new('ShaderNodeTexImage')
            tex.image = image
            uv = nodes.new('ShaderNodeUVMap')
            coord = int(info.get('coord_id', 0))
            uv.uv_map = 'UVMap' if coord == 0 else f'UVMap.{coord:03d}'
            links.new(uv.outputs['UV'], tex.inputs['Vector'])
            if tint != [1.0, 1.0, 1.0]:
                mix = nodes.new('ShaderNodeMixRGB')
                mix.blend_type = 'MULTIPLY'
                mix.inputs[0].default_value = 1.0
                mix.inputs[1].default_value = (*tint, 1.0)
                links.new(tex.outputs['Color'], mix.inputs[2])
                links.new(mix.outputs[0], bsdf.inputs['Base Color'])
            else:
                links.new(tex.outputs['Color'], bsdf.inputs['Base Color'])
            if mode != 0:
                multiply = nodes.new('ShaderNodeMath')
                multiply.operation = 'MULTIPLY'
                multiply.inputs[1].default_value = graph_alpha
                links.new(tex.outputs['Alpha'], multiply.inputs[0])
                links.new(multiply.outputs[0], bsdf.inputs['Alpha'])
        links.new(bsdf.outputs['BSDF'], out.inputs['Surface'])
        flat.use_backface_culling = not policy['doubleSided']
        if hasattr(flat, 'blend_method'):
            flat.blend_method = ('OPAQUE', 'CLIP', 'BLEND')[mode]
        if mode == 1 and hasattr(flat, 'alpha_threshold'):
            flat.alpha_threshold = 75 / 255
        if mode == 2 and hasattr(flat, 'surface_render_method'):
            flat.surface_render_method = 'BLENDED'
        if material_policy is not None:
            material_policy[flat.name] = policy
        return flat
    except Exception:
        bpy.data.materials.remove(flat, do_unlink=True)
        raise


def _flatten_wc3_material(src, obj_color=(1.0, 1.0, 1.0, 1.0), material_policy=None):
    """Return a supported standard base layer, or None (no unsupported fallback)."""
    mode = _wc3_material_mode(src)
    if mode not in (0, 1, 2):
        return None
    image = None
    if src.use_nodes and src.node_tree:
        nodes = src.node_tree.nodes
        base = nodes.get(f"LayerImage_Mat{int(src.get('wc3_mat_index', 0))}_L0")
        if base is not None:
            image = base.image
        else:
            image = next((n.image for n in nodes if n.type == 'TEX_IMAGE' and n.image), None)
    info = {'filter_mode': mode, 'alpha': float(src.get('wc3_layer_alpha', 1.0)),
            'coord_id': int(src.get('wc3_coord_id', 0)),
            'two_sided': bool(src.get('wc3_two_sided', not src.use_backface_culling)),
            'unshaded': bool(src.get('wc3_unshaded', False))}
    return _standard_layer_material(image, info, obj_color, 'GLTF_' + src.name, material_policy)


def _flatten_wc3_sec_layer(tex_img, sec_info, obj_color, mat_name="GLTF_Sec", material_policy=None):
    """Return a supported secondary layer with its corresponding static UV/tint."""
    return _standard_layer_material(tex_img, sec_info, obj_color, mat_name, material_policy)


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


def _restore_export_meshes(state):
    """Restore sources before removing only this transaction's temporary IDs."""
    for obj, original, temporary, slots, active_slot in reversed(state['meshes']):
        obj.data = original
        for index, (link, material) in enumerate(slots):
            slot = obj.material_slots[index]
            slot.link = link
            if link == 'OBJECT':
                slot.material = material
        obj.active_material_index = active_slot
        bpy.data.meshes.remove(temporary, do_unlink=True)
    for material in state['materials']:
        bpy.data.materials.remove(material, do_unlink=True)


def _prepare_export_meshes(context, arm, export_set, state, material_policy):
    """Flatten each slot on reversible copies; duplicate only its own faces.

    Register allocations before fallible work, including preparation. Ordinary
    Blender slots stay ordinary. Unsupported-only meshes leave export selection.
    """
    cache = {}
    for obj in sorted(export_set, key=lambda item: item.name):
        if obj.type != 'MESH' or not obj.material_slots:
            continue
        original = obj.data
        sources = [slot.material for slot in obj.material_slots]
        if not any(_wc3_material_mode(src) is not None for src in sources):
            continue
        color = tuple(obj.color)
        materials, layer_slots = [], {}
        used = {min(p.material_index, len(sources) - 1) for p in original.polygons}
        for source_index in sorted(used):
            src = sources[source_index]
            if _wc3_material_mode(src) is None:
                layers = [src]
            else:
                key = (src.as_pointer(), color)
                if key not in cache:
                    layers = []
                    base = _flatten_wc3_material(src, color, material_policy=material_policy)
                    if base is not None:
                        state['materials'].append(base)
                        layers.append(base)
                    for index, info in enumerate(src.get('wc3_sec_layers', []), start=1):
                        image = bpy.data.images.get(info.get('tex_name', ''))
                        flat = _flatten_wc3_sec_layer(image, info, color,
                                                     mat_name=f'GLTF_{src.name}_L{index}',
                                                     material_policy=material_policy)
                        if flat is not None:
                            state['materials'].append(flat)
                            layers.append(flat)
                    cache[key] = layers
                layers = cache[key]
            layer_slots[source_index] = list(range(len(materials), len(materials) + len(layers)))
            materials.extend(layers)
        if not materials:
            export_set.discard(obj)
            continue
        temporary = original.copy()
        source_indices = [min(p.material_index, len(sources) - 1) for p in original.polygons]
        slots = [(slot.link, slot.material) for slot in obj.material_slots]
        state['meshes'].append((obj, original, temporary, slots, obj.active_material_index))
        temporary.materials.clear()
        for material in materials:
            temporary.materials.append(material)
        # Clearing mesh materials resets polygon indices; recover source slots.
        for polygon, source_index in zip(temporary.polygons, source_indices):
            polygon.material_index = source_index
        if any(len(indices) != 1 for indices in layer_slots.values()):
            bm = bmesh.new()
            try:
                bm.from_mesh(temporary)
                groups = {index: [face for face in bm.faces
                                  if min(face.material_index, len(sources) - 1) == index]
                          for index in used}
                remove = []
                for index, faces in groups.items():
                    indices = layer_slots[index]
                    if not indices:
                        remove.extend(faces)
                        continue
                    for face in faces:
                        face.material_index = indices[0]
                    geometry = set(faces)
                    geometry.update(edge for face in faces for edge in face.edges)
                    geometry.update(vert for face in faces for vert in face.verts)
                    for slot_index in indices[1:]:
                        duplicate = bmesh.ops.duplicate(bm, geom=list(geometry))
                        for element in duplicate['geom']:
                            if isinstance(element, bmesh.types.BMFace):
                                element.material_index = slot_index
                if remove:
                    bmesh.ops.delete(bm, geom=remove, context='FACES')
                bm.to_mesh(temporary)
            finally:
                bm.free()
        else:
            for polygon in temporary.polygons:
                polygon.material_index = layer_slots[min(polygon.material_index, len(sources) - 1)][0]
        obj.data = temporary
        # OBJECT overrides would otherwise mask prepared material slots.
        for slot in obj.material_slots:
            slot.link = 'DATA'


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

    scene = context.scene
    selected = list(context.selected_objects)
    active = context.view_layer.objects.active
    frame = (scene.frame_current, scene.frame_subframe, scene.frame_start, scene.frame_end)
    action_states = [(obj, obj.animation_data.action, getattr(obj.animation_data, 'action_slot', None))
                     for obj in scene.objects if obj.animation_data]
    state = {'meshes': [], 'materials': []}
    material_policy = {}
    result = {'CANCELLED'}
    try:
        # Armature-modified meshes need not be reparented, which changes user
        # scenes/transforms. Include them alongside descendants without mutations.
        descendants = set(arm.children_recursive)
        export_set = {arm}
        for obj in scene.objects:
            if obj.name.startswith(('W3_Inst_', 'W3_Emitter_', 'W3_Preview_',
                                    'W3_Ribbon_', 'W3_Event_', 'W3_Collision_')):
                continue
            if obj.get('wc3_type') in {'emitter', 'ribbon', 'event', 'collision'}:
                continue
            bound = obj.type == 'MESH' and any(mod.type == 'ARMATURE' and mod.object == arm for mod in obj.modifiers)
            if obj not in descendants and not bound:
                continue
            if obj.type == 'MESH':
                if getattr(operator, 'skipHiddenSpellMeshes', True) and float(obj.get('wc3_max_alpha', 1.0)) < 0.02:
                    continue
                if getattr(operator, 'skipOutlineShells', False) and _is_blender_obj_outline_shell(obj):
                    continue
                if getattr(operator, 'skipStackedHaloClouds', False) and _is_blender_obj_halo_cloud(obj):
                    continue
                export_set.add(obj)
            elif getattr(operator, 'exportCamerasAndLights', False) and obj.type in {'CAMERA', 'LIGHT'}:
                export_set.add(obj)

        _prepare_export_meshes(context, arm, export_set, state, material_policy)
        for obj in context.view_layer.objects:
            obj.select_set(obj in export_set)
        context.view_layer.objects.active = arm
        if getattr(operator, 'exportAnimations', True):
            from .glb_animation import sampled_skeletal_actions
            animation_context = sampled_skeletal_actions(arm, export_all=getattr(operator, 'exportAllActions', True),
                                                         samples_per_frame=4)
        else:
            from contextlib import nullcontext
            animation_context = nullcontext({'keep_animations': [], 'animation_names': {}})
        with animation_context as prepared:
            exported = bpy.ops.export_scene.gltf(
                filepath=operator.filepath,
                export_format='GLB',
                use_selection=True,
                export_animations=bool(getattr(operator, 'exportAnimations', True)),
                export_animation_mode='ACTIONS',
                export_anim_slide_to_zero=True,
                export_force_sampling=False,
                export_frame_range=False,
                export_anim_single_armature=False,
                export_optimize_animation_size=False,
                export_image_format='AUTO',
                export_materials='EXPORT',
                export_cameras=bool(getattr(operator, 'exportCamerasAndLights', False)),
                export_apply=False,
                export_extras=False,
            )
            if exported != {'FINISHED'}:
                raise RuntimeError('glTF serialization did not finish')
            if postprocess_wc3_glb(operator.filepath, keep_animations=prepared['keep_animations'],
                                   animation_names=prepared['animation_names'], material_policy=material_policy) is False:
                raise RuntimeError('Invalid GLB produced by glTF serialization')
        operator.report({'INFO'}, f"Successfully exported standard GLB: {os.path.basename(operator.filepath)}")
        result = {'FINISHED'}
    except Exception as error:
        operator.report({'ERROR'}, f"Failed to export GLB: {error}")
        import traceback
        traceback.print_exc()
    finally:
        try:
            _restore_export_meshes(state)
        finally:
            try:
                for obj, action, slot in action_states:
                    obj.animation_data.action = action
                    if hasattr(obj.animation_data, 'action_slot'):
                        obj.animation_data.action_slot = slot
                current, subframe, first, last = frame
                scene.frame_start, scene.frame_end = first, last
                if (scene.frame_current, scene.frame_subframe) != (current, subframe):
                    scene.frame_set(current, subframe=subframe)
            finally:
                for obj in context.view_layer.objects:
                    obj.select_set(obj in selected)
                context.view_layer.objects.active = active
    return result


class WARCRAFT_3_OT_export_glb(bpy.types.Operator, io_utils.ExportHelper):
    bl_idname = 'warcraft_3.export_glb'
    bl_label = 'WarCraft 3 (.glb)'
    bl_description = 'Export one self-contained standard glTF 2.0 file with supported materials, geometry, skin and skeletal sequence animations'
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
        default=False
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

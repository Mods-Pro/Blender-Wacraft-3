import bpy
import mathutils
import math
import os
import tempfile
from PIL import Image
from . import constants
from . import blp


# Session cache for indexed textures
_TEXTURE_INDEX_CACHE = {}

WC3_EMITTERS_CACHE = {}

FILTER_MODE_NAMES = {
    0: 'none',          # Opaque
    1: 'transparent',   # Alpha Cutoff (75/255)
    2: 'blend',         # Alpha Blend
    3: 'additive',      # Additive
    4: 'add_alpha',     # AddAlpha
    5: 'modulate',      # Modulate (Multiply)
    6: 'modulate_2x',   # Modulate 2X
}

# WhiteoutFlakes/wc3render uses the classic WC3 alpha-key reference.
WC3_ALPHA_KEY_REF = 75.0 / 255.0


def filter_mode_semantics(filter_mode):
    """Return the renderer blend family for an MDX FilterMode value."""
    return {
        0: 'opaque', 1: 'alpha_key', 2: 'blend',
        3: 'add', 4: 'add', 5: 'modulate', 6: 'modulate_2x',
    }.get(int(filter_mode), 'opaque')


def material_mode_settings(filter_mode):
    """Return the portable WC3 material state used by Blender and GLB export."""
    family = filter_mode_semantics(filter_mode)
    equation = {
        'opaque': 'MIX', 'alpha_key': 'MIX', 'blend': 'MIX',
        'add': 'ADD', 'modulate': 'MULTIPLY', 'modulate_2x': 'MULTIPLY_2X',
    }[family]
    return {
        'family': family,
        'equation': equation,
        'alpha_threshold': WC3_ALPHA_KEY_REF if family == 'alpha_key' else None,
        'depth_write': family in ('opaque', 'alpha_key'),
    }


def alpha_key_visible(alpha):
    """Return whether a sampled alpha survives WC3's alpha-key discard."""
    return float(alpha) >= WC3_ALPHA_KEY_REF


def transform_texture_uv(uv, translation=(0.0, 0.0), rotation=0.0,
                         scale=(1.0, 1.0)):
    """Apply a TXAN transform around (0.5, 0.5), matching wc3render."""
    u, v = float(uv[0]) - 0.5, float(uv[1]) - 0.5
    sx, sy = float(scale[0]) or 1.0, float(scale[1]) or 1.0
    c, sn = math.cos(float(rotation)), math.sin(float(rotation))
    x = u * sx * c - v * sy * sn + 0.5 + float(translation[0])
    y = u * sx * sn + v * sy * c + 0.5 + float(translation[1])
    return (x, y)


def get_preferences():
    if __package__ and __package__ in bpy.context.preferences.addons:
        return bpy.context.preferences.addons[__package__].preferences
    for key in ('io_scene_warcraft_3', 'plugin'):
        if key in bpy.context.preferences.addons:
            return bpy.context.preferences.addons[key].preferences
    for key, val in bpy.context.preferences.addons.items():
        if 'warcraft' in key.lower() or 'mdx' in key.lower():
            return val.preferences
    return None


def get_blp_cache_dir():
    cache_dir = os.path.join(tempfile.gettempdir(), 'wc3_blp_cache')
    os.makedirs(cache_dir, exist_ok=True)
    return cache_dir


def create_fcurve(action, datablock, data_path, index=0):
    if hasattr(action, 'fcurves'):
        return action.fcurves.new(data_path=data_path, index=index)
    else:
        if datablock.animation_data is None:
            datablock.animation_data_create()
        if datablock.animation_data.action != action:
            datablock.animation_data.action = action
        return action.fcurve_ensure_for_datablock(datablock, data_path, index=index)


def get_texture_index(root_dirs):
    """
    Build a fast dictionary index of all textures in root_dirs.
    Key: lower-case filename (and lower-case relative path), Value: full absolute path.
    """
    global _TEXTURE_INDEX_CACHE
    index = {}
    valid_exts = {'.blp', '.png', '.tga', '.dds', '.jpg', '.jpeg', '.bmp'}

    for root in root_dirs:
        if not root or not os.path.isdir(root):
            continue
        root_abs = os.path.abspath(root)
        if root_abs in _TEXTURE_INDEX_CACHE:
            index.update(_TEXTURE_INDEX_CACHE[root_abs])
            continue

        dir_cache = {}
        try:
            for dirpath, dirnames, filenames in os.walk(root_abs):
                for f in filenames:
                    ext = os.path.splitext(f)[1].lower()
                    if ext in valid_exts:
                        full_p = os.path.join(dirpath, f)
                        dir_cache[f.lower()] = full_p
                        try:
                            rel_p = os.path.relpath(full_p, root_abs).replace('/', os.sep).replace('\\', os.sep).lower()
                            dir_cache[rel_p] = full_p
                        except ValueError:
                            pass
        except Exception:
            pass

        _TEXTURE_INDEX_CACHE[root_abs] = dir_cache
        index.update(dir_cache)

    return index


def find_texture_file(image_filename, mdx_file_path, importProperties):
    """
    Search for a texture file matching image_filename (.blp, .png, etc.) across:
    1. importProperties.texture_search_dir (if provided)
    2. Folder of the .mdx file and its parent/grandparent directories (e.g. Work/)
    3. Preferences resourceFolder and alternativeResourceFolder
    """
    if not image_filename:
        return None

    clean_name = image_filename.replace('/', os.sep).replace('\\', os.sep)
    base_name = os.path.basename(clean_name)
    stem, ext = os.path.splitext(base_name)
    if not ext:
        ext = '.blp'

    mdx_dir = os.path.dirname(os.path.abspath(mdx_file_path)) if mdx_file_path else ''
    parent_dir = os.path.dirname(mdx_dir) if mdx_dir else ''
    grandparent_dir = os.path.dirname(parent_dir) if parent_dir else ''

    search_roots = []

    custom_dir = getattr(importProperties, 'texture_search_dir', '')
    if custom_dir and os.path.isdir(str(custom_dir)):
        search_roots.append(str(custom_dir))

    if mdx_dir and os.path.isdir(mdx_dir):
        search_roots.append(mdx_dir)
    if parent_dir and os.path.isdir(parent_dir):
        search_roots.append(parent_dir)
    if grandparent_dir and os.path.isdir(grandparent_dir):
        search_roots.append(grandparent_dir)

    pref = get_preferences()
    if pref:
        for p_dir in [getattr(pref, 'resourceFolder', ''), getattr(pref, 'alternativeResourceFolder', '')]:
            p_dir_str = str(p_dir).strip()
            if p_dir_str and os.path.isdir(p_dir_str):
                search_roots.append(p_dir_str)

    for s_dir in search_roots:
        cand_rel = os.path.join(s_dir, clean_name)
        if os.path.isfile(cand_rel):
            return cand_rel
        cand_base = os.path.join(s_dir, base_name)
        if os.path.isfile(cand_base):
            return cand_base
        cand_tex_sub = os.path.join(s_dir, 'Textures', base_name)
        if os.path.isfile(cand_tex_sub):
            return cand_tex_sub
        cand_tex_lower = os.path.join(s_dir, 'textures', base_name)
        if os.path.isfile(cand_tex_lower):
            return cand_tex_lower
        cand_imp_sub = os.path.join(s_dir, 'war3mapImported', base_name)
        if os.path.isfile(cand_imp_sub):
            return cand_imp_sub

    tex_index = get_texture_index(search_roots)

    key_clean = clean_name.lower()
    if key_clean in tex_index:
        return tex_index[key_clean]

    key_base = base_name.lower()
    if key_base in tex_index:
        return tex_index[key_base]

    for alt_ext in ['.blp', '.png', '.tga', '.dds', '.jpg', '.jpeg']:
        alt_key = (stem + alt_ext).lower()
        if alt_key in tex_index:
            return tex_index[alt_key]

    return None


def create_solid_color_image(name, color_rgba, width=32, height=32):
    b_img = bpy.data.images.new(name=name, width=width, height=height, alpha=True)
    pixels = list(color_rgba) * (width * height)
    b_img.pixels.foreach_set(pixels)
    b_img.pack()
    return b_img


def load_or_convert_texture(found_path, tex_name):
    """
    Given a found file path, if it's .blp, convert to cached PNG via custom BLP decoder,
    load into Blender, and pack. If it's already an image, load directly and pack.
    """
    ext = os.path.splitext(found_path)[1].lower()

    if ext == '.blp':
        try:
            cache_dir = get_blp_cache_dir()
            mtime = int(os.path.getmtime(found_path))
            size = os.path.getsize(found_path)
            cache_file = os.path.join(cache_dir, f"{tex_name}_bgra3_{mtime}_{size}.png")
            if not os.path.exists(cache_file) or os.path.getsize(cache_file) == 0:
                blp.blp_to_png(found_path, cache_file)

            b_img = bpy.data.images.load(cache_file)
            b_img.name = tex_name
            b_img['wc3_cache_png'] = cache_file
            b_img.pack()
            return b_img
        except Exception as e:
            print(f"[WarCraft 3] Error converting BLP {found_path}: {e}")
            return None
    else:
        try:
            b_img = bpy.data.images.load(found_path)
            b_img.name = tex_name
            b_img['wc3_cache_png'] = found_path
            b_img.pack()
            return b_img
        except Exception as e:
            print(f"[WarCraft 3] Error loading image {found_path}: {e}")
            return None


def _blender_image_to_pil(b_img):
    """Convert a Blender bpy.types.Image to a PIL RGBA Image."""
    if not b_img:
        return None
    cached_path = b_img.get('wc3_cache_png', None)
    if cached_path and os.path.isfile(str(cached_path)):
        try:
            return Image.open(str(cached_path)).convert('RGBA')
        except Exception:
            pass
    w, h = b_img.size[0], b_img.size[1]
    if w <= 0 or h <= 0:
        return None
    raw = list(b_img.pixels)
    rgba_bytes = bytearray(w * h * 4)
    for i in range(w * h):
        r = int(max(min(raw[i * 4 + 0] * 255.0, 255), 0))
        g = int(max(min(raw[i * 4 + 1] * 255.0, 255), 0))
        b = int(max(min(raw[i * 4 + 2] * 255.0, 255), 0))
        a = int(max(min(raw[i * 4 + 3] * 255.0, 255), 0))
        rgba_bytes[i * 4 + 0] = r
        rgba_bytes[i * 4 + 1] = g
        rgba_bytes[i * 4 + 2] = b
        rgba_bytes[i * 4 + 3] = a
    pil_img = Image.frombytes('RGBA', (w, h), bytes(rgba_bytes))
    return pil_img.transpose(Image.FLIP_TOP_BOTTOM)


def composite_team_color_over_texture(team_color_rgb, overlay_b_img, composite_name):
    """
    Composite a Layer 0 TeamColor (ReplaceableId 1) + Layer 1 Blend Texture into a single
    RGBA PNG texture so glTF export displays Team Color + Unit Armor with zero z-fighting.
    """
    existing = bpy.data.images.get(composite_name)
    if existing:
        return existing

    pil_over = _blender_image_to_pil(overlay_b_img)
    if pil_over is None:
        return overlay_b_img

    w, h = pil_over.size
    r_tc = int(max(min(team_color_rgb[0] * 255.0, 255), 0))
    g_tc = int(max(min(team_color_rgb[1] * 255.0, 255), 0))
    b_tc = int(max(min(team_color_rgb[2] * 255.0, 255), 0))

    bg = Image.new('RGBA', (w, h), (r_tc, g_tc, b_tc, 255))
    comp = Image.alpha_composite(bg, pil_over)

    cache_dir = get_blp_cache_dir()
    safe_fname = "".join(c if c.isalnum() or c in ('_', '-') else '_' for c in composite_name)
    out_path = os.path.join(cache_dir, f"{safe_fname}.png")
    comp.save(out_path, 'PNG')

    b_img = bpy.data.images.load(out_path)
    b_img.name = composite_name
    b_img['wc3_cache_png'] = out_path
    b_img.pack()
    return b_img


def bake_alpha_to_rgb_for_additive_texture(src_b_img, tint_rgb=(1.0, 1.0, 1.0), layer_alpha=1.0):
    """
    Convert a WarCraft 3 Additive (FilterMode 3) or AddAlpha (FilterMode 4) texture into an
    UN-PREMULTIPLIED RGBA PNG texture for standard glTF `alphaMode: BLEND`:
    - Why UN-PREMULTIPLIED?
      In a radial glow texture like `2 (95)_11.blp`, the outer 70% of the image has dark pixels
      (`RGB = 10..40`) fading to black (`0,0,0`).
      In standard glTF `alphaMode: BLEND`, the GPU blends:
         `FinalColor = src.rgb * src.a + dst.rgb * (1 - src.a)`
      If `src.rgb` is dark (`10..40`) while `src.a` is `0.15`, the GPU multiplies `dst.rgb * 0.85`
      and adds almost nothing (`src.rgb * 0.15`), which DARKENS the background into a black box
      (especially when 21 glow quads stack on top of each other like `Geoset[17]`: `0.85^10 = 0.19` -> 81% BLACK!).
    - By normalizing `src.rgb = (r / lum) * tint` so `src.rgb` is ALWAYS pure bright color (even in the
      faintest outer fringe!) and putting `(lum ** 2.0) * tex_a * layer_alpha` in `src.a` (with a hard
      zero threshold for `lum < 0.08`), the outer black box is 100% transparent (`Alpha = 0`) and
      the soft glow fringe NEVER darkens the character underneath!
    """
    t_key = f"{tint_rgb[0]:.2f}_{tint_rgb[1]:.2f}_{tint_rgb[2]:.2f}_{layer_alpha:.2f}"
    baked_name = f"GLTF_UnpremGlow_{src_b_img.name}_{t_key}"
    existing = bpy.data.images.get(baked_name)
    if existing:
        return existing

    pil_src = _blender_image_to_pil(src_b_img)
    if pil_src is None:
        return src_b_img

    w, h = pil_src.size
    src_px = pil_src.load()
    out_img = Image.new('RGBA', (w, h))
    out_px = out_img.load()

    tr, tg, tb = tint_rgb[0], tint_rgb[1], tint_rgb[2]
    la = max(min(float(layer_alpha), 1.0), 0.05)
    base_r = int(max(min(255.0 * tr, 255.0), 0.0))
    base_g = int(max(min(255.0 * tg, 255.0), 0.0))
    base_b = int(max(min(255.0 * tb, 255.0), 0.0))

    for y in range(h):
        for x in range(w):
            r, g, b, a = src_px[x, y]
            lum = max(r, g, b) / 255.0
            if lum < 0.06 or a < 5:
                out_px[x, y] = (base_r, base_g, base_b, 0)
            else:
                nr = int(max(min((r / lum) * tr, 255.0), 0.0))
                ng = int(max(min((g / lum) * tg, 255.0), 0.0))
                nb = int(max(min((b / lum) * tb, 255.0), 0.0))
                eff_a = (lum ** 1.8) * (a / 255.0) * la
                na = int(max(min(eff_a * 255.0, 255.0), 0.0))
                out_px[x, y] = (nr, ng, nb, na)

    cache_dir = get_blp_cache_dir()
    safe_fname = "".join(c if c.isalnum() or c in ('_', '-') else '_' for c in baked_name)
    out_path = os.path.join(cache_dir, f"{safe_fname}.png")
    out_img.save(out_path, 'PNG')

    b_img = bpy.data.images.load(out_path)
    b_img.name = baked_name
    b_img['wc3_cache_png'] = out_path
    b_img.pack()
    return b_img


def is_inverted_outline_shell(model, geoset_idx):
    """
    Detect whether a Geoset in `model` is an Inverted-Hull Rim/Outline Shell (such as Geosets
    10, 11, 12, 13 on custom HeroMoonPriestess models) whose vertex normals intentionally point
    INWARD (dot product < -0.5 against the base body mesh).
    """
    if geoset_idx < 0 or geoset_idx >= len(model.meshes):
        return False
    g = model.meshes[geoset_idx]
    if g.material_id is None or g.material_id >= len(model.materials):
        return False
    mat = model.materials[g.material_id]
    if not mat.layers:
        return False
    l0 = mat.layers[0]
    if len(mat.layers) != 1 or not (l0.shading_flags & 0x1) or (l0.shading_flags & 0x10):
        return False

    g_bones = set(g.vertex_groups_ids or [])
    for other_idx, other in enumerate(model.meshes):
        if other_idx == geoset_idx or len(other.vertices) < len(g.vertices):
            continue
        if not (g_bones & set(other.vertex_groups_ids or [])):
            continue
        dots = []
        sample_count = min(30, len(g.vertices))
        for v, n in zip(g.vertices[:sample_count], g.normals[:sample_count]):
            best_d = 999999.0
            best_n = (0.0, 0.0, 1.0)
            for ov, on in zip(other.vertices, other.normals):
                d = (v[0] - ov[0]) ** 2 + (v[1] - ov[1]) ** 2 + (v[2] - ov[2]) ** 2
                if d < best_d:
                    best_d = d
                    best_n = on
            if best_d < 36.0:
                dots.append(n[0] * best_n[0] + n[1] * best_n[1] + n[2] * best_n[2])
        if len(dots) >= 5 and (sum(dots) / len(dots)) < -0.5:
            return True
    return False


def is_stacked_additive_halo_cloud(model, geoset_idx):
    """
    Detect whether a Geoset is a cloud of multiple overlapping Additive Halo Quads (such as
    `Geoset[17]` in `HeroMoonPriestess`, which consists of 21 large intersecting 4-vertex planes
    using `FilterMode 3` Additive with low alpha `<= 0.35`).
    In Warcraft 3's hardware Additive Blend (`GL_ONE, GL_ONE`), 21 intersecting black-bordered
    planes add a faint golden haze. In glTF (which ONLY supports `alphaMode: BLEND`, NOT additive),
    21 intersecting planes in `DITHERED` or `BLENDED` mode cause severe depth-sorting occlusion
    and black screen walls in front of the character (`image_fca83d.jpg`)!
    """
    if geoset_idx < 0 or geoset_idx >= len(model.meshes):
        return False
    g = model.meshes[geoset_idx]
    if g.material_id is None or g.material_id >= len(model.materials):
        return False
    mat = model.materials[g.material_id]
    if not mat.layers:
        return False
    l0 = mat.layers[0]
    if l0.filter_mode not in (3, 4):
        return False
    # Check if geometry is composed entirely of disconnected quads (4 vertices per 2 triangles)
    if len(g.vertices) >= 16 and len(g.vertices) % 4 == 0 and len(g.triangles) == (len(g.vertices) // 2):
        return True
    return False


def _iter_action_fcurves(action):
    """Blender <= 4.3 exposes action.fcurves; 4.4+ nests them under layers/strips/channelbags."""
    if hasattr(action, 'fcurves'):
        yield from action.fcurves
        return
    for layer in action.layers:
        for strip in getattr(layer, 'strips', []):
            for channelbag in getattr(strip, 'channelbags', []):
                yield from getattr(channelbag, 'fcurves', [])


def make_action_cyclic(action):
    if not action:
        return
    for fc in _iter_action_fcurves(action):
        try:
            mod = fc.modifiers.new('CYCLES')
            mod.mode_after = 'REPEAT'
            mod.mode_before = 'REPEAT'
        except Exception:
            pass


def animate_texture_animations(model, bpyMaterials, frameTime):
    # Sequenced UV and KMTA channels must share one node-tree action.
    if model.sequences:
        return
    if not getattr(model, 'texture_animations', None):
        return
    for bpyMat in bpyMaterials:
        if not bpyMat or not bpyMat.node_tree:
            continue
        tree = bpyMat.node_tree
        for node in tree.nodes:
            if node.type != 'MAPPING' or not node.name.startswith('Mapping_Mat'):
                continue
            parts = node.name.split('_')
            m_id, l_id = int(parts[1][3:]), int(parts[2][1:])
            layer = model.materials[m_id].layers[l_id]
            ta_id = layer.texture_animation_id
            if ta_id is None or not 0 <= ta_id < len(model.texture_animations):
                continue
            animation = model.texture_animations[ta_id]
            channels = (
                (animation.translations, 'Location', lambda v: (v[0], -v[1], 0.0)),
                (animation.scalings, 'Scale', lambda v: (v[0] or 1.0, v[1] or 1.0, 1.0)),
                # MDX UVs have been reflected in V by both parsers. F R F
                # maps quaternion (w,x,y,z) to (w,-x,y,-z), not just -angle.
                (animation.rotations, 'Rotation', lambda v: mathutils.Quaternion(
                    (v[0], -v[1], v[2], -v[3])).normalized().to_euler()),
            )
            for track, socket_name, convert in channels:
                if not track or not track.times:
                    continue
                gsid = getattr(track, 'global_sequence_id', None)
                globals_ = getattr(model, 'global_sequences', [])
                duration = (globals_[gsid] if gsid is not None and
                            0 <= gsid < len(globals_) and globals_[gsid] > 0 else None)
                samples = [(time_ms, value) for time_ms, value in zip(track.times, track.values)
                           if duration is None or 0 <= time_ms <= duration]
                if not samples:
                    continue
                socket = node.inputs[socket_name]
                for time_ms, value in samples:
                    socket.default_value = convert(value)
                    socket.keyframe_insert('default_value', frame=round(time_ms / frameTime, 2))
                action = tree.animation_data.action
                path = socket.path_from_id('default_value')
                interpolation = constants.INTERPOLATION_TYPE_NAMES.get(track.interpolation_type, 'LINEAR')
                for curve in _iter_action_fcurves(action):
                    if curve.data_path != path:
                        continue
                    for key in curve.keyframe_points:
                        key.interpolation = interpolation
                    # Non-global tracks must not repeat across unrelated sequences.
                    if duration is not None:
                        # CYCLES repeats between its outer keys, not the GLBS duration.
                        # Godot brackets missing boundaries across last -> first key.
                        # shortcut: curved/quaternion channels retain the existing
                        # Euler/Bezier preview approximation (not MDX tangent fidelity).
                        period = round(duration / frameTime, 2)
                        first_time, first_value = samples[0]
                        last_time, last_value = samples[-1]
                        first_value = convert(first_value)[curve.array_index]
                        last_value = convert(last_value)[curve.array_index]
                        wrap_span = duration + first_time - last_time
                        factor = ((duration - last_time) / wrap_span
                                  if wrap_span > 0 and track.interpolation_type != 0 else 0.0)
                        boundary = last_value + (first_value - last_value) * factor
                        for frame in (0.0, period):
                            if not any(abs(key.co.x - frame) < 1e-4 for key in curve.keyframe_points):
                                key = curve.keyframe_points.insert(frame, boundary)
                                key.interpolation = interpolation
                        curve.update()
                        modifier = curve.modifiers.new('CYCLES')
                        modifier.mode_before = modifier.mode_after = 'REPEAT'


def _record_alpha_node(model, material_index, layer_index, node_name):
    """Map (material, layer) to its alpha multiplier node on the parsed model.

    Each source layer owns its multiplier; track values replace static alpha.
    Runtime attribute only: as a material property it would ride into glTF extras.
    """
    if model is None:
        return
    if not hasattr(model, 'alpha_node_map'):
        model.alpha_node_map = {}
    model.alpha_node_map.setdefault(material_index, {})[layer_index] = node_name


def animate_material_layers(model, bpyMaterials, frameTime, armatureObject=None):
    """Build one shader action per clip, including UVs and replacing KMTA alpha.

    Global channels keep their own full period rather than being clipped to a
    short action. Native clip playback still resets scene time on a clip loop;
    this is an editable preview, not an independent wall-clock simulation.
    KMTF image-index tracks remain unsupported.
    """
    if frameTime <= 0:
        return
    arm_name = armatureObject.name if armatureObject else getattr(model, '_animation_armature_name', '')
    for mat_idx, mat in enumerate(bpyMaterials):
        if not mat or not mat.node_tree or mat_idx >= len(model.materials):
            continue
        tree = mat.node_tree
        channels = []
        seen = set()
        for layer_idx, layer in enumerate(model.materials[mat_idx].layers):
            node_name = getattr(model, 'alpha_node_map', {}).get(mat_idx, {}).get(layer_idx)
            node = tree.nodes.get(node_name) if node_name else None
            if node and layer.material_alpha and layer.material_alpha.times and node_name not in seen:
                seen.add(node_name)
                channels.append((node.inputs[1], layer.material_alpha, (float(layer.alpha),), lambda v: (float(v),)))
            # For documents without clips, the legacy UV helper already owns UVs.
            if not model.sequences:
                continue
            mapping = tree.nodes.get('Mapping_Mat%d_L%d' % (mat_idx, layer_idx))
            ta_id = layer.texture_animation_id
            if mapping is None or ta_id is None or not 0 <= ta_id < len(model.texture_animations):
                continue
            animation = model.texture_animations[ta_id]
            for track, socket_name, convert in (
                (animation.translations, 'Location', lambda v: (v[0], -v[1], 0.0)),
                (animation.scalings, 'Scale', lambda v: (v[0] or 1.0, v[1] or 1.0, 1.0)),
                (animation.rotations, 'Rotation', lambda v: mathutils.Quaternion(
                    (v[0], -v[1], v[2], -v[3])).normalized().to_euler()),
            ):
                if track and track.times:
                    socket = mapping.inputs[socket_name]
                    channels.append((socket, track, tuple(socket.default_value), convert))
        if not channels:
            continue
        tree.animation_data_create()
        tree['wc3_armature_name'] = arm_name
        for sequence in model.sequences or [None]:
            name = sequence.name if sequence else '#UNANIMATED'
            # Keep an unsequenced UV action if one exists; otherwise create a
            # tagged action whose ownership is unambiguous across model imports.
            action = (tree.animation_data.action if sequence is None else None)
            if action is None:
                action = _new_tagged_action(name + ' ' + mat.name + ' (shader)', name,
                                            arm_name, mat.name, 'shader')
            tree.animation_data.action = action
            for socket, track, default, convert in channels:
                gsid = track.global_sequence_id
                global_ = isinstance(gsid, int) and 0 <= gsid < len(model.global_sequences) and model.global_sequences[gsid] > 0
                if global_:
                    start, end = 0, model.global_sequences[gsid]
                elif sequence:
                    start, end = sequence.interval_start, sequence.interval_end
                else:
                    start, end = min(track.times), max(track.times)
                keys = list(_iter_track_keyframes(track, start, end, frameTime, model.global_sequences))
                converted = [(f, tuple(convert(v))) for f, v in keys]
                if not converted:
                    converted = [(0., default)]
                path = socket.path_from_id('default_value')
                for axis in range(len(default)):
                    curve = create_fcurve(action, tree, path, index=axis)
                    for frame, value in converted:
                        key = curve.keyframe_points.insert(float(frame), value[axis])
                        # Cubic/tangent fidelity remains a documented preview limit.
                        key.interpolation = 'CONSTANT' if not track.interpolation_type else 'LINEAR'
                    if global_:
                        cycle = curve.modifiers.new('CYCLES')
                        cycle.mode_before = cycle.mode_after = 'REPEAT'
            if sequence and not (int(sequence.flags or 0) & 1):
                # Repeat only local curves over the complete selected clip.
                end_frame = (sequence.interval_end-sequence.interval_start)/frameTime
                for curve in _iter_action_fcurves(action):
                    if not curve.modifiers:
                        for frame in (0., end_frame):
                            value = curve.evaluate(frame)
                            curve.keyframe_points.insert(frame, value)
                        curve.modifiers.new('CYCLES')


def purge_orphaned_wc3_actions():
    """Purge orphaned actions created by this addon."""
    existing_armatures = {obj.name for obj in bpy.data.objects if obj.type == 'ARMATURE'}
    existing_objects = {obj.name for obj in bpy.data.objects}
    existing_materials = {mat.name for mat in bpy.data.materials}
    for act in list(bpy.data.actions):
        arm_tag = act.get('wc3_armature_name', None)
        obj_tag = act.get('wc3_object_name', None)
        if arm_tag is None and obj_tag is None:
            continue
        if arm_tag and arm_tag not in existing_armatures:
            try:
                bpy.data.actions.remove(act)
            except Exception:
                pass
        elif obj_tag and obj_tag not in (existing_materials if act.get('wc3_channel') == 'shader' else existing_objects):
            try:
                bpy.data.actions.remove(act)
            except Exception:
                pass
        elif act.users == 0:
            try:
                bpy.data.actions.remove(act)
            except Exception:
                pass


def create_particle_emitter_systems(model, armatureObject, bone_names, bpyImages, global_scale=0.03):
    from . import particles
    return particles.create_systems(model, armatureObject, bone_names, bpyImages, global_scale)

def _layer_texture_nodes(nodes, links, layer, image, model, material_index, layer_index):
    """A separate UV/TXAN chain per layer; parsers already flip MDX's V axis."""
    tag = f'Mat{material_index}_L{layer_index}'
    uv = nodes.new('ShaderNodeUVMap')
    uv.name = f'LayerUV_{tag}'
    uv.uv_map = 'UVMap' if layer.coord_id == 0 else f'UVMap.{layer.coord_id:03d}'
    vector = uv.outputs['UV']
    ta_id = layer.texture_animation_id
    if model and ta_id is not None and 0 <= ta_id < len(model.texture_animations):
        center = nodes.new('ShaderNodeVectorMath')
        center.name = f'UVCenter_{tag}'
        center.operation = 'ADD'
        center.inputs[1].default_value = (-0.5, -0.5, 0.0)
        links.new(vector, center.inputs[0])
        mapping = nodes.new('ShaderNodeMapping')
        mapping.name = f'Mapping_{tag}'
        mapping.vector_type = 'POINT'  # R * S about the centered UV, then T.
        links.new(center.outputs['Vector'], mapping.inputs['Vector'])
        restore = nodes.new('ShaderNodeVectorMath')
        restore.name = f'UVRestore_{tag}'
        restore.operation = 'ADD'
        restore.inputs[1].default_value = (0.5, 0.5, 0.0)
        links.new(mapping.outputs['Vector'], restore.inputs[0])
        vector = restore.outputs['Vector']
    tex = nodes.new('ShaderNodeTexImage')
    tex.name = f'LayerImage_{tag}'
    tex.image = image
    links.new(vector, tex.inputs['Vector'])
    # Missing images are white in wc3render, not magenta shader errors.
    if image:
        return tex.outputs['Color'], tex.outputs['Alpha']
    white = nodes.new('ShaderNodeRGB')
    white.outputs[0].default_value = (1.0, 1.0, 1.0, 1.0)
    alpha = nodes.new('ShaderNodeValue')
    alpha.outputs[0].default_value = 1.0
    return white.outputs[0], alpha.outputs[0]


def _layer_alpha_nodes(nodes, links, layer, texture_alpha, object_alpha, model,
                       material_index, layer_index):
    tag = f'Mat{material_index}_L{layer_index}'
    multiplier = nodes.new('ShaderNodeMath')
    multiplier.name = f'LayerAlpha_{tag}'
    multiplier.operation = 'MULTIPLY'
    multiplier.inputs[1].default_value = layer.alpha
    links.new(object_alpha, multiplier.inputs[0])
    _record_alpha_node(model, material_index, layer_index, multiplier.name)
    alpha = nodes.new('ShaderNodeMath')
    alpha.name = f'LayerObjectAlpha_{tag}'
    alpha.operation = 'MULTIPLY'
    links.new(texture_alpha, alpha.inputs[0])
    links.new(multiplier.outputs[0], alpha.inputs[1])
    result = alpha.outputs[0]
    if filter_mode_semantics(layer.filter_mode) == 'alpha_key':
        cutoff = nodes.new('ShaderNodeMath')
        cutoff.name = f'AlphaKey_{tag}'
        cutoff.operation = 'LESS_THAN'
        cutoff.inputs[1].default_value = WC3_ALPHA_KEY_REF
        links.new(result, cutoff.inputs[0])
        visible = nodes.new('ShaderNodeMath')
        visible.name = f'AlphaKeyVisible_{tag}'
        visible.operation = 'SUBTRACT'
        visible.inputs[0].default_value = 1.0
        links.new(cutoff.outputs[0], visible.inputs[1])
        result = visible.outputs[0]  # equality at 75/255 survives, including in 5.x.
    return result


def _layer_surface(nodes, links, layer, color, alpha, material_index, layer_index):
    """One surface contribution. Add/mod preview is an intentional approximation."""
    tag = f'Mat{material_index}_L{layer_index}'
    family = filter_mode_semantics(layer.filter_mode)
    if family == 'add' or ((layer.shading_flags & 0x1) and family not in ('modulate', 'modulate_2x')):
        surface = nodes.new('ShaderNodeEmission')
        surface.name = f'LayerEmission_{tag}'
        links.new(color, surface.inputs['Color'])
        if family == 'add':
            links.new(alpha, surface.inputs['Strength'])
        else:
            surface.inputs['Strength'].default_value = 1.0
        return surface.outputs[0]
    if family in ('modulate', 'modulate_2x'):
        # shortcut: Blender cannot select framebuffer blend_mul. Colored
        # transparency approximates it; metadata keeps the true engine equation.
        factor = nodes.new('ShaderNodeMixRGB')
        factor.name = f'LayerModulate_{tag}'
        factor.blend_type = 'MIX'
        factor.inputs[1].default_value = (1, 1, 1, 1)
        links.new(alpha, factor.inputs[0])
        if family == 'modulate_2x':
            twice = nodes.new('ShaderNodeVectorMath')
            twice.operation = 'SCALE'
            twice.inputs['Scale'].default_value = 2.0
            links.new(color, twice.inputs[0])
            color = twice.outputs['Vector']
        links.new(color, factor.inputs[2])
        transparent = nodes.new('ShaderNodeBsdfTransparent')
        links.new(factor.outputs[0], transparent.inputs['Color'])
        return transparent.outputs[0]
    surface = nodes.new('ShaderNodeBsdfPrincipled')
    surface.name = f'LayerBSDF_{tag}'
    surface.inputs['Roughness'].default_value = 0.8
    surface.inputs['Metallic'].default_value = 0.0
    if 'Specular IOR Level' in surface.inputs:
        surface.inputs['Specular IOR Level'].default_value = 0.0
    links.new(color, surface.inputs['Base Color'])
    # Alpha is mixed once, outside this closure. Opaque ignores texture alpha.
    surface.inputs['Alpha'].default_value = 1.0
    return surface.outputs[0]


def create_warcraft3_material(material, material_index, bpyImages, model=None, team_color_rgb=(1.0, 0.0, 0.0)):
    layers = material.layers
    if not layers:
        mat = bpy.data.materials.new(name=f'Material_{material_index}')
        mat.use_nodes = True
        return mat
    layer0 = layers[0]
    tex0 = bpyImages[layer0.texture_id] if 0 <= layer0.texture_id < len(bpyImages) else None
    mat = bpy.data.materials.new(name=tex0.name if tex0 else f'Material_{material_index}')
    mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    nodes.clear()
    output = nodes.new('ShaderNodeOutputMaterial')
    obj_info = nodes.new('ShaderNodeObjectInfo')
    settings = material_mode_settings(layer0.filter_mode)
    mat['wc3_filter_mode'] = int(layer0.filter_mode)
    mat['wc3_blend'] = FILTER_MODE_NAMES.get(layer0.filter_mode, 'none')
    mat['wc3_blend_family'] = settings['family']
    mat['wc3_blend_equation'] = settings['equation']
    mat['wc3_alpha_threshold'] = settings['alpha_threshold'] if settings['alpha_threshold'] is not None else -1.0
    mat['wc3_depth_write'] = settings['depth_write']
    mat['wc3_unshaded'] = bool(layer0.shading_flags & 1)
    mat['wc3_two_sided'] = bool(layer0.shading_flags & 0x10)
    mat['wc3_layer_alpha'] = float(layer0.alpha)
    mat['wc3_coord_id'] = int(layer0.coord_id)
    mat['wc3_texture_animation_id'] = layer0.texture_animation_id if layer0.texture_animation_id is not None else -1
    mat['wc3_mat_index'] = int(material_index)
    # shortcut: one Blender node tree cannot reproduce independent raster/depth
    # passes per layer. Keep every layer and its metadata for the GLB exporter.
    mat['wc3_preview_approximation'] = 'single_surface_layers; additive/modulate framebuffer approximation'
    mat.use_backface_culling = not any(layer.shading_flags & 0x10 for layer in layers)
    if hasattr(mat, 'blend_method'):
        mat.blend_method = 'CLIP' if settings['family'] == 'alpha_key' else 'HASHED'
        if settings['family'] == 'alpha_key' and hasattr(mat, 'alpha_threshold'):
            mat.alpha_threshold = WC3_ALPHA_KEY_REF
    if hasattr(mat, 'surface_render_method'):
        # Continuous blend avoids hashed stippling on WC3 alpha surfaces and
        # retains additive radiance at zero coverage. Geoset submission order
        # below preserves priority planes for equal-origin EEVEE transparent draws.
        mat.surface_render_method = 'BLENDED' if settings['family'] in ('add', 'blend') else 'DITHERED'
    secondary = []
    self_illum = 0.0
    current = None
    for index, layer in enumerate(layers):
        image = bpyImages[layer.texture_id] if 0 <= layer.texture_id < len(bpyImages) else None
        if index:
            secondary.append({
                'layer_index': index, 'tex_name': image.name if image else '',
                'texture_id': int(layer.texture_id), 'same_as_base': layer.texture_id == layer0.texture_id,
                'filter_mode': int(layer.filter_mode), 'alpha': float(layer.alpha),
                'two_sided': bool(layer.shading_flags & 0x10), 'unshaded': bool(layer.shading_flags & 1),
                'coord_id': int(layer.coord_id),
                'texture_animation_id': layer.texture_animation_id if layer.texture_animation_id is not None else -1,
            })
            if layer.texture_id == layer0.texture_id and layer.filter_mode in (3, 4):
                self_illum = max(self_illum, float(layer.alpha))
        color, texture_alpha = _layer_texture_nodes(nodes, links, layer, image, model, material_index, index)
        tinted = nodes.new('ShaderNodeMixRGB')
        tinted.blend_type = 'MULTIPLY'
        tinted.inputs[0].default_value = 1.0
        links.new(obj_info.outputs['Color'], tinted.inputs[1])
        links.new(color, tinted.inputs[2])
        alpha = _layer_alpha_nodes(nodes, links, layer, texture_alpha, obj_info.outputs['Alpha'],
                                   model, material_index, index)
        surface = _layer_surface(nodes, links, layer, tinted.outputs[0], alpha, material_index, index)
        family = filter_mode_semantics(layer.filter_mode)
        if current is None:
            transparent = nodes.new('ShaderNodeBsdfTransparent')
            current = transparent.outputs[0]
        if family == 'add':
            add = nodes.new('ShaderNodeAddShader')
            links.new(current, add.inputs[0])
            links.new(surface, add.inputs[1])
            current = add.outputs[0]
        elif family in ('modulate', 'modulate_2x'):
            if index == 0:
                current = surface
            else:
                # shortcut: attenuation of the existing closure is not true
                # framebuffer multiply, but never silently discard this layer.
                mix = nodes.new('ShaderNodeMixShader')
                links.new(alpha, mix.inputs[0])
                links.new(current, mix.inputs[1])
                links.new(surface, mix.inputs[2])
                current = mix.outputs[0]
        elif family == 'opaque':
            # Fading opaque is promoted to blend, just as in wc3_model.gd.
            tag = f'Mat{material_index}_L{index}'
            geoset = nodes.new('ShaderNodeMath')
            geoset.name = f'GeosetVisible_{tag}'
            geoset.operation = 'GREATER_THAN'
            geoset.inputs[1].default_value = 0.004
            links.new(obj_info.outputs['Alpha'], geoset.inputs[0])
            combined = nodes[f'LayerAlpha_{tag}'].outputs[0]
            fade = nodes.new('ShaderNodeMath')
            fade.name = f'OpaqueFade_{tag}'
            fade.operation = 'LESS_THAN'
            fade.inputs[1].default_value = 0.99
            links.new(combined, fade.inputs[0])
            opacity = nodes.new('ShaderNodeMixRGB')
            links.new(fade.outputs[0], opacity.inputs[0])
            opacity.inputs[1].default_value = (1, 1, 1, 1)
            links.new(alpha, opacity.inputs[2])
            gate = nodes.new('ShaderNodeMath')
            gate.operation = 'MULTIPLY'
            links.new(opacity.outputs[0], gate.inputs[0])
            links.new(geoset.outputs[0], gate.inputs[1])
            mix = nodes.new('ShaderNodeMixShader')
            links.new(gate.outputs[0], mix.inputs[0])
            links.new(current, mix.inputs[1])
            links.new(surface, mix.inputs[2])
            current = mix.outputs[0]
        else:
            mix = nodes.new('ShaderNodeMixShader')
            links.new(alpha, mix.inputs[0])
            links.new(current, mix.inputs[1])
            links.new(surface, mix.inputs[2])
            current = mix.outputs[0]
    mat['wc3_sec_layers'] = secondary
    mat['wc3_self_illum'] = self_illum
    links.new(current, output.inputs['Surface'])
    return mat


def create_mesh_objects(model, importProperties):
    setTeamColor = getattr(importProperties, 'set_team_color', 'RED')
    team_color_rgb = constants.TEAM_COLORS.get(setTeamColor, (1.0, 0.0, 0.0))
    mdx_path = getattr(importProperties, 'mdx_file_path', '')

    model.normalize_meshes_names()
    bpyImages = []

    REPLACEABLE_TEXTURE_PATHS = {
        1: 'ReplaceableTextures\\TeamColor\\TeamColor00.blp',
        2: 'ReplaceableTextures\\TeamGlow\\TeamGlow00.blp',
        11: 'ReplaceableTextures\\Cliff\\Cliff0.blp',
        21: '',
        31: 'ReplaceableTextures\\LordaeronTree\\LordaeronSummerTree.blp',
        32: 'ReplaceableTextures\\AshenvaleTree\\AshenTree.blp',
        33: 'ReplaceableTextures\\BarrensTree\\BarrensTree.blp',
        34: 'ReplaceableTextures\\NorthrendTree\\NorthTree.blp',
        35: 'ReplaceableTextures\\Mushroom\\MushroomTree.blp',
        36: 'ReplaceableTextures\\RuinsTree\\RuinsTree.blp',
        37: 'ReplaceableTextures\\OutlandMushroomTree\\MushroomTree.blp',
    }

    for texture in model.textures:
        is_team_color = (texture.replaceable_id == 1)
        is_team_glow = (texture.replaceable_id == 2)

        if is_team_color:
            imageFile = constants.TEAM_COLOR_IMAGES.get(setTeamColor, '')
            tex_stem = f"TeamColor_{setTeamColor}"
        elif is_team_glow:
            imageFile = constants.TEAM_GLOW_IMAGES.get(setTeamColor, '')
            tex_stem = f"TeamGlow_{setTeamColor}"
        elif texture.replaceable_id in REPLACEABLE_TEXTURE_PATHS and REPLACEABLE_TEXTURE_PATHS[texture.replaceable_id]:
            imageFile = REPLACEABLE_TEXTURE_PATHS[texture.replaceable_id]
            tex_stem = os.path.splitext(os.path.basename(imageFile))[0]
        else:
            imageFile = texture.image_file_name or ''
            tex_stem = os.path.splitext(os.path.basename(imageFile))[0] if imageFile else "Texture"

        found_path = find_texture_file(imageFile, mdx_path, importProperties)
        bpyImage = None

        if found_path:
            bpyImage = load_or_convert_texture(found_path, tex_stem)

        if not bpyImage:
            if is_team_color:
                bpyImage = create_solid_color_image(tex_stem, (team_color_rgb[0], team_color_rgb[1], team_color_rgb[2], 1.0))
            elif is_team_glow:
                bpyImage = create_solid_color_image(tex_stem, (team_color_rgb[0], team_color_rgb[1], team_color_rgb[2], 0.75))
            else:
                bpyImage = create_solid_color_image(f"{tex_stem}_placeholder", (0.5, 0.5, 0.5, 1.0), 32, 32)

        bpyImages.append(bpyImage)

    bpyMaterials = []
    for mat_idx, material in enumerate(model.materials):
        bpyMaterial = create_warcraft3_material(material, mat_idx, bpyImages, model, team_color_rgb=team_color_rgb)
        bpyMaterials.append(bpyMaterial)

    model.bpy_images = bpyImages
    model.bpy_materials = bpyMaterials

    def submission_key(mesh_index):
        source = model.meshes[mesh_index]
        material_id = source.material_id
        if material_id is None or not 0 <= material_id < len(model.materials):
            return (0, 0, 0)
        material = model.materials[material_id]
        mode = material.layers[0].filter_mode if material.layers else 0
        if mode < 2:
            return (0, 0, 0)
        return (1, material.priority_plane, mode)

    # shortcut: EEVEE sorts blended objects by origin, then submission order.
    # Imported geosets share the armature origin: construct them in WC3 order
    # (opaque first; translucent priority, then filter mode; stable within ties).
    # One Blender surface still cannot schedule individual material layers or
    # interleave PRE2/ribbons; do not move origins or change mesh/animation IDs.
    bpyObjects = [None] * len(model.meshes)
    for mesh_idx in sorted(range(len(model.meshes)), key=submission_key):
        warCraft3Mesh = model.meshes[mesh_idx]
        bpyMesh = bpy.data.meshes.new(warCraft3Mesh.name)
        bpyObject = bpy.data.objects.new(warCraft3Mesh.name, bpyMesh)
        bpy.context.collection.objects.link(bpyObject)
        bpyMesh.from_pydata(warCraft3Mesh.vertices, (), warCraft3Mesh.triangles)

        for poly in bpyMesh.polygons:
            poly.use_smooth = True

        if hasattr(warCraft3Mesh, 'normals') and warCraft3Mesh.normals and len(warCraft3Mesh.normals) == len(warCraft3Mesh.vertices) and len(bpyMesh.polygons) > 0:
            try:
                safeNormals = [
                    (0.0, 0.0, 1.0) if not (n[0] * n[0] + n[1] * n[1] + n[2] * n[2] > 1e-12) else n
                    for n in warCraft3Mesh.normals
                ]
                bpyMesh.validate()
                bpyMesh.normals_split_custom_set([safeNormals[loop.vertex_index] for loop in bpyMesh.loops])
            except Exception:
                pass

        uv_sets = getattr(warCraft3Mesh, 'uv_sets', None) or [warCraft3Mesh.uvs]
        for set_index, uvs in enumerate(uv_sets):
            name = 'UVMap' if set_index == 0 else f'UVMap.{set_index:03d}'
            uv_layer = bpyMesh.uv_layers.new(name=name).data
            for loop in bpyMesh.loops:
                if loop.vertex_index < len(uvs):
                    uv_layer[loop.index].uv = uvs[loop.vertex_index]
        bpyMesh.uv_layers.active_index = 0

        if warCraft3Mesh.material_id is not None and warCraft3Mesh.material_id < len(bpyMaterials):
            bpyMaterial = bpyMaterials[warCraft3Mesh.material_id]
            bpyMesh.materials.append(bpyMaterial)

        ga = next((g for g in model.geoset_animations if g.geoset_id == mesh_idx), None)
        if ga:
            init_c = getattr(ga, 'color', (1.0, 1.0, 1.0))
            init_a = getattr(ga, 'alpha', 1.0)
            # In Warcraft 3 MDX, if KGAO has a static track at t=0 (like Geoset 17's KGAO t=0: alpha=0.3),
            # that track value overrides the header's default `ga.alpha = 1.0`!
            if ga.animation_alpha and ga.animation_alpha.tracks_count == 1 and ga.animation_alpha.times[0] == 0:
                init_a = float(ga.animation_alpha.values[0])
            bpyObject.color = (init_c[0], init_c[1], init_c[2], init_a)
            max_anim_a = init_a
            if ga.animation_alpha and ga.animation_alpha.values:
                max_anim_a = max(max(ga.animation_alpha.values), init_a)
            bpyObject['wc3_init_alpha'] = float(init_a)
            bpyObject['wc3_max_alpha'] = float(max_anim_a)
        else:
            bpyObject.color = (1.0, 1.0, 1.0, 1.0)
            bpyObject['wc3_init_alpha'] = 1.0
            bpyObject['wc3_max_alpha'] = 1.0

        bpyObject['wc3_geoset_id'] = int(mesh_idx)
        bpyObject['wc3_selection_flags'] = int(getattr(warCraft3Mesh, 'selection_flags', 0))
        bpyObject['wc3_is_outline_shell'] = bool(is_inverted_outline_shell(model, mesh_idx))
        bpyObject['wc3_is_halo_cloud'] = bool(is_stacked_additive_halo_cloud(model, mesh_idx))

        for vertexGroupId in warCraft3Mesh.vertex_groups_ids:
            bpyObject.vertex_groups.new(name=str(vertexGroupId))

        for vertexIndex, vertexGroupIds in enumerate(warCraft3Mesh.vertex_groups):
            if not vertexGroupIds:
                continue
            weight = 1.0 / len(vertexGroupIds)
            for vertexGroupId in vertexGroupIds:
                bpyObject.vertex_groups[str(vertexGroupId)].add([vertexIndex, ], weight, 'REPLACE')

        bpyObjects[mesh_idx] = bpyObject

    return bpyObjects


def create_armature_object(model, bpyObjects, boneSize):
    model.nodes.sort(key=lambda n: n.node.id if hasattr(n, 'node') and hasattr(n.node, 'id') and n.node.id is not None else 0)
    nodes = model.nodes
    pivotPoints = model.pivot_points
    bpyArmature = bpy.data.armatures.new(model.name + ' Nodes')
    bpyArmature.display_type = 'STICK'
    bpyObject = bpy.data.objects.new(model.name + ' Nodes', bpyArmature)
    bpyObject.show_in_front = True
    bpy.context.collection.objects.link(bpyObject)
    bpy.context.view_layer.objects.active = bpyObject
    bpy.ops.object.mode_set(mode='EDIT')

    nodeTypes = set()
    boneTypes = {}
    bone_names = []
    bonesByObjectId = {}

    for indexNode, node in enumerate(nodes):
        # PIVT and the parent field are Warcraft objectIds, which need not be contiguous.
        nodeId = node.node.id
        nodePosition = pivotPoints[nodeId] if nodeId is not None and nodeId < len(pivotPoints) else (0.0, 0.0, 0.0)
        boneName = node.node.name or f"Node_{indexNode}"
        nodeTypes.add(node.type)
        bone = bpyArmature.edit_bones.new(boneName)
        bone.head = nodePosition
        bone.tail = nodePosition
        bone.tail[1] += boneSize
        bone_names.append(bone.name)
        bonesByObjectId[nodeId] = bone.name
        boneTypes[bone.name] = node.type

    nodeTypes = list(nodeTypes)
    nodeTypes.sort()

    for indexNode, node in enumerate(nodes):
        parentBoneName = bonesByObjectId.get(node.node.parent)
        if parentBoneName is not None and parentBoneName != bone_names[indexNode]:
            bpyObject.data.edit_bones[indexNode].parent = bpyObject.data.edit_bones[parentBoneName]

    for mesh in bpyObjects:
        mesh.modifiers.new(name='Armature', type='ARMATURE')
        mesh.modifiers['Armature'].object = bpyObject
        for vertexGroup in mesh.vertex_groups:
            try:
                boneName = bonesByObjectId.get(int(vertexGroup.name))
            except ValueError:
                continue
            if boneName:
                vertexGroup.name = boneName

    bpy.ops.object.mode_set(mode='POSE')

    for nodeType in nodeTypes:
        collection_name = nodeType + 's'
        bone_collection = bpyObject.data.collections.get(collection_name)
        if not bone_collection:
            bone_collection = bpyObject.data.collections.new(collection_name)

    for bone in bpyObject.pose.bones:
        bone.rotation_mode = 'XYZ'
        node_type = boneTypes.get(bone.name, 'bone')
        collection_name = node_type + 's'
        bone_collection = bpyObject.data.collections.get(collection_name)
        if bone_collection:
            bone_collection.assign(bone.bone)

    for bone in bpyObject.data.bones:
        if hasattr(bone, 'warcraft_3'):
            bone.warcraft_3.nodeType = boneTypes.get(bone.name, 'BONE').upper()

    bpy.ops.object.mode_set(mode='OBJECT')
    bpy.context.view_layer.objects.active = None
    return bpyObject, bone_names


def add_sequence_to_armature(sequenceName, armatureObject, actionName=None, duration_frames=0.0):
    warcraft3data = armatureObject.data.warcraft_3
    sequence = warcraft3data.sequencesList.add()
    sequence.name = sequenceName
    sequence.action_name = actionName or sequenceName
    sequence.glb_sequence_duration_frames = duration_frames


def _sample_track_value(track, time, start, end):
    """Sample only keys in the MDX interval (globals use their own 0..period)."""
    from bisect import bisect_right
    pairs = sorted((t, v) for t, v in zip(track.times, track.values) if start <= t <= end)
    if not pairs:
        return None
    times = [p[0] for p in pairs]
    i = bisect_right(times, time) - 1
    if i < 0:
        return pairs[0][1]
    if i >= len(pairs)-1 or not track.interpolation_type:
        return pairs[i][1]
    ta, va = pairs[i]
    tb, vb = pairs[i+1]
    t = (time-ta) / (tb-ta) if tb > ta else 0.0
    if isinstance(va, (int, float)):
        return va + (vb-va)*t
    if len(va) == 4:
        # Parsers store rotation values in Blender WXYZ order.
        qa = mathutils.Quaternion(va)
        qb = mathutils.Quaternion(vb)
        return tuple(qa.slerp(qb, t))
    return tuple(a+(b-a)*t for a,b in zip(va,vb))


def _iter_track_keyframes(track, intervalStart, intervalEnd, frameTime, global_sequences):
    """Yield subframe keys, evaluating global endpoints BEFORE clipping a clip.

    A 9-second rotation must still move in a 2-second Stand even if its next
    authored key is at 3 seconds. Integer-frame rounding also destroys 50ms
    flashes, which are common in Salvation Spire's KMTA tracks.
    """
    if track is None or not track.times or frameTime <= 0:
        return
    gsid = getattr(track, 'global_sequence_id', None)
    is_global = isinstance(gsid, int) and 0 <= gsid < len(global_sequences) and global_sequences[gsid] > 0
    length = max(intervalEnd-intervalStart, 0)
    if is_global:
        period = global_sequences[gsid]
        source = sorted(set([0, period]+[t for t in track.times if 0 <= t <= period]))
        times = {0, length}
        for repeat in range(int(length//period)+1):
            times.update(t+repeat*period for t in source if t+repeat*period <= length)
        # Sample rotations at frame rate: component Euler lerp between distant
        # quaternion keys is not WC3 slerp and can rotate around the wrong axis.
        if track.values and isinstance(track.values[0], (tuple,list)) and len(track.values[0]) == 4 and track.interpolation_type:
            times.update(i*frameTime for i in range(int(length/frameTime)+1))
        for t in sorted(times):
            phase = t % period
            if t and phase == 0:
                phase = period
            value = _sample_track_value(track, phase, 0, period)
            if value is not None:
                yield (round(t/frameTime, 8), value)
        return
    for time, value in zip(track.times, track.values):
        if intervalStart <= time <= intervalEnd:
            yield (round((time-intervalStart)/frameTime, 8), value)


def _create_node_channel(action, datablock, dataPath, axisCount, keyframes, interpolationType):
    """Create one animated channel (XYZ axes) on an action."""
    if keyframes:
        fcurves = [create_fcurve(action, datablock, dataPath, index=i) for i in range(axisCount)]
        for frame, value in keyframes:
            for i in range(axisCount):
                key = fcurves[i].keyframe_points.insert(float(frame), value[i] if i < len(value) else 0.0)
                key.interpolation = interpolationType
        return True
    return False


def create_armature_actions(armatureObject, model, frameTime, bone_names):
    nodes = model.nodes
    sequences = model.sequences
    global_sequences = model.global_sequences
    model._animation_armature_name = armatureObject.name

    def new_action(name, sequence_name, duration_frames=0.0):
        old_act = bpy.data.actions.get(name)
        if old_act and old_act.users == 0:
            try:
                bpy.data.actions.remove(old_act)
            except Exception:
                pass
        action = bpy.data.actions.new(name=name)
        action.use_fake_user = True
        action['wc3_armature_name'] = armatureObject.name
        action['wc3_sequence_name'] = sequence_name
        action['wc3_channel'] = 'armature'
        action['glb_sequence_duration_frames'] = duration_frames
        add_sequence_to_armature(sequence_name, armatureObject, action.name, duration_frames)
        return action

    action = new_action('#UNANIMATED', '#UNANIMATED')
    for indexNode, node in enumerate(nodes):
        if not (node.node.translations or node.node.rotations or node.node.scalings):
            continue
        boneName = bone_names[indexNode]
        dataPath = 'pose.bones["' + boneName + '"]'
        for i in range(3):
            fc = create_fcurve(action, armatureObject, dataPath + '.location', index=i)
            fc.keyframe_points.insert(0.0, 0.0)
        for i in range(3):
            fc = create_fcurve(action, armatureObject, dataPath + '.rotation_euler', index=i)
            fc.keyframe_points.insert(0.0, 0.0)
        for i in range(3):
            fc = create_fcurve(action, armatureObject, dataPath + '.scale', index=i)
            fc.keyframe_points.insert(0.0, 1.0)

    for sequence in sequences:
        intervalStart = sequence.interval_start
        intervalEnd = sequence.interval_end
        seq_duration = intervalEnd - intervalStart
        max_frame = round(seq_duration / frameTime) if frameTime > 0 else 0.0
        # Keep the existing rounded preview curves/range; export crops to the
        # exact source interval using this internal metadata instead.
        duration_frames = max(seq_duration / frameTime, 0.0) if frameTime > 0 else 0.0
        action = new_action(sequence.name, sequence.name, duration_frames)
        action['wc3_sequence_flags'] = int(getattr(sequence, 'flags', 0) or 0)
        for indexNode, node in enumerate(nodes):
            translations = node.node.translations
            rotations = node.node.rotations
            scalings = node.node.scalings
            if not (translations or rotations or scalings):
                continue
            boneName = bone_names[indexNode]
            dataPath = 'pose.bones["' + boneName + '"]'
            if translations:
                interpolationType = constants.INTERPOLATION_TYPE_NAMES[translations.interpolation_type]
                keys = list(_iter_track_keyframes(translations, intervalStart, intervalEnd, frameTime, global_sequences))
                if keys:
                    keys.sort(key=lambda k: k[0])
                    if keys[0][0] > 0.0:
                        keys.insert(0, (0.0, keys[0][1]))
                    if keys[-1][0] < max_frame:
                        keys.append((max_frame, keys[-1][1]))
                if not _create_node_channel(action, armatureObject, dataPath + '.location', 3, keys, interpolationType):
                    for i in range(3):
                        fc = create_fcurve(action, armatureObject, dataPath + '.location', index=i)
                        fc.keyframe_points.insert(0.0, 0.0)
                        fc.keyframe_points.insert(float(max_frame), 0.0)
            if rotations:
                interpolationType = constants.INTERPOLATION_TYPE_NAMES[rotations.interpolation_type]
                rotKeys = []
                prev_euler = None
                prev_q = None
                for frame, quat in _iter_track_keyframes(rotations, intervalStart, intervalEnd, frameTime, global_sequences):
                    q = mathutils.Quaternion(quat)
                    # Quaternion sign continuity: prevent 360-degree flips
                    if prev_q is not None and q.dot(prev_q) < 0.0:
                        q.negate()
                    prev_q = q.copy()
                    euler = q.to_euler('XYZ')
                    # Euler continuity: prevent gimbal lock / wrapping jumps
                    if prev_euler is not None:
                        euler.make_compatible(prev_euler)
                    prev_euler = euler.copy()
                    rotKeys.append((frame, (euler[0], euler[1], euler[2])))
                if rotKeys:
                    rotKeys.sort(key=lambda k: k[0])
                    if rotKeys[0][0] > 0.0:
                        rotKeys.insert(0, (0.0, rotKeys[0][1]))
                    if rotKeys[-1][0] < max_frame:
                        rotKeys.append((max_frame, rotKeys[-1][1]))
                if not _create_node_channel(action, armatureObject, dataPath + '.rotation_euler', 3, rotKeys, interpolationType):
                    for i in range(3):
                        fc = create_fcurve(action, armatureObject, dataPath + '.rotation_euler', index=i)
                        fc.keyframe_points.insert(0.0, 0.0)
                        fc.keyframe_points.insert(float(max_frame), 0.0)
            if scalings:
                interpolationType = constants.INTERPOLATION_TYPE_NAMES[scalings.interpolation_type]
                keys = list(_iter_track_keyframes(scalings, intervalStart, intervalEnd, frameTime, global_sequences))
                if keys:
                    keys.sort(key=lambda k: k[0])
                    if keys[0][0] > 0.0:
                        keys.insert(0, (0.0, keys[0][1]))
                    if keys[-1][0] < max_frame:
                        keys.append((max_frame, keys[-1][1]))
                if not _create_node_channel(action, armatureObject, dataPath + '.scale', 3, keys, interpolationType):
                    for i in range(3):
                        fc = create_fcurve(action, armatureObject, dataPath + '.scale', index=i)
                        fc.keyframe_points.insert(0.0, 1.0)
                        fc.keyframe_points.insert(float(max_frame), 1.0)
        # MDX flags bit 0 marks non-looping sequences; repeat only looping clips.
        if not (int(getattr(sequence, 'flags', 0) or 0) & 1):
            make_action_cyclic(action)


CAMERA_SENSOR_WIDTH_DEFAULT = 36.0


def fov_to_lens(fovRadians):
    if fovRadians <= 0.001:
        fovRadians = 0.001
    return CAMERA_SENSOR_WIDTH_DEFAULT / (2.0 * math.tan(fovRadians / 2.0))


def _new_tagged_action(name, sequenceName, armatureName, objectName=None, channel='object'):
    old_act = bpy.data.actions.get(name)
    if old_act and old_act.users == 0:
        try:
            bpy.data.actions.remove(old_act)
        except Exception:
            pass
    action = bpy.data.actions.new(name=name)
    action.use_fake_user = True
    action['wc3_armature_name'] = armatureName
    action['wc3_sequence_name'] = sequenceName
    if objectName:
        action['wc3_object_name'] = objectName
    action['wc3_channel'] = channel
    return action


def _write_tracked_channel(track, datablock, staticValue, armatureName, objectName, baseName, channel, sequences, frameTime, global_sequences, scalarFn=None):
    """Create one action per animation sequence for a vec3 or scalar track."""
    if not sequences:
        return None
    value0 = scalarFn(staticValue) if scalarFn else tuple(staticValue)
    axisCount = len(value0)

    action = _new_tagged_action('#UNANIMATED ' + baseName, '#UNANIMATED', armatureName, objectName, channel)
    for i in range(axisCount):
        fc = create_fcurve(action, datablock, channel, index=i)
        fc.keyframe_points.insert(0.0, value0[i])
    unanimated = action

    for sequence in sequences:
        intervalStart = sequence.interval_start
        intervalEnd = sequence.interval_end
        action = _new_tagged_action(sequence.name + ' ' + baseName, sequence.name, armatureName, objectName, channel)
        keys = []
        interpolationType = 'LINEAR'
        if track is not None and track.times:
            interpolationType = constants.INTERPOLATION_TYPE_NAMES.get(track.interpolation_type, 'LINEAR')
            for frame, value in _iter_track_keyframes(track, intervalStart, intervalEnd, frameTime, global_sequences):
                keys.append((frame, scalarFn(value) if scalarFn else value))
        if not keys:
            keys = [(0, value0)]
        fcurves = [create_fcurve(action, datablock, channel, index=i) for i in range(axisCount)]
        for frame, value in keys:
            for i in range(axisCount):
                key = fcurves[i].keyframe_points.insert(float(frame), value[i] if i < len(value) else 0.0)
                key.interpolation = interpolationType
    return unanimated


def create_cameras(model, armatureObject, frameTime):
    """Import CAMS entries as Blender cameras with an animated target empty."""
    arm_scale = armatureObject.scale[0] if armatureObject.scale and armatureObject.scale[0] else 0.03
    for camera in model.cameras:
        baseName = camera.name or 'Camera'
        cam_data = bpy.data.cameras.new(baseName)
        cam_obj = bpy.data.objects.new(baseName, cam_data)
        cam_obj.parent = armatureObject
        cam_obj.location = camera.position
        cam_data.lens = fov_to_lens(camera.field_of_view)
        cam_data.clip_start = max(camera.near_clipping_plane * arm_scale, 0.001)
        cam_data.clip_end = max(camera.far_clipping_plane * arm_scale, 0.1)
        bpy.context.collection.objects.link(cam_obj)

        targetName = baseName + ' Target'
        target_obj = bpy.data.objects.new(targetName, None)
        target_obj.empty_display_type = 'PLAIN_AXES'
        target_obj.parent = armatureObject
        target_obj.location = camera.target_position
        bpy.context.collection.objects.link(target_obj)

        constraint = cam_obj.constraints.new(type='TRACK_TO')
        constraint.target = target_obj
        constraint.track_axis = 'TRACK_NEGATIVE_Z'
        constraint.up_axis = 'UP_Y'

        obj_act = _write_tracked_channel(camera.translations, cam_obj, camera.position,
                                         armatureObject.name, cam_obj.name, cam_obj.name, 'location',
                                         model.sequences, frameTime, model.global_sequences)
        if obj_act:
            cam_obj.animation_data.action = obj_act
        tgt_act = _write_tracked_channel(camera.target_translations, target_obj, camera.target_position,
                                         armatureObject.name, target_obj.name, target_obj.name, 'location',
                                         model.sequences, frameTime, model.global_sequences)
        if tgt_act:
            target_obj.animation_data.action = tgt_act
        lens_act = _write_tracked_channel(camera.fov_track, cam_data, (camera.field_of_view,),
                                          armatureObject.name, cam_obj.name, cam_obj.name + ' (fov)', 'lens',
                                          model.sequences, frameTime, model.global_sequences,
                                          scalarFn=lambda v: (fov_to_lens(v if isinstance(v, float) else v[0]),))
        if lens_act:
            cam_data.animation_data.action = lens_act


def _light_sequence_actions(light, light_data, armatureName, sequences, frameTime, global_sequences):
    """One action per sequence carrying both 'energy' and 'color' channels."""
    def staticEnergy():
        return (max(light.intensity, 0.0) * 1000.0,)
    staticColor = tuple(light.color)
    energyFn = lambda v: (max(v, 0.0) * 1000.0,)

    unanimated = _new_tagged_action('#UNANIMATED ' + light_data.name + ' (light)', '#UNANIMATED', armatureName, light_data.name, 'light')
    for i in range(1):
        fc = create_fcurve(unanimated, light_data, 'energy', index=i)
        fc.keyframe_points.insert(0.0, staticEnergy()[i])
    for i in range(3):
        fc = create_fcurve(unanimated, light_data, 'color', index=i)
        fc.keyframe_points.insert(0.0, staticColor[i])

    for sequence in sequences:
        intervalStart = sequence.interval_start
        intervalEnd = sequence.interval_end
        action = _new_tagged_action(sequence.name + ' ' + light_data.name + ' (light)', sequence.name, armatureName, light_data.name, 'light')
        energyKeys = []
        energyInterp = 'LINEAR'
        if light.intensity_track is not None and light.intensity_track.times:
            energyInterp = constants.INTERPOLATION_TYPE_NAMES.get(light.intensity_track.interpolation_type, 'LINEAR')
            for frame, value in _iter_track_keyframes(light.intensity_track, intervalStart, intervalEnd, frameTime, global_sequences):
                energyKeys.append((frame, energyFn(value)))
        if not energyKeys:
            energyKeys = [(0, staticEnergy())]
        colorKeys = []
        colorInterp = 'LINEAR'
        if light.color_track is not None and light.color_track.times:
            colorInterp = constants.INTERPOLATION_TYPE_NAMES.get(light.color_track.interpolation_type, 'LINEAR')
            colorKeys = list(_iter_track_keyframes(light.color_track, intervalStart, intervalEnd, frameTime, global_sequences))
        if not colorKeys:
            colorKeys = [(0, staticColor)]
        fcE = create_fcurve(action, light_data, 'energy', index=0)
        for frame, value in energyKeys:
            key = fcE.keyframe_points.insert(float(frame), value[0])
            key.interpolation = energyInterp
        fcC = [create_fcurve(action, light_data, 'color', index=i) for i in range(3)]
        for frame, value in colorKeys:
            for i in range(3):
                key = fcC[i].keyframe_points.insert(float(frame), value[i] if i < len(value) else 0.0)
                key.interpolation = colorInterp
    return unanimated


def create_lights(model, armatureObject, bone_names, frameTime):
    """Import LITE entries as Blender lights parented into the node hierarchy."""
    arm_scale = armatureObject.scale[0] if armatureObject.scale and armatureObject.scale[0] else 0.03
    bonesByObjectId = {node.node.id: bone_names[index] for index, node in enumerate(model.nodes)}
    for light in model.lights:
        baseName = (light.node.name if light.node and light.node.name else 'Light')
        light_data = bpy.data.lights.new(baseName, 'POINT')
        if light.light_type == 1:
            light_data.type = 'SUN'
        light_data.color = light.color
        light_data.energy = max(light.intensity, 0.0) * 1000.0
        if light.attenuation[1] > 0 and hasattr(light_data, 'custom_distance'):
            try:
                light_data.use_custom_distance = True
                light_data.custom_distance = max(light.attenuation[1] * arm_scale, 0.01)
            except Exception:
                pass
        light_obj = bpy.data.objects.new(baseName, light_data)
        parentId = light.node.parent if light.node else None
        parentBoneName = bonesByObjectId.get(parentId)
        if parentBoneName is not None:
            light_obj.parent = armatureObject
            light_obj.parent_type = 'BONE'
            light_obj.parent_bone = parentBoneName
            light_obj.location = (0.0, 0.0, 0.0)
        else:
            light_obj.parent = armatureObject
            nodeId = light.node.id if light.node and light.node.id is not None else 0
            if 0 <= nodeId < len(model.pivot_points):
                light_obj.location = model.pivot_points[nodeId]
        bpy.context.collection.objects.link(light_obj)

        light_act = _light_sequence_actions(light, light_data, armatureObject.name,
                                            model.sequences, frameTime, model.global_sequences)
        if light_act:
            light_data.animation_data.action = light_act


def create_object_actions(model, bpyObjects, frameTime, armatureObject=None):
    """Geoset tint/alpha use the same interval and global sampling as bones."""
    arm_name = armatureObject.name if armatureObject else ''
    for animation in model.geoset_animations:
        index = animation.geoset_id
        if index is None or not 0 <= index < len(bpyObjects):
            continue
        obj = bpyObjects[index]
        defaults = tuple(animation.color) + (float(animation.alpha),)
        for sequence in [None] + list(model.sequences):
            name = sequence.name if sequence else '#UNANIMATED'
            action = _new_tagged_action(name + ' ' + obj.name, name, arm_name, obj.name)
            for track, axes in ((animation.animation_color, (0, 1, 2)),
                                (animation.animation_alpha, (3,))):
                if sequence:
                    keys = list(_iter_track_keyframes(track, sequence.interval_start,
                        sequence.interval_end, frameTime, model.global_sequences))
                else:
                    keys = []
                for component, axis in enumerate(axes):
                    curve = create_fcurve(action, obj, 'color', index=axis)
                    for frame, value in keys:
                        number = value if axis == 3 else value[component]
                        key = curve.keyframe_points.insert(float(frame), float(number))
                        key.interpolation = 'CONSTANT' if not track.interpolation_type else 'LINEAR'
                    if not keys:
                        curve.keyframe_points.insert(0., defaults[axis])
                    if sequence:
                        end = (sequence.interval_end-sequence.interval_start)/frameTime
                        for frame in (0., end):
                            curve.keyframe_points.insert(frame, curve.evaluate(frame))
                        if not (int(sequence.flags or 0) & 1):
                            curve.modifiers.new('CYCLES')


def load_warcraft_3_model(model, importProperties):
    purge_orphaned_wc3_actions()
    bpyObjects = create_mesh_objects(model, importProperties)
    armatureObject, bone_names = create_armature_object(model, bpyObjects, importProperties.bone_size)

    for obj in bpyObjects:
        obj.parent = armatureObject
        obj.matrix_parent_inverse.identity()
        obj.location = (0.0, 0.0, 0.0)
        obj.rotation_euler = (0.0, 0.0, 0.0)
        obj.scale = (1.0, 1.0, 1.0)

    g_scale = getattr(importProperties, 'global_scale', 0.03)
    if getattr(importProperties, 'import_particles', True):
        bpyImages = getattr(model, 'bpy_images', [])
        create_particle_emitter_systems(model, armatureObject, bone_names, bpyImages, g_scale)

    WC3_EMITTERS_CACHE[armatureObject.name] = model
    armatureObject['wc3_global_scale'] = g_scale

    bpyMaterials = getattr(model, 'bpy_materials', [])
    animate_texture_animations(model, bpyMaterials, importProperties.frame_time)
    animate_material_layers(model, bpyMaterials, importProperties.frame_time, armatureObject)

    if hasattr(importProperties, 'global_scale'):
        s = importProperties.global_scale
        armatureObject.scale = (s, s, s)

    armatureObject.rotation_euler[2] = -math.radians(90.0)

    if model.cameras:
        try:
            create_cameras(model, armatureObject, importProperties.frame_time)
        except Exception as e:
            print('[WarCraft 3] Error importing cameras: {0}'.format(e))
    if model.lights:
        try:
            create_lights(model, armatureObject, bone_names, importProperties.frame_time)
        except Exception as e:
            print('[WarCraft 3] Error importing lights: {0}'.format(e))

    create_armature_actions(armatureObject, model, importProperties.frame_time, bone_names)
    create_object_actions(model, bpyObjects, importProperties.frame_time, armatureObject)

    target_action = None
    target_seq_name = None
    target_idx = 0
    # Use the exact action recorded for this armature, not a global name.
    # This also keeps duplicate source sequence names in their original order.
    sequences = armatureObject.data.warcraft_3.sequencesList
    for idx, item in enumerate(sequences):
        if item.name and item.name != '#UNANIMATED':
            act = bpy.data.actions.get(item.action_name)
            if act and act.get('wc3_armature_name') == armatureObject.name:
                target_action = act
                target_seq_name = item.name
                target_idx = idx
                break
    if not target_action and sequences:
        target_action = bpy.data.actions.get(sequences[0].action_name)
        target_seq_name = '#UNANIMATED'
        target_idx = 0

    if target_action and armatureObject.animation_data:
        armatureObject.animation_data.action = target_action
        if hasattr(armatureObject.data, 'warcraft_3'):
            armatureObject.data.warcraft_3.sequencesListIndex = target_idx
        if hasattr(target_action, 'frame_range'):
            bpy.context.scene.frame_start = int(round(target_action.frame_range[0]))
            bpy.context.scene.frame_end = int(round(target_action.frame_range[1]))
            bpy.context.scene.frame_current = bpy.context.scene.frame_start

        if target_seq_name:
            for obj in bpyObjects:
                obj_act = bpy.data.actions.get(target_seq_name + ' ' + obj.name)
                if not obj_act:
                    for a in bpy.data.actions:
                        if a.get('wc3_object_name') == obj.name and a.get('wc3_sequence_name') == target_seq_name:
                            obj_act = a
                            break
                if obj_act:
                    if obj.animation_data is None:
                        obj.animation_data_create()
                    obj.animation_data.action = obj_act

    bpy.context.view_layer.objects.active = armatureObject
    armatureObject.select_set(True)
    from . import particles
    bpy.context.view_layer.update()
    particles.reset_scene(bpy.context.scene)
    particles.update_scene(bpy.context.scene)
    return armatureObject

"""Opt-in direction-D Standard display using authoritative source materials.

No RGB transfer, texture recoloring, material copies or alpha changes. Display
settings are scene-wide; use a dedicated WC3 scene. Legacy Raw preview copies
are returned to their source slots only when the user toggles that scene.
This is a visual preview choice, not exact WC3 lighting/rasterizer parity.
"""
import json
from contextlib import contextmanager
import bpy

_STATE = 'wc3_color_preview_state'
_SOURCE = 'wc3_color_preview_source'
_PROFILE = 'STANDARD'


def _is_wc3(mat):
    return mat is not None and 'wc3_filter_mode' in mat


def _settings(scene):
    v = scene.view_settings
    return {'view_transform':v.view_transform, 'look':v.look, 'exposure':v.exposure,
            'gamma':v.gamma, 'use_curve_mapping':v.use_curve_mapping}


def _restore_legacy_slots(slots):
    """Restore source pointers without editing shared mesh/material datablocks."""
    for obj,index,slot in slots:
        source = slot.material.get(_SOURCE)
        if not isinstance(source, bpy.types.Material):
            continue
        links = json.loads(obj.get('wc3_color_preview_links', '{}'))
        link = links.pop(str(index), 'OBJECT')
        # DATA can be restored without modifying shared mesh data only if its
        # authoritative source is still present there. Otherwise use an override.
        if link == 'DATA' and (index >= len(obj.data.materials)
                               or obj.data.materials[index] != source):
            link = 'OBJECT'
        slot.link = link
        if link == 'OBJECT':
            slot.material = source
        if links:
            obj['wc3_color_preview_links'] = json.dumps(links)
        elif 'wc3_color_preview_links' in obj:
            del obj['wc3_color_preview_links']


def apply_scene_profile(scene, enabled):
    """Use Standard/source materials; preserve the first saved display settings.

    No implicit migration occurs on register/load or in unrelated scenes. Legacy
    copies/groups are kept as datablocks, never purged or edited in place.
    """
    state = json.loads(scene.get(_STATE, '{}'))
    candidates = [(obj,i,slot) for obj in scene.objects if obj.type == 'MESH'
                  for i,slot in enumerate(obj.material_slots) if _is_wc3(slot.material)]
    legacy = [(obj,i,slot) for obj,i,slot in candidates
              if isinstance(slot.material.get(_SOURCE), bpy.types.Material)]
    if any(len(obj.users_scene) > 1 for obj,_,_ in (candidates if enabled else legacy)):
        raise ValueError('A WC3 object is linked to multiple scenes; use a separate object before toggling the color profile')
    if not enabled:
        if not state:
            return
        _restore_legacy_slots(legacy)
        v = scene.view_settings
        saved = state['settings']
        v.view_transform = saved['view_transform'];v.look = saved['look']
        v.exposure = saved['exposure'];v.gamma = saved['gamma'];v.use_curve_mapping = saved['use_curve_mapping']
        del scene[_STATE]
        scene['wc3_color_preview'] = False
        if 'wc3_color_preview_profile' in scene:
            del scene['wc3_color_preview_profile']
        return
    if not candidates:
        raise ValueError('This scene has no WC3 mesh/particle materials')
    if not state:
        state = {'settings':_settings(scene)}
    _restore_legacy_slots(legacy)
    v = scene.view_settings
    v.view_transform = 'Standard';v.look = 'None';v.exposure = 0;v.gamma = 1;v.use_curve_mapping = False
    scene[_STATE] = json.dumps(state)
    scene['wc3_color_preview'] = True
    scene['wc3_color_preview_profile'] = _PROFILE


@contextmanager
def suspend_for_export(scene):
    """Retain legacy saved-scene compatibility; Standard needs no export swap.

    Temporarily restore source slot links for unmigrated legacy Raw scenes.
    Restore every override in finally, including exporter failures.
    """
    slots = []
    try:
        for obj in scene.objects:
            if obj.type != 'MESH':
                continue
            restore_links = json.loads(obj.get('wc3_color_preview_links', '{}'))
            for index,slot in enumerate(obj.material_slots):
                mat = slot.material
                if mat is None or mat.get('wc3_color_preview_scene') != scene:
                    continue
                source = mat.get(_SOURCE)
                if not isinstance(source, bpy.types.Material):
                    continue
                slots.append((obj,index,slot.link,mat))
                original_link = restore_links.get(str(index), 'OBJECT')
                slot.link = original_link
                if original_link == 'OBJECT':
                    slot.material = source
        yield
    finally:
        for obj,index,link,mat in slots:
            if obj.name in bpy.data.objects and index < len(obj.material_slots):
                slot = obj.material_slots[index]
                slot.link = link
                slot.material = mat


class WARCRAFT_3_OT_color_preview(bpy.types.Operator):
    bl_idname = 'warcraft_3.color_preview'
    bl_label = 'WC3 Standard Color Preview'
    bl_description = 'Direction D: Standard display with source materials; reversible scene-wide preview, not exact game lighting'
    bl_options = {'REGISTER', 'UNDO'}
    enabled: bpy.props.BoolProperty(default=True)

    def execute(self, context):
        try:
            apply_scene_profile(context.scene, self.enabled)
        except ValueError as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        return {'FINISHED'}

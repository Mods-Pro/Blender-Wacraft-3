import bpy
from . import utils


class WarCraft3ArmatureSequenceList(bpy.types.PropertyGroup):
    name: bpy.props.StringProperty()
    action_name: bpy.props.StringProperty()
    # Internal export metadata; the rounded preview timeline remains unchanged.
    glb_sequence_duration_frames: bpy.props.FloatProperty(default=0.0, options={'HIDDEN'})


class WarCraft3ArmatureProperties(bpy.types.PropertyGroup):
    bpy_type = bpy.types.Armature
    sequencesList: bpy.props.CollectionProperty(type=WarCraft3ArmatureSequenceList)
    sequencesListIndex: bpy.props.IntProperty(update=utils.set_animation)
    particles_enabled: bpy.props.BoolProperty(name='Particles Enabled', default=True)


class WarCraft3BoneProperties(bpy.types.PropertyGroup):
    bpy_type = bpy.types.Bone
    nodeType: bpy.props.EnumProperty(
        items=[
            ('NONE', 'None', ''),
            ('BONE', 'Bone', ''),
            ('HELPER', 'Helper', ''),
            ('ATTACHMENT', 'Attachment', ''),
            ('EVENT', 'Event', ''),
            ('COLLISION_SHAPE', 'Collision Shape', ''),
            ('EMITTER', 'Emitter', ''),
            ('RIBBON', 'Ribbon', ''),
            ('LIGHT', 'Light', '')
        ],
        name='Node Type',
        update=utils.set_bone_node_type,
        default='NONE'
    )

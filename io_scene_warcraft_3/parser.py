import bpy
import os
from . import classes
from . import constants
from . import importer
from . import binary
from . import mdl


def parse_model(data, model):
    r = binary.Reader(data)
    model.name = r.gets(80)
    animationFileName = r.gets(260)
    boundsRadius = r.getf('<f')[0]
    minimumExtent = r.getf('<3f')
    maximumExtent = r.getf('<3f')
    blendTime = r.getf('<I')[0]


def parse_material_alpha(r):
    alpha = classes.WarCraft3GeosetTransformation()
    alpha.tracks_count = r.getf('<I')[0]
    alpha.interpolation_type = r.getf('<I')[0]
    globalSequenceId = r.getf('<I')[0]
    alpha.global_sequence_id = globalSequenceId if globalSequenceId != 0xffffffff else None
    for _ in range(alpha.tracks_count):
        time = r.getf('<I')[0]
        value = r.getf('<f')[0]    # alpha value
        alpha.times.append(time)
        alpha.values.append(value)
        if alpha.interpolation_type > constants.INTERPOLATION_TYPE_LINEAR:
            inTan = r.getf('<f')[0]
            outTan = r.getf('<f')[0]
    return alpha


def parse_material_texture_id(r):
    textureId = classes.WarCraft3GeosetTransformation()
    textureId.tracks_count = r.getf('<I')[0]
    textureId.interpolation_type = r.getf('<I')[0]
    globalSequenceId = r.getf('<I')[0]
    textureId.global_sequence_id = globalSequenceId if globalSequenceId != 0xffffffff else None
    for _ in range(textureId.tracks_count):
        time = r.getf('<I')[0]
        value = r.getf('<I')[0]    # texture id integer value
        textureId.times.append(time)
        textureId.values.append(value)
        if textureId.interpolation_type > constants.INTERPOLATION_TYPE_LINEAR:
            inTan = r.getf('<I')[0]
            outTan = r.getf('<I')[0]
    return textureId


def parse_track_float(r):
    """Generic single-float animation track (KFOV, KLAS, KLAE, KLAI, KLBI, KLAV...)."""
    track = classes.WarCraft3GeosetTransformation()
    track.tracks_count = r.getf('<I')[0]
    track.interpolation_type = r.getf('<I')[0]
    globalSequenceId = r.getf('<I')[0]
    track.global_sequence_id = globalSequenceId if globalSequenceId != 0xffffffff else None
    for _ in range(track.tracks_count):
        time = r.getf('<I')[0]
        value = r.getf('<f')[0]
        track.times.append(time)
        track.values.append(value)
        if track.interpolation_type > constants.INTERPOLATION_TYPE_LINEAR:
            inTan = r.getf('<f')[0]
            outTan = r.getf('<f')[0]
    return track


def parse_layers(data, version=800):
    r = binary.Reader(data)
    chunkId = r.getid(constants.CHUNK_LAYER)
    layersCount = r.getf('<I')[0]
    layers = []
    for _ in range(layersCount):
        layer = classes.WarCraft3Layer()
        inclusiveSize = r.offset + r.getf('<I')[0]
        layer.filter_mode = r.getf('<I')[0]
        layer.shading_flags = r.getf('<I')[0]
        layer.texture_id = r.getf('<I')[0]
        textureAnimationId = r.getf('<I')[0]
        layer.texture_animation_id = textureAnimationId if textureAnimationId != 0xffffffff else None
        layer.coord_id = r.getf('<I')[0]
        layer.alpha = r.getf('<f')[0]
        if version >= 900:
            layer.emissive_gain = r.getf('<f')[0]
        # v900 exists in historical emissive-only and modern full-field forms.
        # A recognized animation tag follows the short form; modern writers
        # (including mdx-m3-viewer) append the same 20 bytes as v1000.
        animation_tags = (b'KMTA', b'KMTF', b'KMTE', b'KFC3', b'KFCA', b'KFTC')
        full_v900 = (version == 900 and inclusiveSize-r.offset >= 20
                     and data[r.offset:r.offset+4] not in animation_tags)
        if version >= 1000 or full_v900:
            layer.fresnel_color = r.getf('<3f')
            layer.fresnel_opacity = r.getf('<f')[0]
            layer.fresnel_team_color = r.getf('<f')[0]
        while r.offset < inclusiveSize:
            chunkId = r.getid()
            if chunkId == constants.CHUNK_MATERIAL_ALPHA:
                layer.material_alpha = parse_material_alpha(r)
            elif chunkId == constants.CHUNK_MATERIAL_TEXTURE_ID:
                layer.material_texture_id = parse_material_texture_id(r)
            else:
                r.offset -= 4    # unknown sub-chunk: resync to the layer boundary
                break
        if r.offset < inclusiveSize:
            r.skip(inclusiveSize - r.offset)
        layers.append(layer)
    return layers


def parse_materials(data, model):
    r = binary.Reader(data)
    dataSize = len(data)
    while r.offset < dataSize:
        material = classes.WarCraft3Material()
        inclusiveSize = r.getf('<I')[0]
        priorityPlane = r.getf('<i')[0]
        flags = r.getf('<I')[0]
        material.priority_plane = priorityPlane
        material.flags = flags
        shader_size = 80 if (model.version or 800) >= 900 else 0
        if shader_size:
            material.shader = r.gets(shader_size)
        layerChunkDataSize = inclusiveSize - 12 - shader_size
        if layerChunkDataSize > 0:
            layerChunkData = data[r.offset : r.offset + layerChunkDataSize]
            r.skip(layerChunkDataSize)
            material.layers = parse_layers(layerChunkData, model.version or 800)
        model.materials.append(material)


def parse_textures(data, model):
    r = binary.Reader(data)
    dataSize = len(data)
    if dataSize % 268 != 0:
        raise Exception('bad Texture data (size % 268 != 0)')
    texturesCount = dataSize // 268
    for _ in range(texturesCount):
        texture = classes.WarCraft3Texture()
        texture.replaceable_id = r.getf('<I')[0]
        texture.image_file_name = r.gets(260)
        texture.flags = r.getf('<I')[0]
        model.textures.append(texture)


def parse_geoset_scaling(r):
    scaling = classes.WarCraft3GeosetTransformation()
    scaling.tracks_count = r.getf('<I')[0]
    scaling.interpolation_type = r.getf('<I')[0]
    globalSequenceId = r.getf('<I')[0]
    scaling.global_sequence_id = globalSequenceId if globalSequenceId != 0xffffffff else None
    for _ in range(scaling.tracks_count):
        time = r.getf('<I')[0]
        values = r.getf('<3f')    # scaling values
        scaling.times.append(time)
        scaling.values.append(values)
        if scaling.interpolation_type > constants.INTERPOLATION_TYPE_LINEAR:
            inTan = r.getf('<3f')
            outTan = r.getf('<3f')
    return scaling


def parse_geoset_rotation(r):
    rotation = classes.WarCraft3GeosetTransformation()
    rotation.tracks_count = r.getf('<I')[0]
    rotation.interpolation_type = r.getf('<I')[0]
    globalSequenceId = r.getf('<I')[0]
    rotation.global_sequence_id = globalSequenceId if globalSequenceId != 0xffffffff else None
    for _ in range(rotation.tracks_count):
        time = r.getf('<I')[0]
        rotX, rotY, rotZ, rotW = r.getf('<4f')
        if rotation.interpolation_type > constants.INTERPOLATION_TYPE_LINEAR:
            inTan = r.getf('<4f')
            outTan = r.getf('<4f')
        values = (rotW, rotX, rotY, rotZ)    # rotation values
        rotation.times.append(time)
        rotation.values.append(values)
    return rotation


def parse_geoset_translation(r):
    translation = classes.WarCraft3GeosetTransformation()
    translation.tracks_count = r.getf('<I')[0]
    translation.interpolation_type = r.getf('<I')[0]
    globalSequenceId = r.getf('<I')[0]
    translation.global_sequence_id = globalSequenceId if globalSequenceId != 0xffffffff else None
    for _ in range(translation.tracks_count):
        time = r.getf('<I')[0]
        values = r.getf('<3f')    # translation values
        translation.times.append(time)
        translation.values.append(values)
        if translation.interpolation_type > constants.INTERPOLATION_TYPE_LINEAR:
            inTan = r.getf('<3f')
            outTan = r.getf('<3f')
    return translation


def parse_node(r):
    node = classes.WarCraft3Node()
    inclusiveSize = r.offset + r.getf('<I')[0]
    node.name = r.gets(80)
    node.id = r.getf('<I')[0]
    node.parent = r.getf('<I')[0]
    if node.parent == 0xffffffff:
        node.parent = None
    node.flags = r.getf('<I')[0]
    while r.offset < inclusiveSize:
        chunkId = r.getid()
        if chunkId == constants.CHUNK_GEOSET_TRANSLATION:
            node.translations = parse_geoset_translation(r)
        elif chunkId == constants.CHUNK_GEOSET_ROTATION:
            node.rotations = parse_geoset_rotation(r)
        elif chunkId == constants.CHUNK_GEOSET_SCALING:
            node.scalings = parse_geoset_scaling(r)
        else:
            r.offset -= 4    # unknown sub-chunk: resync to the node boundary
            break
    if r.offset < inclusiveSize:
        r.skip(inclusiveSize - r.offset)
    return node


def parse_bones(data, model):
    r = binary.Reader(data)
    dataSize = len(data)
    while r.offset < dataSize:
        bone = classes.WarCraft3Bone()
        bone.node = parse_node(r)
        geosetId = r.getf('<I')[0]
        geosetAnimationId = r.getf('<I')[0]
        bone.geoset_id = geosetId if geosetId != 0xffffffff else None
        bone.geoset_animation_id = geosetAnimationId if geosetAnimationId != 0xffffffff else None
        model.nodes.append(bone)


def get_vertex_groups(matrixGroups, matrixGroupsSizes, matrixIndices):
    i = 0
    matrix = []
    for matrixGroupSize in matrixGroupsSizes:
        matrix.append(matrixIndices[i : i + matrixGroupSize])
        i += matrixGroupSize
    vertexGroups = []
    vertexGroupsIds = set()
    for matrixGroup in matrixGroups:
        if matrixGroup < len(matrix):
            vertexGroup = matrix[matrixGroup]
        else:
            vertexGroup = []
        vertexGroups.append(vertexGroup)
        for vertexGroupId in vertexGroup:
            vertexGroupsIds.add(vertexGroupId)
    vertexGroupsIds = list(vertexGroupsIds)
    vertexGroupsIds.sort()
    return vertexGroups, vertexGroupsIds


def parse_geometry(data, version=800):
    """GEOS record: tagged sub-chunks of 'tag + count + data', no size field and no fixed order."""
    r = binary.Reader(data)
    dataSize = len(data)
    mesh = classes.WarCraft3Mesh()
    mesh.name = 'temp'
    matrixGroups = []
    matrixGroupsSizes = []
    matrixIndices = []
    faceTypes = []
    while r.offset + 8 <= dataSize:
        chunkId = r.getid()
        count = r.getf('<I')[0]
        if chunkId == constants.CHUNK_VERTEX_POSITION:
            if count > (dataSize - r.offset) // 12:
                raise Exception('bad geoset vertex data (count {0})'.format(count))
            for _ in range(count):
                mesh.vertices.append(r.getf('<3f'))
        elif chunkId == constants.CHUNK_VERTEX_NORMAL:
            for _ in range(min(count, (dataSize - r.offset) // 12)):
                mesh.normals.append(r.getf('<3f'))
        elif chunkId == constants.CHUNK_FACE_TYPE_GROUP:
            faceTypes = [r.getf('<I')[0] for _ in range(count)]
        elif chunkId == constants.CHUNK_FACE_GROUP:
            r.skip(min(4 * count, dataSize - r.offset))
        elif chunkId == constants.CHUNK_FACE:
            if count % 3:
                print('[WarCraft 3] Geoset index count {0} is not a multiple of 3 '
                      '(strip/fan?); the rest of this geoset is skipped.'.format(count))
                break
            for _ in range(count // 3):
                mesh.triangles.append(r.getf('<3H'))
        elif chunkId == constants.CHUNK_VERTEX_GROUP:
            matrixGroups = [r.getf('<B')[0] for _ in range(min(count, dataSize - r.offset))]
        elif chunkId == constants.CHUNK_MATRIX_GROUP:
            matrixGroupsSizes = [r.getf('<I')[0] for _ in range(count)]
        elif chunkId == constants.CHUNK_MATRIX_INDEX:
            matrixIndices = [r.getf('<I')[0] for _ in range(count)]
            ############################################################################
            # Untagged geoset metadata, always glued to the end of the matrix list.
            mesh.material_id = r.getf('<i')[0]
            mesh.selection_group = r.getf('<I')[0]
            mesh.selection_flags = r.getf('<I')[0]
            if version >= 900:
                mesh.lod = r.getf('<i')[0]
                mesh.lod_name = r.gets(80)
            r.skip(28)    # default bounds
            extentsCount = r.getf('<I')[0]
            r.skip(min(28 * extentsCount, dataSize - r.offset))
        elif chunkId in ('TANG', 'SKIN'):
            # TANG counts float4 elements; SKIN counts uint8 bone/weight bytes.
            byte_count = count * (16 if chunkId == 'TANG' else 1)
            if byte_count > dataSize - r.offset:
                raise ValueError('Truncated Reforged ' + chunkId + ' data')
            r.skip(byte_count)
        elif chunkId == constants.CHUNK_TEXTURE_VERTEX_GROUP:
            pass    # number of uv sets; the sets themselves follow as UVBS
        elif chunkId == constants.CHUNK_VERTEX_TEXTURE_POSITION:
            uvList = []
            for _ in range(count):
                u, v = r.getf('<2f')
                uvList.append((u, 1.0 - v))
            mesh.uv_sets.append(uvList)
            if not mesh.uvs:
                mesh.uvs = uvList
        else:
            # Tagged sub-chunks carry no size field, so an unknown one cannot be skipped over.
            print('[WarCraft 3] Unknown geoset sub-chunk "{0}"; the rest of this geoset is skipped.'.format(chunkId))
            break
    vertexGroups, vertexGroupsIds = get_vertex_groups(matrixGroups, matrixGroupsSizes, matrixIndices)
    mesh.vertex_groups = vertexGroups
    mesh.vertex_groups_ids = vertexGroupsIds
    if faceTypes and any(faceType != 4 for faceType in faceTypes):
        print('[WarCraft 3] Geoset "{0}" uses face types {1}; only 4 (triangle list) is '
              'supported, strip/fan indices are read as triangles.'.format(mesh.name, faceTypes))
    ############################################################################
    return mesh


def parse_geosets(data, model):
    dataSize = len(data)
    r = binary.Reader(data)
    while r.offset < dataSize:
        inclusiveSize = r.getf('<I')[0]
        geoDataSize = inclusiveSize - 4
        geoData = data[r.offset : r.offset + geoDataSize]
        r.skip(geoDataSize)
        mesh = parse_geometry(geoData, model.version or 800)
        model.meshes.append(mesh)


def parse_attachment_visibility(r):
    chunkId = r.getid(constants.CHUNK_ATTACHMENT_VISIBILITY)
    visibility = classes.WarCraft3GeosetTransformation()
    visibility.tracks_count = r.getf('<I')[0]
    visibility.interpolation_type = r.getf('<I')[0]
    globalSequenceId = r.getf('<I')[0]
    visibility.global_sequence_id = globalSequenceId if globalSequenceId != 0xffffffff else None
    for _ in range(visibility.tracks_count):
        time = r.getf('<I')[0]
        value = r.getf('<f')[0]    # visibility value
        visibility.times.append(time)
        visibility.values.append(value)
        if visibility.interpolation_type > constants.INTERPOLATION_TYPE_LINEAR:
            inTan = r.getf('<f')[0]
            outTan = r.getf('<f')[0]
    return visibility


def parse_attachment(data, model):
    r = binary.Reader(data)
    dataSize = len(data)
    attachment = classes.WarCraft3Attachment()
    attachment.node = parse_node(r)
    path = r.gets(260)
    attachmentId = r.getf('<I')[0]
    if r.offset < dataSize:
        attachment.visibility = parse_attachment_visibility(r)
    model.nodes.append(attachment)


def parse_attachments(data, model):
    dataSize = len(data)
    r = binary.Reader(data)
    while r.offset < dataSize:
        inclusiveSize = r.getf('<I')[0]
        attachDataSize = inclusiveSize - 4
        attachData = data[r.offset : r.offset + attachDataSize]
        r.skip(attachDataSize)
        parse_attachment(attachData, model)


def parse_helpers(data, model):
    dataSize = len(data)
    r = binary.Reader(data)
    while r.offset < dataSize:
        helper = classes.WarCraft3Helper()
        helper.node = parse_node(r)
        model.nodes.append(helper)


def parse_pivot_points(data, model):
    dataSize = len(data)
    r = binary.Reader(data)
    if dataSize % 12 != 0:
        raise Exception('bad Pivot Point data (size % 12 != 0)')
    pivotPointsCount = dataSize // 12
    for _ in range(pivotPointsCount):
        model.pivot_points.append(r.getf('<3f'))


def parse_events(data, model):
    dataSize = len(data)
    r = binary.Reader(data)
    while r.offset < dataSize:
        event = classes.WarCraft3Event()
        event.node = parse_node(r)
        if r.offset + 4 <= dataSize:
            chunkId = r.getid()
            if chunkId == constants.CHUNK_TRACKS:
                tracksCount = r.getf('<I')[0]
                globalSequenceId = r.getf('<i')[0]
                event.global_sequence_id = globalSequenceId if globalSequenceId != -1 else None
                for _ in range(tracksCount):
                    event.tracks.append(r.getf('<I')[0])
            else:
                r.offset -= 4
                break    # cannot resync without a track chunk; skip the rest
        model.nodes.append(event)


def parse_collision_shapes(data, model):
    dataSize = len(data)
    r = binary.Reader(data)
    while r.offset < dataSize:
        collisionShape = classes.WarCraft3CollisionShape()
        collisionShape.node = parse_node(r)
        kind = r.getf('<I')[0]
        collisionShape.shape_type = kind
        vertices_count = 1 if kind == 2 else 2
        collisionShape.vertices = [r.getf('<3f') for _ in range(vertices_count)]
        if kind in (2, 3):
            collisionShape.bounds_radius = r.getf('<f')[0]
        model.nodes.append(collisionShape)
        model.collision_shapes.append(collisionShape)


def parse_sequences(data, model):
    r = binary.Reader(data)
    dataSize = len(data)
    if dataSize % 132 != 0:
        raise Exception('bad sequence data (size % 132 != 0)')
    sequenceCount = dataSize // 132
    for _ in range(sequenceCount):
        sequence = classes.WarCraft3Sequence()
        sequence.name = r.gets(80)
        sequence.interval_start = r.getf('<I')[0]
        sequence.interval_end = r.getf('<I')[0]
        moveSpeed = r.getf('<f')[0]
        flags = r.getf('<I')[0]
        sequence.flags = flags
        rarity = r.getf('<f')[0]
        syncPoint = r.getf('<I')[0]
        boundsRadius = r.getf('<f')[0]
        minimumExtent = r.getf('<3f')
        maximumExtent = r.getf('<3f')
        model.sequences.append(sequence)


def parse_geoset_color(r):
    color = classes.WarCraft3GeosetTransformation()
    color.tracks_count = r.getf('<I')[0]
    color.interpolation_type = r.getf('<I')[0]
    globalSequenceId = r.getf('<I')[0]
    color.global_sequence_id = globalSequenceId if globalSequenceId != 0xffffffff else None
    for _ in range(color.tracks_count):
        time = r.getf('<I')[0]
        bgr = r.getf('<3f')    # MDX geoset color value is BGR
        rgb = (bgr[2], bgr[1], bgr[0])  # Convert BGR -> RGB
        color.times.append(time)
        color.values.append(rgb)
        if color.interpolation_type > constants.INTERPOLATION_TYPE_LINEAR:
            inTan = r.getf('<3f')
            outTan = r.getf('<3f')
    return color


def parse_geoset_alpha(r):
    alpha = classes.WarCraft3GeosetTransformation()
    alpha.tracks_count = r.getf('<I')[0]
    alpha.interpolation_type = r.getf('<I')[0]
    globalSequenceId = r.getf('<I')[0]
    alpha.global_sequence_id = globalSequenceId if globalSequenceId != 0xffffffff else None
    for _ in range(alpha.tracks_count):
        time = r.getf('<I')[0]
        value = r.getf('<f')[0]    # alpha value
        alpha.times.append(time)
        alpha.values.append(value)
        if alpha.interpolation_type > constants.INTERPOLATION_TYPE_LINEAR:
            inTan = r.getf('<f')[0]
            outTan = r.getf('<f')[0]
    return alpha


def parse_geoset_animations(data, model):
    r = binary.Reader(data)
    dataSize = len(data)
    while r.offset < dataSize:
        geosetAnimation = classes.WarCraft3GeosetAnimation()
        inclusiveSize = r.offset + r.getf('<I')[0]
        alpha = r.getf('<f')[0]
        flags = r.getf('<I')[0]
        # GEOA static color is already RGB; only the animated KGAC track is BGR.
        color = r.getf('<3f')
        geosetAnimation.geoset_id = r.getf('<I')[0]
        geosetAnimation.alpha = alpha
        geosetAnimation.flags = flags
        geosetAnimation.color = color
        while r.offset < inclusiveSize:
            chunkId = r.getid()
            if chunkId == constants.CHUNK_GEOSET_COLOR:
                geosetAnimation.animation_color = parse_geoset_color(r)
            elif chunkId == constants.CHUNK_GEOSET_ALPHA:
                geosetAnimation.animation_alpha = parse_geoset_alpha(r)
            else:
                r.offset -= 4    # unknown sub-chunk: resync to the entry boundary
                break
        if r.offset < inclusiveSize:
            r.skip(inclusiveSize - r.offset)
        if not geosetAnimation.animation_color:
            geosetColor = classes.WarCraft3GeosetTransformation()
            geosetColor.tracks_count = 1
            geosetColor.interpolation_type = constants.INTERPOLATION_TYPE_NONE
            geosetColor.times = [0, ]
            geosetColor.values = [color, ]
            geosetAnimation.animation_color = geosetColor
        if not geosetAnimation.animation_alpha:
            geosetAlpha = classes.WarCraft3GeosetTransformation()
            geosetAlpha.tracks_count = 1
            geosetAlpha.interpolation_type = constants.INTERPOLATION_TYPE_NONE
            geosetAlpha.times = [0, ]
            geosetAlpha.values = [alpha, ]
            geosetAnimation.animation_alpha = geosetAlpha
        model.geoset_animations.append(geosetAnimation)


def parse_global_sequences(data, model):
    r = binary.Reader(data)
    dataSize = len(data)
    count = dataSize // 4
    for _ in range(count):
        duration = r.getf('<I')[0]
        model.global_sequences.append(duration)


def parse_cameras(data, model):
    """CAMS: [inclusiveSize][name][position][fov][far][near][target][KCTR/KFOV/KCRL/KTTR...]."""
    r = binary.Reader(data)
    dataSize = len(data)
    while r.offset < dataSize:
        camera = classes.WarCraft3Camera()
        inclusiveSize = r.offset + r.getf('<I')[0]
        camera.name = r.gets(80)
        camera.position = r.getf('<3f')
        camera.field_of_view = r.getf('<f')[0]
        camera.far_clipping_plane = r.getf('<f')[0]
        camera.near_clipping_plane = r.getf('<f')[0]
        camera.target_position = r.getf('<3f')
        while r.offset < inclusiveSize:
            chunkId = r.getid()
            if chunkId == constants.CHUNK_CAMERA_TRANSLATION:
                camera.translations = parse_geoset_translation(r)
            elif chunkId == constants.CHUNK_CAMERA_TARGET_TRANSLATION:
                camera.target_translations = parse_geoset_translation(r)
            elif chunkId == constants.CHUNK_CAMERA_FOV:
                camera.fov_track = parse_track_float(r)
            elif chunkId == constants.CHUNK_CAMERA_ROTATION:
                camera.roll_track = parse_track_float(r)
            else:
                r.offset -= 4
                break
        if r.offset < inclusiveSize:
            r.skip(inclusiveSize - r.offset)
        elif r.offset > inclusiveSize:
            r.offset = inclusiveSize
        model.cameras.append(camera)


def parse_lights(data, model):
    """LITE: [inclusiveSize][node][type][attenuation][color][intensity][ambient...][KLAS/KLAE/KLAC/KLAI/KLBI/KLBC/KLAV]."""
    r = binary.Reader(data)
    dataSize = len(data)
    while r.offset < dataSize:
        inclusiveSize = r.offset + r.getf('<I')[0]
        light = classes.WarCraft3Light()
        light.node = parse_node(r)
        light.light_type = r.getf('<I')[0]
        light.attenuation = r.getf('<2f')
        light.color = r.getf('<3f')
        light.intensity = r.getf('<f')[0]
        light.ambient_color = r.getf('<3f')
        light.ambient_intensity = r.getf('<f')[0]
        while r.offset < inclusiveSize:
            chunkId = r.getid()
            if chunkId == constants.CHUNK_LIGHT_ATTENUATION_START:
                light.attenuation_start_track = parse_track_float(r)
            elif chunkId == constants.CHUNK_LIGHT_ATTENUATION_END:
                light.attenuation_end_track = parse_track_float(r)
            elif chunkId == constants.CHUNK_LIGHT_COLOR:
                light.color_track = parse_geoset_translation(r)     # vec3 track, same layout
            elif chunkId == constants.CHUNK_LIGHT_INTENSITY:
                light.intensity_track = parse_track_float(r)
            elif chunkId == constants.CHUNK_LIGHT_AMBIENT_INTENSITY:
                light.ambient_intensity_track = parse_track_float(r)
            elif chunkId == constants.CHUNK_LIGHT_AMBIENT_COLOR:
                light.ambient_color_track = parse_geoset_translation(r)
            elif chunkId == constants.CHUNK_LIGHT_VISIBILITY:
                light.visibility_track = parse_track_float(r)
            else:
                r.offset -= 4
                break
        if r.offset < inclusiveSize:
            r.skip(inclusiveSize - r.offset)
        elif r.offset > inclusiveSize:
            r.offset = inclusiveSize
        model.nodes.append(light)
        model.lights.append(light)


def parse_texture_animations(data, model):
    r = binary.Reader(data)
    dataSize = len(data)
    while r.offset < dataSize:
        inclusiveSize = r.offset + r.getf('<I')[0]
        ta = classes.WarCraft3TextureAnimation()
        while r.offset < inclusiveSize:
            chunkId = r.gets(4)
            if chunkId == 'KTAT':
                ta.translations = parse_geoset_translation(r)
            elif chunkId == 'KTAR':
                ta.rotations = parse_geoset_rotation(r)
            elif chunkId == 'KTAS':
                ta.scalings = parse_geoset_scaling(r)
            else:
                r.offset -= 4
                break
        if r.offset < inclusiveSize:
            r.skip(inclusiveSize - r.offset)
        elif r.offset > inclusiveSize:
            r.offset = inclusiveSize
        model.texture_animations.append(ta)


def parse_particle_emitters(data, model):
    r = binary.Reader(data)
    dataSize = len(data)
    while r.offset < dataSize:
        inclusiveSize = r.offset + r.getf('<I')[0]
        emitter = classes.WarCraft3ParticleEmitter()
        emitter.node = parse_node(r)
        emitter.emission_rate = r.getf('<f')[0]
        emitter.gravity = r.getf('<f')[0]
        emitter.longitude = r.getf('<f')[0]
        emitter.latitude = r.getf('<f')[0]
        emitter.path = r.gets(260)
        emitter.life_span = r.getf('<f')[0]
        emitter.speed = r.getf('<f')[0]
        if r.offset < inclusiveSize:
            r.skip(inclusiveSize - r.offset)
        elif r.offset > inclusiveSize:
            r.offset = inclusiveSize
        model.nodes.append(emitter)
        model.particle_emitters.append(emitter)


def parse_particle_emitters_2(data, model):
    r = binary.Reader(data)
    dataSize = len(data)
    while r.offset < dataSize:
        inclusiveSize = r.offset + r.getf('<I')[0]
        emitter = classes.WarCraft3ParticleEmitter2()
        emitter.node = parse_node(r)
        emitter.speed = r.getf('<f')[0]
        emitter.variation = r.getf('<f')[0]
        emitter.latitude = r.getf('<f')[0]
        emitter.gravity = r.getf('<f')[0]
        emitter.life_span = r.getf('<f')[0]
        emitter.emission_rate = r.getf('<f')[0]
        emitter.length = r.getf('<f')[0]
        emitter.width = r.getf('<f')[0]
        emitter.filter_mode = r.getf('<I')[0]
        emitter.rows = r.getf('<I')[0]
        emitter.columns = r.getf('<I')[0]
        emitter.head_or_tail = r.getf('<I')[0]
        emitter.tail_length = r.getf('<f')[0]
        emitter.time_middle = r.getf('<f')[0]
        emitter.segment_colors = [r.getf('<3f'), r.getf('<3f'), r.getf('<3f')]
        emitter.segment_alphas = r.getf('<3B')
        emitter.segment_scaling = r.getf('<3f')
        emitter.head_life_uv = r.getf('<3I')
        emitter.head_decay_uv = r.getf('<3I')
        emitter.tail_life_uv = r.getf('<3I')
        emitter.tail_decay_uv = r.getf('<3I')
        emitter.texture_id = r.getf('<i')[0]
        emitter.squirt = r.getf('<I')[0]
        emitter.priority_plane = r.getf('<i')[0]
        emitter.replaceable_id = r.getf('<I')[0]
        while r.offset + 4 <= inclusiveSize:
            chunkId = r.getid()
            if chunkId == 'KP2V':
                emitter.visibility_track = parse_track_float(r)
            elif chunkId == 'KP2E':
                emitter.emission_rate_track = parse_track_float(r)
            elif chunkId in ('KP2S', 'KP2R', 'KP2L', 'KP2G', 'KP2W', 'KP2N'):
                attr = {'KP2S':'speed', 'KP2R':'variation', 'KP2L':'latitude',
                        'KP2G':'gravity', 'KP2W':'width', 'KP2N':'length'}[chunkId]
                setattr(emitter, attr + '_track', parse_track_float(r))
            else:
                r.offset -= 4
                break
        if r.offset < inclusiveSize:
            r.skip(inclusiveSize - r.offset)
        elif r.offset > inclusiveSize:
            r.offset = inclusiveSize
        model.nodes.append(emitter)
        model.particle_emitters_2.append(emitter)


def parse_ribbon_emitters(data, model):
    r = binary.Reader(data)
    dataSize = len(data)
    while r.offset < dataSize:
        inclusiveSize = r.offset + r.getf('<I')[0]
        emitter = classes.WarCraft3RibbonEmitter()
        emitter.node = parse_node(r)
        emitter.height_above = r.getf('<f')[0]
        emitter.height_below = r.getf('<f')[0]
        emitter.alpha = r.getf('<f')[0]
        emitter.color = r.getf('<3f')
        emitter.life_span = r.getf('<f')[0]
        emitter.texture_slot = r.getf('<I')[0]
        emitter.emission_rate = r.getf('<I')[0]
        emitter.rows = r.getf('<I')[0]
        emitter.columns = r.getf('<I')[0]
        emitter.material_id = r.getf('<i')[0]
        emitter.gravity = r.getf('<f')[0]
        if r.offset < inclusiveSize:
            r.skip(inclusiveSize - r.offset)
        elif r.offset > inclusiveSize:
            r.offset = inclusiveSize
        model.nodes.append(emitter)
        model.ribbon_emitters.append(emitter)


def parse_version(data, model):
    r = binary.Reader(data)
    version = r.getf('<I')[0]
    model.version = version
    if version not in constants.MDX_SUPPORTED_VERSIONS:
        print('[WarCraft 3] Warning: unusual MDX format version {0}; '
              'attempting to load it anyway.'.format(version))


def parse_mdx(data, importProperties):
    dataSize = len(data)
    r = binary.Reader(data)
    r.getid(constants.CHUNK_MDX_MODEL)
    model = classes.WarCraft3Model()
    while r.offset < dataSize:
        chunkId = r.getid(constants.SUB_CHUNKS_MDX_MODEL, debug=True)
        chunkSize = r.getf('<I')[0]
        chunkData = data[r.offset : r.offset + chunkSize]
        r.skip(chunkSize)
        if chunkId == constants.CHUNK_VERSION:
            parse_version(chunkData, model)
        elif chunkId == constants.CHUNK_GEOSET:
            parse_geosets(chunkData, model)
        elif chunkId == constants.CHUNK_TEXTURE:
            parse_textures(chunkData, model)
        elif chunkId == constants.CHUNK_MATERIAL:
            parse_materials(chunkData, model)
        elif chunkId == constants.CHUNK_MODEL:
            parse_model(chunkData, model)
        elif chunkId == constants.CHUNK_BONE:
            parse_bones(chunkData, model)
        elif chunkId == constants.CHUNK_PIVOT_POINT:
            parse_pivot_points(chunkData, model)
        elif chunkId == constants.CHUNK_HELPER:
            parse_helpers(chunkData, model)
        elif chunkId == constants.CHUNK_ATTACHMENT:
            parse_attachments(chunkData, model)
        elif chunkId == constants.CHUNK_EVENT_OBJECT:
            parse_events(chunkData, model)
        elif chunkId == constants.CHUNK_COLLISION_SHAPE:
            parse_collision_shapes(chunkData, model)
        elif chunkId == constants.CHUNK_SEQUENCE:
            parse_sequences(chunkData, model)
        elif chunkId == constants.CHUNK_GEOSET_ANIMATION:
            parse_geoset_animations(chunkData, model)
        elif chunkId == constants.CHUNK_GLOBAL_SEQUENCE:
            parse_global_sequences(chunkData, model)
        elif chunkId == constants.CHUNK_TEXTURE_ANIMATION:
            parse_texture_animations(chunkData, model)
        elif chunkId == constants.CHUNK_PARTICLE_EMITTER:
            parse_particle_emitters(chunkData, model)
        elif chunkId == constants.CHUNK_PARTICLE_EMITTER_2:
            parse_particle_emitters_2(chunkData, model)
        elif chunkId == constants.CHUNK_RIBBON_EMITTER:
            parse_ribbon_emitters(chunkData, model)
        elif chunkId == constants.CHUNK_CAMERA:
            parse_cameras(chunkData, model)
        elif chunkId == constants.CHUNK_LIGHT:
            parse_lights(chunkData, model)
    return importer.load_warcraft_3_model(model, importProperties)


def load_mdx(importProperties):
    """Load a WarCraft 3 model: binary .mdx, or the text .mdl form of the same data."""
    mdxPath = importProperties.mdx_file_path
    with open(mdxPath, 'rb') as mdxFile:
        mdxFileData = mdxFile.read()
    if mdxFileData[:4] != b'MDLX':
        if b'\x00' in mdxFileData[:64]:
            raise Exception('"{0}" is not a WarCraft 3 model: missing the MDLX header.'.format(
                os.path.basename(mdxPath)))
        return importer.load_warcraft_3_model(mdl.parse_mdl(mdxFileData), importProperties)
    return parse_mdx(mdxFileData, importProperties)

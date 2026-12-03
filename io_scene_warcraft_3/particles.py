"""WC3 PRE2 preview: continuous fixed-step simulation and camera-facing quads.

Preview prewarming and deterministic RNG are conventions, not bit-identical WC3.
Source metadata and disabled native particle markers remain for compatibility.
"""
import math
import json
import random
from contextlib import contextmanager

import bpy
from bpy.app.handlers import persistent
from mathutils import Matrix, Quaternion, Vector

_RENDERING = False
_UPDATING = False
_SUSPENDED = 0
_STATES = {}
_CLOCKS = {}
_SIGNATURES = {}
_TIMER = globals().get('_TIMER')  # Retain timer identity across Blender's module reload.


def material_filter_mode(pre2_mode):
    """PRE2 has its own enum, NOT the geoset FilterMode enum."""
    return {0: 2, 1: 3, 2: 5, 3: 6, 4: 1}.get(int(pre2_mode), 2)


def segment_value(values, middle, age, bias=0.005):
    """Whiteout/WC3 three-key curve, including its per-segment sample inset."""
    middle = min(max(float(middle), 0.0), 1.0)
    age = min(max(float(age), 0.0), 1.0)
    if age <= middle:
        i, t = 0, age / middle if middle > 0 else 0.0
    else:
        i, t = 1, (age - middle) / (1.0 - middle) if middle < 1 else 1.0
    t = bias + (1.0 - 2.0 * bias) * min(max(t, 0.0), 1.0)
    return float(values[i]) * (1-t) + float(values[i+1]) * t


def atlas_cell(age, middle, life_uv, decay_uv, cell_count):
    """Sample inclusive authored UV intervals; never advance beyond the atlas."""
    if age <= middle:
        interval, phase = life_uv, age / middle if middle > 0 else 0.0
    else:
        interval = decay_uv
        phase = (age-middle) / (1-middle) if middle < 1 else 1.0
    phase = .005 + .99 * min(max(phase, 0.0), 1.0)
    first, last, repeats = (int(v) for v in interval)
    if repeats > 1:
        phase = (phase * repeats) % 1.0
    if last >= first:
        cell = int(first + (last-first+1) * phase)
    else:
        cell = int(first+1 + (last-first-1) * phase)
    return min(max(cell, 0), max(int(cell_count)-1, 0))


def _new_material(emitter, image, index):
    # Reuse the layer blend state/alpha-key/additive fix, not a second shader dialect.
    from . import classes, importer
    layer = classes.WarCraft3Layer()
    layer.filter_mode = material_filter_mode(emitter.filter_mode)
    layer.shading_flags = 0x11
    source = classes.WarCraft3Material()
    source.layers = [layer]
    mat = importer.create_warcraft3_material(source, index, [image] if image else [])
    mat.name = f'W3_PartMat_{emitter.node.name}_{index}'
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    vertex = nodes.new('ShaderNodeVertexColor')
    vertex.layer_name = 'WC3ParticleColor'
    obj_info = next(n for n in nodes if n.type == 'OBJECT_INFO')
    for link in list(links):
        if link.from_node == obj_info:
            links.new(vertex.outputs['Alpha' if link.from_socket.name == 'Alpha' else 'Color'], link.to_socket)
    nodes.remove(obj_info)
    mat['wc3_particle_filter_mode'] = int(emitter.filter_mode)
    if emitter.filter_mode in (0, 1):
        mat.surface_render_method = 'BLENDED'
    mat['wc3_preview_approximation'] = 'WC3 fixed-step PRE2 preview; deterministic RNG and prewarm'
    return mat


def create_systems(model, armature, bone_names, images, global_scale):
    """Retain disabled native markers; draw a continuous PRE2 simulation preview."""
    if not model.particle_emitters_2:
        return []
    from . import importer
    scene = bpy.context.scene
    collection = bpy.data.collections.new('WarCraft 3 Particles')
    scene.collection.children.link(collection)
    collection['wc3_particle_armature'] = armature.name
    armature['wc3_particle_collection'] = collection.name
    armature['wc3_particle_sequences'] = json.dumps([
        [getattr(q, 'name', ''), q.interval_start, q.interval_end, int(getattr(q, 'flags', 0) or 0)]
        for q in model.sequences])
    armature['wc3_particle_global_sequences'] = list(model.global_sequences)
    bones_by_id = {n.node.id: bone_names[i] for i, n in enumerate(model.nodes)}
    fps = scene.render.fps / scene.render.fps_base
    duration_ms = max((s.interval_end-s.interval_start for s in model.sequences), default=1000)
    end_frame = max(math.ceil(duration_ms * fps / 1000), 1)
    created = []
    for index, emitter in enumerate(model.particle_emitters_2):
        bone = bones_by_id.get(emitter.node.id)
        if bone is None:
            continue
        name = emitter.node.name or f'Emitter_{index}'
        # Width/Length are the emitter rectangle, in SOURCE units (parent scales it).
        x, y = emitter.length * .5, emitter.width * .5
        mesh = bpy.data.meshes.new(f'W3_Em_{name}_{index}')
        mesh.from_pydata([(-x,-y,0),(x,-y,0),(x,y,0),(-x,y,0)], [], [(0,1,2,3)])
        obj = bpy.data.objects.new(f'W3_Emitter_{name}_{index}', mesh)
        collection.objects.link(obj)
        cache_key = (scene.as_pointer(), obj.as_pointer())
        _STATES.pop(cache_key, None)
        _SIGNATURES.pop(cache_key, None)
        obj.parent, obj.parent_type, obj.parent_bone = armature, 'BONE', bone
        obj.location = (0, -armature.data.bones[bone].length, 0)
        obj.show_instancer_for_viewport = obj.show_instancer_for_render = False
        image = images[emitter.texture_id] if 0 <= emitter.texture_id < len(images) else None
        meta = {
            'wc3_type': 'emitter', 'wc3_emitter_name': name, 'wc3_bone': bone,
            'wc3_speed': float(emitter.speed * global_scale),
            'wc3_variation': float(emitter.variation), 'wc3_latitude': float(emitter.latitude),
            'wc3_cone_angle': float(emitter.latitude),
            'wc3_gravity': float(emitter.gravity * global_scale),
            'wc3_life_span': float(emitter.life_span), 'wc3_emission_rate': float(emitter.emission_rate),
            'wc3_width': float(emitter.width * global_scale),
            'wc3_length': float(emitter.length * global_scale),
            'wc3_filter_mode': int(emitter.filter_mode),
            'wc3_rows': max(int(emitter.rows), 1), 'wc3_columns': max(int(emitter.columns), 1),
            'wc3_colors': [list(c) for c in emitter.segment_colors],
            'wc3_alphas': [float(a/255) for a in emitter.segment_alphas],
            'wc3_scaling': [float(v) for v in emitter.segment_scaling],
            'wc3_time_middle': float(emitter.time_middle), 'wc3_global_scale': float(global_scale),
            'wc3_head_or_tail': int(emitter.head_or_tail),
            'wc3_tail_length': float(emitter.tail_length), 'wc3_node_flags': int(emitter.node.flags),
            'wc3_head_life_uv': list(emitter.head_life_uv),
            'wc3_head_decay_uv': list(emitter.head_decay_uv),
            'wc3_tail_life_uv': list(emitter.tail_life_uv),
            'wc3_tail_decay_uv': list(emitter.tail_decay_uv),
            'wc3_seed': index + 17, 'wc3_squirt': int(emitter.squirt),
        }
        tracks = {}
        for attr in ('speed', 'variation', 'latitude', 'gravity', 'width', 'length',
                     'visibility', 'emission_rate'):
            track = getattr(emitter, attr + '_track', None)
            if track is not None:
                tracks[attr] = {k: getattr(track, k) for k in
                                ('times', 'values', 'interpolation_type', 'global_sequence_id')}
        meta['wc3_particle_tracks'] = json.dumps(tracks)
        if image:
            meta['wc3_texture'] = image.name
        for key, value in meta.items():
            obj[key] = value
            armature.data.bones[bone][key] = value
        preview_mesh = bpy.data.meshes.new(f'W3_PreviewMesh_{name}_{index}')
        preview = bpy.data.objects.new(f'W3_Preview_{name}_{index}', preview_mesh)
        collection.objects.link(preview)
        preview['wc3_type'] = 'particle_preview'
        preview['wc3_emitter_object'] = obj.name
        preview_mesh.materials.append(_new_material(emitter, image, index))
        obj['wc3_preview_object'] = preview.name
        obj['wc3_preview_approximation'] = 'fixed120Hz PRE2; prewarmed idle; deterministic RNG; interpolated birth pose'
        marker = obj.modifiers.new(name='W3_Particles', type='PARTICLE_SYSTEM')
        marker.show_viewport = marker.show_render = False
        ps = marker.particle_system
        ps.seed = index
        settings = ps.settings
        settings.type, settings.physics_type = 'EMITTER', 'NEWTON'
        settings.emit_from = 'FACE'
        settings.frame_start, settings.frame_end = 0, end_frame
        settings.count = max(0, round(max(emitter.emission_rate, 0) * end_frame / fps))
        settings.lifetime = max(emitter.life_span * fps, 1.0)  # Native Blender minimum: one frame.
        settings.normal_factor = emitter.speed * global_scale
        settings.factor_random = max(emitter.variation, 0) * abs(settings.normal_factor)
        gravity = abs(scene.gravity.z) if scene.use_gravity else 0
        settings.effector_weights.gravity = emitter.gravity * global_scale / gravity if gravity else 0
        settings.render_type, settings.display_method = 'NONE', 'NONE'
        settings.display_percentage = 100
        created.append(obj)
    return created


def _view_rotation(scene):
    if not _RENDERING and not bpy.app.background:
        for window in bpy.context.window_manager.windows:
            if window.scene != scene:
                continue
            for area in window.screen.areas:
                if area.type == 'VIEW_3D':
                    return area.spaces.active.region_3d.view_rotation.copy()
    if scene.camera:
        return scene.camera.matrix_world.to_quaternion()
    return Quaternion()


class PlaybackClock:
    """Unwrap live timeline loops, but keep explicit paused scrubbing deterministic."""
    def __init__(self):
        self.frame = None
        self.time = 0.0
        self.playing = False
        self.sequence = None

    def sample(self, frame, start, end, fps, playing, sequence=None):
        fps = max(float(fps), 1e-6)
        if self.frame is None or sequence != self.sequence:
            self.time = (frame-start)/fps
        elif frame != self.frame or sequence != self.sequence:
            if playing and sequence == self.sequence:
                delta = frame-self.frame
                span = end-start+1
                if delta < 0 and (self.frame >= end-2 or -delta > span*.5):
                    delta += span
                if delta >= 0:
                    self.time += delta/fps
                else:
                    self.time = (frame-start)/fps
            elif not playing:
                self.time = (frame-start)/fps
        self.frame, self.playing, self.sequence = frame, playing, sequence
        return self.time

class ParticleSimulation:
    """WC3 cone/rectangle births and gravity; independent of Blender's point cache."""
    STEP = 1.0/120.0

    def __init__(self, metadata):
        self.meta = dict(metadata)
        self.rng = random.Random(int(metadata.get('wc3_seed', 17)))
        self.alive = []
        self.time = 0.0
        self.target = 0.0
        self.carry = 0.0
        self.serial = 0
        self.placement = None
        self.squirt_done = False

    def spawn(self, born, placement, params=None):
        p = self.meta if params is None else params
        # Source Width/Length naming is reversed with respect to local X/Y.
        position = Vector((self.rng.uniform(-.5,.5)*p['wc3_length'],
                           self.rng.uniform(-.5,.5)*p['wc3_width'], 0))
        latitude = math.radians(p.get('wc3_latitude', 0))*self.rng.uniform(-1,1)
        longitude = 0 if int(self.meta.get('wc3_node_flags', 0)) & 0x20000 else math.tau
        longitude *= self.rng.uniform(-1,1)
        speed = p['wc3_speed']*(1+self.rng.uniform(-1,1)*p.get('wc3_variation',0))
        vx = speed*math.sin(latitude)
        velocity = Vector((vx*math.cos(longitude),vx*math.sin(longitude),speed*math.cos(latitude)))
        if not int(self.meta.get('wc3_node_flags',0)) & 0x80000:
            position = placement @ position
            velocity = placement.to_3x3() @ velocity
        self.serial += 1
        item = {'position':position, 'velocity':velocity, 'born':float(born), 'id':self.serial}
        self.alive.append(item)
        return item

    def advance(self, target, placement, sampler=None):
        """Fixed120Hz ticks, exact fractional birth time, bounded to the particle lifetime."""
        target = float(target)
        if target < self.time-1e-8:
            return
        previous_target = self.target
        previous_placement = self.placement if self.placement is not None else placement
        span = target-previous_target
        step = self.STEP
        life = max(float(self.meta['wc3_life_span']), 1e-6)
        while self.time < target-1e-9:
            step = min(self.STEP, target-self.time)
            end = self.time+step
            params = sampler(end) if sampler else self.meta
            gravity = Vector((0,0,-params['wc3_gravity']))
            for particle in self.alive:
                particle['position'] += particle['velocity']*step+gravity*(.5*step*step)
                particle['velocity'] += gravity*step
            self.alive = [p for p in self.alive if end-p['born'] < life-1e-9]
            amount = max(float(params['wc3_emission_rate']),0) if params.get('wc3_visibility',1)>.004 else 0
            squirt = bool(self.meta.get('wc3_squirt')) and not params.get('wc3_squirt_continuous', False)
            births = []
            if squirt:
                crossed = sampler.events_between(self.time, end, include_start=self.time <= 1e-9) if sampler and hasattr(sampler, 'events_between') else []
                for token, event_amount, born in crossed:
                    event_params = sampler(born) if sampler else params
                    if event_params.get('wc3_visibility', 1) > .004:
                        births.extend((born, event_params) for _ in range(min(max(int(float(event_amount)), 0), 500)))
            else:
                self.carry += amount*step
                count = int(self.carry+1e-9)
                self.carry -= count
                if amount > 0:
                    for index in range(count):
                        born = end-(self.carry+count-index-1)/amount
                        births.append((born, params))
            # shortcut: protect the UI from corrupt extreme-rate assets; no fixture is capped.
            for born, birth_params in births[:max(4096-len(self.alive),0)]:
                fraction = min(max((born-previous_target)/span,0),1) if span>0 else 1
                birth_placement = previous_placement.lerp(placement, fraction)
                particle = self.spawn(born,birth_placement,birth_params)
                age = end-born
                particle['position'] += particle['velocity']*age+gravity*(.5*age*age)
                particle['velocity'] += gravity*age
            self.time = end
        self.target, self.placement = target, placement.copy()

    def prewarm(self, placement, sampler=None):
        if self.meta.get('wc3_squirt'):
            return
        self.time = -math.ceil(max(self.meta['wc3_life_span'],0)/self.STEP)*self.STEP
        self.target = self.time
        self.advance(0.0,placement,sampler)

    def world_position(self, particle, placement):
        dt = max(self.target-self.time,0)
        gravity = float(self.meta['wc3_gravity'])
        position = particle['position']+particle['velocity']*dt+Vector((0,0,-.5*gravity*dt*dt))
        return placement @ position if int(self.meta.get('wc3_node_flags',0)) & 0x80000 else position


def _track_value(track, time_ms, default, start, end, globals_, global_ms):
    pairs = [(t,v) for t,v in zip(track.get('times',[]),track.get('values',[]))]
    gsid = track.get('global_sequence_id')
    if isinstance(gsid,int) and 0<=gsid<len(globals_) and globals_[gsid]>0:
        time_ms = global_ms % globals_[gsid]
    else:
        pairs = [(t,v) for t,v in pairs if start<=t<=end]
    if not pairs:
        return default
    pairs.sort()
    if time_ms<=pairs[0][0]: return pairs[0][1]
    for (ta,va),(tb,vb) in zip(pairs,pairs[1:]):
        if time_ms<tb:
            if not track.get('interpolation_type') or tb==ta: return va
            return va+(vb-va)*(time_ms-ta)/(tb-ta)
    return pairs[-1][1]


def _sampler(obj, scene, elapsed):
    tracks = json.loads(obj.get('wc3_particle_tracks','{}'))
    metadata = dict(obj.items())
    parent = obj.parent
    action = parent.animation_data.action if parent and parent.animation_data else None
    name = action.get('wc3_sequence_name','') if action else ''
    sequences = json.loads(parent.get('wc3_particle_sequences','[]')) if parent else []
    interval = next(((a,b,flags) for row in sequences if len(row) >= 4
                     for n,a,b,flags in [row] if n==name), None)
    if interval is None:
        interval = next(((a,b,0) for row in sequences if len(row) >= 3
                         for n,a,b in [row[:3]] if n==name),(0,1e12,0))
    start,end,sequence_flags = interval
    looping = not (int(sequence_flags) & 1)
    duration = max(end-start,1)
    globals_ = parent.get('wc3_particle_global_sequences',[]) if parent else []
    scale = obj['wc3_global_scale']
    emission = tracks.get('emission_rate', {})
    global_id = emission.get('global_sequence_id')
    has_rate_keys = bool(emission.get('times')) and bool(emission.get('values'))
    global_emission = not has_rate_keys or (isinstance(global_id, int) and 0 <= global_id < len(globals_) and globals_[global_id] > 0)

    def sample(t):
        values = metadata.copy()
        offset_ms = t*1000
        local_ms = start + (offset_ms % duration if looping else min(max(offset_ms, 0), duration))
        if metadata.get('wc3_squirt'):
            values['wc3_squirt_continuous'] = bool(global_emission)
        for attr,track in tracks.items():
            key = 'wc3_'+attr
            factor = scale if attr in ('speed','gravity','width','length') else 1
            default = values.get(key,1 if attr=='visibility' else 0)/factor
            values[key] = factor*_track_value(track,local_ms,default,start,end,globals_,t*1000)
        return values

    def events_between(t0, t1, include_start=False):
        if global_emission or not emission or t1 < t0:
            return []
        result = []
        period = duration / 1000.0
        if period <= 0:
            return result
        for index, (key_ms, value) in enumerate(zip(emission.get('times', ()), emission.get('values', ()))):
            key_ms = float(key_ms)
            # Looping clips have a half-open interval; a one-shot visits its terminal key once.
            if not (start <= key_ms <= end) or (looping and key_ms == end):
                continue
            phase_ms = key_ms-start
            base = phase_ms/1000.0
            first = math.floor((t0-base)/period)-1 if looping else 0
            last = math.ceil((t1-base)/period)+1 if looping else 0
            for loop in range(first, last+1):
                event_time = base + loop*period
                after_start = event_time > t0+1e-9 or (include_start and event_time >= t0-1e-9)
                if after_start and event_time <= t1+1e-9:
                    result.append(((index, loop), float(value), event_time))
        result.sort(key=lambda event: (event[2], event[0][0]))
        return result

    sample.events_between = events_between
    return sample


def reset_scene(scene):
    """Drop pre-transform import/undo caches before rebuilding from final pose."""
    sid = scene.as_pointer()
    for cache in (_STATES, _SIGNATURES):
        for key in list(cache):
            if key[0] == sid:
                del cache[key]
    for key in list(_CLOCKS):
        if key == sid or (isinstance(key, tuple) and key[0] == sid):
            del _CLOCKS[key]


def _placement(obj):
    # Source emitter offsets are already in Blender units; remove only globalScale,
    # not animated bone scale, from the matrix to avoid applying globalScale twice.
    matrix = obj.matrix_world.copy()
    scale = max(float(obj['wc3_global_scale']),1e-12)
    for i in range(3):
        for j in range(3): matrix[i][j] /= scale
    return matrix


@contextmanager
def suspend_updates():
    """Do not simulate/edit preview geometry during glTF's per-frame baking."""
    global _SUSPENDED
    _SUSPENDED += 1
    try:
        yield
    finally:
        _SUSPENDED -= 1


def update_scene(scene, depsgraph=None, view_rotation=None):
    """Advance continuous PRE2 time; rebuild only changed pose/time/camera geometry."""
    global _UPDATING
    if _UPDATING or _SUSPENDED:
        return
    emitters = [o for o in scene.objects if o.get('wc3_preview_object')]
    if not emitters:
        return
    _UPDATING = True
    try:
        playing = not _RENDERING and any(w.scene==scene and w.screen.is_animation_playing
                                       for w in bpy.context.window_manager.windows)
        sid = scene.as_pointer()
        rotation = view_rotation if view_rotation is not None else _view_rotation(scene)
        right,up,normal = (rotation @ Vector(v) for v in ((1,0,0),(0,1,0),(0,0,1)))
        for obj in emitters:
            preview = scene.objects.get(obj['wc3_preview_object'])
            if preview is None:
                continue
            key = (sid,obj.as_pointer())
            parent = obj.parent
            action = parent.animation_data.action if parent and parent.animation_data else None
            action_key = (parent.as_pointer() if parent else 0, action.as_pointer() if action else 0)
            # Models may switch independently, even when scene time is unchanged.
            clock_key = (sid, parent.as_pointer() if parent else obj.as_pointer())
            clock = _CLOCKS.setdefault(clock_key, PlaybackClock())
            now = clock.sample(scene.frame_current_final, scene.frame_start, scene.frame_end,
                               scene.render.fps/scene.render.fps_base, playing, action_key)
            placement = _placement(obj)
            signature = (round(now,9),tuple(rotation),tuple(v for row in placement for v in row),action_key)
            if _SIGNATURES.get(key)==signature:
                continue
            sim = _STATES.get(key)
            sampler = _sampler(obj,scene,now)
            if (sim is None or now<sim.target-1e-8
                    or _SIGNATURES.get(key, (None,))[-1] != action_key):
                sim = ParticleSimulation(obj)
                sim.prewarm(placement,sampler)
                _STATES[key] = sim
            sim.advance(max(now,0),placement,sampler)
            vertices,faces,uvs,colors = [],[],[],[]
            middle = min(max(obj['wc3_time_middle'],0.0),1.0)
            rows,cols = obj['wc3_rows'],obj['wc3_columns']
            life = max(float(obj['wc3_life_span']),1e-6)
            pieces = []
            for particle in sim.alive:
                age = min(max((max(now,0)-particle['born'])/life,0),1)
                alpha = segment_value(obj['wc3_alphas'],middle,age)
                if alpha<=.004:
                    continue
                size = max(segment_value(obj['wc3_scaling'],middle,age),0)*obj['wc3_global_scale']
                color = [segment_value([c[i] for c in obj['wc3_colors']],middle,age) for i in range(3)]+[alpha]
                center = sim.world_position(particle,placement)
                r,u = right*size,up*size
                if int(obj['wc3_node_flags']) & 0x100000:
                    velocity = particle['velocity'].copy()
                    velocity.z = 0
                    if int(obj['wc3_node_flags']) & 0x80000:
                        velocity = placement.to_3x3() @ velocity
                    if velocity.length>1e-6:
                        u = velocity.normalized()*size
                        r = u.cross(normal).normalized()*size
                for tail in ([False,True] if obj['wc3_head_or_tail']==2 else [obj['wc3_head_or_tail']==1]):
                    cell = atlas_cell(age,middle,obj['wc3_tail_life_uv' if tail else 'wc3_head_life_uv'],
                                      obj['wc3_tail_decay_uv' if tail else 'wc3_head_decay_uv'],rows*cols)
                    c,rr,uu = center,r,u
                    if tail:
                        velocity = particle['velocity']
                        if int(obj['wc3_node_flags']) & 0x80000:
                            velocity = placement.to_3x3() @ velocity
                        length = velocity*obj['wc3_tail_length']
                        if length.length<1e-6: continue
                        uu = length*.5
                        rr = length.cross(normal).normalized()*size
                        c = center-uu
                    pieces.append((c.dot(normal),c,rr,uu,cell,color))
            # WC3 blended smoke is transparent and needs back-to-front faces.
            pieces.sort(key=lambda q:q[0])
            for _,c,r,u,cell,col in pieces:
                offset = len(vertices)
                vertices.extend([c-r-u,c+r-u,c+r+u,c-r+u])
                faces.append((offset,offset+1,offset+2,offset+3))
                x,y = cell%cols,cell//cols
                uvs.extend([(x/cols,1-(y+1)/rows),((x+1)/cols,1-(y+1)/rows),
                            ((x+1)/cols,1-y/rows),(x/cols,1-y/rows)])
                colors.extend([col]*4)
            mesh = preview.data
            if len(mesh.vertices)!=len(vertices):
                mesh.clear_geometry()
                mesh.from_pydata(vertices,[],faces)
            elif vertices:
                mesh.vertices.foreach_set('co',[v for xyz in vertices for v in xyz])
            uv = mesh.uv_layers.get('UVMap') or mesh.uv_layers.new(name='UVMap')
            attr = mesh.color_attributes.get('WC3ParticleColor') or mesh.color_attributes.new(
                name='WC3ParticleColor',type='FLOAT_COLOR',domain='CORNER')
            if uvs:
                uv.data.foreach_set('uv',[v for pair in uvs for v in pair])
                attr.data.foreach_set('color',[v for col in colors for v in col])
            mesh.update()
            preview['wc3_update_serial'] = int(preview.get('wc3_update_serial',0))+1
            _SIGNATURES[key] = signature
    finally:
        _UPDATING = False


@persistent
def _reset_after_load_or_undo(*args):
    _STATES.clear()
    _CLOCKS.clear()
    _SIGNATURES.clear()


@persistent
def _frame_post(scene, depsgraph=None):
    update_scene(scene, depsgraph)


@persistent
def _render_begin(scene, *args):
    global _RENDERING
    _RENDERING = True
    update_scene(scene)


@persistent
def _render_end(scene, *args):
    global _RENDERING
    _RENDERING = False


def _timer():
    if not _RENDERING:
        for window in bpy.context.window_manager.windows:
            update_scene(window.scene)
    return .05


def register():
    global _TIMER
    unregister()
    bpy.app.handlers.frame_change_post.append(_frame_post)
    bpy.app.handlers.load_post.append(_reset_after_load_or_undo)
    bpy.app.handlers.undo_post.append(_reset_after_load_or_undo)
    bpy.app.handlers.render_pre.append(_render_begin)
    bpy.app.handlers.render_complete.append(_render_end)
    bpy.app.handlers.render_cancel.append(_render_end)
    if not bpy.app.background:
        _TIMER = _timer
        bpy.app.timers.register(_TIMER, first_interval=.05, persistent=True)


def unregister():
    global _TIMER
    _STATES.clear()
    _CLOCKS.clear()
    _SIGNATURES.clear()
    for handlers in (bpy.app.handlers.load_post, bpy.app.handlers.undo_post,
                     bpy.app.handlers.frame_change_post, bpy.app.handlers.render_pre,
                     bpy.app.handlers.render_complete, bpy.app.handlers.render_cancel):
        for callback in list(handlers):
            if getattr(callback, '__module__', None) == __name__:
                handlers.remove(callback)
    if _TIMER and bpy.app.timers.is_registered(_TIMER):
        bpy.app.timers.unregister(_TIMER)
    _TIMER = None

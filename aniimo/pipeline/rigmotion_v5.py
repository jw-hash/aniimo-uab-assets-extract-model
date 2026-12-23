"""Unity generic Avatar/AnimationClip typetrees -> Blender 4.5 armature and actions.

Only build_rig and the Blender writers require bpy. The numeric decoder can also
be used from stock Python + NumPy, on raw UnityPy trees or their JSON roundtrip.
"""
from collections import namedtuple
import numpy as np


_C = np.array(((1., 0., 0.), (0., 0., -1.), (0., 1., 0.)))
Bone = namedtuple('Bone', 'hash name parent matrix t q s shift')


def _data(tree):
    return tree.get('data', tree)


def _vector(value, keys='xyz'):
    return np.array([value[k] for k in keys], dtype=np.float64)


def _normal(q):
    n = np.linalg.norm(q, axis=-1, keepdims=True)
    return np.where(n > 1e-10, q / np.maximum(n, 1e-10), (0., 0., 0., 1.))


def _rotation(q):
    x, y, z, w = q
    return np.array([
        [1-2*(y*y+z*z), 2*(x*y-z*w), 2*(x*z+y*w)],
        [2*(x*y+z*w), 1-2*(x*x+z*z), 2*(y*z-x*w)],
        [2*(x*z-y*w), 2*(y*z+x*w), 1-2*(x*x+y*y)]])


def decode_avatar(avatar):
    """Keep Unity local bone axes; map the *world* rest frame into Blender."""
    a = _data(avatar['m_Avatar'])
    skel = _data(a['m_AvatarSkeleton'])
    pose = _data(a.get('m_DefaultPose', {})).get('m_X')
    if not pose:
        pose = _data(a['m_AvatarSkeletonPose'])['m_X']
    ids, nodes = skel['m_ID'], skel['m_Node']
    if not ids or len(ids) != len(pose) or len(ids) != len(nodes):
        raise ValueError('Invalid Avatar skeleton/pose lengths')
    tos = {int(k) & 0xffffffff: v for k, v in dict(avatar['m_TOS']).items()}
    bones, linear = [], []
    for i, (h, node, tr) in enumerate(zip(ids, nodes, pose)):
        h = int(h) & 0xffffffff
        parent = node['m_ParentId']
        if not -1 <= parent < i:
            raise ValueError('Invalid Avatar parent index %d on bone %d' % (parent, i))
        name = tos.get(h, '').rsplit('/', 1)[-1] or ('UnityRoot' if not h else 'Bone_%08X' % h)
        t, q, s = _vector(tr['t']), _normal(_vector(tr['q'], 'xyzw')), _vector(tr['s'])
        r = _rotation(q)
        mat = np.eye(4)
        if parent < 0:
            pr, pl, pt = _C, _C, np.zeros(3)
        else:
            pm = bones[parent].matrix
            pr, pl, pt = pm[:3, :3], linear[parent], pm[:3, 3]
        # Edit bones have no rest scale. Bake parent scale into head offsets
        # and retain the mapping from local translation to Blender pose space.
        mat[:3, :3] = pr @ r
        mat[:3, 3] = pt + pl @ t
        linear.append((pl @ r) * s)
        bones.append(Bone(h, name, parent, mat, t, q, s, mat[:3, :3].T @ pl))
    return bones


def _streamed(stream, times):
    """Evaluate sparse Unity polynomials [a,b,c,value] in seconds from key."""
    tracks = [[] for _ in range(stream['curveCount'])]
    words = np.asarray(stream['data'], dtype='<u4')
    floats = words.view('<f4')
    i = 0
    while i < len(words):
        t, count = float(floats[i]), int(words[i+1])
        i += 2
        end = i + 5*count
        if end > len(words):
            raise ValueError('Truncated streamed frame')
        if np.isfinite(t):
            for j in range(i, end, 5):
                tracks[int(words[j])].append((t, *floats[j+1:j+5]))
        i = end
    result = np.empty((len(times), len(tracks)), np.float32)
    for j, keys in enumerate(tracks):
        if not keys:
            raise ValueError('Missing streamed channel %d' % j)
        k = np.asarray(keys, dtype=np.float64)
        idx = np.maximum(0, np.searchsorted(k[:, 0], times + 1e-7, side='right') - 1)
        t, a, b, c, d = k[idx].T
        dt = np.where(t < -1e20, 0., np.maximum(times - t, 0.))
        result[:, j] = ((a * dt + b) * dt + c) * dt + d
    return result


def _quantized(q):
    """Per-channel base + step * uint16, with 4-byte-aligned channel strides."""
    raw = bytes(q['m_Data'])
    n = q['m_CurveCount']
    kind = np.frombuffer(raw, 'u1', n, q['m_TypeOffset'])
    index = np.frombuffer(raw, '<u4', n, q['m_IndicesOffset'])
    if np.any(kind > 1):
        raise ValueError('Unknown QuantizedClip channel type')
    static = np.frombuffer(raw, '<f4', q['m_NumStatic'], q['m_StaticOffset'])
    out = np.empty((q['m_FrameCount'], n), np.float32)
    out[:, kind == 0] = static[index[kind == 0]]
    if q['m_NumDynamic']:
        dtype = np.dtype([('base', '<f4'), ('step', '<f4'), ('values', '<u2', (len(out),))])
        block = np.ndarray((q['m_NumDynamic'],), dtype, raw, q['m_DynamicOffset'],
                           strides=(q['m_FrameSize'],))
        v = block['base'] + block['values'].T * block['step']
        out[:, kind == 1] = v[:, index[kind == 1]]
    return out


def _sample(block, data, times):
    # Unity writes a guard frame after the last real sample. Use the clip's
    # actual stop time, including non-integral final frames, not the array size.
    x = np.clip((times - block['m_BeginTime']) * block['m_SampleRate'], 0, len(data)-1)
    if np.all(np.abs(x - np.rint(x)) < 1e-4):
        return data[np.rint(x).astype(int)]
    i = x.astype(int)
    return data[i] + (data[np.minimum(i+1, len(data)-1)] - data[i]) * (x-i)[:, None]


def decode_clip(clip):
    """Return relative seconds and a frame-by-scalar matrix in binding order."""
    m = clip['m_MuscleClip']
    c = _data(m['m_Clip'])
    if c.get('m_PredictClip', {}).get('m_CurveCount'):
        raise ValueError('PredictClip is not supported')
    start, stop = m['m_StartTime'], m['m_StopTime']
    rate = clip.get('m_SampleRate') or 30.
    duration = max(0., stop-start)
    count = int(np.ceil(duration * rate - 1e-4))
    times = np.arange(count+1, dtype=np.float64) / rate
    times[-1] = duration
    absolute = times + start
    blocks = []
    stream, dense = c.get('m_StreamedClip', {}), c.get('m_DenseClip', {})
    const, quant = c.get('m_ConstantClip', {}).get('data', []), c.get('m_QuantizedClip', {})
    if stream.get('curveCount'):
        blocks.append(_streamed(stream, absolute))
    if dense.get('m_CurveCount'):
        data = np.asarray(dense['m_SampleArray'], np.float32).reshape(-1, dense['m_CurveCount'])
        blocks.append(_sample(dense, data, absolute))
    if len(const):
        blocks.append(np.broadcast_to(np.asarray(const, np.float32), (len(times), len(const))))
    if quant.get('m_CurveCount'):
        blocks.append(_sample(quant, _quantized(quant), absolute))
    if not blocks:
        return times, np.empty((len(times), 0), np.float32)
    return times, np.concatenate(blocks, axis=1, dtype=np.float32)


def _euler_to_xyzw(values):
    # Unity applies Z, X, then Y, in degrees.
    h = np.deg2rad(values) * .5
    x, y, z = np.sin(h).T
    a, b, c = np.cos(h).T
    return np.column_stack((b*x*c+y*a*z, y*a*c-b*x*z, b*a*z-y*x*c, b*a*c+y*x*z))


def _relative_quaternion(rest, values):
    # Quaternion left multiplication by inverse(rest), output in Blender WXYZ.
    x, y, z, w = rest
    left = np.array([[x, y, z, w], [w, z, -y, -x],
                     [-z, w, x, -y], [y, -x, w, -z]])
    q = _normal(values) @ left.T
    # q and -q encode the same rotation. Keep adjacent keys in one hemisphere.
    flip = np.sum(q[1:] * q[:-1], axis=1) < 0
    q[1:] *= np.cumprod(np.where(flip, -1., 1.))[:, None]
    if q[0, 0] < 0:
        q *= -1
    return q


def pose_tracks(clip, bones, motion_index=-1, *, decoded=None, root_motion='keep',
                basis=None, root_threshold=.15):
    """Convert generic Transform channels to local pose-basis channels."""
    times, values = decode_clip(clip) if decoded is None else decoded
    by_hash = {b.hash: i for i, b in enumerate(bones)}
    tracks, root = {}, {}
    offset = 0
    for binding in clip['m_ClipBindingConstant']['genericBindings']:
        kind, attr = binding['typeID'], binding['attribute']
        size = {1: 3, 2: 4, 3: 3, 4: 3}.get(attr, 1) if kind == 4 else 1
        index = by_hash.get(int(binding['path']) & 0xffffffff)
        if kind == 4 and size > 1 and index is not None:
            tracks[index, attr] = values[:, offset:offset+size]
        elif kind == 95 and binding.get('customType') == 8 and 0 <= attr < 14:
            root[attr] = values[:, offset]
        offset += size
    if offset != values.shape[1]:
        raise ValueError('Binding width %d differs from curve count %d' % (offset, values.shape[1]))
    # RootT/Q (7..13) duplicate generic root transforms in most clips. MotionT/Q
    # (0..6) are extracted displacement: never add them on top of animated roots.
    if 0 <= motion_index < len(bones):
        for attr, axes in ((1, range(7, 10)), (2, range(10, 14))):
            if (motion_index, attr) not in tracks and all(k in root for k in axes):
                if attr != 2 or (motion_index, 4) not in tracks:
                    tracks[motion_index, attr] = np.column_stack([root[k] for k in axes])
    if not any(i == motion_index for i, _ in tracks) and bones[0].hash == 0:
        for attr, axes in ((1, range(3)), (2, range(3, 7))):
            if (0, attr) not in tracks and all(k in root for k in axes):
                tracks[0, attr] = np.column_stack([root[k] for k in axes])
    result = {}
    for (i, attr), v in tracks.items():
        b = bones[i]
        # New rest = old rest @ D.  The relative pose must therefore become
        # D^-1 @ old pose @ D.  For WXYZ quaternions this rotates XYZ only.
        D = basis[i] if basis is not None else None
        if attr == 1:
            # Some source clips have entire position tracks of NaNs. A zero
            # pose delta keeps the bind offset; do not discard valid siblings.
            if np.isnan(v).all():
                clip.setdefault('_rest_position_fallback', []).append(b.name)
                result[i, 'location'] = np.zeros_like(v)
                continue
            delta = v - b.t
            if root_motion == 'xz' and i in (0, motion_index):
                # In the original parent frame, projected into world metres.
                # For a rotated parent Unity XZ need not coincide with local XZ.
                world = delta @ (b.matrix[:3,:3] @ b.shift).T
                if np.ptp(world[:, :2], axis=0).max() > root_threshold:
                    world[:, :2] = 0.
                    result[i, 'location'] = world @ b.matrix[:3,:3]
                else:
                    result[i, 'location'] = delta @ b.shift.T
            else:
                result[i, 'location'] = delta @ b.shift.T
            if D is not None:
                result[i, 'location'] = result[i, 'location'] @ D
        elif attr == 3:
            result[i, 'scale'] = np.divide(v, b.s, out=np.ones_like(v), where=np.abs(b.s) > 1e-9)
        else:
            q = v if attr == 2 else _euler_to_xyzw(v)
            rot = _relative_quaternion(b.q, q)
            if D is not None:
                rot[:, 1:] = rot[:, 1:] @ D
            result[i, 'rotation_quaternion'] = rot
    return times, result


def _layout(bones):
    """Choose a continuous main chain without connecting animated heads."""
    import re
    xyz = np.array([b.matrix[:3, 3] for b in bones])
    default = max(.005, np.ptp(xyz, axis=0).max() * .025)
    children = [[] for _ in bones]
    size = [1] * len(bones)
    for i in range(len(bones)-1, -1, -1):
        p = bones[i].parent
        if p >= 0:
            children[p].append(i)
            size[p] += size[i]
    helper = re.compile('effect|^eff_|socket|_lod|_ik|weapon|dummy|attach|helper', re.I)
    for i, b in enumerate(bones):
        head = xyz[i]
        incoming = head - xyz[b.parent] if b.parent >= 0 else np.zeros(3)
        dist = np.linalg.norm(incoming)
        candidates = [j for j in children[i] if np.linalg.norm(xyz[j]-head)>1.e-5]
        def rank(j):
            delta = xyz[j]-head
            dot = np.dot(incoming, delta)/max(1e-12, dist*np.linalg.norm(delta))
            return (not helper.search(bones[j].name), np.log2(size[j])+dot, -j)
        child = max(candidates, key=rank) if candidates else -1
        if child >= 0:
            axis = xyz[child]-head
            length = np.linalg.norm(axis)
        elif dist > default*.001:
            axis = incoming
            length = np.clip(.42*dist, .12*default, 1.25*default)
        else:
            axis = b.matrix[:3,1]
            length = default*.4
        yield axis / np.linalg.norm(axis), float(length), child


def _armature(name, bones, fixed):
    import bpy
    from mathutils import Matrix, Vector
    ctx = bpy.context
    if ctx.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    data = bpy.data.armatures.new(name)
    arm = bpy.data.objects.new(name, data)
    ctx.collection.objects.link(arm)
    ctx.view_layer.objects.active = arm
    arm.select_set(True)
    data.display_type = 'STICK'
    arm.show_in_front = True
    names, created = [], []
    layout = list(_layout(bones))
    scaled = {}
    bpy.ops.object.mode_set(mode='EDIT')
    try:
        for i, (b, (axis, length, child)) in enumerate(zip(bones, layout)):
            eb = data.edit_bones.new(b.name)
            if b.parent >= 0:
                eb.parent = created[b.parent]
            eb.head = Vector(b.matrix[:3,3])
            eb.tail = eb.head + Vector(axis)*length
            # Preserve roll near the original local Z, including reversed
            # chains. Fall back to a perpendicular Z for near-pole cases.
            z = b.matrix[:3,2]
            if abs(z @ axis) > .999:
                z = np.cross(b.matrix[:3,0], axis)
            eb.align_roll(Vector(z))
            names.append(eb.name)
            if i in fixed:
                # Conjugating an anisotropic scale by the display bone's
                # rotation produces shear. Keep S on a hidden, coincident
                # deformation bone with the original axes instead: (T R) S.
                eb.use_deform = False
                helper = data.edit_bones.new('DEF_SCALE_%03d_%s' % (i, b.name))
                helper.parent = eb
                helper.tail = (0.,length,0.)
                helper.matrix = Matrix(b.matrix.tolist())
                helper.length = max(.002, .3*length)
                scaled[i] = helper.name
                eb = helper
            created.append(eb)
    finally:
        bpy.ops.object.mode_set(mode='OBJECT')
    basis = []
    for i,(n, b) in enumerate(zip(names, bones)):
        arm.pose.bones[n].rotation_mode = 'QUATERNION'
        data.bones[n]['unity_path_hash'] = str(b.hash)
        db = data.bones[n]
        db['unity_axes_locked'] = i in fixed
        if i in fixed:
            data.bones[scaled[i]].hide = True
            data.bones[scaled[i]]['unity_scale_helper'] = True
            data.bones[scaled[i]]['unity_control_bone'] = n
            db['unity_deform_bone'] = scaled[i]
        D = b.matrix[:3,:3].T @ np.asarray(db.matrix_local.to_3x3())
        u, _, vh = np.linalg.svd(D)
        basis.append(u @ vh)
    return arm, names, basis, scaled


def _skin(arm, mesh, hashes, indices, weights, lookup):
    mesh.parent = arm
    if indices is None or weights is None or not len(hashes):
        return 0
    indices = np.asarray(indices, dtype=np.int64)
    weights = np.asarray(weights, dtype=np.float32)
    if indices.shape != weights.shape or len(indices) != len(mesh.data.vertices):
        raise ValueError('Invalid skin dimensions for ' + mesh.name)
    names = [lookup.get(int(h) & 0xffffffff) for h in hashes]
    valid = (indices >= 0) & (indices < len(names)) & (weights > 0) & np.isfinite(weights)
    valid &= np.array([bool(n) for n in names])[indices.clip(0, len(names)-1)]
    w = np.where(valid, weights, 0.)
    totals = w.sum(axis=1, keepdims=True)
    w /= np.where(totals > 0, totals, 1.)
    rows, cols = np.nonzero(valid)
    if not len(rows):
        return 0
    groups = {}
    for vi, bi, weight in zip(rows.tolist(), indices[rows, cols].tolist(), w[rows, cols].tolist()):
        name = names[bi]
        if name not in groups:
            groups[name] = mesh.vertex_groups.get(name) or mesh.vertex_groups.new(name=name)
        groups[name].add([vi], weight, 'ADD')
    mod = mesh.modifiers.new(name='Armature', type='ARMATURE')
    mod.object = arm
    count = int(np.count_nonzero(totals))
    mesh['unity_weighted_vertices'] = count
    return count


def _action(clip, times, tracks, arm, names, fps, paths=None):
    import bpy
    if not tracks:
        return None
    # Compute constant masks for all channels in one pass instead of calling
    # numpy.ptp tens of thousands of times per character. Keep one key for a
    # constant axis so switching actions resets the previously animated pose.
    ordered = sorted(tracks.items())
    block = np.concatenate([v.T for _,v in ordered], axis=0, dtype=np.float32)
    if not np.isfinite(block).all():
        raise ValueError('Non-finite transform channel')
    constant = (np.ptp(block, axis=1)<1.e-7).tolist()
    action = bpy.data.actions.new(clip.get('m_Name') or 'Animation')
    try:
        action.use_fake_user = True
        if clip.get('_rest_position_fallback'):
            action['rest_position_fallback'] = ', '.join(clip['_rest_position_fallback'])
        frames = (1. + times * fps).astype(np.float32)
        action['unity_sample_rate'] = float(clip.get('m_SampleRate') or 30.)
        action['unity_loop'] = bool(clip['m_MuscleClip'].get('m_LoopTime'))
        linear = bpy.types.Keyframe.bl_rna.properties['interpolation'].enum_items['LINEAR'].value
        co = np.empty((len(frames), 2), np.float32)
        co[:, 0] = frames
        modes = np.full(len(frames), linear, np.int32)
        cursor = 0
        for (i, prop), values in ordered:
            name = names[i]
            path = paths[i,prop] if paths is not None else arm.pose.bones[name].path_from_id(prop)
            for axis in range(values.shape[1]):
                count = 1 if constant[cursor] else len(frames)
                fc = action.fcurves.new(path, index=axis, action_group=name)
                keys = fc.keyframe_points
                keys.add(count)
                if count == 1:
                    keys[0].co = (frames[0], block[cursor,0])
                    keys[0].interpolation = 'LINEAR'
                else:
                    co[:, 1] = block[cursor]
                    keys.foreach_set('co', co.ravel())
                    keys.foreach_set('interpolation', modes)
                fc.update()
                cursor += 1
        if frames[-1] > frames[0]:
            action.use_frame_range = True
            action.frame_start, action.frame_end = float(frames[0]), float(frames[-1])
        return action
    except Exception:
        bpy.data.actions.remove(action)
        raise


def _prepare(clips, bones):
    """Consume a one-shot generator. Retain only compact arrays and bindings."""
    # Imported equal scales often differ by a few float32 ULP after Unity
    # conversion. Compare the *relative* scale actually written to Blender.
    fixed = {i for i,b in enumerate(bones) if np.ptp(b.s)>3.e-6*max(1.,max(abs(b.s)))}
    indices = {b.hash:i for i,b in enumerate(bones)}
    queue, skipped = [], 0
    for clip in clips:
        try:
            times, values = decode_clip(clip)
            offset = 0
            bindings = clip['m_ClipBindingConstant']['genericBindings']
            for item in bindings:
                a = item['attribute'] if item['typeID']==4 else None
                if a == 3:
                    i = indices.get(int(item['path']) & 0xffffffff)
                    if i is not None and i not in fixed:
                        sc = values[:,offset:offset+3]
                        rest = bones[i].s
                        sc = np.divide(sc,rest,out=np.ones_like(sc),where=np.abs(rest)>1.e-9)
                        if np.max(np.ptp(sc,axis=1)) > 3.e-6:
                            fixed.add(i)
                offset += {1:3, 2:4, 3:3, 4:3}.get(a,1)
            meta = {k:clip[k] for k in ('m_Name','m_SampleRate','m_ClipBindingConstant') if k in clip}
            meta['m_MuscleClip'] = {'m_LoopTime':clip['m_MuscleClip'].get('m_LoopTime',False)}
            queue.append((meta,times,values))
        except (ValueError, KeyError, IndexError, TypeError, RuntimeError) as exc:
            print('[rigmotion] skip %s: %s' % (clip.get('m_Name'), exc))
            skipped += 1
    return queue, fixed, skipped


def build_rig(avatar, meshes, clips, root_motion='keep'):
    """Bind already converted (x,-z,y) meshes. 'xz' removes large root travel."""
    import bpy
    if root_motion not in ('keep','xz'):
        raise ValueError("root_motion must be 'keep' or 'xz'")
    meshes = list(meshes)
    has_shapes = any(obj.data.shape_keys for obj,*_ in meshes)
    if has_shapes:
        from motion_sources import add_shapes, shape_tracks
    bones = decode_avatar(avatar)
    queue, fixed, skipped = _prepare(clips,bones)
    arm, names, basis, scaled = _armature(avatar.get('m_Name') or 'Armature', bones, fixed)
    paths = {(i,prop):arm.pose.bones[n].path_from_id(prop) for i,n in enumerate(names)
             for prop in ('location','rotation_quaternion','scale')}
    height = float(np.ptp([b.matrix[2,3] for b in bones]))
    threshold = max(.15, .3*height)
    arm['unity_root_motion'] = root_motion
    arm['unity_root_motion_threshold'] = threshold
    arm['unity_axes_locked'] = len(fixed)
    arm['unity_scale_helpers'] = len(scaled)
    for i,n in scaled.items():
        paths[i,'scale'] = arm.pose.bones[n].path_from_id('scale')
    lookup = {b.hash: scaled.get(i,names[i]) for i,b in enumerate(bones)}
    weighted = 0
    for mesh, hashes, indices, weights in meshes:
        weighted += _skin(arm, mesh, hashes, indices, weights, lookup)
    motion = _data(avatar['m_Avatar']).get('m_RootMotionBoneIndex', -1)
    scene = bpy.context.scene
    fps = scene.render.fps / scene.render.fps_base
    imported = shapes = 0
    for index, (clip,times,values) in enumerate(queue):
        queue[index] = None
        try:
            times, tracks = pose_tracks(clip,bones,motion,decoded=(times,values),
                                        basis=basis,root_motion=root_motion,root_threshold=threshold)
            action = _action(clip, times, tracks, arm, names, fps, paths)
        except (ValueError, KeyError, IndexError, TypeError, RuntimeError) as exc:
            print('[rigmotion] skip %s: %s' % (clip.get('m_Name'), exc))
            skipped += 1
            continue
        if action is None:
            skipped += 1
            continue
        if has_shapes:
            extras = {'times':times, 'shape_tracks':shape_tracks(clip,times,values)}
            shapes += add_shapes(extras,meshes,action,fps,arm=arm) or 0
        if not imported:
            arm.animation_data_create().action = action
            scene.frame_start = 1
            scene.frame_end = max(2, int(np.ceil(1. + times[-1] * fps - 1e-4)))
        imported += 1
    arm['unity_weighted_vertices'] = weighted
    arm['unity_actions'] = imported
    arm['unity_shape_curves'] = shapes
    arm['unity_skipped_clips'] = skipped
    if imported:
        scene.frame_set(1)
    print('[rigmotion] %d bones, %d weighted vertices, %d actions, %d skipped' %
          (len(bones), weighted, imported, skipped))
    return arm

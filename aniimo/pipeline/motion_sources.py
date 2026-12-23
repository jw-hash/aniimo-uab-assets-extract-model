"""v4 parent-motion selection and Blender-native BlendShape controllers.
No desktop or file I/O. The caller supplies cached asset rows and a clip loader.
"""
import re
import zlib
import numpy as np


def motion_group_ids(g):
    """Character groups whose exported clips can be used by a selected skin."""
    g = str(g)
    groups = {g}
    if re.fullmatch(r'\d{7}', g):
        groups.add(g[:-2])
    if g in ('10781', '10784'):
        groups.add('10783')
    return groups


def _unpack(v):
    return v.get('data', v)


def select(g, avatar, clips_db, get_clip):
    """Own clips always win. Only a canonical seven-digit skin may borrow.

    Same-name own clips can have distinct paths and payloads: preserve all UIDs.
    For a parent lookup, deduplicate by name+asset path and test non-root bone
    hashes individually; never mix in NPC, camera, item, or skill-only bundles.
    """
    g = str(g)
    parent = g[:-2] if re.fullmatch(r'\d{7}', g) else None
    own, candidates = [], []
    for uid, row in clips_db.items():
        group, name, path = row[:3]
        group = str(group)
        if group != g and group != parent:
            continue
        path = (path or '').replace('\\', '/')
        if '/Character/Parmon/' not in path:
            continue
        if group == g:
            own.append(uid)
        elif re.search(r'/Character/Parmon/Parmon_' + parent + r'(?:_|/)', path):
            candidates.append(uid)
    def order(uid):
        name = clips_db[uid][1]
        return (not name.lower().endswith('_idle'), name, clips_db[uid][2], uid)
    info = dict(source=g if own else None, own=len(own), borrowed=0,
                rejected=0, duplicates=0, candidates=0, errors=[])
    if not avatar:
        return sorted(own, key=order), info
    skeleton = _unpack(_unpack(avatar['m_Avatar'])['m_AvatarSkeleton'])
    bones = {int(h) & 0xffffffff for h in skeleton['m_ID']} - {0}
    # NPC variants can share a rig while using a separate motion directory.
    # Only the 1078 family has a verified common source across distinct IDs.
    npc_source = '10783' if g in ('10781','10784') else g
    npc = []
    for uid,row in clips_db.items():
        if str(row[0]) != npc_source or '/Character/NPC/NPC_Parmon/' not in row[2]:
            continue
        bindings = get_clip(uid)['m_ClipBindingConstant']['genericBindings']
        paths = {int(b['path']) & 0xffffffff for b in bindings if b['typeID']==4 and b['attribute'] in (1,2,3,4)} - {0}
        if len(paths)>=10 and len(paths & bones) >= .9*len(paths):
            npc.append(uid)
    info['npc']=len(npc)
    if npc:info['npc_source']=npc_source
    if own or not candidates:
        return sorted(own,key=order)+sorted(npc,key=order),info
    info['candidates'] = len(candidates)
    seen, selected, hits = set(), [], []
    for uid in sorted(candidates, key=order):
        label = tuple(clips_db[uid][1:3])
        if label in seen:
            info['duplicates'] += 1
            continue
        try:
            clip = get_clip(uid)
            bindings = clip['m_ClipBindingConstant']['genericBindings']
            tracks = {int(b['path']) & 0xffffffff for b in bindings
                      if b['typeID'] == 4 and b['attribute'] in (1, 2, 3, 4)} - {0}
        except (KeyError, TypeError, ValueError, IndexError, OSError) as exc:
            info['errors'].append([uid, str(exc)])
            info['rejected'] += 1
            continue
        hit = len(bones & tracks)
        if hit < 10 or (hit < .6 * len(tracks) and hit < .5 * len(bones)):
            info['rejected'] += 1
            continue
        hits.append(hit)
        selected.append(uid)
        seen.add(label)
    if selected:
        info.update(source=parent, borrowed=len(selected), min_hits=min(hits), max_hits=max(hits))
    return selected+sorted(npc,key=order), info


def shape_tracks(clip, times, values):
    """Recover SMR BlendShape weights as Blender units, from decoded frame-major data."""
    found = {}
    offset = 0
    for bind in clip['m_ClipBindingConstant']['genericBindings']:
        kind = bind['typeID']
        attr = int(bind['attribute']) & 0xffffffff
        if kind == 137 and bind.get('customType', 20) == 20 and not bind.get('isPPtrCurve'):
            if offset < values.shape[1]:
                value = np.asarray(values[:, offset], np.float32) / 100.
                if len(value) == len(times) and np.isfinite(value).all():
                    found[attr] = value
        offset += {1: 3, 2: 4, 3: 3, 4: 3}.get(attr, 1) if kind == 4 else 1
    if offset != values.shape[1]:
        raise ValueError('Shape binding width mismatch')
    return found


def _controllers(meshes, arm):
    # A driver references only one property on the rig. It is not a scripted
    # expression, so action switching works in a clean Blender installation.
    props = {}
    for item in meshes:
        obj = item[0] if isinstance(item, (tuple, list)) else item
        keys = obj.data.shape_keys
        if not keys:
            continue
        for key in list(keys.key_blocks)[1:]:
            name = key.name.removeprefix('blendShape.')
            h = zlib.crc32(name.encode('utf8'))
            prop = 'BS_%08X' % h
            path = '["' + prop + '"]'
            props[h] = path
            if prop not in arm:
                arm[prop] = 0.
                arm.id_properties_ui(prop).update(default=0., soft_min=0., soft_max=1., description=name)
            if keys.animation_data and keys.animation_data.drivers.find(key.path_from_id('value')):
                continue
            driver = key.driver_add('value').driver
            driver.type = 'AVERAGE'
            variable = driver.variables.new()
            variable.name, variable.type = 'weight', 'SINGLE_PROP'
            variable.targets[0].id = arm
            variable.targets[0].data_path = path
            key.slider_min, key.slider_max = -10., 10.
    return props


def add_shapes(clip, meshes, action, fps, arm=None):
    """Attach shape controls to the same Action as the skeleton. Return curve count.

    Accept raw typetree clips or {'times': seconds, 'shape_tracks': hash -> weights}.
    Each absent channel gets a static zero for clean switching between actions.
    """
    if action is None or not meshes:
        return 0
    if arm is None:
        item = meshes[0]
        arm = (item[0] if isinstance(item, (tuple, list)) else item).parent
    if arm is None:
        return 0
    props = _controllers(meshes, arm)
    if not props:
        return 0
    if 'shape_tracks' in clip:
        tracks = clip['shape_tracks'] or {}
        times = clip.get('times', [0.])
    elif any(b['typeID'] == 137 for b in clip.get('m_ClipBindingConstant', {}).get('genericBindings', ())):
        from rigmotion import decode_clip
        times, values = decode_clip(clip)
        tracks = shape_tracks(clip, times, values)
    else:
        times, tracks = [0.], {}
    import bpy
    frames = 1. + np.asarray(times, np.float32) * float(fps)
    linear = bpy.types.Keyframe.bl_rna.properties['interpolation'].enum_items['LINEAR'].value
    added = matched = 0
    for h, path in props.items():
        v = tracks.get(h)
        if v is None or not len(v):
            v = np.zeros(1, dtype=np.float32)
        else:
            matched += 1
        n = 1 if len(v) == 1 or np.ptp(v) < 1e-7 else len(v)
        if n > len(frames):
            raise ValueError('Shape sample count exceeds frame count')
        fc = action.fcurves.new(path, index=0, action_group='Facial • BlendShapes')
        fc.keyframe_points.add(n)
        fc.keyframe_points.foreach_set('co', np.column_stack((frames[:n], v[:n])).astype('f').ravel())
        fc.keyframe_points.foreach_set('interpolation', np.full(n, linear, np.int32))
        fc.update()
        added += 1
    action['unity_shape_matches'] = matched
    return added

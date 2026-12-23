"""Set the game-facing X direction once during assembly.

Unity stores a left-handed frame. Converting the raw geometry directly into
the original game-facing direction avoids saving a reversed intermediate,
reopening it, and reversing it again in the NLA pass. Mesh, shape keys,
normals, rest bones, skinning and action channels are converted together.
"""
import bpy
import numpy as np
from mathutils import Matrix

X_GAME = Matrix.Diagonal((-1.0, 1.0, 1.0, 1.0))


def coords(coll, field='co'):
    values = np.empty(len(coll) * 3, 'f')
    coll.foreach_get(field, values)
    return values.reshape(-1, 3)


def orient_mesh(me):
    assert all(len(face.vertices) == 3 for face in me.polygons)
    # Preserve face-corner correspondence when flipping the winding.
    indices = np.empty(len(me.loops), 'i')
    me.loops.foreach_get('vertex_index', indices)
    normals = coords(me.corner_normals, 'vector') if me.has_custom_normals else None
    expected = coords(me.vertices)
    expected[:, 0] *= -1
    me.transform(X_GAME, shape_keys=True)
    me.flip_normals()
    me.update()
    assert np.array_equal(expected, coords(me.vertices))
    if normals is not None:
        after = np.empty_like(indices)
        me.loops.foreach_get('vertex_index', after)
        faces = indices.reshape(-1, 3)
        match = after.reshape(-1, 3, 1) == faces[:, None, :]
        assert match.any(axis=2).all()
        order = (match.argmax(axis=2) + np.arange(len(faces))[:, None] * 3).ravel()
        normals[:, 0] *= -1
        me.normals_split_custom_set(normals[order].tolist())
        me.update()


def orient_bones(arm):
    hidden = arm.hide_get()
    arm.hide_set(False)
    bpy.context.view_layer.objects.active = arm
    arm.select_set(True)
    before = {b.name: X_GAME @ b.matrix_local @ X_GAME for b in arm.data.bones}
    bpy.ops.object.mode_set(mode='EDIT')
    try:
        for bone in arm.data.edit_bones:
            length = bone.length
            matrix = before[bone.name]
            bone.head = matrix.translation
            bone.tail = bone.head + matrix.col[1].xyz * length
            bone.align_roll(matrix.col[2].xyz)
    finally:
        bpy.ops.object.mode_set(mode='OBJECT')
    arm.hide_set(hidden)
    error = max(np.max(np.abs(np.asarray(before[b.name]) - np.asarray(b.matrix_local))) for b in arm.data.bones)
    if error > .002:
        raise ValueError(('bone basis', arm.name, error))
    return float(error)


def apply():
    """Apply the single assembly-time coordinate orientation in place."""
    scene = bpy.context.scene
    if scene.get('game_x_axis') == 'original':
        raise ValueError('Game X orientation already applied')
    active = bpy.context.view_layer.objects.active
    armatures = [o for o in scene.objects if o.type == 'ARMATURE']
    meshes = [o for o in scene.objects if o.type == 'MESH']
    for obj in meshes + armatures:
        assert obj.matrix_world == Matrix.Identity(4), obj.name
    for mesh in {o.data for o in meshes}:
        orient_mesh(mesh)
    error = max(map(orient_bones, armatures))
    bpy.context.view_layer.objects.active = active
    for action in bpy.data.actions:
        for curve in action.fcurves:
            path = curve.data_path
            if not path.startswith('pose.bones['):
                continue
            if (path.endswith('.location') and curve.array_index == 0) or (path.endswith('.rotation_quaternion') and curve.array_index in (2, 3)):
                points = curve.keyframe_points
                if len(points) == 1:
                    points[0].co.y *= -1
                else:
                    values = np.empty(len(points) * 2, 'f')
                    points.foreach_get('co', values)
                    values[1::2] *= -1
                    points.foreach_set('co', values)
                curve.update()
    scene['game_x_axis'] = 'original'
    scene['orientation_basis_error'] = error
    scene['branch'] = 'v5.5'
    scene.frame_set(1)
    bpy.context.view_layer.update()


def samples():
    scene = bpy.context.scene
    meshes = [o for o in scene.objects if o.type == 'MESH']
    node_modifiers = [(m, m.show_viewport) for o in meshes for m in o.modifiers if m.type == 'NODES']
    for mod, _ in node_modifiers:
        mod.show_viewport = False
    out = []
    try:
        for frame in (1, max(2, min(35, scene.frame_end // 2))):
            scene.frame_set(frame)
            graph = bpy.context.evaluated_depsgraph_get()
            out.append(np.concatenate([coords(o.evaluated_get(graph).data.vertices)
                                       for o in sorted(meshes, key=lambda o: o.name) if not o.hide_get()]))
    finally:
        for mod, visible in node_modifiers:
            mod.show_viewport = visible
        scene.frame_set(1)
    return np.array(out)


def convert_and_check():
    before = samples()
    apply()
    after = samples()
    before[:, :, 0] *= -1
    delta = float(np.max(np.abs(after - before)))
    if not np.isfinite(delta) or delta > .002:
        raise ValueError(('skin', delta))
    bpy.context.scene['orientation_skin_error'] = delta
    print('GAME_X', before.shape, delta, flush=True)

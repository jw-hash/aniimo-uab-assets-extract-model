"""Bake a single X reflection into local mesh, armature and action data."""
import bpy,numpy as np
from mathutils import Matrix,Vector
M=Matrix.Diagonal((-1.,1.,1.,1.))

def coords(coll,field='co'):
    a=np.empty(len(coll)*3,'f');coll.foreach_get(field,a);return a.reshape(-1,3)

def reflect_mesh(me):
    assert all(len(f.vertices)==3 for f in me.polygons)
    # Preserve face-corner correspondence even when the Blender winding pivot varies.
    ix=np.empty(len(me.loops),'i');me.loops.foreach_get('vertex_index',ix)
    normals=coords(me.corner_normals,'vector') if me.has_custom_normals else None
    original=coords(me.vertices);original[:,0]*=-1
    me.transform(M,shape_keys=True);me.flip_normals();me.update()
    assert np.array_equal(original,coords(me.vertices))
    if normals is not None:
        after=np.empty_like(ix);me.loops.foreach_get('vertex_index',after)
        ix=ix.reshape(-1,3);match=after.reshape(-1,3,1)==ix[:,None,:];assert match.any(axis=2).all()
        order=(match.argmax(axis=2)+np.arange(len(ix))[:,None]*3).ravel()
        normals[:,0]*=-1;me.normals_split_custom_set(normals[order].tolist());me.update()

def reflect_bones(arm):
    hidden=arm.hide_get();arm.hide_set(False);bpy.context.view_layer.objects.active=arm;arm.select_set(True)
    before={b.name:M@b.matrix_local@M for b in arm.data.bones}
    bpy.ops.object.mode_set(mode='EDIT')
    try:
        for b in arm.data.edit_bones:
            length=b.length;mat=before[b.name];b.head=mat.translation;b.tail=b.head+mat.col[1].xyz*length;b.align_roll(mat.col[2].xyz)
    finally:bpy.ops.object.mode_set(mode='OBJECT')
    arm.hide_set(hidden)
    error=max(np.max(np.abs(np.asarray(before[b.name])-np.asarray(b.matrix_local))) for b in arm.data.bones)
    if error>.002:raise ValueError(('bone basis',arm.name,error))
    return float(error)

def bake():
    scene=bpy.context.scene
    if scene.get('mirror_x'):raise ValueError('X reflection already baked')
    active=bpy.context.view_layer.objects.active;armatures=[o for o in scene.objects if o.type=='ARMATURE'];meshes=[o for o in scene.objects if o.type=='MESH']
    for o in meshes+armatures:
        assert o.matrix_world==Matrix.Identity(4),o.name
    for me in {o.data for o in meshes}:reflect_mesh(me)
    error=max(map(reflect_bones,armatures));bpy.context.view_layer.objects.active=active
    for action in bpy.data.actions:
        for f in action.fcurves:
            path=f.data_path
            if not path.startswith('pose.bones['):continue
            if (path.endswith('.location') and f.array_index==0) or (path.endswith('.rotation_quaternion') and f.array_index in (2,3)):
                pts=f.keyframe_points
                if len(pts)==1:pts[0].co.y*=-1
                else:
                    arr=np.empty(len(pts)*2,'f');pts.foreach_get('co',arr);arr[1::2]*=-1;pts.foreach_set('co',arr)
                f.update()
    scene['mirror_x']=True;scene['mirror_basis_error']=error;scene['branch']='v5.4';scene.frame_set(1);bpy.context.view_layer.update()

def samples():
    s=bpy.context.scene;arm=bpy.context.view_layer.objects.active
    meshes=[o for o in s.objects if o.type=='MESH'];state=[(m,m.show_viewport) for o in meshes for m in o.modifiers if m.type=='NODES']
    for m,_ in state:m.show_viewport=False
    out=[]
    try:
        for frame in (1,max(2,min(35,s.frame_end//2))):
            s.frame_set(frame);dg=bpy.context.evaluated_depsgraph_get()
            out.append(np.concatenate([coords(o.evaluated_get(dg).data.vertices) for o in sorted(meshes,key=lambda o:o.name) if not o.hide_get()]))
    finally:
        for m,vis in state:m.show_viewport=vis
        s.frame_set(1)
    return np.array(out)

def test_bake():
    a=samples();bake();b=samples();a[:,:,0]*=-1
    delta=float(np.max(abs(b-a)))
    if not np.isfinite(delta) or delta>.002:raise ValueError(('skin',delta))
    bpy.context.scene['mirror_skin_error']=delta
    print('MIRROR',a.shape,delta,flush=True)

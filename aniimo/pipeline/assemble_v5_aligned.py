"""Build per-character .blend files from the UnityPy branch. Blender 4.5 background only."""
import sys,json,io,re,time,traceback,zipfile,collections,gc
from pathlib import Path
import bpy,numpy as np
from mathutils import Vector
sys.path.insert(0,str(Path(__file__).resolve().parent));sys.dont_write_bytecode=True
import shellfur,rigmotion_v5 as rigmotion,fix_coat,motion_sources,orientation
from pipeline_paths import atomic_blend,cache_root,output_paths,read_json,root_motion as get_root_motion,select,selection_parser,valid_id

files={};data={};groups={}
HERE=Path(__file__).resolve().parent
def load_cache():
 global slots,platform,layers
 slots=read_json(C/'slots.json') if (C/'slots.json').exists() else {}
 platform=read_json(C/'v5slots.json')
 layers=read_json(C/'layers.json')
 for k in ['materials','clips','textures','avatars','meshes']:
  data[k]=read_json(C/(k+'.json'));groups[k]=collections.defaultdict(list)
  for uid,row in data[k].items():
   path=row[2]
   if '/Character/' in path and '/Parmon/' in path and '/Effect/' not in path and 'Parmon_Suit' not in path:groups[k][row[0]].append(uid)
   elif row[0]=='10311' and '/NPC_Parmon/' in path and (k=='avatars' or (k=='meshes' and row[1].startswith('M_Parmon_'))):groups[k][row[0]].append(uid)
   elif re.search(r'Suit_10644_(Body|Shell)_01_B_01_(Body\d+|Shell\d+|Eye)_',row[1]) and (k=='materials' or (k=='meshes' and row[1].endswith(('_1603726185','_1766649540')))):groups[k]['10644'].append(uid)
def member(row,suffix='.json'):
 z,stem=row[3].split('|');
 if z not in files:files[z]=zipfile.ZipFile(root/z)
 return files[z].read(stem+suffix)
def tree(k,uid):return json.loads(member(data[k][uid]))
def xyz(a):return np.ascontiguousarray(a[:,[0,2,1]]*np.array([1,-1,1],np.float32))
def part(name,a,tri):
 ix,inv=np.unique(tri.ravel(),return_inverse=True);inv=inv.ravel().astype(np.int32);v=xyz(a['Vertices'][ix]);me=bpy.data.meshes.new(name);obj=bpy.data.objects.new(name,me);bpy.context.collection.objects.link(obj)
 me.vertices.add(len(ix));me.vertices.foreach_set('co',v.ravel());me.loops.add(len(inv));me.loops.foreach_set('vertex_index',inv);me.polygons.add(len(tri));me.polygons.foreach_set('loop_start',np.arange(0,len(inv),3,dtype=np.int32));me.update()
 for j in range(4):
  field='UV'+str(j)
  if field in a:
   layer=me.uv_layers.new(name='UVMap' if not j else field);layer.data.foreach_set('uv',a[field][ix][inv,:2].copy().ravel())
 if len(me.uv_layers):me.uv_layers.active_index=0;me.uv_layers[0].active_render=True
 if 'Colors' in a:
  color=a['Colors'][ix];col=me.color_attributes.new(name='Col',type='FLOAT_COLOR',domain='POINT');col.data.foreach_set('color',color.ravel())
 me.polygons.foreach_set('use_smooth',np.ones(len(tri),bool));
 if 'Normals' in a:me.normals_split_custom_set_from_vertices(xyz(a['Normals'][ix]).tolist())
 shapes=[k for k in a if k.startswith('bs')]
 if shapes:
  lookup=np.full(len(a['Vertices']),-1,dtype=np.int32);lookup[ix]=np.arange(len(ix));obj.shape_key_add(name='Basis')
  for k in shapes:
   delta=a[k];inds=lookup[delta[:,0].astype(np.int32)];valid=inds>=0
   if not np.any(valid):continue
   co=v.copy();co[inds[valid]]+=xyz(delta[valid,1:]);block=obj.shape_key_add(name=k.split('_',1)[1],from_mix=False);block.data.foreach_set('co',co.ravel())
 indices=a['BoneIndices'][ix] if 'BoneIndices' in a else None;weights=a['BoneWeights'][ix] if 'BoneWeights' in a else None
 if indices is None and len(a['hashes'])==1:indices=np.zeros((len(ix),1),np.int32)
 if indices is not None:
  if weights is None:weights=np.ones((len(ix),1),dtype='f');indices=indices[:,:1]
  elif weights.shape[1]+1==indices.shape[1]:weights=np.column_stack((weights,1-weights.sum(axis=1)))
 return (obj,a['hashes'],indices,weights)
def score(uid):
 r=data['materials'].get(uid)
 if not r:return 1000
 n=r[1].lower();return 100*int(bool(re.search('shiny|arkinfo|demonic|_rt_|rampage|voxel|_dark',n)))+2*int('_BaseMap' not in r[4])+2*int('01a' not in n)+int('/Res_Export/' not in r[2])
def choose(uid,i,g):
 if uid in platform and i<len(platform[uid]) and platform[uid][i] in data['materials']:return platform[uid][i],True
 options=slots.get(uid,[])
 if options:
  selected=min(options,key=lambda opt:sum(map(score,opt))/max(len(opt),1) if opt else 9999)
  if i<len(selected) and selected[i] in data['materials'] and not data['materials'][selected[i]][1].startswith(('MI_Eff_','MI_Item_')):return selected[i],True
 n=data['meshes'][uid][1];part=re.sub(r'^M_Parmon_\d+_','',n,flags=re.I).split('_')[0].lower();base=re.sub(r'\d+$','',part)
 if g=='10644':part=n.split('_')[-2].lower();base=re.sub(r'\d+$','',part)
 candidates=groups['materials'][g] or groups['materials'][g[:5]] or groups['materials'][{'10025':'1002503','10781':'10783'}.get(g,'')]
 def rank(x):
  nm=data['materials'][x][1].lower();p=0 if '_'+part+'_' in nm else 20 if '_'+base+'_' in nm else 200
  return p+score(x)-12*int('_%02da'%(i+1) in nm),nm
 return (min(candidates,key=rank) if candidates else None),False
def light(scene,center,r):
 def aim(obj,offset):
  bpy.context.collection.objects.link(obj);obj.location=center+Vector(offset)*r;obj.rotation_euler=(center-obj.location).to_track_quat('-Z','Y').to_euler();obj.hide_set(True)
 cam=bpy.data.cameras.new('Portrait');cam.type='ORTHO';cam.ortho_scale=1.36*r;scene.camera=bpy.data.objects.new('Portrait',cam);aim(scene.camera,(1.1,-3.5,.65))
 for n,pos,power,col in [('Key',(-1.6,-2.1,2.6),110,(1,.91,.83)),('Fill',(2.1,-1.3,1.6),55,(.68,.86,1)),('Rim',(-.2,2,1.7),155,(.8,.94,1))]:
  d=bpy.data.lights.new(n,'AREA');d.energy=power*r*r;d.shape='DISK';d.size=1.7*r;d.color=col;aim(bpy.data.objects.new(n,d),pos)
 world=bpy.data.worlds.new('Slate');world.use_nodes=True;world.node_tree.nodes.get('Background').inputs['Color'].default_value=(.19,.23,.30,1);scene.world=world
 for screen in bpy.data.screens:
  for area in screen.areas:
   if area.type=='VIEW_3D':
    space=area.spaces.active;space.overlay.show_overlays=False;space.shading.color_type='TEXTURE';space.region_3d.view_location=center;space.region_3d.view_distance=r*1.8;space.region_3d.view_rotation=scene.camera.rotation_euler.to_quaternion();space.region_3d.view_perspective='ORTHO'
def build(g):
 t=time.time();bpy.ops.wm.read_factory_settings(use_empty=True);scene=bpy.context.scene;scene.render.fps=30;scene.render.engine='CYCLES';scene.cycles.transparent_max_bounces=40;scene.cycles.samples=32;scene.render.resolution_x=scene.render.resolution_y=1024;scene.render.resolution_percentage=100;scene.render.filepath='//renders/'+g+'_';scene.view_settings.view_transform='AgX';bpy.context.preferences.filepaths.save_version=0;bpy.context.preferences.filepaths.temporary_directory=str(out)
 av=sorted(groups['avatars'][g] or groups['avatars'][g[:5]],key=lambda x:len(data['avatars'][x][1]));meshes=[];mats=[];bounds=[];stat=dict(id=g,parts=[],fur=0,actions=0,skipped=0,exact=0,vertices=0,weighted=0)
 names=set();candidates=sorted(groups['meshes'][g],key=lambda x:-data['meshes'][x][4][0]);main=[x for x in candidates if not re.search('LOD|collider|voxel|shadow|billboard',data['meshes'][x][1],re.I)]
 for uid in main or candidates[:1]:
  row=data['meshes'][uid];n=re.sub(r'_-?\d+$','',row[1]);
  if n in names:continue
  names.add(n);a=dict(np.load(io.BytesIO(member(row,'.npz')),allow_pickle=False));start=0
  for i,count in enumerate(a['sizes']):
   if not count:continue
   item=part(n+'.%02d'%(i+1),a,a['tri'][start:start+count]);start+=count;obj=item[0];meshes.append(item);stat['vertices']+=len(obj.data.vertices);mid,exact=choose(uid,i,g);mats.append(mid);stat['exact']+=int(exact);obj['Unity Mesh']=uid;obj['Unity Material']=mid or '';obj['Renderer match']=exact
   if (re.search(r'_Eye\d+(?:_|$)',n,re.I) and any(re.search(r'_Eye_',data['meshes'][other][1],re.I) for other in main)) or re.search(r'_(?:Rampage|Angry|Break|Damage|Close)(?:_|$)',n,re.I):obj.hide_render=True;obj.hide_set(True)
   obj['PlatformData']=uid in platform and exact
   if 'SkillObj' in n or '_Skill_' in n or '_Ex_Flower' in n or '_Wing_' in n and g=='10233':obj.hide_render=True;obj.hide_set(True)
   if not obj.hide_render:bounds.extend(obj.bound_box[:])
 if not meshes:raise ValueError('no mesh')
 if not av:raise ValueError(f'No Avatar found for Parmon {g}')
 if av:
  avatar=tree('avatars',av[0]);mainhash={b.hash for b in rigmotion.decode_avatar(avatar)};extras=collections.defaultdict(list);primary=[]
  for item in meshes:
   hs=set(map(int,item[1]));other=None
   if hs and not hs.intersection(mainhash):
    candidates=av[1:]+[u for u,x in data['avatars'].items() if x[1] in item[0].name.split('.')[0]+'Avatar' and x[1].startswith('M_SkillObj')]
    other=next((u for u in candidates if hs.issubset({b.hash for b in rigmotion.decode_avatar(tree('avatars',u))})),None)
   if other:extras[other].append(item)
   else:primary.append(item)
  extraweight=0
  for u,items in extras.items():
   aux=rigmotion.build_rig(tree('avatars',u),items,[]);aux.hide_set(True);extraweight+=aux['unity_weighted_vertices']
  candidates_cache={}
  def probe(uid):
   clip=tree('clips',uid);candidates_cache[uid]=clip;return clip
  ids,info=motion_sources.select(g,avatar,data['clips'],probe);stat['motion']=info;stat['sources']=ids;stat['root_motion']=root_motion
  arm=rigmotion.build_rig(avatar,primary,(candidates_cache.pop(x) if x in candidates_cache else tree('clips',x) for x in ids),root_motion=root_motion);candidates_cache.clear();arm.show_in_front=False;arm.hide_set(False);stat.update(actions=arm['unity_actions'],skipped=arm['unity_skipped_clips'],weighted=arm['unity_weighted_vertices']+extraweight,bones=len(mainhash),aux=len(extras),shape_actions=sum(bool(a.get('unity_shape_matches')) for a in bpy.data.actions))
  stat['platform']=sum(int(x[0]['PlatformData']) for x in meshes)
  visible=[b for b in arm.data.bones if 'unity_path_hash' in b];children=collections.defaultdict(list);names_visible={b.name for b in visible}
  for b in visible:
   p=b.parent
   while p and p.name not in names_visible:p=p.parent
   if p and (p.head_local-b.head_local).length>1.e-5:children[p.name].append(b)
  stat['aligned']=sum(any((arm.data.bones[n].tail_local-c.head_local).length<1e-5 for c in cs) for n,cs in children.items());stat['parents']=len(children);stat['revision']=5
 for (obj,*_),mid in zip(meshes,mats):
  mat=tree('materials',mid) if mid else {};refs=data['materials'][mid][4] if mid else {};tex={k:str(root/data['textures'][v][3]) for k,v in refs.items() if v in data['textures']}
  array=refs.get('_FlowDirectionMapSegmentArray')
  if array in layers and '_FlowDirectionMap' not in tex:tex['_FlowDirectionMap']=str(root/layers[array][2][0]);obj['Flow segment']=0
  p=mat.get('m_SavedProperties',{});f=dict(p.get('m_Floats',()));count=dict(p.get('m_Ints',())).get('_FurMaxCount',16);fur=('_FurSpacing' in f and f['_FurSpacing']>0 and count>0 and '_FlowDirectionMap' in tex);shellfur.apply(obj,mat,tex,fur)
  if fur:
   stat['fur']+=1;mod=obj.modifiers[-1];mod[mod.node_group.interface.items_tree['Render Layers'].identifier]=min(64,int(count))
  if mat.get('m_Shader',{}).get('m_PathID')==494895772932496243 and '_BaseMap' in tex:
   material=obj.data.materials[0];nt=material.node_tree;bs=next(n for n in nt.nodes if n.type=='BSDF_PRINCIPLED');base=next(n for n in nt.nodes if n.label=='_BaseMap');uv=nt.nodes.new('ShaderNodeUVMap');uv.uv_map='UVMap';uv.location=(-2060,1020);nt.links.new(uv.outputs[0],base.inputs[0]);cut=nt.nodes.new('ShaderNodeMath');cut.operation='GREATER_THAN';cut.label='Unity • hair card alpha';cut.location=(420,850);cut.inputs[1].default_value=max(0.,min(.9999,f.get('_AlphaCutoff',.5)-.0001));nt.links.new(base.outputs['Alpha'],cut.inputs[0]);nt.links.new(cut.outputs[0],bs.inputs['Alpha']);obj['Hair card']=True;stat['cards']=stat.get('cards',0)+1
  stat['parts'].append([obj.name,mat.get('m_Name'),sorted(tex),fur]);
 orientation.convert_and_check();stat['orientation_error']=scene['orientation_skin_error'];bpy.context.view_layer.update()
 bounds=[v for item in meshes if not item[0].hide_render for v in item[0].bound_box]
 coords=np.asarray(bounds or [v for item in meshes for v in item[0].bound_box]);r=max(.1,float(np.ptp(coords,axis=0).max()));center=Vector((coords.min(axis=0)+coords.max(axis=0))*.5);light(scene,center,r);scene['Unity']='2022.3.62f1';scene['Parmon']=g;scene.frame_set(1);bpy.context.view_layer.update();hero=next((x[0] for x in meshes if any(m.type=='NODES' for m in x[0].modifiers)),meshes[0][0]);bpy.context.view_layer.objects.active=hero;hero.select_set(True)
 if stat['fur']:
  fix_coat.refine(bpy.data.node_groups['Aniimo • Shell Fur']);bpy.context.view_layer.update();stat['coat_version']=2
 evaluated=hero.evaluated_get(bpy.context.evaluated_depsgraph_get()).data;stat['hero_verts']=[len(hero.data.vertices),len(evaluated.vertices)];stat['depth']='aniimo_shell_depth' in evaluated.attributes
 scene['branch']='v5.5';scene['root_motion']=root_motion;scene['Parmon main armature']=arm.name;scene['Aniimo assembly cache']=str(root);arm.data.display_type='OCTAHEDRAL';bpy.context.view_layer.objects.active=arm;arm.select_set(True);hero.select_set(False)
 bpy.ops.file.pack_all();file=out/('Parmon_'+g+'.blend')
 atomic_blend(file,lambda p:bpy.ops.wm.save_as_mainfile(filepath=str(p),compress=True,relative_remap=False))
 print('RESULT',g,stat['actions'],stat['fur'],stat['hero_verts'],round(time.time()-t,2),flush=True)

def reuse_base(g, stamp):
 file=out/('Parmon_'+g+'.blend')
 if not file.is_file() or file.stat().st_mtime_ns<stamp:return False
 try:
  bpy.ops.wm.open_mainfile(filepath=str(file),load_ui=False)
 except RuntimeError:
  return False
 scene=bpy.context.scene
 return (scene.get('Parmon')==g and scene.get('root_motion')==root_motion
         and scene.get('Aniimo assembly cache')==str(root) and scene.get('game_x_axis')=='original'
         and 0 <= scene.get('orientation_skin_error',1) <= .002
         and scene.get('Parmon main armature','') in bpy.data.objects)

def render_base(g):
 scene=bpy.context.scene;scene.render.resolution_percentage=85;scene.cycles.samples=10
 scene.cycles.use_denoising=True;scene.render.filepath=str(out.parent/(g+'.png'))
 bpy.ops.render.render(write_still=True)

def main():
 global root,C,out,root_motion
 parser,args=selection_parser(__doc__,(('reuse','reuse a valid, up-to-date intermediate blend'),
                                      ('render','render a preview of each intermediate blend')))
 root=cache_root();C=root/'cache';out,_=output_paths();root_motion=get_root_motion()
 load_cache()
 ids=select(parser,args.selection,(g for g in groups['meshes'] if valid_id(g) and groups['meshes'][g]))
 out.mkdir(exist_ok=True,parents=True)
 stamp=max(p.stat().st_mtime_ns for p in [
  *(HERE/name for name in ('assemble_v5_aligned.py','orientation.py','rigmotion_v5.py','rigmotion.py','shellfur.py',
                           'fix_coat.py','motion_sources.py','pipeline_paths.py')),
  *(C/(name+'.json') for name in (*data,'v5slots','layers')),
  *((C/'slots.json',) if (C/'slots.json').is_file() else ()),*root.glob('*.zip')]) if args.reuse else 0
 failed=[]
 try:
  for g in ids:
   try:
    if args.reuse and reuse_base(g,stamp):print('REUSED',g,flush=True)
    else:build(g)
    if args.render:render_base(g)
   except Exception:
    failed.append(g);traceback.print_exc()
   gc.collect()
 finally:
  for archive in files.values():archive.close()
  files.clear()
 if failed:raise RuntimeError('Failed projects: '+','.join(failed))

if __name__=='__main__':main()

"""Blender 4.5: independent 120 fps tracks at frame one."""
import re
import bpy,sys,traceback
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parent));sys.dont_write_bytecode=True
from pipeline_paths import atomic_blend,blend_ids,output_paths,read_json,root_motion,select,selection_parser,write_json
def retime(a,factor):
 start,end=map(float,a.frame_range);a['source_seconds']=(end-start)*factor/120
 for fc in a.fcurves:
  pts=fc.keyframe_points
  if len(pts)==1 and pts[0].co.x==1:continue
  xy=np.empty(len(pts)*2,dtype='f');pts.foreach_get('co',xy);xy[::2]=(xy[::2]-1)*factor+1;pts.foreach_set('co',xy);fc.update()
 a.use_frame_range=True;a.frame_end=(end-1)*factor+1;a.frame_start=(start-1)*factor+1
def bind(arm):
 s=bpy.context.scene;ad=arm.animation_data_create();actions=sorted(bpy.data.actions,key=lambda a:(a!=ad.action,not a.name.endswith('_Idle'),a.name));rows=[]
 factor=120*s.render.fps_base/s.render.fps;s.render.fps=120;s.render.fps_base=1
 if len(ad.nla_tracks):raise ValueError('Existing NLA tracks: refusing to flatten')
 s.frame_start=1
 if not actions:
  s['Parmon action count']=0;s.frame_set(1);return rows
 for a in actions:
  assert len(a.slots)==1 and len(a.fcurves)>0,a.name
  a.use_fake_user=True
  if a.slots[0].target_id_type!='OBJECT':ad.action=a
  assert a.slots[0].target_id_type=='OBJECT',a.name
  a.slots[0].name_display=arm.name
  retime(a,factor)
 ad.action=None;ad.use_nla=True;ad.action_extrapolation='NOTHING';cursor=1
 actions.sort(key=lambda a: not a.name.endswith('_Idle'))
 for i,a in enumerate(actions):
  short=re.sub(r'^(?:Ani_)?(?:NPC_)?Parmon_\d+_', '', a.name) or a.name
  label=short.encode('utf8')[:63].decode('utf8','ignore');n=1
  while ad.nla_tracks.get(label) is not None:
   n+=1;label=short.encode('utf8')[:54].decode('utf8','ignore')+f' ({n})'
  track=ad.nla_tracks.new();track.name=label
  track.mute=i!=0;track.lock=False
  start,end=map(float,a.frame_range);duration=max(1.,end-start);frames=max(1,int(round(duration)))+1;strip=track.strips.new(a.name,cursor,a);strip.action_slot=a.slots[0];strip.action_frame_start=start;strip.action_frame_end=start+duration;strip.scale=(frames-1)/duration;strip.extrapolation='NOTHING';strip.blend_type='REPLACE';strip.use_auto_blend=False;strip.blend_in=strip.blend_out=0;strip.name=a.name;strip.select=i==0
  strip.name=track.name;rows.append([a.name,1,frames,len(a.fcurves),start,end,track.name])
 s.frame_start=1;s.frame_end=max(r[2] for r in rows);s.use_preview_range=False;s.frame_set(1);arm.hide_set(False);arm.select_set(True);bpy.context.view_layer.objects.active=arm
 for area in (bpy.context.screen.areas if bpy.context.screen else ()):
  if area.type=='DOPESHEET_EDITOR' and area.ui_type=='TIMELINE':area.type='NLA_EDITOR';area.spaces.active.show_markers=True
 s['Parmon action count']=len(rows);s['Playback']='NLA: every track begins at 1. Enable only one track.'
 text=bpy.data.texts.new('Parmon - Action index');text.write('NLA / Action index  |  Start frame - End frame  |  Action name\n'+''.join(f'{lo:6d} - {hi:6d}  {name}\n' for name,lo,hi,*_ in rows))
 return rows
def check(arm,rows,mode,sample=False):
 s=bpy.context.scene;ad=arm.animation_data;assert len(rows)==len(bpy.data.actions)
 assert s.render.fps==120 and s.render.fps_base==1 and s['root_motion']==mode and arm['unity_root_motion']==mode
 assert s['game_x_axis']=='original' and 0 <= s['orientation_skin_error'] <= .002
 assert s.frame_start==1 and s['Parmon action count']==len(rows)
 assert all(i.packed_file for i in bpy.data.images if i.source=='FILE')
 if not rows:
  assert not ad or (not ad.nla_tracks and ad.action is None)
  return 0
 assert ad.use_nla and ad.action is None and len(ad.nla_tracks)==len(rows) and all(len(t.strips)==1 for t in ad.nla_tracks)
 assert [t.name for t in ad.nla_tracks if not t.mute]==[rows[0][6]]
 assert s.frame_end==max(r[2] for r in rows) and not s.timeline_markers;tested=0
 prev=ad.nla_tracks[rows[0][6]]
 for name,lo,hi,num,start,end,label in rows:
  track=ad.nla_tracks[label];strip=track.strips[0];assert strip.name==label and lo==1
  a=strip.action;assert a.name==name and a.use_fake_user and a.users>=2 and a.slots[0].target_id_type=='OBJECT' and strip.action_slot==a.slots[0],name
  assert abs((end-start)/120-a['source_seconds'])<.0001 and abs((hi-lo)-a['source_seconds']*120)<=1.001,name
  assert not strip.mute and abs(strip.frame_start-lo)<.01 and abs(strip.frame_end-hi)<.01 and len(a.fcurves)==num and num>0,name
  if sample:
   prev.mute=True;track.mute=False;prev=track
   fc=next((f for f in a.fcurves if f.data_path.startswith('pose.bones') and f.data_path.endswith('location')),None)
   if fc:
     for frame in (lo,(lo+hi)//2,hi):
      s.frame_set(frame);actual=arm.path_resolve(fc.data_path)[fc.array_index];expected=fc.evaluate(start+(frame-lo)/strip.scale);assert abs(actual-expected)<.002,(name,frame,actual,expected)
     tested+=1
 prev.mute=True;ad.nla_tracks[rows[0][6]].mute=False;s.frame_set(1);return tested
def main():
 parser,args=selection_parser(__doc__,(('sample','sample channel evaluation during validation'),
                                      ('verify','reopen and validate existing final projects'),
                                      ('render','render a preview of each validated final project')))
 base,dest=output_paths();mode=root_motion();reports=dest/'reports'
 ids=select(parser,args.selection,blend_ids(dest if args.verify else base))
 bad=[]
 for g in ids:
  file=dest/('Parmon_'+g+'.blend');log=reports/(g+'.json');src=base/file.name
  try:
   if args.verify:
    x=read_json(log)
    assert x['id']==g and x['size']==file.stat().st_size and x['root_motion']==mode
    bpy.ops.wm.open_mainfile(filepath=str(file),load_ui=True)
    tested=check(bpy.data.objects[x['armature']],x['clips'],mode,args.sample)
    if args.render:render(file)
    print('VERIFIED',g,len(x['clips']),tested,flush=True);continue
   bpy.ops.wm.open_mainfile(filepath=str(src),load_ui=True)
   scene=bpy.context.scene
   arm=bpy.data.objects[scene['Parmon main armature']];name=arm.name
   if scene['Parmon']!=g or scene['root_motion']!=mode:
    raise ValueError(f'Base file does not match Parmon {g} / PARMON_ROOT={mode}; reassemble it')
   if scene.get('game_x_axis')!='original':
    raise ValueError(f'Base file for {g} uses the retired orientation path; reassemble it')
   rows=bind(arm)
   assert len(rows)==arm['unity_actions']
   bpy.context.preferences.filepaths.save_version=0
   tested=0
   def validate(path):
    nonlocal tested
    bpy.ops.wm.open_mainfile(filepath=str(path),load_ui=True)
    tested=check(bpy.data.objects[name],rows,mode,args.sample)
   atomic_blend(file,lambda p:bpy.ops.wm.save_as_mainfile(filepath=str(p),compress=True,relative_remap=False),validate)
   write_json(log,dict(version=60,orientation_error=bpy.context.scene['orientation_skin_error'],fps=120,root_motion=mode,
                       id=g,armature=name,size=file.stat().st_size,blend_mtime_ns=file.stat().st_mtime_ns,tested=tested,clips=rows))
   if args.render:render(file)
   print('OK',g,len(rows),tested,flush=True)
  except Exception:traceback.print_exc();bad.append(g)
 if bad:raise RuntimeError('Failed projects: '+','.join(bad))

def render(file):
 scene=bpy.context.scene;scene.render.filepath=str(file.with_suffix('.png'))
 bpy.ops.render.render(write_still=True)

if __name__=='__main__':main()

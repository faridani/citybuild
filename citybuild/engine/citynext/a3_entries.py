"""Repair only nonconverged entry flights, preserving their actual door elevation."""
import collections,copy,math,time
import numpy as np
import shapely
from shapely.geometry import Polygon,box,shape
from common import *
from mesh import Mesh
from validate import glb

def unsuitable(r):return r['rise_m']/r['steps']>.175001 or r['tread_m']<.20
def current(m,folder):
    old=m.get('entry_finalization')
    if not old:return not any(unsuitable(r) for r in read_json(folder/'entries.json.gz'))
    return old['script_sha256'] in [sha(Path(__file__)), '545859d830a45c25943865b68c15efa98f2c6c23bffcda1ba54b1680fb9eaa5b'] and all(m['payload_sha256'].get(f)==h for f,h in old['output_sha256'].items())

def solve(entry,support,blocked,allowed):
    c=np.asarray(entry['door_enu_m'][:2],float);nn=np.asarray(entry['foot_enu_m'][:2],float)-c;nn/=np.linalg.norm(nn);dd=np.array([-nn[1],nn[0]]);doorz=entry['door_enu_m'][2];choices=[]
    # Search short flights too: extending down a steep grade need not converge.
    for run in np.arange(.5,12.001,.02):
        bottom=c+nn*run;z=float(support(*bottom));rise=doorz-z;steps=max(1,math.ceil(rise/.175));tread=run/steps
        if rise<=.06 or steps>12 or tread<.20:continue
        pg=Polygon([c-dd*.61+nn*.025,c+dd*.61+nn*.025,bottom+dd*.61,bottom-dd*.61])
        if not allowed.covers(pg) or pg.intersection(blocked).area>.001:continue
        choices.append((abs(tread-.28),run,dict(entry,steps=steps,rise_m=rise,tread_m=tread,foot_enu_m=[*bottom,z],a3_grade_search=True)))
    if not choices:return None
    return min(choices,key=lambda r:r[:2])[2]

def flight(entry,m):
    c=np.asarray(entry['door_enu_m'][:2]);bottom=np.asarray(entry['foot_enu_m'][:2]);run=float(np.linalg.norm(bottom-c));nn=(bottom-c)/run;dd=np.array([-nn[1],nn[0]]);doorz=entry['door_enu_m'][2];bottomz=entry['foot_enu_m'][2];rise=entry['rise_m'];steps=entry['steps'];depth=run/steps;mesh=Mesh('entry',clip=m['bounds_enu_m'],origin=m['origin_enu_m'],protect=True)
    for step in range(steps):
        near=run-step*depth;back=max(0,near-depth);pg=Polygon([c-dd*.55+nn*back,c+dd*.55+nn*back,c+dd*.55+nn*near,c-dd*.55+nn*near]);mesh.prism(pg,bottomz-.05,bottomz+(step+1)*rise/steps,'stone')
    for side in [-1,1]:
        a=c+dd*.6*side;b=a+nn*run;mesh.bar([*a,doorz+.9],[*b,bottomz+.9],.021,'metal',6)
        for t in [0,.5,1]:
            q=a+(b-a)*t;zz=doorz*(1-t)+bottomz*t;mesh.bar([*q,zz],[*q,zz+.9],.018,'metal',4)
    from a3_landmarks import Cuts,trim_mesh
    trim_mesh(mesh,Cuts(box(*m['bounds_enu_m'])).area);mesh.entry_contract=(entry,m);return mesh

def load_mesh(path,m):
    doc,arr=glb(path);mesh=Mesh('entry-repaired-architecture',origin=m['origin_enu_m'])
    for source in doc['meshes']:
      for prim in source['primitives']:
        a=prim['attributes'];v=np.concatenate([arr(a[k]) for k in ['POSITION','NORMAL','TEXCOORD_0','TEXCOORD_1']],axis=1);mesh.parts[doc['materials'][prim['material']]['name']].append(v[arr(prim['indices']).ravel()])
    return mesh

def face_key(t):return tuple(sorted(tuple(float(x) for x in row) for row in np.round(t[:,:3],4)))
def stone_mask(v,entry,m):
    world=v[:,:,:3][:,:,[0,2,1]]*np.array([1,-1,1])+np.asarray(m['origin_enu_m']);c=np.asarray(entry['door_enu_m'][:2]);bottom=np.asarray(entry['foot_enu_m'][:2]);run=np.linalg.norm(bottom-c);nn=(bottom-c)/run;dd=np.array([-nn[1],nn[0]]);p=np.stack([(world[:,:,:2]-c)@dd,(world[:,:,:2]-c)@nn,world[:,:,2]],axis=2);lo=p.min(axis=1);hi=p.max(axis=1);mask=np.zeros(len(v),bool);eps=.0001;depth=run/entry['steps'];base=entry['foot_enu_m'][2]-.05
    for k in range(entry['steps']):
        y1=run-k*depth;y0=max(0,y1-depth);top=entry['foot_enu_m'][2]+(k+1)*entry['rise_m']/entry['steps'];inside=(lo[:,0]>=-.55-eps)&(hi[:,0]<=.55+eps)&(lo[:,1]>=y0-eps)&(hi[:,1]<=y1+eps)&(lo[:,2]>=base-eps)&(hi[:,2]<=top+eps);face=np.zeros(len(v),bool)
        for axis,value in [(0,-.55),(0,.55),(1,y0),(1,y1),(2,base),(2,top)]:face|=(abs(lo[:,axis]-value)<eps)&(abs(hi[:,axis]-value)<eps)
        mask|=inside&face
    return mask

def replace(mesh,old,new,baseline=None):
    removed=0
    for material,parts in old.parts.items():
        if material=='stone' and hasattr(old,'entry_contract'):
            entry,m=old.entry_contract;v=np.concatenate(mesh.parts[material]).reshape(-1,3,10);base=np.concatenate((baseline or mesh).parts[material]).reshape(-1,3,10);expected=np.concatenate(parts).reshape(-1,3,10);bm=stone_mask(base,entry,m)
            def area(a):return float(np.linalg.norm(np.cross(a[:,1,:3]-a[:,0,:3],a[:,2,:3]-a[:,0,:3]),axis=1).sum()/2)
            if abs(area(base[bm])-area(expected))>max(.005,area(expected)*.0001):raise ValueError('Entry solid-surface area does not match immutable source')
            mask=stone_mask(v,entry,m);removed+=int(mask.sum());mesh.parts[material]=[v[~mask].reshape(-1,10)];continue
        faces=np.concatenate(parts).reshape(-1,3,10);needed=collections.Counter(face_key(t) for t in faces);kept=[]
        for t in np.concatenate(mesh.parts[material]).reshape(-1,3,10):
            key=face_key(t)
            if needed[key]:needed[key]-=1;removed+=1
            else:kept.append(t)
        if sum(needed.values()):
            # Adaptive party-wall culling may already have removed a buried
            # stair face. Require its exact presence in the immutable base.
            source=collections.Counter(face_key(t) for t in np.concatenate(baseline.parts[material]).reshape(-1,3,10)) if baseline else {}
            if any(source.get(k,0)<count for k,count in needed.items() if count):raise ValueError('Entry reconstruction did not match '+str(sum(needed.values()))+' '+material+' triangles')
        mesh.parts[material]=[np.asarray(kept).reshape(-1,10)]
    for material,parts in new.parts.items():mesh.parts[material].extend(parts)
    return removed

def finalize(name,root=NEXT):
    start=time.time();folder=root/name;m=read_json(folder/'manifest.json')
    if current(m,folder):return m.get('entry_finalization')
    old=m.get('entry_finalization');key=m.get('adaptive_finalization',{}).get('source_cache_key',m['cache']['key']);cache=root/'.cache/entries'/name/key;cache.mkdir(parents=True,exist_ok=True);arch=folder/'architecture.glb.gz';entries=folder/'entries.json.gz'
    if old:
        original=read_json(cache/'entries.json.gz')
        if sha(arch)==old['output_sha256']['architecture.glb.gz']:source=cache/'architecture.glb.gz'
        else:source=arch
    else:
        original=read_json(entries);(cache/'entries.json.gz').write_bytes(entries.read_bytes());source=arch
    from a2_architecture import register_palette
    from a2_streets import GradedRoads
    from height import Height
    from a3_landmarks import Cuts
    register_palette();data=read_json(DATA/'Tiles'/(name+'.json.gz'));layers,_=Cuts(box(*data['bounds_m'])).filter_layers(data['layers']);roads=GradedRoads(layers.get('roads',[]),Height(),layers.get('landmarks',[]),layers.get('controls',[]));roads.set_buildings(layers);blocked=shapely.union_all([shape(f['geometry']) for f in layers.get('buildings',[])]+[roads.surface]);allowed=box(*m['bounds_enu_m']).difference(Cuts(box(*m['bounds_enu_m'])).area).difference(box(-750,-750,750,750));mesh=load_mesh(source,m);updated=copy.deepcopy(original);repairs=[]
    base=load_mesh(root/'.cache/adaptive'/name/key/'architecture.glb.gz',m) if m.get('adaptive_finalization') else None
    def swap(old,new):
        # replace() checks the flight against the immutable source before it changes the stone, but may already have
        # taken the handrails out: restore the mesh when it refuses.
        saved={k:list(v) for k,v in mesh.parts.items()}
        try:return replace(mesh,old,new,base)
        except ValueError as e:
            mesh.parts.clear();mesh.parts.update(saved);return e
    from a4_fallbacks import ground_entry,omission
    for i,r in enumerate(original):
        if not unsuitable(r):continue
        revised=solve(r,roads.support_z,blocked,allowed)
        # A flight the mesh does not hold exactly as recorded (other stone in its box: a neighbour's foundation, a cut) is
        # kept as generated, and a door whose kit part cannot be told apart keeps its height: feature-local omissions,
        # never a failed tile.
        if revised is None:
            removed=swap(flight(r,m),Mesh('omitted-entry'))
            if isinstance(removed,ValueError):
                omission(m,name,'entry_flight',r['building'],'No safe short entry flight','flight kept as generated',{'unresolved':str(removed)});continue
            kit=read_json(folder/'kit-instances.json.gz')
            try:door=ground_entry(r,kit,roads.support_z);fallback='door at grade';write_json(folder/'kit-instances.json.gz',kit)
            except ValueError as e:door={'unresolved':str(e)};fallback='flight removed; door kit part not identified, door left at its height'
            updated[i]=None;omission(m,name,'entry_flight',r['building'],'No safe short entry flight',fallback,door)
        else:
            removed=swap(flight(r,m),flight(revised,m))
            if isinstance(removed,ValueError):
                omission(m,name,'entry_flight',r['building'],'Entry flight could not be revised','flight kept as generated',{'unresolved':str(removed)});continue
            updated[i]=revised
        repairs.append({'before':r,'after':revised,'removed_triangles':removed})
    if source==arch:(cache/'architecture.glb.gz').write_bytes(arch.read_bytes())
    previous=m['stats']['meshes']['architecture']['triangles'];stats=mesh.write(arch);write_json(entries,[r for r in updated if r is not None]);delta=stats['triangles']-previous;m['stats']['meshes']['architecture']=stats;m['stats']['near_triangles']+=delta;m['stats']['near_with_kit_triangles']+=delta
    files=['architecture.glb.gz','entries.json.gz']+(['kit-instances.json.gz'] if m.get('omissions') else []);m['payload_sha256'].update({f:sha(folder/f) for f in files});result={'script_sha256':sha(Path(__file__)),'source_cache_key':key,'output_sha256':{f:sha(folder/f) for f in files},'repairs':repairs,'triangle_delta':delta,'seconds':round(time.time()-start,3)};m['entry_finalization']=result;write_json(folder/'manifest.json',m,True);print(name,'ENTRY',dumps(result),flush=True);return result

if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('--tile',required=True);a=p.parse_args();finalize(a.tile)

"""Repair only nonconverged entry flights, preserving their actual door elevation."""
import collections,copy,math,time
import numpy as np
import shapely
from shapely.geometry import Polygon,box,shape
from common import *
from mesh import Mesh
from validate import glb

def unsuitable(r):return r['rise_m']/r['steps']>.175001 or r['tread_m']<.20
# Receipts of earlier versions of this pass stand while they left no unsuitable flight; a tile they left one on is
# finished again (ec91...: the pass before recessed entries too steep for their storey became street doors, 10 Dec 2026;
# 61ff...: the pass before it found such an entry baked into the architecture mesh, 11 Dec 2026).
EARLIER=['545859d830a45c25943865b68c15efa98f2c6c23bffcda1ba54b1680fb9eaa5b','ec9153765c2be76eb5909f7300599b1f120cf0b3f71b272b0b7f1a8d361788b1','61ffbe4b41f83a56ffbc87ec5202974e6e19ae6b644f381a5d2441a2a1c40848']
def current(m,folder):
    old=m.get('entry_finalization')
    if not old:return not any(unsuitable(r) for r in read_json(folder/'entries.json.gz'))
    if not all(m['payload_sha256'].get(f)==h for f,h in old['output_sha256'].items()):return False
    return old['script_sha256']==sha(Path(__file__)) or (old['script_sha256'] in EARLIER and not any(unsuitable(r) for r in read_json(folder/'entries.json.gz')))

def tunnel_door(entry,records,part='entry',catalogue=None):
    # The kit's recessed entry (a2_kit tunnel_entry) climbs its storey in 23 steps, so in a storey over 23 x 17.5 cm =
    # 4.025 m (lidar-measured ground storeys reach 5.5 m) its risers are too high, and no flight outside can stand in for
    # a stair 7.8 m inside. Another part of the same style takes the portal's place (the street door, or the window of the
    # cells beside it), same place and size. A part an earlier run of the pass already swapped counts, so finishing a tile
    # again gives the same result.
    foot=np.asarray(entry['foot_enu_m']);matches=[r for r in records if r['id'].startswith(entry['building']+'/') and r['asset'].endswith(('/tunnel_entry','/entry','/window')) and np.linalg.norm(np.asarray(r['position_enu_m'])-foot)<.01]
    if not matches:raise Baked('No kit record of the recessed entry: '+entry['building'])
    if len(matches)!=1:raise ValueError('Cannot identify unique recessed entry kit part: '+entry['building'])
    r=matches[0];before=copy.deepcopy(r);asset=r['asset'].rsplit('/',1)[0]+'/'+part
    if catalogue is not None and asset not in catalogue:raise ValueError('No kit part '+asset)
    r['asset']=asset
    return {'instance_id':r['id'],'before':before,'after':copy.deepcopy(r)}

class Baked(ValueError):
    """No kit record: Assemblies.put baked the part into the architecture mesh (its box crossed the tile edge or a cut)."""

PARTS={}
def baked_part(m,asset,xy,z,yaw,s,scheme,cut):
    # The triangles Assemblies.put bakes into the architecture mesh for a part whose box crosses the tile edge or a landmark
    # cut, clipped and trimmed as generate clips and trims that mesh: the same arithmetic gives the same float32 corners, so
    # a part baked by the generator is found exactly and its replacement lies as the generator would have laid it.
    from a2_kit import make_part,transform_into,STYLES
    from a3_landmarks import trim_mesh
    style,part=asset.split('/');c=math.cos(yaw);si=math.sin(yaw);mat=np.array([[c*s[0],-si*s[1],0,xy[0]],[si*s[0],c*s[1],0,xy[1]],[0,0,s[2],z],[0,0,0,1]])
    roles={r:f'a2_{scheme}_{r}' for r in ['body','trim','accent']}
    if style in STYLES[:4]:roles['body']+='_timber'
    roles['shingle']=f'a2_{scheme}_body_shingle'
    if asset not in PARTS:PARTS[asset]=make_part(style,part,0)
    moved=Mesh('clipped-part');transform_into(moved,PARTS[asset],matrix=mat);out=Mesh('baked-'+part,m['bounds_enu_m'],m['origin_enu_m'],True)
    for role,parts in moved.parts.items():
        for tri in np.concatenate(parts).reshape(-1,3,10):out.triangle(tri[:,:3][:,[0,2,1]]*np.array([1,-1,1]),roles.get(role,role),tri[:,6:8],tri[:,8:10])
    trim_mesh(out,cut);return out

def placements(entry,records,exposure):
    # The yaw and cell width a recessed entry was placed with (its scale is cell width / 2.4, 1, storey / 3.2): those of the
    # parts beside it on its front, nearest first, else from the length of a street front of its building (3.1 m cells).
    foot=np.asarray(entry['foot_enu_m'],float);nn=foot[:2]-np.asarray(entry['door_enu_m'][:2],float);nn/=np.linalg.norm(nn);yaw=math.atan2(nn[0],-nn[1]);out=[]
    beside=[r for r in records if r['id'].startswith(entry['building']+'/0/') and abs(float(np.dot(np.asarray(r['position_enu_m'][:2])-foot[:2],nn)))<.01 and abs((r['yaw_degrees_enu']-math.degrees(yaw)+180)%360-180)<1e-6]
    for r in sorted(beside,key=lambda r:np.linalg.norm(np.asarray(r['position_enu_m'][:2])-foot[:2])):out.append((math.radians(r['yaw_degrees_enu']),r['scale'][0]))
    for e in exposure:
        if e['building']==entry['building'] and e['tier']==0 and e['street']:out.append((yaw,e['length_m']/max(1,round(e['length_m']/3.1))/2.4))
    return list(dict.fromkeys(out))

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
    register_palette();data=read_json(DATA/'Tiles'/(name+'.json.gz'));layers,_=Cuts(box(*data['bounds_m'])).filter_layers(data['layers']);roads=GradedRoads(layers.get('roads',[]),Height(),layers.get('landmarks',[]),layers.get('controls',[]));roads.set_buildings(layers);blocked=shapely.union_all([shape(f['geometry']) for f in layers.get('buildings',[])]+[roads.surface]);cut=Cuts(box(*m['bounds_enu_m'])).area;allowed=box(*m['bounds_enu_m']).difference(cut).difference(box(-750,-750,750,750));mesh=load_mesh(source,m);updated=copy.deepcopy(original);repairs=[]
    base=load_mesh(root/'.cache/adaptive'/name/key/'architecture.glb.gz',m) if m.get('adaptive_finalization') else None
    index={};context={}
    def swap(old,new):
        # replace() checks the flight against the immutable source before it changes the stone, but may already have
        # taken the handrails out: restore the mesh when it refuses.
        saved={k:list(v) for k,v in mesh.parts.items()};index.clear()
        try:return replace(mesh,old,new,base)
        except ValueError as e:
            mesh.parts.clear();mesh.parts.update(saved);return e
    def found(old):
        # Nearly all of a reconstruction's triangles are in the mesh (adaptive culling may have taken a buried one): it is
        # the part as generated, not another placement's. replace() then requires every one, or its trace in the base.
        need=have=0
        for material,parts in old.parts.items():
            if not parts:continue
            if material not in index:index[material]=collections.Counter(face_key(t) for t in np.concatenate(mesh.parts[material]).reshape(-1,3,10)) if mesh.parts.get(material) else collections.Counter()
            wanted=collections.Counter(face_key(t) for t in np.concatenate(parts).reshape(-1,3,10));need+=sum(wanted.values());have+=sum(min(c,index[material][k]) for k,c in wanted.items())
        return need>0 and have>=need*.9
    def baked_door(r,part,kit):
        # The recessed entry Assemblies.put baked into the architecture mesh: its triangles, found as the generator made
        # them, give way to the same style's street door or window, baked the same way, in the same place and size.
        if not context:context.update(arch={a['id']:a for a in read_json(folder/'architecture.json.gz')},exposure=read_json(folder/'facade-exposure.json.gz') if (folder/'facade-exposure.json.gz').exists() else [])
        a=context['arch'].get(r['building']);foot=r['foot_enu_m']
        if a is None:return ValueError('No architecture record: '+r['building'])
        for yaw,sx in placements(r,kit,context['exposure']):
            s=(sx,1,r['rise_m']/3.2);old=baked_part(m,a['archetype']+'/tunnel_entry',foot[:2],foot[2],yaw,s,a['scheme'],cut)
            if not found(old):continue
            new=baked_part(m,a['archetype']+'/'+part,foot[:2],foot[2],yaw,s,a['scheme'],cut);removed=swap(old,new)
            if isinstance(removed,ValueError):return removed
            return {'baked_into':'architecture.glb.gz','before':a['archetype']+'/tunnel_entry','after':a['archetype']+'/'+part,'position_enu_m':list(foot),'yaw_degrees_enu':math.degrees(yaw),'scale':list(s),'removed_triangles':removed,'added_triangles':sum(len(np.concatenate(v))//3 for v in new.parts.values() if v)}
        return ValueError('Recessed entry not found in the architecture mesh: '+r['building'])
    from a4_fallbacks import ground_entry,omission
    swapped=[]
    for i,r in enumerate(original):
        if not unsuitable(r):continue
        if r.get('type')=='recessed_tunnel':
            # The street door at the stair's foot, with steps down where its threshold stands above the ground outside (as
            # the generator lays at its street doors). Where no flight fits (a house standing on its measured ground
            # metres above the street), no door: the cell gets the window of the cells beside it, not a door in mid-air.
            foot=np.asarray(r['foot_enu_m'],float);out=foot[:2]-np.asarray(r['door_enu_m'][:2],float);out/=np.linalg.norm(out)
            rise=foot[2]-float(roads.support_z(*(foot[:2]+out*.3)))
            steps=solve({'building':r['building'],'steps':1,'rise_m':0.,'tread_m':.3,'door_enu_m':foot.tolist(),'foot_enu_m':[*(foot[:2]+out),foot[2]]},roads.support_z,blocked,allowed) if rise>.06 else None
            part='window' if rise>.06 and steps is None else 'entry'
            kit=read_json(folder/'kit-instances.json.gz');saved={k:list(v) for k,v in mesh.parts.items()}
            # A part the generator baked into the architecture mesh (it touched a landmark cut or the tile edge) is swapped there.
            try:door=tunnel_door(r,kit,part,read_json(NEXT/'Kit/catalogue.json')['assets'])
            except Baked:door=baked_door(r,part,kit)
            except ValueError as e:door=e
            if isinstance(door,ValueError):
                omission(m,name,'entry_flight',r['building'],'Recessed entry stair too steep for its storey','recessed stair kept as generated',{'unresolved':str(door)});continue
            if steps is not None and isinstance(swap(Mesh('no-flight'),flight(steps,m)),ValueError):
                mesh.parts.clear();mesh.parts.update(saved);index.clear()
                omission(m,name,'entry_flight',r['building'],'Recessed entry stair too steep for its storey','recessed stair kept as generated',{'unresolved':'steps for the street door did not fit the mesh'});continue
            if 'baked_into' not in door:write_json(folder/'kit-instances.json.gz',kit);swapped.append(door)
            updated[i]=steps
            fallback='street door in the portal, with steps down to the ground' if steps else 'street door in the portal, at grade' if part=='entry' else f'no entry on this front: the threshold stands {rise:.2f} m above the ground and no flight fits; the window of the cells beside it'
            omission(m,name,'entry_flight',r['building'],'Recessed entry stair too steep for its storey',fallback,door)
            repairs.append({'before':r,'after':steps,'removed_triangles':door.get('removed_triangles',0),'kit_part':door});continue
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
    if swapped:
        cat=read_json(NEXT/'Kit/catalogue.json')['assets'];kit=read_json(folder/'kit-instances.json.gz');s=m['stats']
        kit_delta=sum(cat[d['after']['asset']]['lods'][0]['triangles']-cat[d['before']['asset']]['lods'][0]['triangles'] for d in swapped)
        s['kit_triangles_lod0']+=kit_delta;s['near_with_kit_triangles']+=kit_delta;s['kit_parts']=dict(collections.Counter(r['asset'] for r in kit))
        from a3_cache import fingerprint
        m['cache']=fingerprint(name,{r['asset'] for r in kit})
    if source==arch:(cache/'architecture.glb.gz').write_bytes(arch.read_bytes())
    previous=m['stats']['meshes']['architecture']['triangles'];stats=mesh.write(arch);write_json(entries,[r for r in updated if r is not None]);delta=stats['triangles']-previous;m['stats']['meshes']['architecture']=stats;m['stats']['near_triangles']+=delta;m['stats']['near_with_kit_triangles']+=delta
    files=['architecture.glb.gz','entries.json.gz']+(['kit-instances.json.gz'] if m.get('omissions') else []);m['payload_sha256'].update({f:sha(folder/f) for f in files});result={'script_sha256':sha(Path(__file__)),'source_cache_key':key,'output_sha256':{f:sha(folder/f) for f in files},'repairs':repairs,'triangle_delta':delta,'seconds':round(time.time()-start,3)};m['entry_finalization']=result;write_json(folder/'manifest.json',m,True);print(name,'ENTRY',dumps(result),flush=True);return result

if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('--tile',required=True);a=p.parse_args();finalize(a.tile)

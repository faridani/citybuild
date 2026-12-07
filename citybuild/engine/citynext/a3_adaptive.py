"""Rerunnable finishing stage: hidden render faces and secondary construction only.

Keeps the authored height grid, every street facade, transport and roof silhouette.
Inputs live beside outputs in Next/.cache, never in the active A2 folders.
"""
import argparse,collections,copy,math,time
import numpy as np
import shapely
from shapely.geometry import shape,box
from common import *
from mesh import Mesh,PALETTE
from validate import glb

def finish_key():return sha(Path(__file__))

def base_current(name,root=NEXT):
    from a3_cache import fingerprint,geometry_current
    m=read_json(root/name/'manifest.json');old=m.get('adaptive_finalization')
    if not old:return geometry_current(name,root)
    original=read_json(root/'.cache/adaptive'/name/old['source_cache_key']/'manifest.json')
    if fingerprint(name,original['cache']['inputs']['kit_assets'])['key']!=original['cache']['key']:return False
    return all((root/name/f).is_file() and sha(root/name/f)==h for f,h in m['payload_sha256'].items())

def part(part,lod):
    from a2_kit import face,block
    m=Mesh('service-'+part)
    if part=='pier':face(m,-1.2,1.2,0,3.2,0,'body')
    elif part=='parapet_light':
        face(m,-1.2,1.2,0,.48,0,'body');face(m,-1.2,1.2,0,.48,.20,'body');m.quad([(-1.2,-.04,.48),(1.2,-.04,.48),(1.2,.24,.48),(-1.2,.24,.48)],'trim')
    elif part=='window_light':
        # Four solid wall strips, glass, four reveal faces: real recessed opening.
        for a,b,c,d in [(-1.2,-.43,0,3.2),(.43,1.2,0,3.2),(-.43,.43,0,.95),(-.43,.43,2.35,3.2)]:face(m,a,b,c,d,0,'body')
        face(m,-.43,.43,.95,2.35,.18,'glass')
        for a,b in [((-.43,.95),(.43,.95)),((.43,.95),(.43,2.35)),((.43,2.35),(-.43,2.35)),((-.43,2.35),(-.43,.95))]:m.quad([(a[0],0,a[1]),(b[0],0,b[1]),(b[0],.19,b[1]),(a[0],.19,a[1])],'trim')
    elif part=='fire_escape_light':
        # Open angle-section steel, with no invisible bar caps or back faces.
        # All eleven ladder rungs and seven upright bars remain at LOD0.
        def angle(a,b,r=.022):
            a=np.array(a,float);b=np.array(b,float);d=b-a;d/=np.linalg.norm(d);u=np.cross(d,[0,0,1] if abs(d[2])<.9 else [0,1,0]);u/=np.linalg.norm(u);v=np.cross(d,u)
            m.quad([a,b,b+u*r*2,a+u*r*2],'metal');m.quad([a+v*r*2,b+v*r*2,b,a],'metal')
        m.prism(box(-.85,-1.02,.85,-.08),-.06,0,'metal')
        for x in [-.82,.82]:
            angle([x,-.12,-.75],[x,-.99,-.02],.025);angle([x,-1,0],[x,-1,1.03]);angle([x,-1,1.03],[x,-.08,1.03])
        angle([-.84,-1,1.03],[.84,-1,1.03])
        for x in np.linspace(-.65,.65,7 if lod==0 else 4):angle([x,-1,0],[x,-1,1],.012)
        for x in [-.65,-.16]:angle([x,-.96,0],[x,-.12,3.2])
        for z in np.arange(.28,3.2,.28 if lod==0 else .56):
            y=-.96+.84*z/3.2;angle([-.65,y,z],[-.16,y,z],.015)
    elif part=='chimney_light':
        # Brick shaft with overhanging cap and two open square ceramic flues.
        # Embedded bottoms and the shaft top inside the cap are omitted.
        for a,b in [((-.3,-.25),(.3,-.25)),((.3,-.25),(.3,.25)),((.3,.25),(-.3,.25)),((-.3,.25),(-.3,-.25))]:m.wall(a,b,0,1.12,'stone')
        m.prism(box(-.36,-.31,.36,.31),1.1,1.25,'trim')
        for x in [-.16,.16]:m.bar([x,0,1.25],[x,0,1.55],.105,'tile',4,caps=False)
    elif part=='plant_light':
        # Folded metal rooftop ventilator with a recessed exhaust face.
        m.prism(box(-.45,-.35,.45,.35),0,.75,'metal')
        m.quad([(-.5,-.4,.75),(.5,-.4,.75),(.5,.4,.81),(-.5,.4,.81)],'roof')
        for z in [.16,.34,.52]:face(m,-.39,.39,z,z+.05,-.351,'recess')
    elif part=='air_handler':
        # Galvanized casing on a plinth, service hatch, deep louvre blades,
        # paired fan cowls and a weathering cap; no undetailed stand-in block.
        m.prism(box(-1.35,-.85,1.35,.85),0,.18,'stone')
        m.prism(box(-1.22,-.72,1.22,.72),.18,1.30,'metal')
        face(m,-.42,.42,.28,1.12,-.729,'accent')
        for z in np.arange(.32,1.2,.16 if lod==0 else .32):
            for x0,x1 in [(-1.15,-.48),(.48,1.15)]:m.quad([(x0,-.76,z),(x1,-.76,z),(x1,-.86,z+.055),(x0,-.86,z+.055)],'recess')
        for x in [-.62,.62]:
            m.bar([x,0,1.30],[x,0,1.53],.43,'metal',12 if lod==0 else 6)
            for angle in np.linspace(0,math.tau,4,endpoint=False):
                c,s=math.cos(angle),math.sin(angle);m.quad([(x,0,1.535),(x+c*.35,-s*.35,1.535),(x+c*.35+s*.09,-s*.35+c*.09,1.535),(x+s*.09,c*.09,1.535)],'recess')
        m.bar([.32,-.76,.70],[.32,-.76,.88],.018,'metal',4)
    return m

def add_kit():
    from a2_architecture import register_palette
    register_palette();folder=NEXT/'Kit';cat=read_json(folder/'catalogue.json')
    for key in ['pier','parapet_light','window_light','fire_escape_light','chimney_light','plant_light','air_handler']:
        lods=[]
        for lod in range(3):
            path=folder/f'service-{key}-lod{lod}.glb.gz';stats=part(key,lod).write(path);lods.append({'file':path.name,'sha256':sha(path),**stats})
        cat['assets']['service/'+key]={'lods':lods,'switch_distance_m':[0,45,120],'local_axes':'X facade tangent,Y inward,Z up'}
    cat['adaptive_kit_sha256']=finish_key();write_json(folder/'catalogue.json',cat,True)
    return cat

def buried_terrain(path,m,data,architectures):
    """Cull only whole faces strictly inside an opaque generated building volume."""
    from a2_architecture import register_palette
    register_palette();by_id={a['id']:a for a in architectures if 'base_m' in a};geoms=[];tops=[]
    for f in data['layers'].get('buildings',[]):
        a=by_id.get(f['id'])
        if a is None:continue
        g=shapely.make_valid(shape(f['geometry'])).buffer(-.4)
        if g.is_empty:continue
        geoms.append(g);tops.append(a['base_m']+a['height_m']-.3)
    doc,arr=glb(path);out=Mesh(m['tile']+'-terrain',origin=m['origin_enu_m']);tree=shapely.STRtree(geoms);removed=0;origin=np.array(m['origin_enu_m']);bounds=m['bounds_enu_m']
    for mesh in doc['meshes']:
      for prim in mesh['primitives']:
        attrs=prim['attributes'];ix=arr(prim['indices']).ravel().reshape(-1,3);p=arr(attrs['POSITION']);v=p[ix];world=v[:,:,[0,2,1]]*np.array([1,-1,1])+origin;pg=shapely.polygons(world[:,:,:2]);pairs=tree.query(pg,predicate='within');keep=np.ones(len(ix),bool)
        if pairs.shape[1]:
            face,building=pairs;lo=world.min(axis=1);hi=world.max(axis=1);safe=(lo[:,0]>bounds[0]+.5)&(hi[:,0]<bounds[2]-.5)&(lo[:,1]>bounds[1]+.5)&(hi[:,1]<bounds[3]-.5)
            # Preserve the exact legacy joining strip and all landmark terrain.
            if PROT>0:safe&=~((lo[:,0]<PROT+.5)&(hi[:,0]>-PROT-.5)&(lo[:,1]<PROT+.5)&(hi[:,1]>-PROT-.5))
            eligible=safe[face]&(hi[face,2]<np.asarray(tops)[building]);keep[face[eligible]]=False
        removed+=int((~keep).sum());attrs_array=np.concatenate([p,arr(attrs['NORMAL']),arr(attrs['TEXCOORD_0']),arr(attrs['TEXCOORD_1'])],axis=1);out.parts[doc['materials'][prim['material']]['name']].append(attrs_array[ix[keep]].reshape(-1,10))
    return out,removed

def buried_partywalls(path,m,data,architectures):
    """Remove opaque wall faces whose outward side is inside a neighbour.

    Both all three projected vertices and the elevation must be occluded. A
    second probe behind the face prevents mistaking its own building for the
    occluder. Glazing, reveals, roof faces and all kit instances are untouched.
    """
    from a2_architecture import register_palette
    register_palette();by_id={a['id']:a for a in architectures if 'base_m' in a};geoms=[];tops=[]
    for f in data['layers'].get('buildings',[]):
        a=by_id.get(f['id'])
        if a is None:continue
        geoms.append(shapely.make_valid(shape(f['geometry'])));tops.append(a['base_m']+a['height_m']-.1)
    tree=shapely.STRtree(geoms);doc,arr=glb(path);out=Mesh(m['tile']+'-architecture',origin=m['origin_enu_m']);removed=0;origin=np.asarray(m['origin_enu_m']);bounds=m['bounds_enu_m']
    for source in doc['meshes']:
      for prim in source['primitives']:
        attrs=prim['attributes'];a=np.concatenate([arr(attrs[k]) for k in ['POSITION','NORMAL','TEXCOORD_0','TEXCOORD_1']],axis=1);ix=arr(prim['indices']).ravel().reshape(-1,3);v=a[ix];mat=doc['materials'][prim['material']]['name'];keep=np.ones(len(ix),bool)
        if '_body' in mat or mat=='stone':
            world=v[:,:,:3][:,:,[0,2,1]]*np.array([1,-1,1])+origin;normal=v[:,0,3:6][:,[0,2,1]]*np.array([1,-1,1]);lo=world.min(axis=1);hi=world.max(axis=1);eligible=(abs(normal[:,2])<.1)&(lo[:,0]>bounds[0]+.5)&(hi[:,0]<bounds[2]-.5)&(lo[:,1]>bounds[1]+.5)&(hi[:,1]<bounds[3]-.5);ids=np.flatnonzero(eligible)
            if len(ids):
                projected=shapely.convex_hull(shapely.polygons(world[ids,:,:2]+normal[ids,None,:2]*.08));pairs=tree.query(projected,predicate='within')
                if pairs.shape[1]:
                    face=ids[pairs[0]];building=pairs[1];behind=shapely.points(world[face,:,:2].mean(axis=1)-normal[face,:2]*.08);outside_owner=~shapely.covers(np.asarray(geoms,dtype=object)[building],behind);safe=outside_owner&(hi[face,2]<np.asarray(tops)[building]);keep[face[safe]]=False
        removed+=int((~keep).sum());out.parts[mat].append(v[keep].reshape(-1,10))
    return out,removed

def roof_layout(records,data,architectures,core):
    """Scale equipment to usable roof area; reject all footprint/cut crossings."""
    from buildings import seed
    from shapely.geometry import Polygon,Point
    from a3_landmarks import Cuts
    allowed=core.difference(Cuts(core).area).difference(protected_box());by_id={f['id']:shape(f['geometry']).simplify(.16,preserve_topology=True) for f in data['layers'].get('buildings',[])};added=[];roof_records=collections.defaultdict(list)
    for r in records:
        if '/roof-' in r['id']:roof_records[r['id'].split('/roof-',1)[0]].append(r)
        elif r['id'].endswith('/skylight'):roof_records[r['id'][:-9]].append(r)
    for a in architectures:
        if 'base_m' not in a or a['id'] not in by_id or a.get('roof_form','').startswith('gable'):continue
        g=by_id[a['id']];h=a['height_m'];tower='tower' in a['archetype'];v=seed(a['id']);foot=g
        if tower and h>25:foot=g.buffer(-min(1.6,math.sqrt(g.area)*.035),join_style=2).buffer(-1.1,join_style=2)
        inset=foot.buffer(-2.,join_style=2)
        if inset.is_empty:continue
        existing=roof_records.get(a['id'],[]);local_added=[];yaw=math.radians(existing[0]['yaw_degrees_enu']) if existing else 0.;d=np.array([math.cos(yaw),math.sin(yaw)]);n=np.array([-d[1],d[0]]);origin=np.array(inset.representative_point().coords[0]);roof=a['base_m']+h+.15
        def put(asset,pos,scale,half):
            hx,hy=half;pg=Polygon([pos+d*x*scale[0]+n*y*scale[1] for x,y in [(-hx,-hy),(hx,-hy),(hx,hy),(-hx,hy)]]).buffer(.1)
            if not inset.covers(pg) or not allowed.covers(pg):return False
            for r in existing+local_added:
                if r['id'].startswith(a['id']+'/') and np.linalg.norm(np.asarray(r['position_enu_m'][:2])-pos)<max(hx*scale[0],hy*scale[1])+1.4:return False
            added.append({'id':a['id']+'/roof-layout/'+str(len(added)),'asset':asset,'position_enu_m':[float(pos[0]),float(pos[1]),roof],'yaw_degrees_enu':math.degrees(yaw),'scale':list(scale),'scheme':a['scheme'],'material_overrides':{'body':f"a2_{a['scheme']}_body",'trim':f"a2_{a['scheme']}_trim",'accent':f"a2_{a['scheme']}_accent"},'lod':0});local_added.append(added[-1]);return True
        if tower and g.area>250:
            placed=0;maximum=min(10,max(2,int(g.area/(170+(v%5)*55))));rng=np.random.default_rng(v);layout=np.array([(-5,-4),(5,-4),(-5,4),(5,4),(0,-9),(0,9),(-10,0),(10,0),(-10,-8),(10,8)],float);layout=layout[rng.permutation(len(layout))]+rng.uniform(-1.2,1.2,(len(layout),2));spread=.85+(v%4)*.12
            for u,w in layout*spread:
                if v%2:u,w=w,-u
                pos=origin+d*u+n*w;index=placed;size=.95+float(rng.random())*.65
                asset,scale,half=('roof/bulkhead',(1.4+size*.35,1.2+size*.4,1.2+(v%3)*.25),(1.03,1.38)) if index==0 else ('roof/deck',(1.35,1.35,1.),(1.63,1.63)) if index==1 and v%5==0 else ('roof/sawtooth',(1.2+size*.3,1.4+size*.3,1.),(1.,1.5)) if (index+v)%4==0 else ('service/air_handler',(size,size,1.+(v%3)*.15),(1.36,.87))
                if put(asset,pos,scale,half):placed+=1
                if placed>=maximum:break
            if a['archetype']=='masonry_tower' and v%7==0:
                for u,w in [(-7,7),(7,-7),(0,6)]:
                    if put('roof/tank',origin+d*u+n*w,(1.4,1.4,1.25),(1.16,1.16)):break
        elif not tower and v%3!=0:
            # Sloped rear roofs and north-light sheds coexist with tar decks.
            for u,w in [(0,-4),(0,4),(-4,0),(4,0)]:
                asset='roof/gable' if v%2 else 'roof/sawtooth'
                if put(asset,origin+d*u+n*w,(1.7,2.0,1.4),(1.08,1.56)):break
    records.extend(added);return len(added)

def finalize(name,root=NEXT):
    from a3_cache import fingerprint,geometry_current
    from a3_budget import limit
    start=time.time();folder=root/name;m=read_json(folder/'manifest.json')
    if not base_current(name,root):raise ValueError('Stale geometry; regenerate '+name)
    old=m.get('adaptive_finalization')
    if old and old['script_sha256']==finish_key():return old
    key=old['source_cache_key'] if old else m['cache']['key'];cache=root/'.cache/adaptive'/name/key;cache.mkdir(parents=True,exist_ok=True)
    if not old:
        write_json(cache/'manifest.json',m,True)
        for file in ['terrain.glb.gz','architecture.glb.gz','kit-instances.json.gz']:
            if (folder/file).exists():(cache/file).write_bytes((folder/file).read_bytes())
    # Earlier finishing editions never changed architecture; retain that exact
    # original when upgrading their finishing cache without a geometry rebuild.
    if not (cache/'architecture.glb.gz').exists() and (folder/'architecture.glb.gz').exists():
        if sha(folder/'architecture.glb.gz')!=read_json(cache/'manifest.json')['payload_sha256']['architecture.glb.gz']:raise ValueError('No unchanged architecture input for adaptive upgrade')
        (cache/'architecture.glb.gz').write_bytes((folder/'architecture.glb.gz').read_bytes())
    original=read_json(cache/'manifest.json');records=read_json(cache/'kit-instances.json.gz');cat=read_json(NEXT/'Kit/catalogue.json');changed=collections.Counter()
    def street_part(r):return '/roof-layout/' not in r['id'] and not r['asset'].startswith('service/') and not r['id'].endswith(('/roof-chimney','/roof-plant'))
    street_before=copy.deepcopy([r for r in records if street_part(r)])
    before=original['stats']['near_with_kit_triangles'];removed=party_removed=0;data=read_json(DATA/'Tiles'/(name+'.json.gz'));architectures=read_json(folder/'architecture.json.gz')
    if (cache/'terrain.glb.gz').exists():
        mesh,removed=buried_terrain(cache/'terrain.glb.gz',m,data,architectures)
        if removed:
            stats=mesh.write(folder/'terrain.glb.gz');m['stats']['meshes']['terrain']=stats
        elif old and old.get('buried_terrain_faces_removed'):
            (folder/'terrain.glb.gz').write_bytes((cache/'terrain.glb.gz').read_bytes());m['stats']['meshes']['terrain']=original['stats']['meshes']['terrain']
    if (cache/'architecture.glb.gz').exists():
        mesh,party_removed=buried_partywalls(cache/'architecture.glb.gz',m,data,architectures)
        if party_removed:m['stats']['meshes']['architecture']=mesh.write(folder/'architecture.glb.gz')
        elif old and old.get('buried_partywall_faces_removed'):
            (folder/'architecture.glb.gz').write_bytes((cache/'architecture.glb.gz').read_bytes());m['stats']['meshes']['architecture']=original['stats']['meshes']['architecture']
    # Narrow cells are piers, not implausibly compressed windows. Other service
    # windows keep the full sash unless the actual delivered tile exceeds 1.5 M.
    for r in records:
        if r['asset']=='service/window' and r['scale'][0]*2.4<1.8:r['asset']='service/pier';changed['narrow_window_to_pier']+=1
    windows=collections.defaultdict(list)
    for r in records:
        if r['asset']=='service/window':windows[r['id'].rsplit('/',1)[0]].append(r)
    from a3_landmarks import Cuts
    from shapely.geometry import Polygon
    core=box(*m['bounds_enu_m']);allowed=core.difference(Cuts(core).area).difference(protected_box());revised=[]
    for r in records:
        if r['asset']=='service/fire_escape':
            nearby=windows.get(r['id'].rsplit('/',1)[0],[])
            if not nearby:changed['escape_without_access_omitted']+=1;continue
            window=min(nearby,key=lambda w:math.dist(w['position_enu_m'][:2],r['position_enu_m'][:2]));yaw=math.radians(r['yaw_degrees_enu']);d=np.array([math.cos(yaw),math.sin(yaw)]);n=np.array([-d[1],d[0]]);c=np.asarray(window['position_enu_m'][:2]);pg=Polygon([c+d*x+n*y for x,y in [(-.9,-1.1),(.9,-1.1),(.9,.1),(-.9,.1)]])
            if not allowed.covers(pg):changed['escape_at_cut_omitted']+=1;continue
            r['position_enu_m'][:2]=window['position_enu_m'][:2];changed['escape_aligned_to_opening']+=1
        revised.append(r)
    records=revised
    roof_additions=roof_layout(records,data,architectures,box(*m['bounds_enu_m']))
    def cost():return sum(cat['assets'][r['asset']]['lods'][0]['triangles'] for r in records)
    paint_delta=m['stats']['meshes'].get('markings',{}).get('triangles',0)-original['stats']['meshes'].get('markings',{}).get('triangles',0)
    near=original['stats']['near_triangles']-removed-party_removed+paint_delta
    if near+cost()>1500000:
        for r in records:
            if r['asset']=='service/fire_escape':r['asset']='service/fire_escape_light';changed['angle_section_escape']+=1
            elif r['asset']=='service/window':r['asset']='service/window_light';changed['recessed_window_without_applied_sash']+=1
            elif r['asset']=='service/parapet':r['asset']='service/parapet_light';changed['rear_coping_without_applied_band']+=1
            elif r['id'].endswith('/roof-chimney'):r['asset']='service/chimney_light';changed['roof_chimney']+=1
            elif r['id'].endswith('/roof-plant'):r['asset']='service/plant_light';changed['roof_plant']+=1
    assert street_before==[r for r in records if street_part(r)]
    write_json(folder/'kit-instances.json.gz',records);m['stats']['near_triangles']=near;m['stats']['kit_triangles_lod0']=cost();m['stats']['near_with_kit_triangles']=near+cost();m['stats']['kit_instances']=len(records);m['stats']['kit_parts']=dict(collections.Counter(r['asset'] for r in records));m['kit_catalogue_sha256']=sha(NEXT/'Kit/catalogue.json')
    result={'script_sha256':finish_key(),'source_cache_key':key,'before_triangles':before,'after_triangles':near+cost(),'buried_terrain_faces_removed':removed,'buried_partywall_faces_removed':party_removed,'substitutions':dict(changed),'roof_groups_added':roof_additions,'street_instances_unchanged':len(street_before),'height_grid_sha256':sha(folder/'ground.f32'),'seconds':round(time.time()-start,3)}
    m['adaptive_finalization']=result;m['payload_sha256']={f:sha(folder/f) for f in m['files']};m['cache']=fingerprint(name,{r['asset'] for r in records});m['accepted']=bool(m.get('parking_finalization') and near+cost()<=limit(name) and m['stats']['far_triangles']<=20000);m['budgets']['near_cap_triangles']=limit(name);m['budgets']['exception']=limit(name)>1500000;write_json(folder/'manifest.json',m,True);print(name,dumps(result),flush=True);return result

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--kit',action='store_true');p.add_argument('--tile',action='append');a=p.parse_args()
    if a.kit:add_kit()
    for name in a.tile or []:finalize(name)

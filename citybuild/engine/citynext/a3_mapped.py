"""Independent mapped-stair grade repair with supported, open-space switchbacks."""
import math,copy,collections,time
import numpy as np
import shapely
from shapely.geometry import LineString,Polygon,Point,box,shape
from common import *
from mesh import Mesh

def unsuitable(r):return r['type']=='mapped_stairs' and (r['riser_m']>.175001 or r['riser_m']<=0 or r['tread_m']<.20 or (r['risers']>12 and r['landings']<1))

def layout(r,entry,blocked,allowed):
    line=r['line'];p=np.asarray(line.coords);start,end=p[0],p[-1]
    # Metadata stores the ascending endpoints; orient from the source z samples.
    if r['ascending_reversed']:line=LineString(list(line.coords)[::-1]);start,end=end,start
    d=(end-start)/np.linalg.norm(end-start);n=np.array([-d[1],d[0]]);count=entry['risers'];flights=math.ceil(count/12);steps=[count//flights+(i<count%flights) for i in range(flights)];width=entry['width_m'];half=width*.5;trim=half+.12
    for amplitude in np.arange(0,8.001,.20):
      for side in [1,-1]:
        nodes=np.array([np.asarray(line.interpolate(line.length*i/flights).coords[0])+n*(side*amplitude*(-1 if i%2==0 else 1) if 0<i<flights else 0) for i in range(flights+1)]);segments=[];platforms=[];ok=True
        for i,(a,b) in enumerate(zip(nodes,nodes[1:])):
            direction=(b-a)/np.linalg.norm(b-a);aa=a+direction*(trim if i else 0);bb=b-direction*(trim if i<flights-1 else 0);length=np.linalg.norm(bb-aa)
            if np.dot(bb-aa,direction)<=0 or length/steps[i]<.20:ok=False;break
            normal=np.array([-direction[1],direction[0]])*half;pg=Polygon([aa-normal,bb-normal,bb+normal,aa+normal]);segments.append({'a':aa,'b':bb,'steps':steps[i],'tread_m':length/steps[i],'poly':pg})
        if not ok:continue
        for i in range(1,flights):
            a=segments[i-1];b=segments[i];pts=[]
            for segment,point in [(a,a['b']),(b,b['a'])]:
                direction=(segment['b']-segment['a'])/np.linalg.norm(segment['b']-segment['a']);normal=np.array([-direction[1],direction[0]])*half;pts.extend([point-normal,point+normal])
            platforms.append(shapely.union_all([Polygon(pts).convex_hull,Point(nodes[i]).buffer(half,quad_segs=1)]).convex_hull)
        area=shapely.union_all([s['poly'] for s in segments]+platforms)
        if any(segments[i]['poly'].intersection(segments[j]['poly']).area>.001 for i in range(len(segments)) for j in range(i+2,len(segments))):continue
        if not allowed.covers(area) or area.intersection(blocked).area>.001:continue
        return {'segments':segments,'platforms':platforms,'area':area,'width_m':width,'amplitude_m':float(amplitude),'nodes':nodes,'steps':steps,'landing_length_m':2*trim}
    raise ValueError('No open-space stair switchback fits '+entry['id'])

def inputs(name,root=NEXT):
    from a2_streets import GradedRoads
    from a3_landmarks import Cuts
    from height import Height
    folder=root/name;m=read_json(folder/'manifest.json');data=read_json(DATA/'Tiles'/(name+'.json.gz'));cuts=Cuts(box(*m['bounds_enu_m']));layers,_=cuts.filter_layers(data['layers']);roads=GradedRoads(layers.get('roads',[]),Height(),layers.get('landmarks',[]),layers.get('controls',[]));roads.set_buildings(layers);allowed=box(*m['bounds_enu_m']).difference(cuts.area).difference(box(-750,-750,750,750));buildings=shapely.union_all([shape(f['geometry']).buffer(.12) for f in layers.get('buildings',[])]);return folder,m,roads,allowed,buildings

def plans(name):
    folder,m,roads,allowed,buildings=inputs(name);by_id={r['id']:r for r in roads.roads};result=[]
    for e in read_json(folder/'engineering.json.gz'):
        if not unsuitable(e):continue
        r=by_id[e['id']];r['ascending_reversed']=float(roads.z(*r['line'].coords[0]))>float(roads.z(*r['line'].coords[-1]));ends=shapely.union_all([Point(r['line'].coords[i]).buffer(2) for i in [0,-1]]);blocked=buildings.union(roads.surface.difference(ends));plan=layout(r,e,blocked,allowed);result.append({'id':e['id'],'amplitude_m':plan['amplitude_m'],'area_m2':plan['area'].area,'treads_m':[s['tread_m'] for s in plan['segments']],'steps':plan['steps'],'width_m':plan['width_m']})
    return result

# Receipts of earlier editions stand while they left no unsuitable stair; a tile they left one on is finished again.
# f7f3...: the script before stairs owned by a landmark cut were skipped (4 Dec 2026); that change alters no tile
# finalized before it (checked over all 15 such tiles; only ep003_np009, rebuilt for Telegraph Hill, had such a stair).
# 6115...: the script before a cut that only grazes a stair left it to this pass (11 Dec 2026).
EARLIER=['881e7348072cbdb2d787f41e6bbee44d7faf781eb493629e84664e09af4858fb','f7f3a93854e244f7ec906b75c4c8edf01c580b9ead2fae790455113e3bf0c7f4','6115d5d2ad9967f6f079a9eef8596f3344675766f6f5260715d39c0c2281bc2f']
def current(m,folder):
    old=m.get('stair_finalization')
    if not old:return not any(unsuitable(e) for e in read_json(folder/'engineering.json.gz'))
    paint=m.get('paint_finalization',{})
    def matches(f,h):return m['payload_sha256'].get(f)==h or (f=='markings.glb.gz' and paint.get('input_sha256')==h and paint.get('output_sha256')==m['payload_sha256'].get(f) and paint.get('transport_sha256')==m['payload_sha256'].get('transport.glb.gz'))
    if not all(matches(f,h) for f,h in old['output_sha256'].items()):return False
    return old['script_sha256']==sha(Path(__file__)) or (old['script_sha256'] in EARLIER and not any(unsuitable(e) for e in read_json(folder/'engineering.json.gz')))

def original_mesh(r,e,roads,m,sloping=False):
    mesh=Mesh('original-stairs',clip=m['bounds_enu_m'],origin=m['origin_enu_m'],protect=True);line=r['line'];line=LineString(list(line.coords)[::-1]) if r['ascending_reversed'] else line;count=e['risers'];rise=e['top_m']-e['bottom_m'];station=0.;segments=[]
    for k in range(count):
        if k>0 and k%12==0:segments.append((station,station+e['landing_m'],e['bottom_m']+k*rise/count,True));station+=e['landing_m']
        segments.append((station,station+e['tread_m'],e['bottom_m']+(k+1)*rise/count,False));station+=e['tread_m']
    for s0,s1,z,landing in segments:
        a=np.asarray(line.interpolate(s0).coords[0]);b=np.asarray(line.interpolate(min(line.length,s1)).coords[0]);d=(b-a)/max(np.linalg.norm(b-a),1e-8);n=np.array([-d[1],d[0]])*e['width_m']*.49;pg=Polygon([a-n,b-n,b+n,a+n]);bottom=min(z-rise/count-.04,float(roads.z(*a))-.1,float(roads.z(*b))-.1);mesh.prism(pg,bottom,z,'stone')
        for side in [-1,1]:
            aa=a+n*side;bb=b+n*side;start_z=z-rise/count if sloping and not landing else z;mesh.bar([*aa,start_z+.90],[*bb,z+.90],.022,'metal',6)
            if landing or int(s0/max(.1,e['tread_m']))%3==0:mesh.bar([*aa,start_z],[*aa,start_z+.9],.018,'metal',4)
            if sloping and s1>=line.length-.001:mesh.bar([*bb,z],[*bb,z+.9],.018,'metal',4)
    return mesh

def constructed(plan,e,roads,m,surface=None):
    mesh=Mesh('switchback-stairs',clip=m['bounds_enu_m'],origin=m['origin_enu_m'],protect=True);height=e['bottom_m'];riser=e['riser_m'];route=[]
    for index,segment in enumerate(plan['segments']):
        a,b=segment['a'],segment['b'];d=(b-a)/np.linalg.norm(b-a);n=np.array([-d[1],d[0]])*plan['width_m']*.5;count=segment['steps'];route.append([*a,height])
        for k in range(count):
            aa=a+(b-a)*k/count;bb=a+(b-a)*(k+1)/count;z=height+(k+1)*riser;pg=Polygon([aa-n,bb-n,bb+n,aa+n]);bottom=min(z-riser-.04,float(roads.z(*aa))-.1,float(roads.z(*bb))-.1);mesh.prism(pg,bottom,z-.09 if surface=='wood' else z,'stone')
            if surface=='wood':mesh.prism(pg,z-.09,z,'wood')
            route.append([*((aa+bb)/2),z])
            for side in [-1,1]:
                p=aa+n*side;q=bb+n*side;mesh.bar([*p,z-riser+.9],[*q,z+.9],.022,'metal',6)
                if k%3==0:mesh.bar([*p,z],[*p,z-riser+.9],.018,'metal',4)
                if k==count-1:mesh.bar([*q,z],[*q,z+.9],.018,'metal',4)
        height+=count*riser;route.append([*b,height])
        if index<len(plan['platforms']):
            pg=plan['platforms'][index];ground=min(float(roads.z(x,y)) for x,y in pg.exterior.coords);mesh.prism(pg,min(height-.16,ground-.1),height-.09 if surface=='wood' else height,'stone')
            if surface=='wood':mesh.prism(pg,height-.09,height,'wood')
            route.append([*plan['nodes'][index+1],height])
            # A railing follows the landing perimeter except where a flight
            # attaches; the two full-width access openings stay unobstructed.
            openings=[segment['b'],plan['segments'][index+1]['a']];ring=list(pg.exterior.coords)
            for p,q in zip(ring,ring[1:]):
                mid=(np.asarray(p)+np.asarray(q))/2
                if min(np.linalg.norm(mid-o) for o in openings)<plan['width_m']*.65:continue
                mesh.bar([*p,height+.9],[*q,height+.9],.022,'metal',6);mesh.bar([*p,height],[*p,height+.9],.018,'metal',4)
    return mesh,route

def retaining_mesh(e,m):
    mesh=Mesh('original-retaining',clip=m['bounds_enu_m'],origin=m['origin_enu_m'],protect=True);a=e['a_enu_m'];b=e['b_enu_m'];ta=e['top_a_m'];tb=e['top_b_m']
    mesh.quad([(*b[:2],b[2]-.05),(*a[:2],a[2]-.05),(*a[:2],ta),(*b[:2],tb)],'stone');mesh.bar([*a[:2],ta+.04],[*b[:2],tb+.04],.08,'stone',4)
    return mesh

def landmark_area(m):
    from a3_landmarks import Cuts
    return Cuts(box(*m['bounds_enu_m'])).area
def landmark_owned(r,area):
    # A mapped stair a landmark's cut covers is the landmark's: its package carries the steps (Telegraph Hill's Filbert
    # and Greenwich steps, N8). A cut that only grazes a stair (a landmark building beside it: East Bay ep029_np012, 0.2 of
    # its 17.4 m2) leaves it to this pass, which finds its faces trimmed as a3_landmarks trimmed them (original_faces).
    return not area.is_empty and r['poly'].intersection(area).area>r['poly'].area*.5

def original_faces(r,e,roads,m,area,sloping=False):
    from a3_landmarks import trim_mesh
    mesh=original_mesh(r,e,roads,m,sloping)
    if not area.is_empty and r['poly'].intersects(area):trim_mesh(mesh,area)
    return mesh

def remove_faces(mesh,old,strict=True):
    from a3_entries import face_key
    removed=0
    for material,parts in old.parts.items():
        needed=collections.Counter(face_key(t) for t in np.concatenate(parts).reshape(-1,3,10));kept=[]
        for t in np.concatenate(mesh.parts[material]).reshape(-1,3,10):
            k=face_key(t)
            if needed[k]:needed[k]-=1;removed+=1
            else:kept.append(t)
        if strict and sum(needed.values()):raise ValueError('Unmatched original '+material+' triangles: '+str(sum(needed.values())))
        mesh.parts[material]=[np.asarray(kept).reshape(-1,10)]
    return removed

def finalize(name,root=NEXT):
    from a3_entries import load_mesh,face_key
    from a3_landmarks import trim_mesh
    from a2_architecture import register_palette
    start=time.time();folder=root/name;m=read_json(folder/'manifest.json')
    if current(m,folder):return m.get('stair_finalization')
    old=m.get('stair_finalization');key=m.get('adaptive_finalization',{}).get('source_cache_key',m['cache']['key']);cache=root/'.cache/mapped'/name/key;cache.mkdir(parents=True,exist_ok=True);files=['transport.glb.gz','terrain.glb.gz','engineering.json.gz','roads.json.gz','instances.json.gz']+(['markings.glb.gz'] if 'markings' in m['near_roles'] else []);source={}
    for file in files:
        painted=old and file=='markings.glb.gz' and m.get('paint_finalization',{}).get('input_sha256')==old['output_sha256'].get(file)
        if old and (m['payload_sha256'][file]==old['output_sha256'].get(file) or painted):source[file]=cache/file
        else:(cache/file).write_bytes((folder/file).read_bytes());source[file]=cache/file
    folder,m,roads,allowed,buildings=inputs(name,root);from a3_landmarks import Cuts;cuts=Cuts(box(*m['bounds_enu_m']));owned=cuts.area;register_palette();mesh=load_mesh(source['transport.glb.gz'],m);terrain=load_mesh(source['terrain.glb.gz'],m);entries=read_json(source['engineering.json.gz']);graph=read_json(source['roads.json.gz']);props=read_json(source['instances.json.gz']);by_id={r['id']:r for r in roads.roads};repairs=[];areas=[];oldareas=[]
    for i,e in enumerate(entries):
        if not unsuitable(e):continue
        if landmark_owned(by_id[e['id']],owned):continue   # the landmark rebuilt it; its cut already trimmed the original
        r=by_id[e['id']];r['ascending_reversed']=float(roads.z(*r['line'].coords[0]))>float(roads.z(*r['line'].coords[-1]));ends=shapely.union_all([Point(r['line'].coords[j]).buffer(2) for j in [0,-1]]);blocked=buildings.union(roads.surface.difference(ends));plan=None
        for width in ([e['width_m']] if r['tags'].get('width') else list(dict.fromkeys([e['width_m'],1.5,1.2]))):
            try:plan=layout(r,dict(e,width_m=width),blocked,allowed);break
            except ValueError:pass
        if plan is None:
            from a4_fallbacks import close_stair,omission
            removed=remove_faces(mesh,original_faces(r,e,roads,m,owned));closed=close_stair(graph,e['id']);entries[i]=dict(e,type='closed_stairs',runtime_traversal_allowed=False);oldareas.append(r['poly'])
            rails=Mesh('closing-rails',origin=m['origin_enu_m'])
            for point in [r['line'].coords[0],r['line'].coords[-1]]:
                c=np.asarray(point);direction=np.asarray(r['line'].coords[-1])-np.asarray(r['line'].coords[0]);direction/=np.linalg.norm(direction);side=np.array([-direction[1],direction[0]])*e['width_m']*.5;z=float(roads.z(*c))
                rails.bar([*(c-side),z+.9],[*(c+side),z+.9],.025,'metal',4)
                for q in [c-side,c+side]:rails.bar([*q,z],[*q,z+.9],.025,'metal',4)
            if not owned.is_empty and r['poly'].intersects(owned):trim_mesh(rails,owned)   # a grazing landmark keeps its ground
            for material,parts in rails.parts.items():mesh.parts[material].extend(parts)
            omission(m,name,'mapped_stair',e['id'],'No supported stair layout','closed stair',{'closed_graph_ids':closed,'removed_triangles':removed});repairs.append({'before':e,'after':entries[i],'removed_triangles':removed});continue
        oldmesh=original_faces(r,e,roads,m,owned);removed=remove_faces(mesh,oldmesh);walls_removed=0
        # Remove whole superseded wall segments and their caps. Clipping the
        # whole transport mesh here amputated adjoining valid stair rails.
        envelope=plan['area'].union(r['poly']).buffer(.20)
        for wall in entries:
            if wall['type']!='retaining_wall' or wall.get('a3_replaced'):continue
            if LineString([wall['a_enu_m'][:2],wall['b_enu_m'][:2]]).intersects(envelope):
                removed+=remove_faces(mesh,retaining_mesh(wall,m));wall['a3_replaced']=True;walls_removed+=1
        new,route=constructed(plan,e,roads,m,r['tags'].get('surface'))
        for material,parts in new.parts.items():mesh.parts[material].extend(parts)
        areas.append(plan['area']);oldareas.append(r['poly']);updated=dict(e,tread_m=min(s['tread_m'] for s in plan['segments']),landings=len(plan['platforms']),landing_m=plan['landing_length_m'],width_m=plan['width_m'],a3_switchback=True,source_width_was_default=not bool(r['tags'].get('width')));entries[i]=updated
        for g in graph['roads']:
            if g['id']==e['id'] or g['id'].startswith(e['id']+'/clip/'):
                points=route[::-1] if r['ascending_reversed'] else route;g['points_enu_m']=points;g['length_m']=float(np.linalg.norm(np.diff(np.asarray(points)[:,:2],axis=0),axis=1).sum());g['geometry_review_reason']='A3 dimensioned stair switchback, source endpoints retained; runtime traversal unverified';g['a3_switchback']=True;g['width_m']=plan['width_m'];g['a3_surface_material']='wood' if r['tags'].get('surface')=='wood' else 'stone'
                if plan['width_m']!=e['width_m']:g['width_source']='A3 open-space stair fit; source width absent'
        repairs.append({'before':e,'after':updated,'amplitude_m':plan['amplitude_m'],'footprint_m2':plan['area'].area,'removed_triangles':removed,'retaining_segments_removed':walls_removed,'flight_treads_m':[s['tread_m'] for s in plan['segments']]})
    area=shapely.union_all(areas);adjoining=[]
    for e in entries:
        if e['type']!='mapped_stairs' or e.get('a3_switchback'):continue
        r=by_id[e['id']]
        if not r['poly'].intersects(area) or landmark_owned(r,owned):continue
        r['ascending_reversed']=float(roads.z(*r['line'].coords[0]))>float(roads.z(*r['line'].coords[-1]));remove_faces(mesh,original_faces(r,e,roads,m,owned));replacement=original_faces(r,e,roads,m,owned,True)
        for material,parts in replacement.parts.items():mesh.parts[material].extend(parts)
        adjoining.append(e['id'])
    # Superseded scoring and curb fragments must not cross the new treads.
    detail=Mesh('stair-detail',origin=m['origin_enu_m'])
    for material in list(mesh.parts):
        if material not in ['stone','metal','wood']:detail.parts[material]=mesh.parts.pop(material)
    trim_mesh(detail,area)
    for material,parts in detail.parts.items():mesh.parts[material].extend(parts)
    trim_mesh(terrain,area);fill=shapely.union_all(oldareas).difference(area).difference(cuts.terrain)
    if not fill.is_empty:
        xmin,ymin,xmax,ymax=fill.bounds
        for x in np.arange(math.floor(xmin/2)*2,xmax,2):
          for y in np.arange(math.floor(ymin/2)*2,ymax,2):terrain.surface(fill.intersection(box(x,y,x+2,y+2)),roads.z,'lawn')
    kept=[p for p in props if not area.intersects(Point(p['position_enu_m'][:2]).buffer(p.get('support_radius_m',.25)))];delta=0
    for role,value in [('transport',mesh),('terrain',terrain)]:
        stats=value.write(folder/(role+'.glb.gz'));delta+=stats['triangles']-m['stats']['meshes'][role]['triangles'];m['stats']['meshes'][role]=stats
    if 'markings.glb.gz' in source:
        markings=load_mesh(source['markings.glb.gz'],m);trim_mesh(markings,area.union(shapely.union_all(oldareas)));stats=markings.write(folder/'markings.glb.gz');delta+=stats['triangles']-m['stats']['meshes']['markings']['triangles'];m['stats']['meshes']['markings']=stats;m['marking_projection']['output_sha256']=sha(folder/'markings.glb.gz')
    write_json(folder/'engineering.json.gz',[e for e in entries if not e.get('a3_replaced')]);write_json(folder/'roads.json.gz',graph);write_json(folder/'instances.json.gz',kept);mask='stair-cuts.geojson';write_json(folder/mask,{'type':'FeatureCollection','features':[{'type':'Feature','properties':{'policy':'Apply footprint to terrain collision, then use delivered stair mesh collision; original source height grid retained.'},'geometry':shapely.geometry.mapping(area)}]},True)
    if mask not in m['files']:m['files'].append(mask)
    m['stats']['near_triangles']+=delta;m['stats']['near_with_kit_triangles']+=delta;m['stats']['instances']=dict(collections.Counter(p['asset'] for p in kept));m['graph_finalization']['output_sha256']=sha(folder/'roads.json.gz');m['payload_sha256'].update({f:sha(folder/f) for f in files+[mask]});result={'script_sha256':sha(Path(__file__)),'source_cache_key':key,'output_sha256':{f:sha(folder/f) for f in files+[mask]},'repairs':repairs,'adjoining_continuous_rails':adjoining,'props_removed':len(props)-len(kept),'triangle_delta':delta,'seconds':round(time.time()-start,3)};m['stair_finalization']=result;write_json(folder/'manifest.json',m,True);print(name,'STAIRS',dumps(result),flush=True);return result

if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('--tile',action='append');p.add_argument('--plan',action='store_true');a=p.parse_args()
    for n in a.tile:print(n,dumps(plans(n)),flush=True) if a.plan else finalize(n)

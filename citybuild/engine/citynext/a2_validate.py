"""Fail-closed checks of exported A2 geometry, full kit cost and ground engineering."""
import argparse,collections,time,math
import numpy as np
import shapely
from shapely.geometry import shape,Point,box,Polygon
from shapely.ops import unary_union
from common import *
from validate import glb
from a2_generate import TRIALS,Surface,digest,safe_root
from a2_streets import GradedRoads
from height import Height
from validate_paint import check as check_paint

def binary(path,origin=None):
    doc,arr=glb(path);triangles=bad=opposed=uv=protected=0
    for mesh in doc['meshes']:
      for prim in mesh['primitives']:
        p=arr(prim['attributes']['POSITION']).astype(float);n=arr(prim['attributes']['NORMAL']).astype(float);ix=arr(prim['indices']).ravel().reshape(-1,3);v=p[ix];cross=np.cross(v[:,1]-v[:,0],v[:,2]-v[:,0]);triangles+=len(ix);bad+=int((np.linalg.norm(cross,axis=1)<1e-8).sum());opposed+=int(((cross*n[ix[:,0]]).sum(axis=1)<-1e-8).sum())
        for key in ['TEXCOORD_0','TEXCOORD_1']:
            uv+=int(key not in prim['attributes'] or not np.isfinite(arr(prim['attributes'][key])).all())
        if origin is not None:
            c=v.mean(axis=1);x=c[:,0]+origin[0];y=origin[1]-c[:,2];protected+=int(((abs(x)<PROT-1e-5)&(abs(y)<PROT-1e-5)).sum())
    return {'triangles':triangles,'degenerate':bad,'opposed_normals':opposed,'invalid_uv':uv,'protected_centroids':protected}

def enclosed_tower_shaft(a,by_id,architectures):
    # A2's unconditional upper-window requirement predates hidden-facade
    # culling. Exempt only an entire shaft enclosed by actual taller solids,
    # including a 25 cm outward clearance; exposure metadata alone is not proof.
    g=shape(by_id[a['id']]['geometry']).simplify(.16,preserve_topology=True);shaft=g.buffer(-min(1.6,math.sqrt(g.area)*.035),join_style=2)
    if shaft.is_empty:return False
    low=a['base_m']+min(12.,a['height_m']*.2);high=a['base_m']+a['height_m']+.15
    cover=unary_union([shape(by_id[o['id']]['geometry']).simplify(.16,preserve_topology=True) for o in architectures if o['id']!=a['id'] and o['id'] in by_id and o['base_m']<=low and o['base_m']+o['height_m']>=high])
    return cover.covers(shaft.buffer(.25))

def window_reach(records,ident):
    # How high a building's windows reach, None without one. A window counts at the middle of its storey cell (kit cells
    # stand 3.2 m tall at scale 1), not at the floor it stands on: on a two-storey building whose upper storey is the
    # taller one (lidar levels), the upper floor lies below half the height though its windows rise well above it.
    return max((p['position_enu_m'][2]+1.6*p.get('scale',r.get('scale',(1,1,1)))[2] for r in records if r['id'].startswith(ident+'/') and 'window' in r['asset'] for p in r.get('source_openings',[r])),default=None)

def glazing(path,origin):
    # Glass baked into the architecture mesh: Assemblies.put bakes a part whose box crosses a landmark cut or the tile edge
    # (East Bay ep027_np009: every window of a tower level beside a cut). Each pane's middle height, at its centre.
    doc,arr=glb(path);out=[]
    for mesh in doc['meshes']:
      for prim in mesh['primitives']:
        if doc['materials'][prim['material']]['name']!='glass':continue
        p=arr(prim['attributes']['POSITION']).astype(float)[arr(prim['indices']).ravel().reshape(-1,3)];c=p.mean(axis=1)
        out.append(np.column_stack([c[:,0]+origin[0],origin[1]-c[:,2],(p[:,:,1].min(axis=1)+p[:,:,1].max(axis=1))/2+origin[2]]))
    return np.concatenate(out) if out else np.zeros((0,3))

def glazing_reach(panes,footprint):
    # The building's panes stand inside its footprint (glass sits back in its reveal), on its walls or a set-back level's.
    if not len(panes):return None
    inside=shapely.contains_xy(footprint.buffer(.05),panes[:,0],panes[:,1])
    return float(panes[inside,2].max()) if inside.any() else None

def validate(root,names,report_prefix=None):
    root=safe_root(root);start=time.time();kit=read_json(NEXT/'Kit/catalogue.json');parts={};failures=[];results=[]
    for key,asset in kit['assets'].items():
        stats=[binary(NEXT/'Kit'/lod['file']) for lod in asset['lods']];parts[key]=stats
        for lod,s in enumerate(stats):
            if asset['lods'][lod].get('sha256')!=sha(NEXT/'Kit'/asset['lods'][lod]['file']):failures.append(f'kit {key} LOD{lod}: checksum mismatch')
            if any(s[k] for k in ['degenerate','opposed_normals','invalid_uv']):failures.append(f'kit {key} LOD{lod}: invalid geometry')
            if s['triangles']!=asset['lods'][lod]['triangles']:failures.append(f'kit {key}: stale triangle count')
        if stats[2]['triangles']>stats[0]['triangles']:failures.append(key+': LOD2 larger than LOD0')
    for name in names:
        folder=root/name;m=read_json(folder/'manifest.json');data=read_json(DATA/'Tiles'/(name+'.json.gz'));layers=data['layers'];meshes={r:binary(folder/(r+'.glb.gz'),m['origin_enu_m']) for r in m['near_roles']+(['far'] if m.get('far') else [])}
        from a3_cache import current
        from a3_landmarks import Cuts
        layers,_=Cuts(box(*data['bounds_m'])).filter_layers(layers)
        if not current(name,root):failures.append(name+': stale cache or payload')
        parking_pass=m.get('parking_finalization',{})
        from a3_parking import valid_receipt,Occupied
        if not valid_receipt(m,folder/'parking-slots.json.gz'):failures.append(name+': missing/stale parking finalization')
        for f,h in m['payload_sha256'].items():
            if sha(folder/f)!=h:failures.append(name+': changed payload '+f)
        for role,s in meshes.items():
            if any(s[k] for k in ['degenerate','opposed_normals','invalid_uv','protected_centroids']):failures.append(name+'/'+role+': invalid geometry')
        records=read_json(folder/'kit-instances.json.gz');cost=sum(parts[r['asset']][0]['triangles'] for r in records);near=sum(s['triangles'] for r,s in meshes.items() if r!='far')+cost;far=meshes.get('far',{}).get('triangles',0)
        from a3_budget import limit
        if near>limit(name):failures.append(f'{name}: near budget {near} > {limit(name)} including LOD0 kit instances')
        if far>20000:failures.append(f'{name}: far budget {far} > 20000')
        roads=GradedRoads(layers.get('roads',[]),Height(),layers.get('landmarks',[]),layers.get('controls',[]));roads.set_buildings(layers);footprints=unary_union([shape(f['geometry']) for f in layers.get('buildings',[])]);props=read_json(folder/'instances.json.gz');road_props=driveway_props=0
        for r in props:
            if r['asset']=='car':failures.append(name+': legacy car instance retained');continue
            if 'park planting' in r['source']:continue
            p=Point(r['position_enu_m'][:2]);radius=r.get('support_radius_m',.25)
            road_props+=int(roads.surface.intersects(p.buffer(radius)));driveway_props+=int(roads.apron_area.distance(p)<radius+.3)
        if road_props:failures.append(f'{name}: {road_props} support footprints in carriageway')
        if driveway_props:failures.append(f'{name}: {driveway_props} props block driveways')
        surface=Surface(folder/'transport.glb.gz',m['origin_enu_m']);slots=read_json(folder/'parking-slots.json.gz');contact_error=0.;slot_failures=0
        occupied=Occupied()
        for r in slots:
            contacts=np.array(r['wheel_contacts_enu_m']);z=surface(contacts[:,:2]);err=np.max(abs(contacts[:,2]-z));contact_error=max(contact_error,float(err));slot_failures+=int(not np.isfinite(z).all() or err>.0001)
            if not roads.surface.covers(Polygon(contacts[[0,2,3,1],:2])):slot_failures+=1
            center=np.array(r['position_enu_m'][:2]);angle=math.radians(r['yaw_degrees_enu']);d=np.array([math.cos(angle),math.sin(angle)]);n=np.array([-d[1],d[0]]);outline=Polygon([center+d*u+n*v for u,v in [(-2.7,-1),(2.7,-1),(2.7,1),(-2.7,1)]])
            curb_distance=roads.surface.boundary.distance(Point(center))
            if not .8<=curb_distance<=1.8 or not roads.surface.covers(outline) or occupied.intersects(outline):slot_failures+=1
            occupied.add(outline)
            if roads.apron_area.distance(outline)<.8-1e-6 or (roads.jtree is not None and roads.jtree.query(center)[0]<14-1e-6) or any(np.linalg.norm(center-q)<14-1e-6 for q in roads.crossing_positions):slot_failures+=1
            if any(outline.distance(Point(p['position_enu_m'][:2]))<3-1e-6 for p in props if p['asset']=='hydrant'):slot_failures+=1
        if slot_failures:failures.append(f'{name}: {slot_failures} parking wheel-contact/containment failures')
        engineering=read_json(folder/'engineering.json.gz');stairs=[r for r in engineering if r['type']=='mapped_stairs'];walls=[r for r in engineering if r['type']=='retaining_wall'];entries=read_json(folder/'entries.json.gz');foundations=read_json(folder/'foundations.json.gz')
        bad_stairs=sum(r['riser_m']>.175001 or r['riser_m']<=0 or r['tread_m']<.20 or (r['risers']>12 and r['landings']<1) for r in stairs)
        bad_entries=sum(r['rise_m']/r['steps']>.175001 or r['tread_m']<.20 for r in entries)
        if bad_stairs:failures.append(f'{name}: {bad_stairs} unsuitable mapped stair flights')
        if bad_entries:failures.append(f'{name}: {bad_entries} unsuitable entry stairs')
        if any(r['top_m']<max(r['a_enu_m'][2],r['b_enu_m'][2]) for r in foundations):failures.append(name+': inverted foundation')
        paint=check_paint(name,root)
        if not paint.get('passed',paint.get('empty',False)):failures.append(name+': projected paint failed')
        architectures=read_json(folder/'architecture.json.gz');by_id={f['id']:f for f in layers.get('buildings',[])};arch=[a for a in architectures if 'scheme' in a];geoms=[shape(by_id[a['id']]['geometry']) for a in arch];tree=shapely.STRtree(geoms);repeat=0
        core=box(*data['bounds_m']).difference(protected_box());tower_shafts=0;enclosed_shafts=[];baked=None
        for a in arch:
            if not a.get('setbacks_source') or not core.covers(shape(by_id[a['id']]['geometry']).buffer(1.5)):continue
            reach=window_reach(records,a['id'])
            if reach is None or reach<a['base_m']+a['height_m']*.5:
                if baked is None:baked=glazing(folder/'architecture.glb.gz',m['origin_enu_m'])
                reach=max([z for z in [reach,glazing_reach(baked,shape(by_id[a['id']]['geometry']))] if z is not None],default=None)
            if reach is None or reach<a['base_m']+a['height_m']*.5:
                if enclosed_tower_shaft(a,by_id,arch):enclosed_shafts.append(a['id'])
                else:failures.append(name+': blank upper tower shaft '+a['id'])
            tower_shafts+=1
        for k,g in enumerate(geoms):
            for j in tree.query(g,predicate='dwithin',distance=8):
                if j<=k or g.intersection(geoms[j]).area>=.1:continue
                repeat+=int(arch[k]['archetype']==arch[j]['archetype'] and arch[k]['scheme']==arch[j]['scheme'])
        if repeat:failures.append(f'{name}: {repeat} adjacent style/colour repeats')
        result={'tile':name,'near_with_lod0_kit':near,'kit_instances':len(records),'kit_triangles':cost,'far_triangles':far,'payload_bytes':sum((folder/f).stat().st_size for f in m['files']),'generation_seconds':m['stats']['seconds_with_finishing'],'styles':m['stats']['styles'],'schemes':m['stats']['schemes'],'parts_used':len(m['stats']['kit_parts']),'adjacent_style_colour_repeats':repeat,'carriageway_props':road_props,'driveway_props':driveway_props,'parking_slots':len(slots),'wheel_contact_max_error_m':contact_error,'mapped_stair_flights':len(stairs),'mapped_risers':sum(r['risers'] for r in stairs),'retaining_wall_segments':len(walls),'foundation_segments':len(foundations),'entry_stairs':len(entries),'bad_stairs':bad_stairs,'bad_entries':bad_entries,'fully_enclosed_tower_shafts':enclosed_shafts,'paint':paint,'meshes':meshes};results.append(result);print(name,'near',near,'far',far,'stairs',len(stairs),'walls',len(walls),flush=True)
    from validate_legacy_mesh import validate as legacy_validate
    legacy=legacy_validate(names,root,Path(str(report_prefix)+'.legacy.json') if report_prefix else DATA/'a2-validation-legacy.json');failures.extend('legacy '+f for f in legacy['failures']);snapshot=read_json(DATA/'a2-protected-source-snapshot.json')['files'] if (DATA/'a2-protected-source-snapshot.json').exists() else {};changed=[f for f,h in snapshot.items() if not (ROOT/f).exists() or sha(ROOT/f)!=h];failures.extend('protected source changed: '+f for f in changed)
    total_buildings=sum(read_json(root/r['tile']/'manifest.json')['stats']['building_count'] for r in results);per_building=sum(r['payload_bytes'] for r in results)/max(1,total_buildings);estimated=per_building*read_json(DATA/'index.json')['counts']['buildings']+sum(p.stat().st_size for p in (NEXT/'Kit').glob('*') if p.is_file());report={'tiles':results,'kit_parts':len(parts),'kit_lod_meshes':len(parts)*3,'failures':failures,'seconds':round(time.time()-start,3),'legacy_seam':legacy,'protected_source_files_checked':len(snapshot),'whole_city_bytes_by_building_density':round(estimated),'whole_city_bytes_upper_1_5':round(estimated*1.5),'external_library_triangles':'Separate dependency. Counts above include every facade-kit instance at LOD0, not external vehicle/tree/furniture triangles.'};write_json(Path(str(report_prefix)+'.a2.json') if report_prefix else DATA/'a2-validation.json',report,True);print(dumps({'failures':failures,'whole_city_GB':estimated/1e9,'seconds':report['seconds']},True));return report
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--tile',action='append');p.add_argument('--output-root',type=Path,default=NEXT);a=p.parse_args();raise SystemExit(bool(validate(a.output_root,a.tile or TRIALS)['failures']))

"""Evidence-producing checks on real source data and delivered binary geometry."""
import argparse,collections,math,struct,time,xml.etree.ElementTree as ET
import numpy as np
import shapely
from shapely.geometry import shape,Point,LineString,box
from shapely.strtree import STRtree
from common import *
from height import Height
POINTS=[(p['name'],p['lat'],p['lon']) for p in CONFIG.get('sources',{}).get('elevation',{}).get('check_points',[])]
from mesh import Mesh

def glb(path):
    raw=path.read_bytes()
    if path.suffix=='.gz':raw=gzip.decompress(raw)
    magic,version,total=struct.unpack_from('<III',raw);assert magic==0x46546c67 and version==2 and total==len(raw)
    n,typ=struct.unpack_from('<II',raw,12);doc=json.loads(raw[20:20+n]);bn,bt=struct.unpack_from('<II',raw,20+n);binary=raw[28+n:28+n+bn]
    def arr(index):
        a=doc['accessors'][index];v=doc['bufferViews'][a['bufferView']];types={5126:'<f4',5125:'<u4',5123:'<u2',5121:'u1'};dims={'VEC2':2,'VEC3':3,'VEC4':4,'SCALAR':1};dtype=np.dtype(types[a['componentType']]);dim=dims[a['type']];offset=v.get('byteOffset',0)+a.get('byteOffset',0);stride=v.get('byteStride',dim*dtype.itemsize)
        return np.ndarray((a['count'],dim),dtype=dtype,buffer=binary,offset=offset,strides=(stride,dtype.itemsize))
    return doc,arr

def data_validation():
    from reduce import civic_rows,project
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    index=read_json(DATA/'index.json');h=Height();grid=h.grid;land=shape(read_json(DATA/'coverage.geojson')['features'][0]['geometry']);checks=[]
    for name,lat,lon in POINTS:
        record=read_json(RAW/'checks'/(name+'.json'));x,y=xy(lon,lat);sample=float(h.raw(x,y))+DATUM;point=float(record['value']);checks.append({'name':name,'latitude':lat,'longitude':lon,'raster_m_navd88':sample,'epqs_m_navd88':point,'difference_m':sample-point,'resolution_m':record.get('resolution'),'acquisition':record.get('attributes',{}).get('AcquisitionDate')})
    diffs=np.array([r['difference_m'] for r in checks]);failures=[];coverage=collections.Counter();per_layer=collections.Counter();duplicates={};tiled={};edge_diffs=[]
    for name in ['buildings','landuse','assessor','trees','routes','stops']:
        rows=list(civic_rows(name));key={'buildings':'sf16_bldgid','landuse':'mapblklot','assessor':'parcel_number','trees':'treeid','routes':'objectid','stops':'objectid'}[name];ids=[r.get(key) for r in rows];duplicates[name]={'rows':len(rows),'duplicate_keys':len(ids)-len(set(ids)),'missing_keys':ids.count(None)}
    for t in index['tiles']:
        name=t['id'];x0,y0,x1,y1=t['bounds_m'];i0=int((x0-BOUNDS[0])//2);j0=int((y0-BOUNDS[1])//2);a=np.asarray(grid[j0:j0+251,i0:i0+251]);xs=np.arange(x0,x1+1,2);ys=np.arange(y0,y1+1,2);xx,yy=np.meshgrid(xs,ys);mask=shapely.intersects_xy(land,xx,yy);missing=(a==-32768)&mask
        coverage['land_grid_samples']+=int(mask.sum());coverage['missing_land_samples']+=int(missing.sum());coverage['total_tile_grid_samples']+=a.size
        np.savez_compressed(DATA/'Tiles'/(name+'-elevation.npz'),height_cm=a,land=mask.astype('u1'))
        tiled[tuple(t['ij'])]=a
        layer=read_json(DATA/'Tiles'/(name+'.json.gz'))['layers']
        for key,features in layer.items():per_layer[key]+=len(features)
    for (i,j),a in tiled.items():
        if (i+1,j) in tiled:edge_diffs.append(int(np.abs(a[:,-1].astype(int)-tiled[(i+1,j)][:,0].astype(int)).max()))
        if (i,j+1) in tiled:edge_diffs.append(int(np.abs(a[-1,:].astype(int)-tiled[(i,j+1)][0,:].astype(int)).max()))
    seam=np.linspace(-PROT,PROT,int(2*PROT)+1);seam_diff=[]
    if PROT>0:
        for x,y in [(seam,np.full_like(seam,-PROT)),(seam,np.full_like(seam,PROT)),(np.full_like(seam,-PROT),seam),(np.full_like(seam,PROT),seam)]:seam_diff.extend(np.abs(h(x,y)-h.original(x,y)).tolist())
    if coverage['missing_land_samples']:failures.append('Missing 2 m land elevation samples')
    if max(edge_diffs,default=0)>0:failures.append('Elevation tile edge mismatch')
    if max(seam_diff,default=0)>1e-6:failures.append('Protected terrain seam mismatch')
    if any(float(r['resolution_m'] or 999)>2 for r in checks):failures.append('One or more EPQS checks report native source coarser than 2 m')
    scope_checks=[]
    domain=shape(read_json(DATA/'coverage.geojson')['features'][1]['geometry'])
    for name,lat,lon in [(c['name'],c['lat'],c['lon']) for c in CONFIG.get('domain',{}).get('scope_checks',[])]:
        p=Point(xy(lon,lat));scope_checks.append({'name':name,'latitude':lat,'longitude':lon,'land':land.covers(p),'domain':domain.covers(p)})
    if any(not row['land'] or not row['domain'] for row in scope_checks):failures.append('Required scope landmark outside land/domain')
    report={'coverage':dict(coverage),'tiles':len(index['tiles']),'unique_layer_counts':index['counts'],'duplicated_halo_layer_records':dict(per_layer),'source_rows':duplicates,'land_area_km2':index['land_area_km2'],'county_boundary_available':index['county_boundary_available'],'merge':index['merge_counts'],'elevation_checks':checks,'elevation_rmse_m':float(np.sqrt(np.mean(diffs**2))),'elevation_mean_abs_error_m':float(np.abs(diffs).mean()),'elevation_max_abs_error_m':float(np.abs(diffs).max()),'adjacent_elevation_edges_checked':len(edge_diffs),'max_elevation_edge_delta_cm':max(edge_diffs,default=0),'legacy_seam_samples':len(seam_diff),'legacy_seam_max_error_m':max(seam_diff,default=0),'failures':failures}
    catalog=read_json(RAW/'elevation/catalog.json');fine=[f for f in catalog['features'] if '/1m/' in (f['attributes'].get('URL') or '')];fine_coverage=unary_union([project(Polygon(f['geometry']['rings'][0])) for f in fine]);uncovered=land.difference(fine_coverage).area
    report['scope_checks']=scope_checks
    report['native_one_metre_catalog']={'catalog_items':len(fine),'land_uncovered_m2':uncovered,'coverage_fraction':land.intersection(fine_coverage).area/land.area,'vertical_datums':sorted({f['attributes']['VerticalDatum'] for f in fine})}
    if uncovered>1:report['failures'].append('Native 1 m catalog footprints do not cover all land')
    write_json(DATA/'validation-data.json',report,True);print(dumps({k:v for k,v in report.items() if k not in ['elevation_checks','merge','duplicated_halo_layer_records']},True))
    return report

def geometry_validation(names=None):
    results=[];failures=[];budget_exceptions=[];grids={};total=0;bytes_total=0;boundary={};digest=generator_digest();elevation=sha(DATA/'elevation-cm.npy');legacy=sha(LEGACY_TERRAIN)
    for name in (names if names is not None else read_json(DATA/'index.json')['pilot']):
        folder=LEGACY_TILES/name
        if not (folder/'manifest.json').exists():failures.append(name+': missing pilot package');continue
        m=read_json(folder/'manifest.json')
        if m.get('generator_sha256')!=digest or m.get('elevation_sha256')!=elevation or m.get('legacy_terrain_sha256')!=legacy or m.get('source_sha256')!=sha(DATA/'Tiles'/(name+'.json.gz')):failures.append(name+': stale input or generator checksum');continue
        stitch=m.get('legacy_mesh_stitch',{})
        if stitch.get('script_sha256')!=sha(CODE/'stitch_legacy.py') or stitch.get('legacy_terrain_sha256')!=legacy or any(sha(folder/(r+'.glb.gz'))!=value for r,value in stitch.get('output_sha256',{}).items()):failures.append(name+': missing or stale legacy mesh stitch')
        protection=m.get('instance_protection',{})
        if protection.get('script_sha256')!=sha(CODE/'protect_instances.py') or protection.get('library_manifest_sha256')!=sha(LIBRARY/'manifest.json'):failures.append(name+': missing or stale asset-bound protection pass')
        graph_pass=m.get('graph_finalization',{});graph=read_json(folder/'roads.json.gz')
        if graph_pass.get('script_sha256')!=sha(CODE/'finalize_graph.py') or graph_pass.get('output_sha256')!=sha(folder/'roads.json.gz'):failures.append(name+': missing or stale road-graph finalization')
        if len({r['id'] for r in graph['roads']})!=len(graph['roads']) or any(len(r['points_enu_m'])<2 for r in graph['roads']):failures.append(name+': invalid road-graph parts')
        if 'markings' in m['near_roles']:
            projection=m.get('marking_projection',{})
            if projection.get('script_sha256')!=sha(CODE/'drape_markings.py') or projection.get('transport_sha256')!=sha(folder/'transport.glb.gz') or projection.get('output_sha256')!=sha(folder/'markings.glb.gz'):failures.append(name+': missing or stale marking projection')
        grids[tuple(m['ij'])]=np.fromfile(folder/'ground.f32',dtype='<f4').reshape(251,251);triangles=0;bad_area=0;bad_normals=0;inside=0;bad_uv=0;far=0
        tile_edges={}
        from protect_instances import overlaps
        library=read_json(LIBRARY/'manifest.json')['assets'];instance_overlap=sum(overlaps(r,library[r['asset']]) for r in read_json(folder/'instances.json.gz'))
        if instance_overlap:failures.append(name+': instance bounds enter protected square')
        for role in m['near_roles']+(['far'] if m['far'] else []):
            path=folder/(role+'.glb.gz')
            if not path.exists():path=folder/(role+'.glb')
            doc,arr=glb(path);bytes_total+=path.stat().st_size
            for mesh in doc['meshes']:
              for p in mesh['primitives']:
                pos=arr(p['attributes']['POSITION']).astype(float);norm=arr(p['attributes']['NORMAL']).astype(float);indices=arr(p['indices']).ravel().reshape(-1,3);v=pos[indices];cross=np.cross(v[:,1]-v[:,0],v[:,2]-v[:,0]);area=np.linalg.norm(cross,axis=1);bad_area+=int((area<1e-8).sum());dots=(cross*norm[indices[:,0]]).sum(axis=1);bad_normals+=int((dots<-1e-8).sum())
                if role in ['terrain','transport','architecture','markings','wires','shore','far']:
                    material=doc['materials'][p['material']]['name']
                    for side,axis,value,along in [('west',0,0,2),('east',0,500,2),('south',2,0,0),('north',2,-500,0)]:
                        hit=pos[np.abs(pos[:,axis]-value)<1e-7]
                        if len(hit):tile_edges[(side,role,material)]=np.unique(hit[:,[along,1]],axis=0)
                for uvkey in ['TEXCOORD_0','TEXCOORD_1']:
                    if uvkey not in p['attributes']:bad_uv+=len(indices)
                    elif not np.isfinite(arr(p['attributes'][uvkey])).all():bad_uv+=len(indices)
                c=v.mean(axis=1);east=c[:,0]+m['origin_enu_m'][0];north=-c[:,2]+m['origin_enu_m'][1];inside+=int(((np.abs(east)<PROT-1e-5)&(np.abs(north)<PROT-1e-5)).sum())
                if role=='far':far+=len(indices)
                else:triangles+=len(indices)
        res={'tile':name,'near_triangles':triangles,'far_triangles':far,'degenerate_faces':bad_area,'opposed_normals':bad_normals,'missing_or_invalid_uv_faces':bad_uv,'faces_in_protected_square':inside,'instance_bounds_in_protected_square':instance_overlap,'seconds':m['stats']['seconds'],'instances':sum(m['stats']['instances'].values())};results.append(res);total+=triangles
        if any([bad_area,bad_normals,bad_uv,inside]):failures.append(name+': geometry invariant failed')
        if triangles>1500000:budget_exceptions.append({'tile':name,'role':'near','actual':triangles,'target':1500000,'over_percent':round(100*(triangles/1500000-1),2)})
        if far>20000:budget_exceptions.append({'tile':name,'role':'far','actual':far,'target':20000,'over_percent':round(100*(far/20000-1),2)})
        boundary[tuple(m['ij'])]=tile_edges
    edges=[]
    for (i,j),a in grids.items():
        if (i+1,j) in grids:edges.append({'a':tile_id(i,j),'b':tile_id(i+1,j),'max_delta_m':float(abs(a[:,-1]-grids[(i+1,j)][:,0]).max())})
        if (i,j+1) in grids:edges.append({'a':tile_id(i,j),'b':tile_id(i,j+1),'max_delta_m':float(abs(a[-1,:]-grids[(i,j+1)][0,:]).max())})
    if any(e['max_delta_m']>1e-5 for e in edges):failures.append('Engineered ground grids differ across a tile edge')
    from scipy.spatial import cKDTree
    mesh_edges=[]
    for (i,j),parts in boundary.items():
        for other,side,opposite in [((i+1,j),'east','west'),((i,j+1),'north','south')]:
            if other not in boundary:continue
            errors=[];count=0
            for (s,role,material),a in parts.items():
                if s!=side:continue
                b=boundary[other].get((opposite,role,material))
                if b is None:continue
                # Compare exported positions at common horizontal coordinates; additional
                # clipping vertices need not have the same triangulation on each side.
                candidates=cKDTree(b[:,0,None]).query_ball_point(a[:,0,None],.00005)
                for row,ids in zip(a,candidates):
                    if ids:errors.append(float(abs(row[1]-b[ids,1]).min()));count+=1
            mesh_edges.append({'a':tile_id(i,j),'b':tile_id(*other),'common_boundary_vertices':count,'max_height_delta_m':max(errors,default=0)})
    if any(e['max_height_delta_m']>.0001 for e in mesh_edges):failures.append('Exported surface boundary vertices differ by more than 0.1 mm')
    # Closed diagnostic prism independently tests exterior and hole wall orientation.
    test=Mesh('winding-proof');test.prism(box(0,0,4,4).difference(box(1,1,3,3)),0,2,'stone',bottom=True)
    a=np.concatenate(test.parts['stone'])[:,:3].astype(float).reshape(-1,3,3);volume=float(np.einsum('ij,ij->i',a[:,0],np.cross(a[:,1],a[:,2])).sum()/6)
    if abs(volume-24)>1e-6:failures.append('Outward winding signed-volume proof failed')
    result={'tiles':results,'total_near_triangles':total,'mesh_bytes':bytes_total,'ground_edges':edges,'mesh_boundary_diagnostics':mesh_edges,'closed_prism_with_hole_signed_volume_m3':volume,'expected_signed_volume_m3':24,'budget_exceptions':budget_exceptions,'budget_note':'Approximate requested targets are reported separately from geometry validity; exit zero does not approve over-budget packages.','failures':failures}
    write_json(DATA/'validation-geometry.json',result,True);print(dumps(result,True));return result

def library_validation():
    results=[];failures=[]
    for path in sorted((LIBRARY).glob('*.glb')):
        doc,arr=glb(path);count=bad=opposed=0
        for mesh in doc['meshes']:
          for p in mesh['primitives']:
            pos=arr(p['attributes']['POSITION']).astype(float);ix=arr(p['indices']).ravel().reshape(-1,3);v=pos[ix];cross=np.cross(v[:,1]-v[:,0],v[:,2]-v[:,0]);bad+=int((np.linalg.norm(cross,axis=1)<1e-8).sum());count+=len(ix);opposed+=int(((cross*arr(p['attributes']['NORMAL'])[ix].mean(axis=1)).sum(axis=1)<-1e-8).sum())
        results.append({'asset':path.stem,'triangles':count,'degenerate_faces':bad,'opposed_mean_normals':opposed,'bytes':path.stat().st_size})
        if bad or opposed:failures.append(path.name+': invalid faces')
    report={'assets':results,'failures':failures};write_json(DATA/'validation-library.json',report,True);print(dumps(report,True));return report

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('stage',choices=['data','geometry','library']);p.add_argument('--all',action='store_true',dest='all_tiles');a=p.parse_args();names=[t['id'] for t in read_json(DATA/'index.json')['tiles']] if a.all_tiles else None;r=geometry_validation(names) if a.stage=='geometry' else {'data':data_validation,'library':library_validation}[a.stage]();raise SystemExit(1 if r['failures'] else 0)

"""Project paint onto the exported transport triangles, preserving tile clipping."""
import argparse,time
import numpy as np
import shapely
from shapely.strtree import STRtree
from common import *
from mesh import Mesh,tris

def triangles(path):
    from validate import glb
    doc,arr=glb(path)
    for mesh in doc['meshes']:
      for p in mesh['primitives']:
        pos=arr(p['attributes']['POSITION']).astype(float);pos=pos[:,[0,2,1]]*np.array([1,-1,1]);ix=arr(p['indices']).ravel().reshape(-1,3)
        yield doc['materials'][p['material']]['name'],pos[ix]

def project(tile,output_root=None):
    start=time.time();folder=Path(output_root or LEGACY_TILES)/tile;manifest=read_json(folder/'manifest.json');path=folder/'markings.glb.gz';road_path=folder/'transport.glb.gz'
    if not path.exists() or not road_path.exists() or manifest['empty_reason']:return {'tile':tile,'empty':True}
    script_sha=sha(Path(__file__));road_sha=sha(road_path);prior=manifest.get('marking_projection')
    if prior and prior['script_sha256']==script_sha and prior['transport_sha256']==road_sha and prior['output_sha256']==sha(path):return {'tile':tile,'cached':True}
    # Keep the authored input for a rerunnable projection after parameter changes.
    cache=TMP/'marking-input'/tile/(manifest['generator_sha256']+'.glb.gz');cache.parent.mkdir(parents=True,exist_ok=True)
    if not prior:cache.write_bytes(path.read_bytes())
    if not cache.exists():raise FileNotFoundError('Regenerate tile before projecting markings: '+tile)
    surfaces=[]
    for material,v in triangles(road_path):
        if material not in ['asphalt','concrete']:continue
        normal=np.cross(v[:,1]-v[:,0],v[:,2]-v[:,0]);keep=normal[:,2]>.01*np.linalg.norm(normal,axis=1);surfaces.append(v[keep])
    if not surfaces:raise ValueError('No transport top surfaces in '+tile)
    v=np.concatenate(surfaces);normal=np.cross(v[:,1]-v[:,0],v[:,2]-v[:,0]);slope=-normal[:,:2]/normal[:,2,None];constant=v[:,0,2]-(slope*v[:,0,:2]).sum(axis=1);polygons=shapely.polygons(v[:,:,:2]);tree=STRtree(polygons)
    origin=np.array(manifest['origin_enu_m']);output=Mesh(tile+'-markings',tuple(manifest['bounds_enu_m']),origin,True);source_faces=projected_pieces=uncovered=0;max_original_lift=0.
    for material,faces in triangles(cache):
        source_faces+=len(faces);paint=shapely.polygons(faces[:,:,:2]);pairs=tree.query(paint,predicate='intersects');hits=shapely.intersection(paint[pairs[0]],polygons[pairs[1]]);valid=shapely.area(hits)>1e-9;ids=pairs[:,valid];hits=hits[valid];seen=set()
        lift=.012 if material=='rail' else .002
        for source_index,road_index,polygon in zip(ids[0],ids[1],hits):
            centre=polygon.centroid;road_height=float(slope[road_index]@[centre.x,centre.y]+constant[road_index]);original_height=float(faces[source_index,:,2].mean())
            # Reject a different storey of a stacked road. Ordinary grade variation
            # within a 2 m cell is retained and measured below.
            if abs(road_height-original_height)>2:continue
            seen.add(int(source_index));max_original_lift=max(max_original_lift,abs(road_height-original_height));projected_pieces+=1
            for t in tris(polygon):
                z=t@slope[road_index]+constant[road_index]+lift;points=np.column_stack([t,z])+origin;output.triangle(points,material)
        uncovered+=len(faces)-len(seen)
    temp=folder/'.markings-projected.glb.gz';stats=output.write(temp);temp.replace(path);previous=manifest['stats']['meshes']['markings']['triangles'];manifest['stats']['meshes']['markings']=stats;manifest['stats']['near_triangles']+=stats['triangles']-previous
    manifest['marking_projection']={'script_sha256':script_sha,'transport_sha256':road_sha,'input_sha256':sha(cache),'output_sha256':sha(path),'source_faces':source_faces,'projected_pieces':projected_pieces,'omitted_faces_without_transport_surface':uncovered,'max_original_centroid_height_difference_m':max_original_lift,'paint_lift_m':.002,'rail_lift_m':.012,'seconds':round(time.time()-start,3)};write_json(folder/'manifest.json',manifest,True);print(tile,manifest['marking_projection'],'triangles',stats['triangles'],flush=True);return {'tile':tile,**manifest['marking_projection'],'triangles':stats['triangles']}

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--tile');a=p.parse_args();results=[project(t) for t in ([a.tile] if a.tile else pilot())];write_json(DATA/'marking-projection.json',results,True)

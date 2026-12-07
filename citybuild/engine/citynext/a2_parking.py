"""Final parking pass: resolve overlapping OSM carriageways against their union.
Runs after mesh generation; changes slot data only, never the delivered surfaces.
"""
import argparse,time,math
import numpy as np
from shapely.geometry import Polygon,Point
from common import *
from a2_generate import safe_root,digest
from a2_streets import GradedRoads
from height import Height

def outline(slot):
    p=np.array(slot['position_enu_m'][:2]);yaw=math.radians(slot['yaw_degrees_enu']);d=np.array([math.cos(yaw),math.sin(yaw)]);n=np.array([-d[1],d[0]])
    return Polygon([p+d*u+n*v for u,v in [(-2.7,-1),(2.7,-1),(2.7,1),(-2.7,1)]])

def beside_actual_curb(surface,slot):
    distance=surface.boundary.distance(Point(slot['position_enu_m'][:2]))
    return .8<=distance<=1.8 and surface.covers(outline(slot))

def finalize(name,root):
    start=time.time();root=safe_root(root);folder=root/name;m=read_json(folder/'manifest.json');path=folder/'parking-slots.json.gz';script=sha(Path(__file__))
    if m['a2_generator_sha256']!=digest() or any(sha(folder/f)!=h for f,h in m['payload_sha256'].items()):raise ValueError('Stale or changed package before parking finalization: '+name)
    previous=m.get('parking_finalization',{})
    if previous.get('script_sha256')==script and previous.get('output_sha256')==sha(path):return previous
    layers=read_json(DATA/'Tiles'/(name+'.json.gz'))['layers'];roads=GradedRoads(layers['roads'],Height(),layers.get('landmarks',[]),layers.get('controls',[]));records=read_json(path);kept=[];occupied=[];omitted=[]
    for slot in sorted(records,key=lambda r:r['id']):
        pg=outline(slot)
        reason='internal edge of overlapping carriageways' if not beside_actual_curb(roads.surface,slot) else 'overlapping parking slot' if any(pg.buffer(.2).intersects(p) for p in occupied) else None
        if reason:omitted.append({'id':slot['id'],'reason':reason});continue
        slot['actual_curb_distance_m']=roads.surface.boundary.distance(Point(slot['position_enu_m'][:2]));kept.append(slot);occupied.append(pg)
    input_hash=sha(path);write_json(path,kept);write_json(folder/'parking-exclusions.json.gz',omitted)
    result={'script_sha256':script,'input_sha256':input_hash,'output_sha256':sha(path),'input_slots':len(records),'slots':len(kept),'excluded':len(omitted),'seconds':round(time.time()-start,3)};m['parking_finalization']=result;m['stats']['parking_slots']=len(kept);m['stats']['parking_finalization_seconds']=result['seconds'];m['external_library_budget']='Facade-kit LOD0 cost included; CityLibrary vehicle/tree/furniture cost separate. Package supplies empty slots; review binds catalogue vehicles.';m['files']=sorted(set(m['files']+['parking-exclusions.json.gz']));m['payload_sha256']={f:sha(folder/f) for f in m['files']};write_json(folder/'manifest.json',m,True);print(name,dumps(result),flush=True);return result

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--tile',required=True);p.add_argument('--output-root',type=Path,default=NEXT);a=p.parse_args();finalize(a.tile,a.output_root)

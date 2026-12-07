"""Equivalent A2 parking finalization with a bounded spatial overlap lookup."""
import argparse,time,math,collections
from common import *
from a2_parking import outline,beside_actual_curb
from a2_streets import GradedRoads
from height import Height

class Occupied:
 def __init__(self):self.polygons=[];self.cells=collections.defaultdict(set)
 def keys(self,bounds):
    x0,y0,x1,y1=bounds
    for x in range(math.floor(x0/8),math.floor(x1/8)+1):
        for y in range(math.floor(y0/8),math.floor(y1/8)+1):yield x,y
 def intersects(self,polygon):
    buffered=polygon.buffer(.2);ids=set()
    for cell in self.keys(buffered.bounds):ids.update(self.cells.get(cell,()))
    return any(buffered.intersects(self.polygons[i]) for i in ids)
 def add(self,polygon):
    i=len(self.polygons);self.polygons.append(polygon)
    for cell in self.keys(polygon.bounds):self.cells[cell].add(i)

def valid_receipt(m,path):
    # This edition is only a search acceleration: the ordered predicate and
    # retained/excluded data are identical to the frozen A2 parking function.
    # 6 Dec 2026: a3_parking_reconcile.py may later drop cars the validator rejects; its receipt is accepted too, and so
    # is this file's previous hash, so the packages finished before that edit stay valid.
    compatible={sha(Path(__file__)),sha(Path(__file__).parent/'a2_parking.py'),sha(Path(__file__).parent/'a3_parking_reconcile.py'),
                '59cad4f0227811c7aca8ec8747ebf18e2b981d8f22785ab17b7f0ca6fbf77789'};r=m.get('parking_finalization',{})
    return r.get('script_sha256') in compatible and r.get('output_sha256')==sha(path)

def finalize(name,root=NEXT):
    from a3_adaptive import base_current
    from a2_generate import safe_root
    root=safe_root(root);folder=root/name;m=read_json(folder/'manifest.json');path=folder/'parking-slots.json.gz';start=time.time()
    if not base_current(name,root):raise ValueError('Changed or stale package before parking '+name)
    if valid_receipt(m,path):return m['parking_finalization']
    layers=read_json(DATA/'Tiles'/(name+'.json.gz'))['layers'];roads=GradedRoads(layers.get('roads',[]),Height(),layers.get('landmarks',[]),layers.get('controls',[]));records=read_json(path);occupied=Occupied();kept=[];omitted=[]
    for slot in sorted(records,key=lambda r:r['id']):
        pg=outline(slot);reason='internal edge of overlapping carriageways' if not beside_actual_curb(roads.surface,slot) else 'overlapping parking slot' if occupied.intersects(pg) else None
        if reason:omitted.append({'id':slot['id'],'reason':reason});continue
        from shapely.geometry import Point
        slot['actual_curb_distance_m']=roads.surface.boundary.distance(Point(slot['position_enu_m'][:2]));kept.append(slot);occupied.add(pg)
    input_hash=sha(path);write_json(path,kept);write_json(folder/'parking-exclusions.json.gz',omitted);result={'script_sha256':sha(Path(__file__)),'input_sha256':input_hash,'output_sha256':sha(path),'input_slots':len(records),'slots':len(kept),'excluded':len(omitted),'seconds':round(time.time()-start,3),'method':'A2 ordered predicates, spatial buckets for exact overlap tests'};m['parking_finalization']=result;m['stats']['parking_slots']=len(kept);m['stats']['parking_finalization_seconds']=result['seconds'];m['files']=sorted(set(m['files']+['parking-exclusions.json.gz']));m['payload_sha256']={f:sha(folder/f) for f in m['files']};write_json(folder/'manifest.json',m,True);print(name,dumps(result),flush=True);return result

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--tile',required=True);p.add_argument('--output-root',type=Path,default=NEXT);a=p.parse_args();finalize(a.tile,a.output_root)

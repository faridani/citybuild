"""Drop the parked cars a finished package's validation rejects, by the validator's own rules.

    python -B citybuild/engine/citynext/a3_parking_reconcile.py --tile ep005_nm004 [--tile ...]

a3_parking.finalize re-checks only the kerb distance, carriageway cover and overlap. a2_validate.py also requires
every wheel on the exported transport mesh (0.1 mm), the wheel quad on the carriageway, at least 0.8 m from driveway
aprons, 14 m from junctions and crossings and 3 m from hydrants, on the landmark-filtered layers with the buildings'
aprons. Later finishing passes can move those, so a few cars per tile can fail and the whole tile would be rejected.
This applies exactly those checks in the validator's order and keeps the cars that pass; nothing else in the package
changes. a3_parking.valid_receipt accepts this script's receipt. Deterministic: the same package keeps the same cars."""
import argparse,math,time
import numpy as np
from shapely.geometry import Point,Polygon,box
from common import *
from a2_generate import Surface,safe_root
from a2_streets import GradedRoads
from height import Height
from a3_parking import Occupied

def checks(name,root):
    folder=root/name;m=read_json(folder/'manifest.json');data=read_json(DATA/'Tiles'/(name+'.json.gz'))
    from a3_landmarks import Cuts
    layers,_=Cuts(box(*data['bounds_m'])).filter_layers(data['layers'])
    roads=GradedRoads(layers.get('roads',[]),Height(),layers.get('landmarks',[]),layers.get('controls',[]));roads.set_buildings(layers)
    props=read_json(folder/'instances.json.gz');hydrants=[Point(p['position_enu_m'][:2]) for p in props if p['asset']=='hydrant']
    surface=Surface(folder/'transport.glb.gz',m['origin_enu_m'])
    def passes(r,occupied):
        contacts=np.array(r['wheel_contacts_enu_m']);z=surface(contacts[:,:2])
        if not np.isfinite(z).all() or np.max(abs(contacts[:,2]-z))>.0001:return 'wheel off the transport mesh'
        if not roads.surface.covers(Polygon(contacts[[0,2,3,1],:2])):return 'wheels off the carriageway'
        c=np.array(r['position_enu_m'][:2]);a=math.radians(r['yaw_degrees_enu']);d=np.array([math.cos(a),math.sin(a)]);n=np.array([-d[1],d[0]])
        outline=Polygon([c+d*u+n*v for u,v in [(-2.7,-1),(2.7,-1),(2.7,1),(-2.7,1)]])
        if not .8<=roads.surface.boundary.distance(Point(c))<=1.8 or not roads.surface.covers(outline):return 'kerb distance or carriageway cover'
        if occupied.intersects(outline):return 'overlapping parked car'
        if roads.apron_area.distance(outline)<.8-1e-6:return 'within 0.8 m of a driveway'
        if (roads.jtree is not None and roads.jtree.query(c)[0]<14-1e-6) or any(np.linalg.norm(c-q)<14-1e-6 for q in roads.crossing_positions):return 'within 14 m of a junction or crossing'
        if any(outline.distance(h)<3-1e-6 for h in hydrants):return 'within 3 m of a hydrant'
        occupied.add(outline);return None
    return folder,m,passes

def reconcile(name,root=NEXT):
    root=safe_root(root);start=time.time();folder,m,passes=checks(name,root);path=folder/'parking-slots.json.gz'
    slots=read_json(path);occupied=Occupied();kept=[];dropped=[]
    for r in slots:
        why=passes(r,occupied)
        if why:dropped.append({'id':r['id'],'reason':why})
        else:kept.append(r)
    if not dropped:print(name,'all',len(slots),'parked cars already pass');return None
    input_hash=sha(path);write_json(path,kept);ex=folder/'parking-exclusions.json.gz';earlier=read_json(ex) if ex.exists() else []
    write_json(ex,earlier+[dict(d,stage='a3_parking_reconcile') for d in dropped])
    prev=m.get('parking_finalization',{})
    m['parking_finalization']={'script_sha256':sha(Path(__file__)),'input_sha256':input_hash,'output_sha256':sha(path),'input_slots':len(slots),'slots':len(kept),
        'excluded':prev.get('excluded',0)+len(dropped),'reconciled':dropped,'previous':prev,'seconds':round(time.time()-start,3),
        'method':'a2_validate parking predicates in validation order; failing cars removed, nothing else changed'}
    m['stats']['parking_slots']=len(kept);m['payload_sha256']={f:sha(folder/f) for f in m['files']};write_json(folder/'manifest.json',m,True)
    print(name,'kept',len(kept),'of',len(slots),'dropped',len(dropped),sorted({d['reason'] for d in dropped}),flush=True);return dropped

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--tile',action='append',required=True);p.add_argument('--output-root',type=Path,default=NEXT);a=p.parse_args()
    for t in a.tile:reconcile(t,a.output_root)

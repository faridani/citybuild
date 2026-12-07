"""Per-tile inputs and conditional code-stage keys; payload checks remain mandatory."""
import ast,functools,hashlib
import numpy as np
from shapely.geometry import shape,box,mapping
from common import *
HERE=Path(__file__).parent
def hashed(value):return hashlib.sha256(dumps(value).encode()).hexdigest()
@functools.lru_cache(maxsize=1)
def plan():return read_json(DATA/'a2-style-plan.json.gz')['buildings']
def code(*files):return {p:sha(HERE/p) for p in files}
def heights(window):
    # The same heights give the same digest whether the grid is stored as int16 or as int32 (a city rising more than
    # 327.67 m over its datum), so moving a grid to int32 re-keys only the tiles whose heights changed.
    window=np.asarray(window)
    if window.dtype!=np.int16 and (not window.size or (window.min()>=-32768 and window.max()<=32767)):window=window.astype('<i2')
    return hashlib.sha256(window.tobytes()).hexdigest()
def fingerprint(name,assets=None):
    data=read_json(DATA/'Tiles'/(name+'.json.gz'));layers=data['layers'];bounds=data['bounds_m'];core=box(*bounds);buildings=layers.get('buildings',[]);roads=layers.get('roads',[])
    # Elevation dependency includes the full geometry of source features used by
    # grading, not just the core. Halo covers blend, sampling and foundation probes.
    extents=[bounds]+[shape(f['geometry']).bounds for key in ['roads','buildings','landcover','trees','stops'] for f in layers.get(key,[]) if not shape(f['geometry']).is_empty]
    ext=np.array(extents);lo=ext[:,:2].min(axis=0)-60;hi=ext[:,2:].max(axis=0)+60;grid=np.load(DATA/'elevation-cm.npy',mmap_mode='r');x0=max(0,int((lo[0]-BOUNDS[0])//2));x1=min(grid.shape[1],int((hi[0]-BOUNDS[0])//2)+3);y0=max(0,int((lo[1]-BOUNDS[1])//2));y1=min(grid.shape[0],int((hi[1]-BOUNDS[1])//2)+3)
    coverage=read_json(DATA/'coverage.geojson');local_coverage=[shapely_clip(f['geometry'],core) for f in coverage['features']]
    stages={'base':code('common.py','height.py','mesh.py','generate.py','a2_generate.py','stitch_legacy.py','finalize_graph.py'),
            'transport':code('roads.py','a2_streets.py','drape_markings.py','a2_parking.py') if roads else {},
            'architecture':code('a2_architecture.py','buildings.py') if buildings else {}}
    cuts=[]
    for path in sorted((LANDMARKS).glob('*/cut.geojson')):
        doc=read_json(path)
        if not any(shape(f['geometry']).intersects(core) for f in doc.get('features',[])):continue
        cuts.append({p.name:sha(p) for p in [path,path.parent/'roads.json.gz',path.parent/'landmark.json',path.parent/'surfaces-collision.glb.gz'] if p.exists()})
    stages['landmarks']=code('a3_landmarks.py') if cuts else {}
    kit=read_json(NEXT/'Kit/catalogue.json')['assets'];used={key:[lod['sha256'] for lod in kit[key]['lods']] for key in sorted(assets or [])}
    inputs={'source':sha(DATA/'Tiles'/(name+'.json.gz')),'local_elevation':heights(grid[y0:y1,x0:x1]),'elevation_window':[x0,y0,x1,y1],'coverage':hashed(local_coverage),'legacy':sha(LEGACY_TERRAIN) if PROT>0 and LEGACY_TERRAIN and lo[0]<PROT+40 and hi[0]>-PROT-40 and lo[1]<PROT+40 and hi[1]>-PROT-40 else None,'styles':hashed({f['id']:plan().get(f['id']) for f in buildings}),'landmarks':cuts,'kit_assets':used}
    lidar=NEXT/'Data/Lidar'/(name+'.json.gz')
    if lidar.exists():inputs['lidar_roofs']=sha(lidar)
    aerial=NEXT/'Data/Aerial'/(name+'.json.gz')
    if aerial.exists():inputs['aerial_roofs']=sha(aerial)
    return {'schema':'citybuild-tile-cache/3','stages':{k:hashed(v) for k,v in stages.items()},'inputs':inputs,'key':hashed([stages,inputs])}
def shapely_clip(g,core):
    import shapely
    # Rounded to the micrometre: the same clip differs in the last bit between x86 and arm64 machines, and a tile's
    # key must not depend on the machine that built it.
    return mapping(shapely.transform(shapely.make_valid(shape(g)).intersection(core.buffer(60)),lambda c:np.round(c,6)))
def geometry_current(name,root):
    try:
        m=read_json(root/name/'manifest.json');old=m['cache'];assets=old['inputs']['kit_assets'];fresh=fingerprint(name,assets)
        if old['key']!=fresh['key']:return False
        if set(m['files'])!=set(m['payload_sha256']):return False
        return all((root/name/f).is_file() and sha(root/name/f)==h for f,h in m['payload_sha256'].items())
    except (OSError,KeyError,ValueError):return False
def current(name,root):
    if not geometry_current(name,root):return False
    from a3_budget import limit
    m=read_json(root/name/'manifest.json')
    return bool(m.get('accepted') and m.get('parking_finalization') and m['stats']['near_with_kit_triangles']<=limit(name) and m['stats']['far_triangles']<=20000)

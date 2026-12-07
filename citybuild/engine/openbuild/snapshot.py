"""Buildings and building parts from the workspace's cached OpenStreetMap snapshot (downloads/city/osm, ODbL, fetched
by citynext/fetch.py). Read only; no network. The compact index it writes is a cache and is rebuilt whenever a
snapshot file changes."""
import json,gzip,hashlib,math
from pathlib import Path
import shapely
from shapely.geometry import Polygon,LineString,mapping,shape
from shapely.ops import polygonize,unary_union

from common import ROOT,WS,RAW,DATA,LON as LON0,LAT as LAT0,EAST,NORTH
SNAPSHOT=RAW/'osm'
CACHE=WS/'downloads/openbuild'

def enu(lon,lat):return ((lon-LON0)*EAST,(lat-LAT0)*NORTH)
def lonlat(e,n):return (e/EAST+LON0,n/NORTH+LAT0)
def sha(path):
    h=hashlib.sha256()
    with open(path,'rb') as f:
        for block in iter(lambda:f.read(1<<22),b''):h.update(block)
    return h.hexdigest()

def geometry(e):
    """ENU polygon of a way or multipolygon relation, as citynext/reduce.py reads the same snapshot."""
    try:
        if e['type']=='way':
            pts=[enu(p['lon'],p['lat']) for p in e.get('geometry',[]) if p]
            if len(pts)<4 or pts[0]!=pts[-1]:return None
            g=shapely.make_valid(Polygon(pts))
        else:
            outer=[];inner=[]
            for m in e.get('members',[]):
                pts=[enu(p['lon'],p['lat']) for p in m.get('geometry',[]) if p]
                if len(pts)>1:(inner if m.get('role')=='inner' else outer).append(LineString(pts))
            if not outer:return None
            g=unary_union(list(polygonize(unary_union(outer))))
            if inner:g=g.difference(unary_union(list(polygonize(unary_union(inner)))))
        g=shapely.set_precision(g,.001)
        polys=[p for p in getattr(g,'geoms',[g]) if p.geom_type=='Polygon' and p.area>.05]
        return unary_union(polys) if polys else None
    except Exception:return None

def files():return sorted(SNAPSHOT.glob('[0-9]-[0-9].json'))

def index():
    """Every element tagged building or building:part with an area geometry, sorted by key ('way/123')."""
    CACHE.mkdir(parents=True,exist_ok=True);path=CACHE/'osm-buildings.json.gz'
    stamp=[[p.name,p.stat().st_size,p.stat().st_mtime_ns] for p in files()]
    if not stamp:raise FileNotFoundError(f'No OSM snapshot in {SNAPSHOT}; run `citybuild fetch` first.')
    if path.exists():
        cached=json.loads(gzip.decompress(path.read_bytes()))
        if cached['stamp']==stamp:return cached
    items={}
    for p in files():
        for e in json.loads(p.read_text(encoding='utf-8'))['elements']:
            t=e.get('tags',{})
            if not ('building' in t or 'building:part' in t) or t.get('building')=='no':continue
            key=f"{e['type']}/{e['id']}"
            if key in items:continue
            g=geometry(e)
            if g is None or g.is_empty:continue
            items[key]={'key':key,'tags':t,'geometry':mapping(g)}
    out={'schema':'citybuild-openbuild-osm-index/1','stamp':stamp,'inputs':[{'file':p.relative_to(ROOT).as_posix(),'sha256':sha(p)} for p in files()],
         'elements':[items[k] for k in sorted(items)]}
    path.write_bytes(gzip.compress(json.dumps(out,separators=(',',':')).encode(),6,mtime=0));return out

def city_buildings(bounds):
    """City data buildings (for San Francisco: DataSF 2010 lidar footprints merged with OSM) touching bounds."""
    out={};receipts=[]
    for t in json.loads((DATA/'index.json').read_text(encoding='utf-8'))['tiles']:
        x0,y0,x1,y1=t['bounds_m']
        if x1<bounds[0] or x0>bounds[2] or y1<bounds[1] or y0>bounds[3]:continue
        p=DATA/'Tiles'/(t['id']+'.json.gz');receipts.append({'file':p.relative_to(ROOT).as_posix(),'sha256':sha(p)})
        for f in json.loads(gzip.decompress(p.read_bytes()))['layers'].get('buildings',[]):out[f['id']]=f
    return [out[k] for k in sorted(out)],receipts

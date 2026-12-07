"""Public source snapshots; independent commands may run against different hosts.

Every source comes from the workspace config (citybuild.json, "sources"): a Socrata open-data portal's datasets
(civic), OpenStreetMap through Overpass (osm, furniture), the USGS 3DEP elevation image service (elevation, catalog)
and the USGS point query service (checks). Requests are cached with checksum receipts and paced (common.fetch)."""
import argparse,re, json, math, urllib.parse
from common import *

SOURCES=CONFIG.get('sources',{})
CIVIC_CFG=SOURCES.get('civic',{})
OVERPASS=SOURCES.get('osm',{}).get('overpass','https://overpass-api.de/api/interpreter')

def civic(only=None):
 """Socrata datasets, 10,000-row pages in a stable order, with a separate count. A dataset with "latest_of" keeps
 only its latest value of that column (the assessor roll's closed_roll_year)."""
 domain=CIVIC_CFG.get('domain')
 if not domain:raise SystemExit('This city config has no civic (Socrata) source; skip the civic stage.')
 for name,ds in CIVIC_CFG.get('datasets',{}).items():
    if only and name!=only:continue
    ident=ds['id'];select=ds.get('select','*');order=ds['order'];folder=RAW/'civic'/name
    fetch(f'https://{domain}/api/views/{ident}.json',folder/'metadata.json')
    base=f'https://{domain}/resource/{ident}.json'
    where=None
    if ds.get('latest_of'):
        col=ds['latest_of']
        latest=read_json(fetch(query(base,{'$select':f'max({col}) as year'}),folder/'latest.json'))[0]['year']
        where=f'{col}={latest}'
    countp={'$select':'count(*) as n'}
    if where:countp['$where']=where
    count=int(read_json(fetch(query(base,countp),folder/'count.json'))[0]['n'])
    for offset in range(0,count,10000):
        params={'$select':select,'$order':order,'$limit':10000,'$offset':offset}
        if where:params['$where']=where
        fetch(query(base,params),folder/f'{offset:07d}.json')
    write_json(folder/'complete.json',{'count':count,'page_size':10000,'dataset':ident,'where':where},True)

ROUTES='('+'|'.join(SOURCES.get('osm',{}).get('routes',['bus','trolleybus','tram','light_rail','cable_car']))+')'

def osm():
    # A grid of bounded jobs (4 x 4 by default; [columns, rows] for an area longer one way, at most 10 x 10) avoids
    # monopolising a public Overpass worker.
    grid=SOURCES.get('osm',{}).get('grid',4);nx,ny=(int(grid[0]),int(grid[1])) if isinstance(grid,list) else (int(grid),int(grid))
    if nx>10 or ny>10:raise SystemExit('sources.osm.grid: at most 10 x 10 jobs (snapshot files are named <column>-<row>.json)')
    w,s=ll(BOUNDS[0],BOUNDS[1]);e,n=ll(BOUNDS[2],BOUNDS[3])
    for j in range(ny):
      for i in range(nx):
        bbox=f'{s+(n-s)*j/ny:.9f},{w+(e-w)*i/nx:.9f},{s+(n-s)*(j+1)/ny:.9f},{w+(e-w)*(i+1)/nx:.9f}'
        q=f'''[out:json][timeout:180][maxsize:536870912];(
way[highway]({bbox});way[railway]({bbox});way[building]({bbox});way["building:part"]({bbox});
way[natural]({bbox});way[landuse]({bbox});way[leisure]({bbox});way[waterway]({bbox});way[man_made]({bbox});
node[highway]({bbox});node["natural"="tree"]({bbox});node[amenity]({bbox});node[tourism]({bbox});node[historic]({bbox});node["power"="pole"]({bbox});
relation[type=multipolygon]({bbox});relation[route~"^{ROUTES}$"]({bbox});
);out body geom;'''
        fetch(OVERPASS,RAW/'osm'/f'{i}-{j}.json',urllib.parse.urlencode({'data':q}).encode())
    b=SOURCES.get('osm',{}).get('boundary')
    if b:
        # One administrative area ("name") or several ("names": the cities a config covers together).
        names=b.get('names') or [b['name']];match='"name"="'+names[0]+'"' if len(names)==1 else '"name"~"^('+'|'.join(re.escape(x) for x in names)+')$"'
        q=f'[out:json][timeout:90];relation[boundary=administrative][admin_level={b.get("admin_level",6)}][{match}]({s},{w},{n},{e});out geom;'
        fetch(OVERPASS,RAW/'osm'/'boundary.json',urllib.parse.urlencode({'data':q}).encode())

def elevation():
    import numpy as np
    from PIL import Image
    x0,y0,x1,y1=BOUNDS
    failures=[]
    for y in range(y0,y1,2000):
      for x in range(x0,x1,2000):
        xmax=min(x+2000,x1);ymax=min(y+2000,y1);nx=(xmax-x)//2+1;ny=(ymax-y)//2+1
        west,south=ll(x-1,y-1);east,north=ll(xmax+1,ymax+1)
        params={'f':'json','bbox':f'{west},{south},{east},{north}','bboxSR':4326,'imageSR':4326,'size':f'{nx},{ny}','format':'tiff','pixelType':'F32','noData':-9999,'interpolation':'RSP_BilinearInterpolation','adjustAspectRatio':'false','renderingRule':json.dumps({'rasterFunction':'None'})}
        name=f'x{x}_y{y}';meta=RAW/'elevation'/(name+'.json');tif=RAW/'elevation'/(name+'.tif')
        try:
            if not tif.exists():
                # Direct image response avoids expiring ArcGIS output-directory URLs.
                params['f']='image';fetch(query(SERVICE+'/exportImage',params),tif,retries=3)
            assert sha(tif)==read_json(tif.with_suffix('.tif.request.json'))['sha256']
            a=np.asarray(Image.open(tif));assert a.shape==(ny,nx),(name,a.shape)
            assert np.isfinite(a).all(),name
        except Exception as exc:failures.append({'block':name,'error':str(exc)})
    write_json(RAW/'elevation'/'failures.json',failures,True)
    if failures:raise RuntimeError(f'{len(failures)} elevation blocks unavailable; re-run to resume')

def checks():
    """Spot heights from the USGS point query service, compared with the grid by the data validation."""
    for p in SOURCES.get('elevation',{}).get('check_points',[]):
        fetch(query('https://epqs.nationalmap.gov/v1/json',{'x':p['lon'],'y':p['lat'],'units':'Meters','wkid':4326,'includeDate':'true'}),RAW/'checks'/(p['name']+'.json'))
def furniture():
    w,s=ll(BOUNDS[0],BOUNDS[1]);e,n=ll(BOUNDS[2],BOUNDS[3]);bbox=f'{s},{w},{n},{e}'
    q=f'[out:json][timeout:120];(node[emergency=fire_hydrant]({bbox});node[man_made=street_cabinet]({bbox}););out body geom;'
    fetch(OVERPASS,RAW/'osm'/'furniture.json',urllib.parse.urlencode({'data':q}).encode())
def catalog():
    fetch(query(SERVICE,{'f':'json'}),RAW/'elevation'/'service.json')
    w,s=ll(BOUNDS[0],BOUNDS[1]);e,n=ll(BOUNDS[2],BOUNDS[3])
    params={'f':'json','where':'1=1','geometry':f'{w},{s},{e},{n}','geometryType':'esriGeometryEnvelope','inSR':4326,'outSR':4326,'spatialRel':'esriSpatialRelIntersects','outFields':'*','returnGeometry':'true'}
    fetch(query(SERVICE+'/query',params),RAW/'elevation'/'catalog.json')
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('stage',choices=['civic','osm','elevation','checks','furniture','catalog']);p.add_argument('--only');a=p.parse_args()
    if a.stage=='civic':civic(a.only)
    else:globals()[a.stage]()

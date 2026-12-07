"""Lidar roofs and heights of a tile from the USGS 3DEP point cloud.

python -B citybuild/engine/citynext/f6_lidar.py --tile em002_nm002 [--root <workspace>/city] [--cache <workspace>/downloads/lidar]
       [--depth 8] [--out <json>] [--write-roofs]

Fetches the public-domain USGS 3DEP point cloud named in the config (sources.lidar.ept, Entwine Point Tiles) for the
tile, down to octree depth --depth (8 gives about 4 points per square metre), and caches the raw nodes and a 1 m grid
(first-return maximum = surface, ground-class median = bare earth) under --cache. For every building footprint of the
tile (every generated building, when the tile has been generated) it measures, inside the footprint shrunk by 0.6 m:
  lidar_top_m     95th percentile of surface cells (eave/ridge top, chimneys excluded)
  lidar_eave_m    25th percentile of surface cells
  model_top_m     base_m + height_m of the generated prism, when there is one (parapet excluded)
and classifies the roof as flat or pitched from a plane fit: a pitched roof leaves two or more planes whose ridge
stands well above the eaves. Writes a JSON report; with --write-roofs also <workspace>/city/Data/Lidar/<tile>.json.gz,
which the generator reads. Points are kept in the city's local ENU metres (world.py) with z = elevation - datum.
"""
import argparse,json,math,hashlib,time,urllib.request,datetime,gzip,sys
from pathlib import Path
import numpy as np
sys.dont_write_bytecode=True
from common import ROOT,ART,NEXT,DATA,LIDAR_CACHE,CONFIG,TILE,tile_ij,read_json,LAT,LON,EAST,NORTH,DATUM
BASE=CONFIG.get('sources',{}).get('lidar',{}).get('ept','https://s3-us-west-2.amazonaws.com/usgs-lidar-public/CA_SanFrancisco_1_B23/')   # Entwine Point Tiles root
UA='research-client/1.0 (public-domain elevation; cached single-client requests)';R=6378137.
def merc(lon,lat):return R*math.radians(lon),R*math.log(math.tan(math.pi/4+math.radians(lat)/2))
def enu(mx,my):
    lon=np.degrees(mx/R);lat=np.degrees(2*np.arctan(np.exp(my/R))-math.pi/2);return (lon-LON)*EAST,(lat-LAT)*NORTH
def get(url,path):
    if path.exists():return path.read_bytes()
    for k in range(5):
        try:
            time.sleep(.2)
            with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':UA}),timeout=300) as r:data=r.read()
            tmp=path.with_suffix('.part');tmp.write_bytes(data);tmp.replace(path);return data
        except Exception as e:print('retry',url,e,flush=True);time.sleep(3*2**k)
    raise RuntimeError('fetch failed '+url)
def fetch(box,cache,depth):
    import laspy
    (cache/'ept').mkdir(parents=True,exist_ok=True);ept=json.loads(get(BASE+'ept.json',cache/'ept/ept.json'));b=ept['bounds'];span=b[3]-b[0];hier={}
    x0,y0,x1,y1=box;c=[merc(LON+x/EAST,LAT+y/NORTH) for x in (x0,x1) for y in (y0,y1)];mx0=min(p[0] for p in c);mx1=max(p[0] for p in c);my0=min(p[1] for p in c);my1=max(p[1] for p in c)
    def hierarchy(key):hier.update(json.loads(get(BASE+'ept-hierarchy/'+key+'.json',cache/'ept'/('h-'+key+'.json'))))
    hierarchy('0-0-0-0');nodes=[]
    def walk(D,X,Y,Z):
        key=f'{D}-{X}-{Y}-{Z}'
        if key not in hier or D>depth:return
        if hier[key]==-1:hierarchy(key)
        size=span/2**D;nx=b[0]+X*size;ny=b[1]+Y*size
        if nx>mx1 or nx+size<mx0 or ny>my1 or ny+size<my0:return
        if hier[key]>0:nodes.append(key)
        for dx in (0,1):
            for dy in (0,1):
                for dz in (0,1):walk(D+1,2*X+dx,2*Y+dy,2*Z+dz)
    walk(0,0,0,0);out={k:[] for k in ('x','y','z','cls','ret','nret')};receipts=[]
    for key in nodes:
        p=cache/'ept'/(key+'.laz');data=get(BASE+'ept-data/'+key+'.laz',p);las=laspy.read(p);mx=np.asarray(las.x);my=np.asarray(las.y);keep=(mx>=mx0)&(mx<=mx1)&(my>=my0)&(my<=my1)
        receipts.append({'node':key,'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()})
        if not keep.any():continue
        ex,ny=enu(mx[keep],my[keep]);sel=(ex>=x0)&(ex<=x1)&(ny>=y0)&(ny<=y1)
        out['x'].append(ex[sel]);out['y'].append(ny[sel]);out['z'].append(np.asarray(las.z)[keep][sel]-DATUM);out['cls'].append(np.asarray(las.classification)[keep][sel]);out['ret'].append(np.asarray(las.return_number)[keep][sel]);out['nret'].append(np.asarray(las.number_of_returns)[keep][sel])
    return {k:np.concatenate(v) if v else np.zeros(0) for k,v in out.items()},receipts
def grids(pts,box):
    """1 m surface (max of non-noise returns) and bare earth (median of class 2, filled)."""
    x0,y0,x1,y1=box;w=int(math.ceil(x1-x0));h=int(math.ceil(y1-y0));ok=~np.isin(pts['cls'],[7,18]);i=np.clip(((pts['y']-y0)).astype(int),0,h-1);j=np.clip(((pts['x']-x0)).astype(int),0,w-1)
    dsm=np.full((h,w),-np.inf,np.float32);np.maximum.at(dsm,(i[ok],j[ok]),pts['z'][ok]);dsm[~np.isfinite(dsm)]=np.nan
    # Single returns are hard surfaces (roofs, paving); foliage mostly returns several echoes.
    one=ok&(pts['nret']==1);hard=np.full((h,w),-np.inf,np.float32);np.maximum.at(hard,(i[one],j[one]),pts['z'][one]);hard[~np.isfinite(hard)]=np.nan
    g=pts['cls']==2;dtm=np.full((h,w),np.nan,np.float32);order=np.lexsort((pts['z'][g],i[g]*w+j[g]));cells=(i[g]*w+j[g])[order];zs=pts['z'][g][order];u,start,count=np.unique(cells,return_index=True,return_counts=True);dtm.flat[u]=zs[start+count//2]
    from scipy import ndimage
    if np.isnan(dtm).any():
        idx=ndimage.distance_transform_edt(np.isnan(dtm),return_distances=False,return_indices=True);dtm=dtm[tuple(idx)]
    if np.isnan(dsm).any():
        idx=ndimage.distance_transform_edt(np.isnan(dsm),return_distances=False,return_indices=True);dsm=dsm[tuple(idx)]
    return dsm,dtm,hard
def roof(cells_xyz,footprint):
    """Gable or flat: a two-plane ridge ("tent") fitted over every axis against a single plane.
    Hard-surface cells only; robust (trimmed) residuals ignore chimneys and overhanging foliage."""
    x,y,z=cells_xyz.T;cx,cy=x.mean(),y.mean();X=x-cx;Y=y-cy
    def trimmed(res):
        a=np.abs(res);k=max(3,int(len(a)*.8));return float(np.sort(a)[:k].mean())
    A=np.column_stack([X,Y,np.ones_like(X)]);coef=np.linalg.lstsq(A,z,rcond=None)[0];flat=trimmed(z-A@coef)
    ring=np.asarray(footprint.exterior.coords)[:,:2]-[cx,cy];best=None
    for deg in range(0,180,5):
        t=math.radians(deg);u=np.array([math.cos(t),math.sin(t)]);n=np.array([-u[1],u[0]]);v=X*n[0]+Y*n[1];rv=ring@n
        for vc in np.linspace(rv.min()+.25*(rv.max()-rv.min()),rv.max()-.25*(rv.max()-rv.min()),7):
            B=np.column_stack([np.ones_like(v),-np.abs(v-vc)]);c=np.linalg.lstsq(B,z,rcond=None)[0];r=trimmed(z-B@c)
            if best is None or r<best[0]:best=(r,deg,float(vc),float(c[0]),float(c[1]),float(max(rv.max()-vc,vc-rv.min())))
    r,deg,vc,ridge,slope,half=best;angle=math.degrees(math.atan(max(slope,0)));rise=slope*half
    gable=slope>0 and 12<=angle<=55 and rise>=.9 and r<.6*flat and r<.45
    return {'shape':'gable' if gable else 'flat','flat_residual_m':round(flat,3),'gable_residual_m':round(r,3),'ridge_axis_deg':deg,'ridge_offset_m':round(vc,2),'ridge_m':round(ridge,2),'pitch_deg':round(angle,1),'eave_m':round(ridge-rise,2),'centroid_enu_m':[round(cx,2),round(cy,2)]}
def main():
    ap=argparse.ArgumentParser();ap.add_argument('--tile',required=True);ap.add_argument('--root',default=str(NEXT));ap.add_argument('--cache',default=str(LIDAR_CACHE));ap.add_argument('--depth',type=int,default=8);ap.add_argument('--out');ap.add_argument('--write-roofs',action='store_true',help='write ArtSource/City/Next/Data/Lidar/<tile>.json.gz for the generator');a=ap.parse_args()
    import shapely
    from shapely.geometry import shape,box as sbox,Point
    t0=time.time();root=(ROOT/a.root).resolve();cache=Path(a.cache).resolve();folder=root/a.tile;i,j=tile_ij(a.tile);ox,oy=i*TILE,j*TILE;bx=(ox-20,oy-20,ox+TILE+20,oy+TILE+20)
    gpath=cache/f'grid2-{a.tile}-d{a.depth}.npz'
    if gpath.exists():g=np.load(gpath);dsm,dtm,hard=g['dsm'],g['dtm'],g['hard'];receipts=json.loads(str(g['receipts']))
    else:
        pts,receipts=fetch(bx,cache,a.depth);dsm,dtm,hard=grids(pts,bx);np.savez_compressed(gpath,dsm=dsm,dtm=dtm,hard=hard,receipts=json.dumps(receipts),box=np.array(bx),points=len(pts['x']))
    src={f['id']:f for f in read_json(DATA/'Tiles'/(a.tile+'.json.gz'))['layers'].get('buildings',[])};rows=[]
    # With a generated package the generated heights are compared too; without one (citybuild's order: roofs before
    # the first generation) every source footprint of the tile is measured and the model columns stay empty.
    arch={r['id']:r for r in read_json(folder/'architecture.json.gz') if 'base_m' in r} if (folder/'architecture.json.gz').exists() else {ident:{'archetype':None} for ident in src}
    yy,xx=np.mgrid[0:dsm.shape[0],0:dsm.shape[1]];cx=xx+bx[0]+.5;cy=yy+bx[1]+.5
    for ident,r in arch.items():
        f=src.get(ident)
        if not f:continue
        g=shapely.make_valid(shape(f['geometry']));inner=g.buffer(-.6)
        if inner.is_empty or not sbox(ox,oy,ox+TILE,oy+TILE).contains(g.representative_point()):continue
        b=inner.bounds;i0=max(0,int(b[1]-bx[1]));i1=min(dsm.shape[0],int(b[3]-bx[1])+1);j0=max(0,int(b[0]-bx[0]));j1=min(dsm.shape[1],int(b[2]-bx[0])+1)
        if i1<=i0 or j1<=j0:continue
        sx=cx[i0:i1,j0:j1].ravel();sy=cy[i0:i1,j0:j1].ravel();inside=shapely.contains_xy(inner,sx,sy)
        if inside.sum()<6:continue
        z=dsm[i0:i1,j0:j1].ravel()[inside];zh=hard[i0:i1,j0:j1].ravel()[inside];ground=float(np.median(dtm[i0:i1,j0:j1].ravel()[inside]));top=float(np.percentile(z,95));eave=float(np.percentile(z,25))
        good=np.isfinite(zh)&(zh>ground+2.0);poly=max(getattr(inner,'geoms',[inner]),key=lambda q:q.area)
        rows.append({'id':ident,'archetype':r['archetype'],'cells':int(inside.sum()),'source_height_m':f['properties']['height_m'],'height_source':f['properties'].get('height_source'),'model_base_m':round(r['base_m'],2) if 'base_m' in r else None,'model_top_m':round(r['base_m']+r['height_m'],2) if 'base_m' in r else None,'lidar_ground_m':round(ground,2),'lidar_top_m':round(top,2),'lidar_eave_m':round(eave,2),'top_error_m':round(r['base_m']+r['height_m']-top,2) if 'base_m' in r else None,'hard_cells':int(good.sum()),'hard_fraction':round(float(good.sum())/float(inside.sum()),3),'roof_m':round(float(np.median(zh[good])),2) if good.sum() else None,**(roof(np.column_stack([sx[inside][good],sy[inside][good],zh[good]]),poly) if good.sum()>=8 else {'shape':'unknown'})})
    err=np.array([r['top_error_m'] for r in rows if r['top_error_m'] is not None]);pitched=[r for r in rows if r['shape']=='gable']
    summary={'tile':a.tile,'buildings_compared':len(rows),'top_error_median_m':round(float(np.median(err)),2) if len(err) else None,'top_error_abs_p90_m':round(float(np.percentile(np.abs(err),90)),2) if len(err) else None,'over_2m_low':int((err<-2).sum()),'over_2m_high':int((err>2).sum()),'lidar_gable':len(pitched),'lidar_flat':sum(r['shape']=='flat' for r in rows),'lidar_unknown':sum(r['shape']=='unknown' for r in rows),'source':'USGS 3DEP lidar point cloud (public domain), '+BASE,'depth':a.depth,'nodes':len(receipts),'seconds':round(time.time()-t0,1)}
    if a.write_roofs:
        # Per-building roof evidence the generator reads (a2_architecture.lidar_roofs). Height fields are absolute local
        # metres; axis is the ENU bearing of the ridge (degrees from east toward north).
        keep=['shape','eave_m','ridge_m','ridge_axis_deg','ridge_offset_m','centroid_enu_m','pitch_deg','gable_residual_m','flat_residual_m','lidar_top_m','lidar_ground_m','hard_cells','hard_fraction','roof_m']
        doc={'schema':'citybuild-lidar-roofs/1','tile':a.tile,'source':summary['source'],'method':'USGS 3DEP single-return 1 m surface inside each footprint shrunk 0.6 m; two-plane ridge fit over 36 axes against one plane (f6_lidar.py)','octree_depth':a.depth,'buildings':{r['id']:{k:r[k] for k in keep if k in r} for r in rows if r['shape']!='unknown'}}
        from common import write_json
        write_json(NEXT/'Data/Lidar'/(a.tile+'.json.gz'),doc);print('ROOFS',a.tile,len(doc['buildings']),flush=True)
    out=Path(a.out) if a.out else cache/f'compare-{a.tile}.json';out.parent.mkdir(parents=True,exist_ok=True);out.write_text(json.dumps({'summary':summary,'buildings':rows},indent=1));print(json.dumps(summary),flush=True)
if __name__=='__main__':main()

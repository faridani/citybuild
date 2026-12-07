"""Check exported paint vertices and centroids against actual transport planes."""
import argparse
import numpy as np
import shapely
from shapely.strtree import STRtree
from common import *
from drape_markings import triangles

def check(tile,output_root=None):
    folder=Path(output_root or LEGACY_TILES)/tile;manifest=read_json(folder/'manifest.json')
    if 'markings' not in manifest['near_roles']:return {'tile':tile,'empty':True}
    parts=[]
    for material,v in triangles(folder/'transport.glb.gz'):
        if material not in ['asphalt','concrete']:continue
        normal=np.cross(v[:,1]-v[:,0],v[:,2]-v[:,0]);parts.append(v[normal[:,2]>.01*np.linalg.norm(normal,axis=1)])
    road=np.concatenate(parts);normal=np.cross(road[:,1]-road[:,0],road[:,2]-road[:,0]);slope=-normal[:,:2]/normal[:,2,None];constant=road[:,0,2]-(slope*road[:,0,:2]).sum(axis=1);tree=STRtree(shapely.polygons(road[:,:,:2]));count=missing=0;worst=0.
    for material,v in triangles(folder/'markings.glb.gz'):
        points=np.concatenate([v.reshape(-1,3),v.mean(axis=1)]);lift=.012 if material=='rail' else .002
        # Two independently rounded float32 XY coordinates near a 500 m tile
        # edge can differ by more than 20 micrometres diagonally.
        pairs=tree.query(shapely.points(points[:,:2]),predicate='dwithin',distance=.00005);ix,ri=pairs
        error=np.abs(points[ix,2]-(points[ix,:2]*slope[ri]).sum(axis=1)-constant[ri]-lift);best=np.full(len(points),np.inf);np.minimum.at(best,ix,error)
        missing+=int(np.isinf(best).sum());worst=max(worst,float(best[np.isfinite(best)].max(initial=0)));count+=len(points)
    return {'tile':tile,'samples':count,'uncovered_samples':missing,'max_height_error_m':worst,'passed':missing==0 and worst<.0001}

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--all',action='store_true',dest='all_tiles');a=p.parse_args();names=[t['id'] for t in read_json(DATA/'index.json')['tiles']] if a.all_tiles else pilot();results=[check(t) for t in names];result={'tiles':results,'samples':sum(r.get('samples',0) for r in results),'max_height_error_m':max(r.get('max_height_error_m',0) for r in results),'failures':[r['tile'] for r in results if not r.get('passed',r.get('empty',False))]};write_json(DATA/'validation-paint.json',result,True);print(dumps(result,True));raise SystemExit(bool(result['failures']))

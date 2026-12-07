"""Check actual exported old-world seam segments, not only height-function samples."""
import argparse
import numpy as np
from common import *
from drape_markings import triangles
from height import Height

def validate(names=None,output_root=None,report_path=None):
    if PROT<=0:return {'failures':[],'tiles':[],'note':'No protected square configured'}
    height=Height();results=[]
    for tile in (names if names is not None else pilot()):
        folder=Path(output_root or LEGACY_TILES)/tile;m=read_json(folder/'manifest.json');origin=np.asarray(m['origin_enu_m'])
        for role in ['terrain','far']:
            path=folder/(role+'.glb.gz')
            if not path.exists():continue
            count=0;worst=0.
            for mat,v in triangles(path):
                if mat not in ['earth','lawn','sand']:continue
                v=v+origin
                for axis in [0,1]:
                  for edge in [-750,750]:
                    for a,b in [(0,1),(1,2),(2,0)]:
                        mask=(abs(v[:,a,axis]-edge)<1e-5)&(abs(v[:,b,axis]-edge)<1e-5)&(abs(v[:,a,1-axis])<=750)&(abs(v[:,b,1-axis])<=750);start=v[mask,a];end=v[mask,b]
                        if not len(start):continue
                        for t in [0,.25,.5,.75,1]:
                            p=start*(1-t)+end*t;worst=max(worst,float(abs(p[:,2]-height.original(p[:,0],p[:,1])).max()));count+=len(p)
            results.append({'tile':tile,'role':role,'samples':count,'max_error_m':worst})
    result={'checks':results,'samples':sum(r['samples'] for r in results),'max_error_m':max(r['max_error_m'] for r in results),'float32_tolerance_m':.00002,'failures':[r['tile']+'/'+r['role'] for r in results if r['max_error_m']>.00002]};write_json(report_path or DATA/'validation-legacy-mesh.json',result,True);print(dumps(result,True));return result

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--all',action='store_true',dest='all_tiles');a=p.parse_args();names=[t['id'] for t in read_json(DATA/'index.json')['tiles']] if a.all_tiles else None;raise SystemExit(bool(validate(names)['failures']))

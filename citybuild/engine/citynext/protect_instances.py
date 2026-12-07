"""Final library-aware protection pass; never let prop bounds enter the old world."""
import argparse,itertools,math
import numpy as np
from common import *

def bounds(asset):
    if 'dimensions_m' in asset:
        x,y,z=asset['dimensions_m'];return [-x/2,-y/2,0],[x/2,y/2,z]
    if 'bounds_gltf_m' in asset.get('stats',{}):
        a,b=asset['stats']['bounds_gltf_m'];return [a[0],-b[2],a[1]],[b[0],-a[2],b[1]]
    # Invented lettering is fitted inside its measured board width.
    return [-1.225,-.05,0],[1.225,.05,.4]

def overlaps(record,asset):
    lo,hi=bounds(asset);corners=np.array(list(itertools.product(*zip(lo,hi))),float)*record['scale'];yaw=math.radians(record['yaw_degrees_enu']);pitch=math.radians(record.get('pitch_degrees_enu',0));co,si=math.cos(yaw),math.sin(yaw);cp,sp=math.cos(pitch),math.sin(pitch)
    rotate=np.array([[co,-si,0],[si,co,0],[0,0,1]])@np.array([[cp,0,-sp],[0,1,0],[sp,0,cp]]);corners=corners@rotate.T+record['position_enu_m'];mn=corners.min(axis=0);mx=corners.max(axis=0)
    return bool(PROT>0 and mx[0]>-PROT and mn[0]<PROT and mx[1]>-PROT and mn[1]<PROT)

def protect(tile,output_root=None):
    import collections
    folder=Path(output_root or LEGACY_TILES)/tile;manifest=read_json(folder/'manifest.json');lib=read_json(LIBRARY/'manifest.json')['assets'];records=read_json(folder/'instances.json.gz');kept=[];removed=[]
    for r in records:
        if overlaps(r,lib[r['asset']]):removed.append({'id':r['id'],'asset':r['asset'],'reason':'Conservative transformed asset bounds intersect protected original world'})
        else:kept.append(r)
    exclusions=folder/'instance-exclusions.json';previous=read_json(exclusions) if exclusions.exists() and manifest.get('instance_protection') else [];by_id={r['id']:r for r in previous+removed};write_json(exclusions,list(by_id.values()),True)
    write_json(folder/'instances.json.gz',kept);manifest['stats']['instances']=dict(collections.Counter(r['asset'] for r in kept));manifest['instance_protection']={'script_sha256':sha(Path(__file__)),'library_manifest_sha256':sha(LIBRARY/'manifest.json'),'excluded_count':len(by_id)};manifest['files']=sorted(set(manifest['files']+['instance-exclusions.json']));write_json(folder/'manifest.json',manifest,True)
    return {'tile':tile,'removed_this_pass':len(removed),'remaining':len(kept),'excluded':len(by_id)}

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--tile');a=p.parse_args();results=[protect(t) for t in ([a.tile] if a.tile else pilot())];write_json(DATA/'instance-protection.json',results,True);print(dumps(results,True))

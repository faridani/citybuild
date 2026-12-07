"""Remove empty tile clips and give split road parts distinct deterministic IDs."""
import argparse,collections
import numpy as np
from common import *

def finalize(tile,output_root=None):
    folder=Path(output_root or LEGACY_TILES)/tile;m=read_json(folder/'manifest.json');path=folder/'roads.json.gz';prior=m.get('graph_finalization',{});script=sha(Path(__file__))
    if prior.get('script_sha256')==script and prior.get('output_sha256')==sha(path):return {'tile':tile,'cached':True}
    graph=read_json(path);kept=[];removed=[]
    for r in graph['roads']:
        points=np.asarray(r['points_enu_m'],float)
        if len(points)<2 or np.linalg.norm(np.diff(points[:,:2],axis=0),axis=1).sum()<1e-6:removed.append({'id':r['id'],'source_id':r['source_id'],'reason':'Empty or zero-length tile/protected-square clip'});continue
        if not np.isfinite(points).all():raise ValueError('Nonfinite road points: '+tile+' '+r['id'])
        reason=None
        if r.get('landmark_owner'):
            kept.append(r);continue
        if r['landmark_reserved']:reason='Bespoke landmark geometry reserved'
        elif r['tunnel']:reason='Tunnel depth, bore and portals unfinished'
        elif r['bridge']:reason='Bridge clearance/profile inferred; review required'
        elif r['class']=='steps':reason='Individual stair risers and landings unfinished'
        elif r['layer'] or r['tags'].get('covered') in ['yes','building_passage']:reason='Layered/covered alignment requires structure review'
        elif r['source_id']=='osm/way/402111597':reason='Crooked Lombard block: grade, retaining walls and stair terraces require bespoke engineering'
        r['runtime_traversal_allowed']=reason is None;r['geometry_review_reason']=reason
        kept.append(r)
    counts=collections.Counter(r['id'] for r in kept);parts=collections.Counter();renamed=0
    for r in kept:
        original=r['id']
        if counts[original]>1:r['id']=original+'/clip/'+str(parts[original]);parts[original]+=1;renamed+=1
    if len({r['id'] for r in kept})!=len(kept):raise ValueError('Duplicate road part IDs: '+tile)
    exclusions=folder/'graph-exclusions.json';previous=read_json(exclusions) if prior and exclusions.exists() else [];write_json(exclusions,previous+removed,True);graph['roads']=kept;write_json(path,graph)
    m['stats']['road_count']=len(kept);m['graph_finalization']={'script_sha256':script,'output_sha256':sha(path),'empty_parts_removed':len(previous)+len(removed),'split_parts_renamed':prior.get('split_parts_renamed',0)+renamed};m['files']=sorted(set(m['files']+['graph-exclusions.json']));write_json(folder/'manifest.json',m,True)
    return {'tile':tile,**m['graph_finalization'],'road_count':len(kept)}

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--tile');a=p.parse_args();results=[finalize(t) for t in ([a.tile] if a.tile else pilot())];write_json(DATA/'graph-finalization.json',results,True);print(dumps(results,True))

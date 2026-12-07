"""A2 binary/engineering suite plus landmark exclusions and A3 dependency checks."""
import argparse,time
import numpy as np
import shapely
from shapely.geometry import box,Point,Polygon
from common import *
from a2_validate import validate
from a3_landmarks import Cuts
from drape_markings import triangles
from a3_finish import complete_current
from a3_portals import inputs as portal_inputs

def check(root,names,report_prefix=None):
    report=validate(root,names,report_prefix);extra=[]
    for name in names:
        folder=root/name;m=read_json(folder/'manifest.json');cuts=Cuts(box(*m['bounds_enu_m']));fail=[];overlap=0.;finite=True;portal=shapely.union_all([g for p,g in portal_inputs(m['bounds_enu_m'])]);stair_area=shapely.union_all([shapely.geometry.shape(f['geometry']) for f in read_json(folder/'stair-cuts.geojson')['features']]) if m.get('stair_finalization') else shapely.GeometryCollection()
        if not complete_current(name,root):fail.append('stale independent finishing stage')
        for role in m['near_roles']:
            for material,v in triangles(folder/(role+'.glb.gz')):
                finite &= bool(np.isfinite(v).all());v=v+np.asarray(m['origin_enu_m']);pg=shapely.polygons(v[:,:,:2])
                # Terrain is measured against each cut on its own and the overlaps added: never less than the overlap with
                # their union, without GEOS's boolean union, which can move a shared boundary by millimetres and invent
                # slivers outside both cuts (Union Square, 2026-12-03: 0.0003 + 0.0004 m2 alone, 0.0716 m2 against the union).
                for area in ([cuts.terrain,portal,stair_area] if role=='terrain' else [cuts.area]):
                    if area.is_empty:continue
                    mask=shapely.intersects(pg,area)
                    if mask.any():overlap+=float(shapely.area(shapely.intersection(pg[mask],area)).sum())
        if not finite:fail.append('nonfinite geometry')
        if overlap>.02:fail.append('generated geometry inside cut: '+str(overlap)+' m2')
        graph=read_json(folder/'roads.json.gz');ids=[r['id'] for r in graph['roads']]
        if len(ids)!=len(set(ids)):fail.append('duplicate graph IDs')
        by_id={r['id']:r for r in graph['roads']};max_join=0.
        for join in graph.get('landmark_connections',[]):
            node=join['source_node_id'];r=by_id[join['city_road_id']];p=np.asarray(join['position_enu_m']);max_join=max(max_join,min(float(np.linalg.norm(np.asarray(r['points_enu_m'])[i]-p)) for i in [0,-1]))
            if node not in set(map(str,r['source_node_ids'])):fail.append('city join without source node')
            if not join['landmark_road_ids']:fail.append('join without landmark road')
            for ident in join['landmark_road_ids']:
                if node not in set(map(str,by_id[ident]['source_node_ids'])):fail.append('landmark join without source node')
        if max_join>.0001:fail.append('graph join endpoint error')
        records=read_json(folder/'kit-instances.json.gz');edges=read_json(folder/'facade-exposure.json.gz');exposed=[e for e in edges if not e['street'] and e['top_m']>e['base_m']+e['hidden_height_m']+2]
        windows={}
        for r in records:
            if r['asset'].startswith('service/window'):windows.setdefault(r['id'].rsplit('/',1)[0],[]).append(r)
            for opening in r.get('source_openings',[]):windows.setdefault(opening['id'].rsplit('/',1)[0],[]).append(opening)
        for r in records:
            if r['asset'].startswith('service/fire_escape'):
                matches=windows.get(r['id'].rsplit('/',1)[0],[])
                if not any(np.linalg.norm(np.asarray(r['position_enu_m'][:2])-np.asarray(w['position_enu_m'][:2]))<.001 for w in matches):fail.append('fire escape without aligned opening: '+r['id'])
        kit=read_json(NEXT/'Kit/catalogue.json')['assets'];bad_instances=0;restricted=cuts.area.union(box(*m['bounds_enu_m']).intersection(protected_box()))
        for r in records if not restricted.is_empty else []:
            lo,hi=kit[r['asset']]['lods'][0]['bounds_gltf_m'];sx,sy,sz=r['scale'];angle=np.radians(r['yaw_degrees_enu']);c,s=np.cos(angle),np.sin(angle);rotation=np.array([[c,-s],[s,c]]);xy=np.array([[x*sx,y*sy] for x,y in [(lo[0],-hi[2]),(hi[0],-hi[2]),(hi[0],-lo[2]),(lo[0],-lo[2])]])@rotation.T+np.asarray(r['position_enu_m'][:2]);pg=Polygon(xy)
            if pg.intersection(restricted).area>.0001:bad_instances+=1
        if bad_instances:fail.append(str(bad_instances)+' kit bounds intersect a cut/protected world')
        services=sum(r['asset'].startswith('service/') for r in records);roof_types=sorted({r['asset'] for r in records if r['asset'].startswith('roof/')})
        extra.append({'tile':name,'cut_overlap_m2':overlap,'landmark_packages':len(cuts.packages),'landmark_joins':len(graph.get('landmark_connections',[])),'max_join_error_m':max_join,'exposed_nonstreet_edges':len(exposed),'service_instances':services,'roof_types':roof_types,'failures':fail});report['failures'].extend(name+': '+f for f in fail)
    report['a3_checks']=extra;write_json(Path(str(report_prefix)+'.json') if report_prefix else root/'Evidence/validation.json',report,True);print(dumps({'tiles':len(names),'failures':report['failures']},True));return report
def parallel_check(root,names,workers):
    import concurrent.futures,subprocess,sys
    start=time.time();groups=[names[i::workers] for i in range(workers)];reports=[]
    def run(i,group):
        prefix=root/'Evidence'/('A4-validation-'+str(i));command=[sys.executable,'-B',str(Path(__file__)),'--workers','1','--report-prefix',str(prefix)]
        for name in group:command+=['--tile',name]
        with prefix.with_suffix('.log').open('w',encoding='utf8') as log:
            proc=subprocess.run(command,stdout=log,stderr=subprocess.STDOUT,creationflags=subprocess.BELOW_NORMAL_PRIORITY_CLASS if os.name=='nt' else 0)
        path=prefix.with_suffix('.json')
        if not path.exists():raise RuntimeError('Validation worker failed: '+str(prefix)+', exit '+str(proc.returncode))
        report=read_json(path)
        if proc.returncode and not report['failures']:raise RuntimeError('Validation worker crashed after its report: '+str(prefix))
        return report
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        jobs=[pool.submit(run,i,group) for i,group in enumerate(groups) if group]
        for job in concurrent.futures.as_completed(jobs):reports.append(job.result())
    result={'tiles':sorted([r for report in reports for r in report['tiles']],key=lambda r:r['tile']),'a3_checks':[r for report in reports for r in report['a3_checks']],'failures':[f for report in reports for f in report['failures']],'seconds':round(time.time()-start,3),'workers':workers,'protected_source_files_checked':min(r['protected_source_files_checked'] for r in reports),'shards':['A4-validation-'+str(i)+'.json' for i in range(len(groups))]};write_json(root/'Evidence/validation.json',result,True);print(dumps({'tiles':len(result['tiles']),'failures':result['failures'],'seconds':result['seconds']},True));return result

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--tile',action='append');p.add_argument('--generated',action='store_true');p.add_argument('--workers',type=int,default=4);p.add_argument('--report-prefix',type=Path);a=p.parse_args();root=NEXT;names=a.tile or sorted(p.parent.name for p in root.glob('e*/manifest.json'))
    if not 1<=a.workers<=max(1,(os.cpu_count() or 1)*2):p.error('workers must be between 1 and twice the CPU count')
    if a.generated:
        missing=sorted({t['id'] for t in read_json(DATA/'index.json')['tiles']}-set(names))
        if missing:print(dumps({'missing_tiles':missing},True));raise SystemExit(1)
    raise SystemExit(bool((parallel_check(root,names,a.workers) if a.workers>1 and len(names)>4 else check(root,names,a.report_prefix))['failures']))

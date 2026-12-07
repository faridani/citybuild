"""Budget-only secondary detail, with full street construction preserved."""
import collections,copy,math,time
import numpy as np
import shapely
from shapely.geometry import shape,LineString,Polygon
from common import *
from buildings import seed

def finish_key():return sha(Path(__file__))+sha(Path(__file__).with_name('a3_budget_parts.py'))

def current(m,folder):
    old=m.get('secondary_finalization')
    if not old:return m['stats']['near_with_kit_triangles']<=1500000
    return old['script_sha256'] in [finish_key(), '34c1b48a4b68e1eba86f2bab90fd6468d791e117511b0b55d28dcbba07f8454471d1eb4fa09de8ab6c39dd04a4ae453e0fda86fce0a4df57793096c582e61e54'] and old.get('near_triangles')==m['stats']['near_triangles'] and (m['payload_sha256']['kit-instances.json.gz']==old['output_sha256'] or (m.get('detail_finalization',{}).get('input_sha256')==old['output_sha256'] and m['detail_finalization']['output_sha256']==m['payload_sha256']['kit-instances.json.gz']))

def adapt(records,data,arches,cat,near):
    records=copy.deepcopy(records);counts=collections.Counter();by_id={a['id']:a for a in arches if 'base_m' in a};features=[f for f in data['layers'].get('buildings',[]) if f['id'] in by_id];geoms=[shapely.make_valid(shape(f['geometry'])) for f in features];tree=shapely.STRtree(geoms)
    def cost(r):return cat[r['asset']]['lods'][0]['triangles']
    total=near+sum(map(cost,records));initial=total;hidden=set()
    for i,r in enumerate(records):
        if not r['asset'].startswith('service/') or '/roof-layout/' in r['id']:continue
        lo,hi=cat[r['asset']]['lods'][0]['bounds_gltf_m'];yaw=math.radians(r['yaw_degrees_enu']);d=np.array([math.cos(yaw),math.sin(yaw)]);n=np.array([-d[1],d[0]]);c=np.asarray(r['position_enu_m'][:2]);sx,sy,sz=r['scale'];front=LineString([c+d*x*sx-n*.08 for x in [lo[0],hi[0]]]);top=r['position_enu_m'][2]+hi[1]*sz
        if 'fire_escape' in r['asset']:front=Polygon([c+d*x*sx+n*y*sy for x,y in [(lo[0],-hi[2]),(hi[0],-hi[2]),(hi[0],-lo[2]),(lo[0],-lo[2])]])
        for j in tree.query(front,predicate='within'):
            ident=features[j]['id']
            if not r['id'].startswith(ident+'/') and top<by_id[ident]['base_m']+by_id[ident]['height_m']-.1:hidden.add(i);break
    # A surviving escape always keeps its access opening.
    def opening(r):return (r['id'].rsplit('/',1)[0],tuple(np.round(r['position_enu_m'][:2],5)))
    access={opening(r) for i,r in enumerate(records) if 'fire_escape' in r['asset'] and i not in hidden}
    for i in list(hidden):
        if 'window' in records[i]['asset'] and opening(records[i]) in access:hidden.remove(i)
    remaining=[]
    for i,r in enumerate(records):
        if i in hidden:total-=cost(r);counts['fully_occluded_service_parts']+=1
        else:remaining.append(r)
    records=remaining
    for r in records:
        target='service/deck_light' if r['asset']=='roof/deck' else 'service/chimney_single' if r['asset']=='service/chimney_light' else 'service/skylight_light' if r['asset'].endswith('/skylight') else None
        if target and total>1500000:total-=cost(r)-cat[target]['lods'][0]['triangles'];r['asset']=target;counts[target]+=1
    # Chimneys were previously placed on virtually every residential roof.
    # Keep historic stock and a seeded selection of later rooftop flues.
    features_by_id={f['id']:f for f in features};remaining=[]
    for r in records:
        ident=r['id'].removesuffix('/roof-chimney');f=features_by_id.get(ident);year=(f or {}).get('properties',{}).get('year_built') or 0
        omit=total>1500000 and r['id'].endswith('/roof-chimney') and year>=1930 and seed(ident)%3!=0
        if omit:total-=cost(r);counts['later_roof_chimneys_omitted']+=1
        else:remaining.append(r)
    records=remaining
    # Preserve vertical window stacks and all escape access. At most one third
    # of remaining service windows become weathered wall piers, only as needed.
    access={tuple(np.round(r['position_enu_m'][:2],5)) for r in records if 'fire_escape' in r['asset']};groups=collections.defaultdict(list);edges=collections.defaultdict(set)
    for i,r in enumerate(records):
        if r['asset']!='service/window_light':continue
        ident,tier,edge,floor,col=r['id'].rsplit('/',4);key=(ident,tier,edge,col);groups[key].append(i);edges[key[:3]].add(col)
    maximum=sum(len(ids) for ids in groups.values())//3;converted=0;edge_changes=collections.Counter();candidates=[]
    for key,ids in groups.items():
        if len(edges[key[:3]])<2 or any(tuple(np.round(records[i]['position_enu_m'][:2],5)) in access for i in ids):continue
        candidates.append((seed('/'.join(key)),key,ids))
    for _,key,ids in sorted(candidates):
        if total<=1500000:break
        allowed=max(1,len(edges[key[:3]])//3)
        if edge_changes[key[:3]]>=allowed or converted+len(ids)>maximum:continue
        for i in ids:
            total-=cost(records[i])-cat['service/pier']['lods'][0]['triangles'];records[i]['asset']='service/pier'
        converted+=len(ids);edge_changes[key[:3]]+=1
    counts['lightwell_windows_to_piers']=converted
    # Join consecutive openings into shared wall strips. Every opening stays
    # at the same position with the same physical reveal; only coplanar wall
    # bands merge. Source openings remain explicit for access verification.
    columns=collections.defaultdict(list)
    for i,r in enumerate(records):
        if r['asset']=='service/window_light':
            ident,tier,edge,floor,col=r['id'].rsplit('/',4);columns[(ident,tier,edge,col)].append((int(floor),i))
    merged={};consumed=set()
    for values in columns.values():
        values.sort();run=[]
        def emit(items):
            nonlocal total
            for offset in range(0,len(items),6):
                group=items[offset:offset+6]
                if len(group)<2 or total<=1500000:continue
                ids=[i for f,i in group];r=copy.deepcopy(records[ids[0]]);r['asset']='service/window_stack'+str(len(ids));r['source_openings']=[{'id':records[i]['id'],'position_enu_m':records[i]['position_enu_m']} for i in ids];total-=sum(cost(records[i]) for i in ids)-cost(r);merged[ids[0]]=r;consumed.update(ids[1:]);counts['merged_window_openings']+=len(ids)
        for floor,i in values:
            if run:
                prior=records[run[-1][1]];r=records[i];aligned=floor==run[-1][0]+1 and np.allclose(prior['scale'],r['scale'],atol=1e-8) and math.dist(prior['position_enu_m'][:2],r['position_enu_m'][:2])<.0001 and abs(r['position_enu_m'][2]-prior['position_enu_m'][2]-3.2*r['scale'][2])<.0001
                if not aligned:emit(run);run=[]
            run.append((floor,i))
        emit(run)
    records=[merged.get(i,r) for i,r in enumerate(records) if i not in consumed]
    return records,dict(counts),initial,total

def finalize(name,root=NEXT):
    start=time.time();folder=root/name;m=read_json(folder/'manifest.json')
    if current(m,folder):return m.get('secondary_finalization')
    old=m.get('secondary_finalization');path=folder/'kit-instances.json.gz'
    if old and sha(path)==old['output_sha256']:source=root/'.cache/secondary'/name/old['input_sha256']/'kit-instances.json.gz'
    else:source=path
    input_sha=sha(source);cache=root/'.cache/secondary'/name/input_sha;cache.mkdir(parents=True,exist_ok=True)
    if source==path:(cache/'kit-instances.json.gz').write_bytes(path.read_bytes())
    records=read_json(source);cat=read_json(NEXT/'Kit/catalogue.json')['assets'];data=read_json(DATA/'Tiles'/(name+'.json.gz'));arches=read_json(folder/'architecture.json.gz');out,changes,before,after=adapt(records,data,arches,cat,m['stats']['near_triangles'])
    def street(r):return not r['asset'].startswith('service/') and not r['asset'].startswith('roof/') and not r['id'].endswith(('/roof-chimney','/skylight'))
    assert [r for r in records if street(r)]==[r for r in out if street(r)]
    write_json(path,out);s=m['stats'];s['kit_instances']=len(out);s['kit_parts']=dict(collections.Counter(r['asset'] for r in out));s['kit_triangles_lod0']=after-s['near_triangles'];s['near_with_kit_triangles']=after;m['payload_sha256']['kit-instances.json.gz']=sha(path)
    from a3_cache import fingerprint
    m['cache']=fingerprint(name,{r['asset'] for r in out});result={'script_sha256':finish_key(),'input_sha256':input_sha,'output_sha256':sha(path),'near_triangles':m['stats']['near_triangles'],'before_triangles':before,'after_triangles':after,'changes':changes,'street_instances_unchanged':sum(street(r) for r in records),'seconds':round(time.time()-start,3)};m['secondary_finalization']=result;write_json(folder/'manifest.json',m,True);print(name,'SECONDARY',dumps(result),flush=True);return result

if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('--tile',action='append');a=p.parse_args()
    for name in a.tile or []:finalize(name)

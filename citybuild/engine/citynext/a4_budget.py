"""Bounded authored facade detail; count the actual replacement LOD0 geometry."""
import copy,collections
from common import *
PARTS=['cornice','roof_front','bay','porch','window']
PANE_WINDOWS=frozenset(k+'/window' for k in ['infill','midcentury','sunset_bay','sunset_stucco'])

def pane_savings(cat,counts):
    """These existing LOD1s omit only the curtain quad behind an opaque pane."""
    import numpy as np
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    from validate import glb
    saved=0
    for k in sorted(PANE_WINDOWS):
        if not counts.get(k):continue
        versions=[]
        for key in (k,'a4/'+k):
            doc,arr=glb(NEXT/'Kit'/cat[key]['lods'][0]['file']);surfaces={}
            for mesh in doc['meshes']:
                for prim in mesh['primitives']:
                    mat=doc['materials'][prim['material']];role=mat['name']
                    if role in surfaces:raise ValueError('Repeated pane material '+k)
                    if role=='glass' and (mat.get('alphaMode','OPAQUE')!='OPAQUE' or mat.get('extensions') or mat['pbrMetallicRoughness']['baseColorFactor'][3]!=1):raise ValueError('Expected opaque glazing '+k)
                    ix=arr(prim['indices']).ravel()
                    surfaces[role]=np.concatenate([arr(prim['attributes'][a])[ix] for a in ['POSITION','NORMAL','TEXCOORD_0','TEXCOORD_1']],axis=1)
            versions.append(surfaces)
        full,light=versions;curtain=full.pop('curtain')[:,:3];pane=full['glass'][:,:3]
        # glTF Z points out of the elevation. The curtain lies wholly inside
        # the rectangular aperture, behind both triangles of its flat glazing.
        aperture=unary_union([Polygon(v[:,:2]) for v in pane.reshape(-1,3,3)])
        if (len(curtain)!=6 or len(pane)!=6 or np.ptp(pane[:,2])!=0 or curtain[:,2].max()>=pane[:,2].min()
            or not (curtain[:,:2].min(0)>pane[:,:2].min(0)).all() or not (curtain[:,:2].max(0)<pane[:,:2].max(0)).all()
            or not all(aperture.contains(Polygon(v[:,:2])) for v in curtain.reshape(-1,3,3))
            or set(full)!=set(light) or any(not np.array_equal(v,light[role]) for role,v in full.items())
            or cat[k]['lods'][0]['triangles']-cat['a4/'+k]['lods'][0]['triangles']!=2):
            raise ValueError('Authored LOD changed a visible pane surface '+k)
        saved+=2*counts[k]
    return saved

def prepare():
    path=NEXT/'Kit/catalogue.json';cat=read_json(path)
    for key,asset in list(cat['assets'].items()):
        if key.startswith(('service/','roof/','a4/')) or key.rsplit('/',1)[-1] not in PARTS:continue
        if asset['lods'][1]['triangles']>=asset['lods'][0]['triangles']:continue
        replacement=copy.deepcopy(asset);replacement['lods']=[asset['lods'][1],asset['lods'][1],asset['lods'][2]];replacement['source_asset']=key;replacement['source_lod']=1;cat['assets']['a4/'+key]=replacement
    write_json(path,cat,True);return cat['assets']

def adapt(records,cat,total,target,allowed=None):
    out=copy.deepcopy(records);changes=[]
    for part in PARTS:
        for r in out:
            old=r['asset'];new='a4/'+old
            if total<=target:break
            if old.rsplit('/',1)[-1]!=part or new not in cat or (allowed is not None and old not in allowed):continue
            saving=cat[old]['lods'][0]['triangles']-cat[new]['lods'][0]['triangles']
            if saving<=0:continue
            r['asset']=new;total-=saving;changes.append({'id':r['id'],'from':old,'to':new,'triangles_saved':saving})
    return out,changes,total

def finalize(name,root,target=1500000,allowed=None):
    folder=root/name;m=read_json(folder/'manifest.json');path=folder/'kit-instances.json.gz';records=read_json(path);cat=read_json(NEXT/'Kit/catalogue.json')['assets'];before=m['stats']['near_with_kit_triangles'];out,changes,total=adapt(records,cat,before,target,allowed)
    if total>target:raise ValueError(name+': insufficient authored detail reductions')
    input_hash=sha(path);write_json(path,out);s=m['stats'];s['near_with_kit_triangles']=total;s['kit_triangles_lod0']=total-s['near_triangles'];s['kit_parts']=dict(collections.Counter(r['asset'] for r in out));m['payload_sha256'][path.name]=sha(path)
    m['detail_finalization']={'script_sha256':sha(Path(__file__)),'input_sha256':input_hash,'output_sha256':sha(path),'before_triangles':before,'after_triangles':total,'target':target,'substitutions':changes,'policy':'Authored LOD1 decoration promoted to explicit shared LOD0 prototypes; transforms, source openings, entrances, stairs and fire escapes unchanged.'}
    if allowed==PANE_WINDOWS:m['detail_finalization']['opaque_panes_only']=True
    from a3_cache import fingerprint
    m['cache']=fingerprint(name,{r['asset'] for r in out});write_json(folder/'manifest.json',m,True);return m

def current(m):
    r=m.get('detail_finalization')
    return not r or (r['script_sha256'] in (sha(Path(__file__)),'537a88652fdeebecac161f4915f1a77ca92176f2250b659d58fe59b8be73ddfe') and r['output_sha256']==m['payload_sha256']['kit-instances.json.gz'])

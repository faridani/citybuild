"""Apply explicit, package-owned terrain portal masks without flattening hills."""
import numpy as np
import shapely
from shapely.geometry import shape,box
from common import *
from mesh import Mesh
from validate import glb

def inputs(bounds):
    core=box(*bounds);selected=[]
    for path in sorted((LANDMARKS).glob('*/terrain-cut.geojson')):
        doc=read_json(path);g=shapely.union_all([shapely.make_valid(shape(f['geometry'])) for f in doc.get('features',[])])
        if g.intersects(core):selected.append((path,g.intersection(core)))
    return selected

def key(bounds):return {'script_sha256':sha(Path(__file__)),'masks':{p.relative_to(ROOT).as_posix():sha(p) for p,g in inputs(bounds)}}

def current(m):
    fresh=key(m['bounds_enu_m']);old=m.get('portal_finalization')
    if old is None:return not fresh['masks']
    return old['dependency']==fresh

def finalize(name,root=NEXT):
    from a2_architecture import register_palette
    from a3_landmarks import trim_mesh
    register_palette();folder=root/name;m=read_json(folder/'manifest.json');fresh=key(m['bounds_enu_m']);old=m.get('portal_finalization');selected=inputs(m['bounds_enu_m'])
    if old and old['dependency']==fresh:return old
    if not selected and not old:return None
    if m.get('adaptive_finalization'):
        a=m['adaptive_finalization'];cache=root/'.cache/adaptive'/name/a['source_cache_key'];original=read_json(cache/'manifest.json')
        for file in ['terrain.glb.gz','architecture.glb.gz','kit-instances.json.gz']:
            if (cache/file).exists():(folder/file).write_bytes((cache/file).read_bytes())
        m['stats']=original['stats'];m['cache']=original['cache'];m.pop('adaptive_finalization')
    cache=root/'.cache/portals'/name;cache.mkdir(parents=True,exist_ok=True);path=folder/'terrain.glb.gz'
    if not old:
        if path.exists():(cache/'terrain.glb.gz').write_bytes(path.read_bytes())
        write_json(cache/'stats.json',m['stats']['meshes'].get('terrain',{}),True)
    removed_area=sum(g.area for p,g in selected);before=m['stats']['meshes'].get('terrain',{}).get('triangles',0)
    if (cache/'terrain.glb.gz').exists():
        doc,arr=glb(cache/'terrain.glb.gz');mesh=Mesh(name+'-terrain',origin=m['origin_enu_m'])
        for source in doc['meshes']:
          for prim in source['primitives']:
            attrs=prim['attributes'];v=np.concatenate([arr(attrs[k]) for k in ['POSITION','NORMAL','TEXCOORD_0','TEXCOORD_1']],axis=1);ix=arr(prim['indices']).ravel();mesh.parts[doc['materials'][prim['material']]['name']].append(v[ix])
        trim_mesh(mesh,shapely.union_all([g for p,g in selected]));stats=mesh.write(path);m['stats']['meshes']['terrain']=stats;m['stats']['near_triangles']+=stats['triangles']-before;m['stats']['near_with_kit_triangles']=m['stats']['near_triangles']+m['stats']['kit_triangles_lod0']
    m['portal_finalization']={'dependency':fresh,'mask_area_m2':removed_area,'height_grid_policy':'Retained; importer applies the same explicit mask to terrain collision, then imports landmark bore collision.'};m['payload_sha256']={f:sha(folder/f) for f in m['files']};write_json(folder/'manifest.json',m,True);return m['portal_finalization']

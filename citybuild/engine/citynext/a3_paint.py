"""Reproject onto stored float32 XY after clipping; keep the 0.1 mm tolerance."""
import time
import numpy as np
import shapely
from common import *
from mesh import Mesh
from validate import glb
from validate_paint import check
from drape_markings import triangles

def current(m,folder):
    if 'markings' not in m['near_roles']:return True
    r=m.get('paint_finalization',{})
    return r.get('script_sha256') in [sha(Path(__file__)), '49208551e9265e052779d6091d6094897801693d217b115033b1b5439058b8ef'] and r.get('transport_sha256')==sha(folder/'transport.glb.gz') and r.get('output_sha256')==sha(folder/'markings.glb.gz')

def finalize(name,root=NEXT):
    from a3_budget import limit
    folder=root/name;m=read_json(folder/'manifest.json')
    if current(m,folder):return m.get('paint_finalization')
    start=time.time();before=check(name,root);path=folder/'markings.glb.gz';input_hash=sha(path);correction=0.;old_count=m['stats']['meshes']['markings']['triangles']
    if not before.get('passed',before.get('empty',False)):
        parts=[]
        for mat,v in triangles(folder/'transport.glb.gz'):
            if mat not in ['asphalt','concrete']:continue
            n=np.cross(v[:,1]-v[:,0],v[:,2]-v[:,0]);parts.append(v[n[:,2]>.01*np.linalg.norm(n,axis=1)])
        road=np.concatenate(parts);n=np.cross(road[:,1]-road[:,0],road[:,2]-road[:,0]);slope=-n[:,:2]/n[:,2,None];constant=road[:,0,2]-(slope*road[:,0,:2]).sum(axis=1);tree=shapely.STRtree(shapely.polygons(road[:,:,:2]));doc,arr=glb(path);out=Mesh(name+'-markings',origin=m['origin_enu_m'])
        for source in doc['meshes']:
          for prim in source['primitives']:
            attrs=prim['attributes'];a=np.concatenate([arr(attrs[k]) for k in ['POSITION','NORMAL','TEXCOORD_0','TEXCOORD_1']],axis=1);ix=arr(prim['indices']).ravel().reshape(-1,3);v=a[ix];mat=doc['materials'][prim['material']]['name'];lift=.012 if mat=='rail' else .002;xy=v[:,:,[0,2]].astype(float)*np.array([1,-1]);center=xy.mean(axis=1);z=v[:,:,1].mean(axis=1);pairs=tree.query(shapely.points(center),predicate='dwithin',distance=.00005);best=np.full(len(v),np.inf);chosen=np.full(len(v),-1)
            for i,j in pairs.T:
                error=abs(z[i]-(slope[j]@center[i]+constant[j]+lift))
                if error<best[i]:best[i]=error;chosen[i]=j
            if (chosen<0).any():raise ValueError('Paint face has no transport support: '+name)
            target=(xy*slope[chosen,None,:]).sum(axis=2)+constant[chosen,None]+lift
            # Rounded corners can cross a support edge even though their face
            # centroid stays on the old plane. Choose support at each stored XY.
            corner_xy=xy.reshape(-1,2);pairs=tree.query(shapely.points(corner_xy),predicate='dwithin',distance=.00005);ci,ri=pairs;heights=(corner_xy[ci]*slope[ri]).sum(axis=1)+constant[ri]+lift;errors=abs(heights-target.ravel()[ci]);best=np.full(len(corner_xy),np.inf);values=target.ravel().copy()
            for k,j,error in zip(ci,range(len(ci)),errors):
                if error<best[k]:best[k]=error;values[k]=heights[j]
            target=values.reshape(target.shape);correction=max(correction,float(abs(v[:,:,1]-target).max(initial=0)));v[:,:,1]=target;out.parts[mat].append(v.reshape(-1,10))
        cache=root/'.cache/paint'/name/(input_hash+'.glb.gz');cache.parent.mkdir(parents=True,exist_ok=True)
        if not cache.exists():cache.write_bytes(path.read_bytes())
        stats=out.write(path);m['stats']['meshes']['markings']=stats;delta=stats['triangles']-old_count;m['stats']['near_triangles']+=delta;m['stats']['near_with_kit_triangles']+=delta;m['marking_projection']['output_sha256']=sha(path)
    after=check(name,root) if not before.get('passed',before.get('empty',False)) else before
    if not after.get('passed',after.get('empty',False)):
        path.write_bytes(cache.read_bytes())
        raise ValueError('Float32 paint reprojection failed: '+dumps(after))
    r={'script_sha256':sha(Path(__file__)),'transport_sha256':sha(folder/'transport.glb.gz'),'input_sha256':input_hash,'output_sha256':sha(path),'before':before,'after':after,'maximum_correction_m':correction,'seconds':round(time.time()-start,3)};m['paint_finalization']=r;m['payload_sha256']={f:sha(folder/f) for f in m['files']};m['accepted']=bool(m.get('parking_finalization') and m['stats']['near_with_kit_triangles']<=limit(name) and m['stats']['far_triangles']<=20000);write_json(folder/'manifest.json',m,True);print(name,'PAINT',dumps(r),flush=True);return r

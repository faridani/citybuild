"""Insert the old 5 m terrain knots into new exported boundary triangles."""
import argparse,math,time
import numpy as np
from common import *
from height import Height
from mesh import Mesh
from validate import glb

def stitch_role(path,manifest,height):
    if PROT<=0:return None   # no protected square: nothing to stitch
    doc,arr=glb(path);output=Mesh(path.stem);origin=np.asarray(manifest['origin_enu_m']);added=0
    for mesh in doc['meshes']:
      for p in mesh['primitives']:
        material=doc['materials'][p['material']]['name'];data=np.column_stack([arr(p['attributes'][k]) for k in ['POSITION','NORMAL','TEXCOORD_0','TEXCOORD_1']]);v=data[arr(p['indices']).ravel()].reshape(-1,3,10)
        for axis in [0,2]:
          for border in [-PROT,PROT]:
            # Work in local glTF coordinates; height remains component 1.
            local=border-origin[0] if axis==0 else origin[1]-border;along=2 if axis==0 else 0;global_along=origin[1]-v[:,:,along] if axis==0 else origin[0]+v[:,:,along]
            hits=(abs(v[:,:,axis]-local)<1e-6)&(abs(global_along)<=PROT+1e-6);selected=(hits.sum(axis=1)>=2);keep=[v[~selected]];new=[]
            for face,flags in zip(v[selected],hits[selected]):
                edge=next(((a,b,c) for a,b,c in [(0,1,2),(1,2,0),(2,0,1)] if flags[a] and flags[b] and abs(face[a,along]-face[b,along])>1e-7),None)
                if edge is None:new.append(face);continue
                a,b,c=edge;pa=face[a];pb=face[b];lo,hi=sorted([pa[along],pb[along]]);knots=np.arange(math.ceil((lo+1e-6)/5)*5,hi-1e-6,5)
                if not len(knots):new.append(face);continue
                chain=[pa];ta=(knots-pa[along])/(pb[along]-pa[along]);ta.sort()
                def position(q):return [q[0]+origin[0],origin[1]-q[2]]
                aa=position(pa);bb=position(pb);offset_a=pa[1]-float(height.original(*aa));offset_b=pb[1]-float(height.original(*bb))
                for t in ta:
                    q=pa*(1-t)+pb*t;q[axis]=local;q[along]=round(q[along]/5)*5;q[1]=float(height.original(*position(q)))+offset_a*(1-t)+offset_b*t;q[3:6]/=np.linalg.norm(q[3:6]);chain.append(q)
                chain.append(pb)
                for left,right in zip(chain,chain[1:]):new.append(np.array([face[c],left,right]))
                added+=len(knots)
            if new:keep.append(np.asarray(new))
            v=np.concatenate(keep)
        output.parts[material].append(v.reshape(-1,10).astype('<f4'))
    if not added:return None
    temp=path.with_name('.stitched-'+path.name);stats=output.write(temp);temp.replace(path);return {'stats':stats,'added_triangles':added}

def stitch(tile,output_root=None):
    start=time.time();folder=Path(output_root or LEGACY_TILES)/tile;m=read_json(folder/'manifest.json');prior=m.get('legacy_mesh_stitch',{});script=sha(Path(__file__));roles=[r for r in ['terrain','transport','far'] if (folder/(r+'.glb.gz')).exists()];before={r:sha(folder/(r+'.glb.gz')) for r in roles}
    if prior.get('script_sha256')==script and prior.get('output_sha256')==before:return {'tile':tile,'cached':True}
    changes={};height=Height()
    for role in roles:
        changed=stitch_role(folder/(role+'.glb.gz'),m,height)
        if changed:
            old=m['stats']['meshes'][role]['triangles'];m['stats']['meshes'][role]=changed['stats'];m['stats']['far_triangles' if role=='far' else 'near_triangles']+=changed['stats']['triangles']-old;changes[role]=changed['added_triangles']
    m['legacy_mesh_stitch']={'script_sha256':script,'legacy_terrain_sha256':sha_or_none(LEGACY_TERRAIN),'output_sha256':{r:sha(folder/(r+'.glb.gz')) for r in roles},'added_triangles':changes,'seconds':round(time.time()-start,3)};write_json(folder/'manifest.json',m,True);print(tile,m['legacy_mesh_stitch'],flush=True);return {'tile':tile,**m['legacy_mesh_stitch']}

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--tile');a=p.parse_args();result=[stitch(t) for t in ([a.tile] if a.tile else pilot())];write_json(DATA/'legacy-mesh-stitch.json',result,True)

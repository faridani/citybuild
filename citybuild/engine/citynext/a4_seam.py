"""Restore bare far-ground seam vertices to the immutable original height."""
import numpy as np
from common import *
from height import Height
from a3_entries import load_mesh
from a2_architecture import register_palette
from stitch_legacy import stitch_role

def finalize(name,root):
    folder=root/name;m=read_json(folder/'manifest.json');p=folder/'far.glb.gz';mesh=load_mesh(p,m);height=Height();register_palette();count=0;worst=0.;input_hash=sha(p)
    for mat,parts in mesh.parts.items():
        if mat not in ['earth','lawn','sand']:continue
        v=np.concatenate(parts);world=v[:,:3][:,[0,2,1]]*np.array([1,-1,1])+m['origin_enu_m'];mask=(((abs(abs(world[:,0])-PROT)<1e-5)&(abs(world[:,1])<=PROT))|((abs(abs(world[:,1])-PROT)<1e-5)&(abs(world[:,0])<=PROT))) if PROT>0 else np.zeros(len(world),bool);z=height.original(world[mask,0],world[mask,1]) if mask.any() else world[mask,2];worst=max(worst,float(abs(world[mask,2]-z).max(initial=0)));v[mask,1]=z-m['origin_enu_m'][2];mesh.parts[mat]=[v];count+=int(mask.sum())
    stats=mesh.write(p);extra=stitch_role(p,m,height)
    if extra:stats=extra['stats']
    m['stats']['meshes']['far']=stats;m['stats']['far_triangles']=stats['triangles'];m['payload_sha256'][p.name]=sha(p);m['seam_finalization']={'script_sha256':sha(Path(__file__)),'input_sha256':input_hash,'output_sha256':sha(p),'seam_corners':count,'maximum_correction_m':worst};write_json(folder/'manifest.json',m,True);return m

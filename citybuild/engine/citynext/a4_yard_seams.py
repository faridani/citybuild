"""Coalesce the shared soil/lawn boundary between two interior terrain triangle fans.

The exterior of each pair of fans stays fixed. Only their interior material boundary
moves. The delivered terrain's vertex buffers, including normals and both UVs, are
reused verbatim. No transport, building, height-grid or tile-edge vertices are moved.
"""
from collections import namedtuple
import gzip,json,os,struct
import numpy as np
from common import read_json,write_json,sha
from pathlib import Path
from validate import glb

# Maximum lateral movement of the soil/grass line, vertical surface distance,
# normal-vector distance and texture-coordinate distance in either UV channel.
LATERAL=.025
HEIGHT=.0015
NORMAL=.022
UV=.001
Corner=namedtuple('Corner','left right apex vertex left_vertex right_vertex left_face right_face')

def corners(faces,ids):
    """Map a seam vertex to the two triangles meeting it on one material."""
    fan=np.concatenate([np.roll(faces,-i,axis=1) for i in range(3)])
    order=np.argsort(fan[:,0],kind='stable');fan=fan[order]
    degree=np.bincount(fan[:,0],minlength=len(ids));starts=np.r_[0,degree.cumsum()]
    v=np.flatnonzero(degree==2);first=starts[v];a=fan[first,1:];b=fan[first+1,1:]
    forward=a[:,1]==b[:,0];ok=forward|(a[:,0]==b[:,1])
    left=np.where(forward,a[:,0],b[:,0])[ok];right=np.where(forward,b[:,1],a[:,1])[ok]
    apex=np.where(forward,a[:,1],b[:,1])[ok];f=first[ok];swap=~forward[ok]
    fi=(order[f+swap.astype(int)]%len(faces));fj=(order[f+(~swap).astype(int)]%len(faces));v=v[ok]
    # A split normal or UV at the same position is a boundary of its own.
    unique=np.bincount(ids)[ids[v]]==1
    rows=zip(ids[v[unique]],ids[left[unique]],ids[right[unique]],apex[unique],v[unique],left[unique],right[unique],fi[unique],fj[unique])
    return {int(k):Corner(*map(int,values)) for k,*values in rows}

def chains(a,b):
    remaining={k for k in a.keys()&b.keys() if {a[k].left,a[k].right}=={b[k].left,b[k].right}}
    for k in sorted(remaining):
        if k not in remaining:continue
        remaining.remove(k);first=a[k];opposite=b[k].apex
        def walk(prev,v):
            out=[v]
            while v in remaining and a[v].apex==first.apex and b[v].apex==opposite:
                remaining.remove(v);adj=a[v];v,prev=(adj.right if adj.left==prev else adj.left),v;out.append(v)
            return out
        path=walk(k,first.left)[::-1]+[k]+walk(k,first.right)
        if len(set(path))==len(path):yield path

def side_vertices(path,side):
    first=side[path[1]];last=side[path[-2]]
    start=first.left_vertex if first.left==path[0] else first.right_vertex
    end=last.right_vertex if last.right==path[-1] else last.left_vertex
    return np.array([start]+[side[k].vertex for k in path[1:-1]]+[end]),first.apex

def spans(attr,apex):
    """Certify the old fan against both new planes at every seam vertex.

    On a crossing of an old edge with the new chord, both planes interpolate the
    same chord endpoints. The error there is bounded by interpolation on that
    old edge. All other extrema on the triangle overlay are original vertices.
    """
    xy=attr[0][:,[0,2]];todo=[(0,len(xy)-1)]
    while todo:
        lo,hi=todo.pop()
        if hi-lo<2:continue
        d=xy[lo:hi+1]-xy[lo];v=d[-1];length=v@v
        if length<1e-12:continue
        t=d@v/length;lat=np.linalg.norm(d-t[:,None]*v,axis=1)
        normals=[];planes=[];orient=[];ok=True
        for values,top in zip(attr,apex):
            w=top[[0,2]]-xy[lo];det=v[0]*w[1]-v[1]*w[0];orient.append(det)
            if abs(det)<1e-9:ok=False;break
            side=xy[lo:hi]-top[[0,2]];other=xy[lo+1:hi+1]-top[[0,2]]
            if np.any((side[:,0]*other[:,1]-side[:,1]*other[:,0])*det<=0):ok=False;break
            # Channels are elevation, normal, UV0, UV1. Solve the plane through
            # the two retained endpoints and the unmodified apex on this side.
            channels=[1,3,4,5,6,7,8,9];base=values[lo,channels]
            edge=values[hi,channels]-base;rise=top[channels]-base
            gradient=np.stack([(w[1]*edge-v[1]*rise)/det,(v[0]*rise-w[0]*edge)/det])
            planes.append(base+d@gradient);normals.append(values[lo:hi+1,channels])
        if not ok or orient[0]*orient[1]>=0 or (np.diff(t)<=0).any():
            mid=(hi+lo)//2;todo.extend([(mid,hi),(lo,mid)]);continue
        err=np.maximum.reduce([np.abs(old-new) for old in normals for new in planes])
        err_n=np.linalg.norm(err[:,1:4],axis=1);err_uv=err[:,4:].max(axis=1)
        severity=np.maximum.reduce([lat/LATERAL,err[:,0]/HEIGHT,err_n/NORMAL,err_uv/UV])
        if severity.max()>1:
            mid=lo+1+int(np.argmax(severity[1:-1]));todo.extend([(mid,hi),(lo,mid)]);continue
        yield lo,hi,[float(lat.max()),float(err[:,0].max()),float(err_n.max()),float(err_uv.max())]

def reduce_mesh(path,required,origin):
    doc,arr=glb(path);parts=[]
    for role in ('earth','lawn'):
        matching=[p for m in doc['meshes'] for p in m['primitives'] if doc['materials'][p['material']]['name']==role]
        if len(matching)!=1:raise ValueError('Expected one '+role+' terrain primitive')
        p=matching[0];a=np.concatenate([arr(p['attributes'][k]) for k in ('POSITION','NORMAL','TEXCOORD_0','TEXCOORD_1')],axis=1)
        f=arr(p['indices']).reshape(-1,3);parts.append((p,a,f.copy(),np.ones(len(f),bool)))
    _,inv=np.unique(np.concatenate([a[:,:3] for p,a,f,keep in parts]),axis=0,return_inverse=True)
    ids=np.split(inv.ravel(),[len(parts[0][1])]);sides=[corners(f,i) for (p,a,f,keep),i in zip(parts,ids)]
    maximum=np.zeros(4);removed=0;merged=0
    for path_ids in chains(*sides):
        vertices=[];tips=[];values=[];tops=[]
        for (_,a,_,_),side in zip(parts,sides):
            v,t=side_vertices(path_ids,side);vertices.append(v);tips.append(t);values.append(a[v].astype(float));tops.append(a[t].astype(float))
        xy=np.concatenate([values[0][:,[0,2]],np.array(tops)[:,[0,2]]])
        # Only interior ground. The project stores local X east and glTF Z south.
        en=xy*np.array([1,-1]);low=en.min(axis=0);high=en.max(axis=0)
        if (low<1).any() or (high>499).any():continue
        if ((low+origin[:2])<751).all() and ((high+origin[:2])>-751).all():continue
        for lo,hi,bounds in spans(values,tops):
            for (_,a,f,keep),side,vs,top in zip(parts,sides,vertices,tips):
                interior=[side[x] for x in path_ids[lo+1:hi]];old=sorted({i for c in interior for i in (c.left_face,c.right_face)})
                if len(old)!=hi-lo or not keep[old].all():raise ValueError('Overlapping yard fans')
                first=interior[0];tri=[vs[lo],top,vs[hi]] if first.left==path_ids[lo] else [vs[hi],top,vs[lo]]
                f[old[0]]=tri;keep[old[1:]]=False
            removed+=2*(hi-lo-1);merged+=1;maximum=np.maximum(maximum,bounds)
            if removed>=required:break
        if removed>=required:break
    return doc,parts,{'triangles_removed':removed,'paired_fans':merged,'max_boundary_shift_m':maximum[0],'max_surface_error_m':maximum[1],'max_normal_error':maximum[2],'max_uv_error':maximum[3]}

def save_indices(path,doc,parts):
    # Every vertex, material, accessor layout and unrelated primitive stays on
    # its original bytes. Shorten only the two existing triangle index lists.
    data=gzip.decompress(path.read_bytes());jlen=struct.unpack_from('<I',data,12)[0];blob=bytearray(data[28+jlen:])
    for prim,a,f,keep in parts:
        acc=doc['accessors'][prim['indices']];view=doc['bufferViews'][acc['bufferView']]
        if acc['componentType']!=5125 or acc.get('byteOffset',0):raise ValueError('Unexpected terrain index format')
        new=f[keep].astype('<u4').tobytes();offset=view['byteOffset'];old_size=view['byteLength']
        blob[offset:offset+old_size]=new+bytes(old_size-len(new));view['byteLength']=len(new);acc['count']=len(new)//4
    header=json.dumps(doc,separators=(',',':')).encode();header+=b' '*((-len(header))%4)
    raw=struct.pack('<IIIII',0x46546c67,2,28+len(header)+len(blob),len(header),0x4e4f534a)+header+struct.pack('<II',len(blob),0x004e4942)+blob
    tmp=path.with_suffix(f'.{os.getpid()}.part');tmp.write_bytes(gzip.compress(raw,compresslevel=6,mtime=0));os.replace(tmp,path)
    return len(raw)

def finalize(name,root,required,partial=False):
    """Remove `required` yard triangles. With partial, remove what the yards allow and return False when that is less
    than required (the caller then trims general detail for the rest); otherwise fewer is an error."""
    folder=root/name;path=folder/'terrain.glb.gz';manifest=folder/'manifest.json';m=read_json(manifest)
    doc,parts,r=reduce_mesh(path,required,np.asarray(m['origin_enu_m']))
    if r['triangles_removed']<required and not partial:raise ValueError(f'{name}: only {r["triangles_removed"]} of {required} yard triangles can be removed')
    s=m['stats'];mesh=s['meshes']['terrain'];r.update(script_sha256=sha(Path(__file__)),input_sha256=sha(path),near_before=s['near_triangles'])
    mesh['uncompressed_bytes']=save_indices(path,doc,parts);mesh['bytes']=path.stat().st_size;mesh['triangles']-=r['triangles_removed']
    s['near_triangles']-=r['triangles_removed'];s['near_with_kit_triangles']-=r['triangles_removed'];r['output_sha256']=sha(path)
    m['payload_sha256'][path.name]=r['output_sha256'];m['yard_finalization']=r;write_json(manifest,m,True)
    return r['triangles_removed']>=required

def upstream(m):
    """Verify the terminal terrain receipt and expose the preceding stage's counts."""
    r=m.get('yard_finalization')
    if not r:return m
    s=m['stats'];h=m['payload_sha256']
    if (r['script_sha256']!=sha(Path(__file__)) or h['terrain.glb.gz']!=r['output_sha256']
        or s['near_triangles']+r['triangles_removed']!=r['near_before']):return None
    return dict(m,stats=dict(s,near_triangles=r['near_before']),payload_sha256=dict(h,**{'terrain.glb.gz':r['input_sha256']}))


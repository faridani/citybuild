"""Small glTF writer, ENU modelling, clipped triangles, explicit outward winding."""
import collections, json, math, struct
import numpy as np
from shapely.geometry import Polygon, box
from shapely.ops import triangulate
import shapely
from common import *

PALETTE={
 'earth':([.28,.25,.20],.96),'lawn':([.26,.32,.19],.95),'sand':([.58,.53,.40],.96),'water':([.15,.25,.28],.32),
 'asphalt':([.17,.18,.18],.92),'concrete':([.48,.46,.41],.91),'kerb':([.58,.56,.50],.87),'gutter':([.34,.34,.31],.94),
 'paint_white':([.76,.74,.66],.84),'paint_yellow':([.69,.53,.22],.84),'bike_green':([.26,.38,.30],.93),'transit_red':([.43,.23,.19],.93),
 'timber_cream':([.68,.63,.51],.90),'timber_sage':([.43,.49,.40],.92),'timber_blue':([.40,.47,.49],.91),'timber_rose':([.53,.40,.36],.91),
 'stucco_ochre':([.63,.53,.40],.94),'stucco_ivory':([.72,.68,.57],.92),'stucco_grey':([.51,.51,.47],.94),'brick':([.43,.28,.22],.95),
 'stucco_sage':([.46,.52,.42],.94),'stucco_blush':([.63,.46,.40],.94),'stucco_sand':([.70,.60,.44],.94),
 'trim':([.78,.74,.64],.84),'stone':([.50,.48,.43],.94),'roof':([.24,.25,.25],.95),'slate':([.28,.31,.32],.91),
 'glass':([.18,.25,.28],.27),'glass_warm':([.40,.34,.23],.42),'metal':([.20,.23,.22],.66),'rail':([.37,.38,.36],.38),
 'wood':([.37,.29,.21],.90),'bark':([.29,.25,.19],.94),'leaves':([.23,.32,.17],.95),'awning':([.35,.41,.36],.93),
 'car_slate':([.28,.33,.34],.40),'car_cream':([.62,.60,.49],.43),'car_ochre':([.47,.39,.25],.47),'rubber':([.055,.06,.055],.95),'lamp':([.80,.70,.48],.40),
 'signal_red':([.55,.08,.04],.45),'signal_green':([.07,.37,.19],.45)}

def polys(g):
 if g.is_empty:return
 if g.geom_type=='Polygon':yield g
 elif hasattr(g,'geoms'):
    for p in g.geoms:yield from polys(p)
def tris(g):
 for p in polys(g):
    if p.area<1e-8:continue
    # GEOS constrained triangulation respects holes, unlike filtering triangle centroids.
    for t in shapely.constrained_delaunay_triangles(p).geoms:
        a=np.asarray(t.exterior.coords)[:3,:2]
        u=a[1]-a[0];v=a[2]-a[0]
        if u[0]*v[1]-u[1]*v[0]<0:a=a[::-1]
        yield a
class Mesh:
 def __init__(self,name,clip=None,origin=(0,0,0),protect=False):
    self.name=name;self.clip=clip;self.protect=protect and PROT>0 and clip is not None and clip[0]<PROT and clip[2]>-PROT and clip[1]<PROT and clip[3]>-PROT;self.origin=np.array(origin,float);self.parts=collections.defaultdict(list);self.dropped=0;self.clipped=0;self.height_normals=None
 def triangle(self,p,mat,uv=None,uv1=None):
    p=np.asarray(p,float)
    needs_clip=self.clip is not None
    if self.clip is not None:
        xmin,ymin,xmax,ymax=self.clip;lo_x=min(p[0,0],p[1,0],p[2,0]);hi_x=max(p[0,0],p[1,0],p[2,0]);lo_y=min(p[0,1],p[1,1],p[2,1]);hi_y=max(p[0,1],p[1,1],p[2,1])
        if hi_x<xmin or lo_x>xmax or hi_y<ymin or lo_y>ymax:return
        needs_clip=lo_x<xmin or hi_x>xmax or lo_y<ymin or hi_y>ymax
    if self.protect and np.min(p[:,0])<PROT and np.max(p[:,0])>-PROT and np.min(p[:,1])<PROT and np.max(p[:,1])>-PROT:
        # Four non-overlapping rectangles exactly subtract the protected square,
        # including vertical facade triangles whose XY projection has zero area.
        xmin,ymin,xmax,ymax=self.clip
        rects=[(xmin,ymin,min(xmax,-PROT),ymax),(max(xmin,PROT),ymin,xmax,ymax),(max(xmin,-PROT),ymin,min(xmax,PROT),min(ymax,-PROT)),(max(xmin,-PROT),max(ymin,PROT),min(xmax,PROT),ymax)]
        self.protect=False;oldclip=self.clip
        for r in rects:
            if r[2]>r[0] and r[3]>r[1]:self.clip=r;self.triangle(p,mat,uv,uv1)
        self.clip=oldclip;self.protect=True;return
    if uv is None:uv=p[:,:2]/3
    if uv1 is None:uv1=uv
    uv=np.asarray(uv,float);uv1=np.asarray(uv1,float)
    u=p[1]-p[0];v=p[2]-p[0];normal=np.array([u[1]*v[2]-u[2]*v[1],u[2]*v[0]-u[0]*v[2],u[0]*v[1]-u[1]*v[0]]);length=math.sqrt(float(normal[0]*normal[0]+normal[1]*normal[1]+normal[2]*normal[2]))
    if length<1e-9:self.dropped+=1;return
    normal/=length
    if not needs_clip:
        ox,oy,oz=self.origin;nx,nz,ny=normal[0],normal[2],-normal[1]
        block=np.asarray([[p[k,0]-ox,p[k,2]-oz,oy-p[k,1],nx,nz,ny,uv[k,0],uv[k,1],uv1[k,0],uv1[k,1]] for k in range(3)],dtype='<f4');self.parts[mat].append(block);return
    # Clip in world XY, retaining elevation, both UVs, and original normals.
    # A vertical triangle's XY projection has zero area, so use Sutherland-Hodgman planes.
    poly=[np.concatenate([p[i],uv[i],uv1[i]]) for i in range(3)]
    if needs_clip:
        xmin,ymin,xmax,ymax=self.clip
        for axis,bound,sign in [(0,xmin,1),(0,xmax,-1),(1,ymin,1),(1,ymax,-1)]:
            src=poly;poly=[]
            if not src:return
            for a,b in zip(src,src[1:]+src[:1]):
                da=(a[axis]-bound)*sign;db=(b[axis]-bound)*sign;ia=da>=-1e-8;ib=db>=-1e-8
                if ia:poly.append(a)
                if ia!=ib:
                    t=da/(da-db);q=a+(b-a)*t;q[axis]=bound;poly.append(q);self.clipped+=1
    for k in range(1,len(poly)-1):
        arr=np.array([poly[0],poly[k],poly[k+1]])
        if np.linalg.norm(np.cross(arr[1,:3]-arr[0,:3],arr[2,:3]-arr[0,:3]))<1e-8:self.dropped+=1;continue
        # ENU -> glTF X east, Y up, Z south, right-handed. The rotation preserves winding.
        pos=arr[:,:3]-self.origin;pos=pos[:,[0,2,1]]*np.array([1,1,-1]);n=normal[[0,2,1]]*np.array([1,1,-1])
        self.parts[mat].append(np.concatenate([pos,np.tile(n,(3,1)),arr[:,3:]],axis=1).astype('<f4'))
 def quad(self,p,mat,uv=None,uv1=None):
    p=np.array(p);uv=np.array(uv) if uv is not None else None;uv1=np.array(uv1) if uv1 is not None else None
    for ix in ([0,1,2],[0,2,3]):self.triangle(p[ix],mat,uv[ix] if uv is not None else None,uv1[ix] if uv1 is not None else None)
 def surface(self,g,height,mat,step=None,chunked=False):
    if g.is_empty:return
    if not g.is_valid:g=shapely.make_valid(g)
    if step:
        minx,miny,maxx,maxy=g.bounds
        if self.clip is not None:
            x0,y0,x1,y1=self.clip
            if maxx<x0 or minx>x1 or maxy<y0 or miny>y1:return
        if not chunked and (maxx-minx>step*12 or maxy-miny>step*12):
            macro=step*12
            for y in np.arange(math.floor(miny/macro)*macro,maxy,macro):
              for x in np.arange(math.floor(minx/macro)*macro,maxx,macro):
                cell=box(x,y,x+macro,y+macro)
                if g.intersects(cell):self.surface(g.intersection(cell),height,mat,step,True)
            return
        triangles=[]
        for y in np.arange(math.floor(miny/step)*step,maxy,step):
          for x in np.arange(math.floor(minx/step)*step,maxx,step):
            cell=box(x,y,x+step,y+step)
            if not g.intersects(cell):continue
            triangles.extend(tris(g.intersection(cell)))
        self.surface_triangles(triangles,height,mat)
        return
    self.surface_triangles(list(tris(g)),height,mat)
 def surface_triangles(self,triangles,height,mat):
    if not len(triangles):return
    xy=np.asarray(triangles).reshape(-1,2)
    # One road-field lookup per macro-cell instead of one per triangle.
    z=height(xy[:,0],xy[:,1]) if callable(height) else np.full(len(xy),height)
    p=np.column_stack([xy,z]).reshape(-1,3,3)
    lo=p[:,:,:2].min(axis=1);hi=p[:,:,:2].max(axis=1);safe=np.ones(len(p),bool)
    if self.clip is not None:safe&=(lo>=self.clip[:2]).all(axis=1)&(hi<=self.clip[2:]).all(axis=1)
    if self.protect:safe&=~((lo<PROT).all(axis=1)&(hi>-PROT).all(axis=1))
    q=p[safe];n=np.cross(q[:,1]-q[:,0],q[:,2]-q[:,0]);length=np.linalg.norm(n,axis=1);good=length>=1e-9;q=q[good];n=n[good]/length[good,None];self.dropped+=int((~good).sum())
    if len(q):
        uv=q[:,:,:2]/3;positions=(q-self.origin)[:,:,[0,2,1]]*np.array([1,1,-1]);normals=np.repeat((n[:,[0,2,1]]*np.array([1,1,-1]))[:,None,:],3,axis=1)
        self.parts[mat].append(np.concatenate([positions,normals,uv,uv],axis=2).reshape(-1,10).astype('<f4'))
    for t in p[~safe]:self.triangle(t,mat)
 def wall(self,a,b,z0,z1,mat):
    a=np.array(a);b=np.array(b);length=np.linalg.norm(b-a)
    if length<1e-6:return
    # Ring exterior is CCW, so the right side is outward.
    self.quad([(a[0],a[1],z0),(b[0],b[1],z0),(b[0],b[1],z1),(a[0],a[1],z1)],mat,[(0,z0/3),(length/3,z0/3),(length/3,z1/3),(0,z1/3)],[(0,0),(length,0),(length,z1-z0),(0,z1-z0)])
 def prism(self,g,z0,z1,mat,top=None,bottom=False):
    for p in polys(g):
        p=shapely.geometry.polygon.orient(p,sign=1)
        for ring in [p.exterior]+list(p.interiors):
            pts=list(ring.coords)
            for a,b in zip(pts,pts[1:]):self.wall(a[:2],b[:2],z0,z1,mat)
        self.surface(p,z1,top or mat)
        if bottom:
            for t in tris(p):self.triangle(np.column_stack([t[::-1],np.full(3,z0)]),mat)
 def bar(self,a,b,r,mat,sides=8,r2=None,caps=True):
    if mat=='metal' and r<=.035:sides=min(sides,4) # real square-section small rails / hardware
    a=np.array(a,float);b=np.array(b,float);d=b-a;length=np.linalg.norm(d)
    if length<1e-6:return
    d/=length;n=np.cross(d,[0,0,1] if abs(d[2])<.9 else [0,1,0]);n/=np.linalg.norm(n);v=np.cross(d,n);r2=r if r2 is None else r2
    rings=[[c+rad*(n*math.cos(k*2*math.pi/sides)+v*math.sin(k*2*math.pi/sides)) for k in range(sides)] for c,rad in [(a,r),(b,r2)]]
    for k in range(sides):
        j=(k+1)%sides;self.quad([rings[0][k],rings[0][j],rings[1][j],rings[1][k]],mat)
    if caps:
        # A convex cap needs n-2 faces, not an n-face centre fan.
        for k in range(1,sides-1):
            self.triangle([rings[0][0],rings[0][k+1],rings[0][k]],mat);self.triangle([rings[1][0],rings[1][k],rings[1][k+1]],mat)
 def write(self,path):
    path=output_path(path)
    materials=[];views=[];accessors=[];primitives=[];blob=bytearray();count=0;mins=[];maxs=[]
    def buffer(data,target=None,stride=None):
        while len(blob)%4:blob.append(0)
        view={'buffer':0,'byteOffset':len(blob),'byteLength':len(data)}
        if target:view['target']=target
        if stride:view['byteStride']=stride
        views.append(view);blob.extend(data);return len(views)-1
    for mat,parts in sorted(self.parts.items()):
        if not parts:continue
        a=np.concatenate(parts);tri=a.reshape(-1,3,10);pos=tri[:,:,:3].astype(float);cross=np.cross(pos[:,1]-pos[:,0],pos[:,2]-pos[:,0]);area=np.linalg.norm(cross,axis=1);keep=area>=1e-8;self.dropped+=int((~keep).sum());tri=tri[keep];cross=cross[keep]
        # Float32 conversion can reverse an extremely thin clipped sliver. Keep
        # its authored outward side, including UV corner ordering, after conversion.
        flip=(cross*tri[:,0,3:6]).sum(axis=1)<0
        if flip.any():tri[flip]=tri[flip][:,[0,2,1],:];cross[flip]*=-1
        a=tri.reshape(-1,10)
        if not len(a):continue
        count+=len(a)//3
        if self.height_normals is not None and mat not in ['kerb','metal','rail','wood']:
            x=a[:,0].astype(float)+self.origin[0];y=-a[:,2].astype(float)+self.origin[1];fn=self.height_normals
            dx=(fn(x+.25,y)-fn(x-.25,y))/.5;dy=(fn(x,y+.25)-fn(x,y-.25))/.5;n=np.column_stack([-dx,np.ones(len(dx)),dy]);n/=np.linalg.norm(n,axis=1)[:,None];smooth=(a[:,4]>.2)&((np.repeat(cross,3,axis=0)*n).sum(axis=1)>0);a[smooth,3:6]=n[smooth]
        # Welding all attributes keeps hard face corners but removes repeated triangle corners.
        a,inv=np.unique(a,axis=0,return_inverse=True);a=a.astype('<f4');inv=inv.astype('<u4');view=buffer(a.tobytes(),34962,40);attrs={}
        for field,offset,typ in [('POSITION',0,'VEC3'),('NORMAL',12,'VEC3'),('TEXCOORD_0',24,'VEC2'),('TEXCOORD_1',32,'VEC2')]:
            acc={'bufferView':view,'byteOffset':offset,'componentType':5126,'count':len(a),'type':typ}
            if field=='POSITION':acc.update(min=a[:,:3].min(axis=0).tolist(),max=a[:,:3].max(axis=0).tolist());mins.append(acc['min']);maxs.append(acc['max'])
            accessors.append(acc);attrs[field]=len(accessors)-1
        iv=buffer(inv.tobytes(),34963);accessors.append({'bufferView':iv,'componentType':5125,'count':len(inv),'type':'SCALAR'});ind=len(accessors)-1
        col,rough=PALETTE[mat];materials.append({'name':mat,'pbrMetallicRoughness':{'baseColorFactor':col+[1],'metallicFactor':.35 if mat in ['rail','metal'] else 0,'roughnessFactor':rough},'doubleSided':False})
        primitives.append({'attributes':attrs,'indices':ind,'material':len(materials)-1,'mode':4})
    gltf={'asset':{'version':'2.0','generator':'citybuild/0.1'},'scene':0,'scenes':[{'nodes':[0]}],'nodes':[{'mesh':0,'name':self.name}],'meshes':[{'primitives':primitives}],'materials':materials,'buffers':[{'byteLength':len(blob)}],'bufferViews':views,'accessors':accessors,'extras':{'world_origin_enu_m':self.origin.tolist(),'uv0':'world metres / 3 or face metres / 3','uv1':'facade metres; otherwise same as UV0'}}
    js=json.dumps(gltf,separators=(',',':')).encode();js+=b' '*((-len(js))%4);blob.extend(b'\0'*((-len(blob))%4))
    data=struct.pack('<III',0x46546c67,2,12+8+len(js)+8+len(blob))+struct.pack('<II',len(js),0x4e4f534a)+js+struct.pack('<II',len(blob),0x004e4942)+blob
    raw_size=len(data);path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    if path.suffix=='.gz':data=gzip.compress(data,compresslevel=6,mtime=0)
    path.write_bytes(data)
    return {'triangles':count,'bytes':len(data),'uncompressed_bytes':raw_size,'materials':[m['name'] for m in materials],'discarded_degenerate_candidates':self.dropped,'bounds_gltf_m':[np.min(mins,axis=0).tolist(),np.max(maxs,axis=0).tolist()] if mins else None}

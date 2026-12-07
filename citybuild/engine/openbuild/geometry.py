"""Geometry for resolved parts (s3db.Part): walls, the standard S3DB roof shapes and rule-based facade detail.
Local coordinates are metres east/north of the package origin, z up from the outline's lowest ground; a Model from
m2_common.py turns them into the package's glTF meshes. Pure arithmetic: the same parts always give the same
triangles."""
import math
import numpy as np
import shapely
from shapely.geometry import Polygon,LineString,Point,box
from shapely.geometry.polygon import orient
from shapely.ops import unary_union
from mesh import tris,polys,PALETTE
from m2_geometry import panel

BIG=1e4
# Segments per full circle and rings per dome by level of detail (0 finest, 3 far / collision).
RING={0:48,1:32,2:20,3:12};RINGS={0:10,1:7,2:5,3:3};STRIPS={0:10,1:7,2:5,3:3}
ONION=[(1.,0.),(1.16,.10),(1.24,.24),(1.18,.40),(.96,.56),(.62,.72),(.30,.86),(.10,.95),(0.,1.)]

def half(n,c):
    """Half-plane {p : n.p >= c} as a large polygon."""
    n=np.asarray(n,float);l=float(np.linalg.norm(n));n=n/l;c=c/l;t=np.array([-n[1],n[0]]);p0=n*c
    return Polygon([p0-t*BIG,p0+t*BIG,p0+t*BIG+n*BIG,p0-t*BIG+n*BIG])

def axes(g,orientation=None):
    """Ridge direction u along the longer side of the minimum rotated rectangle (S3DB roof:orientation=along),
    or across it; n is u turned left. Signs are fixed so the result never depends on vertex order."""
    c=np.asarray(g.minimum_rotated_rectangle.exterior.coords)[:4,:2];e0=c[1]-c[0];e1=c[2]-c[1]
    u=e0 if np.linalg.norm(e0)>=np.linalg.norm(e1)-1e-9 else e1;u=u/np.linalg.norm(u)
    if orientation=='across':u=np.array([-u[1],u[0]])
    if u[0]<-1e-9 or (abs(u[0])<=1e-9 and u[1]<0):u=-u
    return u,np.array([-u[1],u[0]])

def coords(g):return np.concatenate([np.asarray(p.exterior.coords)[:,:2] for p in polys(g)])

def resample(ring,n):
    """n points evenly spaced along a closed ring, counter-clockwise, starting at its northernmost vertex."""
    pts=np.asarray(ring.coords)[:-1,:2];start=int(np.lexsort((pts[:,0],-pts[:,1]))[0]);pts=np.roll(pts,-start,axis=0);pts=np.vstack([pts,pts[:1]])
    seg=np.linalg.norm(np.diff(pts,axis=0),axis=1);s=np.concatenate([[0],np.cumsum(seg)]);t=np.arange(n)*s[-1]/n
    return np.column_stack([np.interp(t,s,pts[:,0]),np.interp(t,s,pts[:,1])])

class Roof:
    """pieces: planar polygons (z = a x + b y + c); faces: explicit triangles; edge_planes: walls follow the
    pieces up to the roof (gables, skillions, vaults) instead of stopping at the eave."""
    def __init__(self,eave):self.eave=eave;self.pieces=[];self.faces=[];self.edge_planes=False
    def plane(self,g,a,b,c):
        for p in polys(g):
            if p.area>1e-6:self.pieces.append((p,(float(a),float(b),float(c))))

def flat(g,eave,rh,p):
    r=Roof(eave);r.plane(g,0,0,eave);return r

def gabled(g,eave,rh,p):
    u,n=axes(g,p.tags.get('roof:orientation'));v=coords(g)@n;vc=(v.min()+v.max())/2;hw=max((v.max()-v.min())/2,1e-3);k=rh/hw;r=Roof(eave);r.edge_planes=True
    for s in (1,-1):r.plane(g.intersection(half(s*n,s*vc)),*(-s*k*n),eave+rh+s*k*vc)
    return r

def strips(g,eave,profile,orientation):
    """A roof that is a function of the distance across the ridge: profile gives (fraction across, height)."""
    u,n=axes(g,orientation);v=coords(g)@n;v0,v1=v.min(),v.max();r=Roof(eave);r.edge_planes=True
    for (f0,z0),(f1,z1) in zip(profile,profile[1:]):
        a=v0+(v1-v0)*f0;b=v0+(v1-v0)*f1
        if b-a<1e-6:continue
        s=(z1-z0)/(b-a);r.plane(g.intersection(half(n,a)).intersection(half(-n,-b)),*(s*n),eave+z0-s*a)
    return r

def gambrel(g,eave,rh,p):return strips(g,eave,[(0,0),(.2,.75*rh),(.5,rh),(.8,.75*rh),(1,0)],p.tags.get('roof:orientation'))

def barrel(g,eave,rh,p,lod=0):
    k=STRIPS[lod];prof=[(i/k,rh*math.sqrt(max(0.,1-(2*i/k-1)**2))) for i in range(k+1)];return strips(g,eave,prof,p.tags.get('roof:orientation'))

def skillion(g,eave,rh,p):
    d=p.tags.get('roof:direction');deg=None
    try:deg=float(d)
    except (TypeError,ValueError):deg={'n':0,'ne':45,'e':90,'se':135,'s':180,'sw':225,'w':270,'nw':315}.get(str(d).lower()) if d else None
    if deg is not None:dv=np.array([math.sin(math.radians(deg)),math.cos(math.radians(deg))])
    else:
        u,n=axes(g);dv=n if (n[1]<-1e-9 or (abs(n[1])<=1e-9 and n[0]>0)) else -n
    s=coords(g)@dv;k=rh/max(s.max()-s.min(),1e-3);r=Roof(eave);r.edge_planes=True;r.plane(g,*(-k*dv),eave+k*s.max());return r

def convex(g):return g.geom_type=='Polygon' and not g.interiors and g.area>=.995*g.convex_hull.area

def hipped(g,eave,rh,p,mansard=False,lod=0):
    """Equal-pitch hipped roof: on a convex footprint each wall's roof plane rises with the distance from that wall
    (the straight skeleton); mansard adds a steep lower slope. Other footprints use the distance field on a grid."""
    r=Roof(eave)
    if convex(g):
        q=orient(shapely.simplify(g,.08),1);pts=np.asarray(q.exterior.coords)[:,:2];walls=[]
        for a,b in zip(pts,pts[1:]):
            L=np.linalg.norm(b-a)
            if L<1e-3:continue
            t=(b-a)/L;nn=np.array([-t[1],t[0]]);walls.append((nn,float(nn@a)))
        regions=[]
        for i,(ni,ci) in enumerate(walls):
            reg=q
            for j,(nj,cj) in enumerate(walls):
                if i==j or np.linalg.norm(nj-ni)<1e-9:continue
                reg=reg.intersection(half(nj-ni,cj-ci))
                if reg.is_empty:break
            if not reg.is_empty:regions.append((ni,ci,reg))
        dmax=max(max(float(ni@np.asarray(v[:2])-ci) for pp in polys(reg) for v in pp.exterior.coords) for ni,ci,reg in regions)
        dmax=max(dmax,1e-3)
        for ni,ci,reg in regions:
            if not mansard:k=rh/dmax;r.plane(reg,*(k*ni),eave-k*ci);continue
            db=.35*dmax;k1=.75*rh/db;k2=.25*rh/(dmax-db)
            r.plane(reg.intersection(half(-ni,-(ci+db))),*(k1*ni),eave-k1*ci)
            r.plane(reg.intersection(half(ni,ci+db)),*(k2*ni),eave+.75*rh-k2*(ci+db))
        return r
    step=max(.6,math.sqrt(g.area)/(30 if lod==0 else 15));x0,y0,x1,y1=g.bounds;edge=g.boundary
    samples=[edge.distance(Point(x,y)) for y in np.arange(y0,y1+step,step) for x in np.arange(x0,x1+step,step) if g.contains(Point(x,y))]
    dmax=max(samples+[step*.5])
    def z(x,y):
        d=min(edge.distance(Point(x,y)),dmax)
        if not mansard:return eave+rh*d/dmax
        db=.35*dmax;return eave+(.75*rh*d/db if d<=db else .75*rh+.25*rh*(d-db)/(dmax-db))
    for y in np.arange(math.floor(y0/step)*step,y1,step):
        for x in np.arange(math.floor(x0/step)*step,x1,step):
            cell=g.intersection(box(x,y,x+step,y+step))
            for t in tris(cell) if not cell.is_empty else []:r.faces.append(([(px,py,z(px,py)) for px,py in t],[[0,1,2]]))
    return r

def pointed(g,eave,rh,p,lod=0,round_=False):
    """Pyramid (or cone): every wall edge rises to one apex over the centroid."""
    r=Roof(eave)
    for q in polys(g):
        q=orient(q,1);c=q.centroid if q.contains(q.centroid) else q.representative_point()
        ring=resample(q.exterior,RING[lod]) if round_ else np.asarray(q.exterior.coords)[:-1,:2];n=len(ring)
        verts=[(c.x,c.y,eave+rh)]+[(x,y,eave) for x,y in ring];r.faces.append((verts,[(1+i,1+(i+1)%n,0) for i in range(n)]))
    return r

def lathe(g,eave,rh,p,lod=0,profile=None):
    """Dome or onion: rings of the footprint scaled towards its centre and raised along the profile."""
    r=Roof(eave);k=RINGS[lod];prof=profile or [(math.cos(a),math.sin(a)) for a in np.linspace(0,math.pi/2,k+1)]
    for q in polys(g):
        q=orient(q,1);c=np.array((q.centroid if q.contains(q.centroid) else q.representative_point()).coords[0]);ring=resample(q.exterior,RING[lod]);n=len(ring);verts=[]
        for s,zf in prof:verts.extend((*(c+(ring[i]-c)*s),eave+rh*zf) for i in range(n))
        faces=[]
        for j in range(len(prof)-1):
            for i in range(n):a=j*n+i;b=j*n+(i+1)%n;faces.extend([(a,b,b+n),(a,b+n,a+n)])
        r.faces.append((verts,faces))
    return r

def roof(p,g,eave,lod):
    rh=p.roof_height;s=p.shape
    if rh<=.01 or s=='flat':return flat(g,eave,0,p)
    if s=='gabled':return gabled(g,eave,rh,p)
    if s=='skillion':return skillion(g,eave,rh,p)
    if s=='gambrel':return gambrel(g,eave,rh,p)
    if s=='round':return barrel(g,eave,rh,p,lod)
    if s in ('hipped','mansard'):return hipped(g,eave,rh,p,s=='mansard',lod)
    if s in ('pyramidal','cone'):return pointed(g,eave,rh,p,lod,s=='cone')
    if s=='dome':return lathe(g,eave,rh,p,lod)
    if s=='onion':return lathe(g,eave,rh,p,lod,ONION)
    return flat(g,eave,0,p)

def edge_tops(a,b,r):
    """Sub-segments of wall edge a->b with the roof height at their ends."""
    if not r.edge_planes or not r.pieces:return [(a,b,r.eave,r.eave)]
    seg=LineString([a,b]);L=seg.length;ts={0.,L}
    for pc,_ in r.pieces:
        x=seg.intersection(pc.boundary)
        for gg in getattr(x,'geoms',[x]):
            if not gg.is_empty:ts.update(round(seg.project(Point(q)),6) for q in gg.coords)
    out=[];ts=sorted(t for t in ts if 0<=t<=L)
    for t0,t1 in zip(ts,ts[1:]):
        if t1-t0<1e-4:continue
        p0=np.array(seg.interpolate(t0).coords[0]);p1=np.array(seg.interpolate(t1).coords[0]);mid=Point((p0+p1)/2)
        a_,b_,c_=min(r.pieces,key=lambda pc:pc[0].distance(mid))[1];out.append((p0,p1,a_*p0[0]+b_*p0[1]+c_,a_*p1[0]+b_*p1[1]+c_))
    return out

def trim_of(wall):
    """A lighter, smoother trim colour derived from the wall's (stable name)."""
    if not wall.startswith('ob_'):return 'trim'
    col,rough=PALETTE[wall];key=wall.replace('ob_wall_','ob_trim_',1);PALETTE[key]=([round(min(c*1.18+.02,.8),4) for c in col],.84);return key

class Facade:
    def __init__(self,p,lod):
        self.kind=p.facade;self.wall=p.wall;self.trim=trim_of(p.wall);self.storey=max(2.6,p.storey);self.lod=lod
        self.shops=str(p.tags.get('building','')).lower() in ('commercial','retail') or 'shop' in p.tags
    def cuboid(self,m,a,d,nrm,x0,x1,z0,z1,out,mat):
        """Box on the wall plane: along d from x0 to x1, z0..z1, standing 'out' metres proud of the wall."""
        P=lambda x,z,o:(*(a+d*x+nrm*o),z);v=[P(x0,z0,0),P(x1,z0,0),P(x1,z1,0),P(x0,z1,0),P(x0,z0,out),P(x1,z0,out),P(x1,z1,out),P(x0,z1,out)]
        m.faces(v,[[4,5,6],[4,6,7],[0,4,7],[0,7,3],[1,2,6],[1,6,5],[3,7,6],[3,6,2],[0,1,5],[0,5,4]],mat)
    def draw(self,m,a,b,z0,z1):
        L=float(np.linalg.norm(b-a));d=(b-a)/L;nrm=np.array([d[1],-d[0]]);H=z1-z0
        P=lambda x,z,t=0.:(*(a+d*x-nrm*t),z)
        if self.kind=='curtain':
            m.quad([P(0,z0),P(L,z0),P(L,z1),P(0,z1)],'glass')
            if self.lod==0:
                n=max(1,round(L/1.5))
                for k in range(1,n):x=k*L/n;self.cuboid(m,a,d,nrm,x-.04,x+.04,z0,z1,.09,'metal')
                for z in np.arange(z0+self.storey,z1-.5,self.storey):self.cuboid(m,a,d,nrm,0,L,z-.05,z+.05,.07,'metal')
            return
        if self.kind!='punched' or self.lod>=2:m.quad([P(0,z0),P(L,z0),P(L,z1),P(0,z1)],self.wall);return
        levels=max(1,round(H/self.storey));sh=H/levels;pitch=2.7;nb=max(1,int((L-.6)//pitch));margin=(L-nb*pitch)/2
        ww=min(1.25,pitch*.46);wh=min(sh*.56,2.3);sill=max(.7,sh*.27);holes=[]
        for lv in range(levels):
            zl=z0+lv*sh
            for k in range(nb):
                x=margin+pitch*(k+.5)
                if lv==0 and self.shops:holes.append(box(x-pitch*.40,zl+.25,x+pitch*.40,zl+min(sh*.8,3.2)))
                else:holes.append(box(x-ww/2,zl+sill,x+ww/2,zl+sill+wh))
        if self.lod==0:
            panel(m,a,b,z0,z1,holes,depth=.3,mat=self.wall,reveal=self.trim)
            for h in holes:hx0,hz0,hx1,hz1=h.bounds;m.quad([P(hx0,hz0,.2),P(hx1,hz0,.2),P(hx1,hz1,.2),P(hx0,hz1,.2)],'glass');self.cuboid(m,a,d,nrm,hx0-.08,hx1+.08,hz0-.12,hz0,.08,self.trim)
        else:
            m.quad([P(0,z0),P(L,z0),P(L,z1),P(0,z1)],self.wall)
            for h in holes:hx0,hz0,hx1,hz1=h.bounds;m.quad([P(hx0,hz0,-.03),P(hx1,hz0,-.03),P(hx1,hz1,-.03),P(hx0,hz1,-.03)],'glass')

def ring(m,g,out,inside,z0,z1,mat):
    """A band around a footprint (plinth, string course, cornice, parapet): from 'out' outside the wall to
    'inside' within it, mitred at the corners."""
    if z1-z0<.01:return
    inner=g.buffer(-inside,join_style=2);band=g.buffer(out,join_style=2).difference(inner) if not inner.is_empty else None
    if band is not None and not band.is_empty:m.shell(band,z0,z1,mat)

def union_of(shapes):
    shapes=[s for s in shapes if not s.is_empty];return unary_union(shapes) if shapes else None

def build_part(m,p,lod,mode,ground,others):
    """One part. 'others' are the outline's other parts: walls standing inside or against them, roofs inside a
    taller part and bottoms resting on a lower part are hidden, so they are not drawn (no buried triangles, no
    coincident faces)."""
    g=p.geometry if lod<3 else shapely.simplify(p.geometry,.4,preserve_topology=True)
    if g.is_empty:return
    pts=coords(g);x0,y0,x1,y1=g.bounds;step=max(4.,math.sqrt(g.area)/6)
    samples=[ground(x,y) for x,y in pts[::max(1,len(pts)//40)]]+[ground(x,y) for y in np.arange(y0,y1,step) for x in np.arange(x0,x1,step) if g.contains(Point(x,y))]
    gmin,gmax=min(samples),max(samples)
    z0=p.base;top=p.top;eave=top-p.roof_height
    zb=min(z0,gmin-.4) if p.base<=0 else z0
    r=roof(p,g,eave,lod)
    # Two parts of equal height over the same ground (an outline mapped again as a part, say) would give two coincident
    # roofs and walls: z-fighting in real-time engines and black shadow-ray artefacts in renders. The lower OSM key draws them.
    def wins(q):return q.top>=top+.05 or (abs(q.top-top)<.05 and q.key<p.key)
    over=union_of([q.geometry for q in others if q.base<=top+.05 and wins(q)])               # parts that enclose this roof
    under=union_of([q.geometry for q in others if q.top>=z0-.05 and q.base<=z0+.05]) if p.base>0 else None   # parts this one rests on
    def visible(pc):return pc if over is None else pc.difference(over)
    if mode=='surface':
        if p.shape=='flat' or not r.faces:
            for pc,(a,b,c) in r.pieces:m.surface(visible(pc),lambda x,y,a=a,b=b,c=c:a*x+b*y+c,p.roof)
        return
    def hidden(out_pt,in_pt,mid):
        """How high this wall is covered: by a part standing against it, or by a part whose own wall coincides."""
        h=-1e9
        for q in others:
            if q.base>max(zb,z0)+.1:continue
            if q.geometry.contains(out_pt):h=max(h,q.top)
            elif wins(q) and q.geometry.contains(in_pt) and q.geometry.boundary.distance(mid)<.05:h=max(h,q.top)
        return h
    detail=mode=='visual' and lod<3;fac=Facade(p,lod) if detail else None;seen_base=seen_eave=False
    for q in polys(g):
        q=orient(q,1)
        for rg in [q.exterior]+list(q.interiors):
            ps=np.asarray(rg.coords)[:,:2]
            for a,b in zip(ps,ps[1:]):
                L=float(np.linalg.norm(b-a))
                if L<1e-4:continue
                d=(b-a)/L;out=np.array([d[1],-d[0]]);h=min(hidden(Point(*(a+d*L*t+out*.2)),Point(*(a+d*L*t-out*.2)),Point(*(a+d*L*t))) for t in (.2,.5,.8))
                low=max(zb,h);floor_=max(z0,gmax,h)
                if low>=top-.01:continue
                seen_base|=h<max(z0,gmin)+1;seen_eave|=h<eave-.3
                drawn=fac is not None and L>=2.5 and eave-floor_>=2.6 and p.facade!='plain'
                if drawn:
                    if low<floor_-.01:m.quad([(*a,low),(*b,low),(*b,floor_),(*a,floor_)],fac.trim)
                    fac.draw(m,a,b,floor_,eave);low=eave
                for p0,p1,ta,tb in edge_tops(a,b,r):
                    if max(ta-low,tb-low)<.01:continue
                    m.quad([(*p0,low),(*p1,low),(*p1,max(tb,low)),(*p0,max(ta,low))],p.wall)
    for pc,(a,b,c) in r.pieces:m.surface(visible(pc),lambda x,y,a=a,b=b,c=c:a*x+b*y+c,p.roof)
    for verts,faces in r.faces:m.faces(verts,faces,p.roof)
    if p.base>0:
        bottom=g if under is None else g.difference(under)
        for t in tris(bottom):m.faces([(x,y,z0) for x,y in t],[[2,1,0]],p.wall)
    if not detail:return
    trim=fac.trim;H=eave-max(z0,gmin);roof_open=over is None or over.intersection(g).area<.95*g.area
    if p.base<=0 and lod<=1 and seen_base:ring(m,g,.08,.05,zb,gmax+.7,trim)
    if H>=3 and p.facade!='curtain' and seen_eave:ring(m,g,.25 if lod<2 else .15,.05,eave-.45,eave,trim)
    if lod==0 and p.facade=='plain' and H>=9 and seen_eave:
        for z in np.arange(max(z0,gmax)+4.5,eave-2.,4.5):ring(m,g,.06,.05,z-.09,z+.09,trim)
    if p.shape=='flat' and H>=5 and g.area>=30 and lod<=2 and roof_open and seen_eave:ring(m,g,0,.3,eave,eave+.8,trim)

def build(parts,ground):
    """The callback export_package expects: build(model, lod, mode) for lod 0-2, far (3) and both collisions."""
    def run(m,lod,mode):
        for p in parts:build_part(m,p,lod,mode,ground,[q for q in parts if q is not p])
    return run

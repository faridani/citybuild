"""Data-selected facade assemblies and foundations; shared joinery instances."""
import math,collections
import numpy as np
import shapely
from shapely.geometry import Point,Polygon,box,shape,LineString
from shapely.strtree import STRtree
from common import *
from mesh import Mesh,PALETTE,polys
from buildings import seed,cornice
from a2_kit import STYLES,SCHEMES,ROLE,make_part,shop,transform_into
import lidar_kit
import aerial_kit

def front_basis(g,roads):
    best=None
    for poly in polys(g):
        ring=list(shapely.geometry.polygon.orient(poly,sign=1).exterior.coords)
        for aa,bb in zip(ring,ring[1:]):
            a=np.array(aa);b=np.array(bb);length=np.linalg.norm(b-a)
            if length<1.:continue
            mid=(a+b)/2;r=roads.nearest_drive(Point(mid))
            if r is None:continue
            toward=np.array(r['line'].interpolate(r['line'].project(Point(mid))).coords[0])-mid;distance=np.linalg.norm(toward);out=np.array([(b-a)[1],-(b-a)[0]])/length
            if np.dot(toward,out)<distance*.35:continue
            score=distance-min(length,12)*.18
            if best is None or score<best[0]:best=(score,a,b,r)
    return best

UNKNOWN_YEAR=CONFIG.get('styles',{}).get('unknown_year')
# A city without an assessor roll (osm_tags) draws its houses with the Sunset family's facades, but not as San Francisco's
# Sunset rows: a house takes its measured roof, a street door rather than a recessed stair, and a garage in one of three.
OSM_HOUSES=UNKNOWN_YEAR=='osm_tags'
# San Francisco's geography in the fallback styles (the Sunset district west of x, the Edwardian flats east of x); off in
# cities without a roll unless their config names it.
SUNSET_WEST_OF=CONFIG.get('styles',{}).get('sunset_west_of_m',None if OSM_HOUSES else -3000)
EDWARDIAN_EAST_OF=CONFIG.get('styles',{}).get('edwardian_east_of_m',None if OSM_HOUSES else -2500)
# On a lot falling away from its street: daylight storeys under the main floor wherever the ground lies a storey below it.
LOWER_STOREYS=bool(CONFIG.get('styles',{}).get('lower_storeys'));LOWER_H=2.9
def lower_storeys(base,ground,most=2):
    # Floors of the storeys under a main floor at base that stand clear of the ground there, highest first.
    return [base-k*LOWER_H for k in range(1,most+1) if base-k*LOWER_H>=ground+.30]

def select_style(f):
    p=f['properties'];g=shape(f['geometry']);year=p.get('year_built') or 0;use=str(p.get('use','')).lower();hood=str(p.get('neighborhood','')).lower();h=p['height_m'];v=seed(f['id']);rect=np.asarray(g.minimum_rotated_rectangle.exterior.coords);width=min(np.linalg.norm(rect[1]-rect[0]),np.linalg.norm(rect[2]-rect[1]))
    if h>38:return 'masonry_tower' if year and year<1935 else 'curtain_tower' if year and year<1985 else 'glass_tower'
    if not year and UNKNOWN_YEAR=='osm_tags' and not str(p.get('attribute_source','')).startswith('DataSF') and h<=19 and g.area<=850:
        # Cities without an assessor roll (config styles.unknown_year = osm_tags): the OSM building type picks the family.
        b=str((p.get('tags') or {}).get('building','')).lower()
        if b in ('house','detached','bungalow','semidetached_house','yes') and width<18 and h<11:return STYLES[6+v%8]
        if b in ('apartments','residential','terrace','dormitory','yes'):return ['edwardian','marina','mediterranean','midcentury'][v%4]
        if b in ('commercial','retail','office','civic','public','hotel','school','university','church'):return 'infill' if v%2 else 'midcentury'
        if b in ('industrial','warehouse','manufacture','garage','garages','shed','service','hangar'):return 'midcentury'
    if ((SUNSET_WEST_OF is not None and g.centroid.x<SUNSET_WEST_OF) or 'sunset' in hood) and width<18 and h<17:return STYLES[6+v%8]
    if h>19 or g.area>850:return 'masonry_tower' if year and year<1935 else 'midcentury' if year and year<1980 else 'infill'
    if year and year<=1900:return STYLES[v%3] if year==1900 else 'italianate' if year<1885 else 'stick' if year<1893 else 'queen_anne'
    if year and year<=1918:return 'edwardian'
    if year and year<=1940:return 'marina' if v%2 else 'mediterranean'
    if year and year>=1980:return 'infill'
    if year and year>=1940:return 'midcentury'
    return 'edwardian' if h<17 and (EDWARDIAN_EAST_OF is None or g.centroid.x>EDWARDIAN_EAST_OF) else 'midcentury'

def style_plan():
    path=DATA/'a2-style-plan.json.gz';features={}
    for t in read_json(DATA/'index.json')['tiles']:
        for f in read_json(DATA/'Tiles'/(t['id']+'.json.gz'))['layers'].get('buildings',[]):features[f['id']]=f
    ids=sorted(features);geoms=[shape(features[i]['geometry']) for i in ids];tree=STRtree(geoms);plan={};adjacencies=0
    for k,ident in enumerate(ids):
        kind=select_style(features[ident]);neighbors=[j for j in tree.query(geoms[k],predicate='dwithin',distance=8) if int(j)!=k and geoms[k].intersection(geoms[int(j)]).area<.1];used={plan[ids[int(j)]]['scheme'] for j in neighbors if int(j)<k and plan[ids[int(j)]]['style']==kind};choice=seed(ident)%len(SCHEMES)
        if len(used)==len(SCHEMES):
            family=STYLES[:4] if kind in STYLES[:4] else STYLES[6:14] if kind.startswith('sunset') else ['masonry_tower','curtain_tower','glass_tower'] if 'tower' in kind else ['marina','mediterranean','midcentury','infill']
            for alternative in family:
                taken={plan[ids[int(j)]]['scheme'] for j in neighbors if int(j)<k and plan[ids[int(j)]]['style']==alternative}
                if len(taken)<len(SCHEMES):kind=alternative;used=taken;break
        for offset in range(len(SCHEMES)):
            if (choice+offset)%len(SCHEMES) not in used:choice=(choice+offset)%len(SCHEMES);break
        else:raise ValueError('Insufficient style/colour pairs for adjacency: '+ident)
        plan[ident]={'style':kind,'scheme':choice};adjacencies+=sum(int(j)<k for j in neighbors)
    write_json(path,{'schema':'citybuild-style-plan/2','selector_sha256':sha(Path(__file__)),'adjacency_distance_m':8,'adjacencies':int(adjacencies),'buildings':plan})
    print('STYLE PLAN',len(plan),adjacencies,flush=True);return plan

def register_palette():
    PALETTE.update(ROLE);PALETTE.update(aerial_kit.palette_entries())
    for i,s in enumerate(SCHEMES):
        for role,col in zip(['body','trim','accent'],s[1:]):PALETTE[f'a2_{i}_{role}']=(col,.91 if role=='body' else .86)
        PALETTE[f'a2_{i}_body_timber']=(s[1],.92)
        PALETTE[f'a2_{i}_body_shingle']=(s[1],.92)

def aerial_roofs(tile):
    """Optional roof colour swatches from aerial orthoimagery (aerial.py). Absent file: {}."""
    path=NEXT/'Data/Aerial'/(tile+'.json.gz')
    return {k:v['swatch'] for k,v in read_json(path)['buildings'].items()} if path.exists() else {}

def lidar_roofs(tile):
    """Optional per-tile roof evidence from USGS 3DEP lidar (f6_lidar.py --write-roofs). Absent file: {}."""
    path=NEXT/'Data/Lidar'/(tile+'.json.gz')
    return read_json(path)['buildings'] if path.exists() else {}

class Gable:
    """A ridge roof over any footprint: two planes meeting on the lidar ridge line; eaves at the wall top."""
    def __init__(self,g,L,eave,rise):
        t=math.radians(L['ridge_axis_deg']);self.u=np.array([math.cos(t),math.sin(t)]);self.n=np.array([-self.u[1],self.u[0]])
        self.vc=float(np.dot(np.asarray(L['centroid_enu_m']),self.n)+L['ridge_offset_m']);v=np.array([np.dot(np.asarray(q),self.n) for poly in polys(g) for q in poly.exterior.coords])
        self.vc=float(np.clip(self.vc,v.min()+.25*(v.max()-v.min()),v.max()-.25*(v.max()-v.min())));self.half=float(max(v.max()-self.vc,self.vc-v.min()));self.eave=eave;self.rise=rise;self.ridge=eave+rise
    def z(self,x,y):
        v=np.asarray(x)*self.n[0]+np.asarray(y)*self.n[1];return self.eave+self.rise*(1-np.abs(v-self.vc)/self.half)
    def halves(self,g):
        c=self.n*self.vc;L=5000.;u=self.u;n=self.n
        # The half-planes reach 5 km along the ridge from the frame's axis (c lies on it): a building farther out (all of
        # the East Bay and Marin, the edges of San Francisco) lay beyond them and lost its roof planes. Reach past it.
        x0,y0,x1,y1=g.bounds;far=max(abs(x*u[0]+y*u[1]) for x in (x0,x1) for y in (y0,y1))
        if far>L-1:L=far+5000.
        for sign in (1,-1):
            hp=Polygon([c-u*L,c+u*L,c+u*L+n*L*sign,c-u*L+n*L*sign]);part=g.intersection(hp)
            if not part.is_empty:yield part
    def band(self,mesh,a,b,low,mat,lift=0.):
        """Vertical band on edge a->b from low(x,y) up to the roof (plus lift), split at the ridge."""
        a=np.asarray(a,float);b=np.asarray(b,float);va=np.dot(a,self.n)-self.vc;vb=np.dot(b,self.n)-self.vc;pts=[a,b]
        if va*vb<0:t=va/(va-vb);pts=[a,a+(b-a)*t,b]
        for p,q in zip(pts,pts[1:]):
            zp=float(self.z(*p))+lift;zq=float(self.z(*q))+lift;lp=low(p);lq=low(q)
            if max(zp-lp,zq-lq)<.02:continue
            mesh.quad([(p[0],p[1],lp),(q[0],q[1],lq),(q[0],q[1],max(zq,lq)),(p[0],p[1],max(zp,lp))],mat)
    def build(self,mesh,foot,others,roof_mat,trim,wall_mat,street_edges,overhang=.32):
        """Roof planes with eave/rake overhang (clipped clear of neighbours), soffit, fascia and gable walls."""
        P=foot.buffer(overhang,join_style=2).difference(others).union(foot);P=shapely.make_valid(P)
        for half in self.halves(P):mesh.surface(half,self.z,roof_mat)
        ring=P.difference(foot.buffer(.01,join_style=2))
        for poly in polys(ring):
            for t in shapely.constrained_delaunay_triangles(poly).geoms:
                q=np.asarray(t.exterior.coords)[:3,:2];w=(q[1]-q[0])[0]*(q[2]-q[0])[1]-(q[1]-q[0])[1]*(q[2]-q[0])[0]
                if w>0:q=q[::-1]
                mesh.triangle(np.column_stack([q,self.z(q[:,0],q[:,1])-.07]),trim)
        for poly in polys(P):
            poly=shapely.geometry.polygon.orient(poly,sign=1)
            for ring_ in [poly.exterior]+list(poly.interiors):
                pts=list(ring_.coords)
                for a,b in zip(pts,pts[1:]):
                    if foot.buffer(.02).covers(LineString([a,b])):continue
                    self.band(mesh,a[:2],b[:2],lambda p:float(self.z(*p))-.07,trim)
        for poly in polys(foot):
            poly=shapely.geometry.polygon.orient(poly,sign=1)
            for ring_ in [poly.exterior]+list(poly.interiors):
                pts=list(ring_.coords)
                for a,b in zip(pts,pts[1:]):
                    street=any(LineString([a,b]).distance(e)<.05 for e in street_edges)
                    self.band(mesh,a[:2],b[:2],lambda p:self.eave,wall_mat(street))
                    if not street or getattr(self,'vc',None) is None:continue
                    va=np.dot(np.asarray(a[:2]),self.n)-self.vc;vb=np.dot(np.asarray(b[:2]),self.n)-self.vc
                    if va*vb<0:
                        # Raking bargeboard up both slopes of a street-facing gable.
                        t=va/(va-vb);m=np.asarray(a[:2])+(np.asarray(b[:2])-np.asarray(a[:2]))*t
                        for p,q in [(np.asarray(a[:2]),m),(m,np.asarray(b[:2]))]:mesh.bar([*p,float(self.z(*p))+.04],[*q,float(self.z(*q))+.04],.07,trim,4)

# Measured roof surfaces (lidar 'complex' roofs as a smoothed 1 m heightfield) read as lumpy at street level, so they are
# opt-in: sources.lidar.surface_roofs = true. Otherwise such roofs stay flat at the measured median, or tiered.
SURFACE_ROOFS=bool(CONFIG.get('sources',{}).get('lidar',{}).get('surface_roofs',False))
# Heights the lidar survey measured (sources.lidar.heights) stand on the ground under each footprint, which on a hillside
# lot lies well above or below the terrain at the building's front, where the generator otherwise sets it down.
MEASURED_GROUND=bool(CONFIG.get('sources',{}).get('lidar',{}).get('heights'))

def halfplane(n,c0,center,big=2000.):
    """{p : n.p <= c0} as a large polygon around center (kept local for precision)."""
    l=float(np.linalg.norm(n));nu=np.asarray(n,float)/l;c=c0/l;p0=np.asarray(center,float)-nu*(float(nu@np.asarray(center,float))-c);tt=np.array([-nu[1],nu[0]])
    return Polygon([p0-tt*big,p0+tt*big,p0+tt*big-nu*big,p0-tt*big-nu*big])

class Planes(Gable):
    """A measured roof that is the lowest of a few planes (lidar_kit.model_planes): hip, pyramid, mansard, gambrel or
    shed. Facets are the regions where each plane is lowest, cut exactly, so every triangle lies in its plane; walls
    follow the roof wherever it rises above the eave (gable ends, the high side of a shed, notches in a hip)."""
    def __init__(self,planes,eave):
        self.P=np.array(planes,float);self.eave=eave;self.ridge=None
    def z(self,x,y):return lidar_kit.planes_z(self.P,x,y)
    def halves(self,g):
        if g.is_empty:return
        c=np.array(g.centroid.coords[0]);K=len(self.P)
        for k in range(K):
            reg=g
            for m in range(K):
                if m==k:continue
                n=self.P[k,:2]-self.P[m,:2];c0=self.P[m,2]-self.P[k,2]
                if np.linalg.norm(n)<1e-9:
                    if c0<-1e-9 or (abs(c0)<=1e-9 and m<k):reg=None;break
                    continue
                reg=reg.intersection(halfplane(n,c0,c))
                if reg.is_empty:break
            if reg is not None and not reg.is_empty:
                reg=shapely.make_valid(reg);parts=[q for q in polys(reg) if q.area>1e-4]
                if parts:yield shapely.union_all(parts)
    def band(self,mesh,a,b,low,mat,lift=0.):
        a=np.asarray(a,float);b=np.asarray(b,float);d=b-a;A=self.P[:,0]*a[0]+self.P[:,1]*a[1]+self.P[:,2];B=self.P[:,0]*d[0]+self.P[:,1]*d[1];ts={0.,1.}
        for i in range(len(A)):
            for j in range(i+1,len(A)):
                if abs(B[i]-B[j])>1e-12:
                    t=(A[j]-A[i])/(B[i]-B[j])
                    if 1e-6<t<1-1e-6:ts.add(float(t))
        pts=[a+d*t for t in sorted(ts)]
        for p,q in zip(pts,pts[1:]):
            zp=float(self.z(*p))+lift;zq=float(self.z(*q))+lift;lp=low(p);lq=low(q)
            if max(zp-lp,zq-lq)<.02:continue
            mesh.quad([(p[0],p[1],lp),(q[0],q[1],lq),(q[0],q[1],max(zq,lq)),(p[0],p[1],max(zp,lp))],mat)

class Surface(Planes):
    """A measured roof surface (lidar 'complex' roofs): the smoothed 1 m survey heights, triangulated on the grid."""
    def __init__(self,surface,eave):
        self.f=lidar_kit.surface_z(surface);self.eave=eave;self.ridge=None
    def z(self,x,y):return self.f(x,y)
    def halves(self,g):
        if not g.is_empty:yield g
    def band(self,mesh,a,b,low,mat,lift=0.):
        a=np.asarray(a,float);b=np.asarray(b,float);d=b-a;ts={0.,1.}
        for k in (0,1):
            if abs(d[k])>1e-9:
                lo,hi=sorted((a[k],b[k]))
                for v in range(math.ceil(lo),math.floor(hi)+1):
                    t=(v-a[k])/d[k]
                    if 1e-6<t<1-1e-6:ts.add(float(t))
        pts=[a+d*t for t in sorted(ts)]
        for p,q in zip(pts,pts[1:]):
            zp=float(self.z(*p))+lift;zq=float(self.z(*q))+lift;lp=low(p);lq=low(q)
            if max(zp-lp,zq-lq)<.02:continue
            mesh.quad([(p[0],p[1],lp),(q[0],q[1],lq),(q[0],q[1],max(zq,lq)),(p[0],p[1],max(zp,lp))],mat)
    def build(self,mesh,foot,others,roof_mat,trim,wall_mat,street_edges,overhang=0.):
        mesh.surface(foot,self.z,roof_mat,step=1.0)
        for poly in polys(foot):
            poly=shapely.geometry.polygon.orient(poly,sign=1)
            for ring_ in [poly.exterior]+list(poly.interiors):
                pts=list(ring_.coords)
                for a,b in zip(pts,pts[1:]):
                    street=any(LineString([a,b]).distance(e)<.05 for e in street_edges)
                    self.band(mesh,a[:2],b[:2],lambda p:self.eave,wall_mat(street))

def measured_roof(L,g):
    """Roof object and wall-top height for a lidar fit other than gable and flat, or (None, None)."""
    shape_=L.get('shape')
    if shape_=='complex' and L.get('surface'):rf=Surface(L['surface'],0.)
    elif shape_ in ('hip','pyramid','mansard','gambrel','shed'):
        planes=lidar_kit.model_planes(L)
        if not planes:return None,None
        rf=Planes(planes,0.)
    else:return None,None
    ring=np.concatenate([np.asarray(q.exterior.coords)[:,:2] for q in polys(g)])
    if shape_=='complex':
        pts=[]
        for a,b in zip(ring,ring[1:]):
            n=max(1,int(np.linalg.norm(b-a)));pts.extend(a+(b-a)*k/n for k in range(n))
        ring=np.asarray(pts)
    zs=rf.z(ring[:,0],ring[:,1]);rf.eave=float(np.min(zs))
    core_=g.buffer(-1.,join_style=2)
    inner=np.concatenate([np.asarray(q.exterior.coords)[:,:2] for q in polys(core_)]) if not core_.is_empty else ring
    rf.ridge=float(max(np.max(rf.z(inner[:,0],inner[:,1])),L.get('ridge_m') or 0,rf.eave))
    return rf,rf.eave

class Assemblies:
 def __init__(self,core,mesh,roads):
    register_palette();self.core=core;self.mesh=mesh;self.roads=roads;self.records=[];self.foundation=[];self.entries=[];self.garages=[];self.plan=read_json(DATA/'a2-style-plan.json.gz')['buildings'];self.catalogue=read_json(NEXT/'Kit/catalogue.json');self.cache={};self.stats=collections.Counter()
    self.lidar={};self.aerial={};self.poi_tree=None;self.edges=[];self.neighbors=getattr(roads,'a3_buildings',[]);self.neighbor_shapes=[shape(f['geometry']) for f in self.neighbors];self.neighbor_tree=STRtree(self.neighbor_shapes)
 def put(self,ident,part,xy,z,yaw,s=(1,1,1),scheme=0):
    meta=self.catalogue['assets'][part];lo,hi=meta['lods'][0]['bounds_gltf_m'];lo=np.array([lo[0],-hi[2],lo[1]]);hi=np.array([hi[0],-meta['lods'][0]['bounds_gltf_m'][0][2],hi[1]])
    c=math.cos(yaw);si=math.sin(yaw);mat=np.array([[c*s[0],-si*s[1],0,xy[0]],[si*s[0],c*s[1],0,xy[1]],[0,0,s[2],z],[0,0,0,1]])
    import itertools
    pts=np.array(list(itertools.product(*zip(lo,hi))))@mat[:3,:3].T+mat[:3,3];bounds=box(*pts[:,:2].min(axis=0),*pts[:,:2].max(axis=0))
    if not bounds.intersects(self.core):return
    roles={r:f'a2_{scheme}_{r}' for r in ['body','trim','accent']}
    if part.split('/')[0] in STYLES[:4]:roles['body']+='_timber'
    roles['shingle']=f'a2_{scheme}_body_shingle'
    if self.core.covers(bounds):
        self.records.append({'id':ident,'asset':part,'position_enu_m':[float(xy[0]),float(xy[1]),float(z)],'yaw_degrees_enu':math.degrees(yaw),'scale':list(s),'scheme':scheme,'material_overrides':roles,'lod':0})
    else:
        if part not in self.cache:
            style,p=part.split('/');self.cache[part]=shop('' if p=='plain' else p,0) if style=='shop' else make_part(style,p,0)
        transformed=Mesh('clipped-part');transform_into(transformed,self.cache[part],matrix=mat)
        for role,parts in transformed.parts.items():
            a=np.concatenate(parts).reshape(-1,3,10)
            for tri in a:
                xyz=tri[:,:3][:,[0,2,1]]*np.array([1,-1,1]);self.mesh.triangle(xyz,roles.get(role,role),tri[:,6:8],tri[:,8:10])
    self.stats[part]+=1
 def build(self,mesh,far,f,roads,height,instances,core):
    g=shape(f['geometry']).simplify(.16,preserve_topology=True);p=f['properties'];ident=f['id'];plan=self.plan.get(ident) or {'style':select_style(f),'scheme':seed(ident)%len(SCHEMES)};kind=plan['style'];scheme=plan['scheme'];body=f'a2_{scheme}_body';trim=f'a2_{scheme}_trim';accent=f'a2_{scheme}_accent';basis=front_basis(g,roads);h=max(2.8,float(p['height_m']));v=seed(ident)
    if not basis:
        # A park/island building can have no motor street. Give its longest real
        # footprint edge an entrance rather than omitting the whole building.
        poly=max(polys(g),key=lambda p:p.area,default=None)
        if poly is None:return {'id':ident,'archetype':kind,'scheme':scheme,'omitted':'no polygonal footprint'}
        ring=list(shapely.geometry.polygon.orient(poly,sign=1).exterior.coords);a,b=max(zip(ring,ring[1:]),key=lambda ab:math.dist(*ab));basis=(0,np.array(a),np.array(b),{'class':'none','id':None})
    _,fa,fb,road=basis;d=(fb-fa)/np.linalg.norm(fb-fa);out=np.array([d[1],-d[0]]);mid=(fa+fb)/2;yaw=math.atan2(d[1],d[0]);frontz=float(roads.sidewalk_z(*mid));base=frontz+.09;roof=base+h
    # Lidar ridge roof: walls stop at the measured eave and a real two-plane roof rises to the measured ridge.
    L=self.lidar.get(ident);gable=None;lidar_flat=False;measured=None;levels=None
    # A lot more than 1 m above the terrain at its front (MEASURED_GROUND): the building stands on its measured ground
    # and steps lead down to the street.
    ground=L.get('lidar_ground_m') if MEASURED_GROUND and L else None
    if ground is not None and ground+.09-base>1.:base=ground+.09;roof=base+h
    # Roof colour: the aerial swatch of this roof when there is one (aerial.py), else the generator's defaults.
    colour=f'roof_aerial_{self.aerial[ident]}' if ident in self.aerial else None;flat_mat=colour or 'roof'
    if L and L.get('shape')=='gable' and 'tower' not in kind and not (kind.startswith('sunset') and not OSM_HOUSES):
        eave_h=L['eave_m']-base;rise=L['ridge_m']-L['eave_m']
        if 2.6<=eave_h<=h+4 and .8<=rise<=8:h=eave_h;roof=base+h;gable=L
    elif L and L.get('shape') in ('hip','pyramid','mansard','gambrel','shed')+(('complex',) if SURFACE_ROOFS else ()) and 'tower' not in kind:
        # Other measured roofs: walls stop at the lowest roof edge, the measured planes (or surface) rise from there.
        rf,top=measured_roof(L,g)
        if rf is not None and 2.6<=top-base<=h+4 and .5<=rf.ridge-top<=12:h=top-base;roof=base+h;measured=rf;gable=L
    elif L and L.get('tiers') and len(L['tiers'])>=2:
        # Stepped building: every measured level is its own tier (podium, setbacks, penthouse), replacing inferred ones.
        tops=[t['top_m'] for t in L['tiers']]
        if 2.6<=tops[0]-base and tops[-1]-base<=max(h*2.2+6,h+12):levels=L['tiers'];h=tops[-1]-base;roof=base+h
    if not gable and levels is None and L and L.get('shape')=='flat' and L.get('roof_m') is not None and L.get('hard_fraction',0)>=.6 and 'tower' not in kind:
        # Flat roof: the median of single-return roof cells inside the footprint, where the source height (OSM or
        # the 2010 survey median, standing on the front pavement) is more than 1 m off and the result is plausible.
        flat_h=L['roof_m']-base
        if abs(flat_h-h)>1. and 2.8<=flat_h<=h*1.8+3:h=flat_h;roof=base+h;lidar_flat=True
    if ground is not None and base-ground-.09>1. and not gable and levels is None and not lidar_flat:
        # A lot more than 1 m below its front: the building keeps the front's level (door, garage, the foundation
        # below them) and its walls stop at the measured top.
        h=max(2.8,ground+float(p['height_m'])-base);roof=base+h
    rect=np.asarray(g.minimum_rotated_rectangle.exterior.coords);footprint_width=min(np.linalg.norm(rect[1]-rect[0]),np.linalg.norm(rect[2]-rect[1]));source_already_has_bay=np.linalg.norm(fb-fa)<footprint_width*.62
    floors=max(1,round(h/(4.2 if 'tower' in kind else 3.15)));floors=min(floors,math.floor(h/2.5));floors=max(1,floors);fh=h/floors
    sunset=kind.startswith('sunset');historic=kind in STYLES[:4];use=str(p.get('use','')).lower();mixed=any(w in use for w in ['mixres','mixed']);retail='retail' in use or (mixed and road['class'] in ['primary','secondary','tertiary']) or (mixed and self.poi_tree is not None and len(self.poi_tree.query(g.buffer(3),predicate='intersects'))>0) or 'shop' in p.get('tags',{}) or p.get('tags',{}).get('building')=='retail'
    if historic:body+='_timber'
    if sunset and h<5.3:fh=h;floors=1
    row=sunset and not OSM_HOUSES   # one of San Francisco's Sunset rows: the recessed stair and the garage in every house
    # A continuous survey-shaped foundation reaches the street at every edge.
    lower=LOWER_STOREYS and 'tower' not in kind;side=0
    for poly in polys(g):
        ring=list(shapely.geometry.polygon.orient(poly,sign=1).exterior.coords)
        for a,b in zip(ring,ring[1:]):
            a=np.array(a);b=np.array(b);length=np.linalg.norm(b-a);count=max(1,math.ceil(length/3.));points=np.linspace(a,b,count+1);side+=1
            ground_points=(roads.yard_z if hasattr(roads,'yard_z') else roads.z)(points[:,0],points[:,1])
            if getattr(roads,'outer_near',None) is not None:
                # A front at the back of the pavement meets the pavement, not the hillside behind it.
                ground_points=np.where(shapely.intersects_xy(roads.outer_near,points[:,0],points[:,1]),np.minimum(ground_points,roads.sidewalk_z(points[:,0],points[:,1])),ground_points)
            ground_points=ground_points-.18
            for k,(aa,bb) in enumerate(zip(points,points[1:])):
                ga=float(ground_points[k]);gb=float(ground_points[k+1]);top=max(base+.28,ga+.24,gb+.24)
                if lower and length>=.82:
                    # Where the lot falls away (a hillside house below its street), the storeys under the main floor stand
                    # in daylight: the style's window in every other bay, one over another, wall between, and the plinth
                    # under the lowest.
                    dd=(b-a)/length;nn=np.array([dd[1],-dd[0]]);mid=(aa+bb)/2;storeys=lower_storeys(base,max(ga,gb)+.18) if not roads.building_union.covers(Point(mid+nn*.4)) else []
                    for j,z0 in enumerate(storeys):
                        if k%2==0 and np.linalg.norm(bb-aa)>=1.8:self.put(f'{ident}/lower/{side}/{j}/{k}',kind+'/window',mid,z0,math.atan2(dd[1],dd[0]),(np.linalg.norm(bb-aa)/2.4,1,LOWER_H/3.2),scheme)
                        else:mesh.wall(aa,bb,z0,z0+LOWER_H,body)
                    if storeys:top=storeys[-1]+.28
                mesh.quad([(*aa,ga),(*bb,gb),(*bb,top),(*aa,top)],'stone')
                if core.covers(Point((aa+bb)/2)):self.foundation.append({'building':ident,'a_enu_m':[*aa,ga],'b_enu_m':[*bb,gb],'top_m':top,'step_m':abs(gb-ga)})
    # Towers have a separate podium, shaft, inset top. Heights are source data;
    # setbacks are explicitly interpretation, not unavailable lidar roof sections.
    tiers=[(g,base,roof)]
    if levels:
        tiers=[(g,base,levels[0]['top_m'])];prev=g
        for lv in levels[1:]:
            reg=shapely.make_valid(shapely.union_all([Polygon(r) for r in lv['rings']])).intersection(prev)
            reg=shapely.union_all([q for q in polys(shapely.make_valid(reg)) if q.area>=12]) if not reg.is_empty else reg
            if reg.is_empty or lv['top_m']<=tiers[-1][2]+1:break
            tiers.append((reg,tiers[-1][2],lv['top_m']));prev=reg
        roof=tiers[-1][2];h=roof-base
    elif 'tower' in kind and h>25:
        podium=min(12.,h*.20);shaft=g.buffer(-min(1.6,math.sqrt(g.area)*.035),join_style=2);crown=shaft.buffer(-1.1,join_style=2)
        if not shaft.is_empty and not crown.is_empty:tiers=[(g,base,base+podium),(shaft,base+podium,roof-4),(crown,roof-4,roof)]
    placed=0;service_door=False;escape_used=False;gable_edges=[]
    for tier,(foot,low,high) in enumerate(tiers):
        if gable and tier==0:
            gab=measured if measured is not None else Gable(foot,gable,high,gable['ridge_m']-gable['eave_m']);simple=foot.simplify(2.0,preserve_topology=True)
            if measured is not None or foot.area<150:
                # Far meshes carry a measured roof other than a gable, and any small house's gable, as one block to mid-roof:
                # from the far LOD's distance a roof reads as its mass, and dense tiles keep to the 20,000-triangle far budget.
                far.prism(simple,low,(high+gab.ridge)/2 if gab.ridge else high,body,top=colour or 'slate');simple=Polygon()
            for poly in polys(simple):
                poly=shapely.geometry.polygon.orient(poly,sign=1)
                for ring in [poly.exterior]+list(poly.interiors):
                    pts=list(ring.coords)
                    for a,b in zip(pts,pts[1:]):far.wall(a[:2],b[:2],low,high,body);gab.band(far,a[:2],b[:2],lambda p:high,body)
            for half in gab.halves(simple):far.surface(half,gab.z,(colour or 'slate') if gable.get('shape','gable') in ('gable','hip','pyramid','mansard','gambrel') else flat_mat)
        else:
            if not levels or tier==0:far.prism(foot.simplify(2.0,preserve_topology=True),low,high,body,top=flat_mat)
            elif tier==len(tiers)-1:
                # Far meshes keep a measured stepped building's base and its tallest level only (the far budget).
                ff=foot.simplify(3.0,preserve_topology=True)
                if ff.area>=25:far.prism(ff,tiers[0][2],high,body,top=flat_mat)
            mesh.surface(foot.buffer(-.04,join_style=2),high+.12,flat_mat)
        tierfloors=max(1,round((high-low)/fh));tfh=(high-low)/tierfloors
        for poly in polys(foot):
            poly=shapely.geometry.polygon.orient(poly,sign=1);rings=[list(poly.exterior.coords)]+[list(r.coords) for r in poly.interiors]
            for edge,(aa,bb) in enumerate(pair for ring in rings for pair in zip(ring,ring[1:])):
                aa=np.array(aa);bb=np.array(bb);length=np.linalg.norm(bb-aa)
                if length<.05:continue
                dd=(bb-aa)/length;nn=np.array([dd[1],-dd[0]]);center=(aa+bb)/2;angle=math.atan2(dd[1],dd[0]);front=abs(np.dot(dd,d))>.98 and np.linalg.norm(center-mid)<length*.51+2 and tier==0
                adjoining=tier==0 and roads.building_union.covers(Point(center+nn*.4));r=roads.nearest_drive(Point(center));toward=np.array(r['line'].interpolate(r['line'].project(Point(center))).coords[0])-center if r else np.zeros(2);distance=np.linalg.norm(toward);street=r is not None and distance<r['width']/2+12 and np.dot(toward,nn)>distance*.50
                # Occlusion is height-aware. A shorter neighbour cannot hide an
                # upper storey; an open gap gets service windows and weathering.
                probes=[Point(aa+dd*length*t+nn*.40) for t in [.15,.5,.85]];occluder=[]
                for probe in probes:
                    hits=[int(j) for j in self.neighbor_tree.query(probe,predicate='intersects') if self.neighbors[int(j)]['id']!=ident]
                    occluder.append(max((float(self.neighbors[j]['properties']['height_m']) for j in hits),default=0))
                hidden_to=min(occluder);street=(front or street) and not (hidden_to>0)
                if street and r is not None:
                    target=center+toward;ray=LineString([center+nn*.45,target]);blocked=any(self.neighbors[int(j)]['id']!=ident for j in self.neighbor_tree.query(ray,predicate='intersects'))
                    street=not blocked and distance<r['width']/2+24
                detailed=length>=.82
                self.edges.append({'building':ident,'tier':tier,'edge':edge,'length_m':float(length),'street':bool(street),'hidden_height_m':hidden_to,'top_m':high,'base_m':base})
                if not detailed:mesh.wall(aa,bb,low,high,body);continue
                cells=max(1,round(length/(4.8 if not street else 4.1 if 'tower' in kind else 3.1 if front else 3.8)));cw=length/cells
                upper_cells=cells
                for floor in range(tierfloors):
                    z=low+floor*tfh
                    cells=max(1,round(length/8)) if tier==0 and floor==0 and street and 'tower' in kind else upper_cells;cw=length/cells
                    grounds=roads.sidewalk_z((aa[0]+dd[0]*cw*(np.arange(cells)+.5)),(aa[1]+dd[1]*cw*(np.arange(cells)+.5)))
                    if not street and z+tfh<=base+hidden_to-.3:
                        mesh.wall(aa,bb,z,z+tfh,body);continue
                    for col in range(cells):
                        c=aa+dd*cw*(col+.5);ground=float(grounds[col]);part='window' if front and (tier==0 or kind!='masonry_tower') else 'secondary_window'
                        if not street:
                            part='secondary_window' if kind in ['glass_tower','curtain_tower'] else 'service/window'
                            if floor==0 and tier==0 and col==cells//2 and hidden_to==0 and not service_door:part='service/door';service_door=True
                            elif kind not in ['glass_tower','curtain_tower'] and col%2!=(v+edge)%2:
                                mesh.wall(aa+dd*cw*col,aa+dd*cw*(col+1),z,z+tfh,body);continue
                        elif tier==0 and floor==0 and 'tower' in kind:part='lobby_entry' if col%3==0 else 'lobby_retail'
                        elif tier==0 and floor==0 and retail:part='shop/'+((self.sign_for(c) or ['CAFE','BOOKS','LAUNDRY','MARKET'][v%4]) if col==cells//2 and length>3 else 'plain')
                        elif tier==0 and floor==0 and front:
                            if col==cells-1:part='tunnel_entry' if row and floors>=2 and cells>=2 and g.covers(Point(c-nn*8.2)) else 'entry'
                            elif (row or (v%3==0 and not historic)) and col==0 and cw>2.3:part='garage'
                        elif floor>0 and col==0 and front and not source_already_has_bay and kind in STYLES[:4]+['marina','sunset_bay','sunset_french','sunset_tudor','sunset_streamline']:part='bay'
                        key=part if '/' in part else kind+'/'+part
                        # If grade buries the opening, use real solid foundation masonry.
                        if ground>z+.65 and part not in ['entry','tunnel_entry','garage']:
                            mesh.wall(aa+dd*cw*col,aa+dd*cw*(col+1),z,z+tfh,'stone');continue
                        if part=='tunnel_entry':
                            footz=max(z,ground+.04);self.put(f'{ident}/{tier}/{edge}/{floor}/{col}',key,c,footz,angle,(cw/2.4,1,tfh/3.2),scheme)
                            if core.covers(Point(c)):self.entries.append({'building':ident,'type':'recessed_tunnel','steps':23,'rise_m':tfh,'tread_m':.30,'landings':1,'landing_m':.9,'door_enu_m':[*(c-nn*7.8),footz+tfh],'foot_enu_m':[*c,footz]})
                        elif part=='entry':
                            doorz=max(z+.08,ground+.20);lift=doorz-z
                            self.put(f'{ident}/{tier}/{edge}/{floor}/{col}',key,c,doorz,angle,(cw/2.4,1,max(.94,(tfh-lift)/3.2)),scheme)
                            run=max(.84,(doorz-ground)/.17*.30)
                            for _ in range(4):
                                bottom=c+nn*run;bottomz=float(roads.support_z(*bottom));rise=doorz-bottomz;steps=max(1,math.ceil(max(0,rise)/.175));run=max(run,steps*.28)
                            bottom=c+nn*run;bottomz=float(roads.support_z(*bottom));rise=doorz-bottomz
                            if rise>.06:
                                steps=max(1,math.ceil(rise/.175));depth=run/steps
                                for step in range(steps):
                                    near=run-step*depth;back=max(0,near-depth);pg=Polygon([c-dd*.55+nn*back,c+dd*.55+nn*back,c+dd*.55+nn*near,c-dd*.55+nn*near]);mesh.prism(pg,bottomz-.05, bottomz+(step+1)*rise/steps,'stone')
                                for side in [-1,1]:
                                    a=c+dd*.6*side;b=a+nn*run;mesh.bar([*a,doorz+.9],[*b,bottomz+.9],.021,'metal',6)
                                    for t in [0,.5,1]:q=a+(b-a)*t;zz=doorz*(1-t)+bottomz*t;mesh.bar([*q,zz],[*q,zz+.9],.018,'metal',4)
                                if core.covers(Point(c)):self.entries.append({'building':ident,'steps':steps,'rise_m':rise,'tread_m':depth,'door_enu_m':[*c,doorz],'foot_enu_m':[*bottom,bottomz]})
                            if historic and v%3==0:self.put(ident+'/porch',kind+'/porch',c,doorz,angle,(1,1,1),scheme)
                        else:
                            self.put(f'{ident}/{tier}/{edge}/{floor}/{col}',key,c,z,angle,(cw/2.4,1,tfh/3.2),scheme)
                        if part=='garage':self.garages.append({'building':ident,'center':c.tolist(),'outward':nn.tolist(),'width_m':cw*.87,'door_z_m':z+.02,'road_id':r['id'] if r else road['id']})
                        placed+=1
                    if street:
                        for part,zz in ([('base',z)] if floor==0 else [])+[('belt',z+tfh-.14)]:self.put(f'{ident}/{tier}/{edge}/{floor}/{part}',kind+'/'+part,center,zz,angle,(length/2.4,1,1),scheme)
                    elif floor>0 and tier==0 and length>4 and hidden_to==0 and (v+edge)%13==0 and h<32:
                        self.put(f'{ident}/{tier}/{edge}/{floor}/escape','service/fire_escape',center,z+.20,angle,scheme=scheme)
                for col in range(cells):
                    c=aa+dd*cw*(col+.5)
                    if street and front and historic:self.put(f'{ident}/{tier}/{edge}/{col}/cornice',kind+'/cornice',c,high-.10,angle,(cw/2.4,1,1),scheme)
                if street and not(front and historic):self.put(f'{ident}/{tier}/{edge}/cornice',kind+'/cornice_plain',center,high-.10,angle,(length/2.4,1,1),scheme)
                if gable:
                    if street:gable_edges.append(LineString([aa,bb]))
                    continue
                self.put(f'{ident}/{tier}/{edge}/parapet',kind+'/parapet' if street else 'service/parapet',center,high+.12,angle,(length/2.4,1,1),scheme)
                if street and front and len(tiers)==1 and v%3!=0:self.put(ident+'/roof-front',kind+'/roof_front',center,high+.87,angle,(min(length/2.4,2.0),1,1),scheme)
        if gable and tier==0:
            near=[self.neighbor_shapes[int(j)] for j in self.neighbor_tree.query(foot.buffer(.6)) if self.neighbors[int(j)]['id']!=ident]
            others=shapely.unary_union(near).buffer(.03,join_style=2) if near else Polygon()
            shingle=body.replace('_timber','')+'_shingle'
            shape_=gable.get('shape','gable');pitched_mat=(colour or 'slate') if shape_ in ('gable','hip','pyramid','mansard','gambrel') else flat_mat
            if shape_=='complex':gab.build(mesh,foot,others,pitched_mat,trim,lambda street:shingle if street and historic else body,gable_edges)
            else:gab.build(mesh,foot,others,pitched_mat,trim,lambda street:shingle if street and historic else body,gable_edges,overhang=.15 if shape_ in ('mansard','shed') else .32)
            continue
        # Caps around all roof edges, including the party walls.
        coping=foot.buffer(.07,join_style=2);mesh.surface(coping.difference(foot.buffer(-.04,join_style=2)),high+.12,trim)
        for poly in polys(coping):
            points=list(shapely.geometry.polygon.orient(poly,sign=1).exterior.coords)
            for a,b in zip(points,points[1:]):mesh.wall(a,b,high,high+.12,trim)
    inset=tiers[-1][0].buffer(-1.6,join_style=2)
    if not inset.is_empty:
        c=np.array(inset.representative_point().coords[0]);part='chimney' if historic or sunset else 'plant'
        if gable:
            if (historic or v%2) and gable.get('shape','gable') in ('gable','hip','pyramid','gambrel'):self.put(ident+'/roof-chimney',kind+'/chimney' if historic else 'edwardian/chimney',c,float(gab.z(*c))-.45,yaw,scheme=scheme)
            return self.pitched_record(ident,kind,scheme,base,h,floors,gable,gab,placed,p,(historic or v%2) and gable.get('shape','gable') in ('gable','hip','pyramid','gambrel'))
        self.put(ident+'/roof-'+part,kind+'/'+part,c,roof+.15,yaw,scheme=scheme)
        q=c+d*1.4
        if inset.covers(Point(q)) and v%3==1:self.put(ident+'/skylight',kind+'/skylight',q,roof+.16,yaw,scheme=scheme)
        variant=['bulkhead','gable','sawtooth','deck','duct'][v%5]
        if 'tower' in kind:variant='tank' if kind=='masonry_tower' and v%9==0 else 'bulkhead' if v%2 else 'duct'
        for offset in [(-2.5,0),(0,3),(2.5,0),(0,-3)]:
            q=c+d*offset[0]-out*offset[1]
            if inset.covers(Point(q).buffer(2.0)):
                self.put(ident+'/roof-'+variant,'roof/'+variant,q,roof+.15,yaw,scheme=scheme);break
        if False: # A3 uses the shared deck above; retained A2 construction is reference.
            deck=box(c[0]-1.4,c[1]-1.4,c[0]+1.4,c[1]+1.4).intersection(inset);mesh.prism(deck,roof+.06,roof+.17,'wood')
            for poly in polys(deck):
                pp=list(poly.exterior.coords)
                for a,b in zip(pp,pp[1:]):
                    mesh.bar([*a,roof+1.15],[*b,roof+1.15],.025,'metal',4)
                    for t in np.arange(0,1,.2):q=np.array(a)*(1-t)+np.array(b)*t;mesh.bar([*q,roof+.17],[*q,roof+1.15],.018,'metal',4)
    if gable:return self.pitched_record(ident,kind,scheme,base,h,floors,gable,gab,placed,p,False)
    if levels:return {'id':ident,'archetype':kind,'scheme':scheme,'scheme_name':SCHEMES[scheme][0],'base_m':base,'height_m':h,'storeys_generated':floors,'roof_grammar':'flat roofs on every level measured by USGS 3DEP lidar, parapets and roof plant','roof_form':'tiers lidar','tiers':[{'top_m':round(t[2],2),'area_m2':round(t[0].area,1)} for t in tiers],'kit_cells':placed,'year_built':p.get('year_built'),'use':p.get('use'),'setbacks_source':'USGS 3DEP lidar levels'}
    return {**({'height_source':'USGS 3DEP lidar roof median'} if lidar_flat else {}),'id':ident,'archetype':kind,'scheme':scheme,'scheme_name':SCHEMES[scheme][0],'base_m':base,'height_m':h,'storeys_generated':floors,'roof_grammar':'A3 seeded tar/parapet, bulkhead/gable/sawtooth/deck/duct; occasional masonry-tower tank','kit_cells':placed,'year_built':p.get('year_built'),'use':p.get('use'),'setbacks_source':'inferred from measured total height and footprint, lidar tier profiles unavailable' if len(tiers)>1 else None}

SIGNS=[('CAFE',('cafe','coffee','tea','bakery','dessert','juice')),('BOOKS',('book','library','stationery','newsstand','comic')),
       ('LAUNDRY',('laundr','dry_clean','tailor','alteration')),('MARKET',('grocery','market','convenience','supermarket','deli','liquor','food_store','specialty_food'))]
def _sign_for(self,c):
    """The shop sign the nearest place category (Overture or OSM, within 12 m of the shop front) asks for, or None."""
    cats=getattr(self,'_cats',None)
    if cats is None:
        pts=[];kinds=[]
        for f in getattr(self.roads,'a3_pois',[]):
            cat=str(f.get('properties',{}).get('category') or f.get('properties',{}).get('tags',{}).get('shop') or f.get('properties',{}).get('tags',{}).get('amenity') or '').lower()
            if cat:pts.append(shape(f['geometry']).representative_point());kinds.append(cat)
        self._cats=cats=(STRtree(pts),pts,kinds) if pts else False
    if not cats:return None
    tree,pts,kinds=cats;k=tree.nearest(Point(c))
    if k is None or pts[int(k)].distance(Point(c))>12:return None
    for sign,words in SIGNS:
        if any(w in kinds[int(k)] for w in words):return sign
    return None
Assemblies.sign_for=_sign_for

def _pitched_record(self,ident,kind,scheme,base,h,floors,L,gab,placed,p,chimney):
    shape_=L.get('shape','gable')
    grammar={'gable':'ridge roof from USGS 3DEP lidar (eave, ridge, axis), slate shingles','hip':'hipped roof from USGS 3DEP lidar (hull walls, pitch, eave), slate',
             'pyramid':'pyramid roof from USGS 3DEP lidar, slate','mansard':'mansard from USGS 3DEP lidar (steep lower band, level top), slate',
             'gambrel':'gambrel from USGS 3DEP lidar (two pitches per side), slate','shed':'shed roof: the measured USGS 3DEP lidar plane',
             'complex':'measured USGS 3DEP lidar roof surface (smoothed 1 m grid)'}[shape_]
    return {'id':ident,'archetype':kind,'scheme':scheme,'scheme_name':SCHEMES[scheme][0],'base_m':base,'height_m':h,'storeys_generated':floors,'roof_grammar':grammar+(', chimney' if chimney else ''),'roof_form':shape_+' lidar','ridge_m':gab.ridge,'kit_cells':placed,'year_built':p.get('year_built'),'use':p.get('use'),'setbacks_source':None}
Assemblies.pitched_record=_pitched_record

if __name__=='__main__':style_plan()

"""Cross-section reconciliation, stair flights, retaining walls and unoccupied parking slots."""
import math,collections
import numpy as np
from shapely.strtree import STRtree
import shapely
from shapely.geometry import Point,Polygon,box,shape,LineString
from shapely.ops import unary_union
from scipy.spatial import cKDTree
from roads import Roads
from buildings import seed
from mesh import polys
from common import *

class GradedRoads(Roads):
 def __init__(self,features,height,landmarks,controls=()):
    super().__init__(features,height,landmarks,controls);self.garage_ramps=[];self.engineering=[];self.prop_exclusions=[];self.parking=[]
    # Road samples already share junction elevations. Extend their longitudinal
    # plane across the FULL pavement; do not interpolate back into hillside DEM.
    self.original_sw=self.sw.copy();self.sw=self.sw+5.0
    self.stair_area=unary_union([r['poly'] for r in self.roads if r['class']=='steps' and not r['tunnel']])
    self.wells=[];self.aprons=[];self.crossing_positions=[np.array(shape(f['geometry']).coords[0]) for f in controls if f['properties']['tags'].get('highway')=='crossing' and shape(f['geometry']).geom_type=='Point']
 def set_buildings(self,layers):
    from a2_architecture import select_style,front_basis
    for f in layers.get('buildings',[]):
        g=shape(f['geometry']).simplify(.16,preserve_topology=True);basis=front_basis(g,self)
        if not basis or f['properties'].get('landmark_excluded'):continue
        kind=select_style(f);historic=kind in ['italianate','stick','queen_anne','edwardian'];use=str(f['properties'].get('use','')).lower();tags=f['properties'].get('tags',{});retail='retail' in use or (any(s in use for s in ['mixres','mixed']) and basis[3]['class'] in ['primary','secondary','tertiary']) or 'shop' in tags or tags.get('building')=='retail'
        if retail or 'tower' in kind or not(kind.startswith('sunset') or (seed(f['id'])%3==0 and not historic)):continue
        _,a,b,r=basis;length=np.linalg.norm(b-a);d=(b-a)/length;n=np.array([d[1],-d[0]]);cells=max(1,round(length/3.1));cw=length/cells
        if cells<2 or cw<=2.3:continue
        c=a+d*cw*.5;along=r['line'].project(Point(c));center=np.array(r['line'].interpolate(along).coords[0]);direction=c-center;direction/=max(np.linalg.norm(direction),1e-8);curb=center+direction*r['width']/2
        self.garage_ramps.append({'building':f['id'],'center':c,'curb':curb,'width':cw*.87,'tangent':d,'road_id':r['id']})
        self.aprons.append(Polygon([c-d*cw*.44,c+d*cw*.44,curb+d*cw*.56,curb-d*cw*.56]))
    self.apron_area=unary_union(self.aprons);self.outer=self.outer.union(self.apron_area);self.sidewalk=self.outer.difference(self.surface);self.garage_tree=cKDTree([r['curb'] for r in self.garage_ramps]) if self.garage_ramps else None
    self.garage_centers=np.array([r['curb'] for r in self.garage_ramps]);self.garage_tangents=np.array([r['tangent'] for r in self.garage_ramps]);self.garage_widths=np.array([r['width'] for r in self.garage_ramps])
    self.grade_front_yards(layers)
 def grade_front_yards(self,layers):
    """Hillside front yards (F6). A house stands at pavement level; its front strip kept the raw hillside, so a
    retaining wall along the pavement and a foundation wall hid the ground floor. Where the front is set back
    0.35-7 m and the strip's ground stands >0.5 m above the floor, the strip becomes a forecourt ramping from the
    floor at the facade to the pavement edge; side walls meet higher neighbours (engineering())."""
    from a2_architecture import front_basis
    self.yard_strips=[];self.foot_union=unary_union([shape(f['geometry']) for f in layers.get('buildings',[])]);taken=Polygon();blocked=self.foot_union.buffer(.02)
    for f in layers.get('buildings',[]):
        if f['properties'].get('landmark_excluded'):continue
        g=shape(f['geometry']).simplify(.16,preserve_topology=True);basis=front_basis(g,self)
        if not basis:continue
        _,a,b,r=basis;length=float(np.linalg.norm(b-a))
        if length<2:continue
        d=(b-a)/length;out=np.array([d[1],-d[0]]);mid=(a+b)/2;hit=LineString([mid,mid+out*9]).intersection(self.outer)
        if hit.is_empty:continue
        D=float(Point(mid).distance(hit))
        if not .05<=D<=7:continue
        floor=float(self.sidewalk_z(*mid))+.09-.04
        strip=Polygon([a,b,b+out*(D+.4),a+out*(D+.4)]).difference(self.outer).difference(blocked).difference(taken)
        strip=unary_union([q for q in polys(strip) if q.area>.5])
        if strip.is_empty or strip.area<1.5:continue
        c=strip.representative_point()
        if float(self.z(c.x,c.y))<floor+.5:continue
        self.yard_strips.append({'poly':strip,'mid':mid,'d':d,'out':out,'depth':D,'floor':floor,'building':f['id']});taken=taken.union(strip)
    self.yard_union=taken;self.yard_tree=STRtree([y['poly'] for y in self.yard_strips]) if self.yard_strips else None
    self.outer_near=self.outer.buffer(.4);shapely.prepare(self.outer_near);self.foot_near=self.foot_union.buffer(.05);shapely.prepare(self.foot_near)
 def strip_z(self,k,x,y):
    y_=self.yard_strips[k];x=np.asarray(x,float);y=np.asarray(y,float);dx=x-y_["mid"][0];dy=y-y_["mid"][1]
    along=dx*y_['d'][0]+dy*y_['d'][1];t=np.clip((dx*y_['out'][0]+dy*y_['out'][1])/y_['depth'],0,1);edge=y_['mid'][None,:]+np.outer(along,y_['d'])+y_['out']*y_['depth']
    pave=np.asarray(self.sidewalk_z(edge[:,0],edge[:,1]),float).reshape(x.shape);return y_['floor']+(pave-y_['floor'])*t
 def yard_z(self,x,y):
    """Terrain height with graded front yards (strip boundaries included, 0.1 m tolerance)."""
    x,y=np.broadcast_arrays(np.asarray(x,float),np.asarray(y,float));z=np.array(self.z(x,y),float).reshape(x.shape)
    if getattr(self,'yard_tree',None) is None:return z
    flat=z.reshape(-1);xs=x.reshape(-1);ys=y.reshape(-1);pairs=self.yard_tree.query(shapely.points(xs,ys),predicate='dwithin',distance=.1)
    for k in np.unique(pairs[1]) if len(pairs[1]) else []:
        sel=pairs[0][pairs[1]==k];flat[sel]=self.strip_z(int(k),xs[sel],ys[sel])
    return flat.reshape(x.shape)
 def sidewalk_z(self,x,y):
    x,y=np.broadcast_arrays(np.asarray(x,float),np.asarray(y,float));z=super().sidewalk_z(x,y)
    # Smoothly lower the kerb at every inferred garage mouth; joins are C1.
    if getattr(self,'garage_tree',None):
        pts=np.column_stack([x.ravel(),y.ravel()]);dist,ix=self.garage_tree.query(pts);centers=self.garage_centers[ix];tangents=self.garage_tangents[ix];widths=self.garage_widths[ix];delta=pts-centers;u=(delta*tangents).sum(axis=1);v=-delta[:,0]*tangents[:,1]+delta[:,1]*tangents[:,0];w=np.clip((widths*.65+.4-np.abs(u))/.45,0,1)*np.clip((2.-np.abs(v))/1.6,0,1);w=w*w*(3-2*w);z-=.115*w.reshape(x.shape)
    return z
 def support_z(self,x,y):
    x,y=np.broadcast_arrays(np.asarray(x,float),np.asarray(y,float));z=self.z(x,y);return np.where(shapely.intersects_xy(self.sidewalk,x,y),self.sidewalk_z(x,y),np.where(shapely.intersects_xy(self.surface,x,y),z+.015,z))

def reconcile(instances,roads,building_union,core):
    """Move only stem/footprint positions, preserve source coordinate provenance."""
    out=[];excluded=[];sidewalk=roads.sidewalk.difference(building_union.buffer(.25));shapely.prepare(sidewalk)
    for r in instances:
        if r['asset']=='car':continue
        p=Point(r['position_enu_m'][:2]);is_tree=r['asset'].startswith('tree');park=is_tree and 'park planting' in r['source'];radius=.38 if is_tree else .25 if r['asset'] not in ['bench','shelter'] else 1.0
        if park and roads.outer.distance(p)>1:
            r['position_enu_m'][2]=float(roads.z(p.x,p.y));out.append(r);continue
        # Mapped park/plaza furniture (OSM benches, bins) stays where mapped on open ground; it is not street
        # furniture to drag onto the nearest kerb (benches moved up to 28 m, two onto one spot on a stair).
        if r['asset'] in ['bench','bin'] and r['source'].startswith('OSM') and not roads.sidewalk.covers(p.buffer(radius)):
            disc=p.buffer(radius)
            if not (roads.surface.intersects(disc) or roads.stair_area.intersects(disc) or building_union.intersects(disc) or roads.apron_area.distance(p)<radius+.35 or not core.covers(disc)):
                r['support_radius_m']=radius;r['position_enu_m'][2]=float(roads.z(p.x,p.y));r['placement_adjustment']='kept at mapped park/plaza position';out.append(r);continue
        if not sidewalk.covers(p.buffer(radius)):
            near=roads.nearest_drive(p)
            if near is None:excluded.append({'id':r['id'],'reason':'no pavement strip'});continue
            s=near['line'].project(p);c=np.array(near['line'].interpolate(s).coords[0]);a=np.array(near['line'].interpolate(max(0,s-.25)).coords[0]);b=np.array(near['line'].interpolate(min(near['line'].length,s+.25)).coords[0]);d=(b-a)/max(np.linalg.norm(b-a),1e-8);n=np.array([-d[1],d[0]]);sign=1 if np.dot(np.array(p.coords[0])-c,n)>=0 else -1
            candidates=[c+n*sign*(near['width']/2+offset) for offset in [.85,1.2,1.6]];q=next((q for q in candidates if core.covers(Point(q).buffer(radius)) and sidewalk.covers(Point(q).buffer(radius)) and roads.apron_area.distance(Point(q))>radius+.4),None)
            if q is None:excluded.append({'id':r['id'],'reason':'no clear pavement strip after carriageway/building/driveway exclusion'});continue
            r['source_position_enu_m']=r['position_enu_m'];r['position_enu_m']=[float(q[0]),float(q[1]),float(roads.sidewalk_z(*q))];r['placement_adjustment']='nearest same-side clear pavement strip';p=Point(q)
        if roads.apron_area.distance(p)<radius+.35:excluded.append({'id':r['id'],'reason':'driveway exclusion'});continue
        r['support_radius_m']=radius;r['position_enu_m'][2]=float(roads.sidewalk_z(p.x,p.y));out.append(r)
        if is_tree:roads.wells.append(p.buffer(.60,quad_segs=4))
    roads.prop_exclusions=excluded;return out

def engineering(mesh,roads,core,instances):
    records=[]
    # Actual mapped treads, flights <=12 risers and 1 m landings. The underlying
    # ramp is removed from the transport surface by the A2 generation adapter.
    for r in roads.roads:
        if r['class']!='steps' or r['tunnel'] or not r['poly'].intersects(core):continue
        line=r['line'];start=np.array(line.coords[0]);end=np.array(line.coords[-1]);za=float(roads.z(*start));zb=float(roads.z(*end))
        if za>zb:start,end=end,start;za,zb=zb,za
        rise=zb-za
        if rise<.08:continue
        count=max(1,math.ceil(rise/.175));landings=(count-1)//12;landing_len=min(1.,line.length*.2/max(1,landings));run=(line.length-landings*landing_len)/count
        # Curving paths use their actual mapped line, reversed when necessary.
        from shapely.geometry import LineString
        line=LineString(list(line.coords)[::-1]) if np.linalg.norm(start-np.array(line.coords[0]))>.001 else line
        station=0.;segments=[]
        for k in range(count):
            islanding=k>0 and k%12==0
            if islanding:segments.append((station,station+landing_len,za+k*rise/count,True));station+=landing_len
            segments.append((station,station+run,za+(k+1)*rise/count,False));station+=run
        for s0,s1,z,landing in segments:
            a=np.array(line.interpolate(s0).coords[0]);b=np.array(line.interpolate(min(line.length,s1)).coords[0]);d=(b-a)/max(np.linalg.norm(b-a),1e-8);n=np.array([-d[1],d[0]])*r['width']*.49;pg=Polygon([a-n,b-n,b+n,a+n]);bottom=min(z-rise/count-.04,float(roads.z(*a))-.1,float(roads.z(*b))-.1);mesh.prism(pg,bottom,z,'stone')
            for side in [-1,1]:
                aa=a+n*side;bb=b+n*side;mesh.bar([*aa,z+.90],[*bb,z+.90],.022,'metal',6)
                if landing or int(s0/max(.1,run))%3==0:mesh.bar([*aa,z],[*aa,z+.9],.018,'metal',4)
        records.append({'id':r['id'],'type':'mapped_stairs','risers':count,'riser_m':rise/count,'tread_m':run,'landings':landings,'landing_m':landing_len,'width_m':r['width'],'bottom_m':za,'top_m':zb})
    # Vertical retaining faces replace the exposed DEM skirts beyond pavement.
    for poly in polys(roads.outer.intersection(core)):
        ring=list(poly.exterior.coords)
        for a,b in zip(ring,ring[1:]):
            a=np.array(a);b=np.array(b);length=np.linalg.norm(b-a)
            if length<.05:continue
            d=(b-a)/length;n=np.array([d[1],-d[0]]);n=n if not roads.outer.covers(Point((a+b)/2+n*.1)) else -n
            points=np.linspace(a,b,max(2,math.ceil(length/2)+1))
            bottoms=roads.sidewalk_z(points[:,0],points[:,1]);tops=roads.height(points[:,0]+n[0]*3,points[:,1]+n[1]*3)
            if getattr(roads,'foot_near',None) is not None:
                # The wall holds the terrain that is actually there: the highest delivered ground within 2 m of the
                # edge, never higher than the hillside 3 m out. Ground inside a building does not count (a house at
                # the back of the pavement retains its own ground), and graded forecourts sit at the pavement.
                near=np.full(len(points),-np.inf)
                for k in (.4,1.,2.):
                    q=points+n*k;inside=shapely.intersects_xy(roads.foot_near,q[:,0],q[:,1]);near=np.maximum(near,np.where(inside,-np.inf,roads.yard_z(q[:,0],q[:,1])))
                tops=np.minimum(tops,np.where(np.isfinite(near),near,bottoms))
            for index,(aa,bb) in enumerate(zip(points,points[1:])):
                c=(aa+bb)/2
                if core.boundary.distance(Point(c))<.02 or (PROT>0 and (abs(abs(c[0])-PROT)<.02 or abs(abs(c[1])-PROT)<.02)):continue
                bottom=bottoms[index:index+2];top=tops[index:index+2]
                if max(top-bottom)<.6:continue
                top=np.maximum(top,bottom+.2);mesh.quad([(*bb,bottom[1]-.05),(*aa,bottom[0]-.05),(*aa,top[0]),(*bb,top[1])],'stone')
                mesh.bar([*aa,top[0]+.04],[*bb,top[1]+.04],.08,'stone',4)
                records.append({'type':'retaining_wall','a_enu_m':[*aa,bottom[0]],'b_enu_m':[*bb,bottom[1]],'top_a_m':top[0],'top_b_m':top[1],'height_m':float(max(top-bottom))})
    # Graded front yards: faces wherever a forecourt meets higher ground, a higher neighbouring forecourt or the
    # pavement; the lower side draws each face, facing the lower side.
    for k,yd in enumerate(getattr(roads,'yard_strips',[])):
        for poly in polys(yd['poly'].intersection(core)):
            ring=list(shapely.geometry.polygon.orient(poly,sign=1).exterior.coords)
            for a,b in zip(ring,ring[1:]):
                a=np.array(a);b=np.array(b);length=np.linalg.norm(b-a)
                if length<.05:continue
                d=(b-a)/length;n=np.array([d[1],-d[0]]);mid=(a+b)/2
                if roads.foot_union.buffer(.05).covers(Point(mid+n*.1)):continue
                points=np.linspace(a,b,max(2,math.ceil(length/1.5)+1));ins=roads.strip_z(k,points[:,0]-n[0]*.02,points[:,1]-n[1]*.02)
                o=points+n*.12;pave=shapely.intersects_xy(roads.outer,o[:,0],o[:,1]);other=roads.yard_z(o[:,0],o[:,1]);outs=np.where(pave,roads.sidewalk_z(o[:,0],o[:,1]),other)
                in_other=roads.yard_union.intersects(Point(mid+n*.12)) and not yd['poly'].buffer(.01).covers(Point(mid+n*.12))
                for i,(aa,bb) in enumerate(zip(points,points[1:])):
                    lo=ins[i:i+2];hi=outs[i:i+2]
                    if max(hi-lo)>.01:
                        top=np.maximum(hi,lo);mesh.quad([(*bb,lo[1]-.03),(*aa,lo[0]-.03),(*aa,top[0]),(*bb,top[1])],'stone')
                        if max(hi-lo)>.25 and not pave[i]:mesh.bar([*aa,top[0]+.04],[*bb,top[1]+.04],.08,'stone',4)
                    if not in_other and max(lo-hi)>.01:
                        top=np.maximum(hi,lo);mesh.quad([(*aa,hi[0]-.03),(*bb,hi[1]-.03),(*bb,top[1]),(*aa,top[0])],'stone')
        records.append({'type':'graded_front_yard','building':yd['building'],'depth_m':yd['depth'],'floor_m':yd['floor'],'area_m2':yd['poly'].area})
    # Joint scoring and wells live in transport detail; no props are modeled here.
    for r in roads.roads:
        if not r['drive'] or r['bridge'] or r['tunnel'] or r['reserved']:continue
        for station in np.arange(2,r['line'].length-2,3):
            c=np.array(r['line'].interpolate(station).coords[0]);a=np.array(r['line'].interpolate(station-.1).coords[0]);b=np.array(r['line'].interpolate(station+.1).coords[0]);d=(b-a)/max(np.linalg.norm(b-a),1e-8);n=np.array([-d[1],d[0]])
            for side in [-1,1]:
                aa=c+n*side*(r['width']/2+.12);bb=c+n*side*(r['width']/2+2.22);pg=Polygon([aa-d*.007,bb-d*.007,bb+d*.007,aa+d*.007]).intersection(roads.sidewalk).intersection(core)
                mesh.surface(pg,lambda x,y:roads.sidewalk_z(x,y)+.002,'gutter')
        for station in np.arange(14,r['line'].length-8,47):
            c=np.array(r['line'].interpolate(station).coords[0]);p=Point(c)
            if not core.covers(p.buffer(.4)):continue
            mesh.surface(p.buffer(.34,quad_segs=8),lambda x,y:roads.pavement_z(x,y)+.004,'metal')
            for dx in [-.20,-.1,0,.1,.2]:
                pg=box(c[0]+dx-.012,c[1]-.23,c[0]+dx+.012,c[1]+.23);mesh.surface(pg,lambda x,y:roads.pavement_z(x,y)+.006,'gutter')
    for well in roads.wells:
        mesh.surface(well.intersection(core),lambda x,y:roads.sidewalk_z(x,y)+.003,'earth');mesh.surface(well.buffer(.08).difference(well).intersection(core),lambda x,y:roads.sidewalk_z(x,y)+.012,'metal')
    roads.engineering=records

def parking_slots(roads,core,instances,surface):
    """All four tyre contact points are sampled on actual exported triangles.
    Contacts support suspension; a rigid-body best-fit plane is recorded separately.
    """
    crossings=[np.array(p) for p in roads.junctions.values()]+roads.crossing_positions;hydrants=[np.array(r['position_enu_m'][:2]) for r in instances if r['asset']=='hydrant'];slots=[]
    for r in roads.roads:
        if not r['drive'] or r['class'] not in ['residential','tertiary','secondary','unclassified'] or r['bridge'] or r['tunnel'] or r['reserved'] or r['width']<8:continue
        if r['tags'].get('parking:both')=='no':continue
        for station in np.arange(11,r['line'].length-10,8):
            c=np.array(r['line'].interpolate(station).coords[0]);a=np.array(r['line'].interpolate(station-.2).coords[0]);b=np.array(r['line'].interpolate(station+.2).coords[0]);d=(b-a)/max(np.linalg.norm(b-a),1e-8);n=np.array([-d[1],d[0]])
            for side in [-1,1]:
                cycle=r['tags'].get('cycleway:'+('left' if side==1 else 'right'),r['tags'].get('cycleway:both',r['tags'].get('cycleway')))
                if cycle in ['lane','track','shared_lane']:continue
                p=c+n*side*(r['width']/2-1.15);pg=Polygon([p+d*u+n*v for u,v in [(-2.7,-1),(2.7,-1),(2.7,1),(-2.7,1)]])
                if not core.covers(pg) or not roads.surface.covers(pg) or roads.apron_area.distance(pg)<.8:continue
                if any(np.linalg.norm(p-q)<14 for q in crossings) or any(pg.distance(Point(q))<3 for q in hydrants):continue
                contacts=np.array([p+d*u+n*v for u,v in [(-1.35,-.74),(-1.35,.74),(1.35,-.74),(1.35,.74)]])
                zz=surface(contacts)
                if not np.isfinite(zz).all():continue
                points=np.column_stack([contacts,zz]);plane=np.linalg.lstsq(np.column_stack([contacts-p,np.ones(4)]),zz,rcond=None)[0];residual=zz-(contacts-p)@plane[:2]-plane[2]
                if max(abs(residual))>.045:continue
                slots.append({'id':f'{r["id"]}/parking/{station:.2f}/{side}','road_id':r['id'],'position_enu_m':[*p,float(plane[2])],'yaw_degrees_enu':math.degrees(math.atan2(d[1],d[0]))+(180 if side==1 else 0),'size_m':[5.4,2.0],'wheelbase_m':2.7,'track_m':1.48,'wheel_contacts_enu_m':points.tolist(),'suspension_offsets_m':residual.tolist(),'plane_slope_xy':plane[:2].tolist(),'source':'inferred curb slot; empty pending CityLibrary vehicles'})
    roads.parking=slots;return slots

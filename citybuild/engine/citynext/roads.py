"""Road profiles, shared junction elevations, ribbons and traffic-surface detail."""
import collections, math, functools
import numpy as np
from buildings import seed
import shapely
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union
from scipy.ndimage import gaussian_filter1d
from scipy.spatial import cKDTree
from shapely.strtree import STRtree
from reduce import number,lines
from common import PROT

WIDTH={'motorway':22,'motorway_link':7,'trunk':16,'trunk_link':7,'primary':17,'secondary':15,'tertiary':13,'residential':10,'unclassified':9,'living_street':6,'service':5,'pedestrian':4,'footway':2.8,'path':2.3,'cycleway':3,'steps':2,'track':3}
DRIVE={'motorway','motorway_link','trunk','trunk_link','primary','secondary','tertiary','residential','unclassified','living_street','service'}
GLYPHS={'S':[(0,0,1,.1),(.8,0,1,.55),(0,.45,1,.55),(0,.45,.2,1),(0,.9,1,1)],'T':[(0,.9,1,1),(.4,0,.6,1)],'O':[(0,0,1,.1),(0,.9,1,1),(0,0,.2,1),(.8,0,1,1)],'P':[(0,0,.2,1),(0,.9,1,1),(0,.45,1,.55),(.8,.45,1,1)]}
def stop_legend(start,e,q,lane_centre,height=2.4,width=.56,gap=.17):
    """SFMTA-proportioned STOP (2.4 m letters) laid upstream of a stop line: letter bottoms face the driver.
    start: stop-line side of the legend; e: upstream unit vector; q: driver's right; lane_centre: offset along q."""
    total=4*width+3*gap;polys=[]
    for k,ch in enumerate('STOP'):
        left=-total/2+k*(width+gap)
        for x0,y0,x1,y1 in GLYPHS[ch]:
            pts=[start+e*(height*(1-yy))+q*(lane_centre+left+width*xx) for xx,yy in [(x0,y0),(x1,y0),(x1,y1),(x0,y1)]];polys.append(Polygon(pts).buffer(0))
    return polys

def sharrow(c,d,size=1.0):
    """Two chevrons pointing along d (unit), 1 m wide, with a bicycle wheel pair behind them."""
    from shapely.geometry import Point
    n=np.array([-d[1],d[0]]);out=[]
    for k in range(2):
        tip=c+d*(.9+k*.55);out.append(Polygon([tip,tip-d*.45+n*.5,tip-d*.6+n*.5,tip-d*.15,tip-d*.6-n*.5,tip-d*.45-n*.5]).buffer(0))
    for u in [-.55,-1.55]:
        w=c+d*u;out.append(Point(*w).buffer(.32,quad_segs=6).difference(Point(*w).buffer(.24,quad_segs=6)))
    return out

class Roads:
 def __init__(self,features,height,landmarks,controls=()):
    self.height=height;self.roads=[];self.issues=[];counts=collections.Counter();node_pos={}
    for f in features:
        p=f['properties'];t=p['tags'];g=shapely.geometry.shape(f['geometry'])
        if g.geom_type=='Polygon':g=g.boundary
        for line in lines(g):
            coords=np.asarray(line.coords)[:,:2];ids=p.get('nodes',[])
            for idx,pt in enumerate(coords):
                if idx<len(ids):counts[ids[idx]]+=int(idx>0)+int(idx<len(coords)-1);node_pos[ids[idx]]=pt
    self.junctions={n:p for n,p in node_pos.items() if counts[n]>2};jpts=np.array(list(self.junctions.values()));self.jtree=cKDTree(jpts) if len(jpts) else None
    self.jpts=jpts;self.jz=height(jpts[:,0],jpts[:,1]) if len(jpts) else None
    polys=[];outer=[];walkways=[];samples=[];widths=[];heights=[]
    for f in features:
        p=f['properties'];t=p['tags'];g=shapely.geometry.shape(f['geometry']);cls=t.get('highway','rail');drive=cls in DRIVE
        if g.geom_type=='Polygon':g=g.boundary
        for part,line in enumerate(lines(g)):
            if line.length<.1:continue
            width=number(t.get('width')) or WIDTH.get(cls,2.8);width=float(np.clip(width,.8,40));lanes=max(1,int(number(t.get('lanes'),max(1,round((width-3.6)/3.1))) or 1))
            elevated=t.get('bridge') not in (None,'no');buried=t.get('tunnel') not in (None,'no');layer=int(number(t.get('layer'),0));rail=t.get('railway') in ['tram','light_rail','rail','narrow_gauge']
            reserved=any(l['properties'].get('kind')=='bridge' and l['properties'].get('reserve') and line.intersects(shapely.geometry.shape(l['geometry'])) for l in landmarks)
            s=np.linspace(0,line.length,max(2,math.ceil(line.length/2)+1));pts=np.array([line.interpolate(float(q)).coords[0][:2] for q in s]);z=height(pts[:,0],pts[:,1]);z=gaussian_filter1d(z,1.5,mode='nearest')
            if self.jtree and not (elevated or buried):
                if len(self.jpts)==1:d,ix=self.jtree.query(pts)
                else:
                    ds,indices=self.jtree.query(pts,k=2);d=ds[:,0];ix=indices[:,0]
                    for row in np.flatnonzero(abs(ds[:,0]-ds[:,1])<1e-9):
                        candidates=self.jtree.query_ball_point(pts[row],d[row]+1e-9);ix[row]=min(candidates,key=lambda k:(round(float(np.linalg.norm(self.jpts[k]-pts[row])),12),self.jpts[k,0],self.jpts[k,1]))
                w=np.clip((14-d)/14,0,1);w=w*w*(3-2*w);z=z*(1-w)+self.jz[ix]*w
            if elevated:
                clearance=number(t.get('min_height')) or 5.5
                z=np.maximum(z,np.linspace(z[0],z[-1],len(z))+clearance*np.sin(np.linspace(0,np.pi,len(z)))**.6)
                self.issues.append({'id':f['id'],'case':'bridge deck vertical profile inferred from endpoint ground and 5.5 m default clearance; survey required'})
            if buried:
                self.issues.append({'id':f['id'],'case':'tunnel alignment retained; bore and portals withheld because depth is not mapped'})
            poly=line.buffer(width/2,cap_style=2,join_style=1)
            r={'id':f['id']+f'/{part}','source_id':f['id'],'line':line,'tags':t,'class':cls,'width':width,'lanes':lanes,'drive':drive,'rail':rail,'bridge':elevated,'tunnel':buried,'reserved':reserved,'layer':layer,'s':s,'pts':pts,'z':z,'poly':poly,'nodes':p.get('nodes',[])};self.roads.append(r)
            if not(elevated or buried or reserved or (rail and not drive)):
                if drive:polys.append(poly);outer.append(line.buffer(width/2+2.3,cap_style=2,join_style=1))
                else:walkways.append(poly);outer.append(poly)
                # A park stair or uphill footpath must not pull the neighbouring
                # carriageway sideways into its own elevation profile.
                if drive:samples.extend(pts);heights.extend(z);widths.extend([width/2]*len(pts))
    self.surface=unary_union(polys);self.walkway=unary_union(walkways);self.outer=unary_union(outer);self.sidewalk=self.outer.difference(self.surface)
    self.kerb_road_margin=self.surface.buffer(.15);shapely.prepare(self.kerb_road_margin)
    self.samples=np.array(samples);self.sz=np.array(heights);self.sw=np.array(widths)
    if samples:
        # Coincident way endpoints can carry different smoothed endpoint heights.
        # Collapse them once, in global coordinate order, before nearest sampling.
        unique,inverse=np.unique(self.samples,axis=0,return_inverse=True);count=np.bincount(inverse);self.sz=np.bincount(inverse,weights=self.sz)/count;sw=np.zeros(len(unique));np.maximum.at(sw,inverse,self.sw);self.sw=sw;self.samples=unique
    self.tree=cKDTree(self.samples) if samples else None
    ramp_points=[]
    for f in controls:
        g=shapely.geometry.shape(f['geometry'])
        if g.geom_type!='Point' or f['properties']['tags'].get('highway')!='crossing':continue
        r=min((r for r in self.roads if r['drive'] and not(r['bridge'] or r['tunnel'])),key=lambda r:r['line'].distance(g),default=None)
        if r is None:continue
        s=r['line'].project(g);c=np.array(r['line'].interpolate(s).coords[0][:2]);a=np.array(r['line'].interpolate(max(0,s-.2)).coords[0][:2]);b=np.array(r['line'].interpolate(min(r['line'].length,s+.2)).coords[0][:2]);d=b-a;n=np.array([-d[1],d[0]])/max(np.linalg.norm(d),1e-9)
        for side in [-1,1]:ramp_points.append(c+n*side*(r['width']/2+.35))
    for r in self.roads:
        if r['tags'].get('service')=='driveway':ramp_points.extend([r['pts'][0],r['pts'][-1]])
    self.ramp_tree=cKDTree(ramp_points) if ramp_points else None
    self.drive_roads=[r for r in self.roads if r['drive']];self.drive_index=STRtree([r['line'] for r in self.drive_roads]) if self.drive_roads else None
 def nearest_drive(self,point):return self.drive_roads[int(self.drive_index.nearest(point))] if self.drive_index is not None else None
 def z(self,x,y):
    if np.ndim(x)==0 and np.ndim(y)==0:return np.asarray(self._scalar_z(float(x),float(y)))
    return self._z(x,y)
 @functools.lru_cache(maxsize=65536)
 def _scalar_z(self,x,y):return float(self._z(x,y))
 def _z(self,x,y):
    x,y=np.broadcast_arrays(np.asarray(x,float),np.asarray(y,float));base=self.height(x,y)
    if self.tree is None:return base
    shape=x.shape;pts=np.column_stack([x.ravel(),y.ravel()]);d,ix=self.tree.query(pts,k=min(8,len(self.samples)));d=np.atleast_2d(d) if d.ndim==1 and len(pts)==1 else d
    if d.ndim==1:d=d[:,None];ix=ix[:,None]
    order=np.lexsort((self.samples[ix,1],self.samples[ix,0],np.round(d,12)),axis=1);d=np.take_along_axis(d,order,axis=1);ix=np.take_along_axis(ix,order,axis=1)
    if d.shape[1]>=8:
        tied=np.flatnonzero(np.abs(d[:,3]-d[:,-1])<1e-10)
        for row in tied:
            candidates=self.tree.query_ball_point(pts[row],d[row,3]+1e-9);candidates=sorted(candidates,key=lambda k:(round(float(np.linalg.norm(self.samples[k]-pts[row])),12),self.samples[k,0],self.samples[k,1]))[:4];ix[row,:4]=candidates;d[row,:4]=np.linalg.norm(self.samples[candidates]-pts[row],axis=1)
    d=d[:,:4];ix=ix[:,:4]
    w=1/np.maximum(d,.5)**2;w/=w.sum(axis=1)[:,None];xy=self.samples[ix];mean=(xy*w[:,:,None]).sum(axis=1);mean_z=(self.sz[ix]*w).sum(axis=1);q=xy-mean[:,None,:];dz=self.sz[ix]-mean_z[:,None]
    # Fit only along the dominant road direction. A full 2D plane becomes
    # ill-conditioned for almost-collinear samples and creates lateral spikes.
    aa=(w*q[:,:,0]**2).sum(axis=1);bb=(w*q[:,:,0]*q[:,:,1]).sum(axis=1);cc=(w*q[:,:,1]**2).sum(axis=1);angle=.5*np.arctan2(2*bb,aa-cc);axis=np.column_stack([np.cos(angle),np.sin(angle)]);along=(q*axis[:,None,:]).sum(axis=2);slope=np.clip((w*along*dz).sum(axis=1)/np.maximum((w*along**2).sum(axis=1),.001),-.6,.6);z=mean_z+slope*((pts-mean)*axis).sum(axis=1);z=np.clip(z,self.sz[ix].min(axis=1)-.3,self.sz[ix].max(axis=1)+.3);distance=d[:,0];influence=np.clip((self.sw[ix[:,0]]+6.3-distance)/4,0,1)
    # Suppress engineering changes on the legacy seam itself.
    legacy=np.clip((np.maximum(abs(pts[:,0]),abs(pts[:,1]))-PROT)/15,0,1) if PROT>0 else 1.;influence*=legacy
    return (base.ravel()*(1-influence)+z*influence).reshape(shape)
 def sidewalk_z(self,x,y):
    x,y=np.broadcast_arrays(np.asarray(x,float),np.asarray(y,float));legacy=np.clip((np.maximum(np.abs(x),np.abs(y))-PROT)/15,0,1) if PROT>0 else np.ones(x.shape);lift=.09+.05*legacy
    if self.ramp_tree:
        d,_=self.ramp_tree.query(np.column_stack([x.ravel(),y.ravel()]));f=np.clip((d.reshape(x.shape)-.5)/1.6,0,1);f=f*f*(3-2*f);lift=lift*(1-legacy)+( .025+(.14-.025)*f)*legacy
    return self.z(x,y)+lift
 def pavement_z(self,x,y):return self.z(x,y)+.015
 def kerb_bottom_z(self,x,y):return self.z(x,y)+np.where(shapely.intersects_xy(self.kerb_road_margin,x,y),.015,0.)
 def graph(self,core):
    out=[]
    for r in self.roads:
        g=r['line'].intersection(core)
        for part in lines(g):
            pts=np.asarray(part.coords)[:,:2];s=[r['line'].project(Point(p)) for p in pts];z=np.interp(s,r['s'],r['z']);t=r['tags']
            out.append({'id':r['id'],'source_id':r['source_id'],'points_enu_m':np.column_stack([pts,z]).round(4).tolist(),'width_m':r['width'],'width_source':'OSM' if 'width' in t else 'class default','lanes':r['lanes'],'lanes_source':'OSM' if 'lanes' in t else 'width estimate','oneway':t.get('oneway','no'),'name':t.get('name'),'class':r['class'],'speed':t.get('maxspeed'),'speed_class':r['class'],'surface':t.get('surface'),'bridge':r['bridge'],'tunnel':r['tunnel'],'layer':r['layer'],'tags':t,'source_node_ids':r['nodes'],'landmark_reserved':r['reserved']})
    nodes=[{'id':str(n),'position_enu_m':[float(p[0]),float(p[1]),float(self.height(*p))]} for n,p in self.junctions.items() if core.covers(Point(p))]
    return {'roads':out,'intersections':nodes,'note':'OSM way segments retain source node IDs; use these plus border coordinates to reconnect tiles. Tunnel heights are surface placeholders, not driveable tunnel floors.'}
 def ribbon(self,mesh,r,offset,width,mat,lift=.018,dash=None):
    line=r['line'];pieces=[(0,line.length)] if dash is None else [(s,min(s+dash[0],line.length)) for s in np.arange(0,line.length,sum(dash))]
    for start,end in pieces:
        if end-start<.05:continue
        ds=np.linspace(start,end,max(2,math.ceil((end-start)/2)+1))
        pts=[]
        for s in ds:
            c=np.array(line.interpolate(float(s)).coords[0][:2]);a=np.array(line.interpolate(max(0,float(s)-.1)).coords[0][:2]);b=np.array(line.interpolate(min(line.length,float(s)+.1)).coords[0][:2]);d=b-a;n=np.array([-d[1],d[0]])/max(np.linalg.norm(d),1e-8)
            pts.append([c+n*(offset-width/2),c+n*(offset+width/2)])
        for a,b in zip(pts,pts[1:]):
            p=np.array([a[0],b[0],b[1],a[1]])
            if r['bridge']:
                z=np.interp([line.project(Point(v)) for v in p],r['s'],r['z'])+lift;mesh.quad(np.column_stack([p,z]),mat)
            else:mesh.surface(Polygon(p),lambda x,y:self.pavement_z(x,y)+lift,mat,2)
 def details(self,mesh,core,controls):
    for r in self.roads:
        if r['tunnel'] or r['reserved'] or not r['line'].intersects(core):continue
        t=r['tags'];w=r['width'];cls=r['class'];one=t.get('oneway') in ['yes','1','-1']
        # San Francisco paints centre lines on collectors and arterials; ordinary residential streets carry none
        # unless OSM says lane_markings=yes. Estimated lane counts include the parking lanes, so lane dashes need
        # an explicit OSM lanes tag. lane_markings=no is always honoured.
        mark=t.get('lane_markings');centre=mark=='yes' or (mark!='no' and cls in ['motorway','trunk','primary','secondary','tertiary','motorway_link','trunk_link','primary_link','secondary_link','tertiary_link'])
        if r['drive'] and w>=7 and mark!='no':
            if not one and centre:
                for o in [-.10,.10]:self.ribbon(mesh,r,o,.10,'paint_yellow')
            for lane in range(1,r['lanes'] if 'lanes' in t else 1):
                off=-w/2+lane*w/r['lanes']
                if not one and abs(off)<.4:continue
                self.ribbon(mesh,r,off,.10,'paint_white',dash=(3,6))
            # cycleway=shared_lane is a sharrow in the traffic lane, not a lane; plain lanes are white-line lanes
            # outside the parking lane; only tracks get the green surface. Sides follow the OSM key.
            for key,value in sorted(t.items()):
                if not key.startswith('cycleway') or value not in ['lane','track','shared_lane']:continue
                side=key.split(':')[1] if ':' in key else ('right' if one else 'both')
                for sign in ([-1] if side=='right' else [1] if side=='left' else [-1,1] if side=='both' else []):
                    if value=='track':self.ribbon(mesh,r,sign*(w/2-1.0),1.35,'bike_green',lift=.009);self.ribbon(mesh,r,sign*(w/2-1.8),.10,'paint_white')
                    elif value=='lane':
                        park=2.4 if w>=12.5 else 0.
                        for off in ([park] if park else [])+[park+1.55]:self.ribbon(mesh,r,sign*(w/2-off),.10,'paint_white')
                    else:
                        line=r['line'];phase=float(seed(r['id']+key)%23)+8
                        for st in np.arange(phase,line.length-6,45):
                            c=np.array(line.interpolate(float(st)).coords[0][:2]);b=np.array(line.interpolate(min(line.length,float(st)+.5)).coords[0][:2]);d=b-c;d/=max(np.linalg.norm(d),1e-9);n=np.array([-d[1],d[0]]);d=d*(-sign);q=c+n*sign*(w/2-3.3)
                            for poly in sharrow(q,d):mesh.surface(poly.intersection(core),lambda x,y:self.z(x,y)+.024,'paint_white',2)
            if any(k.startswith('bus:lanes') or k.startswith('lanes:bus') for k in t):self.ribbon(mesh,r,w/2-1.6,2.9,'transit_red',lift=.009)
        if r['rail'] or t.get('railway')=='cable_car':
            for o in [-.7175,.7175]:self.ribbon(mesh,r,o,.07,'rail',lift=.025)
            if t.get('railway')=='cable_car':self.ribbon(mesh,r,0,.09,'metal',lift=.026)
        if t.get('turn:lanes') and r['drive']:
            s=max(0,r['line'].length-15);c=np.array(r['line'].interpolate(s).coords[0][:2]);a=np.array(r['line'].interpolate(max(0,s-1)).coords[0][:2]);d=c-a;d/=max(np.linalg.norm(d),1e-9);n=np.array([-d[1],d[0]])
            poly=Polygon([c+d*3,c+d*1.5+n*.65,c+d*1.5+n*.18,c-d*1+n*.18,c-d*1-n*.18,c+d*1.5-n*.18,c+d*1.5-n*.65]);mesh.surface(poly.intersection(core),lambda x,y:self.z(x,y)+.022,'paint_white',2)
    stop_pts=[np.array(shapely.geometry.shape(f['geometry']).coords[0][:2]) for f in controls if f['properties']['tags'].get('highway') in ['stop','traffic_signals'] and shapely.geometry.shape(f['geometry']).geom_type=='Point']
    for f in controls:
        g=shapely.geometry.shape(f['geometry']);t=f['properties']['tags']
        if g.geom_type!='Point' or not core.covers(g):continue
        candidates=[r for r in self.roads if r['drive'] and not(r['bridge'] or r['tunnel'])]
        if not candidates:continue
        r=min(candidates,key=lambda r:r['line'].distance(g));s=r['line'].project(g);c=np.array(r['line'].interpolate(s).coords[0][:2]);a=np.array(r['line'].interpolate(max(0,s-1)).coords[0][:2]);b=np.array(r['line'].interpolate(min(r['line'].length,s+1)).coords[0][:2]);d=b-a;d/=max(np.linalg.norm(d),1e-9);n=np.array([-d[1],d[0]])
        if t.get('highway')=='crossing':
            for off in np.arange(-r['width']/2+.5,r['width']/2-.3,.85):
                p=[c+d*u+n*v for u,v in [(-1.5,off),(-1.5,off+.45),(1.5,off+.45),(1.5,off)]];mesh.surface(Polygon(p).intersection(core),lambda x,y:self.z(x,y)+.024,'paint_white',2)
        if t.get('highway') in ['stop','traffic_signals']:
            for e,line_at,w in self.approaches(g,r,t,candidates,stop_pts):
                # e points from the stop line back up the approach; the driver travels -e and keeps right.
                q=np.array([e[1],-e[0]])*-1;bar=[line_at+e*u+q*v for u,v in [(0,0),(.45,0),(.45,w/2-.15),(0,w/2-.15)]]
                mesh.surface(Polygon(bar).intersection(core),lambda x,y:self.z(x,y)+.025,'paint_white',2)
                if t.get('highway')=='stop' and w>=7:
                    for poly in stop_legend(line_at+e*.9,e,q,w/4):mesh.surface(poly.intersection(core),lambda x,y:self.z(x,y)+.024,'paint_white',2)
 def approaches(self,g,r,t,candidates,stop_pts=()):
    """(upstream direction, stop-line centre, road width) for each approach a control governs. A control on a
    junction node governs every leg; one back from the junction governs the leg it sits on, travelling toward
    the junction unless OSM direction says otherwise. The stop line stands clear of the crossing street."""
    p=np.array(g.coords[0][:2]);out=[]
    if self.jtree is not None:
        dj,ix=self.jtree.query(p);j=self.jpts[ix]
    else:dj,j=99.,None
    if j is not None and dj<3:
        legs=[x for x in candidates if x['line'].distance(Point(j))<1.]
        for x in legs:
            s0=x['line'].project(Point(j))
            for sign in [1,-1]:
                cross=max([y["width"] for y in legs if y is not x] or [x["width"]])/2+3.6;s=s0+sign*cross
                if not 0<s<x['line'].length:continue
                a=np.array(x['line'].interpolate(s).coords[0][:2]);b=np.array(x['line'].interpolate(min(x['line'].length,max(0,s+sign*.5))).coords[0][:2]);e=b-a;e/=max(np.linalg.norm(e),1e-9)
                if any(np.linalg.norm(q-a)<5 and np.linalg.norm(q-p)>1 for q in stop_pts):continue   # that approach has its own node
                out.append((e,a,x['width']))
        return out
    s=r['line'].project(g);a=np.array(r['line'].interpolate(max(0,s-.5)).coords[0][:2]);b=np.array(r['line'].interpolate(min(r['line'].length,s+.5)).coords[0][:2]);d=b-a;d/=max(np.linalg.norm(d),1e-9)
    toward=d if j is None or np.dot(j-p,d)>=0 else -d
    if t.get('direction')=='forward':toward=d
    elif t.get('direction')=='backward':toward=-d
    out.append((-toward,np.array(r['line'].interpolate(s).coords[0][:2]),r['width']))
    if t.get('direction')=='both':out.append((toward,np.array(r['line'].interpolate(s).coords[0][:2]),r['width']))
    return out


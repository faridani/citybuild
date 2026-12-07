"""Data-selected construction grammar. All decorative choices are labelled inference."""
import hashlib, math, random
import numpy as np
import shapely
from shapely.geometry import Point, Polygon, LineString, box
from mesh import polys, tris
from reduce import number

def seed(ident):return int.from_bytes(hashlib.blake2b(ident.encode(),digest_size=8).digest(),'little')
def style(p,g):
    h=p['height_m'];year=p.get('year_built');use=str(p.get('use','')).lower();hood=str(p.get('neighborhood','')).lower()
    if h>45:return 'tower'
    if any(s in use for s in ['pdr','warehouse','industrial']):return 'warehouse'
    if any(s in use for s in ['cie','civic','church','school','public']):return 'civic'
    if h>19 or g.area>900:return 'apartment'
    if year and year<=1905:return 'victorian'
    if year and year<=1920:return 'edwardian'
    if g.centroid.x<-3000 or 'marina' in hood or (year and 1920<year<=1955):return 'stucco'
    return 'apartment' if h>13 else 'stucco'

def front_basis(g,roads):
    best=None
    for p in polys(g):
        ring=list(shapely.geometry.polygon.orient(p,sign=1).exterior.coords)
        for a,b in zip(ring,ring[1:]):
            a=np.array(a[:2]);b=np.array(b[:2]);length=np.linalg.norm(b-a)
            if length<3:continue
            mid=(a+b)/2;line=roads.nearest_drive(Point(mid))
            if line is None:continue
            d=line['line'].distance(Point(mid));score=d+max(0,length-23)*.5
            if best is None or score<best[0]:best=(score,a,b,line)
    return best

def facade_quad(mesh,a,b,low,high,depth,mat):
    a=np.asarray(a);b=np.asarray(b);d=b-a;d/=np.linalg.norm(d);n=np.array([d[1],-d[0]])
    # Facing right/outside of the CCW footprint.
    mesh.quad([(a[0]+n[0]*depth,a[1]+n[1]*depth,low),(b[0]+n[0]*depth,b[1]+n[1]*depth,low),(b[0]+n[0]*depth,b[1]+n[1]*depth,high),(a[0]+n[0]*depth,a[1]+n[1]*depth,high)],mat,[(0,0),(np.linalg.norm(b-a)/3,0),(np.linalg.norm(b-a)/3,(high-low)/3),(0,(high-low)/3)])

def window(mesh,a,b,low,high,trim=True,glazing='glass'):
    a=np.asarray(a);b=np.asarray(b);d=b-a;length=np.linalg.norm(d);d/=length;n=np.array([d[1],-d[0]])
    facade_quad(mesh,a,b,low,high,.065,glazing)
    if not trim:return
    frame=.075
    for c,e,z0,z1 in [(a,b,low-frame,low),(a,b,high,high+frame),(a-d*frame,a,low-frame,high+frame),(b,b+d*frame,low-frame,high+frame)]:
        poly=Polygon([c+n*.03,e+n*.03,e+n*.14,c+n*.14]);mesh.prism(poly,z0,z1,'trim')
    facade_quad(mesh,a,b,(low+high)/2-.025,(low+high)/2+.025,.15,'trim')
    mid=(a+b)/2;facade_quad(mesh,mid-d*.025,mid+d*.025,low,high,.15,'trim')
    sill=Polygon([a-d*.1,b+d*.1,b+d*.1+n*.28,a-d*.1+n*.28]);mesh.prism(sill,low-.12,low-.04,'trim')

def cornice(mesh,g,z,width=.22,height=.16,mat='trim'):
    outer=g.buffer(width,join_style=2);ring=outer.difference(g.buffer(-.04,join_style=2));mesh.prism(ring,z,z+height,mat)

def tower(mesh,far,g,base,h,ident):
    podium=min(14,h*.18);shaft=g.buffer(-1.2,join_style=2);shaft=shaft if not shaft.is_empty else g;crown=shaft.buffer(-.65,join_style=2);crown=crown if not crown.is_empty else shaft
    levels=[(g,base,base+podium),(shaft,base+podium,base+h-3.5),(crown,base+h-3.5,base+h)]
    for tier,(foot,low,high) in enumerate(levels):
        mesh.prism(foot,low,high,'stone',top='roof');far.prism(foot.simplify(.5),low,high,'stone',top='roof');cornice(mesh,foot,high-.25,.15,.2,'stone')
        for poly in polys(foot):
            pts=list(shapely.geometry.polygon.orient(poly,sign=1).exterior.coords)
            for a,b in zip(pts,pts[1:]):
                a=np.array(a[:2]);b=np.array(b[:2]);d=b-a;length=np.linalg.norm(d)
                if length<1.3:continue
                d/=length;cols=max(1,int(length/2.8));rows=max(1,round((high-low)/3.6));fw=length/cols;fh=(high-low)/rows
                for k in range(cols):
                    c=a+d*fw*(k+.5)
                    for j in range(rows):
                        z=low+j*fh;window(mesh,c-d*(fw*.5-.13),c+d*(fw*.5-.13),z+.24,z+fh-.22,trim=False)
                    facade_quad(mesh,c-d*fw*.5,c-d*(fw*.5-.065),low+.2,high-.25,.16,'metal')
                for j in range(1,rows):facade_quad(mesh,a,b,low+j*fh-.10,low+j*fh+.10,.13,'stone')
    return {'id':ident,'archetype':'tower','roof_grammar':'setback crown','base_m':round(base,3),'height_m':h,'storeys_generated':round(h/3.6),'architectural_details':'inferred podium, shaft setbacks, crown and glazing rhythm; measured footprint and height'}

def build(mesh,far,f,roads,height,instances,core):
    p=f['properties'];g=shapely.geometry.shape(f['geometry']).simplify(.12,preserve_topology=True);rng=random.Random(seed(f['id']));kind=style(p,g);h=max(2.,p['height_m']);basis=front_basis(g,roads)
    coords=np.concatenate([np.asarray(poly.exterior.coords)[:,:2] for poly in polys(g)])
    grounds=height(coords[:,0],coords[:,1]);base=float(np.percentile(grounds,25));front_ground=base
    if basis:
        _,a,b,road=basis;front_ground=float(roads.sidewalk_z(*((a+b)/2)));base=min(base,front_ground-.1)
    roof=base+h;floors=int(np.clip(p.get('storeys') or round(h/3.2),1,100));floors=min(floors,max(1,int(h/2.4)))
    if h/floors>4.25:floors=max(1,round(h/3.1))
    fh=h/floors
    wallmat=rng.choice(['timber_cream','timber_sage','timber_blue','timber_rose']) if kind in ['victorian','edwardian'] else rng.choice(['stucco_ivory','stucco_ochre','stucco_grey','stone'])
    if kind=='stucco':wallmat=rng.choice(['stucco_ivory','stucco_ochre','stucco_grey','stucco_sage','stucco_blush','stucco_sand'])
    if kind=='warehouse':wallmat='brick'
    if kind=='tower':wallmat=rng.choice(['stone','stucco_grey','glass'])
    if kind=='tower':return tower(mesh,far,g,base,h,f['id'])
    mesh.prism(g,base-.6,roof,wallmat,top='roof');mesh.prism(g.buffer(.02,join_style=2),base-.8,min(roof,base+.65),'stone')
    far.prism(g.simplify(.5,preserve_topology=True),base,roof,wallmat,top='roof')
    if kind=='tower':
        # The measured outer footprint remains the podium; the inferred shaft steps inward.
        shaft=g.buffer(-1.5,join_style=2)
        if not shaft.is_empty:
            # A second cornice and articulated crown break the silhouette without exceeding surveyed height.
            cornice(mesh,g,base+min(13,h*.18),.45,.35,'stone');cornice(mesh,g,roof-.6,.28,.3,'stone')
    for poly in polys(g):
        poly=shapely.geometry.polygon.orient(poly,sign=1);ring=list(poly.exterior.coords)
        for ai,bi in zip(ring,ring[1:]):
            a=np.array(ai[:2]);b=np.array(bi[:2]);v=b-a;length=np.linalg.norm(v)
            if length<1.8:continue
            d=v/length;n=np.array([d[1],-d[0]]);mid=(a+b)/2
            if getattr(roads,'building_union',None) is not None and roads.building_union.covers(Point(mid+n*.35)):continue
            is_front=basis is not None and np.linalg.norm(a-basis[1])<.05 and np.linalg.norm(b-basis[2])<.05
            # Window rhythm includes recesses and frames, rather than a painted solid extrusion.
            spacing=2.8 if kind=='tower' else (3.2 if kind=='warehouse' else 2.45);bays=max(1,int(length/spacing));bw=length/bays
            for level in range(floors):
                z=base+level*fh;winlow=z+(.8 if level else .95);winhigh=min(z+fh-.45,roof-.3)
                for k in range(bays):
                    c=a+d*bw*(k+.5);width=min(bw*.63,2.2 if kind=='tower' else 1.4)
                    local_ground=float(height(*c))
                    if winlow<local_ground+.35 or winhigh-winlow<.6:continue
                    if is_front and level==0 and kind in ['victorian','edwardian','stucco'] and k==0:
                        # Ground-floor garage: panelled door, lintel and reveal.
                        ga=c-d*min(bw*.40,1.3);gb=c+d*min(bw*.40,1.3)
                        facade_quad(mesh,ga,gb,max(base+.05,front_ground+.02),min(base+fh-.25,roof),.09,'wood')
                        for gz in np.arange(max(base+.25,front_ground+.2),min(base+fh-.3,roof),.37):facade_quad(mesh,ga,gb,gz,gz+.025,.11,'trim')
                        continue
                    if is_front and level==0 and kind in ['victorian','edwardian','stucco'] and k==bays-1:continue
                    retail=level==0 and ('retail' in str(p.get('use','')).lower() or str(p.get('use'))=='MIXRES')
                    if retail:width=bw*.85;winlow=max(local_ground+.25,base+.2);winhigh=base+fh-.5
                    old=(kind in ['victorian','edwardian'] or (kind=='stucco' and seed(f['id'])%3!=0)) and is_front and level>0 and length<18
                    if old and k<2:
                        # Three-sided projecting bay with its own roof and lower panelling.
                        aa=c-d*width*.65;bb=c+d*width*.65;fa=c-d*width*.46+n*.65;fb=c+d*width*.46+n*.65
                        bay=Polygon([aa,fa,fb,bb]);mesh.prism(bay,z+.12,z+fh-.1,wallmat,top='slate')
                        for wa,wb in [(aa,fa),(fa,fb),(fb,bb)]:window(mesh,wa,wb,winlow,winhigh)
                        cornice(mesh,bay,z+fh-.23,.09,.10)
                    else:window(mesh,c-d*width/2,c+d*width/2,winlow,winhigh,trim=kind!='tower',glazing='glass_warm' if rng.random()<.12 else 'glass')
                    if retail:
                        aa=c-d*(width/2+.15);bb=c+d*(width/2+.15);zaw=winhigh+.12
                        mesh.quad([(*aa,zaw+.25),(*bb,zaw+.25),(*(bb+n*1.2),zaw-.12),(*(aa+n*1.2),zaw-.12)],'awning')
                        facade_quad(mesh,aa+n*1.2,bb+n*1.2,zaw-.32,zaw-.12,0,'awning')
                        if is_front and k==0 and core.covers(Point(c)) and not (abs(c[0])<753 and abs(c[1])<753):
                            instances.append({'id':f['id']+'/sign','asset':'shop_sign_'+str(seed(f['id'])%6),'position_enu_m':[float(c[0]+n[0]*.2),float(c[1]+n[1]*.2),float(zaw+.48)],'yaw_degrees_enu':math.degrees(math.atan2(d[1],d[0])),'scale':[min(1.4,bw/2.5),1,1],'source':'original invented shop name; not real-world business identity'})
            if kind=='tower':
                for k in range(bays+1):
                    c=a+d*bw*k;facade_quad(mesh,c-d*.065,c+d*.065,base+.6,roof-.5,.10,'stone')
            # Floor bands and base/roof trim reveal real construction and storeys.
            if kind in ['victorian','edwardian','apartment','civic']:
                for level in range(1,floors):facade_quad(mesh,a,b,base+level*fh-.10,base+level*fh+.05,.13,'trim')
            if kind=='civic':
                for k in range(bays+1):
                    c=a+d*bw*k;foot=Polygon([c-d*.17,c+d*.17,c+d*.17+n*.3,c-d*.17+n*.3]);mesh.prism(foot,base+.3,roof-.3,'stone')
    if kind in ['victorian','edwardian']:
        cornice(mesh,g,roof-.28,.15,.12);cornice(mesh,g,roof-.12,.33,.17);cornice(mesh,g,roof+.05,.22,.12)
    else:cornice(mesh,g,roof-.10,.12,.22,wallmat)
    # Roofing vocabulary is inferred, never described as surveyed roof geometry.
    roofkind=p.get('tags',{}).get('roof:shape') or ('gabled' if kind=='warehouse' else 'mansard' if kind=='victorian' and rng.random()<.3 else 'hipped' if kind=='stucco' and rng.random()<.35 else 'flat')
    if roofkind=='gabled' and h<30:
        rect=np.asarray(g.minimum_rotated_rectangle.exterior.coords)[:4,:2];u=rect[1]-rect[0];v=rect[2]-rect[1];long=u if np.linalg.norm(u)>np.linalg.norm(v) else v;short=v if np.linalg.norm(u)>np.linalg.norm(v) else u;half=np.linalg.norm(short)/2;short/=np.linalg.norm(short);long/=np.linalg.norm(long);center=rect.mean(axis=0)
        from shapely.ops import split
        pieces=split(g,LineString([center-long*1000,center+long*1000]));rz=lambda x,y:roof+1.5*np.maximum(0,1-np.abs((x-center[0])*short[0]+(y-center[1])*short[1])/half)
        for poly in polys(pieces):mesh.surface(poly,rz,'slate');far.surface(poly,rz,'slate')
        for poly in polys(g):
            pts=list(poly.exterior.coords)
            for a,b in zip(pts,pts[1:]):mesh.quad([(*a[:2],roof),(*b[:2],roof),(*b[:2],float(rz(b[0],b[1]))),(*a[:2],float(rz(a[0],a[1])))],wallmat)
    elif roofkind in ['hipped','mansard'] and h<30:
        inset=g.buffer(-min(1.5,math.sqrt(g.area)*.14),join_style=2)
        if not inset.is_empty:
            rise=1.4 if roofkind=='mansard' else 1.1
            def rz(x,y):return np.array([roof+rise*min(1,g.boundary.distance(Point(a,b))/1.5) for a,b in zip(x,y)])
            mesh.surface(g.difference(inset),rz,'slate');mesh.surface(inset,roof+rise,'slate');far.surface(inset,roof+rise,'slate')
    else:
        parapet=g.difference(g.buffer(-.22,join_style=2));mesh.prism(parapet,roof,roof+.45,wallmat)
        inset=g.buffer(-1.2)
        if not inset.is_empty and h>10:
            c=inset.representative_point();unit=box(c.x-.7,c.y-.5,c.x+.7,c.y+.5).intersection(inset);mesh.prism(unit,roof+.15,roof+.95,'metal')
            for v in [-.35,-.15,.05,.25]:mesh.bar([c.x-.65,c.y+v,roof+.96],[c.x+.65,c.y+v,roof+.96],.025,'rail',6)
    if basis and kind in ['victorian','edwardian','stucco'] and h<22:
        _,a,b,road=basis;d=(b-a)/np.linalg.norm(b-a);n=np.array([d[1],-d[0]]);c=a+d*np.linalg.norm(b-a)*.82
        entry=max(front_ground+.2,base+min(1.1,fh*.3));foot=c+n*1.8;ground=float(roads.sidewalk_z(*foot));rise=entry-ground
        if .05<rise<2.5:
            steps=max(1,math.ceil(rise/.17));run=min(2.,steps*.28)
            for s in range(steps):
                depth=run*(steps-s)/steps;poly=Polygon([c-d*.65,c+d*.65,c+d*.65+n*depth,c-d*.65+n*depth]);mesh.prism(poly,ground+s*rise/steps,ground+(s+1)*rise/steps,'stone')
            for side in [-1,1]:
                pa=c+d*.68*side;pb=pa+n*run
                mesh.bar([*pa,entry+.85],[*pb,ground+.85],.022,'metal',6)
                for t in np.linspace(0,1,4):q=pa+(pb-pa)*t;z=entry*(1-t)+ground*t;mesh.bar([*q,z],[*q,z+.85],.018,'metal',6)
        window(mesh,c-d*.42,c+d*.42,entry,entry+min(2.1,fh-.4),glazing='wood')
    return {'id':f['id'],'archetype':kind,'roof_grammar':roofkind,'base_m':round(base,3),'height_m':h,'storeys_generated':floors,'architectural_details':'inferred from survey footprint, height, use, year, neighbourhood; not facade survey'}

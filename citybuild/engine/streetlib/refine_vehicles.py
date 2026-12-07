"""L2: original 2005-2020 anonymous vehicles, editable Catmull-Clark cages.

The body is a welded six-face control lattice (not a section/profile loft).
Wheel openings are cut after subdivision; fitted hardware uses the final skin.
"""
from core import *
from mathutils.bvhtree import BVHTree

# length, width, height, wheelbase, tyre radius, roof front/rear, screen feet, style
SPECS={
 'small_hatchback':(3.9,1.70,1.50,2.50,.325,.12,-1.12,.91,-1.68,'hatch'),
 'compact_sedan':(4.6,1.80,1.45,2.70,.33,.08,-.93,.86,-1.60,'sedan'),
 'large_sedan':(4.95,1.87,1.47,2.90,.35,.12,-1.05,.94,-1.76,'saloon'),
 'estate':(4.8,1.83,1.50,2.75,.34,.18,-1.67,.99,-2.12,'estate'),
 'small_suv':(4.4,1.82,1.62,2.65,.35,.24,-1.35,1.04,-1.94,'crossover'),
 'large_suv':(5.0,1.98,1.80,2.95,.36,.42,-1.73,1.30,-2.27,'suv'),
 'pickup':(5.4,1.90,1.80,3.25,.36,.48,-.67,1.30,-.87,'pickup'),
 'panel_van':(5.4,2.00,2.30,3.30,.35,1.18,-2.40,1.98,-2.52,'van'),
 'minivan':(5.1,1.95,1.75,3.00,.35,.53,-1.78,1.40,-2.28,'mpv'),
 'sports_coupe':(4.5,1.85,1.30,2.65,.335,.00,-.81,.68,-1.65,'coupe'),
 'box_truck':(6.5,2.30,3.10,3.80,.36,2.29,1.03,2.83,.91,'truck')}

def subdiv(o,levels=2):
    bpy.context.view_layer.objects.active=o;m=o.modifiers.new('Authored Catmull-Clark control cage','SUBSURF');m.subdivision_type='CATMULL_CLARK';m.levels=levels;bpy.ops.object.modifier_apply(modifier=m.name);return o

def cage(name,centre,size,mat='car_slate',rounding=.10,levels=2,deform=None):
    """Welded quad lattice with edge support loops and independent face controls."""
    # Small manufactured fittings need bevelled edges, not thousands of cage
    # faces. Reserve subdivision budget for the visible body and roof surfaces.
    if deform is None and (max(size)<1.1 or min(size)<.25):
        return box(name,centre,size,mat,min(rounding,min(size)*.42),4)
    axes=[]
    for length in size:
        e=min(rounding,length*.24);axes.append([-length/2,-length/2+e,-length*.25,0,length*.25,length/2-e,length/2])
    v=[];f=[];indices={}
    def vertex(ix):
        key=tuple(ix)
        if key not in indices:
            p=Vector(tuple(axes[k][ix[k]] for k in range(3)))+Vector(centre)
            if deform:p=Vector(deform(p))
            indices[key]=len(v);v.append(p)
        return indices[key]
    for axis in range(3):
        aa=[k for k in range(3) if k!=axis]
        for end in (0,6):
            for i in range(6):
                for j in range(6):
                    face=[]
                    for u,w in ((i,j),(i+1,j),(i+1,j+1),(i,j+1)):
                        ix=[0,0,0];ix[axis]=end;ix[aa[0]]=u;ix[aa[1]]=w;face.append(vertex(ix))
                    f.append(face)
    return subdiv(mesh(name,v,f,mat),levels)

def curved_patch(name,points,mat='glass',bulge=.025,thickness=.005):
    """Rounded perimeter, curved laminated panel; narrow bevel radius at corners."""
    pts=[Vector(p) for p in points];centre=sum(pts,Vector())/len(pts);ring=[]
    for i,p in enumerate(pts):
        a=p.lerp(pts[i-1],.06);b=p.lerp(pts[(i+1)%len(pts)],.06)
        for t in (0,.25,.5,.75,1):ring.append((1-t)**2*a+2*t*(1-t)*p+t*t*b)
    normal=(pts[1]-pts[0]).cross(pts[-1]-pts[0]).normalized();v=[];f=[];n=len(ring)
    for fraction in (1,.84,.55,.22):
        for p in ring:v.append(centre+(p-centre)*fraction+normal*bulge*(1-fraction*fraction))
    for layer in range(3):
        for j in range(n):f.append((layer*n+j,layer*n+(j+1)%n,(layer+1)*n+(j+1)%n,(layer+1)*n+j))
    f.append(tuple(3*n+j for j in range(n)));o=mesh(name,v,f,mat)
    if thickness:solidify(o,thickness)
    return ring

def glass_panel(name,points,bulge=.025):
    ring=curved_patch(name,points,'glass',bulge)
    tube(name+' bonded rubber surround',ring,.009,'rubber',8,True)
    return ring

def cabin_legacy(L,W,H,belt,xf,xr,lf,lr,style):
    from vehicles import pillar
    rw=W*(.383 if style not in ('truck','van','suv') else .419);sw=W*.466;rz=H-.07
    rooflen=xf-xr+.20
    cage('Crowned pressed roof cage',((xf+xr)/2,0,H-.060),(rooflen,rw*2+.10,.12),rounding=.08,levels=3,
         deform=lambda p:(p.x,p.y,p.z-.028*(p.y/rw)**2))
    A=Vector((lf,sw,belt));B=Vector((xf,rw,rz));C=Vector((xr,rw,rz));D=Vector((lr,sw,belt+.035))
    # Inset glass leaves substantial pressed A/C pillar sections around it.
    wind=[(lf-.025,-sw+.07,belt+.047),(lf-.025,sw-.07,belt+.047),(xf+.055,rw-.065,rz-.042),(xf+.055,-rw+.065,rz-.042)]
    glass_panel('Compound curved windscreen',wind,.036)
    for s in (-1,1):
        p=[Vector((q.x,s*q.y,q.z)) for q in (A,B,C,D)];a,b,c,d=p
        # Filled broad pillar surfaces rather than rods around a glass box.
        for name,points in [('A pillar',[a,a+Vector((-.105,0,0)),b+Vector((-.035,0,0)),b]),('C pillar',[c,c+Vector((.16,0,-.025)),d+Vector((.20,0,0)),d])]:
            curved_patch(name,points,'car_slate',.009,.035)
        tube('Painted roof side rail',spline([b+Vector((.05,0,0)),(xf-.12,s*(rw+.025),rz+.012),(xr+.15,s*(rw+.025),rz+.012),c],5),.032,'car_slate',10)
        tube('Window sill brightwork',[a,d],.010,'rail',8)
        count=1 if style in ('pickup','coupe','truck') else 3 if style in ('estate','suv','mpv') else 2
        if style=='van':count=1;d=a.lerp(d,.36);c=b.lerp(c,.32)
        for k in range(count):
            t0=k/count;t1=(k+1)/count
            aa=a.lerp(d,t0)+Vector((-.06,0,.045));dd=a.lerp(d,t1)+Vector((.065,0,.045));bb=b.lerp(c,t0)+Vector((-.045,0,-.045));cc=b.lerp(c,t1)+Vector((.075,0,-.045))
            glass_panel('Tumblehome side glass '+str(k),[aa,dd,cc,bb],s*.009)
            if k<count-1:
                pillar('Wide satin black B pillar',a.lerp(d,t1),b.lerp(c,t1),.040,.105,'rubber')
        if style=='van':
            # Cargo roof/side wall is a rounded supported cage, not false glass.
            cage('High cargo wall',((xr+c.x)/2,s*(sw+rw)/2,(belt+rz)/2),(c.x-xr+.14,.09,rz-belt+.12),rounding=.08,levels=2)
            tube('Pressed cargo upper recess',[(xr+.18,s*(rw+.047),rz-.2),(c.x-.12,s*(rw+.047),rz-.2)],.008,'car_slate',8)
        mx=lf-.20;my=s*(sw+.15);mz=belt+.14
        rod('Mirror swept pedestal',(lf-.28,s*sw,belt+.07),(mx,my,mz),.025,'rubber',12)
        cage('Painted mirror shell',(mx,my,mz),(.22,.15,.12),rounding=.045,levels=2)
        curved_patch('Mirror face',[(mx-.105,my-.058,mz-.038),(mx-.105,my+.058,mz-.038),(mx-.105,my+.058,mz+.038),(mx-.105,my-.058,mz+.038)],'rail',-.008)
    if style not in ('van','truck'):
        glass_panel('Rear heated glass',[(xr-.015,-rw+.11,rz-.05),(xr-.015,rw-.11,rz-.05),(lr+.04,sw-.11,belt+.09),(lr+.04,-sw+.11,belt+.09)],.025)
        for t in (.25,.43,.61,.79):
            x=(xr-.015)*(1-t)+(lr+.04)*t;z=(rz-.05)*(1-t)+(belt+.09)*t;w=(rw-.12)*(1-t)+(sw-.12)*t
            rod('Demister filament',(x,-w,z),(x,w,z),.0008,'metal',5)
    else:cage('Rear cab bulkhead',(xr,0,(belt+rz)/2),(.07,rw*2,rz-belt),rounding=.025,levels=2)
    for x,z,w in ((lf,belt+.015,sw*2),(xf,rz,rw*2)):
        cage('Windshield header',(x,0,z),(.07,w,.055),rounding=.022,levels=2)
    for y in (-W*.26,W*.12):
        direction=Vector((xf-lf,0,rz-belt));p=Vector((lf-.025,y,belt+.058))+direction*.12
        rod('Wiper arm',(lf+.015,y-.12,belt+.043),p,.005,'metal',8)
        rod('Wiper blade',p+Vector((0,-.18,0)),p+Vector((0,.19,0)),.007,'rubber',8)
    # Full seats/dash are retained, with window-sized head restraints.
    floor=.31 if style not in ('van','truck','suv','pickup') else .47
    box('Cab floor',((lf+lr)/2,0,floor),(max(.8,lf-lr-.12),W*.80,.06),'rubber',.02)
    front=lf-.60;rows=[front] if style in ('pickup','coupe','van','truck') else [front,front-.85]
    for x in rows:
        for s in (-1,1):
            cage('Upholstered seat cushion',(x,s*W*.22,floor+.19),(.48,.44,.15),'rubber',.07,2)
            o=cage('Contoured seat back',(x-.23,s*W*.22,floor+.44),(.13,.45,.53),'rubber',.06,2);o.rotation_euler.y=-.09
            cage('Head restraint',(x-.25,s*W*.22,min(H-.27,floor+.79)),(.13,.27,.16),'rubber',.05,2)
    cage('Soft dashboard',(lf-.25,0,belt-.12),(.41,W*.84,.21),'rubber',.065,2)
    cage('Instrument binnacle',(lf-.32,W*.22,belt-.008),(.22,.38,.09),'rubber',.03,2)
    ellipse('Steering wheel',(lf-.55,W*.22,belt-.05),(.07,0,.145),(0,.16,0),.015,'rubber',40,8)
    for a in (0,2.2,4.1):rod('Steering spoke',(lf-.55,W*.22,belt-.05),(lf-.55+.06*math.cos(a),W*.22+.14*math.sin(a),belt-.05+.13*math.cos(a)),.012,'metal',8)
    box('Centre console',(front+.10,0,floor+.20),(.48,.18,.27),'rubber',.035)

def cabin(L,W,H,belt,xf,xr,lf,lr,style):
    before=set(OBJECTS);cabin_legacy(L,W,H,belt,xf,xr,lf,lr,style)
    keep=('Cab floor','Upholstered','Contoured','Head restraint','Soft dashboard','Instrument','Steering','Centre console','Wiper')
    for o in list(OBJECTS):
        if o not in before and not o.name.startswith(keep):OBJECTS.remove(o);bpy.data.objects.remove(o,do_unlink=True)
    # One continuous quad cage: the roof rolls into substantial pressed pillars.
    # Glass regions share the surrounding surface, preventing floating frames.
    xs=[0,.025,.075,.14,.45,.49,.54,.58,.90,.96,1]
    if style=='van':xs[7]=.67
    ys=[-1,-.965,-.90,-.82,0,.82,.90,.965,1]
    zs=[0,.025,.08,.12,.82,.90,.96,1]
    verts=[];faces=[];mats=[];lookup={};rw=W*(.383 if style not in ('van','truck','suv') else .419);sw=W*.469
    def vi(i,j,k):
        key=(i,j,k)
        if key not in lookup:
            t=zs[k];u=xs[i];q=ys[j];rear=lr*(1-t)+xr*t;front=lf*(1-t)+xf*t
            x=rear+(front-rear)*u-.18*abs(q)**4*u**8+.13*abs(q)**4*(1-u)**8
            y=q*(sw*(1-t)+rw*t);y*=1-.018*(abs(2*u-1)**6)
            z=belt-.012+(H-belt+.012)*t-.055*(q*q)*t+.075*(math.sin(u*math.pi)-1)*t
            lookup[key]=len(verts);verts.append((x,y,z))
        return lookup[key]
    # sides, front, rear and roof. Open bottom exposes the real interior.
    for side in (0,len(ys)-1):
        for i in range(len(xs)-1):
            for k in range(len(zs)-1):
                faces.append((vi(i,side,k),vi(i+1,side,k),vi(i+1,side,k+1),vi(i,side,k+1)))
                middle=3<=k<=4;window=(2<=i<=4 or 7<=i<=8)
                if style in ('pickup','truck','coupe'):window=2<=i<=8
                if style=='van':window=7<=i<=8
                mats.append(1 if middle and window else 2 if middle and 5<=i<=6 and style not in ('pickup','truck','coupe','van') else 0)
    for end in (0,len(xs)-1):
        for j in range(len(ys)-1):
            for k in range(len(zs)-1):
                faces.append((vi(end,j,k),vi(end,j+1,k),vi(end,j+1,k+1),vi(end,j,k+1)))
                mats.append(1 if 2<=j<=5 and 3<=k<=4 and (end>0 or style not in ('van','truck')) else 0)
    for i in range(len(xs)-1):
        for j in range(len(ys)-1):
            k=len(zs)-1;faces.append((vi(i,j,k),vi(i+1,j,k),vi(i+1,j+1,k),vi(i,j+1,k)));mats.append(0)
    o=mesh('Continuous roof pillar and glazing control cage',verts,faces,'car_slate');o.data.materials.append(material('glass'));o.data.materials.append(material('rubber'))
    for p,mi in zip(o.data.polygons,mats):p.material_index=mi
    subdiv(o,2)
    # Trace the actual cage material boundary for a flush bonded-glass seal.
    bm=bmesh.new();bm.from_mesh(o.data);edges={e for e in bm.edges if len(e.link_faces)==2 and sum(f.material_index==1 for f in e.link_faces)==1}
    while edges:
        e=edges.pop();start=e.verts[0];v=e.verts[1];points=[start.co.copy(),v.co.copy()]
        while v!=start:
            nxt=next((other for other in v.link_edges if other in edges),None)
            if nxt is None:break
            edges.remove(nxt);v=nxt.other_vert(v)
            if v!=start:points.append(v.co.copy())
        if len(points)>3:tube('Flush bonded glass edge seal',points,.0038,'rubber',6,True)
    bm.free();solidify(o,.007)
    for s in (-1,1):
        mx=lf-.22;my=s*(sw+.105);mz=belt+.12
        rod('Swept mirror stem',(lf-.29,s*sw,belt+.045),(mx,my,mz),.024,'rubber',12)
        sphere('Moulded aerodynamic mirror',(mx,my,mz),(.13,.09,.062),'car_slate',32,16)
        sphere('Mirror reflecting inset',(mx-.112,my,mz),(.008,.069,.045),'rail',24,12)

def body_skin(L,W,belt,z0,lf,lr,style):
    def deform(p):
        x,y,z=p;u=x/(L/2);v=y/(W/2);t=(z-z0)/(belt-z0)
        # Rounded, near-level bonnet, fender shoulders and drawn-in rocker panel.
        end=max(0,(abs(u)-.72)/.28);y*=1-.11*end**2
        y*=.94+.06*math.sin(t*math.pi*.82)-.017*math.exp(-((t-.43)/.23)**2)
        hood=max(0,min(1,(x-lf)/(L/2-lf)))
        rear=max(0,min(1,(lr-x)/max(.2,lr+L/2)))
        top=belt-(.145 if style not in ('pickup','suv','van') else .085)*hood-(.045 if style in ('sedan','saloon','coupe') else .012)*rear
        top+=.028*(1-v*v)
        z=z0+(top-z0)*t
        x-=math.copysign(.18*abs(v)**4+.035*(abs(2*t-1)**3),x)*end**2
        return (x,y,z)
    return cage('Subdivided six-face body control cage',(0,0,(z0+belt)/2),(L,W,belt-z0),rounding=.14,levels=3,deform=deform)

def face_details(body,kind,L,W,belt,z0):
    bvh=BVHTree.FromPolygons([v.co for v in body.data.vertices],[p.vertices for p in body.data.polygons]);index=list(SPECS).index(kind)
    def fit(y,z,end,offset=.006):
        p,n,_,_=bvh.ray_cast(Vector((end*(L/2+1),y,z)),Vector((-end,0,0)))
        return p+Vector((end*offset,0,0)) if p else Vector((end*(L/2-.02),y,z))
    for end in (-1,1):
        z=belt-(.30 if end>0 else .18)
        # Class-specific lamp perimeter controls: hatch almond, sedan swept,
        # SUV upright, coupe swept slit, van/pickup stacked compound lenses.
        outline={
          'small_hatchback':[(.21,-.065),(.43,-.025),(.465,.125),(.32,.10)],
          'compact_sedan':[(.24,-.045),(.46,-.005),(.47,.075),(.25,.065)],
          'large_sedan':[(.23,-.050),(.45,-.035),(.465,.05),(.24,.09)],
          'estate':[(.19,-.055),(.45,-.030),(.455,.055),(.28,.10)],
          'small_suv':[(.24,-.07),(.46,-.04),(.47,.09),(.27,.11)],
          'large_suv':[(.29,-.09),(.45,-.08),(.455,.13),(.29,.14)],
          'pickup':[(.28,-.12),(.44,-.12),(.455,.14),(.28,.15)],
          'panel_van':[(.30,-.10),(.455,-.06),(.46,.15),(.35,.17)],
          'minivan':[(.22,-.045),(.45,-.015),(.47,.10),(.30,.07)],
          'sports_coupe':[(.23,-.025),(.46,.005),(.43,.085),(.27,.065)]}.get(kind,[(.25,-.10),(.44,-.08),(.46,.12),(.27,.14)])
        if end<0:
            outline={
              'small_hatchback':[(.32,-.11),(.46,-.075),(.465,.13),(.37,.12)],
              'compact_sedan':[(.22,-.055),(.46,-.035),(.455,.07),(.26,.09)],
              'large_sedan':[(.18,-.050),(.45,-.045),(.46,.050),(.20,.07)],
              'estate':[(.39,-.15),(.46,-.10),(.46,.14),(.395,.17)],
              'small_suv':[(.27,-.075),(.46,-.05),(.455,.12),(.36,.14)],
              'large_suv':[(.37,-.14),(.46,-.12),(.465,.15),(.37,.14)],
              'pickup':[(.39,-.20),(.46,-.18),(.46,.13),(.39,.13)],
              'panel_van':[(.40,-.18),(.46,-.17),(.46,.17),(.40,.18)],
              'minivan':[(.24,-.06),(.46,-.045),(.465,.10),(.32,.115)],
              'sports_coupe':[(.22,-.035),(.46,-.025),(.455,.045),(.22,.035)]}.get(kind,[(.24,-.07),(.46,-.045),(.46,.07),(.28,.095)])
        for s in (-1,1):
            pts=[fit(s*q*W,z+dz,end,.009) for q,dz in outline];centre=sum(pts,Vector())/4
            def fitted(name,points,mat,off):
                curved_patch(name,points,mat,0,0);o=OBJECTS[-1]
                for v in o.data.vertices:v.co=fit(v.co.y,v.co.z,end,off)
                o.data.update()
                solidify(o,.002)
            # Cut a real shallow optical cavity. The lens lies on the original
            # skin, with the reflector behind it, rather than on top of a panel.
            surface=[fit(s*q*W,z+dz,end,0) for q,dz in outline]
            frontx=end*(L/2+.20);backx=(min(p.x for p in surface)-.08) if end>0 else (max(p.x for p in surface)+.08)
            cutpts=[(xx,p.y,p.z) for xx in (frontx,backx) for p in surface]
            cutter=mesh('Lamp recess cutting tool',cutpts,[(0,1,2,3),(7,6,5,4)]+[(i,(i+1)%4,(i+1)%4+4,i+4) for i in range(4)],'rubber');boolean(body,cutter)
            fitted('Inset lamp dark gasket',pts,'rubber',-.032)
            edge=[]
            for j,(q,dz) in enumerate(outline):
                q1,dz1=outline[(j+1)%4]
                for t in np.linspace(0,1,9,endpoint=False):edge.append(fit(s*(q*(1-t)+q1*t)*W,z+dz*(1-t)+dz1*t,end,.003))
            tube('Bonded lamp perimeter seal',edge,.004,'rubber',8,True)
            inner=[centre+(p-centre)*.88+Vector((end*.004,0,0)) for p in pts]
            fitted('Optical lamp reflector',inner,'rail',-.021)
            # Reflector projectors under a clear lens give depth at ten metres.
            for q in (.32,.40):
                c=fit(s*q*W,z+.025,end,-.012);rod('Lamp projector',c,c+Vector((end*.004,0,0)),.037 if end>0 else .025,'lamp' if end>0 else 'signal_red',24)
            fitted('Smoked clear lamp cover',inner,'glass_warm' if end>0 else 'signal_red',.003)
            tube('Lamp signature', [fit(s*q*W,z-.027,end,-.003) for q in np.linspace(.28,.43,12)],.006,'lamp' if end>0 else 'signal_red',8)
        # Fascia inset is fitted into the painted bumper volume; no slab bumper.
        gw=W*{'small_hatchback':.16,'compact_sedan':.23,'large_sedan':.25,'estate':.17,'small_suv':.23,'large_suv':.27,'pickup':.25,'panel_van':.24,'minivan':.20,'sports_coupe':.25}.get(kind,.20);gz=z-.015 if kind in ('pickup','large_suv') else z-.06
        if end>0:
            shape=[(-gw,gz-.07),(gw,gz-.07),(gw*.83,gz+.065),(-gw*.83,gz+.065)]
            pts=[fit(y,zz,end,.011) for y,zz in shape];fitted('Recessed grille mouth',pts,'rubber',.010);tube('Grille surround',pts,.008,'rail',8,True)
            for dz in (-.035,.002,.037):tube('Grille fine bars',[fit(y,gz+dz,end,.018) for y in np.linspace(-gw*.88,gw*.88,15)],.005,'metal',6)
            intake=[fit(y,z0+.15+dz,end,.012) for y,dz in [(-W*.33,-.045),(W*.33,-.045),(W*.29,.065),(-W*.29,.065)]]
            fitted('Lower radiator intake',intake,'rubber',.009)
            for yy in (-W*.35,W*.35):
                pts=[fit(yy+dy,z0+.20+dz,end,.014) for dy,dz in [(-.07,-.04),(.07,-.04),(.055,.05),(-.055,.05)]]
                fitted('Fog lamp inset',pts,'rubber',.011);c=fit(yy,z0+.20,end,.018);rod('Fog projector',c,c+Vector((end*.01,0,0)),.026,'lamp',24)
        # Number plate on the bumper at realistic width; bumper contour seam.
        p=fit(0,z0+.19 if end>0 else z0+.28,end,.021)
        box('Plate backing',p,(.016,.48,.12),'rubber',.009)
        box('Unbranded registration',p+Vector((end*.010,0,0)),(.009,.45,.10),'paint_white',.006)
        text('Invented plate','GP '+str(240+index*37),p+Vector((end*.016,0,0)),.055,'metal',(math.pi/2,0,end*math.pi/2))
        tube('Integrated bumper joint',[fit(y,z0+.28+.04*(2*y/W)**2+.012*(index%4),end,.002) for y in np.linspace(-W*.42,W*.42,45)],.002,'rubber',5)
        if end<0:
            for s in (-1,1):tube('Rear bumper reflector',[fit(s*y,z0+.18,end,.013) for y in np.linspace(W*.30,W*.39,8)],.012,'signal_red',8)
    # Harden only the aperture returns; smooth exterior normals must not bend
    # across the sharp inset wall into the reflector pocket.
    bm=bmesh.new();bm.from_mesh(body.data)
    for e in bm.edges:
        if len(e.link_faces)==2 and e.calc_face_angle()>.65:e.smooth=False
    bm.to_mesh(body.data);bm.free()
    if body.data.has_custom_normals:body.data.normals_split_custom_set([(0,0,0)]*len(body.data.loops))
    return bvh

def car(kind):
    from vehicles import wheel
    L,W,H,wb,r,xf,xr,lf,lr,style=SPECS[kind]
    if style=='truck':return truck()
    belt=.94 if style not in ('coupe','suv','pickup','van','mpv') else {'coupe':.88,'suv':1.04,'pickup':1.08,'van':1.10,'mpv':1.01}[style]
    z0=.19 if style not in ('suv','pickup','crossover') else .25
    body=body_skin(L,W,belt,z0,lf,lr,style)
    for x in (-wb/2,wb/2):
        bpy.ops.mesh.primitive_cylinder_add(vertices=96,radius=r+.038,depth=W*1.4,location=(x,0,r),rotation=(math.pi/2,0,0));boolean(body,bpy.context.object)
    cut=box('Cabin void tool',((lf+lr)/2,0,belt+.25),(lf-lr-.12,W*.80,1.12),'rubber',.09);boolean(body,cut)
    if style=='pickup':
        cut=box('Load bed tool',(-L*.33,0,1.05),(L*.29,W*.80,.95),'rubber',.07);boolean(body,cut)
        box('Pressed load bed',(-L*.33,0,.62),(L*.29,W*.80,.06),'rubber',.02)
        for y in np.linspace(-W*.35,W*.35,11):rod('Load bed ribs',(-L*.47,y,.66),(-L*.20,y,.66),.009,'metal',6)
    bevel(body,.009,3)
    if body.data.has_custom_normals:body.data.normals_split_custom_set([(0,0,0)]*len(body.data.loops))
    decimate(body,14500)
    bvh=face_details(body,kind,L,W,belt,z0)
    def side(x,z,s,off=.003):
        p,n,_,_=bvh.ray_cast(Vector((x,s*(W+1),z)),Vector((0,-s,0)))
        return p+n*off if p else Vector((x,s*(W/2-.02),z))
    for s in (-1,1):
        for x in (-wb/2,wb/2):
            before=set(OBJECTS);wheel(x,s*(W/2-.105),r,.215 if W<1.9 else .245,5 if style in ('van','pickup') else 7);compact_parts(before,6200,'Detailed alloy wheel assembly')
            pts=[side(x+(r+.052)*math.cos(a),r+(r+.052)*math.sin(a),s,.005) for a in np.linspace(-.18,math.pi+.18,54)]
            tube('Rolled painted arch flange',pts,.012,'car_slate',8)
            tube('Wheel arch inner liner',[p-Vector((0,s*.015,0)) for p in pts],.018,'rubber',8)
        doorxs=[lf-.10,(lf+lr)/2,lr+.14] if style not in ('coupe','pickup','van') else [lf-.10,xr+.08]
        if style=='van':doorxs=[lf-.10,lr+.67*(lf-lr)]
        for x in doorxs:
            seam=[]
            for t in np.linspace(0,1,35):
                z=z0+.10+t*(belt-z0-.13);xx=x+.025*math.sin(t*math.pi);ar=r+.065
                for axle,sign in ((-wb/2,1),(wb/2,-1)):
                    if abs(x-axle)<ar+.06:
                        if z<=r+ar:edge=axle+sign*(math.sqrt(max(0,ar*ar-(z-r)**2))+.025)
                        else:edge=(axle+sign*.025)*(1-(z-r-ar)/max(.01,belt-r-ar))+x*((z-r-ar)/max(.01,belt-r-ar))
                        xx=max(xx,edge) if sign>0 else min(xx,edge)
                seam.append(side(xx,z,s))
            tube('Fitted door opening seam',seam,.0025,'rubber',6)
        for x in doorxs[1:]:
            p=side(x+.16,belt-.115,s,.009);cage('Recessed handle pocket',p,(.17,.016,.038),'rubber',.012,2);cage('Flush door pull',p+Vector((0,s*.012,.005)),(.13,.026,.022),'car_slate',.008,2)
        tube('Drawn rocker contour',[side(x,z0+.095,s) for x in np.linspace(-wb/2+r+.06,wb/2-r-.06,34)],.004,'car_slate',6)
        tube('Subtle shoulder highlight',[side(x,belt-.09,s,.001) for x in np.linspace(lr+.07,lf+.24,40)],.003,'car_slate',6)
        if s<0:ellipse('Fuel filler seam',side(-wb*.42,belt-.16,s),(.075,0,0),(0,0,.065),.002,'rubber',32,5)
    cabin(L,W,H,belt,xf,xr,lf,lr,style)
    if style=='van':
        upper=next(o for o in OBJECTS if o.name=='Continuous roof pillar and glazing control cage');uvh=BVHTree.FromPolygons([v.co for v in upper.data.vertices],[p.vertices for p in upper.data.polygons])
        def rearfit(y,z,off=.004):
            p,n,_,_=(uvh if z>belt-.025 else bvh).ray_cast(Vector((-L,y,z)),Vector((1,0,0)))
            return p+Vector((-off,0,0)) if p else Vector((-L/2+.02-off,y,z))
        tube('Rear cargo doors centre seal',[rearfit(0,z) for z in np.linspace(z0+.20,H-.13,70)],.005,'rubber',8)
        for s in (-1,1):
            tube('Rear cargo opening jamb',[rearfit(s*W*.36,z) for z in np.linspace(z0+.20,H-.17,65)],.004,'rubber',8)
            for zz in (z0+.20,H-.17):tube('Rear cargo door header and threshold',[rearfit(y,zz) for y in np.linspace(0,s*W*.36,30)],.004,'rubber',8)
            for zz in (.65,1.78):
                p=rearfit(s*W*.36,zz,.012);box('Rear cargo hinge leaf',p,(.018,.085,.065),'metal',.01);rod('Cargo hinge pin',p-Vector((0,0,.045)),p+Vector((0,0,.045)),.012,'metal',12)
        p=rearfit(-.13,1.05,.018);box('Rear cargo latch recess',p,(.019,.15,.065),'rubber',.012);box('Rear cargo latch pull',p-Vector((.016,0,0)),(.024,.11,.022),'metal',.006)
        for s in (-1,1):
            def cargo_fit(x,z):
                if z<belt-.02:return side(x,z,s)
                p,n,_,_=uvh.ray_cast(Vector((x,s*W,z)),Vector((0,-s,0)))
                return p+n*.003 if p else side(x,min(z,belt-.02),s)
            tube('Cargo sliding door rear gap',[cargo_fit(-2.25,z) for z in np.linspace(z0+.1,H-.23,45)],.0025,'rubber',6)
            tube('Cargo door upper track',[cargo_fit(x,1.65) for x in np.linspace(-2.26,.47,45)],.007,'metal',8)
            p=cargo_fit(.29,1.02);box('Sliding cargo door pull',p,(.14,.025,.035),'rubber',.012)
    for xx in (lf+.04,lr-.06):
        pts=[]
        for y in np.linspace(-W*.39,W*.39,40):
            p,n,_,_=bvh.ray_cast(Vector((xx,y,H+1)),Vector((0,0,-1)))
            if p:pts.append(p+n*.002)
        if len(pts)>1:tube('Bonnet or hatch shut line',pts,.002,'rubber',5)
    box('Underbody tray',(0,0,z0+.03),(wb+.45,W*.79,.06),'rubber',.025)
    for x in (-wb/2,wb/2):rod('Axle cross member',(x,-W*.37,r),(x,W*.37,r),.035,'metal',12)
    if style in ('estate','suv','crossover','mpv'):
        for s in (-1,1):tube('Low roof load rail',[(xr+.12,s*W*.32,H-.04),(xr+.23,s*W*.32,H+.01),(xf-.18,s*W*.32,H+.01),(xf-.08,s*W*.32,H-.04)],.015,'metal',10)
    return {'id':kind,'category':'vehicles','nominal_dimensions_m':[L,W,H],'wheelbase_m':wb,'ground_contacts_enu_m':[[x,s*(W/2-.105),0] for x in (-wb/2,wb/2) for s in (-1,1)],'replaces':['car'],'body_design':style,'paint_parameter':'car_slate.baseColorFactor','variation_parameters':{'DirtStrength':[0,1,.35],'WearStrength':[0,1,.2]}}

def compact_parts(before,target,name):
    obs=[o for o in OBJECTS if o not in before];o=join(obs,name)
    OBJECTS[:]=[p for p in OBJECTS if p in before];OBJECTS.append(o);decimate(o,target)

def truck():
    from vehicles import wheel
    L,W,H,wb,r,xf,xr,lf,lr,style=SPECS['box_truck'];cabW=2.08
    body=body_skin(2.12,cabW,1.33,.30,.55,-.85,'van')
    for v in body.data.vertices:v.co.x+=2.16
    front=2.12;rear=front-wb
    bpy.ops.mesh.primitive_cylinder_add(vertices=96,radius=r+.045,depth=3,location=(front,0,r),rotation=(math.pi/2,0,0));boolean(body,bpy.context.object)
    cut=box('Truck cab void',(2.0,0,1.7),(1.45,1.7,1.5),'rubber',.05);boolean(body,cut);bevel(body,.012,3);decimate(body,14500)
    if body.data.has_custom_normals:body.data.normals_split_custom_set([(0,0,0)]*len(body.data.loops))
    cabin(2.12,cabW,2.24,1.33,2.50,1.20,2.98,1.03,'truck')
    cabvh=BVHTree.FromPolygons([v.co for v in body.data.vertices],[p.vertices for p in body.data.polygons])
    def cabface(y,z):
        p,_,_,_=cabvh.ray_cast(Vector((4,y,z)),Vector((-1,0,0)));return p.x if p else 3.16
    def cabside(x,z,s,off=.006):
        p,n,_,_=cabvh.ray_cast(Vector((x,s*3,z)),Vector((0,-s,0)))
        return p+n*off if p else Vector((x,s*(cabW/2-.03),z))
    for s in (-1,1):
        for x in (rear,front):
            before=set(OBJECTS);wheel(x,s*1.025,r,.25,6);compact_parts(before,6200,'Commercial wheel assembly')
        cage('Cargo sandwich side',(-1.02,s*1.12,1.99),(4.38,.055,2.17),'paint_white',.03,2)
        for x in np.linspace(-3.13,1.08,9):
            rod('Box body joint',(x,s*1.155,.93),(x,s*1.155,3.06),.010,'rail',8)
            for z in np.linspace(1.02,3.0,9):sphere('Box body rivet',(x,s*1.168,z),(.003,.003,.003),'rail',8,6)
        for z in (.91,3.07):box('Cargo edge extrusion',(-1.02,s*1.13,z),(4.4,.05,.055),'rail',.012)
        box('Cab entry tread',(1.25,s*1.02,.40),(.46,.22,.075),'rubber',.02)
        tube('Cab door rear shut line',[cabside(1.24,z,s) for z in np.linspace(.48,1.30,34)],.004,'rubber',6)
        tube('Cab door front shut line',[cabside(2.76,z,s) for z in np.linspace(.48,1.30,34)],.004,'rubber',6)
        for z in (.48,1.29):tube('Cab door sill and waist seal',[cabside(x,max(z,r+math.sqrt(max(0,(r+.075)**2-(x-front)**2))+.012) if abs(x-front)<r+.075 else z,s) for x in np.linspace(1.24,2.76,56)],.003,'rubber',6)
        p=cabside(1.49,1.17,s,.012);box('Cab recessed handle',p,(.18,.024,.045),'rubber',.012);box('Cab handle grip',p+Vector((0,s*.014,0)),(.14,.025,.022),'metal',.006)
        pts=[cabside(front+(r+.058)*math.cos(a),r+(r+.058)*math.sin(a),s) for a in np.linspace(-.15,math.pi+.15,56)]
        tube('Cab painted wheel arch lip',pts,.014,'car_slate',10);tube('Cab black wheelhouse liner',[p-Vector((0,s*.012,0)) for p in pts],.018,'rubber',8)
        for xx in np.linspace(1.12,1.42,5):rod('Entry tread grip',(xx,s*.94,.446),(xx,s*1.12,.446),.005,'metal',6)
    box('Cargo front bulkhead',(1.15,0,1.99),(.06,2.25,2.17),'paint_white',.025)
    cage('Cargo insulated roof',(-1.02,0,3.065),(4.4,2.30,.07),'paint_white',.025,2)
    box('Cargo structural floor',(-1.02,0,.92),(4.4,2.28,.10),'metal',.02)
    for z in np.linspace(1.04,2.98,16):box('Roller shutter slat',(-3.23,0,z),(.035,2.12,.115),'paint_white',.007)
    for s in (-1,1):
        rod('Shutter locking rod',(-3.255,s*.80,1.05),(-3.255,s*.80,2.1),.012,'rail',12)
        for end,x in ((-1,-3.26),(1,3.21)):
            if end>0:
                for name,hw,hh,mat,off in [('Truck lamp gasket',.155,.10,'rubber',.004),('Truck fitted lamp lens',.135,.08,'lamp',.010)]:
                    points=[(3.2,s*.69+dy,.82+dz) for dy,dz in [(-hw,-hh),(hw,-hh),(hw,hh),(-hw,hh)]];curved_patch(name,points,mat,0,0);o=OBJECTS[-1]
                    for v in o.data.vertices:v.co.x=cabface(v.co.y,v.co.z)+off
                    o.data.update();solidify(o,.004)
            else:
                cage('Truck lamp recess',(x,s*.78,.80),(.04,.28,.18),'rubber',.035,2)
                cage('Truck lamp lens',(x+end*.02,s*.78,.80),(.025,.24,.13),'signal_red',.025,2)
    cage('Truck radiator opening',(3.215,0,.82),(.02,.76,.18),'rubber',.025,2)
    for z in (.76,.81,.86):box('Cab grille vane',(3.23,0,z),(.016,.69,.012),'metal',.004)
    cage('Integrated cab lower bumper',(3.13,0,.43),(.18,2.03,.20),'car_slate',.065,2)
    box('Rear underride bar',(-3.20,0,.42),(.12,2.18,.12),'metal',.025)
    for y in (-.66,.66):box('Ladder chassis',(0,y,.55),(6.3,.12,.18),'metal',.02)
    for end,x in ((-1,-3.265),(1,3.23)):
        box('Unbranded plate',(x,0,.59),(.012,.46,.11),'paint_white',.006);text('Original plate','GP 518',(x+end*.008,0,.59),.055,'metal',(math.pi/2,0,end*math.pi/2))
    return {'id':'box_truck','category':'vehicles','nominal_dimensions_m':[L,W,H],'wheelbase_m':wb,'ground_contacts_enu_m':[[x,s*1.025,0] for x in (rear,front) for s in (-1,1)],'replaces':['car'],'paint_parameter':'car_slate.baseColorFactor'}

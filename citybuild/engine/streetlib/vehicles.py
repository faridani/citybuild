"""Original distinct vehicle bodies. No brands, downloaded models or image projections."""
from core import *
from mathutils.bvhtree import BVHTree
# L,W,H (body excluding mirrors), wheelbase, tyre radius, roof front/rear and
# lower windscreen/rear screen X fractions. Each class has its own body stations.
SPECS={
'small_hatchback':(3.92,1.73,1.49,2.48,.295,.08,-.28,.24,-.43,'hatch'),
'compact_sedan':(4.48,1.79,1.45,2.66,.307,.08,-.18,.24,-.30,'sedan'),
'large_sedan':(5.03,1.88,1.47,2.94,.326,.07,-.20,.27,-.34,'saloon'),
'estate':(4.72,1.83,1.49,2.78,.318,.10,-.35,.28,-.45,'estate'),
'small_suv':(4.36,1.84,1.67,2.64,.344,.12,-.28,.29,-.43,'crossover'),
'large_suv':(5.10,2.02,1.88,3.02,.378,.15,-.34,.31,-.46,'suv'),
'pickup':(5.62,2.03,1.86,3.42,.385,.19,-.12,.34,-.16,'pickup'),
'panel_van':(5.30,2.02,2.42,3.26,.346,.33,-.43,.45,-.46,'van'),
'minivan':(5.06,1.95,1.78,3.04,.335,.19,-.34,.35,-.46,'mpv'),
'sports_coupe':(4.42,1.87,1.28,2.63,.324,.035,-.18,.23,-.32,'coupe'),
'box_truck':(6.80,2.32,3.30,3.95,.43,.35,.17,.48,.15,'truck')}

def wheel(x,y,r,w,spokes=7):
    side=1 if y>=0 else -1;cy=y;v=[];f=[];uv=[];N=72
    # Real tyre cross section: bead, sidewall shoulder, tread crown, opposed bead.
    profile=[(-.50,.63),(-.54,.72),(-.53,.86),(-.45,.965),(-.30,1),(.30,1),(.45,.965),(.53,.86),(.54,.72),(.50,.63)]
    for j,(a,b) in enumerate(profile):
        for i in range(N):
            t=TAU*i/N;v.append((x+r*b*math.sin(t),cy+w*a,max(0,r+r*b*math.cos(t))));uv.append((i/N,j/(len(profile)-1)))
    for j in range(len(profile)-1):
        for i in range(N):f.append((j*N+i,j*N+(i+1)%N,(j+1)*N+(i+1)%N,(j+1)*N+i))
    mesh('Radial tyre casing',v,f,'rubber',uv=uv)
    for a in (-.25,0,.25):ellipse('Circumferential tread groove',(x,cy+w*a,r),(r*.999,0,0),(0,0,r*.999),.0024,'rubber',72,5)
    for a in (-.22,.22):
        for i in range(48):
            t=TAU*i/48;pts=[]
            for k in range(3):
                q=t+k*.009;pts.append((x+r*.998*math.sin(q),cy+w*(a+(k-1)*.09),max(.001,r+r*.998*math.cos(q))))
            tube('Tread siping',pts,.0016,'metal',4)
    outer=cy+side*w*.48
    ellipse('Cast rim rolled lip',(x,outer,r),(r*.665,0,0),(0,0,r*.665),.012,'rail',72,8)
    ellipse('Rim inner barrel',(x,outer-side*.035,r),(r*.62,0,0),(0,0,r*.62),.026,'metal',64,8)
    rod('Ventilated brake rotor',(x,outer-side*.07,r),(x,outer-side*.058,r),r*.52,'rail',64)
    for i in range(24):
        a=i*TAU/24;rod('Rotor drill',(x+r*.43*math.cos(a),outer-side*.056,r+r*.43*math.sin(a)),(x+r*.43*math.cos(a),outer-side*.054,r+r*.43*math.sin(a)),.0045,'rubber',5)
    box('Brake caliper',(x+r*.40,outer-side*.046,r),(.065,.06,r*.45),'metal',.015)
    for i in range(spokes):
        a=i*TAU/spokes
        for delta in (-.065,.065):
            pts=[(x+r*q*math.cos(a+delta*q*2),outer-side*(.035*(1-q)),r+r*q*math.sin(a+delta*q*2)) for q in (.13,.30,.48,.63)]
            tube('Forged split spoke',pts,.014,'rail',8,radii=[.019,.016,.014,.012])
    rod('Hub cap',(x,outer-side*.02,r),(x,outer+.003*side,r),r*.14,'rail',32)
    for i in range(5):
        a=TAU*i/5;rod('Recessed lug',(x+r*.105*math.cos(a),outer,r+r*.105*math.sin(a)),(x+r*.105*math.cos(a),outer+.008*side,r+r*.105*math.sin(a)),.008,'metal',6)
    rod('Axle stub',(x,cy-side*w*.5,r),(x,cy-side*w*.9,r),.047,'metal',20)

def pane(name,corners,bulge=.012):
    a,b,c,d=map(Vector,corners);v=[];f=[];nu=12;nv=7
    normal=(b-a).cross(d-a).normalized()
    for i in range(nu+1):
        u=i/nu
        for j in range(nv+1):
            t=j/nv;p=(a*(1-u)+b*u)*(1-t)+(d*(1-u)+c*u)*t;p+=normal*bulge*math.sin(math.pi*u)*math.sin(math.pi*t);v.append(p)
    for i in range(nu):
        for j in range(nv):k=i*(nv+1)+j;f.append((k,k+nv+1,k+nv+2,k+1))
    o=mesh(name,v,f,'glass',False);solidify(o,.0035);tube(name+' rubber seal',corners,.006,'rubber',8,True);return o

def pillar(name,a,b,width,depth,mat='car_slate'):
    a,b=Vector(a),Vector(b);o=box(name,(a+b)/2,(depth,width,(b-a).length),mat,min(width,depth)*.22,4);o.rotation_euler=(b-a).to_track_quat('Z','Y').to_euler();return o

def cabin(L,W,H,belt,xf,xr,lf,lr,style):
    roofw=W*(.38 if style=='coupe' else .405 if style not in ('van','truck') else .445);sidew=W*.466;rz=H-.055
    # The roof is a rolled shell with its own curvature and drip channels.
    v=[];f=[];N=32;K=28
    for i in range(K+1):
        t=i/K;x=xr+(xf-xr)*t
        for j in range(N+1):q=-1+2*j/N;v.append((x,roofw*q,rz+.055*(1-q*q)+.026*math.sin(math.pi*t)))
    for i in range(K):
        for j in range(N):k=i*(N+1)+j;f.append((k,k+N+1,k+N+2,k+1))
    solidify(mesh('Pressed roof skin',v,f,'car_slate'),.027)
    pane('Laminated windscreen',[(lf,-sidew*.97,belt+.025),(lf,sidew*.97,belt+.025),(xf,roofw*.96,rz-.018),(xf,-roofw*.96,rz-.018)],.026)
    if style not in ('pickup','van','truck'):
        pane('Heated rear glazing',[(xr,-roofw*.94,rz-.015),(xr,roofw*.94,rz-.015),(lr,sidew*.96,belt+.035),(lr,-sidew*.96,belt+.035)],.02)
        for dz in (.09,.17,.25,.33):
            t=dz/max(.4,rz-belt);x=lr*(1-t)+xr*t;w=sidew*(1-t)+roofw*t
            rod('Rear demister',(x,-w*.9,belt+dz),(x,w*.9,belt+dz),.001,'metal',4)
    else:
        solidify(mesh('Cab rear wall',[(xr,-roofw,rz),(xr,roofw,rz),(lr,sidew,belt),(lr,-sidew,belt)],[(0,1,2,3)],'car_slate'),.025)
        if style=='pickup':pane('Pickup rear window',[(xr-.008,-roofw*.7,rz-.08),(xr-.008,roofw*.7,rz-.08),(lr-.015,sidew*.7,belt+.14),(lr-.015,-sidew*.7,belt+.14)])
    for s in (-1,1):
        A=(lf,s*sidew,belt);B=(xf,s*roofw,rz);C=(xr,s*roofw,rz);D=(lr,s*sidew,belt)
        pillar('Pressed A pillar',A,B,.054,.066);pillar('Sculpted C pillar',C,D,.07,.11)
        pillar('Roof edge panel',B,C,.042,.065);tube('Window belt chrome',[A,D],.005,'rail',8)
        count=1 if style in ('pickup','truck','van','coupe') else (3 if style in ('estate','suv','mpv') else 2)
        for k in range(count):
            t0=k/count;t1=(k+1)/count
            if style=='van':t1=.37
            aa=Vector(A).lerp(Vector(D),t0);dd=Vector(A).lerp(Vector(D),t1);bb=Vector(B).lerp(Vector(C),t0);cc=Vector(B).lerp(Vector(C),t1)
            aa.x-=.035;dd.x+=.035;bb.x-=.035;cc.x+=.035;aa.z+=.035;dd.z+=.035;bb.z-=.045;cc.z-=.045
            pane('Side glazing '+str(k),[aa,bb,cc,dd],.008)
            if k<count-1:rod('B pillar',dd,cc,.032,'rubber',10)
        if style=='van':
            # Large pressed opaque cargo panels with perimeter joints, never glazing.
            solidify(mesh('Cargo upper side',[(lf-(lf-lr)*.37,s*sidew,belt),(xf-(xf-xr)*.37,s*roofw,rz),C,D],[(0,1,2,3)],'car_slate'),.022)
            for z in (belt+.20,rz-.22):rod('Cargo press line',(lr+.15,s*(sidew+roofw)/2,z),(xf-.7,s*(sidew+roofw)/2,z),.004,'car_slate',6)
        mx=lf-.12;my=s*(sidew+.13);mz=belt+.13
        rod('Mirror pedestal',(lf-.20,s*sidew,belt+.1),(mx,my,mz),.025,'rubber',12)
        sphere('Moulded mirror housing',(mx,my,mz),(.125,.085,.065),'car_slate',24,14)
        sphere('Mirror glass',(mx-.105,my,mz),(.008,.067,.048),'rail',24,12)
        # Wipers sit on the screen, swept along the lower edge.
    for xx in (xf,xr):box('Roof header',(xx,0,rz-.008),(.085,roofw*2,.065),'car_slate',.018,4)
    for y in (-W*.24,W*.15):
        rod('Wiper arm',(lf-.012,y,belt+.04),(lf-.09,y+.10,belt+.13),.004,'metal',8)
        rod('Wiper blade',(lf-.09,y-.15,belt+.13),(lf-.09,y+.22,belt+.13),.007,'rubber',8)
    # Upholstery visible through clear panes: floor, seat shells, piping and headrests.
    box('Cabin floor',((lf+lr)/2,0,.30),(lf-lr,W*.79,.08),'rubber',.025)
    front=lf-.52
    rows=[front] if style in ('pickup','van','truck','coupe') else [front,front-.85]
    for x in rows:
        for s in (-1,1):
            box('Seat cushion',(x,s*W*.22,.49),(.45,.44,.13),'rubber',.055,4)
            back=box('Contoured seat back',(x-.23,s*W*.22,.77),(.13,.44,.53),'rubber',.058,4);back.rotation_euler.y=-.12
            box('Head restraint',(x-.25,s*W*.22,1.09 if H>1.42 else .99),(.12,.27,.16),'rubber',.045,4)
            for yy in (-.17,.17):tube('Seat welt',[(x+.17,s*W*.22+yy,.55),(x-.16,s*W*.22+yy,.55),(x-.19,s*W*.22+yy,.97)],.0035,'metal',6)
    box('Dashboard',(lf-.30,0,belt-.14),(.25,W*.80,.14),'rubber',.045,5)
    box('Instrument hood',(lf-.29,W*.23,belt+.015),(.22,.38,.07),'rubber',.035)
    for y in (-.52,0,.52):box('Dash air vent',(lf-.282,y,belt-.055),(.012,.16,.04),'metal',.008)
    rod('Steering column',(lf-.16,W*.23,belt-.19),(lf-.47,W*.23,belt-.02),.021,'metal',16)
    ellipse('Steering wheel',(lf-.47,W*.23,belt-.02),(.07,0,.145),(0,.16,0),.016,'rubber',48,10)
    for a in (0,2.1,4.2):rod('Steering spoke',(lf-.47,W*.23,belt-.02),(lf-.47+.06*math.cos(a),W*.23+.14*math.sin(a),belt-.02+.125*math.cos(a)),.012,'metal',8)
    box('Centre console',(front+.12,0,.55),(.50,.19,.30),'rubber',.035)

def first_pass_car(kind):
    L,W,H,wb,r,rf,rr,lf,lr,style=SPECS[kind];belt=H*(.66 if style not in ('van','truck') else .49);z0=.23 if r<.35 else .30
    if style=='truck':return truck()
    # Different manufactured sections; shoulder/tumblehome/front rake differ per body.
    shapes={
    'hatch':[(0,.78,.80),(.05,.94,.99),(.17,1,1.04),(.45,1,1),(.74,.99,.97),(.92,.91,.90),(1,.75,.71)],
    'sedan':[(0,.80,.82),(.07,.96,.91),(.24,1,1),(.52,1,1.02),(.78,.97,.97),(.94,.91,.85),(1,.76,.77)],
    'saloon':[(0,.82,.79),(.06,.96,.90),(.25,1,1.03),(.50,1,1.01),(.78,.99,.97),(.94,.94,.89),(1,.82,.77)],
    'estate':[(0,.85,.91),(.06,.98,1.02),(.28,1,1.03),(.54,1,1),(.80,.98,.96),(.95,.90,.85),(1,.75,.74)],
    'crossover':[(0,.77,.89),(.06,.96,1),(.25,1,1.01),(.52,1,1),(.76,1,.96),(.94,.92,.89),(1,.78,.78)],
    'suv':[(0,.86,.92),(.06,.99,1.02),(.23,1,1.02),(.52,1,1.01),(.82,.99,.98),(.96,.94,.90),(1,.85,.81)],
    'pickup':[(0,.91,.99),(.05,1,1.01),(.27,1,1),(.50,1,1),(.80,1,1),(.95,.94,.92),(1,.85,.82)],
    'van':[(0,.90,1.02),(.04,1,1.04),(.25,1,1.03),(.5,1,1.02),(.84,1,.99),(.97,.92,.89),(1,.80,.77)],
    'mpv':[(0,.80,.96),(.05,.96,1.03),(.26,1,1.03),(.55,1,1.01),(.82,.99,.96),(.96,.89,.84),(1,.72,.73)],
    'coupe':[(0,.82,.94),(.08,1,1.02),(.27,1.02,1.02),(.51,.97,.98),(.80,1.02,.95),(.95,.92,.81),(1,.75,.68)]}
    stations=spline([((t-.5)*L,w*W/2,h*belt*(1-.16*max(0,(t-.68)/.32))) for t,w,h in shapes[style]],12);v=[];f=[];N=48
    for x,w,h in stations:
        for j in range(N):
            a=j*TAU/N;sy=math.sin(a);cz=math.cos(a);y=w*math.copysign(abs(sy)**.25,sy);z=(h+z0)/2+(h-z0)/2*math.copysign(abs(cz)**.25,cz)
            z+=.026*math.exp(-((abs(y)-w*.82)/.10)**2)*max(0,cz);v.append((x,y,z))
    for i in range(len(stations)-1):
        for j in range(N):f.append((i*N+j,i*N+(j+1)%N,(i+1)*N+(j+1)%N,(i+1)*N+j))
    f.extend([tuple(range(N-1,-1,-1)),tuple((len(stations)-1)*N+j for j in range(N))]);body=mesh('Unique '+kind+' pressed body',v,f,'car_slate')
    for x in (-wb/2,wb/2):
        bpy.ops.mesh.primitive_cylinder_add(vertices=96,radius=r+.055,depth=W*1.3,location=(x,0,r),rotation=(math.pi/2,0,0));boolean(body,bpy.context.object)
    # Remove the passenger cavity rather than leaving a painted solid slab
    # underneath the glazing. This reveals cushions, seat backs and console.
    cut=box('Passenger cavity tool',(((lf+lr)*L/2),0,(belt+.45+.38)/2),((lf-lr)*L-.12,W*.79,belt+.45-.38),'rubber',.05);boolean(body,cut)
    if style=='pickup':
        cut=box('Open pickup load bed',(-L*.32,0,belt+.3),(L*.28,W*.84,1.0),'rubber',.045);boolean(body,cut)
        box('Bed floor',(-L*.32,0,.57),(L*.28,W*.82,.035),'rubber',.012)
        for y in np.linspace(-W*.35,W*.35,12):rod('Bed pressed ribs',(-L*.46,y,.60),(-L*.18,y,.60),.012,'metal',8)
    # Rebuild the booleans into even quads/triangles before smooth shading.
    bpy.context.view_layer.objects.active=body
    modifier=body.modifiers.new('Continuous pressed skin','REMESH');modifier.mode='VOXEL';modifier.voxel_size=.014;modifier.use_smooth_shade=True;bpy.ops.object.modifier_apply(modifier=modifier.name)
    modifier=body.modifiers.new('Panel fairing','SMOOTH');modifier.factor=.65;modifier.iterations=12;bpy.ops.object.modifier_apply(modifier=modifier.name);decimate(body,23000)
    # Exact ray fitting avoids floating shut lines on compound curved side panels.
    bvh=BVHTree.FromPolygons([v.co for v in body.data.vertices],[p.vertices for p in body.data.polygons])
    def fit(x,z,s):
        p,n,_,_=bvh.ray_cast(Vector((x,s*W,z)),Vector((0,-s,0)))
        return p+n*.002 if p is not None else Vector((x,s*W*.498,z))
    for s in (-1,1):
        for x in (-wb/2,wb/2):
            wheel(x,s*(W/2-.105),r,.215 if W<1.9 else .245,spokes=5 if style in ('van','pickup') else 7)
            arc=[(x+(r+.065)*math.cos(a),s*(W*.495),r+(r+.065)*math.sin(a)) for a in np.linspace(-.20,math.pi+.20,45)]
            tube('Rolled wheel arch lip',arc,.013,'car_slate' if style in ('sedan','saloon','coupe') else 'rubber',8)
        doorxs=[lf*L-.08,(-.02 if style!='pickup' else -.10)*L,lr*L+.08]
        if style in ('coupe','pickup','van'):doorxs=[lf*L-.10,(rf-.22)*L]
        for x in doorxs:
            zs=np.linspace(z0+.06,belt-.025,20);tube('Door shut line',[fit(x,float(z),s) for z in zs],.0022,'rubber',6)
        for x in doorxs[1:]:
            p=fit(x+.15,belt-.12,s);box('Recessed handle pocket',p,(.16,.014,.040),'rubber',.017)
            box('Door pull',p+Vector((0,s*.013,.006)),(.12,.025,.018),'car_slate',.008)
        tube('Rocker seam',[fit(float(x),z0+.065,s) for x in np.linspace(-wb/2+r+.08,wb/2-r-.08,38)],.0025,'rubber',6)
        tube('Belt character crease',[fit(float(x),belt*.79,s) for x in np.linspace(-L*.42,L*.42,65)],.0035,'car_slate',6)
        cap=fit(-wb*.42,belt*.77,s)
        if s<0:ellipse('Fuel flap shut line',cap,(.07,0,0),(0,0,.065),.0021,'rubber',36,5)
    sill,_,_,_=bvh.ray_cast(Vector((lf*L+.008,W*.44,H+1)),Vector((0,0,-1)));cbelt=sill.z-.005 if sill is not None else belt*.94
    cabin(L,W,H,cbelt,rf*L,rr*L,lf*L,lr*L,style)
    # A formed scuttle joins the curved bonnet to the windscreen sill. A
    # freestanding rectangular sill left a conspicuous black construction gap.
    cv=[];cf=[]
    frontx=min(lf*L+.15,L*.46)
    for i in range(5):
        t=i/4;x=(lf*L-.025)*(1-t)+frontx*t
        for j in range(25):
            q=-1+j/12;y=q*W*(.468*(1-t)+.44*t);hit,_,_,_=bvh.ray_cast(Vector((frontx,q*W*.44,H+1)),Vector((0,0,-1)));frontz=hit.z+.006 if hit is not None else cbelt;z=(cbelt+.012)*(1-t)+frontz*t+.006*math.sin(math.pi*t);cv.append((x,y,z))
    for i in range(4):
        for j in range(24):k=i*25+j;cf.append((k,k+25,k+26,k+1))
    solidify(mesh('Formed scuttle panel',cv,cf,'car_slate'),.018)
    # Lamp housings, separate reflector bowls and subtly convex lenses.
    for end in (-1,1):
        x=end*(L/2-.008);z=belt*(.53 if end>0 else .78)
        for s in (-1,1):
            y=s*W*.275
            box('Lamp recessed bezel',(x,y,z),(.045,.38,.115),'rubber',.025,5)
            box('Optical reflector',(x+end*.016,y,z),(.024,.355,.095),'rail',.018,5)
            box('Prismatic lamp lens',(x+end*.028,y,z),(.014,.34,.085),'lamp' if end>0 else 'signal_red',.017,5)
            for q in (-.08,.04,.13):rod('Lens optical flute',(x+end*.037,y+q,z-.029),(x+end*.037,y+q,z+.029),.0013,'paint_white' if end>0 else 'signal_red',6)
        box('Number plate backing',(x+end*.021,0,z-.24),(.018,.49,.125),'rubber',.013)
        box('Generic number plate',(x+end*.033,0,z-.24),(.008,.46,.105),'paint_white',.006)
        text('Invented plate number','CB  214',(x+end*.038,0,z-.24),.059,'metal',(math.pi/2,0,end*math.pi/2))
        for yy in (-.185,.185):rod('Plate screw',(x+end*.035,yy,z-.201),(x+end*.04,yy,z-.201),.003,'rail',6)
        box('Lower bumper moulding',(end*(L*.485),0,z0+.12),(.15,W*.84,.16),'rubber',.05,4)
        if end>0:
            box('Recessed radiator intake',(x+.012,0,z-.015),(.016,W*.30,.12),'rubber',.022,5)
            for zz in (z-.055,z-.015,z+.025):box('Front grille blade',(x+.025,0,zz),(.018,W*.28,.010),'metal',.004)
    # Bonnet and tailgate seams, sill construction, underbody and suspension.
    for xx in (lf*L+.045,lr*L-.06):rod('Bonnet or hatch shut line',(xx,-W*.40,belt+.005),(xx,W*.40,belt+.005),.0025,'rubber',6)
    box('Underbody tray',(0,0,z0+.02),(wb+.4,W*.78,.065),'rubber',.025)
    for x in (-wb/2,wb/2):rod('Suspension crossmember',(x,-W*.36,r),(x,W*.36,r),.04,'metal',16)
    for y in (-W*.32,W*.32):rod('Chassis rail',(-L*.42,y,z0+.035),(L*.4,y,z0+.035),.025,'metal',12)
    if style in ('estate','suv','crossover','mpv'):
        for s in (-1,1):tube('Roof load rail',[(rr*L+.1,s*W*.34,H-.025),(rr*L+.20,s*W*.34,H+.025),(rf*L-.15,s*W*.34,H+.025),(rf*L-.08,s*W*.34,H-.025)],.018,'metal',10)
    return {'id':kind,'category':'vehicles','nominal_dimensions_m':[L,W,H],'wheelbase_m':wb,'ground_contacts_enu_m':[[x,s*(W/2-.105),0] for x in (-wb/2,wb/2) for s in (-1,1)],'replaces':['car'],'body_design':style,'paint_parameter':'car_slate.baseColorFactor','variation_parameters':{'DirtStrength':[0,1,.35],'WearStrength':[0,1,.2]}}

def truck():
    L,W,H,wb,r,*_=SPECS['box_truck']
    # Cab-over chassis and a constructed riveted cargo body, with roller door.
    cab=box('Pressed cab lower shell',(2.37,0,.83),(2.04,2.10,.85),'car_slate',.16,7)
    bpy.ops.mesh.primitive_cylinder_add(vertices=80,radius=r+.06,depth=W*1.3,location=(2.25,0,r),rotation=(math.pi/2,0,0));boolean(cab,bpy.context.object)
    cabin(2.1,2.10,2.42,1.22,2.88,1.52,3.33,1.41,'truck')
    for s in (-1,1):
        for x in (-1.70,2.25):wheel(x,s*.99,r,.26,5)
        box('Cargo side panel',(-.99,s*1.13,2.04),(4.48,.05,2.34),'car_slate',.022)
        for x in np.linspace(-3.20,1.20,13):
            rod('Cargo upright extrusion',(x,s*1.17,.9),(x,s*1.17,3.2),.018,'rail',8)
            for z in np.linspace(1,3.1,9):sphere('Panel rivet',(x,s*1.19,z),(.004,.003,.004),'rail',8,6)
        box('Cab step',(1.52,s*1.02,.35),(.43,.25,.12),'metal',.02)
        for z in (.88,3.20):box('Cargo edge rail',(-.99,s*1.14,z),(4.55,.07,.075),'rail',.015)
    box('Cargo roof',(-.99,0,3.25),(4.55,2.30,.08),'paint_white',.04)
    box('Cargo front bulkhead',(1.28,0,2.04),(.08,2.29,2.34),'car_slate',.025)
    box('Cargo floor',(-.99,0,.88),(4.55,2.30,.09),'metal',.025)
    for z in np.linspace(1.02,3.10,16):box('Roller shutter slat',(-3.28,0,z),(.04,2.11,.122),'paint_white',.009)
    for y in (-.73,.73):rod('Roller door locking bar',(-3.32,y,1.06),(-3.32,y,2.3),.012,'rail',12)
    box('Rear underride bar',(-3.36,0,.43),(.10,2.2,.12),'metal',.023)
    for x in (-3.42,3.43):
        for y in (-.78,.78):box('Truck lens',(x,y,.81),(.025,.25,.13),'lamp' if x>0 else 'signal_red',.03)
        box('Truck number plate',(x,0,.65),(.015,.46,.12),'paint_white',.008);text('Generic plate','CB  518',(x+.01*(1 if x>0 else -1),0,.65),.06,'metal',(math.pi/2,0,math.pi/2 if x>0 else -math.pi/2))
    for y in (-.68,.68):box('Ladder chassis',(0,y,.52),(6.5,.12,.18),'metal',.018)
    return {'id':'box_truck','category':'vehicles','nominal_dimensions_m':[L,W,H],'wheelbase_m':wb,'ground_contacts_enu_m':[[x,s*.99,0] for x in (-1.7,2.25) for s in (-1,1)],'replaces':['car'],'paint_parameter':'car_slate.baseColorFactor'}

def two_wheeler(kind):
    bike=kind=='bicycle_locked';scoot=kind=='scooter';r=.335 if bike else .22 if scoot else .315;wb=1.08 if bike else 1.30 if scoot else 1.44;w=.035 if bike else .095 if scoot else .13
    # Wheels parallel to XZ. Stand/rack supplies stability without floating tyres.
    for x in (-wb/2,wb/2):
        ellipse('Pneumatic tyre',(x,0,r),(r-w*.42,0,0),(0,0,r-w*.42),w*.42,'rubber',96,12)
        ellipse('Alloy wheel rim',(x,.001,r),(r-w,0,0),(0,0,r-w),.012 if bike else .026,'rail',72,8)
        rod('Wheel axle',(x,-w*.7,r),(x,w*.7,r),.025 if bike else .055,'metal',20)
        for i in range(32 if bike else 12):
            a=TAU*i/(32 if bike else 12);rod('Wheel spokes',(x,.0,r),(x+(r-w)*math.cos(a),0,r+(r-w)*math.sin(a)),.0016 if bike else .009,'rail',6)
        rod('Brake disc',(x,.032,r),(x,.038,r),r*.43,'rail',48)
        box('Brake caliper',(x+.08,.045,r+.07),(.07,.04,.075),'metal',.015)
    if bike:
        A=(-.08,0,.34);B=(-.30,0,.88);C=(.39,0,.84);D=(.48,0,.64);rear=(-wb/2,0,r);front=(wb/2,0,r)
        for a,b in [(A,B),(B,C),(C,D),(D,A),(A,rear),(B,rear)]:rod('Brazed frame tube',a,b,.014,'car_slate',16)
        for s in (-1,1):rod('Fork blade',(.43,s*.035,.72),(wb/2,s*.035,r),.012,'metal',14)
        rod('Seat post',B,(-.32,0,1.02),.012,'rail',16);sphere('Saddle',(-.33,0,1.02),(.13,.075,.025),'rubber',32,16)
        tube('Swept handlebar',[(.36,-.28,.98),(.44,-.17,1.02),(.44,.17,1.02),(.36,.28,.98)],.011,'rail',12)
        for s in (-1,1):rod('Handlebar grip',(.36,s*.28,.98),(.40,s*.18,1.0),.017,'rubber',16)
        ellipse('Chain ring',A,(.085,0,0),(0,0,.085),.007,'rail',48,6)
        tube('Chain loop',[(-wb/2,-.037,r+.035),(-.08,-.037,.425),(.005,-.037,.34),(-.08,-.037,.255),(-wb/2,-.037,r-.035)],.0035,'metal',6,True)
        for s in (-1,1):rod('Crank',(-.08,s*.045,.34),(-.08+s*.10,s*.055,.34-.09*s),.008,'rail',12);box('Pedal',(-.08+s*.1,s*.09,.34-.09*s),(.07,.08,.018),'rubber',.007)
        # Real inverted U rack and D lock through rear triangle.
        tube('Anchored bicycle rack',[(-.72,.28,.025),(-.72,.28,.65),(-.65,.28,.81),(.65,.28,.81),(.72,.28,.65),(.72,.28,.025)],.025,'metal',16)
        for x in (-.72,.72):box('Rack anchor foot',(x,.28,.015),(.15,.15,.03),'metal',.012)
        tube('D lock',[(-.35,-.04,.72),(-.47,-.04,.72),(-.50,.27,.72),(-.34,.32,.72),(-.35,-.04,.72)],.009,'rubber',12)
    else:
        for s in (-1,1):
            rod('Telescopic fork upper',(.48,s*.075,.90),(wb/2,s*.075,r+.10),.022,'rail',24)
            rod('Fork slider',(wb/2,s*.075,r),(wb/2-.04,s*.075,r+.29),.029,'metal',24)
            tube('Tubular chassis',[(-wb/2,s*.10,r),(-.18,s*.13,.42),(.30,s*.10,.46),(.48,s*.075,.90)],.024,'metal',16)
            rod('Rear spring damper',(-wb/2,s*.11,r),(-.40,s*.11,.65),.022,'rail',18)
        if scoot:
            sphere('Pressed leg shield',(.34,0,.64),(.09,.29,.36),'car_slate',48,28)
            box('Footboard',(0,0,.31),(.75,.43,.10),'rubber',.08,6)
            sphere('Engine cowling',(-.40,0,.49),(.40,.24,.24),'car_slate',48,24)
            for s in (-1,1):
                tube('Cowling shut line',[(-.40+.29*math.cos(a),s*(.175+.028*math.sin(a)),.49+.17*math.sin(a)) for a in np.linspace(0,TAU,64)],.0025,'rubber',6)
                for x in np.linspace(-.62,-.31,7):rod('Engine cover cooling slot',(float(x),s*.225,.45),(float(x)+.025,s*.225,.53),.005,'rubber',6)
            for y in np.linspace(-.16,.16,6):rod('Footboard grip rib',(-.28,float(y),.365),(.25,float(y),.365),.006,'rubber',8)
        else:
            sphere('Distinct sculpted fuel tank',(.02,0,.74),(.32,.22,.17),'car_slate',48,24)
            rod('Tank filler collar',(.08,0,.887),(.08,0,.904),.042,'rubber',40);rod('Fuel cap',(.08,0,.903),(.08,0,.912),.034,'rail',32)
            box('Engine block',(-.04,0,.45),(.34,.28,.28),'metal',.065,5)
            for z in np.linspace(.36,.56,9):box('Engine cooling fins',(-.04,0,z),(.35,.32,.009),'rail',.008)
            tube('Exhaust header',[(.17,-.13,.47),(.22,-.18,.25),(-.38,-.18,.22)],.022,'rail',20)
            rod('Exhaust silencer',(-.32,-.22,.25),(-.68,-.22,.29),.045,'metal',40)
            rod('Silencer outlet',(-.68,-.22,.29),(-.705,-.22,.293),.025,'rubber',32)
            rod('Rear sprocket',(-wb/2,-.12,r),(-wb/2,-.132,r),.093,'rail',48)
            tube('Final drive chain',[(-wb/2,-.137,r+.09),(-.12,-.137,.37),(-.08,-.137,.30),(-.12,-.137,.26),(-wb/2,-.137,r-.09)],.0045,'metal',8,True)
            for s in (-1,1):rod('Rider foot peg',(-.06,s*.14,.33),(-.06,s*.28,.33),.016,'rubber',16)
        # Pressed wheel fenders follow tyre arcs; the rolled hems attach to forks.
        for x in (-wb/2,wb/2):
            vv=[];ff=[]
            for i in range(37):
                a=-1.10+2.20*i/36
                for j in range(9):q=-1+2*j/8;rr=r+.035+.012*(1-q*q);vv.append((x+rr*math.sin(a),q*w*.70,r+rr*math.cos(a)))
            for i in range(36):
                for j in range(8):k=i*9+j;ff.append((k,k+9,k+10,k+1))
            solidify(mesh('Formed mudguard',vv,ff,'car_slate'),.004)
            for s in (-1,1):rod('Fender stay',(x,s*w*.68,r+.045),(x+.12,s*w*.68,r+r*.91),.007,'rail',10)
        sphere('Stitched saddle',(-.25,0,.79 if scoot else .84),(.34,.20,.068),'rubber',48,20)
        tube('Handlebar',[((.48),-.33,.99),(.45,-.13,1.02),(.45,.13,1.02),(.48,.33,.99)],.018,'rail',16)
        for s in (-1,1):
            rod('Grip',(.48,s*.22,.99),(.48,s*.34,.99),.024,'rubber',24)
            tube('Brake lever',[(.47,s*.23,1.01),(.55,s*.27,1.01),(.55,s*.34,1.0)],.007,'rail',12)
            tube('Control cable',spline([(.48,s*.23,.99),(.50,s*.14,.79),(.47,s*.08,.60),(wb/2,s*.075,r+.05)],5),.0035,'rubber',8)
            rod('Mirror stalk',(.45,s*.22,1.0),(.39,s*.36,1.21),.008,'metal',12);sphere('Rear view mirror',(.39,s*.36,1.21),(.018,.07,.045),'rail',24,14)
            tube('Rear suspension coil',[(-.49+.018*math.cos(k*TAU/10),s*.12+.018*math.sin(k*TAU/10),r+.04+k*.0032) for k in range(70)],.0035,'rail',6)
        rod('Headlight shell',(.47,0,.93),(.59,0,.93),.09,'metal',48);rod('Headlight lens',(.588,0,.93),(.601,0,.93),.083,'lamp',48)
        box('Tail lens',(-.66,0,.69),(.03,.14,.055),'signal_red',.015)
        box('Rear plate',(-.68,0,.57),(.015,.18,.12),'paint_white',.006);text('Generic plate','CB 82',(-.69,0,.57),.035,'metal',(math.pi/2,0,-math.pi/2))
        rod('Side stand',(-.17,-.11,.32),(-.22,-.31,.01),.013,'metal',14)
    return {'id':kind,'category':'vehicles','nominal_dimensions_m':[round(wb+2*r,3),.642 if bike else .86,1.045 if bike else 1.255],'ground_contacts_enu_m':[[-wb/2,0,0],[wb/2,0,0]],'replaces':[],'paint_parameter':'car_slate.baseColorFactor','notes':'Bicycle includes rack and a closed D lock.' if bike else 'Parked on deployed side stand.'}

# L2 cages retain the original two-wheel constructors and importer keys.
from refine_vehicles import SPECS,car

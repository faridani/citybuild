"""Four original transit constructions, with passenger spaces and roof equipment."""
from core import *
from vehicles import wheel,pane,pillar
def ids():return ['transit_city_bus','transit_articulated_trolleybus','transit_historic_streetcar','transit_cable_car']

def roof(name,x0,x1,W,z,mat='car_slate'):
    v=[];f=[];n=24
    for x in (x0,x0+.08,x1-.08,x1):
        for j in range(n+1):q=-1+2*j/n;v.append((x,q*W/2,z+.16*math.sqrt(max(0,1-q*q))-(.04 if x in (x0,x1) else 0)))
    for i in range(3):
        for j in range(n):k=i*(n+1)+j;f.append((k,k+n+1,k+n+2,k+1))
    solidify(mesh(name,v,f,mat),.045)

def seats(x0,x1,W,z,spacing=.79,wood=False):
    for x in np.arange(x0+.48,x1-.28,spacing):
        for s in (-1,1):
            for y in (W*.29,W*.40):
                box('Individual seat cushion',(float(x),s*y,z),(.39,.31,.10),'wood' if wood else 'awning',.035)
                back=box('Formed seat back',(float(x)-.19,s*y,z+.27),(.07,.31,.50),'wood' if wood else 'awning',.04);back.rotation_euler.y=-.08
            rod('Seat pedestal',(float(x),s*W*.35,z-.43),(float(x),s*W*.35,z-.03),.025,'metal',12)
    for s in (-1,1):rod('Overhead hand rail',(x0+.3,s*W*.31,z+1.45),(x1-.3,s*W*.31,z+1.45),.019,'rail',16)

def bus_section(x0,x1,W=2.5,front=True,back=True,axles=()):
    zfloor=.58;belt=1.28;roofz=3.0
    box('Floor pan',((x0+x1)/2,0,zfloor),(x1-x0,W-.13,.10),'rubber',.035)
    for s in (-1,1):
        side=box('Pressed lower body panel',((x0+x1)/2,s*(W/2-.05),.92),(x1-x0,.10,1.15),'car_slate',.055,5)
        for x in axles:
            bpy.ops.mesh.primitive_cylinder_add(vertices=64,radius=.53,depth=W*1.3,location=(x,0,.48),rotation=(math.pi/2,0,0));boolean(side,bpy.context.object)
            tube('Wheel arch extrusion',[(x+.55*math.cos(a),s*(W/2+.005),.48+.55*math.sin(a)) for a in np.linspace(0,math.pi,32)],.018,'rubber',10)
        count=max(3,round((x1-x0)/1.05));span=(x1-x0)/count
        for k in range(count):
            a=x0+k*span+.06;b=a+span-.12
            # The curbside front pair and centre pair are actual framed doors.
            door=s<0 and (k==count-1 or k==count//2)
            if door:
                cut=box('Passenger door aperture tool',((a+b)/2,s*W/2,.95),(b-a+.03,.40,.85),'rubber',.025);boolean(side,cut)
                for q in (0,1):
                    aa=a+q*(b-a)/2;bb=aa+(b-a)/2-.028
                    pane('Folding passenger door',[(aa,s*(W/2+.005),.70),(bb,s*(W/2+.005),.70),(bb,s*(W/2+.005),2.76),(aa,s*(W/2+.005),2.76)],0)
                    for xx in (aa,bb):pillar('Door vertical stile',(xx,s*(W/2+.018),.65),(xx,s*(W/2+.018),2.82),.035,.035,'rubber')
                box('Non-slip boarding step',((a+b)/2,s*(W/2-.13),.46),(b-a,.36,.055),'metal',.01)
            else:
                pane('Passenger window',[(a,s*W/2,belt+.07),(b,s*W/2,belt+.07),(b,s*(W/2-.045),2.76),(a,s*(W/2-.045),2.76)],.006)
                rod('Top ventilator rail',(a,s*(W/2+.009),2.46),(b,s*(W/2+.009),2.46),.009,'rubber',8)
            box('Window pillar',(a-.045,s*(W/2-.015),2.03),(.09,.07,1.57),'car_slate',.014)
            if k%2==0:rod('Interior grab pole',(a, s*W*.30,.65),(a,s*W*.30,2.70),.018,'rail',12)
            if not door:
                rod('Lower access panel shut line',(a,s*(W/2+.008),.57),(a,s*(W/2+.008),1.25),.002,'rubber',5)
                box('Access latch',(a+.14,s*(W/2+.016),1.08),(.065,.014,.025),'rail',.006)
        for z in (.45,1.26,2.83):box('Continuous body belt',((x0+x1)/2,s*(W/2+.018),z),(x1-x0,.04,.045),'metal' if z==.45 else 'paint_white',.012)
    roof('Cambered roof',x0-.025,x1+.025,W,roofz)
    # Roof plant, service panel seams and passenger compartment.
    box('Roof ventilation housing',((x0+x1)/2,0,3.22),(min(2.7,(x1-x0)*.4),1.64,.30),'paint_white',.12,6)
    for x in np.linspace((x0+x1)/2-.9,(x0+x1)/2+.9,16):box('Ventilator louvre',(float(x),0,3.37),(.018,1.20,.008),'metal',.003)
    seats(x0+.25,x1-.75,W,1.04)
    for end,exists in ((-1,back),(1,front)):
        if not exists:continue
        x=x1 if end>0 else x0
        box('Rounded end skirt',(x,0,.90),(.20,W-.05,1.10),'car_slate',.11,6)
        pane('Panoramic front screen' if end>0 else 'Rear window',[(x+end*.02,-W*.46,1.37),(x+end*.02,W*.46,1.37),(x-end*.16,W*.43,2.72),(x-end*.16,-W*.43,2.72)],.022)
        box('Destination display housing',(x-end*.08,0,2.86),(.12,1.55,.22),'rubber',.04)
        text('Generic destination','CITY LOOP' if end>0 else 'LOCAL',(x+end*.003,0,2.86),.13,'lamp',(math.pi/2,0,end*math.pi/2))
        for s in (-1,1):
            box('Transit headlamp bezel',(x+end*.12,s*.88,.87),(.025,.30,.20),'rubber',.035)
            for z in (.82,.93):box('Transit lamp lens',(x+end*.138,s*.88,z),(.012,.24,.075),'lamp' if end>0 else 'signal_red',.02)
            rod('Screen wiper',(x+end*.034,s*.70,1.43),(x-end*.05,s*.22,2.1),.009,'rubber',12)
            if end>0:
                tube('Mirror arm',[(x-.18,s*1.12,2.65),(x+.12,s*1.42,2.65),(x+.12,s*1.42,2.14)],.018,'metal',12)
                box('Transit mirror',(x+.10,s*1.42,2.22),(.08,.18,.30),'rubber',.04);box('Mirror face',(x+.145,s*1.42,2.22),(.009,.14,.25),'rail',.03)
        box('Impact bumper',(x+end*.12,0,.46),(.18,W+.03,.19),'rubber',.045)
        box('Transit number plate',(x+end*.215,0,.71),(.012,.46,.12),'paint_white',.008);text('Original plate','GP  612',(x+end*.223,0,.71),.061,'metal',(math.pi/2,0,end*math.pi/2))
    if front:
        box('Driver dashboard',(x1-.40,0,1.32),(.50,2.12,.20),'rubber',.07)
        ellipse('Driver steering wheel',(x1-.67,.67,1.40),(.12,0,.12),(0,.19,0),.018,'rubber',48,10)
    for x in axles:
        for s in (-1,1):wheel(x,s*(W/2-.11),.48,.28,8)
        rod('Heavy axle beam',(x,-.98,.48),(x,.98,.48),.10,'metal',20)

def trolley_poles(x,z=3.3):
    for s in (-1,1):
        y=s*.43;box('Trolley pole spring base',(x,y,z),(.58,.27,.15),'metal',.035)
        rod('Roof power pole',(x,y,z+.10),(x-3.7,y,5.15),.028,'metal',20)
        rod('Contact shoe',(x-3.76,y,5.15),(x-3.56,y,5.15),.04,'rail',16)
        tube('Retrieval rope',[(x-3.7,y,5.13),(x-3.0,y-.07,3.6),(x-3.5,y-.08,1.6)],.005,'rubber',6)
        for k in range(6):rod('Ceramic roof insulator',(x+.34+k*.035,y,z+.01),(x+.34+k*.035,y,z+.17),.05,'stone',12)

def bus(articulated=False):
    if articulated:
        bus_section(-1.65,9.1,front=True,back=False,axles=(.15,6.65));bus_section(-9.1,-2.35,front=False,back=True,axles=(-6.4,))
        for x in np.linspace(-2.34,-1.66,16):
            pts=[(x,-1.23,.58),(x,-1.26,2.83),(x,-1.13,3.05),(x,1.13,3.05),(x,1.26,2.83),(x,1.23,.58)]
            tube('Flexible accordion pleat',pts,.048,'rubber',8)
        rod('Articulation turntable',(-2,0,.49),(-2,0,.60),.88,'metal',64);trolley_poles(-4.5)
        name='transit_articulated_trolleybus';L=18.2;H=5.2;axles=(.15,6.65,-6.4)
    else:
        bus_section(-6,6,axles=(-2.25,3.75));name='transit_city_bus';L=12;H=3.5;axles=(-2.25,3.75)
    return {'id':name,'category':'transit','nominal_dimensions_m':[L,2.5,H],'ground_contacts_enu_m':[[x,s*1.14,0] for x in axles for s in (-1,1)],'replaces':[],'paint_parameter':'car_slate.baseColorFactor','notes':'Original plain livery. Fixed parked asset; no drivetrain or articulation rig.'}

def rail_wheels(centres,width=1.435):
    for bogie in centres:
        box('Bogie welded frame',(bogie,0,.38),(1.65,1.80,.20),'metal',.035)
        for dx in (-.55,.55):
            x=bogie+dx
            for s in (-1,1):
                rod('Steel rail wheel',(x,s*(width/2-.065),.30),(x,s*(width/2+.065),.30),.30,'rail',64)
                ellipse('Rail wheel flange',(x,s*(width/2-.052),.30),(.31,0,0),(0,0,.31),.012,'metal',64,8)
                box('Axle bearing box',(x,s*.91,.30),(.24,.16,.24),'metal',.035)
                for j in range(4):ellipse('Bogie spring',(x,s*.85,.53+j*.025),(.08,0,0),(0,.06,0),.008,'rail',20,6)
            rod('Rail axle',(x,-.80,.30),(x,.80,.30),.075,'metal',16)

def streetcar():
    L=14.8;W=2.5;rail_wheels((-4.1,4.1));box('Steel floor pan',(0,0,.72),(L-.3,W-.10,.14),'metal',.06)
    for s in (-1,1):
        box('Lower body side',(0,s*1.20,1.18),(L-1,.11,.85),'car_slate',.05)
        for x in np.linspace(-5.9,5.9,13):
            pane('Historic sash window',[(x-.39,s*1.24,1.62),(x+.39,s*1.24,1.62),(x+.39,s*1.21,2.77),(x-.39,s*1.21,2.77)],0)
            for z in (1.59,2.24,2.80):rod('Sash frame',(x-.43,s*1.25,z),(x+.43,s*1.25,z),.015,'paint_white',10)
            box('Historic mullion',(x+.445,s*1.23,2.2),(.075,.09,1.28),'paint_white',.012)
        for z in (1.52,2.88):box('Body waist beading',(0,s*1.25,z),(L-1,.045,.06),'paint_white',.014)
        for end in (-1,1):
            x=end*6.7
            for z in (.28,.45,.62):box('Vestibule step',(x,s*1.06,z),(.82,.48,.07),'metal',.015)
            for xx in (x-.42,x+.42):rod('Vestibule handrail',(xx,s*1.17,.8),(xx,s*1.17,2.5),.018,'rail',12)
    roof('Rounded heritage roof',-7.30,7.30,2.62,3.01,'roof');roof('Clerestory crown',-5.75,5.75,1.1,3.27,'roof')
    for s in (-1,1):
        for x in np.linspace(-5.2,5.2,16):box('Clerestory ventilation pane',(x,s*.53,3.22),(.48,.025,.14),'glass_warm',.01)
    seats(-6.1,6.1,W,1.10,wood=True)
    for end in (-1,1):
        x=end*7.23
        box('Rounded cab skirt',(x,0,1.15),(.22,2.28,.82),'car_slate',.10,6)
        for y in (-.69,0,.69):pane('Three part cab glazing',[(x+end*.015,y-.30,1.62),(x+end*.015,y+.30,1.62),(x-end*.11,y+.29,2.72),(x-end*.11,y-.29,2.72)],.015)
        rod('Headlamp housing',(x,0,1.3),(x+end*.15,0,1.3),.15,'metal',48);rod('Heritage headlamp lens',(x+end*.15,0,1.3),(x+end*.16,0,1.3),.133,'lamp',48)
        box('End impact beam',(x+end*.15,0,.67),(.20,2.4,.16),'metal',.05)
        text('Plain service board','LOCAL',(x+end*.018,0,2.89),.14,'paint_white',(math.pi/2,0,end*math.pi/2))
    trolley_poles(2.1,3.48)
    return {'id':'transit_historic_streetcar','category':'transit','nominal_dimensions_m':[14.8,2.5,5.2],'ground_contacts_enu_m':[[b+d,s*.7175,-.022] for b in (-4.1,4.1) for d in (-.55,.55) for s in (-1,1)],'replaces':[],'paint_parameter':'car_slate.baseColorFactor','notes':'Original double-ended heritage car; standard gauge 1.435 m. Flanges require rail-head datum adjustment at placement.'}

def cablecar():
    L=8.6;W=2.38;rail_wheels((-2.45,2.45),1.067)
    box('Timber deck',(0,0,.75),(8.35,2.30,.14),'wood',.025)
    for y in np.linspace(-1.08,1.08,19):rod('Deck plank seam',(-4.1,y,.825),(4.1,y,.825),.002,'rubber',4)
    # Enclosed saloon between two genuinely open passenger platforms.
    for s in (-1,1):
        box('Saloon lower panelling',(0,s*1.12,1.24),(3.5,.095,.83),'car_slate',.02)
        for x in (-1.35,-.45,.45,1.35):
            pane('Saloon sash',[(x-.39,s*1.17,1.71),(x+.39,s*1.17,1.71),(x+.39,s*1.17,2.79),(x-.39,s*1.17,2.79)],0)
            for xx in (x-.44,x+.44):box('Varnished sash stile',(xx,s*1.16,2.25),(.065,.08,1.22),'wood',.008)
            for z in (1.66,2.22,2.83):box('Sash cross rail',(x,s*1.17,z),(.85,.08,.055),'wood',.009)
        for end in (-1,1):
            for x in (end*2.1,end*3.8):
                rod('Turned platform roof post',(x,s*1.07,.86),(x,s*1.07,2.99),.038,'wood',24)
                for z in (1.0,2.65,2.85):rod('Post turned collar',(x,s*1.07,z-.035),(x,s*1.07,z+.035),.055,'wood',24)
            for y in np.linspace(s*.62,s*1.0,5):box('Open platform bench slat',(end*2.96,y,1.23),(1.98,.065,.055),'wood',.012)
            for z in (1.4,1.52,1.64):box('Bench back slat',(end*2.96,s*.57,z),(1.98,.045,.075),'wood',.012)
            for z in (.35,.55,.75):box('Running board step',(end*2.95,s*1.06,z),(2.0,.39,.06),'wood',.012)
    roof('Overhanging cable car roof',-4.48,4.48,2.62,3.02,'roof');roof('Ventilated lantern roof',-2.02,2.02,1.2,3.28,'roof')
    for end in (-1,1):
        x=end*4.0
        box('Platform end panel',(x,0,1.17),(.08,2.17,.67),'car_slate',.024)
        for y in np.linspace(-1,1,10):box('End timber tongue panel',(x+end*.048,y,1.17),(.018,.17,.50),'wood',.007)
        rod('Headlamp body',(x,0,1.5),(x+end*.16,0,1.5),.13,'metal',48);rod('Headlamp lens',(x+end*.16,0,1.5),(x+end*.17,0,1.5),.115,'lamp',48)
        rod('Brake lever',(end*3.6,.32,.84),(end*3.42,.32,1.89),.025,'metal',16);rod('Grip lever',(end*3.2,0,.85),(end*3.28,0,1.63),.032,'metal',16)
        box('Platform bumper',(x+end*.20,0,.58),(.23,2.2,.18),'wood',.045)
        text('Original route plate','HILLSIDE',(x+end*.012,0,2.9),.13,'paint_white',(math.pi/2,0,end*math.pi/2))
    return {'id':'transit_cable_car','category':'transit','nominal_dimensions_m':[9.0,2.62,3.48],'ground_contacts_enu_m':[[b+d,s*.5335,-.022] for b in (-2.45,2.45) for d in (-.55,.55) for s in (-1,1)],'replaces':[],'paint_parameter':'car_slate.baseColorFactor','notes':'Original narrow-gauge open-platform construction; 1.067 m gauge. Flanges extend below rail-head contact datum.'}
def build(asset):
    from refine_transit import build as refined
    return refined(asset)

"""Constructed street hardware, named slots and blank importer sign plates."""
from core import *
from vehicles import pane
SIGNALS=['signal_mast','signal_pole','pedestrian_signal','stop_sign','street_name_sign','bus_stop_sign']
FURNITURE=['parking_meter','pay_station','hydrant','litter_bin','bench','bike_rack','bus_shelter','bollard','tree_grate','tree_guard','utility_pole','street_lamp_cobra','street_lamp_three_globe','mailbox','news_rack','planter','fence','gate','fire_alarm_callbox','manhole','drain_cover','cone','barrier','cafe_table','cafe_chair','wheelie_bin']
def ids(category='furniture'):return SIGNALS if category=='signals' else FURNITURE
def lathe(name,profile,mat,n=48,centre=(0,0,0)):
    v=[];f=[];uv=[];cx,cy,cz=centre
    for i,(z,r) in enumerate(profile):
        for j in range(n):a=j*TAU/n;v.append((cx+r*math.cos(a),cy+r*math.sin(a),cz+z));uv.append((j/n,z))
    for i in range(len(profile)-1):
        for j in range(n):f.append((i*n+j,i*n+(j+1)%n,(i+1)*n+(j+1)%n,(i+1)*n+j))
    f.extend([tuple(range(n-1,-1,-1)),tuple((len(profile)-1)*n+j for j in range(n))]);return mesh(name,v,f,mat,uv=uv)
def bolts(z,r,count=4,c=(0,0),size=.012):
    for k in range(count):a=k*TAU/count+math.pi/4;x=c[0]+r*math.cos(a);y=c[1]+r*math.sin(a);rod('Anchor bolt',(x,y,z),(x,y,z+size),size,'rail',6)
def pole(h=3,r=.055,centre=(0,0),mat='metal'):
    x,y=centre;lathe('Anchored tapered pole',[(0,r*2.6),(.04,r*2.6),(.07,r*1.5),(.20,r),(h-.06,r*.70),(h,r*.68)],mat,32,(x,y,0));bolts(.045,r*1.9,4,centre)
    box('Pole access cover',(x,y-r-.002,.36),(.055,.012,.20),'metal',.009)
def hood(x,y,z,r=.105):
    v=[];f=[]
    for yy in (y,y-.16):
        for j in range(25):a=math.pi*j/24;v.append((x+r*math.cos(a),yy,z+r*math.sin(a)))
    for j in range(24):f.append((j,j+1,j+26,j+25))
    solidify(mesh('Visor folded sheet',v,f,'metal'),.003)
def signal_head(x,y,z,ped=False):
    box('Cast signal housing',(x,y,z),(.36,.23,.42 if ped else 1.04),'metal',.045,5)
    box('Signal backplate',(x,y+.08,z),(.51,.028,.58 if ped else 1.22),'rubber',.035,4)
    if ped:
        box('Pedestrian lens',(x,y-.122,z),(.29,.013,.31),'rubber',.022)
        # A walking figure built as luminous pictogram strokes, and a separate hand.
        rod('Walk head',(x-.065,y-.135,z+.105),(x-.065,y-.139,z+.105),.024,'lamp',20)
        for a,b in [((-.065,.07),(-.04,-.015)),((-.04,-.015),(-.11,-.12)),((-.04,-.015),(.035,-.1)),((-.05,.04),(.04,.055)),((-.05,.04),(-.12,.005))]:rod('Walk pictogram',(x+a[0],y-.138,z+a[1]),(x+b[0],y-.138,z+b[1]),.010,'lamp',10)
        box('Pushbutton casing',(x,y,1.11),(.14,.13,.22),'paint_yellow',.025)
        rod('Pushbutton',(x,y-.07,1.10),(x,y-.083,1.1),.039,'metal',32)
    else:
        for dz,mat in ((.31,'signal_red'),(0,'paint_yellow'),(-.31,'signal_green')):
            rod('Lens rubber gasket',(x,y-.12,z+dz),(x,y-.15,z+dz),.12,'rubber',40)
            sphere('Prismatic signal lens',(x,y-.15,z+dz),(.104,.018,.104),mat,40,20);hood(x,y-.15,z+dz,.121)
    for dz in (-.38,.38):rod('Signal mounting clamp',(x,y+.08,z+dz),(x,y+.25,z+dz),.023,'rail',12)
def sign_octagon(z=2.55):
    n=8;r=.38;v=[]
    for y in (-.035,.0):
        for k in range(n):a=math.pi/8+k*TAU/n;v.append((r*math.cos(a),y,z+r*math.sin(a)))
    f=[tuple(range(n-1,-1,-1)),tuple(range(n,2*n))]+[(i,(i+1)%n,(i+1)%n+n,i+n) for i in range(n)];bevel(mesh('Octagonal aluminium sign',v,f,'paint_white'),.006,2)
    pts=[(.35*math.cos(math.pi/8+k*TAU/8),-.042,z+.35*math.sin(math.pi/8+k*TAU/8)) for k in range(8)]
    mesh('Stop enamel field',pts,[tuple(range(8))],'signal_red',False);text('Regulatory STOP','STOP',(0,-.045,z),.20,'paint_white')
    for zz in (z-.25,z+.25):rod('Sign mounting bolt',(0,-.044,zz),(0,-.05,zz),.008,'rail',8)
def bench(x=0,y=0):
    for a in (-.78,.78):
        for side in (-1,1):tube('Cast bench leg',[(x+a,y+side*.24,.025),(x+a,y+side*.19,.43),(x+a,y+.22,.51)],.026,'metal',12)
        tube('Curved back support',[(x+a,y-.28,.45),(x+a,y+.22,.45),(x+a,y+.34,.89)],.023,'metal',12)
        tube('Arm rest',[(x+a,y-.19,.48),(x+a,y-.19,.68),(x+a,y+.28,.68)],.024,'metal',12)
    for q in range(6):
        yy=y-.25+q*.088;box('Rounded hardwood seat slat',(x,yy,.49),(1.90,.072,.045),'wood',.010)
        for a in (-.78,.78):rod('Slat bolt',(x+a,yy,.515),(x+a,yy,.519),.005,'rail',8)
    for z in (.64,.75,.86):box('Hardwood back slat',(x,y+.29+(z-.64)*.22,z),(1.90,.045,.084),'wood',.012)
def rack():
    pts=[(-.48,0,.035),(-.48,0,.65),(-.43,0,.80),(-.28,0,.88),(.28,0,.88),(.43,0,.80),(.48,0,.65),(.48,0,.035)];tube('Bent inverted U cycle rack',spline(pts,3),.025,'metal',16)
    for x in (-.48,.48):box('Bolted rack base',(x,0,.018),(.16,.16,.036),'metal',.018);bolts(.038,.06,4,(x,0),.007)
def build(asset):
    category='signals' if asset in SIGNALS else 'furniture';replaces=[];notes='Original constructed street hardware.'
    if asset=='signal_mast':
        pole(6.3,.10);tube('Swept mast arm',spline([(0,0,5.9),(.18,0,6.35),(.65,0,6.63),(2,0,6.60),(7.2,0,6.45)],5),.065,'metal',20)
        for x in (3.4,6.4):signal_head(x,-.12,5.82)
        signal_head(0,-.18,3.1);replaces=['signal']
    elif asset=='signal_pole':pole(3.65,.065);signal_head(0,-.16,2.91);replaces=['signal']
    elif asset=='pedestrian_signal':pole(2.9,.055);signal_head(0,-.13,2.50,True);replaces=['signal']
    elif asset=='stop_sign':
        pole(2.8,.033);sign_octagon();replaces=['stop_sign'];p=material('signal_red').node_tree.nodes.get('Principled BSDF');p.inputs['Base Color'].default_value=(.22,.009,.004,1);p.inputs['Roughness'].default_value=.78;p.inputs['Coat Weight'].default_value=0
    elif asset=='street_name_sign':
        pole(3.5,.045)
        for z,rot in ((3.1,False),(3.37,True)):
            o=box('Blank street name plate',(0,0,z),(1.20,.026,.22),'bike_green',.025)
            if rot:o.rotation_euler.z=math.pi/2
            for zz in (z-.092,z+.092):
                rod('Sign edge border',(-.55,-.017,zz),(.55,-.017,zz),.005,'paint_white',8) if not rot else rod('Sign edge border',(-.017,-.55,zz),(-.017,.55,zz),.005,'paint_white',8)
        notes='Two blank perpendicular plates. Importer supplies street-name text; usable area 1.05 x 0.15 m.'
    elif asset=='bus_stop_sign':
        pole(3.0,.037);box('Bus stop aluminium plate',(0,-.04,2.64),(.46,.025,.66),'paint_white',.035,4)
        box('Bus stop colour header',(0,-.057,2.82),(.42,.008,.22),'bike_green',.02)
        text('Generic bus legend','BUS',(0,-.064,2.82),.11,'paint_white')
        for z in (2.37,2.54):box('Blank route insert',(0,-.059,z),(.35,.008,.11),'glass_warm',.01)
        for z in (2.35,2.93):rod('Plate fastener',(0,-.062,z),(0,-.07,z),.006,'rail',8)
        replaces=['transit_sign'];notes='Generic bus-stop assembly. Blank route inserts are for importer text.'
    elif asset=='parking_meter':
        pole(1.12,.033);lathe('Meter cast neck',[(.97,.045),(1.08,.065),(1.18,.105),(1.35,.13),(1.49,.115),(1.56,.05)],'metal',64)
        box('Meter LCD',(0,-.124,1.38),(.15,.012,.08),'glass_warm',.014)
        box('Coin slot',(0,-.122,1.25),(.09,.012,.013),'rubber',.004)
        rod('Meter control',(0,-.14,1.17),(0,-.163,1.17),.032,'rail',32)
        text('Parking symbol','P',(0,-.112,1.49),.06,'paint_white')
    elif asset=='pay_station':
        box('Anchored paystation plinth',(0,0,.07),(.49,.34,.14),'metal',.035);bolts(.15,.16,4)
        box('Formed payment cabinet',(0,0,.89),(.43,.30,1.55),'metal',.055,6)
        box('Recessed display gasket',(0,-.155,1.26),(.31,.012,.34),'rubber',.018);box('Display glass',(0,-.165,1.28),(.28,.008,.29),'glass_warm',.012)
        text('Pay station P','P',(0,-.155,1.57),.13,'paint_white')
        for x in (-.08,0,.08):
            for z in (.92,.99,1.06):box('Payment keypad',(x,-.169,z),(.047,.015,.038),'rail',.007)
        for x in (-.11,.11):box('Receipt and card slot',(x,-.162,.78),(.14,.02,.018),'rubber',.006)
        box('Lock plate',(.15,-.159,.52),(.025,.018,.06),'rail',.008)
    elif asset=='hydrant':
        lathe('Hydrant cast barrel',[(0,.19),(.06,.19),(.09,.13),(.49,.13),(.52,.165),(.56,.165),(.59,.14),(.69,.13),(.74,.09),(.76,.025)],'paint_white',64);bolts(.06,.16,6)
        for s in (-1,1):rod('Hose outlet',(0,0,.46),(s*.22,0,.46),.085,'paint_white',32);rod('Hose cap',(s*.22,0,.46),(s*.25,0,.46),.095,'paint_white',12);rod('Cap wrench nut',(s*.25,0,.46),(s*.28,0,.46),.03,'metal',6)
        rod('Pumper outlet',(0,-.02,.40),(0,-.24,.40),.10,'paint_white',40);rod('Pumper cap',(0,-.24,.40),(0,-.27,.40),.11,'paint_white',16)
        rod('Operating nut',(0,0,.75),(0,0,.79),.032,'metal',6)
        for i in range(17):
            t=i/16;ellipse('Hose cap chain',(.24-.20*t,-.04-.09*math.sin(math.pi*t),.44-.13*math.sin(math.pi*t)),(.011,0,0),(0,.007,.009),.0022,'metal',12,5)
        replaces=['hydrant']
    elif asset=='litter_bin':
        lathe('Bin inner liner',[(.02,.24),(.08,.28),(.78,.28),(.81,.24)],'rubber',48)
        for i in range(32):a=i*TAU/32;rod('Bin steel slat',(.29*math.cos(a),.29*math.sin(a),.07),(.29*math.cos(a),.29*math.sin(a),.82),.013,'metal',8)
        for z in (.10,.72,.83):ellipse('Bin reinforcing hoop',(0,0,z),(.30,0,0),(0,.30,0),.018,'metal',48,8)
        lathe('Spun litter aperture hood',[(.81,.31),(.84,.32),(.92,.26),(.96,.16)],'metal',64);replaces=['bin']
    elif asset=='bench':bench();replaces=['bench']
    elif asset=='bike_rack':rack()
    elif asset=='bus_shelter':
        for x in (-1.7,1.7):
            for y in (-.6,.6):pole(2.3,.035,(x,y))
        for x in (-1.7,1.7):pane('Shelter side safety glass',[(x,-.57,.20),(x,.57,.20),(x,.57,2.15),(x,-.57,2.15)],0)
        for x in (-.85,.85):pane('Shelter rear glazing',[(x-.81,.60,.20),(x+.81,.60,.20),(x+.81,.60,2.15),(x-.81,.60,2.15)],0)
        v=[];f=[]
        for x in (-1.9,1.9):
            for i in range(17):q=-1+2*i/16;v.append((x,q*.85,2.32+.16*(1-q*q)))
        for i in range(16):f.append((i,i+1,i+18,i+17))
        solidify(mesh('Curved shelter canopy',v,f,'metal'),.035)
        for x in (-1.9,1.9):tube('Canopy frame',[(x,-.85+1.7*i/16,2.32+.16*(1-(-1+2*i/16)**2)) for i in range(17)],.027,'rail',12)
        bench(y=.12);box('Timetable frame',(-1.65,.0,1.40),(.035,.40,.65),'metal',.022);box('Blank timetable insert',(-1.625,0,1.40),(.008,.35,.59),'paint_white',.01);replaces=['shelter']
    elif asset=='bollard':
        lathe('Cast bollard',[(0,.14),(.04,.14),(.07,.09),(.70,.09),(.75,.11),(.80,.10),(.84,.06),(.85,.012)],'metal',64);bolts(.045,.115,4)
        for z in (.65,.69):ellipse('Reflective collar',(0,0,z),(.092,0,0),(0,.092,0),.012,'paint_white',48,8)
    elif asset=='tree_grate':
        # A genuine open lattice with a trunk aperture, rather than painted holes.
        for r in (.24,.35,.48,.61,.74):ellipse('Cast concentric grate',(0,0,.026),(r,0,0),(0,r,0),.012,'metal',64,6)
        for i in range(64):a=i*TAU/64;rod('Grate radial web',(.24*math.cos(a),.24*math.sin(a),.026),(.75*math.cos(a),.75*math.sin(a),.026),.009,'metal',6)
        for x in (-.77,.77):box('Grate frame',(x,0,.025),(.055,1.59,.05),'metal',.007)
        for y in (-.77,.77):box('Grate frame',(0,y,.025),(1.59,.055,.05),'metal',.007)
    elif asset=='tree_guard':
        for z in (.12,.57,1.17):ellipse('Guard ring',(0,0,z),(.42,0,0),(0,.42,0),.015,'metal',48,8)
        for i in range(16):a=i*TAU/16;rod('Tree guard upright',(.42*math.cos(a),.42*math.sin(a),0),(.42*math.cos(a),.42*math.sin(a),1.23),.011,'metal',10)
    elif asset=='utility_pole':
        pole(9,.15,mat='wood')
        for z in (7.9,8.50):
            box('Timber crossarm',(0,0,z),(2.2,.15,.17),'wood',.018)
            for x in (-.92,-.45,.45,.92):
                rod('Insulator pin',(x,0,z),(x,0,z+.36),.022,'rail',12)
                for zz in np.linspace(z+.15,z+.32,5):rod('Porcelain insulator skirt',(x,0,float(zz)),(x,0,float(zz)+.025),.060,'stone',20)
            for s in (-1,1):rod('Crossarm brace',(0,0,z-.55),(s*.77,0,z-.08),.016,'rail',12)
        lathe('Pole transformer',[(6.1,.26),(6.15,.29),(6.90,.29),(6.95,.31),(7.0,.28)],'metal',48,(0,.41,0))
        for x in (-.12,.12):rod('Transformer bushing',(x,.41,7.0),(x,.41,7.24),.045,'stone',20)
        for x in (-.9,0,.9):tube('Service drop',spline([(x,0,8.8),(x+1.1,.9,8.2),(x+2.9,2.4,7.75),(x+4.5,4,7.85)],8),.008,'rubber',8)
        rod('Ground conductor',(.16,0,.1),(.16,0,7.8),.003,'rail',8);replaces=['utility_pole']
    elif asset=='street_lamp_cobra':
        pole(7.1,.075);tube('Swept lamp bracket',spline([(0,0,6.85),(.28,0,7.36),(.80,0,7.52),(1.80,0,7.52)],7),.04,'metal',16)
        sphere('Cobra cast housing',(1.79,0,7.43),(.43,.20,.13),'metal',48,24);sphere('Cobra diffuser',(1.83,0,7.36),(.32,.15,.035),'lamp',40,20);box('Lamp service hatch',(1.50,0,7.37),(.15,.12,.025),'metal',.014);replaces=['street_light']
    elif asset=='street_lamp_three_globe':
        lathe('Fluted boulevard standard',[(0,.27),(.10,.27),(.17,.20),(.40,.15),(.55,.11),(3.9,.09),(4.03,.18),(4.16,.09)],'metal',64)
        for i in range(12):a=i*TAU/12;rod('Standard flute',(.11*math.cos(a),.11*math.sin(a),.59),(.09*math.cos(a),.09*math.sin(a),3.80),.008,'metal',8)
        for s in (-1,1):tube('Scroll arm',spline([(0,0,3.8),(s*.28,0,4.0),(s*.60,0,3.9),(s*.83,0,4.12)],7),.035,'metal',12)
        for x,z in ((0,4.45),(-.83,4.31),(.83,4.31)):
            lathe('Globe socket',[(z-.26,.07),(z-.20,.11),(z-.16,.13)],'metal',32,(x,0,0));sphere('Opal glass globe',(x,0,z),(.22,.22,.25),'lamp',40,24)
        replaces=['street_light']
    elif asset in ('mailbox','news_rack'):
        for x in (-.25,.25):
            for y in (-.17,.17):box('Cabinet leg',(x,y,.25),(.045,.045,.50),'metal',.01)
        box('Folded steel cabinet',(0,0,.79),(.65,.48,.65),'metal',.055,5)
        if asset=='mailbox':
            # Curved lid and inlet chute above a sealed mail compartment.
            v=[];f=[]
            for y in (-.24,.24):
                for i in range(33):a=i*math.pi/32;v.append((.325*math.cos(a),y,1.08+.22*math.sin(a)))
            for i in range(32):f.append((i,i+1,i+34,i+33))
            solidify(mesh('Rolled collection box lid',v,f,'metal'),.012)
            box('Posting slot',(0,-.25,1.10),(.44,.016,.055),'rubber',.014);box('Lift inlet handle',(0,-.28,1.18),(.22,.07,.025),'rail',.009)
            text('Generic mail label','MAIL',(0,-.25,.90),.07,'paint_white')
        else:
            box('News display door',(0,-.247,.83),(.55,.015,.49),'rubber',.023);box('Display glazing',(0,-.26,.85),(.47,.008,.38),'glass',.01)
            for i in range(8):box('Plain folded papers',(0,-.10,.55+i*.015),(.45,.24,.012),'paint_white',.002)
            text('Generic news label','NEWS',(0,-.25,1.08),.07,'paint_white')
        box('Service door seam',(0,-.244,.65),(.51,.008,.31),'metal',.012);box('Key escutcheon',(.23,-.261,.72),(.024,.014,.048),'rail',.006)
    elif asset=='planter':
        lathe('Cast planter bowl',[(0,.39),(.06,.42),(.53,.53),(.59,.56),(.64,.56),(.65,.49),(.58,.48),(.12,.34)],'stone',96)
        rod('Soil surface',(0,0,.55),(0,0,.565),.48,'earth',64)
        for i in range(16):a=i*TAU/16;rod('Planter cast rib',(.42*math.cos(a),.42*math.sin(a),.12),(.52*math.cos(a),.52*math.sin(a),.54),.008,'stone',8)
    elif asset in ('fence','gate'):
        for x in (-1.05,1.05):
            lathe('Fence post',[(0,.06),(1.30,.06),(1.34,.085),(1.4,.045)],'metal',32,(x,0,0));sphere('Cast post finial',(x,0,1.43),(.066,.066,.075),'metal',24,12)
        for z in (.18,1.12):box('Fence horizontal rail',(0,0,z),(2.08,.042,.055),'metal',.009)
        for x in np.linspace(-.94,.94,17):
            rod('Forged fence picket',(float(x),0,.08),(float(x),0,1.28),.012,'metal',10)
            lathe('Picket spear',[(1.26,.022),(1.32,.023),(1.39,.003)],'metal',12,(float(x),0,0))
        if asset=='gate':
            rod('Gate diagonal',(-.95,0,.20),(.95,0,1.10),.018,'metal',12)
            for z in (.3,1.05):rod('Hinge barrel',(-1.03,0,z),(-1.03,0,z+.13),.026,'rail',20)
            box('Gate latch',(.94,-.04,.90),(.17,.08,.045),'metal',.009)
    elif asset=='fire_alarm_callbox':
        pole(1.0,.047);box('Cast alarm cabinet',(0,0,1.25),(.31,.22,.46),'transit_red',.04,5)
        roof=box('Peaked weather hood',(0,0,1.51),(.36,.28,.10),'transit_red',.025);roof.rotation_euler.y=.06
        box('Inset alarm face',(0,-.117,1.25),(.23,.015,.30),'paint_white',.02);text('Alarm legend','FIRE',(0,-.129,1.32),.065,'transit_red')
        box('Pull handle recess',(0,-.133,1.18),(.14,.018,.10),'rubber',.015);rod('Alarm pull handle',(-.045,-.16,1.19),(.045,-.16,1.19),.012,'rail',16)
    elif asset=='manhole':
        lathe('Manhole cover casting',[(0,.34),(.018,.34),(.028,.315)],'metal',96)
        for y in np.arange(-.28,.29,.045):
            for x in np.arange(-.28,.29,.045):
                if x*x+y*y<.29**2:box('Cover anti-slip stud',(float(x),float(y),.031),(.022,.013,.007),'metal',.003)
        for y in (-.21,.21):box('Lifting keyhole',(0,y,.029),(.055,.015,.002),'rubber',.004)
        text('Generic cover legend','WATER',(0,0,.032),.047,'rail',(0,0,0))
    elif asset=='drain_cover':
        for x in (-.32,.32):box('Drain frame',(x,0,.025),(.045,.70,.05),'metal',.008)
        for y in (-.32,.32):box('Drain frame',(0,y,.025),(.68,.045,.05),'metal',.008)
        for y in np.linspace(-.28,.28,13):box('Open drain bar',(0,float(y),.026),(.61,.022,.045),'metal',.006)
        for x in (-.18,.18):box('Drain cross web',(x,0,.016),(.022,.61,.025),'metal',.004)
    elif asset=='cone':
        box('Recycled rubber cone base',(0,0,.022),(.39,.39,.044),'rubber',.045,5)
        lathe('Flexible traffic cone',[(.04,.145),(.08,.145),(.46,.045),(.55,.025),(.57,.025),(.57,.015),(.49,.020)],'transit_red',96)
        lathe('Reflective cone band',[(.30,.089),(.41,.060)],'paint_white',96)
    elif asset=='barrier':
        for x in (-.72,.72):
            for s in (-1,1):rod('Barrier folding leg',(x,s*.38,.022),(x,0,1.0),.027,'metal',16)
        for z in (.55,.90):
            box('Barricade reflective board',(0,0,z),(1.85,.055,.20),'paint_white',.017)
            for x in np.arange(-.78,.8,.27):
                mesh('Diagonal hazard paint',[(x-.07,-.029,z-.09),(x+.05,-.029,z-.09),(x+.18,-.029,z+.09),(x+.06,-.029,z+.09)],[(0,1,2,3)],'transit_red',False)
    elif asset=='cafe_table':
        lathe('Cafe table rim',[(.72,.40),(.75,.42),(.77,.42),(.78,.40)],'metal',96)
        rod('Table pedestal',(0,0,.05),(0,0,.73),.045,'metal',32)
        for i in range(4):a=i*TAU/4;tube('Swept pedestal foot',[(0,0,.18),(.18*math.cos(a),.18*math.sin(a),.05),(.36*math.cos(a),.36*math.sin(a),.015)],.025,'metal',16)
        for y in np.arange(-.32,.33,.06):rod('Table top slot',(-math.sqrt(.37**2-y*y),y,.781),(math.sqrt(.37**2-y*y),y,.781),.004,'rubber',6)
    elif asset=='cafe_chair':
        for x in (-.19,.19):
            tube('Bent chair rear leg',[(x,.23,.015),(x,.16,.46),(x,.23,.85)],.014,'metal',16)
            tube('Bent chair front leg',[(x,-.22,.015),(x,-.16,.46),(x,.16,.46)],.014,'metal',16)
        for y in np.linspace(-.18,.18,6):box('Chair seat slat',(0,float(y),.46),(.43,.047,.02),'wood',.007)
        for z in (.62,.71,.80):box('Chair back slat',(0,.21,z),(.43,.024,.065),'wood',.011)
    elif asset=='wheelie_bin':
        # Open-mouthed moulded bin shell, separately hinged domed lid and axle.
        v=[];f=[]
        for z,w,d in ((.10,.42,.44),(.91,.53,.56),(.94,.55,.58)):
            for x,y in ((-w/2,-d/2),(w/2,-d/2),(w/2,d/2),(-w/2,d/2)):v.append((x,y,z))
        for i in range(2):
            for j in range(4):f.append((i*4+j,i*4+(j+1)%4,(i+1)*4+(j+1)%4,(i+1)*4+j))
        f.append((3,2,1,0));ob=mesh('Tapered moulded bin shell',v,f,'bike_green');solidify(ob,.012);bevel(ob,.025,4)
        box('Domed hinged lid',(0,0,.96),(.57,.61,.065),'bike_green',.045,5)
        tube('Bin push handle',[(-.21,.32,.85),(-.21,.35,.98),(.21,.35,.98),(.21,.32,.85)],.017,'rubber',14)
        rod('Steel bin axle',(-.29,.20,.10),(.29,.20,.10),.013,'rail',16)
        for s in (-1,1):rod('Bin wheel',(s*.25,.20,.10),(s*.30,.20,.10),.10,'rubber',48);rod('Wheel hub',(s*.301,.20,.10),(s*.307,.20,.10),.025,'rail',24)
        for x in (-.19,.19):box('Bin foot',(x,-.19,.045),(.07,.07,.09),'bike_green',.012)
    else:raise ValueError(asset)
    return {'id':asset,'category':category,'replaces':replaces,'ground_contacts_enu_m':[[0,0,0]],'notes':notes,'variation_parameters':{'surface_wear':'manufactured seams and edge radii; material roughness from shared palette'}}

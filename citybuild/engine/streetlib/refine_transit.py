"""L2 hero transit: open-front cable car and postwar streamlined rail car."""
from core import *
from refine_vehicles import cage,curved_patch,glass_panel,compact_parts

def varnish():
    p=material('wood').node_tree.nodes.get('Principled BSDF');p.inputs['Roughness'].default_value=.29;p.inputs['Coat Weight'].default_value=.72;p.inputs['Coat Roughness'].default_value=.15
    p=material('roof').node_tree.nodes.get('Principled BSDF');p.inputs['Base Color'].default_value=(.045,.055,.051,1);p.inputs['Roughness'].default_value=.39
    p=material('trim').node_tree.nodes.get('Principled BSDF');p.inputs['Base Color'].default_value=(.66,.60,.43,1);p.inputs['Roughness'].default_value=.29;p.inputs['Coat Weight'].default_value=.40

def roof(name,x0,x1,W,z):
    # Hand-built cambered roof control grid, with rolled eaves and rounded ends.
    xs=[x0,x0+.055,x0+.22,(x0+x1)/2,x1-.22,x1-.055,x1];qs=[-1,-.98,-.87,-.6,0,.6,.87,.98,1];v=[];f=[]
    for i,x in enumerate(xs):
        for q in qs:v.append((x,q*W/2,z+.16*(1-q*q)-(.045 if i in (0,6) else 0)))
    for i in range(6):
        for j in range(8):k=i*9+j;f.append((k,k+9,k+10,k+1))
    from refine_vehicles import subdiv
    o=mesh(name,v,f,'roof');subdiv(o,2);solidify(o,.045)

def trucks(centres,gauge):
    from transit import rail_wheels
    rail_wheels(centres,gauge)
    for x in centres:
        for s in (-1,1):
            # Bowed leaf springs, axle journal hardware and brake rigging.
            for k in range(5):
                tube('Stacked truck leaf spring',[(x+t,s*.84,.43+k*.017+.11*(1-(t/.57)**2)) for t in np.linspace(-.57,.57,20)],.012,'metal',6)
            rod('Brake pull rod',(x-.69,s*.76,.31),(x+.69,s*.76,.31),.014,'rail',8)
            for d in (-.55,.55):
                for dz in (-.065,.065):
                    rod('Journal keeper bolt',(x+d,s*.995,.30+dz),(x+d,s*1.014,.30+dz),.014,'rail',6)

def panel_frame(name,x0,x1,y,z0,z1):
    box(name+' field',((x0+x1)/2,y,(z0+z1)/2),(x1-x0,.038,z1-z0),'car_slate',.014)
    for x in (x0,x1):box('Varnished upright beading',(x,y*1.012,(z0+z1)/2),(.038,.035,z1-z0+.015),'wood',.008)
    for z in (z0,z1):box('Varnished horizontal beading',((x0+x1)/2,y*1.012,z),(x1-x0,.035,.035),'wood',.008)
    for z in (z0+.055,z1-.055):box('Inset ivory pinstripe',((x0+x1)/2,y*1.022,z),(x1-x0-.11,.008,.008),'trim',.002)

def bell(p):
    x,y,z=p;profile=[(.025,.12),(.042,.115),(.060,.085),(.08,.02),(.11,-.015),(.115,-.028),(.10,-.036),(.071,-.004),(.05,.075),(.025,.09)];v=[];f=[];n=40
    for r,h in profile:
        for j in range(n):a=j*TAU/n;v.append((x+r*math.cos(a),y+r*math.sin(a),z+h))
    for k in range(len(profile)-1):
        for j in range(n):f.append((k*n+j,k*n+(j+1)%n,(k+1)*n+(j+1)%n,(k+1)*n+j))
    mesh('Cast bronze cable car bell',v,f,'rail');rod('Bell mount',(x,y,z+.11),(x,y,z+.21),.018,'metal',12);rod('Bell clapper',(x,y,z+.06),(x,y,z-.025),.009,'metal',12)
    tube('Bell pull cord',[(x+.05,y,z+.11),(x+.11,y,z-.3),(x+.10,y,z-.95)],.004,'wood',6)

def cablecar():
    varnish();trucks((-2.35,2.35),1.067);L=8.4;W=2.38
    box('Underframe longitudinal bearer',(0,0,.57),(7.9,1.45,.18),'metal',.035)
    for x in np.arange(-3.7,3.8,.66):box('Deck cross bearer',(float(x),0,.65),(.10,2.27,.12),'wood',.015)
    for j,y in enumerate(np.linspace(-1.095,1.095,22)):box('Individual deck board',(0,float(y),.77),(8.05,.096,.10),'wood',.008)
    # Continuous running boards both sides, with iron brackets and ribbed tread.
    for s in (-1,1):
        for z,w in ((.40,.27),(.59,.22)):
            for yy in (s*(1.12+w*.25),s*(1.12+w*.72)):
                box('Full length running board',(0,yy,z),(7.95,w*.45,.065),'wood',.012)
            for x in (-3.5,-2.1,-.7,.7,2.1,3.5):tube('Running board iron bracket',[(x,s*.95,.68),(x,s*1.29,z-.05),(x,s*1.34,z-.05)],.022,'metal',10)
        # Enclosed rear saloon ends just behind the open section.
        for i in range(5):
            a=-3.70+i*.70;b=a+.64
            panel_frame('Recessed saloon lower panel',a,b,s*1.115,.88,1.52)
            glass_panel('Saloon sliding sash',[(a+.025,s*1.14,1.61),(b-.025,s*1.14,1.61),(b-.025,s*1.115,2.61),(a+.025,s*1.115,2.61)],s*.006)
            for xx in (a-.025,b+.025):box('Saloon varnished window post',(xx,s*1.13,2.10),(.075,.10,1.20),'wood',.013)
            for z in (1.56,2.18,2.66):box('Saloon sash cross member',((a+b)/2,s*1.14,z),(.72,.06,.045),'wood',.008)
            box('Brass sash lift',((a+b)/2,s*1.15,1.67),(.10,.025,.014),'rail',.005)
        for z in (.85,1.54,2.73):box('Cabin painted belt',(-1.95,s*1.14,z),(3.72,.07,.055),'trim',.012)
        # Outward-facing benches in the open forward half, with scalloped ends.
        for x in (.27,1.85,3.45):
            rod('Turned open-section roof post',(x,s*1.07,.82),(x,s*1.07,2.82),.033,'wood',24)
            for z in (.91,2.46,2.70):rod('Turned post collar',(x,s*1.07,z-.027),(x,s*1.07,z+.027),.047,'wood',20)
            rod('Polished grab pole',(x+.055,s*1.10,.89),(x+.055,s*1.10,2.61),.017,'rail',16)
            tube('Bench iron leg',[(x,s*.62,.82),(x,s*.65,1.17),(x,s*.99,1.17)],.022,'metal',10)
        for y in np.linspace(.63,1.00,5):box('Outward bench seat slat',(1.84,s*float(y),1.21),(3.23,.065,.045),'wood',.012)
        for z in (1.37,1.49,1.61):box('Outward bench back slat',(1.84,s*.60,z),(3.23,.055,.080),'wood',.014)
        for x in (.22,3.47):tube('Bench curved armrest',[(x,s*.58,1.43),(x,s*.80,1.49),(x,s*1.02,1.39)],.023,'wood',12)
        # Cabin interior longitudinal bench visible through sash and doorway.
        for yy in (.77,.87,.97):box('Saloon bench seat',(-2.0,s*yy,1.16),(3.22,.08,.055),'wood',.01)
        for z in (1.32,1.45,1.58):box('Saloon bench back',(-2.0,s*1.06,z),(3.22,.06,.08),'wood',.01)
        rod('Saloon overhead rail',(-3.56,s*.75,2.51),(-.37,s*.75,2.51),.018,'rail',12)
    # Enclosed cabin front and rear have real door leaves and flanking glazing.
    for x in (-3.80,-.17):
        for s in (-1,1):
            box('Cabin end lower panel',(x,s*.77,1.18),(.07,.62,.70),'car_slate',.018)
            glass_panel('Cabin end light',[(x,s*.47,1.60),(x,s*1.06,1.60),(x,s*1.06,2.59),(x,s*.47,2.59)],.008)
            for y in (s*.44,s*1.095):box('Cabin end stile',(x,y,1.76),(.10,.07,1.90),'wood',.012)
        # Narrow centred glazed door; opening is not filled by an opaque wall.
        box('Saloon door bottom',(x,0,1.20),(.065,.77,.72),'car_slate',.015)
        glass_panel('Saloon door glass',[(x,-.35,1.60),(x,.35,1.60),(x,.35,2.58),(x,-.35,2.58)],.006)
        for y in (-.39,.39):box('Door jamb',(x,y,1.73),(.08,.045,1.85),'wood',.009)
        for z in (1.56,2.63):box('Door cross rail',(x,0,z),(.08,.80,.045),'wood',.009)
        rod('Door pull',(x+.055,.29,1.32),(x+.055,.29,1.53),.012,'rail',12)
    roof('Cambered overhanging roof',-4.18,4.18,2.64,2.83)
    for s in (-1,1):
        box('Eave ivory fascia',(0,s*1.26,2.83),(8.18,.065,.12),'trim',.025)
        box('Route board wood backing',(1.30,s*1.303,2.84),(3.65,.028,.17),'wood',.025)
        text('Original route board','HILL & HARBOR',(1.30,s*1.324,2.84),.125,'trim',(math.pi/2,0,0 if s<0 else math.pi))
    # Raised glazed clerestory runs the length of the cabin and open benches.
    for s in (-1,1):
        box('Lantern sill',(-.05,s*.57,3.02),(6.84,.07,.075),'wood',.016)
        for x in np.arange(-3.2,3.25,.55):
            glass_panel('Clerestory light',[(x-.23,s*.565,3.05),(x+.23,s*.565,3.05),(x+.23,s*.54,3.25),(x-.23,s*.54,3.25)],.002)
            box('Clerestory mullion',(float(x)+.265,s*.56,3.15),(.045,.065,.27),'wood',.008)
    roof('Clerestory cap',-3.57,3.48,1.28,3.27)
    # Curved front apron with planked inset, visible operator controls behind.
    for j,y in enumerate(np.linspace(-1.04,1.04,16)):
        x=3.88-.13*(y/1.04)**2;box('Curved apron tongue board',(x,float(y),1.15),(.055,.127,.63),'car_slate',.016)
    for z in (.84,1.49):tube('Apron varnished cap',[(3.91-.13*(y/1.08)**2,y,z) for y in np.linspace(-1.08,1.08,40)],.033,'wood',12)
    for end in (-1,1):
        x=end*4.01;box('Layered timber buffer',(x,0,.60),(.18,2.16,.17),'wood',.040)
        rod('End headlamp housing',(x,0,1.39),(x+end*.10,0,1.39),.115,'metal',40);rod('Headlamp lens',(x+end*.10,0,1.39),(x+end*.112,0,1.39),.10,'lamp',40)
    for x,y,h,lean in ((3.08,0,1.24,-.20),(3.42,.31,1.39,.13)):
        box('Control fulcrum',(x,y,.90),(.16,.18,.18),'metal',.025)
        rod('Grip or brake lever',(x,y,.88),(x+lean,y,.88+h),.022,'metal',16);rod('Wood control handle',(x+lean,y-.11,.88+h),(x+lean,y+.11,.88+h),.026,'wood',16)
        ellipse('Control quadrant',(x,y,.90),(.26,0,0),(0,0,.26),.018,'metal',32,8)
    bell((3.14,.35,2.57))
    return {'id':'transit_cable_car','category':'transit','nominal_dimensions_m':[8.4,2.64,3.43],'ground_contacts_enu_m':[[b+d,s*.5335,-.022] for b in (-2.35,2.35) for d in (-.55,.55) for s in (-1,1)],'replaces':[],'paint_parameter':'car_slate.baseColorFactor','notes':'L2 original open-front cable car with enclosed rear saloon, continuous running boards, outward seats, grip/brake/bell and clerestory; 1.067 m gauge. Raise lowest flange to rail-head datum.'}

def single_pole(x=1.5,z=3.18):
    box('Single trolley swivel base',(x,0,z),(.52,.37,.12),'metal',.04)
    rod('Pole azimuth bearing',(x,0,z+.05),(x,0,z+.18),.13,'metal',24)
    for s in (-1,1):
        rod('Pole spring barrel',(x-.35,s*.12,z+.22),(x+.28,s*.12,z+.22),.055,'metal',20)
        for k in range(14):ellipse('Spring coil',(x-.33+k*.04,s*.12,z+.22),(0,.061,0),(0,0,.061),.006,'rail',16,5)
    rod('Single tapered trolley pole',(x,0,z+.24),(x-4.3,0,5.12),.033,'metal',20,r2=.018)
    rod('Trolley pole shoe',(x-4.40,0,5.12),(x-4.19,0,5.12),.036,'rail',16)
    tube('Trolley retrieval rope',[(x-4.3,0,5.13),(-5.4,.02,3.5),(-6.9,.02,2.05)],.004,'rubber',6)

def streetcar():
    varnish();L=14.8;W=2.5;trucks((-4.1,4.1),1.435)
    box('Streetcar underframe',(0,0,.64),(13.75,1.82,.16),'metal',.06)
    # A rounded streamlined lower hull: tucked sill, bulbous ends and shoulder.
    def hull(p):
        x,y,z=p;t=(z-.62)/.90;y*=.91+.09*math.sin(t*math.pi*.8);x-=math.copysign(.35*(abs(y)/1.25)**3*max(0,(abs(x)-5.5)/1.9),x);return (x,y,z)
    lower=cage('Streamlined drawn steel lower hull',(0,0,1.07),(14.68,2.5,.90),'car_slate',.30,3,hull)
    for x in (.28,5.43):
        cut=box('Streetcar doorway tool',(x,-1.19,1.19),(.94,.46,1.11),'rubber',.045);boolean(lower,cut)
    # Side upper panelling and rounded rectangular windows with substantial piers.
    for s in (-1,1):
        cage('Upper side belt',(0,s*1.18,1.57),(12.82,.08,.16),'trim',.04,2)
        cage('Upper window header',(0,s*1.14,2.67),(12.90,.12,.24),'trim',.06,2)
        for j in range(12):
            x=-5.9+j*1.03
            if s<0 and j in (6,11):
                for k in (0,1):
                    xx=x-.43+k*.44;glass_panel('Streamliner folding door',[(xx,s*1.23,.83),(xx+.40,s*1.23,.83),(xx+.40,s*1.15,2.51),(xx,s*1.15,2.51)],.004)
                    for dx in (0,.40):rod('Door leaf stile',(xx+dx,s*1.24,.83),(xx+dx,s*1.16,2.53),.021,'trim',10)
                box('Door threshold',(x,s*1.20,.73),(.95,.25,.075),'metal',.015)
            else:
                glass_panel('Rounded passenger sash',[(x-.43,s*1.235,1.69),(x+.43,s*1.235,1.69),(x+.43,s*1.16,2.52),(x-.43,s*1.16,2.52)],.008)
                rod('Sash ventilator division',(x-.41,s*1.217,2.25),(x+.41,s*1.217,2.25),.010,'trim',8)
            cage('Streamliner window pier',(x+.49,s*1.18,2.08),(.12,.12,1.19),'trim',.04,2)
        for z in (.91,1.48):tube('Continuous bright belt',[(x,s*(1.245 if z>1 else 1.20),z) for x in np.linspace(-6.55,6.55,50)],.012,'rail',8)
        # Rear ventilation slats and clean two-tone separation.
        for z in np.linspace(.95,1.38,7):box('Rear motor ventilation',(-5.8,s*1.242,float(z)),(1.12,.015,.015),'metal',.004)
    # Arched sheet roof with a swept forehead, not a bevelled rectangular cap.
    v=[];f=[];xs=np.linspace(-1,1,49);qs=np.linspace(-1,1,33)
    for t in xs:
        for q in qs:
            x=t*(7.28-.40*q*q-.25*(1-q*q)*abs(t)**12);z=2.66+.48*math.sqrt(max(0,1-q*q))-.12*max(0,(abs(t)-.90)/.10)**2;v.append((x,q*1.255,z))
    for i in range(48):
        for j in range(32):k=i*33+j;f.append((k,k+33,k+34,k+1))
    solidify(mesh('Continuous arched streamliner roof',v,f,'trim'),.045)
    from transit import seats
    seats(-6.0,5.5,W,1.12,.80)
    for end in (-1,1):
        # Three curved front/rear panels wrap the rounded end; no box vestibule.
        for j in range(2):
            a=-1.14+j*1.14;b=a+1.11
            def p(y,z):return (end*(7.24-.48*(abs(y)/1.25)**2-.10*(z-1.6)),y,z)
            glass_panel('Wraparound cab screen',[p(a,1.70),p(b,1.70),p(b,2.50),p(a,2.50)],.023)
            tube('Cab windshield divider',[p(a-.014,1.65),p(a-.014,2.55)],.025,'trim',12)
        for z in (1.61,2.60):tube('Curved cab header',[(end*(7.25-.48*(abs(y)/1.25)**2-.10*(z-1.6)),y,z) for y in np.linspace(-1.17,1.17,40)],.046,'trim',12)
        rod('Central sealed headlight',(end*7.32,0,1.26),(end*7.39,0,1.26),.13,'metal',40);rod('Central headlight lens',(end*7.39,0,1.26),(end*7.405,0,1.26),.112,'lamp' if end>0 else 'signal_red',40)
        tube('Wraparound resilient bumper',[(end*(7.35-.33*(abs(y)/1.2)**2),y,.76) for y in np.linspace(-1.16,1.16,40)],.055,'rubber',12)
        cage('Destination blind housing',(end*7.17,0,2.70),(.13,1.12,.19),'rubber',.055,2)
        text('Original destination','HARBOR  07',(end*7.242,0,2.70),.11,'trim',(math.pi/2,0,end*math.pi/2))
        for y in (-.6,.6):rod('Cab wiper',(end*7.16,y,1.76),(end*7.10,y+.13,2.17),.008,'rubber',10)
    for x in (-3.8,-1.8,.2,2.2,4.2):cage('Roof ventilator',(x,0,3.20),(.55,.42,.12),'roof',.07,2)
    single_pole()
    return {'id':'transit_historic_streetcar','category':'transit','nominal_dimensions_m':[14.8,2.5,5.2],'ground_contacts_enu_m':[[b+d,s*.7175,-.022] for b in (-4.1,4.1) for d in (-.55,.55) for s in (-1,1)],'replaces':[],'paint_parameter':'car_slate.baseColorFactor','notes':'L2 original postwar streamlined steel streetcar, single spring-base trolley pole, wraparound cab and original two-tone livery; standard gauge 1.435 m.'}

def bicycle_rack(x):
    # Empty fold-down carrier with two wheel channels and sprung holding arms.
    for y in (-.49,.49):
        tube('Front bicycle rack channel',[(x,y-.07,.57),(x+.53,y-.07,.57),(x+.53,y+.07,.57),(x,y+.07,.57)],.018,'metal',10,True)
        for dy in (-.055,.055):rod('Wheel channel tread',(x,y+dy,.57),(x+.52,y+dy,.57),.013,'rail',8)
        tube('Bicycle retaining arm',[(x+.08,y,.58),(x+.40,y,.92),(x+.45,y,.94)],.018,'metal',10)
    rod('Rack hinge cross tube',(x,-.78,.55),(x,.78,.55),.027,'metal',12)
    tube('Rack release handle',[(x+.25,-.20,.59),(x+.25,-.20,.78),(x+.25,.20,.78),(x+.25,.20,.59)],.013,'metal',10)

def refine_bus(articulated=False):
    from transit import bus
    meta=bus(articulated);x=9.1 if articulated else 6.;bicycle_rack(x+.25)
    # Bold waist and lower accent make glazing/door proportions legible.
    sections=[(-9.1,-2.35),(-1.65,9.1)] if articulated else [(-6.,6.)]
    for x0,x1 in sections:
        for s in (-1,1):
            for z in (.68,1.18):box('Original two-tone bus waist',((x0+x1)/2,s*1.258,z),(x1-x0-.20,.016,.065),'trim',.012)
    if articulated:
        for s in (-1,1):
            for k in range(17):ellipse('Trolley base recoil spring',(-4.72+k*.033,s*.43,3.49),(0,.065,0),(0,0,.065),.007,'rail',16,6)
            rod('Trolley azimuth pivot',(-4.5,s*.43,3.35),(-4.5,s*.43,3.53),.105,'metal',20)
    meta['notes']='L2 original transit livery, independent door leaves, wheel arches, mirrors, folding bicycle rack, roof equipment and sprung trolley bases. Static parked assembly.'
    return meta

def build(asset):
    return cablecar() if asset.endswith('cable_car') else streetcar() if asset.endswith('streetcar') else refine_bus(asset.endswith('trolleybus'))

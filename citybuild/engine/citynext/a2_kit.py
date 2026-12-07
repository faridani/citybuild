"""Original measured facade joinery in metres; shared GLBs with three explicit LODs.
Local X runs along a facade, Y goes INTO the building, Z is up. Front is -Y.
No external artwork or survey facade claims. Material roles are remapped per instance.
"""
import math
import numpy as np
from shapely.geometry import box,Polygon
from common import *
from mesh import Mesh,PALETTE

STYLES=['italianate','stick','queen_anne','edwardian','marina','mediterranean',
 'sunset_spanish','sunset_french','sunset_tudor','sunset_streamline','sunset_stucco',
 'sunset_mission','sunset_art_deco','sunset_bay','midcentury','infill',
 'masonry_tower','curtain_tower','glass_tower']
# Muted linear-light pigments. Three independent tones, not one pastel tint.
SCHEMES=[('sage_ivory_oxblood',[.29,.35,.28],[.67,.62,.49],[.19,.065,.046]),
 ('slate_bone_forest',[.21,.29,.32],[.69,.65,.55],[.055,.12,.105]),
 ('ochre_cream_olive',[.48,.34,.18],[.73,.65,.49],[.16,.20,.13]),
 ('clay_linen_umber',[.43,.25,.19],[.68,.60,.46],[.13,.095,.066]),
 ('fog_pearl_charcoal',[.42,.45,.43],[.76,.73,.65],[.075,.10,.105]),
 ('eucalyptus_bone_burgundy',[.36,.43,.35],[.74,.69,.56],[.22,.08,.07]),
 ('cream_taupe_indigo',[.63,.56,.42],[.38,.34,.27],[.07,.13,.19]),
 ('dusty_rose_ivory_olive',[.45,.31,.29],[.72,.67,.55],[.15,.18,.11]),
 ('ochre_sand_teal',[.55,.43,.27],[.75,.65,.48],[.09,.21,.21]),
 ('blue_grey_white_rust',[.29,.36,.40],[.78,.74,.65],[.28,.13,.07]),
 ('mushroom_linen_green',[.42,.38,.31],[.68,.64,.54],[.075,.17,.12]),
 ('chalk_stone_copper',[.68,.65,.55],[.45,.43,.37],[.26,.16,.095])]
ROLE={'body':([.42,.42,.36],.92),'trim':([.72,.68,.56],.87),'accent':([.13,.18,.16],.82),
 'recess':([.028,.035,.033],.98),'glass':([.105,.16,.18],.22),'curtain':([.42,.36,.27],.97),
 'stone':([.40,.38,.32],.91),'metal':([.095,.115,.11],.7),'roof':([.13,.15,.15],.94),'tile':([.34,.16,.095],.94)}
PALETTE.update(ROLE)
PALETTE['shingle']=ROLE['body']
ROLE.update({'lobby_glass':([.36,.43,.42],.16),'interior':([.47,.40,.29],.92),'interior_light':([.8,.68,.44],.45),'spandrel':([.20,.25,.25],.72)})
PALETTE.update(ROLE)

def block(m,x0,x1,y0,y1,z0,z1,mat='trim'):
    if min(x1-x0,y1-y0,z1-z0)>1e-5:
        # Back is embedded in the facade; omitting it never exposes a hole.
        for a,b in [((x0,y0),(x1,y0)),((x1,y0),(x1,y1)),((x0,y1),(x0,y0))]:m.wall(a,b,z0,z1,mat)
        m.quad([(x0,y0,z1),(x1,y0,z1),(x1,y1,z1),(x0,y1,z1)],mat)
def face(m,x0,x1,z0,z1,y,mat):
    m.quad([(x0,y,z0),(x1,y,z0),(x1,y,z1),(x0,y,z1)],mat,[(0,0),(x1-x0,0),(x1-x0,z1-z0),(0,z1-z0)])

def moulding(m,profile,mat='trim'):
    # Continuous extruded profile. The adjoining run owns each end; the wall
    # contains its back. No hidden end faces between repeated facade modules.
    for (y,z),(yy,zz) in zip(profile,profile[1:]):
        m.quad([(-1.2,y,z),(1.2,y,z),(1.2,yy,zz),(-1.2,yy,zz)],mat)
def arch(m,cx,cz,rx,rz,y0,y1,thick,mat='trim',segments=12):
    for k in range(segments):
        a=k*math.pi/segments;b=(k+1)*math.pi/segments
        p=[(cx+rx*math.cos(a),cz+rz*math.sin(a)),(cx+rx*math.cos(b),cz+rz*math.sin(b)),(cx+(rx+thick)*math.cos(b),cz+(rz+thick)*math.sin(b)),(cx+(rx+thick)*math.cos(a),cz+(rz+thick)*math.sin(a))]
        m.quad([(x,y0,z) for x,z in p[::-1]],mat)
        m.quad([(p[0][0],y0,p[0][1]),(p[1][0],y0,p[1][1]),(p[1][0],y1,p[1][1]),(p[0][0],y1,p[0][1])],mat)
def joinery(m,x0,x1,z0,z1,y=0,lod=0,arched=False,hood=False):
    # Deep reveal, separate inset double-hung sash and projecting sill.
    face(m,x0,x1,z0,z1,y+.18,'glass')
    if arched and lod==0:
        center=(x0+x1)/2;rx=(x1-x0)/2;cz=z1-.38
        for k in range(8):
            aa=k*math.pi/8;bb=(k+1)*math.pi/8;xa=center+rx*math.cos(aa);xb=center+rx*math.cos(bb);za=cz+.4*math.sin(aa);zb=cz+.4*math.sin(bb)
            m.quad([(xb,y,zb),(xa,y,za),(xa,y,z1+.03),(xb,y,z1+.03)],'body')
    # One casing ring, not overlapping solid boxes: front plus four reveal walls.
    for xa,xb,za,zb in [(x0-.075,x0,z0-.07,z1+.08),(x1,x1+.075,z0-.07,z1+.08),(x0,x1,z1,z1+.08),(x0,x1,z0-.07,z0)]:face(m,xa,xb,za,zb,y-.09,'trim')
    for a,b in [((x0,z0),(x1,z0)),((x1,z0),(x1,z1)),((x1,z1),(x0,z1)),((x0,z1),(x0,z0))]:m.quad([(a[0],y-.09,a[1]),(b[0],y-.09,b[1]),(b[0],y+.20,b[1]),(a[0],y+.20,a[1])],'trim')
    block(m,x0-.12,x1+.12,y-.23,y+.22,z0-.12,z0-.035)
    if lod<2:
        face(m,x0+.025,x1-.025,(z0+z1)/2-.025,(z0+z1)/2+.025,y+.08,'accent')
        for x in [x0+.027,x1-.055]:face(m,x,x+.028,z0,z1,y+.08,'accent')
    if lod==0:
        face(m,x0+.06,x0+(x1-x0)*.23,z0+.05,z1-.06,y+.185,'curtain')
        if arched:arch(m,(x0+x1)/2,z1-.38,(x1-x0)/2,.40,y-.12,y+.08,.075,segments=8)
        if hood:
            block(m,x0-.15,x1+.15,y-.23,y+.10,z1+.10,z1+.19)
            for x in [x0-.06,x1-.08]:block(m,x,x+.14,y-.17,y+.02,z1-.16,z1+.10,'accent')

def panel(m,style,lod,variant='window'):
    if variant=='window' and style in ['curtain_tower','glass_tower']:
        # Continuous glazing, without an opaque punched-window wall in front.
        # Mid-century: expressed mullions and deep opaque spandrels. Recent:
        # full-height glass with narrow recessed pressure plates.
        curtain=style=='curtain_tower';face(m,-1.2,1.2,0,3.2,.055,'glass')
        width=.040 if curtain else .018;depth=.075 if curtain else .025
        # A shared mullion at the left edge; the next module owns the right.
        for x in [-1.2]:
            face(m,x,x+width,0,3.2,-depth,'metal');m.quad([(x,-depth,0),(x,.055,0),(x,.055,3.2),(x,-depth,3.2)],'metal')
        if curtain:face(m,-1.16,1.20,0,.70,.025,'spandrel')
        # Floor slab edge and projecting pressure plate cast a real shadow.
        block(m,-1.2,1.2,-.045,.09,.67 if curtain else .06,.73 if curtain else .10,'metal')
        if lod==0:
            m.quad([(-1.2,-depth,3.2),(-1.2,.055,3.2),(1.2,.055,3.2),(1.2,-depth,3.2)],'metal')
        return
    historic=style in STYLES[:4];sunset=style.startswith('sunset');arched=style in ['marina','mediterranean','sunset_spanish','sunset_mission','sunset_french']
    wide=sunset or style in ['midcentury','infill','curtain_tower','glass_tower'];x0,x1=(-.86,.86) if wide else (-.48,.48);z0,z1=(.78,2.48) if wide else (.72,2.63)
    if variant=='entry':x0,x1=-.53,.53;z0,z1=.04,2.73
    if variant=='garage':x0,x1=-1.04,1.04;z0,z1=.02,2.38
    # Wall built around openings. Recess depth is genuine geometry.
    for xa,xb,za,zb in [(-1.2,x0-.07,0,3.2),(x1+.07,1.2,0,3.2),(x0-.07,x1+.07,0,max(.001,z0-.07)),(x0-.07,x1+.07,z1+.07,3.2)]:face(m,xa,xb,za,zb,0,'body')
    if variant=='garage':
        face(m,x0,x1,z0,z1,.13,'accent')
        for x in [x0-.10,x1]:block(m,x,x+.10,-.10,.22,z0,z1,'trim')
        if lod<2:
            for z in np.linspace(.04,2.35,5):block(m,x0,x1,-.025,.14,z,z+.045,'trim')
            for x in [-.55,0,.55]:block(m,x-.018,x+.018,-.015,.14,.04,2.38,'trim')
        block(m,x0-.1,x1+.1,-.1,.22,z1,z1+.12);return
    if variant=='entry':
        face(m,x0,x1,.04,2.16,.16,'accent');face(m,x0,x1,2.2,z1,.18,'glass')
        for x in [x0-.07,x1]:block(m,x,x+.07,-.13,.22,.02,z1+.08)
        block(m,x0,x1,-.09,.22,2.14,2.22);block(m,x0-.12,x1+.12,-.17,.22,z1,z1+.12)
        if lod<2:
            for x in [-.42,.055]:
                for z in [.25,1.12]:block(m,x,x+.36,.07,.15,z,z+.69,'trim');face(m,x+.035,x+.325,z+.045,z+.645,.065,'accent')
            m.bar([.38,-.015,1.0],[.38,-.015,1.18],.025,'metal',6)
        return
    if style in ['curtain_tower','glass_tower']:
        face(m,-1.12,1.12,.12,3.05,.05,'glass');block(m,-1.2,-1.14,-.08,.15,0,3.2,'metal');block(m,-1.14,1.2,-.06,.15,.0,.07,'metal')
        block(m,-1.14,1.2,-.04,.15,2.46,2.53,'metal');return
    joinery(m,x0,x1,z0,z1,0,lod,arched,historic or style=='masonry_tower')
    if lod==0 and style in ['stick','sunset_tudor']:
        block(m,-1.19,-1.1,-.07,.03,0,3.2,'accent');block(m,1.1,1.19,-.07,.03,0,3.2,'accent')
        block(m,-1.2,1.2,-.07,.03,2.95,3.06,'accent')
    if lod==0 and style in ['marina','mediterranean','sunset_spanish','sunset_french']:
        for x in np.linspace(x0,x1,5):face(m,x-.011,x+.011,z0-.15,z0+.35,-.31,'metal')
        block(m,x0,x1,-.33,-.29,z0+.33,z0+.37,'metal')
    if lod==0 and style=='sunset_art_deco':
        for x in [-1.07,-.96,.96,1.07]:block(m,x-.025,x+.025,-.08,.03,.5,2.95,'accent')
    if lod==0 and style=='sunset_streamline':
        for z in [2.67,2.8,2.93]:block(m,-1.2,1.2,-.13,.03,z,z+.055,'trim')

def transform_into(dst,src,mat=None,matrix=None):
    for key,parts in src.parts.items():
        a=np.concatenate(parts).copy()
        if matrix is not None:
            # buffer glTF -> ENU -> transformed ENU -> glTF
            p=a[:,:3][:,[0,2,1]]*np.array([1,-1,1]);n=a[:,3:6][:,[0,2,1]]*np.array([1,-1,1]);p=p@matrix[:3,:3].T+matrix[:3,3];n=n@np.linalg.inv(matrix[:3,:3]);n/=np.linalg.norm(n,axis=1)[:,None];a[:,:3]=p[:,[0,2,1]]*np.array([1,1,-1]);a[:,3:6]=n[:,[0,2,1]]*np.array([1,1,-1])
        dst.parts[mat or key].append(a)

def make_part(style,part,lod):
    if style in ['service','roof']:
        from a3_parts import make
        return make(style,part,lod)
    m=Mesh(style+'-'+part);old=style in STYLES[:4];spanish=style in ['marina','mediterranean','sunset_spanish','sunset_mission'];gabled=style in ['queen_anne','stick','sunset_french','sunset_tudor']
    if part in ['lobby_entry','lobby_retail']:
        m=make_part(style,'lobby',lod);m.parts['lobby_glass']=m.parts.pop('glass')
        # Real shallow room behind glazing: warm stone returns, ceiling coffers,
        # display plinths / reception, and articulated entrance hardware.
        face(m,-1.2,1.2,.02,3.14,2.7,'interior')
        for x,sign in [(-1.2,1),(1.2,-1)]:m.quad([(x,.22,0),(x,2.7,0),(x,2.7,3.14),(x,.22,3.14)][::sign],'stone')
        m.quad([(-1.2,.22,.015),(1.2,.22,.015),(1.2,2.7,.015),(-1.2,2.7,.015)],'stone')
        m.quad([(-1.2,.22,3.14),(-1.2,2.7,3.14),(1.2,2.7,3.14),(1.2,.22,3.14)],'interior')
        face(m,-1.18,1.18,2.45,2.53,.14,'metal');face(m,.55,1.16,.06,.12,.40,'metal')
        for x in [.58,1.14]:block(m,x-.02,x+.02,.36,.45,.05,2.45,'metal')
        for x in [.63,1.08]:m.bar([x,.33,.92],[x,.33,1.34],.015,'metal',6 if lod==0 else 4)
        if lod<2:
            m.prism(box(-.82,1.5,.32,2.05),.02,.65 if part=='lobby_retail' else .95,'stone',top='wood')
            for x in [-.68,-.1]:m.prism(box(x-.12,1.6,x+.12,1.92),.65,.84,'interior')
            m.quad([(-.75,.65,3.12),(-.75,2.2,3.12),(.3,2.2,3.12),(.3,.65,3.12)],'interior_light')
            for x in [-1.1,.42]:m.bar([x,-1.02,2.91],[x,.10,3.18],.018,'metal',4)
        if part=='lobby_retail':
            block(m,-1.16,.44,-.04,.24,.02,.30,'stone')
            face(m,-1.12,.40,2.61,2.80,.10,'accent')
        return m
    if part in ['window','entry','garage']:panel(m,style,lod,part)
    elif part=='tunnel_entry':
        # Open stair well behind an arched street portal: the landing and
        # upstairs door are actually 7.8 m behind the facade, not painted on it.
        for x0,x1 in [(-1.2,-.69),(.69,1.2)]:face(m,x0,x1,0,3.2,0,'body')
        face(m,-.69,.69,2.84,3.2,0,'body');arch(m,0,2.25,.61,.48,-.10,.22,.10,'trim',12 if lod==0 else 6)
        for x in [-.70,.61]:block(m,x,x+.09,-.10,.22,0,2.26,'trim')
        for k in range(12):
            a=k*math.pi/12;b=(k+1)*math.pi/12;xa=.61*math.cos(a);xb=.61*math.cos(b);za=2.25+.48*math.sin(a);zb=2.25+.48*math.sin(b);m.quad([(xb,0,zb),(xa,0,za),(xa,0,2.84),(xb,0,2.84)],'body')
        count=23 if lod==0 else 12 if lod==1 else 6;landing_after=12 if lod==0 else count//2;run=6.9/count;station=0.;segments=[]
        for k in range(count):
            if k==landing_after:segments.append((station,station+.9,k*3.2/count));station+=.9
            segments.append((station,station+run,(k+1)*3.2/count));station+=run
        for a,b,z in segments:
            # Closed stair sides; omit hidden underside and buried backs.
            m.quad([(-.60,a,z),(.60,a,z),(.60,b,z),(-.60,b,z)],'stone')
            m.quad([(-.60,a,max(0,z-3.2/count)),(.60,a,max(0,z-3.2/count)),(.60,a,z),(-.60,a,z)],'stone')
            for side in [-1,1]:
                x=side*.61;m.quad([(x,a,0),(x,b,0),(x,b,z+.85),(x,a,z+.85)][::side],'body')
                m.bar([x,a,z+.88],[x,b,z+.88],.022,'metal',6 if lod==0 else 4)
                if lod==0 and int(a/run)%4==0:m.bar([x,a,z],[x,a,z+.88],.016,'metal',4)
        face(m,-.61,.61,3.2,5.62,7.82,'accent');face(m,-.61,.61,5.64,6.02,7.84,'glass')
        for x in [-.68,.61]:block(m,x,x+.07,7.66,7.9,3.2,6.1,'trim')
        for z in [3.45,4.45,5.59,6.02]:block(m,-.61,.61,7.66,7.9,z,z+.06,'trim')
        m.bar([.44,7.60,4.2],[.44,7.60,4.4],.025,'metal',6)
    elif part=='secondary_window' and style=='masonry_tower':
        # Plain stone shaft joinery: deep punched reveal, jamb casings, sash.
        # Decorated hoods remain on the podium's primary window modules.
        x0,x1,z0,z1=-.48,.48,.72,2.63
        for xa,xb,za,zb in [(-1.2,x0,0,3.2),(x1,1.2,0,3.2),(x0,x1,0,z0),(x0,x1,z1,3.2)]:face(m,xa,xb,za,zb,0,'body')
        face(m,x0,x1,z0,z1,.20,'glass')
        for a,b in [((x0,z0),(x1,z0)),((x1,z0),(x1,z1)),((x1,z1),(x0,z1)),((x0,z1),(x0,z0))]:m.quad([(a[0],0,a[1]),(b[0],0,b[1]),(b[0],.20,b[1]),(a[0],.20,a[1])],'stone')
        if lod<2:
            for x in [x0-.06,x1]:face(m,x,x+.06,z0-.04,z1+.04,-.045,'trim')
            face(m,x0,x1,1.66,1.70,.10,'metal')
    elif part=='secondary_window':
        if style in ['glass_tower','curtain_tower']:
            # Rear curtain wall still has physical mullion depth and a slab line;
            # the street wall owns the additional pressure plate and spandrel face.
            face(m,-1.2,1.2,0,3.2,.055,'glass');face(m,-1.2,-1.16,0,3.2,-.055,'metal')
            m.quad([(-1.16,-.055,0),(-1.16,.055,0),(-1.16,.055,3.2),(-1.16,-.055,3.2)],'metal')
            face(m,-1.16,1.2,0,.67 if style=='curtain_tower' else .08,.02,'spandrel')
        else:
            x0,x1,z0,z1=-.48,.48,.72,2.63
            for xa,xb,za,zb in [(-1.2,x0-.06,0,3.2),(x1+.06,1.2,0,3.2),(x0-.06,x1+.06,0,z0-.06),(x0-.06,x1+.06,z1+.06,3.2)]:face(m,xa,xb,za,zb,0,'body')
            face(m,x0,x1,z0,z1,.20,'glass')
            for xa,xb,za,zb in [(x0-.06,x0,z0-.06,z1+.06),(x1,x1+.06,z0-.06,z1+.06),(x0,x1,z0-.06,z0),(x0,x1,z1,z1+.06)]:face(m,xa,xb,za,zb,-.04,'trim')
            for a,b in [((x0,z0),(x1,z0)),((x1,z0),(x1,z1)),((x1,z1),(x0,z1)),((x0,z1),(x0,z0))]:m.quad([(a[0],-.04,a[1]),(b[0],-.04,b[1]),(b[0],.20,b[1]),(a[0],.20,a[1])],'trim')
            face(m,x0,x1,1.66,1.70,.10,'accent');face(m,x0-.08,x1+.08,z0-.10,z0-.06,-.12,'trim')
    elif part=='lobby':
        face(m,-1.20,.55,0,3.2,.20,'glass');face(m,.50,1.20,0,3.2,.45,'glass')
        # Both jamb returns meet the two different glazing depths. The first
        # also closes the repeated module seam against the preceding door.
        for x in [-1.165,.515]:
            face(m,x-.035,x+.035,0,3.2,-.06,'metal')
            m.quad([(x-.035,-.06,0),(x-.035,-.06,3.2),(x-.035,.45,3.2),(x-.035,.45,0)],'metal')
            m.quad([(x+.035,-.06,0),(x+.035,.45,0),(x+.035,.45,3.2),(x+.035,-.06,3.2)],'metal')
        face(m,-1.2,1.2,3.08,3.2,-.10,'stone');face(m,-1.2,1.2,2.85,2.98,-1.1,'metal')
        m.quad([(-1.2,-1.1,2.98),(1.2,-1.1,2.98),(1.2,.25,2.98),(-1.2,.25,2.98)],'metal');m.quad([(-1.2,.25,2.85),(1.2,.25,2.85),(1.2,-1.1,2.85),(-1.2,-1.1,2.85)],'metal')
        if style=='masonry_tower':
            for x0,x1 in [(-1.2,-.93)]:
                for z in np.arange(.02,3.2,.53):face(m,x0,x1,z,min(3.2,z+.50),-.22,'stone')
                m.quad([(x1,-.22,0),(x1,.5,0),(x1,.5,3.2),(x1,-.22,3.2)],'stone')
    elif part=='bay':
        if style in ['italianate','edwardian','queen_anne','sunset_bay']:pts=[(-1.2,0),(-.85,-.62),(.85,-.62),(1.2,0)]
        elif style in ['marina','sunset_streamline']:pts=[(-1.2,0),(-1.05,-.35),(-.6,-.6),(.6,-.6),(1.05,-.35),(1.2,0)]
        else:pts=[(-1.2,0),(-1.2,-.48),(1.2,-.48),(1.2,0)]
        m.prism(Polygon(pts),0,.73,'body');m.prism(Polygon(pts),2.68,3.2,'shingle' if style=='queen_anne' else 'body',top='roof')
        for a,b in zip(pts,pts[1:]):
            length=math.dist(a,b);w=Mesh('bay-window');joinery(w,-length/2+.07,length/2-.07,.78,2.61,0,lod,False,old and lod==0)
            d=(np.array(b)-a)/length;tr=np.array([[d[0],-d[1],0,(a[0]+b[0])/2],[d[1],d[0],0,(a[1]+b[1])/2],[0,0,1,0],[0,0,0,1]],float);transform_into(m,w,matrix=tr)
        if lod==0:
            for x in [-.72,.0,.72]:block(m,x-.2,x+.2,-.66,-.62,.15,.57,'accent')
    elif part in ['cornice','cornice_plain']:
        if style in ['curtain_tower','glass_tower']:
            block(m,-1.2,1.2,-.08,.22,0,.12,'metal');return m
        if style=='masonry_tower' and part=='cornice_plain':
            for z,depth,h in [(0,.17,.17),(.17,.30,.14)]:
                face(m,-1.2,1.2,z,z+h,-depth,'trim');m.quad([(-1.2,-depth,z+h),(1.2,-depth,z+h),(1.2,.2,z+h),(-1.2,.2,z+h)],'trim');m.quad([(-1.2,.2,z),(1.2,.2,z),(1.2,-depth,z),(-1.2,-depth,z)],'trim')
            return m
        moulding(m,[(.22,0),(-.12,0),(-.12,.10),(-.23,.10),(-.23,.22),(-.39,.22),(-.39,.35),(-.28,.35),(-.28,.44),(.22,.44)])
        if lod==0 and part=='cornice':
            count=4 if old or style=='masonry_tower' else 2
            for x in np.linspace(-1.02,1.02,count):
                block(m,x-.07,x+.07,-.26,.01,-.22,.22,'accent');block(m,x-.10,x+.10,-.20,.03,-.29,-.21,'trim')
    elif part in ['base','belt']:
        if style in ['curtain_tower','glass_tower']:
            face(m,-1.2,1.2,0,.12 if part=='base' else .045,-.03,'metal');return m
        if style=='masonry_tower' and part=='belt':
            face(m,-1.2,1.2,0,.12,-.08,'trim');m.quad([(-1.2,-.08,.12),(1.2,-.08,.12),(1.2,.1,.12),(-1.2,.1,.12)],'trim');m.quad([(-1.2,.1,0),(1.2,.1,0),(1.2,-.08,0),(-1.2,-.08,0)],'trim');return m
        h=.22 if part=='base' else .12
        moulding(m,[(.24,0),(-.08,0),(-.08,h),(-.13,h),(-.13,h+.05),(.24,h+.05)],'stone' if part=='base' else 'trim')
    elif part=='parapet':
        if style in ['curtain_tower','glass_tower']:
            face(m,-1.2,1.2,0,.48,0,'metal');face(m,-1.2,1.2,.48,.56,-.08,'metal')
            m.quad([(-1.2,.24,0),(-1.2,.24,.56),(1.2,.24,.56),(1.2,.24,0)],'metal');m.quad([(-1.2,-.08,.56),(1.2,-.08,.56),(1.2,.24,.56),(-1.2,.24,.56)],'metal');m.quad([(-1.2,0,.48),(1.2,0,.48),(1.2,-.08,.48),(-1.2,-.08,.48)],'metal');return m
        block(m,-1.2,1.2,0,.24,0,.48,'body');block(m,-1.24,1.24,-.08,.32,.48,.56,'trim')
        if spanish and lod<2:
            for x in np.arange(-1.2,1.2,.24):
                for k in range(4):
                    aa=k*math.pi/4;bb=(k+1)*math.pi/4;xa=x+.09*math.cos(aa);xb=x+.09*math.cos(bb);za=.56+.09*math.sin(aa);zb=.56+.09*math.sin(bb);m.quad([(xa,0,za),(xa,.5,za),(xb,.5,zb),(xb,0,zb)],'tile')
    elif part=='roof_front':
        if gabled:
            m.triangle([(-1.2,-.015,0),(1.2,-.015,0),(0,-.015,1.25)],'body')
            for a,b in [((-1.25,-.08,0),(0,-.08,1.3)),((0,-.08,1.3),(1.25,-.08,0))]:m.bar(a,b,.06,'trim',4)
            if lod==0:
                for x in np.arange(-.9,1,.18):face(m,x,x+.08,.10,max(.11,1.1-abs(x)), -.04,'accent')
        elif spanish:
            arch(m,0,0,1.2,.52,-.10,.22,.14,'body',12 if lod==0 else 6)
            for k in range(12):
                aa=k*math.pi/12;bb=(k+1)*math.pi/12;m.triangle([(0,-.015,0),(1.2*math.cos(aa),-.015,.52*math.sin(aa)),(1.2*math.cos(bb),-.015,.52*math.sin(bb))],'body')
        else:
            block(m,-1.2,1.2,0,.23,0,.26,'body');block(m,-.65,.65,-.04,.23,.26,.48,'trim')
    elif part=='plant':
        block(m,-.45,.45,-.35,.35,0,.75,'metal');block(m,-.50,.50,-.40,.40,.75,.81,'roof')
        if lod==0:
            for z in np.arange(.12,.7,.13):face(m,-.41,.41,z,z+.025,-.36,'recess')
        m.bar([0,0,.81],[0,0,1.05],.21,'metal',8 if lod==0 else 4)
    elif part=='chimney':
        block(m,-.3,.3,-.25,.25,0,1.25,'stone');block(m,-.36,.36,-.31,.31,1.1,1.25,'trim')
        for x in [-.16,.16]:m.bar([x,0,1.25],[x,0,1.55],.105,'tile',8 if lod==0 else 4)
    elif part=='skylight':
        block(m,-.45,.45,-.65,.65,0,.2,'metal');m.quad([(-.44,-.64,.2),(.44,-.64,.2),(.44,.64,.55),(-.44,.64,.55)],'glass')
        for x in [-.45,0,.45]:m.bar([x,-.65,.22],[x,.65,.56],.025,'metal',4)
    elif part=='porch':
        for x in [-.55,.55]:
            m.bar([x,-.6,0],[x,-.6,2.55],.045,'accent',6)
            if lod==0:
                for z in [.2,.35,1.7,2.3]:m.bar([x,-.6,z],[x,-.6,z+.10],.075,'trim',8)
        block(m,-.7,.7,-.85,.12,2.55,2.68,'trim')
    return m

FONT={'A':['01110','10001','10001','11111','10001','10001','10001'],'B':['11110','10001','10001','11110','10001','10001','11110'],'C':['01111','10000','10000','10000','10000','10000','01111'],'E':['11111','10000','10000','11110','10000','10000','11111'],'F':['11111','10000','10000','11110','10000','10000','10000'],'K':['10001','10010','10100','11000','10100','10010','10001'],'L':['10000','10000','10000','10000','10000','10000','11111'],'M':['10001','11011','10101','10101','10001','10001','10001'],'N':['10001','11001','10101','10101','10011','10001','10001'],'O':['01110','10001','10001','10001','10001','10001','01110'],'R':['11110','10001','10001','11110','10100','10010','10001'],'S':['01111','10000','10000','01110','00001','00001','11110'],'T':['11111','00100','00100','00100','00100','00100','00100'],'U':['10001','10001','10001','10001','10001','10001','01110'],'Y':['10001','10001','01010','00100','00100','00100','00100'],'D':['11110','10001','10001','10001','10001','10001','11110']}
def shop(word,lod):
    m=Mesh('shop-'+word);block(m,-1.2,1.2,0,.25,0,.38,'stone');face(m,-1.12,.40,.43,2.48,.16,'glass');face(m,.51,1.10,.03,2.48,.38,'glass')
    for x in [-1.18,.44,1.14]:block(m,x-.035,x+.035,-.08,.42,.02,2.70,'accent')
    block(m,-1.2,1.2,-.06,.3,2.48,2.53,'accent');face(m,-1.16,1.16,2.54,2.8,.15,'glass');block(m,-1.2,1.2,-.08,.25,2.82,3.2,'accent')
    if lod==0:
        unit=min(.038,2.14/max(1,len(word)*6));start=-len(word)*6*unit/2
        for j,ch in enumerate(word):
            for row,bits in enumerate(FONT[ch]):
                for col,bit in enumerate(bits):
                    if bit=='1':face(m,start+(j*6+col)*unit,start+(j*6+col+1)*unit,2.92+(6-row)*unit,2.92+(7-row)*unit,-.081,'trim')
    m.quad([(-1.2,-.05,2.80),(1.2,-.05,2.80),(1.2,-1.0,2.49),(-1.2,-1.0,2.49)],'accent');face(m,-1.2,1.2,2.35,2.49,-1.0,'accent')
    return m

def build_kit():
    folder=NEXT/'Kit';folder.mkdir(parents=True,exist_ok=True);assets={};parts=['window','secondary_window','bay','entry','garage','lobby','cornice','cornice_plain','base','belt','parapet','roof_front','plant','chimney','skylight','porch']
    for style in STYLES:
        for part in parts+(['tunnel_entry'] if style.startswith('sunset') else [])+(['lobby_entry','lobby_retail'] if 'tower' in style else []):
            key=style+'/'+part;lods=[]
            for lod in range(3):
                m=make_part(style,part,lod);path=folder/f'{style}-{part}-lod{lod}.glb.gz';stats=m.write(path);lods.append({'file':path.name,'sha256':sha(path),**stats})
            assets[key]={'lods':lods,'switch_distance_m':[0,45,120],'local_axes':'X facade tangent,Y inward,Z up'}
    for word in ['CAFE','BOOKS','LAUNDRY','MARKET','']:
        key='shop/'+(word or 'plain');lods=[]
        for lod in range(3):
            path=folder/f'shop-{word}-lod{lod}.glb.gz';stats=shop(word,lod).write(path);lods.append({'file':path.name,'sha256':sha(path),**stats})
        assets[key]={'lods':lods,'switch_distance_m':[0,45,120]}
    from a3_parts import ASSETS
    for style,parts in ASSETS.items():
        for part in parts:
            lods=[]
            for lod in range(3):
                path=folder/f'{style}-{part}-lod{lod}.glb.gz';stats=make_part(style,part,lod).write(path);lods.append({'file':path.name,'sha256':sha(path),**stats})
            assets[style+'/'+part]={'lods':lods,'switch_distance_m':[0,45,120],'local_axes':'X facade tangent,Y inward,Z up'}
    write_json(folder/'catalogue.json',{'schema':'citybuild-facade-kit/2','edition':'A3','styles':STYLES,'schemes':[{'name':s[0],'body':s[1],'trim':s[2],'accent':s[3]} for s in SCHEMES],'assets':assets,'roles':ROLE,'source':'Original scripted construction, no external artwork','generator_sha256':sha(Path(__file__))},True)
    print('KIT',len(assets),'parts',len(assets)*3,'LOD meshes',sum(p.stat().st_size for p in folder.glob('*.gz')),'bytes',flush=True)
if __name__=='__main__':build_kit()

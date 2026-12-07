"""Original service elevations and rooftop construction. Shared at all distances."""
import math
import numpy as np
from shapely.geometry import box,Polygon
from mesh import Mesh,PALETTE

ASSETS={'service':['window','door','parapet','fire_escape'],
        'roof':['bulkhead','gable','sawtooth','tank','duct','deck']}

def make(style,part,lod):
    from a2_kit import block,face,joinery
    m=Mesh(style+'-'+part)
    if style=='service':
        if part in ['window','door']:
            x0,x1,z0,z1=(-.43,.43,.95,2.35) if part=='window' else (-.48,.48,.02,2.32)
            for a,b,c,d in [(-1.2,x0,0,3.2),(x1,1.2,0,3.2),(x0,x1,0,z0),(x0,x1,z1,3.2)]:face(m,a,b,c,d,0,'body')
            face(m,x0,x1,z0,z1,.18,'glass' if part=='window' else 'accent')
            for a,b in [((x0,z0),(x1,z0)),((x1,z0),(x1,z1)),((x1,z1),(x0,z1)),((x0,z1),(x0,z0))]:
                m.quad([(a[0],0,a[1]),(b[0],0,b[1]),(b[0],.19,b[1]),(a[0],.19,a[1])],'trim')
            face(m,x0-.04,x1+.04,z0-.06,z0,-.10,'stone')
            if lod<2:face(m,x0,x1,1.60,1.64,.12,'metal')
            if part=='door' and lod<2:m.bar([.32,.10,.95],[.32,.10,1.13],.022,'metal',4)
        elif part=='parapet':
            face(m,-1.2,1.2,0,.48,0,'body');face(m,-1.2,1.2,0,.48,.20,'body')
            m.quad([(-1.2,-.04,.48),(1.2,-.04,.48),(1.2,.24,.48),(-1.2,.24,.48)],'trim')
            face(m,-1.2,1.2,.44,.49,-.04,'trim')
        elif part=='fire_escape':
            # Grated landing, triangular brackets, slim balustrade and diagonal ladder.
            m.prism(box(-.85,-1.02,.85,-.08),-.06,0,'metal')
            for x in [-.82,.82]:
                m.bar([x,-.12,-.75],[x,-.99,-.02],.025,'metal',4)
                m.bar([x,-1.0,0],[x,-1.0,1.03],.022,'metal',4)
                m.bar([x,-1.0,1.03],[x,-.08,1.03],.022,'metal',4)
            m.bar([-.84,-1.0,1.03],[.84,-1.0,1.03],.022,'metal',4)
            for x in np.linspace(-.65,.65,7 if lod==0 else 4):m.bar([x,-1,0],[x,-1,1.0],.012,'metal',4)
            for x in [-.65,-.16]:m.bar([x,-.96,0],[x,-.12,3.2],.022,'metal',4)
            for z in np.arange(.28,3.2,.28 if lod==0 else .56):
                y=-.96+.84*z/3.2;m.bar([-.65,y,z],[-.16,y,z],.015,'metal',4)
    elif part=='bulkhead':
        m.prism(box(-.9,-1.25,.9,1.25),0,2.2,'body',top='roof')
        face(m,-.48,.48,.08,1.94,-1.258,'accent')
        for x in [-.52,.48]:block(m,x,x+.04,-1.30,-1.20,.04,1.99,'trim')
        block(m,-1.03,1.03,-1.38,1.38,2.18,2.3,'metal')
        m.bar([.35,-1.30,.9],[.35,-1.30,1.1],.025,'metal',4)
    elif part in ['gable','sawtooth']:
        m.prism(box(-1,-1.5,1,1.5),0,.16,'metal')
        if part=='gable':
            for side in [-1,1]:
                m.quad([(side,-1.5,.16),(side,1.5,.16),(0,1.5,1),(0,-1.5,1)][::side],'slate')
            for y,sign in [(-1.5,1),(1.5,-1)]:m.triangle([(-1,y,.16),(1,y,.16),(0,y,1)][::sign],'body')
            m.bar([0,-1.55,1],[0,1.55,1],.04,'metal',4)
        else:
            m.quad([(-1,-1.5,.16),(1,-1.5,.16),(1,1.5,1.1),(-1,1.5,1.1)],'roof')
            m.quad([(-1,1.5,1.1),(1,1.5,1.1),(1,1.5,.16),(-1,1.5,.16)],'glass')
            for x in [-1,1]:m.triangle([(x,-1.5,.16),(x,1.5,.16),(x,1.5,1.1)][::int(x)],'metal')
            for x in [-1,0,1]:m.bar([x,1.5,.16],[x,1.5,1.1],.035,'metal',4)
    elif part=='tank':
        for x in [-.72,.72]:
            for y in [-.72,.72]:m.bar([x,y,0],[x,y,1.8],.07,'metal',4)
        for y in [-.72,.72]:
            m.bar([-.72,y,.2],[.72,y,1.7],.033,'metal',4);m.bar([.72,y,.2],[-.72,y,1.7],.033,'metal',4)
        m.bar([0,0,1.75],[0,0,3.7],1.05,'wood',16 if lod==0 else 8)
        for z in [1.8,2.4,3.1,3.66]:
            for k in range(16 if lod==0 else 8):
                n=16 if lod==0 else 8;a=k*math.tau/n;b=(k+1)*math.tau/n
                m.bar([1.07*math.cos(a),1.07*math.sin(a),z],[1.07*math.cos(b),1.07*math.sin(b),z],.025,'metal',4)
        m.bar([0,0,3.7],[0,0,4.25],1.14,'roof',16 if lod==0 else 8,r2=.03)
    elif part=='duct':
        m.prism(box(-1.4,-.32,1.4,.32),.18,.72,'metal')
        for x in [-1.2,1.2]:m.prism(box(x-.08,-.42,x+.08,.42),0,.18,'stone')
        for x in [-1.3,0,1.3]:block(m,x-.025,x+.025,-.35,.35,.70,.77,'trim')
    elif part=='deck':
        m.prism(box(-1.6,-1.6,1.6,1.6),0,.12,'wood')
        for a,b in [((-1.6,-1.6),(1.6,-1.6)),((1.6,-1.6),(1.6,1.6)),((1.6,1.6),(-1.6,1.6)),((-1.6,1.6),(-1.6,-1.6))]:
            m.bar([*a,1.12],[*b,1.12],.025,'metal',4)
            for t in np.linspace(0,1,6 if lod==0 else 3):q=np.array(a)*(1-t)+np.array(b)*t;m.bar([*q,.12],[*q,1.12],.017,'metal',4)
    return m

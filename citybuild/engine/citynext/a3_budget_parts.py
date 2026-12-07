"""Shared secondary prototypes with fewer hidden or repeated wall faces."""
import math
import numpy as np
from shapely.geometry import box
from common import *
from mesh import Mesh

def part(key,lod=0):
    from a2_kit import face
    m=Mesh('secondary-'+key)
    if key.startswith('window_stack'):
        count=int(key.removeprefix('window_stack'));height=count*3.2
        for a,b in [(-1.2,-.43),(.43,1.2)]:face(m,a,b,0,height,0,'body')
        last=0
        for i in range(count):
            lo=i*3.2+.95;hi=i*3.2+2.35;face(m,-.43,.43,last,lo,0,'body');face(m,-.43,.43,lo,hi,.18,'glass')
            for a,b in [((-.43,lo),(.43,lo)),((.43,lo),(.43,hi)),((.43,hi),(-.43,hi)),((-.43,hi),(-.43,lo))]:m.quad([(a[0],0,a[1]),(b[0],0,b[1]),(b[0],.19,b[1]),(a[0],.19,a[1])],'trim')
            last=hi
        face(m,-.43,.43,last,height,0,'body')
    elif key=='deck_light':
        m.prism(box(-1.6,-1.6,1.6,1.6),0,.12,'wood')
        def angle(a,b,r):
            a=np.asarray(a,float);b=np.asarray(b,float);d=(b-a)/np.linalg.norm(b-a);u=np.cross(d,[0,0,1] if abs(d[2])<.9 else [0,1,0]);u/=np.linalg.norm(u);v=np.cross(d,u);m.quad([a,b,b+u*r*2,a+u*r*2],'metal');m.quad([a+v*r*2,b+v*r*2,b,a],'metal')
        for a,b in [((-1.6,-1.6),(1.6,-1.6)),((1.6,-1.6),(1.6,1.6)),((1.6,1.6),(-1.6,1.6)),((-1.6,1.6),(-1.6,-1.6))]:
            angle([*a,1.12],[*b,1.12],.025)
            for t in np.linspace(0,1,6)[:-1]:q=np.asarray(a)*(1-t)+np.asarray(b)*t;angle([*q,.12],[*q,1.12],.017)
    elif key=='chimney_single':
        for a,b in [((-.3,-.25),(.3,-.25)),((.3,-.25),(.3,.25)),((.3,.25),(-.3,.25)),((-.3,.25),(-.3,-.25))]:m.wall(a,b,0,1.12,'stone')
        for a,b in [((-.36,-.31),(.36,-.31)),((.36,-.31),(.36,.31)),((.36,.31),(-.36,.31)),((-.36,.31),(-.36,-.31))]:m.wall(a,b,1.1,1.25,'trim')
        m.surface(box(-.36,-.31,.36,.31),1.25,'trim');m.bar([0,0,1.25],[0,0,1.55],.13,'tile',4,caps=False)
    elif key=='skylight_light':
        # A sealed sloping curb, glass, folded side frames and a central strap.
        # No embedded bottom, solid cap below glass, or invisible bar end caps.
        for a,b in [((-.45,-.65),(.45,-.65)),((.45,-.65),(.45,.65)),((.45,.65),(-.45,.65)),((-.45,.65),(-.45,-.65))]:
            z=lambda q:.2+(q[1]+.65)/1.3*.35;m.quad([(*a,0),(*b,0),(*b,z(b)),(*a,z(a))],'metal')
        m.quad([(-.44,-.64,.2),(.44,-.64,.2),(.44,.64,.55),(-.44,.64,.55)],'glass')
        for x in [-.45,.425]:
            a=np.array([x,-.65,.22]);b=np.array([x,.65,.56]);u=np.array([.025,0,0]);v=np.array([0,-.006,.024]);m.quad([a,b,b+u,a+u],'metal');m.quad([a+v,b+v,b,a],'metal')
        m.quad([(-.02,-.65,.223),(.02,-.65,.223),(.02,.65,.563),(-.02,.65,.563)],'metal')
    return m

def build():
    from a2_architecture import register_palette
    register_palette();root=NEXT/'Kit';cat=read_json(root/'catalogue.json')
    for key in ['window_stack'+str(i) for i in range(2,7)]+['deck_light','chimney_single','skylight_light']:
        lods=[]
        for lod in range(3):
            path=root/f'secondary-{key}-lod{lod}.glb.gz';stats=part(key,lod).write(path);lods.append({'file':path.name,'sha256':sha(path),**stats})
        cat['assets']['service/'+key]={'lods':lods,'switch_distance_m':[0,45,120],'local_axes':'X facade tangent,Y inward,Z up'}
    cat['secondary_kit_sha256']=sha(Path(__file__));write_json(root/'catalogue.json',cat,True);print('SECONDARY KIT',len(cat['assets']),flush=True)
if __name__=='__main__':build()

"""Numeric audit of one tile: props off the ground, seam steps and gaps, look-alike neighbours, street furniture per
street. Review only; prints JSON and writes it to --out.

    python -B citybuild/engine/citynext/f6_audit_numeric.py --tile em002_nm002 [--root <workspace>/city] [--out x.json]
"""
import argparse,collections,json,math,sys
import numpy as np
import shapely
from shapely.geometry import shape,Point,LineString,box
from shapely.strtree import STRtree
sys.dont_write_bytecode=True
from common import *
from drape_markings import triangles
from common import tile_ij,tile_id

class Surface:
    """Top surfaces of the listed roles; height query by point-in-triangle."""
    def __init__(self,folder,roles,origin,mats=None):
        v=[]
        for role in roles:
            p=folder/(role+'.glb.gz')
            if not p.exists():continue
            for mat,t in triangles(p):
                if mats and mat not in mats:continue
                n=np.cross(t[:,1]-t[:,0],t[:,2]-t[:,0]);up=n[:,2]>.05*np.linalg.norm(n,axis=1);v.append(t[up]+np.asarray(origin))
        self.v=np.concatenate(v) if v else np.zeros((0,3,3));self.tree=STRtree(shapely.polygons(self.v[:,:,:2])) if len(self.v) else None
    def z(self,x,y):
        if self.tree is None:return []
        out=[]
        for j in self.tree.query(Point(x,y)):
            a,b,c=self.v[j];d=(b[1]-c[1])*(a[0]-c[0])+(c[0]-b[0])*(a[1]-c[1])
            if abs(d)<1e-12:continue
            l1=((b[1]-c[1])*(x-c[0])+(c[0]-b[0])*(y-c[1]))/d;l2=((c[1]-a[1])*(x-c[0])+(a[0]-c[0])*(y-c[1]))/d;l3=1-l1-l2
            if min(l1,l2,l3)>=-1e-6:out.append(l1*a[2]+l2*b[2]+l3*c[2])
        return out

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--tile',required=True);ap.add_argument('--root',default=str(NEXT));ap.add_argument('--out');a=ap.parse_args()
    root=(ROOT/a.root).resolve();name=a.tile;folder=root/name;m=read_json(folder/'manifest.json');origin=m['origin_enu_m'];ox,oy,_=origin;report={'tile':name}
    ground=Surface(folder,['terrain','transport'],origin)
    # 1. Props: base against the delivered top surface under them.
    props=read_json(folder/'instances.json.gz');off=[]
    for r in props:
        x,y,z=r['position_enu_m'];zs=ground.z(x,y)
        if not zs:off.append({'id':r['id'],'asset':r['asset'],'problem':'no ground under prop','xyz':[x,y,z]});continue
        best=min(zs,key=lambda q:abs(q-z))
        if abs(best-z)>.05:off.append({'id':r['id'],'asset':r['asset'],'problem':'floating' if z>best else 'buried','dz_m':round(z-best,3),'xyz':[round(x,2),round(y,2),round(z,2)]})
    report['props']={'count':len(props),'off_ground':len(off),'examples':off[:25],'by_problem':dict(collections.Counter(o['problem'] for o in off))}
    # 2. Seams with each edge neighbour: height of both top surfaces at 1 m steps, 2 cm inside each side.
    i,j=tile_ij(name);seams=[]
    for di,dj,axis,coord in [(-1,0,'x',ox),(1,0,'x',ox+500),(0,-1,'y',oy),(0,1,'y',oy+500)]:
        nb=tile_id(i+di,j+dj);nf=root/nb
        if not (nf/'manifest.json').exists():seams.append({'neighbour':nb,'status':'not present'});continue
        other=Surface(nf,['terrain','transport'],read_json(nf/'manifest.json')['origin_enu_m']);steps=[];gaps=0;samples=0
        for t in np.arange(.5,500,1.0):
            x,y=(coord,oy+t) if axis=='x' else (ox+t,coord)
            if abs(x)<751 and abs(y)<751:continue
            inner=-.02 if (di>0 or dj>0) else .02
            p=(x+inner*(axis=='x')*(-1 if di<0 else 1)*(-1),y) if False else None
            xa,ya=(x-.02*(di if axis=='x' else 0),y-.02*(dj if axis=='y' else 0));xb,yb=(x+.02*(di if axis=='x' else 0),y+.02*(dj if axis=='y' else 0))
            za=ground.z(xa,ya);zb=other.z(xb,yb);samples+=1
            if bool(za)!=bool(zb):gaps+=1;continue
            if za and zb:
                d=min(abs(p-q) for p in za for q in zb)
                if d>.02:steps.append((round(float(t),1),round(float(d),3)))
        seams.append({'neighbour':nb,'samples':samples,'one_sided_gaps':gaps,'steps_over_2cm':len(steps),'max_step_m':max([s[1] for s in steps],default=0),'worst':sorted(steps,key=lambda s:-s[1])[:6]})
    report['seams']=seams
    # 3. Look-alike neighbours: touching footprints with the same style and colour scheme, or same style and
    #    same street-front kit sequence.
    arch={r['id']:r for r in read_json(folder/'architecture.json.gz') if 'archetype' in r};src={f['id']:f for f in read_json(DATA/'Tiles'/(name+'.json.gz'))['layers'].get('buildings',[]) if f['id'] in arch}
    ids=list(src);geoms=[shapely.make_valid(shape(src[k]['geometry'])) for k in ids];tree=STRtree(geoms);kit=read_json(folder/'kit-instances.json.gz');fronts=collections.defaultdict(list)
    for r in kit:
        b=r['id'].split('/')[0] if r['id'].startswith('sf/') is False else '/'.join(r['id'].split('/')[:3])
        fronts[b].append(r['asset'].split('/')[-1])
    pairs=[];same_both=0;same_style=0;same_front=0
    for k,g in zip(ids,geoms):
        for jx in tree.query(g.buffer(.6)):
            o=ids[jx]
            if o<=k or g.intersection(geoms[jx]).area>1:continue
            A,B=arch[k],arch[o];pairs.append((k,o))
            if A['archetype']==B['archetype']:
                same_style+=1
                if A['scheme']==B['scheme']:same_both+=1
                fa=collections.Counter(fronts.get(k,[]));fb=collections.Counter(fronts.get(o,[]))
                if fa and fa==fb:same_front+=1
    report['neighbours']={'touching_pairs':len(pairs),'same_style':same_style,'same_style_and_scheme':same_both,'same_style_identical_part_mix':same_front,'styles':dict(collections.Counter(r['archetype'] for r in arch.values()))}
    # 4. Furniture per named street, within 12 m of its centreline inside this tile.
    roads=[r for r in read_json(folder/'roads.json.gz')['roads'] if r['class'] in {'primary','secondary','tertiary','residential','unclassified','living_street'} and not r.get('landmark_owner')]
    core=box(ox,oy,ox+TILE,oy+TILE).difference(protected_box());slots=read_json(folder/'parking-slots.json.gz');streets=collections.defaultdict(lambda:{'length_m':0.,'assets':collections.Counter(),'parking_slots':0})
    lines=[]
    for r in roads:
        line=LineString(np.asarray(r['points_enu_m'])[:,:2]).intersection(core)
        if line.is_empty:continue
        nm=r.get('name') or r['source_id'];streets[nm]['length_m']+=line.length;streets[nm]['class']=r['class'];lines.append((nm,line,r['width_m']))
    for r in props:
        p=Point(r['position_enu_m'][:2]);best=min(((l.distance(p),nm,w) for nm,l,w in lines),default=None)
        if best and best[0]<best[2]/2+6:streets[best[1]]['assets'][r['asset']]+=1
    for s in slots:
        p=Point(s['position_enu_m'][:2]);best=min(((l.distance(p),nm,w) for nm,l,w in lines),default=None)
        if best and best[0]<best[2]/2+3:streets[best[1]]['parking_slots']+=1
    report['streets']={k:{'class':v.get('class'),'length_m':round(v['length_m']),'parking_slots':v['parking_slots'],**{a:c for a,c in sorted(v['assets'].items())},'per_100m':{a:round(c*100/max(v['length_m'],1),1) for a,c in sorted(v['assets'].items())}} for k,v in sorted(streets.items(),key=lambda kv:-kv[1]['length_m'])}
    text=json.dumps(report,indent=1)
    if a.out:Path(a.out).write_text(text)
    print(text)
if __name__=='__main__':main()

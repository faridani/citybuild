"""Generate one explicit tile or the agreed pilot; whole-city generation requires --all."""
import argparse, collections, math, random, time
import numpy as np
import shapely
from shapely.geometry import Point, Polygon, LineString, box, shape, mapping
from shapely.ops import unary_union
from common import *
from height import Height
from mesh import Mesh, PALETTE, polys
from roads import Roads
from buildings import build,seed
from reduce import lines,number
IMPORTED_GENERATOR_DIGEST=generator_digest()

PROTECTED=protected_box()   # empty unless the city config protects a hand-made square around the origin
def owned(pt,core,margin=0):
    x,y=pt;w,s,e,n=core.bounds
    return w<=x<e and s<=y<n and not (PROT>0 and PROTECTED.buffer(margin,join_style=2).covers(Point(x,y)))

def street_furniture(place,out,layers,roads,core):
    """Kerbside furniture where the street is a shopping street, from mapped OSM points of interest (shops,
    cafes, restaurants, services) within 22 m of the frontage: parking meters every 12 m, a litter can at each
    corner, one news-rack pair and one bike rack per block face. A third of all street corners get a red-capped
    fire-alarm call box. CityLibrary assets only; reconcile() seats each on clear pavement or drops it."""
    from scipy.spatial import cKDTree
    pts=[shape(f['geometry']).representative_point().coords[0][:2] for f in layers.get('pois',[]) if f.get('geometry') and not shape(f['geometry']).is_empty]
    shop_xy=np.asarray(pts);shops=cKDTree(shop_xy) if len(pts)>=2 else None
    taken=[np.asarray(r['position_enu_m'][:2]) for r in out]
    def clear(q,radius):return all(np.linalg.norm(q-t)>=radius for t in taken)
    def put(ident,asset,q,yaw,radius=1.3):
        if clear(q,radius):
            before=len(out);place(ident,asset,(float(q[0]),float(q[1])),yaw,source='inferred kerbside furniture (F6); positions are not a survey')
            if len(out)>before:taken.append(q)
    def frame(line,s):
        c=np.array(line.interpolate(float(s)).coords[0][:2]);a=np.array(line.interpolate(max(0,float(s)-.3)).coords[0][:2]);b=np.array(line.interpolate(min(line.length,float(s)+.3)).coords[0][:2]);d=b-a;d/=max(np.linalg.norm(d),1e-8);return c,d,np.array([-d[1],d[0]])
    drive=[r for r in roads.roads if r['drive'] and not (r['tunnel'] or r['bridge'] or r['reserved']) and r['class'] in ['residential','tertiary','secondary','primary','unclassified','living_street']]
    if shops is not None:
        for r in drive:
            if not r['line'].intersects(core):continue
            line=r['line'];w=r['width']
            for side in [-1,1]:
                last={'meter':-99.,'bin':-99.,'rack':-99.,'bike':-99.}
                for s in np.arange(2,line.length-2,1.5):
                    c,d,n=frame(line,s);out_n=n*side;front=c+out_n*(w/2+4)
                    if sum(np.dot(shop_xy[k]-c,out_n)>w/2 for k in shops.query_ball_point(front,22))<2:continue
                    jd=roads.jtree.query(c)[0] if roads.jtree is not None else 99.;yaw=math.degrees(math.atan2(d[1],d[0]))+(90 if side>0 else -90)
                    if jd<9:continue
                    if jd<=15 and s-last['bin']>30:put(f"{r['id']}/bin/{side}/{s:.1f}",'litter_bin',c+out_n*(w/2+.7),yaw);last['bin']=s;continue
                    if 15<jd<=21 and s-last['rack']>60:put(f"{r['id']}/news/{side}/{s:.1f}",'news_rack',c+out_n*(w/2+.95),yaw+180);last['rack']=s;continue
                    if jd>24 and s-last['bike']>70:put(f"{r['id']}/bike/{side}/{s:.1f}",'bike_rack',c+out_n*(w/2+1.0),yaw+90,1.8);last['bike']=s;continue
                    if jd>10 and s-last['meter']>=12:put(f"{r['id']}/meter/{side}/{s:.1f}",'parking_meter',c+out_n*(w/2+.5),yaw,1.0);last['meter']=s
    for node,j in sorted(roads.junctions.items(),key=lambda kv:str(kv[0])):
        if not core.covers(Point(j)) or seed(f'callbox/{node}')%3:continue
        near=sorted(drive,key=lambda r:r['line'].distance(Point(j)))
        if not near or near[0]['line'].distance(Point(j))>1:continue
        r=near[0];s=r['line'].project(Point(j));sign=1 if s<r['line'].length/2 else -1;s=min(max(s+sign*(r['width']/2+3.5),.5),r['line'].length-.5);c,d,n=frame(r['line'],s)
        side=1 if seed(f'callbox-side/{node}')%2 else -1;put(f'callbox/{node}','fire_alarm_callbox',c+n*side*(r['width']/2+.6),math.degrees(math.atan2(d[1],d[0]))+(90 if side>0 else -90))

def unmapped_structures(name):
    """Opt-in (sources.lidar.add_unmapped): raised, level, single-return areas the lidar finds where no footprint is
    mapped (f6_lidar.py structures), as buildings of their measured height. Off by default: parking decks, canopies
    and large vehicles can pass the test too."""
    if not CONFIG.get('sources',{}).get('lidar',{}).get('add_unmapped'):return []
    path=NEXT/'Data/Lidar'/(name+'.json.gz')
    if not path.exists():return []
    out=[]
    for k,s in enumerate(read_json(path).get('structures',[])):
        g=Polygon(s['ring']);r=g.minimum_rotated_rectangle;g=r if g.area>=.75*r.area else g.simplify(1.)
        if g.is_empty or not g.is_valid:continue
        out.append({'id':f'lidar/structure/{name}/{k}','geometry':mapping(g),'properties':{'attribute_source':'USGS 3DEP lidar (no mapped footprint)','footprint_area_m2':round(g.area,1),
                    'height_m':s['height_m'],'height_source':'USGS 3DEP lidar median height','name':None,'storeys':None,'tags':{'building':'yes'},'use':'yes','year_built':None}})
    return out

def lidar_crowns(name):
    """Tree crowns measured from the USGS 3DEP lidar (f6_lidar.py --write-roofs): [east, north, height, crown radius,
    ground] per tree, or None when the tile has no lidar file (then parks keep procedural planting)."""
    path=NEXT/'Data/Lidar'/(name+'.json.gz')
    if not path.exists():return None
    doc=read_json(path)
    return doc.get('trees') if 'trees' in doc else None

def instances_for(layers,roads,height,core,building_union,land,wiremesh,crowns=None):
    out=[];issues=[];road_clear=roads.outer.buffer(3);building_clear=building_union.buffer(3);shapely.prepare(building_union);shapely.prepare(road_clear);shapely.prepare(building_clear)
    def place(ident,asset,pt,yaw=0,scale=(1,1,1),source='procedural',extra=None):
        margin=8 if asset.startswith('tree') else 3 if asset=='car' else 1
        if not owned(pt,core,margin) or building_union.covers(Point(pt)):return
        z=float(roads.pavement_z(*pt) if asset=='car' else roads.sidewalk_z(*pt));record={'id':ident,'asset':asset,'position_enu_m':[round(pt[0],3),round(pt[1],3),round(z,4)],'yaw_degrees_enu':round(yaw,3),'scale':list(scale),'source':source}
        if asset=='car':
            direction=np.array([math.cos(math.radians(yaw)),math.sin(math.radians(yaw))]);a=np.array(pt)-direction*1.5;b=np.array(pt)+direction*1.5;record['pitch_degrees_enu']=round(math.degrees(math.atan2(float(roads.pavement_z(*b)-roads.pavement_z(*a)),3)),3)
        if extra:record.update(extra)
        out.append(record)
    crowns=np.asarray(crowns,float).reshape(-1,5) if crowns else np.zeros((0,5));used=np.zeros(len(crowns),bool)
    from scipy.spatial import cKDTree
    ctree=cKDTree(crowns[:,:2]) if len(crowns) else None
    for f in layers.get('trees',[]):
        pt=shape(f['geometry']);p=f['properties'];species=p.get('species','unknown').lower()
        asset='tree_palm' if any(k in species for k in ['phoenix','washingtonia','palm']) else 'tree_conifer' if any(k in species for k in ['pinus','cupressus','sequoia','pine','cypress']) else 'tree_broadleaf'
        dbh=number(p.get('mapdbh')) or number(p.get('dbhrange'));h=float(np.clip(4+(dbh or 12)*.28,4,18));rng=random.Random(seed(f['id']));hs='allometric visual estimate, not measured height'
        if ctree is not None:
            # A measured crown within 2.5 m gives the mapped tree its real height.
            dist,k=ctree.query((pt.x,pt.y))
            if dist<=2.5:
                used[k]=True
                if 3<=crowns[k,2]<=40:h=float(crowns[k,2]);hs='USGS 3DEP lidar crown top'
        place(f['id'],asset,(pt.x,pt.y),rng.uniform(0,360),(h/8,h/8,h/8),'DataSF street tree inventory',{'species':p.get('species'),'dbh_record':p.get('mapdbh') or p.get('dbhrange'),'height_source':hs})
    if ctree is not None:
        # Trees nobody mapped (yards, parks, slopes): every measured crown at least 3 m from a mapped tree.
        mapped=np.array([shape(f['geometry']).coords[0][:2] for f in layers.get('trees',[])]).reshape(-1,2);mtree=cKDTree(mapped) if len(mapped) else None
        for k,(x,y,hh,r,gz) in enumerate(crowns):
            if used[k] or hh<4 or r<1.2 or (mtree is not None and mtree.query((x,y))[0]<3):continue
            asset='tree_conifer' if r<.2*hh else 'tree_broadleaf';rng=random.Random(seed(f'lidar-tree/{x:.1f}/{y:.1f}'));hh=float(min(hh,40))
            place(f'lidar/tree/{x:.1f}/{y:.1f}',asset,(float(x),float(y)),rng.uniform(0,360),(hh/8,hh/8,hh/8),'USGS 3DEP lidar crown (canopy height model)',{'height_source':'USGS 3DEP lidar crown top','crown_radius_m':float(r)})
    for f in layers.get('landcover',[]):
        t=f['properties']['tags'];g=shape(f['geometry']).intersection(core).intersection(land)
        woods=t.get('natural') in ['wood','scrub'] or t.get('landuse')=='forest';park=t.get('leisure') in ['park','garden']
        if not (woods or park) or not list(polys(g)):continue
        if ctree is not None:continue   # measured crowns already stand in parks and woods
        spacing=13 if woods else 28;rng=random.Random(seed(f['id']));minx,miny,maxx,maxy=g.bounds
        for yy in np.arange(math.floor(miny/spacing)*spacing,maxy,spacing):
          for xx in np.arange(math.floor(minx/spacing)*spacing,maxx,spacing):
            # Per-cell hash, independent of tile traversal and shared polygon extents.
            rr=random.Random(seed(f'{f["id"]}/{xx}/{yy}'));pt=(xx+rr.uniform(2,spacing-2),yy+rr.uniform(2,spacing-2));p=Point(pt)
            if not g.covers(p) or road_clear.covers(p) or building_clear.covers(p):continue
            h=rr.uniform(6,12);place(f'{f["id"]}/tree/{int(xx)}/{int(yy)}','tree_broadleaf',pt,rr.uniform(0,360),(h/8,h/8,h/8),'procedural park planting within OSM cover')
    for r in roads.roads:
        if not r['drive'] or r['tunnel'] or r['bridge'] or r['reserved'] or not r['line'].intersects(core):continue
        if r['class'] not in ['residential','tertiary','secondary','primary','unclassified','living_street']:continue
        line=r['line'];rng=random.Random(seed(r['id']));phase=rng.uniform(3,15);wirepoints={-1:[],1:[]}
        # OSM trolleybus member identity is the source, not the colour of a bus line.
        trolley=any(r['source_id'].split('/')[-1] in {str(i) for i in f['properties'].get('member_ids',[])} for f in layers.get('osm_transit',[]) if f['properties']['tags'].get('route')=='trolleybus')
        for s in np.arange(phase,line.length-5,18):
            c=np.array(line.interpolate(float(s)).coords[0][:2]);a=np.array(line.interpolate(max(0,float(s)-.2)).coords[0][:2]);b=np.array(line.interpolate(min(line.length,float(s)+.2)).coords[0][:2]);d=b-a;d/=max(np.linalg.norm(d),1e-8);n=np.array([-d[1],d[0]]);yaw=math.degrees(math.atan2(d[1],d[0]))
            atjunction=roads.jtree is not None and roads.jtree.query(c)[0]<13
            for side in [-1,1]:
                pt=c+n*side*(r['width']/2-.95)
                if not atjunction and r['width']>=8 and rng.random()<.67 and r['tags'].get('parking:both')!='no':place(f'{r["id"]}/car/{s:.1f}/{side}','car',tuple(pt),yaw+(180 if side==1 else 0),source='inferred curb parking; positions are not a survey')
            if int((s-phase)/18)%2==0:
                side=-1;pt=c+n*side*(r['width']/2+1.05)
                if not atjunction and not trolley:place(f'{r["id"]}/light/{s:.1f}','street_light',tuple(pt),yaw+90,source='inferred 36 m lighting rhythm')
                if r['class'] in ['residential','unclassified']:
                    pt=c+n*(r['width']/2+1.65);place(f'{r["id"]}/pole/{s:.1f}','utility_pole',tuple(pt),yaw,source='inferred residential utility line')
                    wirepoints[1].append([*pt,float(roads.sidewalk_z(*pt))+8.2])
            if int((s-phase)/18)%6==0 and not atjunction:
                pt=c-n*(r['width']/2+1.05);place(f'{r["id"]}/hydrant/{s:.1f}','hydrant',tuple(pt),yaw,source='inferred street dressing')
        for points in wirepoints.values():
            for a,b in zip(points,points[1:]):
                for lateral in [-.35,.35]:
                    prev=None
                    for t in np.linspace(0,1,13):
                        q=np.array(a)*(1-t)+np.array(b)*t;q[0]+=lateral;q[2]-=.65*4*t*(1-t)
                        if prev is not None:wiremesh.bar(prev,q,.014,'metal',4,caps=False)
                        prev=q
        if trolley:
            # Span-wire support: lamp poles on both kerbs every 34 m carry a cross-span at 6.6 m with two hangers
            # down to the contact wires (5.7 m), as on Castro and 18th Streets. Lamps double as trolley poles.
            for s in np.arange(phase,line.length-4,34):
                c=np.array(line.interpolate(float(s)).coords[0][:2]);a=np.array(line.interpolate(max(0,float(s)-.3)).coords[0][:2]);b=np.array(line.interpolate(min(line.length,float(s)+.3)).coords[0][:2]);d=b-a;d/=max(np.linalg.norm(d),1e-8);n=np.array([-d[1],d[0]]);yaw=math.degrees(math.atan2(d[1],d[0]))
                if roads.jtree is not None and roads.jtree.query(c)[0]<9:continue
                ends=[]
                for side in [-1,1]:
                    pt=c+n*side*(r['width']/2+.85);before=len(out)
                    place(f'{r["id"]}/trolley-pole/{s:.1f}/{side}','street_light',tuple(pt),yaw+(90 if side<0 else -90),source='inferred trolleybus span pole (F6)')
                    if len(out)>before:ends.append(np.array([*pt,float(roads.sidewalk_z(*pt))+6.6]))
                if len(ends)<2:continue
                mid=np.array([*c,float(roads.z(*c))+5.7]);prev=None
                for t in np.linspace(0,1,11):
                    q=ends[0]*(1-t)+ends[1]*t;q[2]-=.25*4*t*(1-t)
                    if prev is not None:wiremesh.bar(prev,q,.010,'metal',4,caps=False)
                    prev=q
                for lateral in [-.32,.32]:
                    t=.5+lateral/max(r['width']+1.7,1);q=ends[0]*(1-t)+ends[1]*t;q[2]-=.25*4*t*(1-t);low=np.array([*(c+n*lateral),mid[2]]);wiremesh.bar(q,low,.008,'metal',4,caps=False)
            for side in [-.32,.32]:
                pts=r['pts'];z=r['z'];previous=None
                for k,c in enumerate(pts):
                    d=pts[min(k+1,len(pts)-1)]-pts[max(k-1,0)];n=np.array([-d[1],d[0]])/max(np.linalg.norm(d),1e-8);q=np.array([c[0]+n[0]*side,c[1]+n[1]*side,z[k]+5.7])
                    if previous is not None:wiremesh.bar(previous,q,.012,'metal',4,caps=False)
                    previous=q
    street_furniture(place,out,layers,roads,core)
    for f in layers.get('controls',[])+layers.get('furniture',[]):
        g=shape(f['geometry']);t=f['properties']['tags']
        if g.geom_type!='Point':continue
        asset={'traffic_signals':'signal','stop':'stop_sign','street_lamp':'street_light'}.get(t.get('highway')) or {'bench':'bench','waste_basket':'bin','shelter':'shelter'}.get(t.get('amenity')) or ('utility_pole' if t.get('power')=='pole' else 'hydrant' if t.get('emergency')=='fire_hydrant' else None)
        if not asset:continue
        pt=(g.x,g.y);yaw=0
        if t.get('highway') in ['traffic_signals','stop']:
            r=min((r for r in roads.roads if r['drive']),key=lambda r:r['line'].distance(g),default=None)
            if r:
                s=r['line'].project(g);c=np.array(r['line'].interpolate(s).coords[0][:2]);b=np.array(r['line'].interpolate(min(r['line'].length,s+.5)).coords[0][:2]);a=np.array(r['line'].interpolate(max(0,s-.5)).coords[0][:2]);d=b-a;d/=max(np.linalg.norm(d),1e-8);n=np.array([-d[1],d[0]]);pt=tuple(c+n*(r['width']/2+1));yaw=math.degrees(math.atan2(d[1],d[0]))-90
        place(f['id'],asset,pt,yaw,source='OSM point; road-centre controls offset to kerb')
    for f in layers.get('stops',[]):
        g=shape(f['geometry']);p=f['properties'];asset='shelter' if number(p.get('shelter'),0)>0 else 'transit_sign'
        place(f['id'],asset,(g.x,g.y),number(p.get('orientation'),0),source='DataSF Muni stop',extra={'stop_id':p.get('stopid'),'name':p.get('stopname')})
    return out,issues

def generate(name,output_root=None,adapter=None):
    started=time.time();data=read_json(DATA/'Tiles'/(name+'.json.gz'));i,j=data['ij'];bounds=data['bounds_m'];core=box(*bounds);clip=core.difference(PROTECTED);origin=(i*TILE,j*TILE,0);folder=output_path(Path(output_root or LEGACY_TILES)/name);folder.mkdir(parents=True,exist_ok=True)
    folder=output_path(folder);height=Height();layers=adapter.inputs(data,core) if adapter and hasattr(adapter,'inputs') else data['layers'];layers={**layers,'buildings':layers.get('buildings',[])+unmapped_structures(name)};coverage=read_json(DATA/'coverage.geojson');land=shape(coverage['features'][0]['geometry']);domain=shape(coverage['features'][1]['geometry']);landcore=land.intersection(clip)
    roles={r:Mesh(r,bounds,origin,True) for r in ['terrain','transport','markings','architecture','shore','wires']};far=Mesh('far',bounds,origin,True)
    roads=(adapter.road_type if adapter else Roads)(layers.get('roads',[]),height,layers.get('landmarks',[]),layers.get('controls',[]));architectures=[];issues=[];instances=[]
    if adapter:adapter.prepare(roads,layers,clip,roles['architecture'])
    for r in ['terrain','transport','markings']:roles[r].height_normals=roads.z
    print(name,'road profiles ready',len(roads.roads),flush=True)
    if not clip.is_empty:
        drive=roads.surface.intersection(clip).intersection(land);outer=roads.outer.intersection(clip).intersection(land);sidewalk=outer.difference(drive);terrain=landcore.difference(outer)
        if adapter and hasattr(adapter,'cuts'):
            drive=drive.difference(adapter.cuts.area);outer=outer.difference(adapter.cuts.area);sidewalk=outer.difference(drive);terrain=landcore.difference(outer).difference(adapter.cuts.terrain)
        lawns=[];sands=[];water=[];yards=[];building_union=unary_union([shape(f['geometry']) for f in layers.get('buildings',[])]);building_padding=building_union.buffer(.35)
        roads.building_union=building_union;shapely.prepare(building_union)
        for f in layers.get('parcels',[]):
            if f['properties'].get('landuse') not in ['RESIDENT','MIXRES']:continue
            parcel=shape(f['geometry'])
            if parcel.area>1500:continue
            yard=parcel.difference(building_padding).difference(roads.outer).intersection(clip)
            if 8<yard.area<700:yards.append((f['id'],yard,parcel));lawns.append(yard)
        for f in layers.get('landcover',[]):
            g=shape(f['geometry']);t=f['properties']['tags']
            if not list(polys(g)):continue
            if t.get('natural')=='beach':sands.append(g)
            elif t.get('natural')=='water' or t.get('waterway')=='riverbank':water.append(g)
            elif t.get('landuse') in ['grass','meadow','forest','recreation_ground'] or t.get('natural') in ['grassland','wood','scrub'] or t.get('leisure') in ['park','garden']:lawns.append(g)
        lawn=unary_union(lawns).intersection(terrain);sand=unary_union(sands).intersection(terrain);lake=unary_union(water).intersection(landcore);plain=terrain.difference(lawn.union(sand).union(lake))
        print(name,'terrain meshing',flush=True)
        if adapter:plain=plain.difference(building_union);lawn=lawn.difference(building_union)
        yard=getattr(roads,'yard_union',None)
        if adapter and yard is not None and not yard.is_empty:
            # Graded hillside front yards: paved forecourt ramps (a2_streets.grade_front_yards).
            graded=plain.union(lawn.difference(lake)).intersection(yard);plain=plain.difference(yard);lawn=lawn.difference(yard)
            roles['terrain'].surface(graded,roads.yard_z,'concrete',2)
        if adapter:
            fine=roads.outer.buffer(3).union(core.boundary.buffer(3)).union(PROTECTED.boundary.buffer(3) if PROT>0 else Polygon())
            for area,fn,material in [(plain,roads.z,'earth'),(lawn.difference(lake),roads.z,'lawn'),(sand,height,'sand')]:
                roles['terrain'].surface(area.intersection(fine),fn,material,2);roles['terrain'].surface(area.difference(fine),fn,material,4)
        else:roles['terrain'].surface(plain,roads.z,'earth',2);roles['terrain'].surface(lawn.difference(lake),roads.z,'lawn',2);roles['terrain'].surface(sand,height,'sand',2)
        print(name,'transport meshing',flush=True)
        roles['transport'].surface(drive,roads.pavement_z,'asphalt',2);roles['transport'].surface(sidewalk.difference(roads.stair_area) if adapter else sidewalk,roads.sidewalk_z,'concrete',2)
        # Gutter sits in its own non-overlapping strip; the kerb has a real vertical face.
        gutters=roads.surface.intersection(roads.sidewalk.buffer(.35)).intersection(clip).intersection(land)
        roles['markings'].surface(gutters,lambda x,y:roads.pavement_z(x,y)+.006,'gutter',2)
        for poly in polys(sidewalk):
            for ring in [poly.exterior]+list(poly.interiors):
                coords=list(ring.coords)
                for a,b in zip(coords,coords[1:]):
                    # Tile-cut edges receive no artificial vertical kerb.
                    mid=Point((a[0]+b[0])/2,(a[1]+b[1])/2)
                    # Cut boundaries belong to the adjacent tile/old world, not a wall.
                    if core.boundary.distance(mid)<.001 or (PROT>0 and PROTECTED.boundary.distance(mid)<.001):continue
                    a=np.array(a);b=np.array(b);d=b-a;fractions=[0.,1.]
                    # Match the pavement's global 2 m cell intersections exactly.
                    for axis in [0,1]:
                        if abs(d[axis])>1e-9:
                            fractions.extend((v-a[axis])/d[axis] for v in np.arange(math.ceil(min(a[axis],b[axis])/2)*2,max(a[axis],b[axis]),2) if 0<(v-a[axis])/d[axis]<1)
                    p=a+np.array(sorted(set(fractions)))[:,None]*d
                    bottoms=roads.kerb_bottom_z(p[:,0],p[:,1]);tops=roads.sidewalk_z(p[:,0],p[:,1])
                    for edge_index,(aa,bb) in enumerate(zip(p,p[1:])):
                        za=bottoms[edge_index];zb=bottoms[edge_index+1];ta=tops[edge_index];tb=tops[edge_index+1]
                        # Polygon may be CW; select face orientation by testing which side is paved.
                        d=bb-aa;out=np.array([d[1],-d[0]]);out/=max(np.linalg.norm(out),1e-8)
                        q=[(*aa,za),(*bb,zb),(*bb,tb),(*aa,ta)]
                        if sidewalk.covers(Point((aa+bb)/2+out*.05)):q=q[::-1]
                        roles['transport'].quad(q,'kerb')
        roads.details(roles['markings'],clip,layers.get('controls',[]))
        for r in roads.roads:
            if r['tunnel'] or r['reserved'] or not r['bridge']:continue
            pg=r['poly'].intersection(clip)
            def deck(x,y):return np.interp([r['line'].project(Point(a,b)) for a,b in zip(x,y)],r['s'],r['z'])
            roles['transport'].surface(pg,deck,'asphalt',3)
            for poly in polys(pg):
                for a,b in zip(list(poly.exterior.coords),list(poly.exterior.coords)[1:]):
                    za=float(deck([a[0]],[a[1]])[0]);zb=float(deck([b[0]],[b[1]])[0]);roles['transport'].quad([(*a[:2],za-.65),(*b[:2],zb-.65),(*b[:2],zb),(*a[:2],za)],'concrete')
            for s in np.arange(15,r['line'].length-10,25):
                p=r['line'].interpolate(float(s));z=float(np.interp(s,r['s'],r['z']));ground=float(height(p.x,p.y))
                if z-ground>2:roles['transport'].bar([p.x,p.y,ground],[p.x,p.y,z-.5],.8,'concrete',12)
        bfs=[f for f in layers.get('buildings',[]) if not f['properties'].get('landmark_excluded') and shape(f['geometry']).intersects(clip)]
        building_union=unary_union([shape(f['geometry']) for f in layers.get('buildings',[])])
        for k,f in enumerate(bfs):
            architectures.append((adapter.build if adapter else build)(roles['architecture'],far,f,roads,height,instances,clip))
            if k%100==0:print(name,'buildings',k,'/',len(bfs),flush=True)
        fence_seen=set()
        for ident,yard,parcel in ([] if adapter else yards):
            for poly in polys(parcel):
                coords=list(poly.exterior.coords)
                for a,b in zip(coords,coords[1:]):
                    mid=Point((a[0]+b[0])/2,(a[1]+b[1])/2)
                    if yard.distance(mid)>.1 or roads.outer.distance(mid)<7 or building_union.distance(mid)<.4:continue
                    key=tuple(sorted([tuple(round(v,3) for v in a[:2]),tuple(round(v,3) for v in b[:2])]))
                    if key in fence_seen:continue
                    fence_seen.add(key);length=Point(a).distance(Point(b));n=max(1,math.ceil(length/1.8));p=np.linspace(a,b,n+1)
                    for aa,bb in zip(p,p[1:]):
                        bb=aa+(bb-aa)*.985;za=float(height(*aa));zb=float(height(*bb));d=bb-aa;normal=np.array([-d[1],d[0]])/max(np.linalg.norm(d),1e-9)*.025;panel=Polygon([aa-normal,bb-normal,bb+normal,aa+normal]);roles['architecture'].prism(panel,min(za,zb),max(za,zb)+1.5,'wood');roles['architecture'].bar([*aa,za],[*aa,za+1.6],.065,'wood',4)
        placed,extra=instances_for(layers,roads,height,core,building_union,land,roles['wires'],lidar_crowns(name));instances+=(adapter.place(placed,roads,building_union,clip) if adapter else placed);issues+=extra
        if adapter:adapter.engineer(roles['transport'],roads,clip,instances)
        # Mapped piers and sea walls; no guessed landmark structures.
        for f in layers.get('landcover',[]):
            t=f['properties']['tags'];g=shape(f['geometry'])
            if t.get('man_made')=='pier':
                pg=g if list(polys(g)) else g.buffer(3);pg=pg.intersection(clip);z=max(-18.8,float(height(g.centroid.x,g.centroid.y)));roles['shore'].prism(pg,z-.6,z,'wood')
                for part in polys(pg):
                    for x,y in list(part.exterior.coords)[::3]:roles['shore'].bar([x,y,-23],[x,y,z-.4],.20,'wood',8)
            if t.get('man_made') in ['seawall','breakwater']:
                for line in lines(g):
                    for a,b in zip(list(line.coords),list(line.coords)[1:]):
                        za=float(height(*a));zb=float(height(*b));roles['shore'].quad([(*a,-21),(*b,-21),(*b,zb+.4),(*a,za+.4)],'stone')
        ocean=clip.difference(land);roles['shore'].surface(ocean,-20,'water',25);roles['shore'].surface(lake,lambda x,y:height(x,y)+.015,'water',10)
        # A 2 m boundary ring retains the near grid; only the interior is coarse.
        interior=core.buffer(-2,join_style=2);far_ground=landcore.difference(drive).difference(sidewalk)
        for area,fn,mat in [(far_ground,roads.z,'lawn'),(drive,roads.pavement_z,'asphalt'),(sidewalk,roads.sidewalk_z,'concrete')]:
            far.surface(area.intersection(interior).simplify(1.2 if adapter else .4,preserve_topology=True),fn,mat,40 if adapter else 25);far.surface(area.difference(interior),fn,mat,2)
        far.surface(ocean,-20,'water',50)
        grass=[mapping_poly for mapping_poly in [shapely.geometry.mapping(lawn.difference(building_union).difference(PROTECTED))] if mapping_poly]
    else:grass=[]
    # The ground grid holds the canonical ground interpolation (including a protected square, when one is configured).
    axisx=np.arange(bounds[0],bounds[2]+1,2.);axisy=np.arange(bounds[1],bounds[3]+1,2.);gx,gy=np.meshgrid(axisx,axisy);gz=roads.z(gx,gy).astype('<f4')
    gz.tofile(folder/'ground.f32');valid=shapely.contains_xy(land,gx,gy).astype('u1');valid.tofile(folder/'ground-land.u8')
    meshes={}
    if adapter and hasattr(adapter,'cut_meshes'):adapter.cut_meshes(roles,far)
    for role,m in roles.items():
        if m.parts:meshes[role]=m.write(folder/(role+'.glb.gz'))
    if far.parts:meshes['far']=far.write(folder/'far.glb.gz')
    # Retire this generator's former role files after writing replacements: uncompressed ones always, and compressed
    # ones of roles this run did not write. A package staged from an older version (a4_packages.stage copies it) would
    # otherwise keep, say, paint for roads the tile no longer has, and later stages would read it as this run's.
    for role in list(roles)+['far']:
        for old in [folder/(role+'.glb')]+([folder/(role+'.glb.gz')] if role not in meshes else []):
            if old.exists():old.unlink()
    graph=roads.graph(clip)
    if adapter and hasattr(adapter,'cuts'):graph=adapter.cuts.graph(graph,clip)
    write_json(folder/'roads.json.gz',graph);write_json(folder/'instances.json.gz',instances)
    write_json(folder/'landmarks.json',[f for f in layers.get('landmarks',[]) if shape(f['geometry']).intersects(core)],True);write_json(folder/'grass.geojson',{'type':'FeatureCollection','features':[{'type':'Feature','properties':{'surface':'lawn'},'geometry':g} for g in grass]})
    write_json(folder/'architecture.json.gz',architectures);write_json(folder/'exceptions.json',roads.issues+issues,True)
    stats={'seconds':round(time.time()-started,3),'meshes':meshes,'near_triangles':sum(v['triangles'] for k,v in meshes.items() if k!='far'),'far_triangles':meshes.get('far',{}).get('triangles',0),'instances':dict(collections.Counter(i['asset'] for i in instances)),'building_count':len(architectures),'road_count':len(graph['roads']),'exception_count':len(roads.issues+issues)}
    manifest={'schema':'citybuild-city-package/1','tile':name,'ij':[i,j],'bounds_enu_m':bounds,'origin_enu_m':origin,'mesh_axes':'glTF X=east,Y=up,Z=south; positions local to origin','mesh_compression':'gzip; decompress to standard glTF 2.0 GLB before import','protected_square_m':[-PROT,-PROT,PROT,PROT] if PROT>0 else None,'near_roles':[r for r in meshes if r!='far'],'far':'far.glb.gz' if 'far' in meshes else None,'source_sha256':sha(DATA/'Tiles'/(name+'.json.gz')),'ground':{'file':'ground.f32','land_mask':'ground-land.u8','width':251,'height':251,'spacing_m':2,'row_direction':'south to north','dtype':'little-endian float32','sample_axes':'global east,north; heights up minus 20 m datum','origin_enu_m':origin},'stats':stats,'empty_reason':'protected original world' if clip.is_empty else None,'budgets':{'near_target_triangles':1500000,'far_target_triangles':20000},'files':sorted([p.name for p in folder.iterdir() if p.is_file() and p.name!='manifest.json'])}
    if generator_digest()!=IMPORTED_GENERATOR_DIGEST:raise RuntimeError('Generator source changed during this run; rerun the tile before accepting it')
    manifest['generator_sha256']=IMPORTED_GENERATOR_DIGEST;manifest['legacy_terrain_sha256']=sha_or_none(LEGACY_TERRAIN) if PROT>0 else None;manifest['elevation_sha256']=sha(DATA/'elevation-cm.npy')
    if adapter:adapter.finish(folder,manifest,architectures,roads,instances)
    write_json(folder/'manifest.json',manifest,True);print('DONE',name,stats,flush=True)
    return stats
if __name__=='__main__':
    p=argparse.ArgumentParser();group=p.add_mutually_exclusive_group(required=True);group.add_argument('--tile');group.add_argument('--pilot',action='store_true');group.add_argument('--all',action='store_true');p.add_argument('--output-root',type=Path);a=p.parse_args()
    names=[a.tile] if a.tile else pilot() if a.pilot else [t['id'] for t in read_json(DATA/'index.json')['tiles']]
    write_json((a.output_root or ART)/'palette.json',{'schema':'citybuild-city-palette/1','materials':{k:{'base_color_linear':c,'roughness':r} for k,(c,r) in PALETTE.items()}},True)
    for name in names:generate(name,a.output_root)

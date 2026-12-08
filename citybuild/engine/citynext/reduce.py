"""Normalize public snapshots, reconcile attributes, and spatially partition the city."""
import argparse, collections, math, os, re, time
import numpy as np
from PIL import Image
import shapely
from shapely import affinity
from shapely.geometry import shape, mapping, Point, Polygon, LineString, box
from shapely.ops import polygonize, unary_union, transform
from shapely.strtree import STRtree
from common import *

def project(g):
    g=transform(lambda x,y,z=None:((np.asarray(x)-LON)*EAST,(np.asarray(y)-LAT)*NORTH),g)
    return shapely.set_precision(shapely.make_valid(g),.001)
def polygons(g):
    if g.is_empty:return
    if g.geom_type=='Polygon':yield g
    elif hasattr(g,'geoms'):
        for p in g.geoms:yield from polygons(p)
def lines(g):
    if g.geom_type=='LineString':yield g
    elif hasattr(g,'geoms'):
        for p in g.geoms:yield from lines(p)
def number(v,default=None):
    try:
        s=str(v);n=float(re.search(r'-?\d+(?:\.\d+)?',s).group())
        if 'ft' in s or "'" in s:n*=.3048
        return n if math.isfinite(n) else default
    except (ValueError,TypeError,AttributeError):return default
def civic_rows(name):
    """Rows of a city portal dataset; none when the city config has no such dataset (cities without a civic portal
    build from OpenStreetMap, Overture and the lidar survey)."""
    folder=RAW/'civic'/name
    if name not in CONFIG.get('sources',{}).get('civic',{}).get('datasets',{}) and not (folder/'complete.json').exists():return
    meta=read_json(folder/'complete.json');n=0
    for p in sorted(folder.glob('[0-9]*.json')):
        if not p.stem.isdigit():continue
        for r in read_json(p):n+=1;yield r
    assert n==meta['count'],(name,n,meta['count'])
def osm_geometry(e):
    try:
        if e['type']=='node':return Point(xy(e['lon'],e['lat']))
        if e['type']=='way':
            pts=[xy(p['lon'],p['lat']) for p in e.get('geometry',[]) if p]
            if len(pts)<2:return None
            if pts[0]==pts[-1] and len(pts)>3 and e.get('tags',{}).get('area')!='no' and not ('highway' in e.get('tags',{}) and e['tags'].get('area')!='yes'):
                return shapely.make_valid(Polygon(pts))
            return LineString(pts)
        outer=[];inner=[];route=[]
        for m in e.get('members',[]):
            pts=[xy(p['lon'],p['lat']) for p in m.get('geometry',[]) if p]
            if len(pts)>1:
                line=LineString(pts);route.append(line)
                (inner if m.get('role')=='inner' else outer).append(line)
        if e.get('tags',{}).get('type') in ('multipolygon','boundary'):
            o=unary_union(list(polygonize(unary_union(outer))))
            if inner:o=o.difference(unary_union(list(polygonize(unary_union(inner)))))
            return o
        return unary_union(route)
    except Exception:return None

def elevation():
    # Centimetres over the datum, -32768 for no data. int16 holds 327.67 m either side of the datum, enough for San
    # Francisco; a city with higher ground (the East Bay hills reach 580 m) is stored as int32. No sample is dropped
    # or wrapped for being high.
    x0,y0,x1,y1=BOUNDS;out=np.full(((y1-y0)//2+1,(x1-x0)//2+1),-32768,dtype='<i4');deltas=[]
    for p in sorted((RAW/'elevation').glob('*.tif')):
        x,y=map(int,re.match(r'x(-?\d+)_y(-?\d+)',p.stem).groups());a=np.flipud(np.asarray(Image.open(p),dtype=np.float64))
        valid=(a>-300)&(a<9000)&np.isfinite(a);cm=np.where(valid,np.rint((a-DATUM)*100),-32768).astype('<i4');ny,nx=cm.shape;j=(y-y0)//2;i=(x-x0)//2
        old=out[j:j+ny,i:i+nx];both=(old!=-32768)&valid
        if both.any():deltas.append(float(np.max(np.abs(old[both].astype(float)-cm[both])))/100)
        # First canonical sample wins. All tile edges later reference this same mosaic.
        old[old==-32768]=cm[old==-32768]
    lo=int(out.min(initial=32767,where=out!=-32768));hi=int(out.max())
    if lo>=-32767 and hi<=32767:out=out.astype('<i2')
    # Replaced atomically: a generator reading the old grid keeps it.
    DATA.mkdir(exist_ok=True);tmp=DATA/'elevation-cm.tmp.npy';np.save(tmp,out,allow_pickle=False);os.replace(tmp,DATA/'elevation-cm.npy')
    service=DATA/'elevation-cm.service.npy'
    if service.exists():
        # lidar_ground.py starts from its copy of the grid it merged into; that grid is gone, so the merge is made again.
        service.unlink();print('ELEVATION: new grid; the lidar ground merge of the old one is dropped (run `citybuild lidar --ground` again)',flush=True)
    write_json(DATA/'elevation.json',{'bounds_m':BOUNDS,'spacing_m':2,'shape':list(out.shape),'dtype':'little-endian '+str(out.dtype),'nodata':-32768,'datum_m':DATUM,'valid_samples':int((out!=-32768).sum()),'total_samples':out.size,'raw_overlap_max_difference_m':max(deltas,default=0),'source':SERVICE,'note':'2 m sampling is not a claim of native source resolution; see independent EPQS checks.'},True)
    print('ELEVATION',out.shape,str(out.dtype),int((out!=-32768).sum()),flush=True)

DOMAIN=CONFIG.get('domain',{})
# Named places to record as landmarks: {name, lat, lon, radius_m, bridge?, reserve?}. A reserved landmark's buildings
# (or a bridge's deck roads) are left out of generated tiles for a bespoke model; by default nothing is reserved.
LANDMARKS=CONFIG.get('landmarks',[])
def _matches(rule,t,g):
    """A bridge rule from the config's domain.bridges against one OSM way: tags and an optional longitude limit."""
    text=t.get('name','')+' '+t.get('bridge:name','')
    if rule.get('highway')=='*' and not t.get('highway'):return False
    if rule.get('highway') not in (None,'*') and t.get('highway')!=rule['highway']:return False
    if rule.get('bridge') and t.get('bridge')!=rule['bridge']:return False
    if rule.get('name_contains') and rule['name_contains'] not in text:return False
    if rule.get('bridge_name_contains') and rule['bridge_name_contains'] not in t.get('bridge:name',''):return False
    if rule.get('west_of_lon') is not None and not g.centroid.x<xy(rule['west_of_lon'],LAT)[0]:return False
    if rule.get('east_of_lon') is not None and not g.centroid.x>xy(rule['east_of_lon'],LAT)[0]:return False
    return True

def coastline_islands(pieces,shore,frame,mainland=None):
    """The pieces the coastline itself marks as land, besides the mainland: OpenStreetMap draws natural=coastline with
    land on its left, so a point 5 cm left of a coastline segment lies in a land piece and one 5 cm right of it in
    water. A piece counts when every segment along it agrees (never water on any side) and it does not touch the frame
    (a piece cut by the frame is another mainland, left to the seed). shore: the coastline ways' points in drawn order."""
    left=[];right=[]
    for pts in shore:
        p=np.asarray(pts,float)
        if len(p)<2:continue
        d=p[1:]-p[:-1];n=np.hypot(d[:,0],d[:,1]);ok=n>.5;mid=(p[1:]+p[:-1])[ok]/2;off=np.column_stack([-d[ok,1],d[ok,0]])/n[ok,None]*.05
        left.append(mid+off);right.append(mid-off)
    if not left:return []
    tree=STRtree(pieces);sides=collections.defaultdict(set)
    for side,points in [(1,np.concatenate(left)),(-1,np.concatenate(right))]:
        point,piece=tree.query(shapely.points(points),predicate='within')
        for i in np.unique(piece):sides[int(i)].add(side)
    return [pieces[i] for i,s in sorted(sides.items()) if s=={1} and pieces[i] is not mainland and not pieces[i].intersects(frame.exterior)]

def normalize():
    start=time.time();bounds=box(*BOUNDS);elements={}
    for p in sorted((RAW/'osm').glob('*.json')):
        if p.name.endswith('.request.json'):continue
        d=read_json(p)
        for e in d.get('elements',[]):
            key=(e['type'],e['id'])
            if key not in elements or len(str(e))>len(str(elements[key])):elements[key]=e
    assert len(elements)>10000,'Incomplete OSM snapshot'
    print('OSM unique',len(elements),flush=True)
    osm=[];coast=[];admin=[];shore=[]
    for key,e in elements.items():
        g=osm_geometry(e)
        if g is None or g.is_empty or not g.intersects(bounds):continue
        g=shapely.set_precision(shapely.make_valid(g),.001)
        t=e.get('tags',{})
        if t.get('natural')=='coastline':
            coast.extend(lines(g.boundary if list(polygons(g)) else g))
            if e['type']=='way':shore.append([xy(p['lon'],p['lat']) for p in e.get('geometry',[]) if p])   # as drawn: land on the left
        if t.get('boundary')=='administrative' and t.get('admin_level')==str(DOMAIN.get('admin_level',6)) and (not DOMAIN.get('admin_names') or t.get('name') in DOMAIN['admin_names']):admin.append(g)
        osm.append((e,g,t))
    # Coastline plus the rectangular frame closes the peninsula at the south.
    pieces=list(polygonize(unary_union([bounds.boundary]+[c.intersection(bounds) for c in coast])))
    seed=Point(*xy(DOMAIN.get('land_lon',LON),DOMAIN.get('land_lat',LAT)))
    mainland=next((g for g in pieces if g.covers(seed)),None)
    if mainland is None:raise RuntimeError('OSM coastline is incomplete or the land seed is in water: cannot invent land coverage')
    extra=[]
    for isl in DOMAIN.get('islands',[]):
        piece=next((g for g in pieces if g.covers(Point(*xy(isl['lon'],isl['lat'])))),None)
        if piece is not None and piece.area<isl.get('max_area_km2',5)*1e6:extra.append(piece)
    if DOMAIN.get('coastline_islands'):
        found=coastline_islands(pieces,shore,bounds,mainland);extra+=found
        print('coastline islands',len(found),'km2',round(sum(g.area for g in found)/1e6,3),flush=True)
    land=unary_union([mainland]+extra)
    if admin:
        # One county (San Francisco) or the union of the cities a config covers together (domain.admin_names).
        a=unary_union(admin)
        if a.covers(seed) or DOMAIN.get('admin_names'):land=land.intersection(a)
    corridors={}
    for rule in DOMAIN.get('bridges',[]):
        ways=[g for e,g,t in osm if _matches(rule,t,g)]
        if not ways:print('WARNING mapped bridge not found in this snapshot:',rule.get('name',rule.get('id')),flush=True);continue
        corridor=unary_union(ways).buffer(rule.get('corridor_m',100));corridors[rule['id']]=corridor
        fall=rule.get('landfall')
        if fall:
            piece=next((g for g in pieces if g.covers(Point(*xy(fall['lon'],fall['lat'])))),None)
            if piece is not None and piece.area<fall.get('max_area_km2',30)*1e6:land=land.union(piece.intersection(corridor.buffer(50)))
    bridges=unary_union(list(corridors.values())) if corridors else Polygon()
    if DOMAIN.get('clip_north_m') is not None:land=land.intersection(box(BOUNDS[0],BOUNDS[1],BOUNDS[2],DOMAIN['clip_north_m']).union(bridges))
    domain=land.union(bridges).intersection(bounds)
    write_json(DATA/'coverage.geojson',{'type':'FeatureCollection','features':[{'type':'Feature','properties':{'role':'land'},'geometry':mapping(land)},{'type':'Feature','properties':{'role':'domain'},'geometry':mapping(domain)}]})
    print('land km2',land.area/1e6,'domain km2',domain.area/1e6,flush=True)
    features=[];ob=[];domain_halo=domain.buffer(120)
    def add(layer,ident,g,props):
        if g is None or g.is_empty or not g.intersects(domain_halo):return
        features.append({'id':ident,'layer':layer,'geometry':mapping(g),'properties':props,'_g':g})
    # A footprint OSM marks as under the ground (a station or platform under a street or plaza), as no building or as one
    # that is gone stands nowhere: it is neither a building of its own nor the tags of a surveyed footprint (osm_rules.py).
    # A negative layer alone does not count here: OSM puts some standing hillside buildings at layer -1 too. Such footprints
    # stay in the search tree, so that ties between the others resolve as before, and are passed over.
    from osm_rules import underground,built,bridge_part
    skipped=collections.Counter();nowhere=set()
    for e,g,t in osm:
        ident=f'osm/{e["type"]}/{e["id"]}'
        if 'building' in t or 'building:part' in t:
            if list(polygons(g)):
                ob.append((ident,g,t));below=underground(t,by_layer=False) or ('' if built(t) else 'not built')
                if below:skipped['osm_left_out: '+below]+=1;nowhere.add(ident)
        if 'highway' in t or ('railway' in t and g.geom_type!='Point'):
            if g.geom_type=='Point':add('controls',ident,g,{'tags':t})
            elif t.get('highway') not in ['proposed','construction','platform']:
                add('roads',ident,g,{'tags':t,'nodes':e.get('nodes',[]),'source':'OSM'})
        if any(k in t for k in ['landuse','natural','leisure','waterway']) or t.get('man_made') in ['pier','breakwater','seawall','embankment']:
            add('landcover',ident,g,{'tags':t})
        if e['type']=='node' and (t.get('amenity') in ['bench','waste_basket','waste_disposal','drinking_water','shelter'] or t.get('emergency')=='fire_hydrant' or t.get('power')=='pole'):
            add('furniture',ident,g,{'tags':t})
        if t.get('name') and any(k in t for k in ['tourism','historic','amenity','leisure','natural','man_made']):add('pois',ident,g,{'name':t['name'],'tags':t})
        if e['type']=='relation' and 'route' in t:add('osm_transit',ident,g,{'tags':t,'member_ids':[m['ref'] for m in e.get('members',[]) if m['type']=='way']})
    # A configured bridge is a model of its own (OpenBuild structures). Inside its corridor, OSM's 3D parts of it (piers,
    # pylons, its towers' legs, struts and portals that start above the water, osm_rules.bridge_part) and the outlines
    # those parts make up (the towers, building:parts=yes) stand nowhere either: as footprints they became solid prisms
    # from the water to the tower top, measured against the deck above. Fort Point and the toll plaza carry no such tags.
    span=[]
    if not bridges.is_empty:
        inside=lambda g:g.intersection(bridges).area>.5*g.area
        part={ident for ident,g,t in ob if ident not in nowhere and bridge_part(t) and inside(g)}
        cover=unary_union([g for ident,g,t in ob if ident in part]) if part else Polygon()
        for ident,g,t in ob:
            if ident in part or (ident not in nowhere and t.get('building:parts')=='yes' and inside(g) and g.intersection(cover).area>.5*g.area):
                skipped['osm_left_out: part of a bridge']+=1;nowhere.add(ident);span.append(g)
    lu=[];lu_by_id={}
    for r in civic_rows('landuse'):
        if 'the_geom' not in r:continue
        g=project(shape(r['the_geom']));props={k:v for k,v in r.items() if k!='the_geom'};pid=r.get('mapblklot')
        if pid:lu_by_id[pid]=props
        else:pid='unkeyed-'+hashlib.sha256(g.wkb).hexdigest()[:16]
        lu.append((g,props));add('parcels','sf/parcel/'+pid,g,props)
    lt=STRtree([g for g,p in lu]);ass={};ass_pts=[]
    for r in civic_rows('assessor'):
        a={k:v for k,v in r.items() if k!='the_geom'};ass[r['parcel_number']]=a
        if r.get('the_geom'):ass_pts.append((project(shape(r['the_geom'])),a))
    at=STRtree([g for g,a in ass_pts]);ot=STRtree([g for ident,g,t in ob]);matched=set();counts=collections.Counter(skipped)
    for ri,r in enumerate(civic_rows('buildings')):
        if 'shape' not in r:continue
        g=project(shape(r['shape']))
        if g.is_empty or not g.intersects(domain):continue
        parcel=r.get('mblr','').removeprefix('SF');l=lu_by_id.get(parcel,{});a=ass.get(parcel,{})
        if not l:
            hits=lt.query(g.representative_point(),predicate='intersects')
            if len(hits):l=lu[int(hits[0])][1]
        if not a and l:a=ass.get(l.get('mapblklot'),{})
        if not a:
            ids=at.query(g,predicate='intersects')
            if len(ids):a=ass_pts[int(ids[0])][1];counts['assessor_spatial']+=1
        tags={};osmid=None;best=0
        for ix in ot.query(g,predicate='intersects'):
            ident,og,t=ob[int(ix)]
            if ident in nowhere:continue
            overlap=g.intersection(og).area
            score=min(overlap/max(g.area,.01),overlap/max(og.area,.01))
            if score>best and score>.5:best=score;tags=t;osmid=ident
        if osmid:matched.add(osmid);counts['osm_matched']+=1
        height=number(tags.get('height'));height_source='OSM height'
        lidar=number(r.get('hgt_median_m'))
        if height is None or not .5<height<450:height=lidar;height_source='DataSF 2010 lidar median'
        floors=number(tags.get('building:levels')) or number(a.get('number_of_stories'))
        year=number(a.get('year_property_built')) or number(tags.get('start_date'))
        if year is not None and not 1750<=year<=2026:year=None
        if floors is not None and not 1<=floors<=100:floors=None
        if height is None or not .5<height<450:height=max(3,(floors or 2)*3.1);height_source='inferred storeys/default'
        use=l.get('landuse') or a.get('use_definition') or tags.get('building') or 'unknown'
        props={'height_m':round(height,2),'height_source':height_source,'lidar_height_m':lidar,'storeys':floors,'year_built':year,'use':use,'residential_type':l.get('restype'),'neighborhood':a.get('assessor_neighborhood'),'parcel_id':parcel,'osm_id':osmid,'name':tags.get('name'),'tags':tags,'footprint_area_m2':round(g.area,2),'attribute_source':'DataSF land-use 2023 / latest assessor roll / OSM'}
        for k in ['height_source','use']:counts[k+':'+str(props[k])]+=1
        if year:counts['year_known']+=1
        if floors:counts['storeys_known']+=1
        add('buildings','sf/building/'+r['sf16_bldgid'],g,props)
        if ri%20000==0:print('buildings',ri,flush=True)
    # Current OSM fills holes in the older city footprint survey, including newer towers.
    civic_buildings=[f for f in features if f['layer']=='buildings'];bt=STRtree([f['_g'] for f in civic_buildings])
    for ident,g,t in ob:
        if ident in matched or ident in nowhere or not g.intersects(domain):continue
        if any(g.intersection(civic_buildings[int(i)]['_g']).area>.5*g.area for i in bt.query(g,predicate='intersects')):continue
        h=number(t.get('height'));floors=number(t.get('building:levels'))
        add('buildings',ident,g,{'height_m':h or max(3,(floors or 2)*3.1),'height_source':'OSM height' if h else 'inferred storeys/default','storeys':floors,'year_built':number(t.get('start_date')),'use':t.get('building','unknown'),'name':t.get('name'),'tags':t,'footprint_area_m2':round(g.area,2),'attribute_source':'OSM'});counts['osm_added']+=1
    for r in civic_rows('trees'):
        if not r.get('longitude') or not r.get('latitude'):counts['trees_no_position']+=1;continue
        g=Point(xy(float(r['longitude']),float(r['latitude'])))
        add('trees','sf/tree/'+r['treeid'],g,{k:v for k,v in r.items() if k not in ['longitude','latitude']})
    for r in civic_rows('stops'):
        if 'latitude' in r and 'longitude' in r:add('stops','sf/stop/'+r['objectid'],Point(xy(float(r['longitude']),float(r['latitude']))),{k:v for k,v in r.items() if k not in ['latitude','longitude']})
    for r in civic_rows('routes'):
        if r.get('shape'):add('transit','sf/route/'+r['objectid'],project(shape(r['shape'])),{k:v for k,v in r.items() if k!='shape'})
    # Overture Maps (overture.py), when fetched: place categories join the pois (shop fronts and signs); footprints
    # from other open datasets join the buildings wherever no mapped footprint already covers a fifth of them.
    from world import _role
    ov=_role('downloads/overture')
    if (ov/'places.json.gz').exists():
        for r in read_json(ov/'places.json.gz')['items']:
            if r.get('status') not in (None,'open') or float(r.get('confidence') or 0)<.5:continue
            add('pois','overture/place/'+r['id'],Point(*r['enu_m']),{'category':r['category'],'source':'Overture Maps places (category only)'})
    if (ov/'buildings.json.gz').exists():
        # The bridges' own parts count as mapped: other datasets' copies of a tower top are no building either.
        mapped=[f['_g'] for f in features if f['layer']=='buildings']+span;mt=STRtree(mapped);added=0
        for r in read_json(ov/'buildings.json.gz')['items']:
            g=shapely.make_valid(shape(r['geometry']))
            if g.is_empty or g.area<12 or any(mapped[int(k)].intersection(g).area>.2*g.area for k in mt.query(g)):continue
            h=r.get('height_m') or (r['floors']*3.2 if r.get('floors') else 3.6 if g.area<60 else 6.2)
            add('buildings','overture/building/'+r['id'],g,{'attribute_source':'Overture Maps ('+str(r['dataset'])+')','footprint_area_m2':round(g.area,1),'height_m':round(float(h),2),
                'height_source':'Overture height' if r.get('height_m') else 'Overture floors x 3.2 m' if r.get('floors') else 'default for an unmapped footprint','name':None,'storeys':r.get('floors'),
                'tags':{'building':'yes','roof:shape':r['roof_shape']} if r.get('roof_shape') else {'building':'yes'},'use':'yes','year_built':None});added+=1
        print('OVERTURE footprints added',added,flush=True)
    landmarks=[];bfs=[f for f in features if f['layer']=='buildings'];bt=STRtree([f['_g'] for f in bfs])
    for spec in LANDMARKS:
        name=spec['name'];lat=spec['lat'];lon=spec['lon'];radius=spec.get('radius_m',60);reserve=bool(spec.get('reserve'))
        # In building id order: the tree's own order differs between GEOS builds, and a landmark's tiles must not change
        # when the same data is prepared again on another machine.
        pt=Point(xy(lon,lat));hits=sorted(bt.query(pt.buffer(radius),predicate='intersects'),key=lambda i:bfs[int(i)]['id'])
        chosen=[]
        for i in hits:
            f=bfs[int(i)];n=(f['properties'].get('name') or '').lower()
            if name.lower() in n or f['_g'].covers(pt) or (radius<=110 and f['_g'].distance(pt)<8):chosen.append(f)
        if spec.get('bridge'):
            if spec['bridge'] not in corridors:continue
            foot=corridors[spec['bridge']].buffer(-60);h=None
        else:
            foot=unary_union([f['_g'] for f in chosen]) if chosen else pt.buffer(radius/2)
            h=max((f['properties']['height_m'] for f in chosen),default=None)
        if foot.is_empty or not foot.intersects(bounds):continue
        if reserve:
            for f in bfs:
                if f['_g'].intersection(foot).area>.15:f['properties']['landmark_excluded']=name
        lm={'id':'landmark/'+name.lower().replace(' ','-'),'name':name,'kind':'bridge' if spec.get('bridge') else 'building','reserve':reserve,'position_m':list(pt.coords)[0],'height_m':h,'height_source':'matched building source' if h else 'not surveyed; bespoke bridge model required','footprint':mapping(foot),'footprint_source':'matched survey' if chosen else 'reserved search area / bridge corridor','building_ids':[f['id'] for f in chosen]}
        landmarks.append(lm);add('landmarks',lm['id'],foot,{k:v for k,v in lm.items() if k!='footprint'})
    write_json(DATA/'landmarks.json',landmarks,True)
    # Keep full geometry in a 100 m halo. Mesh generation clips only after detailing.
    ft=STRtree([f['_g'] for f in features]);tiles=[]
    for j in range(math.floor(BOUNDS[1]/TILE),math.ceil(BOUNDS[3]/TILE)):
      for i in range(math.floor(BOUNDS[0]/TILE),math.ceil(BOUNDS[2]/TILE)):
        core=box(i*TILE,j*TILE,(i+1)*TILE,(j+1)*TILE)
        if not core.intersects(domain):continue
        name=tile_id(i,j);selected=[features[int(k)] for k in ft.query(core.buffer(100),predicate='intersects')];layers=collections.defaultdict(list)
        for f in sorted(selected,key=lambda f:f['id']):layers[f['layer']].append({k:v for k,v in f.items() if k not in ['_g','layer']})
        info={'schema':'citybuild-city-data/1','tile':name,'ij':[i,j],'bounds_m':list(core.bounds),'halo_m':100,'layers':dict(layers)}
        write_json(DATA/'Tiles'/(name+'.json.gz'),info)
        tiles.append({'id':name,'ij':[i,j],'bounds_m':list(core.bounds),'land_area_m2':round(core.intersection(land).area,2),'layers':{k:len(v) for k,v in layers.items()},'pilot':name in pilot()})
    write_json(DATA/'index.json',{'schema':'citybuild-city-index/1','origin_lat':LAT,'origin_lon':LON,'east_constant':EAST,'north_constant':NORTH,'vertical_datum_m':DATUM,'tile_size_m':TILE,'bounds_m':BOUNDS,'land_area_km2':land.area/1e6,'domain_area_km2':domain.area/1e6,'county_boundary_available':bool(admin),'counts':dict(collections.Counter(f['layer'] for f in features)),'merge_counts':dict(counts),'tiles':tiles,'pilot':pilot(),'seconds':round(time.time()-start,2)},True)
    print('REDUCED',len(tiles),'tiles',dict(collections.Counter(f['layer'] for f in features)),flush=True)
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('stage',choices=['elevation','vectors']);a=p.parse_args()
    elevation() if a.stage=='elevation' else normalize()

"""Read-only package cuts and node-ID graph stitching. ENU metres throughout."""
import copy
import numpy as np
import shapely
from shapely.geometry import shape,box,Point,LineString,Polygon,mapping
from shapely.ops import unary_union
from common import *
from mesh import polys,tris

def safe_tris(g):
    # GEOS cannot triangulate a few clipped slivers ("Unable to find a convex corner", em006_np009 under Crissy Field):
    # try again on a copy snapped to 0.1 mm, and leave the sliver out if that fails too.
    try:return list(tris(g))
    except shapely.errors.GEOSException:
        try:return list(tris(shapely.make_valid(shapely.set_precision(g,1e-4))))
        except shapely.errors.GEOSException:return []
class Cuts:
 def __init__(self,core):
    self.packages=[];areas=[];terrain=[]
    for path in sorted((LANDMARKS).glob('*/cut.geojson')):
        doc=read_json(path);features=doc.get('features',[doc] if doc.get('type')=='Feature' else [])
        selected=[f for f in features if shape(f['geometry']).intersects(core)]
        if not selected:continue
        pg=unary_union([shapely.make_valid(shape(f['geometry'])) for f in selected]);manifest=read_json(path.parent/'landmark.json');graph_path=path.parent/'roads.json.gz'
        policies=[f.get('properties',{}).get('terrain_policy','retain terrain') for f in selected]
        terrain_pg=Polygon()
        if any('replace terrain only under' in p.lower() for p in policies):
            # Only the actual upward walking/podium collision projection is owned.
            from drape_markings import triangles
            surfaces=[];cp=path.parent/'surfaces-collision.glb.gz'
            if not cp.exists():raise ValueError('Landmark replacement policy needs surface collision: '+path.parent.name)
            origin=np.asarray(manifest['position_enu_m'])
            for mat,v in triangles(cp):
                v=v+origin;n=np.cross(v[:,1]-v[:,0],v[:,2]-v[:,0]);q=v[n[:,2]>.01]
                if len(q):surfaces.extend(shapely.polygons(q[:,:,:2]))
            terrain_pg=unary_union(surfaces).intersection(pg);terrain.append(terrain_pg)
        elif (path.parent/'terrain-cut.geojson').exists():pass   # N6 Fort Point: the package's terrain-cut.geojson (a3_portals) removes the ground
        elif any(not any(w in p.lower() for w in ['retain','keep']) for p in policies):
            raise ValueError('Unknown landmark terrain policy: '+str(policies))
        # Optional explicit terrain ownership for surveyed open water. Legacy packages
        # without this field keep precisely the existing terrain-removal behaviour.
        explicit=[shape(f['properties']['terrain_exclusion']) for f in selected if f.get('properties',{}).get('terrain_exclusion')]
        if explicit:
            extra=unary_union([shapely.make_valid(g) for g in explicit]).intersection(pg)
            terrain.append(extra);terrain_pg=terrain_pg.union(extra)
        receipt={'id':path.parent.name,'cut':rel(path),'cut_sha256':sha(path),'graph_sha256':sha(graph_path),'manifest_sha256':sha(path.parent/'landmark.json'),'terrain_policy':policies,'terrain_removed_m2':terrain_pg.intersection(core).area,'done':manifest.get('done',False)}
        self.packages.append((receipt,pg,read_json(graph_path)));areas.append(pg)
    self.area=unary_union(areas);self.terrain=unary_union(terrain)
    # Ground handed back under walking surfaces is a union of thousands of collision triangles; snapped to 1 cm it
    # overlays robustly with the lawns and roads (ep001_np011 under Hyde Street Pier failed GEOS without it; 1 mm was not enough).
    if not self.terrain.is_empty:self.terrain=unary_union(list(polys(shapely.set_precision(self.terrain,.01))))
    # A cut whose policy asks for it (N1 Pier 39) clips crossing generated buildings at the cut instead of removing them.
    clips=[]
    for path in sorted((LANDMARKS).glob('*/cut.geojson')):
        doc=read_json(path)
        for f in doc.get('features',[doc] if doc.get('type')=='Feature' else []):
            if 'physically clip crossing generated building' in str(f.get('properties',{}).get('terrain_policy','')).lower() and shape(f['geometry']).intersects(core):clips.append(shapely.make_valid(shape(f['geometry'])))
    self.clip_area=unary_union(clips) if clips else None
 def filter_layers(self,layers):
    out=copy.deepcopy(layers);removed=[]
    for key in ['buildings','trees','furniture','stops']:
        kept=[]
        for f in out.get(key,[]):
            g=shape(f['geometry']);g=shapely.make_valid(g) if not g.is_valid else g;f['geometry']=mapping(g)
            if g.intersects(self.area):
                if key=='buildings' and self.clip_area is not None and g.intersects(self.clip_area):
                    # 5 cm clear of the cut: clipped exactly at it, float slivers along the cut summed past a validator's cut-overlap
                    # limit on dense tiles.
                    rest=g.difference(self.area.buffer(.05));parts=[q for q in getattr(rest,'geoms',[rest]) if q.geom_type=='Polygon' and q.area>=25]
                    if parts and max(q.area for q in parts)>=.25*g.area:
                        f['geometry']=mapping(max(parts,key=lambda q:q.area));removed.append({'layer':key,'id':f['id'],'clipped':True});kept.append(f);continue
                removed.append({'layer':key,'id':f['id']});continue
            kept.append(f)
        out[key]=kept
    return out,removed
 def graph(self,graph,core):
    # City graph is clipped spatially, then explicit source node references make
    # the short boundary-to-node joins. No plan-view intersection creates a join.
    from reduce import lines
    if self.area.is_empty:return graph
    roads=[];joins=[];fragments=[]
    for r in graph['roads']:
        points=np.asarray(r['points_enu_m'])
        if len(points)<2:continue
        line=LineString(points[:,:2]);s=np.r_[0,np.cumsum(np.linalg.norm(np.diff(points[:,:2],axis=0),axis=1))]
        for k,part in enumerate(lines(line.difference(self.area))):
            if part.length<1e-6:continue
            xy=np.asarray(part.coords)[:,:2];station=np.array([line.project(Point(p)) for p in xy]);new=copy.deepcopy(r);new['id']=r['id']+'/cut/'+str(k);new['points_enu_m']=np.column_stack([xy,np.interp(station,s,points[:,2])]).tolist();roads.append(new)
    for receipt,pg,fragment in self.packages:
        name=receipt['id'];included=[]
        for r in fragment['roads']:
            if not LineString(np.asarray(r['points_enu_m'])[:,:2]).intersects(core):continue
            # Include the original immutable fragment once per overlapping tile;
            # stable IDs allow the importer to deduplicate across tile seams.
            new=copy.deepcopy(r);new['landmark_owner']=name;new['runtime_traversal_allowed']=bool(r.get('runtime_traversal_allowed') and receipt['done']);included.append(new)
        for conn in fragment.get('connections',[]):
            node=str(conn['source_node_id']);p=np.asarray(conn['position_enu_m']);way=conn['external_way_id']
            if not core.buffer(.05).covers(Point(p[:2])):continue
            # The reservation owns a wide toll fan. Keep the source connector's
            # actual bends through that owned surface, even when the entire way
            # lies in the cut; never replace it with a straight invented link.
            originals=[r for r in graph['roads'] if r['source_id']==way and node in set(map(str,r['source_node_ids'])) and len(r['points_enu_m'])>1]
            if not originals:continue
            original=min(originals,key=lambda r:min(np.linalg.norm(np.asarray(r['points_enu_m'])[i,:2]-p[:2]) for i in [0,-1]));r=copy.deepcopy(original);q=np.asarray(r['points_enu_m']);end=min([0,-1],key=lambda i:np.linalg.norm(q[i,:2]-p[:2]));distance=float(np.linalg.norm(q[end,:2]-p[:2]));height_error=float(abs(q[end,2]-p[2]))
            if distance>.03:raise ValueError('Source node is not a connector endpoint: '+way)
            r['points_enu_m'][end]=p.tolist();r['landmark_surface_connector']=name;r['cut_owned_length_m']=LineString(q[:,:2]).intersection(pg).length
            roads=[a for a in roads if a['source_id']!=way];roads.append(r)
            r.setdefault('endpoint_node_ids',{})['start' if end==0 else 'end']=node
            linked=[a['id'] for a in included if node in set(map(str,a['source_node_ids']))]
            joins.append({'source_node_id':node,'city_road_id':r['id'],'landmark_road_ids':linked,'landmark':name,'position_enu_m':p.tolist(),'cut_connector_length_m':r['cut_owned_length_m'],'source_node_xy_error_m':distance,'prejoin_height_delta_m':height_error,'runtime_traversal_allowed':bool(receipt['done'] and linked)})
        fragments.extend(included)
    graph['roads']=roads+fragments;graph['landmark_connections']=joins;graph['landmark_packages']=[r for r,_,_ in self.packages]
    return graph

def trim_mesh(mesh,area):
    """Subtract a polygonal vertical extrusion, interpolating position/UVs.
    Verticals use their wall-plane (along,up), never a zero-area XY polygon.
    """
    if area.is_empty:return
    lo=np.array(area.bounds[:2]);hi=np.array(area.bounds[2:]);new={};original_clip=mesh.clip
    for material,parts in list(mesh.parts.items()):
        a=np.concatenate(parts).reshape(-1,3,10);p=a[:,:,:3][:,:,[0,2,1]]*np.array([1,-1,1])+mesh.origin
        mask=(p[:,:,:2].max(axis=1)>=lo).all(axis=1)&(p[:,:,:2].min(axis=1)<=hi).all(axis=1);keep=[a[~mask].reshape(-1,10)];made=[]
        for t,xyz in zip(a[mask],p[mask]):
            cross=np.cross(xyz[1]-xyz[0],xyz[2]-xyz[0]);vertical=abs(cross[2])<1e-8
            if vertical:
                pair=max([(0,1),(1,2),(0,2)],key=lambda ab:np.linalg.norm(xyz[ab[0],:2]-xyz[ab[1],:2]));start=xyz[pair[0],:2];d=xyz[pair[1],:2]-start;length=np.linalg.norm(d)
                if length<1e-8:continue
                d/=length;uv=np.column_stack([(xyz[:,:2]-start)@d,xyz[:,2]]);line=LineString([start,start+d*length]);hit=line.intersection(area)
                from reduce import lines
                cutters=[box(*[min(line.project(Point(c)) for c in l.coords),float(xyz[:,2].min()-1),max(line.project(Point(c)) for c in l.coords),float(xyz[:,2].max()+1)]) for l in lines(hit) if l.length>1e-7]
                clipped=Polygon(uv).difference(unary_union(cutters)) if cutters else Polygon(uv)
            else:uv=xyz[:,:2];clipped=Polygon(uv).difference(area)
            if clipped.is_empty:continue
            if clipped.equals(Polygon(uv)):keep.append(t);continue
            matrix=np.column_stack([uv[1]-uv[0],uv[2]-uv[0]])
            for tri in safe_tris(clipped):
                w=np.linalg.solve(matrix,(tri-uv[0]).T).T;weights=np.column_stack([1-w.sum(axis=1),w]);v=weights@t
                cr=np.cross(v[1,:3]-v[0,:3],v[2,:3]-v[0,:3])
                if np.dot(cr,v[0,3:6])<0:v=v[::-1]
                made.append(v.astype('<f4'))
        if made:keep.append(np.concatenate(made))
        new[material]=[np.concatenate(keep).reshape(-1,10)]
    mesh.parts.clear();mesh.parts.update(new)

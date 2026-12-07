"""Tile generation core: one tile package from the prepared data, the facade kit and the style plan."""
import argparse,time,collections,hashlib
import numpy as np
import shapely
from shapely.strtree import STRtree
from shapely.geometry import shape
from common import *
from a2_architecture import Assemblies,register_palette
from a2_streets import GradedRoads,reconcile,engineering,parking_slots
from mesh import PALETTE
TRIALS=CONFIG.get('trial_tiles') or ['ep000_np001','em012_nm002','ep004_np007','em002_np003']
FILES=['generate.py','common.py','height.py','mesh.py','roads.py','buildings.py','a2_generate.py','a2_kit.py','a2_architecture.py','a2_streets.py','stitch_legacy.py','drape_markings.py','finalize_graph.py','a3_parts.py','a3_landmarks.py','a3_cache.py']
def digest():return hashlib.sha256(b''.join((CODE/p).read_bytes() for p in FILES)).hexdigest()
def safe_root(p):
    p=Path(p).resolve();allowed=(NEXT).resolve()
    if p!=allowed and allowed not in p.parents:raise ValueError('Tile output must stay under the workspace city/ folder: '+str(allowed))
    return p
class Surface:
 def __init__(self,path,origin=(0,0,0)):
    from drape_markings import triangles
    chunks=[]
    for mat,v in triangles(path) if Path(path).exists() else []:
        if mat!='asphalt':continue
        normal=np.cross(v[:,1]-v[:,0],v[:,2]-v[:,0]);chunks.append(v[normal[:,2]>.01])
    self.origin=np.array(origin);v=(np.concatenate(chunks) if chunks else np.empty((0,3,3)))+self.origin;n=np.cross(v[:,1]-v[:,0],v[:,2]-v[:,0]);self.slope=-n[:,:2]/n[:,2,None];self.constant=v[:,0,2]-(v[:,0,:2]*self.slope).sum(axis=1);self.tree=STRtree(shapely.polygons(v[:,:,:2]))
 def __call__(self,xy):
    xy=np.asarray(xy);pairs=self.tree.query(shapely.points(xy),predicate='dwithin',distance=.00005);z=np.full(len(xy),np.nan)
    for ix,j in pairs.T:z[ix]=self.slope[j]@xy[ix]+self.constant[j]
    return z
def seat_instances(folder,origin,instances):
    """Props were placed on the road-field estimate; the exported terrain/transport triangles can differ on
    slopes, kerbs and tree wells (props floated up to 1 m or sank 0.5 m). Snap each base to the delivered top
    surface directly below it, choosing the surface nearest the estimate and moving at most 2 m."""
    from drape_markings import triangles
    v=[]
    for role in ['terrain','transport']:
        path=Path(folder)/(role+'.glb.gz')
        if not path.exists():continue
        for mat,t in triangles(path):
            n=np.cross(t[:,1]-t[:,0],t[:,2]-t[:,0]);v.append(t[n[:,2]>.05*np.linalg.norm(n,axis=1)])
    if not v:return 0
    v=np.concatenate(v)+np.asarray(origin);tree=STRtree(shapely.polygons(v[:,:,:2]));moved=0
    for r in instances:
        x,y,z=r['position_enu_m'];best=None
        for j in tree.query(shapely.points(x,y)):
            a,b,c=v[j];d=(b[1]-c[1])*(a[0]-c[0])+(c[0]-b[0])*(a[1]-c[1])
            if abs(d)<1e-12:continue
            l1=((b[1]-c[1])*(x-c[0])+(c[0]-b[0])*(y-c[1]))/d;l2=((c[1]-a[1])*(x-c[0])+(a[0]-c[0])*(y-c[1]))/d;l3=1-l1-l2
            if min(l1,l2,l3)<-1e-6:continue
            h=l1*a[2]+l2*b[2]+l3*c[2]
            if best is None or abs(h-z)<abs(best-z):best=h
        if best is not None and .01<abs(best-z)<=2:r['position_enu_m'][2]=round(float(best),4);r['seated_on']='delivered terrain/transport top surface';moved+=1
    return moved

class Adapter:
 road_type=GradedRoads
 def inputs(self,data,core):
    from a3_landmarks import Cuts
    self.cuts=Cuts(core);layers,self.cut_exclusions=self.cuts.filter_layers(data['layers']);self.tile=data['id'] if 'id' in data else tile_id(*data['ij']);return layers
 def prepare(self,roads,layers,core,mesh):
    roads.a3_buildings=layers.get('buildings',[]);roads.a3_pois=layers.get('pois',[]);roads.set_buildings(layers);self.assemblies=Assemblies(core.difference(self.cuts.area),mesh,roads);from a2_architecture import lidar_roofs,aerial_roofs;self.assemblies.lidar=lidar_roofs(self.tile);self.assemblies.aerial=aerial_roofs(self.tile);pois=[shape(f['geometry']).representative_point() for f in layers.get('pois',[]) if f.get('geometry')];self.assemblies.poi_tree=STRtree(pois) if pois else None;self.initial_digest=digest()
 def cut_meshes(self,roles,far):
    from a3_landmarks import trim_mesh
    for key,mesh in roles.items():trim_mesh(mesh,self.cuts.terrain if key=='terrain' else self.cuts.area)
    # Far terrain is retained; only architecture/road materials are cut.
    if not self.cuts.area.is_empty:
        from mesh import Mesh
        details=Mesh('far-cut',far.clip,far.origin,far.protect)
        for mat in list(far.parts):
            if mat not in ['lawn','earth','water','sand']:details.parts[mat]=far.parts.pop(mat)
        trim_mesh(details,self.cuts.area)
        for mat,parts in details.parts.items():far.parts[mat].extend(parts)
 def build(self,*args):return self.assemblies.build(*args)
 def place(self,*args):
    from shapely.geometry import Point
    records=reconcile(*args);return [r for r in records if not self.cuts.area.intersects(Point(r['position_enu_m'][:2]).buffer(8 if r['asset'].startswith('tree') else 3))]
 def engineer(self,*args):return engineering(*args)
 def finish(self,folder,m,architectures,roads,instances):
    a=self.assemblies;kit=a.catalogue;write_json(folder/'kit-instances.json.gz',a.records);write_json(folder/'foundations.json.gz',a.foundation);write_json(folder/'entries.json.gz',a.entries);write_json(folder/'engineering.json.gz',roads.engineering);write_json(folder/'placement-exclusions.json',roads.prop_exclusions)
    write_json(folder/'landmark-cuts.json',{'packages':[r for r,_,_ in self.cuts.packages],'omissions':self.cut_exclusions},True);write_json(folder/'facade-exposure.json.gz',a.edges)
    ramps=[{k:v.tolist() if isinstance(v,np.ndarray) else v for k,v in r.items()} for r in roads.garage_ramps];write_json(folder/'driveways.json.gz',ramps)
    m['stats']['props_reseated']=seat_instances(folder,m['origin_enu_m'],instances);write_json(folder/'instances.json.gz',instances)
    slots=parking_slots(roads,a.core,instances,Surface(folder/'transport.glb.gz',m['origin_enu_m']));write_json(folder/'parking-slots.json.gz',slots)
    expanded=sum(kit['assets'][r['asset']]['lods'][0]['triangles'] for r in a.records);m['stats']['kit_triangles_lod0']=expanded;m['stats']['near_with_kit_triangles']=m['stats']['near_triangles']+expanded;m['stats']['kit_instances']=len(a.records);m['stats']['styles']=dict(collections.Counter(x['archetype'] for x in architectures));m['stats']['schemes']=dict(collections.Counter(x.get('scheme_name','omitted') for x in architectures));m['stats']['kit_parts']=dict(collections.Counter(x['asset'] for x in a.records));m['stats']['parking_slots']=len(slots)
    m['schema']='citybuild-city-next/3';m['kit_catalogue']='../Kit/catalogue.json';m['kit_catalogue_sha256']=sha(NEXT/'Kit/catalogue.json');m['a2_generator_sha256']=self.initial_digest;m['style_plan_sha256']=sha(DATA/'a2-style-plan.json.gz');m['files']=sorted([r+'.glb.gz' for r in m['stats']['meshes']]+['ground.f32','ground-land.u8','roads.json.gz','instances.json.gz','landmarks.json','grass.geojson','architecture.json.gz','exceptions.json','kit-instances.json.gz','foundations.json.gz','entries.json.gz','engineering.json.gz','placement-exclusions.json','driveways.json.gz','parking-slots.json.gz','landmark-cuts.json','facade-exposure.json.gz']);m['external_library_budget']='separate dependency: CityLibrary catalogue'
    if self.initial_digest!=digest():raise RuntimeError('A2 generator changed during run')

def run(tile,output_root):
    from generate import generate
    from stitch_legacy import stitch
    from drape_markings import project
    from finalize_graph import finalize
    root=safe_root(output_root);register_palette();start=time.time();adapter=Adapter();generate(tile,root,adapter);stitch(tile,root);project(tile,root);finalize(tile,root)
    graph_path=root/tile/'roads.json.gz';graph=read_json(graph_path);built={r['id'] for r in adapter.assemblies.roads.engineering if r['type']=='mapped_stairs'}
    for r in graph['roads']:
        if r['class']=='steps' and any(r['id']==ident or r['id'].startswith(ident+'/clip/') for ident in built):r['geometry_review_reason']='Individual treads, landings and rails exported; runtime collision/traversal unverified'
    write_json(graph_path,graph)
    path=root/tile/'manifest.json';m=read_json(path);m['graph_finalization']['output_sha256']=sha(graph_path);m['stats']['near_with_kit_triangles']=m['stats']['near_triangles']+m['stats']['kit_triangles_lod0'];m['stats']['seconds_with_finishing']=round(time.time()-start,3);m['payload_sha256']={f:sha(root/tile/f) for f in m['files']};write_json(path,m,True)
    write_json(root/'palette.json',{'schema':'citybuild-city-palette/2','materials':{k:{'base_color_linear':c,'roughness':r} for k,(c,r) in PALETTE.items()}},True)
    from a3_cache import fingerprint
    from a3_budget import limit
    m['cache']=fingerprint(tile,{r['asset'] for r in adapter.assemblies.records});m['accepted']=False;m['budgets']['near_cap_triangles']=limit(tile);m['budgets']['exception']=limit(tile)>1500000;write_json(path,m,True)
    print('A2 FINISHED',tile,m['stats']['seconds_with_finishing'],'seconds',m['stats']['near_with_kit_triangles'],'near with kit',m['stats']['far_triangles'],'far',flush=True)
    if m['stats']['near_with_kit_triangles']>limit(tile) or m['stats']['far_triangles']>20000:raise ValueError('Trial triangle budget exceeded; package retained for diagnosis, not accepted')
    return m
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--tile',required=True);p.add_argument('--output-root',type=Path,default=NEXT);a=p.parse_args();run(a.tile,a.output_root)

"""Local-origin landmark construction and package contract; no city writes."""
import sys
sys.dont_write_bytecode=True
from pathlib import Path
import json,gzip,math,time,os
import numpy as np
from shapely.geometry import shape,Polygon,box,mapping,Point
from shapely.ops import unary_union
from m2_geometry import Builder,texture_payload,panel,arch,arch_trim
from prepare import ROOT,read,save,sha
from common import DATA,STREETLIB,rel
from mesh import Mesh,PALETTE,tris,polys
from height import Height
H=Height()
def priority():
 if os.name=='nt':
  import ctypes;ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(),0x4000)
def source_tiles(bounds):
 out={};receipts=[]
 for tile in read(DATA/'index.json')['tiles']:
  if not box(*tile['bounds_m']).intersects(box(*bounds)):continue
  p=DATA/'Tiles'/(tile['id']+'.json.gz');d=read(p);receipts.append({'file':rel(p),'sha256':sha(p)})
  for name,fs in d['layers'].items():
   dst=out.setdefault(name,{})
   for f in fs:
    if shape(f['geometry']).intersects(box(*bounds)):dst[f['id']]=f
 return {k:list(v.values()) for k,v in out.items()},receipts

class Model(Builder):
 def __init__(self,name,origin,folder,right=(1,0),along=(0,1)):
  self.origin=np.array(origin,float);self.right=np.array(right,float);self.along=np.array(along,float);self.folder=Path(folder);self.m=Mesh(name,origin=origin);self.counts={}
 def world(self,p):
  p=np.asarray(p,float);q=p[:,:1]*self.right+p[:,1:2]*self.along+self.origin[:2];return np.column_stack([q,p[:,2]+self.origin[2]])
 def local(self,p):
  p=np.asarray(p,float);q=p[:,:2]-self.origin[:2];return np.column_stack([q@self.right,q@self.along])
 def ground(self,x,y):q=self.world([[x,y,0]])[0];return H(q[0],q[1])-self.origin[2]
 def faces(self,vertices,faces,mat='stone'):
  p=self.world(vertices);ix=np.asarray(faces,int);v=p[ix];cr=np.cross(v[:,1]-v[:,0],v[:,2]-v[:,0]);size=np.linalg.norm(cr,axis=1);good=size>1e-8;v=v[good];n=cr[good]/size[good,None]
  if not len(v):return
  vv=v-self.origin;axes=np.argmax(abs(n),axis=1);uv=np.empty((len(v),3,2))
  for a,pair in enumerate([(1,2),(0,2),(0,1)]):
   mask=axes==a;uv[mask]=vv[mask][:,:,pair]/3
  p=vv[:,:,[0,2,1]]*np.array([1,1,-1]);n=n[:,[0,2,1]]*np.array([1,1,-1]);nn=np.repeat(n[:,None,:],3,axis=1)
  self.m.parts[mat].append(np.concatenate([p,nn,uv,uv],axis=2).astype('<f4').reshape(-1,10))
 def tube(self,points,r,mat='metal',sides=8):
  p=np.asarray(points,float)
  if len(p)<2:return
  # Segment-built cylinders avoid the fixed-axis singularity of the bridge kit.
  for a,b in zip(p,p[1:]):
   d=b-a;length=np.linalg.norm(d)
   if length<1e-6:continue
   d/=length;axis=np.eye(3)[np.argmin(abs(d))];u=np.cross(d,axis);u/=np.linalg.norm(u);v=np.cross(d,u);ang=np.arange(sides)*2*math.pi/sides
   ring=r*(u[None,:]*np.cos(ang)[:,None]+v[None,:]*np.sin(ang)[:,None]);verts=np.concatenate([a+ring,b+ring]);f=[]
   for k in range(sides):j=(k+1)%sides;f.extend([(k,j,j+sides),(k,j+sides,k+sides)])
   for k in range(1,sides-1):f.extend([(0,k+1,k),(sides,sides+k,sides+k+1)])
   self.faces(verts,f,mat)
 def surface(self,g,z,mat='concrete',step=None):
  if g.is_empty:return
  if step:
   x0,y0,x1,y1=g.bounds
   for y in np.arange(math.floor(y0/step)*step,y1,step):
    for x in np.arange(math.floor(x0/step)*step,x1,step):
     cell=g.intersection(box(x,y,x+step,y+step))
     if not cell.is_empty:self.surface(cell,z,mat)
   return
  for t in tris(g):self.faces([(*q,z(*q) if callable(z) else z) for q in t],[[0,1,2]],mat)
 def shell(self,g,z0,z1,mat='stone'):
  for p in polys(g):
   from shapely.geometry.polygon import orient
   p=orient(p,1)
   for ring in [p.exterior]+list(p.interiors):
    ps=list(ring.coords)
    for a,b in zip(ps,ps[1:]):self.quad([(*a,z0),(*b,z0),(*b,z1),(*a,z1)],mat)
   self.surface(p,z1,mat)
   for t in tris(p):self.faces([(*q,z0) for q in t],[[2,1,0]],mat)
 def lathe(self,profile,mat='stone',sides=64,center=(0,0)):
  p=[(center[0]+r*math.cos(t),center[1]+r*math.sin(t),z) for r,z in profile for t in np.arange(sides)*math.tau/sides];f=[]
  for j in range(len(profile)-1):
   for k in range(sides):a=j*sides+k;b=j*sides+(k+1)%sides;f.extend([(a,b,b+sides),(a,b+sides,a+sides)])
  self.faces(p,f,mat)
 def write(self,key):
  p=self.folder/(key+'.glb.gz');stats=self.m.write(p);texture_payload(p);stats.update(bytes=p.stat().st_size,sha256=sha(p),file=p.name,uncompressed_bytes=len(gzip.decompress(p.read_bytes())));return stats

class Frame(Model):
 """Per-building modelling axes, sharing the package's buffers and origin."""
 def __init__(self,parent,world_xy,right):
  self.__dict__=parent.__dict__.copy();self.offset=np.array(world_xy)-self.origin[:2];self.right=np.array(right,float);self.right/=np.linalg.norm(self.right);self.along=np.array([-self.right[1],self.right[0]])
 def world(self,p):
  p=np.asarray(p,float);q=p[:,:1]*self.right+p[:,1:2]*self.along+self.origin[:2]+self.offset;return np.column_stack([q,p[:,2]+self.origin[2]])
 def local(self,p):
  p=np.asarray(p,float);q=p[:,:2]-self.origin[:2]-self.offset;return np.column_stack([q@self.right,q@self.along])

def hold_vertices(folder,files,origin,cut,reservation):
 """The cut, and the reservation around it, grown to hold every vertex of the package's files. Facade trim at a corner
 (cornices, string courses) can reach a few centimetres past a 0.5 m mitred cut where the mitre bevels, and a validator
 refuses any vertex outside the cut. Vertices outside are grouped (within 2 m of one another); each group's hull, 3 cm
 out, joins the cut, which keeps its shape everywhere else. Returns (cut, reservation, vertices outside) as mappings."""
 import shapely,landmark_validate as lv
 c=shape(cut);r=shape(reservation);out=[]
 for rec in files.values():
  d,arr=lv.glb(folder/rec['file'])
  for m in d['meshes']:
   for prim in m['primitives']:
    p=arr(prim['attributes']['POSITION']).astype(float);xy=np.column_stack([p[:,0]+origin[0],origin[1]-p[:,2]])
    bad=~shapely.intersects_xy(c.buffer(.002),xy[:,0],xy[:,1])
    if bad.any():out.append(xy[bad])
 if not out:return cut,reservation,0
 pts=np.unique(np.round(np.concatenate(out),3),axis=0);groups=unary_union([Point(q).buffer(1.) for q in pts])
 hulls=[shapely.MultiPoint([q for q in pts if g.contains(Point(q))]).convex_hull.buffer(.03) for g in getattr(groups,'geoms',[groups])]
 c=unary_union([c]+hulls)
 if not r.contains(c):r=unary_union([r,c.buffer(.01)])
 return mapping(c),mapping(r),len(pts)

def export_package(folder,source,build,notes=(),roads=None):
 priority();start=time.perf_counter();folder=Path(folder);folder.mkdir(parents=True,exist_ok=True);files={};origin=source['origin_enu_m'];right=source.get('right_enu',[1,0]);along=source.get('along_enu',[0,1])
 for lod in range(4):
  key='far' if lod==3 else 'lod'+str(lod);m=Model(source['id']+'_'+key,origin,folder,right,along);build(m,lod,'visual');files[key]=m.write(key);print(key,files[key]['triangles'],files[key]['bytes'],flush=True)
 for role,mode in (('collision','collision'),('surfaces_collision','surface')):
  m=Model(source['id']+'_'+role,origin,folder,right,along);build(m,3,mode);files[role]=m.write('surfaces-collision' if mode=='surface' else 'collision')
 g=roads or {'roads':[],'intersections':[],'connections':[],'note':'No vehicle through-route inside this landmark; walking/plaza collision supplied separately.'};(folder/'roads.json.gz').write_bytes(gzip.compress(json.dumps(g,separators=(',',':')).encode(),6,mtime=0))
 # Every vertex inside the cut (hold_vertices): where facade trim reaches past it, the cut and reservation grow just there.
 source['cut'],source['reservation']['footprint'],held=hold_vertices(folder,files,origin,source['cut'],source['reservation']['footprint'])
 cut=source['cut'];save(folder/'cut.geojson',{'type':'FeatureCollection','coordinate_system':'global ENU metres; not RFC7946 longitude/latitude','features':[{'type':'Feature','properties':{'id':source['id'],'omit':['generated_buildings','generated_roads','generated_props'],'terrain_policy':source.get('terrain_policy','Retain underlying terrain; landmark foundations and separate paved collision seat on it.')},'geometry':cut}]})
 a,c=files['lod0']['bounds_gltf_m'];o=origin;bounds=[[o[0]+a[0],o[1]-c[2],o[2]+a[1]],[o[0]+c[0],o[1]-a[2],o[2]+c[1]]]
 manifest={'schema':'citybuild-landmark/1','id':source['id'],'name':source['name'],'done':False,'status':'Awaiting exported-geometry and capture review','reservation_id':source['reservation']['id'],'reservation_footprint':source['reservation']['footprint'],'reservation_note':(source.get('reservation_note') or '')+f' The cut and reservation grow to hold {"1 vertex" if held==1 else str(held)+" vertices"} that reached past them (facade trim at a corner, as a rule).' if held else source.get('reservation_note'),'position_enu_m':origin,'heading_degrees_enu':math.degrees(math.atan2(along[1],along[0])),'mesh_heading_degrees_enu':0,'placement_note':'GLB X east,Y up,Z south; local to position_enu_m, already oriented. Do not apply heading twice.','bounds_enu_m':bounds,'files':files,'triangles_per_lod':{k:v['triangles'] for k,v in files.items()},'materials':{k:{'base_color_linear':v[0],'roughness':v[1]} for k,v in PALETTE.items() if any(k in files[x]['materials'] for x in ('lod0','lod1','lod2','far'))},'sources':source['sources'],'source_dimensions':source.get('dimensions',[]),'authored_dimensions':source.get('authored_dimensions',{}),'foundation_samples':source.get('foundation_samples',[]),'road_fragment':'roads.json.gz','cut':'cut.geojson','limitations':list(notes)+['Unreal import, runtime driving/walking and performance are unverified: the task forbids engine runs.'],'seconds':round(time.perf_counter()-start,3),'generator_files':source.get('generator_files',[]),**source.get('extra',{})}
 instances=folder/'instances.json.gz'
 if instances.exists():
  records=read(instances);catalog=read(STREETLIB/'catalogue.json');assets={a['id']:a for a in catalog['assets']};dependencies={};instance_bounds=[]
  for rec in records:
   asset=assets[rec['asset']];a,b=np.array(asset['bounds_enu_m']);points=np.array([[x,y,z] for x in (a[0],b[0]) for y in (a[1],b[1]) for z in (a[2],b[2])])*np.array(rec.get('scale',[1,1,1]));angle=math.radians(rec.get('yaw_degrees_enu',0));rot=np.array([[math.cos(angle),-math.sin(angle)],[math.sin(angle),math.cos(angle)]]);points[:,:2]=points[:,:2]@rot.T;points+=rec['position_enu_m'];instance_bounds.extend(points.tolist())
   dependencies[rec['asset']]={'visual_files':asset['files'],'collision':asset.get('collision'),'base_path':'street-library/'}
  if instance_bounds:
   pts=np.array(instance_bounds);manifest['bounds_enu_m']=[np.minimum(bounds[0],pts.min(axis=0)).tolist(),np.maximum(bounds[1],pts.max(axis=0)).tolist()]
  manifest['linked_instances']={'file':'instances.json.gz','sha256':sha(instances),'count':len(records),'assets':dependencies,'note':'Import both visual LODs and the referenced original tree trunk collision; transforms are global ENU metres.'}
 save(folder/'landmark.json',manifest);print('PACKAGE',source['id'],manifest['seconds'],flush=True);return manifest

"""Independent checks on the exported float32 buffers, geometry and road fragment."""
import sys
sys.dont_write_bytecode=True
from pathlib import Path
import json,gzip,time,struct,hashlib
import numpy as np
import shapely
from shapely.geometry import shape,Point,box
from scipy.spatial import cKDTree
from common import ROOT,CODE,absolute
OUT=None   # main() validates one hand-built package folder; OpenBuild's validate.py only borrows measure() and contacts()
def read(p):return json.loads(gzip.decompress(p.read_bytes()) if p.suffix=='.gz' else p.read_bytes())
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def glb(path):
 raw=gzip.decompress(path.read_bytes());magic,version,total=struct.unpack_from('<III',raw);assert (magic,version,total)==(0x46546c67,2,len(raw));n,kind=struct.unpack_from('<II',raw,12);assert kind==0x4e4f534a;d=json.loads(raw[20:20+n]);bn,bt=struct.unpack_from('<II',raw,20+n);assert bt==0x004e4942;b=raw[28+n:28+n+bn]
 def arr(i):
  a=d['accessors'][i];v=d['bufferViews'][a['bufferView']];dt=np.dtype({5126:'<f4',5125:'<u4',5123:'<u2'}[a['componentType']]);dim={'SCALAR':1,'VEC2':2,'VEC3':3,'VEC4':4}[a['type']];return np.ndarray((a['count'],dim),dt,b,v.get('byteOffset',0)+a.get('byteOffset',0),(v.get('byteStride',dim*dt.itemsize),dt.itemsize))
 return d,arr
def measure(path,origin,reservation):
 d,a=glb(path);r={'triangles':0,'degenerate_faces':0,'opposed_normals':0,'invalid_uv':0,'zero_area_uv_faces':0,'nonfinite_values':0,'outside_reservation_vertices':0,'protected_vertices':0,'nonidentity_nodes':0};allp=[];surfaces=[]
 for node in d['nodes']:
  if any(k in node for k in ('translation','rotation','scale','matrix')):r['nonidentity_nodes']+=1
 for m in d['meshes']:
  for prim in m['primitives']:
   attrs=prim['attributes'];p=a(attrs['POSITION']).astype(float);n=a(attrs['NORMAL']).astype(float);ix=a(prim['indices']).ravel().reshape(-1,3);v=p[ix];cr=np.cross(v[:,1]-v[:,0],v[:,2]-v[:,0]);r['triangles']+=len(ix);r['degenerate_faces']+=int((np.linalg.norm(cr,axis=1)<1e-8).sum());r['opposed_normals']+=int(((cr*n[ix[:,0]]).sum(1)<-1e-8).sum());r['nonfinite_values']+=int((~np.isfinite(p)).sum()+(~np.isfinite(n)).sum())
   for key in ('TEXCOORD_0','TEXCOORD_1'):
    if key not in attrs:r['invalid_uv']+=1;continue
    uv=a(attrs[key]);r['invalid_uv']+=int((~np.isfinite(uv)).sum());uu=uv[ix].astype(float);u=uu[:,1]-uu[:,0];vv=uu[:,2]-uu[:,0];r['zero_area_uv_faces']+=int((abs(u[:,0]*vv[:,1]-u[:,1]*vv[:,0])<1e-12).sum())
   enu=np.column_stack([p[:,0]+origin[0],origin[1]-p[:,2],p[:,1]+origin[2]]);r['outside_reservation_vertices']+=int((~shapely.intersects_xy(reservation.buffer(.002),enu[:,0],enu[:,1])).sum());r['protected_vertices']+=int(((abs(enu[:,0])<750)&(abs(enu[:,1])<750)).sum());allp.append(enu);surfaces.append((d['materials'][prim['material']]['name'],enu[ix]))
 pts=np.concatenate(allp);r['bounds_enu_m']=[pts.min(0).tolist(),pts.max(0).tolist()];r['bytes']=path.stat().st_size;r['sha256']=sha(path);return r,surfaces
def contacts(surfaces,roads):
 tris=np.concatenate([v for name,v in surfaces]);a=tris[:,0,:2];u=tris[:,1,:2]-a;v=tris[:,2,:2]-a;det=u[:,0]*v[:,1]-u[:,1]*v[:,0];tree=cKDTree(tris[:,:,:2].mean(1));hits=[];misses=[];grades=[]
 for road in roads:
  pp=np.array(road['points_enu_m']);samples=[]
  for aa,bb in zip(pp,pp[1:]):
   length=np.linalg.norm(bb[:2]-aa[:2]);count=max(2,int(np.ceil(length/4)))
   samples.extend(aa+(bb-aa)*t for t in np.linspace(0,1,count))
   if length>.01:grades.append(abs(bb[2]-aa[2])/length)
  for p in samples:
   _,ii=tree.query(p[:2],k=min(24,len(tris)));q=p[:2]-a[ii];dd=det[ii];valid=abs(dd)>1e-10;ii=ii[valid];q=q[valid];dd=dd[valid]
   alpha=(q[:,0]*v[ii,1]-q[:,1]*v[ii,0])/dd;beta=(u[ii,0]*q[:,1]-u[ii,1]*q[:,0])/dd;inside=(alpha>=-1e-5)&(beta>=-1e-5)&(alpha+beta<=1.00001)
   z=tris[ii,0,2]+alpha*(tris[ii,1,2]-tris[ii,0,2])+beta*(tris[ii,2,2]-tris[ii,0,2]);err=abs(z[inside]-p[2])
   if len(err):hits.append(float(err.min()))
   else:misses.append({'road':road['source_id'],'position_enu_m':p.tolist()})
 return {'sample_count':len(hits)+len(misses),'missing_surface_count':len(misses),'missing_surface_examples':misses[:15],'maximum_surface_height_error_m':max(hits,default=None),'height_errors_over_5cm':sum(v>.05 for v in hits),'maximum_graph_grade':max(grades,default=0)}
def main():
 start=time.perf_counter();manifest=read(OUT/'landmark.json');source=read(OUT/'source-evidence.json');reservation=shape(source['reservation']['footprint']);origin=manifest['position_enu_m'];results={};failures=[];surface=None;solid=None
 for role,record in manifest['files'].items():
  path=OUT/record['file'];r,ss=measure(path,origin,reservation);results[role]=r
  if role=='surfaces_collision':surface=ss
  if role=='collision':solid=ss
  for k in ('degenerate_faces','opposed_normals','invalid_uv','nonfinite_values','outside_reservation_vertices','protected_vertices','nonidentity_nodes'):
   if r[k]:failures.append(f'{role}: {k}={r[k]}')
  if r['sha256']!=record['sha256'] or r['triangles']!=record['triangles']:failures.append(role+': manifest mismatch')
 graph=read(OUT/'roads.json.gz');c=contacts(surface,graph['roads'])
 if c['missing_surface_count']:failures.append('Road fragment leaves collision surface')
 if c['height_errors_over_5cm']:failures.append('Road fragment height differs from collision by >0.05 m')
 cut=shape(read(OUT/'cut.geojson')['features'][0]['geometry']);outside=cut.difference(reservation).area
 if outside>1e-5:failures.append('Cut outside reservation')
 inputs=all(sha(absolute(r['file']))==r['sha256'] for r in source['sources']);supports=[]
 cp=np.concatenate([v.reshape(-1,3) for name,v in solid]);ctree=cKDTree(cp[:,:2])
 sys.path.insert(0,str(CODE))
 from height import Height
 h=Height()
 for f in source['supports']:
  points=np.array(f['points_enu_m']);z=h(points[:,0],points[:,1]);expected=float(z.min())-.45;found=[]
  for p in points:
   near=ctree.query_ball_point(p,.004)
   if near:found.append(float(cp[near,2][np.argmin(abs(cp[near,2]-expected))]))
  error=max([abs(q-expected) for q in found],default=999)
  supports.append({'source_id':f['id'],'name':f['tags'].get('name'),'terrain_min_m':float(z.min()),'terrain_max_m':float(z.max()),'foundation_bottom_m':expected,'terrain_embed_min_m':.45,'exported_base_vertex_count':len(found),'maximum_exported_base_error_m':error})
  if error>.005 or len(found)!=len(points):failures.append(f['id']+': terrain support mismatch')
 # All driving/walking surfaces must also fit the exported exclusion area.
 sp=np.concatenate([v.reshape(-1,3) for name,v in surface]);outside_cut=int((~shapely.intersects_xy(cut.buffer(.004),sp[:,0],sp[:,1])).sum())
 if outside_cut:failures.append('Surface vertices outside cut')
 result={'schema':'citybuild-landmark-validation/1','geometry':results,'road_surface_check':c,'source_snapshot_unchanged':inputs,'cut_outside_reservation_m2':outside,'surface_vertices_outside_cut':outside_cut,'support_terrain_samples':supports,'failures':failures,'integration_blockers':manifest['limitations'][:3],'certification':'Geometry validation is not visual approval or surveyed bridge certification.','seconds':round(time.perf_counter()-start,3)}
 (OUT/'validation.json').write_text(json.dumps(result,indent=2),encoding='utf8');print(json.dumps({'failures':failures,'road_surface_check':c,'seconds':result['seconds']},indent=2));return 1 if failures else 0
if __name__=='__main__':sys.exit(main())

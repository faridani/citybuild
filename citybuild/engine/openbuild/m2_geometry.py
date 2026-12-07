"""Original construction helpers, shared only by landmark authoring scripts."""
import sys
sys.dont_write_bytecode=True
import math,io,json,gzip,struct
import numpy as np
from PIL import Image,ImageFilter
from shapely.geometry import Polygon,box
from shapely.ops import unary_union
from shapely.geometry.polygon import orient
from builder import Builder,PALETTE,tris,sha,OUT

def panel(m,a,b,z0,z1,openings=(),depth=.35,mat='stone',reveal=None):
 """Real pierced wall with closed jambs/arch intrados; holes in (along,up)."""
 a=np.array(a,float);b=np.array(b,float);d=b-a;length=np.linalg.norm(d);d/=length;n=np.array([d[1],-d[0]])
 g=box(0,z0,length,z1).difference(unary_union(openings))
 def point(p,t=0):q=a+d*p[0]-n*t;return (*q,p[1])
 for t in tris(g):
  m.faces([point(p) for p in t],[[0,1,2]],mat);m.faces([point(p,depth) for p in t],[[2,1,0]],mat)
 for poly in ([g] if g.geom_type=='Polygon' else g.geoms):
  poly=orient(poly,1)
  for ring in [poly.exterior]+list(poly.interiors):
   ps=list(ring.coords)
   for p,q in zip(ps,ps[1:]):m.quad([point(p),point(p,depth),point(q,depth),point(q)],reveal or mat)

def arch(cx,bottom,width,height,segments=16):
 r=width/2;spring=bottom+height-r
 return Polygon([(cx-r,bottom),(cx+r,bottom)]+[(cx+r*math.cos(t),spring+r*math.sin(t)) for t in np.linspace(0,math.pi,segments+1)])

def arch_trim(m,a,b,cx,bottom,width,height,thick=.22,depth=.16,mat='trim',segments=16):
 a=np.array(a,float);b=np.array(b,float);d=(b-a)/np.linalg.norm(b-a);n=np.array([d[1],-d[0]]);spring=bottom+height-width/2
 for side in (-1,1):
  x=cx+side*(width/2+thick/2);q=a+d*x+n*depth/2;m.beam((*q,bottom),(*q,spring),thick,depth,mat)
 for i in range(segments):
  t0=i*math.pi/segments;t1=(i+1)*math.pi/segments;r=width/2
  pts=[]
  for dep in (-depth*.15,depth):
   for rr,t in ((r,t0),(r,t1),(r+thick,t1),(r+thick,t0)):
    q=a+d*(cx+rr*math.cos(t))+n*dep;pts.append((*q,spring+rr*math.sin(t)))
  m.faces(pts,[[0,2,1],[0,3,2],[4,5,6],[4,6,7],[0,1,5],[0,5,4],[1,2,6],[1,6,5],[2,3,7],[2,7,6],[3,0,4],[3,4,7]],mat)

def texture_payload(path):
 """Embed original grain, faint runoff, brick joints and timber courses in GLB."""
 raw=gzip.decompress(path.read_bytes());n=struct.unpack_from('<I',raw,12)[0];d=json.loads(raw[20:20+n]);size=struct.unpack_from('<I',raw,20+n)[0];b=bytearray(raw[28+n:28+n+size]);d['images']=[];d['textures']=[];d['samplers']=[{'magFilter':9729,'minFilter':9987,'wrapS':10497,'wrapT':10497}]
 rng=np.random.default_rng(7631);N=512;y,x=np.mgrid[:N,:N];cache={}
 for m in d['materials']:
  key=m['name'];kind='road_brick' if key=='lombard_road_brick' else 'brick' if 'brick' in key else 'timber' if 'timber' in key else 'steel' if 'orange' in key or 'steel' in key else 'concrete' if key=='bay_concrete' else 'plain'
  if kind not in cache:
   noise=np.array(Image.fromarray(np.clip(235+rng.normal(0,11,(N,N)),0,255).astype('uint8')).filter(ImageFilter.GaussianBlur(1.3)),float)
   if kind=='steel':
    streak=np.array(Image.fromarray(np.clip(230+rng.normal(0,18,(16,N)),0,255).astype('uint8')).resize((N,N)).filter(ImageFilter.GaussianBlur(3)),float);noise*=.85+.15*streak/255
   elif kind=='concrete':
    streak=np.array(Image.fromarray(np.clip(228+rng.normal(0,20,(12,N)),0,255).astype('uint8')).resize((N,N)).filter(ImageFilter.GaussianBlur(7)),float);noise*=.80+.20*streak/255;noise[y%256<2]*=.87
   elif kind in ('brick','road_brick'):
    course=28 if kind=='road_brick' else 14;row=y//course;col=((x+(row%2)*29)//58);variation=rng.uniform(.82,1,(40,12));noise*=variation[np.minimum(row,39),np.minimum(col,11)];joint=(y%course<1)|((x+(row%2)*29)%58<1);noise[joint]=160
   elif kind=='timber':noise[(y%28)<2]*=.65
   arr=np.clip(noise,0,255).astype('uint8');im=Image.fromarray(np.stack([arr]*3,axis=2));buf=io.BytesIO();im.save(buf,format='PNG');pixels=buf.getvalue()
   while len(b)%4:b.append(0)
   d['bufferViews'].append({'buffer':0,'byteOffset':len(b),'byteLength':len(pixels)});b.extend(pixels);idx=len(d['images']);d['images'].append({'bufferView':len(d['bufferViews'])-1,'mimeType':'image/png','name':'Original '+kind+' painted wear'});d['textures'].append({'source':idx,'sampler':0});cache[kind]=idx
  m['pbrMetallicRoughness']['baseColorTexture']={'index':cache[kind],'texCoord':0}
 d['asset']['generator']='citybuild-landmarks/1';d['buffers'][0]['byteLength']=len(b);js=json.dumps(d,separators=(',',':')).encode();js+=b' '*(-len(js)%4);b.extend(b'\0'*(-len(b)%4));raw=struct.pack('<III',0x46546c67,2,28+len(js)+len(b))+struct.pack('<II',len(js),0x4e4f534a)+js+struct.pack('<II',len(b),0x004e4942)+b;path.write_bytes(gzip.compress(raw,6,mtime=0))

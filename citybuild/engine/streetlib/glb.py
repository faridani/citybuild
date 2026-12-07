"""Float32 export cleanup. Keep winding; repair bad shading normals per face."""
import json,struct,copy,zlib,os
import numpy as np
from pathlib import Path
def _street_library():
    root=Path(os.environ.get('CITYBUILD_WORKSPACE') or '.').resolve();cfg=root/'citybuild.json'
    if cfg.exists():
        target=json.loads(cfg.read_text(encoding='utf-8')).get('paths',{}).get('street-library')
        if target:return Path(os.path.expanduser(target))
    return root/'street-library'
def sanitize(raw):
    n=struct.unpack_from('<I',raw,12)[0];old=json.loads(raw[20:20+n]);source=raw[28+n:];doc=copy.deepcopy(old);doc['accessors']=[];doc['bufferViews']=[];blob=bytearray();removed=normals=uvfix=total=0
    def read(index):
        a=old['accessors'][index];v=old['bufferViews'][a['bufferView']];dt=np.dtype({5126:'<f4',5125:'<u4',5123:'<u2',5121:'u1',5122:'<i2',5120:'i1'}[a['componentType']]);dim={'SCALAR':1,'VEC2':2,'VEC3':3,'VEC4':4}[a['type']];out=np.ndarray((a['count'],dim),dtype=dt,buffer=source,offset=v.get('byteOffset',0)+a.get('byteOffset',0),strides=(v.get('byteStride',dim*dt.itemsize),dt.itemsize)).copy()
        if a.get('normalized') and dt.kind in 'iu':out=out/np.iinfo(dt).max
        return out
    def view(data,target=None):
        while len(blob)%4:blob.append(0)
        v={'buffer':0,'byteOffset':len(blob),'byteLength':len(data)}
        if target:v['target']=target
        doc['bufferViews'].append(v);blob.extend(data);return len(doc['bufferViews'])-1
    def write(a,indices=False):
        a=np.asarray(a,dtype='<u4' if indices else '<f4');dim=1 if a.ndim==1 else a.shape[1];entry={'bufferView':view(a.tobytes(),34963 if indices else 34962),'componentType':5125 if indices else 5126,'count':len(a),'type':{1:'SCALAR',2:'VEC2',3:'VEC3',4:'VEC4'}[dim]}
        if dim==3:entry['min']=a.min(0).tolist();entry['max']=a.max(0).tolist()
        doc['accessors'].append(entry);return len(doc['accessors'])-1
    for img in doc.get('images',[]):
        if 'bufferView' in img:
            v=old['bufferViews'][img['bufferView']];start=v.get('byteOffset',0);img['bufferView']=view(source[start:start+v['byteLength']])
    for mesh in doc['meshes']:
        for p in mesh['primitives']:
            ix=read(p['indices']).ravel().reshape(-1,3);attrs={k:read(v)[ix] for k,v in p['attributes'].items()};v=attrs['POSITION'].astype(float);cross=np.cross(v[:,1]-v[:,0],v[:,2]-v[:,0]);area=np.linalg.norm(cross,axis=1);keep=area>=1e-11;removed+=int((~keep).sum());attrs={k:a[keep] for k,a in attrs.items()};cross=cross[keep];area=area[keep];total+=len(area)
            bad=np.einsum('ij,ij->i',cross,attrs['NORMAL'].mean(1))<=1e-12*area;normals+=int(bad.sum());attrs['NORMAL'][bad]=np.repeat((cross[bad]/area[bad,None])[:,None,:],3,axis=1)
            for key in [k for k in attrs if k.startswith('TEXCOORD_')]:
                uv=attrs[key].astype(float);a=uv[:,1]-uv[:,0];b=uv[:,2]-uv[:,0];bad=np.abs(a[:,0]*b[:,1]-a[:,1]*b[:,0])<1e-12
                for face in np.flatnonzero(bad):
                    axes=np.argsort(np.abs(cross[face]))[:2];attrs[key][face]=attrs['POSITION'][face][:,axes]
                uvfix+=int(bad.sum())
            p['attributes']={k:write(a.reshape(-1,a.shape[-1])) for k,a in attrs.items()};p['indices']=write(np.arange(len(area)*3,dtype=np.uint32),True)
    paint=[m for m in doc.get('materials',[]) if m.get('name')=='car_slate']
    for m in doc.get('materials',[]):
        if m.get('name')=='wood':m.setdefault('pbrMetallicRoughness',{})['baseColorFactor']=[.55,.42,.30,1]
    orm=_street_library()/'Textures/surface_paint_orm.png'
    if paint and orm.exists():
        images=doc.setdefault('images',[]);textures=doc.setdefault('textures',[]);existing=next((i for i,t in enumerate(textures) if images[t['source']].get('name')=='Original neutral paint roughness'),None)
        if existing is None:
            images.append({'bufferView':view(orm.read_bytes()),'mimeType':'image/png','name':'Original neutral paint roughness'});textures.append({'source':len(images)-1});existing=len(textures)-1
        for m in paint:
            pbr=m['pbrMetallicRoughness'];pbr['metallicRoughnessTexture']={'index':existing,'texCoord':0};pbr['roughnessFactor']=.52;pbr['metallicFactor']=1
    untextured=[m for m in doc.get('materials',[]) if m.get('name') not in ('glass','glass_warm','leaves','car_slate') and 'baseColorTexture' not in m.get('pbrMetallicRoughness',{})]
    if untextured:
        grain=_street_library()/'Textures/surface_neutral_grain.png'
        if not grain.exists():
            n=256;yy,xx=np.mgrid[0:1:complex(n),0:1:complex(n)];rng=np.random.default_rng(1527);f=.88+.045*np.sin(xx*19+np.sin(yy*13))+ .025*np.sin(yy*37+np.sin(xx*7))+.015*rng.normal(0,1,(n,n));pixels=np.ones((n,n,4),np.uint8)*255;pixels[:,:,:3]=(np.clip(f,0,1)*255+.5).astype(np.uint8)[:,:,None]
            def chunk(tag,data):return struct.pack('>I',len(data))+tag+data+struct.pack('>I',zlib.crc32(tag+data)&0xffffffff)
            grain.parent.mkdir(parents=True,exist_ok=True);grain.write_bytes(b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',n,n,8,6,0,0,0))+chunk(b'IDAT',zlib.compress(b''.join(b'\0'+row.tobytes() for row in pixels),9))+chunk(b'IEND',b''))
        images=doc.setdefault('images',[]);images.append({'bufferView':view(grain.read_bytes()),'mimeType':'image/png','name':'Original soft surface grain'});textures=doc.setdefault('textures',[]);textures.append({'source':len(images)-1})
        for m in untextured:m.setdefault('pbrMetallicRoughness',{})['baseColorTexture']={'index':len(textures)-1,'texCoord':0}
    while len(blob)%4:blob.append(0)
    doc['buffers']=[{'byteLength':len(blob)}];js=json.dumps(doc,separators=(',',':')).encode();js+=b' '*((-len(js))%4);data=struct.pack('<III',0x46546c67,2,28+len(js)+len(blob))+struct.pack('<II',len(js),0x4e4f534a)+js+struct.pack('<II',len(blob),0x004e4942)+blob
    return data,{'triangles':total,'removed_float32_degenerates':removed,'repaired_face_normals':normals,'repaired_uv_faces':uvfix}

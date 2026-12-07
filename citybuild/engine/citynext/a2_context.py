"""Eight neighboring far meshes for each trial's review horizon, never near packages."""
import argparse,time
import numpy as np
import shapely
from shapely.geometry import box,shape
from common import *
from mesh import Mesh,polys,PALETTE
from height import Height
from roads import Roads
from a2_generate import TRIALS,safe_root
from a2_architecture import register_palette
def build(name,root):
    root=safe_root(root);folder=root/name/'Context';folder.mkdir(parents=True,exist_ok=True);height=Height();index={t['id']:t for t in read_json(DATA/'index.json')['tiles']};i,j=tile_ij(name);records=[];land=shape(read_json(DATA/'coverage.geojson')['features'][0]['geometry']);register_palette();PALETTE['context_facade']=([.40,.38,.32],.8)
    for di in [-1,0,1]:
      for dj in [-1,0,1]:
        if di==dj==0:continue
        adjacent=tile_id(i+di,j+dj)
        if adjacent not in index:continue
        data=read_json(DATA/'Tiles'/(adjacent+'.json.gz'));bounds=data['bounds_m'];origin=(bounds[0],bounds[1],0);core=box(*bounds).difference(protected_box());m=Mesh('context-'+adjacent,bounds,origin,True);layers=data['layers'];roads=Roads(layers.get('roads',[]),height,layers.get('landmarks',[]));drive=roads.surface.intersection(core);terrain=land.intersection(core).difference(drive)
        m.surface(terrain,height,'lawn',40);m.surface(drive,roads.pavement_z,'asphalt',20)
        for f in layers.get('buildings',[]):
            if f['properties'].get('landmark_excluded'):continue
            g=shape(f['geometry']).simplify(.8,preserve_topology=True)
            if not g.intersects(core):continue
            z=float(height(g.centroid.x,g.centroid.y));h=f['properties']['height_m'];m.prism(g,z,z+h,'context_facade',top='roof')
        if not m.parts:continue
        path=folder/(adjacent+'-far.glb.gz');stats=m.write(path);records.append({'tile':adjacent,'file':path.name,'sha256':sha(path),'origin_enu_m':origin,**stats})
    write_json(folder/'manifest.json',{'role':'review horizon only','source':'prepared city data; far meshes of the eight neighbours only','tiles':records},True);print(name,'context',len(records),sum(r['triangles'] for r in records),flush=True)

def restyle(name,root):
    """Rename the wall material in our existing context meshes; preserve buffers."""
    import struct,json,gzip
    folder=safe_root(root)/name/'Context';m=read_json(folder/'manifest.json')
    for record in m['tiles']:
        path=folder/record['file'];raw=gzip.decompress(path.read_bytes());length=struct.unpack_from('<I',raw,12)[0];doc=json.loads(raw[20:20+length]);binary_chunk=raw[20+length:]
        for material in doc['materials']:
            if material['name']=='stone':material['name']='context_facade'
        data=json.dumps(doc,separators=(',',':')).encode();data+=b' '*((-len(data))%4);path.write_bytes(gzip.compress(struct.pack('<III',0x46546c67,2,20+len(data)+len(binary_chunk))+struct.pack('<II',len(data),0x4e4f534a)+data+binary_chunk,compresslevel=6,mtime=0));record['sha256']=sha(path);record['bytes']=path.stat().st_size;record['materials']=['context_facade' if v=='stone' else v for v in record['materials']]
    m['facade_material']='context_facade: procedural distant-window shader in a2_render.py; no near substitute';write_json(folder/'manifest.json',m,True);print('RESTYLED',name,len(m['tiles']))
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--tile');p.add_argument('--output-root',type=Path,default=NEXT);p.add_argument('--restyle-only',action='store_true');a=p.parse_args()
    for t in [a.tile] if a.tile else TRIALS:(restyle if a.restyle_only else build)(t,a.output_root)

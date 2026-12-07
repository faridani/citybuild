"""Blender: convert existing credited art and author original street furniture."""
import sys, math, json
try:import bpy
except ImportError:bpy=None
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from common import *
if bpy:
    from mathutils import Vector
    PALETTE={k:(v['base_color_linear'],v['roughness']) for k,v in read_json(NEXT/'palette.json')['materials'].items()}
else:
    from mesh import Mesh,PALETTE
    from shapely.geometry import box,Point,Polygon

def material(name):
    m=bpy.data.materials.get(name) or bpy.data.materials.new(name);m.use_nodes=True;b=m.node_tree.nodes.get('Principled BSDF');c,r=PALETTE[name];b.inputs['Base Color'].default_value=(*c,1);b.inputs['Roughness'].default_value=r
    return m
def sanitize(path):
    """Validate after float32 export; remove collapsed triangles, preserve authored normals."""
    import struct,numpy as np
    raw=path.read_bytes();n=struct.unpack_from('<I',raw,12)[0];doc=json.loads(raw[20:20+n]);size=struct.unpack_from('<I',raw,20+n)[0];blob=bytearray(raw[28+n:28+n+size]);removed=flipped=count=0
    def array(index):
        a=doc['accessors'][index];v=doc['bufferViews'][a['bufferView']];dtype=np.dtype({5126:'<f4',5125:'<u4',5123:'<u2',5121:'u1'}[a['componentType']]);dim={'VEC3':3,'SCALAR':1}[a['type']]
        return np.ndarray((a['count'],dim),dtype=dtype,buffer=blob,offset=v.get('byteOffset',0)+a.get('byteOffset',0),strides=(v.get('byteStride',dim*dtype.itemsize),dtype.itemsize)).copy()
    for mesh in doc['meshes']:
      for p in mesh['primitives']:
        pos=array(p['attributes']['POSITION']).astype(float);norm=array(p['attributes']['NORMAL']).astype(float);ix=array(p['indices']).ravel().reshape(-1,3);v=pos[ix];cross=np.cross(v[:,1]-v[:,0],v[:,2]-v[:,0]);keep=np.linalg.norm(cross,axis=1)>=1e-8;removed+=int((~keep).sum());ix=ix[keep];cross=cross[keep];bad=(cross*norm[ix].mean(axis=1)).sum(axis=1)<-1e-8;flipped+=int(bad.sum());ix[bad]=ix[bad][:,[0,2,1]];count+=len(ix)
        while len(blob)%4:blob.append(0)
        data=ix.astype('<u4').tobytes();doc['bufferViews'].append({'buffer':0,'byteOffset':len(blob),'byteLength':len(data),'target':34963});blob.extend(data);doc['accessors'].append({'bufferView':len(doc['bufferViews'])-1,'componentType':5125,'count':ix.size,'type':'SCALAR'});p['indices']=len(doc['accessors'])-1
    for mat in doc.get('materials',[]):
        if mat.get('name','').split('.')[0] in PALETTE:mat['name']=mat['name'].split('.')[0]
    doc['buffers'][0]['byteLength']=len(blob);js=json.dumps(doc,separators=(',',':')).encode();js+=b' '*((-len(js))%4);path.write_bytes(struct.pack('<III',0x46546c67,2,28+len(js)+len(blob))+struct.pack('<II',len(js),0x4e4f534a)+js+struct.pack('<II',len(blob),0x004e4942)+blob)
    return {'triangles':count,'removed_degenerate_faces':removed,'corrected_winding_faces':flipped,'bytes':path.stat().st_size}
def convert(asset,source,target_height=None,target_length=None):
    bpy.ops.object.select_all(action='SELECT');bpy.ops.object.delete(use_global=False)
    bpy.ops.import_scene.fbx(filepath=str(source))
    objects=[o for o in bpy.context.scene.objects if o.type=='MESH'];print('ASSET',asset,[(o.name,list(o.dimensions),[s.material.name if s.material else '' for s in o.material_slots]) for o in objects],flush=True)
    if asset=='tree_palm':
        # The legacy palm's display proportions are too broad at inventory-driven
        # mature heights. Narrow trunk and crown together, preserving their joins.
        for o in objects:
            for v in o.data.vertices:v.co.x*=.42;v.co.y*=.42
        bpy.context.view_layer.update()
    coords=[o.matrix_world@Vector(c) for o in objects for c in o.bound_box];mn=Vector([min(c[k] for c in coords) for k in range(3)]);mx=Vector([max(c[k] for c in coords) for k in range(3)]);dim=mx-mn;factor=(target_height/dim.z) if target_height else (target_length/max(dim.x,dim.y));mid=(mn+mx)/2
    for o in objects:
        # Bake source transforms before scaling into metres; some FBX exporters write centimetres.
        o.matrix_world.translation-=Vector((mid.x,mid.y,mn.z));o.location*=factor;o.scale*=factor
        for slot in o.material_slots:
            name=slot.material.name.lower() if slot.material else ''
            if asset.startswith('tree'):
                mat='leaves' if any(k in name for k in ['leaf','leav','frond','green']) else 'bark'
            else:
                mat='glass' if any(k in name for k in ['glass','window']) else 'rubber' if any(k in name for k in ['tire','tyre','rubber']) else 'rail' if any(k in name for k in ['metal','chrome','rim']) else 'lamp' if any(k in name for k in ['light','lamp']) else 'car_slate'
            original=slot.material;replacement=material(mat)
            if asset.startswith('tree') and original and original.use_nodes:
                images=[n.image for n in original.node_tree.nodes if n.type=='TEX_IMAGE' and n.image and any(k in (n.image.name+' '+n.image.filepath).lower() for k in ['diff','albedo','basecolor'])]
                if mat=='leaves' and asset=='tree_broadleaf':images=[bpy.data.images.load(str(POLYHAVEN/'tree_small_02/textures/tree_small_02_leaves_diff_2k.png'),check_existing=True)]
                if images:
                    replacement=replacement.copy();replacement.name=mat
                    nodes=replacement.node_tree.nodes;links=replacement.node_tree.links;bsdf=nodes.get('Principled BSDF');tex=nodes.new('ShaderNodeTexImage');tex.image=images[0]
                    links.new(tex.outputs['Color'],bsdf.inputs['Base Color'])
                    if mat=='leaves':links.new(tex.outputs['Alpha'],bsdf.inputs['Alpha']);replacement.surface_render_method='DITHERED';replacement.use_backface_culling=False
            slot.material=replacement
    bpy.ops.object.select_all(action='SELECT');bpy.ops.object.transform_apply(location=False,rotation=False,scale=True)
    target={'car':5000,'tree_broadleaf':35000,'tree_palm':12000}[asset];triangles=sum(sum(len(p.vertices)-2 for p in o.data.polygons) for o in objects);ratio=min(1,target/max(1,triangles))
    for o in objects:
        bpy.context.view_layer.objects.active=o;modifier=o.modifiers.new('City instance triangle budget','DECIMATE');modifier.ratio=ratio;modifier.use_collapse_triangulate=True;bpy.ops.object.modifier_apply(modifier=modifier.name)
    path=LIBRARY/(asset+'.glb');path.parent.mkdir(parents=True,exist_ok=True)
    bpy.ops.export_scene.gltf(filepath=str(path),export_format='GLB',export_materials='EXPORT',export_yup=True,export_texcoords=True,export_normals=True)
    stats=sanitize(path)
    return {'file':path.name,'source':Path(source).relative_to(WS).as_posix() if WS in Path(source).parents else Path(source).name,'dimensions_m':[round(d*factor,3) for d in dim],'native_forward':'X for car; Z up in source Blender','kind':'credited existing art converted to metres and City palette','stats':stats,'decimate_target_triangles':target}

def furniture():
    assets={}
    for asset in ['street_light','utility_pole','bench','bin','hydrant','shelter','signal','stop_sign','transit_sign','tree_conifer']:
        m=Mesh(asset)
        if asset=='street_light':
            m.bar([0,0,0],[0,0,.25],.24,'metal',12);m.bar([0,0,.25],[0,0,7.1],.08,'metal',12,r2=.045)
            for a,b in [([0,0,7.1],[.35,0,7.45]),([.35,0,7.45],[1.4,0,7.45])]:m.bar(a,b,.045,'metal',10)
            m.prism(box(1.05,-.18,1.6,.18),7.26,7.43,'metal',bottom=True);m.surface(box(1.12,-.13,1.53,.13),7.255,'lamp')
        elif asset=='utility_pole':
            m.bar([0,0,0],[0,0,8.7],.16,'wood',12,r2=.09);m.prism(box(-.8,-.09,.8,.09),8.1,8.25,'wood')
            for x in [-.65,-.35,.35,.65]:m.bar([x,0,8.2],[x,0,8.5],.06,'stone',8)
        elif asset=='bench':
            for x in [-.75,.75]:
                m.bar([x,0,0],[x,0,.48],.04,'metal');m.bar([x,.4,0],[x,.4,.90],.04,'metal');m.bar([x,-.08,.48],[x,.45,.48],.035,'metal')
            for y in [-.02,.10,.22,.34]:m.prism(box(-1,y,1,y+.085),.48,.53,'wood')
            for z in [.63,.76,.89]:m.prism(box(-1,.39,1,.44),z,z+.08,'wood')
        elif asset=='bin':
            m.bar([0,0,.05],[0,0,.8],.28,'metal',20);m.bar([0,0,.80],[0,0,.91],.32,'metal',20,r2=.22)
            for k in range(16):
                a=k*math.tau/16;m.bar([math.cos(a)*.285,math.sin(a)*.285,.12],[math.cos(a)*.285,math.sin(a)*.285,.75],.013,'rail',4)
        elif asset=='hydrant':
            m.bar([0,0,0],[0,0,.12],.20,'stone',12);m.bar([0,0,.1],[0,0,.65],.105,'paint_white',12);m.bar([0,0,.65],[0,0,.80],.14,'paint_white',12,r2=.07)
            for s in [-1,1]:m.bar([0,0,.48],[s*.21,0,.48],.08,'paint_white',10)
            m.bar([0,0,.5],[0,-.19,.5],.085,'metal',10)
        elif asset=='shelter':
            for x in [-1.55,1.55]:
                for y in [-.55,.55]:m.bar([x,y,0],[x,y,2.35],.045,'metal',8)
            m.prism(box(-1.75,-.8,1.75,.8),2.30,2.45,'metal',bottom=True)
            for x in [-1.55,1.55]:m.quad([(x,-.55,.35),(x,.55,.35),(x,.55,2.2),(x,-.55,2.2)],'glass')
            m.quad([(-1.55,.55,.35),(1.55,.55,.35),(1.55,.55,2.2),(-1.55,.55,2.2)],'glass')
            m.prism(box(-1.3,.05,1.3,.45),.47,.53,'wood');m.bar([-1, .25,0],[-1,.25,.47],.035,'metal');m.bar([1,.25,0],[1,.25,.47],.035,'metal')
        elif asset=='signal':
            m.bar([0,0,0],[0,0,3.5],.065,'metal',10);m.prism(box(-.15,-.15,.15,.12),2.5,3.3,'metal')
            for z,mat in [(3.15,'signal_red'),(2.9,'paint_yellow'),(2.65,'signal_green')]:
                m.bar([0,-.17,z],[0,-.21,z],.085,mat,16);m.prism(box(-.12,-.34,.12,-.12),z+.07,z+.10,'metal')
        elif asset in ['stop_sign','transit_sign']:
            m.bar([0,0,0],[0,0,2.7],.035,'metal',8)
            if asset=='stop_sign':
                pts=[[math.cos(k*math.tau/8+math.pi/8)*.34,-.045,2.35+math.sin(k*math.tau/8+math.pi/8)*.34] for k in range(8)]
                for k in range(8):m.triangle([[0,-.045,2.35],pts[k],pts[(k+1)%8]],'transit_red')
            else:m.prism(box(-.15,-.04,.15,.04),2.15,2.75,'paint_yellow')
        elif asset=='tree_conifer':
            import random
            rng=random.Random(517);m.bar([0,0,0],[0,0,8],.21,'bark',12,r2=.02)
            # Branch whorls and needle sprays, no sphere or cone canopy stand-ins.
            for level in range(12):
                z=3.1+level*.37;radius=(1.7+1.0*math.sin(level/12*math.pi))*rng.uniform(.72,1.16)
                for k in range(rng.randint(4,7)):
                    a=k*math.tau/6+level*.47+rng.uniform(-.32,.32);tip=np3(radius*math.cos(a),radius*math.sin(a),z+rng.uniform(-.6,.1));root=np3(0,0,z);m.bar(root,tip,.05,'bark',6,r2=.008)
                    for f in [.25,.45,.65,.85,1.]:
                        c=root*(1-f)+tip*f
                        for side in [-1,1]:
                            b=a+side*.75;end=c+np3(math.cos(b),math.sin(b),.13)*(.65*(1-f/2));m.bar(c,end,.012,'bark',4,r2=.002)
                            for t in [.2,.4,.6,.8,1.]:
                                q=c*(1-t)+end*t;w=.18;v=np3(-math.sin(b),math.cos(b),0);m.triangle([q-v*w,q+v*w,q+np3(0,0,.35)],'leaves')
        stat=m.write(LIBRARY/(asset+'.glb'));assets[asset]={'file':asset+'.glb','source':'original procedural construction','stats':stat}
    return assets
def np3(x,y,z):
    import numpy as np
    return np.array([x,y,z],float)
def shop_signs():
    result={}
    for i,text in enumerate(['CYPRESS GOODS','SUNSET PANTRY','BAY WINDOW BOOKS','FOG & FIELD','PARKSIDE REPAIRS','HARBOR STUDIO']):
        bpy.ops.object.select_all(action='SELECT');bpy.ops.object.delete(use_global=False)
        bpy.ops.mesh.primitive_cube_add(size=1,location=(0,0,.2));board=bpy.context.object;board.scale=(2.45,.07,.4);board.data.materials.append(material('wood'));bpy.ops.object.transform_apply(location=False,rotation=False,scale=True)
        curve=bpy.data.curves.new('Original invented lettering','FONT');curve.body=text;curve.align_x='CENTER';curve.align_y='CENTER';curve.size=.20;curve.extrude=.003;obj=bpy.data.objects.new('Lettering',curve);bpy.context.collection.objects.link(obj);obj.location=(0,-.038,.2);obj.rotation_euler=(math.pi/2,0,0);curve.materials.append(material('trim'))
        bpy.context.view_layer.update()
        if obj.dimensions.x>2.25:obj.scale*=2.25/obj.dimensions.x
        bpy.context.view_layer.objects.active=obj;obj.select_set(True);board.select_set(False);bpy.ops.object.convert(target='MESH');bpy.ops.object.select_all(action='SELECT')
        name='shop_sign_'+str(i);path=LIBRARY/(name+'.glb');bpy.ops.export_scene.gltf(filepath=str(path),export_format='GLB',export_yup=True);result[name]={'file':name+'.glb','source':'original invented lettering','text':text,'stats':sanitize(path)}
    return result
if __name__=='__main__':
    if bpy:
        assets=read_json(LIBRARY/'manifest.json')['assets']
        # Blender-side assets, each converted only when its source is in the workspace: the CC0 Poly Haven broadleaf
        # tree (`citybuild assets`), the procedural palm (`citybuild palms`) and an optional parked-car model.
        for name,path,h,length in [('tree_broadleaf',POLYHAVEN/'tree_small_02/tree_small_02_2k.fbx',8,None),('tree_palm',WS/'palms/SM_PalmCanary_A.fbx',8,None),('car',WS/'assets/SM_ParkedCar.fbx',None,4.25)]:
            if Path(path).exists():assets[name]=convert(name,path,h,length)
            else:print('SKIP',name,'(no source at',path,')',flush=True)
        assets.update(shop_signs())
    else:assets=furniture()
    write_json(LIBRARY/'manifest.json',{'schema':'citybuild-city-library/1','assets':assets,'instances_use_enu_yaw':True},True)

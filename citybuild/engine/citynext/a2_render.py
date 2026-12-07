"""Render delivered A2 meshes/kit instances; no surrogate facade or car geometry."""
import bpy,sys,os,math,json,argparse,time,gzip,struct
sys.dont_write_bytecode=True
import numpy as np
from pathlib import Path
from mathutils import Vector,Matrix
sys.path.insert(0,str(Path(__file__).resolve().parent))
from common import *
from render import import_glb,shade,camera
from a2_camera import Footprints
TRIALS=['ep000_np001','em012_nm002','ep004_np007','em002_np003']
def templates(path):
    objects=import_glb(path)
    for obj in objects:
        obj.hide_render=True;obj.hide_viewport=True
        if obj.type=='MESH':
            for mat in obj.data.materials:
                if mat and not mat.get('a2_external_asset'):
                    mat['a2_external_asset']=True;mat.name='external_'+mat.name
    return objects
def kit_template(path):
    # The facade kit has a single identity glTF node. Read its indexed buffers
    # directly, avoiding a dependency-graph rebuild for each tiny joinery file.
    raw=gzip.decompress(path.read_bytes());n=struct.unpack_from('<I',raw,12)[0];doc=json.loads(raw[20:20+n]);binary=raw[28+n:];vertices=[];faces=[];material_indices=[];materials=[]
    def arr(index):
        a=doc['accessors'][index];v=doc['bufferViews'][a['bufferView']];dim={'VEC2':2,'VEC3':3,'SCALAR':1}[a['type']];dtype=np.dtype('<f4' if a['componentType']==5126 else '<u4');return np.ndarray((a['count'],dim),dtype=dtype,buffer=binary,offset=v.get('byteOffset',0)+a.get('byteOffset',0),strides=(v.get('byteStride',dim*4),4))
    for index,p in enumerate(doc['meshes'][0]['primitives']):
        pos=arr(p['attributes']['POSITION']);idx=arr(p['indices']).ravel().reshape(-1,3);offset=len(vertices);vertices.extend((pos[:,[0,2,1]]*np.array([1,-1,1])).tolist());faces.extend((idx+offset).tolist());material_indices.extend([index]*len(idx));material=doc['materials'][p['material']];key=material['name'];mat=bpy.data.materials.get(key)
        if not mat:
            mat=bpy.data.materials.new(key);mat.use_nodes=True;bs=mat.node_tree.nodes.get('Principled BSDF');bs.inputs['Base Color'].default_value=material['pbrMetallicRoughness']['baseColorFactor'];bs.inputs['Roughness'].default_value=material['pbrMetallicRoughness']['roughnessFactor']
        materials.append(mat)
    mesh=bpy.data.meshes.new(path.stem);mesh.from_pydata(vertices,[],faces);mesh.update()
    for mat in materials:mesh.materials.append(mat)
    mesh.polygons.foreach_set('material_index',material_indices);obj=bpy.data.objects.new(path.stem,mesh);bpy.context.collection.objects.link(obj);obj.hide_render=True;obj.hide_viewport=True;return [obj]
def instance(objects,r,cx,cy,overrides=None):
    tr=Matrix.Translation(Vector((r['position_enu_m'][0]-cx,r['position_enu_m'][1]-cy,r['position_enu_m'][2])))@Matrix.Rotation(math.radians(r['yaw_degrees_enu']),4,'Z')@Matrix.Diagonal(Vector((*r['scale'],1)))
    if 'matrix_enu' in r:tr=Matrix.Translation(Vector((-cx,-cy,0)))@Matrix(r['matrix_enu'])
    for template in objects:
        obj=template.copy();obj.data=template.data;obj.hide_render=False;obj.hide_viewport=False;obj.matrix_world=tr@template.matrix_world;bpy.context.collection.objects.link(obj)
def replacement(asset):
    p=STREETLIB/'catalogue.json'
    if not p.exists():return None
    c=read_json(p);assets=c.get('assets',c.get('items',{}));entries=list(assets.values()) if isinstance(assets,dict) else assets
    direct=assets.get(asset) if isinstance(assets,dict) else None
    candidates=([direct] if direct else [])+[r for r in entries if asset in r.get('replaces',[]) or r.get('key')==asset or r.get('id')==asset]
    for r in candidates:
        path=r.get('glb') or r.get('file') or r.get('path') or r.get('files',{}).get('lod0',{}).get('file')
        if isinstance(path,str):
            path=Path(path);path=path if path.is_absolute() else p.parent/path
            if path.exists():return path
    return None

def context_materials():
    # Material detail is restricted to surrounding FAR meshes. All trial near
    # facades still use their delivered recessed geometry and linked joinery.
    for mat in bpy.data.materials:
        if mat.name.split('.')[0]!='context_facade':continue
        mat.use_nodes=True;nodes=mat.node_tree.nodes;links=mat.node_tree.links;bs=nodes.get('Principled BSDF');uv=nodes.new('ShaderNodeTexCoord');separate=nodes.new('ShaderNodeSeparateXYZ');links.new(uv.outputs['UV'],separate.inputs[0])
        def calc(op,a,b=None):
            node=nodes.new('ShaderNodeMath');node.operation=op
            for i,value in enumerate([a,b] if b is not None else [a]):
                if isinstance(value,(int,float)):node.inputs[i].default_value=value
                else:links.new(value,node.inputs[i])
            return node.outputs[0]
        u=calc('FRACT',calc('MULTIPLY',separate.outputs['X'],.85));v=calc('FRACT',calc('MULTIPLY',separate.outputs['Y'],.83));horizontal=calc('MULTIPLY',calc('GREATER_THAN',u,.25),calc('LESS_THAN',u,.70));vertical=calc('MULTIPLY',calc('GREATER_THAN',v,.24),calc('LESS_THAN',v,.80));mask=calc('MULTIPLY',horizontal,vertical);mix=nodes.new('ShaderNodeMixRGB');links.new(mask,mix.inputs[0]);mix.inputs[1].default_value=(.40,.38,.32,1);mix.inputs[2].default_value=(.10,.145,.16,1);links.new(mix.outputs[0],bs.inputs['Base Color']);bs.inputs['Roughness'].default_value=.70
def render(name,args):
    started=time.time();renderer_source=Path(__file__).read_bytes();renderer_hash=sha(Path(__file__));root=Path(args.output_root);folder=root/name;m=read_json(folder/'manifest.json');kit=read_json(NEXT/'Kit/catalogue.json');out=folder/'Review';out.mkdir(parents=True,exist_ok=True);footprints=Footprints(read_json(DATA/'Tiles'/(name+'.json.gz'))['layers']['buildings'])
    for key,hashes in m['cache']['inputs']['kit_assets'].items():
        for lod,expected in zip(kit['assets'][key]['lods'],hashes):
            if lod['sha256']!=expected or sha(NEXT/'Kit'/lod['file'])!=expected:raise ValueError('Stale used facade part in '+name+': '+key)
    if any(sha(folder/f)!=h for f,h in m['payload_sha256'].items()):raise ValueError('Changed package payload in '+name)
    bpy.ops.wm.read_factory_settings(use_empty=True);ox,oy,_=m['origin_enu_m'];cx,cy=ox+250,oy+250;transport=[];terrain=[]
    for role in m['near_roles']:
        for obj in import_glb(folder/(role+'.glb.gz')):
            obj.location+=Vector((-250,-250,0))
            if role=='transport' and obj.type=='MESH':transport.append(obj)
            if role=='terrain' and obj.type=='MESH':terrain.append(obj)
    contexts=read_json(folder/'Context/manifest.json')['tiles'] if (folder/'Context/manifest.json').exists() else []
    for c in contexts:
        if c.get('sha256')!=sha(folder/'Context'/c['file']):raise ValueError('Changed context far mesh: '+c['file'])
        for obj in import_glb(folder/'Context'/c['file']):obj.location+=Vector((c['origin_enu_m'][0]-cx,c['origin_enu_m'][1]-cy,0))
    landmark_assets={}
    for receipt in read_json(folder/'landmark-cuts.json')['packages']:
        lmfolder=LANDMARKS/receipt['id'];lm=read_json(lmfolder/'landmark.json');path=lmfolder/lm['files']['lod0']['file']
        for obj in import_glb(path):obj.location+=Vector((lm['position_enu_m'][0]-cx,lm['position_enu_m'][1]-cy,lm['position_enu_m'][2]))
        landmark_assets[receipt['id']]={'file':path.relative_to(ROOT).as_posix(),'sha256':sha(path)}
    # One datablock per part/scheme; all occurrences are linked instances.
    records=read_json(folder/'kit-instances.json.gz')
    def assemble_kit():
        cache={};raw={};palette=read_json(root/'palette.json')['materials']
        for r in records:
            key=(r['asset'],r['scheme'])
            if key not in cache:
                if r['asset'] not in raw:raw[r['asset']]=kit_template(NEXT/'Kit'/kit['assets'][r['asset']]['lods'][0]['file'])
                result=[]
                for template in raw[r['asset']]:
                    obj=template.copy();obj.data=template.data.copy();bpy.context.collection.objects.link(obj)
                    if obj.type=='MESH':
                        for index,mat in enumerate(obj.data.materials):
                            role=mat.name.split('.')[0];mapped=r['material_overrides'].get(role)
                            if mapped:
                                material=bpy.data.materials.get(mapped)
                                if not material:material=mat.copy();material.name=mapped
                                obj.data.materials[index]=material
                    result.append(obj)
                cache[key]=result
            instance(cache[key],r,cx,cy)
    inst=read_json(folder/'instances.json.gz');external={};used={};catalogue_path=STREETLIB/'catalogue.json';catalogue_snapshot=read_json(catalogue_path) if catalogue_path.exists() else {'assets':[]}
    for source in inst:
        r=dict(source);asset=r['asset']
        if asset=='car':continue
        candidates=[a for a in catalogue_snapshot['assets'] if asset in a.get('replaces',[]) or a['id']==asset];selected=None
        if candidates and asset.startswith('tree'):
            species=str(r.get('species','')).lower();family=next((value for key,value in [('lophostemon','brisbane_box'),('tristania','brisbane_box'),('platanus','london_plane'),('ficus','ficus'),('prunus','flowering_plum'),('ginkgo','ginkgo'),('eucalyptus','eucalyptus'),('quercus','coast_live_oak'),('metrosideros','new_zealand_christmas'),('pittosporum','victorian_box'),('washingtonia','mexican_fan_palm'),('phoenix','canary_date_palm'),('cupressus','monterey_cypress'),('pinus','monterey_pine')] if key in species),None)
            matching=[a for a in candidates if family and family in a['id']];candidates=matching or candidates;selected=next((a for a in candidates if a['id'].endswith('_medium')),candidates[0]);bounds=selected['bounds_enu_m'];height=bounds[1][2]-bounds[0][2];factor=8/max(.1,height);r['scale']=[v*factor for v in r['scale']]
        elif candidates:selected=candidates[0]
        key=selected['id'] if selected else asset;path=catalogue_path.parent/selected['files']['lod0']['file'] if selected else LIBRARY/(asset+'.glb')
        if not path.exists():continue
        if key not in external:external[key]=templates(path);used[key]=path.relative_to(ROOT).as_posix()
        instance(external[key],r,cx,cy)
    print('SCENE',name,len(records),'kit instances',len(bpy.data.objects),'objects',flush=True)
    scene=bpy.context.scene;scene.render.engine='CYCLES';scene.cycles.samples=args.samples;scene.cycles.use_denoising=True;scene.cycles.max_bounces=6;scene.cycles.transparent_max_bounces=8
    if args.cpu:os.environ['CITYBUILD_DEVICE']='CPU'
    from device import configure;print('DEVICE',configure(scene),flush=True)
    scene.render.resolution_x=args.width;scene.render.resolution_y=round(args.width*9/16);scene.render.resolution_percentage=100;scene.render.image_settings.file_format='PNG';scene.view_settings.view_transform='AgX';scene.view_settings.look='AgX - Medium High Contrast';scene.view_settings.exposure=.6
    world=bpy.data.worlds.new('Coastal haze');world.use_nodes=True;sky=world.node_tree.nodes.new('ShaderNodeTexSky');sky.sky_type='NISHITA';sky.sun_elevation=math.radians(11);sky.sun_rotation=math.radians(210);sky.sun_disc=False;sky.air_density=1.1;sky.dust_density=1.8;world.node_tree.links.new(sky.outputs['Color'],world.node_tree.nodes.get('Background').inputs['Color']);world.node_tree.nodes.get('Background').inputs['Strength'].default_value=.24;scene.world=world
    light=bpy.data.lights.new('Warm low sun','SUN');light.energy=3.1;light.angle=math.radians(1.2);light.color=(1,.79,.59);sun=bpy.data.objects.new('Warm low sun',light);bpy.context.collection.objects.link(sun);sun.rotation_euler=(math.radians(76),math.radians(-8),math.radians(-125))
    if name=='ep004_np007':world.node_tree.nodes.get('Background').inputs['Strength'].default_value=.50
    bpy.ops.mesh.primitive_cube_add(size=1,location=(0,0,450));fog=bpy.context.object;fog.scale=(4000,4000,1500);fog.name='Atmospheric volume';mat=bpy.data.materials.new('Atmosphere');mat.use_nodes=True;nodes=mat.node_tree.nodes;nodes.clear();outnode=nodes.new('ShaderNodeOutputMaterial');volume=nodes.new('ShaderNodeVolumePrincipled');volume.inputs['Density'].default_value=.00020;volume.inputs['Color'].default_value=(.72,.77,.81,1);volume.inputs['Anisotropy'].default_value=.25;mat.node_tree.links.new(volume.outputs['Volume'],outnode.inputs['Volume']);fog.data.materials.append(mat)
    bpy.context.view_layer.update()
    def ground(x,y,expected,material=None):
        hits=[]
        for o in (terrain if material in ['lawn','earth'] else transport):
            inv=o.matrix_world.inverted();hit,p,n,face=o.ray_cast(inv@Vector((x,y,1200)),inv.to_3x3()@Vector((0,0,-1)))
            if hit and (material is None or o.data.materials[o.data.polygons[face].material_index].name.split('.')[0]==material):hits.append((o.matrix_world@p).z)
        return min(hits,key=lambda z:abs(z-expected)) if hits else (None if material else expected)
    # Three different named streets, well inside the package, facing real facade runs.
    roads=read_json(folder/'roads.json.gz')['roads'];candidates=[]
    for r in roads:
        if r['class'] not in ['residential','tertiary','secondary','primary','unclassified'] or r['bridge'] or r['tunnel']:continue
        if name=='ep004_np007' and r.get('name') not in ['Sansome Street','California Street','Sacramento Street','Pine Street','Montgomery Street','Battery Street']:continue
        pts=r['points_enu_m']
        for a,b in zip(pts,pts[1:]):
            a=Vector(a);b=Vector(b);d=b-a;d.z=0
            if d.length<14:continue
            mid=(a+b)*.5;d.normalize();score=math.hypot(mid.x-cx,mid.y-cy)
            if abs(mid.x-cx)>185 or abs(mid.y-cy)>185 or (PROT>0 and abs(mid.x)<PROT+23 and abs(mid.y)<PROT+23):continue
            candidates.append((score,r,mid,d))
    choices=[];names=set();obstacles=[Vector((r['position_enu_m'][0]-cx,r['position_enu_m'][1]-cy,0)) for r in inst if r['asset'].startswith('tree') or 'pole' in r['asset']]
    for score,r,mid,d in sorted(candidates,key=lambda q:q[0]):
        key=r.get('name') or r['source_id']
        if key in names:continue
        chosen=None
        for side in ([-1,1] if name=='ep004_np007' or (name=='em002_np003' and len(choices)>0) else [1,-1]):
            n=Vector((-d.y,d.x,0))*side;eye=mid+n*(r['width_m']/2+1.05)-Vector((cx,cy,0))
            for step in [0,2,-2,4,-4,6,-6,9,-9]:
                q=eye+d*step;z=ground(q.x,q.y,eye.z,'concrete')
                sight=(d*32-n*(r['width_m']+.5)).normalized();clear=True
                if footprints.occupied(q.x+cx,q.y+cy) or footprints.occupied(q.x+cx+sight.x*3,q.y+cy+sight.y*3):continue
                for o in obstacles:
                    delta=o-q;t=delta.x*sight.x+delta.y*sight.y;side_distance=abs(delta.x*sight.y-delta.y*sight.x)
                    if math.hypot(delta.x,delta.y)<2.4 or (0<t<14 and side_distance<1.1):clear=False;break
                if z is not None and clear:q.z=z+1.7;chosen=(q,n);break
            if chosen:break
        if chosen is None:continue
        choices.append((r,mid,d,*chosen));names.add(key)
        if len(choices)==3:break
    if len(choices)<3 and not args.recipe:print('FEWER THAN THREE STREET VIEWS',name,len(choices),flush=True)
    shots=[]
    for idx,(r,mid,d,eye,n) in enumerate(choices):
        # Put the opposite street elevation into the background, rather than aiming at sky.
        if abs(eye.x+d.x*65)>220 or abs(eye.y+d.y*65)>220:d=-d
        if name=='em002_np003' and idx==2 and ground(eye.x+d.x*30,eye.y+d.y*30,eye.z)>eye.z+.5:d=-d
        target=eye+d*(8 if name=='ep004_np007' and idx>0 else 28 if idx==0 else 32)-n*(r['width_m']+.5);target.z=ground(target.x,target.y,eye.z-1.7)+3.1
        shots.append((f'person-{idx+1}',eye,target,32,r.get('name'),1.7))
    if shots:
        eye=shots[0][1]-Vector((0,0,1.4));target=shots[0][2]-Vector((0,0,1.4));shots.append(('cat',eye,target,30,shots[0][4],.3));z=choices[0][1].z;shots.append(('aerial',Vector((-300,230,z+220)) if name=='ep000_np001' else Vector((-240,-270,z+250)),Vector((60,130,z+10)) if name=='ep000_np001' else Vector((35,40,z+15)),40,'neighboring far context; protected original world excluded',None))
    if not shots and not args.recipe:zs=sorted((o.matrix_world@Vector(c)).z for o in bpy.context.scene.objects if o.type=='MESH' for c in o.bound_box) or [0.0];z=zs[len(zs)//2];shots.append(('aerial',Vector((-240,-270,z+250)),Vector((35,40,z+15)),40,'aerial only: no street in this tile to look along',None))
    if args.recipe:
        shots=[]
        for r in read_json(args.recipe)['shots']:
            eye=Vector(r['position_enu_m'])-Vector((cx,cy,0));target=Vector(r['target_enu_m'])-Vector((cx,cy,0));eyeheight=r.get('eye_height_m')
            if eyeheight is not None:
                surface=ground(eye.x,eye.y,eye.z-eyeheight,r.get('ground_material','concrete'))
                if surface is None:raise ValueError('Requested pedestrian camera has no delivered ground surface: '+r['id'])
                eye.z=surface+eyeheight
            shots.append((r['id'],eye,target,r.get('lens_mm',36),r['description'],eyeheight))
    # Populate only verified slots with the other task's actual vehicle library.
    # Refuse contacts that a rigid root cannot fit within 8 mm. Nothing is modeled here.
    parked=[];pending_cars=[];catalogue=STREETLIB/'catalogue.json'
    if catalogue.exists():
        carassets=[a for a in read_json(catalogue)['assets'] if a.get('category')=='vehicles' and 'car' in a.get('replaces',[]) and a.get('nominal_dimensions_m',[99,99,99])[0]<=5.4 and a['nominal_dimensions_m'][1]<=2.0 and a['nominal_dimensions_m'][2]<=2.0];carcache={}
        for ix,slot in enumerate(read_json(folder/'parking-slots.json.gz')):
            if not carassets or ix%3==1:continue
            if any(math.hypot(slot['position_enu_m'][0]-cx-shot[1].x,slot['position_enu_m'][1]-cy-shot[1].y)<8 for shot in shots if shot[5] is not None):continue
            asset=carassets[ix%len(carassets)];path=catalogue.parent/asset['files']['lod0']['file']
            if not path.exists():continue
            yaw=math.radians(slot['yaw_degrees_enu']);co,si=math.cos(yaw),math.sin(yaw);pos=np.array(slot['position_enu_m']);contact=np.array(asset['ground_contacts_enu_m']);rotation=np.array([[co,-si],[si,co]]);xy=contact[:,:2]@rotation.T+pos[:2];z=np.array([ground(x-cx,y-cy,pos[2]) for x,y in xy]);plane=np.linalg.lstsq(np.column_stack([xy-pos[:2],np.ones(len(xy))]),z,rcond=None)[0];error=z-(xy-pos[:2])@plane[:2]-plane[2]
            if max(abs(error))>.008:continue
            forward=Vector((co,si,plane[0]*co+plane[1]*si)).normalized();normal=Vector((-plane[0],-plane[1],1)).normalized();left=normal.cross(forward).normalized();matrix=Matrix(((*forward,0),(*left,0),(*normal,0),(0,0,0,1))).transposed();matrix.translation=Vector((pos[0],pos[1],plane[2]+.002))
            pending_cars.append((asset['id'],path,{'position_enu_m':pos.tolist(),'yaw_degrees_enu':slot['yaw_degrees_enu'],'scale':[1,1,1],'matrix_enu':[list(row) for row in matrix]}));parked.append({'slot':slot['id'],'asset':asset['id'],'max_plane_residual_m':float(max(abs(error)))});used[asset['id']]=path.relative_to(ROOT).as_posix()
        for key,path,r in pending_cars:
            if key not in carcache:carcache[key]=templates(path)
            instance(carcache[key],r,cx,cy)
    assemble_kit();shade(root/'palette.json');context_materials()
    captures=[]
    for shot,loc,target,lens,street,eyeheight in shots:
        if args.shot and shot!=args.shot:continue
        scene.view_settings.exposure=args.exposure if args.exposure is not None else 1.80 if name=='ep004_np007' and shot!='aerial' else .6
        cam=camera(loc,target,lens);path=out/(shot+'.png');scene.render.filepath=str(path);bpy.ops.render.render(write_still=True);captures.append({'file':path.name,'shot':shot,'street':street,'eye_height_m':eyeheight,'camera_tile_center_relative_enu_m':list(loc),'target':list(target),'lens_mm':lens,'exposure':scene.view_settings.exposure});bpy.data.objects.remove(cam,do_unlink=True)
    renderer_file='renderer-'+renderer_hash+'.py';(out/renderer_file).write_bytes(renderer_source)
    write_json(out/'cameras.json',{'tile':name,'seconds':round(time.time()-started,3),'shots':captures,'landmark_assets':landmark_assets,'recipe':str(args.recipe.relative_to(ROOT)) if args.recipe else None,'external_assets':used,'external_file_sha256':{key:sha(ROOT/path) for key,path in used.items()},'parked_cars':len(parked),'vehicle_bindings':parked,'context_tiles':len(contexts),'context_manifest_sha256':sha(folder/'Context/manifest.json') if (folder/'Context/manifest.json').exists() else None,'surface_shader_sha256':sha(CODE/'render.py'),'camera_helper_sha256':sha(CODE/'a2_camera.py'),'manifest_sha256':sha(folder/'manifest.json'),'kit_sha256':sha(NEXT/'Kit/catalogue.json'),'renderer_sha256':renderer_hash,'renderer_file':renderer_file},True);print('RENDERED',name,time.time()-started,flush=True)
if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('--tile');ap.add_argument('--output-root',default=str(NEXT));ap.add_argument('--width',type=int,default=1600);ap.add_argument('--samples',type=int,default=48);ap.add_argument('--shot');ap.add_argument('--recipe',type=Path);ap.add_argument('--exposure',type=float);ap.add_argument('--cpu',action='store_true');args=ap.parse_args(sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else [])
    for name in [args.tile] if args.tile else TRIALS:render(name,args)

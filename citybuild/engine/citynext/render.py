"""Blender review of delivered tile meshes and instances (shared scene helpers for the renderers)."""
import bpy,sys,os,math,json,gzip,argparse,time
from pathlib import Path
from mathutils import Vector,Matrix

sys.path.insert(0,str(Path(__file__).resolve().parent))
from common import *
from blender_compat import physical_sky
def read(p):return json.loads(gzip.decompress(p.read_bytes()) if p.suffix=='.gz' else p.read_bytes())
def import_glb(path):
    temp=None
    if path.suffix=='.gz':
        temp=TMP/'render-input'/str(os.getpid())/path.parent.name/path.stem;temp.parent.mkdir(parents=True,exist_ok=True);temp.write_bytes(gzip.decompress(path.read_bytes()));path=temp
    before=set(bpy.data.objects);bpy.ops.import_scene.gltf(filepath=str(path));objects=list(set(bpy.data.objects)-before)
    if temp:temp.unlink()
    return objects
def shade(palette_path=None):
    palette=read(palette_path or NEXT/'palette.json')['materials']
    textures={'asphalt':'asphalt_02_diff_2k.png','concrete':'white_stucco_02_diff_2k.png','lawn':'leafy_grass_diff_2k.png','earth':'grass_ground_diff_2k.png'}
    for m in bpy.data.materials:
        key=m.name.split('.')[0]
        if key not in palette or not m.use_nodes:continue
        nodes=m.node_tree.nodes;links=m.node_tree.links;bsdf=next((n for n in nodes if n.type=='BSDF_PRINCIPLED'),None)
        if not bsdf:continue
        base=palette[key]['base_color_linear'];bsdf.inputs['Base Color'].default_value=(*base,1)
        if key=='lobby_glass':
            # Thin storefront glazing: rooms are delivered geometry behind it.
            bsdf.inputs['Roughness'].default_value=.15;bsdf.inputs['Metallic'].default_value=.05;bsdf.inputs['Transmission Weight'].default_value=.72;bsdf.inputs['IOR'].default_value=1.45;bsdf.inputs['Alpha'].default_value=.34;continue
        if key=='interior_light':
            bsdf.inputs['Emission Color'].default_value=(*base,1);bsdf.inputs['Emission Strength'].default_value=1.5;continue
        if key=='glass':
            bsdf.inputs['Roughness'].default_value=.24;bsdf.inputs['Metallic'].default_value=.28;continue
        if key.startswith('car'):
            bsdf.inputs['Coat Weight'].default_value=.45;bsdf.inputs['Coat Roughness'].default_value=.28
        if key in ['leaves','bark'] and any(n.type=='TEX_IMAGE' for n in nodes):continue
        texcoord=nodes.new('ShaderNodeNewGeometry');noise=nodes.new('ShaderNodeTexNoise');noise.inputs['Scale'].default_value=2.3;noise.inputs['Detail'].default_value=3;links.new(texcoord.outputs['Position'],noise.inputs['Vector'])
        ramp=nodes.new('ShaderNodeValToRGB');ramp.color_ramp.elements[0].position=.16;ramp.color_ramp.elements[1].position=.85;ramp.color_ramp.elements[0].color=(*[c*.72 for c in base],1);ramp.color_ramp.elements[1].color=(*[min(1,c*1.13) for c in base],1);links.new(noise.outputs['Fac'],ramp.inputs[0]);links.new(ramp.outputs[0],bsdf.inputs['Base Color'])
        bump=nodes.new('ShaderNodeBump');bump.inputs['Strength'].default_value=.22;bump.inputs['Distance'].default_value=.025
        fine=nodes.new('ShaderNodeTexNoise');fine.inputs['Scale'].default_value=70;fine.inputs['Detail'].default_value=2;links.new(texcoord.outputs['Position'],fine.inputs['Vector']);links.new(fine.outputs['Fac'],bump.inputs['Height']);links.new(bump.outputs['Normal'],bsdf.inputs['Normal'])
        if key.startswith('timber') or key.endswith('_timber'):
            wave=nodes.new('ShaderNodeTexWave');wave.wave_type='BANDS';wave.bands_direction='Z';wave.inputs['Scale'].default_value=4.5;wave.inputs['Distortion'].default_value=.12;links.new(texcoord.outputs['Position'],wave.inputs['Vector']);links.new(wave.outputs['Fac'],bump.inputs['Height']);bump.inputs['Distance'].default_value=.018
        if key.endswith('_body') or key.endswith('_timber'):
            # Low-contrast streaking on real wall surfaces, stretched vertically.
            scale=nodes.new('ShaderNodeVectorMath');scale.operation='MULTIPLY';scale.inputs[1].default_value=(1.8,1.8,.16);links.new(texcoord.outputs['Position'],scale.inputs[0]);streak=nodes.new('ShaderNodeTexNoise');streak.inputs['Scale'].default_value=1;streak.inputs['Detail'].default_value=2;links.new(scale.outputs[0],streak.inputs['Vector']);wear=nodes.new('ShaderNodeMixRGB');wear.blend_type='MULTIPLY';wear.inputs[0].default_value=.23;links.new(ramp.outputs[0],wear.inputs[1]);links.new(streak.outputs['Fac'],wear.inputs[2]);links.new(wear.outputs[0],bsdf.inputs['Base Color'])
        if key=='wood':
            uv=nodes.new('ShaderNodeTexCoord');wave=nodes.new('ShaderNodeTexWave');wave.wave_type='BANDS';wave.bands_direction='X';wave.inputs['Scale'].default_value=8;wave.inputs['Distortion'].default_value=.08;links.new(uv.outputs['UV'],wave.inputs['Vector']);links.new(wave.outputs['Fac'],bump.inputs['Height']);bump.inputs['Distance'].default_value=.008
        if key.endswith('_shingle') or (palette_path is not None and key=='stone'):
            separate=nodes.new('ShaderNodeSeparateXYZ');links.new(texcoord.outputs['Position'],separate.inputs[0]);along=nodes.new('ShaderNodeMath');along.operation='ADD';links.new(separate.outputs['X'],along.inputs[0]);links.new(separate.outputs['Y'],along.inputs[1]);coords=nodes.new('ShaderNodeCombineXYZ');links.new(along.outputs[0],coords.inputs['X']);links.new(separate.outputs['Z'],coords.inputs['Y']);brick=nodes.new('ShaderNodeTexBrick');links.new(coords.outputs[0],brick.inputs['Vector']);brick.inputs['Scale'].default_value=1;brick.inputs['Brick Width'].default_value=.24 if key.endswith('_shingle') else .75;brick.inputs['Row Height'].default_value=.16 if key.endswith('_shingle') else .25;brick.inputs['Mortar Size'].default_value=.007;links.new(brick.outputs['Fac'],bump.inputs['Height']);bump.inputs['Distance'].default_value=.010
        if key in textures:
            p=TEXTURES/textures[key]
            if p.exists():
                tex=nodes.new('ShaderNodeTexImage');tex.image=bpy.data.images.load(str(p),check_existing=True);tex.projection='BOX';tex.projection_blend=.25
                scale=nodes.new('ShaderNodeVectorMath');scale.operation='SCALE';scale.inputs[3].default_value=1/3;links.new(texcoord.outputs['Position'],scale.inputs[0]);links.new(scale.outputs[0],tex.inputs['Vector'])
                mix=nodes.new('ShaderNodeMixRGB');mix.blend_type='MULTIPLY';mix.inputs[0].default_value=.48;links.new(ramp.outputs[0],mix.inputs[1]);links.new(tex.outputs['Color'],mix.inputs[2]);links.new(mix.outputs[0],bsdf.inputs['Base Color'])

def camera(loc,target,lens=36):
    data=bpy.data.cameras.new('ReviewCamera');obj=bpy.data.objects.new('ReviewCamera',data);bpy.context.collection.objects.link(obj);obj.location=loc;obj.rotation_euler=(Vector(target)-obj.location).to_track_quat('-Z','Y').to_euler();data.lens=lens;data.clip_end=3000;bpy.context.scene.camera=obj
    return obj
def render_tile(name,args):
    start=time.time();folder=LEGACY_TILES/name
    if not (folder/'manifest.json').exists():
        if args.ready:print('PENDING',name,flush=True);return
        raise FileNotFoundError(folder/'manifest.json')
    manifest=read(folder/'manifest.json')
    if manifest.get('generator_sha256')!=generator_digest():
        if args.ready:print('PENDING stale package',name,flush=True);return
        raise ValueError('Stale package '+name)
    provenance={'tile_manifest_sha256':sha(folder/'manifest.json'),'library_manifest_sha256':sha(LIBRARY/'manifest.json'),'render_script_sha256':sha(Path(__file__))};record_path=REPORTS/'review'/(name+'-cameras.json')
    if args.resume and record_path.exists():
        previous=read(record_path)
        if previous.get('provenance')==provenance and len(previous['shots'])==3 and all((REPORTS/'review'/s['file']).exists() for s in previous['shots']):print('CACHED render',name,flush=True);return
    bpy.ops.wm.read_factory_settings(use_empty=True);ox,oy,_=manifest['origin_enu_m'];cx=ox+250;cy=oy+250
    if manifest['empty_reason']:
        print('EMPTY protected tile',name,flush=True);return
    transport_objects=[]
    for role in manifest['near_roles']:
        path=folder/(role+'.glb.gz')
        if not path.exists():path=folder/(role+'.glb')
        objects=import_glb(path)
        for obj in objects:obj.location+=Vector((-250,-250,0))
        if role=='transport':transport_objects=[o for o in objects if o.type=='MESH']
    # Reuse delivered library meshes as actual linked instances, not render-only stand-ins.
    library={};inst=read(folder/'instances.json.gz')
    for asset in sorted({r['asset'] for r in inst}):
        path=LIBRARY/(asset+'.glb')
        if not path.exists():raise FileNotFoundError(path)
        objects=import_glb(path);library[asset]=objects
        for obj in objects:obj.hide_render=True;obj.hide_viewport=True
    for r in inst:
        tr=Matrix.Translation(Vector((r['position_enu_m'][0]-cx,r['position_enu_m'][1]-cy,r['position_enu_m'][2])))@Matrix.Rotation(math.radians(r['yaw_degrees_enu']),4,'Z')@Matrix.Rotation(math.radians(-r.get('pitch_degrees_enu',0)),4,'Y')@Matrix.Diagonal(Vector((*r['scale'],1)))
        for template in library[r['asset']]:
            obj=template.copy();obj.data=template.data;obj.hide_render=False;obj.hide_viewport=False;obj.matrix_world=tr@template.matrix_world;bpy.context.collection.objects.link(obj)
    shade();scene=bpy.context.scene;scene.render.engine='CYCLES';scene.cycles.samples=args.samples;scene.cycles.use_denoising=True;scene.cycles.max_bounces=5;scene.cycles.transparent_max_bounces=8
    from device import configure;print('DEVICE',configure(scene),flush=True)
    scene.render.resolution_x=args.width;scene.render.resolution_y=round(args.width*9/16);scene.render.resolution_percentage=100;scene.render.image_settings.file_format='PNG';scene.view_settings.view_transform='AgX';scene.view_settings.exposure=.7
    world=bpy.data.worlds.new('Hazy coastal sky');world.use_nodes=True;sky=world.node_tree.nodes.new('ShaderNodeTexSky');physical_sky(sky,sun_elevation=math.radians(13),sun_rotation=math.radians(235),sun_disc=False,air_density=1.1,dust_density=1.5);world.node_tree.links.new(sky.outputs['Color'],world.node_tree.nodes.get('Background').inputs['Color']);world.node_tree.nodes.get('Background').inputs['Strength'].default_value=.22;scene.world=world
    light=bpy.data.lights.new('Low warm sun','SUN');light.energy=3.5;light.angle=math.radians(2);light.color=(1,.76,.52);sun=bpy.data.objects.new('Low warm sun',light);bpy.context.collection.objects.link(sun);sun.rotation_euler=(math.radians(72),math.radians(-12),math.radians(-120))
    bpy.ops.mesh.primitive_cube_add(size=1,location=(0,0,350));fog=bpy.context.object;fog.name='Coastal aerial haze';fog.scale=(2600,2600,1000);mat=bpy.data.materials.new('Atmosphere');mat.use_nodes=True;nodes=mat.node_tree.nodes;nodes.clear();out=nodes.new('ShaderNodeOutputMaterial');volume=nodes.new('ShaderNodeVolumePrincipled');volume.inputs['Density'].default_value=.00018;volume.inputs['Color'].default_value=(.78,.81,.84,1);volume.inputs['Anisotropy'].default_value=.35;mat.node_tree.links.new(volume.outputs['Volume'],out.inputs['Volume']);fog.data.materials.append(mat)
    graph=read(folder/'roads.json.gz');roads=[r for r in graph['roads'] if r['class'] in ['residential','tertiary','secondary','primary','unclassified'] and not r['bridge'] and not r['tunnel'] and len(r['points_enu_m'])>1]
    # Prefer a road near the centre with a long view remaining inside the package.
    candidates=[]
    for r in roads:
        pts=r['points_enu_m']
        for a,b in zip(pts,pts[1:]):
            va=Vector(a);vb=Vector(b);mid=(va+vb)/2;d=vb-va;d.z=0
            if d.length<5:continue
            d.normalize();local=Vector((mid.x-cx,mid.y-cy,mid.z));score=math.hypot(local.x,local.y)
            if abs(local.x)<170 and abs(local.y)<170 and not (abs(mid.x)<770 and abs(mid.y)<770):candidates.append((score,r,mid,d))
    if candidates:
        _,road,mid,d=min(candidates,key=lambda x:x[0]);n=Vector((-d.y,d.x,0));eye=mid+n*(road['width_m']/2+1);eye.x-=cx;eye.y-=cy
        crooked=next((r for r in roads if r['source_id']=='osm/way/402111597'),None) if name=='ep001_np009' else None
        if crooked:
            ends=[Vector(crooked['points_enu_m'][0]),Vector(crooked['points_enu_m'][-1])];upper=max(ends,key=lambda p:p.z);lower=min(ends,key=lambda p:p.z);d=upper-lower;d.z=0;d.normalize();n=Vector((-d.y,d.x,0));eye=lower-d*7+n*(crooked['width_m']/2+.8)-Vector((cx,cy,0));road=crooked
        def active(q):return -242<q.x<242 and -242<q.y<242 and not(abs(q.x+cx)<760 and abs(q.y+cy)<760)
        if not active(eye+d*80) and active(eye-d*80):d=-d
        elif active(eye-d*80) and (eye+d*80).length>(eye-d*80).length:d=-d
        target=upper-Vector((cx,cy,0)) if crooked else eye+d*75;target.z=eye.z+4
        # Street height from the exact delivered grid, avoiding under-pavement cameras on a grade.
        import struct
        buf=(folder/'ground.f32').read_bytes();gi=max(0,min(250,round((eye.x+250)/2)));gj=max(0,min(250,round((eye.y+250)/2)));ground=struct.unpack_from('<f',buf,(gj*251+gi)*4)[0]+.14
        # Ray cast only the delivered transport role: foliage/roofs must not lift
        # the review camera. This makes the 30 cm shot a measured mesh clearance.
        bpy.context.view_layer.update();hits=[]
        for obj in transport_objects:
            inverse=obj.matrix_world.inverted();origin=inverse@Vector((eye.x,eye.y,1000));direction=inverse.to_3x3()@Vector((0,0,-1));hit,loc,normal,_=obj.ray_cast(origin,direction)
            if hit:hits.append((obj.matrix_world@loc).z)
        if hits:ground=min(hits,key=lambda z:abs(z-ground))
        eye.z=ground;target_heights=[]
        for obj in transport_objects:
            inverse=obj.matrix_world.inverted();hit,loc,normal,_=obj.ray_cast(inverse@Vector((target.x,target.y,1000)),inverse.to_3x3()@Vector((0,0,-1)))
            if hit:target_heights.append((obj.matrix_world@loc).z)
        target.z=(min(target_heights,key=lambda z:abs(z-ground)) if target_heights else ground)+1.7
    else:eye=Vector((-70,-70,30));target=Vector((0,0,30));ground=30
    shots=[('person',eye+Vector((0,0,1.7)),target,35),('cat',eye+Vector((0,0,.3)),target-Vector((0,0,1.4)),30),('aerial',Vector((-360,-390,max(ground,0)+420)),Vector((0,0,max(ground,0)+20)),43)]
    outdir=REPORTS/'review';outdir.mkdir(parents=True,exist_ok=True);records=[]
    for shot,loc,target,lens in shots:
        if args.shot and shot!=args.shot:continue
        scene.view_settings.exposure=1.3 if name in ['ep004_np007','ep005_np007'] and shot!='aerial' else .7
        cam=camera(loc,target,lens);path=outdir/f'{name}-{shot}.png';scene.render.filepath=str(path);bpy.ops.render.render(write_still=True);records.append({'shot':shot,'camera_tile_center_relative_enu_m':list(loc),'target':list(target),'lens_mm':lens,'file':path.name});bpy.data.objects.remove(cam,do_unlink=True)
    (outdir/(name+'-cameras.json')).write_text(json.dumps({'tile':name,'seconds':time.time()-start,'shots':records,'provenance':provenance},indent=2))
    print('RENDERED',name,time.time()-start,flush=True)
if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('--tile');ap.add_argument('--pilot',action='store_true');ap.add_argument('--width',type=int,default=1280);ap.add_argument('--samples',type=int,default=32);ap.add_argument('--shot');ap.add_argument('--resume',action='store_true');ap.add_argument('--ready',action='store_true');a=ap.parse_args(sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else [])
    names=[a.tile] if a.tile else read(DATA/'index.json')['pilot']
    for name in names:render_tile(name,a)

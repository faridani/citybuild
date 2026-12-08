"""Street survey: Cycles views along every street of one tile, with its neighbours.

    blender --background --factory-startup --python citybuild/engine/citynext/f6_audit_render.py --
        --tile em002_nm002 --out <folder> [--root <workspace>/city] [--width 800] [--samples 12]
        [--spacing 60] [--only cat,drv,aerial] [--limit N] [--cameras-only] [--blend scene.blend] [--cameras earlier/cameras.json]

Cameras every --spacing metres along every drivable street of the tile, in both directions, at a cat's eye (0.25 m
above the pavement) and a driver's (1.2 m above the right-hand lane), in low warm sun; plus three aerial obliques.
Edge-adjacent neighbour tiles are loaded as near geometry (kit instances within 160 m of the tile only), the next ring
as far meshes. Parked cars fill two of three verified kerb slots with the street library's vehicles, as in
a2_render.py. Review only; writes images and cameras.json into --out; never writes into a package."""
import bpy,sys,math,json,argparse,time,gzip
sys.dont_write_bytecode=True
import numpy as np
from pathlib import Path
from mathutils import Vector,Matrix
sys.path.insert(0,str(Path(__file__).resolve().parent))
from common import *
from blender_compat import physical_sky
from render import import_glb,shade,camera
from a2_render import templates,kit_template,instance,context_materials
DRIVE={'primary','secondary','tertiary','residential','unclassified','living_street','primary_link','secondary_link','tertiary_link'}
SPECIES=[('lophostemon','brisbane_box'),('tristania','brisbane_box'),('platanus','london_plane'),('ficus','ficus'),('prunus','flowering_plum'),('ginkgo','ginkgo'),('eucalyptus','eucalyptus'),('quercus','coast_live_oak'),('metrosideros','new_zealand_christmas'),('pittosporum','victorian_box'),('washingtonia','mexican_fan_palm'),('phoenix','canary_date_palm'),('cupressus','monterey_cypress'),('pinus','monterey_pine')]

def protected(x,y):return PROT>0 and abs(x)<PROT and abs(y)<PROT
def load_tile(name,root,cx,cy,keep,kits,raw,catalogue,external,transport,terrain,cars=True):
    """keep(x,y) selects kit/library instances; meshes load whole."""
    folder=root/name;m=read_json(folder/'manifest.json');ox,oy,_=m['origin_enu_m']
    for role in m['near_roles']:
        for obj in import_glb(folder/(role+'.glb.gz')):
            obj.location+=Vector((ox-cx,oy-cy,0))
            if obj.type=='MESH' and role=='transport':transport.append(obj)
            if obj.type=='MESH' and role=='terrain':terrain.append(obj)
    kit=read_json(NEXT/'Kit/catalogue.json')
    for r in read_json(folder/'kit-instances.json.gz'):
        if not keep(*r['position_enu_m'][:2]):continue
        key=(r['asset'],r['scheme'])
        if key not in kits:
            if r['asset'] not in raw:raw[r['asset']]=kit_template(NEXT/'Kit'/kit['assets'][r['asset']]['lods'][0]['file'])
            made=[]
            for template in raw[r['asset']]:
                obj=template.copy();obj.data=template.data.copy();bpy.context.collection.objects.link(obj)
                for index,mat in enumerate(obj.data.materials):
                    mapped=r['material_overrides'].get(mat.name.split('.')[0])
                    if mapped:
                        material=bpy.data.materials.get(mapped)
                        if not material:material=mat.copy();material.name=mapped
                        obj.data.materials[index]=material
                made.append(obj)
            kits[key]=made
        instance(kits[key],r,cx,cy)
    for source in read_json(folder/'instances.json.gz'):
        r=dict(source);asset=r['asset']
        if asset=='car' or not keep(*r['position_enu_m'][:2]):continue
        candidates=[a for a in catalogue['assets'] if asset in a.get('replaces',[]) or a['id']==asset];selected=None
        if candidates and asset.startswith('tree'):
            species=str(r.get('species','')).lower();family=next((v for k,v in SPECIES if k in species),None)
            candidates=[a for a in candidates if family and family in a['id']] or candidates;selected=next((a for a in candidates if a['id'].endswith('_medium')),candidates[0]);b=selected['bounds_enu_m'];factor=8/max(.1,b[1][2]-b[0][2]);r['scale']=[v*factor for v in r['scale']]
        elif candidates:selected=candidates[0]
        if selected:key=selected['id'];path=STREETLIB/selected['files']['lod0']['file']
        else:
            # No detailed street-library asset (library not built, or none replaces this one): the plain instance library.
            key=asset;path=LIBRARY/(asset+'.glb')
            if not path.exists():continue
        if key not in external:external[key]=templates(path)
        if 'pitch_degrees_enu' in r and 'matrix_enu' not in r:
            tr=Matrix.Translation(Vector(r['position_enu_m']))@Matrix.Rotation(math.radians(r['yaw_degrees_enu']),4,'Z')@Matrix.Rotation(math.radians(-r['pitch_degrees_enu']),4,'Y')@Matrix.Diagonal(Vector((*r['scale'],1)));r['matrix_enu']=[list(row) for row in tr]
        instance(external[key],r,cx,cy)
    return m

def seat_cars(name,root,cx,cy,keep,catalogue,external,ground,avoid,pending):
    cars=[a for a in catalogue['assets'] if a.get('category')=='vehicles' and 'car' in a.get('replaces',[]) and a.get('nominal_dimensions_m',[99]*3)[0]<=5.4 and a['nominal_dimensions_m'][1]<=2.0 and a['nominal_dimensions_m'][2]<=2.0];placed=0
    if not cars:return 0   # no street library: no parked cars
    for ix,slot in enumerate(read_json(root/name/'parking-slots.json.gz')):
        if ix%3==1 or not keep(*slot['position_enu_m'][:2]):continue
        if any(math.hypot(slot['position_enu_m'][0]-a[0],slot['position_enu_m'][1]-a[1])<6 for a in avoid):continue
        asset=cars[ix%len(cars)];path=STREETLIB/asset['files']['lod0']['file'];yaw=math.radians(slot['yaw_degrees_enu']);co,si=math.cos(yaw),math.sin(yaw);pos=np.array(slot['position_enu_m']);contact=np.array(asset['ground_contacts_enu_m']);xy=contact[:,:2]@np.array([[co,-si],[si,co]]).T+pos[:2]
        z=np.array([ground(x-cx,y-cy,pos[2]) for x,y in xy])
        if any(v is None for v in z):continue
        z=z.astype(float);plane=np.linalg.lstsq(np.column_stack([xy-pos[:2],np.ones(len(xy))]),z,rcond=None)[0]
        if max(abs(z-(xy-pos[:2])@plane[:2]-plane[2]))>.03:continue
        forward=Vector((co,si,plane[0]*co+plane[1]*si)).normalized();normal=Vector((-plane[0],-plane[1],1)).normalized();left=normal.cross(forward).normalized();mx=Matrix(((*forward,0),(*left,0),(*normal,0),(0,0,0,1))).transposed();mx.translation=Vector((pos[0],pos[1],plane[2]+.002))
        pending.append((asset['id'],path,{'position_enu_m':pos.tolist(),'yaw_degrees_enu':slot['yaw_degrees_enu'],'scale':[1,1,1],'matrix_enu':[list(row) for row in mx]}));placed+=1
    return placed

def stations(roads,inside,spacing):
    """Every drivable centreline sampled at spacing/2 + k*spacing, kept where inside(x,y)."""
    out=[]
    for r in roads:
        if r['class'] not in DRIVE or r.get('bridge') or r.get('tunnel') or r.get('landmark_owner'):continue
        p=np.asarray(r['points_enu_m'],float)
        if len(p)<2:continue
        seg=np.linalg.norm(np.diff(p[:,:2],axis=0),axis=1);s=np.r_[0,np.cumsum(seg)];total=s[-1]
        for d in np.arange(min(spacing/2,total/2),total,spacing):
            k=min(np.searchsorted(s,d,side='right')-1,len(seg)-1);t=(d-s[k])/max(seg[k],1e-9);q=p[k]+(p[k+1]-p[k])*t;tangent=(p[k+1,:2]-p[k,:2])/max(seg[k],1e-9)
            if inside(q[0],q[1]):out.append({'road':r.get('name') or r['source_id'],'road_id':r['id'],'class':r['class'],'width':r['width_m'],'oneway':r.get('oneway'),'station_m':round(float(d),1),'xy':q[:2].tolist(),'z':float(q[2]),'tangent':tangent.tolist()})
    return out

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--tile',required=True);ap.add_argument('--root',default=str(NEXT));ap.add_argument('--out',required=True);ap.add_argument('--width',type=int,default=800);ap.add_argument('--samples',type=int,default=12);ap.add_argument('--spacing',type=float,default=60);ap.add_argument('--only',default='cat,drv,aerial');ap.add_argument('--limit',type=int,default=0);ap.add_argument('--cameras-only',action='store_true');ap.add_argument('--no-neighbours',action='store_true');ap.add_argument('--start',type=int,default=0);ap.add_argument('--fog',action='store_true');ap.add_argument('--cameras',help='cameras.json of an earlier pass: render exactly those views (before/after pairs)');ap.add_argument('--blend',help='scene cache: saved after the first pass, reopened to render more views without rebuilding the scene');ap.add_argument('--recipe',help='JSON list of {id,eye_enu_m,target_enu_m,lens?,eye_height_m?,target_height_m?}')
    a=ap.parse_args(sys.argv[sys.argv.index('--')+1:]);root=(ROOT/a.root).resolve();out=Path(a.out).resolve();out.mkdir(parents=True,exist_ok=True);started=time.time();name=a.tile
    if a.blend and Path(a.blend).exists() and (out/'cameras.json').exists():
        bpy.ops.wm.open_mainfile(filepath=str(Path(a.blend).resolve()));record=json.loads((out/'cameras.json').read_text())
        shots=[{**s,'eye':Vector(s['eye']),'target':Vector(s['target'])} for s in record['shots']];scene=bpy.context.scene
        scene.cycles.samples=a.samples;scene.render.resolution_x=a.width;scene.render.resolution_y=round(a.width*9/16);from device import configure;configure(scene)
        print('OPENED',a.blend,len(shots),'shots',round(time.time()-started,1),'s',flush=True);return render_shots(a,out,shots,scene,started,name)
    bpy.ops.wm.read_factory_settings(use_empty=True);m=read_json(root/name/'manifest.json');ox,oy,_=m['origin_enu_m'];cx,cy=ox+250,oy+250;i,j=tile_ij(name)
    catalogue=read_json(STREETLIB/'catalogue.json') if (STREETLIB/'catalogue.json').exists() else {'assets':[]};kits={};raw={};external={};transport=[];terrain=[]
    own=lambda x,y:ox<=x<ox+500 and oy<=y<oy+500
    near=lambda x,y:ox-160<=x<ox+660 and oy-160<=y<oy+660
    load_tile(name,root,cx,cy,lambda x,y:True,kits,raw,catalogue,external,transport,terrain)
    loaded=[name];far=[]
    for di in [-2,-1,0,1,2]:
        for dj in [-2,-1,0,1,2]:
            if di==dj==0:continue
            t=tile_id(i+di,j+dj);f=root/t
            if not (f/'manifest.json').exists():continue
            if abs(di)+abs(dj)==1 and not a.no_neighbours:load_tile(t,root,cx,cy,near,kits,raw,catalogue,external,transport,terrain);loaded.append(t)
            elif (f/'far.glb.gz').exists():
                o=read_json(f/'manifest.json')['origin_enu_m']
                for obj in import_glb(f/'far.glb.gz'):obj.location+=Vector((o[0]-cx,o[1]-cy,0))
                far.append(t)
    print('LOADED',name,'near',loaded,'far',far,len(bpy.data.objects),'objects',round(time.time()-started,1),'s',flush=True)
    bpy.context.view_layer.update()
    def ground(x,y,expected,materials=None,objs=None):
        hits=[]
        for o in objs if objs is not None else transport:
            inv=o.matrix_world.inverted();hit,p,n,face=o.ray_cast(inv@Vector((x,y,max(expected+60,0) if expected<300 else 600)),inv.to_3x3()@Vector((0,0,-1)))
            if hit and (materials is None or o.data.materials[o.data.polygons[face].material_index].name.split('.')[0] in materials):hits.append((o.matrix_world@p).z)
        return min(hits,key=lambda z:abs(z-expected)) if hits else None
    roads=read_json(root/name/'roads.json.gz')['roads'];cut=read_json(root/name/'landmark-cuts.json')
    rings=[]
    for p in cut.get('packages',[]):
        for f in read_json(absolute(p['cut']))['features']:
            g=f['geometry'];polys=[g['coordinates']] if g['type']=='Polygon' else g['coordinates']
            rings+=[np.asarray(poly[0])[:,:2] for poly in polys]
    def in_cut(x,y):
        for r in rings:
            a=r;b=np.roll(r,-1,axis=0);c=((a[:,1]>y)!=(b[:,1]>y))&(x<(b[:,0]-a[:,0])*(y-a[:,1])/(b[:,1]-a[:,1]+1e-12)+a[:,0])
            if c.sum()%2:return True
        return False
    inside=lambda x,y:own(x,y) and not protected(x,y) and not in_cut(x,y)
    shots=[];only=set(a.only.split(','))
    for st in stations(roads,inside,a.spacing):
        q=Vector((st['xy'][0]-cx,st['xy'][1]-cy,st['z']));t=Vector((*st['tangent'],0))
        for sign,label in [(1,'fwd'),(-1,'rev')]:
            d=t*sign;rt=Vector((d.y,-d.x,0));base=f"{st['road'].replace(' ','')[:18]}-{round(st['xy'][0])}_{round(st['xy'][1])}-{label}"
            if 'drv' in only:
                e=q+rt*max(1.4,st['width']/4);z=ground(e.x,e.y,q.z,{'asphalt'})
                if z is not None:
                    tg=e+d*40;tz=ground(tg.x,tg.y,z,{'asphalt','concrete'});e.z=z+1.2;tg.z=(tz if tz is not None else z)+1.0;shots.append({'id':base+'-drv','eye':e,'target':tg,'lens':26,**st,'height':1.2})
            if 'cat' in only:
                for off in [1.2,1.8,0.8,2.4]:
                    e=q+rt*(st['width']/2+off);z=ground(e.x,e.y,q.z,{'concrete'})
                    if z is not None:
                        tg=e+d*14-rt*.6;tz=ground(tg.x,tg.y,z,{'concrete','asphalt'});e.z=z+.25;tg.z=(tz if tz is not None else z)+.95;shots.append({'id':base+'-cat','eye':e,'target':tg,'lens':22,**st,'height':.25});break
    if a.recipe:
        shots=[]
        for r in json.loads(Path(a.recipe).read_text()):
            e=Vector(r['eye_enu_m'])-Vector((cx,cy,0));tg=Vector(r['target_enu_m'])-Vector((cx,cy,0))
            if r.get('eye_height_m') is not None:
                z=ground(e.x,e.y,400,None,transport+terrain);e.z=(z if z is not None else e.z)+r['eye_height_m']
            if r.get('target_height_m') is not None:
                z=ground(tg.x,tg.y,400,None,transport+terrain);tg.z=(z if z is not None else tg.z)+r['target_height_m']
            shots.append({'id':r['id'],'eye':e,'target':tg,'lens':r.get('lens',30),'road':r.get('note','recipe'),'height':r.get('eye_height_m')})
        only=set()
    # Three aerial obliques over the tile's own, unprotected land.
    own_pts=[Vector((x-cx,y-cy,0)) for x in range(ox+25,ox+500,50) for y in range(oy+25,oy+500,50) if inside(x,y)]
    if 'aerial' in only and own_pts and not a.recipe:
        c=sum(own_pts,Vector())/len(own_pts);zs=[ground(p.x,p.y,40,None,transport+terrain) for p in own_pts];zs=[z for z in zs if z is not None];c.z=float(np.median(zs)) if zs else 0
        for k,(az,dist,alt) in enumerate([(225,330,190),(315,300,150),(80,320,170)]):
            v=Vector((math.cos(math.radians(az)),math.sin(math.radians(az)),0));shots.append({'id':f'aerial-{k+1}','eye':c+v*dist+Vector((0,0,alt)),'target':c+Vector((0,0,5)),'lens':30,'road':'aerial oblique','height':None})
    if a.cameras:shots=[{**s,'eye':Vector(s['eye']),'target':Vector(s['target'])} for s in json.loads(Path(a.cameras).read_text())['shots']]
    avoid=[(s['eye'].x+cx,s['eye'].y+cy) for s in shots if s['height'] is not None]
    cars=0;pending=[]
    for t in loaded:cars+=seat_cars(t,root,cx,cy,own if t==name else near,catalogue,external,lambda x,y,z:ground(x,y,z,{'asphalt'}),avoid,pending)
    # Link only after every raycast: a scene change between casts makes Blender rebuild the ground BVH.
    for key,path,r in pending:
        if key not in external:external[key]=templates(path)
        instance(external[key],r,cx,cy)
    print('SHOTS',len(shots),'cars',cars,flush=True)
    record={'tile':name,'root':a.root,'near_tiles':loaded,'far_tiles':far,'parked_cars':cars,'width':a.width,'samples':a.samples,'spacing_m':a.spacing,'shots':[{k:(list(v) if isinstance(v,Vector) else v) for k,v in s.items()} for s in shots]}
    (out/'cameras.json').write_text(json.dumps(record,indent=1))
    if a.cameras_only:return
    shade(root/'palette.json' if (root/'palette.json').exists() else None);context_materials()
    scene=bpy.context.scene;scene.render.engine='CYCLES';scene.cycles.samples=a.samples;scene.cycles.use_denoising=True;scene.cycles.max_bounces=4;scene.cycles.transparent_max_bounces=8;from device import configure;print('DEVICE',configure(scene),flush=True)
    scene.render.resolution_x=a.width;scene.render.resolution_y=round(a.width*9/16);scene.render.resolution_percentage=100;scene.render.image_settings.file_format='JPEG';scene.render.image_settings.quality=88;scene.view_settings.view_transform='AgX';scene.view_settings.look='AgX - Medium High Contrast';scene.view_settings.exposure=.6
    world=bpy.data.worlds.new('Coastal haze');world.use_nodes=True;sky=world.node_tree.nodes.new('ShaderNodeTexSky');physical_sky(sky,sun_elevation=math.radians(11),sun_rotation=math.radians(210),sun_disc=False,air_density=1.1,dust_density=1.8);world.node_tree.links.new(sky.outputs['Color'],world.node_tree.nodes.get('Background').inputs['Color']);world.node_tree.nodes.get('Background').inputs['Strength'].default_value=.24;scene.world=world
    light=bpy.data.lights.new('Warm low sun','SUN');light.energy=3.1;light.angle=math.radians(1.2);light.color=(1,.79,.59);sun=bpy.data.objects.new('Warm low sun',light);bpy.context.collection.objects.link(sun);sun.rotation_euler=(math.radians(76),math.radians(-8),math.radians(-125))
    if a.fog:
     bpy.ops.mesh.primitive_cube_add(size=1,location=(0,0,450));fog=bpy.context.object;fog.scale=(4000,4000,1500);fog.name='Atmospheric volume';mat=bpy.data.materials.new('Atmosphere');mat.use_nodes=True;nodes=mat.node_tree.nodes;nodes.clear();o=nodes.new('ShaderNodeOutputMaterial');vol=nodes.new('ShaderNodeVolumePrincipled');vol.inputs['Density'].default_value=.0002;vol.inputs['Color'].default_value=(.72,.77,.81,1);vol.inputs['Anisotropy'].default_value=.25;mat.node_tree.links.new(vol.outputs['Volume'],o.inputs['Volume']);fog.data.materials.append(mat)
    if False:
        # Cheap aerial perspective: mist pass blended toward a warm haze colour in the compositor.
        bpy.context.view_layer.use_pass_mist=True;world.mist_settings.start=25;world.mist_settings.depth=1100;world.mist_settings.falloff='QUADRATIC'
        scene.use_nodes=True;tree=scene.node_tree;tree.nodes.clear();rl=tree.nodes.new('CompositorNodeRLayers');mix=tree.nodes.new('CompositorNodeMixRGB');mix.blend_type='MIX';mix.inputs[2].default_value=(.74,.76,.78,1);mul=tree.nodes.new('CompositorNodeMath');mul.operation='MULTIPLY';mul.inputs[1].default_value=.55;comp=tree.nodes.new('CompositorNodeComposite')
        tree.links.new(rl.outputs['Mist'],mul.inputs[0]);tree.links.new(mul.outputs[0],mix.inputs[0]);tree.links.new(rl.outputs['Image'],mix.inputs[1]);tree.links.new(mix.outputs[0],comp.inputs[0])
    if a.blend:bpy.ops.wm.save_as_mainfile(filepath=str(Path(a.blend).resolve()),compress=False);print('SAVED',a.blend,round(time.time()-started,1),'s',flush=True)
    render_shots(a,out,shots,scene,started,name)
def render_shots(a,out,shots,scene,started,name):
    todo=shots[a.start:];todo=todo[:a.limit] if a.limit else todo;done=0
    # Keep Cycles' scene data (BVH, shaders) between views and move one camera: the scene never changes between shots.
    scene.render.use_persistent_data=True;cam=None
    for s in todo:
        path=out/(s['id']+'.jpg')
        if path.exists():continue
        t0=time.time()
        if cam is None:cam=camera(s['eye'],s['target'],s['lens']);cam.data.clip_start=.05
        else:cam.location=s['eye'];cam.rotation_euler=(Vector(s['target'])-cam.location).to_track_quat('-Z','Y').to_euler();cam.data.lens=s['lens']
        scene.render.filepath=str(path);bpy.ops.render.render(write_still=True);done+=1
        print('RENDERED',s['id'],round(time.time()-t0,1),'s',flush=True)
    print('AUDIT DONE',name,done,'renders',round(time.time()-started,1),'s',flush=True)
if __name__=='__main__':main()

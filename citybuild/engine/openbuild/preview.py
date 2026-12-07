"""Preview images of an OpenBuild package: Blender Cycles (CPU by default; CITYBUILD_DEVICE picks a GPU), low warm sun
through haze. Run by openbuild.py --render, or:
    blender -b --factory-startup --python citybuild/engine/openbuild/preview.py -- <package folder>"""
import bpy,sys,os,json,gzip,math,tempfile
from pathlib import Path
from mathutils import Vector

folder=Path(sys.argv[sys.argv.index('--')+1]);out=folder/'preview';out.mkdir(exist_ok=True)
m=json.loads((folder/'landmark.json').read_text(encoding='utf8'))
bpy.ops.wm.read_factory_settings(use_empty=True)
tmp=Path(tempfile.mkdtemp())/'lod0.glb';tmp.write_bytes(gzip.decompress((folder/'lod0.glb.gz').read_bytes()));bpy.ops.import_scene.gltf(filepath=str(tmp))
o=m['position_enu_m'];lo,hi=(Vector(v)-Vector(o) for v in m['bounds_enu_m']);size=max(hi.x-lo.x,hi.y-lo.y,hi.z-lo.z);centre=(lo+hi)/2
bpy.ops.mesh.primitive_plane_add(size=max(400,size*8),location=(centre.x,centre.y,lo.z+.35))
ground=bpy.context.object;mat=bpy.data.materials.new('ground');mat.use_nodes=True;bs=mat.node_tree.nodes['Principled BSDF'];bs.inputs['Base Color'].default_value=(.20,.21,.19,1);bs.inputs['Roughness'].default_value=.95;ground.data.materials.append(mat)
world=bpy.data.worlds.new('w');bpy.context.scene.world=world;world.use_nodes=True;bg=world.node_tree.nodes['Background'];bg.inputs['Color'].default_value=(.55,.60,.66,1);bg.inputs['Strength'].default_value=.55
bpy.ops.object.light_add(type='SUN',rotation=(math.radians(62),0,math.radians(-140)));sun=bpy.context.object;sun.data.energy=3.2;sun.data.color=(1,.88,.72);sun.data.angle=math.radians(2.5)
sc=bpy.context.scene;sys.path.insert(0,str(Path(__file__).resolve().parents[1]));os.environ.setdefault('CITYBUILD_DEVICE','CPU')
from device import configure;configure(sc);sc.cycles.samples=int(os.environ.get('CITYBUILD_SAMPLES') or 24);sc.cycles.use_denoising=True;sc.render.resolution_x=1280;sc.render.resolution_y=720
sc.view_settings.view_transform='AgX';sc.view_settings.look='AgX - Medium Low Contrast'
cam=bpy.data.objects.new('cam',bpy.data.cameras.new('cam'));sc.collection.objects.link(cam);sc.camera=cam
def shot(name,eye,target,lens=35):
    cam.location=eye;cam.data.lens=lens;cam.rotation_euler=(Vector(target)-Vector(eye)).to_track_quat('-Z','Y').to_euler();sc.render.filepath=str(out/(name+'.png'));bpy.ops.render.render(write_still=True)
r=max(hi.x-lo.x,hi.y-lo.y)/2;radius=max((hi-lo).length/2,8.)
cam.data.clip_start=.1;cam.data.clip_end=max(1000.,radius*25)   # bridges and towers reach far past the default 100 m
# Aerials fit the bounding sphere in the 35 mm lens's vertical field (32.6 degrees at 16:9).
for name,az,el in (('aerial-sw',225,24),('aerial-ne',45,18)):
    d=radius/math.sin(math.radians(16.3))*1.08;a=math.radians(az);e=math.radians(el);shot(name,centre+Vector((math.sin(a)*math.cos(e),math.cos(a)*math.cos(e),math.sin(e)))*d,centre)
for name,az in (('street-s',180),('street-e',90)):
    d=max(r*2.4,30,(hi.z-lo.z)*.7);a=math.radians(az);eye=Vector((centre.x+math.sin(a)*d,centre.y+math.cos(a)*d,lo.z+.35+1.6));shot(name,eye,Vector((centre.x,centre.y,lo.z+min(hi.z-lo.z,d*1.4)*.42)),20)
print('PREVIEW DONE',out)

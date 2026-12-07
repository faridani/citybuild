"""Review renders of regional chunks (Blender Cycles): terrain, water and roads of the chunks given, their trees as
instances of street-library models (a conifer for 'conifer', an oak for 'broadleaf'), under a sky with haze.

    blender -b --factory-startup --python citybuild/engine/regional/render.py -- <region folder> <chunk,chunk,...> <out> <width> <street library>

Views: an aerial over the chunks from the south-west, and every view the region config names in region.views
({name, from [lat, lon, metres above sea level], to [lat, lon, metres above sea level], lens}); without views, two
aerials. Device and threads from CITYBUILD_DEVICE / CITYBUILD_THREADS (engine/device.py)."""
import bpy, sys, os, json, gzip, math, tempfile
from pathlib import Path
from mathutils import Vector

args = sys.argv[sys.argv.index('--') + 1:]
region, chunks, out, width, library = Path(args[0]), args[1].split(','), Path(args[2]), int(args[3]), Path(args[4])
out.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import world
from device import configure

bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
tmp = Path(tempfile.mkdtemp())


def load(path, origin):
    if not path.exists():
        return []
    g = tmp / (path.parent.name + '-' + path.name.replace('.gz', ''))
    g.write_bytes(gzip.decompress(path.read_bytes()))
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=str(g))
    new = [o for o in bpy.data.objects if o not in before]
    for o in new:
        if o.parent is None:
            o.location = Vector(origin)
    return new


lo = Vector((1e12, 1e12, 1e12)); hi = Vector((-1e12, -1e12, -1e12))
trees = {'conifer': [], 'broadleaf': []}
for name in chunks:
    folder = region / name
    if not (folder / 'manifest.json').exists():
        continue
    m = json.loads((folder / 'manifest.json').read_text())
    o = m['origin_enu_m']
    for f in ('terrain-lod0.glb.gz', 'water.glb.gz', 'roads.glb.gz'):
        load(folder / f, o)
    x0, y0, x1, y1 = m['bounds_enu_m']
    lo = Vector((min(lo.x, x0), min(lo.y, y0), 0)); hi = Vector((max(hi.x, x1), max(hi.y, y1), 0))
    t = json.loads(gzip.decompress((folder / 'trees.json.gz').read_bytes()))
    for x, y, gz, h, r, cls in t['trees']:
        trees['conifer' if cls == 'conifer' else 'broadleaf'].append((x, y, gz, h))

# Trees: street-library models instanced on point clouds (geometry nodes), scaled to each tree's height.
catalogue = json.loads((library / 'catalogue.json').read_text()) if (library / 'catalogue.json').exists() else {'assets': []}
assets = {a['id']: a for a in catalogue['assets']}
for cls, asset_id in (('conifer', 'tree_monterey_pine_large'), ('broadleaf', 'tree_coast_live_oak_large')):
    pts = trees[cls]
    if not pts or asset_id not in assets:
        continue
    a = assets[asset_id]
    lod = a['files'].get('lod2') or a['files'].get('lod1') or a['files']['lod0']
    objs = load(library / lod['file'], (0, 0, -10000))
    model = objs[0] if len(objs) == 1 else None
    if model is None:
        bpy.ops.object.select_all(action='DESELECT')
        for o in objs:
            if o.type == 'MESH':
                o.select_set(True); bpy.context.view_layer.objects.active = o
        bpy.ops.object.join(); model = bpy.context.view_layer.objects.active
    model.location = (0, 0, -10000)
    nominal = float(a.get('nominal_height_m', 20))
    mesh = bpy.data.meshes.new(cls + '-points')
    mesh.vertices.add(len(pts))
    mesh.vertices.foreach_set('co', [c for x, y, gz, h in pts for c in (x, y, gz)])
    attr = mesh.attributes.new('tree_scale', 'FLOAT', 'POINT')
    attr.data.foreach_set('value', [h / nominal for x, y, gz, h in pts])
    obj = bpy.data.objects.new(cls + '-trees', mesh)
    sc.collection.objects.link(obj)
    ng = bpy.data.node_groups.new(cls + '-instances', 'GeometryNodeTree')
    ng.interface.new_socket('Geometry', in_out='INPUT', socket_type='NodeSocketGeometry')
    ng.interface.new_socket('Geometry', in_out='OUTPUT', socket_type='NodeSocketGeometry')
    gi = ng.nodes.new('NodeGroupInput'); go = ng.nodes.new('NodeGroupOutput')
    info = ng.nodes.new('GeometryNodeObjectInfo'); info.inputs['Object'].default_value = model
    inst = ng.nodes.new('GeometryNodeInstanceOnPoints'); named = ng.nodes.new('GeometryNodeInputNamedAttribute')
    named.data_type = 'FLOAT'; named.inputs['Name'].default_value = 'tree_scale'
    rot = ng.nodes.new('FunctionNodeRandomValue'); rot.data_type = 'FLOAT_VECTOR'
    rot.inputs['Max'].default_value = (0, 0, 6.283)
    ng.links.new(gi.outputs['Geometry'], inst.inputs['Points'])
    ng.links.new(info.outputs['Geometry'], inst.inputs['Instance'])
    ng.links.new(named.outputs['Attribute'], inst.inputs['Scale'])
    ng.links.new(rot.outputs['Value'], inst.inputs['Rotation'])
    ng.links.new(inst.outputs['Instances'], go.inputs['Geometry'])
    mod = obj.modifiers.new('instances', 'NODES'); mod.node_group = ng

# Sky, sun and haze.
wd = bpy.data.worlds.new('sky'); sc.world = wd; wd.use_nodes = True
nt = wd.node_tree; bg = nt.nodes['Background']
sky = nt.nodes.new('ShaderNodeTexSky')
try:
    sky.sky_type = 'NISHITA'; sky.sun_elevation = math.radians(24); sky.sun_rotation = math.radians(250); sky.altitude = 1500; sky.air_density = 1.6; sky.dust_density = 2.5
except Exception:
    pass
nt.links.new(sky.outputs['Color'], bg.inputs['Color']); bg.inputs['Strength'].default_value = .35
bpy.ops.object.light_add(type='SUN', rotation=(math.radians(66), 0, math.radians(-110)))
sun = bpy.context.object; sun.data.energy = 3.2; sun.data.color = (1, .9, .78); sun.data.angle = math.radians(1.5)
vol = nt.nodes.new('ShaderNodeVolumePrincipled'); vol.inputs['Density'].default_value = .00006
vol.inputs['Color'].default_value = (.78, .82, .88, 1)
nt.links.new(vol.outputs['Volume'], nt.nodes['World Output'].inputs['Volume'])

configure(sc)
sc.cycles.samples = int(os.environ.get('CITYBUILD_SAMPLES') or 32); sc.cycles.use_denoising = True
sc.render.resolution_x = width; sc.render.resolution_y = int(width * 9 / 16)
sc.view_settings.view_transform = 'AgX'; sc.view_settings.look = 'AgX - Medium Low Contrast'
cam = bpy.data.objects.new('cam', bpy.data.cameras.new('cam')); sc.collection.objects.link(cam); sc.camera = cam
cam.data.clip_start = 1; cam.data.clip_end = 60000


def shot(name, eye, target, lens):
    cam.location = eye; cam.data.lens = lens
    cam.rotation_euler = (Vector(target) - Vector(eye)).to_track_quat('-Z', 'Y').to_euler()
    sc.render.filepath = str(out / (name + '.png')); bpy.ops.render.render(write_still=True)


def enu(lat, lon):
    return Vector(((lon - world.LON) * world.EAST, (lat - world.LAT) * world.NORTH, 0))


centre = (lo + hi) / 2
size = max(hi.x - lo.x, hi.y - lo.y)
views = world.CONFIG.get('region', {}).get('views', [])
shot('aerial-sw', centre + Vector((-size * .55, -size * .9, size * .35 + 2500)), centre + Vector((0, 0, 1200)), 28)
for v in views:
    a = enu(*v['from'][:2]); b = enu(*v['to'][:2])
    a.z = v['from'][2] - world.DATUM; b.z = v['to'][2] - world.DATUM
    shot(v['name'], a, b, v.get('lens', 28))
if not views:
    shot('aerial-ne', centre + Vector((size * .55, size * .9, size * .35 + 2500)), centre + Vector((0, 0, 1200)), 28)
print('REGION RENDER DONE', out)

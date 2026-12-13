"""Review renders of regional chunks (Blender Cycles): terrain, water and roads of the chunks given, their trees as
instances of street-library models (a Sierra species per tree by elevation and class, species.py), under a sky with haze.

    blender -b --factory-startup --python citybuild/engine/regional/render.py -- <region folder> <chunk,chunk,...> <out> <width> <street library>

Views: an aerial over the chunks from the south-west, and every view the region config names in region.views
({name, from [lat, lon, metres above sea level], to [lat, lon, metres above sea level], lens}, or with above_ground_m
in place of the camera's height; overlook: true for a camera over open ground) whose camera and target both lie on the
chunks given (views.py); a camera is never put lower than 1.5 m above the terrain under it. Without views on those
chunks, two aerials. The region layer is a backdrop seen from afar, so its views are overlooks: render.json gives each
view's eye height over the highest ground 60 to 400 m ahead, which should be 30 m or more.

The ground texture is projected from above, so on a cliff one texel runs down the wall as a streak: where the surface
is steeper than 30-50 degrees the colour is granite from noise in world space instead, and all ground gets a fine grain
and bump at metre scale (the texture's texels are 7.8 m). An overlook is a clearing: trees within 20 m of its camera,
or within 60 m inside its lens's view, are left out of the render (the chunk data keeps them); other views keep every
tree. Each tree's species follows the Sierra's forest belts by its elevation and class, mixed by its position; its
specimen is the size nearest its height, and its LOD the full model within 120 m of a ground-level camera, LOD1 within
450 m, else the silhouette. A species the street library lacks is drawn as the class's coastal model (Monterey pine, coast
live oak), and render.json says so. Trees are drawn only when the street library holds their models; render.json in the
output folder lists the views rendered, the views left out and why, the trees drawn by model and LOD and by species,
cleared and not drawn. Device and threads from CITYBUILD_DEVICE /
CITYBUILD_THREADS (engine/device.py)."""
import bpy, sys, os, json, gzip, math, tempfile
from pathlib import Path
import numpy as np
from mathutils import Vector

args = sys.argv[sys.argv.index('--') + 1:]
region, chunks, out, width, library = Path(args[0]), args[1].split(','), Path(args[2]), int(args[3]), Path(args[4])
out.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import world
import views
from device import configure
from blender_compat import physical_sky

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


lo = Vector((1e12, 1e12, 1e12)); hi = Vector((-1e12, -1e12, -1e12)); frame_datum = None
trees = {'conifer': [], 'broadleaf': []}
ground_objects, boxes, loaded = [], [], []
for name in chunks:
    folder = region / name
    if not (folder / 'manifest.json').exists():
        print(f'CHUNK {name}: no manifest in {folder}; left out', flush=True)
        continue
    m = json.loads((folder / 'manifest.json').read_text())
    boxes.append(tuple(m['bounds_enu_m'])); loaded.append(name); frame_datum = m.get('frame', {}).get('vertical_datum_m', frame_datum)
    o = m['origin_enu_m']
    for f in ('terrain-lod0.glb.gz', 'water.glb.gz', 'roads.glb.gz'):
        objs = load(folder / f, o)
        if f.startswith('terrain'):
            ground_objects += [q for q in objs if q.type == 'MESH']
    x0, y0, x1, y1 = m['bounds_enu_m']
    lo = Vector((min(lo.x, x0), min(lo.y, y0), 0)); hi = Vector((max(hi.x, x1), max(hi.y, y1), 0))
    t = json.loads(gzip.decompress((folder / 'trees.json.gz').read_bytes()))
    for x, y, gz, h, r, cls in t['trees']:
        trees['conifer' if cls == 'conifer' else 'broadleaf'].append((x, y, gz, h))
if not loaded:
    raise SystemExit(f'None of the chunks given has a manifest in {region}')
trees = {cls: np.asarray(v, float).reshape(-1, 4) for cls, v in trees.items()}
bpy.context.view_layer.update()


def ground(x, y):
    """Terrain height under (x, y), from a ray cast on the loaded terrain, or None off the chunks."""
    best = None
    for ob in ground_objects:
        inv = ob.matrix_world.inverted()
        hit, loc, nor, idx = ob.ray_cast(inv @ Vector((x, y, 20000.)), (inv.to_3x3() @ Vector((0, 0, -1))).normalized())
        if hit:
            z = (ob.matrix_world @ loc).z
            best = z if best is None else max(best, z)
    return best


GRANITE, GRANITE_DARK = (.25, .235, .215), (.12, .113, .10)     # chunk.py's GROUND rock and rock_dark (linear)


def rock_on_steep_ground(mat):
    """Granite in place of the top-down ground texture where the shading normal is steeper than 30-50 degrees: large
    and small patches from 3D noise in world space (so chunks meet), faint vertical water stains, and a little bump."""
    nt = mat.node_tree
    bsdf = next((n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED'), None)
    if bsdf is None or not bsdf.inputs['Base Color'].links:
        return False
    texture = bsdf.inputs['Base Color'].links[0].from_socket
    new, link = nt.nodes.new, nt.links.new
    geo = new('ShaderNodeNewGeometry')
    nz = new('ShaderNodeSeparateXYZ'); link(geo.outputs['Normal'], nz.inputs['Vector'])

    def remap(value, a, b, lo, hi):
        r = new('ShaderNodeMapRange'); r.interpolation_type = 'SMOOTHSTEP'; r.clamp = True
        for k, v in (('From Min', a), ('From Max', b), ('To Min', lo), ('To Max', hi)):
            r.inputs[k].default_value = v
        link(value, r.inputs['Value'])
        return r.outputs['Result']

    def noise(metres, stretch=(1., 1., 1.), detail=3.):
        m = new('ShaderNodeVectorMath'); m.operation = 'MULTIPLY'; m.inputs[1].default_value = stretch
        link(geo.outputs['Position'], m.inputs[0])
        t = new('ShaderNodeTexNoise'); t.noise_dimensions = '3D'
        t.inputs['Scale'].default_value = 1. / metres; t.inputs['Detail'].default_value = detail
        link(m.outputs['Vector'], t.inputs['Vector'])
        return t.outputs['Fac']

    def maths(op, *values):
        q = new('ShaderNodeMath'); q.operation = op
        for i, v in enumerate(values):
            if hasattr(v, 'links'):
                link(v, q.inputs[i])
            else:
                q.inputs[i].default_value = v
        return q.outputs['Value']

    def mix(fac, a, b):
        q = new('ShaderNodeMix'); q.data_type = 'RGBA'; q.clamp_factor = True
        for name, v in (('A', a), ('B', b)):
            s = next(s for s in q.inputs if s.name == name and s.type == 'RGBA')
            if hasattr(v, 'links'):
                link(v, s)
            else:
                s.default_value = (*v, 1.)
        link(fac, q.inputs['Factor'])
        return next(s for s in q.outputs if s.type == 'RGBA')

    # A 7.8 m heightfield leans a real wall back: rock from 30 degrees, all rock from 50.
    steep = remap(nz.outputs['Z'], math.cos(math.radians(50)), math.cos(math.radians(30)), 1., 0.)
    fine = noise(9., detail=4.)
    patches = remap(maths('MULTIPLY_ADD', noise(140., detail=2.), .55, maths('MULTIPLY', fine, .45)), .40, .62, 0., .75)
    stains = remap(noise(1., (1 / 4., 1 / 4., 1 / 25.), 2.), .58, .72, 0., .05)
    rock = mix(stains, mix(patches, GRANITE, GRANITE_DARK), GRANITE_DARK)
    grain = remap(noise(2.5, detail=5.), .30, .70, .86, 1.10)          # metre-scale variation the 7.8 m texels lack
    q = new('ShaderNodeMix'); q.data_type = 'RGBA'; q.blend_type = 'MULTIPLY'; q.clamp_result = True
    q.inputs['Factor'].default_value = 1.
    link(mix(steep, texture, rock), next(s for s in q.inputs if s.name == 'A' and s.type == 'RGBA'))
    link(grain, next(s for s in q.inputs if s.name == 'B' and s.type == 'RGBA'))
    link(next(s for s in q.outputs if s.type == 'RGBA'), bsdf.inputs['Base Color'])
    if not bsdf.inputs['Normal'].links:
        bump = new('ShaderNodeBump'); bump.inputs['Distance'].default_value = 2.5
        link(maths('MULTIPLY_ADD', steep, .4, .12), bump.inputs['Strength'])
        link(maths('MULTIPLY_ADD', noise(1.8, detail=4.), .3, noise(25., detail=6.)), bump.inputs['Height'])
        link(bump.outputs['Normal'], bsdf.inputs['Normal'])
    return True


steep_materials = sum(rock_on_steep_ground(m) for m in list(bpy.data.materials) if m.name.startswith('rg_ground') and m.use_nodes)
print(f'GROUND: granite on steep ground in {steep_materials} terrain materials', flush=True)

FRAME = (world.LAT, world.LON, world.EAST, world.NORTH)


def enu(lat, lon):
    return Vector((*views.enu(lat, lon, FRAME), 0))


centre = (lo + hi) / 2
size = max(hi.x - lo.x, hi.y - lo.y)
shown, left_out = views.on_chunks(world.CONFIG.get('region', {}).get('views', []), boxes, FRAME)
for name, why in left_out:
    print(f'VIEW {name}: left out, {why}', flush=True)
plans = [('aerial-sw', centre + Vector((-size * .55, -size * .9, size * .35 + 2500)), centre + Vector((0, 0, 1200)), 28)]
overlook = {}
for v in shown:
    a = enu(*v['from'][:2]); b = enu(*v['to'][:2])
    if 'above_ground_m' in v:
        a.z = (ground(a.x, a.y) or 0) + float(v['above_ground_m'])
    else:
        a.z = v['from'][2] - world.DATUM
    b.z = v['to'][2] - world.DATUM
    g = ground(a.x, a.y)
    if g is not None and a.z < g + 1.5:
        print(f"VIEW {v['name']}: camera {a.z:.1f} m is below the terrain ({g:.1f} m); lifted to 1.7 m above it", flush=True)
        a = Vector((a.x, a.y, g + 1.7))
    plans.append((v['name'], a, b, v.get('lens', 28)))
    overlook[v['name']] = bool(v.get('overlook'))
if not shown:
    plans.append(('aerial-ne', centre + Vector((size * .55, size * .9, size * .35 + 2500)), centre + Vector((0, 0, 1200)), 28))



def over_ground_ahead(eye, target):
    """The eye's height over the highest ground 60 to 400 m ahead (None off the chunks)."""
    d = Vector((target.x - eye.x, target.y - eye.y, 0))
    if d.length < 1:
        return None
    d.normalize()
    zs = [ground(eye.x + d.x * s, eye.y + d.y * s) for s in range(60, 401, 10)]
    zs = [z for z in zs if z is not None]
    return round(eye.z - max(zs), 1) if zs else None


over_ahead = {name: over_ground_ahead(eye, target) for name, eye, target, lens in plans if not name.startswith('aerial')}
for name, h in over_ahead.items():
    note = 'an overlook' if overlook.get(name) else 'not an overlook: its trees stay'
    low = ' (under 30 m: the near ground shows at a size the region layer cannot carry)' if h is not None and h < 30 else ''
    print(f'VIEW {name}: eye {h} m over the ground ahead, {note}{low}', flush=True)

# An overlook is a clearing: no tree within 20 m of its camera, nor within 60 m inside its lens's view.
cleared = {}
for cls, P in trees.items():
    drop = np.zeros(len(P), bool)
    for name, eye, target, lens in plans:
        if name.startswith('aerial') or not overlook.get(name) or not len(P):
            continue
        d = np.array([target.x - eye.x, target.y - eye.y]); d /= max(float(np.hypot(*d)), 1e-9)
        rel = P[:, :2] - (eye.x, eye.y)
        dist = np.hypot(rel[:, 0], rel[:, 1])
        half = math.atan(18. / lens) + math.radians(5)                  # half the horizontal view of a 36 mm frame, and 5 degrees
        ahead = (rel @ d) > dist * math.cos(half)
        hit = (dist < 20.) | (ahead & (dist < 60.))
        cleared[name] = cleared.get(name, 0) + int((hit & ~drop).sum())
        drop |= hit
    trees[cls] = P[~drop]
for name, k in cleared.items():
    print(f'VIEW {name}: {k} trees cleared round the camera', flush=True)

# Trees: street-library models instanced on point clouds (geometry nodes), scaled to each tree's height. Each tree's
# species comes from its elevation and class (species.py), its specimen from its height, its LOD from its distance to the
# nearest ground-level camera; a species the library lacks is drawn as its class's coastal model, and said so.
import species as sp
catalogue = json.loads((library / 'catalogue.json').read_text()) if (library / 'catalogue.json').exists() else None
assets = {a['id']: a for a in (catalogue or {'assets': []})['assets']}
datum = float(frame_datum if frame_datum is not None else world.DATUM)
eyes = [(e.x, e.y) for n, e, t, l in plans if not n.startswith('aerial')]
specimens = {}
for a in assets.values():
    if a.get('category') == 'trees' and a.get('size') and a['id'].startswith('tree_'):
        specimens.setdefault(a['id'][5:-len(a['size']) - 1], {})[a['size']] = float(a['nominal_height_m'])
drawn, not_drawn, species_drawn, fallback = {}, [], {}, {}
groups = {}
for cls, P in trees.items():
    if not len(P):
        continue
    names = sp.choose(P[:, 0], P[:, 1], P[:, 2] + datum, cls)
    near = np.full(len(P), np.inf)
    for ex, ey in eyes:
        near = np.minimum(near, np.hypot(P[:, 0] - ex, P[:, 1] - ey))
    levels = sp.lods(near)
    for name in sorted(set(names)):
        m = names == name
        if name in specimens:
            ids = np.array(['tree_' + name + '_' + z for z in sp.sizes(P[m, 3], specimens[name])], dtype=object)
        else:
            ids = np.full(int(m.sum()), sp.FALLBACK[cls], dtype=object);fallback[name] = fallback.get(name, 0) + int(m.sum())
        for aid in sorted(set(ids)):
            for level in ('lod0', 'lod1', 'lod2'):
                k = (ids == aid) & (levels[m] == level)
                if k.any():
                    groups.setdefault((aid, level), []).append(P[m][k])
        species_drawn[name] = species_drawn.get(name, 0) + int(m.sum())
for name, n in fallback.items():
    print(f'TREES: {n} {name} trees drawn as their class\'s coastal model (the street library has no {name})', flush=True)
for (aid, level), parts in sorted(groups.items()):
    pts = np.concatenate(parts)
    a = assets.get(aid)
    lod = (a['files'].get(level) or a['files'].get('lod2') or a['files'].get('lod1') or a['files']['lod0']) if a else None
    why = (f'no street library at {library} (catalogue.json)' if catalogue is None else f'no {aid} in {library / "catalogue.json"}'
           if a is None else f'{library / lod["file"]} is missing' if not (library / lod['file']).exists() else None)
    if why:
        not_drawn.append(f'{len(pts)} trees as {aid}: {why}')
        print(f'TREES NOT DRAWN: {not_drawn[-1]}', flush=True)
        continue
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
    key = aid + '-' + level
    mesh = bpy.data.meshes.new(key + '-points')
    mesh.vertices.add(len(pts))
    mesh.vertices.foreach_set('co', pts[:, :3].ravel())
    attr = mesh.attributes.new('tree_scale', 'FLOAT', 'POINT')
    attr.data.foreach_set('value', pts[:, 3] / nominal)
    obj = bpy.data.objects.new(key + '-trees', mesh)
    sc.collection.objects.link(obj)
    ng = bpy.data.node_groups.new(key + '-instances', 'GeometryNodeTree')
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
    drawn[key] = len(pts)

# Sky and a low warm sun from the west-north-west.
wd = bpy.data.worlds.new('sky'); sc.world = wd; wd.use_nodes = True
nt = wd.node_tree; bg = nt.nodes['Background']
sky = nt.nodes.new('ShaderNodeTexSky')
# The sun lamp below is the only sun (the sky's own disc would light the scene twice).
physical_sky(sky, sun_elevation=math.radians(24), sun_rotation=math.radians(250), altitude=1500, air_density=1.6, dust_density=2.5, sun_disc=False)
nt.links.new(sky.outputs['Color'], bg.inputs['Color']); bg.inputs['Strength'].default_value = .14
bpy.ops.object.light_add(type='SUN', rotation=(math.radians(66), 0, math.radians(-110)))
sun = bpy.context.object; sun.data.energy = 4.5; sun.data.color = (1, .88, .74); sun.data.angle = math.radians(1.5)
# Haze: a finite box of thin volume over the chunks (a world volume would absorb every ray that reaches the sky),
# densest at sea level and thinning with a 1.8 km scale height.
bpy.ops.mesh.primitive_cube_add(size=1, location=((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, 3000))
haze = bpy.context.object; haze.scale = ((hi.x - lo.x) + 30000, (hi.y - lo.y) + 30000, 6000); haze.name = 'haze'
hm = bpy.data.materials.new('haze'); hm.use_nodes = True; hn = hm.node_tree
for node in list(hn.nodes):
    if node.type != 'OUTPUT_MATERIAL':
        hn.nodes.remove(node)
vol = hn.nodes.new('ShaderNodeVolumePrincipled'); vol.inputs['Color'].default_value = (.86, .85, .82, 1); vol.inputs['Anisotropy'].default_value = .35
tc = hn.nodes.new('ShaderNodeTexCoord'); sep = hn.nodes.new('ShaderNodeSeparateXYZ')
m1 = hn.nodes.new('ShaderNodeMath'); m1.operation = 'MULTIPLY'; m1.inputs[1].default_value = -6000 / 1800.
ex = hn.nodes.new('ShaderNodeMath'); ex.operation = 'EXPONENT'
m2 = hn.nodes.new('ShaderNodeMath'); m2.operation = 'MULTIPLY'; m2.inputs[1].default_value = 2.4e-5
hn.links.new(tc.outputs['Generated'], sep.inputs['Vector']); hn.links.new(sep.outputs['Z'], m1.inputs[0])
hn.links.new(m1.outputs['Value'], ex.inputs[0]); hn.links.new(ex.outputs['Value'], m2.inputs[0]); hn.links.new(m2.outputs['Value'], vol.inputs['Density'])
hn.links.new(vol.outputs['Volume'], hn.nodes['Material Output'].inputs['Volume']); haze.data.materials.append(hm)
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


for name, eye, target, lens in plans:
    shot(name, eye, target, lens)
(out / 'render.json').write_text(json.dumps({'schema': 'citybuild-region-render/1', 'chunks': loaded, 'views': [p[0] for p in plans],
                                             'left_out': [{'view': n, 'why': w} for n, w in left_out], 'trees_drawn': drawn,
                                             'tree_species': species_drawn, 'species_drawn_as_coastal_model': fallback,
                                             'eye_over_ground_ahead_m': over_ahead, 'overlooks': sorted(n for n, f in overlook.items() if f),
                                             'trees_cleared_at_cameras': cleared, 'trees_not_drawn': not_drawn,
                                             'steep_ground_materials': steep_materials}, indent=1))
for w in not_drawn:
    print(f'TREES NOT DRAWN: {w}', flush=True)
print('REGION RENDER DONE', out)

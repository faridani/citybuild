"""A glasshouse fitted inside a landmark's shell (host `landmark` whose OpenStreetMap building is a conservatory or a
greenhouse; docs/interiors.md): a public glasshouse whose shell the game already has, glazed all round, so its planting
is seen from outside at every distance. The shell's package (read only) gives its frame and reservation and, from its
lod0 mesh, the floor under the glass and the glass's height over every point of it (the envelope); OpenStreetMap gives
the outline and the doors; the rest is rules, with construction read from photographs of the place (no pixel enters a
package):
- galleries by the envelope and the frame: the rotunda (glass 7 m or more up), the wings, the end pavilions, the porch
  and the apse;
- tiled walks with a dark centre band and inlays: along the axis, round the rotunda's central bed, out to the door and
  down the pavilions;
- beds raised behind timber kerbs; in the aquatic gallery two ponds with stone coping and an iron rail by the walk;
- planting by gallery (lowland tropics, highland tropics, aquatic plants, potted plants): each kind built once per
  variant as a package asset of leaf meshes (plants.py) and placed by instances (turned, scaled, tinted), each kept
  under the glass and inside the walls over every vertex and clear of the shell's columns, which carry climbers; tall
  palms and figs from the street library under the dome;
- staging with pots, urns and benches; lamps hung from the columns and the glazing bars.
The plants' own lod1 meshes and draw distances keep the planting in views through the glass from afar."""
import gzip
import hashlib
import json
import math
import struct
import zlib

import numpy as np
import shapely
from shapely import affinity
from shapely.geometry import LineString, Point, Polygon, box, mapping, shape
from shapely.ops import unary_union, nearest_points

import fitout
import instancing
import plants
from mesh import Mesh, polygons, strip, unit

GLASS = {
    'wall_clear_m': .45,                      # walks and beds keep this far inside the outline (the glazing's frames)
    'cell_m': .5,                             # the raster of the shell's floor and glass
    'rotunda_m': 7.0,                         # glass at least this far over the floor makes the rotunda
    'pavilion_m': 11.5,                       # the end pavilions' length along the axis
    'paths_m': {'axis': 2.0, 'ring': 1.9, 'spur': 1.8, 'leg': 1.6, 'border': .16, 'band': .42, 'inlay': .24, 'inlay_pitch': .9},
    'kerb_m': [.12, .18],                     # timber kerbs: width; beds' soil stands this far over the floor
    'ponds_m2': [34., 17.],                   # the aquatic gallery's ponds (about 9,000 and 4,500 US gallons at 1 m)
    'pond_m': {'water_below_floor': .08, 'depth': 1.0, 'coping': [.32, .26], 'ratio': [1.7, 2.3, 3.0, 4.0], 'loop': 1.6},
    'rail_m': {'height': .9, 'post_pitch': 1.2, 'near_walk': 1.4},
    'plant_clear_m': .5,                      # plants keep this far under the glass
    'tint_hue': 1.,                           # each plant's tint runs from yellow-green to blue-green (instancing.tint)
    'walk_clear_m': [2.2, .3],                # and off the walks up to this height, but for this much at their edges
    'staging_m': {'depth': .85, 'tiers': [.72, 1.12], 'pot_pitch': .46},
    'lamp_m': {'pitch': 9.0, 'mount': 3.2, 'arm': .35, 'max': 12},
    'door_m': [1.8, 2.6],
    'themes': {'rotunda': 'lowland', 'apse': 'lowland', 'west-wing': 'highland', 'west-pavilion': 'potted',
               'east-wing': 'aquatic', 'east-pavilion': 'aquatic', 'porch': 'porch'},
}
# Shell materials that are planting, soil or beds: left out of the envelope (the game drops them where this interior
# stands).
PLANTING = ('leaf', 'soil', 'shrub', 'hedge', 'bed_', 'plant', 'flower', 'urn')


# ---------------------------------------------------------------------------------------------------------- the host
def shell_mesh(path, pos):
    """The triangles of a landmark's glTF (gzip), per material, in global ENU metres (glTF X east, Y up, Z south, local
    to the package's position)."""
    raw = gzip.decompress(path.read_bytes())
    n = struct.unpack('<I', raw[12:16])[0]
    doc = json.loads(raw[20:20 + n])
    off = 20 + n + 8

    def acc(i):
        a = doc['accessors'][i]
        bv = doc['bufferViews'][a['bufferView']]
        comps = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3}[a['type']]
        dt = {5126: '<f4', 5125: '<u4', 5123: '<u2', 5121: '<u1'}[a['componentType']]
        size = np.dtype(dt).itemsize
        stride = bv.get('byteStride') or size * comps
        arr = np.ndarray((a['count'], comps), dtype=dt, buffer=raw, offset=off + bv.get('byteOffset', 0) + a.get('byteOffset', 0), strides=(stride, size))
        return arr.astype(np.float64 if comps > 1 else np.int64)
    out = {}
    for mesh in doc['meshes']:
        for pr in mesh['primitives']:
            name = doc['materials'][pr['material']]['name'] if 'material' in pr else 'default'
            P = acc(pr['attributes']['POSITION'])
            E = np.column_stack([P[:, 0] + pos[0], -P[:, 2] + pos[1], P[:, 1] + pos[2]])
            T = acc(pr['indices'])[:, 0].reshape(-1, 3)
            out.setdefault(name, []).append(E[T])
    return {k: np.concatenate(v) for k, v in out.items()}


def read_host(root, host, outline):
    """The shell's facts from its package (read only): its frame and reservation, and its lod0's triangles."""
    from build import oriented_axes
    lm = json.loads((root / 'landmark.json').read_text(encoding='utf-8'))
    ev = json.loads((root / 'source-evidence.json').read_text(encoding='utf-8')) if (root / 'source-evidence.json').exists() else {}
    res = shape(lm.get('reservation_footprint') or ev['reservation']['footprint'])
    pos = np.asarray(lm.get('position_enu_m', [0., 0., 0.]), float)
    tris = shell_mesh(root / 'lod0.glb.gz', pos)
    if ev.get('right_enu') and ev.get('along_enu') and ev.get('origin_enu_m'):
        o, u = np.asarray(ev['origin_enu_m'][:2], float), unit((0, 0), ev['right_enu'])
    else:
        o, u, L, W = oriented_axes(outline)
    v = np.array([-u[1], u[0]])
    return {'id': host['id'], 'schema': lm.get('schema'), 'footprint': outline, 'reservation': res, 'frame': (o, u, v), 'tris': tris,
            'sha256': {f: hashlib.sha256((root / f).read_bytes()).hexdigest() for f in ('landmark.json', 'source-evidence.json', 'lod0.glb.gz') if (root / f).exists()},
            'what': "the host's shell: its frame and reservation, and from its lod0 mesh the floor under the glass and the glass's height over it (read only)"}


def raster(sh, area, step):
    """The shell's floor and glass over a grid inside `area`: per cell, the lowest upward surface (the floor) and the
    lowest surface 1.2 m or more over it (the glass, a column's cap); planting left out. Also the floor's plan (its
    upward near-level triangles inside the area, within 1 m of its lowest) and the posts standing on it."""
    x0, y0, x1, y1 = area.bounds
    xs, ys = np.arange(x0 + step / 2, x1, step), np.arange(y0 + step / 2, y1, step)
    X, Y = np.meshgrid(xs, ys)
    floor = np.full(X.shape, np.inf)
    ceil = np.full(X.shape, np.inf)
    solid = [(k, t) for k, t in sh['tris'].items() if not any(w in k.lower() for w in PLANTING)]
    T = np.concatenate([t for k, t in solid]) if solid else np.zeros((0, 3, 3))
    nrm = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
    ln = np.linalg.norm(nrm, axis=1)
    keep = ln > 1e-9
    T, nrm, ln = T[keep], nrm[keep], ln[keep]
    nz = nrm[:, 2] / ln
    inside = shapely.contains_xy(area.buffer(.6), T[:, :, 0].mean(1), T[:, :, 1].mean(1))
    level = (nz > .9) & inside
    zlow = float(np.percentile(T[level][:, :, 2].mean(1), 2)) if level.any() else 0.
    floor_t = level & (T[:, :, 2].mean(1) < zlow + 1.)

    def splat(sel, into, pick, above=None):
        for t in T[sel]:
            a, b, c = t
            lo, hi = t[:, :2].min(0), t[:, :2].max(0)
            i0, i1 = np.searchsorted(xs, lo[0]), np.searchsorted(xs, hi[0])
            j0, j1 = np.searchsorted(ys, lo[1]), np.searchsorted(ys, hi[1])
            if i1 <= i0 or j1 <= j0:
                continue
            px, py = X[j0:j1, i0:i1], Y[j0:j1, i0:i1]
            d = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
            if abs(d) < 1e-12:
                continue
            l1 = ((b[1] - c[1]) * (px - c[0]) + (c[0] - b[0]) * (py - c[1])) / d
            l2 = ((c[1] - a[1]) * (px - c[0]) + (a[0] - c[0]) * (py - c[1])) / d
            l3 = 1 - l1 - l2
            m = (l1 >= -1e-6) & (l2 >= -1e-6) & (l3 >= -1e-6)
            z = l1 * a[2] + l2 * b[2] + l3 * c[2]
            if above is not None:
                m &= z > above[j0:j1, i0:i1] + 1.2
            into[j0:j1, i0:i1] = pick(into[j0:j1, i0:i1], np.where(m, z, np.inf))
    splat(floor_t, floor, np.minimum)
    fl = np.where(np.isfinite(floor), floor, zlow)
    splat(np.abs(nz) > .05, ceil, np.minimum, fl)
    cover = unary_union([Polygon(t[:, :2]) for t in T[floor_t] if Polygon(t[:, :2]).area > 1e-6])
    # Posts: solid upright parts standing on the floor and rising 2.2 m or more (the rotunda's columns).
    tall = (T[:, :, 2].min(1) < zlow + .6) & (T[:, :, 2].max(1) > zlow + 2.2) & (np.abs(nz) < .3) & inside
    cells = {}
    for t in T[tall]:
        c = t[:, :2].mean(0)
        cells.setdefault((round(c[0] / .6), round(c[1] / .6)), []).append(t[:, :2])
    posts = []
    for key, ts in cells.items():
        pts = np.concatenate(ts)
        hull = shapely.MultiPoint(pts).convex_hull
        if 0 < hull.area < .8:
            posts.append(hull.buffer(.02))
    posts = [p for p in polygons(unary_union(posts)) if p.area < 1.]
    # Screens: upright glazing (materials named for glass) standing on the floor, from within 0.9 m of it to 1 m or more
    # over it (inner partitions, vestibules; not a roof coming down to a low eave, nor the frames and arch ribs, between
    # which a door is a gap), as plan lines; the outer walls are left to the outline.
    glassy = np.concatenate([np.full(len(t), 'glass' in k.lower()) for k, t in solid])[keep] if solid else np.zeros(0, bool)
    upright = glassy & (np.abs(nz) < .3) & (T[:, :, 2].min(1) < zlow + .9) & (T[:, :, 2].max(1) > zlow + 1.0)
    segs = []
    for t in T[upright]:
        q = t[:, :2]
        e = [(np.linalg.norm(q[i] - q[j]), i, j) for i, j in ((0, 1), (1, 2), (0, 2))]
        L, i, j = max(e)
        if L > .05:
            segs.append(LineString([q[i], q[j]]))
    screens = unary_union(segs) if segs else LineString()
    return {'xs': xs, 'ys': ys, 'floor': floor, 'ceil': ceil, 'zlow': zlow, 'cover': cover, 'posts': posts, 'screens': screens}


def at(R, x, y, what):
    """A raster's value at points (nearest cell), inf where it has none."""
    x, y = np.atleast_1d(x), np.atleast_1d(y)
    i = np.clip(np.searchsorted(R['xs'], x) - 1, 0, len(R['xs']) - 1)
    j = np.clip(np.searchsorted(R['ys'], y) - 1, 0, len(R['ys']) - 1)
    return R[what][j, i]


# ---------------------------------------------------------------------------------------------------------- galleries
def prepare(it):
    """The interior zone (the shell's floor inside the outline, 0.45 m clear of the glass), the galleries, the levels."""
    sh, G = it.shell, GLASS
    R = raster(sh, it.outline, G['cell_m'])
    it.R = R
    zone = R['cover'].buffer(.05).buffer(-.05).intersection(it.outline.buffer(-G['wall_clear_m'], join_style='mitre'))
    zone = unary_union([p for p in polygons(zone) if p.area > 2.])
    o, u, v = sh['frame']
    U = lambda g: [float((np.asarray(q) - o) @ u) for q in shapely.get_coordinates(g)]
    V = lambda g: [float((np.asarray(q) - o) @ v) for q in shapely.get_coordinates(g)]
    band = lambda a0, a1, b0, b1: Polygon([o + u * a0 + v * b0, o + u * a1 + v * b0, o + u * a1 + v * b1, o + u * a0 + v * b1])
    hx, hy = np.meshgrid(R['xs'], R['ys'])
    high = np.isfinite(R['ceil']) & (R['ceil'] - np.where(np.isfinite(R['floor']), R['floor'], R['zlow']) >= G['rotunda_m'])
    high &= shapely.contains_xy(zone, hx, hy)
    parts = {}
    if high.sum() > 8:
        parts['rotunda'] = shapely.MultiPoint(np.column_stack([hx[high], hy[high]])).convex_hull.buffer(1.5, join_style='mitre').intersection(zone)
    rot = parts.get('rotunda', Polygon())
    u0, u1 = min(U(zone)), max(U(zone))
    if not rot.is_empty:
        ru0, ru1, rv0, rv1 = min(U(rot)), max(U(rot)), min(V(rot)), max(V(rot))
    else:
        ru0 = ru1 = (u0 + u1) / 2
        rv0, rv1 = -1e3, 1e3
    big = 1e3
    rest = zone.difference(rot)
    west, east = rest.intersection(band(-big, ru0, -big, big)), rest.intersection(band(ru1, big, -big, big))
    parts['west-pavilion'] = west.intersection(band(-big, u0 + G['pavilion_m'], -big, big))
    parts['west-wing'] = west.difference(parts['west-pavilion'])
    parts['east-pavilion'] = east.intersection(band(u1 - G['pavilion_m'], big, -big, big))
    parts['east-wing'] = east.difference(parts['east-pavilion'])
    mid = rest.intersection(band(ru0, ru1, -big, big))
    parts['porch'] = mid.intersection(band(-big, big, -big, rv0))
    parts['apse'] = mid.intersection(band(-big, big, rv1, big))
    z_all = R['floor'][np.isfinite(R['floor']) & shapely.contains_xy(zone, hx, hy)]
    z0 = float(np.median(z_all)) if len(z_all) else R['zlow']
    it.z, it.open_levels = {0.: z0}, set()
    it.level_sources = {0.: f"the host's floor ({sh['id']}): its lod0's floor under the glass (the rotunda's median; galleries within 0.12 m of it share it)"}
    it.space = []
    for name in ('rotunda', 'apse', 'porch', 'west-wing', 'east-wing', 'west-pavilion', 'east-pavilion'):
        g = unary_union([p for p in polygons(parts.get(name, Polygon())) if p.area > 4.])
        if g.is_empty:
            continue
        inside = shapely.contains_xy(g, hx, hy)
        fz = R['floor'][inside & np.isfinite(R['floor'])]
        cz = R['ceil'][inside & np.isfinite(R['ceil'])]
        it.space.append({'id': f'rule/{name}', 'name': name, 'level': 0., 'kind': 'gallery', 'theme': G['themes'][name], 'access': None,
                         'geometry': g, 'floor_m': float(np.median(fz)) if len(fz) else z0, 'ceiling_m': float(cz.max()) if len(cz) else z0 + 4.,
                         'source': f"rule: the {name.replace('-', ' ')} (the {G['themes'][name]} gallery) by the shell's glass and frame"})
    main = next((s for s in it.space if s['name'] == 'rotunda'), None)
    zmain = main['floor_m'] if main else z0
    for s in it.space:
        if abs(s['floor_m'] - zmain) <= .12:
            s['floor_m'] = zmain
    it.z[0.] = zmain
    it.zone = zone
    it.inner_outline = it.outline.buffer(-.15, join_style='mitre')
    it.floor = {0.: zone}
    it.mapped_floor, it.spans, it.fills = dict(it.floor), {}, {}
    it.trackbeds, it.tunnel_ends, it.conn, it.holes, it.lifts, it.columns = {}, {}, [], {}, [], {0.: []}
    it.posts = [p for p in R['posts'] if zone.buffer(-1.).contains(p.centroid)]
    it.screens = R['screens'].intersection(zone.buffer(-.3)) if not R['screens'].is_empty else LineString()
    it.obstacles = {0.: [p.buffer(.03) for p in it.posts]}
    it.notes.append(f"{len(it.posts)} of the shell's columns and arch feet stand in the interior; plants keep clear of them, and the rotunda's carry climbers")


def gallery_at(it, p):
    q = Point(p)
    return min(it.space, key=lambda s: s['geometry'].distance(q))


def zf(it, p):
    """The floor at a point: its gallery's."""
    return gallery_at(it, p)['floor_m']


# ---------------------------------------------------------------------------------------------------------- doors
def entries(it):
    """The main door (OSM's entrance=main, else the first door on the outline) on the zone's edge, with a host_opening
    for the game to open in the shell's glazing."""
    G = GLASS
    edge = it.zone.exterior if it.zone.geom_type == 'Polygon' else max(polygons(it.zone), key=lambda p: p.area).exterior
    doors = [o for o in it.d['openings'] if it.outline.buffer(3.).contains(o['geometry'])]
    doors.sort(key=lambda o: (o['tags'].get('entrance') != 'main', o['tags'].get('access') in ('private', 'no'), o['osm']))
    it.entry_points = {0.: []}
    W, Hh = G['door_m']
    for o in doors[:1]:
        s = nearest_points(edge, o['geometry'])[0]
        d = edge.project(s)
        a, b = edge.interpolate(max(0., d - .5)), edge.interpolate(min(edge.length, d + .5))
        t = unit(a.coords[0], b.coords[0])
        n = np.array([t[1], -t[0]])
        c = np.asarray(s.coords[0])
        if it.zone.contains(Point(c + n * .3)):
            n = -n
        z_in = zf(it, c)
        outside = c + n * (G['wall_clear_m'] + 1.)
        zo = float(at(it.R, *outside, 'floor')[0])
        zo = zo if np.isfinite(zo) and abs(zo - z_in) < 1.5 else z_in
        e = {'id': o['osm'].replace('/', '-'), 'kind': 'door', 'level': 0., 'outside': [*outside, zo], 'inside': [*(c - n * 1.), z_in], 'width': W,
             'source': o['osm'], 'at': c, 'along': t}
        it.entry_points[0.].append(e)
        door = c + n * G['wall_clear_m']
        it.cuts.append({'type': 'Feature', 'geometry': mapping(fitout.rect(door, t, W + .1, .5)), 'properties': {
            'id': e['id'], 'kind': 'host_opening', 'host_part': 'door', 'sill_m': round(z_in, 2), 'top_m': round(z_in + Hh, 2), 'wall_thickness_m': .25,
            'note': "the shell's door, opened for the cat (the shell's doors are closed glazing)", 'source': o['osm']}})
    if len(doors) > 1:
        it.notes.append('doors left closed: ' + ', '.join(f"{o['osm']} ({o['tags'].get('entrance', 'door')})" for o in doors[1:]))
    return it.entry_points[0.]


# ---------------------------------------------------------------------------------------------------------- walks
def walks(it):
    """The walks: the axis through the wings and pavilions; round the rotunda's central bed (outside its columns) with
    spurs to the door and the apse; a leg down each pavilion where it reaches past the wing (the L). Returns the walks'
    polygon and their centre lines (for the bands)."""
    G, P_ = GLASS, GLASS['paths_m']
    o, u, v = it.shell['frame']
    zone = it.zone
    F = lambda a, b: o + u * a + v * b
    Uc = lambda p: float((np.asarray(p) - o) @ u)
    Vc = lambda p: float((np.asarray(p) - o) @ v)
    coords = shapely.get_coordinates(zone)
    us = (coords - o) @ u
    u0, u1 = float(us.min()), float(us.max())
    # The axis runs down the wings' ridge: across each wing every 2 m, where the glass is highest over the floor (a
    # gallery may take in lower glasshouses beside its wing, which would pull a centroid off the ridge).
    wings = [s['geometry'] for s in it.space if s['name'].endswith('wing')]
    ridge = []
    for g in wings:
        gu = [Uc(q) for q in shapely.get_coordinates(g)]
        for a_ in np.arange(min(gu) + 1., max(gu) - 1., 2.):
            vs = np.arange(-25., 25., .25)
            pts = np.asarray([F(a_, b_) for b_ in vs])
            ok = shapely.contains_xy(g, pts[:, 0], pts[:, 1])
            if ok.sum() < 4:
                continue
            h = at(it.R, pts[ok, 0], pts[ok, 1], 'ceil')
            if np.isfinite(h).any():
                ridge.append(float(vs[ok][int(np.nanargmax(np.where(np.isfinite(h), h, -np.inf)))]))
    rot0 = next((s for s in it.space if s['name'] == 'rotunda'), None)
    v_axis = float(np.median(ridge)) if ridge else (Vc(rot0['geometry'].centroid.coords[0]) if rot0 else 0.)
    lines, strips, rings = [], [], []
    axis = LineString([F(u0 + 1.2, v_axis), F(u1 - 1.2, v_axis)])
    rot = next((s for s in it.space if s['name'] == 'rotunda'), None)
    it.rotunda = None
    if rot is not None:
        c = np.asarray(rot['geometry'].centroid.coords[0])
        near = [p for p in it.posts if rot['geometry'].buffer(.5).contains(p.centroid)]
        rc = float(np.median([Point(c).distance(p.centroid) for p in near])) if near else .3 * math.sqrt(rot['geometry'].area / math.pi)
        r_in = rc + .5
        r_out = r_in + P_['ring']
        ring = Point(c).buffer(r_out, 64).difference(Point(c).buffer(r_in, 64))
        strips.append(ring)
        rings.append((c, (r_in + r_out) / 2))
        it.rotunda = {'centre': c, 'bed_r': r_in, 'ring_r': r_out, 'columns_r': rc}
        cut = Point(c).buffer(r_in, 64)
        strips.append(strip(axis, P_['axis']).difference(cut))
        for piece in getattr(axis.difference(Point(c).buffer(r_out - .2)), 'geoms', [axis.difference(Point(c).buffer(r_out - .2))]):
            lines.append(piece)
        for e in it.entry_points.get(0., []):
            q = np.asarray(e['inside'][:2])
            start = c + unit(c, q) * (r_out - .3)
            spur = LineString([start, q + unit(c, q) * 1.0])
            strips.append(strip(spur, P_['spur']))
            lines.append(spur)
        apse = next((s for s in it.space if s['name'] == 'apse'), None)
        if apse is not None:
            far = max(Vc(q) for q in shapely.get_coordinates(apse['geometry']))
            spur = LineString([c + v * (r_out - .3), F(Uc(c), far - 1.2)])
            strips.append(strip(spur, P_['spur']))
            lines.append(spur)
    else:
        strips.append(strip(axis, P_['axis']))
        lines.append(axis)
    for s in it.space:
        if not s['name'].endswith('pavilion'):
            continue
        g = s['geometry']
        vs = [Vc(q) for q in shapely.get_coordinates(g)]
        uc = Uc(g.centroid.coords[0])
        for end in (min(vs), max(vs)):
            if abs(end - v_axis) > 6.:
                leg = LineString([F(uc, v_axis), F(uc, end + (1.2 if end < v_axis else -1.2))])
                strips.append(strip(leg, P_['leg']))
                lines.append(leg)
    paths = unary_union(strips).intersection(zone.buffer(-.15))
    paths = unary_union([p for p in polygons(paths) if p.area > .5])
    # Where a walk passes the shell's inner glazing (a vestibule, a partition), a door of the shell's to open there.
    doors = []
    if not it.screens.is_empty:
        for line in lines + [LineString([np.asarray(c) + np.array([r, 0.]), np.asarray(c) - np.array([r, 0.])]) for c, r in []]:
            hit = line.intersection(it.screens)
            for q in [g for g in getattr(hit, 'geoms', [hit]) if not g.is_empty]:
                q = np.asarray(q.centroid.coords[0])
                if any(np.hypot(*(q - p)) < 1.5 for p in doors):
                    continue
                doors.append(q)
                s0 = line.project(Point(q))
                d = unit(line.interpolate(max(0., s0 - .2)).coords[0], line.interpolate(min(line.length, s0 + .2)).coords[0])
                z = zf(it, q)
                it.cuts.append({'type': 'Feature', 'geometry': mapping(fitout.rect(q, d, .6, P_['axis'] + .2)), 'properties': {
                    'id': f'rule-inner-door-{len(doors) - 1}', 'kind': 'host_opening', 'host_part': 'door', 'sill_m': round(z, 2), 'top_m': round(z + 2.2, 2),
                    'wall_thickness_m': .2, 'note': "the shell's inner glazing where a walk passes it (a vestibule or a partition): open a door there",
                    'source': 'rule: a walk through the shell'}})
    gaps = unary_union([Point(q).buffer(P_['axis'] / 2 + .3) for q in doors]) if doors else Polygon()
    walls = it.screens.difference(gaps) if not it.screens.is_empty else it.screens
    if not walls.is_empty:
        it.obstacles[0.].append(walls.buffer(.04))
    it.inner_doors = len(doors)
    return paths, lines, rings


def surface_walks(it, paths, lines, rings):
    """The walks' finish (lod0): a light stone border, a tiled field, a dark centre band with light inlays every 0.9 m;
    plain tiles in lod1; walkable and in collision."""
    P_ = GLASS['paths_m']
    inner = paths.buffer(-P_['border'], join_style='mitre')
    border = paths.difference(inner)
    bands, inlays = [], []
    for line in lines:
        bands.append(strip(line, P_['band']))
        L = line.length
        for s in np.arange(P_['inlay_pitch'] / 2, L, P_['inlay_pitch']):
            p = np.asarray(line.interpolate(s).coords[0])
            d = unit(line.interpolate(max(0., s - .1)).coords[0], line.interpolate(min(L, s + .1)).coords[0])
            inlays.append(affinity.rotate(fitout.rect(p, d, P_['inlay'], P_['inlay']), 45, origin=Point(p)))
    for c, r in rings:
        bands.append(Point(c).buffer(r + P_['band'] / 2, 64).difference(Point(c).buffer(r - P_['band'] / 2, 64)))
        n = int(2 * math.pi * r / P_['inlay_pitch'])
        for k in range(n):
            a = 2 * math.pi * k / n
            p = np.asarray(c) + np.array([math.cos(a), math.sin(a)]) * r
            inlays.append(affinity.rotate(fitout.rect(p, (-math.sin(a), math.cos(a)), P_['inlay'], P_['inlay']), 45, origin=Point(p)))
    band = unary_union(bands).intersection(inner.buffer(-.06))
    inl = unary_union(inlays).intersection(band.buffer(-.03))
    band = band.difference(inl)
    field = inner.difference(band).difference(inl)
    # Ramps (at most 10 degrees) where a walk's centre line crosses into a gallery whose floor differs by 5 cm or more.
    ramps = []
    for line in lines:
        for a in it.space:
            for b in it.space:
                if a is b or b['floor_m'] - a['floor_m'] < .05:
                    continue
                cross = line.intersection(a['geometry'].buffer(.02).intersection(b['geometry'].buffer(.02)))
                if cross.is_empty:
                    continue
                q = np.asarray(cross.centroid.coords[0])
                d = unit(line.coords[0], line.coords[-1])
                if not b['geometry'].buffer(.05).contains(Point(q + d * .6)):
                    d = -d
                Lr = max(1.2, (b['floor_m'] - a['floor_m']) / math.tan(math.radians(10)))
                ramps.append((fitout.rect(q, d, Lr, GLASS['paths_m']['axis'] + .4).intersection(paths), q - d * Lr / 2, d, Lr, a['floor_m'], b['floor_m']))
    on_ramp = unary_union([r[0] for r in ramps]) if ramps else Polygon()
    for s in it.space:
        g = s['geometry'].buffer(.01)
        z = s['floor_m']
        for mat, geo in (('path_border', border), ('path_tile', field), ('path_band', band), ('path_inlay', inl)):
            part = geo.intersection(g).difference(on_ramp)
            if not part.is_empty:
                it.visual.horizontal(mat, part, z, True)
        part = paths.intersection(g).difference(on_ramp)
        if not part.is_empty:
            for m in (it.lod1, it.walk, it.coll):
                m.horizontal('path_tile', part, z, True)
    for poly, start, d, Lr, za, zb in ramps:
        for p in polygons(poly):
            tris = [np.asarray(q.exterior.coords)[:3] for q in shapely.constrained_delaunay_triangles(p).geoms if q.area > 1e-8]
            T = [[(x, y, za + (zb - za) * min(1., max(0., float((np.array([x, y]) - start) @ d) / Lr))) for x, y in t] for t in tris]
            for m in (it.visual, it.lod1, it.walk, it.coll):
                m.tris('path_tile', T, (0, 0, 1))
    it.ramps = len(ramps)


# ---------------------------------------------------------------------------------------------------------- ponds
def ponds(it, paths=None):
    """The aquatic gallery's ponds: ellipses along the axis of 34 and 17 m2 (as round as their bed allows: 1.7, 2.3 or 3
    times as long as wide), at least 1 m from the walks, water 8 cm
    under the floor and 0.7 m deep, a stone coping 0.32 m wide and 0.26 m high, an iron rail where a walk passes within
    1.4 m; lily pads with a few flowers on the water."""
    G, Pm = GLASS, GLASS['pond_m']
    o, u, v = it.shell['frame']
    out = []
    wanted = list(G['ponds_m2'])
    for s in it.space:
        if s['theme'] != 'aquatic' or not wanted:
            continue
        # Room for the coping, a walk round the pond and its edges.
        avail = s['geometry'].buffer(-(Pm['loop'] + .6))           # the pond and its coping; round them a walk and a bed
        for q in it.posts:
            avail = avail.difference(q.buffer(Pm['coping'][0] + .3))
        if not it.screens.is_empty:
            avail = avail.difference(it.screens.buffer(2.6))
        rng = np.random.default_rng(zlib.crc32(s['id'].encode()))
        for area in list(wanted):
            shapes = None
            cands = []
            x0, y0, x1, y1 = avail.bounds
            cx, cy = avail.centroid.x, avail.centroid.y
            for x in np.arange(x0, x1, .5):
                for y in np.arange(y0, y1, .5):
                    cands.append((math.hypot(x - cx, y - cy), x, y))
            cands.sort()
            ang = math.degrees(math.atan2(u[1], u[0]))
            for ratio in Pm['ratio']:                          # longer and narrower where a wing is narrow
                a = math.sqrt(area * ratio / math.pi)
                b = a / ratio
                for turn in (0., 90.):                         # along the axis, or across it (a pavilion)
                    for _, x, y in cands:
                        e = affinity.rotate(affinity.scale(Point(0, 0).buffer(1., 32), a, b), ang + turn, origin=(0, 0))
                        e = affinity.translate(e, x, y)
                        if avail.contains(e.buffer(Pm['coping'][0])):
                            shapes = e
                            break
                    if shapes is not None:
                        break
                if shapes is not None:
                    break
            if shapes is None:
                continue
            wanted.remove(area)
            avail = avail.difference(shapes.buffer(Pm['coping'][0] + 2 * Pm['loop'] + 1.2))
            out.append({'shape': shapes, 'gallery': s, 'a': a, 'b': b, 'rng': rng})
    for area in wanted:
        it.notes.append(f'no room for a {area:.0f} m2 pond in the aquatic galleries')
    for k, p in enumerate(out):
        e, s = p['shape'], p['gallery']
        z = s['floor_m']
        zw = z - Pm['water_below_floor']
        cop = e.buffer(Pm['coping'][0]).difference(e)
        for m in (it.visual, it.lod1, it.coll):
            m.prism('pond_coping', cop, z, z + Pm['coping'][1])
        for m in (it.visual, it.lod1):
            m.horizontal('water', e, zw, True)
        it.visual.sides('pond_liner', e, zw - Pm['depth'], zw, outward=False)
        it.visual.horizontal('pond_liner', e, zw - Pm['depth'], True)
        it.obstacles[0.].append(e.buffer(Pm['coping'][0]))
        c = np.asarray(e.centroid.coords[0])
        for m, detail in ((it.visual, 1.), (it.lod1, .35)):
            plants.lily_pads(m, np.random.default_rng(zlib.crc32(f'pads{k}'.encode())), (c[0], c[1], zw), min(p['a'], p['b']) * .8, detail)
        # The rail along the half of the coping that faces the door and the axis.
        ring = e.buffer(Pm['coping'][0] - .08).exterior
        o, u, v = it.shell['frame']
        door = np.asarray(it.entry_points[0.][0]['inside'][:2]) if it.entry_points.get(0.) else o
        side = Point(np.asarray(e.centroid.coords[0]) + unit(e.centroid.coords[0], door) * 50).buffer(50.)
        near = ring.intersection(side)
        for part in getattr(near, 'geoms', [near]):
            if part.geom_type != 'LineString' or part.length < 1.:
                continue
            pts = [np.asarray(part.interpolate(t).coords[0]) for t in np.arange(0, part.length + 1e-6, G['rail_m']['post_pitch'])]
            top = z + Pm['coping'][1] + G['rail_m']['height']
            for q in pts:
                fitout.box3(it.visual, 'rail_iron', q, (1., 0.), .04, .04, z + Pm['coping'][1], top)
            path3 = [(*np.asarray(part.interpolate(t).coords[0]), top) for t in np.linspace(0, part.length, max(2, int(part.length / .4)))]
            it.visual.sweep('rail_iron', path3, fitout.ring(.022, 8), round_=True)
            low = [(x, y, z + Pm['coping'][1] + .12) for x, y, _ in path3]
            it.visual.sweep('rail_iron', low, fitout.ring(.012, 6), round_=True)
            for t in np.arange(.15, part.length, .15):
                q = np.asarray(part.interpolate(t).coords[0])
                it.visual.sides('rail_iron', fitout.rect(q, (1., 0.), .014, .014), z + Pm['coping'][1] + .12, top)
            it.coll.prism('rail_iron', strip(part, .05), z + Pm['coping'][1], top)
        it.features.append({'type': 'Feature', 'geometry': mapping(e), 'properties': {
            'feature': 'pond', 'id': f"{s['id']}-pond-{k}", 'level': 0., 'water_m': round(zw, 2), 'depth_m': Pm['depth'], 'area_m2': round(e.area, 1),
            'source': 'rule: the aquatic gallery\'s ponds'}})
    return out


# ---------------------------------------------------------------------------------------------------------- beds
def beds(it, paths, pond_list):
    """Beds: the zone less the walks, ponds and columns; soil 0.18 m over the floor inside timber kerbs 0.12 m wide;
    walkable (a kerb is within the cat's step). Returns the beds per gallery (the soil's plan)."""
    G = GLASS
    kw, kh = G['kerb_m']
    taken = unary_union([paths] + [p['shape'].buffer(GLASS['pond_m']['coping'][0]) for p in pond_list] + [q.buffer(.06) for q in it.posts])
    zlow = min(s['floor_m'] for s in it.space)
    out = {}
    for s in it.space:
        g = s['geometry'].difference(taken)
        z = s['floor_m']
        others = unary_union([o['geometry'] for o in it.space if o is not s and o['floor_m'] != z])
        edge_to = paths.buffer(.05).union(others.buffer(.05)) if not others.is_empty else paths.buffer(.05)
        soil_all = []
        for b in polygons(g):
            if b.area < .4:
                continue
            b = b.simplify(.03)
            from hall import segments
            for a, c, L, d in segments(b.boundary.intersection(edge_to), .1, .03):
                w = np.array([-d[1], d[0]])
                inward = w if b.contains(Point(a + d * L / 2 + w * .1)) else -w
                k = fitout.rect(a + d * L / 2 + inward * kw / 2, d, L + .02, kw)
                for m in (it.visual, it.lod1, it.coll):
                    m.prism('kerb', k, zlow, z + kh + .03, bottom=False)
            for m in (it.visual, it.lod1, it.walk, it.coll):
                m.horizontal('soil', b, z + kh, True)
            soil_all.append(b)
        out[s['id']] = unary_union(soil_all) if soil_all else Polygon()
    return out


# ---------------------------------------------------------------------------------------------------------- planting
def envelope(it, x, y):
    """The glass's height over the floor at a point."""
    c = float(at(it.R, x, y, 'ceil')[0])
    return c - zf(it, (x, y)) if np.isfinite(c) else 3.


KINDS = {  # kind: (clear radius m, height range m, trunk)
    'palm': (1.8, (4.5, 9.), True), 'banana': (1.1, (2.6, 4.2), True), 'tree_fern': (1.2, (2.2, 4.0), True), 'cycad': (1.1, (1.2, 2.4), True),
    'elephant_ear': (.9, (1.5, 2.7), False), 'shrub': (.85, (1.5, 2.9), False), 'fern': (.7, (.8, 1.3), False), 'rosette': (.45, (.4, .8), False),
    'orchid': (.3, (.3, .5), False), 'papyrus': (.45, (1.2, 2.0), False), 'pitcher': (.3, (.4, .6), False), 'groundcover': (.4, (.15, .3), False),
}
CANOPY = ('palm', 'banana', 'tree_fern', 'cycad')            # the understorey grows under these, clear of their trunks
ASSETS = {  # kind: (height built m, variants, draw distance m, lod1 beyond m)
    'palm': (6.5, 3, 250, 40), 'banana': (3.4, 3, 200, 30), 'tree_fern': (3.2, 3, 200, 30), 'cycad': (1.8, 2, 120, 20),
    'elephant_ear': (2.1, 3, 120, 20), 'shrub': (2.2, 4, 120, 20), 'fern': (1.05, 3, 60, 12), 'rosette': (.6, 3, 40, 10),
    'orchid': (.42, 3, 30, 8), 'papyrus': (1.6, 2, 80, 15), 'pitcher': (.5, 2, 30, 8), 'groundcover': (.25, 4, 30, 8),
}
NOTES = {'palm': 'feather palm: ringed trunk, pinnate fronds', 'banana': 'banana: pseudostem, paddle leaves with torn margins',
         'tree_fern': 'tree fern: slender trunk, arching fronds', 'cycad': 'cycad: stout trunk, a vase of stiff fronds',
         'elephant_ear': 'elephant ear (Alocasia, Colocasia): heart leaves on long stalks', 'shrub': 'leafy shrub: leaning stems, oval or lance leaves',
         'fern': 'ground fern: arching fronds from a crown', 'rosette': 'bromeliad rosette: toothed strap leaves, some with a flower spike',
         'orchid': 'orchid: strap leaves and a spray of flowers', 'papyrus': 'papyrus: thin stems with sprays of thread leaves',
         'pitcher': 'pitcher plants: hooded trumpets', 'groundcover': 'groundcover: a low clump of small oval leaves'}
MIX = {  # theme: [(kind, plants per m2 of bed)]: canopy first, then the understorey
    'lowland': [('palm', .012), ('banana', .06), ('cycad', .012), ('elephant_ear', .18), ('shrub', .16), ('fern', .2), ('rosette', .14), ('orchid', .07), ('groundcover', .45)],
    'highland': [('tree_fern', .09), ('shrub', .1), ('elephant_ear', .07), ('fern', .26), ('rosette', .14), ('orchid', .14), ('groundcover', .4)],
    'aquatic': [('papyrus', .1), ('elephant_ear', .16), ('shrub', .09), ('pitcher', .1), ('fern', .14), ('rosette', .06), ('groundcover', .35)],
    'potted': [('cycad', .015), ('shrub', .1), ('fern', .12), ('rosette', .1), ('orchid', .07), ('groundcover', .3)],
    'porch': [('shrub', .08), ('fern', .14), ('rosette', .1), ('groundcover', .5)],
}


def asset_id(kind, v):
    return f"plant-{kind.replace('_', '-')}-{v}"


def plant_assets(it):
    """Every plant kind built once per variant (plants.py) at its height built, as package assets: lod0 at full detail,
    lod1 with six leaves in ten, each a simpler blade (leaflets single triangles)."""
    it.assets = getattr(it, 'assets', {})
    for kind, (h, n, far, near) in ASSETS.items():
        for v in range(n):
            seed = zlib.crc32(asset_id(kind, v).encode())
            lod0, lod1 = Mesh(), Mesh()
            res = build_plant(kind, lod0, np.random.default_rng(seed), (0., 0., 0.), 1., h)
            build_plant(kind, lod1, np.random.default_rng(seed), (0., 0., 0.), .6, h)
            it.assets[asset_id(kind, v)] = instancing.Asset(asset_id(kind, v), kind, lod0, lod1, far, near, NOTES[kind], trunk_m=res[1])


def overreach(it, V, clear=.2, floor=None):
    """How far vertices reach past the glass: the most any stands over the glass above it less `clear`; and whether
    any lies outside the outline (through a wall) or over a walk lower than 2.2 m over `floor` (more than 0.3 m in from
    the walk's edge: visitors walk upright under the planting)."""
    if not len(V):
        return 0., False
    ceil = at(it.R, V[:, 0], V[:, 1], 'ceil')
    over = np.where(np.isfinite(ceil), V[:, 2] - (ceil - clear), 0.)
    out = ~shapely.contains_xy(it.inner_outline, V[:, 0], V[:, 1])
    walk = getattr(it, 'walk_clear', None)
    if floor is not None and walk is not None and not walk.is_empty:
        low = V[:, 2] < floor + GLASS['walk_clear_m'][0]
        out |= low & shapely.contains_xy(walk, V[:, 0], V[:, 1])
    return float(over.max()), bool(out.any())


def grow(it, kind, rng, p, z, room):
    """One plant of a kind at p (on soil at z): one of the kind's assets, turned at random and scaled to a height drawn
    from the kind's range under the glass, with a tint. Where it would reach past the glass over any vertex (0.2 m
    clear) or out through a wall, it is made smaller, up to four times, else left out. Returns its height and trunk
    radius, or None. The walks stay clear to 2.2 m (overreach)."""
    lo, hi = KINDS[kind][1]
    top = room - GLASS['plant_clear_m']
    if top < lo:
        return None
    h = float(rng.uniform(lo, min(hi, top)))
    a = it.assets[asset_id(kind, int(rng.integers(ASSETS[kind][1])))]
    yaw = float(rng.uniform(0, 360))
    for attempt in range(5):
        r = instancing.row(a, (p[0], p[1], z), yaw, h / a.height_m)      # checked as the row will carry it (rounded)
        over, through = overreach(it, instancing.place(a.V, r['yaw_degrees_enu'], r['scale'][0], r['position_enu_m']), floor=zf(it, p))
        if over <= 0 and not through:
            break
        h *= .8 if through else max(.5, min(.85, 1 - (over + .1) / max(h, .1)))
        if h < lo or attempt == 4:
            return None
    it.instances.append({**r, 'tint': [round(float(v), 3) for v in instancing.tint(rng, hue=GLASS['tint_hue'], key=r['position_enu_m'])]})
    return h, a.trunk_m * h / a.height_m


def put(it, kind, rng, p, h):
    """A plant of a kind standing at p, about h tall (in a pot, in an urn), made smaller where it would reach through
    the glass or a wall; None if it cannot stand there."""
    a = it.assets[asset_id(kind, int(rng.integers(ASSETS[kind][1])))]
    yaw = float(rng.uniform(0, 360))
    for _ in range(4):
        r = instancing.row(a, p, yaw, h / a.height_m)
        over, through = overreach(it, instancing.place(a.V, r['yaw_degrees_enu'], r['scale'][0], r['position_enu_m']), floor=zf(it, p))
        if over <= 0 and not through:
            it.instances.append({**r, 'tint': [round(float(v), 3) for v in instancing.tint(rng, hue=GLASS['tint_hue'], key=r['position_enu_m'])]})
            return h
        h *= .75
    return None


def build_plant(kind, m, r, base, detail, h):
    """Builds one plant of a kind and height into a mesh (plants.py)."""
    seed = int(r.integers(1 << 30))
    r = np.random.default_rng(seed)
    if kind == 'palm':
        return plants.palm(m, r, base, detail, h - .7)
    if kind == 'banana':
        return plants.banana(m, r, base, detail, h - .3)
    if kind == 'tree_fern':
        return plants.tree_fern(m, r, base, detail, h - .6)
    if kind == 'cycad':
        return plants.cycad(m, r, base, detail, h / 2.)
    if kind == 'elephant_ear':
        return plants.elephant_ear(m, r, base, detail, h / 1.6)
    if kind == 'fern':
        return plants.fern(m, r, base, detail, h / .45)
    if kind == 'rosette':
        return plants.rosette(m, r, base, detail, h / .5, mats=(('leaf_mid', 'leaf_dark'), ('leaf_red', 'leaf_dark'), ('leaf_light', 'leaf_mid'))[seed % 3],
                              flower=('flower_red', 'flower_pink', None)[seed % 3])
    if kind == 'orchid':
        return plants.orchid(m, r, base, detail, ('flower_white', 'flower_pink', 'flower_yellow')[seed % 3])
    if kind == 'papyrus':
        return plants.papyrus(m, r, base, detail, h)
    if kind == 'shrub':
        return plants.shrub(m, r, base, detail, h)
    if kind == 'pitcher':
        return plants.pitcher(m, r, base, detail)
    return plants.groundcover(m, r, base, detail, h / .25)


def planting(it, bed_map, pond_list):
    """Each gallery's beds planted by its mix, canopy first: points drawn at random in the beds, kept clear of the
    plants placed (by their radius; the understorey grows under palms, bananas, tree ferns and cycads, clear of their
    trunks) and of the walks (trunks 0.25 m inside the kerb), each sized to the glass over it; the shell's columns
    carry climbers; under the dome, palms and figs of the street library. Plants are package instances; their trunks
    are in collision."""
    counts = {}
    meshes = ((it.visual, 1.), (it.lod1, .2))
    placed = []                                   # (x, y, radius, trunk radius, canopy)
    # Street-library trees under the dome, round the central bed.
    if it.rotunda is not None:
        c = it.rotunda['centre']
        soil = bed_map.get('rule/rotunda', Polygon())
        z = zf(it, c) + GLASS['kerb_m'][1]
        spots = [(np.asarray(c), 'tree_canary_date_palm_medium', 9.)] + [(np.asarray(c) + np.array([math.cos(a), math.sin(a)]) * it.rotunda['bed_r'] * .55,
                                                                           asset, nominal) for a, asset, nominal in
                                                                          ((.6, 'tree_ficus_medium', 9.), (2.7, 'tree_canary_date_palm_small', 6.), (4.6, 'tree_mexican_fan_palm_small', 10.))]
        for q, asset, nominal in spots:
            if not soil.buffer(-.3).contains(Point(q)):
                continue
            room = envelope(it, *q) - GLASS['plant_clear_m'] - 1.
            scale = round(min(1.3, room / nominal), 2)
            if scale < .6:
                continue
            it.instances.append({'library': 'street', 'asset': asset, 'position_enu_m': [round(q[0], 3), round(q[1], 3), round(z, 3)],
                                 'yaw_degrees_enu': round(float(zlib.crc32(asset.encode()) % 360), 1), 'scale': [scale] * 3})
            it.obstacles[0.].append(Point(q).buffer(.45))
            it.coll.prism('trunk_palm', Point(q).buffer(.35, 2), z, z + 3.)
            placed.append((q[0], q[1], 2.2, .45, 1.))
            counts[asset] = counts.get(asset, 0) + 1
        # Climbers on the columns.
        for k, post in enumerate(it.posts):
            if it.rotunda and Point(c).distance(post.centroid) < it.rotunda['ring_r'] + 1.:
                q = np.asarray(post.centroid.coords[0])
                room = envelope(it, *q) - GLASS['plant_clear_m']
                for m, detail in meshes:
                    plants.climber(m, np.random.default_rng(1000 + k), (q[0], q[1], zf(it, q)), detail, min(5., room), radius=math.sqrt(post.area / math.pi))
                counts['climber'] = counts.get('climber', 0) + 1
    # Marginal plants round the ponds.
    for k, p in enumerate(pond_list):
        rng = np.random.default_rng(zlib.crc32(f'margin{k}'.encode()))
        ring = p['shape'].buffer(GLASS['pond_m']['coping'][0] + .5).exterior
        soil = bed_map.get(p['gallery']['id'], Polygon())
        for t in np.arange(0, ring.length, 1.1):
            q = np.asarray(ring.interpolate(t + rng.uniform(-.3, .3)).coords[0])
            if not soil.buffer(-.15).contains(Point(q)):
                continue
            kind = ('papyrus', 'pitcher', 'elephant_ear')[int(rng.integers(3))]
            res = grow(it, kind, rng, q, zf(it, q) + GLASS['kerb_m'][1], envelope(it, *q))
            if res:
                placed.append((q[0], q[1], KINDS[kind][0] * .8, res[1], 0.))
                counts[kind] = counts.get(kind, 0) + 1
    for s in it.space:
        soil = bed_map.get(s['id'], Polygon())
        if soil.is_empty:
            continue
        rng = np.random.default_rng(zlib.crc32(s['id'].encode()))
        z = s['floor_m'] + GLASS['kerb_m'][1]
        for kind, density in MIX[s['theme']]:
            r, (lo, hi), trunk = KINDS[kind]
            under = kind not in CANOPY
            inner = soil.buffer(-(.25 if trunk else .08))
            if inner.is_empty:
                continue
            want = int(round(density * soil.area))
            x0, y0, x1, y1 = inner.bounds
            tries = 0
            got = 0
            while got < want and tries < want * 30:
                tries += 1
                q = (rng.uniform(x0, x1), rng.uniform(y0, y1))
                if not inner.contains(Point(q)) or (not it.screens.is_empty and it.screens.distance(Point(q)) < r * .8):
                    continue
                if placed:
                    P = np.asarray(placed)
                    d = np.hypot(P[:, 0] - q[0], P[:, 1] - q[1])
                    clash = np.where(P[:, 4] > 0, d < P[:, 3] + r * .5, d < (P[:, 2] + r) * .55) if under else d < (P[:, 2] + r) * .6
                    if clash.any():
                        continue
                res = grow(it, kind, rng, q, z, envelope(it, *q))
                if res is None:
                    continue
                height, tr = res
                placed.append((q[0], q[1], r, tr, 0. if under else 1.))
                got += 1
                if tr > 0:
                    it.obstacles[0.].append(Point(q).buffer(tr + .05, 2))
                    it.coll.prism('trunk_palm', Point(q).buffer(tr, 2), z, z + min(height, 2.5))
            counts[kind] = counts.get(kind, 0) + got
    it.plant_counts = counts


# ---------------------------------------------------------------------------------------------------------- furniture
def staging(it, bed_map):
    """The potted-plants gallery: two-tier timber staging along its glass walls (0.85 m deep, tiers at 0.72 and
    1.12 m), with terracotta pots every 0.46 m holding small plants; urns with cycads by the door."""
    G = GLASS
    S = G['staging_m']
    out = Polygon()
    for s in it.space:
        if s['theme'] != 'potted':
            continue
        rng = np.random.default_rng(zlib.crc32(('staging' + s['id']).encode()))
        z = s['floor_m']
        soil = bed_map.get(s['id'], Polygon())
        edge = s['geometry'].boundary.intersection(it.zone.boundary.buffer(.1))
        from hall import segments
        for a, b, L, d in segments(edge, 2.5, .2):
            w = np.array([-d[1], d[0]])
            inward = w if s['geometry'].contains(Point(a + d * L / 2 + w * .5)) else -w
            for tier, (dz, off) in enumerate(((S['tiers'][0], S['depth'] * .72), (S['tiers'][1], S['depth'] * .28))):
                c = a + d * L / 2 + inward * (off + .05)
                fitout.box3(it.visual, 'staging', c, d, L - .3, S['depth'] * .44, z + dz - .05, z + dz)
                fitout.box3(it.lod1, 'staging', c, d, L - .3, S['depth'] * .44, z + dz - .05, z + dz)
                for x in np.arange(-L / 2 + .3, L / 2 - .2, 1.2):
                    for sgn in (-1, 1):
                        fitout.box3(it.visual, 'staging', c + d * x + inward * sgn * S['depth'] * .19, d, .05, .05, z, z + dz - .05)
                for x in np.arange(-L / 2 + .4, L / 2 - .3, S['pot_pitch']):
                    q = c + d * x
                    top = plants.pot(it.visual, rng, (q[0], q[1], z + dz), .14, .22)
                    plants.pot(it.lod1, rng, (q[0], q[1], z + dz), .14, .22)
                    kind = ('fern', 'rosette', 'orchid')[int(rng.integers(3))]
                    put(it, kind, rng, top, {'fern': .5, 'rosette': .42, 'orchid': .4}[kind])
            foot = fitout.rect(a + d * L / 2 + inward * (S['depth'] / 2 + .05), d, L - .3, S['depth'])
            it.coll.prism('staging', foot, z, z + S['tiers'][1])
            it.obstacles[0.].append(foot)
            out = out.union(foot)
    for e in it.entry_points.get(0., []):
        c, t = np.asarray(e['inside'][:2]), np.asarray(e['along'])
        n = unit(e['outside'][:2], e['inside'][:2])
        for sgn in (-1, 1):
            q = c + t * sgn * 1.7 + n * .6
            if not it.zone.buffer(-.4).contains(Point(q)):
                continue
            z = zf(it, q)
            top = plants.urn(it.visual, (q[0], q[1], z), 1.1)
            plants.urn(it.lod1, (q[0], q[1], z), 1.1)
            put(it, 'cycad', np.random.default_rng(77 + sgn), top, 1.1)
            it.coll.prism('urn', Point(q).buffer(.3, 6), z, z + .75)
            it.obstacles[0.].append(Point(q).buffer(.35))
    return out


def benches_and_lamps(it, paths, lines):
    """Benches of the street library facing the beds round the rotunda's ring and in the wings; then the lamps."""
    G = GLASS
    o, u, v = it.shell['frame']
    seats = []
    if it.rotunda is not None:
        c = it.rotunda['centre']
        r = it.rotunda['ring_r'] + .45
        for a in np.linspace(math.pi / 8, 2 * math.pi + math.pi / 8, 8, endpoint=False):
            seats.append((np.asarray(c) + np.array([math.cos(a), math.sin(a)]) * r, a + math.pi))
    for line in lines:
        for k, s0 in enumerate(np.arange(5., line.length - 3., 10.)):
            p = np.asarray(line.interpolate(s0).coords[0])
            d = unit(line.interpolate(max(0., s0 - .2)).coords[0], line.interpolate(min(line.length, s0 + .2)).coords[0])
            w = np.array([-d[1], d[0]]) * (1 if k % 2 else -1)
            seats.append((p + w * (GLASS['paths_m']['axis'] / 2 + .45), math.atan2(-w[1], -w[0])))
    n = 0
    for q, yaw in seats:
        foot = fitout.rect(q, (math.cos(yaw + math.pi / 2), math.sin(yaw + math.pi / 2)), 1.8, .7)
        if not it.zone.buffer(-.2).contains(foot) or any(foot.intersects(ob) for ob in it.obstacles[0.]) or n >= 8:
            continue
        z = zf(it, q) + (GLASS['kerb_m'][1] if not paths.contains(Point(q)) else 0.)
        it.instances.append({'library': 'street', 'asset': 'bench', 'position_enu_m': [round(q[0], 3), round(q[1], 3), round(z, 3)],
                             'yaw_degrees_enu': round(math.degrees(yaw) - 90, 1)})
        it.obstacles[0.].append(foot)
        n += 1
    lamps(it, lines)
    it.furniture_counts = {'benches': n, 'lamps': len(it.lights)}


def lamps(it, lines):
    """Lamps hung from the shell, none standing on the floor: four on the rotunda's columns (those nearest the four
    quarters), each on a bracket out over the ring walk; and on the glazing bars beside the walks (10 m off at most),
    every 9 m on alternate sides. An iron arm with a stay from the column or the bars, and a lantern hanging from its
    end (anchors for the game's lights), 3.2 m over the floor or 0.6 m under the glass, whichever is lower."""
    L_ = GLASS['lamp_m']
    mounts = []                                   # (the support's face, the way into the room)
    if it.rotunda is not None:
        c = np.asarray(it.rotunda['centre'])
        ring = [p for p in it.posts if Point(c).distance(p.centroid) < it.rotunda['ring_r'] + 1.]
        for a in ((0., math.pi / 2, math.pi, 3 * math.pi / 2) if ring else ()):
            want = c + np.array([math.cos(a), math.sin(a)]) * it.rotunda['ring_r']
            post = min(ring, key=lambda p: Point(want).distance(p.centroid))
            q = np.asarray(post.centroid.coords[0])
            out = unit(c, q)
            mounts.append((q + out * math.sqrt(post.area / math.pi), out))
    wall = it.inner_outline.boundary
    for line in lines:
        for k, s in enumerate(np.arange(L_['pitch'] / 2, line.length, L_['pitch'])):
            p = np.asarray(line.interpolate(s).coords[0])
            d = unit(line.interpolate(max(0., s - .1)).coords[0], line.interpolate(min(line.length, s + .1)).coords[0])
            for side in ((1, -1) if k % 2 else (-1, 1)):
                w = np.array([-d[1], d[0]]) * side
                hit = LineString([p, p + w * 10.]).intersection(wall)
                pts = [np.asarray(g.coords[0]) for g in getattr(hit, 'geoms', [hit]) if not g.is_empty and g.geom_type == 'Point']
                if pts:
                    mounts.append((min(pts, key=lambda x: np.hypot(*(x - p))), -w))
                    break
    n = 0
    for q, out in mounts:
        tip = q + out * L_['arm']
        if n >= L_['max'] or not it.zone.contains(Point(tip)) or any(np.hypot(*(tip - np.asarray(l['at_enu_m'][:2]))) < 3. for l in it.lights):
            continue
        h = min(L_['mount'], envelope(it, *tip) - .6)
        if h < 2.4:
            continue
        z = zf(it, tip) + h
        fitout.box3(it.visual, 'rail_iron', (q + tip) / 2, out, L_['arm'], .04, z, z + .04)
        it.visual.sweep('rail_iron', [(q[0], q[1], z - .3), (*(q + out * L_['arm'] * .6), z)], [(-.012, -.012), (.012, -.012), (.012, .012), (-.012, .012)])
        fitout.box3(it.visual, 'rail_iron', tip, out, .03, .03, z - .12, z)
        fitout.box3(it.visual, 'rail_iron', tip, out, .22, .22, z - .16, z - .12)
        fitout.box3(it.visual, 'lantern_glow', tip, out, .16, .16, z - .44, z - .16)
        fitout.box3(it.visual, 'rail_iron', tip, out, .18, .18, z - .48, z - .44)
        fitout.box3(it.lod1, 'lantern_glow', tip, out, .16, .16, z - .44, z - .16)
        it.lights.append({'id': f'rule-lamp-{n}', 'kind': 'lamp', 'space': gallery_at(it, tip)['id'], 'at_enu_m': [round(tip[0], 2), round(tip[1], 2), round(z - .3, 2)],
                          'direction': [0, 0, -1], 'intensity': 'low', 'colour_temperature_k': 2700})
        n += 1


# ---------------------------------------------------------------------------------------------------------- build
def build(it):
    """Walks, ponds, beds, planting, staging and urns, benches and lamps; the galleries as spaces."""
    for s in it.space:
        it.features.append({'type': 'Feature', 'geometry': mapping(s['geometry']), 'properties': {
            'feature': 'space', 'id': s['id'], 'level': 0., 'kind': s['kind'], 'gallery': s['theme'], 'floor_m': round(s['floor_m'], 2),
            'ceiling_m': round(s['ceiling_m'], 2), 'source': s['source']}})
    plant_assets(it)
    paths, lines, rings = walks(it)
    pond_list = ponds(it)
    if pond_list:
        Pm = GLASS['pond_m']
        w = Pm['loop']
        holes = unary_union([p['shape'].buffer(Pm['coping'][0] + .3) for p in pond_list])
        loops = unary_union([p['shape'].buffer(Pm['coping'][0] + .3 + w).difference(p['shape'].buffer(Pm['coping'][0] + .3)) for p in pond_list])
        paths = paths.difference(holes).union(loops.intersection(it.zone.buffer(-.15)))
        mids = [LineString(p['shape'].buffer(Pm['coping'][0] + .3 + w / 2).exterior.coords) for p in pond_list]
        cut = unary_union([p['shape'].buffer(Pm['coping'][0] + .3 + w / 2) for p in pond_list])
        lines = [q for l in lines for q in getattr(l.difference(cut), 'geoms', [l.difference(cut)]) if q.geom_type == 'LineString' and q.length > .5] + mids
    it.walk_clear = paths.buffer(-GLASS['walk_clear_m'][1])
    staged = staging(it, {})
    bed_map = beds(it, paths.union(staged) if not staged.is_empty else paths, pond_list)
    surface_walks(it, paths, lines, rings)
    planting(it, bed_map, pond_list)
    benches_and_lamps(it, paths, lines)
    it.walks_area = paths.area
    # The package instances checked again as a whole: no vertex over the glass above it, none through a wall.
    V = instancing.vertices(it)
    ceil = at(it.R, V[:, 0], V[:, 1], 'ceil') if len(V) else np.zeros(0)
    fl = at(it.R, V[:, 0], V[:, 1], 'floor') if len(V) else np.zeros(0)
    low = np.where(np.isfinite(fl), fl, it.z[0.]) + GLASS['walk_clear_m'][0]
    it.instance_fit = {'package_instances': sum(1 for r in it.instances if r.get('library') == 'package'),
                       'instance_vertices_over_glass': int((np.isfinite(ceil) & (V[:, 2] > ceil)).sum()) if len(V) else 0,
                       'instance_vertices_through_walls': int((~shapely.contains_xy(it.inner_outline, V[:, 0], V[:, 1])).sum()) if len(V) else 0,
                       'instance_vertices_over_walks_below_2_2_m': int((shapely.contains_xy(it.walk_clear, V[:, 0], V[:, 1]) & (V[:, 2] < low)).sum()) if len(V) else 0}

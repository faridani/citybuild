"""A hall fitted inside a landmark's shell (host `landmark`, docs/interiors.md): a market or terminal hall whose shell
the game already has, with nothing inside it. The shell's package gives the footprint, the base height, the depth of
its arcade (its glazed shopfronts stand that far inside the facade), its eave and its roof's top; OpenStreetMap gives
the spaces, walls and doors on the ground floor; the rest is rules, read for construction from photographs of such
halls (no pixel enters a package):
- the shell's glass line as the interior's own framed panes, on the shell's bay rhythm;
- a nave on a straight spine, with round arches along its edges carrying a gallery over the shops;
- arched windows behind the gallery's iron balustrade;
- a pitched ceiling on arched steel trusses rising to a glazed lantern through the shell's roof (a roof host_opening);
- a mosaic floor;
- market stalls with open counters, glazed fronts for cafes and restaurants, fitted shops.
Upper floors stay closed."""
import math
import zlib

import numpy as np
import shapely
from shapely.geometry import LineString, MultiLineString, Point, Polygon, box, mapping, shape
from shapely.geometry.polygon import orient
from shapely.ops import unary_union, nearest_points

import fitout
import instancing
from mesh import Mesh, polygons, strip, unit

HALL = {
    'gallery_m': 7.0, 'slab_m': .4, 'gallery_depth_m': 3.0, 'shopfront_m': [.10, 5.80], 'pane_gap_m': .20, 'bay_m': 5.4,
    'entry_m': [1.8, 2.8],
    'wall_top_m': 13.2,                                   # the nave's walls over its floor; the ceiling slopes up from them
    'roof': {'pitch': .16, 'top_less_eave_m': 2.6},       # the host's low hip: this rise from its eave to its top
    'skylight_m': {'width': 5.0, 'curb': [.30, .90, .25], 'pitch_deg': 25., 'bar_pitch': .75, 'roof_clear': .20, 'roof_drop': .70},
    'truss_m': {'spring_below_wall_top': 1.4, 'depth_at_crown': 1.0, 'chord': [.12, .16], 'web': .06, 'max_span': 16.},
    'arcade_m': {'pier': 1.0, 'end': .5, 'spring': 3.9, 'thick': .5, 'rise_max': 2.4, 'min_open': 1.5},
    'windows_m': {'pier': 2.0, 'end': .6, 'sill': .45, 'spring': 3.4, 'thick': .45, 'rise_max': 1.7, 'min_open': 1.2},
    'balustrade_m': {'height': 1.07, 'post_pitch': 1.35, 'baluster_pitch': .15},
    'front_m': {'base': .45, 'door': [1.8, 2.7], 'mullion_pitch': 1.2, 'counter': [.90, .65], 'gap': 1.0, 'header': [.35, .05],
                'top': 3.0, 'crate': [.52, .36, .20]},
    'globe_pitch_m': 10.8, 'globe_m': [8.5, .22],
    'floor_m': {'border': [.55, .30], 'strip': .12, 'medallion': [3.40, 3.25, 2.60, 2.45, 1.25, 1.10, .35]},
    'counter_m': [.9, .6], 'shelf_m': [2.1, .45, 1.25], 'table_m': [2.4, 1.0, .85], 'bistro_m': [.35, .74, 2.2],
}
GLAZED = {'cafe', 'restaurant', 'fast_food', 'ice_cream', 'bar', 'pub'}       # glazed fronts; other shops are stalls
CLOSED = {'toilets'}                                                          # a solid front with a door
# What a crate holds: (material, shape, size in metres): round fruit and vegetables (their diameter), long ones (their
# length), heads (their diameter).
PRODUCE = [('produce_red', 'round', .085), ('produce_orange', 'round', .09), ('produce_yellow', 'round', .075),
           ('produce_green', 'round', .08), ('produce_orange', 'carrot', .19), ('produce_green', 'zucchini', .22),
           ('produce_purple', 'eggplant', .18), ('produce_leaf', 'head', .16), ('produce_green', 'head', .13)]
GOODS = ['goods', 'goods_light', 'goods_dark', 'produce_green', 'goods']


# ---------------------------------------------------------------------------------------------------------- the host
def read_host(root, host):
    """The shell's facts from its package: landmark.json and, when present, source-evidence.json (read only)."""
    import hashlib
    import json
    lm = json.loads((root / 'landmark.json').read_text(encoding='utf-8'))
    ev = json.loads((root / 'source-evidence.json').read_text(encoding='utf-8')) if (root / 'source-evidence.json').exists() else {}
    dims = lm.get('authored_dimensions', {})
    fp = shape(ev.get('footprint') or lm['footprint'])
    res = shape(lm.get('reservation_footprint') or ev['reservation']['footprint'])
    eave = float(dims.get('main_eave_m', 13.5))
    tops = [float(x['main_roof_top_m']) for x in ev.get('dimensions', []) if isinstance(x, dict) and 'main_roof_top_m' in x]
    return {'id': host['id'], 'schema': lm.get('schema'), 'footprint': fp, 'reservation': res, 'base_m': float(ev.get('base_m', lm.get('base_m'))),
            'what': "the host's shell: footprint, base height, arcade depth and bays, eave and roof top (read only)",
            'arcade_m': float(dims.get('arcade_depth_m', .6)), 'bay_m': float(dims.get('typical_arcade_bay_spacing_m', HALL['bay_m'])),
            'eave_m': eave, 'roof_top_m': tops[0] if tops else eave + HALL['roof']['top_less_eave_m'], 'arch_m': float(dims.get('arch_height_m', 5.9)),
            'sha256': {f: hashlib.sha256((root / f).read_bytes()).hexdigest() for f in ('landmark.json', 'source-evidence.json') if (root / f).exists()}}


def prepare(it):
    """Levels, spaces and the interior zone (the footprint less the arcade); only the ground floor is built. The
    largest hall or corridor is the nave; the spine, the ceiling and the roof follow from it."""
    sh = it.shell
    z0 = sh['base_m'] + .035                          # flush with the shell's arcade pavement
    it.z, it.open_levels = {0.: z0}, set()
    it.level_sources = {0.: f"the host's base ({sh['id']}: base_m {sh['base_m']:.2f} m) and its arcade pavement, 0.035 m above it"}
    it.core = sh['footprint'].buffer(-sh['arcade_m'], join_style='mitre')
    zc_low = z0 + HALL['gallery_m'] - HALL['slab_m']
    it.space, upper = [], 0
    for s in it.d['spaces']:
        if not s['levels'] or s['levels'][0] != 0.:
            upper += 1
            continue
        g = shapely.make_valid(s['geometry']).buffer(0).intersection(it.core)
        g = unary_union([p for p in polygons(g) if p.area > 1.])
        if g.is_empty:
            continue
        it.space.append({'id': s['osm'], 'level': 0., 'kind': s['kind'], 'access': s['tags'].get('access'), 'amenity': s['tags'].get('amenity'),
                         'geometry': g, 'floor_m': z0, 'ceiling_m': zc_low})
    if upper:
        it.notes.append(f'{upper} spaces mapped on upper levels are left out: the upper floors stay closed for now')
    halls = [s for s in it.space if s['kind'] in ('corridor', 'hall')]
    nave = max(halls, key=lambda s: s['geometry'].area)
    nave['kind'] = 'nave'
    rest = it.core.difference(unary_union([s['geometry'] for s in it.space]).buffer(.05))
    for k, p in enumerate(p for p in polygons(rest) if p.area > 4.):
        it.space.append({'id': f'rule/hall-{k}', 'level': 0., 'kind': 'hall', 'access': None, 'amenity': None, 'geometry': p, 'floor_m': z0,
                         'ceiling_m': zc_low, 'source': 'rule: the rest of the hall inside the shell'})
    it.nave = nave
    it.floor = {0.: it.core}
    it.mapped_floor, it.spans, it.fills = dict(it.floor), {}, {}
    it.trackbeds, it.tunnel_ends, it.conn, it.holes, it.lifts, it.columns = {}, {}, [], {}, [], {0.: []}
    it.obstacles = {0.: []}
    spine(it)
    nave['ceiling_m'] = it.spine['ridge_m']


def spine(it):
    """The nave's spine: a line fitted through the middles of its corridor's sections (2 to 10 m across), refitted
    without those more than 1.5 m off it (side halls, the crossing); stations every bay from its middle; the tall zone
    (the nave and its galleries) and how far it reaches either side of each station. The ceiling runs flat from the
    walls at 13.2 m and slopes up from the narrowest half-width of the tall zone to the lantern's curb 0.9 m under the
    roof's top, never nearer than 0.35 m under the shell's roof (its hips)."""
    from build import oriented_axes
    sh, nv, bay = it.shell, it.nave['geometry'], it.shell['bay_m']
    c, u, L, W = oriented_axes(nv)
    w = np.array([-u[1], u[0]])
    mids = []
    for s in np.arange(-L / 2, L / 2, 1.):
        p = c + u * s
        cut = LineString([p - w * (W + 5), p + w * (W + 5)]).intersection(nv)
        mids += [np.asarray(q.interpolate(.5, normalized=True).coords[0]) for q in lines(cut) if 2. < q.length < 10.]
    M = np.asarray(mids) if len(mids) >= 2 else np.asarray([c - u, c + u])
    keep = np.ones(len(M), bool)
    for _ in range(3):
        o = M[keep].mean(axis=0)
        uu = np.linalg.svd(M[keep] - o)[2][0]
        uu = uu if uu @ u >= 0 else -uu
        ww = np.array([-uu[1], uu[0]])
        r = (M - o) @ ww
        keep = np.abs(r - np.median(r[keep])) < 1.5
        if keep.sum() < 2:
            keep[:] = True
    o = o + ww * float(np.median(r[keep]))
    s_all = (shapely.get_coordinates(nv) - o) @ uu
    lo, hi = float(s_all.min()), float(s_all.max())
    mid = (lo + hi) / 2
    K = int((hi - lo) / 2 / bay) + 1
    stations = [mid + k * bay for k in range(-K, K + 1) if lo + 1. < mid + k * bay < hi - 1.]
    tall = nv.buffer(HALL['gallery_depth_m'], join_style='mitre').intersection(it.core)
    spans = {}
    for s in stations:
        p = o + uu * s
        for q in lines(LineString([p - ww * 80, p + ww * 80]).intersection(tall)):
            if q.distance(Point(p)) < .01:
                e = sorted(float((np.asarray(x) - o) @ ww) for x in (q.coords[0], q.coords[-1]))
                spans[s] = (e[0], e[1])
    S, T = HALL['skylight_m'], HALL['truss_m']
    hs = S['width'] / 2 + S['curb'][0] / 2
    inner = [min(-a, b) for s, (a, b) in spans.items() if b - a <= T['max_span'] and lo + 8 < s < hi - 8 and a < 0 < b]
    hw = max(hs + 1., (min(inner) if inner else HALL['gallery_depth_m'] + 3.) - .05)
    z0 = it.z[0.]
    zr = sh['base_m'] + sh['roof_top_m']
    zw = z0 + HALL['wall_top_m']
    ztop = max(zr - S['curb'][1], zw + .3)
    edge = sh['footprint'].boundary
    B, eave, top, k = sh['base_m'], sh['eave_m'], sh['roof_top_m'], HALL['roof']['pitch']

    def roof(x, y):
        d = shapely.distance(edge, shapely.points(np.column_stack([np.atleast_1d(x), np.atleast_1d(y)])))
        return B + eave + np.minimum(top - eave, k * d)

    def ceiling(x, y):
        P = np.column_stack([np.atleast_1d(np.asarray(x, float)), np.atleast_1d(np.asarray(y, float))])
        off = np.abs((P - o) @ ww)
        z = zw + (ztop - zw) * np.clip((hw - off) / (hw - hs), 0., 1.)
        return np.minimum(z, roof(P[:, 0], P[:, 1]) - .35)
    ridge = [o + uu * s for s in np.arange(lo, hi, 1.)]
    it.spine = {'o': o, 'u': uu, 'w': ww, 'lo': lo, 'hi': hi, 'stations': stations, 'spans': spans, 'tall': tall, 'hw': hw, 'hs': hs,
                'zr': zr, 'zw': zw, 'ztop': ztop, 'roof': roof, 'ceiling': ceiling,
                'ridge_m': float(ceiling(*np.asarray(ridge).T).max()) if ridge else ztop}


# ---------------------------------------------------------------------------------------------------------- geometry
def lines(g):
    """The line pieces of a geometry, joined where they meet."""
    if g is None or g.is_empty:
        return []
    t = g.geom_type
    if t == 'LineString':
        return [g]
    if t == 'LinearRing':
        return [LineString(g.coords)]
    if t == 'Polygon':
        return lines(g.boundary)
    if t in ('MultiLineString', 'GeometryCollection', 'MultiPolygon'):
        parts = list(g.geoms) if t == 'MultiLineString' else [q for h in g.geoms for q in lines(h)]
        if not parts:
            return []
        merged = shapely.line_merge(MultiLineString(parts)) if len(parts) > 1 else parts[0]
        return [merged] if merged.geom_type == 'LineString' else list(merged.geoms)
    return []


def segments(g, least=.3, tol=.05):
    """Straight pieces of a geometry's lines (simplified to tol): (a, b, length, unit direction)."""
    out = []
    for part in lines(g):
        pts = list(shapely.simplify(part, tol).coords)
        for a, b in zip(pts[:-1], pts[1:]):
            a, b = np.asarray(a, float), np.asarray(b, float)
            L = float(np.hypot(*(b - a)))
            if L >= least:
                out.append((a, b, L, (b - a) / L))
    return out


def bay_spans(it, a, d, L, R):
    """Openings along a wall line: where it runs with the spine, piers on the spine's stations (so arches, trusses and
    windows keep one rhythm); elsewhere evenly, no opening wider than a bay less a pier. Each end keeps R['end'] solid;
    openings narrower than R['min_open'] stay wall."""
    sp = it.spine
    cos = float(d @ sp['u'])
    lo, hi = R['end'], L - R['end']
    if hi - lo < R['min_open']:
        return []
    if abs(cos) > .98:
        s_a = float((a - sp['o']) @ sp['u'])
        xs = sorted(x for x in ((s - s_a) / cos for s in sp['stations']) if lo < x < hi)
    else:
        n = max(1, math.ceil((hi - lo) / it.shell['bay_m']))
        xs = [lo + (hi - lo) * k / n for k in range(1, n)]
    edges = [lo] + [v for x in xs for v in (x - R['pier'] / 2, x + R['pier'] / 2)] + [hi]
    return [(x0, x1) for x0, x1 in zip(edges[0::2], edges[1::2]) if x1 - x0 >= R['min_open']]


def arch(x0, x1, sill, spring, rise_max, n=12):
    """An opening's outline in a wall's (along, up) plane, counter-clockwise: upright sides from the sill to the
    springing under a round head (a semicircle, or a segment of a circle no higher than rise_max)."""
    r, cx = (x1 - x0) / 2, (x0 + x1) / 2
    if r <= rise_max + 1e-6:
        head = [(cx + r * math.cos(t), spring + r * math.sin(t)) for t in np.linspace(0, math.pi, n + 1)]
    else:
        R = (r * r + rise_max * rise_max) / (2 * rise_max)
        zc, t0 = spring + rise_max - R, math.asin(min(1., r / R))
        head = [(cx + R * math.sin(t), zc + R * math.cos(t)) for t in np.linspace(t0, -t0, n + 1)]
    return [(x0, sill), (x1, sill)] + head


def arched_wall(m, mat, a, d, L, t, zb, zt, holes, ends=0.):
    """A wall along a line (from a along d, L long, t thick, centred on it) from zb to zt with openings (outlines in its
    (along, up) plane): both faces, reveals round the openings, its ends and top; no bottom face."""
    w = np.array([-d[1], d[0]])
    face = box(-ends, zb, L + ends, zt)
    if holes:
        face = face.difference(unary_union([Polygon(h) for h in holes]))

    def X(x, z, off):
        return (a[0] + d[0] * x + w[0] * off, a[1] + d[1] * x + w[1] * off, z)
    for p in polygons(face):
        p = orient(p, 1)
        tri = [np.asarray(q.exterior.coords)[:3] for q in shapely.constrained_delaunay_triangles(p).geoms if q.area > 1e-8]
        for side in (-1, 1):
            m.tris(mat, [[X(x, z, side * t / 2) for x, z in q] for q in tri], (w[0] * side, w[1] * side, 0.))
        for ring in [p.exterior] + list(p.interiors):
            cc = np.asarray(ring.coords)
            for (xa, za), (xb, zb_) in zip(cc[:-1], cc[1:]):
                if abs(za - zb) < 1e-6 and abs(zb_ - zb) < 1e-6:
                    continue
                nx, nz = zb_ - za, -(xb - xa)          # away from the wall's material
                m.quad(mat, X(xa, za, -t / 2), X(xb, zb_, -t / 2), X(xb, zb_, t / 2), X(xa, za, t / 2), (d[0] * nx, d[1] * nx, nz))


def plane(a, d, out):
    """Points on a wall line: X(along, up, across), across positive toward `out`."""
    def X(x, z, off=0.):
        return (a[0] + d[0] * x + out[0] * off, a[1] + d[1] * x + out[1] * off, z)
    return X


def bar(m, mat, X, p, q, bw, bd, off=0.):
    """A straight bar in a wall's plane from p to q (along, up), bw wide in the plane and bd deep across it."""
    p, q = np.asarray(p, float), np.asarray(q, float)
    e = q - p
    L = float(np.hypot(*e))
    if L < 1e-6:
        return
    e = e / L
    n = np.array([-e[1], e[0]]) * bw / 2
    c = [p - n, q - n, q + n, p + n]
    m.hexa(mat, [X(*c[k], off - bd / 2) for k in range(4)] + [X(*c[k], off + bd / 2) for k in range(4)])


def fanlight(it, X, x0, x1, spring, rise_max, lod1=True):
    """Glass in an arch's head with a transom at the springing, five spokes and an inner ring of bars (lod0)."""
    head = arch(x0, x1, spring, spring, rise_max, 12)[2:]
    cx = (x0 + x1) / 2
    fan = [[X(cx, spring), X(*head[k]), X(*head[k + 1])] for k in range(len(head) - 1)]
    across = np.subtract(X(0., 0., 1.), X(0., 0., 0.))
    for m in ((it.visual, it.lod1) if lod1 else (it.visual,)):
        m.tris('glass', fan, across)
        m.tris('glass', fan, -across)
    bar(it.visual, 'frame_bronze', X, (x0, spring), (x1, spring), .08, .10)
    inner = [(cx + (x - cx) * .38, spring + (z - spring) * .38) for x, z in head]
    for k in (2, 4, 6, 8, 10):
        bar(it.visual, 'frame_bronze', X, inner[k], head[k], .05, .07)
    for k in range(0, 12, 2):
        bar(it.visual, 'frame_bronze', X, inner[k], inner[k + 2], .05, .07)


def hexa_wall(m, mat, X, x0, x1, zb, za, zb1, t):
    """A wall piece from x0 to x1 (along), zb up to za at x0 and zb1 at x1, t thick (sloped top)."""
    m.hexa(mat, [X(x0, zb, -t / 2), X(x1, zb, -t / 2), X(x1, zb, t / 2), X(x0, zb, t / 2),
                 X(x0, za, -t / 2), X(x1, zb1, -t / 2), X(x1, zb1, t / 2), X(x0, za, t / 2)])


def globe(m, mat, c, r, n=12, k=8):
    """A smooth sphere."""
    th, ph = np.linspace(0, math.pi, k + 1), np.linspace(0, 2 * math.pi, n + 1)
    P = lambda i, j: np.array([c[0] + r * math.sin(th[i]) * math.cos(ph[j]), c[1] + r * math.sin(th[i]) * math.sin(ph[j]), c[2] + r * math.cos(th[i])])
    tris = []
    for i in range(k):
        for j in range(n):
            a, b, cc, d = P(i, j), P(i + 1, j), P(i + 1, j + 1), P(i, j + 1)
            tris += ([(a, b, cc)] if i < k - 1 else [(a, b, d)]) if i == 0 or i == k - 1 else [(a, b, cc), (a, cc, d)]
    c = np.asarray(c, float)
    m.smooth(mat, tris, [[(p - c) / r for p in t] for t in tris])


# ---------------------------------------------------------------------------------------------------------- doors
def entries(it):
    """Doors on the shell's glass line: OSM's doors within 4.5 m of it (those on the facade itself too) moved onto it,
    one per 4 m; each with a host_opening for the game to cut in the shell's glass (0.1 m thick there)."""
    sh, z0 = it.shell, it.z[0.]
    edge = it.core.exterior
    picks = []
    for o in it.d['openings']:
        if o['levels'] and 0. not in o['levels']:
            continue
        p = o['geometry']
        if edge.distance(p) > 4.5 or (it.core.contains(p) and edge.distance(p) > 2.):
            continue
        s = nearest_points(edge, p)[0]
        if any(s.distance(q) < 4. for q, _ in picks):
            continue
        picks.append((s, o['osm']))
    # Where the nave, a hall or a corridor meets the glass line with no mapped door within 6 m: a rule door there.
    for sp in it.space:
        if sp['kind'] == 'room' or sp['id'].startswith('rule/'):
            continue                                    # mapped halls and corridors only, not the unmapped rest
        meet = sp['geometry'].boundary.intersection(edge.buffer(.05))
        for part in getattr(meet, 'geoms', [meet]):
            if part.geom_type != 'LineString' or part.length < 2.:
                continue
            s = part.interpolate(.5, normalized=True)
            if not any(s.distance(q) < 6. for q, _ in picks):
                picks.append((s, f"rule: where {sp['id']} meets the shell's glass line"))
    it.entry_points, out = {0.: []}, []
    W, Hh = HALL['entry_m']
    for s, src in picks:
        d = edge.project(s)
        a, b = edge.interpolate(max(0., d - .5)), edge.interpolate(min(edge.length, d + .5))
        t = unit(a.coords[0], b.coords[0])
        n = np.array([t[1], -t[0]])
        c = np.asarray(s.coords[0])
        if it.core.contains(Point(c + n * .3)):
            n = -n                                      # outward, into the arcade
        ident = src.replace('/', '-') if not src.startswith('rule') else f"rule-door-{len(it.entry_points[0.])}"
        e = {'id': ident, 'kind': 'door', 'level': 0., 'outside': [*(c + n * 1.), sh['base_m'] + .035], 'inside': [*(c - n * 1.), z0],
             'width': W, 'source': src, 'at': c, 'along': t}
        it.entry_points[0.].append(e)
        cut = fitout.rect(c, t, W + .1, .3)
        it.cuts.append({'type': 'Feature', 'geometry': mapping(cut), 'properties': {
            'id': e['id'], 'kind': 'host_opening', 'host_part': 'glass_line', 'sill_m': round(z0, 2), 'top_m': round(z0 + Hh, 2), 'wall_thickness_m': .1,
            'note': "an opening in the shell's shopfront glass line, 3.3 m inside its facade", 'source': src}})
    return it.entry_points[0.]


def glass_line(it, doors):
    """The interior's own glazing on the shell's glass line, bay for bay as the shell places its panes: per footprint
    edge, round(L / 5.4) panes 0.2 m apart, 0.1 to 5.8 m up, bronze frames with three mullions and two transoms, stone
    piers between, a fascia to the shops' ceiling; doors open where the entries are. Collision: the glass and piers."""
    sh, z0 = it.shell, it.z[0.]
    B = sh['base_m']
    lo, hi = B + HALL['shopfront_m'][0], B + HALL['shopfront_m'][1]
    zc = z0 + HALL['gallery_m'] - HALL['slab_m']
    ring = list(orient(sh['footprint'], 1).exterior.coords)
    W, Hh = HALL['entry_m']
    for a, b in zip(ring[:-1], ring[1:]):
        a, b = np.asarray(a, float), np.asarray(b, float)
        L = float(np.hypot(*(b - a)))
        if L < .07:
            continue
        d = (b - a) / L
        n = np.array([d[1], -d[0]])
        ia = a - n * sh['arcade_m']
        line_in = lambda x, off=0.: ia + d * x - n * off
        count = max(1, int(round(L / sh['bay_m']))) if L > 2.6 else 0
        seg = LineString([line_in(0.), line_in(L)])
        if seg.length > .05:
            it.visual.prism('fascia', strip(seg, .12), hi, zc, bottom=True)
            it.lod1.prism('fascia', strip(seg, .12), hi, zc)
        if not count:
            for m in (it.visual, it.lod1, it.coll):
                m.prism('pier', strip(seg, .25), z0, hi)
            it.obstacles[0.].append(strip(seg, .25))
            continue
        w = L / count - HALL['pane_gap_m']
        for k in range(count):
            cx = (k + .5) * L / count
            x0, x1 = cx - w / 2, cx + w / 2
            for px in ((x0 - HALL['pane_gap_m'] / 2) if k == 0 else None, x1 + HALL['pane_gap_m'] / 2):
                if px is None:
                    continue
                pier = fitout.rect(line_in(px), d, HALL['pane_gap_m'], .28)
                for m in (it.visual, it.lod1, it.coll):
                    m.prism('pier', pier, z0, hi)
                it.obstacles[0.].append(pier)
            here = [e for e in doors if abs(np.dot(np.asarray(e['at']) - ia, n)) < .6 and x0 - .2 < np.dot(np.asarray(e['at']) - ia, d) < x1 + .2]
            spans = [(x0, x1)]
            for e in here:
                s = float(np.dot(np.asarray(e['at']) - ia, d))
                s = min(max(s, x0 + W / 2), x1 - W / 2) if x1 - x0 > W else (x0 + x1) / 2
                spans = [p for q in spans for p in ((q[0], min(q[1], s - W / 2)), (max(q[0], s + W / 2), q[1])) if p[1] - p[0] > .05]
                dl, dr = s - W / 2, s + W / 2
                pane(it, line_in, d, dl, dr, z0 + Hh, hi)
                for px in (dl, dr):
                    fitout.box3(it.visual, 'frame_bronze', line_in(px), d, .08, .12, z0, z0 + Hh)
                fitout.box3(it.visual, 'frame_bronze', line_in(s), d, W + .08, .12, z0 + Hh - .05, z0 + Hh + .05)
            for s0, s1 in spans:
                pane(it, line_in, d, s0, s1, lo, hi)
                g = fitout.rect(line_in((s0 + s1) / 2), d, s1 - s0, .1)
                it.coll.prism('glass', g, z0, hi)
                it.obstacles[0.].append(g)


def pane(it, line_in, d, s0, s1, lo, hi):
    """One glazed panel on the inner line between stations s0 and s1, lo to hi: glass and a bronze frame."""
    if s1 - s0 < .05 or hi - lo < .05:
        return
    c = line_in((s0 + s1) / 2)
    for m in (it.visual, it.lod1):
        fitout.box3(m, 'glass', c, d, s1 - s0, .02, lo, hi)
    for x in np.linspace(s0, s1, 3 if s1 - s0 < 2 else 5):
        fitout.box3(it.visual, 'frame_bronze', line_in(x), d, .06, .09, lo, hi)
    for z in (lo, (lo + hi) / 2 if hi - lo > 3.5 else None, hi - .04):
        if z is not None:
            fitout.box3(it.visual, 'frame_bronze', c, d, s1 - s0, .09, z, z + .06)


# ---------------------------------------------------------------------------------------------------------- shop fronts
def style(s):
    """What a space shows the nave: a stall's open counter, a glazed front (cafes, restaurants), a closed front with a
    door, or an open arch (halls and corridors)."""
    if s is None:
        return 'wall'
    if s['kind'] != 'room':
        return 'open'
    return 'glazed' if s.get('amenity') in GLAZED else 'closed' if s.get('amenity') in CLOSED else 'stall'


def infill(it, X, P, d, out, s0, s1, top, kind, door, room):
    """What fills a front between s0 and s1 (along) up to `top`, in its wall's middle plane (X: along, up, across
    toward the shop; P: the plan point). door: None, or where the way in is ('start', 'middle' or 'end').
    - stall: a warm wood counter 0.9 m high and 0.65 m deep on a dark plinth, a 1.0 m gap at the door's end, steel
      posts at its ends, a timber header with a blank board 0.35 m under the top, crates of produce on the counter;
    - glazed: a dark base 0.45 m, glass between bronze mullions to the top, a 1.8 m door (glass over its head);
    - closed: plaster with a 1.0 m door 2.2 m high;
    - wall: plaster."""
    F = HALL['front_m']
    z0 = it.z[0.]
    L = s1 - s0
    if L < .1:
        return
    door_w = {'stall': F['gap'], 'glazed': min(F['door'][0], L - .2), 'closed': 1.0}.get(kind, 0.)
    if door is None or door_w < .8:
        gap = None
    elif door == 'start':
        gap = (s0, s0 + door_w)
    elif door == 'end':
        gap = (s1 - door_w, s1)
    else:
        gap = ((s0 + s1) / 2 - door_w / 2, (s0 + s1) / 2 + door_w / 2)
    parts = [(s0, s1)] if gap is None else [(a, b) for a, b in ((s0, gap[0]), (gap[1], s1)) if b - a > .05]

    def solid(mat, a, b, z_lo, z_hi, depth, off=0., ms=None, coll=True):
        c = np.asarray(P((a + b) / 2, off))
        for m in ms or (it.visual,):
            fitout.box3(m, mat, c, d, b - a, depth, z_lo, z_hi)
        if coll:
            g = fitout.rect(c, d, b - a, depth)
            it.coll.prism(mat, g, z_lo, z_hi)
            if z_lo < z0 + .3:
                it.obstacles[0.].append(g)
    if kind == 'stall':
        H, D = F['counter']
        for a, b in parts:
            solid('shop_base', a + .04, b - .04, z0, z0 + .10, D - .12, D / 2 - .1, ms=(it.props,), coll=False)
            solid('counter_wood', a, b, z0 + .10, z0 + H - .04, D, D / 2 - .1, ms=(it.props,))
            solid('counter_wood_top', a - .03, b + .03, z0 + H - .04, z0 + H, D + .06, D / 2 - .1, ms=(it.props,), coll=False)
            n = min(2, int((b - a - .2) / (F['crate'][0] + .12)))           # up to two crates near the part's middle
            for k in range(n):
                x = (a + b) / 2 + (k - (n - 1) / 2) * (F['crate'][0] + .12)
                crate(it, P(x, D / 2 - .15), d, z0 + H, zlib.crc32(f"{room['id']}{k}{a:.1f}".encode()))
        for x in (s0, s1):
            on_gap = gap is not None and gap[0] - .01 <= x <= gap[1] + .01
            solid('steel_dark', x - .035, x + .035, z0 + (0. if on_gap else H), top - F['header'][0], .07, coll=False)
        hz0, hz1 = top - F['header'][0], top - F['header'][1]
        solid('timber', s0, s1, hz0, hz1, .12, coll=False)
        if s1 - s0 > 1.2:
            c = np.asarray(P((s0 + s1) / 2, -.061))
            fitout.box3(it.visual, 'stall_board', c, d, s1 - s0 - .3, .004, hz0 + .03, hz1 - .03)
    elif kind == 'glazed':
        for a, b in parts:
            solid('shop_base', a, b, z0, z0 + F['base'], .12, coll=False)
            c = np.asarray(P((a + b) / 2))
            for m in (it.visual, it.lod1):
                fitout.box3(m, 'glass', c, d, b - a, .02, z0 + F['base'], top)
            g = fitout.rect(c, d, b - a, .12)
            it.coll.prism('glass', g, z0, top)
            it.obstacles[0.].append(g)
            for x in np.linspace(a, b, max(2, int(math.ceil((b - a) / F['mullion_pitch'])) + 1)):
                fitout.box3(it.visual, 'frame_bronze', P(x), d, .06, .10, z0 + F['base'], top)
            fitout.box3(it.visual, 'frame_bronze', c, d, b - a, .10, z0 + F['base'], z0 + F['base'] + .06)
        if gap:
            dh = min(z0 + F['door'][1], top - .1)
            for x in gap:
                fitout.box3(it.visual, 'frame_bronze', P(x), d, .08, .12, z0, dh)
            fitout.box3(it.visual, 'frame_bronze', P((gap[0] + gap[1]) / 2), d, gap[1] - gap[0] + .08, .12, dh, dh + .08)
            if top - dh > .2:
                for m in (it.visual, it.lod1):
                    fitout.box3(m, 'glass', P((gap[0] + gap[1]) / 2), d, gap[1] - gap[0], .02, dh + .08, top)
    else:
        for a, b in parts:
            solid('wall_plaster', a, b, z0, top, .14, ms=(it.visual, it.lod1))
        if gap:
            dh = min(z0 + 2.2, top)
            if top - dh > .05:
                solid('wall_plaster', gap[0], gap[1], dh, top, .14, ms=(it.visual, it.lod1), coll=False)
            for x in gap:
                fitout.box3(it.visual, 'frame', P(x), d, .06, .18, z0, dh)
    if gap and room is not None:
        it.features.append({'type': 'Feature', 'geometry': mapping(Point(P((gap[0] + gap[1]) / 2))), 'properties': {
            'feature': 'opening', 'kind': 'door' if kind != 'stall' else 'counter_gap', 'level': 0., 'clear_width_m': round(gap[1] - gap[0], 2),
            'clear_height_m': round(min(top, z0 + (2.2 if kind == 'closed' else F['door'][1])) - z0, 2), 'room': room['id'],
            'source': 'rule: a way into each shop through its front on the nave, a hall or a corridor'}})


_G = (1 + 5 ** .5) / 2
ICO_V = np.array([(-1, _G, 0), (1, _G, 0), (-1, -_G, 0), (1, -_G, 0), (0, -1, _G), (0, 1, _G), (0, -1, -_G), (0, 1, -_G),
                  (_G, 0, -1), (_G, 0, 1), (-_G, 0, -1), (-_G, 0, 1)], float)
ICO_V /= np.linalg.norm(ICO_V, axis=1)[:, None]
ICO_F = [(0, 11, 5), (0, 5, 1), (0, 1, 7), (0, 7, 10), (0, 10, 11), (1, 5, 9), (5, 11, 4), (11, 10, 2), (10, 7, 6), (7, 1, 8),
         (3, 9, 4), (3, 4, 2), (3, 2, 6), (3, 6, 8), (3, 8, 9), (4, 9, 5), (2, 4, 11), (6, 2, 10), (8, 6, 7), (9, 8, 1)]


def icosphere(subdiv=1):
    """A unit sphere from an icosahedron, each face split into four `subdiv` times (80 faces at 1)."""
    V, F = [tuple(v) for v in ICO_V], list(ICO_F)
    for _ in range(subdiv):
        mid, out = {}, []

        def m(a, b):
            k = (min(a, b), max(a, b))
            if k not in mid:
                q = np.add(V[a], V[b])
                V.append(tuple(q / np.linalg.norm(q)))
                mid[k] = len(V) - 1
            return mid[k]
        for a, b, c in F:
            ab, bc, ca = m(a, b), m(b, c), m(c, a)
            out += [(a, ab, ca), (b, bc, ab), (c, ca, bc), (ab, bc, ca)]
        F = out
    return np.asarray(V), F


def produce_assets(it):
    """Each kind of produce built twice as a package asset at its own size, resting on its base, drawn to 25 m: round
    fruit an icosphere of 80 triangles, a little flattened and uneven; heads of lettuce and cabbage the same, more
    uneven and squat; carrots, zucchini and eggplant lying along east, 8 sides and 5 bands (64 triangles). lod1 (beyond
    8 m): an icosahedron (20) or 4 sides and 3 bands (16)."""
    it.assets = getattr(it, 'assets', {})
    for mat, shape_, size in PRODUCE:
        for v in range(2):
            aid = f"produce-{mat.replace('produce_', '')}-{shape_}-{v}"
            rng = np.random.default_rng(zlib.crc32(aid.encode()))
            flat = rng.uniform(.86, .95) if shape_ == 'round' else .8
            bump = 1 + (.12 if shape_ == 'head' else .03) * rng.uniform(-1, 1, (42, 1))   # lod1's 12 corners are lod0's first 12
            lods = []
            for subdiv, (n, k) in ((1, (8, 5)), (0, (4, 3))):
                m = Mesh()
                if shape_ in ('round', 'head'):
                    r = size / 2
                    rz = r * flat
                    V, F = icosphere(subdiv)
                    radii = np.array([r, r, rz])
                    P = V * bump[:len(V)] * radii + np.array([0., 0., rz])
                    N = V / radii
                    m.smooth(mat, [[P[a], P[b], P[c]] for a, b, c in F], [[N[a], N[b], N[c]] for a, b, c in F])
                else:
                    Lg = size
                    r = Lg * (.13 if shape_ == 'carrot' else .16 if shape_ == 'zucchini' else .22)
                    prof = {'carrot': lambda th: (r * math.sin(th) ** .6 * (.3 + .7 * th / math.pi), Lg / 2 * math.cos(th)),
                            'zucchini': lambda th: (r * math.sin(th) ** .45, Lg / 2 * math.cos(th)),
                            'eggplant': lambda th: (r * math.sin(th) ** .7 * (.55 + .45 * th / math.pi), Lg / 2 * math.cos(th))}[shape_]
                    M = np.column_stack([[0., 1., 0.], [0., 0., 1.], [1., 0., 0.]])        # the body's axis along east, lying
                    t, nn = item((0., 0., r), M, lambda th: tuple(q * (1 + .04 * v) for q in prof(th)), n, k)
                    m.smooth(mat, t, nn)
                lods.append(m)
            it.assets[aid] = instancing.Asset(aid, 'produce', lods[0], lods[1], 25, 8, f'{shape_} produce, {mat}')


def tumble(rng):
    """A random rotation (3 x 3), uniform over all turns."""
    q, r = np.linalg.qr(rng.normal(size=(3, 3)))
    q = q * np.sign(np.diag(r))
    return q if np.linalg.det(q) > 0 else -q


def round_item(c, radii, M, rng=None, bump=0.):
    """A round piece of produce: an icosahedron (20 triangles) stretched to radii (x, y, z), smooth-shaded, placed at c
    with the local axes M; bump varies each corner's distance (heads of lettuce and cabbage)."""
    s = 1 + bump * rng.uniform(-1, 1, (12, 1)) if bump else np.ones((12, 1))
    loc = ICO_V * s * np.asarray(radii, float)
    world = loc @ M.T + np.asarray(c, float)
    nrm = (ICO_V / np.asarray(radii, float)) @ M.T
    return [[world[a], world[b], world[q]] for a, b, q in ICO_F], [[nrm[a], nrm[b], nrm[q]] for a, b, q in ICO_F]


def item(c, M, radius, n, k, rng=None, bump=0.):
    """One piece of produce: a smooth body of n segments and k bands round its own axis (local z), each ring's
    radius from radius(theta) (theta 0 to pi from one end to the other), placed at c with the local axes M (3 x 3,
    columns x, y, z); bump varies each point's radius (heads of lettuce). Returns triangles and their vertex normals."""
    th, ph = np.linspace(0, math.pi, k + 1), np.linspace(0, 2 * math.pi, n + 1)
    jit = 1 + bump * rng.uniform(-1, 1, (k + 1, n + 1)) if bump else np.ones((k + 1, n + 1))
    jit[:, -1] = jit[:, 0]
    rx, rz = np.array([radius(t)[0] for t in th]), np.array([radius(t)[1] for t in th])
    loc = np.zeros((k + 1, n + 1, 3))
    loc[..., 0] = (rx[:, None] * np.cos(ph)[None, :]) * jit
    loc[..., 1] = (rx[:, None] * np.sin(ph)[None, :]) * jit
    loc[..., 2] = rz[:, None] * np.ones(n + 1)[None, :]
    # Normals from neighbouring points along both directions of the surface.
    dth = np.gradient(loc, axis=0)
    dph = np.gradient(np.concatenate([loc[:, -2:-1], loc, loc[:, 1:2]], axis=1), axis=1)[:, 1:-1]
    nrm = np.cross(dth, dph)
    pole = np.linalg.norm(nrm, axis=2) < 1e-9
    nrm[pole] = loc[pole] - np.array([0., 0., 0.])
    nrm[0, :] = [0., 0., 1.]
    nrm[-1, :] = [0., 0., -1.]
    world = loc @ M.T + np.asarray(c, float)
    wn = nrm @ M.T
    tris, nrms = [], []
    for i in range(k):
        for j in range(n):
            a, b, cc, dd = (i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1)
            faces = [(a, b, cc)] if i == 0 else [(a, b, dd)] if i == k - 1 else [(a, b, cc), (a, cc, dd)]
            for f in faces:
                tris.append([world[q] for q in f]); nrms.append([wn[q] for q in f])
    return tris, nrms


def crate(it, p, d, z, seed):
    """A wooden produce crate (0.52 by 0.36 m, 0.2 m high) on a counter: its sides and a rim 2 cm thick, filled to
    5 cm under the rim and heaped with single pieces of one kind of produce, each a package instance of its own size,
    place, turn and shade: round fruit in a layer and part of a second, or heads of lettuce or cabbage, or carrots,
    zucchini or eggplant laid in two rows (produce_assets)."""
    L, W, H = HALL['front_m']['crate']
    w = np.array([-d[1], d[0]])
    p = np.asarray(p, float)
    outer = fitout.rect(p, d, L, W)
    it.props.sides('crate', outer, z, z + H)
    it.props.horizontal('crate', outer.difference(fitout.rect(p, d, L - .04, W - .04)), z + H, True)
    rng = np.random.default_rng(seed)
    mat, shape_, size = PRODUCE[int(rng.integers(len(PRODUCE)))]
    Li, Wi = L - .04, W - .04
    zf = z + H - .05
    it.props.horizontal(mat, fitout.rect(p, d, Li, Wi), zf, True)
    heading = math.degrees(math.atan2(d[1], d[0]))

    def put(a, b, zbase, yaw, scale, kind):
        aid = f"produce-{mat.replace('produce_', '')}-{kind}-{int(rng.integers(2))}"
        deep = rng.random() < .35                                          # a deeper shade, as produce varies
        it.instances.append(instancing.row(it.assets[aid], (*(p + d * a + w * b), zbase), yaw, scale,
                                           instancing.tint(rng, (.7, .8) if deep else (.92, 1.08), .05)))
    if shape_ in ('round', 'head'):
        r = size / 2
        cols, rows = max(2, int(Li / size)), max(1, int(Wi / size))
        sx, sy = Li / cols, Wi / rows
        spots = [(-Li / 2 + (i + .5) * sx, -Wi / 2 + (j + .5) * sy, 0) for i in range(cols) for j in range(rows)]
        spots += [(-Li / 2 + (i + 1) * sx, -Wi / 2 + (j + 1) * sy, 1) for i in range(cols - 1) for j in range(rows - 1) if rng.random() < .45]
        for a, b, layer in spots:
            s = rng.uniform(.88, 1.12)
            a, b = a + rng.uniform(-.12, .12) * r * s, b + rng.uniform(-.12, .12) * r * s
            put(a, b, zf - .2 * r * s + layer * r * s * (1.2 if shape_ == 'round' else 1.), rng.uniform(0, 360), s, shape_)
    else:
        Lg = size
        r = Lg * (.13 if shape_ == 'carrot' else .16 if shape_ == 'zucchini' else .22)
        across, along = max(2, int(Wi / (2.2 * r))), max(1, int(Li / (Lg * 1.02)))
        for layer in (0, 1):
            for i in range(along):
                for j in range(across - layer):
                    a = -Li / 2 + (i + .5) * Li / along + rng.uniform(-.04, .04)
                    b = -Wi / 2 + (j + .5 + layer * .5) * Wi / across
                    t0 = rng.uniform(-.18, .18) + (math.pi if rng.random() < .5 else 0.)
                    s = rng.uniform(.9, 1.1)
                    put(a, b, zf - .1 * r * s + layer * r * 1.5, heading + math.degrees(t0), s, shape_)


def fronts(it):
    """Shop fronts: the arcade on the nave; elsewhere (a shop on a hall or a corridor) the same fronts to 3.0 m under
    a fascia to the ceiling with a blank board; plaster partitions between shops."""
    z0 = it.z[0.]
    zl = z0 + HALL['gallery_m'] - HALL['slab_m']
    F = HALL['front_m']
    rooms = [s for s in it.space if s['kind'] == 'room']
    for r in rooms:
        for o in it.space:
            if o is r or o is it.nave:
                continue
            shared = r['geometry'].boundary.intersection(o['geometry'].buffer(.3))
            for part in lines(shared):
                if part.length < .5:
                    continue
                if o['kind'] == 'room':
                    if r['id'] < o['id']:                     # once per pair
                        band = strip(shapely.simplify(part, .05), .12)
                        for m in (it.visual, it.lod1, it.coll):
                            m.prism('wall_plaster', band, z0, zl)
                        it.obstacles[0.].append(band)
                    continue
                for a, b, L, d in segments(part, .5):
                    w = np.array([-d[1], d[0]])
                    out = w if r['geometry'].distance(Point(a + d * L / 2 + w * .4)) < r['geometry'].distance(Point(a + d * L / 2 - w * .4)) else -w
                    X, P = plane(a, d, out), (lambda x, off=0., a=a, d=d, out=out: a + d * x + out * off)
                    kind = style(r)
                    infill(it, X, P, d, out, 0., L, z0 + F['top'], kind, 'middle' if L >= 1.6 else None, r)
                    for m in (it.visual, it.lod1, it.coll):
                        fitout.box3(m, 'shop_fascia', P(L / 2), d, L, .16, z0 + F['top'], zl)
                    bw = min(6., .7 * L)
                    if bw > .8:
                        fitout.box3(it.visual, 'frame', P(L / 2, -.1), d, bw, .05, z0 + 3.15, z0 + 3.75)
                        fitout.box3(it.visual, 'sign_blank', P(L / 2, -.126), d, bw - .06, .002, z0 + 3.18, z0 + 3.72)
    arcade(it)


def arcade(it):
    """The ground floor's round arches along the nave's edge: piers 1 m wide on the spine's stations, arches springing
    at 3.9 m in a wall 0.5 m thick up to the gallery's slab. In each arch what the space behind it calls for (stalls,
    glazed fronts, closed fronts; nothing for halls and corridors) under a glazed fanlight; each shop's way in through
    its widest arch."""
    R, F = HALL['arcade_m'], HALL['front_m']
    z0 = it.z[0.]
    zl = z0 + HALL['gallery_m'] - HALL['slab_m']
    spring = z0 + R['spring']
    nv = it.nave['geometry']
    others = [s for s in it.space if s is not it.nave]
    edge = nv.boundary.difference(it.core.exterior.buffer(.3))
    jobs = []
    for a, b, L, d in segments(edge, .3, .2):
        w = np.array([-d[1], d[0]])
        out = -w if nv.buffer(-.01).contains(Point(a + d * L / 2 + w * .3)) else w      # away from the nave
        ops = bay_spans(it, a, d, L, R)
        for m, n in ((it.visual, 12), (it.lod1, 4)):
            arched_wall(m, 'arcade', a, d, L, R['thick'], z0, zl, [arch(x0, x1, z0 - .01, spring, R['rise_max'], n) for x0, x1 in ops], ends=R['thick'] / 2)
        edges = [-R['thick'] / 2] + [v for x0, x1 in ops for v in (x0, x1)] + [L + R['thick'] / 2]
        for p0, p1 in zip(edges[0::2], edges[1::2]):
            if p1 - p0 > .05:
                g = fitout.rect(a + d * (p0 + p1) / 2, d, p1 - p0, R['thick'])
                it.coll.prism('arcade', g, z0, zl)
                it.obstacles[0.].append(g)
                fitout.box3(it.visual, 'shop_base', a + d * (p0 + p1) / 2, d, p1 - p0 + .06, R['thick'] + .06, z0, z0 + .40)
                fitout.box3(it.visual, 'cornice', a + d * (p0 + p1) / 2, d, p1 - p0 + .10, R['thick'] + .10, spring - .16, spring)
        for x0, x1 in ops:
            it.coll.prism('arcade', fitout.rect(a + d * (x0 + x1) / 2, d, x1 - x0, R['thick']), spring, zl)
            xs = np.arange(x0 + .05, x1, .1)
            pts = np.asarray([a + d * x + out * .7 for x in xs])
            who = [None] * len(xs)
            for s in others:
                hit = shapely.contains_xy(s['geometry'], pts[:, 0], pts[:, 1])
                for k in np.nonzero(hit)[0]:
                    who[k] = who[k] or s
            subs = []
            for x, s in zip(xs, who):
                if subs and subs[-1][2] is s:
                    subs[-1][1] = x + .05
                else:
                    subs.append([x - .05, x + .05, s])
            subs[0][0], subs[-1][1] = x0, x1
            jobs.append((a, d, out, x0, x1, subs))
    best = {}
    for k, (a, d, out, x0, x1, subs) in enumerate(jobs):
        for j, (s0, s1, s) in enumerate(subs):
            if s is not None and s['kind'] == 'room' and s1 - s0 > best.get(s['id'], (0., None))[0]:
                best[s['id']] = (s1 - s0, (k, j))
    it.arcade_doors = {sid: v for sid, v in best.items()}
    for k, (a, d, out, x0, x1, subs) in enumerate(jobs):
        X, P = plane(a, d, out), (lambda x, off=0., a=a, d=d, out=out: a + d * x + out * off)
        if any(style(s) != 'open' for _, _, s in subs):
            fanlight(it, X, x0, x1, spring, R['rise_max'])
        for j, (s0, s1, s) in enumerate(subs):
            kind = style(s)
            if kind == 'open':
                continue
            door = None
            if s is not None and best.get(s['id'], (0., None))[1] == (k, j):
                c = np.asarray(s['geometry'].centroid.coords[0])
                door = 'middle' if kind != 'stall' else ('start' if np.linalg.norm(P(s0) - c) < np.linalg.norm(P(s1) - c) else 'end')
            infill(it, X, P, d, out, s0, s1, spring, kind, door, s)


# ---------------------------------------------------------------------------------------------------------- the nave
def nave(it):
    """The nave above the arcade: the gallery's floor, its slab edge and an iron balustrade; arched windows in the walls
    behind it; walls over the glass line at the nave's ends; the pitched ceiling with its purlins, the trusses, the
    lantern and the globe pendants."""
    sp, z0 = it.spine, it.z[0.]
    zg = z0 + HALL['gallery_m']
    zl = zg - HALL['slab_m']
    nv, tall = it.nave['geometry'], sp['tall']
    gallery = tall.difference(nv)
    for m in (it.visual, it.lod1):
        m.horizontal('gallery_floor', gallery, zg, True)
    edge = nv.boundary.difference(it.core.exterior.buffer(.3))
    for a, b, L, d in segments(edge, .3, .2):
        seg = LineString([a - d * .3, b + d * .3])
        for m in (it.visual, it.lod1):
            m.prism('cornice', strip(seg, .62), zl, zg + .05)
        balustrade(it, a, b, zg + .05)
    back = tall.boundary.difference(it.core.exterior.buffer(.3)).difference(nv.buffer(.2))
    for a, b, L, d in segments(back, .5, .2):
        windows(it, a, d, L)
    ends = tall.boundary.intersection(it.core.exterior.buffer(.05))
    for a, b, L, d in segments(ends, .5):
        w = np.array([-d[1], d[0]])
        X = plane(a, d, w)
        n = max(1, int(math.ceil(L)))
        xs = np.linspace(-.12, L + .12, n + 1)
        zt = sp['ceiling'](*np.asarray([a + d * x for x in xs]).T) + .05
        for m in (it.visual, it.lod1):
            for k in range(n):
                hexa_wall(m, 'hall_plaster', X, xs[k], xs[k + 1], zl, zt[k], zt[k + 1], .25)
    runs = lantern(it)
    ceiling(it, runs)
    trusses(it)


def balustrade(it, a, b, z):
    """An iron balustrade 1.07 m high from a to b: square posts every 1.35 m, top and bottom rails, a timber cap and
    square balusters every 0.15 m (lod0); its rail and posts in lod1; a solid panel in collision."""
    Bm = HALL['balustrade_m']
    h = Bm['height']
    a, b = np.asarray(a, float), np.asarray(b, float)
    L = float(np.hypot(*(b - a)))
    if L < .2:
        return
    u = unit(a, b)
    mid = (a + b) / 2
    n = max(1, int(math.ceil(L / Bm['post_pitch'])))
    for k in range(n + 1):
        p = a + (b - a) * k / n
        fitout.box3(it.visual, 'balustrade', p, u, .06, .06, z, z + h - .05)
        if k % 2 == 0:
            fitout.box3(it.lod1, 'balustrade', p, u, .06, .06, z, z + h - .05)
    fitout.box3(it.visual, 'balustrade', mid, u, L, .045, z + h - .10, z + h - .05)
    fitout.box3(it.visual, 'timber', mid, u, L + .04, .09, z + h - .05, z + h)
    fitout.box3(it.visual, 'balustrade', mid, u, L, .035, z + .08, z + .12)
    fitout.box3(it.lod1, 'balustrade', mid, u, L, .05, z + h - .10, z + h)
    posts = [L * k / n for k in range(n + 1)]
    for x in np.arange(Bm['baluster_pitch'] / 2, L, Bm['baluster_pitch']):
        if min(abs(x - q) for q in posts) > .06:
            it.visual.sides('balustrade', fitout.rect(a + u * x, u, .018, .018), z + .12, z + h - .10)
    it.coll.prism('balustrade', strip(LineString([a, b]), .05), z, z + h)


def windows(it, a, d, L):
    """The gallery's back wall: plaster 0.45 m thick from the gallery floor to the ceiling, with tall round-headed
    windows between piers 2 m wide on the spine's stations (sills 0.45 m up, springing 3.4 m up): bronze frames, a
    mullion and glazing bars, a fanlight, a stone sill; a dark room 0.8 m behind (the upper floors stay closed); a
    cornice under the ceiling."""
    sp, z0 = it.spine, it.z[0.]
    R = HALL['windows_m']
    zg = z0 + HALL['gallery_m']
    w = np.array([-d[1], d[0]])
    into = w if sp['tall'].buffer(-.05).contains(Point(a + d * L / 2 + w * .5)) else -w       # toward the nave
    zt = float(max(sp['zw'], *sp['ceiling'](*np.asarray([a, a + d * L]).T))) + .05
    ops = bay_spans(it, a, d, L, R)
    sill, spring = zg + R['sill'], zg + R['spring']
    for m, n in ((it.visual, 12), (it.lod1, 4)):
        arched_wall(m, 'hall_plaster', a, d, L, R['thick'], zg, zt, [arch(x0, x1, sill, spring, R['rise_max'], n) for x0, x1 in ops], ends=R['thick'] / 2)
    X = plane(a, d, -into)                                 # across: positive away from the nave
    P = lambda x, off=0.: a + d * x - into * off
    for x0, x1 in ops:
        c = P((x0 + x1) / 2)
        for m in (it.visual, it.lod1):
            fitout.box3(m, 'glass', c, d, x1 - x0, .02, sill, spring)
        fanlight(it, X, x0, x1, spring, R['rise_max'])
        for x in (x0 + .04, (x0 + x1) / 2, x1 - .04):
            bar(it.visual, 'frame_bronze', X, (x, sill), (x, spring), .07, .09)
        for zz in (sill + .04, sill + (spring - sill) / 3, sill + 2 * (spring - sill) / 3):
            bar(it.visual, 'frame_bronze', X, (x0, zz), (x1, zz), .05, .08)
        fitout.box3(it.visual, 'cornice', P((x0 + x1) / 2, -R['thick'] / 2 - .02), d, x1 - x0 + .3, .14, sill - .1, sill)
        top = spring + min((x1 - x0) / 2, R['rise_max']) + .1
        it.visual.quad('window_dark', X(x0 - .2, sill - .1, .8), X(x1 + .2, sill - .1, .8), X(x1 + .2, top, .8), X(x0 - .2, top, .8), (*into, 0.))
    c0 = P(L / 2, -R['thick'] / 2 - .05)
    fitout.box3(it.visual, 'cornice', c0, d, L + R['thick'], .12, sp['zw'] - .40, sp['zw'] - .10)


def lantern(it):
    """The skylight: a glazed lantern down the spine, 5 m wide through a roof host_opening, where the shell's roof over
    it is no more than 0.7 m under its top (kept 0.2 m clear of that line): a curb 0.3 m wide straddling the cut's
    edge, from the ceiling's top (0.9 m under the roof's top) to 0.25 m over the roof's highest point there; glass
    pitched at 25 degrees to a ridge with hipped ends, glazing bars every 0.75 m, hips, a ridge and a purlin each
    side; a light anchor down each run (night). Returns the runs (along the spine)."""
    sp, sh = it.spine, it.shell
    S = HALL['skylight_m']
    W, (cw, below, above) = S['width'], S['curb']
    o, u, w = sp['o'], sp['u'], sp['w']
    reach_ = (sh['roof_top_m'] - sh['eave_m'] - S['roof_drop']) / HALL['roof']['pitch']
    allowed = sp['tall'].buffer(-1.).intersection(sh['footprint'].buffer(-(reach_ + S['roof_clear'] + cw / 2)))
    step = .25
    runs = []
    for s in np.arange(sp['lo'], sp['hi'], step):
        if allowed.contains(fitout.rect(o + u * (s + step / 2), u, step, W + cw)):
            if runs and abs(runs[-1][1] - s) < 1e-6:
                runs[-1][1] = s + step
            else:
                runs.append([s, s + step])
    runs = [(a, b) for a, b in runs if b - a >= 6.]
    for k, (sa, sb) in enumerate(runs):
        c = o + u * (sa + sb) / 2
        Ln = sb - sa
        hole = fitout.rect(c, u, Ln, W)
        outer = fitout.rect(c, u, Ln + cw, W + cw)
        curb = outer.difference(fitout.rect(c, u, Ln - cw, W - cw))
        ring_ = outer.exterior
        pts = np.asarray([ring_.interpolate(x).coords[0] for x in np.arange(0., ring_.length, .5)])
        rz = sp['roof'](pts[:, 0], pts[:, 1])
        zb = float(min(sp['ztop'], sp['ceiling'](pts[:, 0], pts[:, 1]).min())) - .02
        zt = float(rz.max()) + above
        for m in (it.visual, it.lod1, it.coll):
            m.prism('steel_dark', curb, zb, zt)
        hw, hl = W / 2 - cw / 2, Ln / 2 - cw / 2
        rise = hw * math.tan(math.radians(S['pitch_deg']))
        zridge = zt + rise
        r0, r1 = -hl + hw, hl - hw
        if r1 < r0:
            r0 = r1 = 0.
        Q = lambda s, off, z: (*(c + u * s + w * off), z)
        faces = [[Q(-hl, -hw, zt), Q(hl, -hw, zt), Q(r1, 0, zridge), Q(r0, 0, zridge)], [Q(hl, hw, zt), Q(-hl, hw, zt), Q(r0, 0, zridge), Q(r1, 0, zridge)],
                 [Q(-hl, hw, zt), Q(-hl, -hw, zt), Q(r0, 0, zridge)], [Q(hl, -hw, zt), Q(hl, hw, zt), Q(r1, 0, zridge)]]
        mid = np.array([*c, zt - 1.])
        for f in faces:
            F = np.asarray(f)
            nrm = F.mean(axis=0) - mid
            tris = [[f[0], f[1], f[2]]] + ([[f[0], f[2], f[3]]] if len(f) == 4 else [])
            for m in (it.visual, it.lod1):
                m.tris('skylight_glass', tris, nrm)
            it.coll.tris('skylight_glass', tris, nrm)
            it.coll.tris('skylight_glass', tris, -nrm)
        prof = [(-.02, -.075), (.02, -.075), (.02, -.012), (-.02, -.012)]
        V = it.visual
        for s in np.arange(-hl + S['bar_pitch'], hl - .1, S['bar_pitch']):
            for side in (-1, 1):
                if r0 <= s <= r1:
                    top = Q(s, 0, zridge)
                else:
                    e = (abs(s) - r1) / max(hl - r1, 1e-6)
                    top = Q(s, side * hw * e, zt + rise * (1 - e))
                V.sweep('steel_dark', [Q(s, side * hw, zt), top], prof, caps=False)
        for off in np.arange(-hw + S['bar_pitch'], hw - .1, S['bar_pitch']):
            e = abs(off) / hw
            for end in (-1, 1):
                sh_ = (r1 + (hl - r1) * e) * end if end > 0 else (r0 - (hl + r0) * e)
                V.sweep('steel_dark', [Q(end * hl, off, zt), Q(sh_, off, zt + rise * (1 - e))], prof, caps=False)
        V.sweep('steel_dark', [Q(r0 - .05, 0, zridge), Q(r1 + .05, 0, zridge)], [(-.04, -.10), (.04, -.10), (.04, .02), (-.04, .02)])
        for sx in (-1, 1):
            for sy in (-1, 1):
                V.sweep('steel_dark', [Q(sx * hl, sy * hw, zt), Q(r1 if sx > 0 else r0, 0, zridge)], prof, caps=False)
            pe = hl - (hl - r1) * .5
            V.sweep('steel_dark', [Q(-pe, sx * hw * .5, zt + rise * .5), Q(pe, sx * hw * .5, zt + rise * .5)], prof, caps=False)
        it.cuts.append({'type': 'Feature', 'geometry': mapping(hole), 'properties': {
            'id': f"{it.nave['id'].replace('/', '-')}-skylight-{k}", 'kind': 'host_opening', 'host_part': 'roof',
            'roof_m': [round(float(rz.min()), 2), round(float(rz.max()), 2)], 'frame_m': cw, 'curb_m': [round(zb, 2), round(zt, 2)], 'ridge_m': round(zridge, 2),
            'note': (f"the lantern's opening in the shell's roof, which is {float(rz.min()):.2f} to {float(rz.max()):.2f} m over the datum here "
                     f"(its top, {sh['roof_top_m']:.1f} m over its base, and its hip): cut the roof inside this polygon; the interior's curb covers "
                     f"the cut's edge {cw / 2:.2f} m either side, from {zb:.2f} to {zt:.2f} m"),
            'source': "rule: a glazed lantern down the nave's spine where the shell's roof is at its top"}})
        a, b = c - u * (Ln / 2 - 1.), c + u * (Ln / 2 - 1.)
        it.lights.append({'id': f"{it.nave['id']}-skylight-{k}", 'kind': 'skylight', 'space': it.nave['id'],
                          'from_enu_m': [round(a[0], 2), round(a[1], 2), round(zb - .1, 2)], 'to_enu_m': [round(b[0], 2), round(b[1], 2), round(zb - .1, 2)],
                          'direction': [0, 0, -1], 'intensity': 'high', 'colour_temperature_k': 5600})
    it.lanterns = runs
    return runs


def ceiling(it, runs):
    """The nave's ceiling over the tall zone, less the lanterns' curbs: flat at the walls' top, sloping up from the
    tall zone's narrowest half-width to the curbs; triangulated on a grid along the spine (1.35 m by 0.5 m on the
    slopes) so its heights follow the slopes and the shell's hip; purlins every 0.9 m up each slope (lod0)."""
    sp = it.spine
    o, u, w = sp['o'], sp['u'], sp['w']
    S = HALL['skylight_m']
    cw = S['curb'][0]
    region = sp['tall'].difference(unary_union([fitout.rect(o + u * (a + b) / 2, u, b - a + cw, S['width'] + cw) for a, b in runs])) if runs else sp['tall']
    hw, hs = sp['hw'], sp['hs']
    ns = max(2, int(math.ceil((hw - hs) / .5)))
    slope = list(np.linspace(hs, hw, ns + 1))
    rows = [(-200., -hw, False)] + [(-b, -a, True) for a, b in zip(slope[:-1], slope[1:])][::-1] + [(-hs, hs, True)] + \
        [(a, b, True) for a, b in zip(slope[:-1], slope[1:])] + [(hw, 200., False)]
    lo, hi = sp['lo'] - 5., sp['hi'] + 5.
    cells = []
    for r0, r1, fine in rows:
        ss = np.arange(lo, hi + 1.35, 1.35) if fine else np.array([lo, hi])
        for s0, s1 in zip(ss[:-1], ss[1:]):
            cells.append(Polygon([o + u * s0 + w * r0, o + u * s1 + w * r0, o + u * s1 + w * r1, o + u * s0 + w * r1]))
    tris = []
    for cell in cells:
        for p in polygons(cell.intersection(region)):
            for q in shapely.constrained_delaunay_triangles(p).geoms:
                if q.area > 1e-6:
                    tris.append(np.asarray(q.exterior.coords)[:3])
    if tris:
        T = np.asarray(tris)
        Z = sp['ceiling'](T[:, :, 0].ravel(), T[:, :, 1].ravel()).reshape(-1, 3, 1)
        T = np.concatenate([T, Z], axis=2)
        for m in (it.visual, it.lod1, it.coll):
            m.tris('hall_ceiling', T, (0, 0, -1))
    prof = [(-.05, -.09), (.05, -.09), (.05, 0.), (-.05, 0.)]
    for off in np.arange(hs + .45, hw - .1, .9):
        for side in (-1, 1):
            line = LineString([o + u * lo + w * side * off, o + u * hi + w * side * off]).intersection(region.buffer(-.15))
            for part in lines(line):
                L = part.length
                xs = np.linspace(0, L, max(2, int(L / 2.7) + 1))
                pts = np.asarray([part.interpolate(x).coords[0] for x in xs])
                z = sp['ceiling'](pts[:, 0], pts[:, 1])
                it.visual.sweep('steel_dark', [(*p, zz) for p, zz in zip(pts, z)], prof, caps=False)


def trusses(it):
    """A steel truss across the nave at each station where the tall zone is at most 16 m across: a top chord under
    the ceiling, an arched bottom chord springing 1.4 m under the walls' top at each side and 1.0 m under the top chord
    at the middle, posts and diagonals between, a bracket at each springing; globe pendants from every other truss."""
    sp, z0 = it.spine, it.z[0.]
    T = HALL['truss_m']
    o, u, w = sp['o'], sp['u'], sp['w']
    cw_, cd = T['chord']
    chord = [(-cw_ / 2, -cd / 2), (cw_ / 2, -cd / 2), (cw_ / 2, cd / 2), (-cw_ / 2, cd / 2)]
    web = [(-T['web'] / 2, -T['web'] / 2), (T['web'] / 2, -T['web'] / 2), (T['web'] / 2, T['web'] / 2), (-T['web'] / 2, T['web'] / 2)]
    zs = sp['zw'] - T['spring_below_wall_top']
    count = 0
    for s in sp['stations']:
        if s not in sp['spans']:
            continue
        A, B = sp['spans'][s]
        if not (B - A <= T['max_span'] and A < 0 < B):
            continue
        A, B = A + .3, B - .3
        p = o + u * s
        Q = lambda off, z: (*(p + w * off), z)
        offs = np.linspace(A, B, max(8, int((B - A) / .9)) + 1)
        ztop = sp['ceiling'](*np.asarray([p + w * x for x in offs]).T) - .1
        half, mid = (B - A) / 2, (A + B) / 2
        crown = float(sp['ceiling'](*(p + w * mid))[0]) - .1 - T['depth_at_crown']
        # The bottom chord: a circular arc through both springings and the crown.
        rise = crown - zs
        if rise <= .2:
            continue
        R = (half * half + rise * rise) / (2 * rise)
        zcen = crown - R
        zbot = np.array([zcen + math.sqrt(max(R * R - (x - mid) ** 2, 0.)) for x in offs])
        it.visual.sweep('steel_dark', [Q(x, z) for x, z in zip(offs, ztop)], chord, caps=True)
        it.visual.sweep('steel_dark', [Q(x, z) for x, z in zip(offs, zbot)], chord, caps=True)
        for k in range(1, len(offs) - 1):
            fitout.box3(it.visual, 'steel_dark', p + w * offs[k], w, T['web'], T['web'], zbot[k], ztop[k])
        for k in range(len(offs) - 1):
            a, b = (k, k + 1) if k % 2 == 0 else (k + 1, k)
            it.visual.sweep('steel_dark', [Q(offs[a], zbot[a]), Q(offs[b], ztop[b])], web, caps=False)
        for x in (offs[0], offs[-1]):
            fitout.box3(it.visual, 'steel_dark', p + w * x, w, .35, .3, zs - .45, zs + .05)
        for m in (it.lod1,):
            m.sweep('steel_dark', [Q(x, z) for x, z in zip(offs[::2], zbot[::2])], chord, caps=False)
        if count % 2 == 0:
            zp = z0 + HALL['globe_m'][0]
            q = p + w * mid
            fitout.box3(it.visual, 'steel', q, u, .02, .02, zp + HALL['globe_m'][1] + .08, crown)
            it.visual.cylinder('frame_bronze', q, .075, zp + HALL['globe_m'][1] - .03, zp + HALL['globe_m'][1] + .08, 12, top=True, bottom=True)
            globe(it.visual, 'diffuser', (*q, zp), HALL['globe_m'][1])
            it.lights.append({'id': f"{it.nave['id']}-globe{count // 2}", 'kind': 'pendant', 'space': it.nave['id'], 'at_enu_m': [round(q[0], 2), round(q[1], 2), round(zp, 2)],
                              'direction': [0, 0, -1], 'intensity': 'high', 'colour_temperature_k': 3000})
        count += 1
    it.truss_count = count


# ---------------------------------------------------------------------------------------------------------- floors
def nave_floor(it, m, z):
    """The nave's mosaic floor (lod0): a light terrazzo field with a dark border band 0.3 m wide 0.55 m in from its
    edge, a brass strip across it at every station, and at the crossing (the longest run of the spine where the nave
    is 4 m or more wider than its median) a medallion in the run's middle, as large as fits up to 3.4 m across its
    radius: dark and brass rings, a sixteen-point star in terracotta and dark, a dark centre with a brass disc."""
    sp = it.spine
    F = HALL['floor_m']
    nv = it.nave['geometry']
    o, u, w = sp['o'], sp['u'], sp['w']
    inner = nv.buffer(-F['border'][0], join_style='mitre')
    field = inner.buffer(-F['border'][1], join_style='mitre')
    parts = {'floor_border': [inner.difference(field)], 'floor_inlay': [], 'floor_accent': [], 'floor_light': []}
    ss = np.arange(sp['lo'], sp['hi'], .5)
    width = []
    for s in ss:
        p = o + u * s
        q = [x for x in lines(LineString([p - w * 80, p + w * 80]).intersection(nv)) if x.distance(Point(p)) < .01]
        width.append(q[0].length if q else 0.)
    width = np.asarray(width)
    med, r = None, F['medallion']
    if (width > 0).any():
        wide = width > np.median(width[width > 0]) + 4.
        runs, start = [], None
        for k, f in enumerate(list(wide) + [False]):
            if f and start is None:
                start = k
            elif not f and start is not None:
                runs.append((start, k - 1))
                start = None
        if runs:
            k0, k1 = max(runs, key=lambda t: t[1] - t[0])
            cc = Point(o + u * (ss[k0] + ss[k1]) / 2)
            scale = min(1., (nv.boundary.distance(cc) - .4) / r[0])
            if scale >= .5:
                med, r = cc, [x * scale for x in r]
    for s in sp['stations']:
        p = o + u * s
        g = strip(LineString([p - w * 200, p + w * 200]), F['strip']).intersection(field)
        if med is not None:
            g = g.difference(med.buffer(r[0] + .3, 48))
        parts['floor_inlay'].append(g)
    it.medallion = None if med is None else {'at': [round(med.x, 2), round(med.y, 2)], 'radius_m': round(r[0], 2)}
    if med is not None:
        ring = lambda a, b: med.buffer(a, 64).difference(med.buffer(b, 64))
        parts['floor_border'] += [ring(r[0], r[1]), med.buffer(r[5], 48).difference(med.buffer(r[6], 32))]
        parts['floor_light'] += [ring(r[1], r[2])]
        parts['floor_inlay'] += [ring(r[2], r[3]), med.buffer(r[6], 32)]
        star_dark, star_red = [], []
        cx, cy = med.x, med.y
        for k in range(16):
            t0, t1, t2 = (k - .5) * math.pi / 8, k * math.pi / 8, (k + .5) * math.pi / 8
            tri = Polygon([(cx + r[4] * math.cos(t0), cy + r[4] * math.sin(t0)), (cx + r[3] * math.cos(t1), cy + r[3] * math.sin(t1)),
                           (cx + r[4] * math.cos(t2), cy + r[4] * math.sin(t2))])
            (star_red if k % 2 == 0 else star_dark).append(tri)
        star = unary_union(star_red + star_dark)
        parts['floor_accent'] += [unary_union(star_red).difference(med.buffer(r[4] - .001, 64))]
        parts['floor_border'] += [unary_union(star_dark).difference(med.buffer(r[4] - .001, 64))]
        parts['floor_light'] += [med.buffer(r[3], 64).difference(star).difference(med.buffer(r[4], 64)), med.buffer(r[4], 64).difference(med.buffer(r[5], 48))]
    done = None
    for mat in ('floor_inlay', 'floor_border', 'floor_accent', 'floor_light'):
        g = unary_union([q for q in parts[mat] if q is not None and not q.is_empty])
        if g.is_empty:
            continue
        g = g.intersection(nv)
        if done is not None:
            g = g.difference(done)
        m.horizontal(mat, g, z, True)
        done = g if done is None else unary_union([done, g])
    m.horizontal('nave_floor', nv.difference(done) if done is not None else nv, z, True)


# ---------------------------------------------------------------------------------------------------------- fittings
def shelving(it, a, d, L, inward, z, seed, level=0.):
    """Shelf units 1.25 m wide, 2.1 m high and 0.45 m deep along a wall from a (L long, facing `inward`): sides, back,
    five boards, goods on the middle three (props); one box in collision."""
    H, D, Wd = HALL['shelf_m']
    n = int((L - .2) / Wd)
    if n < 1:
        return 0
    x0 = (L - n * Wd) / 2
    rng = np.random.default_rng(seed)
    for k in range(n):
        c = a + d * (x0 + (k + .5) * Wd) + inward * (D / 2 + .05)
        for sx in (-1, 1):
            fitout.box3(it.props, 'shelf', c + d * sx * (Wd / 2 - .015), d, .03, D, z, z + H)
        fitout.box3(it.props, 'shelf', c - inward * (D / 2 - .01), d, Wd, .02, z, z + H)
        for j, zz in enumerate(np.linspace(z + .1, z + H - .02, 5)):
            fitout.box3(it.props, 'shelf', c, d, Wd - .06, D - .02, zz - .025, zz)
            if 1 <= j <= 3:
                x = -Wd / 2 + .05
                while True:
                    gw = float(rng.uniform(.28, .50))
                    if x + gw > Wd / 2 - .05:
                        break
                    gh = float(rng.uniform(.14, .30))
                    mat = GOODS[int(rng.integers(len(GOODS)))]
                    fitout.box3(it.props, mat, c + d * (x + gw / 2) + inward * .02, d, gw - .02, D - .12, zz, zz + gh)
                    x += gw
        g = fitout.rect(c, d, Wd, D)
        it.coll.prism('shelf', g, z, z + H)
        it.obstacles[level].append(g)
    return n


def table(it, c, u, z, seed):
    """A market table 2.4 by 1.0 m, 0.85 m high: a timber top on steel legs, crates of produce on it (props)."""
    L, W, H = HALL['table_m']
    w = np.array([-u[1], u[0]])
    c = np.asarray(c, float)
    fitout.box3(it.props, 'timber', c, u, L, W, z + H - .05, z + H)
    for sx in (-1, 1):
        for sy in (-1, 1):
            fitout.box3(it.props, 'steel_dark', c + u * sx * (L / 2 - .08) + w * sy * (W / 2 - .08), u, .05, .05, z, z + H - .05)
    fitout.box3(it.props, 'timber', c, u, L - .2, W - .2, z + .25, z + .28)
    for k in (-1, 1):
        for j in (-1, 1):
            crate(it, c + u * k * .55 + w * j * .22, u, z + H, seed + (k > 0) * 2 + (j > 0))
    g = fitout.rect(c, u, L, W)
    it.coll.prism('timber', g, z, z + H)
    it.obstacles[0.].append(g)


def bistro(it, c, z, seed, level=0.):
    """A round cafe table (0.7 m across, 0.74 m high) on a pedestal with two chairs (props)."""
    r, h, _ = HALL['bistro_m']
    c = np.asarray(c, float)
    it.props.cylinder('counter_top', c, r, z + h - .03, z + h, 16, top=True, bottom=True)
    it.props.cylinder('balustrade', c, .035, z + .03, z + h - .03, 8, top=False)
    it.props.cylinder('balustrade', c, .22, z, z + .03, 12, top=True)
    t = (seed % 360) * math.pi / 180
    for k in (0, 1):
        a = t + k * math.pi
        d = np.array([math.cos(a), math.sin(a)])
        q = c + d * (r + .25)
        e = np.array([-d[1], d[0]])
        fitout.box3(it.props, 'seat', q, e, .42, .42, z + .43, z + .47)
        fitout.box3(it.props, 'seat', q + d * .19, e, .42, .04, z + .47, z + .86)
        for sx in (-1, 1):
            for sy in (-1, 1):
                fitout.box3(it.props, 'balustrade', q + e * sx * .18 + d * sy * .18, e, .025, .025, z, z + .43)
    foot = fitout.rect(c, (1., 0.), 2 * r, 2 * r)
    it.coll.prism('seat', foot, z, z + h)
    it.obstacles[level].append(foot)


def interiors(it):
    """What each shop shows to the nave and, through the glass line, to the arcade outside: shelving along its
    longest partition (and its second longest above 40 m2); cafes and restaurants: a counter 1.3 m off the back and
    cafe tables on a 2.2 m grid; stalls of 12 m2 or more: a market table 2.6 m behind the counter; in the halls left
    over, market tables on a grid."""
    from build import oriented_axes
    z0 = it.z[0.]
    open_ = [s for s in it.space if s['kind'] != 'room']
    count = {'shelf_units': 0, 'tables': 0, 'stall_tables': 0, 'cafe_tables': 0, 'counters': 0}
    for s in it.space:
        if s['kind'] == 'nave':
            continue
        g = s['geometry']
        kind = style(s) if s['kind'] == 'room' else 'hall'
        if kind == 'closed' or g.area < 4.:
            continue
        seed = zlib.crc32(s['id'].encode())
        walls = []
        for a, b, L, d in segments(g.exterior, 1.6) if s['kind'] == 'room' else []:
            w = np.array([-d[1], d[0]])
            inward = w if g.contains(Point(a + d * L / 2 + w * .3)) else -w
            q = Point(a + d * L / 2 - inward * .3)                  # just beyond the edge
            if not it.core.contains(q) or any(o['geometry'].contains(q) for o in open_ if o is not s):
                continue                                          # the glass line, or a front on the nave, a hall or a corridor
            walls.append((L, a, d, inward))
        walls.sort(key=lambda t: -t[0])
        used = []
        for L, a, d, inward in walls[:2 if g.area > 40 else 1]:
            n = shelving(it, a + d * .3, d, min(L - .6, 5 * HALL['shelf_m'][2] + .2), inward, z0, seed + len(used))
            count['shelf_units'] += n
            if n:
                used.append(strip(LineString([a, a + d * L]), 1.4))
        free = g.buffer(-1.0)
        for q in used:
            free = free.difference(q)
        c, u, Lr, Wr = oriented_axes(g)
        w = np.array([-u[1], u[0]])
        if kind in ('glazed',) and g.area >= 12:
            far = max((1, -1), key=lambda k: it.nave['geometry'].distance(Point(c + w * k * Wr / 2)))
            ctr = fitout.rect(c + w * far * (Wr / 2 - 1.3), u, min(.6 * Lr, 6.), HALL['counter_m'][1]).intersection(g.buffer(-.35))
            for p in polygons(ctr):
                if p.area > .3:
                    it.props.prism('counter_wood', p, z0, z0 + HALL['counter_m'][0] - .04)
                    it.props.prism('counter_top', p.buffer(.03, join_style='mitre'), z0 + HALL['counter_m'][0] - .04, z0 + HALL['counter_m'][0])
                    it.coll.prism('counter_wood', p, z0, z0 + HALL['counter_m'][0])
                    it.obstacles[0.].append(p)
                    free = free.difference(p.buffer(1.0))
                    count['counters'] += 1
            free = free.difference(it.nave['geometry'].buffer(1.6))
            pitch = HALL['bistro_m'][2]
            placed = 0
            for i in range(-int(Lr / pitch), int(Lr / pitch) + 1):
                for j in range(-int(Wr / pitch), int(Wr / pitch) + 1):
                    q = c + u * i * pitch + w * j * pitch
                    if placed < 8 and free.contains(Point(q).buffer(.95, 8)):
                        bistro(it, q, z0, seed + placed)
                        placed += 1
            count['cafe_tables'] += placed
        elif kind == 'stall' and g.area >= 12:
            # A market table 2.6 m behind the stall's counter on the nave, along it, where it fits.
            front = g.boundary.intersection(it.nave['geometry'].buffer(.4))
            fl = max(lines(front), key=lambda q: q.length, default=None)
            if fl is not None and fl.length > 2.:
                fa, fb = np.asarray(fl.coords[0]), np.asarray(fl.coords[-1])
                fu = unit(fa, fb)
                fw = np.array([-fu[1], fu[0]])
                fc = np.asarray(fl.interpolate(.5, normalized=True).coords[0])
                fw = fw if g.contains(Point(fc + fw * .5)) else -fw
                tc = fc + fw * 2.6
                if free.buffer(.4).contains(fitout.rect(tc, fu, HALL['table_m'][0] + .6, HALL['table_m'][1] + .6)):
                    table(it, tc, fu, z0, seed)
                    count['stall_tables'] += 1
        elif kind == 'hall':
            free = free.buffer(-.8)
            px, py = HALL['table_m'][0] + 2.0, HALL['table_m'][1] + 2.6
            for i in range(-int(Lr / px), int(Lr / px) + 1):
                for j in range(-int(Wr / py), int(Wr / py) + 1):
                    q = c + u * i * px + w * j * py
                    if free.contains(fitout.rect(q, u, HALL['table_m'][0], HALL['table_m'][1])):
                        table(it, q, u, z0, seed + i * 31 + j)
                        count['tables'] += 1
    it.fit_counts = count


def lights(it):
    """Light fittings in the low spaces: a pendant in each shop, pendants on a 7.2 m grid in the halls (six at most),
    linear luminaires in mapped corridors."""
    from build import oriented_axes
    for s in it.space:
        if s['kind'] == 'nave':
            continue
        g = s['geometry']
        if s['kind'] == 'corridor':
            if g.area > 8:
                it.space_lights(s, s['ceiling_m'])
            continue
        pts = []
        if s['kind'] != 'room':
            pitch = 7.2
            c, u, L, W = oriented_axes(g)
            w = np.array([-u[1], u[0]])
            pts = [c + u * i * pitch + w * j * pitch for i in range(-int(L / 2 / pitch), int(L / 2 / pitch) + 1)
                   for j in range(-int(W / 2 / pitch), int(W / 2 / pitch) + 1)]
            pts = [p for p in pts if g.buffer(-.8).contains(Point(p))][:6]
        pts = pts or [np.asarray(g.representative_point().coords[0])]
        for k, p in enumerate(pts):
            zl = fitout.pendant(it, (p[0], p[1]), s['ceiling_m'])
            it.lights.append({'id': f"{s['id']}-pendant{'' if k == 0 else k}", 'kind': 'pendant', 'space': s['id'],
                              'at_enu_m': [round(p[0], 2), round(p[1], 2), round(zl, 2)], 'direction': [0, 0, -1],
                              'intensity': 'medium', 'colour_temperature_k': 3000})


def build(it):
    """Floors (the nave's in mosaic), ceilings, the glass line, the fronts and the arcade, the nave above them, the
    lights and the fittings; the produce as package assets."""
    produce_assets(it)
    z0 = it.z[0.]
    for s in it.space:
        mat = {'nave': 'nave_floor', 'room': 'shop_floor'}.get(s['kind'], 'floor_terrazzo')
        if s['kind'] == 'nave':
            nave_floor(it, it.visual, z0)
            ms = (it.lod1, it.walk, it.coll)
        else:
            ms = (it.visual, it.lod1, it.walk, it.coll)
        for m in ms:
            m.horizontal(mat, s['geometry'], z0, True)
        if s['kind'] != 'nave':
            for m in (it.visual, it.lod1, it.coll):
                m.horizontal('ceiling', s['geometry'], s['ceiling_m'], False)
        it.features.append({'type': 'Feature', 'geometry': mapping(s['geometry']), 'properties': {
            'feature': 'space', 'id': s['id'], 'level': 0., 'kind': s['kind'], 'floor_m': round(z0, 2), 'ceiling_m': round(s['ceiling_m'], 2),
            **({'access': s['access']} if s.get('access') else {}), 'source': s.get('source', s['id'])}})
    glass_line(it, it.entry_points[0.])
    fronts(it)
    it.barriers(0., z0, z0 + HALL['gallery_m'] - HALL['slab_m'])
    nave(it)
    lights(it)
    interiors(it)

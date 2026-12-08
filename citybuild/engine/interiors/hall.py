"""A hall fitted inside a landmark's shell (host `landmark`, docs/interiors.md): a market or terminal hall whose shell
the game already has, with nothing inside it. The shell's package gives the footprint, the base height and the depth of
its arcade (its glazed shopfronts stand that far inside the facade); OpenStreetMap gives the spaces, walls and doors on
the ground floor; the rest is rules: the shell's glass line as the interior's own framed panes (on the shell's bay
rhythm, so they replace its panes seen through the arches), storefronts with blank boards on the nave, counters and
shelves, and a double-height nave with a gallery, columns, trusses and a skylight. Upper floors stay closed."""
import math

import numpy as np
import shapely
from shapely.geometry import LineString, Point, Polygon, shape, mapping
from shapely.geometry.polygon import orient
from shapely.ops import unary_union, nearest_points

import fitout
from mesh import polygons, strip, unit

HALL = {'gallery_m': 7.0, 'slab_m': .4, 'shopfront_m': [.10, 5.80], 'pane_gap_m': .20, 'bay_m': 5.4, 'storefront_m': {'base': .30, 'glass': 3.0,
        'board': [3.15, 3.75], 'mullion_pitch': 1.5, 'door': [1.8, 2.7]}, 'gallery_depth_m': 3.0, 'column_radius_m': .18, 'truss_depth_m': .7,
        'skylight_width_m': 6.0, 'globe_pitch_m': 10.8, 'globe_drop_m': 4.0, 'entry_m': [1.8, 2.8], 'counter_m': [.9, .6], 'shelf_m': [2.1, .45]}


def read_host(root, host):
    """The shell's facts from its package: landmark.json and, when present, source-evidence.json (read only)."""
    import json
    lm = json.loads((root / 'landmark.json').read_text(encoding='utf-8'))
    ev = json.loads((root / 'source-evidence.json').read_text(encoding='utf-8')) if (root / 'source-evidence.json').exists() else {}
    dims = lm.get('authored_dimensions', {})
    fp = shape(ev.get('footprint') or lm['footprint'])
    res = shape(lm.get('reservation_footprint') or ev['reservation']['footprint'])
    import hashlib
    return {'id': host['id'], 'schema': lm.get('schema'), 'footprint': fp, 'reservation': res, 'base_m': float(ev.get('base_m', lm.get('base_m'))),
            'arcade_m': float(dims.get('arcade_depth_m', .6)), 'bay_m': float(dims.get('typical_arcade_bay_spacing_m', HALL['bay_m'])),
            'eave_m': float(dims.get('main_eave_m', 13.5)), 'arch_m': float(dims.get('arch_height_m', 5.9)),
            'sha256': {f: hashlib.sha256((root / f).read_bytes()).hexdigest() for f in ('landmark.json', 'source-evidence.json') if (root / f).exists()}}


def prepare(it):
    """Levels, spaces and the interior zone: the footprint less the arcade; only the ground floor is built."""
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
        it.space.append({'id': s['osm'], 'level': 0., 'kind': s['kind'], 'access': s['tags'].get('access'), 'geometry': g, 'floor_m': z0, 'ceiling_m': zc_low})
    if upper:
        it.notes.append(f'{upper} spaces mapped on upper levels are left out: the upper floors stay closed for now')
    halls = [s for s in it.space if s['kind'] in ('corridor', 'hall')]
    nave = max(halls, key=lambda s: s['geometry'].area)
    nave['kind'], nave['ceiling_m'] = 'nave', z0 + sh['eave_m'] - .5
    rest = it.core.difference(unary_union([s['geometry'] for s in it.space]).buffer(.05))
    for k, p in enumerate(p for p in polygons(rest) if p.area > 4.):
        it.space.append({'id': f'rule/hall-{k}', 'level': 0., 'kind': 'hall', 'access': None, 'geometry': p, 'floor_m': z0, 'ceiling_m': zc_low,
                         'source': 'rule: the rest of the hall inside the shell'})
    it.nave = nave
    it.floor = {0.: it.core}
    it.mapped_floor, it.spans, it.fills = dict(it.floor), {}, {}
    it.trackbeds, it.tunnel_ends, it.conn, it.holes, it.lifts, it.columns = {}, {}, [], {}, [], {0.: []}
    it.obstacles = {0.: []}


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
            'id': e['id'], 'kind': 'host_opening', 'sill_m': round(z0, 2), 'top_m': round(z0 + Hh, 2), 'wall_thickness_m': .1,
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
        # The fascia and the solid course above the panes, along the whole inner line.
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
            # Piers between panes.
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
                # The door: an opening to its head, glass above it, a frame round it.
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


def storefronts(it):
    """Each shop's edges: on the nave, a hall or a corridor a storefront (a dark base, glass to 3 m between mullions, a
    door at its middle, a blank board above, a fascia to the ceiling); on another shop, a plaster partition."""
    z0 = it.z[0.]
    F = HALL['storefront_m']
    zc = z0 + HALL['gallery_m'] - HALL['slab_m']
    rooms = [s for s in it.space if s['kind'] == 'room']
    open_ = [s for s in it.space if s['kind'] != 'room']
    for r in rooms:
        fronts = []
        for o in it.space:
            if o is r:
                continue
            shared = r['geometry'].boundary.intersection(o['geometry'].buffer(.3))
            for part in getattr(shared, 'geoms', [shared]):
                if part.geom_type != 'LineString' or part.length < .5:
                    continue
                part = shapely.simplify(part, .05)
                if o['kind'] == 'room':
                    if r['id'] < o['id']:                     # once per pair
                        band = strip(part, .12)
                        for m in (it.visual, it.lod1, it.coll):
                            m.prism('wall_plaster', band, z0, zc)
                        it.obstacles[0.].append(band)
                else:
                    fronts.append(part)
        for part in fronts:
            pts = list(part.coords)
            for a, b in zip(pts[:-1], pts[1:]):
                seg = LineString([a, b])
                L = seg.length
                if L < .5:
                    continue
                u = unit(a, b)
                c = np.asarray(seg.interpolate(.5, normalized=True).coords[0])
                door = L >= F['door'][0] + 1.0
                dl, dr = (L / 2 - F['door'][0] / 2, L / 2 + F['door'][0] / 2) if door else (L / 2, L / 2)
                P = lambda x: np.asarray(a, float) + u * x
                for s0, s1 in ((0., dl), (dr, L)) if door else ((0., L),):
                    if s1 - s0 < .05:
                        continue
                    cc = P((s0 + s1) / 2)
                    fitout.box3(it.visual, 'shop_base', cc, u, s1 - s0, .14, z0, z0 + F['base'])
                    fitout.box3(it.visual, 'glass', cc, u, s1 - s0, .02, z0 + F['base'], z0 + F['glass'])
                    fitout.box3(it.lod1, 'glass', cc, u, s1 - s0, .02, z0, z0 + F['glass'])
                    for x in np.arange(s0, s1 + 1e-6, max(.5, (s1 - s0) / max(1, round((s1 - s0) / F['mullion_pitch'])))):
                        fitout.box3(it.visual, 'frame_bronze', P(x), u, .05, .08, z0 + F['base'], z0 + F['glass'])
                    g = fitout.rect(cc, u, s1 - s0, .14)
                    it.coll.prism('glass', g, z0, z0 + F['glass'])
                    it.obstacles[0.].append(g)
                # The fascia above the glass (over the door too), the board on it, the door's frame.
                for m in (it.visual, it.lod1, it.coll):
                    fitout.box3(m, 'shop_fascia', c, u, L, .16, z0 + F['glass'], zc)
                bw = min(6., .7 * L)
                if bw > .8:
                    side = np.array([-u[1], u[0]])
                    out = side if r['geometry'].distance(Point(c + side * .4)) > r['geometry'].distance(Point(c - side * .4)) else -side
                    fitout.box3(it.visual, 'frame', c + out * .1, u, bw, .05, z0 + F['board'][0], z0 + F['board'][1])
                    fitout.box3(it.visual, 'sign_blank', c + out * .126, u, bw - .06, .002, z0 + F['board'][0] + .03, z0 + F['board'][1] - .03)
                if door:
                    for x in (dl, dr):
                        fitout.box3(it.visual, 'frame_bronze', P(x), u, .07, .1, z0, z0 + F['door'][1])
                    fitout.box3(it.visual, 'frame_bronze', P(L / 2), u, F['door'][0], .1, z0 + F['door'][1], z0 + F['door'][1] + .08)
                    fitout.box3(it.visual, 'glass', P(L / 2), u, F['door'][0] - .1, .02, z0 + F['door'][1] + .08, z0 + F['glass'])
                    it.features.append({'type': 'Feature', 'geometry': mapping(Point(P(L / 2))), 'properties': {
                        'feature': 'opening', 'kind': 'door', 'level': 0., 'clear_width_m': F['door'][0], 'clear_height_m': F['door'][1],
                        'room': r['id'], 'source': 'rule: a storefront door at the middle of each shop front on the nave, a hall or a corridor'}})


def shop_fittings(it):
    """In each shop of 12 m2 or more: a counter (0.9 m high, 0.6 m deep) along its back, shelving (2.1 m, 0.45 m deep)
    along its side walls, as props."""
    z0 = it.z[0.]
    from build import oriented_axes
    for r in [s for s in it.space if s['kind'] == 'room' and s['geometry'].area >= 12]:
        g = r['geometry']
        c, u, L, W = oriented_axes(g)
        w = np.array([-u[1], u[0]])
        front = it.nave['geometry']
        # The back is the side of the long axis farther from the nave (or from any open space).
        far = max((1, -1), key=lambda k: front.distance(Point(c + w * k * W / 2)))
        inner = g.buffer(-.35)
        if inner.is_empty:
            continue
        counter = fitout.rect(c + w * far * (W / 2 - 1.3), u, min(.6 * L, 6.), HALL['counter_m'][1]).intersection(inner)
        for p in polygons(counter):
            if p.area > .3:
                it.props.prism('counter', p, z0, z0 + HALL['counter_m'][0] - .04)
                it.props.prism('counter_top', p.buffer(.03, join_style='mitre'), z0 + HALL['counter_m'][0] - .04, z0 + HALL['counter_m'][0])
                it.coll.prism('counter', p, z0, z0 + HALL['counter_m'][0])
                it.obstacles[0.].append(p)
        for k in (1, -1):
            shelf = fitout.rect(c + u * k * (L / 2 - .5), w, min(3., .6 * W), HALL['shelf_m'][1]).intersection(inner)
            for p in polygons(shelf):
                if p.area > .3:
                    it.props.prism('shelf', p, z0, z0 + HALL['shelf_m'][0])
                    it.coll.prism('shelf', p, z0, z0 + HALL['shelf_m'][0])
                    it.obstacles[0.].append(p)


def nave(it):
    """The nave's height: a gallery 3 m deep on both sides at 7 m (its slab edge, a guard and a back wall with blank
    panels; closed), columns along the nave's edges every 5.4 m, steel trusses across every 5.4 m under a ceiling at the
    eave less 0.5 m, and a skylight down the middle; globe pendants every 10.8 m and skylight light anchors."""
    from build import oriented_axes
    sh, z0 = it.shell, it.z[0.]
    nv = it.nave['geometry']
    zg = z0 + HALL['gallery_m']
    zl = zg - HALL['slab_m']
    zc = it.nave['ceiling_m']
    tall = nv.buffer(HALL['gallery_depth_m'], join_style='mitre').intersection(it.core)
    gallery = tall.difference(nv)
    for m in (it.visual, it.lod1):
        m.horizontal('gallery_floor', gallery, zg, True)
    # The slab edge on the nave, its guard, the gallery's back wall.
    edge = nv.boundary.difference(it.core.exterior.buffer(.3))
    for part in getattr(edge, 'geoms', [edge]):
        if part.geom_type != 'LineString' or part.length < .5:
            continue
        pts = list(shapely.simplify(part, .05).coords)
        for a, b in zip(pts[:-1], pts[1:]):
            seg = LineString([a, b])
            if seg.length < .3:
                continue
            for m in (it.visual, it.lod1):
                m.prism('trim', strip(seg, .3), zl, zg + .05)
            fitout.guard(it, a, b, zg + .05)
    back = tall.boundary.difference(it.core.exterior.buffer(.3)).difference(nv.buffer(.2))
    for part in getattr(back, 'geoms', [back]):
        if part.geom_type != 'LineString' or part.length < .5:
            continue
        band = strip(part, .25)
        fitout.wall_layers(it, band, zg, zg, zc)
        it.lod1.prism('wall_upper', band, zg, zc)
        pts = list(part.coords)
        for a, b in zip(pts[:-1], pts[1:]):
            if LineString([a, b]).length > 4:
                u = unit(a, b); w = np.array([-u[1], u[0]])
                inward = w if tall.buffer(-.1).contains(Point(np.asarray(a) + (np.asarray(b) - np.asarray(a)) / 2 + w * .5)) else -w
                fitout.wall_panels(it, LineString([np.asarray(a) + inward * .125, np.asarray(b) + inward * .125]), inward, zg, pitch=sh['bay_m'], margin=1.)
    # Walls over the shell's glass line where the nave and its gallery meet it (the nave's ends), to the ceiling.
    ends = tall.boundary.intersection(it.core.exterior.buffer(.05))
    for part in getattr(ends, 'geoms', [ends]):
        if part.geom_type == 'LineString' and part.length > .5:
            band = strip(part, .25)
            fitout.wall_layers(it, band, zl, zl, zc)
            it.lod1.prism('wall_upper', band, zl, zc)
    # Columns along the nave's edges, on the bay rhythm of its axis; trusses across; the ceiling and the skylight.
    c, u, L, W = oriented_axes(nv)
    w = np.array([-u[1], u[0]])
    k = int(L / 2 / sh['bay_m'])
    for i in range(-k, k + 1):
        p = c + u * i * sh['bay_m']
        across = LineString([p - w * (W + 10), p + w * (W + 10)])
        span = across.intersection(tall)
        for part in getattr(span, 'geoms', [span]):
            if part.geom_type != 'LineString' or part.length < 3:
                continue
            a, b = np.asarray(part.coords[0]), np.asarray(part.coords[-1])
            truss(it, a, b, zc)
        cut = across.intersection(nv)
        for part in getattr(cut, 'geoms', [cut]):
            if part.geom_type == 'LineString' and part.length > 6:
                for q in (np.asarray(part.coords[0]), np.asarray(part.coords[-1])):
                    q = q + unit(q, (np.asarray(part.coords[0]) + np.asarray(part.coords[-1])) / 2) * .4
                    if nv.buffer(-.2).contains(Point(q)):
                        it.visual.cylinder('column_iron', q, HALL['column_radius_m'], z0, zc, 20, top=False)
                        it.visual.cylinder('column_iron', q, HALL['column_radius_m'] + .08, z0, z0 + .35, 20, top=True)
                        for m in (it.lod1, it.coll):
                            m.prism('column_iron', Point(q).buffer(HALL['column_radius_m'], 2), z0, zc)
                        it.obstacles[0.].append(Point(q).buffer(HALL['column_radius_m'] + .1))
    sky = strip(LineString([c - u * L / 2, c + u * L / 2]), HALL['skylight_width_m']).intersection(nv.buffer(-1.))
    for m in (it.visual, it.lod1, it.coll):
        m.horizontal('ceiling', tall.difference(sky), zc, False)
    for m in (it.visual, it.lod1):
        m.horizontal('skylight', sky, zc + .6, False)
        m.sides('trim', sky, zc, zc + .6, outward=False)
    for p in polygons(sky):
        cc, uu, LL, WW = oriented_axes(p)
        a, b = cc - uu * (LL / 2 - 1), cc + uu * (LL / 2 - 1)
        it.lights.append({'id': f"{it.nave['id']}-skylight", 'kind': 'skylight', 'space': it.nave['id'], 'from_enu_m': [round(a[0], 2), round(a[1], 2), round(zc + .5, 2)],
                          'to_enu_m': [round(b[0], 2), round(b[1], 2), round(zc + .5, 2)], 'direction': [0, 0, -1], 'intensity': 'high', 'colour_temperature_k': 5600})
    kk = int(L / 2 / HALL['globe_pitch_m'])
    for i in range(-kk, kk + 1):
        p = c + u * (i * HALL['globe_pitch_m'] + sh['bay_m'] / 2)
        if not nv.buffer(-1.5).contains(Point(p)):
            continue
        zp = zc - HALL['globe_drop_m']
        it.visual.cylinder('diffuser', p, .32, zp - .45, zp, 16, top=True, bottom=True)
        fitout.box3(it.visual, 'steel', p, (1., 0.), .015, .015, zp, zc - HALL['truss_depth_m'])
        it.lights.append({'id': f"{it.nave['id']}-globe{i}", 'kind': 'pendant', 'space': it.nave['id'], 'at_enu_m': [round(p[0], 2), round(p[1], 2), round(zp - .25, 2)],
                          'direction': [0, 0, -1], 'intensity': 'high', 'colour_temperature_k': 3000})


def truss(it, a, b, z):
    """A steel truss under the ceiling from a to b: top and bottom chords and diagonals every 1.8 m (lod0)."""
    D = HALL['truss_depth_m']
    a, b = np.asarray(a, float), np.asarray(b, float)
    u = unit(a, b)
    L = float(np.hypot(*(b - a)))
    for zz in (z - .08, z - D):
        fitout.box3(it.visual, 'steel_dark', (a + b) / 2, u, L, .12, zz, zz + .08)
    n = max(2, int(L / 1.8))
    pts = [a + (b - a) * k / n for k in range(n + 1)]
    for k in range(n):
        lo, hi = (z - D + .08, z - .08) if k % 2 == 0 else (z - .08, z - D + .08)
        p, q = pts[k], pts[k + 1]
        it.visual.sweep('steel_dark', [(*p, lo), (*q, hi)], [(-.03, -.03), (.03, -.03), (.03, .03), (-.03, .03)])


def lights(it):
    """Light fittings in the low spaces: a pendant in each shop, linear luminaires in the halls and corridors."""
    for s in it.space:
        if s['kind'] == 'nave':
            continue
        if s['kind'] == 'room':
            p = s['geometry'].representative_point()
            zl = fitout.pendant(it, (p.x, p.y), s['ceiling_m'])
            it.lights.append({'id': f"{s['id']}-pendant", 'kind': 'pendant', 'space': s['id'], 'at_enu_m': [round(p.x, 2), round(p.y, 2), round(zl, 2)],
                              'direction': [0, 0, -1], 'intensity': 'medium', 'colour_temperature_k': 3000})
        elif s['geometry'].area > 8:
            it.space_lights(s, s['ceiling_m'])


def build(it):
    """Floors, ceilings, the glass line, storefronts, fittings, the nave and the lights."""
    z0 = it.z[0.]
    for s in it.space:
        mat = {'nave': 'nave_floor', 'room': 'shop_floor'}.get(s['kind'], 'floor_terrazzo')
        for m in (it.visual, it.lod1, it.walk, it.coll):
            m.horizontal(mat, s['geometry'], z0, True)
        if s['kind'] != 'nave':
            for m in (it.visual, it.lod1, it.coll):
                m.horizontal('ceiling', s['geometry'], s['ceiling_m'], False)
        it.features.append({'type': 'Feature', 'geometry': mapping(s['geometry']), 'properties': {
            'feature': 'space', 'id': s['id'], 'level': 0., 'kind': s['kind'], 'floor_m': round(z0, 2), 'ceiling_m': round(s['ceiling_m'], 2),
            **({'access': s['access']} if s.get('access') else {}), 'source': s.get('source', s['id'])}})
    glass_line(it, it.entry_points[0.])
    storefronts(it)
    it.barriers(0., z0, z0 + HALL['gallery_m'] - HALL['slab_m'])
    nave(it)
    lights(it)
    shop_fittings(it)

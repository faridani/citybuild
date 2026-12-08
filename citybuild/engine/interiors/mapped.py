"""Mapped levels fitted inside a landmark's shell (host `landmark`, fit `mapped_levels`, docs/interiors.md): a building
the game has as an OpenBuild shell (walls with punched windows, a plinth down the slope, a roof; nothing inside) whose
indoor mapping gives rooms on levels at or above the street: a shopping mall, a station hall. OpenStreetMap gives the
levels, the rooms (shops by their tags, never their names), the indoor ways between them, the doors, lifts and stairs;
the shell's package gives where its walls stand (its glass 0.2 m and its reveals 0.3 m inside the outline) and its
roof's height; the rest are rules (MALL below, recorded in interior.json), read for construction from photographs of
such malls (no pixel enters a package):
- a level's floor: the street outside its step-free door (wheelchair=yes or an automatic door), else its main
  entrance, else the most of its doors agreeing within 0.35 m; a level without doors follows the mapped stairs, else
  stands a storey from its neighbour (the shell's window rows apart, else 4.0 m);
- the floor inside the shell's walls, the interior's own wall standing inside their reveals; the rooms as mapped; the
  floor between them, where the indoor ways run and the doors open, the concourse; slivers join the room beside them;
- shop fronts on the concourse: glass between bronze mullions on a dark base, one glazed door per shop (where the map
  puts its entrance, else on its longest front), a fascia above with a blank board (no names); toilets and closed rooms
  a plaster front with a door, a closed room's shut; plaster partitions between rooms;
- inside: shelving along a shop's walls and a counter by its door; cafes and restaurants a counter and tables; arcades
  machines; vacant rooms empty;
- the concourse's ceiling 4.5 m up and the shops' 3.6 m, never within 0.9 m of the shell's roof; linear lights along
  the mapped indoor ways, pendants in the shops;
- the shell's doors opened (host_openings) where the street outside is within 0.35 m of the floor, the rest closed and
  listed with why; where an indoor way runs on into a neighbouring building, a closed door;
- the mapped fountain, lifts (closed where they serve no other built level) and benches where the concourse is wide.
A level mapped only as points (shops on another street front) or a stair within a level is left out, and said so."""
import hashlib
import json
import math
import zlib

import numpy as np
import shapely
from shapely.geometry import LineString, Point, Polygon, box, mapping, shape
from shapely.ops import unary_union, nearest_points, substring

import fitout
import hall
import indoor
from mesh import polygons, strip, unit

MALL = {
    'reveal_m': .30, 'clear_m': .05,      # the shell's reveals are 0.3 m deep (OpenBuild): the interior's wall stands inside them
    'door_reach_m': 2.5,                  # doors within this of the outline are the shell's
    'door_ground_m': .35,                 # a door opens where the street outside is within this of its level's floor
    'door_m': [1.8, 2.7],                 # the openings the game cuts in the shell: clear width, height
    'storey_m': 4.0,                      # a level no door and no stair places, from its neighbour (unless the shell's rows say)
    'ceiling_m': {'concourse': 4.5, 'room': 3.6}, 'roof_structure_m': .9,
    'sliver_m': [1.2, 6.0],               # floor left between rooms thinner (m) or smaller (m2) than these joins the room beside it
    'front_m': {'base': .45, 'top': 3.0, 'door': [1.8, 2.4], 'mullion_pitch': 1.2, 'closed_door': [1.0, 2.2], 'fascia': .16,
                'board': [6.0, .7, 3.15, 3.75], 'partition': .12},
    'counter_m': [1.6, .6, .95], 'light_m': {'run': 3.6, 'gap': 1.2, 'room_pitch': 3.6},
    'bench_m': {'clear': 2.6, 'pitch': 14.0, 'hall_pitch': 6.0, 'hall_most': 12}, 'fountain_m': {'kerb': .25, 'height': .45, 'water': .35},
    'machine_m': [.8, .9, 1.8], 'lift_m': 2.4,
}
FOOD = {'cafe', 'restaurant', 'fast_food', 'ice_cream', 'bar', 'pub', 'food_court'}
OPEN_ROOMS = {'corridor', 'hall', 'lobby', 'waiting', 'waiting_room', 'entrance', 'foyer', 'concourse', 'atrium'}


def use(t, building=None, area=0.):
    """What a room is, by its tags and the building's (never a name): toilets, closed (restricted access), vacant, food,
    arcade, shop; hall (room=corridor, lobby, waiting and the like; in a station, an unmarked room of 100 m2 or more: its
    hall), open to the concourse; an unmarked room is a shop in a mall, otherwise a plain room."""
    b, room = building or {}, str(t.get('room') or '')
    if t.get('amenity') == 'toilets' or room == 'toilets':
        return 'toilets'
    if str(t.get('access') or '') in indoor.RESTRICTED:
        return 'closed'
    if t.get('shop') == 'vacant' or any(k.startswith('disused:') for k in t):
        return 'vacant'
    if t.get('amenity') in FOOD or room in ('restaurant', 'cafe'):
        return 'food'
    if t.get('leisure') == 'amusement_arcade':
        return 'arcade'
    if t.get('shop') or room in ('shop', 'retail'):
        return 'shop'
    if room in OPEN_ROOMS:
        return 'hall'
    if b.get('shop') == 'mall' or b.get('building') in ('retail', 'commercial', 'mall'):
        return 'shop'
    station = b.get('building') in ('train_station', 'transportation') or b.get('public_transport') == 'station' or b.get('railway') == 'station'
    return 'hall' if station and area >= 100. else 'room'


def step_free(t):
    return t.get('wheelchair') == 'yes' or t.get('automatic_door') not in (None, 'no')


def ring_of(g):
    return g.exterior if g.geom_type == 'Polygon' else max(polygons(g), key=lambda p: p.area).exterior


# ---------------------------------------------------------------------------------------------------------- the host
def read_host(root, host, outline):
    """The shell's facts from its package (read only): its reservation, and from its lod0 the facade's base (where its
    walls rise above the plinth: per 2 m round the outline the lowest wall, their median), its roof's lowest point
    over the floor, its glass's depth behind the walls and its window rows (the glass's sills)."""
    from glasshouse import shell_mesh
    lm = json.loads((root / 'landmark.json').read_text(encoding='utf-8'))
    T = shell_mesh(root / 'lod0.glb.gz', np.asarray(lm.get('position_enu_m', [0., 0., 0.]), float))
    ring = ring_of(outline)

    def nz(A):
        n = np.cross(A[:, 1] - A[:, 0], A[:, 2] - A[:, 0])
        ln = np.linalg.norm(n, axis=1)
        return np.where(ln > 1e-12, n[:, 2] / np.maximum(ln, 1e-12), 1.)
    walls = [t for k, t in sorted(T.items()) if k not in ('glass', 'trim') and 'roof' not in k]
    base = None
    if walls:
        V = np.concatenate(walls)
        V = V[np.abs(nz(V)) < .2]
        c = V.mean(1)
        near = shapely.distance(ring, shapely.points(c[:, :2])) < .8
        V, c = V[near], c[near]
        lows = []
        for s in np.arange(0., ring.length, 2.):
            p = ring.interpolate(s)
            m = np.hypot(c[:, 0] - p.x, c[:, 1] - p.y) < 1.5
            if m.any():
                lows.append(float(V[m][:, :, 2].min()))
        base = float(np.median(lows)) if lows else None
    A = np.concatenate(list(T.values()))
    up = A[nz(A) > .7].mean(1)
    up = up[shapely.contains_xy(outline.buffer(-1.5), up[:, 0], up[:, 1])][:, 2]
    up = up[up > (base if base is not None else up.min() if len(up) else 0.) + 2.5]
    roof = float(up.min()) if len(up) else None
    g = T.get('glass')
    inset, rows = None, []
    if g is not None and len(g):
        inset = float(np.median(shapely.distance(ring, shapely.points(g.mean(1)[:, :2]))))
        rows = sorted({round(float(v), 1) for v in g[np.abs(nz(g)) < .2][:, :, 2].min(1)})
    res = shape(lm['reservation_footprint']) if lm.get('reservation_footprint') else outline.buffer(1., join_style='mitre')
    return {'id': host['id'], 'schema': lm.get('schema'), 'reservation': res, 'facade_base_m': base, 'roof_m': roof,
            'glass_inset_m': inset, 'window_rows_m': rows,
            'sha256': {f: hashlib.sha256((root / f).read_bytes()).hexdigest() for f in ('landmark.json', 'lod0.glb.gz') if (root / f).exists()},
            'what': "the host's shell: its reservation, and from its lod0 the facade's base, the roof's lowest point, the glass's depth and the window rows (read only)"}


def applies(shell_root):
    """Whether a landmark's package is a shell to fit mapped levels into: one with no interior facts of its own (an
    OpenBuild shell: no authored arcade, as the Ferry Building's hand-made package has)."""
    lm = json.loads((shell_root / 'landmark.json').read_text(encoding='utf-8'))
    return 'arcade_depth_m' not in (lm.get('authored_dimensions') or {})


# ---------------------------------------------------------------------------------------------------------- prepare
def prepare(it):
    """The zone inside the shell's walls; the levels with mapped spaces in it and their heights; the spaces (the mapped
    rooms, closed areas, the concourse between them); the shell's doors; stairs, escalators and lifts between levels."""
    import build
    sh, R, W = it.shell, MALL, it.rules['wall_m']
    inset = max(R['reveal_m'], (sh['glass_inset_m'] or 0.) + .1) + R['clear_m']
    zone = it.outline.buffer(-(inset + W), join_style='mitre')
    it.zone, it.inset = unary_union([p for p in polygons(zone) if p.area > 4.]), inset + W
    zone = it.zone
    ring = ring_of(it.outline)
    by = {}
    for s in sorted(it.d['spaces'], key=lambda s: s['osm']):
        if not s['levels']:
            continue
        g = shapely.make_valid(s['geometry']).buffer(0).intersection(zone)
        g = unary_union([p for p in polygons(g) if p.area > .5])
        if not g.is_empty and g.area >= 2.:
            by.setdefault(s['levels'][0], []).append((s, g))
    levels = sorted(by)
    ways, yes, pts = {}, {}, {}
    for e in sorted(getattr(it, 'elements', []), key=lambda e: (e['type'], e['id'])):
        t = e.get('tags', {})
        lv = indoor.levels(t.get('level'))
        g = indoor.geometry(e) if lv else None
        if g is None or g.is_empty or not g.intersects(it.outline.buffer(2.)):
            continue
        k = f"{e['type']}/{e['id']}"
        if t.get('highway') in ('footway', 'corridor', 'pedestrian', 'path') and g.geom_type == 'LineString':
            for q in lv:
                ways.setdefault(q, []).append((k, g))
        elif t.get('indoor') == 'yes' and g.geom_type in ('Polygon', 'MultiPolygon') and t.get('highway') != 'elevator':
            yes.setdefault(lv[0], []).append((k, g, t))
        elif e['type'] == 'node' and (t.get('shop') or t.get('amenity') or t.get('healthcare') or t.get('office')) and lv[0] not in by:
            pts[lv[0]] = pts.get(lv[0], 0) + 1
    for q, n in sorted(pts.items()):
        it.notes.append(f'level {q:g}: {n} places mapped as points only, no rooms: not built')
    it.ways = ways
    # The shell's doors: entrances within 2.5 m of the outline, on a built level (their own, or the one they stand on).
    doors = []
    for o in sorted(it.d['openings'], key=lambda o: o['osm']):
        p = o['geometry']
        if ring.distance(p) > R['door_reach_m'] or o['tags'].get('railway') == 'subway_entrance':
            continue
        lv = [q for q in o['levels'] if q in by]
        if o['levels'] and not lv:
            continue
        if not lv:
            near = sorted({q for q in by if any(g.distance(p) < 3. for s, g in by[q]) or any(w.distance(p) < 3. for k, w in ways.get(q, []))})
            lv = near[:1] if len(near) == 1 else levels[:1] if len(levels) == 1 else []
        if not lv:
            continue
        s = nearest_points(ring, p)[0]
        d = ring.project(s)
        a, b = ring.interpolate(d - .5 if d >= .5 else d), ring.interpolate(d + .5 if d + .5 <= ring.length else d)
        t = unit(a.coords[0], b.coords[0])
        n = np.array([t[1], -t[0]])
        c = np.asarray(s.coords[0])
        if it.outline.contains(Point(c + n * .3)):
            n = -n                                                    # outward
        doors.append({'osm': o['osm'], 'tags': o['tags'], 'level': lv[0], 'at': c, 'along': t, 'out': n,
                      'ground': float(it.H(*(c + n * 1.2))), 'step_free': step_free(o['tags']), 'main': o['tags'].get('entrance') == 'main',
                      'closed': str(o['tags'].get('access') or '') in indoor.RESTRICTED})
    it.doors = doors
    # Heights: the street at each level's doors, then the mapped stairs, then a storey.
    fb = sh['facade_base_m']
    z, why = {}, {}
    for q in levels:
        ds = sorted([d for d in doors if d['level'] == q and not d['closed']], key=lambda d: (d['ground'], d['osm']))
        groups = []
        for d in ds:
            if groups and d['ground'] - groups[-1][0]['ground'] <= R['door_ground_m']:
                groups[-1].append(d)
            else:
                groups.append([d])
        if not groups:
            continue
        med = lambda G: float(np.median([d['ground'] for d in G]))
        best = max(groups, key=lambda G: (any(d['step_free'] for d in G), any(d['main'] for d in G), len(G), -abs(med(G) - fb) if fb is not None else 0.))
        z[q] = med(best)
        lead = next((d for d in best if d['step_free']), None) or next((d for d in best if d['main']), None)
        why[q] = ((f"the street at its step-free door {lead['osm']}" if lead['step_free'] else f"the street at its main entrance {lead['osm']}") if lead
                  else f"the street at {len(best)} of its doors ({', '.join(d['osm'] for d in best)})") + \
            ' (USGS 3DEP elevation grid 1.2 m outside)' + (f"; the shell's facade rises from {fb:.2f} m" if fb is not None else '')
    if not z and levels:
        q0 = min(levels, key=lambda q: (abs(q), q))
        z[q0] = fb if fb is not None else float(it.H(*it.outline.representative_point().coords[0]))
        why[q0] = "the shell's facade base (no door gives the street)" if fb is not None else 'the ground at the outline (no door, no facade base)'
    rows = sh['window_rows_m']
    gap = float(np.median(np.diff(rows))) if len(rows) > 1 else None
    storey = gap if gap is not None and 2.6 <= gap <= 6. else R['storey_m']
    conns = [c for c in it.d['connectors'] if len(c['levels']) == 2 and set(c['levels']) <= set(levels) and c['geometry'].geom_type == 'LineString']
    grew = True
    while grew:
        grew = False
        for c in conns:
            lo, hi = c['levels']
            r, w = build.rise_estimate(c)
            if (lo in z) != (hi in z):
                if lo in z:
                    z[hi] = z[lo] + r; why[hi] = f"{r:.2f} m above level {lo:g} by {c['osm']}"
                else:
                    z[lo] = z[hi] - r; why[lo] = f"{r:.2f} m below level {hi:g} by {c['osm']}"
                grew = True
    for q in levels:
        if q not in z:
            ref = min(z, key=lambda k: (abs(k - q), k))
            z[q] = z[ref] + storey * (q - ref)
            why[q] = f"a storey ({storey:.2f} m, {'the shell' + chr(39) + 's window rows' if storey == gap else 'rule'}) from level {ref:g}"
    it.z, it.level_sources, it.open_levels = {q: z[q] for q in levels}, {q: why[q] for q in levels}, set()
    for d in doors:                                # a door opens where the street outside is within 0.35 m of its floor
        d['opens'] = not d['closed'] and d['tags'].get('door') != 'overhead' and abs(d['ground'] - it.z[d['level']]) <= R['door_ground_m']
    it.street_level = None                         # no level here is the street: every built level is inside the shell
    up = sorted(q for q in levels if any(d['level'] == q for d in doors))
    it.level_names = {q: ('street level' if q in up else 'upper floor' if q > (up[0] if up else levels[0]) else 'lower floor') for q in levels}
    # Spaces: the mapped rooms (an overlap goes to the first by OSM key), closed indoor areas, the concourse between.
    it.space, it.dropped = [], []
    for q in levels:
        z0 = it.z[q]
        recs, taken = [], None
        for s, g in by[q]:
            if taken is not None:
                g = unary_union([p for p in polygons(g.difference(taken)) if p.area > .5])
            if g.is_empty or g.area < 2.:
                continue
            taken = g if taken is None else taken.union(g)
            u = use(s['tags'], getattr(it, 'building', {}), g.area) if s['kind'] == 'room' else 'concourse'
            kind = 'hall' if u == 'hall' else s['kind']                # a lobby, a waiting hall: open to the concourse
            recs.append({'id': s['osm'], 'level': q, 'kind': kind, 'access': s['tags'].get('access'), 'amenity': s['tags'].get('amenity'),
                         'use': u, 'geometry': g, 'floor_m': z0, 'ceiling_m': ceiling(it, q, kind)})
        for k, g, t in yes.get(q, []):
            if str(t.get('access') or '') not in indoor.RESTRICTED:
                continue
            g = g.intersection(zone)
            g = unary_union([p for p in polygons(g.difference(taken) if taken is not None else g) if p.area > .5])
            if g.is_empty or g.area < 2.:
                continue
            taken = g if taken is None else taken.union(g)
            recs.append({'id': k, 'level': q, 'kind': 'room', 'access': t.get('access'), 'amenity': None, 'use': 'closed', 'geometry': g,
                         'floor_m': z0, 'ceiling_m': ceiling(it, q, 'room')})
        rest = zone.difference(taken.buffer(.02, join_style='mitre')) if taken is not None else zone
        rest = rest.buffer(-.05, join_style='mitre').buffer(.05, join_style='mitre')
        wq = [g for k, g in ways.get(q, [])]
        dq = [Point(d['at']) for d in doors if d['level'] == q and d['opens']]
        rooms = [r for r in recs if r['kind'] == 'room']
        k = 0
        for p in sorted(polygons(rest), key=lambda p: (-round(p.area, 3), round(p.centroid.x, 3))):
            if p.area < R['sliver_m'][1] or p.buffer(-R['sliver_m'][0] / 2).is_empty:
                shared = lambda r: r['geometry'].boundary.intersection(p.buffer(.08)).length
                nb = max(rooms, key=shared, default=None)
                if nb is not None and shared(nb) > .3:
                    nb['geometry'] = unary_union([nb['geometry'], p.buffer(.1, join_style='mitre')]).intersection(zone).difference(
                        unary_union([r['geometry'] for r in recs if r is not nb]))
                    nb['geometry'] = unary_union([g for g in polygons(nb['geometry']) if g.area > .5])
                else:
                    it.dropped.append(round(p.area, 1))
                continue
            if any(w.intersects(p) for w in wq) or any(d.distance(p) < it.inset + .5 for d in dq):
                recs.append({'id': f'rule/concourse-{q:g}-{k}', 'level': q, 'kind': 'hall', 'access': None, 'amenity': None, 'use': 'concourse',
                             'geometry': p, 'floor_m': z0, 'ceiling_m': ceiling(it, q, 'hall'),
                             'source': 'rule: the floor between the mapped rooms where the indoor ways run (the concourse)'})
                k += 1
            else:
                it.dropped.append(round(p.area, 1))
        it.space += recs
    if it.dropped:
        it.notes.append(f"floor between rooms that no indoor way or open door reaches (a vestibule behind closed doors), left closed behind the walls: {len(it.dropped)} pieces, "
                        f"{sum(it.dropped):.0f} m2")
    it.floor = {q: unary_union([s['geometry'] for s in it.space if s['level'] == q]).buffer(.02, join_style='mitre').buffer(-.02, join_style='mitre')
                for q in levels}
    it.mapped_floor, it.spans, it.fills = dict(it.floor), {}, {}
    it.trackbeds, it.tunnel_ends, it.holes, it.columns = {}, {}, {}, {}
    it.obstacles = {q: [] for q in levels}
    it.ceiling_z = lambda q: max(s['ceiling_m'] for s in it.space if s['level'] == q)
    connectors(it)


def ceiling(it, q, kind):
    """A space's ceiling: the rule height (the concourse's, a room's), under the next level's slab or 0.9 m under the
    shell's roof, whichever is lower."""
    R = MALL
    h = R['ceiling_m']['room' if kind == 'room' else 'concourse']
    above = [it.z[k] for k in it.z if k > q]
    lim = min(above) - it.rules['slab_m'] if above else (it.shell['roof_m'] - R['roof_structure_m'] if it.shell['roof_m'] is not None else None)
    return it.z[q] + (min(h, lim - it.z[q]) if lim is not None else h)


def connectors(it):
    """Stairs and escalators between two built levels (as at a station, built.build_connectors); lifts: a car between
    the built levels they serve, or a closed lift where they serve one; stairs within a level and to levels not built are
    left out, and said so."""
    import build
    it.conn, lifts, skipped = [], [], []
    for c in sorted(it.d['connectors'], key=lambda c: c['osm']):
        g, lv = c['geometry'], c['levels']
        stops = [q for q in lv if q in it.z]
        if g.geom_type != 'LineString' or c['tags'].get('highway') == 'elevator' or c['tags'].get('building') == 'elevator':
            centre = g.centroid if g.geom_type != 'Point' else g
            if stops and it.zone.buffer(1.).contains(centre):
                lifts.append((c, centre, stops))
            continue
        if not stops or not it.zone.intersects(g):
            continue
        if len(lv) != 2 or len(stops) != 2:
            skipped.append(f"{c['osm']} ({'within level ' + format(stops[0], 'g') if len(lv) < 2 else 'to a level not built'})")
            continue
        bot, top = lv
        a, b = build.straight(g)
        inc = c['tags'].get('incline')
        if inc == 'up':
            a, b = b, a
        elif inc != 'down' and it.floor[top].distance(Point(b)) < it.floor[top].distance(Point(a)):
            a, b = b, a
        zt, zb = it.z[top], it.z[bot]
        if zt - zb < .3:
            skipped.append(f"{c['osm']} (levels {bot:g} and {top:g} stand {zt - zb:.2f} m apart)")
            continue
        esc = 'conveying' in c['tags']
        wd = c['tags'].get('width', '')
        width = float(wd) if str(wd).replace('.', '', 1).isdigit() else (it.rules['escalator_width_m'] if esc else it.rules['stair_width_m'])
        it.conn.append({'kind': 'escalator' if esc else 'stairs', 'src': c, 'levels': [bot, top], 'top': np.asarray(a), 'down': unit(a, b),
                        'mapped_run_m': float(np.hypot(*(np.asarray(b) - np.asarray(a)))), 'z_top': zt, 'z_bot': zb, 'width': width})
    if skipped:
        it.notes.append('stairs left out (each level is one flat floor): ' + ', '.join(skipped))
    it.build_connectors()
    it.landings()
    it.lifts, it.closed_lifts, seen = [], [], []
    S = MALL['lift_m']
    for c, centre, stops in lifts:
        if any(centre.distance(o) < 6 for o in seen):
            continue
        seen.append(centre)
        g = c['geometry']
        shaft = g.intersection(it.zone) if g.geom_type in ('Polygon', 'MultiPolygon') and g.area >= 2. else \
            box(centre.x - S / 2, centre.y - S / 2, centre.x + S / 2, centre.y + S / 2)
        rec = {'id': c['osm'], 'levels': stops, 'shaft': shaft, 'centre': centre}
        (it.lifts if len(stops) >= 2 else it.closed_lifts).append(rec)


# ---------------------------------------------------------------------------------------------------------- doors
def entries(it):
    """The shell's doors on each level: opened (a host_opening for the game to cut in the shell's wall and plinth) where
    the street outside is within 0.35 m of the floor, one per 3 m; closed (listed with why) where it is not, or where the
    map closes them; and closed doors where an indoor way runs on through the outline into a neighbouring building."""
    R = MALL
    W, Hh = R['door_m']
    it.entry_points = {q: [] for q in it.z}
    it.closed_doors, it.neighbour_doors = [], []
    for d in it.doors:
        q = d['level']
        z0 = it.z[q]
        off = d['ground'] - z0
        if not d['opens']:
            it.closed_doors.append({'source': d['osm'], 'level': q, 'street_m': round(d['ground'], 2), 'floor_m': round(z0, 2), 'at': d['at'], 'along': d['along'], 'out': d['out'],
                                    'leaves': 'steel' if d['tags'].get('door') == 'overhead' else 'glass', 'near': abs(off) <= 1.,
                                    'why': f"access={d['tags'].get('access')}" if d['closed'] else 'an overhead (roll-up) door' if d['tags'].get('door') == 'overhead' else
                                    f"the street outside is {off:+.2f} m off the floor and the map gives no stair to it"})
            continue
        if any(np.hypot(*(np.asarray(e['at']) - d['at'])) < 3. for e in it.entry_points[q]):
            continue
        c, t, n = d['at'], d['along'], d['out']
        e = {'id': d['osm'].replace('/', '-'), 'kind': 'door', 'level': q, 'outside': [*(c + n * 1.2), d['ground']],
             'inside': [*(c - n * (it.inset + 1.)), z0], 'width': W, 'source': d['osm'], 'at': c, 'along': t, 'out': n}
        it.entry_points[q].append(e)
        cut = Polygon([c + n * .4 - t * (W / 2 + .05), c + n * .4 + t * (W / 2 + .05), c - n * (it.inset + .05) + t * (W / 2 + .05),
                       c - n * (it.inset + .05) - t * (W / 2 + .05)])
        it.cuts.append({'type': 'Feature', 'geometry': mapping(cut), 'properties': {
            'id': e['id'], 'kind': 'host_opening', 'host_part': 'door', 'sill_m': round(z0, 2), 'top_m': round(z0 + Hh, 2),
            'wall_thickness_m': round(it.inset + .45, 2),
            'note': "the shell's wall and plinth at a mapped door, opened for the cat (the shell's doors are drawn closed)", 'source': d['osm']}})
    ring = ring_of(it.outline)
    for q, ws in sorted(it.ways.items()):
        if q not in it.z:
            continue
        for k, w in ws:
            x = w.intersection(ring)
            for p in [x] if x.geom_type == 'Point' else list(getattr(x, 'geoms', [])) if not x.is_empty else []:
                if p.geom_type != 'Point' or any(np.hypot(*(np.asarray(d['at']) - p.coords[0])) < 4. for d in it.doors if d['level'] == q):
                    continue
                if any(np.hypot(*(np.asarray(d['at']) - p.coords[0])) < 3. for d in it.neighbour_doors):
                    continue
                if not it.floor[q].buffer(it.inset + .3).contains(p):
                    continue
                s = ring.project(p)
                t = unit(ring.interpolate(max(0., s - .5)).coords[0], ring.interpolate(min(ring.length, s + .5)).coords[0])
                n = np.array([t[1], -t[0]])
                c = np.asarray(p.coords[0])
                if it.outline.contains(Point(c + n * .3)):
                    n = -n
                it.neighbour_doors.append({'source': k, 'level': q, 'at': c, 'along': t, 'out': n, 'leaves': 'frame', 'near': True})
    if it.closed_doors:
        it.notes.append('doors left closed: ' + ', '.join(f"{d['source']} ({d['why']})" for d in it.closed_doors))
    if it.neighbour_doors:
        it.notes.append('closed doors where an indoor way runs on into a neighbouring building (not modelled): ' +
                        ', '.join(d['source'] for d in it.neighbour_doors))
    opened = [e for es in it.entry_points.values() for e in es]
    it.street_m = float(np.median([e['outside'][2] for e in opened])) if opened else it.z[min(it.z, key=abs)]
    return opened


# ---------------------------------------------------------------------------------------------------------- build
def build(it):
    """Floors, walls and ceilings per level; the doors in the walls; the shop fronts; lights; the shops' fittings; the
    fountain, lifts and benches."""
    W = it.rules['wall_m']
    for q in sorted(it.floor):
        z0 = it.z[q]
        sp = [s for s in it.space if s['level'] == q]
        fl = it.floor[q]
        zc = max(s['ceiling_m'] for s in sp)
        holes = unary_union(it.holes.get(q, [])) if it.holes.get(q) else None
        ch = unary_union(it.holes.get(('ceiling', q), [])) if it.holes.get(('ceiling', q)) else None
        for s in sp:
            g = s['geometry'] if holes is None else s['geometry'].difference(holes)
            mat = 'floor_terrazzo' if s['kind'] != 'room' else 'shop_floor'
            for m in (it.visual, it.lod1):
                m.horizontal(mat, g, z0, True)
            it.walk.horizontal(mat, g, z0, True)
            it.coll.horizontal(mat, g, z0, True)
            cg = s['geometry'] if ch is None else s['geometry'].difference(ch)
            for m in (it.visual, it.lod1, it.coll):
                m.horizontal('ceiling', cg, s['ceiling_m'], False)
            it.features.append({'type': 'Feature', 'geometry': mapping(s['geometry']), 'properties': {
                'feature': 'space', 'id': s['id'], 'level': q, 'kind': s['kind'], 'use': s['use'], 'floor_m': round(z0, 2),
                'ceiling_m': round(s['ceiling_m'], 2), **({'access': s['access']} if s.get('access') else {}), 'source': s.get('source', s['id'])}})
        # The perimeter wall inside the shell's, open at the doors (closed doors too, where the street is within 1 m of the
        # floor and the floor reaches them: their leaves stand in the opening); a dark skirting at its foot.
        band = fl.buffer(W, join_style='mitre').difference(fl)
        shut = [d for d in it.closed_doors + it.neighbour_doors if d['level'] == q and d['near'] and fl.buffer(W + .3).contains(Point(door_mid(it, d)))]
        cut = it.openings_at(q, fl)
        if shut:
            cut = unary_union(([cut] if cut is not None else []) + [fitout.rect(door_mid(it, d), d['along'], MALL['door_m'][0] + .1, W + .1) for d in shut])
        wall = band.difference(cut) if cut is not None else band
        for m in (it.visual, it.lod1, it.coll):
            m.prism('wall_plaster', wall, z0, zc)
        it.obstacles[q].append(wall)
        if cut is not None:
            lintel = band.intersection(cut)
            for m in (it.visual, it.lod1, it.coll):
                m.prism('wall_plaster', lintel, z0 + MALL['door_m'][1], zc)
        skirt = fl.difference(fl.buffer(-.02, join_style='mitre'))
        if cut is not None:
            skirt = skirt.difference(cut.buffer(.1))
        it.visual.prism('wall_base', skirt, z0, z0 + .12, bottom=False)
        for e in it.entry_points.get(q, []):
            door_frame(it, e, z0, zc, open_=True)
        for d in shut:
            door_frame(it, d, z0, zc, open_=False)
        it.barriers(q, z0, zc)
    fronts(it)
    lights(it)
    interiors(it)
    fittings(it)


def door_mid(it, e):
    """A door's middle in the perimeter wall: on the wall's centre line, square in from where it meets the outline."""
    return np.asarray(e['at']) - np.asarray(e['out']) * (it.inset - it.rules['wall_m'] / 2)


def door_frame(it, e, z0, zc, open_=True):
    """A pair of doors in the perimeter wall at a shell's door: bronze jambs and head; open (the leaves slid into the
    wall), or closed: the leaves in the opening (glass; steel for a roll-up door; dark steel into a neighbouring
    building), in collision."""
    W, Hh = MALL['door_m']
    t = np.asarray(e['along'])
    mid = door_mid(it, e)
    for sx in (-1, 1):
        fitout.box3(it.visual, 'frame_bronze', mid + t * sx * (W / 2 + .04), t, .08, it.rules['wall_m'] + .04, z0, z0 + Hh)
    fitout.box3(it.visual, 'frame_bronze', mid, t, W + .16, it.rules['wall_m'] + .04, z0 + Hh, z0 + Hh + .08)
    if open_:
        return
    leaf = e.get('leaves', 'glass')
    for m in (it.visual, it.lod1):
        fitout.box3(m, leaf, mid, t, W, .03 if leaf == 'glass' else .05, z0 + .05, z0 + Hh)
    if leaf != 'steel':
        fitout.box3(it.visual, 'frame_bronze', mid, t, .06, .07, z0 + .05, z0 + Hh)
    for zz in (z0, z0 + Hh - .08):
        fitout.box3(it.visual, 'frame_bronze', mid, t, W, .07, zz, zz + .08)
    g = fitout.rect(mid, t, W + .1, it.rules['wall_m'])
    it.coll.prism(leaf, g, z0, z0 + Hh)
    it.obstacles[e['level']].append(g)


def front_lines(r, o):
    """The lines a room shares with a space beside it."""
    return [p for p in hall.lines(r['geometry'].boundary.intersection(o['geometry'].buffer(.3))) if p.length >= .5]


def fronts(it):
    """Shop fronts where a room meets the concourse (or a mapped corridor or hall): one door per room, where the map
    puts an entrance on its front, else in the middle of its longest front piece; plaster partitions between rooms."""
    F = MALL['front_m']
    for q in sorted(it.floor):
        z0 = it.z[q]
        sp = [s for s in it.space if s['level'] == q]
        open_ = [s for s in sp if s['kind'] != 'room']
        rooms = [s for s in sp if s['kind'] == 'room']
        marks = [o['geometry'] for o in it.d['openings'] if q in o['levels'] and not any(o['osm'] == d['osm'] for d in it.doors)]
        for r in rooms:
            for o in rooms:
                if o is not r and r['id'] < o['id']:
                    for part in front_lines(r, o):
                        band = strip(shapely.simplify(part, .05), F['partition'])
                        for m in (it.visual, it.lod1, it.coll):
                            m.prism('wall_plaster', band, z0, max(r['ceiling_m'], o['ceiling_m']))
                        it.obstacles[q].append(band)
            segs = []
            for o in open_:
                for part in front_lines(r, o):
                    for a, b, L, d in hall.segments(part, .4):
                        segs.append((a, b, L, d, o))
            if not segs:
                continue
            # The door: at a mapped entrance within 0.8 m of a front piece long enough, else the longest piece's middle.
            dw = F['door'][0] if r['use'] not in ('toilets', 'closed', 'room') else F['closed_door'][0]
            door = None
            for p in sorted(marks, key=lambda p: (round(p.x, 3), round(p.y, 3))):
                for k, (a, b, L, d, o) in enumerate(segs):
                    s = float(np.dot(np.asarray(p.coords[0]) - a, d))
                    if L >= dw + .3 and -.2 <= s <= L + .2 and abs(float(d[0] * (p.y - a[1]) - d[1] * (p.x - a[0]))) < .8:
                        door = (k, min(max(s, dw / 2 + .1), L - dw / 2 - .1), 'mapped')
                        break
                if door:
                    break
            if door is None:
                k = max(range(len(segs)), key=lambda k: segs[k][2])
                if segs[k][2] >= dw + .3:
                    door = (k, segs[k][2] / 2, 'rule')
            for k, (a, b, L, d, o) in enumerate(segs):
                w = np.array([-d[1], d[0]])
                into = w if r['geometry'].distance(Point(a + d * L / 2 + w * .4)) < r['geometry'].distance(Point(a + d * L / 2 - w * .4)) else -w
                front(it, q, r, o, a, d, into, L, door[1] if door and door[0] == k else None)
            if door:
                a, b, L, d, o = segs[door[0]]
                p = a + d * door[1]
                it.features.append({'type': 'Feature', 'geometry': mapping(Point(p)), 'properties': {
                    'feature': 'opening', 'kind': 'door', 'level': q, 'clear_width_m': dw, 'room': r['id'],
                    'clear_height_m': F['door'][1] if r['use'] not in ('toilets', 'closed', 'room') else F['closed_door'][1],
                    **({'shut': True} if r['use'] == 'closed' else {}),
                    'source': 'the mapped entrance on its front' if door[2] == 'mapped' else 'rule: one door per room, in the middle of its longest front'}})


def front(it, q, r, o, a, d, into, L, door_s):
    """One straight piece of a front, in its wall's middle plane (into: toward the room). Glazed (shops, food, arcades,
    vacant rooms): a dark base, glass between bronze mullions to 3.0 m, the door's gap open with glass over its head;
    plaster with a door (toilets, plain rooms; a closed room's door shut). Above: a fascia to the concourse's ceiling with a framed
    blank board where the piece is long enough."""
    F = MALL['front_m']
    z0 = it.z[q]
    zc_room, zc_open = r['ceiling_m'], o['ceiling_m']
    top = min(z0 + F['top'], zc_room - .15)
    P = lambda x, off=0.: a + d * x + into * off
    glazed = r['use'] not in ('toilets', 'closed', 'room')
    dw = F['door'][0] if glazed else F['closed_door'][0]
    dh = min(z0 + (F['door'][1] if glazed else F['closed_door'][1]), top - .05)
    gap = (door_s - dw / 2, door_s + dw / 2) if door_s is not None else None
    parts = [(0., L)] if gap is None else [(x0, x1) for x0, x1 in ((0., gap[0]), (gap[1], L)) if x1 - x0 > .05]

    def solid(mat, x0, x1, zl, zh, depth, off=0., ms=None, coll=True):
        c = P((x0 + x1) / 2, off)
        for m in ms or (it.visual,):
            fitout.box3(m, mat, c, d, x1 - x0, depth, zl, zh)
        if coll:
            g = fitout.rect(c, d, x1 - x0, depth)
            it.coll.prism(mat, g, zl, zh)
            if zl < z0 + .3:
                it.obstacles[q].append(g)
    if glazed:
        for x0, x1 in parts:
            solid('shop_base', x0, x1, z0, z0 + F['base'], .12, coll=False)
            for m in (it.visual, it.lod1):
                fitout.box3(m, 'glass', P((x0 + x1) / 2), d, x1 - x0, .02, z0 + F['base'], top)
            g = fitout.rect(P((x0 + x1) / 2), d, x1 - x0, .12)
            it.coll.prism('glass', g, z0, top)
            it.obstacles[q].append(g)
            for x in np.linspace(x0, x1, max(2, int(math.ceil((x1 - x0) / F['mullion_pitch'])) + 1)):
                fitout.box3(it.visual, 'frame_bronze', P(x), d, .06, .10, z0 + F['base'], top)
            fitout.box3(it.visual, 'frame_bronze', P((x0 + x1) / 2), d, x1 - x0, .10, z0 + F['base'], z0 + F['base'] + .06)
        if gap:
            for x in gap:
                fitout.box3(it.visual, 'frame_bronze', P(x), d, .08, .12, z0, dh)
            fitout.box3(it.visual, 'frame_bronze', P(door_s), d, dw + .08, .12, dh, dh + .08)
            if top - dh > .2:
                for m in (it.visual, it.lod1):
                    fitout.box3(m, 'glass', P(door_s), d, dw, .02, dh + .08, top)
    else:
        for x0, x1 in parts:
            solid('wall_plaster', x0, x1, z0, top, .14, ms=(it.visual, it.lod1))
        if gap:
            solid('wall_plaster', gap[0], gap[1], dh, top, .14, ms=(it.visual, it.lod1), coll=False)
            for x in gap:
                fitout.box3(it.visual, 'frame', P(x), d, .06, .18, z0, dh)
            if r['use'] == 'closed':
                solid('timber', gap[0] + .03, gap[1] - .03, z0, dh - .02, .05, ms=(it.visual, it.lod1))
    # The fascia over the front to the concourse's ceiling, and a framed blank board on it (no names).
    if zc_open - top > .05:
        for m in (it.visual, it.lod1, it.coll):
            fitout.box3(m, 'shop_fascia', P(L / 2), d, L, F['fascia'], top, zc_open)
    bw, _, b0, b1 = F['board']
    bw = min(bw, F['board'][1] * L)
    if glazed and bw > .8 and zc_open - z0 >= b1 + .1:
        fitout.box3(it.visual, 'frame', P(L / 2, -(F['fascia'] / 2 + .025)), d, bw, .05, z0 + b0, z0 + b1)
        fitout.box3(it.visual, 'sign_blank', P(L / 2, -(F['fascia'] / 2 + .051)), d, bw - .06, .002, z0 + b0 + .03, z0 + b1 - .03)


def lights(it):
    """Linear luminaires along the mapped indoor ways over the concourse (3.6 m runs, 1.2 m apart; along a concourse
    piece's long axis where no way runs); pendants in the rooms, on a 3.6 m grid in the larger ones (six at most)."""
    import build
    Lm = MALL['light_m']
    for s in it.space:
        q, g = s['level'], s['geometry']
        if s['kind'] != 'room':
            runs = []
            for k, w in it.ways.get(q, []):
                x = w.intersection(g.buffer(-1.2))
                for part in hall.lines(x):
                    s0 = 0.
                    while s0 + Lm['run'] <= part.length + 1e-6:
                        runs.append(substring(part, s0, s0 + Lm['run']))
                        s0 += Lm['run'] + Lm['gap']
            if not runs:
                it.space_lights(s, s['ceiling_m'])
                continue
            for n, line in enumerate(runs):
                zl = fitout.luminaire(it, line, s['ceiling_m'], beams_below=False)
                (x0, y0), (x1, y1) = line.coords[0], line.coords[-1]
                it.lights.append({'id': f"{s['id']}-line{n}", 'kind': 'ceiling_line', 'space': s['id'], 'from_enu_m': [round(x0, 2), round(y0, 2), round(zl, 2)],
                                  'to_enu_m': [round(x1, 2), round(y1, 2), round(zl, 2)], 'direction': [0, 0, -1], 'intensity': 'medium',
                                  'colour_temperature_k': 3500})
            continue
        if s['use'] == 'closed':
            continue
        c, u, L, Wd = build.oriented_axes(g)
        w = np.array([-u[1], u[0]])
        p_ = Lm['room_pitch']
        pts = [c + u * i * p_ + w * j * p_ for i in range(-int(L / 2 / p_), int(L / 2 / p_) + 1) for j in range(-int(Wd / 2 / p_), int(Wd / 2 / p_) + 1)]
        pts = [p for p in pts if g.buffer(-.8).contains(Point(p))][:6] if g.area >= 30 else []
        pts = pts or [np.asarray(g.representative_point().coords[0])]
        for k, p in enumerate(pts):
            zl = fitout.pendant(it, (p[0], p[1]), s['ceiling_m'])
            it.lights.append({'id': f"{s['id']}-pendant{'' if k == 0 else k}", 'kind': 'pendant', 'space': s['id'],
                              'at_enu_m': [round(p[0], 2), round(p[1], 2), round(zl, 2)], 'direction': [0, 0, -1], 'intensity': 'medium',
                              'colour_temperature_k': 3000})


def interiors(it):
    """What each room shows through its glass: a shop shelving along its longest wall (and its second above 40 m2) and a
    counter by its door; cafes and restaurants a counter at the back and tables on a 2.2 m grid (eight at most); an
    arcade machines along its walls; toilets, closed, vacant and plain rooms nothing."""
    import build
    count = {'shelf_units': 0, 'counters': 0, 'cafe_tables': 0, 'machines': 0}
    for s in it.space:
        if s['kind'] != 'room' or s['use'] in ('toilets', 'closed', 'vacant', 'room') or s['geometry'].area < 4.:
            continue
        q, g, z0 = s['level'], s['geometry'], s['floor_m']
        open_ = unary_union([o['geometry'] for o in it.space if o['level'] == q and o['kind'] != 'room'])
        seed = zlib.crc32(s['id'].encode())
        walls = []
        for a, b, L, d in hall.segments(g.exterior if g.geom_type == 'Polygon' else max(polygons(g), key=lambda p: p.area).exterior, 1.6):
            w = np.array([-d[1], d[0]])
            inward = w if g.contains(Point(a + d * L / 2 + w * .3)) else -w
            if open_.distance(Point(a + d * L / 2 - inward * .3)) < .2:
                continue                                              # a front
            walls.append((L, a, d, inward))
        walls.sort(key=lambda t: (-round(t[0], 3), round(t[1][0], 3)))
        free = g.buffer(-1.0)
        front_near = open_.buffer(1.6)
        c, u, Lr, Wr = build.oriented_axes(g)
        w = np.array([-u[1], u[0]])
        if s['use'] == 'arcade':
            M = MALL['machine_m']
            for L, a, d, inward in walls[:2]:
                n = int((L - .4) / (M[0] + .1))
                for k in range(n):
                    p = a + d * (.2 + (k + .5) * (M[0] + .1)) + inward * (M[1] / 2 + .05)
                    fitout.ticket_machine(it, p, inward, z0, width=M[0], depth=M[1], vis=it.props)
                    fp = fitout.rect(p, d, M[0], M[1])
                    it.coll.prism('machine', fp, z0, z0 + M[2])
                    it.obstacles[q].append(fp)
                    count['machines'] += 1
            continue
        used = []
        for L, a, d, inward in walls[:2 if g.area > 40 else 1] if s['use'] == 'shop' else walls[:1]:
            if s['use'] == 'food':
                break
            n = hall.shelving(it, a + d * .3, d, min(L - .6, 5 * hall.HALL['shelf_m'][2] + .2), inward, z0, seed + len(used), level=q)
            count['shelf_units'] += n
            if n:
                used.append(strip(LineString([a, a + d * L]), 1.4))
        for p in used:
            free = free.difference(p)
        # A counter: by the door in a shop (1.6 m, square to the front, 1.2 m in), at the back in a cafe or restaurant.
        Cl, Cw, Ch = MALL['counter_m']
        if s['use'] == 'food' and g.area >= 12:
            far = max((1, -1), key=lambda k: open_.distance(Point(c + w * k * Wr / 2)))
            ctr = fitout.rect(c + w * far * (Wr / 2 - 1.3), u, min(.6 * Lr, 6.), Cw).intersection(g.buffer(-.35))
        else:
            door = [f for f in it.features if f['properties'].get('feature') == 'opening' and f['properties'].get('room') == s['id']]
            ctr = None
            if door:
                p0 = np.asarray(door[0]['geometry']['coordinates'][:2])
                inside = nearest_points(free, Point(p0))[0] if not free.is_empty else None
                if inside is not None:
                    v = unit(p0, inside.coords[0]) if inside.distance(Point(p0)) > .05 else u
                    side = np.array([-v[1], v[0]])
                    ctr = fitout.rect(p0 + v * 1.6 + side * 1.6, v, Cl, Cw).intersection(g.buffer(-.35))
        for p in polygons(ctr) if ctr is not None and not ctr.is_empty else []:
            if p.area > .3:
                it.props.prism('counter_wood', p, z0, z0 + Ch - .04)
                it.props.prism('counter_top', p.buffer(.03, join_style='mitre'), z0 + Ch - .04, z0 + Ch)
                it.coll.prism('counter_wood', p, z0, z0 + Ch)
                it.obstacles[q].append(p)
                free = free.difference(p.buffer(1.0))
                count['counters'] += 1
        if s['use'] == 'food' and g.area >= 12:
            free = free.difference(front_near)
            pitch, placed = hall.HALL['bistro_m'][2], 0
            for i in range(-int(Lr / pitch), int(Lr / pitch) + 1):
                for j in range(-int(Wr / pitch), int(Wr / pitch) + 1):
                    p = c + u * i * pitch + w * j * pitch
                    if placed < 8 and free.contains(Point(p).buffer(.95, 8)):
                        hall.bistro(it, p, z0, seed + placed, level=q)
                        placed += 1
            count['cafe_tables'] += placed
    it.fit_counts = count


def fittings(it):
    """The mapped fountain (a stone basin 0.45 m high, water 0.35 m up), the lifts (a car between built levels, or a
    closed lift: a shaft with its doors to the concourse), the mapped fittings, and benches (street-library assets): on
    the mapped ways where the concourse is 5.2 m wide or more, every 14 m; in a hall of 100 m2 or more (a station's
    waiting hall), rows along it every 6 m, two rows where it is 12 m wide, twelve at most."""
    Fm = MALL['fountain_m']
    for e in sorted(getattr(it, 'elements', []), key=lambda e: (e['type'], e['id'])):
        t = e.get('tags', {})
        lv = indoor.levels(t.get('level'))
        if t.get('amenity') != 'fountain' or not lv or lv[0] not in it.z:
            continue
        g = indoor.geometry(e)
        if g is None or g.geom_type not in ('Polygon', 'MultiPolygon') or not it.floor[lv[0]].intersects(g):
            continue
        q, z0 = lv[0], it.z[lv[0]]
        g = g.intersection(it.floor[q])
        inner = g.buffer(-Fm['kerb'], join_style='mitre')
        kerb = g.difference(inner) if not inner.is_empty else g
        for m in (it.visual, it.lod1, it.coll):
            m.prism('pond_coping', kerb, z0, z0 + Fm['height'])
        if not inner.is_empty:
            it.visual.sides('pond_liner', inner, z0 + .05, z0 + Fm['height'], outward=False)
            for m in (it.visual, it.lod1):
                m.horizontal('water', inner, z0 + Fm['water'], True)
            it.coll.horizontal('water', inner, z0 + Fm['water'], True)
            p = inner.representative_point()
            it.visual.cylinder('pond_coping', (p.x, p.y), .22, z0, z0 + .75, 16, top=True)
        it.obstacles[q].append(g)
        it.features.append({'type': 'Feature', 'geometry': mapping(g), 'properties': {
            'feature': 'fitting', 'kind': 'fountain', 'level': q, 'height_m': Fm['height'], 'source': f"{e['type']}/{e['id']}"}})
    for l in it.lifts:
        zq = {q: it.z[q] for q in l['levels']}
        zb, zt = min(zq.values()), max(zq.values())
        band = l['shaft'].buffer(.2, join_style='mitre').difference(l['shaft'])
        for m in (it.visual, it.lod1, it.coll):
            m.prism('steel', band, zb, zt + 3.0)
        car = l['shaft'].buffer(-.15)
        it.walk.horizontal('steel', car, zb, True)
        for m in (it.visual, it.lod1, it.coll):
            m.prism('steel', car, zb - .2, zb)
        it.features.append({'type': 'Feature', 'geometry': mapping(l['shaft']), 'properties': {
            'feature': 'connector', 'kind': 'lift', 'levels': l['levels'], 'bottom_m': round(zb, 2), 'top_m': round(zt, 2), 'source': l['id'],
            'note': 'The car waits at the lowest level; a door at each level; the game moves it.'}})
    for l in it.closed_lifts:
        q = l['levels'][0]
        z0 = it.z[q]
        sh = l['shaft'].intersection(it.floor[q].buffer(.5))
        if sh.is_empty:
            continue
        zc = max(s['ceiling_m'] for s in it.space if s['level'] == q)
        for m in (it.visual, it.lod1, it.coll):
            m.prism('wall_plaster', sh, z0, zc)
        # its doors: brushed steel on the side facing the concourse
        conc = unary_union([s['geometry'] for s in it.space if s['level'] == q and s['kind'] != 'room'])
        for a, b, L, d in hall.segments(sh.exterior if sh.geom_type == 'Polygon' else max(polygons(sh), key=lambda p: p.area).exterior, 1.2):
            w = np.array([-d[1], d[0]])
            out = w if not sh.contains(Point(a + d * L / 2 + w * .2)) else -w
            if conc.distance(Point(a + d * L / 2 + out * .3)) < .05:
                fitout.box3(it.visual, 'steel', a + d * L / 2 + out * .02, d, min(1.1, L - .2), .04, z0, z0 + 2.1)
                fitout.box3(it.visual, 'frame', a + d * L / 2 + out * .03, d, min(1.1, L - .2) + .12, .05, z0 + 2.1, z0 + 2.2)
                break
        it.obstacles[q].append(sh)
        it.features.append({'type': 'Feature', 'geometry': mapping(sh), 'properties': {
            'feature': 'connector', 'kind': 'lift', 'levels': l['levels'], 'closed': True, 'source': l['id'],
            'note': 'A lift whose other levels are not built: its doors stay shut.'}})
    it.fittings()
    B = MALL['bench_m']
    placed = []
    for s in it.space:
        if s['kind'] == 'room':
            continue
        q, z0 = s['level'], s['floor_m']
        room = s['geometry'].buffer(-B['clear'])
        if room.is_empty:
            continue
        busy = unary_union([o for o in it.obstacles[q]] + [Point(e['inside'][:2]).buffer(4.) for e in it.entry_points.get(q, [])])
        for k, w in it.ways.get(q, []):
            for part in hall.lines(w.intersection(room)):
                for x in np.arange(B['pitch'] / 2, part.length, B['pitch']):
                    p = part.interpolate(x)
                    if busy.distance(p) < 2. or any(p.distance(o) < B['pitch'] * .6 for o in placed):
                        continue
                    a, b = part.interpolate(max(0., x - .5)), part.interpolate(min(part.length, x + .5))
                    yaw = math.degrees(math.atan2(b.y - a.y, b.x - a.x))
                    it.instances.append({'library': 'street', 'asset': 'bench', 'position_enu_m': [round(p.x, 3), round(p.y, 3), round(z0, 3)],
                                         'yaw_degrees_enu': round(yaw, 2)})
                    it.obstacles[q].append(p.buffer(.9))
                    placed.append(p)
    import build
    for s in it.space:
        if s['use'] != 'hall' or s['geometry'].area < 100.:
            continue
        q, z0, g = s['level'], s['floor_m'], s['geometry']
        room = g.buffer(-B['clear'])
        busy = unary_union([o for o in it.obstacles[q]] + [Point(e['inside'][:2]).buffer(4.) for e in it.entry_points.get(q, [])])
        c, u, L, Wd = build.oriented_axes(g)
        w = np.array([-u[1], u[0]])
        yaw = round(math.degrees(math.atan2(u[1], u[0])), 2)
        n = 0
        for i in range(-int(L / 2 / B['hall_pitch']), int(L / 2 / B['hall_pitch']) + 1):
            for j in ((-1, 1) if Wd >= 12. else (0,)):
                p = Point(c + u * i * B['hall_pitch'] + w * j * Wd / 4)
                if n >= B['hall_most'] or not room.contains(p) or busy.distance(p) < 2.:
                    continue
                it.instances.append({'library': 'street', 'asset': 'bench', 'position_enu_m': [round(p.x, 3), round(p.y, 3), round(z0, 3)], 'yaw_degrees_enu': yaw})
                it.obstacles[q].append(p.buffer(.9))
                n += 1


def fit_record(it):
    """The host's fit, for interior.json."""
    sh = it.shell
    return {'kind': 'mapped_levels', 'zone': f"the outline {it.inset:.2f} m in: the shell's reveals ({MALL['reveal_m']:.2f} m) and {MALL['clear_m']:.2f} m clear, then the interior's own wall",
            'facade_base_m': None if sh['facade_base_m'] is None else round(sh['facade_base_m'], 2), 'roof_m': None if sh['roof_m'] is None else round(sh['roof_m'], 2),
            'window_rows_m': sh['window_rows_m'], 'doors_opened': sum(len(v) for v in it.entry_points.values()),
            'doors_closed': [{k: v for k, v in d.items() if k not in ('at', 'along', 'out', 'leaves', 'near')} for d in it.closed_doors],
            'neighbour_doors': [d['source'] for d in it.neighbour_doors],
            'interior': 'the mapped levels inside the shell: rooms as mapped, the concourse between them, shop fronts with blank boards'}

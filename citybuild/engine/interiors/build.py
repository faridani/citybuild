"""An interior package (citybuild-interior/1, docs/interiors.md) for one building from OpenStreetMap's indoor mapping,
the measured ground and written rules. Deterministic; no AI.

    python -B build.py --osm way/160331904 [--host none|landmark:<id>|tile-building:<id>] [--id ID]   (CITYBUILD_WORKSPACE set)

Heights: the street and any level open to the sky (a sunken plaza mapped as highway=pedestrian with a level) are read
from the workspace's elevation grid; other levels follow from the mapped stairs between them (step_count, or the way's
length over the rule tread) at the rule riser; a level no stair reaches sits the rule level step below the one above.
Spaces are the mapped rooms, corridors, areas and platforms; walls run round each level's spaces, partitions between a
room and its neighbours (one door per room, on its longest edge shared with a corridor or hall, where the map has
none); barriers, fare gates, stairs, escalators, lifts, platform edges and tracks come from their own mapping; lights,
signs, ceilings and dimensions are rules (RULES below, recorded in interior.json)."""
import argparse
import gzip
import hashlib
import json
import math
import sys
import time
import urllib.parse
from pathlib import Path

import numpy as np
import shapely
from shapely.geometry import LineString, MultiLineString, Point, Polygon, box, mapping
from shapely.ops import substring, unary_union, nearest_points

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import CONFIG, DATA, BOUNDS, DATUM, DL, OUT, LAT, LON, EAST, NORTH, fetch, read_json, write_json, rel, xy, ll
import indoor
from mesh import Mesh, polygons, strip, unit

RULES = {
    'wall_m': .30, 'partition_m': .12, 'door_clear_width_m': .91, 'door_clear_height_m': 2.13, 'entry_door_width_m': 1.8,
    'stair_riser_m': .17, 'stair_tread_m': .30, 'stair_width_m': 1.8, 'flight_risers_max': 18, 'stair_landing_m': 1.5,
    'handrail_m': .90, 'guard_m': 1.07, 'soffit_clear_m': 2.6,
    'escalator_incline_degrees': 30., 'escalator_landing_m': 1.2, 'escalator_width_m': 1.2, 'escalator_visible_riser_m': .20,
    'ceiling_m': {'platform': 5.0, 'default': 3.6, 'room': 3.0}, 'level_step_m': 6.0, 'slab_m': .4,
    'platform_above_rail_m': 1.0, 'platform_edge_strip_m': .61, 'trackbed_half_width_m': 2.1,
    'gauge_m': {'BART': 1.676, 'default': 1.435}, 'lift_shaft_m': 2.4, 'fare_gate_pitch_m': .9, 'fence_m': 1.1,
    'light_spacing_m': 3.5, 'cat': {'radius_m': .105, 'half_height_m': .23, 'step_m': .22, 'walkable_degrees': 44., 'clearance_m': .46},
}
PALETTE = {  # name: (kind, base_color_linear, roughness); no texture comes from a photograph
    'floor_terrazzo': ('terrazzo', [.40, .38, .35], .50), 'platform_floor': ('stone', [.30, .30, .29], .60),
    'wall_tile': ('tile', [.62, .60, .55], .35), 'wall_plaster': ('plaster', [.70, .68, .63], .80),
    'ceiling': ('plaster', [.55, .55, .53], .85), 'concrete': ('concrete', [.33, .32, .30], .90),
    'stair': ('stone', [.42, .41, .39], .60), 'steel': ('steel', [.45, .46, .47], .35), 'glass': ('glass', [.62, .66, .66], .05),
    'rail': ('steel', [.35, .33, .31], .40), 'tactile': ('tile', [.62, .48, .10], .60), 'tunnel': ('concrete', [.05, .05, .05], .95),
    'sign_blank': ('plaster', [.80, .80, .78], .50), 'machine': ('steel', [.30, .32, .34], .40), 'kiosk': ('wood', [.35, .30, .26], .60),
}
GLB_PALETTE = {k: (c, r) for k, (kind, c, r) in PALETTE.items()}
CEILING = lambda kind: RULES['ceiling_m'].get(kind, RULES['ceiling_m']['default'])


# ------------------------------------------------------------------------------------------------------------ inputs
def outline_of(key):
    """The building's outline (and its tags) from Overpass, cached with a receipt."""
    typ, num = key.split('/')
    path = DL / 'osm' / f'{typ}-{num}-outline.json'
    fetch(indoor.OVERPASS, path, urllib.parse.urlencode({'data': f'[out:json][timeout:60];{typ}({num});out geom;'}).encode())
    e = read_json(path)['elements'][0]
    return indoor.geometry(e), e.get('tags', {})


class Ground:
    """The workspace's elevation grid (centimetres over the datum, 2 m), bilinear."""
    def __init__(self):
        self.g = np.load(DATA / 'elevation-cm.npy', mmap_mode='r')

    def __call__(self, x, y):
        u = np.clip((np.asarray(x, float) - BOUNDS[0]) / 2, 0, self.g.shape[1] - 1.001)
        v = np.clip((np.asarray(y, float) - BOUNDS[1]) / 2, 0, self.g.shape[0] - 1.001)
        i, j = u.astype(int), v.astype(int)
        a, b = u - i, v - j
        h = [self.g[j, i], self.g[j, i + 1], self.g[j + 1, i + 1], self.g[j + 1, i]]
        h = [np.asarray(q, float) / 100 for q in h]
        return h[0] * (1 - a) * (1 - b) + h[1] * a * (1 - b) + h[2] * a * b + h[3] * (1 - a) * b


# ------------------------------------------------------------------------------------------------------------ heights
def steps_of(c):
    t = c['tags']
    n = int(float(t['step_count'])) if str(t.get('step_count', '')).replace('.', '', 1).isdigit() else None
    return n


def rise_estimate(c):
    """A two-level connector's rise: mapped steps (or the way's length over the rule tread) at the rule riser; an
    escalator's run at its incline less its landings. Returns (rise, weight): stairs with a step count weigh most."""
    L = c['geometry'].length
    n = steps_of(c)
    if 'conveying' not in c['tags']:
        if n:
            return n * RULES['stair_riser_m'], 3
        return round(L / RULES['stair_tread_m']) * RULES['stair_riser_m'], 2
    return max(0., L - 2 * RULES['escalator_landing_m']) * math.tan(math.radians(RULES['escalator_incline_degrees'])), 1


def level_heights(levels, connectors, anchors):
    """Floor height (m over the datum) of every level: anchors are measured; the rest follow the connectors' rises."""
    pairs = {}
    for c in connectors:
        if len(c['levels']) == 2:
            a, b = c['levels'][1], c['levels'][0]          # a above b
            r, w = rise_estimate(c)
            pairs.setdefault((a, b), []).append((w, r))
    rise, weight = {}, {}
    for k, v in pairs.items():
        best = max(w for w, r in v)
        rise[k], weight[k] = float(np.median([r for w, r in v if w == best])), best
    z = dict(anchors)
    changed = True
    while changed:
        changed = False
        # The strongest evidence first: stairs with a step count, then stairs by length, then escalators.
        for (a, b), r in sorted(rise.items(), key=lambda kv: (-weight[kv[0]], kv[0])):
            if a in z and b not in z:
                z[b] = z[a] - r; changed = True; break
            elif b in z and a not in z:
                z[a] = z[b] + r; changed = True; break
    for lv in sorted(levels, reverse=True):
        if lv not in z:
            above = [q for q in z if q > lv]
            ref = min(above) if above else max(z)
            z[lv] = z[ref] - RULES['level_step_m'] * (ref - lv)
    return z, rise


# ------------------------------------------------------------------------------------------------------------ build
def oriented_axes(g):
    """The long axis of a polygon's minimum rotated rectangle: (centre, unit long axis, length, width)."""
    r = g.minimum_rotated_rectangle
    c = np.asarray(r.exterior.coords)[:4]
    e1, e2 = c[1] - c[0], c[2] - c[1]
    l1, l2 = np.hypot(*e1), np.hypot(*e2)
    u = e1 / l1 if l1 >= l2 else e2 / l2
    return np.asarray(r.centroid.coords[0]), u, max(l1, l2), min(l1, l2)


def straight(line):
    """A connector's plan line simplified to its first and last points."""
    c = np.asarray(line.coords)
    return c[0, :2], c[-1, :2]


class Interior:
    def __init__(self, key, outline, data, ground, host):
        self.key, self.outline, self.d, self.H, self.host = key, outline, data, ground, host
        self.notes, self.sources = [], []
        self.visual, self.lod1, self.coll, self.walk, self.props = Mesh(), Mesh(), Mesh(), Mesh(), Mesh()
        self.features, self.cuts, self.entries, self.lights, self.instances = [], [], [], [], []
        self.stairs_checked = []

    def street(self, p, r=4.):
        """The street at a point: the highest ground within r metres (2 m cells blur a stair well or a plaza's edge)."""
        p = np.asarray(p, float)[:2]
        ring = [p + r * np.array([math.cos(t), math.sin(t)]) for t in np.linspace(0, 2 * math.pi, 12, endpoint=False)] + [p]
        return float(max(self.H(*q) for q in ring))

    # ----------------------------------------------------------------------------------- levels
    def levels(self):
        spaces = [s for s in self.d['spaces'] if s['levels']]
        lv = sorted({s['levels'][0] for s in spaces})
        anchors, why = {}, {}
        # The street: the ground at the outline (a station's own outline lies under the street).
        c = self.outline.representative_point()
        anchors[0.] = float(self.H(c.x, c.y)); why[0.] = 'USGS 3DEP elevation grid at the outline (the street above)'
        for p in self.d.get('open', []):
            for q in p['levels']:
                pts = [p['geometry'].representative_point()] + [Point(v) for v in list(p['geometry'].exterior.coords)[:: max(1, len(p['geometry'].exterior.coords) // 8)]]
                zz = [float(self.H(t.x, t.y)) for t in pts if p['geometry'].buffer(.01).contains(t)]
                if zz and q not in anchors:
                    anchors[q] = float(np.median(zz)); why[q] = f"USGS 3DEP elevation grid on {p['osm']} (open to the sky at level {q:g})"
        z, rise = level_heights(lv, self.d['connectors'], anchors)
        self.z = z
        self.open_levels = {q for q in anchors if q != 0.}
        self.level_sources = {q: why.get(q) or ('from the mapped stairs: ' + ', '.join(f'{a:g} to {b:g} {r:.2f} m' for (a, b), r in sorted(rise.items()) if q in (a, b)))
                              for q in z}
        return lv

    # ----------------------------------------------------------------------------------- spaces and floors
    def spaces(self):
        self.space = []
        for s in self.d['spaces']:
            q = s['levels'][0]
            if q not in self.z or q >= 0:
                continue
            kind = s['kind']
            if kind == 'hall' and q == min(self.z):
                kind = 'hall'
            g = shapely.make_valid(s['geometry']).buffer(0)
            self.space.append({'id': s['osm'], 'level': q, 'kind': kind, 'access': s['tags'].get('access'), 'geometry': g,
                               'floor_m': self.z[q], 'ceiling_m': self.z[q] + CEILING(kind)})
        # A level's floor: its spaces; corridors on a concourse are concourse.
        self.floor = {}
        for q in sorted({s['level'] for s in self.space}):
            self.floor[q] = unary_union([s['geometry'] for s in self.space if s['level'] == q]).buffer(.02).buffer(-.02)

    # ----------------------------------------------------------------------------------- tracks and platforms
    def tracks(self):
        self.trackbeds = {}
        for q in self.floor:
            plats = [s for s in self.space if s['level'] == q and s['kind'] == 'platform']
            if not plats:
                continue
            reach = unary_union([s['geometry'] for s in plats]).buffer(30)
            lines = []
            for t in self.d['tracks']:
                if (t['levels'] and t['levels'][0] == q) or (not t['levels'] and str(t['tags'].get('layer')) == str(int(q))):
                    g = t['geometry'].intersection(reach)
                    for part in getattr(g, 'geoms', [g]):
                        if part.geom_type == 'LineString' and part.length > 5:
                            lines.append((t, part))
            beds = []
            pl = unary_union([s['geometry'] for s in plats])
            for t, line in lines:
                half = max(RULES['trackbed_half_width_m'], pl.distance(line) + .7)   # from the platform edge past the far rail
                bed = strip(line, 2 * half).difference(pl.buffer(.05))
                beds.append((t, line, bed))
            self.trackbeds[q] = beds

    # ----------------------------------------------------------------------------------- connectors
    def connectors(self):
        self.conn = []
        # Levels open to the sky (a sunken plaza) are outdoors even where a room opens onto them.
        self.indoor_levels = {q for q in self.floor if q not in self.open_levels}
        for c in self.d['connectors']:
            g = c['geometry']
            lv = c['levels']
            if g.geom_type == 'Polygon' or g.geom_type == 'Point' or c['tags'].get('highway') == 'elevator' or c['tags'].get('building') == 'elevator':
                stops = [q for q in lv if q in self.indoor_levels or q == 0.]
                if len(stops) >= 2:
                    self.conn.append({'kind': 'lift', 'src': c, 'levels': stops, 'skipped': [q for q in lv if q not in stops]})
                continue
            if len(lv) != 2 or not set(lv) <= (self.indoor_levels | {0.}) or not (set(lv) & self.indoor_levels):
                continue   # outdoor stairs (a sunken plaza's) and stairs to levels with no mapped spaces stay outside
            top_lv, bot_lv = lv[1], lv[0]
            a, b = straight(g)
            inc = c['tags'].get('incline')
            if inc == 'up':
                a, b = b, a                      # the way climbs: its last point is the top
            elif inc != 'down':
                # No incline: the top is the end nearer the upper level's floor, or nearer the street.
                up = self.floor.get(top_lv)
                if up is not None and up.distance(Point(b)) < up.distance(Point(a)):
                    a, b = b, a
            if top_lv == 0. or top_lv not in self.z:
                ztop = self.street(a)
            else:
                ztop = self.z[top_lv]
            zbot = self.z[bot_lv]
            if ztop - zbot < .3:
                continue
            esc = 'conveying' in c['tags']
            width = float(c['tags']['width']) if str(c['tags'].get('width', '')).replace('.', '', 1).isdigit() else (RULES['escalator_width_m'] if esc else RULES['stair_width_m'])
            self.conn.append({'kind': 'escalator' if esc else 'stairs', 'src': c, 'levels': [bot_lv, top_lv], 'top': np.asarray(a), 'down': unit(a, b),
                              'mapped_run_m': float(np.hypot(*(np.asarray(b) - np.asarray(a)))), 'z_top': ztop, 'z_bot': zbot, 'width': width})

    def stair_profile(self, c):
        """Plan stations and heights of a connector from its top: a list of (s0, s1, z) treads/landings, and the run."""
        rise = c['z_top'] - c['z_bot']
        if c['kind'] == 'escalator':
            run = rise / math.tan(math.radians(RULES['escalator_incline_degrees']))
            land = RULES['escalator_landing_m']
            return [('landing', 0., land, c['z_top']), ('incline', land, land + run, None), ('landing', land + run, 2 * land + run, c['z_bot'])], 2 * land + run
        n = max(1, math.ceil(rise / RULES['stair_riser_m'] - 1e-9))
        riser, tread = rise / n, RULES['stair_tread_m']
        out, s, z, k = [('landing', 0., RULES['stair_landing_m'] / 2, c['z_top'])], RULES['stair_landing_m'] / 2, c['z_top'], 0
        while k < n:
            flight = min(RULES['flight_risers_max'], n - k)
            for _ in range(flight):
                z -= riser
                out.append(('tread', s, s + tread, z)); s += tread; k += 1
            if k < n:
                out.append(('landing', s, s + RULES['stair_landing_m'], z)); s += RULES['stair_landing_m']
        out.append(('landing', s, s + RULES['stair_landing_m'] / 2, c['z_bot'])); s += RULES['stair_landing_m'] / 2
        c['riser'], c['tread'], c['risers'] = riser, tread, n
        return out, s

    def build_connectors(self):
        self.holes = {}
        for c in self.conn:
            if c['kind'] == 'lift':
                continue
            prof, run = self.stair_profile(c)
            c['run_m'] = run
            u = c['down']; w = np.array([-u[1], u[0]])
            if run > c['mapped_run_m'] + .5:
                # Longer than mapped: keep the top, the bottom or the middle, whichever lets both landings stand on their floors.
                extra = run - c['mapped_run_m']
                top_ok = lambda t: c['levels'][1] not in self.floor or self.floor[c['levels'][1]].distance(Point(t + u * prof[0][2] / 2)) < .3
                bot_ok = lambda t: self.floor[c['levels'][0]].distance(Point(t + u * (prof[-1][1] + prof[-1][2]) / 2)) < .3
                tries = [('its lower end', c['top']), ('its upper end', c['top'] - u * extra), ('both ends', c['top'] - u * extra / 2)]
                how, start = next(((h, t) for h, t in tries if top_ok(t) and bot_ok(t)), tries[0])
                c['top'] = start
                self.notes.append(f"{c['src']['osm']}: mapped {c['mapped_run_m']:.1f} m long, needs {run:.1f} m for {c['z_top'] - c['z_bot']:.2f} m at the rules; "
                                  f"extended at {how}" + ('' if top_ok(start) and bot_ok(start) else ' (a landing still misses its floor)'))
            a = c['top']
            P = lambda s, off=0.: a + u * s + w * off
            half = c['width'] / 2
            foot = Polygon([P(0, -half - .15), P(run, -half - .15), P(run, half + .15), P(0, half + .15)])
            c['footprint'] = foot
            land_top = Polygon([P(0, -half), P(prof[0][2], -half), P(prof[0][2], half), P(0, half)])
            c['top_point'] = P(prof[0][2] / 2); c['bottom_point'] = P((prof[-1][1] + prof[-1][2]) / 2)
            s_top, s_bot = prof[0][2], prof[-1][1]          # where the top landing ends and the bottom landing begins
            # The floor of the upper level opens over the descending part; the lower ceiling opens under it.
            desc = Polygon([P(prof[0][2], -half - .15), P(run, -half - .15), P(run, half + .15), P(prof[0][2], half + .15)])
            self.holes.setdefault(c['levels'][1], []).append(desc)
            self.holes.setdefault(('ceiling', c['levels'][0]), []).append(desc)
            zb = c['z_bot']
            for kind, s0, s1, z in prof:
                q = Polygon([P(s0, -half), P(s1, -half), P(s1, half), P(s0, half)])
                if kind == 'incline':
                    za, zc = c['z_top'], c['z_bot']
                    pts = [(*P(s0, -half), za), (*P(s1, -half), zc), (*P(s1, half), zc), (*P(s0, half), za)]
                    self.walk.quad('steel', *pts, (0, 0, 1)); self.coll.quad('steel', *pts, (0, 0, 1))
                    self.ramp_visual(c, P, s0, s1, half, za, zc)
                    continue
                top_mat = 'stair' if c['kind'] == 'stairs' else 'steel'
                for m in (self.visual, self.lod1, self.coll):
                    m.prism(top_mat, q, min(zb, z) - .3, z)
                self.walk.horizontal(top_mat, q, z, True)
            # Side walls (guards and enclosure) and the soffit above, from the lower floor to the upper ceiling.
            ztop_ceiling = c['z_top'] + RULES['soffit_clear_m'] + .4
            for side in (-1, 1):
                wall = Polygon([P(s_top, side * half), P(s_bot, side * half), P(s_bot, side * (half + .15)), P(s_top, side * (half + .15))])
                for m in (self.visual, self.lod1, self.coll):
                    m.prism('wall_tile', wall, zb - .3, ztop_ceiling)
                for (s0, s1, za, zc) in ((s_top, s_bot, c['z_top'], c['z_bot']),):
                    rail_a, rail_b = P(s0, side * (half - .05)), P(s1, side * (half - .05))
                    self.visual.tris('steel', self.rail_tris(rail_a, rail_b, za + RULES['handrail_m'], zc + RULES['handrail_m']))
            soffit = [(*P(s_top, -half - .15), c['z_top'] + RULES['soffit_clear_m'] + .4), (*P(s_bot, -half - .15), c['z_bot'] + RULES['soffit_clear_m']),
                      (*P(s_bot, half + .15), c['z_bot'] + RULES['soffit_clear_m']), (*P(s_top, half + .15), c['z_top'] + RULES['soffit_clear_m'] + .4)]
            for m in (self.visual, self.lod1, self.coll):
                m.quad('ceiling', *soffit, (0, 0, -1))
            self.features.append({'type': 'Feature', 'geometry': mapping(LineString([P(0), P(run)])), 'properties': {
                'feature': 'connector', 'kind': c['kind'], 'levels': c['levels'], 'top_m': round(c['z_top'], 2), 'bottom_m': round(c['z_bot'], 2),
                'rise_m': round(c['z_top'] - c['z_bot'], 2), 'run_m': round(run, 2), 'width_m': round(c['width'], 2),
                **({'riser_m': round(c['riser'], 3), 'tread_m': c['tread'], 'risers': c['risers']} if c['kind'] == 'stairs' else
                   {'incline_degrees': RULES['escalator_incline_degrees'], 'visible_riser_m': RULES['escalator_visible_riser_m']}),
                'source': c['src']['osm']}})
            if c['kind'] == 'stairs':
                self.stairs_checked.append((c['riser'], c['tread']))
            self.lights.append({'id': f"{c['src']['osm']}-strip", 'kind': 'strip', 'space': c['src']['osm'],
                                'from_enu_m': [*map(lambda v: round(float(v), 2), P(s_top)), round(c['z_top'] + RULES['soffit_clear_m'] + .3, 2)],
                                'to_enu_m': [*map(lambda v: round(float(v), 2), P(s_bot)), round(c['z_bot'] + RULES['soffit_clear_m'] - .1, 2)],
                                'direction': [0, 0, -1], 'intensity': 'medium', 'colour_temperature_k': 4000})

    @staticmethod
    def rail_tris(a, b, za, zb, r=.025):
        a, b = np.asarray(a, float), np.asarray(b, float)
        u = unit(a, b); w = np.array([-u[1], u[0]]) * r
        pts = []
        for o1, o2 in ((-w, w),):
            p = [(*(a + o1), za), (*(b + o1), zb), (*(b + o2), zb), (*(a + o2), za)]
            pts += [[p[0], p[1], p[2]], [p[0], p[2], p[3]]]
        top = [(*(a - w), za + r), (*(b - w), zb + r), (*(b + w), zb + r), (*(a + w), za + r)]
        pts += [[top[0], top[1], top[2]], [top[0], top[2], top[3]]]
        return pts

    def ramp_visual(self, c, P, s0, s1, half, za, zc):
        """An escalator's visible steps (risers on the incline) over a solid incline; the walkable surface is the incline."""
        tan = math.tan(math.radians(RULES['escalator_incline_degrees']))
        r = RULES['escalator_visible_riser_m']
        n = max(1, int((za - zc) / r))
        tread = (s1 - s0) / n
        for k in range(n):
            sa, sb = s0 + k * tread, s0 + (k + 1) * tread
            z = za - k * (za - zc) / n
            step = Polygon([P(sa, -half + .05), P(sb, -half + .05), P(sb, half - .05), P(sa, half - .05)])
            self.visual.prism('steel', step, z - (za - zc) / n - .05, z - (za - zc) / n)
        under = [(*P(s0, -half), za - .3), (*P(s1, -half), zc - .3), (*P(s1, half), zc - .3), (*P(s0, half), za - .3)]
        self.visual.quad('steel', *under, (0, 0, -1)); self.lod1.quad('steel', *under, (0, 0, -1))
        for side in (-1, 1):
            g = [(*P(s0, side * (half + .02)), za), (*P(s1, side * (half + .02)), zc), (*P(s1, side * (half + .02)), zc + 1.0), (*P(s0, side * (half + .02)), za + 1.0)]
            self.visual.quad('glass', *g, (0, 0, 0))

    # ----------------------------------------------------------------------------------- landings the map leaves off its floors
    def landings(self, link_m=12.):
        """Where a stair, escalator or lift lands off its level's mapped floor (escalators chained through a landing the map
        does not draw, a mapped way shorter than its rise needs), a landing pad there; within link_m of that level's
        floor, a corridor of the connector's width joins it (rules, recorded as such)."""
        pads = {}
        for c in self.conn:
            if c['kind'] == 'lift':
                g = c['src']['geometry']
                centre = g.centroid if g.geom_type != 'Point' else g
                shaft = centre.buffer(RULES['lift_shaft_m'] / 2 + 1.2, cap_style='square')    # the shaft and an apron at its door
                for q in c['levels']:
                    if q in self.floor and self.floor[q].distance(centre) > RULES['lift_shaft_m'] / 2 + .3:
                        pads.setdefault(q, []).append(shaft)
                continue
            for q, pt in ((c['levels'][1], c['top_point']), (c['levels'][0], c['bottom_point'])):
                if q not in self.floor or self.floor[q].distance(Point(pt)) <= .3:
                    continue
                u = c['down']; w = np.array([-u[1], u[0]]) * (c['width'] / 2 + .6)
                a, b = np.asarray(pt) - u * 1.8, np.asarray(pt) + u * 1.8
                pads.setdefault(q, []).append(Polygon([a - w, b - w, b + w, a + w]))
        for q, ps in pads.items():
            for pad in polygons(unary_union(ps)):
                fl = self.floor[q]
                gap = fl.distance(pad)
                parts = [('stair', pad, 'rule: a landing the map leaves off its floor')]
                if 0 < gap <= link_m:
                    a, b = nearest_points(pad, fl)
                    parts.append(('corridor', LineString([a, b]).buffer(1.0, cap_style='flat').union(a.buffer(1.0)).union(b.buffer(1.0)),
                                  f'rule: a corridor joining a landing to the floor {gap:.1f} m away'))
                elif gap > link_m:
                    self.notes.append(f'level {q:g}: a landing {gap:.1f} m from the mapped floor is left on its own (more than {link_m:g} m)')
                for kind, g, src in parts:
                    k = len([s for s in self.space if s['id'].startswith('rule/')])
                    self.space.append({'id': f'rule/landing-{q:g}-{k}', 'level': q, 'kind': kind, 'access': None, 'geometry': g,
                                       'floor_m': self.z[q], 'ceiling_m': self.z[q] + CEILING(kind), 'source': src})
            self.floor[q] = unary_union([s['geometry'] for s in self.space if s['level'] == q]).buffer(.02).buffer(-.02)

    # ----------------------------------------------------------------------------------- lifts
    def build_lifts(self):
        self.lifts = []
        seen = []
        for c in self.conn:
            if c['kind'] != 'lift':
                continue
            g = c['src']['geometry']
            centre = g.centroid if g.geom_type != 'Point' else g
            if any(centre.distance(o) < 6 for o in seen):
                continue
            seen.append(centre)
            lv = [q for q in c['levels'] if q in self.z or q == 0.]
            if len(lv) < 2:
                continue
            s = RULES['lift_shaft_m']
            shaft = box(centre.x - s / 2, centre.y - s / 2, centre.x + s / 2, centre.y + s / 2)
            zq = {q: (self.street((centre.x, centre.y), 10.) if q == 0. else self.z[q]) for q in lv}
            zb, zt = min(zq.values()), max(zq.values())
            band = shaft.buffer(.2, join_style='mitre').difference(shaft)
            for m in (self.visual, self.lod1, self.coll):
                m.prism('steel', band, zb, zt + 2.6 if 0. in lv else zt + 3.0)
            for q in lv:
                car = shaft.buffer(-.15)
                if q == min(lv):
                    self.walk.horizontal('steel', car, zq[q], True)
                    for m in (self.visual, self.lod1, self.coll):
                        m.prism('steel', car, zq[q] - .2, zq[q])
            self.lifts.append({'id': c['src']['osm'], 'levels': lv, 'shaft': shaft, 'centre': centre})
            self.features.append({'type': 'Feature', 'geometry': mapping(shaft), 'properties': {
                'feature': 'connector', 'kind': 'lift', 'levels': lv, 'bottom_m': round(zb, 2), 'top_m': round(zt, 2), 'source': c['src']['osm'],
                'note': 'The car waits at the lowest level; a door at each level; the game moves it.'}})
            if 0. in lv:
                self.cuts.append({'type': 'Feature', 'geometry': mapping(shaft.buffer(.2, join_style='mitre')), 'properties': {
                    'id': f"lift-{c['src']['osm'].replace('/', '-')}", 'kind': 'ground_opening', 'top_m': round(zt, 2), 'source': c['src']['osm']}})

    # ----------------------------------------------------------------------------------- walls, floors, ceilings
    def build_levels(self):
        self.obstacles = {q: [] for q in self.floor}
        for q, fl in self.floor.items():
            z = self.z[q]
            sp = [s for s in self.space if s['level'] == q]
            ceil_h = max(CEILING(s['kind']) for s in sp)
            beds = self.trackbeds.get(q, [])
            bed = unary_union([b for _, _, b in beds]) if beds else None
            whole = unary_union([fl] + ([bed] if bed is not None else []))
            holes = unary_union(self.holes.get(q, [])) if self.holes.get(q) else None
            floor_g = fl.difference(holes) if holes is not None else fl
            for s in sp:
                mat = 'platform_floor' if s['kind'] == 'platform' else 'floor_terrazzo'
                g = s['geometry'].intersection(floor_g)
                for m in (self.visual, self.lod1):
                    m.horizontal(mat, g, z, True)
                self.walk.horizontal(mat, g, z, True)
                self.coll.horizontal(mat, g, z, True)        # collision needs the floor's top face only
            if bed is not None:
                zb = z - RULES['platform_above_rail_m']
                for m in (self.visual, self.lod1, self.coll):
                    m.horizontal('concrete', bed, zb, True)
                    m.sides('concrete', bed, zb, z, outward=False)
                self.walk.horizontal('concrete', bed, zb, True)
                for t, line, b in beds:
                    gauge = RULES['gauge_m']['BART'] if 'subway' == t['tags'].get('railway') else RULES['gauge_m']['default']
                    for off in (-gauge / 2, gauge / 2):
                        rail = line.parallel_offset(off, 'left') if off > 0 else line.parallel_offset(-off, 'right')
                        for part in getattr(rail, 'geoms', [rail]):
                            if part.length > 1:
                                self.visual.prism('rail', strip(part, .07), zb, zb + .15)
                    self.features.append({'type': 'Feature', 'geometry': mapping(line), 'properties': {
                        'feature': 'track', 'level': q, 'rail_m': round(zb, 2), 'gauge_m': gauge, 'source': t['osm']}})
                # The tactile strip along each platform edge over a trackbed.
                for s in sp:
                    if s['kind'] != 'platform':
                        continue
                    edge = s['geometry'].boundary.intersection(bed.buffer(.3))
                    if not edge.is_empty:
                        band = edge.buffer(RULES['platform_edge_strip_m'], cap_style='flat').intersection(s['geometry'])
                        self.visual.horizontal('tactile', band, z + .005, True)
            # Perimeter walls round the level's spaces (and trackbeds), with openings where entries and connectors meet them.
            band = whole.buffer(RULES['wall_m'], join_style='mitre').difference(whole)
            cut = self.openings_at(q, whole)
            wall = band.difference(cut) if cut is not None else band
            zc = z + ceil_h
            for m in (self.visual, self.lod1, self.coll):
                m.prism('wall_tile', wall, z - (RULES['platform_above_rail_m'] if bed is not None else 0), zc)
                if cut is not None:
                    m.prism('wall_tile', band.intersection(cut), z + RULES['door_clear_height_m'] + .4, zc)
            self.obstacles[q].append(wall)
            # Ceilings, open over stairwells rising from this level.
            cholds = self.holes.get(('ceiling', q), [])
            ceil_g = whole.difference(unary_union(cholds)) if cholds else whole
            for m in (self.visual, self.lod1, self.coll):
                m.horizontal('ceiling', ceil_g, zc, False)
            # Partitions round rooms, with one door each on the longest edge shared with a corridor or hall.
            self.partitions(q, sp, z)
            # Mapped walls and barriers on this level.
            self.barriers(q, z, zc)
            # Lights over every space; blank signs over the fare gates come with the barriers.
            for s in sp:
                self.space_lights(s, zc)
            self.features += [{'type': 'Feature', 'geometry': mapping(s['geometry']), 'properties': {
                'feature': 'space', 'id': s['id'], 'level': q, 'kind': s['kind'], 'floor_m': round(z, 2), 'ceiling_m': round(z + CEILING(s['kind']), 2),
                **({'access': s['access']} if s['access'] else {}), 'source': s.get('source', s['id'])}} for s in sp]

    def openings_at(self, q, whole):
        """Plan rectangles where the level's perimeter must open: connector ends and entries on this level."""
        cuts = []
        for c in self.conn:
            if c['kind'] == 'lift':
                continue
            for lvq, end in ((c['levels'][1], 'top'), (c['levels'][0], 'bottom')):
                if lvq != q:
                    continue
                cuts.append(c['footprint'].intersection(whole.buffer(RULES['wall_m'] + .05, join_style='mitre')).buffer(.05).difference(whole.buffer(-.01)))
        for l in getattr(self, 'lifts', []):
            if q in l['levels']:
                cuts.append(l['shaft'].buffer(.4, join_style='mitre'))
        for e in self.entry_points.get(q, []):
            p = Point(e['inside'][:2]); o = Point(e['outside'][:2])
            u = unit(e['outside'][:2], e['inside'][:2]); w = np.array([-u[1], u[0]]) * e['width'] / 2
            a = np.asarray(o.coords[0]) - u * 1.0; b = np.asarray(p.coords[0])
            cuts.append(Polygon([a - w, b - w, b + w, a + w]))
        cuts = [g for g in cuts if g is not None and not g.is_empty]
        return unary_union(cuts) if cuts else None

    def partitions(self, q, sp, z):
        rooms = [s for s in sp if s['kind'] == 'room']
        others = [s for s in sp if s['kind'] != 'room']
        for r in rooms:
            shared = []
            for o in sp:
                if o is r:
                    continue
                line = r['geometry'].boundary.intersection(o['geometry'].buffer(.25))
                for part in getattr(line, 'geoms', [line]):
                    if part.geom_type == 'LineString' and part.length > .5:
                        shared.append((o, part))
            if not shared:
                continue
            door_line = max([x for x in shared if x[0]['kind'] != 'room'] or shared, key=lambda x: x[1].length)[1]
            mid = door_line.interpolate(.5, normalized=True)
            door = mid.buffer(RULES['door_clear_width_m'] / 2 + .05, cap_style='square')
            zc = z + CEILING('room')
            for o, part in shared:
                band = strip(part, RULES['partition_m']).difference(door)
                for m in (self.visual, self.lod1, self.coll):
                    m.prism('wall_plaster', band, z, zc)
                    m.prism('wall_plaster', strip(part, RULES['partition_m']).intersection(door), z + RULES['door_clear_height_m'], zc)
                self.obstacles[q].append(band)
            self.features.append({'type': 'Feature', 'geometry': mapping(mid), 'properties': {
                'feature': 'opening', 'kind': 'door', 'level': q, 'clear_width_m': RULES['door_clear_width_m'], 'clear_height_m': RULES['door_clear_height_m'],
                'room': r['id'], 'source': 'rule: one door per room on its longest edge shared with a corridor or hall'}})

    def barriers(self, q, z, zc):
        for b in self.d['barriers']:
            if not b['levels'] or b['levels'][0] != q:
                continue
            line = b['geometry']
            if b['kind'] == 'wall':
                g = strip(line, RULES['wall_m'])
                for m in (self.visual, self.lod1, self.coll):
                    m.prism('wall_tile', g, z - (RULES['platform_above_rail_m'] if self.trackbeds.get(q) else 0), zc)
                self.obstacles[q].append(g)
            elif b['kind'] == 'fare_gates':
                n = max(1, int(line.length / RULES['fare_gate_pitch_m']))
                for k in range(n + 1):
                    p = line.interpolate(k / n, normalized=True)
                    u = unit(line.interpolate(max(0, k / n - .01), normalized=True).coords[0], line.interpolate(min(1, k / n + .01), normalized=True).coords[0])
                    w = np.array([-u[1], u[0]])
                    a, b2 = np.asarray(p.coords[0]) - w * .7, np.asarray(p.coords[0]) + w * .7
                    cab = strip(LineString([a, b2]), .22)
                    for m in (self.visual, self.lod1, self.coll):
                        m.prism('steel', cab, z, z + 1.0)
                    self.obstacles[q].append(cab)
                    if k < n:
                        nxt = line.interpolate((k + 1) / n, normalized=True)
                        mid = LineString([p, nxt]).interpolate(.5, normalized=True)
                        paddle = strip(LineString([np.asarray(mid.coords[0]) - u * .3, np.asarray(mid.coords[0]) + u * .3]), .03)
                        self.visual.prism('glass', paddle, z + .55, z + 1.0)
                c = line.interpolate(.5, normalized=True)
                d = unit(line.coords[0], line.coords[-1])
                panel = strip(LineString([np.asarray(c.coords[0]) - d * 1.2, np.asarray(c.coords[0]) + d * 1.2]), .08)
                self.visual.prism('sign_blank', panel, min(zc - .3, z + 2.9), min(zc - .3, z + 2.9) + .45)
                self.lights.append({'id': f"{b['osm']}-sign", 'kind': 'sign_glow', 'space': b['osm'], 'at_enu_m': [round(c.x, 2), round(c.y, 2), round(min(zc - .3, z + 2.9) + .22, 2)],
                                    'direction': [0, 0, 0], 'intensity': 'low', 'colour_temperature_k': 5000})
                self.features.append({'type': 'Feature', 'geometry': mapping(line), 'properties': {
                    'feature': 'fare_gates', 'level': q, 'network': b['tags'].get('network'), 'height_m': 1.0, 'paddles_m': [.55, 1.0], 'source': b['osm']}})
            elif b['kind'] in ('fence', 'handrail'):
                g = strip(line, .06)
                for m in (self.visual, self.lod1, self.coll):
                    m.prism('steel', g, z, z + RULES['fence_m'])
                self.obstacles[q].append(g)

    def space_lights(self, s, zc):
        c, u, L, W = oriented_axes(s['geometry'])
        w = np.array([-u[1], u[0]])
        kind = 'pendant' if s['kind'] == 'room' else 'ceiling_line'
        if kind == 'pendant':
            p = s['geometry'].representative_point()
            self.lights.append({'id': f"{s['id']}-pendant", 'kind': 'pendant', 'space': s['id'], 'at_enu_m': [round(p.x, 2), round(p.y, 2), round(zc - .6, 2)],
                                'direction': [0, 0, -1], 'intensity': 'low', 'colour_temperature_k': 3000})
            return
        n = max(1, int(W / RULES['light_spacing_m']))
        for k in range(n):
            off = (k + .5) * W / n - W / 2
            line = LineString([c + u * (L / 2 - 1) + w * off, c - u * (L / 2 - 1) + w * off]).intersection(s['geometry'].buffer(-.5))
            for part in getattr(line, 'geoms', [line]):
                if part.geom_type == 'LineString' and part.length > 2:
                    (x0, y0), (x1, y1) = part.coords[0], part.coords[-1]
                    self.lights.append({'id': f"{s['id']}-line{k}", 'kind': 'ceiling_line', 'space': s['id'], 'from_enu_m': [round(x0, 2), round(y0, 2), round(zc - .05, 2)],
                                        'to_enu_m': [round(x1, 2), round(y1, 2), round(zc - .05, 2)], 'direction': [0, 0, -1], 'intensity': 'medium',
                                        'colour_temperature_k': 4000})
                    self.visual.prism('sign_blank', strip(part, .12), zc - .06, zc)

    # ----------------------------------------------------------------------------------- entries and fittings
    def find_entries(self):
        """Doors and entrances on interior levels (and the plaza level just above), street entrances at the top of
        connectors, and lifts reaching the street."""
        self.entry_points = {}
        interior = unary_union(list(self.floor.values()))
        for o in self.d['openings']:
            t = o['tags']; p = o['geometry']; lv = o['levels']
            if 0. in lv and t.get('railway') == 'subway_entrance':
                c = min((c for c in self.conn if c['kind'] != 'lift' and c['levels'][1] == 0.), key=lambda c: Point(c['top']).distance(p), default=None)
                if c is not None and Point(c['top']).distance(p) < 25:
                    c.setdefault('entrances', []).append(o)
                continue
            cands = [q2 for q2 in self.floor if not lv or min(abs(q2 - l) for l in lv) <= .2]
            if not cands:
                continue
            q = min(cands, key=lambda q2: (round(self.floor[q2].distance(p), 1), -q2))
            if self.floor[q].distance(p) > 3:
                continue
            g = self.floor[q]
            inside = nearest_points(g.buffer(-1.0), p)[0] if g.buffer(-1.0).distance(p) > 0 else p
            dx, dy = inside.x - p.x, inside.y - p.y
            if math.hypot(dx, dy) < .1:
                continue
            outside = np.asarray(p.coords[0]) - np.array([dx, dy]) / math.hypot(dx, dy) * 1.0
            ground = float(self.H(*outside))
            # Outside on open ground at this level (a sunken plaza): the ground's height; otherwise the door leads into a
            # neighbouring building at this level, which the package does not model.
            open_ground = abs(ground - self.z[q]) < 1.5
            e = {'id': o['osm'].replace('/', '-'), 'kind': 'door' if open_ground else 'building_door', 'level': q,
                 'outside': [*outside, self.z[q]], 'inside': [inside.x, inside.y, self.z[q]], 'ground_read_m': round(ground, 2),
                 'width': RULES['entry_door_width_m'], 'source': o['osm']}
            self.entry_points.setdefault(q, []).append(e)

    def street_entries(self):
        for c in self.conn:
            if c['kind'] == 'lift' or c['levels'][1] != 0.:
                continue
            a = c['top']; u = c['down']
            out = a - u * 1.0
            e = {'id': f"street-{c['src']['osm'].replace('/', '-')}", 'kind': 'street_stair' if c['kind'] == 'stairs' else 'street_escalator', 'level': 0.,
                 'outside': [*out, c['z_top']], 'inside': [*(a + u * .5), c['z_top']], 'width': c['width'],
                 'source': ' + '.join([c['src']['osm']] + [o['osm'] for o in c.get('entrances', [])])}
            self.entry_points.setdefault('street', []).append(e)
            self.cuts.append({'type': 'Feature', 'geometry': mapping(c['footprint'].buffer(.3, join_style='mitre')), 'properties': {
                'id': e['id'], 'kind': 'ground_opening', 'top_m': round(c['z_top'], 2), 'source': c['src']['osm']}})
        for l in getattr(self, 'lifts', []):
            if 0. in l['levels']:
                p = l['centre']
                zs = self.street((p.x, p.y), 10.)
                e = {'id': f"lift-{l['id'].replace('/', '-')}", 'kind': 'lift', 'level': 0., 'outside': [p.x + 1.6, p.y, zs],
                     'inside': [p.x, p.y, zs], 'width': 1.0, 'source': l['id']}
                self.entry_points.setdefault('street', []).append(e)

    def fittings(self):
        for f in self.d['fittings']:
            lv = f['levels']
            q = lv[0] if lv and lv[0] in self.floor else None
            if q is None:
                continue
            p = f['geometry']
            if self.floor[q].distance(p) > 1:
                continue
            z = self.z[q]
            t = f['tags']
            edge = nearest_points(self.floor[q].exterior if self.floor[q].geom_type == 'Polygon' else self.floor[q].boundary, p)[0]
            u = unit(edge.coords[0], p.coords[0]) if edge.distance(p) > .05 else np.array([1., 0.])
            w = np.array([-u[1], u[0]])
            if t.get('amenity') == 'vending_machine':
                size, h, mat = (.6, .9), 1.9, 'machine'
            elif t.get('information') == 'office' or t.get('amenity') == 'police':
                size, h, mat = (2.0, 2.5), 2.5, 'kiosk'
            elif t.get('information') in ('map', 'board'):
                size, h, mat = (.15, 1.2), 2.0, 'sign_blank'
            else:
                size, h, mat = (.5, .6), 1.6, 'machine'
            c = np.asarray(p.coords[0])
            fp = Polygon([c - u * size[0] / 2 - w * size[1] / 2, c + u * size[0] / 2 - w * size[1] / 2, c + u * size[0] / 2 + w * size[1] / 2, c - u * size[0] / 2 + w * size[1] / 2])
            for m in (self.props, self.visual, self.coll):
                m.prism(mat, fp, z, z + h)
            self.obstacles[q].append(fp)
            self.features.append({'type': 'Feature', 'geometry': mapping(fp), 'properties': {'feature': 'fitting', 'kind': mat, 'level': q, 'height_m': h, 'source': f['osm']}})
        # Benches and bins along each platform's middle, every 18 m: street-library assets.
        for s in self.space:
            if s['kind'] != 'platform':
                continue
            c, u, L, W = oriented_axes(s['geometry'])
            yaw = math.degrees(math.atan2(u[1], u[0]))
            for k in range(1, int(L / 18) + 1):
                p = c + u * (k * 18 - L / 2)
                if not s['geometry'].buffer(-1.2).contains(Point(p)):
                    continue
                for asset, off in (('bench', 0.), ('litter_bin', 1.6)):
                    q = p + u * off
                    self.instances.append({'asset': asset, 'position_enu_m': [round(q[0], 3), round(q[1], 3), round(s['floor_m'], 3)], 'yaw_degrees_enu': round(yaw, 2)})
                    self.obstacles[s['level']].append(Point(q).buffer(.9 if asset == 'bench' else .3))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--osm', required=True, help='the building, e.g. way/160331904')
    ap.add_argument('--host', default='none', help='none, landmark:<id> or tile-building:<id>')
    ap.add_argument('--id')
    a = ap.parse_args()
    t0 = time.time()
    outline, tags = outline_of(a.osm)
    path, elements = indoor.download(a.osm, outline)
    data = indoor.parse(elements, outline)
    data['open'] = [{'osm': f"{e['type']}/{e['id']}", 'levels': indoor.levels(e.get('tags', {}).get('level')), 'geometry': indoor.geometry(e)}
                    for e in elements if e.get('tags', {}).get('highway') == 'pedestrian' and indoor.levels(e.get('tags', {}).get('level'))
                    and indoor.geometry(e) is not None and indoor.geometry(e).geom_type == 'Polygon' and indoor.geometry(e).intersects(outline.buffer(60))]
    pid = a.id or (str(tags.get('name', '')).lower().replace('/', ' ').replace(' ', '-') or a.osm.replace('/', '-')) + '-interior'
    pid = ''.join(ch for ch in pid if ch.isalnum() or ch == '-')
    host = {'kind': 'none'} if a.host == 'none' else {'kind': a.host.split(':')[0], 'id': a.host.split(':', 1)[1]}
    it = Interior(a.osm, outline, data, Ground(), host)
    it.rules, it.palette = RULES, PALETTE
    it.levels(); it.spaces(); it.tracks(); it.connectors(); it.build_connectors(); it.landings(); it.build_lifts()
    it.find_entries(); it.street_entries(); it.build_levels(); it.fittings()
    import package
    package.write(it, pid, a.osm, tags, path, t0)


if __name__ == '__main__':
    main()

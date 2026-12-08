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
import fitout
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
    'fitout': fitout.FIT,
}
PALETTE = {  # name: (kind, base_color_linear, roughness[, glow]); no texture comes from a photograph
    'floor_terrazzo': ('terrazzo', [.56, .54, .50], .40), 'brick_paver': ('tile', [.24, .10, .055], .60),
    'platform_floor': ('stone', [.30, .30, .29], .60),
    'wall_tile': ('tile', [.62, .60, .55], .35), 'wall_plaster': ('plaster', [.70, .68, .63], .80),
    'wall_base': ('stone', [.035, .035, .035], .45), 'wall_band': ('steel', [.09, .09, .09], .40), 'wall_upper': ('plaster', [.60, .59, .56], .85),
    'trackwall': ('tile', [.66, .64, .59], .35), 'trackwall_dark': ('tile', [.035, .035, .035], .50), 'trackwall_band': ('tile', [.40, .20, .10], .45),
    'ceiling': ('plaster', [.55, .55, .53], .85), 'beam': ('concrete', [.46, .45, .42], .90), 'concrete': ('concrete', [.33, .32, .30], .90),
    'luminaire': ('steel', [.55, .56, .57], .40), 'diffuser': ('light', [1.0, .95, .86], .50, 1.0),
    'column': ('steel', [.10, .09, .085], .30), 'coping': ('stone', [.50, .49, .46], .60), 'parapet': ('stone', [.46, .45, .42], .70),
    'stair': ('stone', [.42, .41, .39], .60), 'nosing': ('steel', [.12, .12, .11], .55), 'handrail': ('rubber', [.025, .025, .025], .55),
    'handrail_metal': ('steel', [.58, .59, .60], .25),
    'steel': ('steel', [.45, .46, .47], .35), 'glass': ('glass', [.62, .66, .66], .05),
    'escalator': ('steel', [.60, .61, .62], .22), 'escalator_step': ('steel', [.20, .20, .20], .50), 'escalator_plate': ('steel', [.40, .40, .40], .45),
    'step_edge': ('tile', [.62, .48, .10], .55), 'comb': ('steel', [.48, .40, .12], .45),
    'rail': ('steel', [.35, .33, .31], .40), 'plinth': ('concrete', [.27, .26, .245], .90), 'fastener': ('steel', [.12, .12, .12], .60),
    'drain': ('steel', [.06, .06, .06], .60), 'third_rail': ('steel', [.28, .27, .25], .50), 'cover_board': ('plaster', [.52, .47, .33], .70),
    'insulator': ('plaster', [.30, .26, .20], .60), 'contact_wire': ('steel', [.33, .22, .14], .40),
    'tactile': ('tile', [.62, .48, .10], .60), 'rubbing_strip': ('rubber', [.03, .03, .03], .80),
    'tunnel': ('concrete', [.0, .0, .0], .95), 'tunnel_lining': ('concrete', [.11, .11, .10], .95),
    'sign_blank': ('plaster', [.80, .80, .78], .50), 'frame': ('steel', [.08, .08, .08], .40), 'screen': ('glass', [.02, .025, .03], .10),
    'machine': ('steel', [.30, .32, .34], .40), 'kiosk': ('wood', [.35, .30, .26], .60),
    'gate': ('steel', [.58, .59, .60], .25), 'gate_top': ('glass', [.03, .035, .04], .15),
    # A hall in a landmark's shell (hall.py).
    'nave_floor': ('terrazzo', [.42, .37, .30], .35), 'shop_floor': ('tile', [.30, .26, .21], .50), 'gallery_floor': ('wood', [.25, .17, .10], .55),
    'fascia': ('stone', [.55, .52, .45], .85), 'pier': ('stone', [.55, .52, .45], .85), 'trim': ('stone', [.62, .59, .51], .80),
    'frame_bronze': ('steel', [.10, .075, .05], .45), 'shop_base': ('stone', [.07, .065, .06], .50), 'shop_fascia': ('plaster', [.58, .55, .49], .80),
    'steel_dark': ('steel', [.12, .13, .12], .45), 'skylight_glass': ('glass', [.80, .84, .84], .04),
    'counter': ('wood', [.30, .20, .12], .55), 'counter_top': ('stone', [.50, .48, .44], .35), 'shelf': ('wood', [.32, .23, .15], .60),
    'arcade': ('plaster', [.56, .49, .38], .80), 'cornice': ('stone', [.60, .55, .45], .75), 'balustrade': ('steel', [.06, .065, .06], .45),
    'hall_plaster': ('plaster', [.58, .51, .40], .85), 'hall_ceiling': ('plaster', [.52, .46, .36], .85), 'stall_board': ('wood', [.04, .07, .05], .45),
    'window_dark': ('plaster', [.025, .024, .022], .90), 'timber': ('wood', [.36, .22, .11], .55), 'seat': ('wood', [.28, .17, .09], .55),
    'counter_wood': ('wood', [.42, .26, .13], .50), 'counter_wood_top': ('wood', [.30, .18, .09], .40), 'crate': ('wood', [.50, .38, .24], .75),
    'produce_green': ('plaster', [.14, .22, .05], .60), 'produce_red': ('plaster', [.32, .05, .03], .50),
    'produce_orange': ('plaster', [.52, .23, .04], .55), 'produce_yellow': ('plaster', [.55, .44, .10], .55),
    'produce_purple': ('plaster', [.09, .03, .07], .35), 'produce_leaf': ('plaster', [.28, .40, .11], .70),
    'goods': ('plaster', [.48, .42, .34], .80), 'goods_light': ('plaster', [.68, .64, .55], .80), 'goods_dark': ('glass', [.08, .10, .07], .25),
    # A glasshouse in a landmark's shell (glasshouse.py, plants.py).
    'path_tile': ('tile', [.46, .42, .36], .60), 'path_border': ('stone', [.58, .55, .48], .70), 'path_band': ('tile', [.14, .12, .10], .50),
    'path_inlay': ('tile', [.55, .42, .22], .50), 'kerb': ('wood', [.26, .19, .12], .85), 'soil': ('soil', [.055, .05, .03], .95),
    'pond_coping': ('stone', [.42, .40, .35], .75), 'pond_liner': ('concrete', [.04, .045, .04], .90), 'water': ('water', [.02, .035, .03], .03),
    'rail_iron': ('steel', [.05, .055, .05], .50), 'staging': ('wood', [.30, .22, .14], .75), 'terracotta': ('stone', [.42, .18, .09], .80),
    'urn': ('stone', [.40, .38, .33], .60), 'lantern_glow': ('light', [1.0, .82, .55], .40, .9),
    'leaf_dark': ('foliage', [.035, .09, .025], .55), 'leaf_mid': ('foliage', [.07, .17, .04], .50), 'leaf_light': ('foliage', [.16, .30, .06], .50),
    'leaf_red': ('foliage', [.22, .04, .05], .50), 'frond': ('foliage', [.06, .15, .035], .55), 'stem': ('foliage', [.10, .18, .05], .60),
    'stem_banana': ('foliage', [.18, .26, .08], .60), 'trunk_palm': ('wood', [.20, .16, .11], .90), 'trunk_fern': ('wood', [.09, .07, .045], .95),
    'flower_white': ('foliage', [.80, .78, .70], .50), 'flower_pink': ('foliage', [.65, .25, .40], .50), 'flower_yellow': ('foliage', [.75, .58, .12], .50),
    'flower_red': ('foliage', [.60, .05, .04], .50), 'lily_pad': ('foliage', [.07, .17, .04], .35), 'pitcher': ('foliage', [.20, .30, .07], .50),
    'pitcher_hood': ('foliage', [.45, .10, .08], .50),
    'floor_border': ('terrazzo', [.17, .15, .12], .35), 'floor_inlay': ('steel', [.30, .21, .09], .35),
    'floor_accent': ('terrazzo', [.36, .19, .11], .35), 'floor_light': ('terrazzo', [.55, .50, .42], .35),
}
GLB_PALETTE = {k: tuple(v[1:]) for k, v in PALETTE.items()}
CEILING = lambda kind: RULES['ceiling_m'].get(kind, RULES['ceiling_m']['default'])


# ------------------------------------------------------------------------------------------------------------ inputs
def outline_of(key, source=None):
    """The building's outline (and its tags): from local extracts (source: osm_local.Source) or, without one, from
    Overpass, asked briefly (indoor.BRIEF); either way cached with a receipt."""
    if source is not None:
        path, e = source.outline(key)
        return indoor.geometry(e), e.get('tags', {})
    typ, num = key.split('/')
    path = DL / 'osm' / f'{typ}-{num}-outline.json'
    fetch(indoor.OVERPASS, path, urllib.parse.urlencode({'data': f'[out:json][timeout:60];{typ}({num});out geom;'}).encode(), **indoor.BRIEF)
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
        # A level's floor: its spaces; corridors on a concourse are concourse. OSM leaves the foot or head of a stair or
        # escalator out of the platform or hall around it (an inner ring); such a ring, and any under 2 m2, is floor too
        # (the connector stands on it; a well opens where the connector needs one), not a room to be walled round.
        self.floor, self.fills = {}, {}
        for q in sorted({s['level'] for s in self.space}):
            fl = unary_union([s['geometry'] for s in self.space if s['level'] == q]).buffer(.02).buffer(-.02)
            lines = [c['geometry'] for c in self.d['connectors'] if q in c['levels'] and c['geometry'].geom_type != 'Point']
            fills = []
            for p in polygons(fl):
                for r in p.interiors:
                    hole = Polygon(r)
                    if hole.area < 2. or any(hole.intersects(l) for l in lines):
                        near = min((s for s in self.space if s['level'] == q), key=lambda s: s['geometry'].distance(hole))
                        fills.append((hole, near['kind']))
            self.fills[q] = fills
            self.floor[q] = unary_union([fl] + [g for g, k in fills]).buffer(.02).buffer(-.02) if fills else fl
        self.mapped_floor, self.spans = dict(self.floor), {}

    def level_floor(self, q):
        """A level's floor: its spaces, the rings filled as floor and the connectors' own runs on it."""
        return unary_union([s['geometry'] for s in self.space if s['level'] == q] + [g for g, k in self.fills.get(q, [])] +
                           self.spans.get(q, [])).buffer(.02).buffer(-.02)

    # ----------------------------------------------------------------------------------- tracks and platforms
    def tracks(self):
        """Trackbeds beside each platform: along the track for the platform's length and 3 m past each end, where the
        tunnels begin, from the platform's edge (meeting it without a gap) to 2.1 m or more past the track's centre."""
        self.trackbeds, self.tunnel_ends = {}, {}
        for q in self.floor:
            plats = [s for s in self.space if s['level'] == q and s['kind'] == 'platform']
            if not plats:
                continue
            pl = unary_union([s['geometry'] for s in plats])
            reach = pl.buffer(30)
            lines = []
            for t in self.d['tracks']:
                if (t['levels'] and t['levels'][0] == q) or (not t['levels'] and str(t['tags'].get('layer')) == str(int(q))):
                    g = t['geometry'].intersection(reach)
                    for part in getattr(g, 'geoms', [g]):
                        if part.geom_type == 'LineString' and part.length > 5:
                            lines.append((t, part))
            beds, ends = [], []
            for t, line in lines:
                ss = [line.project(Point(v)) for p in polygons(pl) for v in p.exterior.coords]
                s0, s1 = max(0., min(ss) - 3.), min(line.length, max(ss) + 3.)
                if s1 - s0 < 5:
                    continue
                seg = substring(line, s0, s1)
                half = max(RULES['trackbed_half_width_m'], pl.distance(seg) + .7)
                bed = strip(seg, 2 * half).difference(pl)
                away = fitout.far_side(seg, pl)
                beds.append((t, seg, bed, half, away))
                c = np.asarray(seg.coords)
                ends += [(c[0, :2], unit(c[1], c[0]), half, t, away), (c[-1, :2], unit(c[-2], c[-1]), half, t, away)]
            self.trackbeds[q] = beds
            self.tunnel_ends[q] = ends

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

    def ceiling_z(self, q):
        sp = [s for s in self.space if s['level'] == q]
        return self.z[q] + (max(CEILING(s['kind']) for s in sp) if sp else CEILING('default'))

    def build_connectors(self):
        """Stairs and escalators: treads, landings and inclines; where they pass between levels, a well in the upper
        floor as long as the headroom needs (guarded on the three sides no one steps off), a shaft from the lower
        ceiling to the upper floor with a soffit at headroom, and below it the connector open in the room (escalators
        with balustrades, handrails, comb plates and a clad truss; stairs with nosings, solid side walls and
        handrails)."""
        F = fitout.FIT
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
            P = lambda s, off=0., a=a, u=u, w=w: a + u * s + w * off
            half = c['width'] / 2
            esc = c['kind'] == 'escalator'
            top_lv, bot_lv = c['levels'][1], c['levels'][0]
            zt, zb = c['z_top'], c['z_bot']
            c['footprint'] = Polygon([P(0, -half - .15), P(run, -half - .15), P(run, half + .15), P(0, half + .15)])
            c['top_point'] = P(prof[0][2] / 2); c['bottom_point'] = P((prof[-1][1] + prof[-1][2]) / 2)
            s_top, s_bot = prof[0][2], prof[-1][1]          # where the top landing ends and the bottom landing begins
            K = []
            for kind, s0, s1, z in prof:
                if kind == 'landing':
                    K += [(s0, z), (s1, z)]
            K = [k for i, k in enumerate(K) if i == 0 or k[0] > K[i - 1][0] + 1e-6]
            zl = lambda s, K=K: fitout.line_z(K, s)
            span = lambda s0, s1, o: Polygon([P(s0, -o), P(s1, -o), P(s1, o), P(s0, o)])
            # The upper floor opens until the connector has dropped its headroom and the slab; the lower ceiling opens
            # where the connector passes through it.
            s_up = min(s_bot, max(s_top + .5, fitout.s_at(K, zt - RULES['soffit_clear_m'] - RULES['slab_m'])))
            c['open_run_m'] = s_up
            if top_lv != getattr(self, 'street_level', 0.):        # a station's level 0 is the street: no well in it
                self.holes.setdefault(top_lv, []).append(span(s_top, s_up, half + .15))
            zc_b = self.ceiling_z(bot_lv)
            shaft = zt > zc_b + .05
            s_lo1 = min(s_bot, fitout.s_at(K, zc_b - RULES['soffit_clear_m'])) if shaft else s_top
            s_lo0 = max(s_top, fitout.s_at(K, zc_b + (F['escalator_m']['truss'] if esc else 0.))) if esc else s_top
            if shaft and s_lo1 > s_lo0 + .2:
                self.holes.setdefault(('ceiling', bot_lv), []).append(span(s_lo0, s_lo1, half + .15))
            # The connector's own floor: OSM often leaves the foot or head of a stair or escalator out of the space around
            # it (a notch or a hole). The part of its run inside each level's room is that level's floor, so no
            # perimeter wall boxes it in: at the foot, from where it comes down through the ceiling; at the head, the
            # landing and the well.
            for q, g in ((bot_lv, span(s_lo0 if shaft else 0., run, half + .15)), (top_lv, span(0., s_up, half + .15))):
                if q in self.floor:
                    self.spans.setdefault(q, []).append(g)
                    self.floor[q] = self.level_floor(q)
            # Treads, landings and the incline: stairs stay solid down to the floor below, escalator landings are plates.
            top_mat = 'stair' if not esc else 'escalator_plate'
            for i, (kind, s0, s1, z) in enumerate(prof):
                q = span(s0, s1, half)
                if kind == 'incline':
                    za, zc = zt, zb
                    pts = [(*P(s0, -half), za), (*P(s1, -half), zc), (*P(s1, half), zc), (*P(s0, half), za)]
                    self.walk.quad('steel', *pts, (0, 0, 1)); self.coll.quad('steel', *pts, (0, 0, 1))
                    self.ramp_visual(c, P, s0, s1, half, za, zc)
                    continue
                depth = (z - min(zb, z) + .3) if not esc else .4
                for m in (self.visual, self.lod1, self.coll):
                    m.prism(top_mat, q, z - depth, z)
                self.walk.horizontal(top_mat, q, z, True)
                if not esc and i + 1 < len(prof) and prof[i + 1][0] == 'tread':
                    self.visual.prism('nosing', span(s1 - F['nosing_m'], s1 + .02, half), z - .03, z + .004)
            # The shaft between the lower ceiling and the upper floor: side walls and a soffit at headroom over the line.
            if shaft:
                for side in (-1, 1):
                    wall = Polygon([P(s_top, side * half), P(s_lo1, side * half), P(s_lo1, side * (half + .15)), P(s_top, side * (half + .15))])
                    for m in (self.visual, self.lod1, self.coll):
                        m.prism('wall_tile', wall, zc_b - .02, zt)
                self.visual.prism('wall_tile', span(s_top - .15, s_top, half + .15), zc_b - .02, zt - RULES['slab_m'])
                sof = lambda s: min(zt - RULES['slab_m'], max(zc_b, zl(s) + RULES['soffit_clear_m']))
                pts = sorted({s_up, s_lo1} | {k[0] for k in K if s_up < k[0] < s_lo1})
                for s0, s1 in zip(pts[:-1], pts[1:]):
                    quad = [(*P(s0, -half - .15), sof(s0)), (*P(s1, -half - .15), sof(s1)), (*P(s1, half + .15), sof(s1)), (*P(s0, half + .15), sof(s0))]
                    for m in (self.visual, self.lod1, self.coll):
                        m.quad('ceiling', *quad, (0, 0, -1))
                if s_lo1 > s_up + 1:
                    path = [(*P(s), sof(s) - .06) for s in pts]
                    self.visual.sweep('luminaire', path, [(-.08, -.05), (.08, -.05), (.08, 0.), (-.08, 0.)])
                    self.visual.sweep('diffuser', [(x, y, z - .051) for x, y, z in path], [(-.065, -.004), (.065, -.004), (.065, 0.), (-.065, 0.)], caps=False)
                    self.lights.append({'id': f"{c['src']['osm']}-strip", 'kind': 'strip', 'space': c['src']['osm'],
                                        'from_enu_m': [*map(lambda v: round(float(v), 2), P(s_up)), round(sof(s_up) - .14, 2)],
                                        'to_enu_m': [*map(lambda v: round(float(v), 2), P(s_lo1)), round(sof(s_lo1) - .14, 2)],
                                        'direction': [0, 0, -1], 'intensity': 'medium', 'colour_temperature_k': 4000})
            if esc:
                E = F['escalator_m']
                for side in (-1, 1):
                    o = side * half
                    fitout.side_solid(self.visual, 'escalator', P, K, .15, run - .15, o + side * .02, o + side * .05, lambda s: zl(s) - .1, lambda s: zl(s) + E['balustrade'])
                    fitout.side_solid(self.coll, 'escalator', P, K, .15, run - .15, o + side * .02, o + side * .05, lambda s: zl(s) - .1, lambda s: zl(s) + E['balustrade'])
                    fitout.side_solid(self.lod1, 'escalator', P, K, .15, run - .15, o + side * .02, o + side * .05, lambda s: zl(s) - .1, lambda s: zl(s) + E['balustrade'])
                    fitout.side_solid(self.visual, 'escalator', P, K, s_top, s_bot, o + side * .05, o + side * .16, lambda s: zl(s) - E['truss'], lambda s: zl(s) - .1)
                    fitout.newel_rail(self, P, K, .15, run - .15, o + side * .035, E['balustrade'] + .02, E['newel_radius'])
                pts = sorted({s_top, s_bot} | {k[0] for k in K if s_top < k[0] < s_bot})
                for s0, s1 in zip(pts[:-1], pts[1:]):
                    quad = [(*P(s0, -half - .16), zl(s0) - E['truss']), (*P(s1, -half - .16), zl(s1) - E['truss']),
                            (*P(s1, half + .16), zl(s1) - E['truss']), (*P(s0, half + .16), zl(s0) - E['truss'])]
                    self.visual.quad('escalator', *quad, (0, 0, -1)); self.lod1.quad('escalator', *quad, (0, 0, -1))
                for s0, z in ((s_top - E['comb'], zt), (s_bot, zb)):
                    self.visual.prism('comb', span(s0, s0 + E['comb'], half), z, z + .012, bottom=False)
            else:
                for side in (-1, 1):
                    o0, o1 = side * (half - .02), side * (half + .15)          # over the treads' ends, so no face is shared
                    for m in (self.visual, self.lod1, self.coll):
                        fitout.side_solid(m, 'wall_tile', P, K, 0., run, o0, o1, lambda s: zb - .3, lambda s: zl(s) + RULES['guard_m'] - .05)
                    fitout.side_solid(self.visual, 'coping', P, K, 0., run, side * (half - .04), side * (half + .17), lambda s: zl(s) + RULES['guard_m'] - .05, lambda s: zl(s) + RULES['guard_m'])
                    # A stone stringer along the wall over the treads' stepped ends, as stairs have (no dark crevice).
                    fitout.side_solid(self.visual, 'coping', P, K, 0., run, side * (half - .04), side * (half - .02), lambda s: zl(s) - .25, lambda s: zl(s) + .15)
                    fitout.handrail(self, P, K, s_top - F['handrail_extension_m'], s_bot + F['handrail_extension_m'], side * (half - .09), RULES['handrail_m'], brackets=side * (half - .02))
                if c['width'] >= 2.4:
                    fitout.handrail(self, P, K, s_top - F['handrail_extension_m'], s_bot + F['handrail_extension_m'], 0., RULES['handrail_m'])
                    for k in range(int((s_bot - s_top) / F['handrail_bracket_pitch_m']) + 1):
                        s = s_top + .3 + k * F['handrail_bracket_pitch_m']
                        if s < s_bot:
                            fitout.box3(self.visual, 'steel', P(s), u, .04, .04, zl(s), zl(s) + RULES['handrail_m'])
            # Guards round the well on the three sides no one steps off; at the street, stone parapets.
            o = half + .2
            for g0, g1 in ((P(s_top, -o), P(s_up, -o)), (P(s_top, o), P(s_up, o)), (P(s_up + .05, -o), P(s_up + .05, o))):
                fitout.guard(self, g0, g1, zt, solid_mat='parapet' if top_lv == 0. else None)
            self.features.append({'type': 'Feature', 'geometry': mapping(LineString([P(0), P(run)])), 'properties': {
                'feature': 'connector', 'kind': c['kind'], 'levels': c['levels'], 'top_m': round(c['z_top'], 2), 'bottom_m': round(c['z_bot'], 2),
                'rise_m': round(c['z_top'] - c['z_bot'], 2), 'run_m': round(run, 2), 'width_m': round(c['width'], 2), 'open_run_m': round(s_up, 2),
                **({'riser_m': round(c['riser'], 3), 'tread_m': c['tread'], 'risers': c['risers']} if c['kind'] == 'stairs' else
                   {'incline_degrees': RULES['escalator_incline_degrees'], 'visible_riser_m': RULES['escalator_visible_riser_m']}),
                'source': c['src']['osm']}})
            if c['kind'] == 'stairs':
                self.stairs_checked.append((c['riser'], c['tread']))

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
        """An escalator's visible steps on the incline, each with its yellow nose; the walkable surface is the incline."""
        r = RULES['escalator_visible_riser_m']
        n = max(1, int((za - zc) / r))
        tread, dz = (s1 - s0) / n, (za - zc) / n
        for k in range(n):
            sa, sb = s0 + k * tread, s0 + (k + 1) * tread
            z = za - (k + 1) * dz
            self.visual.prism('escalator_step', Polygon([P(sa, -half + .02), P(sb, -half + .02), P(sb, half - .02), P(sa, half - .02)]), z - .05, z, bottom=False)
            self.visual.prism('step_edge', Polygon([P(sb - .04, -half + .02), P(sb, -half + .02), P(sb, half - .02), P(sb - .04, half - .02)]), z, z + .002, bottom=False)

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
                    if q in self.floor and self.mapped_floor[q].distance(centre) > RULES['lift_shaft_m'] / 2 + .3:
                        pads.setdefault(q, []).append(shaft)
                continue
            for q, pt in ((c['levels'][1], c['top_point']), (c['levels'][0], c['bottom_point'])):
                if q not in self.floor or self.mapped_floor[q].distance(Point(pt)) <= .3:
                    continue
                u = c['down']; w = np.array([-u[1], u[0]]) * (c['width'] / 2 + .6)
                a, b = np.asarray(pt) - u * 1.8, np.asarray(pt) + u * 1.8
                pads.setdefault(q, []).append(Polygon([a - w, b - w, b + w, a + w]))
        for q, ps in pads.items():
            for pad in polygons(unary_union(ps)):
                fl = self.mapped_floor[q]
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
            self.floor[q] = self.level_floor(q)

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
        F = fitout.FIT
        self.obstacles = {q: [] for q in self.floor}
        self.columns = {}
        for q, fl in self.floor.items():
            z = self.z[q]
            sp = [s for s in self.space if s['level'] == q]
            ceil_h = max(CEILING(s['kind']) for s in sp)
            zc = z + ceil_h
            beds = self.trackbeds.get(q, [])
            bed = unary_union([b for _, _, b, _, _ in beds]) if beds else None
            whole = unary_union([fl] + ([bed] if bed is not None else [])).buffer(.01, join_style='mitre').buffer(-.01, join_style='mitre')
            holes = unary_union(self.holes.get(q, [])) if self.holes.get(q) else None
            floor_g = fl.difference(holes) if holes is not None else fl
            for g0, kind in [(s['geometry'], s['kind']) for s in sp] + self.fills.get(q, []):
                mat = 'brick_paver' if kind == 'platform' else 'floor_terrazzo'
                g = g0.intersection(floor_g)
                for m in (self.visual, self.lod1):
                    m.horizontal(mat, g, z, True)
                self.walk.horizontal(mat, g, z, True)
                self.coll.horizontal(mat, g, z, True)        # collision needs the floor's top face only
            tor = z - RULES['platform_above_rail_m']
            zs = tor - F['rail_height_m'] - F['plinth_m'][1]
            z0 = zs if bed is not None else z
            if bed is not None:
                for m in (self.visual, self.lod1, self.coll):
                    m.horizontal('concrete', bed, zs, True)
                    m.sides('trackwall_dark', bed, zs, z, outward=False)
                self.walk.horizontal('concrete', bed, zs, True)
                plats = unary_union([s['geometry'] for s in sp if s['kind'] == 'platform'])
                for t, line, b, half, away in beds:
                    heavy = t['tags'].get('railway') == 'subway'
                    gauge = RULES['gauge_m']['BART'] if heavy else RULES['gauge_m']['default']
                    fitout.track(self, t, line, gauge, tor, zs, away, zc, 'third_rail' if heavy else 'contact_wire')
                    self.features.append({'type': 'Feature', 'geometry': mapping(line), 'properties': {
                        'feature': 'track', 'level': q, 'rail_m': round(tor, 2), 'gauge_m': gauge, 'traction': 'third rail' if heavy else 'overhead wire',
                        'source': t['osm']}})
                    # A luminaire line over the trackway near its wall, lighting the track wall and the trains' sides.
                    lum = fitout.offset_line(line, away * (half - .8))
                    if lum is not None and lum.length > 8:
                        part = substring(lum, 2., lum.length - 2.)
                        zl = fitout.luminaire(self, part, zc)
                        near = min((s for s in sp if s['kind'] == 'platform'), key=lambda s: s['geometry'].distance(line))
                        (x0, y0), (x1, y1) = part.coords[0], part.coords[-1]
                        self.lights.append({'id': f"{t['osm']}-trackway", 'kind': 'ceiling_line', 'space': near['id'],
                                            'from_enu_m': [round(x0, 2), round(y0, 2), round(zl, 2)], 'to_enu_m': [round(x1, 2), round(y1, 2), round(zl, 2)],
                                            'direction': [0, 0, -1], 'intensity': 'medium', 'colour_temperature_k': 4000})
                    # Framed blank panels on the wall across the trackway, clear of the tunnel mouths.
                    far = fitout.offset_line(line, away * half)
                    if far is not None and far.length > 12:
                        fitout.wall_panels(self, substring(far, 3., far.length - 3.), -away * np.array([-unit(line.coords[0], line.coords[-1])[1], unit(line.coords[0], line.coords[-1])[0]]), z)
                for s in sp:
                    if s['kind'] != 'platform':
                        continue
                    edge = s['geometry'].boundary.intersection(bed.buffer(.3))
                    if not edge.is_empty:
                        band = edge.buffer(RULES['platform_edge_strip_m'], cap_style='flat').intersection(s['geometry'])
                        self.visual.prism('tactile', band, z, z + .006, bottom=False)
                        fitout.platform_edge(self, edge, s['geometry'], z)
                for end, out, half, t, away in self.tunnel_ends.get(q, []):
                    heavy = t['tags'].get('railway') == 'subway'
                    fitout.tunnel(self, end, out, half, zs, tor, RULES['gauge_m']['BART'] if heavy else RULES['gauge_m']['default'],
                                  'third_rail' if heavy else 'contact_wire', away)
            # Perimeter walls round the level's spaces and trackbeds, open where entries, connectors and tunnels meet
            # them; finished in layers (tile, band, plaster; beside the tracks dark, light, two stripes).
            band = whole.buffer(RULES['wall_m'], join_style='mitre').difference(whole)
            cut = self.openings_at(q, whole)
            mouths = [fitout.rect(np.asarray(e) + np.asarray(o) * RULES['wall_m'] / 2, o, RULES['wall_m'] + .6, 2 * h - .02)
                      for e, o, h, t, aw in self.tunnel_ends.get(q, [])]
            mouth = unary_union(mouths) if mouths else None
            wall = band.difference(cut) if cut is not None else band
            wall = wall.difference(mouth) if mouth is not None else wall
            track_wall = wall.intersection(bed.buffer(RULES['wall_m'] + .1)) if bed is not None else None
            station_wall = wall.difference(track_wall) if track_wall is not None else wall
            fitout.wall_layers(self, station_wall, z0, z, zc)
            if track_wall is not None:
                fitout.wall_layers(self, track_wall, zs, z, zc, track=True)
            for m in (self.lod1, self.coll):
                m.prism('wall_tile', wall, z0, zc)
            if cut is not None:
                lintel = band.intersection(cut)
                fitout.wall_layers(self, lintel, z + RULES['door_clear_height_m'] + .4, z, zc)
                for m in (self.lod1, self.coll):
                    m.prism('wall_tile', lintel, z + RULES['door_clear_height_m'] + .4, zc)
            if mouth is not None:
                over = band.intersection(mouth)
                fitout.wall_layers(self, over, tor + F['tunnel_m']['above_rail'], z, zc, track=True)
                for m in (self.lod1, self.coll):
                    m.prism('wall_tile', over, tor + F['tunnel_m']['above_rail'], zc)
            self.obstacles[q].append(wall)
            keep = [g for g in (cut.buffer(.1) if cut is not None else None, bed.buffer(RULES['wall_m'] + .2) if bed is not None else None) if g is not None]
            keep_out = unary_union(keep) if keep else None
            fitout.wall_trim(self, whole, keep_out, z, zc)
            # Ceilings, open over stairwells rising from this level; beams across every space but rooms (a platform's
            # run on over its trackways); columns on wide platforms.
            cholds = self.holes.get(('ceiling', q), [])
            ceil_g = whole.difference(unary_union(cholds)) if cholds else whole
            for m in (self.visual, self.lod1, self.coll):
                m.horizontal('ceiling', ceil_g, zc, False)
            clear = unary_union([c['footprint'] for c in self.conn if c['kind'] != 'lift' and q in c['levels']] +
                                [l['shaft'].buffer(1.) for l in getattr(self, 'lifts', []) if q in l['levels']] +
                                ([holes] if holes is not None else []))
            # A platform as people see it: OSM often maps an island platform as one half per track, so the halves that meet
            # make one island with one grid of beams, columns and signs.
            plat_geoms = [s['geometry'] for s in sp if s['kind'] == 'platform']
            islands = polygons(unary_union(plat_geoms).buffer(.05, join_style='mitre').buffer(-.05, join_style='mitre')) if plat_geoms else []
            self.columns[q] = []
            for g in islands:
                c, u, L, W = oriented_axes(g)
                fitout.beams(self, (g.union(bed) if bed is not None else g).intersection(ceil_g), c, u, L, W, zc)
                pts = fitout.column_points(g, c, u, L, W, None if clear.is_empty else clear)
                for p in pts:
                    fitout.column(self, p, z, zc)
                    self.obstacles[q].append(Point(p).buffer(F['column_radius_m'] + .04))
                    self.features.append({'type': 'Feature', 'geometry': mapping(Point(p)), 'properties': {
                        'feature': 'column', 'level': q, 'radius_m': F['column_radius_m'],
                        'source': 'rule: columns every 9 m along platforms 6 m wide or more (one row, two from 11 m)'}})
                self.columns[q] += pts
                for k in range(-int(L / 2 / F['sign_m']['platform_pitch']) - 1, int(L / 2 / F['sign_m']['platform_pitch']) + 2):
                    p = c + u * (k * F['sign_m']['platform_pitch'] + 6.)
                    if g.buffer(-2.).contains(Point(p)) and (clear.is_empty or clear.distance(Point(p)) > 1.5):
                        fitout.hanging_sign(self, p, u, z, zc)
            for s in sp:
                if s['kind'] in ('room', 'platform') or s['geometry'].area < 15:
                    continue
                c, u, L, W = oriented_axes(s['geometry'])
                fitout.beams(self, s['geometry'].intersection(ceil_g), c, u, L, W, zc)
                if s['kind'] == 'corridor' and L >= 12:
                    for k in range(-int(L / 2 / F['sign_m']['corridor_pitch']), int(L / 2 / F['sign_m']['corridor_pitch']) + 1):
                        p = c + u * k * F['sign_m']['corridor_pitch']
                        if s['geometry'].buffer(-1.).contains(Point(p)) and (clear.is_empty or clear.distance(Point(p)) > 1.5):
                            fitout.hanging_sign(self, p, u, z, zc)
                    w = np.array([-u[1], u[0]])
                    for side in (-1, 1):
                        line = LineString([c - u * (L / 2 - 2) + w * side * W / 2, c + u * (L / 2 - 2) + w * side * W / 2])
                        on = line.intersection(wall.buffer(.12))
                        for part in getattr(on, 'geoms', [on]):
                            if part.geom_type == 'LineString' and part.length > 4:
                                fitout.wall_panels(self, part, -w * side, z, margin=.5)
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
            # The door: on an edge shared with a corridor or hall rather than a room, the most open one (public, then with
            # leave such as access=permit, then closed: indoor.openness), then the longest.
            door_line = max(shared, key=lambda x: (x[0]['kind'] != 'room', indoor.openness(x[0].get('access')), x[1].length))[1]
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
                'room': r['id'], 'source': 'rule: one door per room on an edge shared with a corridor or hall, the most open one, then the longest'}})

    def barriers(self, q, z, zc):
        for b in self.d['barriers']:
            if not b['levels'] or b['levels'][0] != q:
                continue
            line = b['geometry']
            if b['kind'] == 'wall':
                g = strip(line, RULES['wall_m'])
                on_platforms = bool(self.trackbeds.get(q))
                z0 = z - (RULES['platform_above_rail_m'] + fitout.FIT['rail_height_m'] + fitout.FIT['plinth_m'][1] if on_platforms else 0)
                fitout.wall_layers(self, g, z0, z, zc, track=on_platforms)
                for m in (self.lod1, self.coll):
                    m.prism('wall_tile', g, z0, zc)
                self.obstacles[q].append(g)
                # A wall standing in a room (OSM's walls round escalator groups): a dark base at its foot and framed blank
                # panels on its long faces, like the station's other walls.
                self.visual.prism('wall_base', g.buffer(fitout.FIT['finish_proud_m'], join_style='mitre').difference(g), z, z + fitout.FIT['wall_base_m'], bottom=False)
                pts = list(line.coords)
                for a, b2 in zip(pts[:-1], pts[1:]):
                    if LineString([a, b2]).length < 4:
                        continue
                    u = unit(a, b2); w = np.array([-u[1], u[0]])
                    for side in (-1, 1):
                        off = w * side * (RULES['wall_m'] / 2)
                        fitout.wall_panels(self, LineString([np.asarray(a[:2]) + off, np.asarray(b2[:2]) + off]), w * side, z, margin=1.)
            elif b['kind'] == 'fare_gates':
                n = max(1, int(line.length / RULES['fare_gate_pitch_m']))
                for k in range(n + 1):
                    p = line.interpolate(k / n, normalized=True)
                    u = unit(line.interpolate(max(0, k / n - .01), normalized=True).coords[0], line.interpolate(min(1, k / n + .01), normalized=True).coords[0])
                    w = np.array([-u[1], u[0]])
                    fitout.fare_gate_cabinet(self, np.asarray(p.coords[0]), w, z)
                    self.obstacles[q].append(fitout.rect(p.coords[0], w, fitout.FIT['fare_gate_m']['length'], fitout.FIT['fare_gate_m']['width']))
                    if k < n:
                        nxt = line.interpolate((k + 1) / n, normalized=True)
                        mid = LineString([p, nxt]).interpolate(.5, normalized=True)
                        for side in (-1, 1):
                            paddle = strip(LineString([np.asarray(mid.coords[0]) + u * side * .06, np.asarray(mid.coords[0]) + u * side * .3]), .02)
                            self.visual.prism('glass', paddle, z + .45, z + .95)
                c = line.interpolate(.5, normalized=True)
                d = unit(line.coords[0], line.coords[-1])
                fitout.hanging_sign(self, np.asarray(c.coords[0]), np.array([-d[1], d[0]]), z, zc)
                zs = z + fitout.FIT['sign_m']['bottom'] + fitout.FIT['sign_m']['size'][1] / 2
                self.lights.append({'id': f"{b['osm']}-sign", 'kind': 'sign_glow', 'space': b['osm'], 'at_enu_m': [round(c.x, 2), round(c.y, 2), round(zs, 2)],
                                    'direction': [0, 0, 0], 'intensity': 'low', 'colour_temperature_k': 5000})
                self.features.append({'type': 'Feature', 'geometry': mapping(line), 'properties': {
                    'feature': 'fare_gates', 'level': q, 'network': b['tags'].get('network'), 'height_m': fitout.FIT['fare_gate_m']['height'],
                    'paddles_m': [.45, .95], 'source': b['osm']}})
            elif b['kind'] in ('fence', 'handrail'):
                g = strip(line, .06)
                for m in (self.visual, self.lod1, self.coll):
                    m.prism('steel', g, z, z + RULES['fence_m'])
                self.obstacles[q].append(g)

    def space_lights(self, s, zc):
        """Light fittings as meshes with their anchors: linear luminaires on rods under the beams along a space (rows
        3.5 m apart), a pendant in a room."""
        c, u, L, W = oriented_axes(s['geometry'])
        w = np.array([-u[1], u[0]])
        if s['kind'] == 'room':
            p = s['geometry'].representative_point()
            zl = fitout.pendant(self, (p.x, p.y), zc)
            self.lights.append({'id': f"{s['id']}-pendant", 'kind': 'pendant', 'space': s['id'], 'at_enu_m': [round(p.x, 2), round(p.y, 2), round(zl, 2)],
                                'direction': [0, 0, -1], 'intensity': 'low', 'colour_temperature_k': 3000})
            return
        n = max(1, int(W / RULES['light_spacing_m']))
        for k in range(n):
            off = (k + .5) * W / n - W / 2
            line = LineString([c + u * (L / 2 - 1) + w * off, c - u * (L / 2 - 1) + w * off]).intersection(s['geometry'].buffer(-.5))
            for part in getattr(line, 'geoms', [line]):
                if part.geom_type == 'LineString' and part.length > 2:
                    zl = fitout.luminaire(self, part, zc, beams_below=getattr(self, 'beams', True) and s['geometry'].area >= 15)
                    (x0, y0), (x1, y1) = part.coords[0], part.coords[-1]
                    self.lights.append({'id': f"{s['id']}-line{k}", 'kind': 'ceiling_line', 'space': s['id'], 'from_enu_m': [round(x0, 2), round(y0, 2), round(zl, 2)],
                                        'to_enu_m': [round(x1, 2), round(y1, 2), round(zl, 2)], 'direction': [0, 0, -1], 'intensity': 'medium',
                                        'colour_temperature_k': 4000})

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
            open_part = Polygon([a - np.array([-u[1], u[0]]) * (c['width'] / 2 + .15), a + u * c['open_run_m'] - np.array([-u[1], u[0]]) * (c['width'] / 2 + .15),
                                 a + u * c['open_run_m'] + np.array([-u[1], u[0]]) * (c['width'] / 2 + .15), a + np.array([-u[1], u[0]]) * (c['width'] / 2 + .15)])
            self.cuts.append({'type': 'Feature', 'geometry': mapping(open_part.buffer(.35, join_style='mitre')), 'properties': {
                'id': e['id'], 'kind': 'ground_opening', 'top_m': round(c['z_top'], 2), 'source': c['src']['osm']}})
        for l in getattr(self, 'lifts', []):
            if 0. in l['levels']:
                p = l['centre']
                zs = self.street((p.x, p.y), 10.)
                e = {'id': f"lift-{l['id'].replace('/', '-')}", 'kind': 'lift', 'level': 0., 'outside': [p.x + 1.6, p.y, zs],
                     'inside': [p.x, p.y, zs], 'width': 1.0, 'source': l['id']}
                self.entry_points.setdefault('street', []).append(e)

    def fittings(self):
        """Mapped fittings as props (ticket machines, kiosks, boards) and benches and bins on the platforms between the
        columns (street-library assets)."""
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
            c = np.asarray(p.coords[0])
            if t.get('information') == 'office' or t.get('amenity') == 'police':
                size, h, mat = (2.0, 2.5), 2.5, 'kiosk'
                fitout.kiosk(self, c, u, z, size, h, vis=self.props)
            elif t.get('information') in ('map', 'board'):
                size, h, mat = (.15, 1.2), 2.0, 'sign_blank'
                fitout.board(self, c, u, z, vis=self.props)
            else:
                size, h, mat = (.6, .9), 1.92, 'machine'
                fitout.ticket_machine(self, c, u, z, vis=self.props)
            fp = Polygon([c - u * size[0] / 2 - w * size[1] / 2, c + u * size[0] / 2 - w * size[1] / 2, c + u * size[0] / 2 + w * size[1] / 2, c - u * size[0] / 2 + w * size[1] / 2])
            self.obstacles[q].append(fp)
            self.features.append({'type': 'Feature', 'geometry': mapping(fp), 'properties': {'feature': 'fitting', 'kind': mat, 'level': q, 'height_m': h, 'source': f['osm']}})
        # Benches and bins along each platform's middle every 18 m, half a bay from the columns: street-library assets.
        for s in self.space:
            if s['kind'] != 'platform':
                continue
            c, u, L, W = oriented_axes(s['geometry'])
            yaw = math.degrees(math.atan2(u[1], u[0]))
            cols = [Point(p) for p in getattr(self, 'columns', {}).get(s['level'], [])]
            for k in range(1, int(L / 18) + 1):
                p = c + u * (k * 18 - L / 2)
                if cols and min(Point(p).distance(q) for q in cols) < 2.5:
                    p = p + u * fitout.FIT['column_spacing_m'] / 2
                if not s['geometry'].buffer(-1.2).contains(Point(p)) or (cols and min(Point(p).distance(q) for q in cols) < 2.5):
                    continue
                for asset, off in (('bench', 0.), ('litter_bin', 1.6)):
                    q = p + u * off
                    self.instances.append({'library': 'street', 'asset': asset, 'position_enu_m': [round(q[0], 3), round(q[1], 3), round(s['floor_m'], 3)], 'yaw_degrees_enu': round(yaw, 2)})
                    self.obstacles[s['level']].append(Point(q).buffer(.9 if asset == 'bench' else .3))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--osm', required=True, help='the building, e.g. way/160331904')
    ap.add_argument('--host', default='none', help='none, landmark:<id> or tile-building:<id>')
    ap.add_argument('--id')
    ap.add_argument('--osm-extract', nargs='+', default=[], metavar='FILE',
                    help='read OpenStreetMap from these extracts (.osm.pbf) instead of Overpass (as sources.osm.extracts does)')
    ap.add_argument('--overpass', action='store_true', help='ask Overpass even where the workspace has extracts (three tries, short waits)')
    ap.add_argument('--fit', choices=('auto', 'hall', 'glasshouse', 'mapped'), default='auto',
                    help="with a landmark host: how the interior fits its shell (auto: a glasshouse for a conservatory, the hall for a "
                         "package with an authored arcade, otherwise the mapped levels)")
    a = ap.parse_args()
    t0 = time.time()
    import osm_local
    source = None if a.overpass else osm_local.Source(a.osm_extract) if (a.osm_extract or osm_local.configured()) else None
    if source is None and not a.overpass:
        print('OSM: no extract (sources.osm.extracts or --osm-extract): asking Overpass briefly', flush=True)
    outline, tags = outline_of(a.osm, source)
    path, elements = indoor.download(a.osm, outline, source)
    data = indoor.parse(elements, outline)
    data['open'] = [{'osm': f"{e['type']}/{e['id']}", 'levels': indoor.levels(e.get('tags', {}).get('level')), 'geometry': indoor.geometry(e)}
                    for e in elements if e.get('tags', {}).get('highway') == 'pedestrian' and indoor.levels(e.get('tags', {}).get('level'))
                    and indoor.geometry(e) is not None and indoor.geometry(e).geom_type == 'Polygon' and indoor.geometry(e).intersects(outline.buffer(60))]
    pid = a.id or (str(tags.get('name', '')).lower().replace('/', ' ').replace(' ', '-') or a.osm.replace('/', '-')) + '-interior'
    pid = ''.join(ch for ch in pid if ch.isalnum() or ch == '-')
    host = {'kind': 'none'} if a.host == 'none' else {'kind': a.host.split(':')[0], 'id': a.host.split(':', 1)[1]}
    it = Interior(a.osm, outline, data, Ground(), host)
    it.rules, it.palette = RULES, PALETTE
    it.osm_via = source.via() if source is not None else None
    fit = a.fit
    if host['kind'] == 'landmark' and fit == 'auto':
        import mapped
        from common import LANDMARKS
        fit = 'glasshouse' if tags.get('building') in ('conservatory', 'greenhouse') else 'mapped' if mapped.applies(LANDMARKS / host['id']) else 'hall'
    if host['kind'] == 'landmark' and fit == 'mapped':
        # Mapped levels fitted to an OpenBuild shell (mapped.py): the shell's package is read, never written.
        import mapped
        from common import LANDMARKS
        it.elements, it.building = elements, tags
        it.shell = mapped.read_host(LANDMARKS / host['id'], host, outline)
        it.rules = {**RULES, 'mall': mapped.MALL}
        mapped.prepare(it)
        if not it.space:
            import package
            package.skip(it, pid, a.osm, tags, path, data, indoor.census(elements, outline))
            return
        mapped.entries(it); mapped.build(it)
        it.host = {'kind': 'landmark', 'id': host['id'], 'schema': it.shell['schema'], 'package_sha256': it.shell['sha256'], 'fit': mapped.fit_record(it)}
    elif host['kind'] == 'landmark' and fit == 'glasshouse':
        # A glasshouse fitted to a landmark's shell (glasshouse.py): the shell's package is read, never written.
        import glasshouse
        from common import LANDMARKS
        it.shell = glasshouse.read_host(LANDMARKS / host['id'], host, outline)
        it.host = {'kind': 'landmark', 'id': host['id'], 'schema': it.shell['schema'], 'package_sha256': it.shell['sha256'],
                   'fit': {'kind': 'glasshouse', 'interior': "the shell's floor under its glass, 0.45 m clear of the glazing; planting under the glass",
                           'drop_from_shell': 'its own interior planting and floor where this interior stands'}}
        it.rules = {**RULES, 'glasshouse': glasshouse.GLASS}
        it.beams = False
        glasshouse.prepare(it); glasshouse.entries(it); glasshouse.build(it)
    elif host['kind'] == 'landmark':
        # A hall fitted to a landmark's shell (hall.py): the shell's package is read, never written.
        import hall
        from common import LANDMARKS
        it.shell = hall.read_host(LANDMARKS / host['id'], host)
        it.host = {'kind': 'landmark', 'id': host['id'], 'schema': it.shell['schema'], 'package_sha256': it.shell['sha256'],
                   'fit': {'base_m': round(it.shell['base_m'], 3), 'arcade_m': it.shell['arcade_m'], 'bay_m': it.shell['bay_m'], 'eave_m': it.shell['eave_m'],
                           'interior': 'the footprint less the arcade: the shell\'s glass line is the interior\'s own glazing; upper floors closed'}}
        it.rules = {**RULES, 'hall': hall.HALL}
        it.beams = False
        hall.prepare(it); hall.entries(it); hall.build(it); it.fittings()
    else:
        it.levels(); it.spaces()
        if not it.space:
            import package
            package.skip(it, pid, a.osm, tags, path, data, indoor.census(elements, outline))   # nothing to build: say why, and stop
            return
        it.tracks(); it.connectors(); it.build_connectors(); it.landings(); it.build_lifts()
        it.find_entries(); it.street_entries(); it.build_levels(); it.fittings()
    import package
    package.write(it, pid, a.osm, tags, path, t0)


if __name__ == '__main__':
    main()

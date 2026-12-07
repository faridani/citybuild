"""Generic generators for structures OpenStreetMap maps as lines or points rather than as building parts: suspension
bridges and lattice towers. Their dimensions are measured (USGS 3DEP lidar, public domain) or mapped (OSM, ODbL;
Wikidata, CC0); the construction rules are textbook proportions, recorded in the package receipt. No AI.

    python -B structures.py bridge "Golden Gate Bridge" [--deck] [--render]
    python -B structures.py bridge "Bay Bridge" --near 37.8158,-122.3543 --colour white [--render]
    python -B structures.py tower --at 37.75523,-122.45284 --name "Sutro Tower" [--legs 3] [--render]

Suspension bridge: the deck line is the principal axis of every OSM highway way tagged bridge=* whose name or
bridge:name matches; the deck height, tower positions and tower tops come from the lidar profile along that line
(stations every 2 m: the corridor's highest return against the deck's median). Main cables hang as parabolas from the
tower tops to 3 m above the deck at mid-span; side spans run to anchorages at the deck ends (at most 0.45 of the main
span); suspenders every 15 m; stiffening trusses (depth span/170, at least 3 m) under the deck; tower legs taper 40% and
are tied by portal struts. Without --deck the package carries no road surface and cuts out only the tower legs, so the
generated road over the bridge stays the driving surface.
Self-anchored span (fewer than two towers on that straight line, as on the Bay Bridge's curved east span): stations run
along the mapped carriageway nearest the tower, the highest return within 40 m of any carriageway; the mid-line between
twin decks is the local frame; each deck's height is measured at its own way; each cable plane is followed in the survey
from the tower outwards, and a parabola fitted to it gives the span ends where it meets the decks. Rules: four legs on the
measured top footprint, shear links, box girders span/70 deep, cross beams every 30 m, suspenders every 10 m to the outer
deck edges, cable span/500 thick, anchored at the main-span end and looped under the decks at the back-span end.
--colour sets the paint where Wikidata has none (recorded in the receipt).
Lattice tower: the point cloud within 60 m is cut into horizontal slices; the lowest slices' clusters are the legs
(--legs, default 3 for communication towers, else 4), followed up slice by slice; rings and X bracing join the legs,
platforms stand where the slice outline widens (crossbars), and a mast continues to the highest return.
"""
import argparse
import collections
import hashlib
import json
import math
import re
import subprocess
import sys
from pathlib import Path

import numpy as np
import shapely
from shapely.geometry import LineString, Point, Polygon, mapping, MultiPoint

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import CODE, BLENDER, OPENBUILD_OUT, LIDAR_CACHE, LAT, LON, EAST, NORTH, DATUM
import snapshot
import lidarshape
import wikidata
import lidar_kit
from m2_common import export_package, H
from mesh import PALETTE

TOOL_FILES = ['structures.py', 'snapshot.py', 'lidarshape.py', 'wikidata.py', 'm2_common.py', 'builder.py', 'mesh.py', '../lidar_kit.py']
COLOURS = {'orange': (.62, .16, .05), 'red': (.45, .07, .05), 'white': (.72, .72, .70), 'grey': (.32, .33, .33), 'gray': (.32, .33, .33),
           'silver': (.45, .46, .46), 'green': (.13, .22, .15), 'blue': (.10, .17, .28), 'black': (.05, .05, .05)}


def slug(text):
    return re.sub(r'[^a-z0-9]+', '-', text.lower()).strip('-')[:60] or 'structure'


def paint(facts, default=(.30, .32, .32)):
    """A steel paint material from Wikidata colour (P462) labels when there are any."""
    rgb = default
    for label in (facts or {}).get('colours', []):
        for word, c in COLOURS.items():
            if word in str(label).lower():
                rgb = c
                break
    key = 'ob_steel_' + ''.join(f'{int(round(v * 255)):02x}' for v in rgb)
    PALETTE[key] = ([*rgb], .55)
    return key


def survey_box(box, key, depth, res):
    folder = LIDAR_CACHE / 'landmarks'
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f'{key}-d{depth}-r{res:g}-v2.npz'
    if path.exists():
        with np.load(path) as g:
            # Read again when an older version cached it with gaps the collections now configured may fill.
            if lidar_kit.current(g, lidar_kit.collections(lidarshape.BASE)):
                return {k: g[k] for k in ('dsm', 'dtm', 'hard', 'veg')} | {'origin': tuple(g['box'][:2]), 'res': res, 'points': int(g['points']),
                                                                           'receipts': json.loads(str(g['receipts']))}
    cloud = lidar_kit.Cloud(lidarshape.BASE, LIDAR_CACHE, LAT, LON, EAST, NORTH, DATUM, lidarshape.UA)
    pts, receipts = cloud.points(box, depth)
    grids = lidar_kit.grids(pts, box, res, ('dsm', 'dtm', 'hard', 'veg'))
    np.savez_compressed(path, **grids, box=np.array(box, float), points=len(pts['x']), receipts=json.dumps(receipts),
                        considered=json.dumps(lidar_kit.collections(lidarshape.BASE)))
    return {**grids, 'origin': box[:2], 'res': res, 'points': len(pts['x']), 'receipts': receipts}


def sample(G, layer, x, y):
    j = np.clip(((np.asarray(x) - G['origin'][0]) / G['res']).astype(int), 0, G[layer].shape[1] - 1)
    i = np.clip(((np.asarray(y) - G['origin'][1]) / G['res']).astype(int), 0, G[layer].shape[0] - 1)
    return G[layer][i, j]


# --------------------------------------------------------------------------------------------- suspension bridge
def bridge_ways(name):
    want = name.strip().lower()
    out = {}
    for p in snapshot.files():
        for e in json.loads(p.read_text(encoding='utf-8'))['elements']:
            t = e.get('tags', {})
            if e['type'] != 'way' or 'highway' not in t or t.get('bridge') in (None, 'no'):
                continue
            if want in str(t.get('bridge:name', '')).lower() or want in str(t.get('name', '')).lower():
                pts = [snapshot.enu(q['lon'], q['lat']) for q in e.get('geometry', []) if q]
                if len(pts) >= 2:
                    out[e['id']] = (t, pts)
    return [out[k] for k in sorted(out)]


def bridge_facts(name):
    """Wikidata facts through any OSM element named like the bridge that carries a wikidata tag (often the
    man_made=bridge outline rather than the road)."""
    want = name.strip().lower()
    for p in snapshot.files():
        for e in json.loads(p.read_text(encoding='utf-8'))['elements']:
            t = e.get('tags', {})
            if t.get('wikidata') and str(t.get('name', '')).strip().lower() == want:
                return wikidata.facts(t)
    qid = wikidata.search(name, 'bridge')
    return wikidata.facts({'wikidata': qid}) if qid else None


def build_bridge(args):
    ways = bridge_ways(args.name)
    if not ways:
        raise SystemExit(f'No OSM bridge way named {args.name!r} in the snapshot.')
    if args.near:
        # A bridge of several spans under one name (the Bay Bridge's west and east spans): the connected group of ways
        # (ends within 40 m) nearest the given point.
        lat_, lon_ = (float(v) for v in args.near.split(','))
        here = Point((lon_ - LON) * EAST, (lat_ - LAT) * NORTH)
        parent = list(range(len(ways)))
        def root(k):
            while parent[k] != k:
                parent[k] = parent[parent[k]]; k = parent[k]
            return k
        ends = [(np.asarray(ps[0]), np.asarray(ps[-1])) for _, ps in ways]
        for i_ in range(len(ways)):
            for j_ in range(i_ + 1, len(ways)):
                if min(np.linalg.norm(a_ - b_) for a_ in ends[i_] for b_ in ends[j_]) < 40:
                    parent[root(i_)] = root(j_)
        groups = {}
        for k in range(len(ways)):
            groups.setdefault(root(k), []).append(k)
        best = min(groups.values(), key=lambda g: min(LineString(ways[k][1]).distance(here) for k in g))
        ways = [ways[k] for k in sorted(best)]
    tags0 = ways[0][0]
    pts = np.array([q for _, ps in ways for q in ps])
    c = pts.mean(axis=0)
    u = np.linalg.svd(pts - c)[2][0]
    if u[0] < 0 or (abs(u[0]) < 1e-9 and u[1] < 0):
        u = -u
    s = (pts - c) @ u
    s0, s1 = float(s.min()), float(s.max())
    n = np.array([-u[1], u[0]])
    lanes = max(int(float(str(t.get('lanes', '2')).split(';')[0] or 2)) for t, _ in ways)
    width = float(re.sub(r'[^0-9.]', '', str(tags0.get('width', ''))) or (lanes * 3.7 + 6 if len(ways) == 1 else lanes * 2 * 3.7 / 2 + 6))
    width = max(12., min(width, 40.))
    a = c + u * s0; b = c + u * s1
    box = (math.floor(min(a[0], b[0]) - 60), math.floor(min(a[1], b[1]) - 60), math.ceil(max(a[0], b[0]) + 60), math.ceil(max(a[1], b[1]) + 60))
    key = 'bridge-' + slug(args.name)
    G = survey_box(box, key, args.lidar_depth, 1.)
    from scipy import ndimage
    st = np.arange(s0, s1, 2.)
    deck_raw = []; top = []
    for sv in st:
        q = c + u * sv
        across = np.linspace(-width / 2 - 10, width / 2 + 10, 25)
        xs = q[0] + n[0] * across; ys = q[1] + n[1] * across
        h = sample(G, 'hard', xs, ys)[np.abs(across) <= width / 3]; d = sample(G, 'dsm', xs, ys)
        h = h[np.isfinite(h)]
        deck_raw.append(float(np.percentile(h, 75)) if len(h) >= 3 else np.nan)   # upper quartile: not the ground seen through gaps
        top.append(float(np.nanmax(d)))
    deck_raw = np.array(deck_raw); top = np.array(top)
    rough = ndimage.median_filter(np.where(np.isfinite(deck_raw), deck_raw, np.nanmedian(deck_raw)), 41)
    # Towers: the highest return's local maxima (200 m window) standing 40 m over the deck across at least 8 m of
    # stations (a lamp post or a bird is one station wide; the cable saddles sit on the towers).
    excess = top - rough
    towers = []
    for m_ in np.nonzero((top == ndimage.maximum_filter(top, 101)) & (excess > 40))[0]:
        lo = hi = m_
        while lo > 0 and excess[lo - 1] > 40:
            lo -= 1
        while hi < len(st) - 1 and excess[hi + 1] > 40:
            hi += 1
        if hi - lo >= 4 and all(abs(st[m_] - sv) > 100 for sv, _ in towers):
            towers.append((float(st[m_]), float(top[m_])))
    towers.sort()
    if len(towers) < 2:
        # Fewer than two towers on a straight axis: a single-tower (self-anchored) span, often on a curved alignment,
        # whose tower can stand outside the straight band. Measured along the mapped decks instead.
        return build_self_anchored(args, ways, G)
    if not towers:
        raise SystemExit(f'The lidar profile shows no tower along {args.name!r}.')
    near_tower = np.zeros(len(st), bool)
    for sv, _ in towers:
        near_tower |= np.abs(st - sv) < 25
    good = np.isfinite(deck_raw) & ~near_tower & (np.abs(deck_raw - rough) < 6)
    deck = ndimage.median_filter(np.interp(st, st[good], deck_raw[good]), 21)
    zdeck = lambda sv: float(np.interp(sv, st, deck))
    # Measured deck width: the run of cells at deck height across the main span.
    widths = []
    for sv in np.linspace(towers[0][0], towers[-1][0], 24)[1:-1]:
        q = c + u * sv
        across = np.arange(-30, 30.01, .5)
        h = sample(G, 'hard', q[0] + n[0] * across, q[1] + n[1] * across)
        at = np.isfinite(h) & (np.abs(h - zdeck(sv)) < 2.5)
        if at[len(across) // 2]:
            i0 = i1 = len(across) // 2
            while i0 > 0 and at[i0 - 1]:
                i0 -= 1
            while i1 < len(across) - 1 and at[i1 + 1]:
                i1 += 1
            widths.append(across[i1] - across[i0] + .5)
    if len(widths) >= 5:
        width = float(np.clip(np.median(widths), 12., 40.))
    qid = args.wikidata or next((t.get('wikidata') for t, _ in ways if t.get('wikidata')), None)
    # Search by the bridge's full mapped name ("San Francisco-Oakland Bay Bridge", not the short "Bay Bridge").
    full = collections.Counter(str(t.get('bridge:name') or t.get('name') or '') for t, _ in ways).most_common(1)[0][0] or args.name
    facts = wikidata.facts({'wikidata': qid}) if qid else bridge_facts(full if args.name.lower() in full.lower() else args.name)
    steel = paint({'colours': [args.colour]} if args.colour else facts)
    # Cables: the measured highest return between the anchorages (towers bridged by interpolation), which is the main
    # cable itself; the anchorages are where it comes down to the deck outside the outer towers.
    first, last = towers[0][0], towers[-1][0]
    # One tower: a self-anchored span (the Bay Bridge's east span), its cable running down into the deck on both sides.
    main = max(t2[0] - t1[0] for t1, t2 in zip(towers, towers[1:])) if len(towers) > 1 else 1200.
    excess = top - deck
    def anchor(start, step):
        i = int(np.argmin(np.abs(st - start)))
        while 0 <= i + step < len(st) and excess[i] > 4 and abs(st[i] - start) < .6 * main:
            i += step
        return float(st[i])
    anchors = (anchor(first - 26, -1), anchor(last + 26, 1))
    span = (st >= anchors[0]) & (st <= anchors[1])
    clean = ndimage.median_filter(np.where(near_tower, np.nan, top), 5)
    ok = span & np.isfinite(clean) & ~near_tower
    cs = np.concatenate([st[ok], [sv for sv, _ in towers]])
    cz = np.concatenate([clean[ok], [zt - 1 for _, zt in towers]])
    order = np.argsort(cs); cs = cs[order]; cz = cz[order]
    sel = [0]
    for i in range(1, len(cs)):
        if cs[i] - cs[sel[-1]] >= 5.9 or i == len(cs) - 1:
            sel.append(i)
    cs = cs[sel]; cz = np.maximum(cz[sel], np.array([zdeck(sv) + 1.5 for sv in cs]))
    depth = max(3., main / 170)
    origin = [round(float(c[0]), 2), round(float(c[1]), 2), 0.]
    L = lambda sv, off, z: (*(c + u * sv + n * off - np.array(origin[:2])), z)
    legs_a = max(4., (towers[0][1] - zdeck(towers[0][0])) / 22)

    def build(m, lod, mode):
        step = 15. if lod <= 1 else 45.
        for side_ in (-1, 1):
            off = side_ * width / 2
            pts_ = [L(sv, off, z) for sv, z in zip(cs, cz)]
            m.tube(pts_[::1 if lod == 0 else 2], max(.3, main / 2800) * (1 if lod < 3 else 2), steel, 10 if lod == 0 else 6)
            if lod < 3:
                for sv in np.arange(anchors[0] + step, anchors[1] - step / 2, step):
                    if any(abs(sv - t[0]) < legs_a for t in towers):
                        continue
                    zc = float(np.interp(sv, cs, cz)); zd = zdeck(sv)
                    if zc - zd > 1.2:
                        m.tube([L(sv, off, zd), L(sv, off, zc)], .09 if lod == 0 else .15, steel, 4)
            # Stiffening truss: top and bottom chords with verticals and diagonals.
            # The stiffening truss spans the suspended structure; approaches beyond the anchorages get a plain girder.
            chord = [L(sv, off, zdeck(sv) - .4) for sv in np.arange(anchors[0], anchors[1] + .1, 10.)]
            low = [L(sv, off, zdeck(sv) - .4 - depth) for sv in np.arange(anchors[0], anchors[1] + .1, 10.)]
            for a0, a1 in ((s0, anchors[0]), (anchors[1], s1)):
                if a1 - a0 > 10:
                    g = [L(sv, off, zdeck(sv) - 1.2) for sv in np.arange(a0, a1 + .1, 10.)]
                    for p_, q_ in zip(g, g[1:]):
                        m.beam(p_, q_, .8, 1.8, steel)
            for row in (chord, low):
                for p, q in zip(row, row[1:]):
                    m.beam(p, q, .6, .6, steel)
            if lod <= 1:
                pitch = 7.6 if lod == 0 else 15.2
                ss = np.arange(anchors[0], anchors[1], pitch)
                for j, sv in enumerate(ss):
                    m.beam(L(sv, off, zdeck(sv) - .4), L(sv, off, zdeck(sv) - .4 - depth), .35, .35, steel)
                    if j + 1 < len(ss):
                        s2 = ss[j + 1]
                        a_, b_ = (L(sv, off, zdeck(sv) - .4), L(s2, off, zdeck(s2) - .4 - depth)) if j % 2 else (L(sv, off, zdeck(sv) - .4 - depth), L(s2, off, zdeck(s2) - .4))
                        m.beam(a_, b_, .3, .3, steel)
        # Floor beams under the deck between the trusses.
        for sv in np.arange(anchors[0], anchors[1], 7.6 if lod == 0 else 30.):
            m.beam(L(sv, -width / 2, zdeck(sv) - .4 - depth), L(sv, width / 2, zdeck(sv) - .4 - depth), .5, .5, steel)
        if args.deck:
            ss = np.arange(s0, s1 + .1, 5.)
            for s_a, s_b in zip(ss, ss[1:]):
                m.quad([L(s_a, -width / 2, zdeck(s_a)), L(s_b, -width / 2, zdeck(s_b)), L(s_b, width / 2, zdeck(s_b)), L(s_a, width / 2, zdeck(s_a))], 'asphalt')
        # Towers: two tapering legs, portal struts.
        for sv, zt in towers:
            # In water (the surface 30-50 m around the tower within 3 m of sea level) the legs go 2 m under the water line.
            ring_ = c + u * sv + np.array([[math.cos(a_) * r_, math.sin(a_) * r_] for r_ in (30, 40, 50) for a_ in np.linspace(0, 2 * math.pi, 16, endpoint=False)])
            water = float(np.nanmin(sample(G, 'dsm', ring_[:, 0], ring_[:, 1]))) < -DATUM + 3
            base = (-DATUM if water else float(np.nanmin(sample(G, 'dtm', *(c + u * sv + n * np.linspace(-width, width, 9)[:, None]).T)))) - 2
            for side_ in (-1, 1):
                off = side_ * (width / 2 + legs_a * .45)
                for z0, z1 in zip(np.linspace(base, zt, 7)[:-1], np.linspace(base, zt, 7)[1:]):
                    f0 = 1 - .4 * (z0 - base) / (zt - base); f1 = 1 - .4 * (z1 - base) / (zt - base)
                    a0 = legs_a * f0 / 2; a1 = legs_a * f1 / 2; b0 = a0 * 1.5; b1 = a1 * 1.5
                    ring0 = [L(sv - b0, off - a0, z0), L(sv + b0, off - a0, z0), L(sv + b0, off + a0, z0), L(sv - b0, off + a0, z0)]
                    ring1 = [L(sv - b1, off - a1, z1), L(sv + b1, off - a1, z1), L(sv + b1, off + a1, z1), L(sv - b1, off + a1, z1)]
                    for k_ in range(4):
                        j_ = (k_ + 1) % 4
                        m.quad([ring0[k_], ring0[j_], ring1[j_], ring1[k_]], steel)
                    if z1 >= zt - 1e-6:
                        m.quad(ring1, steel)
            zd = zdeck(sv)
            for zs in [zd - depth - 1] + list(np.linspace(zd + (zt - zd) * .35, zt - 2, 4 if lod < 3 else 2)):
                f = 1 - .4 * (zs - base) / (zt - base)
                m.beam(L(sv, -(width / 2 + legs_a * .45), zs), L(sv, width / 2 + legs_a * .45, zs), legs_a * f * .8, 3., steel)

    legs = [Point(*(c + u * sv + n * side_ * (width / 2 + legs_a * .45))).buffer(legs_a * 1.2, join_style=2) for sv, _ in towers for side_ in (-1, 1)]
    corridor = LineString([c + u * s0, c + u * s1]).buffer(width / 2 + 4, cap_style=2)
    cut = corridor if args.deck else shapely.union_all(legs)
    pid = args.id or slug(args.name) + '-bridge'
    out = (args.out or OPENBUILD_OUT / pid).resolve()
    source = {'id': pid, 'name': args.name, 'origin_enu_m': origin, 'cut': mapping(cut.simplify(.05)),
              'reservation': {'id': 'landmark/' + pid, 'footprint': mapping(cut.buffer(1., join_style=2).simplify(.05))},
              'reservation_note': 'OpenBuild structures: the deck corridor' if args.deck else 'OpenBuild structures: the tower legs only (the generated road stays the deck)',
              'sources': [{'what': f'Deck line from {len(ways)} OSM bridge way(s)', 'url': 'https://www.openstreetmap.org/', 'licence': 'ODbL 1.0', 'date_fetched': 'workspace OSM snapshot'},
                          {'what': f'Deck height, tower positions and tops: USGS 3DEP lidar, {G["points"]} points', 'url': lidarshape.BASE, 'licence': 'Public domain', 'date_fetched': 'cached EPT nodes'}]
                         + ([{'what': f'Facts of {facts["qid"]}', 'url': facts['url'], 'licence': 'CC0 1.0', 'date_fetched': 'downloads/wikidata'}] if facts and 'error' not in facts else []),
              'dimensions': {'deck_width_m': width, 'span_m': round(main, 1), 'towers': [{'station_m': round(sv - s0, 1), 'top_m': round(zt, 1)} for sv, zt in towers],
                             'deck_m': [round(float(deck.min()), 1), round(float(deck.max()), 1)], 'truss_depth_m': round(depth, 2), 'anchorages_m': [round(anchors[0] - s0, 1), round(anchors[1] - s0, 1)]},
              'authored_dimensions': {'rules': 'cable sag to 3 m above the deck at mid-span; side spans at most 0.45 of the main span; suspenders every 15 m; truss depth span/170 (>= 3 m); legs taper 40%, section span/22 x 1.5'},
              'generator_files': TOOL_FILES, 'terrain_policy': 'Retain underlying terrain; tower legs stand 2 m below the measured ground or water.'}
    notes = ['Measured: deck height, tower positions and heights (USGS 3DEP lidar). Mapped: deck line (OSM).',
             'Rule-based: cable sag, side-span length, suspender spacing, truss and tower proportions (structures.py).']
    return finish(args, source, build, notes, {'lidar_points': G['points'], 'nodes': G['receipts'], 'wikidata': facts})


# --------------------------------------------------------------------------------------------- self-anchored span
FOOT_WAYS = {'cycleway', 'footway', 'path', 'pedestrian', 'steps', 'bridleway', 'track'}


def chain_lines(ways):
    """The group's road ways (no cycle or foot ways) joined end to start (within 1.5 m) into one line per carriageway."""
    lines = [list(map(tuple, ps)) for t, ps in ways if t.get('highway') not in FOOT_WAYS]
    joined = True
    while joined:
        joined = False
        for i in range(len(lines)):
            for j in range(len(lines)):
                if i != j and math.dist(lines[i][-1], lines[j][0]) < 1.5:
                    lines[i] = lines[i] + lines[j][1:]; del lines[j]; joined = True
                    break
            if joined:
                break
    return [LineString(ps) for ps in lines if len(ps) >= 2]


def build_self_anchored(args, ways, G):
    """A single-tower self-anchored suspension span measured along its mapped carriageways (the San Francisco-Oakland Bay
    Bridge's east span): the tower is the highest return within 40 m of any deck; stations run along the carriageway nearest
    it, with the mid-line between the twin decks as the local frame; each deck's height is measured at its own way; each
    cable plane is followed in the survey from the tower outwards (its offset across and its height) until it reaches the
    decks, which gives the back and main spans. Rules: four-legged tower on the measured top footprint, shear links every
    15 m; box girders span/70 deep; cross beams between the decks every 30 m; suspenders every 10 m to the decks' outer
    edges; the cable is anchored in the decks at the end of the main span and loops under them at the end of the back span."""
    from scipy import ndimage
    roads = chain_lines(ways)
    if not roads:
        raise SystemExit(f'No road deck among the OSM ways named {args.name!r}.')
    # Tower: the highest return within 40 m of any carriageway, standing 40 m over the deck there.
    best = None
    if args.near:
        lat_, lon_ = (float(v) for v in args.near.split(','))
        here = np.array([(lon_ - LON) * EAST, (lat_ - LAT) * NORTH])
    for line in roads:
        for sv in np.arange(0, line.length, 2.):
            p = np.array(line.interpolate(sv).coords[0]); q = np.array(line.interpolate(min(line.length, sv + 1.)).coords[0])
            if args.near and np.linalg.norm(p - here) > 1000:
                continue
            u_ = (q - p) / max(1e-9, np.linalg.norm(q - p)); n_ = np.array([-u_[1], u_[0]])
            across = np.arange(-40, 40.01, 1.); xs = p[0] + n_[0] * across; ys = p[1] + n_[1] * across
            d = sample(G, 'dsm', xs, ys); h = sample(G, 'hard', xs, ys)[np.abs(across) <= 8]; h = h[np.isfinite(h)]
            if not np.isfinite(d).any() or len(h) < 3:
                continue
            k = int(np.nanargmax(d))
            if d[k] - np.percentile(h, 40) > 40 and (best is None or d[k] > best[0]):
                best = (float(d[k]), float(xs[k]), float(ys[k]))
    if best is None:
        raise SystemExit(f'The lidar profile shows no tower along {args.name!r}.')
    ztop, T = best[0], np.array(best[1:])
    near = sorted(roads, key=lambda l: l.distance(Point(*T)))
    R = near[0]
    O = next((l for l in near[1:] if l.distance(Point(*T)) < 80 and l.distance(R) < 80), None)
    sR = R.project(Point(*T))
    st = np.arange(max(-sR, -1200.), min(R.length - sR, 1200.), 2.)
    mids, us, ns, gaps, pa, pb = [], [], [], [], [], []
    for sv in st:
        p = np.array(R.interpolate(sR + sv).coords[0]); q = np.array(R.interpolate(min(R.length, sR + sv + 1.)).coords[0])
        if np.linalg.norm(q - p) < 1e-6:
            q = p; p = np.array(R.interpolate(sR + sv - 1.).coords[0])
        u_ = (q - p) / np.linalg.norm(q - p)
        if O is not None:
            w_ = np.array(O.interpolate(O.project(Point(*p))).coords[0]); gap = float(np.linalg.norm(w_ - p))
            n_ = (w_ - p) / gap if gap > 1 else np.array([-u_[1], u_[0]])
        else:
            w_ = p; gap = 0.; n_ = np.array([-u_[1], u_[0]])
        mids.append((p + w_) / 2); us.append(u_); ns.append(n_); gaps.append(gap); pa.append(p); pb.append(w_)
    mids, us, ns, gaps, pa, pb = map(np.array, (mids, us, ns, gaps, pa, pb))
    at = lambda arr, sv: np.array([np.interp(sv, st, arr[:, k]) for k in range(arr.shape[1])]) if arr.ndim == 2 else float(np.interp(sv, st, arr))
    near_tower = np.abs(st) < 30
    # Each deck's height at its own way: the upper quartile of hard returns within a third of a lane group of it.
    def deck_profile(line_pts):
        raw = []
        for p, u_ in zip(line_pts, us):
            n_ = np.array([-u_[1], u_[0]]); across = np.linspace(-8, 8, 17)
            h = sample(G, 'hard', p[0] + n_[0] * across, p[1] + n_[1] * across); h = h[np.isfinite(h)]
            raw.append(float(np.percentile(h, 75)) if len(h) >= 3 else np.nan)
        raw = np.array(raw)
        # A deck rises and falls slowly: returns more than 1.5 m off an 80 m running median are vehicles, gantries or lamps.
        rough = ndimage.median_filter(np.where(np.isfinite(raw), raw, np.nanmedian(raw)), 41)
        good = np.isfinite(raw) & ~near_tower & (np.abs(raw - rough) < 1.5)
        return ndimage.median_filter(np.interp(st, st[good], raw[good]), 41)
    za = deck_profile(pa); zb = deck_profile(pb) if O is not None else za
    zmax = np.maximum(za, zb)
    def deck_width(line_pts, z, side):
        # Across the deck from the mid-line (or 14 m inside a single deck) to 14 m outside its way: the spread (3rd to 97th
        # percentile) of hard returns at deck height, so that gaps in the survey do not cut it short.
        out = []
        for i in np.nonzero((np.abs(st) > 40) & (np.abs(st) < 300))[0][::5]:
            p = line_pts[i]; outward = ns[i] * side
            inner = gaps[i] / 2 - .5 if O is not None else 14.
            across = np.arange(-inner, 14.01, .5)
            h = sample(G, 'hard', p[0] + outward[0] * across, p[1] + outward[1] * across); ok_ = np.isfinite(h) & (np.abs(h - z[i]) < 1.5)
            if ok_.sum() >= 15:
                out.append(float(np.percentile(across[ok_], 97) - np.percentile(across[ok_], 3) + .5))
        return float(np.clip(np.median(out), 12., 40.)) if len(out) >= 5 else 24.
    wa = deck_width(pa, za, -1); wb = deck_width(pb, zb, 1) if O is not None else wa
    # Cable planes: from the tower outwards, the highest return on each side of the mid-line, continuous in offset and
    # falling away from the tower, until it comes within 3 m of the decks.
    i_t = int(np.argmin(np.abs(st)))
    clear = int(math.ceil(12 / 2.))   # stations: start 12 m from the tower, outside its top footprint
    cables, ends = {}, {}
    for side in (-1, 1):
        reach = float(np.max(gaps)) / 2 + (wa if side < 0 else wb) / 2 + 8
        pts_ = []
        for step in (-1, 1):
            prev = None; miss = 0; last = []
            for i in range(i_t + step * clear, i_t + step * 600, step * 2):
                if not 0 <= i < len(st):
                    break
                across = side * np.arange(0, reach, .5); m_ = mids[i]; n_ = ns[i]
                d = sample(G, 'dsm', m_[0] + n_[0] * across, m_[1] + n_[1] * across)
                okc = np.isfinite(d) & (d > zmax[i] + 3)
                if prev is not None:
                    okc &= (np.abs(across - prev[0]) < 6) & (d < prev[1] + 2)
                if not okc.any():
                    miss += 1
                    if miss >= 3:
                        break
                    continue
                k = int(np.argmax(np.where(okc, d, -1e9))); miss = 0
                prev = (float(across[k]), float(d[k])); last.append((float(st[i]), *prev))
            far = np.array([q for q in last if abs(q[0]) > 40])
            if len(far) >= 6:
                a_, b_, c_ = np.polyfit(far[:, 0], far[:, 2], 2)
                sv = float(far[-1, 0]); zprev = np.inf
                while abs(sv - far[-1, 0]) < 120:
                    zc = a_ * sv * sv + b_ * sv + c_
                    if zc - float(np.interp(sv, st, zmax)) < 1. or zc > zprev:
                        break
                    zprev = zc; sv += step
                ends.setdefault(step, []).append(sv)
            pts_ += last
        pts_ = sorted(set(pts_))
        cables[side] = np.array(pts_) if pts_ else np.zeros((0, 3))
    if any(len(c_) < 10 for c_ in cables.values()) or len(ends) < 2:
        raise SystemExit(f'The survey does not show the cables of {args.name!r} clearly enough to follow.')
    s_lo, s_hi = float(np.mean(ends[-1])), float(np.mean(ends[1]))
    spans = sorted([(abs(s_lo), 'lo'), (abs(s_hi), 'hi')])
    back, main = spans[0][0], spans[1][0]
    loop_end = s_lo if spans[0][1] == 'lo' else s_hi
    anchor_end = s_hi if loop_end == s_lo else s_lo
    za_ = lambda sv: float(np.interp(sv, st, za)); zb_ = lambda sv: float(np.interp(sv, st, zb)); gap_ = lambda sv: float(np.interp(sv, st, gaps))
    edge = lambda side, sv: side * (gap_(sv) / 2 + (wa if side < 0 else wb) / 2)
    zdk = lambda side, sv: za_(sv) if side < 0 else zb_(sv)
    # Smooth each cable plane and close it at the deck ends (its outer edge, deck level).
    cable_fn = {}
    for side, c_ in cables.items():
        c_ = c_[(c_[:, 0] > s_lo) & (c_[:, 0] < s_hi)]
        cs = np.concatenate([[s_lo], c_[:, 0], [s_hi]])
        co = np.concatenate([[edge(side, s_lo)], ndimage.median_filter(c_[:, 1], 5), [edge(side, s_hi)]])
        cz = np.concatenate([[zdk(side, s_lo)], ndimage.median_filter(c_[:, 2], 5), [zdk(side, s_hi)]])
        k_ = int(np.searchsorted(cs, 0.)); o_ = float(np.interp(0., cs, co))
        cs = np.insert(cs, k_, 0.); co = np.insert(co, k_, o_); cz = np.insert(cz, k_, ztop - 1.5)
        cable_fn[side] = (cs, co, cz)
    depth = max(3., main / 70)
    # Tower footprint: cells within 15 m of the highest return and within 10 m of its height, in the local frame.
    ys_, xs_ = np.mgrid[0:G['dsm'].shape[0], 0:G['dsm'].shape[1]]
    X = G['origin'][0] + (xs_ + .5) * G['res']; Y = G['origin'][1] + (ys_ + .5) * G['res']
    sel = (np.hypot(X - T[0], Y - T[1]) < 15) & np.nan_to_num(G['dsm'] >= ztop - 10)
    ut, nt = at(us, 0.), at(ns, 0.)
    fa = (X[sel] - T[0]) * ut[0] + (Y[sel] - T[1]) * ut[1]; fc = (X[sel] - T[0]) * nt[0] + (Y[sel] - T[1]) * nt[1]
    La = float(max(8., np.ptp(fa) + G['res'])); Lc = float(max(8., np.ptp(fc) + G['res']))
    Tc = T + ut * float((fa.max() + fa.min()) / 2) + nt * float((fc.max() + fc.min()) / 2)
    ring_ = Tc + np.array([[math.cos(a_) * r_, math.sin(a_) * r_] for r_ in (30, 40, 50) for a_ in np.linspace(0, 2 * math.pi, 16, endpoint=False)])
    water = float(np.nanmin(sample(G, 'dsm', ring_[:, 0], ring_[:, 1]))) < -DATUM + 3
    base = (-DATUM if water else float(np.nanmin(sample(G, 'dtm', ring_[:, 0], ring_[:, 1])))) - 2
    full = collections.Counter(str(t.get('bridge:name') or t.get('name') or '') for t, _ in ways).most_common(1)[0][0] or args.name
    qid = args.wikidata or next((t.get('wikidata') for t, _ in ways if t.get('wikidata')), None)
    facts = wikidata.facts({'wikidata': qid}) if qid else bridge_facts(full if args.name.lower() in full.lower() else args.name)
    steel = paint({'colours': [args.colour]} if args.colour else facts)
    origin = [round(float(at(mids, 0.)[0]), 2), round(float(at(mids, 0.)[1]), 2), 0.]
    o2 = np.array(origin[:2])
    P = lambda sv, off, z: (*(at(mids, sv) + at(ns, sv) * off - o2), z)
    TP = lambda a_, c_, z: (*(Tc + ut * a_ + nt * c_ - o2), z)
    leg_a, leg_c = La * .42, Lc * .42
    corners = [(sa * (La - leg_a) / 2, sc * (Lc - leg_c) / 2) for sa in (-1, 1) for sc in (-1, 1)]
    r_cable = max(.15, main / 1000)

    def build(m, lod, mode):
        # Tower: four legs on the measured top footprint, shear links, the saddle housing; a pile cap in water.
        if lod < 3:
            for ca, cc in corners:
                m.prism([TP(ca + sa * leg_a / 2, cc + sc * leg_c / 2, 0)[:2] for sa, sc in ((-1, -1), (1, -1), (1, 1), (-1, 1))], base, ztop - .5, steel)
            for zs in np.arange(base + 30, ztop - 8, 15. if lod < 2 else 30.):
                for i1, i2 in ((0, 1), (2, 3), (0, 2), (1, 3)):
                    m.beam(TP(*corners[i1], zs), TP(*corners[i2], zs), 1.2, 2., steel)
            m.prism([TP(sa * La / 2, sc * Lc / 2, 0)[:2] for sa, sc in ((-1, -1), (1, -1), (1, 1), (-1, 1))], ztop - 6, ztop, steel)
        else:
            m.prism([TP(sa * La / 2, sc * Lc / 2, 0)[:2] for sa, sc in ((-1, -1), (1, -1), (1, 1), (-1, 1))], base, ztop, steel)
        if water:
            m.prism([TP(sa * La * .8, sc * Lc * .8, 0)[:2] for sa, sc in ((-1, -1), (1, -1), (1, 1), (-1, 1))], -DATUM - 2, -DATUM + 4, 'concrete')
        if mode != 'visual':
            return
        step = 10. if lod <= 1 else 30. if lod == 2 else 60.
        ss = np.append(np.arange(s_lo, s_hi, step), s_hi)
        # Box girders under each deck, cross beams between them.
        for side, w_ in (((-1, wa), (1, wb)) if O is not None else ((-1, wa),)):
            off = (lambda sv: -gap_(sv) / 2) if side < 0 else (lambda sv: gap_(sv) / 2)
            for s_a, s_b in zip(ss, ss[1:]):
                m.beam(P(s_a, off(s_a), zdk(side, s_a) - .3 - depth / 2), P(s_b, off(s_b), zdk(side, s_b) - .3 - depth / 2), w_, depth, steel)
            if args.deck:
                for s_a, s_b in zip(ss, ss[1:]):
                    m.quad([P(s_a, off(s_a) - w_ / 2, zdk(side, s_a)), P(s_b, off(s_b) - w_ / 2, zdk(side, s_b)),
                            P(s_b, off(s_b) + w_ / 2, zdk(side, s_b)), P(s_a, off(s_a) + w_ / 2, zdk(side, s_a))], 'asphalt')
        if O is not None and lod < 3:
            for sv in np.arange(s_lo + 15, s_hi - 5, 30.):
                if abs(sv) < La / 2 + 4 or gap_(sv) < (wa + wb) / 2 + 1:
                    continue
                zc = (za_(sv) + zb_(sv)) / 2 - .3 - depth / 2
                m.beam(P(sv, -gap_(sv) / 2 + wa / 2, zc), P(sv, gap_(sv) / 2 - wb / 2, zc), 2.5, depth * .8, steel)
        # Cables, suspenders to the outer deck edges, the loop under the decks at the back-span end.
        cstep = 5. if lod == 0 else 10. if lod < 3 else 20.
        cs_ = np.append(np.arange(s_lo, s_hi, cstep), s_hi)
        for side, (cs, co, cz) in cable_fn.items():
            pts_ = [P(sv, float(np.interp(sv, cs, co)), float(np.interp(sv, cs, cz))) for sv in cs_]
            m.tube(pts_, r_cable * (1 if lod < 3 else 2), steel, 10 if lod == 0 else 6)
            if lod < 3:
                for sv in np.arange(s_lo + 10, s_hi - 5, 10.):
                    if abs(sv) < La / 2 + 3:
                        continue
                    zc = float(np.interp(sv, cs, cz)); zd = zdk(side, sv)
                    if zc - zd > 1.5:
                        m.tube([P(sv, float(np.interp(sv, cs, co)), zc), P(sv, edge(side, sv), zd)], .09 if lod == 0 else .15, steel, 4)
        R_ = (edge(1, loop_end) - edge(-1, loop_end)) / 2; mid_off = (edge(1, loop_end) + edge(-1, loop_end)) / 2
        zl = (za_(loop_end) + zb_(loop_end)) / 2
        th = np.linspace(0, math.pi, 13 if lod == 0 else 7)
        m.tube([P(loop_end, mid_off - R_ * math.cos(t_), zl - (depth + 2) * math.sin(t_)) for t_ in th], r_cable * (1 if lod < 3 else 2), steel, 10 if lod == 0 else 6)

    legs = [Polygon([np.array(TP(ca + sa * leg_a / 2, cc + sc * leg_c / 2, 0)[:2]) + o2 for sa, sc in ((-1, -1), (1, -1), (1, 1), (-1, 1))]) for ca, cc in corners]
    if args.deck:
        cut = shapely.union_all([LineString([np.array(P(sv, s_ * gap_(sv) / 2, 0)[:2]) + o2 for sv in np.arange(s_lo, s_hi + .1, 5.)]).buffer((wa if s_ < 0 else wb) / 2 + 2, cap_style=2)
                                 for s_ in ((-1, 1) if O is not None else (0,))] + legs)
    else:
        cut = shapely.union_all(legs).buffer(1., join_style=2)
    pid = args.id or slug(args.name) + '-bridge'
    top_above_water = ztop + DATUM
    source = {'id': pid, 'name': args.name, 'origin_enu_m': origin, 'cut': mapping(cut.simplify(.05)),
              'reservation': {'id': 'landmark/' + pid, 'footprint': mapping(cut.buffer(1., join_style=2).simplify(.05))},
              'reservation_note': 'OpenBuild structures: the deck corridors and tower' if args.deck else 'OpenBuild structures: the tower legs only (the generated road stays the deck)',
              'sources': [{'what': f'Carriageways from {len(ways)} OSM bridge way(s) ({len(roads)} road line(s))', 'url': 'https://www.openstreetmap.org/', 'licence': 'ODbL 1.0', 'date_fetched': 'workspace OSM snapshot'},
                          {'what': f'Deck heights, tower position, footprint and top, cable planes: USGS 3DEP lidar, {G["points"]} points', 'url': lidarshape.BASE, 'licence': 'Public domain', 'date_fetched': 'cached EPT nodes'}]
                         + ([{'what': f'Facts of {facts["qid"]}', 'url': facts['url'], 'licence': 'CC0 1.0', 'date_fetched': 'downloads/wikidata'}] if facts and 'error' not in facts else []),
              'dimensions': {'kind': 'self-anchored suspension', 'decks': 2 if O is not None else 1, 'deck_width_m': [round(wa, 1)] + ([round(wb, 1)] if O is not None else []),
                             'deck_gap_m_at_tower': round(gap_(0.), 1), 'span_m': round(main, 1), 'back_span_m': round(back, 1),
                             'towers': [{'station_m': round(0. - s_lo, 1), 'top_m': round(ztop, 1), 'above_water_m': round(top_above_water, 1) if water else None,
                                         'footprint_m': [round(La, 1), round(Lc, 1)], 'xy_enu_m': [round(float(Tc[0]), 1), round(float(Tc[1]), 1)]}],
                             'deck_m': [round(float(min(za[(st >= s_lo) & (st <= s_hi)].min(), zb[(st >= s_lo) & (st <= s_hi)].min())), 1),
                                        round(float(max(za[(st >= s_lo) & (st <= s_hi)].max(), zb[(st >= s_lo) & (st <= s_hi)].max())), 1)],
                             'deck_at_tower_m': [round(za_(0.), 1)] + ([round(zb_(0.), 1)] if O is not None else []),
                             'decks_at_ends_m': {'back': [round(za_(loop_end), 1), round(zb_(loop_end), 1)], 'main': [round(za_(anchor_end), 1), round(zb_(anchor_end), 1)]},
                             'cable': {'diameter_m': round(2 * r_cable, 2), 'samples': {str(k): int(len(v)) for k, v in cables.items()},
                                       'offsets_at_tower_m': [round(float(np.interp(0, *cable_fn[s_][:2])), 1) for s_ in (-1, 1)],
                                       'offsets_at_ends_m': [round(edge(-1, anchor_end), 1), round(edge(1, anchor_end), 1)]},
                             'girder_depth_m': round(depth, 2), 'anchorages_m': [0., round(s_hi - s_lo, 1)]},
              'authored_dimensions': {'rules': 'four legs, each 42% of the measured top footprint, straight to the base, shear links every 15 m, saddle housing 6 m; '
                                               'box girders span/70 deep under each deck; cross beams every 30 m; suspenders every 10 m to the outer deck edges; '
                                               'cable span/500 thick, anchored in the decks at the main-span end and looped under them at the back-span end'},
              'generator_files': TOOL_FILES, 'terrain_policy': 'Retain underlying terrain; the tower stands 2 m below the measured ground or water.'}
    if args.colour:
        source['sources'].append({'what': f'Paint colour {args.colour}, given by the operator (--colour)', 'url': '', 'licence': 'n/a', 'date_fetched': 'n/a'})
    notes = ['Measured: deck heights per carriageway, tower position, top and footprint, cable planes (offset and height) and the span ends (USGS 3DEP lidar). Mapped: carriageways (OSM).',
             'Rule-based: leg layout, shear links, girder and cross-beam proportions, suspender spacing, cable thickness and the loop at the back-span end (structures.py).']
    keep = (st >= s_lo - 20) & (st <= s_hi + 20)
    measured = {'note': 'stations along the carriageway nearest the tower, 0 at the tower, metres; offsets across the mid-line between the decks',
                'cable_samples': {str(k): [[round(float(v), 1) for v in row] for row in c_] for k, c_ in cables.items()},
                'decks': [[round(float(a_), 1), round(float(b_), 1), round(float(c_), 1)] for a_, b_, c_ in zip(st[keep][::5], za[keep][::5], zb[keep][::5])],
                'span_ends_m': [round(s_lo, 1), round(s_hi, 1)], 'tower_top_m': round(ztop, 1)}
    return finish(args, source, build, notes, {'lidar_points': G['points'], 'nodes': G['receipts'], 'wikidata': facts, 'measured': measured})


# --------------------------------------------------------------------------------------------- lattice tower
def kmeans(xy, k, iters=20):
    """Deterministic k-means with farthest-point seeding."""
    centres = [xy[np.argmax(np.linalg.norm(xy - xy.mean(axis=0), axis=1))]]
    while len(centres) < k:
        d = np.min([np.linalg.norm(xy - q, axis=1) for q in centres], axis=0)
        centres.append(xy[np.argmax(d)])
    centres = np.array(centres, float)
    for _ in range(iters):
        lab = np.argmin(np.linalg.norm(xy[:, None, :] - centres[None], axis=2), axis=1)
        centres = np.array([xy[lab == j].mean(axis=0) if (lab == j).any() else centres[j] for j in range(k)])
    return centres, lab


def named_facts(name, kinds=('tower', 'mast', 'communications_tower')):
    """Wikidata facts through an OSM element of that name (a tower or mast) carrying a wikidata tag."""
    want = name.strip().lower()
    for p in snapshot.files():
        for e in json.loads(p.read_text(encoding='utf-8'))['elements']:
            t = e.get('tags', {})
            if t.get('wikidata') and str(t.get('name', '')).strip().lower() == want and (t.get('man_made') in kinds or 'building' in t):
                return wikidata.facts(t)
    return None


def build_tower(args):
    lat, lon = (float(v) for v in args.at.split(','))
    cx, cy = (lon - LON) * EAST, (lat - LAT) * NORTH
    r = 60.
    cloud = lidar_kit.Cloud(lidarshape.BASE, LIDAR_CACHE, LAT, LON, EAST, NORTH, DATUM, lidarshape.UA)
    pts, receipts = cloud.points((cx - r, cy - r, cx + r, cy + r), args.lidar_depth)
    ok = ~np.isin(pts['cls'], lidar_kit.NOISE)
    x, y, z, cls = pts['x'][ok], pts['y'][ok], pts['z'][ok], pts['cls'][ok]
    ground = float(np.percentile(z[cls == 2], 10)) if (cls == 2).any() else float(np.percentile(z, 1))
    near = np.hypot(x - cx, y - cy) < r
    zt = float(np.percentile(z[near], 99.98))
    height = zt - ground
    facts = wikidata.facts({'wikidata': args.wikidata}) if args.wikidata else named_facts(args.name)
    # The axis: the centre of the upper half (clear of trees and buildings around the base).
    upper = near & (z > ground + .5 * height)
    ax, ay = float(x[upper].mean()), float(y[upper].mean())
    d = np.hypot(x - ax, y - ay)
    step = 5.
    hs = np.arange(4., height, step)
    counts = []; radius = []
    for h0 in hs:
        sel = near & (z >= ground + h0) & (z < ground + h0 + step)
        counts.append(int(sel.sum()))
        radius.append(float(np.percentile(d[sel], 97)) if sel.sum() >= 20 else np.nan)
    counts = np.array(counts); radius = np.array(radius)
    # From the top down a slice's radius is kept while it grows plausibly; below the tree line the measured taper
    # is extended to the ground.
    good = np.zeros(len(hs), bool)
    last = None
    for k in range(len(hs) - 1, -1, -1):
        if not np.isfinite(radius[k]):
            continue
        if last is None or radius[k] <= radius[last] * 1.35 + 2.:
            good[k] = True; last = k
        elif hs[k] < .45 * height:
            break
    kk = np.nonzero(good)[0]
    if len(kk) < 4:
        raise SystemExit('Too few clean lidar slices to read the tower.')
    lowest = kk[0]
    fit = np.polyfit(hs[kk[:6]], radius[kk[:6]], 1)
    R = np.where(good, radius, np.nan)
    R[:lowest] = np.polyval(fit, hs[:lowest])
    R = np.interp(hs, hs[np.isfinite(R)], R[np.isfinite(R)])
    # Legs: their bearings from a clean slice's clusters; they follow the measured radius up to where it drops under
    # 3 m, and a mast carries on to the highest return.
    ref = next((k for k in kk if hs[k] >= .25 * height and counts[k] >= 60), kk[len(kk) // 3])
    sel = near & (z >= ground + hs[ref]) & (z < ground + hs[ref] + step) & (d > .5 * R[ref])
    legs_n = args.legs
    centres, _ = kmeans(np.column_stack([x[sel], y[sel]]), legs_n)
    bearings = sorted(math.atan2(q[1] - ay, q[0] - ax) for q in centres)
    top_leg = next((float(h) for h, rr in zip(hs, R) if h > .3 * height and rr < 3.), float(hs[-1]))
    med = np.median(counts[kk]) if len(kk) else 0
    platforms = [float(hs[k] + step / 2) for k in kk if counts[k] > 3 * med and hs[k] < top_leg and 0 < k < len(hs) - 1 and counts[k] >= counts[k - 1] and counts[k] >= counts[k + 1]]
    origin = [round(ax, 2), round(ay, 2), round(ground, 2)]
    steel = paint(facts, (.55, .22, .16))
    # Antenna masts are too thin for the survey; a Wikidata height above the highest return carries them up.
    mast_h = float(facts['height_m']) if facts and facts.get('height_m') and height < facts['height_m'] <= height * 1.8 else height
    levels_z = [0.] + [float(h) for h in hs if h <= top_leg]
    rad = lambda h: float(np.interp(h, hs, R)) if h > hs[0] else float(np.polyval(fit, h)) if lowest > 0 else float(R[0])
    legs = [[(rad(h) * math.cos(b_), rad(h) * math.sin(b_), h) for h in levels_z] for b_ in bearings]

    def build(m, lod, mode):
        for leg in legs:
            m.tube(leg, 1.0 if lod < 3 else 1.5, steel, 10 if lod == 0 else 6)
        every = 2 if lod <= 1 else 6
        rows = list(range(0, len(levels_z), every))
        for li, k in enumerate(rows):
            ring = [leg[k] for leg in legs]
            for a_, b_ in zip(ring, ring[1:] + ring[:1]):
                m.beam(a_, b_, .35, .35, steel)
            if lod <= 1 and li + 1 < len(rows):
                nxt = [leg[rows[li + 1]] for leg in legs]
                for j in range(len(ring)):
                    j2 = (j + 1) % len(ring)
                    m.beam(ring[j], nxt[j2], .22, .22, steel)
                    m.beam(ring[j2], nxt[j], .22, .22, steel)
        for zp in platforms:
            ring = [(rad(zp) * math.cos(b_), rad(zp) * math.sin(b_)) for b_ in bearings]
            g = Polygon(ring).buffer(2.5, join_style=2)
            if g.area > 4:
                m.prism(list(g.exterior.coords)[:-1], zp - .9, zp, steel)
        for leg in legs:
            q = leg[-1]
            m.tube([q, (q[0] * .6, q[1] * .6, mast_h)], .6 if lod < 3 else .9, steel, 8 if lod == 0 else 5)

    pid = args.id or slug(args.name) + '-tower'
    foot = Polygon([(ax + rad(0) * math.cos(b_), ay + rad(0) * math.sin(b_)) for b_ in bearings]).buffer(3, join_style=2) if legs_n >= 3 else Point(ax, ay).buffer(rad(0) + 3)
    source = {'id': pid, 'name': args.name, 'origin_enu_m': origin, 'cut': mapping(foot.simplify(.05)),
              'reservation': {'id': 'landmark/' + pid, 'footprint': mapping(foot.buffer(1., join_style=2).simplify(.05))},
              'reservation_note': 'OpenBuild structures: the measured base of the legs, 3 m out',
              'sources': [{'what': f'Height, leg bearings, taper and platform levels: USGS 3DEP lidar, {int(near.sum())} points within {r:g} m', 'url': lidarshape.BASE,
                           'licence': 'Public domain', 'date_fetched': 'cached EPT nodes'}]
                         + ([{'what': f'Facts of {facts["qid"]}', 'url': facts['url'], 'licence': 'CC0 1.0', 'date_fetched': 'downloads/wikidata'}] if facts and 'error' not in facts else []),
              'dimensions': {'height_m': round(height, 1), 'masts_to_m': round(mast_h, 1), 'legs': legs_n, 'base_radius_m': round(rad(0), 1), 'legs_meet_m': round(top_leg, 1),
                             'platforms_m': [round(p_, 1) for p_ in platforms], 'clean_slices_from_m': round(float(hs[lowest]), 1)},
              'authored_dimensions': {'rules': 'legs straight between 5 m slices on the measured radius (extended under the tree line); rings every 10 m with X bracing; platforms 0.9 m deep, 2.5 m out; masts from the leg tops to the measured top'},
              'generator_files': TOOL_FILES, 'terrain_policy': 'Retain underlying terrain; legs start at the measured ground.'}
    notes = ['Measured: total height, taper, leg bearings, platform levels (USGS 3DEP lidar). Thin antenna masts above the highest return are not in the survey.',
             'Rule-based: member sizes and bracing pattern (structures.py).']
    return finish(args, source, build, notes, {'lidar_points': int(near.sum()), 'nodes': receipts, 'wikidata': facts})


def finish(args, source, build, notes, extra):
    pid = source['id']
    out = (args.out or OPENBUILD_OUT / pid).resolve()
    manifest = export_package(out, source, build, notes)
    tool = {f: hashlib.sha256((CODE / f).read_bytes()).hexdigest() for f in TOOL_FILES if (CODE / f).exists()}
    outputs = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(out.glob('*')) if p.is_file() and p.name not in ('landmark.json', 'openbuild.json')}
    receipt = {'schema': 'citybuild-openbuild-structure/1', 'id': pid, 'name': source['name'], 'kind': args.kind, 'origin_enu_m': source['origin_enu_m'],
               'tool_sha256': tool, 'dimensions': source['dimensions'], 'outputs_sha256': outputs, 'triangles': manifest['triangles_per_lod'], **extra}
    (out / 'openbuild.json').write_text(json.dumps(receipt, indent=1, ensure_ascii=False), encoding='utf8')
    print('OPENBUILD', pid, args.kind, manifest['triangles_per_lod'], out, flush=True)
    if args.render:
        r = subprocess.run([str(BLENDER), '-b', '--factory-startup', '--python-exit-code', '1', '--python', str(CODE / 'preview.py'), '--', str(out)], capture_output=True, text=True)
        if r.returncode:
            print(r.stdout[-3000:], r.stderr[-3000:])
            raise SystemExit('Preview render failed')
        from PIL import Image
        sheet = Image.new('RGB', (1920, 1080))
        for i, n in enumerate(['aerial-sw', 'aerial-ne', 'street-s', 'street-e']):
            sheet.paste(Image.open(out / 'preview' / (n + '.png')).convert('RGB').resize((960, 540)), ((i % 2) * 960, (i // 2) * 540))
        sheet.save(out / 'preview' / 'sheet.jpg', quality=88)
        print('PREVIEW', out / 'preview' / 'sheet.jpg')
    return out


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = a.add_subparsers(dest='kind', required=True)
    b = sub.add_parser('bridge', help='a suspension bridge from its OSM name')
    b.add_argument('name')
    b.add_argument('--deck', action='store_true', help='include the deck surface and cut the generated road out')
    b.add_argument('--wikidata', help='Wikidata item of the bridge (default: an OSM element of its name, else a Wikidata search)')
    b.add_argument('--near', help='latitude,longitude: of a bridge with several spans under one name, build the one nearest this point')
    b.add_argument('--colour', choices=sorted(COLOURS), help='paint colour when Wikidata has none or it is wrong (recorded in the receipt)')
    t = sub.add_parser('tower', help='a lattice tower at a point')
    t.add_argument('--at', required=True, help='latitude,longitude of the tower')
    t.add_argument('--name', required=True)
    t.add_argument('--legs', type=int, default=3)
    t.add_argument('--wikidata', help='Wikidata item (Q...) for height and colour')
    for p in (b, t):
        p.add_argument('--id'); p.add_argument('--out', type=Path); p.add_argument('--render', action='store_true')
        p.add_argument('--lidar-depth', type=int, default=9 if p is b else 10)
    args = a.parse_args()
    if not lidarshape.available():
        raise SystemExit('structures.py needs a lidar source (sources.lidar.ept in the city config).')
    (build_bridge if args.kind == 'bridge' else build_tower)(args)


if __name__ == '__main__':
    main()

"""A road's route from an OpenStreetMap extract, for a region area that follows a road (region.areas, docs/regional.md):
the ways with the road's ref and class near its two ends, joined into a graph, the shortest path between the ends, and
that path simplified. Deterministic; no AI.

    python -B route.py --extract norcal-latest.osm.pbf --ref "I 80" --classes motorway --from 38.0613,-122.2266 --to 39.3277,-120.178

Gaps: a divided road's two carriageways share no node, and where two roads share a stretch its ways may carry only the
other's ref. So any node may cross to another piece of the road within 150 m, and a piece's dead end may jump to the
nearest node of another piece within 3 km, each at twice the distance: the path keeps to the mapped road wherever it can.
The route printed (JSON) is a derived database of OpenStreetMap (ODbL); a config that keeps it says so."""
import argparse
import hashlib
import heapq
import json
import math
import re
import sys
from pathlib import Path

import numpy as np
from shapely.geometry import LineString, Point

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import LAT, LON, EAST, NORTH  # noqa: E402

xy = lambda lat, lon: ((lon - LON) * EAST, (lat - LAT) * NORTH)
ll = lambda x, y: (LAT + y / NORTH, LON + x / EAST)


def ways(extract, ref, classes, box):
    """The ways of the road in a (south, west, north, east) box: [(node ids, [(lat, lon), ...])]."""
    import osmium
    cls = re.compile('^(' + classes + ')$')
    rx = re.compile(r'(^|;)\s*' + re.escape(ref).replace(r'\ ', r'\s*') + r'\s*($|;)')
    s, w, n, e = box
    out = []
    fp = osmium.FileProcessor(str(extract), osmium.osm.NODE | osmium.osm.WAY).with_locations().with_filter(osmium.filter.KeyFilter('ref'))
    for o in fp:
        if o.type_str() != 'w' or not cls.match(o.tags.get('highway', '')) or not rx.search(o.tags.get('ref', '')):
            continue
        try:
            pts = [(nd.location.lat, nd.location.lon) for nd in o.nodes]
        except osmium.InvalidLocationError:
            continue
        if any(s <= a <= n and w <= b <= e for a, b in pts):
            out.append(([nd.ref for nd in o.nodes], pts))
    return out


def trace(ws, a, b, simplify=400.):
    """The shortest path along the ways from the node nearest a to the node nearest b (lat, lon), simplified."""
    adj, pos = {}, {}
    for ids, pts in ws:
        for (i, p), (j, q) in zip(zip(ids[:-1], pts[:-1]), zip(ids[1:], pts[1:])):
            pos[i], pos[j] = xy(*p), xy(*q)
            d = math.dist(pos[i], pos[j])
            adj.setdefault(i, []).append((j, d))
            adj.setdefault(j, []).append((i, d))
    if not pos:
        raise SystemExit('no way of the road in the box')
    keys = sorted(pos)
    P = np.array([pos[k] for k in keys])
    comp, cid = {}, 0
    for k0 in keys:
        if k0 in comp:
            continue
        stack, comp[k0] = [k0], cid
        while stack:
            u = stack.pop()
            for v, _ in adj[u]:
                if v not in comp:
                    comp[v] = cid
                    stack.append(v)
        cid += 1
    C = np.array([comp[k] for k in keys])
    jumps = 0
    if cid > 1:
        for i, k in enumerate(keys):
            dd = np.hypot(P[:, 0] - P[i, 0], P[:, 1] - P[i, 1])
            reach = 3000. if len({v for v, _ in adj[k]}) == 1 else 150.
            for c in sorted(set(C[(dd < reach) & (C != comp[k])].tolist())):
                m = np.where((C == c) & (dd < reach))[0]
                j = int(m[dd[m].argmin()])
                adj[k].append((keys[j], 2 * float(dd[j])))
                adj[keys[j]].append((k, 2 * float(dd[j])))
                jumps += 1
    near = lambda p: keys[int(np.hypot(P[:, 0] - p[0], P[:, 1] - p[1]).argmin())]
    s, t = near(xy(*a)), near(xy(*b))
    dist, prev, heap = {s: 0.}, {}, [(0., s)]
    while heap:
        d, u = heapq.heappop(heap)
        if u == t:
            break
        if d > dist.get(u, math.inf):
            continue
        for v, w in adj[u]:
            if d + w < dist.get(v, math.inf):
                dist[v], prev[v] = d + w, u
                heapq.heappush(heap, (d + w, v))
    if t not in dist:
        raise SystemExit('the two ends are not joined by the road (more than 3 km apart somewhere)')
    path = [t]
    while path[-1] != s:
        path.append(prev[path[-1]])
    line = LineString([pos[k] for k in reversed(path)])
    simple = line.simplify(simplify, preserve_topology=False)
    return {'route': [[round(la, 5), round(lo, 5)] for la, lo in (ll(x, y) for x, y in simple.coords)],
            'length_km': round(line.length / 1000, 1), 'ways': len(ws), 'pieces': cid, 'jumps': jumps,
            'snap_m': [round(math.dist(pos[s], xy(*a))), round(math.dist(pos[t], xy(*b)))],
            'max_deviation_m': round(max(simple.distance(Point(q)) for q in line.coords)), 'simplified_m': simplify}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--extract', required=True, help='an OpenStreetMap extract (.osm.pbf)')
    ap.add_argument('--ref', required=True, help="the road's ref as OpenStreetMap writes it, e.g. 'I 80', 'US 50', 'CA 120'")
    ap.add_argument('--classes', default='motorway|trunk|primary|secondary', help='highway values to follow')
    ap.add_argument('--from', dest='a', required=True, help='LAT,LON of one end')
    ap.add_argument('--to', dest='b', required=True, help='LAT,LON of the other end')
    ap.add_argument('--pad-m', type=float, default=25000., help='ways within this of the ends\' box')
    ap.add_argument('--simplify-m', type=float, default=400.)
    a = ap.parse_args()
    A, B = [tuple(map(float, v.split(','))) for v in (a.a, a.b)]
    dlat, dlon = a.pad_m / NORTH, a.pad_m / EAST
    box = (min(A[0], B[0]) - dlat, min(A[1], B[1]) - dlon, max(A[0], B[0]) + dlat, max(A[1], B[1]) + dlon)
    out = trace(ways(a.extract, a.ref, a.classes, box), A, B, a.simplify_m)
    h = hashlib.sha256()
    with open(a.extract, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    out['source'] = {'what': f"OpenStreetMap ways ref={a.ref}, highway={a.classes}", 'licence': 'ODbL 1.0', 'file': Path(a.extract).name,
                     'sha256': h.hexdigest()}
    print(json.dumps(out))


if __name__ == '__main__':
    main()

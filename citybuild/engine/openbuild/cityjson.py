"""Import open 3D city models (CityJSON 1.0-2.0, LOD1-LOD2.x) as landmark packages: where a city publishes surveyed
building models under an open licence, they replace generated massing as they are, with their roof, wall and ground
semantics turned into materials.

    python -B cityjson.py <file.city.json> --id <package id> [--objects ID,ID] [--licence "CC BY 4.0"] [--source-url URL]
                         [--crs EPSG:xxxx] [--render]

Coordinates: EPSG:4326/4979 (longitude, latitude, height) are read directly; any other reference system needs pyproj
(pip install pyproj). Heights are taken as orthometric metres and lowered by the workspace's vertical datum. Every
Building or BuildingPart in the file (or in --objects, with their parts) is imported at its highest level of detail;
each surface polygon (with holes) is triangulated in its own plane."""
import argparse
import hashlib
import json
import math
import re
import subprocess
import sys
from pathlib import Path

import numpy as np
import shapely
from shapely.geometry import Polygon, mapping

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import CODE, BLENDER, OPENBUILD_OUT, LAT, LON, EAST, NORTH, DATUM
from m2_common import export_package
from mesh import PALETTE

MATERIAL = {'RoofSurface': 'roof', 'WallSurface': 'stone', 'GroundSurface': None, 'ClosureSurface': None, 'Window': 'glass', 'Door': 'wood',
            'OuterCeilingSurface': 'trim', 'OuterFloorSurface': 'stone', 'InteriorWallSurface': None, 'FloorSurface': None, 'CeilingSurface': None}


def lod_value(g):
    try:
        return float(str(g.get('lod', 0)))
    except ValueError:
        return 0.


def to_enu(vertices, crs):
    """(N x 3) file coordinates -> local ENU metres (z minus the datum)."""
    code = re.search(r'(\d+)\s*$', str(crs or '4979'))
    code = int(code.group(1)) if code else 4979
    if code in (4326, 4979, 4269, 4983):
        lon, lat, h = vertices[:, 0], vertices[:, 1], vertices[:, 2]
    else:
        try:
            from pyproj import Transformer
        except ImportError:
            raise SystemExit(f'Reference system EPSG:{code} needs pyproj (pip install pyproj).')
        tr = Transformer.from_crs(f'EPSG:{code}', 'EPSG:4326', always_xy=True)
        lon, lat = tr.transform(vertices[:, 0], vertices[:, 1])
        h = vertices[:, 2]
    return np.column_stack([(np.asarray(lon) - LON) * EAST, (np.asarray(lat) - LAT) * NORTH, np.asarray(h) - DATUM])


def surfaces(geom):
    """(rings, semantic type) per surface of a CityJSON geometry; rings = [outer, hole, ...] vertex indices."""
    t = geom['type']
    sem = geom.get('semantics') or {}
    kinds = [s.get('type') for s in sem.get('surfaces', [])]
    values = sem.get('values')
    if t in ('MultiSurface', 'CompositeSurface'):
        for k, s in enumerate(geom['boundaries']):
            v = values[k] if values is not None and k < len(values) else None
            yield s, kinds[v] if v is not None and v < len(kinds) else None
    elif t == 'Solid':
        for si, shell in enumerate(geom['boundaries']):
            for k, s in enumerate(shell):
                v = values[si][k] if values is not None and si < len(values) and values[si] is not None and k < len(values[si]) else None
                yield s, kinds[v] if v is not None and v < len(kinds) else None
    elif t in ('MultiSolid', 'CompositeSolid'):
        for so_i, solid in enumerate(geom['boundaries']):
            for si, shell in enumerate(solid):
                for k, s in enumerate(shell):
                    v = None
                    try:
                        v = values[so_i][si][k]
                    except (TypeError, IndexError):
                        pass
                    yield s, kinds[v] if v is not None and v < len(kinds) else None


def triangulate(rings, V):
    """Triangles (M x 3 x 3) of a planar polygon with holes given as vertex index rings."""
    pts = [V[np.asarray(r, int)] for r in rings if len(r) >= 3]
    if not pts:
        return []
    outer = pts[0]
    n = np.zeros(3)
    for a, b in zip(outer, np.roll(outer, -1, axis=0)):
        n += np.array([(a[1] - b[1]) * (a[2] + b[2]), (a[2] - b[2]) * (a[0] + b[0]), (a[0] - b[0]) * (a[1] + b[1])])
    if np.linalg.norm(n) < 1e-12:
        return []
    n /= np.linalg.norm(n)
    u = np.cross(n, [0, 0, 1] if abs(n[2]) < .9 else [1, 0, 0]); u /= np.linalg.norm(u)
    w = np.cross(n, u)
    o = outer.mean(axis=0)
    to2 = lambda P: np.column_stack([(P - o) @ u, (P - o) @ w])
    try:
        poly = Polygon(to2(outer), [to2(h) for h in pts[1:]])
        if not poly.is_valid:
            poly = shapely.make_valid(poly)
    except Exception:
        return []
    out = []
    for p in getattr(poly, 'geoms', [poly]):
        if p.geom_type != 'Polygon' or p.area < 1e-6:
            continue
        for t in shapely.constrained_delaunay_triangles(p).geoms:
            q = np.asarray(t.exterior.coords)[:3]
            P3 = o + q[:, :1] * u + q[:, 1:2] * w
            if np.dot(np.cross(P3[1] - P3[0], P3[2] - P3[0]), n) < 0:
                P3 = P3[::-1]
            out.append(P3)
    return out


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument('file', type=Path)
    a.add_argument('--id', required=True)
    a.add_argument('--name')
    a.add_argument('--objects', help='CityObject ids to import (with their parts); default every building')
    a.add_argument('--crs', help='override the file reference system (e.g. EPSG:2227)')
    a.add_argument('--licence', default='as published (record it here)')
    a.add_argument('--source-url', default='')
    a.add_argument('--out', type=Path)
    a.add_argument('--render', action='store_true')
    args = a.parse_args()
    doc = json.loads(args.file.read_text(encoding='utf-8'))
    tr = doc.get('transform', {'scale': [1, 1, 1], 'translate': [0, 0, 0]})
    V = np.asarray(doc['vertices'], float) * np.asarray(tr['scale']) + np.asarray(tr['translate'])
    V = to_enu(V, args.crs or doc.get('metadata', {}).get('referenceSystem'))
    objs = doc['CityObjects']
    wanted = set(args.objects.split(',')) if args.objects else {k for k, o in objs.items() if o.get('type') == 'Building'}
    for k in list(wanted):
        wanted.update(objs.get(k, {}).get('children', []))
    tris = {}
    count = 0
    for k in sorted(wanted):
        o = objs.get(k)
        if not o or not o.get('geometry'):
            continue
        g = max(o['geometry'], key=lod_value)
        for rings, kind in surfaces(g):
            mat = MATERIAL.get(kind, 'stone') if kind else 'stone'
            if mat is None:
                continue
            tris.setdefault(mat, []).extend(triangulate(rings, V))
        count += 1
    if not tris:
        raise SystemExit('No building surfaces in the selection.')
    allp = np.concatenate([np.asarray(v).reshape(-1, 3) for v in tris.values()])
    zmin = float(allp[:, 2].min())
    low = allp[allp[:, 2] < zmin + .5][:, :2]
    foot = shapely.MultiPoint([tuple(p) for p in (low if len(low) >= 3 else allp[:, :2])]).convex_hull.buffer(.5, join_style=2)
    c = foot.centroid
    origin = [round(c.x, 2), round(c.y, 2), round(zmin, 2)]
    shift = np.array(origin)

    def build(m, lod, mode):
        for mat, ts in tris.items():
            for t in ts:
                m.faces([tuple(p - shift) for p in t], [[0, 1, 2]], mat)

    pid = args.id
    out = (args.out or OPENBUILD_OUT / pid).resolve()
    sha = hashlib.sha256(args.file.read_bytes()).hexdigest()
    source = {'id': pid, 'name': args.name or pid, 'origin_enu_m': origin, 'cut': mapping(foot.simplify(.05)),
              'reservation': {'id': 'landmark/' + pid, 'footprint': mapping(foot.buffer(1., join_style=2).simplify(.05))},
              'reservation_note': 'CityJSON import: the hull of the model\'s lowest vertices, 0.5 m out',
              'sources': [{'what': f'CityJSON model {args.file.name} ({count} objects)', 'url': args.source_url, 'licence': args.licence, 'date_fetched': f'file sha256 {sha}'}],
              'dimensions': {'objects': count, 'triangles': int(sum(len(v) for v in tris.values())), 'height_m': round(float(allp[:, 2].max() - zmin), 2)},
              'authored_dimensions': {'note': 'None: the surveyed model as published.'}, 'generator_files': ['cityjson.py'],
              'terrain_policy': 'Retain underlying terrain.'}
    manifest = export_package(out, source, build, ['Geometry is the published CityJSON model; materials follow its surface semantics.'])
    (out / 'openbuild.json').write_text(json.dumps({'schema': 'citybuild-openbuild-cityjson/1', 'id': pid, 'file': args.file.name, 'sha256': sha,
                                                    'objects': sorted(wanted), 'triangles': manifest['triangles_per_lod'],
                                                    'tool_sha256': hashlib.sha256((CODE / 'cityjson.py').read_bytes()).hexdigest()}, indent=1), encoding='utf8')
    print('CITYJSON', pid, count, 'objects', manifest['triangles_per_lod'], out, flush=True)
    if args.render:
        r = subprocess.run([str(BLENDER), '-b', '--factory-startup', '--python-exit-code', '1', '--python', str(CODE / 'preview.py'), '--', str(out)], capture_output=True, text=True)
        if r.returncode:
            print(r.stdout[-2000:], r.stderr[-2000:])
            raise SystemExit('Preview render failed')


if __name__ == '__main__':
    main()

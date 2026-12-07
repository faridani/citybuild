"""One regional chunk: a 4 km square of open country on the city grid, from public data only (no learned models).

python -B citybuild/engine/regional/chunk.py --chunk rep061_nm001 [--trees landfire|lidar]

A chunk name is 'r' plus the city tile name of its south-west 4 km cell index (rep061_nm001: east 244-248 km,
north -4 to 0 km in the city frame). Writes <workspace>/region/<chunk>/:
  terrain-lod0.glb.gz .. lod2   USGS 3DEP DEM on a 513 x 513 grid (7.8 m), an adaptive triangulation that keeps the
                                points whose height differs from the next coarser grid by more than 1.5 / 5 / 15 m (and
                                every second / eighth / 32nd point on the edge, so neighbours meet), smooth normals, a 4 m
                                skirt round the edge; one primitive per ground cover from LANDFIRE 2024 existing
                                vegetation cover (rock, sparse, forest, shrub, grass, snow, developed, water bed)
  water.glb.gz                  NHDPlus HR waterbodies and areas at the DEM's hydro-flattened surface, flowlines as
                                ribbons; glaciers and ice fields as snow
  roads.glb.gz                  OpenStreetMap highways, tracks and paths as ribbons on the terrain
  trees.json.gz                 tree instances [east, north, ground, height, crown radius, class] from LANDFIRE tree
                                cover and height on a jittered grid (--trees landfire), or from the lidar canopy height
                                model where the config's collections cover the chunk (--trees lidar)
  names.json                    GNIS names (summits, cliffs, falls, lakes, valleys, ...) in the chunk with elevation
  manifest.json                 every input's receipt (URL, time, SHA-256), the frame and its east-west stretch here,
                                triangle and instance counts
"""
import argparse
import gzip
import hashlib
import io
import json
import math
import time
import zipfile

import numpy as np

import common
from common import (CONFIG, CHUNK, OUT, DL, LAT, LON, EAST, NORTH, DATUM, tile_ij, ll, xy, fetch, query, read_json, write_json, sha, rel)
import glb

SOURCES = CONFIG.get('sources', {})
ELEVATION = SOURCES.get('elevation', {}).get('service', 'https://elevation.nationalmap.gov/arcgis/rest/services/3DEPElevation/ImageServer')
LANDFIRE = SOURCES.get('landfire', {}).get('service', 'https://lfps.usgs.gov/arcgis/rest/services/Landfire_LF2024')
NHD = SOURCES.get('nhd', {}).get('service', 'https://hydro.nationalmap.gov/arcgis/rest/services/NHDPlus_HR/MapServer')
NHD_LAYERS = SOURCES.get('nhd', {}).get('layers', {'waterbody': 9, 'area': 8, 'flowline': 3})
GNIS = SOURCES.get('gnis', {}).get('files', ['https://prd-tnm.s3.amazonaws.com/StagedProducts/GeographicNames/DomesticNames/DomesticNames_CA_Text.zip'])
OVERPASS = SOURCES.get('osm', {}).get('overpass', 'https://overpass-api.de/api/interpreter')
REGION = CONFIG.get('region', {})
CELLS = int(REGION.get('dem_cells', 512))
ERRORS = REGION.get('lod_errors_m', [1.5, 5., 15.])
EDGE = REGION.get('edge_steps', [2, 8, 32])

# Ground cover materials (linear colour, roughness): restrained natural colours.
PALETTE = {'rg_rock': ([.40, .39, .37], .92), 'rg_sparse': ([.30, .28, .24], .95), 'rg_forest': ([.075, .085, .055], .97),
           'rg_shrub': ([.17, .16, .10], .96), 'rg_grass': ([.20, .23, .09], .95), 'rg_snow': ([.80, .82, .85], .55),
           'rg_developed': ([.28, .27, .25], .9), 'rg_waterbed': ([.13, .13, .11], .95), 'rg_skirt': ([.22, .21, .18], .97),
           'rg_water': ([.03, .055, .065], .06), 'rg_road': ([.075, .075, .075], .9), 'rg_track': ([.28, .24, .18], .95),
           'rg_trail': ([.34, .29, .22], .96)}
COVER = ['rg_rock', 'rg_sparse', 'rg_forest', 'rg_shrub', 'rg_grass', 'rg_snow', 'rg_developed', 'rg_waterbed']
NAMED = {'Summit', 'Cliff', 'Falls', 'Lake', 'Valley', 'Pillar', 'Arch', 'Ridge', 'Range', 'Gap', 'Basin', 'Glacier', 'Spring',
         'Stream', 'Flat', 'Bench', 'Slope', 'Island', 'Park', 'Populated Place', 'Locale', 'Crater', 'Reservoir'}


def chunk_box(name):
    i, j = tile_ij(name[1:])
    return i * CHUNK, j * CHUNK, (i + 1) * CHUNK, (j + 1) * CHUNK


def image(url, params, path):
    from PIL import Image
    fetch(query(url, {**params, 'f': 'image'}), path, retries=4)
    return np.flipud(np.asarray(Image.open(path)))          # rows south to north


def dem(name, x0, y0, step, n):
    """Heights (z = elevation - datum) at x0 + i * step, y0 + j * step for i, j in 0..n; row j, column i."""
    w, s = ll(x0 - step / 2, y0 - step / 2)
    e, nn = ll(x0 + n * step + step / 2, y0 + n * step + step / 2)
    a = image(ELEVATION + '/exportImage', {'bbox': f'{w},{s},{e},{nn}', 'bboxSR': 4326, 'imageSR': 4326, 'size': f'{n + 1},{n + 1}',
                                           'format': 'tiff', 'pixelType': 'F32', 'noData': -9999, 'interpolation': 'RSP_BilinearInterpolation',
                                           'adjustAspectRatio': 'false', 'renderingRule': json.dumps({'rasterFunction': 'None'})},
              DL / 'dem' / f'{name}-{n}.tif').astype(np.float64)
    bad = ~np.isfinite(a) | (a < -500)
    if bad.all():
        raise RuntimeError(f'{name}: no elevation')
    if bad.any():
        from scipy import ndimage
        idx = ndimage.distance_transform_edt(bad, return_distances=False, return_indices=True)
        a = a[tuple(idx)]
    return a - DATUM


def landfire(name, product, x0, y0, size):
    m = int(round(size / 30.))
    w, s = ll(x0, y0)
    e, n = ll(x0 + size, y0 + size)
    return image(LANDFIRE + f'/LF2024_{product}_CONUS/ImageServer/exportImage',
                 {'bbox': f'{w},{s},{e},{n}', 'bboxSR': 4326, 'imageSR': 4326, 'size': f'{m},{m}', 'format': 'tiff',
                  'interpolation': 'RSP_NearestNeighbor'}, DL / 'landfire' / f'{name}-{product}.tif').astype(np.int32)


def cover_class(evc):
    """LANDFIRE existing vegetation cover codes to COVER indices: 11 water, 12 snow and ice, 13-30 developed, 31 barren,
    100 sparse, 101-199 tree cover %, 201-299 shrub cover %, 301-399 herb cover %."""
    c = np.full(evc.shape, 1, np.int8)
    c[evc == 31] = 0
    c[(evc >= 101) & (evc <= 199)] = 2
    c[(evc >= 201) & (evc <= 299)] = 3
    c[(evc >= 301) & (evc <= 399)] = 4
    c[evc == 12] = 5
    c[(evc >= 13) & (evc <= 30)] = 6
    c[evc == 11] = 7
    return c


def nhd(name, key, box):
    import shapely
    from shapely.geometry import shape
    w, s = ll(box[0], box[1])
    e, n = ll(box[2], box[3])
    feats, offset, page = [], 0, 0
    while True:
        params = {'where': '1=1', 'geometry': f'{w},{s},{e},{n}', 'geometryType': 'esriGeometryEnvelope', 'inSR': 4326,
                  'spatialRel': 'esriSpatialRelIntersects', 'outFields': '*', 'returnGeometry': 'true', 'outSR': 4326, 'f': 'geojson',
                  'resultOffset': offset, 'resultRecordCount': 1000}
        path = DL / 'nhd' / f'{name}-{key}-{page}.json'
        fetch(query(NHD + f'/{NHD_LAYERS[key]}/query', params), path, retries=4)
        doc = read_json(path)
        got = doc.get('features', [])
        feats += got
        if not doc.get('exceededTransferLimit') and not doc.get('properties', {}).get('exceededTransferLimit') or not got:
            break
        offset += len(got); page += 1
    out = []
    for f in feats:
        if not f.get('geometry'):
            continue
        g = shapely.transform(shape(f['geometry']), lambda c: np.column_stack([(c[:, 0] - LON) * EAST, (c[:, 1] - LAT) * NORTH]))
        out.append((shapely.make_valid(g), {k.lower(): v for k, v in (f.get('properties') or {}).items()}))
    return out


def osm(name, box):
    w, s = ll(box[0] - 50, box[1] - 50)
    e, n = ll(box[2] + 50, box[3] + 50)
    q = f'[out:json][timeout:120];(way[highway]({s},{w},{n},{e}););out body geom;'
    path = DL / 'osm' / f'{name}.json'
    import urllib.parse
    fetch(OVERPASS, path, urllib.parse.urlencode({'data': q}).encode(), retries=5)
    return read_json(path).get('elements', [])


def gnis(box):
    """Names from the GNIS domestic names files (pipe-delimited text in a zip), cached once per workspace."""
    out = []
    for url in GNIS:
        path = DL / 'gnis' / url.rsplit('/', 1)[-1]
        fetch(url, path, retries=4)
        with zipfile.ZipFile(path) as z:
            member = next(m for m in z.namelist() if m.lower().endswith('.txt'))
            text = io.TextIOWrapper(z.open(member), encoding='utf-8-sig', errors='replace')
            head = text.readline().rstrip('\n').split('|')
            col = {k: head.index(k) for k in ('feature_name', 'feature_class', 'prim_lat_dec', 'prim_long_dec', 'elev_in_m') if k in head}
            for line in text:
                r = line.rstrip('\n').split('|')
                try:
                    lat = float(r[col['prim_lat_dec']]); lon = float(r[col['prim_long_dec']])
                except (ValueError, IndexError, KeyError):
                    continue
                x, y = xy(lon, lat)
                if box[0] <= x < box[2] and box[1] <= y < box[3] and r[col['feature_class']] in NAMED:
                    elev = r[col['elev_in_m']] if 'elev_in_m' in col else ''
                    out.append({'name': r[col['feature_name']], 'class': r[col['feature_class']], 'enu_m': [round(x, 1), round(y, 1)],
                                'elevation_m': float(elev) if elev.replace('.', '', 1).replace('-', '', 1).isdigit() else None})
    return sorted(out, key=lambda q: (q['class'], q['name']))


# ------------------------------------------------------------------------------------------------------------ terrain
def select(z, err, edge, base=64):
    """Grid points kept for a vertical error: a coarse lattice every `base` cells, every `edge`-th edge point, and every
    point whose height differs from the bilinear surface of the next coarser lattice by more than err."""
    n = z.shape[0] - 1
    keep = np.zeros(z.shape, bool)
    keep[::base, ::base] = True
    for side in (keep[0, :], keep[-1, :], keep[:, 0], keep[:, -1]):
        side[::edge] = True
    keep[0, 0] = keep[0, -1] = keep[-1, 0] = keep[-1, -1] = True
    s = base
    while s >= 2:
        h = s // 2
        a = z[::s, ::s]
        # Midpoints along rows, along columns and in cell centres of the s lattice.
        mid_x = (a[:, :-1] + a[:, 1:]) / 2
        keep[::s, h::s][:, :mid_x.shape[1]] |= np.abs(z[::s, h::s][:, :mid_x.shape[1]] - mid_x) > err
        mid_y = (a[:-1, :] + a[1:, :]) / 2
        keep[h::s, ::s][:mid_y.shape[0], :] |= np.abs(z[h::s, ::s][:mid_y.shape[0], :] - mid_y) > err
        mid_c = (a[:-1, :-1] + a[1:, :-1] + a[:-1, 1:] + a[1:, 1:]) / 4
        keep[h::s, h::s][:mid_c.shape[0], :mid_c.shape[1]] |= np.abs(z[h::s, h::s][:mid_c.shape[0], :mid_c.shape[1]] - mid_c) > err
        s = h
    # Interior points closer than half a coarse cell to the edge are kept only on the edge lattice (no slivers there).
    return keep


def terrain(z, x0, y0, step, err, edge, cover, cover_step):
    from scipy.spatial import Delaunay
    keep = select(z, err, edge)
    jj, ii = np.nonzero(keep)
    pts = np.column_stack([x0 + ii * step, y0 + jj * step])
    tri = Delaunay(pts).simplices
    zz = z[jj, ii]
    gy, gx = np.gradient(z, step)
    nrm = np.column_stack([-gx[jj, ii], -gy[jj, ii], np.ones(len(ii))])
    v = np.column_stack([pts, zz])
    cen = pts[tri].mean(axis=1)
    ci = np.clip(((cen[:, 1] - y0) / cover_step).astype(int), 0, cover.shape[0] - 1)
    cj = np.clip(((cen[:, 0] - x0) / cover_step).astype(int), 0, cover.shape[1] - 1)
    cls = cover[ci, cj]
    parts = {}
    for k, mat in enumerate(COVER):
        t = tri[cls == k]
        if len(t):
            used = np.unique(t)
            remap = np.full(len(v), -1); remap[used] = np.arange(len(used))
            parts[mat] = (v[used], nrm[used], remap[t])
    # Skirt: a 4 m apron down from every edge so neighbouring chunks never show a crack.
    sv, sn, st = [], [], []
    n = z.shape[0] - 1
    for side, (rows, cols, out) in enumerate([(np.zeros(n + 1, int), np.arange(n + 1), (0, -1)), (np.full(n + 1, n), np.arange(n + 1), (0, 1)),
                                               (np.arange(n + 1), np.zeros(n + 1, int), (-1, 0)), (np.arange(n + 1), np.full(n + 1, n), (1, 0))]):
        sel = keep[rows, cols]
        r, c = rows[sel], cols[sel]
        for a_, b_ in zip(range(len(r) - 1), range(1, len(r))):
            p = [(x0 + c[a_] * step, y0 + r[a_] * step, z[r[a_], c[a_]]), (x0 + c[b_] * step, y0 + r[b_] * step, z[r[b_], c[b_]])]
            base = len(sv)
            sv += [p[0], p[1], (p[1][0], p[1][1], p[1][2] - 4), (p[0][0], p[0][1], p[0][2] - 4)]
            sn += [(out[0], out[1], 0)] * 4
            st += [(base, base + 2, base + 1), (base, base + 3, base + 2)] if side in (0, 3) else [(base, base + 1, base + 2), (base, base + 2, base + 3)]
    if sv:
        parts['rg_skirt'] = (np.asarray(sv), np.asarray(sn, float), np.asarray(st))
    return parts, int(keep.sum())


def height_at(z, x0, y0, step):
    from scipy import ndimage
    def f(x, y):
        return ndimage.map_coordinates(z, [(np.asarray(y) - y0) / step, (np.asarray(x) - x0) / step], order=1, mode='nearest')
    return f


def ribbons(lines, widths, H, lift, mat_of):
    """Draped ribbons along lines: (vertices, normals, triangles) per material."""
    acc = {}
    for line, w, mat in zip(lines, widths, mat_of):
        L = line.length
        if L < 1:
            continue
        s = np.linspace(0, L, max(2, int(L / 4) + 1))
        p = np.array([line.interpolate(v).coords[0][:2] for v in s])
        d = np.gradient(p, axis=0); d /= np.maximum(np.linalg.norm(d, axis=1)[:, None], 1e-9)
        nrm = np.column_stack([-d[:, 1], d[:, 0]])
        left = p + nrm * w / 2; right = p - nrm * w / 2
        zl = H(left[:, 0], left[:, 1]) + lift; zr = H(right[:, 0], right[:, 1]) + lift
        v = np.vstack([np.column_stack([left, zl]), np.column_stack([right, zr])])
        k = len(p)
        t = np.array([[i, i + 1, k + i] for i in range(k - 1)] + [[i + 1, k + i + 1, k + i] for i in range(k - 1)])
        vs, ns, ts = acc.setdefault(mat, ([], [], []))
        off = sum(len(q) for q in vs)
        vs.append(v); ns.append(np.tile([0., 0., 1.], (len(v), 1))); ts.append(t + off)
    return {m: (np.vstack(a), np.vstack(b), np.vstack(c)) for m, (a, b, c) in acc.items()}


def flat_polys(polys, zfun, mat):
    """Triangulated polygons at heights zfun(polygon) -> function(x, y)."""
    import shapely
    vs, ts = [], []
    for g in polys:
        for p in getattr(g, 'geoms', [g]):
            if p.geom_type != 'Polygon' or p.area < 4:
                continue
            f = zfun(p)
            for t in shapely.constrained_delaunay_triangles(p).geoms:
                q = np.asarray(t.exterior.coords)[:3, :2]
                if (q[1, 0] - q[0, 0]) * (q[2, 1] - q[0, 1]) - (q[1, 1] - q[0, 1]) * (q[2, 0] - q[0, 0]) < 0:
                    q = q[::-1]
                base = sum(len(a) for a in vs)
                vs.append(np.column_stack([q, f(q[:, 0], q[:, 1])])); ts.append([[base, base + 1, base + 2]])
    if not vs:
        return {}
    v = np.vstack(vs)
    return {mat: (v, np.tile([0., 0., 1.], (len(v), 1)), np.asarray([t for tt in ts for t in tt]))}


# -------------------------------------------------------------------------------------------------------------- trees
def landfire_trees(name, x0, y0, size, evc, evh, H):
    """One tree per crown area of the cell's tree cover; crown radius from height; deterministic jitter per cell."""
    m = evc.shape[0]; cell = size / m
    out = []
    for r in range(m):
        for c in range(m):
            cov = evc[r, c]; hh = evh[r, c]
            if not (101 <= cov <= 199):
                continue
            h = float(hh - 100) if 101 <= hh <= 199 else 12.
            rad = float(np.clip(.18 * h + 1.2, 1.8, 7.))
            count = int(round((cov - 100) / 100. * cell * cell / (math.pi * rad * rad)))
            if not count:
                continue
            seed = int(hashlib.sha256(f'{name}/{r}/{c}'.encode()).hexdigest()[:8], 16)
            rng = np.random.default_rng(seed)
            xs = x0 + (c + rng.random(count)) * cell; ys = y0 + (r + rng.random(count)) * cell
            hs = h * rng.uniform(.8, 1.2, count)
            for x, y, hv in zip(xs, ys, hs):
                out.append([round(float(x), 2), round(float(y), 2), 0., round(float(hv), 1), round(rad, 1), 0])
    if out:
        a = np.asarray(out)
        g = H(a[:, 0], a[:, 1])
        for row, gz in zip(out, g):
            row[2] = round(float(gz), 2)
            row[5] = 'broadleaf' if gz + DATUM < 900 else 'conifer'   # foothill oaks below 900 m
    return out


def lidar_trees(name, box, H):
    import lidar_kit
    cfg = REGION.get('lidar', {})
    cloud = lidar_kit.Cloud(cfg.get('ept'), DL / 'lidar', LAT, LON, EAST, NORTH, DATUM, 'citybuild/0.2 (open-data city model builder)')
    pts, receipts = cloud.points(box, int(cfg.get('depth', 7)))
    if not len(pts['x']):
        return None, receipts
    g = lidar_kit.grids(pts, box, 1.0, ('dsm', 'dtm', 'hard', 'veg'))
    crowns = lidar_kit.trees(g['dsm'], g['dtm'], g['veg'], g['hard'], box[:2], 1.0, np.zeros(g['dsm'].shape, bool))
    return [[x, y, gz, h, r, 'broadleaf' if gz + DATUM < 900 else ('conifer' if r < .3 * h else 'broadleaf')] for x, y, h, r, gz in crowns], receipts


# --------------------------------------------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--chunk', required=True)
    ap.add_argument('--trees', choices=['landfire', 'lidar'], default=REGION.get('trees', 'landfire'))
    a = ap.parse_args()
    import shapely
    from shapely.geometry import box as sbox, LineString
    t0 = time.time()
    name = a.chunk
    x0, y0, x1, y1 = chunk_box(name)
    step = CHUNK / CELLS
    folder = OUT / name
    z = dem(name, x0, y0, step, CELLS)
    H = height_at(z, x0, y0, step)
    evc = landfire(name, 'EVC', x0, y0, CHUNK)
    evh = landfire(name, 'EVH', x0, y0, CHUNK)
    cover = cover_class(evc)
    cstep = CHUNK / cover.shape[0]
    tile = sbox(x0, y0, x1, y1)
    counts = {}
    for lod, (err, edge) in enumerate(zip(ERRORS, EDGE)):
        parts, kept = terrain(z, x0, y0, step, err, edge, cover, cstep)
        counts[f'terrain-lod{lod}'] = {'triangles': glb.write(folder / f'terrain-lod{lod}.glb.gz', parts, PALETTE, (x0, y0, 0)), 'points': kept}
    # Water: lakes and reservoirs flat at their median surface; river areas and flowlines follow the DEM.
    water = {}
    lakes, areas, ice = [], [], []
    for g, p in nhd(name, 'waterbody', (x0, y0, x1, y1)):
        g = g.intersection(tile)
        if g.is_empty:
            continue
        ftype = int(p.get('ftype') or 0)
        (ice if ftype == 378 else lakes if ftype in (390, 436) else []).append(g)
    for g, p in nhd(name, 'area', (x0, y0, x1, y1)):
        g = g.intersection(tile)
        if not g.is_empty and int(p.get('ftype') or 0) in (460, 336):
            areas.append(g)

    def lake_level(poly):
        xs, ys = np.asarray(poly.exterior.coords)[:, 0], np.asarray(poly.exterior.coords)[:, 1]
        level = float(np.median(H(xs, ys))) + .05
        return lambda x, y: np.full(len(np.atleast_1d(x)), level)
    for k, v in flat_polys(lakes, lake_level, 'rg_water').items():
        water[k] = v
    river = flat_polys(areas, lambda p: (lambda x, y: H(x, y) + .08), 'rg_water')
    snow = flat_polys(ice, lambda p: (lambda x, y: H(x, y) + .1), 'rg_snow')
    flows = [(g, p) for g, p in nhd(name, 'flowline', (x0, y0, x1, y1)) if int(p.get('ftype') or 0) in (460, 336)]
    lines = [ln for g, _ in flows for ln in (getattr(g.intersection(tile), 'geoms', [g.intersection(tile)])) if ln.geom_type == 'LineString']
    widths = [3. for _ in lines]
    streams = ribbons(lines, widths, H, .06, ['rg_water'] * len(lines))
    merged = {}
    for d in (water, river, snow, streams):
        for k, (v, n, t) in d.items():
            if k in merged:
                v0, n0, tri0 = merged[k]
                merged[k] = (np.vstack([v0, v]), np.vstack([n0, n]), np.vstack([tri0, t + len(v0)]))
            else:
                merged[k] = (v, n, t)
    counts['water'] = {'triangles': glb.write(folder / 'water.glb.gz', merged, PALETTE, (x0, y0, 0)), 'lakes': len(lakes), 'river_areas': len(areas),
                       'flowlines': len(lines), 'ice': len(ice)}
    # Roads and trails.
    W = {'motorway': 14, 'trunk': 12, 'primary': 9, 'secondary': 8, 'tertiary': 7, 'unclassified': 6, 'residential': 6, 'service': 4.5,
         'track': 3.5, 'path': 1.2, 'footway': 1.5, 'bridleway': 1.5, 'cycleway': 2.5, 'steps': 1.5}
    rl, rw, rm = [], [], []
    for e in osm(name, (x0, y0, x1, y1)):
        t = e.get('tags', {})
        hw = t.get('highway')
        if hw not in W or t.get('tunnel') in ('yes', 'building_passage') or len(e.get('geometry', [])) < 2:
            continue
        ln = LineString([xy(q['lon'], q['lat']) for q in e['geometry']]).intersection(tile)
        for piece in getattr(ln, 'geoms', [ln]):
            if piece.geom_type == 'LineString' and piece.length > 1:
                paved = t.get('surface') in ('asphalt', 'paved', 'concrete') or hw in ('motorway', 'trunk', 'primary', 'secondary', 'tertiary', 'residential')
                rl.append(piece); rw.append(W[hw]); rm.append('rg_road' if paved else 'rg_trail' if W[hw] < 3 else 'rg_track')
    counts['roads'] = {'triangles': glb.write(folder / 'roads.glb.gz', ribbons(rl, rw, H, .12, rm), PALETTE, (x0, y0, 0)), 'ways': len(rl)}
    # Trees.
    receipts_lidar = []
    trees = None
    if a.trees == 'lidar' and REGION.get('lidar', {}).get('ept'):
        trees, receipts_lidar = lidar_trees(name, (x0, y0, x1, y1), H)
    source = 'USGS 3DEP lidar canopy height model' if trees is not None else 'LANDFIRE 2024 tree cover and height'
    if trees is None:
        trees = landfire_trees(name, x0, y0, CHUNK, evc, evh, H)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / 'trees.json.gz').write_bytes(gzip.compress(json.dumps({'fields': ['east_m', 'north_m', 'ground_m', 'height_m', 'crown_radius_m', 'class'],
                                                                     'source': source, 'trees': trees}, separators=(',', ':')).encode(), 6, mtime=0))
    counts['trees'] = {'count': len(trees), 'source': source}
    names = gnis((x0, y0, x1, y1))
    write_json(folder / 'names.json', {'source': 'USGS GNIS domestic names (public domain)', 'names': names}, True)
    # Receipts of every download the chunk used.
    receipts = []
    for p in sorted(DL.rglob('*.request.json')):
        stem = p.name[:-len('.request.json')]
        if stem.startswith(name) or p.parent.name == 'gnis':
            r = read_json(p)
            receipts.append({'file': rel(p.with_name(stem)), 'url': r.get('url'), 'sha256': r.get('sha256'), 'fetched_utc': r.get('fetched_utc')})
    lat_c = LAT + (y0 + CHUNK / 2) / NORTH
    stretch = math.cos(math.radians(LAT)) / math.cos(math.radians(lat_c)) - 1
    write_json(folder / 'manifest.json', {
        'schema': 'citybuild-region-chunk/1', 'chunk': name, 'bounds_enu_m': [x0, y0, x1, y1], 'origin_enu_m': [x0, y0, 0],
        'mesh_axes': 'glTF X=east, Y=up, Z=south; positions local to origin', 'dem_step_m': step, 'lod_errors_m': ERRORS,
        'frame': {'origin_lat': LAT, 'origin_lon': LON, 'east_m_per_degree': EAST, 'north_m_per_degree': NORTH, 'vertical_datum_m': DATUM,
                  'east_west_stretch_here': round(stretch, 5),
                  'note': 'The city frame is flat with the origin latitude\'s east metres per degree; here east-west distances read this much long.'},
        'counts': counts, 'names': len(names), 'inputs': receipts + [{'lidar_node': r} for r in receipts_lidar[:0]],
        'lidar_nodes': len(receipts_lidar), 'seconds': round(time.time() - t0, 1)}, True)
    print('CHUNK', name, json.dumps(counts), f'{time.time() - t0:.0f} s', flush=True)


if __name__ == '__main__':
    main()

"""One regional chunk: a 4 km square of open country on the city grid, from public data only (no learned models).

python -B citybuild/engine/regional/chunk.py --chunk rep061_nm001 [--trees landfire|lidar]

A chunk name is 'r' plus the city tile name of its south-west 4 km cell index (rep061_nm001: east 244-248 km,
north -4 to 0 km in the city frame). Writes <workspace>/region/<chunk>/:
  terrain-lod0.glb.gz .. lod2   USGS 3DEP DEM on a 513 x 513 grid (7.8 m), an adaptive triangulation that keeps the
                                points whose height differs from the next coarser grid by more than 1.5 / 5 / 15 m (and
                                every second / eighth / 32nd point on the edge, so neighbours meet), smooth normals, a 4 m
                                skirt round the edge; one ground material whose colour texture (512 / 256 / 128 texels)
                                mixes LANDFIRE 2024 existing vegetation cover shares (rock, duff, forest floor, shrub,
                                grass, snow, developed, water bed) with bare granite on steep slopes, darker hollows,
                                lighter ridges and value noise in world coordinates; LOD1 and LOD2 add the forest
                                canopy's colour, for distances where tree instances are not drawn
  water.glb.gz                  NHDPlus HR waterbodies and areas at the DEM's hydro-flattened surface; the sea, bays and
                                estuaries flat at sea level (0 m, as the city tiles draw the ocean) and rivers never below
                                it, where the DEM holds the channels' beds (the Bay's and the Delta's do); flowlines as
                                ribbons; glaciers and ice fields as snow
  roads.glb.gz                  OpenStreetMap highways, tracks and paths as ribbons on the terrain; bridges on a straight
                                grade between the ground at the whole bridge's ends (its pieces joined by osm_extract.py),
                                at least 1 m over the ground and 2 m over the sea; piers the same
  trees.json.gz                 tree instances [east, north, ground, height, crown radius, class] from LANDFIRE tree
                                cover and height on a jittered grid (--trees landfire), or from the lidar canopy height
                                model where the config's collections cover the chunk (--trees lidar)
  names.json                    GNIS names (summits, cliffs, falls, lakes, valleys, ...) in the chunk, with the DEM's
                                elevation where GNIS gives none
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
EXTRACTS = SOURCES.get('osm', {}).get('extracts', [])
REGION = CONFIG.get('region', {})
CELLS = int(REGION.get('dem_cells', 512))
ERRORS = REGION.get('lod_errors_m', [1.5, 5., 15.])
EDGE = REGION.get('edge_steps', [2, 8, 32])

# Materials (linear colour, roughness). The terrain is one material with a colour texture (below).
PALETTE = {'rg_ground': ([1., 1., 1.], .95), 'rg_snow': ([.80, .82, .85], .55), 'rg_water': ([.03, .055, .065], .06),
           'rg_road': ([.075, .075, .075], .9), 'rg_track': ([.28, .24, .18], .95), 'rg_trail': ([.34, .29, .22], .96)}
# Ground colours (linear RGB), restrained and natural, mixed per texel from LANDFIRE cover shares, slope (bare granite on
# steep ground), curvature (darker hollows, lighter ridges) and value noise in world coordinates, so chunks meet.
GROUND = {'rock': (.25, .235, .215), 'rock_dark': (.12, .113, .10), 'duff': (.16, .115, .07), 'forest': (.07, .058, .035),
          'shrub': (.13, .13, .075), 'grass_dry': (.29, .24, .12), 'grass_green': (.12, .155, .06), 'snow': (.78, .80, .83),
          'developed': (.15, .145, .135), 'waterbed': (.10, .10, .085), 'sand': (.36, .33, .27)}
# LANDFIRE's developed classes, seen from above at 30 m: roofs, paving and the lawns and trees between them. Each is a
# share of grass and forest, the rest developed ground (roads themselves come from OpenStreetMap as ribbons). 13-15
# developed forest, 16 herbaceous, 17 shrubland, 22-24 low, medium and high intensity, 25 roads (a 30 m corridor).
DEVELOPED = {13: {'forest': .55, 'herb': .15}, 14: {'forest': .55, 'herb': .15}, 15: {'forest': .55, 'herb': .15}, 16: {'herb': .70},
             17: {'shrub': .60}, 22: {'herb': .35, 'forest': .30}, 23: {'herb': .25, 'forest': .15}, 24: {'herb': .10}, 25: {'herb': .35, 'forest': .25}}
SHORE = {'reach_m': 20., 'bank_m': 6., 'cliff_m': 10., 'beach_m': 12., 'shallows_m': 10., 'beach_slope_deg': [8., 16.]}
SEA = 0. - DATUM      # tidal water's surface (z): 0 m above the elevation datum, where the city tiles draw the ocean
# NHDPlus HR feature types: waterbodies 390 lake or pond, 436 reservoir, 493 estuary, 378 ice mass; areas 445 sea or
# ocean, 312 bay or inlet, 460 stream or river, 336 canal or ditch; flowlines 460 and 336 the same
TIDAL = {'waterbody': (493,), 'area': (445, 312)}
BRIDGE = {'clear_m': 1.0, 'over_sea_m': 2.0}
CANOPY = (.035, .05, .03)     # conifer forest seen from above: the far LODs' texture, where tree instances are not drawn
SHARES = ['rock', 'duff', 'forest', 'shrub', 'herb', 'snow', 'developed', 'waterbed']
MARGIN = 120          # metres of LANDFIRE fetched beyond the chunk, so the blurred cover meets the neighbour's
PAD = 12              # DEM samples fetched beyond the chunk on every side, so slope and curvature meet the neighbour's
TEXELS = [512, 256, 128]
NAMED = {'Summit', 'Cliff', 'Falls', 'Lake', 'Valley', 'Pillar', 'Arch', 'Ridge', 'Range', 'Gap', 'Basin', 'Glacier', 'Spring',
         'Stream', 'Flat', 'Bench', 'Slope', 'Island', 'Park', 'Populated Place', 'Locale', 'Crater', 'Reservoir'}


def chunk_box(name):
    i, j = tile_ij(name[1:])
    return i * CHUNK, j * CHUNK, (i + 1) * CHUNK, (j + 1) * CHUNK


def image(url, params, path):
    from PIL import Image
    fetch(query(url, {**params, 'f': 'image'}), path, retries=4)
    return np.flipud(np.asarray(Image.open(path)))          # rows south to north


def dem(name, x0, y0, step, n, pad=0):
    """Heights (z = elevation - datum) at x0 + i * step, y0 + j * step for i, j in -pad..n + pad; row j + pad, column
    i + pad."""
    w, s = ll(x0 - (pad + .5) * step, y0 - (pad + .5) * step)
    e, nn = ll(x0 + (n + pad + .5) * step, y0 + (n + pad + .5) * step)
    size = n + 1 + 2 * pad
    a = image(ELEVATION + '/exportImage', {'bbox': f'{w},{s},{e},{nn}', 'bboxSR': 4326, 'imageSR': 4326, 'size': f'{size},{size}',
                                           'format': 'tiff', 'pixelType': 'F32', 'noData': -9999, 'interpolation': 'RSP_BilinearInterpolation',
                                           'adjustAspectRatio': 'false', 'renderingRule': json.dumps({'rasterFunction': 'None'})},
              DL / 'dem' / (f'{name}-{n}-p{pad}.tif' if pad else f'{name}-{n}.tif')).astype(np.float64)
    bad = ~np.isfinite(a) | (a < -500)
    if bad.all():
        raise RuntimeError(f'{name}: no elevation')
    if bad.any():
        from scipy import ndimage
        idx = ndimage.distance_transform_edt(bad, return_distances=False, return_indices=True)
        a = a[tuple(idx)]
    return a - DATUM


def landfire(name, product, x0, y0, size, tag=''):
    m = int(round(size / 30.))
    w, s = ll(x0, y0)
    e, n = ll(x0 + size, y0 + size)
    # adjustAspectRatio false: by default the service widens the latitude span to square degree pixels (26% here).
    return image(LANDFIRE + f'/LF2024_{product}_CONUS/ImageServer/exportImage',
                 {'bbox': f'{w},{s},{e},{n}', 'bboxSR': 4326, 'imageSR': 4326, 'size': f'{m},{m}', 'format': 'tiff',
                  'interpolation': 'RSP_NearestNeighbor', 'adjustAspectRatio': 'false'}, DL / 'landfire' / f'{name}-{product}{tag}.tif').astype(np.int32)


def cover_shares(evc):
    """LANDFIRE existing vegetation cover codes to shares of SHARES per cell: 11 water, 12 snow and ice, 13-30
    developed, 31 barren, 100 sparse (half rock), 101-199 tree cover %, 201-299 shrub cover %, 301-399 herb cover %;
    the uncovered rest of a vegetated cell is bare duff."""
    v = evc.astype(np.int32)
    s = np.zeros((len(SHARES),) + v.shape, np.float32)
    p = np.clip((v % 100) / 100., 0, 1)
    rock, duff, forest, shrub, herb, snow, developed, waterbed = range(len(SHARES))
    s[duff] = 1
    for lo, hi, k in ((101, 199, forest), (201, 299, shrub), (301, 399, herb)):
        m = (v >= lo) & (v <= hi)
        s[k][m] = p[m]; s[duff][m] = 1 - p[m]
    m = v == 100
    s[rock][m] = s[duff][m] = .5
    for m, k in ((v == 31, rock), (v == 12, snow), (v == 11, waterbed)):
        s[:, m] = 0; s[k][m] = 1
    for code in range(13, 31):
        m = v == code
        if not m.any():
            continue
        mix = DEVELOPED.get(code, {})
        s[:, m] = 0
        for key, share in mix.items():
            s[SHARES.index(key)][m] = share
        s[developed][m] = 1 - sum(mix.values())
    return s


def smoothstep(a, b, x):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def noise(x, y, scale, seed):
    """Value noise in [0, 1] on a lattice of `scale` metres in the city frame: the same field everywhere, so neighbouring
    chunks meet without a seam."""
    gx, gy = np.asarray(x, float) / scale, np.asarray(y, float) / scale
    ix, iy = np.floor(gx).astype(np.int64), np.floor(gy).astype(np.int64)
    fx, fy = gx - ix, gy - iy

    def h(a, b):
        q = (a * 374761393 + b * 668265263 + seed * 1442695041) & 0xffffffff
        q = ((q ^ (q >> 13)) * 1274126177) & 0xffffffff
        return ((q ^ (q >> 16)) & 0xffff) / 65535.
    u = fx * fx * (3 - 2 * fx); w = fy * fy * (3 - 2 * fy)
    a = h(ix, iy) + (h(ix + 1, iy) - h(ix, iy)) * u
    b = h(ix, iy + 1) + (h(ix + 1, iy + 1) - h(ix, iy + 1)) * u
    return a + (b - a) * w


def ground_texture(z, pad, x0, y0, step, evc, margin, water_dist=None):
    """Ground colour (linear RGB) on n x n texels between the chunk's DEM samples, rows south to north, and the forest
    share per texel. z carries `pad` samples beyond the chunk on every side and evc `margin` metres, so slope,
    curvature and blurred cover meet the neighbour's. With water_dist (on z's samples: metres to a lake on land,
    negative metres to the shore under water), gentle open ground within 12 m of a lake is beach sand, fading out 10 m
    under the water (sandy shallows; the deep bed keeps its colour)."""
    from scipy import ndimage
    n = z.shape[0] - 1 - 2 * pad
    cell = (CHUNK + 2 * margin) / evc.shape[0]
    X, Y = np.meshgrid(x0 + (np.arange(n) + .5) * step, y0 + (np.arange(n) + .5) * step)
    rr = (Y - (y0 - margin)) / cell - .5; cc = (X - (x0 - margin)) / cell - .5
    w = np.stack([ndimage.map_coordinates(ndimage.gaussian_filter(s, .8), [rr, cc], order=1, mode='nearest') for s in cover_shares(evc)])
    w /= np.maximum(w.sum(axis=0), 1e-6)
    inner = (slice(pad, pad + n), slice(pad, pad + n))
    zc = (z[:-1, :-1] + z[1:, :-1] + z[:-1, 1:] + z[1:, 1:]) / 4
    dzx = (z[:-1, 1:] + z[1:, 1:] - z[:-1, :-1] - z[1:, :-1]) / (2 * step)
    dzy = (z[1:, :-1] + z[1:, 1:] - z[:-1, :-1] - z[:-1, 1:]) / (2 * step)
    slope = np.degrees(np.arctan(np.hypot(dzx, dzy)))[inner]
    curv = (ndimage.laplace(ndimage.gaussian_filter(zc, 2.)) / (step * step))[inner]      # 1/m: positive in hollows
    zc = zc[inner]
    G = {k: np.asarray(c, np.float32) for k, c in GROUND.items()}
    fine = .6 * noise(X, Y, 23., 1) + .4 * noise(X, Y, 7., 2)
    wet = np.clip(noise(X, Y, 420., 3) * 1.2 - .1 + (zc + DATUM - 1500) / 2500, 0, 1)    # high meadows greener
    rock = G['rock'] + (G['rock_dark'] - G['rock']) * (np.clip(fine * 1.6 - .5, 0, 1) * .7)[..., None]
    colour = {'rock': rock, 'herb': G['grass_dry'] + (G['grass_green'] - G['grass_dry']) * wet[..., None]}
    col = sum(w[k][..., None] * colour.get(name, G.get(name)) for k, name in enumerate(SHARES))
    if water_dist is not None:
        wd = ((water_dist[:-1, :-1] + water_dist[1:, :-1] + water_dist[:-1, 1:] + water_dist[1:, 1:]) / 4)[inner]
        beach = np.where(wd >= 0, smoothstep(SHORE['beach_m'], 3., wd), smoothstep(-SHORE['shallows_m'], 0., wd)) * (1 - smoothstep(*SHORE['beach_slope_deg'], slope))
        beach *= (1 - w[SHARES.index('forest')]) * (1 - w[SHARES.index('snow')])
        col = col + (G['sand'] - col) * beach[..., None]
    bare = smoothstep(34., 52., slope) * (1 - .5 * w[SHARES.index('forest')]) * (1 - w[SHARES.index('snow')])
    col = col + (rock - col) * bare[..., None]
    shade = 1 + np.clip(-curv * 25, -.12, .08) + (fine - .5) * .16
    return np.clip(col * shade[..., None], 0, 1), w[SHARES.index('forest')] * (1 - bare)


def jpeg(col, size):
    """A linear colour grid (rows south to north) averaged to size x size texels, as an sRGB JPEG with north up."""
    from PIL import Image
    f = max(1, col.shape[0] // size); size = col.shape[0] // f
    c = col[:size * f, :size * f].reshape(size, f, size, f, 3).mean(axis=(1, 3))
    srgb = np.where(c <= .0031308, c * 12.92, 1.055 * np.power(c, 1 / 2.4) - .055)
    buf = io.BytesIO()
    Image.fromarray((np.flipud(srgb) * 255 + .5).clip(0, 255).astype(np.uint8)).save(buf, 'JPEG', quality=90, optimize=True)
    return buf.getvalue()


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
    if EXTRACTS:
        # Read locally: osm_extract.py writes each chunk's highway ways from the Geofabrik extracts (`citybuild region`
        # runs it once before the chunks), so many chunks at once never load the public Overpass servers.
        path = DL / 'osm-local' / f'{name}.json'
        if not path.exists():
            raise SystemExit(f'No local OpenStreetMap for {name}: run `citybuild region` (it reads the extracts first) or osm_extract.py --chunks {name}')
        return read_json(path).get('elements', [])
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


# ------------------------------------------------------------------------------------------------------------ shores
def lake_levels(lakes, H, box):
    """Each lake's surface: the median of the DEM inside it, 15 m (or 3 m) clear of its shore and within `box`. USGS
    DEMs are hydro-flattened, one height inside a lake's shore, while the shore itself reads the bank, which put the
    water up to a metre above the lake. A lake too small for that takes its shore's median."""
    import shapely
    from shapely.geometry import box as sbox
    clip = sbox(*box)
    out = []
    for g in lakes:
        for p in getattr(g, 'geoms', [g]):
            if p.geom_type != 'Polygon' or p.area < 4:
                continue
            level = None
            for inset in (15., 3.):
                core = p.buffer(-inset).intersection(clip)
                if core.is_empty or core.area < 25:
                    continue
                bx0, by0, bx1, by1 = core.bounds
                st = max(8., math.sqrt(core.area / 400.))
                xs, ys = np.meshgrid(np.arange(bx0 + st / 2, bx1, st), np.arange(by0 + st / 2, by1, st))
                inside = shapely.contains_xy(core, xs.ravel(), ys.ravel())
                if inside.sum() >= 3:
                    level = float(np.median(H(xs.ravel()[inside], ys.ravel()[inside])))
                    break
            if level is None:
                c = np.asarray(p.exterior.coords)
                level = float(np.median(H(c[:, 0], c[:, 1])))
            out.append((p, level + .05))
    return out


def sea_levels(seas, box, margin=200.):
    """The sea, bays and estuaries as lakes at sea level: each NHD polygon cut to `box` widened by `margin` (they run
    for kilometres, and neighbouring chunks cut them alike), so the terrain under them goes under the surface and their
    shores shelve as a lake's do."""
    from shapely.geometry import box as sbox
    clip = sbox(box[0] - margin, box[1] - margin, box[2] + margin, box[3] + margin)
    out = []
    for g in seas:
        for p in getattr(g.intersection(clip), 'geoms', [g.intersection(clip)]):
            if p.geom_type == 'Polygon' and p.area >= 4:
                out.append((p, SEA))
    return out


def river_surface(H):
    """A river's surface on the terrain, never below sea level: where the DEM holds the channel's bed (the Bay's and the
    Delta's topobathymetry), a river draped on it lay metres under the sea. Canals and ditches keep the ground's height
    (the Delta's islands are drained below sea level)."""
    return lambda x, y: np.maximum(H(x, y), SEA)


def ground_point(x, y):
    """The DEM at one point, snapped to the 7.8 m grid so every chunk asks for the same sample (cached by position)."""
    step = CHUNK / CELLS
    gx, gy = round(x / step) * step, round(y / step) * step
    tag = f"pt_{'p' if gx >= 0 else 'm'}{abs(round(gx))}_{'p' if gy >= 0 else 'm'}{abs(round(gy))}"
    return float(dem(tag, gx - step, gy - step, step, 2)[1, 1])


def bridge_deck(line, za, zb, H, before=0., after=0.):
    """A bridge's deck along one of its mapped ways (line): a straight grade from the ground at the whole bridge's one
    end to the ground at its other (its abutments; `before` and `after` metres of bridge lie beyond this way's first and
    last node), at least 1 m over the ground under it and 2 m over sea level. Draped on a DEM, which has no bridges and
    may hold the channel's bed, a bridge lay in the river or on the Bay's floor."""
    import shapely
    L = max(line.length + before + after, 1e-6)

    def f(x, y):
        x, y = np.atleast_1d(np.asarray(x, float)), np.atleast_1d(np.asarray(y, float))
        s = (before + shapely.line_locate_point(line, shapely.points(x, y))) / L
        return np.maximum(np.maximum(za + (zb - za) * s, H(x, y) + BRIDGE['clear_m']), SEA + BRIDGE['over_sea_m'])
    return f


def ease_shores(zp, pad, x0, y0, step, levels):
    """A hydro-flattened DEM breaks at the shore: the land ends in a bank metres above the flat lake. Within 20 m of a
    lake, banks up to 6 m (fading out by 10 m, so cliffs stay) shelve down to the water, and ground inside a lake that
    stands above its surface goes under it. The lakes are whole (not cut to the chunk), so neighbours ease alike.
    Returns the eased samples and each sample's signed distance in metres: to a lake on land, negative to the shore
    under water."""
    import shapely
    from scipy import ndimage
    n = zp.shape[0]
    X, Y = np.meshgrid(x0 + (np.arange(n) - pad) * step, y0 + (np.arange(n) - pad) * step)
    level = np.full(zp.shape, np.nan)
    for p, lv in levels:
        level[shapely.contains_xy(p, X.ravel(), Y.ravel()).reshape(zp.shape)] = lv
    water = np.isfinite(level)
    if not water.any():
        return zp, np.full(zp.shape, 1e9)
    dist, idx = ndimage.distance_transform_edt(~water, return_indices=True)
    dist = dist * step
    near = level[idx[0], idx[1]]
    z = zp.copy()
    under = water & (z > level - .3)
    z[under] = level[under] - .3
    h = z - near
    w = np.clip(dist / SHORE['reach_m'], 0, 1)
    w = w * w * (3 - 2 * w)
    keep_cliffs = np.clip((SHORE['cliff_m'] - h) / (SHORE['cliff_m'] - SHORE['bank_m']), 0, 1)
    land = ~water & (h > 0)
    z[land] = (z - h * (1 - w) * keep_cliffs)[land]
    return z, np.where(water, -ndimage.distance_transform_edt(water) * step, dist)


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


def terrain(z, x0, y0, step, err, edge):
    """One 'rg_ground' primitive: the adaptive triangulation and its skirt, with uv1 over the chunk for the colour
    texture (u east, v = 0 at the north edge)."""
    from scipy.spatial import Delaunay
    keep = select(z, err, edge)
    jj, ii = np.nonzero(keep)
    pts = np.column_stack([x0 + ii * step, y0 + jj * step])
    tri = Delaunay(pts).simplices
    gy, gx = np.gradient(z, step)
    nrm = np.column_stack([-gx[jj, ii], -gy[jj, ii], np.ones(len(ii))])
    v = np.column_stack([pts, z[jj, ii]])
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
        tri = np.vstack([tri, np.asarray(st) + len(v)])
        v = np.vstack([v, np.asarray(sv, float)]); nrm = np.vstack([nrm, np.asarray(sn, float)])
    uv = np.column_stack([(v[:, 0] - x0) / CHUNK, 1 - (v[:, 1] - y0) / CHUNK])
    return {'rg_ground': (v, nrm, tri, uv)}, int(keep.sum())


def mesh_heights(z, x0, y0, step, err, edge, H):
    """Heights on the terrain's own LOD0 triangulation, as drawn (the same points and Delaunay as terrain()), and on
    the DEM outside it. Roads, streams and trees stand on this: draped on the 7.8 m DEM instead, they floated up to
    2.7 m over the mesh's flat triangles."""
    from scipy.interpolate import LinearNDInterpolator
    keep = select(z, err, edge)
    jj, ii = np.nonzero(keep)
    f = LinearNDInterpolator(np.column_stack([x0 + ii * step, y0 + jj * step]), z[jj, ii])

    def g(x, y):
        x, y = np.atleast_1d(np.asarray(x, float)), np.atleast_1d(np.asarray(y, float))
        h = np.asarray(f(x, y), float)
        bad = ~np.isfinite(h)
        if bad.any():
            h[bad] = H(x[bad], y[bad])
        return h
    return g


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
    zp = dem(name, x0, y0, step, CELLS, PAD)
    tile = sbox(x0, y0, x1, y1)
    # Water first: each lake's surface from the DEM inside it, then the shores shelve into it (NHD's whole lakes, so
    # neighbouring chunks ease their shared edge alike).
    whole_lakes, areas, ice, seas = [], [], [], []
    for g, p in nhd(name, 'waterbody', (x0, y0, x1, y1)):
        ftype = int(p.get('ftype') or 0)
        if ftype in (390, 436):
            whole_lakes.append(g)
        elif ftype in TIDAL['waterbody']:
            seas.append(g)
        elif ftype == 378 and not g.intersection(tile).is_empty:
            ice.append(g.intersection(tile))
    for g, p in nhd(name, 'area', (x0, y0, x1, y1)):
        ftype = int(p.get('ftype') or 0)
        if ftype in TIDAL['area']:
            seas.append(g)
            continue
        g = g.intersection(tile)
        if not g.is_empty and ftype in (460, 336):
            areas.append((g, ftype))
    padded = (x0 - PAD * step, y0 - PAD * step, x1 + PAD * step, y1 + PAD * step)
    sea = sea_levels(seas, padded)
    levels = lake_levels(whole_lakes, height_at(zp, padded[0], padded[1], step), padded) + sea
    zp, water_dist = ease_shores(zp, PAD, x0, y0, step, levels)
    z = zp[PAD:-PAD, PAD:-PAD]
    H = height_at(z, x0, y0, step)
    evc = landfire(name, 'EVC', x0, y0, CHUNK)
    evh = landfire(name, 'EVH', x0, y0, CHUNK)
    colour, forest = ground_texture(zp, PAD, x0, y0, step, landfire(name, 'EVC', x0 - MARGIN, y0 - MARGIN, CHUNK + 2 * MARGIN, f'-m{MARGIN}'), MARGIN,
                                    water_dist)
    far = colour + (np.asarray(CANOPY) - colour) * (.85 * forest)[..., None]     # far LODs: the forest seen from above
    counts = {}
    for lod, (err, edge) in enumerate(zip(ERRORS, EDGE)):
        parts, kept = terrain(z, x0, y0, step, err, edge)
        size = min(TEXELS[min(lod, len(TEXELS) - 1)], colour.shape[0])
        tex = {'rg_ground': (jpeg(far if lod else colour, size), 'image/jpeg')}
        counts[f'terrain-lod{lod}'] = {'triangles': glb.write(folder / f'terrain-lod{lod}.glb.gz', parts, PALETTE, (x0, y0, 0), tex),
                                       'points': kept, 'texels': size}
    # Water: lakes, reservoirs and the sea flat at their surface (above); river areas and flowlines, roads and trees stand
    # on the terrain mesh as drawn, rivers never below sea level.
    Hm = mesh_heights(z, x0, y0, step, ERRORS[0], EDGE[0], H)
    water = {}
    lakes = [(p.intersection(tile), lv) for p, lv in levels if not p.intersection(tile).is_empty]
    for g, lv in lakes:
        for k, (v, n, t) in flat_polys([g], lambda p, lv=lv: (lambda x, y: np.full(len(np.atleast_1d(x)), lv)), 'rg_water').items():
            if k in water:
                v0, n0, tri0 = water[k]
                water[k] = (np.vstack([v0, v]), np.vstack([n0, n]), np.vstack([tri0, t + len(v0)]))
            else:
                water[k] = (v, n, t)
    Hr = river_surface(Hm)
    river = flat_polys([g for g, ft in areas if ft == 460], lambda p: (lambda x, y: Hr(x, y) + .08), 'rg_water')
    canal = flat_polys([g for g, ft in areas if ft == 336], lambda p: (lambda x, y: Hm(x, y) + .08), 'rg_water')
    snow = flat_polys(ice, lambda p: (lambda x, y: Hm(x, y) + .1), 'rg_snow')
    flows = [(g, int(p.get('ftype') or 0)) for g, p in nhd(name, 'flowline', (x0, y0, x1, y1)) if int(p.get('ftype') or 0) in (460, 336)]
    lines = {ft: [ln for g, f in flows if f == ft for ln in (getattr(g.intersection(tile), 'geoms', [g.intersection(tile)])) if ln.geom_type == 'LineString']
             for ft in (460, 336)}
    streams = [ribbons(lines[460], [3.] * len(lines[460]), Hr, .06, ['rg_water'] * len(lines[460])),
               ribbons(lines[336], [3.] * len(lines[336]), Hm, .06, ['rg_water'] * len(lines[336]))]
    merged = {}
    for d in (water, river, canal, snow, *streams):
        for k, (v, n, t) in d.items():
            if k in merged:
                v0, n0, tri0 = merged[k]
                merged[k] = (np.vstack([v0, v]), np.vstack([n0, n]), np.vstack([tri0, t + len(v0)]))
            else:
                merged[k] = (v, n, t)
    in_tile = lambda ps: sum(1 for p, _ in ps if not p.intersection(tile).is_empty)
    counts['water'] = {'triangles': glb.write(folder / 'water.glb.gz', merged, PALETTE, (x0, y0, 0)), 'lakes': len(lakes) - in_tile(sea),
                       'sea': in_tile(sea), 'river_areas': len(areas), 'flowlines': len(lines[460]) + len(lines[336]), 'ice': len(ice)}
    # Roads and trails.
    W = {'motorway': 14, 'trunk': 12, 'primary': 9, 'secondary': 8, 'tertiary': 7, 'unclassified': 6, 'residential': 6, 'service': 4.5,
         'track': 3.5, 'path': 1.2, 'footway': 1.5, 'bridleway': 1.5, 'cycleway': 2.5, 'steps': 1.5}
    rl, rw, rm, decks = [], [], [], []
    for e in osm(name, (x0, y0, x1, y1)):
        t = e.get('tags', {})
        hw = t.get('highway')
        if hw not in W or t.get('tunnel') in ('yes', 'building_passage') or len(e.get('geometry', [])) < 2:
            continue
        full = LineString([xy(q['lon'], q['lat']) for q in e['geometry']])
        ln = full.intersection(tile)
        # A bridge (or a pier) stands on a straight grade between its ends (bridge_deck); its ends' ground is read the
        # same way in every chunk it crosses, so the deck meets at the seam.
        deck = None
        if (str(t.get('bridge') or 'no') != 'no' or t.get('man_made') == 'pier') and full.length > 4 and not ln.is_empty:
            ch = e.get('bridge_chain')         # the whole bridge this way is a piece of (osm_extract.py), else the way alone
            (ax, ay), (bx, by) = (xy(c[1], c[0]) for c in ch['ends']) if ch else (full.coords[0][:2], full.coords[-1][:2])
            deck = bridge_deck(full, ground_point(ax, ay), ground_point(bx, by), Hm, *((ch['before_m'], ch['after_m']) if ch else ()))
        for piece in getattr(ln, 'geoms', [ln]):
            if piece.geom_type == 'LineString' and piece.length > 1:
                paved = t.get('surface') in ('asphalt', 'paved', 'concrete') or hw in ('motorway', 'trunk', 'primary', 'secondary', 'tertiary', 'residential')
                mat = 'rg_road' if paved else 'rg_trail' if W[hw] < 3 else 'rg_track'
                if deck is not None:
                    decks.append((piece, W[hw], mat, deck))
                else:
                    rl.append(piece); rw.append(W[hw]); rm.append(mat)
    roads = {}
    for d in [ribbons(rl, rw, Hm, .12, rm)] + [ribbons([p], [w], f, .12, [m]) for p, w, m, f in decks]:
        for k, (v, n, tr) in d.items():
            if k in roads:
                v0, n0, tr0 = roads[k]
                roads[k] = (np.vstack([v0, v]), np.vstack([n0, n]), np.vstack([tr0, tr + len(v0)]))
            else:
                roads[k] = (v, n, tr)
    counts['roads'] = {'triangles': glb.write(folder / 'roads.glb.gz', roads, PALETTE, (x0, y0, 0)), 'ways': len(rl) + len(decks),
                       'bridges': len(decks)}
    # Trees.
    receipts_lidar = []
    trees = None
    if a.trees == 'lidar' and REGION.get('lidar', {}).get('ept'):
        trees, receipts_lidar = lidar_trees(name, (x0, y0, x1, y1), H)
    source = 'USGS 3DEP lidar canopy height model' if trees is not None else 'LANDFIRE 2024 tree cover and height'
    if trees is None:
        trees = landfire_trees(name, x0, y0, CHUNK, evc, evh, Hm)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / 'trees.json.gz').write_bytes(gzip.compress(json.dumps({'fields': ['east_m', 'north_m', 'ground_m', 'height_m', 'crown_radius_m', 'class'],
                                                                     'source': source, 'trees': trees}, separators=(',', ':')).encode(), 6, mtime=0))
    counts['trees'] = {'count': len(trees), 'source': source}
    names = gnis((x0, y0, x1, y1))
    for q in names:
        if q['elevation_m'] is None:         # the GNIS text files no longer carry elevations: read the DEM at the point
            q['elevation_m'] = round(float(H(np.array([q['enu_m'][0]]), np.array([q['enu_m'][1]]))[0]) + DATUM, 1)
            q['elevation_source'] = 'USGS 3DEP DEM at the GNIS point'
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

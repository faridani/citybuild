"""Lidar-measured shape for an OpenBuild package: the dense USGS 3DEP point cloud over a building gives each part its
measured top, roof shape and pitch (domes keep their measured profile), splits a single mapped outline into its measured
levels, and scores the finished model against the survey. Deterministic arithmetic on public-domain points
(lidar_kit.py); no learned models.

Policy (--lidar):
  prefer  measured heights replace mapped ones that differ by more than max(1.5 m, 8%); a confident roof fit replaces a
          default or flat roof shape; a single outline with two or more measured levels becomes one part per level
  fill    only parts without a mapped height or roof shape take measured values
  off     no lidar
Every change is recorded in the part's sources, beside what OSM said.
"""
import json
import math

import numpy as np
import shapely
from shapely.geometry import Polygon, Point
from shapely.geometry.polygon import orient

from common import CONFIG, LIDAR_CACHE, LAT, LON, EAST, NORTH, DATUM
import lidar_kit

BASE = CONFIG.get('sources', {}).get('lidar', {}).get('ept')
UA = 'citybuild/0.2 (open-data city model builder; cached single-client requests)'
S3DB = {'gable': 'gabled', 'hip': 'hipped', 'pyramid': 'pyramidal', 'mansard': 'mansard', 'gambrel': 'gambrel', 'shed': 'skillion', 'flat': 'flat'}


def available():
    return bool(BASE)


def survey(key, outline, depth=10, res=.5, margin=15.):
    """Grids (dsm, dtm, hard) at `res` metres over the outline plus a margin, cached per building and depth (read again
    when an older version cached them with gaps the collections now configured may fill, lidar_kit.current)."""
    folder = LIDAR_CACHE / 'landmarks'
    folder.mkdir(parents=True, exist_ok=True)
    x0, y0, x1, y1 = outline.bounds
    box = (math.floor(x0 - margin), math.floor(y0 - margin), math.ceil(x1 + margin), math.ceil(y1 + margin))
    path = folder / f"{key.replace('/', '-')}-d{depth}-r{res:g}-v2.npz"
    if path.exists():
        with np.load(path) as g:
            if lidar_kit.current(g, lidar_kit.collections(BASE)):
                return {'dsm': g['dsm'], 'dtm': g['dtm'], 'hard': g['hard'], 'veg': g['veg'], 'origin': tuple(g['box'][:2]), 'res': res,
                        'box': tuple(g['box']), 'points': int(g['points']), 'receipts': json.loads(str(g['receipts']))}
    cloud = lidar_kit.Cloud(BASE, LIDAR_CACHE, LAT, LON, EAST, NORTH, DATUM, UA)
    pts, receipts = cloud.points(box, depth)
    grids = lidar_kit.grids(pts, box, res, ('dsm', 'dtm', 'hard', 'veg'))
    np.savez_compressed(path, **grids, box=np.array(box, float), points=len(pts['x']), receipts=json.dumps(receipts),
                        considered=json.dumps(lidar_kit.collections(BASE)))
    return {**grids, 'origin': box[:2], 'res': res, 'box': box, 'points': len(pts['x']), 'receipts': receipts}


def _centres(G):
    h, w = G['dsm'].shape
    yy, xx = np.mgrid[0:h, 0:w]
    return G['origin'][0] + (xx + .5) * G['res'], G['origin'][1] + (yy + .5) * G['res']


def _assign(parts, cx, cy):
    """Cell -> index of the smallest part containing it (-1 outside): a tower's cells belong to the tower, not to the
    podium part drawn under it."""
    owner = np.full(cx.shape, -1, int)
    best = np.full(cx.shape, np.inf)
    for k, p in enumerate(parts):
        inside = shapely.contains_xy(p.geometry, cx, cy)
        smaller = inside & (p.geometry.area < best)
        owner[smaller] = k
        best[smaller] = p.geometry.area
    return owner


def _dome_profile(xs, ys, zs, g, eave):
    """Measured dome profile [(radius share, height share)] from the rim (1, 0) to the crown (0, 1), or None."""
    c = g.centroid
    rmax = max(math.dist((c.x, c.y), q) for q in g.exterior.coords)
    r = np.hypot(xs - c.x, ys - c.y) / rmax
    bins = np.linspace(0, 1, 9)
    prof = []
    for a, b in zip(bins, bins[1:]):
        sel = (r >= a) & (r < b)
        if sel.sum() < 3:
            return None
        prof.append(float(np.median(zs[sel])))
    top = prof[0]
    rh = top - eave
    if rh < 1.5 or any(q > p + .4 for p, q in zip(prof, prof[1:])):
        return None
    shares = [(float((a + b) / 2), min(max((z - eave) / rh, 0.), 1.)) for a, b, z in zip(bins, bins[1:], prof)]
    return rh, [(1., 0.)] + [(s, f) for s, f in reversed(shares)] + [(0., 1.)]


def measure(parts, outline, G, mode='prefer', notes=None):
    """Measured tops and roofs for the parts (s3db.Part objects in local ENU metres, base/top relative to the lowest
    ground under the outline, which is G's ground here). Returns a per-part report."""
    cx, cy = _centres(G)
    ground = float(np.min(G['dtm'][shapely.contains_xy(outline, cx, cy)])) if shapely.contains_xy(outline, cx, cy).any() else float(np.median(G['dtm']))
    # Clean cells: a single return (roofs, paving), not foliage, and at least 1 m from another part's wall.
    clean = np.isfinite(G['hard']) & (np.nan_to_num(G.get('veg', np.zeros_like(G['hard'])), nan=0.) < .3)
    owner = _assign(parts, cx, cy)
    report = []
    for k, p in enumerate(parts):
        src = p.sources
        walls = [q.geometry.boundary for j, q in enumerate(parts) if j != k]
        near = shapely.contains_xy(shapely.union_all(walls).buffer(1.), cx, cy) if walls else np.zeros(cx.shape, bool)
        own = (owner == k) & shapely.contains_xy(p.geometry.buffer(-.6), cx, cy) & clean & ~near
        need = max(12, .2 * p.geometry.area / G['res'] ** 2 * .5)
        row = {'osm': p.key, 'cells': int(own.sum())}
        if own.sum() < need:
            row['note'] = 'too few clean survey cells (foliage, overlaps or a small part)'
            report.append(row)
            continue
        zs = G['hard'][own]
        top = float(np.percentile(zs, 95)) - ground
        spread = float(np.percentile(zs, 90) - np.percentile(zs, 10))
        row.update({'lidar_top_m': round(top, 2), 'spread_m': round(spread, 2), 'mapped_top_m': round(p.top, 2), 'top_source': src.get('top')})
        mapped = str(src.get('top', '')).startswith('OSM height')
        good = zs - ground > p.base + 1.5
        fit = None
        if good.sum() >= 12:
            inner = p.geometry.buffer(-.6)
            inner = max([q for q in getattr(inner, 'geoms', [inner]) if q.geom_type == 'Polygon'], key=lambda q: q.area)
            outer = max([q for q in getattr(p.geometry, 'geoms', [p.geometry]) if q.geom_type == 'Polygon'], key=lambda q: q.area)
            # Landmark roofs run steeper than houses (Gothic naves, spires): pitches up to 72 degrees.
            fit = lidar_kit.fit_roof(np.column_stack([cx[own][good], cy[own][good], zs[good]]), inner, outer, max_pitch=72.)
        # A measured top is trusted when the roof reads as one surface: level within 2.5 m, or a pitched fit within 35 cm.
        reliable = spread < 2.5 or (fit is not None and fit['shape'] != 'flat' and fit.get('fit_m', 9) < .35)
        differs = abs(top - p.top) > max(2., .1 * max(top, p.top))
        if reliable and top > p.base + 1 and ((mode == 'prefer' and differs) or (mode in ('prefer', 'fill') and not mapped)):
            src['top'] = f"USGS 3DEP lidar: 95th percentile of the part's roof ({src.get('top')} gave {p.top:.1f} m)"
            p.top = top
            row['top_changed'] = True
        if fit is not None:
            xs, ys, z = cx[own][good], cy[own][good], zs[good]
            row['lidar_roof'] = {k_: fit[k_] for k_ in ('shape', 'pitch_deg', 'eave_m', 'ridge_m', 'fit_m', 'ridge_axis_deg') if k_ in fit}
            circular = 4 * math.pi * outer.area / outer.length ** 2 >= .8
            mapped_shape = 'OSM roof:shape' in str(src.get('roof_shape'))
            may = mode == 'prefer' and (not mapped_shape or p.shape == 'flat') or (mode == 'fill' and not mapped_shape)
            dome = _dome_profile(xs, ys, z, outer, float(np.percentile(z, 5))) if circular else None
            if dome and p.shape == 'dome' and mapped_shape and mode == 'prefer' and abs(dome[0] - p.roof_height) > max(1., .2 * dome[0]):
                # A mapped dome keeps its shape; its rise and profile are measured.
                src['roof_height'] = f"USGS 3DEP lidar: crown minus rim ({src.get('roof_height')} gave {p.roof_height:.1f} m)"
                p.roof_height = min(dome[0], p.top - p.base - .5)
                p.profile = dome[1]
                src['roof_shape'] = 'OSM roof:shape dome, USGS 3DEP lidar profile'
                row['roof_changed'] = 'dome profile'
            elif dome and may and dome[0] >= 1.5:
                p.shape = 'dome'
                p.profile = dome[1]
                p.roof_height = min(dome[0], p.top - p.base - .5)
                src['roof_shape'] = f"USGS 3DEP lidar: measured dome profile ({src.get('roof_shape')})"
                src['roof_height'] = 'USGS 3DEP lidar: crown minus rim'
                row['roof_changed'] = 'dome'
            elif may and fit['shape'] in S3DB and fit['shape'] != 'flat' and fit.get('fit_m', 9) < .35:
                rh = float(fit['ridge_m'] - fit['eave_m'])
                if 1. <= rh < p.top - p.base:
                    p.shape = S3DB[fit['shape']]
                    p.roof_height = rh
                    if fit['shape'] in ('gable', 'gambrel'):
                        # S3DB orientation: along the longer side unless the measured ridge runs across it.
                        rect = np.asarray(outer.minimum_rotated_rectangle.exterior.coords)
                        e0 = rect[1] - rect[0]; e1 = rect[2] - rect[1]
                        long = e0 if np.linalg.norm(e0) >= np.linalg.norm(e1) else e1
                        axis = np.array([math.cos(math.radians(fit['ridge_axis_deg'])), math.sin(math.radians(fit['ridge_axis_deg']))])
                        p.tags = {**p.tags, 'roof:orientation': 'along' if abs(axis @ long) / np.linalg.norm(long) >= .7 else 'across'}
                    if fit['shape'] == 'shed' and fit.get('downhill_deg') is not None:
                        p.tags = {**p.tags, 'roof:direction': str(round((90 - fit['downhill_deg']) % 360))}
                    src['roof_shape'] = f"USGS 3DEP lidar: {fit['shape']} fitted within {fit['fit_m']} m ({src.get('roof_shape')})"
                    src['roof_height'] = 'USGS 3DEP lidar: ridge minus eave'
                    row['roof_changed'] = p.shape
            elif may and fit['shape'] == 'flat' and p.shape != 'flat' and not mapped_shape:
                p.shape = 'flat'
                p.roof_height = 0.
                src['roof_shape'] = f"USGS 3DEP lidar: flat within {fit.get('fit_m')} m ({src.get('roof_shape')})"
                row['roof_changed'] = 'flat'
        report.append(row)
    return {'ground_m': round(ground, 2), 'parts': report}


def levels(parts, outline, G, part_class, mode='prefer'):
    """A single mapped outline (no building:part) with two or more measured levels: one part per level, each standing
    on the ground with its measured top (S3DB parts may overlap; geometry.py hides what is inside a taller part)."""
    if mode != 'prefer' or len(parts) != 1 or parts[0].role != 'building':
        return parts
    p = parts[0]
    cx, cy = _centres(G)
    inside = shapely.contains_xy(p.geometry.buffer(-.4), cx, cy)
    if inside.sum() < 40:
        return parts
    ground = float(np.min(G['dtm'][shapely.contains_xy(outline, cx, cy)]))
    heights = np.where(np.isfinite(G['hard']), G['hard'], G['dsm'])
    steps = lidar_kit.tiers(heights, inside, G['origin'], G['res'], p.geometry, ground, min_area=12.)
    if len(steps) < 2:
        return parts
    out = []
    p.top = steps[0]['top_m'] - ground
    p.shape, p.roof_height = 'flat', 0.
    p.sources['top'] = f"USGS 3DEP lidar: lowest measured level ({p.sources.get('top')})"
    p.sources['roof_shape'] = 'USGS 3DEP lidar levels: flat on every level'
    out.append(p)
    for k, s in enumerate(steps[1:], 1):
        for j, ring in enumerate(s['rings']):
            g = orient(Polygon(ring).buffer(0), 1)
            if g.is_empty or g.area < 12:
                continue
            q = part_class(f'{p.key}#level{k}.{j}', g, {k_: v for k_, v in p.tags.items() if k_ not in ('height', 'roof:shape', 'roof:height')}, 'level')
            q.base, q.top, q.shape, q.roof_height, q.levels = 0., s['top_m'] - ground, 'flat', 0., None
            q.facade, q.storey, q.wall, q.roof = p.facade, p.storey, p.wall, p.roof
            q.sources = {'base': 'ground (a measured level of the outline)', 'top': 'USGS 3DEP lidar: measured level',
                         'roof_shape': 'USGS 3DEP lidar levels: flat', 'roof_height': 'flat', 'facade': p.sources.get('facade')}
            out.append(q)
    return out


def score(run, G, outline, ground):
    """How far the finished model's top surface is from the survey: per cell inside the outline, the highest model
    triangle above it against the measured single-return surface. Uses the far mesh (lod 3)."""
    tris = []

    class Collect:
        def faces(self, v, f, mat='stone'):
            v = np.asarray(v, float)
            for a, b, c in f:
                tris.append(v[[a, b, c]])

        def quad(self, p, mat='stone'):
            self.faces(p, [[0, 1, 2], [0, 2, 3]], mat)

        def surface(self, g, z, mat='concrete', step=None):
            from mesh import tris as tri2
            for t in tri2(g):
                self.faces([(x, y, z(x, y) if callable(z) else z) for x, y in t], [[0, 1, 2]], mat)

        def shell(self, g, z0, z1, mat='stone'):
            pass

        def __getattr__(self, name):
            return lambda *a, **k: None

    collect = Collect()
    try:
        run(collect, 3, 'visual')
    except Exception as e:  # a scorer must never break a build
        return {'error': str(e)}
    cx, cy = _centres(G)
    inside = shapely.contains_xy(outline.buffer(-.4), cx, cy) & np.isfinite(G['hard']) & (np.nan_to_num(G.get('veg', np.zeros_like(G['hard'])), nan=0.) < .3)
    if not inside.any() or not tris:
        return {'cells': 0}
    px = cx[inside]; py = cy[inside]
    model = np.full(px.shape, -np.inf)
    T = np.asarray(tris)
    for t in T:
        (x1, y1, z1), (x2, y2, z2), (x3, y3, z3) = t
        det = (y2 - y3) * (x1 - x3) + (x3 - x2) * (y1 - y3)
        if abs(det) < 1e-9:
            continue
        lo_x, hi_x = min(x1, x2, x3), max(x1, x2, x3); lo_y, hi_y = min(y1, y2, y3), max(y1, y2, y3)
        sel = (px >= lo_x) & (px <= hi_x) & (py >= lo_y) & (py <= hi_y)
        if not sel.any():
            continue
        a = ((y2 - y3) * (px[sel] - x3) + (x3 - x2) * (py[sel] - y3)) / det
        b = ((y3 - y1) * (px[sel] - x3) + (x1 - x3) * (py[sel] - y3)) / det
        c = 1 - a - b
        ok = (a >= -1e-6) & (b >= -1e-6) & (c >= -1e-6)
        z = a * z1 + b * z2 + c * z3
        idx = np.nonzero(sel)[0][ok]
        model[idx] = np.maximum(model[idx], z[ok])
    measured = G['hard'][inside] - ground
    have = np.isfinite(model)
    d = model[have] - measured[have]
    if not len(d):
        return {'cells': 0}
    return {'cells': int(have.sum()), 'rms_m': round(float(np.sqrt(np.mean(d ** 2))), 2), 'median_m': round(float(np.median(d)), 2),
            'abs_p90_m': round(float(np.percentile(np.abs(d), 90)), 2), 'covered_share': round(float(have.mean()), 3)}

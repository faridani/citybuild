"""Lidar roofs, tiers, trees and unmapped structures of a tile from the USGS 3DEP point cloud.

python -B citybuild/engine/citynext/f6_lidar.py --tile em002_nm002 [--root <workspace>/city] [--cache <workspace>/downloads/lidar]
       [--depth 8] [--out <json>] [--write-roofs]

Fetches the public-domain USGS 3DEP point cloud named in the config (sources.lidar.ept, Entwine Point Tiles) for the
tile, down to octree depth --depth (8 gives about 4 points per square metre), and caches the raw nodes and 1 m grids
(lidar_kit.grids: surface, bare earth, single-return surface, foliage share) under --cache. For every building
footprint of the tile (every generated building, when the tile has been generated) it measures, inside the footprint
shrunk by 0.6 m:
  lidar_top_m     95th percentile of surface cells (eave/ridge top, chimneys excluded)
  lidar_eave_m    25th percentile of surface cells
  model_top_m     the generated building's top (ridge of a pitched roof, else base_m + height_m), when there is one
and fits a roof model (lidar_kit.fit_roof: flat, shed, gable, gambrel, hip, pyramid, mansard, or the measured surface
when none fits); large footprints also get their levels (tiers). Across the tile it finds tree crowns and raised,
level structures that no footprint covers. Writes a JSON report; with --write-roofs also
<workspace>/city/Data/Lidar/<tile>.json.gz, which the generator reads. Points are kept in the city's local ENU metres
(world.py) with z = elevation - datum.
"""
import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

sys.dont_write_bytecode = True
from common import ROOT, NEXT, DATA, LIDAR_CACHE, CONFIG, TILE, tile_ij, read_json, write_json, LAT, LON, EAST, NORTH, DATUM
import lidar_kit

# One Entwine Point Tiles collection, or a list (a city covered by several surveys); see lidar_kit.collections.
BASE = CONFIG.get('sources', {}).get('lidar', {}).get('ept')
UA = 'research-client/1.0 (public-domain elevation; cached single-client requests)'
METHOD = ('USGS 3DEP 1 m grids (lidar_kit.grids); per footprint shrunk 0.6 m the single-return roof cells fitted with '
          'flat, shed, gable (36 axes), gambrel, hip/pyramid (hull walls), mansard models by trimmed residual, levels of '
          'stepped roofs from the height histogram, the measured surface where no model fits; tree crowns from the canopy '
          'height model; raised level areas outside footprints (f6_lidar.py, lidar_kit.py)')


def cloud(cache):
    return lidar_kit.Cloud(BASE, cache, LAT, LON, EAST, NORTH, DATUM, UA)


def tile_grids(tile, box, cache, depth):
    """dsm, dtm, hard, veg and the node receipts of a tile, cached as grid3-<tile>-d<depth>.npz."""
    path = cache / f'grid3-{tile}-d{depth}.npz'
    if path.exists():
        g = np.load(path)
        return {k: g[k] for k in ('dsm', 'dtm', 'hard', 'veg')}, json.loads(str(g['receipts']))
    pts, receipts = cloud(cache).points(box, depth)
    grids = lidar_kit.grids(pts, box, 1.0, ('dsm', 'dtm', 'hard', 'veg'))
    np.savez_compressed(path, **grids, receipts=json.dumps(receipts), box=np.array(box), points=len(pts['x']))
    return grids, receipts


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--tile', required=True)
    ap.add_argument('--root', default=str(NEXT))
    ap.add_argument('--cache', default=str(LIDAR_CACHE))
    ap.add_argument('--depth', type=int, default=8)
    ap.add_argument('--out')
    ap.add_argument('--write-roofs', action='store_true', help='write <city>/Data/Lidar/<tile>.json.gz for the generator')
    a = ap.parse_args()
    if not BASE:
        raise SystemExit('No lidar source in the city config (sources.lidar.ept).')
    import shapely
    from shapely.geometry import shape, box as sbox
    t0 = time.time()
    root = (ROOT / a.root).resolve()
    cache = Path(a.cache).resolve()
    folder = root / a.tile
    i, j = tile_ij(a.tile)
    ox, oy = i * TILE, j * TILE
    bx = (ox - 20, oy - 20, ox + TILE + 20, oy + TILE + 20)
    G, receipts = tile_grids(a.tile, bx, cache, a.depth)
    dsm, dtm, hard, veg = G['dsm'], G['dtm'], G['hard'], G['veg']
    layers = read_json(DATA / 'Tiles' / (a.tile + '.json.gz'))['layers']
    src = {f['id']: f for f in layers.get('buildings', [])}
    rows = []
    # Every source footprint of the tile is measured. With a generated package its heights are compared too; without
    # one (citybuild's order: roofs before the first generation), or for a footprint the package does not hold yet
    # (the tile prepared again after it was generated, e.g. with new land), the model columns stay empty.
    package = {r['id']: r for r in read_json(folder / 'architecture.json.gz') if 'base_m' in r} if (folder / 'architecture.json.gz').exists() else {}
    arch = {ident: package.get(ident, {'archetype': None}) for ident in src}
    yy, xx = np.mgrid[0:dsm.shape[0], 0:dsm.shape[1]]
    cx = xx + bx[0] + .5
    cy = yy + bx[1] + .5
    tile_box = sbox(ox, oy, ox + TILE, oy + TILE)
    for ident, r in arch.items():
        f = src.get(ident)
        if not f:
            continue
        g = shapely.make_valid(shape(f['geometry']))
        inner = g.buffer(-.6)
        if inner.is_empty or not tile_box.contains(g.representative_point()):
            continue
        b = inner.bounds
        i0 = max(0, int(b[1] - bx[1])); i1 = min(dsm.shape[0], int(b[3] - bx[1]) + 1)
        j0 = max(0, int(b[0] - bx[0])); j1 = min(dsm.shape[1], int(b[2] - bx[0]) + 1)
        if i1 <= i0 or j1 <= j0:
            continue
        sx = cx[i0:i1, j0:j1].ravel(); sy = cy[i0:i1, j0:j1].ravel()
        inside = shapely.contains_xy(inner, sx, sy)
        if inside.sum() < 6:
            continue
        z = dsm[i0:i1, j0:j1].ravel()[inside]
        zh = hard[i0:i1, j0:j1].ravel()[inside]
        ground = float(np.median(dtm[i0:i1, j0:j1].ravel()[inside]))
        top = float(np.percentile(z, 95)); eave = float(np.percentile(z, 25))
        good = np.isfinite(zh) & (zh > ground + 2.0)
        poly = max(getattr(inner, 'geoms', [inner]), key=lambda q: q.area)
        outline = max([q for q in getattr(g, 'geoms', [g]) if q.geom_type == 'Polygon'], key=lambda q: q.area)
        model_top = None
        if 'base_m' in r:
            model_top = r['ridge_m'] if r.get('ridge_m') is not None else max([t['top_m'] for t in r.get('tiers', [])] + [r['base_m'] + r['height_m']])
        row = {'id': ident, 'archetype': r['archetype'], 'cells': int(inside.sum()), 'source_height_m': f['properties']['height_m'],
               'height_source': f['properties'].get('height_source'), 'model_base_m': round(r['base_m'], 2) if 'base_m' in r else None,
               'model_top_m': round(model_top, 2) if model_top is not None else None, 'model_roof': r.get('roof_form'),
               'lidar_ground_m': round(ground, 2), 'lidar_top_m': round(top, 2), 'lidar_eave_m': round(eave, 2),
               'top_error_m': round(model_top - top, 2) if model_top is not None else None,
               'hard_cells': int(good.sum()), 'hard_fraction': round(float(good.sum()) / float(inside.sum()), 3),
               'roof_m': round(float(np.median(zh[good])), 2) if good.sum() else None}
        if good.sum() < 8:
            row['shape'] = 'unknown'
            rows.append(row)
            continue
        fit = lidar_kit.fit_roof(np.column_stack([sx[inside][good], sy[inside][good], zh[good]]), poly, outline)
        row.update(fit)
        win_heights = np.where(np.isfinite(hard[i0:i1, j0:j1]), hard[i0:i1, j0:j1], dsm[i0:i1, j0:j1])
        win_mask = inside.reshape(i1 - i0, j1 - j0)
        origin = (bx[0] + j0, bx[1] + i0)
        if g.area >= 120 and fit['shape'] in ('flat', 'shed'):
            levels = lidar_kit.tiers(win_heights, win_mask, origin, 1.0, g, ground)
            if levels:
                row['tiers'] = levels
        if 'tiers' not in row and fit['shape'] == 'flat' and g.area <= 2500:
            plane = np.column_stack([sx[inside][good] - fit['centroid_enu_m'][0], sy[inside][good] - fit['centroid_enu_m'][1], np.ones(int(good.sum()))])
            coef = np.linalg.lstsq(plane, zh[good], rcond=None)[0]
            share = float((np.abs(zh[good] - plane @ coef) > .5).mean())
            surface = lidar_kit.complex_surface(win_heights, win_mask, origin, 1.0, fit['flat_residual_m'], share)
            if surface and float(np.percentile(zh[good], 95) - np.percentile(zh[good], 10)) > 1.5:
                row['shape'] = 'complex'
                row['surface'] = surface
                row['eave_m'] = round(float(np.percentile(zh[good], 10)), 2)
                row['ridge_m'] = round(float(np.percentile(zh[good], 95)), 2)
        rows.append(row)
    # Tree crowns and unmapped raised structures over the whole tile.
    footprints = [shapely.make_valid(shape(f['geometry'])) for f in src.values()]
    origin = (bx[0], bx[1])
    covered = lidar_kit.rasterize(footprints, origin, dsm.shape, 1.0, grow=1.5)
    crowns = [t for t in lidar_kit.trees(dsm, dtm, veg, hard, origin, 1.0, covered) if ox <= t[0] < ox + TILE and oy <= t[1] < oy + TILE]
    bridges = [shape(f['geometry']).buffer(float(f['properties'].get('width_m') or 8) / 2 + 2) for f in layers.get('roads', [])
               if str(f['properties'].get('tags', {}).get('bridge', 'no')) not in ('no', '') or f['properties'].get('tags', {}).get('layer', '0') not in ('0', '-1', '-2')]
    occupied = covered | lidar_kit.rasterize(bridges, origin, dsm.shape, 1.0)
    found = []
    for s in lidar_kit.structures(dsm, dtm, hard, veg, origin, 1.0, occupied):
        c = np.mean(np.asarray(s['ring']), axis=0)
        if ox <= c[0] < ox + TILE and oy <= c[1] < oy + TILE:
            found.append(s)
    err = np.array([r['top_error_m'] for r in rows if r.get('top_error_m') is not None])
    shapes = {}
    for r in rows:
        shapes[r['shape']] = shapes.get(r['shape'], 0) + 1
    summary = {'tile': a.tile, 'buildings_compared': len(rows),
               'top_error_median_m': round(float(np.median(err)), 2) if len(err) else None,
               'top_error_abs_p90_m': round(float(np.percentile(np.abs(err), 90)), 2) if len(err) else None,
               'over_2m_low': int((err < -2).sum()), 'over_2m_high': int((err > 2).sum()),
               'lidar_gable': shapes.get('gable', 0), 'lidar_flat': shapes.get('flat', 0), 'lidar_unknown': shapes.get('unknown', 0),
               'roof_shapes': dict(sorted(shapes.items())), 'tiered': sum(1 for r in rows if r.get('tiers')),
               'trees': len(crowns), 'unmapped_structures': len(found), 'unmapped_structure_m2': round(sum(s['area_m2'] for s in found), 1),
               'not_seen': sum(1 for r in rows if r['lidar_top_m'] < r['lidar_ground_m'] + 1.5),
               'source': 'USGS 3DEP lidar point cloud (public domain), ' + ', '.join(lidar_kit.collections(BASE)), 'depth': a.depth, 'nodes': len(receipts),
               'seconds': round(time.time() - t0, 1)}
    if a.write_roofs:
        # Per-building roof evidence the generator reads (a2_architecture.lidar_roofs). Height fields are absolute local
        # metres; axis is the ENU bearing of the ridge (degrees from east toward north).
        keep = ['shape', 'eave_m', 'ridge_m', 'ridge_axis_deg', 'ridge_offset_m', 'centroid_enu_m', 'pitch_deg', 'pitch2_deg', 'break_m',
                'cap_m', 'hull', 'plane', 'downhill_deg', 'surface', 'tiers', 'fit_m', 'residuals_m', 'gable_residual_m', 'flat_residual_m',
                'lidar_top_m', 'lidar_ground_m', 'hard_cells', 'hard_fraction', 'roof_m']
        doc = {'schema': 'citybuild-lidar-roofs/2', 'tile': a.tile, 'source': summary['source'], 'method': METHOD, 'octree_depth': a.depth,
               'buildings': {r['id']: {k: r[k] for k in keep if k in r and r[k] is not None} for r in rows if r['shape'] != 'unknown'},
               'trees': crowns, 'tree_fields': ['east_m', 'north_m', 'height_m', 'crown_radius_m', 'ground_m'],
               'structures': found, 'summary': {k: v for k, v in summary.items() if k != 'seconds'}}
        write_json(NEXT / 'Data/Lidar' / (a.tile + '.json.gz'), doc)
        print('ROOFS', a.tile, len(doc['buildings']), 'trees', len(crowns), 'structures', len(found), flush=True)
    out = Path(a.out) if a.out else cache / f'compare-{a.tile}.json'
    out.parent.mkdir(parents=True, exist_ok=True)
    light = [{k: v for k, v in r.items() if k not in ('surface',)} for r in rows]
    out.write_text(json.dumps({'summary': summary, 'buildings': light, 'structures': found}, indent=1))
    print(json.dumps(summary), flush=True)


if __name__ == '__main__':
    main()

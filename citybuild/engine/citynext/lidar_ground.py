"""Bare earth from the lidar survey merged into the elevation grid (data/elevation-cm.npy).

python -B citybuild/engine/citynext/lidar_ground.py [--max-step 1.5]

For every tile with cached lidar grids (f6_lidar.py, grid3-<tile>-d<depth>.npz in downloads/lidar), each 2 m sample of
the elevation grid inside the tile is replaced by the survey's ground median where the ground is open there (the
surface stands within 0.3 m of the ground: streets, yards, parks; never under buildings or trees) and the survey has
returns (lidar_kit.seen; the filled grids hold a neighbour's value elsewhere), the sample lies on land
at least 2 m inside the coastline (data/coverage.geojson: over water the survey's ground is only filled in from the shore)
and the two agree within --max-step metres. Elsewhere the elevation service's grid stays. The first run keeps the original
grid as data/elevation-cm.service.npy and every run starts from it, so running again is safe (`prepare` writes a new
service grid and drops the copy); the grid is replaced atomically, so a generator reading the old one keeps it. Ground
more than 327.67 m from the datum moves an int16 grid to int32."""
import argparse
import glob
import os
import sys
import time
from pathlib import Path

import numpy as np

sys.dont_write_bytecode = True
from common import DATA, BOUNDS, TILE, LIDAR_CACHE, tile_ij, read_json, write_json
import lidar_kit


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--max-step', type=float, default=1.5)
    a = ap.parse_args()
    t0 = time.time()
    path = DATA / 'elevation-cm.npy'
    keep = DATA / 'elevation-cm.service.npy'
    if not keep.exists():
        keep.write_bytes(path.read_bytes())
    grid = np.load(keep).copy()
    x0, y0, x1, y1 = BOUNDS
    import shapely
    from shapely.geometry import shape
    land = shapely.make_valid(shape(read_json(DATA / 'coverage.geojson')['features'][0]['geometry'])).buffer(-2.)
    shapely.prepare(land)
    replaced = 0; tiles = 0; differences = []
    for g in sorted(glob.glob(str(LIDAR_CACHE / 'grid3-*-d*.npz'))):
        name = Path(g).name.split('-')[1]
        try:
            i, j = tile_ij(name)
        except Exception:
            continue
        with np.load(g) as d:
            dsm, dtm, bx = d['dsm'], d['dtm'], d['box']
            # Only where the survey has returns: elsewhere the filled grids hold a neighbour's value (lidar_kit.seen).
            seen = lidar_kit.seen(d['hard'], d['veg']) if 'hard' in d.files and 'veg' in d.files else np.ones(dtm.shape, bool)
        ox, oy = i * TILE, j * TILE
        ii = np.arange(max(0, (ox - x0) // 2), min(grid.shape[1], (ox + TILE - x0) // 2 + 1))
        jj = np.arange(max(0, (oy - y0) // 2), min(grid.shape[0], (oy + TILE - y0) // 2 + 1))
        if not len(ii) or not len(jj):
            continue
        X, Y = np.meshgrid(x0 + 2 * ii, y0 + 2 * jj)
        # Bilinear on the 1 m cell centres.
        u = X - bx[0] - .5; v = Y - bx[1] - .5
        c0 = np.clip(np.floor(u).astype(int), 0, dtm.shape[1] - 2); r0 = np.clip(np.floor(v).astype(int), 0, dtm.shape[0] - 2)
        fu = np.clip(u - c0, 0, 1); fv = np.clip(v - r0, 0, 1)
        z = (dtm[r0, c0] * (1 - fu) * (1 - fv) + dtm[r0, c0 + 1] * fu * (1 - fv) + dtm[r0 + 1, c0 + 1] * fu * fv + dtm[r0 + 1, c0] * (1 - fu) * fv)
        openness = np.max([dsm[r0 + a_, c0 + b_] - dtm[r0 + a_, c0 + b_] for a_ in (0, 1) for b_ in (0, 1)], axis=0)
        old = grid[np.ix_(jj, ii)].astype(float) / 100
        ok = (openness < .3) & seen[r0, c0] & seen[r0 + 1, c0 + 1] & (old > -327) & (np.abs(z - old) < a.max_step) & shapely.contains_xy(land, X, Y)
        new = np.where(ok, np.rint(z * 100), grid[np.ix_(jj, ii)])
        if grid.dtype == np.int16 and (new.max() > 32767 or new.min() < -32767):
            # Ground more than 327.67 m from the datum does not fit int16 (cast, it would wrap to a pit 650 m deep):
            # the grid becomes int32, as reduce.py stores a grid with such ground.
            grid = grid.astype('<i4')
        if ok.any():
            differences.append(np.abs(z - old)[ok])
        grid[np.ix_(jj, ii)] = new.astype(grid.dtype)
        replaced += int(ok.sum()); tiles += 1
    tmp = path.with_name('elevation-cm.tmp.npy')
    np.save(tmp, grid, allow_pickle=False)
    os.replace(tmp, path)
    meta = read_json(DATA / 'elevation.json')
    meta['dtype'] = 'little-endian ' + str(grid.dtype)
    diff = np.concatenate(differences) if differences else np.zeros(1)
    meta['lidar_ground'] = {'tiles': tiles, 'samples_replaced': replaced, 'median_change_m': round(float(np.median(diff)), 3),
                            'p95_change_m': round(float(np.percentile(diff, 95)), 3), 'rule': f'open ground (surface within 0.3 m of ground) on land 2 m inside the coastline, within {a.max_step} m of the service grid',
                            'service_grid': 'data/elevation-cm.service.npy'}
    write_json(DATA / 'elevation.json', meta, True)
    print('LIDAR GROUND', tiles, 'tiles', replaced, 'samples', meta['lidar_ground'], f'{time.time() - t0:.0f} s', flush=True)


if __name__ == '__main__':
    main()

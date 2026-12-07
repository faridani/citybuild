"""Roof colours of a tile's buildings from public-domain aerial orthoimagery (aerial_kit.py).

python -B citybuild/engine/citynext/aerial.py --tile em002_np003 [--res 0.5]

Fetches the orthoimage over the tile (sources.aerial.service in the city config; cached with receipts in
downloads/aerial) and writes <city>/Data/Aerial/<tile>.json.gz: per building the median colour of its sunlit,
non-foliage roof pixels (footprint shrunk 1 m) and the nearest of aerial_kit.SWATCHES, which the generator uses as the
roof material. Only colours leave the image; no pixel goes into a mesh or texture."""
import argparse
import sys
import time

sys.dont_write_bytecode = True
from common import DATA, NEXT, CONFIG, TILE, tile_ij, read_json, write_json, LAT, LON, EAST, NORTH
from world import _role
import aerial_kit

SOURCE = CONFIG.get('sources', {}).get('aerial', {})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--tile', required=True)
    ap.add_argument('--res', type=float, default=float(SOURCE.get('res_m', .5)))
    a = ap.parse_args()
    if not SOURCE.get('service'):
        raise SystemExit('No aerial source in the city config (sources.aerial.service).')
    import shapely
    from shapely.geometry import shape, box as sbox
    t0 = time.time()
    i, j = tile_ij(a.tile)
    ox, oy = i * TILE, j * TILE
    bx = (ox - 20, oy - 20, ox + TILE + 20, oy + TILE + 20)
    imagery = aerial_kit.Imagery(SOURCE['service'], _role('downloads/aerial'), LAT, LON, EAST, NORTH)
    im, bx = imagery.image(bx, a.res, f'{a.tile}-r{a.res:g}')
    tile_box = sbox(ox, oy, ox + TILE, oy + TILE)
    out = {}
    for f in read_json(DATA / 'Tiles' / (a.tile + '.json.gz'))['layers'].get('buildings', []):
        g = shapely.make_valid(shape(f['geometry']))
        if g.is_empty or not tile_box.contains(g.representative_point()):
            continue
        got = aerial_kit.Imagery.roof_colour(im, bx, g)
        if got:
            rgb, n = got
            out[f['id']] = {'rgb': rgb, 'swatch': aerial_kit.swatch(rgb), 'pixels': n}
    doc = {'schema': 'citybuild-aerial-roofs/1', 'tile': a.tile, 'source': SOURCE['service'], 'licence': SOURCE.get('licence', 'Public domain'),
           'method': 'median sRGB of roof pixels with value > 55 and not green-dominant, footprint shrunk 1 m; nearest swatch in CIE Lab (aerial_kit.py)',
           'res_m': a.res, 'swatches': [{'name': n, 'srgb': c} for n, c in aerial_kit.SWATCHES], 'buildings': out}
    write_json(NEXT / 'Data/Aerial' / (a.tile + '.json.gz'), doc)
    print('AERIAL', a.tile, len(out), 'roofs', f'{time.time() - t0:.1f} s', flush=True)


if __name__ == '__main__':
    main()

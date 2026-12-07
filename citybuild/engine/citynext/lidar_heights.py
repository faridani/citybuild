"""Building heights measured by the lidar survey, written into the prepared tiles (cities without a height survey).

python -B citybuild/engine/citynext/lidar_heights.py

For every building that f6_lidar.py measured (<city>/Data/Lidar/<tile>.json.gz, written by `citybuild lidar`), its height
above the ground under it: the median of its single-return roof cells when they cover at least 40% of the footprint
(for a pitched roof the median sits between eave and ridge), else the 95th percentile of its surface less 1 m. That
replaces the prepared height (an OpenStreetMap height or levels, an Overture height, or the 2-storey default) unless the
prepared one is OpenStreetMap's own height tag and agrees within 25%, or comes from a city's own survey (DataSF). Every
tile that holds the building (its home tile and its neighbours' 100 m halos) gets the same value. The style plan is
then made again, since a building's style depends on its height."""
import sys
import time

sys.dont_write_bytecode = True
from common import DATA, NEXT, read_json, write_json


def measured():
    out = {}
    for path in sorted((NEXT / 'Data/Lidar').glob('*.json.gz')):
        for ident, r in read_json(path).get('buildings', {}).items():
            ground = r.get('lidar_ground_m')
            if ground is None:
                continue
            if r.get('roof_m') is not None and r.get('hard_fraction', 0) >= .4:
                h, how = r['roof_m'] - ground, 'USGS 3DEP lidar: median of single-return roof cells'
            elif r.get('lidar_top_m') is not None:
                h, how = r['lidar_top_m'] - ground - 1., 'USGS 3DEP lidar: 95th percentile of the surface less 1 m'
            else:
                continue
            if 2. <= h <= 450.:
                out[ident] = (round(h, 2), how)
    return out


def main():
    t0 = time.time()
    heights = measured()
    changed = kept = 0
    for t in read_json(DATA / 'index.json')['tiles']:
        path = DATA / 'Tiles' / (t['id'] + '.json.gz')
        doc = read_json(path)
        n = 0
        for f in doc['layers'].get('buildings', []):
            m = heights.get(f['id'])
            if not m:
                continue
            p = f['properties']
            h, how = m
            source = str(p.get('height_source', ''))
            if source.startswith('DataSF') or (source == 'OSM height' and abs(p['height_m'] - h) <= .25 * max(h, p['height_m'])):
                kept += 1
                continue
            if p.get('height_m') != h:
                p['height_m'] = h
                p['height_source'] = how
                n += 1
        if n:
            write_json(path, doc)
            changed += n
    print('LIDAR HEIGHTS', len(heights), 'buildings measured,', changed, 'tile copies changed,', kept, 'kept', f'{time.time() - t0:.0f} s', flush=True)
    from a2_architecture import style_plan
    style_plan()


if __name__ == '__main__':
    main()

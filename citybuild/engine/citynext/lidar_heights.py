"""Building heights measured by the lidar survey, written into the prepared tiles (cities without a height survey).

python -B citybuild/engine/citynext/lidar_heights.py

For every building that f6_lidar.py measured (<city>/Data/Lidar/<tile>.json.gz, written by `citybuild lidar`), its height
above the ground under it, by the first rule that applies:
  roof          single-return roof cells cover at least 40% of the footprint: their median (for a pitched roof it sits
                between eave and ridge)
  between trees most of the footprint lies under foliage (first returns that had more echoes): the median of its roof
                cells when at least 3 are seen between the leaves; with fewer, the prepared height (a footprint under
                60 m2 with a 2-storey default counts as one storey, 3.6 m) but no taller than the canopy less 1 m
  surface       anything else standing at least 1.5 m: the 95th percentile of its surface (over the cells clear of
                foliage, when they are a quarter of it) less 1 m, at least 2.5 m (small and low buildings with too
                few roof cells for a roof model: garages, sheds, cottages)
A footprint whose surface stands less than 1.5 m above the ground keeps its prepared height (the survey sees nothing
there: built since, or gone). A measurement replaces the prepared height (an OpenStreetMap height or levels, an Overture
height, or the 2-storey default) unless the prepared one is OpenStreetMap's own height tag and agrees within 25%, or
comes from a city's own survey (DataSF). The prepared height stays beside it (prepared_height_m), so running again
starts from it. Every tile that holds the building (its home tile and its neighbours' 100 m halos) gets the same value.
The style plan is then made again, since a building's style depends on its height."""
import sys
import time

sys.dont_write_bytecode = True
from common import DATA, NEXT, read_json, write_json

ROOF = 'USGS 3DEP lidar: median of single-return roof cells'
BETWEEN = 'USGS 3DEP lidar: median of single-return roof cells between trees'
CANOPY = 'USGS 3DEP lidar: under trees, no taller than the canopy less 1 m'
SURFACE = 'USGS 3DEP lidar: 95th percentile of the surface less 1 m'
DEFAULTS = ('inferred storeys/default', 'default for an unmapped footprint')


def measured():
    out = {}
    for path in sorted((NEXT / 'Data/Lidar').glob('*.json.gz')):
        out.update(read_json(path).get('buildings', {}))
    return out


def height(r, prepared, source, area):
    """(height, how) from one footprint's measurements (f6_lidar.py), or None when they say nothing about it."""
    ground, top = r.get('lidar_ground_m'), r.get('lidar_top_m')
    if ground is None or top is None:
        return None
    roof = r.get('roof_m')
    if roof is not None and r.get('hard_fraction', 0) >= .4:
        h, how = roof - ground, ROOF
    elif r.get('foliage', 0) >= .5 and top - ground >= 1.5:
        # The surface is the canopy: the few returns that reach the roof between the leaves, or else the canopy as a
        # ceiling over the prepared height.
        if roof is not None and r.get('hard_cells', 0) >= 3:
            h, how = roof - ground, BETWEEN
        else:
            h, how = min(3.6 if source in DEFAULTS and (area or 0) < 60 else prepared, max(2.5, top - ground - 1.)), CANOPY
    elif top - ground >= 1.5:
        clear = r.get('roof_top_m')
        h, how = max(2.5, (top if clear is None else clear) - ground - 1.), SURFACE
    else:
        return None
    return (round(h, 2), how) if 2. <= h <= 450. else None


def main():
    t0 = time.time()
    evidence = measured()
    changed = kept = stale = 0
    for t in read_json(DATA / 'index.json')['tiles']:
        path = DATA / 'Tiles' / (t['id'] + '.json.gz')
        doc = read_json(path)
        n = 0
        for f in doc['layers'].get('buildings', []):
            p = f['properties']
            r = evidence.get(f['id'])
            if r is None and 'prepared_height_m' not in p:
                continue
            prepared = p.get('prepared_height_m', p['height_m'])
            source = str(p.get('prepared_height_source', p.get('height_source', '')))
            if 'prepared_height_m' not in p and source.startswith('USGS 3DEP lidar'):
                # Measured by a version that did not keep the prepared height: it starts from that measurement.
                stale += 1
            target = height(r, prepared, source, p.get('footprint_area_m2')) if r else None
            if target and (source.startswith('DataSF') or (source == 'OSM height' and abs(prepared - target[0]) <= .25 * max(target[0], prepared))):
                kept += 1
                target = None
            before = [p.get(k) for k in ('height_m', 'height_source', 'prepared_height_m', 'prepared_height_source')]
            if target is None or target == (prepared, source):
                p['height_m'], p['height_source'] = prepared, source
                p.pop('prepared_height_m', None)
                p.pop('prepared_height_source', None)
            else:
                p['height_m'], p['height_source'] = target
                p['prepared_height_m'], p['prepared_height_source'] = prepared, source
            if [p.get(k) for k in ('height_m', 'height_source', 'prepared_height_m', 'prepared_height_source')] != before:
                n += 1
        if n:
            write_json(path, doc)
            changed += n
    print('LIDAR HEIGHTS', len(evidence), 'buildings measured,', changed, 'tile copies changed,', kept, 'kept', f'{time.time() - t0:.0f} s', flush=True)
    if stale:
        print(f'LIDAR HEIGHTS: {stale} tile copies were measured before prepared heights were kept; for heights from these '
              'rules alone, run `citybuild prepare --only vectors` and then `citybuild lidar --force`.', flush=True)
    from a2_architecture import style_plan
    style_plan()


if __name__ == '__main__':
    main()

"""Overture Maps for the workspace: place categories (shop fronts and signs) and the building footprints that other
open datasets add to OpenStreetMap (Microsoft ML Buildings, Esri Community Maps, ...).

python -B citybuild/engine/citynext/overture.py [--release 2026-11-18.0]

Reads Overture's GeoParquet on its public bucket with DuckDB (pip install duckdb; no account) and keeps only:
  places     id, basic category, operating status, confidence, position   (never names, brands, phones, websites)
  buildings  id, source dataset, height, floors, roof shape and height, footprint   (not those from OpenStreetMap,
             which citybuild already reads directly; datasets named in sources.overture.exclude_datasets are skipped)
Writes downloads/overture/places.json.gz and buildings.json.gz with a receipt; prepare (reduce.py vectors) merges them
into the tiles: places into the pois layer, footprints into buildings where no mapped footprint covers them.
Licences: places CDLA Permissive 2.0; buildings ODbL 1.0 (OpenStreetMap-derived) with per-dataset terms listed."""
import argparse
import gzip
import hashlib
import json
import sys
import time
import urllib.request

sys.dont_write_bytecode = True
from common import CONFIG, BOUNDS, LAT, LON, EAST, NORTH, write_json
from world import _role

SOURCE = CONFIG.get('sources', {}).get('overture', {})
BUCKET = 's3://overturemaps-us-west-2/release'
LIST = 'https://overturemaps-us-west-2.s3.amazonaws.com/?list-type=2&prefix=release/&delimiter=/'


def latest():
    with urllib.request.urlopen(urllib.request.Request(LIST, headers={'User-Agent': 'citybuild/0.2'}), timeout=60) as r:
        text = r.read().decode()
    import re
    releases = sorted(re.findall(r'<Prefix>release/([0-9-]+\.[0-9]+)/</Prefix>', text))
    if not releases:
        raise SystemExit('No Overture release found on the public bucket.')
    return releases[-1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--release', default=SOURCE.get('release') or None, help='Overture release (default: the latest on the bucket)')
    ap.add_argument('--margin', type=float, default=200., help='metres around the workspace bounds')
    a = ap.parse_args()
    try:
        import duckdb
    except ImportError:
        raise SystemExit('Overture needs DuckDB: pip install duckdb')
    release = a.release or latest()
    x0, y0, x1, y1 = BOUNDS
    W = LON + (x0 - a.margin) / EAST; E = LON + (x1 + a.margin) / EAST
    S = LAT + (y0 - a.margin) / NORTH; N = LAT + (y1 + a.margin) / NORTH
    con = duckdb.connect()
    con.execute("INSTALL httpfs; LOAD httpfs; INSTALL spatial; LOAD spatial; SET s3_region='us-west-2';")
    where = f'bbox.xmin BETWEEN {W} AND {E} AND bbox.ymin BETWEEN {S} AND {N}'
    out = _role('downloads/overture')
    out.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    rows = con.execute(f"""SELECT id, basic_category, operating_status, confidence, ST_X(geometry), ST_Y(geometry)
        FROM read_parquet('{BUCKET}/{release}/theme=places/type=place/*', hive_partitioning=1) WHERE {where} ORDER BY id""").fetchall()
    places = [{'id': r[0], 'category': r[1], 'status': r[2], 'confidence': round(float(r[3] or 0), 3),
               'enu_m': [round((r[4] - LON) * EAST, 2), round((r[5] - LAT) * NORTH, 2)]} for r in rows if r[1]]
    exclude = [d.lower() for d in SOURCE.get('exclude_datasets', [])]
    rows = con.execute(f"""SELECT id, sources[1].dataset, height, num_floors, roof_shape, roof_height, ST_AsWKB(geometry)
        FROM read_parquet('{BUCKET}/{release}/theme=buildings/type=building/*', hive_partitioning=1)
        WHERE {where} AND sources[1].dataset <> 'OpenStreetMap' ORDER BY id""").fetchall()
    import shapely
    from shapely import wkb
    buildings = []
    for r in rows:
        if any(x in str(r[1]).lower() for x in exclude):
            continue
        g = shapely.transform(wkb.loads(bytes(r[6])), lambda c: (c - [LON, LAT]) * [EAST, NORTH])
        if g.is_empty or g.geom_type not in ('Polygon', 'MultiPolygon'):
            continue
        buildings.append({'id': r[0], 'dataset': r[1], 'height_m': r[2], 'floors': r[3], 'roof_shape': r[4], 'roof_height_m': r[5],
                          'geometry': shapely.geometry.mapping(shapely.set_precision(g, .01))})
    files = {}
    for name, items in (('places', places), ('buildings', buildings)):
        data = gzip.compress(json.dumps({'schema': f'citybuild-overture-{name}/1', 'release': release, 'items': items}, separators=(',', ':')).encode(), 6, mtime=0)
        (out / f'{name}.json.gz').write_bytes(data)
        files[name] = {'file': f'{name}.json.gz', 'rows': len(items), 'sha256': hashlib.sha256(data).hexdigest()}
    write_json(out / 'receipt.json', {'release': release, 'bucket': BUCKET, 'bbox_lon_lat': [W, S, E, N], 'fetched': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
                                      'files': files, 'kept': 'places: category, status, confidence, position only; buildings: non-OpenStreetMap footprints with height, floors, roof',
                                      'licences': {'places': 'CDLA Permissive 2.0', 'buildings': 'ODbL 1.0'}, 'excluded_datasets': exclude}, True)
    print('OVERTURE', release, len(places), 'places', len(buildings), 'footprints', f'{time.time() - t0:.0f} s', flush=True)


if __name__ == '__main__':
    main()

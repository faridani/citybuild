"""OpenStreetMap roads and trails for regional chunks from Geofabrik extracts (ODbL), read locally.

    python -B osm_extract.py --chunks rep060_nm001,rep061_nm001,...      (CITYBUILD_WORKSPACE set)

One Overpass query per 4 km chunk is more than the public Overpass servers allow when many chunks run at once (about
two requests at a time per address). With sources.osm.extracts (Geofabrik .osm.pbf addresses; OpenStreetMap data,
ODbL), each extract is downloaded once (streamed, then kept in downloads/osm-extract with its address, final address,
size, Last-Modified and SHA-256; a workspace may map that role to a folder it shares with others), read once with
pyosmium (pip install osmium), and the highway ways whose bounding box meets a chunk widened by 50 m are written to
downloads/region/osm-local/<chunk>.json in Overpass's own shape ({"elements": [{"type": "way", "id", "tags", "geometry":
[{"lat", "lon"}]}]}), each with a receipt naming the extracts. chunk.py then reads its roads and trails without the
network. A way found in two extracts (along the California-Nevada line) is kept once, from the first. Deterministic
for given extract files."""
import argparse
import datetime
import hashlib
import json
import math
import os
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import CONFIG, CHUNK, DL, UA, tile_ij, xy, write_json, read_json, rel, _role

EXTRACTS = CONFIG.get('sources', {}).get('osm', {}).get('extracts', [])
STORE = _role('downloads/osm-extract')
OUT = DL / 'osm-local'
MARGIN = 50.   # as the Overpass query each chunk made: its box widened by 50 m
LICENCE = 'ODbL 1.0 (OpenStreetMap contributors), extract by Geofabrik'


def file_sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 22), b''):
            h.update(block)
    return h.hexdigest()


def download(url):
    """The extract at url, downloaded once into STORE (streamed); a later run reuses it after checking its SHA-256."""
    name = url.rsplit('/', 1)[-1]
    path, receipt = STORE / name, STORE / (name + '.request.json')
    if path.exists() and receipt.exists():
        r = read_json(receipt)
        if r.get('url') == url and r.get('sha256') == file_sha(path):
            return path, r
        raise RuntimeError(f'{name} does not match its receipt; delete both to download it again')
    STORE.mkdir(parents=True, exist_ok=True)
    tmp = STORE / (name + '.part')
    for attempt in range(5):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': UA})
            with urllib.request.urlopen(req, timeout=600) as resp, open(tmp, 'wb') as f:
                final, last, length = resp.geturl(), resp.headers.get('Last-Modified'), resp.headers.get('Content-Length')
                h, n = hashlib.sha256(), 0
                for block in iter(lambda: resp.read(1 << 22), b''):
                    f.write(block); h.update(block); n += len(block)
            if length is not None and int(length) != n:
                raise IOError(f'{n:,} of {int(length):,} bytes')
            break
        except Exception as exc:
            print(f'RETRY {attempt + 1}/5 {name}: {exc}', flush=True)
            if attempt == 4:
                raise
            time.sleep(30 * 2 ** attempt)
    os.replace(tmp, path)
    r = {'url': url, 'final_url': final, 'bytes': n, 'sha256': h.hexdigest(), 'last_modified': last, 'licence': LICENCE,
         'fetched_utc': datetime.datetime.now(datetime.timezone.utc).isoformat()}
    write_json(receipt, r, True)
    print(f'FETCH {rel(path)} {n:,} bytes', flush=True)
    return path, r


def scan(paths, box):
    """Highway ways, by id, whose bounding box (local metres) meets box; each with its box in metres."""
    import osmium
    found = {}
    for p in paths:
        ways = (osmium.FileProcessor(str(p)).with_locations().with_filter(osmium.filter.EntityFilter(osmium.osm.WAY))
                .with_filter(osmium.filter.KeyFilter('highway')))
        for w in ways:
            if w.id in found:
                continue
            pts = [(n.lon, n.lat) for n in w.nodes if n.location.valid()]
            if len(pts) < 2:
                continue
            xs, ys = zip(*(xy(lon, lat) for lon, lat in pts))
            b = (min(xs), min(ys), max(xs), max(ys))
            if b[2] < box[0] or b[0] > box[2] or b[3] < box[1] or b[1] > box[3]:
                continue
            found[w.id] = (b, {'type': 'way', 'id': w.id, 'tags': {t.k: t.v for t in w.tags},
                               'geometry': [{'lat': round(lat, 7), 'lon': round(lon, 7)} for lon, lat in pts]})
    return found


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--chunks', required=True, help='chunk names, comma separated')
    a = ap.parse_args()
    if not EXTRACTS:
        raise SystemExit('No sources.osm.extracts in the workspace config.')
    t0 = time.time()
    names = [n for n in a.chunks.split(',') if n]
    todo = [n for n in names if not (OUT / f'{n}.json').exists()]
    if not todo:
        print(f'OSM EXTRACT all {len(names)} chunks already written', flush=True)
        return
    got = [download(u) for u in EXTRACTS]
    ij = {n: tile_ij(n[1:]) for n in todo}
    box = (min(i for i, j in ij.values()) * CHUNK - MARGIN, min(j for i, j in ij.values()) * CHUNK - MARGIN,
           (max(i for i, j in ij.values()) + 1) * CHUNK + MARGIN, (max(j for i, j in ij.values()) + 1) * CHUNK + MARGIN)
    found = scan([p for p, _ in got], box)
    # Each way into every chunk whose box, widened by MARGIN, its own box meets.
    per = {ij[n]: [] for n in todo}
    for wid in sorted(found):
        b, way = found[wid]
        for i in range(math.floor((b[0] - MARGIN) / CHUNK), math.floor((b[2] + MARGIN) / CHUNK) + 1):
            for j in range(math.floor((b[1] - MARGIN) / CHUNK), math.floor((b[3] + MARGIN) / CHUNK) + 1):
                if (i, j) in per:
                    per[(i, j)].append(way)
    OUT.mkdir(parents=True, exist_ok=True)
    sources = [{k: r[k] for k in ('url', 'final_url', 'bytes', 'sha256', 'last_modified', 'licence')} for _, r in got]
    for n in todo:
        ways = per[ij[n]]
        path = OUT / f'{n}.json'
        data = json.dumps({'version': 0.6, 'generator': 'citybuild osm_extract.py', 'elements': ways}, separators=(',', ':')).encode()
        tmp = OUT / f'{n}.json.part'
        tmp.write_bytes(data)
        os.replace(tmp, path)
        write_json(OUT / f'{n}.json.request.json', {'chunk': n, 'url': ' + '.join(s['final_url'] for s in sources),
                                                    'box_m': [v * CHUNK for v in ij[n]] + [(v + 1) * CHUNK for v in ij[n]],
                                                    'margin_m': MARGIN, 'ways': len(ways), 'sha256': hashlib.sha256(data).hexdigest(),
                                                    'fetched_utc': max(r['fetched_utc'] for _, r in got), 'extracts': sources}, True)
    print(f'OSM EXTRACT {len(found):,} highway ways, {len(todo)} chunks written ({len(names) - len(todo)} already there), '
          f'{time.time() - t0:.0f} s', flush=True)


if __name__ == '__main__':
    main()

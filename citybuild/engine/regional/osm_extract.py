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
for given extract files.

Bridges: OpenStreetMap often maps one bridge as several ways joined end to end, and a chunk sees only the pieces near
it. So the bridge and pier ways within 10 km of the chunks are read too, joined where they share an end node, and each
piece of a bridge carries `bridge_chain`: where its whole bridge begins and ends (`ends`, latitude and longitude) and
how far along it the piece's first and last node stand (`before_m`, `after_m` to the far end). chunk.py grades every
piece of a bridge on the same straight line, so the chunks a bridge crosses agree. Files written before this
(`format` under 2) are written again."""
import argparse
import hashlib
import json
import math
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import CONFIG, CHUNK, DL, UA, tile_ij, xy, write_json, read_json, rel, _role
import osm_extracts

EXTRACTS = CONFIG.get('sources', {}).get('osm', {}).get('extracts', [])
STORE = _role('downloads/osm-extract')
OUT = DL / 'osm-local'
MARGIN = 50.   # as the Overpass query each chunk made: its box widened by 50 m
BRIDGE_REACH = 10000.   # bridge ways this far beyond the chunks are read too, so a long bridge's pieces join whole
FORMAT = 2              # 2: bridge pieces carry bridge_chain


def is_bridge(tags):
    return str(tags.get('bridge') or 'no') != 'no' or tags.get('man_made') == 'pier'


def download(url):
    """The extract at url, downloaded once into STORE (osm_extracts.download)."""
    return osm_extracts.download(url, STORE, UA)


def scan(paths, box):
    """Highway ways, by id, whose bounding box (local metres) meets box, and bridge ways within BRIDGE_REACH of it; each
    with its box in metres, and for a bridge its end nodes and length."""
    import osmium
    found, bridges = {}, {}
    far = (box[0] - BRIDGE_REACH, box[1] - BRIDGE_REACH, box[2] + BRIDGE_REACH, box[3] + BRIDGE_REACH)
    meets = lambda b, q: not (b[2] < q[0] or b[0] > q[2] or b[3] < q[1] or b[1] > q[3])
    for p in paths:
        ways = (osmium.FileProcessor(str(p)).with_locations().with_filter(osmium.filter.EntityFilter(osmium.osm.WAY))
                .with_filter(osmium.filter.KeyFilter('highway')))
        for w in ways:
            if w.id in found or w.id in bridges:
                continue
            nodes = [n for n in w.nodes if n.location.valid()]
            if len(nodes) < 2:
                continue
            pts = [(n.lon, n.lat) for n in nodes]
            xs, ys = zip(*(xy(lon, lat) for lon, lat in pts))
            b = (min(xs), min(ys), max(xs), max(ys))
            tags = {t.k: t.v for t in w.tags}
            near = meets(b, box)
            if not near and not (is_bridge(tags) and meets(b, far)):
                continue
            way = {'type': 'way', 'id': w.id, 'tags': tags, 'geometry': [{'lat': round(lat, 7), 'lon': round(lon, 7)} for lon, lat in pts]}
            if is_bridge(tags):
                length = sum(math.hypot(xs[k + 1] - xs[k], ys[k + 1] - ys[k]) for k in range(len(xs) - 1))
                bridges[w.id] = (nodes[0].ref, nodes[-1].ref, length, way['geometry'][0], way['geometry'][-1], (tags.get('ref'), tags.get('highway')))
            if near:
                found[w.id] = (b, way)
    return found, bridges


def chains(bridges):
    """For each bridge way: its whole bridge (the bridge ways of the same road joined to it end to end: the same highway
    class, and the same ref where both have one; the lowest id where one forks), where that begins and ends, and how
    far along it this way's first and last node stand. A ramp leaving a bridge is a bridge of its own."""
    at = {}
    for wid, (r0, r1, *_) in bridges.items():
        at.setdefault(r0, []).append(wid)
        at.setdefault(r1, []).append(wid)

    def walk(wid, node):
        seen, dist, end, (ref, hw) = {wid}, 0., None, bridges[wid][5]
        same = lambda k: k[1] == hw and (k[0] is None or ref is None or k[0] == ref)
        while True:
            nxt = sorted(w for w in at.get(node, []) if w not in seen and same(bridges[w][5]))
            if not nxt:
                return node, dist, end
            w = nxt[0]
            seen.add(w)
            r0, r1, length, g0, g1, _ = bridges[w]
            dist += length
            node, end = (r1, g1) if r0 == node else (r0, g0)
    out = {}
    for wid in sorted(bridges):
        r0, r1, length, g0, g1, _ = bridges[wid]
        n0, d0, e0 = walk(wid, r0)
        n1, d1, e1 = walk(wid, r1)
        e0, e1 = e0 or g0, e1 or g1
        out[wid] = {'ends': [[e0['lat'], e0['lon']], [e1['lat'], e1['lon']]], 'before_m': round(d0, 2), 'after_m': round(d1, 2)}
    return out


def fresh(path):
    """A chunk's file written in the current format."""
    r = path.with_name(path.name + '.request.json')
    return path.exists() and r.exists() and read_json(r).get('format', 1) >= FORMAT


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--chunks', required=True, help='chunk names, comma separated')
    a = ap.parse_args()
    if not EXTRACTS:
        raise SystemExit('No sources.osm.extracts in the workspace config.')
    t0 = time.time()
    names = [n for n in a.chunks.split(',') if n]
    todo = [n for n in names if not fresh(OUT / f'{n}.json')]
    if not todo:
        print(f'OSM EXTRACT all {len(names)} chunks already written', flush=True)
        return
    got = [download(u) for u in EXTRACTS]
    ij = {n: tile_ij(n[1:]) for n in todo}
    box = (min(i for i, j in ij.values()) * CHUNK - MARGIN, min(j for i, j in ij.values()) * CHUNK - MARGIN,
           (max(i for i, j in ij.values()) + 1) * CHUNK + MARGIN, (max(j for i, j in ij.values()) + 1) * CHUNK + MARGIN)
    found, bridges = scan([p for p, _ in got], box)
    chain = chains(bridges)
    # Each way into every chunk whose box, widened by MARGIN, its own box meets; a bridge's piece with its whole bridge.
    per = {ij[n]: [] for n in todo}
    for wid in sorted(found):
        b, way = found[wid]
        if wid in chain:
            way = {**way, 'bridge_chain': chain[wid]}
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
                                                    'margin_m': MARGIN, 'ways': len(ways), 'format': FORMAT, 'sha256': hashlib.sha256(data).hexdigest(),
                                                    'fetched_utc': max(r['fetched_utc'] for _, r in got), 'extracts': sources}, True)
    print(f'OSM EXTRACT {len(found):,} highway ways, {len(todo)} chunks written ({len(names) - len(todo)} already there), '
          f'{time.time() - t0:.0f} s', flush=True)


if __name__ == '__main__':
    main()

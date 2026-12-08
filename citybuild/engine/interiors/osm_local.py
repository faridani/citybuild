"""OpenStreetMap's indoor mapping for interiors from Geofabrik extracts (ODbL), read locally.

An interior asks OpenStreetMap twice: for its building's outline, and for every element the indoor query selects
(indoor.RULES) in the outline's box widened by 120 m. The public Overpass servers refuse or time out when a pipeline asks
for one building after another. With extracts (sources.osm.extracts, the same Geofabrik .osm.pbf addresses as region
mode, kept in downloads/osm-extract; or `citybuild interior --osm-extract FILE`), one pass of pyosmium (pip install
osmium) over them writes every element the indoor query selects inside the workspace's bounds to
downloads/interiors/osm-local/<tile>.json.gz, per tile of the city's grid. The elements are in Overpass's own shape:
nodes with lat and lon; ways with their geometry and bounds; multipolygon relations with their rings as members. An
index names the extracts and the tiles of every element. An interior then takes its outline and its elements from the
tiles its box meets, without the network, and keeps them in downloads/interiors/osm/ with a receipt, as it keeps
Overpass's answers. Deterministic for given extract files; other extract files (or another selection, VERSION) write the
tiles again."""
import gzip
import hashlib
import json
import math
import sys
import time
from pathlib import Path

from common import BOUNDS, CONFIG, DL, TILE, UA, _role, ll, read_json, rel, tile_id, write_json, xy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import osm_extracts  # noqa: E402
import indoor  # noqa: E402

OUT = DL / 'osm-local'
VERSION = 1                     # the selection's version: a new one writes the tiles again
MARGIN = 200.                   # elements whose box meets the workspace's bounds widened by this much are kept


def configured():
    return CONFIG.get('sources', {}).get('osm', {}).get('extracts', [])


def _point(lon, lat):
    return {'lat': round(lat, 7), 'lon': round(lon, 7)}


def _bounds(pts):
    lons, lats = [p[0] for p in pts], [p[1] for p in pts]
    return {'minlat': round(min(lats), 7), 'minlon': round(min(lons), 7), 'maxlat': round(max(lats), 7), 'maxlon': round(max(lons), 7)}


def box_m(e):
    """An element's box in local metres (x0, y0, x1, y1)."""
    if e['type'] == 'node':
        x, y = xy(e['lon'], e['lat'])
        return x, y, x, y
    b = e['bounds']
    x0, y0 = xy(b['minlon'], b['minlat'])
    x1, y1 = xy(b['maxlon'], b['maxlat'])
    return x0, y0, x1, y1


def scan(files):
    """Every element the indoor query selects whose box meets the workspace's bounds (widened by MARGIN), by key: nodes,
    ways (with their geometry) and multipolygon relations (with their rings, assembled by pyosmium, as members). An
    element in two extracts is kept once, from the first."""
    import osmium
    keys = sorted({k for _, k, _ in indoor.RULES})
    w, s = ll(BOUNDS[0] - MARGIN, BOUNDS[1] - MARGIN)
    e, n = ll(BOUNDS[2] + MARGIN, BOUNDS[3] + MARGIN)

    def near(locs):
        """Whether any of these node references stands inside the bounds (checked before tags or geometry: an extract
        holds every building and road of its region, and most of them are elsewhere)."""
        return any(q.location.valid() and w <= q.lon <= e and s <= q.lat <= n for q in locs)
    found = {}
    for path in files:
        fp = osmium.FileProcessor(str(path)).with_locations().with_areas().with_filter(osmium.filter.KeyFilter(*keys))
        for o in fp:
            if o.is_node():
                if not (o.location.valid() and w <= o.lon <= e and s <= o.lat <= n) or f'node/{o.id}' in found:
                    continue
                tags = {t.k: t.v for t in o.tags}
                if indoor.selected(tags, node=True):
                    found[f'node/{o.id}'] = {'type': 'node', 'id': o.id, 'lat': round(o.lat, 7), 'lon': round(o.lon, 7), 'tags': tags}
            elif o.is_way():
                if len(o.nodes) < 2 or f'way/{o.id}' in found or not near(o.nodes):
                    continue
                tags = {t.k: t.v for t in o.tags}
                if not indoor.selected(tags):
                    continue
                pts = [(q.lon, q.lat) for q in o.nodes if q.location.valid()]
                found[f'way/{o.id}'] = {'type': 'way', 'id': o.id, 'bounds': _bounds(pts), 'geometry': [_point(*p) for p in pts], 'tags': tags}
            elif o.is_area() and not o.from_way():
                key = f'relation/{o.orig_id()}'
                rings = list(o.outer_rings())
                if key in found or not any(near(r) for r in rings):
                    continue
                tags = {t.k: t.v for t in o.tags}
                if not indoor.selected(tags):
                    continue
                members, pts = [], []
                for outer in rings:
                    ring = [(q.lon, q.lat) for q in outer]
                    members.append({'type': 'way', 'ref': 0, 'role': 'outer', 'geometry': [_point(*p) for p in ring]})
                    pts += ring
                    for inner in o.inner_rings(outer):
                        members.append({'type': 'way', 'ref': 0, 'role': 'inner', 'geometry': [_point(q.lon, q.lat) for q in inner]})
                if len(pts) >= 4:
                    found[key] = {'type': 'relation', 'id': o.orig_id(), 'bounds': _bounds(pts), 'members': members, 'tags': tags}
    return found


class Source:
    """The indoor elements of the workspace's bounds, read from local extracts once and kept per tile."""

    def __init__(self, files=None):
        if files:
            self.files = [(Path(f).resolve(), osm_extracts.local(Path(f).resolve())) for f in files]
        else:
            store = _role('downloads/osm-extract')
            self.files = [osm_extracts.download(u, store, UA) for u in configured()]
        if not self.files:
            raise SystemExit('No OpenStreetMap extract: give --osm-extract FILE, or sources.osm.extracts in the workspace config.')
        self.extracts = [{k: r[k] for k in ('url', 'final_url', 'bytes', 'sha256', 'last_modified', 'licence')} for _, r in self.files]
        self.index = self.ensure()

    def ensure(self):
        want = {'version': VERSION, 'bounds_m': list(BOUNDS), 'tile_m': TILE, 'margin_m': MARGIN, 'extracts': [e['sha256'] for e in self.extracts]}
        path = OUT / 'index.json'
        if path.exists():
            cur = read_json(path)
            if {k: cur.get(k) for k in want} == want:
                return cur
        t0 = time.time()
        found = scan([p for p, _ in self.files])
        tiles, ids = {}, {}
        for key in sorted(found, key=lambda k: (k.split('/')[0], int(k.split('/')[1]))):
            x0, y0, x1, y1 = box_m(found[key])
            for i in range(math.floor(x0 / TILE), math.floor(x1 / TILE) + 1):
                for j in range(math.floor(y0 / TILE), math.floor(y1 / TILE) + 1):
                    name = tile_id(i, j)
                    tiles.setdefault(name, []).append(found[key])
                    ids.setdefault(key, []).append(name)
        OUT.mkdir(parents=True, exist_ok=True)
        for f in OUT.glob('*.json.gz'):
            f.unlink()
        for name, els in tiles.items():
            data = json.dumps({'version': 0.6, 'generator': 'citybuild interiors osm_local.py', 'elements': els}, separators=(',', ':')).encode()
            (OUT / f'{name}.json.gz').write_bytes(gzip.compress(data, 6, mtime=0))
        index = {**want, 'extract_files': self.extracts, 'tiles': len(tiles), 'elements': len(found), 'ids': ids}
        write_json(path, index)
        print(f'OSM LOCAL {len(found):,} indoor elements in {len(tiles)} tiles from {", ".join(e["final_url"] for e in self.extracts)}, '
              f'{time.time() - t0:.0f} s', flush=True)
        return index

    def _tile(self, name):
        f = OUT / f'{name}.json.gz'
        return json.loads(gzip.decompress(f.read_bytes()))['elements'] if f.exists() else []

    def _keep(self, path, elements, what):
        """Writes the elements in Overpass's shape and a receipt naming the extracts; returns the path."""
        data = json.dumps({'version': 0.6, 'generator': 'citybuild interiors osm_local.py', 'elements': elements}, separators=(',', ':')).encode()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        write_json(path.with_suffix(path.suffix + '.request.json'), {**what, 'url': ' + '.join(e['final_url'] for e in self.extracts),
                                                                     'extracts': self.extracts, 'elements': len(elements),
                                                                     'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data)}, True)
        return path

    def outline(self, key):
        """The building's element (way or multipolygon relation), kept in downloads/interiors/osm/<key>-outline.local.json."""
        names = self.index['ids'].get(key)
        e = next((q for q in self._tile(names[0]) if f"{q['type']}/{q['id']}" == key), None) if names else None
        if e is None:
            raise SystemExit(f"{key} is not among the extract's buildings and indoor elements in the workspace's bounds. Check the key, "
                             'or give --overpass to ask Overpass for it.')
        typ, num = key.split('/')
        path = self._keep(DL / 'osm' / f'{typ}-{num}-outline.local.json', [e], {'osm': key})
        return path, e

    def elements(self, key, outline, pad):
        """Every element of the tiles the outline's box widened by pad meets whose own box meets it, as the Overpass query
        would select them; kept in downloads/interiors/osm/<key>.local.json."""
        x0, y0, x1, y1 = outline.bounds
        b = (x0 - pad, y0 - pad, x1 + pad, y1 + pad)
        out = {}
        for i in range(math.floor(b[0] / TILE), math.floor(b[2] / TILE) + 1):
            for j in range(math.floor(b[1] / TILE), math.floor(b[3] / TILE) + 1):
                for e in self._tile(tile_id(i, j)):
                    q = box_m(e)
                    if not (q[2] < b[0] or q[0] > b[2] or q[3] < b[1] or q[1] > b[3]):
                        out[(e['type'], e['id'])] = e
        elements = [out[k] for k in sorted(out)]
        path = self._keep(DL / 'osm' / (key.replace('/', '-') + '.local.json'), elements, {'osm': key, 'box_m': [round(v, 1) for v in b]})
        return path, elements

    def via(self):
        """For the package's sources: the extracts read."""
        return 'Geofabrik extract' + ('s ' if len(self.extracts) > 1 else ' ') + ', '.join(
            f"{e['final_url'].rsplit('/', 1)[-1]} (SHA-256 {e['sha256'][:12]})" for e in self.extracts)

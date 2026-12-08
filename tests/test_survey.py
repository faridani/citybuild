"""Where the lidar survey has returns, and the heights measured from it, on synthetic grids: no network, no Blender.

Ground outside every survey collection used to read as zero (or as a neighbour's value, smeared across it), so whole
hill tiles were compared with a survey that was not there; small buildings with too few roof returns kept a two-storey
default; and the canopy over a house could become its height."""
import gzip
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

from citybuild import config as C

ENGINE = Path(__file__).resolve().parents[1] / 'citybuild' / 'engine'
CITYNEXT = ENGINE / 'citynext'
sys.path.insert(0, str(ENGINE))
import lidar_kit  # noqa: E402

A, B = 'https://example.org/lidar/county_2021/', 'https://example.org/lidar/region_2018/'


class Collections(unittest.TestCase):
    def test_fallbacks_are_read_last_and_only_where_the_others_have_no_returns(self):
        cloud = lidar_kit.Cloud([A, {'url': B, 'fallback': True}], Path(tempfile.gettempdir()), 37.7596, -122.4269, 88020, 111000, 20, 'test')
        self.assertEqual((cloud.primary, cloud.fallback), ([A], [B]))
        self.assertEqual(cloud.folder(A).name, 'ept')  # the only primary keeps the original layout
        self.assertEqual(cloud.folder(B).name, 'ept-region_2018')
        box = (0., 0., 100., 100.)
        west = np.mgrid[0:100, 0:60].reshape(2, -1).astype(float) + .5
        whole = np.mgrid[0:100, 0:100].reshape(2, -1).astype(float) + .5
        pts = lambda yx, z: {'x': yx[1], 'y': yx[0], 'z': np.full(yx.shape[1], z), 'cls': np.ones(yx.shape[1]), 'ret': np.ones(yx.shape[1]), 'nret': np.ones(yx.shape[1])}
        calls = []
        cloud.depth_for = lambda base, depth: depth
        cloud._points = lambda base, box_, depth: (calls.append(base) or (pts(west, 1.) if base == A else pts(whole, 2.)), [{'node': base}])
        got, receipts = cloud.points(box, 8)
        # The county survey everywhere it has returns (and 3 m beyond); the regional one only east of that.
        self.assertEqual(calls, [A, B])
        self.assertTrue(np.all(got['x'][got['z'] == 1.] < 60) and np.all(got['x'][got['z'] == 2.] > 63))
        self.assertEqual(int((got['z'] == 2.).sum()), 100 * 37)
        self.assertEqual([r.get('fallback', False) for r in receipts], [False, True])
        self.assertEqual(cloud.used, [A, B])
        # Where the first survey covers the land asked for, no fallback is read.
        calls.clear()
        need = np.zeros((100, 100), bool)
        need[:, :50] = True
        cloud.points(box, 8, need)
        self.assertEqual((calls, cloud.used), ([A], [A]))

    def test_a_collection_the_index_left_out_fills_what_the_chosen_one_misses(self):
        cloud = lidar_kit.Cloud([A, B], Path(tempfile.gettempdir()), 37.7596, -122.4269, 88020, 111000, 20, 'test')
        box = (0., 0., 100., 100.)
        c = [lidar_kit._merc(cloud.lon + x / cloud.east, cloud.lat + y / cloud.north) for x in (0, 100) for y in (0, 100)]
        x0, y0, x1, y1 = min(q[0] for q in c), min(q[1] for q in c), max(q[0] for q in c), max(q[1] for q in c)
        # The index says A covers the tile and B adds 5% to it; A has points over its west half only, B everywhere.
        cloud._node_boxes = lambda base, box_, depth: [(x0, y0, x1, y1)] if base == A else [(x0, y0, x0 + .05 * (x1 - x0), y1)]
        west = np.mgrid[0:100, 0:50].reshape(2, -1).astype(float) + .5
        whole = np.mgrid[0:100, 0:100].reshape(2, -1).astype(float) + .5
        pts = lambda yx, z: {'x': yx[1], 'y': yx[0], 'z': np.full(yx.shape[1], z), 'cls': np.ones(yx.shape[1]), 'ret': np.ones(yx.shape[1]), 'nret': np.ones(yx.shape[1])}
        cloud._points = lambda base, box_, depth: (pts(west, 1.) if base == A else pts(whole, 2.), [{'node': base}])
        got, receipts = cloud.points(box, 8)
        self.assertEqual(cloud.used, [A, B])
        self.assertTrue(np.all(got['x'][got['z'] == 2.] > 53))
        self.assertEqual([r.get('gaps', False) for r in receipts], [False, True])

    def test_grids_an_older_version_cached_are_read_again_only_with_gaps_to_fill(self):
        full = np.full((50, 50), 5.)
        holey = full.copy()
        holey[:, 25:] = np.nan  # no returns over the east half
        land = np.zeros((50, 50), bool)
        land[:, :20] = True
        with tempfile.TemporaryDirectory() as d:
            def current(hard, collections, need=None, **extra):
                path = Path(d) / f'g{len(os.listdir(d))}.npz'
                np.savez(path, hard=hard, veg=np.where(np.isfinite(hard), 0., np.nan), **extra)
                with np.load(path) as g:
                    return lidar_kit.current(g, collections, need)
            self.assertTrue(current(full, [A, B]))
            self.assertFalse(current(holey, [A, B]))
            self.assertTrue(current(holey, [A]))  # a city with one collection has nothing to fill them with
            self.assertTrue(current(holey, [A, B], considered=json.dumps([A, B])))
            self.assertTrue(current(holey, [A, B], land))  # the gap is not land

    def test_an_empty_or_broken_node_is_fetched_again_and_never_cached(self):
        """A zero-byte node in the cache is fetched again; an empty or broken response is a failed try, never cached."""
        node = b'LASF' + bytes(300)
        with tempfile.TemporaryDirectory() as d:
            cloud = lidar_kit.Cloud([A], Path(d), 37.7596, -122.4269, 88020, 111000, 20, 'test')
            path = Path(d) / '8-1-2-3.laz'
            path.write_bytes(b'')                                   # a zero-byte node left by an earlier run
            replies = [b'', b'LASF', node]                          # empty, cut short, whole

            class Reply:
                def __init__(self, data):
                    self.data = data

                def __enter__(self):
                    return self

                def __exit__(self, *a):
                    return False

                def read(self):
                    return self.data
            calls = []
            real_open, real_sleep = lidar_kit.urllib.request.urlopen, lidar_kit.time.sleep
            lidar_kit.urllib.request.urlopen = lambda req, timeout=None: calls.append(req.full_url) or Reply(replies.pop(0))
            lidar_kit.time.sleep = lambda s: None
            try:
                self.assertEqual(cloud.get(A + 'ept-data/8-1-2-3.laz', path), node)
                self.assertEqual(len(calls), 3)                      # the empty and the short replies were retried
                self.assertEqual(path.read_bytes(), node)            # only the whole node was cached
                self.assertEqual(cloud.get(A + 'ept-data/8-1-2-3.laz', path), node)
                self.assertEqual(len(calls), 3)                      # a whole cached node is not fetched again
                replies.extend([b'{"0-0-0-0": 1}'])
                bad = Path(d) / 'h-0-0-0-0.json'
                bad.write_bytes(b'{"0-0-0')                          # a hierarchy cut short
                self.assertEqual(json.loads(cloud.get(A + 'ept-hierarchy/0-0-0-0.json', bad)), {'0-0-0-0': 1})
            finally:
                lidar_kit.urllib.request.urlopen, lidar_kit.time.sleep = real_open, real_sleep
            self.assertFalse(lidar_kit.Cloud.usable(path, b''))
            self.assertFalse(lidar_kit.Cloud.usable(path, b'PK' + bytes(400)))
            self.assertTrue(lidar_kit.Cloud.usable(Path('ept.json'), b'{}'))

    def test_seen_grows_over_sparse_returns_and_is_empty_without_any(self):
        hard = np.full((20, 20), np.nan)
        veg = np.full((20, 20), np.nan)
        hard[::3, ::3] = 5.  # one return in nine cells, as a survey at about one point per square metre leaves them
        self.assertTrue(lidar_kit.seen(hard, veg)[1:-1, 1:-1].all())
        self.assertFalse(lidar_kit.seen(np.full((5, 5), np.nan), np.full((5, 5), np.nan)).any())


def square(x, y, w, h):
    return {'type': 'Polygon', 'coordinates': [[[x, y], [x + w, y], [x + w, y + h], [x, y + h], [x, y]]]}


class Measured(unittest.TestCase):
    """One 500 m tile, ground at the datum. The survey has returns west of x = 300 only; east of it the cached grids
    hold what filling them leaves (here a misleading 9 m surface)."""

    BUILDINGS = {
        'house': (square(40, 40, 12, 12), 6.2, 'inferred storeys/default'),       # flat roof at 6 m, open sky
        'tagged': (square(60, 40, 12, 12), 7.0, 'OSM height'),                    # roof at 6 m; its 7 m tag agrees within 25%
        'shed': (square(100, 40, 5, 4), 6.2, 'inferred storeys/default'),         # 3.6 m surface, no single-return roof cells
        'under-oak': (square(150, 40, 6, 6), 6.2, 'inferred storeys/default'),    # a 9 m crown over it
        'east': (square(400, 40, 10, 10), 6.2, 'inferred storeys/default'),       # outside the survey
    }
    HALF_OAK = (square(200, 40, 10, 10), 6.2, 'inferred storeys/default')

    def workspace(self, d, covered_to=300, half_oak=False):
        ws = Path(d)
        cfg = C.load_city('east-bay')
        cfg['world']['bounds_m'] = [0, 0, 500, 500]
        cfg['sources']['lidar']['ept'] = [A, {'url': B, 'fallback': True}]
        (ws / 'citybuild.json').write_text(json.dumps(cfg))
        data = ws / 'data'
        (data / 'Tiles').mkdir(parents=True)
        feats = [{'type': 'Feature', 'id': k, 'geometry': g, 'properties': {
            'height_m': h, 'height_source': s, 'storeys': None, 'year_built': None, 'use': 'house', 'name': None,
            'tags': {'building': 'house'}, 'attribute_source': 'OSM',
            'footprint_area_m2': (g['coordinates'][0][2][0] - g['coordinates'][0][0][0]) * (g['coordinates'][0][2][1] - g['coordinates'][0][0][1])}}
            for k, (g, h, s) in dict(self.BUILDINGS, **({'half-oak': self.HALF_OAK} if half_oak else {})).items()]
        with gzip.open(data / 'Tiles' / 'ep000_np000.json.gz', 'wt') as f:
            json.dump({'tile': 'ep000_np000', 'layers': {'buildings': feats}}, f)
        (data / 'index.json').write_text(json.dumps({'tiles': [{'id': 'ep000_np000'}]}))
        (data / 'coverage.geojson').write_text(json.dumps({'type': 'FeatureCollection', 'features': [
            {'type': 'Feature', 'properties': {'role': 'land'}, 'geometry': square(-50, -50, 600, 600)},
            {'type': 'Feature', 'properties': {'role': 'domain'}, 'geometry': square(-50, -50, 600, 600)}]}))
        # Grids over the tile and its 20 m margin, 1 m cells: x = column - 20, y = row - 20.
        n = 540
        dsm = np.zeros((n, n)); dtm = np.zeros((n, n)); hard = np.zeros((n, n)); veg = np.zeros((n, n))
        cell = lambda x0, y0, w, h: (slice(y0 + 20, y0 + 20 + h), slice(x0 + 20, x0 + 20 + w))
        dsm[cell(40, 40, 12, 12)] = hard[cell(40, 40, 12, 12)] = 6.
        dsm[cell(60, 40, 12, 12)] = hard[cell(60, 40, 12, 12)] = 6.
        dsm[cell(100, 40, 5, 4)] = 3.6; hard[cell(100, 40, 5, 4)] = np.nan
        dsm[cell(146, 36, 14, 14)] = 9.; hard[cell(146, 36, 14, 14)] = np.nan; veg[cell(146, 36, 14, 14)] = .9
        if half_oak:     # a flat roof at 6 m, its west 6 m under a 12 m crown
            dsm[cell(200, 40, 10, 10)] = hard[cell(200, 40, 10, 10)] = 6.
            dsm[cell(200, 40, 6, 10)] = 12.; hard[cell(200, 40, 6, 10)] = np.nan; veg[cell(200, 40, 6, 10)] = .9
            arch = ws / 'city' / 'ep000_np000'
            arch.mkdir(parents=True)
            with gzip.open(arch / 'architecture.json.gz', 'wt') as f:
                json.dump([{'id': 'half-oak', 'archetype': 'house', 'base_m': 0., 'height_m': 6.2}], f)
        east = (slice(None), slice(covered_to + 20, None))
        dsm[east] = 9.; hard[east] = np.nan; veg[east] = np.nan
        lidar = ws / 'downloads' / 'lidar'
        lidar.mkdir(parents=True)
        np.savez(lidar / 'grid3-ep000_np000-d8.npz', dsm=dsm, dtm=dtm, hard=hard, veg=veg, receipts=json.dumps([]),
                 box=np.array([-20., -20., 520., 520.]), points=0, considered=json.dumps([A, B]))
        return ws

    def run_code(self, ws, *args):
        env = {**os.environ, 'CITYBUILD_WORKSPACE': str(ws)}
        return subprocess.run([sys.executable, '-B', *args], cwd=str(CITYNEXT), env=env, capture_output=True, text=True, check=True).stdout

    def measure(self, ws):
        self.run_code(ws, 'f6_lidar.py', '--tile', 'ep000_np000', '--write-roofs', '--out', str(ws / 'report.json'))
        report = json.loads((ws / 'report.json').read_text())
        with gzip.open(ws / 'city' / 'Data' / 'Lidar' / 'ep000_np000.json.gz', 'rt') as f:
            return report, json.load(f)

    def heights(self, ws):
        self.run_code(ws, 'lidar_heights.py')
        with gzip.open(ws / 'data' / 'Tiles' / 'ep000_np000.json.gz', 'rt') as f:
            return {b['id']: b['properties'] for b in json.load(f)['layers']['buildings']}

    def test_footprints_outside_the_survey_are_not_measured(self):
        with tempfile.TemporaryDirectory() as d:
            ws = self.workspace(d)
            report, doc = self.measure(ws)
            rows = {r['id']: r for r in report['buildings']}
            self.assertEqual(rows['east']['shape'], 'unsurveyed')
            self.assertNotIn('lidar_top_m', rows['east'])
            self.assertEqual(report['summary']['no_survey'], 1)
            self.assertEqual(report['summary']['not_seen'], 0)
            self.assertEqual(report['summary']['buildings_compared'], 4)
            # The oak's crown is no roof top: that footprint is counted apart instead of being 'too low'.
            self.assertEqual(report['summary']['under_trees'], 1)
            self.assertEqual((rows['house']['roof_top_m'], rows['under-oak']['roof_top_m']), (6.0, None))
            self.assertNotIn('east', doc['buildings'])
            # Small and covered buildings carry their surface measurements for lidar_heights.py.
            self.assertEqual(doc['buildings']['shed']['shape'], 'unknown')
            self.assertEqual(doc['buildings']['under-oak']['foliage'], 1.)
            self.assertIn('trees', doc)

    def test_a_roof_mostly_under_a_crown_is_not_compared(self):
        """Its clear cells still give a roof top, which the heights may use, but the model is not judged against it."""
        with tempfile.TemporaryDirectory() as d:
            ws = self.workspace(d, half_oak=True)
            report, doc = self.measure(ws)
            row = {r['id']: r for r in report['buildings']}['half-oak']
            self.assertGreaterEqual(row['foliage'], .5)
            self.assertEqual((row['roof_top_m'], row['model_top_m'], row['top_error_m']), (6.0, 6.2, None))
            self.assertEqual(report['summary']['under_trees'], 2)
            self.assertEqual(doc['buildings']['half-oak']['roof_top_m'], 6.0)

    def test_a_tile_mostly_outside_the_survey_plants_its_own_trees(self):
        with tempfile.TemporaryDirectory() as d:
            ws = self.workspace(d, covered_to=200)
            report, doc = self.measure(ws)
            self.assertLess(report['summary']['survey_share'], .5)
            self.assertNotIn('trees', doc)

    def test_heights(self):
        with tempfile.TemporaryDirectory() as d:
            ws = self.workspace(d)
            self.measure(ws)
            p = self.heights(ws)
            self.assertEqual((p['house']['height_m'], p['house']['height_source']), (6.0, 'USGS 3DEP lidar: median of single-return roof cells'))
            self.assertEqual((p['house']['prepared_height_m'], p['house']['prepared_height_source']), (6.2, 'inferred storeys/default'))
            self.assertEqual((p['tagged']['height_m'], p['tagged']['height_source']), (7.0, 'OSM height'))
            self.assertEqual((p['shed']['height_m'], p['shed']['height_source']), (2.6, 'USGS 3DEP lidar: 95th percentile of the surface less 1 m'))
            # 36 m2 under a 9 m crown: one storey, not the two-storey default and not the tree.
            self.assertEqual((p['under-oak']['height_m'], p['under-oak']['height_source']), (3.6, 'USGS 3DEP lidar: under trees, no taller than the canopy less 1 m'))
            self.assertEqual((p['east']['height_m'], p['east']['height_source']), (6.2, 'inferred storeys/default'))
            self.assertNotIn('prepared_height_m', p['east'])
            # Running again starts from the prepared heights and changes nothing.
            before = (ws / 'data' / 'Tiles' / 'ep000_np000.json.gz').read_bytes()
            self.assertEqual(self.heights(ws), p)
            self.assertEqual((ws / 'data' / 'Tiles' / 'ep000_np000.json.gz').read_bytes(), before)


if __name__ == '__main__':
    unittest.main()

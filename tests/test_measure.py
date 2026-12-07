"""Tests of the measuring code on synthetic surveys: no network, no Blender, no downloaded data."""
import math
import sys
import unittest
from pathlib import Path

import numpy as np

ENGINE = Path(__file__).resolve().parents[1] / 'citybuild' / 'engine'
sys.path.insert(0, str(ENGINE))
import lidar_kit  # noqa: E402
import aerial_kit  # noqa: E402

try:
    from shapely.geometry import Polygon, box
except ImportError:  # pragma: no cover
    Polygon = None


def cells(footprint, z, step=1.):
    """Roof cells at cell centres inside footprint shrunk 0.6 m, with heights z(x, y)."""
    import shapely
    inner = footprint.buffer(-.6)
    x0, y0, x1, y1 = inner.bounds
    xs, ys = np.meshgrid(np.arange(x0, x1, step) + step / 2, np.arange(y0, y1, step) + step / 2)
    ok = shapely.contains_xy(inner, xs, ys)
    x, y = xs[ok], ys[ok]
    return np.column_stack([x, y, z(x, y)]), inner


@unittest.skipIf(Polygon is None, 'shapely missing')
class RoofModels(unittest.TestCase):
    foot = box(0, 0, 10, 22)

    def fit(self, z):
        xyz, inner = cells(self.foot, z)
        return lidar_kit.fit_roof(xyz, inner, self.foot)

    def test_flat(self):
        r = self.fit(lambda x, y: 30 + 0 * x)
        self.assertEqual(r['shape'], 'flat')

    def test_gable_along_the_long_side(self):
        # Ridge along y at x = 5, 35 degree pitch, eave at 26 m.
        s = math.tan(math.radians(35))
        r = self.fit(lambda x, y: 26 + s * (5 - np.abs(x - 5)))
        self.assertEqual(r['shape'], 'gable')
        self.assertAlmostEqual(r['pitch_deg'], 35, delta=3)
        self.assertIn(r['ridge_axis_deg'] % 180, (85, 90, 95))

    def test_hip(self):
        s = math.tan(math.radians(30))
        walls = lidar_kit.walls_of(lidar_kit.hull_of(self.foot))
        r = self.fit(lambda x, y: 26 + s * lidar_kit.inside_distance(walls, x, y))
        self.assertIn(r['shape'], ('hip', 'pyramid'))
        self.assertAlmostEqual(r['pitch_deg'], 30, delta=3)

    def test_shed(self):
        r = self.fit(lambda x, y: 26 + .2 * x)
        self.assertEqual(r['shape'], 'shed')

    def test_planes_reproduce_the_fit(self):
        s = math.tan(math.radians(35))
        z = lambda x, y: 26 + s * (5 - np.abs(x - 5))
        r = self.fit(z)
        planes = lidar_kit.model_planes(r)
        x, y = np.array([2., 5., 8.]), np.array([11., 11., 11.])
        self.assertTrue(np.allclose(lidar_kit.planes_z(planes, x, y), z(x, y), atol=.3))


class Grids(unittest.TestCase):
    def test_grids_and_trees(self):
        rng = np.random.default_rng(1)
        n = 20000
        x = rng.uniform(0, 60, n); y = rng.uniform(0, 60, n)
        ground = np.full(n, 10.)
        # One tree: a 12 m crown of radius 4 m at (30, 30) returning several echoes.
        d = np.hypot(x - 30, y - 30)
        tree = d < 4
        z = np.where(tree, ground + 12 - d ** 2 / 4, ground)
        pts = {'x': x, 'y': y, 'z': z, 'cls': np.where(tree, 1, 2), 'ret': np.ones(n, int), 'nret': np.where(tree, 3, 1)}
        g = lidar_kit.grids(pts, (0, 0, 60, 60), 1., ('dsm', 'dtm', 'hard', 'veg'))
        self.assertEqual(g['dsm'].shape, (60, 60))
        crowns = lidar_kit.trees(g['dsm'], g['dtm'], g['veg'], g['hard'], (0, 0), 1., np.zeros((60, 60), bool))
        self.assertEqual(len(crowns), 1)
        self.assertLess(math.hypot(crowns[0][0] - 30, crowns[0][1] - 30), 2)
        self.assertAlmostEqual(crowns[0][2], 12, delta=1.5)


class Collections(unittest.TestCase):
    def test_config_forms(self):
        self.assertEqual(lidar_kit.collections('https://x/a'), ['https://x/a/'])
        self.assertEqual(lidar_kit.collections(['https://x/a/', {'url': 'https://x/b'}]), ['https://x/a/', 'https://x/b/'])
        self.assertEqual(lidar_kit.collections(None), [])


class Aerial(unittest.TestCase):
    def test_swatches(self):
        self.assertEqual(aerial_kit.SWATCHES[aerial_kit.swatch((150, 84, 62))][0], 'terracotta')
        self.assertEqual(aerial_kit.SWATCHES[aerial_kit.swatch((140, 140, 136))][0], 'mid grey')
        self.assertEqual(len(aerial_kit.palette_entries()), len(aerial_kit.SWATCHES))

    def test_exact_box_and_request_cache(self):
        """The image request asks for the exact box (no aspect adjustment) and the cache is keyed by the request."""
        import io
        import tempfile
        from unittest import mock
        from PIL import Image
        calls = []

        class Reply(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def urlopen(req, timeout=None):
            calls.append(req.full_url)
            buf = io.BytesIO(); Image.new('RGB', (50, 20), (120, 110, 100)).save(buf, 'PNG')
            return Reply(buf.getvalue())
        with tempfile.TemporaryDirectory() as d, mock.patch.object(aerial_kit.urllib.request, 'urlopen', urlopen), mock.patch.object(aerial_kit.time, 'sleep'):
            img = aerial_kit.Imagery('https://example.invalid/ImageServer', Path(d), 37.7596, -122.4269, 88020., 111000.)
            im, bx = img.image((0, 0, 100, 40), 2., 'tile')
            img.image((0, 0, 100, 40), 2., 'tile')
            self.assertEqual(len(calls), 1)                       # the second call comes from the cache
            self.assertIn('adjustAspectRatio=false', calls[0])
            self.assertIn('size=50%2C20', calls[0])
            self.assertEqual((im.shape, bx), ((20, 50, 3), (0, 0, 100, 40)))
            self.assertEqual(len(list(Path(d).glob('tile-*.png'))), 1)


if __name__ == '__main__':
    unittest.main()

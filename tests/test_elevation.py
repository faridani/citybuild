"""The elevation grid on synthetic blocks: no network, no Blender, no downloaded data.

Heights are stored in centimetres over the datum. int16 holds 327.67 m either side of it; the East Bay hills reach
580 m, which used to be dropped as no data (and, in the lidar ground merge, wrapped into pits 650 m deep)."""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from citybuild import config as C

CITYNEXT = Path(__file__).resolve().parents[1] / 'citybuild' / 'engine' / 'citynext'


class Elevation(unittest.TestCase):
    def workspace(self, d, top_m, shape='peak'):
        """A 100 x 100 m city: one elevation block of 51 x 51 samples at 2 m, a peak rising from 10 m to top_m or a level
        plateau at top_m."""
        ws = Path(d)
        cfg = C.load_city('east-bay')
        cfg['world']['bounds_m'] = [0, 0, 100, 100]
        (ws / 'citybuild.json').write_text(json.dumps(cfg))
        y, x = np.mgrid[0:51, 0:51]
        a = 10 + (top_m - 10) * np.exp(-((x - 25) ** 2 + (y - 25) ** 2) / 200.) if shape == 'peak' else np.full((51, 51), float(top_m))
        folder = ws / 'downloads' / 'city' / 'elevation'
        folder.mkdir(parents=True)
        # The service sends the north row first; reduce.py turns it over.
        Image.fromarray(np.flipud(a).astype(np.float32)).save(folder / 'x0_y0.tif')
        return ws, np.rint((a.astype(np.float32).astype(np.float64) - 20) * 100)

    def run_code(self, args, ws):
        env = {**os.environ, 'CITYBUILD_WORKSPACE': str(ws)}
        return subprocess.run([sys.executable, '-B', *args], cwd=str(CITYNEXT), env=env, capture_output=True, text=True, check=True).stdout

    def prepare_elevation(self, ws):
        subprocess.run([sys.executable, '-m', 'citybuild', '-w', str(ws), 'prepare', '--only', 'elevation'], capture_output=True, text=True, check=True)
        return np.load(ws / 'data' / 'elevation-cm.npy'), json.loads((ws / 'data' / 'elevation.json').read_text())

    def test_a_city_within_int16_is_stored_as_before(self):
        with tempfile.TemporaryDirectory() as d:
            ws, expected = self.workspace(d, 300)
            grid, meta = self.prepare_elevation(ws)
            self.assertEqual(grid.dtype, np.dtype('<i2'))
            self.assertEqual(meta['dtype'], 'little-endian int16')
            self.assertTrue(np.array_equal(grid, expected))
            # --only elevation leaves the tile data alone.
            self.assertFalse((ws / 'data' / 'Tiles').exists())

    def test_high_ground_is_kept(self):
        with tempfile.TemporaryDirectory() as d:
            ws, expected = self.workspace(d, 580)
            grid, meta = self.prepare_elevation(ws)
            self.assertEqual(grid.dtype, np.dtype('<i4'))
            self.assertEqual(meta['dtype'], 'little-endian int32')
            self.assertEqual(int((grid == -32768).sum()), 0)
            self.assertEqual(int(grid.max()), 56000)
            self.assertTrue(np.array_equal(grid, expected))

    def lidar_ground(self, top_m, ground_m):
        """A level plateau at top_m; the survey sees open ground at ground_m (both metres over sea level)."""
        with tempfile.TemporaryDirectory() as d:
            ws, _ = self.workspace(d, top_m, 'level')
            self.prepare_elevation(ws)
            (ws / 'data' / 'coverage.geojson').write_text(json.dumps({'type': 'FeatureCollection', 'features': [
                {'type': 'Feature', 'properties': {}, 'geometry': {'type': 'Polygon', 'coordinates': [[[-50, -50], [150, -50], [150, 150], [-50, 150], [-50, -50]]]}}]}))
            lidar = ws / 'downloads' / 'lidar'
            lidar.mkdir(parents=True)
            dtm = np.full((130, 130), ground_m - 20.)
            np.savez(lidar / 'grid3-ep000_np000-d8.npz', dsm=dtm, dtm=dtm, box=np.array([-10., -10., 120., 120.]))
            self.run_code(['lidar_ground.py'], ws)
            grid = np.load(ws / 'data' / 'elevation-cm.npy')
            return grid, json.loads((ws / 'data' / 'elevation.json').read_text()), np.load(ws / 'data' / 'elevation-cm.service.npy')

    def test_lidar_ground_above_int16_moves_the_grid_to_int32(self):
        grid, meta, service = self.lidar_ground(347, 348)
        self.assertEqual(service.dtype, np.dtype('<i2'))
        self.assertEqual(grid.dtype, np.dtype('<i4'))
        self.assertEqual(meta['dtype'], 'little-endian int32')
        self.assertEqual(int(grid.min()), 32800)
        self.assertEqual(meta['lidar_ground']['samples_replaced'], 51 * 51)

    def test_lidar_ground_within_int16_stays_int16(self):
        grid, meta, service = self.lidar_ground(345, 346)
        self.assertEqual(grid.dtype, np.dtype('<i2'))
        self.assertEqual(meta['dtype'], 'little-endian int16')
        self.assertEqual(int(grid.min()), 32600)

    def test_tile_keys_see_heights_not_storage(self):
        with tempfile.TemporaryDirectory() as d:
            ws, _ = self.workspace(d, 300)
            code = '\n'.join([
                'import hashlib, numpy as np, a3_cache as K',
                'a = np.array([[0, 100], [32767, -32768]], dtype="<i2"); b = np.array([[0, 100], [32768, -32768]], dtype="<i4")',
                'print(K.heights(a) == hashlib.sha256(a.tobytes()).hexdigest(), K.heights(a.astype("<i4")) == K.heights(a),',
                '      K.heights(b) != K.heights(a), K.heights(np.zeros((0, 3), "<i4")) == K.heights(np.zeros((0, 3), "<i2")))'])
            self.assertEqual(self.run_code(['-c', code], ws).strip(), 'True True True True')


if __name__ == '__main__':
    unittest.main()

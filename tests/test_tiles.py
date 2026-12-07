"""City tile engine pieces on synthetic data: no network, no Blender, no downloaded data."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from citybuild import config as C

ENGINE = Path(__file__).resolve().parents[1] / 'citybuild' / 'engine'


class Tiles(unittest.TestCase):
    def run_code(self, code, ws):
        env = {**os.environ, 'CITYBUILD_WORKSPACE': str(ws)}
        return subprocess.run([sys.executable, '-B', '-c', code], cwd=str(ENGINE / 'citynext'), env=env, capture_output=True, text=True, check=True).stdout

    def workspace(self, d):
        ws = Path(d)
        (ws / 'citybuild.json').write_text(json.dumps(C.load_city('east-bay')))
        return ws

    def package(self, ws, road_material):
        """A 500 m tile with one 20 x 20 m road square of road_material and a painted stripe on it."""
        out = ws / 'out'
        code = '\n'.join([
            'import sys, json', 'sys.path.insert(0, ".")', 'from pathlib import Path', 'from mesh import Mesh',
            f'folder = Path(r"{out}") / "ep000_np000"; folder.mkdir(parents=True)',
            'b = (0., 0., 500., 500.); o = (0., 0., 0.); meshes = {}',
            'road = Mesh("transport", b, o); paint = Mesh("markings", b, o)',
            f'road.triangle([[100, 100, 5], [120, 100, 5], [120, 120, 5]], "{road_material}"); road.triangle([[100, 100, 5], [120, 120, 5], [100, 120, 5]], "{road_material}")',
            'paint.triangle([[105, 109, 5.002], [115, 109, 5.002], [115, 111, 5.002]], "paint_white"); paint.triangle([[105, 109, 5.002], [115, 111, 5.002], [105, 111, 5.002]], "paint_white")',
            'meshes["transport"] = road.write(folder / "transport.glb.gz"); meshes["markings"] = paint.write(folder / "markings.glb.gz")',
            'm = {"tile": "ep000_np000", "bounds_enu_m": list(b), "origin_enu_m": list(o), "empty_reason": None, "generator_sha256": "test",',
            '     "near_roles": ["transport", "markings"], "files": ["markings.glb.gz", "transport.glb.gz"],',
            '     "stats": {"meshes": meshes, "near_triangles": sum(v["triangles"] for v in meshes.values())}}',
            '(folder / "manifest.json").write_text(json.dumps(m))',
            'from drape_markings import project', 'r = project("ep000_np000", folder.parent); m = json.loads((folder / "manifest.json").read_text())',
            'print(json.dumps({"result": r, "roles": m["near_roles"], "files": m["files"], "meshes": sorted(m["stats"]["meshes"]), "near": m["stats"]["near_triangles"],',
            '                  "paint_file": (folder / "markings.glb.gz").exists(), "projection": m["marking_projection"]}))'])
        return json.loads(self.run_code(code, ws).strip().splitlines()[-1])

    def test_paint_on_pavement_is_projected(self):
        with tempfile.TemporaryDirectory() as d:
            out = self.package(self.workspace(d), 'asphalt')
            self.assertTrue(out['paint_file'])
            self.assertIn('markings', out['roles'])
            self.assertEqual(out['projection']['omitted_faces_without_transport_surface'], 0)
            self.assertGreater(out['result']['triangles'], 0)
            self.assertIsNotNone(out['projection']['output_sha256'])

    def test_paint_without_pavement_is_omitted(self):
        """A tile whose only road surface is unpaved (or whose streets lie off the land coverage) used to stop with
        'No transport top surfaces'; its paint is now left out and the empty role dropped from the package."""
        with tempfile.TemporaryDirectory() as d:
            out = self.package(self.workspace(d), 'earth')
            self.assertFalse(out['paint_file'])
            self.assertEqual(out['roles'], ['transport'])
            self.assertEqual(out['files'], ['transport.glb.gz'])
            self.assertEqual(out['meshes'], ['transport'])
            self.assertEqual(out['near'], 2)
            self.assertEqual(out['projection']['source_faces'], 2)
            self.assertEqual(out['projection']['omitted_faces_without_transport_surface'], 2)
            self.assertIsNone(out['projection']['output_sha256'])

    def test_coastline_islands_follow_the_drawing_direction(self):
        """OpenStreetMap draws the coastline with land on its left: a counter-clockwise ring is an island, a clockwise
        one encloses water, and pieces touching the frame are left to the land seed."""
        with tempfile.TemporaryDirectory() as d:
            ws = self.workspace(d)
            code = '\n'.join([
                'import sys', 'sys.path.insert(0, ".")', 'import reduce as R',
                'from shapely.geometry import box, LineString, Point', 'from shapely.ops import polygonize, unary_union',
                'frame = box(0, 0, 100, 100)',
                'shore = [[(100, 40), (0, 40)], [(60, 60), (70, 60), (70, 70), (60, 70), (60, 60)], [(20, 60), (20, 70), (30, 70), (30, 60), (20, 60)]]',
                'pieces = list(polygonize(unary_union([frame.boundary] + [LineString(s) for s in shore])))',
                'mainland = next(g for g in pieces if g.covers(Point(50, 10)))',
                'found = R.coastline_islands(pieces, shore, frame, mainland)',
                'print(len(pieces), len(found), [round(g.area) for g in found], [g.centroid.coords[0] for g in found])'])
            out = self.run_code(code, ws).strip().splitlines()[-1]
            self.assertEqual(out, '4 1 [100] [(65.0, 65.0)]')


if __name__ == '__main__':
    unittest.main()

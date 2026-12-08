"""Interior packages on synthetic data: no network, no Blender (docs/interiors.md)."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1] / 'citybuild' / 'engine'


def run(code, ws):
    env = {**os.environ, 'CITYBUILD_WORKSPACE': str(ws)}
    return subprocess.run([sys.executable, '-B', '-c', code], cwd=str(ENGINE / 'interiors'), env=env, capture_output=True, text=True, check=True).stdout


class Interiors(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.ws = Path(self.d.name)
        (self.ws / 'citybuild.json').write_text((ENGINE.parent / 'cities' / 'san-francisco.json').read_text())

    def tearDown(self):
        self.d.cleanup()

    def test_levels_and_heights(self):
        """OSM level values, and floor heights from a measured plaza and the mapped stairs below it (Powell's numbers)."""
        code = ('import sys;sys.path.insert(0,".");import indoor,build,json\n'
                'from shapely.geometry import LineString\n'
                'print(json.dumps([indoor.levels("-1;-0.9;0"),indoor.levels("0-2"),indoor.levels("-2;-1")]))\n'
                'C=lambda lv,L,n=None,esc=False:{"levels":lv,"geometry":LineString([(0,0),(L,0)]),"tags":{**({"step_count":str(n)} if n else {}),**({"conveying":"yes"} if esc else {})}}\n'
                'z,r=build.level_heights([-0.9,-1.,-2.,-3.],[C([-1.,-0.9],4.2,8),C([-2.,-1.],9.2),C([-2.,-1.],9.2,esc=True),C([-3.,-2.],18.4,62)],{-0.9:-14.11})\n'
                'print(json.dumps({str(k):round(v,2) for k,v in sorted(z.items())}))')
        lv, z = run(code, self.ws).strip().split('\n')
        self.assertEqual(json.loads(lv), [[-1.0, -0.9, 0.0], [0.0, 1.0, 2.0], [-2.0, -1.0]])
        # 8 steps x 0.17 m; 9.2 m of stairs at 0.30 m treads (31 x 0.17 m; the escalator beside them weighs less); 62 x 0.17 m.
        self.assertEqual(json.loads(z), {'-3.0': -31.28, '-2.0': -20.74, '-1.0': -15.47, '-0.9': -14.11})

    def test_a_small_station(self):
        """A concourse with a room, a platform below, stairs between them and from the street: walls, a rule door, every
        space reachable for the cat, stairs within its step, and a ground opening only at the street stairs."""
        code = '''import sys;sys.path.insert(0,".")
import json, numpy as np, build, reach
from shapely.geometry import box, LineString, Point
S = lambda osm, lv, kind, g, access=None: {"osm": osm, "levels": [lv], "geometry": g, "kind": kind, "tags": {"access": access} if access else {}}
C = lambda osm, lv, line, inc, n=None: {"osm": osm, "levels": lv, "geometry": LineString(line), "tags": {"highway": "steps", "incline": inc, **({"step_count": str(n)} if n else {})}}
d = {"spaces": [S("way/1", -1., "corridor", box(0, 0, 40, 6)), S("way/2", -1., "room", box(0, 6, 8, 12)), S("way/3", -2., "platform", box(0, 0, 40, 6))],
     "barriers": [], "openings": [], "fittings": [], "tracks": [], "open": [],
     "connectors": [C("way/4", [-2., -1.], [(10, 3), (16, 3)], "down", 20), C("way/5", [-1., 0.], [(38, 3), (32, 3)], "down")]}
class H:
    def __call__(self, x, y): return np.zeros(np.shape(x)) if np.ndim(x) else 0.
it = build.Interior("way/9", box(-5, -5, 45, 15), d, H(), {"kind": "none"}); it.rules, it.palette = build.RULES, build.PALETTE
it.levels(); it.spaces(); it.tracks(); it.connectors(); it.build_connectors(); it.landings(); it.build_lifts()
it.find_entries(); it.street_entries(); it.build_levels(); it.fittings()
v, area, pieces = reach.check(it, build.RULES["cat"])
doors = [f for f in it.features if f["properties"].get("feature") == "opening"]
print(json.dumps({"z": {str(k): round(x, 2) for k, x in sorted(it.z.items())}, "reach": v["reachable_spaces"], "stairs_ok": v["stairs_ok"],
                  "max_riser": v["max_riser_m"], "doors": len(doors), "cuts": [f["properties"]["kind"] for f in it.cuts],
                  "entries": [e["kind"] for es in it.entry_points.values() for e in es], "walls": it.visual.triangles() > 100}))'''
        out = json.loads(run(code, self.ws).strip().split('\n')[-1])
        self.assertEqual(out['z'], {'-2.0': -6.8, '-1.0': -3.4, '0.0': 0.0})   # the street stairs' 6 m at 0.30 m treads, then 20 x 0.17 m
        self.assertEqual(out['reach'], '3/3')
        self.assertTrue(out['stairs_ok'])
        self.assertLessEqual(out['max_riser'], .175)
        self.assertEqual(out['doors'], 1)                     # the room's door onto the corridor
        self.assertEqual(out['cuts'], ['ground_opening'])     # only the street stairs cut the ground
        self.assertEqual(out['entries'], ['street_stair'])
        self.assertTrue(out['walls'])

    def test_an_island_platform_opens_onto_its_trackways(self):
        """An island platform mapped as two halves, a heavy-metro track on each side and a stair from the street: the
        platform's edges are open (no wall within the trackbed), each trackbed ends in a tunnel mouth at both ends,
        one row of columns stands on the island's centre line, the stair has solid sides and a guarded street opening,
        and the fit-out comes with its materials (rails, third rail and cover board, beams, glowing diffusers)."""
        code = '''import sys;sys.path.insert(0,".")
import json, numpy as np, build, reach
from shapely.geometry import box, LineString, Point
S = lambda osm, lv, kind, g: {"osm": osm, "levels": [lv], "geometry": g, "kind": kind, "tags": {}}
T = lambda osm, y: {"osm": osm, "levels": [-1.], "geometry": LineString([(-20, y), (100, y)]), "tags": {"railway": "subway"}}
d = {"spaces": [S("way/1", -1., "platform", box(0, 0, 80, 4.5)), S("way/2", -1., "platform", box(0, 4.5, 80, 9))],
     "barriers": [], "openings": [], "fittings": [], "open": [], "tracks": [T("way/3", -1.6), T("way/4", 10.6)],
     "connectors": [{"osm": "way/5", "levels": [-1., 0.], "geometry": LineString([(70, 4.5), (52, 4.5)]), "tags": {"highway": "steps", "incline": "down", "step_count": "40"}}]}
class H:
    def __call__(self, x, y): return np.zeros(np.shape(x)) if np.ndim(x) else 0.
it = build.Interior("way/9", box(-25, -10, 105, 20), d, H(), {"kind": "none"}); it.rules, it.palette = build.RULES, build.PALETTE
it.levels(); it.spaces(); it.tracks(); it.connectors(); it.build_connectors(); it.landings(); it.build_lifts()
it.find_entries(); it.street_entries(); it.build_levels(); it.fittings()
v, area, pieces = reach.check(it, build.RULES["cat"])
plat = box(0, 0, 80, 9)
edge = LineString([(5, 0), (75, 0)])
wall = it.obstacles[-1.][0]
cols = [f["geometry"]["coordinates"] for f in it.features if f["properties"].get("feature") == "column"]
print(json.dumps({"reach": v["reachable_spaces"], "not_joined": v["connectors_not_joined"], "entries": [v["entries_joined"], v["entries"]],
                  "edge_to_wall": round(wall.distance(edge), 2), "beds": len(it.trackbeds[-1.]),
                  "mouths": len(it.tunnel_ends[-1.]), "columns": len(cols), "column_y": sorted({round(c[1], 1) for c in cols}),
                  "materials": sorted(it.visual.parts), "street_cut": [round(x, 1) for x in __import__("shapely").geometry.shape(it.cuts[0]["geometry"]).bounds],
                  "glow": it.palette["diffuser"][3]}))'''
        out = json.loads(run(code, self.ws).strip().split('\n')[-1])
        self.assertEqual(out['reach'], '2/2')
        self.assertEqual((out['not_joined'], out['entries'][0]), ([], out['entries'][1]))
        self.assertGreater(out['edge_to_wall'], 2.0)                 # the trackbed, not a wall, lies off the platform edge
        self.assertEqual((out['beds'], out['mouths']), (2, 4))
        self.assertEqual(out['column_y'], [4.5])                      # one row on the island's centre line
        self.assertGreaterEqual(out['columns'], 5)
        for m in ('rail', 'third_rail', 'cover_board', 'tunnel', 'beam', 'column', 'diffuser', 'handrail_metal', 'nosing', 'parapet', 'tactile', 'rubbing_strip'):
            self.assertIn(m, out['materials'])
        # The ground opens over the stair's open run only (its top at x = 70; its foot at 52 lies under the street).
        self.assertGreater(out['street_cut'][0], 60.)
        self.assertAlmostEqual(out['street_cut'][2], 70.35, places=1)
        self.assertEqual(out['glow'], 1.0)


if __name__ == '__main__':
    unittest.main()

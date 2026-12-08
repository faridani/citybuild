"""Interior packages on synthetic data: no network, no Blender (docs/interiors.md)."""
import importlib.util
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

    @unittest.skipUnless(importlib.util.find_spec('osmium'), 'pyosmium (pip install osmium) reads extracts')
    def test_indoor_mapping_from_a_local_extract(self):
        """A small .osm.pbf instead of Overpass: one pass writes the indoor elements of the workspace's bounds per tile;
        the building's outline and the elements in its box come from the tiles, in Overpass's shape, and parse as an
        Overpass answer would. Untagged ways, roads and anything outside the bounds stay out; a second source reuses
        the tiles."""
        pbf = self.ws / 'test.osm.pbf'
        code = f'''import sys;sys.path.insert(0,".")
import json, osmium, indoor, osm_local
from common import ll
from pathlib import Path
w = osmium.SimpleWriter(r"{pbf}")
pts = {{1: (0, 0), 2: (40, 0), 3: (40, 30), 4: (0, 30), 5: (5, 5), 6: (15, 5), 7: (15, 12), 8: (5, 12), 9: (5, 15), 10: (35, 15), 11: (35, 22),
        12: (5, 22), 15: (20, 25), 16: (28, 25), 17: (60, 60), 18: (90, 60), 20: (50000, 0), 21: (50040, 0), 22: (50040, 30), 23: (50000, 30)}}
tags = {{13: {{"door": "hinged", "level": "-1"}}, 14: {{"entrance": "main"}}}}
for i in sorted(list(pts) + [13, 14]):
    x, y = pts.get(i, {{13: (15, 8), 14: (0, 15)}}.get(i))
    w.add_node(osmium.osm.mutable.Node(id=i, location=osmium.osm.Location(*ll(x, y)), tags=tags.get(i, {{}})))
for i, nodes, t in ((100, [1, 2, 3, 4, 1], {{"building": "yes", "name": "a station"}}), (101, [5, 6, 7, 8, 5], {{"indoor": "room", "level": "-1"}}),
                    (102, [9, 10, 11, 12, 9], {{}}), (103, [15, 16], {{"highway": "steps", "level": "0;-1"}}), (104, [17, 18], {{"highway": "residential"}}),
                    (105, [20, 21, 22, 23, 20], {{"building": "yes"}})):
    w.add_way(osmium.osm.mutable.Way(id=i, nodes=nodes, tags=t))
w.add_relation(osmium.osm.mutable.Relation(id=200, members=[("w", 102, "outer")], tags={{"type": "multipolygon", "indoor": "corridor", "level": "-1"}}))
w.close()
src = osm_local.Source([r"{pbf}"])
path, e = src.outline("way/100")
outline = indoor.geometry(e)
epath, els = src.elements("way/100", outline, indoor.PAD)
data = indoor.parse(els, outline)
tiles = sorted(osm_local.OUT.glob("*.json.gz"))
before = [t.read_bytes() for t in tiles]
again = osm_local.Source([r"{pbf}"])
corridor = next(s for s in data["spaces"] if s["osm"] == "relation/200")
print(json.dumps({{"keys": sorted(f"{{q['type']}}/{{q['id']}}" for q in els), "area": round(outline.area), "corridor": round(corridor["geometry"].area),
                  "spaces": sorted([s["osm"], s["kind"]] for s in data["spaces"]), "openings": sorted(s["osm"] for s in data["openings"]),
                  "connectors": sorted(s["osm"] for s in data["connectors"]), "elements": src.index["elements"],
                  "same": [t.read_bytes() for t in tiles] == before and again.index == src.index,
                  "receipt": json.loads(Path(str(epath) + ".request.json").read_text())["elements"], "via": src.via().startswith("Geofabrik extract test.osm.pbf")}}))'''
        out = json.loads(run(code, self.ws).strip().split('\n')[-1])
        self.assertEqual(out['keys'], ['node/13', 'node/14', 'relation/200', 'way/100', 'way/101', 'way/103'])
        self.assertEqual(out['elements'], 6)                                         # not the untagged ring, the road or the far building
        self.assertEqual(out['area'], 1200)                                          # the 40 x 30 m outline
        self.assertEqual(out['corridor'], 210)                                       # the multipolygon's ring, assembled
        self.assertEqual(out['spaces'], [['relation/200', 'corridor'], ['way/101', 'room']])
        self.assertEqual(out['openings'], ['node/13', 'node/14'])
        self.assertEqual(out['connectors'], ['way/103'])
        self.assertTrue(out['same'])                                                 # the tiles are reused, not written again
        self.assertEqual(out['receipt'], 6)
        self.assertTrue(out['via'])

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

    def test_spaces_the_map_closes(self):
        """A staff corridor (access=no) behind a mapped wall, a room reached only through it, a passage fenced off a
        platform (access=permit), and a room between the station's corridor (access=permit, but open to the station, as at
        Civic Center) and the staff corridor: the room's rule door opens onto the more open corridor, though its edge with
        the staff corridor is longer; the closed spaces are listed apart, with why, and every other space is reachable."""
        code = '''import sys;sys.path.insert(0,".")
import json, numpy as np, build, reach
from shapely.geometry import box, LineString
S = lambda osm, lv, kind, g, access=None: {"osm": osm, "levels": [lv], "geometry": g, "kind": kind, "tags": {"access": access} if access else {}}
W = lambda osm, lv, kind, line: {"osm": osm, "levels": [lv], "geometry": LineString(line), "kind": kind, "tags": {}}
C = lambda osm, lv, line, inc, n=None: {"osm": osm, "levels": lv, "geometry": LineString(line), "tags": {"highway": "steps", "incline": inc, **({"step_count": str(n)} if n else {})}}
d = {"spaces": [S("way/1", -1., "corridor", box(0, 0, 40, 6), "permit"), S("way/2", -1., "corridor", box(0, 6, 20, 30), "no"),
                S("way/3", -1., "room", box(20, 6, 26, 16)), S("way/4", -1., "room", box(0, 30, 10, 36)),
                S("way/5", -2., "platform", box(0, 0, 40, 6)), S("way/6", -2., "corridor", box(40, 0, 46, 6), "permit")],
     "barriers": [W("way/10", -1., "wall", [(0, 6), (20, 6)]), W("way/11", -2., "fence", [(40, 0), (40, 6)])],
     "openings": [], "fittings": [], "tracks": [], "open": [],
     "connectors": [C("way/7", [-2., -1.], [(10, 3), (16, 3)], "down", 20), C("way/8", [-1., 0.], [(38, 3), (32, 3)], "down")]}
class H:
    def __call__(self, x, y): return np.zeros(np.shape(x)) if np.ndim(x) else 0.
it = build.Interior("way/9", box(-5, -5, 50, 40), d, H(), {"kind": "none"}); it.rules, it.palette = build.RULES, build.PALETTE
it.levels(); it.spaces(); it.tracks(); it.connectors(); it.build_connectors(); it.landings(); it.build_lifts()
it.find_entries(); it.street_entries(); it.build_levels(); it.fittings()
v, area, pieces = reach.check(it, build.RULES["cat"])
door = [f["geometry"]["coordinates"] for f in it.features if f["properties"].get("feature") == "opening" and f["properties"].get("room") == "way/3"]
print(json.dumps({"reach": v["reachable_spaces"], "unreachable": v["unreachable"], "closed": sorted([c["space"], c["why"]] for c in v["closed"]),
                  "door": [round(x, 1) for x in door[0]]}))'''
        out = json.loads(run(code, self.ws).strip().split('\n')[-1])
        self.assertEqual(out['reach'], '3/3')                                   # the station's corridor, the room and the platform
        self.assertEqual(out['unreachable'], [])
        self.assertEqual(out['closed'], [['way/2', 'access=no'], ['way/4', 'only through closed spaces'], ['way/6', 'access=permit']])
        self.assertEqual(out['door'][1], 6.0)                                   # on the 6 m edge with the station's corridor (y = 6),
        self.assertTrue(20 < out['door'][0] < 26)                               # not the 10 m one with the staff corridor (x = 20)

    def test_a_building_with_too_little_indoor_mapping_is_skipped(self):
        """Stairs, lifts and doors but no space with a level (as at the Main Library): no package, only skipped.json
        with what the map has, and an earlier try's outputs gone; and a plan sheet never needs a level to write into
        preview/. A building whose mapped rooms are all above ground (as at the Salesforce Transit Center) is skipped
        with that reason, naming the workspace's landmark shell built from the same OSM way."""
        code = '''import sys;sys.path.insert(0,".")
import json, numpy as np, build, package
from common import OUT
from shapely.geometry import box, LineString, Point
C = lambda osm, lv, line: {"osm": osm, "levels": lv, "geometry": LineString(line), "tags": {"highway": "steps", "incline": "up"}}
d = {"spaces": [], "barriers": [], "openings": [{"osm": "node/3", "levels": [], "geometry": Point(0, 5), "tags": {"entrance": "main"}}],
     "fittings": [], "tracks": [], "open": [], "connectors": [C("way/4", [0., 1.], [(10, 3), (16, 3)])]}
class H:
    def __call__(self, x, y): return np.zeros(np.shape(x)) if np.ndim(x) else 0.
it = build.Interior("way/9", box(0, 0, 40, 20), d, H(), {"kind": "none"}); it.rules, it.palette = build.RULES, build.PALETTE
it.levels(); it.spaces()
folder = OUT / "lib-interior"
folder.mkdir(parents=True); (folder / "plan.geojson").write_text("{}"); (folder / "cuts.geojson").write_text("{}")
osm = OUT / "osm.json"; osm.write_text("{}")
doc = package.skip(it, "lib-interior", "way/9", {"building": "civic", "amenity": "library", "name": "x"}, osm, d)
package.sheet(it, {}, {}, OUT / "empty-interior")
import indoor
from common import LANDMARKS
shell = LANDMARKS / "x-osm"; shell.mkdir(parents=True)
(shell / "landmark.json").write_text(json.dumps({"sources": [{"url": "https://www.openstreetmap.org/way/9"}]}))
els = [{"type": "way", "id": 20, "tags": {"indoor": "room", "level": "2"}, "geometry": [{"lat": 37.7596 + y / 111000, "lon": -122.4269 + x / 88020}
       for x, y in ((2, 2), (8, 2), (8, 8), (2, 8), (2, 2))]},
       {"type": "node", "id": 21, "lat": 37.7596 + 5 / 111000, "lon": -122.4269 + 20 / 88020, "tags": {"indoor": "room", "level": "1"}}]
c = indoor.census(els, box(0, 0, 40, 20))
up = package.skip(it, "up-interior", "way/9", {"building": "transportation"}, osm, d, c)
print(json.dumps({"spaces": len(it.space), "files": sorted(p.name for p in folder.iterdir()), "mapped": doc["mapped"], "building": doc["building"],
                  "preview": (OUT / "empty-interior" / "preview").is_dir(), "census": c, "reason": up["reason"], "shells": up["shells"]}))'''
        out = json.loads(run(code, self.ws).strip().split('\n')[-1])
        self.assertEqual(out['spaces'], 0)
        self.assertEqual(out['files'], ['skipped.json'])                       # the earlier try's plan and cuts are gone
        self.assertEqual(out['mapped']['connectors'], 1)
        self.assertEqual(out['building'], {'amenity': 'library', 'building': 'civic'})   # tags only: no name
        self.assertTrue(out['preview'])
        self.assertEqual(out['census'], {'areas_below_ground': 0, 'areas_level_0_or_above': 1, 'areas_without_level': 0, 'points': 1,
                                         'areas_of_other_buildings': 0})
        self.assertIn('at level 0 or above', out['reason'])
        self.assertEqual(out['shells'], ['x-osm'])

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

    def test_a_hall_fitted_to_a_landmark_shell(self):
        """An 80 x 40 m shell with a 3.3 m arcade (its glass line 3.3 m inside the facade) and a low hipped roof 16.1 m
        up, a 6 m nave and three shops (one a cafe) mapped to the facade, doors on the facade line: the spaces are cut
        to the glass line; the doors move onto it with host openings 0.1 m thick, and a rule door opens where the nave
        meets it with no door near; a lantern runs down the nave's spine where the roof is at most 0.7 m under its top,
        through a roof host opening; the nave rises to the lantern's curb and the shops are low; arches carry stalls and
        a glazed front; everything is reachable and nothing stands outside the shell's reservation."""
        shell = self.ws / 'landmarks' / 'test-hall'
        shell.mkdir(parents=True)
        box = lambda x0, y0, x1, y1: {'type': 'Polygon', 'coordinates': [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]}
        (shell / 'landmark.json').write_text(json.dumps({'schema': 'landmark/1', 'reservation_footprint': box(-4, -4, 84, 44),
                                                         'authored_dimensions': {'arcade_depth_m': 3.3, 'typical_arcade_bay_spacing_m': 5.4, 'main_eave_m': 13.5, 'arch_height_m': 5.9}}))
        (shell / 'source-evidence.json').write_text(json.dumps({'footprint': box(0, 0, 80, 40), 'base_m': 2.0, 'dimensions': [{'main_roof_top_m': 16.1}]}))
        code = f'''import sys;sys.path.insert(0,".")
import json, numpy as np, shapely, build, hall, reach
from pathlib import Path
from shapely.geometry import box, Point
S = lambda osm, kind, g, **t: {{"osm": osm, "levels": [0.], "geometry": g, "kind": kind, "tags": t}}
D = lambda osm, x, y: {{"osm": osm, "levels": [0.], "geometry": Point(x, y), "tags": {{"door": "hinged"}}}}
d = {{"spaces": [S("way/1", "corridor", box(0, 17, 80, 23)), S("way/2", "room", box(0, 0, 20, 17)), S("way/3", "room", box(20, 0, 40, 17), amenity="cafe"),
                S("way/4", "room", box(0, 23, 30, 40))],
     "openings": [D("node/5", 22, .3), D("node/6", .2, 20)], "barriers": [], "fittings": [], "tracks": [], "connectors": [], "open": []}}
class H:
    def __call__(self, x, y): return np.zeros(np.shape(x)) if np.ndim(x) else 0.
host = {{"kind": "landmark", "id": "test-hall"}}
it = build.Interior("way/9", box(0, 0, 80, 40), d, H(), host); it.rules, it.palette = {{**build.RULES, "hall": hall.HALL}}, build.PALETTE
it.shell = hall.read_host(Path(r"{shell}"), host); it.beams = False
hall.prepare(it); es = hall.entries(it); hall.build(it); it.fittings()
v, area, pieces = reach.check(it, build.RULES["cat"])
res = it.shell["reservation"].buffer(.01)
V = np.concatenate([np.concatenate(vv) for vv, n, t in it.visual.parts.values() if vv])
roof = [f["properties"] for f in it.cuts if f["properties"].get("host_part") == "roof"]
rg = [shapely.geometry.shape(f["geometry"]) for f in it.cuts if f["properties"].get("host_part") == "roof"]
print(json.dumps({{"reach": v["reachable_spaces"], "entries": sorted((round(e["at"][0], 1), round(e["at"][1], 1)) for e in es),
                  "rule_doors": sum(1 for e in es if e["source"].startswith("rule")),
                  "cuts": sorted({{(f["properties"]["kind"], f["properties"]["host_part"]) for f in it.cuts}}),
                  "glass_line": sorted({{f["properties"]["wall_thickness_m"] for f in it.cuts if f["properties"]["host_part"] == "glass_line"}}),
                  "roof": [r["roof_m"] for r in roof], "roof_bounds": [[round(x, 2) for x in g.bounds] for g in rg], "frame": [r["frame_m"] for r in roof],
                  "bounds": [round(x, 2) for x in shapely.unary_union([s["geometry"] for s in it.space]).bounds],
                  "ceilings": {{s["kind"]: round(s["ceiling_m"], 3) for s in it.space}}, "outside": int((~shapely.contains_xy(res, V[:, 0], V[:, 1])).sum()),
                  "lights": sorted({{l["kind"] for l in it.lights}}), "trusses": it.truss_count,
                  "materials": sorted(it.visual.parts), "props": sorted(it.props.parts)}}))'''
        out = json.loads(run(code, self.ws).strip().split('\n')[-1])
        self.assertEqual(out['reach'], '6/6')                                     # 4 mapped, 2 rule halls for the unmapped rest
        self.assertEqual(out['bounds'], [3.3, 3.3, 76.7, 36.7])                       # cut to the glass line
        self.assertIn([22.0, 3.3], out['entries'])                                   # the facade door, on the glass line
        self.assertIn([3.3, 20.0], out['entries'])
        self.assertEqual(out['rule_doors'], 1)                                        # the nave's east end
        self.assertEqual(out['cuts'], [['host_opening', 'glass_line'], ['host_opening', 'roof']])
        self.assertEqual(out['glass_line'], [.1])
        self.assertEqual(out['frame'], [.3])
        (x0, y0, x1, y1), = out['roof_bounds']
        self.assertEqual((y0, y1), (17.5, 22.5))                                      # 5 m wide on the spine
        self.assertTrue(12.2 <= x0 < 13. and 67. < x1 <= 67.8)                        # where the roof is at most 0.7 m under its top
        lo, hi = out['roof'][0]
        self.assertEqual(hi, 18.1)                                                    # 2 + 16.1
        self.assertTrue(18.1 - .7 <= lo < hi)                                         # its hip near the ends
        self.assertEqual(out['ceilings'], {'nave': 17.2, 'room': 8.635, 'hall': 8.635})    # the curb, 0.9 m under the top; 7.0 - 0.4
        self.assertEqual(out['outside'], 0)
        self.assertEqual(out['lights'], ['pendant', 'skylight'])
        self.assertGreater(out['trusses'], 8)
        for m in ('glass', 'frame_bronze', 'pier', 'fascia', 'skylight_glass', 'steel_dark', 'arcade', 'balustrade', 'cornice', 'gallery_floor', 'hall_plaster', 'hall_ceiling',
                  'window_dark', 'floor_border', 'floor_inlay', 'timber', 'sign_blank'):
            self.assertIn(m, out['materials'])
        for m in ('counter_wood', 'crate', 'shelf', 'seat'):                          # a stall's counter and crates, shelving, cafe tables
            self.assertIn(m, out['props'])
    def test_a_glasshouse_fitted_to_a_landmark_shell(self):
        """A 70 x 18 m glasshouse shell (floor 10 m over the datum, glazed walls, gabled wings 3 to 5 m high, a centre
        14 m long under a roof 8 m up) whose lod0 the fit reads: the rotunda where the glass is 7 m or more up, wings and
        end pavilions; walks, beds, two ponds in the east wing; planting as package instances under the glass and inside
        the walls over every vertex, each kind with a smaller lod1; lamps hung from the shell; the door with a host
        opening; everything reachable, nothing outside the reservation."""
        shell = self.ws / 'landmarks' / 'test-glass'
        shell.mkdir(parents=True)
        box = lambda x0, y0, x1, y1: {'type': 'Polygon', 'coordinates': [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]}
        (shell / 'landmark.json').write_text(json.dumps({'schema': 'landmark/1', 'position_enu_m': [0, 0, 0], 'reservation_footprint': box(-40, -14, 40, 14)}))
        (shell / 'source-evidence.json').write_text(json.dumps({'origin_enu_m': [0, 0, 0], 'right_enu': [1, 0], 'along_enu': [0, 1]}))
        code = f'''import sys;sys.path.insert(0,".")
import json, numpy as np, shapely, build, glasshouse, reach, glb, instancing
from pathlib import Path
from shapely.geometry import box, Point
B = 10.
tris = {{"cons_floor": [], "glass": [], "frame": []}}
def quad(m, a, b, c, d): tris[m] += [[a, b, c], [a, c, d]]
quad("cons_floor", (-35, -9, B), (35, -9, B), (35, 9, B), (-35, 9, B))
for x0, x1 in ((-35, -7), (7, 35)):
    quad("glass", (x0, -9, B + 3), (x1, -9, B + 3), (x1, 0, B + 5), (x0, 0, B + 5))
    quad("glass", (x0, 0, B + 5), (x1, 0, B + 5), (x1, 9, B + 3), (x0, 9, B + 3))
quad("glass", (-7, -9, B + 8), (7, -9, B + 8), (7, 9, B + 8), (-7, 9, B + 8))
for x, y0, y1 in ((-35, -9, 9), (35, 9, -9)):
    quad("glass", (x, y0, B), (x, y1, B), (x, y1, B + 3), (x, y0, B + 3))
for y, x0, x1 in ((-9, -35, 35), (9, 35, -35)):
    quad("glass", (x0, y, B), (x1, y, B), (x1, y, B + 3), (x0, y, B + 3))
parts = {{}}
for m, t in tris.items():
    T = np.asarray(t, float).reshape(-1, 3, 3)
    n = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]); n = n / np.linalg.norm(n, axis=1)[:, None]
    parts[m] = (T.reshape(-1, 3), np.repeat(n, 3, axis=0), np.arange(len(T) * 3).reshape(-1, 3))
glb.write(Path(r"{shell}") / "lod0.glb.gz", parts, {{}}, (0, 0, 0))
outline = box(-35, -9, 35, 9)
D = lambda osm, x, y, **t: {{"osm": osm, "levels": [], "geometry": Point(x, y), "tags": t}}
d = {{"spaces": [], "openings": [D("node/5", 0, -9, entrance="main", door="hinged")], "barriers": [], "fittings": [], "tracks": [], "connectors": [], "open": []}}
class H:
    def __call__(self, x, y): return np.full(np.shape(x), B) if np.ndim(x) else B
host = {{"kind": "landmark", "id": "test-glass"}}
it = build.Interior("way/9", outline, d, H(), host); it.rules, it.palette = {{**build.RULES, "glasshouse": glasshouse.GLASS}}, build.PALETTE
it.shell = glasshouse.read_host(Path(r"{shell}"), host, outline); it.beams = False
glasshouse.prepare(it); es = glasshouse.entries(it); glasshouse.build(it)
v, area, pieces = reach.check(it, build.RULES["cat"])
res = it.shell["reservation"].buffer(.01)
V = np.concatenate([np.concatenate(vv) for vv, n, t in it.visual.parts.values() if vv])
IV = instancing.vertices(it)
leaves = np.concatenate([np.concatenate(vv) for m, (vv, n, t) in it.visual.parts.items() if vv and build.PALETTE[m][0] == "foliage"] + [IV])
pkg = [r for r in it.instances if r.get("library") == "package"]
used = sorted({{r["asset"] for r in pkg}})
wing = leaves[np.abs(leaves[:, 0]) > 9]
print(json.dumps({{"reach": v["reachable_spaces"], "galleries": sorted(s["name"] for s in it.space), "z": round(it.z[0.], 2),
                  "entries": len(es), "cuts": sorted({{(f["properties"]["kind"], f["properties"]["host_part"]) for f in it.cuts}}),
                  "ponds": [round(f["properties"]["area_m2"]) for f in it.features if f["properties"].get("feature") == "pond"],
                  "outside": int((~shapely.contains_xy(res, V[:, 0], V[:, 1])).sum()) + int((~shapely.contains_xy(res, IV[:, 0], IV[:, 1])).sum()),
                  "top": round(float(leaves[:, 2].max()), 2),
                  "wing_top": round(float(wing[:, 2].max()), 2) if len(wing) else None, "plants": sum(it.plant_counts.values()),
                  "street": sorted({{i["asset"] for i in it.instances if i.get("library") == "street"}}), "lamps": len(it.lights),
                  "lamp_heights": sorted({{round(l["at_enu_m"][2] - 10., 1) for l in it.lights}}),
                  "package": len(pkg), "kinds": sorted({{it.assets[a].kind for a in used}}), "fit": it.instance_fit,
                  "rows": sorted({{tuple(sorted(r)) for r in pkg}}),
                  "red_over_blue": [min(r["tint"][0] / r["tint"][2] for r in pkg), max(r["tint"][0] / r["tint"][2] for r in pkg)],
                  "lod1_smaller": all(it.assets[a].lod1.triangles() < it.assets[a].lod0.triangles() / 2 for a in used),
                  "materials": sorted(set(it.visual.parts) | {{m for a in used for m in it.assets[a].lod0.parts}})}}))'''
        out = json.loads(run(code, self.ws).strip().split('\n')[-1])
        self.assertEqual(out['galleries'], ['east-pavilion', 'east-wing', 'rotunda', 'west-pavilion', 'west-wing'])
        n = len(out['galleries'])
        self.assertEqual(out['reach'], f'{n}/{n}')
        self.assertEqual(out['z'], 10.)
        self.assertEqual(out['entries'], 1)
        self.assertEqual(out['cuts'], [['host_opening', 'door']])
        self.assertEqual(sorted(out['ponds']), [17, 34])                             # the aquatic galleries' two ponds
        self.assertEqual(out['outside'], 0)
        self.assertLessEqual(out['top'], 10. + 8. - .5 + .05)                        # under the glass, 0.5 m clear
        self.assertLessEqual(out['wing_top'], 10. + 5. - .5 + .05)                   # under the wings' ridge
        self.assertGreater(out['plants'], 100)
        self.assertIn('bench', out['street'])
        self.assertGreater(out['lamps'], 2)
        self.assertGreaterEqual(min(out['lamp_heights']), 2.1)                       # hung from the shell, none on the floor
        self.assertGreater(out['package'], 100)                                      # the planting: package instances
        self.assertTrue({'palm', 'fern', 'groundcover', 'papyrus', 'elephant_ear'} <= set(out['kinds']))
        self.assertEqual(out['rows'], [['asset', 'library', 'position_enu_m', 'scale', 'tint', 'yaw_degrees_enu']])
        self.assertEqual(out['fit']['instance_vertices_over_glass'], 0)
        self.assertEqual(out['fit']['instance_vertices_through_walls'], 0)
        self.assertEqual(out['fit']['instance_vertices_over_walks_below_2_2_m'], 0)     # visitors walk upright under the planting
        self.assertTrue(out['lod1_smaller'])                                         # each kind's lod1 under half its lod0
        lo, hi = out['red_over_blue']
        self.assertLess(lo, .7)                                                      # tints run to blue-green
        self.assertGreater(hi, 1.8)                                                  # and to yellow-green
        for m in ('path_tile', 'path_band', 'path_inlay', 'path_border', 'kerb', 'soil', 'water', 'pond_coping', 'rail_iron', 'leaf_mid', 'frond', 'lily_pad', 'staging', 'terracotta'):
            self.assertIn(m, out['materials'])

    def test_mapped_levels_fitted_to_a_landmark_shell(self):
        """A 60 x 30 m mall shell (walls rising from 11.5 m over a plinth, its glass 0.2 m behind them in rows 11.8 and
        14.9 m up, a flat roof at 17.5 m) on ground sloping north, its rooms mapped on level 1: a shop with its entrance on
        its front, a cafe, toilets, an unmarked unit, a restaurant, an area closed to the public, a sliver between two
        rooms, an indoor way running out through the west wall, a lift to a level not built, a fountain, a stair within the
        level, a shop on level 0 mapped as a point; a step-free door on the east wall and a door 1.6 m below the floor on
        the south. The floor stands at the step-free door's street; that door opens (a host opening in the shell's wall and
        plinth), the other stays closed and the way west ends at a closed door; the sliver joins a room and the concourse
        fills the rest; the shop's door is where the map puts it; ceilings stay 0.9 m under the roof; every public space is
        reachable and the closed area is listed apart; nothing stands outside the reservation and no shop's name is
        written. A package with an authored arcade is a hall's, not this fit's."""
        shell = self.ws / 'landmarks' / 'test-mall'
        shell.mkdir(parents=True)
        box_ = lambda x0, y0, x1, y1: {'type': 'Polygon', 'coordinates': [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]}
        (shell / 'landmark.json').write_text(json.dumps({'schema': 'citybuild-landmark/1', 'position_enu_m': [0, 0, 0], 'reservation_footprint': box_(-1, -1, 61, 31),
                                                         'authored_dimensions': {'note': 'none'}}))
        other = self.ws / 'landmarks' / 'test-arcade'
        other.mkdir(parents=True)
        (other / 'landmark.json').write_text(json.dumps({'authored_dimensions': {'arcade_depth_m': 3.3}}))
        code = f'''import sys;sys.path.insert(0,".")
import json, numpy as np, shapely, build, indoor, mapped, package, glb
from pathlib import Path
from shapely.geometry import Point
from common import ll, OUT
tris = {{"stone": [], "trim": [], "glass": [], "ob_roof_test": []}}
def quad(m, a, b, c, d): tris[m] += [[a, b, c], [a, c, d]]
ring = [(0, 0), (60, 0), (60, 30), (0, 30), (0, 0)]
for (x0, y0), (x1, y1) in zip(ring[:-1], ring[1:]):
    quad("trim", (x0, y0, 9.5), (x1, y1, 9.5), (x1, y1, 11.5), (x0, y0, 11.5))
    quad("stone", (x0, y0, 11.5), (x1, y1, 11.5), (x1, y1, 17.5), (x0, y0, 17.5))
    L = np.hypot(x1 - x0, y1 - y0); d = np.array([x1 - x0, y1 - y0]) / L; n = np.array([d[1], -d[0]])
    for s in np.arange(2., L - 2., 4.):
        a, b = np.array([x0, y0]) + d * s - n * .2, np.array([x0, y0]) + d * (s + 1.5) - n * .2
        for z0, z1 in ((11.8, 13.9), (14.9, 16.9)):
            quad("glass", (*a, z0), (*b, z0), (*b, z1), (*a, z1))
quad("ob_roof_test", (0, 0, 17.5), (60, 0, 17.5), (60, 30, 17.5), (0, 30, 17.5))
parts = {{}}
for m, t in tris.items():
    T = np.asarray(t, float).reshape(-1, 3, 3)
    nn = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]); nn = nn / np.linalg.norm(nn, axis=1)[:, None]
    parts[m] = (T.reshape(-1, 3), np.repeat(nn, 3, axis=0), np.arange(len(T) * 3).reshape(-1, 3))
glb.write(Path(r"{shell}") / "lod0.glb.gz", parts, {{}}, (0, 0, 0))
G = lambda pts: [dict(zip(("lon", "lat"), ll(x, y))) for x, y in pts]
B = lambda x0, y0, x1, y1: G([(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)])
W = lambda i, g, **t: {{"type": "way", "id": i, "geometry": g, "tags": t}}
N = lambda i, x, y, **t: {{"type": "node", "id": i, **dict(zip(("lon", "lat"), ll(x, y))), "tags": t}}
tags = {{"building": "yes", "shop": "mall", "name": "Test Mall"}}
els = [W(100, B(0, 0, 60, 30), **tags),
       W(101, B(.5, 18, 20, 29.5), indoor="room", level="1", shop="clothes", name="Shop A Name"),
       W(102, B(20, 18, 40, 29.5), indoor="room", level="1", amenity="cafe"),
       W(103, B(40, 22, 48, 29.5), indoor="room", level="1", amenity="toilets"),
       W(104, B(.5, .5, 30, 12), indoor="room", level="1", ref="104"),
       W(105, B(30, .5, 40, 12), indoor="yes", level="1", access="no"),
       W(106, B(48.8, 22, 59.5, 29.5), indoor="room", level="1", amenity="restaurant"),
       W(110, G([(-10, 15), (58, 15)]), highway="footway", indoor="yes", level="1"),
       W(131, B(50, 4, 53, 7), amenity="fountain", indoor="yes", level="1"),
       W(132, G([(10, 14), (10, 16)]), highway="steps", level="1", step_count="3", incline="up"),
       N(120, 60, 15, entrance="main", automatic_door="yes", wheelchair="yes"),
       N(121, 5, 0, entrance="yes", level="1"),
       N(122, 10, 18, entrance="yes", level="1"),
       N(130, 45, 5, highway="elevator", level="0;1"),
       N(133, 30, -.3, shop="gift", level="0", name="Shop B Name")]
outline = indoor.geometry(els[0])
data = indoor.parse(els, outline); data["open"] = []
class H:
    def __call__(self, x, y): return 10. + .1 * np.asarray(y, float) if np.ndim(x) else 10. + .1 * y
host = {{"kind": "landmark", "id": "test-mall"}}
it = build.Interior("way/100", outline, data, H(), host)
it.rules, it.palette, it.elements, it.building, it.osm_via = {{**build.RULES, "mall": mapped.MALL}}, build.PALETTE, els, tags, None
it.shell = mapped.read_host(Path(r"{shell}"), host, outline)
mapped.prepare(it); mapped.entries(it); mapped.build(it)
it.host = {{**host, "fit": mapped.fit_record(it)}}
osm = OUT / "osm.json"; osm.parent.mkdir(parents=True, exist_ok=True); osm.write_text(json.dumps({{"elements": els}}))
doc = package.write(it, "test-mall-interior", "way/100", tags, osm, 0.)
folder = OUT / "test-mall-interior"
text = "".join(p.read_text(encoding="utf-8") for p in sorted(folder.glob("*.json")) + [folder / "plan.geojson", folder / "cuts.geojson"])
v = doc["validation"]
sp = {{s["id"]: s for s in it.space}}
door = [f for f in it.features if f["properties"].get("feature") == "opening" and f["properties"].get("room") == "way/101"]
print(json.dumps({{"z": {{str(k): round(z, 2) for k, z in it.z.items()}}, "fit": doc["host"]["fit"], "reach": v["reachable_spaces"], "unreachable": v["unreachable"],
                  "closed": [[c["space"], c["why"]] for c in v["closed"]], "outside": v["outside_host_vertices"],
                  "uses": {{k: s["use"] for k, s in sp.items() if not k.startswith("rule/")}}, "concourse": sum(1 for k in sp if k.startswith("rule/concourse")),
                  "sliver_joined": any(s["geometry"].buffer(.01).contains(Point(48.4, 25)) for s in it.space),
                  "cuts": [[f["properties"]["kind"], f["properties"]["host_part"], f["properties"]["sill_m"], f["properties"]["top_m"], f["properties"]["source"]] for f in it.cuts],
                  "entries": [e["id"] for e in doc["entries"]], "door_source": [f["properties"]["source"] for f in door],
                  "door_at": [[round(c, 1) for c in f["geometry"]["coordinates"]] for f in door],
                  "ceilings": sorted({{round(s["ceiling_m"], 2) for s in it.space}}), "notes": it.notes, "names": [n for n in ("Shop A Name", "Shop B Name") if n in text],
                  "materials": sorted(it.visual.parts), "props": sorted(it.props.parts), "benches": sum(1 for i in it.instances if i["asset"] == "bench"),
                  "applies": [mapped.applies(Path(r"{shell}")), mapped.applies(Path(r"{other}"))], "levels": [l["name"] for l in doc["levels"]], "street": doc["street_m"]}}))'''
        out = json.loads(run(code, self.ws).strip().split('\n')[-1])
        self.assertEqual(out['z'], {'1.0': 11.5})                                     # the street at the step-free door: 10 + 0.1 * 15
        self.assertEqual(out['street'], 11.5)
        self.assertEqual(out['levels'], ['street level'])
        self.assertEqual(out['fit']['kind'], 'mapped_levels')
        self.assertEqual(out['fit']['facade_base_m'], 11.5)
        self.assertEqual(out['fit']['roof_m'], 17.5)
        self.assertEqual(out['fit']['window_rows_m'], [11.8, 14.9])
        self.assertEqual([d['source'] for d in out['fit']['doors_closed']], ['node/121'])   # its street is 1.6 m below the floor
        self.assertEqual(out['fit']['neighbour_doors'], ['way/110'])
        self.assertEqual(out['entries'], ['node-120'])
        self.assertEqual(out['cuts'], [['host_opening', 'door', 11.5, 14.2, 'node/120']])
        self.assertEqual(out['uses'], {'way/101': 'shop', 'way/102': 'food', 'way/103': 'toilets', 'way/104': 'shop', 'way/105': 'closed', 'way/106': 'food'})
        self.assertEqual(out['concourse'], 1)
        self.assertTrue(out['sliver_joined'])                                         # the 0.8 m gap between two rooms went to one of them
        self.assertEqual(out['reach'], '6/6')                                         # five rooms and the concourse
        self.assertEqual(out['unreachable'], [])
        self.assertEqual(out['closed'], [['way/105', 'access=no']])
        self.assertEqual(out['door_at'], [[10.0, 18.0]])                              # the shop's door at its mapped entrance
        self.assertEqual(out['door_source'], ['the mapped entrance on its front'])
        self.assertEqual(out['ceilings'], [15.1, 16.0])                               # rooms 3.6 m up; the concourse 4.5 m (0.9 m under the roof: 16.6)
        self.assertEqual(out['outside'], 0)
        self.assertEqual(out['names'], [])
        self.assertGreater(out['benches'], 0)
        self.assertTrue(any('level 0: 1 places mapped as points only' in n for n in out['notes']))
        self.assertTrue(any('stairs left out' in n and 'way/132' in n for n in out['notes']))
        for m in ('glass', 'frame_bronze', 'shop_base', 'shop_fascia', 'sign_blank', 'wall_plaster', 'wall_base', 'ceiling', 'floor_terrazzo', 'shop_floor',
                  'pond_coping', 'water', 'luminaire', 'diffuser'):
            self.assertIn(m, out['materials'])
        for m in ('shelf', 'counter_wood', 'seat'):
            self.assertIn(m, out['props'])
        self.assertEqual(out['applies'], [True, False])

if __name__ == '__main__':
    unittest.main()

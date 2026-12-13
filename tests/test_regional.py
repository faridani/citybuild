"""Regional engine pieces on synthetic data: no network, no Blender."""
import gzip
import importlib.util
import json
import os
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

ENGINE = Path(__file__).resolve().parents[1] / 'citybuild' / 'engine'


class Regional(unittest.TestCase):
    def run_code(self, code, ws):
        env = {**os.environ, 'CITYBUILD_WORKSPACE': str(ws)}
        return subprocess.run([sys.executable, '-c', code], cwd=str(ENGINE / 'regional'), env=env, capture_output=True, text=True, check=True).stdout

    def test_select_keeps_edges_and_detail(self):
        with tempfile.TemporaryDirectory() as d:
            ws = Path(d)
            (ws / 'citybuild.json').write_text(json.dumps(json.loads((ENGINE.parent / 'cities' / 'tahoe-yosemite.json').read_text())))
            code = ('import sys;sys.path.insert(0,".");import numpy as np,chunk;'
                    'z=np.zeros((513,513));z[200:220,300:320]=50.;k=chunk.select(z,1.5,2);'
                    'print(int(k[0].sum()),int(k[:,0].sum()),int(k[200:220,300:320].sum()),int(k.sum()))')
            edge_row, edge_col, bump, total = map(int, self.run_code(code, ws).split())
            self.assertEqual(edge_row, 257)          # every second point on the edge
            self.assertEqual(edge_col, 257)
            self.assertGreater(bump, 0)              # the 50 m block is kept
            self.assertLess(total, 513 * 513 // 20)  # flat ground is not

    @unittest.skipUnless(__import__('importlib').util.find_spec('osmium'), 'pyosmium (pip install osmium) not installed')
    def test_osm_extract_writes_each_chunk_its_ways(self):
        """A local extract (here a small .osm file through file://) gives each chunk the highway ways whose box meets it
        widened by 50 m, in Overpass's shape, once each, and chunk.osm reads them without the network."""
        with tempfile.TemporaryDirectory() as d:
            ws = Path(d)
            (ws / 'tiny.osm').write_text(
                '<?xml version="1.0" encoding="UTF-8"?><osm version="0.6" generator="test">'
                '<node id="1" lat="37.7400" lon="-119.6000" version="1"/><node id="2" lat="37.7450" lon="-119.5950" version="1"/>'
                '<node id="3" lat="39.0000" lon="-120.0000" version="1"/><node id="4" lat="39.0100" lon="-120.0100" version="1"/>'
                '<node id="5" lat="37.7410" lon="-119.6010" version="1"/><node id="6" lat="37.7420" lon="-119.6020" version="1"/>'
                '<way id="10" version="1"><nd ref="1"/><nd ref="2"/><tag k="highway" v="path"/><tag k="surface" v="dirt"/></way>'
                '<way id="11" version="1"><nd ref="3"/><nd ref="4"/><tag k="highway" v="track"/></way>'
                '<way id="12" version="1"><nd ref="5"/><nd ref="6"/><tag k="building" v="yes"/></way></osm>', encoding='utf-8')
            cfg = json.loads((ENGINE.parent / 'cities' / 'tahoe-yosemite.json').read_text())
            url = (ws / 'tiny.osm').as_uri()
            cfg['sources']['osm']['extracts'] = [url, url]           # the same way twice is kept once
            (ws / 'citybuild.json').write_text(json.dumps(cfg))
            env = {**os.environ, 'CITYBUILD_WORKSPACE': str(ws)}
            subprocess.run([sys.executable, '-B', str(ENGINE / 'regional' / 'osm_extract.py'), '--chunks', 'rep062_nm001,rep063_nm001'],
                           cwd=str(ENGINE / 'regional'), env=env, check=True, capture_output=True, text=True)
            out = ws / 'downloads' / 'region' / 'osm-local'
            here = json.loads((out / 'rep062_nm001.json').read_text())['elements']
            self.assertEqual([(w['id'], w['tags']['highway']) for w in here], [(10, 'path')])
            self.assertEqual(here[0]['geometry'][0], {'lat': 37.74, 'lon': -119.6})
            self.assertEqual(json.loads((out / 'rep063_nm001.json').read_text())['elements'], [])
            receipt = json.loads((out / 'rep062_nm001.json.request.json').read_text())
            self.assertEqual((receipt['ways'], receipt['extracts'][0]['url'], receipt['box_m']), (1, url, [248000, -4000, 252000, 0]))
            code = 'import sys;sys.path.insert(0,".");import chunk;print([w["id"] for w in chunk.osm("rep062_nm001",chunk.chunk_box("rep062_nm001"))])'
            self.assertEqual(self.run_code(code, ws).strip(), '[10]')

    def test_a_bridge_in_pieces_is_graded_as_one(self):
        """A bridge mapped as three ways end to end (the third more than 50 m beyond the chunk), a ramp forking from it
        mid-span with a lower id, approach roads at both ends: each piece the chunk gets carries the whole bridge's ends
        and how much of it lies beyond the piece's nodes (along the same road: the ramp is a bridge of its own), so its
        deck grades on the whole bridge's line; files of the older format are written again, current ones are kept."""
        with tempfile.TemporaryDirectory() as d:
            ws = Path(d)
            nodes = {1: (37.74, -119.61), 2: (37.74, -119.6), 3: (37.74, -119.58), 4: (37.74, -119.54), 5: (37.745, -119.58), 6: (37.74, -119.49),
                     7: (37.74, -119.5)}
            ways = [(20, [1, 2], {'highway': 'primary', 'ref': 'CA 1'}), (21, [2, 3], {'highway': 'primary', 'ref': 'CA 1', 'bridge': 'yes'}),
                    (22, [3, 5], {'highway': 'primary_link', 'bridge': 'yes'}), (23, [3, 4], {'highway': 'primary', 'ref': 'CA 1', 'bridge': 'yes'}),
                    (25, [4, 7], {'highway': 'primary', 'ref': 'CA 1', 'bridge': 'viaduct'}), (26, [7, 6], {'highway': 'primary', 'ref': 'CA 1'})]
            xml = ''.join(f'<node id="{k}" lat="{a}" lon="{b}" version="1"/>' for k, (a, b) in nodes.items())
            xml += ''.join(f'<way id="{w}" version="1">' + ''.join(f'<nd ref="{n}"/>' for n in ns) + ''.join(f'<tag k="{k}" v="{v}"/>' for k, v in t.items())
                           + '</way>' for w, ns, t in ways)
            (ws / 'bridge.osm').write_text(f'<?xml version="1.0" encoding="UTF-8"?><osm version="0.6" generator="test">{xml}</osm>', encoding='utf-8')
            cfg = json.loads((ENGINE.parent / 'cities' / 'tahoe-yosemite.json').read_text())
            cfg['sources']['osm']['extracts'] = [(ws / 'bridge.osm').as_uri()]
            (ws / 'citybuild.json').write_text(json.dumps(cfg))
            env = {**os.environ, 'CITYBUILD_WORKSPACE': str(ws)}
            extract = lambda: subprocess.run([sys.executable, '-B', str(ENGINE / 'regional' / 'osm_extract.py'), '--chunks', 'rep062_nm001'],
                                             cwd=str(ENGINE / 'regional'), env=env, check=True, capture_output=True, text=True).stdout
            extract()
            out = ws / 'downloads' / 'region' / 'osm-local'
            got = {w['id']: w.get('bridge_chain') for w in json.loads((out / 'rep062_nm001.json').read_text())['elements']}
            self.assertEqual(sorted(got), [20, 21, 22, 23])                        # 25 lies beyond the chunk's 50 m
            ends = [[37.74, -119.6], [37.74, -119.5]]                              # the whole bridge, 25's far end included
            self.assertEqual(got[21]['ends'], ends)
            self.assertEqual(got[23]['ends'], ends)
            span = lambda a, b: round((b - a) * 88020., 2)
            self.assertEqual((got[21]['before_m'], got[21]['after_m']), (0., round(span(-119.58, -119.54) + span(-119.54, -119.5), 2)))
            self.assertEqual((got[23]['before_m'], got[23]['after_m']), (span(-119.6, -119.58), span(-119.54, -119.5)))
            self.assertIsNone(got[20])                                              # not a bridge
            self.assertEqual(got[22]['ends'], [[37.74, -119.58], [37.745, -119.58]])  # the ramp: from where it leaves
            receipt = out / 'rep062_nm001.json.request.json'
            self.assertEqual(json.loads(receipt.read_text())['format'], 2)
            self.assertIn('already written', extract())                             # current: kept
            r = json.loads(receipt.read_text()); r.pop('format'); receipt.write_text(json.dumps(r))
            self.assertIn('1 chunks written', extract())                           # an older file: written again
            code = ('import sys;sys.path.insert(0,".");import numpy as np,chunk,json\n'
                    'from shapely.geometry import LineString\n'
                    'S=chunk.SEA\n'
                    'f=chunk.bridge_deck(LineString([(0,0),(1000,0)]),S+40.,S,lambda x,y:np.full(len(np.atleast_1d(x)),S-30.),1000.,2000.)\n'
                    'print(json.dumps([round(float(v)-S,2) for v in f(np.array([0.,1000.]),np.zeros(2))]))')
            self.assertEqual(json.loads(self.run_code(code, ws)), [30.0, 20.0])  # 1 to 2 km along a 4 km grade from 40 m to 0

    def test_overpass_requests_wait_for_a_machine_wide_slot(self):
        with tempfile.TemporaryDirectory() as d:
            ws = Path(d)
            (ws / 'citybuild.json').write_text(json.dumps(json.loads((ENGINE.parent / 'cities' / 'tahoe-yosemite.json').read_text())))
            code = ('import sys,threading,time;sys.path.insert(0,"..");import world;got=[]\n'
                    'def other():\n  with world.overpass_slot():got.append(time.monotonic())\n'
                    't=threading.Thread(target=other)\n'
                    'with world.overpass_slot():\n  t.start();time.sleep(1.);held=bool(got);t0=time.monotonic()\n'
                    't.join(10);print(held,bool(got),world._overpass("https://overpass-api.de/api/interpreter"),world._overpass("https://example.org/x"))')
            env = {**os.environ, 'CITYBUILD_WORKSPACE': str(ws), 'CITYBUILD_OVERPASS_SLOTS': '1'}
            out = subprocess.run([sys.executable, '-c', code], cwd=str(ENGINE / 'regional'), env=env, capture_output=True, text=True, check=True).stdout
            self.assertEqual(out.split(), ['False', 'True', 'True', 'False'])   # the second request waited for the first

    def test_a_busy_server_gets_long_jittered_retries_and_a_host_cap(self):
        """A server answering 504 twice (busy, as the 3DEP elevation service under ten requests at once) is tried again
        past the caller's two retries, with backoff, and its payload kept; a 404 fails after the caller's retries; a
        capped host takes one request at a time from this machine (a second waits); the USGS services are capped at 4
        by default and other hosts not at all."""
        with tempfile.TemporaryDirectory() as d:
            ws = Path(d)
            (ws / 'citybuild.json').write_text(json.dumps(json.loads((ENGINE.parent / 'cities' / 'tahoe-yosemite.json').read_text())))
            code = ('import os,sys,threading,time,json,http.server;sys.path.insert(0,"..");import world;from pathlib import Path\n'
                    'hits={"busy":0,"gone":0}\n'
                    'class H(http.server.BaseHTTPRequestHandler):\n'
                    '  def log_message(self,*a):pass\n'
                    '  def do_GET(self):\n'
                    '    k=self.path.strip("/");hits[k]+=1\n'
                    '    code=404 if k=="gone" else 504 if hits[k]<=2 else 200\n'
                    '    self.send_response(code);self.end_headers();self.wfile.write(b"ok" if code==200 else b"no")\n'
                    's=http.server.ThreadingHTTPServer(("127.0.0.1",0),H);threading.Thread(target=s.serve_forever,daemon=True).start()\n'
                    'host=f"127.0.0.1:{s.server_port}";os.environ["CITYBUILD_FETCH_SLOTS"]=host+"=1";base="http://"+host;world.BACKOFF_S=(.01,.05)\n'
                    'p=world.fetch(base+"/busy",Path(os.environ["CITYBUILD_WORKSPACE"])/"busy.bin",retries=2)\n'
                    'try:\n  world.fetch(base+"/gone",Path(os.environ["CITYBUILD_WORKSPACE"])/"gone.bin",retries=2,wait_cap=.01);gone="kept"\n'
                    'except Exception as e:gone=type(e).__name__+str(getattr(e,"code",""))\n'
                    'got=[]\n'
                    'def other():\n  with world.host_slot(host,1):got.append(1)\n'
                    't=threading.Thread(target=other)\n'
                    'with world.host_slot(host,world.host_slots(host)):\n  t.start();time.sleep(1.);held=bool(got)\n'
                    't.join(10)\n'
                    'print(json.dumps({"busy":[p.read_bytes().decode(),hits["busy"]],"gone":[gone,hits["gone"]],"held":held,"after":bool(got),'
                    '"caps":[world.host_slots(host),world.host_slots("elevation.nationalmap.gov"),world.host_slots("example.org")]}))')
            out = json.loads(self.run_code(code, ws).strip().split('\n')[-1])
            self.assertEqual(out['busy'], ['ok', 3])                  # two 504s, then the payload: past the caller's 2 retries
            self.assertEqual(out['gone'], ['HTTPError404', 2])        # not busy, gone: the caller's 2 tries
            self.assertFalse(out['held'])                             # the second request waited for the first's slot
            self.assertTrue(out['after'])
            self.assertEqual(out['caps'], [1, 4, None])

    @unittest.skipUnless(importlib.util.find_spec('osmium'), 'pyosmium (pip install osmium) reads extracts')
    def test_a_route_follows_its_road_across_carriageways_and_gaps(self):
        """A divided road that bends (two carriageways 30 m apart that share no node, one broken by a 1.5 km gap where
        the road runs on another's ways) and another road beside it: the route from the west end of one carriageway to
        the east end of the other keeps to the road, about 12.7 km, simplifies to its bend, and leaves the other road
        out."""
        with tempfile.TemporaryDirectory() as d:
            ws = Path(d)
            (ws / 'citybuild.json').write_text(json.dumps(json.loads((ENGINE.parent / 'cities' / 'tahoe-yosemite.json').read_text())))
            pbf = ws / 'road.osm.pbf'
            code = f'''import json, osmium, route
from common import LAT, LON, EAST, NORTH
lonlat = lambda x, y: (LON + x / EAST, LAT + y / NORTH)
latlon = lambda x, y: (LAT + y / NORTH, LON + x / EAST)
road = lambda off, x0, x1: [(x, off + (max(0, x - 6000) / 2)) for x in range(x0, x1 + 1, 500)]
chains = {{"a": road(0, 0, 12000), "b1": road(30, 0, 5000), "b2": road(30, 6500, 12000), "c": [(x, -500) for x in range(0, 12001, 1000)]}}
w = osmium.SimpleWriter(r"{pbf}")
ids, n = {{}}, 1
for k, pts in chains.items():
    ids[k] = []
    for x, y in pts:
        w.add_node(osmium.osm.mutable.Node(id=n, location=osmium.osm.Location(*lonlat(x, y)))); ids[k].append(n); n += 1
for i, (k, t) in enumerate((("a", "I 80"), ("b1", "I 80"), ("b2", "I 80;US 40"), ("c", "CA 99"))):
    w.add_way(osmium.osm.mutable.Way(id=100 + i, nodes=ids[k], tags={{"highway": "motorway", "ref": t}}))
w.close()
s, wl = latlon(-1000, -2000); n_, e = latlon(13000, 5000)
ws_ = route.ways(r"{pbf}", "I 80", "motorway", (s, wl, n_, e))
out = route.trace(ws_, latlon(0, 30), latlon(12000, 3000))
print(json.dumps(out))'''
            out = json.loads(self.run_code(code, ws).strip().split('\n')[-1])
            self.assertEqual(out['ways'], 3)                                    # the other road's ref is left out
            self.assertEqual(out['pieces'], 3)
            self.assertTrue(12.5 < out['length_km'] < 13.0, out['length_km'])   # 6 km, then 6.7 km up the bend
            self.assertEqual(len(out['route']), 3)                              # simplified to its two legs
            self.assertEqual(out['snap_m'], [0, 0])
            self.assertLess(out['max_deviation_m'], 50)

    def test_sierra_species_follow_the_forest_belts(self):
        """Review renders draw each regional tree as a Sierra species by its elevation and class: ponderosa pine and
        incense cedar low, white fir and Jeffrey pine above, red fir high, black oak for broadleaves above 900 m; the mix
        is fixed per tree; the specimen is the size nearest the tree's height and the LOD follows its distance."""
        sys.path.insert(0, str(ENGINE / 'regional'))
        try:
            import species as sp
        finally:
            sys.path.pop(0)
        rng = np.random.default_rng(7);x = rng.uniform(150000, 230000, 4000);y = rng.uniform(100000, 160000, 4000)
        def mix(elevation, cls='conifer'):
            names = sp.choose(x, y, np.full(len(x), elevation), cls);return {n: float((names == n).mean()) for n in set(names)}
        low, mid, high = mix(1100), mix(1950), mix(2700)
        self.assertGreater(low.get('ponderosa_pine', 0) + low.get('incense_cedar', 0), .6)
        self.assertNotIn('red_fir', low)
        self.assertGreater(mid.get('white_fir', 0) + mid.get('jeffrey_pine', 0), .55)
        self.assertGreater(high.get('red_fir', 0), .45)
        self.assertNotIn('ponderosa_pine', high)
        self.assertEqual(set(mix(1500, 'broadleaf')), {'california_black_oak'})
        self.assertEqual(set(mix(600, 'broadleaf')), {'coast_live_oak', 'california_black_oak'})
        self.assertAlmostEqual(mix(1500)['ponderosa_pine'], sp.conifer_shares(1500)['ponderosa_pine'], delta=.03)
        again = sp.choose(x, y, np.full(len(x), 1950.), 'conifer')
        self.assertTrue((again == sp.choose(x, y, np.full(len(x), 1950.), 'conifer')).all())        # fixed per tree
        self.assertEqual(sp.species(x[0], y[0], 1950., 'conifer'), again[0])
        self.assertEqual(list(sp.sizes([9, 15, 30, 60], {'small': 9., 'medium': 22., 'large': 38.})), ['small', 'medium', 'large', 'large'])
        self.assertEqual(list(sp.lods([50, 300, 2000])), ['lod0', 'lod1', 'lod2'])

    def test_street_library_lists_the_sierra_species(self):
        """The street library builds six Sierra species in three sizes each beside the city trees (trees.ids), each with
        an original foliage atlas and the conifers on their own architecture."""
        import ast
        tree = ast.parse((ENGINE / 'streetlib' / 'trees.py').read_text(encoding='utf8'))
        table = next(n.value for n in tree.body if isinstance(n, ast.Assign) and getattr(n.targets[0], 'id', '') == 'SPECIES')
        species = {k.value: [e.value if isinstance(e, ast.Constant) else None for e in v.elts] for k, v in zip(table.keys, table.values)}
        sierra = ['ponderosa_pine', 'jeffrey_pine', 'red_fir', 'white_fir', 'incense_cedar', 'california_black_oak']
        self.assertTrue(all(name in species for name in sierra))
        self.assertEqual(list(species)[:13], ['london_plane', 'brisbane_box', 'victorian_box', 'ficus', 'new_zealand_christmas', 'flowering_plum',
                                              'ginkgo', 'monterey_cypress', 'monterey_pine', 'coast_live_oak', 'eucalyptus', 'canary_date_palm',
                                              'mexican_fan_palm'])          # the city species keep their order, so their seeds
        heights = {name: ast.literal_eval(table.values[list(species).index(name)].elts[1]) for name in sierra}
        self.assertEqual(heights['red_fir'][2], 42)
        self.assertTrue(all(h[0] < h[1] < h[2] for h in heights.values()))
        arch = (ENGINE / 'streetlib' / 'sierra.py').read_text(encoding='utf8')
        self.assertTrue(all("'" + name + "':(" in arch for name in sierra[:5]))

    def test_glb_writer(self):
        with tempfile.TemporaryDirectory() as d:
            ws = Path(d)
            (ws / 'citybuild.json').write_text(json.dumps(json.loads((ENGINE.parent / 'cities' / 'tahoe-yosemite.json').read_text())))
            out = ws / 't.glb.gz'
            code = ('import sys;sys.path.insert(0,".");import numpy as np,glb;'
                    'v=np.array([[0,0,0],[10,0,0],[0,10,1]],float);n=np.array([[0,0,1]]*3,float);t=np.array([[0,1,2]]);'
                    f'print(glb.write(__import__("pathlib").Path(r"{out}"),{{"rg_rock":(v,n,t)}},{{"rg_rock":([.4,.4,.4],.9)}},(0,0,0)))')
            self.assertEqual(self.run_code(code, ws).strip(), '1')
            raw = gzip.decompress(out.read_bytes())
            magic, version, length = struct.unpack('<III', raw[:12])
            self.assertEqual((magic, version, length), (0x46546C67, 2, len(raw)))
            n = struct.unpack('<I', raw[12:16])[0]
            doc = json.loads(raw[20:20 + n])
            self.assertEqual(doc['materials'][0]['name'], 'rg_rock')
            self.assertEqual(doc['accessors'][0]['max'], [10.0, 1.0, 0.0])   # glTF Y up, Z south

    def workspace(self, d):
        ws = Path(d)
        (ws / 'citybuild.json').write_text(json.dumps(json.loads((ENGINE.parent / 'cities' / 'tahoe-yosemite.json').read_text())))
        return ws

    def test_glb_winding_and_texture(self):
        """A clockwise triangle with upward normals is turned to face up; a textured part embeds its image and reads
        it through TEXCOORD_1."""
        with tempfile.TemporaryDirectory() as d:
            ws = self.workspace(d)
            out = ws / 't.glb.gz'
            code = '\n'.join([
                'import sys, json, pathlib', 'sys.path.insert(0, ".")', 'import numpy as np, glb',
                'v = np.array([[0, 0, 0], [0, 10, 0], [10, 0, 0]], float); n = np.array([[0, 0, 1]] * 3, float)',
                't = np.array([[0, 1, 2]]); uv = v[:, :2] / 10',
                'print(json.dumps(glb.oriented(v, n, t).tolist()))',
                f'glb.write(pathlib.Path(r"{out}"), {{"rg_ground": (v, n, t, uv)}}, {{}}, (0, 0, 0), {{"rg_ground": (bytes([255, 216, 1, 2]), "image/jpeg")}})'])
            self.assertEqual(json.loads(self.run_code(code, ws).strip()), [[0, 2, 1]])
            raw = gzip.decompress(out.read_bytes())
            n = struct.unpack('<I', raw[12:16])[0]
            doc = json.loads(raw[20:20 + n])
            self.assertIn('TEXCOORD_1', doc['meshes'][0]['primitives'][0]['attributes'])
            self.assertEqual(doc['materials'][0]['pbrMetallicRoughness']['baseColorTexture'], {'index': 0, 'texCoord': 1})
            self.assertEqual(doc['images'][0]['mimeType'], 'image/jpeg')

    def test_ground_colour_meets_across_chunks(self):
        """The noise field is the same wherever it is computed (no seam at a chunk edge); steep ground is bare rock;
        the texture is 512 x 512 for a 513 x 513 DEM with its pad."""
        with tempfile.TemporaryDirectory() as d:
            ws = self.workspace(d)
            code = '\n'.join([
                'import sys', 'sys.path.insert(0, ".")', 'import numpy as np, chunk',
                'x = np.linspace(3990, 4010, 401); a = chunk.noise(x, 0 * x + 5., 23., 1); b = chunk.noise(x[200:], 0 * x[200:] + 5., 23., 1)',
                'print(float(np.abs(np.diff(a)).max()), float(np.abs(a[200:] - b).max()))',
                'P = chunk.PAD; n = 513 + 2 * P; z = np.zeros((n, n)); z[:, n // 2:] += np.arange(n - n // 2) * 20.',
                'evc = np.full((141, 141), 150); col, forest = chunk.ground_texture(z, P, 0., 0., 4000 / 512, evc, chunk.MARGIN)',
                'print(col.shape[0], col.shape[1], col.shape[2], int(col.min() >= 0), int(col.max() <= 1))',
                'rock = np.asarray(chunk.GROUND["rock"])',
                'print(float(np.abs(col[:, 300] - rock).max()), float(np.abs(col[:, 100] - rock).max()))'])
            out = self.run_code(code, ws).strip().splitlines()
            step, same = map(float, out[0].split())
            self.assertLess(step, .02)                 # continuous
            self.assertEqual(same, 0.)                 # the same value wherever it is computed
            self.assertEqual(out[1].split(), ['512', '512', '3', '1', '1'])
            steep, flat = map(float, out[2].split())
            self.assertLess(steep, .12)                # a 69 degree slope is granite (with streaks and shading)
            self.assertGreater(flat, .05)              # flat forest is not

    def test_views_on_the_chunks_given(self):
        """A render of Tahoe's chunks leaves Yosemite's views out and says what is off the chunks; every configured view
        lies inside the region's bounds and has its own name."""
        with tempfile.TemporaryDirectory() as d:
            ws = self.workspace(d)
            code = ('import sys,json;sys.path.insert(0,".");import views\n'
                    'F=(37.7596,-122.4269,88020.,111000.)\n'
                    'V=[{"name":"tunnel-view","from":[37.7155,-119.677],"to":[37.7459,-119.5332,1900]},'
                    '{"name":"emerald-bay","from":[38.94674,-120.09811],"to":[38.9575,-120.095,1898]},'
                    '{"name":"south-lake-tahoe","from":[38.94446,-119.9854],"to":[38.93,-120.07,2200]}]\n'
                    'B=[(200000,128000,204000,132000),(204000,128000,208000,132000),(204000,132000,208000,136000)]\n'
                    's,l=views.on_chunks(V,B,F);print(json.dumps([[v["name"] for v in s],l]))')
            shown, left = json.loads(self.run_code(code, ws))
            self.assertEqual(shown, ['emerald-bay'])
            self.assertEqual(left, [['tunnel-view', 'camera and target not on the chunks given'],
                                    ['south-lake-tahoe', 'camera not on the chunks given']])
        cfg = json.loads((ENGINE.parent / 'cities' / 'tahoe-yosemite.json').read_text())
        x0, y0, x1, y1 = cfg['world']['bounds_m']
        names = [v['name'] for v in cfg['region']['views']]
        self.assertEqual(len(names), len(set(names)))
        self.assertTrue({'taft-point', 'emerald-bay', 'tahoe-city-overlook', 'south-lake-overlook', 'heavenly-ridge'} <= set(names))
        # The region layer is a backdrop seen from afar: it is judged from overlooks only.
        self.assertEqual([v['name'] for v in cfg['region']['views'] if not v.get('overlook')], [])
        for v in cfg['region']['views']:
            for lat, lon in (v['from'][:2], v['to'][:2]):
                x, y = (lon + 122.4269) * 88020., (lat - 37.7596) * 111000.
                self.assertTrue(x0 <= x < x1 and y0 <= y < y1, v['name'])

    def test_lakes_stand_at_their_flattened_surface_and_shores_shelve(self):
        """A hydro-flattened lake at 0 m with a 3 m bank and a 12 m cliff: the water stands at the lake's own height (not
        its shore's), the bank shelves to the water within 20 m and the cliff stays; developed roads read as lawn and
        trees with grey."""
        with tempfile.TemporaryDirectory() as d:
            ws = self.workspace(d)
            code = ('import sys;sys.path.insert(0,".");import numpy as np,chunk,json\n'
                    'from shapely.geometry import box\n'
                    'n,pad,step=40,4,8.;x0=y0=0.\n'
                    'X,Y=np.meshgrid(x0+(np.arange(n+1+2*pad)-pad)*step,y0+(np.arange(n+1+2*pad)-pad)*step)\n'
                    'z=np.where(Y<150,0.,np.where(X<150,3.,12.))\n'
                    'lake=box(-100,-100,400,150)\n'
                    'H=chunk.height_at(z,x0-pad*step,y0-pad*step,step)\n'
                    'lv=chunk.lake_levels([lake],H,(x0-pad*step,y0-pad*step,x0+(n+pad)*step,y0+(n+pad)*step))\n'
                    'ze,dist=chunk.ease_shores(z,pad,x0,y0,step,lv)\n'
                    'at=lambda x,y:float(ze[int(round(y/step))+pad,int(round(x/step))+pad])\n'
                    's=chunk.cover_shares(np.array([[25]]))[:,0,0]\n'
                    'print(json.dumps({"level":round(lv[0][1],2),"bank":[at(48,152),at(48,160),at(48,176)],"cliff":at(248,160),'
                    '"under":at(48,104),"dist":[round(float(dist[int(160/step)+pad,6+pad]),1),round(float(dist[int(104/step)+pad,6+pad]),1)],'
                    '"road":{k:round(float(v),2) for k,v in zip(chunk.SHARES,s) if v}}))')
            out = json.loads(self.run_code(code, ws))
            self.assertEqual(out['level'], .05)                       # the flat lake, not the bank its shore reads
            self.assertLess(out['bank'][0], 1.2)                      # one cell (8 m) from the water the 3 m bank is down to ~1 m...
            self.assertLess(out['bank'][0], out['bank'][1])           # ...rises inland...
            self.assertEqual(out['bank'][2], 3.0)                     # ...and is untouched from 20 m
            self.assertEqual(out['cliff'], 12.0)                      # a cliff stays a cliff
            self.assertAlmostEqual(out['under'], -.25, places=2)      # ground under the lake stays under its surface
            self.assertGreater(out['dist'][0], 0)
            self.assertLess(out['dist'][1], 0)                        # signed: negative under water
            self.assertEqual(out['road'], {'forest': .25, 'herb': .35, 'developed': .4})

    def test_tidal_water_stands_at_sea_level_and_bridges_span(self):
        """Where the DEM holds the channels' beds (the Bay's and the Delta's): a bay becomes water at sea level (0 m, where
        the city tiles draw the ocean), cut to the chunk widened by 200 m; a river on a bed 5 m below sea level stands at
        sea level and one on higher ground keeps its height; a 1 km bridge between abutments 30 and 10 m up runs straight
        between them over a bed 37 m deep, keeps 1 m over a hill in its way, and 2 m over the sea when its ends are low."""
        with tempfile.TemporaryDirectory() as d:
            ws = self.workspace(d)
            code = ('import sys;sys.path.insert(0,".");import numpy as np,chunk,json\n'
                    'from shapely.geometry import box,LineString\n'
                    'S=chunk.SEA\n'
                    'sea=chunk.sea_levels([box(-5000,-5000,600,5000)],(0,0,4000,4000))\n'
                    'Hr=chunk.river_surface(lambda x,y:np.where(np.asarray(x)<0,S-5.,S+3.))\n'
                    'bed=lambda x,y:np.where((np.asarray(x)>=700)&(np.asarray(x)<=760),S+40.,S-37.)\n'
                    'line=LineString([(0,0),(1000,0)])\n'
                    'f=chunk.bridge_deck(line,S+30.,S+10.,bed)\n'
                    'low=chunk.bridge_deck(line,S-5.,S-5.,bed)\n'
                    'r=lambda v:[round(float(q)-S,2) for q in v]\n'
                    'print(json.dumps({"sea":[[round(c) for c in p.bounds] for p,lv in sea],"level":[round(lv-S,3) for p,lv in sea],'
                    '"river":r(Hr(np.array([-10.,10.]),np.array([0.,0.]))),"deck":r(f(np.array([0.,500.,730.,1000.]),np.zeros(4))),'
                    '"low":r(low(np.array([500.]),np.zeros(1)))}))')
            out = json.loads(self.run_code(code, ws))
            self.assertEqual(out['sea'], [[-200, -200, 600, 4200]])
            self.assertEqual(out['level'], [0.0])
            self.assertEqual(out['river'], [0.0, 3.0])                 # at sea level over the deep bed; on the ground above it
            self.assertEqual(out['deck'], [30.0, 20.0, 41.0, 10.0])    # abutments, a straight grade, 1 m over the hill
            self.assertEqual(out['low'], [2.0])                        # never under 2 m over the sea


if __name__ == '__main__':
    unittest.main()

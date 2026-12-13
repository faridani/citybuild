"""Smoke tests that need no network, no Blender and no downloaded data."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from citybuild import config as C
from citybuild import cli

ENGINE = Path(__file__).resolve().parents[1] / 'citybuild' / 'engine'


class Config(unittest.TestCase):
    def test_city_configs_load(self):
        cities = C.city_configs()
        self.assertIn('san-francisco', cities)
        cfg = C.load_city('san-francisco')
        self.assertEqual(cfg['world']['tile_m'], 500)
        self.assertEqual(cfg['world']['protected_square_m'], 0)

    def test_init_limits_bounds_to_whole_tiles(self):
        with tempfile.TemporaryDirectory() as d:
            ws = Path(d) / 'ws'
            cfg = C.init(ws, 'san-francisco', around=(37.7763, -122.4328, 1000))
            b = cfg['world']['bounds_m']
            self.assertTrue(all(v % 500 == 0 for v in b))
            self.assertEqual((b[2] - b[0], b[3] - b[1]), (2500, 2500))
            self.assertTrue((ws / 'citybuild.json').exists())

    def test_east_bay_continues_the_san_francisco_frame(self):
        sf, eb = C.load_city('san-francisco')['world'], C.load_city('east-bay')['world']
        for k in ('origin_lat', 'origin_lon', 'east_m_per_degree', 'north_m_per_degree', 'vertical_datum_m', 'tile_m'):
            self.assertEqual(sf[k], eb[k])
        self.assertTrue(all(v % 500 == 0 for v in eb['bounds_m']))
        with tempfile.TemporaryDirectory() as d:
            cfg = C.init(Path(d) / 'ws', 'east-bay', around=(37.8053, -122.2725, 600))
            self.assertEqual(cfg['sources']['osm']['grid'], [1, 1])

    def test_tile_names_round_trip(self):
        for i, j in [(0, 0), (-1, 3), (12, -7)]:
            self.assertEqual(C.tile_ij(C.tile_id(i, j)), (i, j))

    def test_parser_knows_every_stage(self):
        p = cli.parser()
        for cmd in ['init', 'fetch', 'prepare', 'kit', 'assets', 'palms', 'library', 'streetlib', 'lidar', 'aerial', 'overture', 'quality',
                    'generate', 'render', 'survey', 'openbuild', 'overview', 'run', 'status', 'sources', 'cities']:
            self.assertTrue(p.parse_known_args([cmd, 'x'] if cmd == 'init' else [cmd])[0].func)
        self.assertEqual(p.parse_args(['structure', 'bridge', 'Golden Gate Bridge']).kind, 'bridge')
        self.assertEqual(p.parse_args(['import-cityjson', 'a.city.json', '--id', 'a', '--licence', 'CC0']).id, 'a')

    def test_region_areas_follow_their_roads_and_never_share_a_chunk(self):
        """Two areas along roads that cross: an area's chunks are the 4 km cells meeting its road widened by its half
        width, in row order; the cells both meet are the area listed first's; an unknown area names the real ones; and a
        run leaves out the chunks another workspace has built."""
        from shapely.geometry import LineString, box
        w = C.load_city('tahoe-yosemite')['world']
        ll = lambda x, y: [w['origin_lat'] + y / w['north_m_per_degree'], w['origin_lon'] + x / w['east_m_per_degree']]
        cfg = {'world': {**w, 'bounds_m': [-40000, -40000, 80000, 40000]}, 'region': {'chunk_m': 4000, 'areas': [
            {'name': 'east-west', 'half_width_m': 10000, 'route': [ll(0, 1000), ll(40000, 1000)]},
            {'name': 'north-south', 'half_width_m': 6000, 'route': [ll(20000, -30000), ll(20000, 30000)]}]}}
        ew, ns = C.area_chunks(cfg, 'east-west'), C.area_chunks(cfg, 'north-south')
        self.assertFalse(set(ew) & set(ns))
        zone = LineString([(0, 1000), (40000, 1000)]).buffer(10000)
        for i in range(-5, 15):
            for j in range(-5, 5):
                self.assertEqual('r' + C.tile_id(i, j) in ew, box(i * 4000, j * 4000, (i + 1) * 4000, (j + 1) * 4000).intersects(zone), (i, j))
        self.assertNotIn('r' + C.tile_id(5, 0), ns)                    # the crossing is the first area's
        self.assertIn('r' + C.tile_id(5, 5), ns)
        self.assertEqual(ew, sorted(ew, key=lambda n: tuple(reversed(C.tile_ij(n[1:])))))
        with self.assertRaises(SystemExit) as e:
            C.area_chunks(cfg, 'nowhere')
        self.assertIn('east-west, north-south', str(e.exception))
        with tempfile.TemporaryDirectory() as d:
            ws, other = Path(d) / 'ws', Path(d) / 'other'
            ws.mkdir()
            C.write_config(ws, cfg)
            (other / ew[0]).mkdir(parents=True)
            (other / ew[0] / 'manifest.json').write_text('{}')
            out = subprocess.run([sys.executable, '-B', '-m', 'citybuild.cli', '-w', str(ws), 'region', '--area', 'east-west', '--skip-built', str(other), '--list'],
                                 capture_output=True, text=True, check=True, cwd=str(Path(cli.__file__).resolve().parents[1])).stdout
            n, names = out.strip().split('\n')[-1].split(' chunks: ')
            self.assertEqual(int(n), len(ew) - 1)
            self.assertEqual(names.split(','), ew[1:])

    def test_the_corridors_from_the_bay_to_the_sierra(self):
        """Four areas along I-80, US-50, CA-120 and CA-160, 10 km either side: each route starts and ends where it says,
        no chunk is in two areas, and every chunk lies inside the config's bounds."""
        import math
        cfg = C.load_city('bay-to-sierra')
        areas = cfg['region']['areas']
        ends = {'i80-carquinez-truckee': ((38.0613, -122.2266), (39.3277, -120.178)),
                'us50-sacramento-south-lake-tahoe': ((38.5712, -121.539), (38.9175, -120.0026)),
                'ca120-manteca-big-oak-flat': ((37.7905, -121.2905), (37.8006, -119.8746)),
                'delta-antioch-sacramento': ((38.005, -121.79), (38.4625, -121.504))}
        self.assertEqual([a['name'] for a in areas], list(ends))
        x0, y0, x1, y1 = cfg['world']['bounds_m']
        seen, counts = set(), []
        for a in areas:
            self.assertEqual(a['half_width_m'], 10000)
            self.assertIn('ODbL', a['route_source']['licence'])
            for p, q in zip((a['route'][0], a['route'][-1]), ends[a['name']]):
                (px, py), (qx, qy) = C.to_metres(cfg, *p), C.to_metres(cfg, *q)
                self.assertLess(math.hypot(px - qx, py - qy), 3500.)     # the mapped road's ends (CA-160's 3.1 km from the junction)
            names = C.area_chunks(cfg, a['name'])
            self.assertFalse(seen & set(names))
            seen |= set(names)
            counts.append(len(names))
            for n in names:
                i, j = C.tile_ij(n[1:])
                self.assertTrue(x0 <= i * 4000 and (i + 1) * 4000 <= x1 and y0 <= j * 4000 and (j + 1) * 4000 <= y1)
        self.assertEqual(counts, [426, 209, 238, 112])

    def test_sources_catalogue(self):
        cat = json.loads((Path(cli.__file__).parent / 'sources.json').read_text(encoding='utf-8'))
        self.assertTrue(all({'name', 'url', 'licence', 'used_for'} <= set(s) for s in cat['sources']))


class Engine(unittest.TestCase):
    def test_world_reads_the_workspace_config(self):
        with tempfile.TemporaryDirectory() as d:
            ws = Path(d)
            cfg = C.load_city('san-francisco')
            cfg['world']['tile_m'] = 250
            (ws / 'citybuild.json').write_text(json.dumps(cfg))
            code = ('import sys;sys.path.insert(0,r"%s");import world;'
                    'print(world.TILE, world.PROT, world.tile_at(37.7763,-122.4328))' % ENGINE)
            out = subprocess.run([sys.executable, '-c', code], env={'CITYBUILD_WORKSPACE': str(ws), 'SYSTEMROOT': __import__('os').environ.get('SYSTEMROOT', '')},
                                 capture_output=True, text=True, check=True).stdout.split()
            self.assertEqual(out[:2], ['250', '0.0'])
            self.assertEqual(out[2], 'em003_np007')

    def test_older_layout_paths_resolve_through_the_folder_map(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as other:
            ws = Path(d)
            (Path(other) / 'park').mkdir()
            (Path(other) / 'park' / 'cut.geojson').write_text('{}')
            cfg = C.load_city('san-francisco')
            cfg['paths'] = {'landmarks': other}
            (ws / 'citybuild.json').write_text(json.dumps(cfg))
            code = ('import sys;sys.path.insert(0,r"%s");import world;'
                    'p=world.absolute("ArtSource/Landmarks/park/cut.geojson");print(p.exists(), world.rel(p))' % ENGINE)
            out = subprocess.run([sys.executable, '-c', code], env={'CITYBUILD_WORKSPACE': str(ws), 'SYSTEMROOT': __import__('os').environ.get('SYSTEMROOT', '')},
                                 capture_output=True, text=True, check=True).stdout.split()
            self.assertEqual(out, ['True', 'landmarks/park/cut.geojson'])

    def test_engine_modules_compile(self):
        import py_compile
        for path in ENGINE.rglob('*.py'):
            py_compile.compile(str(path), doraise=True, cfile=str(Path(tempfile.gettempdir()) / 'citybuild-compile.pyc'))

    def test_cut_holds_every_vertex(self):
        """A package's cut grows just where vertices reach past it (facade trim at a corner), and the reservation holds it."""
        import gzip, struct
        with tempfile.TemporaryDirectory() as d:
            ws = Path(d)
            (ws / 'citybuild.json').write_text((ENGINE.parent / 'cities' / 'san-francisco.json').read_text())
            (ws / 'data').mkdir()
            __import__('numpy').save(ws / 'data' / 'elevation-cm.npy', __import__('numpy').zeros((4, 4), 'int16'))   # m2_common reads the grid on import
            # A glTF holding only positions (X east, Y up, Z south): a square 0..10 and two points just past its corner.
            pts = [(0, 0, 0), (10, 0, 0), (10, 0, -10), (0, 0, -10), (10.2, 5, -10.1), (10.25, 5, -9.9)]
            blob = struct.pack('<' + 'f' * 18, *[c for p in pts for c in p])
            doc = json.dumps({'asset': {'version': '2.0'}, 'buffers': [{'byteLength': len(blob)}], 'bufferViews': [{'buffer': 0, 'byteLength': len(blob)}],
                              'accessors': [{'bufferView': 0, 'componentType': 5126, 'count': 6, 'type': 'VEC3'}],
                              'meshes': [{'primitives': [{'attributes': {'POSITION': 0}}]}], 'nodes': [{'mesh': 0}]}).encode()
            doc += b' ' * (-len(doc) % 4)
            raw = struct.pack('<III', 0x46546C67, 2, 28 + len(doc) + len(blob)) + struct.pack('<II', len(doc), 0x4E4F534A) + doc + struct.pack('<II', len(blob), 0x004E4942) + blob
            (ws / 'lod0.glb.gz').write_bytes(gzip.compress(raw))
            code = ('import sys,json;sys.path.insert(0,".");import m2_common as m;from shapely.geometry import box,mapping,shape;from pathlib import Path\n'
                    f'f={{"lod0":{{"file":"lod0.glb.gz"}}}};folder=Path(r"{ws}")\n'
                    'c,r,n=m.hold_vertices(folder,f,[0,0,0],mapping(box(0,0,10,10)),mapping(box(-1,-1,11,11)))\n'
                    'c2,r2,n2=m.hold_vertices(folder,f,[0,0,0],mapping(box(-1,-1,11,11)),mapping(box(-2,-2,12,12)))\n'
                    'c=shape(c);print(n,n2,c.contains(shape({"type":"Point","coordinates":[10.25,9.9]})),round(c.area-100,2)<1,shape(r).contains(c),shape(c2).equals(box(-1,-1,11,11)))')
            env = {**__import__('os').environ, 'CITYBUILD_WORKSPACE': str(ws)}
            out = subprocess.run([sys.executable, '-B', '-c', code], cwd=str(ENGINE / 'openbuild'), env=env, capture_output=True, text=True, check=True).stdout.split()
            self.assertEqual(out, ['2', '0', 'True', 'True', 'True', 'True'])   # 2 held, the cut grew less than 1 m2; none outside: unchanged

    def test_openbuild_keeps_the_generators_schemes(self):
        """OpenBuild's colour schemes are the tile generator's, in the same order (a landmark takes the scheme of the
        generated building it replaces)."""
        import ast
        src = (ENGINE / 'citynext' / 'a2_kit.py').read_text(encoding='utf-8')
        node = next(n for n in ast.parse(src).body if isinstance(n, ast.Assign) and getattr(n.targets[0], 'id', None) == 'SCHEMES')
        sys.path.insert(0, str(ENGINE / 'openbuild'))
        try:
            import schemes
        finally:
            sys.path.remove(str(ENGINE / 'openbuild'))
        self.assertEqual([list(s) for s in ast.literal_eval(node.value)], [list(s) for s in schemes.SCHEMES])

    def test_openbuild_walls_and_windows_at_every_lod(self):
        """A plain 20 x 12 m block 12 m tall (three 4 m storeys): with no colour of its own it takes the scheme of the city building under it
        (the style plan's; without a plan entry the generator's seed of that building's id; with no building under it, the
        seed of its OSM key), walls in the body and trim in the scheme's trim; its windows are glass at lod0, lod1 and
        lod2, and the far mesh has one dark band per storey and wall; a part with an OSM colour, and a monument, keep
        theirs."""
        with tempfile.TemporaryDirectory() as d:
            ws = Path(d)
            (ws / 'citybuild.json').write_text((ENGINE.parent / 'cities' / 'san-francisco.json').read_text())
            (ws / 'data').mkdir()
            __import__('numpy').save(ws / 'data' / 'elevation-cm.npy', __import__('numpy').zeros((4, 4), 'int16'))
            code = ('import sys,json,collections;sys.path.insert(0,".")\n'
                    'import m2_common as m,geometry,schemes,s3db\n'
                    'from mesh import PALETTE\n'
                    'from shapely.geometry import box,mapping\n'
                    'def part(key,tags):\n'
                    ' p=s3db.Part(key,box(0,0,20,12),tags,"building");p.base=0.;p.top=12.;p.shape="flat";p.roof_height=0.;p.levels=None;p.facade="punched";p.storey=4.0\n'
                    ' p.wall=s3db.material(PALETTE,"building",tags,"stone");p.roof="concrete";p.style=None;return p\n'
                    'out={}\n'
                    'plain,coloured=part("way/1",{"building":"apartments"}),part("way/2",{"building":"apartments","building:colour":"#8a5a44"})\n'
                    'city=[{"id":"c/1","geometry":mapping(box(-1,-1,21,13))}]\n'
                    'out["plan"]=schemes.assign([plain,coloured],"way/1",box(0,0,20,12),city,{"c/1":{"style":"infill","scheme":7}},PALETTE,False)\n'
                    'out["walls"]=[plain.wall,plain.trim,coloured.wall,getattr(coloured,"trim",None)]\n'
                    'out["seed"]=schemes.assign([part("way/3",{})],"way/3",box(0,0,20,12),city,{},PALETTE,False)["scheme"]\n'
                    'out["key"]=schemes.assign([part("way/4",{})],"way/4",box(0,0,20,12),[],{},PALETTE,False)["scheme"]\n'
                    'church=part("way/5",{"amenity":"place_of_worship"});out["monument"]=[schemes.assign([church],"way/5",box(0,0,20,12),city,{},PALETTE,True)["kept"],church.wall]\n'
                    'run=geometry.build([plain],lambda x,y:0.)\n'
                    'for lod in range(4):\n'
                    ' mm=m.Model("t",[0,0,0],".");run(mm,lod,"visual")\n'
                    ' out[lod]={k:sum(len(a) for a in v)//3 for k,v in mm.m.parts.items() if v}\n'
                    'out["colours"]=[PALETTE[plain.wall][0],PALETTE[plain.trim][0]]\n'
                    'print(json.dumps(out,default=str))')
            env = {**__import__('os').environ, 'CITYBUILD_WORKSPACE': str(ws)}
            out = json.loads(subprocess.run([sys.executable, '-B', '-c', code], cwd=str(ENGINE / 'openbuild'), env=env, capture_output=True, text=True,
                                            check=True).stdout.strip().split('\n')[-1])
            sys.path.insert(0, str(ENGINE / 'openbuild'))
            try:
                import schemes
            finally:
                sys.path.remove(str(ENGINE / 'openbuild'))
            self.assertEqual(out['plan']['scheme'], 7)                              # the style plan's scheme for c/1
            self.assertEqual(out['plan']['parts'], ['way/1'])                        # the part with an OSM colour keeps it
            self.assertEqual(out['walls'][0], out['plan']['wall'])
            self.assertEqual(out['colours'], [schemes.SCHEMES[7][1], schemes.SCHEMES[7][2]])   # body and trim
            self.assertTrue(out['walls'][2].startswith('ob_wall_') and out['walls'][2] != out['walls'][0])
            self.assertIsNone(out['walls'][3])
            self.assertEqual(out['seed'], schemes.seed('c/1') % 12)                  # no plan entry: the generator's seed
            self.assertEqual(out['key'], schemes.seed('way/4') % 12)                 # no city building under it
            self.assertEqual(out['monument'], ['monument: its stone', 'stone'])
            for lod in ('0', '1', '2'):
                self.assertGreater(out[lod].get('glass', 0), 0, lod)                 # windows at every facade LOD
            self.assertEqual(out['2']['glass'], out['1']['glass'])                    # lod2 keeps lod1's panes
            self.assertNotIn('glass', out['3'])
            self.assertEqual(out['3']['window_far'], 2 * 4 * 3)                       # far: 3 storeys x 4 walls, one quad each
            self.assertIn(out['walls'][0], out['3'])

    def test_install_all_screens_and_clips(self):
        """openbuild --install-all's screening: a building wins over a part inside it (larger cuts first); a package
        older than openbuild_version 2, an underground one (layer -1, no height; a 30 m station over its tracks is not),
        an empty cut, one on a tile the workspace has not generated, one mostly inside an installed landmark and one
        already installed are left out, each with its reason; an installed copy has no preview, and with --clip its cut
        asks the tile generator to clip crossing buildings, its old policy kept."""
        import ast
        with tempfile.TemporaryDirectory() as d:
            ws = Path(d)
            (ws / 'citybuild.json').write_text((ENGINE.parent / 'cities' / 'san-francisco.json').read_text())
            (ws / 'city' / 'ep000_np000').mkdir(parents=True)
            (ws / 'city' / 'ep000_np000' / 'manifest.json').write_text('{}')
            box_ = lambda x0, y0, x1, y1: {'type': 'Polygon', 'coordinates': [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]}

            def pkg(folder, pid, b, version=2, tags=None):
                p = folder / pid
                (p / 'preview').mkdir(parents=True)
                (p / 'preview' / 'sheet.jpg').write_bytes(b'x')
                (p / 'landmark.json').write_text(json.dumps({'schema': 'citybuild-landmark/1', **({'openbuild_version': version} if version else {})}))
                (p / 'cut.geojson').write_text(json.dumps({'type': 'FeatureCollection', 'features': [{'type': 'Feature', 'geometry': box_(*b),
                                                           'properties': {'terrain_policy': 'Retain underlying terrain'}}]}))
                (p / 'openbuild.json').write_text(json.dumps({'osm_elements': {'way/1': {'building': 'yes', **(tags or {})}}}))
            ob = ws / 'openbuild'
            pkg(ob, 'big', (100, 100, 140, 140)); pkg(ob, 'inner', (110, 110, 120, 120)); pkg(ob, 'old', (300, 300, 320, 320), version=None)
            pkg(ob, 'under', (300, 100, 320, 120), tags={'layer': '-1'}); pkg(ob, 'station', (350, 100, 380, 130), tags={'layer': '-1', 'height': '30'})
            pkg(ob, 'empty', (400, 400, 400.5, 400.5)); pkg(ob, 'outside', (520, 100, 540, 120)); pkg(ob, 'overlap', (205, 205, 255, 255))
            pkg(ob, 'already', (450, 50, 470, 70))
            pkg(ws / 'landmarks', 'installed', (200, 200, 260, 260)); pkg(ws / 'landmarks', 'already', (450, 50, 470, 70))
            code = ('import sys,json;sys.path.insert(0,".");import install;from pathlib import Path;from common import LANDMARKS,NEXT\n'
                    'tiles={p.parent.name for p in NEXT.glob("e*_n*/manifest.json")}\n'
                    f'kept,skipped=install.screen(Path(r"{ob}"),LANDMARKS,tiles,2,False)\n'
                    'for _,pid,folder,_,_ in kept:install.install(folder,LANDMARKS/pid,True)\n'
                    'cut=json.loads((LANDMARKS/"big"/"cut.geojson").read_text())["features"][0]["properties"]\n'
                    'print(json.dumps({"kept":[k[1] for k in kept],"skipped":skipped,"cut":cut,"preview":(LANDMARKS/"big"/"preview").exists(),"clip":install.CLIP}))')
            env = {**__import__('os').environ, 'CITYBUILD_WORKSPACE': str(ws)}
            out = json.loads(subprocess.run([sys.executable, '-B', '-c', code], cwd=str(ENGINE / 'openbuild'), env=env, capture_output=True, text=True,
                                            check=True).stdout.strip().split('\n')[-1])
            self.assertEqual(out['kept'], ['big', 'station'])                       # larger first
            self.assertEqual(out['skipped'], {'already': 'already installed', 'empty': 'empty cut', 'inner': 'inside big',
                                              'old': 'not openbuild_version 2 or later, or no cut', 'outside': 'a tile not generated: ep001_np000',
                                              'overlap': 'inside installed installed', 'under': 'underground or indoor building'})
            self.assertEqual(out['cut'], {'terrain_policy': out['clip'], 'original_terrain_policy': 'Retain underlying terrain'})
            self.assertIn('physically clip crossing generated building', out['clip'].lower())   # what citynext/a3_landmarks.py reads
            self.assertFalse(out['preview'])
            src = (Path(cli.__file__).read_text(encoding='utf-8'))
            node = next(n for n in ast.parse(src).body if isinstance(n, ast.Assign) and getattr(n.targets[0], 'id', None) == 'CLIP_POLICY')
            self.assertEqual(ast.literal_eval(node.value), out['clip'])                # --install --clip writes the same policy

    def engine_run(self, folder, code, city='san-francisco'):
        """Run code in an engine folder against an empty workspace of a city; its last printed line, read as JSON."""
        import os
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / 'citybuild.json').write_text((ENGINE.parent / 'cities' / (city + '.json')).read_text())
            env = {**os.environ, 'CITYBUILD_WORKSPACE': d, 'PYTHONDONTWRITEBYTECODE': '1'}
            out = subprocess.run([sys.executable, '-B', '-c', 'import sys;sys.path.insert(0,".")\n' + code], cwd=str(ENGINE / folder), env=env,
                                 capture_output=True, text=True)
            self.assertEqual(out.returncode, 0, out.stderr[-2000:])
            return json.loads(out.stdout.strip().split('\n')[-1])

    def test_tower_windows_count_at_their_storey_middle(self):
        """The blank-shaft check reads a window at the middle of its storey cell: a two-storey house whose upper storey
        (3.96 m) is taller than its lower one (3.61 m) has windows above half its height though its upper floor is below
        it; a tower windowed only in its lower half still fails, and a merged window stack counts its openings."""
        code = ('from a2_validate import window_reach;import json\n'
                'w=lambda i,z,h,a="sunset_stucco/window":{"id":i,"asset":a,"position_enu_m":[0,0,z],"scale":[1,1,h/3.2]}\n'
                'house=[w("h/0/1/0/0",18.65,3.61),w("h/1/0/0/0",22.26,3.96),{"id":"h/0/1/0/garage","asset":"sunset_stucco/garage","position_enu_m":[0,0,30],"scale":[1,1,1]}]\n'
                'tower=[w(f"t/0/0/{k}/0",3*k,3,"service/window") for k in range(9)]\n'
                'stack=[{**w("s/0/0/0/0",0,3,"service/window_stack2"),"source_openings":[{"id":"s/0/0/0/0","position_enu_m":[0,0,0]},{"id":"s/0/0/5/0","position_enu_m":[0,0,15]}]}]\n'
                'print(json.dumps([window_reach(house,"h"),window_reach(tower,"t"),window_reach(stack,"s"),window_reach(house,"x")]))')
        house, tower, stack, none = self.engine_run('citynext', code)
        self.assertGreater(house, 18.65 + 7.57 / 2)           # passes: windows up to 24.24 m, half height 22.44 m
        self.assertLess(22.26, 18.65 + 7.57 / 2)              # the upper floor itself lies below half the height
        self.assertLess(tower, 60 / 2)                        # a 60 m tower windowed to 27 m is still blank above
        self.assertAlmostEqual(stack, 16.5)
        self.assertIsNone(none)

    def test_houses_in_a_city_without_an_assessor_roll(self):
        """San Francisco keeps its Sunset district and Edwardian flats in the fallback styles; a city without an assessor
        roll (osm_tags) does not place styles by San Francisco's coordinates, and shows the storeys under a hillside
        house's main floor that stand clear of the ground on the side where its lot falls away."""
        code = ('import json;from shapely.geometry import box,mapping;import a2_architecture as A\n'
                'f=lambda x:{"id":"way/9","geometry":mapping(box(x,0,x+8,12)),"properties":{"height_m":7.,"tags":{"building":"roof"},"attribute_source":"OSM"}}\n'
                'print(json.dumps([A.select_style(f(-3500)),A.select_style(f(-2800)),A.select_style(f(500)),A.OSM_HOUSES,A.LOWER_STOREYS,'
                'A.lower_storeys(10.,3.),A.lower_storeys(10.,6.7),A.lower_storeys(10.,7.)]))')
        west, middle, east, osm, lower, two, one, none = self.engine_run('citynext', code)
        self.assertTrue(west.startswith('sunset'))            # San Francisco: west of x = -3,000 m, the Sunset district
        self.assertEqual((middle, east), ('midcentury', 'edwardian'))
        self.assertEqual((osm, lower), (False, False))
        self.assertEqual(two, [7.1, 4.2])                     # 2.9 m storeys under a main floor at 10 m, clear of ground at 3 m
        self.assertEqual(one, [7.1])
        self.assertEqual(none, [])
        west, middle, east, osm, lower, *_ = self.engine_run('citynext', code, 'east-bay')
        self.assertEqual((west, middle, east), ('edwardian', 'edwardian', 'edwardian'))
        self.assertEqual((osm, lower), (True, True))

    def test_gable_roofs_far_from_the_origin(self):
        """A measured gable's two roof halves cover its footprint wherever it stands: the half-planes once reached 5 km
        along the ridge from the frame's axis, so a house 13 km east (the East Bay) lost its roof planes."""
        code = ('import json;from shapely.geometry import box;import a2_architecture as A\nout=[]\n'
                'for X in (100.,13000.,-7300.):\n'
                '    g=box(X,0,X+8,12);gab=A.Gable(g,{"ridge_axis_deg":0.,"centroid_enu_m":[X+4,6.],"ridge_offset_m":0.},3.,2.)\n'
                '    out.append(round(sum(h.area for h in gab.halves(g)),6))\n'
                'print(json.dumps(out))')
        self.assertEqual(self.engine_run('citynext', code), [96.0, 96.0, 96.0])

    def test_steep_recessed_entries_become_street_doors(self):
        """A recessed entry whose 23-step kit stair climbs a storey over 4.025 m becomes the kit's street door in the
        same place (again on a second run, which finds the swapped part), or the window of the cells beside it where no
        flight reaches the ground; one whose part is not a kit record (baked into the mesh) goes to the mesh swap. Receipts
        of the earlier pass stand only while they left no unsuitable flight. A door set at grade by an earlier run is found
        again."""
        code = ('import json,a3_entries as E,a4_fallbacks as F;from common import write_json,sha;from pathlib import Path\n'
                'e={"building":"b","type":"recessed_tunnel","steps":23,"rise_m":4.3,"tread_m":.3,"landings":1,"door_enu_m":[10,27.8,7.3],"foot_enu_m":[10,20,3.0]}\n'
                'kit=[{"id":"b/0/1/0/3","asset":"sunset_french/tunnel_entry","position_enu_m":[10.0004,20,3.0],"scale":[1,1,1.34]},{"id":"b/0/1/0/0","asset":"sunset_french/garage","position_enu_m":[4,20,3.0],"scale":[1,1,1]}]\n'
                'one=E.tunnel_door(e,kit);two=E.tunnel_door(e,kit);swapped=kit[0]["asset"]\n'
                'window=E.tunnel_door(e,kit,"window",{"sunset_french/window":{}})["after"]["asset"]\n'
                'try:E.tunnel_door(e,kit,"bay",{});nopart=None\n'
                'except ValueError as x:nopart=str(x)\n'
                'try:E.tunnel_door(dict(e,building="c"),kit);missing=None\n'
                'except ValueError as x:missing=str(x)\n'
                'from common import WS;folder=WS/"entries-test";folder.mkdir()\n'
                'def receipt(script,entries):\n'
                '    write_json(folder/"entries.json.gz",entries);h=sha(folder/"entries.json.gz")\n'
                '    return E.current({"entry_finalization":{"script_sha256":script,"output_sha256":{"entries.json.gz":h}},"payload_sha256":{"entries.json.gz":h}},folder)\n'
                'flat=dict(e,type=None,steps=2,rise_m=.3,tread_m=.3)\n'
                'states=[receipt(E.EARLIER[1],[e]),receipt(E.EARLIER[1],[flat]),receipt(sha(Path(E.__file__)),[e])]\n'
                                'door=[{"id":"d/0/0/0/1","asset":"edwardian/entry","position_enu_m":[1,2,1.2]}];g={"building":"d","door_enu_m":[1,2,1.2]}\n'
                'first=F.ground_entry(g,door,lambda x,y:.4)["after"]["position_enu_m"][2];again=F.ground_entry(g,door,lambda x,y:.4)["after"]["position_enu_m"][2]\n'
                'print(json.dumps({"unsuitable":E.unsuitable(e),"one":one,"two":two,"kit":swapped,"window":window,"nopart":nopart,"missing":missing,"states":states,"grade":[first,again]}))')
        out = self.engine_run('citynext', code)
        self.assertTrue(out['unsuitable'])                    # 4.3 m / 23 steps = 18.7 cm risers
        self.assertEqual((out['one']['before']['asset'], out['one']['after']['asset']), ('sunset_french/tunnel_entry', 'sunset_french/entry'))
        self.assertEqual(out['one']['after']['position_enu_m'], [10.0004, 20, 3.0])   # same place and scale
        self.assertEqual(out['one']['after']['scale'], [1, 1, 1.34])
        self.assertEqual((out['two']['before']['asset'], out['two']['after']['asset']), ('sunset_french/entry', 'sunset_french/entry'))
        self.assertEqual(out['kit'], 'sunset_french/entry')
        self.assertEqual(out['window'], 'sunset_french/window')   # no flight fits: the window of the cells beside it
        self.assertIn('No kit part sunset_french/bay', out['nopart'])
        self.assertIn('No kit record of the recessed entry: c', out['missing'])
        self.assertEqual(out['states'], [False, True, True])  # earlier receipt with a steep flight left: finish again
        self.assertEqual(out['grade'], [.4, .4])

    def test_baked_recessed_entries_are_swapped_in_the_mesh(self):
        """A recessed entry the generator baked into the architecture mesh (its box crossed a landmark cut) is rebuilt
        with the generator's own arithmetic, clipped and trimmed as generate trims that mesh, so every one of its triangles
        is found and gives way to the street door baked the same way. Its yaw and cell width come from the parts beside it
        on its front, nearest first, else from the length of its street front."""
        code = ('import json,math,numpy as np,a3_entries as E;from shapely.geometry import box,Polygon;from mesh import Mesh\n'
                'm={"bounds_enu_m":[1000,1000,1500,1500],"origin_enu_m":[1000,1000,0]};yaw=math.radians(90);s=(3.1/2.4,1,4.6/3.2);foot=(1008.,1050.)\n'
                'cut=box(1002,1000,1004,1500)\n'   # crosses the stair well, 4 to 6 m behind the front at x 1008
                'n=lambda me:sum(len(np.concatenate(v))//3 for v in me.parts.values() if len(v))\n'
                'old=E.baked_part(m,"sunset_french/tunnel_entry",foot,3.,yaw,s,4,cut);whole=E.baked_part(m,"sunset_french/tunnel_entry",foot,3.,yaw,s,4,Polygon())\n'
                'inside=sum(int(((np.concatenate(v)[:,0]+1000>1002.001)&(np.concatenate(v)[:,0]+1000<1003.999)).sum()) for v in old.parts.values() if len(v))\n'
                'arch=Mesh("architecture",m["bounds_enu_m"],m["origin_enu_m"],True);arch.wall((1000,1000),(1000,1100),0,10,"a2_4_body")\n'
                'for k,v in old.parts.items():arch.parts[k].extend(v)\n'
                'before=n(arch);new=E.baked_part(m,"sunset_french/entry",foot,3.,yaw,s,4,cut)\n'
                'removed=E.replace(arch,E.baked_part(m,"sunset_french/tunnel_entry",foot,3.,yaw,s,4,cut),new)\n'
                'e={"building":"b","door_enu_m":[1000.2,1050.,7.6],"foot_enu_m":[1008.,1050.,3.],"rise_m":4.6}\n'
                'kit=[{"id":"b/0/1/0/0","asset":"sunset_french/garage","position_enu_m":[1008.,1046.9,3.],"yaw_degrees_enu":90.0,"scale":[1.29,1,1.4]},'
                '{"id":"b/0/1/1/2","asset":"sunset_french/window","position_enu_m":[1008.,1050.,6.],"yaw_degrees_enu":90.0,"scale":[1.25,1,1.4]},'
                '{"id":"b/0/2/0/0","asset":"sunset_french/window","position_enu_m":[1003.,1055.,3.],"yaw_degrees_enu":0.0,"scale":[2,1,1]}]\n'
                'exposure=[{"building":"b","tier":0,"street":True,"length_m":9.3},{"building":"b","tier":0,"street":False,"length_m":20.}]\n'
                'try:E.tunnel_door(e,kit);baked=None\n'
                'except E.Baked as x:baked=str(x)\n'
                'print(json.dumps({"old":n(old),"whole":n(whole),"inside":inside,"before":before,"removed":removed,"new":n(new),"after":n(arch),'
                '"placements":[[round(math.degrees(y),6),round(x,6)] for y,x in E.placements(e,kit,exposure)],"baked":baked}))')
        out = self.engine_run('citynext', code)
        self.assertGreater(out['whole'], 1000)                # the 23-step recessed entry, untrimmed
        self.assertNotEqual(out['old'], out['whole'])         # trimmed where it crosses the cut ...
        self.assertEqual(out['inside'], 0)                    # ... and nothing of it left inside the cut
        self.assertEqual(out['removed'], out['old'])          # every baked triangle found again
        self.assertEqual(out['after'], out['before'] - out['old'] + out['new'])
        self.assertEqual(out['placements'][:2], [[90.0, 1.25], [90.0, 1.29]])   # the parts on its front, nearest first
        self.assertAlmostEqual(out['placements'][2][1], 3.1 / 2.4, places=6)    # its 9.3 m street front, three 3.1 m cells
        self.assertEqual(len(out['placements']), 3)           # the side window faces another way
        self.assertIn('No kit record of the recessed entry: b', out['baked'])

    def test_a_grazed_mapped_stair_is_finished_with_its_trimmed_faces(self):
        """A landmark's cut that grazes a mapped stair (a building beside it) does not make the stair the landmark's:
        its faces, trimmed as generate trimmed them, are found again, where the untrimmed stair cannot be. A cut that
        covers the stair still makes it the landmark's."""
        code = ('import json,numpy as np,a3_mapped as S;from shapely.geometry import LineString,box;from a3_landmarks import trim_mesh\n'
                'class Ground:\n'
                '    def z(self,x,y):return 0.\n'
                'm={"bounds_enu_m":[1000,1000,1500,1500],"origin_enu_m":[1000,1000,0]};line=LineString([(1010,1010),(1010,1018.7)])\n'
                'r={"line":line,"ascending_reversed":False,"poly":line.buffer(1.,cap_style=2)}\n'
                'e={"id":"s","type":"mapped_stairs","risers":40,"riser_m":.174,"tread_m":.174,"landings":3,"landing_m":.58,"top_m":3.26,"bottom_m":-3.71,"width_m":2.}\n'
                'graze=box(1010.8,1017.5,1020,1030);cover=box(1000,1000,1020,1030)\n'
                'def delivered():\n'
                '    me=S.original_mesh(r,e,Ground(),m);trim_mesh(me,graze);return me\n'
                'try:S.remove_faces(delivered(),S.original_mesh(r,e,Ground(),m));plain=None\n'
                'except ValueError as x:plain=str(x)\n'
                'me=delivered();removed=S.remove_faces(me,S.original_faces(r,e,Ground(),m,graze))\n'
                'left=sum(len(np.concatenate(v)) for v in me.parts.values() if len(v))\n'
                'print(json.dumps({"owned":[S.landmark_owned(r,graze),S.landmark_owned(r,cover)],"plain":plain,"removed":removed,"left":left}))')
        out = self.engine_run('citynext', code)
        self.assertEqual(out['owned'], [False, True])
        self.assertIn('Unmatched original', out['plain'])
        self.assertGreater(out['removed'], 0)
        self.assertEqual(out['left'], 0)

    def test_baked_glazing_counts_toward_window_reach(self):
        """Glass baked into the architecture mesh counts for the blank-shaft check, at each pane's middle height, for the
        building whose footprint holds it."""
        code = ('import json;from shapely.geometry import box;from mesh import Mesh;from a2_validate import glazing,glazing_reach;from common import WS\n'
                'me=Mesh("architecture",[1000,1000,1500,1500],[1000,1000,0],True)\n'
                'me.quad([(1010,1010.2,30),(1012,1010.2,30),(1012,1010.2,31.4),(1010,1010.2,31.4)],"glass");me.quad([(1000,1000,0),(1001,1000,0),(1001,1000,1),(1000,1000,1)],"stone")\n'
                'p=WS/"glazing-test"/"architecture.glb.gz";p.parent.mkdir();me.write(p);panes=glazing(p,[1000,1000,0])\n'
                'print(json.dumps([glazing_reach(panes,box(1009,1010,1014,1014)),glazing_reach(panes,box(1020,1020,1030,1030)),len(panes)]))')
        reach, elsewhere, panes = self.engine_run('citynext', code)
        self.assertAlmostEqual(reach, 30.7, places=4)
        self.assertIsNone(elsewhere)
        self.assertEqual(panes, 2)

    def test_a_clipped_building_stands_clear_of_the_cut(self):
        """A generated building crossing a landmark cut that asks to clip keeps its part outside the cut, 5 cm clear of
        it (clipped exactly at the cut, float slivers along it summed past a validator's cut-overlap limit)."""
        with tempfile.TemporaryDirectory() as d:
            ws = Path(d)
            (ws / 'citybuild.json').write_text((ENGINE.parent / 'cities' / 'san-francisco.json').read_text())
            lm = ws / 'landmarks' / 'mark'
            lm.mkdir(parents=True)
            (lm / 'cut.geojson').write_text(json.dumps({'type': 'FeatureCollection', 'features': [{'type': 'Feature', 'geometry': {'type': 'Polygon',
                'coordinates': [[[0, 0], [30, 0], [30, 30], [0, 30], [0, 0]]]}, 'properties': {
                'terrain_policy': 'Retain underlying terrain; physically clip crossing generated buildings at the cut'}}]}))
            (lm / 'landmark.json').write_text(json.dumps({'done': True}))
            import gzip as gz
            (lm / 'roads.json.gz').write_bytes(gz.compress(json.dumps({'roads': [], 'connections': []}).encode()))
            code = ('import sys,json;sys.path.insert(0,".");import a3_landmarks as A;from shapely.geometry import box,shape,mapping\n'
                    'c=A.Cuts(box(-100,-100,100,100))\n'
                    'b={"type":"Feature","id":"b/1","geometry":mapping(box(25,5,60,25)),"properties":{}}\n'
                    'out,removed=c.filter_layers({"buildings":[b]})\n'
                    'g=shape(out["buildings"][0]["geometry"]);print(json.dumps({"removed":removed,"gap":round(g.distance(box(0,0,30,30)),4),"area":round(g.area,2)}))')
            env = {**__import__('os').environ, 'CITYBUILD_WORKSPACE': str(ws)}
            out = json.loads(subprocess.run([sys.executable, '-B', '-c', code], cwd=str(ENGINE / 'citynext'), env=env, capture_output=True, text=True,
                                            check=True).stdout.strip().split('\n')[-1])
            self.assertEqual(out['removed'], [{'layer': 'buildings', 'id': 'b/1', 'clipped': True}])
            self.assertGreaterEqual(out['gap'], .049)                               # 5 cm clear of the cut
            self.assertAlmostEqual(out['area'], 29.95 * 20, places=1)

    def test_interesting_buildings(self):
        sys.path.insert(0, str(ENGINE / 'openbuild'))
        from interest import reasons
        self.assertEqual(reasons({'building': 'church'}, 300), ['civic'])
        self.assertEqual(reasons({'building': 'yes', 'amenity': 'library', 'name': 'Branch Library'}, 500), ['civic', 'named'])
        self.assertEqual(reasons({'building': 'apartments', 'building:levels': '12'}, 900), ['tall'])
        self.assertEqual(reasons({'building': 'yes', 'height': '31 m'}, 200), ['tall'])
        self.assertEqual(reasons({'building': 'house', 'start_date': '1906'}, 150), ['heritage'])
        self.assertEqual(reasons({'building': 'yes', 'roof:shape': 'dome'}, 120), ['roof'])
        self.assertEqual(reasons({'building': 'yes', 'name': 'Corner Market'}, 250), [])       # named, but small
        self.assertEqual(reasons({'building': 'church'}, 60), [])                              # under 100 m2
        self.assertEqual(reasons({'building': 'garages', 'name': 'Garage Row'}, 900), [])      # dull unless tall
        self.assertEqual(reasons({'building': 'house', 'start_date': '1962'}, 300), [])

    def test_wide_buildings(self):
        sys.path.insert(0, str(ENGINE / 'openbuild'))
        from interest import wide_reasons
        self.assertEqual(wide_reasons({'building': 'yes', 'start_date': '1972'}, 200), ['documented'])
        self.assertEqual(wide_reasons({'building': 'apartments', 'building:levels': '5'}, 300), ['midrise'])
        self.assertEqual(wide_reasons({'building': 'yes', 'height': '15.5'}, 300), ['midrise'])
        self.assertEqual(wide_reasons({'building': 'yes', 'name': 'Corner Market'}, 250), ['named-small'])
        self.assertEqual(wide_reasons({'building': 'retail'}, 1200), ['commercial'])
        self.assertEqual(wide_reasons({'building': 'yes', 'shop': 'hardware'}, 1500), ['commercial'])
        self.assertEqual(wide_reasons({'building': 'yes'}, 600, measured_m=17.2), ['measured'])
        self.assertEqual(wide_reasons({'building': 'yes'}, 600, measured_m=14.9), [])
        self.assertEqual(wide_reasons({'building': 'garage', 'name': 'Garage Row'}, 900), [])               # dull unless tall
        self.assertEqual(wide_reasons({'building': 'garage'}, 900, measured_m=18), ['measured'])           # a parking structure
        self.assertEqual(wide_reasons({'building': 'yes', 'name': 'Kiosk Corner'}, 90), [])                 # under 100 m2
        self.assertEqual(wide_reasons({'building': 'retail'}, 800), [])
        from interest import wide_level
        self.assertEqual(wide_level({'building': 'apartments', 'building:levels': '5'}, 300, top=3), (1, ['midrise']))
        self.assertEqual(wide_level({'building': 'apartments', 'building:levels': '4'}, 300, top=1), (None, []))
        self.assertEqual(wide_level({'building': 'apartments', 'building:levels': '4'}, 300, top=2), (2, ['midrise']))
        self.assertEqual(wide_level({'building': 'house', 'building:levels': '3'}, 120, top=3), (3, ['midrise']))
        self.assertEqual(wide_level({'building': 'yes'}, 400, measured_m=12.5, top=3), (2, ['measured']))
        self.assertEqual(wide_level({'building': 'yes', 'name': 'Corner Market'}, 120, top=2), (2, ['named-small']))
        self.assertEqual(wide_level({'building': 'retail'}, 600, top=2), (2, ['commercial']))

    def test_underground_buildings(self):
        sys.path.insert(0, str(ENGINE))
        from osm_rules import underground, built, bridge_part
        station = {'building': 'train_station', 'location': 'underground', 'layer': '-1', 'building:levels:underground': '3'}
        self.assertEqual(underground(station), 'location=underground')
        self.assertEqual(underground(station, by_layer=False), 'location=underground')
        self.assertEqual(underground({'building': 'underground'}), 'building=underground')
        self.assertEqual(underground({'building': 'yes', 'location': 'indoor'}), 'location=indoor')
        self.assertTrue(underground({'building': 'yes', 'layer': '-1'}))                          # layer only: no height, no levels
        self.assertEqual(underground({'building': 'yes', 'layer': '-1'}, by_layer=False), '')     # the generator keeps it
        self.assertEqual(underground({'building': 'transportation', 'layer': '-1', 'height': '30'}), '')   # under bus ramps
        self.assertEqual(underground({'building': 'school', 'layer': '-1', 'height': '8'}), '')
        self.assertEqual(underground({'building': 'yes', 'layer': '-1', 'building:levels': '2'}), '')
        self.assertEqual(underground({'building': 'yes', 'layer': '-1', 'location': 'surface'}), '')
        self.assertEqual(underground({'building': 'yes', 'layer': '1'}), '')
        self.assertEqual(underground({'building': 'yes'}), '')
        self.assertTrue(built({'building': 'yes'}) and built({'building:part': 'yes'}) and built({'building': 'construction'}))
        self.assertTrue(built({'building': 'tower', 'building:part': 'no'}))      # a building, not a part (Sutro Tower)
        self.assertTrue(built({'building': 'no', 'building:part': 'yes'}))        # a part, not an outline
        self.assertFalse(built({'building': 'no'}) or built({'building': 'demolished'}) or built({'building:part': 'no'}))
        self.assertFalse(built({'building': 'no', 'building:part': 'no'}) or built({'name': 'Plaza'}))
        # The Golden Gate Bridge's towers as OSM maps them: legs, struts and portals, a shore pylon.
        leg = {'bridge:support': 'pier', 'building:part': 'yes', 'man_made': 'tower', 'tower:type': 'bridge', 'height': '162', 'min_height': '123'}
        self.assertTrue(bridge_part(leg) and bridge_part({'building:part': 'yes', 'height': '75', 'min_height': '73'}))
        self.assertTrue(bridge_part({'bridge:support': 'pylon', 'building:part': 'yes', 'height': '13'}))
        self.assertFalse(bridge_part({'building': 'yes', 'building:parts': 'yes', 'name': 'San Francisco Tower'}))   # by its parts
        self.assertFalse(bridge_part({'building': 'fort', 'name': 'Fort Point'}) or bridge_part({'building:part': 'yes', 'min_height': '1'}))


if __name__ == '__main__':
    unittest.main()

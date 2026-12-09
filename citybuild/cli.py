"""citybuild: build a 3D city from open data, by code alone (no AI anywhere in the chain).

Typical use (San Francisco, one neighbourhood):

    citybuild init ws --city san-francisco --around 37.7763,-122.4328,900
    citybuild -w ws run --around 37.7763,-122.4328,400

or stage by stage: fetch, prepare, kit, library, lidar, generate, render, survey, openbuild, overview.
"""
import argparse
import json
import os
import shutil
import sys
import time
from pathlib import Path

from . import __version__
from . import config as C
from . import jobs as J
from .jobs import CITYNEXT, OPENBUILD, PALMS, STREETLIB, REGIONAL, INTERIORS, environment, python, blender, run, run_many

CPUS = os.cpu_count() or 4


# ------------------------------------------------------------------------------------------------ helpers

def _floats(text, n):
    parts = [float(v) for v in text.replace(' ', '').split(',')]
    if len(parts) not in n:
        raise argparse.ArgumentTypeError(f'expected {" or ".join(map(str, n))} comma-separated numbers')
    return parts


def around_arg(text):
    v = _floats(text, (2, 3))
    return (v[0], v[1], v[2] if len(v) == 3 else 250.0)


def bbox_arg(text):
    return _floats(text, (4,))


def add_tiles(p):
    g = p.add_argument_group('tiles (default: the city config\'s trial tiles)')
    g.add_argument('--tiles', action='append', help='tile names, comma separated (e.g. ep000_np001,em002_np003)')
    g.add_argument('--around', type=around_arg, metavar='LAT,LON[,RADIUS_M]', help='every tile within RADIUS_M (default 250) of a point')
    g.add_argument('--all', action='store_true', help='every tile of the workspace')


def add_render(p, jobs, threads, samples, width):
    g = p.add_argument_group('Blender')
    g.add_argument('--jobs', type=int, default=jobs, help=f'Blender processes at once (default {jobs})')
    g.add_argument('--device', default=None, help='Cycles device: auto, CPU, OPTIX, CUDA, HIP, METAL, ONEAPI (default auto)')
    g.add_argument('--threads', type=int, default=threads, help='CPU threads per Blender process, 0 = all (default %(default)s)')
    g.add_argument('--samples', type=int, default=samples, help='Cycles samples (default %(default)s)')
    g.add_argument('--width', type=int, default=width, help='image width in pixels, 16:9 (default %(default)s)')


class Context:
    def __init__(self, args):
        self.args = args
        self.ws = C.workspace(args.workspace)
        self.cfg = C.read_config(self.ws)
        self.logs = self.ws / 'logs'

    def env(self, **kw):
        return environment(self.ws, blender=self.blender(required=False), **kw)

    def blender(self, required=True):
        exe = C.find_blender(getattr(self.args, 'blender', None), self.cfg)
        if exe is None and required:
            raise SystemExit('Blender not found: pass --blender PATH, set CITYBUILD_BLENDER, or add "blender" to citybuild.json')
        return exe

    def path(self, name):
        return C.role(self.ws, self.cfg, name)

    def tiles(self):
        a = self.args
        return C.select_tiles(self.ws, self.cfg, a.tiles, a.around, a.all)

    def step(self, name, cmd, env=None):
        print(f'== {name}', flush=True)
        code = run(cmd, env or self.env(), self.logs / f'{name}.log')
        if code:
            raise SystemExit(f'{name} failed (exit {code}); log: {self.logs / (name + ".log")}')


# ------------------------------------------------------------------------------------------------ commands

def cmd_init(a):
    ws = C.workspace(a.path)
    cfg = C.init(ws, a.city, a.bbox, a.around, a.blender, a.force)
    b = cfg['world']['bounds_m']
    t = cfg['world']['tile_m']
    print(f'Workspace {ws}\n  city {cfg["city"]}, bounds {b} m ({(b[2] - b[0]) // t} x {(b[3] - b[1]) // t} tiles of {t} m)')
    print('Next: citybuild -w', ws, 'fetch')


def cmd_cities(a):
    for name, path in C.city_configs().items():
        cfg = json.loads(path.read_text(encoding='utf-8'))
        print(f'{name:20} {cfg.get("description", "")}')


def cmd_sources(a):
    cat = json.loads((C.PACKAGE / 'sources.json').read_text(encoding='utf-8'))
    for s in cat['sources']:
        if a.city and a.city not in s.get('cities', ['*']) and '*' not in s.get('cities', []):
            continue
        print(f'- {s["name"]}\n    {s["url"]}\n    licence: {s["licence"]}\n    used for: {s["used_for"]}')


FETCH_STAGES = ['catalog', 'elevation', 'checks', 'osm', 'furniture', 'civic']


def cmd_fetch(a):
    ctx = Context(a)
    stages = a.only or FETCH_STAGES
    if not ctx.cfg.get('sources', {}).get('civic', {}).get('domain'):
        stages = [s for s in stages if s != 'civic']
    env = ctx.env()
    if a.sequential:
        for s in stages:
            ctx.step('fetch-' + s, python(CITYNEXT / 'fetch.py', s), env)
        return
    # Independent hosts run side by side; each command paces its own requests (one at a time per host).
    groups = {'usgs': [s for s in stages if s in ('catalog', 'elevation', 'checks')],
              'overpass': [s for s in stages if s in ('osm', 'furniture')],
              'civic': [s for s in stages if s == 'civic']}
    jobs = []
    for host, ss in groups.items():
        if ss:
            script = ';'.join(f'subprocess.run([sys.executable,"-B",r"{CITYNEXT / "fetch.py"}","{s}"],check=True)' for s in ss)
            jobs.append((f'fetch {host} ({", ".join(ss)})', [sys.executable, '-c', 'import subprocess,sys;' + script], ctx.logs / f'fetch-{host}.log'))
    res = run_many(jobs, env, len(jobs), 'fetch')
    if any(res.values()):
        raise SystemExit('fetch: a source failed; re-run to resume (cached responses are kept)')


PREPARE_STEPS = ['elevation', 'vectors', 'style-plan']


def cmd_prepare(a):
    ctx = Context(a)
    steps = a.only or PREPARE_STEPS
    if 'elevation' in steps:
        ctx.step('prepare-elevation', python(CITYNEXT / 'reduce.py', 'elevation'))
    if 'vectors' in steps:
        ctx.step('prepare-vectors', python(CITYNEXT / 'reduce.py', 'vectors'))
    if 'style-plan' in steps:
        ctx.step('prepare-style-plan', [sys.executable, '-B', '-c',
                                        f'import sys;sys.path.insert(0,r"{CITYNEXT}");from a2_architecture import style_plan;style_plan()'])
    if a.checks:
        ctx.step('prepare-validate', python(CITYNEXT / 'validate.py', 'data'))
        ctx.step('prepare-audit', python(CITYNEXT / 'audit.py'))


def cmd_kit(a):
    ctx = Context(a)
    ctx.step('kit-facades', python(CITYNEXT / 'a2_kit.py'))
    ctx.step('kit-service', python(CITYNEXT / 'a3_adaptive.py', '--kit'))
    ctx.step('kit-secondary', python(CITYNEXT / 'a3_budget_parts.py'))
    ctx.step('kit-palette', python(CITYNEXT / 'palette.py'))


def cmd_assets(a):
    ctx = Context(a)
    ctx.step('assets-polyhaven', python(CITYNEXT / 'assets.py'))


def cmd_palms(a):
    ctx = Context(a)
    exe = ctx.blender()
    env = ctx.env()
    ctx.step('palms-textures', blender(exe, PALMS / 'palm_textures.py', '--size', a.texture_size), env)
    ctx.step('palms-build', blender(exe, PALMS / 'build_palms.py'), env)


STREETLIB_CATEGORIES = ['trees', 'vehicles', 'furniture', 'signals', 'transit']


def cmd_streetlib(a):
    """Detailed procedural street assets; each category is a separate Blender process, run side by side."""
    ctx = Context(a)
    exe = ctx.blender()
    if not (ctx.path('city') / 'palette.json').exists():
        raise SystemExit('Run `citybuild kit` first (it writes the material palette the library uses).')
    if 'trees' in (a.category or STREETLIB_CATEGORIES) and not (ctx.path('palms') / 'blend').exists():
        print('Note: no palms built yet (`citybuild palms`); the palm species will fail and be skipped.')
    cats = a.category or STREETLIB_CATEGORIES
    jobs = [(c, blender(exe, STREETLIB / 'build.py', '--category', c, *(['--resume'] if a.resume else [])), ctx.logs / f'streetlib-{c}.log') for c in cats]
    res = run_many(jobs, ctx.env(threads=a.threads), a.jobs, 'street library')
    # Categories share a few generated textures; one that lost a race writing one is simply built again on its own.
    for c in [c for c, code in res.items() if code]:
        print(f'  retrying {c} alone', flush=True)
        if run(blender(exe, STREETLIB / 'build.py', '--category', c, '--resume'), ctx.env(threads=a.threads), ctx.logs / f'streetlib-{c}-retry.log', echo=False):
            print(f'  {c} failed again; see {ctx.logs / f"streetlib-{c}-retry.log"}')
    run(blender(exe, STREETLIB / 'build.py', '--catalogue-only'), ctx.env(), ctx.logs / 'streetlib-catalogue.log', echo=False)
    print(f'Library: {ctx.path("street-library")} (catalogue.json)')


def cmd_library(a):
    ctx = Context(a)
    ctx.step('library-furniture', python(CITYNEXT / 'library.py'))
    if a.blender_assets:
        exe = ctx.blender()
        ctx.step('library-blender', blender(exe, CITYNEXT / 'library.py'))


def cmd_lidar(a):
    ctx = Context(a)
    tiles = ctx.tiles()
    out = ctx.ws / 'reports' / 'lidar'
    jobs = [(t, python(CITYNEXT / 'f6_lidar.py', '--tile', t, '--depth', a.depth, '--write-roofs', '--out', out / f'{t}.json'),
             ctx.logs / 'lidar' / f'{t}.log') for t in tiles
            if a.force or not (ctx.path('city') / 'Data' / 'Lidar' / f'{t}.json.gz').exists()]
    res = run_many(jobs, ctx.env(), a.workers, 'lidar roofs', retries=a.retries)
    if any(res.values()):
        print('Some tiles failed (a tile without buildings in the source data has nothing to measure).')
    if getattr(a, 'heights', False) or ctx.cfg.get('sources', {}).get('lidar', {}).get('heights'):
        # Cities without a height survey: measured heights into the prepared tiles, then the style plan again.
        ctx.step('lidar-heights', python(CITYNEXT / 'lidar_heights.py'))
    if getattr(a, 'ground', False):
        ctx.step('lidar-ground', python(CITYNEXT / 'lidar_ground.py'))
        print('The elevation grid now carries the survey\'s open ground; tiles regenerate on the next `generate --resume`.')


def cmd_aerial(a):
    ctx = Context(a)
    if not ctx.cfg.get('sources', {}).get('aerial', {}).get('service'):
        raise SystemExit('No aerial source in the city config (sources.aerial.service).')
    jobs = [(t, python(CITYNEXT / 'aerial.py', '--tile', t, *(['--res', a.res] if a.res else [])), ctx.logs / 'aerial' / f'{t}.log') for t in ctx.tiles()
            if a.force or not (ctx.path('city') / 'Data' / 'Aerial' / f'{t}.json.gz').exists()]
    run_many(jobs, ctx.env(), a.workers, 'aerial roof colours', retries=a.retries)


def cmd_overture(a):
    ctx = Context(a)
    ctx.step('overture', python(CITYNEXT / 'overture.py', *(['--release', a.release] if a.release else [])))
    print('Run `citybuild prepare` to merge the places and footprints into the tiles.')


def cmd_quality(a):
    ctx = Context(a)
    out = ctx.ws / 'reports' / 'quality'
    jobs = [(t, python(CITYNEXT / 'f6_lidar.py', '--tile', t, '--depth', a.depth, '--out', out / f'{t}.json'), ctx.logs / 'quality' / f'{t}.log')
            for t in ctx.tiles() if (ctx.path('city') / t / 'manifest.json').exists()]
    run_many(jobs, ctx.env(), a.workers, 'quality', retries=a.retries)
    ctx.step('quality-report', python(CITYNEXT / 'quality.py', out))
    print(f"Report: {ctx.ws / 'reports' / 'quality.md'} (and quality.json, quality-map.png)")


def _chunks(ctx, a):
    import math
    reg = ctx.cfg.get('region')
    if not reg:
        raise SystemExit('This workspace has no region block (see cities/tahoe-yosemite.json).')
    size = int(reg.get('chunk_m', 4000))
    if a.chunks:
        names = a.chunks.split(',')
    elif getattr(a, 'area', None):
        names = C.area_chunks(ctx.cfg, a.area)
    else:
        x0, y0, x1, y1 = ctx.cfg['world']['bounds_m']
        names = []
        for j in range(math.floor(y0 / size), math.ceil(y1 / size)):
            for i in range(math.floor(x0 / size), math.ceil(x1 / size)):
                if a.around:
                    lat, lon, r = (list(map(float, a.around.split(','))) + [6000.])[:3]
                    px, py = C.to_metres(ctx.cfg, lat, lon)
                    cx, cy = (i + .5) * size, (j + .5) * size
                    if max(abs(cx - px), abs(cy - py)) > r + size / 2:
                        continue
                names.append('r' + C.tile_id(i, j))
    # Chunks another workspace has built (its region folder holds their manifests) are left to it.
    built = {p.parent.name for d in (getattr(a, 'skip_built', None) or []) for p in Path(d).expanduser().glob('*/manifest.json')}
    return [n for n in names if n not in built]


def cmd_region(a):
    ctx = Context(a)
    names = _chunks(ctx, a)
    if a.list:
        print(f"{len(names)} chunks: {','.join(names)}")
        return
    if ctx.cfg.get('sources', {}).get('osm', {}).get('extracts'):
        # One pass over the Geofabrik extracts for every chunk first, so the chunk workers read OpenStreetMap locally.
        ctx.step('region-osm', python(REGIONAL / 'osm_extract.py', '--chunks', ','.join(names)))
    jobs = [(n, python(REGIONAL / 'chunk.py', '--chunk', n, '--trees', a.trees), ctx.logs / 'region' / f'{n}.log') for n in names
            if a.force or not (ctx.path('region') / n / 'manifest.json').exists()]
    run_many(jobs, ctx.env(), a.workers, 'region chunks', retries=a.retries)
    print(f"Chunks: {ctx.path('region')}/<chunk>/ (terrain-lod0..2, water, roads, trees, names, manifest)")


def cmd_region_route(a):
    import subprocess
    ctx = Context(a)                      # the workspace's frame: the route is printed in its latitude and longitude
    raise SystemExit(subprocess.run(python(REGIONAL / 'route.py', '--extract', str(Path(a.extract).resolve()), '--ref', a.ref, '--classes', a.classes,
                                           '--from', a.start, '--to', a.end, '--simplify-m', a.simplify_m), env=ctx.env()).returncode)


def cmd_interior(a):
    ctx = Context(a)
    for key in a.osm:
        ctx.step('interior-' + key.replace('/', '-'), python(INTERIORS / 'build.py', '--osm', key, '--host', a.host, *(['--id', a.id] if a.id else []),
                                                             *(['--osm-extract', *[str(Path(f).resolve()) for f in a.osm_extract]] if a.osm_extract else []),
                                                             *(['--overpass'] if a.overpass else []), *(['--fit', a.fit] if a.fit != 'auto' else [])))
    print(f"Interiors: {ctx.path('interiors')}/<id>/ (interior.json, lod0, lod1, collision, walkable, props, plan and cuts; plans in preview/)")


def cmd_region_render(a):
    ctx = Context(a)
    names = _chunks(ctx, a)
    exe = ctx.blender()
    out = ctx.ws / 'renders' / 'region'
    library = ctx.path('street-library')
    fix = ('build the street library (`citybuild kit`, then `citybuild streetlib --category trees`) or point '
           'paths.street-library in citybuild.json at an existing one')
    if not (library / 'catalogue.json').exists():
        print(f'WARNING: no street library at {library}, so these renders will have no trees: {fix}.', flush=True)
    env = ctx.env(device=a.device, threads=a.threads, samples=a.samples)
    ctx.step('region-render', blender(exe, REGIONAL / 'render.py', ctx.path('region'), ','.join(names), out, a.width, library), env)
    print(f'Images: {out}')
    if (out / 'render.json').exists():
        r = json.loads((out / 'render.json').read_text())
        print('  rendered: ' + ', '.join(r['views']))
        if r['left_out']:
            print('  left out (camera or target not on these chunks): ' + ', '.join(q['view'] for q in r['left_out']))
        for w in r['trees_not_drawn']:
            print(f'  WARNING: trees not drawn, {w}; {fix}.')


def cmd_structure(a):
    ctx = Context(a)
    env = ctx.env(device=a.device, threads=a.threads, samples=a.samples)
    if a.render:
        ctx.blender()
    extra = ['--render'] if a.render else []
    if a.kind == 'bridge':
        cmd = python(OPENBUILD / 'structures.py', 'bridge', a.name, *(['--deck'] if a.deck else []), *(['--wikidata', a.wikidata] if a.wikidata else []),
                     *(['--near', a.at] if a.at else []), *(['--colour', a.colour] if a.colour else []), *extra)
    else:
        if not a.at:
            raise SystemExit('A tower needs --at LAT,LON')
        cmd = python(OPENBUILD / 'structures.py', 'tower', '--at', a.at, '--name', a.name, '--legs', a.legs, *(['--wikidata', a.wikidata] if a.wikidata else []), *extra)
    ctx.step('structure-' + a.kind, cmd, env)


def cmd_import_cityjson(a):
    ctx = Context(a)
    ctx.step('import-cityjson', python(OPENBUILD / 'cityjson.py', Path(a.file).resolve(), '--id', a.id, *(['--name', a.name] if a.name else []),
                                       *(['--objects', a.objects] if a.objects else []), *(['--crs', a.crs] if a.crs else []),
                                       '--licence', a.licence, '--source-url', a.source_url))


def _manifests(city):
    import hashlib
    return {p.parent.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in Path(city).glob('e*_n*/manifest.json')}


def _stale(ctx, tiles=None):
    out = ctx.logs / 'stale.json'
    args = [x for t in (tiles or []) for x in ('--tile', t)]
    code = run(python(CITYNEXT / 'stale.py', *args), ctx.env(), ctx.logs / 'stale.log', echo=False)
    text = (ctx.logs / 'stale.log').read_text(encoding='utf-8', errors='replace').splitlines()
    rows = [ln for ln in text if ln.startswith('[') and not ln.startswith('[exit')]
    return json.loads(rows[-1]) if code == 0 and rows else []


def cmd_generate(a):
    """Generate tiles; then, by default, finish again any generated tile the run made stale (a neighbour's seam or a
    shared budget changed), and write a receipt of what changed (reports/generate-<time>.json, changed-tiles.txt)."""
    ctx = Context(a)
    tiles = ctx.tiles()
    if not tiles:
        raise SystemExit('No tiles selected')
    city = ctx.path('city')
    if not (city / 'Kit' / 'catalogue.json').exists():
        raise SystemExit('No facade kit yet: run `citybuild kit` first')
    stamp = time.strftime('%Y%m%d-%H%M%S')
    before = _manifests(city)
    stale_before = set(_stale(ctx)) if not a.no_settle else set()
    started = time.strftime('%Y-%m-%d %H:%M:%S')
    workers = min(a.workers, len(tiles))
    args = [x for t in tiles for x in ('--tile', t)] + ['--workers', workers] + (['--resume'] if a.resume else [])
    print(f'== generate {len(tiles)} tile(s) with {workers} worker(s)', flush=True)
    J.progress(f'generate: {len(tiles)} tile(s), {workers} worker(s)')
    code = run(python(CITYNEXT / 'a3_batch.py', *args), ctx.env(), ctx.logs / f'generate-{stamp}.log')
    settled = []
    if not a.no_settle:
        # Only tiles this run made stale (a neighbour's seam, a shared budget); tiles that were already stale before it
        # (older code or inputs) are the user's to regenerate.
        settled = [t for t in _stale(ctx) if t not in tiles and t not in stale_before]
        if settled:
            print(f'== finishing {len(settled)} tile(s) again that this run made stale', flush=True)
            J.progress(f'generate: finishing {len(settled)} tile(s) again')
            args = [x for t in settled for x in ('--tile', t)] + ['--workers', min(a.workers, len(settled)), '--resume']
            run(python(CITYNEXT / 'a3_batch.py', *args), ctx.env(), ctx.logs / f'generate-{stamp}-settle.log')
    after = _manifests(city)
    changed = sorted(t for t, h in after.items() if before.get(t) != h)
    still = _stale(ctx, tiles + settled)
    receipt = {'command': 'generate', 'tiles': tiles, 'workers': workers, 'resume': bool(a.resume), 'exit': code,
               'started': started, 'finished': time.strftime('%Y-%m-%d %H:%M:%S'), 'refinished': settled,
               'changed_packages': changed, 'not_current': still, 'log': f'logs/generate-{stamp}.log'}
    reports = ctx.ws / 'reports'
    reports.mkdir(exist_ok=True)
    (reports / f'generate-{stamp}.json').write_text(json.dumps(receipt, indent=1), encoding='utf-8')
    (reports / 'changed-tiles.txt').write_text(''.join(t + '\n' for t in changed), encoding='utf-8')
    print(f'generate: exit {code}; {len(changed)} package(s) changed, {len(still)} not current; receipt reports/generate-{stamp}.json')
    J.progress(f'generate: finished, {len(tiles) - len(still)} of {len(tiles)} current')
    if code or still:
        raise SystemExit(code or 1)


def cmd_validate(a):
    """The generator's own checks of delivered packages: geometry, kit cost, engineering, landmark cuts, cache freshness."""
    ctx = Context(a)
    tiles = [t for t in ctx.tiles() if (ctx.path('city') / t / 'manifest.json').exists()]
    if not tiles:
        raise SystemExit('No generated tiles selected')
    args = [x for t in tiles for x in ('--tile', t)] + ['--workers', max(1, min(a.workers, len(tiles)))]
    code = run(python(CITYNEXT / 'a3_validate.py', *args), ctx.env(), ctx.logs / 'validate.log', echo=False)
    text = (ctx.logs / 'validate.log').read_text(encoding='utf-8', errors='replace')
    failures = [ln.strip().strip('",') for ln in text.splitlines() if ': ' in ln and ln.strip().startswith('"') and ln.strip().rstrip(',').endswith('"')]
    print(f'validate: {len(tiles)} tile(s), exit {code}; log {ctx.logs / "validate.log"}')
    for f in sorted(set(failures))[:40]:
        print('  ' + f)
    if code:
        raise SystemExit(code)


def _blender_env(ctx, a):
    return ctx.env(device=a.device, threads=a.threads, samples=a.samples)


def _rendered(city, t):
    cams, manifest = city / t / 'Review' / 'cameras.json', city / t / 'manifest.json'
    return cams.exists() and cams.stat().st_mtime >= manifest.stat().st_mtime


def cmd_render(a):
    ctx = Context(a)
    exe = ctx.blender()
    city = ctx.path('city')
    tiles = [t for t in ctx.tiles() if (city / t / 'manifest.json').exists()]
    recipe = getattr(a, 'recipe', None)
    if not (a.force or recipe):
        done = [t for t in tiles if _rendered(city, t)]
        if done:
            print(f'Skipping {len(done)} tile(s) already rendered since their last generation (--force renders them again).')
        tiles = [t for t in tiles if t not in done]
    extra = (['--cpu'] if (a.device or '').upper() == 'CPU' else []) + (['--recipe', Path(recipe).resolve()] if recipe else [])
    jobs = [(t, blender(exe, CITYNEXT / 'a2_render.py', '--tile', t, '--width', a.width, '--samples', a.samples, *extra),
             ctx.logs / 'render' / f'{t}.log') for t in tiles]
    run_many(jobs, _blender_env(ctx, a), a.jobs, 'review renders', retries=a.retries)
    print(f'Images: {city}/<tile>/Review/')


def cmd_survey(a):
    ctx = Context(a)
    exe = ctx.blender()
    city = ctx.path('city')
    out = ctx.path('survey')
    tiles = [t for t in ctx.tiles() if (city / t / 'manifest.json').exists()]
    if not a.force:
        done = [t for t in tiles if (out / t / 'done.json').exists()]
        if done:
            print(f'Skipping {len(done)} tile(s) already surveyed (--force surveys them again).')
        tiles = [t for t in tiles if t not in done]

    def finished(name, code):
        if code == 0:
            (out / name).mkdir(parents=True, exist_ok=True)
            (out / name / 'done.json').write_text(json.dumps({'tile': name, 'finished': time.strftime('%Y-%m-%d %H:%M:%S')}), encoding='utf-8')
    jobs = [(t, blender(exe, CITYNEXT / 'f6_audit_render.py', '--tile', t, '--out', out / t, '--width', a.width,
                        '--samples', a.samples, '--spacing', a.spacing, *(['--limit', a.limit] if a.limit else []),
                        *(['--blend', out / t / 'scene.blend'] if a.scene_cache else [])),
             ctx.logs / 'survey' / f'{t}.log') for t in tiles]
    run_many(jobs, _blender_env(ctx, a), a.jobs, 'street survey', retries=a.retries, on_done=finished)
    print(f'Images: {out}/<tile>/')


# A cut's terrain policy asking the tile generator to clip the generated buildings it crosses (as openbuild/install.py CLIP).
CLIP_POLICY = 'Retain underlying terrain; physically clip crossing generated buildings at the cut (installed with --clip)'


def cmd_openbuild(a):
    ctx = Context(a)
    env = ctx.env(device=a.device, threads=a.threads, samples=a.samples)
    out = ctx.path('openbuild')
    if a.list is not None:
        run(python(OPENBUILD / 'openbuild.py', '--list', a.list), env, ctx.logs / 'openbuild-list.log')
        return
    if a.install_all:
        ctx.step('openbuild-install', python(OPENBUILD / 'install.py', out, *(['--clip'] if a.clip else []), '--workers', a.workers, *(['--force'] if a.force else []),
                                             '--min-version', a.min_version, *(['--report', Path(a.report).resolve()] if a.report else []),
                                             *(['--dry-run'] if a.dry_run else [])), env)
        print(f"Install log: {ctx.logs / 'openbuild-install.log'}; the tiles installed landmarks touch are rebuilt by the next `citybuild generate --resume`.")
        return
    if a.install:
        for pid in a.install:
            src, dst = out / pid, ctx.path('landmarks') / pid
            if not (src / 'landmark.json').exists():
                raise SystemExit(f'No OpenBuild package {src}')
            if dst.exists():
                shutil.rmtree(dst)
            shutil.copytree(src, dst, ignore=shutil.ignore_patterns('preview', '.preview-claim'))
            if a.clip:
                cut = json.loads((dst / 'cut.geojson').read_text(encoding='utf-8'))
                for f in cut['features']:
                    p = f.setdefault('properties', {})
                    p.setdefault('original_terrain_policy', p.get('terrain_policy'))
                    p['terrain_policy'] = CLIP_POLICY
                (dst / 'cut.geojson').write_text(json.dumps(cut, indent=1, ensure_ascii=False), encoding='utf-8')
            ctx.step(f'openbuild-validate-{pid}', python(OPENBUILD / 'validate.py', dst), env)
            print(f'Installed {pid}: tiles it touches are rebuilt by the next `citybuild generate --resume`.')
        return
    targets = []
    if a.osm:
        targets = [(k, None) for k in a.osm]
    elif a.name:
        targets = [(None, n) for n in a.name]
    else:
        cand = out / 'candidates.txt'
        ctx.step('openbuild-candidates', python(OPENBUILD / 'candidates.py', cand, *(['--notable'] if a.notable else []),
                                                  *(['--interesting'] if a.interesting else []), *(['--wide'] if a.wide else []),
                                                  *(['--wide-level', a.wide_level] if a.wide_level else [])), env)
        lines = [ln.split() for ln in cand.read_text().splitlines() if ln.strip()]
        targets = [(k, pid) for k, pid, _ in lines][: a.limit or None]
    jobs = []
    opts = [*(['--render'] if a.render else []), '--lidar', a.lidar, '--lidar-depth', a.lidar_depth, *(['--no-wikidata'] if a.no_wikidata else []),
            *(['--no-aerial'] if a.no_aerial else [])]
    for key, value in targets:
        if key:
            pid = value or key.replace('/', '-') + '-osm'
            cmd = python(OPENBUILD / 'openbuild.py', '--osm', key, '--id', pid, '--out', out / pid, *opts)
        else:
            pid = value.lower().replace(' ', '-') + '-osm'
            cmd = python(OPENBUILD / 'openbuild.py', '--name', value, '--out', out / pid, *opts)
        if not a.force and (out / pid / ('preview/sheet.jpg' if a.render else 'landmark.json')).exists():
            continue
        jobs.append((pid, cmd, ctx.logs / 'openbuild' / f'{pid}.log'))
    if a.render:
        ctx.blender()  # fail early
    run_many(jobs, env, a.workers, 'OpenBuild')
    print(f'Packages: {out}/<id>/ (preview/sheet.jpg with --render). Install a reviewed one with --install ID.')


def cmd_overview(a):
    ctx = Context(a)
    ctx.step('overview', python(CITYNEXT / 'overview.py'))
    print(f'Maps: {ctx.path("data") / "Review"}')


def cmd_run(a):
    """fetch -> prepare -> kit -> library -> lidar -> generate -> render, skipping stages already done."""
    ctx = Context(a)
    started = time.time()
    if not (ctx.path('downloads/city') / 'osm').exists() or a.refetch:
        cmd_fetch(argparse.Namespace(**{**vars(a), 'only': None, 'sequential': False}))
    if ctx.cfg.get('sources', {}).get('overture') and not (ctx.path('downloads/overture') / 'places.json.gz').exists():
        try:
            import duckdb  # noqa: F401  (Overture needs it; without it the run goes on without Overture)
            cmd_overture(argparse.Namespace(**{**vars(a), 'release': None}))
        except ImportError:
            print('Overture skipped: pip install duckdb to read it.')
    if not (ctx.path('data') / 'index.json').exists():
        cmd_prepare(argparse.Namespace(**{**vars(a), 'checks': False}))
    if not (ctx.path('city') / 'Kit' / 'catalogue.json').exists():
        cmd_kit(a)
    if not (ctx.path('library') / 'manifest.json').exists():
        cmd_library(argparse.Namespace(**{**vars(a), 'blender_assets': False}))
    if not a.no_lidar:
        cmd_lidar(argparse.Namespace(**{**vars(a), 'workers': a.lidar_workers, 'depth': 8, 'force': False}))
    if ctx.cfg.get('sources', {}).get('aerial', {}).get('service') and not a.no_aerial:
        cmd_aerial(argparse.Namespace(**{**vars(a), 'workers': min(6, a.lidar_workers), 'res': None, 'force': False}))
    cmd_generate(argparse.Namespace(**{**vars(a), 'resume': True}))
    if not a.no_render and C.find_blender(a.blender, ctx.cfg):
        cmd_render(a)
    print(f'run: done in {time.time() - started:.0f} s')


def cmd_status(a):
    ctx = Context(a)
    P = ctx.path

    def count(base, pattern):
        return len(list(Path(base).glob(pattern)))
    print(f'Workspace {ctx.ws} ({ctx.cfg.get("city")}), bounds {ctx.cfg["world"]["bounds_m"]}')
    for name, target in ctx.cfg.get('paths', {}).items():
        print(f'  {name} -> {target}')
    print(f'  downloads: osm {count(P("downloads/city"), "osm/*.json") // 2} files, civic datasets {count(P("downloads/city"), "civic/*/complete.json")}, elevation blocks {count(P("downloads/city"), "elevation/*.tif")}')
    idx = P('data') / 'index.json'
    print(f'  data: {len(json.loads(idx.read_text())["tiles"]) if idx.exists() else 0} indexed tiles')
    print(f'  kit: {"yes" if (P("city") / "Kit/catalogue.json").exists() else "no"}, library: {"yes" if (P("library") / "manifest.json").exists() else "no"}, street library: {"yes" if (P("street-library") / "catalogue.json").exists() else "no"}')
    print(f'  lidar roofs: {count(P("city"), "Data/Lidar/*.json.gz")} tiles; generated tiles: {count(P("city"), "e*_n*/manifest.json")}; reviewed: {count(P("city"), "e*_n*/Review/cameras.json")}; surveyed: {count(P("survey"), "*/done.json")}')
    print(f'  OpenBuild packages: {count(P("openbuild"), "*/landmark.json")}; installed landmarks: {count(P("landmarks"), "*/landmark.json")}')
    print(f'  Blender: {C.find_blender(None, ctx.cfg) or "not found"}')


# ------------------------------------------------------------------------------------------------ parser

def parser():
    p = argparse.ArgumentParser(prog='citybuild', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('-w', '--workspace', help='workspace folder (default: $CITYBUILD_WORKSPACE or the current folder)')
    p.add_argument('--blender', help='Blender executable (default: $CITYBUILD_BLENDER, citybuild.json, or blender on PATH)')
    p.add_argument('--progress', metavar='FILE', help='keep one human-readable progress line in FILE (for a status display)')
    p.add_argument('--nice', type=int, default=None, help='lower the priority of every job by N (POSIX nice; on Windows any N > 0 means below normal)')
    p.add_argument('--version', action='version', version='citybuild ' + __version__)
    sub = p.add_subparsers(dest='cmd', required=True, metavar='command')

    s = sub.add_parser('init', help='create a workspace for a city (optionally a smaller area of it)')
    s.add_argument('path')
    s.add_argument('--city', default='san-francisco', help='built-in city config name or a path to one (see `citybuild cities`)')
    area = s.add_mutually_exclusive_group()
    area.add_argument('--bbox', type=bbox_arg, metavar='S,W,N,E', help='limit to a latitude/longitude box')
    area.add_argument('--around', type=around_arg, metavar='LAT,LON[,RADIUS_M]', help='limit to a square around a point')
    s.add_argument('--force', action='store_true')
    s.set_defaults(func=cmd_init)

    s = sub.add_parser('cities', help='list built-in city configs'); s.set_defaults(func=cmd_cities)
    s = sub.add_parser('sources', help='list the open data sources and their licences'); s.add_argument('--city'); s.set_defaults(func=cmd_sources)

    s = sub.add_parser('fetch', help='download the open data (cached; re-run to resume)')
    s.add_argument('--only', nargs='+', choices=FETCH_STAGES)
    s.add_argument('--sequential', action='store_true', help='one source at a time instead of one host at a time in parallel')
    s.set_defaults(func=cmd_fetch)

    s = sub.add_parser('prepare', help='reduce the downloads into the elevation grid, tile data and style plan')
    s.add_argument('--checks', action='store_true', help='also run the data validation and engineering audit')
    s.add_argument('--only', nargs='+', choices=PREPARE_STEPS,
                   help='only these steps (the elevation grid alone keeps the tile data and the heights lidar wrote into it)')
    s.set_defaults(func=cmd_prepare)

    s = sub.add_parser('kit', help='build the facade kit (windows, bays, cornices, ... in 19 styles; pure Python)'); s.set_defaults(func=cmd_kit)

    s = sub.add_parser('assets', help='download the CC0 render assets (Poly Haven surface textures and a street tree)')
    s.set_defaults(func=cmd_assets)

    s = sub.add_parser('palms', help='build the procedural palms (Canary Island date palm, Mexican fan palm) in Blender')
    s.add_argument('--texture-size', type=int, default=2048)
    s.set_defaults(func=cmd_palms)

    s = sub.add_parser('streetlib', help='build the detailed procedural street library (trees, parked vehicles, transit, furniture) in Blender')
    s.add_argument('--category', nargs='+', choices=STREETLIB_CATEGORIES)
    s.add_argument('--jobs', type=int, default=len(STREETLIB_CATEGORIES), help='categories built at once (default: all)')
    s.add_argument('--threads', type=int, default=0)
    s.add_argument('--resume', action='store_true', help='skip assets already built')
    s.set_defaults(func=cmd_streetlib)

    s = sub.add_parser('library', help='build the instance library (street furniture; trees, cars and signs with --blender-assets)')
    s.add_argument('--blender-assets', action='store_true', help='also convert the Blender-made assets (needs Blender and their sources)')
    s.set_defaults(func=cmd_library)

    s = sub.add_parser('lidar', help='measure real roofs from the USGS 3DEP lidar point cloud for each tile')
    add_tiles(s)
    s.add_argument('--workers', type=int, default=min(12, CPUS), help='tiles at once (network bound; default %(default)s)')
    s.add_argument('--depth', type=int, default=8, help='EPT octree depth (8 is about 4 points per m2)')
    s.add_argument('--retries', type=int, default=1, help='run failed tiles again this many times (default %(default)s)')
    s.add_argument('--force', action='store_true')
    s.add_argument('--ground', action='store_true', help="afterwards merge the survey's open ground into the elevation grid")
    s.add_argument('--heights', action='store_true', help='afterwards write measured building heights into the prepared tiles '
                   '(always for configs with sources.lidar.heights: cities without a height survey)')
    s.set_defaults(func=cmd_lidar)

    s = sub.add_parser('aerial', help='roof colours from public-domain aerial orthoimagery (colours only, no image pixels)')
    add_tiles(s)
    s.add_argument('--workers', type=int, default=6, help='tiles at once (network bound; default %(default)s)')
    s.add_argument('--res', type=float, help='metres per pixel (default sources.aerial.res_m or 0.5)')
    s.add_argument('--retries', type=int, default=1); s.add_argument('--force', action='store_true')
    s.set_defaults(func=cmd_aerial)

    s = sub.add_parser('overture', help='Overture Maps place categories and extra footprints (needs: pip install duckdb)')
    s.add_argument('--release', help='Overture release (default: the latest)')
    s.set_defaults(func=cmd_overture)

    s = sub.add_parser('quality', help='compare generated tiles with the lidar survey (reports/quality.md, .json, -map.png)')
    add_tiles(s)
    s.add_argument('--workers', type=int, default=max(1, CPUS // 2)); s.add_argument('--depth', type=int, default=8); s.add_argument('--retries', type=int, default=0)
    s.set_defaults(func=cmd_quality)

    s = sub.add_parser('structure', help='generic generators: a suspension bridge (by OSM name) or a lattice tower (at a point)')
    s.add_argument('kind', choices=['bridge', 'tower'])
    s.add_argument('name', help='bridge: its OSM name; tower: a name for the package')
    s.add_argument('--deck', action='store_true', help='bridge: include the deck and cut the generated road out')
    s.add_argument('--at', help='tower: latitude,longitude; bridge: of several spans under one name, the one nearest this point')
    s.add_argument('--legs', type=int, default=3); s.add_argument('--wikidata', help='Wikidata item (default: through OSM, or a name search for bridges)')
    s.add_argument('--colour', choices=['black', 'blue', 'gray', 'green', 'grey', 'orange', 'red', 'silver', 'white'],
                   help='bridge: paint colour when Wikidata has none (recorded in the receipt)')
    s.add_argument('--render', action='store_true'); s.add_argument('--device', default='CPU'); s.add_argument('--threads', type=int, default=0); s.add_argument('--samples', type=int, default=24)
    s.set_defaults(func=cmd_structure)

    s = sub.add_parser('region', help='regional chunks of open country: terrain, ground cover, water, roads and trails, trees, names')
    s.add_argument('--chunks', help='chunk names, comma separated (r + the 4 km cell, e.g. rep061_nm001)')
    s.add_argument('--around', help='LAT,LON[,RADIUS_M]: chunks within the radius (default 6000)')
    s.add_argument('--area', help="an area of the config's region.areas (chunks along a road; no two areas share one)")
    s.add_argument('--skip-built', nargs='+', metavar='DIR', help="leave out chunks another workspace has built (its region folders)")
    s.add_argument('--list', action='store_true', help='print the chunks chosen and stop')
    s.add_argument('--trees', choices=['landfire', 'lidar'], default='landfire')
    s.add_argument('--workers', type=int, default=4); s.add_argument('--retries', type=int, default=1); s.add_argument('--force', action='store_true')
    s.set_defaults(func=cmd_region)

    s = sub.add_parser('region-route', help="trace a road's route from an OpenStreetMap extract, for a region area (prints JSON)")
    s.add_argument('--extract', required=True); s.add_argument('--ref', required=True, help="the road's ref, e.g. 'I 80', 'US 50', 'CA 120'")
    s.add_argument('--classes', default='motorway|trunk|primary|secondary'); s.add_argument('--from', dest='start', required=True, metavar='LAT,LON')
    s.add_argument('--to', dest='end', required=True, metavar='LAT,LON'); s.add_argument('--simplify-m', type=float, default=400.)
    s.set_defaults(func=cmd_region_route)

    s = sub.add_parser('interior', help='an explorable interior package from OpenStreetMap indoor mapping and rules (docs/interiors.md)')
    s.add_argument('--osm', nargs='+', required=True, metavar='way/ID', help='the building(s), e.g. way/160331904 for Powell Street Station')
    s.add_argument('--host', default='none', help='none (an interior with no shell, as a station under a plaza), landmark:<id> or tile-building:<id>')
    s.add_argument('--id', help='package id (default: from the name)')
    s.add_argument('--osm-extract', nargs='+', metavar='FILE', help='read OpenStreetMap from these extracts (.osm.pbf) instead of Overpass; '
                   'sources.osm.extracts in the workspace config does the same for every run')
    s.add_argument('--overpass', action='store_true', help='ask Overpass even where the workspace has extracts (three tries, short waits)')
    s.add_argument('--fit', choices=('auto', 'hall', 'glasshouse', 'mapped'), default='auto',
                   help="with a landmark host: how the interior fits its shell (auto: a glasshouse for a conservatory, the hall for a package with "
                        "an authored arcade, otherwise the mapped levels)")
    s.set_defaults(func=cmd_interior)

    s = sub.add_parser('region-render', help='review renders of regional chunks (Blender Cycles)')
    s.add_argument('--chunks'); s.add_argument('--around'); s.add_argument('--area'); s.add_argument('--skip-built', nargs='+', metavar='DIR')
    s.add_argument('--device', default='auto'); s.add_argument('--threads', type=int, default=0); s.add_argument('--samples', type=int, default=32)
    s.add_argument('--width', type=int, default=1600)
    s.set_defaults(func=cmd_region_render)

    s = sub.add_parser('import-cityjson', help='import an open CityJSON (LOD1-2) model as a landmark package')
    s.add_argument('file'); s.add_argument('--id', required=True); s.add_argument('--name'); s.add_argument('--objects'); s.add_argument('--crs')
    s.add_argument('--licence', required=True, help="the model's licence, recorded in the package"); s.add_argument('--source-url', default='')
    s.set_defaults(func=cmd_import_cityjson)

    s = sub.add_parser('generate', help='generate tile packages (glTF meshes, instances, road graph)')
    add_tiles(s)
    s.add_argument('--workers', type=int, default=CPUS, help='tiles at once, one process each (default: all %(default)s cores)')
    s.add_argument('--resume', action='store_true', help='skip tiles whose inputs and code are unchanged')
    s.add_argument('--no-settle', action='store_true', help='do not finish again the tiles this run made stale')
    s.set_defaults(func=cmd_generate)

    s = sub.add_parser('validate', help="the generator's checks of generated tiles (geometry, kit cost, engineering, freshness)")
    add_tiles(s)
    s.add_argument('--workers', type=int, default=min(4, CPUS))
    s.set_defaults(func=cmd_validate)

    s = sub.add_parser('render', help='review renders of generated tiles (Blender Cycles: aerial and street views)')
    add_tiles(s); add_render(s, 1, 0, 48, 1600)
    s.add_argument('--recipe', help='JSON {"shots": [{id, position_enu_m, target_enu_m, lens_mm, description, eye_height_m?}]} instead of the automatic views')
    s.add_argument('--force', action='store_true', help='render tiles again even when their review images are current')
    s.add_argument('--retries', type=int, default=0)
    s.set_defaults(func=cmd_render)

    s = sub.add_parser('survey', help='street survey: Cycles views every N metres along every street of a tile')
    add_tiles(s); add_render(s, max(1, CPUS // 4), 4, 6, 800)
    s.add_argument('--spacing', type=float, default=60, help='metres between cameras (default %(default)s)')
    s.add_argument('--limit', type=int, default=0, help='at most this many views per tile')
    s.add_argument('--force', action='store_true', help='survey tiles again even when done')
    s.add_argument('--scene-cache', action='store_true', help='save each tile\'s scene (scene.blend) so more views can be rendered later without rebuilding it')
    s.add_argument('--retries', type=int, default=0)
    s.set_defaults(func=cmd_survey)

    s = sub.add_parser('openbuild', help='OpenBuild: buildings and monuments from OSM 3D building parts')
    g = s.add_mutually_exclusive_group()
    g.add_argument('--list', metavar='TEXT', help='search building names')
    g.add_argument('--osm', nargs='+', metavar='way/ID', help='build these OSM buildings')
    g.add_argument('--name', nargs='+', help='build buildings by exact name')
    g.add_argument('--install', nargs='+', metavar='ID', help='install reviewed packages as landmarks (cut out of generated tiles)')
    g.add_argument('--install-all', action='store_true', help='install every package, screened (underground, empty cut, a tile not generated, '
                   'inside an installed or larger one; openbuild/install.py), with a report of what was left out and the tiles to regenerate')
    s.add_argument('--clip', action='store_true', help='with --install or --install-all: the cut clips the generated buildings it crosses '
                   '(neighbours sharing walls) instead of removing them')
    s.add_argument('--min-version', type=int, default=2, help='with --install-all: the oldest openbuild_version to install')
    s.add_argument('--report', help='with --install-all: write the report (JSON) here'); s.add_argument('--dry-run', action='store_true', help='with --install-all: screen only')
    s.add_argument('--limit', type=int, default=0, help='with no target: build only the first N candidates (nearest the origin)')
    s.add_argument('--render', action='store_true', help='preview images (Blender)')
    s.add_argument('--workers', type=int, default=max(1, CPUS // 4))
    s.add_argument('--device', default='CPU'); s.add_argument('--threads', type=int, default=4); s.add_argument('--samples', type=int, default=24)
    s.add_argument('--force', action='store_true')
    s.add_argument('--notable', action='store_true', help='with no target: also single outlines OSM marks as notable (wikidata, historic, tourism)')
    s.add_argument('--interesting', action='store_true', help='with no target: --notable plus civic, cultural, religious, school and hotel buildings, '
                   'tall ones, heritage, domes and towers, and large named buildings (openbuild/interest.py)')
    s.add_argument('--wide', action='store_true', help='with no target: --interesting plus documented, mid-rise (15 m or 5 levels), named (150 m2) '
                   'and large commercial buildings, and any the survey puts 15 m tall (prepare first; openbuild/interest.py)')
    s.add_argument('--wide-level', type=int, choices=[1, 2, 3], help='--wide with lower floors: 2 = 12 m or 4 levels, measured 12 m, named 100 m2, '
                   'commercial 500 m2; 3 = 10 m or 3 levels, measured 10 m (1 is --wide); ids of the lower levels stay the same')
    s.add_argument('--lidar', choices=['prefer', 'fill', 'off'], default='prefer', help='measured heights, roofs and levels from the lidar survey')
    s.add_argument('--lidar-depth', type=int, default=10)
    s.add_argument('--no-wikidata', action='store_true'); s.add_argument('--no-aerial', action='store_true')
    s.set_defaults(func=cmd_openbuild)

    s = sub.add_parser('overview', help='plan-view maps of the prepared data (hillshade, roads, building heights)'); s.set_defaults(func=cmd_overview)

    s = sub.add_parser('run', help='fetch, prepare, kit, library, lidar, generate and render the selected tiles')
    add_tiles(s); add_render(s, 1, 0, 48, 1600)
    s.add_argument('--workers', type=int, default=CPUS, help='generation workers (default %(default)s)')
    s.add_argument('--lidar-workers', type=int, default=min(12, CPUS))
    s.add_argument('--no-lidar', action='store_true'); s.add_argument('--no-render', action='store_true'); s.add_argument('--no-aerial', action='store_true')
    s.add_argument('--retries', type=int, default=1); s.add_argument('--force', action='store_true'); s.add_argument('--no-settle', action='store_true')
    s.add_argument('--refetch', action='store_true')
    s.set_defaults(func=cmd_run)

    s = sub.add_parser('status', help='what the workspace holds'); s.set_defaults(func=cmd_status)
    return p


def main(argv=None):
    args = parser().parse_args(argv)
    if args.progress:
        J.PROGRESS = str(Path(args.progress).expanduser().resolve())
    if args.nice is not None:
        J.NICE = args.nice
    J.stop_on_sigterm()
    try:
        args.func(args)
    except KeyboardInterrupt:
        J.stop()
        sys.exit(130)


if __name__ == '__main__':
    main()

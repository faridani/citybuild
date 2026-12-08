"""Workspaces, city configs and tile selection."""
import json
import math
import os
import shutil
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent
CITIES = PACKAGE / 'cities'


def city_configs():
    return {p.stem: p for p in sorted(CITIES.glob('*.json'))}


def load_city(name_or_path):
    p = Path(name_or_path)
    if not p.exists():
        p = city_configs().get(str(name_or_path))
        if p is None:
            raise SystemExit(f'Unknown city {name_or_path!r}; built in: {", ".join(city_configs())}')
    return json.loads(p.read_text(encoding='utf-8'))


def workspace(path=None):
    ws = Path(path or os.environ.get('CITYBUILD_WORKSPACE') or '.').resolve()
    return ws


def read_config(ws):
    p = ws / 'citybuild.json'
    if not p.exists():
        raise SystemExit(f'{ws} is not a citybuild workspace (no citybuild.json). Run: citybuild init {ws}')
    return json.loads(p.read_text(encoding='utf-8'))


def write_config(ws, cfg):
    (ws / 'citybuild.json').write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')


def to_metres(cfg, lat, lon):
    w = cfg['world']
    return (lon - w['origin_lon']) * w['east_m_per_degree'], (lat - w['origin_lat']) * w['north_m_per_degree']


def snap_bounds(cfg, x0, y0, x1, y1):
    """Bounds rounded outwards to whole tiles (elevation blocks and Overpass jobs follow the bounds)."""
    t = cfg['world']['tile_m']
    return [math.floor(x0 / t) * t, math.floor(y0 / t) * t, math.ceil(x1 / t) * t, math.ceil(y1 / t) * t]


def init(ws, city='san-francisco', bbox=None, around=None, blender=None, force=False):
    """Create a workspace with a copy of the city config, optionally limited to a smaller area.

    bbox:   (south, west, north, east) in degrees
    around: (lat, lon, radius_m)
    """
    ws.mkdir(parents=True, exist_ok=True)
    target = ws / 'citybuild.json'
    if target.exists() and not force:
        raise SystemExit(f'{target} exists; pass --force to replace it')
    cfg = load_city(city)
    full = list(cfg['world']['bounds_m'])
    if bbox:
        s, w, n, e = bbox
        x0, y0 = to_metres(cfg, s, w)
        x1, y1 = to_metres(cfg, n, e)
        cfg['world']['bounds_m'] = snap_bounds(cfg, x0, y0, x1, y1)
    elif around:
        lat, lon, r = around
        x, y = to_metres(cfg, lat, lon)
        cfg['world']['bounds_m'] = snap_bounds(cfg, x - r, y - r, x + r, y + r)
    if cfg['world']['bounds_m'] != full:
        b = cfg['world']['bounds_m']
        cfg['world']['bounds_m'] = [max(b[0], full[0]), max(b[1], full[1]), min(b[2], full[2]), min(b[3], full[3])]
        cfg['area_note'] = 'Bounds limited at init; the city data and landmarks outside them are skipped.'
        osm = cfg.get('sources', {}).get('osm')
        if osm and 'grid' in osm:
            # About one Overpass job per 5 km square of the smaller area (the city's grid is sized for all of it).
            nb = cfg['world']['bounds_m']
            osm['grid'] = [max(1, min(10, round((nb[2] - nb[0]) / 5000))), max(1, min(10, round((nb[3] - nb[1]) / 5000)))]
        # The coastline seed must lie inside the area: use its centre when the city's seed is outside it.
        b = cfg['world']['bounds_m']
        sx, sy = to_metres(cfg, cfg['domain'].get('land_lat', cfg['world']['origin_lat']), cfg['domain'].get('land_lon', cfg['world']['origin_lon']))
        if not (b[0] < sx < b[2] and b[1] < sy < b[3]):
            cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
            w = cfg['world']
            cfg['domain']['land_lat'] = w['origin_lat'] + cy / w['north_m_per_degree']
            cfg['domain']['land_lon'] = w['origin_lon'] + cx / w['east_m_per_degree']
            if b[1] >= cfg['domain'].get('clip_north_m', 1e9):
                cfg['domain'].pop('clip_north_m')   # the area lies wholly north of the city's land clip
    if blender:
        cfg['blender'] = str(blender)
    write_config(ws, cfg)
    for d in ['downloads', 'data', 'city', 'landmarks', 'logs', 'renders', 'reports']:
        (ws / d).mkdir(exist_ok=True)
    return cfg


def tile_id(i, j):
    return f'e{"p" if i >= 0 else "m"}{abs(i):03d}_n{"p" if j >= 0 else "m"}{abs(j):03d}'


def tile_ij(name):
    a, b = name.split('_')
    return (int(a[2:]) * (1 if a[1] == 'p' else -1), int(b[2:]) * (1 if b[1] == 'p' else -1))


def area_chunks(cfg, name):
    """The regional chunks of an area that follows a road (region.areas): the cells whose square meets the area's route
    widened by its half width. A cell an area listed earlier has is that area's, so no two areas share a chunk. Names
    in row order, as the whole region's."""
    from shapely.geometry import LineString, box
    reg = cfg.get('region') or {}
    size = int(reg.get('chunk_m', 4000))
    areas = reg.get('areas', [])
    if name not in [a['name'] for a in areas]:
        raise SystemExit(f"No area {name!r} in this workspace's region.areas; it has: {', '.join(a['name'] for a in areas) or 'none'}")
    taken = set()
    for a in areas:
        zone = LineString([to_metres(cfg, lat, lon) for lat, lon in a['route']]).buffer(float(a.get('half_width_m', 10000)))
        x0, y0, x1, y1 = zone.bounds
        cells = [(i, j) for j in range(math.floor(y0 / size), math.ceil(y1 / size)) for i in range(math.floor(x0 / size), math.ceil(x1 / size))
                 if (i, j) not in taken and box(i * size, j * size, (i + 1) * size, (j + 1) * size).intersects(zone)]
        if a['name'] == name:
            return ['r' + tile_id(i, j) for i, j in cells]
        taken |= set(cells)


def role(ws, cfg, name):
    """A workspace folder, or where the config's "paths" maps that role (see engine/world.py)."""
    p = (cfg or {}).get('paths', {}).get(name)
    return Path(os.path.expanduser(p)) if p else ws / name


def indexed_tiles(ws, cfg=None):
    p = role(ws, cfg if cfg is not None else read_config(ws), 'data') / 'index.json'
    if not p.exists():
        raise SystemExit('No data/index.json yet: run `citybuild prepare` first.')
    return [t['id'] for t in json.loads(p.read_text(encoding='utf-8'))['tiles']]


def select_tiles(ws, cfg, tiles=None, around=None, all_tiles=False):
    """Tiles from --tiles, --around LAT,LON[,RADIUS] or --all; default: the config's trial tiles. Nearest the origin first."""
    have = set(indexed_tiles(ws, cfg))
    if all_tiles:
        names = list(have)
    elif tiles:
        names = [t.strip() for part in tiles for t in part.split(',') if t.strip()]
    elif around:
        lat, lon, r = around
        x, y = to_metres(cfg, lat, lon)
        t = cfg['world']['tile_m']
        names = [tile_id(i, j) for i in range(math.floor((x - r) / t), math.floor((x + r) / t) + 1)
                 for j in range(math.floor((y - r) / t), math.floor((y + r) / t) + 1)]
    else:
        names = cfg.get('trial_tiles', [])
    missing = [n for n in names if n not in have]
    if missing and not around:
        print('Not in this workspace\'s tile index (outside the city or the bounds):', ' '.join(missing))
    names = [n for n in dict.fromkeys(names) if n in have]
    return sorted(names, key=lambda n: (math.hypot(tile_ij(n)[0] + .5, tile_ij(n)[1] + .5), n))


def find_blender(explicit=None, cfg=None):
    for cand in [explicit, os.environ.get('CITYBUILD_BLENDER'), (cfg or {}).get('blender'), shutil.which('blender'),
                 '/Applications/Blender.app/Contents/MacOS/Blender']:
        if cand and Path(cand).exists():
            return Path(cand)
    return None

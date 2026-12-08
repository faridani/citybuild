"""Writes an interior package (citybuild-interior/1): the meshes, plan.geojson, cuts.geojson, instances.json.gz,
interior.json and plan sheets per level in preview/ (docs/interiors.md)."""
import gzip
import hashlib
import json
import math
import time

import numpy as np
import shapely
from shapely.geometry import Point, mapping, shape
from shapely.ops import unary_union

from common import CONFIG, DATA, OUT, rel, write_json
import instancing
import reach

LOD = {'lod0_within_m': 60, 'lod1_within_m': 150}
LIMITS = {'lod0.glb.gz': 300000, 'lod1.glb.gz': 60000, 'collision.glb.gz': 40000}


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def level_name(it, q):
    if q in getattr(it, 'level_names', {}):
        return it.level_names[q]
    kinds = {s['kind'] for s in it.space if s['level'] == q}
    if 'platform' in kinds:
        rails = {t['tags'].get('railway') for t, *_ in it.trackbeds.get(q, [])}
        return 'platforms' + (' (subway)' if 'subway' in rails else ' (light rail)' if 'light_rail' in rails else '')
    if q > -1:
        return 'ground floor' if it.host.get('kind') == 'landmark' else 'plaza level'
    return 'concourse' if 'corridor' in kinds or 'hall' in kinds else 'rooms'


def entries_json(it):
    out = []
    for q, es in sorted(it.entry_points.items(), key=lambda kv: str(kv[0])):
        for e in es:
            o, i = e['outside'], e['inside']
            facing = math.degrees(math.atan2(i[1] - o[1], i[0] - o[0]))
            cut = next((f['properties']['id'] for f in it.cuts if f['properties']['id'] == e['id']), None)
            out.append({'id': e['id'], 'kind': e['kind'], 'level': 0. if q == 'street' else q,
                        'outdoor_anchor_enu_m': [round(v, 2) for v in o], 'outdoor_floor_m': round(o[2], 2),
                        'inside_enu_m': [round(v, 2) for v in i], 'facing_degrees_enu': round(facing, 1),
                        'clear_width_m': round(e['width'], 2), 'clear_height_m': 2.4 if e['kind'] != 'lift' else 2.1,
                        **({'opening': f'cuts.geojson#{cut}'} if cut else {}),
                        **({'note': 'Leads into a neighbouring building at this level, which this package does not model.'} if e['kind'] == 'building_door' else {}),
                        **({'ground_read_m': e['ground_read_m'], 'ground_note': 'The elevation grid in front of the door; its 2 m cells blur the steps there, so the outdoor floor is taken flush with the floor inside.'} if 'ground_read_m' in e and e['kind'] == 'door' else {}),
                        'source': e['source']})
    return out


def sheet(it, area, pieces, folder):
    """A plan per level: spaces by kind, walls, connectors, entries, and the floor the cat can reach."""
    (folder / 'preview').mkdir(parents=True, exist_ok=True)       # before any sheet: a building may have no level plan
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from mesh import polygons
    from matplotlib.path import Path as MPath
    from matplotlib.patches import PathPatch
    colours = {'platform': '#c9c2b2', 'corridor': '#d9d4c7', 'hall': '#d9d4c7', 'room': '#e6dcc8'}

    def fill(ax, g, **kw):
        for p in polygons(g):
            verts, codes = [], []
            for ring in [p.exterior] + list(p.interiors):
                c = list(ring.coords)
                verts += c; codes += [MPath.MOVETO] + [MPath.LINETO] * (len(c) - 2) + [MPath.CLOSEPOLY]
            ax.add_patch(PathPatch(MPath(verts, codes), **kw))
    files = []
    for q in sorted(it.floor, reverse=True):
        fig, ax = plt.subplots(figsize=(10, 8), dpi=100)
        for s in it.space:
            if s['level'] != q:
                continue
            fill(ax, s['geometry'], color=colours.get(s['kind'], '#ddd'), lw=0)
        if area.get(q) is not None:
            fill(ax, area[q], color='#7fb069', alpha=.55, lw=0)
        for t, line, bed, *_ in it.trackbeds.get(q, []):
            fill(ax, bed, color='#6b6b6b', alpha=.6, lw=0)
            ax.plot(*line.xy, color='#333', lw=1)
        for g in it.obstacles.get(q, []):
            fill(ax, g, color='#222', lw=0)
        for c in it.conn:
            if c['kind'] == 'lift' or q not in c['levels']:
                continue
            a, b = c['top'], c['top'] + c['down'] * c.get('run_m', 5)
            ax.annotate('', xy=b, xytext=a, arrowprops=dict(arrowstyle='->', color='#b5651d' if c['kind'] == 'escalator' else '#1d5fb5', lw=1.5))
        for e in it.entry_points.get(q, []) + (it.entry_points.get('street', []) if q == max(it.floor) else []):
            ax.plot(e['outside'][0], e['outside'][1], marker='v', color='#c0392b', ms=7)
        for l in getattr(it, 'lifts', []):
            if q in l['levels']:
                ax.fill(*l['shaft'].exterior.xy, color='#8e44ad', lw=0)
        ax.set_aspect('equal'); ax.set_xticks([]); ax.set_yticks([])
        ax.set_title(f"{level_name(it, q)}: level {q:g}, floor {it.z[q]:.2f} m over the datum; green = reachable by the cat", fontsize=9)
        p = folder / 'preview' / f'plan-level-{q:g}.png'
        p.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(p, bbox_inches='tight'); plt.close(fig)
        files.append(p)
    # A long section: every walkable triangle projected on the interior's long axis, and the street above.
    from build import oriented_axes
    c, u, L, W = oriented_axes(it.outline)
    fig, ax = plt.subplots(figsize=(16, 6), dpi=100)
    colours = {'floor_terrazzo': '#8c7f6a', 'platform_floor': '#6b6b6b', 'stair': '#1d5fb5', 'steel': '#b5651d', 'concrete': '#444'}
    for m, (v, n, t) in it.walk.parts.items():
        if not v:
            continue
        V = np.concatenate(v)
        x = (V[:, 0] - c[0]) * u[0] + (V[:, 1] - c[1]) * u[1]
        for k in range(0, len(V), 3):
            ax.fill(x[k:k + 3], V[k:k + 3, 2], color=colours.get(m, '#999'), lw=.2)
    xs = np.linspace(-L / 2 - 20, L / 2 + 20, 200)
    ax.plot(xs, [float(it.H(*(c + u * x))) for x in xs], color='#2e7d32', lw=1.5, label='ground (street, plaza) along the axis')
    for q in sorted(it.floor):
        ax.text(-L / 2 - 18, it.z[q] + .3, f'{level_name(it, q)} {it.z[q]:.1f} m', fontsize=8)
    lo, hi = ax.get_ylim()
    if hi - lo < 3.:                     # one floor on level ground: a few metres round it (a flat range blows the figure up)
        ax.set_ylim((lo + hi) / 2 - 3., (lo + hi) / 2 + 3.)
    ax.set_xlabel('metres along the long axis'); ax.set_ylabel('metres over the datum'); ax.legend(loc='lower right', fontsize=8)
    ax.set_title('Long section: floors (brown), platforms (grey), stairs (blue), escalators (orange); green: the ground above', fontsize=9)
    sp = folder / 'preview' / 'section.png'
    fig.savefig(sp, bbox_inches='tight'); plt.close(fig)
    files.append(sp)
    return files


def material(v):
    """A palette entry for interior.json. Foliage also gives the colour of a leaf's underside, paler and greyer than its
    upper side, and how much light passes through it (a two-sided material that lets a little light through)."""
    out = {'kind': v[0], 'base_color_linear': v[1], 'roughness': v[2], **({'glow': v[3]} if len(v) > 3 else {})}
    if v[0] == 'foliage':
        luma = .2126 * v[1][0] + .7152 * v[1][1] + .0722 * v[1][2]
        out.update(underside_color_linear=[round(min(1., (.7 * c + .3 * luma) * 1.3 + .01), 4) for c in v[1]], translucency=.25)
    return out


def write(it, pid, key, tags, osm_path, t0):
    folder = OUT / pid
    folder.mkdir(parents=True, exist_ok=True)
    validation, area, pieces = reach.check(it, it.rules['cat'])
    c = it.outline.centroid
    origin = [round(c.x, 2), round(c.y, 2), 0.]
    pal = {k: tuple(v[1:]) for k, v in it.palette.items()}
    files = {}
    for name, mesh in (('lod0.glb.gz', it.visual), ('lod1.glb.gz', it.lod1), ('collision.glb.gz', it.coll), ('walkable.glb.gz', it.walk), ('props.glb.gz', it.props)):
        if not any(v for v, n, t in mesh.parts.values()):
            (folder / name).unlink(missing_ok=True)                  # nothing of this kind (a glasshouse's props)
            files[name] = {'triangles': 0, 'bytes': 0, 'sha256': None}
            continue
        tris = mesh.write(folder / name, pal, origin)
        files[name] = {'triangles': int(tris), 'bytes': (folder / name).stat().st_size, 'sha256': sha(folder / name)}
    (folder / 'instances.json.gz').write_bytes(gzip.compress(json.dumps(it.instances, separators=(',', ':')).encode(), 6, mtime=0))
    asset_records, instanced = instancing.write(it, folder, pal, rel) if getattr(it, 'assets', None) else ([], {'lod0': 0, 'lod1': 0})
    write_json(folder / 'plan.geojson', {'type': 'FeatureCollection', 'coordinate_system': 'global ENU metres; not RFC7946 longitude/latitude',
                                         'features': it.features + [{'type': 'Feature', 'geometry': mapping(Point(e['outside'][:2])), 'properties': {
                                             'feature': 'entry', 'id': e['id'], 'kind': e['kind']}} for es in it.entry_points.values() for e in es]}, True)
    write_json(folder / 'cuts.geojson', {'type': 'FeatureCollection', 'coordinate_system': 'global ENU metres; not RFC7946 longitude/latitude',
                                         'features': it.cuts}, True)
    sheets = sheet(it, area, pieces, folder)
    over = {k: v['triangles'] for k, v in files.items() if k in LIMITS and v['triangles'] > LIMITS[k]}
    validation.update({'budgets': {k: f"{files[k]['triangles']}/{v}" for k, v in LIMITS.items()}, 'over_budget': over,
                       'lettering': 'none (sign faces are blank)', 'ceiling_above_ground': exposure(it)})
    validation.update(getattr(it, 'instance_fit', {}))
    if getattr(it, 'shell', None):
        res = it.shell['reservation'].buffer(.01)
        out = 0
        for V in [np.concatenate(v) for mesh in (it.visual, it.props) for v, n, t in mesh.parts.values() if v] + ([instancing.vertices(it)] if asset_records else []):
            out += int((~shapely.contains_xy(res, V[:, 0], V[:, 1])).sum())
        validation['outside_host_vertices'] = out
    doc = {
        'schema': 'citybuild-interior/1', 'id': pid, 'name': tags.get('name'), 'osm': key, 'host': it.host, 'origin_enu_m': origin,
        'levels': [{'index': q, 'name': level_name(it, q), 'floor_m': round(it.z[q], 2),
                    'ceiling_m': round(max(s['ceiling_m'] for s in it.space if s['level'] == q), 2),
                    'source': it.level_sources.get(q)} for q in sorted(it.floor, reverse=True)],
        'street_m': round(it.street_m if getattr(it, 'street_m', None) is not None else it.z[0.], 2),
        'entries': entries_json(it), 'lights': it.lights,
        'materials': {k: material(v) for k, v in it.palette.items()},
        'rules': {k: v for k, v in it.rules.items() if k != 'cat'}, 'validation': validation, 'lod': LOD,
        'instances': {'file': 'instances.json.gz', 'count': len(it.instances),
                      'street': {'count': sum(1 for i in it.instances if i.get('library', 'street') == 'street'),
                                 'assets': sorted({i['asset'] for i in it.instances if i.get('library', 'street') == 'street'}), 'library': 'street library catalogue ids'},
                      'package': {'count': sum(1 for i in it.instances if i.get('library') == 'package'), 'assets': len(asset_records),
                                  'triangles_if_all_lod0': instanced['lod0'], 'triangles_if_all_lod1': instanced['lod1']}},
        **({'assets': asset_records} if asset_records else {}),
        'sources': [{'what': 'indoor mapping: levels, rooms, corridors, platforms, walls, fare gates, stairs, escalators, lifts, entrances, tracks, fittings (no names used)',
                     'url': 'https://www.openstreetmap.org/', 'licence': 'ODbL 1.0', 'file': rel(osm_path), 'sha256': sha(osm_path),
                     **({'via': it.osm_via} if getattr(it, 'osm_via', None) else {})},
                    {'what': 'the street and open plaza heights', 'url': CONFIG.get('sources', {}).get('elevation', {}).get('service'),
                     'licence': 'Public domain (USGS 3DEP)', 'file': rel(DATA / 'elevation-cm.npy')}] +
                   ([{'what': f"{it.shell.get('what', 'the host shell')} ({it.host['id']})" if getattr(it, 'shell', None) else it.host['id'],
                      'files_sha256': it.host.get('package_sha256')}] if it.host.get('kind') == 'landmark' else []),
        'notes': it.notes, 'files': files, 'preview': [rel(p) for p in sheets]}    # no build time: a second run is byte-identical
    write_json(folder / 'interior.json', doc, True)
    print('INTERIOR', pid, json.dumps({'levels': len(doc['levels']), 'entries': len(doc['entries']), 'lights': len(it.lights),
                                       'reachable': validation['reachable_spaces'], 'triangles': {k: v['triangles'] for k, v in files.items()},
                                       'seconds': round(time.time() - t0, 1)}), flush=True)
    return doc


def exposure(it, slab=.4, step=2.):
    """Where a space's ceiling (and the slab above it) would stand above the ground over it: per space, the share of a
    2 m grid of points inside it, and the most it stands above. Levels open to the sky are left out, and so is ground
    within 5 m of an opening (a sunken plaza, a stair well), where 2 m cells read the pit rather than a roof."""
    out = []
    if it.host.get('kind') != 'none':
        return out                    # a host's interior stands above ground inside its shell
    for sp in it.space:
        if sp['level'] in it.open_levels:
            continue
        g = sp['geometry']
        x0, y0, x1, y1 = g.bounds
        xs, ys = np.meshgrid(np.arange(x0 + step / 2, x1, step), np.arange(y0 + step / 2, y1, step))
        inside = np.array([g.contains(Point(x, y)) for x, y in zip(xs.ravel(), ys.ravel())]) if xs.size else np.zeros(0, bool)
        if not inside.any():
            continue
        px, py = xs.ravel()[inside], ys.ravel()[inside]
        # Not where the ground is an opening: within 3 m of a plaza open to the sky or of a ground opening (a stair well).
        holes = unary_union([o['geometry'] for o in it.d.get('open', [])] + [shape(f['geometry']) for f in it.cuts]).buffer(5.)
        keep = ~shapely.contains_xy(holes, px, py) if not holes.is_empty else np.ones(len(px), bool)
        if not keep.any():
            continue
        ground = it.H(px[keep], py[keep])
        over = sp['ceiling_m'] + slab - ground
        if (over > 0).any():
            out.append({'space': sp['id'], 'level': sp['level'], 'share': round(float((over > 0).mean()), 3), 'most_m': round(float(over.max()), 2)})
    return out


OUTPUTS = ('interior.json', 'lod0.glb.gz', 'lod1.glb.gz', 'collision.glb.gz', 'walkable.glb.gz', 'props.glb.gz', 'plan.geojson',
           'cuts.geojson', 'instances.json.gz')


def shells_of(key):
    """The workspace's landmark packages built from this OpenStreetMap building (their sources name its address)."""
    from common import LANDMARKS
    url = f'https://www.openstreetmap.org/{key}'
    out = []
    for f in sorted(LANDMARKS.glob('*/landmark.json')) if LANDMARKS.exists() else []:
        try:
            if any(s.get('url') == url for s in json.loads(f.read_text(encoding='utf-8')).get('sources', [])):
                out.append(f.parent.name)
        except (ValueError, OSError):
            continue
    return out


def skip(it, pid, key, tags, osm_path, data, census=None):
    """A building with no space to build on any level has no package: its folder holds only skipped.json, saying why,
    what the map has (indoor.census) and which landmark shells the workspace has for it, so a pipeline knows not to try
    it again. Outputs of an earlier try are removed. Why, in turn: its mapped spaces are all at level 0 or above while
    an interior with host none builds only the levels below the street (a station; such a building needs its shell as
    host, which fits its mapped levels: mapped.py); or its rooms are mapped as points; or it maps no space at all."""
    folder = OUT / pid
    if folder.exists():
        for name in OUTPUTS:
            (folder / name).unlink(missing_ok=True)
        for sub_ in ('preview', 'assets'):
            if (folder / sub_).exists():
                for f in (folder / sub_).iterdir():
                    if f.is_file() and f.suffix in ('.png', '.gz'):
                        f.unlink()
                if not any((folder / sub_).iterdir()):
                    (folder / sub_).rmdir()
    folder.mkdir(parents=True, exist_ok=True)
    c = census or {}
    up, down = c.get('areas_level_0_or_above', 0), c.get('areas_below_ground', 0)
    if it.host.get('kind') == 'none' and up and not down:
        reason = (f"its {up} mapped space{'s' if up != 1 else ''} in the building {'are' if up != 1 else 'is'} at level 0 or above, and an "
                  'interior with host none builds only the levels below the street (a station): it needs its shell as host '
                  '(--host landmark:<id>, one of shells), which fits its mapped levels')
    elif c.get('points') and not (up or down or c.get('areas_without_level')):
        reason = 'its rooms are mapped as points, not areas'
    else:
        reason = 'its indoor mapping gives no space on any level'
    doc = {'schema': 'citybuild-interior-skipped/1', 'id': pid, 'osm': key, 'reason': reason, 'indoor_mapping': c, 'shells': shells_of(key),
           'mapped': {k: len(v) for k, v in data.items()},
           'building': {k: v for k, v in tags.items() if k in ('building', 'building:levels', 'amenity', 'public_transport', 'railway', 'shop', 'tourism')},
           'sources': [{'what': 'indoor mapping', 'url': 'https://www.openstreetmap.org/', 'licence': 'ODbL 1.0', 'file': rel(osm_path), 'sha256': sha(osm_path),
                        **({'via': it.osm_via} if getattr(it, 'osm_via', None) else {})}]}
    write_json(folder / 'skipped.json', doc, True)
    print('INTERIOR SKIPPED', pid, json.dumps({'osm': key, 'reason': reason, 'indoor_mapping': c, 'shells': doc['shells']}), flush=True)
    return doc

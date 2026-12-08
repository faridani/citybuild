"""OpenStreetMap's indoor mapping around one building, read into levels, spaces, barriers, connectors, entrances, doors,
fittings and tracks (local ENU metres). Tags only: no names leave this module except for the receipt's own record.

Simple Indoor Tagging: indoor=room|corridor|area|level spaces with level (and repeat_on); indoor=wall and barrier lines;
highway=steps (with conveying for escalators, step_count, incline), highway=elevator and building=elevator; doors and
entrances (door, entrance, railway=subway_entrance); railway=platform areas; tracks (railway=subway|light_rail|rail)."""
import json
import re
import urllib.parse

from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union
import shapely

from common import DL, LAT, LON, EAST, NORTH, fetch, read_json, xy

OVERPASS = 'https://overpass-api.de/api/interpreter'
SELECT = ('nwr[indoor]', 'nwr[level]', 'nwr["level:ref"]', 'nwr[repeat_on]', 'nwr[room]', 'nwr[door]', 'node[entrance]',
          'nwr[railway~"subway_entrance|platform|subway|light_rail|rail|tram|train_station_entrance"]', 'nwr[public_transport]',
          'nwr[conveying]', 'nwr[highway~"^(steps|elevator|footway|corridor|pedestrian)$"]', 'nwr[barrier]', 'nwr[building]',
          'nwr["building:part"]')
SPACE = {'room': 'room', 'corridor': 'corridor', 'area': 'hall', 'level': 'hall'}
TRACKS = ('subway', 'light_rail', 'rail')


def levels(v):
    """Level numbers in an OSM level value: '-1', '-2;-1', '0-2', '-1;-0.9;0'."""
    out = set()
    for tok in str(v or '').replace(',', ';').split(';'):
        tok = tok.strip()
        m = re.fullmatch(r'(-?\d+(?:\.\d+)?)\s*-\s*(-?\d+(?:\.\d+)?)', tok)
        if m and float(m.group(1)) < float(m.group(2)):
            a, b = float(m.group(1)), float(m.group(2))
            out |= {float(x) for x in range(int(a), int(b) + 1)}
            continue
        try:
            out.add(float(tok))
        except ValueError:
            pass
    return sorted(out)


def query(outline, pad=120.):
    """The Overpass request for indoor mapping in the outline's box widened by pad metres."""
    x0, y0, x1, y1 = outline.bounds
    s, w = LAT + (y0 - pad) / NORTH, LON + (x0 - pad) / EAST
    n, e = LAT + (y1 + pad) / NORTH, LON + (x1 + pad) / EAST
    b = f'{s:.6f},{w:.6f},{n:.6f},{e:.6f}'
    return '[out:json][timeout:120];(' + ''.join(f'{q}({b});' for q in SELECT) + ');out geom;'


def download(key, outline):
    path = DL / 'osm' / (key.replace('/', '-') + '.json')
    fetch(OVERPASS, path, urllib.parse.urlencode({'data': query(outline)}).encode())
    return path, read_json(path)['elements']


def geometry(e):
    if e['type'] == 'node':
        return Point(xy(e['lon'], e['lat']))
    if e['type'] == 'relation':
        outer = [shapely.make_valid(Polygon([xy(p['lon'], p['lat']) for p in m['geometry'] if p])) for m in e.get('members', [])
                 if m.get('role') == 'outer' and len(m.get('geometry') or []) >= 4]
        inner = [Polygon([xy(p['lon'], p['lat']) for p in m['geometry'] if p]) for m in e.get('members', [])
                 if m.get('role') == 'inner' and len(m.get('geometry') or []) >= 4]
        if not outer:
            return None
        g = unary_union(outer)
        return g.difference(unary_union(inner)) if inner else g
    pts = [xy(p['lon'], p['lat']) for p in e.get('geometry', []) if p]
    if len(pts) >= 4 and pts[0] == pts[-1]:
        return shapely.make_valid(Polygon(pts))
    return LineString(pts) if len(pts) >= 2 else None


def parse(elements, outline, near=25.):
    """Everything within near metres of the outline, by kind; each item keeps its OSM key and the tags the build uses."""
    zone = outline.buffer(near)
    out = {'spaces': [], 'barriers': [], 'connectors': [], 'openings': [], 'fittings': [], 'tracks': []}
    for e in sorted(elements, key=lambda q: (q['type'], q['id'])):
        t = e.get('tags', {})
        key = f"{e['type']}/{e['id']}"
        g = geometry(e)
        if g is None or g.is_empty or not g.intersects(zone):
            continue
        lv = levels(t.get('level'))
        area = g.geom_type in ('Polygon', 'MultiPolygon')
        rec = {'osm': key, 'levels': lv, 'geometry': g, 'tags': {k: v for k, v in t.items() if k in (
            'indoor', 'access', 'incline', 'conveying', 'step_count', 'width', 'handrail', 'door', 'entrance', 'railway', 'barrier',
            'network', 'amenity', 'vending', 'information', 'repeat_on', 'location', 'layer', 'wheelchair', 'highway', 'building', 'tunnel')}}
        if t.get('highway') in ('steps', 'elevator') or 'conveying' in t or t.get('building') == 'elevator':
            out['connectors'].append(rec)
        elif t.get('railway') in TRACKS and not area:
            out['tracks'].append(rec)
        elif t.get('railway') == 'platform' and area and lv and lv[0] < 0:
            rec['kind'] = 'platform'
            out['spaces'].append(rec)
        elif t.get('indoor') in SPACE and area and lv:
            rec['kind'] = SPACE[t['indoor']]
            out['spaces'].append(rec)
        elif (t.get('indoor') == 'wall' or t.get('barrier') in ('fence', 'wall', 'turnstile', 'gate', 'handrail', 'retaining_wall')) and not area:
            rec['kind'] = 'fare_gates' if t.get('barrier') in ('turnstile', 'gate') else 'wall' if t.get('indoor') == 'wall' else t.get('barrier')
            out['barriers'].append(rec)
        elif e['type'] == 'node' and (t.get('railway') == 'subway_entrance' or 'entrance' in t or 'door' in t):
            out['openings'].append(rec)
        elif e['type'] == 'node' and lv and (t.get('amenity') in ('vending_machine', 'toilets', 'telephone', 'police', 'atm')
                                             or t.get('information') in ('office', 'map', 'board')):
            out['fittings'].append(rec)
    return out

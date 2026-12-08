"""Can the cat reach every space? Per level, the floor it can stand on (the floor less stairwells, kept the capsule's
radius from walls, partitions, barriers and fittings) falls into connected pieces; stairs (risers within its step),
escalators (inclines within its walkable slope) and lifts join pieces across levels; entries are where it starts."""
import numpy as np
from shapely.geometry import Point
from shapely.ops import unary_union

from mesh import polygons
import indoor


def check(it, cat):
    r = cat['radius_m']
    pieces, where = {}, {}
    for q, fl in it.floor.items():
        holes = unary_union(it.holes.get(q, [])) if it.holes.get(q) else None
        stand = fl.difference(holes) if holes is not None else fl
        land = [Point(c['top_point']).buffer(.8) for c in it.conn if c['kind'] != 'lift' and c['levels'][1] == q]
        land += [Point(c['bottom_point']).buffer(.8) for c in it.conn if c['kind'] != 'lift' and c['levels'][0] == q]
        stand = unary_union([stand] + land).intersection(fl.buffer(2.0))
        free = stand.buffer(-r)
        obstacles = [g for g in it.obstacles.get(q, []) if g is not None and not g.is_empty]
        if obstacles:
            free = free.difference(unary_union(obstacles).buffer(r))
        pieces[q] = [p for p in polygons(free) if p.area > .05]
    nodes = [(q, i) for q, ps in pieces.items() for i in range(len(ps))]
    index = {n: k for k, n in enumerate(nodes)}
    parent = list(range(len(nodes)))

    def find(k):
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    def union(a, b):
        parent[find(a)] = find(b)

    def piece_at(q, p, within=.6):
        if q not in pieces:
            return None
        best = min(((pp.distance(p), i) for i, pp in enumerate(pieces[q])), default=(None, None))
        return index[(q, best[1])] if best[0] is not None and best[0] <= within else None

    links, broken = 0, []
    for c in it.conn:
        if c['kind'] == 'lift':
            continue
        a = piece_at(c['levels'][1], Point(c['top_point'])) if c['levels'][1] in pieces else 'street'
        b = piece_at(c['levels'][0], Point(c['bottom_point']))
        ok = (c['kind'] == 'escalator' and it.rules['escalator_incline_degrees'] <= cat['walkable_degrees']) or \
             (c['kind'] == 'stairs' and c.get('riser', 1) <= cat['step_m'])
        if a is None or b is None or not ok:
            broken.append(c['src']['osm'])
            continue
        if a == 'street':
            c['_street_piece'] = b
            continue
        union(a, b); links += 1
    for l in getattr(it, 'lifts', []):
        ends = [piece_at(q, l['shaft'].centroid, within=3.) for q in l['levels'] if q in pieces]
        ends = [e for e in ends if e is not None]
        for e in ends[1:]:
            union(ends[0], e); links += 1
        l['_pieces'] = ends
    seeds = []
    for q, es in it.entry_points.items():
        for e in es:
            if q == 'street':
                c = next((c for c in it.conn if c['kind'] != 'lift' and e['source'].startswith(c['src']['osm'])), None)
                k = c.get('_street_piece') if c else None
                if k is None:
                    l = next((l for l in getattr(it, 'lifts', []) if e['source'] == l['id']), None)
                    k = l['_pieces'][0] if l and l.get('_pieces') else None
            else:
                k = piece_at(q, Point(e['inside'][:2]))
            e['_piece'] = k
            if k is not None and e['kind'] != 'building_door':
                seeds.append(k)
    roots = {find(k) for k in seeds}
    reached = [nodes[k] for k in range(len(nodes)) if find(k) in roots]
    area = {q: unary_union([pieces[q][i] for (qq, i) in reached if qq == q]) for q in pieces}
    rows, unreachable = 0, []
    for s in it.space:
        g = s['geometry']
        hit = area.get(s['level'])
        got = g.intersection(hit).area if hit is not None and not hit.is_empty else 0.
        if got >= min(.5, .2 * g.area):
            rows += 1
        else:
            unreachable.append({'space': s['id'], 'level': s['level'], 'kind': s['kind'], 'area_m2': round(g.area, 1)})
    closed = closed_spaces(it, unreachable)
    steps = [e for es in it.entry_points.values() for e in es]
    step_in = [round(abs(e['outside'][2] - e['inside'][2]), 2) for e in steps if e['kind'] in ('door', 'building_door', 'lift')]
    return {'cat': cat, 'reachable_spaces': f'{rows}/{len(it.space) - len(closed)}',
            'unreachable': [u for u in unreachable if u['space'] not in closed],
            'closed': [{**u, 'why': closed[u['space']]} for u in unreachable if u['space'] in closed],
            'pieces': {str(q): len(ps) for q, ps in pieces.items()}, 'links': links, 'connectors_not_joined': broken,
            'entries_joined': sum(1 for e in steps if e.get('_piece') is not None), 'entries': len(steps),
            'stairs_ok': all(rr <= .175 and t >= .20 for rr, t in it.stairs_checked),
            'max_riser_m': round(max([rr for rr, t in it.stairs_checked] or [0]), 3), 'min_tread_m': round(min([t for rr, t in it.stairs_checked] or [0]), 3),
            'max_step_in_m': max(step_in or [0.]), 'reached_area_m2': {str(q): round(g.area, 1) for q, g in area.items()}}, area, pieces


def closed_spaces(it, unreachable):
    """The unreachable spaces the map closes, by id, with why: a restricted access (indoor.RESTRICTED: staff rooms,
    fenced passages), or no way in but through such spaces (no reachable corridor, hall or platform beside it, and a
    closed space beside it). They count apart from the spaces the cat must reach."""
    gone = {u['space'] for u in unreachable}
    by_id = {s['id']: s for s in it.space}
    closed = {k: f"access={by_id[k]['access']}" for k in gone if str(by_id[k].get('access') or '') in indoor.RESTRICTED}

    def beside(s):
        return [o for o in it.space if o is not s and o['level'] == s['level']
                and s['geometry'].boundary.intersection(o['geometry'].buffer(.25)).length >= .5]
    grew = True
    while grew:
        grew = False
        for k in sorted(gone - set(closed)):
            nb = beside(by_id[k])
            if any(o['id'] in closed for o in nb) and not any(o['kind'] != 'room' and o['id'] not in gone for o in nb):
                closed[k] = 'only through closed spaces'
                grew = True
    return closed

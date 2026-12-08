"""Wall and trim colours for OpenBuild landmarks from the tile generator's own facade schemes, so a landmark reads as
part of the street it replaces a generated building in.

SCHEMES is citynext/a2_kit.SCHEMES, in the same order (tests check that they stay equal): muted linear-light body, trim
and accent pigments. The tile generator gives each generated building one of them in its style plan
(data/a2-style-plan.json.gz: neighbours apart, by a seed of the building's id). A landmark takes the scheme of the city
building under most of its outline: the plan's, else the generator's seed of that building's id, else the same seed of
the landmark's OSM key. Its walls take the scheme's body and its trim (reveals, sills, plinth, cornice, parapet) the
scheme's trim, where OpenStreetMap and Wikidata give no colour or material of their own; monuments and places of worship
keep their stone."""
import gzip
import hashlib
import json

import shapely
from shapely.geometry import shape

SCHEMES = [('sage_ivory_oxblood', [.29, .35, .28], [.67, .62, .49], [.19, .065, .046]),
           ('slate_bone_forest', [.21, .29, .32], [.69, .65, .55], [.055, .12, .105]),
           ('ochre_cream_olive', [.48, .34, .18], [.73, .65, .49], [.16, .20, .13]),
           ('clay_linen_umber', [.43, .25, .19], [.68, .60, .46], [.13, .095, .066]),
           ('fog_pearl_charcoal', [.42, .45, .43], [.76, .73, .65], [.075, .10, .105]),
           ('eucalyptus_bone_burgundy', [.36, .43, .35], [.74, .69, .56], [.22, .08, .07]),
           ('cream_taupe_indigo', [.63, .56, .42], [.38, .34, .27], [.07, .13, .19]),
           ('dusty_rose_ivory_olive', [.45, .31, .29], [.72, .67, .55], [.15, .18, .11]),
           ('ochre_sand_teal', [.55, .43, .27], [.75, .65, .48], [.09, .21, .21]),
           ('blue_grey_white_rust', [.29, .36, .40], [.78, .74, .65], [.28, .13, .07]),
           ('mushroom_linen_green', [.42, .38, .31], [.68, .64, .54], [.075, .17, .12]),
           ('chalk_stone_copper', [.68, .65, .55], [.45, .43, .37], [.26, .16, .095])]
ROUGHNESS = {'body': .91, 'trim': .86}      # as the generator registers them (a2_architecture.register_palette)


def seed(ident):
    """The tile generator's seed of an id (citynext/buildings.seed)."""
    return int.from_bytes(hashlib.blake2b(ident.encode(), digest_size=8).digest(), 'little')


def style_plan(data):
    """The generator's style plan for the workspace: building id -> {'style', 'scheme'}; {} without one."""
    p = data / 'a2-style-plan.json.gz'
    if not p.exists():
        return {}
    return json.loads(gzip.decompress(p.read_bytes())).get('buildings', {})


def scheme_for(key, outline, city, plan):
    """The scheme index of a landmark, the city building it comes from (or None) and how it was chosen."""
    best, share = None, 0.
    for f in city:
        g = shape(f['geometry'])
        s = g.intersection(outline).area / max(outline.area, 1e-9)
        if s > share:
            best, share = f, s
    if best is not None and share >= .25:
        fid = best['id']
        if fid in plan:
            return int(plan[fid]['scheme']) % len(SCHEMES), fid, f'the style plan of city building {fid} ({share:.0%} of the outline)'
        return seed(fid) % len(SCHEMES), fid, f"the tile generator's seed of city building {fid} ({share:.0%} of the outline; no style plan entry)"
    return seed(key) % len(SCHEMES), None, f"the tile generator's seed of {key} (no city building under the outline)"


def key_of(role, c):
    return f'ob_{role}_' + ''.join(f'{int(round(min(x, 1) * 255)):02x}' for x in c)


def assign(parts, key, outline, city, plan, palette, monument):
    """Walls and trim of every part OpenStreetMap and Wikidata leave plain (the default 'stone' wall), from the scheme
    of the city building the landmark replaces; monuments keep their stone. Registers the materials in the palette and
    returns what was chosen, for landmark.json."""
    k, fid, why = scheme_for(key, outline, city, plan)
    name, body, trim, _ = SCHEMES[k]
    wall, edge = key_of('wall', body), key_of('trim', trim)
    used = []
    for p in parts:
        if monument or p.wall != 'stone':
            continue
        palette[wall] = ([*body], ROUGHNESS['body'])
        palette[edge] = ([*trim], ROUGHNESS['trim'])
        p.wall, p.trim = wall, edge
        p.sources['wall'] = f"rule: the tile generator's colour scheme {k} ({name}), from {why}"
        used.append(p.key)
    return {'scheme': k, 'name': name, 'city_building': fid, 'chosen_by': why, 'wall': wall if used else None, 'trim': edge if used else None,
            'parts': used, 'kept': 'monument: its stone' if monument else None}

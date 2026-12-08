"""Construction detail for interiors (docs/interiors.md): geometry placed by rule over what build.py makes from the map,
the way OpenBuild's facades dress a measured mass. Proportions come from published standards (guards, handrails,
gauges, escalators) and from what reference photographs of stations show (read for construction only: no pixel enters
a package). lod0 carries all of it; lod1 and collision get only what a far view or the cat needs."""
import math

import numpy as np
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

from mesh import polygons, strip, unit

FIT = {
    'wall_base_m': .15, 'wall_band_m': [2.70, .10], 'finish_proud_m': .02,
    'track_wall_dark_m': .60, 'track_wall_stripes_m': [[2.55, 2.70], [2.80, 2.95]],
    'beam_spacing_m': 3.0, 'beam_depth_m': .45, 'beam_width_m': .35,
    'luminaire_m': {'width': .16, 'depth': .09, 'below_beams': .30, 'rod_pitch': 3.0},
    'column_spacing_m': 9.0, 'column_radius_m': .30, 'columns_from_width_m': 6.0, 'two_rows_from_width_m': 11.0,
    'column_clear_m': 1.5,
    'rail_height_m': .157, 'plinth_m': [.40, .15], 'fastener_pitch_m': .75,
    'third_rail_m': {'beyond_running_rail': .75, 'cover_above_rail': .22, 'bracket_pitch': 3.0},
    'contact_wire_above_rail_m': 4.3, 'hanger_pitch_m': 6.0,
    'tunnel_m': {'length': 25.0, 'above_rail': 4.9},
    'platform_edge_m': {'nosing': .03, 'rubbing_strip': [.30, .10, .045]},
    'guard_post_pitch_m': 1.2, 'handrail_bracket_pitch_m': 1.5, 'handrail_extension_m': .30, 'nosing_m': .05,
    'escalator_m': {'balustrade': .95, 'truss': 1.0, 'newel_radius': .25, 'comb': .30},
    'fare_gate_m': {'length': 1.5, 'width': .24, 'height': 1.0},
    'sign_m': {'size': [1.8, .36, .12], 'bottom': 2.5, 'platform_pitch': 27.0, 'corridor_pitch': 24.0},
    'wall_panel_m': {'size': [1.3, 1.9], 'bottom': .85, 'pitch': 7.0},
}
RAIL = [(-.075, -.157), (.075, -.157), (.075, -.145), (.009, -.130), (.009, -.050), (.036, -.044), (.036, 0.), (-.036, 0.),
        (-.036, -.044), (-.009, -.050), (-.009, -.130), (-.075, -.145)]
ESC_RAIL = [(-.040, -.020), (.040, -.020), (.046, .000), (.038, .022), (.000, .030), (-.038, .022), (-.046, .000)]


def ring(r, n=8):
    return [(r * math.cos(a), r * math.sin(a)) for a in np.linspace(0, 2 * math.pi, n + 1)[:-1]]


def rect(c, u, L, W):
    """A plan rectangle centred at c, L along the unit vector u and W across it."""
    c = np.asarray(c, float)[:2]; u = np.asarray(u, float)
    w = np.array([-u[1], u[0]])
    return Polygon([c - u * L / 2 - w * W / 2, c + u * L / 2 - w * W / 2, c + u * L / 2 + w * W / 2, c - u * L / 2 + w * W / 2])


def stations(line, pitch, margin=0.):
    """Points every `pitch` metres along a line, centred on it, at least `margin` from its ends."""
    L = line.length
    n = int((L - 2 * margin) / pitch)
    if n < 0 or L < 2 * margin:
        return []
    s0 = (L - n * pitch) / 2
    return [s0 + k * pitch for k in range(n + 1)]


def box3(m, mat, c, u, L, W, z0, z1):
    """An upright box: plan rectangle (centre c, L along u, W across) from z0 to z1."""
    m.prism(mat, rect(c, u, L, W), z0, z1)


# ---------------------------------------------------------------------------------------------------------- walls
def wall_layers(it, g, z0, z, zc, track=False):
    """A structural wall band split into its finishes (lod0): tile to the band, the band, plaster above; beside a
    trackbed dark to 0.6 m over the platform, a light field with two stripes, plaster above."""
    if g is None or g.is_empty or zc - z0 < 1e-3:
        return
    if track:
        cuts = [z + FIT['track_wall_dark_m']] + [z + h for s in FIT['track_wall_stripes_m'] for h in s]
        mats = ['trackwall_dark', 'trackwall', 'trackwall_band', 'trackwall', 'trackwall_band', 'wall_upper']
    else:
        b0, bh = min(FIT['wall_band_m'][0], zc - z - .5), FIT['wall_band_m'][1]
        cuts, mats = [z + b0, z + b0 + bh], ['wall_tile', 'wall_band', 'wall_upper']
    hs = [z0] + [h for h in cuts if z0 + 1e-6 < h < zc - 1e-6] + [zc]
    for k, (a, b) in enumerate(zip(hs[:-1], hs[1:])):
        it.visual.prism(mats[sum(1 for h in cuts if h <= a + 1e-6)], g, a, b, top=(k == len(hs) - 2), bottom=(k == 0))


def wall_trim(it, whole, keep_out, z, zc):
    """A dark base along the foot of the walls and a band 2.7 m up, 2-3 cm proud of the wall (lod0)."""
    b0, bh = min(FIT['wall_band_m'][0], zc - z - .5), FIT['wall_band_m'][1]
    base = whole.difference(whole.buffer(-FIT['finish_proud_m'], join_style='mitre'))
    band = whole.difference(whole.buffer(-1.5 * FIT['finish_proud_m'], join_style='mitre'))
    if keep_out is not None:
        base, band = base.difference(keep_out), band.difference(keep_out)
    it.visual.prism('wall_base', base, z, z + FIT['wall_base_m'], bottom=False)
    it.visual.prism('wall_band', band, z + b0, z + b0 + bh)


# ---------------------------------------------------------------------------------------------------------- ceilings
def beams(it, region, c, u, L, W, zc):
    """Beams across a space every 3 m from its centre (the column grid's third), clipped to its ceiling (lod0)."""
    w = np.array([-u[1], u[0]])
    d, bw, sp = FIT['beam_depth_m'], FIT['beam_width_m'], FIT['beam_spacing_m']
    k = int(L / 2 / sp)
    for i in range(-k, k + 1):
        p = c + u * i * sp
        line = LineString([p - w * (W / 2 + 6), p + w * (W / 2 + 6)])
        it.visual.prism('beam', strip(line, bw).intersection(region), zc - d, zc, top=False)


def luminaire(it, line, zc, beams_below=True):
    """A linear luminaire under the beams on rods: housing and glowing diffuser (lod0). Returns its light's height."""
    F = FIT['luminaire_m']
    soffit = zc - (FIT['beam_depth_m'] if beams_below else 0.)
    zl = soffit - F['below_beams']
    it.visual.prism('luminaire', strip(line, F['width']), zl, zl + F['depth'])
    it.visual.prism('diffuser', strip(line, F['width'] - .03), zl - .006, zl, top=False)
    a, b = np.asarray(line.coords[0]), np.asarray(line.coords[-1])
    u = unit(a, b)
    for s in stations(line, F['rod_pitch'], .3):
        p = np.asarray(line.interpolate(s).coords[0])
        box3(it.visual, 'luminaire', p, u, .02, .02, zl + F['depth'], soffit)
    return zl - .03


def pendant(it, p, zc):
    """A pendant light in a room: a shade on a cord (lod0). Returns its light's height."""
    z = zc - .75
    it.visual.cylinder('luminaire', (p[0], p[1]), .21, z, z + .24, 16, top=True)
    it.visual.horizontal('diffuser', Point(p).buffer(.19, 16), z + .02, False)
    box3(it.visual, 'luminaire', p, (1., 0.), .012, .012, z + .24, zc)
    return z


def column_points(geom, c, u, L, W, clear):
    """Columns on a platform at least 6 m wide: one row on its centre line (two rows from 11 m), every 9 m from its
    centre, kept 1.5 m clear of stairs, escalators, lifts and the platform's edges."""
    if W < FIT['columns_from_width_m'] or L < 30:
        return []
    w = np.array([-u[1], u[0]])
    rows = [0.] if W < FIT['two_rows_from_width_m'] else [-(W / 2 - 2.4), W / 2 - 2.4]
    k = int(L / 2 / FIT['column_spacing_m'])
    inner = geom.buffer(-max(1.2, FIT['column_clear_m']))
    out = []
    for i in range(-k, k + 1):
        for off in rows:
            p = c + u * i * FIT['column_spacing_m'] + w * off
            if inner.contains(Point(p)) and (clear is None or clear.distance(Point(p)) >= FIT['column_clear_m']):
                out.append(p)
    return out


def column(it, p, z, zc):
    r = FIT['column_radius_m']
    top = zc - FIT['beam_depth_m']
    it.visual.cylinder('wall_base', p, r + .04, z, z + .12, 24, top=True)
    it.visual.cylinder('column', p, r, z + .12, top - .12, 24, top=False)
    box3(it.visual, 'beam', p, (1., 0.), .8, .8, top - .12, zc)
    for m in (it.lod1, it.coll):
        m.prism('column', Point(p).buffer(r, 2), z, top)


# ---------------------------------------------------------------------------------------------------------- tracks
def far_side(line, platform):
    """+1 when the platform lies to the right of the line (so its far side, away from the platform, is the left)."""
    a, b = np.asarray(line.coords[0]), np.asarray(line.coords[-1])
    u = unit(a, b)
    q = np.asarray(platform.representative_point().coords[0]) - (a + b) / 2
    return 1. if (u[0] * q[1] - u[1] * q[0]) < 0 else -1.


def offset_line(line, off):
    """The line moved sideways (positive: to its left), in its own direction."""
    g = line.offset_curve(off, join_style='mitre')
    parts = [p for p in getattr(g, 'geoms', [g]) if p.geom_type == 'LineString' and p.length > 1]
    if not parts:
        return None
    p = max(parts, key=lambda q: q.length)
    if np.dot(np.asarray(p.coords[-1]) - np.asarray(p.coords[0]), np.asarray(line.coords[-1]) - np.asarray(line.coords[0])) < 0:
        p = LineString(list(p.coords)[::-1])
    return p


def track(it, t, line, gauge, tor, zs, away, zc, electric):
    """Running rails on fastenings and continuous plinths, a drain between them, and the traction supply: a covered
    third rail on the side away from the platform (heavy metro) or a contact wire on hangers (light rail). lod0;
    lod1 gets the plinths and rails as boxes."""
    rh, (pw, ph) = FIT['rail_height_m'], FIT['plinth_m']
    for off in (-gauge / 2, gauge / 2):
        r = offset_line(line, off)
        if r is None:
            continue
        it.visual.prism('plinth', strip(r, pw), zs, zs + ph, bottom=False)
        it.lod1.prism('plinth', strip(r, pw), zs, zs + ph, bottom=False)
        it.visual.sweep('rail', [(*xy, tor) for xy in r.coords], RAIL)
        it.lod1.prism('rail', strip(r, .07), tor - rh, tor, bottom=False)
        u = unit(r.coords[0], r.coords[-1])
        for s in stations(r, FIT['fastener_pitch_m'], .2):
            p = np.asarray(r.interpolate(s).coords[0])
            box3(it.visual, 'fastener', p, u, .16, .34, zs + ph, zs + ph + .035)
    it.visual.prism('drain', strip(line, .30), zs, zs + .004, bottom=False)
    if electric == 'third_rail':
        F = FIT['third_rail_m']
        off = away * (gauge / 2 + F['beyond_running_rail'])
        r = offset_line(line, off)
        if r is not None:
            it.visual.sweep('third_rail', [(*xy, tor + .03) for xy in r.coords], [(-.04, -.10), (.04, -.10), (.04, 0.), (-.04, 0.)])
            cover = offset_line(line, off - away * .06)
            if cover is not None:
                it.visual.sweep('cover_board', [(*xy, tor + F['cover_above_rail']) for xy in cover.coords], [(-.16, -.012), (.16, -.012), (.16, .012), (-.16, .012)])
            u = unit(r.coords[0], r.coords[-1])
            for s in stations(r, F['bracket_pitch'], .5):
                p = np.asarray(r.interpolate(s).coords[0])
                box3(it.visual, 'insulator', p, u, .12, .12, zs + .05, tor - .07)
                box3(it.visual, 'cover_board', p - away * np.array([-u[1], u[0]]) * .06, u, .05, .30, tor - .07, tor + F['cover_above_rail'] - .012)
    elif electric == 'contact_wire':
        zw = tor + FIT['contact_wire_above_rail_m']
        it.visual.sweep('contact_wire', [(*xy, zw) for xy in line.coords], ring(.008, 6), round_=True)
        u = unit(line.coords[0], line.coords[-1])
        for s in stations(line, FIT['hanger_pitch_m'], 1.):
            p = np.asarray(line.interpolate(s).coords[0])
            box3(it.visual, 'contact_wire', p, u, .012, .012, zw, zc - FIT['beam_depth_m'])
            box3(it.visual, 'insulator', p, u, .06, .06, zc - FIT['beam_depth_m'] - .25, zc - FIT['beam_depth_m'])


def tunnel(it, end, out, half, zs, tor, gauge, electric, away):
    """The tunnel mouth at a trackbed's end: a lined tunnel 25 m on, closed in black where the light gives out, with the
    plinths and rails running into it (lod0; its walls and floor in lod1 and collision)."""
    F = FIT['tunnel_m']
    end = np.asarray(end, float); out = np.asarray(out, float)
    w = np.array([-out[1], out[0]])
    far = end + out * F['length']
    zt = tor + F['above_rail']
    floor = Polygon([end - w * half, far - w * half, far + w * half, end + w * half])
    for m in (it.visual, it.lod1, it.coll):
        m.horizontal('concrete', floor, zs, True)
    for m in (it.visual, it.lod1, it.coll):
        for side in (-1, 1):
            a, b = end + w * side * half, far + w * side * half
            m.quad('tunnel_lining', (*a, zs), (*b, zs), (*b, zt), (*a, zt), (*(-w * side), 0))
        m.quad('tunnel_lining', (*(end - w * half), zt), (*(far - w * half), zt), (*(far + w * half), zt), (*(end + w * half), zt), (0, 0, -1))
        m.quad('tunnel', (*(far - w * half), zs), (*(far + w * half), zs), (*(far + w * half), zt), (*(far - w * half), zt), (*(-out), 0))
    centre = LineString([end, far - out * .5])
    track(it, None, centre, gauge, tor, zs, away, zt + FIT['beam_depth_m'], electric)


def platform_edge(it, edge, platform, z):
    """The platform's edge: the tactile strip's slab with its nose 3 cm over the trackway, and a rubbing strip on the
    platform face below it (lod0)."""
    E = FIT['platform_edge_m']
    nose = edge.buffer(E['nosing'], cap_style='flat').difference(platform)
    it.visual.prism('tactile', nose, z - .06, z + .006)
    top, bottom, proud = E['rubbing_strip']
    rub = edge.buffer(proud, cap_style='flat').difference(platform.buffer(.002))
    it.visual.prism('rubbing_strip', rub, z - top, z - bottom)


def wall_panels(it, line, inward, z, pitch=None, margin=2.5):
    """Framed blank panels on a wall face (the line), every 7 m: a dark frame 4 cm proud with a blank face (lod0)."""
    P = FIT['wall_panel_m']
    W, H = P['size']
    u = unit(line.coords[0], line.coords[-1])
    inward = np.asarray(inward, float)
    for s in stations(line, pitch or P['pitch'], margin + W / 2):
        p = np.asarray(line.interpolate(s).coords[0])
        box3(it.visual, 'frame', p + inward * .02, u, W, .04, z + P['bottom'], z + P['bottom'] + H)
        box3(it.visual, 'sign_blank', p + inward * .041, u, W - .08, .002, z + P['bottom'] + .04, z + P['bottom'] + H - .04)


def hanging_sign(it, p, along, z, zc):
    """A blank double-sided sign across the way, its foot 2.5 m up, on two rods to the beams (lod0)."""
    S = FIT['sign_m']
    L, H, T = S['size']
    u = np.asarray(along, float)
    w = np.array([-u[1], u[0]])
    zb = z + S['bottom']
    box3(it.visual, 'frame', p, w, L, T, zb, zb + H)
    for side in (-1, 1):
        box3(it.visual, 'sign_blank', np.asarray(p) + u * side * (T / 2 + .001), w, L - .06, .002, zb + .03, zb + H - .03)
        box3(it.visual, 'frame', np.asarray(p) + w * side * (L / 2 - .15), u, .02, .02, zb + H, zc - FIT['beam_depth_m'])


# ---------------------------------------------------------------------------------------------------------- connectors
def line_z(K, s):
    return float(np.interp(s, [k[0] for k in K], [k[1] for k in K]))


def s_at(K, z):
    """The first station where the (falling) line reaches height z."""
    ss, zz = [k[0] for k in K], [k[1] for k in K]
    if z >= zz[0]:
        return ss[0]
    if z <= zz[-1]:
        return ss[-1]
    return float(np.interp(-z, [-q for q in zz], ss))


def side_solid(m, mat, P, K, s0, s1, o0, o1, bottom, top):
    """A solid along a connector's side between stations s0 and s1 and offsets o0..o1, from bottom(s) to top(s) (both
    functions of the station), cut at the line's corners so sloped parts stay straight."""
    pts = sorted({s0, s1} | {k[0] for k in K if s0 < k[0] < s1})
    for a, b in zip(pts[:-1], pts[1:]):
        m.hexa(mat, [(*P(a, o0), bottom(a)), (*P(b, o0), bottom(b)), (*P(b, o1), bottom(b)), (*P(a, o1), bottom(a)),
                     (*P(a, o0), top(a)), (*P(b, o0), top(b)), (*P(b, o1), top(b)), (*P(a, o1), top(a))])


def newel_rail(it, P, K, s0, s1, off, height, radius):
    """An escalator handrail: along the balustrade's top from end to end, turning round each newel end in a half
    circle and back under itself (lod0)."""
    pts = sorted({s0, s1} | {k[0] for k in K if s0 < k[0] < s1})
    top = [(s, line_z(K, s) + height) for s in pts]

    def loop(s, z, d):
        return [(s + d * radius * math.sin(a), z - radius + radius * math.cos(a)) for a in np.linspace(0, math.pi, 7)]
    path = loop(*top[0], -1)[::-1][:-1] + top + loop(*top[-1], 1)[1:]
    it.visual.sweep('handrail', [(*P(s, off), z) for s, z in path], ESC_RAIL)


def handrail(it, P, K, s0, s1, off, height, profile=None, brackets=None, mat='handrail_metal'):
    """A handrail along the line at `height` over it between stations s0 and s1 (extended level past each end), on
    brackets to the side every 1.5 m (brackets = offset of the wall it is fixed to) (lod0). Stairs' rails are brushed
    stainless; black rubber is for escalators (newel_rail)."""
    pts = sorted({s0, s1} | {k[0] for k in K if s0 < k[0] < s1})
    path = [(*P(s, off), line_z(K, min(max(s, K[0][0]), K[-1][0])) + height) for s in pts]
    it.visual.sweep(mat, path, profile or ring(.021, 8), round_=profile is None)
    if brackets is not None:
        span = pts[-1] - pts[0]
        for k in range(int(span / FIT['handrail_bracket_pitch_m']) + 1):
            s = pts[0] + .15 + k * FIT['handrail_bracket_pitch_m']
            if s > pts[-1] - .1:
                break
            z = line_z(K, s) + height
            a, b = np.asarray(P(s, off)), np.asarray(P(s, brackets))
            it.visual.box('steel', a, b, .02, z - .07, z - .02)


def guard(it, a, b, z, solid_mat=None):
    """A guard 1.07 m high from a to b: posts every 1.2 m, a top rail, a bottom rail and a glass infill (lod0); or a
    solid parapet with a stone coping; a solid panel in collision either way."""
    a, b = np.asarray(a, float)[:2], np.asarray(b, float)[:2]
    L = float(np.hypot(*(b - a)))
    if L < .2:
        return
    u = unit(a, b)
    h = 1.07
    line = LineString([a, b])
    if solid_mat:
        for m in (it.visual, it.lod1):
            m.prism(solid_mat, strip(line, .22), z, z + h - .05)
        it.visual.prism('coping', strip(line, .28), z + h - .05, z + h)
    else:
        n = max(1, int(math.ceil(L / FIT['guard_post_pitch_m'])))
        for k in range(n + 1):
            box3(it.visual, 'steel', a + (b - a) * k / n, u, .05, .05, z, z + h - .02)
        it.visual.sweep('steel', [(*a, z + h - .02), (*b, z + h - .02)], ring(.025, 8), round_=True)
        it.visual.sweep('steel', [(*a, z + .12), (*b, z + .12)], ring(.015, 6), round_=True)
        it.visual.prism('glass', strip(LineString([a + u * .04, b - u * .04]), .012), z + .16, z + h - .08)
        it.lod1.prism('steel', strip(line, .05), z, z + h)
    it.coll.prism('steel', strip(line, .05), z, z + h)


# ---------------------------------------------------------------------------------------------------------- equipment
def fare_gate_cabinet(it, p, along, z):
    """A fare gate cabinet: a recessed plinth, a stainless body with a sloped reader top, 1.5 m by 0.24 m by 1.0 m."""
    F = FIT['fare_gate_m']
    L, W, H = F['length'], F['width'], F['height']
    u = np.asarray(along, float)
    box3(it.visual, 'wall_base', p, u, L - .08, W - .06, z, z + .08)
    box3(it.visual, 'gate', p, u, L, W, z + .08, z + H - .1)
    c = np.asarray(p, float)
    w = np.array([-u[1], u[0]])
    lo, hi = z + H - .1, z + H
    it.visual.hexa('gate_top', [(*(c - u * L / 2 - w * W / 2), lo), (*(c + u * L / 2 - w * W / 2), lo), (*(c + u * L / 2 + w * W / 2), lo),
                                (*(c - u * L / 2 + w * W / 2), lo), (*(c - u * L / 2 - w * W / 2), lo + .03), (*(c + u * L / 2 - w * W / 2), hi),
                                (*(c + u * L / 2 + w * W / 2), hi), (*(c - u * L / 2 + w * W / 2), lo + .03)])
    for m in (it.lod1, it.coll):
        box3(m, 'gate', p, u, L, W, z, z + H)


def ticket_machine(it, c, out, z, width=.9, depth=.6, vis=None):
    """A ticket machine against a wall, facing out: plinth, body, canopy, a dark screen and a ledge on its face."""
    vis = vis or it.visual
    out = np.asarray(out, float)
    c = np.asarray(c, float)
    box3(vis, 'wall_base', c - out * .02, out, depth - .06, width - .06, z, z + .10)
    box3(vis, 'machine', c, out, depth, width, z + .10, z + 1.85)
    box3(vis, 'machine', c + out * .03, out, depth + .06, width + .06, z + 1.85, z + 1.92)
    box3(vis, 'screen', c + out * (depth / 2 + .005), out, .01, width * .55, z + 1.18, z + 1.58)
    box3(vis, 'machine', c + out * (depth / 2 + .06), out, .12, width * .8, z + .96, z + 1.0)
    box3(it.coll, 'machine', c, out, depth, width, z, z + 1.92)


def kiosk(it, c, out, z, size=(2.0, 2.5), h=2.5, vis=None):
    """A glazed booth: a solid counter front to 1.05 m, glass to 2.3 m, a roof."""
    vis = vis or it.visual
    out = np.asarray(out, float)
    box3(vis, 'kiosk', c, out, size[0], size[1], z, z + 1.05)
    box3(vis, 'glass', c, out, size[0] - .1, size[1] - .1, z + 1.05, z + 2.3)
    box3(vis, 'kiosk', c, out, size[0] + .2, size[1] + .2, z + 2.3, z + h)
    box3(it.coll, 'kiosk', c, out, size[0], size[1], z, z + h)


def board(it, c, out, z, vis=None):
    """A free-standing map board: a framed blank face on two posts."""
    vis = vis or it.visual
    out = np.asarray(out, float)
    w = np.array([-out[1], out[0]])
    c = np.asarray(c, float)
    box3(vis, 'frame', c, out, .08, 1.2, z + .7, z + 2.0)
    for side in (-1, 1):
        box3(vis, 'sign_blank', c + out * side * .041, out, .002, 1.12, z + .74, z + 1.96)
        box3(vis, 'frame', c + w * side * .52, out, .06, .06, z, z + .7)
    box3(it.coll, 'frame', c, out, .08, 1.2, z, z + 2.0)

"""Plants for interiors as meshes (docs/interiors.md): leaves are blades along a curved midrib, folded at it; fronds
carry leaflets along an arching rachis; trunks and stems are tapered tubes. Every plant is one of a few kinds built by
rule from a seed (sizes, counts, turns and droop vary), at a detail of 1 (lod0) or less (lod1: fewer leaves and
segments). Nothing is a sphere or a billboard; no texture comes from a photograph.

Each builder adds triangles to a Mesh per material and returns the plant's height and the radius of its trunk (0 when
the cat can walk through it)."""
import math

import numpy as np

UP = np.array([0., 0., 1.])


def _unit(v):
    v = np.asarray(v, float)
    n = np.linalg.norm(v)
    return v / n if n > 1e-12 else v


def _side(d):
    s = np.cross(UP, d)
    return _unit(s) if np.linalg.norm(s) > 1e-9 else np.array([1., 0., 0.])


def blade(m, mat, base, heading, rise, length, width, droop=.6, fold=.35, segs=5, shape='lance', twist=0.):
    """A leaf blade from base: its midrib leaves at `rise` radians over the horizontal towards `heading` (radians,
    ENU) and bends down by `droop` radians over its length; width from the shape ('lance', 'strap', 'oval', 'paddle',
    'heart'); folded along the midrib by `fold` radians (a V); `twist` turns the blade about its midrib."""
    d = np.array([math.cos(heading), math.sin(heading), 0.])
    s = _side(d)
    pts, lefts, rights = [], [], []
    p = np.asarray(base, float)
    step = length / segs
    for k in range(segs + 1):
        t = k / segs
        a = rise - droop * t ** 1.4
        tang = d * math.cos(a) + UP * math.sin(a)
        if k:
            p = p + tang * step
        if shape == 'strap':
            w = width * (1 - t ** 4) * min(1., 3 * t + .35)
        elif shape == 'oval':
            w = width * math.sin(math.pi * min(.999, .08 + .92 * t)) ** .8
        elif shape == 'paddle':
            w = width * math.sin(math.pi * min(.999, .05 + .95 * t)) ** .35
        elif shape == 'heart':
            w = width * math.sin(math.pi * min(.999, .25 + .75 * t)) ** .6 * (1.15 - .3 * t)
        else:
            w = width * math.sin(math.pi * t) ** .7
        n = _unit(np.cross(s, tang))
        ang = twist * t
        sv = s * math.cos(ang) + n * math.sin(ang)
        nv = _unit(np.cross(sv, tang))
        half = w / 2
        lefts.append(p + sv * half * math.cos(fold) + nv * half * math.sin(fold))
        rights.append(p - sv * half * math.cos(fold) + nv * half * math.sin(fold))
        pts.append(p.copy())
    tris = []
    for k in range(segs):
        a, b = pts[k], pts[k + 1]
        tris += [[a, lefts[k], lefts[k + 1]], [a, lefts[k + 1], b], [a, b, rights[k + 1]], [a, rights[k + 1], rights[k]]]
    tris = [t for t in tris if np.linalg.norm(np.cross(t[1] - t[0], t[2] - t[0])) > 1e-9]
    if tris:
        m.tris(mat, tris)
    return pts[-1]


def tube(m, mat, path, radii, sides=6, caps=False):
    """A tube along a 3D path (points) with a radius at each point (tapering)."""
    P = [np.asarray(p, float) for p in path]
    rings = []
    for k, p in enumerate(P):
        t = _unit(P[min(k + 1, len(P) - 1)] - P[max(k - 1, 0)])
        a = _side(t) if abs(t[2]) < .99 else np.array([1., 0., 0.])
        b = np.cross(t, a)
        rings.append([p + (a * math.cos(q) + b * math.sin(q)) * radii[k] for q in np.linspace(0, 2 * math.pi, sides, endpoint=False)])
    tris, nrms = [], []
    for k in range(len(P) - 1):
        r0, r1 = rings[k], rings[k + 1]
        for j in range(sides):
            jj = (j + 1) % sides
            for tri in ((r0[j], r1[j], r1[jj]), (r0[j], r1[jj], r0[jj])):
                tris.append(tri)
                nrms.append([_unit(v - P[k if v is r0[j] or v is r0[jj] else k + 1]) for v in tri])
    m.smooth(mat, tris, nrms)
    if caps:
        top = rings[-1]
        m.tris(mat, [[P[-1], top[j], top[(j + 1) % sides]] for j in range(sides)], UP)


def frond(m, mat, base, heading, rise, length, pairs, leaflet, droop=.9, segs=6, stiff=.6, rachis=None, taper=.55):
    """A pinnate frond (palm, cycad, fern): an arching rachis (a flat strip) with `pairs` pairs of leaflets, each a narrow
    blade angled forward from the rachis and drooping; leaflets shorten towards the tip."""
    d = np.array([math.cos(heading), math.sin(heading), 0.])
    pts, tangs = [np.asarray(base, float)], []
    step = length / segs
    for k in range(segs):
        t = (k + .5) / segs
        a = rise - droop * t ** 1.3
        tang = d * math.cos(a) + UP * math.sin(a)
        tangs.append(tang)
        pts.append(pts[-1] + tang * step)
    tangs.append(tangs[-1])
    s = _side(d)
    w = rachis or max(.008, leaflet * .06)
    strip = []
    for k in range(segs):
        a, b = pts[k], pts[k + 1]
        strip += [[a - s * w, b - s * w, b + s * w], [a - s * w, b + s * w, a + s * w]]
    m.tris(rachis and mat or mat, strip)
    tris = []
    for i in range(pairs):
        t = (i + 1) / (pairs + 1)
        k = min(segs - 1, int(t * segs))
        f = t * segs - k
        p = pts[k] * (1 - f) + pts[k + 1] * f
        tang = tangs[k]
        ln = leaflet * (1 - taper * t ** 1.5) * (.75 + .25 * math.sin(math.pi * min(1., t * 1.6)))
        for side in (-1, 1):
            out = _unit(s * side * math.cos(.75) + tang * math.sin(.75))
            out = _unit(out - UP * (1 - stiff) * .8)
            q = p + out * ln
            wv = _unit(np.cross(out, UP)) * ln * .07
            mid = p + out * ln * .45 + UP * ln * .04 * stiff
            tris += [[p, mid + wv, q], [p, q, mid - wv]]
    if tris:
        m.tris(mat, tris)
    return pts[-1]


# ------------------------------------------------------------------------------------------------------------ kinds
def rosette(m, rng, p, detail, size=1., mats=('leaf_mid', 'leaf_dark'), flower=None, kind='strap'):
    """A rosette (bromeliad, aspidistra, cordyline seedling): strap or lance leaves from one point, arching out; with a
    flower spike of bracts in `flower` colour."""
    n = max(4, int(rng.integers(8, 14) * detail))
    for k in range(n):
        h = k * 2.39996 + rng.uniform(-.2, .2)
        rise = rng.uniform(.6, 1.25)
        blade(m, mats[k % len(mats)], (p[0], p[1], p[2] + .03), h, rise, size * rng.uniform(.35, .6), size * rng.uniform(.05, .085),
              droop=rng.uniform(.6, 1.4), fold=.45, segs=max(2, int(4 * detail)), shape=kind)
    top = .45 * size
    if flower and detail > .3:
        tube(m, 'stem', [(p[0], p[1], p[2]), (p[0], p[1], p[2] + top)], [.012, .008], 4)
        for k in range(5):
            blade(m, flower, (p[0], p[1], p[2] + top * (.6 + .08 * k)), k * 1.3, .9, size * .12, size * .045, droop=.3, fold=.2, segs=2, shape='lance')
    return .5 * size, 0.


def elephant_ear(m, rng, p, detail, size=1.):
    """Elephant ears (Alocasia, Colocasia): a few huge oval-hearted leaves on long petioles, tipped down."""
    n = max(2, int(rng.integers(5, 9) * detail))
    top = 0.
    for k in range(n):
        h = k * 2.39996 + rng.uniform(-.3, .3)
        stalk = size * rng.uniform(.8, 1.5)
        lean = rng.uniform(.15, .45)
        d = np.array([math.cos(h), math.sin(h), 0.])
        tip = np.asarray(p, float) + d * stalk * math.sin(lean) + UP * stalk * math.cos(lean)
        tube(m, 'stem', [p, tip], [.025 * size, .012 * size], 4 if detail < .5 else 5)
        blade(m, 'leaf_mid' if k % 3 else 'leaf_light', tip, h, rng.uniform(-.2, .25), size * rng.uniform(.55, .95), size * rng.uniform(.45, .7),
              droop=rng.uniform(.4, .9), fold=.18, segs=max(2, int(5 * detail)), shape='heart')
        top = max(top, tip[2] - p[2] + .3 * size)
    return top, .06 * size


def shrub(m, rng, p, detail, height):
    """A leafy shrub (dracaena, schefflera, philodendron bush): a few leaning stems, each with oval or lance leaves
    spiralling along its upper half, pointing out and up."""
    stems = max(2, int(rng.integers(3, 6) * max(detail, .5)))
    mats = (('leaf_mid', 'leaf_dark'), ('leaf_light', 'leaf_mid'), ('leaf_dark', 'leaf_mid'))[int(rng.integers(3))]
    shape = ('oval', 'lance')[int(rng.integers(2))]
    for k in range(stems):
        a = k * 2.39996 + rng.uniform(-.4, .4)
        lean = rng.uniform(.08, .35)
        h = height * rng.uniform(.65, 1.)
        d = np.array([math.cos(a), math.sin(a), 0.])
        top = np.asarray(p, float) + d * h * math.sin(lean) + UP * h * math.cos(lean)
        tube(m, 'stem', [p, top], [.03, .015], 4)
        n = max(3, int(rng.integers(8, 13) * detail))
        for j in range(n):
            t = .45 + .55 * j / max(1, n - 1)
            q = np.asarray(p, float) + (top - np.asarray(p, float)) * t
            blade(m, mats[j % 2], q, a + j * 2.39996, rng.uniform(.1, .7), height * rng.uniform(.18, .3), height * rng.uniform(.07, .12),
                  droop=rng.uniform(.3, .8), fold=.3, segs=2, shape=shape)
    return height, .04


def fern(m, rng, p, detail, size=1.):
    """A ground fern: arching fronds from a crown."""
    n = max(4, int(rng.integers(7, 11) * detail))
    for k in range(n):
        frond(m, 'frond' if k % 2 else 'leaf_light', (p[0], p[1], p[2] + .05), k * 2.39996 + rng.uniform(-.3, .3), rng.uniform(.7, 1.15),
              size * rng.uniform(.6, 1.0), max(4, int(9 * detail)), size * .14, droop=rng.uniform(1., 1.7), segs=max(2, int(4 * detail)), stiff=.3)
    return .55 * size, 0.


def tree_fern(m, rng, p, detail, height):
    """A tree fern: a slender mossy trunk, slightly bent, crowned with long arching fronds."""
    lean = rng.uniform(-.12, .12, 2)
    trunk = [np.asarray(p, float) + np.array([lean[0] * t * t, lean[1] * t * t, 0.]) * height + UP * height * t for t in np.linspace(0, 1, 5)]
    tube(m, 'trunk_fern', trunk, [.16, .13, .12, .12, .13], 6 if detail < .5 else 8)
    crown = trunk[-1]
    n = max(5, int(rng.integers(8, 11) * detail))
    for k in range(n):
        frond(m, 'frond', crown, k * 2.39996, rng.uniform(.35, .8), rng.uniform(1.6, 2.4), max(5, int(12 * detail)), .3,
              droop=rng.uniform(1.0, 1.6), segs=max(3, int(5 * detail)), stiff=.45)
    return height + .6, .16


def banana(m, rng, p, detail, height):
    """A banana: a green pseudostem and broad paddle leaves rising and arching over."""
    stem = [np.asarray(p, float) + UP * height * t for t in np.linspace(0, .7, 4)]
    tube(m, 'stem_banana', stem, [.14, .12, .1, .09], 6)
    top = stem[-1]
    n = max(3, int(rng.integers(6, 9) * detail))
    for k in range(n):
        blade(m, 'leaf_light' if k % 2 else 'leaf_mid', top + UP * rng.uniform(-.1, .2), k * 2.39996 + rng.uniform(-.2, .2), rng.uniform(.7, 1.2),
              height * rng.uniform(.45, .65), rng.uniform(.38, .55), droop=rng.uniform(1.3, 2.1), fold=.12, segs=max(3, int(6 * detail)), shape='paddle')
    return height + .3, .14


def palm(m, rng, p, detail, height):
    """A feather palm: a ringed trunk, gently curved, and a crown of pinnate fronds."""
    lean = rng.uniform(-.06, .06, 2)
    trunk = [np.asarray(p, float) + np.array([lean[0] * t * t, lean[1] * t * t, 0.]) * height + UP * height * t for t in np.linspace(0, 1, 6)]
    tube(m, 'trunk_palm', trunk, [.24, .2, .18, .17, .17, .19], 6 if detail < .5 else 9)
    crown = trunk[-1]
    n = max(5, int(rng.integers(10, 15) * detail))
    reach = min(3.2, .35 * height + .8)
    for k in range(n):
        frond(m, 'frond' if k % 3 else 'leaf_mid', crown, k * 2.39996 + rng.uniform(-.15, .15), rng.uniform(.2, 1.0), reach * rng.uniform(.85, 1.1),
              max(6, int(18 * detail)), .6, droop=rng.uniform(1.2, 2.0), segs=max(3, int(6 * detail)), stiff=.35, rachis=.02)
    return height + .7, .2


def cycad(m, rng, p, detail, size=1.):
    """A cycad: a stout scaled trunk and a vase of stiff pinnate fronds."""
    h = size * rng.uniform(.4, .8)
    tube(m, 'trunk_palm', [p, np.asarray(p, float) + UP * h], [.28 * size, .22 * size], 8 if detail >= .5 else 6, caps=True)
    top = np.asarray(p, float) + UP * h
    n = max(6, int(rng.integers(12, 16) * detail))
    for k in range(n):
        frond(m, 'frond', top, k * 2.39996, rng.uniform(.75, 1.15), size * rng.uniform(1.3, 1.8), max(6, int(14 * detail)), .28 * size,
              droop=rng.uniform(.5, .9), segs=max(3, int(5 * detail)), stiff=.85, taper=.3)
    return h + 1.4 * size, .3 * size


def climber(m, rng, p, detail, height, radius=.2):
    """A climber (philodendron, pothos) up a column: heart leaves spiralling round it."""
    n = max(8, int(height * 14 * detail))
    for k in range(n):
        t = (k + rng.uniform(0, 1)) / n
        a = k * 2.39996
        q = np.asarray(p, float) + np.array([math.cos(a), math.sin(a), 0.]) * (radius + .02) + UP * height * t
        blade(m, 'leaf_dark' if k % 3 else 'leaf_mid', q, a + rng.uniform(-.5, .5), rng.uniform(-.6, .2), rng.uniform(.14, .26), rng.uniform(.1, .17),
              droop=.3, fold=.15, segs=2, shape='heart')
    return height, 0.


def orchid(m, rng, p, detail, colour='flower_white'):
    """An orchid: a few broad strap leaves and an arching spray of flowers."""
    for k in range(3):
        blade(m, 'leaf_mid', (p[0], p[1], p[2] + .02), k * 2.1 + rng.uniform(-.2, .2), .4, rng.uniform(.18, .26), .06, droop=.6, fold=.3, segs=2, shape='oval')
    if detail > .3:
        h = rng.uniform(.35, .55)
        a = rng.uniform(0, 6.28)
        d = np.array([math.cos(a), math.sin(a), 0.])
        path = [np.asarray(p, float) + UP * h * t + d * .25 * t * t for t in np.linspace(0, 1, 4)]
        tube(m, 'stem', path, [.005] * 4, 3)
        for k in range(max(3, int(8 * detail))):
            t = .45 + .55 * k / 7
            c = np.asarray(p, float) + UP * h * min(1, t) + d * .25 * t * t - UP * .02 * k
            r = .035
            ring = [c + np.array([math.cos(q) * r, math.sin(q) * r, .01 * math.sin(3 * q)]) for q in np.linspace(0, 2 * math.pi, 6, endpoint=False)]
            m.tris(colour, [[c + UP * .006, ring[j], ring[(j + 1) % 5]] for j in range(5)])
    return .5, 0.


def groundcover(m, rng, p, detail, size=1.):
    """A low clump of small oval leaves (peperomia, fittonia, moss-like cover)."""
    n = max(3, int(rng.integers(9, 13) * detail))
    for k in range(n):
        blade(m, ('leaf_light', 'leaf_mid', 'leaf_dark')[k % 3], (p[0] + rng.uniform(-.25, .25) * size, p[1] + rng.uniform(-.25, .25) * size, p[2] + .02),
              k * 2.39996, rng.uniform(.25, .6), size * rng.uniform(.1, .18), size * rng.uniform(.06, .1), droop=.5, fold=.2, segs=2, shape='oval')
    return .15 * size, 0.


def papyrus(m, rng, p, detail, height):
    """A papyrus or sedge clump: thin stems, each with a spray of thread leaves."""
    n = max(5, int(rng.integers(12, 20) * detail))
    for k in range(n):
        a = rng.uniform(0, 6.28)
        lean = rng.uniform(0, .25)
        d = np.array([math.cos(a), math.sin(a), 0.])
        h = height * rng.uniform(.7, 1.)
        top = np.asarray(p, float) + d * h * math.sin(lean) + UP * h * math.cos(lean)
        s = _side(d) * .006
        m.tris('stem', [[p - s, top - s * .5, top + s * .5], [p - s, top + s * .5, p + s]])
        for j in range(max(4, int(9 * detail))):
            q = a + j * .7
            e = np.array([math.cos(q), math.sin(q), 0.])
            tip = top + e * .22 + UP * rng.uniform(-.05, .12)
            m.tris('leaf_light', [[top, tip + _side(e) * .008, tip - _side(e) * .008]])
    return height, 0.


def pitcher(m, rng, p, detail):
    """Pitcher plants (Sarracenia): upright trumpets, each with a hood."""
    n = max(3, int(rng.integers(6, 11) * detail))
    for k in range(n):
        a = rng.uniform(0, 6.28)
        base = np.asarray(p, float) + np.array([math.cos(a), math.sin(a), 0.]) * rng.uniform(0, .12)
        h = rng.uniform(.35, .65)
        tube(m, 'pitcher', [base, base + UP * h * .5, base + UP * h], [.008, .025, .04], 5)
        blade(m, 'pitcher_hood', base + UP * h, a, .4, .07, .07, droop=1.2, fold=.5, segs=2, shape='oval')
    return .65, 0.


def lily_pads(m, rng, c, radius, detail, flowers=True):
    """Water lily pads on a pond round c: flat notched discs of several sizes, a few flowers among them."""
    n = max(4, int(radius * radius * 3.2 * detail))
    for k in range(n):
        r = math.sqrt(rng.uniform(0, 1)) * radius
        a = rng.uniform(0, 6.28)
        q = np.array([c[0] + r * math.cos(a), c[1] + r * math.sin(a), c[2] + .012])
        s = rng.uniform(.12, .36)
        notch = rng.uniform(0, 6.28)
        ring = [q + np.array([math.cos(notch + t) * s, math.sin(notch + t) * s, 0.]) for t in np.linspace(.18, 2 * math.pi - .18, 9)]
        m.tris('lily_pad', [[q, ring[j], ring[j + 1]] for j in range(8)], UP)
        if flowers and rng.random() < .1 and detail > .3:
            f = q + UP * .05
            petals = [f + np.array([math.cos(t) * .07, math.sin(t) * .07, .03]) for t in np.linspace(0, 2 * math.pi, 8, endpoint=False)]
            m.tris('flower_pink' if rng.random() < .6 else 'flower_white', [[f - UP * .03, petals[j], petals[(j + 1) % 8]] for j in range(8)])


def pot(m, rng, p, radius=.18, height=.3, mat='terracotta'):
    """A flowerpot: a tapered octagonal pot with a rim and its soil."""
    c = np.asarray(p, float)
    lo = [c + np.array([math.cos(q) * radius * .72, math.sin(q) * radius * .72, 0.]) for q in np.linspace(0, 2 * math.pi, 8, endpoint=False)]
    hi = [c + np.array([math.cos(q) * radius, math.sin(q) * radius, height]) for q in np.linspace(0, 2 * math.pi, 8, endpoint=False)]
    tris = []
    for j in range(8):
        jj = (j + 1) % 8
        tris += [[lo[j], lo[jj], hi[jj]], [lo[j], hi[jj], hi[j]]]
    m.tris(mat, tris)
    m.tris('soil', [[c + UP * (height - .03), hi[j] - (hi[j] - c - UP * height) * .1 - UP * .03, hi[(j + 1) % 8] - (hi[(j + 1) % 8] - c - UP * height) * .1 - UP * .03] for j in range(8)], UP)
    return c + UP * (height - .03)


def urn(m, p, scale=1., mat='urn'):
    """A classical garden urn on a foot (a lathe of 12 sides), its bowl filled with soil."""
    prof = [(.16, 0.), (.16, .06), (.09, .1), (.08, .22), (.2, .32), (.28, .5), (.3, .62), (.33, .68)]
    prof = [(r * scale, z * scale) for r, z in prof]
    c = np.asarray(p, float)
    rings = [[c + np.array([math.cos(q) * r, math.sin(q) * r, z]) for q in np.linspace(0, 2 * math.pi, 12, endpoint=False)] for r, z in prof]
    tris = []
    for a, b in zip(rings[:-1], rings[1:]):
        for j in range(12):
            jj = (j + 1) % 12
            tris += [[a[j], a[jj], b[jj]], [a[j], b[jj], b[j]]]
    m.tris(mat, tris)
    top = c + UP * prof[-1][1] * .97
    m.tris('soil', [[top, top + (rings[-1][j] - top) * .94, top + (rings[-1][(j + 1) % 12] - top) * .94] for j in range(12)], UP)
    return top

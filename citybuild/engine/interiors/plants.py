"""Plants for interiors as meshes (docs/interiors.md): leaves are blades along a curved midrib, cupped and folded at it,
with smooth normals; fronds carry leaflets (small blades) along an arching rachis; trunks and stems are tapered tubes.
Every plant is one of a few kinds built by rule from a seed (sizes, counts, turns and droop vary), at a detail of 1
(lod0) or less (under 0.8, lod1: fewer leaves, two or three segments and three points across, leaflets single
triangles). Nothing is a sphere or a billboard; no texture comes from a photograph.

Each builder adds triangles to a Mesh per material and returns the plant's height and the radius of its trunk (0 when
the cat can walk through it). Built at base (0, 0, 0), a plant is a package asset that instances place, turn, scale
and tint."""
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


def _width(shape, t, width):
    if shape == 'strap':
        return width * (1 - t ** 4) * min(1., 3 * t + .35)
    if shape == 'oval':
        return width * math.sin(math.pi * min(.999, .08 + .92 * t)) ** .8
    if shape == 'paddle':
        return width * math.sin(math.pi * min(.999, .05 + .95 * t)) ** .35
    if shape == 'heart':
        return width * math.sin(math.pi * min(.999, .25 + .75 * t)) ** .6 * (1.15 - .3 * t)
    return width * math.sin(math.pi * t) ** .7


def blade(m, mat, base, heading, rise, length, width, droop=.6, fold=.35, segs=5, shape='lance', twist=0., cols=5, edge=None,
          rng=None, curl=.12):
    """A leaf blade from base: its midrib leaves at `rise` radians over the horizontal towards `heading` (radians, ENU)
    and bends down by `droop` radians over its length; width from the shape ('lance', 'strap', 'oval', 'paddle',
    'heart'); folded at the midrib by `fold` radians and cupped by `curl`; `twist` turns it about its midrib. `cols`
    points across (3 or 5); `edge` 'serrate' gives a toothed margin, 'split' tears it through to near the midrib at a
    few places (a banana's leaf in the wind: each strip past a tear hangs a little lower). Smooth normals, the upper
    surface facing up."""
    d = np.array([math.cos(heading), math.sin(heading), 0.])
    s = _side(d)
    across = np.linspace(-1., 1., cols)
    if edge == 'serrate':
        segs *= 2
    P, N = [], []
    p = np.asarray(base, float)
    step = length / segs
    frames = []
    for k in range(segs + 1):
        t = k / segs
        a = rise - droop * t ** 1.4
        tang = d * math.cos(a) + UP * math.sin(a)
        if k:
            p = p + tang * step
        w = _width(shape, t, width)
        if edge == 'serrate' and 0 < k < segs and k % 2:
            w *= .86
        n = _unit(np.cross(s, tang))
        ang = twist * t
        sv = s * math.cos(ang) + n * math.sin(ang)
        nv = _unit(np.cross(sv, tang))
        frames.append((p.copy(), tang, sv, nv, w))
    for p, tang, sv, nv, w in frames:
        half = w / 2
        row = [p + sv * half * a * math.cos(fold) + nv * half * (abs(a) * math.sin(fold) + curl * a * a) for a in across]
        P.append(row)
    P = np.asarray(P)                                            # (segs+1, cols, 3)
    up = [-f[3] for f in frames]                                 # nv is the blade's underside; its upper side is -nv
    # Vertex normals: the faces round each point, averaged (the blade is one smooth sheet), on its upper side.
    acc = np.zeros_like(P)
    for k in range(segs):
        for c in range(cols - 1):
            f = np.cross(P[k + 1, c + 1] - P[k, c], P[k, c + 1] - P[k + 1, c])
            if np.dot(f, up[k]) < 0:
                f = -f
            for (i, j) in ((k, c), (k + 1, c), (k + 1, c + 1), (k, c + 1)):
                acc[i, j] += f
    N = acc / np.maximum(np.linalg.norm(acc, axis=2, keepdims=True), 1e-12)
    # Tears: per side, the stations where the margin is torn; each strip past one hangs lower at the margin.
    drop = np.zeros((segs + 1, 2))
    if edge == 'split' and rng is not None and segs >= 4:
        for side in (0, 1):
            for k in sorted(rng.choice(np.arange(2, segs), size=min(segs - 2, int(rng.integers(2, 5))), replace=False)):
                drop[k:, side] += .045 * width
    tris, nrms = [], []
    for k in range(segs):
        for c in range(cols - 1):
            ids = ((k, c), (k + 1, c), (k + 1, c + 1), (k, c + 1))
            corner = []
            for i, j in ids:
                dz = drop[k, int(across[j] > 0)] * abs(across[j])   # a strip keeps its own drop at both of its ends
                corner.append(P[i, j] + frames[i][3] * dz - frames[i][1] * dz * .25)
            na = [N[i, j] for i, j in ids]
            for q in ((0, 1, 2), (0, 2, 3)):                    # wound so that the face looks to the upper side
                t, n_ = [corner[x] for x in q], [na[x] for x in q]
                if np.dot(np.cross(t[1] - t[0], t[2] - t[0]), n_[0] + n_[1] + n_[2]) < 0:
                    t, n_ = [t[0], t[2], t[1]], [n_[0], n_[2], n_[1]]
                tris.append(t)
                nrms.append(n_)
    T = np.asarray(tris)
    good = np.linalg.norm(np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]), axis=1) > 1e-10
    if good.any():
        m.smooth(mat, T[good], np.asarray(nrms)[good])
    return frames[-1][0]


def tube(m, mat, path, radii, sides=6, caps=False):
    """A tube along a 3D path (points) with a radius at each point (tapering), smooth-shaded."""
    P = [np.asarray(p, float) for p in path]
    rings, dirs = [], []
    for k, p in enumerate(P):
        t = _unit(P[min(k + 1, len(P) - 1)] - P[max(k - 1, 0)])
        a = _side(t) if abs(t[2]) < .99 else np.array([1., 0., 0.])
        b = np.cross(t, a)
        ds = [a * math.cos(q) + b * math.sin(q) for q in np.linspace(0, 2 * math.pi, sides, endpoint=False)]
        rings.append([p + dv * radii[k] for dv in ds])
        dirs.append(ds)
    tris, nrms = [], []
    for k in range(len(P) - 1):
        r0, r1, d0, d1 = rings[k], rings[k + 1], dirs[k], dirs[k + 1]
        for j in range(sides):
            jj = (j + 1) % sides
            tris += [(r0[j], r1[j], r1[jj]), (r0[j], r1[jj], r0[jj])]
            nrms += [(d0[j], d1[j], d1[jj]), (d0[j], d1[jj], d0[jj])]
    m.smooth(mat, tris, nrms)
    if caps:
        top = rings[-1]
        m.tris(mat, [[P[-1], top[j], top[(j + 1) % sides]] for j in range(sides)], UP)


def frond(m, mat, base, heading, rise, length, pairs, leaflet, droop=.9, segs=6, stiff=.6, rachis=None, taper=.55, detail=1.):
    """A pinnate frond (palm, cycad, fern): an arching rachis (a flat strip) with `pairs` pairs of leaflets, each a narrow
    curved blade angled forward from the rachis and drooping; leaflets shorten towards the tip."""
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
    m.tris(mat, strip, UP)
    for i in range(pairs):
        t = (i + 1) / (pairs + 1)
        k = min(segs - 1, int(t * segs))
        f = t * segs - k
        p = pts[k] * (1 - f) + pts[k + 1] * f
        tang = tangs[k]
        ln = leaflet * (1 - taper * t ** 1.5) * (.75 + .25 * math.sin(math.pi * min(1., t * 1.6)))
        for side in (-1, 1):
            out = _unit(s * side * math.cos(.75) + tang * math.sin(.75))
            h = math.atan2(out[1], out[0])
            r = math.asin(max(-1., min(1., out[2]))) - (1 - stiff) * .7
            if detail >= .8:
                blade(m, mat, p, h, r, ln, ln * .14, droop=(1 - stiff) * .9 + .15, fold=.25, segs=3 if ln > .3 else 2, cols=3, curl=.05)
            else:
                q = p + _unit(np.array([math.cos(h) * math.cos(r), math.sin(h) * math.cos(r), math.sin(r)])) * ln
                m.tris(mat, [[p, q + s * ln * .05, q - s * ln * .05]], UP)
    return pts[-1]


# ------------------------------------------------------------------------------------------------------------ kinds
def keep(k, detail):
    """Whether the k-th leaf (stem, frond, flower) of a plant is built at this detail: every one at lod0, an even share
    below it. Every random value is drawn at either detail, so lod1 keeps a subset of lod0's leaves, each where lod0
    has it."""
    return detail >= .8 or int((k + 1) * detail) > int(k * detail)


def fine(detail):
    return detail >= .8


def rosette(m, rng, p, detail, size=1., mats=('leaf_mid', 'leaf_dark'), flower=None, kind='strap'):
    """A rosette (bromeliad, aspidistra, cordyline seedling): strap or lance leaves from one point, arching out, with
    toothed margins; with a flower spike of bracts in `flower` colour."""
    for k in range(int(rng.integers(10, 16))):
        h, rise = k * 2.39996 + rng.uniform(-.2, .2), rng.uniform(.6, 1.25)
        L, W, dr = size * rng.uniform(.35, .6), size * rng.uniform(.05, .085), rng.uniform(.4, 1.0)
        if keep(k, detail):
            blade(m, mats[k % len(mats)], (p[0], p[1], p[2] + .03), h, rise, L, W, droop=dr, fold=.45, segs=5 if fine(detail) else 2, shape=kind,
                  cols=5 if fine(detail) else 3, edge='serrate' if fine(detail) and kind == 'strap' else None)
    top = .45 * size
    if flower and detail > .3:
        tube(m, 'stem', [(p[0], p[1], p[2]), (p[0], p[1], p[2] + top)], [.012, .008], 5)
        for k in range(6):
            blade(m, flower, (p[0], p[1], p[2] + top * (.55 + .08 * k)), k * 1.3, .9, size * .12, size * .045, droop=.3, fold=.2, segs=2, cols=3)
    return .5 * size, 0.


def elephant_ear(m, rng, p, detail, size=1.):
    """Elephant ears (Alocasia, Colocasia): a few huge oval-hearted leaves on long petioles, hanging tip down, cupped."""
    top = 0.
    base = np.asarray(p, float)
    for k in range(int(rng.integers(5, 9))):
        h = k * 2.39996 + rng.uniform(-.3, .3)
        stalk, lean = size * rng.uniform(.8, 1.5), rng.uniform(.15, .45)
        rise, L, W, dr = rng.uniform(-.55, .05), size * rng.uniform(.55, .95), size * rng.uniform(.45, .7), rng.uniform(.4, .8)
        d = np.array([math.cos(h), math.sin(h), 0.])
        tip = base + d * stalk * math.sin(lean) + UP * stalk * math.cos(lean)
        top = max(top, tip[2] - base[2] + .3 * size)
        if keep(k, detail):
            tube(m, 'stem', [base, base + (tip - base) * .55 + d * stalk * .06, tip], [.025 * size, .018 * size, .012 * size], 6 if fine(detail) else 4)
            blade(m, 'leaf_mid' if k % 3 else 'leaf_light', tip, h, rise, L, W, droop=dr, fold=.18, segs=7 if fine(detail) else 3, shape='heart',
                  cols=5 if fine(detail) else 3, curl=.18)
    return top, .06 * size


def shrub(m, rng, p, detail, height):
    """A leafy shrub (dracaena, schefflera, hibiscus, philodendron bush): a few leaning stems, each with oval or lance
    leaves spiralling along its upper half, pointing out and up; some species' leaves toothed."""
    stems = int(rng.integers(3, 6))
    mats = (('leaf_mid', 'leaf_dark'), ('leaf_light', 'leaf_mid'), ('leaf_dark', 'leaf_mid'))[int(rng.integers(3))]
    shape = ('oval', 'lance')[int(rng.integers(2))]
    teeth = 'serrate' if shape == 'oval' and rng.random() < .5 else None
    base = np.asarray(p, float)
    for k in range(stems):
        a = k * 2.39996 + rng.uniform(-.4, .4)
        lean, h = rng.uniform(.08, .35), height * rng.uniform(.65, 1.)
        d = np.array([math.cos(a), math.sin(a), 0.])
        top = base + d * h * math.sin(lean) + UP * h * math.cos(lean)
        tube(m, 'stem', [base, base + (top - base) * .5 + d * h * .04, top], [.03, .022, .014], 5 if fine(detail) else 4)
        n = int(rng.integers(10, 16))
        for j in range(n):
            q = base + (top - base) * (.4 + .6 * j / max(1, n - 1))
            rise, L, W, dr = rng.uniform(.1, .7), height * rng.uniform(.16, .27), height * rng.uniform(.07, .11), rng.uniform(.25, .6)
            if keep(j, detail):
                blade(m, mats[j % 2], q, a + j * 2.39996, rise, L, W, droop=dr, fold=.3, segs=4 if fine(detail) else 2, shape=shape,
                      cols=5 if fine(detail) else 3, edge=teeth if fine(detail) else None)
    return height, .04


def fern(m, rng, p, detail, size=1.):
    """A ground fern: arching fronds from a crown."""
    for k in range(int(rng.integers(8, 12))):
        h, rise, L, dr = k * 2.39996 + rng.uniform(-.3, .3), rng.uniform(.7, 1.15), size * rng.uniform(.6, 1.0), rng.uniform(.8, 1.3)
        if keep(k, detail):
            frond(m, 'frond' if k % 2 else 'leaf_light', (p[0], p[1], p[2] + .05), h, rise, L, 10 if fine(detail) else 6, size * .14, droop=dr,
                  segs=5 if fine(detail) else 3, stiff=.35, detail=detail)
    return .55 * size, 0.


def tree_fern(m, rng, p, detail, height):
    """A tree fern: a slender mossy trunk, slightly bent, crowned with long arching fronds."""
    lean = rng.uniform(-.12, .12, 2)
    trunk = [np.asarray(p, float) + np.array([lean[0] * t * t, lean[1] * t * t, 0.]) * height + UP * height * t for t in np.linspace(0, 1, 6)]
    tube(m, 'trunk_fern', trunk, [.16, .14, .13, .12, .12, .13], 10 if fine(detail) else 6)
    for k in range(int(rng.integers(9, 12))):
        rise, L, dr = rng.uniform(.35, .8), rng.uniform(1.6, 2.4), rng.uniform(.8, 1.3)
        if keep(k, detail):
            frond(m, 'frond', trunk[-1], k * 2.39996, rise, L, 14 if fine(detail) else 8, .3, droop=dr, segs=6 if fine(detail) else 3, stiff=.45, detail=detail)
    return height + .6, .16


def banana(m, rng, p, detail, height):
    """A banana: a green pseudostem and broad paddle leaves rising and arching over, their margins torn."""
    stem = [np.asarray(p, float) + UP * height * t for t in np.linspace(0, .7, 5)]
    tube(m, 'stem_banana', stem, [.14, .125, .11, .1, .09], 10 if fine(detail) else 6)
    for k in range(int(rng.integers(6, 9))):
        lift, h, rise = rng.uniform(-.1, .2), k * 2.39996 + rng.uniform(-.2, .2), rng.uniform(.7, 1.2)
        L, W, dr = height * rng.uniform(.45, .65), rng.uniform(.38, .55), rng.uniform(.9, 1.5)
        tears = np.random.default_rng(int(rng.integers(1 << 30)))
        if keep(k, detail):
            blade(m, 'leaf_light' if k % 2 else 'leaf_mid', stem[-1] + UP * lift, h, rise, L, W, droop=dr, fold=.12, segs=8 if fine(detail) else 3,
                  shape='paddle', cols=5 if fine(detail) else 3, edge='split' if fine(detail) else None, rng=tears, curl=.06)
    return height + .3, .14


def palm(m, rng, p, detail, height):
    """A feather palm: a ringed trunk, gently curved, and a crown of pinnate fronds."""
    lean = rng.uniform(-.06, .06, 2)
    trunk = [np.asarray(p, float) + np.array([lean[0] * t * t, lean[1] * t * t, 0.]) * height + UP * height * t for t in np.linspace(0, 1, 7)]
    tube(m, 'trunk_palm', trunk, [.24, .21, .19, .18, .17, .17, .19], 12 if fine(detail) else 6)
    reach = min(3.2, .35 * height + .8)
    for k in range(int(rng.integers(11, 16))):
        h, rise, L, dr = k * 2.39996 + rng.uniform(-.15, .15), rng.uniform(.2, 1.0), reach * rng.uniform(.85, 1.1), rng.uniform(1.0, 1.6)
        if keep(k, detail):
            frond(m, 'frond' if k % 3 else 'leaf_mid', trunk[-1], h, rise, L, 20 if fine(detail) else 12, .6, droop=dr, segs=7 if fine(detail) else 4,
                  stiff=.35, rachis=.02, detail=detail)
    return height + .7, .2


def cycad(m, rng, p, detail, size=1.):
    """A cycad: a stout scaled trunk and a vase of stiff pinnate fronds."""
    h = size * rng.uniform(.4, .8)
    tube(m, 'trunk_palm', [p, np.asarray(p, float) + UP * h * .5, np.asarray(p, float) + UP * h], [.28 * size, .25 * size, .22 * size],
         10 if fine(detail) else 6, caps=True)
    top = np.asarray(p, float) + UP * h
    for k in range(int(rng.integers(12, 16))):
        rise, L, dr = rng.uniform(.75, 1.15), size * rng.uniform(1.3, 1.8), rng.uniform(.4, .8)
        if keep(k, detail):
            frond(m, 'frond', top, k * 2.39996, rise, L, 16 if fine(detail) else 8, .28 * size, droop=dr, segs=6 if fine(detail) else 3, stiff=.85,
                  taper=.3, detail=detail)
    return h + 1.4 * size, .3 * size


def climber(m, rng, p, detail, height, radius=.2):
    """A climber (philodendron, pothos) up a column: heart leaves spiralling round it on short stalks."""
    n = max(8, int(height * 14 * detail))
    for k in range(n):
        t = (k + rng.uniform(0, 1)) / n
        a = k * 2.39996
        q = np.asarray(p, float) + np.array([math.cos(a), math.sin(a), 0.]) * (radius + .02) + UP * height * t
        blade(m, 'leaf_dark' if k % 3 else 'leaf_mid', q, a + rng.uniform(-.5, .5), rng.uniform(-.6, .2), rng.uniform(.14, .26), rng.uniform(.1, .17),
              droop=.3, fold=.15, segs=3 if fine(detail) else 2, shape='heart', cols=5 if fine(detail) else 3)
    return height, 0.


def orchid(m, rng, p, detail, colour='flower_white'):
    """An orchid: a few broad strap leaves and an arching spray of flowers."""
    for k in range(3):
        h, L = k * 2.1 + rng.uniform(-.2, .2), rng.uniform(.18, .26)
        blade(m, 'leaf_mid', (p[0], p[1], p[2] + .02), h, .4, L, .06, droop=.6, fold=.3, segs=3 if fine(detail) else 2, shape='oval',
              cols=5 if fine(detail) else 3)
    if detail > .3:
        h, a = rng.uniform(.35, .55), rng.uniform(0, 6.28)
        d = np.array([math.cos(a), math.sin(a), 0.])
        path = [np.asarray(p, float) + UP * h * t + d * .25 * t * t for t in np.linspace(0, 1, 5)]
        tube(m, 'stem', path, [.005] * 5, 3)
        for k in range(8):
            if not keep(k, detail):
                continue
            t = .45 + .55 * k / 7
            c = np.asarray(p, float) + UP * h * min(1, t) + d * .25 * t * t - UP * .02 * k
            for j in range(5 if fine(detail) else 3):
                blade(m, colour, c, j * 2 * math.pi / (5 if fine(detail) else 3) + a, .25, .035, .028, droop=.5, fold=.2, segs=2, cols=3, shape='oval', curl=.15)
    return .5, 0.


def groundcover(m, rng, p, detail, size=1.):
    """A low clump (peperomia, fittonia, pilea): 20 to 30 small oval leaves, 5 to 12 cm long, each held out on its
    stalk 5 to 22 cm over the soil, some species' toothed; `size` scales the clump (0.45 m across at 1)."""
    teeth = 'serrate' if rng.random() < .4 else None
    base = np.asarray(p, float)
    for k in range(int(rng.integers(20, 30))):
        a, r = k * 2.39996 + rng.uniform(-.3, .3), math.sqrt(rng.uniform(0, 1)) * .22 * size
        up_, L, W = rng.uniform(.05, .22) * size, size * rng.uniform(.05, .12), size * rng.uniform(.035, .07)
        turn, rise, dr = rng.uniform(-.5, .5), rng.uniform(-.1, .35), rng.uniform(.2, .5)
        if keep(k, detail):
            d = np.array([math.cos(a), math.sin(a), 0.])
            leaf = base + d * r + UP * up_
            if fine(detail):
                tube(m, 'stem', [base + d * r * .3, leaf], [.003 * size, .002 * size], 3)
            blade(m, ('leaf_light', 'leaf_mid', 'leaf_dark')[k % 3], leaf, a + turn, rise, L, W, droop=dr, fold=.15, segs=3 if fine(detail) else 2,
                  shape='oval', cols=3, edge=teeth if fine(detail) else None)
    return .25 * size, 0.


def papyrus(m, rng, p, detail, height):
    """A papyrus or sedge clump: thin stems, each with a spray of thread leaves."""
    for k in range(int(rng.integers(12, 20))):
        a, lean, h = rng.uniform(0, 6.28), rng.uniform(0, .25), height * rng.uniform(.7, 1.)
        rises = rng.uniform(-.1, .5, 10)
        if not keep(k, detail):
            continue
        d = np.array([math.cos(a), math.sin(a), 0.])
        top = np.asarray(p, float) + d * h * math.sin(lean) + UP * h * math.cos(lean)
        tube(m, 'stem', [p, top], [.008, .004], 3)
        for j in range(0, 10, 1 if fine(detail) else 2):
            blade(m, 'leaf_light', top, a + j * .63, rises[j], .24, .012, droop=.6, fold=0., segs=2, cols=3, curl=0.)
    return height, 0.


def pitcher(m, rng, p, detail):
    """Pitcher plants (Sarracenia): upright trumpets, each with a hood."""
    for k in range(int(rng.integers(6, 11))):
        a, r0, h = rng.uniform(0, 6.28), rng.uniform(0, .12), rng.uniform(.35, .65)
        if keep(k, detail):
            base = np.asarray(p, float) + np.array([math.cos(a), math.sin(a), 0.]) * r0
            tube(m, 'pitcher', [base, base + UP * h * .5, base + UP * h], [.008, .025, .04], 6 if fine(detail) else 4)
            blade(m, 'pitcher_hood', base + UP * h, a, .4, .07, .07, droop=1.2, fold=.5, segs=2, cols=3, shape='oval')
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

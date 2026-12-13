"""Which street-library tree stands where a regional chunk has a tree: Sierra Nevada species by elevation and the chunk's
class, mixed deterministically per tree, the specimen size nearest the tree's height, and the LOD for its distance.

The chunks keep only a class per tree (conifer or broadleaf, chunk.py) from LANDFIRE cover and height or the lidar canopy.
The species follow the west slope's belts: ponderosa pine, incense cedar and black oak in the lower mixed conifer forest
(about 900 to 1,800 m); white fir and Jeffrey pine above; red fir from about 2,100 m to the subalpine belt, where Jeffrey
pine stands for the open high-elevation pines. Below 900 m the broadleaves are the foothill oaks, drawn as the street
library's live oak and black oak. Plain Python and numpy, so the review render (Blender) and the tests share it.
"""
import numpy as np

CONIFERS = ('ponderosa_pine', 'incense_cedar', 'white_fir', 'jeffrey_pine', 'red_fir')
# Share of each conifer at an elevation (metres above sea level); linear between the knots, constant beyond them.
CONIFER_BELTS = ((900, (.52, .30, .10, .08, 0)),
                 (1500, (.36, .25, .24, .15, 0)),
                 (2000, (.10, .10, .35, .30, .15)),
                 (2400, (0, 0, .15, .30, .55)),
                 (2900, (0, 0, 0, .45, .55)))
LIVE_OAK_BELOW_900 = .6          # foothill broadleaves below 900 m: live oaks, the rest black oak; black oak above
FALLBACK = {'conifer': 'tree_monterey_pine_large', 'broadleaf': 'tree_coast_live_oak_large'}
NEAR_M, MID_M = 120., 450.        # LOD0 within this distance of a ground-level camera, LOD1 within that, else LOD2


def units(xs, ys):
    """Uniform numbers in [0, 1) fixed by each tree's position (to the decimetre): a tree always gets the same draw."""
    m = np.uint64
    with np.errstate(over='ignore'):
        a = np.rint(np.asarray(xs, float) * 10).astype(np.int64).astype(m)
        b = np.rint(np.asarray(ys, float) * 10).astype(np.int64).astype(m)
        h = (a * m(0x9E3779B1)) ^ (b * m(0x85EBCA77))
        h = (h ^ (h >> m(30))) * m(0xBF58476D1CE4E5B9)
        h = (h ^ (h >> m(27))) * m(0x94D049BB133111EB)
        return ((h ^ (h >> m(31))) >> m(11)).astype(float) / float(1 << 53)


def conifer_shares(elevation_m):
    """{species: share} of the conifers at an elevation."""
    knots = [k for k, _ in CONIFER_BELTS]
    w = np.array([np.interp(elevation_m, knots, [s[i] for _, s in CONIFER_BELTS]) for i in range(len(CONIFERS))])
    return dict(zip(CONIFERS, w / w.sum()))


def choose(xs, ys, elevations_m, cls):
    """Species names for trees at (xs, ys) east/north metres on ground elevations_m above sea level, all of class cls."""
    u = units(xs, ys);e = np.asarray(elevations_m, float)
    if cls == 'broadleaf':
        return np.where((e < 900) & (u < LIVE_OAK_BELOW_900), 'coast_live_oak', 'california_black_oak').astype(object)
    knots = [k for k, _ in CONIFER_BELTS]
    w = np.stack([np.interp(e, knots, [s[i] for _, s in CONIFER_BELTS]) for i in range(len(CONIFERS))], 1)
    w /= w.sum(1, keepdims=True)
    index = np.minimum((u[:, None] >= np.cumsum(w, 1)).sum(1), len(CONIFERS) - 1)
    return np.array(CONIFERS, dtype=object)[index]


def species(x, y, elevation_m, cls):
    """The species of one tree."""
    return str(choose([x], [y], [elevation_m], cls)[0])


def sizes(heights_m, nominal):
    """For each height, the specimen ({size: nominal height m}) whose height is nearest by ratio: it scales least."""
    names = list(nominal);nom = np.array([nominal[s] for s in names], float)
    k = np.abs(np.log(np.maximum(np.asarray(heights_m, float), .5)[:, None] / nom[None, :])).argmin(1)
    return np.array(names, dtype=object)[k]


def lods(distances_m):
    """Street-library LOD by distance from the nearest ground-level camera: full trees near, silhouettes far."""
    d = np.asarray(distances_m, float)
    return np.where(d < NEAR_M, 'lod0', np.where(d < MID_M, 'lod1', 'lod2')).astype(object)

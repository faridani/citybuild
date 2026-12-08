"""Measured shapes from the USGS 3DEP lidar point cloud (Entwine Point Tiles): grids, roof models, tiers, trees.

Shared by the tile generator (citynext/f6_lidar.py) and OpenBuild (openbuild/lidarshape.py). Everything here is
deterministic arithmetic on public-domain survey points; no learned models.

Grids (any resolution, local ENU metres, z = elevation - datum):
  dsm     highest non-noise return per cell (filled)            dtm   median ground-class return per cell (filled)
  hard    highest single-return point per cell (roofs, paving)  veg   share of first returns that had more echoes
  (filled: cells without a return take their nearest neighbour's value, so `seen` says where the survey has returns)
Roof models. Every one is concave, so it is the minimum of a few planes and the generator can cut exact facets:
  flat      one level plane                  shed      one sloping plane
  gable     two planes meeting on a ridge (axis every 5 degrees, ridge offset across the footprint)
  gambrel   a gable whose sides break from a steep lower slope to a shallower upper one
  hip       every wall of the footprint's hull rises at one pitch (the straight skeleton of a convex hull),
            optionally cut level at a measured top (a hip with a deck)
  pyramid   a hip whose ridge shrinks to a point (square plan)
  mansard   a hip whose sides break from a steep lower slope to a near-level upper one
  complex   no model within 0.45 m: the measured surface itself, smoothed, on the grid
Tiers: the levels of a stepped building (podium, setbacks, tower) and the outline of each, from the surface heights.
Trees: crowns from the canopy height model (local maxima, crown radius from the cells each top claims).
Structures: raised, level, single-return areas that no footprint covers (unmapped buildings, new construction).
"""
import hashlib
import json
import math
import time
import urllib.request

import numpy as np

R_EARTH = 6378137.
NOISE = (7, 18)
PITCHED = ('gable', 'gambrel', 'hip', 'pyramid', 'mansard', 'shed')


# ----------------------------------------------------------------------------------------------- reading points
def _merc(lon, lat):
    return R_EARTH * math.radians(lon), R_EARTH * math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))


def collections(value):
    """EPT base URLs from a config value: one URL, a list of URLs, or a list of {"url": ...} (a city covered by several
    survey collections, e.g. one per county). Each ends in '/'. {"url": ..., "fallback": true} is an older or wider
    survey, read only where the others leave the ground without returns (Cloud.points)."""
    if not value:
        return []
    out = []
    for item in value if isinstance(value, list) else [value]:
        url = item['url'] if isinstance(item, dict) else str(item)
        out.append(url if url.endswith('/') else url + '/')
    return out


def fallbacks(value):
    """The collections of a config value marked {"fallback": true}, in config order."""
    items = value if isinstance(value, list) else [value] if value else []
    return [u for u, item in zip(collections(value), items) if isinstance(item, dict) and item.get('fallback')]


class Cloud:
    """Entwine Point Tiles sources (one or several collections) read into local ENU metres, every node cached. With one
    collection (fallbacks aside) its nodes live in <cache>/ept (the original layout); otherwise each collection's live in
    <cache>/ept-<collection name>."""

    def __init__(self, base, cache, lat, lon, east, north, datum, agent):
        self.bases = collections(base)
        self.fallback = fallbacks(base)
        self.primary = [b for b in self.bases if b not in self.fallback]
        if not self.primary:
            self.primary, self.fallback = self.bases, []
        self.base = self.bases[0] if self.bases else None
        self.cache = cache
        self.lat, self.lon, self.east, self.north, self.datum = lat, lon, east, north, datum
        self.agent = agent

    def folder(self, base):
        if len(self.primary) == 1 and base == self.primary[0]:
            return self.cache / 'ept'
        return self.cache / ('ept-' + base.rstrip('/').rsplit('/', 1)[-1])

    def cell(self, base):
        """Edge of a collection's voxel at the octree root (bounds / span): it halves with every level."""
        folder = self.folder(base)
        folder.mkdir(parents=True, exist_ok=True)
        ept = json.loads(self.get(base + 'ept.json', folder / 'ept.json'))
        return (ept['bounds'][3] - ept['bounds'][0]) / ept['span']

    def depth_for(self, base, depth):
        """The octree depth of a fallback collection whose voxels are nearest in size to the first collection's at
        `depth` (collections spanning more ground need more levels for the same point spacing)."""
        if depth is None or base in self.primary:
            return depth
        return max(1, depth + int(round(math.log2(self.cell(base) / self.cell(self.primary[0])))))

    def _enu(self, mx, my):
        lon = np.degrees(mx / R_EARTH)
        lat = np.degrees(2 * np.arctan(np.exp(my / R_EARTH)) - math.pi / 2)
        return (lon - self.lon) * self.east, (lat - self.lat) * self.north

    @staticmethod
    def usable(path, data):
        """Whether bytes are worth keeping: not empty; a LAZ node starts with the LAS signature and holds at least its
        header (227 bytes); JSON parses."""
        if not data:
            return False
        if path.name.endswith('.laz'):
            return data[:4] == b'LASF' and len(data) >= 227
        if path.name.endswith('.json'):
            try:
                json.loads(data)
            except ValueError:
                return False
        return True

    def get(self, url, path, fresh=False):
        """The bytes at url, cached at path. A cached file that is empty or broken (a zero-byte response, a write cut
        short) is fetched again; an empty or broken response counts as a failed try, and is never cached. fresh: fetch
        even when the cached file looks whole (a node laspy could not read)."""
        if path.exists():
            data = path.read_bytes()
            if not fresh and self.usable(path, data):
                return data
            print('fetch again', path.name, f'(the cached copy, {len(data)} bytes, is empty or broken)', flush=True)
            path.unlink()
        for k in range(5):
            try:
                time.sleep(.2)
                with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': self.agent}), timeout=300) as r:
                    data = r.read()
                if not self.usable(path, data):
                    raise ValueError(f'empty or broken response ({len(data)} bytes)')
                tmp = path.with_suffix('.part')
                tmp.write_bytes(data)
                tmp.replace(path)
                return data
            except Exception as e:  # network hiccups: retry with backoff
                print('retry', url, e, flush=True)
                time.sleep(3 * 2 ** k)
        raise RuntimeError('fetch failed ' + url)

    def points(self, box, depth=8, need=None):
        """Points inside box (x0, y0, x1, y1 in local metres) down to octree depth `depth` (None: every level), from
        every collection whose bounds reach the box. Returns ({x, y, z, cls, ret, nret}, receipts).

        Then, while more than 1% of the box's 1 m cells in `need` (a mask, e.g. the land; default the whole box) have no
        return, the collections the index left out and after them the fallbacks (in config order, read to depth_for)
        each add their points in the cells still without one, so two surveys never mix in one place. (A collection's
        index nodes are hundreds of metres wide: one whose nodes cover a tile may have points over only half of it.)
        Afterwards `used` lists the collections that gave points."""
        parts, receipts, self.used = [], [], []
        bases, rest = self.primary, []
        if len(bases) > 1:
            # A collection's bounds are a rectangle, its points are not. From each collection's index alone (no point
            # data read) take the ground its nodes cover in the box at the requested depth, then read the collection
            # covering most and add another only where it covers at least a tenth of the box the chosen ones miss.
            import shapely
            from shapely.geometry import box as sbox, Polygon
            x0, y0, x1, y1 = box
            c = [_merc(self.lon + x / self.east, self.lat + y / self.north) for x in (x0, x1) for y in (y0, y1)]
            tile = sbox(min(q[0] for q in c), min(q[1] for q in c), max(q[0] for q in c), max(q[1] for q in c))
            cover = {}
            for base in bases:
                boxes = self._node_boxes(base, box, min(depth or 8, 8))
                cover[base] = shapely.union_all([sbox(*nb) for nb in boxes]).intersection(tile) if boxes else Polygon()
            chosen, covered = [], Polygon()
            for base in sorted(bases, key=lambda b: -cover[b].area):
                gain = cover[base].difference(covered).area
                if gain > 0 and (not chosen or gain >= .1 * tile.area):
                    chosen.append(base)
                    covered = covered.union(cover[base])
            rest = [b for b in sorted(bases, key=lambda b: -cover[b].area) if b not in chosen]
            bases = chosen
        for base in bases:
            pts, rec = self._points(base, box, depth)
            if len(self.bases) > 1:
                rec = [{**r, 'collection': base} for r in rec]
            receipts.extend(rec)
            if pts is not None and len(pts['x']):
                parts.append(pts)
                self.used.append(base)
        if rest or self.fallback:
            x0, y0, x1, y1 = box
            shape_ = (int(math.ceil(y1 - y0)), int(math.ceil(x1 - x0)))
            want = np.ones(shape_, bool) if need is None else need
            have = np.zeros(shape_, bool)
            for p in parts:
                have[_cells(p, box, shape_)] = True
            have = seen(have)
            for base in rest + self.fallback:
                gap = want & ~have
                if gap.sum() <= .01 * max(1, want.sum()):
                    break
                pts, rec = self._points(base, box, self.depth_for(base, depth))
                receipts.extend({**r, 'collection': base, **({'fallback': True} if base in self.fallback else {'gaps': True})} for r in rec)
                if pts is None or not len(pts['x']):
                    continue
                keep = gap[_cells(pts, box, shape_)]
                if keep.any():
                    pts = {k: v[keep] for k, v in pts.items()}
                    parts.append(pts)
                    self.used.append(base)
                    got = np.zeros(shape_, bool)
                    got[_cells(pts, box, shape_)] = True
                    have |= seen(got)
        if not parts:
            return {k: np.zeros(0) for k in ('x', 'y', 'z', 'cls', 'ret', 'nret')}, receipts
        return {k: np.concatenate([p[k] for p in parts]) for k in parts[0]}, receipts

    def _node_boxes(self, base, box, depth):
        """Web Mercator boxes of a collection's nodes with points in the box at `depth` or one above (index only). A
        collection that only has coarse nodes there (sparse points from a node spanning kilometres) covers nothing."""
        nodes, hier = self._nodes(base, box, depth)
        if not nodes:
            return []
        folder = self.folder(base)
        b = json.loads((folder / 'ept.json').read_text())['bounds']
        span = b[3] - b[0]
        out = []
        for k in nodes:
            D, X, Y, _ = map(int, k.split('-'))
            if D >= depth - 1:
                size = span / 2 ** D
                out.append((b[0] + X * size, b[1] + Y * size, b[0] + (X + 1) * size, b[1] + (Y + 1) * size))
        return out

    def _nodes(self, base, box, depth):
        folder = self.folder(base)
        folder.mkdir(parents=True, exist_ok=True)
        ept = json.loads(self.get(base + 'ept.json', folder / 'ept.json'))
        b = ept['bounds']
        span = b[3] - b[0]
        hier = {}
        x0, y0, x1, y1 = box
        c = [_merc(self.lon + x / self.east, self.lat + y / self.north) for x in (x0, x1) for y in (y0, y1)]
        mx0 = min(p[0] for p in c); mx1 = max(p[0] for p in c); my0 = min(p[1] for p in c); my1 = max(p[1] for p in c)
        if mx0 > b[3] or mx1 < b[0] or my0 > b[4] or my1 < b[1]:
            return [], hier

        def hierarchy(key):
            hier.update(json.loads(self.get(base + 'ept-hierarchy/' + key + '.json', folder / ('h-' + key + '.json'))))

        hierarchy('0-0-0-0')
        nodes = []

        def walk(D, X, Y, Z):
            key = f'{D}-{X}-{Y}-{Z}'
            if key not in hier or (depth is not None and D > depth):
                return
            if hier[key] == -1:
                hierarchy(key)
            size = span / 2 ** D
            nx = b[0] + X * size
            ny = b[1] + Y * size
            if nx > mx1 or nx + size < mx0 or ny > my1 or ny + size < my0:
                return
            if hier[key] > 0:
                nodes.append(key)
            for dx in (0, 1):
                for dy in (0, 1):
                    for dz in (0, 1):
                        walk(D + 1, 2 * X + dx, 2 * Y + dy, 2 * Z + dz)

        walk(0, 0, 0, 0)
        return nodes, hier

    def _points(self, base, box, depth):
        import laspy
        folder = self.folder(base)
        folder.mkdir(parents=True, exist_ok=True)
        ept = json.loads(self.get(base + 'ept.json', folder / 'ept.json'))
        b = ept['bounds']
        span = b[3] - b[0]
        hier = {}
        x0, y0, x1, y1 = box
        c = [_merc(self.lon + x / self.east, self.lat + y / self.north) for x in (x0, x1) for y in (y0, y1)]
        mx0 = min(p[0] for p in c); mx1 = max(p[0] for p in c); my0 = min(p[1] for p in c); my1 = max(p[1] for p in c)
        if mx0 > b[3] or mx1 < b[0] or my0 > b[4] or my1 < b[1]:
            return None, []

        def hierarchy(key):
            hier.update(json.loads(self.get(base + 'ept-hierarchy/' + key + '.json', folder / ('h-' + key + '.json'))))

        hierarchy('0-0-0-0')
        nodes = []

        def walk(D, X, Y, Z):
            key = f'{D}-{X}-{Y}-{Z}'
            if key not in hier or (depth is not None and D > depth):
                return
            if hier[key] == -1:
                hierarchy(key)
            size = span / 2 ** D
            nx = b[0] + X * size
            ny = b[1] + Y * size
            if nx > mx1 or nx + size < mx0 or ny > my1 or ny + size < my0:
                return
            if hier[key] > 0:
                nodes.append(key)
            for dx in (0, 1):
                for dy in (0, 1):
                    for dz in (0, 1):
                        walk(D + 1, 2 * X + dx, 2 * Y + dy, 2 * Z + dz)

        walk(0, 0, 0, 0)
        out = {k: [] for k in ('x', 'y', 'z', 'cls', 'ret', 'nret')}
        receipts = []
        for key in nodes:
            p = folder / (key + '.laz')
            data = self.get(base + 'ept-data/' + key + '.laz', p)
            try:
                las = laspy.read(p)
            except Exception as e:  # a node cut short in the cache or on the way: fetch it once more
                print('fetch again', p.name, f'(laspy: {e})', flush=True)
                data = self.get(base + 'ept-data/' + key + '.laz', p, fresh=True)
                las = laspy.read(p)
            mx = np.asarray(las.x); my = np.asarray(las.y)
            keep = (mx >= mx0) & (mx <= mx1) & (my >= my0) & (my <= my1)
            receipts.append({'node': key, 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()})
            if not keep.any():
                continue
            ex, ny = self._enu(mx[keep], my[keep])
            sel = (ex >= x0) & (ex <= x1) & (ny >= y0) & (ny <= y1)
            out['x'].append(ex[sel]); out['y'].append(ny[sel])
            out['z'].append(np.asarray(las.z)[keep][sel] - self.datum)
            out['cls'].append(np.asarray(las.classification)[keep][sel])
            out['ret'].append(np.asarray(las.return_number)[keep][sel])
            out['nret'].append(np.asarray(las.number_of_returns)[keep][sel])
        return {k: np.concatenate(v) if v else np.zeros(0) for k, v in out.items()}, receipts


def _cells(pts, box, shape_, res=1.):
    """Row and column of each point's cell in a grid over box (laid out as grids() does)."""
    i = np.clip(((pts['y'] - box[1]) / res).astype(int), 0, shape_[0] - 1)
    j = np.clip(((pts['x'] - box[0]) / res).astype(int), 0, shape_[1] - 1)
    return i, j


def seen(hard, veg=None, grow=3):
    """Cells the survey has returns in or near: from a boolean mask, or from the hard and veg grids (a cell with any
    first return has one of them). Grown by `grow` cells: a sparse survey (one point per square metre or so) leaves
    many 1 m cells empty between its returns. Elsewhere the filled grids hold a neighbour's value, not a measurement."""
    from scipy import ndimage
    m = np.asarray(hard, bool) if veg is None else (np.isfinite(hard) | np.isfinite(veg))
    return ndimage.binary_dilation(m, iterations=grow) if grow and m.any() else m


def current(g, collections, need=None):
    """Whether grids cached in the open npz `g` still stand: read by this version with every collection now configured
    (its 'considered'), or of a city with one collection, or leaving at most 1% of `need` (default: every cell) without
    returns. An older version took one collection where its index said so, even when that one had points over half the
    box, and read no fallbacks."""
    if 'considered' in g.files and set(collections) <= set(json.loads(str(g['considered']))):
        return True
    if len(collections) < 2:
        return True
    gap = ~seen(g['hard'], g['veg'])
    if need is None:
        return gap.sum() <= .01 * gap.size
    return (gap & need).sum() <= .01 * max(1, need.sum())


def _fill(a):
    from scipy import ndimage
    if np.isnan(a).all():
        return np.zeros_like(a)
    if np.isnan(a).any():
        idx = ndimage.distance_transform_edt(np.isnan(a), return_distances=False, return_indices=True)
        a = a[tuple(idx)]
    return a


def grids(pts, box, res=1.0, layers=('dsm', 'dtm', 'hard')):
    """Grids over box at `res` metres. dsm and dtm are filled; hard keeps NaN where no single return fell; veg is the
    share (0-1) of first returns in the cell that came with more echoes (foliage), NaN where there were none."""
    x0, y0, x1, y1 = box
    w = int(math.ceil((x1 - x0) / res)); h = int(math.ceil((y1 - y0) / res))
    ok = ~np.isin(pts['cls'], NOISE)
    i = np.clip(((pts['y'] - y0) / res).astype(int), 0, h - 1)
    j = np.clip(((pts['x'] - x0) / res).astype(int), 0, w - 1)
    out = {}
    dsm = np.full((h, w), -np.inf, np.float32)
    np.maximum.at(dsm, (i[ok], j[ok]), pts['z'][ok])
    dsm[~np.isfinite(dsm)] = np.nan
    if 'hard' in layers:
        one = ok & (pts['nret'] == 1)
        hard = np.full((h, w), -np.inf, np.float32)
        np.maximum.at(hard, (i[one], j[one]), pts['z'][one])
        hard[~np.isfinite(hard)] = np.nan
        out['hard'] = hard
    if 'dtm' in layers:
        g = pts['cls'] == 2
        dtm = np.full((h, w), np.nan, np.float32)
        order = np.lexsort((pts['z'][g], i[g] * w + j[g]))
        cells = (i[g] * w + j[g])[order]
        zs = pts['z'][g][order]
        u, start, count = np.unique(cells, return_index=True, return_counts=True)
        dtm.flat[u] = zs[start + count // 2]
        out['dtm'] = _fill(dtm)
    if 'veg' in layers:
        first = ok & (pts['ret'] == 1) & (pts['cls'] != 2)
        total = np.zeros((h, w), np.float32); multi = np.zeros((h, w), np.float32)
        np.add.at(total, (i[first], j[first]), 1)
        np.add.at(multi, (i[first], j[first]), (pts['nret'][first] > 1).astype(np.float32))
        with np.errstate(invalid='ignore', divide='ignore'):
            out['veg'] = np.where(total > 0, multi / np.maximum(total, 1), np.nan).astype(np.float32)
    out['dsm'] = _fill(dsm)
    return out


# ------------------------------------------------------------------------------------------------- roof models
def trimmed(res):
    """Mean of the smallest 80% of absolute residuals: chimneys, vents and overhanging foliage do not count."""
    a = np.abs(res)
    k = max(3, int(len(a) * .8))
    return float(np.sort(a)[:k].mean())


def _lsq(A, z):
    coef = np.linalg.lstsq(A, z, rcond=None)[0]
    return coef, trimmed(z - A @ coef)


def hull_of(footprint, rect_share=.82, max_edges=8):
    """The polygon whose walls carry a hipped roof: the minimum rotated rectangle when the footprint nearly fills it,
    otherwise the convex hull, simplified until it has at most max_edges walls. Counter-clockwise, closed."""
    from shapely.geometry.polygon import orient
    rect = footprint.minimum_rotated_rectangle
    if rect.area > 0 and footprint.area / rect.area >= rect_share:
        g = rect
    else:
        g = footprint.convex_hull
        tol = .25
        while len(g.exterior.coords) - 1 > max_edges and tol < 8:
            g = footprint.convex_hull.simplify(tol)
            tol *= 1.6
        if g.geom_type != 'Polygon' or g.area < .5 * footprint.convex_hull.area:
            g = rect
    return orient(g, 1)


def walls_of(poly):
    """(inward normal, offset) per wall of a counter-clockwise convex polygon: distance inside = n.p - c."""
    pts = np.asarray(poly.exterior.coords)[:, :2]
    out = []
    for a, b in zip(pts, pts[1:]):
        L = float(np.linalg.norm(b - a))
        if L < 1e-3:
            continue
        t = (b - a) / L
        n = np.array([-t[1], t[0]])
        out.append((n, float(n @ a)))
    return out


def inside_distance(walls, x, y):
    return np.min([n[0] * x + n[1] * y - c for n, c in walls], axis=0)


def _angle(slope):
    return math.degrees(math.atan(max(slope, 0.)))


def local_std(a, size=3):
    """Spread of a grid over size x size windows (vectorised)."""
    from scipy import ndimage
    a = a.astype(np.float64)
    m = ndimage.uniform_filter(a, size)
    return np.sqrt(np.maximum(ndimage.uniform_filter(a * a, size) - m * m, 0)).astype(np.float32)


def fit_roof(xyz, footprint, outline=None, max_pitch=55.):
    """The best roof model for single-return roof cells (N x 3, local metres) inside a footprint polygon (the
    footprint shrunk clear of the walls); outline is the full footprint, whose hull carries hipped roofs.

    Returns a dict; 'shape' is one of flat, shed, gable, gambrel, hip, pyramid, mansard or complex (or unknown with
    too few cells). Keys from the first version (eave_m, ridge_m, ridge_axis_deg, ridge_offset_m, pitch_deg,
    centroid_enu_m, flat_residual_m, gable_residual_m) are always present so older readers keep working."""
    x, y, z = xyz.T
    cx, cy = x.mean(), y.mean()
    X = x - cx; Y = y - cy
    res = {}
    # A single plane: flat or shed.
    pcoef, flat = _lsq(np.column_stack([X, Y, np.ones_like(X)]), z)
    res['plane'] = round(flat, 3)
    # Gable: a two-plane ridge over every axis (5 degree steps) and seven ridge offsets.
    ring = np.asarray(footprint.exterior.coords)[:, :2] - [cx, cy]
    best = None
    for deg in range(0, 180, 5):
        t = math.radians(deg)
        n = np.array([-math.sin(t), math.cos(t)])
        v = X * n[0] + Y * n[1]
        rv = ring @ n
        for vc in np.linspace(rv.min() + .25 * (rv.max() - rv.min()), rv.max() - .25 * (rv.max() - rv.min()), 7):
            c, r = _lsq(np.column_stack([np.ones_like(v), -np.abs(v - vc)]), z)
            if best is None or r < best[0]:
                best = (r, deg, float(vc), float(c[0]), float(c[1]), float(max(rv.max() - vc, vc - rv.min())))
    r_gable, deg, vc, ridge, slope, half = best
    res['gable'] = round(r_gable, 3)
    angle = _angle(slope); rise = slope * half
    out = {'shape': 'flat', 'flat_residual_m': round(flat, 3), 'gable_residual_m': round(r_gable, 3), 'ridge_axis_deg': deg,
           'ridge_offset_m': round(vc, 2), 'ridge_m': round(ridge, 2), 'pitch_deg': round(angle, 1), 'eave_m': round(ridge - rise, 2),
           'centroid_enu_m': [round(cx, 2), round(cy, 2)]}
    candidates = []        # (residual, parameters, shape, fields)
    if slope > 0 and 12 <= angle <= max_pitch and rise >= .9:
        candidates.append((r_gable, 2, 'gable', {}))
    # Gambrel: the same ridge, sides breaking at a fraction of the half width.
    t = math.radians(deg)
    n = np.array([-math.sin(t), math.cos(t)])
    v = X * n[0] + Y * n[1]
    d = half - np.abs(v - vc)
    gb = None
    for f in (.25, .35, .45, .55, .65):
        db = f * half
        c, r = _lsq(np.column_stack([np.ones_like(d), np.minimum(d, db), np.maximum(d - db, 0)]), z)
        if gb is None or r < gb[0]:
            gb = (r, db, *map(float, c))
    r_gam, db, e_gam, s1, s2 = gb
    res['gambrel'] = round(r_gam, 3)
    if s1 > 0 and s2 > 0 and s1 >= 1.6 * s2 and 40 <= _angle(s1) <= 80 and 8 <= _angle(s2) <= 40 and s1 * db + s2 * (half - db) >= 1.5:
        candidates.append((r_gam, 3, 'gambrel', {'eave_m': round(e_gam, 2), 'ridge_m': round(e_gam + s1 * db + s2 * (half - db), 2),
                                                 'pitch_deg': round(_angle(s1), 1), 'pitch2_deg': round(_angle(s2), 1), 'break_m': round(db, 2)}))
    # Hip family: distance from the walls of the footprint's hull.
    hull = hull_of(outline if outline is not None else footprint)
    walls = walls_of(hull)
    dh = inside_distance(walls, x, y)
    dmax = float(max(dh.max(), .5))
    hb = None
    for f in (1., .85, .7, .55):
        dc = f * dmax
        c, r = _lsq(np.column_stack([np.ones_like(dh), np.minimum(dh, dc)]), z)
        if hb is None or r < hb[0] - 1e-4:
            hb = (r, dc, *map(float, c))
    r_hip, dc, e_hip, s_hip = hb
    res['hip'] = round(r_hip, 3)
    rect = hull.minimum_rotated_rectangle
    rc = np.asarray(rect.exterior.coords)
    sides = sorted([float(np.linalg.norm(rc[1] - rc[0])), float(np.linalg.norm(rc[2] - rc[1]))])
    if s_hip > 0 and 12 <= _angle(s_hip) <= max_pitch and s_hip * dc >= .9:
        capped = dc < .99 * dmax
        square = sides[0] / max(sides[1], 1e-6) >= .85 and not capped
        candidates.append((r_hip, 2 + capped, 'pyramid' if square else 'hip',
                           {'eave_m': round(e_hip, 2), 'ridge_m': round(e_hip + s_hip * dc, 2), 'pitch_deg': round(_angle(s_hip), 1),
                            'cap_m': round(e_hip + s_hip * dc, 2) if capped else None}))
    mb = None
    for f in (.2, .3, .4, .5):
        db = f * dmax
        c, r = _lsq(np.column_stack([np.ones_like(dh), np.minimum(dh, db), np.maximum(dh - db, 0)]), z)
        if mb is None or r < mb[0]:
            mb = (r, db, *map(float, c))
    r_man, dbm, e_man, m1, m2 = mb
    res['mansard'] = round(r_man, 3)
    # A mansard's steep band is narrow and nearly vertical, so the survey must show it: a band at least 1.8 m deep
    # holding 15% of the roof cells, not a few cells at the wall line.
    band = float((dh < dbm).mean())
    if m1 > 0 and 50 <= _angle(m1) <= 85 and _angle(m2) <= 25 and m1 >= 2.5 * max(m2, 0) and m1 * dbm >= 1.5 and dbm >= 1.8 and band >= .15 and r_man < .3:
        candidates.append((r_man, 3, 'mansard', {'eave_m': round(e_man, 2), 'ridge_m': round(e_man + m1 * dbm + max(m2, 0) * (dmax - dbm), 2),
                                                  'pitch_deg': round(_angle(m1), 1), 'pitch2_deg': round(_angle(m2), 1), 'break_m': round(dbm, 2)}))
    # Shed: the plane itself, when it slopes.
    a, b = float(pcoef[0]), float(pcoef[1])
    grade = math.hypot(a, b)
    fx = ring[:, 0]; fy = ring[:, 1]
    across = float((a * fx + b * fy).max() - (a * fx + b * fy).min())
    if _angle(grade) >= 6 and across >= .8 and _angle(grade) <= 45:
        c0 = float(pcoef[2]) - a * cx - b * cy
        candidates.append((flat, 3, 'shed', {'plane': [round(a, 5), round(b, 5), round(c0, 3)], 'pitch_deg': round(_angle(grade), 1),
                                              'eave_m': round(float(pcoef[2] + (a * fx + b * fy).min()), 2),
                                              'ridge_m': round(float(pcoef[2] + (a * fx + b * fy).max()), 2),
                                              'downhill_deg': round(math.degrees(math.atan2(-b, -a)) % 360, 1)}))
    out['residuals_m'] = res
    pitched = [c for c in candidates if c[2] != 'shed' and c[0] < .6 * flat and c[0] < .45]
    if pitched:
        # Fewer parameters win unless a richer model is clearly closer (5 cm and 15%).
        pitched.sort(key=lambda c: (c[1], c[0]))
        choice = pitched[0]
        for c in pitched[1:]:
            if c[0] < choice[0] - .05 and c[0] < .85 * choice[0]:
                choice = c
        # Among equally simple models the closest wins.
        same = [c for c in pitched if c[1] == choice[1]]
        choice = min(same, key=lambda c: c[0]) if choice in same else choice
        r, _, shape_, fields = choice
        out.update(fields)
        out['shape'] = shape_
        out['fit_m'] = round(r, 3)
        if shape_ in ('hip', 'pyramid', 'mansard'):
            out['hull'] = [[round(float(p[0]), 2), round(float(p[1]), 2)] for p in np.asarray(hull.exterior.coords)[:-1, :2]]
        return out
    shed = [c for c in candidates if c[2] == 'shed']
    if shed and flat < .25:
        out.update(shed[0][3])
        out['shape'] = 'shed'
        out['fit_m'] = round(flat, 3)
        return out
    out['fit_m'] = round(flat, 3)
    out['shape'] = 'flat'
    return out


def complex_surface(z_cells, mask, origin, res, flat_fit, plane_dev_share):
    """A measured roof surface: smoothed heights on the grid when no model fits and the roof is not a plane
    with a few units on it (at least 30% of cells more than 0.5 m off the best plane)."""
    from scipy import ndimage
    if flat_fit < .35 or plane_dev_share < .45:
        return None
    zz = np.where(mask, z_cells, np.nan)
    filled = _fill(zz.copy())
    smooth = ndimage.gaussian_filter(ndimage.median_filter(filled, size=3), .7)
    smooth = np.where(ndimage.binary_dilation(mask, iterations=2), smooth, np.nan)
    rows = [[None if not np.isfinite(v) else int(round(v * 100)) for v in row] for row in smooth]
    return {'origin_enu_m': [round(origin[0], 2), round(origin[1], 2)], 'step_m': res, 'shape': list(smooth.shape), 'z_cm': rows}


# ------------------------------------------------------------------------------------------------------ tiers
def tiers(heights, mask, origin, res, footprint, ground, min_area=16.):
    """Levels of a stepped building from its surface heights inside the footprint (2-D arrays on the grid).
    Returns [{'top_m', 'ring': [[x, y], ...] or 'rings'}] from the lowest level up (the lowest is the whole
    footprint), or [] when the roof is one level."""
    from scipy import ndimage
    import shapely
    from shapely.geometry import box as sbox
    hz = heights[mask]
    if hz.size < 60:
        return []
    lo, hi = float(np.percentile(hz, 10)), float(np.percentile(hz, 97))
    if hi - lo < 2.6 or lo < ground + 2:
        return []
    bins = np.arange(lo - 1, hi + 2, .5)
    hist, edges = np.histogram(hz, bins)
    smooth = np.convolve(hist, [1, 2, 3, 2, 1], 'same')
    need = max(min_area / res ** 2, .06 * hz.size)
    levels = []
    for k in np.argsort(-smooth):
        zc = float((edges[k] + edges[k + 1]) / 2)
        share = int(((hz > zc - 1) & (hz <= zc + 1)).sum())
        if share < need:
            continue
        if all(abs(zc - l) >= 2.6 for l in levels):
            levels.append(zc)
        if len(levels) >= 6:
            break
    levels.sort()
    if len(levels) < 2:
        return []
    out = []
    prev = footprint
    for k, level in enumerate(levels):
        if k == 0:
            top = float(np.median(hz[(hz > level - 1) & (hz <= level + 1)]))
            out.append({'top_m': round(top, 2)})
            continue
        m = ndimage.binary_opening(mask & (heights >= level - 1.2), iterations=1)
        if m.sum() * res ** 2 < min_area:
            break
        ii, jj = np.nonzero(m)
        cells = shapely.box(origin[0] + jj * res, origin[1] + ii * res, origin[0] + (jj + 1) * res, origin[1] + (ii + 1) * res)
        g = shapely.union_all(cells).simplify(res * .75).intersection(prev)
        g = shapely.make_valid(g)
        parts = [p for p in getattr(g, 'geoms', [g]) if p.geom_type == 'Polygon' and p.area >= min_area]
        if not parts:
            break
        g = shapely.union_all(parts)
        sel = m & (heights > level - 1) & (heights <= level + 1)
        top = float(np.median(heights[sel])) if sel.any() else level
        rings = [[[round(float(a), 2), round(float(b), 2)] for a, b in np.asarray(p.exterior.coords)[:-1, :2]] for p in getattr(g, 'geoms', [g])]
        out.append({'top_m': round(top, 2), 'rings': rings})
        prev = g
    return out if len(out) >= 2 else []


# ------------------------------------------------------------------------------------------------------ trees
def trees(dsm, dtm, veg, hard, origin, res, buildings_mask, min_height=3.):
    """Tree crowns from the canopy height model outside building footprints.

    Canopy: at least min_height above the ground and either foliage-like (>= 25% of first returns had more echoes)
    or rough (local spread over 0.6 m). Tops: local maxima of the smoothed canopy in a window that grows with the
    tree's height; each canopy cell joins its nearest top (within 8 m), which gives the crown radius."""
    from scipy import ndimage
    chm = dsm - dtm
    rough = local_std(dsm)
    vegetal = np.nan_to_num(veg, nan=0.) >= .25
    canopy = (chm >= min_height) & ~buildings_mask & (vegetal | (rough > .6))
    canopy = ndimage.binary_opening(canopy, iterations=1)
    if not canopy.any():
        return []
    sm = ndimage.gaussian_filter(np.where(canopy, chm, 0.), 1. / res)
    small = sm == ndimage.maximum_filter(sm, size=max(3, int(round(5 / res)) | 1))
    large = sm == ndimage.maximum_filter(sm, size=max(5, int(round(9 / res)) | 1))
    tops = canopy & (chm >= min_height + 1) & np.where(sm >= 12, large, small)
    lab, n = ndimage.label(tops)
    if n == 0:
        return []
    centres = np.array(ndimage.center_of_mass(tops, lab, range(1, n + 1)))
    marker = np.zeros(dsm.shape, np.int32)
    ci = np.clip(np.round(centres[:, 0]).astype(int), 0, dsm.shape[0] - 1)
    cj = np.clip(np.round(centres[:, 1]).astype(int), 0, dsm.shape[1] - 1)
    marker[ci, cj] = np.arange(1, n + 1)
    dist, idx = ndimage.distance_transform_edt(marker == 0, return_indices=True)
    owner = marker[idx[0], idx[1]]
    owner[~canopy | (dist * res > 8)] = 0
    area = np.bincount(owner.ravel(), minlength=n + 1)[1:] * res ** 2
    out = []
    for k in range(n):
        i, j = ci[k], cj[k]
        h = float(chm[i, j])
        if area[k] < 3 or h < min_height + 1:
            continue
        out.append([round(origin[0] + (j + .5) * res, 2), round(origin[1] + (i + .5) * res, 2), round(h, 1),
                    round(math.sqrt(area[k] / math.pi), 1), round(float(dtm[i, j]), 2)])
    return out


def structures(dsm, dtm, hard, veg, origin, res, covered_mask, min_area=30.):
    """Raised (>= 2.5 m), level, single-return areas no footprint covers: unmapped or newer buildings.
    Returns [{'ring', 'area_m2', 'height_m', 'ground_m'}]."""
    from scipy import ndimage
    import shapely
    chm = dsm - dtm
    hardtop = np.isfinite(hard) & (dsm - np.nan_to_num(hard, nan=-1e9) < .3)
    rough = local_std(dsm)
    m = (chm >= 2.5) & hardtop & (rough < .35) & (np.nan_to_num(veg, nan=0.) < .2) & ~covered_mask
    m = ndimage.binary_opening(m, iterations=1)
    lab, n = ndimage.label(m)
    out = []
    for k, sl in enumerate(ndimage.find_objects(lab), 1):
        part = lab[sl] == k
        a = part.sum() * res ** 2
        if a < min_area:
            continue
        ii, jj = np.nonzero(part)
        ii = ii + sl[0].start; jj = jj + sl[1].start
        g = shapely.union_all(shapely.box(origin[0] + jj * res, origin[1] + ii * res, origin[0] + (jj + 1) * res, origin[1] + (ii + 1) * res))
        g = g.simplify(res * .75)
        if g.geom_type != 'Polygon' or g.area / max(g.minimum_rotated_rectangle.area, 1e-6) < .5:
            continue
        out.append({'ring': [[round(float(a_), 2), round(float(b_), 2)] for a_, b_ in np.asarray(g.exterior.coords)[:-1, :2]],
                    'area_m2': round(float(a), 1), 'height_m': round(float(np.median(chm[ii, jj])), 2), 'ground_m': round(float(np.median(dtm[ii, jj])), 2)})
    return out


def rasterize(polygons, origin, shape_, res, grow=0.):
    """Boolean mask of the cells whose centres fall inside any polygon (grown by `grow` metres)."""
    import shapely
    h, w = shape_
    mask = np.zeros(shape_, bool)
    if not polygons:
        return mask
    yy, xx = np.mgrid[0:h, 0:w]
    cx = origin[0] + (xx + .5) * res
    cy = origin[1] + (yy + .5) * res
    for g in polygons:
        if grow:
            g = g.buffer(grow)
        x0, y0, x1, y1 = g.bounds
        j0 = max(0, int((x0 - origin[0]) / res)); j1 = min(w, int((x1 - origin[0]) / res) + 1)
        i0 = max(0, int((y0 - origin[1]) / res)); i1 = min(h, int((y1 - origin[1]) / res) + 1)
        if j1 <= j0 or i1 <= i0:
            continue
        mask[i0:i1, j0:j1] |= shapely.contains_xy(g, cx[i0:i1, j0:j1], cy[i0:i1, j0:j1])
    return mask


# ------------------------------------------------------------------------------------------ models as planes
def model_planes(fit):
    """The roof of a fit (fit_roof's dict) as planes (a, b, c): z = min over planes of a*x + b*y + c, in absolute
    local metres. None for complex (measured surface) and unknown roofs."""
    shape_ = fit.get('shape')
    if shape_ == 'flat':
        return [(0., 0., float(fit.get('roof_m') or fit['ridge_m']))]
    if shape_ == 'shed':
        a, b, c = fit['plane']
        return [(float(a), float(b), float(c))]
    E = float(fit['eave_m'])
    s1 = math.tan(math.radians(fit['pitch_deg']))
    if shape_ in ('gable', 'gambrel'):
        t = math.radians(fit['ridge_axis_deg'])
        n = np.array([-math.sin(t), math.cos(t)])
        vc = float(n @ np.asarray(fit['centroid_enu_m'])) + float(fit['ridge_offset_m'])
        R = float(fit['ridge_m'])
        if shape_ == 'gable':
            return [(*(-s1 * n), R + s1 * vc), (*(s1 * n), R - s1 * vc)]
        s2 = math.tan(math.radians(fit['pitch2_deg']))
        db = float(fit['break_m'])
        half = db + (R - E - s1 * db) / max(s2, 1e-6)
        out = []
        for sign in (1, -1):
            # Distance from this side's eave line: half - sign * (v - vc).
            out.append((*(-sign * s1 * n), E + s1 * (half + sign * vc)))
            out.append((*(-sign * s2 * n), E + s1 * db + s2 * (half + sign * vc - db)))
        return out
    if shape_ in ('hip', 'pyramid', 'mansard'):
        from shapely.geometry import Polygon
        from shapely.geometry.polygon import orient
        walls = walls_of(orient(Polygon(fit['hull']), 1))
        out = []
        for n, c in walls:
            out.append((*(s1 * n), E - s1 * c))
            if shape_ == 'mansard':
                s2 = math.tan(math.radians(fit.get('pitch2_deg') or 0.))
                db = float(fit['break_m'])
                out.append((*(s2 * n), E + s1 * db - s2 * (c + db)))
        if fit.get('cap_m') is not None:
            out.append((0., 0., float(fit['cap_m'])))
        return out
    return None


def planes_z(planes, x, y):
    x = np.asarray(x, float); y = np.asarray(y, float)
    return np.min([a * x + b * y + c for a, b, c in planes], axis=0)


def surface_z(surface):
    """Bilinear height function (x, y arrays -> z) over a complex roof's measured grid."""
    from scipy import ndimage
    ox, oy = surface['origin_enu_m']
    step = float(surface['step_m'])
    z = np.array([[np.nan if v is None else v / 100. for v in row] for row in surface['z_cm']], float)
    z = _fill(z)

    def f(x, y):
        x = np.asarray(x, float); y = np.asarray(y, float)
        shape_ = np.broadcast(x, y).shape
        xx = np.broadcast_to(x, shape_).ravel(); yy = np.broadcast_to(y, shape_).ravel()
        out = ndimage.map_coordinates(z, [(yy - oy) / step - .5, (xx - ox) / step - .5], order=1, mode='nearest')
        return out.reshape(shape_) if shape_ else float(out[0])
    return f

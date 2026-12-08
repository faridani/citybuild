"""Flat-shaded triangle meshes for interiors, collected per material in local ENU metres and written with the regional
glTF writer (glTF X east, Y up, Z south, relative to an origin; gzip)."""
import collections
import math
import sys
from pathlib import Path

import numpy as np
import shapely
from shapely.geometry import Polygon, MultiPolygon, GeometryCollection
from shapely.geometry.polygon import orient

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'regional'))
import glb  # noqa: E402


def polygons(g):
    if g is None or g.is_empty:
        return []
    if isinstance(g, Polygon):
        return [g]
    if isinstance(g, (MultiPolygon, GeometryCollection)):
        return [p for q in g.geoms for p in polygons(q)]
    return []


class Mesh:
    def __init__(self):
        self.parts = collections.defaultdict(lambda: ([], [], []))
        self.count = collections.defaultdict(int)

    def tris(self, mat, pts, normal=None):
        """Triangles (K x 3 x 3); each gets its face normal unless one is given."""
        pts = np.asarray(pts, float).reshape(-1, 3, 3)
        if not len(pts):
            return
        v, n, t = self.parts[mat]
        base = self.count[mat]
        face = np.cross(pts[:, 1] - pts[:, 0], pts[:, 2] - pts[:, 0])
        if normal is not None:
            want = np.broadcast_to(np.asarray(normal, float), face.shape)
            flip = (face * want).sum(axis=1) < 0
            pts[flip] = pts[flip][:, [0, 2, 1]]
            face = np.where(flip[:, None], -face, face)
        length = np.linalg.norm(face, axis=1)
        keep = length > 1e-10
        pts, face, length = pts[keep], face[keep], length[keep]
        nn = face / length[:, None]
        v.append(pts.reshape(-1, 3)); n.append(np.repeat(nn, 3, axis=0))
        t.append(base + np.arange(len(pts) * 3).reshape(-1, 3))
        self.count[mat] += len(pts) * 3

    def quad(self, mat, a, b, c, d, normal=None):
        self.tris(mat, [[a, b, c], [a, c, d]], normal)

    def horizontal(self, mat, g, z, up=True):
        """A horizontal polygon (holes allowed) at height z, facing up or down."""
        for p in polygons(g):
            tri = shapely.constrained_delaunay_triangles(p)
            ts = [np.asarray(q.exterior.coords)[:3] for q in tri.geoms if q.area > 1e-8]
            if ts:
                ts = np.asarray(ts)
                self.tris(mat, np.concatenate([ts, np.full((len(ts), 3, 1), z)], axis=2), (0, 0, 1 if up else -1))

    def sides(self, mat, g, z0, z1, outward=True):
        """Vertical faces along every ring of a polygon from z0 to z1; normals away from the polygon's inside (outward)
        or into it."""
        if z1 - z0 < 1e-6:
            return
        for p in polygons(g):
            p = orient(p, 1)
            for ring in [p.exterior] + list(p.interiors):
                c = np.asarray(ring.coords)
                for (x0, y0), (x1, y1) in zip(c[:-1, :2], c[1:, :2]):
                    d = np.array([x1 - x0, y1 - y0])
                    if np.hypot(*d) < 1e-6:
                        continue
                    nrm = np.array([d[1], -d[0], 0.]) * (1 if outward else -1)
                    self.quad(mat, (x0, y0, z0), (x1, y1, z0), (x1, y1, z1), (x0, y0, z1), nrm)

    def prism(self, mat, g, z0, z1, top=True, bottom=True, side_mat=None):
        if top:
            self.horizontal(mat, g, z1, True)
        if bottom:
            self.horizontal(mat, g, z0, False)
        self.sides(side_mat or mat, g, z0, z1)

    def box(self, mat, a, b, width, z0, z1, side_mat=None):
        """A box along the segment a-b (plan), width across, from z0 to z1."""
        a, b = np.asarray(a, float)[:2], np.asarray(b, float)[:2]
        d = b - a
        L = np.hypot(*d)
        if L < 1e-6:
            return
        u = d / L
        w = np.array([-u[1], u[0]]) * width / 2
        self.prism(mat, Polygon([a - w, b - w, b + w, a + w]), z0, z1, side_mat=side_mat)

    def triangles(self):
        return sum(len(np.concatenate(t)) if t else 0 for v, n, t in self.parts.values())

    def write(self, path, palette, origin):
        parts = {m: (np.concatenate(v), np.concatenate(n), np.concatenate(t)) for m, (v, n, t) in self.parts.items() if v}
        return glb.write(path, parts, palette, origin) if parts else 0


def strip(line, width):
    """The plan polygon of a band of this width along a line."""
    return line.buffer(width / 2, cap_style='flat', join_style='mitre')


def unit(a, b):
    d = np.asarray(b, float)[:2] - np.asarray(a, float)[:2]
    n = math.hypot(*d)
    return d / n if n else d

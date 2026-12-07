"""Generic mesh-building primitives (quads, prisms, boxes, beams, ribbons) shared by the landmark exporter.

m2_common.Model subclasses Builder and supplies faces(), world() and write(); every primitive here is expressed
through self.faces(), so it works in whatever local frame the model uses."""
import numpy as np
from shapely.geometry import Polygon
from shapely.geometry.polygon import orient
from mesh import PALETTE, tris  # noqa: F401  (re-exported for m2_geometry)
from prepare import sha  # noqa: F401
from common import WS

OUT = WS / 'openbuild'


class Builder:
    def faces(self, vertices, faces, mat='stone'):
        raise NotImplementedError('a Builder subclass supplies faces()')

    def quad(self, p, mat='stone'):
        self.faces(p, [[0, 1, 2], [0, 2, 3]], mat)

    def prism(self, points, z0, z1, mat='stone', bevel=0):
        poly = Polygon(points)
        if not poly.is_valid:
            poly = poly.buffer(0)
        poly = orient(poly, 1)
        pts = np.asarray(poly.exterior.coords)[:-1]
        if bevel and poly.area > 2:
            # Mitered bevel rings; stop if the source outline cannot offset safely.
            inset = poly.buffer(-bevel, join_style=2)
            if inset.geom_type == 'Polygon' and len(inset.exterior.coords) == len(pts) + 1:
                ip = np.asarray(orient(inset, 1).exterior.coords)[:-1]
                # Offset rings can start at a different vertex; match the nearest one.
                ip = np.roll(ip, -int(np.argmin(np.linalg.norm(ip - pts[0], axis=1))), axis=0)
                rings = [(ip, z0), (pts, z0 + bevel), (pts, z1 - bevel), (ip, z1)]
                for (a, za), (b, zb) in zip(rings, rings[1:]):
                    for k in range(len(a)):
                        j = (k + 1) % len(a)
                        self.quad([(*a[k], za), (*a[j], za), (*b[j], zb), (*b[k], zb)], mat)
                for t in tris(inset):
                    self.faces([(*q, z1) for q in t], [[0, 1, 2]], mat)
                    self.faces([(*q, z0) for q in t], [[2, 1, 0]], mat)
                return
        for a, b in zip(pts, np.roll(pts, -1, axis=0)):
            self.quad([(*a, z0), (*b, z0), (*b, z1), (*a, z1)], mat)
        for t in tris(poly):
            self.faces([(*q, z1) for q in t], [[0, 1, 2]], mat)
            self.faces([(*q, z0) for q in t], [[2, 1, 0]], mat)

    def box(self, c, size, mat='stone', bevel=0):
        x, y, z = c
        a, b, d = np.array(size) / 2
        self.prism([(x - a, y - b), (x + a, y - b), (x + a, y + b), (x - a, y + b)], z - d, z + d, mat, bevel)

    def beam(self, a, b, width, depth=None, mat='stone'):
        a = np.array(a, float); b = np.array(b, float); d = b - a; d /= np.linalg.norm(d)
        u = np.cross(d, [0, 0, 1] if abs(d[2]) < .9 else [0, 1, 0]); u /= np.linalg.norm(u)
        v = np.cross(d, u); u *= width / 2; v *= (depth or width) / 2
        p = [a - u - v, a + u - v, a + u + v, a - u + v, b - u - v, b + u - v, b + u + v, b - u + v]
        self.faces(p, [[0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7], [0, 1, 5], [0, 5, 4], [1, 2, 6], [1, 6, 5],
                       [2, 3, 7], [2, 7, 6], [3, 0, 4], [3, 4, 7]], mat)

    def tube(self, points, r, mat='stone', sides=8):
        p = np.asarray(points, float); d = np.gradient(p, axis=0); d /= np.linalg.norm(d, axis=1)[:, None]
        u = np.cross(d, np.tile([1, 0, 0], (len(p), 1))); u /= np.linalg.norm(u, axis=1)[:, None]
        v = np.cross(d, u); ang = np.arange(sides) * 2 * np.pi / sides
        vv = (p[:, None, :] + r * (u[:, None, :] * np.cos(ang)[None, :, None] + v[:, None, :] * np.sin(ang)[None, :, None])).reshape(-1, 3)
        f = []
        for j in range(len(p) - 1):
            for k in range(sides):
                a = j * sides + k; b = j * sides + (k + 1) % sides; c = b + sides; dd = a + sides
                f.extend([(a, b, c), (a, c, dd)])
        for k in range(1, sides - 1):
            f.extend([(0, k + 1, k), ((len(p) - 1) * sides, (len(p) - 1) * sides + k, (len(p) - 1) * sides + k + 1)])
        self.faces(vv, f, mat)

    def ribbon(self, ys, left, right, z, mat, thickness=0):
        for a, b in zip(ys, ys[1:]):
            p = [(left(a), a, z(a)), (right(a), a, z(a)), (right(b), b, z(b)), (left(b), b, z(b))]
            self.quad(p, mat)
            if thickness:
                low = [(x, y, zz - thickness) for x, y, zz in p]
                self.quad(low[::-1], mat)
                for k in range(4):
                    j = (k + 1) % 4
                    self.quad([low[k], low[j], p[j], p[k]], mat)

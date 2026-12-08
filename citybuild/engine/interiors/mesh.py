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

    def smooth(self, mat, pts, normals):
        """Triangles (K x 3 x 3) with their own vertex normals (K x 3 x 3): round things shade round."""
        pts = np.asarray(pts, float).reshape(-1, 3, 3)
        nrm = np.asarray(normals, float).reshape(-1, 3, 3)
        if not len(pts):
            return
        nrm = nrm / np.maximum(np.linalg.norm(nrm, axis=2, keepdims=True), 1e-12)
        v, n, t = self.parts[mat]
        base = self.count[mat]
        v.append(pts.reshape(-1, 3)); n.append(nrm.reshape(-1, 3))
        t.append(base + np.arange(len(pts) * 3).reshape(-1, 3))
        self.count[mat] += len(pts) * 3

    def hexa(self, mat, c):
        """A convex solid with six four-cornered faces: c[0:4] a lower ring, c[4:8] the ring above it, corner over corner."""
        c = [np.asarray(p, float) for p in c]
        centre = sum(c) / 8
        for f in ((0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)):
            a, b, cc, d = (c[i] for i in f)
            self.quad(mat, a, b, cc, d, (a + b + cc + d) / 4 - centre)

    def sweep(self, mat, path, profile, round_=False, caps=True):
        """A closed profile [(across, up), ...] swept along a 3D polyline. 'across' is horizontal, to the right of the
        way along; 'up' is square to both. round_ gives smooth normals (handrails, wires)."""
        P = np.asarray(path, float)
        if len(P) < 2:
            return
        prof = np.asarray(profile, float)
        if np.sum(prof[:, 0] * np.roll(prof[:, 1], -1) - np.roll(prof[:, 0], -1) * prof[:, 1]) < 0:
            prof = prof[::-1]                                       # counter-clockwise
        seg = np.diff(P, axis=0)
        seg /= np.maximum(np.linalg.norm(seg, axis=1)[:, None], 1e-12)
        tang = np.vstack([seg[:1], seg[:-1] + seg[1:], seg[-1:]])
        tang /= np.maximum(np.linalg.norm(tang, axis=1)[:, None], 1e-12)
        rings, side_prev = [], np.array([1., 0., 0.])
        for p, t in zip(P, tang):
            s = np.cross(t, [0., 0., 1.])
            s = s / np.linalg.norm(s) if np.linalg.norm(s) > 1e-6 else side_prev
            side_prev = s
            u = np.cross(s, t)
            rings.append((p + np.outer(prof[:, 0], s) + np.outer(prof[:, 1], u), s, u))
        k = len(prof)
        centre = prof.mean(axis=0)
        for (r0, s0, u0), (r1, s1, u1) in zip(rings[:-1], rings[1:]):
            for i in range(k):
                j = (i + 1) % k
                if round_:
                    d0, d1 = prof[i] - centre, prof[j] - centre
                    a0, b0 = s0 * d0[0] + u0 * d0[1], s1 * d0[0] + u1 * d0[1]
                    a1, b1 = s0 * d1[0] + u0 * d1[1], s1 * d1[0] + u1 * d1[1]
                    self.smooth(mat, [[r0[i], r1[i], r1[j]], [r0[i], r1[j], r0[j]]], [[a0, b0, b1], [a0, b1, a1]])
                else:
                    e = prof[j] - prof[i]
                    self.quad(mat, r0[i], r1[i], r1[j], r0[j], s0 * e[1] - u0 * e[0])
        if caps:
            tri = shapely.constrained_delaunay_triangles(Polygon(prof))
            for g in tri.geoms:
                q = np.asarray(g.exterior.coords)[:3]
                for (r, s, u), t, sign, p0 in ((rings[0], tang[0], -1, P[0]), (rings[-1], tang[-1], 1, P[-1])):
                    self.tris(mat, [[p0 + s * a + u * b for a, b in q]], t * sign)

    def cylinder(self, mat, c, r, z0, z1, n=16, top=True, bottom=False):
        """An upright cylinder, smooth-shaded."""
        a = np.linspace(0, 2 * math.pi, n + 1)
        x, y = c[0] + r * np.cos(a), c[1] + r * np.sin(a)
        nr = np.column_stack([np.cos(a), np.sin(a), np.zeros(n + 1)])
        for i in range(n):
            p = [(x[i], y[i], z0), (x[i + 1], y[i + 1], z0), (x[i + 1], y[i + 1], z1), (x[i], y[i], z1)]
            self.smooth(mat, [[p[0], p[1], p[2]], [p[0], p[2], p[3]]], [[nr[i], nr[i + 1], nr[i + 1]], [nr[i], nr[i + 1], nr[i]]])
        ring = Polygon(np.column_stack([x[:-1], y[:-1]]))
        if top:
            self.horizontal(mat, ring, z1, True)
        if bottom:
            self.horizontal(mat, ring, z0, False)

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
        return glb.write(path, parts, palette, origin, uv0={m: box_uv(v, t) for m, (v, n, t) in parts.items()}) if parts else 0


def box_uv(v, t):
    """TEXCOORD_0 in metres by box projection: each triangle onto the plane its face looks along most (walls: along the
    wall and down; floors and ceilings: east and south), so a game's materials tile by size. Mesh never shares a
    vertex between triangles, so every triangle keeps its own projection."""
    a, b, c = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
    axis = np.abs(np.cross(b - a, c - a)).argmax(axis=1)
    uv = np.zeros((len(v), 2))
    for k, (i, j) in enumerate(((1, 2), (0, 2), (0, 1))):
        sel = t[axis == k].ravel()
        uv[sel, 0] = v[sel, i]
        uv[sel, 1] = -v[sel, j]
    return uv


def strip(line, width):
    """The plan polygon of a band of this width along a line."""
    return line.buffer(width / 2, cap_style='flat', join_style='mitre')


def unit(a, b):
    d = np.asarray(b, float)[:2] - np.asarray(a, float)[:2]
    n = math.hypot(*d)
    return d / n if n else d

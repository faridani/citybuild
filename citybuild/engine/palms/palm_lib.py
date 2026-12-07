"""Geometry library for the procedural palms (Blender 4.5, metres, Z up).

Everything is generated as triangles with explicit per-vertex data:
  position, custom normal, UV, wind colour (R sway, G phase, B flex, A 1).
See build_palms.py for the individual trees and the README block in
palms/manifest.json for the data contract.
"""
import math
import pathlib

import bpy
import numpy as np

import os
ROOT = pathlib.Path(os.environ.get('CITYBUILD_WORKSPACE') or '.').resolve()
def _palms():
    import json
    cfg = ROOT / 'citybuild.json'
    target = json.loads(cfg.read_text(encoding='utf-8')).get('paths', {}).get('palms') if cfg.exists() else None
    return pathlib.Path(os.path.expanduser(target)) if target else ROOT / 'palms'


OUT = _palms()
WORK = OUT / '_work'
GOLDEN = math.radians(137.50776)

MAT_TRUNK, MAT_FROND, MAT_DRY, MAT_FRUIT = 0, 1, 2, 3
MAT_NAMES = ['Palm_Trunk', 'Palm_Frond', 'Palm_FrondDry', 'Palm_Fruit']


# ----------------------------------------------------------------------------
# small numeric helpers
# ----------------------------------------------------------------------------
def unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-12)


def sstep(a, b, x):
    t = np.clip((np.asarray(x, np.float64) - a) / (b - a + 1e-12), 0.0, 1.0)
    return t * t * (3 - 2 * t)


def table(x, pts):
    pts = np.asarray(pts, np.float64)
    return np.interp(x, pts[:, 0], pts[:, 1])


def sample_wrap(img, u, v):
    """Bilinear lookup of a tileable image; img[row = v, col = u]."""
    h, w = img.shape
    x = (u % 1.0) * w - 0.5
    y = (v % 1.0) * h - 0.5
    x0 = np.floor(x).astype(np.int64)
    y0 = np.floor(y).astype(np.int64)
    fx = x - x0
    fy = y - y0
    x1 = (x0 + 1) % w
    y1 = (y0 + 1) % h
    x0 %= w
    y0 %= h
    return ((img[y0, x0] * (1 - fx) + img[y0, x1] * fx) * (1 - fy) +
            (img[y1, x0] * (1 - fx) + img[y1, x1] * fx) * fy)


def blur_wrap(img, sx, sy):
    fy = np.fft.fftfreq(img.shape[0])[:, None]
    fx = np.fft.rfftfreq(img.shape[1])[None, :]
    f = np.fft.rfft2(img.astype(np.float64))
    f *= np.exp(-2 * np.pi ** 2 * ((fx * sx) ** 2 + (fy * sy) ** 2))
    return np.fft.irfft2(f, s=img.shape)


def tri_normals(verts, tris):
    a, b, c = verts[tris[:, 0]], verts[tris[:, 1]], verts[tris[:, 2]]
    return np.cross(b - a, c - a)


def smooth_normals(verts, tris):
    fn = tri_normals(verts, tris)
    out = np.zeros_like(verts, dtype=np.float64)
    for k in range(3):
        for axis in range(3):
            out[:, axis] += np.bincount(tris[:, k], weights=fn[:, axis], minlength=len(verts))
    return unit(out)


def grid_tris(rows, cols):
    """Two triangles per cell of a rows x cols vertex grid (row-major)."""
    r = np.arange(rows - 1)[:, None]
    c = np.arange(cols - 1)[None, :]
    a = (r * cols + c).ravel()
    b = a + 1
    d = a + cols
    e = d + 1
    return np.concatenate([np.stack([a, b, e], 1), np.stack([a, e, d], 1)])


# ----------------------------------------------------------------------------
# mesh accumulation
# ----------------------------------------------------------------------------
class MeshBuilder:
    def __init__(self):
        self.v, self.n, self.uv, self.col, self.tri, self.mat = [], [], [], [], [], []
        self.count = 0
        self.stats = {}

    def add(self, verts, normals, uvs, cols, tris, mat, tag='misc', orient=True):
        verts = np.asarray(verts, np.float64).reshape(-1, 3)
        normals = unit(np.asarray(normals, np.float64).reshape(-1, 3))
        uvs = np.asarray(uvs, np.float64).reshape(-1, 2)
        cols = np.asarray(cols, np.float64).reshape(-1, 4)
        tris = np.asarray(tris, np.int64).reshape(-1, 3)
        assert len(verts) == len(normals) == len(uvs) == len(cols), (len(verts), len(normals), len(uvs), len(cols))
        assert tris.max() < len(verts)
        fn = tri_normals(verts, tris)
        area = np.linalg.norm(fn, axis=1)
        keep = area > 1e-11                      # drop degenerate slivers
        tris, fn = tris[keep], fn[keep]
        if orient:                               # winding always agrees with the authored normals
            want = normals[tris].sum(1)
            flip = np.einsum('ij,ij->i', fn, want) < 0
            tris[flip] = tris[flip][:, ::-1]
        self.v.append(verts)
        self.n.append(normals)
        self.uv.append(uvs)
        self.col.append(cols)
        self.tri.append(tris + self.count)
        self.mat.append(np.full(len(tris), mat, np.int32))
        self.count += len(verts)
        self.stats[tag] = self.stats.get(tag, 0) + len(tris)

    def arrays(self):
        return (np.concatenate(self.v), np.concatenate(self.n), np.concatenate(self.uv),
                np.concatenate(self.col), np.concatenate(self.tri), np.concatenate(self.mat))

    def transform(self, rot, origin):
        """Rotate/translate everything accumulated so far (rot: 3x3 columns = new axes)."""
        self.v = [v @ rot.T + origin for v in self.v]
        self.n = [n @ rot.T for n in self.n]

    def extend(self, other):
        shift = self.count                       # other's indices are relative to its own start
        self.v += other.v
        self.n += other.n
        self.uv += other.uv
        self.col += other.col
        self.tri += [t + shift for t in other.tri]
        self.mat += other.mat
        self.count += other.count
        for key, val in other.stats.items():
            self.stats[key] = self.stats.get(key, 0) + val

    def to_object(self, name, materials):
        v, n, uv, col, tri, mat = self.arrays()
        used = sorted(set(mat.tolist()))
        remap = {m: i for i, m in enumerate(used)}
        mat = np.array([remap[m] for m in mat.tolist()], np.int32)
        order = np.argsort(mat, kind='stable')          # one contiguous run per slot
        tri, mat = tri[order], mat[order]
        me = bpy.data.meshes.new(name)
        nt = len(tri)
        me.vertices.add(len(v))
        me.vertices.foreach_set('co', v.astype(np.float32).ravel())
        me.loops.add(nt * 3)
        me.loops.foreach_set('vertex_index', tri.astype(np.int32).ravel())
        me.polygons.add(nt)
        me.polygons.foreach_set('loop_start', np.arange(0, nt * 3, 3, dtype=np.int32))
        me.polygons.foreach_set('material_index', mat)
        me.polygons.foreach_set('use_smooth', np.ones(nt, bool))
        for m in used:
            me.materials.append(materials[MAT_NAMES[m]])
        me.update(calc_edges=True)
        if me.validate(verbose=False):
            print('WARNING mesh.validate() changed', name, flush=True)
        loops = tri.ravel()
        uvl = me.uv_layers.new(name='UVMap')
        uvl.data.foreach_set('uv', uv[loops].astype(np.float32).ravel())
        ca = me.color_attributes.new('Col', 'FLOAT_COLOR', 'CORNER')
        ca.data.foreach_set('color', col[loops].astype(np.float32).ravel())
        me.color_attributes.active_color = ca
        me.color_attributes.render_color_index = 0
        me.normals_split_custom_set_from_vertices(n.astype(np.float32))
        me.update()
        stored = np.zeros(nt * 9, np.float32)
        me.corner_normals.foreach_get('vector', stored)
        dots = np.clip(np.einsum('ij,ij->i', stored.reshape(-1, 3), n[loops]), -1, 1)
        err = np.degrees(np.arccos(dots))
        self.normal_error_deg = (float(err.mean()), float(np.percentile(err, 99.9)), float(err.max()))
        ob = bpy.data.objects.new(name, me)
        bpy.context.scene.collection.objects.link(ob)
        return ob


# ----------------------------------------------------------------------------
# trunk
# ----------------------------------------------------------------------------
class Trunk:
    """Centre line, radius profile and sway weight of one trunk."""

    def __init__(self, P, rng):
        self.P = P
        self.H = P['apex_z']
        a = P.get('lean_azimuth', rng.uniform(0, math.tau))
        self.lean = np.array([math.cos(a), math.sin(a)]) * P['lean']
        a2 = a + P.get('bow_turn', rng.uniform(1.6, 2.6))
        self.bow = np.array([math.cos(a2), math.sin(a2)]) * P['bow']
        self.sway0 = 2.0
        self.sway1 = P['crown_base_z']
        self.ph = rng.uniform(0, math.tau, 6)

    def centre(self, z):
        z = np.atleast_1d(np.asarray(z, np.float64))
        t = np.clip(z / self.H, 0.0, 1.0)
        f1 = t ** 1.75
        f2 = np.sin(np.pi * t) ** 2 * (1 - 0.35 * t)
        xy = self.lean[None] * f1[:, None] + self.bow[None] * f2[:, None]
        return np.concatenate([xy, z[:, None]], 1)

    def frame(self, z):
        z = np.atleast_1d(np.asarray(z, np.float64))
        t = unit(self.centre(z + 0.02) - self.centre(z - 0.02))
        e1 = unit(np.array([1.0, 0, 0])[None] - t * t[:, :1])
        e2 = np.cross(t, e1)
        return t, e1, e2

    def sway(self, z):
        return np.clip((np.asarray(z, np.float64) - self.sway0) / (self.sway1 - self.sway0), 0.0, 1.0)

    def top_matrix(self):
        t, e1, e2 = self.frame(np.array([self.H - 0.3]))
        return np.stack([e1[0], e2[0], t[0]], 1), self.centre(np.array([self.H]))[0]


def build_trunk(mb, trunk, radius_fn, n_around, dz, tex, hmap=None, relief=0.0, relief_mask=None,
                lump_fn=None):
    """Displaced tube with cylindrical UVs.  Shading normals come from the smooth
    undisplaced surface so the tiling normal map supplies the fine relief."""
    P = trunk.P
    H = trunk.H
    z = np.concatenate([[-0.42], np.arange(-0.40, H - 0.02, dz), [H - 0.02]])
    z = np.unique(np.round(z, 5))
    nr = len(z)
    th = np.linspace(0, math.tau, n_around + 1)
    c = trunk.centre(z)
    t, e1, e2 = trunk.frame(z)
    r = radius_fn(z)
    ring = (np.cos(th)[None, :, None] * e1[:, None, :] + np.sin(th)[None, :, None] * e2[:, None, :])
    rr = np.repeat(r[:, None], n_around + 1, 1)
    if lump_fn is not None:                      # low-frequency shape (roots, bulges): part of the base surface
        rr = rr + lump_fn(th[None, :], z[:, None])
        rr[:, -1] = rr[:, 0]
    base = c[:, None, :] + ring * rr[:, :, None]
    # smooth-surface normals
    d_th = np.roll(base[:, :-1], -1, 1) - np.roll(base[:, :-1], 1, 1)
    d_th = np.concatenate([d_th, d_th[:, :1]], 1)
    d_z = np.gradient(base, axis=0)
    nrm = unit(np.cross(d_th, d_z))
    nrm *= np.sign(np.einsum('ijk,ijk->ij', nrm, ring))[:, :, None]
    # texture coordinates
    circ = math.tau * P['radius']
    u = np.repeat((th / math.tau)[None, :], nr, 0)
    v = np.repeat((z / (circ * tex['aspect']))[:, None], n_around + 1, 1)
    pos = base
    if hmap is not None and relief > 0:
        h = sample_wrap(hmap, u, v)
        h[:, -1] = h[:, 0]
        mask = np.ones(nr) if relief_mask is None else relief_mask(z)
        pos = base + nrm * ((h - 0.42) * relief * mask[:, None])[:, :, None]
    cols = np.zeros((nr, n_around + 1, 4))
    cols[..., 0] = trunk.sway(pos[..., 2])
    cols[..., 3] = 1.0
    tris = grid_tris(nr, n_around + 1)
    mb.add(pos.reshape(-1, 3), nrm.reshape(-1, 3), np.stack([u, v], -1).reshape(-1, 2),
           cols.reshape(-1, 4), tris, MAT_TRUNK, 'trunk')
    # caps: underground disc and the apex of the bud
    for row, sign in ((0, -1.0), (nr - 1, 1.0)):
        cen = c[row] + t[row] * (0.0 if sign < 0 else 0.02)
        vv = np.concatenate([pos[row, :-1], cen[None]])
        nn = np.repeat((t[row] * sign)[None], n_around + 1, 0)
        uu = np.concatenate([np.stack([u[row, :-1], v[row, :-1]], 1), [[0.5, v[row, 0]]]])
        cc = np.zeros((n_around + 1, 4))
        cc[:, 0] = trunk.sway(vv[:, 2])
        cc[:, 3] = 1
        k = np.arange(n_around)
        tt = np.stack([k, (k + 1) % n_around, np.full(n_around, n_around)], 1)
        mb.add(vv, nn, uu, cc, tt, MAT_TRUNK, 'trunk')


# ----------------------------------------------------------------------------
# generic curved stem (rachis, petiole, fruit stalk)
# ----------------------------------------------------------------------------
def stem_frames(base, theta, phi0, length, droop, droop_pow, yaw_end, roll_end, steps, rng=None,
                wiggle=0.0, min_phi=-84.0):
    """Gravity-drooping stem.  Returns s, P, T, N, B with (T, N, B) right handed,
    N the upper (adaxial) side."""
    s = np.linspace(0.0, 1.0, steps + 1)
    phi = phi0 - droop * s ** droop_pow
    if wiggle and rng is not None:
        phi = phi + wiggle * np.sin(s * rng.uniform(5, 9) + rng.uniform(0, 6.28)) * s
    phi = np.maximum(phi, math.radians(min_phi))
    az = theta + yaw_end * s ** 1.5
    T = np.stack([np.cos(phi) * np.cos(az), np.cos(phi) * np.sin(az), np.sin(phi)], 1)
    seg = (T[:-1] + T[1:]) * 0.5 * (length / steps)
    Pp = np.asarray(base, np.float64)[None] + np.concatenate([np.zeros((1, 3)), np.cumsum(seg, 0)])
    Nb = np.stack([-np.sin(phi) * np.cos(az), -np.sin(phi) * np.sin(az), np.cos(phi)], 1)
    Bb = np.cross(T, Nb)
    roll = roll_end * s ** 1.4
    N = Nb * np.cos(roll)[:, None] + Bb * np.sin(roll)[:, None]
    B = np.cross(T, N)
    return s, Pp, T, N, B


def lerp_frames(s_fine, arrays, s):
    """Linear lookup of per-sample arrays at arbitrary s."""
    x = np.clip(s, 0, 1) * (len(s_fine) - 1)
    i0 = np.minimum(np.floor(x).astype(np.int64), len(s_fine) - 2)
    f = (x - i0)[:, None]
    return [a[i0] * (1 - f) + a[i0 + 1] * f for a in arrays]


def add_tube(mb, Pp, N, B, hw, ht, sides, cols, mat, tag, v_coord=0.0, tip=True, top_flat=0.0):
    """Elliptical tube along a frame; `cols` is one RGBA row per ring."""
    rings = len(Pp)
    psi = np.linspace(0, math.tau, sides + 1)
    cs, sn = np.cos(psi), np.sin(psi)
    sn_shape = np.where(sn > 0, sn * (1 - top_flat), sn)      # flatter upper face
    pos = (Pp[:, None, :] + B[:, None, :] * (hw[:, None] * cs[None, :])[:, :, None] +
           N[:, None, :] * (ht[:, None] * sn_shape[None, :])[:, :, None])
    nrm = unit(B[:, None, :] * (cs[None, :] * ht[:, None])[:, :, None] +
               N[:, None, :] * (sn[None, :] * hw[:, None])[:, :, None])
    uv = np.zeros((rings, sides + 1, 2))
    uv[..., 0] = (psi / math.tau)[None, :]
    uv[..., 1] = v_coord if np.isscalar(v_coord) else np.asarray(v_coord)[:, None]
    cc = np.repeat(np.asarray(cols, np.float64)[:, None, :], sides + 1, 1)
    tris = grid_tris(rings, sides + 1)
    mb.add(pos.reshape(-1, 3), nrm.reshape(-1, 3), uv.reshape(-1, 2), cc.reshape(-1, 4), tris, mat, tag)
    if tip:
        d = unit(Pp[-1] - Pp[-2])
        apex = Pp[-1] + d * max(hw[-1], ht[-1]) * 1.5
        vv = np.concatenate([pos[-1, :-1], apex[None]])
        nn = np.concatenate([nrm[-1, :-1], d[None]])
        uu = np.concatenate([uv[-1, :-1], [[0.5, uv[-1, 0, 1]]]])
        c2 = np.repeat(np.asarray(cols[-1], np.float64)[None], sides + 1, 0)
        k = np.arange(sides)
        mb.add(vv, nn, uu, c2, np.stack([k, (k + 1) % sides, np.full(sides, sides)], 1), mat, tag)


# ----------------------------------------------------------------------------
# pinnate frond (Phoenix canariensis)
# ----------------------------------------------------------------------------
LEN_PROFILE = [(0.00, 0.10), (0.06, 0.12), (0.12, 0.24), (0.19, 0.60), (0.30, 0.93), (0.44, 1.00),
               (0.64, 0.92), (0.84, 0.70), (0.96, 0.50), (1.00, 0.42)]
SWEEP_PROFILE = [(0.00, 84), (0.12, 76), (0.25, 66), (0.50, 56), (0.80, 44), (0.95, 30), (1.00, 20)]


def pinnate_frond(mb, rng, base, theta, phi0, L, droop, droop_pow, yaw_end, roll_end, age, sway,
                  phase, mat, n_side, leaflet_len, leaflet_w=0.044, dry=False, spear=False,
                  rachis_w=0.042, tag='frond'):
    steps = 60
    s_f, P_f, T_f, N_f, B_f = stem_frames(base, theta, phi0, L, droop, droop_pow, yaw_end, roll_end,
                                          steps, rng, wiggle=math.radians(2.5))
    # ---- rachis -------------------------------------------------------------
    idx = np.arange(0, steps + 1, 3)
    sr = s_f[idx]
    hw = rachis_w * (0.16 + 0.84 * (1 - sr) ** 0.75)
    hw *= 1 + 1.3 * np.clip(1 - sr / 0.07, 0, 1)             # broad clasping base
    ht = hw * 0.62
    cols = np.stack([np.full_like(sr, sway), np.full_like(sr, phase), sr, np.ones_like(sr)], 1)
    add_tube(mb, P_f[idx], N_f[idx], B_f[idx], hw, ht, 6, cols, mat, tag + '_rachis', top_flat=0.35)

    # ---- leaflets -----------------------------------------------------------
    for side in (1.0, -1.0):
        n = n_side
        jit = rng.uniform(-0.38, 0.38, n)
        grp = 0.55 * np.sin(np.arange(n) * rng.uniform(0.55, 0.95) + rng.uniform(0, 6.28))
        s0, s1 = 0.055, 0.992
        s = s0 + (s1 - s0) * (np.arange(n) + 0.5 + jit + grp) / n
        s = np.clip(np.sort(s), s0, s1)
        Pc, T, N, B = lerp_frames(s_f, [P_f, T_f, N_f, B_f], s)
        T, N, B = unit(T), unit(N), unit(B)
        hw_s = rachis_w * (0.16 + 0.84 * (1 - s) ** 0.75)
        prof = table(s, LEN_PROFILE)
        length = leaflet_len * prof * rng.uniform(0.84, 1.12, n)
        length = np.where(rng.random(n) < 0.03, length * rng.uniform(0.35, 0.7, n), length)   # broken tips
        spine = s < 0.17
        alpha = np.radians(table(s, SWEEP_PROFILE) + rng.normal(0, 4.5, n))
        beta = np.radians(np.where(s < 0.28, rng.normal(30, 16, n), rng.normal(27, 7, n)))
        beta = beta * (1 - 0.45 * sstep(0.75, 1.0, s)) + np.radians(4.0) * np.where(np.arange(n) % 2, 1, -1)
        droop_l = (0.10 + 0.34 * age) * rng.uniform(0.45, 1.5, n) * np.where(spine, 0.15, 1.0)
        halfw = 0.5 * leaflet_w * np.sqrt(np.clip(prof, 0.05, 1)) * rng.uniform(0.85, 1.12, n)
        halfw = np.where(spine, halfw * 0.55, halfw)
        fold0 = np.radians(rng.uniform(24, 38, n))
        curl = rng.normal(0, 0.05, n)
        if spear:
            alpha = alpha * 0.16
            beta = np.radians(rng.normal(55, 10, n))
            droop_l *= 0.0
            fold0 = np.radians(rng.uniform(50, 62, n))
        if dry:
            droop_l = droop_l * 1.9 + 0.25
            halfw *= 0.72
            fold0 = np.radians(rng.uniform(40, 62, n))
            curl = rng.normal(0, 0.22, n)
            length *= rng.uniform(0.75, 1.0, n)
        sb = side * B
        w = np.cos(beta)[:, None] * sb + np.sin(beta)[:, None] * N
        up0 = -np.sin(beta)[:, None] * sb + np.cos(beta)[:, None] * N
        d0 = np.cos(alpha)[:, None] * T + np.sin(alpha)[:, None] * w
        root = Pc + sb * (hw_s * 0.55)[:, None] + N * (hw_s * 0.25)[:, None]
        root = root - d0 * (hw_s * 0.6)[:, None]             # start inside the rachis

        taus = np.array([0.0, 0.34, 0.70, 1.0])
        wfrac = np.array([0.55, 1.0, 0.72])
        ffrac = np.array([1.0, 0.75, 0.50])
        g = np.array([0.0, 0.0, -1.0])
        side_dir = unit(np.cross(d0, up0))
        sect_c, sect_d, sect_up = [], [], []
        c = root.copy()
        prev_tau = 0.0
        d_prev = d0
        for tau in taus:
            d = unit(d0 + g[None] * (droop_l * tau ** 1.3)[:, None] + side_dir * (curl * tau)[:, None])
            c = c + (d_prev + d) * 0.5 * (length * (tau - prev_tau))[:, None]
            up = unit(up0 - d * np.einsum('ij,ij->i', up0, d)[:, None])
            sect_c.append(c.copy())
            sect_d.append(d)
            sect_up.append(up)
            prev_tau, d_prev = tau, d
        verts = np.zeros((n, 10, 3))
        norms = np.zeros((n, 10, 3))
        uvs = np.zeros((n, 10, 2))
        for k in range(3):
            c, d, up = sect_c[k], sect_d[k], sect_up[k]
            x = np.cross(d, up)
            f = fold0 * ffrac[k]
            hwk = halfw * wfrac[k]
            off_x = x * (hwk * np.cos(f))[:, None]
            off_u = up * (hwk * np.sin(f))[:, None]
            verts[:, k * 3 + 0] = c - off_x + off_u
            verts[:, k * 3 + 1] = c
            verts[:, k * 3 + 2] = c + off_x + off_u
            norms[:, k * 3 + 0] = up * np.cos(f)[:, None] + x * np.sin(f)[:, None]
            norms[:, k * 3 + 1] = up
            norms[:, k * 3 + 2] = up * np.cos(f)[:, None] - x * np.sin(f)[:, None]
            uvs[:, k * 3 + 0] = (0.0, taus[k])
            uvs[:, k * 3 + 1] = (0.5, taus[k])
            uvs[:, k * 3 + 2] = (1.0, taus[k])
        verts[:, 9] = sect_c[3]
        norms[:, 9] = sect_up[3]
        uvs[:, 9] = (0.5, 1.0)
        local = np.array([[0, 1, 4], [0, 4, 3], [1, 2, 5], [1, 5, 4],
                          [3, 4, 7], [3, 7, 6], [4, 5, 8], [4, 8, 7],
                          [6, 7, 9], [7, 8, 9]])
        tris = (np.arange(n)[:, None, None] * 10 + local[None]).reshape(-1, 3)
        cols = np.zeros((n, 10, 4))
        cols[..., 0] = sway
        cols[..., 1] = phase
        cols[..., 2] = s[:, None]
        cols[..., 3] = 1.0
        mb.add(verts.reshape(-1, 3), norms.reshape(-1, 3), uvs.reshape(-1, 2), cols.reshape(-1, 4),
               tris, mat, tag + '_leaflets')


# ----------------------------------------------------------------------------
# trimmed leaf bases: Canary "pineapple" stubs and fan-palm boots
# ----------------------------------------------------------------------------
def build_stubs(mb, trunk, radius_fn, z0, z1, bulge, n, rng, tex, style='canary'):
    """Sawn-off petiole bases in a phyllotactic spiral.
    style 'canary': broad wedges whose sawn ends lie on a swollen bulb (bark UVs, Palm_Trunk).
    style 'boots' : narrow criss-crossing Washingtonia leaf bases (frond UVs, Palm_FrondDry)."""
    P = trunk.P
    canary = style == 'canary'
    rs = P['radius'] / (0.38 if canary else 0.19)
    circ = math.tau * P['radius']
    zz = z0 + (z1 - z0) * (np.arange(n) + rng.uniform(-0.3, 0.3, n)) / n
    th = np.arange(n) * GOLDEN + rng.normal(0, 0.05, n)
    tau = np.clip((zz - z0) / (z1 - z0), 0, 1)
    c = trunk.centre(zz)
    t, e1, e2 = trunk.frame(zz)
    rad = np.cos(th)[:, None] * e1 + np.sin(th)[:, None] * e2
    tan = -np.sin(th)[:, None] * e1 + np.cos(th)[:, None] * e2
    r_core = radius_fn(zz)
    if canary:
        b = bulge * table(tau, [(0, 0.02), (0.10, 0.16), (0.25, 0.50), (0.45, 0.86), (0.65, 1.0), (0.85, 0.96),
                                (1.0, 0.82)])
        b *= rng.uniform(0.90, 1.08, n)
        grow = 0.40 + 0.60 * sstep(0.0, 0.40, tau)          # low stubs are worn almost flush
        ang = np.radians(table(tau, [(0, 22), (0.3, 30), (0.6, 42), (0.85, 56), (1.0, 66)]) + rng.normal(0, 4, n))
        embed = 0.07
        length = (b + embed) / np.sin(ang)
        w_base = 0.5 * rs * rng.uniform(0.22, 0.28, n)
        w_tip = 0.5 * rs * rng.uniform(0.10, 0.135, n) * (0.75 + 0.25 * grow)
        t_base = rs * rng.uniform(0.060, 0.075, n) * grow
        t_tip = rs * rng.uniform(0.036, 0.050, n) * grow
        lean = np.zeros(n)
        mat, tag = MAT_TRUNK, 'stubs'
    else:
        grow = 0.55 + 0.45 * sstep(0.0, 0.30, tau)
        ang = np.radians(table(tau, [(0, 9), (0.5, 15), (1.0, 24)]) + rng.normal(0, 3, n))
        embed = 0.04
        length = rs * rng.uniform(0.20, 0.36, n) * grow * (1 - 0.45 * sstep(0.78, 1.0, tau)) + embed
        w_base = 0.5 * rs * rng.uniform(0.130, 0.185, n)
        w_tip = 0.5 * rs * rng.uniform(0.055, 0.080, n)
        t_base = rs * rng.uniform(0.022, 0.030, n)
        t_tip = rs * rng.uniform(0.010, 0.016, n)
        lean = np.radians(rng.uniform(16, 34, n)) * np.where(np.arange(n) % 2, 1.0, -1.0)   # criss-cross
        mat, tag = MAT_DRY, 'boots'
    d = np.cos(ang)[:, None] * t + np.sin(ang)[:, None] * rad
    d = unit(d * np.cos(lean)[:, None] + tan * np.sin(lean)[:, None])
    wid = unit(np.cross(d, rad))                             # across the stub, tangent to the trunk
    wid *= np.sign(np.einsum('ij,ij->i', wid, tan))[:, None]
    out = np.cross(wid, d)                                   # abaxial side: faces out and down
    start = c + rad * (r_core - embed)[:, None]
    sides = 8
    psi = np.linspace(0, math.tau, sides + 1)
    cs = np.sign(np.cos(psi)) * np.abs(np.cos(psi)) ** 0.8
    sn = np.sin(psi)
    fr = np.array([0.0, 0.55, 1.0])
    verts = np.zeros((n, 3, sides + 1, 3))
    norms = np.zeros_like(verts)
    uvs = np.zeros((n, 3, sides + 1, 2))
    u0 = rng.uniform(0, 1, n)
    v0 = rng.uniform(0, 1, n)
    perim = 2 * (w_base + w_tip) + 1.3 * (t_base + t_tip)
    for k, f in enumerate(fr):
        hw = w_base + (w_tip - w_base) * f ** 0.8
        ho = t_base + (t_tip - t_base) * f
        hi = ho * 0.42
        hh = np.where(sn[None, :] > 0, ho[:, None], hi[:, None])
        cen = start + d * (length * f)[:, None]
        verts[:, k] = (cen[:, None, :] + wid[:, None, :] * (hw[:, None] * cs[None, :])[:, :, None] +
                       out[:, None, :] * (hh * sn[None, :])[:, :, None])
        norms[:, k] = unit(wid[:, None, :] * (cs[None, :] * ho[:, None])[:, :, None] +
                           out[:, None, :] * (sn[None, :] * hw[:, None])[:, :, None])
        if canary:
            uvs[:, k, :, 0] = u0[:, None] + (psi / math.tau)[None, :] * (perim / circ)[:, None]
            uvs[:, k, :, 1] = v0[:, None] + (length * f / (circ * tex['aspect']))[:, None]
        else:                                # the base third of the frond gradient: a boot is a petiole base
            uvs[:, k, :, 0] = (psi / math.tau)[None, :]
            uvs[:, k, :, 1] = 0.35 * f
    sway = trunk.sway(zz)
    cols = np.zeros((n, 3, sides + 1, 4))
    cols[..., 0] = sway[:, None, None]
    cols[..., 3] = 1
    per = 3 * (sides + 1)
    tris = (np.arange(n)[:, None, None] * per + grid_tris(3, sides + 1)[None]).reshape(-1, 3)
    mb.add(verts.reshape(-1, 3), norms.reshape(-1, 3), uvs.reshape(-1, 2), cols.reshape(-1, 4), tris, mat, tag)
    # sawn end caps (flat shaded)
    tilt = unit(d + rad * rng.normal(0.15, 0.15, n)[:, None] + wid * rng.normal(0, 0.12, n)[:, None])
    cap = np.zeros((n, sides + 1, 3))
    cap[:, :sides] = verts[:, 2, :sides]
    cap[:, sides] = start + d * length[:, None]
    capn = np.repeat(tilt[:, None, :], sides + 1, 1)
    capuv = np.zeros((n, sides + 1, 2))
    if canary:
        capuv[:, :sides, 0] = u0[:, None] + 0.5 + (w_tip[:, None] * cs[None, :sides]) / circ
        capuv[:, :sides, 1] = v0[:, None] + 0.5 + (t_tip[:, None] * sn[None, :sides]) / (circ * tex['aspect'])
        capuv[:, sides] = np.stack([u0 + 0.5, v0 + 0.5], 1)
    else:
        capuv[:, :sides, 0] = 0.5 + 0.5 * cs[None, :sides]
        capuv[:, :, 1] = 0.35
        capuv[:, sides, 0] = 0.5
    capc = np.zeros((n, sides + 1, 4))
    capc[..., 0] = sway[:, None]
    capc[..., 3] = 1
    k = np.arange(sides)
    fan = np.stack([k, (k + 1) % sides, np.full(sides, sides)], 1)
    tris = (np.arange(n)[:, None, None] * (sides + 1) + fan[None]).reshape(-1, 3)
    mb.add(cap.reshape(-1, 3), capn.reshape(-1, 3), capuv.reshape(-1, 2), capc.reshape(-1, 4), tris, mat, tag)


# ----------------------------------------------------------------------------
# Canary palm: fruit stalks
# ----------------------------------------------------------------------------
def fruit_stalk(mb, rng, base, theta, phi0, length, sway, phase, n_strands=20, n_fruit=13):
    steps = 12
    s, Pp, T, N, B = stem_frames(base, theta, phi0, length, math.radians(rng.uniform(95, 125)), 1.5,
                                 rng.normal(0, 0.15), 0.0, steps, min_phi=-80)
    total = length + 0.5
    hw = 0.020 * (1 - 0.45 * s)
    cols = np.stack([np.full_like(s, sway), np.full_like(s, phase), s * length / total, np.ones_like(s)], 1)
    add_tube(mb, Pp, N, B, hw, hw * 0.5, 5, cols, MAT_FRUIT, 'fruit', v_coord=0.0, tip=True)
    # strands leave the last third of the stalk
    for k in range(n_strands):
        st = rng.uniform(0.62, 1.0)
        i = min(int(st * steps), steps)
        o = Pp[i]
        th = rng.uniform(0, math.tau)
        ph = math.radians(rng.uniform(-25, 40))
        sl = rng.uniform(0.32, 0.55)
        s2, P2, T2, N2, B2 = stem_frames(o, th, ph, sl, math.radians(rng.uniform(70, 110)), 1.2, 0, 0, 4,
                                         min_phi=-88)
        b0 = st * length / total
        bc = np.clip(b0 + s2 * sl / total, 0, 1)
        cols2 = np.stack([np.full_like(s2, sway), np.full_like(s2, phase), bc, np.ones_like(s2)], 1)
        hw2 = np.full_like(s2, 0.0045)
        add_tube(mb, P2, N2, B2, hw2, hw2, 3, cols2, MAT_FRUIT, 'fruit', v_coord=0.0, tip=True)
        # dates: octahedra with sphere normals
        nf = n_fruit
        sf = rng.uniform(0.18, 1.0, nf)
        cen, Tn, Nn, Bn = lerp_frames(s2, [P2, T2, N2, B2], sf)
        ang = rng.uniform(0, math.tau, nf)
        offd = unit(np.cos(ang)[:, None] * Nn + np.sin(ang)[:, None] * Bn)
        rad = rng.uniform(0.014, 0.019, nf)
        cen = cen + offd * (rad * 0.9)[:, None]
        axes = np.array([[1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, 1.25], [0, 0, -1.25]], np.float64)
        vv = cen[:, None, :] + axes[None] * rad[:, None, None]
        nn = np.repeat(unit(axes)[None], nf, 0)
        uu = np.zeros((nf, 6, 2))
        uu[..., 0] = 0.5
        uu[..., 1] = 1.0
        cc = np.zeros((nf, 6, 4))
        cc[..., 0] = sway
        cc[..., 1] = phase
        cc[..., 2] = np.clip(b0 + sf * sl / total, 0, 1)[:, None]
        cc[..., 3] = 1
        octa = np.array([[0, 2, 4], [2, 1, 4], [1, 3, 4], [3, 0, 4], [2, 0, 5], [1, 2, 5], [3, 1, 5], [0, 3, 5]])
        tris = (np.arange(nf)[:, None, None] * 6 + octa[None]).reshape(-1, 3)
        mb.add(vv.reshape(-1, 3), nn.reshape(-1, 3), uu.reshape(-1, 2), cc.reshape(-1, 4), tris,
               MAT_FRUIT, 'fruit')


# ----------------------------------------------------------------------------
# costapalmate fan leaf (Washingtonia robusta)
# ----------------------------------------------------------------------------
def fan_leaf(mb, rng, base, theta, phi0, pet_len, pet_droop, R, n_seg, span, cup_x, cup_y, pitch,
             tip_droop, sway, phase, mat, pleat=38.0, split=0.52, pet_w=0.023, yaw=0.0, roll=0.0,
             tag='fan'):
    steps = 8
    s, Pp, T, N, B = stem_frames(base, theta, phi0, pet_len, pet_droop, 1.4, yaw, roll, steps)
    total = pet_len + R
    hw = pet_w * (1.0 - 0.40 * s) * (1 + 2.4 * np.clip(1 - s / 0.20, 0, 1) ** 1.5)
    cols = np.stack([np.full_like(s, sway), np.full_like(s, phase), s * pet_len / total, np.ones_like(s)], 1)
    add_tube(mb, Pp, N, B, hw, hw * 0.36, 5, cols, mat, tag + '_petiole', v_coord=0.0, tip=True,
             top_flat=0.5)
    # blade frame at the hastula
    X0, Z0 = T[-1], N[-1]
    X = X0 * math.cos(pitch) - Z0 * math.sin(pitch)
    Z = Z0 * math.cos(pitch) + X0 * math.sin(pitch)
    Y = np.cross(Z, X)
    O = Pp[-1] - X * 0.02
    dg = span / n_seg
    gam = (np.arange(n_seg) + 0.5) * dg - span / 2
    gam = gam + rng.normal(0, dg * 0.10, n_seg)
    edge = np.abs(gam) / (span / 2)
    L = R * (0.70 + 0.30 * np.cos(edge * math.pi / 2) ** 0.8) * rng.uniform(0.93, 1.05, n_seg)
    fz = np.clip(split + rng.normal(0, 0.04, n_seg) - 0.10 * edge, 0.30, 0.72)
    pl = math.radians(pleat)
    r_rows = np.stack([np.full(n_seg, 0.035), 0.30 * L, fz * L, (fz + 0.52 * (1 - fz)) * L, L], 1)  # n_seg x 5
    costa = 0.16 * R * (1 - edge) ** 2                       # centre segments start further out
    verts = np.zeros((n_seg, 13, 3))
    uvs = np.zeros((n_seg, 13, 2))
    free = np.zeros((n_seg, 13))
    for row in range(4):
        r = r_rows[:, row]
        if row < 3:
            for col, (dgam, zsign) in enumerate(((-0.5, 1.0), (0.0, -1.0), (0.5, 1.0))):
                g = gam + dgam * dg
                zz = zsign * 0.5 * (r * dg * 0.5) * math.tan(pl)
                verts[:, row * 3 + col] = np.stack([costa + r * np.cos(g), r * np.sin(g), zz], 1)
        else:
            hwid = 0.60 * (r_rows[:, 2] * dg * 0.5)
            cx, cy = costa + r * np.cos(gam), r * np.sin(gam)
            tx, ty = -np.sin(gam), np.cos(gam)
            zz = 0.5 * hwid * math.tan(pl * 0.8)
            verts[:, 9] = np.stack([cx - tx * hwid, cy - ty * hwid, zz], 1)
            verts[:, 10] = np.stack([cx, cy, -zz], 1)
            verts[:, 11] = np.stack([cx + tx * hwid, cy + ty * hwid, zz], 1)
        for col in range(3):
            uvs[:, row * 3 + col] = np.stack([np.full(n_seg, col * 0.5), r / L], 1)
        free[:, row * 3:row * 3 + 3] = (np.clip((r - r_rows[:, 2]) / (L - r_rows[:, 2]), 0, 1))[:, None]
    verts[:, 12] = np.stack([costa + L * np.cos(gam), L * np.sin(gam), np.zeros(n_seg)], 1)
    uvs[:, 12] = (0.5, 1.0)
    free[:, 12] = 1.0
    radial = np.linalg.norm(verts[..., :2] - np.stack([costa, np.zeros(n_seg)], 1)[:, None, :], axis=-1)
    p = verts.reshape(-1, 3).copy()
    # bend along the costa, then across it
    for axis, cup in ((0, cup_x), (1, cup_y)):
        kappa = cup / R
        if abs(kappa) < 1e-4:
            continue
        a = p[:, axis] * kappa
        zc = p[:, 2].copy()
        p[:, axis] = np.sin(a) / kappa - zc * np.sin(a)
        p[:, 2] = -(1 - np.cos(a)) / kappa + zc * np.cos(a)
    world = O[None] + p[:, :1] * X[None] + p[:, 1:2] * Y[None] + p[:, 2:3] * Z[None]
    fl = free.reshape(-1)
    free_len = np.repeat((L - r_rows[:, 2])[:, None], 13, 1).reshape(-1)
    td = np.repeat((tip_droop * rng.uniform(0.6, 1.4, n_seg))[:, None], 13, 1).reshape(-1)
    world[:, 2] -= td * fl ** 2 * free_len
    local = np.array([[0, 4, 1], [0, 3, 4], [1, 5, 2], [1, 4, 5],
                      [3, 7, 4], [3, 6, 7], [4, 8, 5], [4, 7, 8],
                      [6, 10, 7], [6, 9, 10], [7, 11, 8], [7, 10, 11],
                      [9, 12, 10], [10, 12, 11]])
    tris = (np.arange(n_seg)[:, None, None] * 13 + local[None]).reshape(-1, 3)
    nrm = smooth_normals(world, tris)
    # orient towards the blade's upper side
    if np.einsum('ij,j->i', nrm, Z).mean() < 0:
        nrm = -nrm
        tris = tris[:, ::-1]
    cols = np.zeros((n_seg * 13, 4))
    cols[:, 0] = sway
    cols[:, 1] = phase
    cols[:, 2] = np.clip((pet_len + radial.reshape(-1)) / total, 0, 1)
    cols[:, 3] = 1
    mb.add(world, nrm, uvs.reshape(-1, 2), cols, tris, mat, tag + '_blade', orient=False)


# ----------------------------------------------------------------------------
# object finishing / export
# ----------------------------------------------------------------------------
def fbx_export(ob, path):
    """FBX export in metres, Z up, applied transforms."""
    bpy.ops.object.select_all(action='DESELECT')
    ob.select_set(True)
    bpy.context.view_layer.objects.active = ob
    bpy.ops.export_scene.fbx(
        filepath=str(path), use_selection=True, object_types={'MESH'},
        axis_forward='-Y', axis_up='Z', apply_unit_scale=True, global_scale=1.0,
        apply_scale_options='FBX_SCALE_NONE', mesh_smooth_type='FACE', use_tspace=True,
        colors_type='LINEAR', add_leaf_bones=False, bake_anim=False, path_mode='AUTO',
        use_mesh_modifiers=False, use_custom_props=False)


EXPORT_SETTINGS = dict(
    operator='bpy.ops.export_scene.fbx', use_selection=True, object_types=['MESH'],
    axis_forward='-Y', axis_up='Z', apply_unit_scale=True, global_scale=1.0,
    apply_scale_options='FBX_SCALE_NONE', mesh_smooth_type='FACE', use_tspace=True,
    colors_type='LINEAR', add_leaf_bones=False, bake_anim=False, use_mesh_modifiers=False)

"""Procedural trunk textures for the palms.

Everything here is generated from analytic patterns and FFT-filtered random
fields (tileable by construction), so there is no photographic source material.

  T_PalmTrunk_*      Canary Island date palm: diamond lattice of leaf-base scars.
                     Square tile = one trunk circumference wide x one circumference tall.
  T_PalmFanTrunk_*   Mexican fan palm: close ring scars and vertical checks.
                     1:2 tile = one circumference wide x two circumferences tall.

Run:  blender --background --python palm_textures.py -- [--out DIR] [--size 2048]
(also runs under any Python with numpy).  Image row 0 is the TOP of the picture,
texture V = 0 is the BOTTOM row.  Normal maps use the OpenGL (+Y up) convention.
"""
import json
import pathlib
import struct
import sys
import zlib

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

# Physical size of one tile, used to turn the height field into a normal map
# and (in palm_lib) into real trunk relief.  Reference radii in metres.
CANARY = dict(name='T_PalmTrunk', cells_around=8, cells_up=18, ref_radius=0.38,
              aspect=1.0, relief_m=0.020)
FAN = dict(name='T_PalmFanTrunk', rings=66, ref_radius=0.19, aspect=2.0, relief_m=0.016)


# ----------------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------------
def write_png(path, arr):
    """arr: HxW or HxWx3, uint8 or uint16, row 0 = top."""
    arr = np.ascontiguousarray(arr)
    h, w = arr.shape[:2]
    color_type = 0 if arr.ndim == 2 else 2
    depth = 8 if arr.dtype == np.uint8 else 16
    raw = arr.astype('>u2' if depth == 16 else np.uint8).reshape(h, -1).view(np.uint8)
    rows = np.zeros((h, raw.shape[1] + 1), np.uint8)
    rows[:, 1:] = raw

    def chunk(tag, payload):
        return (struct.pack('>I', len(payload)) + tag + payload +
                struct.pack('>I', zlib.crc32(tag + payload) & 0xffffffff))

    png = (b'\x89PNG\r\n\x1a\n' +
           chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, depth, color_type, 0, 0, 0)) +
           chunk(b'IDAT', zlib.compress(rows.tobytes(), 6)) + chunk(b'IEND', b''))
    pathlib.Path(path).write_bytes(png)


def _freqs(shape):
    return np.fft.fftfreq(shape[0])[:, None], np.fft.rfftfreq(shape[1])[None, :]


def fnoise(shape, sigma, seed, aniso=1.0):
    """Tileable Gaussian-filtered noise, zero mean / unit std.
    sigma = feature size in px along x, aniso = (size along y) / (size along x)."""
    rng = np.random.default_rng(seed)
    f = np.fft.rfft2(rng.standard_normal(shape))
    fy, fx = _freqs(shape)
    f *= np.exp(-2 * np.pi ** 2 * ((fx * sigma) ** 2 + (fy * sigma * aniso) ** 2))
    out = np.fft.irfft2(f, s=shape)
    out -= out.mean()
    out /= out.std() + 1e-9
    return out.astype(np.float32)


def gblur(img, sx, sy=None):
    """Wrapping Gaussian blur (keeps the tile seamless)."""
    sy = sx if sy is None else sy
    fy, fx = _freqs(img.shape)
    f = np.fft.rfft2(img) * np.exp(-2 * np.pi ** 2 * ((fx * sx) ** 2 + (fy * sy) ** 2))
    return np.fft.irfft2(f, s=img.shape).astype(np.float32)


def sstep(a, b, x):
    t = np.clip((x - a) / (b - a + 1e-12), 0.0, 1.0)
    return t * t * (3 - 2 * t)


def lerp3(c0, c1, t):
    c0 = np.asarray(c0, np.float32)
    c1 = np.asarray(c1, np.float32)
    return c0 + (c1 - c0) * t[..., None]


def mix3(img, c1, t):
    return img + (np.asarray(c1, np.float32) - img) * t[..., None]


def normal_from_height(h_m, dx_m, dy_m):
    """OpenGL tangent-space normal from a height field in metres (row index = +V)."""
    dhdx = (np.roll(h_m, -1, 1) - np.roll(h_m, 1, 1)) / (2 * dx_m)
    dhdy = (np.roll(h_m, -1, 0) - np.roll(h_m, 1, 0)) / (2 * dy_m)
    n = np.stack([-dhdx, -dhdy, np.ones_like(h_m)], -1)
    n /= np.linalg.norm(n, axis=-1, keepdims=True)
    return n


def to8(x):
    return (np.clip(x, 0, 1) * 255 + 0.5).astype(np.uint8)


def save_set(out, name, base, normal, rough, height, ao):
    """Arrays use row 0 = V 0 (bottom); flip to image order when writing."""
    out = pathlib.Path(out)
    out.mkdir(parents=True, exist_ok=True)
    files = {}
    for suffix, arr in (('BaseColor', to8(base)), ('Normal', to8(normal * 0.5 + 0.5)),
                        ('Roughness', to8(rough)), ('AO', to8(ao)),
                        ('Height', (np.clip(height, 0, 1) * 65535 + 0.5).astype(np.uint16))):
        path = out / f'{name}_{suffix}.png'
        write_png(path, arr[::-1])
        files[suffix] = path.name
    return files


# ----------------------------------------------------------------------------
# Canary Island date palm: diamond lattice of old leaf bases
# ----------------------------------------------------------------------------
def canary_trunk(size=2048, seed=11):
    W = H = size
    k = size / 2048.0                      # pixel scale relative to the design size
    na, nv = CANARY['cells_around'], CANARY['cells_up']
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    u = (xx + 0.5) / W
    v = (yy + 0.5) / H
    sh = (H, W)

    # Domain warp so the lattice is hand-drawn rather than ruled.
    wu = fnoise(sh, 170 * k, seed + 1) * 0.0150 + fnoise(sh, 55 * k, seed + 2) * 0.0055
    wv = fnoise(sh, 150 * k, seed + 3) * 0.0065 + fnoise(sh, 48 * k, seed + 4) * 0.0028
    a = na * (u + wu)
    b = nv * (v + wv)
    p, q = a + b, a - b
    i, j = np.floor(p), np.floor(q)
    fp, fq = p - i, q - j
    ci = ((i + j + 1) % (2 * na)).astype(np.int32)
    cj = ((i - j) % (2 * nv)).astype(np.int32)
    rng = np.random.default_rng(seed)
    table = rng.random((2 * nv, 2 * na, 8)).astype(np.float32)
    r = table[cj, ci]

    xl = (fp + fq - 1.0) * 0.5             # -0.5 left corner .. +0.5 right corner
    yl = (fp - fq) * 0.5                   # -0.5 bottom corner .. +0.5 top corner
    xl = xl + (r[..., 5] - 0.5) * 0.10     # each scar sits a little off-centre
    # Round the apex of every cell so the sawn end is a crescent, not a tent.
    rnd = 0.13 + 0.06 * r[..., 7]
    ax = np.sqrt(xl * xl + rnd * rnd) - rnd * 0.45
    d_up = np.clip(0.5 - yl - ax, 0, 1)            # 0 on the arched upper edge
    d_lo = np.clip(0.5 + yl - np.abs(xl), 0, 1)   # 0 on the two lower edges
    d_lo_s = np.clip(0.5 + yl - (np.sqrt(xl * xl + 0.012) - 0.045), 0, 1)   # no crease down the middle
    P = d_lo_s / (d_lo_s + d_up + 1e-4)            # 0 where a base emerges .. 1 at its sawn end

    # Each cell is an upward-pointing leaf base: a flat wedge that leans out as it
    # rises, sawn off in a pale bevelled end that steps back to the base above.
    centre = 0.46 + 0.54 * np.exp(-(xl / (0.30 + 0.06 * r[..., 6])) ** 4)
    ledge_w = (0.040 + 0.085 * np.exp(-(xl / 0.22) ** 2)) * (0.75 + 0.5 * r[..., 4])
    fray = fnoise(sh, 3.2 * k, seed + 12, aniso=2.5)        # ragged fibres along the saw cut
    qq = d_up / (ledge_w * (1 + 0.20 * fray))
    edge = sstep(0.0, 0.26, qq)                    # crisp step at the very top
    bevel = 0.74 + 0.26 * sstep(0.20, 1.0, qq)     # the sawn face leans back from the crest
    scale_h = 0.62 + 0.50 * r[..., 0]
    worn = r[..., 2] > 0.86                        # a few bases have weathered almost flat
    scale_h = np.where(worn, scale_h * 0.50, scale_h)
    h = centre * (0.30 * P + 0.70 * P ** 0.45) * scale_h * edge * bevel     # flat weathered plate, not a pillow
    crease = sstep(0.0, 0.05, d_lo)                # dark seam where a base emerges
    h *= 0.35 + 0.65 * crease

    fib = fnoise(sh, 2.6 * k, seed + 5, aniso=16.0)          # fibres
    fib2 = fnoise(sh, 7.0 * k, seed + 6, aniso=7.0)
    wear = fnoise(sh, 20 * k, seed + 7)
    stroke = fnoise(sh, 11 * k, seed + 13, aniso=4.5)        # broad brush marks along the fibres
    stroke2 = fnoise(sh, 5 * k, seed + 14, aniso=6.0)
    face = sstep(0.05, 0.35, h)
    h = h + face * (0.022 * fib + 0.060 * fib2 + 0.085 * stroke + 0.045 * stroke2) + 0.050 * wear
    h = gblur(h, 1.0 * k)
    h -= h.min()
    h /= h.max()

    cut = edge * (1 - sstep(0.88, 1.22, qq)) * sstep(0.25, 0.75, centre)   # the pale sawn end

    cavity = np.clip(0.5 + (h - gblur(h, 16 * k)) * 3.2, 0, 1)
    ao = np.clip(0.30 + 0.70 * sstep(0.10, 0.62, cavity) + 0.25 * (h - 0.5), 0, 1)

    # --- colour: a few broad tones, soft per-scar variation, no grit ---------
    deep = (0.120, 0.086, 0.062)
    face_lo = (0.300, 0.232, 0.170)
    face_hi = (0.520, 0.425, 0.320)
    straw = (0.745, 0.640, 0.465)
    cool = (0.440, 0.420, 0.395)
    rust = (0.470, 0.285, 0.165)
    lf = fnoise(sh, 300 * k, seed + 8)
    lf2 = fnoise(sh, 120 * k, seed + 9)
    dab = fnoise(sh, 26 * k, seed + 10, aniso=1.8)
    col = lerp3(face_lo, face_hi, np.clip(P ** 0.9 + 0.10 * stroke, 0, 1))   # darker where it emerges
    col = mix3(col, cool, np.clip(0.30 * r[..., 1] + 0.16 * lf + 0.08, 0, 0.6))
    col = mix3(col, rust, np.clip(0.30 * (r[..., 2] - 0.40) + 0.12 * lf2 + 0.10 * stroke, 0, 0.40))
    col = mix3(col, deep, (1 - sstep(0.02, 0.30, h)) * 0.90)                 # seams and recesses
    col = mix3(col, straw, cut * (0.34 + 0.22 * r[..., 3]))
    value = (0.82 + 0.34 * r[..., 3]) * (1 + 0.075 * lf + 0.035 * lf2) * np.where(worn, 0.88, 1.0)
    value *= 1 + face * (0.125 * stroke + 0.070 * stroke2 + 0.022 * fib + 0.040 * fib2)
    value *= 1 + 0.045 * sstep(-0.4, 0.4, dab) - 0.02
    col = col * value[..., None] * (0.64 + 0.36 * ao)[..., None]

    rough = 0.87 - 0.10 * cut + 0.08 * (1 - sstep(0.1, 0.5, h)) + 0.03 * dab
    rough = np.clip(rough, 0.55, 1.0)

    circ = 2 * np.pi * CANARY['ref_radius']
    nrm = normal_from_height(gblur(h, 0.7 * k) * CANARY['relief_m'], circ / W,
                             circ * CANARY['aspect'] / H)
    return dict(base=np.clip(col, 0, 1), normal=nrm, rough=rough, height=h, ao=ao)


# ----------------------------------------------------------------------------
# Mexican fan palm: ring scars + vertical checking
# ----------------------------------------------------------------------------
def fan_trunk(size=2048, seed=29):
    H = size
    W = size // 2
    k = size / 2048.0
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    v = (yy + 0.5) / H
    sh = (H, W)
    rng = np.random.default_rng(seed)
    nr = FAN['rings']

    # Leaf-scar rings: close, parallel, unevenly spaced hoops.  They stay level
    # (only a slight waver) -- strongly wavy rings read as wood grain, not palm.
    spacing = np.zeros_like(v)
    for kk in range(1, 10):
        spacing += 0.13 / (2 * np.pi * kk) * np.sin(2 * np.pi * kk * v + rng.uniform(0, 6.283))
    wave = fnoise(sh, 90 * k, seed + 1, aniso=0.5) * 0.0014 + fnoise(sh, 22 * k, seed + 2, aniso=0.6) * 0.0006
    phase = nr * (v + spacing + wave)
    ri = np.floor(phase)
    fr = phase - ri
    rid = (ri % nr).astype(np.int32)
    rtab = rng.random((nr, 4)).astype(np.float32)
    rr = rtab[rid]
    strength = (0.50 + 0.50 * sstep(-0.8, 0.8, fnoise(sh, 55 * k, seed + 11, aniso=0.4))) * (0.65 + 0.35 * rr[..., 1])
    edge = np.minimum(fr, 1 - fr)
    ridge = np.exp(-(edge / 0.115) ** 2) * strength          # the raised scar
    under = np.exp(-((fr - 0.84) / 0.065) ** 2) * strength   # thin shadow line tucked under it
    h = 0.50 + 0.20 * ridge - 0.17 * under + 0.06 * (rr[..., 0] - 0.5)

    # Vertical structure: broad flutes, many short checks offset ring by ring
    # (small plates) and a few long fissures that run through several rings.
    flute = fnoise(sh, 22 * k, seed + 15, aniso=30.0)
    fine = fnoise(sh, 3.6 * k, seed + 3, aniso=11.0)
    shift = (rtab[:, 1] * W).astype(np.int64)[rid]
    cols = (xx.astype(np.int64) + shift) % W
    fine = 0.70 * np.take_along_axis(fine, cols, axis=1) + 0.30 * fine
    wmod = 0.13 + 0.07 * fnoise(sh, 50 * k, seed + 4)
    checks = 1 - sstep(0.0, 1.0, np.abs(fine) / np.clip(wmod, 0.05, 0.3))
    coarse = fnoise(sh, 9.0 * k, seed + 12, aniso=20.0)
    cmask = sstep(-0.4, 0.8, fnoise(sh, 80 * k, seed + 13, aniso=3.0))
    fiss = (1 - sstep(0.0, 0.10, np.abs(coarse))) * cmask
    plate = fnoise(sh, 9.0 * k, seed + 14, aniso=3.0)        # plates sit at slightly different heights
    lf = fnoise(sh, 170 * k, seed + 6, aniso=1.6)
    lf2 = fnoise(sh, 60 * k, seed + 7, aniso=2.5)
    streak = fnoise(sh, 14 * k, seed + 8, aniso=18.0)
    h = h + 0.07 * flute - 0.42 * checks - 0.70 * fiss + 0.08 * plate + 0.03 * lf2
    h = gblur(h, 1.0 * k)
    h -= h.min()
    h /= h.max()

    cavity = np.clip(0.5 + (h - gblur(h, 10 * k)) * 3.4, 0, 1)
    ao = np.clip(0.30 + 0.70 * sstep(0.10, 0.60, cavity), 0, 1)

    deep = (0.105, 0.080, 0.062)
    mid = (0.340, 0.295, 0.252)
    light = (0.480, 0.435, 0.380)
    red = (0.385, 0.255, 0.185)
    grey = (0.440, 0.430, 0.412)
    col = lerp3(deep, mid, sstep(0.10, 0.52, h))
    col = mix3(col, light, sstep(0.56, 0.95, h) * 0.70)
    col = mix3(col, red, np.clip(0.22 + 0.22 * lf + 0.12 * streak + 0.10 * (rr[..., 2] - 0.5), 0, 0.55))
    col = mix3(col, grey, np.clip(0.20 - 0.24 * lf + 0.12 * plate, 0, 0.5))
    value = (0.96 + 0.08 * rr[..., 2]) * (1 + 0.07 * lf + 0.035 * lf2 + 0.05 * streak + 0.05 * plate + 0.04 * flute)
    col = col * value[..., None] * (0.60 + 0.40 * ao)[..., None]

    rough = np.clip(0.87 + 0.06 * under + 0.08 * fiss - 0.06 * sstep(0.6, 1.0, h), 0.55, 1.0)
    circ = 2 * np.pi * FAN['ref_radius']
    nrm = normal_from_height(gblur(h, 0.7 * k) * FAN['relief_m'], circ / W, circ * FAN['aspect'] / H)
    return dict(base=np.clip(col, 0, 1), normal=nrm, rough=rough, height=h, ao=ao)


def bake_all(out=OUT, size=2048):
    WORK.mkdir(parents=True, exist_ok=True)
    report = {}
    for spec, fn in ((CANARY, canary_trunk), (FAN, fan_trunk)):
        tex = fn(size)
        files = save_set(out, spec['name'], **tex)
        np.save(WORK / f"{spec['name']}_height.npy", tex['height'].astype(np.float16))
        h, w = tex['height'].shape
        srgb = tex['base']
        report[spec['name']] = dict(
            files=files, width=w, height=h, tile_aspect_v_over_u=spec['aspect'],
            reference_trunk_radius_m=spec['ref_radius'], relief_m=spec['relief_m'],
            mean_srgb=[round(float(x), 3) for x in srgb.reshape(-1, 3).mean(0)])
        print('BAKED', spec['name'], w, h, report[spec['name']]['mean_srgb'], flush=True)
    (WORK / 'textures.json').write_text(json.dumps(report, indent=2))
    return report


if __name__ == '__main__':
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    size = int(argv[argv.index('--size') + 1]) if '--size' in argv else 2048
    out = pathlib.Path(argv[argv.index('--out') + 1]) if '--out' in argv else OUT
    bake_all(out, size)
    print('PALM_TEXTURES_COMPLETE', flush=True)

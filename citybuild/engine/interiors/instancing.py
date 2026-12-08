"""Package-local assets and their instances (docs/interiors.md, "Package assets and instances"): a mesh a package
places many times, written once per kind in assets/<id>.glb.gz (its lod1 in assets/<id>-lod1.glb.gz) and placed by
rows of instances.json.gz with "library": "package" (position, yaw, uniform scale, a tint). Each asset is in its own
frame: its base (where it meets the ground) at the origin, metres, glTF X east, Y up, Z south; its materials are the
interior's palette."""
import hashlib
import math
import zlib

import numpy as np


class Asset:
    def __init__(self, aid, kind, lod0, lod1, draw_distance_m, lod1_beyond_m, note='', trunk_m=0.):
        self.id, self.kind, self.lod0, self.lod1, self.note = aid, kind, lod0, lod1, note
        self.V = np.concatenate([np.concatenate(v) for v, n, t in lod0.parts.values() if v])
        self.height_m = float(self.V[:, 2].max())
        self.radius_m = float(np.hypot(self.V[:, 0], self.V[:, 1]).max())
        self.draw_distance_m, self.lod1_beyond_m, self.trunk_m = draw_distance_m, lod1_beyond_m, trunk_m


def place(V, yaw_degrees, scale, position):
    """An asset's vertices (N x 3) where an instance puts them: scaled, turned about the vertical, moved."""
    a = math.radians(yaw_degrees)
    c, s = math.cos(a), math.sin(a)
    x, y, z = V[:, 0] * scale, V[:, 1] * scale, V[:, 2] * scale
    return np.column_stack([position[0] + c * x - s * y, position[1] + s * x + c * y, position[2] + z])


def row(asset, position, yaw_degrees, scale, tint=None):
    """An instances.json.gz row of a package asset."""
    out = {'library': 'package', 'asset': asset.id, 'position_enu_m': [round(float(v), 3) for v in position],
           'yaw_degrees_enu': round(float(yaw_degrees) % 360., 1), 'scale': [round(float(scale), 3)] * 3}
    if tint is not None:
        out['tint'] = [round(float(v), 3) for v in tint]
    return out


def tint(rng, value=(.86, 1.1), warmth=.07, hue=0., key=None):
    """A per-instance multiplier of the base colour: brighter or darker, a little warmer (yellower) or cooler. With
    `hue`, also from yellow-green to blue-green: h in [-hue, hue], mostly near 0 (the sum of two uniform draws), takes
    red times 1 + 0.35 h and blue times 1 - 0.6 h (1 - 0.96 h on the blue side), so that a mid green runs from about 80
    to 140 degrees of hue. h comes from `key` (the instance's place) when given, so the plants' placing does not change
    with it."""
    v, w = rng.uniform(*value), rng.uniform(-warmth, warmth)
    h = 0.
    if hue:
        g = np.random.default_rng(zlib.crc32(repr(key).encode())) if key is not None else rng
        h = (g.uniform(0, 1) + g.uniform(0, 1) - 1.) * hue
    return (v * (1 + w) * (1 + .35 * h), v, v * (1 - .8 * w) * (1 - (.6 if h >= 0 else .96) * h))


def vertices(it, rows=None):
    """Every package instance's vertices where it stands (for checks and tests)."""
    out = [place(it.assets[r['asset']].V, r['yaw_degrees_enu'], r['scale'][0], r['position_enu_m'])
           for r in (rows if rows is not None else it.instances) if r.get('library') == 'package']
    return np.concatenate(out) if out else np.zeros((0, 3))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(it, folder, palette, rel):
    """Writes the assets the instances use (and removes assets/ files no instance uses); returns their records for
    interior.json and the instanced triangles at each lod."""
    used = sorted({r['asset'] for r in it.instances if r.get('library') == 'package'})
    d = folder / 'assets'
    keep, records = set(), []
    count = {a: 0 for a in used}
    for r in it.instances:
        if r.get('library') == 'package':
            count[r['asset']] += 1
    tris = {'lod0': 0, 'lod1': 0}
    if used:
        d.mkdir(exist_ok=True)
    for aid in used:
        a = it.assets[aid]
        files = {}
        for lod, mesh, name in (('lod0', a.lod0, f'{aid}.glb.gz'), ('lod1', a.lod1, f'{aid}-lod1.glb.gz')):
            n = int(mesh.write(d / name, palette, (0., 0., 0.)))
            files[lod] = {'file': rel(d / name), 'triangles': n, 'bytes': (d / name).stat().st_size, 'sha256': sha(d / name)}
            tris[lod] += n * count[aid]
            keep.add(name)
        records.append({'id': aid, 'kind': a.kind, 'instances': count[aid], 'height_m': round(a.height_m, 2), 'radius_m': round(a.radius_m, 2),
                        'trunk_radius_m': round(a.trunk_m, 2), 'draw_distance_m': a.draw_distance_m, 'lod1_beyond_m': a.lod1_beyond_m,
                        'materials': sorted(m for m, (v, n, t) in a.lod0.parts.items() if v), 'note': a.note, 'files': files})
    if d.exists():
        for f in d.iterdir():
            if f.name not in keep:
                f.unlink()
        if not any(d.iterdir()):
            d.rmdir()
    return records, tris

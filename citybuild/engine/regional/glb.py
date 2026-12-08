"""A small glTF 2.0 binary writer for regional meshes: indexed vertices with smooth normals, one primitive per material,
materials from a palette of linear colours or an embedded colour texture. Axes as the city tiles: glTF X = east,
Y = up, Z = south, positions relative to an origin in local ENU metres. Every triangle is wound so its face agrees with
its vertex normals (counter-clockwise seen from the front), so engines that cull back faces show it. Written
gzip-compressed (.glb.gz)."""
import gzip
import json
import struct

import numpy as np


def oriented(v, n, t):
    """Triangles flipped where their face normal points against the mean of their vertex normals."""
    t = np.asarray(t, np.int64).copy()
    if not len(t):
        return t
    a, b, c = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
    face = np.cross(b - a, c - a)
    back = (face * (n[t[:, 0]] + n[t[:, 1]] + n[t[:, 2]])).sum(axis=1) < 0
    t[back] = t[back][:, [0, 2, 1]]
    return t


def write(path, parts, palette, origin, textures=None, uv0=None):
    """parts: {material: (vertices N x 3 ENU, normals N x 3 ENU, triangles M x 3 int[, uv1 N x 2])}.
    textures: {material: (image bytes, mime type)}; such a material takes its base colour from the image through
    TEXCOORD_1 (uv1, glTF convention: v = 0 at the image's top row). uv0: {material: N x 2} in place of the default
    TEXCOORD_0 (east and north over 8 m). A palette entry (colour, roughness, glow) with glow > 0 is emissive: its
    colour times glow. Returns the triangle count."""
    origin = np.asarray(origin, float)
    textures = textures or {}
    blob = bytearray()
    views, accessors, meshes_prims, materials, images, texs = [], [], [], [], [], []
    names = sorted(m for m in parts if len(parts[m][2]))

    def add(data, target=None):
        while len(blob) % 4:
            blob.append(0)
        views.append({'buffer': 0, 'byteOffset': len(blob), 'byteLength': len(data), **({'target': target} if target else {})})
        blob.extend(data)
        return len(views) - 1

    def vec(data, kind):
        accessors.append({'bufferView': add(data.tobytes(), 34962), 'componentType': 5126, 'count': len(data), 'type': kind})
        return len(accessors) - 1

    triangles = 0
    for k, name in enumerate(names):
        v, n, t = parts[name][:3]
        uv1 = parts[name][3] if len(parts[name]) > 3 else None
        v = np.asarray(v, float); n = np.asarray(n, float)
        t = oriented(v, n, t).astype(np.uint32)
        local = v - origin
        pos = np.column_stack([local[:, 0], local[:, 2], -local[:, 1]]).astype('<f4')
        nn = np.column_stack([n[:, 0], n[:, 2], -n[:, 1]])
        nn /= np.maximum(np.linalg.norm(nn, axis=1)[:, None], 1e-9)
        uv = (np.asarray(uv0[name], float) if uv0 and name in uv0 else np.column_stack([v[:, 0], -v[:, 1]]) / 8.).astype('<f4')
        a_pos = vec(pos, 'VEC3')
        accessors[a_pos].update({'min': pos.min(axis=0).tolist(), 'max': pos.max(axis=0).tolist()})
        attributes = {'POSITION': a_pos, 'NORMAL': vec(nn.astype('<f4'), 'VEC3'), 'TEXCOORD_0': vec(uv, 'VEC2')}
        if uv1 is not None:
            attributes['TEXCOORD_1'] = vec(np.asarray(uv1, float).astype('<f4'), 'VEC2')
        accessors.append({'bufferView': add(t.astype('<u4').tobytes(), 34963), 'componentType': 5125, 'count': int(t.size), 'type': 'SCALAR'})
        a_idx = len(accessors) - 1
        col, rough, *glow = palette.get(name, ([.5, .5, .5], .9))
        pbr = {'baseColorFactor': [*map(float, col), 1.], 'metallicFactor': 0., 'roughnessFactor': float(rough)}
        if name in textures and uv1 is not None:
            data, mime = textures[name]
            images.append({'bufferView': add(bytes(data)), 'mimeType': mime})
            texs.append({'source': len(images) - 1, 'sampler': 0})
            pbr.update({'baseColorFactor': [1., 1., 1., 1.], 'baseColorTexture': {'index': len(texs) - 1, 'texCoord': 1}})
        materials.append({'name': name, 'pbrMetallicRoughness': pbr,
                          **({'emissiveFactor': [min(1., float(c) * glow[0]) for c in col]} if glow and glow[0] > 0 else {})})
        meshes_prims.append({'attributes': attributes, 'indices': a_idx, 'material': k})
        triangles += len(t)
    doc = {'asset': {'version': '2.0', 'generator': 'citybuild-regional/1'}, 'scene': 0, 'scenes': [{'nodes': [0]}],
           'nodes': [{'mesh': 0}], 'meshes': [{'primitives': meshes_prims}], 'materials': materials,
           'buffers': [{'byteLength': 0}], 'bufferViews': views, 'accessors': accessors}
    if images:
        doc.update({'images': images, 'textures': texs, 'samplers': [{'magFilter': 9729, 'minFilter': 9987, 'wrapS': 33071, 'wrapT': 33071}]})
    while len(blob) % 4:
        blob.append(0)
    doc['buffers'][0]['byteLength'] = len(blob)
    js = json.dumps(doc, separators=(',', ':')).encode()
    js += b' ' * (-len(js) % 4)
    raw = struct.pack('<III', 0x46546C67, 2, 28 + len(js) + len(blob)) + struct.pack('<II', len(js), 0x4E4F534A) + js + struct.pack('<II', len(blob), 0x004E4942) + bytes(blob)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.part')
    tmp.write_bytes(gzip.compress(raw, 6, mtime=0))
    tmp.replace(path)
    return triangles

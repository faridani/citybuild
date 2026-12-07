"""A small glTF 2.0 binary writer for regional meshes: indexed vertices with smooth normals, one primitive per material,
materials from a palette of linear colours. Axes as the city tiles: glTF X = east, Y = up, Z = south, positions
relative to an origin in local ENU metres. Written gzip-compressed (.glb.gz)."""
import gzip
import json
import struct

import numpy as np


def write(path, parts, palette, origin):
    """parts: {material: (vertices N x 3 ENU, normals N x 3 ENU, triangles M x 3 int)}. Returns triangle count."""
    origin = np.asarray(origin, float)
    blob = bytearray()
    views, accessors, meshes_prims, materials = [], [], [], []
    names = sorted(m for m in parts if len(parts[m][2]))

    def add(data, target=None):
        while len(blob) % 4:
            blob.append(0)
        views.append({'buffer': 0, 'byteOffset': len(blob), 'byteLength': len(data), **({'target': target} if target else {})})
        blob.extend(data)
        return len(views) - 1

    triangles = 0
    for k, name in enumerate(names):
        v, n, t = parts[name]
        v = np.asarray(v, float); n = np.asarray(n, float); t = np.asarray(t, np.uint32)
        local = v - origin
        pos = np.column_stack([local[:, 0], local[:, 2], -local[:, 1]]).astype('<f4')
        nn = np.column_stack([n[:, 0], n[:, 2], -n[:, 1]])
        nn /= np.maximum(np.linalg.norm(nn, axis=1)[:, None], 1e-9)
        nor = nn.astype('<f4')
        uv = (np.column_stack([v[:, 0], -v[:, 1]]) / 8.).astype('<f4')
        ip = add(pos.tobytes(), 34962)
        accessors.append({'bufferView': ip, 'componentType': 5126, 'count': len(pos), 'type': 'VEC3', 'min': pos.min(axis=0).tolist(), 'max': pos.max(axis=0).tolist()})
        a_pos = len(accessors) - 1
        accessors.append({'bufferView': add(nor.tobytes(), 34962), 'componentType': 5126, 'count': len(nor), 'type': 'VEC3'})
        a_nor = len(accessors) - 1
        accessors.append({'bufferView': add(uv.tobytes(), 34962), 'componentType': 5126, 'count': len(uv), 'type': 'VEC2'})
        a_uv = len(accessors) - 1
        accessors.append({'bufferView': add(t.astype('<u4').tobytes(), 34963), 'componentType': 5125, 'count': int(t.size), 'type': 'SCALAR'})
        a_idx = len(accessors) - 1
        col, rough = palette.get(name, ([.5, .5, .5], .9))
        materials.append({'name': name, 'pbrMetallicRoughness': {'baseColorFactor': [*map(float, col), 1.], 'metallicFactor': 0., 'roughnessFactor': float(rough)}})
        meshes_prims.append({'attributes': {'POSITION': a_pos, 'NORMAL': a_nor, 'TEXCOORD_0': a_uv}, 'indices': a_idx, 'material': k})
        triangles += len(t)
    doc = {'asset': {'version': '2.0', 'generator': 'citybuild-regional/1'}, 'scene': 0, 'scenes': [{'nodes': [0]}],
           'nodes': [{'mesh': 0}], 'meshes': [{'primitives': meshes_prims}], 'materials': materials,
           'buffers': [{'byteLength': 0}], 'bufferViews': views, 'accessors': accessors}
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

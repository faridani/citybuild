"""Regional engine pieces on synthetic data: no network, no Blender."""
import gzip
import json
import os
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

ENGINE = Path(__file__).resolve().parents[1] / 'citybuild' / 'engine'


class Regional(unittest.TestCase):
    def run_code(self, code, ws):
        env = {**os.environ, 'CITYBUILD_WORKSPACE': str(ws)}
        return subprocess.run([sys.executable, '-c', code], cwd=str(ENGINE / 'regional'), env=env, capture_output=True, text=True, check=True).stdout

    def test_select_keeps_edges_and_detail(self):
        with tempfile.TemporaryDirectory() as d:
            ws = Path(d)
            (ws / 'citybuild.json').write_text(json.dumps(json.loads((ENGINE.parent / 'cities' / 'tahoe-yosemite.json').read_text())))
            code = ('import sys;sys.path.insert(0,".");import numpy as np,chunk;'
                    'z=np.zeros((513,513));z[200:220,300:320]=50.;k=chunk.select(z,1.5,2);'
                    'print(int(k[0].sum()),int(k[:,0].sum()),int(k[200:220,300:320].sum()),int(k.sum()))')
            edge_row, edge_col, bump, total = map(int, self.run_code(code, ws).split())
            self.assertEqual(edge_row, 257)          # every second point on the edge
            self.assertEqual(edge_col, 257)
            self.assertGreater(bump, 0)              # the 50 m block is kept
            self.assertLess(total, 513 * 513 // 20)  # flat ground is not

    def test_glb_writer(self):
        with tempfile.TemporaryDirectory() as d:
            ws = Path(d)
            (ws / 'citybuild.json').write_text(json.dumps(json.loads((ENGINE.parent / 'cities' / 'tahoe-yosemite.json').read_text())))
            out = ws / 't.glb.gz'
            code = ('import sys;sys.path.insert(0,".");import numpy as np,glb;'
                    'v=np.array([[0,0,0],[10,0,0],[0,10,1]],float);n=np.array([[0,0,1]]*3,float);t=np.array([[0,1,2]]);'
                    f'print(glb.write(__import__("pathlib").Path(r"{out}"),{{"rg_rock":(v,n,t)}},{{"rg_rock":([.4,.4,.4],.9)}},(0,0,0)))')
            self.assertEqual(self.run_code(code, ws).strip(), '1')
            raw = gzip.decompress(out.read_bytes())
            magic, version, length = struct.unpack('<III', raw[:12])
            self.assertEqual((magic, version, length), (0x46546C67, 2, len(raw)))
            n = struct.unpack('<I', raw[12:16])[0]
            doc = json.loads(raw[20:20 + n])
            self.assertEqual(doc['materials'][0]['name'], 'rg_rock')
            self.assertEqual(doc['accessors'][0]['max'], [10.0, 1.0, 0.0])   # glTF Y up, Z south

    def workspace(self, d):
        ws = Path(d)
        (ws / 'citybuild.json').write_text(json.dumps(json.loads((ENGINE.parent / 'cities' / 'tahoe-yosemite.json').read_text())))
        return ws

    def test_glb_winding_and_texture(self):
        """A clockwise triangle with upward normals is turned to face up; a textured part embeds its image and reads
        it through TEXCOORD_1."""
        with tempfile.TemporaryDirectory() as d:
            ws = self.workspace(d)
            out = ws / 't.glb.gz'
            code = '\n'.join([
                'import sys, json, pathlib', 'sys.path.insert(0, ".")', 'import numpy as np, glb',
                'v = np.array([[0, 0, 0], [0, 10, 0], [10, 0, 0]], float); n = np.array([[0, 0, 1]] * 3, float)',
                't = np.array([[0, 1, 2]]); uv = v[:, :2] / 10',
                'print(json.dumps(glb.oriented(v, n, t).tolist()))',
                f'glb.write(pathlib.Path(r"{out}"), {{"rg_ground": (v, n, t, uv)}}, {{}}, (0, 0, 0), {{"rg_ground": (bytes([255, 216, 1, 2]), "image/jpeg")}})'])
            self.assertEqual(json.loads(self.run_code(code, ws).strip()), [[0, 2, 1]])
            raw = gzip.decompress(out.read_bytes())
            n = struct.unpack('<I', raw[12:16])[0]
            doc = json.loads(raw[20:20 + n])
            self.assertIn('TEXCOORD_1', doc['meshes'][0]['primitives'][0]['attributes'])
            self.assertEqual(doc['materials'][0]['pbrMetallicRoughness']['baseColorTexture'], {'index': 0, 'texCoord': 1})
            self.assertEqual(doc['images'][0]['mimeType'], 'image/jpeg')

    def test_ground_colour_meets_across_chunks(self):
        """The noise field is the same wherever it is computed (no seam at a chunk edge); steep ground is bare rock;
        the texture is 512 x 512 for a 513 x 513 DEM with its pad."""
        with tempfile.TemporaryDirectory() as d:
            ws = self.workspace(d)
            code = '\n'.join([
                'import sys', 'sys.path.insert(0, ".")', 'import numpy as np, chunk',
                'x = np.linspace(3990, 4010, 401); a = chunk.noise(x, 0 * x + 5., 23., 1); b = chunk.noise(x[200:], 0 * x[200:] + 5., 23., 1)',
                'print(float(np.abs(np.diff(a)).max()), float(np.abs(a[200:] - b).max()))',
                'P = chunk.PAD; n = 513 + 2 * P; z = np.zeros((n, n)); z[:, n // 2:] += np.arange(n - n // 2) * 20.',
                'evc = np.full((141, 141), 150); col, forest = chunk.ground_texture(z, P, 0., 0., 4000 / 512, evc, chunk.MARGIN)',
                'print(col.shape[0], col.shape[1], col.shape[2], int(col.min() >= 0), int(col.max() <= 1))',
                'rock = np.asarray(chunk.GROUND["rock"])',
                'print(float(np.abs(col[:, 300] - rock).max()), float(np.abs(col[:, 100] - rock).max()))'])
            out = self.run_code(code, ws).strip().splitlines()
            step, same = map(float, out[0].split())
            self.assertLess(step, .02)                 # continuous
            self.assertEqual(same, 0.)                 # the same value wherever it is computed
            self.assertEqual(out[1].split(), ['512', '512', '3', '1', '1'])
            steep, flat = map(float, out[2].split())
            self.assertLess(steep, .12)                # a 69 degree slope is granite (with streaks and shading)
            self.assertGreater(flat, .05)              # flat forest is not


if __name__ == '__main__':
    unittest.main()

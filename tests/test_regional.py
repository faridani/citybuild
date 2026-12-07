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


if __name__ == '__main__':
    unittest.main()

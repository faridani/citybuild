"""Small JSON and hashing helpers shared by the landmark exporter (m2_common) and OpenBuild."""
import sys
sys.dont_write_bytecode = True
import json, gzip, hashlib
from common import ROOT, WS, DATA, LAT, LON, EAST, NORTH


def read(p):
    b = p.read_bytes()
    return json.loads(gzip.decompress(b) if p.suffix == '.gz' else b)


def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()


def save(p, x): p.write_text(json.dumps(x, indent=2, ensure_ascii=False, allow_nan=False), encoding='utf8')


def xy(q): return [(q['lon'] - LON) * EAST, (q['lat'] - LAT) * NORTH]

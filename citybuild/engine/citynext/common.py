"""Shared world conventions and deterministic I/O for the tile generator (see ../world.py)."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from world import *  # noqa: F401,F403  (ROOT, WS, RAW, DATA, NEXT, ..., LAT, LON, EAST, NORTH, TILE, BOUNDS, I/O helpers)
import datetime, gzip, hashlib, json, math, os, time, urllib.parse, urllib.request  # noqa: E401  (re-exported)

CODE = Path(__file__).resolve().parent


def generator_digest():
    return hashlib.sha256(b''.join((CODE / name).read_bytes() for name in
                                   ['common.py', 'height.py', 'mesh.py', 'roads.py', 'buildings.py', 'generate.py'])).hexdigest()

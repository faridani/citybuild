"""Shared world conventions and deterministic I/O for OpenBuild (see ../world.py)."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from world import *  # noqa: F401,F403
import datetime, gzip, hashlib, json, math, os, time, urllib.parse, urllib.request  # noqa: E401  (re-exported)

CODE = Path(__file__).resolve().parent
OPENBUILD_OUT = WS / 'openbuild'   # default output: one folder per building package

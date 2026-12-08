"""Shared world conventions for the interiors engine (see ../world.py and docs/interiors.md)."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from world import *  # noqa: F401,F403
from world import _role  # noqa: F401

CODE = Path(__file__).resolve().parent
OUT = _role('interiors')
DL = _role('downloads/interiors')

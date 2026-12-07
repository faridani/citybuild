"""Shared world conventions for the regional engine (see ../world.py)."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from world import *  # noqa: F401,F403
from world import _role  # noqa: F401

CODE = Path(__file__).resolve().parent
REGION = CONFIG.get('region', {})
CHUNK = int(REGION.get('chunk_m', 4000))
OUT = _role('region')
DL = _role('downloads/region')

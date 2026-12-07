"""Print, as JSON, the generated tiles whose package is not current: its inputs, code or finishing stages changed since
it was built (a3_finish.complete_current). With no --tile, every generated tile of the workspace is checked.

    python -B stale.py [--tile T ...]
"""
import argparse
from common import *
from a3_finish import complete_current

if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--tile', action='append')
    a = ap.parse_args()
    names = a.tile or sorted(p.parent.name for p in NEXT.glob('e*_n*/manifest.json'))
    print(dumps([t for t in names if (NEXT / t / 'manifest.json').exists() and not complete_current(t, NEXT)]))

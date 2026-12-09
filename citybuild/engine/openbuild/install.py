"""Install a workspace's OpenBuild packages as landmarks in one pass, screened, and with --clip asking the tile generator
to clip the generated buildings their cuts cross instead of removing them. Deterministic; no AI.

    python -B citybuild/engine/openbuild/install.py <packages folder> [--clip] [--workers N] [--force] [--dry-run]
                                                                       [--min-version 2] [--report out.json]
    (CITYBUILD_WORKSPACE set; `citybuild openbuild --install-all` runs it)

Screening, in this order (the reason is recorded for each package left out):
  - already installed (unless --force);
  - no landmark.json at openbuild_version --min-version or later, or no cut;
  - underground or indoor (an OSM building with location underground or indoor, or layer under 0 with no height or
    storeys above ground: such a cut would take the street or plaza above it out of the tile);
  - an empty cut (under 1 m2);
  - a tile it touches that the workspace has not generated (<city>/<tile>/manifest.json);
  - more than 20% of its cut inside an installed landmark, or inside one kept earlier in this run: larger cuts are
    taken first, so a building wins over the parts inside it.
Each kept package is copied into <landmarks>/<id> without its preview folder. With --clip each cut feature's
terrain_policy becomes CLIP (its old one kept as original_terrain_policy): downtown buildings share walls, and a cut (the
mapped outline 1 m out) touches its neighbours, which the tile generator removes unless the cut asks to clip them
(citynext/a3_landmarks.py). validate.py then checks every copy, in parallel; a failing one is removed again. The report
lists the tiles to regenerate (`citybuild generate --resume` rebuilds the tiles installed landmarks touch)."""
import argparse
import json
import math
import os
import shutil
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import LANDMARKS, NEXT, TILE, tile_id  # noqa: E402
from shapely.geometry import shape, box  # noqa: E402
from shapely.strtree import STRtree  # noqa: E402

CLIP = 'Retain underlying terrain; physically clip crossing generated buildings at the cut (installed with --clip)'


def host_tiles(cut):
    x0, y0, x1, y1 = cut.bounds
    return sorted(tile_id(i, j) for i in range(math.floor(x0 / TILE), math.floor(x1 / TILE) + 1) for j in range(math.floor(y0 / TILE), math.floor(y1 / TILE) + 1)
                  if cut.intersects(box(i * TILE, j * TILE, (i + 1) * TILE, (j + 1) * TILE)))


def read_cut(folder):
    g = json.loads((folder / 'cut.geojson').read_text(encoding='utf8'))
    return shape(g['features'][0]['geometry']).buffer(0)


def num(v):
    try:
        return float(str(v).split(';')[0].replace('m', '').strip())
    except (TypeError, ValueError):
        return None


def underground(folder):
    """An OSM building of the package under the ground or indoors. layer under 0 alone also marks buildings under ramps
    and bridges, so it counts only with no height or storeys above ground."""
    r = json.loads((folder / 'openbuild.json').read_text(encoding='utf8')) if (folder / 'openbuild.json').exists() else {}
    tags = [v.get('tags', v) if isinstance(v, dict) else {} for v in (r.get('osm_elements') or {}).values()]
    below = lambda t: (num(t.get('layer')) or 0) < 0 and not ((num(t.get('height')) or 0) > 0 or (num(t.get('building:levels')) or 0) > 0)
    return any('building' in t and (t.get('location') in ('underground', 'indoor') or below(t)) for t in tags)


def validate(folder):
    r = subprocess.run([sys.executable, '-B', str(Path(__file__).resolve().parent / 'validate.py'), str(folder)], capture_output=True, text=True,
                       env=dict(os.environ, PYTHONIOENCODING='utf-8'))
    return folder.name, r.returncode, (r.stdout + r.stderr)[-400:]


def screen(packages, landmarks, tiles, min_version, force):
    """The packages to install, larger cuts first, and the reason for each one left out."""
    existing = {}
    for p in sorted(landmarks.glob('*/cut.geojson')):
        try:
            existing[p.parent.name] = read_cut(p.parent)
        except Exception:
            pass
    candidates, skipped = [], {}
    for folder in sorted(p.parent for p in packages.glob('*/landmark.json')):
        pid = folder.name
        if pid in existing and not force:
            skipped[pid] = 'already installed'
            continue
        try:
            m = json.loads((folder / 'landmark.json').read_text(encoding='utf8'))
        except Exception as e:
            skipped[pid] = f'unreadable landmark.json: {e}'
            continue
        if (m.get('openbuild_version') or 1) < min_version or not (folder / 'cut.geojson').exists():
            skipped[pid] = f'not openbuild_version {min_version} or later, or no cut'
            continue
        if underground(folder):
            skipped[pid] = 'underground or indoor building'
            continue
        try:
            cut = read_cut(folder)
        except Exception as e:
            skipped[pid] = f'unreadable cut: {e}'
            continue
        if cut.is_empty or cut.area < 1:
            skipped[pid] = 'empty cut'
            continue
        hosts = host_tiles(cut)
        bad = [t for t in hosts if t not in tiles]
        if bad:
            skipped[pid] = 'a tile not generated: ' + ','.join(bad)
            continue
        candidates.append((cut.area, pid, folder, cut, hosts))
    others = [(k, g) for k, g in sorted(existing.items()) if k not in {c[1] for c in candidates}]
    tree = STRtree([g for _, g in others]) if others else None
    kept = []
    for area, pid, folder, cut, hosts in sorted(candidates, key=lambda c: (-c[0], c[1])):
        hit = next((others[i][0] for i in (sorted(tree.query(cut)) if tree is not None else []) if cut.intersection(others[i][1]).area > .2 * area), None)
        if hit:
            skipped[pid] = 'inside installed ' + hit
            continue
        near = next((k[1] for k in kept if k[3].intersects(cut) and cut.intersection(k[3]).area > .2 * area), None)
        if near:
            skipped[pid] = 'inside ' + near
            continue
        kept.append((area, pid, folder, cut, hosts))
    return kept, skipped


def install(folder, dst, clip):
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(folder, dst, ignore=shutil.ignore_patterns('preview', '.preview-claim'))
    if clip:
        g = json.loads((dst / 'cut.geojson').read_text(encoding='utf8'))
        for f in g['features']:
            p = f.setdefault('properties', {})
            p.setdefault('original_terrain_policy', p.get('terrain_policy'))
            p['terrain_policy'] = CLIP
        (dst / 'cut.geojson').write_text(json.dumps(g, indent=1, ensure_ascii=False), encoding='utf8')


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument('packages', type=Path, help="the workspace's OpenBuild packages (its openbuild folder)")
    a.add_argument('--clip', action='store_true', help='cuts clip the generated buildings they cross instead of removing them')
    a.add_argument('--workers', type=int, default=4); a.add_argument('--force', action='store_true', help='install again what is installed')
    a.add_argument('--min-version', type=int, default=2, help='the oldest openbuild_version to install (2: windows at every LOD, wall schemes)')
    a.add_argument('--report', type=Path); a.add_argument('--dry-run', action='store_true')
    args = a.parse_args()
    LANDMARKS.mkdir(parents=True, exist_ok=True)
    tiles = {p.parent.name for p in NEXT.glob('e*_n*/manifest.json')}
    kept, skipped = screen(args.packages.resolve(), LANDMARKS, tiles, args.min_version, args.force)
    print(f'INSTALL {len(kept)} to install, {len(skipped)} left out', flush=True)
    failed = {}
    if not args.dry_run and kept:
        for _, pid, folder, _, _ in kept:
            install(folder, LANDMARKS / pid, args.clip)
        with ProcessPoolExecutor(max(1, args.workers)) as ex:
            for pid, rc, tail in ex.map(validate, [LANDMARKS / k[1] for k in kept], chunksize=8):
                if rc:
                    failed[pid] = tail.strip().splitlines()[-3:]
                    shutil.rmtree(LANDMARKS / pid, ignore_errors=True)
    ok = [k[1] for k in kept if k[1] not in failed]
    hosts = sorted({t for k in kept if k[1] in ok for t in k[4]})
    reasons = {}
    for why in skipped.values():
        key = why.split(':')[0] if ':' in why else 'inside an installed landmark' if why.startswith('inside installed') else 'inside a larger one' if why.startswith('inside') else why
        reasons[key] = reasons.get(key, 0) + 1
    report = {'schema': 'citybuild-openbuild-install/1', 'clip': args.clip, 'dry_run': args.dry_run, 'installed': ok if not args.dry_run else [],
              'to_install': [k[1] for k in kept] if args.dry_run else [], 'validation_failed': failed, 'skipped': skipped,
              'skipped_by_reason': reasons, 'host_tiles': hosts}
    if args.report:
        args.report.write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding='utf8')
    print('INSTALLED', json.dumps({'installed': len(report['installed']), 'to_install': len(report['to_install']), 'validation_failed': len(failed),
                                   'skipped': len(skipped), 'skipped_by_reason': reasons, 'host_tiles': len(hosts)}), flush=True)


if __name__ == '__main__':
    main()

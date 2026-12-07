"""Quality report of generated tiles against the lidar survey (the per-tile comparisons f6_lidar.py writes).

python -B citybuild/engine/citynext/quality.py <reports/quality folder>

Writes reports/quality.json (per tile and overall: buildings compared, median and 90th-percentile top error, buildings
more than 2 m off, measured roof shapes, tiered buildings, tree crowns, raised structures no footprint covers, footprints
the survey does not see, footprints outside the survey), reports/quality-map.png (tiles coloured by the 90th-percentile
top error) and reports/quality.md (the worst tiles and buildings first). A building's top is compared with the survey's
top over the part of its roof clear of foliage (f6_lidar.py roof_top_m); footprints mostly under trees, and footprints
outside the survey (no returns over most of them), are counted apart and compared with nothing."""
import json
import sys
from pathlib import Path

import numpy as np

sys.dont_write_bytecode = True
from common import WS, tile_ij, TILE, write_json


def main():
    folder = Path(sys.argv[1])
    rows = []
    worst = []
    totals = {'buildings_compared': 0, 'over_2m_low': 0, 'over_2m_high': 0, 'trees': 0, 'unmapped_structures': 0, 'unmapped_structure_m2': 0., 'not_seen': 0, 'no_survey': 0, 'under_trees': 0, 'tiered': 0}
    shapes = {}
    errors = []
    for p in sorted(folder.glob('*.json')):
        doc = json.loads(p.read_text())
        s = doc['summary']
        rows.append(s)
        for k in totals:
            totals[k] += s.get(k) or 0
        for k, v in (s.get('roof_shapes') or {}).items():
            shapes[k] = shapes.get(k, 0) + v
        for b in doc.get('buildings', []):
            if b.get('top_error_m') is not None:
                errors.append(b['top_error_m'])
                if abs(b['top_error_m']) > 4:
                    worst.append((abs(b['top_error_m']), s['tile'], b['id'], b['top_error_m'], b.get('model_roof'), b.get('shape')))
    err = np.array(errors) if errors else np.zeros(0)
    overall = {**totals, 'tiles': len(rows), 'roof_shapes': dict(sorted(shapes.items())),
               'top_error_median_m': round(float(np.median(err)), 2) if len(err) else None,
               'top_error_abs_p90_m': round(float(np.percentile(np.abs(err), 90)), 2) if len(err) else None,
               'within_1m_share': round(float((np.abs(err) <= 1).mean()), 3) if len(err) else None}
    out = WS / 'reports'
    write_json(out / 'quality.json', {'schema': 'citybuild-quality/1', 'overall': overall, 'tiles': rows,
                                      'worst_buildings': [{'tile': t, 'id': i, 'top_error_m': e, 'model_roof': m, 'lidar_roof': l} for _, t, i, e, m, l in sorted(worst, reverse=True)[:200]]}, True)
    try:
        import matplotlib
        matplotlib.use('Agg')
        import matplotlib.pyplot as plt
        from matplotlib.patches import Rectangle
        fig, ax = plt.subplots(figsize=(9, 9))
        vals = [r.get('top_error_abs_p90_m') for r in rows if r.get('top_error_abs_p90_m') is not None]
        vmax = max(4., float(np.percentile(vals, 95))) if vals else 4.
        cmap = plt.get_cmap('viridis')
        for r in rows:
            i, j = tile_ij(r['tile'])
            v = r.get('top_error_abs_p90_m')
            ax.add_patch(Rectangle((i * TILE, j * TILE), TILE, TILE, color=cmap(min(v / vmax, 1.)) if v is not None else (.8, .8, .8)))
        ax.autoscale_view(); ax.set_aspect('equal')
        ax.set_title(f'90th percentile |model top - lidar top| per tile (0 to {vmax:.1f} m); grey: no generated buildings')
        fig.colorbar(plt.cm.ScalarMappable(norm=plt.Normalize(0, vmax), cmap=cmap), ax=ax, shrink=.7, label='metres')
        fig.savefig(out / 'quality-map.png', dpi=90, bbox_inches='tight')
    except Exception as e:  # a map is a convenience; the JSON is the report
        print('map skipped:', e)
    lines = ['# Quality against the lidar survey', '', f"Tiles: {overall['tiles']}; buildings compared: {overall['buildings_compared']}; "
             f"median top error {overall['top_error_median_m']} m; 90th percentile {overall['top_error_abs_p90_m']} m; within 1 m: {overall['within_1m_share']}.",
             f"Measured roof shapes: {overall['roof_shapes']}; tiered buildings: {overall['tiered']}; tree crowns: {overall['trees']}.",
             f"Raised structures no footprint covers: {overall['unmapped_structures']} ({overall['unmapped_structure_m2']:.0f} m2); footprints the survey does not see: {overall['not_seen']}; mostly under trees (not compared): {overall['under_trees']}; outside the survey: {overall['no_survey']}.",
             '', '## Tiles with the largest errors', '', '| tile | buildings | p90 m | >2 m low | >2 m high | unmapped | outside the survey |', '|---|---|---|---|---|---|---|']
    for r in sorted(rows, key=lambda r: -(r.get('top_error_abs_p90_m') or 0))[:25]:
        lines.append(f"| {r['tile']} | {r['buildings_compared']} | {r.get('top_error_abs_p90_m')} | {r.get('over_2m_low')} | {r.get('over_2m_high')} | {r.get('unmapped_structures')} | {r.get('no_survey', 0)} |")
    (out / 'quality.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print('QUALITY', json.dumps(overall), flush=True)


if __name__ == '__main__':
    main()

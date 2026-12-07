"""Validation for an OpenBuild landmark package (citybuild-landmark-validation/1): the per-mesh checks of
landmark_validate.py (degenerate faces, opposed normals, UVs, non-finite values, non-identity nodes, vertices outside
the package's own cut), plus each file's hash and triangle count against landmark.json, and the road fragment against
the walking surfaces. Writes <package>/validation.json; never edits landmark.json.

    python -B citybuild/engine/openbuild/validate.py <workspace>/landmarks/<id>
"""
import sys, json, gzip, time, importlib.util
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import ROOT, CODE
spec = importlib.util.spec_from_file_location('landmark_validate', CODE / 'landmark_validate.py')
lv = importlib.util.module_from_spec(spec); spec.loader.exec_module(lv)
from shapely.geometry import shape

def main(folder):
    start = time.perf_counter(); folder = Path(folder).resolve()
    m = lv.read(folder / 'landmark.json'); origin = m['position_enu_m']
    cut = shape(lv.read(folder / 'cut.geojson')['features'][0]['geometry'])
    results, failures, surface = {}, [], None
    for role, record in m['files'].items():
        r, ss = lv.measure(folder / record['file'], origin, cut); results[role] = r
        if role == 'surfaces_collision': surface = ss
        for k in ('degenerate_faces', 'opposed_normals', 'invalid_uv', 'nonfinite_values', 'outside_reservation_vertices', 'protected_vertices', 'nonidentity_nodes'):
            if r[k]: failures.append(f'{role}: {k}={r[k]}')
        if r['sha256'] != record['sha256'] or r['triangles'] != record['triangles']: failures.append(role + ': manifest mismatch')
    roads = lv.read(folder / 'roads.json.gz').get('roads', []) if (folder / 'roads.json.gz').exists() else []
    c = lv.contacts(surface, roads) if roads and surface else {'sample_count': 0, 'note': 'no road fragment'}
    if c.get('missing_surface_count'): failures.append('Road fragment leaves collision surface')
    if c.get('height_errors_over_5cm'): failures.append('Road fragment height differs from collision by >0.05 m')
    result = {'schema': 'citybuild-landmark-validation/1', 'tool': 'citybuild/engine/openbuild/validate.py', 'geometry': results, 'road_surface_check': c,
              'reservation': 'the package cut.geojson', 'failures': failures,
              'certification': 'Geometry validation of a deterministic OpenBuild package; not visual approval.', 'seconds': round(time.perf_counter() - start, 3)}
    (folder / 'validation.json').write_text(json.dumps(result, indent=2), encoding='utf8')
    print(json.dumps({'package': folder.name, 'failures': failures, 'roles': {k: v['triangles'] for k, v in results.items()}, 'seconds': result['seconds']}, indent=2))
    return 1 if failures else 0

if __name__ == '__main__': sys.exit(main(sys.argv[1]))

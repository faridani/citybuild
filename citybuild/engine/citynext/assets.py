"""CC0 render assets from Poly Haven (https://polyhaven.com, licence: CC0), fetched through its public API.

    python -B assets.py            surface textures into <workspace>/textures, models into <workspace>/downloads/polyhaven

Nothing third-party ships with citybuild: these files are downloaded once per workspace, checked against the MD5
digests the API publishes, and cached with receipts like every other source (common.fetch)."""
import hashlib, json, sys
from common import *

API = 'https://api.polyhaven.com/files/'
# Surface maps the renderers use (render.py: asphalt, concrete/stucco, lawn, earth) and the broadleaf street tree the
# instance library converts in Blender (library.py).
TEXTURES_WANTED = {'asphalt_02': 'Diffuse', 'white_stucco_02': 'Diffuse', 'leafy_grass': 'Diffuse', 'grass_ground': 'Diffuse'}
MAPS = {'Diffuse': 'diff', 'nor_gl': 'nor_gl', 'Rough': 'rough'}
MODELS = ['tree_small_02']
RESOLUTION = '2k'


def md5(path): return hashlib.md5(Path(path).read_bytes()).hexdigest()


def get(url, path, digest=None):
    path = Path(path)
    if not (path.exists() and digest and md5(path) == digest):
        fetch(url, path)
    if digest and md5(path) != digest:
        raise RuntimeError(f'MD5 mismatch for {path.name}')
    return path


def textures():
    TEXTURES.mkdir(parents=True, exist_ok=True)
    manifest = {}
    for asset in TEXTURES_WANTED:
        files = read_json(fetch(API + asset, POLYHAVEN / f'{asset}-files.json'))
        for key, short in MAPS.items():
            entry = files[key][RESOLUTION]['png']
            path = get(entry['url'], TEXTURES / f'{asset}_{short}_{RESOLUTION}.png', entry.get('md5'))
            manifest[path.name] = {'asset': asset, 'url': entry['url'], 'md5': entry.get('md5'), 'licence': 'CC0 1.0 (Poly Haven)'}
    write_json(TEXTURES / 'manifest.json', manifest, True)
    print('TEXTURES', len(manifest), flush=True)


def models():
    for asset in MODELS:
        files = read_json(fetch(API + asset, POLYHAVEN / f'{asset}-files.json'))
        entry = files['fbx'][RESOLUTION]['fbx']
        folder = POLYHAVEN / asset
        get(entry['url'], folder / f'{asset}_{RESOLUTION}.fbx', entry.get('md5'))
        for rel, inc in entry.get('include', {}).items():
            get(inc['url'], folder / rel, inc.get('md5'))
        print('MODEL', asset, 1 + len(entry.get('include', {})), 'files', flush=True)


if __name__ == '__main__':
    what = sys.argv[1:] or ['textures', 'models']
    if 'textures' in what:
        textures()
    if 'models' in what:
        models()

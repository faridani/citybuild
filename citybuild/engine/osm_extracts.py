"""Geofabrik OpenStreetMap extracts (.osm.pbf; OpenStreetMap data, ODbL), downloaded once and checked by SHA-256.

Shared by region mode (regional/osm_extract.py: roads and trails per chunk) and interiors (interiors/osm_local.py:
indoor mapping per tile). Each extract is kept in the workspace's downloads/osm-extract folder (a role a workspace may
map to a folder it shares with others) beside a receipt with its address, final address, size, Last-Modified and
SHA-256; a later run reuses it after checking the SHA-256."""
import datetime
import hashlib
import os
import time
import urllib.request

from world import read_json, rel, write_json

LICENCE = 'ODbL 1.0 (OpenStreetMap contributors), extract by Geofabrik'


def file_sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 22), b''):
            h.update(block)
    return h.hexdigest()


def download(url, store, ua):
    """The extract at url, downloaded once into store (streamed); a later run reuses it after checking its SHA-256.
    Returns its path and its receipt."""
    name = url.rsplit('/', 1)[-1]
    path, receipt = store / name, store / (name + '.request.json')
    if path.exists() and receipt.exists():
        r = read_json(receipt)
        if r.get('url') == url and r.get('sha256') == file_sha(path):
            return path, r
        raise RuntimeError(f'{name} does not match its receipt; delete both to download it again')
    store.mkdir(parents=True, exist_ok=True)
    tmp = store / (name + '.part')
    for attempt in range(5):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': ua})
            with urllib.request.urlopen(req, timeout=600) as resp, open(tmp, 'wb') as f:
                final, last, length = resp.geturl(), resp.headers.get('Last-Modified'), resp.headers.get('Content-Length')
                h, n = hashlib.sha256(), 0
                for block in iter(lambda: resp.read(1 << 22), b''):
                    f.write(block); h.update(block); n += len(block)
            if length is not None and int(length) != n:
                raise IOError(f'{n:,} of {int(length):,} bytes')
            break
        except Exception as exc:
            print(f'RETRY {attempt + 1}/5 {name}: {exc}', flush=True)
            if attempt == 4:
                raise
            time.sleep(30 * 2 ** attempt)
    os.replace(tmp, path)
    r = {'url': url, 'final_url': final, 'bytes': n, 'sha256': h.hexdigest(), 'last_modified': last, 'licence': LICENCE,
         'fetched_utc': datetime.datetime.now(datetime.timezone.utc).isoformat()}
    write_json(receipt, r, True)
    print(f'FETCH {rel(path)} {n:,} bytes', flush=True)
    return path, r


def local(path):
    """A receipt for an extract file given by path (not downloaded by citybuild): its name, size and SHA-256."""
    return {'url': None, 'final_url': path.name, 'bytes': path.stat().st_size, 'sha256': file_sha(path), 'last_modified': None,
            'licence': LICENCE, 'fetched_utc': None}

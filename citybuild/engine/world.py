"""World conventions, workspace layout and deterministic I/O shared by every citybuild engine.

The engines (citynext, openbuild, streetlib) run as plain scripts with their own folder on sys.path, as they were
written. Each engine's common.py imports this module, so every path and every geographic constant comes from one
place: the workspace's citybuild.json (written by `citybuild init`) and two environment variables:

  CITYBUILD_WORKSPACE   the workspace folder (default: the current directory)
  CITYBUILD_BLENDER     the Blender executable used for renders and Blender-side builds

Coordinates are local linear metres: east = (lon - origin_lon) * east_m_per_degree,
north = (lat - origin_lat) * north_m_per_degree, up = elevation - vertical_datum_m. Tiles are tile_m squares named
e[p|m]DDD_n[p|m]DDD by their floor index; the origin is a tile corner.
"""
from pathlib import Path
import datetime, gzip, hashlib, json, math, os, re, time, urllib.parse, urllib.request

WS = Path(os.environ.get('CITYBUILD_WORKSPACE') or '.').resolve()
ROOT = WS


def _load_config():
    path = WS / 'citybuild.json'
    if path.exists():
        return json.loads(path.read_text(encoding='utf-8'))
    return {}


CONFIG = _load_config()
WORLD = CONFIG.get('world', {})

# Workspace layout. Everything a run writes stays under the workspace, or under a folder the config's "paths" maps
# one of these roles to (to work on data laid out elsewhere, e.g. an existing project tree, without copying it):
#   "paths": {"city": "/data/next", "data": "/data/city", "library": ..., "street-library": ..., "textures": ...,
#             "landmarks": ..., "downloads/city": ..., "downloads/lidar": ..., "downloads/polyhaven": ..., "survey": ...}
PATHS = {k: Path(os.path.expanduser(v)) for k, v in CONFIG.get('paths', {}).items()}


def _role(name):
    return PATHS.get(name, WS / name)


RAW = _role('downloads/city')
if os.environ.get('CITY_SNAPSHOT'):
    snapshot = os.environ['CITY_SNAPSHOT']
    if not re.fullmatch(r'[A-Za-z0-9_-]+', snapshot):
        raise ValueError('CITY_SNAPSHOT must be a simple name')
    RAW = RAW / 'Snapshots' / snapshot
LIDAR_CACHE = _role('downloads/lidar')
POLYHAVEN = _role('downloads/polyhaven')
DATA = _role('data')
NEXT = _role('city')         # tile packages plus Kit/, Evidence/, Logs/, Data/Lidar/, .cache/
ART = NEXT
LIBRARY = _role('library')       # instance library (street furniture, trees, signs) used by tile instances
STREETLIB = _role('street-library')   # detailed vehicles, trees, transit and furniture for renders and surveys
LANDMARKS = _role('landmarks')   # landmark packages (OpenBuild output installed here is cut out of generated tiles)
TEXTURES = _role('textures')     # CC0 surface maps for renders
REPORTS = WS / 'reports'
TMP = WS / 'tmp'

# Geographic constants (San Francisco's by default, so data made before citybuild still lines up).
LAT = float(WORLD.get('origin_lat', 37.7596))
LON = float(WORLD.get('origin_lon', -122.4269))
EAST = float(WORLD.get('east_m_per_degree', 88020.0))
NORTH = float(WORLD.get('north_m_per_degree', 111000.0))
DATUM = float(WORLD.get('vertical_datum_m', 20.0))
TILE = int(WORLD.get('tile_m', 500))
BOUNDS = tuple(int(v) for v in WORLD.get('bounds_m', (-8500, -6000, 7500, 8500)))
SERVICE = CONFIG.get('sources', {}).get('elevation', {}).get(
    'service', 'https://elevation.nationalmap.gov/arcgis/rest/services/3DEPElevation/ImageServer')
UA = 'citybuild/0.1 (open-data city model builder; cached single-client requests)'

# Optional protected square [-P, P] x [-P, P] around the origin: a hand-made world that generated geometry must stay
# out of, joined to the city through LEGACY_TERRAIN's 5 m elevation grid. Off (0) unless a city config asks for it.
PROT = float(WORLD.get('protected_square_m', 0) or 0)
LEGACY_TERRAIN = (WS / WORLD['legacy_terrain']) if WORLD.get('legacy_terrain') else None
LEGACY_OSM = (WS / WORLD['legacy_osm']) if WORLD.get('legacy_osm') else None
LEGACY_TILES = WS / 'legacy-tiles'

BLENDER = os.environ.get('CITYBUILD_BLENDER') or CONFIG.get('blender') or 'blender'


def rel(path):
    """A path as receipts record it: relative to the workspace, '<role>/...' inside a folder the config maps a role to,
    otherwise absolute. absolute() reads it back."""
    path = Path(path).resolve()
    try:
        return path.relative_to(WS).as_posix()
    except ValueError:
        pass
    for role, root in sorted(PATHS.items(), key=lambda kv: -len(str(kv[1]))):
        try:
            return (role + '/' + path.relative_to(root.resolve()).as_posix()).rstrip('/')
        except ValueError:
            continue
    return path.as_posix()


# Packages made by the tools citybuild grew out of record paths in that project's folder layout; read them through the
# matching workspace roles.
LEGACY_LAYOUT = [('ArtSource/City/Next/', 'city'), ('ArtSource/Landmarks/', 'landmarks'), ('ArtSource/CityLibrary/', 'street-library'),
                 ('ArtSource/City/Library/', 'library'), ('ArtSource/SurfaceDetail/', 'textures'), ('ArtSource/PolyHaven/', 'downloads/polyhaven'),
                 ('Data/City/', 'data'), ('Tools/Downloads/City/', 'downloads/city')]


def absolute(recorded):
    """The path a rel() string names (or a path recorded in the older project layout, see LEGACY_LAYOUT)."""
    recorded = str(recorded)
    if Path(recorded).is_absolute():
        return Path(recorded)
    for role in sorted(PATHS, key=len, reverse=True):
        if recorded == role or recorded.startswith(role + '/'):
            return PATHS[role] / recorded[len(role) + 1:]
    path = WS / recorded
    if not path.exists():
        for prefix, role in LEGACY_LAYOUT:
            if recorded.startswith(prefix):
                return _role(role) / recorded[len(prefix):]
    return path


def protected_box():
    """The protected square as a shapely polygon (empty when there is none)."""
    from shapely.geometry import Polygon, box
    return box(-PROT, -PROT, PROT, PROT) if PROT > 0 else Polygon()


def sha_or_none(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest() if path and Path(path).exists() else None


def xy(lon, lat): return ((lon - LON) * EAST, (lat - LAT) * NORTH)
def ll(x, y): return (LON + x / EAST, LAT + y / NORTH)
def tile_id(i, j): return f'e{"p" if i >= 0 else "m"}{abs(i):03d}_n{"p" if j >= 0 else "m"}{abs(j):03d}'


def tile_ij(name):
    a, b = name.split('_')
    return (int(a[2:]) * (1 if a[1] == 'p' else -1), int(b[2:]) * (1 if b[1] == 'p' else -1))


def tile_at(lat, lon):
    x, y = xy(lon, lat)
    return tile_id(math.floor(x / TILE), math.floor(y / TILE))


def pilot():
    """A small default tile set: the tiles around the origin plus the config's sample places."""
    out = {tile_id(i, j) for i in range(-3, 3) for j in range(-3, 3) if math.hypot((i + .5) * TILE, (j + .5) * TILE) <= 1250}
    for place in CONFIG.get('sample_places', []):
        out.add(tile_at(place['lat'], place['lon']))
    return sorted(out)


def dumps(obj, pretty=False):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, sort_keys=True, indent=2 if pretty else None,
                      separators=None if pretty else (',', ':'))


def output_path(path):
    """Writes stay inside the workspace or a folder its config maps a role to (symlinks resolved on both sides)."""
    path = Path(path).resolve()
    for root in [WS] + [p.resolve() for p in PATHS.values()]:
        if path == root or root in path.parents:
            return path
    raise ValueError('citybuild write outside the workspace: ' + str(path))


def write_json(path, obj, pretty=False):
    path = output_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = dumps(obj, pretty).encode('utf-8')
    if path.suffix == '.gz':
        data = gzip.compress(data, compresslevel=6, mtime=0)
    if path.exists() and path.read_bytes() == data:
        return
    tmp = path.with_suffix(path.suffix + f'.{os.getpid()}.part')
    tmp.write_bytes(data)
    os.replace(tmp, path)


def read_json(path):
    path = Path(path)
    data = path.read_bytes()
    if path.suffix == '.gz':
        data = gzip.decompress(data)
    return json.loads(data)


def sha(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()


_last = 0.
# Requests at a time to one host, across every citybuild process of this user on the machine (host_slot): the USGS
# ArcGIS services answer 502 or 504 when ten or so come at once from one address. sources.fetch_slots in the config
# ({"host": n}) or CITYBUILD_FETCH_SLOTS ("host=n,host=n") change them; other hosts are not capped; Overpass has its own
# (overpass_slot).
HOST_SLOTS = {'elevation.nationalmap.gov': 4, 'hydro.nationalmap.gov': 4, 'lfps.usgs.gov': 4, 'epqs.nationalmap.gov': 2}
# A server that is busy or briefly down (these codes, a timeout, a dropped connection) gets at least 8 tries, waiting
# BACKOFF_S[0] seconds doubling to BACKOFF_S[1], each wait scaled by a random 0.5 to 1.5 so many workers do not come
# back together (or as long as a Retry-After asks, up to 10 minutes); other errors keep the caller's retries and short
# waits.
TRANSIENT = (429, 500, 502, 503, 504)
BACKOFF_S = (20., 300.)


class _slots:
    """One of n machine-wide slots, held by an OS lock on one of n files in the temporary folder (the lock goes with a
    process that dies)."""

    def __init__(self, folder, n):
        self.folder, self.n, self.f = folder, max(1, int(n)), None

    @staticmethod
    def _lock(f, on):
        f.seek(0)
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK if on else msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(f.fileno(), (fcntl.LOCK_EX | fcntl.LOCK_NB) if on else fcntl.LOCK_UN)

    def __enter__(self):
        import tempfile
        folder = Path(tempfile.gettempdir()) / self.folder
        folder.mkdir(parents=True, exist_ok=True)
        while True:
            for k in range(self.n):
                f = open(folder / f'slot-{k}.lock', 'a+b')
                try:
                    self._lock(f, True)
                    self.f = f
                    return self
                except OSError:
                    f.close()
            time.sleep(2)

    def __exit__(self, *exc):
        try:
            self._lock(self.f, False)
        finally:
            self.f.close()


class overpass_slot(_slots):
    """One of the machine's slots for a request to a public Overpass server: at most sources.osm.overpass_slots (default
    1; CITYBUILD_OVERPASS_SLOTS overrides) at a time across every citybuild process of this user. The public servers
    allow about two requests at a time per address, and a home connection is one address for every machine behind it."""

    def __init__(self):
        try:
            n = int(os.environ.get('CITYBUILD_OVERPASS_SLOTS') or CONFIG.get('sources', {}).get('osm', {}).get('overpass_slots', 1))
        except ValueError:
            n = 1
        super().__init__('citybuild-overpass', n)


def host_slots(host):
    """How many requests at a time this machine sends to a host (HOST_SLOTS, the config's sources.fetch_slots,
    CITYBUILD_FETCH_SLOTS); None for no cap."""
    caps = {**HOST_SLOTS, **CONFIG.get('sources', {}).get('fetch_slots', {})}
    for item in (os.environ.get('CITYBUILD_FETCH_SLOTS') or '').split(','):
        if '=' in item:
            h, _, n = item.partition('=')
            try:
                caps[h.strip().lower()] = int(n)
            except ValueError:
                pass
    n = caps.get(host.lower())
    return max(1, int(n)) if n else None


class host_slot(_slots):
    """One of the machine's slots for a request to a capped host (host_slots)."""

    def __init__(self, host, n):
        super().__init__(str(Path('citybuild-slots') / re.sub(r'[^a-z0-9.-]', '_', host.lower())), n)


def transient(exc):
    """A server busy or briefly down: an HTTP status in TRANSIENT, a timeout or a dropped connection (not a 4xx)."""
    import socket
    import urllib.error
    if isinstance(exc, urllib.error.HTTPError):
        return exc.code in TRANSIENT
    return isinstance(exc, (urllib.error.URLError, TimeoutError, socket.timeout, ConnectionError))


def _overpass(url):
    return 'overpass' in urllib.parse.urlparse(url).netloc or url == CONFIG.get('sources', {}).get('osm', {}).get('overpass')


def fetch(url, path, body=None, retries=5, wait_cap=None, timeout=300):
    """An atomic payload plus checksum receipt is the cache unit. No partial reuse; a changed cache is an error.
    Requests to an Overpass server wait for a machine-wide slot (overpass_slot) and back off for minutes, not seconds;
    requests to a capped host (host_slots: the USGS services) wait for one of its slots; a busy server (transient) gets
    at least 8 tries with long, jittered waits (BACKOFF_S). wait_cap caps each wait between tries (seconds) and timeout
    each request."""
    global _last
    import contextlib
    import random
    path = Path(path)
    receipt = path.with_suffix(path.suffix + '.request.json')
    request_hash = hashlib.sha256((url + '\n' + (body.decode() if body else '')).encode()).hexdigest()
    if path.exists() and receipt.exists():
        r = read_json(receipt)
        if r.get('request_sha256') == request_hash and r.get('sha256') == sha(path):
            return path
        raise RuntimeError(f'Cache changed: {path.name}; use a new CITY_SNAPSHOT rather than silently replacing a snapshot')
    path.parent.mkdir(parents=True, exist_ok=True)
    busy = _overpass(url)
    host = urllib.parse.urlparse(url).netloc.lower()
    cap = None if busy else host_slots(host)
    attempt = 0
    while True:
        time.sleep(max(0, 1.15 - (time.monotonic() - _last)))
        _last = time.monotonic()
        try:
            req = urllib.request.Request(url, data=body, headers={'User-Agent': UA, 'Accept-Encoding': 'identity'})
            with overpass_slot() if busy else host_slot(host, cap) if cap else contextlib.nullcontext():
                with urllib.request.urlopen(req, timeout=timeout) as response:
                    data = response.read()
                    headers = dict(response.headers)
            if path.suffix == '.json':
                obj = json.loads(data)
                if isinstance(obj, dict) and ('error' in obj or 'remark' in obj):
                    raise RuntimeError(str(obj)[:500])
            tmp = path.with_suffix(path.suffix + '.part')
            tmp.write_bytes(data)
            os.replace(tmp, path)
            write_json(receipt, {'url': url, 'body': body.decode() if body else None, 'request_sha256': request_hash,
                                 'sha256': sha(path), 'bytes': len(data),
                                 'fetched_utc': datetime.datetime.now(datetime.timezone.utc).isoformat(),
                                 'etag': headers.get('ETag'), 'last_modified': headers.get('Last-Modified')}, True)
            print(f'FETCH {rel(path)} {len(data):,} bytes', flush=True)
            return path
        except Exception as exc:
            slow = transient(exc) and not busy
            budget = max(retries, 8) if slow else retries
            attempt += 1
            print(f'RETRY {attempt}/{budget} {path.name}: {exc}', flush=True)
            if attempt >= budget:
                raise
            if busy:
                wait = min(300, 30 * 2 ** (attempt - 1))
            elif slow:
                wait = min(BACKOFF_S[1], BACKOFF_S[0] * 2 ** (attempt - 1)) * random.uniform(.5, 1.5)
                after = str(getattr(getattr(exc, 'headers', None) or {}, 'get', lambda k: None)('Retry-After') or '')
                if after.isdigit():
                    wait = max(wait, min(600., float(after)))
            else:
                wait = min(45, 3 * 2 ** (attempt - 1))
            time.sleep(min(wait, wait_cap) if wait_cap is not None else wait)


def query(url, params): return url + '?' + urllib.parse.urlencode(params)

"""Roof colours from public-domain aerial orthoimagery (USGS The National Map "NAIP Plus": NAIP and high-resolution
orthoimagery). Only a colour per roof leaves this module: the median of the roof's sunlit, non-foliage pixels, snapped
to a small palette of restrained roof swatches. No image pixel goes into a texture or a mesh.

Images are fetched per box with the ArcGIS ImageServer exportImage call in EPSG:4326, which is linear in the city's
local metres (world.py), with adjustAspectRatio=false: by default the service widens the latitude span until degree
pixels are square (26% more than asked at San Francisco's latitude), which put every roof's sample off north-south by
up to an eighth of the box. Images are cached with receipts under a name that carries a hash of the request, so an
image fetched with other parameters is never reused."""
import hashlib
import io
import json
import time
import urllib.parse
import urllib.request

import numpy as np

AGENT = 'citybuild/0.2 (open-data city model builder; cached single-client requests)'
# Restrained roof swatches (sRGB 0-255): name, colour.
SWATCHES = [('light grey', (182, 182, 178)), ('mid grey', (138, 138, 134)), ('dark grey', (96, 96, 94)), ('charcoal', (62, 62, 62)),
            ('off-white', (214, 210, 200)), ('tan', (178, 160, 130)), ('terracotta', (150, 84, 62)), ('brown', (112, 84, 66)),
            ('dark brown', (78, 60, 50)), ('copper green', (96, 124, 112)), ('blue grey', (104, 116, 128)), ('sand', (196, 180, 150))]


def linear(c):
    c = np.asarray(c, float) / 255.
    return np.where(c <= .04045, c / 12.92, ((c + .055) / 1.055) ** 2.4)


def lab(rgb):
    """CIE Lab of sRGB 0-255 colours (N x 3), D65."""
    lin = linear(rgb)
    M = np.array([[.4124, .3576, .1805], [.2126, .7152, .0722], [.0193, .1192, .9505]])
    xyz = lin @ M.T / np.array([.95047, 1., 1.08883])
    f = np.where(xyz > .008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return np.column_stack([116 * f[:, 1] - 16, 500 * (f[:, 0] - f[:, 1]), 200 * (f[:, 1] - f[:, 2])])


SWATCH_LAB = lab(np.array([c for _, c in SWATCHES]))


def swatch(rgb):
    return int(np.argmin(np.linalg.norm(SWATCH_LAB - lab(np.asarray(rgb, float)[None])[0], axis=1)))


def palette_entries(prefix='roof_aerial'):
    """Material name -> (linear colour, roughness) for the swatches, for a renderer palette."""
    return {f'{prefix}_{k}': ([round(float(v), 4) for v in linear(c)], .9) for k, (_, c) in enumerate(SWATCHES)}


class Imagery:
    def __init__(self, service, cache, lat, lon, east, north):
        self.service = service.rstrip('/')
        self.cache = cache
        self.lat, self.lon, self.east, self.north = lat, lon, east, north

    def image(self, box, res, name):
        """(RGB array rows top->bottom, box) over box (local metres) at res metres per pixel, cached as <name>.png."""
        from PIL import Image
        x0, y0, x1, y1 = box
        w = max(1, int(round((x1 - x0) / res))); h = max(1, int(round((y1 - y0) / res)))
        if w > 4000 or h > 4000:
            raise ValueError('image larger than the service allows (4000 px); use a coarser res or a smaller box')
        self.cache.mkdir(parents=True, exist_ok=True)
        q = {'bbox': f'{self.lon + x0 / self.east},{self.lat + y0 / self.north},{self.lon + x1 / self.east},{self.lat + y1 / self.north}',
             'bboxSR': 4326, 'imageSR': 4326, 'size': f'{w},{h}', 'format': 'png', 'adjustAspectRatio': 'false', 'f': 'image'}
        url = self.service + '/exportImage?' + urllib.parse.urlencode(q)
        path = self.cache / f'{name}-{hashlib.sha256(url.encode()).hexdigest()[:10]}.png'
        if not path.exists():
            last = None
            for k in range(5):
                try:
                    time.sleep(.3)
                    with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': AGENT}), timeout=180) as r:
                        data = r.read()
                    Image.open(io.BytesIO(data)).verify()
                    path.write_bytes(data)
                    with (self.cache / 'receipts.jsonl').open('a', encoding='utf-8') as f:
                        f.write(json.dumps({'url': url, 'file': path.name, 'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data),
                                            'fetched': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}) + '\n')
                    break
                except Exception as e:  # network or a service error page: retry with backoff
                    last = e
                    time.sleep(3 * 2 ** k)
            else:
                raise RuntimeError(f'aerial image fetch failed: {last}')
        im = np.asarray(Image.open(path).convert('RGB'), np.uint8)
        return im, (x0, y0, x1, y1)

    @staticmethod
    def roof_colour(im, box, polygon, shrink=1.):
        """Median sRGB of a roof's sunlit, non-foliage pixels inside polygon shrunk by `shrink` metres, with the pixel
        count; None when fewer than 12 usable pixels remain."""
        import shapely
        x0, y0, x1, y1 = box
        h, w, _ = im.shape
        g = polygon.buffer(-shrink) if polygon.area > 40 else polygon
        if g.is_empty:
            return None
        bx0, by0, bx1, by1 = g.bounds
        c0 = max(0, int((bx0 - x0) / (x1 - x0) * w)); c1 = min(w, int((bx1 - x0) / (x1 - x0) * w) + 1)
        r0 = max(0, int((y1 - by1) / (y1 - y0) * h)); r1 = min(h, int((y1 - by0) / (y1 - y0) * h) + 1)
        if c1 <= c0 or r1 <= r0:
            return None
        cols = np.arange(c0, c1); rows = np.arange(r0, r1)
        px = x0 + (cols + .5) * (x1 - x0) / w; py = y1 - (rows + .5) * (y1 - y0) / h
        X, Y = np.meshgrid(px, py)
        inside = shapely.contains_xy(g, X, Y)
        rgb = im[r0:r1, c0:c1][inside].astype(float)
        if len(rgb) < 12:
            return None
        v = rgb.max(axis=1); green = (rgb[:, 1] > rgb[:, 0] * 1.08) & (rgb[:, 1] > rgb[:, 2] * 1.04)
        use = (v > 55) & ~green
        if use.sum() < 12:
            return None
        return [int(round(float(c))) for c in np.median(rgb[use], axis=0)], int(use.sum())

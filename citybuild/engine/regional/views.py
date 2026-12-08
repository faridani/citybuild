"""Which of the region's configured views a review render of some chunks can show. No Blender here, so the tests can
use it: a view is rendered when its camera and its target both lie on the chunks loaded, so a render of Tahoe's chunks
leaves Yosemite's views out instead of aiming a camera at empty space."""


def enu(lat, lon, frame):
    """East and north metres in the city frame (origin latitude, origin longitude, east and north metres a degree)."""
    lat0, lon0, east, north = frame
    return (lon - lon0) * east, (lat - lat0) * north


def on(boxes, x, y):
    return any(x0 <= x < x1 and y0 <= y < y1 for x0, y0, x1, y1 in boxes)


def on_chunks(views, boxes, frame):
    """(views to render, [(name, why)] left out) for chunk bounds [(x0, y0, x1, y1)]."""
    shown, left = [], []
    for v in views:
        off = [what for what, p in (('camera', v['from']), ('target', v['to'])) if not on(boxes, *enu(p[0], p[1], frame))]
        if off:
            left.append((v['name'], ' and '.join(off) + ' not on the chunks given'))
        else:
            shown.append(v)
    return shown, left

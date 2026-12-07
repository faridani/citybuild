"""OSM tags that say a mapped building does not stand in the open, shared by OpenBuild's candidates
(openbuild/candidates.py) and the tile generator's footprints (citynext/reduce.py). Tags only: deterministic.

underground(tags)  location=underground, indoor or underwater, or building=underground; with by_layer (the default)
                   also a negative layer with no positive height or building:levels and no location of its own.
                   OSM also puts some standing buildings at layer -1 (under a street, a parking deck or a freeway), so
                   the tile generator, which would lose them, calls it with by_layer=False.
built(tags)        False for building (or building:part) no, proposed, demolished, destroyed, razed or removed."""
BELOW = ('underground', 'indoor', 'underwater')
GONE = ('no', 'proposed', 'demolished', 'destroyed', 'razed', 'removed')


def number(v):
    try:
        return float(str(v).split(';')[0].lower().replace('m', '').strip())
    except (TypeError, ValueError):
        return None


def underground(tags, by_layer=True):
    """Why OSM puts this building under the ground, or '' when it does not."""
    loc = str(tags.get('location') or '').split(';')[0].strip().lower()
    if loc in BELOW:
        return 'location=' + loc
    if str(tags.get('building') or '').strip().lower() == 'underground':
        return 'building=underground'
    if by_layer and not loc:
        layer = number(tags.get('layer'))
        if layer is not None and layer < 0 and not (number(tags.get('height')) or 0) > 0 and not (number(tags.get('building:levels')) or 0) > 0:
            return f'layer {tags.get("layer")} with no height or levels'
    return ''


def built(tags):
    """False when the outline is mapped as no building or one that is gone or not yet built."""
    kind = tags.get('building:part') if 'building:part' in tags else tags.get('building')
    return str(kind or '').strip().lower() not in GONE

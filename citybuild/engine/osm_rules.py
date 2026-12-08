"""OSM tags that say a mapped building does not stand in the open, shared by OpenBuild's candidates
(openbuild/candidates.py) and the tile generator's footprints (citynext/reduce.py). Tags only: deterministic.

underground(tags)  location=underground, indoor or underwater, or building=underground; with by_layer (the default)
                   also a negative layer with no positive height or building:levels and no location of its own.
                   OSM also puts some standing buildings at layer -1 (under a street, a parking deck or a freeway), so
                   the tile generator, which would lose them, calls it with by_layer=False.
built(tags)        False unless a building or building:part tag says it stands: absent, or no, proposed, demolished,
                   destroyed, razed or removed (building=tower with building:part=no, as on Sutro Tower, is a building
                   that is not a part: it stands).
bridge_part(tags)  True for a bridge's own structure: bridge:support or bridge:structure (piers, pylons), man_made=bridge,
                   tower:type=bridge, or a building:part that starts 2 m or more above the ground (struts and portals
                   between tower legs). The tile generator asks it only inside a configured bridge's corridor, where the
                   bridge is a model of its own (OpenBuild structures)."""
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


def bridge_part(tags):
    """True when the tags describe part of a bridge's own structure (to be asked inside a bridge's corridor only)."""
    if any(k in tags for k in ('bridge:support', 'bridge:structure')) or tags.get('man_made') == 'bridge' or tags.get('tower:type') == 'bridge':
        return True
    return 'building:part' in tags and (number(tags.get('min_height')) or 0) >= 2


def built(tags):
    """True when its building or building:part tag says it stands (neither no nor gone nor not yet built)."""
    return any(k in tags and str(tags[k]).strip().lower() not in GONE for k in ('building', 'building:part'))

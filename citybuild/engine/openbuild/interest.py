"""Which single-outline buildings are interesting enough to become OpenBuild landmarks (`openbuild --interesting`).

A building mapped as one outline is admitted when it covers at least 100 m2 and OSM says at least one of:
  civic      a civic, cultural, religious, school, hospital, transport or hotel building (building, amenity or tourism tag)
  tall       height >= 25 m or building:levels >= 7
  heritage   heritage, architect or architecture tags, or a start_date before 1946
  roof       a dome, onion, pyramid, cone, spire, gambrel or mansard roof, or a tower
  named      a name, on at least 400 m2
Garages, sheds, carports, kiosks, huts, roofs and the like are left out unless they are tall. Tags only: deterministic.

`openbuild --wide` (implies --interesting) also admits, on at least 100 m2 (the garages and the like only when 15 m tall):
  documented   a wikipedia, wikidata, historic or start_date tag (any year)
  midrise      height >= 15 m or building:levels >= 5
  named-small  a name, on at least 150 m2
  commercial   a commercial, office or retail building (or one with a shop or office tag) of at least 1,000 m2
  measured     no tags needed: the survey puts its top at least 15 m above its ground (the workspace's tile data:
               a city survey's height of the footprint, as DataSF's lidar median, or lidar_heights.py's).
`--wide-level 2` and `3` lower those floors (level 1 is --wide):
  level  midrise            measured  named-small  commercial
  1      15 m or 5 levels   15 m      150 m2       1,000 m2
  2      12 m or 4 levels   12 m      100 m2         500 m2
  3      10 m or 3 levels   10 m      100 m2         500 m2"""
CIVIC_BUILDING = {'church', 'cathedral', 'chapel', 'temple', 'mosque', 'synagogue', 'shrine', 'religious', 'monastery', 'civic',
                  'government', 'public', 'school', 'kindergarten', 'university', 'college', 'hospital', 'museum', 'library', 'theatre',
                  'train_station', 'transportation', 'stadium', 'grandstand', 'sports_hall', 'pavilion', 'boathouse', 'lighthouse',
                  'fire_station', 'hotel'}
CIVIC_AMENITY = {'place_of_worship', 'townhall', 'courthouse', 'library', 'theatre', 'cinema', 'arts_centre', 'concert_hall',
                 'fire_station', 'police', 'hospital', 'university', 'college', 'school', 'community_centre', 'marketplace',
                 'bus_station', 'ferry_terminal'}
CIVIC_TOURISM = {'museum', 'hotel', 'gallery', 'attraction'}
ROOFS = {'dome', 'onion', 'pyramidal', 'conical', 'round', 'spire', 'gambrel', 'mansard'}
DULL = {'garage', 'garages', 'shed', 'roof', 'carport', 'hut', 'kiosk', 'construction', 'container', 'toilets', 'parking', 'service',
        'storage_tank', 'greenhouse', 'bunker'}
MIN_AREA_M2, NAMED_AREA_M2, TALL_M, TALL_LEVELS, BEFORE_YEAR = 100, 400, 25, 7, 1946

def number(v):
    try:return float(str(v).split(';')[0].lower().replace('m','').strip())
    except (TypeError,ValueError):return None

def reasons(tags, area_m2):
    """The rules (in the order above) that admit a single outline with these OSM tags; empty when none does."""
    if area_m2<MIN_AREA_M2:return []
    h=number(tags.get('height'));lv=number(tags.get('building:levels'))
    tall=(h is not None and h>=TALL_M) or (lv is not None and lv>=TALL_LEVELS)
    if tags.get('building') in DULL and not tall:return []
    year=number(str(tags.get('start_date',''))[:4])
    out=[]
    if tags.get('building') in CIVIC_BUILDING or tags.get('amenity') in CIVIC_AMENITY or tags.get('tourism') in CIVIC_TOURISM:out.append('civic')
    if tall:out.append('tall')
    if any(k in tags for k in ('heritage','heritage:operator','architect','building:architecture','ref:nrhp')) or (year is not None and year<BEFORE_YEAR):out.append('heritage')
    if tags.get('roof:shape') in ROOFS or 'tower:type' in tags or tags.get('man_made')=='tower':out.append('roof')
    if tags.get('name') and area_m2>=NAMED_AREA_M2:out.append('named')
    return out

COMMERCIAL = {'commercial', 'office', 'retail', 'supermarket', 'department_store', 'mall'}
WIDE_NAMED_M2, MID_M, MID_LEVELS, COMMERCIAL_M2, MEASURED_M = 150, 15, 5, 1000, 15
WIDE_RULES = ('documented', 'midrise', 'named-small', 'commercial', 'measured')
# --wide-level: (midrise height m, midrise levels, measured m, named-small m2, commercial m2); level 1 is --wide.
WIDE_LEVELS = {1: (MID_M, MID_LEVELS, MEASURED_M, WIDE_NAMED_M2, COMMERCIAL_M2), 2: (12, 4, 12, 100, 500), 3: (10, 3, 10, 100, 500)}

def wide_reasons(tags, area_m2, measured_m=None, level=1):
    """The --wide rules (in the order above) that admit a single outline at this --wide-level; measured_m is the survey's
    height of its footprint above its ground, or None where the workspace has none."""
    mid_m,mid_levels,measured_floor,named_m2,commercial_m2=WIDE_LEVELS[level]
    if area_m2<MIN_AREA_M2:return []
    h=number(tags.get('height'));lv=number(tags.get('building:levels'))
    mid=(h is not None and h>=mid_m) or (lv is not None and lv>=mid_levels)
    surveyed=measured_m is not None and measured_m>=measured_floor
    if tags.get('building') in DULL and not (mid or surveyed):return []
    out=[]
    if any(k in tags for k in ('wikipedia','wikidata','historic','start_date')):out.append('documented')
    if mid:out.append('midrise')
    if tags.get('name') and area_m2>=named_m2:out.append('named-small')
    if area_m2>=commercial_m2 and (tags.get('building') in COMMERCIAL or 'shop' in tags or 'office' in tags):out.append('commercial')
    if surveyed:out.append('measured')
    return out

def wide_level(tags, area_m2, measured_m=None, top=1):
    """The lowest --wide-level up to top that admits the outline, with its rules there; (None, []) when none does."""
    for level in range(1,top+1):
        why=wide_reasons(tags,area_m2,measured_m,level)
        if why:return level,why
    return None,[]

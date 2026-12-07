"""Which single-outline buildings are interesting enough to become OpenBuild landmarks (`openbuild --interesting`).

A building mapped as one outline is admitted when it covers at least 100 m2 and OSM says at least one of:
  civic      a civic, cultural, religious, school, hospital, transport or hotel building (building, amenity or tourism tag)
  tall       height >= 25 m or building:levels >= 7
  heritage   heritage, architect or architecture tags, or a start_date before 1946
  roof       a dome, onion, pyramid, cone, spire, gambrel or mansard roof, or a tower
  named      a name, on at least 400 m2
Garages, sheds, carports, kiosks, huts, roofs and the like are left out unless they are tall. Tags only: deterministic."""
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

"""Facts about a landmark from Wikidata (CC0 1.0), read through the building's OSM `wikidata` tag: height, floors,
architectural style, inception, materials, what it is (instance of) and its architects. Responses are cached with
receipts in downloads/wikidata/ (one request per entity, one for the labels). Facts only: no images, no text."""
import hashlib
import json
import re
import time
import urllib.parse
import urllib.request

import common  # noqa: F401  (puts the engine folder on sys.path)
from world import _role

CACHE = _role('downloads/wikidata')
UA = 'citybuild/0.2 (open-data city model builder; https://github.com/faridani/citybuild; cached single-client requests)'
ENTITY = 'https://www.wikidata.org/wiki/Special:EntityData/{q}.json'
LABELS = 'https://www.wikidata.org/w/api.php?action=wbgetentities&ids={ids}&props=labels&languages=en&format=json'
UNITS = {'Q11573': 1., 'Q3710': .3048, 'Q174728': .01, 'Q828224': 1000.}   # metre, foot, centimetre, kilometre
# Style families geometry.py draws, from Wikidata P149 labels and OSM building:architecture values.
STYLES = [('beaux_arts', ('beaux-arts', 'beaux arts', 'beaux_arts')),
          ('gothic', ('gothic',)),
          ('romanesque', ('romanesque', 'mission revival', 'mission_revival', 'spanish colonial', 'spanish_colonial', 'mediterranean revival', 'byzantine', 'moorish')),
          ('art_deco', ('art deco', 'art_deco', 'streamline moderne', 'zigzag moderne', 'moderne')),
          ('classical', ('neoclassic', 'classical', 'renaissance', 'palladian', 'greek revival', 'roman', 'federal', 'georgian', 'baroque')),
          ('victorian', ('victorian', 'queen anne', 'italianate', 'second empire', 'stick style', 'eastlake', 'edwardian')),
          ('modern', ('modern', 'international style', 'brutalis', 'postmodern', 'high-tech', 'contemporary', 'expressionis', 'deconstructiv', 'structural expressionism'))]
MATERIALS = [('granite', 'granite'), ('marble', 'marble'), ('sandstone', 'sandstone'), ('limestone', 'stone'), ('stone', 'stone'), ('brick', 'brick'),
             ('terracotta', 'brick'), ('reinforced concrete', 'concrete'), ('concrete', 'concrete'), ('steel', 'steel'), ('iron', 'steel'),
             ('glass', 'glass'), ('wood', 'wood'), ('timber', 'wood'), ('copper', 'copper'), ('stucco', 'stucco'), ('plaster', 'plaster')]


def _get(url, path):
    if path.exists():
        return json.loads(path.read_text(encoding='utf-8'))
    path.parent.mkdir(parents=True, exist_ok=True)
    last = None
    for k in range(4):
        try:
            time.sleep(.5)
            with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': UA, 'Accept': 'application/json'}), timeout=60) as r:
                data = r.read()
            doc = json.loads(data)
            path.write_bytes(data)
            receipts = CACHE / 'receipts.jsonl'
            with receipts.open('a', encoding='utf-8') as f:
                f.write(json.dumps({'url': url, 'file': path.name, 'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data),
                                    'fetched': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}) + '\n')
            return doc
        except Exception as e:  # network: retry with backoff
            last = e
            time.sleep(2 * 2 ** k)
    raise RuntimeError(f'Wikidata fetch failed: {url}: {last}')


def _values(claims, prop):
    for c in claims.get(prop, []):
        if c.get('rank') == 'deprecated':
            continue
        v = c.get('mainsnak', {}).get('datavalue', {}).get('value')
        if v is not None:
            yield v


def style_family(*labels):
    text = ' '.join(str(x).lower() for x in labels if x)
    for family, words in STYLES:
        if any(w in text for w in words):
            return family
    return None


def material_kind(labels):
    for label in labels:
        for word, kind in MATERIALS:
            if word in str(label).lower():
                return kind
    return None


SEARCH = 'https://www.wikidata.org/w/api.php?action=wbsearchentities&search={q}&language=en&type=item&limit=7&format=json'


def search(name, word):
    """The first Wikidata item whose English label is `name` and whose description mentions `word` (for structures
    OSM does not link, such as a bridge's road ways), or None. Cached like every lookup."""
    key = hashlib.sha256(f'{name}|{word}'.encode()).hexdigest()[:16]
    try:
        doc = _get(SEARCH.format(q=urllib.parse.quote(name)), CACHE / f'search-{key}.json')
    except RuntimeError:
        return None
    for hit in doc.get('search', []):
        if str(hit.get('label', '')).strip().lower() == name.strip().lower() and word in str(hit.get('description', '')).lower():
            return hit.get('id')
    return None


def facts(tags):
    """Facts for an OSM element's wikidata tag, or None (no tag, or the lookup failed)."""
    q = str(tags.get('wikidata', '')).strip()
    if not re.fullmatch(r'Q\d+', q):
        return None
    try:
        doc = _get(ENTITY.format(q=q), CACHE / f'{q}.json')
    except RuntimeError as e:
        return {'qid': q, 'error': str(e)}
    entity = doc.get('entities', {}).get(q)
    if not entity:
        # A redirected item: the document is keyed by the target id.
        entity = next(iter(doc.get('entities', {}).values()), {})
    claims = entity.get('claims', {})
    out = {'qid': q, 'url': f'https://www.wikidata.org/wiki/{q}', 'label': entity.get('labels', {}).get('en', {}).get('value'),
           'licence': 'CC0 1.0 (Wikidata)'}
    for v in _values(claims, 'P2048'):
        unit = str(v.get('unit', '')).rsplit('/', 1)[-1]
        if unit in UNITS:
            out['height_m'] = round(float(v['amount']) * UNITS[unit], 2)
            break
    for v in _values(claims, 'P1101'):
        out['floors'] = int(float(v['amount']))
        break
    for v in _values(claims, 'P571'):
        m = re.match(r'[+-]?(\d{1,4})-', str(v.get('time', '')))
        if m:
            out['inception_year'] = int(m.group(1))
            break
    refs = {prop: [v['id'] for v in _values(claims, prop) if isinstance(v, dict) and 'id' in v] for prop in ('P149', 'P186', 'P31', 'P84', 'P462')}
    ids = sorted({i for v in refs.values() for i in v})
    labels = {}
    if ids:
        key = hashlib.sha256(','.join(ids).encode()).hexdigest()[:16]
        try:
            doc = _get(LABELS.format(ids=urllib.parse.quote('|'.join(ids[:50]))), CACHE / f'labels-{key}.json')
            labels = {i: e.get('labels', {}).get('en', {}).get('value') for i, e in doc.get('entities', {}).items()}
        except RuntimeError:
            labels = {}
    names = {'P149': 'style', 'P186': 'materials', 'P31': 'instance_of', 'P84': 'architects', 'P462': 'colours'}
    for prop, field in names.items():
        values = [labels.get(i) or i for i in refs[prop]]
        if values:
            out[field] = values
    out['style_family'] = style_family(*out.get('style', []))
    out['material_kind'] = material_kind(out.get('materials', []))
    return out

"""Explicit exceptional tiles, never an implicit global cap increase."""
from common import *
def detail_selection():
    """Measured tiles whose facade detail is trimmed to the near budget (config "budget": selected, yard_tiles)."""
    b=CONFIG.get('budget',{});return {'selected':list(b.get('detail_selected',[])),'yard_tiles':list(b.get('yard_tiles',[]))}
def detail_target(name,cost):
    if cost>1500000 and name in detail_selection()['selected']:return 1500000
    if cost>2000000:return 1999500
    return None

def exceptions():
    path=NEXT/'Evidence/budget-exceptions.json';names=read_json(path).get('tiles',[]) if path.exists() else []
    indexed={t['id'] for t in read_json(DATA/'index.json')['tiles']}
    if len(names)!=len(set(names)) or not set(names)<=indexed or (CONFIG.get('budget',{}).get('enforce') and len(names)>int(len(indexed)*CONFIG['budget'].get('exception_fraction',.05))):raise ValueError('Budget exception list must be unique indexed tiles and <=5% of the city')
    return set(names)
def limit(name,exception_tiles=None):
    if exception_tiles is None:exception_tiles=exceptions()
    return 2000000 if name in exception_tiles else 1500000

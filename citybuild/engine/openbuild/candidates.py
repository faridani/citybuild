"""OpenBuild candidates: every OSM building inside the workspace bounds whose massing OSM maps as two or more
building:part shapes, at least one with its own height, min_height, levels or roof shape. Those are the buildings an
OpenBuild package can usefully replace in the generated city; a single outline is better served by the tile generator's
facade kit. Nearest the city origin first.

    python -B candidates.py <out.txt> [--notable] [--interesting]   one "<osm key> <package id> <parts>" per line
                                                                     (CITYBUILD_WORKSPACE set)

--notable adds buildings mapped as a single outline that OSM marks as notable (a wikidata, historic or tourism tag) and
that cover at least 150 m2: with the lidar survey (lidarshape.py) OpenBuild measures their levels and roofs.
--interesting (implies --notable) also adds single outlines that interest.py admits: civic, cultural, religious, school
and hotel buildings, tall ones, heritage, domes and towers, and large named buildings. Each row records why.
Whatever selects it, a building OSM puts under the ground is never a candidate (a station under a plaza: ../osm_rules.py,
location=underground, indoor or underwater, building=underground, or a negative layer with no height or levels), nor is
one mapped as gone or not yet built. Such a building still takes its id, so every other building keeps the id it had.

Also writes <out>.json with the name, part count, area and centre of each, and the buildings a rule selected that were
left out as underground or gone (left_out). Deterministic; reads only the OSM snapshot
index that snapshot.py keeps (it is built here once, before any worker starts)."""
import sys,json,re,math
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
out=Path(sys.argv[1]);out.parent.mkdir(parents=True,exist_ok=True);INTERESTING='--interesting' in sys.argv[2:];NOTABLE=INTERESTING or '--notable' in sys.argv[2:]
from common import BOUNDS
import snapshot
from interest import reasons
from osm_rules import underground,built
from shapely.geometry import shape
from shapely.strtree import STRtree
OWN=('height','min_height','building:levels','roof:shape','roof:height','building:min_level')
def slug(t):return re.sub(r'[^a-z0-9]+','-',t.lower()).strip('-')[:60]
idx=snapshot.index();els=idx['elements']
parts=[e for e in els if 'building:part' in e['tags'] and e['tags'].get('building:part')!='no']
geoms=[shape(e['geometry']) for e in parts];keep=[i for i,g in enumerate(geoms) if g.area>=.5]
tree=STRtree([geoms[i].representative_point() for i in keep])
rows,used,left=[],set(),[]
for e in els:
    t=e['tags']
    if 'building' not in t or 'building:part' in t:continue
    g=shape(e['geometry']);c=g.centroid
    if not (BOUNDS[0]<=c.x<=BOUNDS[2] and BOUNDS[1]<=c.y<=BOUNDS[3]):continue
    hits=[parts[keep[i]] for i in tree.query(g.buffer(.5),predicate='contains')]
    massing=len(hits)>=2 and any(any(k in h['tags'] for k in OWN) for h in hits)
    notable=NOTABLE and not hits and g.area>=150 and any(k in t for k in ('wikidata','historic','tourism'))
    why=['massing'] if massing else ['notable'] if notable else reasons(t,g.area) if INTERESTING and not hits else []
    if not why:continue
    # A name with no Latin letters or digits (三藩市以琳教會) slugs to nothing: fall back to the OSM key, never an id like '-osm'.
    name=str(t.get('name','')).strip();pid=(slug(name) or e['key'].replace('/','-'))+'-osm'
    if pid in used:pid=pid[:-4]+'-'+e['key'].split('/')[1]+'-osm'
    used.add(pid)
    # Left out after its id is taken, so that no other building's id changes (a station's entrance keeps its own).
    below=underground(t) or ('' if built(t) else 'building='+str(t.get('building')))
    if below:left.append({'key':e['key'],'id':pid,'name':name or None,'rule':why[0],'left_out':below});continue
    rows.append({'key':e['key'],'id':pid,'name':name or None,'parts':len(hits),'area_m2':round(g.area,1),'centre_enu_m':[round(c.x,1),round(c.y,1)],'why':why})
rows.sort(key=lambda r:(math.hypot(*r['centre_enu_m']),r['key']))
out.write_text(''.join(f"{r['key']} {r['id']} {r['parts']}\n" for r in rows))
out.with_suffix('.json').write_text(json.dumps({'schema':'citybuild-openbuild-candidates/1','buildings':rows,'left_out':sorted(left,key=lambda r:r['key'])},indent=1))
print('CANDIDATES',len(rows),'buildings,',sum(r['parts'] for r in rows),'parts; left out',len(left),'underground or gone',flush=True)
if INTERESTING:print('BY RULE',' '.join(f"{k}={sum(1 for r in rows if r['why'][0]==k)}" for k in ('massing','notable','civic','tall','heritage','roof','named')),flush=True)

"""OpenBuild candidates: every OSM building inside the workspace bounds whose massing OSM maps as two or more
building:part shapes, at least one with its own height, min_height, levels or roof shape. Those are the buildings an
OpenBuild package can usefully replace in the generated city; a single outline is better served by the tile generator's
facade kit. Nearest the city origin first.

    python -B candidates.py <out.txt> [--notable] [--interesting] [--wide] [--wide-level 2|3]
                                                     one "<osm key> <package id> <parts>" per line (CITYBUILD_WORKSPACE set)

--notable adds buildings mapped as a single outline that OSM marks as notable (a wikidata, historic or tourism tag) and
that cover at least 150 m2: with the lidar survey (lidarshape.py) OpenBuild measures their levels and roofs.
--interesting (implies --notable) also adds single outlines that interest.py admits: civic, cultural, religious, school
and hotel buildings, tall ones, heritage, domes and towers, and large named buildings. Each row records why.
--wide (implies --interesting) also adds interest.wide_reasons: documented, mid-rise, smaller named, large commercial
buildings, and any whose surveyed top stands 15 m or more above its ground (read from the workspace's tile data). Its
buildings take their ids after all of --interesting's, so every id --interesting gives stays the same.
--wide-level 2 or 3 (implies --wide) lowers those floors (interest.WIDE_LEVELS). A building takes its id in the tier of
the lowest level that admits it, so each level keeps every id the levels below it give.
Whatever selects it, a building OSM puts under the ground is never a candidate (a station under a plaza: ../osm_rules.py,
location=underground, indoor or underwater, building=underground, or a negative layer with no height or levels), nor is
one mapped as gone or not yet built. Such a building still takes its id, so every other building keeps the id it had.

Also writes <out>.json with the name, part count, area and centre of each, and the buildings a rule selected that were
left out as underground or gone (left_out). Deterministic; reads the OSM snapshot index that snapshot.py keeps (it is
built here once, before any worker starts) and, with --wide, the workspace's tile data."""
import sys,json,re,math,gzip
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
out=Path(sys.argv[1]);out.parent.mkdir(parents=True,exist_ok=True);ARGS=sys.argv[2:]
LEVEL=int(ARGS[ARGS.index('--wide-level')+1]) if '--wide-level' in ARGS else 1 if '--wide' in ARGS else 0
WIDE=LEVEL>0;INTERESTING=WIDE or '--interesting' in ARGS;NOTABLE=INTERESTING or '--notable' in ARGS
from common import BOUNDS,DATA
import snapshot
from interest import reasons,wide_level,WIDE_RULES,WIDE_LEVELS
if WIDE and LEVEL not in WIDE_LEVELS:raise SystemExit(f'--wide-level: one of {sorted(WIDE_LEVELS)}')
from osm_rules import underground,built

def measured_tops():
    """OSM key ('way/123') -> the survey's height of its footprint above its ground, from the workspace's tile data: a city
    survey's height of the footprint matched to the outline (lidar_height_m, as DataSF's lidar median), or the USGS 3DEP
    height lidar_heights.py wrote. Highest where a building is in several tiles; empty before `prepare`."""
    found={}
    if not (DATA/'index.json').exists():return found
    for t in json.loads((DATA/'index.json').read_text(encoding='utf-8'))['tiles']:
        p=DATA/'Tiles'/(t['id']+'.json.gz')
        if not p.exists():continue
        for f in json.loads(gzip.decompress(p.read_bytes()))['layers'].get('buildings',[]):
            q=f['properties'];key=f['id'][4:] if f['id'].startswith('osm/') else str(q.get('osm_id') or '')[4:]
            h=q.get('height_m') if str(q.get('height_source') or '').startswith('USGS 3DEP lidar') else q.get('lidar_height_m')
            if key and h is not None:found[key]=max(found.get(key,0.),float(h))
    return found
measured=measured_tops() if WIDE else {}
if WIDE:print('MEASURED',len(measured),'outlines with a surveyed height in the tile data',flush=True)
from shapely.geometry import shape
from shapely.strtree import STRtree
OWN=('height','min_height','building:levels','roof:shape','roof:height','building:min_level')
def slug(t):return re.sub(r'[^a-z0-9]+','-',t.lower()).strip('-')[:60]
idx=snapshot.index();els=idx['elements']
parts=[e for e in els if 'building:part' in e['tags'] and e['tags'].get('building:part')!='no']
geoms=[shape(e['geometry']) for e in parts];keep=[i for i,g in enumerate(geoms) if g.area>=.5]
tree=STRtree([geoms[i].representative_point() for i in keep])
rows,used,left,picked=[],set(),[],[]
for e in els:
    t=e['tags']
    if 'building' not in t or 'building:part' in t:continue
    g=shape(e['geometry']);c=g.centroid
    if not (BOUNDS[0]<=c.x<=BOUNDS[2] and BOUNDS[1]<=c.y<=BOUNDS[3]):continue
    hits=[parts[keep[i]] for i in tree.query(g.buffer(.5),predicate='contains')]
    massing=len(hits)>=2 and any(any(k in h['tags'] for k in OWN) for h in hits)
    notable=NOTABLE and not hits and g.area>=150 and any(k in t for k in ('wikidata','historic','tourism'))
    why=['massing'] if massing else ['notable'] if notable else reasons(t,g.area) if INTERESTING and not hits else []
    tier=0
    if not why and WIDE and not hits:tier,why=wide_level(t,g.area,measured.get(e['key']),LEVEL)
    if why:picked.append((tier,e,g,c,hits,why))
# Ids in key order, each --wide level's own buildings after those of the levels below (a stable sort), so that ids never change.
for tier,e,g,c,hits,why in sorted(picked,key=lambda q:q[0]):
    t=e['tags']
    # A name with no Latin letters or digits (三藩市以琳教會) slugs to nothing: fall back to the OSM key, never an id like '-osm'.
    name=str(t.get('name','')).strip();pid=(slug(name) or e['key'].replace('/','-'))+'-osm'
    if pid in used:pid=pid[:-4]+'-'+e['key'].split('/')[1]+'-osm'
    used.add(pid)
    # Left out after its id is taken, so that no other building's id changes (a station's entrance keeps its own).
    below=underground(t) or ('' if built(t) else 'building='+str(t.get('building')))
    if below:left.append({'key':e['key'],'id':pid,'name':name or None,'rule':why[0],'left_out':below});continue
    rows.append({'key':e['key'],'id':pid,'name':name or None,'parts':len(hits),'area_m2':round(g.area,1),'centre_enu_m':[round(c.x,1),round(c.y,1)],'why':why,
                 **({'wide_level':tier} if tier else {})})
rows.sort(key=lambda r:(math.hypot(*r['centre_enu_m']),r['key']))
out.write_text(''.join(f"{r['key']} {r['id']} {r['parts']}\n" for r in rows))
out.with_suffix('.json').write_text(json.dumps({'schema':'citybuild-openbuild-candidates/1','buildings':rows,'left_out':sorted(left,key=lambda r:r['key'])},indent=1))
print('CANDIDATES',len(rows),'buildings,',sum(r['parts'] for r in rows),'parts; left out',len(left),'underground or gone',flush=True)
if INTERESTING:print('BY RULE',' '.join(f"{k}={sum(1 for r in rows if r['why'][0]==k)}" for k in ('massing','notable','civic','tall','heritage','roof','named')+(WIDE_RULES if WIDE else ())),flush=True)
if WIDE:print('BY WIDE LEVEL',' '.join(f"{n}={sum(1 for r in rows if r.get('wide_level')==n)}" for n in range(1,LEVEL+1)),flush=True)

"""OpenBuild: deterministic 3D models of real buildings and monuments from open data. No AI anywhere in the chain.

    python -B citybuild/engine/openbuild/openbuild.py --name "Coit Tower" [--render]   (CITYBUILD_WORKSPACE set)
    ... --osm way/24222973            an OSM building or building:part by type/id
    ... --at 37.80240,-122.40585      the building under a latitude,longitude
    ... --list "transamerica"         search building names in the snapshot

Inputs, all open and already in the workspace (no network):
  OpenStreetMap snapshot (ODbL)            downloads/city/osm  footprints, building:part, height, min_height,
                                           building:levels, roof:shape/height/direction/orientation/angle, colours,
                                           materials (Simple 3D Buildings tagging)
  City data                                data/Tiles  heights for parts OSM leaves without one (for San Francisco the
                                           city's 2010 lidar footprint survey merged with OSM)
  USGS 3DEP elevation (public domain)      data/elevation-cm.npy via height.py  ground under walls
Output: a landmark package (m2_common.export_package): landmark.json, lod0-2, far, collision and walking-surface
meshes, cut.geojson, roads.json.gz; plus openbuild.json, the receipt of every input file and decision, and with
--render preview images. Same inputs, same bytes in every mesh (only landmark.json's 'seconds' timing differs)."""
import sys,argparse,json,math,re,hashlib,subprocess,gzip
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parent))
from common import ROOT,WS,DATA,CODE,BLENDER,OPENBUILD_OUT
import snapshot,s3db
from shapely.geometry import shape,mapping,Point
from m2_common import export_package,H
from mesh import PALETTE
import geometry

TOOL_FILES=['openbuild.py','snapshot.py','s3db.py','geometry.py','preview.py','builder.py','m2_common.py','m2_geometry.py','mesh.py','height.py']

def slug(text):return re.sub(r'[^a-z0-9]+','-',text.lower()).strip('-')[:60] or 'building'

def find(idx,args):
    if args.osm:
        key=args.osm.replace(':','/').lower()
        if not re.fullmatch(r'(way|relation)/\d+',key):raise SystemExit('--osm takes way/<id> or relation/<id>')
        return key
    if args.name:
        want=args.name.strip().lower();hits=[e for e in idx['elements'] if str(e['tags'].get('name','')).strip().lower()==want]
        hits.sort(key=lambda e:('building' not in e['tags'],-shape(e['geometry']).area,e['key']))
        if not hits:raise SystemExit(f'No building named {args.name!r}; try --list.')
        return hits[0]['key']
    lat,lon=(float(v) for v in args.at.split(','));pt=Point(snapshot.enu(lon,lat))
    hits=[e for e in idx['elements'] if 'building' in e['tags'] and shape(e['geometry']).contains(pt)]
    if not hits:raise SystemExit('No mapped building at that point.')
    return min(hits,key=lambda e:(shape(e['geometry']).area,e['key']))['key']

def main():
    a=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter);w=a.add_mutually_exclusive_group(required=True)
    w.add_argument('--name');w.add_argument('--osm');w.add_argument('--at',help='latitude,longitude');w.add_argument('--list',metavar='TEXT')
    a.add_argument('--id',help='package id (default: from the name)');a.add_argument('--out',type=Path,help='output folder (default <workspace>/openbuild/<id>)')
    a.add_argument('--render',action='store_true',help='preview images with Blender (CPU)');args=a.parse_args()
    idx=snapshot.index()
    if args.list:
        q=args.list.lower()
        for e in idx['elements']:
            n=str(e['tags'].get('name',''))
            if q in n.lower():print(f"{e['key']:<20} {n:<45} height={e['tags'].get('height','-'):<8} {'part' if 'building:part' in e['tags'] else 'building'}")
        return
    key=find(idx,args);outline,target,parts=s3db.select(idx,key);name=target['tags'].get('name') or key
    city,city_receipts=snapshot.city_buildings(outline.bounds);city=[f for f in city if shape(f['geometry']).intersects(outline)]
    parts=s3db.resolve(parts,target['tags'],city,PALETTE)
    pid=args.id or slug(name)+'-osm';out=(args.out or OPENBUILD_OUT/pid).resolve()
    c=outline.centroid;x0,y0,x1,y1=outline.bounds;samples=[H(x,y) for x,y in outline.exterior.coords] if outline.geom_type=='Polygon' else []
    samples+=[H(float(x),float(y)) for x in [x0+(x1-x0)*i/8 for i in range(9)] for y in [y0+(y1-y0)*j/8 for j in range(9)] if outline.contains(Point(x,y))]
    gz=round(min(samples),2);origin=[round(c.x,2),round(c.y,2),gz]
    ground=lambda x,y:H(x+origin[0],y+origin[1])-gz
    from shapely.affinity import translate
    for p in parts:p.geometry=translate(p.geometry,-origin[0],-origin[1])      # geometry.py works in package-local metres
    local=parts
    lon,lat=snapshot.lonlat(c.x,c.y)
    source={'id':pid,'name':name,'origin_enu_m':origin,'cut':mapping(outline.buffer(.5,join_style=2).simplify(.05)),
            'reservation':{'id':'landmark/'+pid,'footprint':mapping(outline.buffer(1.,join_style=2).simplify(.05))},
            'reservation_note':f'OpenBuild: the mapped outline of OSM {key}, 1 m out.',
            'sources':[{'what':f'Footprints and Simple 3D Buildings tags of OSM {key} and its {len(parts)} part(s)','url':f'https://www.openstreetmap.org/{key}','licence':'ODbL 1.0','date_fetched':'project snapshot Tools/Downloads/City/osm'},
                       {'what':'Heights for parts without an OSM height (city data: DataSF 2010 lidar footprints merged with OSM)','url':'https://data.sfgov.org/d/ynuv-fyni','licence':'PDDL 1.0','date_fetched':'project snapshot Data/City'},
                       {'what':'Ground elevation','url':'https://www.usgs.gov/3d-elevation-program','licence':'Public domain','date_fetched':'project snapshot Data/City/elevation-cm.npy'}],
            'dimensions':[p.describe() for p in parts],'authored_dimensions':{'note':'None: every dimension comes from the data or from a rule in the OpenBuild engine, recorded per part in source_dimensions.'},
            'generator_files':TOOL_FILES,'terrain_policy':'Retain underlying terrain; walls run 0.4 m below the lowest ground under each part.'}
    notes=['Massing follows the mapped OSM building parts (Simple 3D Buildings); its accuracy is the mapping\'s.','Windows, cornices, plinths, string courses and parapets are rules (Tools/OpenBuild/geometry.py), not surveyed facades.',
           'No interiors; openings are glazed recesses.']
    run=geometry.build(local,ground)
    def build(m,lod,mode):
        run(m,lod,mode)
        if mode=='surface' and not any(m.m.parts.values()):
            big=max(local,key=lambda p:p.geometry.area);r=geometry.roof(big,big.geometry,big.top-big.roof_height,3)
            for pc,(pa,pb,pc_) in r.pieces:m.surface(pc,lambda x,y:pa*x+pb*y+pc_,big.roof)
            for v,f in r.faces:m.faces(v,f,big.roof)
    manifest=export_package(out,source,build,notes)
    tool={f:hashlib.sha256((CODE/f).read_bytes()).hexdigest() for f in TOOL_FILES if (CODE/f).exists()}
    outputs={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(out.glob('*')) if p.is_file() and p.name not in ('landmark.json','openbuild.json')}
    receipt={'schema':'citybuild-openbuild/1','id':pid,'name':name,'target':key,'centre_lat_lon':[round(lat,7),round(lon,7)],'origin_enu_m':origin,'tool_sha256':tool,
             'inputs':{'osm_snapshot':idx['inputs'],'city_tiles':city_receipts,'elevation':{'file':'data/elevation-cm.npy','sha256':snapshot.sha(DATA/'elevation-cm.npy')}},
             'osm_elements':{p.key:p.tags for p in parts},'parts':[p.describe() for p in parts],'outputs_sha256':outputs,
             'triangles':manifest['triangles_per_lod'],'determinism':'Mesh files depend only on the inputs and tool files above; rerun and compare outputs_sha256.'}
    (out/'openbuild.json').write_text(json.dumps(receipt,indent=1,ensure_ascii=False),encoding='utf8')
    print('OPENBUILD',pid,key,len(parts),'parts',manifest['triangles_per_lod'],out,flush=True)
    if args.render:
        r=subprocess.run([str(BLENDER),'-b','--factory-startup','--python-exit-code','1','--python',str(CODE/'preview.py'),'--',str(out)],capture_output=True,text=True)
        if r.returncode:print(r.stdout[-3000:],r.stderr[-3000:]);raise SystemExit('Preview render failed')
        from PIL import Image
        sheet=Image.new('RGB',(1920,1080))
        for i,n in enumerate(['aerial-sw','aerial-ne','street-s','street-e']):sheet.paste(Image.open(out/'preview'/(n+'.png')).convert('RGB').resize((960,540)),((i%2)*960,(i//2)*540))
        sheet.save(out/'preview'/'sheet.jpg',quality=88);print('PREVIEW',out/'preview'/'sheet.jpg')

if __name__=='__main__':main()

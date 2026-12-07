"""Citywide engineering exceptions, source ledger, and original-road seam anchors."""
import collections,xml.etree.ElementTree as ET
import numpy as np
import shapely
from shapely.geometry import shape,LineString,Point,box
from common import *
from reduce import lines,civic_rows,number

def points(g):
    if g.is_empty:return
    if g.geom_type=='Point':yield g
    elif hasattr(g,'geoms'):
        for p in g.geoms:yield from points(p)

def legacy_ways():
    """Roads of the protected hand-made world (only with a configured protected square and its OSM file)."""
    if not (PROT>0 and LEGACY_OSM and LEGACY_OSM.exists()):return {}
    old=ET.parse(LEGACY_OSM).getroot();nodes={n.attrib['id']:xy(float(n.attrib['lon']),float(n.attrib['lat'])) for n in old.findall('node')};oldways={}
    for w in old.findall('way'):
        tags={t.attrib['k']:t.attrib['v'] for t in w.findall('tag')};ps=[nodes[n.attrib['ref']] for n in w.findall('nd') if n.attrib['ref'] in nodes]
        if tags.get('highway') and len(ps)>1:oldways['osm/way/'+w.attrib['id']]=LineString(ps)
    return oldways

def main():
    idx=read_json(DATA/'index.json');roads={}
    for tile in idx['tiles']:
        for f in read_json(DATA/'Tiles'/(tile['id']+'.json.gz'))['layers'].get('roads',[]):roads[f['id']]=f
    exceptions=[];lengths=collections.Counter();land=shape(read_json(DATA/'coverage.geojson')['features'][1]['geometry'])
    for f in roads.values():
        t=f['properties']['tags'];g=shape(f['geometry']);kinds=[]
        if t.get('tunnel') not in [None,'no']:kinds.append('tunnel depth/bore/portals not generated; traversal disabled until surveyed')
        if t.get('bridge') not in [None,'no']:kinds.append('bridge elevation/clearance inferred; named bridges reserved for bespoke art')
        if t.get('layer') not in [None,'0'] and not any(k in t for k in ['bridge','tunnel']):kinds.append('nonzero layer without bridge/tunnel structure tags')
        if t.get('covered')=='yes':kinds.append('covered alignment; overhead enclosure not inferred')
        if t.get('highway')=='steps':kinds.append('stair path retained as sloping paving; individual risers not generated')
        if t.get('railway') in ['rail','light_rail'] and 'highway' not in t:kinds.append('rail heads only; off-street ballast, sleepers and rail structures need a dedicated pass')
        if kinds:exceptions.append({'id':f['id'],'name':t.get('name'),'cases':kinds,'geometry':f['geometry'],'tags':t})
        lengths[t.get('highway',t.get('railway','other'))]+=g.intersection(land).length
    write_json(DATA/'engineering-exceptions.json.gz',exceptions)
    oldways=legacy_ways()
    edge=protected_box().boundary;ports=[];unmatched=[]
    for ident,f in roads.items():
        if not f['properties']['tags'].get('highway'):continue
        g=shape(f['geometry']);hits=list(points(g.intersection(edge)))
        for pt in hits:
            if ident in oldways:
                oldhits=list(points(oldways[ident].intersection(edge)))
                delta=min((pt.distance(p) for p in oldhits),default=float('inf'))
                if np.isfinite(delta):ports.append({'source_id':ident,'name':f['properties']['tags'].get('name'),'point_en_m':[pt.x,pt.y],'legacy_delta_m':delta});continue
            unmatched.append({'source_id':ident,'name':f['properties']['tags'].get('name'),'point_en_m':[pt.x,pt.y]})
    receipts=[]
    for p in sorted(RAW.rglob('*.request.json')):
        r=read_json(p);payload=Path(str(p).removesuffix('.request.json'))
        if sha(payload)!=r['sha256'] or payload.stat().st_size!=r['bytes']:raise ValueError('Cache payload differs from its receipt: '+str(payload.relative_to(ROOT)))
        receipts.append({'cache_file':p.relative_to(ROOT).as_posix().removesuffix('.request.json'),'url':r['url'],'fetched_utc':r['fetched_utc'],'sha256':r['sha256'],'bytes':r['bytes']})
    write_json(DATA/'sources.json',{'schema':'citybuild-city-sources/1','receipts':receipts,'licences':{'OSM':'ODbL 1.0','DataSF':'PDDL 1.0','USGS':'US public domain'},'source_snapshot':os.environ.get('CITY_SNAPSHOT','initial')},True)
    summary={'exception_feature_count':len(exceptions),'cases':dict(collections.Counter(c for f in exceptions for c in f['cases'])),'length_km_by_class':{k:round(v/1000,3) for k,v in lengths.items()},'legacy_road_seam':{'matched_crossings':len(ports),'max_delta_m':max((p['legacy_delta_m'] for p in ports),default=0),'unmatched_crossings':len(unmatched),'note':'Compares source centre lines with the OSM file of the protected area. Does not certify hand edits made to the road meshes of that area.','ports':ports,'unmatched':unmatched},'cached_payloads':len(receipts),'cached_payload_bytes':sum(r['bytes'] for r in receipts)}
    write_json(DATA/'audit.json',summary,True);print(dumps({k:v for k,v in summary.items() if k!='legacy_road_seam'},True));print('OLD ROAD PORTS',len(ports),'unmatched',len(unmatched),'max delta',summary['legacy_road_seam']['max_delta_m'],flush=True)
    write_json(DATA/'seam-connections.json',{'schema':'citybuild-legacy-road-ports/1','protected_bounds_m':[-PROT,-PROT,PROT,PROT],'matched':ports,'unmatched':unmatched,'policy':'Keep original-world geometry untouched. Disable unmatched boundary traversal until an authorised connector task resolves these ports.'},True)
    # Median roof heights can exclude a clock tower or civic dome. Preserve the
    # independent lidar maximum for bespoke-model envelope planning.
    landmark_rows=read_json(DATA/'landmarks.json');wanted={i for lm in landmark_rows for i in lm['building_ids']};peaks={}
    for row in civic_rows('buildings'):
        ident='sf/building/'+row['sf16_bldgid']
        if ident in wanted and number(row.get('hgt_maxcm')):peaks[ident]=number(row['hgt_maxcm'])/100
    heights=[]
    for lm in landmark_rows:
        lidar=max((peaks[i] for i in lm['building_ids'] if i in peaks),default=None);values=[v for v in [lidar,lm['height_m']] if v is not None]
        heights.append({'id':lm['id'],'name':lm['name'],'main_building_height_m':lm['height_m'],'lidar_2010_maximum_height_m':lidar,'bespoke_envelope_height_m':max(values) if values else None,'source':'DataSF footprint hgt_maxcm / 100 and merged building height; maximum includes outlier risk','note':'Not a surveyed clearance or exact architectural apex. Bridge envelopes remain unknown.'})
    write_json(DATA/'landmark-height-audit.json',{'schema':'citybuild-landmark-height-audit/1','landmarks':heights},True)
if __name__=='__main__':main()

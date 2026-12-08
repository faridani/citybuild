"""OSM Simple 3D Buildings (https://wiki.openstreetmap.org/wiki/Simple_3D_Buildings) read into explicit parts.
Every number carries the source it came from; nothing is guessed silently, and the same inputs always give the
same parts in the same order."""
import math,re,colorsys
import shapely
from shapely.geometry import shape,Polygon
from shapely.ops import unary_union

LEVEL_M=3.0          # S3DB storey height when only building:levels is mapped
ROOF_LEVEL_M=2.5
SHAPES={'flat','skillion','gabled','hipped','pyramidal','dome','onion','cone','round','gambrel','mansard'}
ALIASES={'pitched':'gabled','saltbox':'gabled','crosspitched':'gabled','half-hipped':'gabled','half_hipped':'gabled','side_hipped':'hipped',
         'hip':'hipped','pyramid':'pyramidal','conical':'cone','barrel':'round','sawtooth':'skillion','quadruple_saltbox':'hipped','lean_to':'skillion'}
# Monuments keep plain masonry (plinth, string courses, cornice) unless storeys are mapped; every other building gets
# windows on its mapped storeys or on a default storey height for its kind.
MONUMENT_MAN_MADE={'tower','monument','obelisk','lighthouse','campanile'}
MONUMENT_BUILDING={'temple','monument','tower','shrine','cathedral','church','chapel','mosque','synagogue'}
STOREY={'house':3.1,'detached':3.1,'semidetached_house':3.1,'terrace':3.1,'residential':3.1,'apartments':3.1,'office':3.8,'commercial':3.8,'retail':4.2,
        'public':4.5,'civic':4.5,'government':4.5,'terminal':4.5,'train_station':4.5,'museum':4.5}
NAMED={'white':'#f2f0ea','black':'#2b2b2b','grey':'#8c8c88','gray':'#8c8c88','silver':'#b8b8b4','red':'#9a3b2e','brown':'#6e4a32','beige':'#d8c8a8',
       'yellow':'#d8c060','green':'#5f7a52','blue':'#4f6a86','orange':'#c27a3a','tan':'#c8a878','cream':'#ece2c8','maroon':'#6a2a24','gold':'#c9a640','teal':'#4f8a86'}
MATERIAL={'concrete':((.50,.48,.44),.90),'stone':((.55,.52,.46),.93),'brick':((.42,.25,.19),.92),'plaster':((.66,.62,.55),.90),'stucco':((.66,.62,.55),.90),
          'wood':((.38,.29,.20),.86),'metal':((.30,.32,.32),.55),'steel':((.30,.32,.32),.55),'copper':((.30,.42,.38),.60),'glass':((.18,.25,.28),.27),
          'tiles':((.45,.26,.18),.80),'roof_tiles':((.45,.26,.18),.80),'slate':((.28,.31,.32),.91),'asphalt':((.24,.25,.25),.95),'tar_paper':((.22,.22,.22),.95),
          'gravel':((.42,.41,.38),.96),'granite':((.52,.50,.48),.90),'marble':((.74,.72,.68),.70),'sandstone':((.62,.54,.42),.92)}

def is_monument(tags):
    """A monument or place of worship: plain masonry unless storeys are mapped, and its own stone."""
    return (str(tags.get('man_made','')).lower() in MONUMENT_MAN_MADE or str(tags.get('building','')).lower() in MONUMENT_BUILDING
            or tags.get('amenity')=='place_of_worship')

def num(v):
    """A length in metres from an OSM value ('260', '43.5 m', '30 ft'); None when absent or not a number."""
    try:
        s=str(v).strip();n=float(re.search(r'-?\d+(?:\.\d+)?',s).group())
        if 'ft' in s or "'" in s:n*=.3048
        return n if math.isfinite(n) else None
    except (TypeError,AttributeError,ValueError):return None

def colour(value):
    """Linear RGB from an OSM colour, desaturated by 30% and kept out of pure white and black: the project's look
    asks for restrained natural colour. None when the value is not a colour."""
    if not value:return None
    v=str(value).strip().lower();v=NAMED.get(v,v)
    m=re.fullmatch(r'#?([0-9a-f]{6}|[0-9a-f]{3})',v)
    if not m:return None
    h=m.group(1);h=''.join(c*2 for c in h) if len(h)==3 else h
    r,g,b=(int(h[i:i+2],16)/255 for i in (0,2,4));hh,ll,ss=colorsys.rgb_to_hls(r,g,b);r,g,b=colorsys.hls_to_rgb(hh,min(max(ll,.10),.86),ss*.7)
    lin=lambda c:c/12.92 if c<=.04045 else ((c+.055)/1.055)**2.4
    return tuple(round(lin(c),4) for c in (r,g,b))

def material(palette,role,tags,default):
    """Register (deterministically named) and return a palette material for a wall, roof or trim role."""
    c=colour(tags.get(f'{role}:colour') if role!='building' else tags.get('building:colour'));kind=str(tags.get(f'{role}:material','')).lower()
    base,rough=MATERIAL.get(kind,(None,None))
    if c is None and base is None:return default
    if c is None:c=base
    rough=rough if rough is not None else (.88 if role=='building' else .9)
    key='ob_'+('wall' if role=='building' else role)+'_'+''.join(f'{int(round(min(x,1)*255)):02x}' for x in c)+('_'+kind if kind else '')
    palette[key]=([*c],rough);return key

def roof_shape(tags):
    s=str(tags.get('roof:shape','')).strip().lower();s=ALIASES.get(s,s)
    return (s,'OSM roof:shape') if s in SHAPES else ('flat','default: no roof:shape mapped' if not s else f'default: unsupported roof:shape {s!r} drawn flat')

def default_roof_height(shape_,g,span):
    """Roof heights when roof:height, roof:levels and roof:angle are all missing (labelled as defaults)."""
    rect=g.minimum_rotated_rectangle;c=list(rect.exterior.coords);w=min(math.dist(c[0],c[1]),math.dist(c[1],c[2]));half=w/2
    if shape_=='flat':return 0.
    if shape_ in ('dome','onion'):return min(half*(1.25 if shape_=='onion' else 1.),span)
    if shape_ in ('pyramidal','cone'):return min(half*1.,span)
    if shape_=='skillion':return min(w*math.tan(math.radians(15)),span)
    if shape_=='round':return min(half,span)
    return min(half*math.tan(math.radians(35)),span*.5)

class Part:
    def __init__(self,key,g,tags,role):self.key=key;self.geometry=g;self.tags=tags;self.role=role;self.sources={}
    def describe(self):
        return {'osm':self.key,'role':self.role,'area_m2':round(self.geometry.area,2),'base_m':round(self.base,3),'top_m':round(self.top,3),'roof_shape':self.shape,
                'roof_height_m':round(self.roof_height,3),'levels':self.levels,'facade':self.facade,'materials':{'wall':self.wall,'roof':self.roof},'sources':self.sources}

def select(index,target_key):
    """The target outline and its parts: every building:part whose interior point lies inside the outline. If the
    parts leave a real piece of the outline uncovered, that piece is drawn too with the outline's own tags."""
    elements={e['key']:e for e in index['elements']}
    if target_key not in elements:raise KeyError(f'{target_key} is not a building or building part in the snapshot')
    t=elements[target_key];outline=shape(t['geometry']);probe=outline.buffer(.5)
    parts=[]
    for e in index['elements']:
        if 'building:part' not in e['tags'] or e['tags'].get('building:part')=='no':continue
        g=shape(e['geometry'])
        if g.area<.5 or not probe.contains(g.representative_point()):continue
        parts.append(Part(e['key'],g,e['tags'],'part'))
    if not parts:return outline,t,[Part(target_key,outline,t['tags'],'building')]
    if target_key not in {p.key for p in parts} and 'building:part' in t['tags']:parts.append(Part(target_key,outline,t['tags'],'part'))
    rest=outline.difference(unary_union([p.geometry for p in parts]).buffer(.05)).buffer(-.3).buffer(.3)
    rest=unary_union([p for p in getattr(rest,'geoms',[rest]) if p.geom_type=='Polygon' and p.area>max(10.,.03*outline.area)])
    if not rest.is_empty and 'building:part' not in t['tags']:parts.append(Part(target_key+'#remainder',rest,t['tags'],'remainder'))
    return outline,t,sorted(parts,key=lambda p:p.key)

def resolve(parts,outline_tags,city,palette):
    """Heights, roofs, storeys, facade kind and materials for every part, each with its source."""
    out_levels=num(outline_tags.get('building:levels'));out_top=num(outline_tags.get('height'))
    storey=min(max(out_top/out_levels,2.8),4.5) if out_levels and out_top else None
    kind=str(outline_tags.get('building','')).lower()
    monument=is_monument(outline_tags)
    default_storey=STOREY.get(kind,4.5 if outline_tags.get('historic') or outline_tags.get('amenity') in ('townhall','courthouse') else 3.4)
    for p in parts:
        t=p.tags;g=p.geometry;src=p.sources
        levels=num(t.get('building:levels'));roof_levels=num(t.get('roof:levels')) or 0
        base=num(t.get('min_height'));src['base']='OSM min_height'
        if base is None and num(t.get('building:min_level')) is not None:base=num(t['building:min_level'])*LEVEL_M;src['base']=f'OSM building:min_level x {LEVEL_M} m'
        if base is None:base=0.;src['base']='ground (no min_height)'
        top=num(t.get('height'));src['top']='OSM height'
        rejected=''
        if top is not None and top<1.5 and g.area>=4:rejected=f'OSM height {t.get("height")!r} rejected as a mapping error (under 1.5 m); ';top=None
        # S3DB counts building:levels from the ground, whatever building:min_level skips.
        if top is None and levels:top=levels*LEVEL_M+roof_levels*ROOF_LEVEL_M;src['top']=f'OSM building:levels x {LEVEL_M} m'
        if top is None and city:
            best=max(city,key=lambda f:shape(f['geometry']).intersection(g).area)
            share=shape(best['geometry']).intersection(g).area/max(g.area,1e-9)
            if share>=.5 and best['properties'].get('height_m'):
                top=float(best['properties']['height_m']);src['top']=f"city data {best['id']} ({best['properties'].get('height_source','height_m')})"
        if top is None:top=base+2*LEVEL_M;src['top']='default: 2 storeys (no height in OSM or city data)'
        if top<=base+.2:top=base+.2;src['top']+='; raised to 0.2 m above min_height'
        src['top']=rejected+src['top']
        p.base=base;p.top=top;p.shape,src['roof_shape']=roof_shape(t);span=top-base
        rh=num(t.get('roof:height'));src['roof_height']='OSM roof:height'
        if rh is None and roof_levels:rh=roof_levels*ROOF_LEVEL_M;src['roof_height']=f'OSM roof:levels x {ROOF_LEVEL_M} m'
        if rh is None and num(t.get('roof:angle')) is not None and p.shape!='flat':
            rect=g.minimum_rotated_rectangle;c=list(rect.exterior.coords);w=min(math.dist(c[0],c[1]),math.dist(c[1],c[2]))
            rh=math.tan(math.radians(num(t['roof:angle'])))*(w if p.shape=='skillion' else w/2);src['roof_height']='OSM roof:angle'
        if rh is None:rh=default_roof_height(p.shape,g,span);src['roof_height']='default for '+p.shape
        if p.shape=='flat':rh=0.
        if rh>span:src['roof_height']+=f'; clamped from {rh:g} m to the part height {span:g} m';rh=span
        p.roof_height=rh
        p.levels=int(levels) if levels else None
        material_kind=str(t.get('building:material','') or outline_tags.get('building:material','')).lower()
        if material_kind=='glass':p.facade='curtain';src['facade']='OSM building:material=glass'
        elif levels:p.facade='punched';src['facade']='OSM building:levels'
        elif monument:p.facade='plain';src['facade']='rule: monument or place of worship without mapped storeys'
        elif span-rh>=2.8 and g.area>=12:p.facade='punched';src['facade']='rule: storeys inferred from wall height'
        else:p.facade='plain';src['facade']='rule: too small for storeys'
        p.storey=(span-rh)/levels if levels else storey or default_storey
        p.wall=material(palette,'building',t,'glass' if material_kind=='glass' else 'stone')
        p.roof=material(palette,'roof',t,'metal' if p.shape in ('dome','onion','cone') else 'roof' if p.shape!='flat' else 'concrete')
    return parts

"""Headless library authoring. Run with -- --category vehicles [--asset small_hatchback]."""
import sys,argparse,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from core import *
import vehicles

def wear(o):
    attr=o.data.color_attributes.new(name='Wear',type='FLOAT_COLOR',domain='POINT');r=random.Random(910)
    for v,c in zip(o.data.vertices,attr.data):
        dirt=max(0,1-v.co.z/.65)*.15;value=1-dirt-r.random()*.022;c.color=(value,value,value,1)
    o.data.color_attributes.active_color=attr
    for m in o.data.materials:
        if m and m.name.startswith('car_'):
            nodes=m.node_tree.nodes;links=m.node_tree.links;p=nodes.get('Principled BSDF');vc=nodes.new('ShaderNodeVertexColor');vc.layer_name='Wear';mix=nodes.new('ShaderNodeMixRGB');mix.blend_type='MULTIPLY';mix.inputs[0].default_value=1;mix.inputs[1].default_value=p.inputs['Base Color'].default_value;links.new(vc.outputs['Color'],mix.inputs[2]);links.new(mix.outputs[0],p.inputs['Base Color'])
    # Vertex colour is an exported neutral multiplicative dirt factor. Base tint
    # stays a single glTF material factor, rather than a baked coloured texture.
    for m in o.data.materials:
        if m and m.name.startswith('car_'):
            p=m.node_tree.nodes.get('Principled BSDF')
            for link in list(p.inputs['Base Color'].links):m.node_tree.links.remove(link)

def build_one(asset):
    start=time.time();reset()
    if asset in vehicles.SPECS:meta=vehicles.car(asset)
    elif asset in ('motorcycle','scooter','bicycle_locked'):meta=vehicles.two_wheeler(asset)
    elif asset.startswith('tree_') and asset not in ('tree_grate','tree_guard'):
        import trees;meta=trees.build(asset)
    elif asset.startswith('transit_'):
        import transit;meta=transit.build(asset)
    else:
        import furniture;meta=furniture.build(asset)
    if 'paint_parameter' in meta:
        index=(list(vehicles.SPECS)+['motorcycle','scooter','bicycle_locked','transit_city_bus','transit_articulated_trolleybus','transit_historic_streetcar','transit_cable_car']).index(asset);paintname={'transit_cable_car':'moss','transit_historic_streetcar':'wine','transit_city_bus':'slate_blue','transit_articulated_trolleybus':'slate_blue'}.get(asset,list(PAINTS)[(index*5+2)%12]);tint=PAINTS[paintname];m=material('car_slate');m.node_tree.nodes.get('Principled BSDF').inputs['Base Color'].default_value=(*tint,1);m['PaintColor']=tint;meta['default_paint']=paintname
    live=[o for o in OBJECTS if o.name in bpy.data.objects]
    if asset in vehicles.SPECS:
        # Do not collapse thin laminated glass together with opaque fittings.
        # Preserve the cage's painted/glass boundaries in full-detail delivery.
        protected=[o for o in live if any(m.name=='glass' for m in o.data.materials) or o.name.startswith(('Subdivided six-face body','Inset lamp','Optical lamp','Smoked clear lamp','Recessed grille mouth','Lower radiator intake','Fog lamp inset','Truck lamp gasket','Truck fitted lamp lens'))]
        remainder=[o for o in live if o not in protected];fixed=sum(triangles(o) for o in protected);other=sum(triangles(o) for o in remainder)
        factor=min(1,max(.1,(74500-fixed)/max(1,other)))
        for o in remainder:decimate(o,max(12,int(triangles(o)*factor)))
    ob=join(live,asset+'_LOD0');bounds0=bounds(ob)
    # Centre footprint without changing the authored ground plane.
    ground=[v.co for v in ob.data.vertices if v.co.z<bounds0[0][2]+.028]
    shift=Vector(((bounds0[0][0]+bounds0[1][0])/2,(bounds0[0][1]+bounds0[1][1])/2,bounds0[0][2])) if meta['category'] in ('vehicles','transit') else Vector(((min(p.x for p in ground)+max(p.x for p in ground))/2,(min(p.y for p in ground)+max(p.y for p in ground))/2,bounds0[0][2]))
    if meta['category']=='trees':shift=Vector((0,0,bounds0[0][2]))
    if asset in vehicles.SPECS or meta['category']=='transit':
        # L2 cages are authored at the established body centre. Accessories
        # (especially the bus bike rack) must never recenter the importer pivot.
        shift=Vector((0,0,bounds0[0][2]))
    for v in ob.data.vertices:v.co-=shift
    for p in meta.get('ground_contacts_enu_m',[]):p[0]-=shift.x;p[1]-=shift.y;p[2]=0
    maximum=76000 if meta['category']=='vehicles' else 145000 if meta['category']=='transit' else 56000 if meta['category']=='trees' else 9500
    decimate(ob,maximum);removed=finish(ob)
    groundmin=min(v.co.z for v in ob.data.vertices)
    for v in ob.data.vertices:v.co.z-=groundmin
    if meta['category']=='vehicles':wear(ob)
    # Each exported mesh object has identity transform and ground-centred pivot.
    ob['asset_id']=asset;ob['category']=meta['category'];ob['source_axes']='ENU metres +X forward';meta['bounds_enu_m']=bounds(ob);meta['origin_enu_m']=[0,0,0];meta['material_slots']=[m.name for m in ob.data.materials]
    meta['files']={};full=triangles(ob)
    for level,ratio in enumerate((1,.25,.035)):
        lod=ob if level==0 else ob.copy()
        if level:
            lod.data=ob.data.copy();bpy.context.collection.objects.link(lod)
            if level==2:silhouette(lod,max(24,int(full*ratio)))
            else:decimate(lod,max(24,int(full*ratio)))
            finish(lod)
            groundmin=min(v.co.z for v in lod.data.vertices)
            for v in lod.data.vertices:v.co.z-=groundmin
        lod.name=asset+'_LOD'+str(level);lod['lod']=level
        meta['files']['lod'+str(level)]=export_glb(lod,OUT/'Meshes'/asset/(asset+'_lod'+str(level)+'.glb.gz'))
        if level:bpy.data.objects.remove(lod,do_unlink=True)
    proxy=collision_hull(ob,asset)
    if meta['category']=='trees':
        bpy.data.objects.remove(proxy,do_unlink=True)
        # Foliage has no solid collision. Only a coarse trunk capsule is used.
        h=meta.get('trunk_collision_height_m',meta['bounds_enu_m'][1][2]*.55);r=meta.get('trunk_radius_m',.25)
        proxy=rod('UCX_'+asset,(0,0,0),(0,0,h),r,'metal',10,r2=r*.55);finish(proxy)
    meta['collision']=export_glb(proxy,OUT/'Meshes'/asset/(asset+'_collision.glb.gz'));meta['collision']['type']='trunk_only' if meta['category']=='trees' else 'convex_envelope';meta['collision']['render']=False
    meta['paint_colours_linear']=PAINTS if 'paint_parameter' in meta else None
    meta['removed_construction_degenerates']=removed;meta['build_seconds']=round(time.time()-start,2)
    record=OUT/'Records'/(asset+'.json');record.parent.mkdir(parents=True,exist_ok=True);record.write_text(json.dumps(meta,indent=2)+'\n')
    print('LIBRARY_BUILT',asset,[v['triangles'] for v in meta['files'].values()],meta['build_seconds'],flush=True)

def catalogue():
    assets=[]
    for p in sorted((OUT/'Records').glob('*.json')):
        meta=json.loads(p.read_text());meta.setdefault('paint_parameter',None)
        defaults={'DirtStrength':[0,1,.35],'WearStrength':[0,1,.2]} if meta['category']=='vehicles' else {'WearStrength':[0,1,.2]} if meta['category']=='transit' else {}
        meta.setdefault('variation_parameters',defaults);p.write_text(json.dumps(meta,indent=2)+'\n');assets.append(meta)
    data={'schema':'citybuild-street-library/1','units':'metres','blender_axes':'+X forward/east +Y left/north +Z up','gltf_axes':'+X east +Y up +Z south','compression':'gzip (lossless; decompress before glTF import)','assets':assets,'paint_colours_linear':PAINTS}
    (OUT/'catalogue.json').write_text(json.dumps(data,indent=2)+'\n')
    print('CATALOGUE',len(assets),flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--category',default='vehicles');p.add_argument('--asset');p.add_argument('--resume',action='store_true');p.add_argument('--catalogue-only',action='store_true');a=p.parse_args(sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else [])
    if a.catalogue_only:catalogue();sys.exit(0)
    if a.asset:assets=a.asset.split(',')
    elif a.category=='vehicles':assets=list(vehicles.SPECS)+['motorcycle','scooter','bicycle_locked']
    elif a.category=='trees':
        import trees;assets=trees.ids()
    elif a.category=='transit':
        import transit;assets=transit.ids()
    else:
        import furniture;assets=furniture.ids(a.category)
    for asset in assets:
        if a.resume and (OUT/'Records'/(asset+'.json')).exists():continue
        build_one(asset)
    catalogue()

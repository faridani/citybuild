"""Species-specific scaffold architecture and small terminal-twig foliage for L2."""
from core import *

# primary limbs, crown base, radial extent, central leader, bark base colour
ARCH={
 'london_plane':(9,.34,.34,.86,(.40,.39,.29)),
 'brisbane_box':(12,.32,.23,.96,(.28,.25,.20)),
 'victorian_box':(11,.25,.34,.69,(.25,.24,.18)),
 'ficus':(9,.20,.48,.62,(.39,.39,.35)),
 'new_zealand_christmas':(8,.12,.49,.55,(.25,.25,.23)),
 'flowering_plum':(7,.26,.31,.54,(.25,.19,.17)),
 'ginkgo':(13,.31,.22,.99,(.33,.31,.25)),
 'monterey_cypress':(8,.20,.45,.73,(.30,.25,.21)),
 'monterey_pine':(15,.34,.31,.98,(.28,.22,.17)),
 'coast_live_oak':(8,.16,.54,.50,(.25,.23,.19)),
 'eucalyptus':(8,.40,.29,.96,(.48,.46,.38)),
 'california_black_oak':(9,.20,.46,.50,(.15,.14,.13))}

def blend_scaffold(o,H):
    # Fuse the load-bearing forks, while keeping fine terminal twigs separate.
    # A smooth union avoids capped tubes protruding through the parent limb.
    bpy.context.view_layer.objects.active=o
    m=o.modifiers.new('Continuous grown branch unions','REMESH');m.mode='VOXEL';m.voxel_size=H*.0026;m.use_smooth_shade=True
    bpy.ops.object.modifier_apply(modifier=m.name)
    m=o.modifiers.new('Rounded branch collars','SMOOTH');m.factor=1.25;m.iterations=5;bpy.ops.object.modifier_apply(modifier=m.name)
    decimate(o,14500)
    for p in o.data.polygons:p.use_smooth=True
    # Restore cylindrical bark coordinates after the topology-changing union.
    layer=o.data.uv_layers.new(name='UVMap') if not o.data.uv_layers else o.data.uv_layers[0]
    for p in o.data.polygons:
        for li in p.loop_indices:
            co=o.data.vertices[o.data.loops[li].vertex_index].co
            layer.data[li].uv=(math.atan2(co.y,co.x)/TAU,co.z/H*3)

def bark(spec,colour):
    path=OUT/'Textures'/('bark_'+spec+'_L2b.png')
    if not path.exists():
        n=512;yy,xx=np.mgrid[0:1:complex(n),0:1:complex(n)];rng=np.random.default_rng(713);noise=rng.normal(0,.018,(n,n));wave=np.sin(xx*65+np.sin(yy*15)*1.6)+.42*np.sin(xx*161+yy*7);value=.86+.12*wave+noise
        rgb=np.array(colour)[None,None,:]*value[:,:,None]
        if spec=='london_plane':
            patches=np.sin(xx*29+np.sin(yy*29)*2)+np.sin(yy*21+xx*7)
            rgb=np.where((patches>.55)[:,:,None],np.array((.46,.46,.36)),rgb);rgb=np.where((patches<-.75)[:,:,None],np.array((.31,.35,.28)),rgb)
        elif spec=='eucalyptus':
            strips=np.sin(xx*38+np.sin(yy*8)*.8);rgb=np.where((strips>.78)[:,:,None],np.array((.22,.20,.16)),rgb)
        elif spec=='california_black_oak':
            # Near-black bark broken into small square plates by vertical and horizontal cracks.
            cracks=(np.abs(np.sin(xx*TAU*14+np.sin(yy*TAU*3)*.8))>.93)|(np.abs(np.sin(yy*TAU*20+np.sin(xx*TAU*5)))>.95);rgb=np.where(cracks[:,:,None],np.array(colour)*.45,rgb)
        elif spec=='ficus':rgb=np.array(colour)[None,None,:]*(.96+noise+.025*np.sin(xx*50+yy*16))[:,:,None]
        arr=np.ones((n,n,4),np.float32);arr[:,:,:3]=np.clip(rgb,0,1);im=bpy.data.images.new(path.stem,width=n,height=n);im.pixels.foreach_set(arr.ravel());im.filepath_raw=str(path);im.file_format='PNG';im.save();bpy.data.images.remove(im)
    m=material('bark');p=m.node_tree.nodes.get('Principled BSDF');tex=m.node_tree.nodes.new('ShaderNodeTexImage');tex.image=bpy.data.images.load(str(path),check_existing=True);m.node_tree.links.new(tex.outputs['Color'],p.inputs['Base Color']);p.inputs['Roughness'].default_value=.82

def broadleaf(spec,size):
    from trees import SPECIES,SIZES,Batch,leaf_mat
    latin,heights,_,clear,shape,col=SPECIES[spec];H=heights[SIZES.index(size)];seed=731+list(SPECIES).index(spec)*113+SIZES.index(size)*23;rng=random.Random(seed)
    n,base,spread,leader,barkcol=ARCH[spec];R=H*spread;rad=H*(.025 if spec not in ('ficus','coast_live_oak','new_zealand_christmas') else .038)
    wood=Batch();twigs=Batch();leaf=Batch();lean=.16 if spec=='monterey_cypress' else .065 if spec in ('eucalyptus','california_black_oak') else .025
    def trunk_at(t):return Vector((H*lean*t*t,H*.018*math.sin(t*4),H*t))
    trunkts=np.linspace(0,leader,19)
    if spec!='new_zealand_christmas':wood.branch([trunk_at(t) for t in trunkts],[rad*(1-.91*t/leader)*(1+.65*math.exp(-t*40)) for t in trunkts],20)
    for k in range(7):
        a=k*TAU/7+rng.random()*.4;tip=Vector((math.cos(a)*rad*3.6,math.sin(a)*rad*3.6,.012));wood.branch([tip,tip*.55+Vector((0,0,rad*.28)),trunk_at(.055)],[.015,rad*.35,rad*.73],10)
    terminal=[]
    for j in range(n):
        q=(j+.5)/n;a=j*2.39996+rng.uniform(-.20,.20)
        # Each botanical architecture places its primary forks independently.
        if spec=='london_plane':rootz=base+.10*(j%3);reach=R*rng.uniform(.70,1.08);tipz=H*(.70+.20*(j%3)/2)
        elif spec=='brisbane_box':rootz=base+.46*q;reach=R*(math.sin(q*math.pi)**.65*.65+.30);tipz=H*(.48+.40*q)
        elif spec=='victorian_box':rootz=base+.22*q;reach=R*(.65+.35*math.sin(q*math.pi));tipz=H*(.65+.12*math.sin(q*math.pi))
        elif spec=='ficus':rootz=base+.13*(j%3)/2;reach=R*rng.uniform(.75,1.05);tipz=H*(.54+.14*(j%3)/2)
        elif spec=='new_zealand_christmas':rootz=.10+.07*(j%3);reach=R*rng.uniform(.75,1.12);tipz=H*(.51+.18*(j%3)/2)
        elif spec=='flowering_plum':rootz=base+.06*(j%2);reach=R*rng.uniform(.74,1.08);tipz=H*(.73+.10*(j%3)/2)
        elif spec=='ginkgo':rootz=base+.57*q;reach=R*(1-q*.65);tipz=H*(rootz+.13)
        elif spec=='monterey_cypress':rootz=base+.32*(j%4)/3;reach=R*rng.uniform(.65,1.12);tipz=H*(.72+.07*(j%3)/2);a=j*2.18+.5
        elif spec=='monterey_pine':
            tier=j//3;rootz=.36+tier*.115+rng.uniform(-.035,.035);a=(j%3)*TAU/3+tier*.83+rng.uniform(-.35,.35);reach=R*(1-tier*.12)*rng.uniform(.65,1.18);tipz=H*(rootz+rng.uniform(.01,.09))
        elif spec=='coast_live_oak':rootz=base+.06*(j%3);reach=R*rng.uniform(.80,1.13);tipz=H*(.43+.12*(j%3)/2)
        elif spec=='california_black_oak':rootz=base+.07*(j%3);reach=R*rng.uniform(.70,1.12);tipz=H*(.46+.16*(j%3)/2)   # limbs climb and spread, crown rounded
        else:rootz=base+.41*q;reach=R*(1-q*.50)*rng.uniform(.8,1.08);tipz=H*(rootz+.12)
        root=trunk_at(rootz);direction=Vector((math.cos(a),math.sin(a),0))
        if spec=='new_zealand_christmas':
            root+=direction*H*.055;wood.branch([direction*rad*.6,root*.45,root],[rad*.60,rad*.48,rad*.37],12)
        tip=direction*reach+Vector((H*lean*.65,0,tipz));mid=root.lerp(tip,.46)
        mid.z+=H*(.07 if spec in ('london_plane','flowering_plum') else -.045 if spec in ('coast_live_oak','ficus') else .01)
        if spec in ('coast_live_oak','california_black_oak'):mid+=Vector((-direction.y,direction.x,0))*H*.08
        elif spec=='monterey_cypress':mid+=Vector((-direction.y,direction.x,0))*H*rng.uniform(-.065,.065);mid.z-=H*.045
        pts=spline([root,root.lerp(mid,.38),mid,tip],4);wood.branch(pts,[rad*(.68 if base<.25 else .48)*(1-k/(len(pts)-1))**1.05+.008 for k in range(len(pts))],12)
        for branch in range(5):
            f=.74+branch*.055;start=Vector(pts[min(len(pts)-1,int(f*(len(pts)-1)))]);az=a+(branch-2)*.72+rng.uniform(-.26,.26)
            length=R*(.25 if spec in ('ginkgo','eucalyptus') else .40)*rng.uniform(.75,1.2);rise=H*(.10 if spec in ('london_plane','flowering_plum','ginkgo') else .018 if spec in ('monterey_cypress','monterey_pine') else .065)*rng.uniform(.4,1.5)
            tip2=start+Vector((math.cos(az)*length,math.sin(az)*length,rise));mid2=start.lerp(tip2,.6)+Vector((0,0,H*.018))
            pts2=spline([start,mid2,tip2],3);twigs.branch(pts2,[rad*.18*(1-k/6)+.004 for k in range(7)],8)
            for twig in range(4):
                f2=.44+twig*.18;start2=start.lerp(tip2,f2);az2=az+(twig-1.5)*.64;sz=H*(.01 if spec in ('monterey_cypress','monterey_pine') else .045)
                end2=start2+Vector((math.cos(az2)*R*.15,math.sin(az2)*R*.15,sz))
                if spec=='eucalyptus':end2.z-=H*.07
                twigs.branch([start2,start2.lerp(end2,.5)+Vector((0,0,H*.016)),end2],[rad*.055,rad*.023,.0025],6);terminal.append((start2,end2,az2))
    # Foliage follows the twig axes. No spherical canopy fill; open scaffold
    # windows remain between individual boughs even on dense evergreen crowns.
    sprays=36 if spec not in ('ginkgo','eucalyptus') else 25
    size0={'lobed':.28,'oval':.24,'flower':.23,'plum':.22,'fan':.24,'scale':.31,'needle':.35,'oak':.22,'lance':.29,'black_oak':.40}[shape]*(H/8)**.38
    for start,end,az in terminal:
        for k in range(sprays):
            t=rng.uniform(.20,1.15);c=start.lerp(end,t);cross=Vector((-math.sin(az),math.cos(az),0));offset=R*(.085 if spec not in ('ginkgo','eucalyptus') else .047)
            c+=cross*rng.gauss(0,offset)+Vector((math.cos(az),math.sin(az),0))*rng.gauss(0,offset*.65)
            c.z+=rng.gauss(0,H*(.017 if spec in ('monterey_cypress','monterey_pine') else .045))
            theta=rng.random()*TAU;normal=Vector((math.cos(theta)*rng.uniform(.2,.9),math.sin(theta)*rng.uniform(.2,.9),rng.uniform(.2,1))).normalized();u=normal.cross(Vector((0,1,0))).normalized();v=normal.cross(u).normalized();roll=rng.random()*TAU;u,v=u*math.cos(roll)+v*math.sin(roll),v*math.cos(roll)-u*math.sin(roll)
            if spec=='eucalyptus':v=Vector((rng.uniform(-.25,.25),rng.uniform(-.25,.25),-.96)).normalized();u=Vector((math.cos(theta),math.sin(theta),0))
            ss=size0*rng.uniform(.75,1.23);leaf.card(c,u*ss*.63,v*ss)
    bark(spec,barkcol);wo=wood.emit('Continuous botanical trunk and grown forks','bark');blend_scaffold(wo,H);to=twigs.emit('Fine tapering terminal twigs','bark');leaf_mat(shape,col);fo=leaf.emit('Small folded leaf sprays on terminal growth','leaves')
    # Nominal specimen height and planted root position are deterministic.
    highest=max(v.co.z for o in (wo,to,fo) for v in o.data.vertices);factor=H/highest
    for o in (wo,to,fo):
        for v in o.data.vertices:v.co.z*=factor
    return {'id':'tree_'+spec+'_'+size,'category':'trees','species':latin,'size':size,'nominal_height_m':H,'trunk_radius_m':rad,'trunk_collision_height_m':H*clear,'ground_contacts_enu_m':[[0,0,0]],'replaces':['tree_conifer' if spec in ('monterey_cypress','monterey_pine') else 'tree_broadleaf'],'variation_parameters':{'seed':seed,'season':'late summer; plum coloured leaves, Christmas tree sparse red flowers'},'notes':'L2 original species scaffold, tapered forks, small terminal twig alpha sprays; botanical interpretation, not scan.'}

"""Sierra Nevada conifers: excurrent trees (one leader to the top, limbs in whorls) whose foliage is needle tufts at the
twig ends (ponderosa and Jeffrey pine), flat needle sprays along the limbs (red and white fir) or scale-leaf fans held in
vertical planes (incense cedar), on plated, furrowed and fibrous barks. Original procedural models and textures;
proportions from the species' published descriptions (crown base, crown width, limb angles), not from any scan."""
from core import *

# crown base of a large tree (fraction of height), whorls, limbs per whorl, limb thickness, foliage, trunk radius / H,
# crown profile, limb pitch at the crown base and at the top (rise over length), root flare
ARCH={
 'ponderosa_pine':(.50,14,5,.26,'tuft',.017,'pine',(-.10,.50),.55),
 'jeffrey_pine':(.40,15,5,.27,'tuft',.019,'pine',(-.06,.45),.55),
 'red_fir':(.20,30,7,.14,'spray',.016,'spire',(-.24,.04),.50),
 'white_fir':(.16,27,7,.14,'spray',.015,'spire',(-.20,.08),.50),
 'incense_cedar':(.12,30,5,.18,'fan',.021,'cone',(-.28,.62),1.05)}
SIZE_SCALE={'small':(.30,1.35,.62),'medium':(.65,1.15,.74),'large':(1.,1.,1.)}   # crown base, crown width and trunk against a large tree
BARK={'ponderosa_pine':((.47,.29,.17),'plates'),'jeffrey_pine':((.42,.24,.16),'plates'),'red_fir':((.32,.18,.13),'furrows'),
      'white_fir':((.36,.35,.32),'furrows'),'incense_cedar':((.45,.23,.14),'fibres')}

def _segments(n,strokes,width):
    # Distance from every pixel to a set of segments [(x0,y0,x1,y1,width_scale),...] as one boolean mask, in tiles.
    yy,xx=np.mgrid[0:1:complex(n),0:1:complex(n)];mask=np.zeros((n,n),bool);shade=np.zeros((n,n))
    for x0,y0,x1,y1,w,s in strokes:
        lo_x=int(max(0,min(x0,x1)-w*2)*n);hi_x=int(min(1,max(x0,x1)+w*2)*n)+2;lo_y=int(max(0,min(y0,y1)-w*2)*n);hi_y=int(min(1,max(y0,y1)+w*2)*n)+2
        X=xx[lo_y:hi_y,lo_x:hi_x];Y=yy[lo_y:hi_y,lo_x:hi_x];dx=x1-x0;dy=y1-y0;L2=dx*dx+dy*dy or 1e-9
        t=np.clip(((X-x0)*dx+(Y-y0)*dy)/L2,0,1);d=np.hypot(X-(x0+t*dx),Y-(y0+t*dy));hit=d<w*width*(1-.75*t)   # needles taper
        mask[lo_y:hi_y,lo_x:hi_x]|=hit;shade[lo_y:hi_y,lo_x:hi_x]=np.where(hit,s,shade[lo_y:hi_y,lo_x:hi_x])
    return mask,shade

def leaf_texture(shape,col):
    """Foliage atlases: a pine's brush of long needles from a twig tip, a fir's flat spray of short upcurved needles along
    branchlets, an incense cedar's flat fan of scale leaves, a black oak's deeply lobed, bristle-tipped leaves."""
    path=OUT/'Textures'/('leaves_'+shape+'_v1.png');path.parent.mkdir(parents=True,exist_ok=True)
    if not path.exists():
        n=512;rng=random.Random(sum(map(ord,shape))*7);a=np.zeros((n,n));rgb=np.zeros((n,n,3));twig=np.array((.20,.15,.09));c=np.array(col)
        if shape.endswith('_tuft'):
            # A twig from the card's foot; three-needle fascicles 13-25 cm long spread from its outer end in a brush.
            m,_=_segments(n,[(.5,.0,.5,.42,.010,1)],1.);a[m]=1;rgb[m]=twig;strokes=[]
            for k in range(150):
                y0=rng.uniform(.25,.44);ang=rng.gauss(0,.62);length=rng.uniform(.30,.55)*(1-.35*abs(ang));x0=.5+rng.uniform(-.008,.008)
                strokes.append((x0,y0,x0+math.sin(ang)*length,min(.995,y0+math.cos(ang)*length),.0055,rng.uniform(.78,1.2)))
            m,s=_segments(n,strokes,1.);a[m]=1;rgb[m]=c*s[m][:,None]
        elif shape.endswith('_spray'):
            # Flat spray: a branchlet with short needles on both sides, curving forward and up, and side branchlets.
            axes=[(.5,.02,.5,.97,1.)]+[(.5,y,.5+side*.30,y+.26,.8) for y,side in ((.22,1),(.38,-1),(.54,1),(.70,-1))]
            strokes=[]
            for x0,y0,x1,y1,scale in axes:
                strokes.append((x0,y0,x1,y1,.006*scale,.55));L=math.hypot(x1-x0,y1-y0);ux=(x1-x0)/L;uy=(y1-y0)/L
                for k in range(int(L/.011)):
                    t=(k+.5)/int(L/.011);px=x0+ux*L*t;py=y0+uy*L*t;length=(.085 if 'red' in shape else .075)*scale*(1-.45*t)
                    for side in (-1,1):
                        ang=math.atan2(uy,ux)+side*rng.uniform(1.0,1.25);strokes.append((px,py,px+math.cos(ang)*length,py+math.sin(ang)*length+.012*scale,.0045,rng.uniform(.8,1.15)))
            m,s=_segments(n,strokes,1.);a[m]=1;rgb[m]=np.where((s[m]<.6)[:,None],twig*1.4,c*s[m][:,None])
            if 'white' in shape:rgb[m]*=1.08
        elif shape=='cedar_spray':
            # A flat fan: main axis with alternate flattened branchlets of tiny overlapping scale leaves (notched strips).
            strokes=[(.5,.02,.5,.96,.010,1.)]
            for k in range(13):
                y=.10+k*.064;side=-1 if k%2 else 1;length=.38*(1-k/15)**.7;ang=side*rng.uniform(.75,.95)
                x1=.5+math.sin(ang)*length;y1=y+math.cos(ang)*length*.55;strokes.append((.5,y,x1,y1,.021,1.))
                for q in range(1,4):
                    t=q/4;bx=.5+(x1-.5)*t;by=y+(y1-y)*t;strokes.append((bx,by,bx+side*.07*(1-t*.4),by+.07,.016,.95))
            m,s=_segments(n,strokes,1.);yy,xx=np.mgrid[0:1:complex(n),0:1:complex(n)];scales=.82+.18*(np.sin(xx*610)*np.sin(yy*610)>0)
            a[m]=1;rgb[m]=c*(s[m]*scales[m])[:,None]
        elif shape=='black_oak':
            # Five leaves on a twig: deeply cut lobes, each ending in a bristle, glossier on top.
            yy,xx=np.mgrid[0:1:complex(n),0:1:complex(n)];m,_=_segments(n,[(.5,.02,.5,.62,.006,1)],1.);a[m]=1;rgb[m]=twig
            for k in range(8):
                theta=(k-3.5)*.42+rng.uniform(-.1,.1);reach=.20+.10*(k%2);cx=.5+math.sin(theta)*reach;cy=.40+math.cos(theta)*reach*1.1;X=(xx-cx)*math.cos(theta)-(yy-cy)*math.sin(theta);Y=(xx-cx)*math.sin(theta)+(yy-cy)*math.cos(theta)
                r=np.hypot(X/.13,Y/.23);phi=np.arctan2(Y/.20,X/.11);edge=.62+.42*np.clip(np.cos(phi*7)*1.6,-1,1)*(np.abs(np.sin(phi))>.25)
                leaf=(r<edge)&(Y>-.19);bristle=(np.abs(np.cos(phi*7))>.985)&(r<edge+.12)&(r>edge-.05)&(np.abs(np.sin(phi))>.3)
                vein=np.exp(-np.abs(X)*260)*.18;shade=.86+.20*(Y+.2)/.4+vein;rgb[leaf]=(c*shade[:,:,None])[leaf];a[leaf]=1;a[bristle]=1;rgb[bristle]=c*.7
        rgb=np.clip(rgb+np.random.default_rng(83).normal(0,.008,(n,n,1)),0,1)
        img=bpy.data.images.new(path.stem,width=n,height=n,alpha=True);img.pixels.foreach_set(np.concatenate([rgb,a[:,:,None]],2).astype(np.float32).ravel());img.filepath_raw=str(path);img.file_format='PNG';img.save();bpy.data.images.remove(img)
    return bpy.data.images.load(str(path),check_existing=True)

def noise2(n,cells,rng):
    # Tileable smooth value noise in [0, 1]: a random lattice, wrapped, interpolated with a smoothstep.
    g=rng.random((cells,cells));x=np.arange(n)*cells/n;i0=np.floor(x).astype(int)%cells;i1=(i0+1)%cells;f=x-np.floor(x);f=f*f*(3-2*f);fy=f[:,None];fx=f[None,:]
    return g[np.ix_(i0,i0)]*(1-fy)*(1-fx)+g[np.ix_(i0,i1)]*(1-fy)*fx+g[np.ix_(i1,i0)]*fy*(1-fx)+g[np.ix_(i1,i1)]*fy*fx

def bark(spec):
    """Tileable bark: a pine's jigsaw plates parted by dark furrows, a fir's deep vertical furrows, an incense cedar's
    long fibrous strips."""
    colour,kind=BARK[spec];path=OUT/'Textures'/('bark_'+spec+'_sierra.png')
    if not path.exists():
        n=512;yy,xx=np.mgrid[0:1:complex(n),0:1:complex(n)];rng=np.random.default_rng(509+len(spec));noise=rng.normal(0,.02,(n,n))
        if kind=='plates':
            pts=np.concatenate([rng.random((14,2)),rng.random((46,2))]);best=np.full((n,n),9.);second=np.full((n,n),9.);cell=np.zeros((n,n),int);weight=np.concatenate([np.full(14,.62),np.ones(46)])
            for i,(px,py) in enumerate(pts):
                for ox in (-1,0,1):
                    for oy in (-1,0,1):
                        d=np.hypot((xx-px-ox)*1.,(yy-py-oy)*.42)*weight[i]   # plates run up the trunk; the weighted ones grow large
                        closer=d<best;second=np.where(closer,best,np.minimum(second,d));cell=np.where(closer,i,cell);best=np.minimum(best,d)
            tone=rng.uniform(.78,1.2,60)[cell];furrow=np.clip((second-best)/rng.uniform(.020,.040,60)[cell],0,1)**.6
            # Each plate is a stack of thin scales: fine, tileable value noise breaks it up without striping.
            fine=sum(noise2(n,c,rng)*w for c,w in ((24,.5),(48,.3),(96,.2)));flake=.88+.30*(fine-fine.mean())
            value=(tone*flake*(.18+.82*furrow))+noise
        elif kind=='furrows':
            warp=np.sin(yy*TAU*3+np.sin(xx*TAU*2)*1.5)*.025;ridge=np.abs(np.sin((xx+warp)*TAU*11));value=.42+.60*ridge**.55+noise+.06*np.sin(yy*TAU*37)
        else:
            warp=np.sin(yy*TAU*2)*.02+np.sin(yy*TAU*7+xx*TAU)*.006;strips=np.sin((xx+warp)*TAU*46);value=.62+.30*strips**2-.25*(strips>.96)+noise
        rgb=np.clip(np.array(colour)[None,None,:]*value[:,:,None],0,1);arr=np.ones((n,n,4),np.float32);arr[:,:,:3]=rgb
        im=bpy.data.images.new(path.stem,width=n,height=n);im.pixels.foreach_set(arr.ravel());im.filepath_raw=str(path);im.file_format='PNG';im.save();bpy.data.images.remove(im)
    m=material('bark');p=m.node_tree.nodes.get('Principled BSDF');tex=m.node_tree.nodes.new('ShaderNodeTexImage');tex.image=bpy.data.images.load(str(path),check_existing=True);m.node_tree.links.new(tex.outputs['Color'],p.inputs['Base Color']);p.inputs['Roughness'].default_value=.86

def profile(kind,u):
    # Limb reach (fraction of the widest) up the crown, u = 0 at the crown base, 1 at the top.
    if kind=='spire':return .04+.96*(1-u)**.92
    if kind=='cone':return .05+.95*(1-u)**.80
    return (.72+.28*min(1,u/.3))*(1-u**4)**.6+.05   # pines: widest low in the crown, then a rounded, flattening top

def conifer(spec,size):
    from trees import SPECIES,SIZES,Batch,leaf_mat
    from refine_trees import blend_scaffold
    latin,heights,spread,clear,shape,col=SPECIES[spec];H=heights[SIZES.index(size)];seed=4219+list(SPECIES).index(spec)*113+SIZES.index(size)*23;rng=random.Random(seed)
    base,whorls,per,thick,foliage,radius,kind,(pitch0,pitch1),flare=ARCH[spec];lowered,wider,stout=SIZE_SCALE[size];base*=lowered;R=H*spread*wider;rad=H*radius*stout
    wood=Batch();twigs=Batch();leaf=Batch();top=.985;lean=H*.010;voxel=H*.0026
    def trunk_at(t):return Vector((lean*t*t+H*.004*math.sin(t*7+seed),H*.004*math.cos(t*5+seed),H*top*t))
    ts=np.linspace(0,1,26);wood.branch([trunk_at(t) for t in ts],[rad*(1-.94*t)*(1+flare*math.exp(-t*32))+.012 for t in ts],20)
    for k in range(9 if spec=='incense_cedar' else 7):
        # Root flares; an incense cedar's spread wide and run high up the trunk as buttresses.
        a=k*TAU/(9 if spec=='incense_cedar' else 7)+rng.random()*.35;reach=rad*(2.8 if spec=='incense_cedar' else 2.2);up=.10 if spec=='incense_cedar' else .05
        tip=Vector((math.cos(a)*reach,math.sin(a)*reach,.012));wood.branch([tip,tip*.5+Vector((0,0,rad*.35)),trunk_at(up)],[.02,rad*.38,rad*.70],10)
    size0=(.40 if foliage=='tuft' else .50 if foliage=='spray' else .44)*(H/8)**.38
    def tufts(spts,s0,s1,step):
        # Pine needles live on the outer metre or so of each shoot, in tufts of crossed brushes pointing up and out.
        pts=[Vector(p) for p in spts];length=sum((pts[i+1]-pts[i]).length for i in range(len(pts)-1))
        for k in range(max(1,int(length*(s1-s0)/step))):
            s=s0+(s1-s0)*(k+rng.random())/max(1,int(length*(s1-s0)/step));i=min(len(pts)-2,int(s*(len(pts)-1)));f=s*(len(pts)-1)-i;c=pts[i].lerp(pts[i+1],min(1,f));tangent=(pts[i+1]-pts[i]).normalized()
            c+=Vector((rng.gauss(0,.10),rng.gauss(0,.10),rng.gauss(0,.07)))*size0;aim=(tangent*.55+Vector((0,0,.85))).normalized()
            for q in range(3):
                th=q*math.pi/3+rng.uniform(-.3,.3);n_=Vector((math.cos(th),math.sin(th),0));n_=(n_-aim*n_.dot(aim)).normalized();v=(aim+Vector((rng.gauss(0,.18),rng.gauss(0,.18),0))).normalized();v=(v-n_*v.dot(n_)).normalized()
                ss=size0*rng.uniform(.8,1.2);leaf.card(c+v*ss*.30,n_.cross(v).normalized()*ss*.55,v*ss)
    def sprays(spts,d,s0,s1,step,droop):
        # Fir sprays lie flat in layers along each shoot, alternating sides, tips forward; cedar fans stand in vertical
        # planes along it and droop at the tips.
        pts=[Vector(p) for p in spts];length=sum((pts[i+1]-pts[i]).length for i in range(len(pts)-1));side=Vector((-d.y,d.x,0));n=max(2,int(length*(s1-s0)/step))
        for k in range(n):
            s=s0+(s1-s0)*(k+rng.random())/n;i=min(len(pts)-2,int(s*(len(pts)-1)));f=s*(len(pts)-1)-i;c=pts[i].lerp(pts[i+1],min(1,f));sd=1 if k%2 else -1
            fwd=(d*math.cos(.95)+side*sd*math.sin(.95)).normalized();c=c+fwd*size0*rng.uniform(.15,.45)+Vector((0,0,rng.gauss(0,size0*.05)))
            if foliage=='spray':
                c.z+=size0*rng.choice((-.34,0,.26));n_=Vector((rng.gauss(0,.34),rng.gauss(0,.34),1)).normalized();v=(fwd+Vector((0,0,-droop*s*rng.uniform(.6,1.4)))).normalized()
            else:v=(fwd+Vector((0,0,-droop*s))).normalized();n_=(v.cross(Vector((0,0,1))).normalized()+Vector((rng.gauss(0,.22),rng.gauss(0,.22),0))).normalized()
            v=(v-n_*v.dot(n_)).normalized();ss=size0*rng.uniform(.8,1.2);leaf.card(c,n_.cross(v).normalized()*ss*.55,v*ss)
    for w in range(whorls):
        u=(w+rng.uniform(-.25,.25))/(whorls-1) if w else 0.;u=min(max(u,0),1);t=base+(1-base)*u**.95*.985
        for j in range(per):
            if kind=='pine' and rng.random()<.30:continue                # an old pine has shed many limbs
            a=w*2.39996+j*TAU/per+rng.uniform(-.28,.28);d=Vector((math.cos(a),math.sin(a),0));root=trunk_at(t)
            L=max(.35,R*profile(kind,u)*rng.uniform(*((.62,1.25) if kind!='spire' else (.85,1.1))));rise=L*(pitch0+(pitch1-pitch0)*u)*rng.uniform(.8,1.2)
            tip=root+d*L+Vector((0,0,rise));mid=root.lerp(tip,.55)+Vector((0,0,-L*(.07 if kind!='pine' else .05)))
            if kind=='pine':tip+=Vector((0,0,L*.20*(1-u)))                # a low pine limb sags, then turns up
            pts=spline([root,root.lerp(mid,.5),mid,tip],3);r0=rad*thick*(L/R)**.8+.008;heavy=r0>voxel*1.3
            (wood if heavy else twigs).branch(pts,[r0*(1-k/(len(pts)-1))**1.2+.005 for k in range(len(pts))],10 if heavy else 5)
            shoots=[(pts,d,.62 if kind=='pine' else .10)]
            for q in range(max(1,int(L/(1.1 if kind=='spire' else 1.3)))+rng.randint(0,1)):
                # Side branches along the outer limb carry most of the foliage.
                f=rng.uniform(.30,.90);start=Vector(pts[int(f*(len(pts)-1))]);sd=1 if q%2 else -1;az=a+sd*rng.uniform(.55,1.15);sl=L*rng.uniform(.28,.46)*(1-.35*f)+.25
                dz=sl*(.40 if kind=='pine' else -.10 if kind=='spire' else .05);end=start+Vector((math.cos(az)*sl,math.sin(az)*sl,dz))
                spts=[start,start.lerp(end,.5)+Vector((0,0,sl*(.06 if kind=='pine' else -.05))),end];twigs.branch(spts,[r0*.32*(1-f*.5)+.006,r0*.16+.004,.004],5)
                shoots.append((spts,Vector((math.cos(az),math.sin(az),0)),.40 if kind=='pine' else .10))
            for spts,sd_,s0 in shoots:
                if foliage=='tuft':tufts(spts,s0,1.04,size0*.42)
                else:sprays(spts,sd_,s0,1.04,size0*(.21 if foliage=='spray' else .22),.55 if foliage=='spray' else .45)
    # Leader: the top shoot carries the last foliage (a fir's spire, a pine's terminal tufts).
    tipz=trunk_at(1.)
    for k in range(5):
        th=k*TAU/5;n_=Vector((math.cos(th),math.sin(th),.15)).normalized();v=Vector((0,0,1));v=(v-n_*v.dot(n_)).normalized();leaf.card(tipz-Vector((0,0,size0*.6)),n_.cross(v).normalized()*size0*.4,v*size0*.75)
    bark(spec);wo=wood.emit('Leader trunk, flared root and main limbs','bark');blend_scaffold(wo,H)
    # Bark at its real scale: two tiles round the trunk, one per 2.2 m up it (plates about half a metre wide).
    layer=wo.data.uv_layers[0]
    for p in wo.data.polygons:
        for li in p.loop_indices:co=wo.data.vertices[wo.data.loops[li].vertex_index].co;layer.data[li].uv=(math.atan2(co.y,co.x)/TAU*2,co.z/2.2)
    to=twigs.emit('Thin limbs and twigs','bark');leaf_mat(shape,col);fo=leaf.emit('Needle tufts, sprays and fans on the shoots','leaves')
    highest=max(v.co.z for o in (wo,to,fo) for v in o.data.vertices);factor=H/highest
    for o in (wo,to,fo):
        for v in o.data.vertices:v.co.z*=factor
    return {'id':'tree_'+spec+'_'+size,'category':'trees','species':latin,'size':size,'nominal_height_m':H,'trunk_radius_m':rad,'trunk_collision_height_m':H*clear,'ground_contacts_enu_m':[[0,0,0]],'replaces':['tree_conifer'],'variation_parameters':{'seed':seed,'season':'late summer'},'notes':'Sierra Nevada conifer: leader trunk, whorled limbs, '+{'tuft':'needle tufts at the twig ends','spray':'flat needle sprays along the limbs','fan':'scale-leaf fans in vertical planes'}[foliage]+'. Original procedural model and textures, not a scanned specimen.'}

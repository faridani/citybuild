"""Original branching trees and measured derivatives of the project's original palms."""
from core import *
SPECIES={
 'london_plane':('Platanus x acerifolia',(6,11,17),.40,.37,'lobed',(.16,.25,.075)),
 'brisbane_box':('Lophostemon confertus',(5,9,14),.29,.39,'oval',(.08,.18,.065)),
 'victorian_box':('Pittosporum undulatum',(4,7,11),.38,.30,'oval',(.10,.22,.075)),
 'ficus':('Ficus microcarpa',(5,9,14),.46,.29,'oval',(.065,.16,.055)),
 'new_zealand_christmas':('Metrosideros excelsa',(4,7,11),.47,.25,'flower',(.10,.21,.12)),
 'flowering_plum':('Prunus cerasifera',(3.5,5.5,8),.42,.33,'plum',(.22,.09,.12)),
 'ginkgo':('Ginkgo biloba',(5,9,15),.29,.39,'fan',(.25,.33,.08)),
 'monterey_cypress':('Hesperocyparis macrocarpa',(6,12,19),.44,.34,'scale',(.09,.18,.12)),
 'monterey_pine':('Pinus radiata',(6,13,22),.35,.47,'needle',(.10,.18,.085)),
 'coast_live_oak':('Quercus agrifolia',(4.5,8,13),.52,.25,'oak',(.12,.19,.065)),
 'eucalyptus':('Eucalyptus globulus',(7,15,25),.30,.50,'lance',(.15,.25,.20)),
 'canary_date_palm':('Phoenix canariensis',(6,9,13),.36,.6,'palm',(.1,.2,.06)),
 'mexican_fan_palm':('Washingtonia robusta',(10,16,23),.16,.85,'palm',(.1,.2,.06)),
 # Sierra Nevada species for the regional layer (sierra.py; the oak in refine_trees.py).
 'ponderosa_pine':('Pinus ponderosa',(9,22,38),.21,.45,'ponderosa_tuft',(.14,.20,.075)),
 'jeffrey_pine':('Pinus jeffreyi',(8,18,32),.19,.40,'jeffrey_tuft',(.11,.17,.12)),
 'red_fir':('Abies magnifica',(8,22,42),.10,.20,'red_fir_spray',(.10,.165,.13)),
 'white_fir':('Abies concolor',(8,20,38),.12,.16,'white_fir_spray',(.16,.215,.19)),
 'incense_cedar':('Calocedrus decurrens',(7,17,32),.15,.12,'cedar_spray',(.13,.19,.07)),
 'california_black_oak':('Quercus kelloggii',(5,10,18),.42,.30,'black_oak',(.13,.20,.065))}
SIERRA=('ponderosa_pine','jeffrey_pine','red_fir','white_fir','incense_cedar')
SIZES=('small','medium','large')
def ids():return ['tree_'+s+'_'+z for s in SPECIES for z in SIZES]

def leaf_texture(shape,col):
    if shape.endswith(('_tuft','_spray')) or shape=='black_oak':
        from sierra import leaf_texture as sierra_leaves
        return sierra_leaves(shape,col)
    path=OUT/'Textures'/('leaves_'+shape+'_v3.png');path.parent.mkdir(parents=True,exist_ok=True)
    if not path.exists():
        n=512;yy,xx=np.mgrid[0:1:complex(n),0:1:complex(n)];a=np.zeros((n,n));rgb=np.zeros((n,n,3));rng=np.random.default_rng(471)
        # One twig spray, with discrete silhouettes and fine painted veins.
        stem=np.abs(xx-(.5+.045*np.sin(yy*4)))<.005;stem&=(yy>.08)&(yy<.94);a[stem]=1;rgb[stem]=(.12,.16,.06)
        for k in range(3 if shape not in ('needle','scale') else 7):
            side=-1 if k%2 else 1;cy=.24+k*.245 if shape not in ('needle','scale') else .17+k*.10;cx=.5+side*(.15 if shape!='needle' else .11);theta=side*.60
            X=(xx-cx)*math.cos(theta)+(yy-cy)*math.sin(theta);Y=-(xx-cx)*math.sin(theta)+(yy-cy)*math.cos(theta)
            if shape=='needle':
                mask=np.zeros((n,n),bool)
                for t in (-.40,-.2,0,.2,.4):mask|=(np.abs(X-t*Y)<.006)&(Y>-.12)&(Y<.20)
            elif shape=='fan':mask=(Y>-.10)&(X*X+(Y+.10)**2<.24**2)&(np.abs(X)<(Y+.105)*1.3)
            else:
                width=.18 if shape=='lobed' else .14 if shape not in ('lance','scale') else .055 if shape=='lance' else .055
                length=.20 if shape=='lobed' else .18 if shape not in ('lance','scale') else .26 if shape=='lance' else .085
                rad=(X/width)**2+(Y/length)**2
                edge=1+(.28*np.cos(np.arctan2(Y/length,X/width)*5) if shape=='lobed' else .10*np.cos(np.arctan2(Y/length,X/width)*14) if shape=='oak' else 0)
                mask=rad<edge
            variation=.83+.20*(Y+.2)/.4+.035*np.sin(xx*450+yy*170);vein=np.exp(-np.abs(X)*320)*.23
            colour=np.array(col)[None,None,:]*(variation[:,:,None]+vein[:,:,None]);colour+=rng.normal(0,.009,(n,n,1));rgb[mask]=colour[mask];a[mask]=1
            if shape not in ('needle','scale'):
                u=np.clip((yy-(cy-.17))/.17,0,1);twig=(np.abs(xx-(.5+side*.15*u))<.0025)&(yy>cy-.17)&(yy<cy);a[twig]=1;rgb[twig]=(.12,.16,.06)
        if shape=='flower':
            for k in range(40):
                cx=.47+.19*math.cos(k*2.4);cy=.84+.12*math.sin(k*2.4);mask=((xx-cx)**2+(yy-cy)**2)<.008**2;a[mask]=1;rgb[mask]=(.50,.045,.025)
        img=bpy.data.images.new(path.stem,width=n,height=n,alpha=True);arr=np.concatenate([np.clip(rgb,0,1),a[:,:,None]],axis=2);img.pixels.foreach_set(arr.astype(np.float32).ravel());img.filepath_raw=str(path);img.file_format='PNG';img.save();bpy.data.images.remove(img)
    return bpy.data.images.load(str(path),check_existing=True)

def leaf_mat(shape,col):
    m=material('leaves');m.use_backface_culling=False;m.surface_render_method='DITHERED';p=m.node_tree.nodes.get('Principled BSDF');p.inputs['Roughness'].default_value=.78
    tex=m.node_tree.nodes.new('ShaderNodeTexImage');tex.image=leaf_texture(shape,col);m.node_tree.links.new(tex.outputs['Color'],p.inputs['Base Color']);m.node_tree.links.new(tex.outputs['Alpha'],p.inputs['Alpha']);p.inputs['Subsurface Weight'].default_value=.06
    return m

class Batch:
    def __init__(self):self.v=[];self.f=[];self.uv=[]
    def branch(self,pts,radii,n=8):
        start=len(self.v);pts=[Vector(p) for p in pts];length=0
        for i,p in enumerate(pts):
            if i:length+=(p-pts[i-1]).length
            t=(pts[min(i+1,len(pts)-1)]-pts[max(i-1,0)]).normalized();u=t.cross(Vector((0,0,1)) if abs(t.z)<.9 else Vector((1,0,0))).normalized();w=t.cross(u)
            for j in range(n):
                a=j*TAU/n;v=p+(u*math.cos(a)+w*math.sin(a))*radii[i]*(1+.065*math.sin(a*5+i*.4));v.z=max(0,v.z);self.v.append(v);self.uv.append((j/n,length))
        for i in range(len(pts)-1):
            for j in range(n):self.f.append(tuple(start+k for k in (i*n+j,i*n+(j+1)%n,(i+1)*n+(j+1)%n,(i+1)*n+j)))
        self.f.append(tuple(start+j for j in range(n-1,-1,-1)));self.f.append(tuple(start+(len(pts)-1)*n+j for j in range(n)))
    def card(self,c,u,v):
        start=len(self.v);normal=u.cross(v).normalized();self.v.extend([c-u-v,c-v+normal*.035,c+u-v,c-u+v,c+v+normal*.035,c+u+v]);self.uv.extend([(0,0),(.5,0),(1,0),(0,1),(.5,1),(1,1)]);self.f.extend([tuple(start+k for k in q) for q in ((0,1,4,3),(1,2,5,4))])
    def emit(self,name,mat):return mesh(name,self.v,self.f,mat,uv=self.uv)

def broadleaf(spec,size):
    latin,heights,spread,clear,shape,col=SPECIES[spec];H=heights[SIZES.index(size)];rng=random.Random(1279+list(SPECIES).index(spec)*31+SIZES.index(size)*17);R=H*spread;radius=H*(.021 if spec not in ('ficus','coast_live_oak') else .034);wood=Batch();leaves=Batch();lean=Vector((H*.035,H*.014,0));base=Vector((0,0,0))
    trunk=[Vector((lean.x*t*t,lean.y*t*t,H*t*.84)) for t in np.linspace(0,1,15)]
    wood.branch(trunk,[radius*(1-t*.85)*(1+.7*math.exp(-t*30)) for t in np.linspace(0,1,15)],18)
    for j in range(7):
        a=j*TAU/7+.3;tip=Vector((math.cos(a)*radius*3.1,math.sin(a)*radius*3.1,.015));wood.branch([tip,tip*.65+Vector((0,0,radius*.3)),Vector((0,0,radius*2))],[.018,radius*.30,radius*.7],9)
    for j in range(18):
        a=j*2.39996+rng.uniform(-.4,.4);t=(j+.5)/18;root=Vector((lean.x*.4,lean.y*.4,H*(clear+.28*t)));rr=R*math.sin(math.pi*t)**.72*rng.uniform(.78,1.18)
        if spec=='ginkgo':rr*=1.05-.45*t
        if spec=='eucalyptus':rr*=rng.uniform(.65,1.1)
        z=H*(.43+.43*t)+rng.uniform(-.045,.045)*H
        if spec in ('coast_live_oak','new_zealand_christmas','monterey_cypress'):z=H*(.44+.35*t)+rng.uniform(-.035,.035)*H
        end=Vector((math.cos(a)*rr,math.sin(a)*rr,z));mid=root.lerp(end,.55)+Vector((0,0,H*.035));wood.branch(spline([root,mid,end],3),[radius*.44*(1-k/6*.9) for k in range(7)],9)
        for q in range(4):
            az=a+(q-1.5)*.42+rng.uniform(-.14,.14);start=root.lerp(end,.4+q*.13);length=R*.37;tip=start+Vector((math.cos(az)*length,math.sin(az)*length,H*(.10+rng.random()*.06)))
            wood.branch(spline([start,start.lerp(tip,.55)+Vector((0,0,H*.025)),tip],2),[radius*.13*(1-k/4*.9) for k in range(5)],7)
            for k in range(4):
                az2=az+(k-1.5)*.65;root2=start.lerp(tip,.35+k*.2);tip2=root2+Vector((math.cos(az2)*R*.22,math.sin(az2)*R*.22,H*rng.uniform(.03,.08)))
                wood.branch([root2,root2.lerp(tip2,.6),tip2],[radius*.045,radius*.025,.0035],5)
                # Overlapping twig sprays fill the interior, not just a hollow shell.
                for leaf in range(34):
                    t2=rng.random();c=root2.lerp(tip2,t2)+Vector((rng.gauss(0,R*.105),rng.gauss(0,R*.105),rng.gauss(0,H*.043)))
                    theta=rng.random()*TAU;normal=Vector((math.cos(theta)*rng.uniform(.3,1),math.sin(theta)*rng.uniform(.3,1),rng.uniform(.15,1))).normalized();u=normal.cross(Vector((0,1,0))).normalized();v=normal.cross(u).normalized()
                    # Independent roll is essential: a fixed tangent aligns every
                    # twig along world Y and makes broad leaves read as combs.
                    roll=rng.random()*TAU;u,v=u*math.cos(roll)+v*math.sin(roll),v*math.cos(roll)-u*math.sin(roll)
                    leafsize=(.26 if shape not in ('needle','scale') else .35)*rng.uniform(.8,1.3)*(H/8)**(.60 if shape in ('needle','lance') else .45)
                    leaves.card(c,u*leafsize*.65,v*leafsize)
    trunkob=wood.emit('Flaring trunk and hierarchical branches','bark');leaf_mat(shape,col);foliage=leaves.emit('Folded alpha twig sprays','leaves')
    # Original tileable bark colour and fine furrow texture, saved into the GLB.
    path=OUT/'Textures'/('bark_'+spec+'.png')
    if not path.exists():
        n=256;yy,xx=np.mgrid[0:1:complex(n),0:1:complex(n)];noise=np.random.default_rng(97).normal(0,.035,(n,n));f=.78+.16*np.sin(xx*75+np.sin(yy*40))+noise
        if spec=='london_plane':f=.75+.26*np.sin(xx*22+np.sin(yy*30))*np.sin(yy*21+xx*8)
        arr=np.ones((n,n,4),np.float32);arr[:,:,:3]=np.array((.28,.24,.18))[None,None,:]*f[:,:,None];img=bpy.data.images.new(path.stem,width=n,height=n);img.pixels.foreach_set(arr.ravel());img.filepath_raw=str(path);img.file_format='PNG';img.save();bpy.data.images.remove(img)
    m=material('bark');p=m.node_tree.nodes.get('Principled BSDF');tex=m.node_tree.nodes.new('ShaderNodeTexImage');tex.image=bpy.data.images.load(str(path),check_existing=True);m.node_tree.links.new(tex.outputs['Color'],p.inputs['Base Color'])
    return {'id':'tree_'+spec+'_'+size,'category':'trees','species':latin,'size':size,'nominal_height_m':H,'trunk_radius_m':radius,'trunk_collision_height_m':H*clear,'ground_contacts_enu_m':[[0,0,0]],'replaces':['tree_conifer' if spec in ('monterey_cypress','monterey_pine') else 'tree_broadleaf'],'variation_parameters':{'seed':rng.getstate()[1][0],'season':'late summer; plum coloured leaves, Christmas tree sparse red flowers'},'notes':'Botanical interpretation, not a scanned specimen. Original RGBA twig atlas.'}

def palm(spec,size):
    latin,heights,*_=SPECIES[spec];H=heights[SIZES.index(size)];source='SM_PalmCanary_'+('A' if size=='small' else 'B' if size=='medium' else 'C') if spec=='canary_date_palm' else 'SM_PalmFan_'+('A' if size=='small' else 'B')
    path=_role('palms')/'blend'/(source+'.blend')
    with bpy.data.libraries.load(str(path),link=False) as (src,dst):dst.objects=[n for n in src.objects if n.startswith('SM_')]
    obs=[o for o in dst.objects if o and o.type=='MESH']
    if not obs:
        with bpy.data.libraries.load(str(path),link=False) as (src,dst):dst.objects=src.objects
        obs=[o for o in dst.objects if o and o.type=='MESH']
    for o in obs:bpy.context.collection.objects.link(o)
    maximum=max((o.matrix_world@v.co).z for o in obs for v in o.data.vertices);factor=H/maximum
    for o in obs:
        for v in o.data.vertices:v.co=o.matrix_world@v.co;v.co*=factor;v.co.z=max(0,v.co.z)
        o.matrix_world=Matrix.Identity(4)
        for attr in o.data.color_attributes:attr.name='_WIND'
        for slot in o.material_slots:
            orig=slot.material;is_bark=any(s in orig.name.lower() for s in ('trunk','bark'));m=material('bark' if is_bark else 'leaves');slot.material=m
            if is_bark and not any(n.type=='TEX_IMAGE' for n in m.node_tree.nodes):
                tex=m.node_tree.nodes.new('ShaderNodeTexImage');tex.image=bpy.data.images.load(str(_role('palms')/('T_PalmTrunk_BaseColor.png' if spec=='canary_date_palm' else 'T_PalmFanTrunk_BaseColor.png')),check_existing=True);m.node_tree.links.new(tex.outputs['Color'],m.node_tree.nodes.get('Principled BSDF').inputs['Base Color'])
        OBJECTS.append(o)
    return {'id':'tree_'+spec+'_'+size,'category':'trees','species':latin,'size':size,'nominal_height_m':H,'trunk_radius_m':.4 if spec=='canary_date_palm' else .23,'trunk_collision_height_m':H*.7,'ground_contacts_enu_m':[[0,0,0]],'replaces':['tree_palm'],'source_project_asset':'palms/blend/'+source+'.blend','notes':'Derived from original project palm; ground-clipped and reduced. Folded geometric leaflets exceed alpha-card silhouette fidelity at close range; wind colours retained.'}

def build(asset):
    from refine_trees import broadleaf
    key=asset[5:];spec,size=key.rsplit('_',1)
    if spec in SIERRA:
        from sierra import conifer
        return conifer(spec,size)
    return palm(spec,size) if spec in ('canary_date_palm','mexican_fan_palm') else broadleaf(spec,size)

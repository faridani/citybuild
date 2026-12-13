"""Canopy-preserving far LODs: stratified folded foliage clusters, coarse wood."""
from core import *
def tree_silhouette(o,target):
    leafindex=next((i for i,m in enumerate(o.data.materials) if m and m.name.split('.')[0]=='leaves'),None)
    if leafindex is None:return False
    material0=o.data.materials[leafindex];images=[n.image for n in material0.node_tree.nodes if n.type=='TEX_IMAGE' and n.image]
    if not images:return palm_silhouette(o,target,leafindex,material0)
    bm=bmesh.new();bm.from_mesh(o.data);unseen={f for f in bm.faces if f.material_index==leafindex};groups=[]
    while unseen:
        seed=unseen.pop();group=[seed];stack=[seed]
        while stack:
            f=stack.pop()
            for e in f.edges:
                for other in e.link_faces:
                    if other in unseen:unseen.remove(other);group.append(other);stack.append(other)
        vertices=set(v for f in group for v in f.verts);centre=sum((v.co for v in vertices),Vector())/len(vertices);groups.append((centre,vertices,group))
    if len(groups)<100:bm.free();return False
    # Farthest-point sampling retains the complete crown, not a random dense arm.
    centres=np.array([list(g[0]) for g in groups]);dist=np.full(len(groups),np.inf);indices=[];choice=int(np.argmax(np.linalg.norm(centres-centres.mean(0),axis=1)));count=min(len(groups),int(target*.72/4))
    for k in range(count):
        indices.append(choice);dist=np.minimum(dist,np.sum((centres-centres[choice])**2,axis=1));choice=int(np.argmax(dist))
    selected=set(indices);factor=math.sqrt(len(groups)/len(selected))*.66;bounds0=np.array(bounds(o));remove=[]
    for i,(centre,vertices,faces) in enumerate(groups):
        if i not in selected:remove.extend(faces)
        else:
            for v in vertices:v.co=Vector(np.clip(np.array(centre+(v.co-centre)*factor),bounds0[0],bounds0[1]))
    bmesh.ops.delete(bm,geom=remove,context='FACES');bm.to_mesh(o.data);bm.free()
    # Keep foliage intact while reducing just the woody skeleton.
    wood=o.copy();wood.data=o.data.copy();bpy.context.collection.objects.link(wood)
    for ob,keep_leaves in ((o,True),(wood,False)):
        bm=bmesh.new();bm.from_mesh(ob.data);remove=[f for f in bm.faces if (f.material_index==leafindex)!=keep_leaves];bmesh.ops.delete(bm,geom=remove,context='FACES');bm.to_mesh(ob.data);bm.free()
    # At silhouette distance tiny disconnected twig tubes otherwise retain an
    # irreducible tetrahedral floor. Prune those islands before collapsing wood.
    silhouette(wood,max(80,target-triangles(o)-8));bpy.ops.object.select_all(action='DESELECT');o.select_set(True);wood.select_set(True);bpy.context.view_layer.objects.active=o;bpy.ops.object.join()
    path=OUT/'Textures'/('canopy_cluster_'+images[0].name.split('.')[0]+'.png');path.parent.mkdir(parents=True,exist_ok=True)
    if not path.exists():
        original=np.array(images[0].pixels[:]).reshape(-1,4);colour=original[original[:,3]>.5,:3].mean(0);n=512;yy,xx=np.mgrid[-1:1:complex(n),-1:1:complex(n)];rgb=np.zeros((n,n,3));alpha=np.zeros((n,n));rng=random.Random(912)
        if images[0].name.split('.')[0].endswith(('_tuft_v1','_spray_v1')):
            # Sierra conifers keep needles at silhouette distance: small needle bursts (pines) or flat combs (firs, cedar),
            # not the broadleaf clumps below, which read as round cards on a conifer.
            from sierra import _segments
            tuft=images[0].name.split('.')[0].endswith('_tuft_v1');strokes=[]
            for k in range(240 if tuft else 210):
                angle=rng.random()*TAU;radius=math.sqrt(rng.random())*.82;cx=.5+math.cos(angle)*radius/2;cy=.5+math.sin(angle)*radius/2;shade=rng.uniform(.64,1.25)
                if tuft:
                    for q in range(11):
                        a=rng.gauss(0,.75);length=rng.uniform(.025,.05);strokes.append((cx,cy,cx+math.sin(a)*length,cy+math.cos(a)*length,.0042,shade*rng.uniform(.9,1.1)))
                else:
                    a=rng.uniform(-.5,.5);ux=math.cos(a);uy=math.sin(a);length=rng.uniform(.045,.07);strokes.append((cx-ux*length,cy-uy*length,cx+ux*length,cy+uy*length,.004,shade*.7))
                    for q in range(9):
                        t=-1+2*(q+.5)/9;px=cx+ux*length*t;py=cy+uy*length*t
                        for side in (-1,1):strokes.append((px,py,px+(-uy*side+ux*.45)*.022,py+(ux*side+uy*.45)*.022,.0035,shade))
            mask,shade=_segments(n,strokes,1.);rgb[mask]=colour*shade[mask][:,None];alpha[mask]=1
        else:
            for k in range(320):
                angle=rng.random()*TAU;radius=math.sqrt(rng.random())*.80;cx=math.cos(angle)*radius;cy=math.sin(angle)*radius;theta=rng.random()*TAU;X=(xx-cx)*math.cos(theta)+(yy-cy)*math.sin(theta);Y=-(xx-cx)*math.sin(theta)+(yy-cy)*math.cos(theta);w=rng.uniform(.035,.075);h=rng.uniform(.06,.11);mask=(X/w)**2+(Y/h)**2<1;rgb[mask]=colour*rng.uniform(.64,1.25);alpha[mask]=1
        im=bpy.data.images.new(path.stem,width=n,height=n,alpha=True);arr=np.concatenate([rgb,alpha[:,:,None]],2).astype(np.float32);im.pixels.foreach_set(arr.ravel());im.filepath_raw=str(path);im.file_format='PNG';im.save();bpy.data.images.remove(im)
    m=material0.copy();m.name='leaves';o.data.materials[leafindex]=m
    for node in m.node_tree.nodes:
        if node.type=='TEX_IMAGE' and node.image==images[0]:node.image=bpy.data.images.load(str(path),check_existing=True)
    # Avoid a Blender uniqueness suffix in the pipeline slot name.
    material0.name='unused_leaf_original';m.name='leaves'
    return True

def palm_silhouette(o,target,leafindex,m):
    """Low-poly arched fronds retain feather/fan mass after leaflet reduction."""
    fan='mexican_fan' in o.name;verts=[v.co.copy() for p in o.data.polygons if p.material_index==leafindex for v in (o.data.vertices[i] for i in p.vertices)]
    if not verts:return False
    p=np.array([list(v) for v in verts]);centre=p.mean(0);R=max(np.ptp(p[:,0]),np.ptp(p[:,1]))*.5;top=float(p[:,2].max());low=float(p[:,2].min());base=low+(top-low)*.43;cx,cy=centre[:2];rng=random.Random(251)
    bm=bmesh.new();bm.from_mesh(o.data);bmesh.ops.delete(bm,geom=[f for f in bm.faces if f.material_index==leafindex],context='FACES');bm.to_mesh(o.data);bm.free();decimate(o,max(120,target-1344));M['leaves']=m
    path=OUT/'Textures'/('palm_far_fan.png' if fan else 'palm_far_feather.png')
    if not path.exists():
        n=512;yy,xx=np.mgrid[0:1:complex(n),-1:1:complex(n)];alpha=np.zeros((n,n));colour=np.zeros((n,n,3))
        if fan:
            angle=np.arctan2(xx,yy+.04);radius=np.sqrt(xx*xx+(yy+.04)**2);mask=(radius<.96)&(np.abs(angle)<1.30)&((np.cos(angle*32)>.03)|(radius<.28));alpha[mask]=1;shade=.75+.25*np.cos(angle*32);colour[:]=np.array((.12,.22,.07))[None,None,:]*shade[:,:,None]
        else:
            alpha[np.abs(xx)<.012]=1
            for k in range(28):
                t=.075+k*.0305;width=.90*math.sin(math.pi*t)**.55
                for side in (-1,1):
                    u=np.clip(side*xx/width,0,1);line=t-.085*u;mask=(side*xx>0)&(side*xx<width)&(np.abs(yy-line)<.009*(1-u*.7));alpha[mask]=1
            colour[:]=np.array((.13,.23,.075))[None,None,:]*(.76+.24*np.sin(yy*math.pi))[:,:,None]
        im=bpy.data.images.new(path.stem,width=n,height=n,alpha=True);im.pixels.foreach_set(np.concatenate([colour,alpha[:,:,None]],2).astype(np.float32).ravel());im.filepath_raw=str(path);im.file_format='PNG';im.save();bpy.data.images.remove(im)
    shader=m.node_tree.nodes.get('Principled BSDF');tex=m.node_tree.nodes.new('ShaderNodeTexImage');tex.image=bpy.data.images.load(str(path),check_existing=True);m.node_tree.links.new(tex.outputs['Color'],shader.inputs['Base Color']);m.node_tree.links.new(tex.outputs['Alpha'],shader.inputs['Alpha']);m.use_backface_culling=False;m.surface_render_method='DITHERED'
    v=[];f=[];uv=[];K=12
    for j in range(28):
        angle=j*2.39996;direction=Vector((math.cos(angle),math.sin(angle),0));side=Vector((-direction.y,direction.x,0));upper=j>=20;length=R*rng.uniform(.83,1.0) if not upper else R*rng.uniform(.35,.65);tip=low+rng.uniform(.02,.19)*(top-low) if not upper else top-rng.uniform(.01,.13)*(top-low);start=len(v)
        for k in range(K+1):
            t=k/K;z=base+(tip-base)*t+(top-base)*(.8 if not upper else .2)*math.sin(math.pi*t);pos=Vector((cx,cy,z))+direction*(length*t);width=R*(.24 if fan else .14)*(.30+.70*t if fan else .6+.4*math.sin(math.pi*t))
            for q in (-1,0,1):v.append(pos+side*(width*q)+Vector((0,0,.05*R*(1-abs(q))*math.sin(math.pi*t))));uv.append(((q+1)/2,t))
        for k in range(K):
            for q in range(2):a=start+k*3+q;f.append((a,a+1,a+4,a+3))
    leaf=mesh('Far arched palm fronds',v,f,'leaves',uv=uv);bpy.ops.object.select_all(action='DESELECT');o.select_set(True);leaf.select_set(True);bpy.context.view_layer.objects.active=o;bpy.ops.object.join();return True

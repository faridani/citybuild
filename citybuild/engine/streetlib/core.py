"""Street library geometry, export and material utilities. Blender 4.5; metres, +X forward."""
import bpy,bmesh,math,json,gzip,hashlib,random,tempfile,struct,zlib
from pathlib import Path
from mathutils import Vector,Matrix
import numpy as np
import os
ROOT=Path(os.environ.get('CITYBUILD_WORKSPACE') or '.').resolve()   # the citybuild workspace
def _role(name):
    """A workspace folder, or where the workspace config's "paths" maps that role."""
    cfg=ROOT/'citybuild.json'
    if cfg.exists():
        target=json.loads(cfg.read_text(encoding='utf-8')).get('paths',{}).get(name)
        if target:return Path(os.path.expanduser(target))
    return ROOT/name
OUT=_role('street-library')
TEMP=ROOT/'tmp/streetlib-export';TEMP.mkdir(parents=True,exist_ok=True);tempfile.tempdir=str(TEMP)
TAU=math.tau
PALETTE=json.loads((_role('city')/'palette.json').read_text())['materials']   # written by `citybuild kit`
PAINTS={'fog_silver':[.38,.41,.40],'oyster':[.59,.57,.50],'slate_blue':[.17,.23,.27],'graphite':[.075,.09,.095],'ink':[.028,.038,.045],'sage':[.20,.25,.20],'olive':[.25,.27,.16],'clay':[.33,.20,.15],'wine':[.19,.065,.068],'moss':[.10,.16,.12],'sand':[.43,.35,.23],'mist':[.35,.43,.43]}
M={};OBJECTS=[]
def surface_texture(key,colour):
    """Original baked painted grain; standard glTF textures, no review-only shader."""
    path=OUT/'Textures'/('surface_'+key+'.png');path.parent.mkdir(parents=True,exist_ok=True)
    if not path.exists():
        n=256;yy,xx=np.mgrid[0:1:complex(n),0:1:complex(n)];rng=np.random.default_rng(311);noise=rng.normal(0,1,(n,n));a=np.ones((n,n,4),np.float32)
        if key=='wood':
            grain=np.sin(xx*190+np.sin(yy*8)*3+np.sin(xx*21+yy*14)*1.6);f=.83+.10*grain+.035*noise;a[:,:,:3]=np.array(colour)[None,None,:]*f[:,:,None]
        else:
            f=.39+.055*np.sin(xx*23+np.sin(yy*13))+.018*noise+.015*np.sin(yy*710);a[:,:,0]=1;a[:,:,1]=f;a[:,:,2]=.25
        a[:,:,:3]=np.clip(a[:,:,:3],0,1)
        if key!='wood':
            # Direct linear ORM bytes avoid Blender's intermediate channel packer.
            pixels=(a*255+.5).astype(np.uint8);scan=b''.join(b'\0'+row.tobytes() for row in pixels)
            def chunk(tag,data):return struct.pack('>I',len(data))+tag+data+struct.pack('>I',zlib.crc32(tag+data)&0xffffffff)
            path.write_bytes(b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',n,n,8,6,0,0,0))+chunk(b'IDAT',zlib.compress(scan,9))+chunk(b'IEND',b''))
        else:
            im=bpy.data.images.new(path.stem,width=n,height=n,alpha=False);im.pixels.foreach_set(a.ravel());im.filepath_raw=str(path);im.file_format='PNG';im.save();bpy.data.images.remove(im)
    return bpy.data.images.load(str(path),check_existing=True)
def reset():
    bpy.ops.wm.read_factory_settings(use_empty=True);M.clear();OBJECTS.clear()
    bpy.context.scene.unit_settings.system='METRIC';bpy.context.scene.unit_settings.scale_length=1
def material(key):
    if key in M:return M[key]
    p=PALETTE[key];m=bpy.data.materials.new(key);m.use_nodes=True;m.use_backface_culling=key!='leaves';bs=m.node_tree.nodes.get('Principled BSDF');c=p['base_color_linear'];bs.inputs['Base Color'].default_value=(*c,1);bs.inputs['Roughness'].default_value=p['roughness'];m.diffuse_color=(*c,1)
    if key in ('rail','metal'):bs.inputs['Metallic'].default_value=.8 if key=='rail' else .55
    if key=='rubber':bs.inputs['Base Color'].default_value=(.018,.022,.024,1);bs.inputs['Roughness'].default_value=.78
    if key.startswith('car_'):
        bs.inputs['Coat Weight'].default_value=.9;bs.inputs['Coat Roughness'].default_value=.075;bs.inputs['Metallic'].default_value=.36
        m['PaintColor']=list(c);m['DirtStrength']=.35;m['WearStrength']=.2
        surface_texture('paint_orm',c) # Embedded directly by glb.sanitize.
    if key=='wood':
        tex=m.node_tree.nodes.new('ShaderNodeTexImage');tex.image=surface_texture('wood',c);m.node_tree.links.new(tex.outputs['Color'],bs.inputs['Base Color'])
    if key=='glass':
        bs.inputs['Base Color'].default_value=(.24,.32,.34,1);bs.inputs['Transmission Weight'].default_value=.82;bs.inputs['Roughness'].default_value=.055;bs.inputs['IOR'].default_value=1.46
    if key=='glass_warm':
        bs.inputs['Base Color'].default_value=(.78,.83,.85,1);bs.inputs['Transmission Weight'].default_value=.94;bs.inputs['Roughness'].default_value=.045;bs.inputs['IOR'].default_value=1.48
    if key in ('lamp','signal_red','signal_green'):bs.inputs['Roughness'].default_value=.22;bs.inputs['Coat Weight'].default_value=.4
    if key=='lamp':
        bs.inputs['Base Color'].default_value=(.66,.72,.70,1);bs.inputs['Transmission Weight'].default_value=.35;bs.inputs['Roughness'].default_value=.10;bs.inputs['IOR'].default_value=1.48
    M[key]=m;return m
def add(o,name,mat):
    o.name=name;o.data.materials.append(material(mat));OBJECTS.append(o);return o
def mesh(name,v,f,mat,smooth=True,uv=None):
    d=bpy.data.meshes.new(name);d.from_pydata(v,[],f);d.update();o=bpy.data.objects.new(name,d);bpy.context.collection.objects.link(o);add(o,name,mat)
    bm=bmesh.new();bm.from_mesh(d);bmesh.ops.recalc_face_normals(bm,faces=list(bm.faces));bm.to_mesh(d);bm.free()
    for p in d.polygons:p.use_smooth=smooth
    layer=d.uv_layers.new(name='UVMap')
    for p in d.polygons:
        axis=max(range(3),key=lambda k:abs(p.normal[k]));axes=[k for k in range(3) if k!=axis]
        for li in p.loop_indices:
            vi=d.loops[li].vertex_index;co=d.vertices[vi].co;layer.data[li].uv=uv[vi] if uv else (co[axes[0]],co[axes[1]])
    return o
def bevel(o,width=.015,segments=3):
    bpy.context.view_layer.objects.active=o;m=o.modifiers.new('Manufactured corner radii','BEVEL');m.width=width;m.segments=segments;bpy.ops.object.modifier_apply(modifier=m.name)
    for p in o.data.polygons:p.use_smooth=True
    m=o.modifiers.new('Weighted surface normals','WEIGHTED_NORMAL');m.keep_sharp=True;bpy.ops.object.modifier_apply(modifier=m.name);return o
def box(name,p,size,mat,r=.015,segments=3):
    bpy.ops.mesh.primitive_cube_add(size=1,location=p);o=add(bpy.context.object,name,mat);o.scale=size;bpy.ops.object.transform_apply(location=False,rotation=False,scale=True)
    return bevel(o,r,segments) if r else o
def tube(name,pts,r,mat,n=10,closed=False,radii=None):
    pts=[Vector(p) for p in pts];v=[];f=[];uv=[];prev=None;length=0
    for i,p in enumerate(pts):
        t=pts[(i+1)%len(pts) if closed else min(i+1,len(pts)-1)]-pts[(i-1)%len(pts) if closed else max(0,i-1)];t.normalize();ref=Vector((0,0,1)) if abs(t.z)<.9 else Vector((1,0,0));u=(prev-t*prev.dot(t)).normalized() if prev is not None else t.cross(ref).normalized()
        if u.length<.5:u=t.cross(ref).normalized()
        w=t.cross(u).normalized();prev=u;radius=radii[i] if radii is not None else r
        if i:length+=(pts[i]-pts[i-1]).length
        for j in range(n):v.append(p+radius*(u*math.cos(j*TAU/n)+w*math.sin(j*TAU/n)));uv.append((j/n,length))
    for i in range(len(pts) if closed else len(pts)-1):
        for j in range(n):f.append((i*n+j,i*n+(j+1)%n,((i+1)%len(pts))*n+(j+1)%n,((i+1)%len(pts))*n+j))
    if not closed:f.extend([tuple(range(n-1,-1,-1)),tuple((len(pts)-1)*n+j for j in range(n))])
    return mesh(name,v,f,mat,uv=uv)
def rod(name,a,b,r,mat,n=20,r2=None):return tube(name,[a,b],r,mat,n,radii=[r,r if r2 is None else r2])
def ellipse(name,c,u,v,r,mat,n=64,sides=8):
    c=Vector(c);u=Vector(u);v=Vector(v);return tube(name,[c+u*math.cos(i*TAU/n)+v*math.sin(i*TAU/n) for i in range(n)],r,mat,sides,True)
def sphere(name,p,s,mat,n=32,rings=16):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=n,ring_count=rings,location=p);o=add(bpy.context.object,name,mat);o.scale=s;bpy.ops.object.transform_apply(location=False,rotation=False,scale=True)
    for f in o.data.polygons:f.use_smooth=True
    return o
def text(name,words,p,size,mat,rot=(math.pi/2,0,0)):
    d=bpy.data.curves.new(name,'FONT');d.body=words;d.align_x='CENTER';d.align_y='CENTER';d.size=size;d.resolution_u=3;d.extrude=.0006;o=bpy.data.objects.new(name,d);bpy.context.collection.objects.link(o);o.location=p;o.rotation_euler=rot
    bpy.ops.object.select_all(action='DESELECT');o.select_set(True);bpy.context.view_layer.objects.active=o;bpy.ops.object.convert(target='MESH');o.select_set(False);return add(o,name,mat)
def spline(points,n=6):
    out=[]
    for i in range(len(points)-1):
        a=Vector(points[max(0,i-1)]);b=Vector(points[i]);c=Vector(points[i+1]);d=Vector(points[min(len(points)-1,i+2)])
        for k in range(n):
            t=k/n;out.append(.5*((2*b)+(-a+c)*t+(2*a-5*b+4*c-d)*t*t+(-a+3*b-3*c+d)*t*t*t))
    return out+[Vector(points[-1])]
def solidify(o,t=.006):
    bpy.context.view_layer.objects.active=o;m=o.modifiers.new('Real shell thickness','SOLIDIFY');m.thickness=t;bpy.ops.object.modifier_apply(modifier=m.name);return o
def boolean(o,cut):
    bpy.context.view_layer.objects.active=o;m=o.modifiers.new('Wheel well opening','BOOLEAN');m.object=cut;m.solver='EXACT';m.operation='DIFFERENCE';bpy.ops.object.modifier_apply(modifier=m.name)
    if cut in OBJECTS:OBJECTS.remove(cut)
    bpy.data.objects.remove(cut,do_unlink=True)
def join(objects,name):
    bpy.ops.object.select_all(action='DESELECT')
    for o in objects:o.select_set(True)
    bpy.context.view_layer.objects.active=objects[0];bpy.ops.object.join();o=bpy.context.object;o.name=name
    bpy.ops.object.transform_apply(location=True,rotation=True,scale=True)
    bpy.context.scene.cursor.location=(0,0,0);bpy.ops.object.origin_set(type='ORIGIN_CURSOR')
    return o
def triangles(o):return sum(len(p.vertices)-2 for p in o.data.polygons)
def decimate(o,target):
    count=triangles(o)
    if count>target:
        bpy.context.view_layer.objects.active=o;m=o.modifiers.new('Measured LOD collapse','DECIMATE');m.ratio=target/count;m.use_collapse_triangulate=True;bpy.ops.object.modifier_apply(modifier=m.name)
    return o
def silhouette(o,target):
    if o.name.startswith('bench_'):target=max(target,int(triangles(o)*.048))
    if any(m and m.name.split('.')[0]=='leaves' for m in o.data.materials):
        from lods import tree_silhouette
        if tree_silhouette(o,target):return
    # Delete visually negligible islands before reduction. Otherwise hundreds
    # of bolts consume the collapse floor and the large panels are destroyed.
    b=bounds(o);height=b[1][2]-b[0][2]
    def support(group):
        zs=[v.co.z for f in group for v in f.verts]
        start=b[0][2]+(height*.55 if o.name.startswith('bench_') else .015)
        return min(zs)<start and max(zs)-min(zs)>height*.25
    bm=bmesh.new();bm.from_mesh(o.data);unseen=set(bm.faces);groups=[]
    while unseen:
        seed=unseen.pop();group=[seed];stack=[seed]
        while stack:
            f=stack.pop()
            for v in f.verts:
                for other in v.link_faces:
                    if other in unseen:unseen.remove(other);group.append(other);stack.append(other)
        groups.append((sum(f.calc_area() for f in group),group))
    groups.sort(key=lambda a:a[0],reverse=True);area=sum(a for a,g in groups);keep=max(2,target//10);remove=[f for i,(a,g) in enumerate(groups) if i>0 and (a<area*.00018 or i>=keep) and not support(g) for f in g]
    if remove:bmesh.ops.delete(bm,geom=remove,context='FACES')
    bm.to_mesh(o.data);bm.free()
    decimate(o,target)
    if triangles(o)<=target*1.12:return
    # Tiny disconnected bolts/chain links have an irreducible tetrahedral floor.
    # Remove those islands at silhouette distance, preserving the largest shells.
    bm=bmesh.new();bm.from_mesh(o.data);unseen=set(bm.faces);groups=[]
    while unseen:
        seed=unseen.pop();group=[seed];stack=[seed]
        while stack:
            f=stack.pop()
            for e in f.edges:
                for other in e.link_faces:
                    if other in unseen:unseen.remove(other);group.append(other);stack.append(other)
        groups.append((sum(f.calc_area() for f in group),group))
    groups.sort(key=lambda a:a[0]);count=triangles(o);remove=[]
    for _,group in groups[:-1]:
        if count<=target:break
        if support(group):continue
        remove.extend(group);count-=sum(len(f.verts)-2 for f in group)
    if remove:bmesh.ops.delete(bm,geom=remove,context='FACES')
    bm.to_mesh(o.data);bm.free();decimate(o,target)
def finish(o):
    """Remove collapsed construction faces before export; UV every structural face."""
    bm=bmesh.new();bm.from_mesh(o.data);bmesh.ops.triangulate(bm,faces=list(bm.faces));bad=[f for f in bm.faces if f.calc_area()<1e-11]
    if bad:bmesh.ops.delete(bm,geom=bad,context='FACES')
    bmesh.ops.recalc_face_normals(bm,faces=list(bm.faces));bm.to_mesh(o.data);bm.free();o.data.update()
    uv=o.data.uv_layers.active or o.data.uv_layers.new(name='UVMap')
    for p in o.data.polygons:
        us=[uv.data[i].uv.copy() for i in p.loop_indices]
        if len(us)>2 and abs((us[1]-us[0]).cross(us[2]-us[0]))<1e-10:
            axes=sorted(range(3),key=lambda k:abs(p.normal[k]))[:2]
            for li in p.loop_indices:
                co=o.data.vertices[o.data.loops[li].vertex_index].co;uv.data[li].uv=(co[axes[0]],co[axes[1]])
    return len(bad)
def export_glb(o,path):
    bpy.ops.object.select_all(action='DESELECT');o.select_set(True);bpy.context.view_layer.objects.active=o;path.parent.mkdir(parents=True,exist_ok=True)
    raw=path.with_suffix('');bpy.ops.export_scene.gltf(filepath=str(raw),export_format='GLB',use_selection=True,export_yup=True,export_texcoords=True,export_normals=True,export_materials='EXPORT',export_extras=True,export_vertex_color='ACTIVE' if o.data.color_attributes.get('Wear') else 'NONE',export_all_vertex_colors=False,export_attributes=True)
    from glb import sanitize
    data,stats=sanitize(raw.read_bytes());path.write_bytes(gzip.compress(data,compresslevel=9,mtime=0));raw.unlink();return {'file':str(path.relative_to(OUT)).replace('\\','/'),'bytes':path.stat().st_size,'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),**stats}
def bounds(o):
    p=[o.matrix_world@v.co for v in o.data.vertices];return [[round(f(c[k] for c in p),5) for k in range(3)] for f in (min,max)]
def collision_hull(o,name):
    copy=o.copy();copy.data=o.data.copy();bpy.context.collection.objects.link(copy);copy.name='UCX_'+name
    bm=bmesh.new();bm.from_mesh(copy.data);bmesh.ops.convex_hull(bm,input=list(bm.verts),use_existing_faces=False)
    # Rebuild using the hull result only, avoiding disconnected interior surfaces.
    bm.free();bm=bmesh.new()
    for v in o.data.vertices:bm.verts.new(v.co)
    hull=bmesh.ops.convex_hull(bm,input=list(bm.verts),use_existing_faces=False)
    unused=[v for v in bm.verts if not v.link_faces]
    if unused:bmesh.ops.delete(bm,geom=unused,context='VERTS')
    bm.to_mesh(copy.data);bm.free();decimate(copy,180);finish(copy);copy.data.materials.clear();copy.data.materials.append(material('metal'));copy['collision_only']=True;return copy

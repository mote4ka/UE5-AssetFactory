"""Blender background import, fitted clean geometry, UV atlas, AO and UCX export."""
from pathlib import Path
import json
import sys
import time
from math import cos,sin,pi,sqrt
import bpy
import bmesh
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from prop_shapes import construct, measurements, collision

start = time.monotonic()
args = sys.argv[sys.argv.index("--")+1:]
out = Path(args[0])
m = json.loads((out/"manifest.json").read_text("utf-8"))
profile = m["mesh"]["profile"]
name = "SM_"+m["stem"]
dims = tuple(d/100 for d in m["mesh"]["dimensions_cm"])
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.unit_settings.system = "METRIC"
scene.unit_settings.scale_length = 1
for d in ("meshes","reports","export"):
    (out/d).mkdir(parents=True,exist_ok=True)


def save(label):
    result = bpy.ops.wm.save_as_mainfile(filepath=str(out/"meshes"/(label+".blend")),copy=True)
    if "FINISHED" not in result:
        raise RuntimeError(label)


def raw(path):
    if "FINISHED" not in bpy.ops.import_scene.gltf(filepath=str(path)):
        raise RuntimeError(f"Cannot import {path}")
    bpy.context.view_layer.update()
    arrays = []
    for obj in scene.objects:
        if obj.type!="MESH":
            continue
        coords = np.empty(len(obj.data.vertices)*3,dtype=np.float32)
        obj.data.vertices.foreach_get("co",coords)
        matrix = np.array(obj.matrix_world)
        arrays.append(coords.reshape(-1,3)@matrix[:3,:3].T+matrix[:3,3])
    save("RAW")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.scene.unit_settings.system = "METRIC"
    return np.concatenate(arrays)


def make(label,points,faces):
    data=bpy.data.meshes.new(label)
    data.from_pydata(points,[],faces)
    data.update()
    obj=bpy.data.objects.new(label,data)
    bpy.context.collection.objects.link(obj)
    return obj


def ambient(mesh):
    """Cosine-weighted hemisphere, low-discrepancy directions, 36 rays per vertex."""
    tree = BVHTree.FromPolygons([p.co for p in mesh.vertices],[tuple(f.vertices) for f in mesh.polygons],all_triangles=True)
    samples = []
    for i in range(36):
        f=(i+.5)/36
        samples.append(Vector((sqrt(f)*cos(i*2.39996),sqrt(f)*sin(i*2.39996),sqrt(1-f))))
    ao=[]
    for p in mesh.vertices:
        normal=p.normal
        rotate=normal.to_track_quat("Z","Y")
        origin=p.co+normal*.0011
        val=0.
        for sample in samples:
            distance=tree.ray_cast(origin,rotate@sample,.18)[3]
            if distance is not None:
                val+=1-distance/.18
        ao.append(1-.86*val/len(samples))
    return np.array(ao)


cloud = raw(Path(args[1])) if len(args)>1 else None
fit = measurements(profile,cloud)
model = construct(profile,fit,dims)
uv,rects,density = model.atlas()
low = make(name,model.vertices,model.faces)
mesh = low.data
for face in mesh.polygons:
    face.use_smooth=True
layer = mesh.uv_layers.new(name="UV0")
layer.data.foreach_set("uv",uv.astype(np.float32).reshape(-1))
mesh.update()
bm=bmesh.new()
bm.from_mesh(mesh)
bad = sum(not e.is_manifold or not e.is_contiguous for e in bm.edges)
flat = sum(f.calc_area()<1e-12 for f in bm.faces)
bm.free()
stats=dict(triangles=len(mesh.polygons),non_manifold_edges=bad,degenerate_faces=flat,
           min_m=np.min(model.vertices,axis=0).tolist(),max_m=np.max(model.vertices,axis=0).tolist())
a,b,c = uv.transpose(1,0,2)
area = abs((b[:,0]-a[:,0])*(c[:,1]-a[:,1])-(c[:,0]-a[:,0])*(b[:,1]-a[:,1]))*.5
if (flat or bad or stats["triangles"]>m["mesh"]["target_triangles"] or
        area.min()<1e-13 or uv.min()<0 or uv.max()>1):
    raise ValueError(f"Invalid {name}: {stats}, UV {area.min()}")
for i, (x,y,w,h) in enumerate(rects):
    for u,v,r,s in rects[:i]:
        if not (x+w<=u or y+h<=v or u+r<=x or v+s<=y):
            raise ValueError("UV island overlap")
normals = np.array([list(v.normal) for v in mesh.vertices])
curvature = np.zeros(len(mesh.vertices))
for e in mesh.edges:
    p,q = e.vertices
    v = np.dot(normals[p]-normals[q],np.subtract(model.vertices[p],model.vertices[q]))
    if v>0:
        diff = np.linalg.norm(normals[p]-normals[q])
        curvature[p] = max(curvature[p],diff)
        curvature[q] = max(curvature[q],diff)
np.savez(out/"meshes/fields.npz",points=model.vertices,faces=model.faces,uv=uv,rects=rects,
         ids=model.chart_ids,material=model.materials,normals=normals,ao=ambient(mesh),
         curvature=curvature,density=density)
bpy.context.view_layer.objects.active=low
low.select_set(True)
if cloud is None:
    save("RAW")
save("LOW")

hulls=collision(profile,dims,fit)
for index,points in enumerate(hulls):
    n=len(points)//2
    faces=[list(range(n)),list(reversed(range(n,2*n)))]
    for i in range(n):
        j=(i+1)%n
        faces.append((j,i,i+n,j+n))
    hull=make(f"UCX_{name}_{index:02}",points,faces)
    hull.select_set(True)
    hull.display_type="WIRE"
bpy.context.view_layer.update()
result=bpy.ops.export_scene.fbx(filepath=str(out/"export"/(name+".fbx")),use_selection=True,
    object_types={"MESH"},axis_forward="-Y",axis_up="Z",apply_unit_scale=True,global_scale=1.,
    use_mesh_modifiers=True,add_leaf_bones=False,bake_anim=False,use_tspace=True,mesh_smooth_type="FACE")
if "FINISHED" not in result:
    raise RuntimeError("FBX failed")
report = {name:stats,"profile":profile,"fit":fit,"test":False,"blender":bpy.app.version_string,
          "source":"Hunyuan3D" if cloud is not None else "procedural","hulls":hulls,
          "charts":len(rects),"uv_fraction":float(area.sum()),"density_per_m":density,
          "seconds":round(time.monotonic()-start,3)}
(out/"reports/blender.json").write_text(json.dumps(report,indent=2),"utf-8")
print("BAF",name,stats,fit)

"""Blender background job. Never open an existing scene in the running editor."""
import argparse
import bmesh
import bpy
import json
from pathlib import Path
import sys
import time
from mathutils import Matrix, Vector

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from geometry import topology

ROOT = HERE.parent
parser = argparse.ArgumentParser()
parser.add_argument("--manifest", type=Path, default=ROOT / "assets/concrete_block_01/manifest.json")
parser.add_argument("--glb", type=Path)
parser.add_argument("--test-block", action="store_true")
parser.add_argument("--calibrate", action="store_true")
parser.add_argument("--size", type=int)
parser.add_argument("--samples", type=int, default=32)
parser.add_argument("--cage-mm", type=float, default=5)
parser.add_argument("--rotate-z", type=float, default=0, help="Degrees after glTF import")
parser.add_argument("--synthetic-maps", action="store_true")
parser.add_argument("--geometry-only", action="store_true")
parser.add_argument("--out", type=Path)
parser.add_argument("--stage", choices=("high","low","fbx","transfer","color","roughness"))
args = parser.parse_args(sys.argv[sys.argv.index("--")+1:])
manifest = json.loads(args.manifest.read_text("utf-8"))
test = args.test_block or args.synthetic_maps or args.calibrate
surface = manifest["surface"].copy()
if args.test_block:
    surface.update(material="aged_concrete",tile_size_m=2.0)
size = args.size or surface["resolution"]
dims = tuple(x/100 for x in manifest["mesh"]["dimensions_cm"])
budget = manifest["mesh"]["target_triangles"]
if dims != (1.8, .45, .65):
    raise ValueError("P0 rectangular topology is calibrated to 180 x 45 x 65 cm")
stem = manifest["stem"]
out = args.out or (ROOT / "runtime/test_block" if test else args.manifest.resolve().parent)
if test and not out.resolve().is_relative_to(ROOT / "runtime"):
    raise ValueError("Keep calibration and synthetic data inside runtime/")
if args.glb and args.test_block:
    raise ValueError("Choose either --glb or --test-block")
for sub in ("meshes","textures/raw","export","reports"):
    (out / sub).mkdir(parents=True, exist_ok=True)
started = time.perf_counter()
report = {"cage_mm":args.cage_mm, "blender":bpy.app.version_string, "test":test, "synthetic_maps":args.synthetic_maps,
          "source":"test_block" if args.test_block else str(args.glb), "seconds":{}}


def finished(status):
    if 'FINISHED' not in status:
        raise RuntimeError(f"Blender operation failed: {status}")


def stamp(stage):
    report["seconds"][stage] = round(time.perf_counter()-started, 2)
    filename = f"blender_{args.stage}.json" if args.stage else "blender.json"
    (out/"reports"/filename).write_text(json.dumps(report,indent=2),"utf-8")
    print("BAF", stage, report["seconds"][stage], flush=True)


def select(*objects):
    bpy.context.view_layer.update()
    for selected in bpy.context.selected_objects:
        selected.select_set(False)
    for obj in objects:
        obj.hide_set(False)
        obj.select_set(True)
    bpy.context.view_layer.objects.active = objects[-1]


def save_scene(name):
    finished(bpy.ops.wm.save_as_mainfile(filepath=str(out/"meshes"/(name+".blend")), copy=True))


def export(name, *meshes):
    select(*meshes)
    finished(bpy.ops.export_scene.fbx(filepath=str(out/"export"/(name+".fbx")),
        use_selection=True, object_types={"MESH"}, axis_forward="-Y", axis_up="Z",
        apply_unit_scale=True, global_scale=1.0, use_mesh_modifiers=True,
        add_leaf_bones=False, bake_anim=False, use_tspace=True, mesh_smooth_type="FACE"))


def box(name, dimensions):
    finished(bpy.ops.mesh.primitive_cube_add(size=1, location=(0,0,dimensions[2]/2)))
    obj = bpy.context.object
    obj.name = name
    obj.dimensions = dimensions
    finished(bpy.ops.object.transform_apply(location=True, rotation=True, scale=True))
    return obj


def generated(name, step):
    vertices, triangles, uv, gap = topology(dims, step, .012, synthetic=args.test_block, profile=report.get("profile"))
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices, [], triangles)
    mesh.update()
    layer = mesh.uv_layers.new(name="UV0")
    layer.data.foreach_set("uv", [f for xy in uv for f in xy])
    for poly in mesh.polygons:
        poly.use_smooth = True
    ob = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(ob)
    return ob, gap


def bounds(mesh):
    lo = Vector(tuple(min(v.co[i] for v in mesh.vertices) for i in range(3)))
    hi = Vector(tuple(max(v.co[i] for v in mesh.vertices) for i in range(3)))
    return lo, hi


def inspect_mesh(obj, require_closed=False):
    mesh = obj.data
    mesh.calc_loop_triangles()
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bad = sum(not edge.is_manifold for edge in bm.edges)
    degenerate = sum(face.calc_area() < 1e-12 for face in bm.faces)
    bm.free()
    lo, hi = bounds(mesh)
    stats = {"triangles":len(mesh.loop_triangles), "non_manifold_edges":bad,
             "degenerate_faces":degenerate, "min_m":list(lo), "max_m":list(hi)}
    report[obj.name] = stats
    if not mesh.loop_triangles or (require_closed and (bad or degenerate)):
        raise ValueError(f"{obj.name}: {stats}")
    return stats


def import_high(path):
    if not path or not path.is_file():
        raise FileNotFoundError("Pass a reviewed --glb or explicitly use --test-block")
    finished(bpy.ops.import_scene.gltf(filepath=str(path.resolve())))
    save_scene("RAW")
    bpy.context.view_layer.update()
    vertices, triangles = [], []
    from math import radians
    rotation = Matrix.Rotation(radians(args.rotate_z), 4, 'Z')
    for obj in list(bpy.context.scene.objects):
        if obj.type == "MESH":
            offset = len(vertices)
            transform = rotation @ obj.matrix_world
            vertices.extend(transform @ v.co for v in obj.data.vertices)
            triangles.extend([offset+i for i in f.vertices] for f in obj.data.polygons)
        obj.hide_render = True
        obj.hide_set(True)
    if not triangles:
        raise ValueError("Empty GLB")
    mesh = bpy.data.meshes.new("HIGH")
    mesh.from_pydata(vertices, [], triangles)
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=0.00001)
    bmesh.ops.dissolve_degenerate(bm, edges=list(bm.edges), dist=.000005)
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context="VERTS")
    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    bm.to_mesh(mesh)
    bm.free()
    lo, hi = bounds(mesh)
    extent = hi-lo
    report["source_extent"] = list(extent)
    if min(extent)<1e-6 or extent.x<max(extent.y,extent.z):
        raise ValueError(f"Check orientation first, longest axis must be X: {extent}")
    for v in mesh.vertices:
        v.co = Vector([(v.co[i]-lo[i])*dims[i]/extent[i] for i in range(3)]) - Vector((dims[0]/2,dims[1]/2,0))
    mesh.update()
    obj = bpy.data.objects.new("HIGH", mesh)
    bpy.context.collection.objects.link(obj)
    return obj


finished(bpy.ops.wm.read_factory_settings(use_empty=True))
scene = bpy.context.scene
scene.unit_settings.system = "METRIC"
scene.unit_settings.scale_length = 1.0
if args.calibrate:
    cube = box("SM_AF_Cube", (1,1,1))
    export(cube.name, cube)
    control = box("SM_AF_Axes", (1.8,.45,.65))
    for vert in control.data.vertices:
        if vert.co.x > 0 and vert.co.z > .1:
            vert.co.z = .35
    hull = box("UCX_SM_AF_Axes_00",(1.8,.45,.65))
    export(control.name,control,hull)
    stamp("calibration")
    sys.exit(0)

margin = round(surface["bake_margin_px"]*size/surface["resolution"])
if not args.stage or args.stage == "high":
    if args.test_block:
        high, _ = generated("HIGH", .007)
        save_scene("RAW")
    else:
        high = import_high(args.glb)
        bpy.context.view_layer.update()
        from profile_fit import measure, fit
        high.name = "SOURCE"
        inspect_mesh(high)
        report["measurements"] = measure(high)
        report["profile"] = fit(report["measurements"])
        high.hide_render = True
        high.hide_set(True)
        high, _ = generated("HIGH", .006)
    select(high)
    inspect_mesh(high, True)
    save_scene("HIGH")
    stamp("high")
    if args.stage:
        sys.exit(0)
else:
    name = "HIGH" if args.stage == "low" else "LOW"
    finished(bpy.ops.wm.open_mainfile(filepath=str(out/"meshes"/(name+".blend")), load_ui=False))
    scene = bpy.context.scene
    high = scene.objects["HIGH"]
    report["profile"] = json.loads((out/"reports/blender_high.json").read_text("utf-8"))["profile"]
    if name == "LOW":
        low = scene.objects["SM_"+stem]
        gap = json.loads((out/"reports/blender_low.json").read_text("utf-8"))["uv_gap"]

if not args.stage or args.stage == "low":
    if args.test_block:
        step = .043
    else:
        from geometry import low_step
        step = low_step(dims,report["profile"],budget)
    low, gap = generated("SM_"+stem,step)
    report.update(step=step, uv_gap=gap, budget=budget)
    if not args.stage:
        report.update(uv_gap_px=round(gap*size,2), margin_px=margin, resolution=size)
    stats = inspect_mesh(low, True)
    if stats["triangles"] > budget:
        raise ValueError(f"LOW exceeds target {budget}")
    high.hide_render = True
    high.hide_set(True)
    select(low)
    save_scene("LOW")
    stamp("low")
    if args.stage:
        sys.exit(0)
if not args.stage or args.stage == "fbx":
    if args.test_block or manifest["mesh"]["collision"] == "box":
        hull = box("UCX_"+low.name+"_00",dims)
    else:
        p = report["profile"]
        # One convex envelope around the concrete body, spanning the underside clearance.
        sides = [(-.225,0),(.225,0),(.225,p["knee"]),(p["top_half"],p["height"]),
                 (-p["top_half"],p["height"]),(-.225,p["knee"])]
        points = [(x,y,z) for x in (-.9,.9) for y,z in sides]
        faces = [list(reversed(range(6))), list(range(6,12))]
        faces += [[i,(i+1)%6,6+(i+1)%6,i+6] for i in range(6)]
        data = bpy.data.meshes.new("UCX")
        data.from_pydata(points,[],faces)
        data.update()
        hull = bpy.data.objects.new("UCX_"+low.name+"_00",data)
        bpy.context.collection.objects.link(hull)
    report["collision"] = manifest["mesh"]["collision"]
    export(low.name,low,hull)
    hull.hide_render = True
    hull.hide_set(True)
    stamp("export")
    if args.stage:
        sys.exit(0)
if gap*size < 2*margin:
    raise ValueError("UV island margins would overlap")
report.update(uv_gap_px=round(gap*size,2), margin_px=margin, resolution=size)
if args.geometry_only:
    sys.exit(0)

scene.render.engine = "CYCLES"
scene.cycles.device = "CPU"
scene.cycles.samples = args.samples
scene.render.bake.margin = margin
scene.render.bake.cage_extrusion = args.cage_mm/1000
scene.render.bake.max_ray_distance = args.cage_mm*3/1000
scene.render.bake.normal_space = 'TANGENT'
scene.render.bake.use_clear = True
mat = bpy.data.materials.new("ConcreteBake")
mat.use_nodes = True
low.data.materials.append(mat)
nodes = mat.node_tree.nodes
links = mat.node_tree.links
nodes.clear()
target = nodes.new("ShaderNodeTexImage")
emission = nodes.new("ShaderNodeEmission")
output = nodes.new("ShaderNodeOutputMaterial")
links.new(emission.outputs[0],output.inputs["Surface"])
coords = nodes.new("ShaderNodeTexCoord")
mapping = nodes.new("ShaderNodeVectorMath")
mapping.operation = "SCALE"
mapping.inputs["Scale"].default_value = 1/surface["tile_size_m"]
links.new(coords.outputs["Object"],mapping.inputs[0])


def bake(name, kind, transfer=False):
    high.hide_render = not transfer
    if transfer:
        select(high,low)
    else:
        high.hide_set(True)
        select(low)
    scene.render.bake.use_selected_to_active = transfer
    dest = bpy.data.images.new(name, width=size, height=size, alpha=False, float_buffer=False)
    dest.colorspace_settings.name = "sRGB" if name == "BaseColor" else "Non-Color"
    target.image = dest
    for node in nodes:
        node.select = node == target
    nodes.active = target
    finished(bpy.ops.object.bake(type=kind))
    dest.file_format = "PNG"
    dest.filepath_raw = str(out/"textures/raw"/(name+".png"))
    dest.save()
    if not Path(dest.filepath_raw).is_file():
        raise RuntimeError(f"Bake missing {name}")
    stamp(name)


transfer_maps = args.stage in (None, "transfer")
# Verify Selected to Active independently from the LOW albedo.
if transfer_maps and not args.test_block:
    transfer = bpy.data.materials.new("ProjectionProbe")
    transfer.use_nodes = True
    tree = transfer.node_tree
    tree.nodes.clear()
    light = tree.nodes.new("ShaderNodeEmission")
    light.inputs["Color"].default_value = (1,1,1,1)
    target_shader = tree.nodes.new("ShaderNodeOutputMaterial")
    tree.links.new(light.outputs[0],target_shader.inputs["Surface"])
    high.data.materials.clear()
    high.data.materials.append(transfer)
    scene.render.bake.margin = 0
    bake("Coverage","EMIT",True)
    scene.render.bake.margin = margin
    high.data.materials.clear()

if transfer_maps:
    bake("NormalGL","NORMAL",True)
    bake("AO","AO",True)
for channel, stage in (("BaseColor","color"),("Roughness","roughness")):
    if args.stage and args.stage != stage:
        continue
    tex = nodes.new("ShaderNodeTexImage")
    folder = ROOT/"runtime/synthetic" if args.synthetic_maps else ROOT/"materials"/surface["material"]/"maps"
    tex.image = bpy.data.images.load(str(folder/(channel+".png")))
    tex.image.colorspace_settings.name = "sRGB" if channel == "BaseColor" else "Non-Color"
    tex.projection = "BOX"
    tex.projection_blend = .14
    links.new(mapping.outputs[0],tex.inputs["Vector"])
    color = tex.outputs["Color"]
    if not args.test_block:
        sep = nodes.new("ShaderNodeSeparateXYZ")
        links.new(coords.outputs["UV"],sep.inputs[0])
        mask = nodes.new("ShaderNodeMath")
        mask.operation = "MULTIPLY"
        for axis,limit in enumerate((.78,.59)):
            compare = nodes.new("ShaderNodeMath")
            compare.operation = "GREATER_THAN"
            compare.inputs[1].default_value = limit
            links.new(sep.outputs[axis],compare.inputs[0])
            links.new(compare.outputs[0],mask.inputs[axis])
        # Matte oxidized lifting eyes. These UVs are outside the six concrete charts.
        tint = nodes.new("ShaderNodeMixRGB")
        tint.blend_type = "MULTIPLY"
        tint.inputs[0].default_value = 1
        tint.inputs[2].default_value = (.61,.64,.68,1) if channel == "BaseColor" else (1,1,1,1)
        links.new(color,tint.inputs[1])
        bars = nodes.new("ShaderNodeMixRGB")
        bars.blend_type = "MULTIPLY"
        links.new(mask.outputs[0],bars.inputs[0])
        links.new(tint.outputs[0],bars.inputs[1])
        bars.inputs[2].default_value = (.27,.115,.065,1) if channel == "BaseColor" else (.9,.9,.9,1)
        color = bars.outputs[0]
    links.new(color,emission.inputs["Color"])
    bake(channel,"EMIT")
    nodes.remove(tex)
stamp("done")

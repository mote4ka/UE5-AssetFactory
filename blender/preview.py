"""Blender Cycles previews of the actual exported FBX and DirectX textures."""
import argparse
import bpy
import json
from mathutils import Vector
from pathlib import Path
import sys

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--out",type=Path,required=True)
parser.add_argument("--fast",action="store_true")
mode = parser.add_mutually_exclusive_group()
mode.add_argument("--relief",action="store_true",help="Compare procedural grain against the current UE export")
mode.add_argument("--inspect-glb",type=Path)
args = parser.parse_args(sys.argv[sys.argv.index("--")+1:])
asset = args.out.resolve()
dest = asset/"previews"
dest.mkdir(parents=True,exist_ok=True)
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.render.engine = "CYCLES"
scene.cycles.device = "CPU"
scene.cycles.samples = 4 if args.fast else 12
scene.cycles.use_denoising = True
scene.render.resolution_x = 768 if args.fast else 1280
scene.render.resolution_y = 480 if args.fast else 800
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = "PNG"
scene.render.image_settings.color_mode = "RGB"
scene.view_settings.view_transform = "AgX"
scene.world = bpy.data.worlds.new("Overcast")
scene.world.color = (.35,.39,.45)
folder = asset/"export"
stem = "ConcreteBlock_01"


def material(name,color,roughness=.8):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    shader = mat.node_tree.nodes.get("Principled BSDF")
    shader.inputs["Base Color"].default_value = (*color,1)
    shader.inputs["Roughness"].default_value = roughness
    return mat,shader


def assign(obj,mat):
    obj.data.materials.clear()
    obj.data.materials.append(mat)


def face(obj,target):
    obj.rotation_euler = (Vector(target)-obj.location).to_track_quat("-Z","Y").to_euler()


def light(name,position,energy,radius,color):
    data = bpy.data.lights.new(name,"AREA")
    ob = bpy.data.objects.new(name,data)
    scene.collection.objects.link(ob)
    data.energy = energy
    data.shape = "DISK"
    data.size = radius
    data.color = color
    ob.location = position
    face(ob,(0,0,.25))
    return ob


def links(mat,shader):
    add = mat.node_tree.nodes.new
    link = mat.node_tree.links.new
    def map_output(tag):
        node = add("ShaderNodeTexImage")
        node.image = bpy.data.images.load(str(folder/f"T_{stem}_{tag}.png"))
        node.image.colorspace_settings.name = "sRGB" if tag=="BC" else "Non-Color"
        return node.outputs["Color"]
    link(map_output("BC"),shader.inputs["Base Color"])
    split = add("ShaderNodeSeparateColor")
    link(map_output("ORM"),split.inputs[0])
    link(split.outputs[1],shader.inputs["Roughness"])
    link(split.outputs[2],shader.inputs["Metallic"])
    # Convert the exported DirectX map back to Blender's tangent convention for display.
    flip = add("ShaderNodeVectorMath")
    flip.operation = "MULTIPLY_ADD"
    flip.inputs[1].default_value = (1,-1,1)
    flip.inputs[2].default_value = (0,1,0)
    link(map_output("N"),flip.inputs[0])
    normal = add("ShaderNodeNormalMap")
    link(flip.outputs[0],normal.inputs["Color"])
    if args.relief:
        # A local, illustrative grain in metres, independent of atlas UV seams.
        height = add("ShaderNodeTexNoise")
        height.inputs["Scale"].default_value = 280
        height.inputs["Detail"].default_value = 3
        height.inputs["Roughness"].default_value = .68
        pos = add("ShaderNodeNewGeometry")
        link(pos.outputs["Position"],height.inputs["Vector"])
        bump = add("ShaderNodeBump")
        bump.name = "ConcreteRelief"
        bump.inputs["Distance"].default_value = .003
        link(normal.outputs[0],bump.inputs["Normal"])
        link(height.outputs["Fac"],bump.inputs["Height"])
        link(bump.outputs[0],shader.inputs["Normal"])
    else:
        link(normal.outputs[0],shader.inputs["Normal"])


if args.inspect_glb:
    bpy.ops.import_scene.gltf(filepath=str(args.inspect_glb.resolve()))
    items = [o for o in scene.objects if o.type=="MESH"]
    bpy.context.view_layer.update()
    world = [o.matrix_world @ v.co for o in items for v in o.data.vertices]
    lo = Vector([min(v[i] for v in world) for i in range(3)])
    hi = Vector([max(v[i] for v in world) for i in range(3)])
    center = (lo+hi)*.5
    scale = 1.8/max(hi-lo)
    print("SOURCE",lo,hi,flush=True)
    for o in items:
        transform = o.matrix_world.copy()
        o.parent = None
        o.matrix_world.identity()
        o.location = (0,0,0)
        o.rotation_euler=(0,0,0)
        o.scale=(1,1,1)
        for v in o.data.vertices:
            v.co=(transform @ v.co-center)*scale+Vector((0,0,.33))
        assign(o,material("Raw",(.45,.43,.39))[0])
else:
    bpy.ops.import_scene.fbx(filepath=str(folder/f"SM_{stem}.fbx"),use_custom_normals=True)
    mesh = bpy.data.objects["SM_"+stem]
    hull = bpy.data.objects["UCX_SM_"+stem+"_00"]
    hull.hide_render=True
    mat,bsdf = material("Concrete",(.35,.34,.33))
    assign(mesh,mat)
    links(mat,bsdf)
    bpy.ops.mesh.primitive_plane_add(size=200, location=(0,0,-.002))
    assign(bpy.context.object,material("Ground",(.095,.111,.14))[0])

key = light("Key",(-2.8,-2.1,3.8),440,2.4,(1,.91,.80))
fill = light("Fill",(2,-1,2.8),110,2,(.74,.84,1))
rim = light("Top",(0,2.1,2.9),250,2,(.91,.96,1))
bpy.ops.object.camera_add()
cam = bpy.context.object
scene.camera = cam
cam.data.clip_start = .01
views = {}
def render(name,pos,target=(0,0,.31),lens=55,ortho=0):
    cam.location = pos
    cam.data.lens = lens
    cam.data.type = "ORTHO" if ortho else "PERSP"
    if ortho:
        cam.data.ortho_scale = ortho
    face(cam,target)
    scene.render.filepath = str(dest/(name+".png"))
    if "FINISHED" not in bpy.ops.render.render(write_still=True):
        raise RuntimeError(name)
    views[name] = {"source":"Blender Cycles","camera_m":list(pos),"target_m":list(target)}
    print("RENDER",name,flush=True)


if args.relief:
    rim.data.energy = 35
    fill.data.energy = 28
    key.data.size = .34
    key.data.energy = 255
    for side,x in (("left",-1.65),("right",2.5)):
        key.location = (x,-.60,.79)
        face(key,(.55,-.19,.42))
        for mode,strength in (("export",0.),("bump",.55)):
            mat.node_tree.nodes["ConcreteRelief"].inputs["Strength"].default_value = strength
            name = f"relief_{side}_{mode}"
            render(name,(.704,-.708,.581),(.55,-.14,.42),64)
            views[name].update(strength=strength,distance_m=.003,key_x_m=x,
                               height_source="Noise Texture, world position in metres",scale=280,detail=3,roughness=.68)
elif args.inspect_glb:
    render("raw_three_quarter",(2.25,-3.4,1.8),lens=50)
    render("raw_back",(-2.25,3.4,-1),lens=50)
    render("raw_top",(0,0,4),ortho=3.0)
else:
    render("three_quarter",(2.1,-3.05,1.48),lens=60)
    if not args.fast:
        render("front",(0,-4,.32),ortho=2.32)
        render("back",(0,4,.32),ortho=2.32)
        render("side",(4,0,.32),ortho=1.44)
        render("pedestrian",(1.6,-2.45,1.64),lens=42)
        render("car",(-2.9,-3.75,1.14),lens=43)
        key.location = (-1.9,-.45,.96)
        face(key,(.5,-.22,.55))
        key.data.size = .48
        key.data.energy = 240
        render("grazing",(.98,-1.15,.84),(.55,-.225,.49),54)
        key.location = (2.1,-.55,.9)
        face(key,(.5,-.22,.55))
        render("grazing_reverse",(.98,-1.15,.84),(.55,-.225,.49),54)
        hull.hide_render = False
        edges = hull.modifiers.new("UCX wireframe","WIREFRAME")
        edges.thickness = .008
        edges.use_even_offset = True
        green,shader = material("UCX",(.02,.85,.16))
        shader.inputs["Emission Color"].default_value = (.02,.85,.16,1)
        shader.inputs["Emission Strength"].default_value = 1.8
        assign(hull,green)
        render("ucx",(2.1,-3.05,1.48),lens=60)
(dest/("relief.json" if args.relief else ("raw_views.json" if args.inspect_glb else "views.json"))).write_text(json.dumps(views,indent=2),"utf-8")

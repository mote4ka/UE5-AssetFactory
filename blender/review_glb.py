"""Two neutral inspection renders for a raw local GLB before selecting it."""
from pathlib import Path
import sys
import bpy
from mathutils import Vector

source = Path(sys.argv[sys.argv.index("--")+1]).resolve()
if source.suffix.lower()!=".glb" or source.parent.name!="generated" or not source.is_file():
    raise ValueError("Expected the GLB of a generated candidate")
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=str(source))
scene = bpy.context.scene
bpy.context.view_layer.update()
points = [o.matrix_world @ Vector(v) for o in scene.objects if o.type=="MESH" for v in o.bound_box]
lo = Vector([min(p[i] for p in points) for i in range(3)])
hi = Vector([max(p[i] for p in points) for i in range(3)])
center = (lo+hi)*.5
radius = (hi-lo).length*.5
if not radius:
    raise ValueError("Empty GLB bounds")
scene.render.engine = "CYCLES"
scene.cycles.device = "CPU"
scene.cycles.samples = 4
scene.render.resolution_x = 960
scene.render.resolution_y = 600
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = "PNG"
scene.world = bpy.data.worlds.new("Neutral")
scene.world.color = (.19,.22,.26)
clay = bpy.data.materials.new("Clay")
clay.diffuse_color = (.6,.6,.6,1)
scene.view_layers[0].material_override = clay
for direction,energy in [((-1,-2,3),3.5),((1,2,-2),2.3),((2,1,1),1.2)]:
    bpy.ops.object.light_add(type="SUN")
    sun = bpy.context.object
    sun.rotation_euler = (-Vector(direction)).to_track_quat("-Z","Y").to_euler()
    sun.data.energy = energy
bpy.ops.object.camera_add()
cam = scene.camera = bpy.context.object
cam.data.type = "ORTHO"
for name,direction in [("front",(1,-2,.92)),("underside",(-1,2,-.9))]:
    cam.location = center+Vector(direction).normalized()*radius*4
    cam.rotation_euler = (center-cam.location).to_track_quat("-Z","Y").to_euler()
    bpy.context.view_layer.update()
    local = [cam.matrix_world.inverted()@v for v in points]
    cam.data.ortho_scale = 2.12*max(max(abs(v.x),abs(v.y)*1.6) for v in local)
    scene.render.filepath = str(source.with_name(source.stem+"_"+name+".png"))
    bpy.ops.render.render(write_still=True)

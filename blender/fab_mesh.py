"""Blender background import and studio render for a single cached Fab FBX."""
import json
from pathlib import Path
import sys

import bpy
from mathutils import Vector

folder, normal = sys.argv[sys.argv.index("--") + 1:]
folder = Path(folder).resolve()
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
bpy.ops.import_scene.fbx(filepath=str(folder / "mesh.fbx"), use_anim=False,
                         use_custom_props=False, use_image_search=False, use_custom_normals=True)
objects = [ob for ob in scene.objects if ob.type == "MESH"]
if not objects or not all(ob.data.polygons for ob in objects):
    raise ValueError("Empty FBX mesh")
for ob in scene.objects:
    if ob.type != "MESH":
        ob.hide_render = True
bpy.context.view_layer.update()


def bounds(rotation=None):
    # Stream vertices so dense LODs don't allocate a Python object per vertex.
    lo = Vector((float("inf"),) * 3)
    hi = -lo
    for ob in objects:
        matrix = ob.matrix_world
        if rotation is not None:
            matrix = rotation.to_matrix().to_4x4() @ matrix
        for vertex in ob.data.vertices:
            p = matrix @ vertex.co
            for i in range(3):
                lo[i] = min(lo[i], p[i])
                hi[i] = max(hi[i], p[i])
    return lo, hi


lo, hi = bounds()
center = (lo + hi) / 2
span = (hi - lo).length
if not 1e-5 < span < 10000:
    raise ValueError("Unexpected FBX scale")
uv = all(ob.data.uv_layers.active is not None for ob in objects)
for ob in objects:
    ob.data.calc_loop_triangles()
stats = dict(blender=bpy.app.version_string, objects=len(objects), vertices=sum(len(ob.data.vertices) for ob in objects), uv0=uv,
             triangles=sum(len(ob.data.loop_triangles) for ob in objects),
             dimensions_cm=[round(x * 100, 4) for x in hi - lo], applied=[])
# Use local maps only. Pack pixels into the .blend before moving the staging directory.
mat = bpy.data.materials.new("Fab preview")
mat.use_nodes = True
nodes, links = mat.node_tree.nodes, mat.node_tree.links
shader = nodes.get("Principled BSDF")
shader.inputs["Base Color"].default_value = (.31, .315, .32, 1)
shader.inputs["Roughness"].default_value = .73
for i, (name, socket) in enumerate((("BaseColor", "Base Color"), ("Roughness", "Roughness"),
                                    ("Metallic", "Metallic"), ("Normal", "Normal"))):
    path = folder / (name + ".png")
    if not uv or not path.is_file():
        continue
    tex = nodes.new("ShaderNodeTexImage")
    tex.location = (-1050, 360 - i * 320)
    tex.image = bpy.data.images.load(str(path))
    tex.image.colorspace_settings.name = "sRGB" if name == "BaseColor" else "Non-Color"
    tex.image.pack()
    tex.image.filepath = "//" + path.name
    out = tex.outputs["Color"]
    if name == "Normal":
        if normal == "directx":
            flip = nodes.new("ShaderNodeVectorMath")
            flip.operation = "MULTIPLY_ADD"
            flip.location = (-720, -600)
            flip.inputs[1].default_value = (1, -1, 1)
            flip.inputs[2].default_value = (0, 1, 0)
            links.new(out, flip.inputs[0])
            out = flip.outputs[0]
        nm = nodes.new("ShaderNodeNormalMap")
        nm.location = (-475, -600)
        links.new(out, nm.inputs["Color"])
        out = nm.outputs["Normal"]
    links.new(out, shader.inputs[socket])
    stats["applied"].append(name)
for ob in objects:
    ob.data.materials.clear()
    ob.data.materials.append(mat)
    for face in ob.data.polygons:
        face.material_index = 0

# Render at the measured size. Aim and frame based on projected vertex bounds.
scene.render.engine = "CYCLES"
scene.cycles.device = "CPU"
scene.cycles.samples = 20
scene.cycles.use_denoising = True
scene.render.resolution_x = 1280
scene.render.resolution_y = 840
scene.render.resolution_percentage = 100
scene.world = bpy.data.worlds.new("Studio")
scene.world.color = (.25, .285, .35)
bpy.ops.mesh.primitive_plane_add(size=span * 20, location=(center.x, center.y, lo.z - span * .0002))
ground = bpy.data.materials.new("Slate")
ground.diffuse_color = (.065, .082, .098, 1)
bpy.context.object.data.materials.append(ground)
for offset, power, size, tint in (((-1.6, -.9, 1.65), 115, .95, (1, .9, .78)),
                                  ((1, 1.3, .92), 68, 1.2, (.78, .88, 1)),
                                  ((.72, -1, .55), 14, .92, (.88, .95, 1))):
    bpy.ops.object.light_add(type="AREA", location=center + Vector(offset) * span)
    lamp = bpy.context.object
    lamp.data.energy = power * span**2
    lamp.data.size = span * size
    lamp.data.color = tint
    lamp.rotation_euler = (center - lamp.location).to_track_quat("-Z", "Y").to_euler()
direction = Vector((.44, -1, .71)).normalized()
bpy.ops.object.camera_add(location=center + direction * span * 3)
cam = scene.camera = bpy.context.object
cam.data.type = "ORTHO"
cam.data.clip_start = span * .002
cam.data.clip_end = span * 30
rot = (-direction).to_track_quat("-Z", "Y")
cam.rotation_euler = rot.to_euler()
left, right = bounds(rot.inverted())
offset = (left + right) / 2 - rot.inverted() @ center
cam.location += rot @ Vector((offset.x, offset.y, 0))
cam.data.ortho_scale = 1.21 * max(right.x - left.x, (right.y - left.y) * 1280 / 840)
scene.render.image_settings.file_format = "PNG"
scene.render.filepath = "//preview.png"
bpy.ops.object.select_all(action="DESELECT")
for ob in objects:
    ob.select_set(True)
bpy.context.view_layer.objects.active = objects[0]
bpy.ops.wm.save_as_mainfile(filepath=str(folder / "mesh.blend"), relative_remap=False)
bpy.ops.render.render(write_still=True)
(folder / "metrics.json").write_text(json.dumps(stats, indent=2, allow_nan=False), "utf-8")

"""Export only the reconstructed dense mesh to the isolated Nanite test project."""
from pathlib import Path
import sys
import json
import bpy

high,out = map(Path,sys.argv[sys.argv.index("--")+1:])
bpy.ops.wm.open_mainfile(filepath=str(high),load_ui=False)
bpy.ops.object.select_all(action="DESELECT")
obj=bpy.context.scene.objects["HIGH"]
obj.hide_set(False)
obj.hide_render=False
obj.select_set(True)
bpy.context.view_layer.objects.active=obj
obj.name="SM_BAF_Dense"
obj.data.calc_loop_triangles()
(out/"dense_source.json").write_text(json.dumps({"triangles":len(obj.data.loop_triangles)}),"utf-8")
result=bpy.ops.export_scene.fbx(filepath=str(out/"SM_BAF_Dense.fbx"),use_selection=True,
    object_types={"MESH"},axis_forward="-Y",axis_up="Z",apply_unit_scale=True,global_scale=1.,
    use_mesh_modifiers=True,add_leaf_bones=False,bake_anim=False,use_tspace=True,mesh_smooth_type="FACE")
if "FINISHED" not in result:
    raise RuntimeError("FBX failed")

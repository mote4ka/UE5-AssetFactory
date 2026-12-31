"""Run in the P3 project copy only. Reuse the saved lighting and floor from P2."""
import json
import math
import os
from pathlib import Path
import re
import time
import traceback

import unreal as ue

ROOT = Path(__file__).resolve().parents[1]
RUN = os.environ["BAF_RUN"]
if not re.fullmatch(r"\d{8}T\d{6}Z-[a-f0-9]{8}", RUN) or os.environ["BAF_SCENE"]!="variations":
    raise ValueError("Invalid P3 run")
WORK = ROOT/"runtime/p1/concrete_block_01/sandbox"/RUN/"validation"
OUT = ROOT/"assets/concrete_block_01/reports/p1"/RUN
if Path(ue.Paths.convert_relative_path_to_full(ue.Paths.project_dir())).resolve()!=WORK.resolve():
    raise RuntimeError("P3 requires the disposable validation project")

inputs = json.loads((OUT/"inputs.json").read_text("utf-8"))
folder = "/Game/BAF_P3"
editor = ue.get_editor_subsystem(ue.UnrealEditorSubsystem)
levels = ue.get_editor_subsystem(ue.LevelEditorSubsystem)
actors = ue.get_editor_subsystem(ue.EditorActorSubsystem)
assets = ue.EditorAssetLibrary
tools = ue.AssetToolsHelpers.get_asset_tools()
edit = ue.MaterialEditingLibrary
V = ue.Vector
report = dict(engine=ue.SystemLibrary.get_engine_version(), actors=[], decals=[], resources={},
              cameras={}, times_ms={})
state = dict(index=0, phase="place", mode=None, start=time.perf_counter())
copies = []
resources = {"/Game/"+path[:-7] for path in inputs["packages"]}


def command(line):
    ue.SystemLibrary.execute_console_command(editor.get_editor_world(), line)


def new(name, cls, factory):
    obj = tools.create_asset(name, folder, cls, factory())
    if not obj:
        raise RuntimeError("Could not create "+name)
    return obj


def save(obj):
    path = obj.get_path_name().split(".")[0]
    if not path.startswith(folder+"/") or not assets.save_loaded_asset(obj, only_if_is_dirty=False):
        raise RuntimeError("Cannot save "+path)
    resources.add(path)
    return obj


def instance(name, parent):
    mat = new("MI_"+name, ue.MaterialInstanceConstant, ue.MaterialInstanceConstantFactoryNew)
    edit.set_material_instance_parent(mat, parent)
    return mat


def readback(mi, values):
    observed = {}
    for key, expected in values.items():
        if key=="Tint":
            color = edit.get_material_instance_vector_parameter_value(mi, key)
            value = [color.r, color.g, color.b]
            pairs = zip(value, expected, strict=True)
        else:
            value = edit.get_material_instance_scalar_parameter_value(mi, key)
            pairs = [(value, expected)]
        if not all(math.isclose(a, b, abs_tol=1e-5) for a,b in pairs):
            raise RuntimeError(f"Incorrect {key} on {mi}: {value}")
        observed[key] = value
    return observed


def populate():
    if not levels.load_level("/Game/Maps/L_AssetShowcase"):
        raise RuntimeError("P2 showcase missing")
    scene = actors.get_all_level_actors()
    for row in inputs["stations"]:
        mesh = assets.load_asset(row["mesh"])
        base = assets.load_asset(row["mi"])
        if not mesh or not base or mesh.get_material(0)!=base:
            raise RuntimeError("Unexpected source material on "+row["id"])
        original, = [a for a in scene if a.get_actor_label()=="BAF_"+row["id"]]
        for col, pos in enumerate(row["positions"]):
            rot = ue.Rotator(0, 0, row["yaw"])
            if col==1:
                obj = original
                obj.set_actor_location_and_rotation(V(*pos), rot, False, True)
            else:
                obj = actors.spawn_actor_from_object(mesh, V(*pos), rot)
            obj.set_actor_label(f"P3_{row['id']}_{col}")
            comp = obj.get_component_by_class(ue.StaticMeshComponent)
            if (comp.get_editor_property("static_mesh")!=mesh or comp.get_material(0)!=base
                    or obj.get_actor_scale3d()!=V(1,1,1) or obj.get_actor_location()!=V(*pos)):
                raise RuntimeError(f"Invalid actor {obj}")
            copies.append((row, col, comp, mesh, base))
            report["actors"].append(dict(id=row["id"], column=col, position=pos,
                                         base=readback(base, row["finishes"][1])))


def vary():
    for record, (row, col, comp, mesh, base) in zip(report["actors"], copies, strict=True):
        values = row["finishes"][col]
        mat = base
        if col!=1:
            mat = instance(f"{row['id']}_{col}", base)
            for key, value in values.items():
                if key=="Tint":
                    edit.set_material_instance_vector_parameter_value(mat, key, ue.LinearColor(*value, 1))
                else:
                    edit.set_material_instance_scalar_parameter_value(mat, key, value)
            edit.update_material_instance(mat)
            save(mat)
            comp.set_material(0, mat)
        if comp.get_material(0)!=mat or mesh.get_material(0)!=base:
            raise RuntimeError("Unexpected mesh or component override")
        record.update(mi=mat.get_path_name(), actual=readback(mat, values))


def import_graphic(name):
    task = ue.AssetImportTask()
    for key, value in dict(filename=str(OUT/(name+".png")), destination_path=folder,
                           destination_name="T_"+name, automated=True, save=False,
                           replace_existing=False).items():
        task.set_editor_property(key, value)
    tools.import_asset_tasks([task])
    tex, = task.get_objects()
    if not isinstance(tex, ue.Texture2D) or tex.get_name()!="T_"+name:
        raise RuntimeError("Invalid decal texture "+name)
    tex.set_editor_property("srgb", True)
    return save(tex)


def decal_master(texture):
    mat = new("M_Overprint", ue.Material, ue.MaterialFactoryNew)
    # Each property edit can trigger a compile. Opaque is invalid for Deferred Decal.
    mat.set_editor_property("blend_mode", ue.BlendMode.BLEND_TRANSLUCENT)
    mat.set_editor_property("material_domain", ue.MaterialDomain.MD_DEFERRED_DECAL)
    node = edit.create_material_expression(mat, ue.MaterialExpressionTextureSampleParameter2D, -500, 0)
    node.set_editor_property("parameter_name", "Print")
    node.set_editor_property("texture", texture)
    if not edit.connect_material_property(node, "RGB", ue.MaterialProperty.MP_BASE_COLOR):
        raise RuntimeError("Decal color connection failed")
    opacity = edit.create_material_expression(mat, ue.MaterialExpressionConstant, -300, 240)
    opacity.set_editor_property("r", 1.)
    if not edit.connect_material_property(opacity, "", ue.MaterialProperty.MP_OPACITY):
        raise RuntimeError("Decal opacity connection failed")
    edit.recompile_material(mat)
    return save(mat)


def decals():
    master = None
    for row in inputs["stations"]:
        for mark in row["marks"]:
            name = mark["name"]
            tex = import_graphic(name)
            if master is None:
                master = decal_master(tex)
            mat = instance(name, master)
            edit.set_material_instance_texture_parameter_value(mat, "Print", tex)
            edit.update_material_instance(mat)
            save(mat)
            origin = row["positions"][mark["column"]]
            pos = [a+b for a,b in zip(origin, mark["offset"], strict=True)]
            w,h = mark["size"]
            # UE projects texture U along local Z and V along local Y.
            actor = actors.spawn_actor_from_class(ue.DecalActor, V(*pos), ue.Rotator(90, 0, 90))
            actor.set_actor_label("P3_"+name)
            comp = actor.get_component_by_class(ue.DecalComponent)
            comp.set_editor_property("decal_size", V(15, h/2, w/2))
            comp.set_editor_property("fade_screen_size", 0.)
            comp.set_decal_material(mat)
            if comp.get_decal_material()!=mat or edit.get_material_instance_texture_parameter_value(mat, "Print")!=tex:
                raise RuntimeError("Decal override failed: "+name)
            report["decals"].append(dict(name=name, position=pos, code=mark["code"], mi=mat.get_path_name()))
    if not ue.EditorLoadingAndSavingUtils.save_map(editor.get_editor_world(), folder+"/L_Variations"):
        raise RuntimeError("Cannot save sandbox level")


def place(shot):
    mode = shot["mode"]
    if state["mode"]!=mode:
        {"base":populate, "mi":vary, "labels":decals}[mode]()
        report["resources"][mode] = sorted(resources)
        actors.select_nothing()
        state["mode"] = mode
    row = inputs["stations"][shot["station"]]
    location = V(*row["cameras"][shot["view"]])
    rotation = ue.MathLibrary.find_look_at_rotation(location, V(*row["target"]))
    editor.set_level_viewport_camera_info(location, rotation)
    state.update(phase="settle", placed=time.perf_counter(), frames=0)


def finish(error=None):
    if error:
        ue.log_error(error)
    report.update(ok=not error, error=error)
    (OUT/"variations.json").write_text(json.dumps(report, indent=2), "utf-8")
    if "handle" in state:
        ue.unregister_slate_post_tick_callback(state["handle"])
    ue.EditorPythonScripting.set_keep_python_script_alive(False)


def tick(dt):
    # UE can pump Slate recursively while importing, saving or capturing a screenshot.
    if state.get("busy"):
        return
    state["busy"] = True
    try:
        now = time.perf_counter()
        shot = inputs["shots"][state["index"]]
        key = shot["key"]
        path = OUT/(key+".png")
        phase = state["phase"]
        if now-state["start"]>600:
            raise TimeoutError(f"{key} {phase}")
        if phase=="place":
            place(shot)
        elif phase=="settle":
            state["frames"] += 1
            if state["frames"]>=24 and now-state["placed"]>=(4.5 if shot["station"]==0 and shot["view"]=="eye" else 1.5):
                report["times_ms"][key] = []
                state.update(phase="sample", last=now)
        elif phase=="sample":
            times = report["times_ms"][key]
            times.append(round(1000*(now-state["last"]), 4))
            state["last"] = now
            if len(times)==100:
                p, r = editor.get_level_viewport_camera_info()
                report["cameras"][key] = [round(v, 5) for v in (p.x, p.y, p.z, r.pitch, r.yaw, r.roll)]
                state["task"] = ue.AutomationLibrary.take_high_res_screenshot(1920, 960, str(path), delay=.5)
                state.update(phase="wait")
        elif phase=="wait" and path.exists() and path.stat().st_size>1000 and state["task"].is_task_done():
            state["index"] += 1
            done = state["index"]==len(inputs["shots"])
            if done or inputs["shots"][state["index"]]["mode"]!=shot["mode"]:
                ue.log("P3_MEMORY_BEGIN "+shot["mode"])
                for cls in ("MaterialInstanceConstant", "Texture2D", "Material", "StaticMesh"):
                    command("obj list class="+cls)
                ue.log("P3_MEMORY_END")
            if done:
                finish()
            else:
                state["phase"] = "place"
    except Exception:
        finish(traceback.format_exc())
    finally:
        state["busy"] = False


try:
    for option in ("Editor.AsyncTextureCompilation 0", "viewmode lit", "r.Shadow.Virtual.Enable 0",
                   "t.MaxFPS 0", "r.VSyncEditor 0", "r.ScreenPercentage 100", "r.MotionBlurQuality 0",
                   "r.Streaming.FullyLoadUsedTextures 1", "sg.ShadowQuality 3", "r.ShadowQuality 5",
                   "r.Shadow.CSM.MaxCascades 4", "r.Shadow.MaxCSMResolution 2048",
                   "r.Shadow.RadiusThreshold .005", "showflag.DynamicShadows 1",
                   "r.Tonemapper.Sharpen 0.7", "r.MaxAnisotropy 8"):
        command(option)
    ue.EditorPythonScripting.set_keep_python_script_alive(True)
    state["handle"] = ue.register_slate_post_tick_callback(tick)
except Exception:
    finish(traceback.format_exc())
    raise

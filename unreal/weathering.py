"""Save, reopen and measure P4 in the disposable AssetValidation copy."""
import json
import math
import os
from pathlib import Path
import re
import sys
import time
import traceback
import unreal as ue

ROOT = Path(__file__).resolve().parents[1]
RUN = os.environ["BAF_RUN"]
MODE = os.environ["BAF_SCENE"]
VARIANTS = MODE=="variants"
KEY = os.environ["BAF_ASSET"] if VARIANTS else "concrete_block_01"
if (not re.fullmatch(r"\d{8}T\d{6}Z-[a-f0-9]{8}",RUN) or MODE not in ("weathering","variants")
        or not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]{0,62}",KEY)):
    raise ValueError("Invalid material run")
WORK = ROOT/"runtime/p1"/KEY/"sandbox"/RUN/"validation"
OUT = ROOT/"assets"/KEY/"reports/p1"/RUN
if Path(ue.Paths.convert_relative_path_to_full(ue.Paths.project_dir())).resolve()!=WORK.resolve():
    raise RuntimeError("P4 requires a disposable project")

sys.path.insert(0,str(ROOT/"unreal"))
import weather_material as wm

plan = json.loads((OUT/"inputs.json").read_text("utf-8"))
editor = ue.get_editor_subsystem(ue.UnrealEditorSubsystem)
levels = ue.get_editor_subsystem(ue.LevelEditorSubsystem)
actors = ue.get_editor_subsystem(ue.EditorActorSubsystem)
V = ue.Vector
level = wm.FOLDER+("/L_Variants" if VARIANTS else "/L_Weathering")
report = dict(engine=ue.SystemLibrary.get_engine_version(),actors=[],captures={},profiles={})
state = dict(index=0,phase="place",started=time.perf_counter(),mode=None)
components = []


def command(line):
    ue.SystemLibrary.execute_console_command(editor.get_editor_world(),line)


def read_values(comp):
    return list(comp.get_editor_property("custom_primitive_data").get_editor_property("data"))


def verify(comp, expected):
    actual = read_values(comp)
    if len(actual)!=len(expected) or any(not math.isclose(a,b,abs_tol=1.e-6) for a,b in zip(actual,expected)):
        raise ValueError(f"Incorrect primitive data {actual}, expected {expected}")
    return actual


def studio():
    # A single new asset must not require the P2 library or its showcase.
    command("r.Shadow.Virtual.Enable 0")
    if wm.assets.does_asset_exist(level) or not levels.new_level(level):
        raise RuntimeError("Expected new variants level")
    floor = actors.spawn_actor_from_object(ue.load_asset("/Engine/BasicShapes/Cube"),V(0,0,-8))
    floor.set_actor_scale3d(V(120+len(plan["groups"])*100,500,.16))
    mat = wm.create("Studio_Ground",ue.MaterialInstanceConstant,ue.MaterialInstanceConstantFactoryNew)
    wm.edit.set_material_instance_parent(mat,ue.load_asset("/Engine/BasicShapes/BasicShapeMaterial"))
    wm.edit.set_material_instance_vector_parameter_value(mat,"Color",ue.LinearColor(.15,.17,.19,1))
    wm.edit.update_material_instance(mat)
    floor.get_component_by_class(ue.StaticMeshComponent).set_material(0,wm.save(mat))
    for yaw,color,intensity in [(31,(1,.95,.89),4.6),(-132,(.66,.8,1),1.65)]:
        rotation = ue.Rotator(0,-39,yaw)
        obj = actors.spawn_actor_from_class(ue.DirectionalLight,V(0,0,460),rotation)
        obj.set_actor_label("VAR_Sun" if yaw==31 else "VAR_Fill")
        obj.set_actor_rotation(rotation,False)
        comp = obj.get_component_by_class(ue.DirectionalLightComponent)
        comp.set_mobility(ue.ComponentMobility.MOVABLE)
        comp.set_intensity(intensity)
        comp.set_light_color(ue.LinearColor(*color,1))
        comp.set_cast_shadows(yaw==31)
        if yaw==31:
            wm.prop(comp,dynamic_shadow_distance_movable_light=3000.,cast_dynamic_shadows=True,
                    dynamic_shadow_cascades=3,shadow_bias=.32,light_source_angle=2.1)
    actors.spawn_actor_from_class(ue.SkyAtmosphere,V(0,0,150))
    haze = actors.spawn_actor_from_class(ue.ExponentialHeightFog,V(0,0,90))
    fog = haze.get_component_by_class(ue.ExponentialHeightFogComponent)
    fog.set_fog_density(.05)
    fog.set_start_distance(800.)


def populate():
    if VARIANTS:
        studio()
    else:
        if not levels.load_level("/Game/Maps/L_AssetShowcase"):
            raise RuntimeError("Missing P2 lighting and floor")
        existing = actors.get_all_level_actors()
        for item in plan["items"]:
            original, = [a for a in existing if a.get_actor_label()=="BAF_"+item["id"]]
            # Keep the original P2 actors out of both shots, including after reload.
            original.set_actor_location(V(0,-9000,-2000),False,True)
        noise = wm.texture(OUT,plan["noise"],"Noise")
    parents = {}
    for row in plan["groups"]:
        textures = {k:wm.texture(OUT,d,k) for k,d in row["maps"].items()}
        if not VARIANTS:
            textures["Noise"] = noise
        layout = tuple(k for k in wm.PBR if k in textures)
        if layout not in parents:
            parents[layout] = wm.master(textures,plan["channels"],variants=VARIANTS)
            state["bin_textures"] = textures
        mat = wm.instance(row,parents[layout],textures)
        mesh = wm.assets.load_asset(row["mesh"])
        if not mesh or mesh.get_material(0)!=wm.assets.load_asset(row["mi"]):
            raise RuntimeError(f"Unexpected base MI on {row['mesh']}")
        for copy in row["copies"]:
            obj = actors.spawn_actor_from_object(mesh,V(*copy["position"]),ue.Rotator(0,0,row["yaw"]))
            obj.set_actor_label(copy["name"])
            obj.set_editor_property("tags",["P4Seed_"+str(copy["seed"])])
            comp = obj.get_component_by_class(ue.StaticMeshComponent)
            if VARIANTS:
                comp.set_cast_shadow(True)
            comp.set_material(0,mat)
            comp.set_default_custom_primitive_data_float_array(0,copy["values"])
            verify(comp,copy["values"])
    actors.select_nothing()
    aim_camera(plan["views"][KEY if VARIANTS else "grid"])
    saved = levels.save_current_level() if VARIANTS else ue.EditorLoadingAndSavingUtils.save_map(editor.get_editor_world(),level)
    if not saved:
        raise RuntimeError("Cannot save P4 map")


def reopen():
    if not levels.load_level("/Engine/Maps/Entry") or not levels.load_level(level):
        raise RuntimeError("Cannot reopen P4 map")
    scene = {a.get_actor_label():a for a in actors.get_all_level_actors()}
    for row in plan["groups"]:
        mesh = wm.assets.load_asset(row["mesh"])
        base = wm.assets.load_asset(row["mi"])
        mat = wm.assets.load_asset(wm.FOLDER+"/MI_"+row["id"])
        if VARIANTS:
            for tag,info in row["maps"].items():
                tex = wm.edit.get_material_instance_texture_parameter_value(mat,"P4_"+tag)
                if (not tex or tex.get_name()!=Path(info["file"]).stem
                        or tex.get_editor_property("srgb")!=(tag in wm.COLOR_MAPS)):
                    raise RuntimeError(f"Incorrect saved texture for {row['id']}/{tag}")
            report.setdefault("verified_maps",{})[row["id"]] = list(row["maps"])
        for copy in row["copies"]:
            actor = scene[copy["name"]]
            comp = actor.get_component_by_class(ue.StaticMeshComponent)
            if (not mat or comp.get_material(0)!=mat or comp.get_editor_property("static_mesh")!=mesh
                    or mesh.get_material(0)!=base or actor.get_actor_scale3d()!=V(1,1,1)
                    or actor.get_actor_location()!=V(*copy["position"])):
                raise RuntimeError("Unexpected mesh, material or position "+copy["name"])
            if "P4Seed_"+str(copy["seed"]) not in map(str,actor.get_editor_property("tags")):
                raise RuntimeError("Missing seed on "+copy["name"])
            values = verify(comp,copy["values"])
            report["actors"].append(dict(name=copy["name"],mi=mat.get_path_name(),values=values))
            components.append((comp,base,mat,copy))
    # True removes this subsystem's override, so install it before releasing it.
    levels.editor_set_viewport_realtime(False)
    levels.editor_set_viewport_realtime(True)
    actors.select_nothing()
    for option in ("viewmode lit","r.Shadow.Virtual.Enable 0","t.MaxFPS 0","r.VSyncEditor 0","r.VSync 0",
                   "r.ScreenPercentage 100","r.MotionBlurQuality 0","r.Streaming.FullyLoadUsedTextures 1",
                   "sg.ShadowQuality 3","r.ShadowQuality 5","r.Shadow.CSM.MaxCascades 4",
                   "r.Shadow.MaxCSMResolution 2048","r.Shadow.RadiusThreshold .005","showflag.DynamicShadows 1",
                   "r.Tonemapper.Sharpen 0.7","r.MaxAnisotropy 8"):
        command(option)


def compare_rust(step):
    # This runs only after all regular captures, after saving and profiling.
    mask = step["view"]=="mask"
    if mask and "diagnostic" not in state:
        state["diagnostic"] = wm.master(state["bin_textures"],plan["channels"],diagnostic=True)
    for comp,_,_,copy in components:
        if "uniform_rust" not in copy:
            continue
        if mask:
            obj = comp.get_owner()
            location = V(*copy["mask_position"])
            obj.set_actor_location(location,False,True)
            comp.set_material(0,state["diagnostic"])
            if obj.get_actor_location()!=location or comp.get_material(0)!=state["diagnostic"]:
                raise RuntimeError("Failed to prepare mask for "+copy["name"])
        values = copy["values"][:]
        if step["uniform"]:
            values[plan["rust"]["slot"]] = copy["uniform_rust"]
        # The editor property exposes defaults. Set them in the unsaved test scene too.
        comp.set_default_custom_primitive_data_float_array(0,values)
        comp.set_custom_primitive_data_float_array(0,values)
        verify(comp,values)


def aim_camera(view):
    eye = V(*view["eye"])
    editor.set_level_viewport_camera_info(eye,ue.MathLibrary.find_look_at_rotation(eye,V(*view["target"])))


def place(step):
    mode = step["mode"]
    if VARIANTS:
        # Keep the same MI and exactly the same wear pattern for the three control shots.
        for comp,_,_,copy in components:
            data = copy["values"][:]
            if mode=="wear":
                data[8:12] = [0.]*4
            if mode!="decals":
                data[12:] = [0.]*(len(data)-12)
            comp.set_custom_primitive_data_float_array(0,data)
    elif state["mode"]!=mode:
        for comp,base,mat,copy in components:
            selected = base if mode=="baked" else mat
            comp.set_material(0,selected)
            if comp.get_material(0)!=selected:
                raise RuntimeError("Material switch failed")
        state["mode"] = mode
    if step["key"] in ("shift","restore"):
        comp,_,_,copy = components[4]
        values = copy["values"][:]
        if step["key"]=="shift":
            values[:2] = plan["shift"]
        comp.set_custom_primitive_data_float_array(0,values)
    if "uniform" in step:
        compare_rust(step)
    aim_camera(plan["views"][step["view"]])
    state.update(phase="settle",frames=0,stamp=time.perf_counter())


def csv_files():
    return set((WORK/"Saved/Profiling/CSV").glob("*.csv"))


def next_step():
    state["index"] += 1
    if state["index"]==len(plan["steps"]):
        finish()
    else:
        state["phase"] = "place"


def finish(error=None):
    if error:
        ue.log_error(error)
    report.update(ok=not error,error=error)
    (OUT/(MODE+".json")).write_text(json.dumps(report,indent=2),"utf-8")
    if "handle" in state:
        ue.unregister_slate_post_tick_callback(state["handle"])
    ue.EditorPythonScripting.set_keep_python_script_alive(False)


def tick(dt):
    if state.get("busy"):
        return
    state["busy"] = True
    try:
        now = time.perf_counter()
        step = plan["steps"][state["index"]]
        key,phase = step["key"],state["phase"]
        if now-state["started"]>480:
            raise TimeoutError(f"{key} {phase}")
        levels.editor_invalidate_viewports()
        if phase=="place":
            place(step)
        elif phase=="settle":
            state["frames"] += 1
            if state["frames"]<40 or now-state["stamp"]<(4.5 if state["index"]==0 else 1.5):
                return
            pos,rot = editor.get_level_viewport_camera_info()
            report["captures"][key] = [round(v,5) for v in (pos.x,pos.y,pos.z,rot.pitch,rot.yaw,rot.roll)]
            if step.get("profile"):
                state.update(phase="sample",before=csv_files(),frames=0)
                command("csvprofile start")
            else:
                state["task"] = ue.AutomationLibrary.take_high_res_screenshot(1920,960,str(OUT/(key+".png")),delay=.5)
                state["phase"] = "image"
        elif phase=="sample":
            state["frames"] += 1
            # Keep enough headroom for a dropped Basepass counter in the middle.
            if state["frames"]==320:
                command("csvprofile stop")
                state.update(phase="csv",stamp=now)
        elif phase=="csv":
            files = csv_files()-state["before"]
            # A long editor tick may resume after the timeout with a finished file.
            if len(files)>1:
                raise RuntimeError("Ambiguous CSV profile for "+key)
            if not files and now-state["stamp"]>12:
                raise RuntimeError("No matching CSV profile for "+key)
            if files and now-state["stamp"]>.6:
                csv_path, = files
                report["profiles"][key] = csv_path.name
                if key.endswith("_0"):
                    ue.log("P4_MEMORY_BEGIN "+step["mode"])
                    for cls in ("MaterialInstanceConstant","Texture2D","Material","StaticMesh"):
                        command("obj list class="+cls)
                    ue.log("P4_MEMORY_END")
                next_step()
        elif phase=="image" and state["task"].is_task_done() and (OUT/(key+".png")).is_file():
            next_step()
    except Exception:
        finish(traceback.format_exc())
    finally:
        state["busy"] = False


try:
    command("Editor.AsyncTextureCompilation 0")
    populate()
    reopen()
    ue.EditorPythonScripting.set_keep_python_script_alive(True)
    state["handle"] = ue.register_slate_post_tick_callback(tick)
except Exception:
    finish(traceback.format_exc())
    raise

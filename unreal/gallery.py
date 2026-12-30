"""Offscreen validation scenes. This script can only open a per-run project copy."""
import json
import os
from pathlib import Path
import re
import time
import traceback
import unreal as ue

ROOT = Path(__file__).resolve().parents[1]
RUN = os.environ["BAF_RUN"]
MODE = os.environ["BAF_SCENE"]
if not re.fullmatch(r"\d{8}T\d{6}Z-[a-f0-9]{8}",RUN) or MODE not in ("create","group","dense","compare"):
    raise ValueError("Invalid run")
WORK = ROOT/"runtime/p1/concrete_block_01/sandbox"/RUN/"validation"
OUT = ROOT/"assets/concrete_block_01/reports/p1"/RUN
if Path(ue.Paths.convert_relative_path_to_full(ue.Paths.project_dir())).resolve()!=WORK.resolve():
    raise RuntimeError("Expected disposable validation project")
ITEMS = json.loads((OUT/"inputs.json").read_text("utf-8"))["items"]
LEVEL = "/Game/Maps/L_AssetShowcase"
GROUND = "/Game/Maps/MI_AssetShowcase_Ground"
DENSE = "/Game/BAF_Test/SM_BAF_Dense"
editor = ue.get_editor_subsystem(ue.UnrealEditorSubsystem)
levels = ue.get_editor_subsystem(ue.LevelEditorSubsystem)
actors = ue.get_editor_subsystem(ue.EditorActorSubsystem)
assets = ue.EditorAssetLibrary
report = dict(engine=ue.SystemLibrary.get_engine_version(),actors=[],times_ms={})
V=ue.Vector


def command(line):
    ue.SystemLibrary.execute_console_command(editor.get_editor_world(),line)


def emit(error=None):
    if error:
        ue.log_error(error)
    report.update(ok=not error,error=error)
    (OUT/(MODE+".json")).write_text(json.dumps(report,indent=2),"utf-8")


def spawn(thing,label,location,rotation=(0,0,0)):
    fn = actors.spawn_actor_from_class if isinstance(thing,type) else actors.spawn_actor_from_object
    obj=fn(thing,V(*location),ue.Rotator(*rotation))
    if not obj:
        raise RuntimeError(f"Unable to place {label}")
    obj.set_actor_label(label)
    return obj


def component(actor):
    return actor.get_component_by_class(ue.StaticMeshComponent)


def prop(obj,**fields):
    for k,v in fields.items():
        obj.set_editor_property(k,v)
    return obj


def lights():
    for label,rotation,color,intensity in [
        ("BAF_Sun",(0,-39,31),(1,.95,.89),4.6),
        ("BAF_Fill",(0,-48,-132),(.66,.8,1),1.65)]:
        light=spawn(ue.DirectionalLight,label,(0,0,460),rotation)
        comp=light.get_component_by_class(ue.DirectionalLightComponent)
        comp.set_mobility(ue.ComponentMobility.MOVABLE)
        comp.set_intensity(intensity)
        comp.set_light_color(ue.LinearColor(*color,1))
        comp.set_cast_shadows(label=="BAF_Sun")
        if label=="BAF_Sun":
            prop(comp,dynamic_shadow_distance_movable_light=3000.0,cast_dynamic_shadows=True,
                 dynamic_shadow_cascades=3,shadow_bias=.32,light_source_angle=2.1)


def create():
    if assets.does_asset_exist(LEVEL) or not levels.new_level(LEVEL):
        raise RuntimeError("Expected a new validation map")
    positions = [(275,28,-7),(115,-14,9),(-154,-14,-4),(-12,27,177),(-296,40,9)]
    for item,(x,y,yaw) in zip(ITEMS,positions,strict=True):
        mesh=assets.load_asset(item["mesh"])
        actor=spawn(mesh,"BAF_"+item["id"],(x,y,0),(0,0,yaw))
        if mesh.get_material(0)!=assets.load_asset(item["mi"]):
            raise RuntimeError(item["mi"])
    cube=ue.load_asset("/Engine/BasicShapes/Cube")
    floor=spawn(cube,"BAF_Pavement",(0,0,-8))
    floor.set_actor_scale3d(V(400,400,.16))
    # Keep a neutral receiver on the saved level, including on reopening in the editor.
    mat=ue.AssetToolsHelpers.get_asset_tools().create_asset(
        GROUND.rsplit("/",1)[1],"/Game/Maps",ue.MaterialInstanceConstant,ue.MaterialInstanceConstantFactoryNew())
    if not mat:
        raise RuntimeError("Cannot create ground material")
    edit=ue.MaterialEditingLibrary
    edit.set_material_instance_parent(mat,ue.load_asset("/Engine/BasicShapes/BasicShapeMaterial"))
    edit.set_material_instance_vector_parameter_value(mat,"Color",ue.LinearColor(.15,.17,.19,1))
    edit.update_material_instance(mat)
    if not assets.save_loaded_asset(mat,only_if_is_dirty=False):
        raise RuntimeError("Cannot save ground material")
    component(floor).set_material(0,mat)
    lights()
    spawn(ue.SkyAtmosphere,"BAF_Sky",(0,0,150))
    haze=spawn(ue.ExponentialHeightFog,"BAF_Haze",(0,0,90))
    fog=haze.get_component_by_class(ue.ExponentialHeightFogComponent)
    fog.set_fog_density(.05)
    fog.set_start_distance(800.)
    camera=spawn(ue.CameraActor,"BAF_Eye",(0,-406,164))
    camera.set_actor_rotation(ue.MathLibrary.find_look_at_rotation(camera.get_actor_location(),V(0,8,56)),False)
    lens = camera.get_component_by_class(ue.CameraComponent)
    prop(lens,field_of_view=90.,aspect_ratio=2.0)
    if not levels.save_current_level():
        raise RuntimeError("Could not save gallery")


def group():
    if not levels.load_level(LEVEL):
        raise RuntimeError("Gallery missing")
    all_actors=actors.get_all_level_actors()
    for item in ITEMS:
        mesh=assets.load_asset(item["mesh"])
        matched=[obj for obj in all_actors if component(obj) and component(obj).get_editor_property("static_mesh")==mesh]
        if len(matched)!=1:
            raise RuntimeError(f"Expected one actor for {item}")
        obj=matched[0]
        if component(obj).get_material(0)!=assets.load_asset(item["mi"]) or obj.get_actor_scale3d()!=V(1,1,1):
            raise RuntimeError(f"Unexpected MI or scale for {item}")
        report["actors"].append(dict(mesh=item["mesh"],mi=item["mi"],position=str(obj.get_actor_location())))
    floor,=[a for a in all_actors if a.get_actor_label()=="BAF_Pavement"]
    if component(floor).get_material(0).get_path_name().split(".")[0]!=GROUND:
        raise RuntimeError("Unexpected floor material")
    eye,=[a for a in all_actors if a.get_actor_label()=="BAF_Eye"]
    return eye.get_actor_location(),eye.get_actor_rotation()


def nanite(mesh):
    return bool(mesh.get_editor_property("nanite_settings").get_editor_property("enabled"))


def dense():
    command("Interchange.FeatureFlags.Import.FBX 0")
    opt=prop(ue.FbxImportUI(),automated_import_should_detect_type=False,import_mesh=True,
             import_materials=False,import_textures=False,import_as_skeletal=False,import_animations=False,
             mesh_type_to_import=ue.FBXImportType.FBXIT_STATIC_MESH)
    prop(opt.get_editor_property("static_mesh_import_data"),build_nanite=True,auto_generate_collision=False,
         normal_import_method=ue.FBXNormalImportMethod.FBXNIM_IMPORT_NORMALS_AND_TANGENTS)
    task=prop(ue.AssetImportTask(),filename=str(OUT/"SM_BAF_Dense.fbx"),options=opt,destination_path="/Game/BAF_Test",
              destination_name="SM_BAF_Dense",automated=True,save=False,replace_existing=False)
    ue.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])
    mesh,=task.get_objects()
    if mesh.get_path_name()!=DENSE+".SM_BAF_Dense" or not nanite(mesh):
        raise RuntimeError(f"Nanite import failed: {mesh}")
    mesh.set_material(0,assets.load_asset(ITEMS[0]["mi"]))
    if not assets.save_loaded_asset(mesh,only_if_is_dirty=False):
        raise RuntimeError("Cannot save dense test")
    report.update(nanite=True,**json.loads((OUT/"dense_source.json").read_text("utf-8")))


def comparison():
    if not levels.new_level("/Game/BAF_Test/L_Timing"):
        raise RuntimeError("Unable to create benchmark")
    lights()
    meshes=[assets.load_asset(path) for path in (ITEMS[0]["mesh"],DENSE)]
    if not nanite(meshes[1]) or nanite(meshes[0]):
        raise RuntimeError("Nanite settings differ from requested pair")
    report.update(nanite=True,low_triangles=meshes[0].get_num_triangles(0))
    for mesh in meshes:
        command("obj list class=StaticMesh name="+mesh.get_name())
    command("obj list class=StaticMesh")
    scene["actors"]=[spawn(mesh,"BAF_"+mesh.get_name(),(0,0,0)) for mesh in meshes]
    loc=V(106,-144,82)
    return loc,ue.MathLibrary.find_look_at_rotation(loc,V(0,0,31))


scene = dict(index=0,phase="place",start=time.perf_counter(),actors=[])
def stop(error=None):
    emit(error)
    ue.unregister_slate_post_tick_callback(scene["handle"])
    ue.EditorPythonScripting.set_keep_python_script_alive(False)


def tick(dt):
    try:
        now = time.perf_counter()
        if now-scene["start"]>180:
            raise TimeoutError(scene["phase"])
        i = scene["index"]
        key = ("low","high")[i] if MODE=="compare" else "group"
        path = OUT/(key+".png")
        if scene["phase"]=="place":
            for j,actor in enumerate(scene["actors"]):
                actor.set_is_temporarily_hidden_in_editor(i!=j)
            command("viewmode lit")
            editor.set_level_viewport_camera_info(*scene["camera"])
            scene.update(phase="settle",placed=now,frames=0)
        elif scene["phase"]=="settle":
            scene["frames"]+=1
            if scene["frames"]>=24 and now-scene["placed"]>4.5:
                scene.update(phase="sample" if MODE=="compare" else "shot",last=now,stamp=now)
                report["times_ms"][key]=[]
        elif scene["phase"]=="sample":
            report["times_ms"][key].append(round(1000*(now-scene["last"]),4))
            scene["last"]=now
            if len(report["times_ms"][key])>=100:
                shown = component(scene["actors"][i]).get_editor_property("static_mesh")
                command("obj list class=StaticMesh name="+shown.get_name())
                component(scene["actors"][i]).set_material(0,ue.load_asset("/Engine/BasicShapes/BasicShapeMaterial"))
                command("viewmode unlit")
                scene.update(phase="shot",stamp=now)
        elif scene["phase"]=="shot" and now-scene["stamp"]>1.3:
            scene["task"]=ue.AutomationLibrary.take_high_res_screenshot(1920,960,str(path),delay=.5)
            scene["phase"]="wait"
        elif scene["phase"]=="wait" and path.exists() and path.stat().st_size>1000:
            if MODE=="compare" and i==0:
                scene.update(index=1,phase="place")
            else:
                stop()
    except Exception:
        stop(traceback.format_exc())


try:
    command("Editor.AsyncTextureCompilation 0")
    if MODE in ("create","dense"):
        (create if MODE=="create" else dense)()
        emit()
    else:
        scene["camera"] = group() if MODE=="group" else comparison()
        report["camera"]=list(map(str,scene["camera"]))
        actors.select_nothing()
        for option in ("r.Shadow.Virtual.Enable 0","t.MaxFPS 0","r.VSyncEditor 0","r.ScreenPercentage 100","r.MotionBlurQuality 0",
                       "r.Streaming.FullyLoadUsedTextures 1","r.ShadowQuality 5","r.Nanite 1"):
            command(option)
        if MODE=="group":
            for option in ("sg.ShadowQuality 3","r.ShadowQuality 5","r.Shadow.CSM.MaxCascades 4",
                       "r.Shadow.MaxCSMResolution 2048","r.Shadow.DistanceScale 1",
                       "r.Shadow.RadiusThreshold .005","showflag.DynamicShadows 1","r.Tonemapper.Sharpen 0.7","r.MaxAnisotropy 8"):
                command(option)
        ue.EditorPythonScripting.set_keep_python_script_alive(True)
        scene["handle"]=ue.register_slate_post_tick_callback(tick)
except Exception:
    emit(traceback.format_exc())
    raise

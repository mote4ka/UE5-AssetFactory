"""Offscreen editor screenshots for the saved validation level, without saving any changes."""
from pathlib import Path
import time
import json
import traceback
import unreal as ue


import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from af_job import BASE, M, MAP, PREVIEWS as OUT

OUT.mkdir(exist_ok=True,parents=True)
level = ue.get_editor_subsystem(ue.LevelEditorSubsystem)
editor = ue.get_editor_subsystem(ue.UnrealEditorSubsystem)
if not level.load_level(MAP):
    raise RuntimeError("Missing validation map")
world = editor.get_editor_world()
ue.SystemLibrary.execute_console_command(world,"Editor.AsyncTextureCompilation 0")
ue.SystemLibrary.execute_console_command(world,"r.ScreenPercentage 100")
ue.SystemLibrary.execute_console_command(world,"r.MotionBlurQuality 0")
for option in ("sg.ShadowQuality 3","r.ShadowQuality 5","r.Shadow.CSM.MaxCascades 4",
               "r.Shadow.MaxCSMResolution 2048","r.Shadow.DistanceScale 1",
               "r.Shadow.RadiusThreshold .005","showflag.DynamicShadows 1"):
    ue.SystemLibrary.execute_console_command(world,option)
ue.SystemLibrary.execute_console_command(world,"r.Tonemapper.Sharpen 0.8")
ue.SystemLibrary.execute_console_command(world,"r.Streaming.FullyLoadUsedTextures 1")
ue.get_editor_subsystem(ue.EditorActorSubsystem).select_nothing()
actors = ue.get_editor_subsystem(ue.EditorActorSubsystem)
by_label = {a.get_actor_label():a for a in actors.get_all_level_actors()}
block = by_label["AF_Block"]
for key,power in (("AF_Key",3.1),("AF_Fill",1.3)):
    light = by_label[key].get_component_by_class(ue.DirectionalLightComponent)
    light.set_mobility(ue.ComponentMobility.MOVABLE)
    light.set_intensity(power)
    light.set_cast_shadows(key=="AF_Key")
    if key=="AF_Key":
        light.set_editor_property("dynamic_shadow_distance_movable_light", 9000.0)
        light.set_editor_property("cast_dynamic_shadows", True)
        light.set_light_color(ue.LinearColor(.9,.95,1,1))
ground = by_label["AF_Floor"]
ground.set_actor_scale3d(ue.Vector(250,250,.1))
floor_mesh = ground.get_component_by_class(ue.StaticMeshComponent)
gray = floor_mesh.create_dynamic_material_instance(0)
if gray:
    gray.set_vector_parameter_value("Color",ue.LinearColor(.15,.16,.18,1))


def show_trace_edges():
    """Trace the mesh at paired X sections and visualize its measured convex profile."""
    data = json.loads((BASE/"reports/blender.json").read_text("utf-8"))
    if "hulls" in data:
        for hull in data["hulls"]:
            n = len(hull)//2
            verts = [ue.Vector(x*101,y*101,z*100+.5) for x,y,z in hull]
            for i in range(n):
                j=(i+1)%n
                for a,b in ((i,j),(i+n,j+n),(i,i+n)):
                    ue.SystemLibrary.draw_debug_line(world,verts[a],verts[b],ue.LinearColor(.01,1,.05,1),30,1)
        return
    profile = data["profile"]
    width, _, height = M["mesh"]["dimensions_cm"]
    knee = profile["knee"]*100
    top = (height if M["mesh"]["collision"]=="box" else profile["height"]*100)-.3
    levels = [.6,knee*.45,knee*.90,knee]+[knee+(top-knee)*i/5 for i in range(1,6)]
    points = []
    for x in (.2-width/2,width/2-.2):
        section = []
        for sign in (-1,1):
            side = []
            for z in levels:
                hit = ue.SystemLibrary.line_trace_single(block,ue.Vector(x,sign*90,z),ue.Vector(x,0,z),
                        ue.TraceTypeQuery.ECC_VISIBILITY,False,[],ue.DrawDebugTrace.NONE,False)
                fields = hit.to_tuple() if hit else None
                if not fields or not fields[0] or fields[9]!=block:
                    raise RuntimeError(f"No contact at {x},{sign},{z}")
                p = fields[5]
                side.append(ue.Vector(x*1.008,p.y+sign*.55,z+.6))
            section.extend(side if sign==-1 else reversed(side))
        points.append(section)
    for section in points:
        for i,p in enumerate(section):
            ue.SystemLibrary.draw_debug_line(world,p,section[(i+1)%len(section)],ue.LinearColor(.01,1,.05,1),30,1)
    for i in (0,3,8,9,14,17):
        ue.SystemLibrary.draw_debug_line(world,points[0][i],points[1][i],ue.LinearColor(.01,1,.05,1),30,1)

items = [
    ("ue_close", (108,-122,91), (2,0,30),False),
    ("ue_eye", (150,-270,162), (5,0,33),False),
    ("ue_scale", (25,-297,150), (0,10,73),False),
    ("ue_collision", (108,-122,91), (2,0,30),True)
]
if M["mesh"].get("profile"):
    w,d,h = M["mesh"]["dimensions_cm"]
    span = max(w,1.35*h)
    # The FBX conversion puts the sofa's open side along UE +Y.
    side = 1 if M["mesh"]["profile"]=="sofa" else -1
    close = (.40*span,side*.80*span,h*.52+.48*span)
    target = (0,0,h*.48)
    items = [("ue_close",close,target,False),("ue_eye",(span*.45,side*span*1.12,160),target,False),
             ("ue_scale",(23,-329,160),(0,10,78),False),("ue_collision",close,target,True)]
started = time.monotonic()
previous = {p.name:p.stat().st_mtime_ns for p in OUT.glob("ue_*.png")}
state = {"index":0,"phase":"place","ticks":0}
done = []


def quit_task(error=None):
    if error:
        ue.log_error("BAF Capture: "+error)
    (OUT/"ue_views.json").write_text(json.dumps({"views":done,"error":error},indent=2),"utf-8")
    ue.unregister_slate_post_tick_callback(state["callback"])
    ue.EditorPythonScripting.set_keep_python_script_alive(False)


def tick(dt):
    try:
        if time.monotonic()-started>100:
            quit_task("Timed out during "+state["phase"])
            return
        i = state["index"]
        label, pos, point, collision = items[i]
        path = OUT/(label+".png")
        if state["phase"]=="place":
            for key,actor in by_label.items():
                if key=="AF_Metre" or key.startswith("AF_Dummy_"):
                    actor.set_is_temporarily_hidden_in_editor(label in ("ue_close","ue_collision"))
            loc = ue.Vector(*pos)
            rot = ue.MathLibrary.find_look_at_rotation(loc,ue.Vector(*point))
            editor.set_level_viewport_camera_info(loc,rot)
            if collision:
                show_trace_edges()
            state.update(phase="settle",ticks=0,placed=time.monotonic())
        elif state["phase"]=="settle":
            state["ticks"] += 1
            if state["ticks"]<10 or time.monotonic()-state["placed"]<(4 if i==0 else 1):
                return
            state["phase"]="capture"
            state["task"] = ue.AutomationLibrary.take_high_res_screenshot(1440,900,str(path),delay=0.5)
            ue.log("BAF Capture "+str(path))
        elif state["phase"]=="capture" and path.exists() and path.stat().st_size>1000 and path.stat().st_mtime_ns!=previous.get(path.name):
            done.append({"name":label,"source":"Unreal Editor","camera_cm":pos,"collision_view":collision})
            state.update(index=i+1,phase="place")
            if i+1==len(items):
                quit_task()
    except Exception:
        quit_task(traceback.format_exc())


ue.EditorPythonScripting.set_keep_python_script_alive(True)
state["callback"] = ue.register_slate_post_tick_callback(tick)

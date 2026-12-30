"""Run a temporary CharacterMovement test in a PIE simulation. Never save the level."""
import json
from pathlib import Path
import time
import traceback
import unreal as ue


ROOT = Path(__file__).resolve().parents[1]
if Path(ue.Paths.convert_relative_path_to_full(ue.Paths.project_dir())).resolve() != (ROOT/"validation").resolve():
    raise RuntimeError("Unexpected project")
out = ROOT/"assets/concrete_block_01/reports/ue_play.json"
level = ue.get_editor_subsystem(ue.LevelEditorSubsystem)
editor = ue.get_editor_subsystem(ue.UnrealEditorSubsystem)
actors = ue.get_editor_subsystem(ue.EditorActorSubsystem)
if not level.load_level("/Game/Maps/L_AssetValidation"):
    raise RuntimeError("Missing validation map")
probe = actors.spawn_actor_from_class(ue.Character,ue.Vector(0,-230,96),ue.Rotator(0,0,90))
probe.set_actor_label("BAF_TestCharacter")
probe.get_component_by_class(ue.CharacterMovementComponent).set_editor_property("run_physics_with_no_controller",True)
probe.get_component_by_class(ue.CapsuleComponent).set_capsule_size(34,88,True)
actors.select_nothing()
info = {"ok":False,"mode":"Simulate In Editor","pawn":"ACharacter","radius_cm":34,"start_y":-230}
state = {"started":time.monotonic(),"phase":"start"}


def finish(error=None):
    if error:
        info["error"]=error
        ue.log_error("BAF movement: "+error)
    out.write_text(json.dumps(info,indent=2),"utf-8")
    ue.unregister_slate_post_tick_callback(state["callback"])
    ue.EditorPythonScripting.set_keep_python_script_alive(False)


def tick(dt):
    try:
        if state["phase"]=="end":
            if time.monotonic()-state["ending"]>4 and editor.get_game_world() is None:
                finish(state.get("error"))
            return
        if time.monotonic()-state["started"] > 45:
            raise TimeoutError("Simulation timed out at "+state["phase"])
        if state["phase"]=="start":
            state["phase"]="spawn"
            level.editor_play_simulate()
            return
        world = editor.get_game_world()
        if not world:
            return
        if state["phase"]=="spawn":
            pawns = ue.GameplayStatics.get_all_actors_of_class(world,ue.Character)
            if not pawns:
                return
            pawn = min(pawns,key=lambda p:abs(p.get_actor_location().y+230))
            state.update(phase="move",pawn=pawn,start_time=ue.GameplayStatics.get_time_seconds(world))
            info["world"]=world.get_name()
            info["start_y"]=pawn.get_actor_location().y
        pawn = state["pawn"]
        pawn.add_movement_input(ue.Vector(0,1,0),1.0,True)
        elapsed = ue.GameplayStatics.get_time_seconds(world)-state["start_time"]
        pos = pawn.get_actor_location()
        if elapsed>=1.5 and "contact_y" not in info:
            info["contact_y"]=pos.y
        if elapsed>3:
            info.update(duration_s=elapsed,end_y=pos.y,end_z=pos.z)
            # The rounded bottom of the capsule contacts the tilted face above the knee.
            profile = json.loads((out.parent/"blender.json").read_text("utf-8"))["profile"]
            slope = (.225-profile["top_half"])/(profile["height"]-profile["knee"])
            expected = -22.5+(pos.z-88+34-profile["knee"]*100)*slope-34*(1+slope**2)**.5
            info["expected_y_from_profile"]=expected
            info["ok"] = (info["start_y"]<-195 and abs(pos.y-expected)<1 and
                          abs(info["contact_y"]-pos.y)<1 and 87<pos.z<94)
            state.pop("pawn",None)
            state.update(phase="end",ending=time.monotonic())
            level.editor_request_end_play()
    except Exception:
        state.update(error=traceback.format_exc(),phase="end",ending=time.monotonic())
        level.editor_request_end_play()


ue.EditorPythonScripting.set_keep_python_script_alive(True)
state["callback"] = ue.register_slate_post_tick_callback(tick)

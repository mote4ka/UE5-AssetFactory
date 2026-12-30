"""Run in a separate Unreal Editor process for the dedicated P0 validation project."""
import json
import os
from pathlib import Path
import traceback
import time
import unreal as ue

import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from af_job import BASE, DEST, JOB, M, MAP, MASTER, MODE, NAME, REPORTS, VERIFY

REPORTS.mkdir(exist_ok=True, parents=True)
OWNER = "AssetFactory.P0"
TAG = "BAF_Owner"
ID_TAG = "BAF_AssetId"
library = ue.EditorAssetLibrary
tools = ue.AssetToolsHelpers.get_asset_tools()
meshes = ue.get_editor_subsystem(ue.StaticMeshEditorSubsystem)
levels = ue.get_editor_subsystem(ue.LevelEditorSubsystem)
actors = ue.get_editor_subsystem(ue.EditorActorSubsystem)
mechanics = ue.MaterialEditingLibrary
report = {"mode":MODE,"engine":ue.SystemLibrary.get_engine_version(),"assets":[], "checks":{},
          "manual":{"player":"not_checked", "appearance":"not_checked"}}
start = time.perf_counter()


def prop(obj, **values):
    for key, value in values.items():
        obj.set_editor_property(key, value)
    return obj


def check(key, passed, result):
    report["checks"][key] = {"passed":bool(passed), "observed":result}
    if not passed:
        raise RuntimeError(f"{key}: {result}")


def existing(path):
    if not library.does_asset_exist(path):
        return None
    obj = library.load_asset(path)
    if not obj or str(library.get_metadata_tag(obj, TAG)) != OWNER:
        raise RuntimeError(f"Foreign asset, refusing to write: {path}")
    if JOB and path!=MASTER:
        identity = str(library.get_metadata_tag(obj,ID_TAG))
        if identity!=M["id"] and not (identity=="" and M["id"]=="concrete_block_01"):
            raise RuntimeError(f"Different or unknown asset id at {path}: {identity}")
    return obj


def save(obj):
    library.set_metadata_tag(obj,TAG,OWNER)
    if JOB and not obj.get_path_name().startswith(MASTER+"."):
        library.set_metadata_tag(obj,ID_TAG,M["id"])
    if not library.save_loaded_asset(obj,only_if_is_dirty=False):
        raise RuntimeError(f"Could not save {obj.get_path_name()}")
    report["assets"].append(obj.get_path_name())
    return obj


def require_importer():
    flag = "Interchange.FeatureFlags.Import.FBX"
    ue.SystemLibrary.execute_console_command(ue.get_editor_subsystem(ue.UnrealEditorSubsystem).get_editor_world(), flag+" 0")
    report["fbx_flag"] = ue.SystemLibrary.get_console_variable_int_value(flag)
    if report["fbx_flag"]:
        raise RuntimeError("FBX legacy import not active")


def import_asset(name, expected, is_mesh=False):
    path = DEST+"/"+name
    found = existing(path)
    if found and (not JOB or VERIFY or name not in JOB["replace"] or not isinstance(found,expected)):
        raise RuntimeError(f"Existing asset: {path}")
    source = BASE/"export"/(name+(".fbx" if is_mesh else ".png"))
    if not source.is_file():
        raise FileNotFoundError(source)
    task = prop(ue.AssetImportTask(),filename=str(source), destination_path=DEST,destination_name=name,
                automated=True, save=False,replace_existing=bool(found),replace_existing_settings=False)
    if is_mesh:
        options = prop(ue.FbxImportUI(),automated_import_should_detect_type=False,
                       import_mesh=True,import_materials=False,import_textures=False,
                       import_as_skeletal=False,import_animations=False,
                       mesh_type_to_import=ue.FBXImportType.FBXIT_STATIC_MESH)
        data = options.get_editor_property("static_mesh_import_data")
        prop(data, auto_generate_collision=False, one_convex_hull_per_ucx=True, combine_meshes=False,
             build_nanite=False, import_uniform_scale=1.0, convert_scene=True,
             normal_import_method=ue.FBXNormalImportMethod.FBXNIM_IMPORT_NORMALS_AND_TANGENTS)
        prop(task, options=options)
    tools.import_asset_tasks([task])
    objs = task.get_objects()
    check(name+"_import", len(objs)==1 and isinstance(objs[0],expected) and
          objs[0].get_path_name()==path+"."+name,[o.get_path_name() for o in objs])
    return objs[0]


def texture(tag):
    obj = import_asset(f"T_{NAME}_{tag}", ue.Texture2D)
    kind = {"BC":ue.TextureCompressionSettings.TC_DEFAULT,"N":ue.TextureCompressionSettings.TC_NORMALMAP,
            "ORM":ue.TextureCompressionSettings.TC_MASKS}[tag]
    prop(obj, compression_settings=kind, srgb=(tag=="BC"), flip_green_channel=False)
    return save(obj)


PROFILE = M["mesh"].get("profile")


def finish_parameters(mi):
    if PROFILE:
        tint = ue.LinearColor(*M["surface"]["tint"],1.)
        mechanics.set_material_instance_vector_parameter_value(mi,"Tint",tint)
        mechanics.set_material_instance_scalar_parameter_value(mi,"Wetness",M["surface"]["wetness"])


def material(textures):
    master = existing(MASTER)
    params = {"BC":"BaseColorTexture","N":"NormalTexture","ORM":"ORMTexture"}
    if not master:
        path, name = MASTER.rsplit("/",1)
        master = tools.create_asset(name,path,ue.Material,ue.MaterialFactoryNew())
        if master is None:
            raise RuntimeError("Master creation failed")
        def expr(cls, x, y, **kw):
            return prop(mechanics.create_material_expression(master,cls,x,y),**kw)
        def output(node, channel, key):
            if not mechanics.connect_material_property(node,channel,key):
                raise RuntimeError(f"Material output {key}")
        def connect(node, channel, dest, socket):
            if not mechanics.connect_material_expressions(node,channel,dest,socket):
                raise RuntimeError(f"Material link {socket}")
        types = ue.MaterialSamplerType
        mp = ue.MaterialProperty
        samples = {}
        for i, (tag, param) in enumerate(params.items()):
            default = textures[tag]
            if PROFILE:
                base = "/Game/Environment/Props/ConcreteBlock_01/T_ConcreteBlock_01_"+tag
                if not library.does_asset_exist(base):
                    raise RuntimeError(f"Build concrete_block_01 first. Missing default texture: {base}")
                default = library.load_asset(base)
            samples[tag] = expr(ue.MaterialExpressionTextureSampleParameter2D,-1000,330*i,
                                parameter_name=param,texture=default or textures[tag],
                                sampler_type={"BC":types.SAMPLERTYPE_COLOR,"N":types.SAMPLERTYPE_NORMAL,
                                              "ORM":types.SAMPLERTYPE_MASKS}[tag])
        tint = expr(ue.MaterialExpressionVectorParameter,-1000,-220,parameter_name="Tint",
                    default_value=ue.LinearColor(1,1,1,1))
        color = expr(ue.MaterialExpressionMultiply,-520,0)
        connect(samples["BC"],"RGB",color,"A")
        connect(tint,"",color,"B")
        if PROFILE:
            wet = expr(ue.MaterialExpressionScalarParameter,-860,1460,parameter_name="Wetness",default_value=0.)
            def damp(src,ratio,y):
                # scale = 1 - wetness * ratio
                loss = expr(ue.MaterialExpressionMultiply,-680,y,const_b=ratio)
                connect(wet,"",loss,"A")
                gain = expr(ue.MaterialExpressionOneMinus,-480,y)
                connect(loss,"",gain,"")
                result = expr(ue.MaterialExpressionMultiply,-220,y)
                connect(src,"",result,"A")
                connect(gain,"",result,"B")
                return result
            color = damp(color,.32,-470)
        output(color,"",mp.MP_BASE_COLOR)
        output(samples["N"],"RGB",mp.MP_NORMAL)
        output(samples["ORM"],"R",mp.MP_AMBIENT_OCCLUSION)
        output(samples["ORM"],"B",mp.MP_METALLIC)
        rough = expr(ue.MaterialExpressionScalarParameter,-1000,1050,
                     parameter_name="RoughnessMultiplier",default_value=1.0)
        mul = expr(ue.MaterialExpressionMultiply,-540,840)
        sat = expr(ue.MaterialExpressionSaturate,-280,840)
        connect(samples["ORM"],"G",mul,"A")
        connect(rough,"",mul,"B")
        connect(mul,"",sat,"")
        output(damp(sat,.72,1330) if PROFILE else sat,"",mp.MP_ROUGHNESS)
        mechanics.recompile_material(master)
        save(master)
    mi = existing(DEST+"/MI_"+NAME) or tools.create_asset("MI_"+NAME,DEST,ue.MaterialInstanceConstant,ue.MaterialInstanceConstantFactoryNew())
    mechanics.set_material_instance_parent(mi,master)
    for tag,param in params.items():
        mechanics.set_material_instance_texture_parameter_value(mi,param,textures[tag])
    mechanics.set_material_instance_scalar_parameter_value(mi,"RoughnessMultiplier",M["surface"]["roughness_multiplier"])
    finish_parameters(mi)
    mechanics.update_material_instance(mi)
    return save(mi)

def dimensions(mesh):
    bounds = mesh.get_bounds()
    return [round(2*getattr(bounds.box_extent, k),3) for k in "xyz"]


def vector(v):
    return [round(getattr(v,k),4) for k in "xyz"]


def verify_mesh(mesh):
    sizes = dimensions(mesh)
    check("size_cm",all(abs(a-b)<=b*.01 for a,b in zip(sizes,M["mesh"]["dimensions_cm"])),sizes)
    bounds = mesh.get_bounds()
    pivot = [bounds.origin.x,bounds.origin.y,bounds.origin.z-bounds.box_extent.z]
    check("pivot_cm",max(abs(p) for p in pivot)<.2,pivot)
    simple = meshes.get_simple_collision_count(mesh)
    convex = meshes.get_convex_collision_count(mesh)
    expected = len(json.loads((BASE/"reports/blender.json").read_text("utf-8"))["hulls"]) if PROFILE else 1
    check("convex",convex==expected and simple in (0,expected),[simple,convex])


def spawn(obj, label, position, rot=(0,0,0)):
    if isinstance(obj, type):
        actor = actors.spawn_actor_from_class(obj,ue.Vector(*position),ue.Rotator(*rot))
    else:
        actor = actors.spawn_actor_from_object(obj,ue.Vector(*position),ue.Rotator(*rot))
    if not actor:
        raise RuntimeError(f"Failed to place {label}")
    actor.set_actor_label(label)
    return actor



def scale_dummy():
    """180 cm poseable-scale reference from engine primitives, no game content required."""
    sphere = ue.load_asset("/Engine/BasicShapes/Sphere")
    for label, offset, scale in [
        ("Head",(0,0,168),(.195,.215,.24)),("Neck",(0,0,155),(.11,.12,.14)),
        ("Chest",(0,0,134),(.41,.25,.49)),("Pelvis",(0,0,100),(.33,.216,.32))
    ]:
        part = spawn(sphere,"AF_Dummy_"+label,(160+offset[0],60+offset[1],offset[2]))
        part.set_actor_scale3d(ue.Vector(*scale))
    for sign in (-1,1):
        for label, dx, dy, z, scale in [
            ("Bicep",23,0,131,(.115,.12,.36)),("Forearm",25,-2,103,(.10,.10,.31)),
            ("Hand",25,-3,84,(.08,.089,.16)),("Thigh",9,0,72,(.155,.187,.48)),
            ("Shin",10,0,30,(.118,.135,.48)),("Shoe",10,-5,6,(.127,.26,.12))
        ]:
            part = spawn(sphere,f"AF_Dummy_{label}_{sign}",(160+sign*dx,60+dy,z))
            part.set_actor_scale3d(ue.Vector(*scale))


def populate(mesh):
    if library.does_asset_exist(MAP):
        raise RuntimeError(f"Map conflict {MAP}")
    if not levels.new_level(MAP):
        raise RuntimeError("Cannot create validation map")
    block = spawn(mesh,"AF_Block",(0,0,0))
    cube = ue.load_asset("/Engine/BasicShapes/Cube")
    spawn(cube,"AF_Metre",(-205,85,50))
    scale_dummy()
    ground = spawn(cube,"AF_Floor",(0,0,-5))
    ground.set_actor_scale3d(ue.Vector(20,20,.1))
    spawn(ue.PlayerStart,"AF_Start",(0,-300,98),(0,0,90))
    sun = spawn(ue.DirectionalLight,"AF_Key",(0,-100,420),(0,-38,55))
    sun.get_component_by_class(ue.DirectionalLightComponent).set_intensity(4.0)
    fill = spawn(ue.DirectionalLight,"AF_Fill",(0,0,400),(0,-50,-115))
    fill.get_component_by_class(ue.DirectionalLightComponent).set_intensity(1.3)
    spawn(ue.SkyAtmosphere,"AF_Sky",(0,0,0))
    spawn(ue.CameraActor,"AF_Eye",(255,-405,164),(0,-15,122))
    spawn(ue.CameraActor,"AF_Car",(415,-560,114),(0,-7,126))
    if not levels.save_current_level():
        raise RuntimeError("Map save failed")
    return block


def hit_actor(result):
    if result is None:
        return None
    if hasattr(result,"to_tuple"):
        fields = result.to_tuple()
        return fields[9] if fields[0] else None
    return result.get_editor_property("hit_actor")


def traces(block):
    check("unit_scale",vector(block.get_actor_scale3d())==[1,1,1],vector(block.get_actor_scale3d()))
    height = M["mesh"]["dimensions_cm"][2]
    for h,expect in ((height*(.13 if PROFILE=="tire" else .50),True),(height+15,False)):
        result = ue.SystemLibrary.line_trace_single(block,ue.Vector(0,-120,h),ue.Vector(0,120,h),
                    ue.TraceTypeQuery.ECC_VISIBILITY,False,[],ue.DrawDebugTrace.NONE,False)
        hit = hit_actor(result)
        check(f"trace_{h}",hit==block if expect else hit is None,
              hit.get_actor_label() if hit else None)
    # Player-sized sweep with 2 cm floor clearance. A real PIE walk is separate.
    sweep = ue.SystemLibrary.capsule_trace_single(block,ue.Vector(0,-180,90),ue.Vector(0,180,90),
        34.0,88.0,ue.TraceTypeQuery.ECC_VISIBILITY,False,[],ue.DrawDebugTrace.NONE,False)
    hit = hit_actor(sweep)
    check("player_capsule",hit==block,hit.get_actor_label() if hit else None)


def owned(path, kind):
    obj = existing(path)
    if not isinstance(obj,kind) or obj.get_path_name()!=path+"."+path.rsplit("/",1)[1]:
        raise RuntimeError(f"Expected {kind.__name__} at {path}")
    return obj


def check_references(mesh, mi, block):
    master = owned(MASTER,ue.Material)
    check("master",mi.get_editor_property("parent")==master,MASTER)
    check("mesh_slot",mesh.get_material(0)==mi,str(mesh.get_material(0)))
    instances = []
    for actor in actors.get_all_level_actors():
        for component in actor.get_components_by_class(ue.StaticMeshComponent):
            if component.get_editor_property("static_mesh")==mesh:
                instances.append(actor)
    check("one_block",instances==[block],[a.get_actor_label() for a in instances])
    for tag,param in {"BC":"BaseColorTexture","N":"NormalTexture","ORM":"ORMTexture"}.items():
        value = mechanics.get_material_instance_texture_parameter_value(mi,param)
        if value!=owned(DEST+"/T_"+NAME+"_"+tag,ue.Texture2D):
            raise RuntimeError("Unexpected texture reference: "+param)


def update_existing(mesh, mi):
    old = mechanics.get_material_instance_scalar_parameter_value(mi,"RoughnessMultiplier")
    if abs(old-JOB["previous_multiplier"])>1e-5 and abs(old-M["surface"]["roughness_multiplier"])>1e-5:
        raise RuntimeError(f"Unexpected manual RoughnessMultiplier {old} at {DEST}/MI_{NAME}")
    for tag in ("BC","N","ORM"):
        if "T_"+NAME+"_"+tag in JOB["replace"]:
            texture(tag)
    if "SM_"+NAME in JOB["replace"]:
        require_importer()
        mesh = import_asset("SM_"+NAME,ue.StaticMesh,True)
        mesh.set_material(0,mi)
        save(mesh)
    if "MI_"+NAME in JOB["replace"]:
        mechanics.set_material_instance_scalar_parameter_value(mi,"RoughnessMultiplier",M["surface"]["roughness_multiplier"])
        finish_parameters(mi)
        mechanics.update_material_instance(mi)
        save(mi)
    return mesh


def check_profile(block):
    if PROFILE:
        width,depth,height = M["mesh"]["dimensions_cm"]
        if PROFILE=="tire":
            fit = json.loads((BASE/"reports/blender.json").read_text("utf-8"))["fit"]
            inner = width*.5*fit["opening"]
            for complex_trace in (False,True):
                for label,x,expected in (("opening",0,False),("inner_gap",inner-1.6,False),
                                          ("bead",inner+1.6,True),("sidewall",width*.41,True)):
                    result = ue.SystemLibrary.line_trace_single(block,ue.Vector(x,-depth,height*.5),
                        ue.Vector(x,depth,height*.5),ue.TraceTypeQuery.ECC_VISIBILITY,complex_trace,
                        [],ue.DrawDebugTrace.NONE,False)
                    hit = hit_actor(result)
                    check(label+("_visual" if complex_trace else "_ucx"),hit==block if expected else hit is None,
                          hit.get_actor_label() if hit else None)
        if PROFILE=="container":
            result = ue.SystemLibrary.line_trace_single(block,ue.Vector(0,0,height+20),ue.Vector(0,0,height*.4),
                ue.TraceTypeQuery.ECC_VISIBILITY,False,[],ue.DrawDebugTrace.NONE,False)
            check("open_top",hit_actor(result) is None,"vertical trace through opening")
        return
    hit = ue.SystemLibrary.line_trace_single(block,ue.Vector(0,-110,50),ue.Vector(0,0,50),
                ue.TraceTypeQuery.ECC_VISIBILITY,False,[],ue.DrawDebugTrace.NONE,False)
    profile = json.loads((BASE/"reports/blender.json").read_text("utf-8"))["profile"]
    depth = .225
    if M["mesh"]["collision"]=="convex":
        t = (.5-profile["knee"])/(profile["height"]-profile["knee"])
        depth += t*(profile["top_half"]-depth)
    observed = hit.to_tuple()[5].y if hit_actor(hit)==block else None
    check("UCX_y_cm_at_50",observed is not None and abs(observed+depth*100)<1,
          {"observed":observed,"expected":-depth*100})


def run():
    world = ue.get_editor_subsystem(ue.UnrealEditorSubsystem).get_editor_world()
    ue.SystemLibrary.execute_console_command(world, "Editor.AsyncTextureCompilation 0")
    verify = VERIFY
    if MODE=="calibrate":
        if not verify:
            require_importer()
            for item in ("SM_AF_Cube","SM_AF_Axes"):
                if existing(DEST+"/"+item):
                    raise RuntimeError(f"Exists: {item}")
            cube = save(import_asset("SM_AF_Cube",ue.StaticMesh,True))
            asymmetric = save(import_asset("SM_AF_Axes",ue.StaticMesh,True))
        else:
            cube, asymmetric = (existing(DEST+"/"+name) for name in ("SM_AF_Cube","SM_AF_Axes"))
        check("cube_cm",dimensions(cube)==[100]*3,dimensions(cube))
        verify_mesh(asymmetric)
        return
    names = ["SM_"+NAME,"MI_"+NAME]+["T_"+NAME+"_"+t for t in ("BC","N","ORM")]
    if not verify and not (JOB and JOB["existing"]):
        if library.does_asset_exist(MAP):
            raise RuntimeError(f"Existing map. Inspect or use --verify: {MAP}")
        for path in [DEST+"/"+n for n in names]:
            if existing(path):
                raise RuntimeError(f"Partial import at {path}, refusing to mix generations")
        existing(MASTER)
        if bool(json.loads((BASE/"reports/blender.json").read_text("utf-8"))["test"]) != (MODE=="test"):
            raise ValueError("Test source mismatch")
        if not (BASE/"reports/textures.json").is_file():
            raise ValueError("Pack textures first")
        require_importer()
        textures = {tag:texture(tag) for tag in ("BC","N","ORM")}
        mesh = import_asset("SM_"+NAME,ue.StaticMesh,True)
        mi = material(textures)
        mesh.set_material(0,mi)
        save(mesh)
        block = populate(mesh)
    else:
        if not levels.load_level(MAP):
            raise RuntimeError(MAP)
        block, = [a for a in actors.get_all_level_actors() if a.get_actor_label()=="AF_Block"]
        mesh = owned(DEST+"/SM_"+NAME,ue.StaticMesh)
        mi = owned(DEST+"/MI_"+NAME,ue.MaterialInstanceConstant)
        if JOB and not verify:
            check_references(mesh,mi,block)
            mesh = update_existing(mesh,mi)
    if JOB:
        check_references(mesh,mi,block)
        check_profile(block)
        baked = json.loads((BASE/"reports/blender.json").read_text("utf-8"))
        if hasattr(mesh,"get_num_triangles"):
            triangles = mesh.get_num_triangles(0)
            check("lod0_triangles",triangles==baked["SM_"+NAME]["triangles"],triangles)
    verify_mesh(mesh)
    component = block.get_component_by_class(ue.StaticMeshComponent)
    actual = component.get_editor_property("static_mesh")
    check("actor_mesh", actual==mesh,actual.get_path_name() if actual else None)
    slot = component.get_material(0)
    check("actor_material",slot==mi,slot.get_path_name() if slot else None)
    traces(block)
    for tag,param in {"BC":"BaseColorTexture","N":"NormalTexture","ORM":"ORMTexture"}.items():
        value = mechanics.get_material_instance_texture_parameter_value(mi,param)
        check("MI_"+param,value==existing(DEST+"/T_"+NAME+"_"+tag),str(value))
    multiplier = mechanics.get_material_instance_scalar_parameter_value(mi,"RoughnessMultiplier")
    check("MI_RoughnessMultiplier",abs(multiplier-M["surface"]["roughness_multiplier"])<1e-5,multiplier)
    if PROFILE:
        wetness = mechanics.get_material_instance_scalar_parameter_value(mi,"Wetness")
        tint = mechanics.get_material_instance_vector_parameter_value(mi,"Tint")
        check("wetness",abs(wetness-M["surface"]["wetness"])<1e-5,wetness)
        rgb = [tint.r,tint.g,tint.b]
        check("tint",all(abs(x-y)<1e-5 for x,y in zip(rgb,M["surface"]["tint"])),rgb)
    check("slot0",mesh.get_material(0)==mi,str(mesh.get_material(0)))
    for tag in ("BC","N","ORM"):
        tex = existing(DEST+"/T_"+NAME+"_"+tag)
        dim = [tex.blueprint_get_size_x(),tex.blueprint_get_size_y()]
        srgb = tex.get_editor_property("srgb")
        flip = tex.get_editor_property("flip_green_channel")
        comp = tex.get_editor_property("compression_settings")
        expected = {"BC":ue.TextureCompressionSettings.TC_DEFAULT,"N":ue.TextureCompressionSettings.TC_NORMALMAP,
                    "ORM":ue.TextureCompressionSettings.TC_MASKS}[tag]
        check(tag,dim==[M["surface"]["resolution"]]*2 and srgb==(tag=="BC") and not flip and comp==expected,
              [dim,srgb,flip,str(comp)])
    found = library.list_assets(DEST,recursive=False,include_folder=False)
    check("assets",sorted(p.split(".")[0] for p in found if not p.startswith(MAP+".")) ==
                   sorted(DEST+"/"+s for s in names),list(found))


try:
    run()
    report["ok"] = True
    ue.log("BAF VALIDATED")
except Exception:
    report["ok"] = False
    report["exception"] = traceback.format_exc()
    ue.log_error(report["exception"])
    raise
finally:
    report["duration_s"] = round(time.perf_counter()-start,2)
    name = "ue_verify" if os.environ.get("BAF_VERIFY")=="1" else "ue_import"
    (REPORTS/(name+".json")).write_text(json.dumps(report,indent=2),"utf-8")

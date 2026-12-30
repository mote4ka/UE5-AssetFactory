"""Shared file and manifest validation. Never install packages or models during a build."""
import math
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tomllib

from PIL import Image

from pipeline import comfy

ROOT = Path(__file__).resolve().parents[1]


def settings():
    cfg = tomllib.loads((ROOT/"config.local.toml").read_text("utf-8"))["local"]
    for field in ("portable","blender","unreal","project"):
        if cfg.get(field):
            cfg[field] = (ROOT/cfg[field]).resolve()
    if not isinstance(cfg.get("timeout_s"),int) or cfg["timeout_s"]<=0:
        raise ValueError("config.local.toml: expected positive timeout_s")
    return cfg


def identifier(value):
    if not isinstance(value,str) or not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]{0,62}",value):
        raise ValueError(f"Invalid asset name: {value!r}")
    return value


PROFILES = {
    "bag": ("polyethylene","compound"),
    "tire": ("rubber","ring"),
    "sofa": ("upholstery","compound"),
    "container": ("painted_steel","compound"),
}


def fraction(v):
    return type(v) in (float,int) and math.isfinite(v) and 0<=v<=1


def check_prop(m):
    mesh, surface = m["mesh"], m["surface"]
    profile = mesh["profile"]
    if PROFILES.get(profile)!=(surface["material"],mesh["collision"]):
        raise ValueError("Unsupported profile, material or collision")
    if mesh["pivot"]!="bottom_center" or mesh["nanite"] is not False:
        raise ValueError("Unexpected pivot or Nanite setting")
    dims = mesh["dimensions_cm"]
    if len(dims)!=3 or any(type(d) not in (float,int) or not 10<=d<=500 for d in dims):
        raise ValueError("Invalid centimetre dimensions")
    if (profile=="tire" and dims[0]!=dims[2]) or type(mesh["target_triangles"])!=int or mesh["target_triangles"]<=0:
        raise ValueError("Invalid tire diameter or triangle budget")
    if m["source"]["mode"]!=("procedural" if profile=="container" else "image"):
        raise ValueError("Invalid profile source")
    if len(surface["tint"])!=3 or not all(fraction(x) for x in surface["tint"]) or not fraction(surface["wetness"]):
        raise ValueError("Expected three tint components and wetness within 0..1")
    wear = surface["wear"]
    if (type(wear["seed"])!=int or not 0<=wear["seed"]<2**32 or
            not all(fraction(wear[k]) for k in ("bottom","dust","crevices","chips"))):
        raise ValueError("Invalid wear settings")
    if surface["metallic"]!=("mask" if profile=="container" else 0):
        raise ValueError("Metallic mask is reserved for the steel container")
    if m["id"]=="concrete_block_01":
        raise ValueError("Reserved P0 asset identity")


def manifest(asset, read=comfy.load):
    identifier(asset.name)
    m = read(asset/"manifest.json")
    stem = identifier(m["stem"])
    identifier(m["surface"]["material"])
    if m["schema_version"]!=1 or m["id"]!=asset.name:
        raise ValueError("Manifest schema or asset id mismatch")
    profile = m["mesh"].get("profile")
    if profile is not None:
        check_prop(m)
    if profile!="container":
        if m["source"]["mode"]!="image" or not re.fullmatch(r"references/[\w.-]+\.png",m["source"]["file"]):
            raise ValueError("Expected an isolated references/*.png input")
        shape = m["shape"]
        if (shape["workflow"]!="hy3d_20.api.json" or type(shape["seed"]) is not int
                or not 0<=shape["seed"]<2**64 or shape["variants"]!=1):
            raise ValueError("P1 requires one HY3D 2.0 candidate and a valid seed")
    mesh = m["mesh"]
    if profile is None and (mesh["dimensions_cm"]!=[180,45,65] or mesh["pivot"]!="bottom_center"
            or mesh["nanite"] is not False or mesh["collision"] not in ("convex","box")
            or type(mesh["target_triangles"]) is not int or mesh["target_triangles"]<=0):
        raise ValueError("Expected fitted 180x45x65 cm barrier, convex or box, positive triangle budget")
    s = m["surface"]
    if "fab_layers" in s:
        from pipeline import fab_layers
        fab_layers.validate(s, profile)
    if "detail" in s:
        from pipeline.decals import validate
        validate(s["detail"],profile)
    if (s["resolution"] not in (1024,2048,4096) or type(s["resolution"]) is not int
            or type(s["bake_margin_px"]) is not int or s["bake_margin_px"]<=0
            or s["normal_export"]!="DirectX" or s["packing"]!="ORM" or (profile is None and s["metallic"] not in ((0,"mask") if "detail" in s else (0,)))):
        raise ValueError("Unsupported PBR settings")
    for field in ("roughness_multiplier","tile_size_m"):
        v = s[field]
        if type(v) not in (int,float) or not math.isfinite(v) or v<0 or (field=="tile_size_m" and v==0):
            raise ValueError(f"Invalid {field}")
        s[field] = float(v)
    if m["ue"]["destination"]!="/Game/Environment/Props/"+stem or m["ue"]["master"]!="/Game/Materials/M_Master_StaticProp"+("_P2" if profile else ""):
        raise ValueError("Only the designated validation paths are managed")
    if (stem.casefold()=="concreteblock_01") != (asset.name=="concrete_block_01"):
        raise ValueError("Reserved P0 asset identity")
    # UE object paths are case insensitive. Reject aliases before touching the cache.
    for sibling in asset.parent.glob("*/manifest.json"):
        if sibling.parent.name==asset.name:
            continue
        if sibling.parent.name.casefold()==asset.name.casefold() or str(read(sibling).get("stem","")).casefold()==stem.casefold():
            raise ValueError(f"Duplicate UE stem or asset id: {sibling}")
    return m


def inputs(root, asset, m):
    graph = root/"workflows"/m["shape"]["workflow"]
    pins = comfy.load(graph.with_name("hy3d_20.inputs.json"))
    node, key = pins["checkpoint"]
    name = comfy.load(graph)[node]["inputs"][key]
    if name!="hunyuan3d-dit-v2_fp16.safetensors":
        raise ValueError("Unsupported checkpoint")
    image = asset/m["source"]["file"]
    with Image.open(image) as im:
        if im.format!="PNG" or im.mode!="RGBA" or im.size!=(1024,1024):
            raise ValueError(f"Expected RGBA 1024x1024: {image}")
        im.verify()
    return dict(seed=m["shape"]["seed"],image_sha256=comfy.digest(image),graph_sha256=comfy.digest(graph),
                checkpoint=name,checkpoint_sha256=pins["checkpoint_sha256"])


def valid_glb(folder, record):
    name = record.get("glb","")
    if not re.fullmatch(r"\d+_[0-9a-f]{32}\.glb",name):
        raise ValueError("Bad candidate filename")
    path = folder/name
    if comfy.digest(path)!=record.get("glb_sha256") or comfy.validate_glb(path)!=record["triangles"]:
        raise ValueError(f"GLB hash/geometry mismatch: {path}")
    return path


def project_file(cfg):
    project = cfg["project"]
    if project!=(ROOT/"validation/AssetValidation.uproject").resolve() or not project.is_file():
        raise ValueError(f"Expected the dedicated validation project, got {project}")
    enabled = {p["Name"] for p in comfy.load(project)["Plugins"] if p["Enabled"]}
    if not {"PythonScriptPlugin","EditorScriptingUtilities"}.issubset(enabled):
        raise ValueError("Missing validation project plugins")
    return project


def doctor(asset):
    results = {}
    def inspect(name, fn):
        try:
            value = fn()
            results[name]={"ok":True,"value":value}
        except Exception as exc:
            results[name]={"ok":False,"error":str(exc)}
    def command(args):
        return subprocess.check_output(args,stderr=subprocess.STDOUT,text=True,errors="replace",
                                       timeout=30).strip().splitlines()[0]
    def engine():
        p = project_file(cfg)
        exe=cfg["unreal"]
        if not exe.is_file():
            raise FileNotFoundError(exe)
        version = comfy.load(exe.parents[2]/"Build/Build.version")
        return {"project":str(p),"version":".".join(str(version[x+"Version"]) for x in ("Major","Minor","Patch"))}
    def probe():
        info = comfy.run(False, asset)
        if not any(d["type"]=="cuda" for d in info["devices"]):
            raise ValueError("CUDA unavailable")
        return dict(version=info["comfy_version"],nodes=len(info["nodes"]),device=info["devices"][0]["name"])
    def weights():
        meta = comfy.load(ROOT/"workflows/hy3d_20.inputs.json")
        path = cfg["portable"]/"ComfyUI/models/checkpoints/hunyuan3d-dit-v2_fp16.safetensors"
        if comfy.digest(path)!=meta["checkpoint_sha256"]:
            raise ValueError("Incorrect checkpoint checksum")
        return str(path)
    def maps():
        folder = ROOT/"materials"/m["surface"]["material"]/"maps"
        result = {}
        for tag in ("BaseColor","Roughness"):
            with Image.open(folder/(tag+".png")) as im:
                result[tag]=im.size
                im.verify()
        return result
    def selection():
        pinned = comfy.load(asset/"generated/selected.json")
        expected = inputs(ROOT,asset,m)
        if not expected.items()<=pinned.items():
            raise ValueError("GLB selection is outdated")
        return valid_glb(asset/"generated",pinned).name
    cfg = settings()
    m = manifest(asset)
    inspect("manifest",lambda: m["id"])
    inspect("disk_free_gib",lambda: round(shutil.disk_usage(ROOT).free/2**30,1))
    inspect("python",lambda:sys.version.split()[0])
    inspect("gpu",lambda:command(["nvidia-smi","--query-gpu=name,driver_version,memory.total,memory.free","--format=csv,noheader"]))
    image = m["source"]["mode"]=="image"
    if image:
        inspect("reference",lambda:inputs(ROOT,asset,m)["image_sha256"])
        inspect("selection",selection)
    if "profile" in m["mesh"]:
        inspect("profile",lambda:m["mesh"]["profile"])
    else:
        inspect("maps",maps)
        if "fab_layers" in m["surface"]:
            from pipeline import fab_layers
            inspect("fab_layers",lambda: list(fab_layers.sources(ROOT, m["surface"])))
    inspect("blender",lambda:command([cfg["blender"],"--version"]))
    inspect("unreal",engine)
    if image:
        inspect("weights",weights)
        inspect("comfy_api",probe)
        if "sdxl" in m["source"]:
            def sdxl():
                model = comfy.load(ROOT/"workflows/sdxl.inputs.json")
                file = cfg["portable"]/"ComfyUI/models/checkpoints"/model["checkpoint"]
                if comfy.digest(file)!=model["checkpoint_sha256"]:
                    raise ValueError("SDXL checksum mismatch")
                return str(file)
            inspect("sdxl",sdxl)
    return results

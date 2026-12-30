"""Run the barrier dependency graph up to mesh, export, or the validation project."""
import math
import re

import numpy
import PIL
from PIL import Image

from pipeline import comfy, contract, finish, pack
from pipeline.comfy import load
from pipeline.jobs import Job, write_json

ROOT = contract.ROOT


def approved(job, m):
    expected = contract.inputs(job.root,job.asset,m)
    folder = job.asset/"generated"
    choice = folder/"selected.json"
    job.source(job.asset/m["source"]["file"])
    job.source(job.root/"workflows"/m["shape"]["workflow"])
    job.source(job.root/"workflows/hy3d_20.inputs.json")
    with job.event("shape",expected) as e:
        if choice.exists():
            job.source(choice)
            selection = load(choice)
            if expected.items()<=selection.items():
                glb = contract.valid_glb(folder,selection)
                for key in ("rotate_z","cage_mm"):
                    if not math.isfinite(selection[key]) or (key=="cage_mm" and selection[key]<=0):
                        raise ValueError(f"Bad selection value: {key}")
                e.update(status="skip",reason="approved GLB",files={glb.name:job.source(glb)},
                         prompt_id=selection["prompt_id"])
                return selection,glb
        if job.verify:
            raise ValueError("No matching approved GLB")
        # A previous generation can be awaiting inspection or still running.
        pending, candidates = [], []
        for record in sorted(folder.glob("*.json")):
            if not re.fullmatch(r"[a-f0-9]{32}",record.stem):
                continue
            info = load(record)
            if not expected.items()<=info.items() or "error" in info:
                continue
            if info.get("glb"):
                candidates.append(contract.valid_glb(folder,info).name)
            elif (info.get("prompt_id") or info.get("state")=="submitting") and info.get("job")==record.stem:
                pending.append(info)
        if not candidates:
            if len(pending)>1:
                raise RuntimeError("Multiple pending prompts. Inspect generated/*.json before submitting")
            def submitted(meta):
                e.update(job=meta["job"],prompt_id=meta["prompt_id"])
                write_json(job.path,job.log)
            event = dict(name="comfy",submission=not pending)
            job.log["processes"].append(event)
            info = comfy.run(True,job.asset,pending[0] if pending else None,submitted)
            candidates.append(info["glb"])
        e["candidates"] = candidates
        raise RuntimeError("Review GLB, then use asset select with --reason: "+", ".join(candidates))


def uv_settings(low, surface):
    size = surface["resolution"]
    # The P0 contract uses a 16 px margin at 2K. Cap it at the available gap.
    limit = math.floor(low["uv_gap"]*size/2)
    margin = min(surface["bake_margin_px"],limit,round(16*size/2048) if size<2048 else limit)
    if margin<1:
        raise ValueError("UV gap too small")
    return dict(resolution=size,uv_gap_px=round(low["uv_gap"]*size,2),margin_px=margin)


def export_asset(job,cfg,m,until):
    stem = m["stem"]
    mesh,surface = m["mesh"],m["surface"]
    if "fab_layers" in surface and until != "mesh":
        from pipeline import fab_layers
        paths = fab_layers.sources(job.root, surface, job.source)
    chosen,glb = approved(job,m)
    work = job.asset if job.verify else job.work
    for folder in ("reports","export","meshes","textures/baked","textures/raw"):
        if not job.verify:
            (work/folder).mkdir(exist_ok=True,parents=True)
    job.log["settings"]={"asset":stem,"mesh":mesh,"surface":surface}
    # Read a local executable fingerprint. Cache checks must not spawn Blender.
    blender = cfg.get("blender")
    tool = job.source(blender) if blender and blender.is_file() else job.old.get("blender_binary")
    if tool:
        job.entries["blender_binary"]=tool
    code = {s:job.source(job.root/"blender"/s) for s in ("build.py","geometry.py","profile_fit.py")}
    blender_key = {"builder":code["build.py"],"binary":tool}
    python_key = {"pillow":PIL.__version__,"numpy":numpy.__version__,
                  "finish":job.source(job.root/"pipeline/finish.py")}
    uv = None

    def execute(stage):
        if not blender or not blender.is_file():
            raise FileNotFoundError(f"Blender unavailable for {stage}")
        local = dict(m)
        if uv:
            local["surface"] = dict(surface,bake_margin_px=uv["margin_px"])
        write_json(work/"manifest.json",local)
        args = [blender,"--background","--factory-startup","--disable-autoexec","--python-exit-code","1",
                "--python",job.root/"blender/build.py","--","--out",work,"--manifest",work/"manifest.json",
                "--stage",stage,"--glb",glb,"--rotate-z",str(chosen["rotate_z"]),"--cage-mm",str(chosen["cage_mm"])]
        job.run("blender-"+stage,args,cfg["timeout_s"])
        report = load(work/f"reports/blender_{stage}.json")
        if report["test"] or not report["seconds"]:
            raise ValueError(f"Invalid Blender report for {stage}")

    def bake(stage, params, names, after=None, extra=()):
        def run():
            execute(stage)
            if after:
                after()
        outputs = [f"textures/raw/{s}.png" for s in names]+list(extra)+[f"reports/blender_{stage}.json"]
        return job.stage(stage,{**blender_key,**params},outputs,run)

    high = bake("high",{"glb":chosen["glb_sha256"],"rotation":chosen["rotate_z"],
                       "dimensions":mesh["dimensions_cm"],"pivot":mesh["pivot"],"code":code},[],
                extra=("meshes/RAW.blend","meshes/HIGH.blend"))
    high_report = load(work/"reports/blender_high.json")
    job.log["blender_version"]=high_report["blender"]
    low = bake("low",{"high":high["meshes/HIGH.blend"],"profile":high_report["profile"],
                      "budget":mesh["target_triangles"],"stem":stem,"geometry":code["geometry.py"]},[],
               extra=("meshes/LOW.blend",))
    low_report = load(work/"reports/blender_low.json")
    stats = low_report["SM_"+stem]
    if (stats["triangles"]>mesh["target_triangles"] or stats["non_manifold_edges"]
            or stats["degenerate_faces"] or not stats["triangles"]):
        raise ValueError("Invalid LOW geometry")
    uv = uv_settings(low_report,surface)
    job.stage("uv",dict(low=low["meshes/LOW.blend"],**uv),["reports/uv.json"],
              lambda:write_json(work/"reports/uv.json",uv))
    if until=="mesh":
        return
    fbx_rel = f"export/SM_{stem}.fbx"
    fbx = bake("fbx",{"low":low["meshes/LOW.blend"],"collision":mesh["collision"],
                     "profile":high_report["profile"]},[],extra=(fbx_rel,))
    size = surface["resolution"]
    common = {"low":low["meshes/LOW.blend"],**uv}
    transfer = bake("transfer",{**common,"cage_mm":chosen["cage_mm"],"samples":32,
                               "high":high["meshes/HIGH.blend"]},["Coverage","NormalGL","AO"])
    scans = {}
    detail = surface.get("detail")
    for stage,name in (("color","BaseColor"),("roughness","Roughness")):
        path = job.root/"materials"/surface["material"]/"maps"/(name+".png")
        rel = "textures/baked/"+name+".png"
        result = bake(stage,{**common,**python_key,"source":job.source(path),"tile_size_m":surface["tile_size_m"]},
                      [name],None if detail else lambda:finish.normalize(work,size,name),() if detail else (rel,))
        scans[name] = result["textures/raw/"+name+".png"]
    maps = {k:v for k,v in transfer.items() if k.endswith(".png")}
    if detail:
        from pipeline import concrete, texture
        params = dict(python_key,**common,scans=scans,maps=maps,detail=detail,metallic=surface["metallic"],
                      step=low_report["step"],profile=low_report["profile"],geometry=code["geometry.py"],
                      scripts={p:job.source(job.root/"pipeline"/p) for p in ("concrete.py","texture.py","decals.py")})
        files = [f"textures/baked/{n}.png" for n in (*texture.MAPS,*texture.MASKS,"Decals")]
        files.extend(["reports/projection.json","reports/missed.png","reports/detail.json"])
        if "fab_layers" in surface:
            params["fab_layers"] = dict(base=surface["material"], overlays=surface["fab_layers"])
            for p in ("fab_layers.py", "fab_library.py"):
                params["scripts"][p] = job.source(job.root/"pipeline"/p)
            files.extend(["textures/baked/FabWeights.png","reports/fab_layers.json"])

            def apply_surface():
                fab_layers.bake(work, surface, low_report, uv["margin_px"], paths)
        else:
            def apply_surface():
                concrete.bake(work, surface, low_report, uv["margin_px"])
        geometry = job.stage("surface",params,files,apply_surface)
        job.entries.pop("geometry_maps",None)
    else:
        geometry = job.stage("geometry_maps",dict(python_key,size=size,maps=maps),
                  ["textures/baked/"+k+".png" for k in ("NormalGL","AO","Metallic")]+
                  ["reports/projection.json","reports/missed.png"],lambda:finish.geometry_maps(work,size))
        job.entries.pop("surface",None)
    outputs = {"SM":fbx[fbx_rel]}
    for tag,names in (("BC",["BaseColor"]),("N",["NormalGL"]),("ORM",["AO","Roughness","Metallic"])):
        rel = f"export/T_{stem}_{tag}.png"
        params = dict(size=size,stem=stem,format=tag,code=job.source(job.root/"pipeline/pack.py"),
                      pillow=PIL.__version__,maps={n:comfy.digest(work/f"textures/baked/{n}.png") for n in names})
        job.stage("pack_"+tag,params,[rel],
                  lambda:pack.pack_pbr(work/"textures/baked",work/"export",stem,size,[tag]))
        with Image.open(work/rel) as image:
            if image.mode!="RGB" or image.size!=(size,size):
                raise ValueError(f"Invalid output: {rel}")
            image.verify()
        outputs[tag] = job.entries["pack_"+tag]["files"][rel]

    def summarize():
        report = {**high_report,**low_report,**uv,"collision":mesh["collision"],
                  "source":str(glb),"cage_mm":chosen["cage_mm"]}
        seconds = {}
        for step in ("high","low","fbx","transfer","color","roughness"):
            result = load(work/f"reports/blender_{step}.json")
            seconds[step] = max(result["seconds"].values())
        report["seconds"] = dict(seconds,done=round(sum(seconds.values()),3))
        write_json(work/"reports/blender.json",report)
        finish.summary(work,stem)
    job.stage("export",{**python_key,"outputs":outputs,"projection":geometry["reports/projection.json"],
              "receipts":{n:v for n,v in job.done.items() if n.startswith(("high","low","fbx","transfer","color","roughness","uv"))}},
              ["reports/blender.json","reports/textures.json"],summarize)
    return outputs


def build(asset,target="all",resume=False,verify=False):
    cfg = contract.settings()
    m = contract.manifest(asset)
    job = Job(ROOT,asset,target,resume,verify)
    with job.session():
        job.source(asset/"manifest.json")
        job.source(ROOT/"config.local.toml")
        if "profile" in m["mesh"]:
            from pipeline.props import export_prop
            outputs = export_prop(job,cfg,m,target)
        else:
            outputs = export_asset(job,cfg,m,target)
        if target=="all":
            from pipeline.unreal import update
            update(job,cfg,m,outputs)
    return job.log

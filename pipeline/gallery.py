"""A common camera for P2 and a separate, disposable dense-mesh comparison."""
import os
from pathlib import Path
import statistics

from PIL import Image
import numpy as np

from pipeline import contract
from pipeline.batch import LIBRARY
from pipeline.comfy import load
from pipeline.jobs import Job, actual, replace_file, write_json
from pipeline.unreal import inventory, packages

ROOT = contract.ROOT
LEVEL = Path("Maps/L_AssetShowcase.umap")
GROUND = Path("Maps/MI_AssetShowcase_Ground.uasset")


def editor(job,cfg,project,mode,script=ROOT/"unreal/gallery.py"):
    args = [cfg["unreal"],project,"-unattended","-nop4","-nosplash","-nosound","-NoLiveCoding",
            "-NoAnalytics","-DisableAllScreenMessages","-RenderOffscreen","-NoAutoLoadPackages",
            "-NoAssetRegistryCache","-stdout","-FullStdOutLogOutput",
            "-ExecCmds=Interchange.FeatureFlags.Import.FBX 0","-ExecutePythonScript="+str(script)]
    if mode=="weathering":
        args += ["-csvGpuStats"]
    if mode in ("dense","compare"):
        args += ["-d3d12","-sm6"]
    job.run("gallery-"+mode,args,cfg["timeout_s"],dict(os.environ,BAF_RUN=job.run_id,BAF_SCENE=mode,BAF_ASSET=job.asset.name))
    report = load(job.logs/job.run_id/(mode+".json"))
    if not report["ok"]:
        raise RuntimeError(f"Unreal {mode}: {report.get('error') or 'see '+mode+'.json'}")
    return report


def image_check(file):
    with Image.open(file) as im:
        if im.format!="PNG" or im.width<1200 or np.std(np.asarray(im.convert("L")))<3:
            raise ValueError(f"Invalid frame: {file}")
        im.load()


def collect(job,folder,project,keys,*,verify_exports=False):
    files,items = {},[]
    for key in keys:
        asset = ROOT/"assets"/key
        m = contract.manifest(asset)
        state = load(ROOT/"runtime/p1"/key/"state.json")
        paths = packages(m)
        if verify_exports or len(keys)>1:
            built = state["ue"]["inputs"]
            if built.get("manifest")!=job.source(asset/"manifest.json"):
                raise RuntimeError(f"Stale manifest. Run asset build {key} --all")
            for tag in ("SM","BC","N","ORM"):
                output=paths[tag].with_suffix(".fbx" if tag=="SM" else ".png").name
                if built[tag]!=job.source(asset/"export"/output):
                    raise RuntimeError(f"Reimport required: {key}/{output}")
        src = project.parent/"Content"
        if inventory(src,paths)!=state["ue"]["packages"]:
            raise RuntimeError(f"Changed UE packages: {key}")
        for tag,rel in paths.items():
            if tag!="MAP":
                files[rel.as_posix()] = job.source(src/rel)
                replace_file(src/rel,folder/"Content"/rel)
        items.append({"id":key,"mesh":m["ue"]["destination"]+"/SM_"+m["stem"],
                      "mi":m["ue"]["destination"]+"/MI_"+m["stem"],"size":m["mesh"]["dimensions_cm"]})
    return dict(items=items,packages=files,script=job.source(ROOT/"unreal/gallery.py"))


def gallery(benchmark=False):
    cfg = contract.settings()
    project=contract.project_file(cfg)
    template = project.parent/"Config/DefaultEngine.example.ini"
    job=Job(ROOT,ROOT/"assets"/LIBRARY[0],"benchmark" if benchmark else "scene",resume=True)
    with job.session():
        folder = job.cache/"sandbox"/job.run_id/"validation"
        reports = job.logs/job.run_id
        reports.mkdir()
        replace_file(project,folder/project.name)
        replace_file(template,folder/"Config/DefaultEngine.ini")
        target = folder/project.name
        inputs=collect(job,folder,project,LIBRARY[:1] if benchmark else LIBRARY)
        write_json(reports/"inputs.json",inputs)
        with job.event(job.log["target"],inputs) as e:
            if benchmark:
                compare(job,cfg,target,reports,e)
            else:
                scene(job,cfg,project,target,reports,inputs,e)
    return job.log


def scene(job,cfg,project,target,reports,inputs,e):
    dest = project.parent/"Content"/LEVEL
    frame = job.asset/"previews/ue_group.png"
    prior = job.old.get("showcase",{})
    old = actual(dest)
    old_frame = actual(frame)
    if old and old!=prior.get("level"):
        raise RuntimeError(f"Foreign or edited showcase: {dest}")
    ground = project.parent/"Content"/GROUND
    old_ground = actual(ground)
    if old_ground and old_ground!=prior.get("ground"):
        raise RuntimeError(f"Foreign or edited ground: {ground}")
    if not old or not old_ground or prior.get("inputs")!=inputs:
        editor(job,cfg,target,"create")
    else:
        replace_file(dest,target.parent/"Content"/LEVEL)
        replace_file(ground,target.parent/"Content"/GROUND)
    result = editor(job,cfg,target,"group")
    if len(result["actors"])!=5:
        raise ValueError(result)
    level = target.parent/"Content"/LEVEL
    image = reports/"group.png"
    image_check(image)
    material = target.parent/"Content"/GROUND
    job.changes[ground] = (material,old_ground,actual(material))
    job.changes[dest] = (level,old,actual(level))
    job.changes[frame] = (image,old_frame,actual(image))
    job.entries["showcase"] = dict(level=actual(level),ground=actual(material),inputs=inputs,run=job.run_id)
    e.update(status="verified",actors=result["actors"],camera=result["camera"],frame=str(frame))


def compare(job,cfg,target,reports,e):
    ini = target.parent/"Config/DefaultEngine.ini"
    with ini.open("a",encoding="utf-8") as f:
        f.write("\n[/Script/WindowsTargetPlatform.WindowsTargetSettings]\n"
                "DefaultGraphicsRHI=DefaultGraphicsRHI_DX12\n"
                "+D3D12TargetedShaderFormats=PCD3D_SM6\n")
    high = job.asset/"meshes/HIGH.blend"
    if job.source(high)!=job.old["high"]["files"]["meshes/HIGH.blend"]:
        raise ValueError("Restore a validated HIGH first")
    script = ROOT/"blender/dense.py"
    job.run("dense",[cfg["blender"],"--background","--factory-startup","--disable-autoexec",
        "--python-exit-code","1","--python",script,"--",high,reports],cfg["timeout_s"])
    imported = editor(job,cfg,target,"dense")
    result = editor(job,cfg,target,"compare")
    if not imported["nanite"] or not result["nanite"]:
        raise ValueError("Nanite not enabled")
    stats = {}
    masks = []
    log = (job.logs/(job.run_id+"-gallery-compare.log")).read_text("utf-8",errors="replace")
    if 'shaderplatform="PCD3D_SM6"' not in log and "Feature Level SM6 is supported and will be used" not in log:
        raise RuntimeError("SM6 was not selected. Nanite comparison is invalid")
    names = ("SM_ConcreteBlock_01","SM_BAF_Dense")
    for mode,name in zip(("low","high"),names):
        frame = reports/(mode+".png")
        image_check(frame)
        with Image.open(frame) as im:
            masks.append(np.asarray(im.convert("L"))>30)
        times = result["times_ms"][mode]
        rel = Path("Environment/Props/ConcreteBlock_01") if mode=="low" else Path("BAF_Test")
        package = target.parent/"Content"/rel/(name+".uasset")
        resources = parse_memory(log,name)
        mask = masks[-1]
        if not .03<mask.mean()<.85 or mask[[0,-1],:].any() or mask[:,[0,-1]].any():
            raise ValueError(f"Clipped or blank silhouette: {frame}")
        stats[mode] = dict(median_ms=statistics.median(times),p95_ms=float(np.percentile(times,95)),
                           frames=len(times),package_bytes=package.stat().st_size,resources=resources)
    common=np.logical_and(*masks).sum()
    union=np.logical_or(*masks).sum()
    if not union or not .03<union/masks[0].size<.85:
        raise ValueError(f"Inspect silhouette masks {reports}")
    metrics = dict(shader_model="PCD3D_SM6",values=stats,silhouette_IoU=float(common/union),nanite=imported,engine=result["engine"])
    write_json(reports/"metrics.json",metrics)
    e.update(status="verified",**metrics)


def parse_memory(log, name):
    """Obj List reports exclusive resource KB, not per-mesh GPU memory."""
    last = None
    for line in log.splitlines():
        parts = line.rsplit("]",1)[-1].split()
        if len(parts)==8 and parts[0]=="StaticMesh" and parts[1].endswith("/"+name+"."+name):
            last = dict(zip(("NumKB","MaxKB","ResExcKB","ResExcDedSysKB","ResExcDedVidKB","ResExcUnkKB"),
                            map(float,parts[2:])))
    if last is None:
        raise ValueError("Missing Obj List memory counters for "+name)
    return last

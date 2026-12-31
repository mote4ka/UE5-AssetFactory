"""Build agent-authored materials on verified geometry in a disposable Unreal project."""
import json

import numpy as np
from PIL import Image

from pipeline import contract, gallery, recipes, variant_maps, variations
from pipeline.batch import LIBRARY
from pipeline.build import build
from pipeline.comfy import load
from pipeline.jobs import Job, replace_file, write_json

ROOT = contract.ROOT
STAGES = ("wear","layers","decals")


def controls(recipe, scans=None):
    values = {}
    relief = [0.]*4
    heights = [0.]*4
    for i,layer in enumerate(recipe.get("layers",[])):
        values[f"Layer{i}"] = [layer["tile_cm"],layer.get("roughness",.75),layer.get("metallic",0)]
        relief[i] = layer.get("height_mm",0)
        if "fab" in layer:
            heights[i] = scans[layer["name"]]["tile_cm"][1]
    values["ScanABC"] = heights[:3]
    values["ScanD"] = [heights[3],0,0]
    values["ReliefABC"] = relief[:3]
    values["ReliefD"] = [relief[3],0,0]
    for i,mark in enumerate(recipe.get("decals",[])):
        values[f"Stamp{i}"] = [recipes.PLANES[mark["plane"]],mark.get("roughness",.75),mark.get("height_mm",0)]
    return values


def group(m,recipe,defaults,seed,count,station):
    profile = m["mesh"].get("profile","block")
    key = m["id"]
    w,d,h = m["mesh"]["dimensions_cm"]
    n = min(count,3)
    pitch = w+max(14,w*.14)
    origin = station*4800
    eye = [origin,-round(max(pitch*n*.59,h*2.35)+d/2),round(h*.5+max(pitch*n*.59,h*2.35)*.33)]
    copies = []
    for index in range(count):
        value = (seed+index*2654435761)%2**32
        copy = recipes.placement(recipe["data"],value,defaults[profile])
        pos = [origin+round(((n-1)/2-index%3)*pitch,2),index//3*(d+65),0]
        copies.append(dict(copy,name=f"VAR_{key}_{index:02}",position=pos))
    return dict(id=key,profile=profile,recipe=recipe,copies=copies,vectors=controls(recipe["data"],recipe.get("scans")),
                size=[w,d,h],yaw=180 if profile=="sofa" else 0,tint=m["surface"].get("tint",[1,1,1]),
                roughness=m["surface"]["roughness_multiplier"],view=dict(eye=eye,target=[origin,0,h*.5]))


def review(plan,out):
    groups = []
    for row in plan["groups"]:
        choices = {mark["name"]:[art.get("text") or art.get("png") or art.get("kind") or
                                  row["recipe"]["scans"][mark["name"]+"/"+str(i)]["title"]
                                  for i,art in enumerate(mark["choices"])]
                   for mark in row["recipe"]["data"].get("decals",[])}
        groups.append(dict(id=row["id"],copies=row["copies"][:3],count=len(row["copies"]),
                           recipe=row["recipe"]["path"],choices=choices))
    template = (ROOT/"pipeline/variant_review.html").read_text("utf-8")
    data = json.dumps(groups,allow_nan=False).replace("<","\\u003c")
    (out/"review.html").write_text(template.replace("__VARIANT_DATA__",data),"utf-8")


def metrics(plan,result,out,folder,log):
    for line in log.splitlines():
        if any(s in line for s in ("Failed to compile Material","LogShaderCompilers: Error:","Ensure condition failed:")):
            raise RuntimeError(line.strip())
    if not (folder/"Content/BAF_P4/L_Variants.umap").is_file():
        raise ValueError("Missing variants level")
    expected = [c for row in plan["groups"] for c in row["copies"]]
    for wanted,actor in zip(expected,result["actors"],strict=True):
        if wanted["name"]!=actor["name"] or not np.allclose(wanted["values"],actor["values"],rtol=0,atol=1.e-6):
            raise ValueError("Missing or altered placement "+wanted["name"])
    report = dict(engine=result["engine"],actors=len(expected),assets={})
    for row in plan["groups"]:
        key = row["id"]
        cameras = [result["captures"][key+"_"+s] for s in STAGES]
        if cameras[0][:3]!=row["view"]["eye"] or any(c!=cameras[0] for c in cameras):
            raise ValueError("Camera drift on "+key)
        changes,regions = {},{}
        boxes = variations.regions(dict(cameras={key:row["view"]["eye"]},target=row["view"]["target"],
                                        size=row["size"],positions=[c["position"] for c in row["copies"][:3]]),key)
        previous = None
        for stage in STAGES:
            path = out/(key+"_"+stage+".png")
            gallery.image_check(path)
            with Image.open(path) as im:
                if im.size!=(1920,960):
                    raise ValueError(f"Bad frame {path}")
                frame = np.array(im.convert("RGB"),np.int16)
            if previous is not None:
                changed = np.abs(frame-previous).max(axis=2)>12
                changes[stage] = int(changed.sum())
                regions[stage] = [int(changed[max(0,t):b,max(0,l):r].sum()) for l,t,r,b in boxes]
                if not changes[stage] and any(v>0 for c in row["copies"] for v in (
                        c["layers"].values() if stage=="layers" else [s["opacity"] for s in c["decals"].values()])):
                    print(f"Inspect {key}: {stage} has no visible effect on this camera")
            previous = frame
        report["assets"][key] = dict(changed_pixels=changes,front_regions=regions,copies=len(row["copies"]),
                                      active_decals=sum(d["opacity"]>0 for c in row["copies"]
                                                        for d in c["decals"].values()))
    return report


def include_master_defaults(job,project,folder,packages):
    # The original mesh still references the P0/P2 master's default samples.
    block = "concrete_block_01"
    source = ROOT/"runtime/p1"/block/"state.json"
    job.source(source)
    receipt = load(source)["ue"]["packages"]
    for tag in ("BC","N","ORM"):
        rel = f"Environment/Props/ConcreteBlock_01/T_ConcreteBlock_01_{tag}.uasset"
        src = project.parent/"Content"/rel
        if job.source(src)!=receipt[tag]:
            raise RuntimeError("Changed master texture "+rel)
        replace_file(src,folder/"Content"/rel)
        packages[rel] = receipt[tag]


def variants(ids,library=False,name=None,seed=None,count=3,check=False,export=False):
    if library and ids:
        raise ValueError("Choose asset IDs or --library")
    keys = list(LIBRARY if library else ids)
    if not keys or len({contract.identifier(k).casefold() for k in keys})!=len(keys):
        raise ValueError("Expected unique asset IDs or --library")
    if type(count)!=int or not 1<=count<=50:
        raise ValueError("--count must be 1..50")
    job = Job(ROOT,ROOT/"assets"/keys[0],"variants",verify=True)
    defaults_path = ROOT/"materials/weathering.json"
    job.source(defaults_path)
    defaults = load(defaults_path)
    if seed is None:
        seed = defaults["seed"]
    if type(seed)!=int or not 0<=seed<2**32:
        raise ValueError("Expected uint32 seed")
    plan = dict(seed=seed,channels=recipes.CHANNELS,groups=[],views={},steps=[],defaults=defaults)
    manifests = {}
    for i,key in enumerate(keys):
        asset = ROOT/"assets"/key
        job.source(asset/"manifest.json")
        m = manifests[key] = contract.manifest(asset)
        recipe = recipes.read(job,m,name)
        if "fab_layers" in m["surface"] and not {"BC","N","ORM"}<=recipe["data"].get("base",{}).keys():
            raise ValueError("Fab block requires explicit clean BC, N and ORM in recipe.base")
        row = group(m,recipe,defaults,seed,count,i)
        plan["views"][key] = row["view"]
        plan["groups"].append(row)
        for stage in STAGES:
            plan["steps"].append(dict(mode=stage,view=key,key=key+"_"+stage))
        print(key,recipe["path"],len(recipe["files"]),"PNG",len(row["copies"]),"copies")
        for slot,scan in recipe["scans"].items():
            print("  Fab",slot,scan["title"],scan["area_cm"],"cm",",".join(scan["maps"]))
    if check:
        job.check_sources()
        return None
    if export:
        for key in keys:
            job.source(ROOT/"runtime/p1"/key/"state.json")
            build(ROOT/"assets"/key,target="export",verify=True)
    with job.session():
        out = job.logs/job.run_id
        out.mkdir()
        plan["code"] = {p:job.source(ROOT/p) for p in (
            "pipeline/recipes.py","pipeline/fab_variants.py","pipeline/fab_library.py","pipeline/variant_maps.py","pipeline/variants.py","pipeline/weathering.py",
            "unreal/weathering.py","unreal/weather_material.py","unreal/weathering.hlsl","unreal/variants.hlsl",
            "pipeline/variant_review.html")}
        if not export:
            cfg = contract.settings()
            project = contract.project_file(cfg)
            template = project.parent/"Config/DefaultEngine.example.ini"
            folder = job.cache/"sandbox"/job.run_id/"validation"
            target = folder/project.name
            for src,dst in ((project,target),(template,folder/"Config/DefaultEngine.ini")):
                job.source(src)
                replace_file(src,dst)
            inputs = gallery.collect(job,folder,project,keys,verify_exports=True)
            plan["packages"] = inputs["packages"]
            if "concrete_block_01" not in keys:
                include_master_defaults(job,project,folder,plan["packages"])
            for row,item in zip(plan["groups"],inputs["items"],strict=True):
                row.update(item)
        with job.event("variant_maps",dict(seed=seed)) as event:
            for row in plan["groups"]:
                m = manifests[row["id"]]
                row["maps"],row["map_key"] = variant_maps.compile_maps(job,m,row["recipe"],out)
            write_json(out/"inputs.json",plan)
            event.update(status="verified",assets=keys)
        if not export:
            with job.event("variants",dict(plan=job.source(out/"inputs.json"))) as event:
                result = gallery.editor(job,cfg,target,"variants",ROOT/"unreal/weathering.py")
                log = (job.logs/(job.run_id+"-gallery-variants.log")).read_text("utf-8",errors="replace")
                report = metrics(plan,result,out,folder,log)
                write_json(out/"metrics.json",report)
                review(plan,out)
                (folder/"Config/DefaultEngine.ini").write_text(template.read_text("utf-8").replace(
                    "EditorStartupMap=/Engine/Maps/Entry","EditorStartupMap=/Game/BAF_P4/L_Variants"),"utf-8")
                event.update(status="verified",metrics=report)
        print(out.relative_to(ROOT))
    return job.log

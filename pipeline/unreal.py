"""Transactional imports into a private copy of AssetValidation, followed by a fresh read."""
import os
from pathlib import Path

from PIL import Image

from pipeline import contract
from pipeline.comfy import load
from pipeline.jobs import actual, write_json, replace_file

VIEWS = ("ue_close","ue_eye","ue_scale","ue_collision")
PREVIEWS = tuple("previews/"+s+".png" for s in VIEWS)+("previews/ue_views.json",)


def packages(m):
    dest = Path(m["ue"]["destination"].removeprefix("/Game/"))
    stem = m["stem"]
    suffix = "" if m["id"]=="concrete_block_01" else "_"+stem
    return {"MASTER":Path(m["ue"]["master"].removeprefix("/Game/")+".uasset"),
            "MAP":Path("Maps/L_AssetValidation"+suffix+".umap"),
            "SM":dest/f"SM_{stem}.uasset", "MI":dest/f"MI_{stem}.uasset",
            **{tag:dest/f"T_{stem}_{tag}.uasset" for tag in ("BC","N","ORM")}}


def inventory(content, paths):
    expected = set(paths.values())
    directory = content/paths["SM"].parent
    for p in directory.glob("*"):
        if p.suffix.lower() in (".uasset",".umap") and p.relative_to(content) not in expected:
            raise RuntimeError(f"Unexpected package: {p}")
    return {k:actual(content/p) for k,p in paths.items()}


def plan(before, previous, inputs, paths):
    """Treat every out-of-band change as a conflict, including an edited map."""
    if previous:
        for k,value in before.items():
            if value!=previous["packages"].get(k):
                raise RuntimeError(f"Changed or missing UE package: /Game/{paths[k].as_posix()}")
    existing = any(v for k,v in before.items() if k!="MASTER")
    if existing and not all(before.values()):
        raise RuntimeError("Partial import, inspect "+", ".join("/Game/"+str(paths[k]) for k,v in before.items() if v))
    old = previous.get("inputs",{})
    changed = [tag for tag in ("SM","BC","N","ORM")
               if inputs[tag]!=old.get(tag) or inputs.get("import_rules",{}).get(tag,1)!=old.get("import_rules",{}).get(tag,1)]
    if not existing or inputs["MI"]!=old.get("MI",1.0) or inputs.get("finish")!=old.get("finish"):
        changed.append("MI")
    if not before["MASTER"]:
        changed.append("MASTER")
    if not existing:
        changed.append("MAP")
    return existing,changed


def invoke(job,cfg,project,phase):
    capture = phase=="capture"
    script = job.root/"unreal"/("capture.py" if capture else "import_asset.py")
    env = dict(os.environ, BAF_MODE="real", BAF_ASSET_ID=job.asset.name,
               BAF_VERIFY="1" if phase=="verify" else "0")
    cmd = [cfg["unreal"],project,"-unattended","-nop4","-nosplash","-nosound","-NoLiveCoding",
           "-NoAnalytics","-DisableAllScreenMessages","-RenderOffscreen","-NoAutoLoadPackages",
           "-NoAssetRegistryCache","-stdout","-FullStdOutLogOutput",
           "-ExecCmds=Interchange.FeatureFlags.Import.FBX 0","-ExecutePythonScript="+str(script)]
    job.run("ue-"+phase,cmd,cfg["timeout_s"],env)
    report = job.logs/job.run_id/("previews/ue_views.json" if capture else f"ue_{phase}.json")
    result = load(report)
    if capture:
        if result.get("error") or [v["name"] for v in result["views"]]!=list(VIEWS):
            raise RuntimeError(f"Capture failed: {report}")
        for view in VIEWS:
            with Image.open(report.with_name(view+".png")) as im:
                if im.size!=(1440,900) or im.format!="PNG":
                    raise RuntimeError(f"Invalid frame: {view}")
                im.verify()
    elif not result.get("ok") or not result["checks"] or not all(c["passed"] for c in result["checks"].values()):
        raise RuntimeError(f"Unreal checks failed: {report}")
    return result


def sandbox(job, project, template, paths, before):
    folder = job.cache/"sandbox"/job.run_id/"validation"
    folder.mkdir(parents=True)
    replace_file(project,folder/project.name)
    replace_file(template,folder/"Config/DefaultEngine.ini")
    for tag,rel in paths.items():
        if before[tag]:
            replace_file(project.parent/"Content"/rel,folder/"Content"/rel)
    # The shared P0 master holds default samples from the first asset.
    if job.asset.name!="concrete_block_01":
        defaults = Path("Environment/Props/ConcreteBlock_01")
        for p in (project.parent/"Content"/defaults).glob("T_ConcreteBlock_01_*.uasset"):
            replace_file(p,folder/"Content"/defaults/p.name)
    return folder/project.name


def update(job,cfg,m,outputs):
    project = contract.project_file(cfg)
    template = project.parent/"Config/DefaultEngine.example.ini"
    exe = cfg["unreal"]
    if not exe.is_file():
        raise FileNotFoundError(exe)
    version = exe.parents[2]/"Build/Build.version"
    paths = packages(m)
    content = project.parent/"Content"
    previous = job.old.get("ue",{})
    # Bump individual rules if their import semantics change.
    inputs = dict(outputs,import_rules={"SM":1,"BC":1,"N":1,"ORM":1},MI=m["surface"]["roughness_multiplier"],destination=m["ue"]["destination"],
                  engine=job.source(version),project=job.source(project),config=job.source(template),
                  scripts={s:job.source(job.root/"unreal"/s) for s in ("af_job.py","import_asset.py","capture.py")})
    if (job.asset/"manifest.json").is_file():
        inputs["manifest"] = job.source(job.asset/"manifest.json")
    if "profile" in m["mesh"]:
        inputs["finish"] = {field:m["surface"][field] for field in ("tint","wetness")}
    with job.event("ue",inputs) as e:
        before = inventory(content,paths)
        existing,changed = plan(before,previous,inputs,paths)
        current_views = {p:actual(job.asset/p) for p in PREVIEWS}
        ready = (existing and previous.get("inputs")==inputs and previous["previews"]==current_views
                 and all(current_views.values()))
        e.update(requested=changed,paths={k:"/Game/"+p.with_suffix("").as_posix() for k,p in paths.items()},
                 packages_before=before)
        if ready and not job.verify:
            e.update(status="skip",reason="verified packages and previews",files=before,previews=current_views)
            return
        if not ready and job.verify:
            raise ValueError("Unverified or stale UE packages/previews. Run build --all first")
        if job.verify:
            target = project
        else:
            target = sandbox(job,project,template,paths,before)
        reports = job.logs/job.run_id
        reports.mkdir()
        write_json(job.cache/"ue.json",dict(run=job.run_id,live=job.verify,existing=existing,
                    replace=[paths[k].stem for k in changed],
                    previous_multiplier=previous.get("inputs",{}).get("MI",1.0)))
        if changed:
            result = invoke(job,cfg,target,"import")
            saved = [p.split(".")[0] for p in result["assets"]]
            expected = [e["paths"][k] for k in changed if k!="MAP"]
            if sorted(saved)!=sorted(expected):
                raise RuntimeError(f"Unexpected Unreal write set: {saved}, expected {expected}")
            e["saved"]=saved
        result = invoke(job,cfg,target,"verify")
        e.update(engine=result["engine"],checks=len(result["checks"]),
                 multiplier=result["checks"]["MI_RoughnessMultiplier"]["observed"])
        if not job.verify:
            invoke(job,cfg,target,"capture")
        after = inventory(target.parent/"Content",paths)
        if inventory(content,paths)!=before:
            raise RuntimeError("Validation project changed during the build")
        for tag,rel in paths.items():
            if not after[tag] or (tag not in changed and before[tag]!=after[tag]):
                raise RuntimeError(f"Invalid write to {rel}")
            if not job.verify:
                job.changes[content/rel] = (target.parent/"Content"/rel,before[tag],after[tag])
        if not job.verify:
            for rel,h in current_views.items():
                job.changes[job.asset/rel] = (reports/rel,h,actual(reports/rel))
            current_views = {p:actual(reports/p) for p in PREVIEWS}
            job.entries["ue"] = dict(inputs=inputs,packages=after,previews=current_views,run=job.run_id)
        e.update(status="verified" if job.verify else "built",reason="fresh editor read",
                 files=after,previews=current_views)

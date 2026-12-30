"""Destructive test inputs are created in a new local copy. No changes to the source project."""
import argparse
from pathlib import Path
import subprocess
import sys
import uuid

from PIL import Image, ImageOps, ImageChops

from pipeline import contract
from pipeline.comfy import load
from pipeline.jobs import actual, replace_file, write_json
from pipeline.unreal import packages, PREVIEWS

ROOT = contract.ROOT
ID = "concrete_block_01"
ASSET = Path("assets")/ID
STATE = Path("runtime/p1")/ID/"state.json"

# Expected external work per independent trial against one unchanged reference.
CASES = {
    "repeat": ([], []),
    "multiplier": ([], ["MI"]),
    "roughness": (["roughness"], ["ORM"]),
    "decals": ([], ["BC","N","ORM"]),
    "collision": (["fbx"], ["SM"]),
    "resolution": (["transfer","color","roughness"], ["BC","N","ORM"]),
    "budget": (["low","fbx","transfer","color","roughness"], ["SM","BC","N","ORM"]),
    "resume": ([], []),
    "foreign": ([], []),
    "no_engine": ([], []),
    "seed": ([], []),
}


def clone(folder, state, m):
    folder.mkdir(parents=True)
    for sub in ("blender","unreal","pipeline","workflows"):
        for path in (ROOT/sub).iterdir():
            if path.suffix in (".py",".json"):
                replace_file(path,folder/sub/path.name)
    files = [STATE,"config.local.toml","validation/AssetValidation.uproject",
             "validation/Config/DefaultEngine.example.ini"]
    files.extend(Path("validation/Content")/p for p in packages(m).values())
    for name in ("BaseColor","Roughness"):
        files.append(Path("materials")/m["surface"]["material"]/f"maps/{name}.png")
    pinned = load(ROOT/ASSET/"generated/selected.json")
    local = ["manifest.json",m["source"]["file"],"generated/selected.json","generated/"+pinned["glb"],*PREVIEWS]
    for stage in state.values():
        if isinstance(stage,dict):
            local.extend(stage.get("files",{}))
    files.extend(ASSET/p for p in local)
    for path in files:
        replace_file(ROOT/path,folder/path)
    replace_file(folder/"validation/Config/DefaultEngine.example.ini",folder/"validation/Config/DefaultEngine.ini")


def run(folder, args, success=True):
    command = [sys.executable,"-m","pipeline.cli",*args]
    result = subprocess.run(command,cwd=folder,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                            encoding="utf-8",errors="replace",timeout=1200)
    print(result.stdout,flush=True)
    assert (result.returncode==0)==success, result.stdout
    report = max((folder/ASSET/"reports/p1").glob("*.json"),key=lambda p:p.stat().st_mtime_ns)
    return load(report)


def experiment(case):
    folder = ROOT/"runtime"/("t_"+uuid.uuid4().hex[:8])
    print("Isolated trial:",folder,case,flush=True)
    state = load(ROOT/STATE)
    m = load(ROOT/ASSET/"manifest.json")
    assert state["ue"]["inputs"]["MI"]==1 and m["mesh"]["collision"]=="convex"
    clone(folder,state,m)
    asset = folder/ASSET
    output = asset/"export"
    originals = {p.name:actual(p) for p in output.iterdir()}
    paths = packages(m)
    content = folder/"validation/Content"
    before = {k:actual(content/p) for k,p in paths.items()}
    assert before==state["ue"]["packages"]
    build = ["build",ID,"--all","--resume"]
    if case=="seed":
        # Run one real single-image inference using the project's existing Portable installation.
        config = folder/"config.local.toml"
        portable = contract.settings()["portable"].as_posix()
        config.write_text("\n".join(f"portable = '{portable}'" if line.startswith("portable =") else line
                           for line in config.read_text("utf-8").splitlines()),"utf-8")
        selected = asset/"generated/selected.json"
        previous = actual(selected)
        m["shape"]["seed"]+=1
        write_json(asset/"manifest.json",m)
        command = ["build",ID,"--until","mesh","--resume"]
        first = run(folder,command,False)
        assert "Review GLB" in first["error"] and first["stages"][0]["prompt_id"]
        assert first["processes"]==[dict(name="comfy",submission=True)]
        second = run(folder,command,False)
        assert not second["processes"]
        assert first["stages"][0]["candidates"]==second["stages"][0]["candidates"]
        assert previous==actual(selected) and state==load(folder/STATE)
        write_json(folder/"evidence.json",dict(case=case,run=first["run"],replay=second["run"],
                   seconds=first["seconds"],candidate=first["stages"][0]["candidates"],selected=previous))
        print("PASS",case,folder/"evidence.json")
        return
    if case=="no_engine":
        config = folder/"config.local.toml"
        config.write_text("\n".join("unreal = 'missing.exe'" if line.startswith("unreal =") else line
                           for line in config.read_text("utf-8").splitlines()),"utf-8")
        (output/paths["BC"].with_suffix(".png").name).write_bytes(b"damaged fixture")
        build = ["build",ID,"--until","export"]
    elif case=="multiplier":
        m["surface"]["roughness_multiplier"]=.8
    elif case=="decals":
        assert any(d["opacity"] for d in m["surface"]["detail"]["decals"])
        m["surface"]["detail"]["decals"]=[]
    elif case=="collision":
        m["mesh"]["collision"]="box"
    elif case=="resolution":
        m["surface"]["resolution"]=1024
    elif case=="budget":
        m["mesh"]["target_triangles"]=12000
    elif case=="roughness":
        test = folder/"materials"/m["surface"]["material"]/"maps/Roughness.png"
        with Image.open(test) as img:
            different = ImageOps.invert(img.convert("L"))
        different.save(test)
    elif case=="foreign":
        suspect = content/paths["MI"]
        replace_file(content/paths["BC"],suspect)
        manual = actual(suspect)
        log = run(folder,build,False)
        assert not log["processes"] and not log["published"] and paths["MI"].name in log["error"]
        assert actual(suspect)==manual and state==load(folder/STATE)
        print("Protected",suspect)
        return
    elif case=="resume":
        broken = output/paths["N"].with_suffix(".png").name
        broken.write_bytes(b"broken fixture")
        fail = run(folder,["validate",ID],False)
        assert "pack_N" in fail["error"]
        # Fail beyond export. The live working copy must remain untouched until resume.
        config = folder/"config.local.toml"
        replace_file(config,folder/"valid.toml")
        config.write_text("\n".join("unreal = 'missing.exe'" if line.startswith("unreal =") else line
                           for line in config.read_text("utf-8").splitlines()),"utf-8")
        fail = run(folder,build,False)
        assert not fail["published"] and broken.read_bytes()==b"broken fixture" and state==load(folder/STATE)
        replace_file(folder/"valid.toml",config)
    write_json(asset/"manifest.json",m)
    log = run(folder,build)
    stages = {e["name"]:e for e in log["stages"]}
    processes = [p["name"] for p in log["processes"]]
    bl,ue = CASES[case]
    expected = ["blender-"+b for b in bl]+(["ue-import","ue-verify","ue-capture"] if ue else [])
    assert processes==expected, processes
    if case=="no_engine":
        assert "ue" not in stages and stages["pack_BC"]["status"]=="built"
    else:
        assert stages["ue"]["requested"]==ue,stages["ue"]
    after = {k:actual(content/p) for k,p in paths.items()}
    assert set(k for k in before if before[k]!=after[k])==set(ue)
    exports = {p.name:actual(p) for p in output.iterdir()}
    assert originals.keys()==exports.keys()
    if case=="roughness":
        name = paths["ORM"].with_suffix(".png").name
        with Image.open(ROOT/ASSET/"export"/name) as old, Image.open(output/name) as new:
            diff = ImageChops.difference(old,new).getextrema()
        assert diff[0]==diff[2]==(0,0) and diff[1][1]>0, diff
    if case=="decals":
        assert stages["surface"]["status"]=="built"
        assert not load(asset/"reports/detail.json")["decals"]
        with Image.open(asset/"textures/baked/Decals.png") as coverage:
            assert coverage.getbbox() is None
        for layer in ("AO","Metallic"):
            rel = f"textures/baked/{layer}.png"
            assert actual(ROOT/ASSET/rel)==actual(asset/rel)
    expected_files = {paths[k].with_suffix(".fbx" if k=="SM" else ".png").name for k in ue if k!="MI"}
    assert {k for k in originals if originals[k]!=exports[k]}==expected_files
    if case=="resume":
        assert stages["pack_N"]["status"]=="resume"
    if ue:
        checks = load(asset/"reports/p1"/log["run"]/"ue_verify.json")["checks"]
        assert checks["one_block"]["observed"]==["AF_Block"]
        assert abs(checks["MI_RoughnessMultiplier"]["observed"]-m["surface"]["roughness_multiplier"])<1e-5
        assert all(t["passed"] for t in checks.values())
        new_views = {p:actual(asset/p) for p in PREVIEWS}
        assert new_views=={p:actual(asset/"reports/p1"/log["run"]/p) for p in PREVIEWS}
        if case=="multiplier":
            assert new_views["previews/ue_close.png"]!=state["ue"]["previews"]["previews/ue_close.png"]
        assert not run(folder,build)["published"]
    else:
        checks = {}
    evidence = dict(case=case,run=log["run"],seconds=log["seconds"],processes=processes,
                    packages_before=before,packages_after=after,export_before=originals,export_after=exports,
                    stages={k:v["status"] for k,v in stages.items()},checks=checks)
    write_json(folder/"evidence.json",evidence)
    print("PASS",case,folder/"evidence.json")


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case",choices=CASES)
    experiment(parser.parse_args().case)

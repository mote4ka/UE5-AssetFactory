"""Launch isolated editor jobs with explicit file logs and timeouts (P0 only)."""
import argparse
import json
from pathlib import Path
import os
import subprocess
import sys
import shutil
import tomllib

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config.local.toml"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("engine", choices=["blender", "unreal", "capture", "play"])
    parser.add_argument("mode", choices=["test", "real", "calibrate"])
    parser.add_argument("--verify", action="store_true", help="UE saved asset check only")
    parser.add_argument("--glb", type=Path)
    parser.add_argument("--size", type=int, default=2048)
    parser.add_argument("--samples",type=int,default=32)
    parser.add_argument("--rotate-z",type=float,default=0)
    parser.add_argument("--cage-mm",type=float,default=5)
    parser.add_argument("--synthetic-maps",action="store_true")
    parser.add_argument("--geometry-only",action="store_true")
    args = parser.parse_args()
    cfg = tomllib.loads(CONFIG.read_text("utf-8"))["local"]
    out = {"calibrate":ROOT/"runtime/calibration", "test":ROOT/"runtime/test_block",
           "real":ROOT/"assets/concrete_block_01"}[args.mode]
    if args.size!=2048 and args.mode=="test":
        out = ROOT/"runtime"/f"draft_{args.size}"
    if args.mode=="real" and (args.size!=2048 or args.synthetic_maps):
        parser.error("Use test mode for drafts or synthetic maps")
    if args.mode=="real" and args.engine=="blender" and not args.glb:
        parser.error("--glb required for real builds")
    if args.glb and args.mode!="real":
        parser.error("Use real mode with --glb")
    reports = out/"reports"
    reports.mkdir(exist_ok=True,parents=True)
    env = dict(os.environ, BAF_MODE=args.mode, BAF_VERIFY="1" if args.verify else "0")
    if args.engine=="blender":
        cmd = [cfg["blender"],"--background","--factory-startup","--python-exit-code","1","--python",
               str(ROOT/"blender/build.py"),"--","--out",str(out),"--size",str(args.size),
               "--samples",str(args.samples),"--rotate-z",str(args.rotate_z),"--cage-mm",str(args.cage_mm)]
        if args.glb:
            cmd += ["--glb",str(args.glb.resolve())]
        if args.mode=="test":
            cmd.append("--test-block")
        if args.mode=="calibrate":
            cmd.append("--calibrate")
        if args.synthetic_maps:
            cmd.append("--synthetic-maps")
        if args.geometry_only:
            cmd.append("--geometry-only")
        report = reports/"blender.json"
    else:
        if args.size!=2048:
            parser.error("Only import the final 2K set")
        project = (ROOT/cfg["project"]).resolve()
        if project != (ROOT/"validation/AssetValidation.uproject").resolve():
            raise ValueError(f"Unexpected project {project}")
        config = project.parent/"Config/DefaultEngine.ini"
        if not config.exists():
            shutil.copyfile(config.with_name("DefaultEngine.example.ini"),config)
        name = "ue_verify" if args.verify else "ue_import"
        report = reports/(name+".json")
        script = ROOT / "unreal/import_asset.py"
        if args.engine=="play":
            if args.mode!="real":
                parser.error("Use the real validation map for the play test")
            report = reports/"ue_play.json"
            script = ROOT / "unreal/play.py"
        if args.engine=="capture":
            if args.mode!="real":
                parser.error("Capture the real validation map only")
            report = out/"previews/ue_views.json"
            report.parent.mkdir(exist_ok=True,parents=True)
            script = ROOT / "unreal/capture.py"
        cmd = [cfg["unreal"], str(project), "-unattended", "-nop4", "-nosplash", "-nosound",
               "-NoLiveCoding","-NoAnalytics","-DisableAllScreenMessages","-RenderOffscreen",
               "-NoAutoLoadPackages", "-NoAssetRegistryCache", "-stdout", "-FullStdOutLogOutput",
               "-ExecCmds=Interchange.FeatureFlags.Import.FBX 0", "-ExecutePythonScript="+str(script)]
    old = report.stat().st_mtime_ns if report.exists() else None
    log = report.with_suffix(".log")
    print("Log:",log,flush=True)
    with log.open("wb") as stream:
        done = subprocess.run(cmd,env=env,cwd=ROOT,stdout=stream,stderr=subprocess.STDOUT,
                              timeout=200 if args.engine in ("capture","play") else cfg["timeout_s"])
    if done.returncode or not report.exists() or report.stat().st_mtime_ns==old:
        print(log.read_text("utf-8",errors="replace")[-2800:])
        sys.exit(f"Job failed or report missing: {log}, exit={done.returncode}")
    result = json.loads(report.read_text("utf-8"))
    print(json.dumps(result,indent=2))
    if args.engine=="capture" and (result.get("error") or not result.get("views")):
        sys.exit(1)
    if args.engine in ("unreal","play") and not result["ok"]:
        sys.exit(1)


if __name__=="__main__":
    main()

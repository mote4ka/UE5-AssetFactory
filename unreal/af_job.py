"""Identify the dedicated project and output directories of an editor invocation."""
import json
import os
from pathlib import Path
import re

import unreal as ue

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT/"validation"
ASSET = ROOT/"assets/concrete_block_01"
MODE = os.environ.get("BAF_MODE", "calibrate")
VERIFY = os.environ.get("BAF_VERIFY")=="1"
JOB = None
if MODE not in ("calibrate", "test", "real"):
    raise ValueError(f"Unknown BAF_MODE {MODE}")
BASE = {"calibrate":ROOT/"runtime/calibration", "test":ROOT/"runtime/test_block", "real":ASSET}[MODE]
REPORTS = BASE/"reports"
PREVIEWS = ASSET/"previews"
MAP = "/Game/Maps/L_AssetValidation"
asset_id = os.environ.get("BAF_ASSET_ID")
if asset_id:
    if MODE!="real" or not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]{0,62}",asset_id):
        raise ValueError("Invalid asset job")
    ASSET = ROOT/"assets"/asset_id
    cache = ROOT/"runtime/p1"/asset_id
    JOB = json.loads((cache/"ue.json").read_text("utf-8"))
    run = JOB["run"]
    if not re.fullmatch(r"\d{8}T\d{6}Z-[a-f0-9]{8}",run):
        raise ValueError("Invalid run id")
    if JOB["live"]:
        if not VERIFY:
            raise RuntimeError("The live project is for verification only")
        BASE = ASSET
    else:
        PROJECT = cache/"sandbox"/run/"validation"
        BASE = cache/"draft"
    REPORTS = ASSET/"reports/p1"/run
    PREVIEWS = REPORTS/"previews"
if Path(ue.Paths.convert_relative_path_to_full(ue.Paths.project_dir())).resolve()!=PROJECT.resolve():
    raise RuntimeError(f"Expected AssetValidation in {PROJECT}")
M = json.loads((ASSET/"manifest.json").read_text("utf-8"))
NAME = M["stem"]
DEST = M["ue"]["destination"] if MODE=="real" else "/Game/AssetFactoryTests/"+MODE
MASTER = M["ue"]["master"] if MODE=="real" else "/Game/AssetFactoryTests/Materials/M_AF_Test"
if MODE!="real" and not JOB:
    MAP = DEST+"/L_"+MODE
elif asset_id and asset_id!="concrete_block_01":
    MAP += "_"+NAME

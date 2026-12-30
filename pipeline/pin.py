"""Approve a candidate explicitly. A replaced selection is retained in history."""
import argparse
from pathlib import Path
import uuid

from pipeline.comfy import ASSET, load
from pipeline.contract import ROOT, inputs, manifest, valid_glb
from pipeline.jobs import exclusive, write_json


def pin(path, reason, asset=ASSET, replace=False):
    path = path.resolve()
    folder = asset/"generated"
    if path.parent != folder.resolve() or path.suffix.lower()!=".glb" or not reason.strip():
        raise ValueError(f"Expected a generated candidate under {folder} and a reason")
    with exclusive(ROOT/"runtime/p1"):
        meta = load(folder/(path.stem.split("_")[-1]+".json"))
        if path!=valid_glb(folder,meta).resolve():
            raise ValueError("GLB does not match generation metadata")
        expected = inputs(ROOT,asset,manifest(asset))
        if not expected.items()<=meta.items():
            raise ValueError("Candidate belongs to different inputs")
        selection = {key:meta[key] for key in (*expected,"glb","glb_sha256","triangles","prompt_id")}
        selection.update(reason=reason,rotate_z=0,cage_mm=12)
        dest = folder/"selected.json"
        if dest.exists():
            if not replace:
                raise FileExistsError("Use --replace to archive the previous approved selection")
            write_json(folder/"history"/(uuid.uuid4().hex+".json"),load(dest))
        write_json(dest,selection)
        print("Pinned",path.name)


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("glb",type=Path)
    parser.add_argument("--reason",required=True)
    parser.add_argument("--replace",action="store_true")
    args = parser.parse_args()
    pin(args.glb,args.reason,replace=args.replace)

"""Validate each Blender output independently, then pack the requested UE channels."""
import argparse
import json
from hashlib import sha256
from pathlib import Path

import numpy as np
from PIL import Image

from pipeline.pack import pack_pbr


def channel(source, name, size):
    with Image.open(source/f"{name}.png") as im:
        if im.format != "PNG" or im.size != (size,size) or im.mode not in ("RGBA","RGB","L"):
            raise ValueError(f"{name}: {im.size} {im.mode}")
        rgb = im.convert("RGB")
        if name in ("AO","Roughness","Coverage"):
            if np.ptp(np.asarray(rgb),axis=2).max() > 2:
                raise ValueError(f"Expected grayscale channel {name}")
            return rgb.getchannel("R")
        return rgb


def normalize(asset, size, name):
    dest = asset/"textures/baked"
    dest.mkdir(exist_ok=True,parents=True)
    im = channel(asset/"textures/raw",name,size)
    if name == "BaseColor" and (np.asarray(im).max(axis=2)>0).mean() < .6:
        raise ValueError("Insufficient BaseColor coverage")
    if name == "Roughness" and im.getextrema()[1]==0:
        raise ValueError("Empty roughness")
    im.save(dest/(name+".png"))


def geometry_maps(asset, size, test=False):
    source = asset/"textures/raw"
    dest = asset/"textures/baked"
    dest.mkdir(exist_ok=True,parents=True)
    data = {n:channel(source,n,size) for n in ("AO","NormalGL")}
    data["Metallic"] = Image.new("L", (size,size), 0)
    # Derive the mask from the transfer probe, independent of the color scan.
    if test:
        coverage = np.asarray(channel(source,"BaseColor",size)).max(axis=2)>0
    else:
        coverage = np.asarray(channel(source,"Coverage",size))>0
    if coverage.mean() < .6 or np.asarray(data["AO"])[coverage].mean()<10:
        raise ValueError("Empty AO or transfer mask")
    normal = np.asarray(data["NormalGL"])
    stats = {"painted_fraction": float(coverage.mean()),
             "low_normal_z_fraction":float((normal[:,:,2][coverage]<128).mean())}
    # Occluded joins underneath the lifting eyes can see the opposite surface.
    # UE BC5 reconstructs positive Z, so use the LOW tangent normal at these joins.
    reverse = (normal[:,:,2] < 128) & coverage
    stats["neutralized_opposite_normals"] = int(reverse.sum())
    if stats["low_normal_z_fraction"] > .001:
        raise ValueError(f"Too many opposite projections, inspect the cage: {stats}")
    if reverse.any():
        corrected = normal.copy()
        corrected[reverse] = (128,128,255)
        data["NormalGL"] = Image.fromarray(corrected)
    if not test:
        # LOW islands are rectangular. Exclude one raster boundary pixel.
        mask = np.zeros((size,size),dtype=bool)
        border, atlas = .026,2.387
        for ox,oy,w,h in [(0,0,1.8,.65),(0,.695,1.8,.65),
                          (0,1.39,1.8,.45),(0,1.885,1.8,.45),
                          (1.845,0,.45,.65),(1.845,.695,.45,.65)]:
            x0,y0 = np.ceil((np.array([ox,oy])+border)*size/atlas).astype(int)+1
            x1,y1 = np.floor((np.array([ox+w,oy+h])+border)*size/atlas).astype(int)-1
            mask[size-y1:size-y0,x0:x1] = True
        missing = mask & (np.asarray(channel(source,"Coverage",size)) < 240)
        stats["missed_projection_pixels"] = int(missing.sum())
        stats["missed_projection_fraction"] = float(missing.sum()/mask.sum())
        Image.fromarray(missing).save(asset/"reports/missed.png")
        if stats["missed_projection_fraction"] > .0005:
            raise ValueError(f"Inspect reports/missed.png and tune cage: {stats}")

    for name,image in data.items():
        image.save(dest/(name+".png"))
    (asset/"reports/projection.json").write_text(json.dumps(stats,indent=2),"utf-8")


def summary(asset, stem):
    stats = json.loads((asset/"reports/projection.json").read_text("utf-8"))
    src = asset/"textures/baked"
    with Image.open(src/"BaseColor.png") as base:
        coverage = np.asarray(base).max(axis=2)>0
    for name in ("AO","Roughness","Metallic"):
        with Image.open(src/(name+".png")) as im:
            values = np.asarray(im)[coverage]
            stats[name] = {"min":int(values.min()),"max":int(values.max()),"mean":float(values.mean())}
    outputs = [asset/"export"/f"T_{stem}_{tag}.png" for tag in ("BC","N","ORM")]
    stats["sha256"] = {p.name:sha256(p.read_bytes()).hexdigest() for p in outputs}
    (asset/"reports/textures.json").write_text(json.dumps(stats,indent=2),"utf-8")
    return stats


def finish(asset):
    report = json.loads((asset/"reports/blender.json").read_text("utf-8"))
    if "done" not in report["seconds"]:
        raise ValueError("Incomplete bake")
    size = report["resolution"]
    for name in ("BaseColor","Roughness"):
        normalize(asset,size,name)
    geometry_maps(asset,size,report["test"])
    pack_pbr(asset/"textures/baked",asset/"export","ConcreteBlock_01",size)
    print(json.dumps(summary(asset,"ConcreteBlock_01"),indent=2))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("asset",type=Path)
    finish(p.parse_args().asset)

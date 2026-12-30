"""Validate and pack a set of linear masks, sRGB color and tangent normal."""
import argparse
import os
from pathlib import Path
import tempfile

from PIL import Image, ImageOps


def pack_pbr(src: Path, dst: Path, stem: str, size: int = 2048,
             tags=("BC", "N", "ORM")) -> dict[str, Path]:
    def read(name, mode):
        path = src / (name + ".png")
        with Image.open(path) as im:
            if im.format != "PNG" or im.mode != mode or im.size != (size, size):
                raise ValueError(f"{path}: {im.format}, {im.mode}, {im.size}, expected {mode} {size}² PNG")
            return im.copy()

    if not stem or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_" for c in stem):
        raise ValueError("Invalid UE stem")
    if not tags or set(tags) - {"BC", "N", "ORM"}:
        raise ValueError(f"Unknown texture tags: {tags}")
    maps = {}
    if "BC" in tags:
        maps["BC"] = read("BaseColor", "RGB")
    if "N" in tags:
        r, g, b = read("NormalGL", "RGB").split()
        maps["N"] = Image.merge("RGB", (r, ImageOps.invert(g), b))
    if "ORM" in tags:
        masks = tuple(read(key, "L") for key in ("AO", "Roughness", "Metallic"))
        maps["ORM"] = Image.merge("RGB", masks)
    dst.mkdir(parents=True, exist_ok=True)
    outputs = {tag: dst / f"T_{stem}_{tag}.png" for tag in maps}
    with tempfile.TemporaryDirectory(dir=dst) as work:
        for tag, image in maps.items():
            tmp = Path(work) / outputs[tag].name
            image.save(tmp)
            with Image.open(tmp) as saved:
                if saved.mode != "RGB" or saved.tobytes() != image.tobytes():
                    raise ValueError(f"PNG verification failed: {tag}")
        for out in outputs.values():
            os.replace(Path(work) / out.name, out)
    return outputs


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", type=Path)
    parser.add_argument("--stem", default="ConcreteBlock_01")
    parser.add_argument("--size", type=int, default=2048)
    args = parser.parse_args()
    print(pack_pbr(args.asset / "textures/baked", args.asset / "export", args.stem, args.size))

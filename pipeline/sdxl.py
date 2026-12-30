"""Local reference candidates. Approval is separate and never replaces an existing mask."""
import re
from io import BytesIO
from hashlib import sha256
from PIL import Image, ImageFilter, ImageDraw

from pipeline import contract, comfy
from pipeline.jobs import actual, write_json, signature


def prepare(file, threshold, outline=None, hole=None):
    """For the isolated dark studio subjects only. Keep the white hole in the tire."""
    if not 1<=threshold<=254:
        raise ValueError("Invalid threshold")
    with Image.open(file) as src:
        src = src.convert("RGB")
    if src.size!=(1024,1024):
        raise ValueError("Expected 1024 square")
    mask = src.convert("L").point(lambda x:255 if x<threshold else 0)
    if outline:
        mask = Image.new("L",src.size)
        ImageDraw.Draw(mask).polygon([tuple(p) for p in outline],fill=255)
    if hole:
        ImageDraw.Draw(mask).ellipse(tuple(hole),fill=0)
    mask = mask.filter(ImageFilter.MedianFilter(5))
    bbox = mask.getbbox()
    if not bbox or min(bbox[0],bbox[1],1024-bbox[2],1024-bbox[3])<2:
        raise ValueError("Check crop or adjust --threshold before selecting")
    src.putalpha(mask.filter(ImageFilter.GaussianBlur(.65)))
    obj = src.crop(bbox)
    obj.thumbnail((880,880),Image.Resampling.LANCZOS)
    if max(obj.size)<820:
        ratio = 880/max(obj.size)
        obj = obj.resize(tuple(round(x*ratio) for x in obj.size),Image.Resampling.LANCZOS)
    canvas = Image.new("RGBA",(1024,1024))
    canvas.paste(obj,((1024-obj.width)//2,(1024-obj.height)//2))
    return canvas


def reference(asset, use=None, threshold=215):
    m = contract.manifest(asset)
    settings = m["source"]["sdxl"]
    if (type(settings["seed"])!=int or not 0<=settings["seed"]<2**64 or
            not isinstance(settings["prompt"],str) or not settings["prompt"].strip()):
        raise ValueError("Invalid SDXL reference settings")
    weights = comfy.load(contract.ROOT/"workflows/sdxl.inputs.json")
    key = signature(dict(params=settings,model=weights["checkpoint_sha256"],
                         graph=comfy.digest(contract.ROOT/"workflows/sdxl.api.json")))
    folder = asset/"references"
    pending = None
    for meta in folder.glob("*.json"):
        if not re.fullmatch("[a-f0-9]{32}",meta.stem):
            continue
        data = comfy.load(meta)
        if data.get("key")!=key or data.get("job")!=meta.stem or "error" in data:
            continue
        if data.get("png"):
            name = f'{settings["seed"]}_{meta.stem}.png'
            if data["png"]!=name or actual(folder/name)!=data["png_sha256"]:
                raise RuntimeError(f"Damaged SDXL candidate: {meta}")
            if use:
                if use!=name:
                    continue
                dest = asset/m["source"]["file"]
                image = BytesIO()
                prepare(folder/name,threshold,m["source"].get("outline"),m["source"].get("hole")).save(image,"PNG")
                pixels = image.getvalue()
                digest = sha256(pixels).hexdigest()
                record = dest.with_suffix(".selection.json")
                entry = dict(candidate=name,source_sha256=data["png_sha256"],
                             threshold=threshold,isolated_sha256=digest,key=key)
                if (dest.exists() and actual(dest)!=digest) or (record.exists() and comfy.load(record)!=entry):
                    raise FileExistsError(f"Existing reference protected. Set a new source.file in manifest.json: {dest}")
                if not dest.exists():
                    tmp = dest.with_suffix(".partial")
                    tmp.write_bytes(pixels)
                    tmp.rename(dest)
                write_json(record,entry)
                print(dest)
            else:
                print(folder/name)
            return
        if pending:
            raise RuntimeError("Multiple pending generations")
        pending = data
    if use:
        raise ValueError("Select the exact local filename for these SDXL settings")
    comfy.run(True,asset,pending,reference=dict(seed=settings["seed"],prompt=settings["prompt"],negative=settings.get("negative",""),key=key))

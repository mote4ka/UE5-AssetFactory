"""Prepare the local reference using a reviewed polygon mask from the project."""
from pathlib import Path
import json
import hashlib

from PIL import Image, ImageDraw, ImageOps

from pipeline.resources import download

ROOT = Path(__file__).resolve().parents[1]
ASSET = ROOT/"assets/concrete_block_01"


def isolate(image, polygon, basis_width):
    image = ImageOps.exif_transpose(image).convert("RGB")
    s = image.width/basis_width
    poly = [(round(x*s),round(y*s)) for x,y in polygon]
    if any(x<0 or y<0 or x>=image.width or y>=image.height for x,y in poly):
        raise ValueError("Mask outside original bounds")
    matte = Image.new("L",image.size)
    ImageDraw.Draw(matte).polygon(poly,fill=255)
    rgba = image.convert("RGBA")
    rgba.putalpha(matte)
    crop = rgba.crop(matte.getbbox())
    factor = 880/max(crop.size)
    tile = crop.resize(tuple(round(x*factor) for x in crop.size),Image.Resampling.LANCZOS)
    output = Image.new("RGBA",(1024,1024),(255,255,255,0))
    output.alpha_composite(tile,((1024-tile.width)//2,(1024-tile.height)//2))
    return matte, output


def main():
    source = json.loads((ASSET/"reference.json").read_text("utf-8"))
    folder = ASSET/"references"
    folder.mkdir(exist_ok=True)
    file = folder/"original.jpg"
    download(source["url"],file,source["sha256"])
    with Image.open(file) as image:
        mask, output = isolate(image,source["polygon"],source["basis_width"])
    mask.save(folder/"mask.png")
    output.save(folder/"isolated.png")
    for bg in ("white","black"):
        check = Image.new("RGB",output.size,bg)
        check.paste(output,mask=output.getchannel("A"))
        check.save(folder/f"check_{bg}.png")
    print("isolated.png SHA256", hashlib.sha256((folder/"isolated.png").read_bytes()).hexdigest())


if __name__=="__main__":
    main()

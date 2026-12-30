"""Restore pinned public CC0 scans. Checkpoint installation is a separate explicit opt-in."""
import argparse
import hashlib
from pathlib import Path
import json
import urllib.request

ROOT = Path(__file__).resolve().parents[1]


def download(url, output, expected):
    def checksum(path):
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()
    if output.exists():
        if checksum(output)!=expected:
            raise FileExistsError(f"Different file at {output}")
        print(f"OK {output.name}")
        return
    output.parent.mkdir(parents=True,exist_ok=True)
    part = output.with_name(output.name+".partial")
    request = urllib.request.Request(url,headers={"User-Agent":"AssetFactory/0.1 (local asset setup)"})
    with urllib.request.urlopen(request,timeout=90) as network, part.open("wb") as stream:
        while chunk := network.read(1024*1024):
            stream.write(chunk)
    if checksum(part)!=expected:
        raise ValueError(f"Checksum mismatch: {part}")
    part.rename(output)
    print(f"OK {output.name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--with-hunyuan",action="store_true",help="After accepting the model licence, also install ~4.93 GB")
    parser.add_argument("--sdxl",action="store_true",help="Install only the optional SDXL Base 1.0 checkpoint (6.94 GB)")
    args = parser.parse_args()
    if args.sdxl:
        from pipeline.contract import settings
        meta = json.loads((ROOT/"workflows/sdxl.inputs.json").read_text("utf-8"))
        name = "sd_xl_base_1.0.safetensors"
        url = f"https://huggingface.co/stabilityai/stable-diffusion-xl-base-1.0/resolve/{meta['revision']}/{name}"
        download(url,settings()["portable"]/"ComfyUI/models/checkpoints"/name,meta["checkpoint_sha256"])
        if not args.with_hunyuan:
            return
    for material in [ROOT/"materials/aged_concrete", ROOT/"materials/rough_concrete"]:
        for channel,item in json.loads((material/"source.json").read_text("utf-8"))["maps"].items():
            download(item["url"],material/"maps"/(channel+".png"),item["sha256"])
    if args.with_hunyuan:
        import tomllib
        portable = ROOT/tomllib.loads((ROOT/"config.local.toml").read_text("utf-8"))["local"]["portable"]
        meta = json.loads((ROOT/"workflows/hy3d_20.inputs.json").read_text("utf-8"))
        name = "hunyuan3d-dit-v2_fp16.safetensors"
        url = f"https://huggingface.co/Comfy-Org/hunyuan3D_2.0_repackaged/resolve/{meta['revision']}/split_files/{name}"
        download(url,portable/"ComfyUI/models/checkpoints"/name,meta["checkpoint_sha256"])


if __name__=="__main__":
    main()

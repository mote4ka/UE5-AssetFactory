"""Run a local Hunyuan 3D 2.0 probe or submit one image, never retry a timed-out job."""
from pathlib import Path
import argparse
import hashlib
import json
import shutil
import struct
import subprocess
import time
import tomllib
import urllib.parse
import urllib.request
import uuid

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
ASSET = ROOT/"assets/concrete_block_01"


def load(path):
    return json.loads(path.read_text("utf-8"))


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def validate_glb(path):
    with path.open("rb") as f:
        magic, version, length, chunk, tag = struct.unpack("<4sIII4s",f.read(20))
        if (magic,version,tag)!=(b"glTF",2,b"JSON") or length!=path.stat().st_size or chunk>length-20:
            raise ValueError(f"Bad GLB header: {path}")
        meta = json.loads(f.read(chunk))
    tris = 0
    for mesh in meta.get("meshes",[]):
        for primitive in mesh.get("primitives",[]):
            if primitive.get("mode",4)!=4:
                continue
            idx = primitive.get("indices",primitive["attributes"]["POSITION"])
            tris += meta["accessors"][idx]["count"]//3
    if not tris:
        raise ValueError("GLB has no triangles")
    return tris


def loopback(url):
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme!="http" or parsed.hostname!="127.0.0.1" or parsed.username or parsed.password or parsed.path not in ("","/") or parsed.query or parsed.fragment:
        raise ValueError("Only local ComfyUI on http://127.0.0.1:<port> is supported")
    return url.rstrip("/")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        raise ValueError("Refusing ComfyUI redirect")


def recover_id(request,job):
    """Match only this client when the POST response was lost."""
    queue = request("/queue")
    entries = [item for name in ("queue_running","queue_pending") for item in queue[name]]
    recent = request("/history?max_items=100")
    entries.extend(record.get("prompt",[]) for record in recent.values())
    matches = {row[1] for row in entries if len(row)>3 and row[3].get("client_id")==job}
    if len(matches)!=1:
        raise RuntimeError(f"Unknown submission status for {job}. Inspect the local queue/history before retrying")
    return matches.pop()


def run(generate, asset=ASSET, pending=None, submitted=None, reference=None):
    from pipeline.jobs import write_json
    cfg = tomllib.loads((ROOT/"config.local.toml").read_text("utf-8"))["local"]
    man = load(asset/"manifest.json")
    portable = (ROOT/cfg["portable"]).resolve()
    flow_file = ROOT/"workflows"/("sdxl.api.json" if reference else man["shape"]["workflow"])
    graph = load(flow_file)
    pins = load(flow_file.with_name("sdxl.inputs.json" if reference else "hy3d_20.inputs.json"))
    url = loopback(cfg["comfy_url"])
    port = urllib.parse.urlsplit(url).port or 80
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    work = ROOT/"runtime"
    work.mkdir(exist_ok=True)
    job = pending["job"] if pending else uuid.uuid4().hex
    source = None if reference else asset/man["source"]["file"]
    templates = portable/"python_embeded/Lib/site-packages/comfyui_workflow_templates_json/templates"
    template = templates/pins.get("template","")
    weight = portable/"ComfyUI/models/checkpoints"/graph["1" if reference else "54"]["inputs"]["ckpt_name"]
    summary = {"graph_sha256":digest(flow_file),"template_sha256":digest(template) if template.is_file() else None,
               "weights_present":weight.is_file(),"checkpoint":weight.name}
    def request(endpoint, payload=None, mime="application/json", timeout=10):
        if isinstance(payload,dict):
            payload = json.dumps(payload).encode()
        req = urllib.request.Request(url+endpoint,data=payload,headers={"Content-Type":mime})
        with opener.open(req,timeout=timeout) as response:
            return json.load(response)
    in_flight = False
    proc = None
    logfile = None
    try:
        try:
            stats = request("/system_stats", timeout=2)
        except urllib.error.URLError:
            logfile = (work/"comfy.log").open("wb")
            proc = subprocess.Popen([str(portable/"python_embeded/python.exe"),"-s","ComfyUI/main.py",
                "--windows-standalone-build","--disable-auto-launch","--listen","127.0.0.1","--port",str(port),
                "--disable-all-custom-nodes","--disable-api-nodes"], cwd=portable,
                stdout=logfile,stderr=subprocess.STDOUT)
            for _ in range(90):
                if proc.poll() is not None:
                    raise RuntimeError("ComfyUI exited. See runtime/comfy.log")
                time.sleep(1)
                try:
                    stats = request("/system_stats",timeout=2)
                    break
                except urllib.error.URLError:
                    continue
            else:
                raise TimeoutError("ComfyUI did not start")
        info = request("/object_info",timeout=30)
        summary["devices"] = stats["devices"]
        summary["comfy_version"] = stats["system"].get("comfyui_version")
        summary["nodes"] = {}
        for node in graph.values():
            kind = node["class_type"]
            schema = info.get(kind,{}).get("input",{})
            required = schema.get("required",{})
            names = set(required)|set(schema.get("optional",{}))
            seen = summary["nodes"].get(kind,{"missing":[],"unknown":[]})
            summary["nodes"][kind] = {
                "missing":sorted(set(seen["missing"]) | (set(required)-set(node["inputs"]))),
                "unknown":sorted(set(seen["unknown"]) | (set(node["inputs"])-names)),"available":kind in info}
        if not reference and template.is_file():
            editable = ROOT/"workflows/hy3d_20.json"
            if not editable.exists():
                shutil.copyfile(template,editable)
        if weight.is_file():
            summary["checkpoint_sha256"] = digest(weight)
        write_json(work/("sdxl_probe.json" if reference else "comfy_probe.json"),summary)
        if __name__=="__main__":
            print(json.dumps(summary,indent=2),flush=True)
        if any(not x["available"] or x["missing"] or x["unknown"] for x in summary["nodes"].values()):
            raise RuntimeError("Graph schema does not match /object_info")
        if not generate:
            return summary
        if not any(d["type"]=="cuda" for d in stats["devices"]):
            raise RuntimeError("CUDA not detected")
        if summary.get("checkpoint_sha256") != pins["checkpoint_sha256"]:
            raise ValueError(f"Install the pinned {weight.name} first")
        if reference:
            generated = asset/"references"
            prefix = "sdxl/baf_"+job
            suffix = "png"
            seed = reference["seed"]
        else:
            with Image.open(source) as image:
                if image.mode!="RGBA" or image.size!=(1024,1024):
                    raise ValueError("Expected 1024² RGBA isolated.png")
            generated = asset/"generated"
            prefix = "3d/baf_"+job
            suffix = "glb"
            seed = man["shape"]["seed"]
        generated.mkdir(exist_ok=True)
        meta = generated/(job+".json")
        output = portable/"ComfyUI/output"/prefix.split("/")[0]
        pattern = f"baf_{job}*.{suffix}"
        if pending:
            summary = pending.copy()
            prompt = summary.get("prompt_id") or recover_id(request,job)
        else:
            if reference:
                graph["2"]["inputs"]["text"] = reference["prompt"]
                if reference.get("negative"):
                    graph["3"]["inputs"]["text"] += ", "+reference["negative"]
                graph["5"]["inputs"]["seed"] = seed
                graph["7"]["inputs"]["filename_prefix"] = prefix
                summary.update(job=job,state="submitting",**reference)
            else:
                boundary = uuid.uuid4().hex
                body = (f'--{boundary}\r\nContent-Disposition: form-data; name="image"; filename="baf_{job}.png"\r\n'
                        'Content-Type: image/png\r\n\r\n').encode()+source.read_bytes()+f'\r\n--{boundary}--\r\n'.encode()
                img = request("/upload/image",body,"multipart/form-data; boundary="+boundary)
                for key,value in (("image","/".join(filter(None,[img.get("subfolder"),img["name"]]))),
                                  ("seed",man["shape"]["seed"]),("prefix",prefix)):
                    node,field = pins[key]
                    graph[node]["inputs"][field] = value
                summary.update(job=job,state="submitting",seed=man["shape"]["seed"],image_sha256=digest(source))
            write_json(meta,summary)
            in_flight = True
            try:
                response = request("/prompt",{"prompt":graph,"client_id":job},timeout=30)
            except urllib.error.HTTPError as error:
                if 400<=error.code<500 and error.code!=408:
                    in_flight = False
                    summary.update(state="rejected",error=error.read().decode("utf-8",errors="replace"))
                    write_json(meta,summary)
                raise
            prompt = response["prompt_id"]
        in_flight = True
        summary.update(prompt_id=prompt,state="submitted")
        write_json(meta,summary)
        if submitted:
            submitted(summary)
        until = time.monotonic()+cfg["timeout_s"]
        while time.monotonic()<until:
            time.sleep(2)
            try:
                result = request("/history/"+prompt,timeout=60).get(prompt)
            except TimeoutError:
                # A GPU decode can block the loopback server. Only repeat the status read.
                continue
            if result is None:
                if pending:
                    queue = request("/queue")
                    queued = any(entry[1]==prompt for kind in ("queue_running","queue_pending") for entry in queue[kind])
                    if not queued:
                        in_flight = False
                        if list(output.glob(pattern)):
                            break
                        raise RuntimeError(f"No record of {prompt} on the server. Check {meta} before submitting again")
                    pending = None
                continue
            in_flight = False
            if result["status"]["status_str"]!="success":
                summary["error"] = result["status"]
                write_json(meta,summary)
                raise RuntimeError(f"Generation error. See {meta}")
            break
        else:
            queue = request("/queue")
            summary["queued"] = any(item[1]==prompt for kind in ("queue_running","queue_pending") for item in queue[kind])
            in_flight = summary["queued"]
            write_json(meta,summary)
            raise TimeoutError(f"Do not resubmit. See {meta}")
        matches = list(output.glob(pattern))
        if len(matches)!=1:
            raise ValueError(f"Expected one {suffix} for job {job}: {matches}")
        if reference:
            with Image.open(matches[0]) as image:
                if image.format!="PNG" or image.size!=(1024,1024):
                    raise ValueError("Invalid SDXL output")
                image.verify()
        else:
            summary["triangles"] = validate_glb(matches[0])
        target = generated/f"{seed}_{job}.{suffix}"
        tmp = target.with_suffix(".partial")
        shutil.copyfile(matches[0],tmp)
        tmp.replace(target)
        summary.update({suffix:target.name,suffix+"_sha256":digest(target)},state="done",queued=False)
        write_json(meta,summary)
        print(target)
        return summary
    except Exception as exc:
        if in_flight:
            raise TimeoutError(f"Unresolved ComfyUI submission {job}. Check the queue before proceeding: {exc}") from exc
        raise
    finally:
        if proc and not in_flight and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=12)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        if logfile:
            logfile.close()


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--generate",action="store_true")
    run(parser.parse_args().generate)

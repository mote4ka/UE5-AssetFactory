"""P4: compare an existing baked prop with deterministic material variations."""
import csv
from pathlib import Path
from statistics import NormalDist

import numpy as np
from PIL import Image, __version__ as pillow

from pipeline import contract, gallery, variations, weather_maps
from pipeline.batch import LIBRARY
from pipeline.comfy import load
from pipeline.jobs import Job, actual, replace_file, signature, write_json

ROOT = contract.ROOT
CONTAINER = "metal_container_01"
RANGES = ("dirt","rust","wetness","fade","abrasion")
CHANNELS = ("ShiftU","ShiftV","TileScale","DirtAmount","RustAmount","Wetness","Fade","Abrasion")
MODES = ("baked","procedural")


def rust_amount(distribution, quantile):
    """Truncated normal, not a clamp. A zero sigma locks the base for art direction."""
    if (set(distribution)!={"base","sigma","min","max"} or
            not all(map(contract.fraction,distribution.values()))):
        raise ValueError("Invalid rust distribution")
    base, sigma = distribution["base"], distribution["sigma"]
    lo, hi = distribution["min"], distribution["max"]
    if not lo<=base<=hi:
        raise ValueError("Expected rust min <= base <= max")
    if sigma==0 or lo==hi:
        return base
    normal = NormalDist(base,sigma)
    left,right = normal.cdf(lo),normal.cdf(hi)
    p = left+(right-left)*quantile
    if p<=0 or p>=1:
        return lo if p<=0 else hi
    return min(hi,max(lo,normal.inv_cdf(p)))


def parameters(seed, settings):
    if type(seed)!=int or not 0<=seed<2**32:
        raise ValueError("Placement seed must be an unsigned 32-bit integer")
    if set(settings)!=set(RANGES):
        raise ValueError("Expected ranges for "+", ".join(RANGES))
    rng = np.random.default_rng(seed)
    values = [*rng.random(2),rng.uniform(.8,1.43)]
    for name in RANGES:
        pair = settings[name]
        if isinstance(pair,dict):
            # Consume exactly one draw, preserving unrelated channels from the uniform run.
            values.append(rust_amount(pair,rng.random()))
            continue
        if (not isinstance(pair,list) or len(pair)!=2 or not all(map(contract.fraction,pair))
                or pair[0]>pair[1]):
            raise ValueError(f"Bad {name} interval")
        values.append(rng.uniform(*pair))
    return np.asarray(values,np.float32).tolist()


def copies(key,seed,settings,positions):
    # Independent streams keep earlier placements stable when new props are appended.
    items = []
    for i,position in enumerate(positions):
        value = (seed + i*2654435761) % 2**32
        items.append(dict(name=f"P4_{key}_{i:02}",seed=value,position=position,
                          values=parameters(value,settings)))
    return items


def schedule():
    views = {"grid":dict(eye=[0,-550,830],target=[0,315,54]),
             "eye":dict(eye=[77,-312,164],target=[77,0,60]),
             "car":dict(eye=[77,-432,114],target=[77,0,60])}
    steps = []
    for i in range(3):
        for mode in (MODES if i!=1 else MODES[::-1]):
            steps.append(dict(mode=mode,key=f"{mode}_{i}",view="grid",profile=True))
    for mode in MODES:
        for view in views:
            steps.append(dict(mode=mode,key=mode+"_"+view,view=view))
    for key in ("shift","restore"):
        steps.append(dict(mode="procedural",key=key,view="eye"))
    return views,steps


def rust_comparison(plan, settings):
    """Pair each bin with its original uniform draw. No extra copies on the saved map."""
    group = plan["groups"][0]
    control = dict(settings,rust=[.08,.99])
    slot = CHANNELS.index("RustAmount")
    plan["rust"] = dict(distribution=settings["rust"],uniform=control["rust"],slot=slot)
    for copy in group["copies"]:
        copy["uniform_rust"] = parameters(copy["seed"],control)[slot]
    for view in ("eye","grid","car"):
        plan["steps"].append(dict(mode="procedural",key="uniform_"+view,view=view,uniform=True))
    # For diagnostic images face the bins towards a single camera in a 10 x 5 wall.
    # Place the front plane at 960 cm (90 degree FOV, 1920 px horizontal resolution).
    z = 2200
    _,depth,height = group["size"]
    plan["views"]["mask"] = dict(eye=[0,-960-depth/2,z],target=[0,0,z])
    for i,copy in enumerate(group["copies"]):
        row,col = divmod(i,10)
        copy["mask_position"] = [864-192*col,0,z+384-192*row-height/2]
    for uniform in (True,False):
        key = "mask_uniform" if uniform else "mask_current"
        plan["steps"].append(dict(mode="procedural",key=key,view="mask",uniform=uniform))


def maps(job, m, reports):
    key = m["id"]
    paths = weather_maps.sources(job,key)
    sources = {path:job.source(ROOT/path) for path in
               ("pipeline/weather_maps.py","pipeline/wear.py","pipeline/texture.py","pipeline/decals.py",
                "pipeline/concrete.py","pipeline/finish.py","blender/geometry.py")}
    fingerprint = signature(dict(manifest=m,geometry={k:job.source(p) for k,p in paths.items()},code=sources,
                                 numpy=np.__version__,pillow=pillow))
    cache = job.root/"runtime/p4/maps"/fingerprint
    receipt = cache/"maps.json"
    if receipt.is_file():
        files = load(receipt)
    else:
        cache.mkdir(parents=True,exist_ok=True)
        files = weather_maps.bake(m,cache,paths)
        write_json(receipt,files)
    for tag in ("BC","N","ORM","Wear"):
        name = f"T_{m['stem']}_{tag}.png"
        src = cache/name
        if files[tag]["file"]!=name or actual(src)!=files[tag]["sha256"]:
            raise RuntimeError(f"Invalid cached map: {src}")
        replace_file(src,reports/name)
        if job.source(reports/name)!=files[tag]["sha256"]:
            raise RuntimeError("Copy mismatch: "+name)
    return files


def group(job, key, index, plan, settings, reports):
    asset = ROOT/"assets"/key
    # Full runs were checked by gallery.collect, CPU-only exports by build(verify=True).
    job.source(asset/"manifest.json")
    job.source(ROOT/"runtime/p1"/key/"state.json")
    m = contract.manifest(asset)
    profile = m["mesh"].get("profile","block")
    if key==CONTAINER:
        positions = [[693-154*col,180*row,0] for row in range(5) for col in range(10)]
    else:
        w,d,h = m["mesh"]["dimensions_cm"]
        center = -2200*index
        positions = [[center+n*(w+16),0,0] for n in (1,0,-1)]
        distance = max(215,round((3*w+32)*.62+d/2))
        for mode in MODES:
            for angle,z in variations.HEIGHTS.items():
                view = profile+"_"+angle
                plan["views"][view] = dict(eye=[center,-distance-(120 if angle=="car" else 0),z],
                                           target=[center,0,h*.49])
                plan["steps"].append(dict(mode=mode,key=mode+"_"+view,view=view))
    seed = (plan["seed"]+index*1000)%2**32
    item = next((i for i in plan.get("items",[]) if i["id"]==key),{})
    return dict(item,id=key,profile=profile,size=m["mesh"]["dimensions_cm"],yaw=180 if profile=="sofa" else 0,
                tint=m["surface"].get("tint",[1,1,1]),roughness=m["surface"]["roughness_multiplier"],
                maps=maps(job,m,reports),copies=copies(key,seed,settings[profile],positions))


def weathering(seed=None, export_only=False, library=False):
    settings = load(ROOT/"materials/weathering.json")
    if seed is None:
        seed = settings["seed"]
    parameters(seed,settings["container"])
    keys = [CONTAINER]
    if library:
        keys.extend(k for k in LIBRARY if k!=CONTAINER)
    job = Job(ROOT,ROOT/"assets"/LIBRARY[0],"weathering",verify=True)
    if export_only:
        # Reuse the normal export receipts, even on a workstation without UE packages.
        # Each verification acquires the P1 lock, so run these before the outer session.
        from pipeline.build import build
        for key in keys:
            asset = ROOT/"assets"/key
            job.source(asset/"manifest.json")
            job.source(ROOT/"runtime/p1"/key/"state.json")
            build(asset,target="export",verify=True)
    with job.session():
        reports = job.logs/job.run_id
        reports.mkdir()
        views,steps = schedule()
        script = ROOT/"unreal/weathering.py"
        hashes = {p:job.source(ROOT/p) for p in ("pipeline/weathering.py","materials/weathering.json",
                  "unreal/weathering.py","unreal/weather_material.py","unreal/weathering.hlsl")}
        plan = dict(seed=seed,channels=CHANNELS,steps=steps,views=views,groups=[],code=hashes)
        if not export_only:
            cfg = contract.settings()
            project = contract.project_file(cfg)
            template = project.parent/"Config/DefaultEngine.example.ini"
            folder = job.cache/"sandbox"/job.run_id/"validation"
            folder.mkdir(parents=True)
            target = folder/project.name
            job.source(project)
            job.source(template)
            replace_file(project,target)
            replace_file(template,folder/"Config/DefaultEngine.ini")
            inputs = gallery.collect(job,folder,project,LIBRARY)
            variations.copy_showcase(job,project,folder,inputs)
            plan.update(inputs)
        with job.event("weather_maps",dict(seed=seed,code=hashes)) as event:
            noise = reports/"T_P4_Noise.png"
            weather_maps.noise_tile().save(noise)
            plan["noise"] = dict(file=noise.name,sha256=job.source(noise),size=512)
            for i,key in enumerate(keys):
                plan["groups"].append(group(job,key,i,plan,settings,reports))
            rust_comparison(plan,settings["container"])
            values = plan["groups"][0]["copies"][4]["values"]
            plan["shift"] = [(values[0]+.43)%1,(values[1]+.67)%1]
            write_json(reports/"inputs.json",plan)
            event.update(status="verified",groups=len(plan["groups"]))
        if not export_only:
            with job.event("weathering",dict(plan=job.source(reports/"inputs.json"))) as event:
                result = gallery.editor(job,cfg,target,"weathering",script)
                log = (job.logs/(job.run_id+"-gallery-weathering.log")).read_text("utf-8",errors="replace")
                metrics = measure(plan,result,reports,folder,log)
                write_json(reports/"metrics.json",metrics)
                # The sandbox now contains a saved, reopened map. Make it the editor entry point.
                ini = folder/"Config/DefaultEngine.ini"
                ini.write_text(template.read_text("utf-8").replace(
                    "EditorStartupMap=/Engine/Maps/Entry","EditorStartupMap=/Game/BAF_P4/L_Weathering"),"utf-8")
                event.update(status="verified",gpu=metrics["gpu"],memory=metrics["memory"])
    return job.log


def gpu_csv(path):
    with path.open(encoding="utf-8-sig",errors="replace",newline="") as stream:
        rows = csv.reader(stream)
        header = next(rows)
        ix = [header.index(k) for k in ("GPUTime","GPU/Basepass")]
        samples = []
        # UE appends counters as they first appear and repeats the expanded header.
        width = len(header)
        for row in rows:
            if row[:len(header)]==header:
                if len(row)<width:
                    raise ValueError(f"Inconsistent CSV header: {path}")
                break
            if len(row)<width:
                raise ValueError(f"Truncated profile: {path}")
            width = len(row)
            samples.append([float(row[i]) for i in ix])
    if len(samples)<140:
        raise ValueError(f"Short GPU capture: {path}")
    # Keep one continuous window. Never splice missing counters or substitute UI-only frames.
    data = np.asarray(samples)
    valid = np.isfinite(data).all(axis=1) & (data>0).all(axis=1)
    center = (len(samples)-120)//2
    starts = sorted(range(8,len(samples)-120-7),key=lambda i:abs(i-center))
    for start in starts:
        if valid[start:start+120].all():
            break
    else:
        raise ValueError(f"No continuous scene rendering in {path}")
    data = data[start:start+120]
    return dict(frames=len(data),start=start,invalid_frames=int((~valid).sum()),
                median_ms=float(np.median(data[:,0])),p95_ms=float(np.percentile(data[:,0],95)),
                basepass_ms=float(np.median(data[:,1])))


def resources(log,group):
    base = group["mi"].rsplit("/",1)[0]
    shared = [group["mesh"]]
    baked = shared+[group["mi"],"/Game/Materials/M_Master_StaticProp_P2"]
    baked += [base+"/"+Path(group["maps"][k]["file"]).stem for k in ("BC","N","ORM")]
    layered = shared+["/Game/BAF_P4/"+s for s in ("M_Weathering","MI_"+group["id"],"T_P4_Noise")]
    layered += ["/Game/BAF_P4/"+Path(v["file"]).stem for v in group["maps"].values()]
    result = {}
    for mode,paths in zip(MODES,(baked,layered)):
        section = log.partition("P4_MEMORY_BEGIN "+mode)[2].partition("P4_MEMORY_END")[0]
        result[mode] = variations.memory(section,paths)
    return result


def compare_shift(reports):
    def read(key):
        with Image.open(reports/(key+".png")) as im:
            return np.array(im.convert("RGB"),np.int16)
    origin = read("procedural_eye")
    diff = np.max(abs(origin-read("shift")),axis=2)>12
    restored = np.max(abs(origin-read("restore")),axis=2)>12
    changes = [int(np.count_nonzero(diff[:,a:b])) for a,b in [(100,665),(770,1150),(1255,1820)]]
    back = int(restored[:,770:1150].sum())
    if changes[1]<max(200,4*max(changes[0],changes[2],back)):
        raise ValueError(f"Unverified noise shift or restore: {changes}, {back}")
    return dict(changed=changes,restored=back)


def mask_coverage(path):
    """Percent of visible pixels dominated by oxide, row-major, per projected silhouette."""
    with Image.open(path) as frame:
        rgb = np.asarray(frame.convert("RGB"),np.int16)
    if rgb.shape!=(960,1920,3):
        raise ValueError(f"Unexpected mask dimensions: {path}")
    r,g,b = rgb.transpose(2,0,1)
    red = (r>g+50)&(r>b+50)
    silhouette = red | ((g>r+50)&(g>b+50))
    # Perspective makes the outer side panels cross a regular 192 px grid.
    # Split on real gaps between silhouettes, rejecting merged or cropped objects.
    def spans(mask,count):
        occupied = mask.sum(axis=0)>3
        edges = np.flatnonzero(np.diff(np.r_[False,occupied,False]))
        if len(edges)!=2*count or occupied[0] or occupied[-1]:
            raise ValueError(f"Overlapping or clipped masks: {path}")
        return [slice(a,b) for a,b in edges.reshape(-1,2)]
    rows,cols = spans(silhouette.T,5),spans(silhouette,10)
    percentages = []
    for row in rows:
        for col in cols:
            area = int(silhouette[row,col].sum())
            if not 5000<=area<=25000:
                raise ValueError(f"Missing or misaligned bin masks: {area}")
            percentages.append(100*red[row,col].sum()/area)
    return np.array(percentages)


def library_differences(plan,reports):
    """Check all three projected regions per additional prop at both camera heights."""
    result = {}
    for group in plan["groups"][1:]:
        for angle in variations.HEIGHTS:
            name = group["profile"]+"_"+angle
            view = plan["views"][name]
            station = dict(cameras={angle:view["eye"]},target=view["target"],size=group["size"],
                           positions=[c["position"] for c in group["copies"]])
            boxes = variations.regions(station,angle)
            with Image.open(reports/f"baked_{name}.png") as a, Image.open(reports/f"procedural_{name}.png") as b:
                delta = np.abs(np.asarray(a.convert("RGB"),np.int16)-np.asarray(b.convert("RGB")))
            changed = delta.max(axis=2)>8
            counts = [int(changed[y0:y1,x0:x1].sum()) for x0,y0,x1,y1 in boxes]
            if min(counts)<200:
                raise ValueError(f"Check material change in {name}: {counts}")
            result[name] = counts
    return result


def rust_metrics(plan,reports):
    result = dict(distribution=plan["rust"]["distribution"])
    for mode in ("uniform","current"):
        values = mask_coverage(reports/f"mask_{mode}.png")
        stats = np.percentile(values,[0,10,50,90,100])
        result[mode] = dict(zip(("min","p10","median","p90","max"),stats.round(3).tolist()))
        result[mode].update(mean=round(float(values.mean()),3),std=round(float(values.std()),3),
                            coverage_pct=values.round(3).tolist())
    if plan["rust"]["distribution"]!=plan["rust"]["uniform"] and (
            result["uniform"]["coverage_pct"]==result["current"]["coverage_pct"]):
        raise ValueError("Both rust masks are identical. Check the diagnostic material and actor data")
    return result


def measure(plan,result,reports,folder,log):
    for line in log.splitlines():
        if "Failed to compile Material" in line or "LogShaderCompilers: Error:" in line or "Ensure condition failed:" in line:
            raise RuntimeError(line.strip())
    if not (folder/"Content/BAF_P4/L_Weathering.umap").is_file():
        raise ValueError("Missing P4 sandbox level")
    expected = [c for group in plan["groups"] for c in group["copies"]]
    for wanted,actor in zip(expected,result["actors"],strict=True):
        if wanted["name"]!=actor["name"] or not np.allclose(wanted["values"],actor["values"],rtol=0,atol=1e-6):
            raise ValueError(f"Wrong saved actor {actor}")
    if len(set(result["profiles"].values()))!=6:
        raise ValueError("Expected 6 unique GPU profiles")
    gpu = {mode:[] for mode in MODES}
    views = {}
    for step in plan["steps"]:
        key,view = step["key"],step["view"]
        camera = result["captures"][key]
        if views.setdefault(view,camera)!=camera or camera[:3]!=plan["views"][view]["eye"]:
            raise ValueError(f"Camera drift: {key}")
        if step.get("profile"):
            filename = result["profiles"][key]
            if Path(filename).name!=filename or not filename.endswith(".csv"):
                raise ValueError(filename)
            src = folder/"Saved/Profiling/CSV"/filename
            dest = reports/(key+".csv")
            replace_file(src,dest)
            gpu[step["mode"]].append(gpu_csv(dest))
        else:
            image = reports/(key+".png")
            gallery.image_check(image)
            with Image.open(image) as frame:
                if frame.size!=(1920,960):
                    raise ValueError(f"Wrong capture size: {image}")
    return dict(engine=result["engine"],gpu=gpu,memory=resources(log,plan["groups"][0]),
                shift=compare_shift(reports),rust=rust_metrics(plan,reports),actors=len(expected),
                library_changed=library_differences(plan,reports))

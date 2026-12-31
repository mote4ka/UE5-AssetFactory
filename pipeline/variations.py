"""Compare three copies of each P2 prop without publishing anything to AssetValidation."""
import statistics

import numpy as np
from PIL import Image

from pipeline import contract, gallery
from pipeline.batch import LIBRARY
from pipeline.decals import lettering
from pipeline.jobs import Job, replace_file, write_json

ROOT = contract.ROOT
MODES = ("base", "mi", "labels")
HEIGHTS = {"eye": 164, "car": 114}
MARKS = {
    "concrete_block_01": {"stencil": ("Б-23", "Б-58")},
    "metal_container_01": {"stencil": ("12", "76"), "paper": ("31", "82")},
}


def finishes(surface):
    """Left, centre (control), right. Only the four P2 profiles expose wetness."""
    rough = surface["roughness_multiplier"]
    # Increasing roughness clips much of the concrete map near 1.
    factors = (1.16, 1., .72) if "wetness" in surface else (.83, 1., .60)
    rows = [{"RoughnessMultiplier": rough * factor} for factor in factors]
    if "wetness" in surface:
        for row, tint, wet in zip(rows, ([1., .88, .72], [1.]*3, [.72, .87, 1.]),
                                  (0., surface["wetness"], .42), strict=True):
            row.update(Wetness=wet, Tint=[x*y for x, y in zip(surface["tint"], tint, strict=True)])
    return rows


def marks(key, surface, depth):
    result = []
    for kind, codes in MARKS.get(key, {}).items():
        layers = [d for d in surface.get("detail", {}).get("decals", [])
                  if d["plane"]=="+y" and d["kind"]==kind and d["opacity"]>0]
        if len(layers)!=1:
            raise ValueError(f"P3 expects one visible +y {kind} on {key}")
        layer = layers[0]
        x, z = layer["center_cm"]
        w, h = layer["size_cm"]
        # Enclose the tilted baked graphics in axis-aligned opaque patches.
        theta = np.radians(abs(layer["angle_deg"]))
        c, s = abs(np.cos(theta)), abs(np.sin(theta))
        size = [round(w*c+h*s+3, 2), round(h*c+w*s+3, 2)]
        for col, code in zip((0, 2), codes, strict=True):
            name = f"{key}_{kind}_{col}"
            result.append(dict(name=name, kind=kind, code=code, column=col,
                               offset=[-x, -depth/2+5, z], size=size))
    return result


def graphic(mark):
    """Small, reproducible opaque overprints, independent of system fonts."""
    paper = mark["kind"]=="paper"
    width, height = (128, 256) if paper else (256, 128)
    v, u = np.mgrid[:height, :width].astype(np.float32)
    u, v = (u+.5)/width-.5, .5-(v+.5)/height
    left = mark["column"]==0
    accent = [145, 57, 34] if left else [31, 78, 89]
    rgb = np.empty((height, width, 3), dtype=np.float32)
    rgb[:] = [216, 203, 167] if left else [186, 203, 197]
    edge = np.maximum(abs(u), abs(v))
    rgb[(edge>.435) & (edge<.46)] = accent
    if paper:
        rgb[(v>.195) & (edge<.405)] = accent
        for line in range(5 if left else 3):
            y = v+.16+line*.052
            rgb[(abs(y)<.009) & (abs(u)<.39-.06*(line%3))] = [62, 57, 51]
        ink = lettering(u/.76, (v-.04)/.28, mark["code"], False)
    else:
        ink = lettering(u/.84, v/.76, mark["code"], False)
    rgb += ink[:, :, None]*([32, 36, 34]-rgb)
    grain = np.random.default_rng(170+mark["column"]).normal(0, 8, (height, width, 1))
    return Image.fromarray(np.clip(rgb+grain, 0, 255).astype("uint8"))


def layout(items):
    stations = []
    for i, item in enumerate(items):
        key = item["id"]
        surface = contract.manifest(ROOT/"assets"/key)["surface"]
        w, d, h = item["size"]
        centre = (2-i)*1400
        distance = max(215, round((3*w+32)*.62+d/2))
        stations.append(dict(**item, yaw=180 if key=="old_sofa_01" else 0,
            positions=[[centre+offset*(w+16), 0, 0] for offset in (1, 0, -1)],
            target=[centre, 0, h*.49],
            cameras={name:[centre, -distance-(120 if name=="car" else 0), z]
                     for name,z in HEIGHTS.items()},
            finishes=finishes(surface), marks=marks(key, surface, d)))
    return stations


def shots(stations):
    return [dict(key=f"{mode}_{row['id']}_{view}", mode=mode, station=i, view=view)
            for mode in MODES for i,row in enumerate(stations)
            if mode!="labels" or row["marks"] for view in HEIGHTS]


def copy_showcase(job, project, folder, inputs):
    receipt = job.old.get("showcase", {})
    if receipt.get("inputs")!=inputs:
        raise RuntimeError("Missing or stale P2 showcase. Run asset scene first")
    for key, rel in (("level", gallery.LEVEL), ("ground", gallery.GROUND)):
        src = project.parent/"Content"/rel
        if not src.is_file() or job.source(src)!=receipt[key]:
            raise RuntimeError(f"Missing or edited P2 showcase package: {src}")
        replace_file(src, folder/"Content"/rel)


def variations():
    cfg = contract.settings()
    project = contract.project_file(cfg)
    job = Job(ROOT, ROOT/"assets"/LIBRARY[0], "variations", verify=True)
    with job.session():
        folder = job.cache/"sandbox"/job.run_id/"validation"
        folder.mkdir(parents=True)
        reports = job.logs/job.run_id
        reports.mkdir()
        target = folder/project.name
        template = project.parent/"Config/DefaultEngine.example.ini"
        job.source(project)
        job.source(template)
        replace_file(project, target)
        replace_file(template, folder/"Config/DefaultEngine.ini")
        inputs = gallery.collect(job, folder, project, LIBRARY)
        copy_showcase(job, project, folder, inputs)
        script = ROOT/"unreal/variations.py"
        stations = layout(inputs["items"])
        inputs.update(stations=stations, shots=shots(stations), variation_script=job.source(script),
                      planner=job.source(ROOT/"pipeline/variations.py"))
        write_json(reports/"inputs.json", inputs)
        with job.event("variations", inputs) as event:
            for row in stations:
                for mark in row["marks"]:
                    graphic(mark).save(reports/(mark["name"]+".png"))
            result = gallery.editor(job, cfg, target, "variations", script)
            log = (job.logs/(job.run_id+"-gallery-variations.log")).read_text("utf-8", errors="replace")
            metrics = measure(inputs, result, reports, log)
            write_json(reports/"metrics.json", metrics)
            event.update(status="verified", frames=len(metrics["frames"]), memory=metrics["memory"])
    return job.log


def memory(log, paths):
    """Obj List counts for unique active assets. Excludes actors, pools and editor overhead."""
    wanted = set(paths)
    found = {}
    for line in log.splitlines():
        fields = line.rsplit("]", 1)[-1].split()
        if len(fields)!=8 or fields[0] not in {"MaterialInstanceConstant","StaticMesh","Texture2D","Material"}:
            continue
        path = fields[1].split(".")[0]
        if path in wanted and fields[1]==path+"."+path.rsplit("/", 1)[-1]:
            found[path] = [float(fields[2]), float(fields[4])]
    if not wanted or wanted!=set(found):
        raise ValueError(f"Missing Obj List data: {sorted(wanted-set(found))}")
    return dict(assets=len(found), NumKB=round(sum(v[0] for v in found.values()), 3),
                ResExcKB=round(sum(v[1] for v in found.values()), 3))


def regions(station, view):
    # Project each centre into the 90-degree horizontal viewport. Equal thirds miss
    # small objects, especially the bag and tire from the more distant car camera.
    x, y, z = station["cameras"][view]
    distance = np.hypot(y, z-station["target"][2])
    scale = 960/distance
    width, depth, height = station["size"]
    half_width = round(.5*width*scale)
    half_height = round(.55*(height+depth)*scale)
    centers = [round(960-(pos[0]-x)*scale) for pos in station["positions"]]
    return [(cx-half_width, 480-half_height, cx+half_width, 480+half_height) for cx in centers]


def check_marks(changed, station, view):
    """Check each projector separately, including the two adjacent prints on a bin."""
    x,y,z = station["cameras"][view]
    dz = station["target"][2]-z
    distance = np.hypot(y,dz)
    cosine, sine = -y/distance, dz/distance
    coverage = {}
    for mark in station["marks"]:
        dx,dy,height = mark["offset"]
        depth = (dy-y)*cosine+(height-z)*sine
        scale = 960/depth
        cx = round(960-(station["positions"][mark["column"]][0]+dx-x)*scale)
        cy = round(480-((height-z)*cosine-(dy-y)*sine)*scale)
        # Sample the central half of the patch to avoid bevels and tilted edges.
        w,h = [max(1, round(length*scale/4)) for length in mark["size"]]
        patch = changed[cy-h:cy+h, cx-w:cx+w]
        if patch.shape!=(2*h,2*w) or patch.mean()<.3:
            raise ValueError(f"Check decal {mark['name']} in {view}")
        coverage[mark["name"]] = round(float(patch.mean()), 4)
    return coverage


def difference(path, previous, boxes, station=None, view=None):
    with Image.open(path) as a, Image.open(previous) as b:
        delta = np.abs(np.asarray(a.convert("RGB"), dtype=np.int16)-np.asarray(b.convert("RGB")))
    changed = delta.max(axis=2)>5
    counts = [int(changed[top:bottom,left:right].sum()) for left,top,right,bottom in boxes]
    if min(counts[0], counts[2])<max(40, counts[1]*2):
        raise ValueError(f"Inspect unchanged outer copy in {path}: {counts}")
    result = {"changed_pixels": counts}
    if station is not None:
        result["mark_coverage"] = check_marks(changed, station, view)
    return result


def measure(inputs, result, reports, log):
    for line in log.splitlines():
        if "/Game/BAF_P3/" in line and "Failed to compile Material" in line:
            raise RuntimeError(line.strip())
    frames = {}
    for shot in inputs["shots"]:
        key, mode = shot["key"], shot["mode"]
        path = reports/(key+".png")
        gallery.image_check(path)
        with Image.open(path) as im:
            if im.size!=(1920, 960):
                raise ValueError(f"Unexpected frame size: {path}")
        samples = result["times_ms"][key]
        if len(samples)!=100 or not all(np.isfinite(t) and t>0 for t in samples):
            raise ValueError(f"Invalid frame intervals: {key}")
        row = dict(median_ms=round(statistics.median(samples), 5), p95_ms=round(float(np.percentile(samples, 95)), 4))
        if mode!="base":
            prior = MODES[MODES.index(mode)-1]+key[len(mode):]
            if result["cameras"][key]!=result["cameras"][prior]:
                raise ValueError(f"Camera drift: {key}")
            station = inputs["stations"][shot["station"]]
            boxes = regions(station, shot["view"])
            row.update(previous=prior, **difference(path, reports/(prior+".png"), boxes,
                                                   station if mode=="labels" else None, shot["view"]))
        frames[key] = row
    resources = {}
    for mode in MODES:
        section = log.partition("P3_MEMORY_BEGIN "+mode)[2].partition("P3_MEMORY_END")[0]
        resources[mode] = memory(section, result["resources"][mode])
    return dict(engine=result["engine"], frames=frames, memory=resources)

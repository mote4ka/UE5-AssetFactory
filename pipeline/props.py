"""P2 profiles. Reuse P1 publication, checkpointing, selected shapes and UE imports."""
from PIL import Image, __version__ as pillow
import numpy as np

from pipeline import pack, wear
from pipeline.comfy import load
from pipeline.jobs import write_json


def export_prop(job,cfg,m,until):
    from pipeline.build import approved
    stem, mesh, s = m["stem"], m["mesh"], m["surface"]
    path = job.asset if job.verify else job.work
    for d in ("meshes","reports","textures/baked","export"):
        if not job.verify:
            (path/d).mkdir(parents=True,exist_ok=True)
    job.log["settings"] = dict(asset=stem,mesh=mesh,surface=s)
    glb = None
    if m["source"]["mode"]=="image":
        selected, glb = approved(job,m)
        if selected["rotate_z"]!=0:
            raise ValueError("P2 profiles derive principal axes from GLB. Use rotate_z=0")
    blender = cfg.get("blender")
    tool = job.source(blender) if blender and blender.is_file() else job.old.get("blender_binary")
    if tool:
        job.entries["blender_binary"] = tool
    def geometry():
        if not blender or not blender.is_file():
            raise FileNotFoundError("Missing Blender executable")
        write_json(path/"manifest.json",m)
        args = [blender,"--background","--factory-startup","--disable-autoexec","--python-exit-code","1",
                "--python",job.root/"blender/props.py","--",path]
        if glb:
            args.append(glb)
        job.run("blender-prop",args,cfg["timeout_s"])
    fbx = f"export/SM_{stem}.fbx"
    files = job.stage("prop_mesh",dict(mesh=mesh,stem=stem,source=job.source(glb) if glb else "procedural",
        tool=tool,code={p:job.source(job.root/"blender"/p) for p in ("props.py","prop_shapes.py")}),
        ["meshes/RAW.blend","meshes/LOW.blend","meshes/fields.npz","reports/blender.json",fbx],geometry)
    report = load(path/"reports/blender.json")
    stats = report["SM_"+stem]
    if (report["test"] or stats["non_manifold_edges"] or stats["degenerate_faces"] or
            not 0<stats["triangles"]<=mesh["target_triangles"] or not report["hulls"]):
        raise ValueError(f"Invalid exported model: {stats}")
    job.log["blender_version"] = report["blender"]
    if until=="mesh":
        return
    size = s["resolution"]
    params = {k:s[k] for k in ("wear","tile_size_m","material","resolution","bake_margin_px")}
    params["detail"] = s.get("detail")
    scripts = {name:job.source(job.root/"pipeline"/name) for name in ("wear.py","texture.py","decals.py")}
    maps = job.stage("surface",dict(settings=params,fields=files["meshes/fields.npz"],
                        scripts=scripts,pillow=pillow,numpy=np.__version__),
        [f"textures/baked/{n}.png" for n in (*wear.MAPS,*wear.MASKS,"Decals")]+["reports/textures.json","reports/detail.json"],
        lambda:wear.bake(path,m))
    outputs = {"SM":files[fbx]}
    for tag,names in (("BC",["BaseColor"]),("N",["NormalGL"]),("ORM",["AO","Roughness","Metallic"])):
        rel = f"export/T_{stem}_{tag}.png"
        result = job.stage("pack_"+tag,dict(stem=stem,tag=tag,size=size,
                    files={n:maps[f"textures/baked/{n}.png"] for n in names},
                    code=job.source(job.root/"pipeline/pack.py"),pillow=pillow),[rel],
                    lambda:pack.pack_pbr(path/"textures/baked",path/"export",stem,size,[tag]))
        with Image.open(path/rel) as im:
            if im.mode!="RGB" or im.size!=(size,size):
                raise ValueError(rel)
            im.verify()
        outputs[tag] = result[rel]
    return outputs

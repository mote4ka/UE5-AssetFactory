"""Versioned JSON recipes. No executable expressions or HLSL from a recipe."""
import json
import math
import re
from hashlib import sha256

import numpy as np
from PIL import Image

from pipeline import contract, decals, fab_variants, weathering as p4

ZONES = ("bottom","dust","crevices","chips")
PLANES = {"+x":1,"-x":-1,"+y":2,"-y":-2,"+z":3}
PATTERNS = ("mineral","scuffs","streaks","solid")
LAYERS, SLOTS, TILES = 4,3,16
CHANNELS = (*p4.CHANNELS, *(f"Coat{i}" for i in range(LAYERS)),
            *(f"Mark{i}{k}" for i in range(SLOTS) for k in ("U","V","W","H","Angle","Pick")))


def fields(obj, required, optional=()):
    if not isinstance(obj,dict):
        raise ValueError(f"Expected object with {required}")
    missing = set(required)-obj.keys()
    unknown = obj.keys()-set(required)-set(optional)
    if missing or unknown:
        raise ValueError(f"Recipe fields missing={sorted(missing)}, unknown={sorted(unknown)}")


def number(x,lo=0,hi=1):
    if type(x) not in (int,float) or not math.isfinite(x) or not lo<=x<=hi:
        raise ValueError(f"Expected number in [{lo}, {hi}], got {x}")


def pair(x,lo,hi,ordered=False):
    if not isinstance(x,list) or len(x)!=2:
        raise ValueError(f"Expected pair: {x}")
    for v in x:
        number(v,lo,hi)
    if ordered and x[0]>x[1]:
        raise ValueError(f"Reversed interval: {x}")


def amount(spec,q):
    if isinstance(spec,dict):
        return p4.rust_amount(spec,q)
    pair(spec,0,1,True)
    return spec[0]+q*(spec[1]-spec[0])


def png_path(root,key,ref):
    # Recipes can read only PNG maps in an approved pack or this asset's textures.
    if not isinstance(ref,str) or not re.fullmatch(
            r"(?:materials/[a-zA-Z0-9_-]+/maps|assets/"+re.escape(key)+
            r"/textures(?:/[a-zA-Z0-9_-]+)?)/[a-zA-Z0-9_-]+\.png",ref):
        raise ValueError(f"Expected local map PNG for {key}: {ref}")
    path = root/ref
    if path.resolve()!=root.resolve()/ref or not path.is_file():
        raise ValueError(f"Missing or redirected PNG: {ref}")
    return path


def validate(recipe,profile,source):
    fields(recipe,("version","profile"),("parameters","base","zones","layers","decals"))
    if type(recipe["version"])!=int or recipe["version"]!=1 or recipe["profile"]!=profile:
        raise ValueError(f"Expected recipe version 1 for {profile}")
    params = recipe.get("parameters",{})
    fields(params,(),p4.RANGES)
    for name,value in params.items():
        amount(value,.5)
    base = recipe.get("base",{})
    fields(base,(),("BC","N","ORM","Noise"))
    for ref in base.values():
        source(ref,"RGB")

    def mask(value):
        if isinstance(value,str):
            if value not in (*ZONES,"all","none"):
                raise ValueError(f"Unknown zone {value}")
            return
        fields(value,("source",),("channel","invert","gain"))
        if type(value.get("invert",False))!=bool:
            raise ValueError("invert must be boolean")
        number(value.get("gain",1),0,4)
        src = value["source"]
        if src in (*ZONES,"all","none"):
            if "channel" in value:
                raise ValueError("channel requires a PNG")
        else:
            chan = value.get("channel","R")
            if chan not in ("R","G","B","A"):
                raise ValueError("Expected R, G, B or A")
            source(src,chan)

    zones = recipe.get("zones",{})
    fields(zones,(),ZONES)
    for value in zones.values():
        mask(value)
    names = set()
    for group,limit in (("layers",LAYERS),("decals",SLOTS)):
        rows = recipe.get(group,[])
        if not isinstance(rows,list) or len(rows)>limit:
            raise ValueError(f"Expected up to {limit} {group}")
        for row in rows:
            if not isinstance(row,dict):
                raise ValueError(group+" must contain objects")
            name = contract.identifier(row.get("name"))
            if name in names:
                raise ValueError(f"Duplicate name {name}")
            names.add(name)
            number(row.get("roughness",.75))
            number(row.get("height_mm",0),-3,3)
            amount(row.get("opacity",[1,1]),.5)
            if group=="layers":
                fields(row,("name","mask","fab" if "fab" in row else "texture","tile_cm"),
                       ("tint","opacity","roughness","metallic","height_mm"))
                mask(row["mask"])
                number(row.get("metallic",0))
                number(row["tile_cm"],0,1000)
                if 0<row["tile_cm"]<1:
                    raise ValueError("tile_cm is 0 for UV or at least 1 cm")
                if "fab" in row:
                    fab_variants.validate_pin(row["fab"])
                    if row["tile_cm"] == 0:
                        raise ValueError("Fab layers require a metric tile_cm")
                elif row["texture"] not in PATTERNS:
                    source(row["texture"],"RGB")
                tint(row)
                continue
            fields(row,("name","plane","centers_cm","size_cm","choices"),
                   ("depth_cm","probability","opacity","angle_deg","scale","roughness","height_mm","mask"))
            if not isinstance(row["plane"],str) or row["plane"] not in PLANES:
                raise ValueError(f"Bad plane on {name}")
            if "depth_cm" in row:
                pair(row["depth_cm"],-500,500,True)
                if row["depth_cm"][0]==row["depth_cm"][1]:
                    raise ValueError("Empty depth interval")
            if "mask" in row:
                mask(row["mask"])
            number(row.get("probability",1))
            pair(row["size_cm"],.3,500)
            pair(row.get("angle_deg",[0,0]),-360,360,True)
            pair(row.get("scale",[1,1]),.1,4,True)
            centers = row["centers_cm"]
            if not isinstance(centers,list) or not 1<=len(centers)<=64:
                raise ValueError("Expected 1..64 centers_cm")
            for c in centers:
                pair(c,-500,500)
            if not isinstance(row["choices"],list) or not row["choices"]:
                raise ValueError("Empty decal choices")
            for art in row["choices"]:
                if not isinstance(art,dict):
                    raise ValueError("Expected decal choice")
                tint(art)
                if "fab" in art:
                    fields(art,("fab",),("tint",))
                    fab_variants.validate_pin(art["fab"])
                elif "png" in art:
                    fields(art,("png",),("tint",))
                    source(art["png"],"RGBA")
                else:
                    kind = art.get("kind")
                    if not isinstance(kind,str) or kind not in decals.KINDS:
                        raise ValueError(f"Unknown artwork {kind}")
                    letters = kind in ("stencil","sidewall")
                    fields(art,("kind","text") if letters else ("kind",),("tint",))
                    if letters:
                        s = art["text"]
                        if not isinstance(s,str) or not s.strip() or len(s)>16 or any(c not in decals.GLYPHS for c in s):
                            raise ValueError("Unsupported stencil text")
    if sum(len(r["choices"]) for r in recipe.get("decals",[]))>TILES:
        raise ValueError(f"Maximum {TILES} decal choices in total")


def tint(row):
    rgb = row.get("tint",[1,1,1])
    if not isinstance(rgb,list) or len(rgb)!=3:
        raise ValueError("Expected three tint factors")
    for x in rgb:
        number(x,0,4)
    return rgb


def unique(pairs):
    result = {}
    for name,value in pairs:
        if name in result:
            raise ValueError("Duplicate JSON key "+name)
        result[name] = value
    return result


def read(job,m,name=None):
    key,profile = m["id"],m["mesh"].get("profile","block")
    local = job.root/"assets"/key/"variation.json"
    shared = job.root/"materials/recipes"/((contract.identifier(name) if name is not None else profile)+".json")
    path = local if name is None and local.exists() else shared
    if path.resolve()!=job.root.resolve()/path.relative_to(job.root):
        raise ValueError("Redirected recipe path")
    digest = job.source(path)
    recipe = json.loads(path.read_text("utf-8-sig"),object_pairs_hook=unique)
    files,scans = check_data(job,m,recipe)
    return dict(path=path.relative_to(job.root).as_posix(),sha256=digest,files=files,scans=scans,data=recipe)


def check_data(job,m,recipe):
    key,profile = m["id"],m["mesh"].get("profile","block")
    files = {}
    def source(ref,kind):
        png = png_path(job.root,key,ref)
        if ref not in files:
            files[ref] = job.source(png)
            with Image.open(png) as im:
                if (im.format!="PNG" or im.mode not in ("RGB","RGBA","L","I;16") or im.is_animated
                        or min(im.size)<4 or max(im.size)>4096):
                    raise ValueError(f"Expected static grayscale/RGB/RGBA PNG, 4..4096 px per side: {ref}")
                im.load()
        with Image.open(png) as im:
            if kind in ("RGB","RGBA") and not im.mode.startswith(kind):
                raise ValueError(f"Expected {kind} PNG: {ref}")
            if kind in ("G","B","A") and kind not in im.getbands():
                raise ValueError(f"Missing channel {kind}: {ref}")
    validate(recipe,profile,source)
    return files,fab_variants.collect(job,recipe)


def stream(seed,name):
    key = sha256(f"{seed}/{name}".encode()).digest()[:8]
    return np.random.default_rng(int.from_bytes(key,"little"))


def placement(recipe,seed,defaults):
    params = dict(defaults,**recipe.get("parameters",{}))
    values = p4.parameters(seed,params)
    layers,marks = {},{}
    for row in recipe.get("layers",[]):
        name = row["name"]
        strength = amount(row.get("opacity",[1,1]),stream(seed,name).random())
        layers[name] = strength
        values.append(strength)
    values.extend([0.]*(LAYERS-len(layers)))
    offset = 0
    for row in recipe.get("decals",[]):
        name = row["name"]
        rng = stream(seed,name)
        index = int(rng.integers(len(row["choices"])))
        origin = row["centers_cm"][int(rng.integers(len(row["centers_cm"])))]
        angle = rng.uniform(*row.get("angle_deg",[0,0]))
        scale = rng.uniform(*row.get("scale",[1,1]))
        opacity = amount(row.get("opacity",[1,1]),rng.random())
        if rng.random()>=row.get("probability",1):
            opacity = 0.
        marks[name] = dict(choice=index,center_cm=origin,angle_deg=angle,scale=scale,opacity=opacity)
        w,h = row["size_cm"]
        # Integer part selects the atlas cell, half the opacity in the fractional part.
        values.extend([*origin,w*scale,h*scale,math.radians(angle),offset+index+.5*opacity])
        offset += len(row["choices"])
    values.extend([0.]*(len(CHANNELS)-len(values)))
    return dict(seed=seed,values=np.asarray(values,np.float32).tolist(),layers=layers,decals=marks)

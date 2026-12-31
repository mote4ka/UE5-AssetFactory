"""Compile immutable texture inputs shared by all placements of the asset."""
import numpy as np
from PIL import Image, __version__ as pillow

from pipeline import concrete, decals, fab_variants, recipes, texture, weather_maps, weathering
from pipeline.comfy import load
from pipeline.jobs import actual, replace_file, signature, write_json

SIZE = 1024
EXTRA = ("Noise","LayerMasks","LayerAtlas","Receivers","DecalAtlas")


def read_png(root,ref,size,mode):
    with Image.open(root/ref) as image:
        return image.convert(mode).resize((size,size),Image.Resampling.LANCZOS)


def mask(root,definition,zones):
    spec = dict(source=definition) if isinstance(definition,str) else definition
    key = spec["source"]
    if key in zones:
        values = zones[key]
    elif key in ("all","none"):
        values = np.full((SIZE,SIZE),float(key=="all"),np.float32)
    else:
        # Select before resampling: packed RGB must survive even under an all-zero A.
        with Image.open(root/key) as image:
            if image.mode=="I;16":
                channel = image.convert("F")
                divisor = 65535.
            else:
                channel = image if image.mode=="L" else image.getchannel(spec.get("channel","R"))
                divisor = 255.
            values = np.asarray(channel.resize((SIZE,SIZE),Image.Resampling.LANCZOS),np.float32)/divisor
    if spec.get("invert"):
        values = 1-values
    return np.clip(values*spec.get("gain",1),0,1)


def receivers(job,m,rows,zones):
    out = np.zeros((SIZE,SIZE,3),np.float32)
    if not rows:
        return out
    profile = m["mesh"].get("profile","block")
    paths = weather_maps.sources(job,m["id"],profile)
    if profile=="block":
        fields = concrete.fields_for_block(load(paths["low"]),SIZE)
    else:
        with np.load(paths["fields"],allow_pickle=False) as data:
            fields = texture.rasterize(data,SIZE)
    valid = fields[:,:,9]>0
    data = fields[valid]
    height = m["mesh"]["dimensions_cm"][2]*.01
    for i,row in enumerate(rows):
        u,v,hit = decals.project(data[:,:3],data[:,3:6],row["plane"],height,row.get("depth_cm"))
        hit &= data[:,8]==0
        out[:,:,i][valid] = hit
        if "mask" in row:
            out[:,:,i] *= mask(job.root,row["mask"],zones)
        # Catch cm/m mistakes or an anchor on the wrong side before launching the editor.
        allowed = out[:,:,i][valid]>0
        w,h = row["size_cm"]
        for x,y in row["centers_cm"]:
            if not np.any(allowed & (abs(100*u-x)<.4*w) & (abs(100*v-y)<.4*h)):
                raise ValueError(f"{m['id']}/{row['name']} has no receiver near {(x,y)} cm")
    texture.extend(out,valid,4)
    return out


def rgba(rgb,alpha,size):
    data = np.empty((size*size,4),np.float32)
    data[:,:3] = np.asarray(rgb).reshape(-1,3)
    data[:,3] = np.asarray(alpha).ravel()*255
    return Image.fromarray(np.rint(np.clip(data,0,255)).astype("uint8").reshape(size,size,4))


def tile(root,row,size,stamp):
    source = row.get("png") if stamp else row["texture"]
    if source and source not in recipes.PATTERNS:
        image = read_png(root,source,size,"RGBA")
    else:
        grain = np.asarray(weather_maps.noise_tile(size),np.float32).reshape(-1,3)/255
        n,s,f = grain.T
        if stamp:
            y,x = np.indices((size,size),dtype=np.float32).reshape(2,-1)
            alpha,rgb,_,_ = decals.pattern(row,(x+.5)/size-.5,.5-(y+.5)/size,n,f)
            image = rgba(rgb,alpha,size)
        else:
            if source=="scuffs":
                alpha = decals.ramp(.55*s+.45*f,.53,.73)
            elif source=="streaks":
                alpha = decals.ramp(.78*s+.22*n,.42,.71)
            elif source=="mineral":
                alpha = decals.ramp(.74*n+.26*f,.31,.69)
            else:
                alpha = np.ones_like(n)
            value = (174+55*n+25*f) if source!="solid" else 255.
            image = rgba(np.broadcast_to(np.asarray(value).reshape(-1,1),(len(n),3)),alpha,size)
    pixels = np.array(image)
    pixels[:,:,:3] = np.clip(pixels[:,:,:3]*recipes.tint(row),0,255)
    return Image.fromarray(pixels)


def atlases(root,rows,stamp,extra):
    cells = 4 if stamp else 2
    cell = SIZE//cells
    prefix = "Decal" if stamp else "Layer"
    tags = [prefix+"Atlas",*(k for k in extra if k.startswith(prefix))]
    results = {key:Image.new("RGBA" if key.endswith("Atlas") else "RGB",(SIZE,SIZE)) for key in tags}
    for i,(art,settings) in enumerate(rows):
        size = cell-16
        if "fab" in art:
            parts = fab_variants.pixels(root,art,size,stamp,settings)
        else:
            parts = [np.asarray(tile(root,art,size,stamp))]
            if len(tags)>1:
                orm = (255,round(settings.get("roughness",.75)*255),round(settings.get("metallic",0)*255))
                parts.extend(np.broadcast_to(np.array(pixel,np.uint8),(size,size,3))
                             for pixel in ((128,128,255),orm))
        for tag,pixels in zip(tags,parts):
            # A stamp fades outside its frame. Extend packed data to avoid spurious normals.
            pad = "wrap" if not stamp else "constant" if tag.endswith("Atlas") else "edge"
            padded = np.pad(pixels,((8,8),(8,8),(0,0)),mode=pad)
            results[tag].paste(Image.fromarray(padded),(i%cells*cell,i//cells*cell))
    return results


def atlas(root,rows,stamp):
    return next(iter(atlases(root,[(row,row) for row in rows],stamp,()).values()))


def build(job,m,recipe,clean,files,extra=()):
    root = job.root
    base = recipe.get("base",{})
    maps = {}
    for tag in ("BC","N","ORM","Noise"):
        if tag in base:
            size = 512 if tag=="Noise" else files[tag]["size"]
            maps[tag] = read_png(root,base[tag],size,"RGB")
        elif tag=="Noise":
            maps[tag] = weather_maps.noise_tile()
    with Image.open(clean/files["Wear"]["file"]) as image:
        raw = np.array(image,np.float32)/255.
    raw[:,:,3] = np.clip((raw[:,:,3]*255-1)/254,0,1)
    original = dict(zip(recipes.ZONES,raw.transpose(2,0,1)))
    zones = dict(original)
    for k,spec in recipe.get("zones",{}).items():
        zones[k] = mask(root,spec,original)
    if recipe.get("zones"):
        maps["Wear"] = weather_maps.wear_image(np.stack(list(zones.values()),axis=-1))
    layers,stamps = recipe.get("layers",[]),recipe.get("decals",[])
    masks = np.zeros((SIZE,SIZE,4),np.float32)
    for i,row in enumerate(layers):
        masks[:,:,i] = mask(root,row["mask"],zones)
    maps["LayerMasks"] = weather_maps.wear_image(masks)
    maps.update(atlases(root,[(row,row) for row in layers],False,extra))
    maps["Receivers"] = Image.fromarray(np.rint(receivers(job,m,stamps,zones)*255).astype("uint8"))
    maps.update(atlases(root,[(a,row) for row in stamps for a in row["choices"]],True,extra))
    return maps


def texture_settings(data,extra=()):
    # A companion ORM atlas also bakes scalar fallbacks for cells without those maps.
    layer_keys = {"mask","texture","tint","fab"}
    decal_keys = {"name","plane","depth_cm","mask","choices","centers_cm","size_cm"}
    if "LayerORM" in extra:
        layer_keys.update(("roughness","metallic"))
    if "DecalORM" in extra:
        decal_keys.add("roughness")
    return dict(base=data.get("base",{}),zones=data.get("zones",{}),
                layers=[{k:v for k,v in row.items() if k in layer_keys}
                        for row in data.get("layers",[])],
                decals=[{k:v for k,v in row.items() if k in decal_keys}
                        for row in data.get("decals",[])])


def compile_maps(job,m,recipe,reports):
    clean = reports/"clean"
    files = weathering.maps(job,m,clean)
    sources = weather_maps.sources(job,m["id"],m["mesh"].get("profile","block"))
    extra = fab_variants.extra_tags(recipe.get("scans",{}))
    key = signature(dict(clean=files,extra=extra,fields={k:job.source(p) for k,p in sources.items()},
                         geometry=m["mesh"],settings=texture_settings(recipe["data"],extra),files=recipe["files"],
                         code={k:job.source(job.root/"pipeline"/(k+".py")) for k in
                               ("recipes","variant_maps","fab_variants","fab_library","weather_maps","texture","decals","concrete")},
                         numpy=np.__version__,pillow=pillow))
    cache = job.root/"runtime/variants"/key
    receipt = cache/"maps.json"
    if receipt.is_file():
        outputs = load(receipt)
    else:
        cache.mkdir(parents=True,exist_ok=True)
        images = build(job,m,recipe["data"],clean,files,extra)
        outputs = {}
        for tag in (*files,*EXTRA,*extra):
            dest = cache/f"T_{m['stem']}_{tag}.png"
            if tag in images:
                images[tag].save(dest)
            else:
                replace_file(clean/files[tag]["file"],dest)
            outputs[tag] = dict(file=dest.name,size=images[tag].width if tag in images else files[tag]["size"],
                                sha256=actual(dest))
        write_json(receipt,outputs)
    if set(outputs)!=set(files)|set(EXTRA)|set(extra):
        raise ValueError("Invalid variant cache tags")
    for tag,info in outputs.items():
        name = f"T_{m['stem']}_{tag}.png"
        if info["file"]!=name or actual(cache/name)!=info["sha256"]:
            raise ValueError("Modified variant cache: "+name)
        replace_file(cache/name,reports/name)
        if job.source(reports/name)!=info["sha256"]:
            raise ValueError("Variant copy failed: "+name)
    return outputs,key

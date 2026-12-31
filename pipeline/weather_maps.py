"""Clean PBR maps and UV-locked wear zones for the P4 material. No placement seed here."""
import numpy as np
from PIL import Image

from pipeline import concrete, finish, texture, wear
from pipeline.comfy import digest, load
from pipeline.decals import ramp
from pipeline.texture import noise3, saturate


def checked(job, key, stage, name):
    cache = job.root/"runtime/p1"/key
    if (cache/"publication.json").exists():
        raise RuntimeError(f"Unfinished publication for {key}")
    state = load(cache/"state.json")
    path = job.root/"assets"/key/name
    if not path.is_file() or job.source(path)!=state[stage]["files"].get(name):
        raise RuntimeError(f"Missing or modified {key}/{name}. Check the original build")
    return path


def noise_tile(size=512):
    """Three independently wrapping channels: mottling, vertical runs and granular breakup."""
    rng = np.random.default_rng(8154)
    def octave(w, h):
        cells = rng.random((h, w), dtype=np.float32)
        x = (np.arange(size)+.5)*w/size
        y = (np.arange(size)[:, None]+.5)*h/size
        i,j = x.astype(int),y.astype(int)
        fx,fy = ramp(x-i,0,1),ramp(y-j,0,1)
        def row(k):
            return cells[k%h,i]*(1-fx)+cells[k%h,(i+1)%w]*fx
        return row(j)*(1-fy)+row(j+1)*fy
    clouds = sum(octave(n,n)*weight for n,weight in ((5,.33),(13,.28),(37,.21),(101,.12),(237,.06)))
    streaks = .50*octave(46,4)+.32*octave(120,12)+.18*octave(256,22)
    grain = .47*octave(96,96)+.25*octave(233,233)+.28*rng.random((size,size))
    data = np.stack((clouds,streaks,grain),axis=-1)
    return Image.fromarray(np.rint(saturate(.5+1.52*(data-.5))*255).astype('uint8'))


def zones(profile, data, height):
    pos, normal = data[:,:3],data[:,3:6]
    up = normal[:,2]/np.maximum(.001,np.linalg.norm(normal,axis=1))
    x,y,z = pos.T
    h = saturate(z/height)
    ao,curv,part = data[:,6:9].T
    masks = wear.wear_masks(h,up,ao,curv,1.,dict.fromkeys(texture.MASKS,1.))
    if profile=="container":
        # The rolled rim, panel joins and runners collect corrosion even on flat triangles.
        seam = np.exp(-(np.minimum(abs(abs(x)-.335),abs(x))/.032)**2)*(abs(y)>.26)
        rim = ramp(h,.70,.90)*(1-ramp(h,.92,.975))
        contact = (part==2)*(.6+.4*ramp(abs(x),.45,.63))
        masks["chips"] = .50*masks["chips"]+.38*seam+.40*rim+.52*contact+.35*(part==1)
    elif profile=="block":
        masks["chips"] = np.where(part==1,1,ramp(np.maximum(abs(x)/.90,abs(y)/.225),.93,1.))
    elif profile=="sofa":
        seat = ramp(up,.54,.9)*ramp(z,.34,.43)*(1-ramp(z,.52,.56))
        knees = np.exp(-((abs(x)-.362)/.259)**4-((y+.22)/.17)**2)
        elbows = np.exp(-((abs(x)-.82)/.116)**2-((y+.17)/.23)**2)*ramp(z,.52,.62)
        masks["chips"] = .15*masks["chips"]+seat*knees+.92*elbows
    elif profile=="tire":
        radius = np.hypot(x,z-height/2)*.67/height
        masks["chips"] = .34*masks["chips"]+.56*ramp(radius,.30,.335)
    result = saturate(np.column_stack(list(masks.values())))
    if profile in ("sofa","bag"):
        result[part==(2 if profile=="sofa" else 1)] = 0  # wood and tie
    return result


def clean(profile, data, height, surface, table, detail):
    """Intrinsic detail (weave, tread, folds, paint) without the weathering pass."""
    pos,part = data[:,:3],data[:,8]
    a,b,n,f = [noise3(pos,k/surface["tile_size_m"],table) for k in (4.6,17,68,256)]
    frequency = {"bag":532,"tire":415,"sofa":168,"container":199}[profile]
    grain = noise3(pos,frequency/surface["tile_size_m"],detail)
    layers = a,b,n,f,grain
    if profile=="bag":
        return (*wear.film(pos,part,saturate(pos[:,2]/height),layers,0.),data[:,6])
    if profile=="sofa":
        normal = data[:,3:6]/np.maximum(.001,np.linalg.norm(data[:,3:6],axis=1,keepdims=True))
        return (*wear.fabric(pos,normal,part,saturate(pos[:,2]/height),layers,surface["tile_size_m"],0.),data[:,6])
    if profile=="tire":
        return wear.rubber(pos,data[:,6],height,layers,0.)
    rgb = wear.mix(wear.paint([50,119,107],n),[31,79,71],.31*(part==1))
    rgb *= (.73+.53*a+.29*(grain-.5))[:,None]
    rough = .33+.21*n+.14*b+.09*grain
    relief = .00043*grain+.00034*f+.00068*a
    return rgb,rough,relief,data[:,6]


def wear_image(channels):
    # Independent data, not opacity. Reduce before encoding A so RGB survives at A=0.
    h,w,_ = channels.shape
    scale = max(1,w//1024)
    mean = channels.reshape(h//scale,scale,w//scale,scale,4).mean(axis=(1,3))
    # Avoid UE's replacement of RGB under fully transparent PNG pixels.
    mean[:,:,3] = (1+254*mean[:,:,3])/255
    return Image.fromarray(np.rint(saturate(mean)*255).astype("uint8"))


def sources(job, key, profile=None):
    if profile is None:
        profile = load(job.root/"assets"/key/"manifest.json")["mesh"].get("profile","block")
    if profile!="block":
        return {"fields":checked(job,key,"prop_mesh","meshes/fields.npz")}
    paths = {"low":checked(job,key,"low","reports/blender_low.json")}
    for tag,stage in (("BaseColor","color"),("Roughness","roughness"),("NormalGL","transfer"),("AO","transfer")):
        paths[tag] = checked(job,key,stage,f"textures/raw/{tag}.png")
    return paths


def bake(m, folder, paths):
    s,mesh = m["surface"],m["mesh"]
    profile,size = mesh.get("profile","block"),s["resolution"]
    height = mesh["dimensions_cm"][2]*.01
    base = None
    if profile=="block":
        fields = concrete.fields_for_block(load(paths["low"]),size)
        def read(name):
            return np.array(finish.channel(paths[name].parent,name,size))
        base = read("NormalGL")
        base[base[:,:,2]<128] = (128,128,255)
        scan = read("BaseColor")
        roughness = read("Roughness")
        fields[:,:,6] = read("AO")/255
    else:
        with np.load(paths["fields"],allow_pickle=False) as data:
            fields = texture.rasterize(data,size)
        def table(seed):
            return np.random.default_rng(seed).random((64,64,64),dtype=np.float32)
        coarse,detail = table(s["wear"]["seed"]),table(s.get("detail",s["wear"])["seed"])
    valid = fields[:,:,9]>0
    if valid.mean()<.14:
        raise ValueError(f"Bad UV coverage on {m['id']}")
    pixels = np.zeros((size,size,11),np.float32)
    for start in range(0,size,96):
        band = slice(start,start+96)
        here = valid[band]
        data = fields[band][here]
        if profile=="block":
            metal = data[:,8]==1
            color = scan[band][here].copy()
            color[metal] = (167,169,168)
            rough = np.where(metal,.34,roughness[band][here]/255.)
            bump,ao = np.zeros(len(data)),data[:,6]
        else:
            color,rough,bump,ao = clean(profile,data,height,s,coarse,detail)
            metal = np.zeros_like(ao)
        pixels[band][here] = np.column_stack((color/255,ao,rough,metal,bump,
                                             zones(profile,data,height)))
    if not np.isfinite(pixels).all():
        raise ValueError("Non-finite material data")
    normal = texture.normal_map(pixels[:,:,6],fields,s.get("detail",{}).get("relief",1.),base=base)
    margin = min(int(.004*size),s["bake_margin_px"])
    texture.extend(pixels,valid.copy(),margin)
    texture.extend(normal,valid.copy(),margin)
    normal[:,:,1] *= -1  # GL -> DirectX, exactly once
    def rgb(array):
        return Image.fromarray(np.rint(saturate(array)*255).astype("uint8"))
    maps = {"BC":rgb(pixels[:,:,:3]),"N":rgb(normal*.5+.5),"ORM":rgb(pixels[:,:,3:6]),
            "Wear":wear_image(pixels[:,:,7:])}
    files = {}
    for tag,image in maps.items():
        path = folder/f"T_{m['stem']}_{tag}.png"
        image.save(path)
        files[tag] = dict(file=path.name,size=image.width,sha256=digest(path))
    return files

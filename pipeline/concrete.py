"""Material pass over the existing scan and the HIGH -> LOW Cycles transfer."""
import numpy as np
from PIL import Image

from blender.geometry import topology
from pipeline import decals, finish, texture
from pipeline.decals import ramp
from pipeline.texture import noise3, saturate


def fields_for_block(low, size):
    """Use exactly the UVs and vertex positions of the fitted LOW, without a new FBX."""
    vertices, triangles, coords, _ = topology((1.8,.45,.65),low["step"],.012,profile=low["profile"])
    points, faces = np.asarray(vertices),np.asarray(triangles)
    uv = np.asarray(coords).reshape(-1,3,2)
    a,b,c = points[faces].transpose(1,0,2)
    normals = np.zeros_like(points)
    for indices in faces.T:
        np.add.at(normals,indices,np.cross(b-a,c-a))
    normals /= np.maximum(1.e-10,np.linalg.norm(normals,axis=1,keepdims=True))
    # The six main islands and the two lifting eyes are isolated by gutters.
    u,v = uv.mean(axis=1).T*2.387-.026
    lug = (u>1.82)&(v>1.38)
    charts = np.where(u>1.82,4+(v>.67).astype(int),np.searchsorted((.6725,1.3675,1.8625),v)).astype(int)
    charts[lug] = 6+(v[lug]>1.69).astype(int)
    data = dict(points=points,faces=faces,uv=uv,ids=charts,material=lug.astype(int),
                normals=normals,ao=np.ones(len(points)),curvature=np.zeros(len(points)))
    return texture.rasterize(data,size)


def shade(data,color,roughness,ao,profile,settings,steel,table,counts):
    p,normal = data[:,:3],data[:,3:6]
    normal /= np.maximum(np.linalg.norm(normal,axis=1,keepdims=True),.001)
    x,y,z = p.T
    part = data[:,8]
    eyes = part==1
    w = settings["weathering"]
    a,b,n,f = [noise3(p,k,table) for k in (4.8,28,130,395)]
    flow = noise3(p*[1,1,.083],54,table)
    h = saturate(z/profile["height"])
    # The weather front is uneven at foot height. Water carries oxide from the eyes.
    damp = (1-ramp(z+.07*(b-.5)+.03*(f-.5),.008,.16+.10*a))*w
    rain = ramp(flow+.20*(n-.5),.50,.90)*ramp(h,.08,.54)*w
    anchor = abs(abs(x)-profile["handle"]+.011*(b-.5))
    runoff = np.exp(-(anchor/.046)**2)*ramp(h,.34,.95)*(.12+.88*flow)*w
    runoff *= ramp(abs(y),.025,.075)
    # Different aggregate sizes share a shallow recess. Fresh aggregate is less porous.
    pit = 1-ramp(.55*f+.34*n+.11*b,.185,.294)
    stone = ramp(.59*n+.41*f,.69,.84)
    edge = np.maximum(abs(x)/.90,abs(y)/.225)
    chips = ramp(edge+.06*(a-.5),.948,1.02)*ramp(b+.33*(n-.5),.57,.82)*w
    dust = ramp(normal[:,2],.54,.99)*(.1+.42*a)*w
    cavity = (1-ao)*w
    base = color.astype(np.float32)
    rgb = base*[.86,.88,.92]+(14*(a-.5)+36*(f-.5)+19*(n-.5))[:,None]
    rgb *= (1-.27*damp-.105*rain-.40*pit+.19*stone-.22*chips)[:,None]
    rgb += (damp*8)[:,None]*[1,.76,0]
    rgb += (np.array([133,65,28])-rgb)*runoff[:,None]
    rgb += (np.array([193,188,171])-rgb)*dust[:,None]
    rough = np.clip(roughness+.15*(n-.5)+.20*(f-.5)-.20*damp-.12*stone+
                    .08*pit+.03*rain+.07*chips,.39,.985)
    bump = .00135*(f-.5)+.00125*(n-.5)-.00145*pit+.0007*stone-.0023*chips
    # Keep rust insulating. Only bright contact scars on steel conduct.
    bare = eyes & (h>=1) & (n+.43*(f-.5)>.636) & steel
    metal = bare.astype(np.float32)
    rust = (eyes & ~bare).astype(np.float32)
    rgb[eyes] = np.array([139,70,37])*(.53+.78*f[eyes,None])
    rgb[bare] = np.array([178,173,165])*(.79+.31*f[bare,None])
    rough[eyes] = .66+.27*b[eyes]
    rough[bare] = .29+.13*f[bare]
    bump[eyes] = .00053*(f[eyes]-.5)-.00032*bare[eyes]
    masks = decals.apply(settings["decals"],p,normal,part,profile["height"],n,f,rgb,rough,metal,bump,rust)
    counts += (masks>0).sum(axis=0)
    return np.column_stack((saturate(rgb/255),ao,rough,metal,bump,damp,dust,cavity,chips,rust,
                            masks.max(axis=1,initial=0)))


def bake(work,surface,low,margin):
    size = surface["resolution"]
    settings = surface["detail"]
    # Initialise the maps from validated Cycles outputs every time, never from a previous detail pass.
    finish.geometry_maps(work,size)
    for name in ("BaseColor","Roughness"):
        finish.normalize(work,size,name)
    def read(name):
        with Image.open(work/"textures/baked"/(name+".png")) as im:
            return np.array(im)
    base,rough,ao = read("BaseColor"),read("Roughness"),read("AO")
    fields = fields_for_block(low,size)
    valid = fields[:,:,9]>0
    values = np.zeros((size,size,13),dtype=np.float32)
    counts = np.zeros(len(settings["decals"]),np.int64)
    table = np.random.default_rng(settings["seed"]).random((64,64,64),dtype=np.float32)
    for start in range(0,size,96):
        s = slice(start,start+96)
        mask = valid[s]
        values[s][mask] = shade(fields[s][mask],base[s][mask],rough[s][mask].astype(np.float32)/255,
                                ao[s][mask].astype(np.float32)/255,low["profile"],settings,
                                surface["metallic"]=="mask",table,counts)
    texture.save_maps(work,values,fields,margin,settings,counts,base=read("NormalGL"))

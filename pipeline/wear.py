"""Evaluate the material on the fitted surface in object space and bake into the UV atlas."""
import numpy as np

from pipeline import decals
from pipeline.decals import ramp
from pipeline.jobs import write_json
from pipeline.texture import MAPS, MASKS, noise3, rasterize, saturate, save_maps


def wear_masks(height, up, ao, curvature, noise, controls):
    return {
        "bottom":(1-height)**2*noise*controls["bottom"],
        "dust":saturate(up)**4*noise*controls["dust"],
        "crevices":(1-ao)*noise*controls["crevices"],
        "chips":saturate(curvature)*noise*controls["chips"],
    }


def mix(rgb, pigment, weight):
    return rgb+(np.asarray(pigment)-rgb)*weight[:,None]


def paint(color,n):
    return np.broadcast_to(np.array(color,dtype=np.float32),(len(n),3)).copy()


def film(pos,part,h,layers,weather):
    x,y,z = pos.T
    a,b,n,f,grain = layers
    theta = np.arctan2(y,x)
    # Stress whitens stretched film beside the sharper creases. The cord uses a braid instead.
    folds = 34*theta+15*h+1.68*b+np.sin(9*theta+7*h)
    shear = np.sin(folds)*.5+.5
    crease = (1-abs(np.sin((58/34)*folds+.7*a)))**7
    cord = part==1
    abrasion = np.exp(-((x-.071)/.091)**2-((z-.24)/.066)**2)*ramp(y,.06,.12)
    scrape = ramp(np.sin(510*z+89*x+7*n)+.7*f,.99,1.56)
    rub = weather*(abrasion*(.34+.63*scrape)+.57*ramp(b+.37*n,.75,1.08)*shear)
    rgb = paint([27,32,39],x)*(.67+.48*b+.26*shear+.24*(f-.5))[:,None]
    rgb = mix(rgb,[125,135,138],rub*.80)
    rgb = mix(rgb,[86,94,105],crease*(.095+.23*grain))
    # Dust and dry spatter, confined to the base and to projecting folds.
    fleck = ramp(grain*.51+f*.32+n*.17,.68,.82)
    soil = weather*(1-ramp(z+.08*a,0,.26))*fleck
    rgb = mix(rgb,[159,135,99],soil)
    rough = .18+.14*n+.09*shear+.15*crease+.30*rub+.39*soil
    bump = .00086*crease+.00020*n+.00011*grain+.00036*soil+.00026*scrape*abrasion
    braid = .5+.5*np.cos(64*theta+252*z)
    rgb[cord] = np.array([202,164,99])*(.63+.42*braid[cord,None])
    rough[cord] = .57+.23*f[cord]
    bump[cord] = .00058*braid[cord]+.00028*f[cord]
    return rgb,rough,bump


def rubber(pos,ao,height,layers,weather):
    x,y,z = pos.T
    a,b,n,f,grain = layers
    radius = np.hypot(x,z-height/2)
    theta = np.arctan2(z-height/2,x)
    # Scaled to the reference diameter. The channels collect soil, the crowns polish.
    r = radius*.67/height
    tread = ramp(r,.311,.322)
    angle = 56*theta-17*abs(y)+.82*np.sign(y)*np.sin(76*y)
    cut = (1-ramp(abs(np.sin(angle)),.12,.29))*tread
    grooves = (1-ramp(abs(abs(y)-.018),.002,.005))+(1-ramp(abs(abs(y)-.053),.002,.005))
    pocket = saturate(cut+grooves*tread)
    ribs = ramp(np.sin(r*1340),.0,.72)*(r>.286)*(r<.300)
    marks = (np.cos(92*theta)>.1)&(r>.226)&(r<.239)&(np.sin(4*theta)>.28)
    scuff = np.exp(-((theta+.64)/.56)**2)*ramp(r+.012*n,.258,.304)*(1-tread)
    rub = weather*scuff*ramp(.36*f+.18*n+.46*grain,.32,.82)
    crown = tread*(1-pocket)
    mud = weather*pocket*ramp(a*.56+.24*b+.2*grain,.33,.79)
    rgb = paint([36,38,38],x)*(.68+.56*a+.28*(grain-.5)+.22*f-.32*cut+.08*ribs)[:,None]
    rgb = mix(rgb,[114,104,82],saturate(.91*rub+.75*mud))
    rough = .67+.14*n-.19*crown+.1*cut+.17*mud+.13*rub+.09*(grain-.5)
    bump = -.00175*cut+.00052*ribs+.00066*marks+.00039*(grain-.5)+.00035*n+.0006*mud
    return rgb,rough,bump,ao*(1-.38*cut)


def fabric(pos,normal,part,h,layers,tile,weather):
    x,y,z = pos.T
    a,b,n,f,grain = layers
    # Soft triplanar blending prevents sudden flips at the rounded seams.
    weights = normal**6
    weights /= np.maximum(weights.sum(axis=1,keepdims=True),.001)
    def weave(u,v):
        warp = 2*np.pi*(u+.0011*n)*112/tile
        weft = 2*np.pi*(v+.0012*b)*106/tile
        return np.cos(warp)*np.sin(weft)+.33*np.sin(.52*(warp+weft))
    thread = sum(weights[:,i]*weave(u,v) for i,(u,v) in enumerate(((y,z),(x,z),(x,y))))
    welt,wood = (part==1)|(part==3),part==2
    seat = ramp(normal[:,2],.54,.9)*ramp(z,.34,.43)*(1-ramp(z,.52,.56))
    knees = np.exp(-((abs(x)-.362)/.259)**4-((y+.22)/.17)**2)
    elbows = np.exp(-((abs(x)-.82)/.116)**2-((y+.17)/.23)**2)*ramp(z,.52,.62)*ramp(normal[:,2],-.2,.55)
    polished = saturate((seat*knees+.92*elbows)*(.41+.64*a+.18*f))*weather
    fade = ramp(h,.41,.96)*(.08+.27*a)
    fiber = ramp(.64*grain+.36*f,.66,.875)
    fleck = .84+.22*b+.26*(f-.5)+.093*thread
    rgb = paint([121,115,77],x)*fleck[:,None]
    rgb = mix(rgb,[86,60,37],ramp(.64-.67*b-.33*a,.32,.56)*.58*weather)
    rgb = mix(rgb,[184,162,112],saturate(.58*polished+fade+.46*fiber))
    rgb = mix(rgb,[76,64,43],welt*.82)
    rough = .77+.12*n-.24*polished+.06*thread+.07*fiber
    bump = .00069*thread+.00037*f+.00069*b+.00083*fiber
    grainline = np.sin(324*x+42*y+9*n)
    rgb[wood] = np.array([78,48,29])*(.95+.19*grainline[wood,None])
    rough[wood] = .49+.22*n[wood]
    bump[wood] = .00024*grainline[wood]
    return rgb,rough,bump


def steel(pos,part,h,layers,weather,wear,table):
    x,y,z = pos.T
    a,b,n,f,grain = layers
    chips = wear["chips"]
    # Oxide follows the rolled rim, welded seams and the runners. Scrapes on exposed
    # steel show the substrate, while runs below them stain the remaining paint.
    streak = noise3(pos*np.array([1,1,.065]),48,table)
    seam = np.exp(-(np.minimum(abs(abs(x)-.335),abs(x))/.032)**2)*(abs(y)>.26)
    runs = ramp(.6*streak+.17*b+.23*n,.48,.78)*ramp(h,.16,.79)*weather
    contact = ramp(abs(x),.45,.63)*(part==2)
    foot = (part==2)*(1-ramp(z,.08,.14))
    rust_line = ramp(h,.71,.918)*(1-ramp(h,.92,.961))
    flank = ramp(abs(x),.37,.48)*(1-ramp(abs(y),.17,.33))
    streaks = np.sin(290*z+12*y+5*b+3*f)
    scratches = flank*np.exp(-((z-.53)/.15)**2)*ramp(streaks+.5*grain,1.05,1.44)*weather
    corrosion = (.49*n+.24*b+.16*f+.11*a+.52*chips+.25*wear["bottom"]+.08*seam+
                 .08*runs+.14*contact+.14*foot+.09*rust_line*weather)
    broken = (corrosion>.808)|(chips>.51)|(scratches>.42)
    metal = broken&(((corrosion<.876)&(grain>.42))|(scratches>.42)|(contact*grain>.57))
    # Fully covered fragments of metal must not remain conductive under opaque dirt.
    metal &= (wear["bottom"]+.65*wear["dust"]<.4)
    rust = (broken & ~metal).astype(np.float32)
    rgb = mix(paint([50,119,107],n),[31,79,71],saturate(.31*(part==1)+.57*(1-streak)))
    rgb *= (.73+.53*a+.29*(grain-.5))[:,None]
    rgb = mix(rgb,[163,78,33],saturate((corrosion-.663)*6)*.83)
    rgb = mix(rgb,[132,65,33],saturate(runs*(.55+.33*rust_line)))
    rgb = mix(rgb,paint([151,68,31],n)*(.45+.87*f)[:,None],rust)
    rgb = mix(rgb,paint([179,179,174],n)*(.84+.26*f)[:,None],metal)
    rough = .33+.21*n+.14*b+.14*runs+.09*grain
    rough = np.where(metal,.24+.17*f,np.where(rust>0,.73+.18*grain,rough))
    bump = .00043*grain+.00034*f+.00068*a-.0016*broken+.00092*rust*f-.0011*scratches
    return rgb,rough,bump,metal.astype(np.float32),rust


def surface(profile, data, height, controls, table, tile, settings, detail_table, counts):
    pos,normal = data[:,:3],data[:,3:6]
    normal = normal/np.maximum(np.linalg.norm(normal,axis=1,keepdims=True),.001)
    ao,curv,part = data[:,6:9].T
    h = saturate(pos[:,2]/height)
    a,b,n,f = [noise3(pos,scale/tile,table) for scale in (4.6,17,68,256)]
    coarse = .48*a+.32*b+.20*n
    noise = saturate(.10+.9*coarse+.4*(f-.5))
    wear = wear_masks(h,normal[:,2],ao,curv,noise,controls)
    dust,dirt,crevice = wear["dust"],wear["bottom"],wear["crevices"]
    metal = np.zeros_like(ao)
    rust = np.zeros_like(ao)
    grain = noise3(pos,{"sofa":168,"container":199,"bag":532,"tire":415}[profile]/tile,detail_table)
    layers = a,b,n,f,grain
    weather = settings["weathering"]
    if profile=="bag":
        rgb,rough,bump = film(pos,part,h,layers,weather)
    elif profile=="tire":
        rgb,rough,bump,ao = rubber(pos,ao,height,layers,weather)
    elif profile=="sofa":
        rgb,rough,bump = fabric(pos,normal,part,h,layers,tile,weather)
    else:
        rgb,rough,bump,metal,rust = steel(pos,part,h,layers,weather,wear,detail_table)
    # Exposed, recently polished spots show clean metal beneath the dirt.
    soil = 1-metal
    rgb = mix(rgb,[108,79,51],dirt*.79*soil)
    rgb = mix(rgb,[181,166,135],dust*.58*soil)
    rgb *= (1-.67*crevice*soil)[:,None]
    rough = np.clip(rough+(.21*dirt+.17*dust+.06*crevice)*soil,.13,.98)
    masks = decals.apply(settings["decals"],pos,normal,part,height,n,grain,rgb,rough,metal,bump,rust)
    counts += (masks>0).sum(axis=0)
    return np.column_stack((saturate(rgb/255),ao,rough,metal,bump,*wear.values(),rust,
                            masks.max(axis=1,initial=0)))


def bake(out,m):
    s = m["surface"]
    size = s["resolution"]
    profile = m["mesh"]["profile"]
    wear = s["wear"]
    settings = s.get("detail",dict(seed=wear["seed"],relief=1.,weathering=1.,decals=[]))
    counts = np.zeros(len(settings["decals"]),np.int64)
    def table(seed):
        return np.random.default_rng(seed).random((64,64,64),dtype=np.float32)
    base_noise,detail_noise = table(wear["seed"]),table(settings["seed"])
    with np.load(out/"meshes/fields.npz",allow_pickle=False) as data:
        fields = rasterize(data,size)
        density = float(data["density"])*size
    valid = fields[:,:,9]>0
    values = np.zeros((size,size,13),dtype=np.float32)
    for start in range(0,size,96):
        band = slice(start,start+96)
        values[band][valid[band]] = surface(profile,fields[band][valid[band]],m["mesh"]["dimensions_cm"][2]/100,
                                            wear,base_noise,s["tile_size_m"],settings,detail_noise,counts)
    stats = dict(coverage=float(valid.mean()),density_px_m=density,wear=wear,classes={})
    if valid.mean()<.14:
        raise ValueError(f"Unexpected UV coverage {stats}")
    if profile=="container":
        steel_count = int(np.count_nonzero(values[:,:,5][valid]))
        rust = int(np.count_nonzero(values[:,:,11][valid]))
        cover = int(np.count_nonzero(values[:,:,12][valid]>.5))
        stats["classes"] = dict(steel=steel_count,rust=rust,decals=cover,paint=int(valid.sum())-rust-steel_count-cover)
        if min(stats["classes"][key] for key in ("steel","rust","paint"))<=0:
            raise ValueError("Metallic distinction lost")
    for k,i in (("AO",3),("roughness",4),("metallic",5)):
        v = values[:,:,i][valid]
        stats[k] = dict(min=float(v.min()),mean=float(v.mean()),max=float(v.max()))
    margin = min(int(.004*size),s["bake_margin_px"])
    stats["margin_px"]=margin
    save_maps(out,values,fields,margin,settings,counts)
    write_json(out/"reports/textures.json",stats)

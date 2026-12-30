"""Local projections in metres. Only UV0 bakes sample these shapes, never the runtime shader."""
import math

import numpy as np


# Unit cap height, baseline at y=0. Strokes stay independent of OS fonts and DPI.
GLYPHS = {
    "0": (((.24,0),(.76,0),(1,.16),(1,.84),(.76,1),(.24,1),(0,.84),(0,.16),(.24,0)),),
    "1": (((.12,.8),(.55,1),(.55,0)),((.1,0),(1,0))),
    "2": (((0,.78),(0,.87),(.21,1),(.79,1),(1,.87),(1,.66),(0,.12),(0,0),(1,0)),),
    "3": (((0,.88),(.2,1),(.79,1),(1,.86),(1,.65),(.78,.51),(.36,.51)),
          ((.78,.51),(1,.37),(1,.14),(.79,0),(.22,0),(0,.14))),
    "4": (((.75,0),(.75,1),(.67,1),(0,.37),(0,.29),(1,.29)),),
    "5": (((1,1),(0,1),(0,.54),(.79,.54),(1,.39),(1,.14),(.79,0),(.21,0),(0,.14)),),
    "6": (((.91,.93),(.8,1),(.48,1),(0,.62),(0,.16),(.21,0),(.79,0),(1,.16),
           (1,.4),(.77,.54),(0,.54)),),
    "7": (((0,.83),(0,1),(1,1),(.26,0)),),
    "8": (((.24,.51),(0,.64),(0,.85),(.24,1),(.76,1),(1,.85),(1,.64),(.76,.51),
           (.24,.51),(0,.38),(0,.15),(.24,0),(.76,0),(1,.15),(1,.38),(.76,.51)),),
    "9": (((.09,.07),(.2,0),(.52,0),(1,.38),(1,.84),(.79,1),(.21,1),(0,.84),(0,.6),
           (.23,.46),(1,.46)),),
    "Б": (((1,1),(0,1),(0,0),(.77,0),(1,.15),(1,.42),(.77,.55),(0,.55)),),
    "R": (((0,0),(0,1),(.75,1),(1,.86),(1,.6),(.75,.49),(0,.49)),((.51,.49),(1,0))),
    "-": (((.12,.48),(.88,.48)),),
    "/": (((0,0),(1,1)),),
    " ": (),
}
KINDS = {"hazard","stencil","sidewall","chalk","paper","patch","ring","tape"}
PLANES = {"+y","-y","+x","-x","+z","ring+y","ring-y"}


def validate(settings, profile):
    def number(x, low, high):
        return type(x) in (float,int) and math.isfinite(x) and low<=x<=high
    if not isinstance(settings,dict) or set(settings)!={"seed","weathering","relief","decals"}:
        raise ValueError("Expected detail seed, weathering, relief and decals")
    if type(settings["seed"])!=int or not 0<=settings["seed"]<2**32:
        raise ValueError("Invalid surface.detail.seed")
    if not number(settings["weathering"],0,1) or not number(settings["relief"],0,2):
        raise ValueError("Expected weathering 0..1 and relief 0..2")
    layers = settings["decals"]
    if not isinstance(layers,list) or len(layers)>32:
        raise ValueError("Expected a list of up to 32 decal layers")
    for item in layers:
        required = {"kind","plane","center_cm","size_cm","angle_deg","opacity"}
        if (not isinstance(item,dict) or not required<=item.keys() or
                item.keys()-required-{"text","depth_cm"}):
            raise ValueError("Invalid decal fields")
        kind,plane = item["kind"],item["plane"]
        if not isinstance(kind,str) or not isinstance(plane,str) or kind not in KINDS or plane not in PLANES:
            raise ValueError("Unknown decal or projection")
        if (plane.startswith("ring") or kind=="sidewall") and profile!="tire":
            raise ValueError("Radial lettering requires a tire")
        if not number(item["angle_deg"],-360,360) or not number(item["opacity"],0,1):
            raise ValueError("Invalid angle or opacity")
        for key,lower in (("center_cm",-500),("size_cm",.3)):
            pair = item[key]
            if not isinstance(pair,list) or len(pair)!=2 or not all(number(v,lower,500) for v in pair):
                raise ValueError("Invalid decal dimensions")
        if "depth_cm" in item:
            limits = item["depth_cm"]
            if (not isinstance(limits,list) or len(limits)!=2 or
                    not all(number(v,-500,500) for v in limits) or limits[0]>=limits[1]):
                raise ValueError("Invalid decal depth interval")
        label = item.get("text")
        if kind in ("stencil","sidewall"):
            if not isinstance(label,str) or not label.strip() or len(label)>16 or any(c not in GLYPHS for c in label):
                raise ValueError("Invalid characters in decal text")
        elif label is not None:
            raise ValueError("Only stencil and sidewall support text")


def ramp(x, low, high):
    t = np.clip((x-low)/(high-low),0,1)
    return t*t*(3-2*t)


def lettering(u,v,text,stencil):
    """Normalised rectangle [-.5,.5]². Stroke distance in units of cap height."""
    x = (u+.5)*len(text)
    y = (v+.5)*1.24-.12
    d = np.full_like(u,2.)
    for i,c in enumerate(text):
        # Use the same width around each stroke regardless of its direction.
        px = (x-i-.19)*.92
        for line in GLYPHS[c]:
            for (a,b),(p,q) in zip(line,line[1:]):
                dx,dy=(p-a)*.57,q-b
                rx,ry=px-a*.57,y-b
                t = np.clip((rx*dx+ry*dy)/(dx*dx+dy*dy),0.,1.)
                d = np.minimum(d,(rx-dx*t)**2+(ry-dy*t)**2)
    if stencil:
        bridges = ramp(abs(x%1-.5),.024,.046)
        for i,c in enumerate(text):
            if c=="1":
                bridges = np.where((x>=i)&(x<i+1),ramp(abs(y-.42),.023,.043),bridges)
        return (1-ramp(np.sqrt(d),.076,.105))*bridges
    return 1-ramp(np.sqrt(d),.054,.097)


def project(position,normal,plane,height,depth_cm=None):
    """Local U runs to the viewer's right after Blender -> UE conversion."""
    x,y,z = position.T
    nx,ny,nz = normal.T
    sign = 1 if "+" in plane else -1
    axis = position[:,"xyz".index(plane[-1])]
    if depth_cm is not None:
        in_range = (axis>=depth_cm[0]*.01)&(axis<=depth_cm[1]*.01)
    else:
        in_range = sign*axis>0
    if plane.startswith("ring"):
        u = np.arctan2(-sign*x,z-height/2)*height*.4
        v = np.hypot(x,z-height/2)
        return u,v,in_range&(sign*ny>.48)
    if plane=="+z":
        return x,y,in_range&(nz>.62)
    if plane.endswith("x"):
        return sign*y,z,in_range&(sign*nx>.65)
    return -sign*x,z,in_range&(sign*ny>.58)


def pattern(layer,u,v,n,f):
    """Coverage, sRGB pigment, linear roughness and height difference in millimetres."""
    kind=layer["kind"]
    grain = .72*n+.28*f
    torn = ramp(grain,.22,.52)
    edge = .5-np.maximum(abs(u),abs(v))
    if kind=="hazard":
        stripe = np.sin(2*np.pi*(u*2.6-v*.49))
        white = ramp(stripe,-.04,.04)
        paint = np.array([161,47,28])+white[:,None]*[65,171,166]
        mask = ramp(edge+.06*(grain-.55),0,.022)*ramp(grain,.34,.58)
        return mask,paint,.47+.19*n,.58
    if kind=="stencil":
        ink = lettering(u,v,layer["text"],True)
        return ink*ramp(grain,.21,.53),[39,44,43],.64,.34
    if kind=="sidewall":
        letters=lettering(u,v,layer["text"],False)
        return letters,[67,65,58],.55,1.35
    if kind=="chalk":
        line = np.minimum(abs(u+.72*v+.025*np.sin(10*v)),abs(u-.83*v-.02))
        return (1-ramp(line,.05,.11))*ramp(edge,0,.1)*torn,[219,174,76],.92,.17
    if kind=="paper":
        # Distressed municipal notice. The lower edge splits into tear-off tabs.
        tabs = (u+.5)*10
        missing = (np.sin(np.floor(tabs)*14.8)>.25)&(v<-.28)
        slit = (abs(tabs-np.round(tabs))<.055)&(v<-.275)
        hole = (u+v*1.1>.62+.25*(grain-.5))|(u-.6*v<-.59+.24*(grain-.5))
        mask = ramp(edge+.11*(grain-.5),-.01,.015)*(~(hole|slit|missing))*ramp(grain,.12,.33)
        header = (v>.28)&(v<.435)&(abs(u)<.43)
        rule = (abs(v+.255)<.012)&(abs(u)<.43)
        print_line = (v>-.20)&(v<.21)&(abs(u)<.37+.05*np.sin(np.floor(v*15)*7.))
        print_line &= (v*15%1<.37)
        print_line |= (v<-.33)&(v>-.455)&(tabs%1>.28)&(tabs%1<.59)
        paper = np.where((header|rule)[:,None],[142,55,33],
                         np.where(print_line[:,None],[79,76,62],[218,205,169]))
        return mask,paper*(.83+.24*n[:,None]),.85,.85+.4*(1-torn)
    if kind=="patch":
        # Hand-sewn faded canvas with frayed borders and offset running stitches.
        u,v = u+.012*np.sin(14*v)+.012*(f-.5),v+.017*np.sin(11*u)
        edge = .48-np.maximum(abs(u),abs(v))
        stitch = (abs(edge-.049)<.022)&(np.sin((u+v)*74+1.5*n)>-.2)
        fray = ramp(edge+.052*(grain-.5),-.017,.018)
        thread = np.cos(94*u+2*f)*np.sin(79*v)
        base = np.array([95,87,64])*(.78+.36*n+.12*thread)[:,None]
        return fray,np.where(stitch[:,None],[221,200,147],base),.89,1.65+.95*stitch+.24*thread
    if kind=="ring":
        radius = np.hypot(u,v)+.025*(n-.5)
        ring = 1-ramp(abs(radius-.414),.013,.051)
        return (.18+.82*ring)*(radius<.47)*torn,[72,43,23],.69,-.23
    # Ragged adhesive tape with crosswise wrinkles, including a lifted corner.
    fold = np.sin(107*u+7*v+2*n)
    mask = ramp(.485-abs(u)+.12*(n-.5),-.012,.012)*ramp(.471-abs(v)+.08*(f-.5),0,.03)
    mask *= (u-.17*v<.44)&(u+v*.14>-.46)
    color = np.array([156,139,102])*(.75+.3*n+.08*fold)[:,None]
    return mask,color,.44+.1*f,.29+.11*fold


def apply(layers,position,normal,part,height,n,f,rgb,rough,metal,bump,rust):
    """Clip each projection to its intended shell. Layer order is manifest order."""
    masks = np.zeros((len(part),len(layers)),dtype=np.float32)
    for i,layer in enumerate(layers):
        if not layer["opacity"]:
            continue
        x,y,visible = project(position,normal,layer["plane"],height,layer.get("depth_cm"))
        x,y = x-layer["center_cm"][0]*.01,y-layer["center_cm"][1]*.01
        theta = math.radians(layer["angle_deg"])
        c,s = math.cos(theta),math.sin(theta)
        u = (x*c+y*s)*100/layer["size_cm"][0]
        v = (y*c-x*s)*100/layer["size_cm"][1]
        hit = visible & (part==0) & (abs(u)<.54) & (abs(v)<.54)
        if not hit.any():
            continue
        mask,pigment,r,mm = pattern(layer,u[hit],v[hit],n[hit],f[hit])
        w = np.clip(mask*layer["opacity"],0,1)
        masks[hit,i] = w
        rgb[hit] += (pigment-rgb[hit])*w[:,None]
        rough[hit] += (r-rough[hit])*w
        bump[hit] += .001*mm*w
        covered = masks[:,i]>.5
        metal[covered] = 0
        rust[covered] = 0
    return masks

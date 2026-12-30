"""Measure the generated road barrier along its principal planes, in metres."""
from statistics import median


def support_outline(hit):
    """Measure the lower silhouette if the generated shell has no underside."""
    def side(x, z, sign):
        y = hit((x,sign,z),(0,-sign,0),1)
        return y is not None and sign*y>.17

    # A legitimate barrier needs both sides and two feet. Never invent supports.
    heights = []
    for sign in (-1,1):
        for x in (-.4,-.2,0,.2,.4):
            for mm in range(0,131,2):
                if side(x,mm/1000,sign):
                    heights.append(mm/1000)
                    break
    if len(heights)<8 or not .04<median(heights)<.12:
        raise ValueError(f"Unclear lower silhouette: {heights}")
    clearance = median(heights)
    feet = []
    for sign in (-1,1):
        for end in (-1,1):
            # Reject isolated protrusions and a continuous plinth.
            if not all(side(end*x,clearance/2,sign) for x in (.69,.77,.83)):
                raise ValueError("Missing or irregular support in side silhouette")
            for mm in range(400,681,2):
                if all(side(end*(mm+i)/1000,clearance/2,sign) for i in (0,4,8)):
                    feet.append(mm/1000)
                    break
    if len(feet)!=4 or min(feet)<=.5 or max(feet)>=.65 or max(feet)-min(feet)>.05:
        raise ValueError(f"Asymmetric or missing support pair: {feet}")
    return {"heights":heights,"feet":feet}


def measure(obj):
    import bpy
    from mathutils.bvhtree import BVHTree
    tree = BVHTree.FromObject(obj,bpy.context.evaluated_depsgraph_get())
    def hit(src,dir,idx):
        pt = tree.ray_cast(src,dir,3)[0]
        return round(pt[idx],5) if pt else None
    result = {
        "halfwidth":[(z,hit((.2,1,z),(0,-1,0),1)) for z in [0.03,.10,.15,.2,.22,.24,.25,.26,.27,.3,.35,.4,.45,.5,.55,.56,.57,.58,.59,.6]],
        "top_z":[(i/100,hit((i/100,0,1),(0,0,-1),2)) for i in [0,2,4,6,8,15,32,49,50,51,52,53,54,55,56,70,88]],
        "bottom_z":[(x,hit((x,0,-1),(0,0,1),2)) for x in [-.84,-.63,-.58,-.54,-.48,0,.49,.5,.51,.52,.53,.54,.55,.56,.57,.58,.59,.6,.7,.84]],
        "handle_x":[(i/100,hit((1,i/100,.621),(-1,0,0),0)) for i in range(-9,10)],
    }
    bottom = dict(result["bottom_z"])
    if any(bottom[x] is None or bottom[x]>.13 for x in (-.48,0,.49)):
        result["side_outline"] = support_outline(hit)
    return result


def fit(measurements):
    """Fit the photographed profile, refusing a different orientation or missing supports."""
    top = dict(measurements["top_z"])
    bottom = dict(measurements["bottom_z"])
    half = dict(measurements["halfwidth"])
    height = median(top[x] for x in (.15,.32,.49,.7))
    recess = height - top[0]
    if "side_outline" in measurements:
        clearance = median(measurements["side_outline"]["heights"])
        foot = median(measurements["side_outline"]["feet"])
    else:
        clearance = median(bottom[x] for x in (-.48,0,.49))
        foot = min((x for x in bottom if x > .49 and bottom[x] is not None),
                   key=lambda x:abs(bottom[x]-clearance/2))
    top_half = half[.57]
    lower = half[.15]
    slope = (half[.27]-half[.55])/.28
    knee = .27 - (lower-half[.27])/slope
    handle = max(top, key=lambda x:top[x] or -1)
    if not (.54<height<.62 and .015<recess<.065 and .04<clearance<.12 and .5<foot<.65
            and .05<top_half<.16 and .14<knee<.28 and .4<handle<.65):
        raise ValueError(f"Unexpected barrier measurements, inspect RAW: {measurements}")
    return dict(height=height, recess=recess, clearance=clearance, foot=foot,
                top_half=top_half, knee=knee, handle=handle)

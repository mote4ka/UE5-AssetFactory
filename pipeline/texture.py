"""Evaluate the material on the fitted surface in object space and bake into the UV atlas."""
import numpy as np
from PIL import Image

from pipeline.jobs import write_json

MASKS = ("bottom","dust","crevices","chips")
MAPS = ("BaseColor","NormalGL","AO","Roughness","Metallic")


def saturate(x):
    return np.clip(x,0.,1.)


def noise3(points, scale, table):
    """Trilinear value noise with the same phase on both sides of UV seams."""
    xyz = points*scale
    lower = np.floor(xyz).astype(np.int32)
    frac = xyz-lower
    frac = frac*frac*(3-2*frac)
    x,y,z = lower.T
    a,b,c = frac.T
    def layer(k):
        def row(j):
            left=table[x%64,j%64,k%64]
            return left+a*(table[(x+1)%64,j%64,k%64]-left)
        return row(y)*(1-b)+row(y+1)*b
    return (layer(z)*(1-c)+layer(z+1)*c).astype(np.float32)


def rasterize(data, size):
    """Sample triangles at pixel centres. The charts are disjoint by construction."""
    faces,uv = data["faces"],data["uv"]
    result = np.zeros((size,size,10),dtype=np.float32)
    inputs = np.column_stack((data["points"],data["normals"],data["ao"],data["curvature"])).astype(np.float32)
    coords=uv*[size,-size]+[-.5,size-.5]
    for tri,(a,b,c),mat,chart in zip(faces,coords,data["material"],data["ids"]):
        x0,y0 = np.ceil(np.minimum(np.minimum(a,b),c)).astype(int)
        x1,y1 = np.floor(np.maximum(np.maximum(a,b),c)).astype(int)+1
        if x1<=x0 or y1<=y0:
            continue
        x,y = np.arange(x0,x1)[None,:]-a[0],np.arange(y0,y1)[:,None]-a[1]
        u,v = b-a,c-a
        det = u[0]*v[1]-u[1]*v[0]
        s = (v[1]*x-v[0]*y)/det
        t = (u[0]*y-u[1]*x)/det
        rows,cols=np.nonzero((s>=-1.e-6)&(t>=-1.e-6)&(s+t<=1.000001))
        p,q,r = inputs[tri]
        result[rows+y0,cols+x0,:8] = p+s[rows,cols,None]*(q-p)+t[rows,cols,None]*(r-p)
        result[rows+y0,cols+x0,8:] = mat,chart+1
    return result


def extend(image, valid, margin):
    """Nearest-neighbour propagation for the gutter around each island."""
    for _ in range(margin):
        prev = valid.copy()
        for axis,delta in ((0,-1),(0,1),(1,-1),(1,1)):
            dst = [slice(None),slice(None)]
            src = dst.copy()
            dst[axis],src[axis] = (slice(1,None),slice(None,-1)) if delta>0 else (slice(None,-1),slice(1,None))
            dst,src = tuple(dst),tuple(src)
            mask = prev[src] & ~valid[dst]
            valid[dst][mask] = True
            image[dst][mask] = image[src][mask]


def slope(values,fields,axis):
    """Height slope per metre, with one-sided differences at UV chart boundaries."""
    # Do not let an adjacent island or the blank margin change a tangent normal.
    dist = np.zeros_like(values)
    delta = np.zeros_like(values)
    left,right = (np.s_[:,:-1],np.s_[:,1:]) if axis==1 else (np.s_[:-1],np.s_[1:])
    for row in range(0,len(values),128):
        span = slice(row,row+128+(axis==0))
        v = values[span]
        p = fields[span]
        same = (p[left][:,:,9]==p[right][:,:,9]) & (p[left][:,:,9]>0)
        step = np.linalg.norm(p[right][:,:,:3]-p[left][:,:,:3],axis=2)
        same &= step>1e-6
        for s in (left,right):
            delta[span][s] += (v[right]-v[left])*same
            dist[span][s] += step*same
    return delta/np.maximum(dist,1e-6)


def reorient(base,detail):
    """RNM on unit tangent vectors. Unreal BC5 expects the upper hemisphere."""
    t = base+np.array([0,0,1],np.float32)
    u = detail*np.array([-1,-1,1],np.float32)
    v = t*(np.sum(t*u,axis=-1,keepdims=True)/np.maximum(t[...,2:3],1.e-6))-u
    v[...,2] = np.maximum(.001,v[...,2])
    return v/np.maximum(np.linalg.norm(v,axis=-1,keepdims=True),1.e-6)


def normal_map(height,fields,strength,base=None):
    """PNG rows go down. Produce +Y OpenGL here and invert G only at final pack."""
    dx = slope(height,fields,1)
    dy = slope(height,fields,0)
    result = np.empty((*height.shape,3),dtype=np.float32)
    for start in range(0,len(height),96):
        s = slice(start,start+96)
        v = np.stack([-strength*dx[s],strength*dy[s],np.ones_like(dx[s])],axis=-1)
        v /= np.linalg.norm(v,axis=-1,keepdims=True)
        if base is not None:
            b = base[s].astype(np.float32)/127.5-1
            b /= np.maximum(np.linalg.norm(b,axis=2,keepdims=True),1.e-6)
            v = reorient(b,v)
        result[s]=v
    return result


def detail_stats(values,valid,normal,settings,pixels):
    rough = values[:,:,4][valid]
    tilt = np.degrees(np.arccos(np.clip(normal[:,:,2][valid],0,1)))
    layers = []
    for layer,count in zip(settings["decals"],pixels,strict=True):
        if count==0 and layer["opacity"]>0:
            raise ValueError(f"Decal misses its target: {layer}")
        layers.append(dict(kind=layer["kind"],plane=layer["plane"],pixels=int(count)))
    return dict(seed=settings["seed"],decals=layers,valid_pixels=int(valid.sum()),
                roughness_p10_p50_p90=np.percentile(rough,[10,50,90]).round(4).tolist(),
                tilt_deg_p50_p90=np.percentile(tilt,[50,90]).round(3).tolist(),
                exposed_steel_pixels=int(np.count_nonzero(values[:,:,5][valid])))


def save_maps(out,values,fields,margin,settings,pixels,base=None):
    valid = fields[:,:,9]>0
    normal = normal_map(values[:,:,6],fields,settings["relief"],base)
    stats = detail_stats(values,valid,normal,settings,pixels)
    # The inspection mask deliberately excludes UV padding.
    def save(name,data):
        pixels = np.rint(saturate(data)*255).astype(np.uint8)
        Image.fromarray(pixels).save(out/"textures/baked"/(name+".png"))
    save("Decals",values[:,:,12])
    extend(values,valid.copy(),margin)
    extend(normal,valid.copy(),margin)
    save("BaseColor",values[:,:,:3])
    save("NormalGL",normal*.5+.5)
    for k,i in zip(("AO","Roughness","Metallic",*MASKS),[3,4,5,7,8,9,10]):
        if k!="AO" or base is None:  # Keep the existing Cycles AO for the block.
            save(k,values[:,:,i])
    write_json(out/"reports/detail.json",stats)

"""Parametric surfaces in metres. Indices are shared across seams, UVs are per corner."""
from math import sin, cos, pi, exp, sqrt, ceil
import numpy as np


class Model:
    def __init__(self):
        self.vertices, self.faces, self.charts = [], [], []
        self.corner_uv, self.chart_ids, self.materials = [], [], []

    def add(self, xyz):
        self.vertices.append(tuple(xyz))
        return len(self.vertices)-1

    def chart(self, w, h):
        self.charts.append((w,h))

    def face(self, ids, uv, material):
        self.faces.append(ids)
        self.corner_uv.append(uv)
        self.chart_ids.append(len(self.charts)-1)
        self.materials.append(material)

    def quad(self, ids, uv, material):
        for tri in ((0,1,2),(0,2,3)):
            self.face([ids[i] for i in tri],[uv[i] for i in tri],material)

    def rings(self, rows, w, h, material=0, loop=False):
        """Anticlockwise rings, increasing along the local axis, with separate cap charts."""
        count = len(rows[0])
        n = len(rows) if loop else len(rows)-1
        if loop:
            # Account for the long inner bead and narrow tread grooves.
            rings = np.asarray(self.vertices)[rows]
            lengths = np.linalg.norm(np.roll(rings,-1,axis=0)-rings,axis=2).mean(axis=1)
            h = float(lengths.sum())
            levels = np.r_[0,np.cumsum(lengths)]/h
        else:
            levels = np.linspace(0,1,n+1)
        self.chart(w,h)
        for j in range(n):
            for i in range(count):
                corners = [(i,j),(i+1,j),(i+1,j+1),(i,j+1)]
                self.quad([rows[b%len(rows)][a%count] for a,b in corners],
                          [(a/count,levels[b]) for a,b in corners],material)
        if loop:
            return
        for sign,row in ((-1,rows[0]),(1,rows[-1])):
            center = self.add(np.mean([self.vertices[k] for k in row],axis=0))
            size = max(.035,w/pi*.45)
            self.chart(size,size)
            for i in range(count):
                pair = [i,(i+sign)%count]
                self.face([row[k] for k in pair]+[center],
                          [(.5+.5*cos(k*2*pi/count),.5+.5*sin(k*2*pi/count)) for k in pair]+[(.5,.5)],material)

    def box(self, at, size, bevel=.006, step=.50, material=0, deform=None):
        half = np.array(size)*.5
        r = min(bevel,min(half)*.93)
        axes = []
        for h in half:
            n = max(1,ceil((2*h-2*r)/step))
            axes.append([-h,-h+.30*r,*np.linspace(-h+r,h-r,n+1),h-.30*r,h])
        lookup = {}
        for a,b,c in ((0,1,2),(1,2,0),(2,0,1)):
            for sign in (-1,1):
                self.chart(size[a],size[b])
                rows = []
                for j,y in enumerate(axes[b]):
                    row = []
                    for i,x in enumerate(axes[a]):
                        p = np.zeros(3)
                        p[a],p[b],p[c] = x,y,half[c]*sign
                        key = tuple(p)
                        if key not in lookup:
                            q = np.clip(p,-half+r,half-r)
                            point = q+r*(p-q)/np.linalg.norm(p-q)
                            if deform:
                                point = deform(point,point/half)
                            lookup[key] = self.add(point+at)
                        row.append((lookup[key],(.5+x/size[a],.5+y/size[b])))
                        if i and j:
                            corners = [rows[-1][i-1],rows[-1][i],row[i],row[i-1]][::sign]
                            ids,uv = zip(*corners)
                            self.quad(ids,uv,material)
                    rows.append(row)

    def atlas(self, gap=.004):
        """Pack all rectangular charts, preserving physical texel density and padding."""
        order = sorted(range(len(self.charts)),key=lambda i:-self.charts[i][1])
        def layout(k):
            rects = [None]*len(order)
            x=y=row=0.
            for index in order:
                w,h = self.charts[index]
                w,h = w*k,h*k
                if x+w+2*gap>1:
                    y += row
                    x=row=0.
                if y+h+2*gap>1 or w+2*gap>1:
                    return None
                rects[index] = (x+gap,y+gap,w,h)
                x += w+2*gap
                row = max(row,h+2*gap)
            return np.array(rects)
        lo,hi = 0.,16.
        for _ in range(24):
            mid = (lo+hi)/2
            if layout(mid) is None:
                hi = mid
            else:
                lo = mid
        if not lo:
            raise ValueError("Too many UV islands for this margin")
        rects = layout(lo)
        per_face = rects[self.chart_ids]
        uv = per_face[:,None,:2]+per_face[:,None,2:]*np.asarray(self.corner_uv)
        return uv,rects,lo


def measurements(profile, cloud):
    """Fit robust feature dimensions after translation and rotation of the raw GLB."""
    if profile=="container":
        return {"source":"parametric"}
    if cloud is None or len(cloud)<1000 or not np.isfinite(cloud).all():
        raise ValueError("Invalid source geometry")
    xyz = cloud.astype(float)
    xyz -= np.median(xyz,axis=0)
    if profile=="tire":
        # The smallest principal component is the axle, regardless of GLB orientation.
        _,basis = np.linalg.eigh(np.cov(xyz.T))
        local = xyz@basis
        local -= (local.min(0)+local.max(0))/2
        radius = np.linalg.norm(local[:,1:],axis=1)
        ratio = float(np.percentile(radius,4)/np.percentile(radius,99.5))
        if not .30<ratio<.87:
            raise ValueError(f"No credible tire opening: {ratio:.3f}. Review another seed")
        return {"opening":float(np.clip(ratio,.47,.68)),"raw_opening":ratio}
    z = xyz[:,2]
    z = (z-z.min())/np.ptp(z)
    if profile=="bag":
        widths = []
        for pos in np.linspace(.05,.95,19):
            ring = xyz[np.abs(z-pos)<.024,:2]
            if len(ring)<10:
                raise ValueError("Missing bag section")
            widths.append(float(np.percentile(np.linalg.norm(ring-np.median(ring,axis=0),axis=1),85)))
        return {"widths":(np.array(widths)/max(widths)).round(5).tolist()}
    _,basis = np.linalg.eigh(np.cov(xyz[:,:2].T))
    y,x = (xyz[:,:2]@basis).T
    x = (x-x.min())/np.ptp(x)-.5
    y = (y-y.min())/np.ptp(y)-.5
    if np.mean(y[z>.82])<0:
        y = -y
    seat = z[(abs(x)<.31)&(y<.02)&(y>-.42)]
    arm = z[(abs(x)>.42)&(y<.04)]
    if not len(seat) or not len(arm):
        raise ValueError("Missing sofa seat/arm")
    return {"seat":float(np.clip(np.percentile(seat,94),.41,.57)),
            "arm":float(np.clip(np.percentile(arm,94),.63,.88))}


def bag(model, fit):
    rows = []
    outline = [(.0,.54),(.02,.81),(.09,.95),(.22,1),(.48,.97),(.64,.83),
               (.78,.49),(.85,.13),(.87,.11),(.89,.18),(.915,.13),(.94,.16),(1,.32)]
    for j in range(69):
        t = j/68
        a = float(np.interp(t,*zip(*outline)))
        ref = np.interp(t,np.linspace(.05,.95,19),fit["widths"])
        a *= 1+np.clip((ref-a)*.48,-.17,.17)
        row=[]
        for i in range(112):
            u = i/112*2*pi
            phase = u+1.35*t+.09*sin(8*t+3*u)
            crease = sin(17*phase+sin(8*u-3*t))*.52+sin(27*phase+6*t)*.28+sin(38*phase)*.20
            pleats = exp(-((t-.805)/.19)**2)+.55*exp(-((t-.08)/.10)**2)
            roll = .028*sin(44*t+4*u+2*sin(3*u+11*t))+.012*sin(79*t-6*u)
            r = a*(1+.043*sin(5*u+6*t)+.07*sin(3*u-8*t)+roll+(.033+.205*pleats)*crease)
            x = .275*r*cos(u)+.045*t*t+.029*sin(4*t)
            y = .245*r*sin(u)+.018*sin(9*t)
            z = .78*t+.019*sin(2*u+12*t)*sin(pi*t)**2
            if t>.92:
                x += (t-.92)*.55
                z += (t-.92)*(.28*sin(5*u)+.18*cos(9*u))
            row.append(model.add((x,y,z)))
        rows.append(row)
    model.rings(rows,1.56,1.05)
    # Twisted drawstring across the cinched neck.
    loop = []
    for i in range(36):
        u = 2*pi*i/36
        loop.append([model.add((.037+(.051+.009*cos(v))*cos(u),.017+(.046+.009*cos(v))*sin(u),
                               .683+.012*sin(2*u)+.009*sin(v))) for v in np.arange(8)*pi/4])
    model.rings(list(map(list,zip(*loop))),.33,.06,material=1,loop=True)


def tire(model, fit):
    rows = []
    bead = .335*fit["opening"]
    section = [(bead,-.087),(bead+.006,-.096),(bead+.015,-.10),(bead+.023,-.098),
               (.269,-.105),(.277,-.106),(.28,-.103),(.294,-.103),(.307,-.101),
               (.319,-.094),(.33,-.086),(.335,-.079)]
    for channel in (-.053,-.018,.018,.053):
        section.extend([(.335,channel-.005),(.325,channel-.003),(.325,channel+.003),(.335,channel+.005)])
    section += [(r,-y) for r,y in reversed(section[:12])]
    # Angle increases from +X towards +Z. Positive Y along the section points inward.
    for r,y in reversed(section):
        row=[]
        for i in range(224):
            u = i*2*pi/224
            dent = .006 if i%4==0 and r>.329 else 0
            offset = (.025*abs(y)/.08 if r>=.325 else 0)
            row.append(model.add(((r-dent)*cos(u+offset),y,.335+(r-dent)*sin(u+offset))))
        rows.append(row)
    model.rings(rows,2.1,.64,loop=True)

def sofa(model, fit):
    seat = .87*fit["seat"]
    arm = .87*fit["arm"]
    def squash(p,q):
        x,y,z = q
        p[2] += (.025*(1-x*x)*(1-y*y)*z-.018*exp(-4*(x*x+y*y))*max(z,0))
        p[1] += .005*sin(14*x+6*z)*y**6
        return p
    def quilt(p,q):
        x,y,z = q
        p[1] += .095*z-.024*(1-x*x)*(1-z*z)
        for cx in (-.43,.43):
            d = (x-cx)**2+(z-.1)**2
            p[1] += .044*exp(-23*d)*max(0,-y)
        p[1] += .003*sin(24*x+4*z)*sin(7*z)
        return p
    def welt(x,y,z,vertical):
        # A narrow, closed sewn cord around the cushion perimeter.
        rings=[]
        for i in range(64):
            t=2*pi*i/64
            a,b = cos(t),sin(t)
            q,r = np.sign(a)*abs(a)**.28,np.sign(b)*abs(b)**.28
            u,v = q**7,r**7
            norm = sqrt(u*u+v*v)
            def point(s):
                dx = x+.347*q+.0055*cos(s)*u/norm
                dy = (.226 if vertical else .293)*r+.0055*cos(s)*v/norm
                dz = .0055*sin(s)
                if vertical:
                    return (dx,y-dz+.38*dy,z+dy)
                return (dx,y+dy,z+dz)
            rings.append([model.add(point(j*pi/3)) for j in range(6)])
        model.rings(list(map(list,zip(*rings))),2.35,.037,1,True)

    model.box((0,0,(.063+seat-.163)/2),(1.80,.821,seat-.226),.038,.14)
    model.box((0,.352,.477),(1.76,.152,.720),.055,.128)
    model.box((0,-.413,.134),(1.72,.024,.024),.007,material=1)
    for sign in (-1,1):
        cx=sign*.361
        model.box((sign*.815,0,(.12+arm)/2),(.204,.852,arm-.12),.078,.06,deform=squash)
        model.box((cx,-.109,seat-.078),(.712,.632,.17),.062,.048,deform=squash)
        welt(cx,-.109,seat-.025,False)
        model.box((cx,.205,.619),(.716,.21,.484),.081,.039,deform=quilt)
        welt(cx,.114,.619,True)
        for side in (-1,1):
            model.box((sign*.749,side*.312,.041),(.093,.088,.082),.009,material=2)
            model.box((cx+side*.155,.134,.643),(.031,.028,.031),.013,material=3)


def container(model, fit):
    # Open, tapered welded hopper with rolled lip, side trunnions and runners.
    def taper(p,q):
        p[:2] *= 1+.106*q[2]
        return p
    def wall(axis, sign, half):
        def bend(p,q):
            p[axis] += sign*half
            return taper(p,q)
        return bend
    model.box((0,0,.117),(.922,.686,.054),.007)
    for sign in (-1,1):
        model.box((0,0,.642),(1.035,.029,1.065),.005,.34,deform=wall(1,sign,.374))
        model.box((0,0,.642),(.029,.732,1.065),.005,.34,deform=wall(0,sign,.501))
        model.box((0,sign*.413,1.172),(1.162,.054,.084),.009,material=1)
        model.box((sign*.558,0,1.172),(.056,.817,.084),.009,material=1)
        model.box((sign*.347,0,.055),(.084,.74,.11),.008,material=2)
        for i in (-1,0,1):
            model.box((i*.335,0,.65),(.045,.037,.97),.009,.35,1,wall(1,sign,.399))
        model.box((0,0,.65),(.042,.073,.971),.006,.4,1,wall(0,sign,.526))
        model.box((sign*.546,0,.866),(.086,.29,.232),.009,material=2)
        model.box((sign*.60,0,.9),(.08,.121,.092),.012,material=2)


def construct(profile,fit,dims):
    model = Model()
    {"bag":bag,"tire":tire,"sofa":sofa,"container":container}[profile](model,fit)
    v = np.asarray(model.vertices)
    v = (v-v.min(axis=0))/np.ptp(v,axis=0)
    v = (v-(.5,.5,0))*np.array(dims)
    model.vertices = v.tolist()
    return model


def collision(profile,dims,fit):
    w,d,h = dims
    boxes=[]
    def prism(outline,y0,y1):
        return [(x,y,z) for y in (y0,y1) for x,z in outline]
    def box(x0,x1,y0,y1,z0,z1):
        boxes.append(prism([(x0,z0),(x1,z0),(x1,z1),(x0,z1)],y0,y1))
    if profile=="tire":
        return [prism([(r*cos(a),h/2+r*sin(a)) for r,a in
            ((w*.5*fit["opening"],t),(w*.50,t),(w*.50,t+pi/8),(w*.5*fit["opening"],t+pi/8))],-d/2,d/2)
            for t in (i*pi/8 for i in range(16))]
    if profile=="sofa":
        seat,arm = fit["seat"],fit["arm"]
        box(-w*.5,w*.5,-d*.49,d*.5,0,h*seat)
        box(-w*.49,w*.49,d*.15,d*.5,h*seat,h)
        for sign in (-1,1):
            x=sign*w*.442
            box(x-w*.055,x+w*.055,-d*.49,d*.15,h*seat,h*arm)
    elif profile=="container":
        box(-w*.39,w*.39,-d*.4,d*.4,0,h*.13)
        for sign in (-1,1):
            x,y = sign*w*.395,sign*d*.439
            box(x-w*.04,x+w*.04,-d*.4,d*.4,h*.13,h)
            box(-w*.44,w*.44,y-d*.04,y+d*.04,h*.13,h)
    else:
        boxes.append(prism([(w*x,h*z) for x,z in [(-.36,0),(.36,0),(.49,.24),
                       (.42,.58),(.12,.86),(-.07,.86),(-.37,.64),(-.48,.29)]],-d*.39,d*.39))
    return boxes

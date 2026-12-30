"""Rectangular barrier topology with 6 non-overlapping UV islands (metres)."""
from math import ceil, sqrt


def topology(dims, step, radius, synthetic=False, profile=None):
    x, y, z = dims
    half = tuple(d * .5 for d in dims)
    gap = .045
    border = .026
    atlas = max(2*(y+z)+3*gap, x+gap+y) + 2*border
    # axis, outward sign, horizontal, vertical, bottom-left UV in metres
    faces = [
        (1,-1,0,2,0,0), (1,1,0,2,0,z+gap),
        (2,1,0,1,0,2*(z+gap)), (2,-1,0,1,0,2*(z+gap)+y+gap),
        (0,1,1,2,x+gap,0), (0,-1,1,2,x+gap,z+gap)
    ]
    # Shallow, localised spalls. Both mesh levels retain the large silhouettes.
    chips = [
        (-.87,-.22,.31,.078,.035), (.893,-.22,-.31,.064,.031),
        (.64,-.224,.325,.061,.023), (-.55,-.223,.325,.038,.016),
        (.22,.22,.312,.08,.019), (-.82,.22,-.323,.062,.025),
        (-.897,.22,.109,.045,.02), (.89,.213,.318,.041,.018),
        (.38,-.22,-.32,.055,.021), (-.32,-.22,-.32,.039,.013)
    ]
    axes = []
    for h in half:
        n = max(2, ceil((2*h-2*radius)/step))
        line = [-h, -h+.32*radius, -h+.66*radius]
        line += [(-h+radius)+(2*h-2*radius)*i/n for i in range(n+1)]
        axes.append([round(v, 8) for v in line+[h-.66*radius,h-.32*radius,h]])
    if profile:
        # Put rows on the centre recess, the change in slope and the support edges.
        foot = profile["foot"]
        extra = [[0,.032,.048,.060,.072,foot-.024,foot-.014,foot-.009,foot+.009,foot+.014,foot+.024],
                 [0,.064,.110,.136,.164,.18],
                 []]
        for j in (0,1):
            points = sorted(set(extra[j]+[-v for v in extra[j]]))
            axes[j] = sorted(points+[v for v in axes[j] if min(abs(v-p) for p in points)>.003])
        knee = profile["knee"] * z/profile["height"] - z/2
        knots = [knee-.018,knee,knee+.018]
        axes[2] = sorted(knots+[v for v in axes[2] if min(abs(v-p) for p in knots)>.004])
    verts, triangles, uv, lookup = [], [], [], {}

    def vertex(pos):
        key = tuple(pos)
        if key in lookup:
            return lookup[key]
        rad = radius
        if synthetic or profile:
            for a,b,c,r,d in chips:
                w = 1 - ((pos[0]-a)**2+(pos[1]-b)**2+(pos[2]-c)**2)/(r*r)
                if w > 0:
                    rad += d * w
        inner = [max(-h+rad, min(h-rad, p)) for p,h in zip(pos,half)]
        vec = [p-q for p,q in zip(pos,inner)]
        scale = rad / sqrt(sum(c*c for c in vec))
        co = [p+s*scale for p,s in zip(inner,vec)]
        co[2] += half[2]
        if profile:
            co = profile_point(co, profile, height=z, half_width=y/2)
        lookup[key] = len(verts)
        verts.append(co)
        return len(verts)-1

    for a,sign,u,v,ox,oy in faces:
        rows = []
        for j,t in enumerate(axes[v]):
            row = []
            for i,s in enumerate(axes[u]):
                p = [0,0,0]
                p[a], p[u], p[v] = round(sign*half[a], 8), s, t
                coord = ((border+ox+half[u]+s)/atlas,(border+oy+half[v]+t)/atlas)
                row.append((vertex(p),coord))
                if i and j:
                    quad = [rows[-1][i-1], rows[-1][i], row[i], row[i-1]]
                    if ((u+1)%3 == v) != (sign > 0):
                        quad.reverse()
                    for tri in ((0,1,2),(0,2,3)):
                        triangles.append([quad[k][0] for k in tri])
                        uv.extend(quad[k][1] for k in tri)
            rows.append(row)
    if profile:
        for index,sign in enumerate((-1,1)):
            add_lug(verts, triangles, uv, index, profile["handle"]*sign,
                    profile["height"], step < .02, atlas, border)
    return verts, triangles, uv, gap / atlas


def smooth(t):
    t = min(1.,max(0.,t))
    return t*t*(3-2*t)


def profile_point(co, profile, height, half_width):
    x,y,z = co
    top = profile["height"]
    knee = profile["knee"]
    h = z*top/height
    clearance = profile["clearance"]*smooth((profile["foot"]+.019-abs(x))/.038)
    h += clearance*max(0,1-h/knee)
    t = max(0,(h-knee)/(top-knee))
    y *= 1-t*(1-profile["top_half"]/half_width)
    r = sqrt(x*x+y*y)
    h -= profile["recess"]*smooth((.073-r)/.031)*smooth((h-.44)/.07)
    return x,y,h


def add_lug(verts,triangles,uv,index,x,top,high,atlas,border):
    """Closed bent lifting bar. Reserve its three islands in the spare UV column."""
    from math import pi, sin, cos
    n,m = (32,24) if high else (16,12)
    radius = .010
    bend = .65-top-.010-radius
    ox,oy = 1.845, 1.40+index*.31
    def coord(u,v):
        return ((border+ox+u)/atlas,(border+oy+v)/atlas)
    rings = []
    for i in range(-1,n+2):
        phi = pi*min(n,max(0,i))/n
        z = top + (-.0015 if i<0 or i>n else .010)
        ring = []
        for j in range(m):
            theta = 2*pi*j/m
            offset = bend+radius*cos(theta)
            ring.append(len(verts))
            verts.append((x+radius*sin(theta),offset*cos(phi),z+offset*sin(phi)))
        rings.append(ring)
    for i in range(len(rings)-1):
        for j in range(m):
            for tri in (((i,j),(i+1,j),(i+1,j+1)),((i,j),(i+1,j+1),(i,j+1))):
                triangles.append([rings[a][b%m] for a,b in tri])
                uv.extend(coord(.25*a/(n+2),.098*b/m) for a,b in tri)
    for end,ring in enumerate((rings[0],rings[-1])):
        for j in range(1,m-1):
            tri = (0,j,j+1) if end==0 else (0,j+1,j)
            triangles.append([ring[k] for k in tri])
            uv.extend(coord(.34+.025*cos(2*pi*k/m),.04+.11*end+.025*sin(2*pi*k/m)) for k in tri)


def low_step(dims, profile, budget):
    """Keep the P0 silhouette if it fits. Extra support rows make counts nonmonotone."""
    for millimetres in (55,60,65,70,75,80,85,90,100,115,130,150,180,210,270,350,450,600,900):
        step = millimetres / 1000
        if len(topology(dims, step, .012, profile=profile)[1]) <= budget:
            return step
    raise ValueError(f"Budget {budget} cannot retain the fitted supports and lifting eyes")

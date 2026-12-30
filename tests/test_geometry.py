from collections import Counter
import math

import pytest

from blender.geometry import topology


@pytest.mark.parametrize("synthetic", [False, True])
def test_low_topology(synthetic):
    vertices, triangles, uv, gap = topology((1.8,.45,.65),.043,.012,synthetic)
    assert 0 < len(triangles) <= 15000
    assert len(uv) == 3*len(triangles)
    assert gap*2048 >= 32
    assert all(0 <= n <= 1 for pair in uv for n in pair)
    for axis, target in enumerate([(-.9,.9),(-.225,.225),(0,.65)]):
        values = [v[axis] for v in vertices]
        assert (min(values),max(values)) == pytest.approx(target)
    edges = Counter()
    area = 0
    for i,tri in enumerate(triangles):
        for j,k in zip(tri,tri[1:]+tri[:1]):
            edges[j,k] += 1
        a,b,c = uv[3*i:3*i+3]
        delta = (b[0]-a[0])*(c[1]-a[1])-(c[0]-a[0])*(b[1]-a[1])
        assert abs(delta) > 1e-10
        area += abs(delta)*.5
    assert all(count == edges[b,a] == 1 for (a,b),count in edges.items())
    assert math.isclose(area, 2*(1.8*.45+1.8*.65+.45*.65)/(2.2+3*.045+2*.026)**2)


def test_fitted_barrier_and_lugs():
    profile = {"height":.578925, "foot":.57, "handle":.52,"knee":.19519767,
               "clearance":.06951, "recess":.038625,"top_half":.08246}
    vertices, triangles, uv, gap = topology((1.8,.45,.65),.055,.012,profile=profile)
    assert len(triangles)==13384
    assert min(p[2] for p in vertices)==pytest.approx(0, abs=1e-8)
    assert max(p[2] for p in vertices)==pytest.approx(.65)
    assert max(p[2] for p in vertices if abs(p[0])<.001 and abs(p[1])<.001)==pytest.approx(.5403)
    assert min(p[2] for p in vertices if abs(p[0])<.002)==pytest.approx(.06951)
    assert len(uv)==3*len(triangles) and all(0<u<1 and 0<v<1 for u,v in uv)
    edges = Counter((a,b) for tri in triangles for a,b in zip(tri,tri[1:]+tri[:1]))
    assert all(n==edges[b,a]==1 for (a,b),n in edges.items())
    # Check that UV triangle interiors are disjoint, including the lifting eyes.
    assert_uv_islands(uv)


def assert_uv_islands(uv):
    # For two triangles, strict overlap on all six separating axes means interiors overlap.
    bins = {}
    for i in range(0,len(uv),3):
        tri = uv[i:i+3]
        xs,ys = zip(*tri)
        xmin,xmax,ymin,ymax = min(xs),max(xs),min(ys),max(ys)
        a,b,c = tri
        assert abs((b[0]-a[0])*(c[1]-a[1])-(c[0]-a[0])*(b[1]-a[1]))>1e-12
        tested = set()
        for x in range(int(xmin*64),int(xmax*64)+1):
            for y in range(int(ymin*64),int(ymax*64)+1):
                cell = bins.setdefault((x,y),[])
                for j,left,right,bottom,top in cell:
                    if j in tested or xmax<=left or xmin>=right or ymax<=bottom or ymin>=top:
                        continue
                    tested.add(j)
                    assert separated(tri,uv[j:j+3]), (i//3,j//3)
                cell.append((i,xmin,xmax,ymin,ymax))


def separated(t1,t2):
    for tri in (t1,t2):
        for a,b in zip(tri,tri[1:]+tri[:1]):
            u,v = a[1]-b[1],b[0]-a[0]
            m = [u*x+v*y for x,y in t1]
            n = [u*x+v*y for x,y in t2]
            if max(m)<=min(n)+1e-14 or max(n)<=min(m)+1e-14:
                return True
    return False

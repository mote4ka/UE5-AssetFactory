"""Contract, projection, tangent-space math and incremental material receipts."""
import numpy as np
import pytest

from pipeline import concrete, contract, decals, texture
from pipeline.batch import LIBRARY
from pipeline.jobs import Job


@pytest.mark.parametrize("key",LIBRARY)
def test_detail_contract(key):
    m = contract.manifest(contract.ROOT/"assets"/key)
    detail = m["surface"]["detail"]
    decals.validate(detail,m["mesh"].get("profile"))


@pytest.mark.parametrize("field,value",[
    ("seed",-1),("seed",True),("relief",float("inf")),("weathering",1.01),
    ("decals","bad"),("size_cm",[0,2]),("plane","up"),("depth_cm",[9,1]),
    ("opacity",float("nan")),("kind","missing"),("center_cm",[1,2,3]),
    ("angle_deg",False),("text","<unsupported>"),
])
def test_bad_layer(field,value):
    layer = dict(kind="stencil", plane="+y", center_cm=[50,34], size_cm=[37,15],
                 angle_deg=2, opacity=.9, text="Б-17")
    options = dict(seed=22, relief=1, weathering=.8, decals=[layer])
    obj = options if field in options else layer
    obj[field]=value
    with pytest.raises(ValueError):
        decals.validate(options,None)


def test_empty_decal_list_and_missed_target():
    settings = dict(seed=22, relief=1, weathering=.8, decals=[])
    decals.validate(settings, None)
    data = np.zeros((2,2,13),np.float32)
    normal = np.zeros((2,2,3),np.float32)
    normal[:,:,2] = 1
    valid = np.ones((2,2),bool)
    assert texture.detail_stats(data,valid,normal,settings,[])["decals"]==[]
    layer = dict(kind="tape", plane="+x", center_cm=[0,80], size_cm=[8,4], angle_deg=0, opacity=.7)
    settings["decals"].append(layer)
    with pytest.raises(ValueError,match="misses its target"):
        texture.detail_stats(data,valid,normal,settings,[0])
    layer["opacity"] = 0
    assert texture.detail_stats(data,valid,normal,settings,[0])["decals"][0]["pixels"]==0


def test_projection_selects_one_cushion_only():
    # A chair front can lie behind the origin. Cull hidden boards and the opposite face.
    p = np.array([[.4,.09,.63],[.4,.28,.63],[.4,.10,.63],[.4,-.14,.63]])
    n = np.array([[0,-1.,0],[0,-1.,0],[0,1.,0],[0,-1.,0]])
    u,v,hit = decals.project(p,n,"-y",.87,[4,17])
    np.testing.assert_array_equal(hit,[True,False,False,False])
    np.testing.assert_allclose(u,.4)
    np.testing.assert_allclose(v,.63)


def test_curved_letters_have_consistent_direction_on_both_sides():
    for sign,plane in ((1,"ring+y"),(-1,"ring-y")):
        a = np.array([-.3,0,.3])
        p = np.column_stack((-sign*.266*np.sin(a),np.full(3,.1*sign),.335+.266*np.cos(a)))
        u,v,hit = decals.project(p,np.tile([0,sign,0],(3,1)),plane,.67)
        assert hit.all() and (np.diff(u)>0).all()
        np.testing.assert_allclose(v,.266)


def test_paper_covers_steel_and_changes_microrelief_without_bleeding():
    # Same projected coordinates, but one rib and one opposite shell.
    p = np.array([[0,.3,.5],[0,.3,.5],[0,-.3,.5]])
    n = np.array([[0,1.,0],[0,1.,0],[0,-1.,0]])
    base = np.full((3,3),40.)
    rough = np.full(3,.25)
    metal,bump,rust = np.ones(3),np.zeros(3),np.zeros(3)
    layer = dict(kind="paper",plane="+y",center_cm=[0,50],size_cm=[15,20],angle_deg=0,opacity=.97)
    f = np.full(3,.6)
    mask = decals.apply([layer],p,n,np.array([0,1,0]),1,f,f,base,rough,metal,bump,rust)
    assert mask[0,0]>.9 and mask[1:].sum()==0
    assert base[0,0]>40 and rough[0]>.7 and bump[0]>0
    np.testing.assert_array_equal(metal,[0,1,1])
    np.testing.assert_array_equal(base[1:],40)
    np.testing.assert_array_equal(bump[1:],0)


def test_slope_uses_real_scale_across_bands_and_stops_at_seams():
    fields = np.zeros((260,10,10),np.float32)
    y,x = np.indices(fields.shape[:2],dtype=np.float32)
    fields[:,:,0] = x*.002
    fields[:,:,1] = -y*.001
    fields[:,:,9] = 1+(x>=5)
    heights = .0004*x+.0003*y+.008*(x>=5)
    gl = texture.normal_map(heights,fields,1)
    expected = np.array([-.2,.3,1])
    np.testing.assert_allclose(gl,np.broadcast_to(expected/np.linalg.norm(expected),gl.shape),atol=2e-5)
    assert (texture.normal_map(heights,fields,0)[:,:,2]==1).all()


def test_rnm_identity_and_upper_hemisphere():
    flat = np.array([[0,0,1]],np.float32)
    tilted = np.array([[.8,0,.6]],np.float32)
    np.testing.assert_allclose(texture.reorient(flat,tilted),tilted,atol=1.e-6)
    np.testing.assert_allclose(texture.reorient(tilted,flat),tilted,atol=1.e-6)
    extreme = texture.reorient(tilted,tilted)
    assert extreme[0,2]>0
    assert np.linalg.norm(extreme)==pytest.approx(1.)


def test_block_chart_boundaries_follow_uv_gaps():
    profile=dict(height=.579,foot=.57,handle=.52,knee=.195,clearance=.07,recess=.039,top_half=.082)
    size=256
    fields=concrete.fields_for_block(dict(profile=profile,step=.055),size)
    rows = (size-np.arange(size)-.5)*2.387/size-.026
    for i,(start,end) in enumerate(((0,.65),(.695,1.345),(1.39,1.84),(1.885,2.335))):
        np.testing.assert_array_equal(fields[(rows>start)&(rows<end),75,9],i+1)
    assert fields[:,:,8].max()==1


def test_receipt_narrows_only_for_unchanged_files(tmp_path):
    asset = tmp_path/"assets"/"prop"
    first = Job(tmp_path,asset,"export")
    with first.session():
        first.stage("scan",{},["raw","final"],
                    lambda:[(first.work/f).write_text("a") for f in ("raw","final")])
    second = Job(tmp_path,asset,"export")
    with second.session():
        second.stage("scan",{},["raw"],lambda:pytest.fail("Unnecessary rebake"))
        second.stage("surface",{},["final"],lambda:(second.work/"final").write_text("b"))
    assert (asset/"final").read_text()=="b"
    (asset/"raw").write_text("broken")
    third = Job(tmp_path,asset,"export")
    with third.session():
        third.stage("scan",{},["raw"],lambda:(third.work/"raw").write_text("restored"))
    assert (asset/"raw").read_text()=="restored"

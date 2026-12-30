"""Run explicitly after asset batch --all --resume and asset scene on a prepared workstation."""
import numpy as np
from PIL import Image
import pytest

from pipeline.batch import LIBRARY
from pipeline.comfy import load
from pipeline.contract import ROOT, manifest
from pipeline.gallery import GROUND, LEVEL
from pipeline.jobs import actual
from pipeline.unreal import inventory, packages
from pipeline.wear import MASKS

CONTENT = ROOT/"validation/Content"


def state(key):
    return load(ROOT/"runtime/p1"/key/"state.json")


@pytest.mark.parametrize("key", LIBRARY)
def test_pixels(key):
    asset = ROOT/"assets"/key
    m = manifest(asset)
    size = m["surface"]["resolution"]
    src = asset/"textures/baked"

    def pixels(path, mode):
        with Image.open(path) as im:
            assert (im.size,im.mode,im.format)==((size,size),mode,"PNG"), path
            return np.array(im)

    def exported(tag):
        img = asset/"export"/f'T_{m["stem"]}_{tag}.png'
        assert actual(img)==state(key)["ue"]["inputs"][tag]
        return pixels(img,"RGB")

    assert np.array_equal(exported("BC"),pixels(src/"BaseColor.png","RGB"))
    normal = pixels(src/"NormalGL.png","RGB")
    normal[:,:,1] = 255-normal[:,:,1]
    assert np.array_equal(exported("N"),normal)
    packed = exported("ORM")
    for i,channel in enumerate(("AO","Roughness","Metallic")):
        assert np.array_equal(packed[:,:,i],pixels(src/(channel+".png"),"L"))
    if m["surface"]["metallic"]=="mask":
        assert set(np.unique(packed[:,:,2]))=={0,255}
        if m["mesh"].get("profile")=="container":
            classes = load(asset/"reports/textures.json")["classes"]
            assert min(classes[k] for k in ("steel","rust","paint"))>0
        else:
            # Even with padding only the spare column above both end faces can be conductive.
            row,col = np.nonzero(packed[:,:,2])
            assert ((col+.5)*2.387/size>1.84).all()
            assert ((size-row-.5)*2.387/size>1.395).all()
    else:
        assert not packed[:,:,2].any()
    if "profile" in m["mesh"]:
        for name in MASKS:
            mask = pixels(src/(name+".png"),"L")
            if not m["surface"]["wear"][name]:
                assert not mask.any()
            elif name!="chips":
                assert np.ptp(mask)>0


@pytest.mark.parametrize("key", LIBRARY)
def test_latest_import(key):
    asset = ROOT/"assets"/key
    m = manifest(asset)
    receipt = state(key)["ue"]
    assert receipt["inputs"]["manifest"]==actual(asset/"manifest.json")
    assert inventory(CONTENT,packages(m))==receipt["packages"]
    assert all(actual(asset/p)==h for p,h in receipt["previews"].items())
    result=load(asset/"reports/p1"/receipt["run"]/"ue_verify.json")
    assert result["ok"] and all(c["passed"] for c in result["checks"].values())
    checks=result["checks"]
    assert checks["unit_scale"]["observed"]==[1,1,1]
    assert checks["size_cm"]["observed"]==pytest.approx(m["mesh"]["dimensions_cm"],rel=.01)
    assert checks["player_capsule"]["observed"]
    if m["mesh"].get("profile")=="tire":
        for kind in ("visual","ucx"):
            for name in ("opening","inner_gap"):
                assert checks[name+"_"+kind]["observed"] is None
            for name in ("sidewall","bead"):
                assert checks[name+"_"+kind]["observed"]


def test_showcase():
    receipt=state(LIBRARY[0])["showcase"]
    assert actual(CONTENT/LEVEL)==receipt["level"]
    assert actual(CONTENT/GROUND)==receipt["ground"]
    assert all(actual(CONTENT/p)==h for p,h in receipt["inputs"]["packages"].items())
    asset=ROOT/"assets"/LIBRARY[0]
    folder=asset/"reports/p1"/receipt["run"]
    result=load(folder/"group.json")
    assert result["ok"] and len(result["actors"])==len(LIBRARY)
    assert {e["mesh"] for e in result["actors"]}=={e["mesh"] for e in receipt["inputs"]["items"]}
    assert [e["id"] for e in receipt["inputs"]["items"]]==list(LIBRARY)
    assert actual(asset/"previews/ue_group.png")==actual(folder/"group.png")
    with Image.open(folder/"group.png") as im:
        assert im.size==(1920,960)
        im.verify()


@pytest.mark.parametrize("key", LIBRARY)
def test_material_details(key):
    asset = ROOT/"assets"/key
    surface = manifest(asset)["surface"]
    settings = surface["detail"]
    src = asset/"textures/baked"
    report = load(asset/"reports/detail.json")
    assert report["seed"]==settings["seed"]
    for entry,layer in zip(report["decals"],settings["decals"],strict=True):
        assert (entry["kind"],entry["plane"])==(layer["kind"],layer["plane"])
        assert (entry["pixels"]>0)==(layer["opacity"]>0)
    with Image.open(src/"Decals.png") as im:
        mask = np.array(im)
    with Image.open(src/"Metallic.png") as im:
        assert not np.array(im)[mask>127].any()
    assert mask.shape==(surface["resolution"],)*2
    assert mask.any()==any(layer["opacity"]>0 for layer in settings["decals"])
    lo,mid,hi = report["roughness_p10_p50_p90"]
    assert 0<=lo<mid<hi<=1 and hi-lo>.06
    if settings["relief"]>=.5:
        assert report["tilt_deg_p50_p90"][1]>1.
    with Image.open(src/"NormalGL.png") as im:
        normal = np.asarray(im,dtype=np.float32)/127.5-1
    assert (normal[:,:,2]>0).all()
    assert np.abs(np.linalg.norm(normal,axis=2)-1).max()<.007

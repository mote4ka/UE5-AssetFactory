"""Fast checks of the P2 formulas and topology. No weights or running editors required."""
from collections import Counter
import json

import numpy as np
from PIL import Image, ImageDraw
import pytest

from blender.prop_shapes import construct, collision, measurements
from pipeline import batch, contract, sdxl, wear
from pipeline.unreal import packages, plan

CASES = {
    "trash_bag_01":{"widths":[.8]*19},
    "old_sofa_01":{"seat":.48,"arm":.76},
    "tire_01":{"opening":.58},
    "metal_container_01":{"source":"parametric"},
}


@pytest.mark.parametrize("asset",CASES)
def test_closed_model_and_atlas(asset):
    m = contract.manifest(contract.ROOT/"assets"/asset)
    kind = m["mesh"]["profile"]
    dims = np.array(m["mesh"]["dimensions_cm"])/100
    model=construct(kind,CASES[asset],dims)
    assert 0<len(model.faces)<=m["mesh"]["target_triangles"]
    np.testing.assert_allclose(np.ptp(model.vertices,axis=0),dims)
    assert min(v[2] for v in model.vertices)==0
    edges = Counter((a,b) for face in model.faces for a,b in zip(face,face[1:]+face[:1]))
    assert all(n==edges[b,a]==1 for (a,b),n in edges.items())
    uv,charts,density = model.atlas()
    assert density>0 and uv.shape==(len(model.faces),3,2) and 0<uv.min()<uv.max()<1
    a,b,c = uv.transpose(1,0,2)
    assert np.min(np.abs(np.linalg.det(np.stack([b-a,c-a],axis=1))))>1e-12
    for i,(x,y,w,h) in enumerate(charts):
        assert all(x+w<=u or y+h<=v or u+r<=x or v+s<=y for u,v,r,s in charts[:i])
    hulls = collision(kind,dims,CASES[asset])
    if kind=="tire":
        assert len(hulls)==16
        for hull in hulls:
            xz = np.array(hull)[:,::2]-[0,dims[2]/2]
            radius = np.linalg.norm(xz,axis=1)
            assert min(radius)==pytest.approx(.5*dims[0]*CASES[asset]["opening"])
            assert max(radius)==pytest.approx(.5*dims[0])
            axis = xz.mean(0)
            assert np.min(xz@(axis/np.linalg.norm(axis)))>dims[0]*.2
    else:
        assert len(hulls)>=1


def test_masks_use_local_height_normals_and_ao():
    values = np.array([0.,.5,1.])
    masks = wear.wear_masks(values,values,values,values,1.,dict.fromkeys(wear.MASKS,1.))
    for k,target in zip(wear.MASKS,[[1,.25,0],[0,.0625,1],[1,.5,0],[0,.5,1]]):
        np.testing.assert_allclose(masks[k],target)
    muted = wear.wear_masks(values,values,values,values,.4,dict.fromkeys(wear.MASKS,0.))
    assert not any(v.any() for v in muted.values())


def test_tire_reference_keeps_opening(tmp_path):
    im=Image.new("RGB",(1024,1024),"white")
    draw=ImageDraw.Draw(im)
    draw.ellipse((140,140,884,884),fill="black")
    draw.ellipse((285,285,739,739),fill="white")
    sample=tmp_path/"tire.png"
    im.save(sample)
    image=sdxl.prepare(sample,215)
    assert image.mode=="RGBA"
    assert image.getpixel((512,512))[3]==0
    assert image.getpixel((512,150))[3]==255


def test_sdxl_workflow():
    graph=json.loads((contract.ROOT/"workflows/sdxl.api.json").read_text())
    assert graph["4"]["inputs"]==dict(width=1024,height=1024,batch_size=1)
    sampler=graph["5"]["inputs"]
    assert (sampler["steps"],sampler["cfg"],sampler["sampler_name"],sampler["scheduler"])==(30,5.5,"dpmpp_2m","karras")
    assert graph["1"]["inputs"]["ckpt_name"]=="sd_xl_base_1.0.safetensors"


def test_pending_work_stops_batch(tmp_path,monkeypatch):
    attempted=[]
    def build(asset,*args):
        attempted.append(asset.name)
        raise TimeoutError("pending")
    monkeypatch.setattr(contract,"ROOT",tmp_path)
    monkeypatch.setattr(batch,"build",build)
    with pytest.raises(ValueError):
        batch.batch(["a","A"])
    result=batch.batch(["a","b"])
    assert attempted==["a"] and not result["ok"]
    assert result["items"][0]["error"]=="pending"


def test_material_change_only_writes_instance():
    m = contract.manifest(contract.ROOT/"assets/tire_01")
    paths = packages(m)
    assert paths["MASTER"].name=="M_Master_StaticProp_P2.uasset"
    before = dict.fromkeys(paths,"digest")
    inputs = dict(SM="a",BC="b",N="c",ORM="d",MI=1,finish=dict(tint=[1.,1.,1.],wetness=0))
    prior = dict(inputs=inputs,packages=before)
    for change in (dict(tint=[.7,1.,1.]),dict(wetness=.4)):
        current = dict(inputs,finish=dict(inputs["finish"],**change))
        assert plan(before,prior,current,paths)==(True,["MI"])


def test_reference_does_not_replace_manual_input(tmp_path,monkeypatch):
    example=contract.ROOT/"assets/tire_01"
    folder = tmp_path/"assets/tire_01"
    refs = folder/"references"
    refs.mkdir(parents=True)
    (folder/"manifest.json").write_bytes((example/"manifest.json").read_bytes())
    for name in ("sdxl.inputs.json","sdxl.api.json"):
        target=tmp_path/"workflows"/name
        target.parent.mkdir(exist_ok=True)
        target.write_bytes((contract.ROOT/"workflows"/name).read_bytes())
    monkeypatch.setattr(contract,"ROOT",tmp_path)
    calls=[]
    def mock(generate,asset,pending,reference):
        job = "3"*32
        name = f'{reference["seed"]}_{job}.png'
        img = Image.new("RGB",(1024,1024),"white")
        ImageDraw.Draw(img).ellipse((115,115,910,910),fill="#101010")
        img.save(refs/name)
        entry=dict(reference,job=job,png=name,png_sha256=sdxl.actual(refs/name))
        sdxl.write_json(refs/(job+".json"),entry)
        calls.append(name)
    monkeypatch.setattr(sdxl.comfy,"run",mock)
    sdxl.reference(folder)
    sdxl.reference(folder)
    assert len(calls)==1 and not (refs/"isolated.png").exists()
    sdxl.reference(folder,calls[0])
    sdxl.reference(folder,calls[0])
    (refs/"isolated.png").write_bytes(b"manual")
    with pytest.raises(FileExistsError):
        sdxl.reference(folder,calls[0])
    assert (refs/"isolated.png").read_bytes()==b"manual"


def test_invalid_profile_options(tmp_path):
    asset = contract.ROOT/"assets/metal_container_01"
    for field,value in (("tint",[-1,0,1]),("wetness",float("nan")),("metallic",0)):
        m = contract.manifest(asset)
        m["surface"][field] = value
        with pytest.raises(ValueError):
            contract.check_prop(m)


def test_tire_measures_in_any_orientation():
    angle=np.linspace(0,2*np.pi,2048)
    radius=np.linspace(.19,.335,len(angle))
    coords=np.column_stack([np.cos(angle*11)*radius,np.sin(angle*5)*.09,np.sin(angle*11)*radius])
    a=measurements("tire",coords)["opening"]
    b=measurements("tire",coords[:,[1,2,0]])["opening"]
    assert .47<=a<=.68 and a==pytest.approx(b)


def test_resource_counter_ignores_actor_logs():
    from pipeline.gallery import parse_memory
    mesh="SM_BAF_Dense"
    lines = ("[139] StaticMesh /Game/BAF_Test/SM_BAF_Dense.SM_BAF_Dense 3.62 3.72 68.63 50.30 0.00 18.33\n"
             "[139]LogActorFactory: Actor Factory spawned StaticMesh /Game/BAF_Test/SM_BAF_Dense.SM_BAF_Dense as actor Test")
    assert parse_memory(lines,mesh)["ResExcKB"]==pytest.approx(68.63)
    with pytest.raises(ValueError):
        parse_memory(lines.splitlines()[-1],mesh)


def test_foreign_showcase_protected(tmp_path):
    from types import SimpleNamespace
    from pipeline.gallery import scene, LEVEL, GROUND
    from pipeline.jobs import actual
    project = tmp_path/"AssetValidation.uproject"
    level = tmp_path/"Content"/LEVEL
    level.parent.mkdir(parents=True)
    level.write_bytes(b"edited by hand")
    for previous in ({},{"showcase":{"level":"old"}}):
        job = SimpleNamespace(asset=tmp_path,old=previous)
        with pytest.raises(RuntimeError,match="Foreign or edited showcase"):
            scene(job,{},project,project,None,{},{})
        assert level.read_bytes()==b"edited by hand"
    ground=tmp_path/"Content"/GROUND
    ground.write_bytes(b"manual material")
    job.old={"showcase":{"level":actual(level)}}
    with pytest.raises(RuntimeError,match="Foreign or edited ground"):
        scene(job,{},project,project,None,{},{})
    assert ground.read_bytes()==b"manual material"


def test_scene_rejects_stale_input(tmp_path,monkeypatch):
    from types import SimpleNamespace
    from pipeline import gallery
    from pipeline.jobs import actual, write_json
    monkeypatch.setattr(gallery,"ROOT",tmp_path)
    keys = list(CASES)
    src = contract.ROOT/"assets"/keys[0]/"manifest.json"
    manifest = json.loads(src.read_text("utf-8"))
    folder = tmp_path/"assets"/keys[0]
    write_json(folder/"manifest.json",manifest)
    state = tmp_path/"runtime/p1"/keys[0]/"state.json"
    write_json(state,{"ue":{"inputs":{"manifest":"old"}}})
    job = SimpleNamespace(source=actual)
    with pytest.raises(RuntimeError,match="Stale manifest"):
        gallery.collect(job,tmp_path,tmp_path/"validation.uproject",keys)
    write_json(state,{"ue":{"inputs":{"manifest":actual(folder/"manifest.json"),"SM":"old"}}})
    with pytest.raises(RuntimeError,match="Reimport required"):
        gallery.collect(job,tmp_path,tmp_path/"validation.uproject",keys)


def test_batch_continues_after_local_error(tmp_path,monkeypatch):
    from pipeline.comfy import load
    monkeypatch.setattr(contract,"ROOT",tmp_path)
    def build(asset,*args):
        if asset.name=="tire_01":
            raise ValueError("Missing selected geometry")
        return dict(status="ok",seconds=3,run="good",published=[],processes=[])
    monkeypatch.setattr(batch,"build",build)
    result=batch.batch(["tire_01","metal_container_01"])
    saved=load(tmp_path/"runtime/batches"/(result["run"]+".json"))
    assert not result["ok"] and result==saved
    assert [i["status"] for i in saved["items"]]==["error","ok"]

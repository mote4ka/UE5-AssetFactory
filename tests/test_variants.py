"""Recipes are editable before any geometry, UE project, model or account exists."""
from copy import deepcopy
import json

import numpy as np
from PIL import Image
import pytest

from pipeline import recipes as r, variant_maps as maps, variants, weathering as p4
from pipeline.comfy import load
from pipeline.jobs import Job

ROOT = variants.ROOT
DEFAULT = load(ROOT/"materials/weathering.json")["container"]
BASIC = dict(version=1,profile="container")


def example():
    return load(ROOT/"materials/recipes/container.json")


def validate(data):
    r.validate(data,"container",lambda path,_:pytest.fail(path))


def test_all_presets():
    assert variants.variants([],library=True,check=True) is None


@pytest.mark.parametrize("args",[
    dict(ids=[]),dict(ids=["../model"]),dict(ids=["A","a"]),dict(ids=["a"],library=True),
    dict(ids=["a"],count=0),dict(ids=["a"],count=51),dict(ids=["a"],seed=-1),
    dict(ids=["metal_container_01"],name="../bad"),dict(ids=["metal_container_01"],name="sofa")])
def test_bad_calls(args):
    with pytest.raises(ValueError):
        variants.variants(**args,check=True)


def test_p4_seed_compatible():
    for seed in range(10):
        row = r.placement(BASIC,seed,DEFAULT)
        assert np.allclose(row["values"][:8],p4.parameters(seed,DEFAULT),rtol=0,atol=1.e-7)
        assert row["values"][8:]==[0]*22
        assert len(row["values"])==len(r.CHANNELS)==30


def test_independent_streams_and_probabilities():
    recipe = example()
    row = r.placement(recipe,0,DEFAULT)
    assert row==r.placement(recipe,0,DEFAULT)
    assert row!=r.placement(recipe,1,DEFAULT)
    recipe["layers"].reverse()
    recipe["decals"].pop(0)
    reordered = r.placement(recipe,0,DEFAULT)
    assert row["layers"]==reordered["layers"]
    assert row["values"][:8]==reordered["values"][:8]
    assert row["decals"]["notice"]==reordered["decals"]["notice"]
    recipe["decals"][0]["probability"] = 0
    assert r.placement(recipe,0,DEFAULT)["decals"]["notice"]["opacity"]==0


def test_atlas_indices_and_sampling():
    config = example()
    config["parameters"]["wetness"] = dict(base=.5,sigma=0,min=.4,max=.55)
    for seed in range(30):
        row = r.placement(config,seed,DEFAULT)
        assert row["values"][5]==.5
        offset = 0
        for i,slot in enumerate(config["decals"]):
            control = row["values"][17+6*i]
            entry = row["decals"][slot["name"]]
            assert int(control)==entry["choice"]+offset
            assert 2*(control%1)==pytest.approx(entry["opacity"],abs=2e-6)
            assert entry["center_cm"] in slot["centers_cm"]
            offset += len(slot["choices"])


@pytest.mark.parametrize("change",[
    {"version":True},{"profile":"other"},{"extra":1},{"parameters":{"wet":.4}},
    {"parameters":{"dirt":[.6,.2]}},{"parameters":{"rust":{"base":0}}},
    {"layers":[{}]*5},{"decals":[{}]*4},{"zones":{"dust":{"source":"all","channel":"A"}}},
    {"zones":{"else":"bottom"}},{"zones":{"bottom":{"source":"bottom","invert":0}}}])
def test_reject_malformed(change):
    with pytest.raises(ValueError):
        validate(dict(BASIC,**change))


@pytest.mark.parametrize("change",[
    {"probability":True},{"scale":[1,0]},{"centers_cm":[]},{"angle_deg":[0,np.nan]},
    {"choices":[]},{"choices":[{"kind":"stencil","text":"?"}]},{"choices":[{"kind":"tape"}]*17},
    {"plane":"ring+y"},{"height_mm":4},{"size_cm":[2,0]},{"depth_cm":[0,0]}])
def test_bad_decal(change):
    config = example()
    config["decals"][0].update(change)
    with pytest.raises(ValueError):
        validate(config)


def test_names_and_duplicates():
    config = example()
    config["decals"][0]["name"] = config["layers"][0]["name"]
    with pytest.raises(ValueError,match="Duplicate"):
        validate(config)
    with pytest.raises(ValueError,match="Duplicate"):
        json.loads('{"opacity":0,"opacity":1}',object_pairs_hook=r.unique)


@pytest.mark.parametrize("path",["../x.png","assets/other/textures/baked/dust.png",
    "materials/a/maps/../f.png","https://example.com/a.png","C:/texture.png","notes.txt"])
def test_scoped_png(tmp_path,path):
    with pytest.raises(ValueError):
        r.png_path(tmp_path,"prop",path)


def test_local_png_recipe_and_precedence(tmp_path):
    asset = tmp_path/"assets/prop"
    asset.mkdir(parents=True)
    job = Job(tmp_path,asset,"variants",verify=True)
    shared = tmp_path/"materials/recipes"
    shared.mkdir(parents=True)
    for name in ("container","other"):
        (shared/(name+".json")).write_text(json.dumps(BASIC))
    m = dict(id="prop",mesh=dict(profile="container"))
    assert r.read(job,m)["path"]=="materials/recipes/container.json"
    pack = tmp_path/"materials/test/maps"
    pack.mkdir(parents=True)
    ref = "materials/test/maps/test.png"
    Image.new("RGBA",(64,64),(15,70,128,100)).save(tmp_path/ref)
    custom = dict(BASIC,base={"BC":ref},zones={"dust":dict(source=ref,channel="B")},
                  layers=[dict(name="l",texture=ref,mask="all",tile_cm=0)],
                  decals=[dict(name="d",plane="+y",centers_cm=[[1,2]],size_cm=[4,5],choices=[dict(png=ref)])])
    (asset/"variation.json").write_text(json.dumps(custom))
    info = r.read(job,m)
    assert list(info["files"])==[ref] and info["data"]==custom
    assert r.read(job,m,"other")["data"]==BASIC
    mask = maps.mask(tmp_path,custom["zones"]["dust"],{})
    assert mask[0,0]==pytest.approx(128/255)
    external = maps.atlas(tmp_path,[dict(png=ref)],True)
    np.testing.assert_allclose(external.getpixel((128,128)),[15,70,128,100],atol=2)
    assert external.getpixel((0,0))[3]==0
    assert external.getpixel((300,100))[3]==0
    Image.new("RGB",(64,64)).save(tmp_path/ref)
    with pytest.raises(ValueError,match="RGBA"):
        r.read(job,m)
    with pytest.raises(RuntimeError,match="changed"):
        job.check_sources()


def test_mask_scope_and_cache_settings():
    recipe = example()
    clone = deepcopy(recipe)
    clone["decals"][0]["probability"] = 0
    clone["layers"][0]["roughness"] = .9
    clone["parameters"]["rust"]["base"] = .65
    assert maps.texture_settings(recipe)==maps.texture_settings(clone)
    clone["layers"][0]["mask"]="dust"
    assert maps.texture_settings(recipe)!=maps.texture_settings(clone)
    zones = {"bottom":np.array([[.1,.4,.7]],np.float32)}
    result = maps.mask(ROOT,dict(source="bottom",gain=2,invert=True),zones)
    np.testing.assert_allclose(result,[[1,1,.6]])
    np.testing.assert_allclose(zones["bottom"],[[.1,.4,.7]])


def test_packed_channels_survive_transparent_pixels(tmp_path):
    Image.new("RGBA",(4,4),(255,100,10,0)).save(tmp_path/"packed.png")
    for chan,expected in zip("RGBA",[255,100,10,0]):
        result = maps.mask(tmp_path,dict(source="packed.png",channel=chan),{})
        np.testing.assert_allclose(result,expected/255)
    Image.fromarray(np.full((8,8),32768,np.uint16)).save(tmp_path/"map.png")
    result = maps.mask(tmp_path,dict(source="map.png"),{})
    np.testing.assert_allclose(result,32768/65535)


def test_build_variants_opt_in(monkeypatch):
    from pipeline import cli
    calls = []
    def build(asset,target,*args):
        calls.append(("build",asset.name,target))
        return dict(run="ok",seconds=0,published=[])
    def after(ids,export=False):
        calls.append(("variants",ids[0],export))
        return dict(run="samples")
    monkeypatch.setattr(cli,"build",build)
    monkeypatch.setattr(variants,"variants",after)
    for flags,pipeline in [(["--until","export"],[("build","prop","export")]),
                          (["--all","--variants"],[("build","prop","all"),("variants","prop",False)]),
                          (["--until","export","--variants"],[("build","prop","export"),("variants","prop",True)])]:
        monkeypatch.setattr("sys.argv",["asset","build","prop",*flags])
        assert cli.main()==0
        assert calls==pipeline
        calls.clear()
    monkeypatch.setattr("sys.argv",["asset","build","prop","--until","mesh","--variants"])
    assert cli.main()==1 and not calls


def test_new_id_uses_mesh_profile_not_filename(tmp_path,monkeypatch):
    from pipeline import weather_maps
    monkeypatch.setattr(weather_maps,"checked",lambda j,k,s,n:n)
    job = Job(tmp_path,tmp_path/"assets/another_block","variants",verify=True)
    job.asset.mkdir(parents=True)
    (job.asset/"manifest.json").write_text('{"mesh":{}}')
    assert set(weather_maps.sources(job,"another_block"))=={"low","BaseColor","Roughness","NormalGL","AO"}
    assert set(weather_maps.sources(job,"second_chair","sofa"))=={"fields"}


def test_group_positions_and_defaults():
    m = load(ROOT/"assets/metal_container_01/manifest.json")
    m["id"] = "salvage_02"
    result = variants.group(m,dict(data=example()),dict(container=DEFAULT),2378,50,1)
    assert len({tuple(c["position"]) for c in result["copies"]})==50
    assert len({c["seed"] for c in result["copies"]})==50
    assert result["id"]=="salvage_02" and result["profile"]=="container"
    assert result["copies"][0]["values"]==variants.group(
        m,dict(data=example()),dict(container=DEFAULT),2378,1,0)["copies"][0]["values"]

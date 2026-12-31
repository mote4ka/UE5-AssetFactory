"""CPU contract for the P4 experiment, runnable without local bakes or UE."""
import ast
import json

import numpy as np
from PIL import Image
import pytest

from pipeline import weather_maps as maps, weathering as p4


def settings():
    return dict(dirt=[.12,.96],rust=dict(base=.63,sigma=.065,min=.50,max=.76),
                wetness=[0,.42],fade=[0,.66],abrasion=[.12,.95])


def test_live_weather_profiles():
    profiles = json.loads((p4.ROOT/"materials/weathering.json").read_text("utf-8"))
    for name in ("container","block","sofa","tire","bag"):
        assert len(p4.parameters(profiles["seed"],profiles[name]))==len(p4.CHANNELS)


def test_reproducible_primitive_data():
    points = [[i,0,0] for i in range(50)]
    rows = p4.copies("container",42891,settings(),points)
    assert rows==p4.copies("container",42891,settings(),points)
    assert rows[:5]==p4.copies("container",42891,settings(),points[:5])
    assert len({c["seed"] for c in rows})==50
    assert len({tuple(c["values"][:2]) for c in rows})==50
    assert p4.parameters(0,settings())!=p4.parameters(2**32-1,settings())
    for c in rows:
        assert len(c["values"])==len(p4.CHANNELS)
        for k,value in zip(p4.RANGES,c["values"][3:],strict=True):
            spec = settings()[k]
            lo,hi = (spec["min"],spec["max"]) if isinstance(spec,dict) else spec
            assert lo<=value<=hi


def test_paired_rust_only_changes_one_channel():
    params = settings()
    original = dict(params,rust=[.08,.99])
    slot = p4.CHANNELS.index("RustAmount")
    for seed in range(50):
        prev = p4.parameters(seed,original)
        current = p4.parameters(seed,params)
        assert current[:slot]==prev[:slot] and current[slot+1:]==prev[slot+1:]
        assert current[slot]==pytest.approx(p4.rust_amount(params["rust"],(prev[slot]-.08)/.91),abs=1e-6)


def test_gaussian_rust_is_bounded_without_piling_up_at_the_limits():
    spec = settings()["rust"]
    values = np.array([p4.rust_amount(spec,q) for q in np.arange(.0005,1,.001)])
    assert np.all(np.diff(values)>0)
    assert spec["min"]<values[0]<values[-1]<spec["max"]
    assert values.mean()==pytest.approx(spec["base"],abs=.001)
    assert .8*spec["sigma"]<values.std()<spec["sigma"]
    assert p4.rust_amount(dict(spec,sigma=0),.99)==spec["base"]
    assert p4.rust_amount(dict(spec,min=.5,max=.5,base=.5),.05)==.5
    assert p4.rust_amount(dict(spec,base=.5),.5)>.5


@pytest.mark.parametrize("bad",[{"base":True},{"base":np.nan},{"base":.9},{"sigma":-1},
                                {"sigma":np.inf},{"max":1.1},{"min":.8},{"limit":.3}])
def test_bad_rust_distribution(bad):
    spec = dict(settings()["rust"],**bad)
    with pytest.raises(ValueError,match="rust"):
        p4.parameters(1,dict(settings(),rust=spec))


def test_diagnostic_pairing():
    params = settings()
    copies = p4.copies("container",42891,params,[[0,0,0]]*50)
    plan = dict(groups=[dict(size=[128,88,122],copies=copies)],views={},steps=[])
    p4.rust_comparison(plan,params)
    assert len({tuple(c["mask_position"]) for c in copies})==50
    assert copies[4]["uniform_rust"]==pytest.approx(.825,abs=.001)
    assert plan["rust"]["slot"]==4
    assert [s["key"] for s in plan["steps"]][-2:]==["mask_uniform","mask_current"]


def test_visible_area_per_bin_excludes_background(tmp_path):
    a = np.zeros((960,1920,3),np.uint8)
    for i in range(50):
        y,x = (i//10)*192+40,(i%10)*192+40
        a[y:y+100,x:x+i,0] = 220
        a[y:y+100,x+i:x+100,1] = 205
    path = tmp_path/"mask.png"
    Image.fromarray(a).save(path)
    np.testing.assert_allclose(p4.mask_coverage(path),np.arange(50))
    # A perspective shift crosses the nominal boundary of the first column.
    a[:,:220] = np.roll(a[:,:220],70,axis=1)
    Image.fromarray(a).save(path)
    np.testing.assert_allclose(p4.mask_coverage(path),np.arange(50))
    a[:192,:220] = 0
    Image.fromarray(a).save(path)
    with pytest.raises(ValueError,match="masks"):
        p4.mask_coverage(path)


@pytest.mark.parametrize("seed",[-1,2**32,True,0.5])
def test_bad_seed(seed):
    with pytest.raises(ValueError,match="seed"):
        p4.parameters(seed,settings())


@pytest.mark.parametrize("pair",[[.7,.3],[False,1],[0,np.nan],[0,np.inf],[0,1.1],[1]])
def test_bad_interval(pair):
    with pytest.raises(ValueError,match="rust"):
        p4.parameters(1,dict(settings(),rust=pair))


def test_clean_steel_anchors():
    # x,y,z,nx,ny,nz,ao,curvature,part
    fields = np.array([[.15,.42,0,0,1,0,1,0,0],
                       [.15,.42,1,0,0,1,1,0,0],
                       [.335,.42,.5,0,1,0,.4,0,0],
                       [.15,.42,.5,0,1,0,1,0,0],
                       [.6,.42,.02,0,1,0,.2,.3,2]],np.float32)
    a = maps.zones("container",fields,1)
    np.testing.assert_allclose(a[:2,:3],[[1,0,0],[0,1,0]])
    assert a[2,2]==pytest.approx(.6)
    assert a[2,3]>a[3,3] and a[4,3]>a[3,3]
    assert 0<=a.min()<=a.max()<=1


def test_data_mask_keeps_rgb_without_abrasion():
    channels = np.zeros((2048,2048,4),np.float32)
    channels[::2,:,0] = 1
    channels[:,:,1] = .25
    out = maps.wear_image(channels)
    assert out.size==(1024,1024)
    assert out.getpixel((310,310))==(128,64,0,1)
    assert np.all(channels[:,:,3]==0)


def test_periodic_noise_independent_of_placement():
    data = np.asarray(maps.noise_tile())
    assert np.array_equal(data,np.asarray(maps.noise_tile()))
    assert np.std(data,axis=(0,1)).min()>20
    # Compare wrap derivative with ordinary neighbours in both directions.
    for axis in (0,1):
        a = np.moveaxis(data.astype(float),axis,0)
        assert np.mean(abs(a[0]-a[-1]))<1.6*np.mean(abs(np.diff(a,axis=0)))


def test_capture_schedule():
    views,steps = p4.schedule()
    assert len(steps)==len({s["key"] for s in steps})
    for mode in p4.MODES:
        samples = [s for s in steps if s.get("profile") and s["mode"]==mode]
        assert len(samples)==3 and {s["view"] for s in samples}=={"grid"}
    assert views["eye"]["eye"][2]==164 and views["car"]["eye"][2]==114
    assert [s["key"] for s in steps[-2:]]==["shift","restore"]


def test_gpu_requires_a_rendered_scene(tmp_path):
    p = tmp_path/"profile.csv"
    header = "EVENTS,GPUTime,GPU/Basepass\n"
    p.write_text(header+",5.2,.25\n"*160+header+"[Metadata],UE\n")
    assert p4.gpu_csv(p)==dict(frames=120,start=20,invalid_frames=0,median_ms=5.2,p95_ms=5.2,basepass_ms=.25)
    p.write_text(header+",5,.2\n"*30+",5,0\n"+",5,.2\n"*129)
    stats = p4.gpu_csv(p)
    assert stats["start"]==31 and stats["invalid_frames"]==1
    p.write_text(header+",5,.2\n"*159+",5,0\n"+",5,.2\n"*160)
    stats = p4.gpu_csv(p)
    assert stats["start"]==160 and stats["invalid_frames"]==1
    p.write_text(header+",5,.2\n"*80+",5,0\n"+",5,.2\n"*79)
    with pytest.raises(ValueError,match="continuous"):
        p4.gpu_csv(p)
    p.write_text(header+",5.2,.25\n"*20+",5.2,.25,0\n"*140+
                 "EVENTS,GPUTime,GPU/Basepass,LogCount\n[HasHeaderRowAtEnd],1\n")
    assert p4.gpu_csv(p)["basepass_ms"]==.25
    for capture in [header+",5,0\n"*160, header+",5,.2\n"*30,
                    header+",nan,.5\n"*160, "FrameTime,GPU/SlateUI\n5.2,.25\n"]:
        p.write_text(capture)
        with pytest.raises(ValueError):
            p4.gpu_csv(p)


def test_shift_must_change_one_surface_and_revert(tmp_path):
    a = np.zeros((960,1920),np.uint8)
    for key in ("procedural_eye","shift","restore"):
        Image.fromarray(a).save(tmp_path/(key+".png"))
    with pytest.raises(ValueError):
        p4.compare_shift(tmp_path)
    a[450:500,800:840] = 60
    Image.fromarray(a).save(tmp_path/"shift.png")
    assert p4.compare_shift(tmp_path)["changed"]==[0,2000,0]
    Image.fromarray(a).save(tmp_path/"restore.png")
    with pytest.raises(ValueError):
        p4.compare_shift(tmp_path)


@pytest.mark.parametrize("profile,part",[("sofa",2),("bag",1)])
def test_wood_and_tie_do_not_receive_wear(profile,part):
    fields = np.array([[.4,-.17,.43,0,0,1,.6,.35,part],[.4,-.17,.43,0,0,1,.6,.35,0]])
    locked,regular = maps.zones(profile,fields,1)
    assert np.all(locked==0) and regular.sum()>0


def test_block_lifting_eyes_have_full_edge_mask():
    fields = np.array([[0,0,.61,0,0,1,1,0,1],[0,0,.5,0,0,1,1,0,0]])
    assert maps.zones("block",fields,.65)[:,3].tolist()==[1,0]


def test_empty_library_comparison_without_extra_groups(tmp_path):
    assert p4.library_differences({"groups":[{}]},tmp_path)=={}


def test_library_difference_requires_each_copy(tmp_path):
    plan = dict(groups=[{},dict(profile="test",size=[60,50,80],
                                copies=[dict(position=[x,0,0]) for x in (100,0,-100)])],
                views={f"test_{key}":dict(eye=[0,-320,40],target=[0,0,40])
                       for key in p4.variations.HEIGHTS})
    for key in p4.variations.HEIGHTS:
        frame = np.zeros((960,1920),np.uint8)
        Image.fromarray(frame).save(tmp_path/f"baked_test_{key}.png")
        for x in (660,960,1260):
            frame[460:500,x-20:x+20] = 100
        Image.fromarray(frame).save(tmp_path/f"procedural_test_{key}.png")
    assert p4.library_differences(plan,tmp_path)["test_eye"]==[1600]*3
    frame[460:500,940:980] = 0
    Image.fromarray(frame).save(tmp_path/"procedural_test_car.png")
    with pytest.raises(ValueError,match="test_car"):
        p4.library_differences(plan,tmp_path)


def test_editor_scripts_parse():
    for name in ("weather_material","weathering"):
        ast.parse((p4.ROOT/"unreal"/(name+".py")).read_text("utf-8"))

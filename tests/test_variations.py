"""P3 planning and validation work on a clean checkout, without UE or a GPU."""
from copy import deepcopy

import numpy as np
from PIL import Image
import pytest

from pipeline import contract
from pipeline import variations as p3
from pipeline.batch import LIBRARY
from pipeline.jobs import Job


def layout():
    items = []
    for key in LIBRARY:
        m = contract.manifest(contract.ROOT/"assets"/key)
        items.append({"id": key, "size": m["mesh"]["dimensions_cm"]})
    return p3.layout(items)


def test_p3_three_copies_and_fixed_views():
    stations = layout()
    shots = p3.shots(stations)
    assert len(shots)==len({s["key"] for s in shots})==24
    assert {s["mode"] for s in shots}=={"base", "mi", "labels"}
    for i, row in enumerate(stations):
        surface = contract.manifest(contract.ROOT/"assets"/row["id"])["surface"]
        positions = [pos[0] for pos in row["positions"]]
        assert len(positions)==3
        assert all(x-y>row["size"][0] for x,y in zip(positions, positions[1:]))
        left, control, right = row["finishes"]
        assert len({v["RoughnessMultiplier"] for v in row["finishes"]})==3
        assert control["RoughnessMultiplier"]==surface["roughness_multiplier"]
        assert [view[2] for view in row["cameras"].values()]==[164, 114]
        if i==0:
            assert control["RoughnessMultiplier"]>left["RoughnessMultiplier"]>right["RoughnessMultiplier"]
            assert all(set(values)=={"RoughnessMultiplier"} for values in row["finishes"])
        else:
            assert control["Wetness"]==surface["wetness"]
            assert control["Tint"]==surface["tint"]
            assert left["Tint"]!=right["Tint"] and left["Wetness"]<right["Wetness"]
        for view in ("eye", "car"):
            modes = [s["mode"] for s in shots if s["station"]==i and s["view"]==view]
            assert modes==(["base","mi","labels"] if row["marks"] else ["base","mi"])


def test_p3_overprints_follow_visible_face_and_are_distinct():
    stations = layout()
    marks = [m for row in stations for m in row["marks"]]
    assert len(marks)==len({m["name"] for m in marks})==6
    assert {m["column"] for m in marks}=={0,2}
    assert [m["offset"][0] for m in marks]==[-50,-50,-16,-16,17,17]
    assert all(m["offset"][1]<0 for m in marks)
    assert all(m["size"][0]>37 and m["size"][1]>15 for m in marks[:2])
    images = [p3.graphic(m).tobytes() for m in marks]
    assert images==[p3.graphic(m).tobytes() for m in marks]
    assert len(set(images))==6


def test_p3_refuses_ambiguous_stencil():
    surface = contract.manifest(contract.ROOT/"assets"/LIBRARY[0])["surface"]
    for copies in (0, 2):
        bad = deepcopy(surface)
        bad["detail"]["decals"] *= copies
        with pytest.raises(ValueError, match="visible"):
            p3.marks(LIBRARY[0], bad, 45)


def test_memory_counts_shared_assets_once_and_rejects_missing():
    log = """[00:00][ 11] Texture2D /Game/P/T.T 1.20 3 62.50 0 0 0
[00:00][ 11] Texture2D /Game/Other/T.T 50 0 200 0 0 0
[00:00][ 11] Texture2D /Game/P/T.T:SubObject 150 0 250 0 0 0
[00:00][ 11] MaterialInstanceConstant /Game/P/MI.MI 3.40 6 1 0 0 0"""
    assert p3.memory(log, ["/Game/P/T", "/Game/P/T", "/Game/P/MI"])=={
        "assets":2, "NumKB":4.6, "ResExcKB":63.5}
    with pytest.raises(ValueError, match="Obj List"):
        p3.memory(log, ["/Game/P/T", "/Game/P/Missing"])


def test_compare_requires_change_on_both_sides(tmp_path):
    a,b = tmp_path/"a.png", tmp_path/"b.png"
    boxes = [(i,0,i+10,10) for i in (0,10,20)]
    pixels = np.zeros((10,30,3), np.uint8)
    Image.fromarray(pixels).save(a)
    for stop in (0,10,20):
        pixels[:, :stop] = 100
        Image.fromarray(pixels).save(b)
        with pytest.raises(ValueError, match="unchanged"):
            p3.difference(b,a,boxes)
    pixels[:] = 100
    Image.fromarray(pixels).save(b)
    with pytest.raises(ValueError, match="unchanged"):
        p3.difference(b,a,boxes)
    pixels[:, 10:20] = 5
    pixels[:, 20:] = 13
    Image.fromarray(pixels).save(b)
    assert p3.difference(b,a,boxes)["changed_pixels"]==[100,0,100]


def test_both_marks_required_on_each_bin():
    station = layout()[-1]
    changed = np.ones((960, 1920), dtype=bool)
    assert len(p3.check_marks(changed, station, "eye"))==4
    changed[:, :425] = False
    with pytest.raises(ValueError, match="paper_0"):
        p3.check_marks(changed, station, "eye")


def test_check_uses_projected_sizes_for_small_objects():
    for row in layout():
        for view in p3.HEIGHTS:
            left, control, right = p3.regions(row, view)
            assert 0<left[0]<left[2]<control[0]<960<control[2]<right[0]<right[2]<1920
            assert 0<control[1]<480<control[3]<960
            if row["id"]=="trash_bag_01" and view=="car":
                assert left[0]>640 and right[2]<1280


def test_stale_showcase_never_launches_editor_or_publishes(tmp_path, monkeypatch):
    project = tmp_path/"validation"/"AssetValidation.uproject"
    project.parent.mkdir()
    project.touch()
    config = project.parent/"Config"
    config.mkdir()
    (config/"DefaultEngine.example.ini").write_text("template")
    monkeypatch.setattr(p3, "ROOT", tmp_path)
    monkeypatch.setattr(contract, "settings", lambda:{})
    monkeypatch.setattr(contract, "project_file", lambda cfg:project)
    monkeypatch.setattr(p3.gallery, "collect", lambda *args:{"items":[]})
    monkeypatch.setattr(p3.gallery, "editor", lambda *args:pytest.fail("editor launched"))
    monkeypatch.setattr(Job, "publish", lambda self:pytest.fail("published"))
    with pytest.raises(RuntimeError, match="asset scene"):
        p3.variations()


def test_refuse_edited_showcase(tmp_path):
    project = tmp_path/"validation"/"AssetValidation.uproject"
    src = project.parent/"Content"/p3.gallery.LEVEL
    src.parent.mkdir(parents=True)
    src.write_bytes(b"edited")
    job = Job(tmp_path, tmp_path/"assets"/LIBRARY[0], "variations", verify=True)
    job.old = {"showcase":{"inputs":{}, "level":"old"}}
    with pytest.raises(RuntimeError, match="edited"):
        p3.copy_showcase(job, project, tmp_path/"sandbox", {})
    assert src.read_bytes()==b"edited"
    assert not (tmp_path/"sandbox").exists()


def test_shader_fallback_fails_the_experiment(tmp_path):
    with pytest.raises(RuntimeError, match="M_Overprint"):
        p3.measure({}, {}, tmp_path, "LogMaterial: Warning: /Game/BAF_P3/M_Overprint: Failed to compile Material")


def test_reject_bad_samples_and_camera_drift(tmp_path):
    shots = p3.shots(layout())
    shots = [shots[0],shots[10]]
    inputs = {"shots": shots}
    result = {"times_ms":{}, "cameras":{}}
    for i, shot in enumerate(shots):
        key = shot["key"]
        pixels = np.zeros((960, 1920), dtype=np.uint8)
        pixels[:, :960] = 128
        Image.fromarray(pixels).save(tmp_path/(key+".png"))
        result["times_ms"][key] = [8.4]*100
        result["cameras"][key] = [i, 0, 0, 0, 0, 0]
    with pytest.raises(ValueError, match="Camera drift"):
        p3.measure(inputs, result, tmp_path, "")
    result["times_ms"][key].append(20)
    with pytest.raises(ValueError, match="frame intervals"):
        p3.measure(inputs, result, tmp_path, "")

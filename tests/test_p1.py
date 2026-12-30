from copy import deepcopy
from pathlib import Path
import struct
import json

import pytest
from PIL import Image

from pipeline import build, comfy, contract, jobs, pin
from pipeline.unreal import packages, plan
from blender.geometry import low_step, topology


def manifest():
    return comfy.load(contract.ROOT/"assets/concrete_block_01/manifest.json")


@pytest.mark.parametrize("key,value", [
    ("id","../outside"),("stem","..."),("source.file","references/../out.png"),
    ("surface.material","../bad"),("surface.resolution",2048.0),("shape.seed",True),
    ("surface.roughness_multiplier",float("nan")),("mesh.collision","anything"),("mesh.nanite",True),
    ("ue.destination","/Game/Maps"),("mesh.target_triangles",0),
])
def test_bad_manifest(key,value):
    m = manifest()
    d = m
    *fields,name = key.split(".")
    for field in fields:
        d = d[field]
    d[name]=value
    with pytest.raises(ValueError):
        contract.manifest(Path("concrete_block_01"),lambda path:m)


def test_settings_are_local():
    m = manifest()
    original = deepcopy(m)
    contract.manifest(Path(m["id"]),lambda path:m)
    assert m==original
    assert build.uv_settings(dict(uv_gap=.018),dict(resolution=1024,bake_margin_px=16))["margin_px"]==8
    assert build.uv_settings(dict(uv_gap=.018),dict(resolution=2048,bake_margin_px=16))["margin_px"]==16
    with pytest.raises(ValueError):
        build.uv_settings(dict(uv_gap=0),m["surface"])


def test_lower_triangle_budget():
    profile = {"height":.578925, "foot":.57, "handle":.52,"knee":.19519767,
               "clearance":.06951, "recess":.038625,"top_half":.08246}
    dims = (1.8,.45,.65)
    step = low_step(dims,profile,12000)
    assert step>.055
    vertices,faces,uv,gap = topology(dims,step,.012,profile=profile)
    assert 0<len(faces)<=12000
    assert gap*1024>=16
    with pytest.raises(ValueError):
        low_step(dims,profile,1)


@pytest.mark.parametrize("field,expected",[
    ("MI",["MI"]),("ORM",["ORM"]),("SM",["SM"]),("scripts",[]),("engine",[])
])
def test_ue_write_set(field,expected):
    paths = packages(manifest())
    inputs = dict(SM="a",BC="b",N="c",ORM="d",MI=1,scripts=1,engine=1)
    before = dict.fromkeys(paths,"digest")
    previous = dict(packages=before.copy(),inputs=inputs.copy())
    assert plan(before,previous,inputs,paths)==(True,[])
    inputs[field] = 2
    assert plan(before,previous,inputs,paths)==(True,expected)
    before["MI"]="manual"
    with pytest.raises(RuntimeError,match="MI_ConcreteBlock_01"):
        plan(before,previous,inputs,paths)


def test_cold_and_partial_project():
    paths = packages(manifest())
    inputs = dict(SM="a",BC="b",N="c",ORM="d",MI=1)
    before = dict.fromkeys(paths)
    assert set(plan(before,{},inputs,paths)[1])==set(paths)
    before["MASTER"]="existing"
    assert "MASTER" not in plan(before,{},inputs,paths)[1]
    before["N"]="foreign"
    with pytest.raises(RuntimeError,match="T_ConcreteBlock_01_N"):
        plan(before,{},inputs,paths)


def job(tmp_path,**options):
    return jobs.Job(tmp_path,tmp_path/"assets/block","export",**options)


def data_step(j,name,content):
    return j.stage(name,{"content":content},[name],lambda:(j.work/name).write_text(content))


def test_cache_must_check_actual_bytes(tmp_path):
    with job(tmp_path).session() as j:
        data_step(j,"out","source")
    p = j.asset/"out"
    assert p.read_text()=="source"
    with job(tmp_path).session() as j:
        data_step(j,"out","source")
    assert not j.log["published"]
    assert j.log["stages"][0]["status"]=="skip"
    p.write_text("broken")
    with pytest.raises(ValueError,match="damaged"):
        with job(tmp_path,verify=True).session() as j:
            data_step(j,"out","source")
    assert p.read_text()=="broken"
    with job(tmp_path).session() as j:
        data_step(j,"out","source")
    assert j.log["stages"][0]["reason"]=="invalid output"
    assert p.read_text()=="source"


def test_repeated_resume_after_failures(tmp_path):
    with job(tmp_path).session() as j:
        data_step(j,"file1","first")
    for attempt in range(2):
        with pytest.raises(RuntimeError,match="crash"):
            with job(tmp_path,resume=True).session() as j:
                data_step(j,"file1","updated")
                if not attempt:
                    data_step(j,"file2","second")
                raise RuntimeError("crash")
        assert (j.asset/"file1").read_text()=="first"
        assert not (j.asset/"file2").exists()
    with job(tmp_path,resume=True).session() as j:
        data_step(j,"file1","updated")
        data_step(j,"file2","second")
    assert [s["status"] for s in j.log["stages"]]==["resume","resume"]
    assert (j.asset/"file1").read_text()=="updated"


def test_rollback_and_resume(tmp_path,monkeypatch):
    with job(tmp_path).session() as j:
        data_step(j,"original","old")
    original_state = j.state_file.read_bytes()
    replace = jobs.replace_file
    def fail(source,dest):
        if dest==j.state_file:
            raise OSError("no space")
        replace(source,dest)
    monkeypatch.setattr(jobs,"replace_file",fail)
    with pytest.raises(OSError,match="no space"):
        with job(tmp_path).session() as j:
            data_step(j,"original","new")
            data_step(j,"extra","added")
    assert j.state_file.read_bytes()==original_state
    assert (j.asset/"original").read_text()=="old"
    assert not (j.asset/"extra").exists()
    monkeypatch.setattr(jobs,"replace_file",replace)
    with job(tmp_path,resume=True).session() as j:
        data_step(j,"original","new")
        data_step(j,"extra","added")
    assert (j.asset/"original").read_text()=="new"


def test_stale_input_or_live_edit(tmp_path):
    source = tmp_path/"source"
    source.write_text("one")
    with pytest.raises(RuntimeError,match="input changed"):
        with job(tmp_path).session() as j:
            j.source(source)
            data_step(j,"file","out")
            source.write_text("two")
    with pytest.raises(RuntimeError,match="Output changed"):
        with job(tmp_path).session() as j:
            data_step(j,"file","new")
            (j.asset/"file").write_text("manual")
    assert (j.asset/"file").read_text()=="manual"


def test_recover_lost_submission_id():
    row = [1,"the-id",{},{"client_id":"matching"}]
    replies = {"/queue":{"queue_running":[[1,"other",{},{"client_id":"unrelated"}]],"queue_pending":[]},
               "/history?max_items=100":{"the-id":{"prompt":row}}}
    assert comfy.recover_id(replies.get,"matching")=="the-id"
    with pytest.raises(RuntimeError,match="Unknown submission"):
        comfy.recover_id(replies.get,"missing")
    replies["/queue"]["queue_pending"].append(row)
    assert comfy.recover_id(replies.get,"matching")=="the-id"


def test_new_shape_requires_approval_and_never_resubmits(tmp_path,monkeypatch):
    m = manifest()
    asset = tmp_path/"assets"/m["id"]
    folder = asset/"generated"
    folder.mkdir(parents=True)
    (asset/"references").mkdir()
    Image.new("RGBA",(1024,1024),(127,127,127,255)).save(asset/m["source"]["file"])
    (tmp_path/"workflows").mkdir()
    for graph in ("hy3d_20.inputs.json",m["shape"]["workflow"]):
        jobs.replace_file(contract.ROOT/"workflows"/graph,tmp_path/"workflows"/graph)
    jobs.write_json(asset/"manifest.json",m)
    monkeypatch.setattr(pin,"ROOT",tmp_path)
    calls = []

    def fake_run(generate,requested,pending,submitted):
        assert generate and requested==asset and not pending
        calls.append(m["shape"]["seed"])
        token = f"{len(calls):032x}"
        p = folder/f"{calls[-1]}_{token}.glb"
        buf = json.dumps({"meshes":[{"primitives":[{"attributes":{"POSITION":0}}]}],
                          "accessors":[{"count":3}]}).encode()
        buf += b" "*(-len(buf)%4)
        p.write_bytes(struct.pack("<4sIII4s",b"glTF",2,20+len(buf),len(buf),b"JSON")+buf)
        info = dict(contract.inputs(tmp_path,asset,m),job=token,prompt_id="fixture",triangles=1,
                    glb=p.name,glb_sha256=comfy.digest(p))
        jobs.write_json(folder/(token+".json"),info)
        submitted(info)
        return info
    monkeypatch.setattr(comfy,"run",fake_run)
    def attempt():
        with jobs.Job(tmp_path,asset,"mesh").session() as j:
            return build.approved(j,m)
    for count in range(1,4):
        for _ in range(2):
            with pytest.raises(RuntimeError,match="Review GLB"):
                attempt()
        assert len(calls)==count
        candidate = folder/f"{calls[-1]}_{count:032x}.glb"
        if count>1:
            with pytest.raises(FileExistsError):
                pin.pin(candidate,"test",asset)
        pin.pin(candidate,"test",asset,replace=count>1)
        assert attempt()[1]==candidate
        assert len(list((folder/"history").glob("*.json")))==count-1
        if count==1:
            m["shape"]["seed"]+=1
            jobs.write_json(asset/"manifest.json",m)
        if count==2:
            Image.new("RGBA",(1024,1024),(0,127,127,255)).save(asset/m["source"]["file"])


def test_lost_prompt_uses_prior_receipt(tmp_path,monkeypatch):
    m = manifest()
    j = job(tmp_path)
    folder = j.asset/"generated"
    folder.mkdir(parents=True)
    pending = dict(job="1"*32,state="submitting",seed=123)
    jobs.write_json(folder/(pending["job"]+".json"),pending)
    monkeypatch.setattr(contract,"inputs",lambda *_:dict(seed=123))
    monkeypatch.setattr(j,"source",lambda _: "hash")
    def recover(generate,asset,record,submitted):
        assert record==pending
        raise RuntimeError("checked prior job")
    monkeypatch.setattr(comfy,"run",recover)
    with pytest.raises(RuntimeError,match="checked prior job"):
        with j.session():
            build.approved(j,m)
    assert j.log["processes"]==[dict(name="comfy",submission=False)]


def test_case_insensitive_ue_collision(tmp_path):
    for name in ("two","three"):
        m = manifest()
        stem = "New_Block" if name=="two" else "new_block"
        m["id"],m["stem"]=name,stem
        m["ue"]["destination"]="/Game/Environment/Props/"+stem
        jobs.write_json(tmp_path/name/"manifest.json",m)
    with pytest.raises(ValueError,match="Duplicate UE stem"):
        contract.manifest(tmp_path/"two")


def test_partial_bake_never_reused(tmp_path):
    with job(tmp_path).session() as j:
        data_step(j,"normal","good")
    def break_bake():
        (j.work/"normal").write_bytes(b"partial")
        raise RuntimeError("interrupted Cycles fixture")
    with pytest.raises(RuntimeError,match="interrupted Cycles"):
        with job(tmp_path).session() as j:
            j.stage("normal",dict(content="better"),["normal"],break_bake)
    assert (j.asset/"normal").read_text()=="good"
    with job(tmp_path,resume=True).session() as j:
        data_step(j,"normal","better")
    assert j.log["stages"][0]["status"]=="built"
    assert (j.asset/"normal").read_text()=="better"


def test_capture_failure_after_mi_write_cannot_modify_live_packages(tmp_path,monkeypatch):
    from pipeline import unreal

    m = manifest()
    paths = packages(m)
    asset = tmp_path/"assets"/m["id"]
    project = tmp_path/"validation/AssetValidation.uproject"
    exe = tmp_path/"Engine/Binaries/Win64/UnrealEditor-Cmd.exe"
    for path in [exe, exe.parents[2]/"Build/Build.version",project,project.parent/"Config/DefaultEngine.example.ini",
                 *(tmp_path/"unreal"/p for p in ("af_job.py","import_asset.py","capture.py"))]:
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text("fixture")
    before = {}
    for key,p in paths.items():
        dest = project.parent/"Content"/p
        dest.parent.mkdir(parents=True,exist_ok=True)
        dest.write_text("good")
        before[key] = jobs.actual(dest)
    outputs = dict(SM="a",BC="b",N="c",ORM="d")
    j = jobs.Job(tmp_path,asset,"all")
    jobs.write_json(j.state_file,{"ue":dict(inputs=dict(outputs,MI=1),packages=before,previews={})})
    m["surface"]["roughness_multiplier"]=.8
    original = j.state_file.read_bytes()
    phases = []
    def editor(job,cfg,target,phase):
        assert target!=project
        phases.append(phase)
        mi = target.parent/"Content"/paths["MI"]
        if phase=="import":
            mi.write_text("updated")
            return dict(assets=["/Game/"+paths["MI"].with_suffix("").as_posix()+".MI_ConcreteBlock_01"])
        assert mi.read_text()=="updated"
        if phase=="verify":
            return dict(engine="test",checks={"MI_RoughnessMultiplier":dict(observed=.8)})
        raise RuntimeError("capture interrupted")
    monkeypatch.setattr(contract,"project_file",lambda cfg:project)
    monkeypatch.setattr(unreal,"invoke",editor)
    with pytest.raises(RuntimeError,match="capture interrupted"):
        with j.session():
            unreal.update(j,dict(unreal=exe),m,outputs)
    assert phases==["import","verify","capture"]
    assert before==unreal.inventory(project.parent/"Content",paths)
    assert original==j.state_file.read_bytes() and not j.log["published"]


def test_rule_revision_reimports_only_its_target():
    paths = packages(manifest())
    inputs = dict(SM="a",BC="b",N="c",ORM="d",MI=1)
    before = dict.fromkeys(paths,"digest")
    old = dict(packages=before.copy(),inputs=inputs.copy())
    assert plan(before,old,dict(inputs,import_rules={"N":2}),paths)==(True,["N"])


@pytest.mark.parametrize("defect",["none","plinth","one_foot","asymmetric","no_walls"])
def test_open_bottom_needs_measurable_outline(defect):
    from blender.profile_fit import support_outline
    def ray(src,direction,axis):
        x,sign,z = src
        assert direction==(0,-sign,0) and axis==1
        edge = .61 if x<0 and defect=="asymmetric" else .542
        solid = (abs(x)>=edge or z>=.078 or defect=="plinth")
        if defect=="no_walls" or (x<-.65 and defect=="one_foot"):
            solid = False
        return sign*.224 if solid else None
    if defect=="none":
        result = support_outline(ray)
        assert result=={"heights":[.078]*10,"feet":[.542]*4}
    else:
        with pytest.raises(ValueError):
            support_outline(ray)


def test_closed_bottom_keeps_original_profile():
    from blender.profile_fit import fit
    samples = dict(top_z=[(0,.54),(.15,.58),(.32,.58),(.49,.58),(.52,.65),(.7,.58)],
                   bottom_z=[(-.48,.069), (0,.069),(.49,.069),(.57,.034),(.58,.005)],
                   halfwidth=[(.15,.224),(.27,.194),(.55,.093),(.57,.082)])
    profile = fit(samples)
    assert profile["foot"]==.57 and profile["clearance"]==.069


def test_recovery_rejects_journal_pointing_at_manifest(tmp_path):
    j = job(tmp_path,resume=True)
    jobs.write_json(j.tx.journal,dict(id="bad",files=[dict(path="assets/block/manifest.json")]))
    with pytest.raises(ValueError,match="Unexpected publication target"):
        with j.session():
            pytest.fail("invalid transaction was accepted")

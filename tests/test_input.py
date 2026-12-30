import json
from pathlib import Path
import struct

from PIL import Image
import pytest

from pipeline.comfy import loopback, validate_glb
from pipeline.reference import isolate


def test_foreground_bounds():
    mask, image = isolate(Image.new("RGB",(200,100),(83,80,74)),[(5,5),(95,5),(95,45),(5,45)],100)
    assert mask.size == (200,100)
    assert image.mode=="RGBA"
    assert image.size==(1024,1024)
    left,top,right,bottom = image.getchannel("A").getbbox()
    assert left+right==1024
    assert abs(top+bottom-1024)<=1
    assert right-left==880


@pytest.mark.parametrize("url", ["http://10.0.0.8:8188","https://example.com","http://127.0.0.1@example.com/","http://127.0.0.1/x"])
def test_local_only(url):
    with pytest.raises(ValueError):
        loopback(url)
    assert loopback("http://127.0.0.1:8188/")=="http://127.0.0.1:8188"


def test_glb_rejects_empty_and_incomplete(tmp_path):
    target = tmp_path/"x.glb"
    for count in (0,3):
        data = {"meshes":[{"primitives":[{"attributes":{"POSITION":0},"indices":1}]}],
                "accessors":[{"count":3},{"count":count}]}
        buf = json.dumps(data).encode()
        buf += b" "*(-len(buf)%4)
        head = struct.pack("<4sIII4s",b"glTF",2,20+len(buf),len(buf),b"JSON")
        target.write_bytes(head+buf)
        if count:
            assert validate_glb(target)==1
        else:
            with pytest.raises(ValueError):
                validate_glb(target)
        target.write_bytes(head+buf[:-1])
        with pytest.raises(ValueError):
            validate_glb(target)


def test_pinned_input_bindings():
    root = Path(__file__).resolve().parents[1]
    manifest = json.loads((root/"assets/concrete_block_01/manifest.json").read_text("utf-8"))
    graph = json.loads((root/"workflows"/manifest["shape"]["workflow"]).read_text())
    inputs = json.loads((root/"workflows/hy3d_20.inputs.json").read_text())
    for name in ("seed","image","prefix","checkpoint"):
        node,key = inputs[name]
        assert key in graph[node]["inputs"]
    for node in graph.values():
        for value in node["inputs"].values():
            if isinstance(value,list):
                assert value[0] in graph
        assert node["class_type"] not in ("SaveImage","APIKey")

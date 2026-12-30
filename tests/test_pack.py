from PIL import Image
import pytest

from pipeline.pack import pack_pbr


@pytest.fixture
def maps(tmp_path):
    base = Image.new("RGB", (2, 2))
    base.putdata([(1, 23, 45), (255, 0, 0), (0, 0, 0), (79, 45, 154)])
    base.save(tmp_path / "BaseColor.png")
    Image.new("RGB", (2, 2), (128, 64, 238)).save(tmp_path / "NormalGL.png")
    for name, value in (("AO", 230), ("Roughness", 153), ("Metallic", 0)):
        Image.new("L", (2, 2), value).save(tmp_path / (name + ".png"))
    return tmp_path


def test_packing(maps):
    out = pack_pbr(maps, maps / "out", "Sample", 2)
    for tag, value in (("ORM", (230, 153, 0)), ("N", (128, 191, 238))):
        with Image.open(out[tag]) as image:
            assert image.tobytes() == bytes(value) * 4
    with Image.open(maps / "BaseColor.png") as original, Image.open(out["BC"]) as result:
        assert result.tobytes() == original.tobytes()


@pytest.mark.parametrize("mode,size", [("L", (1, 2)), ("RGB", (2, 2))])
def test_bad_input_preserves_output(maps, mode, size):
    dest = maps / "out"
    files = pack_pbr(maps, dest, "Sample", 2)
    before = [f.read_bytes() for f in files.values()]
    Image.new(mode, size).save(maps / "Metallic.png")
    Image.new("RGB", (2, 2), (45, 67, 89)).save(maps / "BaseColor.png")
    with pytest.raises(ValueError, match="Metallic"):
        pack_pbr(maps, dest, "Sample", 2)
    assert before == [f.read_bytes() for f in files.values()]
    with pytest.raises(ValueError):
        pack_pbr(maps, maps / "empty", "Sample", 2)
    assert not (maps / "empty").exists()

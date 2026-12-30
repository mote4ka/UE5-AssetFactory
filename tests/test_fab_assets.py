"""Offline Fab integration. No network, editor installation or third-party scans required."""
from argparse import ArgumentParser
from io import BytesIO
import json
from pathlib import Path
from zipfile import ZipFile

import numpy as np
from PIL import Image
import pytest

from pipeline import fab, fab_layers as layers, fab_library as library, fab_mesh, contract
from pipeline.fab_client import FabError

UID = "f3886d7c-0698-49c5-ba07-d5d86e463876"
FBX = b"Kaydara FBX Binary  \x00\x1a\x00"


def texture(archive, name, size=(4, 2), mode="L", value=128):
    buf = BytesIO()
    Image.new(mode, size, value).save(buf, "PNG")
    archive.writestr("../../scan_2K_" + name + ".png", buf.getvalue())


def fixture(path, area="2x1 m", opacity=True):
    with ZipFile(path, "w") as archive:
        archive.writestr("meta.json", json.dumps({"meta": [{"key": "scanArea", "value": area}]}))
        texture(archive, "BaseColor", mode="RGB", value=(18, 19, 20))
        texture(archive, "Roughness")
        texture(archive, "Displacement")
        if opacity:
            texture(archive, "Opacity")
    return path


def test_reject_wrong_zip_type_and_crc(tmp_path):
    path = fixture(tmp_path / "source.zip")
    with pytest.raises(FabError, match="fbx"):
        library.publish(tmp_path, UID, "fbx", "local", 50000, local=path)
    assert not library.directory(tmp_path, UID, "fbx", "local").exists()
    data = path.read_bytes()
    path.write_bytes(data.replace(b"scanArea", b"ScanArea"))
    with pytest.raises(FabError, match="CRC"):
        library.validate_payload(path, "texture-set")


def test_invalid_directory_and_duplicate_member(tmp_path):
    path = fixture(tmp_path / "source.zip")
    with ZipFile(path, "a") as archive:
        archive.writestr("data/", b"invalid")
    with pytest.raises(FabError, match="каталога"):
        library.validate_payload(path, "texture-set")
    with ZipFile(fixture(path), "a") as archive, pytest.warns(UserWarning, match="Duplicate name"):
        archive.writestr("meta.json", "{}")
    with pytest.raises(FabError, match="повторяющиеся"):
        library.validate_payload(path, "texture-set")


def test_fixed_mesh_names_and_duplicate_lod(tmp_path):
    path = tmp_path / "source.zip"
    out = tmp_path / "export"
    out.mkdir()
    with ZipFile(path, "w") as archive:
        archive.writestr("../another.fbx", FBX)
        archive.writestr("plugin.py", "raise RuntimeError")
        texture(archive, "Roughness")
    library.validate_payload(path, "fbx")
    assert fab_mesh.unpack(path, out) == {"Roughness": [4, 2]}
    assert {p.name for p in out.iterdir()} == {"mesh.fbx", "Roughness.png"}
    assert (out / "mesh.fbx").read_bytes() == FBX
    assert not (tmp_path / "another.fbx").exists()
    with ZipFile(path, "a") as archive:
        archive.writestr("second.fbx", FBX)
    with pytest.raises(FabError, match="LOD"):
        fab_mesh.unpack(path, out)


def test_cli_mesh_offline_and_modified_result(tmp_path, monkeypatch):
    path = tmp_path / "raw.fbx"
    path.write_bytes(FBX)
    library.publish(tmp_path, UID, "fbx", "local", 50000, local=path)
    monkeypatch.setattr(contract, "settings", lambda: dict(blender="blender", timeout_s=10))
    parser = ArgumentParser()
    fab.add_commands(parser.add_subparsers())
    args = parser.parse_args(["fab", "mesh", UID, "--local", "--normal", "opengl"])
    calls = []

    def render(argv, **kwargs):
        calls.append(argv)
        assert "--disable-autoexec" in argv and argv[-1] == "opengl"
        out = Path(argv[-2])
        (out / "metrics.json").write_text('{"triangles":2}', "utf-8")
        (out / "mesh.blend").write_bytes(b"fixture")
        Image.new("RGB", (4, 2)).save(out / "preview.png")
        return fab_mesh.subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(fab_mesh.subprocess, "run", render)
    result = fab.run(args, tmp_path)
    assert result["triangles"] == 2 and result["maps"] == {}
    assert fab.run(args, tmp_path)["cached"]
    report = tmp_path / result["path"] / "report.json"
    original = report.read_bytes()
    report.write_text(json.dumps(dict(result, triangles=0, variant=17)), "utf-8")
    with pytest.raises(FabError, match="результат"):
        fab.run(args, tmp_path)
    report.write_bytes(original)
    (tmp_path / result["path"] / "mesh.blend").write_bytes(b"manual")
    with pytest.raises(FabError, match="результат"):
        fab.run(args, tmp_path)
    assert len(calls) == 1


def test_rectangular_scan_and_missing_mask(tmp_path):
    path = fixture(tmp_path / "source.zip", opacity=False)
    maps, size = layers.read_scan(path, "cracks")
    assert maps.shape == (2, 4, 5) and size == (2, 1)
    with pytest.raises(FabError, match="Opacity"):
        layers.read_scan(path, "moss")
    with pytest.raises(FabError, match="scanArea"):
        layers.read_scan(fixture(tmp_path / "other.zip", area="1x1 m"), "cracks")


def test_metric_sampling_and_linear_channels():
    pixels = np.zeros((2, 4, 5), np.uint8)
    pixels[0, 1] = 255
    pixels[1, 0] = 127
    # Pixel centres, a 50:50 blend and a full wrap in physical metres on each axis.
    values = layers.sample((pixels, (2., 1.)), np.array([.25, .75, .50, 2.75, .25]),
                           np.array([-.25, -.25, -.25, .75, .25]))
    np.testing.assert_allclose(values[:, 3], [0, 1, .5, 1, 127 / 255], atol=1e-6)
    assert round(float(layers.srgb(values[2, 0]))) == 188
    np.testing.assert_allclose(layers.srgb(values[4, :3]), 127, atol=1e-4)


def test_masks_exclude_steel_and_keep_moss_at_ground():
    data = np.zeros((3, 10), np.float32)
    data[:, 4] = 1
    data[1, 8] = 1
    data[2, 2] = .65
    base = np.full((3, 3), 110, np.uint8)
    rough = np.array([.4, .45, .5], np.float32)
    table = np.full((64, 64, 64), .7, np.float32)
    scans = {role: (np.full((2, 2, n), 255, np.uint8), (1., 1.))
             for role, n in zip(layers.ROLES, (5, 6))}
    settings = {k: dict(strength=.8, relief_mm=2, tint_linear=[1, 1, 1]) for k in layers.ROLES}
    rgb, r, h, weights = layers.mix(data, base, rough, scans, settings, table)
    np.testing.assert_allclose(weights.sum(axis=1), [1, 0, 1])
    assert weights[0, 2] > 0 and weights[2, 2] == 0 and weights[2, 1] > 0
    np.testing.assert_array_equal(rgb[1], base[1])
    assert h[0] > 0 and h[1] == 0 and r[1] == rough[1]
    settings["cracks"]["strength"] = 0
    table.fill(.4)
    masked = layers.mix(data, base, rough, scans, settings, table)
    scans["cracks"][0][:, :, 4] = 0
    for actual, expected in zip(layers.mix(data, base, rough, scans, settings, table), masked):
        np.testing.assert_array_equal(actual, expected)
    settings["moss"]["strength"] = 0
    rgb, r, h, _ = layers.mix(data, base, rough, scans, settings, table)
    np.testing.assert_array_equal(rgb, base)
    np.testing.assert_array_equal(rough, r)
    assert not np.any(h)


def test_pinned_layer_validation(tmp_path):
    row = dict(uid=UID, file=2, sha256="0" * 64, strength=.9, tint_linear=[1, 1, 1], relief_mm=3)
    surface = dict(detail={"seed": 1}, fab_layers=dict(cracks=row, moss=row),
                   material="demo", tile_size_m=1)
    layers.validate(surface, None)
    with pytest.raises(ValueError):
        layers.validate(surface, "bag")
    for key, bad in (("uid", ".."), ("strength", 1.1), ("file", True), ("tint_linear", [1, 1]),
                     ("sha256", "z" * 64), ("relief_mm", float("nan"))):
        with pytest.raises(ValueError):
            layers.validate(dict(surface, fab_layers=dict(cracks=dict(row, **{key: bad}), moss=row)), None)
    folder = tmp_path / "materials/demo"
    (folder / "maps").mkdir(parents=True)
    maps = {}
    for name in ("BaseColor", "Roughness"):
        file = folder / ("maps/" + name + ".png")
        Image.new("L", (2, 2)).save(file)
        maps[name] = {"sha256": library.digest(file)}
    (folder / "source.json").write_text(json.dumps(dict(id="demo", tile_size_m=1, maps=maps)), "utf-8")
    with pytest.raises(FabError, match="архив"):
        layers.sources(tmp_path, surface)
    record = library.publish(tmp_path, UID, "texture-set", 2, 50000, local=fixture(tmp_path / "a.zip"))
    with pytest.raises(FabError, match="SHA-256"):
        layers.sources(tmp_path, surface)
    row["sha256"] = record["sha256"]
    assert set(layers.sources(tmp_path, surface)) == set(layers.ROLES)

"""Offline release checks. Building the actual launcher requires Windows x64."""
from io import BytesIO
import tomllib
from zipfile import ZipFile

import pytest

from windows import build


def test_runtime_pins():
    lock = tomllib.loads((build.ROOT / "uv.lock").read_text("utf-8"))
    wheels = list(build.wheels(lock))
    assert {url.split("/")[-1].split("-")[0] for url, _ in wheels} == {"numpy", "pillow"}
    assert len(wheels) == 2
    for url, digest in [build.EMBED, *wheels]:
        assert url.startswith("https://")
        assert len(bytes.fromhex(digest)) == 32


def test_release_inputs(tmp_path):
    required = ("catalog/megascans.json.gz", "pipeline/fab_snapshot.py", "windows/portable.py", "windows/launcher.c", "setup_workspace.py",
                "validation/Config/DefaultEngine.example.ini", "assets/tire_01/manifest.json",
                "materials/recipes/container.json", "unreal/variants.hlsl", "pipeline/cli.py",
                "workflows/hy3d_20.api.json", "pipeline/variant_review.html", "pipeline/fab_index.py")
    local = ("catalog/private.json.gz", "config.local.toml", "validation/Config/DefaultEngine.ini",
             "validation/Content/foo.uasset", "assets/tire_01/reports/p1/result.json",
             "assets/tire_01/generated/selected.json", "materials/a/maps/input.png",
             ".local/weights.safetensors", "runtime/test.json", "runtime/fab/megascans/catalog.sqlite3",
             "runtime/fab/previews/uid/preview.png", ".env")
    with ZipFile(BytesIO(), "w") as archive:
        for name in (*required, *local):
            archive.writestr(name, "test")
        build.extract(archive, tmp_path, project=True)
    assert {p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*") if p.is_file()} == set(required)


def test_archive_rejects_parent_paths(tmp_path):
    with ZipFile(BytesIO(), "w") as archive:
        archive.writestr("../outside", "bad")
        with pytest.raises(ValueError, match="Invalid archive entry"):
            build.extract(archive, tmp_path)


def test_corrupt_cached_download_is_rejected(monkeypatch, tmp_path):
    monkeypatch.setattr(build, "CACHE", tmp_path)
    (tmp_path / "package.zip").write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        build.verified("https://example.invalid/package.zip", "0" * 64)

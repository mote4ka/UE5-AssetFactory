"""Fab CLI and download tests with synthetic public metadata and in-memory files."""
from argparse import ArgumentParser
from contextlib import contextmanager
import http.client
from io import BytesIO
import json
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
from zipfile import ZipFile

from PIL import Image
import pytest

from pipeline import fab, fab_auth, fab_client as api, fab_library as library, cli, contract
from pipeline.comfy import load

UID = "f3886d7c-0698-49c5-ba07-d5d86e463876"
CDN = "https://emp-fastly-stitched.epicgamescdn.com/a.zip?signed=mock-private"


def item(fmt="texture-set"):
    return {"uid": UID, "title": "Synthetic", "isFree": True, "isMature": False,
            "user": {"sellerId": api.QUIXEL, "sellerName": "Quixel Megascans"},
            "licenses": [{"name": "Personal", "slug": "personal", "group": "standard", "isFree": True}],
            "assetFormats": [{"assetFormatType": {"code": fmt}}],
            "thumbnails": [{"images": [{"url": "https://media.fab.com/a.png", "width": 640}]}]}


def source_zip(area="2x2 m", rough=True):
    buf = BytesIO()
    with ZipFile(buf, "w") as archive:
        archive.writestr("scan.json", json.dumps({"meta": [{"key": "scanArea", "value": area}]}))
        archive.writestr("../../other.txt", "never unpack")
        image = BytesIO()
        Image.new("RGB", (16, 16), (90, 90, 90)).save(image, "JPEG")
        archive.writestr("maps/Fab_2K_BaseColor.jpg", image.getvalue())
        if rough:
            archive.writestr("maps/Fab_2K_Roughness.jpg", image.getvalue())
    return buf.getvalue()


def invoke(root, *argv):
    parser = ArgumentParser()
    fab.add_commands(parser.add_subparsers())
    args = parser.parse_args(["fab", *argv])
    return fab.run(args, root)


def test_cli_search(monkeypatch, capsys):
    def get(url, *, authorization):
        assert not authorization
        parsed = urlsplit(url)
        assert parsed.path == "/p/agents/listings/search"
        assert parse_qs(parsed.query) == {"sellers": [api.QUIXEL], "q": ["бетон & stone"],
                                         "asset_formats": ["texture-set"], "is_free": ["true"],
                                         "count": ["2"], "listing_content_type": ["single-asset"]}
        return {"results": [item()], "cursors": {"next": "page2"}}
    monkeypatch.setattr(api, "request_json", get)
    monkeypatch.setattr(contract, "settings", lambda: pytest.fail("No machine configuration needed"))
    monkeypatch.setattr(cli.sys, "argv", ["asset", "fab", "search", "бетон & stone",
                                        "--quixel", "--free", "--format", "texture-set", "--count", "2"])
    assert cli.main() == 0
    data = json.loads(capsys.readouterr().out)
    assert data["nextCursor"] == "page2"
    assert data["results"][0]["uid"] == UID


def test_browser_manual_only(monkeypatch, tmp_path):
    urls = []
    monkeypatch.setattr(fab_auth, "open_browser", urls.append)
    invoke(tmp_path, "open")
    invoke(tmp_path, "open", api.SITE + UID)
    assert urls == ["https://www.fab.com/library", api.SITE + UID]


@pytest.mark.parametrize("bad", ["", "../not-a-uid", "http://example.org/" + UID, UID + "/x"])
def test_listing_validation(bad):
    with pytest.raises(ValueError):
        api.listing_id(bad)


def test_download_needs_consent_and_free_offers(monkeypatch):
    client = api.Client()
    monkeypatch.setattr(client, "_get", lambda *a, **k: pytest.fail("sent a premature request"))
    with pytest.raises(api.FabError, match="accept"):
        client.files(item(), "texture-set")
    with pytest.raises(api.FabError, match="формат"):
        client.files(item(), "fbx", agreed=True)
    mixed = item()
    mixed["licenses"].append({"slug": "professional", "group": "standard", "isFree": False})
    with pytest.raises(api.FabError, match="лицензии"):
        client.files(mixed, "texture-set", agreed=True)
    with pytest.raises(api.FabError):
        client.files(dict(item(), isFree=False), "texture-set", agreed=True)


def test_authenticated_account_checks_consent_on_fab(monkeypatch):
    def get(url, *, authorization):
        assert authorization == "Bearer mock"
        assert url == api.API + f"listings/{UID}/download-info?asset_format=fbx"
        return {"downloadInfo": [{"downloadUrl": CDN, "name": "model.fbx", "fileSize": 103}]}

    monkeypatch.setattr(api, "request_json", get)
    files = api.Client("mock").files(dict(item("fbx"), isFree=False), "fbx")
    assert files[0]["name"] == "model.fbx"


@pytest.mark.parametrize("remote", ["http://media.fab.com/a", "https://evilfab.com",
                                    "https://www.fab.com:8080/a", "https://foo@www.fab.com/a",
                                    "https://127.0.0.1/a", "https://fab.com.external.org/q"])
def test_refuse_non_cdn_origins(remote):
    with pytest.raises(api.FabError):
        api.check_cdn(remote)


def test_cdn_redirect_rechecked_and_anonymous(monkeypatch):
    calls = []

    def request(req, timeout):
        assert req.get_header("Authorization") is None
        calls.append(req.full_url)
        raise HTTPError(CDN, 302, "redirect", {"Location": "https://example.org/"}, BytesIO())
    monkeypatch.setattr(api, "build_opener", lambda *_: SimpleNamespace(open=request))
    with pytest.raises(api.FabError) as error, api.media_stream(CDN):
        pytest.fail()
    assert calls == [CDN] and "mock-private" not in str(error.value)


def test_real_shape_download_offline_reuse_and_map_import(monkeypatch, tmp_path):
    buf = source_zip()
    fab_auth.accept(tmp_path, "yes")

    def get(url, *, authorization):
        assert not authorization
        if url == api.API + "listings/" + UID:
            return item()
        assert url.endswith("download-info?asset_format=texture-set&user_accepted_eula=true")
        return {"downloadInfo": [
            {"name": "2k.zip", "fileSize": len(buf), "assetFormat": "asset-format/texture-set",
             "extension": None, "isMainFile": None, "downloadUrl": CDN},
            {"name": "1k.zip", "fileSize": 100, "downloadUrl": CDN}]}

    @contextmanager
    def media(url):
        assert url == CDN
        with BytesIO(buf) as stream:
            stream.headers = {"Content-Length": str(len(buf))}
            yield stream

    monkeypatch.setattr(api, "request_json", get)
    monkeypatch.setattr(library, "media_stream", media)
    variants = invoke(tmp_path, "files", UID)
    assert [f["name"] for f in variants] == ["1k.zip", "2k.zip"]
    args = ("download", UID, "--file", "2")
    record = invoke(tmp_path, *args)
    assert record["name"] == "2k.zip"
    assert invoke(tmp_path, "library") == [record]
    assert "mock-private" not in json.dumps([variants, record])
    monkeypatch.setattr(api, "request_json", lambda *a, **kw: pytest.fail("cache used network"))
    assert invoke(tmp_path, *args)["cached"]
    cmd = ("material", UID, "--file", "2")
    result = invoke(tmp_path, *cmd)
    assert invoke(tmp_path, *cmd) == result
    assert contract.identifier(result["surface"]["material"]).startswith("fab_")
    assert result["surface"]["tile_size_m"] == 2.0
    folder = tmp_path / result["path"]
    assert load(folder / "source.json")["archive_sha256"] == record["sha256"]
    assert not list(tmp_path.rglob("other.txt"))
    for name, mode in (("BaseColor", "RGB"), ("Roughness", "L")):
        with Image.open(folder / "maps" / (name + ".png")) as im:
            assert im.mode == mode and im.size == (16, 16)
    with pytest.raises(FileExistsError):
        invoke(tmp_path, *cmd, "--tile-size-m", "3")
    (tmp_path / record["path"]).write_bytes(b"modified")
    with pytest.raises(api.FabError, match="изменена"):
        invoke(tmp_path, *args)


def test_manual_model_and_texture_import(tmp_path):
    local = tmp_path / "rock.fbx"
    local.write_bytes(b"Kaydara FBX Binary  \x00\x1a\x00")
    out = invoke(tmp_path, "import", UID, str(local), "--format", "fbx")
    assert (tmp_path / out["path"]).read_bytes() == local.read_bytes()
    with pytest.raises(FileExistsError):
        invoke(tmp_path, "import", UID, str(local), "--format", "fbx")
    archive = tmp_path / "scan.zip"
    archive.write_bytes(source_zip("2x4 m"))
    invoke(tmp_path, "import", UID, str(archive))
    with pytest.raises(api.FabError, match="tile-size"):
        invoke(tmp_path, "material", UID, "--local")
    result = invoke(tmp_path, "material", UID, "--local", "--tile-size-m", "1.5")
    assert result["surface"]["tile_size_m"] == 1.5


def test_incomplete_archive_does_not_publish_maps(tmp_path):
    archive = tmp_path / "scan.zip"
    archive.write_bytes(source_zip(rough=False))
    invoke(tmp_path, "import", UID, str(archive))
    with pytest.raises(api.FabError, match="Roughness"):
        invoke(tmp_path, "material", UID, "--local")
    assert not list((tmp_path / "materials").iterdir())


def test_failed_download_is_atomic(tmp_path, monkeypatch):
    @contextmanager
    def broken(url):
        class Incomplete:
            headers = {}
            def read(self, size):
                raise http.client.IncompleteRead(b"mock-private")
        yield Incomplete()

    monkeypatch.setattr(library, "media_stream", broken)
    with pytest.raises(api.FabError, match="прервана"):
        library.publish(tmp_path, UID, "texture-set", 1, 200, item=item(),
                        remote={"name": "fake.zip", "downloadUrl": CDN})
    assert not library.directory(tmp_path, UID, "texture-set", 1).exists()
    assert not library.library(tmp_path)


@pytest.mark.parametrize("limit,expected", [(5, 10), (5, None), (100, 8), (100, 15)])
def test_bad_stream_sizes(tmp_path, limit, expected):
    with pytest.raises(api.FabError):
        library.copy_stream(BytesIO(b"a" * 10), tmp_path / "temp", limit, expected)


def test_clean_checkout_and_partial_maps(tmp_path):
    archive = tmp_path / "scan.zip"
    archive.write_bytes(source_zip())
    invoke(tmp_path, "import", UID, str(archive))
    cmd = ("material", UID, "--local")
    result = invoke(tmp_path, *cmd)
    folder = tmp_path / result["path"] / "maps"
    folder.rename(tmp_path / "original")
    assert result == invoke(tmp_path, *cmd)
    base = folder / "BaseColor.png"
    rough = folder / "Roughness.png"
    assert base.read_bytes() == (tmp_path / "original/BaseColor.png").read_bytes()
    base.rename(tmp_path / "before.png")
    assert result == invoke(tmp_path, *cmd)
    assert base.read_bytes() == (tmp_path / "before.png").read_bytes()
    base.rename(tmp_path / "second.png")
    rough.write_bytes(b"edited")
    with pytest.raises(FileExistsError):
        invoke(tmp_path, *cmd)
    assert not base.exists() and rough.read_bytes() == b"edited"


def test_reject_modified_cache_paths(tmp_path):
    archive = tmp_path / "scan.zip"
    archive.write_bytes(source_zip())
    result = invoke(tmp_path, "import", UID, str(archive))
    receipt = (tmp_path / result["path"]).with_name("source.json")
    receipt.write_text(json.dumps(dict(result, path="../outside.zip")), "utf-8")
    with pytest.raises(api.FabError):
        invoke(tmp_path, "library")
    with pytest.raises(api.FabError):
        invoke(tmp_path, "material", UID, "--local")


def test_preview_is_an_image_not_html(monkeypatch, tmp_path):
    monkeypatch.setattr(api.Client, "details", lambda *a: item())

    def preview(url, dest, limit):
        assert url == "https://media.fab.com/a.png"
        Image.new("RGB", (25, 16)).save(dest, "PNG")

    monkeypatch.setattr(library, "transfer", preview)
    result = invoke(tmp_path, "preview", UID)
    with Image.open(tmp_path / result["preview"]) as im:
        assert im.format == "PNG" and im.size == (25, 16)


def test_wrong_format_download_info(monkeypatch):
    client = api.Client()
    monkeypatch.setattr(client, "_get", lambda *a, **k: {
        "downloadInfo": [{"downloadUrl": CDN, "assetFormat": "asset-format/fbx"}]})
    with pytest.raises(api.FabError):
        client.files(item(), "texture-set", agreed=True)


@pytest.mark.parametrize("fmt", ["fbx", "gltf", "glb"])
def test_quixel_exchange_formats(monkeypatch, fmt):
    client = api.Client()
    monkeypatch.setattr(client, "_get", lambda *a, **k: {
        "downloadInfo": [{"downloadUrl": CDN, "name": f"rock_{quality}.zip",
                          "assetFormat": "asset-format/3d-exchange/" + fmt,
                          "fileSize": size, "isMainFile": None, "extension": None}
                         for quality, size in (("high", 300), ("low", 100))]})
    options = library.file_options(client.files(item(fmt), fmt, agreed=True))
    assert [f["name"] for f in options] == ["rock_low.zip", "rock_high.zip"]

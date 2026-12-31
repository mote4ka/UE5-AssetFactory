"""Title-only indexing and agent handoff. No external requests or real user data."""
import argparse
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

from PIL import Image
import pytest

from pipeline import fab, fab_client as api, fab_index as idx, fab_library
from pipeline.jobs import exclusive
import setup_workspace


def invoke(root, *args):
    parser = argparse.ArgumentParser()
    fab.add_commands(parser.add_subparsers())
    return fab.run(parser.parse_args(["fab", *args]), root)


def counts(**sizes):
    return {"aggregations": {"totalListings": {"value": sum(sizes.values())},
                             "categoryPerListingType": {"buckets": {
                                 k: {"docCount": n} for k, n in sizes.items()}}}}


def listing(n, title="Painted Steel", kind="material", fmt="texture-set", **other):
    return dict(uid=str(UUID(int=n)), title=title, productType=kind, isFree=True,
                user={"sellerId": api.QUIXEL}, assetFormats=[{"assetFormatType": {"code": fmt}}],
                thumbnails=[{"images": [{"url": "https://media.fab.com/a.png?never-store",
                                         "width": 640}]}]) | other


def page(*items, more=None):
    return {"results": list(items), "cursors": {"next": more}}


def responses(monkeypatch, *results):
    calls = []
    def get(url, *, authorization):
        assert authorization is None
        parsed = urlsplit(url)
        assert parsed.path == "/p/agents/listings/search"
        params = parse_qs(parsed.query)
        assert params["sellers"] == [api.QUIXEL]
        assert params["listing_content_type"] == ["single-asset"]
        calls.append(params)
        result = results[len(calls) - 1]
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(api, "request_json", get)
    monkeypatch.setattr(fab_library, "transfer", lambda *a: pytest.fail("unexpected media request"))
    return calls


def test_resume_and_deduplicate_by_uid_not_title(tmp_path, monkeypatch):
    calls = responses(monkeypatch, counts(material=2), page(listing(1), more="x+y/%="),
                      page(listing(1), listing(2)))
    assert not invoke(tmp_path, "index", "--status")["running"]
    assert invoke(tmp_path, "find", "steel")["matches"] == 0
    assert not calls
    first = invoke(tmp_path, "index", "--pages", "1")
    assert first["scanned"] == 1 and not first["complete"]
    assert invoke(tmp_path, "find", "STEEL-painted")["matches"] == 1
    final = invoke(tmp_path, "index", "--pages", "2")
    assert final["complete"] and final["indexed"] == final["expected"] == 2
    assert final["pages"] == 2 and not final["error"]
    assert calls[0]["count"] == ["0"] and calls[1]["count"] == ["24"]
    assert calls[2] == dict(calls[1], cursor=["x+y/%="])
    assert invoke(tmp_path, "index")["complete"]
    data = invoke(tmp_path, "find", "paint steel", "--offset", "1", "--count", "1")
    assert data["matches"] == 2 and data["results"][0]["fabUrl"] == api.SITE + listing(2)["uid"]
    files = [p for p in tmp_path.rglob("*") if p.is_file()]
    assert {p.name for p in files} == {"build.lock", "catalog.sqlite3"}
    assert all(b"never-store" not in p.read_bytes() for p in files)


def test_one_query_then_local_filters_and_ranking(tmp_path, monkeypatch):
    calls = responses(monkeypatch, page(
        listing(1, "Steel Painted"), listing(2, "Painted_Steel"),
        listing(3, "Painted Steel Plate", "3d-model", "fbx", isFree=False),
        listing(4, "Painted Steel", isMature=True), listing(5, "Ржавый металл")))
    data = invoke(tmp_path, "find", "painted steel", "--fetch")
    assert [r["uid"] for r in data["results"]] == [listing(n)["uid"] for n in (2, 3, 1)]
    assert not data["index"]["complete"] and data["index"]["scanned"] == 0
    assert invoke(tmp_path, "find", "STEEL", "--free", "--type", "material")["matches"] == 2
    assert invoke(tmp_path, "find", "paint", "--format", "fbx")["matches"] == 1
    assert invoke(tmp_path, "find", "МЕТАЛЛ ржав")["matches"] == 1
    assert invoke(tmp_path, "find", "Steel' OR 1=1")["matches"] == 0
    assert len(calls) == 1 and calls[0]["q"] == ["painted steel"]


@pytest.mark.parametrize("query,args", [("%%_", []), ("rust", ["--offset", "-1"]),
                                       ("x", ["--count", "101"]), ("x " * 33, [])])
def test_bad_request_is_local(tmp_path, monkeypatch, query, args):
    responses(monkeypatch)
    with pytest.raises(ValueError):
        invoke(tmp_path, "find", query, "--fetch", *args)


def test_fetch_preserves_progress_and_filters(tmp_path, monkeypatch):
    item = listing(1, "Rust Stains", "decal")
    calls = responses(monkeypatch, counts(decal=2), page(item, more="abc"), page(item),
                      page(listing(2, "Rust Streak", "decal")))
    idx.index(tmp_path, pages=1)
    result = invoke(tmp_path, "find", "rust", "--fetch", "--free", "--type", "decal",
                    "--format", "texture-set")
    assert result["index"]["scanned"] == 1 and result["matches"] == 1
    assert calls[-1]["listing_types"] == ["decal"] and calls[-1]["is_free"] == ["true"]
    assert calls[-1]["asset_formats"] == ["texture-set"]
    assert idx.index(tmp_path, pages=1)["complete"]
    assert calls[-1]["cursor"] == ["abc"]


def test_atomic_page_and_error_recovery(tmp_path, monkeypatch):
    calls = responses(monkeypatch, counts(material=2), page(listing(1), more="a"),
                      page(listing(2), listing(3, user={"sellerId": "foreign"})),
                      page(listing(2), more="a"), page(listing(2)))
    idx.index(tmp_path, pages=1)
    for reason in ("издателя", "курсор"):
        with pytest.raises(api.FabError, match=reason):
            idx.index(tmp_path, pages=1)
        result = idx.index(tmp_path, inspect=True)
        assert result["indexed"] == 1 and result["pages"] == 1 and result["error"]
    assert idx.index(tmp_path, pages=1)["complete"]
    assert all(c["cursor"] == ["a"] for c in calls[2:])


def test_partial_refresh_retains_previous_titles(tmp_path, monkeypatch):
    responses(monkeypatch, counts(material=1), page(listing(1)), counts(material=2),
              page(listing(2, "Rust")), counts(material=1), page(listing(3, "Stone")))
    monkeypatch.setattr(idx, "spawn", lambda root: None)
    assert idx.index(tmp_path, pages=1)["complete"]
    idx.index(tmp_path, refresh=True)
    assert idx.find(tmp_path, "steel")["matches"] == 1
    stale = idx.index(tmp_path, pages=1)
    assert stale["indexed"] == 2 and not stale["complete"] and stale["error"]
    idx.index(tmp_path, refresh=True)
    assert idx.index(tmp_path, pages=1)["complete"]
    assert not idx.find(tmp_path, "steel")["matches"]
    assert idx.find(tmp_path, "Stone")["matches"] == 1


def test_rate_limit_survives_restart(tmp_path, monkeypatch):
    clock = [1000]
    monkeypatch.setattr(idx.time, "time", lambda: clock[0])
    calls = responses(monkeypatch, counts(material=1), api.RateLimited(120),
                      api.RateLimited(), page(listing(1)))
    for expected in [1120, 1240]:
        with pytest.raises(api.RateLimited):
            idx.index(tmp_path, pages=1)
        assert idx.index(tmp_path, pages=1)["retryAt"] == expected
        with pytest.raises(api.FabError, match="Пауза"):
            idx.find(tmp_path, "metal", fetch=True)
        clock[0] = expected
    assert idx.index(tmp_path, pages=1)["complete"]
    assert len(calls) == 4


def test_budget_interactive_reserve_and_expiry(tmp_path, monkeypatch):
    monkeypatch.setattr(idx, "BUDGET", 2)
    with idx.database(tmp_path) as db:
        assert idx.reserve(db, 1000) == idx.reserve(db, 1010) == 0
        assert idx.reserve(db, 1020) > 0
        assert idx.reserve(db, 1020, interactive=True) == 0
        assert idx.reserve(db, 4602) > 0
        assert idx.reserve(db, 4612) == 0


def test_autostart_pause_stop_and_same_root_lock(tmp_path, monkeypatch):
    starts = []
    monkeypatch.setattr(idx, "spawn", starts.append)
    monkeypatch.setenv("ASSETFACTORY_NO_INDEX", "1")
    idx.autostart(tmp_path)
    assert not starts and not (tmp_path / idx.DIRECTORY).exists()
    monkeypatch.delenv("ASSETFACTORY_NO_INDEX")
    idx.autostart(tmp_path)
    with exclusive(tmp_path / idx.DIRECTORY):
        assert invoke(tmp_path, "index")["running"]
        with pytest.raises(api.FabError):
            invoke(tmp_path, "index", "--refresh")
        assert invoke(tmp_path, "index", "--pause")["paused"]
    idx.autostart(tmp_path)
    assert starts == [tmp_path]
    assert invoke(tmp_path, "index")["started"] and len(starts) == 2


def test_one_selected_preview_then_offline(tmp_path, monkeypatch):
    chosen = listing(1, "Leak", "decal")
    responses(monkeypatch, page(chosen, listing(2, "Leak", "decal")))
    uid = invoke(tmp_path, "find", "leak", "--type", "decal", "--fetch")["results"][0]["uid"]
    calls = []
    def details(self, key):
        calls.append(key)
        return chosen
    def image(url, dest, limit):
        calls.append("one transfer")
        Image.new("RGB", (32, 24)).save(dest, "JPEG")
    monkeypatch.setattr(api.Client, "details", details)
    monkeypatch.setattr(fab_library, "transfer", image)
    result = invoke(tmp_path, "preview", uid)
    assert not result["cached"] and result["size"] == [32, 24]
    assert invoke(tmp_path, "preview", api.SITE + uid)["cached"]
    assert calls == [uid, "one transfer"]
    preview = tmp_path / result["preview"]
    assert [p for p in (tmp_path / "runtime/fab/previews").rglob("*") if p.is_file()] == [preview]
    preview.write_bytes(b"bad")
    with pytest.raises(api.FabError, match="превью"):
        invoke(tmp_path, "preview", uid)


@pytest.mark.parametrize("args,auto", [([], True), (["--offline"], False), (["--no-index"], False)])
def test_setup_modes(monkeypatch, args, auto):
    calls = []
    monkeypatch.setattr(setup_workspace.sys, "argv", ["setup_workspace.py", *args])
    monkeypatch.setattr(setup_workspace, "configure_git", lambda: None)
    monkeypatch.setattr(setup_workspace, "configure_files", lambda paths: None)
    monkeypatch.setattr(setup_workspace.subprocess, "run",
                        lambda cmd, **kwargs: calls.append(cmd))
    setup_workspace.main()
    assert calls[0][:2] == ["uv", "sync"]
    assert any("pipeline.fab_index" in cmd for cmd in calls) is auto


def test_two_directions_and_small_groups(tmp_path, monkeypatch):
    sizes = {"material": 9001, "decal": 1}
    calls = responses(monkeypatch, counts(**sizes),
                      page(listing(1, "Amber"), more="forward"),
                      page(listing(2, "Zinc"), more="reverse"),
                      page(listing(3, "Leak", "decal")),
                      page(listing(4, "Ash"), more="continued"))
    state = idx.index(tmp_path, pages=4)
    assert state["scanned"] == 4 and state["expected"] == 9002
    assert [r["sort_by"][0] for r in calls[1:]] == ["title", "-title", "-firstPublishedAt", "title"]
    assert calls[-1]["cursor"] == ["forward"]


def test_offline_outage_preserves_cursor(tmp_path, monkeypatch):
    clock = [5000]
    monkeypatch.setattr(idx.time, "time", lambda: clock[0])
    calls = responses(monkeypatch, counts(material=2), page(listing(1), more="next"),
                      api.TemporaryFabError("Offline"), page(listing(2)))
    with pytest.raises(api.TemporaryFabError):
        idx.index(tmp_path, pages=3)
    assert idx.find(tmp_path, "steel")["index"]["retryAt"] == 5060
    clock[0] += 61
    assert idx.index(tmp_path, pages=1)["complete"]
    assert calls[-2] == calls[-1]

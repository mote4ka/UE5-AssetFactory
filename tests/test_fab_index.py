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


def test_mesh_snapshot_installs_offline_and_keeps_user_pause(tmp_path, monkeypatch):
    from pipeline import fab_snapshot
    import gzip
    import shutil
    model = listing(1, "Rubble Pack", "3d-model", "fbx")
    calls = responses(monkeypatch, counts(**{"3d-model": 1, "material": 1}),
                      page(model), page(listing(2)))
    invoke(tmp_path, "index", "--pages", "2")
    meta = fab_snapshot.export(tmp_path)
    assert meta["cards"] == 2
    path = tmp_path / fab_snapshot.SNAPSHOT
    payload = gzip.decompress(path.read_bytes())
    for forbidden in (b"thumbnail", b"never-store", b"http", b"cursor", b"requests", b"pause"):
        assert forbidden not in payload
    fresh = tmp_path / "clean"
    (fresh / "catalog").mkdir(parents=True)
    shutil.copyfile(path, fresh / fab_snapshot.SNAPSHOT)
    result = invoke(fresh, "find", "rub", "--type", "mesh", "--format", "fbx")
    assert result["results"][0]["uid"] == model["uid"]
    assert result["index"]["byType"] == {"3d-model": 1, "material": 1}
    assert result["index"]["seededAt"] and result["index"]["complete"]
    assert invoke(fresh, "find", "rub", "--type", "material")["matches"] == 0
    assert invoke(fresh, "index", "--pause")["paused"]
    monkeypatch.setattr(idx, "spawn", lambda *a, **k: pytest.fail("worker started"))
    assert invoke(fresh, "index", "--auto")["paused"]
    assert len(calls) == 3


def test_incremental_only_changed_types_and_no_duplicate_uid(tmp_path, monkeypatch):
    model = listing(2, "Rock", "3d-model", "fbx")
    new = listing(3, "Rock Large", "3d-model", "fbx")
    same = counts(**{"material": 1, "3d-model": 1})
    calls = responses(monkeypatch, same, page(listing(1)), page(model), same,
                      counts(**{"material": 1, "3d-model": 2}),
                      page(new, model, more="ignore"))
    idx.index(tmp_path, pages=2)
    idx.scan(tmp_path, pages=2, check=True)
    assert len(calls) == 4 and calls[-1]["count"] == ["0"]
    idx.scan(tmp_path, pages=2, check=True)
    assert len(calls) == 6 and calls[-1]["listing_types"] == ["3d-model"]
    assert calls[-1]["sort_by"] == ["-firstPublishedAt"]
    result = invoke(tmp_path, "find", "rock", "--type", "mesh")
    assert result["matches"] == 2 and result["index"]["missing"] == 0
    assert result["index"]["checkedAt"] and result["index"]["complete"]


def test_shrink_refreshes_only_one_kind_and_preserves_old_until_verified(tmp_path, monkeypatch):
    calls = responses(monkeypatch, counts(material=2, decal=1),
                      page(listing(1, "Old"), listing(2)), page(listing(3, "Rust", "decal")),
                      counts(material=1, decal=1), page(listing(2)))
    idx.index(tmp_path, pages=2)
    with idx.database(tmp_path) as db:
        idx.compare(db, incremental=True)
    assert invoke(tmp_path, "find", "old")["matches"] == 1
    assert idx.index(tmp_path, pages=1)["complete"]
    assert not invoke(tmp_path, "find", "old")["matches"]
    assert calls[-1]["listing_types"] == ["material"]


def test_no_snapshot_from_incomplete_scan_and_corrupt_file_fallback(tmp_path, monkeypatch):
    from pipeline import fab_snapshot
    (tmp_path / "catalog").mkdir()
    (tmp_path / fab_snapshot.SNAPSHOT).write_bytes(b"broken")
    responses(monkeypatch, counts(material=2), page(listing(1), more="later"))
    assert not idx.index(tmp_path, inspect=True)["complete"]
    assert idx.index(tmp_path, pages=1)["missing"] == 1
    with pytest.raises(api.FabError):
        fab_snapshot.export(tmp_path)


def test_fab_auto_obeys_network_opt_out_and_manual_check(tmp_path, monkeypatch):
    responses(monkeypatch, counts(material=1), page(listing(1)))
    invoke(tmp_path, "index", "--pages", "1")
    starts = []
    monkeypatch.setattr(idx, "spawn", lambda root, check=False: starts.append(check))
    monkeypatch.setenv("ASSETFACTORY_NO_INDEX", "1")
    assert invoke(tmp_path, "index", "--auto")["complete"] and not starts
    assert invoke(tmp_path, "index", "--check")["started"] and starts == [True]


def test_snapshot_cannot_cancel_explicit_refresh(tmp_path, monkeypatch):
    from pipeline import fab_snapshot
    calls = responses(monkeypatch, counts(material=1), page(listing(1, "Old")),
                      counts(material=1), page(listing(2, "New")))
    idx.index(tmp_path, pages=1)
    fab_snapshot.export(tmp_path)
    monkeypatch.setattr(idx, "spawn", lambda root: None)
    idx.index(tmp_path, refresh=True)
    assert not idx.index(tmp_path, inspect=True)["complete"]
    assert idx.index(tmp_path, pages=1)["complete"]
    assert idx.find(tmp_path, "new")["matches"] == 1
    assert idx.find(tmp_path, "old")["matches"] == 0
    assert len(calls) == 4


def test_catalog_gap_falls_back_to_one_category(tmp_path, monkeypatch):
    first = listing(1, "Original")
    calls = responses(monkeypatch, counts(material=1, decal=1), page(first),
                      page(listing(2, "Rust", "decal")), counts(material=2, decal=1),
                      page(first), page(first, listing(3, "Missing")))
    idx.index(tmp_path, pages=2)
    idx.scan(tmp_path, pages=2, check=True)
    assert idx.index(tmp_path, inspect=True)["complete"]
    assert invoke(tmp_path, "find", "missing")["matches"] == 1
    assert [c["listing_types"] for c in calls[-2:]] == [["material"], ["material"]]


def test_bundled_snapshot_offline_mesh_search(tmp_path, monkeypatch):
    from pathlib import Path
    from pipeline import fab_snapshot
    import shutil
    calls = responses(monkeypatch)
    src = Path(__file__).resolve().parents[1] / fab_snapshot.SNAPSHOT
    dest = tmp_path / fab_snapshot.SNAPSHOT
    dest.parent.mkdir()
    shutil.copyfile(src, dest)
    data = invoke(tmp_path, "find", "rubble", "--type", "mesh", "--format", "fbx")
    status = data["index"]
    assert status["complete"] and status["seededAt"] and not status["pages"]
    assert status["byType"]["3d-model"] > 9000 and data["matches"]
    assert all(r["type"] == "3d-model" and "fbx" in r["formats"] for r in data["results"])
    assert not calls and not (tmp_path / "runtime/fab/previews").exists()

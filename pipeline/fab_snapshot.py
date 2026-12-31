"""Portable Megascans title snapshot. Never copy a SQLite database into a release."""
import gzip
import json
from pathlib import Path
import re
import sys
import zlib

from pipeline.fab_client import FabError, listing_id
from pipeline.jobs import checked_path

SNAPSHOT = "catalog/megascans.json.gz"
MAX_BYTES = 16 * 1024**2
TOKEN = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")


def validate(data):
    if (set(data) != {"version", "updated", "counts", "cards"} or data["version"] != 1
            or type(data["updated"]) is not int or data["updated"] <= 0):
        raise ValueError("Invalid snapshot header")
    counts, ids = {}, set()
    for uid, title, kind, formats, free, mature in data["cards"]:
        if (listing_id(uid) != uid or uid in ids or not title.strip() or len(title) > 500
                or not title.isprintable() or "://" in title or not TOKEN.fullmatch(kind)
                or any(not TOKEN.fullmatch(code) for code in formats.split())
                or type(free) is not int or free not in (0, 1)
                or type(mature) is not int or mature not in (0, 1)):
            raise ValueError("Invalid snapshot card")
        ids.add(uid)
        counts[kind] = counts.get(kind, 0) + 1
    if not ids or counts != data["counts"]:
        raise ValueError("Incomplete snapshot")
    return data


def export(root):
    from pipeline import fab_index as idx
    with idx.database(root, seed=False) as db:
        db.execute("BEGIN")
        sync = idx.state(db)
        if sync["queue"] != "[]" or sync["error"]:
            raise FabError("Сначала завершите обход Fab без ошибок")
        # Exclude interactive hits, local state, search words, cursors and request history.
        cards = [[uid, " ".join(title.split()), *meta] for uid, title, *meta in db.execute(
            "SELECT uid,title,kind,formats,free,mature FROM cards WHERE seen=1 ORDER BY uid")]
        if len(cards) != sync["expected"]:
            raise FabError("Неполный каталог Fab")
        counts = idx.counts(db)
        data = validate(dict(version=1, updated=sync["updated"], counts=counts, cards=cards))
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()
    if len(raw) > MAX_BYTES:
        raise FabError("Каталог превышает лимит снимка")
    path = checked_path(root, SNAPSHOT)
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".partial")
    with part.open("xb") as file, gzip.GzipFile(filename="", mode="wb", fileobj=file, mtime=0) as out:
        out.write(raw)
    part.replace(path)
    return dict(cards=len(cards), counts=counts, bytes=path.stat().st_size)


def install(root, db, normalize):
    # A running, paused or already used workspace owns its own progress.
    if db.execute("SELECT queue IS NOT NULL OR pages>0 OR updated IS NOT NULL FROM sync").fetchone()[0]:
        return
    path = checked_path(root, SNAPSHOT)
    if not path.is_file():
        return
    try:
        with gzip.open(path, "rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ValueError("Too large")
        data = validate(json.loads(raw))
    except (ValueError, KeyError, TypeError, OSError, EOFError, AttributeError, zlib.error) as exc:
        print(f"Skipping invalid Megascans snapshot ({type(exc).__name__})", file=sys.stderr)
        return
    with db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT queue IS NOT NULL OR pages>0 OR updated IS NOT NULL FROM sync").fetchone()[0]:
            return
        db.executemany("""INSERT INTO cards VALUES (?,?,?,?,?,?,?,1)
                          ON CONFLICT(uid) DO UPDATE SET seen=1""",
                       ((uid, title, normalize(title), *fields) for uid, title, *fields in data["cards"]))
        db.execute("UPDATE sync SET queue='[]', expected=?, updated=?",
                   (len(data["cards"]), data["updated"]))
        db.execute("UPDATE catalog_info SET totals=?, seeded=?",
                   (json.dumps(data["counts"]), data["updated"]))


if __name__ == "__main__":
    print(json.dumps(export(Path(__file__).resolve().parents[1])))

"""Local title search over public Megascans listings. Media never enters this database."""
from contextlib import contextmanager, closing
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import time
import unicodedata

from pipeline.fab_client import (Client, FabError, QUIXEL, RateLimited, SITE, TemporaryFabError,
                                 formats, listing_id)
from pipeline.jobs import checked_path, exclusive

DIRECTORY = "runtime/fab/megascans"
SPLIT_THRESHOLD = 9000
BUDGET = 450  # Fab allows 500 anonymous searches/hour, shared with interactive queries.
PAGE_SIZE = 24


def normalize(title):
    return " ".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", title).casefold()))


@contextmanager
def database(root, *, seed=True):
    folder = checked_path(root, DIRECTORY)
    folder.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(checked_path(folder, "catalog.sqlite3"))) as db:
        db.row_factory = sqlite3.Row
        db.executescript("""
            CREATE TABLE IF NOT EXISTS cards (
                uid TEXT PRIMARY KEY, title TEXT NOT NULL, words TEXT NOT NULL,
                kind TEXT NOT NULL, formats TEXT NOT NULL, free INTEGER NOT NULL,
                mature INTEGER NOT NULL, seen INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS by_kind ON cards(kind, seen);
            CREATE TABLE IF NOT EXISTS requests (at REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS sync (
                id INTEGER PRIMARY KEY CHECK(id=1), queue TEXT, expected INTEGER,
                pages INTEGER DEFAULT 0, paused INTEGER DEFAULT 0, updated INTEGER,
                retry REAL DEFAULT 0, failures INTEGER DEFAULT 0, error TEXT
            );
            INSERT OR IGNORE INTO sync(id) VALUES(1);
            CREATE TABLE IF NOT EXISTS catalog_info (
                id INTEGER PRIMARY KEY CHECK(id=1), totals TEXT, checked INTEGER, seeded INTEGER
            );
            INSERT OR IGNORE INTO catalog_info(id) VALUES(1);
        """)
        if seed:
            from pipeline.fab_snapshot import install
            install(root, db, normalize)
        yield db


def state(db):
    return db.execute("SELECT * FROM sync").fetchone()


def running(root):
    try:
        with exclusive(checked_path(root, DIRECTORY)):
            return False
    except RuntimeError:
        return True


def next_slot(db, now, interactive=False):
    # Leave space for targeted searches even while the catalog worker is sleeping.
    limit = BUDGET + (30 if interactive else 0)
    oldest = db.execute("SELECT at FROM requests WHERE at > ? ORDER BY at DESC LIMIT 1 OFFSET ?",
                        (now - 3600, limit - 1)).fetchone()
    return max(state(db)["retry"], oldest[0] + 3601 if oldest else 0)


def counts(db):
    return dict(db.execute("SELECT kind, count(*) FROM cards WHERE seen=1 GROUP BY kind"))


def status(root, db):
    row = state(db)
    total, seen = db.execute("SELECT count(*), coalesce(sum(seen),0) FROM cards").fetchone()
    done = row["queue"] == "[]"
    retry = next_slot(db, time.time())
    info = db.execute("SELECT * FROM catalog_info").fetchone()
    targets = json.loads(info["totals"] or "{}")
    by_kind = counts(db)
    if not targets:
        targets = dict(by_kind)
    for job in json.loads(row["queue"] or "[]"):
        targets[job["kind"]] = job["total"]
    active = running(root)
    return dict(indexed=total, scanned=seen, expected=row["expected"], pages=row["pages"],
                byType=by_kind, expectedByType=targets, checkedAt=info["checked"], seededAt=info["seeded"],
                missing=max(0, row["expected"] - seen) if row["expected"] is not None else None,
                complete=done and seen == row["expected"] and targets == by_kind, running=active,
                paused=bool(row["paused"]), updatedAt=row["updated"],
                retryAt=int(retry) if (not done or row["error"] or active) and retry > time.time() else None,
                error=row["error"])


def plan(data):
    facets = data["aggregations"]
    expected = facets["totalListings"]["value"]
    groups = facets["categoryPerListingType"]["buckets"]
    if not groups or type(expected) is not int or expected <= 0 or sum(
            group["docCount"] for group in groups.values()) != expected:
        raise FabError("Fab вернул неполную статистику Megascans")
    queue = []
    for kind, group in groups.items():
        total = group["docCount"]
        if type(total) is not int or total < 1:
            raise FabError("Некорректное число карточек Fab")
        # For large groups, walk alphabetically from both ends to avoid deep offsets.
        orders = ("title", "-title") if total > SPLIT_THRESHOLD else ("-firstPublishedAt",)
        for order in orders:
            queue.append(dict(kind=kind, order=order, cursor=None, pages=0, total=total))
    return expected, queue


def card(item, kind=None):
    if item["user"]["sellerId"] != QUIXEL:
        raise FabError("Fab вернул другого издателя")
    uid = listing_id(item["uid"])
    title = item["title"].strip()
    group = item.get("productType") or item["listingType"]
    if (not title or not isinstance(group, str) or not group or kind and group != kind
            or type(item["isFree"]) is not bool):
        raise FabError("Некорректная карточка Megascans")
    return (uid, title, normalize(title), group, " ".join(sorted(set(formats(item)))),
            item["isFree"], bool(item.get("isMature")))


def store_cards(db, data, kind, *, scanned):
    items = data["results"]
    if not isinstance(items, list) or len(items) > PAGE_SIZE:
        raise FabError("Некорректная страница Fab")
    db.executemany("""
        INSERT INTO cards VALUES (?,?,?,?,?,?,?,?)
        ON CONFLICT(uid) DO UPDATE SET title=excluded.title, words=excluded.words,
            kind=excluded.kind, formats=excluded.formats, free=excluded.free,
            mature=excluded.mature, seen=max(cards.seen,excluded.seen)
    """, [(*card(item, kind), scanned) for item in items])


def reserve(db, now, interactive=False):
    """Charge before I/O, even on failure. Never keep a writer lock across the request."""
    with db:
        db.execute("DELETE FROM requests WHERE at <= ?", (now - 3600,))
        slot = next_slot(db, now, interactive)
        if slot > now:
            return slot - now
        db.execute("INSERT INTO requests VALUES(?)", (now,))
    return 0


def request(db, **params):
    try:
        return Client().megascans(**params)
    except (RateLimited, TemporaryFabError) as exc:
        with db:
            delay = getattr(exc, "seconds", 0) or min(3600, 60 * 2 ** min(state(db)["failures"], 6))
            db.execute("UPDATE sync SET retry=max(retry,?), failures=failures+1",
                       (time.time() + delay,))
        raise


def compare(db, *, incremental):
    """Check all categories in one call. Only new titles normally require page requests."""
    expected, jobs = plan(request(db))
    targets = {job["kind"]: job["total"] for job in jobs}
    with db:
        queue = jobs
        if incremental:
            old = counts(db)
            queue = []
            for kind, total in targets.items():
                known = old.get(kind, 0)
                if known == total:
                    continue
                full = [entry for entry in jobs if entry["kind"] == kind]
                if known and total > known:
                    # Head pages sorted newest first. Escalate gaps to a scan of this kind.
                    queue.append(dict(kind=kind, order="-firstPublishedAt", cursor=None,
                                      pages=0, total=total, delta=total-known))
                else:
                    db.execute("UPDATE cards SET seen=0 WHERE kind=?", (kind,))
                    queue.extend(full)
            for removed in old.keys() - targets.keys():
                db.execute("UPDATE cards SET seen=0 WHERE kind=?", (removed,))
            if not queue and old != targets:
                db.execute("DELETE FROM cards WHERE seen=0")
        db.execute("UPDATE catalog_info SET totals=?, checked=?", (json.dumps(targets), int(time.time())))
        db.execute("""UPDATE sync SET queue=?, expected=?, failures=0, error=NULL,
                      pages=CASE WHEN ? THEN 0 ELSE pages END""",
                   (json.dumps(queue), expected, bool(queue)))


def advance(db, row):
    """Commit sanitized titles and the corresponding opaque cursor together."""
    if row["queue"] is None:
        compare(db, incremental=False)
        return
    queue = json.loads(row["queue"])
    job = queue.pop(0)
    kind = job["kind"]
    data = request(db, kind=kind, order=job["order"], cursor=job["cursor"])
    cursor = data["cursors"]["next"]
    if cursor is not None and (not isinstance(cursor, str) or not cursor
                               or cursor == job["cursor"] or not data["results"]):
        raise FabError("Fab вернул некорректный курсор")
    with db:
        store_cards(db, data, kind, scanned=True)
        job["pages"] += 1
        seen = db.execute("SELECT count(*) FROM cards WHERE kind=? AND seen=1", (kind,)).fetchone()[0]
        if "delta" in job and (seen > job["total"] or (seen < job["total"] and (
                not cursor or job["pages"] >= (job["delta"] + PAGE_SIZE - 1) // PAGE_SIZE + 1))):
            db.execute("UPDATE cards SET seen=0 WHERE kind=?", (kind,))
            orders = ("title", "-title") if job["total"] > SPLIT_THRESHOLD else ("-firstPublishedAt",)
            queue.extend(dict(kind=kind, order=order, cursor=None, pages=0, total=job["total"])
                         for order in orders)
        elif (job["total"] > SPLIT_THRESHOLD or "delta" in job) and seen == job["total"]:
            queue = [entry for entry in queue if entry["kind"] != kind]
        elif cursor:
            if job["pages"] > job["total"] // PAGE_SIZE + 10:
                raise FabError("Слишком много страниц Fab, проверьте статистику каталога")
            job["cursor"] = cursor
            queue.append(job)
        error = None
        if not queue:
            count = db.execute("SELECT count(*) FROM cards WHERE seen=1").fetchone()[0]
            totals = db.execute("SELECT totals FROM catalog_info").fetchone()[0]
            if count == row["expected"] and (not totals or counts(db) == json.loads(totals)):
                db.execute("DELETE FROM cards WHERE seen=0")
            else:
                error = "Число уникальных UID отличается от статистики Fab. Запустите fab index --refresh."
        db.execute("""UPDATE sync SET queue=?, pages=pages+1, updated=?, error=?, failures=0""",
                   (json.dumps(queue), int(time.time()), error))


def scan(root, pages=None, *, check=False):
    with exclusive(checked_path(root, DIRECTORY)), database(root) as db:
        start = state(db)["pages"]
        while True:
            row = state(db)
            if row["paused"] or (row["queue"] == "[]" and not check) or (
                    pages is not None and row["pages"] - start >= pages):
                return
            delay = reserve(db, time.time())
            if delay:
                if pages is not None:
                    return
                time.sleep(min(delay, 5))
                continue
            try:
                if check and row["queue"] == "[]":
                    compare(db, incremental=True)
                else:
                    advance(db, row)
                check = False
            except (FabError, KeyError, TypeError, AttributeError, ValueError, IndexError) as exc:
                message = str(exc) if isinstance(exc, FabError) else "Некорректный ответ Fab"
                with db:
                    db.execute("UPDATE sync SET error=?", (message,))
                if pages is None and (isinstance(exc, RateLimited) or (
                        isinstance(exc, TemporaryFabError) and state(db)["failures"] < 4)):
                    continue
                if isinstance(exc, FabError):
                    raise
                raise FabError(message) from None
            if pages is None:
                time.sleep(0.75)


def spawn(root, check=False):
    python = Path(sys.executable)
    if python.name.lower() == "asset.exe":
        python = root / "python/python.exe"
    flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {"start_new_session": True}
    subprocess.Popen([str(python), "-B", "-m", "pipeline.fab_index", *(["--check"] if check else [])], cwd=root,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, **flags)


def index(root, *, pages=None, refresh=False, pause=False, inspect=False, automatic=False, check=False):
    with database(root) as db:
        if inspect or (automatic and os.environ.get("ASSETFACTORY_NO_INDEX") == "1"):
            return status(root, db)
        if pause:
            with db:
                db.execute("UPDATE sync SET paused=1")
            return status(root, db)
        if running(root):
            if refresh or pages is not None:
                raise FabError("Индекс уже обновляется. Дождитесь остановки после fab index --pause.")
            if not automatic:
                with db:
                    db.execute("UPDATE sync SET paused=0")
            return status(root, db)
        if automatic and state(db)["paused"]:
            return status(root, db)
        if refresh:
            with exclusive(checked_path(root, DIRECTORY)), db:
                db.execute("UPDATE cards SET seen=0")
                db.execute("UPDATE catalog_info SET totals=NULL")
                db.execute("UPDATE sync SET queue=NULL, expected=NULL, pages=0, error=NULL")
        if not automatic:
            with db:
                db.execute("UPDATE sync SET paused=0")
        if state(db)["queue"] == "[]":
            if check or automatic:
                spawn(root, check=True)
                return dict(status(root, db), started=True)
            return status(root, db)
        if pages is None:
            spawn(root)
            return dict(status(root, db), started=True)
        scan(root, pages)
        return status(root, db)


def autostart(root):
    if os.environ.get("ASSETFACTORY_NO_INDEX") == "1":
        return
    try:
        result = index(root, automatic=True)
        print(f"Megascans: {result['indexed']} titles. Check with 'fab index --status', "
              "pause with 'fab index --pause'.")
    except (OSError, sqlite3.Error, ValueError, RuntimeError) as exc:
        print(f"Megascans index unavailable: {exc}", file=sys.stderr)


def find(root, query, *, kind=None, fmt=None, free=False, count=5, offset=0, fetch=False):
    words = normalize(query)
    if not words or len(query) > 500 or len(words.split()) > 32:
        raise ValueError("Укажите название до 500 символов и 32 слов")
    if not 1 <= count <= 100 or offset < 0:
        raise ValueError("Нужны --count 1–100 и --offset от 0")
    with database(root) as db:
        if fetch:
            delay = reserve(db, time.time(), interactive=True)
            if delay:
                raise FabError(f"Пауза запросов Fab. Повторите через {int(delay) + 1} с.")
            data = request(db, query=query, kind=kind, fmt=fmt, free=free)
            with db:
                store_cards(db, data, kind, scanned=False)
        db.execute("BEGIN")
        clauses = ["mature=0"]
        params = []
        if free:
            clauses.append("free=1")
        if kind:
            clauses.append("kind=?")
            params.append(kind)
        if fmt:
            clauses.append("instr(' ' || formats || ' ', ?) > 0")
            params.append(f" {fmt} ")
        for word in dict.fromkeys(words.split()):
            clauses.append("instr(' ' || words, ?) > 0")
            params.append(" " + word)
        where = " AND ".join(clauses)
        matches = db.execute(f"SELECT count(*) FROM cards WHERE {where}", params).fetchone()[0]
        rows = db.execute(f"""SELECT * FROM cards WHERE {where}
            ORDER BY words=? DESC, instr(words,?)=1 DESC, instr(words,?)>0 DESC,
                     length(words), words, uid LIMIT ? OFFSET ?""",
                          (*params, words, words, words, count, offset))
        results = [dict(uid=r["uid"], title=r["title"], fabUrl=SITE + listing_id(r["uid"]),
                        type=r["kind"], formats=r["formats"].split(), isFree=bool(r["free"]))
                   for r in rows]
        return dict(index=status(root, db), matches=matches, results=results)


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    if sys.argv[1:] == ["--auto"]:
        autostart(root)
    else:
        scan(root, check=sys.argv[1:] == ["--check"])

"""Pin individual Fab files outside Content. No extraction of seller-controlled paths."""
from contextlib import contextmanager
import hashlib
import http.client
import json
import math
import re
from pathlib import Path
import tempfile
import zipfile
import zlib

from PIL import Image

from pipeline.comfy import digest, load
from pipeline.fab_client import FORMATS, SITE, FabError, listing_id, media_stream, thumbnail
from pipeline.jobs import checked_path, exclusive, write_json

EXTENSIONS = {"texture-set": {".zip"}, "fbx": {".fbx", ".zip"},
              "glb": {".glb", ".zip"}, "gltf": {".gltf", ".zip"}}
PREVIEW_LIMIT = 12 * 1024**2


def directory(root, uid, fmt, slot):
    if fmt not in FORMATS or not (slot == "local" or type(slot) is int and slot > 0):
        raise ValueError("Неверный формат или номер файла Fab")
    return checked_path(root, Path("runtime/fab") / listing_id(uid) / fmt / str(slot))


@contextmanager
def stage(dest):
    """Publish the complete directory only once. Never modify previous imports."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        folder = Path(tmp) / "new"
        folder.mkdir()
        yield folder
        if dest.exists():
            raise FileExistsError(f"Уже существует {dest}")
        folder.rename(dest)


def copy_stream(stream, dest, limit, expected=None):
    if expected is not None and not 0 < expected <= limit:
        raise FabError("Размер за пределами лимита. Проверьте --max-mb и вариант файла.")
    size = 0
    sha = hashlib.sha256()
    with dest.open("xb") as out:
        while True:
            try:
                chunk = stream.read(1024**2)
            except (OSError, http.client.HTTPException):
                raise FabError("Загрузка прервана") from None
            if not chunk:
                break
            size += len(chunk)
            if size > limit or expected is not None and size > expected:
                raise FabError("Получено больше данных, чем ожидалось")
            sha.update(chunk)
            out.write(chunk)
    if not size or expected is not None and size != expected:
        raise FabError("Неполный файл")
    return {"size": size, "sha256": sha.hexdigest()}


def transfer(url, dest, limit, expected=None):
    if expected is not None and not 0 < expected <= limit:
        raise FabError("Размер за пределами лимита. Проверьте --max-mb и вариант файла.")
    with media_stream(url) as stream:
        length = stream.headers.get("Content-Length")
        if length is not None:
            if not length.isdigit() or expected is not None and int(length) != expected:
                raise FabError("Content-Length не совпал с размером файла")
            expected = int(length)
        return copy_stream(stream, dest, limit, expected)


def cached_preview(root, uid):
    uid = listing_id(uid)
    image = checked_path(root, f"runtime/fab/previews/{uid}/preview.png")
    if image.is_file():
        try:
            with Image.open(image, formats=("PNG",)) as im:
                if im.width * im.height > 12000000:
                    raise FabError("Слишком большое превью")
                size = list(im.size)
                im.verify()
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
            raise FabError("Повреждено локальное превью Fab") from None
        return dict(uid=uid, fabUrl=SITE + uid, preview=image.relative_to(root).as_posix(),
                    size=size, cached=True)


def preview(root, item):
    url = thumbnail(item)
    if not url:
        raise FabError("У данной публикации нет доступного превью")
    uid = listing_id(item["uid"])
    dest = checked_path(root, "runtime/fab/previews/" + uid)
    hit = cached_preview(root, uid)
    if hit:
        return hit
    if not dest.exists():
        with stage(dest) as folder:
            # Only publish the validated PNG. The CDN response stays in the temporary parent.
            src = folder.parent / "thumbnail"
            transfer(url, src, PREVIEW_LIMIT)
            with Image.open(src, formats=("JPEG", "PNG", "WEBP")) as im:
                if im.width * im.height > 12000000:
                    raise FabError("Слишком большое превью")
                im.convert("RGB").save(folder / "preview.png")
    result = cached_preview(root, uid)
    if not result:
        raise FabError("В папке превью отсутствует preview.png")
    return dict(result, cached=False)


def file_options(files):
    return [{"index": n, "name": f.get("name"), "size": f.get("fileSize"),
             "main": f.get("isMainFile"), "variants": f.get("includedVariants")}
            for n, f in enumerate(files, 1)]


def model_header(header, suffix):
    if not header.lstrip().startswith({".glb": (b"glTF",), ".fbx": (b"Kaydara FBX Binary", b"; FBX"),
                                      ".gltf": (b"{",)}[suffix]):
        raise FabError("Содержимое не соответствует формату модели")


def validate_payload(path, fmt):
    """Check the selected format before caching. Never unpack arbitrary paths."""
    if path.suffix != ".zip":
        with path.open("rb") as stream:
            model_header(stream.read(256), path.suffix)
        return
    try:
        with zipfile.ZipFile(path) as archive:
            entries = archive.infolist()
            if len(entries) > 4096 or sum(f.file_size for f in entries) > 2 * 1024**3:
                raise FabError("ZIP превышает лимит 4096 записей или 2 ГиБ после распаковки")
            if len({f.filename for f in entries}) != len(entries) or any(
                    f.is_dir() and f.file_size for f in entries):
                raise FabError("В ZIP есть повторяющиеся имена или данные вместо каталога")
            members = [f for f in entries if not f.is_dir()]
            if fmt != "texture-set":
                models = [f for f in members if f.filename.lower().endswith("." + fmt)]
                if not models:
                    raise FabError(f"В ZIP нет модели формата {fmt}")
                for model in models:
                    with archive.open(model) as src:
                        model_header(src.read(256), "." + fmt)
            elif not any(f.file_size and f.filename.lower().endswith(
                    (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".tga", ".exr", ".bmp", ".dds"))
                    for f in members):
                raise FabError("В ZIP нет карт текстур")
            if archive.testzip() is not None:
                raise FabError("Не совпадает CRC в ZIP")
    except FabError:
        raise
    except (zipfile.BadZipFile, RuntimeError, EOFError, zlib.error):
        raise FabError("Повреждённый или неподдерживаемый ZIP Fab") from None


def cached(root, uid, fmt, slot):
    dest = directory(root, uid, fmt, slot)
    if not dest.exists():
        return None
    try:
        record = load(checked_path(dest, "source.json"))
        name = record["file"]
        if name not in {"asset" + ext for ext in EXTENSIONS[fmt]}:
            raise ValueError
        path = checked_path(dest, name)
        if ((record["uid"], record["format"], record["index"]) != (uid, fmt, slot)
                or record["path"] != path.relative_to(root).as_posix()
                or record["size"] != path.stat().st_size or digest(path) != record["sha256"]):
            raise ValueError
        return record
    except (ValueError, KeyError, TypeError, OSError):
        raise FabError("Локальная копия изменена. Проверьте файлы в runtime/fab.") from None


def publish(root, uid, fmt, slot, limit, *, item=None, remote=None, local=None):
    dest = directory(root, uid, fmt, slot)
    name = local.name if local else remote.get("name") or ""
    ext = Path(name).suffix.lower()
    if not ext and remote:
        ext = "." + (remote.get("extension") or "").lstrip(".").lower()
    if ext not in EXTENSIONS[fmt]:
        raise FabError("Неподдерживаемое расширение. Для набора текстур нужен ZIP.")
    with exclusive(root / "runtime/fab"):
        with stage(dest) as folder:
            payload = folder / ("asset" + ext)
            if local:
                with local.open("rb") as stream:
                    stats = copy_stream(stream, payload, limit, local.stat().st_size)
            else:
                stats = transfer(remote["downloadUrl"], payload, limit, remote.get("fileSize"))
            validate_payload(payload, fmt)
            record = {"uid": uid, "source": SITE + uid, "format": fmt, "index": slot,
                      "path": (dest / payload.name).relative_to(root).as_posix(),
                      "file": payload.name, **stats}
            if item:
                record.update(title=item["title"], seller=item["user"]["sellerName"],
                              sellerId=item["user"]["sellerId"], name=name,
                              licenses=[{k: row.get(k) for k in ("name", "slug", "isFree")}
                                        for row in item["licenses"]],
                              isAiForbidden=item.get("isAiForbidden"))
            else:
                record["origin"] = "local"
            write_json(folder / "source.json", record)
    return record


def library(root):
    base = root / "runtime/fab"
    result = []
    for path in sorted(base.glob("*/*/*/source.json")):
        uid, fmt, slot, _ = path.relative_to(base).parts
        result.append(cached(root, uid, fmt, slot if slot == "local" else int(slot)))
    return result


def scan_area(archive):
    """Quixel metadata states the physical area in metres, independent of resolution."""
    files = [f for f in archive.infolist() if f.filename.lower().endswith(".json")]
    if len(files) == 1 and files[0].file_size <= 1024**2:
        meta = json.loads(archive.read(files[0]))
        for field in meta.get("meta", []):
            if field.get("key") != "scanArea":
                continue
            area = re.fullmatch(r"([\d.]+)\s*[x×]\s*([\d.]+)\s*m", str(field.get("value", "")).strip())
            if area:
                try:
                    dims = tuple(map(float, area.groups()))
                except ValueError:
                    continue
                if all(math.isfinite(x) and x > 0 for x in dims):
                    return dims
    return None


def scan_width(archive):
    area = scan_area(archive)
    if area and area[0] == area[1]:
        return area[0]
    raise FabError("Для квадратных карт задайте --tile-size-m в метрах. Для прямоугольных используйте fab_layers.")


def read_map(archive, name, mode, *, optional=False, limit=8192):
    pattern = r"base[_ -]?colou?r|albedo|diffuse" if name == "BaseColor" else re.escape(name)
    matches = [f for f in archive.infolist()
               if re.search(rf"(?:^|[/_. -])(?:{pattern})(?:[_ -]\d+k)?\.(?:jpg|jpeg|png)$",
                            f.filename, re.I)]
    if not matches and optional:
        return None
    if len(matches) != 1 or not 0 < matches[0].file_size <= 256 * 1024**2:
        raise FabError(f"В ZIP ожидается одна карта {name} PNG или JPEG размером до 256 МиБ.")
    with archive.open(matches[0]) as src, Image.open(src, formats=("JPEG", "PNG")) as im:
        if getattr(im, "is_animated", False) or max(im.size) > limit or im.mode not in ("RGB", "RGBA", "L"):
            raise FabError(f"Нужны статические 8-битные карты до {limit} px")
        if name == "Normal" and im.mode == "L":
            raise FabError("Normal должна быть RGB или RGBA")
        return im.convert(mode)


def export_maps(archive, folder):
    # Only read two known images. Never extract paths or run code from the archive.
    maps = {}
    resolution = None
    for name, mode in (("BaseColor", "RGB"), ("Roughness", "L")):
        folder.mkdir(exist_ok=True)
        path = folder / (name + ".png")
        with read_map(archive, name, mode) as im:
            if im.width != im.height or resolution not in (None, im.width):
                raise FabError("Нужны квадратные карты одного размера. Для прямоугольных используйте fab_layers.")
            resolution = im.width
            im.save(path)
        maps[name] = {"encoding": "sRGB" if mode == "RGB" else "linear", "sha256": digest(path)}
    return resolution, maps


def restore_maps(dest, archive, old):
    """A clone may contain the material receipt but none of the ignored PNGs."""
    missing = []
    for name in ("BaseColor", "Roughness"):
        path = checked_path(dest, f"maps/{name}.png")
        if not path.exists():
            missing.append(path)
        elif digest(path) != old["maps"][name]["sha256"]:
            raise FileExistsError(f"Изменённая карта {path}")
    if not missing:
        return
    with tempfile.TemporaryDirectory(dir=dest) as tmp:
        folder = Path(tmp) / "maps"
        size, maps = export_maps(archive, folder)
        if size != old["resolution"] or maps != old["maps"]:
            raise FabError("Хеши восстановленных карт не совпадают с source.json")
        if not (dest / "maps").exists():
            folder.rename(dest / "maps")
        else:
            for path in missing:
                path.hardlink_to(folder / path.name)


def material(root, uid, slot, tile_size):
    record = cached(root, uid, "texture-set", slot)
    if not record:
        raise FabError("Сначала выполните asset fab download или import для этого варианта")
    key = f"fab_{uid.replace('-', '')}_{slot}"
    dest = checked_path(root, "materials/" + key)
    archive_path = directory(root, uid, "texture-set", slot) / record["file"]
    with exclusive(root / "runtime/fab"), zipfile.ZipFile(archive_path) as archive:
        if tile_size is None:
            tile_size = scan_width(archive)
        if not math.isfinite(tile_size) or tile_size <= 0:
            raise FabError("Ширина скана должна быть положительным числом в метрах")
        if dest.exists():
            old = load(dest / "source.json")
            if (old.get("id") != key or old.get("listing") != uid or old.get("variant") != slot
                    or old.get("format") != "texture-set" or old.get("tile_size_m") != tile_size
                    or old.get("archive_sha256") != record["sha256"]):
                raise FileExistsError(f"Конфликт с существующим материалом {dest}")
            restore_maps(dest, archive, old)
        else:
            with stage(dest) as folder:
                size, maps = export_maps(archive, folder / "maps")
                write_json(folder / "source.json", {
                    "id": key, "title": record.get("title", uid), "source": SITE + uid,
                    "creator": record.get("seller"), "license_options": record.get("licenses"),
                    "isAiForbidden": record.get("isAiForbidden"), "format": "texture-set",
                    "listing": uid, "variant": slot, "archive_sha256": record["sha256"],
                    "tile_size_m": tile_size, "resolution": size, "maps": maps,
                })
    return {"path": dest.relative_to(root).as_posix(),
            "surface": {"material": key, "tile_size_m": tile_size}}

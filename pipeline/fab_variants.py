"""Verified Fab texture sets for agent recipes. No network, ZIP extraction or UE writes."""
import json
import math
import re
from pathlib import Path
import tempfile
import zipfile

import numpy as np
from PIL import Image

from pipeline import contract, fab_library as library
from pipeline.fab_client import FabError, SITE, listing_id
from pipeline.jobs import Job

CHANNELS = {"BaseColor": "RGBA", "Opacity": "L", "Normal": "RGB", "Roughness": "L",
            "Metallic": "L", "AO": "L"}
PBR = {"Normal", "Roughness", "Metallic", "AO"}


def validate_pin(pin):
    if (not isinstance(pin, dict) or set(pin) - {"uid", "file", "sha256", "normal", "area_cm"}
            or not isinstance(pin.get("uid"), str) or listing_id(pin["uid"]) != pin["uid"]
            or not (pin.get("file") == "local" or type(pin.get("file")) is int and pin["file"] > 0)
            or not isinstance(pin.get("sha256"), str) or not re.fullmatch("[0-9a-f]{64}", pin["sha256"])
            or pin.get("normal") not in ("opengl", "directx")):
        raise ValueError("fab requires uid, file, sha256 and normal (opengl or directx)")
    if "area_cm" in pin:
        dims = pin["area_cm"]
        if not isinstance(dims, list) or len(dims) != 2 or not all(
                type(x) in (float, int) and .1 <= x <= 10000 for x in dims):
            raise ValueError("fab.area_cm requires width and height in cm")


def archive_path(root, pin):
    return library.directory(root, pin["uid"], "texture-set", pin["file"]) / "asset.zip"


def read_scan(root, pin, stamp):
    """Whitelist inputs. All channels use the same physical rectangle and pixel grid."""
    maps = {}
    with zipfile.ZipFile(archive_path(root, pin)) as archive:
        area = None if "area_cm" in pin else library.scan_area(archive)
        cm = pin.get("area_cm") or ([round(x * 100, 6) for x in area] if area else None)
        if not cm or not all(.1 <= x <= 10000 for x in cm):
            raise FabError("Нет корректного scanArea. Укажите проверенный размер через --area-cm W H.")
        for name, mode in CHANNELS.items():
            im = library.read_map(archive, name, mode, optional=name != "BaseColor", limit=4096)
            if im is None:
                continue
            if min(im.size) < 4 or maps and im.size != maps["BaseColor"].size:
                raise FabError(f"Несовместимые размеры карт Fab: {name}")
            maps[name] = im
    color = maps["BaseColor"]
    # Megascans rounds narrow strips, e.g. 0.125 m is reported as 0.13 m.
    if not math.isclose(color.width / color.height, cm[0] / cm[1], rel_tol=.05):
        raise FabError("Пропорции скана не совпадают с размерами карт Fab")
    if "Opacity" not in maps and color.getchannel("A").getextrema()[0] < 255:
        maps["Opacity"] = color.getchannel("A")
    if "Opacity" in maps and maps["Opacity"].getextrema()[1] == 0:
        raise FabError("Пустая маска Opacity")
    if stamp and ("Opacity" not in maps or maps["Opacity"].getextrema()[0] == 255):
        raise FabError("Для декали Fab нужна маска Opacity или прозрачность BaseColor")
    return maps, cm


def inspect(job, pin, stamp):
    validate_pin(pin)
    uid, slot = pin["uid"], pin["file"]
    record = library.cached(job.root, uid, "texture-set", slot)
    if not record:
        raise FabError(f"Нет архива texture-set {uid}, вариант {slot}. Используйте fab download или import.")
    path = archive_path(job.root, pin)
    if record["file"] != path.name or job.source(path) != pin["sha256"]:
        raise FabError(f"Архив Fab {uid} отличается от SHA-256 в рецепте")
    job.source(path.with_name("source.json"))
    maps, cm = read_scan(job.root, pin, stamp)
    return dict(title=record.get("title", uid), url=SITE + uid, area_cm=cm,
                pixels=list(maps["BaseColor"].size), maps=list(maps), pin=pin)


def collect(job, data):
    scans = {}
    for layer in data.get("layers", []):
        if "fab" in layer:
            info = inspect(job, layer["fab"], False)
            w, h = info["area_cm"]
            info["tile_cm"] = [layer["tile_cm"], layer["tile_cm"] * h / w]
            scans[layer["name"]] = info
    for slot in data.get("decals", []):
        for i, art in enumerate(slot["choices"]):
            if "fab" in art:
                info = inspect(job, art["fab"], True)
                w, h = info["area_cm"]
                width, height = slot["size_cm"]
                if not math.isclose(width / height, w / h, rel_tol=.01):
                    raise FabError(f"{slot['name']}: size_cm и скан Fab имеют разные пропорции")
                scans[f"{slot['name']}/{i}"] = info
    return scans


def extra_tags(scans):
    tags = []
    for prefix, stamp in (("Layer", False), ("Decal", True)):
        if any(("/" in name) == stamp and PBR.intersection(scan["maps"])
               for name, scan in scans.items()):
            tags.extend((prefix + "Detail", prefix + "ORM"))
    return tuple(tags)


def pixels(root, art, size, stamp, settings):
    maps, _ = read_scan(root, art["fab"], stamp)
    color = maps["BaseColor"]
    shape = (size, size)
    alpha = np.asarray(maps["Opacity"], np.float32) / 255 if "Opacity" in maps else None

    def resize(values):
        return np.asarray(Image.fromarray(values).resize(shape, Image.Resampling.LANCZOS))

    # Filter channels independently in linear space, weighted by opacity to prevent halos.
    coverage = resize(alpha) if alpha is not None else np.ones(shape, np.float32)
    def channel(image, srgb=False):
        x = np.asarray(image, np.float32) / 255
        if srgb:
            x = np.where(x <= .04045, x / 12.92, ((x + .055) / 1.055)**2.4)
        if alpha is None:
            return resize(x)
        return resize(x * alpha) / np.maximum(coverage, .001)

    rgb = np.stack([channel(color.getchannel(c), True) for c in "RGB"], axis=-1).clip(0, 1)
    rgb = np.where(rgb <= .0031308, 12.92 * rgb, 1.055 * rgb**(1 / 2.4) - .055)
    rgb *= art.get("tint", [1, 1, 1])
    normal = np.zeros((*shape, 3), np.float32)
    normal[:, :, 2] = 1
    if "Normal" in maps:
        normal = 2 * np.stack([channel(c) for c in maps["Normal"].split()], axis=-1) - 1
        if art["fab"]["normal"] == "opengl":
            normal[:, :, 1] *= -1
        normal[:, :, 2] = np.maximum(.01, normal[:, :, 2])
        normal /= np.linalg.norm(normal, axis=-1, keepdims=True)
        normal[coverage < .001] = [0, 0, 1]
    orm = np.stack([channel(maps[k]) if k in maps else np.full(shape, default, np.float32)
                    for k, default in (("AO", 1), ("Roughness", settings.get("roughness", .75)),
                                       ("Metallic", settings.get("metallic", 0)))], axis=-1)
    return tuple(np.rint(v.clip(0, 1) * 255).astype(np.uint8)
                 for v in (np.dstack((rgb, coverage)), .5 * normal + .5, orm))


def apply(root, args):
    """Copy one existing slot into a new, directly usable recipe. Never change its source."""
    from pipeline import recipes
    key, name = contract.identifier(args.asset), contract.identifier(args.output)
    asset = root / "assets" / key
    job = Job(root, asset, "fab-apply", verify=True)
    job.source(asset / "manifest.json")
    m = contract.manifest(asset)
    recipe = recipes.read(job, m, args.recipe)
    target = root / "materials/recipes" / (name + ".json")
    if target.resolve() != root.resolve() / target.relative_to(root) or target.exists():
        raise FileExistsError(f"Выберите новое имя рецепта: {name}")
    data = recipe["data"]
    stamp = args.decal is not None
    slot = contract.identifier(args.decal if stamp else args.layer)
    rows = data.get("decals" if stamp else "layers", [])
    row = next((r for r in rows if r["name"] == slot), None)
    if row is None:
        raise ValueError(f"В рецепте нет слота {slot}")
    record = library.cached(root, args.uid, "texture-set", args.file)
    if not record:
        raise FabError("Сначала выполните fab download или fab import для нужного texture-set")
    pin = dict(uid=args.uid, file=args.file, sha256=record["sha256"], normal=args.normal)
    if args.area_cm:
        pin["area_cm"] = args.area_cm
    scan = inspect(job, pin, stamp)
    w, h = scan["area_cm"]
    width = w if args.width_cm is None else args.width_cm
    if stamp:
        row.update(choices=[dict(fab=pin)], size_cm=[width, round(width * h / w, 6)])
    else:
        row.pop("texture", None)
        row.pop("tint", None)
        row.update(fab=pin, tile_cm=width)
    recipes.check_data(job, m, data)
    job.check_sources()
    # Hard-link a closed temporary file so concurrent writers cannot replace an existing recipe.
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        staged = Path(tmp) / "recipe.json"
        staged.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n", "utf-8")
        target.hardlink_to(staged)
    return dict(recipe=target.relative_to(root).as_posix(), slot=slot, source=scan,
                size_cm=[width, width * h / w], check=f"asset variants {key} --recipe {name} --check")

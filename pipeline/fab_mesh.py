"""Inspect a single cached FBX offline, keeping the UE5 library untouched."""
import subprocess
import zipfile

from PIL import Image

from pipeline import contract, fab_library as library
from pipeline.comfy import digest, load
from pipeline.fab_client import FabError, listing_id
from pipeline.jobs import checked_path, exclusive, write_json

LIMIT = 256 * 1024**2
CHANNELS = {"BaseColor": "RGB", "Roughness": "L", "Normal": "RGB", "Metallic": "L", "AO": "L"}


def unpack(source, folder):
    """Use only fixed file names. Reject ambiguous model/texture selections."""
    target = folder / "mesh.fbx"
    maps = {}
    if source.suffix == ".fbx":
        with source.open("rb") as stream:
            library.copy_stream(stream, target, LIMIT, source.stat().st_size)
    else:
        with zipfile.ZipFile(source) as archive:
            models = [f for f in archive.infolist() if f.filename.lower().endswith(".fbx")]
            if len(models) != 1:
                raise FabError("Нужен ровно один FBX. Выберите отдельный LOD.")
            with archive.open(models[0]) as stream:
                library.copy_stream(stream, target, LIMIT, models[0].file_size)
            for name, mode in CHANNELS.items():
                image = library.read_map(archive, name, mode, optional=True, limit=4096)
                if image is not None:
                    with image:
                        image.save(folder / (name + ".png"))
                        maps[name] = list(image.size)
    library.validate_payload(target, "fbx")
    return maps


def receipt(folder, identity):
    stats = load(checked_path(folder, "metrics.json"))
    if stats["triangles"] < 1:
        raise FabError("Сцена без треугольников")
    maps = {}
    files = ["mesh.fbx", "mesh.blend", "preview.png", "metrics.json"]
    for name in CHANNELS:
        path = checked_path(folder, name + ".png")
        if path.exists():
            with Image.open(path) as im:
                maps[name] = list(im.size)
            files.append(name + ".png")
    with Image.open(checked_path(folder, "preview.png")) as im:
        im.verify()
    return {**stats, **identity, "maps": maps,
            "files": {p: digest(checked_path(folder, p)) for p in files}}


def inspect(root, uid, slot, normal):
    uid = listing_id(uid)
    if normal not in ("opengl", "directx"):
        raise ValueError("Expected opengl or directx")
    record = library.cached(root, uid, "fbx", slot)
    if not record:
        raise FabError("Нужен локальный FBX. Сначала выполните fab download или import с --format fbx")
    src = library.directory(root, uid, "fbx", slot) / record["file"]
    dest = checked_path(root, f"runtime/fab-mesh/{uid}/{slot}/{normal}")
    identity = dict(uid=uid, source=record["source"], variant=slot, sha256=record["sha256"],
                    path=dest.relative_to(root).as_posix(), normal=normal)
    with exclusive(root / "runtime/fab"):
        if dest.exists():
            try:
                result = receipt(dest, identity)
                if result != load(checked_path(dest, "report.json")):
                    raise ValueError
            except (KeyError, OSError, TypeError, ValueError):
                raise FabError(f"Изменённый результат. Проверьте {dest}") from None
            return dict(result, cached=True)
        cfg = contract.settings()
        with library.stage(dest) as folder:
            unpack(src, folder)
            cmd = [cfg["blender"], "--background", "--factory-startup", "--disable-autoexec",
                   "--python-exit-code", "1", "--python", root / "blender/fab_mesh.py", "--", folder, normal]
            proc = subprocess.run(cmd, capture_output=True, timeout=cfg["timeout_s"])
            if proc.returncode:
                raise FabError("Blender FBX: " + (proc.stdout + proc.stderr).decode("utf-8", "replace")[-1400:])
            result = receipt(folder, identity)
            write_json(folder / "report.json", result)
    return result

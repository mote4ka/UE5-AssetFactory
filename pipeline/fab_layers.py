"""Two metric Quixel overlays for a fitted block. No network or edits to the source scans."""
import math
import re
import zipfile

import numpy as np
from PIL import Image

from pipeline import concrete, fab_library as library, finish, texture
from pipeline.comfy import digest, load
from pipeline.decals import ramp
from pipeline.fab_client import FabError, listing_id
from pipeline.jobs import checked_path, write_json

ROLES = ("cracks", "moss")
SRGB = np.arange(256, dtype=np.float32) / 255
LINEAR = np.where(SRGB <= .04045, SRGB / 12.92, ((SRGB + .055) / 1.055)**2.4)


def srgb(rgb):
    rgb = np.clip(rgb, 0, 1)
    return 255 * np.where(rgb <= .0031308, 12.92 * rgb, 1.055 * rgb**(1 / 2.4) - .055)


def validate(surface, profile):
    layers = surface["fab_layers"]
    if (profile is not None or not surface.get("detail") or not isinstance(layers, dict)
            or set(layers) != set(ROLES)):
        raise ValueError("fab_layers: нужны cracks и moss для блока с surface.detail")
    for row in layers.values():
        if not isinstance(row, dict) or set(row) != {"uid", "file", "sha256", "strength", "relief_mm", "tint_linear"}:
            raise ValueError("fab_layers: проверьте параметры слоя")
        if (listing_id(row["uid"]) != row["uid"] or
                not (row["file"] == "local" or type(row["file"]) is int and row["file"] > 0) or
                not isinstance(row["sha256"], str) or not re.fullmatch("[0-9a-f]{64}", row["sha256"])):
            raise ValueError("fab_layers: нужен UID, номер варианта и SHA-256")
        tint = row["tint_linear"]
        if not isinstance(tint, list) or len(tint) != 3 or any(
                type(x) not in (int, float) or not 0 <= x <= 2 for x in tint):
            raise ValueError("fab_layers: tint_linear требует три множителя от 0 до 2")
        for key, upper in (("strength", 1), ("relief_mm", 20)):
            if type(row[key]) not in (int, float) or not 0 <= row[key] <= upper:
                raise ValueError(f"fab_layers: {key} вне диапазона 0..{upper}")


def sources(root, surface, source=digest):
    """Check all pins, including the PNGs used by Cycles, even on cache hits."""
    base_dir = checked_path(root, "materials/" + surface["material"])
    receipt = checked_path(base_dir, "source.json")
    source(receipt)
    base = load(receipt)
    if base["id"] != surface["material"] or base["tile_size_m"] != surface["tile_size_m"]:
        raise FabError("Масштаб или имя базового материала отличается от source.json")
    for name in ("BaseColor", "Roughness"):
        if source(checked_path(base_dir, f"maps/{name}.png")) != base["maps"][name]["sha256"]:
            raise FabError(f"Базовая карта {name} изменена")
    result = {}
    for role, row in surface["fab_layers"].items():
        uid, slot = row["uid"], row["file"]
        rec = library.cached(root, uid, "texture-set", slot)
        if not rec:
            raise FabError(f"{role}: необходим локальный архив Fab {uid}, вариант {slot}")
        path = library.directory(root, uid, "texture-set", slot) / rec["file"]
        if source(path) != row["sha256"]:
            raise FabError(f"{role}: SHA-256 архива отличается от манифеста")
        result[role] = path
    return result


def read_scan(path, role):
    with zipfile.ZipFile(path) as archive:
        area = library.scan_area(archive)
        if not area or not all(.01 <= x <= 100 for x in area):
            raise FabError(f"{role}: нужен scanArea в метрах")
        names = ["BaseColor", "Roughness", "Displacement"]
        if role == "moss":
            names.append("Opacity")
        pixels = []
        size = None
        for name in names:
            with library.read_map(archive, name, "RGB" if name == "BaseColor" else "L", limit=4096) as im:
                if size and im.size != size:
                    raise FabError(f"{role}: размеры карт различаются")
                size = im.size
                if not math.isclose(size[0] / size[1], area[0] / area[1], rel_tol=.01):
                    raise FabError(f"{role}: пропорции карт отличаются от scanArea")
                pixels.append(np.asarray(im))
    return np.dstack(pixels), area


def sample(scan, u, v):
    """Wrapped bilinear sampling in metres. Only colour channels need sRGB decoding."""
    maps, (width, height) = scan
    rows, cols = maps.shape[:2]
    x = u * (cols / width) - .5
    y = -v * (rows / height) - .5
    ix, iy = np.floor(x).astype(np.int32), np.floor(y).astype(np.int32)
    a, b = (x - ix).astype(np.float32)[:, None], (y - iy).astype(np.float32)[:, None]

    def texel(dx, dy):
        raw = maps[(iy + dy) % rows, (ix + dx) % cols]
        val = raw.astype(np.float32) / 255
        val[:, :3] = LINEAR[raw[:, :3]]
        return val

    return ((1 - b) * ((1 - a) * texel(0, 0) + a * texel(1, 0)) +
            b * ((1 - a) * texel(0, 1) + a * texel(1, 1)))


def project(scan, points, normals):
    """Use object coordinates across UV seams. Offset opposite faces to vary the pattern."""
    weight = np.abs(normals)**6
    weight /= np.maximum(weight.sum(axis=1, keepdims=True), 1e-8)
    out = np.zeros((len(points), scan[0].shape[2]), np.float32)
    for axis, (u, v) in enumerate(((1, 2), (0, 2), (0, 1))):
        take = weight[:, axis] > 1e-6
        if take.any():
            pos = points[take]
            out[take] += weight[take, axis, None] * sample(
                scan, pos[:, u] + .98 + .51 * pos[:, axis], pos[:, v] + .14 + .19 * pos[:, axis])
    return out

def mix(data, base, rough, scans, settings, table):
    """Composite in linear light. Moss grows near damp footings and inside recesses."""
    pos, normal = data[:, :3], data[:, 3:6]
    cracks = project(scans["cracks"], pos, normal)
    moss = project(scans["moss"], pos, normal)
    for role, value in (("cracks", cracks), ("moss", moss)):
        value[:, :3] *= np.asarray(settings[role]["tint_linear"], np.float32)
    wide, patches, grain = (texture.noise3(pos, f, table) for f in (2.9, 13, 69))
    broken = .62 * wide + .25 * patches + .13 * grain
    hollow = 1 - ramp(cracks[:, 4], .23, .49)
    wet = 1 - ramp(pos[:, 2] + .32 * (wide - .5) + .09 * (patches - .5), .055, .32)
    concrete = data[:, 8] == 0
    a = settings["cracks"]["strength"] * concrete * ramp(broken + .18 * hollow + .10 * wet, .38, .68)
    growth = ramp(patches + .54 * (grain - .5) + .35 * hollow * a, .19, .60)
    b = settings["moss"]["strength"] * concrete * moss[:, 5] * growth * wet
    weights = np.column_stack(((1 - a) * (1 - b), a * (1 - b), b)).astype(np.float32)
    w0, w1, w2 = weights.T
    rgb = srgb(LINEAR[base] * w0[:, None] + cracks[:, :3] * w1[:, None] + moss[:, :3] * w2[:, None])
    rgb[w0 == 1] = base[w0 == 1]
    r = rough * w0 + cracks[:, 3] * w1 + moss[:, 3] * w2
    height = .001 * (settings["cracks"]["relief_mm"] * (cracks[:, 4] - .5) * w1 +
                     settings["moss"]["relief_mm"] * moss[:, 4] * w2)
    weights[~concrete] = 0
    return rgb, r, height, weights


def bake(work, surface, low, margin, paths):
    size, detail = surface["resolution"], surface["detail"]
    scans = {role: read_scan(paths[role], role) for role in ROLES}
    finish.geometry_maps(work, size)
    for name in ("BaseColor", "Roughness"):
        finish.normalize(work, size, name)
    folder = work / "textures/baked"

    def read(name):
        with Image.open(folder / (name + ".png")) as im:
            return np.array(im)

    base, rough, ao = read("BaseColor"), read("Roughness"), read("AO")
    fields = concrete.fields_for_block(low, size)
    valid = fields[:, :, 9] > 0
    values = np.zeros((size, size, 13), np.float32)
    mask = np.zeros((size, size, 3), np.uint8)
    counts = np.zeros(len(detail["decals"]), np.int64)
    table = np.random.default_rng(detail["seed"]).random((64, 64, 64), dtype=np.float32)
    totals = np.zeros(3, np.float64)
    for start in range(0, size, 96):
        s = slice(start, start + 96)
        ok = valid[s]
        data = fields[s][ok]
        color, r, bump, weights = mix(data, base[s][ok], rough[s][ok].astype(np.float32) / 255,
                                      scans, surface["fab_layers"], table)
        # Keep the existing steel, wear and stencil pass above the three concrete layers.
        result = concrete.shade(data, color, r, ao[s][ok].astype(np.float32) / 255,
                                low["profile"], detail, surface["metallic"] == "mask", table, counts)
        result[:, 6] += bump
        values[s][ok] = result
        mask[s][ok] = np.rint(weights * 255).astype(np.uint8)
        totals += weights.sum(axis=0, dtype=np.float64)
    if not np.isfinite(totals).all() or totals.sum() <= 0:
        raise ValueError("Invalid Fab layer weights")
    texture.save_maps(work, values, fields, margin, detail, counts, base=read("NormalGL"))
    Image.fromarray(mask).save(folder / "FabWeights.png")
    report = dict(base=surface["material"], channels=["base", *ROLES],
                  mean_weights=(totals / totals.sum()).round(6).tolist(),
                  layers={k: dict(surface["fab_layers"][k], size_px=scan[0].shape[1::-1], tile_m=scan[1])
                          for k, scan in scans.items()})
    write_json(work / "reports/fab_layers.json", report)

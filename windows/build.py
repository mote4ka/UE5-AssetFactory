"""Build the portable Windows x64 ZIP from committed sources. Run on Windows."""
import argparse
import hashlib
import json
from io import BytesIO
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import urllib.request
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "runtime/windows-downloads"
DIST = ROOT / "dist"
PYTHON = "3.13.17"
# https://www.python.org/downloads/release/python-31317/ (Windows embeddable 64-bit)
EMBED = (f"https://www.python.org/ftp/python/{PYTHON}/python-{PYTHON}-embed-amd64.zip",
         "9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38")

# Only public project inputs. Keep the validation Content directory and user data out.
PROJECT_FILE = re.compile(
    r"(?:AGENTS\.md|AssetFactory_UE5_Plan\.md|CHANGELOG\.md|README(?:\.ru)?\.md|"
    r"config\.example\.toml|pyproject\.toml|uv\.lock|setup_workspace\.py|git-excludes\.txt|"
    r"catalog/megascans\.json\.gz|assets/\w+/(?:manifest|reference)\.json|materials/\w+/source\.json|"
    r"materials/(?:weathering|recipes/\w+)\.json|workflows/[\w.]+\.json|"
    r"validation/(?:AssetValidation\.uproject|Config/DefaultEngine\.example\.ini)|"
    r"(?:pipeline|blender|unreal|tests)/\w+\.(?:py|hlsl|html)|docs/[\w.]+\.(?:md|html)|"
    r"windows/(?:launcher\.c|portable\.py|build\.py))"
)


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verified(url, digest):
    CACHE.mkdir(parents=True, exist_ok=True)
    file = CACHE / url.rsplit("/", 1)[1]
    if not file.exists():
        print("Downloading", file.name, flush=True)
        with tempfile.TemporaryDirectory(dir=CACHE) as tmp:
            part = Path(tmp) / file.name
            with urllib.request.urlopen(url, timeout=120) as response, part.open("xb") as out:
                shutil.copyfileobj(response, out)
            if sha(part) != digest:
                raise ValueError(f"SHA-256 mismatch for {file.name}")
            part.replace(file)
    elif sha(file) != digest:
        raise ValueError(f"SHA-256 mismatch for cached {file.name}")
    return file


def wheels(lock):
    # The lock has separate NumPy resolution branches for Python 3.11 and >= 3.12.
    app = next(p for p in lock["package"] if p["name"] == "baf")
    versions = {d["name"]: d.get("version") for d in app["dependencies"]
                if d.get("marker") in (None, "python_full_version >= '3.12'")}
    if set(versions) != {"numpy", "pillow"}:
        raise ValueError("Check Windows runtime dependencies against uv.lock")
    for name, version in versions.items():
        wheel, = [w for p in lock["package"]
                  if p["name"] == name and (version is None or version == p["version"])
                  for w in p["wheels"] if w["url"].endswith("-cp313-cp313-win_amd64.whl")]
        if not wheel["url"].startswith("https://files.pythonhosted.org/"):
            raise ValueError("Unexpected wheel source")
        yield wheel["url"], wheel["hash"].removeprefix("sha256:")


def extract(archive, dest, *, project=False):
    for entry in archive.infolist():
        name = entry.filename
        if entry.is_dir() or (project and not PROJECT_FILE.fullmatch(name)):
            continue
        if "\\" in name or ":" in name or name.startswith("/") or ".." in PurePosixPath(name).parts:
            raise ValueError(f"Invalid archive entry {name}")
        # Wheel data scripts are not used by the CLI. Keep native libraries and licenses.
        if ".data/" in name:
            if ".data/scripts/" in name:
                continue
            raise ValueError(f"Unsupported wheel layout {name}")
        target = dest / name
        target.parent.mkdir(parents=True, exist_ok=True)
        with archive.open(entry) as source, target.open("xb") as output:
            shutil.copyfileobj(source, output)


def bundle(folder):
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    # Git for Windows can otherwise rewrite LF to CRLF even in an archive.
    # A changed API graph digest invalidates the artist's saved GLB selection.
    src = subprocess.check_output(["git", "-c", "core.autocrlf=false", "archive",
                                   "--format=zip", revision], cwd=ROOT)
    with ZipFile(BytesIO(src)) as archive:
        extract(archive, folder, project=True)

    for graph in ("hy3d_20.api.json", "sdxl.api.json"):
        expected = subprocess.check_output(["git", "cat-file", "blob",
                                            f"{revision}:workflows/{graph}"], cwd=ROOT)
        if (folder / "workflows" / graph).read_bytes() != expected:
            raise ValueError(f"Workflow changed during packaging: {graph}")

    lock = tomllib.loads((folder / "uv.lock").read_text("utf-8"))
    version = tomllib.loads((folder / "pyproject.toml").read_text("utf-8"))["project"]["version"]
    runtime = folder / "python"
    dependencies = [EMBED, *wheels(lock)]
    for url, digest in dependencies:
        with ZipFile(verified(url, digest)) as archive:
            extract(archive, runtime if url == EMBED[0] else runtime / "packages")
    # Search only the bundled standard library, wheels and project, relative to the DLL.
    (runtime / "python313._pth").write_bytes(b"python313.zip\n.\npackages\n..\n")
    (folder / "BUILD.txt").write_text(
        f"AssetFactory {version} for Windows x64\nGit {revision}\n"
        "CPython license in python/LICENSE.txt. Wheel licenses in python/packages/*.dist-info/licenses/.\n"
        + "".join(f"\n{url}\nSHA256 {digest}\n" for url, digest in dependencies), "utf-8")

    subprocess.run(["gcc", "-municode", "-O2", "-Wall", "-Wextra", "-static", "-s",
                    "-Wl,--no-insert-timestamp", "windows/launcher.c", "-o", "asset.exe"],
                   cwd=folder, check=True)
    return version


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--desktop", action="store_true", help="Include the prebuilt Tauri release")
    args = parser.parse_args()
    if sys.platform != "win32" or subprocess.check_output(
            ["gcc", "-dumpmachine"], text=True).strip() != "x86_64-w64-mingw32":
        raise SystemExit("Use Windows with MinGW-w64 x64 GCC on PATH")
    DIST.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=DIST) as tmp:
        folder = Path(tmp) / "AssetFactory"
        version = bundle(folder)
        if args.desktop:
            binary = ROOT / "app/src-tauri/target/release/assetfactory-app.exe"
            if not binary.is_file() or not (folder / "catalog/megascans.json.gz").is_file():
                raise ValueError("Build the app and commit the title snapshot first")
            cfg = json.loads((ROOT / "app/src-tauri/tauri.conf.json").read_text("utf-8"))
            if cfg["version"] != version:
                raise ValueError("Desktop and CLI versions do not match")
            exe_data = binary.read_bytes().lower()
            for prefix in (":/users/", ":\\users\\"):
                if any(prefix.encode(fmt) in exe_data for fmt in ("ascii", "utf-16le")):
                    raise ValueError("Desktop binary includes a user path. Rebuild with npm run tauri:build")
            shutil.copyfile(binary, folder / "AssetFactory.exe")
            notices = folder / "licenses"
            notices.mkdir()
            for package in ("react", "react-dom", "scheduler", "lucide-react", "@tauri-apps/api"):
                license_file = "LICENSE-MIT" if package.startswith("@tauri") else "LICENSE"
                source = ROOT / "app/node_modules" / package / license_file
                shutil.copyfile(source, notices / (package.replace("/", "-") + ".txt"))
        suffix = "" if args.desktop else "-cli"
        name = f"AssetFactory-{version}{suffix}-windows-x64.zip"
        path = Path(tmp) / name
        with ZipFile(path, "x", ZIP_DEFLATED, compresslevel=6) as archive:
            for file in sorted(folder.rglob("*")):
                if file.is_file():
                    archive.write(file, file.relative_to(tmp).as_posix())
        # Test the archive in a different path before making it available for release.
        check = Path(tmp) / "Smoke test"
        with ZipFile(path) as archive:
            archive.extractall(check)
        exe = check / "AssetFactory/asset.exe"
        if args.desktop:
            search = subprocess.check_output(
                [exe, "fab", "find", "rubble", "--type", "mesh", "--format", "fbx"],
                cwd=check, timeout=60)
            result = json.loads(search)
            if not result["index"]["complete"] or not result["matches"]:
                raise ValueError("No offline mesh catalog in portable build")
        for command in (["--version"], ["variants", "--library", "--check"]):
            subprocess.run([exe, *command], cwd=check, check=True, timeout=60)
        digest = sha(path)
        path.replace(DIST / name)
        if args.desktop:
            # This copy discovers the working checkout one directory above dist/.
            shutil.copyfile(folder / "AssetFactory.exe", DIST / "AssetFactory.exe")
        (DIST / (name + ".sha256")).write_text(f"{digest}  {name}\n", encoding="ascii", newline="\n")
        print(name, digest)


if __name__ == "__main__":
    main()

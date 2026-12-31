"""Prepare an AssetFactory clone. Run with uv run --no-project --python 3.11 setup_workspace.py."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tomllib

ROOT = Path(__file__).resolve().parent
PROTECTED = (
    "config.local.toml", ".local/install", ".venv/example", "runtime/fab/archive.zip",
    "materials/demo/maps/BaseColor.png", "assets/demo/references/original.jpg",
    "assets/demo/generated/selected.json", "assets/demo/export/mesh.fbx",
    "assets/demo/reports/example.json", "validation/Content/test.uasset",
    "validation/Config/DefaultEngine.ini", "validation/Config/DefaultInput.ini",
)


def git(*args, check=True):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, encoding="utf-8",
                          check=check).stdout.strip()


def configure_git():
    if not shutil.which("git"):
        raise RuntimeError("Install Git for Windows and open a new PowerShell window")
    top = git("rev-parse", "--show-toplevel", check=False)
    if not top or Path(top).resolve() != ROOT:
        raise RuntimeError("Use a Git clone of this project. See docs/INSTALL.md")
    existing = git("config", "--local", "--get", "core.excludesFile", check=False)
    if not existing:
        git("config", "--local", "core.excludesFile", "git-excludes.txt")
    ignored = set(git("check-ignore", "--no-index", "--", *PROTECTED, check=False).splitlines())
    missing = set(PROTECTED) - ignored
    if missing:
        raise RuntimeError("Review local Git excludes before creating files: " + ", ".join(sorted(missing)))
    if any(b"\r\n" in p.read_bytes() for p in (ROOT / "workflows").glob("*.api.json")):
        print("WARNING: CRLF in workflow JSON changes approved hashes. See docs/INSTALL.md")
    print("Git exclusions verified.")


def create(path, data):
    try:
        with path.open("xb") as file:
            file.write(data)
        print("Created", path.relative_to(ROOT))
    except FileExistsError:
        print("Keeping", path.relative_to(ROOT))


def configure_files(paths):
    example = (ROOT / "config.example.toml").read_text("utf-8")
    config = ROOT / "config.local.toml"
    if paths and config.exists():
        raise FileExistsError("Edit paths in the existing config.local.toml or run without path options")
    lines = []
    for line in example.splitlines():
        key = line.partition("=")[0].strip()
        if key in paths:
            value = (ROOT / paths[key]).resolve()
            if key == "portable":
                valid = (value / "ComfyUI/main.py").is_file() and (value / "python_embeded/python.exe").is_file()
            else:
                valid = value.is_file()
            if not valid:
                raise ValueError(f"Check --{key}: {value}")
            line = f"{key} = " + json.dumps(value.as_posix(), ensure_ascii=False)
        lines.append(line)
    template = "\n".join(lines) + "\n"
    tomllib.loads(template)
    create(config, template.encode("utf-8"))
    folder = ROOT / "validation/Config"
    create(folder / "DefaultEngine.ini", (folder / "DefaultEngine.example.ini").read_bytes())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", help="Use cached uv packages only")
    parser.add_argument("--no-index", action="store_true", help="Skip background Fab title indexing")
    for option in ("blender", "unreal", "portable"):
        parser.add_argument("--" + option, type=Path, help="Override the example path on first setup only")
    args = parser.parse_args()
    configure_git()
    configure_files({k: v for k, v in vars(args).items() if isinstance(v, Path)})
    cmd = ["uv", "sync", "--frozen", "--python", "3.11"]
    if args.offline:
        cmd.append("--offline")
    subprocess.run(cmd, check=True, cwd=ROOT)
    if not (args.offline or args.no_index):
        subprocess.run(["uv", "run", "--offline", "--frozen", "python", "-m",
                        "pipeline.fab_index", "--auto"], cwd=ROOT, check=False)
    print("Review config.local.toml, then run: uv run --offline --frozen python -m pytest -q")


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, subprocess.CalledProcessError, ValueError) as exc:
        sys.exit(f"Setup failed: {exc}")

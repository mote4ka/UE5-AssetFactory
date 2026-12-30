"""The public checkout must be useful before downloading a single asset."""
import argparse
from pathlib import Path
import re
import shutil
import subprocess
import tomllib
from urllib.parse import unquote

import pytest

import setup_workspace as setup
from pipeline import fab

ROOT = Path(__file__).resolve().parents[1]


def test_documentation_links_and_archive_notes():
    for path in [*ROOT.glob("*.md"), *(ROOT / "docs").glob("*.md")]:
        text = path.read_text("utf-8")
        assert text.count(chr(96) * 3) % 2 == 0, path
        notes = re.findall(r"^\[\^file(\d+)\]:", text, re.M)
        assert set(notes) == set(re.findall(r"\[\^file(\d+)\](?!:)", text)), path
        assert len(notes) == len(set(notes)), path
        for link in re.findall(r"\]\(([^()]+)\)", text):
            if link.startswith(("http://", "https://", "mailto:")):
                continue
            name, _, anchor = link.partition("#")
            target = (path.parent / unquote(name.strip("<>"))).resolve() if name else path
            assert target.is_relative_to(ROOT) and target.exists(), (path, link)
            rel = target.relative_to(ROOT).parts
            assert rel[0] != "runtime" and rel[:2] != ("validation", "Content"), (path, link)
            if rel[0] == "assets":
                assert target.name in ("manifest.json", "reference.json"), (path, link)
            if anchor and target.suffix == ".md":
                headers = re.findall(r"^#+ (.*)$", target.read_text("utf-8"), re.M)
                fragments = {re.sub(r"[^\w -]", "", h.lower()).strip().replace(" ", "-") for h in headers}
                assert unquote(anchor) in fragments, (path, link)


def test_fab_commands_documented():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers()
    fab.add_commands(commands)
    doc = (ROOT / "docs/CLI.md").read_text("utf-8").split("## Fab и Quixel")[1]
    sub = next(a for a in commands.choices["fab"]._actions if isinstance(a, argparse._SubParsersAction))
    for cmd in sub.choices:
        assert re.search(chr(96) + re.escape(cmd) + r"\b", doc), cmd


def test_setup_preserves_local_work(tmp_path, monkeypatch):
    folder = tmp_path / "validation/Config"
    folder.mkdir(parents=True)
    for name in ("config.example.toml", "validation/Config/DefaultEngine.example.ini"):
        shutil.copyfile(ROOT / name, tmp_path / name)
    monkeypatch.setattr(setup, "ROOT", tmp_path)
    blender = tmp_path / "Диск c пробелами" / "blender.exe"
    blender.parent.mkdir()
    blender.touch()
    setup.configure_files({"blender": blender})
    config = tmp_path / "config.local.toml"
    assert tomllib.loads(config.read_text("utf-8"))["local"]["blender"] == blender.resolve().as_posix()
    for path in (config, folder / "DefaultEngine.ini"):
        path.write_text("manual", encoding="utf-8")
    setup.configure_files({})
    with pytest.raises(FileExistsError):
        setup.configure_files({"blender": blender})
    assert config.read_bytes() == (folder / "DefaultEngine.ini").read_bytes() == b"manual"


@pytest.mark.skipif(not shutil.which("git"), reason="Git not installed")
def test_setup_configures_only_local_excludes(tmp_path, monkeypatch):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    monkeypatch.setattr(setup, "ROOT", tmp_path)
    shutil.copyfile(ROOT / "git-excludes.txt", tmp_path / "git-excludes.txt")
    setup.configure_git()
    assert setup.git("config", "--local", "--get", "core.excludesFile") == "git-excludes.txt"
    (tmp_path / "custom.txt").write_text("", "utf-8")
    setup.git("config", "--local", "core.excludesFile", "custom.txt")
    with pytest.raises(RuntimeError, match="excludes"):
        setup.configure_git()
    assert setup.git("config", "--local", "--get", "core.excludesFile") == "custom.txt"

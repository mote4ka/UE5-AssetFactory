"""CLI startup for the portable Windows release."""
from contextlib import redirect_stdout
import ctypes
from pathlib import Path
import sys
import tomllib

import setup_workspace


def main():
    root = Path(__file__).resolve().parents[1]
    version = tomllib.loads((root / "pyproject.toml").read_text("utf-8"))["project"]["version"]
    if sys.argv[1:] == ["--version"]:
        print(f"AssetFactory {version} (Windows x64, Python {sys.version.split()[0]})")
        return 0
    try:
        if not ((root / "config.local.toml").exists() and
                (root / "validation/Config/DefaultEngine.ini").exists()):
            # Keep machine-readable stdout clean even on the first launch from Tauri.
            with redirect_stdout(sys.stderr):
                setup_workspace.configure_files({})
    except OSError as exc:
        print(f"Extract the complete ZIP into a writable folder. {exc}", file=sys.stderr)
        return 1

    from pipeline import cli
    if len(sys.argv) > 1:
        return cli.main()
    print(f"AssetFactory {version} | Windows x64")
    print("Checking the five bundled recipes...")
    sys.argv[1:] = ["variants", "--library", "--check"]
    result = cli.main()
    if result == 0:
        from pipeline.fab_index import autostart
        autostart(root)
    print(f"\nOpen PowerShell in {root}")
    print(r"Run .\asset.exe --help for commands. Edit config.local.toml before building.")
    print("See README.md (English) or README.ru.md (Русский).")
    # Keep a double-clicked console open. Do not pause scripts or terminal commands.
    if sys.stdin.isatty() and ctypes.windll.kernel32.GetConsoleProcessList(
            (ctypes.c_ulong * 2)(), 2) == 1:
        input("Press Enter to close...")
    return result


if __name__ == "__main__":
    sys.exit(main())

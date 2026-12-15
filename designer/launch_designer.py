from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

# Project root directory one level above designer
ROOT = Path(__file__).resolve().parents[1]


# Adds designer plugin and project paths to the subprocess environment
def build_env() -> dict:
    env = os.environ.copy()
    plugin_dir = str(ROOT / "designer")
    existing_plugins = env.get("PYSIDE_DESIGNER_PLUGINS", "")
    env["PYSIDE_DESIGNER_PLUGINS"] = (
        plugin_dir + os.pathsep + existing_plugins).rstrip(os.pathsep)
    python_path = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = (
        str(ROOT) + os.pathsep + python_path).rstrip(os.pathsep)
    return env


# Finds the pyside6 designer executable on PATH or inside PySide6
def find_designer() -> str:
    exe = shutil.which("pyside6-designer")
    if exe:
        return exe
    try:
        import PySide6
    except ImportError:
        pass
    else:
        import PySide6
        pkg = Path(PySide6.__file__).parent
        sibling = Path(sys.executable).with_name("pyside6-designer.exe")
        candidates = [
            sibling,
            sibling.with_suffix(""),
            pkg / "designer.exe",
            pkg / "Qt" / "bin" / "designer.exe",
        ]
        for candidate in candidates:
            if candidate.exists():
                return str(candidate)
    sys.exit("pyside6-designer not found. Install it with: pip install pyside6-essentials")


# Launches Qt Designer with live Whiskipedia custom widgets
def main() -> int:
    args = sys.argv[1:]
    if not args:
        default = ROOT / "ui" / "main_window.ui"
        args = [str(default)] if default.exists() else []
    designer = find_designer()
    print(f"Starting Qt Widgets Designer: {designer}")
    return subprocess.run([designer, *args], env=build_env()).returncode


if __name__ == "__main__":
    raise SystemExit(main())
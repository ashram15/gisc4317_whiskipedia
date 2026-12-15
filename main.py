from __future__ import annotations

import sys
from pathlib import Path

# Add project root to import path
PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from PySide6.QtGui import QFont, QIcon
from PySide6.QtWidgets import QApplication

# Register promoted custom widgets before loading any UI forms
import widgets
from app import db as dbm
from app.palette import apply_theme


# Loads the Whiskipedia application icon from the icons folder
def _app_icon() -> QIcon:
    icons_dir = PROJECT_ROOT / "icons"
    candidates = ("whiskipedia.ico", "whiskipedia.png", "whiskipedia.svg") if sys.platform == "win32" else (
        "whiskipedia.png", "whiskipedia.svg", "whiskipedia.ico"
    )
    for name in candidates:
        path = icons_dir / name
        if path.exists():
            icon = QIcon(str(path))
            if not icon.isNull():
                return icon
    return QIcon()


# Initializes theme, icon, SQLite storage, and launches the main shell
def main() -> int:
    # Ensure Windows taskbar pins Whiskipedia with its own icon instead of Python
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("EPPS.Whiskipedia")
        except Exception:
            pass

    app = QApplication(sys.argv)
    app.setApplicationName("Whiskipedia")
    app.setOrganizationName("EPPS")
    app.setDesktopFileName("whiskipedia")
    app.setStyle("Fusion")
    app.setFont(QFont("Segoe UI", 10))
    icon = _app_icon()
    if not icon.isNull():
        app.setWindowIcon(icon)
    apply_theme(app)

    conn = dbm.connect()

    from controllers.shell import Shell
    shell = Shell(conn)
    if not icon.isNull():
        shell.win.setWindowIcon(icon)
    shell.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())

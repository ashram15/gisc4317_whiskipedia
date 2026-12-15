from __future__ import annotations

from PySide6.QtCore import QSettings


# Returns the per user Whiskipedia INI settings store
def settings() -> QSettings:
    return QSettings(QSettings.IniFormat, QSettings.UserScope, "EPPS", "Whiskipedia")

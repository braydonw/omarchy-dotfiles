"""Canonical repository paths and shipped QML/JS file discovery for tests."""

from __future__ import annotations

import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / "bin/omasync"
LIB = ROOT / "lib"
I18N_EN = ROOT / "i18n/en.json"
QML_TESTS = ROOT / "tests/qml"
QML_STUBS = Path(__file__).resolve().parent / "qml"


def _find_qmltestrunner() -> Path | None:
    arch_default = Path("/usr/lib/qt6/bin/qmltestrunner")
    if arch_default.is_file():
        return arch_default
    found = shutil.which("qmltestrunner")
    return Path(found) if found else None


QMLTESTRUNNER: Path | None = _find_qmltestrunner()


def shipped_qml_files() -> list[Path]:
    """Return sorted paths of all shipped QML files (never test QML files)."""
    files = [ROOT / "Omasync.qml", ROOT / "Dashboard.qml"]
    files.extend(sorted((ROOT / "components").glob("*.qml")))
    files.extend(sorted((ROOT / "views").glob("*.qml")))
    return sorted(p for p in files if p.is_file())


def shipped_js_files() -> list[Path]:
    """Return all shipped JavaScript files used by the QML plugin."""
    return [
        ROOT / "Actions.js",
        ROOT / "AppGroups.js",
        ROOT / "components/Safe.js",
    ]

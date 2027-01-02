"""Offscreen QML test harness with real i18n/en.json catalog and strict warning checks."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from support.paths import I18N_EN, QML_STUBS, QML_TESTS, QMLTESTRUNNER, ROOT
from support.sandbox import headless_qt_env

_WARNING_PATTERNS = (
    re.compile(r"\bQWARN\b"),
    re.compile(r"\bTypeError:"),
    re.compile(r"\bReferenceError:"),
    re.compile(r"Unable to assign"),
    re.compile(r"QML [^:]+: Error"),
    re.compile(r"cannot assign", re.IGNORECASE),
    re.compile(r"Binding loop"),
)

_EN_CATALOG_JS: str | None = None


def _en_catalog_js() -> str:
    global _EN_CATALOG_JS
    if _EN_CATALOG_JS is None:
        raw = json.loads(I18N_EN.read_text(encoding="utf-8"))
        _EN_CATALOG_JS = ".pragma library\nvar DATA = " + json.dumps(raw, ensure_ascii=True) + ";\n"
    return _EN_CATALOG_JS


def stage_qml_env(qml_dir: Path) -> Path:
    """Populate qml_dir with stub modules, real EnCatalog.js, PanelCase.qml, and shipped QML/JS."""
    qml_dir.mkdir(parents=True, exist_ok=True)
    shutil.copytree(QML_STUBS, qml_dir, dirs_exist_ok=True)
    (qml_dir / "qs/Commons/EnCatalog.js").write_text(_en_catalog_js(), encoding="utf-8")
    for rel in ("components", "views", "Dashboard.qml", "Omasync.qml", "Actions.js", "AppGroups.js"):
        link = qml_dir / rel
        if not link.exists() and not link.is_symlink():
            link.symlink_to(ROOT / rel)
    return qml_dir


def find_unexpected_warnings(output: str, allowed_warnings: tuple[str, ...] = ()) -> list[str]:
    """Return lines from qmltestrunner output that match warning/error patterns."""
    bad: list[str] = []
    for line in output.splitlines():
        if any(pat.search(line) for pat in _WARNING_PATTERNS):
            if any(allow in line for allow in allowed_warnings):
                continue
            bad.append(line)
    return bad


class QmlCase(unittest.TestCase):
    """Base TestCase for running tests/qml/tst_*.qml via qmltestrunner offscreen."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.home = self.base / "home"
        self.home.mkdir()

    def require_qmltestrunner(self) -> Path:
        if QMLTESTRUNNER is not None and QMLTESTRUNNER.is_file():
            return QMLTESTRUNNER
        if os.environ.get("OMASYNC_REQUIRE_QML") == "1":
            self.fail("OMASYNC_REQUIRE_QML=1 is set, but qmltestrunner was not found")
        self.skipTest("qmltestrunner is needed for QML tests")

    def run_qml(
        self,
        test_file: str | Path,
        *,
        timeout: int = 45,
        allowed_warnings: tuple[str, ...] = (),
        extra_env: dict[str, str] | None = None,
    ) -> str:
        runner = self.require_qmltestrunner()
        source = Path(test_file)
        if not source.is_absolute():
            source = QML_TESTS / source
        if not source.is_file():
            self.fail(f"QML test file not found: {source}")

        qml_dir = self.base / f"qml_{source.stem}"
        stage_qml_env(qml_dir)
        staged = qml_dir / source.name
        if staged.exists() or staged.is_symlink():
            staged.unlink()
        staged.symlink_to(source)

        env = headless_qt_env(self.home)
        if extra_env:
            env.update(extra_env)

        p = subprocess.run(
            [str(runner), "-input", str(staged), "-import", str(qml_dir)],
            cwd=qml_dir,
            env=env,
            stdin=subprocess.DEVNULL,
            text=True,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
        combined = p.stdout + p.stderr
        self.assertEqual(p.returncode, 0, combined)
        self.assertIn("0 failed, 0 skipped", combined)
        bad_warnings = find_unexpected_warnings(combined, allowed_warnings=allowed_warnings)
        self.assertEqual(
            bad_warnings,
            [],
            f"Unexpected QML warnings/errors in {source.name}:\n" + "\n".join(bad_warnings),
        )
        return combined

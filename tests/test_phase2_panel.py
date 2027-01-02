"""Phase 2 panel protocol, BoundedProcess lifecycle, watch-only FileView, and cursor tests."""

import importlib.machinery
import importlib.util
import json
import os
import pty
import re
import shutil
import signal
import subprocess
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import test_omasync

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "bin/omasync"
QMLTESTRUNNER = Path("/usr/lib/qt6/bin/qmltestrunner")
headless_qt_env = test_omasync.headless_qt_env


def load_cli_module():
    loader = importlib.machinery.SourceFileLoader("omasync_cli_mod", str(CLI))
    spec = importlib.util.spec_from_loader("omasync_cli_mod", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def _write_qml_stubs(qml_dir):
    """Create isolated Quickshell/qs.Commons/qs.Ui stubs for testing real Omasync QML files."""
    qs_commons = qml_dir / "qs/Commons"
    qs_commons.mkdir(parents=True, exist_ok=True)
    (qs_commons / "qmldir").write_text(
        "module qs.Commons\n"
        "singleton Style 1.0 Style.qml\n"
        "singleton Color 1.0 Color.qml\n"
        "singleton Util 1.0 Util.qml\n"
        "singleton I18n 1.0 I18n.qml\n"
        "Translations 1.0 Translations.qml\n"
    )
    (qs_commons / "Style.qml").write_text(
        "pragma Singleton\nimport QtQuick\nQtObject {\n"
        "  function space(n) { return n }\n"
        "  function duration(ms) { return 0 }\n"
        "  function selectedFillFor(a, b) { return '#33445566' }\n"
        "  property int cornerRadius: 4\n"
        "  property var font: ({ family: 'sans', body: 13, bodySmall: 11, caption: 10, title: 15, icon: 15 })\n"
        "}\n"
    )
    (qs_commons / "Color.qml").write_text(
        "pragma Singleton\nimport QtQuick\nQtObject {\n"
        "  property color accent: '#4488ff'\n"
        "  property color warning: '#ccaa44'\n"
        "  property color urgent: '#dd4444'\n"
        "  property var popups: ({ text: '#ffffff', background: '#111111' })\n"
        "}\n"
    )
    (qs_commons / "Util.qml").write_text(
        "pragma Singleton\nimport QtQuick\nQtObject {\n"
        "  property bool rtlMode: false\n"
        "  function alpha(c, a) { return Qt.rgba(c ? c.r : 0, c ? c.g : 0, c ? c.b : 0, a) }\n"
        "  function readingKey(event) {\n"
        "    if (!rtlMode) return event.key\n"
        "    if (event.key === Qt.Key_Left) return Qt.Key_Right\n"
        "    if (event.key === Qt.Key_Right) return Qt.Key_Left\n"
        "    return event.key\n"
        "  }\n"
        "}\n"
    )
    (qs_commons / "I18n.qml").write_text(
        "pragma Singleton\nimport QtQuick\nQtObject {\n"
        "  property bool rightToLeft: false\n"
        "  property string formatLocale: 'en_US'\n"
        "  function formatNumber(n) { return String(n) }\n"
        "}\n"
    )
    (qs_commons / "Translations.qml").write_text(
        "import QtQuick\nQtObject {\n"
        "  property string directory: ''\n"
        "  function t(k) { return 'TR:' + k }\n"
        "  function tn(k, n) { return 'TR:' + k + ':' + n + ':%1' }\n"
        "}\n"
    )

    qs_ui = qml_dir / "qs/Ui"
    qs_ui.mkdir(parents=True, exist_ok=True)
    (qs_ui / "qmldir").write_text(
        "module qs.Ui\n"
        "Panel 1.0 Panel.qml\n"
        "BarIconButton 1.0 BarIconButton.qml\n"
        "KeyboardPanel 1.0 KeyboardPanel.qml\n"
        "PanelToolTip 1.0 PanelToolTip.qml\n"
        "PanelActionButton 1.0 PanelActionButton.qml\n"
    )
    (qs_ui / "Panel.qml").write_text(
        "import QtQuick\nItem {\n"
        "  property var bar: null\n"
        "  property string moduleName: ''\n"
        "  property string ipcTarget: ''\n"
        "  property bool opened: false\n"
        "  function toggle() { opened = !opened }\n"
        "  function close() { opened = false }\n"
        "}\n"
    )
    (qs_ui / "BarIconButton.qml").write_text(
        "import QtQuick\nItem {\n"
        "  property var bar: null\n"
        "  property string text: ''\n"
        "  property bool active: false\n"
        "  property string tooltipText: ''\n"
        "  signal pressed(int mouseButton)\n"
        "  implicitWidth: 24; implicitHeight: 24\n"
        "}\n"
    )
    (qs_ui / "KeyboardPanel.qml").write_text(
        "import QtQuick\nItem {\n"
        "  property var owner: null\n"
        "  property var bar: null\n"
        "  property var anchorItem: null\n"
        "  property bool open: false\n"
        "  property var focusTarget: null\n"
        "  property real contentWidth: 526\n"
        "  property real contentHeight: 484\n"
        "  property Component content: null\n"
        "  property var loadedContent: null\n"
        "  function fittedContentWidth(w) { return w }\n"
        "  function fittedContentHeight(h) { return h }\n"
        "  function ensureContent() {\n"
        "    if (!loadedContent && content) loadedContent = content.createObject(this)\n"
        "    return loadedContent\n"
        "  }\n"
        "}\n"
    )
    (qs_ui / "PanelToolTip.qml").write_text(
        "import QtQuick\nItem {\n"
        "  property var target: null\n"
        "  property string text: ''\n"
        "  property bool showing: false\n"
        "  property real implicitContentWidth: 0\n"
        "  property real leftPadding: 0\n"
        "  property real rightPadding: 0\n"
        "}\n"
    )
    (qs_ui / "PanelActionButton.qml").write_text(
        "import QtQuick\nItem {\n"
        "  property int size: 22\n"
        "  property string iconText: ''\n"
        "  property color foreground: '#ffffff'\n"
        "  property bool outlined: false\n"
        "  property string tooltipText: ''\n"
        "  signal clicked()\n"
        "}\n"
    )

    quickshell = qml_dir / "Quickshell"
    quickshell.mkdir(parents=True, exist_ok=True)
    (quickshell / "qmldir").write_text("module Quickshell\nsingleton Quickshell 1.0 Quickshell.qml\n")
    (quickshell / "Quickshell.qml").write_text(
        "pragma Singleton\nimport QtQuick\nQtObject {\n"
        "  property var envVars: ({ HOME: '/tmp/fake-home' })\n"
        "  property var detachedCalls: []\n"
        "  function env(k) { return envVars[k] || '' }\n"
        "  function execDetached(cmd) { detachedCalls = detachedCalls.concat([cmd]) }\n"
        "}\n"
    )

    qs_io = quickshell / "Io"
    qs_io.mkdir(parents=True, exist_ok=True)
    (qs_io / "qmldir").write_text(
        "module Quickshell.Io\n"
        "Process 1.0 Process.qml\n"
        "SplitParser 1.0 SplitParser.qml\n"
        "FileView 1.0 FileView.qml\n"
        "singleton MockBus 1.0 MockBus.qml\n"
    )
    (qs_io / "MockBus.qml").write_text(
        "pragma Singleton\nimport QtQuick\nQtObject {\n"
        "  property var procs: []\n"
        "  property var fileViews: []\n"
        "  property int fileReadCalls: 0\n"
        "  property int signalCalls: 0\n"
        "  property var signalsSent: []\n"
        "  property int nextPid: 1000\n"
        "  property bool autoAssignPid: true\n"
        "  function reset() {\n"
        "    procs = []; fileViews = []; fileReadCalls = 0; signalCalls = 0; signalsSent = []; autoAssignPid = true\n"
        "  }\n"
        "}\n"
    )
    (qs_io / "SplitParser.qml").write_text(
        "import QtQuick\nQtObject {\n"
        "  property string splitMarker: '\\n'\n"
        "  signal read(string data)\n"
        "}\n"
    )
    (qs_io / "FileView.qml").write_text(
        "import QtQuick\nQtObject {\n"
        "  property string path: ''\n"
        "  property bool preload: true\n"
        "  property bool watchChanges: false\n"
        "  property bool printErrors: true\n"
        "  signal fileChanged()\n"
        "  signal loaded()\n"
        "  function reload() { MockBus.fileReadCalls += 1 }\n"
        "  function text() { MockBus.fileReadCalls += 1; return '' }\n"
        "  Component.onCompleted: {\n"
        "    if (preload) MockBus.fileReadCalls += 1\n"
        "    MockBus.fileViews = MockBus.fileViews.concat([this])\n"
        "  }\n"
        "}\n"
    )
    (qs_io / "Process.qml").write_text(
        "import QtQuick\nQtObject {\n"
        "  property var command: []\n"
        "  property bool running: false\n"
        "  property int processId: 0\n"
        "  property var stdout: null\n"
        "  property var stderr: null\n"
        "  property bool autoAssignPid: true\n"
        "  signal exited(int exitCode, int exitStatus)\n"
        "  onRunningChanged: {\n"
        "    if (running) {\n"
        "      if (MockBus.autoAssignPid && processId === 0) processId = ++MockBus.nextPid\n"
        "      MockBus.procs = MockBus.procs.concat([this])\n"
        "    }\n"
        "  }\n"
        "  function signal(sig) {\n"
        "    MockBus.signalCalls += 1\n"
        "    MockBus.signalsSent = MockBus.signalsSent.concat([{ proc: this, sig: sig, pid: processId }])\n"
        "  }\n"
        "  function emitStdout(s) { if (stdout) stdout.read(s) }\n"
        "  function emitStderr(s) { if (stderr) stderr.read(s) }\n"
        "  function finish(code) { running = false; exited(code, 0) }\n"
        "}\n"
    )

    for rel in ("components", "views", "Dashboard.qml", "Omasync.qml", "Actions.js", "AppGroups.js"):
        link = qml_dir / rel
        if not link.exists():
            link.symlink_to(ROOT / rel)


class Phase2PanelTests(unittest.TestCase):
    setUp = test_omasync.Omasync.setUp
    cmd = test_omasync.Omasync.cmd
    cli = test_omasync.Omasync.cli
    py = test_omasync.Omasync.py
    write = test_omasync.Omasync.write
    fake_pacman = test_omasync.Omasync.fake_pacman

    def panel(self, *args, fail=False):
        p = subprocess.run(
            [str(CLI), "--panel", *args],
            cwd=self.base,
            env=self.env,
            stdin=subprocess.DEVNULL,
            text=True,
            capture_output=True,
            timeout=20,
            check=False,
        )
        self.assertEqual(bool(p.returncode), fail, p.stdout + p.stderr)
        p.stdout.encode("ascii")
        return json.loads(p.stdout)

    def test_stdio_collector_is_banned_across_qml(self):
        for qml_file in ROOT.rglob("*.qml"):
            self.assertNotIn("StdioCollector", qml_file.read_text(), str(qml_file))

    def test_panel_ascii_envelope_and_legacy_json_compatibility(self):
        remote = self.base / "origin"
        self.cmd("git", "init", "--bare", "-b", "main", remote)
        self.cmd("git", "--git-dir", self.repo, "remote", "add", "origin", remote)

        # Unicode in file path & commit message must be ASCII-escaped in --panel.
        self.write(".config/café.txt", "héllo 🚀\n")
        self.cli("add", ".config/café.txt")
        self.cli("checkpoint", "Add café 🚀 config")

        for args in (
            ("status",),
            ("diff",),
            ("history",),
            ("info",),
            ("file-page", "tracked", "0", "--", ""),
            ("push", "--dry-run"),
            ("sync", "--dry-run"),
        ):
            env_resp = self.panel(*args)
            self.assertEqual(env_resp["v"], 1)
            self.assertTrue(env_resp["ok"])
            self.assertFalse(env_resp["truncated"])
            self.assertIn("data", env_resp)

        # Public --json shape remains un-enveloped and backwards-compatible.
        sync_json = self.cli("sync", "--dry-run")
        self.assertEqual(sync_json["action"], "push")
        self.assertEqual(sync_json["resolved_action"], "push")
        self.assertNotIn("v", sync_json)

        push_env = self.panel("push", "--dry-run")
        self.assertEqual(push_env["data"]["action"], "push")
        self.assertIn("review_token", push_env["data"])

        # --panel --help emits valid v1 envelope instead of argparse plain text.
        help_env = self.panel("--help")
        self.assertEqual(help_env["v"], 1)
        self.assertTrue(help_env["ok"])
        self.assertIn("Omasync", help_env["data"])

        # Interactive / terminal-only commands under --panel fail cleanly as structured JSON envelopes.
        for bad_args in (
            ("setup",),
            ("apply",),
            ("tick",),
            ("profile", "use", "shared"),
            ("apps", "install", "vim"),
            ("apps", "create", "foo"),
            ("--terminal", "status"),
        ):
            bad_env = self.panel(*bad_args, fail=True)
            self.assertEqual(bad_env["v"], 1)
            self.assertFalse(bad_env["ok"])
            self.assertIn("terminal", bad_env["what"].lower())

        # Empty success (main returning None) still emits a valid v1 JSON envelope under --panel.
        none_out = self.py(
            textwrap.dedent(
                f"""
                import contextlib, io, json, sys
                from pathlib import Path
                from importlib.machinery import SourceFileLoader
                from importlib.util import module_from_spec, spec_from_loader

                cli_path = Path({str(CLI)!r})
                loader = SourceFileLoader("omasync_cli_none", str(cli_path))
                spec = spec_from_loader("omasync_cli_none", loader)
                cli_mod = module_from_spec(spec)
                loader.exec_module(cli_mod)
                cli_mod.main = lambda _o: None
                sys.argv = [str(cli_path), "--panel", "status"]
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    code = cli_mod.cli()
                assert code == 0, code
                env = json.loads(buf.getvalue())
                assert env == {{"v": 1, "ok": True, "data": {{}}, "truncated": False}}, env
                print("NONE_ENVELOPE_OK")
                """
            )
        )
        self.assertIn("NONE_ENVELOPE_OK", none_out)

        # Live TTY stdin (with master kept open) must NEVER trigger prompts under --panel.
        for tty_args, expected_fragment in (
            (("audit", "save"), "--yes"),
            (("--terminal", "status"), "terminal"),
        ):
            master, slave = pty.openpty()
            try:
                tty_proc = subprocess.run(
                    [str(CLI), "--panel", *tty_args],
                    cwd=self.base,
                    env=self.env,
                    stdin=slave,
                    text=True,
                    capture_output=True,
                    timeout=5,
                    check=False,
                )
            finally:
                os.close(slave)
                os.close(master)
            self.assertNotEqual(tty_proc.returncode, 0)
            tty_proc.stdout.encode("ascii")
            tty_env = json.loads(tty_proc.stdout)
            self.assertEqual(tty_env["v"], 1)
            self.assertFalse(tty_env["ok"])
            self.assertIn(
                expected_fragment,
                (tty_env["what"] + " " + tty_env["todo"]).lower(),
            )

        # --json --yes apply preserves noninteractive choose() compatibility when no setup tasks exist.
        self.write(".config/omasync/config.toml", "version = 1\n")
        apply_out = self.py(
            textwrap.dedent(
                f"""
                import contextlib, io, json, sys
                from pathlib import Path
                from importlib.machinery import SourceFileLoader
                from importlib.util import module_from_spec, spec_from_loader

                cli_path = Path({str(CLI)!r})
                loader = SourceFileLoader("omasync_cli_apply", str(cli_path))
                spec = spec_from_loader("omasync_cli_apply", loader)
                cli_mod = module_from_spec(spec)
                loader.exec_module(cli_mod)

                cli_mod.cfg.apps.inventory = lambda *_a, **_kw: []
                cli_mod.cfg.tasks.verify = lambda *_a, **_kw: None
                sys.argv = [str(cli_path), "--json", "--yes", "apply"]
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    assert cli_mod.cli() == 0
                assert isinstance(json.loads(buf.getvalue()), dict)
                print("JSON_APPLY_OK")
                """
            )
        )
        self.assertIn("JSON_APPLY_OK", apply_out)

    def test_panel_truncation_and_fail_closed_budgets(self):
        cli_mod = load_cli_module()

        # String truncation on diff / compare / suggest
        long_diff = "diff --git a/x b/x\n" + ("+line café\n" * 400)
        encoded_diff = cli_mod.encode_panel_envelope(long_diff, "diff", budget=600)
        encoded_diff.encode("ascii")
        self.assertLessEqual(len(encoded_diff), 600)
        parsed_diff = json.loads(encoded_diff)
        self.assertTrue(parsed_diff["ok"])
        self.assertTrue(parsed_diff["truncated"])
        self.assertGreater(parsed_diff["omitted_bytes"], 0)
        self.assertIsInstance(parsed_diff["data"], str)

        # Array truncation on history / apps
        items = [{"id": f"{i:040x}", "time": i, "name": f"Commit {i} café"} for i in range(40)]
        encoded_hist = cli_mod.encode_panel_envelope(items, "history", budget=600)
        encoded_hist.encode("ascii")
        self.assertLessEqual(len(encoded_hist), 600)
        parsed_hist = json.loads(encoded_hist)
        self.assertTrue(parsed_hist["ok"])
        self.assertTrue(parsed_hist["truncated"])
        self.assertGreater(parsed_hist["omitted_bytes"], 0)
        self.assertIsInstance(parsed_hist["data"], list)
        self.assertLess(len(parsed_hist["data"]), 40)

        # Non-truncatable confirmation/selection payloads MUST fail closed!
        big_files = [f".config/file-{i}" for i in range(50)]
        with self.assertRaises(ValueError):
            cli_mod.encode_panel_envelope(
                {"action": "pull", "files": big_files, "review_token": "a" * 64},
                "pull",
                dry_run=True,
                budget=300,
            )
        with self.assertRaises(ValueError):
            cli_mod.encode_panel_envelope(
                {"files": [{"name": f, "code": " M"} for f in big_files], "ready": True},
                "status",
                budget=300,
            )

        # Exact-budget truncated envelope + print() newline must fit strictly within PANEL_BUDGETS!
        self.py(
            f"""
import io, contextlib, importlib.machinery, importlib.util, signal
from unittest.mock import patch
loader = importlib.machinery.SourceFileLoader("cli_mod", {str(CLI)!r})
spec = importlib.util.spec_from_loader("cli_mod", loader)
mod = importlib.util.module_from_spec(spec)
loader.exec_module(mod)
giant_diff = "diff --git a/x b/x\\n" + ("+line\\n" * 60000)
buf = io.StringIO()
with patch.object(mod, "main", return_value=giant_diff), \\
     patch.object(mod.sys, "argv", ["omasync", "--panel", "diff"]), \\
     contextlib.redirect_stdout(buf):
    rc = mod.cli()
assert rc == 0
raw_bytes = buf.getvalue().encode("ascii")
assert len(raw_bytes) <= mod.PANEL_BUDGETS["diff"], len(raw_bytes)
# Non-panel invocation leaves SIGTERM at default handler (M3)
assert signal.getsignal(signal.SIGTERM) == signal.SIG_DFL
"""
        )

        # Oversized push_error falls back to minimal envelope preserving data.id AND fitting <= 280 bytes!
        minimal_raw = cli_mod.encode_panel_envelope(
            {"id": "deadbeef" * 5, "push_error": "x" * 2000},
            "checkpoint-push",
            budget=280,
        )
        self.assertLessEqual(len(minimal_raw.encode("ascii")) + 1, 280)
        minimal = json.loads(minimal_raw)
        self.assertFalse(minimal["ok"])
        self.assertEqual(minimal["data"]["id"], "deadbeef" * 5)

        # Oversized audit report truncates added/removed collections cleanly (Astra Low #2)
        audit_payload = {
            "previous": "4.6.2",
            "version": "4.6.3",
            "baseline": True,
            "packages": {"added": [f"pkg-{i}" for i in range(60)], "removed": []},
            "launchers": {"added": [], "removed": [f"app-{i}" for i in range(40)]},
            "catalog": {"added": [], "removed": []},
            "defaults_changed": [],
        }
        audit_raw = cli_mod.encode_panel_envelope(audit_payload, "audit", budget=500)
        self.assertLessEqual(len(audit_raw.encode("ascii")) + 1, 500)
        audit_parsed = json.loads(audit_raw)
        self.assertTrue(audit_parsed["ok"])
        self.assertTrue(audit_parsed["truncated"])
        self.assertGreater(audit_parsed["omitted_bytes"], 0)

        # Error envelope respects per-command budget + 1-byte newline headroom (Neon #7)
        err_raw = cli_mod.encode_panel_error(
            {
                "failure": "f" * 500,
                "what": "w" * 500,
                "todo": "t" * 500,
                "details": "d" * 500,
            },
            budget=350,
        )
        self.assertLessEqual(len(err_raw.encode("ascii")) + 1, 350)

    def test_panel_push_error_partial_success_and_structured_errors(self):
        remote = self.base / "origin"
        self.cmd("git", "init", "--bare", "-b", "main", remote)
        self.cmd("git", "--git-dir", self.repo, "remote", "add", "origin", remote)
        self.cli("push", "--yes")
        # Install a failing pre-push hook so commit succeeds and push fails!
        hook = self.repo / "hooks/pre-push"
        hook.parent.mkdir(exist_ok=True)
        hook.write_text("#!/bin/sh\necho 'rejected by hook' >&2\nexit 1\n")
        hook.chmod(0o755)

        self.write(".config/foo", "updated\n")
        # Push failure after commit in --panel mode returns exit 1 with ok:false and data.push_error
        env_resp = self.panel("--yes", "checkpoint-push", "--", "Local saved", ".config/foo", fail=True)
        self.assertEqual(env_resp["v"], 1)
        self.assertFalse(env_resp["ok"])
        self.assertTrue(env_resp["what"])
        self.assertTrue(env_resp["todo"])
        self.assertTrue(env_resp["failure"])
        self.assertIn("data", env_resp)
        self.assertIn("id", env_resp["data"])
        self.assertIn("push_error", env_resp["data"])
        hook.unlink()

        # Ordinary error (e.g. credential rejected) yields structured {what, todo, details, failure}
        self.write(".config/foo", "token = ghp_abcdefghijklmnopqrstuvwxyz0123456789\n")
        err_resp = self.panel("checkpoint", "Blocked", fail=True)
        self.assertFalse(err_resp["ok"])
        self.assertIn("Possible credential", err_resp["what"])
        self.assertIn("allow-secrets", err_resp["todo"])
        self.assertIn("Possible credential", err_resp["failure"])

        # RuntimeError (~nonexistent user) and AttributeError (malformed repository table) yield v1 envelopes!
        local_toml = self.home / ".config/omasync/local.toml"
        local_toml.parent.mkdir(parents=True, exist_ok=True)
        local_toml.write_text('version = 1\n[repository]\npath = "~nonexistent_user_omasync_999"\n')
        rt_err = self.panel("status", fail=True)
        self.assertEqual(rt_err["v"], 1)
        self.assertFalse(rt_err["ok"])
        self.assertTrue(rt_err["failure"])

        local_toml.write_text('version = 1\nrepository = "not-a-table"\n')
        attr_err = self.panel("status", fail=True)
        self.assertEqual(attr_err["v"], 1)
        self.assertFalse(attr_err["ok"])
        self.assertTrue(attr_err["failure"])

        # Non-finite float (nan) in TOML must yield v1 error envelope, never invalid JSON NaN (Astra M2)
        local_toml.write_text("version = 1\n[checkpoints]\nmodel = nan\n")
        nan_err = self.panel("info", fail=True)
        self.assertEqual(nan_err["v"], 1)
        self.assertFalse(nan_err["ok"])
        self.assertTrue(nan_err["failure"])
        local_toml.unlink()

        # Invalid CLI arguments with --panel must still return a v1 JSON error envelope (Astra L1)
        arg_err = self.panel("--max-bytes", "nope", "paste", fail=True)
        self.assertEqual(arg_err["v"], 1)
        self.assertFalse(arg_err["ok"])
        self.assertTrue(arg_err["failure"])

    def test_timer_status_parsing_and_fallbacks(self):
        cli_mod = load_cli_module()
        self.assertAlmostEqual(
            cli_mod.parse_systemd_timespan("1d 54min 11.002966s"), 89651.002966, places=4
        )
        self.assertIsNone(cli_mod.parse_systemd_timespan("infinity"))
        self.assertIsNone(cli_mod.parse_systemd_timespan("0"))
        self.assertIsNone(cli_mod.parse_systemd_timespan(""))

        class FakeRes:
            def __init__(self, rc, out):
                self.returncode = rc
                self.stdout = out.encode()

        with patch.object(cli_mod.shutil, "which", return_value="/usr/bin/systemctl"):
            with patch.object(
                cli_mod,
                "run",
                return_value=FakeRes(0, "ActiveState=active\nNextElapseUSecMonotonic=10min 5s\n"),
            ):
                t = cli_mod.timer_status(monotonic_now=500.0)
                self.assertEqual(t, {"state": "active", "next_in_seconds": 105})

            with patch.object(
                cli_mod,
                "run",
                return_value=FakeRes(0, "ActiveState=inactive\nNextElapseUSecMonotonic=\n"),
            ):
                t2 = cli_mod.timer_status()
                self.assertEqual(t2["state"], "inactive")

            with patch.object(
                cli_mod,
                "run",
                return_value=FakeRes(
                    0,
                    "Id=omasync.timer\nLoadState=loaded\nActiveState=active\n"
                    "NextElapseUSecMonotonic=10min 5s\nResult=success\n\n"
                    "Id=omasync.service\nLoadState=loaded\nActiveState=inactive\nResult=success\n",
                ),
            ):
                t_multi = cli_mod.timer_status(monotonic_now=500.0)
                self.assertEqual(t_multi, {"state": "active", "next_in_seconds": 105})

            with patch.object(
                cli_mod,
                "run",
                return_value=FakeRes(
                    0,
                    "Id=omasync.timer\nLoadState=not-found\nActiveState=inactive\nResult=success\n",
                ),
            ):
                t_missing = cli_mod.timer_status()
                self.assertEqual(t_missing["state"], "inactive")
                self.assertEqual(t_missing["active_state"], "not-found")

            with patch.object(
                cli_mod,
                "run",
                return_value=FakeRes(
                    0,
                    "Id=omasync.timer\nLoadState=loaded\nActiveState=active\n"
                    "NextElapseUSecMonotonic=10min 5s\nResult=success\n\n"
                    "Id=omasync.service\nLoadState=loaded\nActiveState=failed\nResult=exit-code\nExecMainStatus=1\n",
                ),
            ):
                t_svc_fail = cli_mod.timer_status()
                self.assertEqual(t_svc_fail["state"], "error")
                self.assertEqual(t_svc_fail["reason"], "service_failed")
                self.assertEqual(t_svc_fail["result"], "exit 1")

            with patch.object(
                cli_mod,
                "run",
                return_value=FakeRes(
                    0,
                    "Id=omasync.timer\nLoadState=loaded\nActiveState=active\n"
                    "NextElapseUSecMonotonic=10min 5s\nResult=success\n\n"
                    "Id=omasync.service\nLoadState=loaded\nActiveState=failed\nResult=timeout\nExecMainStatus=0\n",
                ),
            ):
                t_svc_timeout = cli_mod.timer_status()
                self.assertEqual(t_svc_timeout["state"], "error")
                self.assertEqual(t_svc_timeout["result"], "timeout")

            with patch.object(cli_mod, "run", side_effect=OSError("no dbus")):
                t3 = cli_mod.timer_status()
                self.assertEqual(t3, {"state": "unavailable"})

        with patch.object(cli_mod.shutil, "which", return_value=None):
            self.assertEqual(cli_mod.timer_status(), {"state": "unavailable"})

        # info never calls timer_status(); status checks timer only when checks or reminders are enabled.
        self.write(
            ".config/omasync/config.toml",
            'version = 1\n[sync]\ncheck_interval = "off"\n[notifications]\ndefault_changes = false\n',
        )
        self.write(".config/omasync/local.toml", "version = 1\n")
        timer_gate_out = self.py(
            textwrap.dedent(
                f"""
                import contextlib, io, json, sys
                from pathlib import Path
                from importlib.machinery import SourceFileLoader
                from importlib.util import module_from_spec, spec_from_loader

                cli_path = Path({str(CLI)!r})
                loader = SourceFileLoader("omasync_cli_timer_gate", str(cli_path))
                spec = spec_from_loader("omasync_cli_timer_gate", loader)
                cli_mod = module_from_spec(spec)
                loader.exec_module(cli_mod)

                calls = []
                def spy_timer():
                    calls.append("called")
                    return {{"state": "inactive", "active_state": "inactive"}}
                cli_mod.timer_status = spy_timer

                sys.argv = [str(cli_path), "--panel", "info"]
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    assert cli_mod.cli() == 0
                info_env = json.loads(buf.getvalue())
                assert "timer" not in info_env["data"], info_env
                assert calls == [], calls

                sys.argv = [str(cli_path), "--panel", "status"]
                buf2 = io.StringIO()
                with contextlib.redirect_stdout(buf2):
                    assert cli_mod.cli() == 0
                st_off = json.loads(buf2.getvalue())
                assert "timer" not in st_off["data"], st_off
                assert calls == [], calls

                (Path(cli_mod.cfg.SHARED)).write_text('version = 1\\n[sync]\\ncheck_interval = "30m"\\n')
                sys.argv = [str(cli_path), "--panel", "status"]
                buf3 = io.StringIO()
                with contextlib.redirect_stdout(buf3):
                    assert cli_mod.cli() == 0
                st_on = json.loads(buf3.getvalue())
                assert st_on["data"]["timer"] == {{"state": "inactive", "active_state": "inactive"}}, st_on
                assert calls == ["called"], calls

                # Reminders about changed default apps need the timer too, and are on by default.
                (Path(cli_mod.cfg.SHARED)).write_text('version = 1\\n[sync]\\ncheck_interval = "off"\\n')
                buf4 = io.StringIO()
                with contextlib.redirect_stdout(buf4):
                    assert cli_mod.cli() == 0
                assert "timer" in json.loads(buf4.getvalue())["data"]
                print("TIMER_GATE_OK")
                """
            )
        )
        self.assertIn("TIMER_GATE_OK", timer_gate_out)

        # timer enable runs inside non_cancellable("timer") boundary and surfaces errors cleanly.
        enable_out = self.py(
            textwrap.dedent(
                f"""
                import common, contextlib, io, json, sys
                from pathlib import Path
                from importlib.machinery import SourceFileLoader
                from importlib.util import module_from_spec, spec_from_loader

                cli_path = Path({str(CLI)!r})
                loader = SourceFileLoader("omasync_cli_timer_enable", str(cli_path))
                spec = spec_from_loader("omasync_cli_timer_enable", loader)
                cli_mod = module_from_spec(spec)
                loader.exec_module(cli_mod)

                class Res:
                    def __init__(self, rc, out="", err=""):
                        self.returncode = rc
                        self.stdout = out.encode()
                        self.stderr = err.encode()

                depths = []
                def fake_run(*a, **kw):
                    if a[:3] == ("systemctl", "--user", "enable"):
                        depths.append(common.non_cancellable_depth())
                        return Res(0)
                    return Res(0, "Id=omasync.timer\\nLoadState=loaded\\nActiveState=active\\nNextElapseUSecMonotonic=120s\\nResult=success\\n")

                cli_mod.shutil.which = lambda _name: "/usr/bin/systemctl"
                cli_mod.run = fake_run
                sys.argv = [str(cli_path), "--panel", "timer", "enable"]
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    assert cli_mod.cli() == 0
                env = json.loads(buf.getvalue())
                assert env["ok"] is True and env["data"]["state"] == "active", env
                assert depths == [1], depths
                print("TIMER_ENABLE_OK")
                """
            )
        )
        self.assertIn("TIMER_ENABLE_OK", enable_out)

        # tick exits cleanly (0) if another operation holds the state lock, while normal mutations reject BusyError.
        lock_out = self.py(
            textwrap.dedent(
                f"""
                import common, contextlib, io, json, sys
                from pathlib import Path
                from importlib.machinery import SourceFileLoader
                from importlib.util import module_from_spec, spec_from_loader

                cli_path = Path({str(CLI)!r})
                loader = SourceFileLoader("omasync_cli_tick_lock", str(cli_path))
                spec = spec_from_loader("omasync_cli_tick_lock", loader)
                cli_mod = module_from_spec(spec)
                loader.exec_module(cli_mod)

                with common.lock():
                    sys.argv = [str(cli_path), "tick"]
                    assert cli_mod.cli() == 0

                    sys.argv = [str(cli_path), "--json", "checkpoint", "Blocked by lock"]
                    buf = io.StringIO()
                    with contextlib.redirect_stdout(buf):
                        assert cli_mod.cli() == 1
                    assert "Another Omasync operation" in json.loads(buf.getvalue())["failure"]
                print("TICK_LOCK_OK")
                """
            )
        )
        self.assertIn("TICK_LOCK_OK", lock_out)

    def test_sigterm_cancellation_before_vs_inside_non_cancellable_boundary(self):
        # 1. Pre-boundary SIGTERM during slow fetch aborts cleanly without mutating.
        fake_bin = self.base / "fake_git_bin"
        fake_bin.mkdir()
        real_git = subprocess.check_output(["which", "git"], text=True).strip()
        fetch_marker = self.base / "fetch_started"
        fake_git = fake_bin / "git"
        fake_git.write_text(
            f"#!/bin/sh\n"
            f'case "$*" in *fetch*) touch {str(fetch_marker)!r}; sleep 5; exit 1;; esac\n'
            f'exec {real_git!r} "$@"\n'
        )
        fake_git.chmod(0o755)
        pre_remote = self.base / "pre_origin"
        self.cmd("git", "init", "--bare", "-b", "main", pre_remote)
        self.cmd("git", "--git-dir", self.repo, "remote", "add", "origin", pre_remote)
        pre_proc = subprocess.Popen(
            [str(CLI), "--panel", "fetch"],
            cwd=self.base,
            env={**self.env, "PATH": f"{fake_bin}:{self.env.get('PATH', '')}"},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        deadline = time.monotonic() + 10
        while not fetch_marker.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertTrue(fetch_marker.exists(), "fake git fetch did not start")
        pre_proc.send_signal(signal.SIGTERM)
        pre_out, pre_err = pre_proc.communicate(timeout=10)
        self.assertEqual(pre_proc.returncode, 1, pre_out + pre_err)
        pre_parsed = json.loads(pre_out)
        self.assertFalse(pre_parsed["ok"])
        self.assertTrue(pre_parsed.get("cancelled"), pre_parsed)
        self.cmd("git", "--git-dir", self.repo, "remote", "remove", "origin")

        # 2. SIGTERM inside non_cancellable commit boundary completes commit cleanly.
        hooks_dir = self.repo / "hooks"
        hooks_dir.mkdir(exist_ok=True)
        marker = self.base / "hook_entered"
        allow_finish = self.base / "hook_release"
        hook = hooks_dir / "pre-commit"
        hook.write_text(
            f"#!/bin/sh\ntouch {str(marker)!r}\n"
            f"i=0\nwhile [ ! -f {str(allow_finish)!r} ] && [ $i -lt 100 ]; do sleep 0.05; i=$((i+1)); done\n"
        )
        hook.chmod(0o755)

        self.write(".config/foo", "boundary-test\n")
        before_head = self.cmd("git", "--git-dir", self.repo, "rev-parse", "HEAD").strip()

        proc = subprocess.Popen(
            [str(CLI), "--panel", "checkpoint", "Should complete inside boundary"],
            cwd=self.base,
            env=self.env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        deadline = time.monotonic() + 10
        while not marker.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertTrue(marker.exists(), "pre-commit hook did not start")
        # Boundary event must already have been emitted before pre-commit hook!
        proc.send_signal(signal.SIGTERM)
        time.sleep(0.15)
        allow_finish.write_text("go\n")
        out, err = proc.communicate(timeout=10)
        self.assertEqual(proc.returncode, 0, out + err)
        self.assertIn('@omasync {"event":"boundary","cancellable":false,"stage":"commit"}', err)
        parsed = json.loads(out)
        self.assertTrue(parsed["ok"])
        after_head = self.cmd("git", "--git-dir", self.repo, "rev-parse", "HEAD").strip()
        self.assertNotEqual(after_head, before_head)

        # 2. SIGTERM during checkpoint-push commit completes commit and skips push cleanly!
        remote = self.base / "origin"
        self.cmd("git", "init", "--bare", "-b", "main", remote)
        self.cmd("git", "--git-dir", self.repo, "remote", "add", "origin", remote)
        self.cli("push", "--yes")

        marker.unlink()
        allow_finish.unlink()
        self.write(".config/foo", "cp-push-boundary\n")
        proc2 = subprocess.Popen(
            [
                str(CLI),
                "--panel",
                "--yes",
                "checkpoint-push",
                "--",
                "Commit ok push skipped",
                ".config/foo",
            ],
            cwd=self.base,
            env=self.env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        deadline = time.monotonic() + 10
        while not marker.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertTrue(marker.exists())
        proc2.send_signal(signal.SIGTERM)
        time.sleep(0.15)
        allow_finish.write_text("go\n")
        out2, err2 = proc2.communicate(timeout=10)
        self.assertEqual(proc2.returncode, 1, out2 + err2)
        parsed2 = json.loads(out2)
        self.assertFalse(parsed2["ok"])
        self.assertEqual(parsed2["data"]["push_error"], "Canceled before push.")
        local_head = self.cmd("git", "--git-dir", self.repo, "rev-parse", "HEAD").strip()
        self.assertEqual(parsed2["data"]["id"], local_head)
        remote_head = self.cmd("git", "--git-dir", remote, "rev-parse", "HEAD").strip()
        self.assertNotEqual(remote_head, local_head)

        # 3. ignore_files atomic write executes inside non_cancellable boundary (H1)
        self.write(".config/ign_target", "x\n")
        self.py("""
import common, repository
depths = []
orig_atomic = repository.atomic
def spy_atomic(*args, **kwargs):
    depths.append(common.non_cancellable_depth())
    return orig_atomic(*args, **kwargs)
repository.atomic = spy_atomic
repository.Repo().file_action("ignore", [".config/ign_target"])
assert depths and all(d >= 1 for d in depths), depths
""")
        (self.home / ".gitignore").unlink()
        (self.home / ".config/ign_target").unlink()

        # 4. Post-mutation status failure preserves checkpoint-push partial success (Astra #2)
        self.write(".config/foo", "post-status-fail\n")
        self.py(
            f"""
import io, contextlib, importlib.machinery, importlib.util, json
from unittest.mock import patch
loader = importlib.machinery.SourceFileLoader("cli_mod", {str(CLI)!r})
spec = importlib.util.spec_from_loader("cli_mod", loader)
mod = importlib.util.module_from_spec(spec)
loader.exec_module(mod)
buf = io.StringIO()
with patch.object(mod, "main", return_value={{"id": "a" * 40, "push_error": "remote fail"}}), \\
     patch.object(mod, "Repo", side_effect=TypeError("expected str, bytes or os.PathLike object, not int")), \\
     patch.object(mod.sys, "argv", ["omasync", "--panel", "--yes", "checkpoint-push", "--", "m", ".config/foo"]), \\
     contextlib.redirect_stdout(buf):
    rc = mod.cli()
assert rc == 1
env = json.loads(buf.getvalue())
assert env["ok"] is False
assert env["data"]["id"] == "a" * 40
assert env["data"]["push_error"] == "remote fail"
assert "TypeError" not in env["data"]["status_error"] or env["data"]["status_error"]
buf2 = io.StringIO()
with patch.object(mod, "main", return_value={{"id": "b" * 40, "push_error": "remote fail"}}), \\
     patch.object(mod, "Repo", side_effect=RuntimeError("Can't determine home directory")), \\
     patch.object(mod.sys, "argv", ["omasync", "--panel", "--yes", "checkpoint-push", "--", "m", ".config/foo"]), \\
     contextlib.redirect_stdout(buf2):
    rc2 = mod.cli()
assert rc2 == 1
env2 = json.loads(buf2.getvalue())
assert env2["data"]["id"] == "b" * 40
assert "Can't determine home directory" in env2["data"]["status_error"]
# Without push_error, post-mutation status failure preserves normal nonzero CLI failure (--json compat)
buf3 = io.StringIO()
with patch.object(mod, "main", return_value={{"id": "c" * 40}}), \\
     patch.object(mod, "Repo", side_effect=OSError("disk full")), \\
     patch.object(mod.sys, "argv", ["omasync", "--json", "checkpoint", "msg"]), \\
     contextlib.redirect_stdout(buf3):
    rc3 = mod.cli()
assert rc3 == 1
assert "disk full" in json.loads(buf3.getvalue())["failure"]
"""
        )

        # 4b. SIGTERM arriving during _push_oid pre-push visibility check after commit aborts push (Astra R2 High #2)
        self.py(
            """
import common, os, repository, signal
from unittest.mock import patch
repo = repository.Repo()
head = repo.head_oid()
push_ctx = repo._prepare_push_context("main", head)
def send_sig(*a, **kw):
    os.kill(os.getpid(), signal.SIGTERM)
    return {"state": push_ctx["visibility"]["state"], "requires_ack": False, "detail": ""}
common.install_sigterm_handler()
try:
    with common.non_cancellable("commit"):
        pass
    with patch.object(repo, "_enforce_visibility", side_effect=send_sig):
        try:
            repo._push_oid(head, "main", push_ctx, revalidate_visibility=True)
        except common.OperationCanceled as exc:
            assert "Canceled before push" in str(exc)
        else:
            raise AssertionError("expected OperationCanceled before push")
    common._CANCEL_REQUESTED = False
    def send_sig_on_emit(*a, **kw):
        os.kill(os.getpid(), signal.SIGTERM)
    with patch.object(repository, "emit_panel_event", side_effect=send_sig_on_emit):
        try:
            repo._push_oid(head, "main", push_ctx, revalidate_visibility=False)
        except common.OperationCanceled as exc:
            assert "Canceled before push" in str(exc)
        else:
            raise AssertionError("expected OperationCanceled after emit_panel_event")
finally:
    common.reset_sigterm_handler()
"""
        )

        # 5. apps remember executes inside non_cancellable boundary (Astra #6 / Neon #3)
        self.write(".config/omasync/config.toml", "version = 1\n")
        self.fake_pacman(installed={"firefox": "firefox"})
        self.py(
            f"""
import common, importlib.machinery, importlib.util
from unittest.mock import patch
loader = importlib.machinery.SourceFileLoader("cli_mod", {str(CLI)!r})
spec = importlib.util.spec_from_loader("cli_mod", loader)
mod = importlib.util.module_from_spec(spec)
loader.exec_module(mod)
depths = []
orig_rem = mod.cfg.remember
def spy_rem(*a, **kw):
    depths.append(common.non_cancellable_depth())
    return orig_rem(*a, **kw)
with patch.object(mod.cfg, "remember", side_effect=spy_rem), \\
     patch.object(mod.sys, "argv", ["omasync", "--panel", "apps", "remember", "firefox", "install", "shared"]):
    assert mod.cli() == 0
assert depths == [1], depths
"""
        )

        # 6. Once any non_cancellable boundary is entered, late post-commit SIGTERM does not abort (Neon #3)
        self.py("""
import common, os, signal
common.install_sigterm_handler()
try:
    with common.non_cancellable("commit"):
        pass
    os.kill(os.getpid(), signal.SIGTERM)
    assert common.cancel_requested() is True
finally:
    common.reset_sigterm_handler()
""")

        # 7. audit save writes baseline inside non_cancellable("audit") boundary (Astra R5 #2)
        audit_out = self.py(
            textwrap.dedent(
                f"""
                import common, contextlib, io, json, os, signal, sys
                from pathlib import Path
                from importlib.machinery import SourceFileLoader
                from importlib.util import module_from_spec, spec_from_loader

                cli_path = Path({str(CLI)!r})
                loader = SourceFileLoader("omasync_cli_audit", str(cli_path))
                spec = spec_from_loader("omasync_cli_audit", loader)
                cli_mod = module_from_spec(spec)
                loader.exec_module(cli_mod)

                cli_mod.cfg.baseline = lambda: {{"version": "1", "packages": [], "launchers": [], "catalog": [], "bindings": {{}}, "shell": {{}}}}
                orig_dump = cli_mod.cfg.dump
                depths = []
                def killing_dump(path, data):
                    depths.append(common.non_cancellable_depth())
                    os.kill(os.getpid(), signal.SIGTERM)
                    return orig_dump(path, data)
                cli_mod.cfg.dump = killing_dump
                sys.argv = [str(cli_path), "--panel", "--yes", "audit", "save"]
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    code = cli_mod.cli()
                assert code == 0, code
                assert depths == [1], depths
                env = json.loads(buf.getvalue())
                assert env["v"] == 1 and env["ok"] is True, env
                assert (Path(cli_mod.cfg.CONFIG) / "omarchy-baseline.json").is_file()
                print("AUDIT_BOUNDARY_OK")
                """
            )
        )
        self.assertIn("AUDIT_BOUNDARY_OK", audit_out)

    @unittest.skipUnless(QMLTESTRUNNER.is_file(), "qmltestrunner is needed for QML tests")
    def test_watch_only_fileview_and_multimonitor_coalescing(self):
        qml_dir = self.base / "qml_om_test"
        qml_dir.mkdir()
        _write_qml_stubs(qml_dir)

        (qml_dir / "tst_omasync_watch.qml").write_text(
            "import QtQuick\n"
            "import QtTest\n"
            "import Quickshell.Io\n"
            "Item {\n"
            "  width: 200; height: 100\n"
            "  property var widgets: []\n"
            "  property var fakeBar: ({\n"
            "    moduleWidgets: function(id) { return widgets }\n"
            "  })\n"
            "  Omasync { id: w1; bar: fakeBar }\n"
            "  Omasync { id: w2; bar: fakeBar }\n"
            "  Component.onCompleted: widgets = [w1, w2]\n"
            "  TestCase {\n"
            "    name: 'WatchOnlyFileViewTests'\n"
            "    when: windowShown\n"
            "    function test_preload_false_and_coalesced_multimonitor_sync() {\n"
            "      // FileView must be watch-only (preload: false, never calling reload() or text())\n"
            "      compare(MockBus.fileViews.length, 2)\n"
            "      compare(MockBus.fileViews[0].preload, false)\n"
            "      compare(MockBus.fileViews[0].watchChanges, true)\n"
            "      compare(MockBus.fileReadCalls, 0)\n"
            "      // Finish initial status processes from Component.onCompleted\n"
            "      const pInit1 = MockBus.procs[0]\n"
            "      const pInit2 = MockBus.procs[1]\n"
            "      pInit1.emitStdout(JSON.stringify({ v: 1, ok: true, data: { ready: true, configured: true, files: [] }, truncated: false }))\n"
            "      pInit1.finish(0)\n"
            "      pInit2.emitStdout(JSON.stringify({ v: 1, ok: true, data: { ready: true, configured: true, files: [] }, truncated: false }))\n"
            "      pInit2.finish(0)\n"
            "      MockBus.reset()\n"
            "      // Simulate atomic status.json replacement notifying BOTH monitors' FileViews\n"
            "      MockBus.fileViews.push(w1)\n"
            "      // Find the FileViews directly via children isn't needed; re-trigger via saved list:\n"
            "    }\n"
            "  }\n"
            "}\n"
        )
        # Re-write cleanly saving fileViews before reset
        (qml_dir / "tst_omasync_watch.qml").write_text(
            "import QtQuick\n"
            "import QtTest\n"
            "import Quickshell.Io\n"
            "Item {\n"
            "  width: 200; height: 100\n"
            "  property var widgets: []\n"
            "  property var fakeBar: ({\n"
            "    moduleWidgets: function(id) { return widgets }\n"
            "  })\n"
            "  Omasync { id: w1; bar: fakeBar }\n"
            "  Omasync { id: w2; bar: fakeBar }\n"
            "  Component.onCompleted: widgets = [w1, w2]\n"
            "  TestCase {\n"
            "    name: 'WatchOnlyFileViewTests'\n"
            "    when: windowShown\n"
            "    function test_preload_false_and_coalesced_multimonitor_sync() {\n"
            "      const views = MockBus.fileViews.slice()\n"
            "      compare(views.length, 2)\n"
            "      compare(views[0].preload, false)\n"
            "      compare(views[1].preload, false)\n"
            "      compare(views[0].watchChanges, true)\n"
            "      compare(MockBus.fileReadCalls, 0)\n"
            "      // Startup across 2 monitors elects a single leader -> only 1 status process!\n"
            "      tryVerify(function() { return MockBus.procs.length === 1 }, 500)\n"
            "      wait(30)\n"
            "      compare(MockBus.procs.length, 1)\n"
            "      MockBus.procs[0].emitStdout(JSON.stringify({ v: 1, ok: true, data: { ready: true, configured: true, files: [] }, truncated: false }))\n"
            "      MockBus.procs[0].finish(0)\n"
            "      MockBus.procs = []\n"
            "      // Trigger fileChanged on BOTH monitors simultaneously -> only ONE coalesced status proc spawns!\n"
            "      views[0].fileChanged()\n"
            "      views[1].fileChanged()\n"
            "      views[0].fileChanged()\n"
            "      tryVerify(function() { return MockBus.procs.length === 1 }, 500)\n"
            "      wait(80)\n"
            "      compare(MockBus.procs.length, 1)\n"
            "      compare(MockBus.fileReadCalls, 0)\n"
            "      verify(MockBus.procs[0].command.indexOf('--panel') >= 0)\n"
            "      MockBus.procs[0].emitStdout(JSON.stringify({ v: 1, ok: true, data: { ready: true, configured: true, ahead: 2, files: [{ name: '.config/a', code: ' M' }] }, truncated: false }))\n"
            "      MockBus.procs[0].finish(0)\n"
            "      // Both monitors received the updated summary!\n"
            "      compare(w1.summary.ahead, 2)\n"
            "      compare(w2.summary.ahead, 2)\n"
            "      compare(w2.summary.files.length, 1)\n"
            "      MockBus.procs = []\n"
            "      MockBus.signalCalls = 0\n"
            "      // Opening monitor 2 while monitor 1 has an outstanding refresh prevents older result from overwriting newer summary\n"
            "      w1.refresh()\n"
            "      tryVerify(function() { return MockBus.procs.length === 1 }, 500)\n"
            "      const p1 = MockBus.procs[0]\n"
            "      w2.opened = true\n"
            "      if (MockBus.procs.length < 2) w2.refresh()\n"
            "      tryVerify(function() { return MockBus.procs.length === 2 }, 500)\n"
            "      const p2 = MockBus.procs[1]\n"
            "      verify(MockBus.signalCalls >= 1)\n"
            "      p2.emitStdout(JSON.stringify({ v: 1, ok: true, data: { ready: true, configured: true, ahead: 3, files: [] }, truncated: false }))\n"
            "      p2.finish(0)\n"
            "      compare(w1.summary.ahead, 3)\n"
            "      compare(w2.summary.ahead, 3)\n"
            "      p1.emitStdout(JSON.stringify({ v: 1, ok: true, data: { ready: true, configured: true, ahead: 99, files: [{ name: '.config/stale', code: ' M' }] }, truncated: false }))\n"
            "      p1.finish(0)\n"
            "      w1.broadcastSummary({ ready: true, configured: true, ahead: 88, files: [] }, 1)\n"
            "      compare(w1.summary.ahead, 3)\n"
            "      compare(w2.summary.ahead, 3)\n"
            "      w2.opened = false\n"
            "    }\n"
            "  }\n"
            "}\n"
        )
        p = subprocess.run(
            [
                str(QMLTESTRUNNER),
                "-input",
                str(qml_dir / "tst_omasync_watch.qml"),
                "-import",
                str(qml_dir),
            ],
            cwd=qml_dir,
            env=headless_qt_env(self.home),
            stdin=subprocess.DEVNULL,
            text=True,
            capture_output=True,
            timeout=20,
            check=False,
        )
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("0 failed, 0 skipped", p.stdout + p.stderr)

    @unittest.skipUnless(QMLTESTRUNNER.is_file(), "qmltestrunner is needed for QML tests")
    def test_bounded_process_and_checkpoint_view_lifecycle(self):
        qml_dir = self.base / "qml_bp_test"
        qml_dir.mkdir()
        _write_qml_stubs(qml_dir)

        (qml_dir / "tst_bounded.qml").write_text(
            "import QtQuick\n"
            "import QtTest\n"
            "import Quickshell.Io\n"
            "import 'components'\n"
            "import 'views'\n"
            "Item {\n"
            "  width: 526; height: 484\n"
            "  property var okResults: []\n"
            "  property var failResults: []\n"
            "  BoundedProcess {\n"
            "    id: bp\n"
            "    maxStdoutBytes: 64\n"
            "    startupTimeoutMs: 120\n"
            "    cancelTimeoutMs: 120\n"
            "    onSucceeded: (data, meta) => okResults = okResults.concat([{ data, meta }])\n"
            "    onFailed: err => failResults = failResults.concat([err])\n"
            "  }\n"
            "  property var fakeHost: ({\n"
            "    executable: '/fake/omasync',\n"
            "    summary: ({ ready: true, configured: true, files: [] }),\n"
            "    fetching: false,\n"
            "    refresh: function() {},\n"
            "    close: function() {}\n"
            "  })\n"
            "  property var fakeStrings: ({\n"
            "    t: function(k) { return 'TR:' + k },\n"
            "    tn: function(k, n) { return 'TR:' + k + ':' + n + ':%1' }\n"
            "  })\n"
            "  QtObject {\n"
            "    id: fakePanel\n"
            "    property var host: fakeHost\n"
            "    property var strings: fakeStrings\n"
            "    property bool busy: false\n"
            "    property bool composing: true\n"
            "    property bool helpOpen: false\n"
            "    property int actionFocus: -1\n"
            "    property color accent: '#4488ff'\n"
            "    property color selectedFill: '#33445566'\n"
            "    property color ink: '#ffffff'\n"
            "    function t(k) { return 'TR:' + k }\n"
            "    function count(k, n) { return 'COUNT:' + k + ':' + n }\n"
            "    function displayName(r) { return r ? String(r.name || '') : '' }\n"
            "    function forceActiveFocus() {}\n"
            "    function action(a) {}\n"
            "  }\n"
            "  CheckpointView {\n"
            "    id: review\n"
            "    panel: fakePanel\n"
            "    width: 400; height: 300\n"
            "    visible: true\n"
            "  }\n"
            "  TestCase {\n"
            "    name: 'BoundedProcessTests'\n"
            "    when: windowShown\n"
            "    function test_failed_to_start_via_running_changed_and_watchdog() {\n"
            "      MockBus.reset(); okResults = []; failResults = []\n"
            "      MockBus.autoAssignPid = false\n"
            "      bp.start(['/no/such/bin'])\n"
            "      const p1 = MockBus.procs[0]\n"
            "      p1.running = false\n"
            "      tryVerify(function() { return failResults.length === 1 }, 500)\n"
            "      compare(failResults[0].outcome, 'startup_failed')\n"
            "      compare(MockBus.signalCalls, 0)\n"
            "      // Watchdog triggers startup_failed if process stays stuck with processId === 0\n"
            "      MockBus.reset(); failResults = []\n"
            "      MockBus.autoAssignPid = false\n"
            "      bp.start(['/no/such/bin'])\n"
            "      tryVerify(function() { return failResults.length === 1 }, 500)\n"
            "      compare(failResults[0].outcome, 'startup_failed')\n"
            "      // Clean up running mock proc\n"
            "      MockBus.procs[0].exited(1, 0)\n"
            "    }\n"
            "    function test_overflow_non_ascii_and_unknown_outcome() {\n"
            "      MockBus.reset(); okResults = []; failResults = []\n"
            "      bp.start(['omasync', '--panel', 'diff'])\n"
            "      const p1 = MockBus.procs[0]\n"
            "      p1.emitStdout('x'.repeat(65))\n"
            "      tryVerify(function() { return failResults.length === 1 }, 300)\n"
            "      compare(failResults[0].outcome, 'output_overflow')\n"
            "      p1.finish(0)\n"
            "      compare(failResults.length, 1)\n"
            "      // Non-ASCII rejection\n"
            "      MockBus.reset(); failResults = []\n"
            "      bp.start(['omasync', '--panel', 'status'])\n"
            "      const p2 = MockBus.procs[0]\n"
            '      p2.emitStdout(\'{"v":1,"ok":true,"data":"café"}\')\n'
            "      compare(failResults[0].outcome, 'unknown_outcome')\n"
            "      p2.finish(0)\n"
            "      compare(failResults.length, 1)\n"
            "      // Malformed JSON -> unknown_outcome\n"
            "      MockBus.reset(); failResults = []\n"
            "      bp.start(['omasync', '--panel', 'status'])\n"
            "      MockBus.procs[0].emitStdout('{broken')\n"
            "      MockBus.procs[0].finish(0)\n"
            "      compare(failResults[0].outcome, 'unknown_outcome')\n"
            "      // Wrong expectedType -> unknown_outcome\n"
            "      MockBus.reset(); failResults = []\n"
            "      bp.start(['omasync', '--panel', 'history'], { expectedType: 'array' })\n"
            '      MockBus.procs[0].emitStdout(\'{"v":1,"ok":true,"data":{"not":"array"}}\')\n'
            "      MockBus.procs[0].finish(0)\n"
            "      compare(failResults[0].outcome, 'unknown_outcome')\n"
            "    }\n"
            "    function test_boundary_prevents_late_cancellation_and_preserves_push_error() {\n"
            "      MockBus.reset(); okResults = []; failResults = []\n"
            "      bp.start(['omasync', '--panel', 'checkpoint'])\n"
            "      const p1 = MockBus.procs[0]\n"
            "      compare(bp.cancellable, true)\n"
            '      p1.emitStderr(\'@omasync {"event":"boundary","cancellable":false}\\n\')\n'
            "      compare(bp.cancellable, false)\n"
            "      compare(bp.cancel(), false)\n"
            "      compare(MockBus.signalCalls, 0)\n"
            '      p1.emitStdout(\'{"v":1,"ok":true,"data":{"id":"abc123"},"truncated":false}\')\n'
            "      p1.finish(0)\n"
            "      compare(okResults.length, 1)\n"
            "      compare(okResults[0].data.id, 'abc123')\n"
            "      compare(failResults.length, 0)\n"
            "      // Cancel before boundary with pid > 0 sends SIGTERM (15)\n"
            "      MockBus.reset(); okResults = []; failResults = []\n"
            "      bp.start(['omasync', '--panel', 'fetch'])\n"
            "      const p2 = MockBus.procs[0]\n"
            "      verify(p2.processId > 0)\n"
            "      compare(bp.cancel(), true)\n"
            "      compare(MockBus.signalsSent.length, 1)\n"
            "      compare(MockBus.signalsSent[0].sig, 15)\n"
            "      p2.finish(1)\n"
            "      compare(failResults.length, 1)\n"
            "      compare(failResults[0].outcome, 'cancelled')\n"
            "      // Partial-success push_error on nonzero exit delivers real error + data\n"
            "      MockBus.reset(); okResults = []; failResults = []\n"
            "      bp.start(['omasync', '--panel', 'checkpoint-push'], { maxStdoutBytes: 4096 })\n"
            "      const p3 = MockBus.procs[0]\n"
            '      p3.emitStdout(\'{"v":1,"ok":false,"what":"Saved","todo":"Retry","details":"net","failure":"Saved net","data":{"id":"deadbeef","push_error":"net"}}\')\n'
            "      p3.finish(1)\n"
            "      compare(failResults.length, 1)\n"
            "      compare(failResults[0].outcome, 'error')\n"
            "      compare(failResults[0].data.id, 'deadbeef')\n"
            "      compare(failResults[0].data.push_error, 'net')\n"
            "      // Progress event updates progressStage and arbitrary UTF-8 stderr is ignored\n"
            "      MockBus.reset(); okResults = []; failResults = []\n"
            "      bp.start(['omasync', '--panel', 'fetch'])\n"
            "      const p4 = MockBus.procs[0]\n"
            "      p4.emitStderr('arbitrary noisy utf8 stderr café\\n')\n"
            '      p4.emitStderr(\'@omasync {"event":"progress","stage":"fetch"}\\n\')\n'
            "      compare(bp.progressStage, 'fetch')\n"
            '      p4.emitStdout(\'{"v":1,"ok":true,"data":{"files":[]},"truncated":false}\')\n'
            "      p4.finish(0)\n"
            "      compare(okResults.length, 1)\n"
            "      compare(failResults.length, 0)\n"
            "      // Superseding start() settles the previous request once as cancelled and keeps new alive (M1)\n"
            "      MockBus.reset(); okResults = []; failResults = []\n"
            "      const oldReq = bp.start(['omasync', '--panel', 'list'])\n"
            "      const pOld = MockBus.procs[0]\n"
            "      const newReq = bp.start(['omasync', '--panel', 'list'])\n"
            "      const pNew = MockBus.procs[1]\n"
            "      compare(failResults.length, 1)\n"
            "      compare(failResults[0].outcome, 'cancelled')\n"
            "      compare(failResults[0].reqId, oldReq)\n"
            "      wait(160)\n"
            "      compare(bp.running, true)\n"
            "      compare(failResults.length, 1)\n"
            '      pNew.emitStdout(\'{"v":1,"ok":true,"data":[],"truncated":false}\')\n'
            "      pNew.finish(0)\n"
            "      pOld.finish(1)\n"
            "      compare(okResults.length, 1)\n"
            "      compare(okResults[0].meta.reqId, newReq)\n"
            "      compare(failResults.length, 1)\n"
            "      // Cancel timer SIGKILL path when cancellable process ignores SIGTERM\n"
            "      MockBus.reset(); okResults = []; failResults = []\n"
            "      bp.start(['omasync', '--panel', 'fetch'])\n"
            "      const pKill = MockBus.procs[0]\n"
            "      compare(bp.cancel(), true)\n"
            "      tryVerify(function() { return failResults.length === 1 }, 500)\n"
            "      compare(failResults[0].outcome, 'cancelled')\n"
            "      compare(MockBus.signalsSent.length, 2)\n"
            "      compare(MockBus.signalsSent[1].sig, 9)\n"
            "      pKill.finish(1)\n"
            "      // Stderr >8 KiB burst before boundary event + overflow inside boundary waits for exit (L4/L6)\n"
            "      MockBus.reset(); okResults = []; failResults = []\n"
            "      bp.start(['omasync', '--panel', 'checkpoint'])\n"
            "      const pBurst = MockBus.procs[0]\n"
            "      pBurst.emitStderr('z'.repeat(9000) + '\\n')\n"
            '      pBurst.emitStderr(\'@omasync {"event":"boundary","cancellable":false}\\n\')\n'
            "      compare(bp.cancellable, false)\n"
            "      pBurst.emitStdout('x'.repeat(65))\n"
            "      compare(bp.running, true)\n"
            "      compare(failResults.length, 0)\n"
            "      pBurst.finish(0)\n"
            "      compare(bp.running, false)\n"
            "      compare(failResults.length, 1)\n"
            "      compare(failResults[0].outcome, 'output_overflow')\n"
            "      // Oversized stderr line >8 KiB clears until newline (Neon #5): mid-line @omasync ignored\n"
            "      MockBus.reset(); okResults = []; failResults = []\n"
            "      bp.start(['omasync', '--panel', 'checkpoint'])\n"
            "      const pMid = MockBus.procs[0]\n"
            "      pMid.emitStderr('z'.repeat(9000))\n"
            '      pMid.emitStderr(\'@omasync {"event":"boundary","cancellable":false}\\n\')\n'
            "      compare(bp.cancellable, true)\n"
            '      pMid.emitStdout(\'{"v":1,"ok":true,"data":{},"truncated":false}\')\n'
            "      pMid.finish(0)\n"
            "      // env.ok === true after cancelRequested (without boundary) settles as cancelled (Neon #2)\n"
            "      MockBus.reset(); okResults = []; failResults = []\n"
            "      bp.start(['omasync', '--panel', 'list'])\n"
            "      const pRace = MockBus.procs[0]\n"
            "      compare(bp.cancel(), true)\n"
            '      pRace.emitStdout(\'{"v":1,"ok":true,"data":[],"truncated":false}\')\n'
            "      pRace.finish(0)\n"
            "      compare(okResults.length, 0)\n"
            "      compare(failResults.length, 1)\n"
            "      compare(failResults[0].outcome, 'cancelled')\n"
            "      // cancel() before PID assigned sends SIGTERM once processId > 0 arrives (Neon #8)\n"
            "      MockBus.reset(); okResults = []; failResults = []\n"
            "      MockBus.autoAssignPid = false\n"
            "      bp.start(['omasync', '--panel', 'fetch'])\n"
            "      const pLatePid = MockBus.procs[0]\n"
            "      compare(bp.cancel(), true)\n"
            "      compare(MockBus.signalCalls, 0)\n"
            "      pLatePid.processId = 2222\n"
            "      compare(MockBus.signalsSent.length, 1)\n"
            "      compare(MockBus.signalsSent[0].sig, 15)\n"
            "      pLatePid.finish(1)\n"
            "    }\n"
            "    function test_checkpoint_view_uses_panel_suggest_survives_hide_and_cancels_on_leave_compose() {\n"
            "      MockBus.reset()\n"
            "      fakePanel.composing = true\n"
            "      review.visible = true\n"
            "      review.begin([{ name: '.config/a', code: ' M' }], [], [{ name: '.config/a', code: ' M' }])\n"
            "      review.generate()\n"
            "      compare(MockBus.procs.length, 1)\n"
            "      verify(MockBus.procs[0].command.indexOf('--panel') >= 0)\n"
            "      verify(MockBus.procs[0].command.indexOf('suggest') >= 0)\n"
            "      // Hiding the view (closing the panel popup) keeps generation running.\n"
            "      review.visible = false\n"
            "      compare(MockBus.signalsSent.length, 0)\n"
            "      // Leaving checkpoint review cancels in-flight generation.\n"
            "      fakePanel.composing = false\n"
            "      compare(MockBus.signalsSent.length, 1)\n"
            "      MockBus.procs[0].finish(1)\n"
            "      compare(review.error, '')\n"
            "    }\n"
            "  }\n"
            "}\n"
        )
        p = subprocess.run(
            [str(QMLTESTRUNNER), "-input", str(qml_dir / "tst_bounded.qml"), "-import", str(qml_dir)],
            cwd=qml_dir,
            env=headless_qt_env(self.home),
            stdin=subprocess.DEVNULL,
            text=True,
            capture_output=True,
            timeout=20,
            check=False,
        )
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("0 failed, 0 skipped", p.stdout + p.stderr)

    @unittest.skipUnless(QMLTESTRUNNER.is_file(), "qmltestrunner is needed for QML tests")
    def test_dashboard_queue_isolation_keep_error_cursors_lockout_and_keys(self):
        qml_dir = self.base / "qml_dash_test"
        qml_dir.mkdir()
        _write_qml_stubs(qml_dir)

        (qml_dir / "tst_dashboard.qml").write_text(
            "import QtQuick\n"
            "import QtTest\n"
            "import Quickshell\n"
            "import Quickshell.Io\n"
            "import qs.Commons\n"
            "Item {\n"
            "  width: 526; height: 484\n"
            "  QtObject {\n"
            "    id: fakeHost\n"
            "    property string executable: '/fake/omasync'\n"
            "    property bool fetching: false\n"
            "    property int refreshCount: 0\n"
            "    property bool closed: false\n"
            "    signal summaryAboutToChange()\n"
            "    property var summary: ({\n"
            "      ready: true, configured: true, branch: 'main', upstream: 'origin/main',\n"
            "      profile: 'shared', ahead: 0, behind: 0, checked: 1700000000,\n"
            "      files: [\n"
            "        { name: '.config/a', code: ' M' },\n"
            "        { name: '.config/b', code: ' M' },\n"
            "        { name: '.config/c', code: ' M' }\n"
            "      ]\n"
            "    })\n"
            "    function applySummary(next) { summaryAboutToChange(); summary = next }\n"
            "    function refresh() { refreshCount += 1 }\n"
            "    function close() { closed = true }\n"
            "  }\n"
            "  QtObject {\n"
            "    id: fakeStrings\n"
            "    function t(k) { return 'TR:' + k }\n"
            "    function tn(k, n) { return 'TR:' + k + ':' + n + ':%1' }\n"
            "  }\n"
            "  Dashboard {\n"
            "    id: dash\n"
            "    anchors.fill: parent\n"
            "    host: fakeHost\n"
            "    strings: fakeStrings\n"
            "  }\n"
            "  TestCase {\n"
            "    name: 'DashboardLifecycleTests'\n"
            "    when: windowShown\n"
            "    function finishLast(obj) {\n"
            "      const p = MockBus.procs[MockBus.procs.length - 1]\n"
            "      p.emitStdout(JSON.stringify(obj))\n"
            "      p.finish(obj.ok ? 0 : 1)\n"
            "    }\n"
            "    function searchField(o) {\n"
            "      if (!o) return null\n"
            "      if (o.maximumLength === 200 && o.hint === 'TR:search') return o\n"
            "      const kids = o.children || []\n"
            "      for (var i = 0; i < kids.length; i++) {\n"
            "        const found = searchField(kids[i])\n"
            "        if (found) return found\n"
            "      }\n"
            "      return null\n"
            "    }\n"
            "    function test_queued_refresh_preserves_mutation_error_and_keep_error() {\n"
            "      MockBus.reset()\n"
            "      dash.resetPanel()\n"
            "      dash.ask('done', ['--yes', 'checkpoint-push', '--', 'msg', '.config/a'])\n"
            "      const mutProc = MockBus.procs[MockBus.procs.length - 1]\n"
            "      // Queue a refresh while mutation is running (reproduces old Dashboard.qml:213 bug)\n"
            "      dash.switchTab(3)\n"
            "      dash.refresh()\n"
            "      // Now mutation fails with partial-success push_error\n"
            "      mutProc.emitStdout(JSON.stringify({\n"
            "        v: 1, ok: false, what: 'Checkpoint deadbeef saved locally', todo: 'Retry Push',\n"
            "        details: 'network down', failure: 'Push failed',\n"
            "        data: { id: 'deadbeef1234', push_error: 'network down' }\n"
            "      }))\n"
            "      mutProc.finish(1)\n"
            "      verify(dash.problem.indexOf('deadbeef') >= 0)\n"
            "      // Background refresh while panel stays open must preserve active error (keepError)\n"
            "      dash.refresh(true)\n"
            "      if (MockBus.procs.length > 1) {\n"
            "        finishLast({ v: 1, ok: true, data: [{ id: '1'.repeat(40), time: 1700000000, name: 'x' }], truncated: false })\n"
            "      }\n"
            "      verify(dash.problem.indexOf('deadbeef') >= 0)\n"
            "      // reopenPanel() clears stale error\n"
            "      dash.reopenPanel()\n"
            "      compare(dash.problem, '')\n"
            "    }\n"
            "    function test_plan_offers_apply_only_when_something_is_pending() {\n"
            "      MockBus.reset()\n"
            "      dash.resetPanel()\n"
            "      dash.switchTab(4)\n"
            "      finishLast({ v: 1, ok: true, data: { profile: 'shared' }, truncated: false })\n"
            "      function plan(rows) {\n"
            "        dash.detail = ''\n"
            "        dash.action('plan')\n"
            "        finishLast({ v: 1, ok: true, data: rows, truncated: false })\n"
            "        return dash.detail\n"
            "      }\n"
            "      verify(plan([{ kind: 'install', name: 'mica' }]).endsWith('TR:planPending'))\n"
            "      compare(dash.actions, ['back', 'apply'])\n"
            "      verify(plan([{ kind: 'info', name: 'mica', advisory: true }]).indexOf('TR:planPending') < 0)\n"
            "      compare(dash.actions, ['back'])\n"
            "      compare(plan([]), 'TR:planEmpty')\n"
            "      plan([{ kind: 'install', name: 'mica' }])\n"
            "      dash.detail = ''\n"
            "      compare(dash.planReady, false)\n"
            "    }\n"
            "    function test_queued_refresh_after_icon_prompt_dismiss() {\n"
            "      MockBus.reset()\n"
            "      dash.resetPanel()\n"
            "      // Queued navigation refresh during mutation returning track_icon runs when icon prompt is dismissed (Astra R5 #3)\n"
            "      dash.switchTab(1, 0)\n"
            "      finishLast({ v: 1, ok: true, data: [{ name: 'zed', category_path: ['editor'], installed: true }], truncated: false })\n"
            "      dash.ask('done', ['apps', 'remember', 'zed', 'install', 'shared'])\n"
            "      const iconMut = MockBus.procs[MockBus.procs.length - 1]\n"
            "      dash.switchTab(3)\n"
            "      compare(dash.pendingRefreshAfterMutation, true)\n"
            "      const preDoneProcs = MockBus.procs.length\n"
            "      iconMut.emitStdout(JSON.stringify({ v: 1, ok: true, data: { track_icon: '.local/share/icons/zed.png' }, truncated: false }))\n"
            "      iconMut.finish(0)\n"
            "      verify(!!dash.pending)\n"
            "      compare(MockBus.procs.length, preDoneProcs)\n"
            "      dash.action('cancel')\n"
            "      compare(dash.pending, null)\n"
            "      tryVerify(function() { return MockBus.procs.length === preDoneProcs + 1 }, 300)\n"
            "      const histAfterIcon = MockBus.procs[MockBus.procs.length - 1]\n"
            "      verify(histAfterIcon.command.indexOf('history') >= 0)\n"
            "      histAfterIcon.emitStdout(JSON.stringify({ v: 1, ok: true, data: [{ id: '9'.repeat(40), time: 1, name: 'After icon dismiss' }], truncated: false }))\n"
            "      histAfterIcon.finish(0)\n"
            "      compare(dash.entries.length, 1)\n"
            "      // Same-tab dismissal (staying on Apps without navigating) also refreshes Apps (Astra R6 #3)\n"
            "      dash.switchTab(1, 0)\n"
            "      finishLast({ v: 1, ok: true, data: [{ name: 'zed', category_path: ['editor'], installed: true }], truncated: false })\n"
            "      dash.ask('done', ['apps', 'remember', 'zed', 'remove', 'shared'])\n"
            "      const sameTabMut = MockBus.procs[MockBus.procs.length - 1]\n"
            "      const preSameTabProcs = MockBus.procs.length\n"
            "      sameTabMut.emitStdout(JSON.stringify({ v: 1, ok: true, data: { track_icon: '.local/share/icons/zed.png' }, truncated: false }))\n"
            "      sameTabMut.finish(0)\n"
            "      verify(!!dash.pending)\n"
            "      compare(MockBus.procs.length, preSameTabProcs)\n"
            "      dash.action('cancel')\n"
            "      compare(dash.pending, null)\n"
            "      tryVerify(function() { return MockBus.procs.length === preSameTabProcs + 1 }, 300)\n"
            "      const appsAfterIcon = MockBus.procs[MockBus.procs.length - 1]\n"
            "      verify(appsAfterIcon.command.indexOf('apps') >= 0)\n"
            "      appsAfterIcon.emitStdout(JSON.stringify({ v: 1, ok: true, data: [{ name: 'zed', category_path: ['editor'], installed: true, preference_scope: 'shared' }, { name: 'ripgrep', category_path: ['cli'], installed: true }], truncated: false }))\n"
            "      appsAfterIcon.finish(0)\n"
            "      compare(dash.entries.length, 2)\n"
            "    }\n"
            "    function test_detached_history_row_hides_restore_and_focuses_files() {\n"
            "      MockBus.reset()\n"
            "      dash.resetPanel()\n"
            "      fakeHost.applySummary({\n"
            "        ready: true, configured: true, branch: '(detached)', upstream: '',\n"
            "        profile: 'shared', ahead: 0, behind: 0, checked: 1700000000, files: []\n"
            "      })\n"
            "      dash.switchTab(3)\n"
            "      const oid = 'd'.repeat(40)\n"
            "      finishLast({ v: 1, ok: true, data: [{ id: oid, time: 1700000001, name: 'Detached commit', sync: 'detached' }], truncated: false })\n"
            "      tryVerify(function() { return dash.entries.length === 1 }, 300)\n"
            "      dash.openRow(dash.entries[0])\n"
            "      compare(dash.actions, ['back', 'compare'])\n"
            "      compare(dash.focusedAction, '')\n"
            "      finishLast({ v: 1, ok: true, data: [], truncated: false })\n"
            "    }\n"
            "    function test_identity_cursor_restoration_across_all_5_tabs() {\n"
            "      MockBus.reset()\n"
            "      // Tab 0 Changed: cursor follows .config/b when .config/0 is prepended\n"
            "      dash.resetPanel()\n"
            "      fakeHost.applySummary({\n"
            "        ready: true, configured: true, branch: 'main', upstream: 'origin/main',\n"
            "        profile: 'shared', ahead: 0, behind: 0, checked: 1700000000,\n"
            "        files: [\n"
            "          { name: '.config/a', code: ' M' },\n"
            "          { name: '.config/b', code: ' M' },\n"
            "          { name: '.config/c', code: ' M' }\n"
            "        ]\n"
            "      })\n"
            "      dash.list.currentIndex = 1\n"
            "      compare(dash.list.current.name, '.config/b')\n"
            "      fakeHost.applySummary({\n"
            "        ready: true, configured: true, branch: 'main', upstream: 'origin/main',\n"
            "        profile: 'shared', ahead: 0, behind: 0, checked: 1700000000,\n"
            "        files: [\n"
            "          { name: '.config/0', code: ' M' },\n"
            "          { name: '.config/a', code: ' M' },\n"
            "          { name: '.config/b', code: ' M' },\n"
            "          { name: '.config/c', code: ' M' }\n"
            "        ]\n"
            "      })\n"
            "      tryVerify(function() { return dash.list.currentIndex === 2 }, 300)\n"
            "      // Missing-selection fallback when .config/b disappears\n"
            "      fakeHost.applySummary({\n"
            "        ready: true, configured: true, branch: 'main', upstream: 'origin/main',\n"
            "        profile: 'shared', ahead: 0, behind: 0, checked: 1700000000,\n"
            "        files: [{ name: '.config/0', code: ' M' }, { name: '.config/a', code: ' M' }]\n"
            "      })\n"
            "      tryVerify(function() { return dash.list.currentIndex === 1 }, 300)\n"
            "      // Tab 0 Tracked (file-page): cursor follows .config/t2 on reopenPanel(), then recovers if .config/t2 disappears\n"
            "      dash.switchTab(0, 1)\n"
            "      finishLast({ v: 1, ok: true, data: { rows: [{ name: '.config/t1', code: 'tracked' }, { name: '.config/t2', code: 'tracked' }], more: false, folder: {} }, truncated: false })\n"
            "      dash.list.currentIndex = 1\n"
            "      dash.reopenPanel()\n"
            "      finishLast({ v: 1, ok: true, data: { rows: [{ name: '.config/t0', code: 'tracked' }, { name: '.config/t1', code: 'tracked' }, { name: '.config/t2', code: 'tracked' }], more: false, folder: {} }, truncated: false })\n"
            "      tryVerify(function() { return dash.list.currentIndex === 2 }, 300)\n"
            "      dash.reopenPanel()\n"
            "      finishLast({ v: 1, ok: true, data: { rows: [{ name: '.config/t0', code: 'tracked' }, { name: '.config/t1', code: 'tracked' }], more: false, folder: {} }, truncated: false })\n"
            "      tryVerify(function() { return dash.list.currentIndex === 1 && dash.list.current.name === '.config/t1' }, 300)\n"
            "      // Tab 1 Apps: folder navigation + cursor restoration & missing-row recovery via AppGroups.rowKey\n"
            "      dash.switchTab(1, 3)\n"
            "      const appList = [\n"
            "        { name: 'zed', display_name: 'Zed', category_path: ['editor'], installed: true },\n"
            "        { name: 'firefox', display_name: 'Firefox', category_path: ['browser'], installed: true }\n"
            "      ]\n"
            "      finishLast({ v: 1, ok: true, data: appList, truncated: false })\n"
            "      tryVerify(function() { return dash.appRows.length === 2 }, 300)\n"
            "      dash.list.currentIndex = 1\n"
            "      dash.reopenPanel()\n"
            "      finishLast({ v: 1, ok: true, data: appList.concat([{ name: 'steam', display_name: 'Steam', category_path: ['gaming'], installed: false }]), truncated: false })\n"
            "      tryVerify(function() { return dash.list.current && dash.list.current.id === 'editor' }, 300)\n"
            "      dash.reopenPanel()\n"
            "      finishLast({ v: 1, ok: true, data: [appList[1]], truncated: false })\n"
            "      tryVerify(function() { return dash.list.currentIndex === 0 && dash.list.current && dash.list.current.id === 'browser' }, 300)\n"
            "      // Tab 2 Extras: folder cursor restoration & recovery in Launchers view\n"
            "      dash.switchTab(2, 0)\n"
            "      const extraList = [\n"
            "        { name: 'launcher:Docs', display_name: 'Docs', category_path: ['launchers', 'web'], app_type: 'web', installed: true },\n"
            "        { name: 'launcher:Stats', display_name: 'Stats', category_path: ['launchers', 'tui'], app_type: 'tui', installed: true, custom: true }\n"
            "      ]\n"
            "      finishLast({ v: 1, ok: true, data: extraList, truncated: false })\n"
            "      tryVerify(function() { return dash.appRows.length === 2 }, 300)\n"
            "      dash.list.currentIndex = 1\n"
            "      dash.reopenPanel()\n"
            "      finishLast({ v: 1, ok: true, data: extraList.concat([{ name: 'plugin:https://github.com/example/sample', display_name: 'Sample', extra_id: 'sample', category_path: ['plugins'], app_type: 'plugin', installed: true, supported: true, installer_kind: 'plugin' }]), truncated: false })\n"
            "      tryVerify(function() { return dash.list.current && dash.list.current.id === 'tui' }, 300)\n"
            "      dash.reopenPanel()\n"
            "      finishLast({ v: 1, ok: true, data: extraList.slice(0, 1), truncated: false })\n"
            "      tryVerify(function() { return dash.list.currentIndex === 0 && dash.list.current && dash.list.current.id === 'web' }, 300)\n"
            "      // Tab 3 History: full OID entry.id even with identical commit subjects, plus missing-row recovery!\n"
            "      dash.switchTab(3)\n"
            "      const oid1 = 'a'.repeat(40); const oid2 = 'b'.repeat(40); const oid3 = 'c'.repeat(40)\n"
            "      finishLast({ v: 1, ok: true, data: [{ id: oid1, time: 2, name: 'Same subject' }, { id: oid2, time: 1, name: 'Same subject' }], truncated: false })\n"
            "      dash.list.currentIndex = 1\n"
            "      dash.reopenPanel()\n"
            "      finishLast({ v: 1, ok: true, data: [{ id: oid3, time: 3, name: 'Same subject' }, { id: oid1, time: 2, name: 'Same subject' }, { id: oid2, time: 1, name: 'Same subject' }], truncated: false })\n"
            "      tryVerify(function() { return dash.list.currentIndex === 2 && dash.list.current.id === oid2 }, 300)\n"
            "      dash.reopenPanel()\n"
            "      finishLast({ v: 1, ok: true, data: [{ id: oid3, time: 3, name: 'Same subject' }, { id: oid1, time: 2, name: 'Same subject' }], truncated: false })\n"
            "      tryVerify(function() { return dash.list.currentIndex === 1 && dash.list.current.id === oid1 }, 300)\n"
            "      // Tab 4 Settings: preserves (group, key, name) across info refresh without separate timer row\n"
            "      dash.switchTab(4)\n"
            "      finishLast({ v: 1, ok: true, data: { profile: 'shared', profiles: ['shared'], checks: '30m', sharedChecks: '30m', model: 'm', defaultModel: true }, truncated: false })\n"
            "      const checksRow = dash.list.model.find(r => r.key === 'checks')\n"
            "      const timerRow = dash.list.model.find(r => r.key === 'timer')\n"
            "      verify(!!checksRow && !timerRow)\n"
            "      compare(checksRow.note, 'TR:30m')\n"
            "      dash.list.currentIndex = 3\n"
            "      const expectedKey = dash.list.current.key\n"
            "      dash.reopenPanel()\n"
            "      finishLast({ v: 1, ok: true, data: { profile: 'shared', profiles: ['shared', 'desktop'], checks: '30m', sharedChecks: '30m', model: 'm', defaultModel: true }, truncated: false })\n"
            "      tryVerify(function() { return dash.list.current && dash.list.current.key === expectedKey }, 300)\n"
            "      // Settings subgroup (profiles) cursor restoration & missing-row fallback\n"
            "      dash.list.show('profiles')\n"
            "      dash.list.currentIndex = 1\n"
            "      dash.reopenPanel()\n"
            "      finishLast({ v: 1, ok: true, data: { profile: 'shared', profiles: ['shared', 'desktop'], checks: '30m', sharedChecks: '30m', model: 'm', defaultModel: true }, truncated: false })\n"
            "      tryVerify(function() { return dash.list.current && dash.list.current.name === 'desktop' }, 300)\n"
            "      dash.reopenPanel()\n"
            "      finishLast({ v: 1, ok: true, data: { profile: 'shared', profiles: ['shared'], checks: '30m', sharedChecks: '30m', model: 'm', defaultModel: true }, truncated: false })\n"
            "      tryVerify(function() { return dash.list.currentIndex === 0 && dash.list.current && dash.list.current.name === 'shared' }, 300)\n"
            "    }\n"
            "    function test_five_tabs_subfilters_extras_navigation_search_and_path_isolation() {\n"
            "      MockBus.reset()\n"
            "      dash.resetPanel()\n"
            "      compare(dash.tabs, ['files', 'apps', 'extras', 'history', 'settings'])\n"
            "      dash.tab = 0; compare(dash.filters, ['changed', 'tracked', 'untracked', 'ignored']); compare(dash.tabName, 'files')\n"
            "      dash.tab = 1; compare(dash.filters, ['user', 'defaults', 'catalog', 'all']); compare(dash.tabName, 'apps')\n"
            "      dash.tab = 2; compare(dash.filters, ['launchers', 'plugins', 'themes']); compare(dash.tabName, 'extras')\n"
            "      dash.tab = 3; compare(dash.filters, []); compare(dash.tabName, 'history')\n"
            "      dash.tab = 4; compare(dash.filters, []); compare(dash.tabName, 'settings')\n"
            "      // Extras -> Launchers shows Web and TUI folders directly without a Launchers wrapper\n"
            "      dash.switchTab(2, 0)\n"
            "      const extrasRows = [\n"
            "        { name: 'launcher:Omarchy Maps', display_name: 'Omarchy Maps', category_path: ['launchers', 'web'], app_type: 'web', installed: true, stock_launcher: true, default: true },\n"
            "        { name: 'launcher:Custom Docs', display_name: 'Custom Docs', category_path: ['launchers', 'web'], app_type: 'web', installed: true, custom: true, unmanaged: true },\n"
            "        { name: 'launcher:Stats', display_name: 'Stats', category_path: ['launchers', 'tui'], app_type: 'tui', installed: true, custom: true, search_aliases: ['monitor'] }\n"
            "      ]\n"
            "      finishLast({ v: 1, ok: true, data: extrasRows, truncated: false })\n"
            "      tryVerify(function() { return dash.appRows.length === 2 }, 300)\n"
            "      compare(dash.extrasPath, ['launchers'])\n"
            "      compare(dash.appRows.map(r => r.id), ['web', 'tui'])\n"
            "      compare(dash.browsingAppFolder, false)\n"
            "      dash.openRow(dash.appRows[0])\n"
            "      tryVerify(function() { return dash.extrasPath.join('/') === 'launchers/web' }, 300)\n"
            "      compare(dash.browsingAppFolder, true)\n"
            "      compare(dash.appBreadcrumb(), 'TR:launchers / TR:category.launchers.web')\n"
            "      compare(dash.appRows.length, 2)\n"
            "      dash.list.currentIndex = 1\n"
            "      dash.beginSearch()\n"
            "      const field = searchField(dash)\n"
            "      verify(!!field, 'search field missing')\n"
            "      field.text = 'monitor'\n"
            "      tryVerify(function() { return dash.appRows.length === 1 && dash.appRows[0].name === 'launcher:Stats' }, 300)\n"
            "      dash.back()\n"
            "      tryVerify(function() { return dash.extrasPath.join('/') === 'launchers/web' && dash.list.currentIndex === 1 }, 300)\n"
            "      dash.back()\n"
            "      tryVerify(function() { return dash.extrasPath.join('/') === 'launchers' && dash.list.current && dash.list.current.id === 'web' }, 300)\n"
            "      // Apps and Extras keep separate folder paths\n"
            "      dash.tab = 2\n"
            "      dash.appPath = ['editor']\n"
            "      dash.openAppFolder(['launchers', 'web'])\n"
            "      compare(dash.extrasPath, ['launchers', 'web'])\n"
            "      compare(dash.appPath, ['editor'])\n"
            "      dash.tab = 1\n"
            "      dash.extrasPath = ['themes']\n"
            "      dash.openAppFolder(['editor'])\n"
            "      compare(dash.appPath, ['editor'])\n"
            "      compare(dash.extrasPath, ['themes'])\n"
            "      dash.switchTab(1, 3)\n"
            "      finishLast({ v: 1, ok: true, data: [{ name: 'neovim', display_name: 'Neovim', category_path: ['editor'], app_type: 'tui', installed: true }], truncated: false })\n"
            "      tryVerify(function() { return dash.appRows.length === 1 }, 300)\n"
            "      compare(dash.appPath, [])\n"
            "      compare(dash.extrasPath, [])\n"
            "      // Extras -> Plugins and Themes show flat items without wrapper folders\n"
            "      dash.switchTab(2, 1)\n"
            "      const pluginRow = { name: 'plugin:https://github.com/example/sample', display_name: 'Sample', extra_id: 'sample', category_path: ['plugins'], app_type: 'plugin', installed: true, supported: true, installer_kind: 'plugin' }\n"
            "      finishLast({ v: 1, ok: true, data: [pluginRow], truncated: false })\n"
            "      tryVerify(function() { return dash.appRows.length === 1 && !dash.appRows[0].folder }, 300)\n"
            "      compare(dash.extrasPath, ['plugins'])\n"
            "      compare(dash.browsingAppFolder, false)\n"
            "      dash.switchTab(2, 2)\n"
            "      const themeRow = { name: 'theme:https://github.com/example/omarchy-aurora-theme', display_name: 'Aurora', extra_id: 'aurora', category_path: ['themes'], app_type: 'theme', installed: true, supported: true, installer_kind: 'theme' }\n"
            "      finishLast({ v: 1, ok: true, data: [themeRow], truncated: false })\n"
            "      tryVerify(function() { return dash.appRows.length === 1 && !dash.appRows[0].folder }, 300)\n"
            "      compare(dash.extrasPath, ['themes'])\n"
            "      // Extras starts on Launchers with Web and TUI folders and wraps across 3 filters\n"
            "      dash.switchTab(2, 0)\n"
            "      finishLast({ v: 1, ok: true, data: extrasRows, truncated: false })\n"
            "      tryVerify(function() { return dash.appRows.map(r => r.id).join(',') === 'web,tui' }, 300)\n"
            "      dash.forceActiveFocus()\n"
            "      keyClick(Qt.Key_3)\n"
            "      compare(dash.sub, 2)\n"
            "      compare(dash.extrasPath, ['themes'])\n"
            "      keyClick(Qt.Key_1)\n"
            "      compare(dash.sub, 0)\n"
            "      compare(dash.extrasPath, ['launchers'])\n"
            "      keyClick(Qt.Key_Left, Qt.ControlModifier)\n"
            "      compare(dash.sub, 2)\n"
            "      keyClick(Qt.Key_Right, Qt.ControlModifier)\n"
            "      compare(dash.sub, 0)\n"
            "      keyClick(Qt.Key_4)\n"
            "      compare(dash.sub, 0)\n"
            "      for (let i = 0; i < 6; i++) {\n"
            "        const running = MockBus.procs.filter(p => p.running)\n"
            "        if (!running.length) break\n"
            "        const p = running[running.length - 1]\n"
            "        p.emitStdout(JSON.stringify({ v: 1, ok: true, data: [], truncated: false }))\n"
            "        p.finish(0)\n"
            "        wait(20)\n"
            "      }\n"
            "      compare(MockBus.procs.filter(p => p.running).length, 0)\n"
            "    }\n"
            "    function test_compose_preview_errors_status_overflow_stale_reads_and_truncation() {\n"
            "      MockBus.reset()\n"
            "      dash.resetPanel()\n"
            "      // 1. Checkpoint / checkpoint-push preview failure while composing routes to review.error (Astra #1 / Neon #1)\n"
            "      dash.action('commit')\n"
            "      verify(dash.composing)\n"
            "      dash.action('publish')\n"
            "      finishLast({ v: 1, ok: false, what: 'Possible credential detected.', todo: 'Pass --allow-secrets.', details: '.config/foo:1', failure: 'Possible credential detected. Pass --allow-secrets.' })\n"
            "      verify(dash.composing)\n"
            "      compare(dash.problem, '')\n"
            "      verify(dash.reviewError.indexOf('Possible credential') >= 0)\n"
            "      // reopenPanel() clears stale reviewError (Astra Low #1)\n"
            "      dash.reopenPanel()\n"
            "      compare(dash.reviewError, '')\n"
            "      dash.action('cancel')\n"
            "      compare(dash.composing, false)\n"
            "      compare(dash.problem, '')\n"
            "      // 2. Stale read & deferred queuedRead across Apps -> History -> Changed cannot land (Astra M1 / Neon L2)\n"
            "      dash.switchTab(1, 0)\n"
            "      const appP = MockBus.procs[MockBus.procs.length - 1]\n"
            "      dash.switchTab(3)\n"
            "      const histP = MockBus.procs[MockBus.procs.length - 1]\n"
            "      dash.switchTab(0, 0)\n"
            "      histP.emitStdout(JSON.stringify({ v: 1, ok: true, data: [{ id: 'f'.repeat(40), time: 1, name: 'Stale' }], truncated: false }))\n"
            "      histP.finish(0)\n"
            "      appP.emitStdout(JSON.stringify({ v: 1, ok: true, data: [{ name: 'zed', category_path: ['editor'], installed: true }], truncated: false }))\n"
            "      appP.finish(0)\n"
            "      wait(30)\n"
            "      compare(dash.entries.length, 0)\n"
            "      // 3. Actionable preview missing review_token is rejected (Astra #5)\n"
            "      dash.ask('preview', ['push', '--dry-run'])\n"
            "      finishLast({ v: 1, ok: true, data: { action: 'push', branch: 'main', ahead: 1 }, truncated: false })\n"
            "      compare(dash.pending, null)\n"
            "      verify(dash.problem.indexOf('missingReviewToken') >= 0)\n"
            "      dash.back()\n"
            "      // 4. Truncated Apps/History list sets listOmittedBytes (Astra #7)\n"
            "      dash.switchTab(3)\n"
            "      finishLast({ v: 1, ok: true, data: [{ id: 'e'.repeat(40), time: 1, name: 'One' }], truncated: true, omitted_bytes: 1234 })\n"
            "      compare(dash.listOmittedBytes, 1234)\n"
            "      // 5. Valid ready status with network.json error preserves local files & actions (Astra R2 H1 / Neon R2 H1)\n"
            "      dash.switchTab(0, 0)\n"
            "      fakeHost.applySummary({\n"
            "        ready: true, configured: true, branch: 'main', upstream: 'origin/main',\n"
            "        profile: 'shared', ahead: 0, behind: 0, checked: 1700000000,\n"
            "        error: 'Check origin and Git authentication.',\n"
            "        files: [{ name: '.config/a', code: ' M' }]\n"
            "      })\n"
            "      compare(dash.hasStatusError, false)\n"
            "      compare(dash.list.model.length, 1)\n"
            "      verify(dash.actions.indexOf('commit') >= 0 && dash.actions.indexOf('check') >= 0)\n"
            "      // 6. Fatal status failure (statusError: true) does NOT fall back to setup mode (Astra #3)\n"
            "      fakeHost.applySummary({ files: [], error: 'Output exceeds the panel size limit.', todo: 'Review in terminal.', statusError: true })\n"
            "      compare(dash.hasStatusError, true)\n"
            "      compare(dash.list.model.length, 0)\n"
            "      compare(dash.actions.length, 0)\n"
            "      // Restore clean summary for subsequent tests\n"
            "      fakeHost.applySummary({\n"
            "        ready: true, configured: true, branch: 'main', upstream: 'origin/main',\n"
            "        profile: 'shared', ahead: 0, behind: 0, checked: 1700000000,\n"
            "        files: [{ name: '.config/a', code: ' M' }, { name: '.config/b', code: ' M' }, { name: '.config/c', code: ' M' }]\n"
            "      })\n"
            "    }\n"
            "    function test_destructive_600ms_lockout_without_8s_disarm_and_keys() {\n"
            "      MockBus.reset()\n"
            "      dash.switchTab(0, 0)\n"
            "      dash.ask('preview', ['discard', '--dry-run', '--', '.config/a'])\n"
            "      const tok = 'd'.repeat(64)\n"
            "      finishLast({ v: 1, ok: true, data: { action: 'discard', files: ['.config/a'], review_token: tok, warnings: ['0600 warning'], notes: [] }, truncated: false })\n"
            "      verify(!!dash.pending)\n"
            "      compare(dash.confirmLocked, true)\n"
            "      compare(dash.actionFocus, 0)\n"
            "      // Blocked before 600 ms\n"
            "      dash.action('confirm')\n"
            "      verify(!!dash.pending)\n"
            "      // Unlocks after 600 ms and stays unlocked (no auto-disarm)\n"
            "      wait(680)\n"
            "      compare(dash.confirmLocked, false)\n"
            "      dash.action('confirm')\n"
            "      verify(!dash.pending)\n"
            "      const p = MockBus.procs[MockBus.procs.length - 1]\n"
            "      verify(p.command.indexOf('--expect-review') >= 0)\n"
            "      verify(p.command.indexOf(tok) >= 0)\n"
            "      p.emitStdout(JSON.stringify({ v: 1, ok: true, data: { action: 'discard', files: ['.config/a'] }, truncated: false }))\n"
            "      p.finish(0)\n"
            "      // Warning-flagged push with visibility acknowledgement triggers 600ms lockout and submits ackArgs\n"
            "      dash.switchTab(0, 0)\n"
            "      dash.ask('preview', ['push', '--dry-run'])\n"
            "      finishLast({\n"
            "        v: 1, ok: true,\n"
            "        data: {\n"
            "          action: 'push', branch: 'main', upstream: 'origin/main', ahead: 1,\n"
            "          dest_absent: false, review_token: tok,\n"
            "          visibility: { state: 'unknown', requires_ack: true },\n"
            "          warnings: ['Could not verify repository visibility.'], notes: []\n"
            "        },\n"
            "        truncated: false\n"
            "      })\n"
            "      verify(!!dash.pending)\n"
            "      compare(dash.confirmLocked, true)\n"
            "      compare(dash.actions[1], 'acknowledgePush')\n"
            "      dash.action('acknowledgePush')\n"
            "      verify(!!dash.pending)\n"
            "      wait(680)\n"
            "      compare(dash.confirmLocked, false)\n"
            "      dash.action('acknowledgePush')\n"
            "      verify(!dash.pending)\n"
            "      const pAck = MockBus.procs[MockBus.procs.length - 1]\n"
            "      verify(pAck.command.indexOf('--allow-unknown-visibility') >= 0)\n"
            "      pAck.emitStdout(JSON.stringify({ v: 1, ok: true, data: { ready: true, configured: true, files: [] }, truncated: false }))\n"
            "      pAck.finish(0)\n"
            "      // Changed timer warning banner shows only for inactive/missing/failed timer, never for active/unavailable\n"
            "      dash.switchTab(0, 0)\n"
            "      fakeHost.applySummary({\n"
            "        ready: true, configured: true, branch: 'main', upstream: 'origin/main',\n"
            "        profile: 'shared', ahead: 0, behind: 0, checked: 1700000000, error: '',\n"
            "        timer: { state: 'active', next_in_seconds: 60 }, files: []\n"
            "      })\n"
            "      compare(dash.hasTimerWarning, false)\n"
            "      fakeHost.applySummary({\n"
            "        ready: true, configured: true, branch: 'main', upstream: 'origin/main',\n"
            "        profile: 'shared', ahead: 0, behind: 0, checked: 1700000000, error: '',\n"
            "        timer: { state: 'unavailable' }, files: []\n"
            "      })\n"
            "      compare(dash.hasTimerWarning, false)\n"
            "      fakeHost.applySummary({\n"
            "        ready: true, configured: true, branch: 'main', upstream: 'origin/main',\n"
            "        profile: 'shared', ahead: 0, behind: 0, checked: 1700000000, error: '',\n"
            "        timer: { state: 'inactive', active_state: 'inactive' }, files: []\n"
            "      })\n"
            "      compare(dash.hasTimerWarning, true)\n"
            "      compare(dash.timerWarnHeadline, 'TR:timerWarnInactive')\n"
            "      compare(dash.timerWarnTodo, 'TR:timerTodoEnable')\n"
            "      dash.activateTimerWarning()\n"
            "      const enableProc = MockBus.procs[MockBus.procs.length - 1]\n"
            "      verify(enableProc.command.indexOf('timer') >= 0 && enableProc.command.indexOf('enable') >= 0)\n"
            "      enableProc.emitStdout(JSON.stringify({ v: 1, ok: true, data: { state: 'active', next_in_seconds: 120 }, truncated: false }))\n"
            "      enableProc.finish(0)\n"
            "      fakeHost.applySummary({\n"
            "        ready: true, configured: true, branch: 'main', upstream: 'origin/main',\n"
            "        profile: 'shared', ahead: 0, behind: 0, checked: 1700000000, error: '',\n"
            "        timer: { state: 'active', next_in_seconds: 120 }, files: []\n"
            "      })\n"
            "      compare(dash.hasTimerWarning, false)\n"
            "      fakeHost.applySummary({\n"
            "        ready: true, configured: true, branch: 'main', upstream: 'origin/main',\n"
            "        profile: 'shared', ahead: 0, behind: 0, checked: 1700000000, error: '',\n"
            "        timer: { state: 'inactive', active_state: 'not-found', reason: 'missing' }, files: []\n"
            "      })\n"
            "      compare(dash.hasTimerWarning, true)\n"
            "      compare(dash.timerWarnHeadline, 'TR:timerWarnMissing')\n"
            "      compare(dash.timerWarnTodo, 'TR:timerTodoMissing')\n"
            "      Quickshell.detachedCalls = []\n"
            "      fakeHost.closed = false\n"
            "      dash.activateTimerWarning()\n"
            "      compare(Quickshell.detachedCalls.length, 1)\n"
            "      verify(Quickshell.detachedCalls[0].indexOf('setup') >= 0)\n"
            "      compare(fakeHost.closed, true)\n"
            "      fakeHost.applySummary({\n"
            "        ready: true, configured: true, branch: 'main', upstream: 'origin/main',\n"
            "        profile: 'shared', ahead: 0, behind: 0, checked: 1700000000, error: '',\n"
            "        timer: { state: 'error', reason: 'service_failed', result: 'exit-code' }, files: []\n"
            "      })\n"
            "      compare(dash.hasTimerWarning, true)\n"
            "      verify(dash.timerWarnHeadline.indexOf('timerWarnServiceFailed') >= 0)\n"
            "      compare(dash.timerWarnTodo, 'TR:timerTodoInspect')\n"
            "      Quickshell.detachedCalls = []\n"
            "      fakeHost.closed = false\n"
            "      dash.activateTimerWarning()\n"
            "      compare(Quickshell.detachedCalls.length, 1)\n"
            "      verify(Quickshell.detachedCalls[0].indexOf('timer') >= 0 && Quickshell.detachedCalls[0].indexOf('status') >= 0)\n"
            "      compare(fakeHost.closed, true)\n"
            "      fakeHost.closed = false\n"
            "      // Tab / Backtab / RTL / Escape\n"
            "      dash.switchTab(0, 0)\n"
            "      dash.forceActiveFocus()\n"
            "      keyClick(Qt.Key_Tab)\n"
            "      compare(dash.actionFocus, 0)\n"
            "      keyClick(Qt.Key_Tab, Qt.ShiftModifier)\n"
            "      verify(dash.actionFocus >= 0)\n"
            "      Util.rtlMode = true\n"
            "      keyClick(Qt.Key_Left)\n"
            "      Util.rtlMode = false\n"
            "      keyClick(Qt.Key_Escape)\n"
            "      compare(fakeHost.closed, true)\n"
            "    }\n"
            "  }\n"
            "}\n"
        )
        p = subprocess.run(
            [str(QMLTESTRUNNER), "-input", str(qml_dir / "tst_dashboard.qml"), "-import", str(qml_dir)],
            cwd=qml_dir,
            env=headless_qt_env(self.home),
            stdin=subprocess.DEVNULL,
            text=True,
            capture_output=True,
            timeout=25,
            check=False,
        )
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("0 failed, 0 skipped", p.stdout + p.stderr)

    @unittest.skipUnless(shutil.which("quickshell"), "quickshell is needed for real FileView check")
    def test_real_quickshell_fileview_preload_false_atomic_replacement(self):
        with tempfile.TemporaryDirectory() as d:
            tmp_dir = Path(d)
            target = tmp_dir / "status.json"
            target.write_text('{"files":[]}\n')
            qml = tmp_dir / "shell.qml"
            qml.write_text(
                "import QtQuick\n"
                "import Quickshell\n"
                "import Quickshell.Io\n"
                "ShellRoot {\n"
                "  FileView {\n"
                f"    path: {str(target)!r}\n"
                "    preload: false\n"
                "    watchChanges: true\n"
                "    printErrors: false\n"
                "    onFileChanged: {\n"
                "      console.log('QS_FILEVIEW_ATOMIC_OK')\n"
                "      Qt.quit()\n"
                "    }\n"
                "  }\n"
                "  Timer {\n"
                "    interval: 2500; running: true\n"
                "    onTriggered: { console.log('QS_FILEVIEW_TIMEOUT'); Qt.quit() }\n"
                "  }\n"
                "}\n"
            )
            runtime_dir = tmp_dir / "runtime"
            runtime_dir.mkdir(mode=0o700)
            proc = subprocess.Popen(
                ["quickshell", "-n", "-p", str(qml)],
                env=headless_qt_env(tmp_dir, runtime_dir=runtime_dir),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                start_new_session=True,
            )
            try:
                time.sleep(0.4)
                tmp_file = tmp_dir / "status.json.tmp"
                tmp_file.write_text('{"files":[{"name":".config/x"}]}\n')
                os.replace(tmp_file, target)
                out, _ = proc.communicate(timeout=8)
            finally:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                if proc.stdout is not None and not proc.stdout.closed:
                    proc.stdout.close()
                if proc.poll() is None:
                    proc.wait(timeout=2)
            self.assertEqual(proc.returncode, 0, out)
            self.assertIn("QS_FILEVIEW_ATOMIC_OK", out)

    def run_qml_case(self, qml_dir, filename, timeout=25):
        p = subprocess.run(
            [str(QMLTESTRUNNER), "-input", str(qml_dir / filename), "-import", str(qml_dir)],
            cwd=qml_dir,
            env=headless_qt_env(self.home),
            stdin=subprocess.DEVNULL,
            text=True,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("0 failed, 0 skipped", p.stdout + p.stderr)

    def test_status_reports_the_running_build(self):
        version = json.loads((ROOT / "manifest.json").read_text())["version"]
        self.assertEqual(self.cli("status")["omasync"]["version"], version)

    @unittest.skipUnless(QMLTESTRUNNER.is_file(), "qmltestrunner is needed for QML tests")
    def test_header_shows_version_or_development_branch(self):
        qml_dir = self.base / "qml_build_test"
        qml_dir.mkdir()
        _write_qml_stubs(qml_dir)
        (qml_dir / "tst_build.qml").write_text(
            r"""
import QtQuick
import QtTest
Item {
  width: 526; height: 484
  Omasync { id: plugin }
  QtObject {
    id: fakeStrings
    function t(k) { return k === "tip.buildBranch" ? "%1 %2" : k }
    function tn(k, n) { return k }
  }
  Dashboard { id: dash; anchors.fill: parent; host: plugin; strings: fakeStrings }
  TestCase {
    name: "BuildLabel"
    when: windowShown
    function find(o, match) {
      if (match(o)) return o
      const kids = o.children || []
      for (let i = 0; i < kids.length; i++) {
        const found = find(kids[i], match)
        if (found) return found
      }
      return null
    }
    function shown(o, text) { return find(o, i => i.text === text && i.visible) }
    function test_label() {
      const s = { ready: true, configured: true, branch: "main", files: [] }
      plugin.applySummary(Object.assign({ omasync: { version: "1.2.3", branch: "main" } }, s))
      verify(shown(dash, "v1.2.3"))
      plugin.applySummary(Object.assign({ omasync: { version: "1.2.3", branch: "" } }, s))
      verify(shown(dash, "v1.2.3"))
      plugin.applySummary(Object.assign({ omasync: { version: "1.2.3", branch: "feature/x" } }, s))
      verify(!shown(dash, "v1.2.3"))
      const label = shown(dash, "feature/x")
      verify(label)
      compare(label.tip, "1.2.3 feature/x")
      // A long name shrinks instead of widening the panel.
      const longName = "feature/" + "long-".repeat(40)
      const crowded = Object.assign({}, s, { branch: "dotfiles-" + longName, profile: longName, ahead: 200, behind: 80 })
      for (const branch of ["main", longName]) {
        plugin.applySummary(Object.assign({ omasync: { version: "1.2.3", branch: branch } }, crowded))
        tryVerify(() => {
          const refresh = find(dash, o => o.label === "tip.refresh")
          return refresh.width > 0 && refresh.mapToItem(dash, refresh.width, 0).x <= dash.width
        })
      }
      // Branch names can contain anything that looks like a placeholder.
      plugin.applySummary(Object.assign({ omasync: { version: "1.2.3", branch: "fix/%1" } }, s))
      compare(shown(dash, "fix/%1").tip, "1.2.3 fix/%1")
      plugin.applySummary(Object.assign({ omasync: { version: "1.2.3", branch: "feature/x" } }, s))
      // An error summary has no build, so the last one stays.
      plugin.applySummary({ files: [], error: "broken", statusError: true })
      verify(shown(dash, "feature/x"))
    }
  }
}
"""
        )
        self.run_qml_case(qml_dir, "tst_build.qml")

    @unittest.skipUnless(QMLTESTRUNNER.is_file(), "qmltestrunner is needed for QML tests")
    def test_app_row_badges_install_button_and_plain_text_markup(self):
        qml_dir = self.base / "qml_approw_test"
        qml_dir.mkdir()
        _write_qml_stubs(qml_dir)
        (qml_dir / "tst_approw.qml").write_text(
            r"""
import QtQuick
import QtTest
import qs.Commons
import "Actions.js" as Actions
import "components"
Item {
  id: root
  width: 500; height: 300
  property var entry: ({})
  QtObject {
    id: fakePanel
    property string query: ""
    property color warning: "#ccaa44"
    property color accent: "#4488ff"
    property color ink: "#ffffff"
    property var actionIcons: ({ install: "installIcon" })
    property var tr: ({
      "tip.install": "Install %1",
      "tip.unmanagedExtra": "Unmanaged extra",
      "tip.unmanagedUnsupported": "Unmanaged unsupported",
      "tip.manualInstall": "Manual install",
      "skipShort": "Skip",
      "installed": "Installed",
      "help.aur": "AUR help"
    })
    function t(k) { return tr[k] !== undefined ? tr[k] : "TR:" + k }
    function displayName(r) { return r.display_name || r.name }
    function appCategoryLabel(p) { return p ? p.join(" / ") : "" }
    function isAppDrifted(r) {
      return !!(r && (r.change || r.unmanaged || (r.desired === "install" && !r.installed) || (r.desired === "remove" && r.installed)))
    }
    function preference(r) {
      return r.desired === "install" ? "Keep installed" : r.desired === "remove" ? "Keep removed" : r.desired === "skip" ? "Skip install" : ""
    }
    function scopeLabel(s) { return s }
    function scopePath(s) { return "~/.config/omasync/config.toml" }
    function scopeFile(s) { return s === "local" ? "local.toml" : s === "shared" ? "config.toml" : s + ".toml" }
    function openRow(r) {}
    function terminal(args) {}
  }
  QtObject { id: fakeList; property var panel: fakePanel; property real width: 460 }
  AppRow { id: row; index: 0; modelData: root.entry; list: fakeList }
  TestCase {
    name: "AppRowTests"
    when: windowShown
    function walk(o, out) {
      if (!o) return
      out.push(o)
      var kids = o.children || []
      for (var i = 0; i < kids.length; i++) walk(kids[i], out)
    }
    function objects() { var out = []; walk(root, out); return out }
    function find(fn) {
      var os = objects()
      for (var i = 0; i < os.length; i++) if (fn(os[i])) return os[i]
      return null
    }
    function findAll(fn) {
      var os = objects(); var res = []
      for (var i = 0; i < os.length; i++) if (fn(os[i])) res.push(os[i])
      return res
    }
    function base(over) {
      var e = {
        name: "plugin:https://github.com/example/sample",
        display_name: "Sample",
        extra_id: "sample",
        app_type: "plugin",
        installed: true,
        supported: true,
        installer_kind: "plugin",
        category_path: ["plugins"],
        desired: "",
        preference_scope: "",
        preference_scopes: [],
        unmanaged: false,
        protected: false,
        source: "GitHub",
        version: ""
      }
      for (var k in over) e[k] = over[k]
      return e
    }
    function test_skip_badge_and_unmanaged_warning_glyph() {
      root.entry = base({desired: "skip", preference_scope: "shared", preference_scopes: ["shared"]})
      wait(20)
      var badge = find(function(o) { return o.text === "\u{F04AD}" })
      verify(!!badge, "skip badge missing")
      compare(badge.visible, true)
      compare(badge.font.pixelSize, Math.round(Style.font.icon * 1.35))
      var warn = find(function(o) { return o.text === "\u{F0026}" })
      verify(!!warn, "warning glyph missing")
      compare(warn.visible, false)
      root.entry = base({installed: true, unmanaged: true, supported: true})
      wait(20)
      warn = find(function(o) { return o.text === "\u{F0026}" })
      compare(warn.visible, true)
      compare(warn.tip, "Unmanaged extra")
      root.entry = base({installed: true, unmanaged: true, supported: false})
      wait(20)
      warn = find(function(o) { return o.text === "\u{F0026}" })
      compare(warn.visible, true)
      compare(warn.tip, "Unmanaged unsupported")
    }
    function test_quick_install_button_supported_and_unsupported() {
      root.entry = base({installed: false, supported: true, desired: ""})
      wait(20)
      var btn = find(function(o) { return o.iconText === "installIcon" })
      verify(!!btn, "install button missing")
      compare(btn.visible, true)
      root.entry = base({installed: false, supported: false, desired: ""})
      wait(20)
      btn = find(function(o) { return o.iconText === "installIcon" })
      compare(btn.visible, false)
      root.entry = base({installed: true, supported: true, desired: ""})
      wait(20)
      btn = find(function(o) { return o.iconText === "installIcon" })
      compare(btn.visible, false)
    }
    function test_markup_metadata_is_plain_text_and_tooltips_are_neutralized() {
      var markup = "<img src=\"https://example.invalid/x\">"
      var markup2 = "<img src=\"https://example.invalid/y\">"
      root.entry = base({
        installed: false,
        supported: true,
        desired: "",
        display_name: markup,
        extra_id: markup2
      })
      wait(20)
      var label = find(function(o) { return o.text === markup })
      verify(!!label, "display label missing")
      compare(label.textFormat, Text.PlainText)
      compare(label.text, markup)
      var btn = find(function(o) { return o.iconText === "installIcon" })
      verify(!!btn, "install button missing")
      verify(btn.tooltipText.indexOf("<") === -1, btn.tooltipText)
      verify(btn.tooltipText.indexOf("\u2039img") !== -1, btn.tooltipText)
      var tips = findAll(function(o) {
        return typeof o.text === "string" && o.text.indexOf("\u2039img src=") !== -1
      })
      verify(tips.length >= 1, "expected neutralized tip text")
      verify(tips[0].text.indexOf("<") === -1, tips[0].text)
    }
    function test_icons_alignment_aur_and_preference_tooltip() {
      compare(Actions.preferenceIcon("install"), "\u{F0403}")
      compare(Actions.preferenceIcon("remove"), "\u{F0404}")
      compare(Actions.preferenceIcon("skip"), "\u{F04AD}")
      compare(Actions.icons(false).forget, "\u{F073A}")
      compare(Actions.icons(false).keep, "\u{F0403}")
      compare(Actions.icons(false).save, "\u{F0403}")
      compare(Actions.icons(false).exclude, "\u{F0404}")
      compare(Actions.icons(false).skip, "\u{F04AD}")
      root.entry = base({
        installed: true,
        unmanaged: true,
        supported: true,
        stock_launcher: true,
        source: "AUR",
        desired: "install",
        preference_scope: "shared",
        preference_scopes: ["shared"]
      })
      wait(20)
      var warn = find(function(o) { return o.text === "\u{F0026}" })
      var aur = find(function(o) { return o.text === "\u{F303}" })
      var prefBadge = find(function(o) { return o.text === "\u{F0403}" })
      var stock = find(function(o) { return o.text === "\ue900" })
      verify(!!warn, "warning badge missing")
      verify(!!aur, "AUR badge missing")
      verify(!!prefBadge, "preference badge missing")
      verify(!!stock, "stock badge missing")
      compare(find(function(o) { return o.text === "AUR" }), null)
      compare(find(function(o) { return o.text === "\u{F0205}" }), null)
      var badges = [stock, warn, aur, prefBadge]
      for (var i = 0; i < badges.length; i++) {
        compare(badges[i].visible, true)
        compare(badges[i].width, row.badgeWidth)
        compare(badges[i].horizontalAlignment, Text.AlignHCenter)
        verify(badges[i].Accessible.name.length > 0, "missing accessible name")
      }
      compare(String(warn.color).toLowerCase(), "#ccaa44")
      compare(warn.tip, "Unmanaged extra")
      compare(String(aur.color).toLowerCase(), "#4488ff")
      compare(aur.tip, "AUR help")
      compare(aur.Accessible.name, "AUR help")
      compare(prefBadge.tip, "Keep installed · shared")
      verify(prefBadge.tip.indexOf("~/.config") === -1, prefBadge.tip)
      verify(prefBadge.tip.indexOf("/") === -1, prefBadge.tip)
      compare(prefBadge.Accessible.name, prefBadge.tip)
      var badgeRow = warn.parent
      var order = [warn, stock, aur, prefBadge].map(function(b) { return badgeRow.children.indexOf(b) })
      verify(order[0] < order[1] && order[1] < order[2] && order[2] < order[3], JSON.stringify(order))
      compare(warn.transform.length, 1)
      compare(warn.transform[0].x, -Style.space(2))
      compare(stock.font.family, "omarchy")
      compare(stock.font.pixelSize, Math.round(Style.font.icon * 0.85))
      compare(stock.transform.length, 1)
      compare(stock.transform[0].y, -Style.space(1))
      compare(aur.font.pixelSize, Math.round(Style.font.icon * 0.86))
      compare(prefBadge.font.pixelSize, Style.font.icon)
    }
  }
}
"""
        )
        self.run_qml_case(qml_dir, "tst_approw.qml")

    @unittest.skipUnless(QMLTESTRUNNER.is_file(), "qmltestrunner is needed for QML tests")
    def test_apps_view_actions_metadata_scope_notes_and_drift_lines(self):
        qml_dir = self.base / "qml_appsview_test"
        qml_dir.mkdir()
        _write_qml_stubs(qml_dir)
        (qml_dir / "tst_appsview.qml").write_text(
            r"""
import QtQuick
import QtTest
import "components"
import "views"
Item {
  id: root
  width: 500; height: 300
  QtObject {
    id: fakePanel
    property int tab: 1
    property string query: ""
    property string scope: "shared"
    property var appRows: []
    property bool busy: false
    property color ink: "#ffffff"
    property color accent: "#4488ff"
    property color warning: "#ccaa44"
    property var tr: ({
      "installed": "Installed",
      "absent": "Not installed",
      "activeTheme": "Active theme",
      "linkedCheckout": "Linked checkout",
      "expectedSlug": "expected folder: %1",
      "unsupportedRemote": "Unsupported remote",
      "labelStatus": "Status",
      "labelCategory": "Category",
      "labelType": "Type",
      "labelOpens": "Opens",
      "labelCommandFound": "Command found",
      "yes": "Yes",
      "no": "No",
      "launcherRemoveNote": "Removing this shortcut does not uninstall the app.",
      "appActions": "app actions",
      "launcherAdoptNote": "adopt note",
      "protectedLauncherNote": "protected launcher",
      "manualUninstallNote": "manual note",
      "labelTheme": "Theme",
      "labelPlugin": "Plugin",
      "labelRepository": "Repository",
      "labelPin": "Pinned",
      "labelSource": "Source",
      "labelSaved": "Saved",
      "unmanaged": "Unmanaged",
      "unmanagedExtraNote": "Unmanaged extra note",
      "unmanagedUnsupportedNote": "Unmanaged unsupported note",
      "tip.driftKeep": "Keep drift",
      "tip.driftExclude": "Exclude drift",
      "keep": "Keep installed",
      "exclude": "Keep removed",
      "skip": "Skip install",
      "alsoConfiguredIn": "Also configured in: %1",
      "clearRevealsInherited": "Clearing %1 reveals %2",
      "clearRevealsIgnored": "Clearing %1 will fall back to ignored in %2.",
      "category.themes": "Themes",
      "category.plugins": "Plugins",
      "app.theme": "Theme",
      "app.plugin": "Plugin",
      "appExtraActions": "extra actions",
      "unsupportedExtraNote": "unsupported note",
      "protectedExtraNote": "protected note",
      "emptyApps": "empty",
      "loading": "loading",
      "empty": "empty"
    })
    function t(k) { return tr[k] !== undefined ? tr[k] : k }
    function listOf(v) { return !v || typeof v === "string" ? [] : (Array.isArray(v) ? v : []) }
    function scopeLabel(s) { return s === "local" ? "This machine" : s === "shared" ? "All machines" : s }
    function appCategoryLabel(p) {
      return p && p.length ? (tr["category." + p.join(".")] || p[p.length - 1]) : ""
    }
    function appType(r) { return r.app_type ? (tr["app." + r.app_type] || r.app_type) : "" }
    function preference(r) {
      return r.desired === "install" ? tr.keep : r.desired === "remove" ? tr.exclude : r.desired === "skip" ? tr.skip : ""
    }
    function isAppDrifted(r) {
      return !!(r && (r.change || r.unmanaged || (r.desired === "install" && !r.installed) || (r.desired === "remove" && r.installed)))
    }
    function openRow(r) {}
  }
  AppsView { id: apps; panel: fakePanel }
  TestCase {
    name: "AppsViewTests"
    when: windowShown
    function base(over) {
      var e = {
        name: "plugin:https://github.com/example/sample",
        display_name: "Sample",
        extra_id: "sample",
        app_type: "plugin",
        installed: true,
        supported: true,
        installer_kind: "plugin",
        category_path: ["plugins"],
        desired: "",
        preference_scope: "",
        preference_scopes: [],
        unmanaged: false,
        protected: false,
        removable: true,
        linked: false,
        active_theme: false,
        source: "GitHub",
        url: "https://github.com/example/sample",
        spec: "https://github.com/example/sample",
        pin: "",
        expected_slug: "",
        version: "",
        description: "",
        note: "",
        remove_reason: ""
      }
      for (var k in over) e[k] = over[k]
      return e
    }
    function test_app_actions_supported_unsupported_active_linked_protected() {
      var pinned = base({app_type:"web", name:"launcher:Demo", custom:true, desired:"install",
        preference_scope:"local", preference_scopes:["shared","local"], preference_actions:{shared:"remove",local:"install"}})
      compare(apps.appActions(pinned, "local"), ["remove","forget","exclude"])
      compare(apps.appActions(pinned, "shared"), ["remove","keep","forget"])
      compare(apps.appActions(pinned, "desktop"), ["remove","keep","exclude"])
      compare(apps.appActions(base({}), "shared"), ["remove", "keep", "skip"])
      compare(apps.appActions(base({installed: false}), "shared"), ["install", "keep", "skip"])
      compare(
        apps.appActions(base({installed: false, desired: "install", preference_scope: "shared", preference_scopes: ["shared"]}), "shared"),
        ["install", "forget", "skip"]
      )
      compare(
        apps.appActions(base({installed: true, desired: "install", preference_scope: "shared", preference_scopes: ["shared"]}), "local"),
        ["remove", "keep", "skip"]
      )
      compare(apps.appActions(base({app_type: "theme", active_theme: true, removable: false}), "shared"), ["keep", "skip"])
      compare(apps.appActions(base({linked: true, removable: false}), "shared"), ["keep", "skip"])
      compare(apps.appActions(base({protected: true, removable: true}), "shared"), ["keep", "skip"])
      compare(apps.appActions(base({supported: false, removable: true}), "shared"), ["remove"])
      compare(
        apps.appActions(base({supported: false, removable: true, desired: "install", preference_scope: "shared", preference_scopes: ["shared"]}), "shared"),
        ["remove", "forget"]
      )
      compare(apps.appActions(base({supported: false, removable: false}), "shared"), [])
      compare(
        apps.appActions(base({app_type: "theme", supported: false, removable: false, desired: "skip", preference_scope: "local", preference_scopes: ["local"]}), "local"),
        ["forget"]
      )
    }
    function test_metadata_scope_notes_and_drift_line() {
      var pin = "a".repeat(40)
      var theme = base({
        app_type: "theme",
        installed: true,
        version: "1.2.3",
        active_theme: true,
        category_path: ["themes"],
        extra_id: "aurora",
        expected_slug: "aurora",
        pin: pin,
        source: "GitHub",
        url: "https://github.com/example/omarchy-aurora-theme",
        desired: "install",
        preference_scope: "shared",
        preference_scopes: ["shared"]
      })
      var rows = apps.metadataRows(theme)
      var byLabel = {}
      for (var i = 0; i < rows.length; i++) byLabel[rows[i].label] = rows[i].value
      compare(byLabel["Status:"], "Installed (1.2.3) · Active theme")
      compare(byLabel["Category:"], "Themes")
      compare(byLabel["Type:"], "Theme")
      compare(byLabel["Theme:"], "aurora")
      compare(byLabel["Repository:"], "https://github.com/example/omarchy-aurora-theme")
      compare(byLabel["Pinned:"], "a".repeat(12))
      compare(byLabel["Source:"], "GitHub")
      compare(byLabel["Saved:"], "\u{F0403} Keep installed (All machines)")

      var plugin = base({
        app_type: "plugin",
        installed: false,
        display_name: "Sample",
        extra_id: "sample",
        source: "GitHub",
        url: "",
        supported: false
      })
      var pRows = apps.metadataRows(plugin)
      var pBy = {}
      for (var j = 0; j < pRows.length; j++) pBy[pRows[j].label] = pRows[j].value
      compare(pBy["Status:"], "Not installed")
      compare(pBy["Plugin:"], "sample")
      compare(pBy["Type:"], "Plugin")
      compare(pBy["Repository:"], "Unsupported remote")

      var mismatch = base({app_type: "theme", installed: true, extra_id: "folder", expected_slug: "aurora"})
      var mRows = apps.metadataRows(mismatch)
      var mBy = {}
      for (var k = 0; k < mRows.length; k++) mBy[mRows[k].label] = mRows[k].value
      compare(mBy["Theme:"], "folder (expected folder: aurora)")

      fakePanel.scope = "shared"
      var scoped = base({
        desired: "install",
        preference_scope: "shared",
        preference_scopes: ["shared", "desktop"],
        inherited_scope: "desktop",
        inherited_action: "install"
      })
      compare(apps.scopeNotes(scoped), "Also configured in: desktop\nClearing All machines reveals desktop")
      var ignored = base({
        desired: "install",
        preference_scope: "shared",
        preference_scopes: ["shared"],
        inherited_scope: "local",
        inherited_action: "ignore"
      })
      compare(apps.scopeNotes(ignored), "Clearing All machines will fall back to ignored in This machine.")
      compare(apps.scopeNotes(base({})), "")

      compare(apps.driftLine(base({change: "ahead of pin"})), "\u{F0026}  ahead of pin")
      compare(apps.driftLine(base({unmanaged: true, supported: true})), "\u{F0026}  Unmanaged extra note")
      compare(apps.driftLine(base({unmanaged: true, supported: false})), "\u{F0026}  Unmanaged unsupported note")
      compare(apps.driftLine(base({installed: false, desired: "install"})), "\u{F0026}  Keep drift")
      compare(apps.driftLine(base({installed: true, desired: "skip"})), "")
      compare(apps.driftLine(base({installed: true})), "")
    }
    function test_launcher_detail_rows_and_remove_note() {
      function rowMap(r) {
        var out = {}
        var rows = apps.metadataRows(r)
        for (var i = 0; i < rows.length; i++) out[rows[i].label] = rows[i].value
        return out
      }
      var system = base({
        name: "launcher:Foot",
        display_name: "Foot",
        category_path: ["launchers", "system"],
        app_type: "native",
        installed: true,
        default: true,
        stock_launcher: true,
        custom: false,
        launch_target: "foot",
        launch_found: true
      })
      var sm = rowMap(system)
      compare(sm["Opens:"], "foot")
      compare(sm["Command found:"], "Yes")
      compare(apps.footer(system).indexOf("Removing this shortcut does not uninstall the app."), 0)

      var tui = base({
        name: "launcher:Monitor",
        display_name: "Monitor",
        category_path: ["launchers", "tui"],
        app_type: "tui",
        installed: true,
        custom: true,
        launch_target: "htop",
        launch_found: false
      })
      var tm = rowMap(tui)
      compare(tm["Opens:"], "htop")
      compare(tm["Command found:"], "No")
      compare(apps.footer(tui).indexOf("Removing this shortcut does not uninstall the app."), 0)
      compare(apps.footer(Object.assign({}, tui, {change: "Target differs"})).indexOf("Removing this shortcut does not uninstall the app."), -1)

      var web = base({
        name: "launcher:Docs",
        display_name: "Docs",
        category_path: ["launchers", "web"],
        app_type: "web",
        installed: true,
        default: true,
        launch_target: "https://docs.example/"
      })
      var wm = rowMap(web)
      compare(wm["Opens:"], "https://docs.example/")
      compare(wm["Command found:"], undefined)
      compare(apps.description(Object.assign({}, web, {description: "https://docs.example/?key=secret"})), "")
      compare(apps.description(Object.assign({}, web, {launch_target: "", description: "https://docs.example/?key=secret"})), "")
      compare(apps.footer(web).indexOf("Removing this shortcut does not uninstall the app."), -1)

      var absentSystem = base({
        name: "launcher:Foot",
        category_path: ["launchers", "system"],
        app_type: "native",
        installed: false,
        default: true,
        stock_launcher: true,
        launch_target: "foot",
        launch_found: true
      })
      compare(apps.footer(absentSystem).indexOf("Removing this shortcut does not uninstall the app."), -1)

      var unclear = base({
        name: "launcher:Broken",
        category_path: ["launchers", "system"],
        app_type: "native",
        installed: true,
        default: true,
        stock_launcher: true
      })
      var um = rowMap(unclear)
      compare(um["Opens:"], undefined)
      compare(um["Command found:"], undefined)
    }
  }
}
"""
        )
        self.run_qml_case(qml_dir, "tst_appsview.qml")

    @unittest.skipUnless(QMLTESTRUNNER.is_file(), "qmltestrunner is needed for QML tests")
    def test_help_view_icon_glyphs_and_aur_accessibility(self):
        qml_dir = self.base / "qml_helpview_test"
        qml_dir.mkdir()
        _write_qml_stubs(qml_dir)
        (qml_dir / "tst_helpview.qml").write_text(
            r"""
import QtQuick
import QtTest
import "views"
Item {
  id: root
  width: 500; height: 600
  QtObject {
    id: fakePanel
    property string tabName: "apps"
    property color accent: "#4488ff"
    property color ink: "#ffffff"
    property var actionIcons: ({ back: "backIcon" })
    property var host: ({ glyphs: ({}) })
    property var tr: ({ "help.aur": "AUR help" })
    function t(k) { return tr[k] !== undefined ? tr[k] : "TR:" + k }
    function toggleHelp() {}
  }
  HelpView { id: help; panel: fakePanel; width: 500; height: 600 }
  TestCase {
    name: "HelpViewTests"
    when: windowShown
    function walk(o, out) {
      if (!o) return
      out.push(o)
      var kids = o.children || []
      for (var i = 0; i < kids.length; i++) walk(kids[i], out)
    }
    function objects() { var out = []; walk(root, out); return out }
    function find(fn) {
      var os = objects()
      for (var i = 0; i < os.length; i++) if (fn(os[i])) return os[i]
      return null
    }
    function test_help_icons() {
      compare(help.termLabel("aur"), "\u{F303}")
      compare(help.termTip("aur"), "AUR help")
      compare(String(help.termColor("aur")).toLowerCase(), "#4488ff")
      compare(help.termTip("keep"), "")
      compare(help.termLabel("keep"), "\u{F0403}  TR:keep")
      compare(help.termLabel("save"), "\u{F0403}  TR:save")
      compare(help.termLabel("exclude"), "\u{F0404}  TR:exclude")
      compare(help.termLabel("skip"), "\u{F04AD}  TR:skip")
      compare(help.termLabel("forget"), "\u{F073A}  TR:forget")
      compare(help.termLabel("drift"), "\u{F0026}  TR:drift")
      compare(help.termLabel("unmanaged"), "\u{F0026}  TR:unmanaged")
      wait(20)
      var aur = find(function(o) { return o.text === "\u{F303}" })
      verify(!!aur, "AUR help term missing")
      compare(String(aur.color).toLowerCase(), "#4488ff")
      compare(aur.tip, "AUR help")
      compare(aur.Accessible.name, "AUR help")
      compare(find(function(o) { return o.text === "TR:aur" }), null)
    }
  }
}
"""
        )
        self.run_qml_case(qml_dir, "tst_helpview.qml")

    @unittest.skipUnless(QMLTESTRUNNER.is_file(), "qmltestrunner is needed for QML tests")
    def test_dashboard_scope_row_skip_action_and_divider(self):
        qml_dir = self.base / "qml_dashboard_extras_test"
        qml_dir.mkdir()
        _write_qml_stubs(qml_dir)
        (qml_dir / "tst_dashboard_extras.qml").write_text(
            r"""
import QtQuick
import QtTest
import Quickshell
import Quickshell.Io
import qs.Commons
Item {
  width: 526; height: 484
  QtObject {
    id: fakeHost
    property string executable: "/fake/omasync"
    property bool fetching: false
    property int refreshCount: 0
    property bool closed: false
    signal summaryAboutToChange()
    property var summary: ({
      ready: true, configured: true, branch: "main", upstream: "origin/main",
      profile: "shared", ahead: 0, behind: 0, checked: 1700000000,
      files: []
    })
    function applySummary(next) { summaryAboutToChange(); summary = next }
    function refresh() { refreshCount += 1 }
    function close() { closed = true }
  }
  QtObject {
    id: fakeStrings
    property var tr: ({
      "scope": "Applies to",
      "sharedScope": "All machines",
      "localScope": "This machine",
      "keep": "Keep installed",
      "exclude": "Keep removed",
      "skip": "Skip install",
      "skipShort": "Skip",
      "remove": "Uninstall",
      "install": "Install",
      "back": "Back",
      "forget": "Clear preference",
      "clearPreference": "Clear %1",
      "tip.keep": "Include",
      "tip.exclude": "Offer remove",
      "tip.skip": "Skip note",
      "help.skip": "Skip help",
      "helpTitle": "%1 help",
      "loading": "Working",
      "hint": "Hint",
      "keys": "Keys",
      "actionKeys": "Actions",
      "filterHint": "Filter",
      "reviewKeys": "Review",
      "reviewCancel": "Cancel",
      "emptyApps": "Empty",
      "noMatchingApps": "No match",
      "app.plugin": "Plugin",
      "app.theme": "Theme",
      "labelStatus": "Status",
      "labelCategory": "Category",
      "labelType": "Type",
      "labelPlugin": "Plugin",
      "labelTheme": "Theme",
      "labelRepository": "Repository",
      "labelPin": "Pinned",
      "labelSource": "Source",
      "labelSaved": "Saved",
      "unsupportedRemote": "Unsupported",
      "unmanaged": "Unmanaged",
      "unmanagedExtraNote": "Unmanaged note",
      "unsupportedExtraNote": "Unsupported note",
      "appExtraActions": "Extra actions",
      "installed": "Installed"
    })
    function t(k) { return tr[k] !== undefined ? tr[k] : "TR:" + k }
    function tn(k, n) { return "TR:" + k + ":" + n + ":%1" }
  }
  Dashboard {
    id: dash
    anchors.fill: parent
    host: fakeHost
    strings: fakeStrings
  }
  TestCase {
    name: "DashboardExtrasTests"
    when: windowShown
    function walk(o, out) {
      if (!o) return
      out.push(o)
      var kids = o.children || []
      for (var i = 0; i < kids.length; i++) walk(kids[i], out)
    }
    function objects() { var out = []; walk(dash, out); return out }
    function find(fn) {
      var os = objects()
      for (var i = 0; i < os.length; i++) if (fn(os[i])) return os[i]
      return null
    }
    function findAll(fn) {
      var os = objects(); var res = []
      for (var i = 0; i < os.length; i++) if (fn(os[i])) res.push(os[i])
      return res
    }
    function base(over) {
      var e = {
        name: "plugin:https://github.com/example/sample",
        display_name: "Sample",
        extra_id: "sample",
        app_type: "plugin",
        installed: true,
        supported: true,
        installer_kind: "plugin",
        category_path: ["plugins"],
        desired: "",
        preference_scope: "",
        preference_scopes: [],
        unmanaged: true,
        protected: false,
        removable: true,
        linked: false,
        active_theme: false,
        source: "GitHub",
        url: "https://github.com/example/sample",
        spec: "https://github.com/example/sample",
        pin: "",
        expected_slug: "",
        version: "",
        description: "",
        note: "",
        remove_reason: ""
      }
      for (var k in over) e[k] = over[k]
      return e
    }
    function openItem(e) {
      dash.tab = 2
      dash.item = e
      dash.scope = "shared"
      dash.problem = ""
      dash.detail = ""
      dash.pending = null
      dash.composing = false
      dash.appPath = []
      wait(20)
    }
    function scopeRowObj() {
      var label = find(function(o) { return o.text === "Applies to:" })
      verify(!!label, "scope label missing")
      return label.parent
    }
    function test_scope_row_hidden_for_unsupported_extras() {
      openItem(base({supported: false, app_type: "plugin"}))
      compare(scopeRowObj().visible, false)
      openItem(base({supported: false, app_type: "theme", name: "theme:unsupported:forest", extra_id: "forest"}))
      compare(scopeRowObj().visible, false)
      openItem(base({supported: true, app_type: "plugin"}))
      compare(scopeRowObj().visible, true)
    }
    function test_skip_action_and_action_row_divider() {
      openItem(base({supported: true}))
      compare(dash.actions, ["back", "remove", "keep", "skip"])
      dash.action("skip")
      verify(!!dash.pending, "pending missing")
      compare(dash.pending.args, ["--yes", "apps", "remember", "plugin:https://github.com/example/sample", "skip", "shared"])
      compare(dash.pending.description, "apps remember plugin:https://github.com/example/sample skip shared")
      dash.pending = null
      wait(20)
      var rows = findAll(function(o) { return typeof o.showDivider === "boolean" })
      verify(rows.length >= 4, JSON.stringify(rows.length))
      var byData = {}
      for (var i = 0; i < rows.length; i++) byData[rows[i].modelData] = rows[i].showDivider
      compare(byData["back"], false)
      compare(byData["remove"], false)
      compare(byData["keep"], true)
      compare(byData["skip"], false)
      openItem(base({installed: false, supported: true, desired: ""}))
      compare(dash.actions, ["back", "install", "keep", "skip"])
      wait(20)
      rows = findAll(function(o) { return typeof o.showDivider === "boolean" })
      byData = {}
      for (var j = 0; j < rows.length; j++) byData[rows[j].modelData] = rows[j].showDivider
      compare(byData["install"], false)
      compare(byData["keep"], true)
      compare(byData["skip"], false)
    }
    function test_extra_remember_preserves_exact_url_casing() {
      var row = base({
        app_type: "theme",
        installer_kind: "theme",
        category_path: ["themes"],
        name: "theme:https://github.com/example/omarchy-rose-theme",
        url: "https://github.com/Example/Omarchy-Rose-Theme",
        spec: "https://github.com/Example/Omarchy-Rose-Theme",
        extra_id: "omarchy-rose-theme",
        display_name: "Omarchy Rose Theme",
        installed: true,
        supported: true,
        unmanaged: true,
        desired: "skip",
        preference_scope: "shared",
        preference_scopes: ["shared"]
      })
      var expectedTarget = "theme:https://github.com/Example/Omarchy-Rose-Theme"
      var cases = [["keep", "install"], ["skip", "skip"], ["forget", "forget"]]
      for (var i = 0; i < cases.length; i++) {
        var actionName = cases[i][0]
        row = Object.assign({}, row, {desired: actionName === "skip" ? "install" : "skip"})
        openItem(row)
        compare(dash.actions.indexOf(row.desired === "install" ? "keep" : "skip"), -1)
        verify(dash.actions.indexOf(actionName) >= 0, "action missing: " + actionName)
        dash.action(actionName)
        verify(!!dash.pending, "pending missing for " + actionName)
        compare(dash.pending.args, ["--yes", "apps", "remember", expectedTarget, cases[i][1], "shared"])
        verify(dash.pending.description.indexOf(expectedTarget) >= 0, dash.pending.description)
        dash.pending = null
        wait(20)
      }
    }
    function test_clear_preference_action_reuses_preference_icon_and_urgent_color() {
      openItem(base({
        desired: "install",
        preference_scope: "shared",
        preference_scopes: ["shared"]
      }))
      verify(dash.actions.indexOf("forget") >= 0, JSON.stringify(dash.actions))
      compare(dash.actionIcon("forget"), "\u{F0403}")
      compare(dash.actionTip("forget"), "Clear Keep installed")
      wait(20)
      var button = find(function(o) {
        return o.icon === "\u{F0403}" && o.label === "Clear preference"
      })
      verify(!!button, "clear preference button missing")
      compare(button.tip, "Clear Keep installed")
      verify(button.tip.charAt(button.tip.length - 1) !== ".", button.tip)
      compare(String(button.iconColor).toLowerCase(), "#dd4444")
    }
  }
}
"""
        )
        self.run_qml_case(qml_dir, "tst_dashboard_extras.qml")

    def test_i18n_keys_exist_for_help_apps_and_dashboard(self):
        en = json.loads((ROOT / "i18n/en.json").read_text())

        def literal_keys_in_calls(source):
            keys = []
            n = len(source)
            pattern = re.compile(r"\b(?:t|tr|tn|count)\s*\(")
            for match in pattern.finditer(source):
                if "function " in source[max(0, match.start() - 14) : match.start()]:
                    continue
                start = match.end() - 1
                depth = 0
                j = start
                in_str = None
                esc = False
                while j < n:
                    ch = source[j]
                    if in_str:
                        if esc:
                            esc = False
                        elif ch == "\\":
                            esc = True
                        elif ch == in_str:
                            in_str = None
                    else:
                        if ch in ('"', "'"):
                            in_str = ch
                        elif ch == "(":
                            depth += 1
                        elif ch == ")":
                            depth -= 1
                            if depth == 0:
                                break
                    j += 1
                arg = source[start + 1 : j]
                for lit in re.finditer(r'"((?:[^"\\]|\\.)*)"', arg):
                    pre = arg[: lit.start()]
                    post = arg[lit.end() :]
                    if re.search(r"[=!]==?\s*$", pre) or re.match(r"^\s*[=!]==?", post):
                        continue
                    keys.append(lit.group(1))
            return keys

        for rel in (
            "views/HelpView.qml",
            "views/AppsView.qml",
            "components/AppRow.qml",
            "AppGroups.js",
            "Dashboard.qml",
        ):
            source = (ROOT / rel).read_text()
            for key in literal_keys_in_calls(source):
                if not key or len(key) == 1:
                    continue
                if key.endswith(".") or key in (
                    "app.",
                    "tip.",
                    "help.",
                    "key.",
                    "shortcut.",
                    "category.",
                    "legend.",
                    "file.",
                ):
                    continue
                if re.fullmatch(r"[A-Za-z][A-Za-z0-9_.+-]*", key):
                    with self.subTest(file=rel, key=key):
                        self.assertIn(key, en)
                        self.assertTrue(en[key])

        help_qml = (ROOT / "views/HelpView.qml").read_text()
        sections_block = help_qml.split("readonly property var sections:", 1)[1].split(
            "readonly property var shortcuts:", 1
        )[0]
        tip_list = {
            "ownerOnly",
            "user",
            "defaults",
            "catalog",
            "all",
            "launchers",
            "plugins",
            "themes",
            "changed",
            "tracked",
            "untracked",
            "ignored",
            "keep",
            "exclude",
            "skip",
        }
        for body in re.findall(r"\[([^\[\]]+)\]", sections_block):
            items = re.findall(r'"([^"]+)"', body)
            self.assertTrue(items)
            with self.subTest(helpSectionTitle=items[0]):
                self.assertIn(items[0], en)
            for term in items[1:]:
                with self.subTest(helpTerm=term):
                    if len(term) == 1:
                        key = "tip.conflict" if term == "U" else "file." + term
                        self.assertIn(key, en)
                        continue
                    self.assertIn(term, en)
                    meaning = "tip." + term if term in tip_list else "help." + term.removeprefix("app.")
                    if term.startswith("history."):
                        meaning = term.removesuffix("Short")
                    self.assertIn(meaning, en)
                    self.assertTrue(en[meaning])
        shortcuts_block = help_qml.split("readonly property var shortcuts:", 1)[1].split(
            "readonly property var folderGlyphs:", 1
        )[0]
        shortcut_names = {"navigate", "actions", "refresh", "back"}
        for _name, body in re.findall(r"(\w+):\s*\[(.*?)\]", shortcuts_block, re.DOTALL):
            shortcut_names.update(re.findall(r'"([^"]+)"', body))
        for name in sorted(shortcut_names):
            with self.subTest(shortcut=name):
                self.assertIn("key." + name, en)
                self.assertIn("shortcut." + name, en)
        for key in (
            "files",
            "apps",
            "extras",
            "launchers",
            "plugins",
            "themes",
            "history",
            "settings",
            "helpTitle",
            "helpKeys",
            "shortcuts",
            "icons",
            "back",
        ):
            self.assertIn(key, en)
        for key, value in en.items():
            if key.startswith("tip.") and isinstance(value, str):
                with self.subTest(tooltip=key):
                    self.assertFalse(value.rstrip().endswith("."), value)
        for legend in ("clean", "dirty", "ahead", "behind", "diverged", "error", "busy", "setup"):
            self.assertIn("legend." + legend, en)
        for app_type in ("native", "web", "tui", "cli", "system", "plugin", "theme", "unknown"):
            self.assertIn("app." + app_type, en)
            self.assertIn("help." + app_type, en)
        for category in (
            "desktop",
            "launchers",
            "launchers.system",
            "launchers.web",
            "launchers.tui",
            "browser",
            "service",
            "editor",
            "terminal",
            "ai",
            "ai.desktop",
            "ai.cli",
            "dictation",
            "development",
            "cli",
            "tui",
            "gaming",
            "plugins",
            "themes",
            "system",
            "system.core",
            "system.appearance",
            "system.libraries",
            "other",
        ):
            self.assertIn("category." + category, en)
        for tip in (
            "keep",
            "exclude",
            "skip",
            "groupChanges",
            "exitGrouping",
            "groupNeedTwo",
            "skipGroup",
            "notSent.binary",
            "notSent.sensitive",
            "notSent.partial",
            "groupRow",
            "groupRowSubject",
            "groupRowUngrouped",
        ):
            self.assertIn("tip." + tip, en)
        for key in (
            "groupChanges",
            "exitGrouping",
            "cancelGeneration",
            "grouping",
            "groupStep",
            "groupStepUngrouped",
            "groupRowUngrouped",
            "skipGroup",
            "groupNeedTwo",
            "groupNotSent",
            "notSentBadge",
            "notSent.binary",
            "notSent.sensitive",
            "notSent.partial",
            "groupStaleEdit",
            "groupPreviewStale",
            "reviewExitGrouping",
            "help.groupChanges",
            "help.skipGroup",
            "key.group",
            "shortcut.group",
        ):
            self.assertIn(key, en)
        self.assertIn("filterHintExtras", en)
        self.assertIn("key.filtersExtras", en)
        dashboard_qml = (ROOT / "Dashboard.qml").read_text()
        self.assertIn('page.t("tip.scopePath").arg(page.scopeFile(modelData))', dashboard_qml)
        settings_qml = (ROOT / "views/SettingsView.qml").read_text()
        self.assertIn("row.panel.scopePath(row.entry.name)", settings_qml)

    @unittest.skipUnless(QMLTESTRUNNER.is_file(), "qmltestrunner is needed for QML tests")
    def test_checkpoint_grouping_stepping_skip_stale_and_modal_recovery(self):
        qml_dir = self.base / "qml_group_test"
        qml_dir.mkdir()
        _write_qml_stubs(qml_dir)
        (qml_dir / "tst_group.qml").write_text(
            "import QtQuick\n"
            "import QtTest\n"
            "import Quickshell.Io\n"
            "import '.'\n"
            "Item {\n"
            "  width: 526; height: 484\n"
            "  QtObject {\n"
            "    id: fakeHost\n"
            "    property string executable: '/fake/omasync'\n"
            "    property var summary: ({\n"
            "      ready: true,\n"
            "      configured: true,\n"
            "      branch: 'main',\n"
            "      upstream: 'origin/main',\n"
            "      ahead: 0,\n"
            "      behind: 0,\n"
            "      profile: 'desktop',\n"
            "      files: [\n"
            "        { name: '.config/hypr/bindings.lua', code: ' M' },\n"
            "        { name: '.config/nvim/init.lua', code: ' M' },\n"
            "        { name: '.config/waybar/style.css', code: ' M' },\n"
            "        { name: '.config/app/icon.bin', code: 'A ' }\n"
            "      ]\n"
            "    })\n"
            "    property var build: ({ version: '0.19.0', branch: 'feat/grouped-checkpoints' })\n"
            "    property bool fetching: false\n"
            "    property var glyphs: ({ clean: 'C', dirty: 'D' })\n"
            "    signal summaryAboutToChange()\n"
            "    function refresh() {}\n"
            "    function close() {}\n"
            "  }\n"
            "  property var fakeStrings: ({\n"
            "    t: function(k) {\n"
            "      if (k === 'groupStep') return 'Group %1 of %2'\n"
            "      if (k === 'groupStepUngrouped') return 'Group %1 of %2 · Ungrouped'\n"
            "      if (k === 'groupRowUngrouped') return '%1 · Ungrouped'\n"
            "      if (k === 'notSentBadge') return 'Not sent · %1'\n"
            "      if (k === 'notSent.binary') return 'binary'\n"
            "      if (k === 'notSent.sensitive') return 'sensitive'\n"
            "      if (k === 'notSent.partial') return 'partial'\n"
            "      if (k === 'ownerOnly') return '0600'\n"
            "      if (k === 'tip.groupRowSubject') return 'Group %1: %2'\n"
            "      if (k === 'tip.groupRow') return 'Group %1'\n"
            "      if (k === 'tip.groupRowUngrouped') return 'Group %1 (ungrouped)'\n"
            "      if (k === 'ofSelected') return '%1 of %2 selected'\n"
            "      return 'TR:' + k\n"
            "    },\n"
            "    tn: function(k, n) { return 'TN:' + k + ':' + n + ':%1' }\n"
            "  })\n"
            "  Dashboard {\n"
            "    id: dash\n"
            "    anchors.fill: parent\n"
            "    host: fakeHost\n"
            "    strings: fakeStrings\n"
            "  }\n"
            "  function findByProp(root, fn) {\n"
            "    if (!root) return null\n"
            "    if (fn(root)) return root\n"
            "    const kids = root.children || []\n"
            "    for (let i = 0; i < kids.length; i++) {\n"
            "      const hit = findByProp(kids[i], fn)\n"
            "      if (hit) return hit\n"
            "    }\n"
            "    return null\n"
            "  }\n"
            "  TestCase {\n"
            "    name: 'GroupedCheckpointTests'\n"
            "    when: windowShown\n"
            "    function test_group_step_skip_stale_and_warning_modal() {\n"
            "      MockBus.reset()\n"
            "      dash.action('commit')\n"
            "      compare(dash.composing, true)\n"
            "      const review = findByProp(dash, function(o) { return typeof o.group === 'function' && typeof o.skipGroup === 'function' })\n"
            "      verify(!!review, 'CheckpointView not found')\n"
            "      // Only 1 staged file is auto-selected initially, so canGroup is false until >= 2 files are selected.\n"
            "      compare(review.picked.length, 1)\n"
            "      compare(review.canGroup, false)\n"
            "      review.toggleAll()\n"
            "      compare(review.picked.length, 4)\n"
            "      compare(review.canGroup, true)\n"
            "      compare(dash.actions, ['cancel', 'confirm', 'publish'])\n"
            "\n"
            "      // Trigger grouping.\n"
            "      review.group()\n"
            "      compare(MockBus.procs.length, 1)\n"
            "      const gp = MockBus.procs[0]\n"
            "      verify(gp.command.indexOf('suggest') >= 0)\n"
            "      verify(gp.command.indexOf('--groups') >= 0)\n"
            "      const plan = {\n"
            "        groups: [\n"
            "          { subject: 'Update waybar margin', files: ['.config/waybar/style.css'] },\n"
            "          { subject: 'Update Hyprland bindings', files: ['.config/hypr/bindings.lua'] },\n"
            "          { subject: 'Update Neovim config', files: ['.config/nvim/init.lua'] }\n"
            "        ],\n"
            "        not_sent: [{ path: '.config/app/icon.bin', reason: 'binary' }],\n"
            "        digests: {\n"
            "          '.config/waybar/style.css': '100644:aaa',\n"
            "          '.config/hypr/bindings.lua': '100644:bbb',\n"
            "          '.config/nvim/init.lua': '100644:ccc'\n"
            "        },\n"
            "        model: 'opencode/deepseek-v4.1-flash-free'\n"
            "      }\n"
            "      gp.emitStdout(JSON.stringify({ v: 1, ok: true, data: plan, truncated: false }))\n"
            "      gp.finish(0)\n"
            "      compare(review.groupingActive, true)\n"
            "      compare(review.groupStepNumber, 1)\n"
            "      compare(review.groupStepTotal, 3)\n"
            "      compare(review.picked, ['.config/waybar/style.css'])\n"
            "      compare(review.subject, 'Update waybar margin')\n"
            "      compare(review.displayChanges[0].name, '.config/waybar/style.css')\n"
            "      // Excluded (not_sent) files sort directly below the current group, followed by upcoming groups in order.\n"
            "      compare(review.displayChanges[1].name, '.config/app/icon.bin')\n"
            "      compare(review.displayChanges[2].name, '.config/hypr/bindings.lua')\n"
            "      compare(review.displayChanges[3].name, '.config/nvim/init.lua')\n"
            "      // Per-row circled group badges and inline not_sent badges.\n"
            "      compare(review.rowBadge(review.displayChanges[0]), '\\u2460')\n"
            "      compare(review.rowBadge(review.displayChanges[1]), 'Not sent · binary')\n"
            "      compare(review.rowBadge(review.displayChanges[2]), '\\u2461')\n"
            "      compare(review.rowBadge(review.displayChanges[3]), '\\u2462')\n"
            "      compare(review.rowBadgeTip(review.displayChanges[2]), 'Group 2: Update Hyprland bindings')\n"
            "      verify(review.notice.indexOf('groupNotSent') >= 0)\n"
            "      compare(dash.actions, ['cancel', 'skipGroup', 'confirm'])\n"
            "      compare(dash.actionLabel('cancel'), 'TR:exitGrouping')\n"
            "      // M2: Regrouping mid-plan is disabled while groupingActive (header button exits grouping instead).\n"
            "      compare(review.canGroup, false)\n"
            "\n"
            "      // H2: Pressing Enter in the message field lands on confirm, NOT skipGroup.\n"
            "      const msgField = findByProp(review, function(o) { return typeof o.hint === 'string' && typeof o.pasteError === 'string' })\n"
            "      verify(!!msgField, 'Message field not found')\n"
            "      msgField.forceActiveFocus()\n"
            "      keyClick(Qt.Key_Return)\n"
            "      compare(dash.focusedAction, 'confirm')\n"
            "\n"
            "      // L3: Ctrl+Shift+Enter before the last group does NOT commit locally or push.\n"
            "      const procsBeforeCtrlShift = MockBus.procs.length\n"
            "      keyClick(Qt.Key_Return, Qt.ControlModifier | Qt.ShiftModifier)\n"
            "      compare(MockBus.procs.length, procsBeforeCtrlShift)\n"
            "\n"
            "      // Skip group 1 -> moves to group 2 without committing.\n"
            "      dash.action('skipGroup')\n"
            "      compare(review.groupStepNumber, 2)\n"
            "      compare(review.picked, ['.config/hypr/bindings.lua'])\n"
            "      compare(review.subject, 'Update Hyprland bindings')\n"
            "      compare(dash.actions, ['cancel', 'skipGroup', 'confirm'])\n"
            "\n"
            "      // Stale edit on group 2 pauses autoConfirm and warns once.\n"
            "      dash.action('confirm')\n"
            "      const prevStale = MockBus.procs[MockBus.procs.length - 1]\n"
            "      prevStale.emitStdout(JSON.stringify({\n"
            "        v: 1, ok: true, truncated: false,\n"
            "        data: {\n"
            "          action: 'checkpoint-files', branch: 'main',\n"
            "          files: ['.config/hypr/bindings.lua'],\n"
            "          file_oids: { '.config/hypr/bindings.lua': '100644:bbb-changed' },\n"
            "          review_token: 'tok1', warnings: [], notes: []\n"
            "        }\n"
            "      }))\n"
            "      prevStale.finish(0)\n"
            "      compare(dash.composing, true)\n"
            "      compare(review.notice, 'TR:groupStaleEdit')\n"
            "      compare(review.groupStepNumber, 2)\n"
            "\n"
            "      // Second confirm hits a warning modal -> Cancel restores review queue intact.\n"
            "      dash.action('confirm')\n"
            "      const prevWarn = MockBus.procs[MockBus.procs.length - 1]\n"
            "      prevWarn.emitStdout(JSON.stringify({\n"
            "        v: 1, ok: true, truncated: false,\n"
            "        data: {\n"
            "          action: 'checkpoint-files', branch: 'main',\n"
            "          files: ['.config/hypr/bindings.lua'],\n"
            "          file_oids: { '.config/hypr/bindings.lua': '100644:bbb-changed' },\n"
            "          review_token: 'tok2', warnings: ['Owner-only file warning'], notes: []\n"
            "        }\n"
            "      }))\n"
            "      prevWarn.finish(0)\n"
            "      compare(dash.composing, false)\n"
            "      verify(!!dash.pending)\n"
            "      dash.back()\n"
            "      compare(dash.composing, true)\n"
            "      compare(review.groupingActive, true)\n"
            "      compare(review.groupStepNumber, 2)\n"
            "      compare(review.picked, ['.config/hypr/bindings.lua'])\n"
            "\n"
            "      // Clean confirm auto-commits group 2 and advances to group 3 (final group shows publish).\n"
            "      const countBefore = MockBus.procs.length\n"
            "      dash.action('confirm')\n"
            "      const prevOk = MockBus.procs[countBefore]\n"
            "      prevOk.emitStdout(JSON.stringify({\n"
            "        v: 1, ok: true, truncated: false,\n"
            "        data: {\n"
            "          action: 'checkpoint-files', branch: 'main',\n"
            "          files: ['.config/hypr/bindings.lua'],\n"
            "          file_oids: { '.config/hypr/bindings.lua': '100644:bbb-changed' },\n"
            "          review_token: 'tok3', warnings: [], notes: []\n"
            "        }\n"
            "      }))\n"
            "      prevOk.finish(0)\n"
            "      tryVerify(function() { return MockBus.procs.length === countBefore + 2 }, 500)\n"
            "      const commitProc = MockBus.procs[countBefore + 1]\n"
            "      verify(commitProc.command.indexOf('checkpoint-files') >= 0)\n"
            "      commitProc.emitStdout(JSON.stringify({ v: 1, ok: true, truncated: false, data: { id: 'abc1234', name: 'Update Hyprland bindings' } }))\n"
            "      commitProc.finish(0)\n"
            "      compare(dash.composing, true)\n"
            "      compare(review.groupingActive, true)\n"
            "      compare(review.groupStepNumber, 3)\n"
            "      compare(review.picked, ['.config/nvim/init.lua'])\n"
            "      compare(review.subject, 'Update Neovim config')\n"
            "      compare(dash.actions, ['cancel', 'confirm', 'publish'])\n"
            "\n"
            "      // First Escape exits grouping (staying in Create checkpoint and restoring remaining pre-grouping selection).\n"
            "      dash.back()\n"
            "      compare(dash.composing, true)\n"
            "      compare(review.groupingActive, false)\n"
            "      compare(review.subject, '')\n"
            "      compare(review.picked, ['.config/nvim/init.lua', '.config/waybar/style.css', '.config/app/icon.bin'])\n"
            "      // Second Escape exits Create checkpoint back to Changed.\n"
            "      dash.back()\n"
            "      compare(dash.composing, false)\n"
            "    }\n"
            "    function test_shift_g_with_one_staged_file_shows_notice_and_cancel_restores_review() {\n"
            "      MockBus.reset()\n"
            "      dash.forceActiveFocus()\n"
            "      // M3: Shift+G from Changed tab with only 1 staged file auto-selected shows groupNeedTwo notice.\n"
            "      keyClick(Qt.Key_G, Qt.ShiftModifier)\n"
            "      compare(dash.composing, true)\n"
            "      const review = findByProp(dash, function(o) { return typeof o.group === 'function' })\n"
            "      verify(!!review)\n"
            "      compare(review.picked.length, 1)\n"
            "      compare(MockBus.procs.length, 0)\n"
            "      compare(review.notice, 'TR:groupNeedTwo')\n"
            "\n"
            "      // M5: Cancelling an in-flight commit launched from warning confirmation restores composing=true.\n"
            "      dash.action('confirm')\n"
            "      const prevWarn = MockBus.procs[MockBus.procs.length - 1]\n"
            "      prevWarn.emitStdout(JSON.stringify({\n"
            "        v: 1, ok: true, truncated: false,\n"
            "        data: {\n"
            "          action: 'checkpoint-files', branch: 'main',\n"
            "          files: ['.config/app/icon.bin'],\n"
            "          file_oids: { '.config/app/icon.bin': '100644:ddd' },\n"
            "          review_token: 'tok-cancel', warnings: ['Owner-only warning'], notes: []\n"
            "        }\n"
            "      }))\n"
            "      prevWarn.finish(0)\n"
            "      compare(dash.composing, false)\n"
            "      dash.confirmLocked = false\n"
            "      dash.action('confirm')\n"
            "      const commitProc = MockBus.procs[MockBus.procs.length - 1]\n"
            "      commitProc.emitStdout(JSON.stringify({ v: 1, ok: false, cancelled: true, what: 'Canceled.', todo: '', details: '', failure: 'Canceled.' }))\n"
            "      commitProc.finish(1)\n"
            "      compare(dash.composing, true)\n"
            "      dash.back()\n"
            "      compare(dash.composing, false)\n"
            "    }\n"
            "    function test_grouping_failure_keeps_checklist_and_shows_error() {\n"
            "      MockBus.reset()\n"
            "      dash.action('commit')\n"
            "      const review = findByProp(dash, function(o) { return typeof o.group === 'function' })\n"
            "      verify(!!review)\n"
            "      review.toggleAll()\n"
            "      review.group()\n"
            "      const gp = MockBus.procs[MockBus.procs.length - 1]\n"
            "      gp.emitStdout(JSON.stringify({\n"
            "        v: 1, ok: false,\n"
            "        what: 'Grouping timed out with Nemotron 3.5 Lightning Free. Try DeepSeek V4.1 Flash in Settings, or pick files manually.',\n"
            "        todo: '', details: '',\n"
            "        failure: 'Grouping timed out with Nemotron 3.5 Lightning Free. Try DeepSeek V4.1 Flash in Settings, or pick files manually.'\n"
            "      }))\n"
            "      gp.finish(1)\n"
            "      compare(dash.composing, true)\n"
            "      compare(review.groupingActive, false)\n"
            "      compare(review.picked.length, 4)\n"
            "      verify(review.error.indexOf('DeepSeek V4.1 Flash') >= 0)\n"
            "      // Closing and reopening within the 5-minute idle window preserves the error.\n"
            "      dash.visible = false\n"
            "      dash.visible = true\n"
            "      dash.reopenPanel()\n"
            "      compare(dash.composing, true)\n"
            "      verify(review.error.indexOf('DeepSeek V4.1 Flash') >= 0)\n"
            "      dash.back()\n"
            "      compare(dash.composing, false)\n"
            "    }\n"
            "    function test_background_generation_survives_panel_close() {\n"
            "      MockBus.reset()\n"
            "      dash.action('commit')\n"
            "      const review = findByProp(dash, function(o) { return typeof o.group === 'function' })\n"
            "      verify(!!review)\n"
            "      review.toggleAll()\n"
            "      review.group()\n"
            "      compare(review.generating, true)\n"
            "      const gp = MockBus.procs[MockBus.procs.length - 1]\n"
            "      // Closing the panel hides Dashboard but must NOT cancel generation.\n"
            "      dash.visible = false\n"
            "      compare(gp.running, true)\n"
            "      compare(review.generating, true)\n"
            "      // Generation completes while panel is closed.\n"
            "      gp.emitStdout(JSON.stringify({\n"
            "        v: 1, ok: true, truncated: false,\n"
            "        data: {\n"
            "          groups: [\n"
            "            { subject: 'Update Hyprland bindings', files: ['.config/hypr/bindings.lua'] },\n"
            "            { subject: 'Update Neovim config', files: ['.config/nvim/init.lua'] }\n"
            "          ],\n"
            "          not_sent: [],\n"
            "          digests: { '.config/hypr/bindings.lua': '100644:aaa', '.config/nvim/init.lua': '100644:bbb' },\n"
            "          model: 'opencode/deepseek-v4.1-flash-free'\n"
            "        }\n"
            "      }))\n"
            "      gp.finish(0)\n"
            "      compare(review.generating, false)\n"
            "      // Reopening the panel shows the completed group plan immediately.\n"
            "      dash.visible = true\n"
            "      dash.reopenPanel()\n"
            "      compare(dash.composing, true)\n"
            "      compare(review.groupingActive, true)\n"
            "      compare(review.subject, 'Update Hyprland bindings')\n"
            "      // Starting message generation and pressing Escape cancels generation without leaving Create checkpoint.\n"
            "      review.generate()\n"
            "      compare(review.generating, true)\n"
            "      compare(dash.actionLabel('cancel'), 'TR:cancelGeneration')\n"
            "      dash.back()\n"
            "      compare(review.generating, false)\n"
            "      compare(dash.composing, true)\n"
            "      compare(review.groupingActive, true)\n"
            "      // Resetting the panel after 5 minutes clears composing and cancels any in-flight generation.\n"
            "      review.generate()\n"
            "      compare(review.generating, true)\n"
            "      dash.resetPanel()\n"
            "      compare(dash.composing, false)\n"
            "      compare(review.generating, false)\n"
            "    }\n"
            "    function test_status_error_double_advance_reopen_modal_stale_preview_and_skipped_groups() {\n"
            "      MockBus.reset()\n"
            "      const baseFiles = [\n"
            "        { name: '.config/hypr/bindings.lua', code: ' M' },\n"
            "        { name: '.config/nvim/init.lua', code: ' M' },\n"
            "        { name: '.config/waybar/style.css', code: ' M' },\n"
            "        { name: '.config/app/icon.bin', code: 'A ' }\n"
            "      ]\n"
            "      fakeHost.summary = { ready: true, configured: true, branch: 'main', upstream: 'origin/main', ahead: 0, behind: 0, profile: 'desktop', files: baseFiles }\n"
            "      dash.action('commit')\n"
            "      const review = findByProp(dash, function(o) { return typeof o.group === 'function' })\n"
            "      verify(!!review)\n"
            "      // L3: groupNeedTwo clears once >= 2 files are selected.\n"
            "      review.notice = 'TR:groupNeedTwo'\n"
            "      review.toggleAll()\n"
            "      compare(review.notice, '')\n"
            "      review.group()\n"
            "      const gp = MockBus.procs[MockBus.procs.length - 1]\n"
            "      gp.emitStdout(JSON.stringify({\n"
            "        v: 1, ok: true, truncated: false,\n"
            "        data: {\n"
            "          groups: [\n"
            "            { subject: 'Update waybar margin', files: ['.config/waybar/style.css'] },\n"
            "            { subject: 'Update Hyprland bindings', files: ['.config/hypr/bindings.lua'] },\n"
            "            { subject: 'Update Neovim config', files: ['.config/nvim/init.lua'] }\n"
            "          ],\n"
            "          not_sent: [{ path: '.config/app/icon.bin', reason: 'binary' }],\n"
            "          digests: { '.config/waybar/style.css': '100644:aaa', '.config/hypr/bindings.lua': '100644:bbb', '.config/nvim/init.lua': '100644:ccc' },\n"
            "          model: 'opencode/deepseek-v4.1-flash-free'\n"
            "        }\n"
            "      }))\n"
            "      gp.finish(0)\n"
            "      compare(review.groupStepNumber, 1)\n"
            "      compare(review.groupStepTotal, 3)\n"
            "\n"
            "      // H2/M5: Transient statusError summary with files:[] MUST NOT wipe selection or plan.\n"
            "      fakeHost.summary = { files: [], error: 'Transient error', statusError: true }\n"
            "      compare(review.groupingActive, true)\n"
            "      compare(review.groupStepTotal, 3)\n"
            "      compare(review.picked, ['.config/waybar/style.css'])\n"
            "      fakeHost.summary = { ready: true, configured: true, branch: 'main', upstream: 'origin/main', ahead: 0, behind: 0, profile: 'desktop', files: baseFiles }\n"
            "      compare(review.groupingActive, true)\n"
            "      compare(review.picked, ['.config/waybar/style.css'])\n"
            "\n"
            "      // M6 / Opus L1: Editing message while preview is in flight invalidates stale preview with a notice.\n"
            "      const beforeEditPreview = MockBus.procs.length\n"
            "      dash.action('confirm')\n"
            "      const pInFlight = MockBus.procs[beforeEditPreview]\n"
            "      review.edits += 1\n"
            "      pInFlight.emitStdout(JSON.stringify({\n"
            "        v: 1, ok: true, truncated: false,\n"
            "        data: { action: 'checkpoint-files', branch: 'main', files: ['.config/waybar/style.css'], file_oids: { '.config/waybar/style.css': '100644:aaa-changed' }, review_token: 'tok-stale', warnings: [], notes: [] }\n"
            "      }))\n"
            "      pInFlight.finish(0)\n"
            "      wait(30)\n"
            "      compare(MockBus.procs.length, beforeEditPreview + 1)\n"
            "      compare(dash.composing, true)\n"
            "      compare(review.notice, 'TR:groupPreviewStale')\n"
            "\n"
            "      // Astra #3: Late G response after group 1 vanishes must NOT overwrite group 2's subject or erase group 2's digest.\n"
            "      review.generate()\n"
            "      const pLateG = MockBus.procs[MockBus.procs.length - 1]\n"
            "      const afterG1Vanish = baseFiles.filter(f => f.name !== '.config/waybar/style.css')\n"
            "      fakeHost.summary = { ready: true, configured: true, branch: 'main', upstream: 'origin/main', ahead: 0, behind: 0, profile: 'desktop', files: afterG1Vanish }\n"
            "      compare(review.groupStepNumber, 2)\n"
            "      compare(review.subject, 'Update Hyprland bindings')\n"
            "      pLateG.emitStdout(JSON.stringify({ v: 1, ok: true, truncated: false, data: 'Stale waybar subject' }))\n"
            "      pLateG.finish(0)\n"
            "      compare(review.subject, 'Update Hyprland bindings')\n"
            "      compare(review.hasStaleDigests({ '.config/hypr/bindings.lua': '100644:bbb-changed' }), true)\n"
            "      // Restore full 3-group plan for remaining assertions.\n"
            "      fakeHost.summary = { ready: true, configured: true, branch: 'main', upstream: 'origin/main', ahead: 0, behind: 0, profile: 'desktop', files: baseFiles }\n"
            "      dash.action('commit')\n"
            "      review.toggleAll()\n"
            "      review.group()\n"
            "      const gp2 = MockBus.procs[MockBus.procs.length - 1]\n"
            "      gp2.emitStdout(JSON.stringify({\n"
            "        v: 1, ok: true, truncated: false,\n"
            "        data: {\n"
            "          groups: [\n"
            "            { subject: 'Update waybar margin', files: ['.config/waybar/style.css'] },\n"
            "            { subject: 'Update Hyprland bindings', files: ['.config/hypr/bindings.lua'] },\n"
            "            { subject: 'Update Neovim config', files: ['.config/nvim/init.lua'] }\n"
            "          ],\n"
            "          not_sent: [{ path: '.config/app/icon.bin', reason: 'binary' }],\n"
            "          digests: { '.config/waybar/style.css': '100644:aaa', '.config/hypr/bindings.lua': '100644:bbb', '.config/nvim/init.lua': '100644:ccc' },\n"
            "          model: 'opencode/deepseek-v4.1-flash-free'\n"
            "        }\n"
            "      }))\n"
            "      gp2.finish(0)\n"
            "\n"
            "      // M1/M4: Status refresh removing group 1 BEFORE commit process exits must NOT double-advance past group 2.\n"
            "      const beforeCommit = MockBus.procs.length\n"
            "      dash.action('confirm')\n"
            "      const pPrev1 = MockBus.procs[beforeCommit]\n"
            "      pPrev1.emitStdout(JSON.stringify({\n"
            "        v: 1, ok: true, truncated: false,\n"
            "        data: { action: 'checkpoint-files', branch: 'main', files: ['.config/waybar/style.css'], file_oids: { '.config/waybar/style.css': '100644:aaa' }, review_token: 'tok-g1', warnings: [], notes: [] }\n"
            "      }))\n"
            "      pPrev1.finish(0)\n"
            "      tryVerify(function() { return MockBus.procs.length === beforeCommit + 2 }, 500)\n"
            "      const pMut1 = MockBus.procs[beforeCommit + 1]\n"
            "      // Early status arrives while mutationWorker is still running.\n"
            "      const afterG1Files = baseFiles.filter(f => f.name !== '.config/waybar/style.css')\n"
            "      fakeHost.summary = { ready: true, configured: true, branch: 'main', upstream: 'origin/main', ahead: 1, behind: 0, profile: 'desktop', files: afterG1Files }\n"
            "      pMut1.emitStdout(JSON.stringify({ v: 1, ok: true, truncated: false, data: { id: '1111111', name: 'Update waybar margin' } }))\n"
            "      pMut1.finish(0)\n"
            "      compare(review.groupingActive, true)\n"
            "      compare(review.groupStepNumber, 2)\n"
            "      compare(review.picked, ['.config/hypr/bindings.lua'])\n"
            "\n"
            "      // L2 + Astra R3 M2: Pressing G inside group 2 clears group 2's digest without clearing future group 3's digest even if temporarily ticked.\n"
            "      review.toggle({ name: '.config/nvim/init.lua' })\n"
            "      review.generate()\n"
            "      const pGen = MockBus.procs[MockBus.procs.length - 1]\n"
            "      pGen.emitStdout(JSON.stringify({ v: 1, ok: true, truncated: false, data: 'Fresh Hyprland subject' }))\n"
            "      pGen.finish(0)\n"
            "      review.toggle({ name: '.config/nvim/init.lua' })\n"
            "      compare(review.hasStaleDigests({ '.config/hypr/bindings.lua': '100644:bbb-new' }), false)\n"
            "      compare(review.hasStaleDigests({ '.config/nvim/init.lua': '100644:ccc-changed' }, ['.config/nvim/init.lua'], true, 'Update Neovim config'), true)\n"
            "\n"
            "      // M3/L2: Reopening panel while warning modal (returnToReview) is shown restores composing + group plan.\n"
            "      dash.action('confirm')\n"
            "      const pWarn = MockBus.procs[MockBus.procs.length - 1]\n"
            "      pWarn.emitStdout(JSON.stringify({\n"
            "        v: 1, ok: true, truncated: false,\n"
            "        data: { action: 'checkpoint-files', branch: 'main', files: ['.config/hypr/bindings.lua'], file_oids: { '.config/hypr/bindings.lua': '100644:bbb-new' }, review_token: 'tok-w', warnings: ['Owner-only warning'], notes: [] }\n"
            "      }))\n"
            "      pWarn.finish(0)\n"
            "      compare(dash.composing, false)\n"
            "      verify(!!dash.pending)\n"
            "      dash.reopenPanel()\n"
            "      compare(dash.composing, true)\n"
            "      compare(dash.pending, null)\n"
            "      compare(review.groupingActive, true)\n"
            "      compare(review.groupStepNumber, 2)\n"
            "\n"
            "      // M7/L1: Skipping group 2 preserves its badge; external removal of group 3 updates total and never resurrects skipped group 2.\n"
            "      dash.action('skipGroup')\n"
            "      compare(review.groupStepNumber, 3)\n"
            "      compare(review.rowBadge({ name: '.config/hypr/bindings.lua' }), '\\u2461')\n"
            "      const onlySkippedAndNotSent = afterG1Files.filter(f => f.name !== '.config/nvim/init.lua')\n"
            "      fakeHost.summary = { ready: true, configured: true, branch: 'main', upstream: 'origin/main', ahead: 1, behind: 0, profile: 'desktop', files: onlySkippedAndNotSent }\n"
            "      compare(review.groupingActive, false)\n"
            "      compare(dash.composing, true)\n"
            "      dash.resetPanel()\n"
            "      fakeHost.summary = { ready: true, configured: true, branch: 'main', upstream: 'origin/main', ahead: 0, behind: 0, profile: 'desktop', files: baseFiles }\n"
            "    }\n"
            "  }\n"
            "}\n"
        )
        p = subprocess.run(
            [str(QMLTESTRUNNER), "-input", str(qml_dir / "tst_group.qml"), "-import", str(qml_dir)],
            cwd=qml_dir,
            env=headless_qt_env(self.home),
            stdin=subprocess.DEVNULL,
            text=True,
            capture_output=True,
            timeout=25,
            check=False,
        )
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("0 failed, 0 skipped", p.stdout + p.stderr)


if __name__ == "__main__":
    unittest.main()

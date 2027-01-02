"""Theme-aware adoption of unmanaged custom web and terminal launchers."""

import base64
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "lib"
CLI = ROOT / "bin/omasync"
QMLTESTRUNNER = Path("/usr/lib/qt6/bin/qmltestrunner")
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII="
)
DESKTOP = """[Desktop Entry]
Version=1.0
Name=Demo
Comment=Demo
Exec=omarchy-launch-webapp "https://example.org/a%%20b"
Terminal=false
Type=Application
Icon=demo
StartupNotify=true
"""


class LauncherAdoptionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.home = self.base / "home"
        self.home.mkdir()
        self.omarchy = self.base / "omarchy"
        self.env = {
            **{
                k: v
                for k, v in os.environ.items()
                if k
                not in (
                    "WAYLAND_DISPLAY",
                    "WAYLAND_SOCKET",
                    "DISPLAY",
                    "XAUTHORITY",
                    "HYPRLAND_INSTANCE_SIGNATURE",
                )
            },
            "HOME": str(self.home),
            "XDG_CONFIG_HOME": str(self.home / ".config"),
            "OMARCHY_PATH": str(self.omarchy),
            "PYTHONDONTWRITEBYTECODE": "1",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
        }
        self.write(".config/omasync/config.toml", "version = 1\n")
        self.write(
            ".local/share/applications/Demo.desktop",
            DESKTOP,
        )
        self.write_bytes(".local/share/icons/hicolor/256x256/apps/demo.png", PNG)
        self.write(".config/omarchy/icons/papercraft/demo.svg.tpl", "<svg/>")
        self.write(
            ".local/state/omarchy/current/icons/demo.svg",
            "<svg/>",
        )
        self.write(".local/state/omarchy/current/icons.name", "papercraft\n")
        (self.omarchy / "icons/papercraft").mkdir(parents=True)
        (self.omarchy / "icons/papercraft/alpha.svg.tpl").write_text("<svg/>")

    def write(self, path, text):
        target = self.home / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
        return target

    def write_bytes(self, path, data):
        target = self.home / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return target

    def py(self, code, fail=False):
        p = subprocess.run(
            [sys.executable, "-c", f"import sys;sys.path.insert(0,{str(LIB)!r});" + code],
            cwd=self.base,
            env=self.env,
            stdin=subprocess.DEVNULL,
            text=True,
            capture_output=True,
            timeout=20,
            check=False,
        )
        self.assertEqual(p.returncode != 0, bool(fail), p.stdout + p.stderr)
        return p.stdout

    def cli(self, *args, fail=False):
        p = subprocess.run(
            [str(CLI), "--json", *args],
            cwd=self.base,
            env=self.env,
            stdin=subprocess.DEVNULL,
            text=True,
            capture_output=True,
            timeout=20,
            check=False,
        )
        self.assertEqual(bool(p.returncode), bool(fail), p.stdout + p.stderr)
        return json.loads(p.stdout)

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
        self.assertEqual(bool(p.returncode), bool(fail), p.stdout + p.stderr)
        enc = json.loads(p.stdout)
        self.assertEqual(enc["v"], 1)
        return enc

    def test_unmanaged_metadata_and_icon_modes(self):
        out = self.py(
            """
import json
import apps, configuration as c, launchers as l

apps.defaults = lambda: set()
apps.catalog = lambda: {}
apps.launchers = lambda: set()
apps.run = lambda *a, **kw: ""

row = l.metadata("Demo", None, True)
assert row["custom"] and row["desired"] == "" and not row["protected"], row
opts = row["icon_options"]
assert opts["current"] == "demo", opts
assert opts["existing"] == {
    "available": True,
    "image": True,
    "preview": ".local/share/icons/hicolor/256x256/apps/demo.png",
}, opts
assert opts["default"] == "web-browser"
assert opts["active_set"] == "papercraft"
assert opts["preview_dir"] == ".local/state/omarchy/current/icons"
by_name = {item["name"]: item for item in opts["suggestions"]}
assert by_name["demo"] == {
    "name": "demo",
    "source": "user",
    "active": True,
    "preview": ".local/state/omarchy/current/icons/demo.svg",
}, by_name
assert by_name["alpha"]["source"] == "built-in" and by_name["alpha"]["preview"] == "", by_name

# Theme icon adoption stores the editable theme icon name and no PNG copy.
saved = c.remember("launcher:Demo", "install", "shared", icon_mode="theme", icon_name="demo")
assert "track_icon" not in saved, saved
entry = c.config()["launchers"]["web"][0]
assert entry == {"name": "Demo", "url": "https://example.org/a%20b", "icon": "demo"}, entry
assert not (l.CONFIG / "icons").exists()

c.remember("launcher:Demo", "forget", "shared")
saved = c.remember("launcher:Demo", "install", "shared", icon_mode="default")
assert "track_icon" not in saved, saved
entry = c.config()["launchers"]["web"][0]
assert entry == {"name": "Demo", "url": "https://example.org/a%20b"}, entry
assert l.expected_icon("web", entry) == "web-browser"

# Default (no flag) capture behavior remains backwards compatible.
c.remember("launcher:Demo", "forget", "shared")
saved = c.remember("launcher:Demo", "install", "shared")
assert saved["track_icon"] == ".config/omasync/icons/demo.png", saved
entry = c.config()["launchers"]["web"][0]
assert entry == {
    "name": "Demo",
    "url": "https://example.org/a%20b",
    "icon": "demo.png",
}, entry
assert (l.CONFIG / "icons/demo.png").read_bytes() == (
    l.HOME / ".local/share/icons/hicolor/256x256/apps/demo.png"
).read_bytes()

# Invalid icon choices fail closed.
c.remember("launcher:Demo", "forget", "shared")
for kwargs in (
    {"icon_mode": "theme", "icon_name": ""},
    {"icon_mode": "theme", "icon_name": "../escape"},
    {"icon_mode": "theme", "icon_name": "demo.png"},
    {"icon_mode": "default", "icon_name": "demo"},
    {"icon_mode": "other"},
):
    try:
        c.remember("launcher:Demo", "install", "shared", **kwargs)
    except ValueError:
        pass
    else:
        raise AssertionError(f"expected {kwargs} to fail")
assert "launchers" not in c.load(c.SHARED)
print("BACKEND_OK")
"""
        )
        self.assertIn("BACKEND_OK", out)

    def test_cli_flags_dry_run_panel_and_backwards_compatibility(self):
        # The CLI reads the real inventory, which needs Omarchy and pacman.
        omarchy = """case "$1" in
region) echo us ;;
commands) echo '{"commands": []}' ;;
esac"""
        for program, body in (("omarchy", omarchy), ("pacman", "")):
            stub = self.home / "bin" / program
            stub.parent.mkdir(exist_ok=True)
            stub.write_text(f"#!/bin/sh\n{body}\nexit 0\n")
            stub.chmod(0o755)
        self.env["PATH"] = str(stub.parent) + os.pathsep + self.env["PATH"]
        preview = self.cli(
            "--dry-run",
            "apps",
            "remember",
            "launcher:Demo",
            "install",
            "shared",
            "--icon",
            "theme",
            "--icon-name",
            "demo",
        )
        self.assertEqual(
            {k: v for k, v in preview.items() if k not in ("definition_id", "review_token")},
            {
                "action": "launcher-remember",
                "name": "Demo",
                "preference": "install",
                "scope": "shared",
                "icon_mode": "theme",
                "icon_name": "demo",
                "icon": "demo",
                "image_id": "",
                "app_type": "web",
                "launch_target": "https://example.org/a%20b",
            },
        )
        self.assertNotIn("launchers", (self.home / ".config/omasync/config.toml").read_text())

        saved = self.cli(
            "--yes",
            "apps",
            "remember",
            "launcher:Demo",
            "install",
            "shared",
            "--icon",
            "theme",
            "--icon-name",
            "demo",
        )
        self.assertEqual(saved["preference"], "install")
        self.assertNotIn("track_icon", saved)
        config_text = (self.home / ".config/omasync/config.toml").read_text()
        self.assertIn('icon = "demo"', config_text)
        self.assertIn("Icon=demo", (self.home / ".local/share/applications/Demo.desktop").read_text())

        self.cli("--yes", "apps", "remember", "launcher:Demo", "forget", "shared")
        panel_env = self.panel(
            "--yes",
            "apps",
            "remember",
            "launcher:Demo",
            "install",
            "shared",
            "--icon",
            "default",
        )
        self.assertTrue(panel_env["ok"], panel_env)
        self.assertEqual(panel_env["data"]["preference"], "install")
        self.assertNotIn("icon =", (self.home / ".config/omasync/config.toml").read_text())
        self.assertIn(
            "Icon=web-browser", (self.home / ".local/share/applications/Demo.desktop").read_text()
        )

        # Existing launcher capture without flags still works.
        self.write(
            ".local/share/applications/Legacy.desktop",
            """[Desktop Entry]
Name=Legacy
Type=Application
Exec=omarchy-launch-webapp "https://legacy.example/"
Icon=legacy
""",
        )
        self.write_bytes(".local/share/icons/hicolor/256x256/apps/legacy.png", PNG)
        legacy = self.cli("--yes", "apps", "remember", "launcher:Legacy", "install", "shared")
        self.assertEqual(legacy["track_icon"], ".config/omasync/icons/legacy.png")

        self.cli(
            "--dry-run",
            "apps",
            "remember",
            "firefox",
            "install",
            "shared",
            "--icon",
            "default",
            fail=True,
        )
        self.cli(
            "--dry-run",
            "apps",
            "remember",
            "plugin:https://github.com/example/sample",
            "install",
            "shared",
            "--icon",
            "default",
            fail=True,
        )

    @unittest.skipUnless(QMLTESTRUNNER.is_file(), "qmltestrunner is needed for QML tests")
    def test_dashboard_and_apps_view_adoption_form(self):
        try:
            import test_phase2_panel
        except ImportError:
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            import test_phase2_panel

        qml_dir = self.base / "qml_launcher_adoption"
        qml_dir.mkdir()
        test_phase2_panel._write_qml_stubs(qml_dir)
        (qml_dir / "Quickshell" / "Quickshell.qml").write_text(
            "pragma Singleton\nimport QtQuick\nQtObject {\n"
            "  property var envVars: ({ HOME: '/tmp/fake-home' })\n"
            "  property var detachedCalls: []\n"
            "  property var iconLookups: []\n"
            "  property var iconPaths: ({\n"
            "    'web-browser': '/usr/share/icons/hicolor/256x256/apps/web-browser.png',\n"
            "    'utilities-terminal': 'file:///usr/share/icons/hicolor/256x256/apps/utilities-terminal.svg'\n"
            "  })\n"
            "  function env(k) { return envVars[k] || '' }\n"
            "  function execDetached(cmd) { detachedCalls = detachedCalls.concat([cmd]) }\n"
            "  function iconPath(name, check) {\n"
            "    iconLookups = iconLookups.concat([[name, check]])\n"
            "    return iconPaths[name] || ''\n"
            "  }\n"
            "}\n"
        )
        (qml_dir / "tst_launcher_adoption.qml").write_text(
            r"""
import QtQuick
import QtTest
import Quickshell
import Quickshell.Io
import qs.Commons
import "components"
import "views"
Item {
  id: root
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
      profile: "desktop", ahead: 0, behind: 0, checked: 1700000000, files: []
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
      "save": "Keep installed",
      "keep": "Keep installed",
      "exclude": "Keep removed",
      "remove": "Uninstall",
      "back": "Back",
      "unmanaged": "Unmanaged",
      "labelStatus": "Status",
      "labelCategory": "Category",
      "labelType": "Type",
      "labelLauncher": "Launcher",
      "labelSource": "Source",
      "labelSaved": "Saved",
      "installed": "Installed",
      "absent": "Not installed",
      "custom": "Custom",
      "launcherAdoptNote": "Adopt note",
      "unmanagedLauncherNote": "Unmanaged launcher note",
      "launcherIcon": "Icon",
      "launcherIconExisting": "Existing",
      "launcherIconTheme": "Themed",
      "launcherIconDefault": "Default",
      "tip.save": "Save tip",
      "tip.launcherIconExisting": "Existing tip",
      "tip.launcherIconTheme": "Theme tip",
      "tip.launcherIconDefault": "Default tip",
      "launcherIconNameHint": "Theme icon name",
      "launcherIconThemeNote": "Theme note",
      "launcherIconDefaultNote": "Default note %1",
      "launcherIconExistingNote": "Existing note %1",
      "launcherIconUserSource": "User template",
      "launcherIconBuiltinSource": "Built-in template",
      "launcherIconActiveSet": "Active set: %1",
      "launcherIconSuggestions": "Suggestions",
      "launcherIconSuggestionsMore": "%1 of %2",
      "launcherIconPreview": "Preview",
      "launcherIconUnavailable": "N/A",
      "tip.noIconPreview": "No preview",
      "category.launchers.web": "Web",
      "loading": "Working",
      "hint": "Hint",
      "keys": "Keys",
      "actionKeys": "Actions",
      "filterHint": "Filter",
      "reviewKeys": "Review",
      "reviewCancel": "Cancel",
      "emptyApps": "Empty",
      "noMatchingApps": "No match",
      "app.web": "Web app",
      "app.tui": "Terminal"
    })
    function t(k) { return tr[k] !== undefined ? tr[k] : "TR:" + k }
    function tn(k, n) { return "TR:" + k + ":" + n + ":%1" }
  }
  QtObject {
    id: adoptPanel
    property int tab: 1
    property string query: ""
    property string scope: "shared"
    property var scopes: ["shared", "local"]
    property var appRows: []
    property bool busy: false
    property color ink: "#ffffff"
    property color accent: "#4488ff"
    property color warning: "#ccaa44"
    property var tr: ({
      "unmanaged": "Unmanaged",
      "labelStatus": "Status",
      "labelCategory": "Category",
      "labelType": "Type",
      "labelLauncher": "Launcher",
      "labelSource": "Source",
      "labelSaved": "Saved",
      "installed": "Installed",
      "absent": "Not installed",
      "custom": "Custom",
      "app.web": "Web app",
      "category.launchers.web": "Web",
      "unmanagedLauncherNote": "Unmanaged launcher note",
      "launcherAdoptNote": "Adopt note",
      "tip.driftKeep": "Keep drift",
      "tip.driftExclude": "Exclude drift",
      "keep": "Keep installed",
      "exclude": "Keep removed"
    })
    function t(k) { return tr[k] !== undefined ? tr[k] : k }
    function listOf(v) { return !v || typeof v === "string" ? [] : (Array.isArray(v) ? v : []) }
    function scopeLabel(s) { return s === "local" ? "This machine" : s === "shared" ? "All machines" : s }
    function appCategoryLabel(p) { return p && p.length ? (tr["category." + p.join(".")] || p[p.length - 1]) : "" }
    function appType(r) { return r.app_type ? (tr["app." + r.app_type] || r.app_type) : "" }
    function preference(r) { return r.desired === "install" ? tr.keep : r.desired === "remove" ? tr.exclude : "" }
    function isAppDrifted(r) { return !!(r && (r.change || r.unmanaged)) }
    function openRow(r) {}
  }
  AppsView { id: adoptView; panel: adoptPanel }
  Dashboard {
    id: dash
    anchors.fill: parent
    host: fakeHost
    strings: fakeStrings
  }
  TestCase {
    name: "LauncherAdoptionQmlTests"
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
    function launcherRow() {
      return {
        name: "launcher:Demo",
        display_name: "Demo",
        category_path: ["launchers", "web"],
        app_type: "web",
        installed: true,
        custom: true,
        unmanaged: true,
        protected: false,
        desired: "",
        preference_scope: "",
        preference_scopes: [],
        description: "https://example.org/",
        definition_id: "shown",
        change: "",
        installer_kind: "custom_launcher",
        route: [],
        default: false,
        source: "",
        package: false,
        icon_options: {
          image_id: "image",
          current: "demo",
          default: "web-browser",
          active_set: "papercraft",
          preview_dir: ".local/state/omarchy/current/icons",
          existing: {
            available: true,
            image: true,
            preview: ".local/share/icons/hicolor/256x256/apps/demo.png"
          },
          suggestions: [
            { name: "demo", source: "user", active: true, preview: ".local/state/omarchy/current/icons/demo.svg" },
            { name: "alpha", source: "built-in", active: true, preview: "" }
          ]
        }
      }
    }
    function test_apps_view_adoption_actions_metadata_and_notes() {
      var row = launcherRow()
      compare(adoptView.appActions(row, "shared"), ["remove", "save", "exclude"])
      compare(adoptView.isAdoptableLauncher(row), true)
      var rows = adoptView.metadataRows(row)
      var byLabel = {}
      for (var i = 0; i < rows.length; i++) byLabel[rows[i].label] = rows[i].value
      compare(byLabel["Saved:"], "Unmanaged")
      compare(adoptView.driftLine(row), "\u{F0026}  Unmanaged launcher note")
      compare(adoptView.footer(row), "Adopt note")
      row.icon_options = undefined
      compare(adoptView.appActions(row, "shared"), ["remove", "keep", "exclude"])
    }
    function test_dashboard_keep_installed_icon_choices_and_preview() {
      MockBus.reset()
      dash.resetPanel()
      dash.tab = 2
      dash.item = null
      dash.detail = ""
      dash.problem = ""
      dash.pending = null
      dash.composing = false
      var row = launcherRow()
      dash.openRow(row)
      wait(20)
      compare(dash.item.name, "launcher:Demo")
      compare(dash.actions, ["back", "remove", "save", "exclude"])
      compare(dash.launcherIconMode, "existing")
      compare(dash.launcherIconName, "demo")
      compare(dash.launcherIconFilter, "")
      compare(dash.canSaveLauncher(), true)
      compare(
        dash.launcherPreviewSource(dash.item),
        "file:///tmp/fake-home/.local/share/icons/hicolor/256x256/apps/demo.png"
      )
      compare(dash.launcherSuggestions(dash.item).length, 2)
      compare(dash.launcherSuggestionTotal(dash.item), 2)
      dash.launcherIconFilter = "de"
      compare(dash.launcherSuggestions(dash.item).length, 1)
      dash.launcherIconFilter = ""
      compare(dash.launcherSuggestions(dash.item).length, 2)
      compare(dash.launcherSourceLabel("user"), "User template")
      compare(dash.launcherSourceLabel("built-in"), "Built-in template")
      dash.launcherIconName = "demo"
      verify(!!find(function(o) { return o.label === "Existing" }), "existing choice missing")
      verify(!!find(function(o) { return o.label === "Themed" }), "theme choice missing")
      verify(!!find(function(o) { return o.label === "Default" }), "default choice missing")

      dash.setScope("local")
      dash.launcherIconMode = "theme"
      dash.launcherIconFilter = "de"
      dash.launcherIconName = "demo"
      wait(20)
      compare(
        dash.launcherPreviewSource(dash.item),
        "file:///tmp/fake-home/.local/state/omarchy/current/icons/demo.svg"
      )
      var suggestion = find(function(o) { return o.label === "demo" && o.tip.startsWith("User template") })
      verify(!!suggestion, "user template suggestion missing")
      suggestion.clicked()
      compare(dash.launcherIconName, "")
      compare(dash.launcherIconFilter, "de")
      compare(dash.launcherSuggestions(dash.item).length, 1)
      dash.launcherIconFilter = ""
      compare(dash.launcherSuggestions(dash.item).length, 2)
      compare(dash.scopePath("desktop"), "~/.config/omasync/profiles/desktop.toml")
      compare(dash.scopePath("shared"), "~/.config/omasync/config.toml")
      compare(dash.scopePath("local"), "~/.config/omasync/local.toml")
      compare(dash.scopeFile("desktop"), "desktop.toml")
      compare(dash.scopeFile("shared"), "config.toml")
      compare(dash.scopeFile("local"), "local.toml")
      dash.launcherIconName = "demo"
      dash.action("save")
      review()
      verify(!!dash.pending, "save pending missing")
      compare(
        dash.pending.args,
        reviewed(["apps", "remember", "launcher:Demo", "install", "local", "--icon", "theme", "--icon-name", "demo"])
      )
      verify(dash.pending.description.indexOf("launcher:Demo") >= 0, dash.pending.description)
      dash.pending = null
      wait(20)

      dash.launcherIconMode = "default"
      dash.launcherIconName = ""
      dash.action("save")
      review()
      compare(
        dash.pending.args,
        reviewed(["apps", "remember", "launcher:Demo", "install", "local", "--icon", "default"])
      )
      dash.pending = null
      wait(20)

      dash.launcherIconMode = "existing"
      dash.launcherIconName = "demo"
      dash.action("save")
      review()
      compare(
        dash.pending.args,
        reviewed(["apps", "remember", "launcher:Demo", "install", "local", "--icon", "existing"])
      )
      dash.pending = null
      wait(20)

      dash.launcherIconMode = "theme"
      dash.launcherIconName = ""
      compare(dash.canSaveLauncher(), false)
      dash.action("save")
      compare(dash.pending, null)
    }
    // Answer the review request with what the selected scope would save.
    function review(fields) {
      compare(dash.pending, null)
      var args = MockBus.procs[MockBus.procs.length - 1].command.slice()
      args.splice(0, args.indexOf("--dry-run"))
      compare(args[0], "--dry-run")
      reply(Object.assign({
        action: "launcher-remember", name: "Demo", preference: args[4], icon_mode: args[7] || "", icon: "demo",
        definition_id: "shown", image_id: "image", launch_target: "https://example.org/", review_token: "token"
      }, fields || {}))
      return args.slice(1)
    }
    function reviewed(args) { return ["--yes", "--expect-review", "token"].concat(args) }
    function savedRow(fields) {
      var row = launcherRow()
      row.unmanaged = false
      row.desired = "install"
      row.preference_scope = "shared"
      row.preference_scopes = ["shared"]
      row.preference_actions = { shared: "install" }
      row.icon_options.current = "demo.png"
      row.icon_options.mode = "existing"
      return Object.assign(row, fields || {})
    }
    function openSaved(row) {
      MockBus.reset()
      dash.resetPanel()
      dash.tab = 2
      dash.item = null
      dash.detail = ""
      dash.problem = ""
      dash.pending = null
      dash.composing = false
      dash.openRow(row)
      wait(20)
    }
    function reply(data) {
      var proc = MockBus.procs[MockBus.procs.length - 1]
      proc.emitStdout(JSON.stringify({ v: 1, ok: true, data: data, truncated: false }))
      proc.finish(0)
      wait(20)
    }
    function test_change_icon_actions_follow_the_selected_scope() {
      var row = savedRow()
      adoptPanel.scopes = ["shared", "desktop", "local"]
      compare(adoptView.appActions(row, "shared"), ["remove", "forget", "exclude", "changeIcon"])
      compare(adoptView.appActions(row, "local"), ["remove", "keep", "exclude", "changeIcon"])
      compare(adoptView.iconScopeNote(row, "shared"), "iconScopeSave")
      compare(adoptView.iconScopeNote(row, "local"), "iconScopeOverride")
      // A machine-only entry must not reach a shared scope.
      row = savedRow({ preference_scope: "local", preference_scopes: ["shared", "local"],
        preference_actions: { shared: "install", local: "install" } })
      verify(adoptView.appActions(row, "shared").indexOf("changeIcon") < 0)
      verify(adoptView.appActions(row, "local").indexOf("changeIcon") > 0)
      compare(adoptView.iconScopeNote(row, "shared"), "iconScopeLocal")
      // A profile entry still decides this machine after the shared icon changes.
      row = savedRow({ preference_scope: "desktop", preference_scopes: ["shared", "desktop"],
        preference_actions: { shared: "install", desktop: "install" } })
      compare(adoptView.iconScopeNote(row, "shared"), "iconScopeSave iconScopeInactive")
      // Saving an icon would turn Keep removed into Keep installed.
      row = savedRow({ preference_scope: "desktop", preference_scopes: ["shared", "desktop"],
        preference_actions: { shared: "remove", desktop: "install" } })
      verify(adoptView.appActions(row, "shared").indexOf("changeIcon") < 0)
      compare(adoptView.iconScopeNote(row, "shared"), "iconScopeRemoved")
      compare(adoptView.canChangeIcon(savedRow({ desired: "remove" }), "shared"), false)
      compare(adoptView.canChangeIcon(savedRow({ protected: true }), "shared"), false)
      compare(adoptView.canChangeIcon(launcherRow(), "shared"), false)
    }
    function test_change_icon_reuses_the_picker_and_lists_deleted_files() {
      openSaved(savedRow())
      compare(dash.actions, ["back", "remove", "forget", "exclude", "changeIcon"])
      compare(dash.launcherPicking(dash.item), false)
      dash.action("changeIcon")
      wait(20)
      compare(dash.actions, ["back", "save"])
      compare(dash.focusedAction, "save")
      compare(dash.launcherIconMode, "existing")
      compare(dash.launcherIconFilter, "")
      compare(dash.launcherSuggestions(dash.item).length, 2)
      verify(!!find(function(o) { return o.label === "Themed" && o.visible }), "picker missing")
      compare(dash.actionLabel("save"), "TR:saveIcon")
      dash.launcherIconMode = "theme"
      dash.launcherIconName = "alpha"
      dash.action("save")
      compare(dash.pending, null)
      var saveArgs = ["apps", "remember", "launcher:Demo", "install", "shared", "--icon", "theme", "--icon-name", "alpha"]
      compare(MockBus.procs[MockBus.procs.length - 1].command.slice(-10), ["--dry-run"].concat(saveArgs))
      review({ icon: "alpha", removed_icons: [".config/omasync/icons/demo.png"], replaced_icons: [".local/demo.png"] })
      compare(dash.pending.args, reviewed(saveArgs))
      compare(dash.pending.notes, ["TR:opensTarget", "TR:usesIcon", "TR:deletesIcon", "TR:replacesIcon"])
      compare(dash.problem, "")
      // Back leaves the review, then the picker, then the details.
      dash.back()
      compare(dash.launcherIconEditing, true)
      compare(dash.launcherIconName, "alpha")
      dash.back()
      compare(dash.launcherIconEditing, false)
      compare(dash.item.name, "launcher:Demo")
      dash.action("changeIcon")
      dash.navigateBack()
      compare(dash.launcherIconEditing, false)
      dash.back()
      compare(dash.item, null)

      openSaved(savedRow())
      dash.action("forget")
      compare(dash.pending, null)
      review({ definition_id: "another entry" })
      compare(dash.pending.args, reviewed(["apps", "remember", "launcher:Demo", "forget", "shared"]))
      compare(dash.pending.notes.length, 2)
    }
    function test_every_custom_launcher_clear_is_reviewed() {
      // An unrecognized shortcut has no icon choices, but its saved PNG can still be deleted.
      var row = savedRow({ protected: true })
      delete row.icon_options
      openSaved(row)
      compare(dash.actions, ["back", "forget"])
      dash.action("forget")
      review({ removed_icons: [".config/omasync/icons/demo.png"] })
      compare(dash.pending.notes, ["TR:opensTarget", "TR:usesIcon", "TR:deletesIcon"])
    }
    function test_changing_the_scope_or_icon_drops_a_running_preview() {
      var changes = [
        function() { dash.setScope("local") },
        function() { dash.launcherIconMode = "default" },
        function() { dash.launcherIconName = "beta" }
      ]
      for (var i = 0; i < changes.length; i++) {
        openSaved(savedRow())
        dash.action("changeIcon")
        dash.launcherIconMode = "theme"
        dash.launcherIconName = "alpha"
        dash.setScope("shared")
        dash.action("save")
        changes[i]()
        compare(dash.previewContext, null)
        review()
        compare(dash.pending, null, "late reply confirmed for case " + i)
        compare(dash.problem, "")
        // Saving again reviews the new choice.
        dash.action("save")
        var args = review()
        compare(dash.pending.args, reviewed(args))
        compare(args[4], i === 0 ? "local" : "shared")
        compare(args[6], i === 1 ? "default" : "theme")
        if (i === 2) compare(args[8], "beta")
      }
    }
    function test_saving_something_else_than_shown_is_refused() {
      var cases = [
        ["existing", { definition_id: "another target" }],
        ["existing", { image_id: "another image" }],
        ["theme", { definition_id: "another target" }],
        ["existing", { review_token: "" }]
      ]
      for (var i = 0; i < cases.length; i++) {
        openSaved(savedRow())
        dash.action("changeIcon")
        dash.launcherIconMode = cases[i][0]
        dash.launcherIconName = "alpha"
        dash.action("save")
        review(cases[i][1])
        compare(dash.pending, null)
        verify(dash.problem !== "", "expected a refusal for case " + i)
        dash.back()
        compare(dash.launcherIconEditing, true)
      }
      // The image only matters when it is the one being saved.
      dash.launcherIconMode = "theme"
      dash.action("save")
      review({ image_id: "" })
      verify(!!dash.pending)
      openSaved(savedRow())
      dash.setScope("local")
      dash.action("exclude")
      review({ definition_id: "another target" })
      compare(dash.pending, null)
      verify(dash.problem !== "")
    }
    function test_change_icon_preselects_the_current_choice_and_blocks_other_scopes() {
      var row = savedRow()
      row.icon_options.mode = "default"
      row.icon_options.current = ""
      openSaved(row)
      dash.action("changeIcon")
      compare(dash.launcherIconMode, "default")
      compare(dash.canSaveLauncher(), true)

      row = savedRow({ preference_scope: "local", preference_scopes: ["local"], preference_actions: { local: "install" } })
      row.icon_options.mode = "theme"
      row.icon_options.current = "demo"
      // Only the first row carries the shared suggestion list.
      row.icon_options.suggestions = []
      openSaved(row)
      dash.entries = [savedRow(), row]
      dash.action("changeIcon")
      compare(dash.scope, "local")
      compare(dash.launcherIconMode, "theme")
      compare(dash.launcherIconName, "demo")
      compare(dash.launcherSuggestions(dash.item).length, 2)
      compare(dash.canSaveLauncher(), true)
      dash.setScope("shared")
      compare(dash.canSaveLauncher(), false)
      dash.action("save")
      compare(dash.pending, null)
      dash.item = null
      compare(dash.launcherIconEditing, false)
    }
    function test_dashboard_existing_mode_without_image_uses_theme_fallback() {
      MockBus.reset()
      dash.resetPanel()
      dash.tab = 2
      dash.item = null
      dash.detail = ""
      dash.problem = ""
      dash.pending = null
      dash.composing = false
      var row = launcherRow()
      row.icon_options.existing.available = false
      row.icon_options.current = "demo.png"
      dash.openRow(row)
      wait(20)
      compare(dash.launcherIconMode, "theme")
      compare(dash.launcherIconName, "demo")
    }
    function test_dashboard_theme_picker_keeps_filter_and_custom_name() {
      MockBus.reset()
      dash.resetPanel()
      dash.tab = 2
      dash.item = null
      dash.detail = ""
      dash.problem = ""
      dash.pending = null
      dash.composing = false
      var row = launcherRow()
      row.icon_options.suggestions = row.icon_options.suggestions.concat([
        { name: "beta", source: "user", active: true, preview: "" }
      ])
      dash.openRow(row)
      dash.launcherIconMode = "theme"
      dash.launcherIconFilter = "a"
      wait(20)
      compare(dash.launcherSuggestions(dash.item).length, 2)
      var alpha = find(function(o) { return o.label === "alpha" })
      verify(!!alpha, "alpha suggestion missing")
      alpha.clicked()
      wait(20)
      compare(dash.launcherIconName, "alpha")
      compare(dash.launcherIconFilter, "a")
      compare(dash.launcherSuggestions(dash.item).length, 2)
      alpha = find(function(o) { return o.label === "alpha" })
      verify(!!alpha, "alpha suggestion missing after select")
      alpha.clicked()
      wait(20)
      compare(dash.launcherIconName, "")
      compare(dash.launcherIconFilter, "a")
      compare(dash.launcherSuggestions(dash.item).length, 2)
      var field = find(function(o) { return o.maximumLength === 101 })
      verify(!!field, "theme icon field missing")
      compare(field.text, "a")
      field.text = "custom_1"
      field.textEdited()
      wait(20)
      compare(dash.launcherIconFilter, "custom_1")
      compare(dash.launcherIconName, "custom_1")
      compare(dash.launcherSuggestions(dash.item).length, 0)
      compare(dash.canSaveLauncher(), true)
      field.text = "custom.png"
      field.textEdited()
      compare(dash.canSaveLauncher(), false)
      dash.action("save")
      compare(dash.pending, null)
      field.text = ""
      field.textEdited()
      compare(dash.launcherIconName, "")
      compare(dash.launcherIconFilter, "")
      compare(dash.canSaveLauncher(), false)
    }
    function test_generated_message_does_not_undo_a_clear() {
      MockBus.reset()
      dash.item = null
      dash.detail = ""
      dash.problem = ""
      dash.pending = null
      var review = find(function(o) { return o.startEdits !== undefined })
      var files = [{ name: "a", code: " M" }]
      review.begin(files, [], files)
      dash.composing = true
      wait(20)
      var message = find(function(o) { return o.maximumLength === 200 && o.visible })
      var generator = null
      for (var i = 0; i < review.children.length; i++)
        if (review.children[i].maxStdoutBytes !== undefined) generator = review.children[i]
      verify(!!message && !!generator)
      function reply(text) { generator.succeeded(text, { reqId: review.genRequestId }) }
      review.startEdits = review.edits
      reply("First")
      compare(message.text, "First")
      review.startEdits = review.edits
      message.forceActiveFocus()
      message.clearText()
      compare(message.text, "")
      reply("Second")
      compare(message.text, "")
      dash.composing = false
    }
    function test_default_app_confirmation_carries_its_review() {
      dash.composing = false
      dash.info = { profile: "shared", profiles: ["shared"], defaults: [
        { name: "editor", current: "quill", saved: "plain", scope: "local", state: "changed", review_token: "t1" },
        { name: "agent", current: "", saved: "", scope: "", state: "unknown" }
      ] }
      var settings = find(function(o) { return o.defaultApps !== undefined })
      verify(!!settings)
      compare(settings.unsavedDefaults, 1)
      settings.show("defaultApps")
      settings.activate(settings.model[1])
      compare(dash.pending, null)
      settings.activate(settings.model[0])
      compare(dash.pending.args, ["defaults", "save", "editor", "--expect-review", "t1"])
      dash.setPending(null)
      settings.show("")
      dash.info = ({})
    }
    function test_dashboard_default_preview_uses_system_icon_lookup() {
      MockBus.reset()
      Quickshell.iconLookups = []
      Quickshell.iconPaths = ({
        "web-browser": "/usr/share/icons/hicolor/256x256/apps/web-browser.png",
        "utilities-terminal": "file:///usr/share/icons/hicolor/256x256/apps/utilities-terminal.svg"
      })
      dash.resetPanel()
      dash.tab = 2
      dash.item = null
      dash.detail = ""
      dash.problem = ""
      dash.pending = null
      dash.composing = false
      var row = launcherRow()
      dash.openRow(row)
      dash.launcherIconMode = "default"
      wait(20)
      compare(
        dash.launcherPreviewSource(dash.item),
        "file:///usr/share/icons/hicolor/256x256/apps/web-browser.png"
      )
      compare(Quickshell.iconLookups[Quickshell.iconLookups.length - 1], ["web-browser", true])

      var tui = launcherRow()
      tui.name = "launcher:Term"
      tui.display_name = "Term"
      tui.app_type = "tui"
      tui.icon_options.default = "utilities-terminal"
      dash.item = null
      dash.openRow(tui)
      dash.launcherIconMode = "default"
      wait(20)
      compare(
        dash.launcherPreviewSource(dash.item),
        "file:///usr/share/icons/hicolor/256x256/apps/utilities-terminal.svg"
      )
      compare(Quickshell.iconLookups[Quickshell.iconLookups.length - 1], ["utilities-terminal", true])

      dash.item.icon_options.default = "unknown-default"
      compare(dash.launcherPreviewSource(dash.item), "")
      dash.item.icon_options.default = "web-browser"
      Quickshell.iconPaths = ({ "utilities-terminal": "file:///usr/share/icons/hicolor/256x256/apps/utilities-terminal.svg" })
      compare(dash.launcherPreviewSource(dash.item), "")
      wait(20)
      var fallback = find(function(o) { return o.text === "N/A" && o.visible })
      verify(!!fallback, "N/A fallback label missing")
      Quickshell.iconPaths = ({
        "web-browser": "/usr/share/icons/hicolor/256x256/apps/web-browser.png",
        "utilities-terminal": "file:///usr/share/icons/hicolor/256x256/apps/utilities-terminal.svg"
      })
    }
  }
}
"""
        )
        p = subprocess.run(
            [
                str(QMLTESTRUNNER),
                "-input",
                str(qml_dir / "tst_launcher_adoption.qml"),
                "-import",
                str(qml_dir),
            ],
            cwd=qml_dir,
            env=test_phase2_panel.headless_qt_env(self.home),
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

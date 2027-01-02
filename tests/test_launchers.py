"""Web, terminal, and stock launchers: capture, creation, icons, and restore."""

import json
import os
import struct
import tomllib
import unittest

from support.images import PNG_1X1, PNG_1X1_OTHER
from support.sandbox import DotfilesCase, SandboxCase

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


class LauncherTests(SandboxCase):
    """Launcher types, saved definitions, and creation."""

    def test_launcher_types(self):
        cases = {
            "web": ('Exec=omarchy-launch-webapp "https://example.org/"', "web"),
            "handler": ("Exec=omarchy-webapp-handler-hey %u", "web"),
            "app": ("Exec=/usr/bin/chromium --app=https://example.org", "web"),
            "tui": ("Exec=omarchy-launch-tui btop\nTerminal=false", "tui"),
            "terminal": ("Exec=xdg-terminal-exec --app-id=TUI.tile -e gitui", "tui"),
            "stock": ("Exec=htop\nTerminal=true", "tui"),
            "native": ("Exec=localsend\n[Desktop Action Other]\nExec=omarchy-launch-tui htop", "native"),
            "invalid": ('Exec="unterminated', "unknown"),
            "inert": ("Exec=touch should-never-exist", "native"),
        }
        for title, (entry, _) in cases.items():
            self.write(f"{title}.desktop", f"[Desktop Entry]\n{entry}\n")
        actual = self.py("""
import apps,json
print(json.dumps({p.stem:apps.launcher_type(p) for p in apps.HOME.glob("*.desktop")}))
""")
        self.assertEqual(json.loads(actual), {title: kind for title, (_, kind) in cases.items()})
        self.assertFalse((self.base / "should-never-exist").exists())

    def test_launcher_exec_targets(self):
        fixtures = {
            "web": (
                'Exec=omarchy-launch-webapp "https://user:secret@example.org/app?token=1#frag"',
                "web",
                "https://example.org/app",
                "",
            ),
            "web_chrome": (
                "Exec=/usr/bin/chromium --app=https://example.org/page?x=1",
                "web",
                "https://example.org/page",
                "",
            ),
            "web_unclear": ("Exec=omarchy-webapp-handler-demo %u", "web", "", ""),
            "tui": (
                "Exec=omarchy-launch-tui --app-id=demo btop --sort",
                "tui",
                "btop",
                "btop",
            ),
            "tui_omarchy": ("Exec=omarchy launch tui --app-id=demo btop", "tui", "btop", "btop"),
            "tui_secret_args": (
                "Exec=omarchy-launch-tui mpv https://user:secret@media.example/live?token=1 --key=secret",
                "tui",
                "mpv",
                "mpv",
            ),
            "tui_absolute": (
                "Exec=/opt/sample/bin/mytui --flag\nTerminal=true",
                "tui",
                "mytui",
                "/opt/sample/bin/mytui",
            ),
            "tui_field_code": (
                "Exec=xdg-terminal-exec --app-id=TUI.tile -e %f --password=sample",
                "tui",
                "",
                "",
            ),
            "tui_quoted_args": ('Exec="client --token=sample"\nTerminal=true', "tui", "", ""),
            "tui_zsh": ("Exec=xdg-terminal-exec --app-id=TUI.tile -e zsh", "tui", "", ""),
            "web_webhook_upper": (
                "Exec=omarchy-launch-webapp https://HOOKS.SLACK.COM:443/services/T01/B01/" + "sample",
                "web",
                "https://hooks.slack.com:443",
                "",
            ),
            "web_userinfo_token_upper": (
                "Exec=omarchy-launch-webapp https://"
                + "0123456789abcdef" * 2
                + "@sample.SENTRY.IO:443/1234",
                "web",
                "https://sample.sentry.io:443",
                "",
            ),
            "web_userinfo_token": (
                "Exec=omarchy-launch-webapp https://"
                + "0123456789abcdef" * 2
                + "@sample.sentry.io/1234",
                "web",
                "https://sample.sentry.io",
                "",
            ),
            "tui_env": ("Exec=env API_TOKEN=secret mytui\nTerminal=true", "tui", "", ""),
            "tui_shell": ("Exec=sh -c 'mytui; true'\nTerminal=true", "tui", "", ""),
            "web_webhook": (
                "Exec=omarchy-launch-webapp https://hooks.slack.com/services/T0SAMPLE/B0SAMPLE/"
                + "sample" * 4,
                "web",
                "https://hooks.slack.com",
                "",
            ),
            "tui_xdg": ("Exec=xdg-terminal-exec --app-id=TUI.tile -e gitui", "tui", "gitui", "gitui"),
            "tui_terminal": ("Exec=htop\nTerminal=true", "tui", "htop", "htop"),
            "tui_agent": (
                "Exec=omarchy-agent --pick",
                "tui",
                "omarchy-agent",
                "omarchy-agent",
            ),
            "tui_unclear": ("Exec=omarchy-launch-tui", "tui", "", ""),
            "system": ("Exec=foot %U", "native", "foot", "foot"),
            "system_wrapper": (
                "Exec=omarchy-launch-browser %U",
                "native",
                "omarchy-launch-browser",
                "omarchy-launch-browser",
            ),
            "system_unclear": ("Name=Broken\nNo Exec", "unknown", "", ""),
            "web_long": (
                "Exec=omarchy-launch-webapp https://example.org/" + "a" * 400,
                "web",
                "long",
                "",
            ),
        }
        for name, (body, _kind, _target, _program) in fixtures.items():
            self.write(f"{name}.desktop", f"[Desktop Entry]\n{body}\n")
        actual = json.loads(
            self.py("""
import apps, json
results = {}
for p in sorted(apps.HOME.glob("*.desktop")):
    kind = apps.launcher_type(p)
    target, program = apps.launcher_exec_target(
        p, "tui" if kind == "tui" else "web" if kind == "web" else "native"
    )
    results[p.stem] = [kind, target, program, len(target)]
print(json.dumps(results))
""")
        )
        for name, (_body, kind, target, program) in fixtures.items():
            with self.subTest(fixture=name):
                got_kind, got_target, got_program, target_len = actual[name]
                self.assertEqual(got_kind, kind)
                if target == "long":
                    self.assertLessEqual(target_len, 300)
                    self.assertTrue(got_target.startswith("https://example.org/"))
                else:
                    self.assertEqual(got_target, target)
                self.assertEqual(got_program, program)

    def test_custom_web_capture_plan_repair_and_forget(self):
        self.write(".config/omasync/config.toml", "version=1\n# Preserve this comment\n")
        self.write(".config/omasync/profiles/laptop.toml", "[apps]\ninstall=[]\n")
        self.write(
            ".local/share/applications/Example.desktop",
            """[Desktop Entry]
Name=Example
Type=Application
Exec=omarchy-launch-webapp "https://example.org/a%%20b"
Icon=example
""",
        )
        self.write(".local/share/icons/hicolor/256x256/apps/example.png", PNG_1X1)
        result = self.py("""
import apps,configuration as c,launchers as l,json
from pathlib import Path
apps.OM=apps.HOME/"stock"
apps.defaults=lambda:set()
apps.catalog=lambda:{}
apps.launchers=lambda:set()
apps.run=lambda *a,**kw:""
calls=[]
def native(*args,**kw):
    if args[0]=="update-desktop-database":return
    calls.append(args[:4])
    dest=Path(kw['env']['HOME'])/'.local/share/applications/Example.desktop'
    dest.parent.mkdir(parents=True)
    dest.write_text('[Desktop Entry]\\nName=Example\\nType=Application\\nIcon=example\\nExec=omarchy-launch-webapp "https://example.org/a%%20b"\\n')
l.run=native
key="launcher:Example"
original=(l.ICONS/"example.png").read_bytes()
saved=c.remember(key,"install","shared")
assert c.plan()==[]
assert l.definitions(c.config())['Example'][1]['url']=='https://example.org/a%20b'
c.remember(key,"remove","laptop")
assert c.plan("laptop")[0]["kind"]=="remove" and not c.plan()
c.remember(key,"forget","laptop")
assert not c.plan("laptop")
file=l.DESKTOP/'Example.desktop'
file.write_text(file.read_text().replace("example.org","different.example"))
assert c.plan()[0]["app"]["change"]=="Launch target changed"
file.unlink()
(l.ICONS/'example.png').unlink()
assert c.plan()[0]["name"]==key
c.apply(None,lambda msg:None,lambda items:items)
assert not c.plan()
(l.ICONS/'example.png').write_bytes(b'corrupt')
assert c.plan()[0]["app"]["change"]
c.apply(None,lambda msg:None,lambda items:items)
assert not c.plan()
c.remember(key,"remove","shared")
c.apply(None,lambda msg:None,lambda items:items)
assert not file.exists() and not c.plan()
assert not (l.ICONS/'example.png').exists()
kept=l.HOME/saved["track_icon"]
assert kept.read_bytes()==original
assert c.remember(key,"forget","shared")["removed_icons"]==[saved["track_icon"]]
assert not kept.exists()
assert key not in [r["name"] for r in apps.inventory(c.config())]
print(json.dumps([saved["track_icon"],calls]))
""")
        path, calls = json.loads(result)
        self.assertEqual(path, ".config/omasync/icons/example.png")
        self.assertEqual(calls, [["omarchy", "webapp", "install", "Example"]] * 2)
        self.assertIn("# Preserve", (self.home / ".config/omasync/config.toml").read_text())

    def test_create_tui_and_local_favicon(self):
        self.py("""
import launchers as l,configuration as c
from pathlib import Path
calls=[]
def native(*args,**kw):
    if args[0]=="update-desktop-database":return
    calls.append(args)
    dest=Path(kw["env"]["HOME"])/".local/share/applications"/(args[3]+".desktop")
    dest.parent.mkdir(parents=True)
    dest.write_text("[Desktop Entry]")
l.run=native
l.favicon=lambda url: l.PNG+b"1234IHDR"+b"\\x00\\x00\\x00\\x01"*2
for args in [["web","Docs","https://example.org","","local"],["tui","Monitor","btop","terminal","shared","float"]]:
    l.create(args,["shared","local"],c.config(),lambda msg:None)
assert calls[1]==("omarchy","tui","install","Monitor","btop","float","terminal")
assert l.icon_source(l.definitions(c.config())["Docs"][1])==l.STATE/"icons/docs.png"
assert "Docs" not in c.SHARED.read_text()
assert not (c.CONFIG/"icons/docs.png").exists()
assert l.definitions(c.config())["Monitor"][1]["command"]=="btop"
""")

    def test_reject_unsafe_launchers(self):
        for title, url in [
            ("../Example", "https://example.org"),
            ("Docs", "file:///etc/passwd"),
            ("Docs", "https://secret@example.org/"),
            ("Docs", "https://example.org/\\nExec=bad"),
        ]:
            self.cli("apps", "create", "web", title, url, "browser", "--yes", fail=True)
        self.cli("apps", "create", "tui", "Test", "sh -c whoami", "terminal", "--yes", fail=True)
        self.assertFalse((self.home / ".config/omasync/config.toml").exists())
        self.write(
            ".local/share/applications/Test.desktop",
            "[Desktop Entry]\nName=Test\nType=Application\nIcon=test\nExec=sh -c 'echo test'\n",
        )
        self.write(
            ".config/omasync/config.toml", '[[launchers.web]]\nname="Test"\nurl="https://example.org"\n'
        )
        self.py("""
import launchers as l,configuration as c
assert not l.inspect_entry("Test")
row=l.metadata("Test",l.definitions(c.config())["Test"],True)
assert row["protected"] and row["change"]
""")
        self.write(
            ".config/omasync/config.toml",
            '[[launchers.web]]\nname="Test"\nurl="https://example.org"\nicon="../other.png"\n',
        )
        self.cli("validate", fail=True)

    def test_favicon_uses_only_origin_and_never_shares_local_override(self):
        self.write(
            ".config/omasync/local.toml",
            '[[launchers.web]]\nname="Docs"\nurl="https://private.example/"\n',
        )
        self.py("""
import configuration as c,launchers as l
from types import SimpleNamespace
c.apps.launchers=lambda:set()
calls=[]
def fetch(*args,**kw):
    calls.append(args[-1])
    return SimpleNamespace(returncode=0,stdout=b"not an image",stderr=b"")
l.run=fetch
assert l.favicon("https://example.org/path?query=private") is None
assert len(calls)==3 and all(url.startswith("https://example.org/") and "private" not in url for url in calls)
try: c.remember("launcher:Docs","install","shared")
except ValueError: pass
else: raise AssertionError("shared a local URL")
assert not c.SHARED.exists()
""")

    def test_launcher_cross_section_conflict_and_scope_overrides(self):
        self.write(
            ".config/omasync/config.toml",
            '[[launchers.web]]\nname = "Docs"\nurl = "https://shared.example/"\n'
            '[[launchers.tui]]\nname = "Stats"\ncommand = "top"\n',
        )
        self.write(
            ".config/omasync/profiles/laptop.toml",
            '[[launchers.web]]\nname = "Docs"\nurl = "https://laptop.example/"\n',
        )
        self.write(
            ".config/omasync/local.toml",
            '[machine]\nprofile = "laptop"\n'
            '[[launchers.web]]\nname = "Docs"\nurl = "https://local.example/"\n',
        )
        self.py("""
import configuration as c, launchers as l
c.apps.launchers = lambda: set()
conf, prov = c.config_with_provenance("laptop")
assert prov["launcher:Docs"] == {
    "actions_by_scope": {"shared": "install", "laptop": "install", "local": "install"},
    "scope": "local",
    "scopes": ["shared", "laptop", "local"],
    "inherited_scope": "laptop",
    "inherited_action": "install",
}
assert prov["launcher:Stats"] == {
    "actions_by_scope": {"shared": "install"},
    "scope": "shared",
    "scopes": ["shared"],
    "inherited_scope": "",
    "inherited_action": "",
}
c.remember("launcher:Docs", "forget", "local")
conf2, prov2 = c.config_with_provenance("laptop")
assert l.definitions(conf2)["Docs"][1]["url"] == "https://laptop.example/"
assert prov2["launcher:Docs"]["scope"] == "laptop"
assert prov2["launcher:Docs"]["inherited_scope"] == "shared"
assert prov2["launcher:Docs"]["inherited_action"] == "install"

# Reject cross-section conflict between stock and custom launchers (same-layer and cross-layer).
for layers in (
    [{"launchers": {"omarchy": {"install": ["Docs"]}, "web": [{"name": "Docs", "url": "https://x.example/"}]}}],
    [{"launchers": {"omarchy": {"remove": ["Stats"]}}}, {"launchers": {"tui": [{"name": "Stats", "command": "top"}]}}],
):
    try:
        c.merge(layers)
    except ValueError as exc:
        assert "launchers.omarchy" in str(exc)
    else:
        raise AssertionError("expected cross-section conflict error")
""")

    def test_custom_launcher_remove_inheritance_and_absent_regional_launchers(self):
        self.write(
            ".config/omasync/config.toml",
            '[launchers.omarchy]\nremove = ["Regional WebApp"]\n\n'
            '[[launchers.web]]\nname = "Docs"\nurl = "https://shared.example/"\nstate = "remove"\n',
        )
        self.write(
            ".config/omasync/profiles/laptop.toml",
            '[[launchers.web]]\nname = "Docs"\nurl = "https://laptop.example/"\n',
        )
        self.write(".config/omasync/local.toml", '[machine]\nprofile = "laptop"\n')
        self.py("""
import apps, configuration as c
apps.OM = apps.HOME / "stock"
apps.LOCAL_DB = apps.HOME / "pacman-local"
apps.APPLICATIONS = apps.HOME / "usr-apps"
apps.defaults = lambda: set()
apps.launchers = lambda: set()
apps.catalog = lambda: {}
apps.run = lambda *args, **kw: ""

conf, prov = c.config_with_provenance()
for view in ("user", "all"):
    rows = {r["name"]: r for r in apps.inventory(conf, view, provenance=prov)}
    docs = rows["launcher:Docs"]
    assert docs["desired"] == "install", view
    assert docs["preference_scope"] == "laptop", view
    assert docs["inherited_scope"] == "shared", view
    assert docs["inherited_action"] == "remove", view

    regional = rows["launcher:Regional WebApp"]
    assert regional["desired"] == "remove", view
    assert regional["installed"] is False, view
    assert regional["preference_scope"] == "shared", view
    assert regional["category_path"] == ["launchers", "web"], view

# Clearing an absent regional preference edits the stock table instead of failing in custom launchers.
c.remember("launcher:Regional WebApp", "forget", "shared")
assert c.load(c.SHARED)["launchers"]["omarchy"]["remove"] == []
""")

    def test_apply_refreshes_custom_icons(self):
        self.py("""
import configuration as c
from common import HOME

calls = []
c.apps.inventory = lambda config, provenance=None: []
c.shutil.which = lambda cmd: "/usr/bin/omarchy-theme-set-icons" if cmd == "omarchy-theme-set-icons" else None
orig_run = c.run
def fake_run(*args, **kw):
    if args == ("omarchy-theme-set-icons",):
        calls.append(args)
        return ""
    return orig_run(*args, **kw)
c.run = fake_run

# No custom icons yet -> skipped.
c.apply("shared", lambda msg: None, lambda items: items)
assert calls == [], calls

# Custom .svg.tpl present -> refreshed automatically after apply/setup.
tpl = HOME / ".config/omarchy/icons/papercraft/sample.svg.tpl"
tpl.parent.mkdir(parents=True, exist_ok=True)
tpl.write_text("<svg/>")
c.apply("shared", lambda msg: None, lambda items: items)
assert calls == [("omarchy-theme-set-icons",)], calls
""")

    def test_launch_target_describes_the_installed_shortcut(self):
        entry = "[Desktop Entry]\nName={0}\nType=Application\nTerminal=false\nExec={1}\n"
        for title, command in (
            ("Drifted", "xdg-terminal-exec --app-id=TUI.tile -e different"),
            ("Shell", "xdg-terminal-exec --app-id=TUI.tile -e sh"),
            ("Moved", "omarchy-launch-webapp https://new.example/?key=sample"),
        ):
            self.write(f".local/share/applications/{title}.desktop", entry.format(title, command))
        self.write(
            ".config/omasync/config.toml",
            '[[launchers.web]]\nname = "Moved"\nurl = "https://old.example/"\n'
            + "".join(
                f'[[launchers.tui]]\nname = "{title}"\ncommand = "cat"\nstyle = "tile"\n'
                for title in ("Drifted", "Absent")
            ),
        )
        self.py(
            """
import apps, configuration as c
apps.OM = apps.HOME / "stock"
apps.LOCAL_DB = apps.HOME / "pacman-local"
apps.APPLICATIONS = apps.HOME / "usr-apps"
apps._region = lambda: "global"
apps.defaults = lambda: set()
apps.catalog = lambda: {}
apps.launchers = lambda: set()
apps.run = lambda *args, **kw: ""
apps.shutil.which = lambda cmd: "/usr/bin/" + cmd if cmd in {"cat", "sh"} else None
rows = {r["name"]: r for r in apps.extras_inventory(c.config(), "launchers")}
drifted = rows["launcher:Drifted"]
assert drifted["change"] and drifted["launch_target"] == "different", drifted
assert drifted["launch_found"] is False, drifted
absent = rows["launcher:Absent"]
assert absent["launch_target"] == "cat" and absent["launch_found"] is True, absent
assert rows["launcher:Moved"]["launch_target"] == "https://new.example/", rows["launcher:Moved"]
shell = rows["launcher:Shell"]
assert shell["launch_target"] == "" and "launch_found" not in shell, shell
"""
        )


class LauncherCreationTests(SandboxCase):
    """Launchers created from terminal questions, and the icons they use."""

    # Write the same simple shortcut as Omarchy's own installers, and record the arguments.
    NATIVE = """#!/bin/sh
if [ "$1" = region ]; then echo us; exit 0; fi
apps="$HOME/.local/share/applications"
/bin/mkdir -p "$apps"
if [ "$1" = webapp ]; then
  run="omarchy-launch-webapp $4"; icon="$5"
else
  run="xdg-terminal-exec --app-id=TUI.$5 -e $4"; icon="$6"
fi
icon="${icon##*/}"
printf '[Desktop Entry]\nType=Application\nName=%s\nExec=%s\nIcon=%s\n' \
  "$3" "$run" "${icon%.png}" > "$apps/$3.desktop"
"""
    WEB = "[Desktop Entry]\nType=Application\nName={0}\nExec=omarchy-launch-webapp https://{1}/\nIcon={2}\n"
    SHORTCUTS = ".local/share/applications/"
    INSTALLED_ICONS = ".local/share/icons/hicolor/256x256/apps/"

    def setUp(self):
        super().setUp()
        self.env["OMARCHY_PATH"] = str(self.base / "stock")
        regions = self.base / "stock/default/regions/us"
        regions.mkdir(parents=True)
        (regions / "applications").write_text("")
        self.stub_bin("omarchy", self.NATIVE)
        self.stub_bin("update-desktop-database", 'echo "$1" >> "$HOME/refreshed"\n')
        self.stub_bin("curl", "exit 22\n")

    def create(self, *answers, refuse="", fail=False):
        """Answer the questions in order. Return the questions, confirmations, and result."""
        out = self.py(
            f"""
import builtins, configuration as c, json, launchers as l
answers, asked, confirmed = iter({answers!r}), [], []
def ask(prompt):
    asked.append(prompt)
    return next(answers)
def confirm(message):
    confirmed.append(message)
    if {refuse!r} and {refuse!r} in message:
        raise ValueError("Canceled")
builtins.input = ask
result = error = None
try:
    result = l.create([], c.profiles() + ["local"], c.config(), confirm, check=c.check_launcher_edit)
except ValueError as exc:
    error = str(exc)
assert next(answers, None) is None, "an answer was never used"
print(json.dumps([asked, confirmed, result, error]))
"""
        )
        asked, confirmed, result, error = json.loads(out)
        self.assertEqual(bool(error), fail, error)
        return asked, confirmed, error if fail else result

    def shortcut(self, title):
        return self.home / self.SHORTCUTS / f"{title}.desktop"

    def config(self, path="config.toml"):
        return tomllib.loads((self.home / ".config/omasync" / path).read_text())["launchers"]

    def test_web_launcher_with_blank_type_scope_and_icon(self):
        asked, confirmed, result = self.create("", "Docs", "https://docs.example/a?b=1", "", "")
        self.assertEqual(
            asked,
            [
                "Launcher type [web/terminal]: ",
                "Name: ",
                "HTTPS URL: ",
                "PNG path or theme icon name (blank for automatic): ",
                "Scope [shared/local] (default shared): ",
            ],
        )
        self.assertEqual(len(confirmed), 3)
        self.assertIn("Save Docs (https://docs.example/a?b=1) in shared", confirmed[0])
        self.assertIn("Look up a favicon", confirmed[1])
        self.assertIn("omarchy webapp install Docs", confirmed[2])
        self.assertEqual(result, {"name": "Docs", "scope": "shared", "preference": "install"})
        self.assertEqual(self.config(), {"web": [{"name": "Docs", "url": "https://docs.example/a?b=1"}]})
        self.assertIn("Icon=web-browser\n", self.shortcut("Docs").read_text())
        self.assertEqual((self.home / "refreshed").read_text().count("\n"), 1)

    def test_terminal_launcher_window_styles(self):
        for title, style, saved in (("Tiled", "", "tile"), ("Floating", "float", "float")):
            with self.subTest(saved):
                asked, confirmed, _result = self.create(
                    "terminal", title, "btop", style, "utilities-terminal", "shared"
                )
                self.assertIn("Executable name: ", asked)
                self.assertIn("Window style [tile/float]: ", asked)
                self.assertEqual(len(confirmed), 2)  # No favicon question.
                self.assertIn(f"--app-id=TUI.{saved} -e btop", self.shortcut(title).read_text())
                entry = next(item for item in self.config()["tui"] if item["name"] == title)
                self.assertEqual(entry["style"], saved)

    def test_png_path_from_home_is_copied_to_the_chosen_scope(self):
        self.write("Pictures/sample.png", PNG_1X1)
        _asked, _confirmed, result = self.create(
            "web", "Docs", "https://docs.example/", "~/Pictures/sample.png", "local"
        )
        self.assertNotIn("track_icon", result)
        self.assertEqual(self.config("local.toml")["web"][0]["icon"], "docs.png")
        self.assertEqual((self.home / ".local/state/omasync/icons/docs.png").read_bytes(), PNG_1X1)
        self.assertEqual((self.home / self.INSTALLED_ICONS / "docs.png").read_bytes(), PNG_1X1)
        self.assertFalse((self.home / ".config/omasync/config.toml").exists())

    def test_wrong_answers_and_cancellation_save_nothing(self):
        cases = (
            (("desktop", "Docs", "docs", "", ""), "", "Invalid scope or launcher type"),
            (("web", "Docs", "https://docs.example/", "", "elsewhere"), "", "Invalid scope"),
            (("web", "Docs", "http://docs.example/", "", ""), "", "HTTPS URL"),
            (("terminal", "Docs", "btop", "wide", "", ""), "", "tile or float"),
            (("web", "Docs", "https://docs.example/", "", ""), "Save Docs", "Canceled"),
            (("web", "Docs", "https://docs.example/", "", ""), "Look up", "Canceled"),
        )
        for answers, refuse, message in cases:
            with self.subTest(message=message, answers=answers):
                error = self.create(*answers, refuse=refuse, fail=True)[2]
                self.assertIn(message, error)
                self.assertFalse((self.home / ".config/omasync/config.toml").exists())
                self.assertFalse(self.shortcut("Docs").exists())

    def test_create_works_when_the_desktop_database_cannot_be_refreshed(self):
        self.stub_bin("update-desktop-database", "echo broken >&2\nexit 1\n")
        self.create("web", "Docs", "https://docs.example/", "web-browser", "")
        (self.base / "stubs/update-desktop-database").unlink()
        self.env["PATH"] = str(self.base / "stubs")
        self.create("web", "Notes", "https://notes.example/", "web-browser", "")
        self.assertTrue(self.shortcut("Docs").is_file() and self.shortcut("Notes").is_file())

    def favicon(self, served=None):
        """Serve these files from a local curl stand-in and return the chosen image."""
        for name in ("apple-touch-icon.png", "favicon.png", "favicon.ico"):
            (self.home / name).unlink(missing_ok=True)
        for name, data in (served or {}).items():
            self.write(name, data)
        self.stub_bin(
            "curl", 'for url; do :; done\n/bin/cat "$HOME/${url##*/}" 2>/dev/null || exit 22\n'
        )
        out = self.py("""
import launchers as l
data = l.favicon("https://docs.example/private?token=1")
print(data.hex() if data else None)
""").strip()
        return None if out == "None" else bytes.fromhex(out)

    @staticmethod
    def ico(*images):
        """Build an ICO file with one directory entry for each image."""
        offset = 6 + 16 * len(images)
        entries = b""
        for data in images:
            entries += bytes((1, 1, 0, 0)) + struct.pack("<HHII", 1, 32, len(data), offset)
            offset += len(data)
        return struct.pack("<HHH", 0, 1, len(images)) + entries + b"".join(images)

    def test_favicon_reads_png_files_and_icons_that_contain_one(self):
        bitmap = b"\x28\x00\x00\x00" + b"\x00" * 60
        self.assertEqual(self.favicon({"favicon.ico": self.ico(PNG_1X1)}), PNG_1X1)
        self.assertEqual(self.favicon({"favicon.ico": self.ico(bitmap, PNG_1X1)}), PNG_1X1)
        # A page sent instead of an image does not stop the search.
        self.assertEqual(
            self.favicon({"apple-touch-icon.png": b"<html>", "favicon.png": PNG_1X1_OTHER}),
            PNG_1X1_OTHER,
        )

    def test_unusable_favicons_are_ignored(self):
        bitmap = b"\x28\x00\x00\x00" + b"\x00" * 60
        whole = self.ico(PNG_1X1)
        self.assertIsNone(self.favicon())
        for reason, data in {
            "bitmap only": self.ico(bitmap),
            "header only": whole[:6],
            "cut inside the directory": whole[:14],
            "cut before the image": whole[:22],
            "cut inside the image header": whole[:34],
            "no images": self.ico(),
            "empty": b"",
        }.items():
            with self.subTest(reason):
                self.assertIsNone(self.favicon({"favicon.ico": data}))

    def test_favicon_survives_a_failed_or_slow_download(self):
        self.py(f"""
import launchers as l, subprocess
from common import RunResult
outcomes = []
def fetch(*args, **kw):
    outcome = outcomes.pop(0)
    if isinstance(outcome, Exception):
        raise outcome
    return outcome
l.run = fetch
slow, failed = subprocess.TimeoutExpired("curl", 8), RunResult(28, b"partial", b"")
found = RunResult(0, {PNG_1X1!r}, b"")
outcomes[:] = [slow, failed, found]
assert l.favicon("https://docs.example/") == {PNG_1X1!r}
outcomes[:] = [ValueError("too much output"), FileNotFoundError("curl"), slow]
assert l.favicon("https://docs.example/") is None
assert not outcomes
""")

    def update_icon(self, title, icon, *, local=False):
        entry = {"name": title, "url": f"https://{title.lower()}.example/", "icon": icon}
        if local:
            entry["_local"] = True
        out = self.py(f"import launchers as l; print(l.update_icon({title!r}, 'web', {entry!r}))")
        return out.strip() == "True"

    def test_update_icon_changes_only_recognized_custom_launchers(self):
        path = self.write(self.SHORTCUTS + "Docs.desktop", self.WEB.format("Docs", "docs.example", "a"))
        self.assertTrue(self.update_icon("Docs", "b"))
        self.assertEqual(path.read_text(), self.WEB.format("Docs", "docs.example", "b"))
        self.assertFalse(self.update_icon("Docs", "b"))  # Nothing left to change.
        self.assertFalse(self.update_icon("Absent", "b"))

        unrecognized = path.read_text() + "MimeType=text/plain;\n"
        path.write_text(unrecognized)
        self.assertFalse(self.update_icon("Docs", "c"))
        self.assertEqual(path.read_text(), unrecognized)

        # Omarchy can later ship a launcher with the same name.
        path.write_text(self.WEB.format("Docs", "docs.example", "b"))
        stock = self.base / "stock/applications/Docs.desktop"
        stock.parent.mkdir()
        stock.write_text("[Desktop Entry]\n")
        self.assertFalse(self.update_icon("Docs", "c"))
        self.assertEqual(path.read_text(), self.WEB.format("Docs", "docs.example", "b"))

    def test_update_icon_ignores_a_damaged_saved_image(self):
        before = self.WEB.format("Docs", "docs.example", "a")
        path = self.write(self.SHORTCUTS + "Docs.desktop", before)
        installed = self.home / self.INSTALLED_ICONS / "docs.png"
        self.assertFalse(self.update_icon("Docs", "docs.png"))  # Missing.
        saved = self.write(".config/omasync/icons/docs.png", b"not an image")
        self.assertFalse(self.update_icon("Docs", "docs.png"))
        self.assertEqual(path.read_text(), before)
        self.assertFalse(installed.exists())
        saved.write_bytes(PNG_1X1)
        self.assertTrue(self.update_icon("Docs", "docs.png"))
        self.assertEqual(installed.read_bytes(), PNG_1X1)
        self.assertIn("Icon=docs\n", path.read_text())

    def test_saving_a_shared_launcher_locally_copies_its_image(self):
        shared = '[[launchers.web]]\nname = "Docs"\nurl = "https://docs.example/"\nicon = "docs.png"\n'
        config = self.write(".config/omasync/config.toml", shared)
        saved = self.write(".config/omasync/icons/docs.png", PNG_1X1)
        result = json.loads(
            self.py("""
import configuration as c, json
print(json.dumps(c.remember("launcher:Docs", "install", "local")))
""")
        )
        self.assertNotIn("track_icon", result)  # Local images stay out of the dotfiles.
        self.assertEqual((self.home / ".local/state/omasync/icons/docs.png").read_bytes(), PNG_1X1)
        self.assertEqual(self.config("local.toml")["web"][0]["icon"], "docs.png")
        self.assertEqual((config.read_text(), saved.read_bytes()), (shared, PNG_1X1))

    def test_icon_is_kept_when_another_launcher_cannot_be_checked(self):
        self.write(self.SHORTCUTS + "Docs.desktop", self.WEB.format("Docs", "docs.example", "docs"))
        icon = self.write(self.INSTALLED_ICONS + "docs.png", PNG_1X1)

        def users():
            out = self.py(f"""
import json, launchers as l
from pathlib import Path
target, own = Path({str(icon)!r}), l.DESKTOP / "Docs.desktop"
try:
    found = l.icon_users(target, own)
except ValueError as exc:
    found = str(exc)
print(json.dumps([found, l.deletable_icon(target, own)]))
""")
            return json.loads(out)

        self.assertEqual(users(), [[], True])
        big = self.write(self.SHORTCUTS + "Big.desktop", b"[Desktop Entry]\n" + b"#" * 1_000_000)
        problem, deletable = users()
        self.assertIn("Big.desktop: it is too large.", problem)
        self.assertFalse(deletable)
        big.write_text("[Desktop Entry]\nIcon=docs\n")
        self.assertEqual(users(), [["Big"], False])

    @unittest.skipIf(os.geteuid() == 0, "root can read every folder")
    def test_unreadable_icon_folders_are_reported_or_skipped(self):
        icon = self.write(self.INSTALLED_ICONS + "docs.png", PNG_1X1)
        closed = self.home / ".local/share/icons/hicolor/48x48"
        closed_set = self.home / ".config/omarchy/icons/closed"
        self.write(".config/omarchy/icons/open/sample.svg", "<svg/>")
        for folder in (closed, closed_set):
            folder.mkdir(parents=True)
            folder.chmod(0)
            self.addCleanup(folder.chmod, 0o700)
        self.py(f"""
import launchers as l
from pathlib import Path
target = Path({str(icon)!r})
try:
    l.icon_users(target)
except ValueError as exc:
    assert "Cannot check every file" in str(exc), exc
else:
    raise AssertionError("ignored a folder that could hide a user of this icon")
assert not l.deletable_icon(target)
# A theme that cannot be read only loses its own suggestions.
assert [item["name"] for item in l.icon_suggestions()] == ["sample"]
""")

    def test_icon_previews_come_from_user_and_built_in_sets(self):
        self.write(".config/omarchy/icons/mine/alpha.svg", "<svg/>")
        self.write(".config/omarchy/icons/mine/large.svg", "x" * 1_000_001)
        self.write(".config/omarchy/icons/mine/template.svg.tpl", "<svg/>")
        builtin = self.base / "stock/icons/papercraft"
        builtin.mkdir(parents=True)
        (builtin / "alpha.svg").write_text("<svg/>")
        (builtin / "beta.svg").write_text("<svg/>")
        (builtin / "linked.svg").symlink_to(builtin / "beta.svg")
        code = (
            "import json, launchers as l; "
            "print(json.dumps({i['name']: [i['source'], i['active'], i['preview']] "
            "for i in l.icon_suggestions()}))"
        )
        self.assertEqual(
            json.loads(self.py(code)),
            {
                "alpha": ["user", True, ".config/omarchy/icons/mine/alpha.svg"],
                "beta": ["built-in", True, str(builtin / "beta.svg")],
                "large": ["user", False, ""],
                "template": ["user", False, ""],
            },
        )
        # An icon already rendered in the theme's colors is the best preview.
        rendered = ".local/state/omarchy/current/icons/template.svg"
        self.write(rendered, "<svg/>")
        self.assertEqual(json.loads(self.py(code))["template"], ["user", False, rendered])


class StockLauncherTests(SandboxCase):
    """[launchers.omarchy] preferences and stock launcher restoration."""

    def test_launchers_omarchy_merges_across_layers(self):
        self.write(
            ".config/omasync/config.toml",
            "version = 1\n"
            "[launchers.omarchy]\n"
            'install = ["Maps", "Calendar"]\n'
            'remove = ["Mail"]\n'
            'ignore = ["News"]\n'
            '[[launchers.web]]\nname = "Docs"\nurl = "https://shared.example/"\n'
            '[[launchers.tui]]\nname = "Monitor"\ncommand = "btop"\n',
        )
        self.write(
            ".config/omasync/profiles/laptop.toml",
            "version = 1\n"
            "[launchers.omarchy]\n"
            'remove = ["Maps"]\n'
            'install = ["Mail"]\n'
            'ignore = ["Calendar"]\n'
            '[[launchers.web]]\nname = "Docs"\nurl = "https://laptop.example/"\n',
        )
        self.write(
            ".config/omasync/local.toml",
            'version = 1\n[machine]\nprofile = "laptop"\n[launchers.omarchy]\ninstall = ["Maps"]\n',
        )
        self.py("""
import configuration as c, launchers as l
conf, prov = c.config_with_provenance("laptop")
stock = l.stock_preferences(conf)
assert set(stock["install"]) == {"Maps", "Mail"}, stock
assert stock["remove"] == []
assert set(stock["ignore"]) == {"News", "Calendar"}, stock
assert l.definitions(conf)["Docs"][1]["url"] == "https://laptop.example/"
assert set(l.definitions(conf)) == {"Docs", "Monitor"}
assert prov["launcher:Maps"] == {
    "actions_by_scope": {"shared": "install", "laptop": "remove", "local": "install"},
    "scope": "local",
    "scopes": ["shared", "laptop", "local"],
    "inherited_scope": "laptop",
    "inherited_action": "remove",
}
assert prov["launcher:Maps"]["scope"] == "local"
assert prov["launcher:Mail"] == {
    "actions_by_scope": {"shared": "remove", "laptop": "install"},
    "scope": "laptop",
    "scopes": ["shared", "laptop"],
    "inherited_scope": "shared",
    "inherited_action": "remove",
}
assert prov["launcher:Calendar"] == {
    "actions_by_scope": {"shared": "install", "laptop": "ignore"},
    "scope": "",
    "scopes": ["shared"],
    "inherited_scope": "",
    "inherited_action": "",
}
""")

    def test_conflicts_and_stock_protections(self):
        self.write(
            "stock/applications/Discord.desktop",
            "[Desktop Entry]\nName=Discord\nType=Application\nExec=omarchy-launch-webapp https://discord.example/\n",
        )
        self.write(
            ".config/omasync/config.toml",
            '[launchers.omarchy]\ninstall = ["Docs"]\n'
            '[[launchers.web]]\nname = "Docs"\nurl = "https://x.example/"\n',
        )
        self.py("""
import configuration as c, launchers as l, apps
c.launchers.OM = c.HOME / "stock"
apps.OM = apps.HOME / "stock"
try:
    c.config()
except ValueError as exc:
    assert "launchers.omarchy" in str(exc) and "launchers" in str(exc), exc
else:
    raise AssertionError("expected stock/custom conflict")
""")
        self.write(
            ".config/omasync/config.toml",
            '[launchers.omarchy]\nremove = ["Stats"]\n',
        )
        self.write(
            ".config/omasync/profiles/laptop.toml",
            '[[launchers.tui]]\nname = "Stats"\ncommand = "top"\n',
        )
        self.write(".config/omasync/local.toml", '[machine]\nprofile = "laptop"\n')
        self.py("""
import configuration as c, launchers as l, apps
c.launchers.OM = c.HOME / "stock"
apps.OM = apps.HOME / "stock"
try:
    c.config("laptop")
except ValueError as exc:
    assert "launchers.omarchy" in str(exc), exc
else:
    raise AssertionError("expected cross-layer stock/custom conflict")
""")
        self.write(
            ".config/omasync/config.toml",
            '[[launchers.web]]\nname = "Discord"\nurl = "https://discord.example/"\n',
        )
        self.py("""
import configuration as c, launchers as l, apps
c.launchers.OM = c.HOME / "stock"
apps.OM = apps.HOME / "stock"
try:
    c.config()
except ValueError as exc:
    assert "launchers.omarchy" in str(exc), exc
else:
    raise AssertionError("expected stock-name protection for custom launchers")
""")
        self.write(
            ".config/omasync/config.toml",
            '[launchers.omarchy]\ninstall = ["../Bad"]\n',
        )
        self.py("""
import configuration as c
try:
    c.config()
except ValueError as exc:
    assert "desktop filename" in str(exc), exc
else:
    raise AssertionError("expected unsafe stock launcher name rejection")
""")

    def test_webapps_is_an_unknown_section_in_every_layer(self):
        self.py("""
import apps, configuration as c
apps.OM = apps.HOME / "stock"
apps.launchers = lambda: {"Maps"}
files = [c.SHARED, c.CONFIG / "profiles/laptop.toml", c.LOCAL]
for file in files:
    file.parent.mkdir(parents=True, exist_ok=True)
old = '[webapps]\\ninstall = ["Maps"]\\n'
base = {c.LOCAL: '[machine]\\nprofile = "laptop"\\n[repository]\\npath = "~/.dots"\\n[checkpoints]\\nmodel = "a/b"\\n'}
for bad in files:
    for file in files:
        file.write_text(base.get(file, "version = 1\\n"))
    assert c.config_with_provenance() == ({}, {})
    text = bad.read_text() + old
    bad.write_text(text)
    scope = {c.SHARED: "shared", c.LOCAL: "local"}.get(bad, "laptop")
    for call in (
        c.config,
        c.config_with_provenance,
        lambda: c.remember("launcher:Maps", "ignore", scope, dry_run=True),
        lambda: c.remember("launcher:Maps", "ignore", scope),
    ):
        try:
            call()
        except ValueError as exc:
            assert "Unknown section: webapps" in str(exc), exc
        else:
            raise AssertionError(f"expected {bad} to be rejected")
    assert bad.read_text() == text
""")

    def test_writes_preserve_the_rest_of_the_file(self):
        self.py("""
import apps, configuration as c, launchers as l
apps.OM = apps.HOME / "stock"
l.OM = apps.HOME / "stock"
apps.launchers = lambda: {"Discord", "Maps"}
c.SHARED.parent.mkdir(parents=True, exist_ok=True)
c.SHARED.write_text(
    '# Preserve comment\\n'
    '[[launchers.web]]\\nname = "Docs"\\nurl = "https://docs.example/"\\n'
)
c.remember("launcher:Discord", "install", "shared")
text = c.SHARED.read_text()
assert "[launchers.omarchy]" in text, text
assert "# Preserve comment" in text, text
data = c.load(c.SHARED)
assert data["launchers"]["omarchy"]["install"] == ["Discord"], data
assert data["launchers"]["web"][0]["name"] == "Docs", data
c.remember("launcher:Discord", "remove", "shared")
data = c.load(c.SHARED)
assert data["launchers"]["omarchy"]["install"] == [], data
assert data["launchers"]["omarchy"]["remove"] == ["Discord"], data
""")
        self.py("""
import apps, configuration as c, launchers as l
apps.OM = apps.HOME / "stock"
l.OM = apps.HOME / "stock"
apps.launchers = lambda: set()
c.SHARED.write_text(
    '[launchers.omarchy]\\nremove = ["Regional WebApp"]\\n'
    '[[launchers.web]]\\nname = "Docs"\\nurl = "https://shared.example/"\\n'
)
c.remember("launcher:Regional WebApp", "forget", "shared")
data = c.load(c.SHARED)
assert data["launchers"]["omarchy"]["remove"] == [], data
assert data["launchers"]["web"][0]["name"] == "Docs", data

# A stock preference inherited from shared config routes to stock in a profile file.
c.SHARED.write_text('[launchers.omarchy]\\nremove = ["Regional WebApp"]\\n')
c.LOCAL.write_text('version = 1\\n[machine]\\nprofile = "shared"\\n')
profile = c.CONFIG / "profiles/laptop.toml"
profile.parent.mkdir(parents=True, exist_ok=True)
profile.write_text('version = 1\\n')
c.remember("launcher:Regional WebApp", "install", "laptop")
text = profile.read_text()
assert "[launchers.omarchy]" in text, text
assert "[[launchers.web]]" not in text, text
assert c.load(profile)["launchers"]["omarchy"]["install"] == ["Regional WebApp"]
assert c.load(c.SHARED)["launchers"]["omarchy"]["remove"] == ["Regional WebApp"]
""")

    def test_stock_launcher_plan_and_restore(self):
        self.write(
            "stock/applications/Discord.desktop",
            "[Desktop Entry]\nName=Discord\nType=Application\n"
            "Exec=omarchy-launch-webapp https://discord.example/\nIcon=web-browser\n",
        )
        self.write(".config/omasync/config.toml", '[launchers.omarchy]\ninstall = ["Discord"]\n')
        self.py("""
import apps, configuration as c, launchers as l
apps.OM = apps.HOME / "stock"
l.OM = apps.HOME / "stock"
apps.LOCAL_DB = apps.HOME / "pacman-local"
apps.APPLICATIONS = apps.HOME / "usr-apps"
apps.defaults = lambda: set()
apps.launchers = lambda: {"Discord"}
apps.catalog = lambda: {}
c.shutil.which = lambda cmd: None
def fake_run(*args, **kw):
    if args[:2] == ("pacman", "-Q"):
        return ""
    if args[:2] == ("pacman", "-Qqe"):
        return ""
    return ""
apps.run = fake_run

conf, prov = c.config_with_provenance()
rows = {r["name"]: r for r in apps.inventory(conf, "all", provenance=prov)}
row = rows["launcher:Discord"]
assert row["installed"] is False, row
assert row["desired"] == "install", row
assert row["stock_launcher"] is True, row
assert row["default"] is True, row
assert row["protected"] is False, row
assert row["installer_kind"] == "launcher", row
assert row["category_path"] == ["launchers", "web"], row
assert row["preference_scope"] == "shared", row
ops = c.plan()
assert any(o["kind"] == "install" and o["name"] == "launcher:Discord" for o in ops), ops

c.apply(None, lambda msg: None, lambda items: items)
dest = c.HOME / ".local/share/applications/Discord.desktop"
assert dest.is_file(), "stock launcher was not restored"
assert dest.read_text() == (c.HOME / "stock/applications/Discord.desktop").read_text()
conf, prov = c.config_with_provenance()
rows = {r["name"]: r for r in apps.inventory(conf, "all", provenance=prov)}
assert rows["launcher:Discord"]["installed"] is True
assert c.plan() == []

# Preferences remove and restore the same stock shortcut.
c.SHARED.write_text('[launchers.omarchy]\\nremove = ["Discord"]\\n')
conf, prov = c.config_with_provenance()
rows = {r["name"]: r for r in apps.inventory(conf, "all", provenance=prov)}
assert rows["launcher:Discord"]["desired"] == "remove"
ops = c.plan()
assert any(o["kind"] == "remove" and o["name"] == "launcher:Discord" for o in ops), ops
c.apply(None, lambda msg: None, lambda items: items)
assert not dest.exists()
c.SHARED.write_text('[launchers.omarchy]\\ninstall = ["Discord"]\\n')
conf, prov = c.config_with_provenance()
rows = {r["name"]: r for r in apps.inventory(conf, "all", provenance=prov)}
assert rows["launcher:Discord"]["desired"] == "install"
c.apply(None, lambda msg: None, lambda items: items)
assert dest.is_file()

# Absent regional stock preferences remain stock rows and clear through the stock table.
apps.launchers = lambda: set()
c.SHARED.write_text('[launchers.omarchy]\\nremove = ["Regional WebApp"]\\n')
conf, prov = c.config_with_provenance()
rows = {r["name"]: r for r in apps.inventory(conf, "all", provenance=prov)}
regional = rows["launcher:Regional WebApp"]
assert regional["desired"] == "remove", regional
assert regional["stock_launcher"] is True, regional
assert regional["category_path"] == ["launchers", "web"], regional
c.remember("launcher:Regional WebApp", "forget", "shared")
assert c.load(c.SHARED)["launchers"]["omarchy"]["remove"] == []
""")

    def test_system_stock_launcher_preferences_and_restore(self):
        self.write(
            "stock/applications/SampleTerminal.desktop",
            "[Desktop Entry]\nName=Sample Terminal\nType=Application\nExec=sample-terminal\n"
            "Terminal=false\nCategories=System;\n",
        )
        self.write(
            ".config/omasync/config.toml",
            '[launchers.omarchy]\ninstall = ["SampleTerminal"]\n',
        )
        self.py("""
import apps, configuration as c, launchers as l
apps.OM = apps.HOME / "stock"
l.OM = apps.HOME / "stock"
apps.LOCAL_DB = apps.HOME / "pacman-local"
apps.APPLICATIONS = apps.HOME / "usr-apps"
apps.defaults = lambda: set()
apps.launchers = lambda: {"SampleTerminal"}
apps.catalog = lambda: {}
c.shutil.which = lambda cmd: None
apps.shutil.which = lambda cmd: "/usr/bin/" + cmd if cmd == "sample-terminal" else None
apps.run = lambda *args, **kw: ""

conf, prov = c.config_with_provenance()
rows = apps.inventory(conf, "all", provenance=prov)
by_name = {r["name"]: r for r in rows}
row = by_name["launcher:SampleTerminal"]
assert row["category_path"] == ["launchers", "system"], row
assert row["display_name"] == "Sample Terminal", row
assert row["installed"] is False and row["default"] is True and row["stock_launcher"] is True
assert row["desired"] == "install" and row["protected"] is False
assert row["launch_target"] == "sample-terminal" and row["launch_found"] is True, row
assert apps.lookup(rows, "Sample Terminal")["name"] == "launcher:SampleTerminal"
assert apps.lookup(rows, "SampleTerminal")["name"] == "launcher:SampleTerminal"
assert apps.lookup(rows, "launcher:SampleTerminal")["name"] == "launcher:SampleTerminal"

ops = c.plan()
assert any(o["kind"] == "install" and o["name"] == "launcher:SampleTerminal" for o in ops), ops
c.apply(None, lambda msg: None, lambda items: items)
dest = c.HOME / ".local/share/applications/SampleTerminal.desktop"
assert dest.is_file(), "stock system launcher was not restored"
assert dest.read_text() == (c.HOME / "stock/applications/SampleTerminal.desktop").read_text()
conf, prov = c.config_with_provenance()
rows = {r["name"]: r for r in apps.inventory(conf, "all", provenance=prov)}
assert rows["launcher:SampleTerminal"]["installed"] is True
assert rows["launcher:SampleTerminal"]["launch_found"] is True

c.remember("launcher:SampleTerminal", "remove", "shared")
conf, prov = c.config_with_provenance()
rows = {r["name"]: r for r in apps.inventory(conf, "all", provenance=prov)}
assert rows["launcher:SampleTerminal"]["desired"] == "remove"
c.apply(None, lambda msg: None, lambda items: items)
assert not dest.exists()
c.remember("launcher:SampleTerminal", "forget", "shared")
assert c.load(c.SHARED)["launchers"]["omarchy"]["remove"] == []
""")


class LauncherAdoptionTests(DotfilesCase):
    """Theme-aware adoption of unmanaged web and terminal launchers."""

    def setUp(self):
        super().setUp()
        self.fake_pacman()
        self.omarchy = self.base / "fake-omarchy"
        self.write(".config/omasync/config.toml", "version = 1\n")
        self.write(
            ".local/share/applications/Demo.desktop",
            DESKTOP,
        )
        self.write(".local/share/icons/hicolor/256x256/apps/demo.png", PNG_1X1)
        self.write(".config/omarchy/icons/papercraft/demo.svg.tpl", "<svg/>")
        self.write(
            ".local/state/omarchy/current/icons/demo.svg",
            "<svg/>",
        )
        self.write(".local/state/omarchy/current/icons.name", "papercraft\n")
        (self.omarchy / "icons/papercraft").mkdir(parents=True)
        (self.omarchy / "icons/papercraft/alpha.svg.tpl").write_text("<svg/>")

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
        self.assertEqual(panel_env["v"], 1)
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
        self.write(".local/share/icons/hicolor/256x256/apps/legacy.png", PNG_1X1)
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


if __name__ == "__main__":
    unittest.main()

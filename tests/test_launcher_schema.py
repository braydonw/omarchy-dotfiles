"""Tests for [launchers.omarchy] and stock launcher restoration."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class LauncherSchema(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name) / "home"
        self.home.mkdir()
        self.env = {
            **os.environ,
            "HOME": str(self.home),
            "XDG_CONFIG_HOME": str(self.home / ".config"),
            "PYTHONDONTWRITEBYTECODE": "1",
        }

    def write(self, path, data):
        file = self.home / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(data)
        return file

    def py(self, code):
        proc = subprocess.run(
            [sys.executable, "-c", f"import sys;sys.path.insert(0,{str(ROOT / 'lib')!r});" + code],
            check=False,
            env=self.env,
            stdin=subprocess.DEVNULL,
            text=True,
            capture_output=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        return proc.stdout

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


if __name__ == "__main__":
    unittest.main()

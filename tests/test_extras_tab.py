"""Backend Apps and Extras inventory split for the Extras tab."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "lib"


class ExtrasInventoryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.home = self.base / "home"
        self.home.mkdir()
        self.env = {
            **os.environ,
            "HOME": str(self.home),
            "XDG_CONFIG_HOME": str(self.home / ".config"),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_AUTHOR_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "test@example.invalid",
            "GIT_COMMITTER_NAME": "Test",
            "GIT_COMMITTER_EMAIL": "test@example.invalid",
            "PYTHONDONTWRITEBYTECODE": "1",
        }

    def write(self, path, text):
        target = self.home / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
        return target

    def git(self, cwd, *args):
        proc = subprocess.run(
            ["git", "-C", str(cwd), *args],
            env=self.env,
            check=True,
            capture_output=True,
            text=True,
        )
        return proc.stdout.strip()

    def make_git_extra(self, path, origin, files):
        path.mkdir(parents=True, exist_ok=True)
        self.git(path, "init", "-q", "-b", "main")
        for rel, content in files.items():
            target = path / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content)
        self.git(path, "add", "-A")
        self.git(path, "commit", "-q", "-m", "Initial")
        self.git(path, "remote", "add", "origin", origin)
        self.git(path, "update-ref", "refs/remotes/origin/main", "HEAD")

    def py(self, code):
        proc = subprocess.run(
            [sys.executable, "-c", f"import sys;sys.path.insert(0,{str(LIB)!r});" + code],
            check=False,
            cwd=self.base,
            env=self.env,
            stdin=subprocess.DEVNULL,
            text=True,
            capture_output=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        return proc.stdout

    def seed_inventory(self):
        self.write("stock/default/regions/global/applications", "Maps\nfoot\n")
        self.write(
            "stock/applications/Maps.desktop",
            "[Desktop Entry]\nName=Maps\nType=Application\n"
            "Exec=omarchy-launch-webapp https://maps.example/\n",
        )
        self.write(
            "stock/applications/foot.desktop",
            "[Desktop Entry]\nName=Foot\nType=Application\nExec=foot\nTerminal=false\n"
            "Categories=System;TerminalEmulator;\n",
        )
        self.write(
            ".local/share/applications/Docs.desktop",
            "[Desktop Entry]\nName=Docs\nType=Application\n"
            "Exec=omarchy-launch-webapp https://docs.example/\nIcon=web-browser\n",
        )
        self.write(
            ".local/share/applications/Unlisted.desktop",
            "[Desktop Entry]\nName=Unlisted\nType=Application\n"
            "Exec=omarchy-launch-tui htop\nIcon=utilities-terminal\n",
        )
        self.write(
            ".local/share/applications/com.example.UrlHandler.desktop",
            "[Desktop Entry]\nName=Example URL Handler\nType=Application\n"
            "Exec=/usr/bin/example-url %U\nNoDisplay=true\n",
        )
        self.write(
            ".local/share/applications/Native Tool.desktop",
            "[Desktop Entry]\nName=Native Tool\nType=Application\nExec=native-tool\nIcon=native\n",
        )
        self.write(
            ".local/share/applications/Quest Game.desktop",
            "[Desktop Entry]\nName=Quest Game\nType=Application\n"
            "Exec=steam steam://rungameid/12345\nCategories=Game;\n",
        )
        self.write(
            ".config/omasync/config.toml",
            'version = 1\n[apps]\ninstall = ["absent-wanted"]\n'
            '[[launchers.web]]\nname = "Planned"\nurl = "https://planned.example/"\n',
        )
        self.make_git_extra(
            self.home / ".config/omarchy/plugins/example.sample",
            "https://github.com/Example/Sample.git",
            {
                "manifest.json": '{"id":"example.sample","name":"Sample",'
                '"version":"1.0.0","description":"Sample plugin"}\n',
                "service.sh": "#!/bin/sh\n",
            },
        )
        self.make_git_extra(
            self.home / ".config/omarchy/themes/aurora",
            "https://github.com/Example/Omarchy-Aurora-Theme.git",
            {"colors.toml": 'background = "#101010"\n'},
        )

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

    def test_apps_and_extras_inventories_use_one_shared_source(self):
        self.seed_inventory()
        self.py(
            """
import apps, configuration as c
apps.OM = apps.HOME / "stock"
apps.LOCAL_DB = apps.HOME / "pacman-local"
apps.APPLICATIONS = apps.HOME / "usr-apps"
apps._region = lambda: "global"
apps.defaults = lambda: {"btop"}
apps.catalog = lambda: {}
apps.launchers = lambda: {"Maps", "foot"}
apps.shutil.which = lambda cmd: "/usr/bin/" + cmd if cmd in {"foot", "htop"} else None
def fake_run(*args, **kw):
    if args[:2] == ("pacman", "-Q"):
        return "btop 1.0\\nneovim 1.0\\nlazygit 1.0\\nextra-pkg 2.0"
    if args[:2] == ("pacman", "-Qqe"):
        return "btop\\nneovim\\nlazygit\\nextra-pkg"
    if args[:2] == ("pacman", "-Qqm"):
        return "extra-pkg"
    return ""
apps.run = fake_run
conf, prov = c.config_with_provenance()

hidden_names = (
    "launcher:com.example.UrlHandler",
    "launcher:Native Tool",
    "launcher:Quest Game",
)

# Existing combined inventory still includes launchers, plugins, and themes.
combined = {r["name"]: r for r in apps.inventory(conf, "all", provenance=prov)}
for name in (
    "launcher:Maps",
    "launcher:Docs",
    "launcher:Unlisted",
    "launcher:Planned",
    "launcher:foot",
    *hidden_names,
    "plugin:https://github.com/example/sample",
    "theme:https://github.com/example/omarchy-aurora-theme",
):
    assert name in combined, (name, sorted(combined))
assert combined["btop"]["category_path"] == ["tui"]
assert combined["launcher:foot"]["category_path"] == ["launchers", "system"]
assert combined["launcher:foot"]["display_name"] == "Foot"
assert combined["launcher:foot"]["launch_target"] == "foot"
assert combined["launcher:foot"]["launch_found"] is True
assert "foot" in combined["launcher:foot"]["search_aliases"]
assert combined["launcher:com.example.UrlHandler"]["category_path"] == ["desktop"]
assert combined["launcher:Native Tool"]["category_path"] == ["desktop"]
assert combined["launcher:Quest Game"]["category_path"] == ["gaming"]
assert combined["launcher:Maps"]["launch_target"] == "https://maps.example/"
assert "launch_found" not in combined["launcher:Maps"]
assert combined["launcher:Unlisted"]["launch_target"] == "htop"
assert combined["launcher:Unlisted"]["launch_found"] is True
assert combined["launcher:Planned"]["launch_target"] == "https://planned.example/"
rows = list(combined.values())
assert apps.lookup(rows, "Foot")["name"] == "launcher:foot"
assert apps.lookup(rows, "foot")["name"] == "launcher:foot"
assert apps.lookup(rows, "launcher:foot")["name"] == "launcher:foot"

# Apps views exclude launcher shortcuts, plugins, and themes while keeping TUI packages.
apps_all = apps.apps_inventory(conf, "all", provenance=prov)
app_names = {r["name"] for r in apps_all}
assert {"btop", "neovim", "lazygit"} <= app_names, sorted(app_names)
for name in (
    "launcher:Maps",
    "launcher:Docs",
    "launcher:Unlisted",
    "launcher:Planned",
    "launcher:foot",
    *hidden_names,
    "plugin:https://github.com/example/sample",
    "theme:https://github.com/example/omarchy-aurora-theme",
):
    assert name not in app_names, name
assert any(r["app_type"] == "tui" and r["category_path"] != ["launchers"] for r in apps_all)
for view in ("user", "defaults", "catalog", "all"):
    rows = apps.apps_inventory(conf, view, provenance=prov)
    assert all((r.get("category_path") or [])[:1] != ["launchers"] for r in rows), view
    assert not any(r["name"].startswith("launcher:") for r in rows), view
    assert all(r.get("app_type") not in ("plugin", "theme") for r in rows), view
    assert not any(r["name"].startswith(("plugin:", "theme:")) for r in rows), view
user_names = {r["name"] for r in apps.apps_inventory(conf, "user", provenance=prov)}
assert "absent-wanted" in user_names, user_names
assert "btop" not in user_names, user_names
assert "launcher:Planned" not in user_names, user_names
assert "launcher:Maps" not in user_names, user_names
assert all(name not in user_names for name in hidden_names)

launchers = apps.extras_inventory(conf, "launchers", provenance=prov)
by_name = {r["name"]: r for r in launchers}
assert {
    "launcher:Maps",
    "launcher:Docs",
    "launcher:Unlisted",
    "launcher:Planned",
    "launcher:foot",
} <= set(by_name), sorted(by_name)
for name in hidden_names:
    assert name not in by_name, name
assert all(r["category_path"][:1] == ["launchers"] for r in launchers), launchers
assert {tuple(r["category_path"]) for r in launchers} == {
    ("launchers", "system"),
    ("launchers", "web"),
    ("launchers", "tui"),
}, {tuple(r["category_path"]) for r in launchers}
assert by_name["launcher:foot"]["stock_launcher"] is True
assert by_name["launcher:foot"]["category_path"] == ["launchers", "system"]
assert by_name["launcher:Maps"]["stock_launcher"] is True
assert by_name["launcher:Docs"]["stock_launcher"] is False
assert by_name["launcher:Planned"]["installed"] is False
assert by_name["launcher:Planned"]["desired"] == "install"

plugins = apps.extras_inventory(conf, "plugins", provenance=prov)
assert [r["name"] for r in plugins] == ["plugin:https://github.com/example/sample"], plugins
assert plugins[0]["app_type"] == "plugin" and plugins[0]["category_path"] == ["plugins"]
themes = apps.extras_inventory(conf, "themes", provenance=prov)
assert [r["name"] for r in themes] == ["theme:https://github.com/example/omarchy-aurora-theme"], themes
assert themes[0]["app_type"] == "theme" and themes[0]["category_path"] == ["themes"]

all_extras = apps.extras_inventory(conf, "all", provenance=prov)
expected = set(by_name) | {plugins[0]["name"], themes[0]["name"]}
assert {r["name"] for r in all_extras} == expected, sorted(r["name"] for r in all_extras)
assert not any(r["name"] in {"btop", "neovim", "lazygit", *hidden_names} for r in all_extras)
try:
    apps.extras_inventory(conf, "invalid", provenance=prov)
except ValueError:
    pass
else:
    raise AssertionError("expected unknown extras view rejection")
"""
        )


if __name__ == "__main__":
    unittest.main()

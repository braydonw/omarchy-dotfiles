"""All writes and Git operations stay inside a disposable HOME."""

import json
import os
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "bin/dotfiles"


class Dotfiles(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.home = self.base / "home"
        self.home.mkdir()
        self.repo = self.home / ".dotfiles"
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
        self.cmd("git", "init", "--bare", "-b", "main", self.repo)
        self.write(".config/foo", "one\n")
        self.cli("add", ".config/foo")
        self.initial = self.cli("checkpoint", "First")["id"]

    def cmd(self, *cmd, fail=False):
        p = subprocess.run(
            cmd, check=False, cwd=self.base, env=self.env, text=True, capture_output=True, timeout=20
        )
        self.assertEqual(bool(p.returncode), fail, p.stdout + p.stderr)
        return p.stdout

    def cli(self, *args, fail=False):
        return json.loads(self.cmd(CLI, "--json", *args, fail=fail))

    def py(self, code):
        return self.cmd(
            sys.executable, "-c", f"import sys;sys.path.insert(0,{str(ROOT / 'lib')!r});" + code
        )

    def write(self, path, data):
        f = self.home / path
        f.parent.mkdir(exist_ok=True, parents=True)
        f.write_text(data)
        return f

    def test_checkpoint_restore_keeps_history(self):
        f = self.write(".config/foo", "two")
        self.write(".config/new", "untracked")
        self.cli("checkpoint", "<img src='bad'>")
        self.assertIn("+two", self.cli("compare", self.initial))
        self.assertEqual(self.cli("history")[0]["name"].split(" ", 2)[2], "<img src='bad'>")
        self.cli("restore", self.initial, "--yes")
        self.assertEqual(f.read_text(), "one\n")
        self.assertEqual(len(self.cli("history")), 3)
        self.assertEqual(len(self.cli("tracked")), 1)
        self.assertEqual(self.cli("status")["files"], [])
        f.write_text("uncommitted")
        self.cli("restore", self.initial, "--yes", fail=True)
        self.assertEqual(f.read_text(), "uncommitted")

    def test_file_operations(self):
        key = ".config/a [x] & spaces"
        f = self.write(key, "x")
        self.cli("add", key)
        self.cli("unstage", key)
        self.cli("ignore", key)
        row = next(r for r in self.cli("ignored") if r["name"] == key)
        self.assertIn(".gitignore:", row["rule"])
        self.cli("unignore", key)
        self.cli("stage", key)
        self.cli("commit", "--staged")
        self.cli("untrack", key)
        self.assertTrue(f.exists())
        self.assertEqual(self.cli("status")["files"][0]["code"], "D ")

    def test_protected(self):
        for path in (
            ".secrets.env",
            ".ssh/id_rsa",
            ".config/gh/hosts.yml",
            ".config/dotfiles/local.toml",
        ):
            self.write(path, "# private")
            self.cli("add", path, fail=True)
        for path in ("../outside", ".config", ".dotfiles/config", "/etc/passwd", "."):
            self.cli("add", path, fail=True)
        (self.home / "outside").symlink_to(self.base)
        self.cli("add", "outside/test", fail=True)
        self.write("oops", "-----BEGIN OPENSSH PRIVATE KEY-----")
        self.cli("add", "oops", fail=True)
        self.assertEqual(self.cli("status")["files"], [])

    def test_sync_and_divergence(self):
        remote = self.base / "origin"
        other = self.base / "laptop"
        self.cmd("git", "init", "--bare", "-b", "main", remote)
        self.cmd("git", "--git-dir", self.repo, "remote", "add", "origin", remote)
        self.cli("push", "--yes")
        self.cmd("git", "clone", remote, other)
        f = other / ".config/foo"
        f.write_text("remote")
        self.cmd("git", "-C", other, "commit", "-am", "laptop")
        self.cmd("git", "-C", other, "push")
        self.assertEqual(self.cli("fetch")["behind"], 1)
        self.cli("pull", "--yes")
        self.assertEqual((self.home / ".config/foo").read_text(), "remote")
        f.write_text("again")
        self.cmd("git", "-C", other, "commit", "-am", "another")
        self.cmd("git", "-C", other, "push")
        self.write(".config/foo", "desktop")
        self.cli("commit")
        self.cli("sync", "--yes", fail=True)
        self.assertEqual((self.home / ".config/foo").read_text(), "desktop")
        self.assertEqual(self.cli("status")["ahead"], 1)

    def test_checkout_and_backup(self):
        clone = self.home / ".test"
        self.cmd("git", "clone", "--bare", self.repo, clone)
        self.write(".config/foo", "keep me")
        self.py("from setup import checkout,Repo; checkout(Repo('~/.test'),lambda message:None)")
        self.assertEqual((self.home / ".config/foo").read_text(), "one\n")
        backups = list(self.home.glob(".local/state/bw.dotfiles/backups/*/.config/foo"))
        self.assertEqual(backups[0].read_text(), "keep me")

    def test_profiles(self):
        config = self.write(
            ".config/dotfiles/config.toml", 'version=1\n[apps]\ninstall = [\n "test",\n]\n# retain\n'
        )
        self.write(".config/dotfiles/profiles/laptop.toml", '[apps]\nremove=["test"]\ninstall=["abc"]')
        self.cli("apps", "remember", "new", "install")
        self.assertIn("# retain", config.read_text())
        data = json.loads(
            self.py('import configuration as c,json; print(json.dumps(c.config("laptop")))')
        )
        self.assertEqual(data["apps"]["install"], ["new", "abc"])
        self.assertEqual(data["apps"]["remove"], ["test"])
        self.cli("settings", "checks", "30m")
        self.assertEqual(self.cli("info")["checks"], "30m")
        self.cli("settings", "checks", "1m", fail=True)
        config.write_text('[apps]\ninstall=["--danger"]')
        self.cli("validate", fail=True)

    def test_templates(self):
        shell = self.write(
            ".config/omarchy/shell.json",
            '{"bar":{"layout":{"right":[{"id":"ups","type":"qml"},{"id":"bw.dotfiles"}]}}}',
        )
        prefs = self.write(
            ".config/superwhisper/preferences.json",
            '{"useDefaultInputDevice":false,"priorityInputDevices":{"device":"secret"},"p2t":true}',
        )
        self.cli("add", str(shell), str(prefs))
        self.cli("commit")
        self.write(
            ".config/dotfiles/profiles/laptop.toml", '[bar]\nenable=["omarchy.power"]\ndisable=["ups"]'
        )
        self.cli("migrate", "--yes")
        self.assertTrue(shell.exists() and prefs.exists())
        self.assertNotIn(
            "secret", (self.home / ".config/dotfiles/templates/preferences.json").read_text()
        )
        self.py('import configuration as c; c.apply_files(c.render(c.config("laptop"),"laptop"))')
        self.assertIn("omarchy.power", shell.read_text())
        self.assertNotIn("ups", shell.read_text())
        self.assertIn("secret", prefs.read_text())

    def test_dry_run(self):
        self.cli("discard", ".config/foo", "--dry-run")
        self.cli("settings", "checks", "30m", "--dry-run")
        self.assertFalse((self.home / ".config/dotfiles/local.toml").exists())
        self.assertEqual(tomllib.loads((ROOT / "examples/config.toml").read_text())["version"], 1)

    def test_plain_text(self):
        view = (ROOT / "Dashboard.qml").read_text()
        self.assertEqual(view.count(": Text {"), view.count("textFormat: Text.PlainText"))
        self.assertNotIn("Text.AutoText", view)
        plugin = (ROOT / "Dotfiles.qml").read_text()
        self.assertIn('tooltipText: translations.t("status." + root.indicator)', plugin)
        self.assertNotIn("bar.run(", view)
        self.assertNotIn("shell=True", (ROOT / "lib/common.py").read_text())

    def test_protected_path_never_in_diff(self):
        self.write(".config/gh/hosts.yml", "example-credential")
        self.cmd("git", "--git-dir", self.repo, "--work-tree", self.home, "add", ".config/gh/hosts.yml")
        self.assertNotIn("example-credential", self.cli("diff"))
        self.cli("diff", ".config/gh/hosts.yml", fail=True)
        self.cli("checkpoint", fail=True)

    def test_curated_install_and_source_override(self):
        result = self.py("""
import apps,json
apps.run=lambda *args,**kw: 'pkg'
row=dict(name="brave-origin-bin",route=["browser","brave-origin"],manual=False,aur=False)
commands=[apps.command(row,"install")]
row["manual"]=True
commands.append(apps.command(row,"install"))
row.update(aur=True,manual=False)
commands.append(apps.command(row,"install"))
print(json.dumps(commands))
""")
        self.assertEqual(
            json.loads(result),
            [
                ["omarchy", "install", "browser", "brave-origin"],
                ["omarchy", "pkg", "add", "brave-origin-bin"],
                ["yay", "-Sa", "--", "brave-origin-bin"],
            ],
        )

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

    def test_app_types_and_preferences_are_independent_of_installation(self):
        self.write("stock/applications/Maps.desktop", "[Desktop Entry]\nExec=omarchy-launch-webapp %u")
        self.write(
            ".local/share/applications/Monitor.desktop", "[Desktop Entry]\nExec=omarchy-launch-tui btop"
        )
        rows = self.py("""
import apps,json
apps.OM = apps.HOME/"stock"
apps.defaults = lambda: {"localsend","btop"}
apps.catalog = lambda: {}
apps.launchers = lambda: {"Maps","Monitor"}
apps.run = lambda *args,**kw: "localsend 1.0\\nbtop 1.0" if args[1]=="-Q" else ""
cfg={"apps":{"remove":["localsend"]},"webapps":{"install":["Maps"]}}
print(json.dumps({r["name"]:[r["app_type"], r["installed"], r["desired"]]
                  for r in apps.inventory(cfg,"defaults")}))
""")
        self.assertEqual(
            json.loads(rows),
            {
                "localsend": ["native", True, "remove"],
                "btop": ["tui", True, ""],
                "launcher:Maps": ["web", False, "install"],
                "launcher:Monitor": ["tui", True, ""],
            },
        )

    def test_bindings_and_conflicts(self):
        result = self.py("""
import configuration as c
cfg=c.merge([{"keybindings":{"add":[{"key":"SUPER + CTRL + G","panel":"bw.dotfiles"}]}}])
c.run=lambda *args: 'SUPER CTRL + G   → Existing'
try: c.bindings(cfg)
except ValueError as e: print(e)
else:raise AssertionError("overrode an existing shortcut")
""")
        self.assertIn("already in use", result)

    def test_no_background_fetch_without_local_consent(self):
        self.write(".config/dotfiles/config.toml", '[sync]\ncheck_interval="15m"')
        self.write(".config/dotfiles/local.toml", '[machine]\nprofile="shared"')
        self.cmd(CLI, "tick")
        self.assertFalse((self.home / ".local/state/bw.dotfiles/network.json").exists())
        self.assertTrue((self.home / ".local/state/bw.dotfiles/status.json").exists())


if __name__ == "__main__":
    unittest.main()

"""Lifecycle of saved and installed custom launcher icons, using disposable homes and invented data."""

import base64
import hashlib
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
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII="
)
OTHER = PNG + b"other"
SHARED = ".config/omasync/config.toml"
LOCAL = ".config/omasync/local.toml"
LAPTOP = ".config/omasync/profiles/laptop.toml"
SAVED = ".config/omasync/icons/demo.png"
ICONS = ".local/share/icons/hicolor/256x256/apps/"
APPS = ".local/share/applications/"
TARGET = "launcher:Demo"


def entry(name="Demo", icon="demo.png", extra=""):
    icon = f'icon = "{icon}"\n' if icon else ""
    return f'[[launchers.web]]\nname = "{name}"\nurl = "https://example.org/a"\n{icon}{extra}'


def desktop(name="Demo", icon="demo"):
    return (
        f"[Desktop Entry]\nVersion=1.0\nName={name}\nType=Application\nTerminal=false\n"
        f'Exec=omarchy-launch-webapp "https://example.org/a"\nIcon={icon}\n'
    )


class LauncherIconTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name) / "home"
        self.home.mkdir()
        self.env = {
            **os.environ,
            "HOME": str(self.home),
            "XDG_CONFIG_HOME": str(self.home / ".config"),
            "OMARCHY_PATH": str(self.home.parent / "omarchy"),
            "PYTHONDONTWRITEBYTECODE": "1",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
        }
        omarchy = """case "$1" in
region) echo us ;;
commands) echo '{"commands": []}' ;;
esac"""
        for program, body in (("omarchy", omarchy), ("pacman", "")):
            stub = self.write("bin/" + program, f"#!/bin/sh\n{body}\nexit 0\n")
            stub.chmod(0o755)
        self.env["PATH"] = str(stub.parent) + os.pathsep + self.env["PATH"]
        self.write(SHARED, "version = 1\n")
        self.write(APPS + "Demo.desktop", desktop())
        self.write(ICONS + "demo.png", PNG)
        self.write(".local/state/omarchy/current/icons/demo.svg", "<svg/>")

    def write(self, path, data):
        target = self.home / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data if isinstance(data, bytes) else data.encode())
        return target

    def text(self, path):
        return (self.home / path).read_text()

    def exists(self, path):
        return os.path.lexists(self.home / path)

    def backups(self, name):
        found = (self.home / ".local/state/omasync/backups").rglob(name)
        return [path.read_bytes() for path in sorted(found) if path.is_file()]

    def run_cli(self, *args, fail=False):
        p = subprocess.run(
            [str(CLI), *args],
            cwd=self.home,
            env=self.env,
            stdin=subprocess.DEVNULL,
            text=True,
            capture_output=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(bool(p.returncode), fail, p.stdout + p.stderr)
        return p.stdout

    def cli(self, *args, **kw):
        return json.loads(self.run_cli("--json", *args, **kw))

    def remember(self, action, scope="shared", *flags, **kw):
        return self.cli("--yes", "apps", "remember", TARGET, action, scope, *flags, **kw)

    def preview(self, action, scope="shared", *flags):
        before = self.snapshot()
        result = self.cli("--dry-run", "apps", "remember", TARGET, action, scope, *flags)
        self.assertEqual(self.snapshot(), before, "a preview changed files")
        return result

    def snapshot(self):
        return {
            str(p): os.readlink(p) if p.is_symlink() else p.read_bytes()
            for p in self.home.rglob("*")
            if p.is_symlink() or p.is_file()
        }

    def py(self, code):
        p = subprocess.run(
            [sys.executable, "-c", f"import sys;sys.path.insert(0,{str(LIB)!r});" + code],
            cwd=self.home,
            env=self.env,
            stdin=subprocess.DEVNULL,
            text=True,
            capture_output=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        return p.stdout

    def row(self):
        rows = self.cli("list", "extras", "launchers")
        return next(r for r in rows if r["name"] == TARGET)

    def test_adopt_then_clear_removes_only_the_saved_copy(self):
        user_png = self.write(".config/omasync/icons/mine.png", OTHER)
        saved = self.remember("install", "shared", "--icon", "existing")
        self.assertEqual(saved["track_icon"], SAVED)
        self.assertEqual((self.home / SAVED).read_bytes(), PNG)
        self.assertEqual(self.row()["change"], "")

        self.assertEqual(self.preview("forget")["removed_icons"], [SAVED])
        human = self.run_cli("--dry-run", "apps", "remember", TARGET, "forget", "shared")
        self.assertIn("Deletes icon: ~/" + SAVED, human)
        cleared = self.remember("forget")
        self.assertEqual(cleared["removed_icons"], [SAVED])
        self.assertFalse(self.exists(SAVED))
        self.assertEqual(self.backups("demo.png"), [PNG])
        self.assertEqual(user_png.read_bytes(), OTHER)
        self.assertTrue(self.exists(ICONS + "demo.png"))
        self.assertTrue(self.row()["unmanaged"])

    def test_change_icon_through_every_choice_and_back(self):
        self.remember("install", "shared", "--icon", "existing")
        # Saving the same icon again keeps the file, and there is nothing to stage.
        again = self.remember("install", "shared", "--icon", "existing")
        self.assertEqual(again, {"name": "Demo", "scope": "shared", "preference": "install"})

        flags = ("--icon", "theme", "--icon-name", "alpha")
        plan = self.preview("install", "shared", *flags)
        self.assertEqual(
            {k: v for k, v in plan.items() if k not in ("definition_id", "review_token")},
            {
                "action": "launcher-remember",
                "name": "Demo",
                "preference": "install",
                "scope": "shared",
                "icon_mode": "theme",
                "icon_name": "alpha",
                "icon": "alpha",
                "image_id": "",
                "app_type": "web",
                "launch_target": "https://example.org/a",
                "removed_icons": [SAVED],
            },
        )
        changed = self.remember("install", "shared", *flags)
        self.assertEqual((changed["removed_icons"], changed["applied_icon"]), ([SAVED], "alpha"))
        self.assertIn('icon = "alpha"', self.text(SHARED))
        self.assertIn('url = "https://example.org/a"', self.text(SHARED))
        self.assertIn("Icon=alpha\n", self.text(APPS + "Demo.desktop"))
        row = self.row()
        self.assertEqual((row["change"], row["icon_options"]["mode"]), ("", "theme"))

        changed = self.remember("install", "shared", "--icon", "default")
        self.assertNotIn("removed_icons", changed)
        self.assertNotIn("icon =", self.text(SHARED))
        row = self.row()
        self.assertEqual((row["change"], row["icon_options"]["mode"]), ("", "default"))
        self.assertTrue(row["icon_options"]["existing"]["available"])

        changed = self.remember("install", "shared", "--icon", "existing")
        self.assertEqual((changed["track_icon"], changed["applied_icon"]), (SAVED, "demo"))
        self.assertEqual((self.home / SAVED).read_bytes(), PNG)
        row = self.row()
        self.assertEqual((row["change"], row["icon_options"]["mode"]), ("", "existing"))
        self.assertTrue(self.exists(".local/state/omarchy/current/icons/demo.svg"))

    def test_captured_png_with_another_name_is_installed_without_drift(self):
        for flags in (("--icon", "existing"), ()):
            with self.subTest(flags):
                self.write(APPS + "Demo.desktop", desktop(icon="fancy"))
                self.write(ICONS + "fancy.png", OTHER)
                result = self.remember("install", "shared", *flags)
                self.assertEqual(result["applied_icon"], "demo")
                self.assertEqual((self.home / ICONS / "demo.png").read_bytes(), OTHER)
                self.assertIn(PNG, self.backups("demo.png"))
                self.assertEqual(self.row()["change"], "")
                self.remember("forget")
                self.write(ICONS + "demo.png", PNG)

    def test_change_preserves_command_style_and_comments(self):
        self.write(
            SHARED,
            '[sync]\ncheck_interval = "1h"\n\n# My monitor\n[[launchers.tui]]\nname = "Demo"\n'
            'command = "sample"  # from a package\nstyle = "float"\nicon = "demo.png"\n\n[themes]\n'
            "install = []\n",
        )
        self.write(SAVED, PNG)
        self.write(
            APPS + "Demo.desktop",
            "[Desktop Entry]\nName=Demo\nType=Application\n"
            "Exec=xdg-terminal-exec --app-id=TUI.float -e sample\nIcon=demo\n",
        )
        before = self.text(SHARED)
        self.remember("install", "shared", "--icon", "theme", "--icon-name", "alpha")
        self.assertEqual(self.text(SHARED), before.replace('"demo.png"', '"alpha"'))
        self.assertEqual(self.row()["change"], "")

    def test_icon_used_by_another_layer_is_kept(self):
        for others in (
            {LAPTOP: entry()},
            {SHARED: entry() + "\n" + entry("Second"), LAPTOP: "version = 1\n"},
        ):
            with self.subTest(sorted(others)):
                self.write(SHARED, entry())
                for path, text in others.items():
                    self.write(path, text)
                self.write(SAVED, PNG)
                self.write(LOCAL, "version = 1\n")
                self.py("""
import configuration as c
for dry in (True, False):
    assert "removed_icons" not in c.remember("launcher:Demo", "forget", "shared", dry_run=dry)
""")
                self.assertTrue(self.exists(SAVED))
        # A file that cannot be read may still name the icon.
        self.py(f"""
import launchers as l
old = {{"name": "Demo", "icon": "demo.png"}}
(l.CONFIG / "profiles/laptop.toml").write_text("version = 1")
assert l.unused_saved_icon(l.SHARED, "", old) == l.HOME / {SAVED!r}
(l.CONFIG / "profiles/laptop.toml").write_text("not toml [")
assert l.unused_saved_icon(l.SHARED, "", old) is None
""")
        self.write(SHARED, "version = 1\n")
        self.write(LAPTOP, entry())
        self.assertEqual(self.remember("forget", "laptop")["removed_icons"], [SAVED])
        self.assertFalse(self.exists(SAVED))

    def test_hashed_variant_and_local_folder_are_separate_files(self):
        self.write(SHARED, entry())
        self.write(SAVED, PNG)
        self.write(LAPTOP, "version = 1\n")
        self.write(ICONS + "demo.png", OTHER)
        result = self.remember("install", "laptop", "--icon", "existing")
        hashed = result["track_icon"]
        # This machine still uses the shared entry, so its installed icon stays as it was.
        self.assertNotIn("applied_icon", result)
        self.assertEqual((self.home / ICONS / "demo.png").read_bytes(), OTHER)
        self.assertRegex(hashed, r"^\.config/omasync/icons/demo-[0-9a-f]{10}\.png$")
        self.assertEqual(self.remember("forget", "laptop")["removed_icons"], [hashed])
        self.assertEqual((self.home / SAVED).read_bytes(), PNG)

        # A local override copies the image into the local folder, and clearing it stops there.
        local = ".local/state/omasync/icons/demo.png"
        result = self.remember("install", "local", "--icon", "existing")
        self.assertNotIn("track_icon", result)
        self.assertEqual((self.home / local).read_bytes(), OTHER)
        self.assertEqual(self.row()["change"], "")
        self.remember("install", "shared", "--icon", "default", fail=True)
        self.assertEqual(self.remember("forget", "local")["removed_icons"], [local])
        self.assertTrue(self.exists(SAVED))

    def test_local_definition_is_never_promoted(self):
        self.write(LOCAL, entry(icon="alpha"))
        for flags in (("--icon", "default"), ("--icon", "theme", "--icon-name", "beta")):
            failure = self.remember("install", "shared", *flags, fail=True)["failure"]
            self.assertIn("local override", failure)
            self.cli("--dry-run", "apps", "remember", TARGET, "install", "shared", *flags, fail=True)
        self.assertEqual(self.text(SHARED), "version = 1\n")
        self.remember("install", "local", "--icon", "default")
        self.assertNotIn("icon", self.text(LOCAL))

    def test_override_scope_keeps_the_shared_entry_and_its_icon(self):
        self.write(SHARED, entry())
        self.write(SAVED, PNG)
        self.write(LAPTOP, "version = 1\n")
        self.write(LOCAL, '[machine]\nprofile = "laptop"\n')
        result = self.remember("install", "laptop", "--icon", "theme", "--icon-name", "alpha")
        self.assertNotIn("removed_icons", result)
        self.assertEqual(self.text(SHARED), entry())
        self.assertTrue(self.exists(SAVED))
        self.assertEqual(self.text(LAPTOP), "version = 1\n\n" + entry(icon="alpha"))
        self.assertEqual(self.row()["preference_scope"], "laptop")
        self.assertEqual(self.row()["change"], "")

    def test_keep_removed_keeps_the_saved_icon(self):
        self.write(SHARED, entry())
        self.write(SAVED, PNG)
        self.assertNotIn("removed_icons", self.remember("remove"))
        self.assertIn('state = "remove"', self.text(SHARED))
        self.assertTrue(self.exists(SAVED))
        (plan,) = self.cli("plan")
        self.assertEqual(plan["removed_icons"], [ICONS + "demo.png"])
        self.assertIn("deletes icon ~/" + ICONS + "demo.png", plan["value"])

    def test_uninstall_removes_the_installed_icon_only_when_unused(self):
        users = {
            "exact": ("Other.desktop", desktop("Other")),
            "action group": (
                "sub/Other.desktop",
                desktop("Other", "x") + "[Desktop Action a]\nIcon = demo\n",
            ),
            "path": ("Other.desktop", desktop("Other", str(self.home / ICONS / "demo.png"))),
        }
        for label, (name, text) in users.items():
            with self.subTest(label):
                self.write(APPS + "Demo.desktop", desktop())
                other = self.write(APPS + name, text)
                self.assertEqual(
                    self.cli("--dry-run", "apps", "remove", TARGET), ["remove launcher", "Demo"]
                )
                self.assertNotIn("removed_icons", self.cli("--yes", "apps", "remove", TARGET))
                self.assertFalse(self.exists(APPS + "Demo.desktop"))
                self.assertTrue(self.exists(ICONS + "demo.png"))
                other.unlink()
        self.write(APPS + "Demo.desktop", desktop())
        self.write(APPS + "Near.desktop", desktop("Near", "demo-two"))
        preview = self.cli("--dry-run", "apps", "remove", TARGET)
        self.assertEqual(preview["removed_icons"], [ICONS + "demo.png"])
        self.assertIn("Deletes icon: ~/" + ICONS, self.run_cli("--dry-run", "apps", "remove", TARGET))
        self.assertTrue(self.exists(ICONS + "demo.png"))
        result = self.cli("--yes", "apps", "remove", TARGET)
        self.assertEqual(result["removed_icons"], [ICONS + "demo.png"])
        self.assertFalse(self.exists(ICONS + "demo.png"))
        self.assertEqual(self.backups("demo.png"), [PNG])
        self.assertTrue(self.exists(".local/state/omarchy/current/icons/demo.svg"))

    def test_symlinks_and_missing_files_never_block_or_get_followed(self):
        outside = self.write("elsewhere/demo.png", PNG)
        self.write(SHARED, entry())
        (self.home / SAVED).parent.mkdir(parents=True)
        (self.home / SAVED).symlink_to(outside)
        self.assertNotIn("removed_icons", self.remember("forget"))
        self.assertTrue(self.exists(SAVED))

        (self.home / SAVED).unlink()
        (self.home / SAVED).parent.rmdir()
        (self.home / SAVED).parent.symlink_to(outside.parent)
        self.write(SHARED, entry())
        self.assertNotIn("removed_icons", self.remember("install", "shared", "--icon", "default"))
        self.assertEqual(outside.read_bytes(), PNG)

        (self.home / SAVED).parent.unlink()
        self.write(SHARED, entry())
        self.assertNotIn("removed_icons", self.remember("forget"))

        (self.home / ICONS / "demo.png").unlink()
        (self.home / ICONS / "demo.png").symlink_to(outside)
        self.assertNotIn("removed_icons", self.cli("--yes", "apps", "remove", TARGET))
        self.assertFalse(self.exists(APPS + "Demo.desktop"))
        self.assertTrue(self.exists(ICONS + "demo.png"))
        self.assertEqual(outside.read_bytes(), PNG)

    def test_failed_config_write_leaves_icons_alone(self):
        self.write(SHARED, entry())
        self.write(SAVED, PNG)
        self.write(ICONS + "demo.png", OTHER)
        self.py("""
import configuration as c, launchers as l
before = c.SHARED.read_bytes()
def broken(path, *args, **kw):
    if path == c.SHARED:
        raise OSError("disk full")
    return real(path, *args, **kw)
real, l.atomic = l.atomic, broken
for action, kw in (
    ("forget", {}),
    ("install", {"icon_mode": "default"}),
    ("install", {"icon_mode": "existing"}),
):
    try:
        c.remember("launcher:Demo", action, "shared", **kw)
    except OSError:
        pass
    else:
        raise AssertionError("expected the write to fail")
    assert c.SHARED.read_bytes() == before
    assert [p.name for p in (c.CONFIG / "icons").iterdir()] == ["demo.png"]
""")
        self.assertEqual((self.home / SAVED).read_bytes(), PNG)

    def test_rows_share_one_suggestion_list(self):
        self.write(".config/omarchy/icons/papercraft/alpha.svg.tpl", "<svg/>")
        self.write(SHARED, entry() + "\n" + entry("Second", "alpha"))
        self.write(APPS + "Broken.desktop", "[Desktop Entry]\nName=Broken\n")
        rows = self.cli("list", "extras", "launchers")
        lists = [r["icon_options"]["suggestions"] for r in rows if "icon_options" in r]
        self.assertEqual([[s["name"] for s in names] for names in lists], [["alpha"], []])

    def refused(self, *args, contains=""):
        """Both the preview and the command must refuse, and neither may change a file."""
        before = self.contents()
        for flag in ("--dry-run", "--yes"):
            failure = self.cli(flag, *args, fail=True)["failure"]
            self.assertIn(contains, failure)
            self.assertEqual(self.contents(), before)
        return failure

    def contents(self):
        """Every file except Omasync's own status, lock, and backups."""
        state = str(self.home / ".local/state/omasync/")
        return {k: v for k, v in self.snapshot().items() if not k.startswith(state) or "/icons/" in k}

    def test_uninstall_ignores_an_icon_the_shortcut_does_not_name(self):
        demo = ICONS + "demo.png"
        cases = {
            "another icon name": (desktop(icon="web-browser"), PNG),
            "not a PNG": (desktop(), b"not a png"),
        }
        for label, (shortcut, data) in cases.items():
            with self.subTest(label):
                self.write(APPS + "Demo.desktop", shortcut)
                self.write(demo, data)
                self.assertEqual(
                    self.cli("--dry-run", "apps", "remove", TARGET), ["remove launcher", "Demo"]
                )
                self.assertNotIn("removed_icons", self.cli("--yes", "apps", "remove", TARGET))
                self.assertFalse(self.exists(APPS + "Demo.desktop"))
                self.assertEqual((self.home / demo).read_bytes(), data)
        # Nothing is installed now, and the saved entry alone does not own the file.
        self.write(demo, PNG)
        self.write(SHARED, entry())
        self.assertEqual(self.cli("--dry-run", "apps", "remove", TARGET), ["remove launcher", "Demo"])
        self.assertNotIn("removed_icons", self.cli("--yes", "apps", "remove", TARGET))
        self.assertTrue(self.exists(demo))

    def test_replacing_an_installed_icon_refuses_other_users(self):
        self.write(APPS + "Demo.desktop", desktop(icon="fancy"))
        self.write(ICONS + "fancy.png", OTHER)
        other = self.write(APPS + "Other.desktop", desktop("Other"))
        save = ("apps", "remember", TARGET, "install", "shared", "--icon", "existing")
        self.refused(*save, contains="Other also uses")
        # A removal preference leaves installed icons alone, so there is nothing to refuse.
        self.assertNotIn("replaced_icons", self.preview("remove", "shared"))
        # Without the other launcher, the preview names the file it replaces.
        other.unlink()
        self.assertNotIn("replaced_icons", self.preview("remove", "shared"))
        preview = self.preview("install", "shared", "--icon", "existing")
        self.assertEqual(preview["replaced_icons"], [ICONS + "demo.png"])
        human = self.run_cli("--dry-run", *save)
        self.assertIn("Replaces icon: ~/" + ICONS + "demo.png", human)
        self.assertEqual(self.cli("--yes", *save)["replaced_icons"], [ICONS + "demo.png"])
        self.assertEqual((self.home / ICONS / "demo.png").read_bytes(), OTHER)
        self.assertIn(PNG, self.backups("demo.png"))

        # Installing or repairing uses the same decision, and the plan explains a conflict.
        self.write(ICONS + "demo.png", PNG)
        self.assertEqual(
            self.cli("--dry-run", "apps", "install", TARGET)["replaced_icons"], [ICONS + "demo.png"]
        )
        (plan,) = self.cli("plan")
        self.assertIn("replaces icon ~/" + ICONS + "demo.png", plan["value"])
        self.write(APPS + "Other.desktop", desktop("Other"))
        self.refused("apps", "install", TARGET, contains="Other also uses")
        (plan,) = self.cli("plan")
        self.assertIn("blocked: Other also uses", plan["value"])
        before = self.contents()
        self.assertIn("Other also uses", self.cli("--yes", "apply", fail=True)["failure"])
        self.assertEqual(self.contents(), before)

    def test_create_refuses_a_shared_icon_name_before_saving(self):
        self.write(APPS + "Other.desktop", desktop("Other", "sample"))
        self.write(ICONS + "sample.png", PNG)
        picture = self.write("picture.png", OTHER)
        before = self.contents()
        create = ("apps", "create", "web", "Sample", "https://example.org/s", str(picture), "shared")
        self.assertIn("Other also uses", self.cli("--yes", *create, fail=True)["failure"])
        self.assertEqual(self.contents(), before)

    def test_incomplete_scans_keep_icons(self):
        demo = ICONS + "demo.png"
        outside = self.write("elsewhere/Other.desktop", desktop("Other"))
        padding = "#" * 1_000_100 + "\n"
        (self.home / ICONS / "alias.png").symlink_to("demo.png")

        def linked_folder():
            (self.home / APPS / "linked").symlink_to(outside.parent)
            return self.home / APPS / "linked"

        def unreadable_folder():
            folder = self.home / APPS / "closed"
            folder.mkdir()
            folder.chmod(0)
            return folder

        cases = {
            "linked folder": linked_folder,
            "unreadable folder": unreadable_folder,
            "linked file": lambda: (self.home / APPS / "Link.desktop").symlink_to(outside),
            "alias": lambda: self.write(APPS + "Alias.desktop", desktop("Alias", "alias")),
            "alias path": lambda: self.write(
                APPS + "Alias.desktop", desktop("Alias", str(self.home / ICONS / "alias.png"))
            ),
            "past the limit": lambda: self.write(
                APPS + "Long.desktop", "[Desktop Entry]\n" + padding + "Icon=demo\n"
            ),
        }
        for label, arrange in cases.items():
            with self.subTest(label):
                if label == "unreadable folder" and os.geteuid() == 0:
                    continue
                self.write(APPS + "Demo.desktop", desktop())
                arrange()
                self.assertEqual(
                    self.cli("--dry-run", "apps", "remove", TARGET), ["remove launcher", "Demo"]
                )
                self.assertNotIn("removed_icons", self.cli("--yes", "apps", "remove", TARGET))
                self.assertTrue(self.exists(demo))
                # Replacing the file needs the same certainty.
                self.write(SHARED, entry())
                self.write(SAVED, OTHER)
                self.refused("apps", "install", TARGET)
                self.write(SHARED, "version = 1\n")
            for path in (self.home / APPS).iterdir():
                if path.is_dir() and not path.is_symlink():
                    path.chmod(0o700)
                    path.rmdir()
                else:
                    path.unlink()

    def test_unreadable_profiles_and_aliases_keep_the_saved_icon(self):
        self.write(SHARED, entry())
        self.write(SAVED, PNG)
        folder = self.write(LAPTOP, entry()).parent
        if os.geteuid():
            folder.chmod(0)
            self.addCleanup(folder.chmod, 0o700)
            self.assertNotIn("removed_icons", self.preview_unscanned("forget"))
            self.assertNotIn("removed_icons", self.remember("forget"))
            self.assertTrue(self.exists(SAVED))
            folder.chmod(0o700)
        (self.home / ".config/omasync/icons/alias.png").symlink_to("demo.png")
        self.write(SHARED, entry())
        self.write(LAPTOP, entry("Second", "alias.png"))
        self.assertNotIn("removed_icons", self.preview("forget"))
        self.assertNotIn("removed_icons", self.remember("forget"))
        self.assertTrue(self.exists(SAVED))

    def preview_unscanned(self, action):
        """Preview without the snapshot, which cannot read a closed folder either."""
        return self.cli("--dry-run", "apps", "remember", TARGET, action, "shared")

    def test_slug_collision_is_refused_and_a_broken_config_can_be_cleared(self):
        self.write(LOCAL, entry("Demo+", "alpha"))
        for flags in ((), ("--icon", "default")):
            self.refused(
                "apps", "remember", TARGET, "install", "shared", *flags, contains="Conflicting launcher"
            )
        self.write(LOCAL, "version = 1\n")
        # Another profile counts too, even when this machine does not use it.
        self.write(LAPTOP, entry("Demo+", "alpha"))
        self.refused("apps", "remember", TARGET, "install", "shared", contains="laptop configuration")
        picture = str(self.write("picture.png", PNG))
        create = ("apps", "create", "tui", "Demo-", "sample", picture, "shared")
        self.assertIn("laptop", self.cli("--yes", *create, fail=True)["failure"])
        self.assertEqual(self.text(SHARED), "version = 1\n")
        # A collision that is already saved can still be cleared.
        self.write(SHARED, entry())
        self.write(LOCAL, entry("Demo+", "alpha"))
        self.cli("validate", fail=True)
        self.assertEqual(self.preview("forget")["preference"], "forget")
        self.remember("forget")
        self.cli("validate")

    def test_icon_options_need_install(self):
        self.write(SHARED, entry())
        self.write(SAVED, PNG)
        for action in ("remove", "forget"):
            for flags in (("--icon", "default"), ("--icon-name", "alpha")):
                self.refused(
                    "apps", "remember", TARGET, action, "shared", *flags, contains="Icon options apply"
                )
        self.assertTrue(self.exists(SAVED))

    def test_preview_reports_the_scope_that_is_saved(self):
        (self.home / APPS / "Demo.desktop").unlink()
        self.write(LOCAL, '[machine]\nprofile = "laptop"\n')
        self.write(SHARED, entry())
        self.write(SAVED, PNG)
        (self.home / ICONS / "demo.png").unlink()
        self.write(LAPTOP, entry(icon="laptop.png").replace("example.org/a", "laptop.example/b?token=x"))
        self.write(".config/omasync/icons/laptop.png", OTHER)
        flags = ("--icon", "existing")
        row = self.row()
        shared = self.preview("install", "shared", *flags)
        laptop = self.preview("install", "laptop", *flags)
        self.assertEqual(shared["launch_target"], "https://example.org/a")
        self.assertEqual(laptop["launch_target"], "https://laptop.example/b")
        self.assertEqual((shared["icon"], laptop["icon"]), ("demo.png", "laptop.png"))
        self.assertEqual(
            (laptop["definition_id"], laptop["image_id"]),
            (row["definition_id"], row["icon_options"]["image_id"]),
        )
        self.assertNotEqual(shared["definition_id"], row["definition_id"])
        self.assertNotEqual(shared["image_id"], row["icon_options"]["image_id"])

    def test_sharing_a_profile_entry_never_captures_a_drifted_shortcut(self):
        self.write(LOCAL, '[machine]\nprofile = "laptop"\n')
        self.write(LAPTOP, entry(icon="alpha"))
        self.write(
            APPS + "Demo.desktop", desktop().replace("https://example.org/a", "https://drifted.example/")
        )
        preview = self.preview("install", "shared", "--icon", "default")
        self.assertEqual(preview["launch_target"], "https://example.org/a")
        self.assertEqual(preview["definition_id"], self.row()["definition_id"])
        result = self.remember("install", "shared", "--icon", "default")
        self.assertNotIn("applied_icon", result)
        self.assertIn('url = "https://example.org/a"', self.text(SHARED))

    def test_execution_refuses_a_result_that_changed_after_review(self):
        token = self.preview("install", "shared", "--icon", "existing")["review_token"]
        save = ("install", "shared", "--icon", "existing", "--expect-review", token)
        self.write(ICONS + "demo.png", OTHER)
        before = self.contents()
        self.assertIn("Review it again", self.remember(*save, fail=True)["failure"])
        self.assertEqual(self.contents(), before)
        self.write(ICONS + "demo.png", PNG)
        self.assertEqual(self.remember(*save)["track_icon"], SAVED)

    def test_hashed_name_is_never_reused_for_another_image(self):
        self.write(SHARED, entry("Second"))
        self.write(SAVED, PNG)
        self.write(ICONS + "demo.png", OTHER)
        hashed = (
            self.home / ".config/omasync/icons" / f"demo-{hashlib.sha256(OTHER).hexdigest()[:10]}.png"
        )
        hashed.write_bytes(PNG + b"unrelated")
        save = ("apps", "remember", TARGET, "install", "shared", "--icon", "existing")
        self.refused(*save, contains="Another image already uses")
        hashed.write_bytes(OTHER)
        self.cli("--dry-run", *save)
        self.assertEqual(self.cli("--yes", *save)["track_icon"], str(hashed.relative_to(self.home)))

    def test_late_write_failure_keeps_the_image_the_new_config_needs(self):
        self.py("""
import configuration as c, launchers as l
real = l.atomic
def late(path, *args, **kw):
    real(path, *args, **kw)
    if path == c.SHARED:
        raise OSError("fsync failed")
l.atomic = late
try:
    c.remember("launcher:Demo", "install", "shared", icon_mode="existing")
except OSError:
    pass
else:
    raise AssertionError("expected the late failure")
assert l.definitions(c.load(c.SHARED))["Demo"][1]["icon"] == "demo.png"
assert (c.CONFIG / "icons/demo.png").is_file()
""")

    def test_batch_removal_keeps_an_icon_the_plan_did_not_list(self):
        both = entry(extra='state = "remove"\n') + "\n" + entry("Alto", "demo", 'state = "remove"\n')
        self.write(SHARED, both)
        self.write(SAVED, PNG)
        self.write(APPS + "Alto.desktop", desktop("Alto"))
        plan = self.cli("plan")
        self.assertEqual([item["name"] for item in plan], ["launcher:Alto", TARGET])
        self.assertFalse(any("removed_icons" in item for item in plan))
        self.cli("--yes", "apply")
        self.assertFalse(self.exists(APPS + "Demo.desktop") or self.exists(APPS + "Alto.desktop"))
        self.assertTrue(self.exists(ICONS + "demo.png"))
        # A removal that the plan lists still deletes its icon.
        self.write(APPS + "Demo.desktop", desktop())
        self.assertEqual(self.cli("plan")[0]["removed_icons"], [ICONS + "demo.png"])
        self.cli("--yes", "apply")
        self.assertFalse(self.exists(ICONS + "demo.png"))

    def test_live_references_anywhere_keep_icons(self):
        """A path, or a link in any icon size folder, counts for saved and installed icons alike."""
        small = self.home / ".local/share/icons/hicolor/128x128/apps/alias.png"
        small.parent.mkdir(parents=True)
        cases = {
            "desktop path": lambda path: self.write(
                APPS + "Other.desktop", desktop("Other", str(self.home / path))
            ),
            "desktop URL": lambda path: self.write(
                APPS + "Other.desktop", desktop("Other", (self.home / path).as_uri())
            ),
            "link": lambda path: small.symlink_to(self.home / path),
        }
        for label, arrange in cases.items():
            for path, command in (
                (SAVED, ("apps", "remember", TARGET, "forget", "shared")),
                (ICONS + "demo.png", ("apps", "remove", TARGET)),
            ):
                with self.subTest(label, path=path):
                    self.write(SHARED, entry())
                    self.write(SAVED, PNG)
                    self.write(APPS + "Demo.desktop", desktop())
                    arrange(path)
                    self.assertNotIn("removed_icons", self.cli("--dry-run", *command))
                    self.assertNotIn("removed_icons", self.cli("--yes", *command))
                    self.assertTrue(self.exists(path))
                    # Nothing else needs it now, so the same command deletes it.
                    self.write(SHARED, entry())
                    self.write(APPS + "Demo.desktop", desktop())
                    small.unlink(missing_ok=True)
                    (self.home / APPS / "Other.desktop").unlink(missing_ok=True)
                    self.assertEqual(self.cli("--dry-run", *command)["removed_icons"], [path])
                    self.assertEqual(self.cli("--yes", *command)["removed_icons"], [path])
                    self.assertFalse(self.exists(path))
                    self.write(path, PNG)

    def test_linked_icon_alias_blocks_replacement(self):
        alias = self.home / ".local/share/icons/hicolor/128x128/apps/alias.png"
        alias.parent.mkdir(parents=True)
        alias.symlink_to(self.home / ICONS / "demo.png")
        self.write(SHARED, entry())
        self.write(SAVED, OTHER)
        self.refused("apps", "install", TARGET, contains="alias.png also uses")

    def test_stale_review_never_runs(self):
        shortcut = self.home / APPS / "Demo.desktop"
        second = self.home / ".config/omasync/icons/second.png"

        def reset():
            self.write(SHARED, entry())
            self.write(LOCAL, "version = 1\n")
            self.write(SAVED, PNG)
            self.write(ICONS + "demo.png", PNG)
            shortcut.write_text(desktop())
            second.unlink(missing_ok=True)

        forget = ("forget", "shared")
        theme = ("install", "shared", "--icon", "theme", "--icon-name", "alpha")
        keep = ("install", "laptop", "--icon", "theme", "--icon-name", "alpha")
        self.write(LAPTOP, "version = 1\n")
        cases = {
            "definition changed": (
                forget,
                lambda: self.write(SHARED, entry().replace("example.org/a", "example.org/b")),
            ),
            "saved image changed": (forget, lambda: self.write(SAVED, OTHER)),
            "shortcut changed": (theme, lambda: shortcut.write_text(desktop(icon="beta"))),
            "shortcut removed": (theme, shortcut.unlink),
            "scope now in effect": (
                keep,
                lambda: self.write(LOCAL, '[machine]\nprofile = "laptop"\n'),
            ),
        }
        for label, (args, change) in cases.items():
            with self.subTest(label):
                reset()
                token = self.preview(*args)["review_token"]
                change()
                before = self.contents()
                failure = self.remember(*args, "--expect-review", token, fail=True)["failure"]
                self.assertIn("Review it again", failure)
                self.assertEqual(self.contents(), before)
                # A new review of the same change runs.
                token = self.preview(*args)["review_token"]
                self.remember(*args, "--expect-review", token)
        reset()
        shortcut.unlink()
        token = self.preview(*theme)["review_token"]
        shortcut.write_text(desktop())
        self.assertIn(
            "Review it again", self.remember(*theme, "--expect-review", token, fail=True)["failure"]
        )
        self.assertEqual(self.text(APPS + "Demo.desktop"), desktop())

    def test_replaced_installed_image_needs_a_new_review(self):
        self.write(APPS + "Demo.desktop", desktop(icon="fancy"))
        self.write(ICONS + "fancy.png", OTHER)
        save = ("install", "shared", "--icon", "existing")
        token = self.preview(*save)["review_token"]
        self.write(ICONS + "demo.png", PNG + b"newer")
        before = self.contents()
        self.assertIn(
            "Review it again", self.remember(*save, "--expect-review", token, fail=True)["failure"]
        )
        self.assertEqual(self.contents(), before)

    def test_empty_and_misplaced_review_tokens_are_refused(self):
        self.write(SHARED, entry())
        token = self.preview("forget")["review_token"]
        before = self.contents()
        self.remember("forget", "shared", "--expect-review", "", fail=True)
        # Omarchy ships this name now, so installing it means something else.
        stock = self.home.parent / "omarchy/applications/Demo.desktop"
        stock.parent.mkdir(parents=True)
        stock.write_text(desktop())
        for value in (token, ""):
            for target in (TARGET, "sample", "theme:sample"):
                failure = self.cli(
                    *("--yes", "apps", "remember", target, "install", "shared"),
                    *("--expect-review", value),
                    fail=True,
                )["failure"]
                # An unknown app name is refused before its token is checked.
                if target != "sample":
                    self.assertIn("only to a custom launcher", failure)
        self.assertEqual(self.contents(), before)

    def test_dangling_links_do_not_block_changes(self):
        self.write(SHARED, entry())
        self.write(SAVED, OTHER)
        for path in (APPS + "Gone.desktop", ICONS + "gone.png", APPS + "gone-folder"):
            (self.home / path).symlink_to(self.home / "missing" / "target")
        (self.home / ICONS / "fancy.png").write_bytes(OTHER)
        self.write(APPS + "Demo.desktop", desktop(icon="fancy"))
        demo = ICONS + "demo.png"
        self.assertEqual(self.cli("--dry-run", "apps", "install", TARGET)["replaced_icons"], [demo])
        save = ("install", "shared", "--icon", "existing")
        self.assertEqual(self.preview(*save)["replaced_icons"], [demo])
        self.assertEqual(self.remember(*save)["replaced_icons"], [demo])
        self.assertEqual((self.home / demo).read_bytes(), OTHER)

    def test_forget_reaches_a_custom_entry_whose_name_is_now_stock(self):
        stock = self.home.parent / "omarchy/applications/Demo.desktop"
        stock.parent.mkdir(parents=True)
        listed = '[launchers.omarchy]\ninstall = ["Demo"]\n'
        for label, shipped, other in (
            ("shipped", True, "version = 1\n"),
            ("listed in another scope", False, listed),
            ("both", True, listed),
        ):
            with self.subTest(label):
                stock.write_text(desktop()) if shipped else stock.unlink(missing_ok=True)
                self.write(LAPTOP, other)
                self.write(LOCAL, '[machine]\nprofile = "laptop"\n')
                self.write(SHARED, entry())
                self.write(SAVED, PNG)
                self.cli("validate", fail=True)
                self.assertEqual(self.preview("forget")["removed_icons"], [SAVED])
                self.assertEqual(self.remember("forget")["removed_icons"], [SAVED])
                self.assertNotIn("Demo", self.text(SHARED))
                self.assertEqual(self.text(LAPTOP), other)
                self.cli("validate")

    def test_stock_preference_cannot_collide_with_a_custom_entry(self):
        stock = self.home.parent / "omarchy/applications/Demo.desktop"
        stock.parent.mkdir(parents=True)
        stock.write_text(desktop())
        self.write(LAPTOP, entry())
        for action in ("install", "remove", "ignore"):
            self.refused("apps", "remember", TARGET, action, "shared", contains="laptop configuration")
        self.remember("forget", "laptop")
        self.remember("install")
        self.cli("validate")

    def test_saved_file_that_is_not_an_image_is_kept(self):
        for action in (("forget",), ("install", "shared", "--icon", "theme", "--icon-name", "alpha")):
            with self.subTest(action):
                self.write(SHARED, entry())
                self.write(SAVED, b"not a png")
                self.assertNotIn("removed_icons", self.preview(*action))
                self.assertNotIn("removed_icons", self.remember(*action))
                self.assertNotIn("demo.png", self.text(SHARED))
                self.assertEqual((self.home / SAVED).read_bytes(), b"not a png")

    def test_dotted_theme_icon_survives_a_reinstall(self):
        # Omarchy's installer drops the last part of a dotted icon name.
        stub = self.write(
            "bin/omarchy",
            """#!/bin/sh
case "$1 $2" in
"region "*) echo us ;;
"commands "*) echo '{"commands": []}' ;;
"tui install")
  icon=$(printf %s "${6%.*}" | tr A-Z. a-z-)
  mkdir -p "$HOME/.local/share/applications"
  printf '[Desktop Entry]\\nVersion=1.0\\nName=%s\\nExec=xdg-terminal-exec --app-id=TUI.%s -e %s\\n' \\
    "$3" "$5" "$4" > "$HOME/.local/share/applications/$3.desktop"
  printf 'Terminal=false\\nType=Application\\nIcon=%s\\n' "$icon" >> "$HOME/.local/share/applications/$3.desktop"
  ;;
esac
""",
        )
        stub.chmod(0o755)
        (self.home / APPS / "Demo.desktop").unlink()
        self.write(
            SHARED,
            '[[launchers.tui]]\nname = "Demo"\ncommand = "sample"\nstyle = "tile"\n'
            'icon = "org.gnome.Calculator"\n',
        )
        for _ in range(2):
            self.assertIn("org.gnome.Calculator", self.cli("--dry-run", "apps", "install", TARGET))
            self.cli("--yes", "apps", "install", TARGET)
            self.assertIn("Icon=org.gnome.Calculator\n", self.text(APPS + "Demo.desktop"))
            self.assertEqual(self.row()["change"], "")
            self.assertEqual(self.cli("plan"), [])
            self.cli("--yes", "apps", "remove", TARGET)

    def test_empty_saved_icon_folder_is_removed(self):
        for scope, folder in (
            ("shared", ".config/omasync/icons"),
            ("local", ".local/state/omasync/icons"),
        ):
            with self.subTest(scope):
                self.remember("install", scope, "--icon", "existing")
                note = self.write(folder + "/notes.txt", "mine")
                self.assertEqual(self.preview("forget", scope)["removed_icons"], [folder + "/demo.png"])
                self.remember("forget", scope)
                self.assertEqual(list((self.home / folder).iterdir()), [note])
                note.unlink()
                # Nothing was deleted from the folder this time, so it stays.
                self.remember("install", scope, "--icon", "default")
                self.remember("forget", scope)
                self.assertTrue(self.exists(folder))

                self.write(APPS + "Demo.desktop", desktop())
                self.remember("install", scope, "--icon", "existing")
                self.remember("forget", scope)
                self.assertFalse(self.exists(folder))
                self.assertTrue((self.home / folder).parent.is_dir())
                self.remember("install", scope, "--icon", "existing")
                self.assertEqual((self.home / folder / "demo.png").read_bytes(), PNG)
                self.remember("forget", scope)
        # Uninstalling never removes the shared icon theme folder.
        self.cli("--yes", "apps", "remove", TARGET)
        self.assertFalse(self.exists(ICONS + "demo.png"))
        self.assertTrue(self.exists(ICONS))

    def test_folder_removal_failure_is_ignored(self):
        self.write(SHARED, entry())
        self.write(SAVED, PNG)
        self.py("""
import configuration as c, pathlib
def fail(self):
    raise PermissionError("denied")
pathlib.Path.rmdir = fail
assert c.remember("launcher:Demo", "forget", "shared")["removed_icons"] == [".config/omasync/icons/demo.png"]
assert (c.CONFIG / "icons").is_dir()
""")

    def test_human_install_preview_shows_the_redacted_target(self):
        self.write(ICONS + "demo.png", OTHER)
        self.write(SAVED, PNG)
        private = entry().replace("example.org/a", "example.org/a?token=private")
        program = '[[launchers.tui]]\nname = "Demo"\ncommand = "sample"\nicon = "demo.png"\n'
        preview = ("--dry-run", "apps", "install", TARGET)
        for text, target in ((private, "https://example.org/a"), (program, "sample")):
            with self.subTest(target):
                self.write(SHARED, text)
                lines = self.run_cli(*preview).splitlines()
                self.assertIn("  Opens: " + target, lines)
                self.assertIn("  Replaces icon: ~/" + ICONS + "demo.png", lines)
                self.assertNotIn("private", "".join(lines))
                self.assertEqual(
                    set(self.cli(*preview)), {"action", "name", "command", "replaced_icons"}
                )


if __name__ == "__main__":
    unittest.main()

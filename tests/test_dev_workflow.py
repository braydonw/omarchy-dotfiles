import contextlib
import io
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "lib")]

import check_release
from common import build_info

ID = "braydonw.omasync"


def changelog(version="0.17.0", previous="0.16.0", unreleased=""):
    return (
        f"# Changelog\n\n## [Unreleased]\n{unreleased}\n## [{version}] - 2027-02-03\n\n### Added\n\n- Thing.\n\n"
        f"## [{previous}] - 2027-02-03\n\n### Added\n\n- Thing.\n\n"
        f"[Unreleased]: https://example.com/compare/v{version}...HEAD\n"
        f"[{version}]: https://example.com/compare/v{previous}...v{version}\n"
    )


class ReleaseCheckTests(unittest.TestCase):
    def release(self, title="Release v0.17.0: add things", version="0.17.0", base="0.16.0", text=None):
        released = changelog(base, "0.15.0")
        return check_release.check_change(
            title, version, base, text or changelog(version, base), released
        )

    def test_valid_releases(self):
        self.assertEqual(self.release(), [])
        for version in ("0.16.1", "1.0.0"):
            self.assertEqual(self.release(f"Release v{version}: x", version), [])

    def test_bad_titles(self):
        for title in (
            "Add things",
            "Release 0.17.0: add things",
            "Release v0.17.0",
            "Release v0.17.0: ",
            "Release v0.16.1: add things",
            "Release v0.17.0: add things (#14)",
            "Release v0.17.0: add things (#14) ",
            "Release v0.017.0: add things",
        ):
            with self.subTest(title=title):
                self.assertEqual(len(self.release(title)), 1)

    def test_bad_version_steps(self):
        for version in ("0.16.0", "0.15.9", "0.16.2", "0.17.1", "0.18.0", "1.0.1"):
            with self.subTest(version=version):
                self.assertIn(
                    "does not follow", "".join(self.release(f"Release v{version}: x", version))
                )

    def test_changelog_must_match(self):
        self.assertTrue(self.release(text=changelog(unreleased="\n- Left behind.\n")))
        self.assertTrue(self.release(text=changelog("0.16.1")))
        for day in ("soon", "2027-99-99", "20270203"):
            self.assertTrue(self.release(text=changelog().replace("2027-02-03", day, 1)))
        self.assertTrue(self.release(text=changelog().replace("- Thing.\n", "", 1)))
        self.assertTrue(self.release(text=changelog().replace("## [0.16.0] - 2027-02-03\n", "")))
        self.assertTrue(self.release(text=changelog().replace("v0.17.0...HEAD", "v0.16.0...HEAD")))

    def test_other_changes_keep_the_version(self):
        check = check_release.check_change
        for title in ("Add things", "Add things (#14)", "Release the lock sooner"):
            self.assertEqual(check(title, "0.16.0", "0.16.0", "", ""), [])
        self.assertEqual(len(check("Add things", "0.17.0", "0.16.0", "", "")), 1)
        self.assertTrue(check("Release v0.16.0: x", "0.16.0", "0.16.0", "", ""))

    def test_released_notes_are_final(self):
        released = changelog()
        check = check_release.check_released
        self.assertEqual(check(changelog(unreleased="\n### Added\n\n- New.\n"), released), [])
        self.assertEqual(check(changelog("0.16.0", "0.15.0"), released), [])
        moved = released.replace("- Thing.\n", "- Thing.\n- New.\n", 1)
        self.assertEqual(len(check(moved, released)), 1)
        self.assertIn("[0.17.0]", check(moved, released)[0])

    def test_current_files_are_consistent(self):
        same = ["--base-manifest", str(ROOT / "manifest.json")]
        same += ["--base-changelog", str(ROOT / "CHANGELOG.md")]
        self.assertEqual(check_release.main(["--title", "Add things", *same]), 0)
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(check_release.main(["--title", "Release v0.0.1: x", *same]), 1)


class BuildInfoTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "repo"
        self.root.mkdir()
        (self.root / "manifest.json").write_text(json.dumps({"version": "1.2.3"}))

    def git(self, *args):
        env = {"HOME": str(self.root), "PATH": os.environ["PATH"], "GIT_CONFIG_GLOBAL": "/dev/null"}
        who = ["-c", "user.name=T", "-c", "user.email=t@example.com"]
        subprocess.run(["git", "-C", str(self.root), *who, *args], check=True, env=env)

    def test_branch_worktree_and_detached_commit(self):
        self.git("init", "-q", "-b", "main")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "x")
        self.assertEqual(build_info(self.root), {"version": "1.2.3", "branch": "main"})
        tree = self.root.parent / "tree"
        self.git("worktree", "add", "-q", "-b", "feature/x", str(tree))
        self.assertEqual(build_info(tree), {"version": "1.2.3", "branch": "feature/x"})
        self.git("checkout", "-q", "--detach")
        self.assertRegex(build_info(self.root)["branch"], r"^[0-9a-f]{7}$")

    def test_missing_or_broken_files(self):
        self.assertEqual(build_info(self.root), {"version": "1.2.3", "branch": ""})
        for text in ("{", "[]", "{}"):
            (self.root / "manifest.json").write_text(text)
            self.assertEqual(build_info(self.root), {"version": "", "branch": ""})
        for content in (b"gitdir: /missing", b"\xff"):
            (self.root / ".git").write_bytes(content)
            self.assertEqual(build_info(self.root)["branch"], "")


class LiveScriptTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.home, self.main, self.tree = root / "home", root / "main", root / "tree"
        self.calls, stubs = root / "calls", root / "stubs"
        stubs.mkdir()
        self.write(
            stubs / "omarchy",
            f'#!/bin/bash\necho "$*" >> "{self.calls}"\n[[ "$1 $2" == "$FAIL_ON" ]] && exit 1\n'
            '[[ -n "${PROBE:-}" && "$1" == restart ]] && ! flock -n "$PROBE" true && '
            f'echo "probe locked" >> "{self.calls}"\nexit 0\n',
        )
        (stubs / "omarchy").chmod(0o755)
        self.env = {
            "HOME": str(self.home),
            "PATH": f"{stubs}:{os.environ['PATH']}",
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "FAIL_ON": "",
        }
        for path, text in (
            ("manifest.json", f'{{"id": "{ID}"}}'),
            ("bin/omasync", "cli"),
            ("skills/omasync/SKILL.md", "skill"),
            ("scripts/live", (ROOT / "scripts/live").read_text()),
        ):
            self.write(self.main / path, text)
        (self.main / "scripts/live").chmod(0o755)
        self.git("init", "-q", "-b", "main")
        self.git("add", ".")
        self.git("-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-qm", "start")
        self.git("worktree", "add", "-q", "-b", "feature/x", str(self.tree))

        self.plugin = self.home / ".config/omarchy/plugins" / ID
        self.cli = self.home / ".local/bin/omasync"
        self.skill = self.home / ".agents/skills/omasync"
        for link, target in (
            (self.plugin, self.main),
            (self.cli, self.main / "bin/omasync"),
            (self.skill, self.main / "skills/omasync"),
        ):
            link.parent.mkdir(parents=True)
            link.symlink_to(target)

    def write(self, path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.main), *args], check=True, env=self.env)

    def live(self, checkout, *args, code=0):
        proc = subprocess.run(
            [str(checkout / "scripts/live"), *args],
            check=False,
            env=self.env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, code, proc.stderr)
        return proc.stdout + proc.stderr

    def assertLive(self, checkout):
        self.assertEqual(self.plugin.resolve(), checkout)
        self.assertEqual(self.cli.resolve(), checkout / "bin/omasync")
        self.assertEqual(self.skill.resolve(), checkout / "skills/omasync")

    def test_preview_and_reset_move_everything_together(self):
        self.assertIn("Normal:", self.live(self.main, "status"))
        self.assertFalse(self.calls.exists())
        self.assertIn("feature/x", self.live(self.tree, "preview"))
        self.assertLive(self.tree)
        self.assertIn("Preview:", self.live(self.main, "status"))
        self.assertIn("restart shell", self.calls.read_text())
        self.assertIn("(main)", self.live(self.main, "reset"))
        self.assertLive(self.main)

    def test_reset_works_after_the_worktree_is_deleted(self):
        self.live(self.tree, "preview")
        self.git("worktree", "remove", str(self.tree))
        self.assertIn("missing checkout", self.live(self.main, "status"))
        self.live(self.main, "reset")
        self.assertLive(self.main)

    def test_nothing_changes_when_a_check_fails(self):
        self.env["FAIL_ON"] = "plugin validate"
        self.assertIn("nothing changed", self.live(self.tree, "preview", code=1))
        self.assertLive(self.main)

    def test_failed_restart_restores_the_previous_checkout(self):
        self.env["FAIL_ON"] = "restart shell"
        self.assertIn("is back on", self.live(self.tree, "preview", code=1))
        self.assertLive(self.main)
        self.assertEqual(self.calls.read_text().count("restart shell"), 2)

    def test_many_worktrees(self):
        for n in range(40):
            self.git("worktree", "add", "-q", "-b", f"feature/{n}", f"{self.tree}-{'x' * 60}-{n}")
        self.assertIn("Normal:", self.live(self.main, "status"))
        self.live(self.tree, "preview")
        self.live(self.main, "reset")
        self.assertLive(self.main)

    def test_refuses_while_omasync_is_busy(self):
        lock = self.home / ".local/state/omasync/lock"
        self.write(lock, "")
        holder = subprocess.Popen(
            ["flock", str(lock), "sh", "-c", "echo held; read _"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        self.addCleanup(holder.communicate, "\n")
        self.assertEqual(holder.stdout.readline(), "held\n")
        self.assertIn("busy", self.live(self.tree, "preview", code=1))
        self.assertLive(self.main)

    def test_refuses_an_installed_copy_or_a_foreign_cli(self):
        self.cli.unlink()
        self.cli.symlink_to("/usr/bin/true")
        self.assertIn("belongs to another", self.live(self.tree, "preview", code=1))
        self.assertEqual(self.plugin.resolve(), self.main)
        self.assertEqual(self.skill.readlink(), self.main / "skills/omasync")
        self.plugin.unlink()
        self.plugin.mkdir()
        self.assertIn("not a development link", self.live(self.tree, "preview", code=1))

    def test_reset_repairs_a_plugin_link_moved_by_hand(self):
        self.plugin.unlink()
        self.plugin.symlink_to(self.tree)
        self.live(self.main, "reset")
        self.assertLive(self.main)

    def test_ignores_git_settings_for_another_repository(self):
        self.env |= {"GIT_DIR": str(self.home), "GIT_WORK_TREE": str(self.home)}
        self.assertIn("Normal:", self.live(self.main, "status"))
        self.live(self.tree, "preview")
        self.assertLive(self.tree)

    def test_holds_the_lock_while_switching_and_cleans_up(self):
        lock = self.home / ".local/state/omasync/lock"
        self.env["PROBE"] = str(lock)
        self.live(self.tree, "preview")
        self.assertIn("probe locked", self.calls.read_text())
        self.assertEqual(lock.stat().st_mode & 0o777, 0o600)
        self.assertEqual([p.name for p in self.plugin.parent.iterdir()], [ID])
        subprocess.run(["flock", "-n", str(lock), "true"], check=True)

    def toggle(self, checkout):
        proc = subprocess.Popen(
            # A background test run ignores Ctrl+C, and Bash cannot trap an ignored signal.
            ["env", "--default-signal=INT", str(checkout / "scripts/live"), "toggle"],
            env=self.env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            start_new_session=True,
        )
        self.addCleanup(proc.communicate)
        for line in proc.stdout:
            if "Press Enter" in line:
                return proc
        return self.fail("the preview did not stay open")

    def wait_for(self, check):
        deadline = time.monotonic() + 10
        while not check() and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertTrue(check())

    def assertReset(self):
        self.wait_for(lambda: "Preview ended" in self.calls.read_text())
        self.assertLive(self.main)

    def test_toggle_holds_until_enter_or_a_closed_terminal(self):
        for finish in ("enter", "close", signal.SIGHUP, signal.SIGINT, signal.SIGTERM):
            with self.subTest(finish=finish):
                self.calls.write_text("")
                proc = self.toggle(self.tree)
                self.assertLive(self.tree)
                self.assertIsNone(proc.poll())
                if finish == "enter":
                    proc.stdin.write("\n")
                    proc.stdin.flush()
                elif finish == "close":
                    proc.stdin.close()
                    proc.stdin = None
                else:
                    os.killpg(proc.pid, finish)
                self.assertEqual(proc.wait(10), 0)
                self.assertReset()

    def test_second_toggle_ends_the_preview_once(self):
        proc = self.toggle(self.tree)
        self.live(self.tree, "toggle")
        self.assertEqual(proc.wait(10), 0)
        self.assertLive(self.main)
        self.assertEqual(self.calls.read_text().count("Preview ended"), 1)

    def test_another_preview_takes_over_without_a_reset(self):
        other = Path(f"{self.tree}-other")
        self.git("worktree", "add", "-q", "-b", "feature/y", str(other))
        first = self.toggle(self.tree)
        second = self.toggle(other)
        self.assertEqual(first.wait(10), 0)
        self.assertLive(other)
        self.assertNotIn("Preview ended", self.calls.read_text())
        self.assertIsNone(second.poll())
        self.live(self.main, "toggle")
        self.assertEqual(second.wait(10), 0)
        self.assertLive(self.main)

    def test_toggle_in_the_normal_checkout_has_nothing_to_preview(self):
        self.assertIn("nothing to preview", self.live(self.main, "toggle", code=1))

    def test_notifications_leave_out_paths(self):
        self.live(self.tree, "preview")
        self.live(self.main, "reset")
        sent = [line for line in self.calls.read_text().splitlines() if line.startswith("notification")]
        self.assertEqual(
            sent,
            [
                "notification send Previewing branch feature/x",
                "notification send Preview ended Running main",
            ],
        )

    def test_usage(self):
        self.live(self.main, code=1)
        self.live(self.main, "other", code=1)


if __name__ == "__main__":
    unittest.main()

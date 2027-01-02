import contextlib
import io
import json
import os
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import time
import unittest
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "lib"), str(ROOT / "tests")]

import bump_version
import check_release
import look
import test_omasync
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
    def release(self, version="0.17.0", base="0.16.0", text=None):
        released = f"## [Unreleased]\n\n## [{base}] - 2027-02-03\n\n### Added\n\n- Thing.\n"
        return check_release.check_change(version, base, text or changelog(version, base), released)

    def test_valid_releases(self):
        for version in ("0.17.0", "1.0.0"):
            self.assertEqual(self.release(version), [])
        fixed = changelog("0.16.1").replace("### Added", "### Fixed", 1)
        self.assertEqual(self.release("0.16.1", text=fixed), [])

    def test_every_change_needs_a_new_version(self):
        for text in (changelog("0.16.0", "0.15.0"), changelog("0.16.0", "0.15.0", "\n- New.\n")):
            errors = self.release("0.16.0", text=text)
            self.assertEqual(len(errors), 1)
            self.assertIn("needs a new version", errors[0])

    def test_new_capabilities_need_a_minor_version(self):
        self.assertIn("Use a minor version", "".join(self.release("0.16.1")))

    def test_bad_version_steps(self):
        for version in ("0.15.9", "0.16.2", "0.17.1", "0.18.0", "1.0.1"):
            with self.subTest(version=version):
                self.assertIn("does not follow", "".join(self.release(version)))
        for version in ("", "0.17", "0.017.0", "0.17.0-rc1"):
            with self.subTest(version=version):
                self.assertIn("1.2.3", self.release(version)[0])

    def test_two_pull_requests_cannot_share_a_version(self):
        # Keeping both sides of a changelog conflict leaves the version main already has.
        main = changelog("0.17.0")
        both = main.replace("## [0.17.0]", "## [0.17.0] - 2027-02-04\n\n- Mine.\n\n## [0.17.0]", 1)
        self.assertTrue(check_release.check_change("0.17.0", "0.17.0", both, main))
        self.assertTrue(check_release.check_change("0.18.0", "0.17.0", both, main))

    def test_changelog_must_match(self):
        self.assertTrue(self.release(text=changelog(unreleased="\n- Left behind.\n")))
        self.assertTrue(self.release(text=changelog("0.16.1")))
        for day in ("soon", "2027-99-99", "20270203"):
            self.assertTrue(self.release(text=changelog().replace("2027-02-03", day, 1)))
        self.assertTrue(self.release(text=changelog().replace("- Thing.\n", "", 1)))
        self.assertTrue(self.release(text=changelog().replace("## [0.16.0] - 2027-02-03\n", "")))
        self.assertTrue(self.release(text=changelog().replace("v0.17.0...HEAD", "v0.16.0...HEAD")))

    def test_released_notes_are_final(self):
        released = changelog()
        check = check_release.check_released
        self.assertEqual(check(changelog(unreleased="\n### Added\n\n- New.\n"), released), [])
        self.assertTrue(check("# Changelog\n\n## [Unreleased]\n", released))
        redated = released.replace("2027-02-03", "2027-02-04", 1)
        self.assertEqual(len(check(redated, released)), 1)
        added = released.replace("## [0.17.0]", "## [0.18.0] - 2027-03-04\n\n- New.\n\n## [0.17.0]")
        self.assertEqual(len(check(added, released)), 1)
        self.assertEqual(check(added, released, "0.18.0"), [])
        copy = "## [0.16.0] - 2027-02-03\n\n- Other.\n\n"
        doubled = released.replace("## [0.16.0]", copy + "## [0.16.0]", 1)
        for text in (doubled, released + "\n## [0.18.0] - 2027-03-04\n\n- New.\n"):
            self.assertEqual(len(check(text, released)), 1)
        moved = released.replace("- Thing.\n", "- Thing.\n- New.\n", 1)
        self.assertEqual(len(check(moved, released)), 1)
        self.assertIn("[0.17.0]", check(moved, released)[0])

    def test_current_files_are_consistent(self):
        text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        version = check_release.manifest_version(ROOT / "manifest.json")
        previous = check_release.sections(text)[2][0].partition("]")[0].removeprefix("[")
        self.assertEqual(check_release.check_changelog(text, version, previous), [])
        same = ["--base-manifest", str(ROOT / "manifest.json")]
        same += ["--base-changelog", str(ROOT / "CHANGELOG.md")]
        with contextlib.redirect_stderr(io.StringIO()) as errors:
            self.assertEqual(check_release.main(same), 1)
        self.assertIn("needs a new version", errors.getvalue())


class VersionTests(unittest.TestCase):
    def test_bump(self):
        manifest = '{\n  "version": "0.17.0"\n}\n'
        for wanted, version in (("minor", "0.18.0"), ("patch", "0.17.1"), ("1.0.0", "1.0.0")):
            kind = "Fixed" if wanted == "patch" else "Added"
            text = changelog(unreleased=f"\n### {kind}\n\n- New.\n")
            with self.subTest(wanted=wanted):
                new, new_manifest, new_text = bump_version.bump(manifest, text, wanted, "2027-03-04")
                self.assertEqual((new, json.loads(new_manifest)["version"]), (version, version))
                self.assertIn(
                    f"## [Unreleased]\n\n## [{version}] - 2027-03-04\n\n### {kind}\n\n- New.", new_text
                )
                self.assertIn(f"/compare/v0.17.0...v{version}\n", new_text)
        for wanted in ("0.19.0", "0.17.0", "major", "1"):
            with self.subTest(wanted=wanted), self.assertRaises(ValueError):
                bump_version.bump(manifest, text, wanted, "2027-03-04")
        with self.assertRaisesRegex(ValueError, "empty"):
            bump_version.bump(manifest, changelog(), "minor", "2027-03-04")

    def test_tag_only_a_commit_that_changes_the_version(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        repo, stubs, calls = root / "repo", root / "stubs", root / "calls"
        repo.mkdir()
        stubs.mkdir()
        # Stands in for GitHub. TAGGED is the commit that already has the tag.
        (stubs / "gh").write_text(
            f'#!/bin/bash\necho "$*" >> "{calls}"\n'
            'case "$2" in\n*/commits/refs/tags/*) [[ -n $TAGGED ]] && echo "$TAGGED" ;;\n*/git/tags) echo abc ;;\nesac\n'
        )
        (stubs / "gh").chmod(0o755)
        env = {
            "HOME": tmp.name,
            "PATH": f"{stubs}:{os.environ['PATH']}",
            "GIT_CONFIG_GLOBAL": "/dev/null",
        }
        env |= {"GITHUB_REPOSITORY": "o/r", "TAGGED": ""}

        def git(*args):
            who = ["-c", "user.name=T", "-c", "user.email=t@example.com"]
            proc = subprocess.run(
                ["git", "-C", str(repo), *who, *args],
                check=True,
                env=env,
                capture_output=True,
                text=True,
            )
            return proc.stdout.strip()

        def tag(code=0, **extra):
            calls.write_text("")
            proc = subprocess.run([ROOT / "scripts/tag-version"], check=False, cwd=repo, env=env | extra)
            self.assertEqual(proc.returncode, code)
            return calls.read_text()

        git("init", "-q")
        for version in ("1.0.0", "1.1.0", "1.1.0"):
            (repo / "manifest.json").write_text(json.dumps({"version": version}))
            git("add", ".")
            git("commit", "-q", "--allow-empty", "-m", version)
        self.assertEqual(tag(), "")
        git("checkout", "-q", "HEAD^")
        head, sent = git("rev-parse", "HEAD"), tag()
        self.assertIn(f"git/tags -f tag=v1.1.0 -f message=v1.1.0 -f object={head}", sent)
        self.assertIn("git/refs -f ref=refs/tags/v1.1.0 -f sha=abc", sent)
        self.assertNotIn("git/refs", tag(TAGGED=head))
        self.assertNotIn("git/refs", tag(code=1, TAGGED="other"))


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
        (self.root / ".git/HEAD").write_text("ref: refs/heads/.invalid\n")
        self.assertEqual(build_info(self.root)["branch"], "")
        (self.root / ".git/HEAD").write_text("ref: refs/heads/main\n")
        self.git("checkout", "-q", "--detach")
        self.assertRegex(build_info(self.root)["branch"], r"^[0-9a-f]{7}$")

    def test_missing_or_broken_files(self):
        self.assertEqual(build_info(self.root), {"version": "1.2.3", "branch": ""})
        for text in ("{", "[]", "{}", '{"version": null}'):
            (self.root / "manifest.json").write_text(text)
            self.assertEqual(build_info(self.root), {"version": "", "branch": ""})
        (self.root / "HEAD").write_text("ref: refs/heads/wrong\n")
        for content in (b"", b"gitdir: /missing", b"\xff"):
            (self.root / ".git").write_bytes(content)
            self.assertEqual(build_info(self.root)["branch"], "")


class LiveScriptTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(self.wait_until_idle)
        root = Path(tmp.name).resolve()
        self.root = root
        self.home, self.main, self.tree = root / "home", root / "main", root / "tree"
        self.calls, stubs = root / "calls", root / "stubs"
        stubs.mkdir()
        self.write(
            stubs / "omarchy",
            f'#!/bin/bash\necho "$*" >> "{self.calls}"\n'
            '[[ -n "${PROBE:-}" && "$1" == restart ]] && ! flock -n "$PROBE" true && '
            f'echo "probe locked" >> "{self.calls}"\n'
            # The first call to find a gate waits there until the test opens it.
            f'if mv "{root}/gate-$1" "{root}/held-$1" 2>/dev/null; then\n'
            f'  while [[ -e "{root}/held-$1" ]]; do sleep 0.02; done\nfi\n'
            f'[[ "$1 $2" != "$FAIL_ON" && ! -e "{root}/fail-$1" ]]\n',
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
        self.hold_lock()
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

    def hold_lock(self):
        lock = self.home / ".local/state/omasync/lock"
        lock.parent.mkdir(parents=True, exist_ok=True)
        holder = subprocess.Popen(
            ["flock", str(lock), "sh", "-c", "echo held; read _"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        self.addCleanup(holder.communicate)
        self.assertEqual(holder.stdout.readline(), "held\n")
        return holder

    def gate(self, name):
        """Stop the next `omarchy NAME` call. Returns a check that it waits, and a release."""
        held = self.root / f"held-{name}"
        (self.root / f"gate-{name}").write_text("")
        self.addCleanup(held.unlink, missing_ok=True)
        return lambda: self.wait_for(held.exists), held.unlink

    def start_toggle(self, checkout, **env):
        proc = subprocess.Popen(
            # The test run may ignore these, and Bash cannot trap an ignored signal.
            ["env", "--default-signal=HUP,INT,TERM", str(checkout / "scripts/live"), "toggle"],
            env=self.env | env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            start_new_session=True,
        )
        self.addCleanup(lambda: proc.stdout.closed or proc.communicate())
        return proc

    def toggle(self, checkout):
        proc = self.start_toggle(checkout)
        for line in proc.stdout:
            if "Press Enter" in line:
                return proc
        return self.fail("the preview did not stay open")

    def wait_for(self, check):
        deadline = time.monotonic() + 10
        while not check() and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertTrue(check())

    def wait_until_idle(self):
        """Wait for a background reset, which holds the lock until it exits."""
        lock = self.home / ".local/state/omasync/lock"
        if lock.exists():
            subprocess.run(["flock", "-w", "10", str(lock), "true"], check=True)

    def assertReset(self):
        self.wait_for(lambda: "Omasync preview ended" in self.calls.read_text())
        self.wait_until_idle()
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
        self.assertEqual(self.calls.read_text().count("Omasync preview ended"), 1)

    def test_another_preview_takes_over_without_a_reset(self):
        other = self.other_tree()
        first = self.toggle(self.tree)
        second = self.toggle(other)
        self.assertEqual(first.wait(10), 0)
        self.assertLive(other)
        self.assertNotIn("Omasync preview ended", self.calls.read_text())
        self.assertIsNone(second.poll())
        self.live(self.main, "toggle")
        self.assertEqual(second.wait(10), 0)
        self.assertLive(self.main)

    def enter(self, proc):
        proc.stdin.write("\n")
        proc.stdin.flush()
        self.assertEqual(proc.wait(10), 0)

    def other_tree(self):
        other = Path(f"{self.tree}-other")
        self.git("worktree", "add", "-q", "-b", "feature/y", str(other))
        return other

    def test_a_late_reset_leaves_the_next_preview_alone(self):
        for successor in (self.tree, self.other_tree()):
            with self.subTest(successor=successor.name):
                self.calls.write_text("")
                first = self.toggle(self.tree)
                waiting, release = self.gate("plugin")
                self.enter(first)
                waiting()
                # Let the worktree look free, as a reset from elsewhere would.
                if successor == self.tree:
                    self.live(self.main, "reset")
                second = self.toggle(successor)
                before = self.calls.read_text().count("Omasync preview ended")
                release()
                time.sleep(1.5)
                self.assertLive(successor)
                self.assertIsNone(second.poll())
                self.assertEqual(self.calls.read_text().count("Omasync preview ended"), before)
                self.enter(second)
                self.wait_for(lambda: self.plugin.resolve() == self.main)
                self.wait_until_idle()
                self.assertLive(self.main)

    def test_a_late_second_toggle_leaves_the_next_preview_alone(self):
        first = self.toggle(self.tree)
        waiting, release = self.gate("plugin")
        late = self.start_toggle(self.tree)
        waiting()
        second = self.toggle(self.other_tree())
        release()
        self.assertEqual(late.wait(10), 0)
        self.assertIn("nothing changed", late.stdout.read())
        self.assertEqual(first.wait(10), 0)
        self.assertEqual(self.plugin.resolve().name, "tree-other")
        self.assertIsNone(second.poll())
        self.enter(second)
        self.assertReset()

    def test_stopping_a_second_toggle_still_ends_the_preview(self):
        first = self.toggle(self.tree)
        waiting, release = self.gate("restart")
        second = self.start_toggle(self.tree)
        waiting()
        os.killpg(second.pid, signal.SIGTERM)
        release()
        self.assertEqual(first.wait(10), 0)
        self.assertReset()

    @unittest.skipIf(os.getuid() == 0, "root can write anywhere")
    def test_an_unwritable_state_directory_changes_nothing(self):
        first = self.toggle(self.tree)
        other, state = self.other_tree(), self.home / ".local/state/omasync"
        state.chmod(0o500)
        self.addCleanup(state.chmod, 0o700)
        self.assertIn("nothing changed", self.live(other, "toggle", code=1))
        self.assertLive(self.tree)
        self.assertIsNone(first.poll())
        state.chmod(0o700)
        self.enter(first)
        self.assertReset()

    def test_ending_waits_for_omasync(self):
        proc = self.toggle(self.tree)
        holder = self.hold_lock()
        self.enter(proc)
        time.sleep(0.5)
        self.assertLive(self.tree)
        holder.communicate("\n")
        self.assertReset()

    def test_a_failed_end_is_reported(self):
        proc = self.toggle(self.tree)
        (self.root / "fail-restart").write_text("")
        self.enter(proc)
        self.wait_for(lambda: "Omasync preview did not end cleanly" in self.calls.read_text())
        (self.root / "fail-restart").unlink()
        self.live(self.main, "reset")
        self.assertLive(self.main)

    def test_stopping_during_startup_ends_the_preview(self):
        for stop in ("close", signal.SIGHUP, signal.SIGINT, signal.SIGTERM):
            with self.subTest(stop=stop):
                self.calls.write_text("")
                waiting, release = self.gate("restart")
                proc = self.start_toggle(self.tree)
                waiting()
                if stop == "close":
                    proc.stdout.close()
                    proc.stdin.close()
                    proc.stdin = None
                    os.killpg(proc.pid, signal.SIGHUP)
                else:
                    os.killpg(proc.pid, stop)
                release()
                proc.wait(10)
                self.assertReset()

    def test_a_failed_takeover_leaves_the_first_preview_in_charge(self):
        first = self.toggle(self.tree)
        waiting, release = self.gate("restart")
        second = self.start_toggle(self.other_tree(), FAIL_ON="restart shell")
        waiting()
        time.sleep(1.5)
        self.assertIsNone(first.poll())
        release()
        self.assertEqual(second.wait(10), 1)
        self.assertLive(self.tree)
        self.assertIsNone(first.poll())
        self.enter(first)
        self.assertReset()

    def test_toggle_in_the_normal_checkout_has_nothing_to_preview(self):
        self.assertIn("nothing to preview", self.live(self.main, "toggle", code=1))

    def test_toggle_from_main_does_not_reset_a_concurrent_preview(self):
        self.live(self.tree, "preview")
        other = self.other_tree()
        waiting, release = self.gate("plugin")
        late = self.start_toggle(self.main)
        waiting()
        self.live(other, "preview")
        release()
        self.assertEqual(late.wait(10), 0)
        self.assertIn("nothing changed", late.stdout.read())
        self.assertLive(other)
        self.live(self.main, "reset")
        self.assertLive(self.main)

    @unittest.skipIf(os.getuid() == 0, "root can write anywhere")
    def test_failed_follow_plugin_rolls_back_preview_and_keeps_reset_on_main(self):
        skills_dir = self.skill.parent
        skills_dir.chmod(0o555)
        self.addCleanup(skills_dir.chmod, 0o755)
        out = self.live(self.tree, "preview", code=1)
        self.assertIn("back on", out)
        self.assertLive(self.main)
        self.assertEqual([p.name for p in self.plugin.parent.iterdir()], [ID])
        # A failed mv after ln cleans up its temporary link before rollback overwrites $tmp.
        skills_dir.chmod(0o755)
        self.skill.unlink()
        self.skill.symlink_to(self.main / "skills/omasync")
        mv_stub = self.root / "stubs/mv"
        mv_stub.write_text(
            f'#!/bin/bash\n[[ "$*" == *"{self.skill}"* ]] && exit 1\nexec /usr/bin/mv "$@"\n'
        )
        mv_stub.chmod(0o755)
        self.addCleanup(mv_stub.unlink, missing_ok=True)
        out = self.live(self.tree, "preview", code=1)
        mv_stub.unlink()
        self.assertIn("back on", out)
        self.assertLive(self.main)
        self.assertEqual([p.name for p in skills_dir.iterdir()], ["omasync"])
        # On reset after a deleted worktree, keep the plugin on main instead of restoring a dangling link.
        self.live(self.tree, "preview")
        self.skill.unlink()
        self.skill.symlink_to(self.main / "skills/omasync")
        self.git("worktree", "remove", "--force", str(self.tree))
        skills_dir.chmod(0o555)
        out = self.live(self.main, "reset", code=1)
        self.assertIn("now using", out)
        self.assertEqual(self.plugin.resolve(), self.main)

    def test_toggle_resets_when_started_inside_a_deleted_worktree(self):
        stub = self.root / "stubs/omarchy"
        stub.write_text(
            f'#!/bin/bash\n{sys.executable} -c "import os; os.getcwd()" || exit 1\n'
            + stub.read_text().removeprefix("#!/bin/bash\n")
        )
        proc = subprocess.Popen(
            ["env", "--default-signal=HUP,INT,TERM", str(self.tree / "scripts/live"), "toggle"],
            cwd=self.tree,
            env=self.env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            start_new_session=True,
        )
        self.addCleanup(lambda: proc.stdout.closed or proc.communicate())
        for line in proc.stdout:
            if "Press Enter" in line:
                break
        self.assertLive(self.tree)
        self.git("worktree", "remove", "--force", str(self.tree))
        self.enter(proc)
        self.assertReset()

    def test_notifications_leave_out_paths(self):
        self.live(self.tree, "preview")
        self.live(self.main, "reset")
        sent = [line for line in self.calls.read_text().splitlines() if line.startswith("notification")]
        self.assertEqual(
            sent,
            [
                "notification send Omasync preview started feature/x",
                "notification send Omasync preview ended Running main",
            ],
        )

    def test_usage(self):
        self.live(self.main, code=1)
        self.live(self.main, "other", code=1)


def _make_png_with_text():
    def chunk(kind, data):
        crc = zlib.crc32(kind + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    idat = zlib.compress(b"\x00\x00\x00\x00")
    return (
        look.PNG_SIGNATURE
        + chunk(b"IHDR", ihdr)
        + chunk(b"tEXt", b"Software\x00personal-machine")
        + chunk(b"IDAT", idat)
        + chunk(b"IEND", b"")
    )


class LookTests(unittest.TestCase):
    def test_parse_property(self):
        self.assertEqual(look.parse_property("preview=dirty"), ("preview", "dirty"))
        self.assertEqual(look.parse_property("count=42"), ("count", 42))
        self.assertEqual(look.parse_property("fetching=true"), ("fetching", True))
        self.assertEqual(look.parse_property("items=[1,2]"), ("items", [1, 2]))
        for bad in ("preview", "=dirty", "1bad=x", "a-b=x"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                look.parse_property(bad)

    def test_headless_envs_strip_display_bus_git_and_compositor(self):
        dirty = {
            "PATH": "/usr/bin",
            "WAYLAND_DISPLAY": "wayland-1",
            "WAYLAND_SOCKET": "3",
            "DISPLAY": ":0",
            "XAUTHORITY": "/tmp/.Xauth",
            "HYPRLAND_INSTANCE_SIGNATURE": "sig",
            "DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/user/1000/bus",
            "DBUS_SESSION_BUS_PID": "999",
            "XDG_RUNTIME_DIR": "/run/user/1000",
            "XDG_DATA_HOME": "/real/data",
            "OMARCHY_LANGUAGE_FILE": "/real/lang",
            "GIT_INDEX_FILE": "/tmp/caller-index",
            "GIT_DIR": "/tmp/caller-git",
            "QT_QPA_PLATFORM": "wayland;xcb",
            "QT_QPA_PLATFORMTHEME": "qtengine",
            "QT_STYLE_OVERRIDE": "kvantum",
            "QT_IM_MODULE": "fcitx",
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env = look.headless_env(
                root / "home", root / "runtime", base_env=dirty, omarchy_path=root / "omarchy"
            )
            for key in (*look.HEADLESS_DROP_ENV, "GIT_INDEX_FILE", "GIT_DIR"):
                self.assertNotIn(key, env)
            self.assertEqual(env["QT_QPA_PLATFORM"], "offscreen")
            self.assertEqual(env["QT_QUICK_BACKEND"], "software")
            self.assertEqual(env["HOME"], str(root / "home"))
            self.assertEqual(env["XDG_DATA_HOME"], str(root / "home/.local/share"))
            self.assertEqual(env["XDG_RUNTIME_DIR"], str(root / "runtime"))
            self.assertEqual(env["OMARCHY_PATH"], str(root / "omarchy"))

            iso = test_omasync.isolated_env(root / "home", runtime_dir=root / "runtime", base_env=dirty)
            for key in (
                "WAYLAND_DISPLAY",
                "DISPLAY",
                "HYPRLAND_INSTANCE_SIGNATURE",
                "DBUS_SESSION_BUS_ADDRESS",
                "GIT_INDEX_FILE",
                "GIT_DIR",
            ):
                self.assertNotIn(key, iso)
            self.assertEqual(iso["XDG_RUNTIME_DIR"], str(root / "runtime"))
            self.assertEqual(iso["GIT_CONFIG_GLOBAL"], os.devnull)

            # Default runtime_dir stays inside home with 0700 permissions, and git=False still scrubs GIT_*.
            default_home = root / "isolated-home"
            default_home.mkdir()
            iso_nogit = test_omasync.isolated_env(default_home, base_env=dirty, git=False)
            self.assertEqual(iso_nogit["XDG_RUNTIME_DIR"], str(default_home / ".runtime"))
            self.assertEqual((default_home / ".runtime").stat().st_mode & 0o777, 0o700)
            self.assertNotIn("GIT_INDEX_FILE", iso_nogit)
            self.assertNotIn("GIT_DIR", iso_nogit)
            self.assertNotIn("GIT_CONFIG_GLOBAL", iso_nogit)

            qt_env = test_omasync.headless_qt_env(root / "home", base_env=dirty)
            for key in (*test_omasync.HEADLESS_QT_ENV_DROP, "GIT_INDEX_FILE", "GIT_DIR"):
                self.assertNotIn(key, qt_env)
            self.assertNotIn("XDG_RUNTIME_DIR", qt_env)
            self.assertEqual(qt_env["QT_QPA_PLATFORM"], "offscreen")
            self.assertEqual(qt_env["QT_QUICK_BACKEND"], "software")
            self.assertEqual(qt_env["HOME"], str(root / "home"))
            self.assertEqual(qt_env["XDG_DATA_HOME"], str(root / "home/.local/share"))

    def test_strip_png_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "shot.png"
            path.write_bytes(_make_png_with_text())
            look.strip_png_metadata(path)
            raw = path.read_bytes()
            self.assertTrue(raw.startswith(look.PNG_SIGNATURE))
            self.assertNotIn(b"tEXt", raw)
            self.assertNotIn(b"personal-machine", raw)
            self.assertIn(b"IHDR", raw)
            self.assertIn(b"IDAT", raw)
            self.assertIn(b"IEND", raw)

            # Truncated PNG without IEND must not be overwritten.
            truncated = Path(tmp) / "truncated.png"
            partial = _make_png_with_text()[:-12]
            truncated.write_bytes(partial)
            look.strip_png_metadata(truncated)
            self.assertEqual(truncated.read_bytes(), partial)

    def test_collect_problems(self):
        plugin = Path("/tmp/demo plugin")
        log = (
            "  WARN: $HYPRLAND_INSTANCE_SIGNATURE is unset. Cannot connect to hyprland.\n"
            "  WARN scene: file:///tmp/demo%20plugin/Omasync.qml:10: ReferenceError: oops\n"
            "  WARN scene: @other.qml:5: TypeError: null access\n"
            " DEBUG qml: PREVIEW_ERROR bad prop"
        )
        problems = look.collect_problems(log, plugin, implicit="0x26", panel_mode=False)
        self.assertEqual(len(problems), 4)
        self.assertIn("ReferenceError: oops", problems[0])
        self.assertIn("TypeError: null access", problems[1])
        self.assertEqual(problems[2], "bad prop")
        self.assertIn("implicit size is 0x26", problems[3])
        panel_problems = look.collect_problems(log, plugin, implicit="0x26", panel_mode=True)
        self.assertEqual(len(panel_problems), 3)
        general = look.collect_problems(
            "  WARN: $HYPRLAND_INSTANCE_SIGNATURE is unset.\n  ERROR: module boom\n",
            plugin,
            include_general=True,
        )
        self.assertEqual(general, ["module boom"])

    def test_populate_home_uses_deterministic_defaults_and_validates_locales(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            real_home = root / "real"
            personal_theme = real_home / ".local/state/omarchy/current/theme"
            personal_theme.mkdir(parents=True)
            (personal_theme / "colors.toml").write_text('background = "#ff00ff"\n', encoding="utf-8")
            (real_home / ".config/omarchy").mkdir(parents=True)
            (real_home / ".config/omarchy/language").write_text("fr\n", encoding="utf-8")

            omarchy = root / "omarchy"
            miasma = omarchy / "themes/miasma"
            miasma.mkdir(parents=True)
            (miasma / "colors.toml").write_text('background = "#101315"\n', encoding="utf-8")
            sample = omarchy / "themes/sample-dark"
            sample.mkdir(parents=True)
            (sample / "colors.toml").write_text('background = "#111111"\n', encoding="utf-8")
            (sample / "shell.toml").write_text("[bar]\nbackground = '#111111'\n", encoding="utf-8")
            locales_dir = omarchy / "default/i18n"
            locales_dir.mkdir(parents=True)
            (locales_dir / "locales.json").write_text(
                json.dumps({"en": {}, "da": {}, "pt-BR": {}}), encoding="utf-8"
            )

            # Default mode must NOT read caller's personal current theme or language.
            default_home = root / "default-home"
            default_home.mkdir()
            look.populate_home(default_home, real_home, omarchy)
            self.assertEqual(
                (default_home / ".local/state/omarchy/current/theme/colors.toml").read_text(
                    encoding="utf-8"
                ),
                'background = "#101315"\n',
            )
            self.assertEqual(
                (default_home / ".config/omarchy/language").read_text(encoding="utf-8"), "en\n"
            )

            # Explicit theme + supported language work.
            fake_home = root / "fake"
            fake_home.mkdir()
            look.populate_home(fake_home, real_home, omarchy, theme="Sample Dark", language="pt-BR")
            self.assertTrue((fake_home / ".local/state/omarchy/current/theme/colors.toml").is_file())
            self.assertTrue((fake_home / ".local/state/omarchy/current/theme/shell.toml").is_file())
            self.assertEqual(
                (fake_home / ".config/omarchy/language").read_text(encoding="utf-8"), "pt-BR\n"
            )

            for bad_theme in ("", "missing-theme", "../escape"):
                with self.subTest(theme=bad_theme), self.assertRaises(ValueError):
                    look.populate_home(fake_home, real_home, omarchy, theme=bad_theme)
            for bad_lang in ("", "../bad", "zh-Hans-CN", "xx"):
                with self.subTest(language=bad_lang), self.assertRaises(ValueError):
                    look.populate_home(fake_home, real_home, omarchy, language=bad_lang)

            # Symlinked parent directories or files inside a copied --home must be rejected without writing outside.
            outside = root / "outside"
            outside.mkdir()
            outside_lang = outside / "language"
            outside_lang.write_text("fr\n", encoding="utf-8")
            outside_colors = outside / "colors.toml"
            outside_colors.write_text('background = "#abcdef"\n', encoding="utf-8")
            outside_shell = outside / "shell.toml"
            outside_shell.write_text("[bar]\n", encoding="utf-8")

            sym_parent = root / "sym-parent"
            (sym_parent / ".config").mkdir(parents=True)
            (sym_parent / ".config/omarchy").symlink_to(outside)
            with self.assertRaises(ValueError):
                look.populate_home(sym_parent, real_home, omarchy, language="da", apply_defaults=False)
            self.assertEqual(outside_lang.read_text(encoding="utf-8"), "fr\n")

            sym_file = root / "sym-file"
            theme_dst = sym_file / ".local/state/omarchy/current/theme"
            theme_dst.mkdir(parents=True)
            (theme_dst / "colors.toml").symlink_to(outside_colors)
            (theme_dst / "shell.toml").symlink_to(outside_shell)
            with self.assertRaises(ValueError):
                look.populate_home(sym_file, real_home, omarchy, theme="miasma", apply_defaults=False)
            self.assertEqual(outside_colors.read_text(encoding="utf-8"), 'background = "#abcdef"\n')
            self.assertTrue(outside_shell.exists())

    def test_plugin_entry_rejects_traversal_and_malformed_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            plugin = Path(tmp) / "plugin"
            plugin.mkdir()
            for content in (
                json.dumps({"entryPoints": {"barWidget": "../escape.qml"}}),
                "[]",
                json.dumps({"entryPoints": "bad"}),
                "{not-json",
            ):
                (plugin / "manifest.json").write_text(content, encoding="utf-8")
                with self.subTest(content=content), self.assertRaises(ValueError):
                    look.plugin_entry(plugin)

    def test_run_quickshell_bounds_timeout_and_cleans_process_group(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pid_file = root / "bg.pid"
            # Background grandchild in same process group should be killed immediately on normal exit.
            cmd = [
                sys.executable,
                "-c",
                (
                    "import pathlib, subprocess, sys; "
                    "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)']); "
                    f"pathlib.Path({str(pid_file)!r}).write_text(str(child.pid)); print('ok', flush=True)"
                ),
            ]
            timed_out, rc, out = look.run_quickshell(cmd, os.environ.copy(), timeout=5)
            self.assertFalse(timed_out)
            self.assertEqual(rc, 0)
            self.assertIn("ok", out)
            bg_pid = int(pid_file.read_text(encoding="utf-8"))
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                try:
                    os.kill(bg_pid, 0)
                except ProcessLookupError:
                    break
                time.sleep(0.05)
            else:
                self.fail(f"background process {bg_pid} survived run_quickshell cleanup")

            # Detached descendant holding stdout open must not hang timeout cleanup.
            start = time.monotonic()
            detached = [
                sys.executable,
                "-c",
                (
                    "import subprocess, sys, time; "
                    "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(5)'], start_new_session=True); "
                    "print('before-timeout', flush=True); time.sleep(5)"
                ),
            ]
            timed_out, _rc, out = look.run_quickshell(
                detached, os.environ.copy(), timeout=0.2, drain_timeout=0.2
            )
            elapsed = time.monotonic() - start
            self.assertTrue(timed_out)
            self.assertIn("before-timeout", out)
            self.assertLess(elapsed, 2.0)

    def test_cli_validation_and_nonzero_quickshell_exit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Reject empty --out, symlink --out, and real $HOME as --home.
            link = root / "out-link.png"
            link.symlink_to(root / "target.png")
            for bad_args in (
                [str(ROOT), "--out", ""],
                [str(ROOT), "--out", str(link)],
                [str(ROOT), "--out", str(root)],
                [str(ROOT), "--delay", "-1"],
                [str(ROOT), "--delay", "5000", "--timeout", "5"],
            ):
                with self.subTest(args=bad_args), contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(look.main(bad_args), 2)

            # Dependency-independent test with fake quickshell returning non-zero exit after writing PNG.
            fake_bin = root / "bin"
            fake_bin.mkdir()
            fake_omarchy = root / "omarchy"
            (fake_omarchy / "shell/Ui").mkdir(parents=True)
            (fake_omarchy / "shell/Commons").mkdir(parents=True)
            fake_qs = fake_bin / "quickshell"
            png_hex = _make_png_with_text().hex()
            fake_qs.write_text(
                f"#!{sys.executable}\n"
                "import pathlib, re, sys\n"
                "cfg = pathlib.Path(sys.argv[sys.argv.index('-p') + 1])\n"
                "qml = (cfg / 'shell.qml').read_text()\n"
                'm = re.search(r\'saveToFile\\("([^"]+)"\\)\', qml)\n'
                f"pathlib.Path(m.group(1)).write_bytes(bytes.fromhex({png_hex!r}))\n"
                "print('PREVIEW_SAVED 27x26 27x26')\n"
                "sys.exit(7)\n",
                encoding="utf-8",
            )
            fake_qs.chmod(0o755)
            out_png = root / "out.png"
            env = test_omasync.isolated_env(
                root / "home",
                runtime_dir=root / "runtime",
                extra={"PATH": str(fake_bin), "OMARCHY_PATH": str(fake_omarchy)},
            )
            # Refuses real $HOME as --home.
            refused = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(ROOT / "scripts/look.py"),
                    str(ROOT),
                    "--home",
                    str(root / "home"),
                ],
                env=env,
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            self.assertEqual(refused.returncode, 2)
            self.assertIn("disposable directory", refused.stderr)

            # Non-zero quickshell exit fails and preserves any existing --out file.
            out_png.write_bytes(b"existing-png")
            proc = subprocess.run(
                [sys.executable, "-B", str(ROOT / "scripts/look.py"), str(ROOT), "--out", str(out_png)],
                env=env,
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            self.assertIn("quickshell exited with status 7", proc.stdout + proc.stderr)
            self.assertEqual(out_png.read_bytes(), b"existing-png")

    @unittest.skipUnless(
        shutil.which("quickshell")
        and (Path(os.environ.get("OMARCHY_PATH", "/usr/share/omarchy")) / "shell/Ui").is_dir(),
        "quickshell and Omarchy shell QML modules are needed for offscreen preview test",
    )
    def test_offscreen_render_bar_and_panel_never_touches_compositor(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake_home = root / "caller-home"
            fake_home.mkdir()
            fixture_home = root / "fixture-home"
            fixture_home.mkdir()
            guard_bin = root / "bin"
            guard_bin.mkdir()
            hypr_log = root / "hyprctl.log"
            hyprctl = guard_bin / "hyprctl"
            hyprctl.write_text(
                "#!/bin/sh\n"
                f'printf "%s|%s|%s|%s\\n" "$WAYLAND_DISPLAY" "$DISPLAY" "$HYPRLAND_INSTANCE_SIGNATURE" "$*" >> {str(hypr_log)!r}\n'
                "exit 1\n",
                encoding="utf-8",
            )
            hyprctl.chmod(0o755)
            env = {
                **os.environ,
                "HOME": str(fake_home),
                "XDG_CONFIG_HOME": str(fake_home / ".config"),
                "PATH": f"{guard_bin}:{os.environ.get('PATH', '')}",
                "WAYLAND_DISPLAY": "blocked-display",
                "DISPLAY": ":999",
                "HYPRLAND_INSTANCE_SIGNATURE": "blocked-sig",
                "DBUS_SESSION_BUS_ADDRESS": "unix:path=/nonexistent/bus",
            }
            bar_out = root / "bar.png"
            bar = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(ROOT / "scripts/look.py"),
                    str(ROOT),
                    "--set",
                    "preview=dirty",
                    "--out",
                    str(bar_out),
                ],
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            self.assertEqual(bar.returncode, 0, bar.stdout + bar.stderr)
            self.assertTrue(bar_out.is_file() and bar_out.stat().st_size > 0)
            self.assertNotIn(b"tEXt", bar_out.read_bytes())

            panel_out = root / "panel.png"
            panel = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(ROOT / "scripts/look.py"),
                    str(ROOT),
                    "--panel",
                    "--home",
                    str(fixture_home),
                    "--theme",
                    "miasma",
                    "--out",
                    str(panel_out),
                ],
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            self.assertEqual(panel.returncode, 0, panel.stdout + panel.stderr)
            self.assertTrue(panel_out.is_file() and panel_out.stat().st_size > 0)
            self.assertNotIn(b"tEXt", panel_out.read_bytes())
            # Combining --home with --theme must not mutate the caller's fixture home.
            self.assertFalse((fixture_home / ".local/state/omarchy/current/theme").exists())

            if hypr_log.exists():
                for line in hypr_log.read_text(encoding="utf-8").splitlines():
                    wayland, x11, sig, argv = line.split("|", 3)
                    self.assertEqual((wayland, x11, sig), ("", "", ""), line)
                    self.assertNotIn("dispatch", argv, line)

            bad = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(ROOT / "scripts/look.py"),
                    str(ROOT),
                    "--set",
                    "noSuchProperty=1",
                ],
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
            self.assertIn("no property noSuchProperty", bad.stdout + bad.stderr)

            readonly = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(ROOT / "scripts/look.py"),
                    str(ROOT),
                    "--set",
                    "indicator=dirty",
                ],
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            self.assertEqual(readonly.returncode, 1, readonly.stdout + readonly.stderr)
            self.assertIn("--set indicator:", readonly.stdout + readonly.stderr)

            # Multi-line QML error from a broken child component must preserve the underlying cause.
            broken_plugin = root / "broken-plugin"
            broken_plugin.mkdir()
            (broken_plugin / "manifest.json").write_text(
                json.dumps({"entryPoints": {"barWidget": "Widget.qml"}}), encoding="utf-8"
            )
            (broken_plugin / "Child.qml").write_text(
                "import QtQuick\nItem { broken !!! }\n", encoding="utf-8"
            )
            (broken_plugin / "Widget.qml").write_text(
                "import QtQuick\nItem { width: 20; height: 20; Child {} }\n", encoding="utf-8"
            )
            broken = subprocess.run(
                [sys.executable, "-B", str(ROOT / "scripts/look.py"), str(broken_plugin)],
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            self.assertEqual(broken.returncode, 1, broken.stdout + broken.stderr)
            self.assertIn("Type Child unavailable", broken.stdout + broken.stderr)
            self.assertIn("Child.qml", broken.stdout + broken.stderr)


if __name__ == "__main__":
    unittest.main()

"""CLI help, version, timer control, argument checks, dry runs, and Bash completion."""

import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import test_omasync
import test_phase2_panel as panel_tests

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "bin/omasync"
HIDDEN_FLAGS = ("--panel", "--terminal", "--primary", "--max-bytes", "--max-chars")
UNCHANGED = "No files, packages, or remotes changed."
TIMER_USAGE = "Use timer status, timer enable, or timer disable"
ACTIVE = (
    "Id=omasync.timer\nLoadState=loaded\nActiveState=active\nResult=success\n\n"
    "Id=omasync.service\nLoadState=loaded\nActiveState=inactive\nResult=success\n"
)
DISABLE = ["--user stop omasync.timer", "--user disable omasync.timer"]
OFF = '[sync]\ncheck_interval = "off"\n[notifications]\ndefault_changes = false\n'
# Like systemctl, this removes a linked unit when disabling it, which makes a running timer fail.
SYSTEMCTL = """#!/bin/sh
echo "$*" >> "$HOME/systemctl.log"
unit="$HOME/.config/systemd/user/omasync.timer"
case "$2" in
show) cat "$HOME/timer.show" ;;
disable)
  if [ -e "$HOME/fail" ]; then cat "$HOME/fail" >&2; exit 1; fi
  if [ -L "$unit" ]; then rm "$unit"; fi
  if [ -e "$HOME/fail-late" ]; then echo "Connection lost" >&2; exit 1; fi
  if grep -q ActiveState=active "$HOME/timer.show"; then
    sed -i '1,4{s/ActiveState=.*/ActiveState=failed/;s/Result=.*/Result=resources/}' "$HOME/timer.show"
  fi ;;
stop)
  if [ -e "$HOME/fail-stop" ]; then echo "Access denied" >&2; exit 1; fi
  sed -i 's/ActiveState=active/ActiveState=inactive/' "$HOME/timer.show" ;;
reset-failed)
  sed -i '1,4{s/ActiveState=failed/ActiveState=inactive/;s/Result=.*/Result=success/}' "$HOME/timer.show" ;;
enable) [ -L "$unit" ] || { echo "Unit omasync.timer does not exist" >&2; exit 1; } ;;
esac
"""


def commands():
    """Read the command list from the completion script."""
    return re.search(r"local commands='([^']*)'", (ROOT / "shell.bash").read_text())[1].split()


class HelpTests(unittest.TestCase):
    """Help and version work without a repository, and with settings that cannot be read."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.home = self.base / "home"
        self.home.mkdir()
        self.env = test_omasync.isolated_env(self.home, runtime_dir=self.base / "runtime")
        local = self.home / ".config/omasync/local.toml"
        local.parent.mkdir(parents=True)
        local.write_text("not valid toml [")

    def run_cli(self, *args, code=0):
        p = subprocess.run(
            [CLI, *args], check=False, env=self.env, cwd=self.home, capture_output=True, text=True
        )
        self.assertEqual(p.returncode, code, p.stdout + p.stderr)
        return p.stdout if code == 0 else p.stdout + p.stderr

    def test_overview_lists_every_command_and_user_flag(self):
        text = self.run_cli("help")
        for args in ((), ("-h",), ("--help",), ("help", "-h"), ("--version", "--help")):
            self.assertEqual(self.run_cli(*args), text)
        for heading in (
            "Repository & files",
            "Checkpoints & sync",
            "History",
            "Setup & maintenance",
            "Apps & launchers",
            "Plugins & themes",
            "Settings & defaults",
            "Options",
        ):
            self.assertIn(f"\n{heading}\n", text)
        self.assertIn("Omasync", text)
        self.assertIn("show HASH [file]", text)
        self.assertNotIn("usage:", text)
        aliases = {"commit", "info", "changed", "tracked", "untracked", "ignored", "version", "help"}
        for command in set(commands()) - aliases:
            self.assertRegex(text, rf"(?m)^  (?:[a-z-]+ \| )?{command}\b")
        source = CLI.read_text()
        names = re.search(r"for flag in \(\s+\"json\",(.*?)\):", source, re.DOTALL)[1]
        for flag in ("--json", *("--" + name for name in re.findall(r'"([a-z-]+)"', names))):
            self.assertIn(flag, text)
        self.assertLessEqual(max(map(len, text.splitlines())), 92)

    def test_every_command_has_help_in_both_forms(self):
        for command in commands():
            text = panel_tests.load_cli_module().cli_help.help_text(command)
            self.assertTrue(text.startswith("Usage: omasync "), command)
            self.assertIn(command, text)
            self.assertLessEqual(max(map(len, text.splitlines())), 92, command)
            for flag in HIDDEN_FLAGS:
                self.assertNotIn(flag, text)
        for args, topic in (
            (("apps", "-h"), "apps"),
            (("apps", "remember", "Docs", "--help"), "apps"),
            (("timer", "--help"), "timer"),
            (("timer", "enable", "-h"), "timer"),
            (("help", "timer", "-h"), "timer"),
            (("--help", "help", "timer"), "timer"),
            (("commit", "-h"), "checkpoint"),
            (("info", "-h"), "settings"),
            (("changed", "-h"), "files"),
            (("discard", "--help"), "add"),
            (("stage", "file", "-h"), "add"),
            (("suggest", "--groups", "-h"), "suggest"),
            (("--dry-run", "edit", "-h"), "edit"),
        ):
            self.assertEqual(self.run_cli(*args), self.run_cli("help", topic))
        for command in ("tick", "paste", "file-page"):
            self.assertIn("do not need to run it", self.run_cli(command, "-h"))

    def test_unknown_commands_have_no_help(self):
        for args in (("help", "bogus"), ("bogus", "--help"), ("bogus", "-h"), ("help", "bogus", "-h")):
            self.assertIn("Unknown command: bogus", self.run_cli(*args, code=1))
        self.assertIn(
            "Unknown command", json.loads(self.run_cli("--json", "help", "bogus", code=1))["failure"]
        )
        env = json.loads(self.run_cli("--panel", "bogus", "--help", code=1))
        self.assertEqual((env["v"], env["ok"]), (1, False))

    def test_doctor_help_lists_every_check(self):
        text = self.run_cli("doctor", "-h")
        for check in (
            "git, omarchy, pacman, gum, and hyprctl",
            "sync databases",
            "upstream",
            "conflicts",
            "network check",
            "credentials",
            "symlink",
            "setup task files",
            "pinned commits",
            "every Git install",
            "omasync.timer",
            "0600",
            "read-only",
        ):
            self.assertIn(check, " ".join(text.split()))

    def test_json_and_panel_help_return_the_same_text(self):
        for topic in ((), ("timer",)):
            text = self.run_cli("help", *topic).rstrip("\n")
            for flag in ("-h", "--help"):
                self.assertEqual(json.loads(self.run_cli("--json", *topic, flag)), text)
                env = json.loads(self.run_cli("--panel", *topic, flag))
                self.assertEqual((env["v"], env["ok"], env["data"]), (1, True, text))
            self.assertEqual(json.loads(self.run_cli("--json", "help", *topic)), text)

    def test_abbreviated_flags_are_refused(self):
        for flag in ("--pan", "--js", "--dry"):
            failure = self.run_cli(flag, "help", code=2)
            self.assertIn("unrecognized arguments: " + flag, failure)
            self.assertNotIn("--primary", failure)

    def test_version(self):
        info = json.loads(self.run_cli("version", "--json"))
        self.assertEqual(info["version"], json.loads((ROOT / "manifest.json").read_text())["version"])
        self.assertEqual(set(info), {"version", "branch"})
        text = self.run_cli("version")
        self.assertTrue(text.startswith("omasync " + info["version"]))
        for args in (("--version",), ("-V",), ("version", "--version"), ("--dry-run", "version")):
            self.assertEqual(self.run_cli(*args), text)
        self.assertEqual(json.loads(self.run_cli("--panel", "-V"))["data"], info)
        for args in (
            ("version", "extra"),
            ("--version", "extra"),
            ("bogus", "--version"),
            ("status", "-V"),
        ):
            self.assertIn("Use omasync version", self.run_cli(*args, code=1))
        self.assertTrue(self.run_cli("version", "-h").startswith("Usage: omasync version"))

    def test_version_names_branches_other_than_main(self):
        mod = panel_tests.load_cli_module()
        for version, branch, expected in (
            ("1.2.3", "main", "omasync 1.2.3"),
            ("1.2.3", "", "omasync 1.2.3"),
            ("1.2.3", "feat/x", "omasync 1.2.3 (feat/x)"),
            ("", "", "omasync unknown"),
        ):
            self.assertEqual(mod.show({"version": version, "branch": branch}), expected)


class CommandTests(unittest.TestCase):
    cmd = test_omasync.Omasync.cmd
    cli = test_omasync.Omasync.cli
    py = test_omasync.Omasync.py
    write = test_omasync.Omasync.write
    fake_pacman = test_omasync.Omasync.fake_pacman

    def setUp(self):
        test_omasync.Omasync.setUp(self)
        self.fake_pacman(installed={"quill": "quill"})
        self.config = self.write(".config/omasync/config.toml", "version = 1\n")
        self.state = self.home / ".local/state/omasync"

    def systemctl(self, show=ACTIVE):
        """Put a systemctl on PATH that logs its calls, with the timer linked as setup does."""
        self.write("timer.show", show)
        tool = self.base / "fake-pacman/systemctl"
        tool.write_text(SYSTEMCTL)
        tool.chmod(0o755)
        unit = self.home / ".config/systemd/user/omasync.timer"
        unit.parent.mkdir(parents=True, exist_ok=True)
        # A different checkout from the one that runs the test.
        unit.symlink_to(self.base / "checkout/systemd/omasync.timer")
        return unit

    def calls(self):
        log = self.home / "systemctl.log"
        lines = log.read_text().splitlines() if log.exists() else []
        log.unlink(missing_ok=True)
        return [line for line in lines if not line.startswith("--user show")]

    def plain(self, *args):
        return self.cmd(CLI, *args)

    def test_timer_disable_keeps_the_linked_unit(self):
        unit = self.systemctl()
        target = os.readlink(unit)
        self.assertEqual(self.cli("timer", "disable"), {"state": "inactive", "active_state": "inactive"})
        self.assertEqual(self.calls(), [*DISABLE, "--user daemon-reload"])
        self.assertEqual(os.readlink(unit), target)
        self.cli("timer", "enable")
        self.assertEqual(self.calls(), ["--user enable --now omasync.timer"])

    def test_timer_disable_leaves_a_unit_file_alone(self):
        unit = self.systemctl()
        unit.unlink()
        unit.write_text("[Timer]\n")
        self.cli("timer", "disable")
        self.assertEqual(self.calls(), DISABLE)
        self.assertFalse(unit.is_symlink())
        self.assertEqual(unit.read_text(), "[Timer]\n")

    def test_timer_disable_failures(self):
        unit = self.systemctl()
        fail = self.write("fail", "Access denied\x1b\n")
        self.assertEqual(self.cli("timer", "disable", fail=True)["failure"], "Access denied?")
        fail.write_text("")
        self.assertEqual(
            self.cli("timer", "disable", fail=True)["failure"], "Failed to disable omasync.timer."
        )
        self.assertTrue(unit.is_symlink())
        self.calls()
        fail.unlink()
        self.write("fail-late", "")
        target = os.readlink(unit)
        self.assertEqual(self.cli("timer", "disable", fail=True)["failure"], "Connection lost")
        self.assertEqual(os.readlink(unit), target)
        self.assertEqual(self.calls(), [*DISABLE, "--user daemon-reload"])
        self.write("fail-stop", "")
        self.assertEqual(self.cli("timer", "disable", fail=True)["failure"], "Access denied")
        self.assertEqual(self.calls(), DISABLE[:1])

    def test_timer_disable_clears_an_earlier_failure(self):
        failed = ACTIVE.replace(
            "ActiveState=active\nResult=success", "ActiveState=failed\nResult=resources"
        )
        unit = self.systemctl(failed)
        self.assertEqual(self.cli("timer")["state"], "error")
        self.assertEqual(self.cli("timer", "disable"), {"state": "inactive", "active_state": "inactive"})
        self.assertEqual(
            self.calls(), [*DISABLE, "--user daemon-reload", "--user reset-failed omasync.timer"]
        )
        self.assertTrue(unit.is_symlink())

    def test_timer_disable_when_it_is_not_installed(self):
        self.systemctl("Id=omasync.timer\nLoadState=not-found\nActiveState=inactive\n")
        self.assertEqual(self.cli("timer", "disable")["active_state"], "not-found")
        self.assertEqual(self.calls(), [])
        self.assertIn("not installed", self.plain("timer"))

    def test_timer_control_needs_systemctl_and_a_boundary(self):
        mod = panel_tests.load_cli_module()
        for action in (mod.enable_timer, mod.disable_timer):
            with (
                patch.object(mod.shutil, "which", return_value=None),
                self.assertRaisesRegex(ValueError, "systemd user session is unavailable"),
            ):
                action()
        depths = []

        def fake_run(*args, **_kwargs):
            if args[2] != "show":
                depths.append(sys.modules["common"].non_cancellable_depth())
            return SimpleNamespace(returncode=0, stdout=ACTIVE.encode(), stderr=b"")

        with (
            patch.object(mod, "HOME", self.home),
            patch.object(mod, "run", fake_run),
            patch.object(mod.shutil, "which", return_value="/usr/bin/systemctl"),
        ):
            mod.disable_timer()
        self.assertEqual(depths, [1, 1])

    def test_timer_arguments_and_previews(self):
        self.systemctl()
        for args in (("bogus",), ("status", "extra"), ("enable", "now"), ("disable", "x")):
            for dry in ((), ("--dry-run",)):
                self.assertEqual(self.cli(*dry, "timer", *args, fail=True)["failure"], TIMER_USAGE)
        status = self.cli("timer")
        self.assertEqual(status["state"], "active")
        for args in (("timer",), ("timer", "status")):
            self.assertEqual(self.cli("--dry-run", *args), status)
        for action in ("enable", "disable"):
            preview = self.cli("--dry-run", "timer", action)
            self.assertEqual(preview["action"], "timer-" + action)
            self.assertEqual(preview["timer"], status)
            self.assertIn(UNCHANGED, preview["note"])
            text = self.plain("--dry-run", "timer", action)
            self.assertTrue(text.startswith(f"Preview timer {action}\nBackground timer: running."), text)
            self.assertNotIn("{", text)
        self.assertEqual(self.calls(), [])

    def test_timer_text(self):
        show = panel_tests.load_cli_module().show
        for timer, expected in (
            ({"state": "active", "next_in_seconds": 65}, "running. Next check in 1m 5s."),
            ({"state": "active", "next_in_seconds": 9}, "running. Next check in 9s."),
            ({"state": "active", "next_in_seconds": None}, "running."),
            ({"state": "inactive", "active_state": "inactive"}, "omasync timer enable"),
            ({"state": "inactive", "active_state": "not-found"}, "omasync setup"),
            ({"state": "error", "reason": "timer_failed", "result": "timeout"}, "failed (timeout)"),
            (
                {"state": "error", "reason": "service_failed", "result": "exit 1"},
                "check failed (exit 1)",
            ),
            ({"state": "unavailable"}, "unavailable"),
        ):
            self.assertIn(expected, show(timer))

    def test_timer_disable_mentions_checks_that_still_need_it(self):
        self.systemctl()
        self.assertIn("still turned on", self.plain("timer", "disable"))
        self.config.write_text(OFF)
        self.assertNotIn("still turned on", self.plain("timer", "disable"))
        self.config.write_text("[sync]\ncheck_interval = nonsense\n")
        self.assertIn("not running", self.plain("timer", "disable"))

    def test_wants_timer(self):
        wants = panel_tests.load_cli_module().wants_timer
        off = {"sync": {"check_interval": "off"}}
        quiet = {"default_changes": False}
        self.assertIs(wants({}), True)
        # The timer sends reminders about default apps unless they are turned off.
        self.assertIs(wants(off), True)
        self.assertIs(wants({**off, "notifications": quiet}), False)
        self.assertIs(wants({**off, "notifications": {**quiet, "uncommitted_after": "1d"}}), True)
        self.assertIs(wants({**off, "notifications": {**quiet, "unpushed_after": "off"}}), False)

    def test_doctor_reports_timer_problems_only_when_it_is_needed(self):
        self.write(".config/omasync/local.toml", "version = 1\n")
        unit = self.systemctl()

        def timer_findings():
            found = [
                x for x in self.cli("doctor")["findings"] if "omasync.timer" in x or "background" in x
            ]
            self.assertLessEqual(len(found), 1)
            return found[0] if found else ""

        self.assertEqual(timer_findings(), "")
        for show, expected in (
            (ACTIVE.replace("ActiveState=active", "ActiveState=inactive"), "omasync timer enable"),
            ("Id=omasync.timer\nLoadState=not-found\nActiveState=inactive\n", "omasync setup"),
            (ACTIVE.replace("ActiveState=active", "ActiveState=failed"), "omasync.timer failed"),
            (
                ACTIVE.replace("inactive\nResult=success", "failed\nResult=exit-code\nExecMainStatus=3"),
                "background check failed (exit 3)",
            ),
        ):
            self.write("timer.show", show)
            self.assertIn(expected, timer_findings())
        self.config.write_text(OFF)
        self.assertEqual(timer_findings(), "")
        self.config.write_text("version = 1\n")
        self.write("timer.show", "")  # No usable answer from systemd.
        self.assertEqual(timer_findings(), "")
        self.write("timer.show", "Id=omasync.timer\nLoadState=not-found\n")
        (self.home / ".config/omasync/local.toml").unlink()  # Setup has not run here.
        self.assertEqual(timer_findings(), "")
        self.assertEqual(self.calls(), [])
        self.assertTrue(unit.is_symlink())

    def test_edit_dry_run_never_opens_the_editor(self):
        omarchy = self.base / "fake-pacman/omarchy"
        omarchy.write_text('#!/bin/sh\ntouch "$HOME/opened"\n')
        target = self.home / ".config/foo"
        preview = self.cli("--dry-run", "edit", ".config/foo")
        self.assertEqual(preview, {"action": "edit", "file": str(target), "note": UNCHANGED})
        self.assertEqual(
            self.plain("--dry-run", "edit", ".config/foo"), f"Preview edit: {target}\n{UNCHANGED}\n"
        )
        self.cli("--dry-run", "edit", ".config/missing", fail=True)
        self.assertEqual(self.cli("edit", fail=True)["failure"], "Use omasync edit FILE")
        # main() itself, because the editor would start in the background.
        mod = panel_tests.load_cli_module()
        with (
            patch.object(mod, "HOME", self.home),
            patch.object(mod, "Repo"),
            patch.object(mod.cfg, "profiles", return_value=["shared"]),
            patch.object(mod, "relative", side_effect=str),
            patch.object(mod.subprocess, "Popen") as popen,
        ):
            o = SimpleNamespace(command="edit", args=[".config/foo"], dry_run=True, yes=False)
            self.assertEqual(mod.main(o), preview)
            popen.assert_not_called()

    def test_reading_settings_takes_no_lock(self):
        mod = panel_tests.load_cli_module()
        for args in (
            ["settings"],
            ["info"],
            ["profile"],
            ["profile", "list"],
            ["audit"],
            ["timer", "disable", "--dry-run"],
        ):
            with (
                patch.object(mod, "main", return_value={}),
                patch.object(mod, "lock", side_effect=AssertionError("locked")),
                patch.object(sys, "argv", ["omasync", "--json", *args]),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(mod.cli(), 0)
        self.assertEqual(self.cli("settings"), self.cli("info"))

    def test_dry_run_refuses_commands_that_do_not_exist(self):
        for args in (
            ("bogus",),
            ("settings", "bogus"),
            ("settings", "checks"),
            ("settings", "checks", "bogus"),
            ("settings", "checks", "1m"),
            ("profile", "bogus"),
            ("apps", "bogus"),
            ("apps", "create", "bogus", "Docs", "https://docs.example/"),
            ("list", "bogus"),
            ("audit", "bogus"),
            ("defaults", "bogus"),
            ("plugins", "bogus"),
            ("add",),
            ("add", "../foo"),
            ("apps", "create", "web", "Docs", "http://docs.example/"),
            ("apps", "create", "web", "Docs", "https://docs.example/", "", "bogus"),
            ("apps", "create", "tui", "Docs", "docs", "", "", "round"),
            ("suggest",),
            ("suggest", "--groups", ".config/foo"),
        ):
            self.assertTrue(self.cli("--dry-run", *args, fail=True)["failure"], args)
            self.assertTrue(self.cli(*args, fail=True)["failure"], args)

    def check_reads(self, *commands):
        for args in commands:
            self.assertEqual(self.cli("--dry-run", *args), self.cli(*args), args)
            self.assertNotIn("Preview", self.plain("--dry-run", *args))

    def test_dry_run_reads_settings_normally(self):
        self.check_reads(
            ("settings",),
            ("defaults",),
            ("profile",),
            ("profile", "list"),
            ("list", "apps"),
        )

    def test_dry_run_reads_apps_and_checks_normally(self):
        self.check_reads(
            ("list", "extras"),
            ("apps",),
            ("audit",),
            ("validate",),
            ("doctor",),
            ("timer",),
            ("version",),
        )

    def test_dry_run_changes_nothing(self):
        for args in (
            ("fetch",),
            ("audit", "save"),
            ("settings", "checks", "1h"),
            ("settings", "model", "opencode/sample"),
            ("suggest", ".config/foo"),
            ("apps", "create"),
            ("apps", "create", "web", "Docs", "https://docs.example/"),
            ("tick",),
        ):
            preview = self.cli("--dry-run", *args)
            self.assertEqual((preview["preview"], preview["note"]), (list(args), UNCHANGED))
        grouped = self.cli("--dry-run", "suggest", "--groups", ".config/foo", ".config/bar")
        self.assertEqual(grouped["preview"], ["suggest", "--groups", ".config/foo", ".config/bar"])
        self.write(".config/foo", "two\n")
        for action in ("add", "stage", "unstage"):
            preview = self.cli("--dry-run", action, ".config/foo")
            self.assertEqual((preview["action"], preview["files"]), (action, [".config/foo"]))
            self.assertIn(f"Preview {action}", self.plain("--dry-run", action, ".config/foo"))
        self.assertEqual(self.cli("status")["files"][0]["code"], " M")
        self.cli("add", ".config/foo", "--expect-review", "wrong", fail=True)
        token = self.cli("--dry-run", "add", ".config/foo")["review_token"]
        self.cli("add", ".config/foo", "--expect-review", token)
        self.assertEqual(self.config.read_text(), "version = 1\n")
        self.assertFalse((self.home / ".config/omasync/omarchy-baseline.json").exists())
        self.assertFalse((self.home / ".local/share/applications").exists())

    def test_wrong_arguments_explain_the_usage(self):
        settings = "Use settings checks off|30m|1h|4h or settings model ID"
        profile = "Use profile list or profile use NAME"
        for args, expected in (
            (("profile", "use"), profile),
            (("profile", "use", "shared", "extra"), profile),
            (("profile", "list", "extra"), profile),
            (("apps", "install"), "Use omasync apps install NAME"),
            (("apps", "remove"), "Use omasync apps remove NAME"),
            (("apps", "install", "quill", "extra"), "Use omasync apps install NAME"),
            (("settings", "model"), settings),
            (("settings", "checks"), settings),
            (("settings", "bogus"), settings),
            (("validate", "extra"), "Use omasync validate"),
            (("doctor", "extra"), "Use omasync doctor [--permissions]"),
            (("audit", "save", "extra"), "Use audit or audit save"),
            (("audit", "extra"), "Use audit or audit save"),
            (("status", "extra"), "Use omasync status"),
            (("setup", "extra"), "Use omasync setup"),
            (("push", "extra"), "Use omasync push"),
            (("apply", "shared", "extra"), "Use omasync apply [PROFILE]"),
            (("plan", "shared", "extra"), "Use omasync plan [PROFILE]"),
            (("compare",), "Use omasync compare HASH [FILE]"),
            (("restore",), "Use omasync restore HASH [FILE ...]"),
            (("history", "a", "b"), "Use omasync history [FILE]"),
            (("version", "extra"), "Use omasync version"),
        ):
            for dry in ((), ("--dry-run",)):
                self.assertEqual(self.cli(*dry, *args, fail=True)["failure"], expected, args)

    def test_every_file_view_filters_by_folder_and_search(self):
        for name in (
            ".config/app/Theme.toml",
            ".config/app/keys",
            ".config/apple",
            ".gone/theme",
            ".old",
        ):
            self.write(name, name + "\n" * 20)
        names = (".config/app/Theme.toml", ".config/app/keys", ".config/apple", ".gone/theme", ".old")
        self.cli("add", *names)
        self.cli("checkpoint", "Sample")
        for name in names:
            self.write(name, "changed\n")
        (self.home / ".gone/theme").unlink()
        (self.home / ".gone").rmdir()

        def listed(*args):
            return [row["name"] for row in self.cli(*args)]

        app = [".config/app/keys", ".config/app/Theme.toml"]
        for view in ("changed", "tracked"):
            for command in ((view,), ("files", view)):
                self.assertCountEqual(listed(*command, ".config/app"), app)
                self.assertCountEqual(listed(*command, str(self.home / ".config/app/")), app)
                self.assertEqual(listed(*command, ".gone"), [".gone/theme"])  # Deleted here.
                self.assertCountEqual(
                    listed(*command, "--search", "THEME"), [".config/app/Theme.toml", ".gone/theme"]
                )
                self.assertEqual(
                    listed(*command, ".config", "--search", "theme"), [".config/app/Theme.toml"]
                )
                self.assertEqual(listed(*command, "--search", "nothing"), [])
        self.assertGreater(len(listed("files")), len(app))

        self.write(".config/app/new-theme", "new\n")
        self.write(".config/other/new-theme", "new\n")
        self.write(".config/app/cache-theme", "cache\n")
        self.cli("ignore", ".config/app/cache-theme")
        self.assertEqual(
            listed("untracked", ".config/app", "--search", "Theme"), [".config/app/new-theme"]
        )
        self.assertEqual(
            listed("ignored", ".config/app", "--search", "CACHE"), [".config/app/cache-theme"]
        )
        self.assertEqual(listed("ignored", ".config/app", "--search", "new"), [])

        for view in ("changed", "tracked", "untracked", "ignored"):
            for folder in (".config/missing", ".config/apple"):
                self.assertEqual(
                    self.cli("files", view, folder, fail=True)["failure"], "Not a folder: " + folder
                )
            self.cli("files", view, "../outside", fail=True)
        for args in (("status",), ("history",), ("apps",), ("checkpoint",)):
            self.assertIn(
                "--search does not work with", self.cli(*args, "--search", "x", fail=True)["failure"]
            )

    def test_file_views_refuse_links_and_protected_folders(self):
        self.write(".config/real/sample", "one\n")
        self.cli("add", ".config/real/sample")
        (self.home / ".config/link").symlink_to("real")
        (self.home / ".ssh").mkdir()
        for view in ("changed", "tracked", "untracked", "ignored"):
            for folder, expected in (
                (".config/link", "Not a folder: .config/link"),
                (".config/link/nested", "Symlinked parent: .config/link/nested"),
                (".ssh", "Choose a configuration folder"),
            ):
                self.assertEqual(self.cli("files", view, folder, fail=True)["failure"], expected)

    def test_changed_files_match_the_path_before_a_rename(self):
        self.write(".config/before/sample", "line\n" * 40)
        self.cli("add", ".config/before/sample")
        self.cli("checkpoint", "Sample")
        (self.home / ".config/after").mkdir()
        self.cmd(
            "git", "--git-dir", self.repo, "--work-tree", self.home, "mv",
            self.home / ".config/before/sample", self.home / ".config/after/sample",
        )  # fmt: skip
        for args in (
            (".config/before",),
            (".config/after",),
            ("--search", "before"),
            (".config/before", "--search", "after"),
            (".config/after", "--search", "before"),
        ):
            rows = self.cli("changed", *args)
            self.assertEqual(
                [(r["name"], r["original"]) for r in rows],
                [(".config/after/sample", ".config/before/sample")],
            )

    def test_options_that_guard_a_change_are_never_ignored(self):
        self.write(".config/foo", "two\n")
        config = self.config.read_text()
        for args in (
            ("--staged", "checkpoint-files", "--", "Test", ".config/foo"),
            ("--staged", "sync"),
            ("--permissions", "status"),
            ("--icon", "theme", "apps", "install", "quill"),
            ("--icon-name", "docs", "plan"),
            ("--expect-review", "wrong", "settings", "checks", "off"),
            ("--expect-review", "wrong", "apply"),
            ("--expect-review", "wrong", "defaults"),
            ("--expect-review", "wrong", "apps", "install", "quill"),
            ("--expect-review", "", "timer", "enable"),
        ):
            self.assertTrue(self.cli(*args, fail=True)["failure"], args)
        self.assertEqual(self.config.read_text(), config)
        self.assertEqual(len(self.cli("history")), 1)


class CompletionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.env = test_omasync.isolated_env(self.home)
        profiles = self.home / ".config/omasync/profiles"
        profiles.mkdir(parents=True)
        for name in ("desk", "travel", "$(touch ran)", "`touch ran`"):
            (profiles / f"{name}.toml").write_text("")

    def complete(self, *words):
        """Complete the last of WORDS, split the way Bash splits them."""
        script = (
            f'source {ROOT / "shell.bash"}; COMP_WORDS=(omasync "$@"); COMP_CWORD=$#; '
            "_omasync_complete; printf '%s\\n' \"${COMPREPLY[@]}\""
        )
        p = subprocess.run(
            ["bash", "-c", script, "bash", *words],
            check=True,
            env=self.env,
            cwd=self.home,
            capture_output=True,
            text=True,
        )
        self.assertEqual(p.stderr, "")
        return p.stdout.split()

    def test_choices_for_each_position(self):
        remember = ["install", "remove", "ignore", "packages", "aur", "forget"]
        scopes = ["shared", "local", "desk", "travel"]
        extras = ["list", "all", "unmanaged", "adopt", "keep", "skip", "forget", "install", "remove"]
        for words, expected in (
            (("",), commands()),
            (("help", ""), commands()),
            (("vers",), ["version"]),
            (("--json", "timer", ""), ["status", "enable", "disable"]),
            (("timer", "--dry-run", "d"), ["disable"]),
            (("timer", "status", ""), []),
            (("--expect-review", "timer", "aud"), ["audit"]),
            (("files", ""), ["changed", "tracked", "ignored", "untracked"]),
            (("files", "tracked", ""), []),
            (("profile", ""), ["list", "use"]),
            (("profile", "use", ""), ["shared", "desk", "travel"]),
            (("profile", "list", ""), []),
            (("plan", "d"), ["desk"]),
            (("settings", ""), ["checks", "model"]),
            (("settings", "checks", ""), ["off", "30m", "1h", "4h"]),
            (("settings", "model", ""), []),
            (("audit", ""), ["save"]),
            (("apps", "remember", "quill", ""), remember),
            (("apps", "remember", "quill", "install", ""), scopes),
            (("apps", "remember", "launcher", ":", "Docs", "f"), ["forget"]),
            (
                ("apps", "remember", "launcher", ":", "Docs", ""),
                ["install", "remove", "ignore", "forget"],
            ),
            (("apps", "remember", "theme", ":", "harbor", ""), ["install", "skip", "forget"]),
            (("apps", "remember", "launcher", ":", "D"), []),
            (("apps", "remember", "plugin", ":", "https", ":", "//x/y", "skip", "l"), ["local"]),
            (("apps", "install", ""), []),
            (("list", ""), ["apps", "extras"]),
            (("list", "apps", ""), ["defaults", "catalog", "user", "all"]),
            (("list", "extras", ""), ["launchers", "plugins", "themes", "all"]),
            (("list", "extras", "plugins", ""), []),
            (("apps", "list", ""), []),
            (("plugins", ""), extras),
            (("themes", ""), extras),
            (("plugins", "list", ""), []),
            (("plugins", "adopt", ""), scopes),
            (("themes", "keep", "harbor", ""), scopes),
            (("plugins", "install", "x", ""), []),
            (("apps", "remember", "x", "install", "--icon", ""), ["existing", "theme", "default"]),
            (("apps", "remember", "x", "install", "--icon", "=", "t"), ["theme"]),
            (("apps", "remember", "x", "install", "--icon", "="), ["existing", "theme", "default"]),
            (("--icon-name", "t"), []),
            (("files", "--search", "c"), []),
            (("files", "--search", "a", ":", "b", "c"), ["changed"]),
            (("files", "--search", "=", "a", ":", "b", "c"), ["changed"]),
            (("--search", "a", "=", "b", "trac"), ["tracked"]),
            (("files", "--search", ":", "a", "c"), ["changed"]),
            (("files", "--search", "=", ":", "a", "c"), ["changed"]),
            (("files", "--search", "a", ":", "c"), []),
            (("files", "--search", "a", ":"), []),
            (("defaults", "bogus", "browser", ""), []),
            (("files", "--search", "theme", "c"), ["changed"]),
        ):
            self.assertEqual(self.complete(*words), expected, words)
        self.assertFalse((self.home / "ran").exists())

    def test_file_commands_fall_back_to_file_names(self):
        for command in ("add", "diff", "edit", "discard", "history", "checkpoint-files", "ignore"):
            self.assertEqual(self.complete(command, ""), [], command)
            self.assertEqual(self.complete(command, "s"), [], command)
        self.assertEqual(self.complete("suggest", "--", ""), [])
        self.assertEqual(self.complete("add", "--", "-"), [])
        self.assertIn("-o default omasync", (ROOT / "shell.bash").read_text())

    def test_flags_match_the_help_for_each_command(self):
        for flag in (
            "--help",
            "--version",
            "--json",
            "--dry-run",
            "--yes",
            "--search",
            "--staged",
            "--permissions",
            "--groups",
            "--trust-plugins",
            "--expect-review",
            "--allow-secrets",
            "--allow-binary",
            "--allow-public",
            "--allow-unknown-visibility",
            "--icon",
            "--icon-name",
        ):
            self.assertIn(flag, self.complete("--"))
        sys.path.insert(0, str(ROOT / "lib"))
        self.addCleanup(sys.path.remove, str(ROOT / "lib"))
        import cli_help

        for command in commands():
            offered = set(self.complete(command, "--"))
            self.assertFalse(offered & set(HIDDEN_FLAGS))
            if command == "apps":
                offered |= set(self.complete("apps", "remember", "--"))
            text = cli_help.help_text(command).partition("\nOptions\n")[2]
            documented = set(re.findall(r"(?m)^  (--[a-z-]+)", text))
            if cli_help.ALIASES.get(command, command) == "add" and command != "discard":
                documented -= {"--yes"}
            if command == "info":
                documented -= {"--dry-run"}
            self.assertEqual(offered - {"--help", "--json"}, documented, command)
        self.assertEqual(self.complete("suggest", "--g"), ["--groups"])
        self.assertEqual(self.complete("doctor", "--p"), ["--permissions"])


if __name__ == "__main__":
    unittest.main()

"""Periodic checks, sticky reminders, and the systemd timer status."""

import json
import os
import subprocess
import textwrap
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from support.cli_module import load_cli_module
from support.paths import CLI
from support.sandbox import DotfilesCase


class NotificationTests(DotfilesCase):
    def notification_fixture(self):
        self.write(".config/omasync/local.toml", '[machine]\nprofile="shared"')
        for program in ("omarchy", "omarchy-shell"):
            stub = self.write(
                "bin/" + program,
                """#!/usr/bin/env python3
import json, pathlib, sys
if sys.argv[1:2] == ["default"]:
    saved = pathlib.Path.home() / "defaults.json"
    print(json.loads(saved.read_text()).get(sys.argv[2], "") if saved.exists() else "")
    sys.exit()
with (pathlib.Path.home() / "messages").open("a") as f:
    print(json.dumps(sys.argv[1:]), file=f)
""",
            )
            stub.chmod(0o755)
        self.env["PATH"] = str(stub.parent) + os.pathsep + self.env["PATH"]
        remote = self.base / "origin"
        self.cmd("git", "init", "--bare", "-b", "main", remote)
        self.cmd("git", "--git-dir", self.repo, "remote", "add", "origin", remote)
        self.cli("push", "--yes")
        self.other = self.base / "other"
        self.cmd("git", "clone", remote, self.other)
        self.messages = self.write("messages", "")

    def incoming_commit(self, content, path=".config/foo"):
        (self.other / path).parent.mkdir(exist_ok=True, parents=True)
        (self.other / path).write_text(content)
        self.cmd("git", "-C", self.other, "add", "--", path)
        self.cmd("git", "-C", self.other, "commit", "-m", "<img src='untrusted'>")
        self.cmd("git", "-C", self.other, "push")

    def alerts(self):
        return [json.loads(line) for line in self.messages.read_text().splitlines()]

    def test_pulled_interval_controls_next_tick(self):
        self.notification_fixture()
        self.incoming_commit('[sync]\ncheck_interval="off"\n', ".config/omasync/config.toml")
        self.cli("pull", "--yes")
        self.assertEqual(self.cli("info")["checks"], "off")
        self.incoming_commit("another change")
        self.cmd(CLI, "tick")
        self.assertEqual(self.cli("status")["behind"], 0)
        self.assertEqual(self.alerts(), [])
        self.cli("settings", "checks", "30m")
        self.cmd(CLI, "tick")
        self.assertEqual(self.cli("status")["behind"], 1)
        self.assertEqual(self.alerts()[-1][3], "Omasync update needs review")
        self.assertEqual(
            self.cli("status")["files"], [{"name": ".config/omasync/config.toml", "code": " M"}]
        )

    def test_local_only_and_unreachable_origin(self):
        self.write(".config/omasync/local.toml", '[machine]\nprofile="shared"')
        self.cmd(CLI, "tick")
        self.assertFalse((self.home / ".local/state/omasync/network.json").exists())
        self.notification_fixture()
        self.incoming_commit("remote")
        self.cli("fetch")
        self.cmd("git", "--git-dir", self.repo, "remote", "set-url", "origin", self.base / "missing")
        self.cmd(CLI, "tick")
        self.assertTrue(self.cli("status")["error"])
        self.assertEqual(self.alerts(), [])

    def test_sticky_remote_changes_and_pull_cleanup(self):
        self.notification_fixture()
        self.incoming_commit("remote")
        self.cmd(CLI, "tick")
        self.cmd(CLI, "tick")
        self.assertEqual(
            self.alerts(),
            [
                [
                    "notification",
                    "send",
                    "--sticky",
                    "Omasync update available",
                    "1 incoming commit. Ready to pull.",
                    "--exec",
                    "omarchy-shell",
                    "braydonw.omasync",
                    "open",
                ]
            ],
        )
        f = self.write(".config/foo", "edit")
        self.cmd(CLI, "tick")
        self.assertEqual(self.alerts()[-2], ["notifications", "dismiss", "Omasync update available"])
        self.assertIn("Review uncommitted changes", self.alerts()[-1][4])
        self.cli("pull", "--yes", fail=True)
        self.assertEqual(f.read_text(), "edit")
        self.assertEqual(len(self.alerts()), 3)
        f.write_text("one\n")
        self.incoming_commit("next")
        self.cmd(CLI, "tick")
        self.assertEqual(self.cli("status")["behind"], 1)
        self.cli("fetch")
        self.cmd(CLI, "tick")
        self.assertEqual(self.alerts()[-1][4], "2 incoming commits. Ready to pull.")
        self.cli("pull", "--yes")
        self.assertEqual(f.read_text(), "next")
        self.assertEqual(self.alerts()[-1], ["notifications", "dismiss", "Omasync update available"])
        self.assertNotIn(
            "remote", json.loads((self.home / ".local/state/omasync/tick.json").read_text())
        )

    def test_divergence_and_unresolved_conflicts(self):
        self.notification_fixture()
        self.incoming_commit("remote")
        f = self.write(".config/foo", "local")
        self.cli("checkpoint", "local")
        self.cmd(CLI, "tick")
        self.assertEqual(self.alerts()[-1][4], "1 incoming commit. 1 local commit. Integrate manually.")
        self.assertEqual(f.read_text(), "local")
        self.assertFalse(self.cli("status")["conflict"])
        self.cmd(
            "git",
            "--git-dir",
            self.repo,
            "--work-tree",
            self.home,
            "merge",
            "--no-commit",
            "origin/main",
            fail=True,
        )
        self.assertTrue(self.cli("status")["conflict"])
        self.cmd(CLI, "tick")
        self.assertEqual(self.alerts()[-1][3], "Omasync has unresolved conflicts")

    def test_blocked_pull_and_notification_controls(self):
        self.notification_fixture()
        self.incoming_commit("remote", "existing")
        local = self.write("existing", "local")
        self.cli("settings", "checks", "off")
        self.cmd(CLI, "tick")
        self.assertEqual(self.cli("status")["behind"], 0)
        self.cli("fetch")
        self.cmd(CLI, "tick")
        self.assertEqual(self.alerts(), [])
        config = self.write(".config/omasync/config.toml", "[notifications]\nremote_changes=false")
        self.cmd(CLI, "tick")
        self.assertEqual(self.alerts(), [])
        config.write_text("[notifications]\nremote_changes=true")
        self.cmd(CLI, "tick")
        self.assertEqual(self.alerts()[-1][3], "Omasync pull blocked")
        self.assertEqual(local.read_text(), "local")
        self.cli("settings", "checks", "off")
        self.assertEqual(self.alerts()[-1], ["notifications", "dismiss", "Omasync pull blocked"])

    def test_reminder_timing_and_delivery_retry(self):
        self.notification_fixture()
        self.write(
            ".config/omasync/config.toml",
            '[notifications]\nuncommitted_after="1h"\nunpushed_after="30m"',
        )
        self.write(".config/foo", "checkpoint")
        self.cli("checkpoint", "local")
        self.write(".config/foo", "edit")
        self.py("""
import notifications as n
from repository import Repo
from unittest.mock import patch
repo = Repo()
with patch.object(n.time, "time", side_effect=[10000,11799,11800,13600,13601]), \
     patch.object(repo, "fetch") as fetch:
    for i in range(5):
        n.tick(repo)
        assert fetch.call_count == [1,1,2,3,3][i]
""")
        self.assertEqual(
            [a[3] for a in self.alerts()],
            ["Omasync has unpushed commits", "Omasync has uncommitted changes"],
        )
        for alert in self.alerts():
            self.assertEqual(alert[:3], ["notification", "send", "--sticky"])
            self.assertEqual(alert[-4:], ["--exec", "omarchy-shell", "braydonw.omasync", "open"])
        self.incoming_commit("new")
        self.cli("fetch")
        self.py("""
import notifications as n
from repository import Repo
from unittest.mock import patch
with patch.object(n, "run", side_effect=ValueError("offline")):
    n.tick(Repo())
""")
        self.cmd(CLI, "tick")
        self.assertEqual(self.alerts()[-1][3], "Omasync branches diverged")

    def test_sticky_local_reminders_clear_independently_and_restart(self):
        self.notification_fixture()
        shared = self.write(
            ".config/omasync/config.toml",
            '[sync]\ncheck_interval="off"\n[notifications]\nuncommitted_after="1h"\nunpushed_after="1h"\n',
        )
        self.write(".config/foo", "one outgoing checkpoint")
        self.cli("checkpoint", "local")
        self.write(".config/foo", "pending edit")

        def tick_at(*times):
            self.py(f"""
import notifications as n
from repository import Repo
from unittest.mock import patch
for now in {times!r}:
    with patch.object(n.time, "time", return_value=now):
        n.tick(Repo())
""")

        tick_at(10000, 13599)
        self.assertEqual(self.alerts(), [])
        tick_at(13600, 14000)
        self.assertEqual(len(self.alerts()), 2)
        changes, commits = [a[3] for a in self.alerts()]
        self.assertNotEqual(changes, commits)
        self.cli("checkpoint", "another checkpoint")
        self.assertEqual(self.alerts()[-1], ["notifications", "dismiss", changes])
        tick_at(14100)
        self.assertEqual(len(self.alerts()), 3)
        self.cli("push", "--yes")
        self.assertEqual(self.alerts()[-1], ["notifications", "dismiss", commits])
        self.write(".config/foo", "new edits")
        tick_at(15000, 18599)
        self.assertEqual(len(self.alerts()), 4)
        tick_at(18600)
        self.assertEqual(self.alerts()[-1], self.alerts()[0])
        shared.write_text('[sync]\ncheck_interval="off"\n[notifications]\nuncommitted_after="off"\n')
        tick_at(18700, 18800)
        self.assertEqual(self.alerts()[-1], ["notifications", "dismiss", changes])
        self.assertEqual(len(self.alerts()), 6)

    def test_tick_does_nothing_before_setup(self):
        ticks = self.home / ".local/state/omasync/tick.json"
        for program in ("omarchy", "omarchy-shell"):
            self.stub_bin(program, f'echo called >> "{self.base}/called"\n')
        # A repository without local.toml has not been set up on this machine.
        self.assertEqual(self.cmd(CLI, "tick"), "")
        self.assertFalse(ticks.exists())
        self.write(".config/omasync/local.toml", '[machine]\nprofile = "shared"\n')
        self.repo.rename(self.home / "elsewhere")
        self.assertEqual(self.cmd(CLI, "tick"), "")
        self.assertFalse(ticks.exists())
        self.assertFalse((self.base / "called").exists())

    def test_failed_dismissal_is_retried_before_the_next_reminder(self):
        self.notification_fixture()
        self.incoming_commit("remote")
        self.cmd(CLI, "tick")
        self.assertEqual(len(self.alerts()), 1)
        shell = self.home / "bin/omarchy-shell"
        working = shell.read_text()
        shell.write_text("#!/bin/sh\nexit 1\n")
        self.write(".config/foo", "edit")
        self.cmd(CLI, "tick")
        # The old card is still on screen, so a second one must not join it.
        self.assertEqual(len(self.alerts()), 1)
        ticks = self.home / ".local/state/omasync/tick.json"
        self.assertEqual(json.loads(ticks.read_text())["remote"]["kind"], "ready")
        shell.write_text(working)
        self.cmd(CLI, "tick")
        self.assertEqual(self.alerts()[1], ["notifications", "dismiss", "Omasync update available"])
        self.assertIn("Review uncommitted changes", self.alerts()[2][4])
        self.assertEqual(json.loads(ticks.read_text())["remote"]["kind"], "dirty")

    def test_failed_dismissal_never_fails_the_operation(self):
        self.notification_fixture()
        self.incoming_commit("remote")
        self.cmd(CLI, "tick")
        (self.home / "bin/omarchy-shell").write_text("#!/bin/sh\nexit 1\n")
        self.assertEqual(self.cli("pull", "--yes")["behind"], 0)
        ticks = self.home / ".local/state/omasync/tick.json"
        self.assertIn("remote", json.loads(ticks.read_text()))
        ticks.write_text("{broken")
        self.write(".config/foo", "edit")
        self.assertTrue(self.cli("checkpoint", "Still works")["id"])

    def test_nonstandard_upstream_is_reported_as_blocked(self):
        self.notification_fixture()
        self.cmd("git", "-C", self.other, "push", "origin", "HEAD:refs/heads/side")
        self.git("fetch", "origin", "+refs/heads/*:refs/remotes/origin/*")
        self.git("branch", "--set-upstream-to=origin/side", "main")
        (self.other / ".config/foo").write_text("side change")
        self.cmd("git", "-C", self.other, "commit", "-am", "Side")
        self.cmd("git", "-C", self.other, "push", "origin", "HEAD:refs/heads/side")
        self.cmd(CLI, "tick")
        status = self.cli("status")
        self.assertEqual((status["upstream"], status["behind"]), ("origin/side", 1))
        self.assertEqual(self.alerts()[-1][3], "Omasync pull blocked")
        self.assertEqual((self.home / ".config/foo").read_text(), "one\n")


class TimerTests(DotfilesCase):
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
        self.write(".config/omasync/config.toml", 'version = 1\n[sync]\ncheck_interval = "off"\n')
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

                # Reminders about changed default apps need the timer too.
                (Path(cli_mod.cfg.SHARED)).write_text(
                    'version = 1\\n[sync]\\ncheck_interval = "off"\\n[notifications]\\ndefault_changes = true\\n'
                )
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


class TimerStatusTests(unittest.TestCase):
    """Read `systemctl show` output without a systemd session."""

    def setUp(self):
        self.mod = load_cli_module()

    def status(self, timer, service=None, now=0.0, code=0):
        blocks = [{"Id": "omasync.timer", **timer}]
        if service is not None:
            blocks.append({"Id": "omasync.service", **service})
        text = "\n\n".join("\n".join(f"{k}={v}" for k, v in block.items()) for block in blocks)
        result = SimpleNamespace(returncode=code, stdout=text.encode(), stderr=b"")
        with (
            patch.object(self.mod.shutil, "which", return_value="/stub/systemctl"),
            patch.object(self.mod, "run", return_value=result) as run,
        ):
            value = self.mod.timer_status(monotonic_now=now)
        self.assertEqual(run.call_args.args[:3], ("systemctl", "--user", "show"))
        self.assertEqual(run.call_args.kwargs["timeout"], 1)
        return value

    def test_timespans(self):
        cases = {
            "5s": 5,
            "1min 30s": 90,
            "1h 1min 1s": 3661,
            "2w 1d": 1_296_000,
            "1y": 31_557_600,
            "1month": 2_629_800,
            "500ms": 0.5,
            "250us": 0.00025,
            "1.5h": 5400,
            " 10s ": 10,
            "90000000": 90,
            120000000: 120,
        }
        for text, seconds in cases.items():
            with self.subTest(text=text):
                self.assertAlmostEqual(self.mod.parse_systemd_timespan(text), seconds)
        for text in (None, "", "  ", "0", "infinity", "n/a", "soon", "5 parsecs", "5s later", "-5s"):
            with self.subTest(text=text):
                self.assertIsNone(self.mod.parse_systemd_timespan(text))

    def test_active_timer_counts_down_and_never_goes_negative(self):
        active = {"LoadState": "loaded", "ActiveState": "active", "Result": "success"}
        service = {"LoadState": "loaded", "ActiveState": "inactive", "Result": "success"}
        due = {**active, "NextElapseUSecMonotonic": "10min"}
        self.assertEqual(self.status(due, service, 540), {"state": "active", "next_in_seconds": 60})
        self.assertEqual(self.status(due, service, 900), {"state": "active", "next_in_seconds": 0})
        # The service is running right now, so no next time is set.
        unset = {**active, "NextElapseUSecMonotonic": "infinity"}
        running = {**service, "ActiveState": "activating"}
        self.assertEqual(self.status(unset, running), {"state": "active", "next_in_seconds": None})
        self.assertEqual(self.status(active), {"state": "active", "next_in_seconds": None})

    def test_inactive_and_missing_timers(self):
        stopped = {"LoadState": "loaded", "ActiveState": "inactive", "Result": "success"}
        self.assertEqual(self.status(stopped), {"state": "inactive", "active_state": "inactive"})
        missing = {"LoadState": "not-found", "ActiveState": "inactive", "Result": "success"}
        self.assertEqual(
            self.status(missing),
            {"state": "inactive", "active_state": "not-found", "reason": "missing"},
        )

    def test_failed_timers_and_services_say_why(self):
        cases = (
            ({"ActiveState": "failed", "Result": "resources"}, "failed", "resources"),
            (
                {"ActiveState": "failed", "Result": "exit-code", "ExecMainStatus": "3"},
                "failed",
                "exit 3",
            ),
            (
                {"ActiveState": "failed", "Result": "exit-code", "ExecMainStatus": "0"},
                "failed",
                "exit-code",
            ),
            (
                {"ActiveState": "failed", "Result": "exit-code", "ExecMainStatus": "?"},
                "failed",
                "exit-code",
            ),
            ({"ActiveState": "failed", "Result": ""}, "failed", "failed"),
            ({"LoadState": "bad-setting", "ActiveState": "inactive"}, "inactive", "success"),
            ({"LoadState": "error", "ActiveState": ""}, "error", "success"),
        )
        for timer, active, result in cases:
            with self.subTest(timer=timer):
                expected = {"state": "error", "active_state": active, "result": result}
                self.assertEqual(self.status(timer), {**expected, "reason": "timer_failed"})
        timer = {"LoadState": "loaded", "ActiveState": "active", "Result": "success"}
        cases = (
            (
                {"ActiveState": "failed", "Result": "exit-code", "ExecMainStatus": "127"},
                "failed",
                "exit 127",
            ),
            (
                {"ActiveState": "inactive", "Result": "signal", "ExecMainStatus": "9"},
                "inactive",
                "signal",
            ),
            ({"LoadState": "not-found", "ActiveState": ""}, "not-found", "success"),
        )
        for service, active, result in cases:
            with self.subTest(service=service):
                expected = {"state": "error", "active_state": active, "result": result}
                self.assertEqual(self.status(timer, service), {**expected, "reason": "service_failed"})

    def test_unusable_answers_are_unavailable(self):
        loaded = {"LoadState": "loaded", "ActiveState": "active"}
        self.assertEqual(self.status(loaded, code=1), {"state": "unavailable"})
        self.assertEqual(self.status({"LoadState": "loaded"}), {"state": "unavailable"})
        with patch.object(self.mod.shutil, "which", return_value="/stub/systemctl"):
            for error in (subprocess.TimeoutExpired("systemctl", 1), ValueError("too long")):
                with self.subTest(error=error), patch.object(self.mod, "run", side_effect=error):
                    self.assertEqual(self.mod.timer_status(), {"state": "unavailable"})


if __name__ == "__main__":
    unittest.main()

"""The --panel wire format: envelopes, byte budgets, cancellation, and clipboard reads."""

import json
import os
import pty
import signal
import subprocess
import textwrap
import time
import unittest

from support.cli_module import load_cli_module
from support.paths import CLI
from support.sandbox import DotfilesCase


class PanelProtocolTests(DotfilesCase):
    def test_panel_ascii_envelope_and_legacy_json_compatibility(self):
        remote = self.base / "origin"
        self.cmd("git", "init", "--bare", "-b", "main", remote)
        self.cmd("git", "--git-dir", self.repo, "remote", "add", "origin", remote)

        # Unicode in file path & commit message must be ASCII-escaped in --panel.
        self.write(".config/café.txt", "héllo 🚀\n")
        self.cli("add", ".config/café.txt")
        self.cli("checkpoint", "Add café 🚀 config")

        for args in (
            ("status",),
            ("diff",),
            ("history",),
            ("info",),
            ("file-page", "tracked", "0", "--", ""),
            ("push", "--dry-run"),
            ("sync", "--dry-run"),
        ):
            env_resp = self.panel(*args)
            self.assertEqual(env_resp["v"], 1)
            self.assertTrue(env_resp["ok"])
            self.assertFalse(env_resp["truncated"])
            self.assertIn("data", env_resp)

        # Public --json shape remains un-enveloped and backwards-compatible.
        sync_json = self.cli("sync", "--dry-run")
        self.assertEqual(sync_json["action"], "push")
        self.assertEqual(sync_json["resolved_action"], "push")
        self.assertNotIn("v", sync_json)

        push_env = self.panel("push", "--dry-run")
        self.assertEqual(push_env["data"]["action"], "push")
        self.assertIn("review_token", push_env["data"])

        # --panel --help emits valid v1 envelope instead of argparse plain text.
        help_env = self.panel("--help")
        self.assertEqual(help_env["v"], 1)
        self.assertTrue(help_env["ok"])
        self.assertIn("Omasync", help_env["data"])

        # Interactive / terminal-only commands under --panel fail cleanly as structured JSON envelopes.
        for bad_args in (
            ("setup",),
            ("apply",),
            ("tick",),
            ("profile", "use", "shared"),
            ("apps", "install", "vim"),
            ("apps", "create", "foo"),
            ("--terminal", "status"),
        ):
            bad_env = self.panel(*bad_args, fail=True)
            self.assertEqual(bad_env["v"], 1)
            self.assertFalse(bad_env["ok"])
            self.assertIn("terminal", bad_env["what"].lower())

        # Empty success (main returning None) still emits a valid v1 JSON envelope under --panel.
        none_out = self.py(
            textwrap.dedent(
                f"""
                import contextlib, io, json, sys
                from pathlib import Path
                from importlib.machinery import SourceFileLoader
                from importlib.util import module_from_spec, spec_from_loader

                cli_path = Path({str(CLI)!r})
                loader = SourceFileLoader("omasync_cli_none", str(cli_path))
                spec = spec_from_loader("omasync_cli_none", loader)
                cli_mod = module_from_spec(spec)
                loader.exec_module(cli_mod)
                cli_mod.main = lambda _o: None
                sys.argv = [str(cli_path), "--panel", "status"]
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    code = cli_mod.cli()
                assert code == 0, code
                env = json.loads(buf.getvalue())
                assert env == {{"v": 1, "ok": True, "data": {{}}, "truncated": False}}, env
                print("NONE_ENVELOPE_OK")
                """
            )
        )
        self.assertIn("NONE_ENVELOPE_OK", none_out)

        # Live TTY stdin (with master kept open) must NEVER trigger prompts under --panel.
        for tty_args, expected_fragment in (
            (("audit", "save"), "--yes"),
            (("--terminal", "status"), "terminal"),
        ):
            master, slave = pty.openpty()
            try:
                tty_proc = subprocess.run(
                    [str(CLI), "--panel", *tty_args],
                    cwd=self.base,
                    env=self.env,
                    stdin=slave,
                    text=True,
                    capture_output=True,
                    timeout=5,
                    check=False,
                )
            finally:
                os.close(slave)
                os.close(master)
            self.assertNotEqual(tty_proc.returncode, 0)
            tty_proc.stdout.encode("ascii")
            tty_env = json.loads(tty_proc.stdout)
            self.assertEqual(tty_env["v"], 1)
            self.assertFalse(tty_env["ok"])
            self.assertIn(
                expected_fragment,
                (tty_env["what"] + " " + tty_env["todo"]).lower(),
            )

        # --json --yes apply preserves noninteractive choose() compatibility when no setup tasks exist.
        self.write(".config/omasync/config.toml", "version = 1\n")
        apply_out = self.py(
            textwrap.dedent(
                f"""
                import contextlib, io, json, sys
                from pathlib import Path
                from importlib.machinery import SourceFileLoader
                from importlib.util import module_from_spec, spec_from_loader

                cli_path = Path({str(CLI)!r})
                loader = SourceFileLoader("omasync_cli_apply", str(cli_path))
                spec = spec_from_loader("omasync_cli_apply", loader)
                cli_mod = module_from_spec(spec)
                loader.exec_module(cli_mod)

                cli_mod.cfg.apps.inventory = lambda *_a, **_kw: []
                cli_mod.cfg.tasks.verify = lambda *_a, **_kw: None
                sys.argv = [str(cli_path), "--json", "--yes", "apply"]
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    assert cli_mod.cli() == 0
                assert isinstance(json.loads(buf.getvalue()), dict)
                print("JSON_APPLY_OK")
                """
            )
        )
        self.assertIn("JSON_APPLY_OK", apply_out)

    def test_panel_truncation_and_fail_closed_budgets(self):
        cli_mod = load_cli_module()

        # String truncation on diff / compare / suggest
        long_diff = "diff --git a/x b/x\n" + ("+line café\n" * 400)
        encoded_diff = cli_mod.encode_panel_envelope(long_diff, "diff", budget=600)
        encoded_diff.encode("ascii")
        self.assertLessEqual(len(encoded_diff), 600)
        parsed_diff = json.loads(encoded_diff)
        self.assertTrue(parsed_diff["ok"])
        self.assertTrue(parsed_diff["truncated"])
        self.assertGreater(parsed_diff["omitted_bytes"], 0)
        self.assertIsInstance(parsed_diff["data"], str)

        # Array truncation on history / apps
        items = [{"id": f"{i:040x}", "time": i, "name": f"Commit {i} café"} for i in range(40)]
        encoded_hist = cli_mod.encode_panel_envelope(items, "history", budget=600)
        encoded_hist.encode("ascii")
        self.assertLessEqual(len(encoded_hist), 600)
        parsed_hist = json.loads(encoded_hist)
        self.assertTrue(parsed_hist["ok"])
        self.assertTrue(parsed_hist["truncated"])
        self.assertGreater(parsed_hist["omitted_bytes"], 0)
        self.assertIsInstance(parsed_hist["data"], list)
        self.assertLess(len(parsed_hist["data"]), 40)

        # Non-truncatable confirmation/selection payloads MUST fail closed!
        big_files = [f".config/file-{i}" for i in range(50)]
        with self.assertRaises(ValueError):
            cli_mod.encode_panel_envelope(
                {"action": "pull", "files": big_files, "review_token": "a" * 64},
                "pull",
                dry_run=True,
                budget=300,
            )
        with self.assertRaises(ValueError):
            cli_mod.encode_panel_envelope(
                {"files": [{"name": f, "code": " M"} for f in big_files], "ready": True},
                "status",
                budget=300,
            )

        # Exact-budget truncated envelope + print() newline must fit strictly within PANEL_BUDGETS!
        self.py(
            f"""
import io, contextlib, importlib.machinery, importlib.util, signal
from unittest.mock import patch
loader = importlib.machinery.SourceFileLoader("cli_mod", {str(CLI)!r})
spec = importlib.util.spec_from_loader("cli_mod", loader)
mod = importlib.util.module_from_spec(spec)
loader.exec_module(mod)
giant_diff = "diff --git a/x b/x\\n" + ("+line\\n" * 60000)
buf = io.StringIO()
with patch.object(mod, "main", return_value=giant_diff), \\
     patch.object(mod.sys, "argv", ["omasync", "--panel", "diff"]), \\
     contextlib.redirect_stdout(buf):
    rc = mod.cli()
assert rc == 0
raw_bytes = buf.getvalue().encode("ascii")
assert len(raw_bytes) <= mod.PANEL_BUDGETS["diff"], len(raw_bytes)
# Non-panel invocation leaves SIGTERM at default handler
assert signal.getsignal(signal.SIGTERM) == signal.SIG_DFL
"""
        )

        # Oversized push_error falls back to minimal envelope preserving data.id AND fitting <= 280 bytes!
        minimal_raw = cli_mod.encode_panel_envelope(
            {"id": "deadbeef" * 5, "push_error": "x" * 2000},
            "checkpoint-push",
            budget=280,
        )
        self.assertLessEqual(len(minimal_raw.encode("ascii")) + 1, 280)
        minimal = json.loads(minimal_raw)
        self.assertFalse(minimal["ok"])
        self.assertEqual(minimal["data"]["id"], "deadbeef" * 5)

        # Oversized audit report truncates added/removed collections cleanly
        audit_payload = {
            "previous": "4.6.2",
            "version": "4.6.3",
            "baseline": True,
            "packages": {"added": [f"pkg-{i}" for i in range(60)], "removed": []},
            "launchers": {"added": [], "removed": [f"app-{i}" for i in range(40)]},
            "catalog": {"added": [], "removed": []},
            "defaults_changed": [],
        }
        audit_raw = cli_mod.encode_panel_envelope(audit_payload, "audit", budget=500)
        self.assertLessEqual(len(audit_raw.encode("ascii")) + 1, 500)
        audit_parsed = json.loads(audit_raw)
        self.assertTrue(audit_parsed["ok"])
        self.assertTrue(audit_parsed["truncated"])
        self.assertGreater(audit_parsed["omitted_bytes"], 0)

        # Error envelope respects per-command budget + 1-byte newline headroom
        err_raw = cli_mod.encode_panel_error(
            {
                "failure": "f" * 500,
                "what": "w" * 500,
                "todo": "t" * 500,
                "details": "d" * 500,
            },
            budget=350,
        )
        self.assertLessEqual(len(err_raw.encode("ascii")) + 1, 350)

    def test_panel_push_error_partial_success_and_structured_errors(self):
        remote = self.base / "origin"
        self.cmd("git", "init", "--bare", "-b", "main", remote)
        self.cmd("git", "--git-dir", self.repo, "remote", "add", "origin", remote)
        self.cli("push", "--yes")
        # Install a failing pre-push hook so commit succeeds and push fails!
        hook = self.repo / "hooks/pre-push"
        hook.parent.mkdir(exist_ok=True)
        hook.write_text("#!/bin/sh\necho 'rejected by hook' >&2\nexit 1\n")
        hook.chmod(0o755)

        self.write(".config/foo", "updated\n")
        # Push failure after commit in --panel mode returns exit 1 with ok:false and data.push_error
        env_resp = self.panel("--yes", "checkpoint-push", "--", "Local saved", ".config/foo", fail=True)
        self.assertEqual(env_resp["v"], 1)
        self.assertFalse(env_resp["ok"])
        self.assertTrue(env_resp["what"])
        self.assertTrue(env_resp["todo"])
        self.assertTrue(env_resp["failure"])
        self.assertIn("data", env_resp)
        self.assertIn("id", env_resp["data"])
        self.assertIn("push_error", env_resp["data"])
        hook.unlink()

        # Ordinary error (e.g. credential rejected) yields structured {what, todo, details, failure}
        self.write(".config/foo", "token = ghp_abcdefghijklmnopqrstuvwxyz0123456789\n")
        err_resp = self.panel("checkpoint", "Blocked", fail=True)
        self.assertFalse(err_resp["ok"])
        self.assertIn("Possible credential", err_resp["what"])
        self.assertIn("allow-secrets", err_resp["todo"])
        self.assertIn("Possible credential", err_resp["failure"])

        # RuntimeError (~nonexistent user) and AttributeError (malformed repository table) yield v1 envelopes!
        local_toml = self.home / ".config/omasync/local.toml"
        local_toml.parent.mkdir(parents=True, exist_ok=True)
        local_toml.write_text('version = 1\n[repository]\npath = "~nonexistent_user_omasync_999"\n')
        rt_err = self.panel("status", fail=True)
        self.assertEqual(rt_err["v"], 1)
        self.assertFalse(rt_err["ok"])
        self.assertTrue(rt_err["failure"])

        local_toml.write_text('version = 1\nrepository = "not-a-table"\n')
        attr_err = self.panel("status", fail=True)
        self.assertEqual(attr_err["v"], 1)
        self.assertFalse(attr_err["ok"])
        self.assertTrue(attr_err["failure"])

        # Non-finite float (nan) in TOML must yield v1 error envelope, never invalid JSON NaN
        local_toml.write_text("version = 1\n[checkpoints]\nmodel = nan\n")
        nan_err = self.panel("info", fail=True)
        self.assertEqual(nan_err["v"], 1)
        self.assertFalse(nan_err["ok"])
        self.assertTrue(nan_err["failure"])
        local_toml.unlink()

        # Invalid CLI arguments with --panel must still return a v1 JSON error envelope
        arg_err = self.panel("--max-bytes", "nope", "paste", fail=True)
        self.assertEqual(arg_err["v"], 1)
        self.assertFalse(arg_err["ok"])
        self.assertTrue(arg_err["failure"])

    def test_sigterm_cancellation_before_vs_inside_non_cancellable_boundary(self):
        # 1. Pre-boundary SIGTERM during slow fetch aborts cleanly without mutating.
        fake_bin = self.base / "fake_git_bin"
        fake_bin.mkdir()
        real_git = subprocess.check_output(["which", "git"], text=True).strip()
        fetch_marker = self.base / "fetch_started"
        fake_git = fake_bin / "git"
        fake_git.write_text(
            f"#!/bin/sh\n"
            f'case "$*" in *fetch*) touch {str(fetch_marker)!r}; sleep 5; exit 1;; esac\n'
            f'exec {real_git!r} "$@"\n'
        )
        fake_git.chmod(0o755)
        pre_remote = self.base / "pre_origin"
        self.cmd("git", "init", "--bare", "-b", "main", pre_remote)
        self.cmd("git", "--git-dir", self.repo, "remote", "add", "origin", pre_remote)
        pre_proc = subprocess.Popen(
            [str(CLI), "--panel", "fetch"],
            cwd=self.base,
            env={**self.env, "PATH": f"{fake_bin}:{self.env.get('PATH', '')}"},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.addCleanup(lambda p=pre_proc: (p.poll() is None and p.kill(), p.wait()))
        deadline = time.monotonic() + 10
        while not fetch_marker.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertTrue(fetch_marker.exists(), "fake git fetch did not start")
        pre_proc.send_signal(signal.SIGTERM)
        pre_out, pre_err = pre_proc.communicate(timeout=10)
        self.assertEqual(pre_proc.returncode, 1, pre_out + pre_err)
        pre_parsed = json.loads(pre_out)
        self.assertFalse(pre_parsed["ok"])
        self.assertTrue(pre_parsed.get("cancelled"), pre_parsed)
        self.cmd("git", "--git-dir", self.repo, "remote", "remove", "origin")

        # 2. SIGTERM inside non_cancellable commit boundary completes commit cleanly.
        hooks_dir = self.repo / "hooks"
        hooks_dir.mkdir(exist_ok=True)
        marker = self.base / "hook_entered"
        allow_finish = self.base / "hook_release"
        hook = hooks_dir / "pre-commit"
        hook.write_text(
            f"#!/bin/sh\ntouch {str(marker)!r}\n"
            f"i=0\nwhile [ ! -f {str(allow_finish)!r} ] && [ $i -lt 100 ]; do sleep 0.05; i=$((i+1)); done\n"
        )
        hook.chmod(0o755)

        self.write(".config/foo", "boundary-test\n")
        before_head = self.cmd("git", "--git-dir", self.repo, "rev-parse", "HEAD").strip()

        proc = subprocess.Popen(
            [str(CLI), "--panel", "checkpoint", "Should complete inside boundary"],
            cwd=self.base,
            env=self.env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.addCleanup(lambda p=proc: (p.poll() is None and p.kill(), p.wait()))
        deadline = time.monotonic() + 10
        while not marker.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertTrue(marker.exists(), "pre-commit hook did not start")
        # Boundary event must already have been emitted before pre-commit hook!
        proc.send_signal(signal.SIGTERM)
        time.sleep(0.15)
        allow_finish.write_text("go\n")
        out, err = proc.communicate(timeout=10)
        self.assertEqual(proc.returncode, 0, out + err)
        self.assertIn('@omasync {"event":"boundary","cancellable":false,"stage":"commit"}', err)
        parsed = json.loads(out)
        self.assertTrue(parsed["ok"])
        after_head = self.cmd("git", "--git-dir", self.repo, "rev-parse", "HEAD").strip()
        self.assertNotEqual(after_head, before_head)

        # 2. SIGTERM during checkpoint-push commit completes commit and skips push cleanly!
        remote = self.base / "origin"
        self.cmd("git", "init", "--bare", "-b", "main", remote)
        self.cmd("git", "--git-dir", self.repo, "remote", "add", "origin", remote)
        self.cli("push", "--yes")

        marker.unlink()
        allow_finish.unlink()
        self.write(".config/foo", "cp-push-boundary\n")
        proc2 = subprocess.Popen(
            [
                str(CLI),
                "--panel",
                "--yes",
                "checkpoint-push",
                "--",
                "Commit ok push skipped",
                ".config/foo",
            ],
            cwd=self.base,
            env=self.env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.addCleanup(lambda p=proc2: (p.poll() is None and p.kill(), p.wait()))
        deadline = time.monotonic() + 10
        while not marker.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertTrue(marker.exists())
        proc2.send_signal(signal.SIGTERM)
        time.sleep(0.15)
        allow_finish.write_text("go\n")
        out2, err2 = proc2.communicate(timeout=10)
        self.assertEqual(proc2.returncode, 1, out2 + err2)
        parsed2 = json.loads(out2)
        self.assertFalse(parsed2["ok"])
        self.assertEqual(parsed2["data"]["push_error"], "Canceled before push.")
        local_head = self.cmd("git", "--git-dir", self.repo, "rev-parse", "HEAD").strip()
        self.assertEqual(parsed2["data"]["id"], local_head)
        remote_head = self.cmd("git", "--git-dir", remote, "rev-parse", "HEAD").strip()
        self.assertNotEqual(remote_head, local_head)

        # 3. ignore_files atomic write executes inside non_cancellable boundary
        self.write(".config/ign_target", "x\n")
        self.py("""
import common, repository
depths = []
orig_atomic = repository.atomic
def spy_atomic(*args, **kwargs):
    depths.append(common.non_cancellable_depth())
    return orig_atomic(*args, **kwargs)
repository.atomic = spy_atomic
repository.Repo().file_action("ignore", [".config/ign_target"])
assert depths and all(d >= 1 for d in depths), depths
""")
        (self.home / ".gitignore").unlink()
        (self.home / ".config/ign_target").unlink()

        # 4. Post-mutation status failure preserves checkpoint-push partial success
        self.write(".config/foo", "post-status-fail\n")
        self.py(
            f"""
import io, contextlib, importlib.machinery, importlib.util, json
from unittest.mock import patch
loader = importlib.machinery.SourceFileLoader("cli_mod", {str(CLI)!r})
spec = importlib.util.spec_from_loader("cli_mod", loader)
mod = importlib.util.module_from_spec(spec)
loader.exec_module(mod)
buf = io.StringIO()
with patch.object(mod, "main", return_value={{"id": "a" * 40, "push_error": "remote fail"}}), \\
     patch.object(mod, "Repo", side_effect=TypeError("expected str, bytes or os.PathLike object, not int")), \\
     patch.object(mod.sys, "argv", ["omasync", "--panel", "--yes", "checkpoint-push", "--", "m", ".config/foo"]), \\
     contextlib.redirect_stdout(buf):
    rc = mod.cli()
assert rc == 1
env = json.loads(buf.getvalue())
assert env["ok"] is False
assert env["data"]["id"] == "a" * 40
assert env["data"]["push_error"] == "remote fail"
assert "TypeError" not in env["data"]["status_error"] or env["data"]["status_error"]
buf2 = io.StringIO()
with patch.object(mod, "main", return_value={{"id": "b" * 40, "push_error": "remote fail"}}), \\
     patch.object(mod, "Repo", side_effect=RuntimeError("Can't determine home directory")), \\
     patch.object(mod.sys, "argv", ["omasync", "--panel", "--yes", "checkpoint-push", "--", "m", ".config/foo"]), \\
     contextlib.redirect_stdout(buf2):
    rc2 = mod.cli()
assert rc2 == 1
env2 = json.loads(buf2.getvalue())
assert env2["data"]["id"] == "b" * 40
assert "Can't determine home directory" in env2["data"]["status_error"]
# Without push_error, post-mutation status failure preserves normal nonzero CLI failure (--json compat)
buf3 = io.StringIO()
with patch.object(mod, "main", return_value={{"id": "c" * 40}}), \\
     patch.object(mod, "Repo", side_effect=OSError("disk full")), \\
     patch.object(mod.sys, "argv", ["omasync", "--json", "checkpoint", "msg"]), \\
     contextlib.redirect_stdout(buf3):
    rc3 = mod.cli()
assert rc3 == 1
assert "disk full" in json.loads(buf3.getvalue())["failure"]
"""
        )

        # 4b. SIGTERM arriving during _push_oid pre-push visibility check after commit aborts push
        self.py(
            """
import common, os, repository, signal
from unittest.mock import patch
repo = repository.Repo()
head = repo.head_oid()
push_ctx = repo._prepare_push_context("main", head)
def send_sig(*a, **kw):
    os.kill(os.getpid(), signal.SIGTERM)
    return {"state": push_ctx["visibility"]["state"], "requires_ack": False, "detail": ""}
common.install_sigterm_handler()
try:
    with common.non_cancellable("commit"):
        pass
    with patch.object(repo, "_enforce_visibility", side_effect=send_sig):
        try:
            repo._push_oid(head, "main", push_ctx, revalidate_visibility=True)
        except common.OperationCanceled as exc:
            assert "Canceled before push" in str(exc)
        else:
            raise AssertionError("expected OperationCanceled before push")
    common._CANCEL_REQUESTED = False
    def send_sig_on_emit(*a, **kw):
        os.kill(os.getpid(), signal.SIGTERM)
    with patch.object(repository, "emit_panel_event", side_effect=send_sig_on_emit):
        try:
            repo._push_oid(head, "main", push_ctx, revalidate_visibility=False)
        except common.OperationCanceled as exc:
            assert "Canceled before push" in str(exc)
        else:
            raise AssertionError("expected OperationCanceled after emit_panel_event")
finally:
    common.reset_sigterm_handler()
"""
        )

        # 5. apps remember executes inside non_cancellable boundary
        self.write(".config/omasync/config.toml", "version = 1\n")
        self.fake_pacman(installed={"firefox": "firefox"})
        self.py(
            f"""
import common, importlib.machinery, importlib.util
from unittest.mock import patch
loader = importlib.machinery.SourceFileLoader("cli_mod", {str(CLI)!r})
spec = importlib.util.spec_from_loader("cli_mod", loader)
mod = importlib.util.module_from_spec(spec)
loader.exec_module(mod)
depths = []
orig_rem = mod.cfg.remember
def spy_rem(*a, **kw):
    depths.append(common.non_cancellable_depth())
    return orig_rem(*a, **kw)
with patch.object(mod.cfg, "remember", side_effect=spy_rem), \\
     patch.object(mod.sys, "argv", ["omasync", "--panel", "apps", "remember", "firefox", "install", "shared"]):
    assert mod.cli() == 0
assert depths == [1], depths
"""
        )

        # 6. Once any non_cancellable boundary is entered, late post-commit SIGTERM does not abort
        self.py("""
import common, os, signal
common.install_sigterm_handler()
try:
    with common.non_cancellable("commit"):
        pass
    os.kill(os.getpid(), signal.SIGTERM)
    assert common.cancel_requested() is True
finally:
    common.reset_sigterm_handler()
""")

        # 7. audit save writes baseline inside non_cancellable("audit") boundary
        audit_out = self.py(
            textwrap.dedent(
                f"""
                import common, contextlib, io, json, os, signal, sys
                from pathlib import Path
                from importlib.machinery import SourceFileLoader
                from importlib.util import module_from_spec, spec_from_loader

                cli_path = Path({str(CLI)!r})
                loader = SourceFileLoader("omasync_cli_audit", str(cli_path))
                spec = spec_from_loader("omasync_cli_audit", loader)
                cli_mod = module_from_spec(spec)
                loader.exec_module(cli_mod)

                cli_mod.cfg.baseline = lambda: {{"version": "1", "packages": [], "launchers": [], "catalog": [], "bindings": {{}}, "shell": {{}}}}
                orig_dump = cli_mod.cfg.dump
                depths = []
                def killing_dump(path, data):
                    depths.append(common.non_cancellable_depth())
                    os.kill(os.getpid(), signal.SIGTERM)
                    return orig_dump(path, data)
                cli_mod.cfg.dump = killing_dump
                sys.argv = [str(cli_path), "--panel", "--yes", "audit", "save"]
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    code = cli_mod.cli()
                assert code == 0, code
                assert depths == [1], depths
                env = json.loads(buf.getvalue())
                assert env["v"] == 1 and env["ok"] is True, env
                assert (Path(cli_mod.cfg.CONFIG) / "omarchy-baseline.json").is_file()
                print("AUDIT_BOUNDARY_OK")
                """
            )
        )
        self.assertIn("AUDIT_BOUNDARY_OK", audit_out)

    def test_bounded_clipboard_paste_cli_and_clean_bidi(self):
        fake_bin = self.base / "fakebin"
        fake_bin.mkdir()
        wl = fake_bin / "wl-paste"
        env = {**self.env, "PATH": f"{fake_bin}:{self.env.get('PATH', '')}"}

        def run_paste(script_body, *args, fail=False):
            wl.write_text("#!/bin/sh\n" + script_body + "\n")
            wl.chmod(0o755)
            p = subprocess.run(
                [str(CLI), "--json", "paste", *args],
                cwd=self.base,
                env=env,
                stdin=subprocess.DEVNULL,
                text=True,
                capture_output=True,
                timeout=10,
                check=False,
            )
            self.assertEqual(bool(p.returncode), fail, p.stdout + p.stderr)
            p.stdout.encode("ascii")
            return json.loads(p.stdout)

        res = run_paste("printf 'hello café'", "--max-bytes", "64", "--max-chars", "20")
        self.assertEqual(res["text"], "hello café")
        run_paste("printf '1234567890'", "--max-bytes", "64", "--max-chars", "5", fail=True)
        run_paste("printf '0123456789abcdef'", "--max-bytes", "8", "--max-chars", "20", fail=True)
        run_paste("printf 'line1\\nline2'", "--max-bytes", "64", "--max-chars", "20", fail=True)
        run_paste("printf 'ok\\342\\200\\256bad'", "--max-bytes", "64", "--max-chars", "20", fail=True)
        run_paste("printf '\\377\\376'", "--max-bytes", "64", "--max-chars", "20", fail=True)
        run_paste("sleep 5", "--max-bytes", "64", "--max-chars", "20", fail=True)

        self.py("""
import common
cleaned = common.clean("ok\\u202ebad\\u0085end")
assert "\\u202e" not in cleaned and "\\u0085" not in cleaned
""")

    def test_clipboard_errors_and_text_use_the_envelope(self):
        self.stub_bin("wl-paste", "printf 'caf\\303\\251'\n")
        envelope = self.panel("paste", "--primary")
        self.assertEqual((envelope["ok"], envelope["data"]), (True, {"text": "café"}))
        self.stub_bin("wl-paste", "printf 'a\\nb'\n")
        envelope = self.panel("paste", fail=True)
        self.assertEqual(envelope["what"], "Clipboard contains unsupported control characters.")
        self.assertNotIn("cancelled", envelope)


class EnvelopeTests(unittest.TestCase):
    """Fit results into small budgets, counting the newline that print adds."""

    @classmethod
    def setUpClass(cls):
        cls.mod = load_cli_module()

    def fits(self, raw, budget):
        self.assertLess(len(raw.encode("ascii")), budget)
        value = json.loads(raw)
        self.assertEqual(value["v"], 1)
        return value

    def test_doctor_keeps_the_first_findings(self):
        findings = [f"Finding {number} é" for number in range(100)]
        value = {"findings": findings, "profile": "laptop", "repo": "/home/sample/.dotfiles"}
        whole = json.loads(self.mod.encode_panel_envelope(value, "doctor"))
        self.assertEqual((whole["data"], whole["truncated"]), (value, False))
        envelope = self.fits(self.mod.encode_panel_envelope(value, "doctor", budget=700), 700)
        kept = envelope["data"].pop("findings")
        self.assertEqual(envelope["data"], {"profile": "laptop", "repo": "/home/sample/.dotfiles"})
        self.assertTrue(0 < len(kept) < 100)
        self.assertEqual(kept, findings[: len(kept)])
        self.assertEqual((envelope["ok"], envelope["truncated"]), (True, True))
        self.assertGreater(envelope["omitted_bytes"], 0)
        # One more finding would not have fit.
        more = {**envelope, "data": {**envelope["data"], "findings": findings[: len(kept) + 1]}}
        self.assertGreaterEqual(len(self.mod._panel_dumps(more)), 699)
        self.assertEqual(len(value["findings"]), 100)
        with self.assertRaisesRegex(ValueError, "panel size limit"):
            self.mod.encode_panel_envelope({**value, "repo": "x" * 700}, "doctor", budget=700)

    def test_audit_trims_its_longest_lists_first(self):
        value = {
            "previous": "1",
            "version": "2",
            "baseline": True,
            "packages": {"added": [f"package-{n}" for n in range(200)], "removed": ["old"]},
            "launchers": {"added": ["Maps"], "removed": []},
            "catalog": {"added": [], "removed": [f"item-{n}" for n in range(90)]},
            "defaults_changed": ["shell"],
        }
        original = json.dumps(value)
        envelope = self.fits(self.mod.encode_panel_envelope(value, "audit", budget=900), 900)
        data = envelope["data"]
        self.assertEqual((envelope["truncated"], data["defaults_changed"]), (True, ["shell"]))
        self.assertGreater(envelope["omitted_bytes"], 0)
        # Short lists stay whole while long ones lose their ends.
        self.assertEqual((data["packages"]["removed"], data["launchers"]["added"]), (["old"], ["Maps"]))
        for section, kind in (("packages", "added"), ("catalog", "removed")):
            kept = data[section][kind]
            self.assertTrue(0 < len(kept) < len(value[section][kind]), section)
            self.assertEqual(kept, value[section][kind][: len(kept)])
        self.assertEqual(json.dumps(value), original)
        with self.assertRaisesRegex(ValueError, "panel size limit"):
            self.mod.encode_panel_envelope({**value, "version": "x" * 900}, "audit", budget=900)

    def test_previews_are_never_cut_short(self):
        value = {"findings": ["x" * 50] * 50, "profile": "shared"}
        for op, dry_run in (("doctor", True), ("status", False)):
            with self.subTest(op=op), self.assertRaisesRegex(ValueError, "panel size limit"):
                self.mod.encode_panel_envelope(value, op, dry_run=dry_run, budget=300)

    def test_failed_push_without_a_checkpoint_id(self):
        envelope = json.loads(self.mod.encode_panel_envelope({"push_error": "Rejected."}, "push"))
        self.assertFalse(envelope["ok"])
        self.assertEqual(envelope["what"], "Checkpoint saved locally, but push failed.")
        self.assertEqual(envelope["data"], {"push_error": "Rejected."})
        self.assertEqual((envelope["failure"], envelope["details"]), ("Rejected.", "Rejected."))
        envelope = json.loads(
            self.mod.encode_panel_envelope({"id": "abcdef0123456789", "push_error": "No."}, "push")
        )
        self.assertEqual(envelope["what"], "Checkpoint abcdef0123 saved locally, but push failed.")
        # Long errors lose their ends before the whole message is replaced.
        value = {"push_error": "x" * 5000}
        envelope = self.fits(self.mod.encode_panel_envelope(value, "push", budget=1200), 1200)
        self.assertEqual(envelope["data"]["push_error"], "x" * 300)
        envelope = self.fits(self.mod.encode_panel_envelope(value, "push", budget=250), 250)
        self.assertEqual(envelope["data"], {"id": "", "push_error": "Truncated."})
        self.assertEqual(envelope["what"], "Checkpoint saved; push failed.")
        self.assertEqual(len(value["push_error"]), 5000)

    def test_canceled_errors_stay_marked_however_small(self):
        error = {key: key[0] * 5000 for key in ("failure", "what", "todo", "details")}
        for cancelled in (True, False):
            with self.subTest(cancelled=cancelled):
                envelope = self.fits(
                    self.mod.encode_panel_error(error, cancelled=cancelled, budget=900), 900
                )
                self.assertEqual(envelope.get("cancelled", False), cancelled)
                self.assertEqual(envelope["failure"], "f" * 300)
                self.assertEqual((envelope["what"], envelope["todo"]), ("w" * 200, "t" * 120))
                self.assertEqual(envelope["details"], "")
                envelope = self.fits(
                    self.mod.encode_panel_error(error, cancelled=cancelled, budget=250), 250
                )
                self.assertEqual(envelope.get("cancelled", False), cancelled)
                self.assertEqual(envelope["what"], "Error exceeded panel limit.")
                self.assertFalse(envelope["ok"])


if __name__ == "__main__":
    unittest.main()

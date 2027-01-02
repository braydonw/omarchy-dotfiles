"""The omasync command line: arguments, messages, terminal prompts, and exit codes."""

import json
import os
import pty
import select
import shutil
import signal
import subprocess
import sys
import termios
import time
import tomllib
import unittest

from support.cli_module import load_cli_module
from support.paths import CLI, ROOT
from support.sandbox import DotfilesCase, SandboxCase


class CommandMixin:
    """Run the CLI with a PATH that cannot reach the programs on this machine."""

    def clean_path(self, *tools):
        folder = self.base / "clean"
        folder.mkdir(exist_ok=True)
        for tool in ("git", "sh", "env", "cat", "sleep", *tools):
            if not (folder / tool).exists():
                (folder / tool).symlink_to(shutil.which(tool))
        self.env["PATH"] = str(folder)

    def omasync(self, *args, code=0, stdin=subprocess.DEVNULL):
        """Run a command as a person would, without a terminal, and return stdout and stderr."""
        proc = subprocess.run(
            [sys.executable, "-B", CLI, *args],
            cwd=self.base,
            env=self.env,
            stdin=stdin,
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        self.assertEqual(proc.returncode, code, proc.stdout + proc.stderr)
        return proc.stdout, proc.stderr

    def failure(self, *args):
        return self.cli(*args, fail=True)["failure"]

    def terminal(self, *args, steps=(), code=0):
        """Run a command in a terminal, sending each reply once the text before it appears."""
        master, slave = pty.openpty()
        settings = termios.tcgetattr(slave)
        settings[3] &= ~termios.ECHO
        termios.tcsetattr(slave, termios.TCSANOW, settings)
        proc = subprocess.Popen(
            [sys.executable, "-B", CLI, *args],
            cwd=self.base,
            env=self.env,
            stdin=slave,
            stdout=slave,
            stderr=slave,
            start_new_session=True,
        )
        os.close(slave)
        raw, seen, steps = b"", 0, list(steps)
        deadline = time.monotonic() + 20
        try:
            while True:
                text = raw.decode("utf-8", errors="replace").replace("\r\n", "\n")
                if steps and (at := text.find(steps[0][0], seen)) >= 0:
                    seen = at + len(steps[0][0])
                    os.write(master, steps.pop(0)[1].encode())
                    continue
                if time.monotonic() > deadline:
                    self.fail(f"No answer expected here, or no exit:\n{text}")
                if not select.select([master], [], [], 0.2)[0]:
                    continue
                try:
                    chunk = os.read(master, 65536)
                except OSError:  # The command closed the terminal.
                    chunk = b""
                if not chunk:
                    break
                raw += chunk
            returncode = proc.wait(timeout=5)
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait(timeout=5)
            os.close(master)
        self.assertEqual(steps, [], f"Never asked:\n{text}")
        self.assertEqual(returncode, code, text)
        return text

    def driver(self, code):
        """Run code that can replace parts of the CLI before calling it with omasync(...)."""
        return self.py(f"""
sys.path.insert(0, {str(ROOT / "tests")!r})
import contextlib, io, json
from types import SimpleNamespace
from support.cli_module import load_cli_module
mod = load_cli_module()
def omasync(*args):
    sys.argv = ["omasync", *args]
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = mod.cli()
    return code, out.getvalue(), err.getvalue()
def answer(*args, code=0):
    got, out, err = omasync("--json", *args)
    assert got == code, (got, out, err)
    return json.loads(out)
{code}""")


class BasicCommandTests(CommandMixin, DotfilesCase):
    def test_dry_run(self):
        self.cli("discard", ".config/foo", "--dry-run")
        self.cli("settings", "checks", "30m", "--dry-run")
        self.assertFalse((self.home / ".config/omasync/local.toml").exists())
        self.assertFalse((self.home / ".config/omasync/config.toml").exists())
        self.assertEqual(tomllib.loads((ROOT / "examples/config.toml").read_text())["version"], 1)

    def test_terminal_show_distinguishes_previews_from_completed_actions(self):
        self.setup_remote()
        for args in (("push", "--dry-run"), ("sync", "--dry-run")):
            out = self.cmd(CLI, *args)
            self.assertTrue(out.strip())
            self.assertNotIn("KeyError", out)
        self.write(".config/foo", "edited\n")
        for args in (
            ("checkpoint", "--dry-run"),
            ("checkpoint-files", "--dry-run", "--", "Msg", ".config/foo"),
            ("checkpoint-push", "--dry-run", "--", "Msg", ".config/foo"),
            ("discard", "--dry-run", ".config/foo"),
        ):
            out = self.cmd(CLI, *args)
            self.assertTrue(out.strip())
        # Completed stage action must NOT say "Preview stage"!
        staged_out = self.cmd(CLI, "stage", ".config/foo")
        self.assertNotIn("Preview", staged_out)
        self.assertIn("stage: .config/foo", staged_out)

    def test_status_reports_the_running_build(self):
        version = json.loads((ROOT / "manifest.json").read_text())["version"]
        self.assertEqual(self.cli("status")["omasync"]["version"], version)

    def test_help_and_unknown_commands(self):
        for args in ((), ("help",), ("--help",)):
            with self.subTest(args=args):
                self.assertIn("checkpoint-files -- MESSAGE FILE ...", self.omasync(*args)[0])
        self.assertEqual(self.failure("frobnicate"), "Unknown command. Use omasync help.")
        out, err = self.omasync("frobnicate", code=1)
        self.assertEqual((out, err), ("", "Omasync: Unknown command. Use omasync help.\n"))
        _, err = self.omasync("status", "--frobnicate", code=2)
        self.assertIn("unrecognized arguments: --frobnicate", err)

    def test_commands_need_a_repository(self):
        shutil.rmtree(self.repo)
        for args in (("history",), ("diff",), ("checkpoint", "x"), ("frobnicate",)):
            with self.subTest(args=args):
                self.assertEqual(self.failure(*args), "Run omasync setup first.")
        self.assertEqual(self.omasync("status")[0], "Run omasync setup.\n")
        self.assertIn("Run omasync setup.", self.cli("doctor")["findings"])

    def test_wrong_arguments_name_the_right_form(self):
        self.clean_path()
        self.fake_pacman()
        self.write(".config/omasync/config.toml", "version = 1\n")
        cases = {
            ("list",): "Use omasync list apps|extras [view]",
            ("list", "sample"): "Use omasync list apps or list extras.",
            ("list", "apps", "sample"): "Unknown apps view",
            ("list", "extras", "sample"): "Unknown extras view",
            ("apps", "sample"): "Unknown apps view",
            ("apps", "remember", "sample"): "Use omasync apps remember TARGET ACTION [SCOPE]",
            ("apps", "remember", "sample", "keep"): "Unknown preference",
            ("apps", "remember", "sample", "skip"): "Only plugins and themes can be skipped.",
            ("plugins", "sample"): "Unknown plugins command.",
            ("themes", "keep"): "Use omasync themes keep TARGET [SCOPE]",
            ("defaults", "sample"): "Use defaults save NAME|all [SCOPE]",
            ("profile", "sample"): "Use profile list or profile use NAME",
            ("settings", "checks"): "Use settings checks off|30m|1h|4h",
            ("settings", "checks", "5m"): "Minimum interval: 15m.",
            ("timer", "sample"): "Use timer status or timer enable",
            ("status", "--groups"): "--groups is only valid with suggest.",
            ("show",): "Expected a checkpoint hash and an optional file.",
            ("checkpoint-files", "Message"): "Select at least one file.",
            ("file-page", "sample", "0", ""): "Expected view, offset, search, and optional folder.",
            ("file-page", "tracked", "--", "-1", ""): "Invalid page offset.",
        }
        for args, message in cases.items():
            with self.subTest(args=args):
                self.assertEqual(self.failure(*args), message)
        self.assertEqual(self.cli("list", "extras", "launchers"), [])

    def test_invalid_launcher_names_are_refused(self):
        self.fake_pacman()
        for name in ("bad/name", "../escape", ".hidden", " spaced", "é", "x" * 81, "sample.desktop/"):
            with self.subTest(name=name):
                args = ("apps", "remember", "launcher:" + name, "install")
                preview_err = self.failure(*args, "--dry-run")
                real_err = self.failure(*args)
                self.assertEqual(preview_err, real_err)
                self.assertTrue(preview_err)
                self.assertFalse((self.home / ".config/omasync/config.toml").exists())

    def test_models_lists_free_models_and_settings_saves_one(self):
        self.driver("""
import suggestion as s
from common import LOCAL, load
free = {"input": 0, "output": 0, "cache": {"read": 0, "write": 0}}
def model(key, cost):
    return {"id": key, "modelID": key, "name": key.title(), "providerID": "opencode", "type": "chat",
            "status": "active", "enabled": True, "cost": [cost]}
default = s.MODEL.removeprefix("opencode/")
catalog = {"data": [model("sample-free", free), model(default, free), model("paid", {**free, "output": 1})]}
s.Path = lambda path: SimpleNamespace(is_file=lambda: True)
s.run = lambda *args, **kw: SimpleNamespace(stdout=json.dumps(catalog).encode())
assert set(answer("models")) == {"opencode/sample-free", s.MODEL}
assert answer("info")["defaultModel"] is True
assert answer("settings", "model", "opencode/sample-free") == {"model": "opencode/sample-free"}
info = answer("settings")
assert info["model"] == "opencode/sample-free" and info["defaultModel"] is False
for refused in ("opencode/paid", "opencode/missing", ""):
    assert answer("settings", "model", refused, code=1) == {
        "failure": "Select an available free OpenCode model."}
assert answer("info")["model"] == "opencode/sample-free"
# The default is never written down, so a later Omasync can change it.
answer("settings", "model", s.MODEL)
assert "checkpoints" not in load(LOCAL)
s.Path = lambda path: SimpleNamespace(is_file=lambda: False)
assert "Install OpenCode" in answer("models", code=1)["failure"]
""")

    def test_checkpoint_push_review_still_needs_approval(self):
        self.setup_remote()
        self.cli("push", "--yes")
        self.write(".config/foo", "reviewed\n")
        command = ("checkpoint-push", "--", "Message", ".config/foo")
        token = self.cli("--dry-run", *command)["review_token"]
        before = self.git("rev-parse", "HEAD")
        self.assertIn("Canceled. Review first", self.failure("--expect-review", token, *command))
        self.assertEqual(
            self.failure("--expect-review", "0" * 64, *command),
            "Selection or remote state changed after review. Preview again.",
        )
        question = "Create a checkpoint and push all outgoing commits to origin?"
        reviewed = ("--expect-review", token, *command)
        self.assertIn("Canceled.", self.terminal(*reviewed, steps=[(question, "n\n")], code=1))
        self.assertEqual(self.git("rev-parse", "HEAD"), before)
        self.terminal(*reviewed, steps=[(question, "y\n")])
        self.assertNotEqual(self.git("rev-parse", "HEAD"), before)
        self.assertEqual(self.cli("status")["ahead"], 0)

    def test_canceled_operations_exit_cleanly_in_every_mode(self):
        self.driver("""
def main(o):
    raise mod.OperationCanceled("Canceled.")
mod.main = main
assert omasync("status") == (1, "", "Omasync: Canceled.\\n")
assert omasync("--json", "status") == (1, '{"failure": "Canceled."}\\n', "")
code, out, err = omasync("--panel", "status")
value = json.loads(out)
assert (code, value["ok"], value["cancelled"], value["what"]) == (1, False, True, "Operation canceled."), value
def main(o):
    raise KeyboardInterrupt
mod.main = main
assert omasync("status") == (1, "", "Omasync: Canceled.\\n")
""")

    def test_a_commit_altered_by_a_hook_is_reported_in_every_mode(self):
        hook = self.repo / "hooks/post-commit"
        hook.parent.mkdir(exist_ok=True)
        hook.write_text(
            "#!/bin/sh\ntree=$(git rev-parse HEAD^{tree})\n"
            'git update-ref refs/heads/main "$(git commit-tree "$tree" -m Orphan)"\n'
        )
        hook.chmod(0o755)
        for mode in ((), ("--json",), ("--panel",)):
            with self.subTest(mode=mode):
                self.git("reset", "-q", self.initial)
                self.write(".config/foo", f"edit for {mode}\n")
                out, err = self.omasync(*mode, "checkpoint", "Message", code=1)
                if not mode:
                    self.assertEqual(out, "")
                    self.assertRegex(err, r"^Omasync: A Git hook altered commit [0-9a-f]{10} ")
                    continue
                value = json.loads(out)
                self.assertIn("nothing was pushed", value["failure"])
                if mode == ("--panel",):
                    self.assertEqual(value["what"], "Git hook altered the local commit.")
                    self.assertFalse(value["ok"])


class EditTests(CommandMixin, DotfilesCase):
    """The editor is always a stub, on a PATH without the real one."""

    def setUp(self):
        super().setUp()
        self.clean_path()
        self.opened = self.base / "opened"
        self.stub_bin(
            "omarchy",
            f'printf "%s\\n" "$*" > "{self.opened}.tmp"\nmv "{self.opened}.tmp" "{self.opened}"\n',
        )
        (self.base / "clean/mv").symlink_to(shutil.which("mv"))

    def assert_opens(self, name, target):
        self.opened.unlink(missing_ok=True)
        self.assertEqual(self.cli("edit", name), {"opened": str(target)})
        deadline = time.monotonic() + 10
        while not self.opened.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertEqual(self.opened.read_text(), f"launch editor {target}\n")

    def test_opens_files_and_configuration_layers(self):
        self.assert_opens(".config/foo", self.home / ".config/foo")
        self.assert_opens(str(self.home / ".config/foo"), self.home / ".config/foo")
        for name, path in (
            ("shared", "config.toml"),
            ("laptop", "profiles/laptop.toml"),
            ("local", "local.toml"),
        ):
            self.assert_opens(name, self.write(f".config/omasync/{path}", "version = 1\n"))

    def test_refuses_anything_else(self):
        (self.base / "outside").write_text("x")
        cases = {
            (): "Invalid home path",
            (".config/missing",): "Choose an existing file.",
            (".config",): "Choose an existing file.",
            ("shared",): "Choose an existing file.",
            ("../outside",): "Invalid home path",
        }
        for args, message in cases.items():
            with self.subTest(args=args):
                self.assertIn(message, self.failure("edit", *args))
        self.failure("edit", str(self.base / "outside"))
        self.assertFalse(self.opened.exists())
        (self.base / "stubs/omarchy").unlink()
        self.assertIn("omarchy", self.failure("edit", ".config/foo"))


class PasteTests(CommandMixin, SandboxCase):
    def setUp(self):
        super().setUp()
        self.clean_path()

    def clipboard(self, data, code=0):
        (self.base / "clip").write_bytes(data)
        self.stub_bin(
            "wl-paste", f'echo "$*" > "{self.base}/args"\ncat "{self.base}/clip"\nexit {code}\n'
        )

    def test_reads_the_clipboard_or_the_selection(self):
        self.clipboard("héllo 🚀".encode())
        self.assertEqual(self.cli("paste"), {"text": "héllo 🚀"})
        self.assertEqual((self.base / "args").read_text(), "--no-newline\n")
        self.assertEqual(self.cli("paste", "--primary"), {"text": "héllo 🚀"})
        self.assertEqual((self.base / "args").read_text(), "--no-newline --primary\n")
        out, _ = self.omasync("--json", "paste")
        out.encode("ascii")
        self.clipboard(b"")
        self.assertEqual(self.cli("paste"), {"text": ""})

    def test_limits_count_bytes_and_characters(self):
        self.clipboard(b"x" * 200)
        self.assertEqual(len(self.cli("paste")["text"]), 200)
        self.clipboard(b"x" * 201)
        self.assertEqual(self.failure("paste"), "Clipboard text exceeds field capacity.")
        self.assertEqual(len(self.cli("paste", "--max-chars", "201")["text"]), 201)
        self.clipboard("é".encode() * 1024)
        self.assertEqual(len(self.cli("paste", "--max-chars", "4096")["text"]), 1024)
        self.clipboard("é".encode() * 1024 + b"x")
        self.assertEqual(
            self.failure("paste", "--max-chars", "4096"), "Clipboard content exceeds paste byte limit."
        )
        for args in (("--max-bytes", "0"), ("--max-bytes", "16385")):
            self.assertEqual(self.failure("paste", *args), "Invalid max-bytes limit.")
        for args in (("--max-chars", "0"), ("--max-chars", "4097")):
            self.assertEqual(self.failure("paste", *args), "Invalid max-chars limit.")

    def test_refuses_text_that_could_mislead(self):
        for text in (
            "a\nb",
            "a\tb",
            "a\x00b",
            "a\x1b[31m",
            "a\x7f",
            "a\u0085",
            "a\u202eb",
            "a\u2066b",
            "\u200f",
        ):
            with self.subTest(text=text):
                self.clipboard(text.encode())
                self.assertEqual(
                    self.failure("paste"), "Clipboard contains unsupported control characters."
                )
        self.clipboard(b"ok\xff\xfe")
        self.assertEqual(self.failure("paste"), "Clipboard content is not valid UTF-8 text.")

    def test_missing_tool_and_empty_clipboard(self):
        self.assertEqual(self.failure("paste"), "wl-paste is unavailable.")
        self.clipboard(b"", code=1)
        self.assertEqual(self.failure("paste", "--primary"), "Clipboard is empty or unavailable.")


class TimerCommandTests(CommandMixin, SandboxCase):
    def setUp(self):
        super().setUp()
        self.clean_path()

    def test_terminal_status_shows_systemd_output(self):
        self.stub_bin("systemctl", 'echo "called: $*"\nexit 3\n')
        out, err = self.omasync("timer", "--terminal")
        self.assertEqual(
            out, "called: --user status --no-pager -n 15 omasync.service omasync.timer\n", err
        )
        # JSON output never shows the raw text, and here the stub's answer is unusable.
        self.assertEqual(self.cli("timer", "--terminal"), {"state": "unavailable"})

    def test_without_systemd(self):
        out, err = self.omasync("timer", "status", "--terminal")
        self.assertEqual((out, err), ("", "systemd user session is unavailable.\n"))
        self.assertEqual(self.cli("timer"), {"state": "unavailable"})
        self.assertEqual(self.failure("timer", "enable"), "systemd user session is unavailable.")

    def test_enable_reports_what_systemd_says(self):
        self.stub_bin("systemctl", 'echo "$2 $3 $4" >> calls\necho "Unit missing" >&2\nexit 1\n')
        self.assertEqual(self.failure("timer", "enable"), "Unit missing")
        self.assertEqual((self.home / "calls").read_text(), "enable --now omasync.timer\n")
        self.stub_bin("systemctl", "exit 1\n")
        self.assertEqual(self.failure("timer", "enable"), "Failed to enable omasync.timer.")


class DoctorTests(CommandMixin, DotfilesCase):
    def setUp(self):
        super().setUp()
        self.clean_path()
        self.fake_pacman()
        for name in ("gum", "hyprctl"):
            self.stub_bin(name, "exit 0\n")
        self.setup_remote()
        self.cli("push", "--yes")

    def findings(self, *args):
        return self.cli("doctor", *args)["findings"]

    def track(self, path, text="x\n"):
        target = self.write(path, text)
        self.git("add", "-f", "--", path)
        self.git("commit", "-qm", "Track " + path)
        return target

    def test_healthy_machine(self):
        self.assertEqual(
            self.cli("doctor"), {"findings": [], "profile": "shared", "repo": str(self.repo)}
        )
        self.assertEqual(self.omasync("doctor")[0], f"shared  {self.repo}\nNo issues found.\n")
        self.assertEqual(self.findings("--permissions"), [])

    def test_missing_programs(self):
        tools = self.base / "stubs"
        (tools / "gum").unlink()
        (tools / "hyprctl").unlink()
        self.assertEqual(self.findings(), ["Missing: gum", "Missing: hyprctl"])

    def test_unhealthy_package_database(self):
        database = self.base / "fake-pacman/sample.db"
        for data, problem in ((b"", "is empty"), (b"junk", "is corrupt"), (None, "is missing")):
            with self.subTest(problem=problem):
                database.unlink() if data is None else database.write_bytes(data)
                (finding,) = self.findings()
                self.assertIn(problem, finding)
                self.assertIn("Run omarchy-update", finding)

    def test_upstream_and_fetch_errors(self):
        self.git("branch", "--unset-upstream")
        self.assertEqual(self.findings(), ["No upstream tracking branch."])
        self.git("branch", "--set-upstream-to=origin/main")
        self.git("remote", "set-url", "origin", str(self.base / "missing"))
        self.failure("fetch")
        self.assertEqual(self.findings(), ["Check origin and Git authentication."])

    def test_conflicts(self):
        start = self.git("rev-parse", "HEAD").strip()
        self.write(".config/foo", "ours\n")
        self.cli("checkpoint", "Ours")
        self.git("branch", "theirs", start)
        tree = self.git("rev-parse", "theirs^{tree}").strip()
        self.git("read-tree", tree)
        self.write(".config/foo", "theirs\n")
        self.git("add", "--", ".config/foo")
        theirs = self.git("commit-tree", self.git("write-tree").strip(), "-p", start, "-m", "Theirs")
        self.git("reset", "--hard", "-q", "HEAD")
        self.git("merge", theirs.strip(), fail=True)
        self.assertEqual(self.findings(), ["Resolve Git conflicts."])

    def test_sensitive_paths_and_broken_links(self):
        self.track(".config/sample/credentials.json")
        link = self.home / ".config/link"
        link.symlink_to("foo")
        self.git("add", "--", ".config/link")
        self.git("commit", "-qm", "Link")
        sensitive = "Review sensitive tracked path: .config/sample/credentials.json"
        self.assertEqual(self.findings(), [sensitive])
        link.unlink()
        link.symlink_to("gone")
        self.assertCountEqual(self.findings(), ["Broken link: .config/link", sensitive])

    def test_private_permissions_are_listed_on_request(self):
        self.track(".config/private").chmod(0o600)
        self.assertEqual(self.findings(), [])
        (finding,) = self.findings("--permissions")
        self.assertIn("0600", finding)
        self.assertTrue(finding.endswith("\n  .config/private"), finding)

    def test_unmanaged_extras(self):
        self.write(
            ".config/omarchy/themes/sample/.git/config",
            '[remote "origin"]\n\turl = https://github.com/example/sample.git\n',
        )
        (finding,) = self.findings()
        self.assertIn("Unmanaged theme sample", finding)

    def test_invalid_configuration_fails(self):
        self.write(".config/omasync/config.toml", "[sample]\n")
        self.assertEqual(self.failure("doctor"), "Unknown section: sample")


class PromptTests(CommandMixin, DotfilesCase):
    """Answer the real prompts in a pseudoterminal. Every wait has a deadline."""

    QUESTION = "Restore selected files from HEAD? Local copies will be backed up. [y/N] "

    def setUp(self):
        super().setUp()
        self.clean_path()
        self.log = self.base / "log"
        self.log.write_text("")
        self.state = self.base / "state"
        self.state.mkdir()

    def desktop(self, config, repository=None):
        """Describe this machine with a stub of Omarchy that records each change."""
        self.fake_pacman(repository=repository)
        self.write(".config/omasync/config.toml", config)
        self.write(".config/omasync/local.toml", '[machine]\nprofile = "shared"\n')
        omarchy = self.base / "fake-pacman/omarchy"
        omarchy.write_text(f"""#!/bin/sh
case "$1 $2" in
"region "*) echo us ;;
"commands "*) echo '{{"commands": []}}' ;;
"version "*) echo 1.0 ;;
"pkg defaults") ;;
"pkg add") echo "add $3" >> "{self.log}"; [ ! -e "{self.state}/fail-$3" ] ;;
"default "*)
  if [ -n "$3" ]; then echo "$2=$3" >> "{self.log}"; echo "$3" > "{self.state}/$2"
  elif [ -e "{self.state}/$2" ]; then cat "{self.state}/$2"
  else echo "No $2 configured" >&2; exit 1; fi ;;
*) exit 1 ;;
esac
""")

    def done(self):
        return self.log.read_text().splitlines()

    def test_confirm(self):
        target = self.write(".config/foo", "edit\n")
        for reply in ("n\n", "\n", "maybe\n", "\x04"):
            with self.subTest(reply=reply):
                out = self.terminal("discard", ".config/foo", steps=[(self.QUESTION, reply)], code=1)
                self.assertIn("Omasync: ", out)
                self.assertEqual(target.read_text(), "edit\n")
        self.assertIn("Canceled. Review first", self.failure("discard", ".config/foo"))
        for reply in ("y\n", "YES\n"):
            with self.subTest(reply=reply):
                target.write_text("edit\n")
                out = self.terminal("discard", ".config/foo", steps=[(self.QUESTION, reply)])
                self.assertIn("discard: .config/foo", out)
                self.assertEqual(target.read_text(), "one\n")

    def test_json_never_asks_even_in_a_terminal(self):
        self.write(".config/foo", "edit\n")
        out = self.terminal("--json", "discard", ".config/foo", code=1)
        self.assertIn("Canceled. Review first", json.loads(out)["failure"])
        self.desktop('[defaults]\neditor = "sample"\n')
        out = self.terminal("--json", "apply", code=1)
        self.assertEqual(json.loads(out)["failure"], "Run interactive selection in a terminal.")

    def test_choose(self):
        self.desktop('[defaults]\nbrowser = "one"\neditor = "two"\nterminal = "three"\n')
        ask = "Select numbers separated by spaces, 'all', or Enter to cancel: "
        for reply, message in (
            ("\n", "Omasync: Canceled"),
            ("4\n", "Omasync: Invalid selection"),
            ("0\n", "Omasync: Invalid selection"),
            ("1 x\n", "Omasync: Invalid selection"),
            ("1 all\n", "Omasync: Invalid selection"),
            ("\x04", "Omasync: "),
        ):
            with self.subTest(reply=reply):
                self.assertIn(message, self.terminal("apply", steps=[(ask, reply)], code=1))
                self.assertEqual(self.done(), [])
        out = self.terminal(
            "apply", steps=[(ask, "3 1\n"), ("Set browser", "y\n"), ("Set terminal", "y\n")]
        )
        self.assertIn("2 default 'editor' 'two'", out)
        self.assertEqual(self.done(), ["browser=one", "terminal=three"])
        # Only what is still missing is offered, and declining one change stops there.
        out = self.terminal("apply", steps=[(ask, "all\n"), ("Set editor to two [y/N] ", "n\n")], code=1)
        self.assertNotIn("browser", out)
        self.terminal("apply", steps=[(ask, "all\n"), ("Set editor to two [y/N] ", "y\n")])
        self.assertEqual(self.done()[2:], ["editor=two"])
        self.assertEqual(self.omasync("plan")[0], "Nothing to apply.\n")

    def test_failed_installs_offer_a_way_on(self):
        ask = "Select numbers separated by spaces"
        retry = "one: [s]kip once, [i]gnore on this machine, [r]etry, or [q]uit: "
        begin = [(ask, "all\n"), ("omarchy pkg add one", "y\n")]
        two = ("omarchy pkg add two", "y\n")
        again = ("omarchy pkg add one", "y\n")
        config = '[apps]\ninstall = ["one", "two"]\n'
        local = self.home / ".config/omasync/local.toml"
        for name, steps, code, log in (
            ("skip", [(retry, "what\n"), (retry, "s\n"), two], 0, ["add one", "add two"]),
            ("ignore", [(retry, "ignore\n"), two], 0, ["add one", "add two"]),
            ("retry", [(retry, "R\n"), again, (retry, "skip\n"), two], 0, ["add one"] * 2 + ["add two"]),
            ("quit", [(retry, "q\n")], 1, ["add one"]),
            ("blank", [(retry, "\n")], 1, ["add one"]),
        ):
            with self.subTest(name=name):
                self.desktop(config, {"one": "one", "two": "two"})
                (self.state / "fail-one").touch()
                self.log.write_text("")
                out = self.terminal("apply", steps=[*begin, *steps], code=code)
                self.assertEqual(self.done(), log)
                self.assertIn("Could not install one", out)
                saved = tomllib.loads(local.read_text())
                self.assertEqual(saved.get("apps"), {"ignore": ["one"]} if name == "ignore" else None)
                if code:
                    self.assertIn("Run omasync apply to review remaining changes.", out)
                else:
                    self.assertIn('"skipped": [\n    "one"\n  ]', out)

    def test_profile_use_switches_after_applying(self):
        self.desktop("version = 1\n")
        self.write(".config/omasync/profiles/laptop.toml", '[defaults]\neditor = "sample"\n')
        self.assertEqual(
            [r["name"] for r in self.cli("profile", "use", "laptop", "--dry-run")], ["editor"]
        )
        self.assertEqual(self.cli("profile")["active"], "shared")
        ask = "Select numbers separated by spaces"
        self.terminal("profile", "use", "laptop", steps=[(ask, "\n")], code=1)
        self.assertEqual(
            self.cli("profile", "list"), {"active": "shared", "profiles": ["shared", "laptop"]}
        )
        self.assertEqual(
            self.cli("profile", "use", "laptop", "--yes"), {"profile": "laptop", "applied": 1}
        )
        self.assertEqual(self.done(), ["editor=sample"])
        self.assertEqual(self.cli("profile")["active"], "laptop")
        self.assertEqual(self.failure("profile", "use", "missing", "--yes"), "Unknown profile: missing")
        self.failure("profile", "use")

    def test_setup_runs_from_the_command_line(self):
        self.desktop("version = 1\n")
        (self.home / ".config/omasync/local.toml").unlink()
        self.stub_bin("gum", "echo laptop\n")
        self.assertIn("Canceled. Review first", self.failure("setup"))
        self.assertFalse((self.home / ".config/omasync/local.toml").exists())
        out = self.terminal(
            "setup",
            steps=[
                (f"Adopt existing repository {self.repo}? [y/N] ", "y\n"),
                ("two-minute status timer", "n\n"),
                ("~/.secrets.env? [y/N] ", "n\n"),
                ("Bash tab completion", "n\n"),
            ],
        )
        self.assertIn('"profile": "laptop"', out)
        self.assertEqual(self.cli("profile")["active"], "laptop")
        self.assertFalse((self.home / ".secrets.env").exists())
        self.assertFalse((self.home / ".local/bin/omasync").exists())
        self.assertTrue((self.home / ".config/omasync/omarchy-baseline.json").is_file())

    def test_terminal_flag_waits_before_closing(self):
        close = "\nPress Enter to close. "
        for reply in ("\n", "\x04"):
            with self.subTest(reply=reply):
                out = self.terminal("--terminal", "status", steps=[(close, reply)])
                self.assertIn("No tracked changes.", out)
        out = self.terminal("--terminal", "edit", "missing", steps=[(close, "\n")], code=1)
        self.assertIn("Omasync: Choose an existing file.", out)
        self.assertNotIn("Press Enter", self.terminal("--terminal", "--json", "status"))
        self.assertNotIn("Press Enter", self.omasync("--terminal", "status")[0])


class OutputTests(unittest.TestCase):
    """What a person reads, for results that are slow or unsafe to produce for real."""

    @classmethod
    def setUpClass(cls):
        cls.mod = load_cli_module()

    def show(self, value, preview=False):
        return self.mod.show(value, preview=preview)

    def test_status(self):
        status = {
            "branch": "main",
            "ready": True,
            "upstream": "origin/main",
            "ahead": 2,
            "behind": 1,
            "profile": "laptop",
            "files": [],
            "error": "",
        }
        self.assertEqual(self.show({"ready": False, "branch": ""}), "Run omasync setup.")
        self.assertEqual(self.show(status), "main → origin/main   ↑2 ↓1   laptop\nNo tracked changes.")
        status |= {
            "upstream": "",
            "error": "Check origin.",
            "files": [
                {"code": " M", "name": ".config/foo"},
                {"code": "A ", "name": ".config/key", "protected": True},
            ],
        }
        self.assertEqual(
            self.show(status),
            "main → no upstream   ↑2 ↓1   laptop\n M  .config/foo\nA   .config/key  (protected)\nCheck origin.",
        )

    def test_lists(self):
        self.assertEqual(self.show([]), "No entries.")
        self.assertEqual(self.show(["one", "two"]), "one\ntwo")
        rows = [{"id": "a" * 40, "time": 1, "name": "Message"}]
        self.assertEqual(self.show(rows), "a" * 10 + "  Message")
        self.assertEqual(self.show("bad\x1b[31m\u202e"), "bad?[31m?")

    def test_defaults(self):
        def row(name, state, current="sample", saved="", scope=""):
            return {"name": name, "state": state, "current": current, "saved": saved, "scope": scope}

        rows = [
            row("agent", "unset", ""),
            row("browser", "unknown", ""),
            row("dictation", "unsupported"),
            row("editor", "changed", saved="other", scope="laptop"),
            row("terminal", "saved", saved="sample", scope="shared"),
            row("files", "unsaved"),
        ]
        expected = [
            "agent: — (not set)",
            "browser: — (could not be read)",
            "dictation: sample (cannot be saved by name)",
            "editor: sample (laptop has other)",
            "terminal: sample (saved in shared)",
            "files: sample (not saved)",
        ]
        self.assertEqual(self.show({"defaults": rows}).splitlines(), expected)
        self.assertEqual(self.show({"saved": [], "defaults": rows}).splitlines(), expected)

    def test_app_rows(self):
        row = {
            "name": "sample-bin",
            "display_name": "Sample",
            "installed": True,
            "desired": "install",
            "preference_scope": "laptop",
            "category_path": ["editor", "gui"],
            "source": "aur",
        }
        self.assertEqual(
            self.show([row]).split(),
            [
                "Sample",
                "[sample-bin]",
                "Installed",
                "editor/gui",
                "aur",
                "Keep",
                "installed",
                "(laptop)",
            ],
        )
        row = {"name": "launcher:Maps", "installed": False, "desired": "remove", "category": "Launcher"}
        self.assertEqual(self.show([row]).split(), ["launcher:Maps", "Absent", "Keep", "removed"])

    def test_plugin_and_theme_rows(self):
        plugin = {
            "app_type": "plugin",
            "name": "plugin:sample",
            "display_name": "Sample",
            "extra_id": "example.sample",
            "installed": True,
            "desired": "install",
            "preference_scope": "shared",
            "url": "https://github.com/example/sample",
            "pin": "a" * 40,
            "linked": True,
            "change": "moved",
        }
        theme = {
            "app_type": "theme",
            "name": "theme:dusk",
            "extra_id": "dusk",
            "installed": False,
            "desired": "",
            "unmanaged": True,
            "active_theme": True,
        }
        first, second, third = self.show([plugin, theme, {**theme, "desired": "skip"}]).splitlines()
        self.assertEqual(
            first.split(),
            "plugin Sample Installed Keep installed (shared) https://github.com/example/sample "
            f"folder=example.sample @{'a' * 12} linked moved".split(),
        )
        self.assertEqual(
            second.split(), ["theme", "dusk", "Absent", "Unmanaged", "(unsupported", "remote)", "active"]
        )
        self.assertIn(" Skip ", third)
        self.assertNotIn("Unmanaged", third)

    def test_results(self):
        cases = (
            ({"action": "stage", "files": ["a", "b"]}, "stage: a, b"),
            ({"action": "install", "name": "sample"}, "install: sample"),
            (
                {"action": "install", "name": "x", "url": "https://x.example"},
                "install: x (https://x.example)",
            ),
            ({"removed": True, "kind": "theme", "name": "dusk"}, "removed: theme dusk"),
            ({"preference": "skip", "name": "x", "scope": "local"}, "skip: x (local)"),
            ({"message": "Remove it by hand.", "removable": False}, "Remove it by hand."),
            ({"findings": [], "profile": "shared", "repo": "/r"}, "shared  /r\nNo issues found."),
            ({"findings": ["One."], "profile": "shared"}, "shared\nOne."),
            ({"checks": "1h"}, '{\n  "checks": "1h"\n}'),
        )
        for value, text in cases:
            with self.subTest(value=value):
                self.assertEqual(self.show(value), text)

    def test_adopt_results(self):
        self.assertEqual(self.show({"action": "adopt"}), "No changes saved.")
        value = {
            "action": "adopt",
            "adopted": [
                {"name": "one", "preference": "install", "scope": "shared"},
                {"name": "two"},
                "three",
            ],
            "skipped": [{"name": "four", "scope": "local"}, {"name": "five"}, "six"],
            "unsupported": [{"value": "No origin."}, "seven"],
            "note": "Done.",
        }
        self.assertEqual(
            self.show(value).splitlines(),
            [
                "adopt: one -> install (shared)",
                "adopt: two -> install",
                "adopt: three",
                "skip: four (local)",
                "skip: five",
                "skip: six",
                "Note: No origin.",
                "Note: seven",
                "Done.",
            ],
        )

    def test_setup_preview(self):
        cleanup = {"status": "ready", "would_run": True, "warnings": ["Removes things."]}
        value = {"remove_preinstalls": cleanup, "note": "No files changed."}
        self.assertEqual(
            self.show(value, preview=True),
            "Setup preview\nPreinstall removal: ready\nRemoves things.\nNo files changed.",
        )
        cleanup |= {"status": "disabled", "would_run": False}
        self.assertNotIn("Removes", self.show(value, preview=True))

    def test_git_previews(self):
        files, oid = [".config/foo"], "a" * 40
        up, push = {"upstream": "origin/main"}, {"action": "push", "branch": "main"}
        listed = "\n  .config/foo"
        cases = (
            ({"action": "noop", "status": up}, "Already up to date with origin/main."),
            ({"action": "noop"}, "Already up to date with origin."),
            ({**push, "ahead": 0, **up}, "Already up to date with origin/main."),
            ({**push, "ahead": 3, **up}, "Push 3 commit(s) on main to origin/main."),
            (
                {**push, "ahead": 3, "dest_absent": True},
                "Publish main to origin (3 commit(s); remote branch absent).",
            ),
            (
                {"action": "pull", "branch": "main", "oid": oid, "files": files},
                f"Fast-forward main to {'a' * 10}:{listed}",
            ),
            ({"action": "restore", "oid": oid, "files": files}, f"Restore from {'a' * 10}:{listed}"),
            ({"action": "commit", "branch": "main", "files": files}, f"Preview commit on main:{listed}"),
            (
                {"action": "sync", "resolved_action": "push", "branch": "main"},
                "Preview sync (push) on main:",
            ),
            (
                {
                    "action": "discard",
                    "files": files,
                    "notes": ["N."],
                    "warnings": ["W.", "Warning: X."],
                },
                f"Preview discard:{listed}\nNote: N.\nWarning: W.\nWarning: X.",
            ),
        )
        for value, text in cases:
            with self.subTest(value=value):
                self.assertEqual(self.show(value, preview=True), text)

    def test_plugin_and_theme_previews(self):
        url = "https://github.com/example/dusk"
        cases = (
            (
                {"action": "theme-install", "name": "dusk", "url": url, "pin": "abc", "slug": "dusk"},
                f"Preview theme-install: dusk\n  {url}\n  Pin: abc\n  Folder: dusk",
            ),
            ({"action": "plugin-install", "name": "x"}, "Preview plugin-install: x"),
            (
                {
                    "action": "theme-adopt",
                    "scope": "shared",
                    "candidates": [{"extra_id": "dusk", "url": url}],
                },
                f"Preview theme-adopt for shared:\n  dusk  {url}",
            ),
            (
                {"action": "plugin-adopt", "unsupported": [{"value": "No origin."}]},
                "Preview plugin-adopt:\n  No adoptable items.\nNote: No origin.",
            ),
            (
                {"action": "theme-remember", "name": url, "preference": "skip", "scope": "local"},
                f"Preview theme-remember: {url} -> skip (local)",
            ),
        )
        for value, text in cases:
            with self.subTest(value=value):
                self.assertEqual(self.show(value, preview=True), text)
        for kind in ("plugin", "theme"):
            for verb in ("keep", "skip", "forget"):
                value = {"action": f"{kind}-{verb}", "name": url, "scope": "laptop"}
                self.assertEqual(
                    self.show(value, preview=True), f"Preview {kind}-{verb}: {url}\n  Scope: laptop"
                )

    def test_launcher_previews(self):
        icons = {"removed_icons": ["a.png"], "replaced_icons": ["b.png"]}
        value = {
            "action": "launcher-remember",
            "name": "Docs",
            "preference": "install",
            "scope": "shared",
            "icon_mode": "theme",
            "icon_name": "docs",
            "launch_target": "https://docs.example",
            "icon": "docs.png",
            **icons,
        }
        ends = ["  Deletes icon: ~/a.png", "  Replaces icon: ~/b.png"]
        self.assertEqual(
            self.show(value, preview=True).splitlines(),
            [
                "Preview launcher-remember: Docs -> install (shared)",
                "  Icon: theme",
                "  Theme icon: docs",
                "  Opens: https://docs.example",
                "  Uses icon: docs.png",
                *ends,
            ],
        )
        command = ["omarchy", "webapp", "install", "Docs", "https://docs.example/a?token=x"]
        value = {"action": "launcher-install", "name": "Docs", "command": command, **icons}
        self.assertEqual(
            self.show(value, preview=True).splitlines(),
            ["Preview install launcher: Docs", "  Opens: https://docs.example/a", *ends],
        )
        value = {"action": "launcher-remove", "name": "Docs", "removed_icons": ["a.png"]}
        self.assertEqual(
            self.show(value, preview=True), "Preview remove launcher: Docs\n  Deletes icon: ~/a.png"
        )

    def test_plan_note_names_the_command_to_run(self):
        note = self.mod._plan_note
        change = {"kind": "install", "name": "sample"}
        advice = {"kind": "plugin-unmanaged", "advisory": True}
        self.assertEqual(note([], []), "Nothing to apply.")
        self.assertEqual(note([advice, {"kind": "plugin-drift"}], []), "")
        self.assertIn("Run omasync apply to review", note([advice, change], []))
        self.assertIn("Run omasync profile use laptop to review", note([change], ["laptop"]))


if __name__ == "__main__":
    unittest.main()

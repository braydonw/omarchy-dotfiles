"""All writes and Git operations stay inside a disposable HOME."""

import base64
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "bin/omasync"
DISPLAY_ENV_DROP = (
    "WAYLAND_DISPLAY",
    "WAYLAND_SOCKET",
    "DISPLAY",
    "XAUTHORITY",
    "HYPRLAND_INSTANCE_SIGNATURE",
    "DBUS_SESSION_BUS_ADDRESS",
    "DBUS_SESSION_BUS_PID",
    "XDG_RUNTIME_DIR",
)
HEADLESS_QT_ENV_DROP = (
    *DISPLAY_ENV_DROP,
    "QT_QPA_PLATFORMTHEME",
    "QT_STYLE_OVERRIDE",
    "QT_IM_MODULE",
    "OMARCHY_LANGUAGE_FILE",
)

# Prepended to subprocess snippets. A wall-clock limit fails on a busy machine, so compare CPU time as the
# input grows instead: 4x the input takes about 4x as long when linear and 16x when quadratic. Each ratio
# comes from back-to-back runs, and the median ignores the few that a change in load lands on.
ASSERT_LINEAR = """
import statistics, time
def assert_linear(work, make_input, size):
    def cost(data):
        start = time.process_time()
        work(data)
        return time.process_time() - start
    small, large = make_input(size), make_input(size * 4)
    pairs = [(cost(small), cost(large)) for _ in range(5)]
    assert all(before > 0 for before, _ in pairs), "The input is too small to time"
    ratio = statistics.median(after / before for before, after in pairs)
    assert ratio < 8, f"4x the input took {ratio:.1f}x the CPU time"
"""


def isolated_env(home, runtime_dir=None, base_env=None, *, git=True, extra=None):
    """Build a test environment isolated from live display, D-Bus, runtime sockets, and ambient Git vars."""
    source = os.environ if base_env is None else base_env
    env = {k: v for k, v in source.items() if k not in DISPLAY_ENV_DROP and not k.startswith("GIT_")}
    home_path = Path(home)
    runtime_path = Path(runtime_dir) if runtime_dir is not None else home_path / ".runtime"
    if runtime_path.is_symlink():
        raise ValueError(f"runtime_dir must not be a symlink: {runtime_path}")
    runtime_path.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(runtime_path, 0o700)
    env["HOME"] = str(home_path)
    env["XDG_CONFIG_HOME"] = str(home_path / ".config")
    env["XDG_DATA_HOME"] = str(home_path / ".local/share")
    env["XDG_STATE_HOME"] = str(home_path / ".local/state")
    env["XDG_CACHE_HOME"] = str(home_path / ".cache")
    env["XDG_RUNTIME_DIR"] = str(runtime_path)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    if git:
        env["GIT_CONFIG_NOSYSTEM"] = "1"
        env["GIT_CONFIG_GLOBAL"] = os.devnull
        env["GIT_AUTHOR_NAME"] = "Test"
        env["GIT_AUTHOR_EMAIL"] = "test@example.invalid"
        env["GIT_COMMITTER_NAME"] = "Test"
        env["GIT_COMMITTER_EMAIL"] = "test@example.invalid"
    if extra:
        env.update(extra)
    return env


def headless_qt_env(home=None, runtime_dir=None, base_env=None):
    """Build an offscreen Qt/Quickshell environment with no live compositor or D-Bus access."""
    source = os.environ if base_env is None else base_env
    env = {k: v for k, v in source.items() if k not in HEADLESS_QT_ENV_DROP and not k.startswith("GIT_")}
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["QT_QUICK_BACKEND"] = "software"
    if home is not None:
        home_path = Path(home)
        env["HOME"] = str(home_path)
        env["XDG_CONFIG_HOME"] = str(home_path / ".config")
        env["XDG_DATA_HOME"] = str(home_path / ".local/share")
        env["XDG_STATE_HOME"] = str(home_path / ".local/state")
        env["XDG_CACHE_HOME"] = str(home_path / ".cache")
    if runtime_dir is not None:
        env["XDG_RUNTIME_DIR"] = str(runtime_dir)
    else:
        env.pop("XDG_RUNTIME_DIR", None)
    return env


class Omasync(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.home = self.base / "home"
        self.home.mkdir()
        self.repo = self.home / ".dotfiles"
        self.env = isolated_env(self.home, runtime_dir=self.base / "runtime")
        self.cmd("git", "init", "--bare", "-b", "main", self.repo)
        self.cmd("git", "--git-dir", self.repo, "config", "--local", "user.name", "Test")
        self.cmd(
            "git", "--git-dir", self.repo, "config", "--local", "user.email", "test@example.invalid"
        )
        self.write(".config/foo", "one\n")
        self.cli("add", ".config/foo")
        self.initial = self.cli("checkpoint", "First")["id"]

    def cmd(self, *cmd, fail=False):
        p = subprocess.run(
            cmd,
            check=False,
            cwd=self.base,
            env=self.env,
            stdin=subprocess.DEVNULL,
            text=True,
            capture_output=True,
            timeout=20,
        )
        self.assertEqual(bool(p.returncode), fail, p.stdout + p.stderr)
        return p.stdout

    def fake_pacman(self, installed=None, repository=None, defaults=(), explicit=None):
        """Put a pacman on PATH that maps names to the installed or repository package with them."""
        tools = self.base / "fake-pacman"
        tools.mkdir(exist_ok=True)
        pacman = tools / "pacman"
        pacman.write_text(f"""#!{sys.executable}
import sys
installed, repository = {installed or {}!r}, {repository or {}!r}
explicit = {explicit!r}
flag, key = sys.argv[1], sys.argv[-1]
packages = sorted(set(installed.values()))
explicit_pkgs = packages if explicit is None else sorted(set(explicit))
if flag == "-Qq":
    args = sys.argv[3:] if sys.argv[2:3] == ["--"] else sys.argv[2:]
    missing = False
    for arg in args:
        if arg in installed:
            print(installed[arg])
        else:
            missing = True
    if missing:
        sys.exit(1)
elif flag == "-Q":
    print(*(f"{{x}} 1.0" for x in packages), sep="\\n")
elif flag in ("-Qqe", "-Qqn"):
    print(*explicit_pkgs, sep="\\n")
elif flag == "-T":
    print(*(x for x in sys.argv[2:] if x not in installed), sep="\\n")
    sys.exit(127)
elif flag == "-Slq":
    print(*(k for k, v in repository.items() if k == v), sep="\\n")
elif flag == "-Si" and repository.get(key) == key:
    print("Name : " + key)
elif flag == "-Sddp" and key in repository:
    print(repository[key] if isinstance(repository[key], str) else repository[key][0])
elif flag == "-Ssq":
    found = repository.get(key.strip("^$").replace("\\\\", ""), [])
    print(*([found] if isinstance(found, str) else found), sep="\\n")
elif flag == "-Si":
    sys.exit(f"error: package '{{key}}' was not found")
elif flag == "-Sddp":
    sys.exit(f"error: target not found: {{key}}")
else:
    sys.exit(1)
""")
        pacman.chmod(0o755)
        # Omasync checks the databases of the configured repositories, which this machine may not have.
        # An absolute repository name points that check at a healthy database made here.
        database = tools / "sample.db"
        record = self.base / "desc"
        record.write_text("%NAME%\nsample\n")
        with tarfile.open(database, "w:gz") as archive:
            archive.add(record, "sample-1.0-1/desc")
        conf = tools / "pacman-conf"
        conf.write_text(f"#!/bin/sh\necho '{database.with_suffix('')}'\n")
        conf.chmod(0o755)
        omarchy = tools / "omarchy"
        omarchy.write_text(
            '#!/bin/sh\ncase "$1" in\nregion) echo us ;;\ncommands) echo \'{"commands": []}\' ;;\n'
            f"pkg) printf '%s\\n' {' '.join(defaults)} ;;\nesac\n"
        )
        omarchy.chmod(0o755)
        # The inventory also reads Omarchy's package list, so use an empty copy of Omarchy.
        stock = self.base / "fake-omarchy"
        (stock / "install").mkdir(parents=True, exist_ok=True)
        (stock / "install/omarchy-base.packages").write_text("")
        self.env["OMARCHY_PATH"] = str(stock)
        if not self.env["PATH"].startswith(str(tools)):
            self.env["PATH"] = f"{tools}:{self.env['PATH']}"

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
        self.assertEqual(self.cli("history")[0]["name"], "<img src='bad'>")
        preview = self.cli("restore", self.initial, "--dry-run")
        self.assertEqual(preview["action"], "restore")
        self.assertEqual(preview["oid"], self.initial)
        self.assertEqual(preview["files"], [".config/foo"])
        self.assertEqual(len(preview["review_token"]), 64)
        self.assertEqual(f.read_text(), "two")
        self.cli("restore", self.initial, "--yes")
        self.assertEqual(f.read_text(), "one\n")
        self.assertEqual(len(self.cli("history")), 3)
        self.assertEqual(len(self.cli("tracked")), 1)
        self.assertEqual(self.cli("status")["files"], [])
        f.write_text("uncommitted")
        self.cli("restore", self.initial, "--dry-run", fail=True)
        self.cli("restore", self.initial, "--yes", fail=True)
        self.assertEqual(f.read_text(), "uncommitted")

    def test_checkpoint_selection_preserves_index(self):
        self.write(".config/foo", "updated")
        self.write("also", "not in this commit")
        self.cli("add", "also")
        result = self.cli("checkpoint-files", "--", "", ".config/foo")
        self.assertEqual(result["name"], "Update .config/foo")
        self.assertEqual(self.cli("status")["files"], [{"name": "also", "code": "A "}])
        self.assertNotIn("also", self.cli("compare", self.initial))
        self.cli("checkpoint-files", "--", "Track the extra file", "also")
        self.cli("untrack", "also")
        self.cli("checkpoint-files", "--", "Untrack", "also")
        self.assertTrue((self.home / "also").exists())
        self.assertEqual(self.cli("status")["files"], [])
        self.assertEqual(len(self.cli("tracked")), 1)

    def _setup_same_second_edit(self, rel_path, committed_text, edited_text):
        """Commit a file, rewrite it with the same size in the same second, then cross to the next second."""
        self.assertEqual(len(committed_text.encode()), len(edited_text.encode()))
        target = self.home / rel_path
        target.parent.mkdir(exist_ok=True, parents=True)
        index_path = self.repo / "index"
        for _ in range(10):
            while (time.time() % 1.0) > 0.65:
                time.sleep(0.02)
            target.write_text(committed_text)
            committed_st = os.lstat(target)
            self.cmd("git", "--git-dir", self.repo, "--work-tree", self.home, "add", "--", rel_path)
            self.cmd(
                "git",
                "--git-dir",
                self.repo,
                "--work-tree",
                self.home,
                "commit",
                "--allow-empty",
                "-m",
                f"Set {rel_path}",
            )
            with open(target, "w") as handle:
                handle.write(edited_text)
            idx_st = os.lstat(index_path)
            edited_st = os.lstat(target)
            if int(committed_st.st_mtime) == int(idx_st.st_mtime) == int(edited_st.st_mtime):
                idx_sec = int(idx_st.st_mtime)
                while int(time.time()) <= idx_sec:
                    time.sleep(0.02)
                return idx_st
        self.fail("Could not land commit and edit in the same second")

    def test_same_second_edit_detected_by_previews_and_checkpoints(self):
        idx_st = self._setup_same_second_edit(".config/foo", "remote\n", "edited\n")
        # Confirm the racy-git precondition: a plain copy without mtime misses the edit.
        plain_copy = self.base / "plain-index"
        plain_copy.write_bytes((self.repo / "index").read_bytes())
        plain_env = {**self.env, "GIT_INDEX_FILE": str(plain_copy), "GIT_OPTIONAL_LOCKS": "0"}
        plain_status = subprocess.run(
            [
                "git",
                "--git-dir",
                self.repo,
                "--work-tree",
                self.home,
                "status",
                "--porcelain=v1",
                "-uno",
            ],
            env=plain_env,
            text=True,
            capture_output=True,
            check=True,
        ).stdout
        if plain_status:
            self.skipTest("Git compares subsecond index timestamps on this build")

        # Status, checkpoint previews, file-action previews, grouped suggestions, and checkpoint all see it.
        self.assertEqual(self.cli("status")["files"], [{"name": ".config/foo", "code": " M"}])
        cp_preview = self.cli("checkpoint", "--dry-run")
        self.assertEqual(cp_preview["files"], [".config/foo"])
        files_preview = self.cli("checkpoint-files", "--dry-run", "--", "", ".config/foo")
        self.assertEqual(files_preview["files"], [".config/foo"])
        discard_preview = self.cli("discard", "--dry-run", ".config/foo")
        self.assertEqual(discard_preview["files"], [".config/foo"])
        self.py(f"""
import os, tempfile
from pathlib import Path
import repository
repo = repository.Repo()
with tempfile.TemporaryDirectory(dir=repo.path) as tmp:
    copied = Path(tmp) / "index"
    repo._copy_real_index(copied)
    assert os.lstat(copied).st_mtime_ns == {idx_st.st_mtime_ns}
grouped = repo.group_candidates([".config/foo"])
assert [c["path"] for c in grouped["candidates"]] == [".config/foo"], grouped
""")
        self.cli("checkpoint", "Same second edit")
        self.assertEqual(self.cli("status")["files"], [])
        committed = self.cmd("git", "--git-dir", self.repo, "show", "HEAD:.config/foo")
        self.assertEqual(committed, "edited\n")

    def test_atomic_index_update_preserves_same_second_edit_on_other_file(self):
        self.write(".config/other", "alpha\n")
        self.cli("add", ".config/other")
        self.cli("checkpoint", "Track other")
        self._setup_same_second_edit(".config/foo", "remote\n", "edited\n")

        # Staging or checkpointing an unrelated file must not drop the racy edit on .config/foo.
        self.write(".config/other", "beta-updated\n")
        self.cli("stage", ".config/other")
        self.assertEqual(
            self.cli("status")["files"],
            [{"name": ".config/foo", "code": " M"}, {"name": ".config/other", "code": "M "}],
        )
        self.cli("checkpoint-files", "--", "Update other", ".config/other")
        self.assertEqual(self.cli("status")["files"], [{"name": ".config/foo", "code": " M"}])
        self.assertEqual(self.cli("checkpoint", "--dry-run")["files"], [".config/foo"])
        self.cli("checkpoint", "Keep foo edit")
        self.assertEqual(
            self.cmd("git", "--git-dir", self.repo, "show", "HEAD:.config/foo"),
            "edited\n",
        )

    def test_index_helpers_reject_symlink_and_fifo_index(self):
        self.py("""
import os, tempfile
from pathlib import Path
import repository
repo = repository.Repo()
index_path = repo.path / "index"
orig_sha = repo.index_sha256()
real_copy = repo.path / "real-index-backup"
real_copy.write_bytes(index_path.read_bytes())

def expect_unsafe(fn, label):
    try:
        fn()
    except ValueError as exc:
        assert "Unsafe Git index" in str(exc), f"{label}: {exc}"
    else:
        raise AssertionError(f"expected Unsafe Git index for {label}")

with tempfile.TemporaryDirectory(dir=repo.path) as tmp:
    tmp_dir = Path(tmp)
    tmp_index = tmp_dir / "index"
    bad_link = tmp_dir / "bad-link"
    bad_link.symlink_to(real_copy)
    bad_fifo = tmp_dir / "bad-fifo"
    os.mkfifo(bad_fifo)

    # Non-regular new_index_path passed to replace_real_index_if_unchanged must be rejected.
    expect_unsafe(
        lambda: repo.replace_real_index_if_unchanged(bad_link, expected_sha256=orig_sha),
        "replace symlink source",
    )
    expect_unsafe(
        lambda: repo.replace_real_index_if_unchanged(bad_fifo, expected_sha256=orig_sha),
        "replace fifo source",
    )

    # Symlinked and FIFO live index must be rejected by every live-index helper without blocking.
    for kind, make_bad in (
        ("symlink", lambda: index_path.symlink_to(real_copy)),
        ("fifo", lambda: os.mkfifo(index_path)),
    ):
        index_path.unlink()
        make_bad()
        try:
            expect_unsafe(lambda: repo._copy_real_index(tmp_index), f"_copy_real_index {kind}")
            expect_unsafe(repo.index_sha256, f"index_sha256 {kind}")
            expect_unsafe(
                lambda: repo.replace_real_index_if_unchanged(real_copy, expected_sha256=orig_sha),
                f"replace_real_index_if_unchanged {kind}",
            )
        finally:
            index_path.unlink()
            real_copy.replace(index_path)
            real_copy.write_bytes(index_path.read_bytes())
real_copy.unlink()
""")

    def test_selection_rejects_partial_and_untracked(self):
        self.write(".config/foo", "version 2")
        self.cli("stage", ".config/foo")
        self.write(".config/foo", "version 3")
        self.write("new", "other")
        for args in ([".config/foo"], ["new"], []):
            self.cli("checkpoint-files", "--", "invalid", *args, fail=True)
        self.assertEqual(self.cli("history")[0]["name"], "First")
        self.assertEqual(self.cli("status")["files"][0]["code"], "MM")

    def test_rename_and_delete_selection(self):
        self.write(".config/hypr/input.lua", "input")
        self.cli("add", ".config/hypr/input.lua")
        self.assertEqual(self.cli("checkpoint")["name"], "Update Hyprland configuration")
        (self.home / ".config/foo").rename(self.home / ".config/new")
        self.cli("stage", ".config/foo", ".config/new")
        (self.home / ".config/hypr/input.lua").unlink()
        self.cli("checkpoint-files", "--", "Rename", ".config/new")
        self.assertEqual(self.cli("status")["files"], [{"name": ".config/hypr/input.lua", "code": " D"}])
        self.cli("checkpoint-files", "--", "", ".config/hypr/input.lua")
        self.assertEqual(self.cli("tracked"), [{"name": ".config/new", "code": "tracked"}])

    def test_free_model_isolation_and_response(self):
        self.py("""
import json, suggestion as s
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
def run(*cmd, **options):
    assert cmd[cmd.index("--model")+1] == "opencode/deepseek-v4.1-flash-free"
    assert "--standalone" in cmd and "--archived" in cmd
    assert cmd[-1] == s.PROMPT
    assert options["data"] == b"<<< BEGIN UNTRUSTED DIFF\\n+test\\n<<< END UNTRUSTED DIFF\\n"
    assert "+test" not in cmd
    assert set(options["env"]) == {"PATH","HOME","LANG"}
    assert options.get("replace_env") is True
    config = Path(cmd[cmd.index("/tmp/home/.config/opencode/opencode.json")-1])
    settings = json.loads(config.read_text())
    assert settings["policies"] == [{"action":"tool.use", "resource":"*", "effect":"deny"}]
    agent = settings["agents"]["subject"]
    assert agent == {"mode":"primary", "steps":1, "system":s.SYSTEM}
    return SimpleNamespace(returncode=rc, stdout=stdout, stderr=b"")
with patch.object(s,"models",return_value={s.MODEL:"Free"}), patch.object(Path,"is_file",return_value=True):
    s.run = run
    rc = 0
    for text, expected in [
        ("Use dark theme", "Use dark theme"),
        ("```\\nUse dark theme\\n```", "Use dark theme"),
        ("```gitcommit\\nUse dark theme\\n\\nExplain why.\\n```", "Use dark theme"),
        ("Use dark theme\\n\\nExtra body line.", "Use dark theme"),
        ("Update token handling", "Update token handling"),
        ('"Update users\\' defaults"', "Update users' defaults"),
    ]:
        stdout = (chr(10) + json.dumps({"type":"text","part":{"text":text}}) + chr(10)).encode()
        assert s.generate("+test") == expected

    stdout = json.dumps({"type":"error","error":{"type":"provider.free-limit","status":429,"retryAfterMs":61000}}).encode()
    try: s.generate("+test")
    except ValueError as e: assert "Retry in 2 min." in str(e)
    else: raise AssertionError("expected rate limit")

    stdout = json.dumps({
        "type":"error",
        "error":{
            "type":"provider.free-limit",
            "status":429,
            "message":"Free usage limit reached. Subscribe to OpenCode Go.",
            "response":{"body":'{"url":"https://opencode.ai?utm_medium=refusal"}'},
        },
    }).encode()
    try: s.generate("+test")
    except ValueError as e: assert "refused" in str(e).lower()
    else: raise AssertionError("expected refusal")

    for bad_delay in [True, -5, 0, "60000"]:
        stdout = json.dumps({"type":"error","error":{"status":429,"retryAfterMs":bad_delay}}).encode()
        try: s.generate("+test")
        except ValueError as e: assert "Try again later." in str(e)
        else: raise AssertionError("expected fallback rate limit hint")

    stdout = (
        "not json\\n"
        + json.dumps({"type":"text","part":{"text":"Ignored"}}) + "\\n"
        + json.dumps({"type":"error","error":{"status":404}})
    ).encode()
    try: s.generate("+test")
    except ValueError as e: assert "Model unavailable" in str(e)
    else: raise AssertionError("expected 404 error")

    stdout = json.dumps({"type":"error","error":{"status":500,"message":"raw secret trace"}}).encode()
    try: s.generate("+test")
    except ValueError as e: assert "raw secret trace" not in str(e) and "request failed" in str(e).lower()
    else: raise AssertionError("expected generic provider error")

    stdout = b"not json at all\\n"
    try: s.generate("+test")
    except ValueError as e: assert "parse" in str(e).lower()
    else: raise AssertionError("expected parse error")

    rc = 1
    stdout = b""
    try: s.generate("+test")
    except ValueError as e: assert "exited with an error" in str(e).lower()
    else: raise AssertionError("expected exit error")

    rc = 0
    for bad_text, needle in [
        ("bad" + chr(10) + "reply", "multiline"),
        ("```\\n\\nUse dark theme", "invalid"),
        ("   ", "empty"),
        ("a" * 73, "72"),
        ("Use\\x07bell", "unsupported"),
        ("Set password = hunter2", "sensitive"),
        ("Update alice@example.com", "sensitive"),
    ]:
        stdout = json.dumps({"type":"text","part":{"text":bad_text}}).encode()
        try: s.generate("+test")
        except ValueError as e: assert needle in str(e).lower(), (bad_text, str(e))
        else: raise AssertionError(f"expected failure for {bad_text!r}")

    def fail_os(*a, **kw): raise OSError("missing")
    s.run = fail_os
    try: s.generate("+test")
    except ValueError as e: assert "start opencode" in str(e).lower()
    else: raise AssertionError("expected start error")
""")

    def test_model_list_handles_cold_start(self):
        self.py("""
import json, suggestion as s
from types import SimpleNamespace
from unittest.mock import patch
from pathlib import Path
def response(data):
    return SimpleNamespace(returncode=0, stdout=json.dumps({"data":data}).encode(), stderr=b"")
with patch.object(Path,"is_file",return_value=True), patch.object(s.time,"sleep") as sleep, \
     patch.object(s,"run",side_effect=[response([]),response(["sample"])]) as run, \
     patch.object(s,"free_models",return_value={"opencode/sample":"Sample"}) as free:
    assert s.models()=={"opencode/sample":"Sample"}
    free.assert_called_once_with(["sample"])
    assert run.call_count==2
    assert sleep.call_count==1
    assert all(call.args[-1]=="/api/model" for call in run.call_args_list)

with patch.object(Path,"is_file",return_value=True), patch.object(s.time,"sleep") as sleep, \
     patch.object(s,"run",return_value=response([])) as run:
    try: s.models()
    except ValueError as e: assert "did not load" in str(e).lower()
    else: raise AssertionError("expected catalog startup failure")
    assert run.call_count == len(s.CATALOG_DELAYS)
    assert sleep.call_count == len(s.CATALOG_DELAYS) - 1

paid = [{"id":"paid","modelID":"paid","providerID":"opencode","type":"chat","name":"Paid",
         "enabled":True,"status":"active","cost":[{"input":1,"output":1,"cache":{"read":0,"write":0}}]}]
with patch.object(Path,"is_file",return_value=True), patch.object(s.time,"sleep"), \
     patch.object(s,"run",return_value=response(paid)):
    try: s.models()
    except ValueError as e: assert "no free opencode models" in str(e).lower()
    else: raise AssertionError("expected no free models error")
""")

    def test_model_picker_requires_zero_cost_and_no_fallback(self):
        self.py("""
import suggestion as s
from common import load
from unittest.mock import patch
zero={"input":0,"output":0,"cache":{"read":0,"write":0}}
model={"id":"sample","modelID":"sample","providerID":"opencode","type":"chat","name":"Sample",
       "enabled":True,"status":"active","cost":[zero]}
for change in [{"cost":[]},{"cost":[zero,dict(zero,output=1)]},{"enabled":False},{"type":"image"},
               {"modelID":"alias"},{"providerID":"another"},{"cost":[{"input":0}]}]:
    assert not s.free_models([dict(model,**change)])
options=s.free_models([model])
assert options=={"opencode/sample":"Sample"}
with patch.object(s,"models",return_value=options):
    s.set_model("opencode/sample")
    assert load(s.LOCAL)["checkpoints"]["model"]=="opencode/sample"
    try: s.set_model("opencode/paid")
    except ValueError: pass
    else: raise AssertionError("accepted paid model")
with patch.object(s,"models",return_value={s.MODEL:"Free"}),patch.object(s.subprocess,"run") as run:
    try: s.generate("+example")
    except ValueError: pass
    else: raise AssertionError("fell back to another model")
    run.assert_not_called()
with patch.object(s,"models",return_value={s.MODEL:"Free"}):
    s.set_model(s.MODEL)
    assert "model" not in load(s.LOCAL).get("checkpoints",{})
    assert s.chosen_model()==s.MODEL
with patch.object(s,"models",return_value=options):
    s.set_model("opencode/sample")
""")
        self.assertEqual(self.cli("settings")["model"], "opencode/sample")
        self.cli("validate")

    def test_suggestion_protects_deleted_secrets_and_private_files(self):
        self.write(".config/foo", "password = 'example'")
        self.cli("checkpoint", "sample")
        self.write(".config/foo", "ok")
        self.write(".npmrc", "example")
        self.cli("add", ".npmrc")
        self.assertIn("preview", self.cli("suggest", "--dry-run", ".config/foo"))
        self.py("""
import repository, suggestion
def unexpected(diff): raise AssertionError("generation should have been blocked")
suggestion.generate = unexpected
for path in [".config/foo", ".npmrc"]:
    try: suggestion.suggest(repository.Repo(), [path])
    except ValueError as e: assert "sensitive" in str(e).lower()
    else: raise AssertionError("expected refusal")
""")

    def test_laptop_setup_and_profile_review(self):
        self.py("""
import setup as s
import configuration as cfg
from common import LOCAL, HOME, load, profile
s.choice = lambda prompt,options: "laptop"
s.yes = lambda prompt: "Install" in prompt
s.commit_identity = lambda repo: None
s.configure_hostname = lambda confirm: None
cfg.audit = lambda save: None
cfg.apps.inventory = lambda config: []
cfg.run = lambda *args: ""
calls = []
run = s.run
s.run = lambda *a,**kw: calls.append(a) if a[0]=="systemctl" else run(*a,**kw)
s.wizard(lambda msg:None, lambda items: items)
assert calls[-1] == ("systemctl","--user","enable","--now","omasync.timer")
assert (HOME / ".config/systemd/user/omasync.service").is_file()
assert (HOME / ".agents/skills/omasync/SKILL.md").is_file()
assert "plugins/braydonw.omasync/shell.bash" in (HOME/".bashrc").read_text()
assert load(LOCAL) == {"version": 1, "machine": {"profile": "laptop"}}
assert LOCAL.read_text() == 'version = 1\\n\\n[machine]\\nprofile = "laptop"\\n'
assert load(cfg.SHARED)["sync"] == {"check_interval":"30m"}
assert load(cfg.SHARED)["notifications"] == {
    "remote_changes": True, "default_changes": True,
    "uncommitted_after": "24h", "unpushed_after": "4h",
}
# The local example is a reference. Copying it would add a profile named "local".
assert {p.name for p in (HOME / ".config/omasync/profiles").glob("*.toml")} == {"desktop.toml", "laptop.toml"}
def cancel(items): raise ValueError("Canceled")
try: cfg.apply("desktop",None,cancel)
except ValueError as e: assert str(e) == "Canceled"
assert profile()=="laptop"
cfg.apply("shared",lambda msg:None,lambda items:items)
assert profile()=="shared"
""")

    def test_setup_preserves_existing_reminder_preferences(self):
        original = '[notifications]\nunpushed_after = "2h"\n'
        shared = self.write(".config/omasync/config.toml", original)
        bashrc_line = (
            '[[ -r "$HOME/.config/omarchy/plugins/braydonw.omasync/shell.bash" ]] '
            '&& source "$HOME/.config/omarchy/plugins/braydonw.omasync/shell.bash"\n'
        )
        bashrc = self.write(".bashrc", bashrc_line)
        self.py("""
import setup as s
import configuration as cfg
s.choice = lambda prompt, options: "shared"
s.yes = lambda prompt: "Bash tab completion" in prompt
s.commit_identity = lambda repo: None
s.configure_hostname = lambda confirm: None
cfg.audit = lambda save: None
cfg.apps.inventory = lambda config: []
s.wizard(lambda msg: None, lambda items: items)
assert cfg.config()["notifications"] == {"unpushed_after": "2h"}
""")
        self.assertEqual(shared.read_text(), original)
        self.assertEqual(bashrc.read_text(), bashrc_line)

    def test_suggestion_only_uses_selected_changes(self):
        self.write(".config/foo", "selected")
        self.write("other", "unrelated")
        self.cli("add", "other")
        self.py("""
import suggestion, repository
suggestion.generate = lambda diff: diff
diff = suggestion.suggest(repository.Repo(), [".config/foo"])
assert "+selected" in diff and "unrelated" not in diff
""")
        self.assertEqual(len(self.cli("status")["files"]), 2)
        self.write(".config/foo", 'password = "example"')
        self.assertIn("sensitive", self.cli("suggest", ".config/foo", fail=True)["failure"])

    def test_suggestion_inter_hunk_privacy_and_secret_scanning(self):
        self.write(".config/foo", "alpha\nunchanged-between-hunks\nbeta\n")
        self.cli("checkpoint", "baseline")
        long_path = (
            ".config/omarchy/themes/catppuccin-mocha-lavender/"
            "backgrounds/custom-wallpaper-configuration/settings.conf"
        )
        self.write(
            long_path,
            "exec = /home/alice/config/omarchy/themes/catppuccin-mocha/backgrounds/wallpaper-preset\n"
            "token\n"
            "ok\n",
        )
        self.cli("add", long_path)
        self.write(".config/foo", "alpha-new\nunchanged-between-hunks\nbeta-new\n")
        self.py(f"""
import repository, suggestion
repo = repository.Repo()
repo.git("config", "--local", "diff.interHunkContext", "10")
suggestion.generate = lambda diff: diff
diff = suggestion.suggest(repo, [".config/foo"])
assert "+alpha-new" in diff and "+beta-new" in diff
assert "unchanged-between-hunks" not in diff

long_diff = suggestion.suggest(repo, [{long_path!r}])
assert "wallpaper-preset" in long_diff
assert "+token" in long_diff
""")
        for secret_line in [
            "a1b2c3d4e5f60718293a4b5c6d7e8f90a1b2c3d4e5f60718293a4b5c6d7e8f90",
            "MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEA7v8/9x+2kLmN3pQrStUvWxYz==",
            "token example-secret-value",
            "email = alice@example.com",
        ]:
            self.write(".config/foo", secret_line + "\n")
            self.assertIn("sensitive", self.cli("suggest", ".config/foo", fail=True)["failure"])

    def test_staged_checkpoint_accepts_partially_staged_files(self):
        git = lambda *a: self.cmd("git", "--git-dir", self.repo, "--work-tree", self.home, *a)
        # Set up baseline files for MM, AM, MD, and RM partial staging scenarios.
        body = "".join(f"line-{i}\n" for i in range(25))
        self.write(".config/foo", body)
        self.write(".config/del-later", "old\n")
        self.write(".config/old-name", "rename-base\n")
        self.cli("add", ".config/del-later", ".config/old-name")
        self.cli("checkpoint", "Baseline for partial staging")

        # 1. MM: stage only hunk 1 via git apply --cached while leaving hunk 2 unstaged.
        self.write(
            ".config/foo",
            body.replace("line-1\n", "ONE\n").replace("line-22\n", "TWENTYTWO\n"),
        )
        raw_diff = git("diff", "-U0", "--", ".config/foo")
        header, rest = raw_diff.split("@@ ", 1)
        first_hunk = ("@@ " + rest).split("\n@@ ", 1)[0]
        patch_file = self.base / "hunk1.patch"
        patch_file.write_text(header + first_hunk + "\n")
        git("apply", "--cached", "--unidiff-zero", str(patch_file))

        # 2. AM: stage a new file, then edit it again in the worktree.
        self.write(".config/new-am", "staged-v1\n")
        self.cli("add", ".config/new-am")
        self.write(".config/new-am", "staged-v1\nunstaged-v2\n")

        # 3. MD: stage an edit, then delete the file from the worktree.
        self.write(".config/del-later", "staged-before-delete\n")
        self.cli("stage", ".config/del-later")
        (self.home / ".config/del-later").unlink()

        # 4. RM: stage a rename, then modify the destination in the worktree.
        (self.home / ".config/old-name").rename(self.home / ".config/new-name")
        self.cli("stage", ".config/old-name", ".config/new-name")
        self.write(".config/new-name", "rename-base\nworktree-extra\n")

        # Whole-file checkpoint and checkpoint-files must still reject partially staged files.
        self.assertIn("Partially staged", self.cli("checkpoint", "Whole", fail=True)["failure"])
        self.assertIn(
            "partially staged",
            self.cli("checkpoint-files", "--", "Whole", ".config/foo", fail=True)["failure"],
        )

        # checkpoint --staged previews and commits only the staged index entries.
        preview = self.cli("checkpoint", "--staged", "--dry-run", "Staged hunks")
        self.assertEqual(preview["action"], "checkpoint")
        self.assertEqual(len(preview["review_token"]), 64)
        self.assertIn(".config/foo", preview["files"])
        self.assertIn(".config/new-am", preview["files"])
        self.assertIn(".config/del-later", preview["files"])
        self.assertIn(".config/new-name", preview["files"])

        commit_res = self.cli(
            "checkpoint", "--staged", "--expect-review", preview["review_token"], "Staged hunks"
        )
        self.assertEqual(commit_res["name"], "Staged hunks")
        self.assertIn("ONE\n", git("show", "HEAD:.config/foo"))
        self.assertNotIn("TWENTYTWO\n", git("show", "HEAD:.config/foo"))
        self.assertEqual(git("show", "HEAD:.config/new-am"), "staged-v1\n")
        self.assertEqual(git("show", "HEAD:.config/del-later"), "staged-before-delete\n")
        self.assertEqual(git("show", "HEAD:.config/new-name"), "rename-base\n")

        # Unstaged worktree edits remain intact and ready for normal whole-file checkpoints.
        status_map = {r["name"]: r["code"] for r in self.cli("status")["files"]}
        self.assertEqual(
            status_map,
            {
                ".config/del-later": " D",
                ".config/foo": " M",
                ".config/new-am": " M",
                ".config/new-name": " M",
            },
        )
        self.assertIn("TWENTYTWO\n", (self.home / ".config/foo").read_text())
        self.assertEqual((self.home / ".config/new-am").read_text(), "staged-v1\nunstaged-v2\n")

        # A staged secret is still rejected even if the worktree file was cleaned afterwards.
        self.write(".config/foo", 'api_key = "example_secret_token_value_123456"\n')
        git("add", "--", ".config/foo")
        self.write(".config/foo", "clean worktree\n")
        self.assertIn(
            "Possible credential detected",
            self.cli("checkpoint", "--staged", "Leak", fail=True)["failure"],
        )
        git("reset", "-q", "--", ".config/foo")
        git("checkout", "--", ".config/foo")

        # 5. DA (staged deletion + git add -N intent-to-add) must commit the deletion, never an empty blob.
        self.write(".config/intent-del", "original content\n")
        self.cli("add", ".config/intent-del")
        self.cli("checkpoint", "Add intent-del")
        git("rm", "--cached", "--", ".config/intent-del")
        git("add", "-N", "--", ".config/intent-del")
        self.assertIn("DA .config/intent-del", git("status", "--porcelain", "-uno"))
        da_prev = self.cli("checkpoint", "--staged", "--dry-run", "Delete intent-del")
        self.assertEqual(da_prev["file_oids"].get(".config/intent-del"), "deleted")
        self.cli(
            "checkpoint",
            "--staged",
            "--expect-review",
            da_prev["review_token"],
            "Delete intent-del",
        )
        # HEAD must not contain .config/intent-del, worktree file must be preserved, AND intent-to-add (` A`) must remain.
        self.cmd(
            "git",
            "--git-dir",
            self.repo,
            "--work-tree",
            self.home,
            "cat-file",
            "-e",
            "HEAD:.config/intent-del",
            fail=True,
        )
        self.assertEqual((self.home / ".config/intent-del").read_text(), "original content\n")
        self.assertIn(" A .config/intent-del", git("status", "--porcelain", "-uno"))
        git("reset", "-q", "--", ".config/intent-del")

        # 6. Whole-file checkpoint accepts a staged rename with a recreated intent-to-add source (M3).
        self.write(".config/mv-src.conf", "src-v1\n")
        self.cli("add", ".config/mv-src.conf")
        self.cli("checkpoint", "Add mv-src")
        git("mv", "--", ".config/mv-src.conf", ".config/mv-dst.conf")
        self.write(".config/mv-src.conf", "src-recreated\n")
        git("add", "-N", "--", ".config/mv-src.conf")
        mv_prev = self.cli("checkpoint", "--dry-run")
        self.cli("checkpoint", "--expect-review", mv_prev["review_token"], "Rename and recreate source")
        self.assertEqual(git("show", "HEAD:.config/mv-dst.conf"), "src-v1\n")
        self.assertEqual(git("show", "HEAD:.config/mv-src.conf"), "src-recreated\n")

        # 7. Ignored DA file (git add -N -f on ignored *.log) commits deletion and preserves ` A` cleanly (Astra #4 / Opus M1).
        self.write(".gitignore", "*.log\n")
        self.write(".config/keep.log", "old-log\n")
        git("add", "-f", "--", ".gitignore", ".config/keep.log")
        git("commit", "-m", "Add gitignore and keep.log")
        git("rm", "--cached", "--", ".config/keep.log")
        git("add", "-N", "-f", "--", ".config/keep.log")
        ign_da_prev = self.cli("checkpoint", "--staged", "--dry-run", "Drop keep.log")
        self.cli(
            "checkpoint",
            "--staged",
            "--expect-review",
            ign_da_prev["review_token"],
            "Drop keep.log",
        )
        self.assertIn(" A .config/keep.log", git("status", "--porcelain", "-uno"))
        git("reset", "-q", "--", ".config/keep.log")
        (self.home / ".config/keep.log").unlink()

        # 7b. DD intent-to-add (file deleted from disk after git add -N) still preserves ITA in index (Astra R3 M1).
        self.write(".config/dd-ita.conf", "dd-v1\n")
        self.cli("add", ".config/dd-ita.conf")
        self.cli("checkpoint", "Add dd-ita")
        git("rm", "--cached", "--", ".config/dd-ita.conf")
        git("add", "-N", "--", ".config/dd-ita.conf")
        (self.home / ".config/dd-ita.conf").unlink()
        self.assertIn("DD .config/dd-ita.conf", git("status", "--porcelain", "-uno"))
        dd_prev = self.cli("checkpoint", "--staged", "--dry-run", "Delete dd-ita")
        self.cli("checkpoint", "--staged", "--expect-review", dd_prev["review_token"], "Delete dd-ita")
        self.assertIn(" D .config/dd-ita.conf", git("status", "--porcelain", "-uno"))
        git("reset", "-q", "--", ".config/dd-ita.conf")

        # 8. Additional partial-staging XY states: AD, RD, DM, typechange MT, and unresolved conflict rejection (Astra #8).
        # AD: staged addition then deleted from worktree.
        self.write(".config/ad-file.conf", "staged-add\n")
        git("add", "--", ".config/ad-file.conf")
        (self.home / ".config/ad-file.conf").unlink()
        ad_prev = self.cli("checkpoint", "--staged", "--dry-run", "Commit AD")
        self.cli("checkpoint", "--staged", "--expect-review", ad_prev["review_token"], "Commit AD")
        self.assertEqual(git("show", "HEAD:.config/ad-file.conf"), "staged-add\n")
        self.assertFalse((self.home / ".config/ad-file.conf").exists())
        git("checkout", "--", ".config/ad-file.conf")

        # RD: staged rename then destination deleted from worktree.
        git("mv", "--", ".config/ad-file.conf", ".config/rd-dst.conf")
        (self.home / ".config/rd-dst.conf").unlink()
        rd_prev = self.cli("checkpoint", "--staged", "--dry-run", "Commit RD")
        self.cli("checkpoint", "--staged", "--expect-review", rd_prev["review_token"], "Commit RD")
        self.assertEqual(git("show", "HEAD:.config/rd-dst.conf"), "staged-add\n")
        git("checkout", "--", ".config/rd-dst.conf")

        # DM: staged deletion + recreated file on disk (without add -N, git reports D  + untracked; verify deletion commits).
        git("rm", "--cached", "--", ".config/rd-dst.conf")
        self.write(".config/rd-dst.conf", "recreated-after-rm\n")
        dm_prev = self.cli("checkpoint", "--staged", "--dry-run", "Commit DM")
        self.cli("checkpoint", "--staged", "--expect-review", dm_prev["review_token"], "Commit DM")
        self.assertEqual((self.home / ".config/rd-dst.conf").read_text(), "recreated-after-rm\n")
        (self.home / ".config/rd-dst.conf").unlink()

        # MT: staged modification then replaced with symlink in worktree.
        self.write(".config/mt-file.conf", "v1\n")
        self.cli("add", ".config/mt-file.conf")
        self.cli("checkpoint", "Add mt-file")
        self.write(".config/mt-file.conf", "v2-staged\n")
        git("add", "--", ".config/mt-file.conf")
        (self.home / ".config/mt-file.conf").unlink()
        (self.home / ".config/mt-file.conf").symlink_to("target")
        mt_prev = self.cli("checkpoint", "--staged", "--dry-run", "Commit MT")
        self.cli("checkpoint", "--staged", "--expect-review", mt_prev["review_token"], "Commit MT")
        self.assertEqual(git("show", "HEAD:.config/mt-file.conf"), "v2-staged\n")
        self.assertTrue((self.home / ".config/mt-file.conf").is_symlink())
        (self.home / ".config/mt-file.conf").unlink()
        git("checkout", "--", ".config/mt-file.conf")

        # Unresolved conflict must still be rejected by checkpoint --staged.
        conflict_src = self.write(".config/conflict-src.tmp", "conflict-line\n")
        oid = git("hash-object", "-w", str(conflict_src)).strip()
        conflict_src.unlink()
        subprocess.run(
            [
                "git",
                "--git-dir",
                str(self.repo),
                "--work-tree",
                str(self.home),
                "update-index",
                "--index-info",
            ],
            input=f"100644 {oid} 1\t.config/conflict.conf\n100644 {oid} 2\t.config/conflict.conf\n",
            text=True,
            check=True,
            env=self.env,
        )
        self.assertIn(
            "Resolve conflicts", self.cli("checkpoint", "--staged", "Blocked", fail=True)["failure"]
        )
        git("reset", "-q")

    def test_suggest_groups_isolation_budget_validation_and_hints(self):
        git = lambda *a: self.cmd("git", "--git-dir", self.repo, "--work-tree", self.home, *a)
        self.write(".config/hypr/bindings.lua", 'bind("SUPER", "B", "exec", "browser")\n')
        self.write(".config/waybar/style.css", "window { margin: 8px; }\n")
        self.write(".config/nvim/init.lua", "vim.opt.number = true\n")
        self.write(".config/app/notes.conf", "clean = true\n")
        self.write(".config/app/partial.conf", "base\n")
        self.cli(
            "add",
            ".config/hypr/bindings.lua",
            ".config/waybar/style.css",
            ".config/nvim/init.lua",
            ".config/app/notes.conf",
            ".config/app/partial.conf",
        )
        self.cli("checkpoint", "Baseline for grouped suggestions")

        # Create clean changes + sensitive diff + binary file + private filename + partial staged file.
        self.write(".config/hypr/bindings.lua", 'bind("SUPER", "F", "exec", "focus-toggle")\n')
        self.write(".config/waybar/style.css", "window { margin: 4px; }\n")
        self.write(".config/nvim/init.lua", "vim.opt.number = false\n")
        self.write(".config/app/notes.conf", 'token = "ghp_1234567890abcdefghij1234567890abcdef"\n')
        self.write(".config/app/partial.conf", "v1\n")
        self.cli("stage", ".config/app/partial.conf")
        self.write(".config/app/partial.conf", "v2\n")
        (self.home / ".config/app/icon.bin").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00binary")
        git("add", "-f", "--", ".config/app/icon.bin")
        self.write(".config/app/.env", "APP_MODE=demo\n")
        git("add", "-f", "--", ".config/app/.env")

        # Dry-run preview and flag misuse guard.
        dry = self.cli(
            "suggest",
            "--groups",
            "--dry-run",
            "--",
            ".config/hypr/bindings.lua",
            ".config/nvim/init.lua",
        )
        self.assertEqual(
            dry["preview"],
            ["suggest", "--groups", ".config/hypr/bindings.lua", ".config/nvim/init.lua"],
        )
        self.assertIn("--groups", self.cli("status", "--groups", fail=True)["failure"])
        self.assertIn("--groups", self.cli("plugins", "list", "--groups", fail=True)["failure"])
        self.assertIn(
            "at least two",
            self.cli("suggest", "--groups", "--", ".config/hypr/bindings.lua", fail=True)["failure"],
        )

        # Full backend test: bwrap isolation, exclusion of sensitive/binary/partial files, ID mapping,
        # ungrouped fallback, bad subject blanking, strict error rejection, and non-DeepSeek hints.
        self.py("""
import json, subprocess, repository, suggestion as s
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

repo = repository.Repo()
all_paths = [
    ".config/hypr/bindings.lua",
    ".config/waybar/style.css",
    ".config/nvim/init.lua",
    ".config/app/notes.conf",
    ".config/app/partial.conf",
    ".config/app/icon.bin",
    ".config/app/.env",
]

captured = {}
def fake_run(*cmd, **options):
    captured["cmd"] = cmd
    captured["data"] = options["data"].decode()
    assert "--unshare-all" in cmd and "--share-net" in cmd
    agent = cmd[cmd.index("--agent") + 1]
    assert agent in ("group", "subject"), agent
    assert cmd[-1] == (s.GROUP_PROMPT if agent == "group" else s.PROMPT)
    assert options.get("replace_env") is True
    assert set(options["env"]) == {"PATH", "HOME", "LANG"}
    cfg_path = Path(cmd[cmd.index("/tmp/home/.config/opencode/opencode.json") - 1])
    cfg_data = json.loads(cfg_path.read_text())
    assert cfg_data["policies"] == [{"action": "tool.use", "resource": "*", "effect": "deny"}]
    expected_sys = s.GROUP_SYSTEM if agent == "group" else s.SYSTEM
    assert cfg_data["agents"][agent] == {"mode": "primary", "steps": 1, "system": expected_sys}
    # Excluded paths/secrets must never appear in the online payload.
    for forbidden in ("notes.conf", "ghp_1234567890", "partial.conf", "icon.bin", ".env"):
        assert forbidden not in captured["data"], f"leaked {forbidden}"
    if captured.get("timeout"):
        raise subprocess.TimeoutExpired(cmd, 45)
    return SimpleNamespace(returncode=captured.get("rc", 0), stdout=captured["stdout"], stderr=b"")

models_map = {
    s.MODEL: "DeepSeek V4.1 Flash Free",
    "opencode/nemotron-3.5-lightning-free": "Nemotron 3.5 Lightning Free",
}
with patch.object(s, "models", return_value=models_map), patch.object(Path, "is_file", return_value=True):
    s.run = fake_run

    # 1. Valid grouped response with fenced JSON, one overlong subject (blanked), and one omitted file (Ungrouped).
    resp = {"groups": [
        {"subject": "Update Hyprland focus binding", "files": [1]},
        {"subject": "x" * 90, "files": [2]},
    ]}
    captured["stdout"] = json.dumps({"type": "text", "part": {"text": "```json\\n" + json.dumps(resp) + "\\n```"}}).encode()
    out = s.suggest_groups(repo, all_paths)
    assert out["model"] == s.MODEL
    assert len(out["groups"]) == 3
    assert out["groups"][0] == {"subject": "Update Hyprland focus binding", "files": [".config/hypr/bindings.lua"]}
    assert out["groups"][1] == {"subject": "", "files": [".config/waybar/style.css"]}
    assert out["groups"][2] == {"subject": "", "files": [".config/nvim/init.lua"], "ungrouped": True}
    ns = {item["path"]: item["reason"] for item in out["not_sent"]}
    assert ns == {
        ".config/app/notes.conf": "sensitive",
        ".config/app/partial.conf": "partial",
        ".config/app/icon.bin": "binary",
        ".config/app/.env": "sensitive",
    }
    assert set(out["digests"]) == {
        ".config/hypr/bindings.lua",
        ".config/waybar/style.css",
        ".config/nvim/init.lua",
    }

    # 2. Reject invalid JSON, duplicate IDs, unknown IDs, and bool IDs.
    for bad_text in [
        "not json",
        json.dumps({"groups": []}),
        json.dumps({"groups": [{"subject": "Dup", "files": [1, 1]}]}),
        json.dumps({"groups": [{"subject": "Bad", "files": [99]}]}),
        json.dumps({"groups": [{"subject": "Bool", "files": [True]}]}),
    ]:
        captured["stdout"] = json.dumps({"type": "text", "part": {"text": bad_text}}).encode()
        try:
            s.suggest_groups(repo, [".config/hypr/bindings.lua", ".config/nvim/init.lua"])
        except ValueError as exc:
            assert "Pick files manually." in str(exc)
            assert "DeepSeek" not in str(exc)
        else:
            raise AssertionError(f"Expected rejection for {bad_text}")

    # 3. Non-DeepSeek model failure includes the friendly Settings model name and recommends DeepSeek V4.1 Flash.
    with patch.object(s, "chosen_model", return_value="opencode/nemotron-3.5-lightning-free"):
        captured["timeout"] = True
        try:
            s.suggest_groups(repo, [".config/hypr/bindings.lua", ".config/nvim/init.lua"])
        except ValueError as exc:
            assert (
                str(exc)
                == "Grouping timed out with Nemotron 3.5 Lightning Free. Try DeepSeek V4.1 Flash in Settings, or pick files manually."
            ), str(exc)
        else:
            raise AssertionError("Expected timeout error")
        captured["timeout"] = False

        captured["stdout"] = json.dumps({"type": "text", "part": {"text": "{bad"}}).encode()
        try:
            s.suggest_groups(repo, [".config/hypr/bindings.lua", ".config/nvim/init.lua"])
        except ValueError as exc:
            assert "Try DeepSeek V4.1 Flash in Settings, or pick files manually." in str(exc)
        else:
            raise AssertionError("Expected invalid JSON hint")

        captured["stdout"] = json.dumps(
            {"type": "error", "error": {"status": 429, "retryAfterMs": 120000, "message": "limit"}}
        ).encode()
        try:
            s.suggest_groups(repo, [".config/hypr/bindings.lua", ".config/nvim/init.lua"])
        except ValueError as exc:
            assert (
                str(exc)
                == "OpenCode rate limit with Nemotron 3.5 Lightning Free. Retry in 2 min. Try DeepSeek V4.1 Flash in Settings, or pick files manually."
            ), str(exc)
        else:
            raise AssertionError("Expected rate-limit hint with friendly model name and retry interval")

    # 4. Only 1 eligible file after excluding binary/sensitive uses grouped error/subject rules (blanking bad subjects).
    captured["stdout"] = json.dumps({"type": "text", "part": {"text": "Update Hyprland focus binding"}}).encode()
    one = s.suggest_groups(repo, [".config/hypr/bindings.lua", ".config/app/icon.bin"])
    assert one["groups"] == [{"subject": "Update Hyprland focus binding", "files": [".config/hypr/bindings.lua"]}]
    assert one["not_sent"] == [{"path": ".config/app/icon.bin", "reason": "binary"}]

    captured["stdout"] = json.dumps({"type": "text", "part": {"text": "x" * 90}}).encode()
    one_blank = s.suggest_groups(repo, [".config/hypr/bindings.lua", ".config/app/icon.bin"])
    assert one_blank["groups"] == [{"subject": "", "files": [".config/hypr/bindings.lua"]}]

    # 5. All files excluded raises clear error without calling OpenCode.
    try:
        s.suggest_groups(repo, [".config/app/icon.bin", ".config/app/.env"])
    except ValueError as exc:
        assert "No eligible files" in str(exc)
    else:
        raise AssertionError("Expected error when no eligible files remain")

    # 6. Water-filling 24 KiB budget keeps small diffs intact and truncates large diffs within cap.
    small_item = {"path": ".config/small.conf", "status": "M", "diff": "@@ -1 +1 @@\\n+tiny = 1\\n"}
    huge_lines = "\\n".join(f"+line_{i} = {'x' * 60}" for i in range(500))
    big_items = [
        {"path": f".config/big-{n}.conf", "status": "M", "diff": f"@@ -1 +1 @@\\n{huge_lines}\\n"}
        for n in range(4)
    ]
    packed = s._build_group_payload([small_item, *big_items])
    assert len(packed.encode("utf-8")) <= s.MAX_DIFF_BYTES
    assert "+tiny = 1" in packed
    assert "... [truncated]" in packed

    # 7. Over MAX_GROUP_FILES is rejected clearly.
    too_many = [{"path": f".config/f{i}", "status": "M", "diff": "@@ -1 +1 @@\\n+x\\n"} for i in range(s.MAX_GROUP_FILES + 1)]
    try:
        s._build_group_payload(too_many)
    except ValueError as exc:
        assert str(s.MAX_GROUP_FILES) in str(exc)
    else:
        raise AssertionError("Expected max files error")

    # 8. Deeply nested JSON triggers RecursionError -> caught cleanly with hint (L2).
    deep_json = "[" * 2000 + "]" * 2000
    with patch.object(s, "chosen_model", return_value="opencode/nemotron-3.5-lightning-free"):
        try:
            s._parse_group_response(deep_json, [".config/a", ".config/b"], "opencode/nemotron-3.5-lightning-free")
        except ValueError as exc:
            assert "Try DeepSeek V4.1 Flash in Settings, or pick files manually." in str(exc)
        else:
            raise AssertionError("Expected invalid JSON error on deep nesting")

    # 9. Missing model from catalog & single-file fallback failure still recommend DeepSeek (M4).
    with patch.object(s, "chosen_model", return_value="opencode/removed-free-model"):
        try:
            s.generate_groups("payload", [".config/a", ".config/b"])
        except ValueError as exc:
            assert "Try DeepSeek V4.1 Flash in Settings, or pick files manually." in str(exc)
        else:
            raise AssertionError("Expected missing model hint")
    with patch.object(s, "chosen_model", return_value="opencode/nemotron-3.5-lightning-free"):
        captured["timeout"] = True
        try:
            s.suggest_groups(repo, [".config/hypr/bindings.lua", ".config/app/icon.bin"])
        except ValueError as exc:
            assert (
                str(exc)
                == "Grouping timed out with Nemotron 3.5 Lightning Free. Try DeepSeek V4.1 Flash in Settings, or pick files manually."
            ), str(exc)
        else:
            raise AssertionError("Expected single-file fallback grouped timeout hint")
        captured["timeout"] = False

    # 10. Typechange diff with two diff --git headers resets in_hunk and counts accurately (L4).
    tc_diff = (
        "diff --git a/.config/link b/.config/link\\n"
        "deleted file mode 120000\\n"
        "--- a/.config/link\\n+++ /dev/null\\n"
        "@@ -1 +0,0 @@\\n-target\\n"
        "diff --git a/.config/link b/.config/link\\n"
        "new file mode 100644\\n"
        "--- /dev/null\\n+++ b/.config/link\\n"
        "@@ -0,0 +1,2 @@\\n+line1\\n+line2\\n"
    )
    packed_tc = s._build_group_payload([
        {"path": ".config/link", "status": "T", "diff": tc_diff},
        {"path": ".config/other", "status": "M", "diff": "@@ -1 +1 @@\\n+ok\\n"},
    ])
    assert "[1] .config/link (T, +2/-1)" in packed_tc
    assert "--- /dev/null" not in packed_tc and "+++ b/.config/link" not in packed_tc
""")

    def test_suggest_groups_df_conflict_rename_privacy_and_deleted_digest(self):
        git = lambda *a: self.cmd("git", "--git-dir", self.repo, "--work-tree", self.home, *a)
        # Baseline: a folder with a secret-like file, a file to be replaced by a folder, a private .npmrc, and a file to delete.
        self.write(".config/df-dir/token", "mfa-recovery zebra-quartz-77\n")
        self.write(".config/df-file", "original file\n")
        self.write(".config/stay.conf", "v1\n")
        self.write(".config/remove-me.conf", "bye\n")
        self.write(".npmrc", "registry=https://example.invalid\n")
        git(
            "add",
            "-f",
            "--",
            ".config/df-dir/token",
            ".config/df-file",
            ".config/stay.conf",
            ".config/remove-me.conf",
            ".npmrc",
        )
        git("commit", "-qm", "Baseline for D/F and rename tests")

        # 1. C1 forward: replace folder df-dir with file df-dir (git add -N); selecting only df-dir and stay must fail closed.
        (self.home / ".config/df-dir/token").unlink()
        (self.home / ".config/df-dir").rmdir()
        self.write(".config/df-dir", "new file\n")
        git("add", "-N", "--", ".config/df-dir")
        self.write(".config/stay.conf", "v2-updated\n")
        self.py("""
import repository, suggestion as s
repo = repository.Repo()
try:
    repo.group_candidates([".config/df-dir", ".config/stay.conf"])
except ValueError as exc:
    assert "conflict" in str(exc).lower() or "changed" in str(exc).lower()
else:
    raise AssertionError("Expected D/F conflict to fail closed instead of leaking df-dir/token")
""")
        # Restore df-dir cleanly.
        (self.home / ".config/df-dir").unlink()
        git("reset", "-q", "--", ".config/df-dir", ".config/df-dir/token")
        git("checkout", "--", ".config/df-dir/token")

        # 2. C1 reverse: delete file df-file and add binary df-file/big.bin -> big.bin must NEVER leak under df-file.
        (self.home / ".config/df-file").unlink()
        (self.home / ".config/df-file/big.bin").parent.mkdir(parents=True, exist_ok=True)
        (self.home / ".config/df-file/big.bin").write_bytes(b"\x89PNG\r\n\x1a\n\x00secret-payload")
        git("add", "-f", "--", ".config/df-file/big.bin")

        # 3. H3: rename from private .npmrc -> npm-settings must be excluded as sensitive.
        git("mv", ".npmrc", ".config/npm-settings")

        # 4. M1: unstaged deletion ( D) must have identical "deleted" digest in suggest_groups and preview_checkpoint.
        (self.home / ".config/remove-me.conf").unlink()

        self.py("""
import json, repository, suggestion as s
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

repo = repository.Repo()
captured = {}
def fake_run(*cmd, **options):
    captured["data"] = options["data"].decode()
    for forbidden in ("big.bin", "secret-payload", "npmrc", "npm-settings", "registry="):
        assert forbidden not in captured["data"], f"leaked {forbidden}"
    resp = {"groups": [{"subject": "Clean up configs", "files": [1, 2, 3]}]}
    return SimpleNamespace(
        returncode=0,
        stdout=json.dumps({"type": "text", "part": {"text": json.dumps(resp)}}).encode(),
        stderr=b"",
    )

with patch.object(s, "models", return_value={s.MODEL: "Free"}), patch.object(Path, "is_file", return_value=True):
    s.run = fake_run
    out = s.suggest_groups(
        repo,
        [".config/df-file", ".config/df-file/big.bin", ".config/npm-settings", ".config/remove-me.conf", ".config/stay.conf"],
    )
    ns = {item["path"]: item["reason"] for item in out["not_sent"]}
    assert ns[".config/df-file/big.bin"] == "binary"
    assert ns[".config/npm-settings"] == "sensitive"
    assert out["not_sent_count"] == 2
    assert out["digests"][".config/remove-me.conf"] == "deleted"

    prev = repo.preview_checkpoint([".config/remove-me.conf"], "Remove old file", action="checkpoint-files")
    assert prev["file_oids"][".config/remove-me.conf"] == "deleted"
""")

    def test_suggest_groups_security_hardening_tilde_midscan_deleted_oversized_quotes_and_renames(self):
        git = lambda *a: self.cmd("git", "--git-dir", self.repo, "--work-tree", self.home, *a)
        # Baseline setup: literal ~/example vs example, oversized tracked file, .npmrc, quote/backslash files, clean files.
        self.write("~/example", "literal-tilde-v1\n")
        self.write("example", "home-example-v1\n")
        self.write(".config/big-old.txt", ("a" * 100 + "\n") * 22000)  # > 2 MiB
        self.write(".npmrc", "registry=https://example.invalid\n")
        self.write('.config/quote"file.conf', "q1\n")
        self.write(".config/back\\slash.conf", "b1\n")
        self.write(".config/clean1.conf", "c1\n")
        self.write(".config/clean2.conf", "c2\n")
        self.write(".config/longline.conf", "short\n")
        git(
            "add",
            "-f",
            "--",
            "~/example",
            "example",
            ".config/big-old.txt",
            ".npmrc",
            '.config/quote"file.conf',
            ".config/back\\slash.conf",
            ".config/clean1.conf",
            ".config/clean2.conf",
            ".config/longline.conf",
        )
        git("commit", "-m", "Hardening baseline")

        # 1. H1: Literal ~/example must NEVER alias to example during grouping or commit_files.
        self.write("~/example", "literal-tilde-v2\n")
        self.write("example", "home-example-SECRET-UNSELECTED\n")
        self.write(".config/clean1.conf", "c1-v2\n")
        self.write(".config/clean2.conf", "c2-v2\n")
        # 2. H3: Deleted oversized tracked file must be excluded into not_sent (binary), never sent.
        (self.home / ".config/big-old.txt").unlink()
        # 3. H4: Credential-shaped filename (GitLab token detector) must be excluded.
        gl_path = ".config/glpat-1234567890abcdefghij.conf"
        self.write(gl_path, "harmless = true\n")
        git("add", "-f", "--", gl_path)
        # 4. M1: With status.renames=false, renaming .npmrc -> .config/renamed-settings must still exclude destination.
        git("config", "status.renames", "false")
        git("mv", ".npmrc", ".config/renamed-settings")
        # 5. L1 / M5: Quotes and backslashes in filenames must group cleanly.
        self.write('.config/quote"file.conf', "q2\n")
        self.write(".config/back\\slash.conf", "b2\n")
        # 6. M8: _diff_issue must exclude a very long single line before any regex runs on it.
        self.write(".config/longline.conf", "a" * 16000 + "\n")
        # 7. Binary file alongside clean1/clean2 to trigger safe-index rebuild (H2 / Opus M2).
        (self.home / ".config/bin.dat").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00bin")
        git("add", "-f", "--", ".config/bin.dat")

        self.py("""
import repository, suggestion as s
from pathlib import Path
from unittest.mock import patch

repo = repository.Repo()
# H2/Opus M2: Mutate clean1.conf right after read_blobs returns while bin.dat is excluded.
orig_read_blobs = repo.read_blobs
mutated = {"done": False}
def wrapped_read_blobs(oids):
    res = orig_read_blobs(oids)
    if not mutated["done"]:
        mutated["done"] = True
        (repository.HOME / ".config/clean1.conf").write_text("MUTATED-AFTER-SCAN\\n")
    return res

with patch.object(repo, "read_blobs", side_effect=wrapped_read_blobs):
    res = repo.group_candidates(
        [
            "~/example",
            ".config/clean1.conf",
            ".config/clean2.conf",
            ".config/big-old.txt",
            ".config/glpat-1234567890abcdefghij.conf",
            ".config/renamed-settings",
            '.config/quote"file.conf',
            ".config/back\\\\slash.conf",
            ".config/longline.conf",
            ".config/bin.dat",
        ],
        is_sensitive_path=lambda p: s._is_sensitive_path(repo, p),
    )

# H1: ~/example sent literal-tilde-v2, never home-example-SECRET-UNSELECTED.
by_path = {c["path"]: c for c in res["candidates"]}
assert "~/example" in by_path
assert "literal-tilde-v2" in by_path["~/example"]["diff"]
assert "home-example-SECRET-UNSELECTED" not in by_path["~/example"]["diff"]
# H2: clean1 diff must still reflect scanned c1-v2, NEVER MUTATED-AFTER-SCAN.
assert "c1-v2" in by_path[".config/clean1.conf"]["diff"]
assert "MUTATED-AFTER-SCAN" not in by_path[".config/clean1.conf"]["diff"]
# L1/M5: quoted and backslash paths parsed cleanly.
assert "q2" in by_path['.config/quote"file.conf']["diff"]
assert "b2" in by_path[".config/back\\\\slash.conf"]["diff"]
# H3, H4, M1 exclusions in not_sent.
ns = {item["path"]: item["reason"] for item in res["not_sent"]}
assert ns[".config/big-old.txt"] == "binary", ns
assert ns[".config/glpat-1234567890abcdefghij.conf"] == "sensitive", ns
assert ns[".config/renamed-settings"] == "sensitive", ns
assert ns[".config/bin.dat"] == "binary", ns
# M8: long single-line diff excluded by _diff_issue on length alone, without scanning it.
with (
    patch.object(s.secret_scan, "scan_text_bytes", side_effect=AssertionError("scanned a long line")),
    patch.object(s, "DIFF_SECRET") as diff_secret,
    patch.object(s, "HIGH_ENTROPY") as high_entropy,
):
    assert s._diff_issue(by_path[".config/longline.conf"]["diff"]) == "binary"
    assert s._diff_issue("@@ -1 +1 @@\\n+" + "a" * 16000 + "\\n") == "binary"
    assert not diff_secret.mock_calls and not high_entropy.mock_calls
# H4: ordinary suggest() also rejects credential-shaped filename.
try:
    s.suggest(repo, [".config/glpat-1234567890abcdefghij.conf"])
except ValueError as exc:
    assert "Sensitive path" in str(exc)
else:
    raise AssertionError("Expected suggest() to reject credential-shaped filename")
""")
        # H1 commit_files: committing ~/example must commit ~/example and leave home `example` untouched.
        prev_tilde = self.cli("checkpoint-files", "--dry-run", "--", "Commit literal tilde", "~/example")
        self.cli(
            "checkpoint-files",
            "--expect-review",
            prev_tilde["review_token"],
            "--",
            "Commit literal tilde",
            "~/example",
        )
        self.assertEqual(git("show", "HEAD:~/example"), "literal-tilde-v2\n")
        self.assertEqual(git("show", "HEAD:example"), "home-example-v1\n")

        # Round 2 checks:
        # 1. Literal ~invented-example-user/path passes _scan_blob_entries without RuntimeError (Astra #6).
        self.write("~invented-example-user/note.conf", "ok\n")
        git("add", "-f", "--", "~invented-example-user/note.conf")
        prev_u = self.cli(
            "checkpoint-files",
            "--dry-run",
            "--",
            "Literal tilde user",
            "~invented-example-user/note.conf",
        )
        self.cli(
            "checkpoint-files",
            "--expect-review",
            prev_u["review_token"],
            "--",
            "Literal tilde user",
            "~invented-example-user/note.conf",
        )
        self.assertEqual(git("show", "HEAD:~invented-example-user/note.conf"), "ok\n")

        # 2. Empty sensitive file in HEAD must NOT mark unrelated or newly added empty files sensitive (Opus L3 / R3),
        #    while modified copies of unchanged sensitive files ARE caught even with diff.renameLimit=1 (Astra #2 / Opus M2).
        git("reset", "-q")
        git("checkout", "--", ".")
        self.write(".env", "")
        self.write(".config/empty-clean.conf", "was-nonempty\n")
        self.write(
            ".config/unchanged/.npmrc",
            "registry=https://registry.example.invalid\nline2=alpha\nline3=beta\nline4=gamma\n",
        )
        self.write(
            ".config/plain-dup.conf",
            "registry=https://registry.example.invalid\nline2=alpha\nline3=beta\nline4=gamma\n",
        )
        self.write(".config/df-parent", "old-parent\n")
        git(
            "add",
            "-f",
            "--",
            ".env",
            ".config/empty-clean.conf",
            ".config/unchanged/.npmrc",
            ".config/plain-dup.conf",
            ".config/df-parent",
        )
        git("commit", "-m", "Round 2 baseline")

        git("config", "status.renames", "false")
        git("config", "diff.renameLimit", "1")
        self.write(".config/empty-clean.conf", "")
        self.write(".config/new-empty.conf", "")
        git("add", "-f", "--", ".config/new-empty.conf")
        (self.home / ".config/plain-dup.conf").unlink()
        self.write(
            ".config/copied-settings.conf",
            "registry=https://registry.example.invalid\nline2=alpha\nline3=beta\nline4=gamma\nline5=tweak\n",
        )
        git("add", "-N", "--", ".config/copied-settings.conf")
        # D/F with quoted child: delete .config/df-parent and add .config/df-parent/child"q.conf (Astra #5 / Opus L5).
        (self.home / ".config/df-parent").unlink()
        self.write('.config/df-parent/child"q.conf', "child-content\n")
        git("add", "-f", "--", '.config/df-parent/child"q.conf')

        self.py(
            ASSERT_LINEAR
            + """
import repository, suggestion as s

repo = repository.Repo()
res = repo.group_candidates(
    [
        ".config/empty-clean.conf",
        ".config/new-empty.conf",
        ".config/plain-dup.conf",
        ".config/copied-settings.conf",
        ".config/df-parent",
        '.config/df-parent/child"q.conf',
    ],
    is_sensitive_path=lambda p: s._is_sensitive_path(repo, p),
)
by_path = {c["path"]: c for c in res["candidates"]}
ns = {item["path"]: item["reason"] for item in res["not_sent"]}
# Empty .env in HEAD must not mark modified OR newly added empty files sensitive (--no-rename-empty).
assert ".config/empty-clean.conf" in by_path, (by_path.keys(), ns)
assert ".config/new-empty.conf" in by_path, (by_path.keys(), ns)
# Deleted plain-dup.conf whose HEAD blob matched .npmrc is excluded as sensitive.
assert ns.get(".config/plain-dup.conf") == "sensitive", ns
# Modified copy of unchanged sensitive .config/unchanged/.npmrc must be excluded as sensitive.
assert ns.get(".config/copied-settings.conf") == "sensitive", ns
# D/F deleted parent + quoted child diffs must stay strictly separated.
assert "old-parent" in by_path[".config/df-parent"]["diff"]
assert "child-content" not in by_path[".config/df-parent"]["diff"]
assert "child-content" in by_path['.config/df-parent/child"q.conf']["diff"]
assert "old-parent" not in by_path['.config/df-parent/child"q.conf']["diff"]

# Ordinary suggest() also blocks modified copy AND deleted sensitive-OID copy (Astra R3 H2 / Opus R3 L1).
for blocked_path in (".config/copied-settings.conf", ".config/plain-dup.conf"):
    try:
        s.suggest(repo, [blocked_path])
    except ValueError as exc:
        assert "Sensitive path" in str(exc), (blocked_path, exc)
    else:
        raise AssertionError(f"Expected suggest() to reject {blocked_path}")

# Astra #1 + Opus L4: Long URL userinfo (>300 chars) and Unicode email domains detected; long runs of spaces are linear-time.
long_url_diff = "@@ -1 +1 @@\\n+https://" + ("u" * 300) + ":pass@example.invalid/repo\\n"
assert s._diff_issue(long_url_diff) == "sensitive"
idn_email_diff = "@@ -1 +1 @@\\n+contact = user@münchen.de\\n"
assert s._diff_issue(idn_email_diff) == "sensitive"
def spaces_diff(width):
    return "@@ -1 +1 @@\\n" + "\\n".join("+token" + " " * width for _ in range(20)) + "\\n"
assert s._diff_issue(spaces_diff(4085)) is None
assert_linear(s._diff_issue, spaces_diff, 256)

# Opus L6: Default model whose friendly name contains DeepSeek V4.1 Flash still gets Pick files manually.
hint = s._group_error_hint("Grouping failed with DeepSeek V4.1 Flash 1214 Free.", s.MODEL)
assert hint.endswith("Pick files manually."), hint
"""
        )

    def test_app_categories(self):
        self.py("""
import apps
for key,kind in {"nut":"system","xpadneo-dkms":"system","opencode":"tui","nodejs":"cli",
                 "bitwarden-cli":"cli","t3code-bin":"native","unknown-package":"unknown"}.items():
    assert apps.package_type(key,"")==kind
""")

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

    def test_flat_views_and_search_across_pages(self):
        self.write(".gitignore", "/.outside/cache/\n/.outside/private.txt\n")
        (self.home / ".config/empty").mkdir()
        self.write(".config/app/nested/file", "example")
        self.write(".outside/nested/file", "inside a hidden folder")
        self.write(".local/share/example", "inside a previously unscanned folder")
        self.write(".sample [config]/file", "literal folder name")
        self.write(".outside/private.txt", "ignored file")
        self.write("Documents/file", "outside the discovery roots")
        (self.home / ".shortcut").symlink_to("Documents", target_is_directory=True)
        for n in range(252):
            self.write(f".outside/cache/file-{n:03}", "demo")
        files = [row["name"] for row in self.cli("untracked")]
        self.assertEqual(
            set(files),
            {
                ".config/app/nested/file",
                ".gitignore",
                ".local/share/example",
                ".outside/nested/file",
                ".sample [config]/file",
                ".shortcut",
            },
        )
        top = self.cli("file-page", "ignored", "0", "--", "")
        self.assertFalse(top["more"])
        self.assertEqual([row["name"] for row in top["rows"]], [".outside/"])
        self.assertTrue(top["rows"][0]["folder"])
        self.assertTrue(top["rows"][0]["partial"])
        outside = self.cli("file-page", "ignored", "0", "--", "", ".outside")
        self.assertEqual(
            [row["name"] for row in outside["rows"]],
            [".outside/cache/", ".outside/private.txt"],
        )
        self.assertTrue(outside["rows"][0]["folder"])
        self.assertFalse(outside["rows"][0]["partial"])
        self.assertFalse(outside["rows"][1]["folder"])
        first = self.cli("file-page", "ignored", "0", "--", "", ".outside/cache")
        self.assertTrue(first["more"])
        self.assertEqual(len(first["rows"]), 250)
        self.assertFalse(first["folder"]["partial"])
        last = self.cli("file-page", "ignored", "250", "--", "", ".outside/cache")
        self.assertFalse(last["more"])
        self.assertEqual(len(last["rows"]), 2)
        self.assertEqual(last["rows"][-1]["name"], ".outside/cache/file-251")
        self.assertEqual(
            [row["name"] for row in self.cli("file-page", "ignored", "0", "--", "FILE-251")["rows"]],
            [".outside/cache/file-251"],
        )

    def test_folders_first_sorting_across_views(self):
        self.write(".z-root", "root file")
        self.write(".a-root", "root file")
        self.write(".config/zeta.conf", "file in config")
        self.write(".config/Alpha/item.conf", "nested file")
        self.write(".config/beta/item.conf", "nested file")
        self.cli("add", ".z-root", ".a-root", ".config/zeta.conf", ".config/Alpha/item.conf")
        self.assertEqual(
            [r["name"] for r in self.cli("status")["files"]],
            [".config/Alpha/item.conf", ".config/zeta.conf", ".a-root", ".z-root"],
        )
        self.cli("checkpoint", "Add sample tree")
        self.assertEqual(
            [r["name"] for r in self.cli("tracked")],
            [".config/Alpha/item.conf", ".config/foo", ".config/zeta.conf", ".a-root", ".z-root"],
        )
        self.write(".b-untracked", "u")
        self.write(".alpha/file.conf", "u")
        self.assertEqual(
            [r["name"] for r in self.cli("untracked")],
            [".alpha/file.conf", ".config/beta/item.conf", ".b-untracked"],
        )

    def test_ignored_drill_down_partial_and_folder_unignore(self):
        self.write(
            ".gitignore",
            "# Global\n*.log\n\n# Dotfiles\n"
            "/.app/*\n!/.app/data/\n/.app/data/*\n!/.app/data/settings.json\n"
            "/.config/only-child/state.json\n"
            "/.config/whole/*\n"
            "/.ssh/\n",
        )
        self.write(".app/cache/blob", "c")
        self.write(".app/data/logs/run.txt", "l")
        self.write(".app/data/settings.json", "{}")
        (self.home / ".app/empty").mkdir(parents=True)
        self.write(".app/tools/cloud/v1/bin", "b")
        self.write(".config/only-child/state.json", "{}")
        self.write(".config/whole/one.conf", "1")
        self.write(".config/whole/two.conf", "2")
        self.write(".ssh/id_sample", "key")
        self.write(".root.log", "log")
        self.cli("add", ".app/data/settings.json")

        # Empty ignored folder and deeply nested ignored folder both browse cleanly.
        empty = self.cli("file-page", "ignored", "0", "--", "", ".app/empty")
        self.assertEqual(empty["rows"], [])
        self.assertTrue(empty["folder"]["can_unignore"])
        nested = self.cli("file-page", "ignored", "0", "--", "", ".app/tools/cloud")
        self.assertEqual([r["name"] for r in nested["rows"]], [".app/tools/cloud/v1/"])
        self.assertTrue(nested["folder"]["can_unignore"])

        # Tracked and untracked views also support folder drill-down and search.
        tracked_top = self.cli("file-page", "tracked", "0", "--", "")
        self.assertEqual([r["name"] for r in tracked_top["rows"]], [".app/", ".config/"])
        tracked_app = self.cli("file-page", "tracked", "0", "--", "", ".app")
        self.assertEqual([r["name"] for r in tracked_app["rows"]], [".app/data/"])
        tracked_search = self.cli("file-page", "tracked", "0", "--", "settings")
        self.assertEqual([r["name"] for r in tracked_search["rows"]], [".app/data/settings.json"])

        # Ignoring a partial folder keeps tracked files unignored and ignores untracked siblings.
        self.write(".config/mix/keep.conf", "k")
        self.write(".config/mix/nested/stay.conf", "s")
        self.write(".config/mix/drop.conf", "d")
        self.cli("add", ".config/mix/keep.conf", ".config/mix/nested/stay.conf")
        untracked_mix = self.cli("file-page", "untracked", "0", "--", "", ".config/mix")
        self.assertTrue(untracked_mix["folder"]["partial"])
        self.assertTrue(untracked_mix["folder"]["can_ignore"])
        self.cli("ignore", ".config/mix")
        self.assertNotIn(".config/mix/drop.conf", [r["name"] for r in self.cli("untracked")])
        self.assertIn(".config/mix/drop.conf", [r["name"] for r in self.cli("ignored")])
        gi = (self.home / ".gitignore").read_text()
        self.assertIn("/.config/mix/*", gi)
        self.assertIn("!/.config/mix/keep.conf", gi)
        self.assertIn("!/.config/mix/nested/stay.conf", gi)
        # Unignoring the partial folder removes the wildcard and redundant negations.
        self.cli("unignore", ".config/mix")
        self.assertIn(".config/mix/drop.conf", [r["name"] for r in self.cli("untracked")])
        gi = (self.home / ".gitignore").read_text()
        self.assertNotIn("/.config/mix/*", gi)
        self.assertNotIn("!/.config/mix/keep.conf", gi)

        top = self.cli("file-page", "ignored", "0", "--", "")
        self.assertEqual(
            [r["name"] for r in top["rows"]],
            [".app/", ".config/", ".ssh/", ".root.log"],
        )
        by_name = {r["name"]: r for r in top["rows"]}
        self.assertTrue(by_name[".app/"]["partial"])
        self.assertTrue(by_name[".ssh/"]["protected"])
        self.assertFalse(by_name[".root.log"]["folder"])

        # Drilling into a protected folder is refused.
        self.cli("file-page", "ignored", "0", "--", "", ".ssh", fail=True)

        # Container folder with only an ignored child file is marked partial so folder unignore isn't offered.
        only_child = self.cli("file-page", "ignored", "0", "--", "", ".config/only-child")
        self.assertTrue(only_child["folder"]["partial"])
        self.assertEqual(only_child["folder"]["rule"], "")
        self.assertEqual([r["name"] for r in only_child["rows"]], [".config/only-child/state.json"])

        # Fully ignored folder (via /*) can be browsed and unignored as a whole.
        whole = self.cli("file-page", "ignored", "0", "--", "", ".config/whole")
        self.assertFalse(whole["folder"]["partial"])
        self.assertIn("/.config/whole/*", whole["folder"]["rule"])
        self.assertEqual(
            [r["name"] for r in whole["rows"]],
            [".config/whole/one.conf", ".config/whole/two.conf"],
        )
        self.cli("unignore", ".config/whole")
        self.assertIn(".config/whole/one.conf", [r["name"] for r in self.cli("untracked")])
        self.assertIn(".config/whole/two.conf", [r["name"] for r in self.cli("untracked")])

        # Folder ignore re-excludes the folder cleanly.
        self.cli("ignore", ".config/whole")
        self.assertNotIn(".config/whole/one.conf", [r["name"] for r in self.cli("untracked")])
        self.assertIn("/.config/whole/", (self.home / ".gitignore").read_text())

        # Search prioritizes non-cache folder and file matches ahead of .cache/.
        self.write(".cache/whole/thumb.png", "img")
        self.write(".gitignore", (self.home / ".gitignore").read_text() + "/.cache/\n")
        hits = self.cli("file-page", "ignored", "0", "--", "whole")["rows"]
        self.assertEqual(hits[0]["name"], ".config/whole/")
        self.assertTrue(hits[0]["folder"])
        self.assertEqual(hits[-1]["name"], ".cache/whole/thumb.png")

    def test_ignored_search_streams_past_stdout_limit(self):
        self.write(".gitignore", "/.cache/\n/.config/hit/\n")
        self.write(".config/hit/target.conf", "ok\n")
        self.py(
            """
import os
import subprocess
from unittest.mock import patch
import repository

class FakePipe:
    def __init__(self, data):
        self._r, self._w = os.pipe()
        self._data = data
        self.closed = False
        import threading
        def feed():
            try:
                view = memoryview(data)
                for off in range(0, len(view), 65536):
                    os.write(self._w, view[off:off + 65536])
            except BrokenPipeError:
                pass
            finally:
                os.close(self._w)
        threading.Thread(target=feed, daemon=True).start()
    def fileno(self):
        return self._r
    def close(self):
        if not self.closed:
            self.closed = True
            os.close(self._r)

class FakeProc:
    def __init__(self, data):
        self.stdout = FakePipe(data)
        self.stderr = FakePipe(b"")
        self.pid = 999999
    def poll(self):
        return 0
    def wait(self, timeout=None):
        return 0

noise = b".cache/junk/" + (b"x" * 100) + b".bin\\0"
payload = noise * 90000 + b".config/hit/target.conf\\0"
assert len(payload) > 9_000_000
repo = repository.Repo()
real_popen = subprocess.Popen
def fake_popen(cmd, *args, **kwargs):
    if "ls-files" in cmd:
        return FakeProc(payload)
    return real_popen(cmd, *args, **kwargs)

with patch.object(subprocess, "Popen", side_effect=fake_popen):
    res = repo.ignored_page("", query="target")
assert [r["name"] for r in res["rows"]] == [".config/hit/target.conf"], res
assert res["more"] is False, res
assert res["truncated"] is False, res
"""
        )

    def test_ignored_search_reports_truncated_when_match_cap_reached(self):
        self.write(".gitignore", "/.config/hit/\n")
        self.write(".config/hit/target.conf", "ok\n")
        self.py(
            """
import os
import subprocess
from unittest.mock import patch
import repository

class FakePipe:
    def __init__(self, data):
        self._r, self._w = os.pipe()
        self.closed = False
        import threading
        def feed():
            try:
                view = memoryview(data)
                for off in range(0, len(view), 65536):
                    os.write(self._w, view[off:off + 65536])
            except BrokenPipeError:
                pass
            finally:
                os.close(self._w)
        threading.Thread(target=feed, daemon=True).start()
    def fileno(self):
        return self._r
    def close(self):
        if not self.closed:
            self.closed = True
            os.close(self._r)

class FakeProc:
    def __init__(self, data):
        self.stdout = FakePipe(data)
        self.stderr = FakePipe(b"")
        self.pid = 999999
    def poll(self):
        return 0
    def wait(self, timeout=None):
        return 0

payload = b"".join(f".config/hit/file-{i:04d}.conf\\0".encode() for i in range(5005))
repo = repository.Repo()
real_popen = subprocess.Popen
def fake_popen(cmd, *args, **kwargs):
    if "ls-files" in cmd:
        return FakeProc(payload)
    return real_popen(cmd, *args, **kwargs)

with patch.object(subprocess, "Popen", side_effect=fake_popen):
    res = repo.ignored_page("", query="hit")
assert len(res["rows"]) == 250, len(res["rows"])
assert res["more"] is True, res
assert res["truncated"] is True, res
assert res["total"] >= 5000, res["total"]
"""
        )
        en = json.loads((ROOT / "i18n/en.json").read_text())
        self.assertIn("tip.ignoredSearchTruncated", en)
        self.assertIn("pageOf", en)
        self.assertIn("pageOfMore", en)
        dashboard_qml = (ROOT / "Dashboard.qml").read_text()
        self.assertIn("searchTruncated", dashboard_qml)
        self.assertIn("pageTotal", dashboard_qml)
        self.assertIn("pageOfMore", dashboard_qml)
        self.assertIn("tip.ignoredSearchTruncated", dashboard_qml)

    def test_gitignore_tree_sorting_and_custom_comments(self):
        self.write(".config/tool/keep.toml", "k")
        self.write(".config/tool/skip.toml", "s")
        self.write(".z-file", "z")
        self.write(".a-folder/item", "a")
        self.write(
            ".gitignore",
            "*.log\ntmp/\n/Work/\n/Desktop/\n/.z-file\n"
            "/.agents/skills/superwhisper\n/.agents/skills/omarchy-*\n"
            "/.agents/skills/omarchy\n/.agents/skills/omasync\n"
            "!/.config/tool/keep.toml\n/.config/tool/*\n/.a-folder/\n",
        )
        self.write(".config/demo.conf", "d")
        self.cli("ignore", ".config/demo.conf")
        text = (self.home / ".gitignore").read_text()
        self.assertEqual(
            text,
            "# Global\n"
            "tmp/\n"
            "*.log\n"
            "\n"
            "# Home\n"
            "/Desktop/\n"
            "/Work/\n"
            "\n"
            "# Dotfiles\n"
            "/.a-folder/\n"
            "/.agents/skills/omarchy\n"
            "/.agents/skills/omarchy-*\n"
            "/.agents/skills/omasync\n"
            "/.agents/skills/superwhisper\n"
            "/.config/tool/*\n"
            "!/.config/tool/keep.toml\n"
            "/.config/demo.conf\n"
            "/.z-file\n",
        )
        # Negation still wins after sorting.
        self.assertIn(".config/tool/keep.toml", [r["name"] for r in self.cli("untracked")])
        self.assertIn(".config/tool/skip.toml", [r["name"] for r in self.cli("ignored")])

        # Intent-to-add files can be checkpointed directly via checkpoint-files.
        self.write(".config/intent.conf", "intent\n")
        self.cmd(
            "git",
            "--git-dir=" + str(self.repo),
            "--work-tree=" + str(self.home),
            "add",
            "-N",
            "--",
            ".config/intent.conf",
        )
        self.assertEqual(self.cli("status")["files"][0], {"name": ".config/intent.conf", "code": " A"})
        self.cli("checkpoint-files", "--", "Add intent file", ".config/intent.conf")
        self.assertIn(".config/intent.conf", [r["name"] for r in self.cli("tracked")])

        # Custom comments are preserved without rewriting manual sections.
        custom = "# My custom notes\n/.z-file\n"
        self.write(".gitignore", custom)
        self.write(".extra", "e")
        self.cli("ignore", ".extra")
        self.assertIn("# My custom notes\n", (self.home / ".gitignore").read_text())

    def test_prepare_cleans_default_exclude_boilerplate(self):
        exclude = self.repo / "info/exclude"
        exclude.write_text(
            "# git ls-files --others --exclude-from=.git/info/exclude\n"
            "# Lines that start with '#' are comments.\n"
            "# For a project mostly in C, the following would be a good set of\n"
            "# *.[oa]\n"
            "/.custom-local\n"
        )
        self.py("import repository; repository.Repo().prepare()")
        text = exclude.read_text()
        self.assertNotIn("mostly in C", text)
        self.assertIn("git ls-files --others --exclude-from=.git/info/exclude", text)
        self.assertIn("/.custom-local", text)
        self.assertIn("/.config/omasync/local.toml", text)

    def test_nested_unignore_keeps_siblings_ignored(self):
        self.write(".gitignore", "/.config/cache/\n")
        key = ".config/cache/one/sample [x]"
        for path in [key, ".config/cache/one/other", ".config/cache/two/file"]:
            self.write(path, "demo")
        self.cli("unignore", key)
        self.assertIn(key, [r["name"] for r in self.cli("untracked")])
        self.assertEqual(
            {r["name"] for r in self.cli("ignored")},
            {".config/cache/one/other", ".config/cache/two/file"},
        )
        self.cli("ignore", key)
        self.assertEqual(len(self.cli("ignored")), 3)
        self.cli("unignore", ".config/omasync/local.toml", fail=True)

    def test_untrack_ignore_and_rollback(self):
        self.cli("untrack-ignore", ".config/foo", "missing", fail=True)
        self.assertFalse((self.home / ".gitignore").exists())
        self.assertEqual(len(self.cli("tracked")), 1)
        self.cli("untrack-ignore", ".config/foo")
        self.assertEqual((self.home / ".config/foo").read_text(), "one\n")
        self.assertEqual(self.cli("tracked"), [])
        self.assertEqual(self.cli("ignored")[0]["name"], ".config/foo")

    def test_checkpoint_push_and_rejection(self):
        remote = self.base / "origin"
        self.cmd("git", "init", "--bare", "-b", "main", remote)
        self.cmd("git", "--git-dir", self.repo, "remote", "add", "origin", remote)
        self.cli("push", "--yes")
        self.write(".config/foo", "change")
        self.write("other", "unrelated")
        self.cli("stage", "other")
        args = ("--yes", "checkpoint-push", "--", "Update sample", ".config/foo")
        self.cli(*args[1:], fail=True)
        saved = self.cli(*args)
        self.assertEqual(self.cmd("git", "--git-dir", remote, "rev-parse", "HEAD").strip(), saved["id"])
        self.assertEqual(self.cli("status")["files"], [{"name": "other", "code": "A "}])
        hook = remote / "hooks/pre-receive"
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)
        self.write(".config/foo", "next")
        rejected = self.cli(*args, fail=True)
        self.assertIn("push_error", rejected)
        self.assertEqual(self.cli("history")[0]["id"], rejected["id"])
        self.assertEqual(self.cli("status")["ahead"], 1)

    def test_protected(self):
        for path in (
            ".secrets.env",
            ".ssh/id_rsa",
            ".config/gh/hosts.yml",
            ".config/Bitwarden CLI/data.json",
            ".config/mise/conf.d/omasync-bitwarden.toml",
            ".config/mise/conf.d/dotfiles-bitwarden.toml",
            ".config/omasync/local.toml",
            ".config/dotfiles/local.toml",
            ".local/state/omasync/tasks.json",
            ".local/state/dotfiles/tasks.json",
        ):
            self.write(path, "# private")
            self.cli("add", path, fail=True)
        for path in ("../outside", ".config", "/etc/passwd", "."):
            self.cli("add", path, fail=True)
        for path in (".dotfiles", ".dotfiles/config", ".dotfiles/subfolder/example"):
            failure = self.cli("add", path, fail=True)["failure"]
            self.assertIn("Git metadata", failure)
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
        self.write(".config/foo", "local edit")
        self.cli("--yes", "checkpoint-push", "--", "blocked", ".config/foo", fail=True)
        hist = self.cli("history")
        self.assertEqual(hist[0]["sync"], "unpulled")
        self.assertEqual(next(h for h in hist if h["sync"] != "unpulled")["id"], self.initial)
        self.write(".config/foo", "one\n")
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

    def test_sync_dry_run_previews(self):
        remote = self.base / "origin"
        other = self.base / "laptop"
        self.cmd("git", "init", "--bare", "-b", "main", remote)
        self.cmd("git", "--git-dir", self.repo, "remote", "add", "origin", remote)
        new_branch = self.cli("push", "--dry-run")
        self.assertEqual(new_branch["action"], "push")
        self.assertEqual(new_branch["branch"], "main")
        self.assertEqual(new_branch["upstream"], "")
        self.cli("push", "--yes")
        self.assertEqual(self.cli("pull", "--dry-run")["action"], "noop")
        self.assertEqual(self.cli("push", "--dry-run")["ahead"], 0)
        self.write(".config/foo", "local-edit")
        sync_preview = self.cli("sync", "--dry-run")
        self.assertEqual(sync_preview["action"], "sync")
        self.assertEqual(sync_preview["files"], [".config/foo"])
        self.cli("commit", "local commit")
        push_preview = self.cli("push", "--dry-run")
        self.assertEqual(push_preview["action"], "push")
        self.assertEqual(push_preview["ahead"], 1)
        self.assertEqual(push_preview["upstream"], "origin/main")
        self.cli("push", "--yes")
        self.cmd("git", "clone", remote, other)
        (other / ".config/foo").write_text("incoming")
        self.cmd("git", "-C", other, "commit", "-am", "incoming")
        self.cmd("git", "-C", other, "push")
        pull_preview = self.cli("pull", "--dry-run")
        self.assertEqual(pull_preview["action"], "pull")
        self.assertEqual(pull_preview["files"], [".config/foo"])
        self.assertEqual((self.home / ".config/foo").read_text(), "local-edit")
        self.cli("push", "--dry-run", fail=True)
        self.cli("pull", "--yes")
        self.assertEqual((self.home / ".config/foo").read_text(), "incoming")

    def test_setup_menu_visible_and_selection_captured(self):
        gum = self.write(
            "bin/gum",
            '#!/bin/sh\nprintf "%s\\n" "$3" >&2\nIFS= read -r first\nprintf "%s\\n" "$first"\n',
        )
        gum.chmod(0o755)
        self.env["PATH"] = str(gum.parent) + os.pathsep + self.env["PATH"]
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                (
                    f"import sys;sys.path.insert(0,{str(ROOT / 'lib')!r});"
                    "import setup; print(setup.choice('Connect your dotfiles', "
                    "['GitHub or Git URL', 'Start locally']))"
                ),
            ],
            env=self.env,
            cwd=self.base,
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        self.assertEqual(result.stderr.strip(), "Connect your dotfiles")
        self.assertEqual(result.stdout.strip(), "GitHub or Git URL")

    def test_github_web_login_and_existing_auth(self):
        self.py("""
import setup as s, os
from unittest.mock import Mock
for key in ("GH_TOKEN","GITHUB_TOKEN"):
    os.environ.pop(key,None)
for ssh in (True,False):
    s.shutil.which=lambda exe: None
    s.setup_bitwarden=lambda confirm: True
    s.choice=lambda title,opts: opts[1] if ssh or title!="Authentication" else opts[0]
    s.run=Mock(side_effect=["","","","example","example/dots"])
    url,helper=s.remote_choice(lambda msg:None)
    commands=[c.args for c in s.run.call_args_list]
    assert commands[0]==("omarchy","pkg","add","curated","github-cli")
    assert commands[2]==("gh","auth","login","--hostname","github.com","--web","--git-protocol",
                         "ssh" if ssh else "https","--skip-ssh-key")
    assert url==("git@github.com:" if ssh else "https://github.com/")+"example/dots.git"
    assert helper==("" if ssh else "!gh auth git-credential")
s.shutil.which=lambda exe:exe
s.run=Mock(return_value="example")
assert s.github_login(None,False)=="example" and s.run.call_count==1
s.choice=lambda title,opts:opts[-1]
s.input=lambda msg:"git@example.org:owner/repo.git"
assert s.remote_choice(None)==("git@example.org:owner/repo.git","") and s.run.call_count==1
""")

    def test_bitwarden_agent_retry_and_fallback(self):
        output = self.py("""
import os,socket,setup as s,subprocess
from unittest.mock import Mock
sock=s.HOME/".bitwarden-ssh-agent.sock"
s.shutil.which=lambda exe: exe if exe in ("ssh-add","bitwarden-desktop") else None
s.subprocess.Popen=Mock()
s.run=Mock(side_effect=AssertionError("unexpected package transaction"))
assert "missing" in s.bitwarden_agent()
s.input=lambda msg:"h"
assert s.setup_bitwarden(None) is False
assert s.subprocess.Popen.call_args.args[0]==["bitwarden-desktop"]
with socket.socket(socket.AF_UNIX) as agent:
    agent.bind(str(sock))
    s.subprocess.run=Mock(side_effect=[subprocess.TimeoutExpired("ssh-add",10),
        subprocess.CompletedProcess([],2),subprocess.CompletedProcess([],1),
        subprocess.CompletedProcess([],0,stdout="private-comment")])
    assert "respond" in s.bitwarden_agent()
    assert "reach" in s.bitwarden_agent()
    s.input=lambda msg:""
    assert s.setup_bitwarden(None)
    assert os.environ["SSH_AUTH_SOCK"]==str(sock)
    assert s.subprocess.run.call_args.kwargs["stdout"]==subprocess.DEVNULL
""")
        self.assertIn("no available keys", output)
        self.assertNotIn("private-comment", output)

    def test_fine_grained_token_clone_scopes_credentials_to_repo(self):
        self.write("helpers/git-credential-libsecret", "")
        self.py("""
import setup as s
s.choice=lambda title,opts:opts[2]
s.input=lambda prompt:"example/dots"
s.yes=lambda msg:True
real=s.run
commands=[]
def run(*cmd,**kw):
    commands.append(cmd)
    if cmd==("git","--exec-path"): return str(s.HOME/"helpers")
    if cmd[0]=="omarchy":return ""
    if "ls-remote" in cmd and "--get-url" in cmd: return cmd[-1]
    assert cmd[:7]==("git","-c","protocol.allow=never","-c","protocol.https.allow=always","clone","--bare") and cmd[-2]=="https://github.com/example/dots.git", cmd
    return real("git","clone","--bare",*cmd[7:-2],s.HOME/".dotfiles",cmd[-1],**kw)
s.run=run
repo=s.Repo(s.HOME/"other.git")
s.clone(repo,lambda msg:None)
assert commands[1]==("omarchy","launch","browser","https://github.com/settings/personal-access-tokens")
assert repo.git("config","--local","--get-all","credential.https://github.com.helper")=="\\nlibsecret"
assert repo.git("config","--local","--get","credential.https://github.com.useHttpPath")=="true"
assert not s.Repo().git("config","--get","credential.https://github.com.helper",check=False)
for invalid in ("user:pass@github.com/repo","../dots","name/..","owner/a/b"):
    s.input=lambda prompt:invalid
    try:s.token_remote()
    except ValueError:pass
    else:raise AssertionError("accepted invalid repository")
""")

    def test_checkout_and_backup(self):
        # A tracked path inside Git's directory must never be restored there.
        git = ["git", "--git-dir", self.repo, "--work-tree", self.home]
        self.write(".dotfiles/example", "keep local")
        self.cmd(*git, "add", ".dotfiles/example")
        self.cmd(*git, "commit", "-m", "Fixture with protected path")
        self.write(".dotfiles/example", "unchanged")
        clone = self.home / ".test"
        self.cmd("git", "clone", "--bare", self.repo, clone)
        self.write(".config/foo", "keep me")
        self.py("from setup import checkout,Repo; checkout(Repo('~/.test'),lambda message:None)")
        self.assertEqual((self.home / ".config/foo").read_text(), "one\n")
        self.assertEqual((self.home / ".dotfiles/example").read_text(), "unchanged")
        backups = list(self.home.glob(".local/state/omasync/backups/*/.config/foo"))
        self.assertEqual(backups[0].read_text(), "keep me")

    def test_profiles(self):
        config = self.write(
            ".config/omasync/config.toml", 'version=1\n[apps]\ninstall = [\n "test",\n]\n# retain\n'
        )
        self.write(".config/omasync/profiles/laptop.toml", '[apps]\nremove=["test"]\ninstall=["abc"]')
        self.fake_pacman(repository={"new": "new"})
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

    def test_examples_keep_profiles_without_bar(self):
        examples = {p.name: p.read_text() for p in (ROOT / "examples").glob("*.toml")}
        self.assertEqual(set(examples), {"config.toml", "desktop.toml", "laptop.toml", "local.toml"})
        for filename, text in examples.items():
            self.assertNotIn("bar", tomllib.loads(text), filename)
        for filename in ("desktop.toml", "laptop.toml"):
            self.write(f".config/omasync/profiles/{filename}", examples[filename])
        profiles = self.cli("profile", "list")["profiles"]
        self.assertIn("desktop", profiles)
        self.assertIn("laptop", profiles)
        for layer in (".config/omasync/config.toml", ".config/omasync/profiles/laptop.toml"):
            self.write(layer, '[bar]\nenable = ["omarchy.power"]\n')
            failure = self.cli("validate", fail=True)["failure"]
            self.assertIn("bar", failure)
            (self.home / layer).unlink()

    def test_profile_switch_preserves_layout_and_local_preferences(self):
        shell_text = '{"version":1,"bar":{"layout":{"right":[{"id":"example","type":"qml"}]}}}'
        prefs_text = '{"useDefaultInputDevice":false}'
        shell = self.write(".config/omarchy/shell.json", shell_text)
        prefs = self.write(".config/superwhisper/preferences.json", prefs_text)
        self.cli("add", str(shell))
        self.cli("checkpoint", "Track layout")
        self.assertNotIn("migrate", " ".join(self.cli("doctor")["findings"]))
        for name in ("desktop.toml", "laptop.toml"):
            self.write(
                f".config/omasync/profiles/{name}",
                "[notifications]\nremote_changes = false\n",
            )
        self.assertNotIn("drift", self.cli("status"))
        self.py("""
import configuration as c
c.apps.inventory = lambda config: []
for which in ("laptop", "desktop"):
    assert c.apply(which, lambda msg: None, lambda items: items)["profile"] == which
assert c.profile() == "desktop"
""")
        self.assertEqual(shell.read_text(), shell_text)
        self.assertEqual(prefs.read_text(), prefs_text)
        self.assertNotIn("split", self.cli("info"))
        shell.write_text(shell_text.replace("example", "omarchy.power"))
        changed = self.cli("status")["files"]
        self.assertEqual([row["name"] for row in changed], [".config/omarchy/shell.json"])
        self.assertIn("omarchy.power", self.cli("diff", ".config/omarchy/shell.json"))

    def test_local_settings_do_not_block_sync_or_checkpoint_push(self):
        remote = self.base / "origin"
        self.cmd("git", "init", "--bare", "-b", "main", remote)
        self.cmd("git", "--git-dir", self.repo, "remote", "add", "origin", remote)
        shell = self.write(".config/omarchy/shell.json", '{"version":1}')
        self.cli("add", str(shell))
        self.cli("checkpoint", "Track layout")
        self.cli("push", "--yes")
        self.write(".config/omasync/templates/shell.json", "invalid, must never be loaded")
        self.write(".config/superwhisper/preferences.json", '{"useDefaultInputDevice":true}')
        shell.write_text('{"version":1,"bar":{"layout":{}}}')
        self.write(".config/foo", "selected change")
        saved = self.cli("--yes", "checkpoint-push", "--", "Selected change", ".config/foo")
        self.assertEqual(self.cmd("git", "--git-dir", remote, "rev-parse", "HEAD").strip(), saved["id"])
        self.assertEqual(
            [r["name"] for r in self.cli("status")["files"]], [".config/omarchy/shell.json"]
        )
        self.cli("sync", "--yes")
        self.assertEqual(self.cli("status")["files"], [])
        self.assertEqual(self.cli("status")["ahead"], 0)
        self.assertEqual(
            self.cmd("git", "--git-dir", remote, "rev-parse", "HEAD").strip(),
            self.cmd("git", "--git-dir", self.repo, "rev-parse", "HEAD").strip(),
        )

    def test_dry_run(self):
        self.cli("discard", ".config/foo", "--dry-run")
        self.cli("settings", "checks", "30m", "--dry-run")
        self.assertFalse((self.home / ".config/omasync/local.toml").exists())
        self.assertFalse((self.home / ".config/omasync/config.toml").exists())
        self.assertEqual(tomllib.loads((ROOT / "examples/config.toml").read_text())["version"], 1)

    def test_plain_text(self):
        view = "\n".join(p.read_text() for p in ROOT.rglob("*.qml"))
        self.assertEqual(view.count("Text {"), view.count("textFormat: Text.PlainText"))
        self.assertNotIn("Text.AutoText", view)
        self.assertIn("text: Safe.tipText(message)", view)
        app_row = (ROOT / "components/AppRow.qml").read_text()
        self.assertIn("tooltipText: Safe.tipText(", app_row)
        self.assertIn('row.panel.t("tip.install").arg(row.displayLabel)', app_row)
        plugin = (ROOT / "Omasync.qml").read_text()
        manifest = json.loads((ROOT / "manifest.json").read_text())
        self.assertEqual(manifest["id"], "braydonw.omasync")
        self.assertEqual(manifest["entryPoints"]["barWidget"], "Omasync.qml")
        self.assertIn('moduleName: "braydonw.omasync"', plugin)
        self.assertIn('ipcTarget: "braydonw.omasync"', plugin)
        self.assertIn('return translations.t("status." + root.indicator)', plugin)
        self.assertIn('translations.t("status.dirtyBehind")', plugin)
        self.assertIn('translations.t("status.conflict")', plugin)
        shell_rc = (ROOT / "shell.bash").read_text()
        self.assertIn(" -o default omasync", shell_rc)
        self.assertIn(" changed ", shell_rc)
        self.assertIn(" edit ", shell_rc)
        self.assertNotIn("df()", shell_rc)
        self.assertNotIn("bar.run(", view)
        self.assertNotIn("shell=True", (ROOT / "lib/common.py").read_text())

    @unittest.skipUnless(shutil.which("node"), "Node is needed to run the QML JavaScript helper")
    def test_tooltip_text(self):
        helper = (ROOT / "components/Safe.js").read_text().removeprefix(".pragma library")
        value = 'Install & <img src="https://example.invalid/icon">\x01\x85\u202e\n' + "x" * 400
        result = self.cmd("node", "-e", helper + f"\nprocess.stdout.write(tipText({json.dumps(value)}))")
        self.assertEqual(len(result), 360)
        self.assertTrue(result.startswith('Install ＆ ‹img src="https://example.invalid/icon"›   \n'))
        self.assertNotIn("&", result)
        self.assertNotIn("\u202e", result)
        self.assertNotIn("\x85", result)

    def test_protected_path_never_in_diff(self):
        self.write(".config/gh/hosts.yml", "example-credential")
        self.cmd("git", "--git-dir", self.repo, "--work-tree", self.home, "add", ".config/gh/hosts.yml")
        self.assertNotIn("example-credential", self.cli("diff"))
        self.cli("diff", ".config/gh/hosts.yml", fail=True)
        self.cli("checkpoint", fail=True)

    def test_curated_install_and_source_override(self):
        result = self.py("""
import apps,json
from common import RunResult
apps.run=lambda *args,**kw: RunResult(0, b'pkg\\n', b'') if kw.get('return_result') else 'pkg'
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

    def test_node_conflict_uses_standalone_bitwarden(self):
        self.write(".config/omasync/config.toml", '[apps]\ninstall=["bitwarden-cli"]')
        self.py("""
import apps,configuration as c
from types import SimpleNamespace
apps.shutil=SimpleNamespace(which=lambda name:name)
apps.OM=apps.HOME/"stock"
apps.LOCAL_DB=apps.HOME/"pacman-local"
apps.APPLICATIONS=apps.HOME/"usr-apps"
apps.catalog=lambda:{}
apps.defaults=lambda:set()
apps.launchers=lambda:set()
provider="nodejs"
installed=False
calls=[]
from common import RunResult
def run(*args,**kw):
    global installed
    if args[:2]==("pacman","-Si"):
        info="Depends On      : nodejs-lts-jod  argon2  semver\\nOptional Deps : None"
        return RunResult(0, info.encode(), b"") if kw.get("return_result") else info
    if args[:2]==("pacman","-Qq"):return provider
    if args[0]=="pacman":return ""
    if args[:2]==("mise","which"):return "bitwarden" if installed else ""
    assert args==("mise","use","--path",str(apps.BW_MISE),"bitwarden@latest")
    calls.append(args)
    installed=True
apps.run=run
row=c.plan()[0]["app"]
for provider in ("nodejs-lts-jod",""):
    assert apps.command(row,"install")==["omarchy","pkg","add","bitwarden-cli"]
provider="nodejs"
assert not apps.node_conflict("Depends On : nodejs\\nOptional Deps : nodejs-lts-jod")
try: apps.command(dict(row,manual=True),"install")
except apps.InstallError:pass
else:raise AssertionError("overrode explicit package source")
assert apps.command(dict(row,aur=True),"install")[0]=="yay"
confirmed=[]
assert c.apply(None,confirmed.append,lambda items:items)["applied"]==1
assert len(calls)==1 and "standalone" in confirmed[0]
assert not c.plan()
assert apps.inventory(c.config())[0]["source"]=="mise"
assert not c.LOCAL.exists()
""")

    def test_install_failure_recovery(self):
        self.write(".config/omasync/config.toml", '[apps]\ninstall=["one","two"]')
        self.py("""
import apps,configuration as c
apps.OM=apps.HOME/"stock"
apps.LOCAL_DB=apps.HOME/"pacman-local"
apps.APPLICATIONS=apps.HOME/"usr-apps"
apps.catalog=lambda:{}
apps.defaults=lambda:set()
apps.launchers=lambda:set()
attempts=[]
from common import RunResult
def run(*args,**kw):
    if args[0]=="pacman":
        if args[1]=="-Si":
            return RunResult(0, b"package\\n", b"") if kw.get("return_result") else "package"
        return ""
    attempts.append(args[-1])
    if args[-1]=="one":raise ValueError("omarchy exited with 1")
apps.run=run
choose=lambda items:items
try:c.apply(None,lambda msg:None,choose)
except apps.InstallError:pass
else:raise AssertionError("ignored failure without consent")
assert attempts==["one"]
steps=iter(["retry","skip"])
result=c.apply(None,lambda msg:None,choose,lambda key,e:next(steps))
assert result["skipped"]==["one"] and result["applied"]==1
assert attempts==["one","one","one","two"] and not c.LOCAL.exists()
c.apply(None,lambda msg:None,choose,lambda key,e:"ignore")
assert c.config()["apps"]["install"]==["two"]
assert c.load(c.LOCAL)["apps"]["ignore"]==["one"]
assert c.load(c.SHARED)["apps"]["install"]==["one","two"]
""")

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

    def test_launcher_exec_targets(self):
        fixtures = {
            "web": (
                'Exec=omarchy-launch-webapp "https://user:secret@example.org/app?token=1#frag"',
                "web",
                "https://example.org/app",
                "",
            ),
            "web_chrome": (
                "Exec=/usr/bin/chromium --app=https://example.org/page?x=1",
                "web",
                "https://example.org/page",
                "",
            ),
            "web_unclear": ("Exec=omarchy-webapp-handler-demo %u", "web", "", ""),
            "tui": (
                "Exec=omarchy-launch-tui --app-id=demo btop --sort",
                "tui",
                "btop",
                "btop",
            ),
            "tui_omarchy": ("Exec=omarchy launch tui --app-id=demo btop", "tui", "btop", "btop"),
            "tui_secret_args": (
                "Exec=omarchy-launch-tui mpv https://user:secret@media.example/live?token=1 --key=secret",
                "tui",
                "mpv",
                "mpv",
            ),
            "tui_absolute": (
                "Exec=/opt/sample/bin/mytui --flag\nTerminal=true",
                "tui",
                "mytui",
                "/opt/sample/bin/mytui",
            ),
            "tui_field_code": (
                "Exec=xdg-terminal-exec --app-id=TUI.tile -e %f --password=sample",
                "tui",
                "",
                "",
            ),
            "tui_quoted_args": ('Exec="client --token=sample"\nTerminal=true', "tui", "", ""),
            "tui_zsh": ("Exec=xdg-terminal-exec --app-id=TUI.tile -e zsh", "tui", "", ""),
            "web_webhook_upper": (
                "Exec=omarchy-launch-webapp https://HOOKS.SLACK.COM:443/services/T01/B01/" + "sample",
                "web",
                "https://hooks.slack.com:443",
                "",
            ),
            "web_userinfo_token_upper": (
                "Exec=omarchy-launch-webapp https://"
                + "0123456789abcdef" * 2
                + "@sample.SENTRY.IO:443/1234",
                "web",
                "https://sample.sentry.io:443",
                "",
            ),
            "web_userinfo_token": (
                "Exec=omarchy-launch-webapp https://"
                + "0123456789abcdef" * 2
                + "@sample.sentry.io/1234",
                "web",
                "https://sample.sentry.io",
                "",
            ),
            "tui_env": ("Exec=env API_TOKEN=secret mytui\nTerminal=true", "tui", "", ""),
            "tui_shell": ("Exec=sh -c 'mytui; true'\nTerminal=true", "tui", "", ""),
            "web_webhook": (
                "Exec=omarchy-launch-webapp https://hooks.slack.com/services/T0SAMPLE/B0SAMPLE/"
                + "sample" * 4,
                "web",
                "https://hooks.slack.com",
                "",
            ),
            "tui_xdg": ("Exec=xdg-terminal-exec --app-id=TUI.tile -e gitui", "tui", "gitui", "gitui"),
            "tui_terminal": ("Exec=htop\nTerminal=true", "tui", "htop", "htop"),
            "tui_agent": (
                "Exec=omarchy-agent --pick",
                "tui",
                "omarchy-agent",
                "omarchy-agent",
            ),
            "tui_unclear": ("Exec=omarchy-launch-tui", "tui", "", ""),
            "system": ("Exec=foot %U", "native", "foot", "foot"),
            "system_wrapper": (
                "Exec=omarchy-launch-browser %U",
                "native",
                "omarchy-launch-browser",
                "omarchy-launch-browser",
            ),
            "system_unclear": ("Name=Broken\nNo Exec", "unknown", "", ""),
            "web_long": (
                "Exec=omarchy-launch-webapp https://example.org/" + "a" * 400,
                "web",
                "long",
                "",
            ),
        }
        for name, (body, _kind, _target, _program) in fixtures.items():
            self.write(f"{name}.desktop", f"[Desktop Entry]\n{body}\n")
        actual = json.loads(
            self.py("""
import apps, json
results = {}
for p in sorted(apps.HOME.glob("*.desktop")):
    kind = apps.launcher_type(p)
    target, program = apps.launcher_exec_target(
        p, "tui" if kind == "tui" else "web" if kind == "web" else "native"
    )
    results[p.stem] = [kind, target, program, len(target)]
print(json.dumps(results))
""")
        )
        for name, (_body, kind, target, program) in fixtures.items():
            with self.subTest(fixture=name):
                got_kind, got_target, got_program, target_len = actual[name]
                self.assertEqual(got_kind, kind)
                if target == "long":
                    self.assertLessEqual(target_len, 300)
                    self.assertTrue(got_target.startswith("https://example.org/"))
                else:
                    self.assertEqual(got_target, target)
                self.assertEqual(got_program, program)

    def test_mise_display_suffix_and_plain_name_lookup(self):
        self.write(".local/share/mise/installs/node/26.1.0/bin/node", "")
        self.write(".local/share/mise/installs/ruby/3.3.0/bin/ruby", "")
        self.write(".config/mise/conf.d/omasync-bitwarden.toml", '[tools]\nbitwarden = "latest"\n')
        self.write(
            "stock/default/omarchy/omarchy-menu.jsonc",
            json.dumps(
                {
                    "install.service.bitwarden": {
                        "label": "Bitwarden",
                        "action": "omarchy-install-and-launch Bitwarden bitwarden bitwarden",
                    },
                    **{
                        f"install.development.{env}": {
                            "label": label,
                            "action": f"omarchy-install-dev-env {env}",
                        }
                        for env, label in {
                            "node": "Node.js",
                            "ruby": "Ruby on Rails",
                            "rust": "Rust",
                            "python": "Python",
                            "laravel": "Laravel",
                        }.items()
                    },
                }
            ),
        )
        self.py("""
import json
import apps, configuration as c
apps.OM = apps.HOME / "stock"
apps.LOCAL_DB = apps.HOME / "pacman-local"
apps.APPLICATIONS = apps.HOME / "usr-apps"
apps._region = lambda: "global"
apps.defaults = lambda: set()
apps.catalog = lambda: {
    "dev-node": ("dev-env", ["dev-env", "node"], "node"),
    "dev-ruby": ("dev-env", ["dev-env", "ruby"], "ruby"),
    "dev-rust": ("dev-env", ["dev-env", "rust"], "rust"),
    "dev-ocaml": ("dev-env", ["dev-env", "ocaml"], "ocaml"),
    "dev-python": ("dev-env", ["dev-env", "python"], "python"),
    "dev-laravel": ("dev-env", ["dev-env", "laravel"], "laravel"),
}
apps.launchers = lambda: set()
def fake_run(*args, **kw):
    if args[:2] == ("pacman", "-Q"):
        return "nodejs 26.15.1-1"
    if args[:2] == ("pacman", "-Qqe"):
        return "nodejs"
    if args[:2] == ("mise", "which"):
        return "bitwarden"
    return ""
apps.run = fake_run
which = {"mise": "/usr/bin/mise", "rustc": "/usr/bin/rustc", "ocaml": "/usr/bin/ocaml", "laravel": "/usr/bin/laravel"}
apps.shutil.which = lambda cmd: which.get(cmd)
conf, prov = c.config_with_provenance()
rows = {r["name"]: r for r in apps.inventory(conf, "all", provenance=prov)}
assert rows["dev-node"]["display_name"] == "Node.js (mise)", rows["dev-node"]
assert rows["dev-node"]["name"] == "dev-node"
assert rows["dev-node"]["installed"] is True
assert "node.js" in rows["dev-node"]["search_aliases"]
assert "(mise)" not in " ".join(rows["dev-node"]["search_aliases"])
assert rows["dev-ruby"]["display_name"] == "Ruby on Rails (mise)", rows["dev-ruby"]
assert rows["dev-rust"]["display_name"] == "Rust", rows["dev-rust"]
assert rows["dev-rust"]["installed"] is True
assert rows["dev-laravel"]["display_name"] == "Laravel" and rows["dev-laravel"]["installed"] is True
pinned = json.loads(json.dumps(conf))
pinned.setdefault("apps", {})["packages"] = ["bitwarden-cli"]
pinned_rows = {r["name"]: r for r in apps.inventory(pinned, "all")}
assert pinned_rows["bitwarden-cli"]["display_name"] == "Bitwarden CLI", pinned_rows["bitwarden-cli"]
assert pinned_rows["bitwarden-cli"]["installed"] is False
assert rows["dev-python"]["display_name"] == "Python", rows["dev-python"]
assert rows["dev-python"]["installed"] is False
# Without a menu label, the command's own argument is shown.
assert rows["dev-ocaml"]["display_name"] == "ocaml", rows["dev-ocaml"]
assert rows["nodejs"]["display_name"] == "Node.js (pacman)", rows["nodejs"]
assert "(mise)" not in rows["nodejs"]["display_name"]
assert rows["bitwarden-cli"]["display_name"] == "Bitwarden CLI (mise)", rows["bitwarden-cli"]
assert rows["bitwarden-cli"]["name"] == "bitwarden-cli"
assert rows["bitwarden-cli"]["source"] == "mise"
assert apps.lookup(list(rows.values()), "Node.js")["name"] == "dev-node"
assert apps.lookup(list(rows.values()), "dev-node")["name"] == "dev-node"

def fake_run_installed(*args, **kw):
    if args[:2] == ("pacman", "-Q"):
        return "bitwarden-cli 2026.1-1\\nnodejs 26.15.1-1"
    if args[:2] == ("pacman", "-Qqe"):
        return "bitwarden-cli\\nnodejs"
    if args[:2] == ("mise", "which"):
        return "bitwarden"
    return ""
apps.run = fake_run_installed
rows = {r["name"]: r for r in apps.inventory(conf, "all", provenance=prov)}
assert rows["bitwarden-cli"]["display_name"] == "Bitwarden CLI", rows["bitwarden-cli"]
assert rows["bitwarden-cli"]["source"] != "mise"
""")

    def test_app_types_and_preferences_are_independent_of_installation(self):
        self.write("stock/applications/Maps.desktop", "[Desktop Entry]\nExec=omarchy-launch-webapp %u")
        self.write(
            ".local/share/applications/Monitor.desktop", "[Desktop Entry]\nExec=omarchy-launch-tui btop"
        )
        rows = self.py("""
import apps,json
apps.OM = apps.HOME/"stock"
apps.LOCAL_DB = apps.HOME/"pacman-local"
apps.APPLICATIONS = apps.HOME/"usr-apps"
apps.defaults = lambda: {"localsend","btop"}
apps.catalog = lambda: {}
apps.launchers = lambda: {"Maps","Monitor"}
apps.run = lambda *args,**kw: "localsend 1.0\\nbtop 1.0" if args[1]=="-Q" else ""
cfg={"apps":{"remove":["localsend"]},"launchers":{"omarchy":{"install":["Maps"]}}}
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

    def test_custom_web_capture_plan_repair_and_forget(self):
        self.write(".config/omasync/config.toml", "version=1\n# Preserve this comment\n")
        self.write(".config/omasync/profiles/laptop.toml", "[apps]\ninstall=[]\n")
        self.write(
            ".local/share/applications/Example.desktop",
            """[Desktop Entry]
Name=Example
Type=Application
Exec=omarchy-launch-webapp "https://example.org/a%%20b"
Icon=example
""",
        )
        icon = self.write(".local/share/icons/hicolor/256x256/apps/example.png", "")
        icon.write_bytes(
            base64.b64decode(
                "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII="
            )
        )
        result = self.py("""
import apps,configuration as c,launchers as l,json
from pathlib import Path
apps.OM=apps.HOME/"stock"
apps.defaults=lambda:set()
apps.catalog=lambda:{}
apps.launchers=lambda:set()
apps.run=lambda *a,**kw:""
calls=[]
def native(*args,**kw):
    if args[0]=="update-desktop-database":return
    calls.append(args[:4])
    dest=Path(kw['env']['HOME'])/'.local/share/applications/Example.desktop'
    dest.parent.mkdir(parents=True)
    dest.write_text('[Desktop Entry]\\nName=Example\\nType=Application\\nIcon=example\\nExec=omarchy-launch-webapp "https://example.org/a%%20b"\\n')
l.run=native
key="launcher:Example"
original=(l.ICONS/"example.png").read_bytes()
saved=c.remember(key,"install","shared")
assert c.plan()==[]
assert l.definitions(c.config())['Example'][1]['url']=='https://example.org/a%20b'
c.remember(key,"remove","laptop")
assert c.plan("laptop")[0]["kind"]=="remove" and not c.plan()
c.remember(key,"forget","laptop")
assert not c.plan("laptop")
file=l.DESKTOP/'Example.desktop'
file.write_text(file.read_text().replace("example.org","different.example"))
assert c.plan()[0]["app"]["change"]=="Launch target changed"
file.unlink()
(l.ICONS/'example.png').unlink()
assert c.plan()[0]["name"]==key
c.apply(None,lambda msg:None,lambda items:items)
assert not c.plan()
(l.ICONS/'example.png').write_bytes(b'corrupt')
assert c.plan()[0]["app"]["change"]
c.apply(None,lambda msg:None,lambda items:items)
assert not c.plan()
c.remember(key,"remove","shared")
c.apply(None,lambda msg:None,lambda items:items)
assert not file.exists() and not c.plan()
assert not (l.ICONS/'example.png').exists()
kept=l.HOME/saved["track_icon"]
assert kept.read_bytes()==original
assert c.remember(key,"forget","shared")["removed_icons"]==[saved["track_icon"]]
assert not kept.exists()
assert key not in [r["name"] for r in apps.inventory(c.config())]
print(json.dumps([saved["track_icon"],calls]))
""")
        path, calls = json.loads(result)
        self.assertEqual(path, ".config/omasync/icons/example.png")
        self.assertEqual(calls, [["omarchy", "webapp", "install", "Example"]] * 2)
        self.assertIn("# Preserve", (self.home / ".config/omasync/config.toml").read_text())

    def test_create_tui_and_local_favicon(self):
        self.py("""
import launchers as l,configuration as c
from pathlib import Path
calls=[]
def native(*args,**kw):
    if args[0]=="update-desktop-database":return
    calls.append(args)
    dest=Path(kw["env"]["HOME"])/".local/share/applications"/(args[3]+".desktop")
    dest.parent.mkdir(parents=True)
    dest.write_text("[Desktop Entry]")
l.run=native
l.favicon=lambda url: l.PNG+b"1234IHDR"+b"\\x00\\x00\\x00\\x01"*2
for args in [["web","Docs","https://example.org","","local"],["tui","Monitor","btop","terminal","shared","float"]]:
    l.create(args,["shared","local"],c.config(),lambda msg:None)
assert calls[1]==("omarchy","tui","install","Monitor","btop","float","terminal")
assert l.icon_source(l.definitions(c.config())["Docs"][1])==l.STATE/"icons/docs.png"
assert "Docs" not in c.SHARED.read_text()
assert not (c.CONFIG/"icons/docs.png").exists()
assert l.definitions(c.config())["Monitor"][1]["command"]=="btop"
""")

    def test_reject_unsafe_launchers(self):
        for title, url in [
            ("../Example", "https://example.org"),
            ("Docs", "file:///etc/passwd"),
            ("Docs", "https://secret@example.org/"),
            ("Docs", "https://example.org/\\nExec=bad"),
        ]:
            self.cli("apps", "create", "web", title, url, "browser", "--yes", fail=True)
        self.cli("apps", "create", "tui", "Test", "sh -c whoami", "terminal", "--yes", fail=True)
        self.assertFalse((self.home / ".config/omasync/config.toml").exists())
        self.write(
            ".local/share/applications/Test.desktop",
            "[Desktop Entry]\nName=Test\nType=Application\nIcon=test\nExec=sh -c 'echo test'\n",
        )
        self.write(
            ".config/omasync/config.toml", '[[launchers.web]]\nname="Test"\nurl="https://example.org"\n'
        )
        self.py("""
import launchers as l,configuration as c
assert not l.inspect_entry("Test")
row=l.metadata("Test",l.definitions(c.config())["Test"],True)
assert row["protected"] and row["change"]
""")
        self.write(
            ".config/omasync/config.toml",
            '[[launchers.web]]\nname="Test"\nurl="https://example.org"\nicon="../other.png"\n',
        )
        self.cli("validate", fail=True)

    def test_favicon_uses_only_origin_and_never_shares_local_override(self):
        self.write(
            ".config/omasync/local.toml",
            '[[launchers.web]]\nname="Docs"\nurl="https://private.example/"\n',
        )
        self.py("""
import configuration as c,launchers as l
from types import SimpleNamespace
c.apps.launchers=lambda:set()
calls=[]
def fetch(*args,**kw):
    calls.append(args[-1])
    return SimpleNamespace(returncode=0,stdout=b"not an image",stderr=b"")
l.run=fetch
assert l.favicon("https://example.org/path?query=private") is None
assert len(calls)==3 and all(url.startswith("https://example.org/") and "private" not in url for url in calls)
try: c.remember("launcher:Docs","install","shared")
except ValueError: pass
else: raise AssertionError("shared a local URL")
assert not c.SHARED.exists()
""")

    def test_interval_and_reminders_stay_above_custom_launchers(self):
        reminders = '# Local reminders\n[notifications]\nuncommitted_after = "2h"\n'
        for initial in ("", reminders, (ROOT / "examples/config.toml").read_text()):
            shared = self.write(".config/omasync/config.toml", initial)
            self.py("""
import launchers as l
from common import SHARED, atomic
for kind, entry in [
    ("web", {"name": "Docs", "url": "https://example.org"}),
    ("tui", {"name": "Stats", "command": "top"}),
]:
    atomic(SHARED, l.rewrite(SHARED, entry["name"], kind, entry))
""")
            self.cli("settings", "checks", "1h")
            self.py("""
import launchers as l
from common import SHARED, atomic
atomic(SHARED, l.rewrite(SHARED, "Docs", "web", {"name": "Docs", "url": "https://example.org/new"}))
""")
            self.cli("settings", "checks", "4h")
            text = shared.read_text()
            headers = [line for line in text.splitlines() if line.startswith("[")]
            expected = [line for line in initial.splitlines() if line.startswith("[")]
            if "[sync]" not in expected:
                expected.insert(0, "[sync]")
            self.assertEqual(headers, expected + ["[[launchers.web]]", "[[launchers.tui]]"])
            self.assertEqual(tomllib.loads(text)["sync"]["check_interval"], "4h")
            if initial == reminders:
                self.assertIn(reminders, text)

    def test_shared_interval_and_overrides(self):
        self.assertEqual(self.cli("info")["checks"], "30m")
        local = self.write(".config/omasync/local.toml", '[machine]\nprofile="laptop"\n')
        self.write(".config/omasync/profiles/laptop.toml", '[sync]\ncheck_interval="1h"')
        self.assertEqual(self.cli("settings", "checks", "4h"), {"checks": "1h", "sharedChecks": "4h"})
        shared = self.home / ".config/omasync/config.toml"
        self.assertEqual(tomllib.loads(shared.read_text()), {"sync": {"check_interval": "4h"}})
        self.assertNotIn("sync", tomllib.loads(local.read_text()))
        local.write_text(local.read_text() + '[sync]\ncheck_interval="off"')
        self.assertEqual(self.cli("settings")["checks"], "off")
        self.assertEqual(self.cli("info")["sharedChecks"], "4h")
        self.cmd(CLI, "tick")
        self.assertFalse((self.home / ".local/state/omasync/network.json").exists())
        self.assertTrue((self.home / ".local/state/omasync/status.json").exists())
        shared.write_text('[sync]\ncheck_interval="1m"')
        self.cli("validate", fail=True)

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

    def test_setup_tasks_merge_profiles_and_local(self):
        self.write(
            ".config/omasync/config.toml", '[setup]\nremove_preinstalls = true\nrun = ["shared-task"]\n'
        )
        self.write(".config/omasync/profiles/laptop.toml", '[setup]\nrun = ["laptop-task"]\n')
        self.write(".config/omasync/profiles/desktop.toml", '[setup]\nrun = ["desktop-task"]\n')
        self.write(
            ".config/omasync/local.toml",
            '[machine]\nprofile = "laptop"\n\n[setup]\nrun = ["local-task"]\n',
        )
        for task in ("shared-task", "laptop-task", "desktop-task", "local-task"):
            install = self.write(
                f".config/omasync/setup/{task}/install",
                f'#!/bin/sh\necho {task} >> "$HOME/marker"\n',
            )
            install.chmod(0o755)
        self.py("""
import configuration as c
from common import HOME
c.apps.inventory = lambda config: []
assert c.config("laptop")["setup"]["remove_preinstalls"] is True
assert c.config("laptop")["setup"]["run"] == ["shared-task", "laptop-task", "local-task"]
assert c.config("desktop")["setup"]["run"] == ["shared-task", "desktop-task", "local-task"]
for which, expected in [("laptop", ["shared-task", "laptop-task", "local-task"]),
                        ("desktop", ["shared-task", "desktop-task", "local-task"])]:
    rows = c.plan(which)
    assert sorted(row["name"] for row in rows if row["kind"] == "setup") == sorted(expected)
assert not (HOME / "marker").exists()
c.apply("laptop", lambda message: None, lambda items: items)
assert sorted((HOME / "marker").read_text().splitlines()) == [
    "laptop-task", "local-task", "shared-task"]
assert [row["name"] for row in c.plan("desktop")] == ["desktop-task"]
c.apply("desktop", lambda message: None, lambda items: items)
assert sorted((HOME / "marker").read_text().splitlines()) == [
    "desktop-task", "laptop-task", "local-task", "shared-task"]
assert c.profile() == "desktop" and not c.plan()
""")

    def test_setup_task_plan_execution_cancel_and_receipt(self):
        self.write(".config/omasync/config.toml", '[setup]\nrun = ["example"]\n')
        install = self.write(
            ".config/omasync/setup/example/install",
            '#!/bin/sh\nprintf "run\\n" >> "$HOME/marker"\n',
        )
        install.chmod(0o755)
        asset = self.write(".config/omasync/setup/example/files/asset.txt", "one\n")
        self.py(f"""
import importlib.machinery, importlib.util, configuration as c
from common import HOME
from pathlib import Path
from types import SimpleNamespace
c.apps.inventory = lambda config: []
marker = HOME / "marker"
def setup_rows(rows):
    return [(row["kind"], row["name"]) for row in rows if row["kind"] == "setup"]
assert setup_rows(c.plan()) == [("setup", "example")]
loader = importlib.machinery.SourceFileLoader("omasync_cli", {str(CLI)!r})
spec = importlib.util.spec_from_loader(loader.name, loader)
cli = importlib.util.module_from_spec(spec)
loader.exec_module(cli)
def run(module, command, args=(), dry=False):
    return module.main(SimpleNamespace(command=command, args=list(args), dry_run=dry, yes=True))
for command, args, dry in (("plan", [], False), ("apply", [], True),
                           ("profile", ["use", "shared"], True)):
    assert setup_rows(run(cli, command, args, dry)) == [("setup", "example")]
assert not marker.exists()
assert run(cli, "status")["profile"] == "shared"
assert run(cli, "doctor")["profile"] == "shared"
assert not marker.exists()
try:
    run(cli, "apply")
except ValueError as error:
    assert "without --yes" in str(error)
else:
    raise AssertionError("unattended task execution")
def canceled(items):
    raise ValueError("Canceled")
for choose in (canceled, lambda items: []):
    try:
        c.apply(None, lambda message: None, choose)
    except ValueError:
        pass
    assert not marker.exists()
c.apply(None, lambda message: None, lambda items: items)
assert marker.read_text().splitlines() == ["run"]
assert not c.plan()
c.apply(None, lambda message: None, lambda items: items)
assert marker.read_text().splitlines() == ["run"]
Path({str(asset)!r}).write_text("two\\n")
assert setup_rows(c.plan()) == [("setup", "example")]
c.apply(None, lambda message: None, lambda items: items)
assert marker.read_text().splitlines() == ["run", "run"]
assert not c.plan()
assert sorted(p.name for p in (HOME / ".config/omasync/setup/example").rglob("*")) == [
    "asset.txt", "files", "install"]
""")
        self.py("""
import configuration as c
from common import HOME
c.apps.inventory = lambda config: []
assert not c.plan()
c.apply(None, lambda message: None, lambda items: items)
assert (HOME / "marker").read_text().splitlines() == ["run", "run"]
""")

    def test_setup_task_failure_leaves_task_for_retry(self):
        self.write(".config/omasync/config.toml", '[setup]\nrun = ["example"]\n')
        install = self.write(
            ".config/omasync/setup/example/install",
            '#!/bin/sh\nprintf "run\\n" >> "$HOME/marker"\ntest -f "$HOME/allow"\n',
        )
        install.chmod(0o755)
        self.py("""
import configuration as c
from common import HOME
c.apps.inventory = lambda config: []
def setup_names(rows):
    return [row["name"] for row in rows if row["kind"] == "setup"]
failed = False
try:
    c.apply(None, lambda message: None, lambda items: items)
except Exception:
    failed = True
assert failed, "failed setup task was reported as successful"
assert (HOME / "marker").read_text().splitlines() == ["run"]
assert setup_names(c.plan()) == ["example"]
(HOME / "allow").write_text("")
c.apply(None, lambda message: None, lambda items: items)
assert (HOME / "marker").read_text().splitlines() == ["run", "run"]
assert not c.plan()
""")

    def test_setup_task_requires_packages_and_rechecks_choice(self):
        self.write(".config/omasync/config.toml", '[setup]\nrun = ["example"]\n')
        install = self.write(
            ".config/omasync/setup/example/install",
            '#!/bin/sh\nprintf "run\\n" >> "$HOME/marker"\n',
        )
        install.chmod(0o755)
        self.write(".config/omasync/setup/example/packages", "missing-dependency\n")
        fakebin = self.base / "fakebin"
        fakebin.mkdir()
        pacman = fakebin / "pacman"
        pacman.write_text("#!/bin/sh\nexit 1\n")
        pacman.chmod(0o755)
        self.env["PATH"] = str(fakebin) + os.pathsep + self.env["PATH"]
        self.py("""
import configuration as c
from common import HOME
c.apps.inventory = lambda config: []
try:
    c.apply(None, lambda message: None, lambda items: items)
except Exception:
    pass
assert not (HOME / "marker").exists(), "executed with a missing package dependency"
(HOME / ".config/omasync/setup/example/packages").unlink()
c.apply(None, lambda message: None, lambda items: items)
assert (HOME / "marker").read_text().splitlines() == ["run"]
assert not c.plan()
(HOME / "marker").unlink()
(HOME / ".config/omasync/setup/example/asset.txt").write_text("reviewed\\n")
called = []
def changed(items):
    called.append(items)
    task = HOME / ".config/omasync/setup/example"
    (task / "asset.txt").write_text("changed after choice\\n")
    return items
try:
    c.apply(None, lambda message: None, changed)
except Exception:
    pass
assert called, "changed setup task was not offered for selection"
assert not (HOME / "marker").exists(), "executed after the task changed since choice"
c.apply(None, lambda message: None, lambda items: items)
assert (HOME / "marker").read_text().splitlines() == ["run"]
""")

    def test_desktop_wizard_installs_packages_before_tasks(self):
        self.write(".config/omasync/config.toml", "")
        self.write(
            ".config/omasync/profiles/desktop.toml",
            '[apps]\ninstall = ["example"]\n[setup]\nrun = ["example"]\n',
        )
        self.write(".config/omasync/setup/example/packages", "example\n")
        self.write(
            ".config/omasync/setup/example/install",
            '#!/bin/sh\ntest -f "$HOME/installed" && echo task >> "$HOME/order"\n',
        ).chmod(0o755)
        pacman = self.write("bin/pacman", '#!/bin/sh\ntest -f "$HOME/installed" && echo "example 1"\n')
        pacman.chmod(0o755)
        self.env["PATH"] = str(pacman.parent) + os.pathsep + self.env["PATH"]
        self.py("""
import setup as s, configuration as c
from common import HOME
s.choice = lambda prompt, options: "desktop"
s.yes = lambda prompt: False
s.commit_identity = lambda repo: None
s.configure_hostname = lambda confirm: None
c.audit = lambda save: None
c.apps.inventory = lambda cfg: [dict(name="example", desired="install", installed=(HOME/"installed").exists())]
def install(app, action, confirm):
    assert action == "install"
    (HOME/"installed").touch()
    with (HOME/"order").open("a") as out: print("package", file=out)
c.apps.apply = install
for _ in range(2):
    s.wizard(lambda message:None, lambda items:items)
    assert not c.plan()
    (HOME/"installed").unlink()
assert (HOME/"order").read_text().splitlines()==["package","task"]*2
""")

    def test_setup_service_health_is_read_only(self):
        self.write(".config/omasync/config.toml", '[setup]\nrun = ["example"]\n')
        script = self.write(
            ".config/omasync/setup/example/install", '#!/bin/sh\necho run >> "$HOME/ran"\n'
        )
        script.chmod(0o755)
        self.write(".config/omasync/setup/example/services", "example.service\n")
        fake = self.write(
            "bin/systemctl",
            '#!/bin/sh\ncase "$1" in\n'
            '  is-enabled) test -f "$HOME/enabled" && echo enabled;;\n'
            '  is-active) test -f "$HOME/active" && echo active;;\n'
            '  *) echo unexpected >> "$HOME/ran"; exit 1;;\nesac\n',
        )
        fake.chmod(0o755)
        self.env["PATH"] = str(fake.parent) + os.pathsep + self.env["PATH"]
        self.py("""
import configuration as c
from common import HOME
c.apps.inventory = lambda config: []
for flag in ("enabled","active"):
    (HOME / flag).touch()
c.apply(None, lambda msg:None, lambda items:items)
assert not c.plan()
for flag in ("enabled","active"):
    (HOME / flag).unlink()
    assert [r["kind"] for r in c.plan()]==["setup"]
    (HOME / flag).touch()
assert (HOME / "ran").read_text().splitlines()==["run"]
""")

    def test_doctor_checks_active_tasks_and_validate_checks_all_profiles(self):
        self.write(".config/omasync/profiles/desktop.toml", '[setup]\nrun = ["example"]\n')
        self.assertEqual(self.cli("doctor")["profile"], "shared")
        self.assertIn("example", self.cli("validate", fail=True)["failure"])
        self.write(".config/omasync/local.toml", '[machine]\nprofile = "desktop"\n')
        self.assertIn("example", self.cli("doctor", fail=True)["failure"])
        self.write(".config/omasync/setup/example/install", "#!/bin/sh\nexit 1\n").chmod(0o755)
        self.assertTrue(self.cli("validate")["valid"])
        self.assertEqual(self.cli("doctor")["profile"], "desktop")

    def test_setup_task_rejects_unsafe_paths_and_symlinks(self):
        self.py("""
import os, shutil, configuration as c
from common import HOME
c.apps.inventory = lambda config: []
base = HOME / ".config/omasync/setup"
config = HOME / ".config/omasync/config.toml"
config.parent.mkdir(parents=True, exist_ok=True)
marker = HOME / "marker"
script = '#!/bin/sh\\nprintf "run\\\\n" >> "$HOME/marker"\\n'
outside = HOME / "outside-install"
outside.write_text(script)
outside.chmod(0o755)
def reset():
    if base.is_symlink():
        base.unlink()
    elif base.exists():
        shutil.rmtree(base)
    base.mkdir(parents=True)
def task():
    path = base / "example"
    path.mkdir(parents=True)
    install = path / "install"
    install.write_text(script)
    install.chmod(0o755)
    return path
def rejected(label):
    try:
        rows = c.plan()
        if any(row["kind"] == "setup" for row in rows):
            c.apply(None, lambda message: None, lambda items: items)
    except Exception:
        return
    raise AssertionError("accepted " + label)
for name in ("../example", "folder/example", "/tmp/example", "."):
    config.write_text('[setup]\\nrun = [' + repr(name) + ']\\n')
    try:
        c.plan()
    except Exception:
        pass
    else:
        raise AssertionError("accepted traversal name " + repr(name))
config.write_text('[setup]\\nrun = ["example"]\\n')
reset()
outside_dir = HOME / "outside-task"
outside_dir.mkdir()
(outside_dir / "install").write_text(script)
(outside_dir / "install").chmod(0o755)
(base / "example").symlink_to(outside_dir, target_is_directory=True)
rejected("symlinked task directory")
assert not marker.exists()
reset(); path = task()
(path / "install").unlink()
(path / "install").symlink_to(outside)
rejected("symlinked install")
assert not marker.exists()
reset(); path = task()
secret = HOME / "outside-asset"
secret.write_text("example")
(path / "asset.txt").symlink_to(secret)
rejected("symlinked asset")
assert not marker.exists()
reset(); path = task()
packages = HOME / "outside-packages"
packages.write_text("bash\\n")
(path / "packages").symlink_to(packages)
rejected("symlinked packages")
assert not marker.exists()
reset(); path = task()
(path / "install").unlink()
os.mkfifo(path / "install", 0o755)
rejected("special install file")
assert not marker.exists()
reset(); path = task()
os.mkfifo(path / "data")
rejected("special asset file")
assert not marker.exists()
""")

    def test_enriched_inventory_and_user_view(self):
        menu = {
            "install.service.bitwarden": {
                "label": "Bitwarden",
                "action": 'omarchy-install-and-launch "Bitwarden" "bitwarden bitwarden-cli" "bitwarden-desktop"',
            },
            "install.service.sample-curated": {
                "label": "Sample Curated",
                "action": "omarchy-pkg-add-curated sample-curated",
            },
            "install.service.cn-only": {
                "label": "CN Only",
                "when": "omarchy-region-cn",
                "action": "omarchy-pkg-add-curated cn-only-pkg",
            },
            "install.ai.cli.ollama": {
                "label": "Ollama",
                "action": "omarchy-install-ai-cli ollama",
            },
        }
        self.write("stock/default/omarchy/omarchy-menu.jsonc", json.dumps(menu))
        for title, exec_line in (
            ("Google Maps", "omarchy-launch-webapp https://maps.example/"),
            ("foot", "foot"),
        ):
            self.write(f"stock/applications/{title}.desktop", f"[Desktop Entry]\nExec={exec_line}\n")
        self.write(
            ".local/share/applications/Docs.desktop",
            "[Desktop Entry]\nName=Docs\nType=Application\nExec=omarchy-launch-webapp https://docs.example/\nIcon=web-browser\n",
        )
        self.write(
            ".local/share/applications/Unlisted.desktop",
            "[Desktop Entry]\nName=Unlisted\nType=Application\nExec=omarchy-launch-tui htop\nIcon=utilities-terminal\n",
        )
        self.write(
            ".config/omasync/config.toml",
            '[apps]\ninstall = ["absent-wanted", "sample-curated"]\nremove = ["localsend"]\n'
            'ignore = ["ignored-pkg"]\n'
            '[launchers.omarchy]\nremove = ["Google Maps"]\nignore = ["Ignored Web"]\n'
            '[[launchers.web]]\nname = "Docs"\nurl = "https://docs.example/"\n'
            '[[launchers.tui]]\nname = "Remote TUI"\ncommand = "top"\n',
        )
        self.write(
            ".local/share/applications/Ignored Web.desktop",
            "[Desktop Entry]\nName=Ignored Web\nType=Application\nExec=omarchy-launch-webapp https://ig.example/\nIcon=web-browser\n",
        )
        self.py("""
import apps, configuration as c
apps.OM = apps.HOME / "stock"
apps.LOCAL_DB = apps.HOME / "pacman-local"
apps.APPLICATIONS = apps.HOME / "usr-apps"
apps._region = lambda: "global"
apps.defaults = lambda: {"localsend", "btop"}
apps.catalog = lambda: {"firefox": ("browser", ["browser", "firefox"], "firefox")}
apps.launchers = lambda: {"Google Maps", "foot"}
def fake_run(*args, **kw):
    if args[:2] == ("pacman", "-Q"):
        return "localsend 1.0\\nbtop 1.0\\nignored-pkg 1.0\\nextra-pkg 2.0"
    if args[:2] == ("pacman", "-Qqe"):
        return "localsend\\nbtop\\nignored-pkg\\nextra-pkg"
    return ""
apps.run = fake_run

conf, prov = c.config_with_provenance()
all_rows = {r["name"]: r for r in apps.inventory(conf, "all", provenance=prov)}
expected_keys = {
    "display_name", "category_path", "search_aliases", "preference_scope",
    "preference_scopes", "installer_kind", "installer_packages", "note",
}
for r in all_rows.values():
    assert expected_keys <= set(r), f"Missing keys on {r['name']}"

# Non-eligible region and manual ollama metadata hidden when absent and unconfigured.
assert "cn-only-pkg" not in all_rows
assert "ollama" not in all_rows

# Bitwarden curated metadata & note.
bw = all_rows["bitwarden"]
assert bw["display_name"] == "Bitwarden"
assert bw["category_path"] == ["service"]
assert bw["installer_kind"] == "curated"
assert bw["installer_packages"] == ["bitwarden"]
assert bw["source"] == "Omarchy"
assert "Bitwarden CLI" in bw["note"]

# Stock web app vs stock internal launcher vs custom web/tui launchers.
assert all_rows["launcher:Google Maps"]["category_path"] == ["launchers", "web"]
assert all_rows["launcher:Google Maps"]["stock_launcher"]
assert not all_rows["launcher:Docs"]["stock_launcher"]
assert all_rows["launcher:Google Maps"]["installer_kind"] == "launcher"
assert all_rows["launcher:Google Maps"]["preference_scope"] == "shared"
assert all_rows["launcher:foot"]["category_path"] == ["launchers", "system"]
assert all_rows["launcher:Docs"]["category_path"] == ["launchers", "web"]
assert all_rows["launcher:Docs"]["installer_kind"] == "custom_launcher"
assert all_rows["launcher:Remote TUI"]["category_path"] == ["launchers", "tui"]
assert all_rows["launcher:Remote TUI"]["installer_kind"] == "custom_launcher"

# Catalog includes eligible curated items and routes, excludes launchers and ollama.
cat_rows = {r["name"]: r for r in apps.inventory(conf, "catalog", provenance=prov)}
assert "firefox" in cat_rows and "sample-curated" in cat_rows and "bitwarden" in cat_rows
assert "ollama" not in cat_rows and "cn-only-pkg" not in cat_rows
assert not any(name.startswith("launcher:") for name in cat_rows)

# Widened user ("My apps") view includes absent Keep installed and managed built-ins.
user_rows = {r["name"]: r for r in apps.inventory(conf, "user", provenance=prov)}
assert {
    "absent-wanted", "sample-curated", "localsend", "extra-pkg", "ignored-pkg",
    "launcher:Google Maps", "launcher:Docs", "launcher:Remote TUI", "launcher:Unlisted",
} <= set(user_rows)
assert "firefox" not in user_rows
assert "btop" not in user_rows
assert "launcher:foot" not in user_rows

# Unmanaged remains unchanged: excludes managed and ignored items.
unmanaged = {r["name"] for r in apps.inventory(conf, "unmanaged", provenance=prov)}
# Omasync cannot manage the unrecognized shortcut, so it is not listed.
assert unmanaged == {"extra-pkg"}
""")

    def test_preference_provenance_and_ignore_clearing(self):
        self.write(
            ".config/omasync/config.toml",
            '[apps]\ninstall = ["cli-basecamp", "alpha", "beta", "gamma"]\n'
            'remove = ["localsend"]\n'
            '[launchers.omarchy]\ninstall = ["Maps"]\n'
            '[[launchers.web]]\nname = "Docs"\nurl = "https://shared.example/"\n',
        )
        self.write(
            ".config/omasync/profiles/laptop.toml",
            '[apps]\nremove = ["alpha"]\nignore = ["beta"]\n'
            'install = ["vscode"]\n'
            '[[launchers.web]]\nname = "Docs"\nurl = "https://laptop.example/"\n',
        )
        self.write(
            ".config/omasync/local.toml",
            '[machine]\nprofile = "laptop"\n'
            '[apps]\ninstall = ["beta"]\nignore = ["gamma"]\n'
            '[launchers.omarchy]\nignore = ["Maps"]\n',
        )
        self.py("""
import apps, configuration as c
apps.OM = apps.HOME / "stock"
apps.LOCAL_DB = apps.HOME / "pacman-local"
apps.APPLICATIONS = apps.HOME / "usr-apps"
apps.defaults = lambda: {"localsend"}
apps.catalog = lambda: {
    "cli-basecamp": ("cli", ["cli", "basecamp"], "basecamp"),
    "visual-studio-code-bin": ("editor", ["editor", "vscode"], "vscode"),
}
apps.launchers = lambda: {"Maps"}
apps.subprocess.run = lambda *args, **kw: (_ for _ in ()).throw(AssertionError(f"unexpected subprocess call: {args}"))
apps.run = lambda *args, **kw: "gamma 1.0\\nlocalsend 1.0" if args[:2] == ("pacman", "-Q") else "gamma\\nlocalsend" if args[:2] == ("pacman", "-Qqe") else ""
conf, prov = c.config_with_provenance("laptop")
assert prov["basecamp-cli"] == {
    "actions_by_scope": {"shared": "install"},
    "scope": "shared", "scopes": ["shared"], "inherited_scope": "", "inherited_action": ""
}
assert prov["visual-studio-code-bin"] == {
    "actions_by_scope": {"laptop": "install"},
    "scope": "laptop", "scopes": ["laptop"], "inherited_scope": "", "inherited_action": ""
}
assert prov["alpha"] == {
    "actions_by_scope": {"shared": "install", "laptop": "remove"},
    "scope": "laptop", "scopes": ["shared", "laptop"], "inherited_scope": "shared", "inherited_action": "install"
}
assert prov["beta"] == {
    "actions_by_scope": {"shared": "install", "laptop": "ignore", "local": "install"},
    "scope": "local", "scopes": ["shared", "local"], "inherited_scope": "laptop", "inherited_action": "ignore"
}
assert prov["gamma"] == {
    "actions_by_scope": {"shared": "install", "local": "ignore"},
    "scope": "", "scopes": ["shared"], "inherited_scope": "", "inherited_action": ""
}
assert prov["launcher:Maps"] == {
    "actions_by_scope": {"shared": "install", "local": "ignore"},
    "scope": "", "scopes": ["shared"], "inherited_scope": "", "inherited_action": ""
}
assert prov["launcher:Docs"] == {
    "actions_by_scope": {"shared": "install", "laptop": "install"},
    "scope": "laptop", "scopes": ["shared", "laptop"], "inherited_scope": "shared", "inherited_action": "install"
}
# Never leak raw URLs or layer contents into provenance.
assert "https://" not in repr(prov)

rows = {r["name"]: r for r in apps.inventory(conf, "all", provenance=prov)}
assert rows["gamma"]["desired"] == ""
assert rows["gamma"]["preference_scope"] == ""
assert rows["gamma"]["preference_scopes"] == ["shared"]
assert rows["gamma"]["inherited_scope"] == ""
assert rows["gamma"]["inherited_action"] == ""
assert rows["alpha"]["preference_scope"] == "laptop"
assert rows["alpha"]["preference_scopes"] == ["shared", "laptop"]
assert rows["alpha"]["inherited_scope"] == "shared"
assert rows["alpha"]["inherited_action"] == "install"
assert rows["beta"]["preference_scope"] == "local"
assert rows["beta"]["inherited_scope"] == "laptop"
assert rows["beta"]["inherited_action"] == "ignore"
assert rows["basecamp-cli"]["preference_scope"] == "shared"
assert rows["visual-studio-code-bin"]["preference_scope"] == "laptop"
assert rows["launcher:Maps"]["preference_scope"] == ""
assert rows["launcher:Maps"]["preference_scopes"] == ["shared"]
unmanaged = {r["name"] for r in apps.inventory(conf, "unmanaged", provenance=prov)}
assert "gamma" not in unmanaged

# Clearing local on beta actually falls through to laptop's ignore, suppressing shared's install.
c.remember("beta", "forget", "local")
conf2, prov2 = c.config_with_provenance("laptop")
assert prov2["beta"] == {
    "actions_by_scope": {"shared":"install", "laptop":"ignore"},
    "scope": "", "scopes": ["shared"], "inherited_scope": "", "inherited_action": ""
}
apps.run = lambda *args, **kw: "beta 1.0\\ngamma 1.0\\nlocalsend 1.0" if args[:2] == ("pacman", "-Q") else "beta\\ngamma\\nlocalsend" if args[:2] == ("pacman", "-Qqe") else ""
rows2 = {r["name"]: r for r in apps.inventory(conf2, "all", provenance=prov2)}
assert rows2["beta"]["desired"] == ""
assert rows2["beta"]["preference_scope"] == ""
assert rows2["beta"]["preference_scopes"] == ["shared"]
assert rows2["beta"]["inherited_scope"] == ""
assert rows2["beta"]["inherited_action"] == ""
""")

    def test_curated_menu_install_and_overrides(self):
        self.py("""
import apps
from common import RunResult
from types import SimpleNamespace
row = {
    "name": "sample-pkg",
    "route": [],
    "installer_kind": "curated",
    "installer_packages": ["sample-pkg", "sample-extra"],
    "manual": False,
    "aur": False,
}
import io, tarfile
db_dir = apps.HOME / "sync-db"
db_dir.mkdir(exist_ok=True)
buf = io.BytesIO()
with tarfile.open(fileobj=buf, mode="w:gz") as tf:
    payload = b"%NAME%\\nsample\\n"
    info = tarfile.TarInfo("sample-1.0-1/desc")
    info.size = len(payload)
    tf.addfile(info, io.BytesIO(payload))
db_bytes = buf.getvalue()
for db in ("core.db", "extra.db"):
    (db_dir / db).write_bytes(db_bytes)
apps.SYNC_DB = db_dir
apps.shutil = SimpleNamespace(which=lambda exe: "/usr/bin/" + exe if exe == "omarchy-pkg-add-curated" else None)
apps.run = lambda *args, **kw: (
    RunResult(0, b"repo-info\\n", b"") if kw.get("return_result") else "repo-info"
) if args[:2] == ("pacman", "-Si") else ""
assert apps.command(row, "install") == ["omarchy-pkg-add-curated", "sample-pkg", "sample-extra"]

# Fallback when helper is absent.
apps.shutil = SimpleNamespace(which=lambda exe: None)
assert apps.command(row, "install") == ["omarchy", "pkg", "add", "sample-pkg", "sample-extra"]

# Fallback to AUR when absent from sync repos (keeps all curated packages).
apps.run = lambda *args, **kw: (
    RunResult(1, b"", f"error: package '{args[-1]}' was not found\\n".encode())
    if kw.get("return_result")
    else ""
)
assert apps.command(row, "install") == ["yay", "-Sa", "--", "sample-pkg", "sample-extra"]

# Explicit apps.packages / apps.aur overrides take precedence over curated helper.
apps.shutil = SimpleNamespace(which=lambda exe: "/usr/bin/" + exe)
apps.run = lambda *args, **kw: (
    RunResult(0, b"repo-info\\n", b"") if kw.get("return_result") else "repo-info"
) if args[:2] == ("pacman", "-Si") else ""
assert apps.command(dict(row, manual=True), "install") == ["omarchy", "pkg", "add", "sample-pkg"]
assert apps.command(dict(row, aur=True), "install") == ["yay", "-Sa", "--", "sample-pkg"]

# Manual menu-only metadata refuses automated install.
try:
    apps.command(dict(row, name="ollama", installer_kind="manual", installer_packages=[]), "install")
except ValueError as exc:
    assert "manually" in str(exc).lower()
else:
    raise AssertionError("expected manual install refusal")
""")

    def test_bitwarden_herdr_independence_and_split_detection(self):
        menu = {
            "install.service.bitwarden": {
                "label": "Bitwarden",
                "action": 'omarchy-install-and-launch "Bitwarden" "bitwarden bitwarden-cli" "bitwarden-desktop"',
            },
            "install.ai.desktop.herdr": {
                "label": "Herdr",
                "action": "omarchy-install-ai-herdr",
            },
        }
        self.write("stock/default/omarchy/omarchy-menu.jsonc", json.dumps(menu))
        self.write(
            "stock/applications/Herdr.desktop", "[Desktop Entry]\nExec=omarchy-launch-tui herdr\n"
        )
        self.write(".config/mise/conf.d/omasync-bitwarden.toml", '[tools]\nbitwarden = "latest"\n')
        self.write(
            ".config/omasync/config.toml",
            '[apps]\ninstall = ["bitwarden", "herdr"]\n[launchers.omarchy]\nremove = ["Herdr"]\n',
        )
        self.write(".local/share/herdr-app/herdr-app", "")
        self.write(".local/share/applications/Xbox Cloud Gaming.desktop", "[Desktop Entry]\n")
        for f in (
            "Microsoft Outlook.desktop",
            "Microsoft Word.desktop",
            "Microsoft Excel.desktop",
            "Microsoft PowerPoint.desktop",
            "Microsoft Teams.desktop",
            "Microsoft OneDrive.desktop",
        ):
            self.write(f".local/share/applications/{f}", "[Desktop Entry]\n")
        (self.home / "Games/battlenet").mkdir(parents=True)
        self.py("""
import apps, configuration as c
from types import SimpleNamespace
apps.OM = apps.HOME / "stock"
apps.LOCAL_DB = apps.HOME / "pacman-local"
apps.APPLICATIONS = apps.HOME / "usr-apps"
apps._region = lambda: "global"
apps.defaults = lambda: set()
apps.launchers = lambda: {"Herdr"}
apps.catalog = lambda: {
    "herdr": ("ai", ["ai", "herdr"], "herdr"),
    "t3code-bin": ("ai", ["ai", "t3", "code"], "t3-code"),
    "hermes": ("ai", ["ai", "hermes"], "hermes"),
    "cli-basecamp": ("cli", ["cli", "basecamp"], "basecamp"),
    "cli-hey": ("cli", ["cli", "hey"], "hey"),
    "xbox-cloud": ("gaming", ["gaming", "xbox-cloud"], "xbox-cloud"),
    "umu-launcher": ("gaming", ["gaming", "battlenet"], "battlenet"),
    "microsoft": ("service", ["service", "microsoft"], "microsoft"),
}
apps.shutil = SimpleNamespace(
    which=lambda exe: "/usr/bin/" + exe if exe in ("mise", "basecamp", "hey", "hermes-desktop") else None
)
def fake_run(*args, **kw):
    if args[:2] == ("pacman", "-Q"):
        return "herdr 1.0\\nt3code-nightly-bin 0.9"
    if args[:2] == ("pacman", "-Qqe"):
        return "herdr\\nt3code-nightly-bin"
    if args[:2] == ("mise", "which"):
        return "bitwarden"
    return ""
apps.run = fake_run

conf, prov = c.config_with_provenance()
rows = {r["name"]: r for r in apps.inventory(conf, "all", provenance=prov)}
assert rows["bitwarden"]["desired"] == "install"
assert rows["bitwarden"]["installed"] is False
assert rows["bitwarden-cli"]["desired"] == ""
assert rows["bitwarden-cli"]["installed"] is True
assert rows["bitwarden-cli"]["source"] == "mise"
assert rows["bitwarden-cli"]["installer_kind"] == "mise"

assert rows["herdr"]["desired"] == "install"
assert rows["herdr"]["installed"] is True
assert rows["ai-herdr-desktop"]["desired"] == ""
assert rows["ai-herdr-desktop"]["installed"] is True
assert rows["ai-herdr-desktop"]["category_path"] == ["ai", "desktop"]
assert rows["launcher:Herdr"]["desired"] == "remove"

assert rows["t3code-bin"]["installed"] is True
assert rows["hermes-desktop"]["installed"] is True
assert rows["basecamp-cli"]["installed"] is True
assert rows["hey-cli"]["installed"] is True
assert rows["xbox-cloud"]["installed"] is True
assert rows["battlenet"]["installed"] is True
assert "umu-launcher" not in rows
assert rows["microsoft"]["installed"] is True

assert apps.lookup(list(rows.values()), "cli-basecamp")["name"] == "basecamp-cli"
assert apps.lookup(list(rows.values()), "cli-hey")["name"] == "hey-cli"
assert apps.lookup(list(rows.values()), "hermes")["name"] == "hermes-desktop"
assert apps.lookup(list(rows.values()), "herdr")["name"] == "herdr"
assert apps.lookup(list(rows.values()), "ai-herdr-desktop")["name"] == "ai-herdr-desktop"
""")

    def test_baseline_catalog_unchanged_by_menu_only_items(self):
        self.write(
            "stock/default/omarchy/omarchy-menu.jsonc",
            json.dumps(
                {
                    "install.service.bitwarden": {
                        "label": "Bitwarden",
                        "action": 'omarchy-install-and-launch "Bitwarden" "bitwarden" "bitwarden-desktop"',
                    },
                    "install.service.menu-extra": {
                        "label": "Menu Extra",
                        "action": "omarchy-pkg-add-curated menu-extra",
                    },
                }
            ),
        )
        self.py("""
import apps, configuration as c
apps.OM = apps.HOME / "stock"
apps.LOCAL_DB = apps.HOME / "pacman-local"
apps.APPLICATIONS = apps.HOME / "usr-apps"
apps._region = lambda: "global"
apps.defaults = lambda: set()
apps.launchers = lambda: set()
apps.catalog = lambda: {
    "firefox": ("browser", ["browser", "firefox"], "firefox"),
    "cli-basecamp": ("cli", ["cli", "basecamp"], "basecamp"),
    "hermes": ("ai", ["ai", "hermes"], "hermes"),
}
c.run = lambda *args, **kw: "1.0.0"
base = c.baseline()
assert base["catalog"] == ["cli-basecamp", "firefox", "hermes"]
enriched = apps.enriched_catalog()
assert "bitwarden" in enriched and "menu-extra" in enriched
assert "basecamp-cli" in enriched and "hermes-desktop" in enriched
""")

    def test_cli_show_formats_enriched_apps(self):
        output = self.py(f"""
import importlib.machinery, importlib.util
loader = importlib.machinery.SourceFileLoader("omasync_cli", {str(CLI)!r})
spec = importlib.util.spec_from_loader(loader.name, loader)
cli = importlib.util.module_from_spec(spec)
loader.exec_module(cli)
rows = [
    {{
        "name": "nordvpn-bin",
        "display_name": "NordVPN",
        "category_path": ["service"],
        "installed": False,
        "category": "service",
        "app_type": "system",
        "source": "Omarchy",
        "desired": "install",
        "preference_scope": "laptop",
    }},
    {{
        "name": "launcher:Docs",
        "display_name": "Docs",
        "category_path": ["launchers", "web"],
        "installed": True,
        "category": "Launcher",
        "app_type": "web",
        "source": "",
        "desired": "install",
        "preference_scope": "shared",
        "change": "Icon changed",
    }},
]
print(cli.show(rows))
""")
        self.assertIn("NordVPN [nordvpn-bin]", output)
        self.assertIn("service", output)
        self.assertIn("Keep installed (laptop)", output)
        self.assertIn("Docs [launcher:Docs]", output)
        self.assertIn("launchers/web", output)
        self.assertIn("Icon changed", output)

    def test_no_duplicate_operations_for_aliased_and_literal_apps(self):
        self.write(".config/omasync/config.toml", '[apps]\npackages = ["hermes"]\n')
        self.py("""
import apps, configuration as c
apps.OM = apps.HOME / "stock"
apps.LOCAL_DB = apps.HOME / "pacman-local"
apps.APPLICATIONS = apps.HOME / "usr-apps"
apps.defaults = lambda: set()
apps.launchers = lambda: set()
apps.catalog = lambda: {"hermes": ("ai", ["ai", "hermes"], "hermes")}
apps.run = lambda *args, **kw: ""
ops = c.operations(c.config())
assert [(o["kind"], o["name"], o["app"]["manual"]) for o in ops] == [("install", "hermes", True)]

# Remove literal hermes when both hermes and hermes-desktop are installed produces exactly one removal of hermes.
c.SHARED.write_text('[apps]\\nremove = ["hermes"]\\n')
apps.run = lambda *args, **kw: (
    "hermes 1.0\\nhermes-desktop 1.0" if args[:2] == ("pacman", "-Q")
    else "hermes\\nhermes-desktop" if args[:2] == ("pacman", "-Qqe")
    else ""
)
conf, prov = c.config_with_provenance()
ops = c.operations(conf, provenance=prov)
assert [(o["kind"], o["name"]) for o in ops] == [("remove", "hermes")]

# Cross-layer literal pin in shared + remove in local removes the literal package with local ownership.
c.SHARED.write_text('[apps]\\npackages = ["hermes", "emacs"]\\n')
c.LOCAL.write_text('[apps]\\nremove = ["hermes", "emacs"]\\n')
apps.run = lambda *args, **kw: (
    "hermes 1.0\\nhermes-desktop 1.0\\nemacs 1.0\\nomarchy-emacs 1.0" if args[:2] == ("pacman", "-Q")
    else "hermes\\nhermes-desktop\\nemacs\\nomarchy-emacs" if args[:2] == ("pacman", "-Qqe")
    else ""
)
conf, prov = c.config_with_provenance()
ops = c.operations(conf, provenance=prov)
assert [(o["kind"], o["name"]) for o in ops] == [("remove", "emacs"), ("remove", "hermes")]
rows = {r["name"]: r for r in apps.inventory(conf, "all", provenance=prov)}
assert rows["emacs"]["preference_scope"] == "local"
assert rows["omarchy-emacs"]["desired"] == ""
assert rows["hermes"]["preference_scope"] == "local"
assert rows["hermes-desktop"]["desired"] == ""
c.LOCAL.write_text("")

# Same-scope remove on literal hermes targets hermes; remove on alias emacs (pinned or unpinned) refuses silent re-aliasing.
c.SHARED.write_text('[apps]\\npackages = ["hermes", "emacs"]\\n')
c.remember("hermes", "remove", "shared")
assert c.load(c.SHARED)["apps"]["remove"] == ["hermes"]
for raw_cfg in ('[apps]\\npackages = ["emacs"]\\n', ""):
    c.SHARED.write_text(raw_cfg)
    try:
        c.remember("emacs", "remove", "shared")
    except ValueError as exc:
        assert "aliases omarchy-emacs" in str(exc)
    else:
        raise AssertionError("expected alias collision guard for emacs")

# Reaffirming Keep installed preserves explicit packages/aur overrides instead of downgrading to install.
c.SHARED.write_text('[apps]\\npackages = ["ollama"]\\naur = ["custom-aur"]\\n')
c.remember("ollama", "install", "shared")
c.remember("custom-aur", "install", "shared")
assert c.load(c.SHARED)["apps"]["packages"] == ["ollama"]
assert c.load(c.SHARED)["apps"]["aur"] == ["custom-aur"]
assert "install" not in c.load(c.SHARED)["apps"]

# remember() + forget roundtrip preserves distinct literal vs aliased entries.
c.SHARED.write_text("")
c.remember("hermes", "packages", "shared")
c.remember("hermes-desktop", "install", "shared")
assert c.load(c.SHARED)["apps"]["packages"] == ["hermes"]
assert c.load(c.SHARED)["apps"]["install"] == ["hermes-desktop"]
c.remember("hermes-desktop", "forget", "shared")
assert c.load(c.SHARED)["apps"]["packages"] == ["hermes"]
assert c.load(c.SHARED)["apps"].get("install", []) == []
c.remember("hermes", "forget", "shared")
assert c.load(c.SHARED)["apps"].get("packages", []) == []

c.remember("cli-basecamp", "install", "shared")
c.remember("basecamp-cli", "forget", "shared")
assert c.load(c.SHARED)["apps"].get("install", []) == []
""")

    def test_gaming_tools_and_battlenet_independence(self):
        self.write(".config/omasync/config.toml", '[apps]\ninstall = ["gaming-tools"]\n')
        self.py("""
import apps, app_catalog, configuration as c
apps.OM = apps.HOME / "stock"
apps.LOCAL_DB = apps.HOME / "pacman-local"
apps.APPLICATIONS = apps.HOME / "usr-apps"
apps.defaults = lambda: set()
apps.launchers = lambda: set()
apps.catalog = lambda: {
    "gaming-tools": ("gaming", ["gaming", "tools"], "tools"),
    "umu-launcher": ("gaming", ["gaming", "battlenet"], "battlenet"),
}
apps.run = lambda *args, **kw: (
    "mangohud 1.0\\numu-launcher 1.0" if args[:2] == ("pacman", "-Q")
    else "mangohud\\numu-launcher" if args[:2] == ("pacman", "-Qqe")
    else ""
)
conf, prov = c.config_with_provenance()
for view in ("catalog", "user", "all"):
    rows = {r["name"]: r for r in apps.inventory(conf, view, provenance=prov)}
    gt = rows["gaming-tools"]
    assert gt["desired"] == "install", view
    assert gt["installed"] is False, view
    assert gt["package"] is False, view
    assert gt["display_name"] == "Gaming Tools", view

all_rows = {r["name"]: r for r in apps.inventory(conf, "all", provenance=prov)}
# umu-launcher stays independent and is not labeled Battle.net.
assert all_rows["umu-launcher"]["display_name"] == "umu-launcher"
assert all_rows["umu-launcher"]["package"] is True
assert all_rows["battlenet"]["display_name"] == "Battlenet"
assert all_rows["battlenet"]["installed"] is False
assert all_rows["battlenet"]["package"] is False
for manual_row in (all_rows["battlenet"], all_rows["gaming-tools"]):
    try:
        apps.command(manual_row, "remove")
    except ValueError as exc:
        assert "manually" in str(exc).lower()
    else:
        raise AssertionError(f"expected manual removal refusal for {manual_row['name']}")

# Full Gaming Tools package set marks it installed (respecting arch) and Keep removed emits advisory ops.
orig_x86 = app_catalog.is_x86
app_catalog.is_x86 = lambda arch=None: True
apps.run = lambda *args, **kw: (
    "mangohud 1.0\\ngamescope 1.0\\ngamemode 1.0" if args[:2] == ("pacman", "-Q") else ""
)
assert {r["name"]: r for r in apps.inventory(conf, "all", provenance=prov)}["gaming-tools"]["installed"] is False
apps.run = lambda *args, **kw: (
    "mangohud 1.0\\ngamescope 1.0\\ngamemode 1.0\\nlib32-mangohud 1.0\\nlib32-gamemode 1.0"
    if args[:2] == ("pacman", "-Q") else ""
)
assert {r["name"]: r for r in apps.inventory(conf, "all", provenance=prov)}["gaming-tools"]["installed"] is True
(apps.HOME / "Games/battlenet").mkdir(parents=True, exist_ok=True)
c.SHARED.write_text('[apps]\\nremove = ["gaming-tools", "battlenet"]\\n')
rm_conf, rm_prov = c.config_with_provenance()
rm_ops = c.operations(rm_conf, provenance=rm_prov)
assert [(o["kind"], o["name"]) for o in rm_ops] == [
    ("remove-manual", "battlenet"),
    ("remove-manual", "gaming-tools"),
], rm_ops
assert all(o.get("advisory") is True and "uninstaller" in o.get("value", "") for o in rm_ops), rm_ops
app_catalog.is_x86 = lambda arch=None: False
apps.run = lambda *args, **kw: (
    "mangohud 1.0\\ngamescope 1.0\\ngamemode 1.0" if args[:2] == ("pacman", "-Q") else ""
)
assert {r["name"]: r for r in apps.inventory(conf, "all", provenance=prov)}["gaming-tools"]["installed"] is True
app_catalog.is_x86 = orig_x86
""")

    def test_helper_installer_stays_out_of_lists_but_keeps_its_command(self):
        self.write(".config/omasync/config.toml", "[apps]\n")
        self.write("stock/bin/omarchy-install-gaming-drivers", "#!/bin/bash\n")
        self.write("stock/bin/omarchy-install-gaming-demo", "omarchy-install-gaming-drivers\n")
        self.write(
            "stock/bin/omarchy-install-gaming-other",
            "# Like omarchy-install-gaming-solo\necho omarchy-install-gaming-solo\n"
            "omarchy-install-gaming-solo-extra\n",
        )
        broken = self.write("stock/bin/omarchy-install-gaming-broken", "")
        broken.write_bytes(b"omarchy-install-gaming-solo \xff\n")
        menu = self.write(
            "stock/default/omarchy/omarchy-menu.jsonc",
            '{"install.gaming.demo": {"label": "Demo", "action": "omarchy-install-gaming-demo"}}',
        )
        self.py("""
import apps, configuration as c
apps.OM = apps.HOME / "stock"
apps.LOCAL_DB = apps.HOME / "pacman-local"
apps.APPLICATIONS = apps.HOME / "usr-apps"
apps._region = lambda: "global"
apps.defaults = lambda: set()
apps.launchers = lambda: set()
apps.catalog = lambda: {
    "drivers": ("gaming", ["gaming", "drivers"], "drivers"),
    "solo": ("gaming", ["gaming", "solo"], "solo"),
    "demo": ("gaming", ["gaming", "demo"], "demo"),
}
apps.run = lambda *args, **kw: ""
conf, prov = c.config_with_provenance()
for view in ("catalog", "user", "all"):
    names = {r["name"] for r in apps.inventory(conf, view, provenance=prov)}
    assert "drivers" not in names, view
    # Missing from the menu alone is not enough to hide an installer.
    assert view == "user" or "solo" in names, view
row = apps.lookup(apps.inventory(conf, "all", provenance=prov), "drivers")
assert apps.command(row, "install") == ["omarchy", "install", "gaming", "drivers"]

# A saved preference is still listed.
c.SHARED.write_text('[apps]\\ninstall = ["drivers"]\\n')
conf, prov = c.config_with_provenance()
assert "drivers" in {r["name"] for r in apps.inventory(conf, "all", provenance=prov)}
""")
        # Without a menu there is no way to tell a helper from an app, so everything is listed.
        menu.write_text("not a menu")
        self.py("""
import apps
apps.OM = apps.HOME / "stock"
apps._region = lambda: "global"
apps.catalog = lambda: {"drivers": ("gaming", ["gaming", "drivers"], "drivers")}
assert not apps.enriched_catalog()["drivers"].get("helper")
""")

    def test_virtual_default_and_its_package_share_one_row(self):
        self.write(".config/omasync/config.toml", "[apps]\n")
        self.py("""
import apps, configuration as c
apps.OM = apps.HOME / "stock"
apps.LOCAL_DB = apps.HOME / "pacman-local"
apps.APPLICATIONS = apps.HOME / "usr-apps"
apps.defaults = lambda: {"nvim"}
apps.sync_db_findings = lambda: []
apps.launchers = lambda: set()
apps.catalog = lambda: {}
explicit = "neovim"
def fake_run(*args, **kw):
    if args[:2] == ("pacman", "-Q"):
        return "neovim 1.0"
    if args[:2] == ("pacman", "-Qqe"):
        return explicit
    if args[:2] == ("pacman", "-T"):
        return apps.subprocess.CompletedProcess(args, 0, b"", b"")
    if args[:3] == ("pacman", "-Qq", "--") and set(args[3:]) & {"nvim", "neovim"}:
        return "neovim"
    return ""
apps.run = fake_run
def rows(conf, prov):
    return {r["name"]: r for r in apps.inventory(conf, "all", provenance=prov)}
conf, prov = c.config_with_provenance()
both = rows(conf, prov)
assert list(both) == ["neovim"], both
assert both["neovim"]["default"] and both["neovim"]["version"] == "1.0"
assert apps.lookup(list(both.values()), "nvim")["name"] == "neovim"

# A saved preference for the virtual name keeps its name, scope, and the real package's details.
for saved in ("install", "remove"):
    c.SHARED.write_text(f'[apps]\\n{saved} = ["nvim"]\\n')
    conf, prov = c.config_with_provenance()
    only = rows(conf, prov)
    assert list(only) == ["nvim"], only
    row = only["nvim"]
    assert (row["desired"], row["preference_scope"], row["version"]) == (saved, "shared", "1.0"), row
    assert apps.lookup(list(only.values()), "neovim") is row
    assert apps.can_remove(row) and apps.command(row, "remove")[-1] == "neovim"
    assert not [r for r in apps.inventory(conf, "unmanaged", provenance=prov) if "vim" in r["name"]]
# Both names follow one choice. A later layer wins, and the same file cannot disagree with itself.
from unittest.mock import patch
def plan(shared, local):
    c.SHARED.write_text("[apps]\\n" + shared)
    c.LOCAL.write_text("[apps]\\n" + local)
    conf, prov = c.config_with_provenance()
    with patch.object(c.extras, "plan_items", lambda *a, **k: []):
        return [(o["kind"], o["name"]) for o in c.operations(conf, provenance=prov)]
assert plan('install = ["nvim", "neovim"]', "") == []
assert list(rows(*c.config_with_provenance())) == ["neovim"]
assert plan('remove = ["nvim", "neovim"]', "") == [("remove", "neovim")]
assert plan('remove = ["nvim"]', 'install = ["neovim"]') == []
assert plan('remove = ["neovim"]', 'install = ["nvim"]') == []
assert plan('install = ["nvim"]', 'remove = ["neovim"]') == [("remove", "neovim")]
assert plan('remove = ["neovim"]', 'ignore = ["nvim"]') == []
try:
    plan('install = ["neovim"]\\nremove = ["nvim"]', "")
except ValueError as e:
    assert "same package" in str(e), e
else:
    raise AssertionError("expected a conflict")
# The list still opens, so the conflict can be cleared there.
assert set(rows(*c.config_with_provenance())) == {"neovim", "nvim"}

# Clearing the choice that applies reveals the other name's choice.
plan('remove = ["nvim"]', 'install = ["neovim"]')
row = rows(*c.config_with_provenance())["neovim"]
assert (row["inherited_scope"], row["inherited_action"]) == ("shared", "remove"), row

# The same rules apply before the package is installed, so repeated runs settle.
there = fake_run
present = False
def fake_run(*args, **kw):
    result = lambda code, out=b"", err=b"": apps.subprocess.CompletedProcess(args, code, out, err)
    if args[:2] == ("pacman", "-Slq"):
        return "neovim\\nother"
    if args[:2] == ("pacman", "-Sddp"):
        return result(0, b"neovim\\n")
    if present:
        return there(*args, **kw)
    if args[:2] == ("pacman", "-T"):
        return result(127, b"nvim\\n")
    return ""
apps.run = fake_run
for shared, local, expected in (
    ('install = ["nvim"]', 'remove = ["neovim"]', []),
    ('remove = ["neovim"]', 'install = ["nvim"]', [("install", "nvim")]),
    ('install = ["nvim", "neovim"]', "", [("install", "neovim")]),
    ('remove = ["nvim"]', 'install = ["neovim"]', [("install", "neovim")]),
):
    present = False
    assert plan(shared, local) == expected, (shared, local, plan(shared, local))
    if expected:
        present, explicit = True, "neovim"
        assert plan(shared, local) == [], (shared, local)
present = False

# When pacman cannot say what nvim is, installing neovim could undo the choice to remove it.
known = fake_run
apps.sync_db_findings = lambda: []
def fake_run(*args, **kw):
    if args[:2] == ("pacman", "-Sddp"):
        return apps.subprocess.CompletedProcess(args, 1, b"", b"error: failed to prepare transaction")
    return known(*args, **kw)
apps.run = fake_run
for shared, local in (
    ('install = ["neovim"]', 'remove = ["nvim"]'),
    ('install = ["neovim"]', 'ignore = ["nvim"]'),
    # A later lookup could succeed and install what the local file removes.
    ('install = ["nvim"]', 'remove = ["neovim"]'),
):
    try:
        plan(shared, local)
    except ValueError as e:
        assert "nvim" in str(e), e
    else:
        raise AssertionError("expected a refusal")
    assert "nvim" in rows(*c.config_with_provenance())
assert plan("", 'remove = ["nvim"]') == []
apps.run = fake_run = known
assert plan('install = ["nvim"]', "") == [("install", "nvim")]

# Saving or clearing either name replaces both in that file.
for item in ("nvim", "neovim"):
    c.LOCAL.write_text("")
    c.SHARED.write_text('[apps]\\ninstall = ["nvim", "neovim", "other"]\\n')
    c.remember(item, "forget", "shared")
    assert c.load(c.SHARED)["apps"]["install"] == ["other"]
for item, kept in (("nvim", ([], ["neovim"])), ("neovim", (["nvim"], []))):
    c.SHARED.write_text('[apps]\\ninstall = ["nvim"]\\nremove = ["neovim"]\\n')
    c.remember(item, "forget", "shared")
    saved = c.load(c.SHARED)["apps"]
    assert (saved["install"], saved["remove"]) == kept, saved
c.SHARED.write_text('[apps]\\ninstall = ["nvim", "other"]\\n')
c.remember("neovim", "remove", "shared")
saved = c.load(c.SHARED)["apps"]
assert (saved["install"], saved["remove"]) == (["other"], ["neovim"]), saved
present = True
plan('ignore = ["nvim"]', 'install = ["neovim"]')
row = rows(*c.config_with_provenance())["neovim"]
assert (row["inherited_scope"], row["inherited_action"]) == ("shared", "ignore"), row
present = False
try:
    plan('install = ["nvim"]\\nremove = ["neovim"]', "")
except ValueError as e:
    assert "same package" in str(e), e
else:
    raise AssertionError("expected a conflict")
present = True
c.LOCAL.unlink()

# An automatically installed provider is shown under the default's name.
c.SHARED.write_text("")
explicit = ""
assert list(rows(*c.config_with_provenance())) == ["nvim"]
""")

    def test_launcher_cross_section_conflict_and_scope_overrides(self):
        self.write(
            ".config/omasync/config.toml",
            '[[launchers.web]]\nname = "Docs"\nurl = "https://shared.example/"\n'
            '[[launchers.tui]]\nname = "Stats"\ncommand = "top"\n',
        )
        self.write(
            ".config/omasync/profiles/laptop.toml",
            '[[launchers.web]]\nname = "Docs"\nurl = "https://laptop.example/"\n',
        )
        self.write(
            ".config/omasync/local.toml",
            '[machine]\nprofile = "laptop"\n'
            '[[launchers.web]]\nname = "Docs"\nurl = "https://local.example/"\n',
        )
        self.py("""
import configuration as c, launchers as l
c.apps.launchers = lambda: set()
conf, prov = c.config_with_provenance("laptop")
assert prov["launcher:Docs"] == {
    "actions_by_scope": {"shared": "install", "laptop": "install", "local": "install"},
    "scope": "local",
    "scopes": ["shared", "laptop", "local"],
    "inherited_scope": "laptop",
    "inherited_action": "install",
}
assert prov["launcher:Stats"] == {
    "actions_by_scope": {"shared": "install"},
    "scope": "shared",
    "scopes": ["shared"],
    "inherited_scope": "",
    "inherited_action": "",
}
c.remember("launcher:Docs", "forget", "local")
conf2, prov2 = c.config_with_provenance("laptop")
assert l.definitions(conf2)["Docs"][1]["url"] == "https://laptop.example/"
assert prov2["launcher:Docs"]["scope"] == "laptop"
assert prov2["launcher:Docs"]["inherited_scope"] == "shared"
assert prov2["launcher:Docs"]["inherited_action"] == "install"

# Reject cross-section conflict between stock and custom launchers (same-layer and cross-layer).
for layers in (
    [{"launchers": {"omarchy": {"install": ["Docs"]}, "web": [{"name": "Docs", "url": "https://x.example/"}]}}],
    [{"launchers": {"omarchy": {"remove": ["Stats"]}}}, {"launchers": {"tui": [{"name": "Stats", "command": "top"}]}}],
):
    try:
        c.merge(layers)
    except ValueError as exc:
        assert "launchers.omarchy" in str(exc)
    else:
        raise AssertionError("expected cross-section conflict error")
""")

    def test_manual_ollama_lookup_and_remember_refusal(self):
        menu = {
            "install.ai.cli.ollama": {
                "label": "Ollama",
                "action": "omarchy-install-ai-cli ollama",
            }
        }
        self.write("stock/default/omarchy/omarchy-menu.jsonc", json.dumps(menu))
        self.py(f"""
import importlib.machinery, importlib.util, apps, configuration as c
from types import SimpleNamespace
loader = importlib.machinery.SourceFileLoader("omasync_cli", {str(CLI)!r})
spec = importlib.util.spec_from_loader(loader.name, loader)
cli = importlib.util.module_from_spec(spec)
loader.exec_module(cli)

apps.OM = apps.HOME / "stock"
apps.LOCAL_DB = apps.HOME / "pacman-local"
apps.APPLICATIONS = apps.HOME / "usr-apps"
apps._region = lambda: "global"
apps.defaults = lambda: set()
apps.launchers = lambda: set()
apps.catalog = lambda: {{}}
apps.run = lambda *args, **kw: ""

c.SHARED.parent.mkdir(parents=True, exist_ok=True)
for config_text in ("", '[apps]\\ninstall = ["ollama"]\\n'):
    c.SHARED.write_text(config_text)
    try:
        cli.main(SimpleNamespace(command="apps", args=["install", "ollama"], dry_run=True, yes=False, json=True))
    except ValueError as exc:
        assert "manually" in str(exc).lower()
    else:
        raise AssertionError(f"expected manual install refusal for config {{config_text!r}}")

try:
    cli.main(SimpleNamespace(command="apps", args=["remember", "ollama", "install"], dry_run=False, yes=False, json=True))
except ValueError as exc:
    assert "ollama-cuda" in str(exc)
else:
    raise AssertionError("expected remember refusal for manual ollama")

# Explicit package variant via apps.packages is allowed.
c.remember("ollama", "packages", "shared")
assert c.load(c.SHARED)["apps"]["packages"] == ["ollama"]
""")

    def test_explicit_override_uses_literal_presence(self):
        self.write(
            ".config/omasync/config.toml",
            '[apps]\npackages = ["t3code-bin", "basecamp-cli", "hey-cli", "hermes-desktop"]\n'
            'aur = ["aur-override"]\n',
        )
        self.write(".local/share/t3code/T3-Code.AppImage", "")
        self.py("""
import apps, configuration as c
from types import SimpleNamespace
apps.OM = apps.HOME / "stock"
apps.LOCAL_DB = apps.HOME / "pacman-local"
apps.APPLICATIONS = apps.HOME / "usr-apps"
apps.defaults = lambda: set()
apps.launchers = lambda: set()
apps.catalog = lambda: {
    "t3code-bin": ("ai", ["ai", "t3", "code"], "t3-code"),
    "cli-basecamp": ("cli", ["cli", "basecamp"], "basecamp"),
    "cli-hey": ("cli", ["cli", "hey"], "hey"),
    "hermes": ("ai", ["ai", "hermes"], "hermes"),
}
apps.shutil = SimpleNamespace(
    which=lambda exe: "/usr/bin/" + exe if exe in ("t3", "basecamp", "hey", "hermes-desktop") else None
)
apps.run = lambda *args, **kw: (
    "t3code-nightly-bin 0.9" if args[:2] == ("pacman", "-Q")
    else "t3code-nightly-bin" if args[:2] == ("pacman", "-Qqe")
    else ""
)
conf, prov = c.config_with_provenance()
rows = {r["name"]: r for r in apps.inventory(conf, "all", provenance=prov)}
for pkg in ("t3code-bin", "basecamp-cli", "hey-cli", "hermes-desktop"):
    assert rows[pkg]["installed"] is False, pkg
    assert rows[pkg]["installer_kind"] == "package", pkg
    assert rows[pkg]["installer_packages"] == [pkg], pkg
assert rows["aur-override"]["installed"] is False
assert rows["aur-override"]["installer_kind"] == "aur"
assert rows["aur-override"]["installer_packages"] == ["aur-override"]
""")

    def test_command_route_menu_eligibility(self):
        menu = {
            "install.service.dropbox": {
                "label": "Dropbox",
                "when": "omarchy-region-global",
                "action": "omarchy-launch-floating-terminal-with-presentation omarchy-install-service-dropbox",
            },
            "install.service.microsoft": {
                "label": "Microsoft",
                "when": "omarchy-region-global",
                "action": "omarchy-launch-floating-terminal-with-presentation omarchy-install-service-microsoft",
            },
        }
        self.write("stock/default/omarchy/omarchy-menu.jsonc", json.dumps(menu))
        self.py("""
import apps, configuration as c
apps.OM = apps.HOME / "stock"
apps.LOCAL_DB = apps.HOME / "pacman-local"
apps.APPLICATIONS = apps.HOME / "usr-apps"
apps._region = lambda: "cn"
apps.defaults = lambda: set()
apps.launchers = lambda: set()
apps.catalog = lambda: {
    "dropbox": ("service", ["service", "dropbox"], "dropbox"),
    "microsoft": ("service", ["service", "microsoft"], "microsoft"),
}
apps.run = lambda *args, **kw: ""

# Absent and unconfigured Dropbox/Microsoft are hidden under region=cn.
for view in ("catalog", "all"):
    names = {r["name"] for r in apps.inventory({}, view)}
    assert "dropbox" not in names and "microsoft" not in names

# Looking up an ineligible route refuses installation instead of fabricating yay -Sa.
ms_row = apps.lookup(apps.inventory({}, "all"), "microsoft")
assert ms_row["installer_kind"] == "unavailable"
try:
    apps.command(ms_row, "install")
except ValueError as exc:
    assert "not available" in str(exc)
else:
    raise AssertionError("expected unavailable route refusal for microsoft")

# Visible when configured, but ineligible route is still refused for install and omitted from executable ops.
cfg = {"apps": {"install": ["dropbox"]}}
for view in ("catalog", "all"):
    rows = {r["name"]: r for r in apps.inventory(cfg, view)}
    assert "dropbox" in rows
    assert rows["dropbox"]["installer_kind"] == "unavailable"
    assert rows["dropbox"]["eligible"] is False
try:
    apps.command(apps.lookup(apps.inventory(cfg, "all"), "dropbox"), "install")
except ValueError as exc:
    assert "not available" in str(exc)
else:
    raise AssertionError("expected unavailable route refusal for configured dropbox")
assert c.operations(cfg) == []

# Visible when installed.
apps.run = lambda *args, **kw: (
    "dropbox 1.0" if args[:2] == ("pacman", "-Q")
    else "dropbox" if args[:2] == ("pacman", "-Qqe")
    else ""
)
assert "dropbox" in {r["name"] for r in apps.inventory({}, "all")}
""")

    def test_custom_launcher_remove_inheritance_and_absent_regional_launchers(self):
        self.write(
            ".config/omasync/config.toml",
            '[launchers.omarchy]\nremove = ["Regional WebApp"]\n\n'
            '[[launchers.web]]\nname = "Docs"\nurl = "https://shared.example/"\nstate = "remove"\n',
        )
        self.write(
            ".config/omasync/profiles/laptop.toml",
            '[[launchers.web]]\nname = "Docs"\nurl = "https://laptop.example/"\n',
        )
        self.write(".config/omasync/local.toml", '[machine]\nprofile = "laptop"\n')
        self.py("""
import apps, configuration as c
apps.OM = apps.HOME / "stock"
apps.LOCAL_DB = apps.HOME / "pacman-local"
apps.APPLICATIONS = apps.HOME / "usr-apps"
apps.defaults = lambda: set()
apps.launchers = lambda: set()
apps.catalog = lambda: {}
apps.run = lambda *args, **kw: ""

conf, prov = c.config_with_provenance()
for view in ("user", "all"):
    rows = {r["name"]: r for r in apps.inventory(conf, view, provenance=prov)}
    docs = rows["launcher:Docs"]
    assert docs["desired"] == "install", view
    assert docs["preference_scope"] == "laptop", view
    assert docs["inherited_scope"] == "shared", view
    assert docs["inherited_action"] == "remove", view

    regional = rows["launcher:Regional WebApp"]
    assert regional["desired"] == "remove", view
    assert regional["installed"] is False, view
    assert regional["preference_scope"] == "shared", view
    assert regional["category_path"] == ["launchers", "web"], view

# Clearing an absent regional preference edits the stock table instead of failing in custom launchers.
c.remember("launcher:Regional WebApp", "forget", "shared")
assert c.load(c.SHARED)["launchers"]["omarchy"]["remove"] == []
""")

    def test_installed_aur_installer_kind(self):
        self.write(".local/state/omasync/aur.json", json.dumps(["sample-aur"]))
        self.write(
            ".cache/yay/completion.cache",
            "other-pkg\tAUR\ncompletion-aur\tAUR\nabsent-aur\tAUR\nrepo-pkg\textra\n",
        )
        self.write(".cache/paru/clone/paru-aur/.SRCINFO", "pkgbase = paru-aur\n")
        self.py("""
import apps
apps.OM = apps.HOME / "stock"
apps.LOCAL_DB = apps.HOME / "pacman-local"
apps.APPLICATIONS = apps.HOME / "usr-apps"
apps.defaults = lambda: set()
apps.launchers = lambda: set()
apps.catalog = lambda: {}
def fake_run(*args, **kw):
    if args[:2] == ("pacman", "-Q"):
        return "sample-aur 1.0\\ncompletion-aur 1.0\\nparu-aur 1.0\\nlocal-only 1.0"
    if args[:2] == ("pacman", "-Qqe"):
        return "sample-aur\\ncompletion-aur\\nparu-aur\\nlocal-only"
    if args[:2] == ("pacman", "-Qqm"):
        return "sample-aur\\ncompletion-aur\\nparu-aur\\nlocal-only"
    return ""
apps.run = fake_run
rows = {r["name"]: r for r in apps.inventory({"apps": {"install": ["absent-aur"]}}, "all")}
for pkg in ("sample-aur", "completion-aur", "paru-aur", "absent-aur"):
    assert rows[pkg]["source"] == "AUR", (pkg, rows[pkg]["source"])
    assert rows[pkg]["installer_kind"] == "aur", (pkg, rows[pkg]["installer_kind"])
assert rows["local-only"]["source"] == "Foreign"
""")

    def test_multiline_sorted_app_lists_and_setup_order_preserved(self):
        self.py("""
import configuration as c
from common import SHARED, load, update

# Single entry stays on one line; multiple entries expand to one per line, sorted alphabetically.
c.remember("zeta", "install", "shared")
raw1 = SHARED.read_text()
assert 'install = ["zeta"]\\n' in raw1

c.remember("alpha", "install", "shared")
c.remember("Beta", "install", "shared")
raw3 = SHARED.read_text()
assert 'install = [\\n  "alpha",\\n  "Beta",\\n  "zeta",\\n]\\n' in raw3
assert load(SHARED)["apps"]["install"] == ["alpha", "Beta", "zeta"]

# Updating back down to a single entry collapses cleanly to one line.
c.remember("alpha", "forget", "shared")
c.remember("Beta", "forget", "shared")
raw_back = SHARED.read_text()
assert 'install = ["zeta"]\\n' in raw_back

# setup.run preserves explicit task ordering (not sorted) while formatting multiline when > 1 item.
update(SHARED, "setup", {"run": ["second", "first"]})
raw_setup = SHARED.read_text()
assert 'run = [\\n  "second",\\n  "first",\\n]\\n' in raw_setup
assert load(SHARED)["setup"]["run"] == ["second", "first"]
""")

    def test_setup_wizard_offers_remove_preinstalls_before_apply(self):
        self.write(".config/omasync/config.toml", "[setup]\nremove_preinstalls = true\n")
        self.py("""
import setup as s
import configuration as cfg
from common import HOME

events = []
s.choice = lambda prompt, options: "shared"
s.yes = lambda prompt: "preinstalls" in prompt.lower()
s.commit_identity = lambda repo: None
s.configure_hostname = lambda confirm: None
s.shutil.which = lambda cmd: f"/usr/bin/{cmd}" if cmd in ("omarchy", "omarchy-remove-preinstalls") else None
cfg.audit = lambda save: None
orig_run = s.run
def fake_run(*args, **kw):
    if args == ("omarchy", "remove", "preinstalls"):
        events.append(("remove-preinstalls", kw.get("interactive")))
        marker = HOME / ".local/state/omarchy/preinstalls-removed"
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text("")
        return ""
    return orig_run(*args, **kw)
s.run = fake_run
cfg.apply = lambda which, confirm, choose, recover=None, **_kw: events.append(("apply", which)) or {"profile": which, "applied": 0}

s.wizard(lambda msg: None, lambda items: items)
assert events == [("remove-preinstalls", True), ("apply", "shared")], events

# Once ~/.local/state/omarchy/preinstalls-removed exists, the prompt is skipped.
marker = HOME / ".local/state/omarchy/preinstalls-removed"
marker.parent.mkdir(parents=True, exist_ok=True)
marker.write_text("")
events.clear()
s.wizard(lambda msg: None, lambda items: items)
assert events == [("apply", "shared")], events
""")

    def test_setup_remove_preinstalls_config_validation_and_layers(self):
        self.write(".config/omasync/config.toml", "[setup]\nremove_preinstalls = true\n")
        self.write(".config/omasync/profiles/laptop.toml", "[setup]\nremove_preinstalls = false\n")
        self.py("""
import configuration as c
assert c.config("shared")["setup"] == {"remove_preinstalls": True}
assert c.config("laptop")["setup"] == {"remove_preinstalls": False}
""")
        self.write(".config/omasync/config.toml", '[setup]\nremove_preinstalls = "yes"\n')
        self.py("""
import configuration as c
try:
    c.config()
except ValueError as exc:
    assert "true or false" in str(exc), exc
else:
    raise AssertionError("expected non-boolean remove_preinstalls rejection")
""")

    def test_setup_remove_preinstalls_reviews_runs_before_recalculated_plan(self):
        self.write(".config/omasync/config.toml", "[setup]\nremove_preinstalls = true\n")
        self.py("""
import contextlib, io
import setup as s
import configuration as c
from common import LOCAL

events = []
prompts = []
s.choice = lambda prompt, options: "shared"
s.commit_identity = lambda repo: None
s.configure_hostname = lambda confirm: None
s.shutil.which = lambda cmd: f"/usr/bin/{cmd}" if cmd in ("omarchy", "omarchy-remove-preinstalls") else None
def answer(prompt):
    prompts.append(prompt)
    return "Remove Omarchy preinstalls now" in prompt
s.yes = answer
c.audit = lambda save: None
orig_run = s.run
def fake_run(*args, **kw):
    if args == ("omarchy", "remove", "preinstalls"):
        events.append(("remove-preinstalls", kw.get("interactive")))
        marker = s.PREINSTALL_MARKER
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text("")
        return ""
    return orig_run(*args, **kw)
s.run = fake_run
def plan_items(*args, **kwargs):
    events.append(("plan", s.PREINSTALL_MARKER.exists()))
    return []
c.operations = plan_items
def review(items):
    events.append(("review", list(items)))
    return items
out = io.StringIO()
with contextlib.redirect_stdout(out):
    result = s.wizard(lambda msg: None, review)
assert result == {"profile": "shared", "applied": 0}, result
assert events == [("remove-preinstalls", True), ("plan", True), ("review", [])], events
text = out.getvalue()
assert "custom web" in text and "custom TUIs" in text and "packages" in text, text
preinstall_prompts = [p for p in prompts if p.startswith("Remove Omarchy preinstalls now")]
assert len(preinstall_prompts) == 1, prompts
for part in ("custom web apps", "custom TUIs", "aether", "flowtunes"):
    assert part in preinstall_prompts[0], preinstall_prompts[0]
assert s.PREINSTALL_MARKER.exists()

# Marker alone skips cleanup even if first-run state is recreated.
LOCAL.unlink()
events.clear()
prompts.clear()
with contextlib.redirect_stdout(io.StringIO()):
    s.wizard(lambda msg: None, review)
assert [row[0] for row in events] == ["plan", "review"], events
assert not [p for p in prompts if p.startswith("Remove Omarchy preinstalls now")], prompts

# Existing machines (local.toml already present) never repeat cleanup.
s.PREINSTALL_MARKER.unlink()
LOCAL.write_text('version = 1\\n\\n[machine]\\nprofile = "shared"\\n')
events.clear()
with contextlib.redirect_stdout(io.StringIO()):
    s.wizard(lambda msg: None, review)
assert [row[0] for row in events] == ["plan", "review"], events
""")

    def test_setup_remove_preinstalls_requires_review_and_checks_cancel(self):
        self.write(".config/omasync/config.toml", "[setup]\nremove_preinstalls = true\n")
        self.py("""
import contextlib, io
import setup as s
import configuration as c
from common import LOCAL

s.choice = lambda prompt, options: "shared"
s.commit_identity = lambda repo: None
s.configure_hostname = lambda confirm: None
s.shutil.which = lambda cmd: f"/usr/bin/{cmd}" if cmd in ("omarchy", "omarchy-remove-preinstalls") else None
c.audit = lambda save: None
applied = []
c.apply = lambda which, confirm, choose, recover=None, **kw: applied.append(which) or {"profile": which, "applied": 0}
s.yes = lambda prompt: False
calls = []
orig_run = s.run
def fake_run(*args, **kw):
    if args == ("omarchy", "remove", "preinstalls"):
        calls.append(args)
        return ""
    return orig_run(*args, **kw)
s.run = fake_run
with contextlib.redirect_stdout(io.StringIO()):
    s.wizard(lambda msg: None, lambda items: items)
assert calls == []
assert applied == ["shared"]
assert not s.PREINSTALL_MARKER.exists()

# Accepted review, but the native command cancels without creating the marker.
LOCAL.unlink()
s.yes = lambda prompt: "Remove Omarchy preinstalls now" in prompt
def cancel_run(*args, **kw):
    if args == ("omarchy", "remove", "preinstalls"):
        calls.append(args)
        return ""
    return orig_run(*args, **kw)
s.run = cancel_run
applied.clear()
try:
    with contextlib.redirect_stdout(io.StringIO()):
        s.wizard(lambda msg: None, lambda items: items)
except ValueError as exc:
    message = str(exc).lower()
    assert "canceled" in message or "did not complete" in message, message
else:
    raise AssertionError("expected canceled preinstall removal to stop setup")
assert calls
assert applied == []
assert not s.PREINSTALL_MARKER.exists()
""")

    def test_setup_remove_preinstalls_dry_run_and_never_during_apply(self):
        self.write(".config/omasync/config.toml", "[setup]\nremove_preinstalls = true\n")
        fake = self.write("bin/omarchy", '#!/bin/sh\necho called >> "$HOME/called"\n')
        fake.chmod(0o755)
        helper = self.write("bin/omarchy-remove-preinstalls", "#!/bin/sh\nexit 0\n")
        helper.chmod(0o755)
        self.env["PATH"] = str(fake.parent) + os.pathsep + self.env["PATH"]
        preview = self.cli("setup", "--dry-run")
        removal = preview["remove_preinstalls"]
        self.assertEqual(removal["status"], "ready")
        self.assertTrue(removal["requested"])
        self.assertTrue(removal["would_run"])
        self.assertFalse(removal["marker_exists"])
        warnings = " ".join(removal["warnings"])
        self.assertIn("custom web apps", warnings)
        self.assertIn("custom TUIs", warnings)
        self.assertIn("aether", warnings)
        self.assertIn("flowtunes", warnings)
        self.assertFalse((self.home / "called").exists())
        self.assertFalse((self.home / ".local/state/omarchy/preinstalls-removed").exists())
        self.assertFalse((self.home / ".local/state/omasync/local.toml").exists())
        panel = json.loads(self.cmd(CLI, "--panel", "setup", "--dry-run"))
        self.assertTrue(panel["ok"])
        self.assertTrue(panel["data"]["remove_preinstalls"]["would_run"])
        self.py("""
import configuration as c
from common import HOME
calls = []
def fake_run(*args, **kw):
    if args[:3] == ("omarchy", "remove", "preinstalls"):
        calls.append(args)
    return ""
c.run = fake_run
c.apps.inventory = lambda *a, **kw: []
assert not c.plan()
c.apply(None, lambda msg: None, lambda items: [])
assert calls == []
assert not (HOME / ".local/state/omarchy/preinstalls-removed").exists()
""")

    def test_setup_configure_hostname(self):
        self.py("""
import builtins
import setup as s

calls = []
s.shutil.which = lambda cmd: "/usr/bin/hostnamectl" if cmd == "hostnamectl" else None
s.run = lambda *args, **kw: "omarchy" if args == ("hostnamectl", "--static") else calls.append((args, kw.get("interactive"))) or ""

# Blank input keeps the current hostname.
builtins.input = lambda prompt="": ""
s.configure_hostname(lambda msg: calls.append(("confirm", msg)))
assert calls == [], calls

# Valid hostname confirms and invokes hostnamectl set-hostname interactively.
builtins.input = lambda prompt="": "workstation-1"
s.configure_hostname(lambda msg: calls.append(("confirm", msg)))
assert calls == [
    ("confirm", "Set system hostname to workstation-1?"),
    (("hostnamectl", "set-hostname", "workstation-1"), True),
], calls

# Invalid hostname is rejected before confirmation or hostnamectl.
calls.clear()
builtins.input = lambda prompt="": "-bad name!"
try:
    s.configure_hostname(lambda msg: calls.append(("confirm", msg)))
except ValueError as exc:
    assert "letters, digits, and hyphens" in str(exc)
else:
    raise AssertionError("expected invalid hostname rejection")
assert calls == []
""")

    def test_apply_refreshes_custom_icons(self):
        self.py("""
import configuration as c
from common import HOME

calls = []
c.apps.inventory = lambda config, provenance=None: []
c.shutil.which = lambda cmd: "/usr/bin/omarchy-theme-set-icons" if cmd == "omarchy-theme-set-icons" else None
orig_run = c.run
def fake_run(*args, **kw):
    if args == ("omarchy-theme-set-icons",):
        calls.append(args)
        return ""
    return orig_run(*args, **kw)
c.run = fake_run

# No custom icons yet -> skipped.
c.apply("shared", lambda msg: None, lambda items: items)
assert calls == [], calls

# Custom .svg.tpl present -> refreshed automatically after apply/setup.
tpl = HOME / ".config/omarchy/icons/papercraft/sample.svg.tpl"
tpl.parent.mkdir(parents=True, exist_ok=True)
tpl.write_text("<svg/>")
c.apply("shared", lambda msg: None, lambda items: items)
assert calls == [("omarchy-theme-set-icons",)], calls
""")

    def test_toml_update_normalizes_spacing_and_prunes_empty_sections(self):
        self.py("""
from common import LOCAL, update

# Appending a section collapses extra trailing blank lines to one.
LOCAL.parent.mkdir(parents=True, exist_ok=True)
LOCAL.write_text('[machine]\\nprofile = "desktop"\\n\\n\\n')
update(LOCAL, "checkpoints", {"model": "opencode/sample"})
assert LOCAL.read_text() == (
    '[machine]\\nprofile = "desktop"\\n\\n[checkpoints]\\nmodel = "opencode/sample"\\n'
), repr(LOCAL.read_text())

# Removing the last key drops the empty section and its leading blank line.
update(LOCAL, "checkpoints", {"model": None})
assert LOCAL.read_text() == '[machine]\\nprofile = "desktop"\\n', repr(LOCAL.read_text())

# Removing a key from a nonexistent section is a no-op.
update(LOCAL, "checkpoints", {"model": None})
assert LOCAL.read_text() == '[machine]\\nprofile = "desktop"\\n', repr(LOCAL.read_text())

# Inserting a new key stays above the blank line and any comment attached to the next section.
LOCAL.write_text(
    '[machine]\\nprofile = "desktop"\\n\\n# Local app overrides\\n[apps]\\nignore = ["foo"]\\n'
)
update(LOCAL, "machine", {"role": "primary"})
assert LOCAL.read_text() == (
    '[machine]\\nprofile = "desktop"\\nrole = "primary"\\n\\n'
    '# Local app overrides\\n[apps]\\nignore = ["foo"]\\n'
), repr(LOCAL.read_text())

# Dropping a middle section preserves a single blank line and the next section's comment.
LOCAL.write_text(
    '[machine]\\nprofile = "desktop"\\n\\n[checkpoints]\\nmodel = "opencode/sample"\\n\\n'
    '# Local app overrides\\n[apps]\\nignore = ["foo"]\\n'
)
update(LOCAL, "checkpoints", {"model": None})
assert LOCAL.read_text() == (
    '[machine]\\nprofile = "desktop"\\n\\n# Local app overrides\\n[apps]\\nignore = ["foo"]\\n'
), repr(LOCAL.read_text())
""")
        self.write(".config/omasync/local.toml", 'version = 1\n\n[machine]\nprofile = "shared"\n')
        self.cli("validate")
        self.write(".config/omasync/local.toml", 'version = 2\n\n[machine]\nprofile = "shared"\n')
        self.cli("validate", fail=True)


if __name__ == "__main__":
    unittest.main()

"""Isolated test environments, disposable home sandboxes, and fast template dotfiles repos."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from support.paths import CLI, LIB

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


class SandboxCase(unittest.TestCase):
    """TestCase providing an isolated disposable HOME directory and CLI/process helpers."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.home = self.base / "home"
        self.home.mkdir()
        self.env = isolated_env(self.home, runtime_dir=self.base / "runtime")

    def cmd(self, *cmd, fail=False, timeout=20, input=None, cwd=None, env=None):
        run_kw = {
            "cwd": cwd if cwd is not None else self.base,
            "env": env if env is not None else self.env,
            "text": True,
            "capture_output": True,
            "timeout": timeout,
        }
        if input is None:
            run_kw["stdin"] = subprocess.DEVNULL
        else:
            run_kw["input"] = input
        p = subprocess.run([str(c) for c in cmd], check=False, **run_kw)
        self.assertEqual(bool(p.returncode), bool(fail), p.stdout + p.stderr)
        return p.stdout

    def cli(self, *args, fail=False, timeout=20):
        return json.loads(
            self.cmd(sys.executable, "-B", CLI, "--json", *args, fail=fail, timeout=timeout)
        )

    def panel(self, *args, fail=False, timeout=20):
        out = self.cmd(sys.executable, "-B", CLI, "--panel", *args, fail=fail, timeout=timeout)
        out.encode("ascii")
        return json.loads(out)

    def py(self, code, fail=False, timeout=20, env=None):
        return self.cmd(
            sys.executable,
            "-B",
            "-c",
            f"import sys;sys.path.insert(0,{str(LIB)!r})\n{code}",
            fail=fail,
            timeout=timeout,
            env=env,
        )

    def write(self, rel_path, data):
        target = self.home / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(data, bytes):
            target.write_bytes(data)
        else:
            target.write_text(data)
        return target

    def stub_bin(self, name, script_text):
        stubs = self.base / "stubs"
        stubs.mkdir(exist_ok=True)
        target = stubs / name
        content = script_text if script_text.startswith("#!") else "#!/bin/sh\n" + script_text
        target.write_text(content)
        target.chmod(0o755)
        prefix = str(stubs) + os.pathsep
        if not self.env["PATH"].startswith(prefix):
            self.env["PATH"] = prefix + self.env["PATH"]
        return target


class DotfilesCase(SandboxCase):
    """SandboxCase pre-seeded with a bare ~/.dotfiles repo and one initial commit.

    Initializes a single template repository once per class in setUpClass and copies it per test
    in setUp so every test stays 100% isolated without repeating 5 git/CLI subprocess spawns.
    """

    _template_temp: tempfile.TemporaryDirectory[str] | None = None
    _template_home: Path
    _template_repo: Path
    _template_initial: str

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        temp = tempfile.TemporaryDirectory()
        cls._template_temp = temp
        base = Path(temp.name)
        home = base / "home"
        home.mkdir()
        repo = home / ".dotfiles"
        env = isolated_env(home, runtime_dir=base / "runtime")

        def run_step(*cmd):
            p = subprocess.run(
                [str(c) for c in cmd],
                check=False,
                cwd=base,
                env=env,
                stdin=subprocess.DEVNULL,
                text=True,
                capture_output=True,
                timeout=20,
            )
            if p.returncode != 0:
                raise RuntimeError(f"Template setup failed for {cmd}: {p.stdout}{p.stderr}")
            return p.stdout

        run_step("git", "init", "--bare", "-b", "main", repo)
        run_step("git", "--git-dir", repo, "config", "--local", "user.name", "Test")
        run_step("git", "--git-dir", repo, "config", "--local", "user.email", "test@example.invalid")
        foo = home / ".config/foo"
        foo.parent.mkdir(parents=True, exist_ok=True)
        foo.write_text("one\n")
        run_step(sys.executable, "-B", CLI, "--json", "add", ".config/foo")
        initial = json.loads(run_step(sys.executable, "-B", CLI, "--json", "checkpoint", "First"))["id"]
        cls._template_home = home
        cls._template_repo = repo
        cls._template_initial = initial

    @classmethod
    def tearDownClass(cls):
        if cls._template_temp is not None:
            cls._template_temp.cleanup()
            cls._template_temp = None
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        shutil.copytree(self._template_home, self.home, dirs_exist_ok=True)
        self.repo = self.home / ".dotfiles"
        self.initial = self._template_initial

    def git(self, *args, fail=False):
        return self.cmd("git", "--git-dir", self.repo, "--work-tree", self.home, *args, fail=fail)

    def setup_remote(self, name="origin"):
        remote = self.base / name
        self.cmd("git", "init", "--bare", "-b", "main", remote)
        self.git("remote", "add", name, str(remote))
        return remote

    def fake_pacman(self, installed=None, repository=None, defaults=(), explicit=None):
        from support.fake_pacman import fake_pacman

        fake_pacman(
            self, installed=installed, repository=repository, defaults=defaults, explicit=explicit
        )

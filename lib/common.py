"""Small, dependency-free helpers shared by the shell and terminal interfaces."""

import datetime
import fcntl
import json
import os
import re
import shutil
import subprocess
import tempfile
import tomllib
from contextlib import contextmanager
from pathlib import Path

HOME = Path.home()
ROOT = Path(__file__).resolve().parents[1]
OM = Path(os.getenv("OMARCHY_PATH", "/usr/share/omarchy"))
CONFIG = HOME / ".config/dotfiles"
LOCAL = CONFIG / "local.toml"
SHARED = CONFIG / "config.toml"
STATE = HOME / ".local/state/dotfiles"
BW_MISE = HOME / ".config/mise/conf.d/dotfiles-bitwarden.toml"
NAME = re.compile(r"[a-zA-Z0-9_][a-zA-Z0-9._+-]{0,100}")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def name(value):
    require(isinstance(value, str) and NAME.fullmatch(value), f"Invalid name: {value!r}")
    return value


def run(*cmd, check=True, timeout=25, env=None, cwd=HOME, interactive=False, data=None):
    args = list(map(str, cmd))
    result = subprocess.run(
        args,
        check=False,
        cwd=cwd,
        env={**os.environ, **(env or {})},
        capture_output=not interactive,
        timeout=None if interactive else timeout,
        stdin=None if interactive or data is not None else subprocess.DEVNULL,
        input=data,
    )
    if check and result.returncode:
        error = (result.stderr or result.stdout or b"").decode(errors="replace").strip()
        error = re.sub(r"(https?://)[^/\s]+@", r"\1***@", error)
        raise ValueError(error[:1500] or f"{args[0]} exited with {result.returncode}")
    if result.returncode or interactive:
        return ""
    return result.stdout.decode(errors="replace").removesuffix("\n")


def read(path, default=""):
    return path.read_text() if path.exists() else default


def load(path):
    require(not path.is_symlink(), f"Refusing symlink: {path}")
    require(not path.exists() or path.stat().st_size < 512_000, f"Config too large: {path}")
    return tomllib.loads(read(path))


def atomic(path, text, mode=None):
    require(not path.is_symlink(), f"Refusing to replace symlink: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = mode or (path.stat().st_mode & 0o777 if path.exists() else 0o600)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        try:
            f.write(text.encode())
            f.flush()
            os.fchmod(f.fileno(), mode)
            os.replace(f.name, path)
        finally:
            Path(f.name).unlink(missing_ok=True)


def dump(path, obj):
    atomic(path, json.dumps(obj, indent=2, ensure_ascii=False) + "\n")


def backup(paths):
    dest = STATE / "backups" / datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    dest.mkdir(parents=True, mode=0o700)
    for src in paths:
        if not src.exists() and not src.is_symlink():
            continue
        require(src.is_symlink() or src.is_file(), f"Expected file: {src}")
        target = dest / src.relative_to(HOME)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, target, follow_symlinks=False)
    return dest


@contextmanager
def lock():
    STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (STATE / "lock").open("a") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("Another Dotfiles operation is running.") from None
        yield


def fmt(value):
    if isinstance(value, dict):
        return "{ " + ", ".join(f"{name(k)} = {fmt(v)}" for k, v in value.items()) + " }"
    if isinstance(value, list):
        if len(value) > 1:
            return "[\n" + "".join(f"  {fmt(v)},\n" for v in value) + "]"
        return "[" + ", ".join(map(fmt, value)) + "]"
    require(type(value) in (str, int, bool, float), "Unsupported TOML value")
    return json.dumps(value, ensure_ascii=False)


def update(path, section, changes, *, insert_before=()):
    """Replace managed keys, removing overrides set to None. Preserve unrelated tables."""
    src = read(path)
    before = load(path)
    lines = src.splitlines(keepends=True)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    head = f"[{name(section)}]"
    start = next((i + 1 for i, s in enumerate(lines) if s.split("#")[0].strip() == head), None)
    if start is None and all(v is None for v in changes.values()):
        return
    tail = []
    if start is None:
        pos = next(
            (i for i, s in enumerate(lines) if s.split("#")[0].strip() in insert_before), len(lines)
        )
        # Keep leading comments attached to the section that follows.
        while pos < len(lines) and pos and lines[pos - 1].lstrip().startswith("#"):
            pos -= 1
        if pos < len(lines):
            tail = ["\n", *lines[pos:]]
            lines = lines[:pos]
        while lines and not lines[-1].strip():
            lines.pop()
        if lines:
            lines.append("\n")
        lines.append(head + "\n")
        start = len(lines)
    for key, value in changes.items():
        end = next(
            (i for i in range(start, len(lines)) if re.match(r"^\s*\[\[?\w", lines[i])), len(lines)
        )
        pos = next((i for i in range(start, end) if re.match(rf"^\s*{name(key)}\s*=", lines[i])), end)
        stop = pos
        if pos < end:
            while stop < end:
                stop += 1
                try:
                    tomllib.loads("".join(lines[pos:stop]))
                    break
                except tomllib.TOMLDecodeError:
                    pass
        if value is None:
            lines[pos:stop] = []
            before.setdefault(section, {}).pop(key, None)
        else:
            if pos == end:
                if end < len(lines):
                    comment = end
                    while comment > start and lines[comment - 1].lstrip().startswith("#"):
                        comment -= 1
                    if comment > start and not lines[comment - 1].strip():
                        pos = comment
                while pos > start and not lines[pos - 1].strip():
                    pos -= 1
                stop = pos
            lines[pos:stop] = [f"{key} = {fmt(value)}\n"]
            before.setdefault(section, {})[key] = value
    end = next((i for i in range(start, len(lines)) if re.match(r"^\s*\[\[?\w", lines[i])), len(lines))
    content_end = end
    if end < len(lines):
        comment = end
        while comment > start and lines[comment - 1].lstrip().startswith("#"):
            comment -= 1
        if comment > start and not lines[comment - 1].strip():
            content_end = comment
    if (
        lines[start - 1].strip() == head
        and not any(s.strip() for s in lines[start:content_end])
        and not before.get(section)
    ):
        head_idx = start - 1
        while head_idx > 0 and not lines[head_idx - 1].strip():
            head_idx -= 1
        lines[head_idx:content_end] = ["\n"] if head_idx > 0 and content_end < len(lines) else []
        before.pop(section, None)
    result = "".join(lines + tail)
    require(tomllib.loads(result) == before, f"Edit {path} manually to preserve its formatting.")
    atomic(path, result)


def local():
    return load(LOCAL)


def profile():
    return name(local().get("machine", {}).get("profile", "shared"))


def layer(key):
    return {"shared": SHARED, "local": LOCAL}.get(key, CONFIG / "profiles" / (name(key) + ".toml"))

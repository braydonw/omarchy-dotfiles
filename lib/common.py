"""Small, dependency-free helpers shared by the shell and terminal interfaces."""

import datetime
import errno
import fcntl
import json
import os
import re
import secrets
import selectors
import signal
import stat
import subprocess
import sys
import time
import tomllib
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

HOME = Path.home()
ROOT = Path(__file__).resolve().parents[1]
OM = Path(os.getenv("OMARCHY_PATH", "/usr/share/omarchy"))
CONFIG = HOME / ".config/omasync"
LOCAL = CONFIG / "local.toml"
SHARED = CONFIG / "config.toml"
STATE = HOME / ".local/state/omasync"
BW_MISE = HOME / ".config/mise/conf.d/omasync-bitwarden.toml"
NAME = re.compile(r"[a-zA-Z0-9_][a-zA-Z0-9._+-]{0,100}")
BIDI_AND_C1 = re.compile(r"[\x7f-\x9f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]")
DEFAULT_MAX_STDOUT = 8_000_000
DEFAULT_MAX_STDERR = 512_000
MAX_BACKUP_BYTES = 32_000_000
_MISSING = object()
_PANEL_EVENTS_ENABLED = False
_NON_CANCELLABLE_DEPTH = 0
_BOUNDARY_ENTERED = False
_CANCEL_REQUESTED = False
_SIGTERM_INSTALLED = False


class OperationCanceled(BaseException):
    """Raised when SIGTERM cancels an operation outside a non-cancellable commit/write boundary."""


class BusyError(ValueError):
    """Raised when another Omasync process already holds the state lock."""


def set_panel_events(enabled):
    global _PANEL_EVENTS_ENABLED
    _PANEL_EVENTS_ENABLED = bool(enabled)


def emit_panel_event(payload):
    if not _PANEL_EVENTS_ENABLED:
        return
    try:
        sys.stderr.write(
            "@omasync " + json.dumps(payload, ensure_ascii=True, separators=(",", ":")) + "\n"
        )
        sys.stderr.flush()
    except OSError:
        pass


def cancel_requested():
    return _CANCEL_REQUESTED


def check_cancelled():
    if _CANCEL_REQUESTED and _NON_CANCELLABLE_DEPTH == 0 and not _BOUNDARY_ENTERED:
        raise OperationCanceled("Canceled.")


def install_sigterm_handler():
    global _SIGTERM_INSTALLED, _CANCEL_REQUESTED, _BOUNDARY_ENTERED
    _CANCEL_REQUESTED = False
    _BOUNDARY_ENTERED = False

    def _on_sigterm(_signum, _frame):
        global _CANCEL_REQUESTED
        _CANCEL_REQUESTED = True
        if _NON_CANCELLABLE_DEPTH == 0 and not _BOUNDARY_ENTERED:
            raise OperationCanceled("Canceled.")

    signal.signal(signal.SIGTERM, _on_sigterm)
    _SIGTERM_INSTALLED = True


def reset_sigterm_handler():
    global _SIGTERM_INSTALLED, _CANCEL_REQUESTED, _BOUNDARY_ENTERED
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
    _SIGTERM_INSTALLED = False
    _CANCEL_REQUESTED = False
    _BOUNDARY_ENTERED = False


def non_cancellable_depth():
    return _NON_CANCELLABLE_DEPTH


@contextmanager
def non_cancellable(label="commit", *, allow_abort=True):
    """Defer SIGTERM inside a commit/write boundary and notify the panel on stderr."""
    global _NON_CANCELLABLE_DEPTH, _BOUNDARY_ENTERED
    if allow_abort:
        check_cancelled()
    _BOUNDARY_ENTERED = True
    _NON_CANCELLABLE_DEPTH += 1
    if _NON_CANCELLABLE_DEPTH == 1:
        emit_panel_event({"event": "boundary", "cancellable": False, "stage": str(label)})
    try:
        yield
    finally:
        _NON_CANCELLABLE_DEPTH -= 1


def structured_error(message, *, what=None, todo=None, details=None):
    """Build a concise {what, todo, details} error payload with full failure fallback."""
    full = clean(message or "Canceled.")
    if what is not None:
        return {
            "failure": full,
            "what": clean(what),
            "todo": clean(todo or ""),
            "details": clean(details or ""),
        }
    paragraphs = [p.strip() for p in re.split(r"\n{2,}", full) if p.strip()]
    first_para = paragraphs[0] if paragraphs else full
    extra_paras = "\n\n".join(paragraphs[1:]) if len(paragraphs) > 1 else ""
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+(?=[A-Z])", first_para) if s.strip()]
    if len(sentences) >= 2:
        headline = sentences[0]
        action_hint = sentences[-1]
        middle = " ".join(sentences[1:-1])
        combined_details = "\n\n".join(part for part in (middle, extra_paras) if part)
    else:
        headline = first_para
        action_hint = ""
        combined_details = extra_paras
    if len(headline) > 160 and ": " in headline:
        prefix, rest = headline.split(": ", 1)
        headline = prefix + "."
        combined_details = f"{rest}\n\n{combined_details}".strip() if combined_details else rest
    return {
        "failure": full,
        "what": headline,
        "todo": action_hint,
        "details": combined_details,
    }


@dataclass
class RunResult:
    returncode: int
    stdout: bytes
    stderr: bytes
    truncated_stdout: bool = False
    truncated_stderr: bool = False


def require(ok, message):
    if not ok:
        raise ValueError(message)


def name(value):
    require(isinstance(value, str) and NAME.fullmatch(value), f"Invalid name: {value!r}")
    return value


def clean(text):
    """Sanitize untrusted text for terminal output, stripping controls and bidi overrides."""
    raw = BIDI_AND_C1.sub("?", str(text))
    return "".join(c if (c.isprintable() and ord(c) >= 32) or c in "\n\t" else "?" for c in raw)


def printable(value):
    """Replace surrogates, which stand for undecodable file name bytes, so VALUE is valid UTF-8."""
    if isinstance(value, str):
        return re.sub("[\ud800-\udfff]", "\ufffd", value)
    if isinstance(value, dict):
        return {printable(k): printable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [printable(v) for v in value]
    return value


def build_info(root=ROOT):
    """Return the version and Git branch of the Omasync checkout in ROOT, without running Git."""
    info = {"version": "", "branch": ""}
    try:
        manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
        if isinstance(manifest["version"], str):
            info["version"] = manifest["version"]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    try:
        git_dir = root / ".git"
        # In a linked worktree, .git is a file that names the real directory.
        if git_dir.is_file():
            prefix, _, target = git_dir.read_text(encoding="utf-8").strip().partition("gitdir: ")
            if prefix or not target:
                return info
            git_dir = root / target
        head = (git_dir / "HEAD").read_text(encoding="utf-8").strip()
    except (OSError, ValueError):
        return info
    if head.startswith("ref: refs/heads/"):
        branch = head.removeprefix("ref: refs/heads/")
        # Git's reftable format writes this here and keeps the real branch elsewhere.
        info["branch"] = "" if branch == ".invalid" else branch
    elif re.fullmatch(r"[0-9a-f]{40,64}", head):
        info["branch"] = head[:7]
    return info


def scrubbed_git_env(extra=None):
    """Return an environment with all ambient GIT_* variables removed."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    if extra:
        env.update(extra)
    return env


def _kill_process_group(proc):
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    except OSError:
        try:
            proc.kill()
        except OSError:
            pass


def _run_bounded(
    args,
    *,
    cwd,
    env,
    timeout,
    data,
    max_stdout,
    max_stderr,
    allow_truncation,
):
    payload = data.encode() if isinstance(data, str) else data
    proc = subprocess.Popen(
        args,
        cwd=cwd,
        env=env,
        stdin=subprocess.PIPE if payload is not None else subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    sel = selectors.DefaultSelector()
    stdout_chunks = []
    stderr_chunks = []
    stdout_size = 0
    stderr_size = 0
    truncated_stdout = False
    truncated_stderr = False
    overflowed = False
    killed_for_truncation = False
    stdin_view = memoryview(payload) if payload is not None else None
    stdin_off = 0
    deadline = time.monotonic() + timeout if timeout is not None else None

    def close_pipe(pipe):
        if pipe is None:
            return
        try:
            sel.unregister(pipe)
        except (KeyError, ValueError):
            pass
        try:
            pipe.close()
        except OSError:
            pass

    try:
        if proc.stdin is not None:
            if not payload:
                proc.stdin.close()
            else:
                os.set_blocking(proc.stdin.fileno(), False)
                sel.register(proc.stdin, selectors.EVENT_WRITE, "stdin")
        for pipe, tag in ((proc.stdout, "stdout"), (proc.stderr, "stderr")):
            os.set_blocking(pipe.fileno(), False)
            sel.register(pipe, selectors.EVENT_READ, tag)

        while sel.get_map():
            wait = None
            if deadline is not None:
                wait = deadline - time.monotonic()
                if wait <= 0:
                    _kill_process_group(proc)
                    proc.wait()
                    raise subprocess.TimeoutExpired(args, timeout)
                wait = min(wait, 0.25)
            for key, _ in sel.select(timeout=wait):
                tag = key.data
                pipe = key.fileobj
                if tag == "stdin":
                    try:
                        written = os.write(pipe.fileno(), stdin_view[stdin_off : stdin_off + 65536])
                        stdin_off += written
                        if stdin_off >= len(stdin_view):
                            close_pipe(pipe)
                    except BlockingIOError:
                        pass
                    except (BrokenPipeError, OSError):
                        close_pipe(pipe)
                else:
                    try:
                        chunk = os.read(pipe.fileno(), 65536)
                    except BlockingIOError:
                        continue
                    except OSError:
                        close_pipe(pipe)
                        continue
                    if not chunk:
                        close_pipe(pipe)
                        continue
                    if tag == "stdout":
                        if stdout_size + len(chunk) > max_stdout:
                            if allow_truncation:
                                room = max(0, max_stdout - stdout_size)
                                if room:
                                    stdout_chunks.append(chunk[:room])
                                    stdout_size += room
                                truncated_stdout = True
                                killed_for_truncation = True
                                _kill_process_group(proc)
                                close_pipe(proc.stdin)
                                close_pipe(proc.stdout)
                                close_pipe(proc.stderr)
                                break
                            overflowed = True
                            _kill_process_group(proc)
                            close_pipe(proc.stdin)
                            close_pipe(proc.stdout)
                            close_pipe(proc.stderr)
                            break
                        stdout_chunks.append(chunk)
                        stdout_size += len(chunk)
                    else:
                        if stderr_size + len(chunk) > max_stderr:
                            if allow_truncation:
                                room = max(0, max_stderr - stderr_size)
                                if room:
                                    stderr_chunks.append(chunk[:room])
                                    stderr_size += room
                                truncated_stderr = True
                                close_pipe(pipe)
                                continue
                            overflowed = True
                            _kill_process_group(proc)
                            close_pipe(proc.stdin)
                            close_pipe(proc.stdout)
                            close_pipe(proc.stderr)
                            break
                        stderr_chunks.append(chunk)
                        stderr_size += len(chunk)

        if deadline is not None and not overflowed and not killed_for_truncation:
            remaining = deadline - time.monotonic()
            if remaining <= 0 and proc.poll() is None:
                _kill_process_group(proc)
                proc.wait()
                raise subprocess.TimeoutExpired(args, timeout)
            try:
                proc.wait(timeout=max(0.05, remaining))
            except subprocess.TimeoutExpired:
                _kill_process_group(proc)
                proc.wait()
                raise subprocess.TimeoutExpired(args, timeout) from None
        else:
            proc.wait()

        if overflowed:
            raise ValueError(f"{args[0]} output exceeded limit.")

        return RunResult(
            returncode=0 if killed_for_truncation else proc.returncode,
            stdout=b"".join(stdout_chunks),
            stderr=b"".join(stderr_chunks),
            truncated_stdout=truncated_stdout,
            truncated_stderr=truncated_stderr,
        )
    except BaseException:
        if proc.poll() is None:
            _kill_process_group(proc)
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                pass
        raise
    finally:
        for pipe in (proc.stdin, proc.stdout, proc.stderr):
            close_pipe(pipe)
        sel.close()


def run(
    *cmd,
    check=True,
    timeout=25,
    env=None,
    cwd=HOME,
    interactive=False,
    data=None,
    replace_env=False,
    raw=False,
    max_stdout=DEFAULT_MAX_STDOUT,
    max_stderr=DEFAULT_MAX_STDERR,
    allow_truncation=False,
    return_result=False,
):
    args = list(map(str, cmd))
    run_env = dict(env or {}) if replace_env else {**os.environ, **(env or {})}
    if interactive:
        result = subprocess.run(
            args,
            check=False,
            cwd=cwd,
            env=run_env,
            capture_output=False,
            timeout=None,
            stdin=None,
            input=data,
        )
        if check and result.returncode:
            raise ValueError(f"{args[0]} exited with {result.returncode}")
        if return_result:
            return RunResult(result.returncode, b"", b"")
        return b"" if raw else ""

    result = _run_bounded(
        args,
        cwd=cwd,
        env=run_env,
        timeout=timeout,
        data=data,
        max_stdout=max_stdout,
        max_stderr=max_stderr,
        allow_truncation=allow_truncation,
    )
    if return_result:
        if check and result.returncode:
            error = (result.stderr or result.stdout or b"").decode(errors="replace").strip()
            error = re.sub(r"(https?://)[^/\s]+@", r"\1***@", error)
            raise ValueError(error[:1500] or f"{args[0]} exited with {result.returncode}")
        return result
    if check and result.returncode:
        error = (result.stderr or result.stdout or b"").decode(errors="replace").strip()
        error = re.sub(r"(https?://)[^/\s]+@", r"\1***@", error)
        raise ValueError(error[:1500] or f"{args[0]} exited with {result.returncode}")
    if result.returncode:
        return b"" if raw else ""
    if raw:
        return result.stdout
    return result.stdout.decode(errors="replace").removesuffix("\n")


def _default_root(path):
    p = Path(path)
    if p.is_relative_to(HOME):
        return HOME
    if p.is_relative_to(OM):
        return OM
    return p.parent


def _rel_parts(root, path):
    p = Path(path)
    r = Path(root)
    try:
        rel = p.relative_to(r)
    except ValueError:
        raise ValueError(f"Path outside trusted root: {p}") from None
    parts = rel.parts
    require(
        all(part not in ("", ".", "..") and "/" not in part and "\0" not in part for part in parts),
        f"Invalid path: {p}",
    )
    return parts


def open_dir_chain(root, rel_parts, *, create=False, dir_mode=0o755, path_label=""):
    """Walk rel_parts from trusted root using O_DIRECTORY | O_NOFOLLOW at every component."""
    label = path_label or str(Path(root).joinpath(*rel_parts))
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC
    fd = os.open(str(root), flags)
    try:
        for part in rel_parts:
            if create:
                try:
                    os.mkdir(part, dir_mode, dir_fd=fd)
                except FileExistsError:
                    pass
            try:
                nxt = os.open(part, flags | os.O_NOFOLLOW, dir_fd=fd)
            except OSError as exc:
                if exc.errno in (errno.ELOOP, errno.ENOTDIR):
                    raise ValueError(f"Refusing symlink: {label}") from None
                raise
            os.close(fd)
            fd = nxt
        return fd
    except BaseException:
        os.close(fd)
        raise


def _read_fd_bounded(fd, max_bytes, label):
    st = os.fstat(fd)
    require(stat.S_ISREG(st.st_mode), f"Expected regular file: {label}")
    require(st.st_size <= max_bytes, f"File too large: {label}")
    chunks = []
    total = 0
    while True:
        chunk = os.read(fd, min(65536, max_bytes - total + 1))
        if not chunk:
            break
        total += len(chunk)
        require(total <= max_bytes, f"File too large: {label}")
        chunks.append(chunk)
    return b"".join(chunks), st


def read_bytes_under(root, path, *, max_bytes=2_000_000, default=_MISSING):
    """Read a regular file under trusted root without following symlinks at any component."""
    parts = _rel_parts(root, path)
    require(parts, f"Expected file path: {path}")
    try:
        dir_fd = open_dir_chain(root, parts[:-1], create=False, path_label=str(path))
    except FileNotFoundError:
        if default is not _MISSING:
            return default
        raise
    try:
        try:
            fd = os.open(
                parts[-1],
                os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK,
                dir_fd=dir_fd,
            )
        except FileNotFoundError:
            if default is not _MISSING:
                return default
            raise
        except OSError as exc:
            if exc.errno == errno.ELOOP:
                raise ValueError(f"Refusing symlink: {path}") from None
            raise
        try:
            data, _ = _read_fd_bounded(fd, max_bytes, str(path))
            return data
        finally:
            os.close(fd)
    finally:
        os.close(dir_fd)


def read_text_under(root, path, *, max_bytes=2_000_000, default="", errors="strict"):
    data = read_bytes_under(root, path, max_bytes=max_bytes, default=None)
    if data is None:
        return default
    return data.decode("utf-8", errors=errors)


def read_json_under(root, path, *, max_bytes=2_000_000, default=None):
    data = read_bytes_under(root, path, max_bytes=max_bytes, default=None)
    if data is None:
        return {} if default is None else default
    return json.loads(data.decode("utf-8"))


def preflight_unlink_under(root, path, *, missing_ok=True, allow_symlink=False):
    """Verify a path under trusted root can be safely unlinked without following intermediate symlinks."""
    parts = _rel_parts(root, path)
    require(parts, f"Expected file path: {path}")
    try:
        dir_fd = open_dir_chain(root, parts[:-1], create=False, path_label=str(path))
    except FileNotFoundError:
        if missing_ok:
            return
        raise
    try:
        try:
            st = os.lstat(parts[-1], dir_fd=dir_fd)
        except FileNotFoundError:
            if missing_ok:
                return
            raise
        if stat.S_ISLNK(st.st_mode):
            require(allow_symlink, f"Refusing to modify a symlink: {path}")
        else:
            require(stat.S_ISREG(st.st_mode), f"Expected regular file: {path}")
    finally:
        os.close(dir_fd)


def unlink_under(root, path, *, missing_ok=True, allow_symlink=False):
    """Remove a file (or explicitly reviewed symlink) under trusted root without following symlinks."""
    parts = _rel_parts(root, path)
    require(parts, f"Expected file path: {path}")
    try:
        dir_fd = open_dir_chain(root, parts[:-1], create=False, path_label=str(path))
    except FileNotFoundError:
        if missing_ok:
            return
        raise
    try:
        try:
            st = os.lstat(parts[-1], dir_fd=dir_fd)
        except FileNotFoundError:
            if missing_ok:
                return
            raise
        if stat.S_ISLNK(st.st_mode):
            require(allow_symlink, f"Refusing to modify a symlink: {path}")
        else:
            require(stat.S_ISREG(st.st_mode), f"Expected regular file: {path}")
        os.unlink(parts[-1], dir_fd=dir_fd)
    finally:
        os.close(dir_fd)


def copy_file_under(src_root, src_path, dst_root, dst_path, *, max_bytes=2_000_000, mode=None):
    data = read_bytes_under(src_root, src_path, max_bytes=max_bytes)
    atomic(dst_path, data, mode=mode, root=dst_root)


def read(path, default=""):
    p = Path(path)
    root = _default_root(p)
    try:
        return read_text_under(root, p, max_bytes=8_000_000, default=default)
    except FileNotFoundError:
        return default


def load(path):
    p = Path(path)
    root = _default_root(p)
    data = read_bytes_under(root, p, max_bytes=511_999, default=b"")
    return tomllib.loads(data.decode("utf-8"))


def atomic(path, text, mode=None, *, root=None, dir_mode=None):
    p = Path(path)
    trusted = Path(root) if root is not None else _default_root(p)
    parts = _rel_parts(trusted, p)
    require(parts, f"Expected file path: {p}")
    if dir_mode is None:
        dir_mode = 0o700 if p.is_relative_to(STATE) else 0o755
    payload = text.encode("utf-8") if isinstance(text, str) else bytes(text)
    dir_fd = open_dir_chain(trusted, parts[:-1], create=True, dir_mode=dir_mode, path_label=str(p))
    leaf = parts[-1]
    tmp_name = None
    try:
        existing_mode = None
        try:
            st = os.lstat(leaf, dir_fd=dir_fd)
            require(not stat.S_ISLNK(st.st_mode), f"Refusing to replace symlink: {p}")
            require(stat.S_ISREG(st.st_mode), f"Expected regular file: {p}")
            existing_mode = stat.S_IMODE(st.st_mode)
        except FileNotFoundError:
            pass
        final_mode = (
            mode if mode is not None else (existing_mode if existing_mode is not None else 0o600)
        )
        for _ in range(16):
            candidate = f".{leaf}.tmp.{os.getpid()}.{secrets.token_hex(6)}"
            try:
                tmp_fd = os.open(
                    candidate,
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                    0o600,
                    dir_fd=dir_fd,
                )
                tmp_name = candidate
                break
            except FileExistsError:
                continue
        require(tmp_name is not None, f"Could not create temporary file for {p}")
        try:
            view = memoryview(payload)
            written = 0
            while written < len(view):
                written += os.write(tmp_fd, view[written:])
            os.fchmod(tmp_fd, final_mode)
            os.fsync(tmp_fd)
        finally:
            os.close(tmp_fd)
        os.replace(tmp_name, leaf, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
        tmp_name = None
        try:
            os.fsync(dir_fd)
        except OSError as exc:
            if exc.errno not in (errno.EINVAL, errno.EBADF, errno.EROFS):
                raise
    finally:
        if tmp_name is not None:
            try:
                os.unlink(tmp_name, dir_fd=dir_fd)
            except OSError:
                pass
        os.close(dir_fd)


def dump(path, obj, *, root=None):
    atomic(path, json.dumps(printable(obj), indent=2, ensure_ascii=False) + "\n", root=root)


def backup(paths):
    dest = STATE / "backups" / datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    dest_parts = _rel_parts(HOME, dest)
    dest_root_fd = open_dir_chain(HOME, dest_parts, create=True, dir_mode=0o700, path_label=str(dest))
    os.close(dest_root_fd)
    for src in paths:
        src_path = Path(src)
        rel_parts = _rel_parts(HOME, src_path)
        require(rel_parts, f"Expected file: {src_path}")
        try:
            src_dir_fd = open_dir_chain(HOME, rel_parts[:-1], create=False, path_label=str(src_path))
        except FileNotFoundError:
            continue
        try:
            leaf = rel_parts[-1]
            try:
                st = os.lstat(leaf, dir_fd=src_dir_fd)
            except FileNotFoundError:
                continue
            target_parts = dest_parts + rel_parts[:-1]
            dst_dir_fd = open_dir_chain(
                HOME,
                target_parts,
                create=True,
                dir_mode=0o700,
                path_label=str(dest.joinpath(*rel_parts)),
            )
            try:
                if stat.S_ISLNK(st.st_mode):
                    link_target = os.readlink(leaf, dir_fd=src_dir_fd)
                    os.symlink(link_target, leaf, dir_fd=dst_dir_fd)
                else:
                    require(stat.S_ISREG(st.st_mode), f"Expected file: {src_path}")
                    src_fd = os.open(
                        leaf,
                        os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK,
                        dir_fd=src_dir_fd,
                    )
                    try:
                        data, fd_st = _read_fd_bounded(src_fd, MAX_BACKUP_BYTES, str(src_path))
                    finally:
                        os.close(src_fd)
                    dst_fd = os.open(
                        leaf,
                        os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                        0o600,
                        dir_fd=dst_dir_fd,
                    )
                    try:
                        view = memoryview(data)
                        off = 0
                        while off < len(view):
                            off += os.write(dst_fd, view[off:])
                        os.fchmod(dst_fd, stat.S_IMODE(fd_st.st_mode))
                        try:
                            os.utime(dst_fd, ns=(fd_st.st_atime_ns, fd_st.st_mtime_ns))
                        except OSError:
                            pass
                        os.fsync(dst_fd)
                    finally:
                        os.close(dst_fd)
            finally:
                os.close(dst_dir_fd)
        finally:
            os.close(src_dir_fd)
    return dest


@contextmanager
def lock():
    state_parts = _rel_parts(HOME, STATE)
    state_fd = open_dir_chain(HOME, state_parts, create=True, dir_mode=0o700, path_label=str(STATE))
    try:
        try:
            lock_fd = os.open(
                "lock",
                os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK,
                0o600,
                dir_fd=state_fd,
            )
        except OSError as exc:
            if exc.errno == errno.ELOOP:
                raise ValueError(f"Refusing symlink: {STATE / 'lock'}") from None
            if exc.errno in (errno.ENXIO, errno.EISDIR):
                raise ValueError(f"Expected regular lock file: {STATE / 'lock'}") from None
            raise
    finally:
        os.close(state_fd)
    try:
        st = os.fstat(lock_fd)
        require(stat.S_ISREG(st.st_mode), f"Expected regular lock file: {STATE / 'lock'}")
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise BusyError("Another Omasync operation is running.") from None
        yield
    finally:
        os.close(lock_fd)


def fmt(value):
    if isinstance(value, dict):
        return "{ " + ", ".join(f"{name(k)} = {fmt(v)}" for k, v in value.items()) + " }"
    if isinstance(value, list):
        if len(value) > 1:
            return "[\n" + "".join(f"  {fmt(v)},\n" for v in value) + "]"
        return "[" + ", ".join(map(fmt, value)) + "]"
    require(type(value) in (str, int, bool, float), "Unsupported TOML value")
    return json.dumps(value, ensure_ascii=False)


SECTION_ORDER = (
    "machine",
    "repository",
    "checkpoints",
    "sync",
    "notifications",
    "apps",
    "setup",
    "defaults",
    "plugins",
    "themes",
    "launchers.omarchy",
    "launchers.web",
    "launchers.tui",
)
_SECTION_SLOTS = {title: slot for slot, title in enumerate(SECTION_ORDER)}
_HEADER = re.compile(r"\s*(\[\[?)\s*([\w-]+(?:\s*\.\s*[\w-]+)*)\s*\]\]?\s*(?:#.*)?\s*")


def config_lines(path):
    """Return editable TOML lines, each ending in a newline."""
    lines = read(path).splitlines(keepends=True)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    return lines


def config_headers(lines):
    """Yield (line index, dotted name, is an array of tables) for every TOML heading."""
    for index, line in enumerate(lines):
        if match := _HEADER.fullmatch(line):
            yield index, re.sub(r"\s", "", match[2]), match[1] == "[["


def _is_comment(line):
    return line.lstrip().startswith("#")


def block_start(lines, header):
    """Include the comment lines directly above a heading, unless they sit under another heading."""
    start = header
    while start and _is_comment(lines[start - 1]):
        start -= 1
    return header if start and _HEADER.fullmatch(lines[start - 1]) else start


def block_end(lines, header):
    """Return the end of a table, leaving out separate comments and those above the next heading."""
    limit = next((i for i, _, _ in config_headers(lines) if i > header), len(lines))
    if limit < len(lines):
        limit = block_start(lines, limit)
    end = limit
    while end > header + 1 and (not lines[end - 1].strip() or _is_comment(lines[end - 1])):
        end -= 1
    while end < limit and _is_comment(lines[end]):
        end += 1
    return end


def section_position(lines, section):
    """Find where a missing section belongs without moving the sections already there."""
    slot = _SECTION_SLOTS.get(section)
    if slot is None:
        return len(lines)
    present = [
        (_SECTION_SLOTS[title], index)
        for index, title, _ in config_headers(lines)
        if title in _SECTION_SLOTS
    ]
    earlier = [item for item in present if item[0] <= slot]
    if earlier:
        return block_end(lines, max(earlier)[1])
    return block_start(lines, min(present)[1]) if present else len(lines)


def replace_block(lines, start, stop, block=()):
    """Swap whole blocks in place with one blank line on each side. Return the new block's index."""
    while start and not lines[start - 1].strip():
        start -= 1
    while stop < len(lines) and not lines[stop].strip():
        stop += 1
    before = ["\n"] if start and (block or stop < len(lines)) else []
    after = ["\n"] if block and stop < len(lines) else []
    lines[start:stop] = [*before, *block, *after]
    return start + len(before)


def _trailing_comment(statement):
    """Return the comment that ends a key's last line, including the space before it."""
    for match in re.finditer(r"[ \t]*#", statement):
        rest = statement[match.start() :].rstrip("\r\n")
        if "\n" in rest:
            continue
        try:
            tomllib.loads(statement[: match.start()])
        except tomllib.TOMLDecodeError:
            continue
        return rest
    return ""


def _sorted_position(lines, header, end, key):
    """Return where a key belongs in an alphabetical table, or None to add it at the end."""
    for i in range(header + 1, end):
        match = re.match(r"\s*([\w-]+)\s*=", lines[i])
        if match and match[1] > key:
            start = i
            while start > header + 1 and _is_comment(lines[start - 1]):
                start -= 1
            # Comments right under the heading describe the table, not its first key.
            return i if start == header + 1 else start
    return None


def edit_keys(lines, header, changes, *, alphabetical=False):
    """Set or remove (None) keys of the table at this heading, leaving its other lines alone."""
    for key, value in changes.items():
        end = next((i for i, _, _ in config_headers(lines) if i > header), len(lines))
        pos = next(
            (i for i in range(header + 1, end) if re.match(rf"\s*{re.escape(name(key))}\s*=", lines[i])),
            None,
        )
        if pos is None:
            if value is not None:
                at = _sorted_position(lines, header, end, key) if alphabetical else None
                lines.insert(block_end(lines, header) if at is None else at, f"{key} = {fmt(value)}\n")
            continue
        stop = pos
        while stop < end:
            stop += 1
            try:
                tomllib.loads("".join(lines[pos:stop]))
                break
            except tomllib.TOMLDecodeError:
                pass
        if value is None:
            lines[pos:stop] = []
        else:
            comment = _trailing_comment("".join(lines[pos:stop]))
            lines[pos:stop] = [f"{key} = {fmt(value)}{comment}\n"]


def checked_config(path, lines, expected):
    """Join edited lines only when they still parse to exactly the expected data."""
    result = "".join(lines)
    if read(path).partition("\n")[0].endswith("\r"):
        result = re.sub(r"(?<!\r)\n", "\r\n", result)  # Keep the file's own line endings.
    if len(result.encode("utf-8")) > 511_999:
        raise ValueError(f"Updated configuration {path.name} exceeds the maximum supported file size.")
    try:
        parsed = tomllib.loads(result)
    except tomllib.TOMLDecodeError:
        parsed = None
    require(parsed == expected, f"Edit {path} manually to preserve its formatting.")
    return result


def render_update(path, section, changes):
    """Return updated TOML text, or None when there is nothing to remove."""
    data = load(path)
    lines = config_lines(path)
    header = next((i for i, title, many in config_headers(lines) if title == section and not many), None)
    if header is None:
        if all(value is None for value in changes.values()):
            table = data
            for part in section.split("."):
                table = table.get(part, {}) if isinstance(table, dict) else {}
            require(not changes.keys() & table.keys(), f"Edit [{section}] in {path} manually.")
            return None
        at = section_position(lines, section)
        header = replace_block(lines, at, at, [f"[{name(section)}]\n"])
    edit_keys(lines, header, changes, alphabetical=section == "defaults")
    parent, key = data, section
    if section == "launchers.omarchy":
        parent, key = data.setdefault("launchers", {}), "omarchy"
    table = parent.setdefault(key, {})
    for item, value in changes.items():
        if value is None:
            table.pop(item, None)
        else:
            table[item] = value
    if not table and lines[header].strip() == f"[{section}]":
        end = block_end(lines, header)
        if end == header + 1:
            replace_block(lines, header, end)
            del parent[key]
            if parent is not data and not parent:
                del data["launchers"]
    return checked_config(path, lines, data)


def update(path, section, changes):
    """Replace managed keys, removing overrides set to None. Preserve unrelated tables."""
    text = render_update(path, section, changes)
    if text is not None:
        atomic(path, text)


def local():
    return load(LOCAL)


def profile():
    return name(local().get("machine", {}).get("profile", "shared"))


def layer(key):
    return {"shared": SHARED, "local": LOCAL}.get(key, CONFIG / "profiles" / (name(key) + ".toml"))

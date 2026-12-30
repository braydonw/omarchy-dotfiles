"""Plan and run reviewed local setup tasks without shell interpolation.

A task directory under ~/.config/omasync/setup/<name>/ has an executable
install, optional packages (Arch names), and optional services (literal
systemd .service units). Receipts in ~/.local/state/omasync/tasks.json cover
all files by digest. Plans never execute task code.
"""

import errno
import hashlib
import os
import re
import stat
from pathlib import Path

from common import (
    CONFIG,
    HOME,
    NAME,
    STATE,
    clean,
    dump,
    open_dir_chain,
    read_json_under,
    require,
    run,
)

TASKS, RECEIPTS = CONFIG / "setup", STATE / "tasks.json"
PACKAGE = re.compile(r"[a-z0-9][a-z0-9@._+-]{0,99}")
SERVICE = re.compile(r"(?!.*\.\.)[A-Za-z0-9][A-Za-z0-9_.@-]{0,99}\.service")
DIGEST = re.compile(r"[0-9a-f]{64}")
MAX_FILES, MAX_FILE, MAX_TOTAL, MAX_PATH = 256, 512_000, 2_000_000, 1024


def _optional(files, name, task, pattern):
    if name not in files:
        return ()
    mode, raw = files[name]
    require(stat.S_ISREG(mode), f"Setup task {name} must be a regular file: {task}")
    try:
        lines = raw.decode("utf-8").splitlines()
    except UnicodeDecodeError:
        raise ValueError(f"Review setup task {name} file: {task}") from None
    entries = [line for raw_line in lines if (line := raw_line.strip()) and not line.startswith("#")]
    for line in entries:
        require(pattern.fullmatch(line), f"Invalid {name[:-1]} in setup task {task}: {line!r}")
    return tuple(sorted(set(entries)))


def _collect_fd(dir_fd, prefix, files, total):
    names = sorted(os.listdir(dir_fd))
    for entry_name in names:
        rel = f"{prefix}/{entry_name}" if prefix else entry_name
        require(not entry_name.startswith("."), f"Hidden setup task path: {rel}")
        require(NAME.fullmatch(entry_name), f"Unsafe setup task filename: {entry_name!r}")
        require(len(rel.encode("utf-8")) <= MAX_PATH, f"Setup task path too long: {rel}")
        info = os.lstat(entry_name, dir_fd=dir_fd)
        require(not stat.S_ISLNK(info.st_mode), f"Refusing symlink in setup task: {rel}")
        if stat.S_ISDIR(info.st_mode):
            try:
                child_fd = os.open(
                    entry_name,
                    os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                    dir_fd=dir_fd,
                )
            except OSError as exc:
                if exc.errno in (errno.ELOOP, errno.ENOTDIR):
                    raise ValueError(f"Refusing symlink in setup task: {rel}") from None
                raise
            try:
                _collect_fd(child_fd, rel, files, total)
            finally:
                os.close(child_fd)
            continue
        require(stat.S_ISREG(info.st_mode), f"Unsupported file type in setup task: {rel}")
        require(len(files) < MAX_FILES, "Too many files in setup task")
        require(info.st_size <= MAX_FILE, f"Setup task file too large: {rel}")
        require(total[0] + info.st_size <= MAX_TOTAL, "Setup task files too large")
        try:
            fd = os.open(
                entry_name,
                os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK,
                dir_fd=dir_fd,
            )
        except OSError as exc:
            if exc.errno == errno.ELOOP:
                raise ValueError(f"Refusing symlink in setup task: {rel}") from None
            raise
        try:
            fd_info = os.fstat(fd)
            require(stat.S_ISREG(fd_info.st_mode), f"Unsupported file type in setup task: {rel}")
            require(fd_info.st_size <= MAX_FILE, f"Setup task file too large: {rel}")
            chunks = []
            size = 0
            while True:
                chunk = os.read(fd, min(65536, MAX_FILE - size + 1))
                if not chunk:
                    break
                size += len(chunk)
                require(size <= MAX_FILE, f"Setup task file too large: {rel}")
                chunks.append(chunk)
            data = b"".join(chunks)
        finally:
            os.close(fd)
        require(total[0] + len(data) <= MAX_TOTAL, "Setup task files too large")
        total[0] += len(data)
        files[rel] = (fd_info.st_mode, data)


def snapshot(task):
    """Validate one task and return its executable, packages, services, and digest."""
    require(isinstance(task, str) and NAME.fullmatch(task), f"Invalid setup task name: {task!r}")
    directory = TASKS / task
    try:
        rel_parts = directory.relative_to(HOME).parts
    except ValueError:
        raise ValueError(f"Setup task outside home: {task}") from None
    try:
        dir_fd = open_dir_chain(HOME, rel_parts, create=False, path_label=str(directory))
    except FileNotFoundError:
        raise ValueError(f"Setup task not found: {task}") from None
    files = {}
    try:
        _collect_fd(dir_fd, "", files, [0])
    finally:
        os.close(dir_fd)
    require("install" in files, f"Setup task needs a regular install file: {task}")
    require(stat.S_IMODE(files["install"][0]) & 0o111, f"Setup task install is not executable: {task}")
    base = Path(os.path.abspath(directory))
    digest = hashlib.sha256()
    for relative, (mode, data) in sorted(files.items()):
        digest.update(relative.encode("utf-8") + b"\0")
        digest.update(f"{stat.S_IMODE(mode):03o}\0{len(data)}\0".encode("ascii"))
        digest.update(data)
    return {
        "name": task,
        "dir": base,
        "install": base / "install",
        "packages": _optional(files, "packages", task, PACKAGE),
        "services": _optional(files, "services", task, SERVICE),
        "digest": digest.hexdigest(),
        "files": sorted(files),
    }


def receipts():
    try:
        data = read_json_under(HOME, RECEIPTS, max_bytes=1_999_999, default={})
    except (OSError, ValueError) as exc:
        if "Refusing symlink" in str(exc):
            raise
        raise ValueError(f"Review {RECEIPTS}") from None
    require(isinstance(data, dict), f"Review {RECEIPTS}")
    for key, value in data.items():
        require(
            isinstance(key, str)
            and NAME.fullmatch(key)
            and isinstance(value, dict)
            and isinstance(value.get("digest"), str)
            and DIGEST.fullmatch(value["digest"])
            and isinstance(value.get("packages", []), list)
            and all(isinstance(p, str) and PACKAGE.fullmatch(p) for p in value.get("packages", [])),
            f"Review {RECEIPTS}",
        )
    return data


def _record(info):
    data = receipts()
    data[info["name"]] = {"digest": info["digest"], "packages": list(info["packages"])}
    dump(RECEIPTS, {key: data[key] for key in sorted(data)})


def missing(required):
    return [p for p in required if run("pacman", "-Q", "--", p, check=False).split(" ", 1)[0] != p]


def _check_packages(info):
    absent = missing(info["packages"])
    require(not absent, f"Setup task {info['name']} requires installed packages: {', '.join(absent)}.")


def _unhealthy(info):
    bad = []
    for service in info["services"]:
        enabled = run("systemctl", "is-enabled", service, check=False).strip() == "enabled"
        active = run("systemctl", "is-active", service, check=False).strip() == "active"
        if not (enabled and active):
            states = [label for label, ok in (("disabled", enabled), ("inactive", active)) if not ok]
            bad.append(f"{service} ({', '.join(states)})")
    return bad


def verify(item):
    require(isinstance(item, dict) and item.get("kind") == "setup", "Invalid setup operation")
    task, expected = item.get("name"), item.get("digest")
    require(isinstance(expected, str), f"Review setup task before running: {task}")
    info = snapshot(task)
    require(info["digest"] == expected, f"Setup task changed after review: {task}. Review the plan.")
    return info


def plan(names, installing=()):
    """Return plan rows for pending setup tasks. Never executes task code."""
    installing, rows = set(installing), []
    for task in dict.fromkeys(names):
        require(isinstance(task, str) and NAME.fullmatch(task), f"Invalid setup task name: {task!r}")
        info = snapshot(task)
        saved = receipts().get(task)
        matched = saved is not None and saved["digest"] == info["digest"]
        absent, unhealthy = missing(info["packages"]), _unhealthy(info)
        if matched and not absent and not unhealthy and not set(info["packages"]) & installing:
            continue
        value = f"{info['install']} · runs code as your user; review before running"
        if absent:
            value += f" · missing packages: {', '.join(absent)}"
        if unhealthy:
            value += f" · unhealthy services: {', '.join(unhealthy)}"
        rows.append(
            {
                "kind": "setup",
                "name": task,
                "value": clean(value),
                "digest": info["digest"],
                "install": str(info["install"]),
                "packages": list(info["packages"]),
                "services": list(info["services"]),
                "missing": absent,
            }
        )
    return rows


def execute(item, confirm):
    current = verify(item)
    _check_packages(current)
    confirm(
        clean(f"Run setup task {current['name']}? {current['install']} runs as your user; review it.")
    )
    current = verify(item)
    _check_packages(current)
    data = receipts()
    if data.pop(current["name"], None) is not None:
        dump(RECEIPTS, {key: data[key] for key in sorted(data)})
    run(current["install"], interactive=True, cwd=current["dir"])
    unhealthy = _unhealthy(current)
    require(not unhealthy, f"Setup task {current['name']} services unhealthy: {', '.join(unhealthy)}")
    _record(current)
    return {"kind": "setup", "name": current["name"], "digest": current["digest"]}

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
MAX_RISKS = 50
UNIT_DIRS = ("/etc/systemd/system", "/run/systemd/system", "/usr/lib/systemd/system")
RISK_PATTERNS = (
    (
        "network-fetch",
        re.compile(r"(?<![\w-])(?:curl|wget|urllib|requests)(?![\w-])|https?://|\bgit\s+clone\b"),
    ),
    (
        "privilege-escalation",
        re.compile(r"(?<![\w-])(?:sudo|doas|pkexec)(?![\w-])|(?<![\w-])su\s+"),
    ),
    (
        "shell-eval",
        re.compile(
            r"(?<![\w-])eval\s|(?<![\w-])exec\s|\|\s*(?:sh|bash)\b|"
            r"(?<![\w-])(?:sh|bash)\s+-c\b|(?<![\w-])source\s"
        ),
    ),
    (
        "env-hook",
        re.compile(
            r"\b(?:LD_PRELOAD|LD_LIBRARY_PATH|BASH_ENV|PROMPT_COMMAND|PYTHONPATH|"
            r"GIT_SSH_COMMAND)\b|(?<!\w)ENV="
        ),
    ),
    ("service-control", re.compile(r"\b(?:systemctl|journalctl)\b|\bservice\s")),
)


def scan_risks(files):
    """Summarize high-risk script primitives without exposing script content."""
    risks = []
    for relative, (_mode, raw) in sorted(files.items()):
        if relative in ("packages", "services") or b"\0" in raw:
            continue
        text = raw.decode("utf-8", errors="replace")
        for line_number, raw_line in enumerate(text.splitlines(), 1):
            stripped = raw_line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            for category, pattern in RISK_PATTERNS:
                if pattern.search(raw_line):
                    risks.append({"file": relative, "line": line_number, "category": category})
    risks.sort(key=lambda item: (item["file"], item["line"], item["category"]))
    return risks[:MAX_RISKS]


def _exec_start_binary(value):
    """Return only the executable path from an ExecStart= value, omitting arguments."""
    cleaned = value.strip().lstrip("-@+!:")
    if not cleaned:
        return ""
    if cleaned[0] in ('"', "'"):
        quote = cleaned[0]
        end = cleaned.find(quote, 1)
        return cleaned[1:end] if end > 1 else ""
    parts = cleaned.split(None, 1)
    return parts[0] if parts else ""


def _systemd_logical_lines(text):
    """Join systemd backslash line continuations while skipping comments and blanks."""
    logical = []
    current = ""
    continuing = False
    for raw_line in text.splitlines():
        if not continuing:
            stripped = raw_line.lstrip()
            if not stripped or stripped.startswith(("#", ";")):
                continue
            current = stripped
        else:
            if raw_line.lstrip().startswith(("#", ";")):
                continue
            current += " " + raw_line.strip()
        if current.endswith("\\"):
            # Count trailing backslashes; only an odd count continues the line.
            bs = len(current) - len(current.rstrip("\\"))
            if bs % 2 == 1:
                current = current[:-1]
                continuing = True
                continue
        logical.append(current)
        current = ""
        continuing = False
    if current:
        logical.append(current)
    return logical


def _read_unit(path):
    """Return (status, bytes_or_none) without following symlinks or falling through."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return ("absent", None)
    except OSError:
        return ("unreadable", None)
    if stat.S_ISLNK(st.st_mode):
        try:
            target = os.readlink(path)
        except OSError:
            return ("symlink", None)
        return ("masked" if target == "/dev/null" else "symlink", None)
    if not stat.S_ISREG(st.st_mode):
        return ("unreadable", None)
    if st.st_size > MAX_FILE:
        return ("too_large", None)
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK
    try:
        fd = os.open(path, flags)
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            return ("symlink", None)
        return ("unreadable", None)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            return ("unreadable", None)
        if info.st_size > MAX_FILE:
            return ("too_large", None)
        chunks, size = [], 0
        while True:
            chunk = os.read(fd, min(65536, MAX_FILE - size + 1))
            if not chunk:
                break
            size += len(chunk)
            if size > MAX_FILE:
                return ("too_large", None)
            chunks.append(chunk)
        return ("present", b"".join(chunks))
    except OSError:
        return ("unreadable", None)
    finally:
        os.close(fd)


def installed_service_units(services, unit_dirs=None):
    """Report current on-disk unit files/executables for declared task services."""
    dirs = UNIT_DIRS if unit_dirs is None else unit_dirs
    units = []
    for service in services:
        require(
            isinstance(service, str) and SERVICE.fullmatch(service),
            f"Invalid service name: {service!r}",
        )
        found_path, exec_start, state = "", [], "absent"
        for directory in dirs:
            candidate = os.path.join(os.fspath(directory), service)
            status, data = _read_unit(candidate)
            if status == "absent":
                continue
            found_path = candidate
            state = status
            if status == "present" and data is not None:
                text = data.decode("utf-8", errors="replace")
                for line in _systemd_logical_lines(text):
                    if line.startswith("ExecStart="):
                        binary = _exec_start_binary(line[len("ExecStart=") :])
                        if binary:
                            exec_start.append(binary)
            break
        units.append(
            {
                "service": service,
                "path": found_path,
                "exec_start": exec_start,
                "state": state,
                "label": "current on-disk unit state",
            }
        )
    return units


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
    services = _optional(files, "services", task, SERVICE)
    return {
        "name": task,
        "dir": base,
        "install": base / "install",
        "packages": _optional(files, "packages", task, PACKAGE),
        "services": services,
        "risks": scan_risks(files),
        "service_units": installed_service_units(services),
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
        if info["risks"]:
            counts = {}
            for risk in info["risks"]:
                counts[risk["category"]] = counts.get(risk["category"], 0) + 1
            summary = ", ".join(
                f"{name} ({counts[name]})" for name, _pattern in RISK_PATTERNS if name in counts
            )
            value += f" · risk signals: {summary}"
        rows.append(
            {
                "kind": "setup",
                "name": task,
                "value": clean(value),
                "digest": info["digest"],
                "install": str(info["install"]),
                "packages": list(info["packages"]),
                "services": list(info["services"]),
                "risks": list(info["risks"]),
                "service_units": list(info["service_units"]),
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

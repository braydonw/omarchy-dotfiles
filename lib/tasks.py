"""Plan and run reviewed local setup tasks without shell interpolation.

A task directory under ~/.config/dotfiles/setup/<name>/ has an executable
install, optional packages (Arch names), and optional services (literal
systemd .service units). Receipts in ~/.local/state/dotfiles/tasks.json cover
all files by digest. Plans never execute task code.
"""

import hashlib
import json
import os
import re
import stat
from pathlib import Path

from common import CONFIG, NAME, STATE, dump, require, run

TASKS, RECEIPTS = CONFIG / "setup", STATE / "tasks.json"
PACKAGE = re.compile(r"[a-z0-9][a-z0-9@._+-]{0,99}")
SERVICE = re.compile(r"(?!.*\.\.)[A-Za-z0-9][A-Za-z0-9_.@-]{0,99}\.service")
DIGEST = re.compile(r"[0-9a-f]{64}")
MAX_FILES, MAX_FILE, MAX_TOTAL, MAX_PATH = 256, 512_000, 2_000_000, 1024


def _optional(directory, files, name, task, pattern):
    target = directory / name
    if not target.exists():
        return ()
    require(stat.S_ISREG(target.lstat().st_mode), f"Setup task {name} must be a regular file: {task}")
    try:
        lines = files[name][1].decode("utf-8").splitlines()
    except (KeyError, UnicodeDecodeError):
        raise ValueError(f"Review setup task {name} file: {task}") from None
    entries = [line for raw in lines if (line := raw.strip()) and not line.startswith("#")]
    for line in entries:
        require(pattern.fullmatch(line), f"Invalid {name[:-1]} in setup task {task}: {line!r}")
    return tuple(sorted(set(entries)))


def _collect(directory, prefix, files, total):
    for entry in sorted(directory.iterdir(), key=lambda p: p.name):
        rel = f"{prefix}/{entry.name}" if prefix else entry.name
        require(not entry.name.startswith("."), f"Hidden setup task path: {rel}")
        require(NAME.fullmatch(entry.name), f"Unsafe setup task filename: {entry.name!r}")
        require(len(rel.encode("utf-8")) <= MAX_PATH, f"Setup task path too long: {rel}")
        info = entry.lstat()
        require(not stat.S_ISLNK(info.st_mode), f"Refusing symlink in setup task: {rel}")
        if stat.S_ISDIR(info.st_mode):
            _collect(entry, rel, files, total)
            continue
        require(stat.S_ISREG(info.st_mode), f"Unsupported file type in setup task: {rel}")
        require(len(files) < MAX_FILES, "Too many files in setup task")
        require(info.st_size <= MAX_FILE, f"Setup task file too large: {rel}")
        require(total[0] + info.st_size <= MAX_TOTAL, "Setup task files too large")
        with entry.open("rb") as handle:
            data = handle.read(MAX_FILE + 1)
        require(len(data) <= MAX_FILE, f"Setup task file too large: {rel}")
        require(total[0] + len(data) <= MAX_TOTAL, "Setup task files too large")
        total[0] += len(data)
        files[rel] = (info.st_mode, data)


def snapshot(task):
    """Validate one task and return its executable, packages, services, and digest."""
    require(isinstance(task, str) and NAME.fullmatch(task), f"Invalid setup task name: {task!r}")
    for path in (TASKS, TASKS / task):
        try:
            info = path.lstat()
        except FileNotFoundError:
            raise ValueError(f"Setup task not found: {task}") from None
        require(not stat.S_ISLNK(info.st_mode), f"Refusing symlink: {path}")
        require(stat.S_ISDIR(info.st_mode), f"Expected a directory: {path}")
    directory, files = TASKS / task, {}
    _collect(directory, "", files, [0])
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
        "packages": _optional(directory, files, "packages", task, PACKAGE),
        "services": _optional(directory, files, "services", task, SERVICE),
        "digest": digest.hexdigest(),
        "files": sorted(files),
    }


def receipts():
    try:
        info = RECEIPTS.lstat()
    except FileNotFoundError:
        return {}
    require(not stat.S_ISLNK(info.st_mode), f"Refusing symlink: {RECEIPTS}")
    require(stat.S_ISREG(info.st_mode) and info.st_size < 2_000_000, f"Review {RECEIPTS}")
    try:
        data = json.loads(RECEIPTS.read_text())
    except (OSError, ValueError):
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
                "value": value,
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
    confirm(f"Run setup task {current['name']}? {current['install']} runs as your user; review it.")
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

"""Periodic status checks and desktop reminders. The CLI holds the Omasync lock."""

import contextlib
import json
import subprocess
import time

import configuration as cfg
from common import HOME, LOCAL, ROOT, STATE, dump, read, read_json_under, run

TICK = STATE / "tick.json"
LOCAL_REMINDERS = {"uncommitted": "files", "unpushed": "ahead"}


def strings():
    return json.loads(read(ROOT / "i18n/en.json"))


def send(title, body):
    try:
        run(
            "omarchy",
            "notification",
            "send",
            "--sticky",
            title,
            body,
            "--exec",
            "omarchy-shell",
            "braydonw.omasync",
            "open",
            timeout=5,
        )
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return False
    return True


def dismiss(memo, labels, key):
    # Restored cards may have new IDs. Each type has a distinct headline.
    previous = memo.get(key)
    title = None
    if key == "remote" and isinstance(previous, dict):
        title = labels["notification." + previous["kind"]]
    elif key in LOCAL_REMINDERS and previous == 0:
        title = labels["notification." + key + ".title"]
    elif key == "defaults_notice" and previous:
        title = labels["notification.default.title"]
    if title:
        try:
            run("omarchy-shell", "notifications", "dismiss", title, timeout=5)
        except (OSError, ValueError, subprocess.TimeoutExpired):
            return False
    memo.pop(key, None)
    return True


def open_defaults(names, rows):
    """Return the named defaults that still differ from the configuration, or that are unreadable."""
    return {
        row["name"]: names[row["name"]]
        for row in rows
        if row["name"] in names
        and (
            row["state"] == "unknown"
            or (row["state"] in ("changed", "unsaved") and names[row["name"]] == row["current"])
        )
    }


def replace_default_notice(memo, labels, remaining):
    """Keep one reminder that names only the defaults still to save. Return False to try again."""
    if remaining == memo.get("defaults_notice", {}):
        return True
    if "defaults_notice" in memo and not dismiss(memo, labels, "defaults_notice"):
        return False
    if not remaining:
        return True
    body = [
        labels["notification.default"].replace("%1", labels["default." + k]).replace("%2", v)
        for k, v in remaining.items()
    ]
    body.append(labels["notification.default.action"])
    if not send(labels["notification.default.title"], " ".join(body)):
        # Forget these readings so the next check reports them as changed.
        memo.setdefault("defaults", {}).update(dict.fromkeys(remaining, ""))
        return False
    memo["defaults_notice"] = remaining
    return True


def default_notice(enabled, memo, labels):
    """Remind once when a default changes on this machine and the configuration does not have it."""
    rows = cfg.default_rows()
    # The first reading only sets the starting point, where an empty value means none was chosen.
    seen = memo.setdefault("defaults", {})
    changed = {
        row["name"]: row["current"]
        for row in rows
        if row["current"] and seen.get(row["name"], row["current"]) != row["current"]
    }
    remaining = open_defaults({**memo.get("defaults_notice", {}), **changed}, rows) if enabled else {}
    if not replace_default_notice(memo, labels, remaining):
        return
    for row in rows:
        if row["current"]:
            seen[row["name"]] = row["current"]
        elif row["state"] == "unset":
            seen.setdefault(row["name"], "")


@contextlib.contextmanager
def expected_defaults():
    """Treat a default that a reviewed operation changes as seen, such as by installing a terminal."""
    kinds = cfg.SCHEMA["defaults"]
    before = {kind: cfg.current_default(kind) for kind in kinds}
    try:
        yield
    finally:
        try:
            memo = read_json_under(HOME, TICK, default={})
            after = {kind: cfg.current_default(kind) for kind in kinds}
            # Without an earlier reading there is no telling what the operation changed.
            changed = {k: v for k, v in after.items() if v and before[k] not in (None, v)}
            if changed and "defaults" in memo:
                memo["defaults"].update(changed)
                dump(TICK, memo)
        except (OSError, ValueError, TypeError, AttributeError):
            # At worst this leaves an extra reminder. It must not hide the operation's result.
            pass


def clear_resolved(status, *, remote_off=False):
    """Retire resolved reminders immediately after a successful CLI operation."""
    try:
        memo = read_json_under(HOME, TICK, default={})
        resolved = [key for key, field in LOCAL_REMINDERS.items() if key in memo and not status[field]]
        if "remote" in memo and (remote_off or not status["behind"]):
            resolved.append("remote")
        if "defaults_notice" in memo:
            enabled = cfg.config().get("notifications", {}).get("default_changes", True)
            remaining = open_defaults(memo["defaults_notice"], cfg.default_rows()) if enabled else {}
            replace_default_notice(memo, strings(), remaining)
            dump(TICK, memo)
        if resolved:
            labels = strings()
            for key in resolved:
                dismiss(memo, labels, key)
            dump(TICK, memo)
    except (OSError, ValueError, KeyError, TypeError):
        # Notification cleanup must not turn a successful Git operation into a failure.
        pass


def pull_state(repo, status, oid):
    if status["conflict"]:
        return "conflict"
    if status["ahead"]:
        return "diverged"
    if status["files"]:
        return "dirty"
    if status["upstream"] != "origin/" + status["branch"]:
        return "blocked"
    try:
        # Use the same protected-path and untracked-file checks as pull.
        repo.incoming(oid)
    except (ValueError, OSError, subprocess.TimeoutExpired):
        return "blocked"
    return "ready"


def remote_notice(repo, status, enabled, memo, labels):
    if not enabled or not status["behind"]:
        dismiss(memo, labels, "remote")
        return
    if status["error"]:
        return
    oid = repo.git("rev-parse", "--verify", "@{u}")
    kind = pull_state(repo, status, oid)
    ahead, behind = status["ahead"], status["behind"]
    current = {"tip": oid, "kind": kind, "ahead": ahead, "behind": behind}
    if memo.get("remote") == current or not dismiss(memo, labels, "remote"):
        return

    def count(key, n):
        forms = labels["notification." + key]
        return forms["one" if n == 1 else "other"].replace("%1", str(n))

    body = count("incoming", behind)
    if kind == "diverged":
        body += " " + count("outgoing", ahead)
    body += " " + labels["notification." + kind + ".action"]
    if send(labels["notification." + kind], body):
        memo["remote"] = current


def tick(repo):
    if not repo.exists() or not LOCAL.is_file():
        return
    memo = read_json_under(HOME, TICK, default={})
    now = int(time.time())
    config = cfg.config()
    interval = cfg.seconds(cfg.check_interval(config))
    enabled = bool(interval and repo.git("remote", "get-url", "origin", check=False))
    if enabled and now - memo.get("attempt", 0) >= interval:
        memo["attempt"] = now
        try:
            repo.fetch()
        except (ValueError, subprocess.TimeoutExpired):
            pass
    status = repo.status()
    dump(STATE / "status.json", status)
    settings = config.get("notifications", {})
    labels = strings()
    remote_notice(repo, status, enabled and settings.get("remote_changes", True), memo, labels)
    default_notice(settings.get("default_changes", True), memo, labels)
    for key, field in LOCAL_REMINDERS.items():
        delay = cfg.seconds(settings.get(key + "_after", "off"))
        if not status[field] or not delay:
            dismiss(memo, labels, key)
            continue
        # A timestamp starts the delay. Zero means already sent, even if dismissed.
        saved = memo.setdefault(key, now)
        if saved and now - saved >= delay:
            label = "notification." + key
            if send(labels[label + ".title"], labels[label]):
                memo[key] = 0
    dump(TICK, memo)

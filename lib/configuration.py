"""Resolve TOML preferences, preview changes, and apply selected operations."""

import difflib
import json
import re

import apps
import launchers
import tasks
from common import (
    BINDINGS,
    CONFIG,
    HOME,
    LOCAL,
    OM,
    SHARED,
    atomic,
    backup,
    dump,
    layer,
    load,
    name,
    profile,
    read,
    require,
    run,
    update,
)

SCHEMA = {
    "apps": ("install", "remove", "aur", "packages", "ignore"),
    "webapps": ("install", "remove", "ignore"),
    "launchers": ("web", "tui"),
    "keybindings": ("add", "replace", "remove"),
    "plugins": ("install",),
    "defaults": ("browser", "terminal", "editor", "dictation", "agent"),
    "sync": ("check_interval",),
    "notifications": ("remote_changes", "uncommitted_after", "unpushed_after"),
    "setup": ("run",),
}
MARKER = "-- BEGIN dotfiles"
END = "-- END dotfiles"


def profiles():
    return [
        "shared",
        *sorted(
            p.stem for p in (CONFIG / "profiles").glob("*.toml") if p.stem not in ("shared", "local")
        ),
    ]


def seconds(s):
    if s == "off":
        return 0
    require(isinstance(s, str) and re.fullmatch(r"[1-9]\d{0,4}[mhd]", s), "Use off, 30m, 4h, or 1d.")
    return int(s[:-1]) * {"m": 60, "h": 3600, "d": 86400}[s[-1]]


def check_interval(settings):
    return settings.get("sync", {}).get("check_interval", "30m")


def binding(entry):
    require(
        isinstance(entry, dict)
        and set(entry) <= {"key", "description", "panel", "launch", "omarchy", "webapp", "command"},
        "Unknown keybinding field",
    )
    key = entry.get("key", "")
    require(isinstance(key, str) and re.fullmatch(r"[\w +.-]{1,80}", key), "Invalid shortcut")
    targets = set(entry) - {"key", "description"}
    require(
        len(targets) == 1
        and all(isinstance(v, str) and len(v) < 512 and v.isprintable() for v in entry.values()),
        "Invalid binding",
    )
    return key


def identity(section, value):
    if section == "launchers":
        return value["name"]
    if isinstance(value, dict):
        return value["key"]
    if section == "apps":
        return apps.PACKAGES.get(value, value)
    return value


def merge(layers, local_layer=None):
    cfg = {}
    for source in layers:
        seen = set()
        require(source.get("version", 1) == 1, "Unsupported configuration version")
        for section, table in source.items():
            if section == "version":
                continue
            require(section in SCHEMA and isinstance(table, dict), f"Unknown section: {section}")
            out = cfg.setdefault(section, {})
            for key, val in table.items():
                require(key in SCHEMA[section], f"Unknown setting: {section}.{key}")
                if section == "defaults":
                    out[key] = name(val)
                elif key == "remote_changes":
                    require(type(val) is bool, "remote_changes must be true or false")
                    out[key] = val
                elif section in ("sync", "notifications"):
                    delay = seconds(val)
                    if section == "sync":
                        require(not delay or delay >= 900, "Minimum interval: 15m.")
                    out[key] = val
                else:
                    require(
                        isinstance(val, list) and len(val) <= 500, f"Expected a list for {section}.{key}"
                    )
                    for v in val:
                        if section == "launchers":
                            title = launchers.validate(key, v)
                            require(title not in seen, f"Duplicate launcher: {title}")
                            seen.add(title)
                            if source is local_layer:
                                v = dict(v, _local=True)
                            ident = v
                        elif section == "keybindings" and key != "remove":
                            ident = binding(v)
                        else:
                            require(
                                isinstance(v, str) and v.isprintable() and 0 < len(v) < 250,
                                "Invalid config entry",
                            )
                            ident = v
                            if section in ("apps", "setup"):
                                name(v)
                            if section == "plugins":
                                require(
                                    re.fullmatch(r"https://github\.com/[\w.-]+/[\w.-]+(?:\.git)?", v),
                                    "Use a GitHub HTTPS plugin URL",
                                )
                        resolved = identity(section, ident)
                        for group, entries in out.items():
                            out[group] = [x for x in entries if identity(section, x) != resolved]
                        out.setdefault(key, []).append(v)
    custom = launchers.definitions(cfg)
    require(len({launchers.slug(t) for t in custom}) == len(custom), "Conflicting launcher icon names")
    return cfg


def config(which=None):
    which = which or profile()
    require(which in profiles(), f"Unknown profile: {which}")
    data = [load(SHARED)]
    if which != "shared":
        data.append(load(layer(which)))
    local_layer = {k: v for k, v in load(LOCAL).items() if k in SCHEMA}
    data.append(local_layer)
    return merge(data, local_layer)


def validate(which=None):
    for task in config(which).get("setup", {}).get("run", []):
        tasks.snapshot(task)


def remember(key, action, scope):
    require(scope in profiles() + ["local"], "Unknown scope")
    file = layer(scope)
    section = "webapps" if key.startswith("launcher:") else "apps"
    item = key[9:] if section == "webapps" else name(key)
    if section == "webapps" and item not in apps.launchers():
        if scope == "local":
            cfg = config()
        else:
            # Never promote a machine-only URL or icon when editing a shared preference.
            layers = [load(SHARED)]
            if scope != "shared":
                layers.append(load(file))
            cfg = merge(layers)
            require(
                action == "forget" or item not in launchers.definitions(load(LOCAL)),
                "Forget the local override before sharing this launcher.",
            )
        return launchers.remember(cfg, item, action, scope)
    require(action in SCHEMA[section] + ("forget",), "Unknown preference")
    old = load(file).get(section, {})
    changes = {}
    for k in SCHEMA[section]:

        def canonical(v):
            return apps.PACKAGES.get(v, v) if section == "apps" else v

        entries = [x for x in old.get(k, []) if canonical(x) != canonical(item)]
        if k == action:
            entries.append(item)
        if entries != old.get(k, []):
            changes[k] = entries
    if changes:
        backup([file])
        update(file, section, changes)
    return {"name": item, "scope": scope, "preference": action}


def normalized(key):
    parts = [s.strip().upper() for s in key.split("+")]
    return "+".join([*sorted(parts[:-1]), parts[-1]])


def bindings(cfg, old):
    if "keybindings" not in cfg and MARKER not in old:
        return old
    require(old.count(MARKER) == old.count(END) <= 1, "Review the managed block in bindings.lua.")
    block = old.partition(MARKER)[2].partition(END)[0]
    raw = re.sub(re.escape(MARKER) + r".*?" + re.escape(END) + r"\n?", "", old, flags=re.DOTALL)
    settings = cfg.get("keybindings", {})
    occupied = set()
    for line in run("omarchy", "menu", "keybindings", "--print").splitlines():
        parts = line.split("→")[0].strip().replace(" + ", " ").split()
        if parts:
            occupied.add(normalized("+".join(parts)))
    rows = []
    q = lambda s: json.dumps(s, ensure_ascii=False)
    for key in settings.get("remove", []):
        rows.append(f"hl.unbind({q(key)})")
    for k in ("add", "replace"):
        for b in settings.get(k, []):
            key = b["key"]
            if k == "add" and normalized(key) in occupied and q(key) not in block:
                raise ValueError(f"Shortcut already in use: {key}. Edit config.toml or use replace.")
            target = next(field for field in b if field not in ("key", "description"))
            cmd = q(b[target]) if target == "command" else "{ " + target + " = " + q(b[target]) + " }"
            rows.append(
                f"o.{'bind' if k == 'add' else 'rebind'}({q(key)}, {q(b.get('description', b[target]))}, {cmd})"
            )
    if not rows:
        return raw
    return raw.rstrip() + "\n\n" + MARKER + "\n" + "\n".join(rows) + "\n" + END + "\n"


def read_json(p):
    require(not p.is_symlink() and (not p.exists() or p.stat().st_size < 2_000_000), f"Review {p}")
    return json.loads(read(p, "{}"))


def apply_bindings(text):
    dest = backup([BINDINGS])
    atomic(BINDINGS, text)
    try:
        run("hyprctl", "reload")
        errors = run("hyprctl", "configerrors")
        require(not errors.strip(), errors)
    except Exception:
        old = dest / BINDINGS.relative_to(HOME)
        if old.exists():
            atomic(BINDINGS, read(old))
        else:
            BINDINGS.unlink(missing_ok=True)
        run("hyprctl", "reload", check=False)
        raise


def plan(which=None):
    cfg = config(which)
    current = read(BINDINGS)
    return operations(cfg, current, bindings(cfg, current))


def operations(cfg, current, text):
    result = []
    if text != current:
        diff = "".join(difflib.unified_diff(current.splitlines(True), text.splitlines(True), n=1))
        result.append({"kind": "file", "name": str(BINDINGS.relative_to(HOME)), "diff": diff})
    for r in apps.inventory(cfg):
        if r["desired"] and (
            (r["desired"] == "install") != r["installed"]
            or (r["desired"] == "install" and r.get("change"))
        ):
            operation = {"kind": r["desired"], "name": r["name"], "app": r}
            if r.get("custom"):
                operation["value"] = " · ".join(filter(None, [r["description"], r["change"]]))
            result.append(operation)
    installing = {item["name"] for item in result if item["kind"] == "install"}
    result.extend(tasks.plan(cfg.get("setup", {}).get("run", []), installing))
    for k, v in cfg.get("defaults", {}).items():
        current = run("omarchy", "default", k, check=False)
        resets = any(item["kind"] == "install" and item["app"]["category"] == k for item in result)
        if current != v or resets:
            result.append({"kind": "default", "name": k, "value": v, "current": current})
    for url in cfg.get("plugins", {}).get("install", []):
        if not any(
            url.removesuffix(".git") in read(f)
            for f in (HOME / ".config/omarchy/plugins").glob("*/.git/config")
        ):
            result.append({"kind": "plugin", "name": url})
    return sorted(result, key=lambda r: r["kind"] == "remove")


def apply(which, confirm, choose, recover=None):
    cfg = config(which)
    current = read(BINDINGS)
    text = bindings(cfg, current)
    selected = choose(operations(cfg, current, text))
    for item in selected:
        if item.get("kind") == "setup":
            tasks.verify(item)
    # Package installs run first, then setup tasks, then removals.
    ordered = sorted(
        selected, key=lambda item: {"install": 0, "setup": 1, "remove": 3}.get(item["kind"], 2)
    )
    write_bindings = False
    skipped = []
    for item in ordered:
        key = item["name"]
        if item["kind"] == "file":
            write_bindings = True
        elif item["kind"] == "setup":
            tasks.execute(item, confirm)
        elif item["kind"] == "default":
            if apps.PACKAGES.get(item["value"], item["value"]) in skipped:
                # Setting a default can silently retry its installer.
                skipped.append(f"default {key}")
                continue
            confirm(f"Set {key} to {item['value']}")
            run("omarchy", "default", key, item["value"], interactive=True)
        elif item["kind"] == "plugin":
            confirm(f"Install plugin {key}? Plugins run unsandboxed.")
            run("omarchy", "plugin", "add", key, "--enable", interactive=True)
        else:
            while True:
                try:
                    apps.apply(item["app"], item["kind"], confirm)
                    break
                except apps.InstallError as e:
                    if not recover:
                        raise
                    action = recover(key, str(e))
                    if action == "retry":
                        continue
                    if action == "ignore":
                        remember(key, "ignore", "local")
                    elif action != "skip":
                        raise
                    skipped.append(key)
                    break
    if write_bindings:
        # An installer can edit the live keybindings itself.
        confirm(f"Write {BINDINGS}")
        require(
            read(BINDINGS) == current and bindings(cfg, current) == text,
            "Keybindings changed while applying apps. Review the updated plan.",
        )
        apply_bindings(text)
    if which and which != profile():
        update(LOCAL, "machine", {"profile": which})
    result = {"profile": profile(), "applied": len(selected) - len(skipped)}
    if skipped:
        result["skipped"] = skipped
    return result


def baseline():
    return {
        "version": run("omarchy", "version"),
        "packages": sorted(apps.defaults()),
        "launchers": sorted(apps.launchers()),
        "catalog": sorted(apps.catalog()),
        "shell": read_json(OM / "config/omarchy/shell.json"),
        "bindings": {p.name: read(p) for p in (OM / "default/hypr/bindings").glob("*.lua")},
    }


def audit(save=False):
    path = CONFIG / "omarchy-baseline.json"
    now = baseline()
    old = read_json(path) or now
    report = {"previous": old["version"], "version": now["version"], "baseline": path.exists()}
    for k in ("packages", "launchers", "catalog"):
        report[k] = {
            "added": sorted(set(now[k]) - set(old[k])),
            "removed": sorted(set(old[k]) - set(now[k])),
        }
    report["defaults_changed"] = [k for k in ("bindings", "shell") if old[k] != now[k]]
    if save:
        dump(path, now)
    return report

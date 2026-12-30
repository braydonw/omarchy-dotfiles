"""Resolve TOML preferences, preview changes, and apply selected operations."""

import errno
import os
import re
import shutil
import stat

import app_catalog
import apps
import launchers
import tasks
from common import (
    CONFIG,
    HOME,
    LOCAL,
    OM,
    SHARED,
    backup,
    dump,
    layer,
    load,
    name,
    non_cancellable,
    open_dir_chain,
    profile,
    read_json_under,
    read_text_under,
    require,
    run,
    update,
)

SCHEMA = {
    "apps": ("install", "remove", "aur", "packages", "ignore"),
    "webapps": ("install", "remove", "ignore"),
    "launchers": ("web", "tui"),
    "plugins": ("install",),
    "defaults": ("browser", "terminal", "editor", "dictation", "agent"),
    "sync": ("check_interval",),
    "notifications": ("remote_changes", "uncommitted_after", "unpushed_after"),
    "setup": ("run",),
}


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


def identity(section, value, group=None, *, pinned=frozenset()):
    if section == "launchers":
        return value["name"]
    if section == "apps":
        return apps.canonical_key(value, literal=(group in ("aur", "packages")), pinned=pinned)
    return value


def merge(layers, local_layer=None):
    cfg = {}
    pinned = set()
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
                        resolved = identity(section, ident, key, pinned=pinned)
                        for group, entries in out.items():
                            out[group] = [
                                x
                                for x in entries
                                if identity(section, x, group, pinned=pinned) != resolved
                            ]
                        if section == "apps" and key in ("aur", "packages"):
                            pinned.add(v)
                        out.setdefault(key, []).append(v)
    web_names = {
        v
        for source in layers
        for entries in source.get("webapps", {}).values()
        if isinstance(entries, list)
        for v in entries
        if isinstance(v, str)
    }
    launcher_names = {
        v["name"]
        for source in layers
        for entries in source.get("launchers", {}).values()
        if isinstance(entries, list)
        for v in entries
        if isinstance(v, dict) and isinstance(v.get("name"), str)
    }
    overlap = sorted(web_names & launcher_names)
    require(
        not overlap,
        "Use webapps only for stock launchers and launchers for custom launchers: " + ", ".join(overlap),
    )
    custom = launchers.definitions(cfg)
    require(len({launchers.slug(t) for t in custom}) == len(custom), "Conflicting launcher icon names")
    return cfg


def _layers(which=None):
    which = which or profile()
    require(which in profiles(), f"Unknown profile: {which}")
    data = [("shared", load(SHARED))]
    if which != "shared":
        data.append((which, load(layer(which))))
    local_layer = {k: v for k, v in load(LOCAL).items() if k in SCHEMA or k == "version"}
    data.append(("local", local_layer))
    return data, local_layer


def config(which=None):
    data, local_layer = _layers(which)
    return merge([source for _, source in data], local_layer)


def config_with_provenance(which=None):
    data, local_layer = _layers(which)
    cfg = merge([source for _, source in data], local_layer)
    history = {}
    pinned = set()
    for scope_name, source in data:
        apps_table = source.get("apps", {})
        for group, entries in apps_table.items():
            if group in ("install", "remove", "aur", "packages"):
                action = "remove" if group == "remove" else "install"
                for v in entries:
                    k = identity("apps", v, group, pinned=pinned)
                    if group in ("aur", "packages"):
                        pinned.add(v)
                    history.setdefault(k, []).append((scope_name, action))
            elif group == "ignore":
                for v in entries:
                    k = identity("apps", v, group, pinned=pinned)
                    history.setdefault(k, []).append((scope_name, "ignore"))
        web_table = source.get("webapps", {})
        for group, entries in web_table.items():
            if group in ("install", "remove"):
                for v in entries:
                    history.setdefault("launcher:" + v, []).append((scope_name, group))
            elif group == "ignore":
                for v in entries:
                    history.setdefault("launcher:" + v, []).append((scope_name, "ignore"))
        launchers_table = source.get("launchers", {})
        for kind in ("web", "tui"):
            for v in launchers_table.get(kind, []):
                history.setdefault("launcher:" + v["name"], []).append(
                    (scope_name, v.get("state", "install"))
                )
    prov = {}
    for k, events in history.items():
        scopes = []
        for scope_name, action in events:
            if action != "ignore" and scope_name not in scopes:
                scopes.append(scope_name)
        if not scopes:
            continue
        last_scope, last_action = events[-1]
        is_literal = k in pinned
        if last_action == "ignore":
            entry = {
                "scope": "",
                "scopes": scopes,
                "inherited_scope": "",
                "inherited_action": "",
            }
        else:
            remaining = [(s, a) for s, a in events if s != last_scope]
            if remaining:
                inh_scope, inh_action = remaining[-1]
            else:
                inh_scope, inh_action = "", ""
            entry = {
                "scope": last_scope,
                "scopes": scopes,
                "inherited_scope": inh_scope,
                "inherited_action": inh_action,
            }
        if is_literal:
            entry["literal"] = True
        prov[k] = entry
    return cfg, prov


def validate(which=None):
    for task in config(which).get("setup", {}).get("run", []):
        tasks.snapshot(task)


def remember(key, action, scope):
    require(scope in profiles() + ["local"], "Unknown scope")
    file = layer(scope)
    section = "webapps" if key.startswith("launcher:") else "apps"
    item = key[9:] if section == "webapps" else name(key)
    existing_web = section == "webapps" and (
        any(item in load(file).get("webapps", {}).get(k, []) for k in SCHEMA["webapps"])
        or (apps.OM / "applications" / (item + ".desktop")).is_file()
    )
    if section == "webapps" and item not in apps.launchers() and not existing_web:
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
    prior_pinned = set()
    if section == "apps":
        check_layers = [load(SHARED)]
        if scope != "shared":
            if scope == "local" and profile() != "shared":
                check_layers.append(load(layer(profile())))
            check_layers.append(load(file))
        for src in check_layers:
            tbl = src.get("apps", {})
            prior_pinned |= set(tbl.get("aur", [])) | set(tbl.get("packages", []))
    old_pinned = (
        set(old.get("aur", [])) | set(old.get("packages", [])) if section == "apps" else frozenset()
    )
    target = identity(section, item, action, pinned=prior_pinned) if section == "apps" else item
    write_group = action
    if section == "apps" and action == "install":
        if target in old.get("packages", []):
            write_group = "packages"
        elif target in old.get("aur", []):
            write_group = "aur"
    if (
        section == "apps"
        and action in ("remove", "ignore")
        and (item not in prior_pinned or item in old_pinned)
    ):
        aliased = apps.PACKAGE_ALIASES.get(item, item)
        require(
            aliased == item,
            f"{item} aliases {aliased} in apps.{action}; use {aliased} for the Omarchy package or manage {item} directly.",
        )
    if section == "apps" and write_group == "install" and target not in prior_pinned:
        entry = app_catalog.menu_entries(apps.OM).get(target)
        if entry and entry.get("installer_kind") == "manual":
            if target == "ollama":
                raise ValueError(
                    "Choose an explicit Ollama package variant (ollama, ollama-cuda, ollama-rocm, or ollama-vulkan) under apps.install or apps.packages."
                )
            raise ValueError(f"Install {target} manually or pin a concrete package under apps.packages.")
    changes = {}
    for k in SCHEMA[section]:
        entries = [
            x
            for x in old.get(k, [])
            if (identity(section, x, k, pinned=prior_pinned) if section == "apps" else x) != target
        ]
        if k == write_group:
            entries.append(item)
        entries.sort(key=lambda s: (s.lower(), s))
        if entries != old.get(k, []):
            changes[k] = entries
    if changes:
        backup([file])
        update(file, section, changes)
    return {"name": item, "scope": scope, "preference": action}


def read_json(p):
    root = OM if p.is_relative_to(OM) else HOME if p.is_relative_to(HOME) else p.parent
    try:
        return read_json_under(root, p, max_bytes=1_999_999, default={})
    except (OSError, ValueError):
        raise ValueError(f"Review {p}") from None


def plan(which=None):
    cfg, prov = config_with_provenance(which)
    return operations(cfg, provenance=prov)


def _installed_plugin_configs():
    plugins_dir = HOME / ".config/omarchy/plugins"
    configs = []
    if not plugins_dir.is_dir():
        return configs
    for entry in sorted(plugins_dir.iterdir()):
        try:
            # Linked development checkouts may be symlinks at the plugin folder level.
            root = entry.resolve(strict=True) if entry.is_symlink() else entry
            if not root.is_dir():
                continue
            cfg_text = read_text_under(
                root, root / ".git/config", max_bytes=262_144, default="", errors="replace"
            )
            if cfg_text:
                configs.append(cfg_text)
        except (OSError, ValueError):
            continue
    return configs


def operations(cfg, provenance=None):
    result = []
    rows = (
        apps.inventory(cfg, provenance=provenance)
        if provenance is not None and getattr(apps.inventory, "_accepts_provenance", False)
        else apps.inventory(cfg)
    )
    for r in rows:
        if r["desired"] and (
            (r["desired"] == "install") != r["installed"]
            or (r["desired"] == "install" and r.get("change"))
        ):
            if r["desired"] == "remove" and not apps.can_remove(r):
                continue
            if r["desired"] == "install" and not apps.can_install(r):
                continue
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
    plugin_configs = _installed_plugin_configs()
    for url in cfg.get("plugins", {}).get("install", []):
        if not any(url.removesuffix(".git") in text for text in plugin_configs):
            result.append({"kind": "plugin", "name": url})
    return sorted(result, key=lambda r: r["kind"] == "remove")


def _has_custom_icon_files(dir_fd, depth=0):
    if depth > 8:
        return False
    for entry_name in os.listdir(dir_fd):
        try:
            st = os.lstat(entry_name, dir_fd=dir_fd)
        except OSError:
            continue
        if stat.S_ISLNK(st.st_mode):
            continue
        if stat.S_ISDIR(st.st_mode):
            try:
                child_fd = os.open(
                    entry_name,
                    os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                    dir_fd=dir_fd,
                )
            except OSError as exc:
                if exc.errno in (errno.ELOOP, errno.ENOTDIR, errno.EACCES):
                    continue
                raise
            try:
                if _has_custom_icon_files(child_fd, depth + 1):
                    return True
            finally:
                os.close(child_fd)
        elif stat.S_ISREG(st.st_mode) and entry_name.endswith((".svg", ".svg.tpl")):
            return True
    return False


def refresh_custom_icons():
    if not shutil.which("omarchy-theme-set-icons"):
        return
    try:
        icons_fd = open_dir_chain(HOME, (".config", "omarchy", "icons"), create=False)
    except (FileNotFoundError, ValueError, OSError):
        return
    try:
        found = _has_custom_icon_files(icons_fd)
    finally:
        os.close(icons_fd)
    if found:
        run("omarchy-theme-set-icons", check=False)


def apply(which, confirm, choose, recover=None):
    cfg, prov = config_with_provenance(which)
    selected = choose(operations(cfg, provenance=prov))
    for item in selected:
        if item.get("kind") == "setup":
            tasks.verify(item)
    # Package installs run first, then setup tasks, then removals.
    ordered = sorted(
        selected, key=lambda item: {"install": 0, "setup": 1, "remove": 3}.get(item["kind"], 2)
    )
    skipped = []
    for item in ordered:
        key = item["name"]
        if item["kind"] == "setup":
            tasks.execute(item, confirm)
        elif item["kind"] == "default":
            if apps.canonical_key(item["value"]) in skipped:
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
    if which and which != profile():
        update(LOCAL, "machine", {"profile": which})
    refresh_custom_icons()
    result = {"profile": profile(), "applied": len(selected) - len(skipped)}
    if skipped:
        result["skipped"] = skipped
    return result


def baseline():
    bindings = {}
    try:
        b_fd = open_dir_chain(OM, ("default", "hypr", "bindings"), create=False)
    except (FileNotFoundError, ValueError, OSError):
        b_fd = None
    if b_fd is not None:
        try:
            for entry_name in sorted(os.listdir(b_fd)):
                if not entry_name.endswith(".lua"):
                    continue
                bindings[entry_name] = read_text_under(
                    OM, OM / "default/hypr/bindings" / entry_name, max_bytes=2_000_000, default=""
                )
        finally:
            os.close(b_fd)
    return {
        "version": run("omarchy", "version"),
        "packages": sorted(apps.defaults()),
        "launchers": sorted(apps.launchers()),
        "catalog": sorted(apps.catalog()),
        "shell": read_json(OM / "config/omarchy/shell.json"),
        "bindings": bindings,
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
        with non_cancellable("audit"):
            dump(path, now)
    return report

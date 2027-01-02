"""Resolve TOML preferences, preview changes, and apply selected operations."""

import errno
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import tomllib

import app_catalog
import apps
import extras
import launchers
import tasks
from common import (
    CONFIG,
    HOME,
    LOCAL,
    NAME,
    OM,
    SHARED,
    atomic,
    backup,
    clean,
    dump,
    layer,
    load,
    name,
    non_cancellable,
    open_dir_chain,
    profile,
    read_bytes_under,
    read_json_under,
    read_text_under,
    render_update,
    require,
    run,
    unlink_under,
    update,
)

ctypes = extras.ctypes
secret_scan = extras.secret_scan
scrubbed_git_env = extras.scrubbed_git_env


parse_plugin_spec = extras.parse_plugin_spec
parse_theme_spec = extras.parse_theme_spec
normalize_github_origin = extras.normalize_github_origin
installed_themes = extras.installed_themes
current_theme_slug = extras.current_theme_slug
is_bundled_theme = extras.is_bundled_theme
snapshot = extras.snapshot
plugin_drift = extras.plugin_drift
theme_drift = extras.theme_drift
unmanaged_plugins = extras.unmanaged_plugins
unmanaged_themes = extras.unmanaged_themes
plan_items = extras.plan_items
inventory_rows = extras.inventory_rows
install_plugin = extras.install_plugin
install_theme = extras.install_theme
remove_plugin = extras.remove_plugin
remove_theme = extras.remove_theme
check_removable = extras.check_removable
preview_remove = extras.preview_remove

_plugin_git = extras._plugin_git
_plugin_pin_drift = extras._plugin_pin_drift
_checkout_plugin = extras._checkout_plugin
_validate_plugin_manifest = extras._validate_plugin_manifest
_verify_staged_clean = extras._verify_staged_clean
_rename_noreplace = extras._rename_noreplace
_path_exists = extras._path_exists

STOCK_GROUPS = ("install", "remove", "ignore")
SCHEMA = {
    "apps": ("install", "remove", "aur", "packages", "ignore"),
    "launchers": ("omarchy", "web", "tui"),
    "plugins": ("install", "skip"),
    "themes": ("install", "skip"),
    "defaults": ("agent", "browser", "dictation", "editor", "terminal"),
    "sync": ("check_interval",),
    "notifications": ("remote_changes", "default_changes", "uncommitted_after", "unpushed_after"),
    "setup": ("run", "remove_preinstalls"),
}
LOCAL_ONLY = ("machine", "repository", "checkpoints")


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
    if section == "plugins":
        return parse_plugin_spec(value)["canonical"]
    if section == "themes":
        return parse_theme_spec(value)["canonical"]
    return value


def _merge_stock_groups(out, table):
    for key, val in table.items():
        require(key in STOCK_GROUPS, f"Unknown setting: launchers.omarchy.{key}")
        require(
            isinstance(val, list) and len(val) <= 500, f"Expected a list for launchers.omarchy.{key}"
        )
        for v in val:
            launchers.stock_name(v)
            for group in STOCK_GROUPS:
                if group in out:
                    out[group] = [x for x in out[group] if x != v]
            out.setdefault(key, []).append(v)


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
            if section == "launchers":
                out = cfg.setdefault("launchers", {})
                for key, val in table.items():
                    require(key in SCHEMA["launchers"], f"Unknown setting: launchers.{key}")
                    if key == "omarchy":
                        require(isinstance(val, dict), "Expected a [launchers.omarchy] table")
                        stock = out.setdefault("omarchy", {})
                        _merge_stock_groups(stock, val)
                        continue
                    require(
                        isinstance(val, list) and len(val) <= 500,
                        f"Expected a list for launchers.{key}",
                    )
                    for v in val:
                        title = launchers.validate(key, v)
                        require(title not in seen, f"Duplicate launcher: {title}")
                        seen.add(title)
                        if source is local_layer:
                            v = dict(v, _local=True)
                        resolved = identity(section, v, key, pinned=pinned)
                        for group in ("web", "tui"):
                            entries = out.get(group, [])
                            out[group] = [
                                x
                                for x in entries
                                if identity(section, x, group, pinned=pinned) != resolved
                            ]
                        out.setdefault(key, []).append(v)
                continue
            out = cfg.setdefault(section, {})
            if section == "apps":
                # A pin makes the name literal in the whole file, whatever the order of its lists.
                for group in ("aur", "packages"):
                    entries = table.get(group)
                    pinned |= (
                        {v for v in entries if isinstance(v, str)} if type(entries) is list else set()
                    )
            for key, val in table.items():
                require(key in SCHEMA[section], f"Unknown setting: {section}.{key}")
                if section == "defaults":
                    out[key] = name(val)
                elif key in ("remote_changes", "default_changes", "remove_preinstalls"):
                    require(type(val) is bool, f"{key} must be true or false")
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
                        if section == "plugins":
                            parse_plugin_spec(v)
                            ident = v
                        elif section == "themes":
                            parse_theme_spec(v)
                            ident = v
                        else:
                            require(
                                isinstance(v, str) and v.isprintable() and 0 < len(v) < 250,
                                "Invalid config entry",
                            )
                            ident = v
                            if section in ("apps", "setup"):
                                name(v)
                        resolved = identity(section, ident, key, pinned=pinned)
                        for group, entries in out.items():
                            if section == "setup" and group != "run":
                                continue
                            out[group] = [
                                x
                                for x in entries
                                if identity(section, x, group, pinned=pinned) != resolved
                            ]
                        out.setdefault(key, []).append(v)
    stock_names = {title for titles in launchers.stock_preferences(cfg).values() for title in titles}
    launcher_names = set(launchers.definitions(cfg))
    overlap = sorted(stock_names & launcher_names)
    require(
        not overlap,
        "Use launchers.omarchy only for stock launchers and launchers.web or launchers.tui for custom ones: "
        + ", ".join(overlap),
    )
    custom = launchers.definitions(cfg)
    require(len({launchers.slug(t) for t in custom}) == len(custom), "Conflicting launcher icon names")
    theme_slugs = {}
    for raw in cfg.get("themes", {}).get("install", []):
        spec = parse_theme_spec(raw)
        slug = spec["slug"]
        previous = theme_slugs.get(slug)
        if previous is not None and previous != spec["canonical"]:
            raise ValueError(f"Conflicting theme folder name: {slug}")
        theme_slugs[slug] = spec["canonical"]
    return cfg


def _layers(which=None):
    which = which or profile()
    require(which in profiles(), f"Unknown profile: {which}")
    data = [("shared", load(SHARED))]
    if which != "shared":
        data.append((which, load(layer(which))))
    local_layer = {k: v for k, v in load(LOCAL).items() if k not in LOCAL_ONLY}
    data.append(("local", local_layer))
    return data, local_layer


def config(which=None):
    data, local_layer = _layers(which)
    return merge([source for _, source in data], local_layer)


def _stock_history(history, scope_name, table):
    if not isinstance(table, dict):
        return
    for group, entries in table.items():
        if group == "ignore":
            action = "ignore"
        elif group in ("install", "remove"):
            action = group
        else:
            continue
        for v in entries:
            history.setdefault("launcher:" + v, []).append((scope_name, action))


class Provenance(dict):
    """Where each saved preference comes from, and the last layer that mentions each name."""

    def __init__(self):
        super().__init__()
        self.ranks = {}
        self.events = {}

    def inherited(self, names):
        """Return the choice that clearing the latest one reveals when these names mean one package."""
        events = [(rank, scope, action) for k in names for rank, scope, action in self.events.get(k, [])]
        latest = max((rank for rank, _, _ in events), default=0)
        below = [event for event in events if event[0] < latest]
        _, scope, action = max(below, key=lambda event: event[0], default=(0, "", ""))
        return scope, action


def config_with_provenance(which=None):
    data, local_layer = _layers(which)
    cfg = merge([source for _, source in data], local_layer)
    history = {}
    extra_history = {}
    pinned = set()
    for scope_name, source in data:
        apps_table = source.get("apps", {})
        # A pin makes the name literal in the whole file, whatever the order of its lists.
        pinned |= {v for group in ("aur", "packages") for v in apps_table.get(group, [])}
        for group, entries in apps_table.items():
            if group in ("install", "remove", "aur", "packages"):
                action = "remove" if group == "remove" else "install"
                for v in entries:
                    k = identity("apps", v, group, pinned=pinned)
                    history.setdefault(k, []).append((scope_name, action))
            elif group == "ignore":
                for v in entries:
                    k = identity("apps", v, group, pinned=pinned)
                    history.setdefault(k, []).append((scope_name, "ignore"))
        launchers_table = source.get("launchers", {})
        if not isinstance(launchers_table, dict):
            launchers_table = {}
        _stock_history(history, scope_name, launchers_table.get("omarchy"))
        for kind in ("web", "tui"):
            for v in launchers_table.get(kind, []):
                history.setdefault("launcher:" + v["name"], []).append(
                    (scope_name, v.get("state", "install"))
                )
        for section, parser, prefix in (
            ("plugins", parse_plugin_spec, "plugin:"),
            ("themes", parse_theme_spec, "theme:"),
        ):
            table = source.get(section, {})
            if not isinstance(table, dict):
                continue
            for group in ("install", "skip"):
                for raw in table.get(group, []):
                    spec = parser(raw)
                    key = prefix + spec["canonical"]
                    extra_history.setdefault(key, []).append((scope_name, group, raw, spec["pin"]))
    prov = Provenance()
    order = [scope_name for scope_name, _ in data]
    prov.ranks = {k: order.index(events[-1][0]) for k, events in history.items()}
    prov.events = {k: [(order.index(s), s, a) for s, a in events] for k, events in history.items()}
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
        entry["actions_by_scope"] = dict(events)
        if is_literal:
            entry["literal"] = True
        prov[k] = entry
    for k, events in extra_history.items():
        scopes = []
        for scope_name, _action, _raw, _pin in events:
            if scope_name not in scopes:
                scopes.append(scope_name)
        last_scope, last_action, last_raw, last_pin = events[-1]
        remaining = [event for event in events if event[0] != last_scope]
        if remaining:
            inh_scope, inh_action, _inh_raw, inh_pin = remaining[-1]
        else:
            inh_scope, inh_action, inh_pin = "", "", ""
        spec_by_scope = {}
        raw_by_scope = {}
        pin_by_scope = {}
        for scope_name, action, raw, pin in events:
            spec_by_scope[scope_name] = {"raw": raw, "pin": pin, "action": action}
            raw_by_scope[scope_name] = raw
            pin_by_scope[scope_name] = pin
        prov[k] = {
            "scope": last_scope,
            "scopes": scopes,
            "inherited_scope": inh_scope,
            "inherited_action": inh_action,
            "action": last_action,
            "raw": last_raw,
            "pin": last_pin,
            "inherited_pin": inh_pin,
            "spec_by_scope": spec_by_scope,
            "raw_by_scope": raw_by_scope,
            "pin_by_scope": pin_by_scope,
        }
    return cfg, prov


def validate(which=None):
    for task in config(which).get("setup", {}).get("run", []):
        tasks.snapshot(task)


def _normalize_extra_section(section):
    normalized = {"plugin": "plugins", "theme": "themes"}.get(section, section)
    require(normalized in ("plugins", "themes"), f"Unknown extras section: {section}")
    return normalized


def _extra_parser(section):
    return parse_plugin_spec if section == "plugins" else parse_theme_spec


def _strip_extra_key(section, key_or_url):
    require(
        isinstance(key_or_url, str) and key_or_url.isprintable() and bool(key_or_url.strip()),
        "Invalid preference target.",
    )
    value = key_or_url.strip()
    prefix = "plugin:" if section == "plugins" else "theme:"
    other = "theme:" if section == "plugins" else "plugin:"
    if value.startswith(other):
        raise ValueError(f"Expected a {section[:-1]} entry.")
    return value.removeprefix(prefix)


def _raw_canonical(raw, parser):
    if not isinstance(raw, str):
        return None
    try:
        return parser(raw)["canonical"]
    except (ValueError, TypeError):
        return None


def _edit_extra_layer(layer_data, section, key_or_url, action):
    require(action in ("install", "skip", "forget"), "Unknown preference")
    parser = _extra_parser(section)
    spec = parser(_strip_extra_key(section, key_or_url))
    canonical = spec["canonical"]
    old_section = layer_data.get(section, {})
    if not isinstance(old_section, dict):
        old_section = {}
    groups = {
        "install": list(old_section.get("install", [])),
        "skip": list(old_section.get("skip", [])),
    }
    existing = None
    for grp, entries in old_section.items():
        if grp not in SCHEMA[section] or not isinstance(entries, list):
            continue
        for raw in entries:
            if _raw_canonical(raw, parser) == canonical:
                existing = (grp, raw, parser(raw))
    if action in ("install", "skip"):
        entry = spec["raw"]
        if not spec["pin"]:
            # Preserve the effective same-layer pin (last match in merge order);
            # otherwise keep URL casing.
            if existing and existing[2]["pin"]:
                entry = existing[1]
            else:
                entry = spec["https_url"]
        for group in ("install", "skip"):
            groups[group] = [raw for raw in groups[group] if _raw_canonical(raw, parser) != canonical]
        groups[action].append(entry)
        groups[action] = [
            value
            for _, value in sorted(
                enumerate(groups[action]),
                key=lambda pair: (_raw_canonical(pair[1], parser) or pair[1].lower(), pair[0]),
            )
        ]
    else:
        for group in ("install", "skip"):
            groups[group] = [raw for raw in groups[group] if _raw_canonical(raw, parser) != canonical]
    new_section = dict(old_section)
    for group in ("install", "skip"):
        new_section[group] = groups[group]
    new_layer = dict(layer_data)
    new_layer[section] = new_section
    return new_layer, canonical


def _merge_with_simulated(which, simulated_layers):
    data, local_layer = _layers(which)
    sources = [simulated_layers.get(scope_name, source) for scope_name, source in data]
    if "local" in simulated_layers:
        local_layer = simulated_layers["local"]
    return merge(sources, local_layer)


def _plan_extra_edits(section, assignments):
    section = _normalize_extra_section(section)
    assignments = list(assignments)
    states = {}
    order = []
    results = []
    for assignment in assignments:
        require(len(assignment) == 3, "Expected (target, action, scope) assignments.")
        key_or_url, action, scope = assignment
        require(scope in profiles() + ["local"], "Unknown scope")
        if scope not in states:
            path = layer(scope)
            data = load(path)
            states[scope] = {"file": path, "original": data, "current": data}
            order.append(scope)
        state = states[scope]
        new_layer, canonical = _edit_extra_layer(state["current"], section, key_or_url, action)
        state["current"] = new_layer
        results.append({"name": canonical, "scope": scope, "preference": action})
    modified = []
    for scope in order:
        state = states[scope]
        original_section = state["original"].get(section, {})
        if not isinstance(original_section, dict):
            original_section = {}
        current_section = state["current"].get(section, {})
        if not isinstance(current_section, dict):
            current_section = {}
        changes = {}
        for group in SCHEMA[section]:
            old_list = original_section.get(group, [])
            new_list = current_section.get(group, [])
            if old_list != new_list:
                changes[group] = new_list
        if not changes:
            continue
        if scope == "local":
            simulated = {
                key: value
                for key, value in state["current"].items()
                if key in SCHEMA or key == "version"
            }
        else:
            simulated = state["current"]
        modified.append(
            {
                "scope": scope,
                "file": state["file"],
                "changes": changes,
                "simulated": simulated,
            }
        )
    if modified:
        simulated_layers = {item["scope"]: item["simulated"] for item in modified}
        affected = set()
        for item in modified:
            scope = item["scope"]
            if scope in ("shared", "local"):
                affected.update(profiles())
            else:
                affected.add(scope)
        for which in sorted(affected):
            if which not in profiles():
                continue
            _merge_with_simulated(which, simulated_layers)
    return modified, results


def _commit_extra_edits(section, modified):
    if not modified:
        return
    rendered = []
    for item in modified:
        text = render_update(item["file"], section, item["changes"])
        if text is not None:
            rendered.append((item["file"], text))
    _write_rendered(rendered)


def _write_rendered(rendered):
    """Back up and write every rendered file, or restore them all when one fails."""
    if not rendered:
        return
    originals = {}
    for path, _text in rendered:
        try:
            originals[path] = read_bytes_under(HOME, path, max_bytes=8_000_000, default=None)
        except (OSError, ValueError) as exc:
            raise ValueError(f"Unable to read configuration before writing {path}: {exc}") from None
    backup([path for path, _text in rendered])
    written = []
    attempted = []
    for path, text in rendered:
        attempted.append(path)
        try:
            atomic(path, text)
        except Exception as exc:
            failed_rollbacks = []
            for done_path in attempted:
                original = originals[done_path]
                try:
                    if original is None:
                        unlink_under(HOME, done_path, missing_ok=True)
                    else:
                        atomic(done_path, original)
                except (OSError, ValueError):
                    failed_rollbacks.append(str(done_path))
            if failed_rollbacks:
                raise ValueError(
                    clean(
                        f"Failed to write {path}: {exc}. Rollback incomplete; review these files "
                        f"manually: {', '.join(failed_rollbacks)}."
                    )
                ) from None
            try:
                current = read_bytes_under(HOME, path, max_bytes=8_000_000, default=None)
            except (OSError, ValueError):
                failed_changed = True
            else:
                failed_changed = current != originals[path]
            rolled_back = len(written) + (1 if failed_changed else 0)
            if rolled_back:
                raise ValueError(
                    clean(
                        f"Failed to write {path}: {exc}. Rolled back changes to {rolled_back} "
                        "configuration file(s)."
                    )
                ) from None
            raise
        written.append((path, text))


def remember_extra(section, key_or_url, action, scope):
    section = _normalize_extra_section(section)
    modified, results = _plan_extra_edits(section, [(key_or_url, action, scope)])
    _commit_extra_edits(section, modified)
    return results[0]


def apply_bulk_extras(section, assignments):
    section = _normalize_extra_section(section)
    modified, results = _plan_extra_edits(section, assignments)
    _commit_extra_edits(section, modified)
    return results


def _stock_preference_names(file):
    paths = {SHARED, LOCAL, file}
    paths.update(layer(p) for p in profiles() if p not in ("shared", "local"))
    names = set()
    for path in sorted(paths):
        table = launchers.stock_preferences(load(path))
        for group in STOCK_GROUPS:
            entries = table.get(group, [])
            if isinstance(entries, list):
                names.update(x for x in entries if isinstance(x, str))
    return names


NOT_REVIEWED = "A review applies only to a custom launcher. Review this change again."


def check_launcher_edit(scope, text):
    """Refuse launcher text that would stop any profile from loading."""
    data = tomllib.loads(text)
    if scope == "local":
        data = {key: value for key, value in data.items() if key not in LOCAL_ONLY}
    for which in profiles() if scope in ("shared", "local") else [scope]:
        try:
            _merge_with_simulated(which, {scope: data})
        except ValueError as exc:
            raise ValueError(f"Saving this would break the {which} configuration: {exc}") from None


def _remember_launcher(
    title, action, scope, *, apply_icon, icon_mode, icon_name, dry_run, expect_review
):
    file = layer(scope)
    cfg, shown, in_effect = {}, None, False
    # Clearing needs no merged configuration, so it can also repair one that no longer loads.
    if action != "forget":
        here = config()
        cfg, shown = here, launchers.definitions(here).get(title)
        if scope != "local":
            # Never promote a machine-only URL or icon when editing a shared preference.
            require(
                title not in launchers.definitions(load(LOCAL)),
                "Forget the local override before sharing this launcher.",
            )
            cfg = merge([load(SHARED)] + ([load(file)] if scope != "shared" else []))
        # Update the installed shortcut only when this scope decides it on this machine.
        order = list(dict.fromkeys(["shared", profile(), "local"]))
        above = order[order.index(scope) + 1 :] if scope in order else None
        decides = above is not None and not any(
            title in launchers.definitions(load(layer(other))) for other in above
        )
        in_effect = apply_icon and decides and bool(icon_mode or icon_name or not shown)
    result = launchers.remember(
        cfg,
        title,
        action,
        scope,
        icon_mode=icon_mode,
        icon_name=icon_name,
        shown=shown,
        check=lambda text: check_launcher_edit(scope, text),
        in_effect=in_effect,
        dry_run=dry_run,
        expect_review=expect_review,
    )
    if dry_run:
        kind, entry = result.pop("definition")
        target = entry[launchers.FIELDS[kind]]
        result["app_type"] = kind
        result["launch_target"] = (
            apps._display_url(target) if kind == "web" else apps._program_target(target)[0]
        )
        result["icon"] = entry.get("icon") or launchers.expected_icon(kind, entry)
    return result


def lasting_pins(scope):
    """Return the exact package names that a choice saved in this scope can always rely on.

    The active profile's pins do not count, because a local choice outlives a profile switch.
    """
    tables = [load(file).get("apps", {}) for file in {SHARED, layer(scope)}]
    return {item for table in tables for group in ("aur", "packages") for item in table.get(group, [])}


def remember(
    key,
    action,
    scope,
    *,
    icon_mode=None,
    icon_name=None,
    apply_icon=False,
    dry_run=False,
    expect_review=None,
):
    require(scope in profiles() + ["local"], "Unknown scope")
    if icon_mode is not None or icon_name is not None:
        require(
            isinstance(key, str) and key.startswith("launcher:"),
            "Icon options apply only to custom launchers.",
        )
    if isinstance(key, str) and key.startswith(("plugin:", "theme:")):
        require(icon_mode is None and icon_name is None, "Icon options apply only to custom launchers.")
        section_name = "plugins" if key.startswith("plugin:") else "themes"
        return remember_extra(section_name, key, action, scope)
    file = layer(scope)
    is_launcher = key.startswith("launcher:")
    item = key[9:] if is_launcher else name(key)
    if is_launcher:
        launchers.stock_name(item)
        stock_like = (
            item in _stock_preference_names(file)
            or item in apps.launchers()
            or (apps.OM / "applications" / (item + ".desktop")).is_file()
        )
        # Omarchy can later ship a launcher with this name. Clearing must still reach the saved entry.
        saved = action == "forget" and item in launchers.definitions(load(file))
        if saved or not stock_like:
            return _remember_launcher(
                item,
                action,
                scope,
                apply_icon=apply_icon,
                icon_mode=icon_mode,
                icon_name=icon_name,
                dry_run=dry_run,
                expect_review=expect_review,
            )
        require(icon_mode is None and icon_name is None, "Icon options apply only to custom launchers.")
        require(expect_review is None, NOT_REVIEWED)
        require(action in STOCK_GROUPS + ("forget",), "Unknown preference")
        old = launchers.stock_preferences(load(file))
        changes = {}
        for group in STOCK_GROUPS:
            current = old.get(group, [])
            require(isinstance(current, list), f"Expected a list for launchers.omarchy.{group}")
            entries = [x for x in current if x != item]
            if group == action:
                entries.append(item)
            entries.sort(key=lambda s: (s.lower(), s))
            if entries != current:
                changes[group] = entries
        if changes and action != "forget":
            check_launcher_edit(scope, render_update(file, "launchers.omarchy", changes))
        if changes and not dry_run:
            backup([file])
            update(file, "launchers.omarchy", changes)
        return {"name": item, "scope": scope, "preference": action}
    require(icon_mode is None and icon_name is None, "Icon options apply only to custom launchers.")
    require(expect_review is None, NOT_REVIEWED)
    require(action in SCHEMA["apps"] + ("forget",), "Unknown preference")
    old = load(file).get("apps", {})
    prior_pinned = set()
    check_layers = [load(SHARED)]
    if scope != "shared":
        if scope == "local" and profile() != "shared":
            check_layers.append(load(layer(profile())))
        check_layers.append(load(file))
    for src in check_layers:
        tbl = src.get("apps", {})
        prior_pinned |= set(tbl.get("aur", [])) | set(tbl.get("packages", []))
    target = identity("apps", item, action, pinned=prior_pinned)
    aliased = apps.PACKAGE_ALIASES.get(item, item)
    write_group = action
    if action == "install":
        if target in old.get("packages", []):
            write_group = "packages"
        elif target in old.get("aur", []):
            write_group = "aur"
        elif aliased != item and item in prior_pinned:
            # Another file holds the pin. Repeat it here, so the name keeps its meaning without that file.
            write_group = next(
                k
                for src in reversed(check_layers)
                for k in ("packages", "aur")
                if item in src.get("apps", {}).get(k, [])
            )
    # A local choice outlives the active profile, so only a shared pin keeps its name literal.
    shared_pinned = lasting_pins("shared") if scope != "shared" else set()
    if action in ("remove", "ignore") and item not in shared_pinned:
        require(
            aliased == item,
            f"{item} aliases {aliased} in apps.{action}; use {aliased} for the Omarchy package or manage {item} directly.",
        )
    if write_group == "install" and target not in prior_pinned:
        entry = app_catalog.menu_entries(apps.OM).get(target)
        if entry and entry.get("installer_kind") == "manual":
            if target == "ollama":
                raise ValueError(
                    "Choose an explicit Ollama package variant (ollama, ollama-cuda, ollama-rocm, or ollama-vulkan) under apps.install or apps.packages."
                )
            raise ValueError(f"Install {target} manually or pin a concrete package under apps.packages.")
    changes = {}
    # One layer holds one choice per package, whichever of its names was saved.
    # An entry that is read as another app, such as emacs for omarchy-emacs, is not one of them.
    lasting = lasting_pins(scope)
    # Once this file pins the name, an older entry with it means this package too, so replace it.
    next_pinned = prior_pinned | ({item} if write_group in ("aur", "packages") else set())
    same = apps.same_package(
        target,
        (
            x
            for k in SCHEMA["apps"]
            for x in old.get(k, [])
            if identity("apps", x, k, pinned=lasting) == x
        ),
    )
    if action == "forget":
        # When the two names disagree, clearing one keeps the other's choice.
        saved = {
            x: k if k in ("remove", "ignore") else "install"
            for k in SCHEMA["apps"]
            for x in old.get(k, [])
        }
        same = {x for x in same if saved.get(target, saved[x]) == saved[x]}
    for k in SCHEMA["apps"]:
        entries = [
            x
            for x in old.get(k, [])
            if x not in same and identity("apps", x, k, pinned=next_pinned) != target
        ]
        if k == write_group:
            entries.append(item)
        entries.sort(key=lambda s: (s.lower(), s))
        if entries != old.get(k, []):
            changes[k] = entries
    if changes and not dry_run:
        backup([file])
        update(file, "apps", changes)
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


def _setter_choices(text):
    """Read the names from the last `case "$1" in` block, whatever its indentation or comments."""
    found, open_blocks = [], []
    for raw in text.splitlines():
        line = re.sub(r"(^|\s)#.*", "", raw)
        if match := re.match(r"\s*case\s+(\S+)\s+in\b", line):
            if not re.search(r"\besac\b", line):
                open_blocks.append((match[1].strip('"') in ("$1", "${1}", "${1:-}"), []))
        elif re.match(r"\s*esac\b", line) and open_blocks:
            setter, arms = open_blocks.pop()
            if setter and arms:
                found = arms
        elif open_blocks and (
            match := re.match(r"\s*\(?\s*([\w.\"'-]+(?:\s*\|\s*[\w.\"'-]+)*)\s*\)", line)
        ):
            open_blocks[-1][1].append({item.strip().strip("\"'") for item in match[1].split("|")})
    return found


def default_choices(kind):
    """Return the names Omarchy accepts for one default, with names for the same choice together.

    Omarchy stores some choices under another name than it accepts. Its own script lists the names
    that mean the same thing together, as in `zed | zeditor)`. A script without a list instead
    runs one installer per choice, so those installers are the choices. Return None when neither
    can be read.
    """
    text = apps.installer_text(OM / f"bin/omarchy-default-{name(kind)}")
    if choices := _setter_choices(text):
        return choices
    if match := re.search(r"\b(omarchy-install-[\w-]+-)\$", text):
        return [{p.name.removeprefix(match[1])} for p in sorted((OM / "bin").glob(match[1] + "*"))]
    return None


def same_default(kind, one, other):
    return one == other or any({one, other} <= names for names in default_choices(kind) or [])


def settable_default(kind, value):
    """Report whether Omarchy can set this value by name on another machine."""
    choices = default_choices(kind)
    if not NAME.fullmatch(value):
        return False
    if choices is None:
        # Omarchy prints a desktop file's ID for an app it has no name for.
        return not value.endswith(".desktop")
    return any(value in names for names in choices)


def current_default(kind):
    """Return Omarchy's current choice, an empty string when none is set, or None when unknown."""
    try:
        result = run("omarchy", "default", kind, check=False, return_result=True)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None
    if result.returncode:
        # Omarchy reports a missing choice as an error for some defaults.
        error = result.stderr.decode("utf-8", errors="replace")
        return "" if re.match(r"No\b.*\b(configured|selected|set)\b", error) else None
    return result.stdout.decode("utf-8", errors="replace").strip()


def default_rows():
    """Compare each current Omarchy default with the one the configuration saves."""
    layers, _ = _layers()
    rows = []
    for kind in SCHEMA["defaults"]:
        saved = scope = ""
        for layer_name, source in layers:
            if value := source.get("defaults", {}).get(kind):
                saved, scope = name(value), layer_name
        current = current_default(kind)
        if current is None:
            state = "unknown"
        elif not current:
            state = "unset"
        elif saved and same_default(kind, current, saved):
            state = "saved"
        elif not settable_default(kind, current):
            state = "unsupported"
        else:
            state = "changed" if saved else "unsaved"
        row = {
            "name": kind,
            "current": current or "",
            "saved": saved,
            "scope": scope,
            "state": state,
        }
        if state in ("changed", "unsaved"):
            row["review_token"] = _default_token([_default_change(row)])
        rows.append(row)
    return rows


def _default_change(row, scope=None):
    return {
        "name": row["name"],
        "current": row["current"],
        "saved": row["saved"],
        "scope": scope or row["scope"] or "shared",
    }


def _default_token(changes):
    return hashlib.sha256(json.dumps(changes, sort_keys=True).encode()).hexdigest()


def save_defaults(kind, scope=None, *, dry_run=False, expect_review=None):
    """Save one current default, or every default that differs, where it is already set."""
    require(kind == "all" or kind in SCHEMA["defaults"], f"Unknown default: {kind}")
    order = [layer_name for layer_name, _ in _layers()[0]]
    require(scope is None or scope in order, f"Choose one of these scopes: {', '.join(order)}")
    rows = [row for row in default_rows() if kind in ("all", row["name"])]
    if kind != "all":
        state, current = rows[0]["state"], rows[0]["current"]
        require(state != "unknown", f"Could not read Omarchy's default {kind}.")
        require(state != "unset", f"Omarchy has no default {kind} set.")
        require(state != "unsupported", f"Omarchy cannot set {current} by name.")
    changes = []
    for row in rows:
        if row["state"] not in ("changed", "unsaved"):
            continue
        change = _default_change(row, scope)
        require(
            not row["scope"] or order.index(change["scope"]) >= order.index(row["scope"]),
            f"The {row['scope']} settings override {row['name']}. Save it there instead.",
        )
        changes.append(change)
    token = _default_token(changes)
    require(
        expect_review in (None, token),
        "A default app or its saved setting changed after the review. Refresh and review it again.",
    )
    edits = {}
    for change in changes:
        edits.setdefault(change["scope"], {})[change["name"]] = change["current"]
    # Render every file before writing any of them.
    rendered = [
        (layer(target), render_update(layer(target), "defaults", values))
        for target, values in edits.items()
    ]
    if dry_run:
        return {"changes": changes, "review_token": token}
    _write_rendered(rendered)
    return {"saved": [change["name"] for change in changes], "defaults": default_rows()}


def _protected_removal(row):
    """Explain a saved removal that Omasync will never run."""
    scope = row.get("preference_scope")
    clear = f"omasync apps remember {row['name']} forget" + (f" {scope}" if scope else "")
    return {
        "kind": "package-protected",
        "advisory": True,
        "name": row["name"],
        "value": f"Protected package. Omasync never removes it. To clear this choice, run {clear}.",
    }


def _manual_removal(row):
    """Explain a saved removal that Omasync cannot run automatically."""
    return {
        "kind": "remove-manual",
        "advisory": True,
        "name": row["name"],
        "value": "Omasync cannot uninstall this app. Remove it manually, for example with its own uninstaller.",
    }


def operations(cfg, provenance=None):
    result = []
    extra_snap = extras.snapshot()
    if getattr(apps.inventory, "_accepts_provenance", False):
        rows = apps.inventory(cfg, provenance=provenance, extra_snapshot=extra_snap)
    else:
        rows = apps.inventory(cfg)
    for r in rows:
        if r.get("app_type") in ("plugin", "theme") or str(r.get("name", "")).startswith(
            ("plugin:", "theme:")
        ):
            continue
        require(
            not r.get("conflict"),
            f"{r.get('conflict')} are the same package, but the same settings file has different "
            "choices for them. Clear one of them.",
        )
        if r.get("desired") not in ("install", "remove"):
            continue
        if (r["desired"] == "install") != r["installed"] or (
            r["desired"] == "install" and r.get("change")
        ):
            if r["desired"] == "remove" and not apps.can_remove(r):
                if not r["name"].startswith("launcher:"):
                    result.append(_protected_removal(r) if r.get("protected") else _manual_removal(r))
                continue
            if r["desired"] == "install" and not apps.can_install(r):
                continue
            operation = {"kind": r["desired"], "name": r["name"], "app": r}
            if r.get("custom"):
                notes = [r["description"], r["change"]]
                try:
                    effects = launchers.icon_effects(r, r["desired"])
                except (OSError, ValueError) as exc:
                    effects = {}
                    notes.append(f"blocked: {exc}")
                operation.update(effects)
                r["reviewed_icons"] = effects.get("removed_icons", [])
                notes += [f"deletes icon ~/{icon}" for icon in effects.get("removed_icons", [])]
                notes += [f"replaces icon ~/{icon}" for icon in effects.get("replaced_icons", [])]
                operation["value"] = " · ".join(filter(None, notes))
            result.append(operation)
    installing = {item["name"] for item in result if item["kind"] == "install"}
    # A default that cannot be matched to a package could have another choice under that name.
    unknown = [r["unresolved"] for r in rows if r.get("unresolved")]
    packages = any(not key.startswith("launcher:") for key in installing)
    require(not (unknown and packages), unknown[0] if unknown else "")
    result.extend(tasks.plan(cfg.get("setup", {}).get("run", []), installing))
    for k, v in cfg.get("defaults", {}).items():
        current = current_default(k) or ""
        resets = any(item["kind"] == "install" and item["app"]["category"] == k for item in result)
        if resets or not same_default(k, current, v):
            result.append({"kind": "default", "name": k, "value": v, "current": current})
    result.extend(extras.plan_items(cfg, snapshot=extra_snap))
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


def apply(which, confirm, choose, recover=None, *, trust_plugins=False):
    cfg, prov = config_with_provenance(which)
    selected = [
        item
        for item in choose(operations(cfg, provenance=prov))
        if not (item.get("advisory") or item.get("kind") == "plugin-drift")
    ]
    for item in selected:
        kind = item.get("kind")
        if kind not in ("install", "remove", "setup", "default", "plugin", "theme"):
            raise ValueError(f"Unsupported plan operation: {kind}")
        if kind == "setup":
            tasks.verify(item)
        # Refuse an icon conflict before changing anything.
        if kind == "install" and item["app"].get("custom"):
            launchers.icon_effects(item["app"], kind)
    # Package installs run first, then setup tasks, then extras/defaults, then removals.
    ordered = sorted(
        selected,
        key=lambda item: {
            "install": 0,
            "setup": 1,
            "plugin": 2,
            "theme": 2,
            "default": 2,
            "remove": 3,
        }.get(item["kind"], 2),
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
            install_plugin(item, confirm, trust_plugins=trust_plugins)
        elif item["kind"] == "theme":
            install_theme(item, confirm)
        elif item["kind"] in ("install", "remove"):
            while True:
                try:
                    apps.apply(item["app"], item["kind"], confirm)
                    break
                except apps.InstallError as e:
                    if not recover:
                        raise
                    action = recover(key, str(e))
                    while action == "ignore":
                        try:
                            remember(key, "ignore", "local")
                            break
                        except ValueError as refused:  # Say why, and ask again.
                            action = recover(key, str(refused))
                    if action == "retry":
                        continue
                    if action not in ("ignore", "skip"):
                        raise
                    skipped.append(key)
                    break
        else:
            raise ValueError(f"Unsupported plan operation: {item['kind']}")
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

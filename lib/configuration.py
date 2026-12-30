"""Resolve TOML preferences, preview changes, and apply selected operations."""

import ctypes
import errno
import json
import os
import re
import shutil
import stat
import tempfile
import time
from pathlib import Path

import app_catalog
import apps
import launchers
import secret_scan
import tasks
from common import (
    CONFIG,
    HOME,
    LOCAL,
    OM,
    SHARED,
    backup,
    clean,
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
    scrubbed_git_env,
    update,
)

SCHEMA = {
    "apps": ("install", "remove", "aur", "packages", "ignore"),
    "webapps": ("install", "remove", "ignore"),
    "launchers": ("web", "tui"),
    "plugins": ("install", "skip"),
    "defaults": ("browser", "terminal", "editor", "dictation", "agent"),
    "sync": ("check_interval",),
    "notifications": ("remote_changes", "uncommitted_after", "unpushed_after"),
    "setup": ("run",),
}

PLUGIN_OWNER_RE = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})")
PLUGIN_REPO_RE = re.compile(r"[A-Za-z0-9_.-]{1,100}")
PLUGIN_PIN_RE = re.compile(r"[0-9a-fA-F]{40}")
PLUGIN_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
PLUGIN_SPEC_HELP = (
    "Use a GitHub HTTPS plugin URL like https://github.com/owner/repo[.git][@<40-hex-commit>]."
)
_RENAME_NOREPLACE = 1


def parse_plugin_spec(value):
    require(
        isinstance(value, str) and value.isprintable() and 0 < len(value) < 250,
        PLUGIN_SPEC_HELP,
    )
    require(not value.startswith("-"), "Plugin URL cannot start with '-'.")
    require(
        not any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in value),
        "Plugin URL cannot contain whitespace or control characters.",
    )
    require("?" not in value and "#" not in value, PLUGIN_SPEC_HELP)
    require(value[:8].lower() == "https://", PLUGIN_SPEC_HELP)
    rest = value[8:]
    require("/" in rest, PLUGIN_SPEC_HELP)
    host, tail = rest.split("/", 1)
    require(host.lower() == "github.com", "Plugin URL host must be github.com.")
    require(tail.count("@") <= 1, "Plugin URL only allows a single @<40-hex-commit> pin.")
    path, pin = tail, ""
    if "@" in tail:
        path, raw_pin = tail.split("@", 1)
        require(
            PLUGIN_PIN_RE.fullmatch(raw_pin) is not None,
            "Plugin pin must be a full 40-character hexadecimal commit SHA.",
        )
        pin = raw_pin.lower()
    segments = path.split("/")
    require(len(segments) == 2 and all(segments), "Plugin URL must contain owner and repository only.")
    owner, raw_repo = segments
    require(PLUGIN_OWNER_RE.fullmatch(owner) is not None, f"Invalid GitHub owner: {owner!r}")
    repo = raw_repo[:-4] if raw_repo.lower().endswith(".git") else raw_repo
    require(
        PLUGIN_REPO_RE.fullmatch(repo) is not None and repo not in (".", "..", ".git"),
        f"Invalid GitHub repository: {raw_repo!r}",
    )
    return {
        "raw": value,
        "canonical": f"https://github.com/{owner.lower()}/{repo.lower()}",
        "clone_url": f"https://github.com/{owner}/{repo}.git",
        "owner": owner,
        "repo": repo,
        "pin": pin,
    }


def normalize_github_origin(url):
    if not isinstance(url, str):
        return ""
    url = url.strip()
    if not url or "?" in url or "#" in url:
        return ""
    if any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in url):
        return ""
    lower = url.lower()
    host, path = "", ""
    if lower.startswith("https://"):
        rest = url[8:]
        if "@" in rest or "/" not in rest:
            return ""
        host, path = rest.split("/", 1)
    elif lower.startswith("ssh://"):
        rest = url[6:]
        if "/" not in rest:
            return ""
        authority, path = rest.split("/", 1)
        if authority.lower() != "git@github.com":
            return ""
        host = "github.com"
    elif lower.startswith("git@github.com:"):
        host = "github.com"
        path = url[len("git@github.com:") :]
    else:
        return ""
    if host.lower() != "github.com":
        return ""
    path = path.rstrip("/")
    parts = path.split("/")
    if len(parts) != 2:
        return ""
    owner, repo = parts
    if repo.lower().endswith(".git"):
        repo = repo[:-4]
    if PLUGIN_OWNER_RE.fullmatch(owner) is None or PLUGIN_REPO_RE.fullmatch(repo) is None:
        return ""
    if repo in (".", "..", ".git"):
        return ""
    return f"https://github.com/{owner.lower()}/{repo.lower()}"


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
                        elif section == "plugins":
                            parse_plugin_spec(v)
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


def _plugin_git(path, *args, timeout=5, isolate_config=False, allow_https_only=False):
    env_extra = {"GIT_TERMINAL_PROMPT": "0", "GIT_NO_LAZY_FETCH": "1"}
    if isolate_config:
        env_extra.update({"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"})
    if allow_https_only:
        env_extra["GIT_ALLOW_PROTOCOL"] = "https"
    return run(
        "git",
        "-C",
        str(path),
        "-c",
        "core.hooksPath=/dev/null",
        "-c",
        "core.fsmonitor=false",
        "-c",
        "submodule.recurse=false",
        *args,
        check=False,
        env=scrubbed_git_env(env_extra),
        replace_env=True,
        max_stdout=64_000,
        max_stderr=64_000,
        timeout=timeout,
        return_result=True,
    )


def _result_text(result):
    return result.stdout.decode("utf-8", errors="replace").strip()


def _plugin_origin(root):
    env = scrubbed_git_env({"GIT_TERMINAL_PROMPT": "0"})
    try:
        raw = run(
            "git",
            "-C",
            str(root),
            "-c",
            "core.hooksPath=/dev/null",
            "config",
            "--get",
            "remote.origin.url",
            check=False,
            env=env,
            replace_env=True,
            max_stdout=4096,
            max_stderr=4096,
            timeout=5,
        )
        if raw:
            return raw.strip()
        text = read_text_under(
            root, root / ".git/config", max_bytes=262_144, default="", errors="replace"
        )
    except (OSError, ValueError):
        return ""
    if not text:
        return ""
    try:
        fallback = run(
            "git",
            "-c",
            "core.hooksPath=/dev/null",
            "config",
            "--no-includes",
            "--file",
            "-",
            "--get",
            "remote.origin.url",
            check=False,
            data=text,
            env=env,
            replace_env=True,
            max_stdout=4096,
            max_stderr=4096,
            timeout=5,
        )
    except (OSError, ValueError):
        return ""
    return fallback.strip() if isinstance(fallback, str) else ""


def _installed_plugins():
    plugins_dir = HOME / ".config/omarchy/plugins"
    installed = []
    if not plugins_dir.is_dir():
        return installed
    try:
        entries = sorted(plugins_dir.iterdir())
    except OSError:
        return installed
    for entry in entries:
        linked = entry.is_symlink()
        try:
            # Linked development checkouts may be symlinks at the plugin folder level.
            root = entry.resolve(strict=True) if linked else entry
            if not root.is_dir():
                continue
        except (OSError, RuntimeError, ValueError):
            continue
        origin = _plugin_origin(root)
        installed.append(
            {
                "id": entry.name,
                "path": root,
                "linked": linked,
                "origin": origin,
                "canonical": normalize_github_origin(origin),
            }
        )
    return installed


def _plugin_pin_drift(installed_entry, spec):
    pin = spec["pin"]
    if not pin:
        return None
    path = installed_entry["path"]
    pinned = _plugin_git(path, "cat-file", "-e", f"{pin}^{{commit}}")
    if pinned.returncode != 0:
        return {
            "state": "unavailable",
            "message": (
                f"Pinned commit {pin[:12]} is not present locally for plugin {installed_entry['id']}."
            ),
        }
    head_result = _plugin_git(path, "rev-parse", "--verify", "HEAD")
    if head_result.returncode != 0:
        return {
            "state": "unavailable",
            "message": f"Installed plugin {installed_entry['id']} has no resolvable HEAD commit.",
        }
    head = _result_text(head_result).lower()
    if head == pin:
        return None
    ancestor = _plugin_git(path, "merge-base", "--is-ancestor", pin, head)
    if ancestor.returncode == 0:
        return {
            "state": "ahead",
            "message": (
                f"Installed plugin {installed_entry['id']} is ahead of pinned commit "
                f"{pin[:12]} (HEAD {head[:12]} contains the pin)."
            ),
        }
    return {
        "state": "diverged",
        "message": (
            f"Installed plugin {installed_entry['id']} has diverged from pinned commit "
            f"{pin[:12]} (HEAD {head[:12]} does not contain the pin)."
        ),
    }


def _plugin_drift_item(spec, installed_entry, drift):
    return {
        "kind": "plugin-drift",
        "name": spec["raw"],
        "plugin_id": installed_entry["id"],
        "pin": spec["pin"],
        "state": drift["state"],
        "advisory": True,
        "linked": installed_entry["linked"],
        "value": drift["message"],
    }


def _installed_by_canonical(installed):
    mapping = {}
    for entry in installed:
        if entry["canonical"]:
            mapping.setdefault(entry["canonical"], []).append(entry)
    return mapping


def plugin_drift(cfg):
    installed = _installed_plugins()
    by_canonical = _installed_by_canonical(installed)
    drift_rows = []
    for raw in cfg.get("plugins", {}).get("install", []):
        spec = parse_plugin_spec(raw)
        if not spec["pin"]:
            continue
        for entry in by_canonical.get(spec["canonical"], []):
            drift = _plugin_pin_drift(entry, spec)
            if drift:
                drift_rows.append(_plugin_drift_item(spec, entry, drift))
    return drift_rows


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
    installed = _installed_plugins()
    by_canonical = _installed_by_canonical(installed)
    for raw in cfg.get("plugins", {}).get("install", []):
        spec = parse_plugin_spec(raw)
        matches = by_canonical.get(spec["canonical"], [])
        if not matches:
            result.append(
                {
                    "kind": "plugin",
                    "name": spec["raw"],
                    "url": spec["clone_url"],
                    "canonical": spec["canonical"],
                    "pin": spec["pin"],
                }
            )
            continue
        if spec["pin"]:
            for entry in matches:
                drift = _plugin_pin_drift(entry, spec)
                if drift:
                    result.append(_plugin_drift_item(spec, entry, drift))
    return sorted(result, key=lambda r: r["kind"] == "remove")


def _error_text(result):
    return (result.stderr or result.stdout or b"").decode("utf-8", errors="replace").strip()


def _path_exists(path):
    try:
        os.lstat(path)
    except FileNotFoundError:
        return False
    return True


def _check_plugin_dir(path):
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return False
    if stat.S_ISLNK(st.st_mode):
        raise ValueError(f"Refusing symlink for plugin directory: {path}")
    if not stat.S_ISDIR(st.st_mode):
        raise ValueError(f"Expected directory for plugins: {path}")
    return True


def _ensure_plugin_parent():
    config_dir = HOME / ".config"
    try:
        config_dir.mkdir(mode=0o755, parents=True, exist_ok=True)
    except OSError as exc:
        raise ValueError(f"Unable to prepare plugin directory: {exc}") from None
    omarchy_dir = config_dir / "omarchy"
    plugins_dir = omarchy_dir / "plugins"
    if not _check_plugin_dir(omarchy_dir):
        omarchy_dir.mkdir(mode=0o755)
    _check_plugin_dir(plugins_dir)
    return omarchy_dir, plugins_dir


def _ensure_plugins_dir(omarchy_dir, plugins_dir):
    if not _check_plugin_dir(omarchy_dir):
        raise ValueError(f"Missing plugin parent directory: {omarchy_dir}")
    if not _check_plugin_dir(plugins_dir):
        try:
            plugins_dir.mkdir(mode=0o755)
        except FileExistsError:
            pass
        if not _check_plugin_dir(plugins_dir):
            raise ValueError(f"Unable to create plugin directory: {plugins_dir}")


def _plugin_resolve_url(stage, target):
    return run(
        "git",
        "-C",
        str(stage),
        "-c",
        "core.hooksPath=/dev/null",
        "ls-remote",
        "--get-url",
        target,
        env=scrubbed_git_env({"GIT_TERMINAL_PROMPT": "0"}),
        replace_env=True,
        max_stdout=4096,
        max_stderr=4096,
        timeout=5,
    )


def _verify_plugin_origin(stage, spec):
    secret_scan.validate_remote_url(spec["clone_url"])
    result = _plugin_git(stage, "config", "--get", "remote.origin.url", isolate_config=True)
    require(result.returncode == 0, "Plugin clone is missing remote.origin.url.")
    stored = _result_text(result)
    secret_scan.validate_remote_url(stored)
    require(
        normalize_github_origin(stored) == spec["canonical"],
        f"Plugin origin does not match {spec['canonical']}.",
    )
    effective = _plugin_resolve_url(stage, "origin")
    secret_scan.validate_remote_url(effective)
    require(
        normalize_github_origin(effective) == spec["canonical"],
        f"Plugin effective origin does not match {spec['canonical']}.",
    )
    require(
        _plugin_resolve_url(stage, effective) == effective,
        "Remote URL rewrite is ambiguous (chained insteadOf). Review Git url.*.insteadOf configuration.",
    )


def _plugin_commit_oid(stage, spec):
    pin = spec["pin"]
    if pin:
        check = _plugin_git(stage, "cat-file", "-t", pin, isolate_config=True)
        object_type = _result_text(check) if check.returncode == 0 else ""
        if object_type != "commit":
            run(
                "git",
                "-C",
                str(stage),
                "-c",
                "core.hooksPath=/dev/null",
                "-c",
                "core.fsmonitor=false",
                "-c",
                "submodule.recurse=false",
                "-c",
                "protocol.allow=never",
                "-c",
                "protocol.https.allow=always",
                "fetch",
                "--no-tags",
                "--no-recurse-submodules",
                "origin",
                pin,
                check=False,
                env=scrubbed_git_env(
                    {
                        "GIT_TERMINAL_PROMPT": "0",
                        "GIT_CONFIG_GLOBAL": "/dev/null",
                        "GIT_CONFIG_NOSYSTEM": "1",
                        "GIT_ALLOW_PROTOCOL": "https",
                    }
                ),
                replace_env=True,
                timeout=120,
                max_stdout=64_000,
                max_stderr=64_000,
            )
            check = _plugin_git(stage, "cat-file", "-t", pin, isolate_config=True)
            object_type = _result_text(check) if check.returncode == 0 else ""
        require(
            object_type == "commit",
            f"Pinned commit {pin} is not available in {spec['canonical']}.",
        )
        resolved = _plugin_git(stage, "rev-parse", "--verify", f"{pin}^{{commit}}", isolate_config=True)
        require(
            resolved.returncode == 0 and _result_text(resolved).lower() == pin,
            f"Pinned commit {pin} could not be resolved to the exact commit object.",
        )
        return pin
    resolved = _plugin_git(
        stage, "rev-parse", "--verify", "HEAD^{commit}", timeout=10, isolate_config=True
    )
    oid = _result_text(resolved).lower()
    require(
        resolved.returncode == 0 and re.fullmatch(r"[0-9a-f]{40}", oid) is not None,
        f"Unable to resolve HEAD commit for {spec['canonical']}.",
    )
    return oid


def _checkout_plugin(stage, target_oid):
    result = _plugin_git(
        stage,
        "checkout",
        "--no-recurse-submodules",
        "--detach",
        target_oid,
        "--",
        timeout=30,
        isolate_config=True,
        allow_https_only=True,
    )
    require(
        result.returncode == 0,
        f"Unable to check out plugin commit {target_oid}: {_error_text(result)}".strip(),
    )
    head = _plugin_git(
        stage, "rev-parse", "--verify", "HEAD", isolate_config=True, allow_https_only=True
    )
    require(
        head.returncode == 0 and _result_text(head).lower() == target_oid,
        f"Plugin checkout did not land on commit {target_oid}.",
    )


def _validate_plugin_tree(root):
    for dirpath, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
        current = Path(dirpath)
        for entry_name in [*dirnames, *filenames]:
            entry = current / entry_name
            try:
                st = os.lstat(entry)
            except OSError as exc:
                raise ValueError(f"Unable to inspect plugin file: {exc}") from None
            if stat.S_ISLNK(st.st_mode):
                raise ValueError(
                    f"Symlinks are not allowed inside a plugin folder: {entry.relative_to(root)}"
                )
            if entry_name == ".git" and stat.S_ISDIR(st.st_mode) and entry_name in dirnames:
                dirnames.remove(entry_name)


def _validate_plugin_manifest(root):
    try:
        manifest = read_json_under(root, root / "manifest.json", max_bytes=262_144)
    except (OSError, ValueError) as exc:
        raise ValueError(f"Invalid plugin manifest.json: {exc}") from None
    require(isinstance(manifest, dict) and manifest, "Plugin manifest.json is missing or empty.")
    require(
        type(manifest.get("schemaVersion")) is int and manifest["schemaVersion"] == 1,
        "Unsupported plugin schemaVersion (expected 1).",
    )
    for field in ("id", "name", "version", "kinds", "entryPoints"):
        require(field in manifest, f"Plugin manifest missing required field: {field}")
    plugin_id = manifest["id"]
    require(isinstance(plugin_id, str) and plugin_id != "", "Plugin manifest id is empty.")
    require(
        PLUGIN_ID_RE.fullmatch(plugin_id) is not None and ".." not in plugin_id,
        f"Invalid plugin id: {plugin_id!r}",
    )
    require(
        not plugin_id.startswith("omarchy."),
        f"Plugin id uses the reserved omarchy.* namespace: {plugin_id}",
    )
    return plugin_id


def _installed_plugin_ids():
    ids = set()
    for entry in _installed_plugins():
        ids.add(entry["id"])
        try:
            manifest = read_json_under(entry["path"], entry["path"] / "manifest.json", max_bytes=262_144)
        except (OSError, ValueError):
            continue
        if isinstance(manifest, dict):
            manifest_id = manifest.get("id")
            if isinstance(manifest_id, str) and manifest_id:
                ids.add(manifest_id)
    if shutil.which("omarchy-plugin-catalog"):
        try:
            result = run(
                "omarchy-plugin-catalog",
                check=False,
                timeout=10,
                max_stdout=4_000_000,
                max_stderr=64_000,
                return_result=True,
            )
        except (OSError, ValueError):
            result = None
        if result is not None and result.returncode == 0:
            try:
                catalog = json.loads(result.stdout.decode("utf-8", errors="replace"))
            except ValueError:
                catalog = []
            if isinstance(catalog, list):
                for item in catalog:
                    if isinstance(item, dict) and isinstance(item.get("id"), str) and item["id"]:
                        ids.add(item["id"])
    return ids


def _rename_noreplace(source, destination, *, src_dir_fd=None, dst_dir_fd=None):
    libc = ctypes.CDLL(None, use_errno=True)
    fn = getattr(libc, "renameat2", None)
    require(
        fn is not None,
        f"Atomic no-replace rename (renameat2) is unavailable for publishing {destination}.",
    )
    fn.argtypes = [
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_uint,
    ]
    fn.restype = ctypes.c_int
    src_path = Path(source)
    dst_path = Path(destination)
    close_src = False
    close_dst = False
    try:
        if src_dir_fd is None:
            src_dir_fd = os.open(
                str(src_path.parent), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
            )
            close_src = True
        if dst_dir_fd is None:
            dst_dir_fd = os.open(
                str(dst_path.parent), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
            )
            close_dst = True
        ctypes.set_errno(0)
        rc = fn(
            src_dir_fd,
            os.fsencode(src_path.name),
            dst_dir_fd,
            os.fsencode(dst_path.name),
            _RENAME_NOREPLACE,
        )
    finally:
        if close_src and src_dir_fd is not None:
            os.close(src_dir_fd)
        if close_dst and dst_dir_fd is not None:
            os.close(dst_dir_fd)
    if rc == 0:
        return
    err = ctypes.get_errno()
    if err == errno.EEXIST:
        raise FileExistsError(err, os.strerror(err), str(destination))
    if err in (errno.EINVAL, errno.ENOSYS):
        raise OSError(
            err,
            f"Atomic no-replace rename (renameat2) is not supported on this filesystem: {destination}",
            str(destination),
        )
    raise OSError(err, os.strerror(err), str(destination))


def _plugin_listed(plugin_id):
    result = run(
        "omarchy-plugin-list",
        "--json",
        check=False,
        timeout=5,
        max_stdout=1_000_000,
        max_stderr=64_000,
        return_result=True,
    )
    if result.returncode != 0:
        return False
    try:
        items = json.loads(result.stdout.decode("utf-8", errors="replace"))
    except ValueError:
        return False
    return isinstance(items, list) and any(
        isinstance(item, dict) and item.get("id") == plugin_id for item in items
    )


def _activate_plugin(plugin_id):
    for binary in ("omarchy-shell", "omarchy-plugin-list", "omarchy-plugin-enable"):
        require(shutil.which(binary) is not None, f"Missing required command: {binary}")
    rescan = run(
        "omarchy-shell",
        "shell",
        "rescanPlugins",
        check=False,
        timeout=15,
        max_stdout=64_000,
        max_stderr=64_000,
        return_result=True,
    )
    require(
        rescan.returncode == 0,
        _error_text(rescan) or "omarchy-shell shell rescanPlugins failed.",
    )
    deadline = time.monotonic() + 2.0
    listed = False
    while True:
        listed = _plugin_listed(plugin_id)
        if listed or time.monotonic() >= deadline:
            break
        time.sleep(0.1)
    require(listed, f"Plugin {plugin_id} was not discovered after rescanning shell plugins.")
    enable = run(
        "omarchy-plugin-enable",
        plugin_id,
        check=False,
        timeout=15,
        max_stdout=64_000,
        max_stderr=64_000,
        return_result=True,
    )
    require(
        enable.returncode == 0,
        _error_text(enable) or f"omarchy plugin enable {plugin_id} failed.",
    )


def _verify_staged_clean(stage, target_oid, plugin_id):
    """Recheck staged commit, worktree cleanliness, symlinks, and manifest immediately before publish."""
    head = _plugin_git(stage, "rev-parse", "--verify", "HEAD", isolate_config=True)
    require(
        head.returncode == 0 and _result_text(head).lower() == target_oid,
        f"Staged plugin HEAD changed after review (expected {target_oid}).",
    )
    status = _plugin_git(
        stage, "status", "--porcelain=v1", "-uall", "--ignore-submodules=none", isolate_config=True
    )
    require(
        status.returncode == 0 and not _result_text(status),
        "Staged plugin checkout was modified after review; refusing to publish.",
    )
    _validate_plugin_tree(stage)
    require(
        _validate_plugin_manifest(stage) == plugin_id,
        "Staged plugin manifest changed after review; refusing to publish.",
    )


def install_plugin(spec_or_raw, confirm, *, trust_plugins=False):
    if isinstance(spec_or_raw, dict):
        raw = spec_or_raw.get("raw") or spec_or_raw.get("name")
    else:
        raw = spec_or_raw
    spec = parse_plugin_spec(raw)
    omarchy_dir, plugins_dir = _ensure_plugin_parent()
    # Resolve any global/system url.*.insteadOf rewrite before connecting to a remote host.
    secret_scan.validate_remote_url(spec["clone_url"])
    effective_url = _plugin_resolve_url(omarchy_dir, spec["clone_url"])
    secret_scan.validate_remote_url(effective_url)
    require(
        normalize_github_origin(effective_url) == spec["canonical"],
        f"Plugin effective origin does not match {spec['canonical']}.",
    )
    require(
        _plugin_resolve_url(omarchy_dir, effective_url) == effective_url,
        "Remote URL rewrite is ambiguous (chained insteadOf). Review Git url.*.insteadOf configuration.",
    )
    env = scrubbed_git_env(
        {
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_ALLOW_PROTOCOL": "https",
        }
    )
    stage = None
    target = None
    plugin_id = ""
    published = False
    try:
        stage = Path(tempfile.mkdtemp(prefix=".omasync-plugin-stage.", dir=str(omarchy_dir)))
        os.chmod(stage, 0o700)
        run(
            "git",
            "-c",
            "core.hooksPath=/dev/null",
            "-c",
            "core.fsmonitor=false",
            "-c",
            "submodule.recurse=false",
            "-c",
            "protocol.allow=never",
            "-c",
            "protocol.https.allow=always",
            "clone",
            "--no-checkout",
            "--no-recurse-submodules",
            "--",
            effective_url,
            str(stage),
            env=env,
            replace_env=True,
            timeout=120,
        )
        _verify_plugin_origin(stage, spec)
        target_oid = _plugin_commit_oid(stage, spec)
        _checkout_plugin(stage, target_oid)
        _validate_plugin_tree(stage)
        plugin_id = _validate_plugin_manifest(stage)
        target = plugins_dir / plugin_id
        require(not _path_exists(target), f"Plugin destination already exists: {target}")
        existing_ids = _installed_plugin_ids()
        require(plugin_id not in existing_ids, f"Plugin ID is already installed: {plugin_id}")
        require(shutil.which("omarchy") is not None, "omarchy is required to validate plugins.")
        validation = run(
            "omarchy",
            "plugin",
            "validate",
            str(stage),
            check=False,
            timeout=30,
            max_stdout=64_000,
            max_stderr=64_000,
            return_result=True,
        )
        require(
            validation.returncode == 0,
            f"Plugin validation failed: {_error_text(validation) or 'omarchy plugin validate failed'}",
        )
        if not trust_plugins:
            label = (
                f"pinned commit {target_oid}" if spec["pin"] else f"unpinned HEAD commit {target_oid}"
            )
            confirm(
                clean(
                    f"Install plugin {plugin_id} from {spec['canonical']} at {label}? "
                    "Plugins run unsandboxed."
                )
            )
        _verify_staged_clean(stage, target_oid, plugin_id)
        _ensure_plugins_dir(omarchy_dir, plugins_dir)
        target = plugins_dir / plugin_id
        omarchy_fd = open_dir_chain(
            HOME, (".config", "omarchy"), create=False, path_label=str(omarchy_dir)
        )
        try:
            plugins_fd = os.open(
                "plugins",
                os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                dir_fd=omarchy_fd,
            )
            try:
                try:
                    os.lstat(plugin_id, dir_fd=plugins_fd)
                except FileNotFoundError:
                    pass
                else:
                    raise ValueError(f"Plugin destination already exists: {target}")
                try:
                    _rename_noreplace(
                        stage.name,
                        plugin_id,
                        src_dir_fd=omarchy_fd,
                        dst_dir_fd=plugins_fd,
                    )
                except FileExistsError:
                    raise ValueError(f"Plugin destination already exists: {target}") from None
            finally:
                os.close(plugins_fd)
        except OSError as exc:
            if exc.errno in (errno.ELOOP, errno.ENOTDIR):
                raise ValueError(f"Refusing symlink for plugin directory: {plugins_dir}") from None
            raise
        finally:
            os.close(omarchy_fd)
        published = True
    except BaseException:
        if stage is not None and not published:
            shutil.rmtree(stage, ignore_errors=True)
        raise
    try:
        _activate_plugin(plugin_id)
    except Exception as exc:  # noqa: BLE001
        raise ValueError(
            clean(
                f"Plugin {plugin_id} was installed at {target} but activation failed: {exc}. "
                f"Recover with: omarchy-shell shell rescanPlugins && omarchy plugin enable {plugin_id}"
            )
        ) from None
    return plugin_id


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
        item for item in choose(operations(cfg, provenance=prov)) if item.get("kind") != "plugin-drift"
    ]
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
            install_plugin(item, confirm, trust_plugins=trust_plugins)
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

"""Discover the platform's defaults and supported installer routes at runtime."""

import http.client
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tarfile
import urllib.parse
import urllib.request
from pathlib import Path

import app_catalog
import launchers as custom
from common import (
    BW_MISE,
    HOME,
    OM,
    STATE,
    backup,
    copy_file_under,
    dump,
    load,
    name,
    read,
    read_bytes_under,
    read_json_under,
    read_text_under,
    require,
    run,
    unlink_under,
)

LAUNCHERS = HOME / ".local/share/applications"
LOCAL_DB = Path("/var/lib/pacman/local")
SYNC_DB = Path("/var/lib/pacman/sync")
AUR_RPC_MAX_BYTES = 65536
APPLICATIONS = Path("/usr/share/applications")
PACKAGES = {
    "chrome": "google-chrome",
    "brave": "brave-bin",
    "brave-origin": "brave-origin-bin",
    "edge": "microsoft-edge-stable-bin",
    "zen": "zen-browser-bin",
    "ladybird": "ladybird-bin",
    "vscode": "visual-studio-code-bin",
    "emacs": "omarchy-emacs",
    "nordvpn": "nordvpn-bin",
    "signal": "signal-desktop",
    "once": "once-bin",
    "superwhisper": "superwhisper-bin",
    "voxtype": "voxtype-bin",
    "hex": "hex-bin",
    "epic": "epic-games-launcher-bin",
    "heroic": "heroic-games-launcher-bin",
    "xbox-controllers": "xpadneo-dkms",
    "chatgpt": "openai-codex-desktop",
    "claude": "claude-desktop",
    "t3-code": "t3code-bin",
}
_LEGACY_CATALOG_PACKAGES = {
    **PACKAGES,
    "battlenet": "umu-launcher",
}
PACKAGE_ALIASES = {
    **PACKAGES,
    "cli-basecamp": "basecamp-cli",
    "cli-hey": "hey-cli",
    "ai-herdr": "ai-herdr-desktop",
}


def canonical_key(value, *, literal=False, pinned=frozenset()):
    """Resolve an apps config entry to a single canonical operational key."""
    if literal or value in pinned:
        return value
    return PACKAGE_ALIASES.get(value, value)


MICROSOFT_WEBAPPS = (
    "Microsoft Outlook.desktop",
    "Microsoft Word.desktop",
    "Microsoft Excel.desktop",
    "Microsoft PowerPoint.desktop",
    "Microsoft Teams.desktop",
    "Microsoft OneDrive.desktop",
)
PROTECTED = {
    "base",
    "linux",
    "sudo",
    "pacman",
    "git",
    "python",
    "omarchy",
    "hyprland",
    "quickshell",
    "omarchy-settings",
    "omarchy-keyring",
    "systemd",
    "glibc",
    "bash",
    "coreutils",
    "yay",
}
DESKTOP = {
    "aether",
    "btop",
    "cliamp",
    "disktree-bin",
    "fantasi",
    "flowtunes",
    "folio",
    "gliff",
    "gnome-disk-utility",
    "hype",
    "lazygit",
    "libreoffice-fresh",
    "localsend",
    "monologue",
    "nvim",
    "obsidian",
    "omacalc",
    "omacut",
    "omasnap",
    "omaview",
    "omawrite",
    "papers",
    "pi-coding-agent",
    "pinta",
    "plain",
    "signed",
    "sqlitebrowser",
    "spotify",
    "bitwarden",
    "mpv",
}
TUI_PACKAGES = {
    "btop",
    "cliamp",
    "disktree-bin",
    "lazydocker",
    "lazygit",
    "neovim",
    "nvim",
    "pi-coding-agent",
    "opencode",
    "codex",
    "htop",
    "yazi",
    "tmux",
    "vim",
    "caligula",
}
TYPES = {
    "native": "Desktop",
    "web": "Web app",
    "tui": "Terminal",
    "cli": "CLI",
    "system": "System",
    "unknown": "Other",
}
CLI_PACKAGES = {
    "git",
    "github-cli",
    "bitwarden-cli",
    "nodejs",
    "npm",
    "python",
    "bash",
    "mise",
    "curl",
    "wget",
    "jq",
    "ripgrep",
    "coreutils",
    "pacman",
    "yay",
    "chezmoi",
    "clang",
    "llvm",
    "freerdp",
    "openbsd-netcat",
    "sudo",
    "efibootmgr",
    "mkinitcpio",
    "uv",
}
SYSTEM_PACKAGES = {
    "base",
    "nut",
    "tailscale",
    "systemd",
    "glibc",
    "omarchy",
    "omarchy-keyring",
    "omarchy-settings",
    "hyprland",
    "quickshell",
    "limine",
    "pipewire",
    "linux",
}


def defaults():
    return set(run("omarchy", "pkg", "defaults").splitlines())


def launchers():
    region = name(run("omarchy", "region"))
    listing = read(OM / "default/regions" / region / "applications")
    return {
        s
        for line in listing.splitlines()
        if (s := line.split("#")[0].strip())
        and "/" not in s
        and (OM / "applications" / (s + ".desktop")).is_file()
    }


def launcher_type(path):
    """Read the primary desktop entry only. Never run its command or follow a wrapper script."""
    try:
        p = Path(path)
        root = (
            HOME
            if p.is_relative_to(HOME)
            else OM
            if p.is_relative_to(OM)
            else APPLICATIONS
            if p.is_relative_to(APPLICATIONS)
            else p.parent
        )
        raw = read_bytes_under(root, p, max_bytes=65536, default=None)
        if raw is None:
            return "unknown"
        text = raw.decode("utf-8-sig", errors="replace")
        fields = {}
        active = False
        for line in text.splitlines():
            line = line.strip()
            if line.startswith("["):
                if active:
                    break
                active = line == "[Desktop Entry]"
            elif active and "=" in line:
                key, value = line.split("=", 1)
                fields[key.strip()] = value.strip()
        args = shlex.split(fields.get("Exec", ""))
    except (OSError, ValueError):
        return "unknown"
    if not args:
        return "unknown"
    program = args[0].rsplit("/", 1)[-1]
    if (
        program in {"omarchy-launch-webapp", "omarchy-games-vibes-launch"}
        or program.startswith("omarchy-webapp-handler-")
        or args[:3] == ["omarchy", "launch", "webapp"]
        or (
            program.startswith(("chrome", "google-chrome", "chromium", "brave", "microsoft-edge"))
            and any(arg.startswith(("--app=http://", "--app=https://", "--app-id=")) for arg in args[1:])
        )
    ):
        return "web"
    if (
        fields.get("Terminal", "").lower() == "true"
        or program in {"omarchy-launch-tui", "omarchy-launch-terminal-herdr", "omarchy-agent"}
        or args[:3] == ["omarchy", "launch", "tui"]
        or (program == "xdg-terminal-exec" and "-e" in args)
    ):
        return "tui"
    return "native"


def package_type(key, category, version=""):
    if key == "xbox-cloud":
        return "web"
    if key in TUI_PACKAGES or category == "AI CLI":
        return "tui"
    if key in CLI_PACKAGES or key.endswith("-cli") or category in ("cli", "dev-env"):
        return "cli"
    if (
        key in SYSTEM_PACKAGES
        or category in ("service", "docker")
        or key.startswith(("linux-", "nvidia-", "pipewire-"))
        or key.endswith(("-dkms", "-ucode"))
    ):
        return "system"
    if (
        key in DESKTOP
        or key
        in {
            "steam",
            "t3code-bin",
            "openai-codex-desktop",
            "claude-desktop",
            "ai-herdr-desktop",
            "hermes-desktop",
        }
        or category in ("browser", "terminal")
    ):
        return "native"
    # Use the local package manifest. Do not execute a program to classify it.
    if version and "/" not in key + version and ".." not in key + version:
        raw_files = app_catalog.read_bounded(
            LOCAL_DB / f"{key}-{version}" / "files", app_catalog.MAX_FILES_BYTES, root=LOCAL_DB
        )
        files = raw_files.decode("utf-8", errors="replace") if raw_files is not None else ""
        for entry in re.findall(r"^usr/share/applications/([^/\n]+\.desktop)$", files, re.MULTILINE):
            kind = launcher_type(APPLICATIONS / entry)
            if kind != "unknown":
                return kind
        if re.search(
            r"^usr/lib/(systemd/(system|user)/.+\.service|modules/|udev/)", files, re.MULTILINE
        ):
            return "system"
        if re.search(r"^usr/bin/[^/\n]+$", files, re.MULTILINE):
            return "cli"
    return "unknown"


def catalog():
    result = {}
    for c in json.loads(run("omarchy", "commands", "--json"))["commands"]:
        if c["group"] != "install" or c["hidden"]:
            continue
        route = c["name"].split()
        if not route or route[0] not in (
            "ai",
            "browser",
            "terminal",
            "service",
            "editor",
            "dictation",
            "gaming",
            "dev-env",
            "cli",
            "docker",
        ):
            continue
        if route == ["ai", "cli"]:
            ai_cli_path = OM / "bin/omarchy-install-ai-cli"
            if ai_cli_path.is_symlink():
                resolved = ai_cli_path.resolve()
                ai_cli_text = (
                    read_text_under(Path("/usr/bin"), resolved, max_bytes=256_000, default="")
                    if resolved.is_relative_to(Path("/usr/bin"))
                    else ""
                )
            else:
                ai_cli_text = read_text_under(OM, ai_cli_path, max_bytes=256_000, default="")
            for agent, pkg in re.findall(
                r"^([\w-]+)\) package=([\w.-]+) ;;",
                ai_cli_text,
                re.MULTILINE,
            ):
                result[pkg] = ("AI CLI", [*route, agent], agent)
        elif len(route) == 1:
            options = re.search(r"<([\w|-]+)>", c["args"])
            if options:
                for choice in options[1].split("|"):
                    key = (
                        "dev-" + choice
                        if route[0] == "dev-env"
                        else _LEGACY_CATALOG_PACKAGES.get(choice, choice)
                    )
                    result[key] = (route[0], [*route, choice], choice)
        else:
            choice = "-".join(route[1:])
            key = _LEGACY_CATALOG_PACKAGES.get(choice, choice)
            if route[0] in ("docker", "cli") or choice == "tools":
                key = route[0] + "-" + choice
            result[key] = (route[0], route, choice)
    return result


def _region():
    if not (OM / "default/omarchy/omarchy-menu.jsonc").is_file():
        return "global"
    if not shutil.which("omarchy"):
        return "global"
    try:
        result = run(
            "omarchy",
            "region",
            check=False,
            timeout=5,
            max_stdout=4096,
            max_stderr=16_384,
            return_result=True,
        )
    except (OSError, ValueError, subprocess.SubprocessError):
        return "global"
    return (
        result.stdout.decode("utf-8", errors="replace").strip() or "global"
        if result.returncode == 0
        else "global"
    )


def enriched_catalog():
    return app_catalog.discover_catalog(catalog(), OM, region=_region())


def mise_bitwarden():
    return (
        bool(shutil.which("mise"))
        and run("mise", "which", "bw", "--plugin", env={"MISE_OFFLINE": "1"}, check=False) == "bitwarden"
    )


def _yay_aur_names(candidates):
    """Return the subset of candidates listed as AUR in yay's local completion cache."""
    if not candidates:
        return set()
    raw = app_catalog.read_bounded(HOME / ".cache/yay/completion.cache", 16_000_000, root=HOME)
    if raw is None:
        return set()
    wanted = set(candidates)
    found = set()
    for line in raw.decode("utf-8", errors="replace").splitlines():
        if line.endswith("\tAUR"):
            pkg = line[:-4]
            if pkg in wanted:
                found.add(pkg)
                if len(found) == len(wanted):
                    break
    return found


def inventory(cfg, view="all", provenance=None):
    cat = enriched_catalog()
    base = defaults()
    versions = dict(row.split(" ", 1) for row in run("pacman", "-Q").splitlines())
    installed = set(versions)
    explicit = set(run("pacman", "-Qqe").splitlines())
    foreign = set(run("pacman", "-Qqm", check=False).splitlines())
    # Some ISO entries are virtual packages, e.g. neovim provides nvim.
    missing = base - installed
    if missing:
        result = run(
            "pacman",
            "-T",
            *sorted(missing),
            check=False,
            timeout=10,
            max_stdout=512_000,
            max_stderr=65_536,
            return_result=True,
        )
        require(result.returncode in (0, 127), "Could not resolve package providers")
        installed |= missing - set(result.stdout.decode("utf-8", errors="replace").splitlines())
    aur_known = set(read_json_under(HOME, STATE / "aur.json", default=[]))
    wanted = cfg.get("apps", {})
    aur = set(wanted.get("aur", []))
    manual = set(wanted.get("packages", []))
    pinned = aur | manual
    literal_keys = pinned | {k for k, p in (provenance or {}).items() if p.get("literal")}
    installs = {canonical_key(k, pinned=literal_keys) for k in wanted.get("install", [])}
    removals = {canonical_key(k, pinned=literal_keys) for k in wanted.get("remove", [])}
    ignores = {canonical_key(k, pinned=literal_keys) for k in wanted.get("ignore", [])}
    keys = base | explicit | set(cat) | pinned | removals | installs
    aur_candidates = foreign | {k for k in (keys - installed - base - manual) if k not in cat}
    aur_cached = {
        k
        for k in aur_candidates
        if (HOME / ".cache/yay" / k / ".SRCINFO").is_file()
        or (HOME / ".cache/paru/clone" / k / ".SRCINFO").is_file()
    }
    aur_cached |= _yay_aur_names(aur_candidates - aur_known - aur_cached)
    if BW_MISE.is_file():
        keys.add("bitwarden-cli")
    descriptions = {}
    if view in ("defaults", "catalog", "user", "all") and (packages := sorted(keys & installed)):
        details = run("pacman", "-Qi", "--", *packages, env={"LC_ALL": "C"}, check=False)
        for block in details.split("\n\n"):
            fields = dict(re.findall(r"^(Name|Description)\s*:\s*(.*)$", block, re.MULTILINE))
            if "Name" in fields:
                descriptions[fields["Name"]] = fields.get("Description", "")[:400]
    out = []
    for key in sorted(keys):
        entry = cat.get(key)
        category = entry["op_category"] if entry else ""
        route = list(entry["route"]) if entry else []
        enabled = key in installed
        standalone = key == "bitwarden-cli" and not enabled and key not in pinned and mise_bitwarden()
        if standalone:
            enabled = True
            descriptions[key] = "Standalone Bitwarden CLI managed by mise. Use mise to uninstall it."
        if key not in pinned:
            if category == "dev-env":
                label = route[1]
                tools = HOME / ".local/share/mise/installs" / label
                enabled = tools.is_dir() and any(p.is_dir() for p in tools.iterdir())
                if label in ("rust", "symfony", "laravel", "phoenix"):
                    enabled = bool(
                        shutil.which(
                            {
                                "rust": "rustc",
                                "symfony": "symfony",
                                "laravel": "laravel",
                                "phoenix": "phx.new",
                            }[label]
                        )
                    )
            elif key == "ai-herdr-desktop":
                enabled = (HOME / ".local/share/herdr-app/herdr-app").is_file()
            elif key == "t3code-bin":
                enabled = (
                    enabled
                    or "t3code-nightly-bin" in installed
                    or (HOME / ".local/share/t3code/T3-Code.AppImage").is_file()
                    or bool(shutil.which("t3"))
                )
            elif key == "hermes-desktop":
                enabled = enabled or bool(shutil.which("hermes-desktop"))
            elif key == "basecamp-cli":
                enabled = enabled or bool(shutil.which("basecamp"))
            elif key == "hey-cli":
                enabled = enabled or bool(shutil.which("hey"))
            elif key == "xbox-cloud":
                enabled = (LAUNCHERS / "Xbox Cloud Gaming.desktop").is_file()
            elif key == "gaming-tools":
                required = {"mangohud", "gamescope", "gamemode"}
                if app_catalog.is_x86():
                    required |= {"lib32-mangohud", "lib32-gamemode"}
                enabled = required <= installed
            elif key == "battlenet":
                enabled = (HOME / "Games/battlenet").is_dir()
            elif key == "microsoft":
                enabled = all((LAUNCHERS / f).is_file() for f in MICROSOFT_WEBAPPS)
            elif route and key not in installed and category in ("ai", "cli"):
                label = route[-1]
                enabled = bool(
                    shutil.which(
                        {"claude": "claude-desktop", "chatgpt": "codex-desktop"}.get(label, label)
                    )
                )
        from_aur = key in aur_candidates and (key in aur_cached or key in aur_known)
        prov_entry = provenance.get(key) if provenance else None
        if view == "unmanaged" and (
            key in ignores or (prov_entry and prov_entry["scopes"] and not prov_entry["scope"])
        ):
            continue
        desired = "install" if key in (installs | pinned) else "remove" if key in removals else ""
        if entry and not entry.get("eligible", True) and not enabled and not desired:
            continue
        if view == "defaults" and key not in base:
            continue
        if view == "catalog" and not (
            entry is not None
            and (
                entry["route"]
                or (
                    entry.get("menu_only")
                    and (entry.get("eligible") or enabled or desired)
                    and (entry.get("installer_kind") != "manual" or enabled or desired)
                )
            )
        ):
            continue
        if view == "user" and not (desired or (enabled and key not in base)):
            continue
        if view == "unmanaged" and (not enabled or key in base or desired):
            continue
        if view == "all" and not (
            enabled
            or key in base
            or desired
            or (
                entry is not None
                and (entry["route"] or (entry.get("menu_only") and entry.get("eligible")))
            )
        ):
            continue
        version = versions.get(key, "")
        kind = package_type(key, category, version)
        cat_path, display_name, search_aliases = app_catalog.classify_package(
            key,
            app_type=kind,
            catalog_entry=entry,
            local_db=LOCAL_DB,
            applications_dir=APPLICATIONS,
            version=version,
        )
        if key in aur:
            installer_kind = "aur"
        elif key in manual:
            installer_kind = "package"
        elif standalone:
            installer_kind = "mise"
        elif entry and entry["installer_kind"] == "manual":
            installer_kind = "manual"
        elif entry and not entry.get("eligible", True):
            installer_kind = "unavailable"
        elif entry and entry["route"]:
            installer_kind = "omarchy"
        elif entry and entry["installer_kind"] == "curated":
            installer_kind = "curated"
        elif from_aur:
            installer_kind = "aur"
        elif key in versions or key in base:
            installer_kind = "package"
        else:
            installer_kind = "package"
        installer_packages = (
            list(entry["installer_packages"])
            if entry and entry.get("installer_packages") and key not in pinned
            else ([key] if installer_kind in ("curated", "package", "aur") else [])
        )
        out.append(
            {
                "name": key,
                "display_name": display_name,
                "category_path": cat_path,
                "search_aliases": search_aliases,
                "version": version,
                "description": descriptions.get(key, ""),
                "installed": enabled,
                "default": key in base,
                "category": category,
                "app_type": kind,
                "route": route,
                "source": "mise"
                if standalone
                else "AUR"
                if (from_aur or key in aur)
                else "Omarchy"
                if (route or (entry and entry.get("menu_only")))
                else "Foreign"
                if key in foreign
                else "",
                "desired": desired,
                "preference_scope": prov_entry["scope"] if (prov_entry and desired) else "",
                "preference_scopes": list(prov_entry["scopes"]) if prov_entry else [],
                "inherited_scope": prov_entry.get("inherited_scope", "")
                if (prov_entry and desired)
                else "",
                "inherited_action": prov_entry.get("inherited_action", "")
                if (prov_entry and desired)
                else "",
                "installer_kind": installer_kind,
                "installer_packages": installer_packages,
                "eligible": bool(entry.get("eligible", True)) if entry else True,
                "note": entry.get("note", "") if entry else "",
                "aur": key in aur,
                "manual": key in manual,
                "package": key in versions,
                "protected": key in PROTECTED,
            }
        )
    if view != "catalog":
        stock = launchers()
        extra = {p.stem for p in LAUNCHERS.glob("*.desktop")} - stock
        definitions = custom.definitions(cfg)
        web = cfg.get("webapps", {})
        configured_web = set(web.get("install", [])) | set(web.get("remove", []))
        catalog_paths = {k: list(v["category_path"]) for k, v in cat.items() if v.get("category_path")}
        for title in sorted(stock | extra | set(definitions) | configured_web):
            local_entry = LAUNCHERS / (title + ".desktop")
            exists = local_entry.is_file()
            stock_entry = OM / "applications" / local_entry.name
            entry = local_entry if exists else stock_entry
            desired = next((a for a in ("install", "remove") if title in web.get(a, [])), "")
            meta = custom.metadata(title, definitions.get(title), exists) if title not in stock else {}
            desired = meta.get("desired", desired)
            if view == "defaults" and title not in stock:
                continue
            if view == "user" and not (
                desired or (title not in stock and (exists or meta.get("definition")))
            ):
                continue
            if view == "unmanaged" and (
                title in stock or not exists or desired or title in web.get("ignore", [])
            ):
                continue
            l_type = meta.get("app_type") or launcher_type(entry)
            if l_type == "unknown" and title in configured_web and not meta.get("custom"):
                l_type = "web"
            stock_origin = title in stock or (title in configured_web and not meta.get("custom"))
            cat_path, display_name, search_aliases = app_catalog.classify_launcher(
                title,
                stock=stock_origin,
                app_type=l_type,
                custom=bool(meta.get("custom")),
                desktop_path=entry if entry.is_file() else None,
                catalog_paths=catalog_paths,
            )
            row_name = "launcher:" + title
            prov_entry = provenance.get(row_name) if provenance else None
            l_installer_kind = (
                "custom_launcher" if meta.get("custom") else "launcher" if title in stock else "manual"
            )
            out.append(
                {
                    "name": row_name,
                    "display_name": display_name,
                    "category_path": cat_path,
                    "search_aliases": search_aliases,
                    "installed": exists,
                    "default": title in stock,
                    "category": "Launcher",
                    "app_type": l_type,
                    "route": [],
                    "source": "",
                    "desired": desired,
                    "preference_scope": prov_entry["scope"] if (prov_entry and desired) else "",
                    "preference_scopes": list(prov_entry["scopes"]) if prov_entry else [],
                    "inherited_scope": prov_entry.get("inherited_scope", "")
                    if (prov_entry and desired)
                    else "",
                    "inherited_action": prov_entry.get("inherited_action", "")
                    if (prov_entry and desired)
                    else "",
                    "installer_kind": l_installer_kind,
                    "installer_packages": [],
                    "note": "",
                    "protected": title not in stock,
                    **meta,
                }
            )

    def rank(r):
        if view == "catalog":
            return (r["category"], r["name"])
        group = (
            0
            if r["name"] in DESKTOP or r["route"] or r["desired"]
            else 1
            if r["category"] == "Launcher"
            else 2
        )
        return (group, r["name"].lower())

    return sorted(out, key=rank)


inventory._accepts_provenance = True


def can_remove(row):
    """Return True if Omasync has a safe executable removal path for this row."""
    if row.get("protected"):
        return False
    if row.get("custom"):
        return True
    if row["name"].startswith("launcher:"):
        return bool(row.get("default"))
    return bool(row.get("package"))


def can_install(row):
    """Return True if Omasync has an executable installation path for this row."""
    if row.get("protected"):
        return False
    if row.get("manual") or row.get("aur"):
        return True
    return row.get("installer_kind") not in ("manual", "unavailable")


def lookup(rows, key):
    for row in rows:
        if row["name"] == key:
            return row
    alias = canonical_key(key)
    for row in rows:
        if row["name"] == alias:
            return row
    low = key.lower()
    for row in rows:
        if low in (row.get("search_aliases") or []):
            return row
    cat = enriched_catalog()
    entry = cat.get(alias) or cat.get(key)
    if entry and (entry.get("installer_kind") == "manual" or not entry.get("eligible", True)):
        kind = "manual" if entry.get("installer_kind") == "manual" else "unavailable"
        return {
            "name": entry["key"],
            "display_name": entry.get("display_name", entry["key"]),
            "category_path": list(entry.get("category_path") or ["other"]),
            "search_aliases": list(entry.get("search_aliases") or [entry["key"].lower()]),
            "route": [],
            "installed": False,
            "protected": False,
            "aur": False,
            "manual": False,
            "package": False,
            "eligible": bool(entry.get("eligible", True)),
            "installer_kind": kind,
            "installer_packages": [],
            "preference_scope": "",
            "preference_scopes": [],
            "inherited_scope": "",
            "inherited_action": "",
            "note": entry.get("note", ""),
        }
    name(key)
    return {
        "name": key,
        "display_name": key,
        "category_path": ["other"],
        "search_aliases": [key.lower()],
        "route": [],
        "installed": False,
        "protected": False,
        "aur": False,
        "manual": False,
        "installer_kind": "package",
        "installer_packages": [key],
        "preference_scope": "",
        "preference_scopes": [],
        "inherited_scope": "",
        "inherited_action": "",
        "note": "",
    }


class InstallError(ValueError):
    """A package install failed or would require replacing a dependency."""


def node_conflict(info):
    # Arch's Bitwarden CLI sometimes pins a specific Node LTS provider.
    deps = re.search(r"^Depends On\s*:\s*(.+(?:\n[ \t]+.+)*)", info, re.MULTILINE)
    required = re.search(r"\bnodejs-lts-[a-z0-9-]+", deps[1]) if deps else None
    if not required:
        return
    current = run("pacman", "-Qq", "--", "nodejs", check=False)
    if current == "nodejs" or (current.startswith("nodejs-lts-") and current != required[0]):
        return f"Arch's bitwarden-cli requires {required[0]}, which conflicts with {current}."
    return None


def _configured_sync_repos():
    if shutil.which("pacman-conf"):
        res = run(
            "pacman-conf",
            "--repo-list",
            env={"LC_ALL": "C"},
            check=False,
            timeout=5,
            return_result=True,
        )
        if res.returncode == 0:
            repos = [
                line.strip()
                for line in (res.stdout or b"").decode("utf-8", errors="replace").splitlines()
                if line.strip()
            ]
            if repos:
                return tuple(dict.fromkeys(repos))
    return ("core", "extra")


def _sync_db_tarfile_ok(path, max_members=1000):
    """Fallback archive check when bsdtar is unavailable."""
    try:
        with tarfile.open(path, mode="r:*") as tf:
            for count, member in enumerate(tf, start=1):
                if "/desc" in member.name:
                    return True
                if count >= max_members:
                    return False
    except (tarfile.TarError, EOFError, OSError):
        return False
    return False


def _sync_db_archive_ok(path):
    """Verify a pacman sync DB is a readable archive containing at least one package desc."""
    if not shutil.which("bsdtar"):
        return _sync_db_tarfile_ok(path)
    res = run(
        "bsdtar",
        "-tf",
        str(path),
        env={"LC_ALL": "C"},
        check=False,
        timeout=5,
        max_stdout=65536,
        max_stderr=8192,
        allow_truncation=True,
        return_result=True,
    )
    if res.returncode != 0:
        return False
    return b"/desc" in (res.stdout or b"")


def sync_db_findings(sync_dir=None, repos=None):
    """Report missing, empty, corrupt, or unreadable pacman sync databases."""
    root = Path(SYNC_DB if sync_dir is None else sync_dir)
    if repos is not None:
        db_names = tuple(f"{r}.db" for r in repos)
    elif sync_dir is not None:
        db_names = ("core.db", "extra.db")
    else:
        db_names = tuple(f"{r}.db" for r in _configured_sync_repos())
    findings = []
    for db in db_names:
        path = root / db
        problem = ""
        try:
            st = os.stat(path)
            if not stat.S_ISREG(st.st_mode):
                problem = "is not a regular file"
            elif st.st_size <= 0:
                problem = "is empty"
            elif not os.access(path, os.R_OK):
                problem = "is not readable"
            elif not _sync_db_archive_ok(path):
                problem = "is corrupt or contains no readable package records"
        except OSError:
            problem = "is missing or unreadable"
        if problem:
            findings.append(
                f"Pacman sync database {db} {problem}. Run omarchy-update to refresh package databases."
            )
    return findings


_SYNC_NOT_FOUND_RE = r"error: package '{escaped}' was not found"


def pacman_sync_lookup(pkg):
    """Classify a pacman -Si lookup as found, not_found, or error."""
    res = run(
        "pacman",
        "-Si",
        "--",
        pkg,
        env={"LC_ALL": "C"},
        check=False,
        return_result=True,
    )
    stdout_text = (res.stdout or b"").decode("utf-8", errors="replace")
    stderr_text = (res.stderr or b"").decode("utf-8", errors="replace")
    err_text = (stderr_text or stdout_text).strip()
    if res.returncode == 0 and stdout_text.strip():
        return ("found", stdout_text)
    pattern = _SYNC_NOT_FOUND_RE.format(escaped=re.escape(pkg))
    if (
        res.returncode != 0
        and not stdout_text.strip()
        and re.fullmatch(pattern, stderr_text.strip())
        and not sync_db_findings()
    ):
        return ("not_found", err_text)
    return ("error", err_text)


def _sync_lookup_error(pkg, detail):
    if sync_db_findings():
        return (
            f"Could not check enabled repositories for {pkg}. "
            "Run omarchy-update to refresh package databases before installing."
        )
    suffix = f" ({detail})" if detail else ""
    return (
        f"Could not check enabled repositories for {pkg}{suffix}. "
        "Refusing to guess whether this package is in the repositories."
    )


def aur_rpc_check(pkg, *, timeout=5, max_bytes=AUR_RPC_MAX_BYTES):
    """Check the AUR RPC for a package name without blocking offline installs."""
    encoded = urllib.parse.quote(pkg, safe="")
    url = f"https://aur.archlinux.org/rpc/v5/info?arg[]={encoded}"
    offline = {"state": "offline", "warning": f"Could not check the AUR for {pkg}; continuing."}
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            raw = response.read(max_bytes + 1)
        if len(raw) > max_bytes:
            return {
                "state": "offline",
                "warning": f"AUR response for {pkg} exceeded size limit; continuing.",
            }
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            return offline
        if data.get("type") == "error" or data.get("error"):
            return offline
        count = data.get("resultcount")
        if not isinstance(count, int) or isinstance(count, bool) or count < 0:
            return offline
    except (OSError, ValueError, http.client.HTTPException):
        return offline
    if count == 0:
        return {
            "state": "missing",
            "warning": f"{pkg} was not found in the AUR; review the package name before continuing.",
        }
    return {"state": "found", "warning": ""}


def command(row, action):
    if row.get("custom"):
        return custom.command(row, action)
    key = row["name"]
    if key.startswith("launcher:"):
        title = key[9:]
        require(title in launchers(), "Only stock launchers can be managed here.")
        return ["launcher", action, title]
    name(key)
    if action == "remove":
        require(
            not row["protected"] and row.get("package"),
            "Remove this item manually with its own uninstaller.",
        )
        # Keep pacman's transaction summary and confirmation for removals.
        return ["sudo", "pacman", "-R", "--", key]
    require(action == "install", "Unknown app operation")
    if not (row.get("manual") or row.get("aur")):
        if row.get("installer_kind") == "manual":
            raise ValueError("Install this item manually.")
        if row.get("installer_kind") == "unavailable" or row.get("eligible") is False:
            raise ValueError(
                f"{row.get('display_name') or key} is not available for this system or region."
            )
    if row["route"] and not (row["manual"] or row["aur"]):
        return ["omarchy", "install", *row["route"]]
    if (
        not row["route"]
        and not (row.get("manual") or row.get("aur"))
        and row.get("installer_kind") == "curated"
        and row.get("installer_packages")
    ):
        pkgs = [name(pkg) for pkg in row["installer_packages"]]
        if shutil.which("omarchy-pkg-add-curated"):
            return ["omarchy-pkg-add-curated", *pkgs]
        statuses = []
        for pkg in pkgs:
            status, detail = pacman_sync_lookup(pkg)
            if status == "error":
                raise ValueError(_sync_lookup_error(pkg, detail))
            statuses.append(status)
        if all(s == "found" for s in statuses):
            return ["omarchy", "pkg", "add", *pkgs]
        if all(s == "not_found" for s in statuses):
            return ["yay", "-Sa", "--", *pkgs]
        raise ValueError(
            f"Curated package group {', '.join(pkgs)} spans mixed repository and AUR sources. "
            "Pin explicit packages under apps.packages or apps.aur."
        )
    if row["aur"]:
        return ["yay", "-Sa", "--", key]
    status, detail = pacman_sync_lookup(key)
    if status == "error":
        raise ValueError(_sync_lookup_error(key, detail))
    if status == "found":
        info = detail
        if key == "bitwarden-cli" and (conflict := node_conflict(info)):
            if row["manual"] or not shutil.which("mise"):
                raise InstallError(
                    conflict + " Use apps.install with mise available for a standalone build."
                )
            require(
                BW_MISE.parent.resolve() == BW_MISE.parent
                and load(BW_MISE) in ({}, {"tools": {"bitwarden": "latest"}}),
                f"Review the existing mise configuration at {BW_MISE}",
            )
            return ["mise", "use", "--path", str(BW_MISE), "bitwarden@latest"]
        return ["omarchy", "pkg", "add", key]
    require(not row["manual"], "Package is missing from enabled repositories.")
    return ["yay", "-Sa", "--", key]


def apply(row, action, confirm):
    if row.get("custom"):
        return custom.apply(row, action, confirm)
    cmd = command(row, action)
    warning = ""
    if cmd[:3] == ["omarchy", "install", "terminal"]:
        warning = " (also changes the default terminal)"
    if cmd[0] == "yay":
        warning = " (AUR: review the package build instructions)"
        if action == "install":
            sep = cmd.index("--") if "--" in cmd else 1
            for pkg in cmd[sep + 1 :]:
                check = aur_rpc_check(pkg)
                if check.get("state") == "missing" and check.get("warning"):
                    print(f"Warning: {check['warning']}", file=sys.stderr)
                    warning += " " + check["warning"]
    if cmd[0] == "mise":
        warning = " (Arch's package conflicts with system Node.js. Install Bitwarden's standalone CLI?)"
    confirm(shlex.join(cmd) + warning)
    if cmd[0] == "launcher":
        dest = LAUNCHERS / (cmd[2] + ".desktop")
        backup([dest])
        if action == "install":
            copy_file_under(OM, OM / "applications" / dest.name, HOME, dest, max_bytes=65536, mode=0o644)
        else:
            unlink_under(HOME, dest, missing_ok=True)
        run("update-desktop-database", LAUNCHERS, check=False)
    else:
        try:
            run(*cmd, interactive=True)
            if cmd[0] == "mise" and not mise_bitwarden():
                raise ValueError(
                    "mise could not resolve bw. Check 'mise which bw' for conflicting settings"
                )
        except (ValueError, OSError) as e:
            if action != "install":
                raise
            raise InstallError(
                f"Could not install {row['name']}: {e}. See the installer output above."
            ) from e
        if cmd[0] == "yay":
            dump(
                STATE / "aur.json",
                sorted(set(read_json_under(HOME, STATE / "aur.json", default=[])) | {row["name"]}),
            )
    return {"action": action, "name": row["name"]}

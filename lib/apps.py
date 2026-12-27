"""Discover the platform's defaults and supported installer routes at runtime."""

import json
import re
import shlex
import shutil
import subprocess
from pathlib import Path

import launchers as custom
from common import (
    BW_MISE,
    HOME,
    OM,
    STATE,
    backup,
    dump,
    load,
    name,
    read,
    require,
    run,
)

LAUNCHERS = HOME / ".local/share/applications"
LOCAL_DB = Path("/var/lib/pacman/local")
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
    "gaming-tools": "mangohud",
    "battlenet": "umu-launcher",
}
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
        if not path.is_file():
            return "unknown"
        with path.open("rb") as f:
            text = f.read(65536).decode("utf-8-sig", errors="replace")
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
        or key in {"steam", "t3code-bin", "openai-codex-desktop", "claude-desktop"}
        or category in ("browser", "terminal")
    ):
        return "native"
    # Use the local package manifest. Do not execute a program to classify it.
    if version and "/" not in key + version:
        files = read(LOCAL_DB / f"{key}-{version}" / "files")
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
            for agent, pkg in re.findall(
                r"^([\w-]+)\) package=([\w.-]+) ;;",
                read(OM / "bin/omarchy-install-ai-cli"),
                re.MULTILINE,
            ):
                result[pkg] = ("AI CLI", [*route, agent], agent)
        elif len(route) == 1:
            options = re.search(r"<([\w|-]+)>", c["args"])
            if options:
                for choice in options[1].split("|"):
                    key = "dev-" + choice if route[0] == "dev-env" else PACKAGES.get(choice, choice)
                    result[key] = (route[0], [*route, choice], choice)
        else:
            choice = "-".join(route[1:])
            key = PACKAGES.get(choice, choice)
            if route[0] in ("docker", "cli") or choice == "tools":
                key = route[0] + "-" + choice
            result[key] = (route[0], route, choice)
    return result


def mise_bitwarden():
    return (
        bool(shutil.which("mise"))
        and run("mise", "which", "bw", "--plugin", env={"MISE_OFFLINE": "1"}, check=False) == "bitwarden"
    )


def inventory(cfg, view="all"):
    cat = catalog()
    base = defaults()
    versions = dict(row.split(" ", 1) for row in run("pacman", "-Q").splitlines())
    installed = set(versions)
    explicit = set(run("pacman", "-Qqe").splitlines())
    foreign = set(run("pacman", "-Qqm", check=False).splitlines())
    # Some ISO entries are virtual packages, e.g. neovim provides nvim.
    missing = base - installed
    if missing:
        result = subprocess.run(
            ["pacman", "-T", *sorted(missing)], check=False, capture_output=True, text=True, timeout=10
        )
        require(result.returncode in (0, 127), "Could not resolve package providers")
        installed |= missing - set(result.stdout.splitlines())
    aur_known = set(json.loads(read(STATE / "aur.json", "[]")))
    wanted = cfg.get("apps", {})
    installs = set(wanted.get("install", []))
    removals = set(wanted.get("remove", []))
    aur = set(wanted.get("aur", []))
    manual = set(wanted.get("packages", []))
    pinned = aur | manual
    keys = base | explicit | set(cat) | pinned | removals | installs
    if BW_MISE.is_file():
        keys.add("bitwarden-cli")
    keys = {
        PACKAGES.get(k, k) if k not in pinned and k not in base and k not in explicit else k
        for k in keys
    }
    descriptions = {}
    if view in ("defaults", "catalog", "user", "all") and (packages := sorted(keys & installed)):
        details = run("pacman", "-Qi", "--", *packages, env={"LC_ALL": "C"}, check=False)
        for block in details.split("\n\n"):
            fields = dict(re.findall(r"^(Name|Description)\s*:\s*(.*)$", block, re.MULTILINE))
            if "Name" in fields:
                descriptions[fields["Name"]] = fields.get("Description", "")[:400]
    out = []
    for key in sorted(keys):
        category, route, label = cat.get(key, ("", [], key))
        aliases = {key, label} if route and category not in ("AI CLI", "dev-env", "cli") else {key}
        enabled = key in installed
        standalone = key == "bitwarden-cli" and not enabled and key not in pinned and mise_bitwarden()
        if standalone:
            enabled = True
            descriptions[key] = "Standalone Bitwarden CLI managed by mise. Use mise to uninstall it."
        if category == "dev-env":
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
        elif route and key not in installed and category in ("ai", "cli"):
            enabled = bool(
                shutil.which(
                    {"t3-code": "t3", "claude": "claude-desktop", "chatgpt": "codex-desktop"}.get(
                        label, label
                    )
                )
            )
        from_aur = key in foreign and (
            (HOME / ".cache/yay" / key / ".SRCINFO").is_file() or key in aur_known
        )
        if view == "unmanaged" and aliases & set(wanted.get("ignore", [])):
            continue
        desired = "install" if aliases & (installs | pinned) else "remove" if aliases & removals else ""
        if view == "defaults" and key not in base:
            continue
        if view == "catalog" and not route:
            continue
        if view == "user" and (not enabled or key in base):
            continue
        if view == "unmanaged" and (not enabled or key in base or desired):
            continue
        if view == "all" and not (enabled or route or key in base or desired):
            continue
        out.append(
            {
                "name": key,
                "version": versions.get(key, ""),
                "description": descriptions.get(key, ""),
                "installed": enabled,
                "default": key in base,
                "category": category,
                "app_type": package_type(key, category, versions.get(key, "")),
                "route": route,
                "source": "mise"
                if standalone
                else "AUR"
                if from_aur
                else "Omarchy"
                if route
                else "Foreign"
                if key in foreign
                else "",
                "desired": desired,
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
        for title in sorted(stock | extra | set(definitions)):
            local_entry = LAUNCHERS / (title + ".desktop")
            exists = local_entry.is_file()
            entry = local_entry if exists else OM / "applications" / local_entry.name
            if view == "defaults" and title not in stock:
                continue
            if view in ("user", "unmanaged") and title in stock:
                continue
            web = cfg.get("webapps", {})
            desired = next((a for a in ("install", "remove") if title in web.get(a, [])), "")
            meta = custom.metadata(title, definitions.get(title), exists) if title not in stock else {}
            desired = meta.get("desired", desired)
            if view == "unmanaged" and (desired or title in web.get("ignore", [])):
                continue
            out.append(
                {
                    "name": "launcher:" + title,
                    "installed": exists,
                    "default": title in stock,
                    "category": "Launcher",
                    "app_type": launcher_type(entry),
                    "route": [],
                    "source": "",
                    "desired": desired,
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


def lookup(rows, key):
    for row in rows:
        if row["name"] == key:
            return row
    alias = PACKAGES.get(key, key)
    for row in rows:
        if row["name"] == alias:
            return row
    name(key)
    return {
        "name": key,
        "route": [],
        "installed": False,
        "protected": False,
        "aur": False,
        "manual": False,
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
    if row["route"] and not (row["manual"] or row["aur"]):
        return ["omarchy", "install", *row["route"]]
    if not row["aur"] and (info := run("pacman", "-Si", "--", key, env={"LC_ALL": "C"}, check=False)):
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
    if cmd[0] == "mise":
        warning = " (Arch's package conflicts with system Node.js. Install Bitwarden's standalone CLI?)"
    confirm(shlex.join(cmd) + warning)
    if cmd[0] == "launcher":
        dest = LAUNCHERS / (cmd[2] + ".desktop")
        require(not dest.is_symlink(), "Refusing to modify a symlink.")
        backup([dest])
        if action == "install":
            LAUNCHERS.mkdir(parents=True, exist_ok=True)
            shutil.copy2(OM / "applications" / dest.name, dest)
        else:
            dest.unlink(missing_ok=True)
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
                sorted(set(json.loads(read(STATE / "aur.json", "[]"))) | {row["name"]}),
            )
    return {"action": action, "name": row["name"]}

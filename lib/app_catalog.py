"""Pure-data app catalog discovery, taxonomy, and safe JSONC parsing."""

import json
import os
import platform
import re
import shlex
from pathlib import Path

from common import HOME, OM, read_bytes_under

MAX_JSONC_BYTES = 2_000_000
MAX_DESKTOP_BYTES = 65_536
MAX_FILES_BYTES = 512_000
MAX_LABEL_LEN = 80

TOP_ORDER = (
    "desktop",
    "web",
    "browser",
    "service",
    "editor",
    "terminal",
    "ai",
    "dictation",
    "development",
    "cli",
    "tui",
    "gaming",
    "system",
    "other",
)

SUB_ORDER = {
    "web": ("builtin", "custom"),
    "ai": ("desktop", "cli"),
    "system": ("core", "fonts", "libraries", "launchers"),
}

DISPLAY_OVERRIDES = {
    "cursor-bin": "Cursor",
    "grok-cli": "Grok Build",
    "bitwarden": "Bitwarden",
    "bitwarden-cli": "Bitwarden CLI",
    "visual-studio-code-bin": "VSCode",
    "nordvpn-bin": "NordVPN",
    "tailscale": "Tailscale",
    "1password": "1Password",
    "dropbox": "Dropbox",
    "signal-desktop": "Signal",
    "slack-desktop": "Slack",
    "notion-desktop": "Notion",
    "once-bin": "ONCE",
    "sunshine": "Sunshine",
    "microsoft": "Microsoft 365",
    "dingtalk-bin": "DingTalk",
    "wechat-bin": "WeChat",
    "google-chrome": "Chrome",
    "chromium": "Chromium",
    "brave-bin": "Brave",
    "brave-origin-bin": "Brave Origin",
    "microsoft-edge-stable-bin": "Edge",
    "firefox": "Firefox",
    "zen-browser-bin": "Zen",
    "ladybird-bin": "Ladybird",
    "alacritty": "Alacritty",
    "foot": "Foot",
    "ghostty": "Ghostty",
    "kitty": "Kitty",
    "zed": "Zed",
    "helix": "Helix",
    "vim": "Vim",
    "omarchy-emacs": "Emacs",
    "sublime-text-4": "Sublime Text",
    "nvim": "Neovim",
    "neovim": "Neovim",
    "plain": "Plain",
    "superwhisper-bin": "Superwhisper",
    "voxtype-bin": "Voxtype",
    "hex-bin": "Hex",
    "ai-herdr-desktop": "Herdr Desktop",
    "hermes-desktop": "Hermes Desktop",
    "openai-codex-desktop": "ChatGPT Desktop",
    "claude-desktop": "Claude Desktop",
    "t3code-bin": "T3 Code",
    "lmstudio-bin": "LM Studio",
    "opencode-desktop": "OpenCode Desktop",
    "amp-desktop-bin": "Amp Desktop",
    "antigravity": "Antigravity Desktop",
    "grok-bot": "Grok Bot",
    "openclaw": "OpenClaw",
    "perplexity": "Perplexity",
    "claude-code": "Claude Code",
    "openai-codex": "Codex",
    "opencode": "OpenCode",
    "amp-cli": "Amp",
    "antigravity-cli": "Antigravity",
    "github-copilot-cli": "GitHub Copilot",
    "crush-bin": "Crush",
    "cursor-cli": "Cursor CLI",
    "deepseek-dsh": "DeepSeek Harness",
    "devin-cli": "Devin",
    "freebuff": "Freebuff",
    "kilocode-cli": "Kilo",
    "kimi-code": "Kimi Code",
    "minimax-code": "MiniMax Code",
    "muse-code": "Muse Code",
    "oh-my-pi": "Oh My Pi",
    "openrouter-ori": "Ori",
    "qwen-code": "Qwen Code",
    "ollama": "Ollama",
    "ollama-cuda": "Ollama",
    "ollama-rocm": "Ollama",
    "ollama-vulkan": "Ollama",
    "basecamp-cli": "Basecamp CLI",
    "hey-cli": "HEY CLI",
    "cloudflare-cli": "Cloudflare CLI",
    "github-cli": "GitHub CLI",
    "hunk": "Hunk",
    "docker-dbs": "Docker DB",
    "gaming-tools": "Gaming Tools",
    "gpu-lib32": "32-bit GPU Libraries",
    "geforce-now": "NVIDIA GeForce NOW",
    "xbox-cloud": "Xbox Cloud Gaming",
    "xpadneo-dkms": "Xbox Controllers",
    "battlenet": "Battle.net",
    "epic-games-launcher-bin": "Epic Games",
    "heroic-games-launcher-bin": "Heroic Launcher",
    "minecraft-launcher": "Minecraft",
    "moonlight-qt": "Moonlight",
    "retroarch": "RetroArch",
    "steam": "Steam",
    "lutris": "Lutris",
    "dev-ruby": "Ruby on Rails",
    "dev-node": "Node.js",
    "dev-bun": "Bun",
    "dev-deno": "Deno",
    "dev-go": "Go",
    "dev-python": "Python",
    "dev-php": "PHP",
    "dev-laravel": "Laravel",
    "dev-symfony": "Symfony",
    "dev-elixir": "Elixir",
    "dev-phoenix": "Phoenix",
    "dev-zig": "Zig",
    "dev-rust": "Rust",
    "dev-java": "Java",
    "dev-dotnet": ".NET",
    "dev-ocaml": "OCaml",
    "dev-clojure": "Clojure",
    "dev-scala": "Scala",
    "obsidian": "Obsidian",
    "libreoffice-fresh": "LibreOffice",
    "localsend": "LocalSend",
    "folio": "Folio",
    "omacalc": "Omacalc",
    "omacut": "Omacut",
    "omasnap": "Omasnap",
    "omaview": "Omaview",
    "omawrite": "Omawrite",
    "pinta": "Pinta",
    "aether": "Aether",
    "fantasi": "Fantasi",
    "flowtunes": "Flowtunes",
    "gliff": "Gliff",
    "hype": "Hype",
    "monologue": "Monologue",
    "papers": "Papers",
    "signed": "Signed",
    "gnome-disk-utility": "Disks",
    "sqlitebrowser": "DB Browser for SQLite",
}

_WRAPPER = "omarchy-launch-floating-terminal-with-presentation"
_PKG_RE = re.compile(r"^[a-z0-9][a-z0-9+._-]*$")
_ARG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
_SHELL_META_RE = re.compile(r"[`|;><&\n\r=]|\$\(")
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]+")
_WS_RE = re.compile(r"\s+")

_IGNORED_MENU_IDS = frozenset(
    {
        "install.package",
        "install.aur",
        "install.webapp",
        "install.tui",
        "install.preinstalls",
        "install.windows",
        "install.gaming.vibes",
        "install.gaming.retro-launcher",
    }
)

_OLLAMA_PACKAGES = frozenset({"ollama", "ollama-cuda", "ollama-rocm", "ollama-vulkan"})

_ROUTE_KEYS = {
    ("service", "1password"): "1password",
    ("service", "dropbox"): "dropbox",
    ("service", "microsoft"): "microsoft",
    ("service", "nordvpn"): "nordvpn-bin",
    ("service", "once"): "once-bin",
    ("service", "signal"): "signal-desktop",
    ("service", "sunshine"): "sunshine",
    ("service", "tailscale"): "tailscale",
    ("browser", "chromium"): "chromium",
    ("browser", "chrome"): "google-chrome",
    ("browser", "edge"): "microsoft-edge-stable-bin",
    ("browser", "brave"): "brave-bin",
    ("browser", "brave-origin"): "brave-origin-bin",
    ("browser", "firefox"): "firefox",
    ("browser", "zen"): "zen-browser-bin",
    ("browser", "ladybird"): "ladybird-bin",
    ("editor", "vscode"): "visual-studio-code-bin",
    ("editor", "zed"): "zed",
    ("editor", "helix"): "helix",
    ("editor", "emacs"): "omarchy-emacs",
    ("terminal", "alacritty"): "alacritty",
    ("terminal", "foot"): "foot",
    ("terminal", "ghostty"): "ghostty",
    ("terminal", "kitty"): "kitty",
    ("dictation", "hex"): "hex-bin",
    ("dictation", "superwhisper"): "superwhisper-bin",
    ("dictation", "voxtype"): "voxtype-bin",
    ("ai", "chatgpt"): "openai-codex-desktop",
    ("ai", "claude"): "claude-desktop",
    ("ai", "herdr"): "ai-herdr-desktop",
    ("ai", "hermes"): "hermes-desktop",
    ("ai", "openclaw"): "openclaw",
    ("ai", "t3", "code"): "t3code-bin",
    ("cli", "basecamp"): "basecamp-cli",
    ("cli", "hey"): "hey-cli",
    ("docker", "dbs"): "docker-dbs",
    ("gaming", "steam"): "steam",
    ("gaming", "epic"): "epic-games-launcher-bin",
    ("gaming", "retroarch"): "retroarch",
    ("gaming", "geforce-now"): "geforce-now",
    ("gaming", "xbox-cloud"): "xbox-cloud",
    ("gaming", "xbox-controllers"): "xpadneo-dkms",
    ("gaming", "battlenet"): "battlenet",
    ("gaming", "lutris"): "lutris",
    ("gaming", "heroic"): "heroic-games-launcher-bin",
    ("gaming", "tools"): "gaming-tools",
    ("gaming", "gpu-lib32"): "gpu-lib32",
}

_STOCK_INTERNAL_LAUNCHERS = frozenset(
    {
        "foot",
        "omarchy-browser",
        "omarchy-launch-editor",
        "omarchy-terminal",
    }
)

_CURATED_CATEGORIES: dict[str, tuple[str, ...]] = {
    # Bundled desktop apps
    "aether": ("desktop",),
    "fantasi": ("desktop",),
    "flowtunes": ("desktop",),
    "folio": ("desktop",),
    "gliff": ("desktop",),
    "gnome-disk-utility": ("desktop",),
    "hype": ("desktop",),
    "libreoffice-fresh": ("desktop",),
    "localsend": ("desktop",),
    "monologue": ("desktop",),
    "obsidian": ("desktop",),
    "omacalc": ("desktop",),
    "omacut": ("desktop",),
    "omasnap": ("desktop",),
    "omaview": ("desktop",),
    "omawrite": ("desktop",),
    "papers": ("desktop",),
    "pinta": ("desktop",),
    "signed": ("desktop",),
    "sqlitebrowser": ("desktop",),
    # Browsers, terminals, editors, dictation
    "google-chrome": ("browser",),
    "foot": ("terminal",),
    "nvim": ("editor",),
    "neovim": ("editor",),
    "plain": ("editor",),
    "vi": ("editor",),
    "superwhisper-bin": ("dictation",),
    # AI CLI
    "codex": ("ai", "cli"),
    "ollama": ("ai", "cli"),
    "ollama-cuda": ("ai", "cli"),
    "ollama-rocm": ("ai", "cli"),
    "ollama-vulkan": ("ai", "cli"),
    "opencode": ("ai", "cli"),
    "pi-coding-agent": ("ai", "cli"),
    # Development tools
    "autoconf": ("development",),
    "automake": ("development",),
    "cargo": ("development",),
    "clang": ("development",),
    "cmake": ("development",),
    "docker": ("development",),
    "docker-buildx": ("development",),
    "docker-compose": ("development",),
    "gcc": ("development",),
    "gdb": ("development",),
    "go": ("development",),
    "lldb": ("development",),
    "llvm": ("development",),
    "luarocks": ("development",),
    "make": ("development",),
    "meson": ("development",),
    "mise": ("development",),
    "mise-bin": ("development",),
    "ninja": ("development",),
    "nodejs": ("development",),
    "npm": ("development",),
    "pkgconf": ("development",),
    "playwright-cli": ("development",),
    "podman": ("development",),
    "ruby": ("development",),
    "rust": ("development",),
    "tree-sitter-cli": ("development",),
    "uv": ("development",),
    # TUI apps
    "btop": ("tui",),
    "caligula": ("tui",),
    "cliamp": ("tui",),
    "disktree-bin": ("tui",),
    "herdr": ("tui",),
    "htop": ("tui",),
    "lazydocker": ("tui",),
    "lazygit": ("tui",),
    "tmux": ("tui",),
    "yazi": ("tui",),
    # CLI utilities
    "bat": ("cli",),
    "bitwarden-cli": ("cli",),
    "eza": ("cli",),
    "fastfetch": ("cli",),
    "fd": ("cli",),
    "ffmpeg": ("cli",),
    "ffmpegthumbnailer": ("cli",),
    "fzf": ("cli",),
    "git": ("cli",),
    "github-cli": ("cli",),
    "gum": ("cli",),
    "imagemagick": ("cli",),
    "jq": ("cli",),
    "less": ("cli",),
    "qrencode": ("cli",),
    "ripgrep": ("cli",),
    "starship": ("cli",),
    "tesseract": ("cli",),
    "tldr": ("cli",),
    "tobi-try": ("cli",),
    "ttfx": ("cli",),
    "unzip": ("cli",),
    "usage": ("cli",),
    "whois": ("cli",),
    "yt-dlp": ("cli",),
    "zbar": ("cli",),
    "zoxide": ("cli",),
    # Fonts & themes
    "adwaita-cursors": ("system", "fonts"),
    "gnome-themes-extra": ("system", "fonts"),
    "maplemono-nf-cn-basic": ("system", "fonts"),
    "noto-fonts": ("system", "fonts"),
    "noto-fonts-cjk-vf": ("system", "fonts"),
    "noto-fonts-emoji": ("system", "fonts"),
    "omarchy-themes-intros": ("system", "fonts"),
    "omarchy-themes-loops": ("system", "fonts"),
    "terminus-font": ("system", "fonts"),
    "ttf-jetbrains-mono-nerd-basic": ("system", "fonts"),
    "woff2-font-awesome": ("system", "fonts"),
    # Libraries & runtimes
    "dotnet-runtime": ("system", "libraries"),
    "libsecret": ("system", "libraries"),
    "libvips": ("system", "libraries"),
    "libyaml": ("system", "libraries"),
    "lua51": ("system", "libraries"),
    "mariadb-libs": ("system", "libraries"),
    "postgresql-libs": ("system", "libraries"),
    "python-gobject": ("system", "libraries"),
    "python-poetry-core": ("system", "libraries"),
    "qt6-base": ("system", "libraries"),
    "qt6-declarative": ("system", "libraries"),
    "qt6-imageformats": ("system", "libraries"),
    "qt6-multimedia": ("system", "libraries"),
    "qt6-svg": ("system", "libraries"),
    "qt6-wayland": ("system", "libraries"),
    "qtengine": ("system", "libraries"),
    "tesseract-data-eng": ("system", "libraries"),
    "wlroots0.20": ("system", "libraries"),
    "xdg-desktop-portal-gtk": ("system", "libraries"),
    "xdg-desktop-portal-hyprland": ("system", "libraries"),
    # Core OS plumbing
    "alsa-utils": ("system", "core"),
    "asdcontrol": ("system", "core"),
    "avahi": ("system", "core"),
    "base-devel": ("system", "core"),
    "bash-completion": ("system", "core"),
    "bluez": ("system", "core"),
    "bluez-tools": ("system", "core"),
    "bluez-utils": ("system", "core"),
    "bolt": ("system", "core"),
    "brightnessctl": ("system", "core"),
    "crun": ("system", "core"),
    "cups": ("system", "core"),
    "cups-filters": ("system", "core"),
    "cups-pk-helper": ("system", "core"),
    "ddcutil": ("system", "core"),
    "dmidecode": ("system", "core"),
    "dosfstools": ("system", "core"),
    "e2fsprogs": ("system", "core"),
    "efibootmgr": ("system", "core"),
    "exfatprogs": ("system", "core"),
    "expac": ("system", "core"),
    "fakeroot": ("system", "core"),
    "fcitx5": ("system", "core"),
    "fcitx5-chewing": ("system", "core"),
    "fcitx5-chinese-addons": ("system", "core"),
    "fcitx5-gtk": ("system", "core"),
    "fcitx5-hangul": ("system", "core"),
    "fcitx5-mozc": ("system", "core"),
    "fcitx5-qt": ("system", "core"),
    "fcitx5-table-extra": ("system", "core"),
    "fontconfig": ("system", "core"),
    "ghostscript": ("system", "core"),
    "gnome-keyring": ("system", "core"),
    "gpu-screen-recorder": ("system", "core"),
    "greetd": ("system", "core"),
    "grim": ("system", "core"),
    "gvfs-mtp": ("system", "core"),
    "gvfs-nfs": ("system", "core"),
    "gvfs-smb": ("system", "core"),
    "hyprland": ("system", "core"),
    "hyprland-guiutils": ("system", "core"),
    "hyprland-preview-share-picker": ("system", "core"),
    "hyprpicker": ("system", "core"),
    "hyprsunset": ("system", "core"),
    "inetutils": ("system", "core"),
    "inotify-tools": ("system", "core"),
    "inxi": ("system", "core"),
    "kernel-modules-hook": ("system", "core"),
    "kmscon": ("system", "core"),
    "man-db": ("system", "core"),
    "mkinitcpio": ("system", "core"),
    "networkmanager": ("system", "core"),
    "nss-mdns": ("system", "core"),
    "omarchy-boot-secure": ("system", "core"),
    "omarchy-hyprland-titlebars": ("system", "core"),
    "omarchy-local-ai": ("system", "core"),
    "omarchy-nvim": ("system", "core"),
    "omarchy-power-profiles-daemon": ("system", "core"),
    "omarchy-screensaver": ("system", "core"),
    "owe": ("system", "core"),
    "owe-lockfeed": ("system", "core"),
    "pacman-contrib": ("system", "core"),
    "pamixer": ("system", "core"),
    "pciutils": ("system", "core"),
    "plocate": ("system", "core"),
    "plymouth": ("system", "core"),
    "qemu-user-static-binfmt": ("system", "core"),
    "quickshell": ("system", "core"),
    "rtkit": ("system", "core"),
    "seatd": ("system", "core"),
    "slurp": ("system", "core"),
    "smartmontools": ("system", "core"),
    "socat": ("system", "core"),
    "sudo": ("system", "core"),
    "sway": ("system", "core"),
    "system-config-printer": ("system", "core"),
    "tzupdate": ("system", "core"),
    "udiskie": ("system", "core"),
    "udisks2": ("system", "core"),
    "ufw": ("system", "core"),
    "ufw-docker": ("system", "core"),
    "usbutils": ("system", "core"),
    "uwsm": ("system", "core"),
    "wireless-regdb": ("system", "core"),
    "wireplumber": ("system", "core"),
    "wl-clipboard": ("system", "core"),
    "wtype": ("system", "core"),
    "xdg-terminal-exec": ("system", "core"),
    "xdg-user-dirs": ("system", "core"),
    "xorg-xrandr": ("system", "core"),
    "yay": ("system", "core"),
}


def _sanitize_label(raw, fallback):
    if not isinstance(raw, str):
        return fallback
    cleaned = _WS_RE.sub(" ", _CTRL_RE.sub(" ", raw)).strip()
    if not cleaned:
        return fallback
    return cleaned[:MAX_LABEL_LEN].rstrip()


def _dedupe_aliases(*values):
    seen = set()
    out = []
    for item in values:
        if not item:
            continue
        if isinstance(item, (list, tuple, set)):
            items = item
        else:
            items = (item,)
        for val in items:
            if not isinstance(val, str):
                continue
            low = _sanitize_label(val, "").lower()
            if low and low not in seen:
                seen.add(low)
                out.append(low)
    return out


def parse_jsonc(text: str) -> dict:
    """Parse a JSONC object safely, preserving strings and stripping comments/trailing commas."""
    if not isinstance(text, str):
        raise ValueError("JSONC input must be a string")  # noqa: TRY004
    if len(text.encode("utf-8")) > MAX_JSONC_BYTES:
        raise ValueError("JSONC payload exceeds maximum allowed size")

    # Pass 1: strip // and /* */ comments outside double-quoted strings.
    stripped: list[str] = []
    i = 0
    n = len(text)
    in_string = False
    while i < n:
        ch = text[i]
        if in_string:
            stripped.append(ch)
            if ch == "\\" and i + 1 < n:
                i += 1
                stripped.append(text[i])
            elif ch == '"':
                in_string = False
            i += 1
            continue
        if ch == '"':
            in_string = True
            stripped.append(ch)
            i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "/":
            i += 2
            while i < n and text[i] != "\n":
                i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "*":
            end = text.find("*/", i + 2)
            if end == -1:
                raise ValueError("Unterminated block comment in JSONC")
            # Preserve newlines so line numbers stay accurate.
            newlines = text[i + 2 : end].count("\n")
            if newlines:
                stripped.append("\n" * newlines)
            i = end + 2
            continue
        stripped.append(ch)
        i += 1

    if in_string:
        raise ValueError("Unterminated string in JSONC")

    # Pass 2: remove trailing commas before } or ] outside double-quoted strings.
    clean_input = "".join(stripped)
    out: list[str] = []
    i = 0
    n = len(clean_input)
    in_string = False
    while i < n:
        ch = clean_input[i]
        if in_string:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                i += 1
                out.append(clean_input[i])
            elif ch == '"':
                in_string = False
            i += 1
            continue
        if ch == '"':
            in_string = True
            out.append(ch)
            i += 1
            continue
        if ch == ",":
            j = i + 1
            while j < n and clean_input[j] in " \t\r\n":
                j += 1
            if j < n and clean_input[j] in "}]":
                i += 1
                continue
        out.append(ch)
        i += 1

    try:
        data = json.loads("".join(out))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSONC: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("JSONC root must be an object")  # noqa: TRY004
    return data


def read_bounded(path: Path, limit: int = MAX_FILES_BYTES, *, root: Path | None = None) -> bytes | None:
    """Read at most `limit` bytes from a regular non-symlink file under a trusted root."""
    p = Path(path)
    if root is None:
        if p.is_relative_to(HOME):
            root = HOME
        elif p.is_relative_to(OM):
            root = OM
        else:
            root = p.parent
    try:
        return read_bytes_under(Path(root), p, max_bytes=limit, default=None)
    except (OSError, ValueError):
        return None


def is_x86(arch: str | None = None) -> bool:
    eff_arch = platform.machine() if arch is None else arch
    return eff_arch in ("x86_64", "i686", "amd64", "x86")


def _eval_when(when, *, region=None, arch=None, page_size=None) -> bool:
    if when is None or when == "":
        return True
    if not isinstance(when, str):
        return False
    eff_region = "global" if region is None else region
    for raw_part in when.split("&&"):
        part = raw_part.strip()
        if not part:
            return False
        if part == "omarchy-region-global":
            if eff_region != "global":
                return False
        elif part == "omarchy-region-cn":
            if eff_region != "cn":
                return False
        elif part == "omarchy-hw-x86":
            if not is_x86(arch):
                return False
        elif part == "[[ $(getconf PAGESIZE) == 4096 ]]":
            try:
                eff_page = os.sysconf("SC_PAGE_SIZE") if page_size is None else page_size
            except (AttributeError, OSError, ValueError):
                return False
            if eff_page != 4096:
                return False
        else:
            return False
    return True


def _menu_category_path(menu_id: str) -> list[str] | None:
    parts = menu_id.split(".")
    if len(parts) < 3 or parts[0] != "install":
        return None
    head = parts[1]
    if head in ("service", "browser", "editor", "terminal", "cli", "gaming", "dictation"):
        return [head]
    if head == "development":
        return ["development"]
    if head == "ai" and len(parts) >= 4 and parts[2] in ("desktop", "cli"):
        return ["ai", parts[2]]
    return None


def _route_to_key(route: list[str]) -> str:
    key = _ROUTE_KEYS.get(tuple(route))
    if key:
        return key
    if len(route) == 2 and route[0] == "dev-env":
        return f"dev-{route[1]}"
    return "-".join(route)


def _parse_action(menu_id: str, action: str) -> dict | None:
    if not isinstance(action, str) or not action.strip():
        return None
    if _SHELL_META_RE.search(action):
        return None
    try:
        tokens = shlex.split(action)
    except ValueError:
        return None
    if not tokens:
        return None

    # Unwrap optional floating terminal wrapper (at most once).
    if tokens[0] == _WRAPPER:
        if len(tokens) == 2:
            if not tokens[1].strip():
                return None
            try:
                tokens = shlex.split(tokens[1])
            except ValueError:
                return None
            if not tokens or tokens[0] == _WRAPPER:
                return None
        elif len(tokens) >= 3 and tokens[1] == "omarchy-pkg-add-curated":
            # Upstream omarchy-menu.jsonc passes omarchy-pkg-add-curated unquoted.
            tokens = tokens[1:]
        else:
            return None

    cmd = tokens[0]
    if cmd == "omarchy-install-and-launch":
        if len(tokens) != 4:
            return None
        pkgs = tokens[2].split()
        if not pkgs or not all(_PKG_RE.fullmatch(p) for p in pkgs):
            return None
        note = ""
        if menu_id == "install.service.bitwarden":
            pkgs = ["bitwarden"]
            note = "Bitwarden CLI is managed separately under CLI."
        return {
            "key": pkgs[0],
            "installer_kind": "curated",
            "installer_packages": pkgs,
            "route": [],
            "note": note,
        }

    if cmd == "omarchy-install-app":
        if len(tokens) != 3:
            return None
        pkgs = tokens[2].split()
        if not pkgs or not all(_PKG_RE.fullmatch(p) for p in pkgs):
            return None
        return {
            "key": pkgs[0],
            "installer_kind": "curated",
            "installer_packages": pkgs,
            "route": [],
            "note": "",
        }

    if cmd == "omarchy-pkg-add-curated":
        if len(tokens) < 2:
            return None
        pkgs = tokens[1:]
        if not all(_PKG_RE.fullmatch(p) for p in pkgs):
            return None
        return {
            "key": pkgs[0],
            "installer_kind": "curated",
            "installer_packages": pkgs,
            "route": [],
            "note": "",
        }

    route: list[str] | None = None
    if cmd == "omarchy-install-docker-dbs" and len(tokens) == 1:
        route = ["docker", "dbs"]
    elif cmd == "omarchy-install-ai-t3-code" and len(tokens) == 1:
        route = ["ai", "t3", "code"]
    elif cmd == "omarchy-install-browser" and len(tokens) == 2 and _ARG_RE.fullmatch(tokens[1]):
        route = ["browser", tokens[1]]
    elif cmd == "omarchy-install-terminal" and len(tokens) == 2 and _ARG_RE.fullmatch(tokens[1]):
        route = ["terminal", tokens[1]]
    elif cmd == "omarchy-install-ai-cli" and len(tokens) == 2 and _ARG_RE.fullmatch(tokens[1]):
        route = ["ai", "cli", tokens[1]]
    elif cmd == "omarchy-install-dev-env" and len(tokens) == 2 and _ARG_RE.fullmatch(tokens[1]):
        route = ["dev-env", tokens[1]]
    elif len(tokens) == 1:
        for prefix, head in (
            ("omarchy-install-service-", "service"),
            ("omarchy-install-editor-", "editor"),
            ("omarchy-install-gaming-", "gaming"),
            ("omarchy-install-dictation-", "dictation"),
            ("omarchy-install-ai-", "ai"),
            ("omarchy-install-cli-", "cli"),
        ):
            if cmd.startswith(prefix):
                choice = cmd[len(prefix) :]
                if _ARG_RE.fullmatch(choice):
                    route = [head, choice]
                break

    if not route:
        return None
    return {
        "key": _route_to_key(route),
        "installer_kind": "omarchy",
        "installer_packages": [],
        "route": route,
        "note": "",
    }


def menu_entries(
    om_path: Path,
    *,
    region: str | None = None,
    arch: str | None = None,
    page_size: int | None = None,
) -> dict[str, dict]:
    """Read Omarchy's menu JSONC safely without executing shell expressions."""
    menu_file = Path(om_path) / "default/omarchy/omarchy-menu.jsonc"
    raw = read_bounded(menu_file, MAX_JSONC_BYTES, root=Path(om_path))
    if raw is None:
        return {}
    try:
        data = parse_jsonc(raw.decode("utf-8", errors="replace"))
    except (ValueError, RecursionError):
        return {}

    entries: dict[str, dict] = {}
    for menu_id, spec in data.items():
        if not isinstance(menu_id, str) or not isinstance(spec, dict):
            continue
        if not menu_id.startswith("install."):
            continue
        if (
            menu_id == "install.style"
            or menu_id.startswith("install.style.")
            or menu_id in _IGNORED_MENU_IDS
        ):
            continue
        if "action" not in spec:
            continue

        if menu_id == "install.ai.cli.ollama":
            entries["ollama"] = {
                "key": "ollama",
                "display_name": DISPLAY_OVERRIDES["ollama"],
                "category_path": ["ai", "cli"],
                "search_aliases": _dedupe_aliases(sorted(_OLLAMA_PACKAGES)),
                "installer_kind": "manual",
                "installer_packages": [],
                "route": [],
                "op_category": "",
                "eligible": False,
                "note": "Select the Ollama package matching your hardware (CPU, CUDA, ROCm, or Vulkan).",
                "menu_only": True,
            }
            continue

        cat_path = _menu_category_path(menu_id)
        if not cat_path:
            continue

        parsed = _parse_action(menu_id, spec.get("action", ""))
        if not parsed:
            continue

        key = parsed["key"]
        raw_label = spec.get("label", key)
        display_name = DISPLAY_OVERRIDES.get(key, _sanitize_label(raw_label, key))
        eligible = _eval_when(spec.get("when", ""), region=region, arch=arch, page_size=page_size)
        aliases = _dedupe_aliases(
            key,
            display_name,
            "" if key in DISPLAY_OVERRIDES else raw_label,
            menu_id.rsplit(".", 1)[-1],
            parsed["route"][-1] if parsed["route"] else "",
        )
        entries[key] = {
            "key": key,
            "display_name": display_name,
            "category_path": cat_path,
            "search_aliases": aliases,
            "installer_kind": parsed["installer_kind"],
            "installer_packages": parsed["installer_packages"],
            "route": parsed["route"],
            "op_category": "",
            "eligible": eligible,
            "note": parsed["note"],
            "menu_only": parsed["installer_kind"] != "omarchy",
        }
    return entries


def _normalize_command_entry(
    raw_key: str, op_category: str, route: list[str], choice_label: str
) -> dict:
    route = list(route)
    key = raw_key
    extra_aliases: list[str] = [raw_key, choice_label]

    if route == ["ai", "herdr"]:
        key = "ai-herdr-desktop"
        cat_path = ["ai", "desktop"]
        norm_op = "ai"
        extra_aliases.extend(["herdr", "ai-herdr", "herdr-desktop"])
    elif route == ["ai", "hermes"]:
        key = "hermes-desktop"
        cat_path = ["ai", "desktop"]
        norm_op = "ai"
        extra_aliases.extend(["hermes", "hermes-desktop"])
    elif route == ["cli", "basecamp"]:
        key = "basecamp-cli"
        cat_path = ["cli"]
        norm_op = "cli"
        extra_aliases.extend(["cli-basecamp", "basecamp"])
    elif route == ["cli", "hey"]:
        key = "hey-cli"
        cat_path = ["cli"]
        norm_op = "cli"
        extra_aliases.extend(["cli-hey", "hey"])
    elif route == ["ai", "t3", "code"]:
        key = "t3code-bin"
        cat_path = ["ai", "desktop"]
        norm_op = "ai"
        extra_aliases.extend(["t3-code", "t3"])
    elif route == ["gaming", "battlenet"]:
        key = "battlenet"
        cat_path = ["gaming"]
        norm_op = "gaming"
        extra_aliases = ["battlenet", choice_label]
    elif op_category == "AI CLI":
        cat_path = ["ai", "cli"]
        norm_op = op_category
    elif op_category == "ai":
        cat_path = ["ai", "desktop"]
        norm_op = op_category
    elif op_category in ("dev-env", "docker"):
        cat_path = ["development"]
        norm_op = op_category
    elif op_category in ("service", "browser", "editor", "terminal", "cli", "gaming", "dictation"):
        cat_path = [op_category]
        norm_op = op_category
    else:
        cat_path = ["other"]
        norm_op = op_category

    display_name = DISPLAY_OVERRIDES.get(key, _sanitize_label(choice_label, key))
    aliases = _dedupe_aliases(key, display_name, extra_aliases)
    return {
        "key": key,
        "display_name": display_name,
        "category_path": cat_path,
        "search_aliases": aliases,
        "installer_kind": "omarchy",
        "installer_packages": [],
        "route": route,
        "op_category": norm_op,
        "eligible": True,
        "note": "",
        "menu_only": False,
    }


def discover_catalog(
    command_catalog: dict,
    om_path: Path,
    *,
    region: str | None = None,
    arch: str | None = None,
    page_size: int | None = None,
) -> dict[str, dict]:
    """Merge the command-line install catalog with safe metadata from Omarchy's menu."""
    catalog: dict[str, dict] = {}
    by_route: dict[tuple[str, ...], str] = {}

    for raw_key, spec in command_catalog.items():
        op_category, route, choice_label = spec
        entry = _normalize_command_entry(raw_key, op_category, route, choice_label)
        catalog[entry["key"]] = entry
        if entry["route"]:
            by_route[tuple(entry["route"])] = entry["key"]

    for menu_key, item in menu_entries(om_path, region=region, arch=arch, page_size=page_size).items():
        route_tuple = tuple(item["route"])
        target_key = by_route.get(route_tuple) if route_tuple else None
        if not target_key and menu_key in catalog:
            target_key = menu_key

        if target_key and target_key in catalog:
            existing = catalog[target_key]
            # Keep command catalog's authoritative route and op_category.
            existing["display_name"] = DISPLAY_OVERRIDES.get(
                target_key, _sanitize_label(item["display_name"], existing["display_name"])
            )
            if item["category_path"]:
                existing["category_path"] = list(item["category_path"])
            existing["search_aliases"] = _dedupe_aliases(
                target_key,
                existing["display_name"],
                existing["search_aliases"],
                item["search_aliases"],
            )
            existing["eligible"] = item["eligible"]
            if item["note"]:
                existing["note"] = item["note"]
            existing["menu_only"] = False
            continue

        catalog[menu_key] = {
            "key": menu_key,
            "display_name": DISPLAY_OVERRIDES.get(menu_key, item["display_name"]),
            "category_path": list(item["category_path"]),
            "search_aliases": _dedupe_aliases(menu_key, item["display_name"], item["search_aliases"]),
            "installer_kind": item["installer_kind"],
            "installer_packages": list(item["installer_packages"]),
            "route": list(item["route"]),
            "op_category": "",
            "eligible": item["eligible"],
            "note": item["note"],
            "menu_only": True,
        }
        if route_tuple:
            by_route[route_tuple] = menu_key

    return catalog


_GAME_EXECUTABLES = frozenset(
    {
        "steam",
        "steam-runtime",
        "steam-native",
        "lutris",
        "heroic",
        "retroarch",
        "bottles-cli",
    }
)
_GAME_URI_PREFIXES = ("steam://", "lutris:", "heroic://", "com.heroicgameslauncher.")
_GAME_FLATPAKS = frozenset(
    {
        "com.valvesoftware.Steam",
        "net.lutris.Lutris",
        "com.heroicgameslauncher.hgl",
    }
)


def _parse_desktop_fields(path: Path, *, root: Path | None = None) -> dict[str, str] | None:
    raw_desktop = read_bounded(path, MAX_DESKTOP_BYTES, root=root)
    if raw_desktop is None:
        return None
    text = raw_desktop.decode("utf-8-sig", errors="replace")
    fields: dict[str, str] = {}
    active = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("["):
            if active:
                break
            active = stripped == "[Desktop Entry]"
        elif active and "=" in stripped:
            k, v = stripped.split("=", 1)
            fields[k.strip()] = v.strip()
    return fields or None


def _is_game_desktop(fields: dict[str, str]) -> bool:
    cats = {c.strip().lower() for c in fields.get("Categories", "").split(";") if c.strip()}
    if "game" in cats:
        return True
    exec_line = fields.get("Exec", "")
    if not exec_line:
        return False
    try:
        tokens = shlex.split(exec_line)
    except ValueError:
        return False
    if not tokens:
        return False
    idx = 0
    if tokens[0].rsplit("/", 1)[-1].lower() == "env":
        idx = 1
        while idx < len(tokens) and ("=" in tokens[idx] or tokens[idx].startswith("-")):
            idx += 1
    if idx >= len(tokens):
        return False
    prog = tokens[idx].rsplit("/", 1)[-1].lower()
    if prog in _GAME_EXECUTABLES:
        return True
    rest = tokens[idx + 1 :]
    if any(arg.lower().startswith(_GAME_URI_PREFIXES) for arg in rest):
        return True
    return prog == "flatpak" and "run" in rest and any(arg in _GAME_FLATPAKS for arg in rest)


def _category_from_desktop_fields(fields: dict[str, str]) -> list[str] | None:
    if _is_game_desktop(fields):
        return ["gaming"]
    cats = {c.strip().lower() for c in fields.get("Categories", "").split(";") if c.strip()}
    if "webbrowser" in cats:
        return ["browser"]
    if "terminalemulator" in cats:
        return ["terminal"]
    if "texteditor" in cats and fields.get("Terminal", "").lower() != "true":
        return ["editor"]
    return None


def _read_desktop_metadata(
    key: str,
    version: str,
    local_db: Path,
    applications_dir: Path,
) -> tuple[list[str], str] | None:
    if not version or "/" in key or "/" in version or ".." in key or ".." in version:
        return None
    files_path = Path(local_db) / f"{key}-{version}" / "files"
    raw_manifest = read_bounded(files_path, MAX_FILES_BYTES, root=Path(local_db))
    if raw_manifest is None:
        return None
    manifest = raw_manifest.decode("utf-8", errors="replace")

    for entry in re.findall(r"^usr/share/applications/([^/\n]+\.desktop)$", manifest, re.MULTILINE):
        fields = _parse_desktop_fields(Path(applications_dir) / entry, root=Path(applications_dir))
        if not fields:
            continue
        if fields.get("NoDisplay", "").lower() == "true" or fields.get("Hidden", "").lower() == "true":
            continue
        display = _sanitize_label(fields.get("Name", ""), "")
        if not display:
            continue
        cat_path = _category_from_desktop_fields(fields) or (
            ["tui"] if fields.get("Terminal", "").lower() == "true" else ["desktop"]
        )
        return (cat_path, display)
    return None


def classify_package(
    key: str,
    *,
    app_type: str = "unknown",
    catalog_entry: dict | None = None,
    local_db: Path | None = None,
    applications_dir: Path | None = None,
    version: str = "",
) -> tuple[list[str], str, list[str]]:
    """Classify an installed or catalog package into (category_path, display_name, search_aliases)."""
    if catalog_entry is not None:
        cat_path = list(catalog_entry.get("category_path") or ["other"])
        display = _sanitize_label(
            DISPLAY_OVERRIDES.get(key, catalog_entry.get("display_name", key)),
            key,
        )
        aliases = _dedupe_aliases(key, display, catalog_entry.get("search_aliases", ()))
        return (cat_path, display, aliases)

    if key in _CURATED_CATEGORIES:
        cat_path = list(_CURATED_CATEGORIES[key])
        display = _sanitize_label(DISPLAY_OVERRIDES.get(key, key), key)
        return (cat_path, display, _dedupe_aliases(key, display))

    if local_db is not None and applications_dir is not None and version:
        meta = _read_desktop_metadata(key, version, local_db, applications_dir)
        if meta is not None:
            cat_path, display = meta
            display = _sanitize_label(DISPLAY_OVERRIDES.get(key, display), key)
            return (cat_path, display, _dedupe_aliases(key, display))

    display = _sanitize_label(DISPLAY_OVERRIDES.get(key, key), key)
    low = key.lower()
    if (
        low.startswith(("ttf-", "otf-", "noto-fonts"))
        or low.endswith(("-font", "-fonts", "-themes", "-theme", "-icons", "-cursors"))
        or any(tok in low for tok in ("-font-", "-themes-", "-icons-", "-cursors-"))
    ):
        cat_path = ["system", "fonts"]
    elif (
        low.endswith(("-libs", "-runtime"))
        or low.startswith(
            (
                "gst-plugin-",
                "gstreamer",
                "qt5-",
                "qt6-",
                "python-",
                "perl-",
                "ruby-",
                "haskell-",
                "lib32-",
            )
        )
        or (low.startswith("lib") and not low.startswith("libreoffice"))
    ):
        cat_path = ["system", "libraries"]
    elif (
        low.startswith(("linux-", "nvidia-", "pipewire-", "xorg-", "omarchy-"))
        or low.endswith(("-dkms", "-ucode"))
        or app_type == "system"
    ):
        cat_path = ["system", "core"]
    elif app_type == "tui":
        cat_path = ["tui"]
    elif app_type == "cli":
        cat_path = ["cli"]
    elif app_type == "native":
        cat_path = ["desktop"]
    else:
        cat_path = ["other"]
    return (cat_path, display, _dedupe_aliases(key, display))


def classify_launcher(
    title: str,
    *,
    stock: bool,
    app_type: str,
    custom: bool = False,
    desktop_path: Path | None = None,
    catalog_paths: dict[str, list[str]] | None = None,
) -> tuple[list[str], str, list[str]]:
    """Classify a desktop launcher into (category_path, display_name, search_aliases)."""
    display = _sanitize_label(title, title)
    fields = _parse_desktop_fields(desktop_path) if desktop_path is not None else None
    desktop_name = _sanitize_label(fields.get("Name", ""), "") if fields else ""
    aliases = _dedupe_aliases(display, title, desktop_name)
    if stock and title in _STOCK_INTERNAL_LAUNCHERS:
        return (["system", "launchers"], display, aliases)
    if app_type == "web":
        return (["web", "builtin" if stock and not custom else "custom"], display, aliases)
    if (
        fields
        and not custom
        and not stock
        and (fields.get("NoDisplay", "").lower() == "true" or fields.get("Hidden", "").lower() == "true")
    ):
        return (["system", "launchers"], display, aliases)
    if app_type == "tui":
        return (["tui"], display, aliases)
    if fields:
        cat_path = _category_from_desktop_fields(fields)
        if cat_path:
            return (cat_path, display, aliases)
    if not custom and not stock and catalog_paths:
        low = title.lower()
        matched = catalog_paths.get(low) or catalog_paths.get(f"{low}-bin")
        if matched and matched[0] not in ("other", "system"):
            return (list(matched), display, aliases)
    return (["desktop"], display, aliases)

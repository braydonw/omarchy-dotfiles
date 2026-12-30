"""Portable Omarchy web and terminal launchers. Never execute a captured Exec line."""

import hashlib
import re
import shlex
import subprocess
import tempfile
import tomllib
from pathlib import Path
from urllib.parse import urlsplit

from common import (
    CONFIG,
    HOME,
    LOCAL,
    OM,
    STATE,
    atomic,
    backup,
    fmt,
    layer,
    load,
    name,
    read,
    read_bytes_under,
    require,
    run,
    unlink_under,
)

DESKTOP = HOME / ".local/share/applications"
ICONS = HOME / ".local/share/icons/hicolor/256x256/apps"
PNG = b"\x89PNG\r\n\x1a\n"
LIMIT = 1_000_000
FIELDS = {"web": "url", "tui": "command"}


def slug(title):
    require(
        isinstance(title, str)
        and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._+()-]{0,79}", title)
        and title == title.strip(),
        "Use a short launcher name starting with a letter or digit.",
    )
    return re.sub("[^a-z0-9]+", "-", title.lower()).rstrip("-")


def validate(kind, entry):
    require(kind in FIELDS and isinstance(entry, dict), "Expected a web or tui launcher table")
    required = {"name", FIELDS[kind]}
    optional = {"icon", "state"} | ({"style"} if kind == "tui" else set())
    require(required <= entry.keys() <= required | optional, "Invalid launcher fields")
    require(all(isinstance(v, str) and v.isprintable() for v in entry.values()), "Invalid launcher text")
    title = entry["name"]
    slug(title)
    require(not (OM / "applications" / (title + ".desktop")).exists(), "Use webapps for stock launchers")
    require(entry.get("state", "install") in ("install", "remove"), "Expected install or remove")
    if "icon" in entry:
        name(entry["icon"])
    if kind == "web":
        url = entry["url"]
        parts = urlsplit(url)
        require(
            url.startswith("https://")
            and parts.hostname
            and parts.username is None
            and len(url) <= 2048
            and not re.search(r'[\s"\\`$]', url)
            and (parts.port is None or parts.port > 0),
            "Use an HTTPS URL without credentials, whitespace, or shell quoting.",
        )
    else:
        name(entry["command"])
        require(entry.get("style", "tile") in ("tile", "float"), "Choose tile or float")
    return title


def definitions(cfg):
    return {v["name"]: (kind, v) for kind, rows in cfg.get("launchers", {}).items() for v in rows}


def safe_file(path):
    require(path.parent.resolve() == path.parent and not path.is_symlink(), "Unsafe path: " + str(path))
    require(not path.exists() or path.is_file(), "Expected a regular file: " + str(path))
    return path


def png(data):
    require(
        len(data) <= LIMIT and data.startswith(PNG) and data[12:16] == b"IHDR", "Expected PNG < 1 MB"
    )
    require(
        all(0 < int.from_bytes(data[i : i + 4], "big") <= 4096 for i in (16, 20)),
        "Invalid PNG dimensions",
    )
    return data


def image(path):
    p = Path(path)
    root = HOME if p.is_relative_to(HOME) else p.parent
    return png(read_bytes_under(root, p, max_bytes=LIMIT))


def save_image(path, data):
    p = Path(path)
    root = HOME if p.is_relative_to(HOME) else p.parent
    atomic(p, data, mode=0o644, root=root)


def favicon(url):
    """Only used on explicit creation. Never send the URL path or query to an icon service."""
    origin = "https://" + urlsplit(url).netloc
    for path in ("/apple-touch-icon.png", "/favicon.png", "/favicon.ico"):
        try:
            result = run(
                "curl",
                "-q",
                "-fs",
                "--proto",
                "=https",
                "--max-time",
                "5",
                "--max-filesize",
                str(LIMIT),
                "--",
                origin + path,
                check=False,
                timeout=8,
                raw=True,
                max_stdout=LIMIT,
                max_stderr=65_536,
                return_result=True,
            )
        except (OSError, ValueError, subprocess.SubprocessError):
            continue
        if result.returncode == 0:
            data = result.stdout
            if data.startswith(b"\x00\x00\x01\x00"):
                # ICO can embed PNGs. Ignore bitmap-only entries.
                for i in range(6, min(len(data), 6 + 16 * int.from_bytes(data[4:6], "little")), 16):
                    n = int.from_bytes(data[i + 8 : i + 12], "little")
                    start = int.from_bytes(data[i + 12 : i + 16], "little")
                    if data[start : start + 8] == PNG:
                        data = data[start : start + n]
                        break
            try:
                return png(data)
            except ValueError:
                continue
    return None


def inspect_entry(title):
    """Accept only simple launcher forms produced by Omarchy's installers."""
    try:
        slug(title)
        raw = read_bytes_under(HOME, DESKTOP / (title + ".desktop"), max_bytes=65536, default=None)
        if raw is None:
            return None
        lines = raw.decode("utf-8").strip().splitlines()
        if not lines or lines[0] != "[Desktop Entry]":
            return None
        fields = {}
        for line in lines[1:]:
            if not line.strip() or line.startswith("#"):
                continue
            key, sep, value = line.partition("=")
            if (
                not sep
                or key in fields
                or key
                not in {
                    "Type",
                    "Name",
                    "Exec",
                    "Icon",
                    "Comment",
                    "Version",
                    "Terminal",
                    "StartupNotify",
                    "StartupWMClass",
                }
            ):
                return None
            fields[key] = value
        if (
            fields.get("Name") != title
            or fields.get("Type") != "Application"
            or fields.get("Terminal", "false") != "false"
        ):
            return None
        args = shlex.split(fields.get("Exec", ""))
        entry = {"name": title, "icon": name(fields.get("Icon", ""))}
        if len(args) == 2 and args[0] == "omarchy-launch-webapp":
            kind = "web"
            entry["url"] = args[1].replace("%%", "%")
        elif (
            len(args) == 4
            and args[0] == "xdg-terminal-exec"
            and args[1] in ("--app-id=TUI.tile", "--app-id=TUI.float")
            and args[2] == "-e"
        ):
            kind = "tui"
            entry.update(command=args[3], style=args[1].split(".")[-1])
        else:
            return None
        validate(kind, entry)
        return kind, entry
    except (OSError, ValueError):
        return None


def icon_source(entry):
    icon = entry.get("icon", "")
    if icon.endswith(".png"):
        return (STATE if entry.get("_local") else CONFIG) / "icons" / icon
    return None


def expected_icon(kind, entry):
    if icon_source(entry):
        return slug(entry["name"])
    return entry.get("icon", "web-browser" if kind == "web" else "utilities-terminal")


def difference(kind, entry, actual):
    if not actual:
        return "Unrecognized launcher"
    k, other = actual
    target = FIELDS[kind]
    if (
        k != kind
        or entry[target] != other[target]
        or entry.get("style", "tile") != other.get("style", "tile")
    ):
        return "Launch target changed"
    if other["icon"] != expected_icon(kind, entry):
        return "Icon changed"
    source = icon_source(entry)
    if source:
        try:
            if image(source) != image(ICONS / (other["icon"] + ".png")):
                return "Icon changed"
        except (ValueError, OSError):
            return "Missing or invalid icon"
    return ""


def metadata(title, definition, exists):
    actual = inspect_entry(title) if exists else None
    if not definition and not actual:
        return {}
    kind, entry = definition or actual
    reason = difference(kind, entry, actual) if exists and definition else ""
    return {
        "custom": True,
        "definition": definition,
        "app_type": kind,
        "desired": entry.get("state", "install") if definition else "",
        "description": entry[FIELDS[kind]],
        "change": reason,
        "protected": exists and not actual,
    }


def rewrite(path, title, kind, entry):
    """Edit only this named array-of-tables entry, preserving unrelated TOML."""
    before = load(path)
    table = before.setdefault("launchers", {})
    text = read(path)
    headers = list(re.finditer(r"(?m)^[ \t]*\[\[?[A-Za-z_][^\n]*", text))
    for i, match in enumerate(headers):
        if not re.match(r"\[\[launchers\.(web|tui)\]\]", match[0].strip()):
            continue
        end = headers[i + 1].start() if i + 1 < len(headers) else len(text)
        block = text[match.start() : end]
        values = tomllib.loads(block)["launchers"]
        key = next(iter(values))
        if values[key][0]["name"] == title:
            table[key].remove(values[key][0])
            if not table[key]:
                del table[key]
            text = text[: match.start()] + text[end:]
            break
    if entry:
        table.setdefault(kind, []).append(entry)
        text = (
            text.rstrip()
            + f"\n\n[[launchers.{kind}]]\n"
            + "".join(f"{k} = {fmt(v)}\n" for k, v in entry.items())
        )
    if not table:
        del before["launchers"]
    require(
        tomllib.loads(text) == before, "Edit the [[launchers.web]] or [[launchers.tui]] block manually."
    )
    return text


def remember(cfg, title, action, scope, new=None, icon_data=None):
    path = safe_file(layer(scope))
    current = definitions(cfg).get(title)
    actual = inspect_entry(title)
    require(action in ("install", "remove", "forget"), "Choose install, remove, or forget")
    if action == "forget":
        require(title in definitions(load(path)), "Choose the scope containing this preference.")
        text = rewrite(path, title, "", None)
        backup([path])
        atomic(path, text)
        return {"name": title, "scope": scope, "preference": action}
    require(new or current or actual, "Only simple Omarchy web and terminal launchers can be captured.")
    kind, original = new or current or actual
    require(
        all(slug(title) != slug(t) or t == title for t in definitions(cfg)),
        "Conflicting launcher icon names",
    )
    entry = {k: v for k, v in original.items() if k not in ("_local", "state")}
    validate(kind, entry)
    if action == "remove":
        entry["state"] = "remove"
    if not new and not current:
        require(not entry["icon"].endswith(".png"), "Use a theme icon name without a file extension.")
        live = ICONS / (entry["icon"] + ".png")
        if live.exists():
            icon_data = image(live)
    if not new and current and not original.get("_local") and path == LOCAL and icon_source(original):
        icon_data = image(icon_source(original))
    resource = None
    if icon_data:
        filename = slug(title) + ".png"
        folder = (STATE if path == LOCAL else CONFIG) / "icons"
        resource = safe_file(folder / filename)
        if resource.exists() and image(resource) != icon_data:
            filename = slug(title) + "-" + hashlib.sha256(icon_data).hexdigest()[:10] + ".png"
            resource = safe_file(folder / filename)
        entry["icon"] = filename
    text = rewrite(path, title, kind, entry)
    backup([path])
    if resource and not resource.exists():
        save_image(resource, icon_data)
    atomic(path, text)
    result = {"name": title, "scope": scope, "preference": action}
    if resource and path != LOCAL:
        result["track_icon"] = str(resource.relative_to(HOME))
    return result


def create(args, scopes, cfg, confirm):
    """Interactive creation and an argument form for scripts. Only fetch on explicit request."""
    if args:
        require(3 <= len(args) <= 6, "apps create web|tui NAME TARGET [ICON [SCOPE [STYLE]]]")
        kind, title, target = args[:3]
        icon, scope, style = (args[3:] + ["", "", ""])[:3]
    else:
        kind = input("Launcher type [web/terminal]: ").strip() or "web"
        if kind == "terminal":
            kind = "tui"
        title = input("Name: ").strip()
        target = input("HTTPS URL: " if kind == "web" else "Executable name: ").strip()
        style = input("Window style [tile/float]: ").strip() if kind == "tui" else ""
        icon = input("PNG path or theme icon name (blank for automatic): ").strip()
        scope = input("Scope [" + "/".join(scopes) + "] (default shared): ").strip()
    scope = scope or "shared"
    require(scope in scopes and kind in FIELDS, "Invalid scope or launcher type")
    entry = {"name": title, FIELDS[kind]: target}
    if kind == "tui":
        entry["style"] = style or "tile"
    validate(kind, entry)
    dest = safe_file(DESKTOP / (title + ".desktop"))
    require(not dest.exists(), "Launcher already exists. Use Keep installed to capture it.")
    require(
        title not in definitions(cfg) and title not in definitions(load(layer(scope))),
        "Already saved. Use apps install.",
    )
    require(all(slug(title) != slug(t) for t in definitions(cfg)), "Conflicting launcher icon names")
    data = None
    if icon.endswith(".png"):
        data = image(Path(icon).expanduser().absolute())
    elif icon:
        entry["icon"] = name(icon)
    confirm(f"Save {title} ({target}) in {scope} and create its launcher?")
    if kind == "web" and not icon:
        confirm("Look up a favicon from this HTTPS site? A missing icon uses the browser theme icon.")
        data = favicon(target)
    result = remember(cfg, title, "install", scope, (kind, entry), data)
    kind, saved = definitions(load(layer(scope)))[title]
    if scope == "local":
        saved["_local"] = True
    row = {"name": "launcher:" + title, **metadata(title, (kind, saved), False)}
    apply(row, "install", confirm)
    return result


def command(row, action):
    require(
        action in ("install", "remove") and not row["protected"],
        "Review the existing launcher manually.",
    )
    title = row["name"].removeprefix("launcher:")
    slug(title)
    if action == "remove":
        return ["remove launcher", title]
    require(row.get("definition"), "Save a preference first")
    kind, entry = row["definition"]
    source = icon_source(entry)
    icon = str(source) if source else expected_icon(kind, entry)
    if kind == "web":
        return ["omarchy", "webapp", "install", title, entry["url"], icon]
    return ["omarchy", "tui", "install", title, entry["command"], entry.get("style", "tile"), icon]


def apply(row, action, confirm):
    args = command(row, action)
    title = row["name"].removeprefix("launcher:")
    dest = safe_file(DESKTOP / (title + ".desktop"))
    require(not dest.exists() or inspect_entry(title), "Refusing to replace an unrelated launcher")
    require(not (OM / "applications" / dest.name).exists(), "Stock launcher")
    confirm(shlex.join(args))
    if action == "remove":
        backup([dest])
        unlink_under(HOME, dest, missing_ok=True)
    else:
        _, entry = row["definition"]
        source = icon_source(entry)
        icon_dest = safe_file(ICONS / (slug(title) + ".png"))
        data = image(source) if source else None
        existing_icon = (
            read_bytes_under(HOME, icon_dest, max_bytes=LIMIT, default=None) if data else None
        )
        if data and icon_dest.exists() and (existing_icon is None or existing_icon != data):
            confirm(f"Replace existing icon {icon_dest}?")
        # Render using the native installer in isolation before replacing any live files.
        with tempfile.TemporaryDirectory() as tmp:
            run(*args, env={"HOME": tmp, "XDG_DATA_HOME": tmp + "/.local/share"}, cwd=tmp)
            desktop = read_bytes_under(
                Path(tmp), Path(tmp) / ".local/share/applications" / dest.name, max_bytes=65536
            ).decode("utf-8")
        backup([dest, icon_dest] if data else [dest])
        if data:
            save_image(icon_dest, data)
        atomic(dest, desktop, 0o755, root=HOME)
    run("update-desktop-database", DESKTOP, check=False)
    return {"action": action, "name": row["name"]}

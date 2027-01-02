"""Portable Omarchy web and terminal launchers. Never execute a captured Exec line."""

import hashlib
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import tempfile
import tomllib
from contextlib import suppress
from functools import partial
from pathlib import Path
from urllib.parse import unquote, urlsplit

from common import (
    CONFIG,
    HOME,
    LOCAL,
    NAME,
    OM,
    SHARED,
    STATE,
    atomic,
    backup,
    block_end,
    block_start,
    checked_config,
    config_headers,
    config_lines,
    edit_keys,
    fmt,
    layer,
    load,
    name,
    preflight_unlink_under,
    read_bytes_under,
    replace_block,
    require,
    run,
    section_position,
    unlink_under,
)

DESKTOP = HOME / ".local/share/applications"
ICONS = HOME / ".local/share/icons/hicolor/256x256/apps"
ICON_STATE = HOME / ".local/state/omarchy/current"
ICON_STATE_SET = ICON_STATE / "icons.name"
ICON_STATE_DIR = ICON_STATE / "icons"
USER_ICON_SETS = HOME / ".config/omarchy/icons"
BUILTIN_ICON_SETS = OM / "icons"
ICON_MODES = ("existing", "theme", "default")
PNG = b"\x89PNG\r\n\x1a\n"
LIMIT = 1_000_000
HICOLOR = ICONS.parents[1]
ENDINGS = ("", ".png", ".svg", ".xpm")
FIELDS = {"web": "url", "tui": "command"}
STOCK_GROUPS = ("install", "remove", "ignore")


def refresh_desktop_database():
    """Refresh the file type cache. Launchers work without it, so a missing tool is not an error."""
    if shutil.which("update-desktop-database"):
        run("update-desktop-database", DESKTOP, check=False)


def stock_name(value):
    """Validate a stock launcher desktop filename without its extension."""
    require(
        isinstance(value, str)
        and value.isprintable()
        and 0 < len(value) < 250
        and value == value.strip()
        and "/" not in value
        and "\\" not in value
        and value not in (".", "..")
        and not value.startswith(".")
        and not value.endswith(".desktop"),
        "Use a stock launcher desktop filename without the .desktop extension.",
    )
    return value


def stock_preferences(cfg):
    """Return stock Omarchy shortcut lists from [launchers.omarchy]."""
    table = cfg.get("launchers") if isinstance(cfg, dict) else None
    stock = table.get("omarchy", {}) if isinstance(table, dict) else {}
    require(isinstance(stock, dict), "Expected a [launchers.omarchy] table.")
    return stock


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
    require(
        not (OM / "applications" / (title + ".desktop")).exists(),
        "Use launchers.omarchy for stock launchers",
    )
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
    table = cfg.get("launchers", {}) if isinstance(cfg, dict) else {}
    if not isinstance(table, dict):
        return {}
    return {
        v["name"]: (kind, v)
        for kind in ("web", "tui")
        for v in table.get(kind, [])
        if isinstance(v, dict)
    }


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


def active_icon_set():
    try:
        raw = read_bytes_under(HOME, ICON_STATE_SET, max_bytes=256, default=b"")
        value = raw.decode("utf-8", errors="replace").strip()
        if NAME.fullmatch(value):
            return value
    except (OSError, ValueError):
        pass
    return "papercraft"


def _preview_path(icon, source):
    rendered = ICON_STATE_DIR / (icon + ".svg")
    try:
        if (
            rendered.is_file()
            and not rendered.is_symlink()
            and rendered.resolve() == rendered
            and rendered.stat().st_size <= LIMIT
        ):
            return str(rendered.relative_to(HOME))
    except OSError:
        pass
    if source is not None:
        try:
            p = Path(source)
            if (
                p.name.endswith(".svg")
                and p.is_file()
                and p.resolve() == p
                and p.stat().st_size <= LIMIT
            ):
                if p.is_relative_to(HOME):
                    return str(p.relative_to(HOME))
                if p.is_relative_to(OM):
                    return str(p)
        except OSError:
            pass
    return ""


def _collect_icon_files(root, source, found):
    try:
        if root.resolve() != root or not root.is_dir():
            return
        sets = sorted(root.iterdir(), key=lambda p: p.name)
    except OSError:
        return
    for set_dir in sets:
        try:
            if set_dir.is_symlink() or not set_dir.is_dir():
                continue
            files = sorted(set_dir.iterdir(), key=lambda p: p.name)
        except OSError:
            continue
        for path in files:
            filename = path.name
            if filename.endswith(".svg.tpl"):
                icon = filename[: -len(".svg.tpl")]
            elif filename.endswith(".svg"):
                icon = filename[: -len(".svg")]
            else:
                continue
            if not NAME.fullmatch(icon) or path.is_symlink() or not path.is_file():
                continue
            record = found.get(icon)
            if record is None:
                record = {"name": icon, "source": source, "sets": set(), "path": None}
                found[icon] = record
            record["sets"].add(set_dir.name)
            if source == "user":
                record["source"] = "user"
            try:
                if record["path"] is None and path.is_file() and not path.is_symlink():
                    record["path"] = path
            except OSError:
                pass


def icon_suggestions():
    active = active_icon_set()
    found = {}
    _collect_icon_files(USER_ICON_SETS, "user", found)
    _collect_icon_files(BUILTIN_ICON_SETS, "built-in", found)
    result = []
    for record in found.values():
        result.append(
            {
                "name": record["name"],
                "source": record["source"],
                "active": active in record["sets"],
                "preview": _preview_path(record["name"], record["path"]),
            }
        )
    result.sort(
        key=lambda item: (
            0 if item["active"] else 1,
            0 if item["source"] == "user" else 1,
            item["name"].lower(),
            item["name"],
        )
    )
    return result


def existing_image(entry, actual=None):
    """Find the image Existing keeps: the installed icon, the saved copy, or an earlier installed copy."""
    installed = actual.get("icon") if actual else ""
    for path in (
        ICONS / (installed + ".png") if installed else None,
        icon_source(entry),
        ICONS / (slug(entry["name"]) + ".png"),
    ):
        try:
            if path:
                image(path)
                return path
        except (OSError, ValueError):
            pass
    return None


def icon_options(kind, entry, suggestions=None, *, saved=False, actual=None):
    icon = entry.get("icon", "")
    if saved:
        live = existing_image(entry, actual)
        existing_available = live is not None
    else:
        live = ICONS / (icon + ".png")
        existing_available = bool(icon) and not icon.endswith(".png")
    image_available = False
    image_id = preview = ""
    if existing_available:
        try:
            if live.is_file() and not live.is_symlink():
                image_id = digest(image(live))[:16]
                image_available = True
                preview = str(live.relative_to(HOME)) if live.is_relative_to(HOME) else str(live)
        except (OSError, ValueError):
            pass
        if not preview:
            preview = _preview_path(icon, None)
    default_icon = "web-browser" if kind == "web" else "utilities-terminal"
    return {
        "current": icon,
        "mode": ("existing" if not saved or icon.endswith(".png") else "theme" if icon else "default"),
        "existing": {
            "available": existing_available,
            "image": image_available,
            "preview": preview,
        },
        "image_id": image_id,
        "default": default_icon,
        "active_set": active_icon_set(),
        "preview_dir": str(ICON_STATE_DIR.relative_to(HOME))
        if ICON_STATE_DIR.is_relative_to(HOME)
        else "",
        "suggestions": icon_suggestions() if suggestions is None else suggestions,
    }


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


def digest(data):
    return hashlib.sha256(data).hexdigest()


def same_bytes(path, data):
    """Compare a file with an image of at most LIMIT bytes. Anything unreadable counts as different."""
    try:
        return read_bytes_under(HOME, path, max_bytes=LIMIT, default=None) == data
    except (OSError, ValueError):
        return False


def fingerprint(path):
    """Identify a file's exact contents for a review token. Missing and unreadable files differ."""
    try:
        data = read_bytes_under(HOME, path, default=None)
    except (OSError, ValueError):
        return "unreadable"
    return "" if data is None else digest(data)


def remove_icon(path):
    """Delete an already backed up icon. Return its home-relative path when it is gone."""
    try:
        unlink_under(HOME, path, missing_ok=False)
    except (OSError, ValueError):
        return []
    if path.parent in (CONFIG / "icons", STATE / "icons"):
        with suppress(OSError):
            path.parent.rmdir()  # Only removes an empty folder, and never follows a link.
    return [str(path.relative_to(HOME))]


def scan_files(root):
    """List every file below a folder. Raise when a linked folder or an error could hide one."""
    found = []
    folders = [root]
    try:
        while folders:
            folder = folders.pop()
            require(not folder.is_symlink(), f"Cannot check the linked folder {folder}.")
            try:
                entries = list(os.scandir(folder))
            except FileNotFoundError:
                if folder == root:
                    return []
                raise
            for item in entries:
                try:
                    mode = item.stat().st_mode
                except FileNotFoundError:
                    if item.is_symlink():
                        continue  # A dangling link shows nothing.
                    raise
                (folders if stat.S_ISDIR(mode) else found).append(Path(item.path))
    except OSError as exc:
        raise ValueError(f"Cannot check every file in {root}: {exc.strerror or exc}.") from None
    return sorted(found)


def same_file(path, target):
    """Compare paths after following links, so an alias counts as the file it points to."""
    try:
        return path.resolve() == target.resolve()
    except (OSError, RuntimeError, ValueError):
        raise ValueError(f"Cannot resolve {path}.") from None


def icon_users(target, own=None):
    """Name every icon link and desktop entry that shows this PNG, except own. Raise when unsure."""
    users = [path.name for path in scan_files(HICOLOR) if path.is_symlink() and same_file(path, target)]
    names = {target.stem + end for end in ENDINGS} if target.parent == ICONS else set()
    for path in scan_files(DESKTOP):
        if path.suffix != ".desktop" or path == own:
            continue
        # Only read here, so a linked launcher still counts as a user of the icon.
        try:
            require(stat.S_ISREG(path.stat().st_mode), f"Cannot check {path}.")
            with path.open("rb") as file:
                raw = file.read(LIMIT + 1)
        except OSError as exc:
            raise ValueError(f"Cannot check {path}: {exc.strerror or exc}.") from None
        require(len(raw) <= LIMIT, f"Cannot check {path}: it is too large.")
        for line in raw.decode("utf-8", errors="replace").splitlines():
            key, _, value = line.partition("=")
            value = value.strip()
            if key.split("[")[0].strip() != "Icon":
                continue
            if "/" in value:
                require("\\" not in value, f"Cannot check the icon path in {path}.")
                value = unquote(value.removeprefix("file://")) if value.startswith("file://") else value
            if value in names or ("/" in value and same_file(Path(value), target)):
                users.append(path.stem)
                break
    return users


def deletable_icon(target, own=None):
    """Accept only a real PNG that nothing else shows. Keep anything that cannot be checked."""
    try:
        preflight_unlink_under(HOME, target, missing_ok=False)
        image(target)
        return not icon_users(target, own)
    except (OSError, ValueError):
        return False


def unused_saved_icon(path, text, old, new=None):
    """Return the saved PNG this edit stops using, unless another definition may still need it.

    Shared and profile files share one icon folder. Local preferences have their own.
    """
    icon = (old or {}).get("icon", "")
    if not icon.endswith(".png") or icon == (new or {}).get("icon"):
        return None
    target = (STATE if path == LOCAL else CONFIG) / "icons" / icon
    try:
        for file in {path, SHARED, LOCAL, *scan_files(CONFIG / "profiles")}:
            if file.suffix != ".toml":
                continue
            folder = (STATE if file == LOCAL else CONFIG) / "icons"
            data = tomllib.loads(text) if file == path else load(file)
            table = data.get("launchers", {})
            for kind in FIELDS:
                for item in table.get(kind, []):
                    if "icon" in item and same_file(folder / item["icon"], target):
                        return None
    except (OSError, ValueError, TypeError, AttributeError):
        return None  # A file that cannot be checked may still name this icon.
    return target if deletable_icon(target) else None


def unused_installed_icon(title):
    """Return the installed PNG that only this launcher's own recognized shortcut shows."""
    actual = inspect_entry(title)
    target = ICONS / (slug(title) + ".png")
    if not actual or actual[1]["icon"] != slug(title):
        return None
    return target if deletable_icon(target, DESKTOP / (title + ".desktop")) else None


def installed_icon_change(title, data):
    """Return (path, replaces a file) when installing this PNG changes it. Refuse a shared icon name."""
    target = safe_file(ICONS / (slug(title) + ".png"))
    if not target.exists():
        return target, False
    if same_bytes(target, data):
        return None
    users = icon_users(target, DESKTOP / (title + ".desktop"))
    require(
        not users,
        f"{', '.join(users[:3])} also uses the installed icon {slug(title)}, so it was not replaced. "
        "Choose a themed or default icon, or change that launcher first.",
    )
    return target, True


def icon_effects(row, action):
    """List the installed icons this install or uninstall deletes or replaces. Refuse conflicts."""
    title = row["name"].removeprefix("launcher:")
    if action == "remove":
        target, key = unused_installed_icon(title), "removed_icons"
    else:
        source = icon_source(row["definition"][1])
        change = installed_icon_change(title, image(source)) if source else None
        target, key = (change[0] if change and change[1] else None), "replaced_icons"
    return {key: [str(target.relative_to(HOME))]} if target else {}


def definition_id(kind, entry):
    """Identify what a launcher opens, so a review can tell when another definition would be saved."""
    fields = [kind, entry[FIELDS[kind]], entry.get("style", "tile") if kind == "tui" else ""]
    return digest(json.dumps(fields).encode())[:16]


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


def metadata(title, definition, exists, *, suggestions=None):
    actual = inspect_entry(title) if exists else None
    if not definition and not actual:
        return {}
    kind, entry = definition or actual
    reason = difference(kind, entry, actual) if exists and definition else ""
    result = {
        "custom": True,
        "definition": definition,
        "app_type": kind,
        "desired": entry.get("state", "install") if definition else "",
        "definition_id": definition_id(kind, entry),
        "description": entry[FIELDS[kind]],
        "change": reason,
        "protected": exists and not actual,
    }
    if not definition:
        result["icon_options"] = icon_options(kind, actual[1], suggestions)
    elif not result["protected"]:
        result["icon_options"] = icon_options(
            kind, entry, suggestions, saved=True, actual=actual[1] if actual else None
        )
    return result


def rewrite(path, title, kind, entry):
    """Edit, add, or remove (None) only this named array-of-tables entry. Preserve unrelated TOML."""
    data = load(path)
    table = data.setdefault("launchers", {})
    lines = config_lines(path)
    while lines and not lines[-1].strip():
        lines.pop()

    def headings(group):
        found = [i for i, name, many in config_headers(lines) if many and name == "launchers." + group]
        require(len(found) == len(table.get(group, [])), f"Edit [[launchers.{group}]] manually.")
        return found

    old_kind, index = next(
        (
            (group, i)
            for group in FIELDS
            for i, item in enumerate(table.get(group, []))
            if item.get("name") == title
        ),
        ("", 0),
    )
    if entry and kind == old_kind:
        old = table[kind][index]
        changes = {k: entry.get(k) for k in [*old, *entry] if old.get(k) != entry.get(k)}
        edit_keys(lines, headings(kind)[index], changes)
        table[kind][index] = entry
    else:
        if old_kind:
            header = headings(old_kind)[index]
            replace_block(lines, header, block_end(lines, header))
            del table[old_kind][index]
            if not table[old_kind]:
                del table[old_kind]
        if entry:
            entries = table.get(kind, [])
            names = [item["name"].casefold() for item in entries]
            index = len(names)
            if names == sorted(names):
                index = next((i for i, item in enumerate(names) if item > title.casefold()), index)
            if index < len(names):
                at = block_start(lines, headings(kind)[index])
            elif names:
                at = block_end(lines, headings(kind)[-1])
            else:
                at = section_position(lines, "launchers." + kind)
            block = [f"[[launchers.{kind}]]\n", *(f"{k} = {fmt(v)}\n" for k, v in entry.items())]
            replace_block(lines, at, at, block)
            table.setdefault(kind, []).insert(index, entry)
    if not table:
        del data["launchers"]
    return checked_config(path, lines, data)


def icon_choice(icon_mode, icon_name):
    if icon_mode is None and icon_name is not None:
        icon_mode = "theme"
    if icon_mode is None:
        return None, None
    require(icon_mode in ICON_MODES, "Choose existing, theme, or default for the launcher icon.")
    if icon_mode == "theme":
        require(
            isinstance(icon_name, str) and icon_name and icon_name == icon_name.strip(),
            "Choose a theme icon name.",
        )
        name(icon_name)
        require(not icon_name.endswith(".png"), "Use a theme icon name without a file extension.")
        return icon_mode, icon_name
    require(icon_name in (None, ""), "Leave the theme icon name blank unless using a theme icon.")
    return icon_mode, None


def save_entry(path, text, *, unused=None, resource=None, data=None):
    """Write a reviewed edit, then delete the saved icon it leaves unused. Back both up first."""
    before = read_bytes_under(HOME, path, default=None)
    backup([path, unused] if unused else [path])
    created = resource and not resource.exists()
    if created:
        save_image(resource, data)
    try:
        atomic(path, text)
    except BaseException:
        # A late failure can leave the new config in place, and it needs the new image.
        if created:
            try:
                unchanged = read_bytes_under(HOME, path, default=None) == before
            except (OSError, ValueError):
                unchanged = False
            if unchanged:
                remove_icon(resource)
        raise
    return remove_icon(unused) if unused else []


def saved_icon_file(folder, title, data):
    """Pick a free name or an identical file, so a saved icon never stands in for another image."""
    for suffix in ("", "-" + digest(data)[:10]):
        path = safe_file(folder / f"{slug(title)}{suffix}.png")
        if not path.exists() or same_bytes(path, data):
            return path
    raise ValueError(f"Another image already uses {path}. Move it, or choose a themed or default icon.")


def remember(
    cfg,
    title,
    action,
    scope,
    new=None,
    icon_data=None,
    *,
    icon_mode=None,
    icon_name=None,
    shown=None,
    check=None,
    in_effect=False,
    dry_run=False,
    expect_review=None,
):
    """Save, or only review, one custom launcher preference.

    shown is the definition in use here when the edited files have none. check validates the new text.
    in_effect also applies the icon to the installed shortcut.
    """
    path = safe_file(layer(scope))
    current = definitions(cfg).get(title) or shown
    actual = inspect_entry(title)
    icon_mode, icon_name = icon_choice(icon_mode, icon_name)
    require(action in ("install", "remove", "forget"), "Choose install, remove, or forget")
    require(
        icon_mode is None or action == "install", "Icon options apply only when saving with install."
    )
    old_kind, old = definitions(load(path)).get(title, ("", None))
    icon_data = icon_data or None
    resource = change = applies = None
    if action == "forget":
        require(old, "Choose the scope containing this preference.")
        kind, entry = old_kind, old
        text = rewrite(path, title, "", None)
        unused = unused_saved_icon(path, text, old)
    else:
        require(
            new or current or actual, "Only simple Omarchy web and terminal launchers can be captured."
        )
        require(icon_mode is None or not new, "Pass the icon when creating a launcher.")
        kind, original = new or current or actual
        require(
            all(slug(title) != slug(t) or t == title for t in definitions(cfg)),
            "Conflicting launcher icon names",
        )
        entry = {k: v for k, v in original.items() if k not in ("_local", "state")}
        validate(kind, entry)
        if action == "remove":
            entry["state"] = "remove"
        source = icon_source(original) if current and not new else None
        if not new and (icon_mode or not current):
            mode = icon_mode or "existing"
            if mode == "default":
                entry.pop("icon", None)
                source = None
            elif mode == "theme":
                entry["icon"] = icon_name
                source = None
            elif current:
                live = existing_image(original, actual[1] if actual else None)
                icon_data = image(live) if live else None
            else:
                require(
                    not entry.get("icon", "").endswith(".png"),
                    "Use a theme icon name without a file extension.",
                )
                live = ICONS / (entry.get("icon", "") + ".png")
                if live.exists():
                    icon_data = image(live)
            validate(kind, entry)
        if source and not icon_data and not original.get("_local") and path == LOCAL:
            icon_data = image(source)
        if icon_data:
            folder = (STATE if path == LOCAL else CONFIG) / "icons"
            if source and source.parent == folder and same_bytes(source, icon_data):
                resource = safe_file(source)  # Keep the saved file and its name when nothing changed.
            else:
                resource = saved_icon_file(folder, title, icon_data)
            entry["icon"] = resource.name
        text = rewrite(path, title, kind, entry)
        if check:
            check(text)
        unused = unused_saved_icon(path, text, old, entry)
        stock = (OM / "applications" / (title + ".desktop")).exists()
        applies = in_effect and action == "install" and actual and not stock
        if applies and icon_data:
            change = installed_icon_change(title, icon_data)
    removed = [str(unused.relative_to(HOME))] if unused else []
    replaced = [str(change[0].relative_to(HOME))] if change and change[1] else []
    image_id = digest(icon_data) if icon_data else ""
    # Cover everything this save reads, deletes, or replaces, so a stale review never runs.
    files = [path, DESKTOP / (title + ".desktop"), *(HOME / icon for icon in removed + replaced)]
    state = [[str(file), fingerprint(file)] for file in files]
    review = digest(json.dumps([title, action, scope, text, image_id, bool(in_effect), state]).encode())
    result = {"name": title, "scope": scope, "preference": action}
    if replaced:
        result["replaced_icons"] = replaced
    require(expect_review in (None, review), "This launcher changed after the review. Review it again.")
    if dry_run:
        if removed:
            result["removed_icons"] = removed
        return {
            **result,
            "definition": (kind, entry),
            "definition_id": definition_id(kind, entry),
            "image_id": image_id[:16],
            "review_token": review,
        }
    added = resource and (not resource.exists() or (old or {}).get("icon") != resource.name)
    if added and path != LOCAL:
        result["track_icon"] = str(resource.relative_to(HOME))
    if gone := save_entry(path, text, unused=unused, resource=resource, data=icon_data):
        result["removed_icons"] = gone
    if applies:
        saved = {**entry, "_local": True} if path == LOCAL else entry
        if update_icon(title, kind, saved):
            result["applied_icon"] = expected_icon(kind, saved)
    return result


def create(args, scopes, cfg, confirm, *, check=None):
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
    if data:
        installed_icon_change(title, data)  # Refuse a conflict before saving anything.
    result = remember(
        cfg, title, "install", scope, (kind, entry), data, check=check and partial(check, scope)
    )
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
    effects = icon_effects(row, action)
    removed = effects.get("removed_icons", [])
    if "reviewed_icons" in row:
        # Another removal in the same batch can free an icon that the reviewed plan kept.
        removed = [icon for icon in removed if icon in row["reviewed_icons"]]
    note = "".join(f" and delete its icon ~/{icon}" for icon in removed)
    note += "".join(f" and replace the icon ~/{icon}" for icon in effects.get("replaced_icons", []))
    confirm(shlex.join(args) + note)
    require(icon_effects(row, action) == effects, "The launcher icons changed during review. Try again.")
    if action == "remove":
        icons = [HOME / icon for icon in removed]
        backup([dest, *icons])
        unlink_under(HOME, dest, missing_ok=True)
        removed = [path for icon in icons for path in remove_icon(icon)]
    else:
        _, entry = row["definition"]
        source = icon_source(entry)
        icon_dest = safe_file(ICONS / (slug(title) + ".png"))
        data = image(source) if source else None
        # Render using the native installer in isolation before replacing any live files.
        with tempfile.TemporaryDirectory() as tmp:
            run(*args, env={"HOME": tmp, "XDG_DATA_HOME": tmp + "/.local/share"}, cwd=tmp)
            desktop = read_bytes_under(
                Path(tmp), Path(tmp) / ".local/share/applications" / dest.name, max_bytes=65536
            ).decode("utf-8")
        # Omarchy shortens dotted icon names, which would then show as drift.
        desktop = set_icon(desktop, expected_icon(*row["definition"]))
        backup([dest, icon_dest] if data else [dest])
        if data:
            save_image(icon_dest, data)
        atomic(dest, desktop, 0o755, root=HOME)
    refresh_desktop_database()
    result = {"action": action, "name": row["name"]}
    if removed:
        result["removed_icons"] = removed
    if "replaced_icons" in effects:
        result["replaced_icons"] = effects["replaced_icons"]
    return result


def set_icon(text, icon):
    """Replace the Icon= line of a simple launcher entry."""
    return re.sub(r"(?m)^Icon=[^\r\n]*", lambda _: "Icon=" + icon, text, count=1)


def update_icon(title, kind, entry):
    """Update only the Icon= field of a validated custom launcher, and install its captured PNG."""
    slug(title)
    dest = safe_file(DESKTOP / (title + ".desktop"))
    if not dest.exists() or not inspect_entry(title):
        return False
    if (OM / "applications" / dest.name).exists():
        return False
    target_icon = expected_icon(kind, entry)
    source = icon_source(entry)
    icon_dest = data = None
    if source:
        try:
            data = image(source)
        except (OSError, ValueError):
            return False  # The plan already reports a missing or invalid icon.
        change = installed_icon_change(title, data)
        icon_dest = change[0] if change else None
    raw = read_bytes_under(HOME, dest, max_bytes=65536).decode("utf-8")
    text = set_icon(raw, target_icon)
    if text == raw and not icon_dest:
        return False
    backup([dest, icon_dest] if icon_dest else [dest])
    if icon_dest:
        save_image(icon_dest, data)
    atomic(dest, text, 0o755, root=HOME)
    refresh_desktop_database()
    return True

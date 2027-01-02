#!/usr/bin/env python3
"""Render and check the Omasync bar widget or panel offscreen without opening a window."""

import argparse
import json
import os
import re
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import quote

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
PNG_KEEP_CHUNKS = {b"IHDR", b"PLTE", b"tRNS", b"IDAT", b"IEND", b"sRGB", b"gAMA", b"cHRM", b"iCCP"}
HEADLESS_DROP_ENV = (
    "WAYLAND_DISPLAY",
    "WAYLAND_SOCKET",
    "DISPLAY",
    "XAUTHORITY",
    "HYPRLAND_INSTANCE_SIGNATURE",
    "DBUS_SESSION_BUS_ADDRESS",
    "DBUS_SESSION_BUS_PID",
    "QT_QPA_PLATFORMTHEME",
    "QT_STYLE_OVERRIDE",
    "QT_IM_MODULE",
    "OMARCHY_LANGUAGE_FILE",
)
BENIGN_OFFSCREEN_LOGS = (
    "HYPRLAND_INSTANCE_SIGNATURE",
    "setting window masks",
)
QML_DIAGNOSTIC_PATTERNS = (
    "TypeError",
    "ReferenceError",
    "SyntaxError",
    "Binding loop",
    "Cannot assign",
    "Unable to assign",
    "is not a type",
    "unavailable",
    "Syntax error",
)

KEYBOARD_PANEL_SHIM = """import QtQuick
import qs.Commons
import qs.Commons as Commons

// Offscreen replacement for Omarchy's layer-shell KeyboardPanel.
// Matches KeyboardPanel's public API and BorderSurface card layout without PanelWindow.
// Does not simulate Wayland layer-shell keyboard focus or small-screen size caps.
Item {
  id: root

  required property Item anchorItem
  required property QtObject bar
  property var owner: null
  property int margin: Style.gapsOut
  property int padding: Style.spacing.popupPadding
  property int contentWidth: Style.space(280)
  property int contentHeight: Style.space(200)
  property real drawnHeight: contentHeight
  property var borderSpec: Border.surfaceSpec("popups", "border", Commons.Color.popups.border, Math.max(1, Style.space(2)))
  property bool centerOnBar: false
  property bool open: false
  property int gap: Style.gapsOut
  property bool popoutSwitching: false
  property bool popoutSwitchClosing: false
  property bool yielding: false
  property Item focusTarget: null
  default property alias contentItem: contentHolder.children
  property Component content: null
  property bool contentRequested: false
  readonly property Item loadedContent: contentLoader.item
  readonly property real loadedContentHeight: contentLoader.item ? contentLoader.item.implicitHeight : 0
  readonly property real verticalContentInset: padding * 2 + Border.top(borderSpec) + Border.bottom(borderSpec)

  visible: open
  width: contentWidth
  height: contentHeight

  function ensureContent() {
    if (content) contentRequested = true
    return contentLoader.item
  }

  function close() {
    if (owner && "close" in owner) owner.close()
    else root.open = false
  }

  function fittedContentWidth(w, cap) {
    var desired = Math.max(1, Number(w) || 1)
    if (cap !== undefined && Number(cap) > 0) desired = Math.min(desired, Number(cap))
    return Math.round(desired)
  }

  function fittedContentHeight(h, cap) {
    var desired = Math.max(verticalContentInset, (Number(h) || 0) + verticalContentInset)
    if (cap !== undefined && Number(cap) > 0) desired = Math.min(desired, Number(cap))
    return Math.round(desired)
  }

  function cappedContentHeight(h) {
    return Math.round(Math.max(padding * 2, Number(h) || padding * 2))
  }

  BorderSurface {
    id: card
    anchors.fill: parent
    color: Commons.Color.popups.background
    borderSpec: root.borderSpec
    padding: root.padding
    radius: Style.cornerRadius

    Item {
      id: contentHolder
      anchors.top: parent.top
      anchors.left: parent.left
      width: root.contentWidth - card.contentLeftInset - card.contentRightInset
      height: root.contentHeight - card.contentTopInset - card.contentBottomInset
      LayoutMirroring.enabled: Commons.I18n.rightToLeft
      LayoutMirroring.childrenInherit: true
      anchors.topMargin: card.contentTopInset
      anchors.leftMargin: card.contentLeftInset

      Loader {
        id: contentLoader
        anchors.fill: parent
        focus: true
        active: !!root.content && (root.open || root.contentRequested)
        sourceComponent: root.content
      }
    }
  }
}
"""


def parse_property(spec):
    """Parse a KEY=VALUE property override using JSON values with string fallback."""
    if "=" not in spec:
        raise ValueError(f"--set takes property=value, like --set preview=dirty (got {spec!r})")
    key, raw = spec.split("=", 1)
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
        raise ValueError(f"Invalid property name in --set: {key!r}")
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        value = raw
    return key, value


def headless_env(home, runtime_dir, base_env=None, omarchy_path=None):
    """Return an environment that forces Qt/Quickshell offscreen with no compositor or bus access."""
    source = os.environ if base_env is None else base_env
    env = {k: v for k, v in source.items() if k not in HEADLESS_DROP_ENV and not k.startswith("GIT_")}
    home_path = Path(home)
    env["HOME"] = str(home_path)
    env["XDG_CONFIG_HOME"] = str(home_path / ".config")
    env["XDG_DATA_HOME"] = str(home_path / ".local/share")
    env["XDG_STATE_HOME"] = str(home_path / ".local/state")
    env["XDG_CACHE_HOME"] = str(home_path / ".cache")
    env["XDG_RUNTIME_DIR"] = str(runtime_dir)
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    if omarchy_path is not None:
        env.setdefault("OMARCHY_PATH", str(omarchy_path))
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["QT_QUICK_BACKEND"] = "software"
    return env


def supported_languages(omarchy_path):
    """Return the set of Omarchy language codes from locales.json when present."""
    locales_path = omarchy_path / "default/i18n/locales.json"
    if not locales_path.is_file():
        return None
    try:
        data = json.loads(locales_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return set(data) if isinstance(data, dict) else None


def resolve_theme_dir(theme, real_home, omarchy_path):
    """Find a theme directory containing colors.toml using deterministic stock defaults."""
    if theme is None:
        stock = omarchy_path / "themes/miasma"
        return stock if (stock / "colors.toml").is_file() else None
    if not theme.strip():
        raise ValueError("--theme must name a theme or directory containing colors.toml.")
    if theme.strip().lower() == "current":
        current = real_home / ".local/state/omarchy/current/theme"
        if (current / "colors.toml").is_file():
            return current
        raise ValueError("No current theme with a colors.toml.")
    candidates = [Path(theme)]
    slug = re.sub(r"[\s_]+", "-", theme.strip().lower())
    if re.fullmatch(r"[a-z0-9][a-z0-9-]*", slug):
        candidates.extend(
            [
                omarchy_path / "themes" / slug,
                real_home / ".config/omarchy/themes" / slug,
            ]
        )
    for candidate in candidates:
        if (candidate / "colors.toml").is_file():
            return candidate
    raise ValueError(f"No theme {theme!r} with a colors.toml.")


def _ensure_safe_dir(root, rel_parts):
    """Ensure every directory component under root exists as a real directory, never a symlink."""
    root_resolved = root.resolve()
    cur = root
    for part in rel_parts:
        cur = cur / part
        if cur.is_symlink():
            raise ValueError(f"Refusing symlink in disposable home: {cur}")
        if cur.exists() and not cur.is_dir():
            raise ValueError(f"Expected directory in disposable home: {cur}")
        cur.mkdir(exist_ok=True)
        if not cur.resolve().is_relative_to(root_resolved):
            raise ValueError(f"Path escapes disposable home: {cur}")
    return cur


def _ensure_safe_file(root, directory, name):
    """Ensure a target file inside directory is not a symlink or directory before writing/unlinking."""
    target = directory / name
    if target.is_symlink():
        raise ValueError(f"Refusing symlink in disposable home: {target}")
    if target.is_dir():
        raise ValueError(f"Expected file in disposable home: {target}")
    if not target.parent.resolve().is_relative_to(root.resolve()):
        raise ValueError(f"Path escapes disposable home: {target}")
    return target


def populate_home(
    fake_home,
    real_home,
    omarchy_path,
    theme=None,
    language=None,
    *,
    apply_defaults=True,
):
    """Apply theme and language settings into a disposable home without reading personal dotfiles."""
    if theme is not None or apply_defaults:
        theme_dir = resolve_theme_dir(theme, real_home, omarchy_path)
        if theme_dir is not None:
            dst_theme = _ensure_safe_dir(fake_home, (".local", "state", "omarchy", "current", "theme"))
            for name in ("colors.toml", "shell.toml"):
                dst_file = _ensure_safe_file(fake_home, dst_theme, name)
                src = theme_dir / name
                if src.is_file():
                    shutil.copy2(src, dst_file)
                elif dst_file.exists():
                    dst_file.unlink()
    if language is not None:
        locales = supported_languages(omarchy_path)
        if locales is not None:
            if language not in locales:
                raise ValueError(f"Unsupported Omarchy language code: {language!r}")
        elif not re.fullmatch(r"[a-z]{2,3}(-[A-Za-z0-9]+)?", language):
            raise ValueError(f"Invalid language code: {language!r}")
        dst_config = _ensure_safe_dir(fake_home, (".config", "omarchy"))
        dst_lang = _ensure_safe_file(fake_home, dst_config, "language")
        dst_lang.write_text(f"{language}\n", encoding="utf-8")
    elif apply_defaults:
        dst_config = _ensure_safe_dir(fake_home, (".config", "omarchy"))
        dst_lang = _ensure_safe_file(fake_home, dst_config, "language")
        dst_lang.write_text("en\n", encoding="utf-8")


def strip_png_metadata(path):
    """Remove non-rendering metadata chunks from a PNG file in place."""
    raw = Path(path).read_bytes()
    if not raw.startswith(PNG_SIGNATURE):
        return
    out = bytearray(PNG_SIGNATURE)
    pos = len(PNG_SIGNATURE)
    saw_iend = False
    while pos + 12 <= len(raw):
        length = struct.unpack(">I", raw[pos : pos + 4])[0]
        end = pos + 12 + length
        if end > len(raw):
            return
        chunk_type = raw[pos + 4 : pos + 8]
        if chunk_type in PNG_KEEP_CHUNKS:
            out.extend(raw[pos:end])
        pos = end
        if chunk_type == b"IEND":
            saw_iend = True
            break
    if saw_iend:
        Path(path).write_bytes(bytes(out))


def plugin_entry(plugin_dir):
    """Return the validated barWidget entry point path from manifest.json."""
    manifest_path = plugin_dir / "manifest.json"
    if not manifest_path.is_file():
        raise ValueError(f"Missing manifest.json in {plugin_dir}")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON in {manifest_path}: {exc}") from None
    entry_points = manifest.get("entryPoints") if isinstance(manifest, dict) else None
    entry = entry_points.get("barWidget") if isinstance(entry_points, dict) else None
    if not isinstance(entry, str) or not entry:
        raise ValueError(f"{manifest_path} has no entryPoints.barWidget")
    if Path(entry).is_absolute() or ".." in Path(entry).parts:
        raise ValueError(f"Invalid entryPoints.barWidget path: {entry!r}")
    target = (plugin_dir / entry).resolve()
    if not target.is_file() or not target.is_relative_to(plugin_dir.resolve()):
        raise ValueError(f"Entry point file not found: {entry!r}")
    return target


def build_shell_qml(component_path, shot_path, props, panel_mode, timeout_sec=20, delay_ms=0):
    """Build the offscreen Quickshell harness for either the bar widget or panel card."""
    component_url = "file://" + quote(str(component_path), safe="/")
    url_json = json.dumps(component_url)
    shot_json = json.dumps(str(shot_path))
    props_json = json.dumps(props)
    win_width = 640
    win_height = "600" if panel_mode else "Style.bar.sizeHorizontal + 16"
    panel_flag = "true" if panel_mode else "false"
    max_wait_ms = max(1500, (timeout_sec - 3) * 1000)
    return f"""import QtQuick
import Quickshell
import qs.Commons
import qs.Commons as Commons

ShellRoot {{
  id: root
  property var widget
  property var panelItem
  property int step: 0
  property double startedAt: 0
  property double readyAt: 0
  property bool capturing: false

  function emitError(text) {{
    var lines = String(text || "").split(/\\r?\\n/)
    var emitted = false
    for (var i = 0; i < lines.length; i++) {{
      var line = lines[i].trim()
      if (line.length > 0) {{
        console.log("PREVIEW_ERROR " + line)
        emitted = true
      }}
    }}
    if (!emitted) console.log("PREVIEW_ERROR unknown error")
  }}

  function failAndQuit(text) {{
    captureTimer.stop()
    emitError(text)
    Qt.quit()
  }}

  function panelReady() {{
    if (!root.panelItem || !root.panelItem.loadedContent) return false
    var s = root.widget ? root.widget.summary : null
    return !!(s && (s.configured !== undefined || s.error))
  }}

  function captureNow() {{
    if (root.capturing) return
    root.capturing = true
    captureTimer.stop()
    var target = {panel_flag} ? panelHost : frame
    var ok = target.grabToImage(function(result) {{
      if (!result || !result.saveToFile({shot_json})) {{
        failAndQuit("could not save offscreen screenshot")
        return
      }}
      if ({panel_flag}) {{
        console.log("PREVIEW_SAVED " + Math.round(target.width) + "x" + Math.round(target.height) + " " + Math.round(target.width) + "x" + Math.round(target.height))
      }} else {{
        console.log("PREVIEW_SAVED " + Math.round(root.widget.width) + "x" + Math.round(root.widget.height) + " " + Math.round(root.widget.implicitWidth) + "x" + Math.round(root.widget.implicitHeight))
      }}
      Qt.quit()
    }})
    if (!ok) {{
      failAndQuit("grabToImage failed for target")
    }}
  }}

  FloatingWindow {{
    id: win
    implicitWidth: {win_width}
    implicitHeight: {win_height}
    color: Commons.Color.background

    Rectangle {{
      id: frame
      visible: !{panel_flag}
      anchors.centerIn: parent
      width: root.widget ? Math.min(600, Math.max(120, root.widget.width + 64)) : 600
      height: Style.bar.sizeHorizontal + 8
      color: (Commons.Color.bar && Commons.Color.bar.background) ? Commons.Color.bar.background : "#16161e"
      Item {{ id: host; anchors.centerIn: parent; width: frame.width - 16; height: Style.bar.sizeHorizontal }}
    }}

    Item {{
      id: panelHost
      visible: {panel_flag}
      anchors.centerIn: parent
      width: root.panelItem ? root.panelItem.width : Style.space(526)
      height: root.panelItem ? root.panelItem.height : Style.space(484)
    }}
  }}

  Timer {{
    id: captureTimer
    interval: 100
    repeat: true
    running: true
    onTriggered: {{
      if (root.step === 0) {{
        root.startedAt = Date.now()
        var component = Qt.createComponent({url_json})
        if (component.status !== Component.Ready) {{
          failAndQuit(component.errorString())
          return
        }}
        root.widget = component.createObject(host, {{ moduleName: "preview", height: Style.bar.sizeHorizontal }})
        if (!root.widget) {{
          failAndQuit("could not create the widget: " + component.errorString())
          return
        }}
        root.widget.anchors.verticalCenter = host.verticalCenter
        root.widget.anchors.right = host.right
        var sets = {props_json}
        for (var key in sets) {{
          if (!(key in root.widget)) {{
            failAndQuit("--set " + key + ": the widget has no property " + key)
            return
          }}
          try {{
            root.widget[key] = sets[key]
          }} catch (err) {{
            failAndQuit("--set " + key + ": " + err)
            return
          }}
        }}
        if ({panel_flag}) {{
          if (typeof root.widget.open === "function") root.widget.open()
          for (var i = 0; i < root.widget.children.length; i++) {{
            var child = root.widget.children[i]
            if (child && typeof child.ensureContent === "function") {{
              root.panelItem = child
              child.parent = panelHost
              child.x = 0
              child.y = 0
              break
            }}
          }}
          if (!root.panelItem) {{
            failAndQuit("widget has no KeyboardPanel child to capture")
            return
          }}
        }}
        root.step = 1
        return
      }}

      var now = Date.now()
      if ({panel_flag}) {{
        if (root.readyAt === 0 && root.panelReady()) {{
          root.readyAt = now
        }}
        if (root.readyAt > 0 && now - root.readyAt >= {max(150, delay_ms)}) {{
          captureNow()
          return
        }}
        if (root.readyAt === 0 && now - root.startedAt >= {max_wait_ms}) {{
          failAndQuit("panel did not finish loading before capture")
          return
        }}
      }} else {{
        if (root.step >= 3 && now - root.startedAt >= {250 + delay_ms}) {{
          captureNow()
          return
        }}
      }}
      root.step++
    }}
  }}
}}
"""


def collect_problems(log_text, plugin_dir, implicit="", panel_mode=False, include_general=False):
    """Extract plugin warnings/errors and layout issues from Quickshell output."""
    plugin_markers = (str(plugin_dir), quote(str(plugin_dir), safe="/"))
    problems = []
    seen = set()

    def add(msg):
        if msg and msg not in seen:
            seen.add(msg)
            problems.append(msg)

    for line in log_text.splitlines():
        if "PREVIEW_ERROR " in line:
            add(line.split("PREVIEW_ERROR ", 1)[1].strip())
            continue
        if not re.search(r"\b(WARN|ERROR)\b", line):
            continue
        if any(benign in line for benign in BENIGN_OFFSCREEN_LOGS):
            continue
        if any(marker in line for marker in plugin_markers) or any(
            pattern in line for pattern in QML_DIAGNOSTIC_PATTERNS
        ):
            add(re.sub(r"^ *(WARN|ERROR)[^:]*: ", "", line).strip())
    if include_general and not problems:
        for line in log_text.splitlines():
            if not re.search(r"\b(WARN|ERROR)\b", line):
                continue
            if any(benign in line for benign in BENIGN_OFFSCREEN_LOGS):
                continue
            add(re.sub(r"^ *(WARN|ERROR)[^:]*: ", "", line).strip())
    if not panel_mode and implicit and (implicit.startswith("0x") or implicit.endswith("x0")):
        add(
            f"the widget's implicit size is {implicit}, so the bar gives it no room and it draws over its neighbors"
        )
    return problems[:20]


def prepare_config(work, omarchy_path, shell_qml):
    """Create a temporary Quickshell config using real Omarchy modules and the offscreen panel shim."""
    shell_dir = omarchy_path / "shell"
    if not (shell_dir / "Ui").is_dir():
        raise ValueError(f"Omarchy shell QML modules not found under {shell_dir}")
    cfg = work / "config"
    cfg.mkdir()
    for item in shell_dir.iterdir():
        if item.name in ("shell.qml", "Ui"):
            continue
        (cfg / item.name).symlink_to(item)
    ui = cfg / "Ui"
    ui.mkdir()
    for item in (shell_dir / "Ui").iterdir():
        if item.name == "KeyboardPanel.qml":
            continue
        (ui / item.name).symlink_to(item)
    (ui / "KeyboardPanel.qml").write_text(KEYBOARD_PANEL_SHIM, encoding="utf-8")
    (cfg / "shell.qml").write_text(shell_qml, encoding="utf-8")
    return cfg


def _kill_process_group(pid):
    try:
        os.killpg(pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def run_quickshell(cmd, env, timeout, drain_timeout=1.0):
    """Run Quickshell in its own process group and clean up the whole group on exit or timeout."""
    with tempfile.TemporaryFile() as log_file:
        proc = subprocess.Popen(
            cmd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=log_file,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        timed_out = False
        try:
            try:
                proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                timed_out = True
                _kill_process_group(proc.pid)
                try:
                    proc.wait(timeout=drain_timeout)
                except subprocess.TimeoutExpired:
                    pass
        finally:
            _kill_process_group(proc.pid)
            if proc.poll() is None:
                try:
                    proc.wait(timeout=drain_timeout)
                except subprocess.TimeoutExpired:
                    pass
        log_file.seek(0)
        raw = log_file.read()
    return timed_out, proc.returncode, raw.decode("utf-8", errors="replace")


def write_output_png(src_path, out_path):
    """Write the verified PNG to out_path atomically without following symlinks."""
    if out_path is None:
        fd, tmp_name = tempfile.mkstemp(suffix=".png", prefix="look-")
        os.close(fd)
        target = Path(tmp_name)
        shutil.copyfile(src_path, target)
        return target
    if out_path.is_symlink():
        raise ValueError(f"--out must not be a symlink: {out_path}")
    if out_path.is_dir():
        raise ValueError(f"--out points to a directory: {out_path}")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(suffix=".png", prefix=".look-", dir=out_path.parent)
    os.close(fd)
    tmp_target = Path(tmp_name)
    try:
        shutil.copyfile(src_path, tmp_target)
        os.replace(tmp_target, out_path)
    except BaseException:
        tmp_target.unlink(missing_ok=True)
        raise
    return out_path


def build_parser():
    parser = argparse.ArgumentParser(
        description="Render and check an Omarchy shell plugin offscreen without opening a window.",
        epilog=(
            "Uses deterministic stock theme/language defaults so personal dotfiles are not read. "
            "The offscreen KeyboardPanel shim does not simulate Wayland layer-shell keyboard focus "
            "or small-screen size caps."
        ),
    )
    parser.add_argument("plugin", nargs="?", default=".", help="Plugin directory (default: .)")
    parser.add_argument(
        "--set",
        dest="sets",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="Set a widget property before capture (repeatable)",
    )
    parser.add_argument(
        "--panel",
        action="store_true",
        help="Open and capture the popup panel instead of the bar widget",
    )
    parser.add_argument("--out", help="Output PNG file path (default: temp file)")
    parser.add_argument(
        "--theme",
        help="Theme name, directory containing colors.toml, or 'current' (default: stock miasma)",
    )
    parser.add_argument("--language", help="Omarchy language code (default: en)")
    parser.add_argument(
        "--home",
        help="Use a disposable fixture home directory instead of an empty one (must not be $HOME)",
    )
    parser.add_argument(
        "--delay",
        type=int,
        default=0,
        help="Extra milliseconds to wait after the widget or panel is ready",
    )
    parser.add_argument("--timeout", type=int, default=20, help="Quickshell timeout in seconds")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    real_home = Path.home().resolve()
    try:
        plugin_dir = Path(args.plugin).resolve()
        entry = plugin_entry(plugin_dir)
        props = dict(parse_property(spec) for spec in args.sets)
        if args.timeout < 1:
            raise ValueError("--timeout must be at least 1 second.")
        if args.delay < 0:
            raise ValueError("--delay must be 0 or greater.")
        if args.delay >= args.timeout * 1000:
            raise ValueError("--delay must be shorter than --timeout.")
        out_path = None
        if args.out is not None:
            if not args.out.strip():
                raise ValueError("--out must be a file path.")
            out_path = Path(args.out).expanduser()
            if not out_path.is_absolute():
                out_path = Path.cwd() / out_path
            if out_path.is_symlink():
                raise ValueError(f"--out must not be a symlink: {out_path}")
            if out_path.is_dir():
                raise ValueError(f"--out points to a directory: {out_path}")
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 2

    quickshell = shutil.which("quickshell")
    if not quickshell:
        print("quickshell is required to render the plugin offscreen.", file=sys.stderr)
        return 1

    omarchy_path = Path(os.environ.get("OMARCHY_PATH", "/usr/share/omarchy"))

    with tempfile.TemporaryDirectory(prefix="omasync-look-", ignore_cleanup_errors=True) as tmp:
        work = Path(tmp)
        runtime_dir = work / "runtime"
        runtime_dir.mkdir(mode=0o700)
        try:
            if args.home is not None:
                if not args.home.strip():
                    raise ValueError("--home must be a directory path.")
                src_home = Path(args.home).expanduser().resolve()
                if src_home == real_home:
                    raise ValueError("--home must be a disposable directory, not your real home.")
                if not src_home.is_dir():
                    raise ValueError(f"--home directory not found: {src_home}")
                if args.theme is not None or args.language is not None:
                    run_home = work / "home"
                    shutil.copytree(src_home, run_home, symlinks=True)
                    populate_home(
                        run_home,
                        real_home,
                        omarchy_path,
                        theme=args.theme,
                        language=args.language,
                        apply_defaults=False,
                    )
                else:
                    run_home = src_home
            else:
                run_home = work / "home"
                run_home.mkdir()
                populate_home(
                    run_home,
                    real_home,
                    omarchy_path,
                    theme=args.theme,
                    language=args.language,
                    apply_defaults=True,
                )
            shot_path = work / "shot.png"
            shell_qml = build_shell_qml(
                entry,
                shot_path,
                props,
                args.panel,
                timeout_sec=args.timeout,
                delay_ms=args.delay,
            )
            cfg = prepare_config(work, omarchy_path, shell_qml)
        except (OSError, ValueError) as error:
            print(str(error), file=sys.stderr)
            return 2

        env = headless_env(run_home, runtime_dir, omarchy_path=omarchy_path)
        timed_out, returncode, log_text = run_quickshell(
            [quickshell, "-n", "-p", str(cfg), "--no-color"], env, args.timeout
        )
        if timed_out:
            print(f"Timed out after {args.timeout}s waiting for offscreen preview.", file=sys.stderr)
            for problem in collect_problems(
                log_text, plugin_dir, panel_mode=args.panel, include_general=True
            ):
                print(problem, file=sys.stderr)
            return 1

        match = re.search(r"PREVIEW_SAVED (\d+x\d+) (\d+x\d+)", log_text)
        size, implicit = (match.group(1), match.group(2)) if match else ("", "")
        problems = collect_problems(log_text, plugin_dir, implicit=implicit, panel_mode=args.panel)

        if returncode != 0 or not match or not shot_path.is_file() or shot_path.stat().st_size == 0:
            print("The widget didn't render.", file=sys.stderr)
            for problem in collect_problems(
                log_text, plugin_dir, implicit=implicit, panel_mode=args.panel, include_general=True
            ):
                print(problem, file=sys.stderr)
            if returncode != 0:
                print(f"quickshell exited with status {returncode}", file=sys.stderr)
            return 1

        final_src = shot_path
        scaled = False
        magick = shutil.which("magick")
        if not args.panel and magick:
            scaled_path = work / "scaled.png"
            try:
                res = subprocess.run(
                    [magick, str(shot_path), "-resize", "200%", "-strip", str(scaled_path)],
                    env=env,
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    timeout=15,
                    check=False,
                )
            except subprocess.TimeoutExpired:
                res = None
            if (
                res is not None
                and res.returncode == 0
                and scaled_path.is_file()
                and scaled_path.stat().st_size > 0
            ):
                final_src = scaled_path
                scaled = True

        strip_png_metadata(final_src)
        try:
            written = write_output_png(final_src, out_path)
        except (OSError, ValueError) as error:
            print(str(error), file=sys.stderr)
            return 1

    print(f"screenshot: {written}")
    if args.panel:
        print(f"panel: {size or 'unknown'}")
    else:
        suffix = ", shown at 2x on a strip of bar" if scaled else " on a strip of bar"
        print(f"widget: {size or 'unknown'}{suffix}")
    if problems:
        print("problems:")
        for problem in problems:
            print(problem)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

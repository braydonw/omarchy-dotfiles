"""Unified credential scanning, PNG icon validation, incoming path checks, and remote validation."""

import json
import os
import re
import shutil
import subprocess
import zlib
from pathlib import Path
from urllib.parse import urlsplit

from common import clean, require, run, scrubbed_git_env

MAX_OBJECT_BYTES = 2 * 1024 * 1024
MAX_TOTAL_BYTES = 16 * 1024 * 1024
MAX_ICON_BYTES = 512 * 1024
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
DISALLOWED_PNG_CHUNKS = frozenset({b"tEXt", b"iTXt", b"zTXt", b"eXIf"})
LAUNCHER_ICON_PATH_RE = re.compile(r"^\.config/omasync/icons/[^/\x00]+\.png$")

# Omarchy bar sections from /usr/share/omarchy/shell/Commons/Util.qml
BAR_SECTIONS = ("left", "centerBegin", "center", "centerEnd", "right", "tray")

# Linear-time byte token regex (no unbounded leading character classes before literal anchors).
TOKEN_PATTERN = re.compile(
    rb"(?P<private_key>-----BEGIN [^\r\n]{0,64}PRIVATE KEY-----)"
    rb"|(?P<putty_private_key>PuTTY-User-Key-File-)"
    rb"|(?P<age_secret_key>AGE-SECRET-KEY-(?:PQ-)?1[A-Z0-9]{10,})"
    rb"|(?P<github_pat>github_pat_[A-Za-z0-9_]{20,})"
    rb"|(?P<github_token>gh[pousr]_[A-Za-z0-9_]{20,})"
    rb"|(?P<gitlab_token>glpat-[A-Za-z0-9_-]{20,})"
    rb"|(?P<aws_access_key>\bAKIA[0-9A-Z]{16}\b)"
    rb"|(?P<anthropic_key>sk-ant-[A-Za-z0-9_-]{20,})"
    rb"|(?P<openai_key>sk-proj-[A-Za-z0-9_-]{20,})"
    rb"|(?P<openrouter_key>sk-or-v1-[A-Za-z0-9_-]{20,})"
    rb"|(?P<stripe_live_key>sk_live_[A-Za-z0-9]{16,})"
    rb"|(?P<api_secret_key>sk-[A-Za-z0-9_-]{32,})"
    rb"|(?P<xai_key>xai-[A-Za-z0-9_-]{20,})"
    rb"|(?P<huggingface_token>hf_[A-Za-z0-9]{20,})"
    rb"|(?P<slack_token>xox[baprs]-[A-Za-z0-9-]{10,})"
    rb"|(?P<google_api_key>AIza[0-9A-Za-z_-]{35})"
    rb"|(?P<google_oauth_secret>GOCSPX-[0-9A-Za-z_-]{20,})"
    rb"|(?P<digitalocean_token>dop_v1_[0-9a-f]{64})"
    rb"|(?P<pypi_token>pypi-AgEIcHlwaS5vcmc[A-Za-z0-9_-]{20,})"
    rb"|(?P<webhook_url>https://(?:discord(?:app)?\.com/api/webhooks/\d+/[A-Za-z0-9_-]+"
    rb"|hooks\.slack\.com/services/T[A-Z0-9]+/B[A-Z0-9]+/[A-Za-z0-9]+"
    rb"|[^\s/]{1,128}\.webhook\.office\.com/webhookb2/[^\s]+))"
    rb"|(?P<sentry_dsn>https://[0-9a-f]{16,}@[^\s/]{0,128}sentry\.io/\d+)"
    rb"|(?P<jwt>\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b)"
)

CREDENTIALED_URL_RE = re.compile(
    rb"\b(?:https?|ssh|ftp|postgres(?:ql)?|mysql|redis|amqp|mongodb(?:\+srv)?|smtp|imap|ldap)://"
    rb"[^/\s:@\"']{0,128}:[^/\s@\"']{1,256}@[^/\s\"']+"
)

ASSIGNMENT_RE = re.compile(
    r"""(?:^|(?<=[\s"'`,;({\[]))(?:export[ \t]+)?"""
    r"""([A-Za-z0-9_.-]*(?:[_-]?(?:TOKEN|SECRET|KEY|PASSWORD|PASSWD|PASSPHRASE|DSN|WEBHOOK)))"""
    r"""["']?[ \t]*([=:])[ \t]*"""
    r"""(?:"((?:\\.|[^"\\\r\n])*)"|'([^'\r\n]*)'|`([^`\r\n]*)`|"""
    r"""(\$\([^)\r\n]+\)(?=$|[\s,;}\])])|\$\{[^}\r\n]+\}[^\s"'`,;}\])]*|[^\s"'`,;}\])]+))""",
    re.IGNORECASE,
)

ENV_INDIRECTION_RE = re.compile(
    r"^\$(?:[A-Za-z_][A-Za-z0-9_]*|\{[A-Za-z_][A-Za-z0-9_]*\}|\([^)\r\n]+\))$"
)

INDIRECTION_PREFIXES = (
    "`",
    "op://",
    "op ",
    "bw:",
    "bw ",
    "pass ",
    "secret-tool",
    "keyring",
    "env:",
    "file:",
    "%{",
    "{{",
)

PLACEHOLDER_VALUES = frozenset(
    {
        "none",
        "null",
        "nil",
        "true",
        "false",
        "changeme",
        "change-me",
        "change_me",
        "placeholder",
        "example",
        "dummy",
        "test",
        "testing",
        "sample",
        "redacted",
        "unset",
        "todo",
        "fixme",
        "empty",
        "default",
        "optional",
        "password",
        "secret",
        "token",
        "my_secret",
        "my-secret",
        "my_password",
        "my-password",
        "my_token",
        "my-token",
        "my_api_key",
        "my-api-key",
    }
)

SHELL_STARTUP_PATHS = frozenset(
    {
        ".bashrc",
        ".bash_profile",
        ".profile",
        ".zshrc",
        ".zprofile",
        ".config/fish/config.fish",
    }
)

AI_AGENT_DIRS = frozenset({".claude", ".agents", ".codex", ".gemini", ".cursor"})
AI_AGENT_FILES = frozenset({"CLAUDE.md", "AGENTS.md", "SKILL.md"})
MCP_CONFIG_RE = re.compile(r"^mcp.*\.json$", re.IGNORECASE | re.DOTALL)
SCP_REMOTE_RE = re.compile(
    r"^(?P<user>[A-Za-z0-9._-]+)@(?P<host>[A-Za-z0-9][A-Za-z0-9.-]*):(?P<path>[^\s]+)$"
)
GITHUB_SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9._-]{1,100}$")
GITHUB_HOSTS = frozenset({"github.com", "ssh.github.com", "www.github.com"})
NON_SECRET_KEY_NAMES = frozenset(
    {
        "key",
        "primary_key",
        "foreign_key",
        "sort_key",
        "cache_key",
        "public_key",
        "pubkey",
        "ssh_public_key",
        "hotkey",
        "bind_key",
        "modifier_key",
        "map_key",
        "key_name",
        "layout_key",
    }
)


def redact_url(url: str) -> str:
    """Redact any embedded userinfo from URLs before printing in error messages."""
    return clean(re.sub(r"([a-zA-Z][a-zA-Z0-9+.-]*://)[^/\s@]+@", r"\1***@", str(url)))


def is_safe_launcher_icon_path(path: str) -> bool:
    return bool(LAUNCHER_ICON_PATH_RE.fullmatch(path)) and ".." not in path.split("/")


def validate_png_icon(data: bytes) -> tuple[bool, str]:
    """Validate PNG structure, size <= 512 KiB, dimensions, CRCs, and absence of metadata chunks."""
    if len(data) > MAX_ICON_BYTES:
        return False, "PNG exceeds 512 KiB"
    if len(data) < 33 or not data.startswith(PNG_SIGNATURE):
        return False, "Invalid PNG signature"
    offset = 8
    first = True
    saw_iend = False
    while offset < len(data):
        if offset + 12 > len(data):
            return False, "Truncated PNG chunk"
        length = int.from_bytes(data[offset : offset + 4], "big")
        chunk_type = data[offset + 4 : offset + 8]
        if not all(65 <= b <= 90 or 97 <= b <= 122 for b in chunk_type):
            return False, "Invalid PNG chunk type"
        payload_start = offset + 8
        payload_end = payload_start + length
        crc_end = payload_end + 4
        if crc_end > len(data):
            return False, "Truncated PNG payload"
        payload = data[payload_start:payload_end]
        expected_crc = int.from_bytes(data[payload_end:crc_end], "big")
        actual_crc = zlib.crc32(chunk_type + payload) & 0xFFFFFFFF
        if actual_crc != expected_crc:
            return False, "Invalid PNG chunk CRC"
        if first:
            if chunk_type != b"IHDR" or length != 13:
                return False, "Missing PNG IHDR"
            width = int.from_bytes(payload[0:4], "big")
            height = int.from_bytes(payload[4:8], "big")
            if not (0 < width <= 4096 and 0 < height <= 4096):
                return False, "Invalid PNG dimensions"
            first = False
        if chunk_type in DISALLOWED_PNG_CHUNKS:
            return False, f"Disallowed PNG metadata chunk: {chunk_type.decode('ascii')}"
        offset = crc_end
        if chunk_type == b"IEND":
            if length != 0:
                return False, "Invalid PNG IEND"
            saw_iend = True
            break
    if not saw_iend or offset != len(data):
        return False, "Trailing or missing PNG IEND"
    return True, ""


def _is_placeholder(raw_value: str) -> bool:
    val = raw_value.strip().rstrip(",;").strip()
    if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"', "`"):
        val = val[1:-1].strip()
    if len(val) < 4:
        return True
    low = val.lower()
    if low in PLACEHOLDER_VALUES:
        return True
    if any(val.startswith(prefix) for prefix in INDIRECTION_PREFIXES):
        return True
    if ENV_INDIRECTION_RE.fullmatch(val) or "org.freedesktop." in low:
        return True
    if (val.startswith("<") and val.endswith(">")) or (val.startswith("[") and val.endswith("]")):
        return True
    if low.startswith(("your_", "your-", "replace_", "replace-", "insert_", "insert-")):
        return True
    return set(val) <= {"*", "x", "X", ".", "-", "_"}


def _credentialed_url_is_placeholder(raw_match: bytes) -> bool:
    try:
        text = raw_match.decode("utf-8", errors="ignore")
        parts = urlsplit(text)
    except ValueError:
        return False
    password = parts.password or ""
    if not password:
        return True
    if ENV_INDIRECTION_RE.fullmatch(password) or set(password) <= {"*", "x", "X"}:
        return True
    return password.lower() in PLACEHOLDER_VALUES or (
        password.startswith("<") and password.endswith(">")
    )


def scan_raw_tokens(data: bytes) -> list[tuple[int, str]]:
    """Scan raw bytes (including binary blobs) for explicit token/key/credential-URL patterns."""
    findings: set[tuple[int, str]] = set()
    for line_no, raw_line in enumerate(data.splitlines(), 1):
        for match in TOKEN_PATTERN.finditer(raw_line):
            kind = (match.lastgroup or "credential").replace("_", "-")
            findings.add((line_no, kind))
        if b"://" in raw_line and b"@" in raw_line:
            for match in CREDENTIALED_URL_RE.finditer(raw_line):
                if not _credentialed_url_is_placeholder(match.group(0)):
                    findings.add((line_no, "credentialed-url"))
    return sorted(findings)


def scan_text_bytes(data: bytes) -> list[tuple[int, str]]:
    """Scan UTF-8 text bytes in linear time; return sorted (line_no, kind) pairs only."""
    findings: set[tuple[int, str]] = set(scan_raw_tokens(data))
    for line_no, raw_line in enumerate(data.splitlines(), 1):
        if b"=" not in raw_line and b":" not in raw_line:
            continue
        line = raw_line.decode("utf-8", errors="ignore")
        stripped = line.lstrip()
        if not stripped or stripped.startswith(("#", "//", "--")):
            continue
        for match in ASSIGNMENT_RE.finditer(line):
            key = match.group(1)
            dq, sq, bq, bare = match.group(3), match.group(4), match.group(5), match.group(6)
            raw_val = dq if dq is not None else sq if sq is not None else bq if bq is not None else bare
            low_key = key.lower().replace("-", "_")
            if "org.freedesktop." in low_key or low_key in NON_SECRET_KEY_NAMES:
                continue
            tail = line[match.end() :]
            has_adjacent = (
                bool(tail) and tail[0] not in " \t\r\n,;})]" and not tail.startswith(("#", "//"))
            )
            if has_adjacent:
                findings.add((line_no, "secret-assignment"))
                break
            if (
                bare is not None
                and bare.lower() == "pass"
                and re.match(r"[ \t]+(?:show|otp|ls|find|grep)\b", tail, re.IGNORECASE)
            ):
                continue
            if _is_placeholder(raw_val):
                continue
            findings.add((line_no, "secret-assignment"))
            break

    return sorted(findings)


def inspect_blob(path: str, data: bytes, *, mode: str = "100644") -> dict:
    """Inspect a candidate or historical Git blob deterministically without leaking values."""
    if mode == "160000":
        return {"status": "gitlink", "reason": f"Gitlink/submodule is not allowed: {path}"}
    if len(data) > MAX_OBJECT_BYTES:
        return {"status": "oversized", "reason": f"{path} (oversized: exceeds 2 MiB scan limit)"}
    if mode == "120000":
        if b"\x00" in data:
            raw_hits = scan_text_bytes(data.replace(b"\x00", b"\n"))
            if raw_hits:
                return {
                    "status": "secret_and_binary",
                    "findings": [f"{path}:{ln} ({kind})" for ln, kind in raw_hits],
                    "reason": f"{path} (binary symlink target)",
                }
            return {"status": "binary", "reason": f"{path} (binary symlink target)"}
        try:
            data.decode("utf-8", errors="strict")
        except UnicodeDecodeError:
            raw_hits = scan_text_bytes(data.replace(b"\x00", b"\n"))
            if raw_hits:
                return {
                    "status": "secret_and_binary",
                    "findings": [f"{path}:{ln} ({kind})" for ln, kind in raw_hits],
                    "reason": f"{path} (non-UTF-8 symlink target)",
                }
            return {"status": "binary", "reason": f"{path} (non-UTF-8 symlink target)"}
        hits = scan_text_bytes(data)
        if hits:
            return {"status": "secret", "findings": [f"{path}:{ln} ({kind})" for ln, kind in hits]}
        return {"status": "ok"}

    is_binary = b"\x00" in data
    if not is_binary:
        try:
            data.decode("utf-8", errors="strict")
        except UnicodeDecodeError:
            is_binary = True

    if is_binary:
        if mode == "100644" and is_safe_launcher_icon_path(path):
            ok, _ = validate_png_icon(data)
            if ok:
                return {"status": "icon", "note": f"{path}: unscanned binary icon"}
        raw_hits = scan_text_bytes(data.replace(b"\x00", b"\n"))
        if raw_hits:
            return {
                "status": "secret_and_binary",
                "findings": [f"{path}:{ln} ({kind})" for ln, kind in raw_hits],
                "reason": f"{path} (binary)",
            }
        return {"status": "binary", "reason": f"{path} (binary)"}

    hits = scan_text_bytes(data)
    if hits:
        return {"status": "secret", "findings": [f"{path}:{ln} ({kind})" for ln, kind in hits]}
    return {"status": "ok"}


def high_risk_incoming_warnings(entries: list[tuple]) -> list[str]:
    """Classify high-risk incoming paths (including deletions) across pull, restore, and setup checkout."""
    warnings = []
    for entry in entries:
        if len(entry) == 3:
            path, mode, deleted = entry
        else:
            path, mode = entry
            deleted = False
        reasons = []
        if mode == "120000":
            reasons.append("symlink")
        elif mode == "160000":
            reasons.append("gitlink")
        elif mode == "100755":
            reasons.append("executable")
        if path in SHELL_STARTUP_PATHS:
            reasons.append("shell startup")
        if path in (".gitconfig", ".gitattributes") or path.startswith(".config/git/"):
            reasons.append("Git config")
        if path.startswith((".config/omarchy/hooks/", ".local/bin/")):
            reasons.append("hook/script")
        parts = path.split("/")
        base = parts[-1] if parts else ""
        if (
            any(part in AI_AGENT_DIRS for part in parts[:-1])
            or base in AI_AGENT_FILES
            or MCP_CONFIG_RE.fullmatch(base)
        ):
            reasons.append("AI-agent instruction/config")
        if reasons:
            if deleted:
                warnings.append(f"High-risk incoming deletion ({', '.join(reasons)}): {clean(path)}")
            else:
                warnings.append(f"High-risk incoming path ({', '.join(reasons)}): {clean(path)}")
    return warnings


def check_shell_json_widget(
    blob_bytes: bytes | None, *, widget_id: str = "braydonw.omasync"
) -> str | None:
    """Warn if incoming .config/omarchy/shell.json deletes, corrupts, or drops the Omasync widget."""
    if blob_bytes is None:
        return (
            f"Warning: incoming change deletes .config/omarchy/shell.json and removes {widget_id} "
            "from your bar."
        )
    try:
        data = json.loads(blob_bytes.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return (
            f"Warning: incoming .config/omarchy/shell.json is not valid JSON; verify {widget_id} "
            "remains on your bar."
        )
    if not isinstance(data, dict):
        return (
            f"Warning: incoming .config/omarchy/shell.json has an unexpected structure; verify "
            f"{widget_id} remains on your bar."
        )
    bar = data.get("bar")
    layout = bar.get("layout") if isinstance(bar, dict) else None
    if isinstance(layout, dict):
        for section in BAR_SECTIONS:
            section_items = layout.get(section)
            if not isinstance(section_items, list):
                continue
            for entry in section_items:
                if entry == widget_id:
                    return None
                if isinstance(entry, dict) and entry.get("id") == widget_id:
                    return None
    return f"Warning: incoming .config/omarchy/shell.json does not include {widget_id} in bar.layout."


def _normalize_host_and_path(host: str, raw_path: str, safe_label: str) -> tuple[tuple[str, str], str]:
    norm_host = host.lower().rstrip(".")
    norm_path = raw_path.strip("/").removesuffix(".git").rstrip("/")
    require(bool(norm_path) and ".." not in norm_path.split("/"), f"Invalid remote path: {safe_label}")
    if norm_host in GITHUB_HOSTS:
        require(GITHUB_SLUG_RE.fullmatch(norm_path), f"Invalid GitHub repository URL: {safe_label}")
        return ("github.com", norm_path.lower()), norm_path
    return (norm_host, norm_path), ""


def validate_remote_url(url: str) -> dict:
    """Validate a Git remote URL against a strict offline transport allowlist."""
    require(isinstance(url, str) and bool(url), "Remote URL is empty.")
    safe_label = redact_url(url)
    require(
        not any(ord(c) < 32 or ord(c) == 127 or c.isspace() for c in url),
        "Unsupported characters in remote URL.",
    )
    require(not url.startswith("-"), "Refusing option-like remote URL.")
    require("::" not in url, f"Disallowed Git remote helper transport: {safe_label}")
    lower = url.lower()

    if "://" in url:
        require(
            lower.startswith(("https://", "ssh://")),
            f"Disallowed Git remote transport: {safe_label}",
        )
        parts = urlsplit(url)
        if parts.scheme == "https":
            require(
                bool(parts.hostname)
                and not parts.hostname.startswith("-")
                and parts.username is None
                and parts.password is None
                and not parts.query
                and not parts.fragment
                and parts.path not in ("", "/"),
                f"Use an HTTPS remote URL without embedded credentials: {safe_label}",
            )
            identity, slug = _normalize_host_and_path(parts.hostname, parts.path, safe_label)
            return {"kind": "https", "url": url, "identity": identity, "github_slug": slug}

        require(
            parts.scheme == "ssh"
            and bool(parts.hostname)
            and not parts.hostname.startswith("-")
            and parts.password is None
            and not parts.query
            and not parts.fragment
            and parts.path not in ("", "/"),
            f"Invalid SSH remote URL: {safe_label}",
        )
        identity, slug = _normalize_host_and_path(parts.hostname, parts.path, safe_label)
        return {"kind": "ssh", "url": url, "identity": identity, "github_slug": slug}

    if url.startswith("/"):
        target = Path(url)
        require((target / "HEAD").is_file(), f"Local remote is not a bare Git repository: {safe_label}")
        is_bare = run(
            "git",
            "--git-dir=" + str(target),
            "-c",
            "core.hooksPath=/dev/null",
            "rev-parse",
            "--is-bare-repository",
            check=False,
            env=scrubbed_git_env({"GIT_TERMINAL_PROMPT": "0"}),
            replace_env=True,
            max_stdout=1024,
            timeout=5,
        )
        require(is_bare == "true", f"Local remote must be a bare Git repository: {safe_label}")
        resolved = str(target.resolve())
        return {"kind": "local", "url": url, "identity": ("local", resolved), "github_slug": ""}

    match = SCP_REMOTE_RE.fullmatch(url)
    require(match is not None, f"Unsupported Git remote URL: {safe_label}")
    host = match.group("host")
    raw_path = match.group("path")
    require(
        not raw_path.startswith(("-", "/", ":")),
        f"Unsupported Git remote URL: {safe_label}",
    )
    identity, slug = _normalize_host_and_path(host, raw_path, safe_label)
    return {"kind": "ssh", "url": url, "identity": identity, "github_slug": slug}


def check_github_visibility(slug: str) -> dict:
    """Check github.com/<owner>/<repo> visibility without trusting ambient GH_HOST or redirects."""
    require(GITHUB_SLUG_RE.fullmatch(slug or ""), "Invalid GitHub repository identifier.")
    if shutil.which("gh"):
        gh_env = {k: v for k, v in os.environ.items() if k != "GH_HOST"}
        try:
            res = run(
                "gh",
                "repo",
                "view",
                f"github.com/{slug}",
                "--json",
                "visibility",
                "--jq",
                ".visibility",
                check=False,
                timeout=5,
                env=gh_env,
                replace_env=True,
                max_stdout=4096,
                max_stderr=16_384,
                return_result=True,
            )
            if res.returncode == 0:
                vis = res.stdout.decode("utf-8", errors="replace").strip().upper()
                if vis == "PUBLIC":
                    return {
                        "state": "public",
                        "slug": slug,
                        "detail": f"GitHub repository {slug} is PUBLIC.",
                    }
                if vis == "PRIVATE":
                    return {
                        "state": "private",
                        "slug": slug,
                        "detail": f"GitHub repository {slug} is private.",
                    }
                if vis == "INTERNAL":
                    return {
                        "state": "internal",
                        "slug": slug,
                        "detail": (f"GitHub repository {slug} is INTERNAL (visible enterprise-wide)."),
                    }
        except (OSError, ValueError, subprocess.SubprocessError):
            pass

    if shutil.which("curl"):
        try:
            res = run(
                "curl",
                "-q",
                "-sS",
                "--proto",
                "=https",
                "--max-redirs",
                "0",
                "--max-time",
                "5",
                "-H",
                "Accept: application/vnd.github+json",
                "-H",
                "User-Agent: omasync",
                "-w",
                "\n%{http_code}",
                "--",
                f"https://api.github.com/repos/{slug}",
                check=False,
                timeout=7,
                max_stdout=65_536,
                max_stderr=16_384,
                return_result=True,
            )
            if res.returncode == 0:
                raw = res.stdout.decode("utf-8", errors="replace")
                body, _, code = raw.rpartition("\n")
                code = code.strip()
                if code == "200":
                    data = json.loads(body)
                    if isinstance(data, dict) and data.get("private") is False:
                        return {
                            "state": "public",
                            "slug": slug,
                            "detail": f"GitHub repository {slug} is PUBLIC.",
                        }
                    if isinstance(data, dict) and data.get("private") is True:
                        return {
                            "state": "private",
                            "slug": slug,
                            "detail": f"GitHub repository {slug} is private.",
                        }
        except (OSError, ValueError, subprocess.SubprocessError):
            pass

    return {
        "state": "unknown",
        "slug": slug,
        "detail": (
            f"Could not confirm whether GitHub repository {slug} is private. "
            "Authenticate gh or verify repository visibility before pushing."
        ),
    }

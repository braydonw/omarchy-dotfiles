"""Shared plugin and theme specification, discovery, staging, removal, and inventory helpers."""

import ctypes
import errno
import json
import os
import re
import shutil
import stat
import sys
import tempfile
import time
from pathlib import Path

import common
import secret_scan
from common import (
    clean,
    open_dir_chain,
    read_bytes_under,
    read_json_under,
    require,
    scrubbed_git_env,
)

OMASYNC_ID = "braydonw.omasync"
OMASYNC_ROOT = Path(__file__).resolve().parents[1]

PLUGIN_OWNER_RE = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})")
PLUGIN_REPO_RE = re.compile(r"[A-Za-z0-9_.-]{1,100}")
PLUGIN_PIN_RE = re.compile(r"[0-9a-fA-F]{40}")
PLUGIN_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
THEME_SLUG_RE = re.compile(r"[a-z0-9_][a-z0-9._+-]*")
PLUGIN_SPEC_HELP = (
    "Use a GitHub HTTPS plugin URL like https://github.com/owner/repo[.git][@<40-hex-commit>]."
)
THEME_SPEC_HELP = (
    "Use a GitHub HTTPS theme URL like https://github.com/owner/repo[.git][@<40-hex-commit>]."
)
_RENAME_NOREPLACE = 1

_IN_PROGRESS_GIT_MARKERS = (
    "MERGE_HEAD",
    "MERGE_AUTOSTASH",
    "AUTO_MERGE",
    "REBASE_HEAD",
    "CHERRY_PICK_HEAD",
    "REVERT_HEAD",
    "BISECT_LOG",
    "BISECT_START",
    "rebase-merge",
    "rebase-apply",
    "sequencer",
)


def _run(*cmd, **kwargs):
    """Route Git and native calls through a test-patched configuration.run when present."""
    cfg_mod = sys.modules.get("configuration")
    runner = getattr(cfg_mod, "run", None) if cfg_mod is not None else None
    if runner is None:
        runner = common.run
    return runner(*cmd, **kwargs)


def _parse_github_spec(value, *, label, help_text):
    require(
        isinstance(value, str) and value.isprintable() and 0 < len(value) < 250,
        help_text,
    )
    require(not value.startswith("-"), f"{label} URL cannot start with '-'.")
    require(
        not any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in value),
        f"{label} URL cannot contain whitespace or control characters.",
    )
    require("?" not in value and "#" not in value, help_text)
    require(value[:8].lower() == "https://", help_text)
    rest = value[8:]
    require("/" in rest, help_text)
    host, tail = rest.split("/", 1)
    require(host.lower() == "github.com", f"{label} URL host must be github.com.")
    require(tail.count("@") <= 1, f"{label} URL only allows a single @<40-hex-commit> pin.")
    path, pin = tail, ""
    if "@" in tail:
        path, raw_pin = tail.split("@", 1)
        require(
            PLUGIN_PIN_RE.fullmatch(raw_pin) is not None,
            f"{label} pin must be a full 40-character hexadecimal commit SHA.",
        )
        pin = raw_pin.lower()
    segments = path.split("/")
    require(
        len(segments) == 2 and all(segments),
        f"{label} URL must contain owner and repository only.",
    )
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
        "https_url": f"https://github.com/{owner}/{repo}",
        "clone_url": f"https://github.com/{owner}/{repo}.git",
        "owner": owner,
        "repo": repo,
        "pin": pin,
    }


def parse_plugin_spec(value):
    return _parse_github_spec(value, label="Plugin", help_text=PLUGIN_SPEC_HELP)


def _github_owner_repo(url):
    if not isinstance(url, str):
        return None
    url = url.strip()
    if not url or "?" in url or "#" in url:
        return None
    if any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in url):
        return None
    lower = url.lower()
    host, path = "", ""
    if lower.startswith("https://"):
        rest = url[8:]
        if "@" in rest or "/" not in rest:
            return None
        host, path = rest.split("/", 1)
    elif lower.startswith("ssh://"):
        rest = url[6:]
        if "/" not in rest:
            return None
        authority, path = rest.split("/", 1)
        if authority.lower() != "git@github.com":
            return None
        host = "github.com"
    elif lower.startswith("git@github.com:"):
        host = "github.com"
        path = url[len("git@github.com:") :]
    else:
        return None
    if host.lower() != "github.com":
        return None
    path = path.rstrip("/")
    parts = path.split("/")
    if len(parts) != 2:
        return None
    owner, repo = parts
    if repo.lower().endswith(".git"):
        repo = repo[:-4]
    if PLUGIN_OWNER_RE.fullmatch(owner) is None or PLUGIN_REPO_RE.fullmatch(repo) is None:
        return None
    if repo in (".", "..", ".git"):
        return None
    return owner, repo


def normalize_github_origin(url):
    parsed = _github_owner_repo(url)
    if parsed is None:
        return ""
    owner, repo = parsed
    return f"https://github.com/{owner.lower()}/{repo.lower()}"


def normalize_github_https_url(url):
    parsed = _github_owner_repo(url)
    if parsed is None:
        return ""
    owner, repo = parsed
    return f"https://github.com/{owner}/{repo}"


def derive_theme_slug(repo):
    slug = re.sub(r"-theme$", "", re.sub(r"^omarchy-", "", repo)).lower()
    require(
        THEME_SLUG_RE.fullmatch(slug) is not None and ".." not in slug,
        f"Invalid theme folder name derived from repository: {repo!r}",
    )
    return slug


def parse_theme_spec(value):
    spec = _parse_github_spec(value, label="Theme", help_text=THEME_SPEC_HELP)
    spec["slug"] = derive_theme_slug(spec["repo"])
    return spec


def theme_display_name(slug):
    return " ".join(w.capitalize() for w in re.split(r"[-_]+", slug) if w) or slug


def _is_omasync_checkout(entry_id, root, manifest_id=""):
    try:
        resolved = Path(root).resolve()
    except (OSError, RuntimeError, ValueError):
        resolved = Path(root)
    return entry_id == OMASYNC_ID or manifest_id == OMASYNC_ID or resolved == OMASYNC_ROOT


def _is_real_git_dir(root):
    try:
        st = os.lstat(Path(root) / ".git")
    except OSError:
        return False
    return stat.S_ISDIR(st.st_mode)


def _parse_origin_nul(raw):
    if isinstance(raw, str):
        raw = raw.encode("utf-8", "surrogateescape")
    if not isinstance(raw, (bytes, bytearray)):
        return None
    data = bytes(raw)
    if not data:
        return ()
    if not data.endswith(b"\x00"):
        return None
    return tuple(item.decode("utf-8", "surrogateescape") for item in data[:-1].split(b"\x00"))


def _read_repo_origins(root):
    """Read every remote.origin.url for root only; never walk up to an enclosing repository.

    Returns (origins, verified) where verified is True only when Git unambiguously confirmed
    the complete list of remote.origin.url values (including () when the key is absent).
    """
    root = Path(root)
    git_dir = root / ".git"
    try:
        st = os.lstat(git_dir)
    except OSError:
        return (), False
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
        return (), False
    env = scrubbed_git_env({"GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_NOSYSTEM": "1"})
    try:
        result = _run(
            "git",
            f"--git-dir={git_dir}",
            "--no-pager",
            "-c",
            "core.hooksPath=/dev/null",
            "config",
            "--local",
            "--no-includes",
            "--null",
            "--get-all",
            "remote.origin.url",
            check=False,
            env=env,
            replace_env=True,
            max_stdout=65_536,
            max_stderr=4096,
            timeout=5,
            return_result=True,
        )
        if result.returncode == 0:
            parsed = _parse_origin_nul(result.stdout)
            if parsed is not None and len(parsed) > 0:
                return parsed, True
            return (), False
        if result.returncode == 1 and not result.stdout and not result.stderr:
            return (), True
    except ValueError:
        return (), False
    except OSError:
        pass
    try:
        raw_cfg = read_bytes_under(root, git_dir / "config", max_bytes=262_144, default=None)
    except (OSError, ValueError):
        return (), False
    if raw_cfg is None:
        return (), False
    try:
        fallback = _run(
            "git",
            "--no-pager",
            "-c",
            "core.hooksPath=/dev/null",
            "config",
            "--no-includes",
            "--file",
            "-",
            "--null",
            "--get-all",
            "remote.origin.url",
            check=False,
            data=raw_cfg,
            env=env,
            replace_env=True,
            max_stdout=65_536,
            max_stderr=4096,
            timeout=5,
            return_result=True,
        )
    except (OSError, ValueError):
        return (), False
    if fallback.returncode == 0:
        parsed = _parse_origin_nul(fallback.stdout)
        if parsed is not None and len(parsed) > 0:
            return parsed, True
        return (), False
    if fallback.returncode == 1 and not fallback.stdout and not fallback.stderr:
        return (), True
    return (), False


def _repo_origins(root):
    origins, verified = _read_repo_origins(root)
    return origins if verified else ()


def _repo_origin(root):
    origins, verified = _read_repo_origins(root)
    return origins[0] if verified and len(origins) == 1 else ""


_plugin_origin = _repo_origin


def _manifest_field(manifest, key, limit):
    value = manifest.get(key)
    if not isinstance(value, str):
        return ""
    return clean(value).strip()[:limit]


def _read_manifest_with_error(root):
    manifest_path = Path(root) / "manifest.json"
    if not _path_exists(manifest_path):
        return {}, False
    try:
        manifest = read_json_under(root, manifest_path, max_bytes=262_144)
    except (OSError, ValueError):
        return {}, True
    if not isinstance(manifest, dict):
        return {}, True
    return manifest, False


def _read_manifest(root):
    manifest, _error = _read_manifest_with_error(root)
    return manifest


def installed_plugins():
    plugins_dir = common.HOME / ".config/omarchy/plugins"
    installed = []
    if not plugins_dir.is_dir():
        return installed
    try:
        entries = sorted(plugins_dir.iterdir())
    except OSError:
        return installed
    for entry in entries:
        if entry.name.startswith("."):
            continue
        try:
            st = os.lstat(entry)
        except OSError:
            continue
        linked = stat.S_ISLNK(st.st_mode)
        try:
            root = entry.resolve(strict=True) if linked else entry
            if not root.is_dir():
                continue
        except (OSError, RuntimeError, ValueError):
            continue
        has_git = (not linked) and _is_real_git_dir(root)
        manifest, manifest_error = _read_manifest_with_error(root)
        manifest_id = _manifest_field(manifest, "id", 100)
        manifest_name = _manifest_field(manifest, "name", 80)
        manifest_version = _manifest_field(manifest, "version", 40)
        manifest_description = _manifest_field(manifest, "description", 240)
        origins, origin_verified = _read_repo_origins(root)
        origin = origins[0] if origin_verified and len(origins) == 1 else ""
        if not origin_verified:
            canonical = ""
            https_url = ""
            supported = False
            unsupported_reason = "unverifiable-origin" if has_git else "missing-origin"
        elif len(origins) > 1:
            canonical = ""
            https_url = ""
            supported = False
            unsupported_reason = "ambiguous-origin"
        else:
            canonical = normalize_github_origin(origin)
            https_url = normalize_github_https_url(origin)
            supported = bool(canonical)
            unsupported_reason = (
                "" if supported else ("missing-origin" if not origin else "non-github-origin")
            )
        is_self = _is_omasync_checkout(entry.name, root, manifest_id)
        manifest_mismatch = bool(manifest_id and manifest_id != entry.name)
        eligible_adopt = has_git and not is_self
        installed.append(
            {
                "id": entry.name,
                "path": root,
                "linked": linked,
                "has_git": has_git,
                "origin": origin,
                "origins": origins,
                "origin_verified": origin_verified,
                "canonical": canonical,
                "https_url": https_url,
                "supported": supported,
                "unsupported_reason": unsupported_reason,
                "manifest_id": manifest_id,
                "manifest_name": manifest_name,
                "manifest_version": manifest_version,
                "manifest_description": manifest_description,
                "manifest_error": manifest_error,
                "is_self": is_self,
                "manifest_mismatch": manifest_mismatch,
                "eligible_adopt": eligible_adopt,
            }
        )
    return installed


def installed_themes():
    themes_dir = common.HOME / ".config/omarchy/themes"
    installed = []
    if not themes_dir.is_dir():
        return installed
    try:
        entries = sorted(themes_dir.iterdir())
    except OSError:
        return installed
    for entry in entries:
        if entry.name.startswith("."):
            continue
        try:
            st = os.lstat(entry)
        except OSError:
            continue
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
            continue
        if not _is_real_git_dir(entry):
            continue
        origins, origin_verified = _read_repo_origins(entry)
        origin = origins[0] if origin_verified and len(origins) == 1 else ""
        if not origin_verified:
            canonical = ""
            https_url = ""
            supported = False
            unsupported_reason = "unverifiable-origin"
        elif len(origins) > 1:
            canonical = ""
            https_url = ""
            supported = False
            unsupported_reason = "ambiguous-origin"
        else:
            canonical = normalize_github_origin(origin)
            https_url = normalize_github_https_url(origin)
            supported = bool(canonical)
            unsupported_reason = (
                "" if supported else ("missing-origin" if not origin else "non-github-origin")
            )
            if supported:
                try:
                    parse_theme_spec(https_url)
                except (ValueError, TypeError):
                    supported = False
                    canonical = ""
                    https_url = ""
                    unsupported_reason = "invalid-theme-slug"
        slug = entry.name
        installed.append(
            {
                "slug": slug,
                "id": slug,
                "display_name": theme_display_name(slug),
                "path": entry,
                "has_git": True,
                "linked": False,
                "eligible_adopt": True,
                "origin": origin,
                "origins": origins,
                "origin_verified": origin_verified,
                "canonical": canonical,
                "https_url": https_url,
                "supported": supported,
                "unsupported_reason": unsupported_reason,
            }
        )
    return installed


_THEME_VERIFY_ERROR = "Cannot safely verify the active Omarchy theme; refusing theme removal."
_THEME_VERIFY_CHEAP_ERROR = "Cannot safely verify the active Omarchy theme; remove it manually."
_THEME_STATE_MALFORMED = "Active Omarchy theme state is malformed; refusing theme removal."


def current_theme_slug_checked():
    target = common.STATE.parent / "omarchy/current/theme.name"
    try:
        dir_fd = open_dir_chain(
            common.HOME,
            (".local", "state", "omarchy", "current"),
            create=False,
            path_label=str(target.parent),
        )
    except FileNotFoundError:
        return "", ""
    except (OSError, ValueError):
        return "", _THEME_VERIFY_ERROR
    try:
        try:
            st = os.lstat("theme.name", dir_fd=dir_fd)
        except FileNotFoundError:
            return "", ""
        except OSError:
            return "", _THEME_VERIFY_ERROR
        if not stat.S_ISREG(st.st_mode):
            return "", _THEME_VERIFY_ERROR
        try:
            theme_fd = os.open(
                "theme.name",
                os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK,
                dir_fd=dir_fd,
            )
        except FileNotFoundError:
            return "", ""
        except OSError:
            return "", _THEME_VERIFY_ERROR
        try:
            fd_st = os.fstat(theme_fd)
            if not stat.S_ISREG(fd_st.st_mode) or fd_st.st_size > 256:
                return "", _THEME_VERIFY_ERROR
            chunks = []
            total = 0
            while True:
                chunk = os.read(theme_fd, min(4096, 257 - total))
                if not chunk:
                    break
                total += len(chunk)
                if total > 256:
                    return "", _THEME_VERIFY_ERROR
                chunks.append(chunk)
            data = b"".join(chunks)
        except OSError:
            return "", _THEME_VERIFY_ERROR
        finally:
            os.close(theme_fd)
        if b"\x00" in data:
            return "", _THEME_STATE_MALFORMED
        try:
            text = data.decode("utf-8", errors="strict")
        except UnicodeDecodeError:
            return "", _THEME_STATE_MALFORMED
        if text.endswith("\r\n"):
            text = text[:-2]
        elif text.endswith(("\n", "\r")):
            text = text[:-1]
        slug = text
        if (
            not slug
            or ".." in slug
            or any(ord(c) < 32 or ord(c) == 127 for c in slug)
            or THEME_SLUG_RE.fullmatch(slug) is None
        ):
            return "", _THEME_STATE_MALFORMED
        return slug, ""
    finally:
        os.close(dir_fd)


def current_theme_slug(*, strict=False):
    slug, error = current_theme_slug_checked()
    if error:
        if strict:
            raise ValueError(error)
        return ""
    return slug


def is_bundled_theme(slug):
    if not isinstance(slug, str) or THEME_SLUG_RE.fullmatch(slug) is None or ".." in slug:
        return False
    try:
        st = os.lstat(common.OM / "themes" / slug)
    except OSError:
        return False
    return stat.S_ISDIR(st.st_mode)


def snapshot():
    active_theme, active_theme_error = current_theme_slug_checked()
    return {
        "plugins": installed_plugins(),
        "themes": installed_themes(),
        "active_theme": active_theme,
        "active_theme_error": bool(active_theme_error),
    }


def _current_snapshot():
    return snapshot()


def _plugin_git(path, *args, timeout=5, isolate_config=False, allow_https_only=False):
    env_extra = {"GIT_TERMINAL_PROMPT": "0", "GIT_NO_LAZY_FETCH": "1"}
    if isolate_config:
        env_extra.update({"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"})
    if allow_https_only:
        env_extra["GIT_ALLOW_PROTOCOL"] = "https"
    return _run(
        "git",
        "-C",
        str(path),
        "-c",
        "core.hooksPath=/dev/null",
        "-c",
        "core.fsmonitor=false",
        "-c",
        "submodule.recurse=false",
        "-c",
        "core.ignoreCase=false",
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


def _result_nul_set(result):
    raw = result.stdout.decode("utf-8", errors="replace")
    return {item for item in raw.split("\0") if item}


def _error_text(result):
    return (result.stderr or result.stdout or b"").decode("utf-8", errors="replace").strip()


def _path_exists(path):
    try:
        os.lstat(path)
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return True


def _git_resolve_url(path, target):
    return _run(
        "git",
        "-C",
        str(path),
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


_plugin_resolve_url = _git_resolve_url


def _validate_remote_for_spec(url, spec):
    try:
        secret_scan.validate_remote_url(url)
    except ValueError:
        raise ValueError(
            f"Git URL rewrite for {spec['canonical']} resolved to an unsupported remote. "
            "Review Git url.*.insteadOf configuration."
        ) from None


def _verify_repo_origin(stage, spec):
    label = "Theme" if "slug" in spec else "Plugin"
    _validate_remote_for_spec(spec["clone_url"], spec)
    result = _plugin_git(
        stage,
        "config",
        "--local",
        "--no-includes",
        "--null",
        "--get-all",
        "remote.origin.url",
        isolate_config=True,
    )
    urls = _parse_origin_nul(result.stdout) if result.returncode == 0 else None
    require(
        result.returncode == 0 and urls is not None and bool(urls),
        f"{label} clone is missing remote.origin.url.",
    )
    require(
        len(urls) == 1,
        f"{label} clone has multiple remote.origin.url values; refusing to stage.",
    )
    stored = urls[0]
    _validate_remote_for_spec(stored, spec)
    require(
        normalize_github_origin(stored) == spec["canonical"],
        f"{label} origin does not match {spec['canonical']}.",
    )
    effective = _git_resolve_url(stage, "origin")
    effective = effective.strip() if isinstance(effective, str) else ""
    _validate_remote_for_spec(effective, spec)
    require(
        effective.lower().startswith("https://"),
        f"{label} effective origin must use HTTPS.",
    )
    require(
        normalize_github_origin(effective) == spec["canonical"],
        f"{label} effective origin does not match {spec['canonical']}.",
    )
    require(
        _git_resolve_url(stage, effective) == effective,
        "Remote URL rewrite is ambiguous (chained insteadOf). Review Git url.*.insteadOf configuration.",
    )


_verify_plugin_origin = _verify_repo_origin


def _repo_commit_oid(stage, spec):
    pin = spec["pin"]
    if pin:
        check = _plugin_git(stage, "cat-file", "-t", pin, isolate_config=True)
        object_type = _result_text(check) if check.returncode == 0 else ""
        if object_type != "commit":
            _run(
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


_plugin_commit_oid = _repo_commit_oid


def _checkout_plugin(stage, target_oid, *, label="plugin"):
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
        f"Unable to check out {label} commit {target_oid}: {_error_text(result)}".strip(),
    )
    head = _plugin_git(
        stage, "rev-parse", "--verify", "HEAD", isolate_config=True, allow_https_only=True
    )
    require(
        head.returncode == 0 and _result_text(head).lower() == target_oid,
        f"{label.capitalize()} checkout did not land on commit {target_oid}.",
    )


def _symbolic_head(stage):
    result = _plugin_git(
        stage, "symbolic-ref", "HEAD", timeout=10, isolate_config=True, allow_https_only=True
    )
    require(
        result.returncode == 0,
        "Theme repository default branch is missing or detached; cannot install an unpinned theme.",
    )
    ref = _result_text(result)
    branch = ref[len("refs/heads/") :] if ref.startswith("refs/heads/") else ""
    require(
        bool(branch)
        and ".." not in ref
        and ref.isprintable()
        and not any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in ref),
        "Refusing unsafe branch name in theme repository.",
    )
    return ref


def _verify_theme_branch(stage, branch, target_oid):
    sym = _symbolic_head(stage)
    require(sym == f"refs/heads/{branch}", f"Theme branch changed unexpectedly (expected {branch}).")
    upstream = _plugin_git(
        stage,
        "rev-parse",
        "--symbolic-full-name",
        "@{u}",
        timeout=10,
        isolate_config=True,
        allow_https_only=True,
    )
    require(
        upstream.returncode == 0 and _result_text(upstream) == f"refs/remotes/origin/{branch}",
        f"Theme branch {branch} does not track origin/{branch}.",
    )
    head = _plugin_git(
        stage,
        "rev-parse",
        "--verify",
        "HEAD^{commit}",
        timeout=10,
        isolate_config=True,
        allow_https_only=True,
    )
    require(
        head.returncode == 0 and _result_text(head).lower() == target_oid,
        f"Theme checkout did not land on commit {target_oid}.",
    )


def _checkout_theme(stage, target_oid, *, pinned):
    if pinned:
        _checkout_plugin(stage, target_oid, label="theme")
        return None
    sym = _symbolic_head(stage)
    branch = sym[len("refs/heads/") :]
    _verify_theme_branch(stage, branch, target_oid)
    result = _plugin_git(
        stage,
        "read-tree",
        "--reset",
        "-u",
        "HEAD",
        timeout=30,
        isolate_config=True,
        allow_https_only=True,
    )
    require(
        result.returncode == 0,
        f"Unable to check out theme branch {branch}: {_error_text(result)}".strip(),
    )
    config_result = _plugin_git(
        stage,
        "config",
        "--local",
        "pull.ff",
        "only",
        timeout=10,
        isolate_config=True,
        allow_https_only=True,
    )
    require(
        config_result.returncode == 0,
        f"Unable to set theme branch pull policy: {_error_text(config_result)}".strip(),
    )
    _verify_theme_branch(stage, branch, target_oid)
    return branch


def _raise_walk_error(exc):
    raise ValueError(f"Unable to inspect staged files: {exc}") from None


def _validate_staged_tree(root, *, label="plugin"):
    root_path = Path(root)
    for dirpath, dirnames, filenames in os.walk(
        root_path, topdown=True, onerror=_raise_walk_error, followlinks=False
    ):
        current = Path(dirpath)
        for entry_name in [*dirnames, *filenames]:
            entry = current / entry_name
            try:
                st = os.lstat(entry)
            except OSError as exc:
                raise ValueError(f"Unable to inspect {label} file: {exc}") from None
            if stat.S_ISLNK(st.st_mode):
                raise ValueError(
                    f"Symlinks are not allowed inside a {label} folder: {entry.relative_to(root_path)}"
                )
            if entry_name == ".git":
                if current == root_path and stat.S_ISDIR(st.st_mode) and entry_name in dirnames:
                    dirnames.remove(entry_name)
                else:
                    raise ValueError(
                        f"Nested Git repositories are not allowed inside a {label} folder: "
                        f"{entry.relative_to(root_path)}"
                    )
    result = _plugin_git(
        root, "ls-files", "--stage", timeout=15, isolate_config=True, allow_https_only=True
    )
    require(result.returncode == 0, f"Unable to inspect staged {label} tree for submodules.")
    for line in _result_text(result).splitlines():
        parts = line.split()
        if parts and parts[0] == "160000":
            path = line.split("\t", 1)[-1]
            raise ValueError(
                f"Gitlinks/submodules are not allowed inside a {label} folder: {clean(path)}"
            )


def _validate_plugin_tree(root):
    _validate_staged_tree(root, label="plugin")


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
    for entry in installed_plugins():
        ids.add(entry["id"])
        manifest = _read_manifest(entry["path"])
        manifest_id = _manifest_field(manifest, "id", 100)
        if manifest_id:
            ids.add(manifest_id)
    if shutil.which("omarchy-plugin-catalog"):
        try:
            result = _run(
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


def _ensure_extra_parent(subdir, label):
    path_label = str(common.HOME / ".config/omarchy")
    try:
        om_fd = open_dir_chain(common.HOME, (".config", "omarchy"), create=True, path_label=path_label)
    except OSError as exc:
        raise ValueError(f"Unable to prepare {label} directory: {exc}") from None
    os.close(om_fd)
    sub_path = common.HOME / ".config/omarchy" / subdir
    try:
        sub_fd = open_dir_chain(
            common.HOME,
            (".config", "omarchy", subdir),
            create=False,
            path_label=str(sub_path),
        )
    except FileNotFoundError:
        pass
    except ValueError:
        raise
    except OSError as exc:
        if exc.errno in (errno.ELOOP, errno.ENOTDIR):
            raise ValueError(f"Refusing symlink: {sub_path}") from None
        raise
    else:
        os.close(sub_fd)
    return common.HOME / ".config/omarchy", sub_path


def _ensure_extra_dir(subdir, label):
    sub_path = common.HOME / ".config/omarchy" / subdir
    try:
        sub_fd = open_dir_chain(
            common.HOME,
            (".config", "omarchy", subdir),
            create=True,
            path_label=str(sub_path),
        )
    except OSError as exc:
        raise ValueError(f"Unable to prepare {label} directory: {sub_path}: {exc}") from None
    os.close(sub_fd)
    return sub_path


def _publish_stage(
    stage, omarchy_dir, subdir, entry_name, *, label, target, stage_dev=None, stage_ino=None
):
    if stage_dev is None or stage_ino is None:
        try:
            initial_st = os.lstat(stage)
        except OSError:
            raise ValueError(
                f"Staged {label} checkout changed after review; refusing to publish."
            ) from None
        if not stat.S_ISDIR(initial_st.st_mode):
            raise ValueError(f"Staged {label} checkout changed after review; refusing to publish.")
        stage_dev, stage_ino = initial_st.st_dev, initial_st.st_ino
    try:
        omarchy_fd = open_dir_chain(
            common.HOME, (".config", "omarchy"), create=False, path_label=str(omarchy_dir)
        )
    except (OSError, ValueError) as exc:
        if isinstance(exc, ValueError):
            raise
        raise ValueError(f"Unable to prepare {label} directory: {exc}") from None
    try:
        try:
            sub_fd = os.open(
                subdir,
                os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                dir_fd=omarchy_fd,
            )
        except OSError as exc:
            if exc.errno in (errno.ELOOP, errno.ENOTDIR):
                raise ValueError(
                    f"Refusing symlink for {label} directory: {omarchy_dir / subdir}"
                ) from None
            raise
        try:
            try:
                os.lstat(entry_name, dir_fd=sub_fd)
            except FileNotFoundError:
                pass
            else:
                raise ValueError(f"{label.capitalize()} destination already exists: {target}")
            try:
                st = os.lstat(stage.name, dir_fd=omarchy_fd)
            except OSError:
                raise ValueError(
                    f"Staged {label} checkout changed after review; refusing to publish."
                ) from None
            if not stat.S_ISDIR(st.st_mode) or (st.st_dev, st.st_ino) != (stage_dev, stage_ino):
                raise ValueError(f"Staged {label} checkout changed after review; refusing to publish.")
            try:
                stage_fd = os.open(
                    stage.name,
                    os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                    dir_fd=omarchy_fd,
                )
            except OSError:
                raise ValueError(
                    f"Staged {label} checkout changed after review; refusing to publish."
                ) from None
            try:
                fd_st = os.fstat(stage_fd)
                if not stat.S_ISDIR(fd_st.st_mode) or (fd_st.st_dev, fd_st.st_ino) != (
                    stage_dev,
                    stage_ino,
                ):
                    raise ValueError(
                        f"Staged {label} checkout changed after review; refusing to publish."
                    )
            finally:
                os.close(stage_fd)
            try:
                _rename_noreplace(
                    stage.name,
                    entry_name,
                    src_dir_fd=omarchy_fd,
                    dst_dir_fd=sub_fd,
                )
            except FileExistsError:
                raise ValueError(f"{label.capitalize()} destination already exists: {target}") from None
        except OSError as exc:
            if exc.errno in (errno.ELOOP, errno.ENOTDIR):
                raise ValueError(
                    f"Refusing symlink for {label} directory: {omarchy_dir / subdir}"
                ) from None
            raise
        finally:
            os.close(sub_fd)
    except OSError as exc:
        if exc.errno in (errno.ELOOP, errno.ENOTDIR):
            raise ValueError(f"Refusing symlink for {label} directory: {omarchy_dir / subdir}") from None
        raise
    finally:
        os.close(omarchy_fd)


def _plugin_listed(plugin_id):
    result = _run(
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
    rescan = _run(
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
    enable = _run(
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


def _verify_staged_clean(
    stage,
    target_oid,
    plugin_id,
    *,
    spec=None,
    kind="plugin",
    branch=None,
    stage_dev=None,
    stage_ino=None,
):
    """Recheck staged commit, worktree cleanliness, symlinks, and manifest immediately before publish."""
    if stage_dev is None or stage_ino is None:
        try:
            initial_st = os.lstat(stage)
        except OSError:
            raise ValueError(
                f"Staged {kind} checkout changed after review; refusing to publish."
            ) from None
        if not stat.S_ISDIR(initial_st.st_mode):
            raise ValueError(f"Staged {kind} checkout changed after review; refusing to publish.")
        stage_dev, stage_ino = initial_st.st_dev, initial_st.st_ino
    try:
        st = os.lstat(stage)
    except OSError:
        raise ValueError(f"Staged {kind} checkout changed after review; refusing to publish.") from None
    if not stat.S_ISDIR(st.st_mode) or (st.st_dev, st.st_ino) != (stage_dev, stage_ino):
        raise ValueError(f"Staged {kind} checkout changed after review; refusing to publish.")
    head = _plugin_git(stage, "rev-parse", "--verify", "HEAD", isolate_config=True)
    require(
        head.returncode == 0 and _result_text(head).lower() == target_oid,
        f"Staged {kind} HEAD changed after review (expected {target_oid}).",
    )
    if branch is not None:
        _verify_theme_branch(stage, branch, target_oid)
    if spec is not None:
        _verify_repo_origin(stage, spec)
    index_flags = _plugin_git(stage, "ls-files", "-v", isolate_config=True)
    require(
        index_flags.returncode == 0
        and all(not line or line.startswith("H ") for line in _result_text(index_flags).splitlines()),
        f"Staged {kind} checkout has Git index flags (--skip-worktree or --assume-unchanged); "
        "refusing to publish.",
    )
    ls_files = _plugin_git(stage, "ls-files", "-z", isolate_config=True)
    require(
        ls_files.returncode == 0,
        f"Unable to inspect staged {kind} files.",
    )
    tracked_set = _result_nul_set(ls_files)
    stage_path = Path(stage)
    for dirpath, dirnames, filenames in os.walk(
        stage_path, topdown=True, onerror=_raise_walk_error, followlinks=False
    ):
        current = Path(dirpath)
        if current == stage_path:
            if ".git" in dirnames:
                dirnames.remove(".git")
        elif ".git" in dirnames or ".git" in filenames:
            raise ValueError(
                f"Staged {kind} checkout contains a nested Git repository; refusing to publish."
            )
        for filename in filenames:
            rel = (current / filename).relative_to(stage_path).as_posix()
            require(
                rel in tracked_set,
                "Staged checkout contains unexpected untracked files. "
                f"Staged {kind} checkout was modified after review; refusing to publish.",
            )
    status = _plugin_git(
        stage,
        "status",
        "--porcelain=v1",
        "-uall",
        "--ignored=matching",
        "--ignore-submodules=none",
        isolate_config=True,
    )
    require(
        status.returncode == 0 and not _result_text(status) and not status.stderr,
        f"Staged {kind} checkout was modified after review; refusing to publish.",
    )
    diff_index = _plugin_git(
        stage,
        "diff-index",
        "--quiet",
        "--ignore-submodules=none",
        "HEAD",
        "--",
        isolate_config=True,
    )
    require(
        diff_index.returncode == 0,
        f"Staged {kind} checkout was modified after review; refusing to publish.",
    )
    _validate_staged_tree(stage, label=kind)
    if kind == "plugin":
        require(
            _validate_plugin_manifest(stage) == plugin_id,
            "Staged plugin manifest changed after review; refusing to publish.",
        )


def _resolve_effective_url(omarchy_dir, spec):
    label = "Theme" if "slug" in spec else "Plugin"
    _validate_remote_for_spec(spec["clone_url"], spec)
    effective_url = _git_resolve_url(omarchy_dir, spec["clone_url"])
    effective_url = effective_url.strip() if isinstance(effective_url, str) else ""
    _validate_remote_for_spec(effective_url, spec)
    require(
        effective_url.lower().startswith("https://"),
        f"{label} effective origin must use HTTPS.",
    )
    require(
        normalize_github_origin(effective_url) == spec["canonical"],
        f"{label} effective origin does not match {spec['canonical']}.",
    )
    require(
        _git_resolve_url(omarchy_dir, effective_url) == effective_url,
        "Remote URL rewrite is ambiguous (chained insteadOf). Review Git url.*.insteadOf configuration.",
    )
    return effective_url


def _empty_stage_dir(dir_fd):
    for entry_name in os.listdir(dir_fd):
        try:
            st = os.lstat(entry_name, dir_fd=dir_fd)
        except FileNotFoundError:
            continue
        if stat.S_ISDIR(st.st_mode):
            child_fd = os.open(
                entry_name,
                os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                dir_fd=dir_fd,
            )
            try:
                _empty_stage_dir(child_fd)
            finally:
                os.close(child_fd)
            os.rmdir(entry_name, dir_fd=dir_fd)
        else:
            os.unlink(entry_name, dir_fd=dir_fd)


def _cleanup_stage(omarchy_dir, stage, stage_dev, stage_ino):
    stage = Path(stage)
    try:
        omarchy_fd = open_dir_chain(
            common.HOME, (".config", "omarchy"), create=False, path_label=str(omarchy_dir)
        )
    except (FileNotFoundError, ValueError, OSError):
        return
    try:
        try:
            st = os.lstat(stage.name, dir_fd=omarchy_fd)
        except FileNotFoundError:
            return
        except OSError:
            return
        if not stat.S_ISDIR(st.st_mode) or (st.st_dev, st.st_ino) != (stage_dev, stage_ino):
            return
        try:
            stage_fd = os.open(
                stage.name,
                os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                dir_fd=omarchy_fd,
            )
        except OSError:
            return
        try:
            fd_st = os.fstat(stage_fd)
            if not stat.S_ISDIR(fd_st.st_mode) or (fd_st.st_dev, fd_st.st_ino) != (
                stage_dev,
                stage_ino,
            ):
                return
            try:
                _empty_stage_dir(stage_fd)
            except OSError:
                return
            try:
                final_st = os.lstat(stage.name, dir_fd=omarchy_fd)
            except OSError:
                return
            if not stat.S_ISDIR(final_st.st_mode) or (final_st.st_dev, final_st.st_ino) != (
                stage_dev,
                stage_ino,
            ):
                return
            try:
                os.rmdir(stage.name, dir_fd=omarchy_fd)
            except OSError:
                return
        finally:
            os.close(stage_fd)
    finally:
        os.close(omarchy_fd)


def _clone_stage(omarchy_dir, effective_url, prefix):
    env = scrubbed_git_env(
        {
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_ALLOW_PROTOCOL": "https",
        }
    )
    stage = Path(tempfile.mkdtemp(prefix=prefix, dir=str(omarchy_dir)))
    st = os.lstat(stage)
    stage_dev, stage_ino = st.st_dev, st.st_ino
    try:
        os.chmod(stage, 0o700)
        _run(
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
    except BaseException:
        _cleanup_stage(omarchy_dir, stage, stage_dev, stage_ino)
        raise
    return stage, stage_dev, stage_ino


def install_plugin(spec_or_raw, confirm, *, trust_plugins=False):
    if isinstance(spec_or_raw, dict):
        raw = spec_or_raw.get("raw") or spec_or_raw.get("name")
    else:
        raw = spec_or_raw
    spec = parse_plugin_spec(raw)
    omarchy_dir, plugins_dir = _ensure_extra_parent("plugins", "plugin")
    effective_url = _resolve_effective_url(omarchy_dir, spec)
    stage = None
    stage_dev = None
    stage_ino = None
    target = None
    plugin_id = ""
    published = False
    try:
        stage, stage_dev, stage_ino = _clone_stage(omarchy_dir, effective_url, ".omasync-plugin-stage.")
        _verify_repo_origin(stage, spec)
        target_oid = _repo_commit_oid(stage, spec)
        _checkout_plugin(stage, target_oid)
        _validate_staged_tree(stage, label="plugin")
        plugin_id = _validate_plugin_manifest(stage)
        target = plugins_dir / plugin_id
        require(not _path_exists(target), f"Plugin destination already exists: {target}")
        existing_ids = _installed_plugin_ids()
        require(plugin_id not in existing_ids, f"Plugin ID is already installed: {plugin_id}")
        require(shutil.which("omarchy") is not None, "omarchy is required to validate plugins.")
        validation = _run(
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
        _verify_staged_clean(
            stage,
            target_oid,
            plugin_id,
            spec=spec,
            kind="plugin",
            stage_dev=stage_dev,
            stage_ino=stage_ino,
        )
        _ensure_extra_dir("plugins", "plugin")
        target = plugins_dir / plugin_id
        _publish_stage(
            stage,
            omarchy_dir,
            "plugins",
            plugin_id,
            label="plugin",
            target=target,
            stage_dev=stage_dev,
            stage_ino=stage_ino,
        )
        published = True
    except BaseException:
        if stage is not None and not published:
            _cleanup_stage(omarchy_dir, stage, stage_dev, stage_ino)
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


def install_theme(spec_or_raw, confirm, *, snapshot=None):
    if isinstance(spec_or_raw, dict):
        raw = spec_or_raw.get("raw") or spec_or_raw.get("name")
    else:
        raw = spec_or_raw
    spec = parse_theme_spec(raw)
    slug = spec["slug"]
    omarchy_dir, themes_dir = _ensure_extra_parent("themes", "theme")
    target = themes_dir / slug
    require(not _path_exists(target), f"Theme destination already exists: {target}")
    for entry in installed_themes():
        require(
            not entry["canonical"] or entry["canonical"] != spec["canonical"],
            f"Theme origin {spec['canonical']} is already installed as {entry['slug']}.",
        )
    effective_url = _resolve_effective_url(omarchy_dir, spec)
    stage = None
    stage_dev = None
    stage_ino = None
    published = False
    try:
        stage, stage_dev, stage_ino = _clone_stage(omarchy_dir, effective_url, ".omasync-theme-stage.")
        _verify_repo_origin(stage, spec)
        target_oid = _repo_commit_oid(stage, spec)
        branch = _checkout_theme(stage, target_oid, pinned=bool(spec["pin"]))
        _validate_staged_tree(stage, label="theme")
        label = f"pinned commit {target_oid}" if spec["pin"] else f"unpinned HEAD commit {target_oid}"
        message = (
            f"Install theme {slug} from {spec['canonical']} at {label}? "
            "Writing into ~/.config/omarchy/themes does not activate it automatically."
        )
        if is_bundled_theme(slug):
            message += (
                f" Note: '{slug}' matches a bundled Omarchy theme and will overlay it "
                "if activated later."
            )
        confirm(clean(message))
        _verify_staged_clean(
            stage,
            target_oid,
            slug,
            spec=spec,
            kind="theme",
            branch=branch,
            stage_dev=stage_dev,
            stage_ino=stage_ino,
        )
        _ensure_extra_dir("themes", "theme")
        target = themes_dir / slug
        _publish_stage(
            stage,
            omarchy_dir,
            "themes",
            slug,
            label="theme",
            target=target,
            stage_dev=stage_dev,
            stage_ino=stage_ino,
        )
        published = True
    except BaseException:
        if stage is not None and not published:
            _cleanup_stage(omarchy_dir, stage, stage_dev, stage_ino)
        raise
    return slug


def _target_value(target, *, kind):
    if isinstance(target, dict):
        for key in ("extra_id", "plugin_id", "slug", "id", "raw", "url", "name"):
            val = target.get(key)
            if isinstance(val, str) and val:
                return val
        raise ValueError(f"Invalid {kind} target.")
    require(
        isinstance(target, str) and target.isprintable() and bool(target.strip()),
        f"Invalid {kind} target.",
    )
    return target.strip()


def _strip_target_prefix(kind, value):
    prefix = "plugin:" if kind == "plugin" else "theme:"
    other = "theme:" if kind == "plugin" else "plugin:"
    if value.startswith(other):
        raise ValueError(f"Expected a {kind} target.")
    if value.startswith(prefix):
        return value[len(prefix) :]
    return value


def _safe_folder_label(kind, raw):
    if not isinstance(raw, str):
        return ""
    if kind == "plugin" and PLUGIN_ID_RE.fullmatch(raw) is not None and ".." not in raw:
        return clean(raw)
    if kind == "theme" and THEME_SLUG_RE.fullmatch(raw) is not None and ".." not in raw:
        return clean(raw)
    return ""


def _resolve_target(kind, target, snapshot=None):
    snap = snapshot if snapshot is not None else _current_snapshot()
    entries = snap["plugins"] if kind == "plugin" else snap["themes"]
    folder_key = "id" if kind == "plugin" else "slug"
    label = "plugin" if kind == "plugin" else "theme"
    raw_value = _target_value(target, kind=kind)
    was_prefixed = raw_value.startswith(("plugin:", "theme:"))
    value = _strip_target_prefix(kind, raw_value)
    by_folder = {entry[folder_key]: entry for entry in entries}
    if value.startswith("unsupported:"):
        folder = value[len("unsupported:") :]
        if folder in by_folder:
            return by_folder[folder]
        safe = _safe_folder_label(kind, folder)
        if safe:
            raise ValueError(f"{label.capitalize()} is not installed: {safe}.")
        raise ValueError(f"{label.capitalize()} is not installed.")
    if was_prefixed and "#" in value:
        base, folder = value.rsplit("#", 1)
        base_canonical = normalize_github_origin(base)
        safe = _safe_folder_label(kind, folder)
        if base_canonical and safe:
            if folder not in by_folder:
                raise ValueError(f"{label.capitalize()} is not installed: {safe}.")
            entry = by_folder[folder]
            if entry.get("canonical") != base_canonical:
                raise ValueError(f"{label.capitalize()} folder {safe} does not match {base_canonical}.")
            return entry
    canonical = normalize_github_origin(value)
    if not canonical and value.lower().startswith("https://"):
        try:
            spec = parse_plugin_spec(value) if kind == "plugin" else parse_theme_spec(value)
            canonical = spec["canonical"]
        except (ValueError, TypeError):
            canonical = ""
    if canonical:
        matches = [entry for entry in entries if entry.get("canonical") == canonical]
        if len(matches) > 1:
            folders = ", ".join(sorted(match[folder_key] for match in matches))
            raise ValueError(
                f"Multiple installed {label}s share {canonical}; pass the exact folder name "
                f"({clean(folders)})."
            )
        if not matches:
            raise ValueError(f"No installed {label} matches {canonical}.")
        return matches[0]
    if value in by_folder:
        return by_folder[value]
    if (kind == "plugin" and PLUGIN_ID_RE.fullmatch(value) and ".." not in value) or (
        kind == "theme" and THEME_SLUG_RE.fullmatch(value) and ".." not in value
    ):
        raise ValueError(f"No installed {label} matches {clean(value)}.")
    raise ValueError(f"No installed {label} matches the requested target.")


def _read_manifest_field(root, key, limit):
    manifest = _read_manifest(root)
    return _manifest_field(manifest, key, limit)


def _check_remove_safety(kind, entry, *, active_theme=None):
    label = "Plugin" if kind == "plugin" else "Theme"
    folder_key = "id" if kind == "plugin" else "slug"
    require(isinstance(entry, dict), f"Invalid {label.lower()} entry.")
    folder = entry.get(folder_key, "")
    if kind == "plugin":
        require(
            isinstance(folder, str)
            and PLUGIN_ID_RE.fullmatch(folder) is not None
            and ".." not in folder,
            f"Invalid plugin folder name: {folder!r}",
        )
    else:
        require(
            isinstance(folder, str)
            and THEME_SLUG_RE.fullmatch(folder) is not None
            and ".." not in folder,
            f"Invalid theme folder name: {folder!r}",
        )
    subdir = "plugins" if kind == "plugin" else "themes"
    sub_path = common.HOME / ".config/omarchy" / subdir
    expected = sub_path / folder
    try:
        dir_fd = open_dir_chain(
            common.HOME, (".config", "omarchy", subdir), create=False, path_label=str(sub_path)
        )
    except FileNotFoundError:
        raise ValueError(f"{label} is not installed: {clean(folder)}") from None
    try:
        try:
            st = os.lstat(folder, dir_fd=dir_fd)
        except FileNotFoundError:
            raise ValueError(f"{label} is not installed: {clean(folder)}") from None
    finally:
        os.close(dir_fd)
    require(not stat.S_ISLNK(st.st_mode), f"Refusing to remove symlinked {kind} folder: {expected}")
    require(stat.S_ISDIR(st.st_mode), f"Expected directory for {label.lower()}: {expected}")
    require(not entry.get("linked"), f"Refusing to remove linked development {kind}: {clean(folder)}")
    if kind == "plugin":
        manifest_id = ""
        if _path_exists(expected / "manifest.json"):
            manifest, manifest_error = _read_manifest_with_error(expected)
            require(
                not manifest_error,
                f"Plugin {clean(folder)} manifest.json cannot be safely verified; remove it manually.",
            )
            raw_manifest_id = manifest.get("id")
            require(
                isinstance(raw_manifest_id, str) and bool(raw_manifest_id),
                f"Plugin {clean(folder)} manifest.json cannot be safely verified; remove it manually.",
            )
            manifest_id = raw_manifest_id
        require(
            not entry.get("is_self")
            and manifest_id != OMASYNC_ID
            and not _is_omasync_checkout(folder, expected, manifest_id),
            "Refusing to remove Omasync itself.",
        )
        require(
            not (manifest_id and manifest_id != folder),
            f"Plugin folder {clean(folder)} does not match manifest id; remove it manually.",
        )
    else:
        active = current_theme_slug(strict=True)
        require(
            folder != active,
            f"Theme '{folder}' is currently active. Switch to another theme first "
            "(omarchy theme set <other>) before removing it.",
        )
    require(
        _is_real_git_dir(expected),
        f"{label} {clean(folder)} is not a Git checkout; remove it manually.",
    )
    require(
        bool(entry.get("origin_verified")),
        f"Unable to verify {label.lower()} {clean(folder)} Git origin; review or remove it manually.",
    )
    env = scrubbed_git_env(
        {
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_NO_LAZY_FETCH": "1",
        }
    )

    def git(*args, timeout=10):
        return _run(
            "git",
            f"--git-dir={expected / '.git'}",
            f"--work-tree={expected}",
            "--no-pager",
            "-c",
            "core.hooksPath=/dev/null",
            "-c",
            "core.fsmonitor=false",
            "-c",
            "core.ignoreCase=false",
            *args,
            check=False,
            env=env,
            replace_env=True,
            max_stdout=64_000,
            max_stderr=64_000,
            timeout=timeout,
            return_result=True,
        )

    for marker in _IN_PROGRESS_GIT_MARKERS:
        require(
            not _path_exists(expected / ".git" / marker),
            f"{label} {clean(folder)} has an unfinished Git operation or autostash state; "
            "resolve or remove it manually.",
        )

    worktrees = git("worktree", "list", "--porcelain")
    require(
        worktrees.returncode == 0,
        f"Unable to verify {label.lower()} {clean(folder)} worktrees: "
        f"{_error_text(worktrees) or 'git worktree list failed'}",
    )
    worktree_paths = [
        line[len("worktree ") :]
        for line in _result_text(worktrees).splitlines()
        if line.startswith("worktree ")
    ]
    worktree_ok = len(worktree_paths) == 1
    if worktree_ok:
        try:
            worktree_ok = Path(worktree_paths[0]).resolve() == expected.resolve()
        except (OSError, RuntimeError, ValueError):
            worktree_ok = False
    require(
        worktree_ok,
        f"{label} {clean(folder)} has additional linked worktrees; "
        "remove them before removing this checkout.",
    )
    worktrees_path = expected / ".git" / "worktrees"
    try:
        worktrees_st = os.lstat(worktrees_path)
    except FileNotFoundError:
        worktrees_st = None
    except OSError:
        raise ValueError(
            f"Unable to verify {label.lower()} {clean(folder)} worktrees; remove it manually."
        ) from None
    require(
        worktrees_st is None,
        f"{label} {clean(folder)} has additional linked worktrees; "
        "remove them before removing this checkout.",
    )

    staged_files = git("ls-files", "--stage")
    require(
        staged_files.returncode == 0,
        f"Unable to verify {label.lower()} {clean(folder)} tracked files: "
        f"{_error_text(staged_files) or 'git ls-files --stage failed'}",
    )
    require(
        not any(line.startswith("160000 ") for line in _result_text(staged_files).splitlines()),
        f"{label} {clean(folder)} contains Git submodules; review or remove it manually.",
    )
    require(
        not _path_exists(expected / ".gitmodules") and not _path_exists(expected / ".git" / "modules"),
        f"{label} {clean(folder)} contains Git submodules; review or remove it manually.",
    )

    tracked_files = git("ls-files", "-z")
    require(
        tracked_files.returncode == 0,
        f"Unable to verify {label.lower()} {clean(folder)} tracked files: "
        f"{_error_text(tracked_files) or 'git ls-files -z failed'}",
    )
    tracked_set = _result_nul_set(tracked_files)

    def _fail_walk(exc):
        raise exc

    try:
        for dirpath, dirnames, filenames in os.walk(
            expected, topdown=True, onerror=_fail_walk, followlinks=False
        ):
            current = Path(dirpath)
            if current == expected:
                if ".git" in dirnames:
                    dirnames.remove(".git")
            elif ".git" in dirnames or ".git" in filenames:
                raise ValueError(
                    f"Refusing to remove {label.lower()} {clean(folder)}: "
                    "it contains a nested Git repository; review or remove it manually."
                )
            for filename in filenames:
                rel = (current / filename).relative_to(expected).as_posix()
                if rel not in tracked_set:
                    raise ValueError(
                        f"Refusing to remove dirty {label.lower()} {clean(folder)}: "
                        f"{label} {clean(folder)} has untracked or hidden files; "
                        "review or remove it manually."
                    )
    except OSError:
        raise ValueError(
            f"{label} {clean(folder)} contains unreadable directories or files; "
            "review or remove it manually."
        ) from None

    status = git("status", "--porcelain=v1", "-uall", "--ignored=matching", "--ignore-submodules=none")
    require(
        status.returncode == 0,
        f"Unable to verify {label.lower()} {clean(folder)} working tree: "
        f"{_error_text(status) or 'git status failed'}",
    )
    require(
        not status.stderr,
        f"Unable to verify {label.lower()} {clean(folder)} working tree: "
        f"{_error_text(status) or 'git status failed'}",
    )
    require(
        not _result_text(status),
        f"Refusing to remove dirty {label.lower()} {clean(folder)}: commit, stash, or clean "
        "local, untracked, or ignored files first.",
    )
    stash = git("stash", "list")
    require(
        stash.returncode == 0,
        f"Unable to verify {label.lower()} {clean(folder)} stashes: "
        f"{_error_text(stash) or 'git stash list failed'}",
    )
    require(
        not _result_text(stash),
        f"Refusing to remove {label.lower()} {clean(folder)}: it has stashed changes. "
        "Drop or apply stashes before removing.",
    )
    for ref in ("MERGE_AUTOSTASH", "AUTO_MERGE", "refs/stash"):
        pending = git("rev-parse", "--verify", "--quiet", ref)
        require(
            pending.returncode != 0,
            f"{label} {clean(folder)} has an unfinished Git operation or autostash state; "
            "resolve or remove it manually.",
        )
    index_flags = git("ls-files", "-v")
    require(
        index_flags.returncode == 0,
        f"Unable to verify {label.lower()} {clean(folder)} tracked files: "
        f"{_error_text(index_flags) or 'git ls-files failed'}",
    )
    require(
        all(not line or line.startswith("H ") for line in _result_text(index_flags).splitlines()),
        f"{label} {clean(folder)} has Git index flags (--skip-worktree or --assume-unchanged) "
        "that may hide local changes; review or remove it manually.",
    )
    diff_index = git("diff-index", "--quiet", "--ignore-submodules=none", "HEAD", "--")
    if diff_index.returncode == 1:
        raise ValueError(
            f"Refusing to remove dirty {label.lower()} {clean(folder)}: "
            "commit, stash, or clean local changes first."
        )
    require(
        diff_index.returncode == 0,
        f"Unable to verify {label.lower()} {clean(folder)} tracked files: "
        f"{_error_text(diff_index) or 'git diff-index failed'}",
    )
    refs = git("for-each-ref", "refs/remotes/origin")
    require(
        refs.returncode == 0 and bool(_result_text(refs)),
        f"Refusing removal: cannot verify local commits against remote origin for "
        f"{label.lower()} {clean(folder)}.",
    )
    all_unpublished = git("rev-list", "--all", "--not", "--remotes=origin")
    require(
        all_unpublished.returncode == 0,
        f"Refusing removal: cannot verify local commits against remote origin for "
        f"{label.lower()} {clean(folder)}.",
    )
    require(
        not _result_text(all_unpublished),
        f"Refusing removal: {label.lower()} {clean(folder)} has unpublished local commits or branches.",
    )
    head_pending = git("rev-list", "HEAD", "--not", "--remotes=origin")
    require(
        head_pending.returncode == 0,
        f"Refusing removal: cannot verify local commits against remote origin for "
        f"{label.lower()} {clean(folder)}.",
    )
    require(
        not _result_text(head_pending),
        f"Refusing removal: {label.lower()} {clean(folder)} has unpublished local commits.",
    )
    local_refs = git("for-each-ref", "--format=%(refname:short)", "refs/heads")
    remote_refs = git("for-each-ref", "--format=%(refname:short)", "refs/remotes/origin")
    require(
        local_refs.returncode == 0 and remote_refs.returncode == 0,
        f"Refusing removal: cannot verify local branches against remote origin for "
        f"{label.lower()} {clean(folder)}.",
    )
    remote_branches = set()
    for ref in _result_text(remote_refs).splitlines():
        ref = ref.strip()
        if not ref.startswith("origin/"):
            continue
        short = ref[len("origin/") :]
        if short and short != "HEAD":
            remote_branches.add(short)
    for branch in _result_text(local_refs).splitlines():
        branch = branch.strip()
        if not branch:
            continue
        require(
            branch in remote_branches,
            f"{label} {clean(folder)} has local-only branch(es); review or remove it manually.",
        )
    return expected


def check_removable(kind, entry, *, active_theme=None):
    if not isinstance(entry, dict) or "path" not in entry:
        entry = _resolve_target(kind, entry)
    _check_remove_safety(kind, entry, active_theme=active_theme)
    return True


def _effective_cfg(cfg):
    if cfg is not None:
        return cfg
    cfg_mod = sys.modules.get("configuration")
    if cfg_mod is None:
        return {}
    try:
        return cfg_mod.config()
    except (OSError, ValueError):
        return {}


def _extra_configured(kind, entry, cfg):
    canonical = entry.get("canonical", "")
    if not canonical or not isinstance(cfg, dict):
        return False
    section = "plugins" if kind == "plugin" else "themes"
    parser = parse_plugin_spec if kind == "plugin" else parse_theme_spec
    table = cfg.get(section, {})
    if not isinstance(table, dict):
        return False
    for group in ("install", "skip"):
        for raw in table.get(group, []):
            if not isinstance(raw, str):
                continue
            try:
                spec = parser(raw)
            except (ValueError, TypeError):
                continue
            if spec["canonical"] == canonical:
                return True
    return False


def _removal_message(kind, entry, configured):
    folder = entry["id"] if kind == "plugin" else entry["slug"]
    section = "plugins" if kind == "plugin" else "themes"
    canonical = entry.get("canonical", "")
    origin_text = canonical or "unsupported Git origin"
    configured_text = f"configured in [{section}]" if configured else f"not configured in [{section}]"
    return clean(
        f"Remove {kind} {folder} ({origin_text})? This {kind} is {configured_text}. "
        "Saved configuration is left intact, so a future omasync apply may reinstall it "
        "unless you mark it skipped or clear the preference."
    )


def _public_entry(entry):
    return {
        key: value for key, value in entry.items() if key not in ("origin", "origins", "origin_verified")
    }


def preview_remove(kind, target, *, cfg=None, snapshot=None, active_theme=None):
    entry = _resolve_target(kind, target, snapshot=snapshot)
    _check_remove_safety(kind, entry, active_theme=active_theme)
    configured = _extra_configured(kind, entry, _effective_cfg(cfg))
    folder = entry["id"] if kind == "plugin" else entry["slug"]
    return {
        "kind": kind,
        "id": folder if kind == "plugin" else "",
        "slug": folder if kind == "theme" else "",
        "name": entry.get("canonical") or folder,
        "extra_id": folder,
        "entry": _public_entry(entry),
        "configured": configured,
        "removable": True,
        "reason": "",
        "message": _removal_message(kind, entry, configured),
    }


def _remove_extra(kind, target, confirm, *, cfg=None, snapshot=None):
    label = "plugin" if kind == "plugin" else "theme"
    folder_key = "id" if kind == "plugin" else "slug"
    entry = _resolve_target(kind, target, snapshot=snapshot)
    _check_remove_safety(kind, entry)
    configured = _extra_configured(kind, entry, _effective_cfg(cfg))
    folder = entry[folder_key]
    canonical = entry.get("canonical", "")
    initial_origins = entry.get("origins", ())
    try:
        initial_st = os.lstat(entry["path"])
    except OSError:
        raise ValueError(f"{label.capitalize()} is not installed: {clean(folder)}") from None
    initial_identity = (initial_st.st_dev, initial_st.st_ino)
    confirm(_removal_message(kind, entry, configured))
    post_snap = _current_snapshot()
    fresh = _resolve_target(kind, target, snapshot=post_snap)
    require(
        fresh.get(folder_key) == folder,
        f"{label.capitalize()} identity changed after review; refusing to remove.",
    )
    require(
        bool(fresh.get("origin_verified")),
        f"Unable to verify {label.lower()} {clean(folder)} Git origin after confirmation; refusing removal.",
    )
    require(
        fresh.get("canonical", "") == canonical and fresh.get("origins", ()) == initial_origins,
        f"{label} {clean(folder)} origin changed during confirmation; refusing removal.",
    )
    try:
        post_st = os.lstat(fresh["path"])
    except OSError:
        raise ValueError(
            f"{label.capitalize()} identity or origin changed after review; refusing to remove."
        ) from None
    require(
        (post_st.st_dev, post_st.st_ino) == initial_identity,
        f"{label.capitalize()} identity or origin changed after review; refusing to remove.",
    )
    _check_remove_safety(kind, fresh)
    require(shutil.which("omarchy") is not None, f"omarchy is required to remove {kind}s.")
    subdir = "plugins" if kind == "plugin" else "themes"
    target_path = common.HOME / ".config/omarchy" / subdir / folder
    if kind == "plugin":
        result = _run(
            "omarchy",
            "plugin",
            "remove",
            folder,
            "--yes",
            check=False,
            timeout=120,
            max_stdout=64_000,
            max_stderr=64_000,
            return_result=True,
        )
        if result.returncode != 0:
            if not _path_exists(target_path):
                raise ValueError(
                    clean(
                        f"Plugin {folder} directory was removed, but omarchy plugin remove failed: "
                        f"{_error_text(result) or 'omarchy plugin remove failed'}. "
                        "Recover with: omarchy-shell shell rescanPlugins"
                    )
                )
            raise ValueError(clean(_error_text(result) or f"omarchy plugin remove {folder} failed."))
    else:
        require(_path_exists(target_path), f"Theme is not installed: {clean(folder)}")
        require(
            current_theme_slug(strict=True) != folder,
            f"Theme '{folder}' is currently active. Switch to another theme first "
            "(omarchy theme set <other>) before removing it.",
        )
        result = _run(
            "omarchy",
            "theme",
            "remove",
            folder,
            check=False,
            timeout=120,
            max_stdout=64_000,
            max_stderr=64_000,
            return_result=True,
        )
        if result.returncode != 0:
            if not _path_exists(target_path):
                raise ValueError(
                    clean(
                        f"Theme {folder} directory was removed, but omarchy theme remove failed: "
                        f"{_error_text(result) or 'omarchy theme remove failed'}."
                    )
                )
            raise ValueError(clean(_error_text(result) or f"omarchy theme remove {folder} failed."))
    return {
        "kind": kind,
        "name": folder,
        "id": folder if kind == "plugin" else "",
        "slug": folder if kind == "theme" else "",
        "extra_id": folder,
        "canonical": canonical,
        "configured": configured,
        "removed": True,
    }


def remove_plugin(target, confirm, *, cfg=None, snapshot=None):
    return _remove_extra("plugin", target, confirm, cfg=cfg, snapshot=snapshot)


def remove_theme(target, confirm, *, cfg=None, snapshot=None):
    return _remove_extra("theme", target, confirm, cfg=cfg, snapshot=snapshot)


def _section_table(cfg, section):
    if not isinstance(cfg, dict):
        return {}
    table = cfg.get(section, {})
    return table if isinstance(table, dict) else {}


def _installed_by_canonical(installed):
    mapping = {}
    for entry in installed:
        if entry.get("canonical"):
            mapping.setdefault(entry["canonical"], []).append(entry)
    return mapping


def _pin_drift(installed_entry, spec, *, kind="plugin"):
    pin = spec["pin"]
    if not pin:
        return None
    label = "plugin" if kind == "plugin" else "theme"
    folder = installed_entry["id"] if kind == "plugin" else installed_entry["slug"]
    path = installed_entry["path"]
    pinned = _plugin_git(path, "cat-file", "-e", f"{pin}^{{commit}}")
    if pinned.returncode != 0:
        return {
            "state": "unavailable",
            "message": f"Pinned commit {pin[:12]} is not present locally for {label} {folder}.",
        }
    head_result = _plugin_git(path, "rev-parse", "--verify", "HEAD")
    if head_result.returncode != 0:
        return {
            "state": "unavailable",
            "message": f"Installed {label} {folder} has no resolvable HEAD commit.",
        }
    head = _result_text(head_result).lower()
    if head == pin:
        return None
    ancestor = _plugin_git(path, "merge-base", "--is-ancestor", pin, head)
    if ancestor.returncode == 0:
        return {
            "state": "ahead",
            "message": (
                f"Installed {label} {folder} is ahead of pinned commit {pin[:12]} "
                f"(HEAD {head[:12]} contains the pin)."
            ),
        }
    return {
        "state": "diverged",
        "message": (
            f"Installed {label} {folder} has diverged from pinned commit {pin[:12]} "
            f"(HEAD {head[:12]} does not contain the pin)."
        ),
    }


_plugin_pin_drift = _pin_drift


def _drift_item(kind, spec, entry, drift):
    if kind == "plugin":
        return {
            "kind": "plugin-drift",
            "name": spec["raw"],
            "plugin_id": entry["id"],
            "pin": spec["pin"],
            "state": drift["state"],
            "advisory": True,
            "linked": entry["linked"],
            "value": drift["message"],
        }
    return {
        "kind": "theme-drift",
        "name": spec["raw"],
        "slug": entry["slug"],
        "pin": spec["pin"],
        "state": drift["state"],
        "advisory": True,
        "linked": entry["linked"],
        "value": drift["message"],
    }


def plugin_drift(cfg, snapshot=None):
    snap = snapshot if snapshot is not None else _current_snapshot()
    by_canonical = _installed_by_canonical(snap["plugins"])
    rows = []
    for raw in _section_table(cfg, "plugins").get("install", []):
        spec = parse_plugin_spec(raw)
        if not spec["pin"]:
            continue
        for entry in by_canonical.get(spec["canonical"], []):
            drift = _pin_drift(entry, spec, kind="plugin")
            if drift:
                rows.append(_drift_item("plugin", spec, entry, drift))
    return rows


def theme_drift(cfg, snapshot=None):
    snap = snapshot if snapshot is not None else _current_snapshot()
    by_canonical = _installed_by_canonical(snap["themes"])
    rows = []
    for raw in _section_table(cfg, "themes").get("install", []):
        spec = parse_theme_spec(raw)
        if not spec["pin"]:
            continue
        for entry in by_canonical.get(spec["canonical"], []):
            drift = _pin_drift(entry, spec, kind="theme")
            if drift:
                rows.append(_drift_item("theme", spec, entry, drift))
    return rows


def _configured_canonicals(cfg, section, parser):
    canonicals = set()
    table = _section_table(cfg, section)
    for group in ("install", "skip"):
        for raw in table.get(group, []):
            try:
                spec = parser(raw)
            except (ValueError, TypeError):
                continue
            canonicals.add(spec["canonical"])
    return canonicals


def _is_adoptable(kind, entry):
    if kind == "theme":
        return bool(entry.get("eligible_adopt", True))
    if "eligible_adopt" in entry:
        return bool(entry["eligible_adopt"])
    return bool(entry.get("has_git")) and not entry.get("linked") and not entry.get("is_self")


def _unmanaged_items(kind, cfg, snapshot=None):
    snap = snapshot if snapshot is not None else _current_snapshot()
    section = "plugins" if kind == "plugin" else "themes"
    parser = parse_plugin_spec if kind == "plugin" else parse_theme_spec
    configured = _configured_canonicals(cfg, section, parser)
    entries = snap["plugins"] if kind == "plugin" else snap["themes"]
    rows = []
    for entry in entries:
        if not _is_adoptable(kind, entry):
            continue
        if kind == "plugin" and entry.get("is_self"):
            continue
        canonical = entry.get("canonical", "")
        if canonical and canonical in configured:
            continue
        supported = bool(entry.get("supported"))
        https_url = entry.get("https_url") or canonical
        if kind == "plugin":
            folder = entry["id"]
            if supported:
                name = canonical
                value = (
                    f"Unmanaged plugin {folder} ({canonical}). Run omasync plugins adopt "
                    "or add to [plugins]."
                )
            else:
                name = folder
                value = f"Unmanaged plugin {folder} (unsupported or missing GitHub origin)."
            item = {
                "kind": "plugin-unmanaged",
                "advisory": True,
                "name": name,
                "plugin_id": folder,
                "extra_id": folder,
                "url": https_url if supported else "",
                "supported": supported,
                "unsupported_reason": entry.get("unsupported_reason", ""),
                "value": clean(value),
            }
        else:
            slug = entry["slug"]
            if supported:
                name = canonical
                value = (
                    f"Unmanaged theme {slug} ({canonical}). Run omasync themes adopt or add to [themes]."
                )
            else:
                name = slug
                value = f"Unmanaged theme {slug} (unsupported or missing GitHub origin)."
            item = {
                "kind": "theme-unmanaged",
                "advisory": True,
                "name": name,
                "slug": slug,
                "extra_id": slug,
                "url": https_url if supported else "",
                "supported": supported,
                "unsupported_reason": entry.get("unsupported_reason", ""),
                "value": clean(value),
            }
        rows.append(item)
    return rows


def unmanaged_plugins(cfg, snapshot=None):
    return _unmanaged_items("plugin", cfg, snapshot=snapshot)


def unmanaged_themes(cfg, snapshot=None):
    return _unmanaged_items("theme", cfg, snapshot=snapshot)


def plan_items(cfg, snapshot=None):
    snap = snapshot if snapshot is not None else _current_snapshot()
    result = []
    plugin_installed = _installed_by_canonical(snap["plugins"])
    for raw in _section_table(cfg, "plugins").get("install", []):
        spec = parse_plugin_spec(raw)
        matches = plugin_installed.get(spec["canonical"], [])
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
                drift = _pin_drift(entry, spec, kind="plugin")
                if drift:
                    result.append(_drift_item("plugin", spec, entry, drift))
    theme_installed = _installed_by_canonical(snap["themes"])
    themes_dir = common.HOME / ".config/omarchy/themes"
    for raw in _section_table(cfg, "themes").get("install", []):
        spec = parse_theme_spec(raw)
        matches = theme_installed.get(spec["canonical"], [])
        if matches:
            if spec["pin"]:
                for entry in matches:
                    drift = _pin_drift(entry, spec, kind="theme")
                    if drift:
                        result.append(_drift_item("theme", spec, entry, drift))
            continue
        target = themes_dir / spec["slug"]
        if _path_exists(target):
            result.append(
                {
                    "kind": "theme-collision",
                    "advisory": True,
                    "slug": spec["slug"],
                    "name": spec["raw"],
                    "value": clean(
                        f"Theme destination ~/.config/omarchy/themes/{spec['slug']} already exists; "
                        f"remove or move it before installing {spec['canonical']}."
                    ),
                }
            )
            continue
        result.append(
            {
                "kind": "theme",
                "name": spec["raw"],
                "url": spec["clone_url"],
                "canonical": spec["canonical"],
                "slug": spec["slug"],
                "pin": spec["pin"],
                "overlay": is_bundled_theme(spec["slug"]),
            }
        )
    result.extend(unmanaged_plugins(cfg, snapshot=snap))
    result.extend(unmanaged_themes(cfg, snapshot=snap))
    return result


def _configured_spec_map(cfg, section, parser):
    table = _section_table(cfg, section)
    specs = {}
    for group in ("install", "skip"):
        for raw in table.get(group, []):
            try:
                spec = parser(raw)
            except (ValueError, TypeError):
                continue
            specs[spec["canonical"]] = (group, spec)
    return specs


def _provenance_fields(prov_entry, desired):
    if not prov_entry:
        return {
            "preference_scope": "",
            "preference_scopes": [],
            "inherited_scope": "",
            "inherited_action": "",
        }
    return {
        "preference_scope": prov_entry.get("scope", "") if desired else "",
        "preference_scopes": list(prov_entry.get("scopes", [])),
        "preference_actions": {
            scope: spec["action"] for scope, spec in prov_entry.get("spec_by_scope", {}).items()
        },
        "inherited_scope": prov_entry.get("inherited_scope", "") if desired else "",
        "inherited_action": prov_entry.get("inherited_action", "") if desired else "",
    }


def _dedupe_aliases(*values):
    out = []
    seen = set()
    for value in values:
        if not value or value in seen:
            continue
        seen.add(value)
        out.append(value)
    return out


def _base_extra_row(kind):
    is_plugin = kind == "plugin"
    return {
        "name": "",
        "display_name": "",
        "category_path": ["plugins" if is_plugin else "themes"],
        "search_aliases": [],
        "version": "",
        "description": "",
        "installed": False,
        "default": False,
        "category": "Plugins" if is_plugin else "Themes",
        "app_type": "plugin" if is_plugin else "theme",
        "route": [],
        "source": "GitHub",
        "desired": "",
        "preference_scope": "",
        "preference_scopes": [],
        "inherited_scope": "",
        "inherited_action": "",
        "installer_kind": "plugin" if is_plugin else "theme",
        "installer_packages": [],
        "eligible": False,
        "note": "",
        "aur": False,
        "manual": False,
        "package": False,
        "protected": False,
        "unmanaged": False,
        "supported": False,
        "unsupported_reason": "",
        "url": "",
        "spec": "",
        "pin": "",
        "extra_id": "",
        "expected_slug": "",
        "linked": False,
        "active_theme": False,
        "removable": False,
        "remove_reason": "",
        "change": "",
        "drift_state": "",
        "duplicate_origin": False,
    }


def _cheap_removable(kind, entry, active_theme, active_theme_error=False):
    folder = entry["id"] if kind == "plugin" else entry["slug"]
    label = "Plugin" if kind == "plugin" else "Theme"
    if kind == "theme" and active_theme_error:
        return False, _THEME_VERIFY_CHEAP_ERROR
    if kind == "theme" and folder == active_theme:
        return (
            False,
            (
                f"Theme '{folder}' is currently active. Switch to another theme first "
                "(omarchy theme set <other>) before removing it."
            ),
        )
    if entry.get("linked"):
        return False, f"Linked development {kind} folders cannot be removed automatically."
    if kind == "plugin" and entry.get("is_self"):
        return False, "Omasync cannot remove itself."
    if kind == "plugin" and entry.get("manifest_error"):
        return False, "Plugin manifest.json cannot be safely verified; remove it manually."
    if kind == "plugin" and entry.get("manifest_mismatch"):
        return (
            False,
            f"Plugin folder {folder} does not match its manifest id; remove it manually.",
        )
    if not entry.get("has_git"):
        return False, f"{label} {folder} is not a Git checkout; remove it manually."
    return True, ""


def _inventory_kind_rows(kind, cfg, provenance, snap, active_theme):
    section = "plugins" if kind == "plugin" else "themes"
    parser = parse_plugin_spec if kind == "plugin" else parse_theme_spec
    prefix = "plugin:" if kind == "plugin" else "theme:"
    folder_key = "id" if kind == "plugin" else "slug"
    entries = snap["plugins"] if kind == "plugin" else snap["themes"]
    active_theme_error = bool(snap.get("active_theme_error", False))
    all_by_canonical = _installed_by_canonical(entries)
    configured = _configured_spec_map(cfg, section, parser)
    configured_canonicals = set(configured)
    rows = []

    def configured_row(canonical, desired, spec, entry, duplicate):
        folder = entry[folder_key]
        row = _base_extra_row(kind)
        row["name"] = f"{prefix}{canonical}#{folder}" if duplicate else prefix + canonical
        if kind == "plugin":
            row["display_name"] = entry.get("manifest_name") or folder or spec.get("repo") or canonical
            row["version"] = entry.get("manifest_version", "")
            row["description"] = entry.get("manifest_description", "")
        else:
            row["display_name"] = entry.get("display_name") or theme_display_name(folder)
        row["installed"] = True
        row["desired"] = desired
        row["source"] = "GitHub"
        row["installer_kind"] = kind
        row["eligible"] = True
        row["supported"] = True
        row["unsupported_reason"] = ""
        row["url"] = entry.get("https_url") or spec["https_url"]
        row["spec"] = spec["raw"]
        row["pin"] = spec["pin"]
        row["extra_id"] = folder
        row["expected_slug"] = spec.get("slug", "") if kind == "theme" else ""
        row["linked"] = bool(entry.get("linked"))
        row["active_theme"] = bool(kind == "theme" and folder == active_theme)
        row["protected"] = bool(kind == "plugin" and entry.get("is_self"))
        removable, reason = _cheap_removable(kind, entry, active_theme, active_theme_error)
        row["removable"] = removable
        row["remove_reason"] = reason
        if spec["pin"]:
            drift = _pin_drift(entry, spec, kind=kind)
            if drift:
                row["change"] = drift["message"]
                row["drift_state"] = drift["state"]
        row["duplicate_origin"] = duplicate
        prov_entry = provenance.get(prefix + canonical)
        row.update(_provenance_fields(prov_entry, desired))
        aliases = [row["name"], folder, canonical]
        if row["display_name"]:
            aliases.append(row["display_name"])
        if kind == "plugin" and entry.get("manifest_id"):
            aliases.append(entry["manifest_id"])
        if spec.get("repo"):
            aliases.append(spec["repo"])
        if spec.get("slug"):
            aliases.append(spec["slug"])
        row["search_aliases"] = _dedupe_aliases(*(clean(a).lower() for a in aliases if a))
        return row

    def absent_row(canonical, desired, spec):
        row = _base_extra_row(kind)
        row["name"] = prefix + canonical
        if kind == "plugin":
            row["display_name"] = spec.get("repo") or canonical
        else:
            row["display_name"] = theme_display_name(spec["slug"])
        row["installed"] = False
        row["desired"] = desired
        row["source"] = "GitHub"
        row["installer_kind"] = kind
        row["eligible"] = True
        row["supported"] = True
        row["unsupported_reason"] = ""
        row["url"] = spec["https_url"]
        row["spec"] = spec["raw"]
        row["pin"] = spec["pin"]
        row["extra_id"] = spec["slug"] if kind == "theme" else ""
        row["expected_slug"] = spec["slug"] if kind == "theme" else ""
        prov_entry = provenance.get(prefix + canonical)
        row.update(_provenance_fields(prov_entry, desired))
        aliases = [row["name"], canonical, row["display_name"]]
        if spec.get("repo"):
            aliases.append(spec["repo"])
        if spec.get("slug"):
            aliases.append(spec["slug"])
        row["search_aliases"] = _dedupe_aliases(*(clean(a).lower() for a in aliases if a))
        return row

    for canonical, (desired, spec) in configured.items():
        matches = all_by_canonical.get(canonical, [])
        if not matches:
            rows.append(absent_row(canonical, desired, spec))
            continue
        duplicate = len(matches) > 1
        for entry in matches:
            rows.append(configured_row(canonical, desired, spec, entry, duplicate))

    unmanaged_entries = [
        entry
        for entry in entries
        if _is_adoptable(kind, entry)
        and not (kind == "plugin" and entry.get("is_self"))
        and not (entry.get("canonical") and entry.get("canonical") in configured_canonicals)
    ]
    for entry in unmanaged_entries:
        folder = entry[folder_key]
        canonical = entry.get("canonical", "")
        supported = bool(entry.get("supported"))
        row = _base_extra_row(kind)
        if supported:
            duplicate = len(all_by_canonical.get(canonical, [])) > 1
            row["name"] = f"{prefix}{canonical}#{folder}" if duplicate else prefix + canonical
            row["duplicate_origin"] = duplicate
            row["url"] = entry.get("https_url") or canonical
            row["spec"] = canonical
            row["source"] = "GitHub"
            row["installer_kind"] = kind
            row["eligible"] = True
        else:
            row["name"] = f"{prefix}unsupported:{folder}"
            row["url"] = ""
            row["spec"] = folder
            row["source"] = "Git"
            row["installer_kind"] = "manual"
            row["eligible"] = False
        if kind == "plugin":
            row["display_name"] = entry.get("manifest_name") or folder
            row["version"] = entry.get("manifest_version", "")
            row["description"] = entry.get("manifest_description", "")
        else:
            row["display_name"] = entry.get("display_name") or theme_display_name(folder)
        row["installed"] = True
        row["unmanaged"] = True
        row["supported"] = supported
        row["unsupported_reason"] = entry.get("unsupported_reason", "")
        row["extra_id"] = folder
        if kind == "theme" and supported:
            try:
                expected_slug = parse_theme_spec(entry.get("https_url") or canonical)["slug"]
            except (ValueError, TypeError):
                expected_slug = ""
        else:
            expected_slug = ""
        row["expected_slug"] = expected_slug
        row["linked"] = bool(entry.get("linked"))
        row["active_theme"] = bool(kind == "theme" and folder == active_theme)
        row["protected"] = bool(kind == "plugin" and entry.get("is_self"))
        removable, reason = _cheap_removable(kind, entry, active_theme, active_theme_error)
        row["removable"] = removable
        row["remove_reason"] = reason
        row.update(_provenance_fields(None, ""))
        aliases = [row["name"], folder]
        if supported:
            aliases.append(canonical)
        if row["display_name"]:
            aliases.append(row["display_name"])
        if kind == "plugin" and entry.get("manifest_id"):
            aliases.append(entry["manifest_id"])
        row["search_aliases"] = _dedupe_aliases(*(clean(a).lower() for a in aliases if a))
        rows.append(row)
    return rows


def inventory_rows(cfg, *, provenance=None, view="all", snapshot=None, kinds=("plugin", "theme")):
    if view in ("defaults", "catalog"):
        return []
    snap = snapshot if snapshot is not None else _current_snapshot()
    active_theme = snap.get("active_theme", "")
    rows = []
    for kind in kinds:
        if kind not in ("plugin", "theme"):
            continue
        rows.extend(_inventory_kind_rows(kind, cfg, provenance or {}, snap, active_theme))
    if view == "unmanaged":
        rows = [row for row in rows if row.get("unmanaged")]
    elif view == "user":
        rows = [row for row in rows if row.get("desired") or row.get("installed")]
    rows.sort(key=lambda row: row["name"].lower())
    return rows

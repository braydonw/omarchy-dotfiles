"""Git with a fixed work tree. Nothing here searches the caller's current repo."""

import errno
import hashlib
import json
import os
import re
import secrets
import selectors
import stat
import subprocess
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

import secret_scan
from common import (
    BW_MISE,
    HOME,
    LOCAL,
    STATE,
    OperationCanceled,
    _kill_process_group,
    atomic,
    backup,
    cancel_requested,
    clean,
    dump,
    emit_panel_event,
    local,
    non_cancellable,
    open_dir_chain,
    preflight_unlink_under,
    profile,
    read,
    read_bytes_under,
    read_json_under,
    require,
    run,
    scrubbed_git_env,
    unlink_under,
)

PRIVATE = (
    ".dotfiles",
    str(BW_MISE.relative_to(HOME)),
    ".config/Bitwarden CLI",
    ".config/Bitwarden",
    ".ssh",
    ".gnupg",
    ".secrets.env",
    ".config/gh/hosts.yml",
    ".config/omasync/local.toml",
    ".config/dotfiles/local.toml",
    ".config/opencode/service.json",
    ".local/state/omasync",
    ".local/state/dotfiles",
    ".config/mise/conf.d/dotfiles-bitwarden.toml",
    ".config/omarchy/plugins/braydonw.omasync",
    ".local/bin/omasync",
    ".config/systemd/user/omasync.timer",
    ".config/systemd/user/omasync.service",
    ".config/systemd/user/timers.target.wants/omasync.timer",
    ".config/hypr/input-local.lua",
    ".agents/skills/omasync",
    ".aws",
    ".git-credentials",
)
EXCLUDES = (
    str(BW_MISE.relative_to(HOME)),
    ".config/omasync/local.toml",
    ".config/omarchy/plugins/braydonw.omasync",
    ".local/bin/omasync",
    ".local/state/omasync/",
    ".agents/skills/omasync",
    ".config/systemd/user/omasync.*",
    ".config/systemd/user/timers.target.wants/omasync.timer",
    ".config/hypr/input-local.lua",
)


EXCLUDE_HEADER = (
    "# Machine-local Git excludes for this repository (never committed).\n"
    "# Preview untracked paths matched here with: "
    "git ls-files --others --exclude-from=.git/info/exclude\n"
)
MANAGED_IGNORE_HEADERS = {"# Global", "# Unanchored", "# Home", "# Dotfiles", "# Anchored"}
ZERO_OID = "0" * 40
EMPTY_BLOB = "e69de29bb2d1d6434b8b29ae775ad8c2e48c5391"
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
DIFF_FLAGS = (
    "--no-ext-diff",
    "--no-textconv",
    "--ignore-submodules=none",
    "--src-prefix=a/",
    "--dst-prefix=b/",
)
OWNER_ONLY_NOTE = (
    "Git does not preserve file permissions (files written by Omasync default to 0600); "
    "verify these owner-only files contain no secrets before sharing: "
)


class CommitIntegrityError(ValueError):
    """Raised when a local Git hook altered the committed tree or parent history."""

    def __init__(self, oid, message):
        super().__init__(message)
        self.oid = oid


def compute_review_token(snapshot):
    canonical = json.dumps(snapshot, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("ascii")).hexdigest()


def zlist(s):
    return [p for p in s.split("\0") if p]


def path_sort_key(path):
    is_dir = path.endswith("/")
    parts = path.rstrip("/").split("/")
    if is_dir:
        return tuple((0, p.casefold(), p) for p in parts)
    return tuple((0, p.casefold(), p) for p in parts[:-1]) + ((1, parts[-1].casefold(), parts[-1]),)


def _unescape_ignore(segment):
    return re.sub(r"\\(.)", r"\1", segment)


def _is_glob(segment):
    return any(c in segment for c in "*?[")


def _glob_prefix(segment):
    match = re.search(r"[*?\[]", segment)
    return segment[: match.start()] if match else segment


def _unanchored_sort_key(line):
    neg = line.startswith("!")
    raw = line[1:] if neg else line
    is_dir = raw.endswith("/")
    name = _unescape_ignore(raw.rstrip("/"))
    prefix = _glob_prefix(name)
    is_glob = _is_glob(name)
    return (
        0 if is_dir else 1,
        prefix.casefold(),
        0 if (is_glob and not neg) else 1,
        name.casefold(),
        name,
        1 if neg else 0,
    )


def _anchored_sort_key(line):
    neg = line.startswith("!")
    raw = line[1:] if neg else line
    body = raw[1:]
    neg_rank = 1 if neg else 0
    if body.endswith("/"):
        parts = [_unescape_ignore(p) for p in body[:-1].split("/") if p]
        return tuple((0, p.casefold(), p) for p in parts) + ((-2, neg_rank, ""),)
    if body.endswith("/*"):
        parts = [_unescape_ignore(p) for p in body[:-2].split("/") if p]
        return tuple((0, p.casefold(), p) for p in parts) + ((-1, neg_rank, ""),)
    parts = [_unescape_ignore(p) for p in body.split("/") if p]
    key = []
    for p in parts[:-1]:
        if p == "**":
            key.append((-1, 1, "**"))
        else:
            key.append((0, p.casefold(), p))
    leaf = parts[-1]
    prefix = _glob_prefix(leaf)
    is_glob = _is_glob(leaf)
    key.append(
        (1, prefix.casefold(), 0 if (is_glob and not neg) else 1, leaf.casefold(), leaf, neg_rank)
    )
    return tuple(key)


def has_custom_ignore_comments(text):
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("#") and stripped not in MANAGED_IGNORE_HEADERS:
            return True
    return False


def format_gitignore(text):
    """Sort .gitignore into # Global, # Home, and # Dotfiles tree-ordered sections."""
    unanchored = []
    home_rules = []
    dot_rules = []
    seen = set()
    for raw in text.splitlines():
        line = raw.rstrip("\r\n")
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or line in seen:
            continue
        seen.add(line)
        body = line.removeprefix("!")
        if not body.startswith("/"):
            unanchored.append(line)
        elif body.startswith("/."):
            dot_rules.append(line)
        else:
            home_rules.append(line)
    unanchored.sort(key=_unanchored_sort_key)
    home_rules.sort(key=_anchored_sort_key)
    dot_rules.sort(key=_anchored_sort_key)
    sections = []
    if unanchored:
        sections.append("# Global\n" + "\n".join(unanchored))
    if home_rules:
        sections.append("# Home\n" + "\n".join(home_rules))
    if dot_rules:
        sections.append("# Dotfiles\n" + "\n".join(dot_rules))
    return ("\n\n".join(sections) + "\n") if sections else ""


def clean_exclude_text(old):
    lines = old.splitlines()
    if any("# For a project mostly in C" in line for line in lines):
        body = [line for line in lines if line.strip() and not line.lstrip().startswith("#")]
        return EXCLUDE_HEADER + ("\n".join(body) + "\n" if body else "")
    return old


def subject(paths):
    if all(p.startswith(".config/hypr/") for p in paths):
        return "Update Hyprland configuration"
    if len(paths) == 1:
        return "Update " + paths[0][:100]
    return f"Update {len(paths)} configuration files"


# Surrogates stand for bytes that are not valid UTF-8, which the panel and JSON cannot represent.
UNSUPPORTED_NAME = re.compile("[\x00-\x1f\ud800-\udfff\ufffd]")


def relative(path, *, literal=False):
    if literal:
        raw = str(path)
        require(raw and not raw.startswith("/"), f"Invalid home path: {path}")
        p = Path(raw)
        require(p.parts and ".." not in p.parts and ".git" not in p.parts, f"Invalid home path: {path}")
        s = p.as_posix()
        require(s == raw, f"Invalid home path: {path}")
    else:
        p = Path(path).expanduser()
        if p.is_absolute():
            p = p.relative_to(HOME)
        require(p.parts and ".." not in p.parts and ".git" not in p.parts, f"Invalid home path: {path}")
        s = str(p)
    require(not UNSUPPORTED_NAME.search(s), "Unsupported file name")
    require((HOME / p).parent.resolve() == (HOME / p).parent, f"Symlinked parent: {s}")
    return s


def check_ignorable(folder, names):
    """Ignoring a folder writes a rule for each tracked file, so every name must fit on one line."""
    require(
        not any(map(UNSUPPORTED_NAME.search, names)),
        f"{folder} holds a tracked file with an unsupported name. Rename it before ignoring the folder.",
    )


def sensitive(s, extra_internal=()):
    prefixes = (*PRIVATE, *extra_internal)
    return any(s == p or s.startswith(p + "/") for p in prefixes) or bool(
        re.search(
            r"(^|/)(\.env($|\.)|id_(rsa|ed25519)|.*\.(pem|p12|key)$|.*credentials.*|.*secrets?.*)",
            s,
            # Names may contain newlines, so match across them and at each line.
            re.IGNORECASE | re.DOTALL | re.MULTILINE,
        )
    )


def check_file(s, allow_private=False, extra_internal=(), *, literal=False):
    s = relative(s, literal=literal)
    meta_prefixes = (".dotfiles", *extra_internal)
    require(
        not any(s == p or s.startswith(p + "/") for p in meta_prefixes),
        "Git metadata is protected.",
    )
    require(allow_private or not sensitive(s, extra_internal), f"Protected path: {s}")
    return s


def owner_only_regular(path):
    """Return True if HOME/path is a regular non-symlink file with no group/other permissions."""
    try:
        st = (HOME / path).lstat()
    except OSError:
        return False
    return stat.S_ISREG(st.st_mode) and (st.st_mode & 0o077) == 0


def owner_only_warning(paths, *, limit=6):
    flagged = [clean(p) for p in paths if owner_only_regular(p)]
    if not flagged:
        return None
    if limit is None:
        return OWNER_ONLY_NOTE.rstrip() + "\n  " + "\n  ".join(flagged)
    shown = ", ".join(flagged[:limit])
    if len(flagged) > limit:
        shown += f" (+{len(flagged) - limit} more)"
    return OWNER_ONLY_NOTE + shown


def _entry_digest(status, mode, oid):
    if status == "D" or not oid or oid == ZERO_OID:
        return "deleted"
    return f"{mode}:{oid}"


def _parse_diff_raw_z(raw):
    """Parse `git diff --raw --full-index --no-abbrev --no-renames -z` output."""
    parts = raw.split("\0")
    entries = []
    i = 0
    while i < len(parts):
        header = parts[i]
        i += 1
        if not header or not header.startswith(":"):
            continue
        if i >= len(parts):
            break
        path = parts[i]
        i += 1
        fields = header[1:].split()
        if len(fields) < 5:
            continue
        old_mode, new_mode, old_oid, new_oid, status = fields[:5]
        entries.append(
            {
                "old_mode": old_mode,
                "new_mode": new_mode,
                "old_oid": old_oid,
                "new_oid": new_oid,
                "status": status,
                "path": path,
            }
        )
    return entries


def _git_c_quote(s):
    escapes = {
        "\\": "\\\\",
        '"': '\\"',
        "\a": "\\a",
        "\b": "\\b",
        "\f": "\\f",
        "\n": "\\n",
        "\r": "\\r",
        "\t": "\\t",
        "\v": "\\v",
    }
    out = []
    for ch in s:
        if ch in escapes:
            out.append(escapes[ch])
        elif ord(ch) < 0x20 or ord(ch) == 0x7F:
            out.append(f"\\{ord(ch):03o}")
        else:
            out.append(ch)
    return "".join(out)


def _parse_rename_origins_z(raw):
    """Parse `git diff -M -C --raw --no-abbrev -z` and return {dest_path: (src_path, old_oid)} for R/C."""
    parts = raw.split("\0")
    origins = {}
    i = 0
    while i < len(parts):
        header = parts[i]
        i += 1
        if not header or not header.startswith(":"):
            continue
        fields = header[1:].split()
        if len(fields) < 5:
            continue
        old_oid = fields[2]
        status = fields[4]
        if status[:1] in ("R", "C"):
            if i + 1 >= len(parts):
                break
            src_path = parts[i]
            dst_path = parts[i + 1]
            i += 2
            if dst_path and src_path:
                origins[dst_path] = (src_path, old_oid)
        else:
            if i >= len(parts):
                break
            i += 1
    return origins


def _worktree_signature(rel_path):
    """Snapshot HOME/rel_path safely via trusted-root descriptor traversal."""
    parts = Path(rel_path).parts
    try:
        dir_fd = open_dir_chain(HOME, parts[:-1], create=False, path_label=str(HOME / rel_path))
    except FileNotFoundError:
        return {"exists": False}
    try:
        leaf = parts[-1]
        try:
            st = os.lstat(leaf, dir_fd=dir_fd)
        except FileNotFoundError:
            return {"exists": False}
        if stat.S_ISLNK(st.st_mode):
            return {"exists": True, "type": "symlink", "target": os.readlink(leaf, dir_fd=dir_fd)}
        if stat.S_ISDIR(st.st_mode):
            return {"exists": True, "type": "dir", "mode": oct(stat.S_IMODE(st.st_mode))}
        if stat.S_ISREG(st.st_mode):
            sig = {
                "exists": True,
                "type": "file",
                "mode": oct(stat.S_IMODE(st.st_mode)),
                "size": st.st_size,
                "mtime_ns": st.st_mtime_ns,
            }
            if st.st_size <= secret_scan.MAX_OBJECT_BYTES:
                data = read_bytes_under(
                    HOME, HOME / rel_path, max_bytes=secret_scan.MAX_OBJECT_BYTES, default=b""
                )
                sig["sha256"] = hashlib.sha256(data).hexdigest()
            return sig
        return {"exists": True, "type": "other", "mode": oct(st.st_mode)}
    finally:
        os.close(dir_fd)


class Repo:
    def __init__(self, path=None):
        self.path = Path(path or local().get("repository", {}).get("path", "~/.dotfiles")).expanduser()
        require(self.path.is_absolute() and self.path != HOME, "Set an absolute bare repo path.")
        self._preview_store = None

    def repo_rel_paths(self):
        rel = set()
        for git_dir in (self.path, self.path.resolve()):
            if git_dir.is_relative_to(HOME):
                rel.add(git_dir.relative_to(HOME).as_posix())
        return tuple(sorted(rel))

    def is_repo_metadata(self, path):
        prefixes = (".dotfiles", *self.repo_rel_paths())
        return any(path == p or path.startswith(p + "/") for p in prefixes)

    def is_sensitive(self, path):
        return sensitive(path, self.repo_rel_paths())

    def check_file(self, path, allow_private=False, *, literal=False):
        return check_file(
            path, allow_private=allow_private, extra_internal=self.repo_rel_paths(), literal=literal
        )

    def _git_cmd(self, args, *, no_hooks=True, no_replace=False):
        cmd = ["git"]
        if no_replace:
            cmd.append("--no-replace-objects")
        cmd.extend(
            [
                "--no-pager",
                "--git-dir=" + str(self.path),
                "--work-tree=" + str(HOME),
                "-c",
                "color.ui=false",
            ]
        )
        if no_hooks:
            cmd.extend(["-c", "core.hooksPath=/dev/null"])
        cmd.extend(map(str, args))
        return cmd

    def _git_env(self, *, literal=True, index=None, no_replace=False, cmd0=""):
        extra = {
            "GIT_OPTIONAL_LOCKS": "0",
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_LITERAL_PATHSPECS": "0" if cmd0 == "check-ignore" or not literal else "1",
            "GIT_SSH_COMMAND": "ssh -o BatchMode=yes -o ConnectTimeout=8",
        }
        if index is not None:
            extra["GIT_INDEX_FILE"] = str(index)
        if self._preview_store is not None:
            extra["GIT_OBJECT_DIRECTORY"] = self._preview_store
        if no_replace:
            extra["GIT_NO_REPLACE_OBJECTS"] = "1"
        if (HOME / ".bitwarden-ssh-agent.sock").is_socket() and not os.getenv("SSH_AUTH_SOCK"):
            extra["SSH_AUTH_SOCK"] = str(HOME / ".bitwarden-ssh-agent.sock")
        return scrubbed_git_env(extra)

    def git(self, *args, literal=True, index=None, no_hooks=True, no_replace=False, **kw):
        cmd = self._git_cmd(args, no_hooks=no_hooks, no_replace=no_replace)
        cmd0 = str(args[0]) if args else ""
        env = self._git_env(literal=literal, index=index, no_replace=no_replace, cmd0=cmd0)
        return run(*cmd, env=env, replace_env=True, **kw)

    def git_names(self, *args, **kw):
        """Run Git and keep file names exact: undecodable bytes survive a round trip back to Git."""
        return os.fsdecode(self.git(*args, raw=True, **kw))

    def git_bytes(self, *args, literal=True, index=None, no_hooks=True, no_replace=True, **kw):
        cmd = self._git_cmd(args, no_hooks=no_hooks, no_replace=no_replace)
        cmd0 = str(args[0]) if args else ""
        env = self._git_env(literal=literal, index=index, no_replace=no_replace, cmd0=cmd0)
        return run(*cmd, env=env, replace_env=True, raw=True, **kw)

    @contextmanager
    def _preview_objects(self):
        """Keep the Git objects a preview creates or downloads in a temporary store, then drop them."""
        with tempfile.TemporaryDirectory(dir=self.path) as store:
            info = Path(store) / "info"
            info.mkdir()
            # Existing objects stay readable through the alternate.
            objects = _git_c_quote(str((self.path / "objects").resolve()))
            (info / "alternates").write_bytes(os.fsencode(f'"{objects}"\n'))
            self._preview_store = store
            try:
                yield
            finally:
                self._preview_store = None

    def read_blobs(
        self,
        oids,
        *,
        max_object=secret_scan.MAX_OBJECT_BYTES,
        max_total=secret_scan.MAX_TOTAL_BYTES,
        timeout=30,
    ):
        """Check headers with cat-file --batch-check, then read bounded eligible blobs with a wall deadline."""
        unique = list(dict.fromkeys(oids))
        if not unique:
            return {
                "blobs": {},
                "oversized": [],
                "missing": [],
                "non_blob": [],
                "aggregate_exceeded": False,
            }

        # Step 1: bounded metadata check (fixed-size lines, zero object payloads buffered).
        meta_input = ("".join(oid + "\n" for oid in unique)).encode("ascii")
        meta_raw = self.git_bytes(
            "cat-file",
            "--batch-check=%(objectname) %(objecttype) %(objectsize)",
            no_replace=True,
            data=meta_input,
            max_stdout=max(65_536, len(unique) * 128),
            max_stderr=65_536,
            timeout=timeout,
        )
        meta_lines = meta_raw.decode("ascii", errors="strict").splitlines()
        require(len(meta_lines) == len(unique), "Unexpected Git object metadata count.")

        oversized = []
        missing = []
        non_blob = []
        eligible = []
        for req_oid, line in zip(unique, meta_lines):
            parts = line.split()
            if len(parts) == 2 and parts[1] == "missing":
                missing.append(req_oid)
                continue
            require(len(parts) == 3, "Invalid Git object metadata header.")
            obj_oid, obj_type, size_str = parts
            if obj_type != "blob":
                non_blob.append(req_oid)
                continue
            size = int(size_str)
            if size > max_object:
                oversized.append(req_oid)
                continue
            eligible.append((size, req_oid, obj_oid))

        # Step 2: read smallest eligible blobs first up to max_total so large binary blobs
        # never suppress credential scanning of smaller text config files.
        eligible.sort(key=lambda item: item[0])
        to_read = []
        total_bytes = 0
        aggregate_exceeded = False
        for size, req_oid, obj_oid in eligible:
            if total_bytes + size > max_total:
                aggregate_exceeded = True
                continue
            total_bytes += size
            to_read.append((req_oid, obj_oid, size))

        blobs = {}
        if to_read:
            batch_input = ("".join(req_oid + "\n" for req_oid, _, _ in to_read)).encode("ascii")
            max_out = total_bytes + len(to_read) * 128 + 4096
            raw_stream = self.git_bytes(
                "cat-file",
                "--batch",
                no_replace=True,
                data=batch_input,
                max_stdout=max_out,
                max_stderr=65_536,
                timeout=timeout,
            )
            pos = 0
            stream_len = len(raw_stream)
            for req_oid, expected_oid, expected_size in to_read:
                nl = raw_stream.find(b"\n", pos)
                require(nl != -1, "Truncated Git object header.")
                header = raw_stream[pos:nl].decode("ascii", errors="strict").split()
                pos = nl + 1
                require(len(header) == 3 and header[1] == "blob", "Unexpected Git object header.")
                obj_oid, _, size_str = header
                size = int(size_str)
                require(
                    obj_oid == expected_oid and size == expected_size,
                    "Git object metadata changed during scan.",
                )
                end = pos + size
                require(end < stream_len and raw_stream[end : end + 1] == b"\n", "Truncated Git object.")
                payload = raw_stream[pos:end]
                pos = end + 1
                blobs[req_oid] = payload
                blobs[obj_oid] = payload

        return {
            "blobs": blobs,
            "oversized": oversized,
            "missing": missing,
            "non_blob": non_blob,
            "aggregate_exceeded": aggregate_exceeded,
        }

    def exists(self):
        return (self.path / "HEAD").is_file()

    def prepare(self):
        require(self.exists(), "Run omasync setup first.")
        self.git("config", "--local", "status.showUntrackedFiles", "no")
        exclude = self.path / "info/exclude"
        old = read(exclude)
        cleaned = clean_exclude_text(old)
        existing = set(cleaned.splitlines())
        extra = ["/" + s for s in EXCLUDES if "/" + s not in existing]
        updated = cleaned
        if extra:
            updated = (
                (updated.rstrip() + "\n" if updated.strip() else EXCLUDE_HEADER)
                + "\n".join(extra)
                + "\n"
            )
        if updated != old:
            atomic(exclude, updated, root=self.path)

    def _internal_paths(self):
        internal = {".git", ".dotfiles", STATE.relative_to(HOME).as_posix()}
        internal.update(self.repo_rel_paths())
        return internal

    def _scan_paths(self, folder=None):
        if folder:
            root = relative(folder)
            require(not self.is_sensitive(root), "Choose a configuration folder")
            roots = [root]
        else:
            roots = [entry.name for entry in HOME.iterdir() if entry.name.startswith(".")]
        if not roots:
            return []
        paths = [":(literal)" + root for root in roots]
        paths.extend(":(exclude,literal)" + path for path in sorted(self._internal_paths()))
        return paths

    def _annotate_ignore_rules(self, rows):
        if not rows:
            return
        targets = []
        target_to_row = {}
        for row in rows:
            if row.get("folder") and row.get("partial"):
                continue
            key = row["name"].rstrip("/") if row.get("folder") else row["name"]
            targets.append(key)
            target_to_row[key] = row
        if not targets:
            return
        data = os.fsencode("".join(t + "\0" for t in targets))
        rules = iter(
            zlist(self.git_names("check-ignore", "-v", "-z", "--stdin", data=data, check=False))
        )
        for source, num, pattern, path in zip(rules, rules, rules, rules):
            if path in target_to_row:
                target_to_row[path]["rule"] = f"{source}:{num}  {pattern}"
        missing_dirs = [
            row for row in rows if row.get("folder") and not row.get("partial") and "rule" not in row
        ]
        if missing_dirs:
            probes = {row["name"] + "__omasync_probe__": row for row in missing_dirs}
            data = os.fsencode("".join(p + "\0" for p in probes))
            rules = iter(
                zlist(self.git_names("check-ignore", "-v", "-z", "--stdin", data=data, check=False))
            )
            for source, num, pattern, path in zip(rules, rules, rules, rules):
                if path in probes:
                    probes[path]["rule"] = f"{source}:{num}  {pattern}"

    def _dir_rule(self, folder):
        probes = [folder, folder + "/__omasync_probe__"]
        data = os.fsencode("".join(p + "\0" for p in probes))
        rules = iter(
            zlist(self.git_names("check-ignore", "-v", "-z", "--stdin", data=data, check=False))
        )
        found = {}
        for source, num, pattern, path in zip(rules, rules, rules, rules):
            found[path] = f"{source}:{num}  {pattern}"
        return found.get(folder) or found.get(folder + "/__omasync_probe__", "")

    def _status_ignored_and_untracked(self, paths):
        raw = iter(
            zlist(
                self.git_names(
                    "status",
                    "--porcelain=v1",
                    "-z",
                    "-uall",
                    "--ignored=matching",
                    "--",
                    *paths,
                    literal=False,
                    no_replace=True,
                )
            )
        )
        ignored, untracked = [], []
        for line in raw:
            code, path = line[:2], line[3:]
            if "R" in code or "C" in code:
                next(raw, None)
            if code == "!!":
                ignored.append(path)
            elif code == "??":
                untracked.append(path)
        return ignored, untracked

    def _annotate_owner_only(self, rows, folder_meta):
        flagged = []
        for row in rows:
            if row.get("folder"):
                continue
            if owner_only_regular(row["name"]):
                row["owner_only"] = True
                flagged.append(row["name"])
        if flagged:
            notice = owner_only_warning(flagged)
            if notice:
                folder_meta["owner_only_count"] = len(flagged)
                folder_meta["owner_only_notice"] = notice

    def files(self, view="changed", folder=None, *, query="", offset=0, limit=None, index=None):
        if view == "changed":
            items = iter(
                zlist(
                    self.git_names(
                        "status",
                        "--porcelain=v1",
                        "--ignore-submodules=none",
                        "-uno",
                        "-z",
                        index=index,
                        no_replace=True,
                    )
                )
            )
            rows = []
            for line in items:
                row = {"name": line[3:], "code": line[:2]}
                if "R" in line[:2] or "C" in line[:2]:
                    row["original"] = next(items)
                rows.append(row)
            rows.sort(key=lambda r: path_sort_key(r["name"]))
            return rows
        if view == "tracked":
            rows = [{"name": p, "code": "tracked"} for p in zlist(self.git_names("ls-files", "-z"))]
            rows.sort(key=lambda r: path_sort_key(r["name"]))
            return rows
        require(view in ("ignored", "untracked"), "Unknown file view")
        paths = self._scan_paths(folder)
        if not paths:
            return []
        flags = ["--ignored"] if view == "ignored" else []
        names = zlist(
            self.git_names(
                "ls-files", "--others", "--exclude-standard", "-z", *flags, "--", *paths, literal=False
            )
        )
        query = query.casefold()
        names = [p for p in names if not p.endswith("/") and ".git/" not in p and query in p.casefold()]
        names.sort(key=path_sort_key)
        if limit is not None:
            names = names[offset : offset + limit]
        rows = [{"name": p, "code": view} for p in names]
        if view == "ignored" and rows:
            self._annotate_ignore_rules(rows)
        return rows

    def browse_page(self, view, folder="", *, query="", offset=0, limit=251):
        require(view in ("tracked", "untracked", "ignored"), "Unknown file view")
        if view == "ignored":
            return self.ignored_page(folder, query=query, offset=offset, limit=limit)
        root = relative(folder) if folder else ""
        if root:
            require(not self.is_sensitive(root), "Choose a configuration folder")
            target_dir = HOME / root
            require(target_dir.is_dir() and not target_dir.is_symlink(), f"Not a folder: {root}")
        q = query.casefold()
        if view == "tracked":
            names = (
                zlist(self.git_names("ls-files", "-z", "--", root))
                if root
                else zlist(self.git_names("ls-files", "-z"))
            )
            if q:
                matches = [p for p in names if q in p.casefold()]
                matches.sort(key=path_sort_key)
                page = matches[offset : offset + limit]
                rows = [{"name": p, "code": "tracked", "folder": False} for p in page[: limit - 1]]
                folder_meta = {"path": root, "view": "tracked"}
                self._annotate_owner_only(rows, folder_meta)
                return {
                    "rows": rows,
                    "more": len(page) > limit - 1,
                    "total": len(matches),
                    "folder": folder_meta,
                }
            prefix = root + "/" if root else ""
            groups = {}
            file_rows = []
            for p in names:
                if prefix and not p.startswith(prefix):
                    continue
                rest = p[len(prefix) :]
                if "/" in rest:
                    child = rest.split("/", 1)[0]
                    full = prefix + child
                    groups[full] = groups.get(full, 0) + 1
                else:
                    file_rows.append({"name": prefix + rest, "code": "tracked", "folder": False})
            folder_rows = [
                {"name": full + "/", "code": "tracked", "folder": True, "count": cnt}
                for full, cnt in groups.items()
            ]
            rows = folder_rows + file_rows
            rows.sort(key=lambda r: path_sort_key(r["name"]))
            page = rows[offset : offset + limit]
            out_rows = page[: limit - 1]
            folder_meta = {"path": root, "view": "tracked"}
            self._annotate_owner_only(out_rows, folder_meta)
            return {
                "rows": out_rows,
                "more": len(page) > limit - 1,
                "total": len(rows),
                "folder": folder_meta,
            }

        # view == "untracked"
        paths = self._scan_paths(root or None)
        if not paths:
            return {
                "rows": [],
                "more": False,
                "total": 0,
                "folder": {"path": root, "view": "untracked"},
            }
        names = zlist(
            self.git_names(
                "ls-files", "--others", "--exclude-standard", "-z", "--", *paths, literal=False
            )
        )
        names = [p for p in names if not p.endswith("/") and ".git/" not in p]
        if q:
            matches = [p for p in names if q in p.casefold()]
            matches.sort(key=path_sort_key)
            page = matches[offset : offset + limit]
            rows = [
                {"name": p, "code": "untracked", "folder": False, "protected": self.is_sensitive(p)}
                for p in page[: limit - 1]
            ]
            folder_meta = {"path": root, "view": "untracked"}
            self._annotate_owner_only(rows, folder_meta)
            return {
                "rows": rows,
                "more": len(page) > limit - 1,
                "total": len(matches),
                "folder": folder_meta,
            }

        tracked = (
            zlist(self.git_names("ls-files", "-z", "--", root))
            if root
            else zlist(self.git_names("ls-files", "-z"))
        )
        tracked_parents = set()
        for p in tracked:
            parts = p.split("/")
            for i in range(1, len(parts)):
                tracked_parents.add("/".join(parts[:i]))

        prefix = root + "/" if root else ""
        groups = {}
        file_rows = []
        for p in names:
            if prefix and not p.startswith(prefix):
                continue
            rest = p[len(prefix) :]
            if "/" in rest:
                child = rest.split("/", 1)[0]
                full = prefix + child
                groups[full] = groups.get(full, 0) + 1
            else:
                full = prefix + rest
                file_rows.append(
                    {
                        "name": full,
                        "code": "untracked",
                        "folder": False,
                        "protected": self.is_sensitive(full),
                    }
                )
        folder_rows = []
        for full, cnt in groups.items():
            is_partial = full in tracked_parents
            folder_rows.append(
                {
                    "name": full + "/",
                    "code": "untracked",
                    "folder": True,
                    "partial": is_partial,
                    "count": cnt,
                    "protected": self.is_sensitive(full),
                    "can_ignore": not self.is_sensitive(full) and full != ".config",
                }
            )
        rows = folder_rows + file_rows
        rows.sort(key=lambda r: path_sort_key(r["name"]))
        page = rows[offset : offset + limit]
        out_rows = page[: limit - 1]
        folder_meta = {
            "path": root,
            "view": "untracked",
            "partial": bool(root) and root in tracked_parents,
            "protected": bool(root and self.is_sensitive(root)),
            "can_ignore": bool(root) and not self.is_sensitive(root) and root != ".config",
        }
        self._annotate_owner_only(out_rows, folder_meta)
        return {
            "rows": out_rows,
            "more": len(page) > limit - 1,
            "total": len(rows),
            "folder": folder_meta,
        }

    def _stream_ignored_matches(
        self,
        paths,
        query_folded,
        *,
        seen=frozenset(),
        max_matches=5000,
        timeout=25,
        max_entry_bytes=65536,
        max_stderr=65536,
    ):
        """Stream `git ls-files --ignored -z` and filter in-flight without buffering all output."""
        cmd = self._git_cmd(
            ("ls-files", "--others", "--exclude-standard", "--ignored", "-z", "--", *paths),
            no_hooks=True,
            no_replace=True,
        )
        env = self._git_env(literal=False, index=None, no_replace=True, cmd0="ls-files")
        proc = subprocess.Popen(
            cmd,
            cwd=HOME,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
        sel = selectors.DefaultSelector()
        stderr_chunks = []
        stderr_size = 0
        buf = b""
        regular = []
        cache = []
        truncated = False
        deadline = time.monotonic() + timeout
        try:
            for pipe in (proc.stdout, proc.stderr):
                os.set_blocking(pipe.fileno(), False)
                sel.register(pipe, selectors.EVENT_READ)

            def consume_entry(raw):
                nonlocal truncated
                if not raw:
                    return
                p = os.fsdecode(raw)
                if p.endswith("/") or ".git/" in p or p in seen or query_folded not in p.casefold():
                    return
                if p.startswith(".cache/"):
                    if len(cache) < max_matches:
                        cache.append(p)
                    else:
                        truncated = True
                elif len(regular) < max_matches:
                    regular.append(p)
                else:
                    truncated = True

            while sel.get_map():
                if cancel_requested():
                    _kill_process_group(proc)
                    raise OperationCanceled("Cancelled.")
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    _kill_process_group(proc)
                    raise subprocess.TimeoutExpired(cmd, timeout)
                events = sel.select(timeout=min(0.25, remaining))
                for key, _ in events:
                    pipe = key.fileobj
                    try:
                        chunk = os.read(pipe.fileno(), 65536)
                    except BlockingIOError:
                        continue
                    if not chunk:
                        sel.unregister(pipe)
                        pipe.close()
                        continue
                    if pipe is proc.stdout:
                        parts = (buf + chunk).split(b"\0")
                        buf = parts.pop()
                        if len(buf) > max_entry_bytes:
                            _kill_process_group(proc)
                            raise ValueError("git output exceeded limit.")
                        for raw in parts:
                            consume_entry(raw)
                    elif stderr_size < max_stderr:
                        room = max_stderr - stderr_size
                        stderr_chunks.append(chunk[:room])
                        stderr_size += min(len(chunk), room)
            if buf:
                consume_entry(buf)
            remaining = max(0.05, deadline - time.monotonic())
            try:
                returncode = proc.wait(timeout=remaining)
            except subprocess.TimeoutExpired:
                _kill_process_group(proc)
                proc.wait()
                raise subprocess.TimeoutExpired(cmd, timeout) from None
            if returncode:
                error = b"".join(stderr_chunks).decode(errors="replace").strip()
                error = re.sub(r"(https?://)[^/\s]+@", r"\1***@", error)
                raise ValueError(error[:1500] or f"git exited with {returncode}")
            return regular, cache, truncated
        except BaseException:
            if proc.poll() is None:
                _kill_process_group(proc)
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    pass
            raise
        finally:
            sel.close()
            for pipe in (proc.stdout, proc.stderr):
                if pipe and not pipe.closed:
                    pipe.close()

    def ignored_page(self, folder="", *, query="", offset=0, limit=251):
        root = relative(folder) if folder else ""
        if root:
            require(not self.is_sensitive(root), "Choose a configuration folder")
            target_dir = HOME / root
            require(target_dir.is_dir() and not target_dir.is_symlink(), f"Not a folder: {root}")
        paths = self._scan_paths(root or None)
        if not paths:
            return {
                "rows": [],
                "more": False,
                "total": 0,
                "folder": {"path": root, "view": "ignored"},
            }
        internal = self._internal_paths()
        q = query.casefold()
        if q:
            collapsed, _ = self._status_ignored_and_untracked(paths)
            folder_matches = []
            seen = set()
            for p in collapsed:
                if ".git/" in p or p.rstrip("/") in internal:
                    continue
                if q in p.casefold() and p.endswith("/"):
                    clean_p = p.rstrip("/")
                    seen.add(p)
                    folder_matches.append(
                        {
                            "name": p,
                            "code": "ignored",
                            "folder": True,
                            "partial": False,
                            "protected": self.is_sensitive(clean_p),
                        }
                    )
            folder_matches.sort(
                key=lambda r: (1 if r["name"].startswith(".cache/") else 0, path_sort_key(r["name"]))
            )
            regular_paths, cache_paths, matches_truncated = self._stream_ignored_matches(
                paths,
                q,
                seen=seen,
                max_matches=max(5000, offset + limit + 500),
            )
            regular_paths.sort(key=path_sort_key)
            cache_paths.sort(key=path_sort_key)
            file_matches = [
                {"name": p, "code": "ignored", "folder": False, "protected": self.is_sensitive(p)}
                for p in (*regular_paths, *cache_paths)
            ]
            combined = folder_matches + file_matches
            page = combined[offset : offset + limit]
            rows = page[: limit - 1]
            self._annotate_ignore_rules(rows)
            folder_meta = {"path": root, "view": "ignored"}
            return {
                "rows": rows,
                "more": len(page) > limit - 1 or matches_truncated,
                "total": len(combined),
                "truncated": bool(matches_truncated),
                "folder": folder_meta,
            }

        raw, untracked = self._status_ignored_and_untracked(paths)
        raw = [p for p in raw if ".git/" not in p and p.rstrip("/") not in internal]
        tracked = (
            zlist(self.git_names("ls-files", "-z", "--", root))
            if root
            else zlist(self.git_names("ls-files", "-z"))
        )
        dir_rule = self._dir_rule(root) if root else ""

        if root and dir_rule and not tracked and not untracked:
            rows = []
            for entry in os.scandir(HOME / root):
                if entry.name == ".git":
                    continue
                rel = f"{root}/{entry.name}"
                if rel in internal:
                    continue
                if entry.is_dir(follow_symlinks=False):
                    rows.append(
                        {
                            "name": rel + "/",
                            "code": "ignored",
                            "folder": True,
                            "partial": False,
                            "protected": self.is_sensitive(rel),
                        }
                    )
                else:
                    rows.append(
                        {
                            "name": rel,
                            "code": "ignored",
                            "folder": False,
                            "protected": self.is_sensitive(rel),
                        }
                    )
            rows.sort(key=lambda r: path_sort_key(r["name"]))
            page = rows[offset : offset + limit]
            out = page[: limit - 1]
            self._annotate_ignore_rules(out)
            folder_meta = {
                "path": root,
                "view": "ignored",
                "partial": False,
                "protected": self.is_sensitive(root),
                "rule": dir_rule,
                "can_unignore": not self.is_sensitive(root),
            }
            return {
                "rows": out,
                "more": len(page) > limit - 1,
                "total": len(rows),
                "folder": folder_meta,
            }

        non_ignored_parents = set()
        for p in (*tracked, *untracked):
            parts = p.split("/")
            for i in range(1, len(parts)):
                non_ignored_parents.add("/".join(parts[:i]))

        prefix = root + "/" if root else ""
        groups = {}
        file_rows = []
        for p in raw:
            if prefix and not p.startswith(prefix):
                continue
            rest = p[len(prefix) :]
            if "/" in rest:
                child = rest.split("/", 1)[0]
                full = prefix + child
                is_exact_dir = rest == child + "/"
                info = groups.setdefault(full, {"exact": True, "count": 0})
                if not is_exact_dir:
                    info["exact"] = False
                info["count"] += 1
            else:
                full = prefix + rest
                file_rows.append(
                    {
                        "name": full,
                        "code": "ignored",
                        "folder": False,
                        "protected": self.is_sensitive(full),
                    }
                )
        folder_rows = []
        for full, info in groups.items():
            has_other = full in non_ignored_parents
            folder_rows.append(
                {
                    "name": full + "/",
                    "code": "ignored",
                    "folder": True,
                    "partial": has_other,
                    "protected": self.is_sensitive(full),
                    "count": info["count"],
                }
            )
        rows = folder_rows + file_rows
        rows.sort(key=lambda r: path_sort_key(r["name"]))
        page = rows[offset : offset + limit]
        out = page[: limit - 1]
        self._annotate_ignore_rules(out)
        for row in out:
            if row.get("folder"):
                if not row.get("partial") and not row.get("rule"):
                    row["partial"] = True
                if not row.get("partial"):
                    row.pop("count", None)
        is_partial = bool(root) and (root in non_ignored_parents or not dir_rule)
        folder_meta = {
            "path": root,
            "view": "ignored",
            "partial": is_partial,
            "protected": bool(root and self.is_sensitive(root)),
            "rule": dir_rule,
            "can_unignore": bool(root and dir_rule and not self.is_sensitive(root)),
        }
        return {
            "rows": out,
            "more": len(page) > limit - 1,
            "total": len(rows),
            "folder": folder_meta,
        }

    def status(self):
        result = {
            "profile": profile(),
            "model": local().get("checkpoints", {}).get("model", ""),
            "ready": self.exists(),
            "branch": "",
            "ahead": 0,
            "behind": 0,
            "files": [],
            "upstream": "",
            "checked": 0,
            "error": "",
            "configured": LOCAL.exists(),
        }
        if not result["ready"]:
            return result
        raw = self.git(
            "status",
            "--porcelain=v2",
            "--branch",
            "--ignore-submodules=none",
            "-uno",
            "-z",
            no_replace=True,
        )
        for line in zlist(raw):
            if line.startswith("# branch.head "):
                result["branch"] = line[14:]
            if line.startswith("# branch.upstream "):
                result["upstream"] = line[18:]
            if line.startswith("# branch.ab "):
                _, _, a, b = line.split()
                result.update(ahead=int(a), behind=-int(b))
        result["files"] = self.files()
        self._annotate_owner_only(result["files"], result)
        result["conflict"] = any("U" in r["code"] or r["code"] in ("AA", "DD") for r in result["files"])
        memo = read_json_under(HOME, STATE / "network.json", default={})
        result.update(checked=memo.get("checked", 0), error=memo.get("error", ""))
        return result

    def branch(self):
        branch = self.git("symbolic-ref", "--short", "HEAD", check=False)
        require(branch and not branch.startswith("-"), "Switch to a branch first.")
        return branch

    def head_oid(self):
        return self.git("rev-parse", "--verify", "HEAD", check=False, no_replace=True)

    def _protocol_flags(self, kind):
        proto = "file" if kind == "local" else kind
        return ("-c", "protocol.allow=never", "-c", f"protocol.{proto}.allow=always")

    def _synthetic_remote(self, url, *, for_push=False):
        """Allocate a collision-free synthetic remote name and verify its exact effective destination."""
        for _ in range(8):
            name = f"__omasync_{secrets.token_hex(8)}"
            if not self.git("config", "--get-regexp", rf"^remote\.{re.escape(name)}\.", check=False):
                break
        else:
            raise ValueError("Unable to allocate an isolated temporary Git remote name.")
        cfg = ["-c", f"remote.{name}.url={url}"]
        if for_push:
            cfg.extend(["-c", f"remote.{name}.pushurl={url}"])
        # Verify complete configured destination list and offline rewrite idempotence.
        key = f"remote.{name}.pushurl" if for_push else f"remote.{name}.url"
        configured = [
            u for u in self.git(*cfg, "config", "--get-all", key, check=False).splitlines() if u
        ]
        require(
            configured == [url],
            "Temporary Git remote destination is ambiguous. Review Git configuration.",
        )
        effective = self.git(*cfg, "ls-remote", "--get-url", name, check=False)
        require(
            effective == url,
            "Remote URL rewrite is ambiguous (chained insteadOf). Review Git url.*.insteadOf configuration.",
        )
        return name, cfg

    def resolve_remote(self, remote="origin"):
        """Validate effective fetch and push URLs offline before any network contact."""
        fetch_urls = [
            u for u in self.git("remote", "get-url", "--all", remote, check=False).splitlines() if u
        ]
        push_urls = [
            u
            for u in self.git("remote", "get-url", "--push", "--all", remote, check=False).splitlines()
            if u
        ]
        require(len(fetch_urls) == 1, "Configure a single origin remote URL.")
        require(len(push_urls) == 1, "Multiple push URLs are not supported; review origin manually.")
        # `remote get-url` already applies url.<base>.insteadOf / pushInsteadOf for the remote.
        eff_fetch = fetch_urls[0]
        eff_push = push_urls[0]
        fetch_info = secret_scan.validate_remote_url(eff_fetch)
        push_info = secret_scan.validate_remote_url(eff_push)
        # Confirm collision-free synthetic probe/push remotes resolve identically to eff_push.
        self._synthetic_remote(eff_push, for_push=False)
        self._synthetic_remote(eff_push, for_push=True)
        return {
            "fetch": fetch_info,
            "push": push_info,
            "same_identity": fetch_info["identity"] == push_info["identity"],
        }

    def destination_tip(self, branch, push_info):
        """Query exact remote refs/heads/<branch> OID on the actual push endpoint (or '' if absent)."""
        ref = f"refs/heads/{branch}"
        push_url = push_info["url"]
        proto_flags = self._protocol_flags(push_info["kind"])
        synth, synth_cfg = self._synthetic_remote(push_url, for_push=False)
        out = self.git(
            *proto_flags,
            *synth_cfg,
            "ls-remote",
            "--heads",
            synth,
            ref,
            no_replace=True,
            timeout=25,
        )
        for line in out.splitlines():
            parts = line.split("\t", 1)
            if len(parts) == 2 and parts[1] == ref and re.fullmatch(r"[0-9a-f]{40}", parts[0]):
                return parts[0]
        return ""

    def _is_ancestor(self, ancestor_oid, descendant_oid):
        res = self.git(
            "merge-base",
            "--is-ancestor",
            ancestor_oid,
            descendant_oid,
            check=False,
            no_replace=True,
            return_result=True,
        )
        return res.returncode == 0

    def outgoing_commits(self, local_head, dest_tip):
        if not local_head:
            return []
        if not dest_tip:
            return [oid for oid in self.git("rev-list", local_head, no_replace=True).splitlines() if oid]
        obj_type = self.git("cat-file", "-t", dest_tip, check=False, no_replace=True)
        require(
            obj_type == "commit",
            "Push destination has commits not present locally. Fetch and review before pushing.",
        )
        require(
            self._is_ancestor(dest_tip, local_head),
            "Push destination has diverged from local history. Review and integrate manually.",
        )
        return [
            oid
            for oid in self.git("rev-list", f"{dest_tip}..{local_head}", no_replace=True).splitlines()
            if oid
        ]

    def _scan_blob_entries(self, entries, *, allow_secrets=False, allow_binary=False):
        """Validate paths and scan exact Git blobs via bounded batch-check + cat-file --batch."""
        checked = []
        for oid, path, mode in entries:
            self.check_file(path, literal=True)
            require(mode != "160000", f"Gitlink/submodule is not allowed: {path}")
            if oid and oid != ZERO_OID:
                checked.append((oid, path, mode))
        if not checked:
            return {"notes": []}

        oids = [oid for oid, _, _ in checked]
        read_res = self.read_blobs(oids)
        missing_set = set(read_res["missing"])
        non_blob_set = set(read_res["non_blob"])
        oversized_set = set(read_res["oversized"])
        blobs = read_res["blobs"]

        # Fail closed on any unexpected missing or non-blob Git object.
        if missing_set or non_blob_set:
            bad = [path for oid, path, _ in checked if oid in missing_set or oid in non_blob_set]
            raise ValueError(
                "Unexpected missing or non-blob Git object during scan: "
                + ", ".join(clean(p) for p in bad[:6])
            )

        secret_findings = []
        binary_reasons = []
        oversized_reasons = []
        icon_notes = []
        for oid, path, mode in checked:
            if oid in oversized_set:
                oversized_reasons.append(f"{path} (oversized: exceeds 2 MiB scan limit)")
                continue
            if oid not in blobs:
                oversized_reasons.append(f"{path} (oversized: exceeds 16 MiB aggregate scan cap)")
                continue
            data = blobs[oid]
            res = secret_scan.inspect_blob(path, data, mode=mode)
            status = res["status"]
            if status == "gitlink":
                raise ValueError(res["reason"])
            if status == "secret":
                secret_findings.extend(res["findings"])
            elif status == "secret_and_binary":
                secret_findings.extend(res["findings"])
                binary_reasons.append(res["reason"])
            elif status == "binary":
                binary_reasons.append(res["reason"])
            elif status == "oversized":
                oversized_reasons.append(res["reason"])
            elif status == "icon":
                icon_notes.append(res["note"])

        # Always check secret findings first so --allow-binary never suppresses credentials.
        if secret_findings and not allow_secrets:
            shown = "; ".join(secret_findings[:10])
            extra = f" (+{len(secret_findings) - 10} more)" if len(secret_findings) > 10 else ""
            raise ValueError(
                f"Possible credential detected: {shown}{extra}. Review manually or pass --allow-secrets."
            )
        if (binary_reasons or oversized_reasons or read_res["aggregate_exceeded"]) and not allow_binary:
            reasons = binary_reasons + oversized_reasons
            if read_res["aggregate_exceeded"] and not any("aggregate" in r for r in reasons):
                reasons.append("aggregate scan cap (16 MiB) exceeded")
            shown = "; ".join(reasons[:10])
            extra = f" (+{len(reasons) - 10} more)" if len(reasons) > 10 else ""
            raise ValueError(
                f"Blocked unscannable content: {shown}{extra}. Review manually or pass --allow-binary."
            )
        return {"notes": icon_notes}

    def scan_commit_oids(self, commit_oids, *, allow_secrets=False, allow_binary=False):
        """Scan every non-deleted blob introduced across all outgoing commits (including root/merges)."""
        if not commit_oids:
            return {"notes": []}
        seen = set()
        entries = []
        for oid in commit_oids:
            raw = self.git_names(
                "diff-tree",
                "--root",
                "-m",
                "-r",
                "--raw",
                "--full-index",
                "--no-abbrev",
                "--no-renames",
                "--ignore-submodules=none",
                "--no-commit-id",
                "-z",
                oid,
                no_replace=True,
            )
            for item in _parse_diff_raw_z(raw):
                if item["status"] == "D" or item["new_oid"] == ZERO_OID:
                    continue
                key = (item["new_oid"], item["path"], item["new_mode"])
                if key not in seen:
                    seen.add(key)
                    entries.append(key)
        return self._scan_blob_entries(entries, allow_secrets=allow_secrets, allow_binary=allow_binary)

    def _enforce_visibility(
        self,
        push_info,
        *,
        allow_public=False,
        allow_unknown_visibility=False,
        for_preview=False,
    ):
        slug = push_info.get("github_slug", "")
        if not slug:
            return {"state": "local_or_other", "slug": "", "detail": "", "requires_ack": False}
        vis = secret_scan.check_github_visibility(slug)
        state = vis["state"]
        if state == "public" and not allow_public:
            raise ValueError(
                f"{vis['detail']} Refusing to push dotfiles to a public GitHub repository. "
                "Pass --allow-public to override."
            )
        requires_ack = state in ("internal", "unknown")
        if requires_ack and not allow_unknown_visibility and not for_preview:
            raise ValueError(
                f"{vis['detail']} Verify repository visibility and pass --allow-unknown-visibility to confirm."
            )
        return {**vis, "requires_ack": requires_ack}

    def _fetch_origin(self, *options):
        emit_panel_event({"event": "progress", "stage": "fetch"})
        remote_info = self.resolve_remote("origin")
        return self.git(
            *self._protocol_flags(remote_info["fetch"]["kind"]),
            "fetch",
            *options,
            "--prune",
            "--no-tags",
            "--no-recurse-submodules",
            "origin",
            "+refs/heads/*:refs/remotes/origin/*",
            timeout=50,
        )

    def _tracks_origin(self, branch):
        """Return whether origin's fetch settings let Git set origin/<branch> as the upstream."""
        source = "refs/heads/" + branch
        tracked = False
        for spec in self.git("config", "--get-all", "remote.origin.fetch", check=False).splitlines():
            pattern, _, target = spec.lstrip("+^").partition(":")
            start, star, end = pattern.partition("*")
            if star and len(source) >= len(start + end):
                if not (source.startswith(start) and source.endswith(end)):
                    continue
                target = target.replace("*", source[len(start) : len(source) - len(end)], 1)
            elif pattern != source:
                continue
            if spec.startswith("^"):
                return False
            tracked = tracked or target == "refs/remotes/origin/" + branch
        return tracked

    def _preview_fetch(self):
        """Return the status and origin tip that fetch() would save. Needs _preview_objects()."""
        require(self._preview_store is not None, "Preview fetches need a temporary object store.")
        refs = self._fetch_origin(
            "--dry-run", "--porcelain", "--verbose", "--no-auto-maintenance", "--no-write-commit-graph"
        )
        branch = self.branch()
        tip = ""
        for line in refs.splitlines():
            # Each line is a one-character flag, then the old ID, new ID, and ref.
            fields = line[2:].split(" ")
            if fields[2:] == ["refs/remotes/origin/" + branch] and fields[1] != ZERO_OID:
                tip = fields[1]
        status = self.status()
        head = self.head_oid()
        if tip and head and not self.git("config", "--get", f"branch.{branch}.remote", check=False):
            require(
                self._tracks_origin(branch),
                "Git is not set to track this branch from origin. Review remote.origin.fetch.",
            )
            status["upstream"] = "origin/" + branch
        if status["upstream"] == "origin/" + branch:
            ahead = behind = 0
            if tip and head:
                counts = self.git(
                    "rev-list", "--left-right", "--count", f"{head}...{tip}", no_replace=True
                )
                ahead, behind = map(int, counts.split())
            status.update(ahead=ahead, behind=behind)
        status.update(checked=int(time.time()), error="")
        return status, tip

    def fetch(self):
        saved = STATE / "network.json"
        try:
            self._fetch_origin()
            branch = self.branch()
            if (
                not self.git("config", "--get", f"branch.{branch}.remote", check=False)
                and self.git("rev-parse", "--verify", f"refs/remotes/origin/{branch}", check=False)
                and self.head_oid()
            ):
                self.git("branch", "--set-upstream-to=origin/" + branch, branch)
            dump(saved, {"checked": int(time.time())})
        except Exception:
            prev = read_json_under(HOME, saved, default={})
            dump(saved, {**prev, "error": "Check origin and Git authentication."})
            raise
        return self.status()

    def _parse_history(self, raw, sync_for_oid):
        if not raw:
            return []
        data = raw.split("\0")
        return [
            {"id": h, "time": int(t), "name": s[:220], "sync": sync_for_oid(h)}
            for h, t, s in zip(*[iter(data)] * 3)
        ]

    def history(self, path=None, limit=80):
        head = self.head_oid()
        sym = self.git("symbolic-ref", "-q", "HEAD", check=False, return_result=True, no_replace=True)
        if sym.returncode not in (0, 1):
            error = (sym.stderr or sym.stdout or b"").decode(errors="replace").strip()
            raise ValueError(error[:1500] or f"git symbolic-ref exited with {sym.returncode}")
        is_detached = bool(head) and sym.returncode == 1
        has_origin = bool(self.git("remote", "get-url", "origin", check=False, no_replace=True))
        upstream_oid = (
            self.git("rev-parse", "--verify", "@{u}", check=False, no_replace=True)
            if has_origin and not is_detached
            else ""
        )
        if not head and not upstream_oid:
            return []
        args = ["--", relative(path)] if path else []
        incoming = []
        if upstream_oid and head != upstream_oid:
            rev_range = (upstream_oid, "--not", "HEAD") if head else (upstream_oid,)
            raw_incoming = self.git(
                "log",
                "-n",
                str(limit),
                "--format=%H%x00%at%x00%s",
                "-z",
                *rev_range,
                *args,
                no_replace=True,
            )
            incoming = self._parse_history(raw_incoming, lambda _h: "unpulled")
        local = []
        remaining = max(0, limit - len(incoming))
        if head and remaining > 0:
            raw = self.git(
                "log",
                "-n",
                str(remaining),
                "--format=%H%x00%at%x00%s",
                "-z",
                "HEAD",
                *args,
                no_replace=True,
            )
            if is_detached:
                local = self._parse_history(raw, lambda _h: "detached")
            elif upstream_oid:
                unpushed_oids = set(
                    self.git("rev-list", f"{upstream_oid}..HEAD", no_replace=True).splitlines()
                )
                local = self._parse_history(
                    raw, lambda h: "unpushed" if h in unpushed_oids else "synced"
                )
            else:
                state = "unpushed" if has_origin else "local"
                local = self._parse_history(raw, lambda _h: state)
        return (incoming + local)[:limit]

    def _commit_record(self, oid):
        raw = self.git("show", "-s", "--format=%H%x00%at%x00%s", oid, no_replace=True)
        h, t, s = raw.split("\0", 2)
        return {"id": h, "time": int(t), "name": s[:220]}

    def revision(self, rev):
        require(re.fullmatch("[0-9a-f]{5,64}", rev or ""), "Use a checkpoint hash.")
        return self.git("rev-parse", "--verify", rev + "^{commit}", no_replace=True)

    def diff(self, path=None, rev=None):
        if rev:
            target = self.revision(rev)
            head = self.head_oid()
            if head:
                is_anc_res = self.git(
                    "merge-base",
                    "--is-ancestor",
                    target,
                    head,
                    check=False,
                    no_replace=True,
                    return_result=True,
                )
                args = [target, "HEAD"] if is_anc_res.returncode == 0 else ["HEAD", target]
            else:
                args = [EMPTY_TREE, target]
        else:
            args = ["HEAD"] if self.head_oid() else ["--cached"]
        # PATH may be a folder, so protected files inside it are excluded as well.
        include = [":(literal)" + self.check_file(path)] if path else []
        changed = self._changed_paths("--name-only", *args)
        excludes = [":(exclude,literal)" + p for p in changed if self.is_sensitive(p)]
        return self.git(
            "diff", *DIFF_FLAGS, *args, "--", *include, *excludes, literal=False, no_replace=True
        )

    def _changed_paths(self, style, *args):
        """Return NUL-separated `git diff` fields for STYLE (--name-only or --name-status)."""
        return zlist(
            self.git_names(
                "diff",
                style,
                "--no-renames",
                "--ignore-submodules=none",
                "-z",
                *args,
                no_replace=True,
            )
        )

    def show(self, rev, path=None):
        """List files a commit changed against its first parent, or return one file's diff."""
        target = self.revision(rev)
        parents = self.git("rev-list", "--parents", "--max-count=1", target, no_replace=True).split()[1:]
        args = [parents[0] if parents else EMPTY_TREE, target]
        if path:
            path = self.check_file(path)
        fields = self._changed_paths("--name-status", *args)
        changed = dict(zip(fields[1::2], fields[::2], strict=True))
        if path:
            require(path in changed, f"File not changed in this checkpoint: {path}")
            # When a file replaces a folder, or the reverse, its pathspec also matches the folder's files.
            nested = [":(exclude,literal)" + p for p in changed if p.startswith(path + "/")]
            return self.git(
                "diff",
                *DIFF_FLAGS,
                *args,
                "--",
                ":(literal)" + path,
                *nested,
                literal=False,
                no_replace=True,
            )
        rows = []
        for name in sorted(changed, key=path_sort_key):
            row = {"name": name, "code": changed[name][0] + " "}
            if self.is_sensitive(name):
                row["protected"] = True
            rows.append(row)
        return rows

    def _read_index_file(self, index_path, *, missing_ok=False):
        """Read a Git index file's bytes and stat info without following symlinks."""
        index_path = Path(index_path)
        try:
            fd = os.open(
                str(index_path),
                os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK,
            )
        except FileNotFoundError:
            if missing_ok:
                return None, None
            raise
        except OSError as exc:
            if exc.errno in (errno.ELOOP, errno.ENXIO, errno.EISDIR):
                raise ValueError(f"Unsafe Git index: {index_path}") from None
            raise
        try:
            st = os.fstat(fd)
            require(stat.S_ISREG(st.st_mode), f"Unsafe Git index: {index_path}")
            chunks = []
            while True:
                chunk = os.read(fd, 1024 * 1024)
                if not chunk:
                    break
                chunks.append(chunk)
            return b"".join(chunks), st
        finally:
            os.close(fd)

    def _copy_real_index(self, dest_path):
        """Copy the live Git index to an isolated temporary file, preserving timestamps."""
        data, st = self._read_index_file(self.path / "index", missing_ok=True)
        if data is None:
            self.git("read-tree", "--empty", index=dest_path, no_replace=True)
            return None
        dest_fd = os.open(
            str(dest_path),
            os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW | os.O_CLOEXEC,
            0o600,
        )
        try:
            view = memoryview(data)
            written = 0
            while written < len(view):
                written += os.write(dest_fd, view[written:])
            os.utime(dest_fd, ns=(st.st_atime_ns, st.st_mtime_ns))
        finally:
            os.close(dest_fd)
        return st

    def index_sha256(self):
        """Return SHA-256 hex digest of the live Git index file, or None if absent."""
        data, _st = self._read_index_file(self.path / "index", missing_ok=True)
        if data is None:
            return None
        return hashlib.sha256(data).hexdigest()

    def replace_real_index_if_unchanged(self, new_index_path, *, expected_sha256):
        """Atomically replace the live Git index under index.lock only if its SHA-256 still matches."""
        index_path = self.path / "index"
        lock_path = self.path / "index.lock"
        lock_fd = None
        for _ in range(20):
            try:
                lock_fd = os.open(
                    str(lock_path),
                    os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW | os.O_CLOEXEC,
                    0o600,
                )
                break
            except FileExistsError:
                time.sleep(0.05)
        if lock_fd is None:
            raise ValueError(
                f"Git index is locked ({lock_path}). Retry once the other Git command finishes."
            )
        published = False
        try:
            cur_data, cur_st = self._read_index_file(index_path, missing_ok=True)
            cur_sha = hashlib.sha256(cur_data).hexdigest() if cur_data is not None else None
            require(
                cur_sha == expected_sha256,
                "Git index changed concurrently during checkout. Re-run setup.",
            )
            orig_mode = stat.S_IMODE(cur_st.st_mode) if cur_st is not None else 0o644
            new_bytes, new_st = self._read_index_file(new_index_path)
            os.fchmod(lock_fd, orig_mode)
            view = memoryview(new_bytes)
            written = 0
            while written < len(view):
                written += os.write(lock_fd, view[written:])
            os.utime(lock_fd, ns=(new_st.st_atime_ns, new_st.st_mtime_ns))
            os.fsync(lock_fd)
            os.close(lock_fd)
            lock_fd = None
            os.replace(lock_path, index_path)
            published = True
            dir_fd = os.open(str(self.path), os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
            try:
                try:
                    os.fsync(dir_fd)
                except OSError as exc:
                    if exc.errno not in (errno.EINVAL, errno.EBADF, errno.EROFS):
                        raise
            finally:
                os.close(dir_fd)
        finally:
            if lock_fd is not None:
                os.close(lock_fd)
            if not published:
                try:
                    os.unlink(lock_path)
                except FileNotFoundError:
                    pass

    def _stage_validated_to_real_index(self, files, *, allow_secrets=False, allow_binary=False):
        """Stage candidate files in an isolated index copy, scan exact blobs, and publish atomically."""
        unique_files = list(dict.fromkeys(files))
        with tempfile.TemporaryDirectory(dir=self.path) as tmp:
            index = Path(tmp) / "index"
            self._copy_real_index(index)
            expected_real_index = self._real_index_snapshot(unique_files, index=index)
            expected_df = self._df_conflict_snapshot(unique_files, index=index)
            selected_set = set(unique_files)
            for p in unique_files:
                unselected = [c[0] for c in expected_df.get(p, ()) if c[0] not in selected_set]
                if unselected:
                    raise ValueError(
                        f"Conflicting staged path exists ({clean(unselected[0])}). "
                        f"Review or unstage it before staging {clean(p)}."
                    )
            self.git("add", "--", *unique_files, index=index, no_replace=True)
            raw = self.git_names(
                "ls-files", "--stage", "-z", "--", *unique_files, index=index, no_replace=True
            )
            stage_lines = zlist(raw)
            present = {}
            entries = []
            for line in stage_lines:
                meta, path = line.split("\t", 1)
                mode, oid, _ = meta.split(" ", 2)
                present[path] = (mode, oid)
                entries.append((oid, path, mode))
            self._scan_blob_entries(entries, allow_secrets=allow_secrets, allow_binary=allow_binary)
            self._atomic_update_real_index(
                unique_files,
                present,
                expected_real_index=expected_real_index,
                expected_df_conflicts=expected_df,
                require_all_unchanged=True,
            )

    def _preview_file_action_internal(self, action, paths):
        require(paths, "Select a file")
        files = [
            self.check_file(p, action in ("untrack", "untrack-ignore", "unstage", "ignore"))
            for p in paths
        ]
        if action not in ("ignore", "unignore"):
            for p in files:
                require(
                    not (HOME / p).is_dir() or (HOME / p).is_symlink(),
                    "Select individual files, not directories.",
                )
        if action == "discard":
            require(
                all(self.git("ls-tree", "--name-only", "HEAD", "--", p, no_replace=True) for p in files),
                "Use Unstage for newly tracked files.",
            )
        unique_files = list(dict.fromkeys(files))
        with tempfile.TemporaryDirectory(dir=self.path) as tmp:
            frozen_index = Path(tmp) / "real-index"
            self._copy_real_index(frozen_index)
            rows = {r["name"]: r for r in self.files(index=frozen_index)}
            index_snapshot = self._real_index_snapshot(unique_files, index=frozen_index)
            df_snapshot = self._df_conflict_snapshot(unique_files, index=frozen_index)
            targets = []
            worktree_snapshot = {}
            for p in unique_files:
                row = rows.get(p)
                idx_lines = sorted(
                    zlist(
                        self.git_names(
                            "ls-files",
                            "--stage",
                            "-z",
                            "--",
                            p,
                            index=frozen_index,
                            check=False,
                            no_replace=True,
                        )
                    )
                )
                tracked_desc = sorted(
                    zlist(
                        self.git_names(
                            "ls-files", "-z", "--", p, index=frozen_index, check=False, no_replace=True
                        )
                    )
                )
                if action == "ignore":
                    check_ignorable(p, tracked_desc)
                wt_sig = _worktree_signature(p)
                worktree_snapshot[p] = wt_sig
                targets.append(
                    {
                        "path": p,
                        "status": row["code"] if row else "",
                        "index_entries": idx_lines,
                        "df_conflicts": [list(item) for item in df_snapshot.get(p, ())],
                        "tracked_descendants": tracked_desc,
                        "worktree": wt_sig,
                    }
                )
        if action == "discard":
            conflicting = [p for p in unique_files if df_snapshot.get(p)]
            if conflicting:
                raise ValueError(
                    "Conflicting staged path exists for discard target. Review staged files manually: "
                    + clean(conflicting[0])
                )
        branch = self.git("symbolic-ref", "--short", "HEAD", check=False)
        local_head = self.head_oid()
        snapshot = {
            "action": action,
            "branch": branch,
            "local_head": local_head,
            "targets": targets,
        }
        if action in ("ignore", "unignore", "untrack-ignore"):
            gi_bytes = read_bytes_under(HOME, HOME / ".gitignore", max_bytes=2_000_000, default=b"")
            snapshot["gitignore_sha256"] = hashlib.sha256(gi_bytes).hexdigest()
            effective_rules = []
            for p in unique_files:
                is_dir = (HOME / p).is_dir() and not (HOME / p).is_symlink()
                probe = p + "/__omasync_probe__" if is_dir else p
                rule = self.git("check-ignore", "-v", "--no-index", "--", probe, check=False)
                effective_rules.append([p, is_dir, rule])
            snapshot["effective_rules"] = effective_rules
        token = compute_review_token(snapshot)
        return {
            "action": action,
            "files": unique_files,
            "review_token": token,
            "warnings": [],
            "notes": [],
            "_branch": branch,
            "_local_head": local_head,
            "_index_snapshot": index_snapshot,
            "_df_snapshot": df_snapshot,
            "_worktree_snapshot": worktree_snapshot,
        }

    def preview_file_action(self, action, paths):
        plan = self._preview_file_action_internal(action, paths)
        return {k: v for k, v in plan.items() if not k.startswith("_")}

    def file_action(
        self,
        action,
        paths,
        *,
        expect_review=None,
        allow_secrets=False,
        allow_binary=False,
    ):
        require(paths, "Select a file")
        initial_preview = None
        if expect_review is not None:
            initial_preview = self._preview_file_action_internal(action, paths)
            require(
                initial_preview["review_token"] == expect_review,
                "Files or ignore rules changed after review. Preview again.",
            )
        files = [
            self.check_file(p, action in ("untrack", "untrack-ignore", "unstage", "ignore"))
            for p in paths
        ]
        if action not in ("ignore", "unignore"):
            for p in files:
                require(
                    not (HOME / p).is_dir() or (HOME / p).is_symlink(),
                    "Select individual files, not directories.",
                )
        unique_files = list(dict.fromkeys(files))
        if action in ("stage", "add"):
            with non_cancellable(action):
                self._stage_validated_to_real_index(
                    unique_files, allow_secrets=allow_secrets, allow_binary=allow_binary
                )
        elif action == "unstage":
            with non_cancellable("unstage"):
                if self.history(limit=1):
                    self.git("restore", "--staged", "--", *unique_files)
                else:
                    self.git("rm", "--cached", "--", *unique_files)
        elif action == "untrack":
            snap = initial_preview or self._preview_file_action_internal(action, paths)
            reviewed_branch = snap["_branch"]
            reviewed_oid = snap["_local_head"]
            expected_index = snap["_index_snapshot"]
            expected_df = snap["_df_snapshot"]
            expected_wt = snap["_worktree_snapshot"]
            missing_tracked = [p for p in unique_files if expected_index.get(p) is None]
            if missing_tracked:
                raise ValueError(f"Path is not tracked in Git: {clean(missing_tracked[0])}")

            def _check_untrack_wt():
                require(
                    self.git("symbolic-ref", "--short", "HEAD", check=False) == reviewed_branch
                    and self.head_oid() == reviewed_oid,
                    "Branch or HEAD changed after review. Preview again.",
                )
                require(
                    {p: _worktree_signature(p) for p in unique_files} == expected_wt,
                    "Selected files changed after review. Preview again.",
                )

            _check_untrack_wt()
            with non_cancellable("untrack"):
                self._atomic_update_real_index(
                    unique_files,
                    {},
                    expected_real_index=expected_index,
                    expected_df_conflicts=expected_df,
                    require_all_unchanged=True,
                    use_git_rm_cached=True,
                    pre_publish=_check_untrack_wt,
                )
        elif action == "discard":
            snap = initial_preview or self._preview_file_action_internal(action, paths)
            reviewed_branch = snap["_branch"]
            reviewed_oid = snap["_local_head"]
            require(reviewed_oid, "Use Unstage for newly tracked files.")
            tree_raw = self.git_names(
                "ls-tree", "-z", reviewed_oid, "--", *unique_files, no_replace=True
            )
            target_entries = {}
            for line in zlist(tree_raw):
                meta, path = line.split("\t", 1)
                mode, _otype, oid = meta.split(" ", 2)
                target_entries[path] = (mode, oid)
            require(
                all(p in target_entries for p in unique_files),
                "Use Unstage for newly tracked files.",
            )
            backup([HOME / p for p in unique_files])
            recheck = self._preview_file_action_internal(action, paths)
            require(
                recheck["review_token"] == snap["review_token"],
                "Files changed during backup. Preview again.",
            )
            expected_index = recheck["_index_snapshot"]
            expected_df = recheck["_df_snapshot"]
            expected_wt = recheck["_worktree_snapshot"]

            with tempfile.TemporaryDirectory(dir=self.path) as tmp:
                priv_index = Path(tmp) / "index"
                self.git("read-tree", "--empty", index=priv_index, no_replace=True)
                info_lines = [f"{mode} {oid} 0\t{path}" for path, (mode, oid) in target_entries.items()]
                payload = os.fsencode("\0".join(info_lines) + "\0")
                self.git(
                    "update-index", "-z", "--index-info", index=priv_index, data=payload, no_replace=True
                )

                def _check_discard_boundary():
                    require(
                        self.git("symbolic-ref", "--short", "HEAD", check=False) == reviewed_branch
                        and self.head_oid() == reviewed_oid,
                        "Branch or HEAD changed before discard. Preview again.",
                    )
                    require(
                        {p: _worktree_signature(p) for p in unique_files} == expected_wt,
                        "Selected files changed before discard. Preview again.",
                    )

                with non_cancellable("discard"):
                    self._atomic_update_real_index(
                        unique_files,
                        target_entries,
                        expected_real_index=expected_index,
                        expected_df_conflicts=expected_df,
                        require_all_unchanged=True,
                        pre_publish=_check_discard_boundary,
                    )
                    _check_discard_boundary()
                    self.git(
                        "checkout-index",
                        "-f",
                        "--",
                        *unique_files,
                        index=priv_index,
                        no_replace=True,
                    )
        elif action in ("ignore", "unignore", "untrack-ignore"):
            self.ignore_files(files, action, expect_review=expect_review, raw_paths=paths)
        else:
            raise ValueError("Unknown file action")
        return {"action": action, "files": files}

    def ignore_files(self, files, action, *, expect_review=None, raw_paths=None):
        target = HOME / ".gitignore"
        require(".gitignore" not in files and not target.is_symlink(), "Review .gitignore manually.")
        if action == "ignore":
            for path in files:
                check_ignorable(path, zlist(self.git_names("ls-files", "-z", "--", path)))
        original_bytes = read_bytes_under(HOME, target, max_bytes=2_000_000, default=b"")
        original = original_bytes.decode("utf-8")
        existed = target.exists()
        expected_sha = hashlib.sha256(original_bytes).hexdigest()
        backup([target])
        post_backup_bytes = read_bytes_under(HOME, target, max_bytes=2_000_000, default=b"")
        require(
            target.exists() == existed and hashlib.sha256(post_backup_bytes).hexdigest() == expected_sha,
            ".gitignore changed during backup. Preview again.",
        )
        if expect_review is not None and raw_paths is not None:
            recheck = self._preview_file_action_internal(action, raw_paths)
            require(
                recheck["review_token"] == expect_review,
                "Files or ignore rules changed during backup. Preview again.",
            )
            reviewed_branch = recheck["_branch"]
            reviewed_head = recheck["_local_head"]
            untrack_expected_branch = reviewed_branch if action == "untrack-ignore" else None
            untrack_expected_head = reviewed_head if action == "untrack-ignore" else None
            untrack_expected_index = recheck["_index_snapshot"] if action == "untrack-ignore" else None
            untrack_expected_df = recheck["_df_snapshot"] if action == "untrack-ignore" else None
            untrack_expected_wt = recheck["_worktree_snapshot"] if action == "untrack-ignore" else None
        elif action == "untrack-ignore":
            snap = self._preview_file_action_internal(action, files)
            reviewed_branch = snap["_branch"]
            reviewed_head = snap["_local_head"]
            untrack_expected_branch = reviewed_branch
            untrack_expected_head = reviewed_head
            untrack_expected_index = snap["_index_snapshot"]
            untrack_expected_df = snap["_df_snapshot"]
            untrack_expected_wt = snap["_worktree_snapshot"]
        else:
            reviewed_branch = None
            reviewed_head = None
            untrack_expected_branch = None
            untrack_expected_head = None
            untrack_expected_index = None
            untrack_expected_df = None
            untrack_expected_wt = None
        keep_custom = has_custom_ignore_comments(original)
        last_sha = expected_sha
        last_existed = existed

        def ignored(path):
            return bool(self.git("check-ignore", "--no-index", "--", path, check=False))

        def is_dir_entry(path):
            p = HOME / path
            return p.is_dir() and not p.is_symlink()

        def probe(path, is_dir):
            return path + "/__omasync_probe__" if is_dir else path

        def rule(path):
            return "/" + re.sub(r"([\\?*\[\] ])", r"\\\1", path)

        def drop_lines(content, candidates):
            return "".join(
                line for line in content.splitlines(True) if line.rstrip("\r\n") not in candidates
            )

        def write_text(content):
            nonlocal last_sha, last_existed
            if reviewed_branch is not None:
                require(
                    self.git("symbolic-ref", "--short", "HEAD", check=False) == reviewed_branch
                    and self.head_oid() == reviewed_head,
                    "Branch or HEAD changed during ignore update. Preview again.",
                )
            cur_bytes = read_bytes_under(HOME, target, max_bytes=2_000_000, default=b"")
            require(
                target.exists() == last_existed and hashlib.sha256(cur_bytes).hexdigest() == last_sha,
                ".gitignore changed concurrently during ignore update.",
            )
            encoded = content.encode("utf-8")
            if encoded != cur_bytes or not last_existed:
                atomic(target, encoded, root=HOME)
                last_sha = hashlib.sha256(encoded).hexdigest()
                last_existed = True

        try:
            with non_cancellable(action):
                text = original
                checked = []
                for path in dict.fromkeys(files):
                    is_dir = is_dir_entry(path)
                    checked.append((path, is_dir))
                    p_rule = rule(path)
                    if action == "ignore":
                        tracked_here = zlist(self.git_names("ls-files", "-z", "--", path))
                        if is_dir and tracked_here:
                            require(path != ".config", "Ignore specific folders inside .config instead.")
                            text = drop_lines(text, {p_rule, p_rule + "/", f"!{p_rule}/", f"!{p_rule}"})
                            additions = [f"{p_rule}/*"]
                            for tracked_file in tracked_here:
                                rel_parents = []
                                cur = Path(tracked_file).parent
                                while cur != Path(path) and cur != Path("."):
                                    rel_parents.append(str(cur))
                                    cur = cur.parent
                                for parent in reversed(rel_parents):
                                    pr = rule(parent)
                                    additions.append(f"!{pr}/")
                                    additions.append(f"{pr}/*")
                                additions.append(f"!{rule(tracked_file)}")
                            text = text.rstrip("\n") + "\n" + "\n".join(dict.fromkeys(additions)) + "\n"
                            write_text(text)
                            continue
                        require(not tracked_here, "Untrack the file before ignoring it.")
                    if action == "unignore":
                        if not ignored(probe(path, is_dir)):
                            continue
                        removable = {p_rule, p_rule + "/", p_rule + "/*"} if is_dir else {p_rule}
                        text = drop_lines(text, removable)
                        write_text(text)
                        if is_dir and not ignored(probe(path, is_dir)):
                            neg_prefix = f"!{p_rule}/"
                            for line in list(text.splitlines()):
                                stripped = line.rstrip("\r\n")
                                if not stripped.startswith(neg_prefix):
                                    continue
                                candidate = drop_lines(text, {stripped})
                                write_text(candidate)
                                target_rel = _unescape_ignore(stripped[2:]).rstrip("/")
                                if not ignored(target_rel):
                                    text = candidate
                                else:
                                    write_text(text)
                        if ignored(probe(path, is_dir)):
                            for parent in reversed(Path(path).parents):
                                if parent != Path(".") and ignored(str(parent)):
                                    prefix = rule(str(parent))
                                    without_dir = drop_lines(text, {prefix + "/", prefix})
                                    write_text(without_dir)
                                    if not ignored(str(parent)):
                                        text = without_dir.rstrip("\n") + f"\n{prefix}/*\n"
                                    else:
                                        text = text.rstrip("\n") + f"\n!{prefix}/\n{prefix}/*\n"
                                    write_text(text)
                            entry_neg = f"!{p_rule}/" if is_dir else f"!{p_rule}"
                            text = text.rstrip("\n") + "\n" + entry_neg + "\n"
                    else:
                        if not ignored(probe(path, is_dir)):
                            neg_candidates = {f"!{p_rule}/", f"!{p_rule}"} if is_dir else {f"!{p_rule}"}
                            without_neg = drop_lines(text, neg_candidates)
                            if without_neg != text:
                                text = without_neg
                                write_text(text)
                            if not ignored(probe(path, is_dir)):
                                entry = f"{p_rule}/" if is_dir else p_rule
                                text = text.rstrip("\n") + "\n" + entry + "\n"
                    write_text(text)
                if not keep_custom:
                    text = format_gitignore(text)
                    write_text(text)
                for path, is_dir in checked:
                    require(
                        ignored(probe(path, is_dir)) == (action != "unignore"),
                        f"Another ignore rule takes precedence. Review git check-ignore -v: {path}",
                    )
                if action == "untrack-ignore":
                    missing_tracked = [p for p in files if untrack_expected_index.get(p) is None]
                    if missing_tracked:
                        raise ValueError(f"Path is not tracked in Git: {clean(missing_tracked[0])}")

                    def _check_untrack_ignore_wt():
                        require(
                            self.git("symbolic-ref", "--short", "HEAD", check=False)
                            == untrack_expected_branch
                            and self.head_oid() == untrack_expected_head,
                            "Branch or HEAD changed during untrack-ignore. Preview again.",
                        )
                        require(
                            {p: _worktree_signature(p) for p in files} == untrack_expected_wt,
                            "Selected files changed during untrack-ignore. Preview again.",
                        )
                        cur_gi = read_bytes_under(HOME, target, max_bytes=2_000_000, default=b"")
                        require(
                            target.exists() == last_existed
                            and hashlib.sha256(cur_gi).hexdigest() == last_sha,
                            ".gitignore changed concurrently during untrack-ignore. Preview again.",
                        )
                        for path, is_dir in checked:
                            require(
                                ignored(probe(path, is_dir)),
                                f"Ignore rules changed during untrack-ignore: {path}",
                            )

                    _check_untrack_ignore_wt()
                    self._atomic_update_real_index(
                        files,
                        {},
                        expected_real_index=untrack_expected_index,
                        expected_df_conflicts=untrack_expected_df,
                        require_all_unchanged=True,
                        use_git_rm_cached=True,
                        pre_publish=_check_untrack_ignore_wt,
                    )
        except (Exception, KeyboardInterrupt, OperationCanceled):
            cur_bytes = read_bytes_under(HOME, target, max_bytes=2_000_000, default=b"")
            if target.exists() == last_existed and hashlib.sha256(cur_bytes).hexdigest() == last_sha:
                if existed:
                    atomic(target, original_bytes, root=HOME)
                else:
                    unlink_under(HOME, target, missing_ok=True)
            raise

    def guard(self, path, *, allow_secrets=False, allow_binary=False):
        """Validate a single worktree path and scan its raw bytes."""
        path = self.check_file(path)
        f = HOME / path
        if f.is_symlink():
            target = os.readlink(f).encode("utf-8", errors="surrogateescape")
            res = secret_scan.inspect_blob(path, target, mode="120000")
            if res["status"] in ("secret", "secret_and_binary") and not allow_secrets:
                raise ValueError(f"Possible credential in {path}; review manually.")
            if res["status"] in ("binary", "secret_and_binary") and not allow_binary:
                raise ValueError(f"Blocked unscannable symlink target in {path}; review manually.")
            return
        if f.is_file():
            st = f.lstat()
            require(
                st.st_size <= secret_scan.MAX_OBJECT_BYTES or allow_binary,
                f"Review large file manually: {path}",
            )
            if st.st_size <= secret_scan.MAX_OBJECT_BYTES:
                data = read_bytes_under(HOME, f, max_bytes=secret_scan.MAX_OBJECT_BYTES)
                res = secret_scan.inspect_blob(
                    path, data, mode="100755" if (st.st_mode & 0o111) else "100644"
                )
                if res["status"] in ("secret", "secret_and_binary") and not allow_secrets:
                    raise ValueError(
                        f"Possible credential detected: {'; '.join(res['findings'][:6])}. "
                        "Review manually or pass --allow-secrets."
                    )
                if res["status"] in ("binary", "oversized", "secret_and_binary") and not allow_binary:
                    raise ValueError(
                        f"Blocked unscannable content: {res['reason']}. "
                        "Review manually or pass --allow-binary."
                    )

    def _intent_to_add_paths(self, paths, *, index=None):
        """Return paths from `paths` whose Git index entry has CE_INTENT_TO_ADD (0x20000000) set."""
        if not paths:
            return []
        wanted = set(paths)
        raw = self.git_names("ls-files", "-z", "--debug", "--", *paths, index=index, no_replace=True)
        if not raw:
            return []
        parts = raw.split("\0")
        ita = []
        cur_path = parts[0]
        for chunk in parts[1:]:
            match = re.search(r"\bflags:\s*([0-9a-fA-F]+)\n", chunk)
            if not match:
                break
            if cur_path in wanted and (int(match.group(1), 16) & 0x20000000):
                ita.append(cur_path)
            cur_path = chunk[match.end() :]
        return list(dict.fromkeys(ita))

    def staged_deletion(self, path, *, literal=False):
        """Validate a staged deletion without reading or restaging protected metadata or sensitive files."""
        path = relative(path, literal=literal)
        if self.is_repo_metadata(path):
            require(
                not self.git("ls-files", "-z", "--", path),
                "Git metadata is protected.",
            )
            return path
        if self.is_sensitive(path):
            require(
                not self.git("ls-files", "-z", "--", path),
                f"Protected path: {path}",
            )
            return path
        return self.check_file(path, literal=literal)

    @contextmanager
    def _candidate_index(
        self,
        paths=None,
        *,
        staged_only=False,
        allow_secrets=False,
        allow_binary=False,
    ):
        """Build and validate exact candidate commit state in a temporary index without touching real index."""
        require(
            not any(
                (self.path / marker).exists()
                for marker in (
                    "MERGE_HEAD",
                    "CHERRY_PICK_HEAD",
                    "REVERT_HEAD",
                    "rebase-merge",
                    "rebase-apply",
                )
            ),
            "Finish the Git operation before creating a checkpoint.",
        )
        branch = self.branch()
        local_head = self.head_oid()
        with tempfile.TemporaryDirectory(dir=self.path) as tmp:
            # Derive conflicts, status, and staged entries from one consistent frozen copy of the real index.
            frozen_index = Path(tmp) / "real-index"
            self._copy_real_index(frozen_index)
            require(not self.git("ls-files", "-u", index=frozen_index), "Resolve conflicts first.")
            rows = self.files(index=frozen_index)
            row_map = {r["name"]: r for r in rows}

            staged_paths = []
            staged_delete_paths = []
            edit_paths = []
            add_paths = []
            selected_entries = []

            if paths is not None:
                require(paths, "Select at least one file.")
                for path in dict.fromkeys(paths):
                    require(path in row_map, f"Changes moved or disappeared. Refresh: {path}")
                    row = row_map[path]
                    x, y = row["code"]
                    require(x == " " or y == " ", f"Review partially staged file: {path}")
                    if x == "D":
                        checked = self.staged_deletion(path, literal=True)
                    else:
                        checked = self.check_file(path, literal=True)
                    require(checked == path, f"Invalid home path: {path}")
                    orig = ""
                    if x == "R":
                        raw_orig = row["original"]
                        orig = self.staged_deletion(raw_orig, literal=True)
                        require(orig == raw_orig, f"Invalid home path: {raw_orig}")
                        staged_delete_paths.append(orig)
                    elif x == "C" and row.get("original"):
                        orig = row["original"]
                    if x == "D":
                        staged_delete_paths.append(checked)
                    elif x != " ":
                        staged_paths.append(checked)
                    elif y == "A":
                        add_paths.append(checked)
                    else:
                        edit_paths.append(checked)
                    selected_entries.append((checked, orig, row["code"]))
            else:
                dirty = [r["name"] for r in rows if r["code"][1] != " "]
                if not staged_only and dirty:
                    require(
                        not any(r["code"][0] != " " and r["code"][1] != " " for r in rows),
                        "Partially staged file. Stage the rest or unstage it before checkpointing.",
                    )
                for row in rows:
                    x, y = row["code"]
                    path = row["name"]
                    raw_orig = row.get("original", "")
                    orig = ""
                    if staged_only and x == " ":
                        continue
                    if not staged_only and x != " " and y != " ":
                        raise ValueError(f"Review partially staged file: {path}")
                    if x == "D":
                        checked = self.staged_deletion(path, literal=True)
                        require(checked == path, f"Invalid home path: {path}")
                        staged_delete_paths.append(checked)
                    elif x != " ":
                        checked = self.check_file(path, literal=True)
                        require(checked == path, f"Invalid home path: {path}")
                        if x == "R":
                            orig = self.staged_deletion(raw_orig, literal=True)
                            require(orig == raw_orig, f"Invalid home path: {raw_orig}")
                            staged_delete_paths.append(orig)
                        elif x == "C" and raw_orig:
                            orig = raw_orig
                        staged_paths.append(checked)
                    elif y == "A":
                        checked = self.check_file(path, literal=True)
                        require(checked == path, f"Invalid home path: {path}")
                        add_paths.append(checked)
                    else:
                        checked = self.check_file(path, literal=True)
                        require(checked == path, f"Invalid home path: {path}")
                        edit_paths.append(checked)
                    selected_entries.append((checked, orig, row["code"]))
                require(
                    selected_entries,
                    "No staged changes." if staged_only else "No changes to checkpoint.",
                )

            replaced_set = set(staged_paths) | set(edit_paths) | set(add_paths)
            delete_only_paths = [p for p in dict.fromkeys(staged_delete_paths) if p not in replaced_set]
            all_selected = list(
                dict.fromkeys(staged_delete_paths + staged_paths + edit_paths + add_paths)
            )
            pre_real_index = self._real_index_snapshot(all_selected, index=frozen_index)

            index = Path(tmp) / "index"
            if local_head:
                self.git("read-tree", local_head, index=index, no_replace=True)
            else:
                self.git("read-tree", "--empty", index=index, no_replace=True)
            to_remove = list(dict.fromkeys(staged_delete_paths + staged_paths))
            if to_remove:
                self.git("update-index", "--force-remove", "--", *to_remove, index=index)
            if staged_paths:
                staged_info_lines = []
                for p in dict.fromkeys(staged_paths):
                    entry = pre_real_index.get(p)
                    if entry is not None:
                        require(len(entry) == 2, f"Resolve conflicts first: {p}")
                        mode, oid = entry
                        staged_info_lines.append(f"{mode} {oid} 0\t{p}")
                if staged_info_lines:
                    payload = os.fsencode("\0".join(staged_info_lines) + "\0")
                    self.git(
                        "update-index", "-z", "--index-info", index=index, data=payload, no_replace=True
                    )
            if edit_paths:
                self.git("add", "-u", "--", *edit_paths, index=index, no_replace=True)
            if add_paths:
                self.git("add", "--", *add_paths, index=index, no_replace=True)

            base_ref = [local_head] if local_head else []
            diff_raw = self.git_names(
                "diff",
                "--cached",
                "--raw",
                "--full-index",
                "--no-abbrev",
                "--no-renames",
                "--ignore-submodules=none",
                "-z",
                *base_ref,
                index=index,
                no_replace=True,
            )
            diff_items = _parse_diff_raw_z(diff_raw)
            pending = [item["path"] for item in diff_items]
            require(pending, "No staged changes.")
            expected_set = set(staged_delete_paths + staged_paths + edit_paths + add_paths)
            if paths is not None:
                require(set(pending) == expected_set, "Selection changed. Refresh first.")
            diff_status_by_path = {item["path"]: item["status"] for item in diff_items}
            for p in delete_only_paths:
                require(
                    diff_status_by_path.get(p) == "D",
                    f"Staged deletion changed before commit. Refresh: {p}",
                )

            blob_entries = []
            added_or_modified = []
            for item in diff_items:
                p = item["path"]
                if item["status"] == "D":
                    self.staged_deletion(p, literal=True)
                    continue
                self.check_file(p, literal=True)
                blob_entries.append((item["new_oid"], p, item["new_mode"]))
                added_or_modified.append(p)

            scan_meta = self._scan_blob_entries(
                blob_entries, allow_secrets=allow_secrets, allow_binary=allow_binary
            )
            candidate_tree = self.git("write-tree", index=index, no_replace=True)

            committed_paths = list(dict.fromkeys(pending))
            missing_from_pre = [p for p in committed_paths if p not in pre_real_index]
            extra_pre = (
                self._real_index_snapshot(missing_from_pre, index=frozen_index)
                if missing_from_pre
                else {}
            )
            real_index_snapshot = {
                p: pre_real_index[p] if p in pre_real_index else extra_pre.get(p)
                for p in committed_paths
            }
            df_conflict_snapshot = self._df_conflict_snapshot(committed_paths, index=frozen_index)

            diff_by_path = {item["path"]: item for item in diff_items}
            bound_entries = []
            for path, orig, code in sorted(selected_entries):
                di = diff_by_path.get(path)
                is_deletion = code[0] == "D" or (di is not None and di["status"] == "D")
                if is_deletion:
                    wt_sig = {"deleted": True}
                elif staged_only:
                    wt_sig = {"staged_only": True}
                else:
                    wt_sig = _worktree_signature(path)
                real_entry = real_index_snapshot.get(path)
                orig_real_entry = real_index_snapshot.get(orig) if orig else None
                bound_entries.append(
                    {
                        "path": path,
                        "original": orig,
                        "code": code,
                        "index_mode": di["new_mode"] if di else "",
                        "index_oid": di["new_oid"] if di else "",
                        "real_index": list(real_entry) if real_entry is not None else None,
                        "orig_real_index": list(orig_real_entry)
                        if orig_real_entry is not None
                        else None,
                        "worktree": wt_sig,
                    }
                )

            file_oids = {
                entry["path"]: _entry_digest(
                    diff_by_path[entry["path"]]["status"]
                    if entry["path"] in diff_by_path
                    else entry["code"][0],
                    entry["index_mode"],
                    entry["index_oid"],
                )
                for entry in bound_entries
            }

            preserve_ita = (
                self._intent_to_add_paths(committed_paths, index=frozen_index) if staged_only else []
            )

            warnings = []
            o_warn = owner_only_warning(added_or_modified)
            if o_warn:
                warnings.append(o_warn)

            yield {
                "branch": branch,
                "local_head": local_head,
                "index": index,
                "frozen_index": frozen_index,
                "committed_paths": committed_paths,
                "preserve_intent_to_add": preserve_ita,
                "real_index_snapshot": real_index_snapshot,
                "df_conflict_snapshot": df_conflict_snapshot,
                "files": [p for p, _, _ in selected_entries],
                "file_oids": file_oids,
                "candidate_tree": candidate_tree,
                "entries": bound_entries,
                "notes": scan_meta["notes"],
                "warnings": warnings,
            }

    def sensitive_head_info(self, local_head, sens_check):
        """Return (has_sensitive_paths, sensitive_non_empty_oids) from local_head."""
        has_sensitive = False
        sensitive_oids = set()
        if not local_head:
            return has_sensitive, sensitive_oids
        tree_raw = self.git_names("ls-tree", "-r", "-z", local_head, no_replace=True)
        for line in zlist(tree_raw):
            meta, tree_path = line.split("\t", 1)
            parts = meta.split(" ", 2)
            if len(parts) == 3 and parts[1] == "blob" and sens_check(tree_path):
                has_sensitive = True
                if parts[2] != EMPTY_BLOB:
                    sensitive_oids.add(parts[2])
        return has_sensitive, sensitive_oids

    def detect_rename_copy_origins(self, index, local_head, *, find_copies_harder=False):
        """Detect staged rename/copy origins independently of user status.renames / diff.renameLimit config."""
        if not local_head:
            return {}
        args = [
            "-c",
            "diff.renameLimit=0",
            "diff",
            "--cached",
            "-M",
            "-C",
            "--no-rename-empty",
        ]
        if find_copies_harder:
            args.append("--find-copies-harder")
        args.extend(
            [
                "--raw",
                "--full-index",
                "--no-abbrev",
                "--ignore-submodules=none",
                "-z",
                local_head,
            ]
        )
        raw = self.git_names(*args, index=index, no_replace=True)
        return _parse_rename_origins_z(raw)

    def group_candidates(self, paths, *, is_sensitive_path=None):
        """Inspect selected files in a read-only temp index for online grouping without committing."""
        require(
            not any(
                (self.path / marker).exists()
                for marker in (
                    "MERGE_HEAD",
                    "CHERRY_PICK_HEAD",
                    "REVERT_HEAD",
                    "rebase-merge",
                    "rebase-apply",
                )
            ),
            "Finish the Git operation before grouping changes.",
        )
        unique_paths = list(dict.fromkeys(paths))
        require(unique_paths, "Select at least one file.")
        local_head = self.head_oid()
        sens_check = (
            is_sensitive_path
            if is_sensitive_path is not None
            else (lambda p: self.is_repo_metadata(p) or self.is_sensitive(p))
        )
        with tempfile.TemporaryDirectory(dir=self.path) as tmp:
            frozen_index = Path(tmp) / "real-index"
            self._copy_real_index(frozen_index)
            require(not self.git("ls-files", "-u", index=frozen_index), "Resolve conflicts first.")
            rows = self.files(index=frozen_index)
            row_map = {r["name"]: r for r in rows}

            base_ref = [local_head] if local_head else []
            has_sensitive_head, sensitive_head_oids = self.sensitive_head_info(local_head, sens_check)
            rename_origins = self.detect_rename_copy_origins(
                frozen_index, local_head, find_copies_harder=has_sensitive_head
            )

            staged_paths = []
            staged_delete_paths = []
            edit_paths = []
            add_paths = []
            eligible_paths = []
            orig_by_path = {}
            origins_by_path = {}
            code_by_path = {}
            not_sent = []

            for path in unique_paths:
                require(path in row_map, f"Changes moved or disappeared. Refresh: {path}")
                row = row_map[path]
                x, y = row["code"]
                if x != " " and y != " ":
                    not_sent.append({"path": path, "reason": "partial"})
                    continue
                if sens_check(path):
                    not_sent.append({"path": path, "reason": "sensitive"})
                    continue
                known_origins = []
                if row.get("original"):
                    known_origins.append((row["original"], ""))
                if path in rename_origins:
                    known_origins.append(rename_origins[path])
                if any(
                    sens_check(o_path) or (o_oid and o_oid in sensitive_head_oids)
                    for o_path, o_oid in known_origins
                ):
                    not_sent.append({"path": path, "reason": "sensitive"})
                    continue
                if x == "D":
                    checked = self.staged_deletion(path, literal=True)
                    require(checked == path, f"Invalid home path: {path}")
                    staged_delete_paths.append(checked)
                elif x != " ":
                    checked = self.check_file(path, literal=True)
                    require(checked == path, f"Invalid home path: {path}")
                    if x == "R" and row.get("original"):
                        raw_orig = row["original"]
                        checked_orig = self.staged_deletion(raw_orig, literal=True)
                        require(checked_orig == raw_orig, f"Invalid home path: {raw_orig}")
                        staged_delete_paths.append(checked_orig)
                        orig_by_path[checked] = checked_orig
                    staged_paths.append(checked)
                elif y == "A":
                    checked = self.check_file(path, literal=True)
                    require(checked == path, f"Invalid home path: {path}")
                    add_paths.append(checked)
                else:
                    checked = self.check_file(path, literal=True)
                    require(checked == path, f"Invalid home path: {path}")
                    edit_paths.append(checked)
                eligible_paths.append(checked)
                code_by_path[checked] = row["code"]
                if known_origins:
                    origins_by_path[checked] = list(dict.fromkeys(known_origins))

            if not eligible_paths:
                return {"candidates": [], "not_sent": not_sent}

            all_selected = list(
                dict.fromkeys(staged_delete_paths + staged_paths + edit_paths + add_paths)
            )
            pre_real_index = self._real_index_snapshot(all_selected, index=frozen_index)

            index = Path(tmp) / "index"
            if local_head:
                self.git("read-tree", local_head, index=index, no_replace=True)
            else:
                self.git("read-tree", "--empty", index=index, no_replace=True)
            remove_list = list(dict.fromkeys(staged_delete_paths + staged_paths))
            if remove_list:
                self.git("update-index", "--force-remove", "--", *remove_list, index=index)
            if staged_paths:
                staged_info_lines = []
                for p in dict.fromkeys(staged_paths):
                    entry = pre_real_index.get(p)
                    if entry is not None:
                        require(len(entry) == 2, f"Resolve conflicts first: {p}")
                        mode, oid = entry
                        staged_info_lines.append(f"{mode} {oid} 0\t{p}")
                if staged_info_lines:
                    payload = os.fsencode("\0".join(staged_info_lines) + "\0")
                    self.git(
                        "update-index",
                        "-z",
                        "--index-info",
                        index=index,
                        data=payload,
                        no_replace=True,
                    )
            if edit_paths:
                self.git("add", "-u", "--", *edit_paths, index=index, no_replace=True)
            if add_paths:
                self.git("add", "--", *add_paths, index=index, no_replace=True)
            expected_set = set(staged_delete_paths + staged_paths + edit_paths + add_paths)

            diff_raw = self.git_names(
                "diff",
                "--cached",
                "--raw",
                "--full-index",
                "--no-abbrev",
                "--no-renames",
                "--ignore-submodules=none",
                "-z",
                *base_ref,
                index=index,
                no_replace=True,
            )
            diff_items = _parse_diff_raw_z(diff_raw)
            diff_by_path = {item["path"]: item for item in diff_items}
            require(
                set(diff_by_path) == expected_set,
                "Selection changed or has a file/folder conflict. Refresh first.",
            )

            # Also run rename/copy detection on the populated candidate index (catches intent-to-add & modified copies).
            cand_origins = self.detect_rename_copy_origins(
                index, local_head, find_copies_harder=has_sensitive_head
            )
            for p, origin_pair in cand_origins.items():
                origins_by_path.setdefault(p, [])
                if origin_pair not in origins_by_path[p]:
                    origins_by_path[p].append(origin_pair)

            # Scan BOTH new and old blobs for every eligible path (including deletions and rename origins)
            # so oversized, binary, or sensitive content can never enter git diff.
            blob_reasons = {}
            blob_entries = []
            for path in eligible_paths:
                if any(
                    sens_check(o_path) or (o_oid and o_oid in sensitive_head_oids)
                    for o_path, o_oid in origins_by_path.get(path, ())
                ):
                    blob_reasons[path] = "sensitive"
                    continue
                item = diff_by_path.get(path)
                if not item:
                    continue
                if item["status"] != "D":
                    mode = item["new_mode"]
                    oid = item["new_oid"]
                    require(mode != "160000", f"Gitlink/submodule is not allowed: {path}")
                    if oid and oid != ZERO_OID:
                        if oid in sensitive_head_oids:
                            blob_reasons[path] = "sensitive"
                        else:
                            blob_entries.append((oid, path, mode))
                old_oid = item.get("old_oid", "")
                old_mode = item.get("old_mode", "")
                if old_oid and old_oid != ZERO_OID and old_mode != "160000":
                    if old_oid in sensitive_head_oids:
                        blob_reasons[path] = "sensitive"
                    else:
                        blob_entries.append((old_oid, path, old_mode))

            if blob_entries:
                unique_oids = list(dict.fromkeys(oid for oid, _, _ in blob_entries))
                read_res = self.read_blobs(unique_oids)
                missing_set = set(read_res["missing"])
                non_blob_set = set(read_res["non_blob"])
                oversized_set = set(read_res["oversized"])
                blobs = read_res["blobs"]
                if missing_set or non_blob_set:
                    bad = [
                        path
                        for oid, path, _ in blob_entries
                        if oid in missing_set or oid in non_blob_set
                    ]
                    raise ValueError(
                        "Unexpected missing or non-blob Git object during scan: "
                        + ", ".join(clean(p) for p in bad[:6])
                    )
                for oid, path, mode in blob_entries:
                    if blob_reasons.get(path) == "sensitive":
                        continue
                    if oid in oversized_set or oid not in blobs:
                        blob_reasons[path] = "binary"
                        continue
                    res = secret_scan.inspect_blob(path, blobs[oid], mode=mode)
                    status = res["status"]
                    if status == "gitlink":
                        raise ValueError(res["reason"])
                    if status in ("secret", "secret_and_binary"):
                        blob_reasons[path] = "sensitive"
                    elif status in ("binary", "oversized", "icon"):
                        blob_reasons[path] = "binary"

            safe_for_diff = [p for p in eligible_paths if p not in blob_reasons and p in diff_by_path]
            for path in eligible_paths:
                if path in blob_reasons:
                    not_sent.append({"path": path, "reason": blob_reasons[path]})

            if not safe_for_diff:
                return {"candidates": [], "not_sent": not_sent}

            # Rebuild a clean index from the ALREADY SCANNED modes/OIDs (never re-reading live worktree!)
            # whenever any blob was excluded so excluded paths can never enter git diff.
            diff_index = index
            safe_diff_items = diff_items
            if blob_reasons:
                diff_index = Path(tmp) / "safe-index"
                if local_head:
                    self.git("read-tree", local_head, index=diff_index, no_replace=True)
                else:
                    self.git("read-tree", "--empty", index=diff_index, no_replace=True)
                safe_remove = list(safe_for_diff)
                safe_expected = set(safe_for_diff)
                for p in safe_for_diff:
                    if code_by_path.get(p, "  ")[0] == "R" and p in orig_by_path:
                        orig_p = orig_by_path[p]
                        if orig_p in diff_by_path:
                            safe_remove.append(orig_p)
                            safe_expected.add(orig_p)
                safe_remove = list(dict.fromkeys(safe_remove))
                if safe_remove:
                    self.git("update-index", "--force-remove", "--", *safe_remove, index=diff_index)
                safe_info = []
                for p in safe_for_diff:
                    di = diff_by_path[p]
                    if di["status"] != "D":
                        safe_info.append(f"{di['new_mode']} {di['new_oid']} 0\t{p}")
                if safe_info:
                    payload = os.fsencode("\0".join(safe_info) + "\0")
                    self.git(
                        "update-index",
                        "-z",
                        "--index-info",
                        index=diff_index,
                        data=payload,
                        no_replace=True,
                    )
                safe_raw = self.git_names(
                    "diff",
                    "--cached",
                    "--raw",
                    "--full-index",
                    "--no-abbrev",
                    "--no-renames",
                    "--ignore-submodules=none",
                    "-z",
                    *base_ref,
                    index=diff_index,
                    no_replace=True,
                )
                safe_diff_items = _parse_diff_raw_z(safe_raw)
                safe_diff_map = {item["path"]: item for item in safe_diff_items}
                require(
                    set(safe_diff_map) == safe_expected
                    and all(
                        safe_diff_map[p]["status"] == diff_by_path[p]["status"]
                        and safe_diff_map[p]["new_mode"] == diff_by_path[p]["new_mode"]
                        and safe_diff_map[p]["new_oid"] == diff_by_path[p]["new_oid"]
                        for p in safe_for_diff
                    ),
                    "Selection changed or has a file/folder conflict. Refresh first.",
                )

            full_diff = self.git(
                "-c",
                "core.quotePath=false",
                "diff",
                "--cached",
                "--no-color",
                "--no-ext-diff",
                "--no-textconv",
                "--no-renames",
                "--ignore-submodules=none",
                "--src-prefix=a/",
                "--dst-prefix=b/",
                "--unified=0",
                "--inter-hunk-context=0",
                *base_ref,
                index=diff_index,
                no_replace=True,
            )
            ordered_paths = [item["path"] for item in safe_diff_items]
            expected_headers = {}
            for candidate_p in ordered_paths:
                expected_headers[f"a/{candidate_p} b/{candidate_p}"] = candidate_p
                quoted = f'"{_git_c_quote("a/" + candidate_p)}" "{_git_c_quote("b/" + candidate_p)}"'
                expected_headers[quoted] = candidate_p
            safe_set = set(safe_for_diff)
            diff_map = {}
            cur_path = None
            cur_lines = []

            def _flush_section():
                if cur_path is not None and cur_path in safe_set:
                    if cur_path in diff_map:
                        diff_map[cur_path] += "\n" + "\n".join(cur_lines)
                    else:
                        diff_map[cur_path] = "\n".join(cur_lines)

            for line in full_diff.split("\n"):
                if line.startswith("diff --git "):
                    _flush_section()
                    cur_lines = [line]
                    rest = line[len("diff --git ") :]
                    cur_path = expected_headers.get(rest)
                    require(
                        cur_path is not None,
                        "Unexpected diff entry during grouping. Refresh first.",
                    )
                elif cur_lines:
                    cur_lines.append(line)
            _flush_section()

            candidates = []
            for path in safe_for_diff:
                item = diff_by_path[path]
                candidates.append(
                    {
                        "path": path,
                        "original": orig_by_path.get(path, ""),
                        "status": item["status"],
                        "digest": _entry_digest(item["status"], item["new_mode"], item["new_oid"]),
                        "diff": diff_map.get(path, ""),
                    }
                )
            return {"candidates": candidates, "not_sent": not_sent}

    def _real_index_snapshot(self, paths, *, index=None):
        """Return {path: (mode, oid) or None} from the Git index for the given paths."""
        if not paths:
            return {}
        raw = self.git_names("ls-files", "--stage", "-z", "--", *paths, index=index, no_replace=True)
        snap = {p: None for p in paths}
        for line in zlist(raw):
            meta, path = line.split("\t", 1)
            parts = meta.split()
            if len(parts) >= 3:
                mode, oid, stage = parts[0], parts[1], parts[2]
                if stage == "0":
                    snap[path] = (mode, oid)
                else:
                    snap[path] = (mode, oid, stage)
        return snap

    def _df_conflict_snapshot(self, paths, *, index=None):
        """Return {path: tuple of (conflict_path, mode, oid, stage)} for strict ancestors/descendants."""
        unique = list(dict.fromkeys(paths))
        if not unique:
            return {}
        ancestors = set()
        for p in unique:
            parts = p.split("/")
            for i in range(1, len(parts)):
                ancestors.add("/".join(parts[:i]))
        query = sorted(set(unique) | ancestors)
        raw = self.git_names("ls-files", "--stage", "-z", "--", *query, index=index, no_replace=True)
        conflicts = {p: [] for p in unique}
        for line in zlist(raw):
            meta, entry_path = line.split("\t", 1)
            parts = meta.split()
            if len(parts) < 3:
                continue
            item = (entry_path, parts[0], parts[1], parts[2])
            for p in unique:
                if entry_path != p and (
                    entry_path.startswith(p + "/") or p.startswith(entry_path + "/")
                ):
                    conflicts[p].append(item)
        return {p: tuple(sorted(conflicts[p])) for p in unique}

    def _check_hidden_index_flags(self, paths=()):
        """Reject assume-unchanged or skip-worktree index flags that can hide local modifications."""
        raw = self.git_names("ls-files", "-v", "-z", no_replace=True)
        target_set = set(paths)
        flagged = []
        for entry in zlist(raw):
            if len(entry) < 3 or entry[1] != " ":
                continue
            tag, path = entry[0], entry[2:]
            if tag in ("h", "S", "s") and (path in target_set or not self.is_sensitive(path)):
                flagged.append(path)
        require(
            not flagged,
            "Tracked files have assume-unchanged or skip-worktree flags that may hide local edits. "
            "Review and clear them before restoring: " + ", ".join(clean(p) for p in flagged[:6]),
        )

    @contextmanager
    def selection(self, paths):
        """Build just the reviewed changes without touching unrelated Git staging."""
        with self._candidate_index(paths) as cand:
            yield cand["index"], cand["committed_paths"]

    def _atomic_update_real_index(
        self,
        paths,
        present,
        *,
        expected_real_index=None,
        expected_df_conflicts=None,
        require_all_unchanged=False,
        use_git_rm_cached=False,
        pre_publish=None,
        preserve_intent_to_add=None,
    ):
        """Atomically apply path updates/removals to the real Git index under Git's index.lock."""
        if not paths:
            return
        index_path = self.path / "index"
        lock_path = self.path / "index.lock"
        lock_fd = None
        for _ in range(20):
            try:
                lock_fd = os.open(
                    str(lock_path),
                    os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW | os.O_CLOEXEC,
                    0o600,
                )
                break
            except FileExistsError:
                time.sleep(0.05)
        if lock_fd is None:
            raise ValueError(
                f"Git index is locked ({lock_path}). Retry once the other Git command finishes."
            )

        published = False
        try:
            with tempfile.TemporaryDirectory(dir=self.path) as tmp:
                stage_copy = Path(tmp) / "index"
                orig_st = self._copy_real_index(stage_copy)
                orig_mode = stat.S_IMODE(orig_st.st_mode) if orig_st is not None else 0o644

                reconcile_paths = list(paths)
                if expected_real_index is not None or expected_df_conflicts is not None:
                    cur_real = self._real_index_snapshot(reconcile_paths, index=stage_copy)
                    cur_df = self._df_conflict_snapshot(reconcile_paths, index=stage_copy)
                    unchanged = []
                    for p in reconcile_paths:
                        exact_ok = expected_real_index is None or cur_real.get(
                            p
                        ) == expected_real_index.get(p)
                        if expected_df_conflicts is not None:
                            df_ok = cur_df.get(p, ()) == expected_df_conflicts.get(p, ())
                        else:
                            df_ok = p not in present or not cur_df.get(p, ())
                        if exact_ok and df_ok:
                            unchanged.append(p)
                    if require_all_unchanged:
                        require(
                            len(unchanged) == len(reconcile_paths),
                            "Staged index changed concurrently. Preview again.",
                        )
                    reconcile_paths = unchanged
                if reconcile_paths:
                    ita_keep = set(preserve_intent_to_add or ())
                    removed = [p for p in reconcile_paths if p not in present and p not in ita_keep]
                    to_set = {p: present[p] for p in reconcile_paths if p in present}
                    if removed:
                        if use_git_rm_cached:
                            self.git(
                                "rm",
                                "--cached",
                                "--",
                                *removed,
                                index=stage_copy,
                                no_replace=True,
                            )
                        else:
                            self.git(
                                "update-index",
                                "--force-remove",
                                "--",
                                *removed,
                                index=stage_copy,
                                no_replace=True,
                            )
                    if to_set:
                        info_lines = [f"{mode} {oid} 0\t{path}" for path, (mode, oid) in to_set.items()]
                        payload = os.fsencode("\0".join(info_lines) + "\0")
                        self.git(
                            "update-index",
                            "-z",
                            "--index-info",
                            index=stage_copy,
                            data=payload,
                            no_replace=True,
                        )
                    new_bytes, publish_st = self._read_index_file(stage_copy)
                    os.fchmod(lock_fd, orig_mode)
                    view = memoryview(new_bytes)
                    written = 0
                    while written < len(view):
                        written += os.write(lock_fd, view[written:])
                    os.utime(lock_fd, ns=(publish_st.st_atime_ns, publish_st.st_mtime_ns))
                    os.fsync(lock_fd)
                    if pre_publish is not None:
                        pre_publish()
                    os.close(lock_fd)
                    lock_fd = None
                    os.replace(lock_path, index_path)
                    published = True
                    dir_fd = os.open(str(self.path), os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
                    try:
                        try:
                            os.fsync(dir_fd)
                        except OSError as exc:
                            if exc.errno not in (errno.EINVAL, errno.EBADF, errno.EROFS):
                                raise
                    finally:
                        os.close(dir_fd)
                elif pre_publish is not None:
                    pre_publish()
        finally:
            if lock_fd is not None:
                os.close(lock_fd)
            if not published:
                try:
                    os.unlink(lock_path)
                except FileNotFoundError:
                    pass

    def _reconcile_real_index_to_commit(
        self,
        commit_oid,
        paths,
        *,
        expected_real_index=None,
        expected_df_conflicts=None,
        preserve_intent_to_add=None,
    ):
        """Atomically reconcile only unchanged `paths` in the real index under Git's index.lock."""
        if not paths:
            return
        tree_raw = self.git_names("ls-tree", "-z", commit_oid, "--", *paths, no_replace=True)
        present = {}
        for line in zlist(tree_raw):
            meta, path = line.split("\t", 1)
            mode, _otype, oid = meta.split(" ", 2)
            present[path] = (mode, oid)
        self._atomic_update_real_index(
            paths,
            present,
            expected_real_index=expected_real_index,
            expected_df_conflicts=expected_df_conflicts,
            preserve_intent_to_add=preserve_intent_to_add,
        )

    def _commit_verified(self, cand, message, *, expected_branch=None, expected_parent=None):
        """Commit from validated temp index, verify branch/tree/parents, and reconcile against exact OID."""
        exp_branch = cand["branch"] if expected_branch is None else expected_branch
        exp_parent = cand["local_head"] if expected_parent is None else expected_parent
        require(self.branch() == exp_branch, "Branch changed before commit. Review again.")
        require(self.head_oid() == exp_parent, "HEAD changed before commit. Review again.")
        expected_real = cand.get("real_index_snapshot")
        reconcile_expected = cand.get("reconcile_real_index_snapshot", expected_real)
        if expected_real is not None:
            require(
                self._real_index_snapshot(cand["committed_paths"]) == expected_real,
                "Staged index changed after review. Preview again.",
            )
            for entry in cand.get("entries", ()):
                wt = entry.get("worktree")
                if wt and not wt.get("deleted") and not wt.get("staged_only"):
                    require(
                        _worktree_signature(entry["path"]) == wt,
                        "Selected files changed after review. Preview again.",
                    )
        expected_parents = [exp_parent] if exp_parent else []
        expected_tree = cand["candidate_tree"]
        with non_cancellable("commit"):
            self.git(
                "commit",
                "-m",
                message.strip() or subject(cand["files"]),
                "-m",
                "Profile: " + profile(),
                index=cand["index"],
                no_hooks=False,
                no_replace=True,
            )
            new_oid = self.git("rev-parse", "--verify", "HEAD", no_replace=True)
            actual_tree = self.git("rev-parse", "--verify", f"{new_oid}^{{tree}}", no_replace=True)
            parents_raw = self.git("show", "-s", "--format=%P", new_oid, no_replace=True).strip()
            actual_parents = parents_raw.split() if parents_raw else []
            if actual_tree != expected_tree or actual_parents != expected_parents:
                raise CommitIntegrityError(
                    new_oid,
                    f"A Git hook altered commit {new_oid[:10]} (tree or parent mismatch). "
                    "Review local history manually; nothing was pushed.",
                )
            self._reconcile_real_index_to_commit(
                new_oid,
                cand["committed_paths"],
                expected_real_index=reconcile_expected,
                expected_df_conflicts=cand.get("df_conflict_snapshot"),
                preserve_intent_to_add=cand.get("preserve_intent_to_add"),
            )
            return self._commit_record(new_oid)

    def preview_checkpoint(
        self,
        paths=None,
        message="",
        *,
        staged=False,
        action="checkpoint",
        allow_secrets=False,
        allow_binary=False,
    ):
        with (
            self._preview_objects(),
            self._candidate_index(
                paths, staged_only=staged, allow_secrets=allow_secrets, allow_binary=allow_binary
            ) as cand,
        ):
            snapshot = {
                "action": action,
                "branch": cand["branch"],
                "local_head": cand["local_head"],
                "staged_only": bool(staged),
                "entries": cand["entries"],
                "candidate_tree_oid": cand["candidate_tree"],
            }
            return {
                "action": action,
                "branch": cand["branch"],
                "files": cand["files"],
                "file_oids": cand["file_oids"],
                "candidate_tree_oid": cand["candidate_tree"],
                "review_token": compute_review_token(snapshot),
                "warnings": cand["warnings"],
                "notes": cand["notes"],
            }

    def commit(
        self,
        message="",
        staged=False,
        *,
        expect_review=None,
        action="checkpoint",
        allow_secrets=False,
        allow_binary=False,
    ):
        with self._candidate_index(
            None, staged_only=staged, allow_secrets=allow_secrets, allow_binary=allow_binary
        ) as cand:
            if expect_review is not None:
                snapshot = {
                    "action": action,
                    "branch": cand["branch"],
                    "local_head": cand["local_head"],
                    "staged_only": bool(staged),
                    "entries": cand["entries"],
                    "candidate_tree_oid": cand["candidate_tree"],
                }
                require(
                    compute_review_token(snapshot) == expect_review,
                    "Changes moved after review. Preview again.",
                )
            return self._commit_verified(
                cand, message, expected_branch=cand["branch"], expected_parent=cand["local_head"]
            )

    def commit_files(
        self,
        paths,
        message,
        *,
        expect_review=None,
        allow_secrets=False,
        allow_binary=False,
    ):
        with self._candidate_index(
            paths, staged_only=False, allow_secrets=allow_secrets, allow_binary=allow_binary
        ) as cand:
            if expect_review is not None:
                snapshot = {
                    "action": "checkpoint-files",
                    "branch": cand["branch"],
                    "local_head": cand["local_head"],
                    "staged_only": False,
                    "entries": cand["entries"],
                    "candidate_tree_oid": cand["candidate_tree"],
                }
                require(
                    compute_review_token(snapshot) == expect_review,
                    "Selection changed after review. Preview again.",
                )
            return self._commit_verified(
                cand, message, expected_branch=cand["branch"], expected_parent=cand["local_head"]
            )

    def _prepare_push_context(
        self,
        branch,
        local_head,
        *,
        allow_secrets=False,
        allow_binary=False,
        allow_public=False,
        allow_unknown_visibility=False,
        for_preview=False,
    ):
        remote_info = self.resolve_remote("origin")
        push_info = remote_info["push"]
        push_url = push_info["url"]
        push_ref = f"refs/heads/{branch}"
        dest_tip = self.destination_tip(branch, push_info)
        outgoing = self.outgoing_commits(local_head, dest_tip)
        hist_scan = self.scan_commit_oids(
            outgoing, allow_secrets=allow_secrets, allow_binary=allow_binary
        )
        vis = self._enforce_visibility(
            push_info,
            allow_public=allow_public,
            allow_unknown_visibility=allow_unknown_visibility,
            for_preview=for_preview,
        )
        warnings = []
        if vis["requires_ack"]:
            warnings.append(vis["detail"])
        if not dest_tip:
            warnings.append(f"Remote branch {push_ref} does not exist yet and will be created.")
        return {
            "remote_info": remote_info,
            "push_info": push_info,
            "push_url": push_url,
            "push_ref": push_ref,
            "dest_tip": dest_tip,
            "outgoing_oids": outgoing,
            "visibility": vis,
            "warnings": warnings,
            "notes": hist_scan["notes"],
        }

    def _push_oid(
        self,
        oid,
        branch,
        push_ctx,
        *,
        expected_head=None,
        revalidate_visibility=False,
        allow_public=False,
        allow_unknown_visibility=False,
    ):
        require(self.branch() == branch, "Branch changed before push. Review local history.")
        if expected_head is not None:
            require(self.head_oid() == expected_head, "HEAD changed after review. Preview again.")
        cur_remote = self.resolve_remote("origin")
        push_url = push_ctx["push_url"]
        expected_identity = push_ctx["push_info"]["identity"]
        require(
            cur_remote["push"]["url"] == push_url
            and cur_remote["push"]["identity"] == expected_identity,
            "Push remote changed after review. Preview again.",
        )
        if revalidate_visibility:
            vis = self._enforce_visibility(
                cur_remote["push"],
                allow_public=allow_public,
                allow_unknown_visibility=allow_unknown_visibility,
                for_preview=False,
            )
            require(
                vis["state"] == push_ctx["visibility"]["state"],
                "GitHub repository visibility changed after review. Preview again.",
            )
        expected_dest_oid = push_ctx["dest_tip"]
        if expected_dest_oid:
            require(
                self._is_ancestor(expected_dest_oid, oid),
                "Push destination is not an ancestor of the reviewed commit.",
            )
        lease = f"--force-with-lease=refs/heads/{branch}:{expected_dest_oid}"
        proto_flags = self._protocol_flags(push_ctx["push_info"]["kind"])
        synth, synth_cfg = self._synthetic_remote(push_url, for_push=True)
        emit_panel_event({"event": "progress", "stage": "push"})
        if cancel_requested():
            raise OperationCanceled("Canceled before push.")
        with non_cancellable("push"):
            self.git(
                *proto_flags,
                "-c",
                "push.followTags=false",
                *synth_cfg,
                "push",
                "--no-follow-tags",
                lease,
                synth,
                f"{oid}:refs/heads/{branch}",
                no_hooks=False,
                no_replace=True,
                timeout=60,
            )
            if cur_remote["same_identity"]:
                self.git("update-ref", f"refs/remotes/origin/{branch}", oid)
                if not self.git("config", "--get", f"branch.{branch}.remote", check=False):
                    self.git("branch", "--set-upstream-to=origin/" + branch, branch)

    def preview_checkpoint_push(
        self,
        paths,
        message="",
        *,
        allow_secrets=False,
        allow_binary=False,
        allow_public=False,
        allow_unknown_visibility=False,
    ):
        with self._preview_objects():
            status, _ = self._preview_fetch()
            branch = self.branch()
            require(not status["conflict"], "Resolve conflicts first.")
            require(
                status["upstream"] in ("", "origin/" + branch), "Review nonstandard upstream manually."
            )
            require(
                not status["behind"],
                "Incoming commits. Review remote changes before creating and pushing.",
            )
            with self._candidate_index(
                paths, staged_only=False, allow_secrets=allow_secrets, allow_binary=allow_binary
            ) as cand:
                local_head = cand["local_head"]
                push_ctx = self._prepare_push_context(
                    branch,
                    local_head,
                    allow_secrets=allow_secrets,
                    allow_binary=allow_binary,
                    allow_public=allow_public,
                    allow_unknown_visibility=allow_unknown_visibility,
                    for_preview=True,
                )
                snapshot = {
                    "action": "checkpoint-push",
                    "branch": branch,
                    "local_head": local_head,
                    "staged_only": False,
                    "entries": cand["entries"],
                    "candidate_tree_oid": cand["candidate_tree"],
                    "push_url": push_ctx["push_url"],
                    "push_ref": push_ctx["push_ref"],
                    "dest_tip": push_ctx["dest_tip"] or "absent",
                    "outgoing_oids": push_ctx["outgoing_oids"],
                    "visibility": push_ctx["visibility"]["state"],
                }
                return {
                    "action": "checkpoint-push",
                    "branch": branch,
                    "upstream": status["upstream"],
                    "ahead": len(push_ctx["outgoing_oids"]) + 1,
                    "dest_absent": not bool(push_ctx["dest_tip"]),
                    "files": cand["files"],
                    "file_oids": cand["file_oids"],
                    "candidate_tree_oid": cand["candidate_tree"],
                    "visibility": push_ctx["visibility"],
                    "warnings": cand["warnings"] + push_ctx["warnings"],
                    "notes": cand["notes"] + push_ctx["notes"],
                    "review_token": compute_review_token(snapshot),
                    "status": status,
                }

    def checkpoint_push(
        self,
        paths,
        message,
        *,
        expect_review=None,
        allow_secrets=False,
        allow_binary=False,
        allow_public=False,
        allow_unknown_visibility=False,
    ):
        """Validate candidate, outgoing history, transport, and visibility before committing, then push OID."""
        status = self.fetch()
        branch = self.branch()
        require(not status["conflict"], "Resolve conflicts first.")
        require(status["upstream"] in ("", "origin/" + branch), "Review nonstandard upstream manually.")
        require(
            not status["behind"], "Incoming commits. Review remote changes before creating and pushing."
        )
        with self._candidate_index(
            paths, staged_only=False, allow_secrets=allow_secrets, allow_binary=allow_binary
        ) as cand:
            local_head = cand["local_head"]
            push_ctx = self._prepare_push_context(
                branch,
                local_head,
                allow_secrets=allow_secrets,
                allow_binary=allow_binary,
                allow_public=allow_public,
                allow_unknown_visibility=allow_unknown_visibility,
                for_preview=False,
            )
            snapshot = {
                "action": "checkpoint-push",
                "branch": branch,
                "local_head": local_head,
                "staged_only": False,
                "entries": cand["entries"],
                "candidate_tree_oid": cand["candidate_tree"],
                "push_url": push_ctx["push_url"],
                "push_ref": push_ctx["push_ref"],
                "dest_tip": push_ctx["dest_tip"] or "absent",
                "outgoing_oids": push_ctx["outgoing_oids"],
                "visibility": push_ctx["visibility"]["state"],
            }
            if expect_review is not None:
                require(
                    compute_review_token(snapshot) == expect_review,
                    "Selection or remote state changed after review. Preview again.",
                )
            checkpoint = self._commit_verified(
                cand, message, expected_branch=branch, expected_parent=local_head
            )
        if cancel_requested():
            checkpoint["push_error"] = "Canceled before push."
            return checkpoint
        try:
            self._push_oid(
                checkpoint["id"],
                branch,
                push_ctx,
                expected_head=checkpoint["id"],
                revalidate_visibility=True,
                allow_public=allow_public,
                allow_unknown_visibility=allow_unknown_visibility,
            )
        except (OSError, ValueError, subprocess.SubprocessError, OperationCanceled) as error:
            checkpoint["push_error"] = str(error)
        return checkpoint

    def incoming_details(self, rev, paths=()):
        """Inspect incoming diff entries at exact rev, validating safety and computing warnings."""
        rel_paths = [relative(p) for p in paths]
        raw = self.git_names(
            "diff",
            "--raw",
            "--full-index",
            "--no-abbrev",
            "--no-renames",
            "--ignore-submodules=none",
            "-z",
            "HEAD",
            rev,
            "--",
            *rel_paths,
            no_replace=True,
        )
        items = _parse_diff_raw_z(raw)
        tracked = set(zlist(self.git_names("ls-files", "-z")))
        files = []
        risk_entries = []
        shell_item = None
        for item in items:
            s = item["path"]
            self.check_file(s)
            require(item["new_mode"] != "160000", f"Incoming gitlink is not allowed: {s}")
            f = HOME / s
            require(
                s in tracked or not (f.exists() or f.is_symlink()),
                f"Local file would be overwritten: {s}",
            )
            files.append(s)
            if item["status"] == "D":
                risk_entries.append((s, item["old_mode"], True))
            else:
                risk_entries.append((s, item["new_mode"], False))
            if s == ".config/omarchy/shell.json":
                shell_item = item
        warnings = secret_scan.high_risk_incoming_warnings(risk_entries)
        if shell_item is not None:
            if shell_item["status"] == "D" or shell_item["new_oid"] == ZERO_OID:
                shell_warn = secret_scan.check_shell_json_widget(None)
            else:
                res = self.read_blobs([shell_item["new_oid"]])
                if res["oversized"] or res["aggregate_exceeded"] or res["missing"] or res["non_blob"]:
                    shell_warn = (
                        "Warning: incoming .config/omarchy/shell.json could not be inspected; "
                        "verify braydonw.omasync remains on your bar."
                    )
                else:
                    shell_warn = secret_scan.check_shell_json_widget(
                        res["blobs"].get(shell_item["new_oid"])
                    )
            if shell_warn:
                warnings.append(shell_warn)
        return {"files": files, "items": items, "warnings": warnings}

    def incoming(self, rev, paths=()):
        return self.incoming_details(rev, paths)["files"]

    def _preview_restore_internal(self, rev, paths=(), *, allow_secrets=False, allow_binary=False):
        require(not self.files(), "Checkpoint your changes before restoring.")
        oid = self.revision(rev)
        details = self.incoming_details(oid, paths)
        changed = details["files"]
        require(changed, "No changes to restore.")
        self._check_hidden_index_flags(changed)
        blob_entries = [
            (item["new_oid"], item["path"], item["new_mode"])
            for item in details["items"]
            if item["status"] != "D" and item["new_oid"] != ZERO_OID
        ]
        scan_meta = self._scan_blob_entries(
            blob_entries, allow_secrets=allow_secrets, allow_binary=allow_binary
        )
        branch = self.branch()
        local_head = self.head_oid()
        worktree_sigs = {item["path"]: _worktree_signature(item["path"]) for item in details["items"]}
        bound_files = [
            [
                item["path"],
                item["old_oid"],
                item["new_mode"],
                item["new_oid"],
                worktree_sigs[item["path"]],
            ]
            for item in details["items"]
        ]
        snapshot = {
            "action": "restore",
            "branch": branch,
            "local_head": local_head,
            "target_oid": oid,
            "files": bound_files,
        }
        return {
            "action": "restore",
            "branch": branch,
            "local_head": local_head,
            "oid": oid,
            "files": changed,
            "warnings": details["warnings"],
            "notes": scan_meta["notes"],
            "review_token": compute_review_token(snapshot),
            "_items": details["items"],
            "_worktree_sigs": worktree_sigs,
        }

    def preview_restore(self, rev, paths=(), *, allow_secrets=False, allow_binary=False):
        plan = self._preview_restore_internal(
            rev, paths, allow_secrets=allow_secrets, allow_binary=allow_binary
        )
        return {k: v for k, v in plan.items() if not k.startswith("_")}

    def restore(
        self,
        rev,
        paths=(),
        *,
        expect_review=None,
        allow_secrets=False,
        allow_binary=False,
    ):
        preview = self._preview_restore_internal(
            rev, paths, allow_secrets=allow_secrets, allow_binary=allow_binary
        )
        reviewed_token = preview["review_token"]
        if expect_review is not None:
            require(
                reviewed_token == expect_review,
                "Repository state changed after review. Preview again.",
            )
        oid = preview["oid"]
        changed = preview["files"]
        items = preview["_items"]
        backup([HOME / s for s in changed])

        # Build the exact restore candidate directly from immutable local_head + reviewed target OIDs
        # so neither porcelain rename collapse nor mutable real-index changes can alter the commit.
        deleted_items = [item for item in items if item["status"] == "D" or item["new_oid"] == ZERO_OID]
        deleted_paths = [item["path"] for item in deleted_items]
        present_items = [item for item in items if item["status"] != "D" and item["new_oid"] != ZERO_OID]
        absent_paths = [
            item["path"]
            for item in present_items
            if item["status"] == "A" or item["old_oid"] == ZERO_OID
        ]
        existing_paths = [
            item["path"]
            for item in present_items
            if item["status"] != "A" and item["old_oid"] != ZERO_OID
        ]
        with tempfile.TemporaryDirectory(dir=self.path) as tmp:
            priv_index = Path(tmp) / "index"
            self.git("read-tree", preview["local_head"], index=priv_index, no_replace=True)
            if deleted_paths:
                self.git("update-index", "--force-remove", "--", *deleted_paths, index=priv_index)
            if present_items:
                info_lines = [
                    f"{item['new_mode']} {item['new_oid']} 0\t{item['path']}" for item in present_items
                ]
                payload = os.fsencode("\0".join(info_lines) + "\0")
                self.git(
                    "update-index", "-z", "--index-info", index=priv_index, data=payload, no_replace=True
                )
            candidate_tree = self.git("write-tree", index=priv_index, no_replace=True)

            # Final revalidation and preflight immediately before any worktree mutation.
            recheck = self._preview_restore_internal(
                rev, paths, allow_secrets=allow_secrets, allow_binary=allow_binary
            )
            require(
                recheck["review_token"] == reviewed_token and not self.files(),
                "Repository state changed before restore mutation. Preview again.",
            )
            committed_paths = list(dict.fromkeys(changed))
            # Derive the expected clean index baseline from immutable local_head (never from mutable index),
            # and verify the live index still matches local_head before touching the worktree.
            head_tree_raw = self.git_names(
                "ls-tree", "-z", preview["local_head"], "--", *committed_paths, no_replace=True
            )
            restore_real_index = {p: None for p in committed_paths}
            for line in zlist(head_tree_raw):
                meta, path = line.split("\t", 1)
                mode, _otype, obj_oid = meta.split(" ", 2)
                restore_real_index[path] = (mode, obj_oid)
            require(
                self._real_index_snapshot(committed_paths) == restore_real_index,
                "Staged index changed before restore mutation. Preview again.",
            )
            for item in deleted_items:
                preflight_unlink_under(
                    HOME,
                    HOME / item["path"],
                    missing_ok=True,
                    allow_symlink=(item["old_mode"] == "120000"),
                )
            reviewed_wt = recheck["_worktree_sigs"]

            def _check_restore_head():
                require(
                    self.branch() == preview["branch"] and self.head_oid() == preview["local_head"],
                    "Branch or HEAD changed before restore mutation. Preview again.",
                )

            with non_cancellable("restore"):
                _check_restore_head()
                for p in absent_paths:
                    f = HOME / p
                    require(not (f.exists() or f.is_symlink()), f"Local file would be overwritten: {p}")

                def _do_deletes():
                    for item in deleted_items:
                        p = item["path"]
                        _check_restore_head()
                        require(
                            _worktree_signature(p) == reviewed_wt[p],
                            f"Local file changed during restore before deletion: {p}",
                        )
                        unlink_under(
                            HOME,
                            HOME / p,
                            missing_ok=True,
                            allow_symlink=(item["old_mode"] == "120000"),
                        )

                def _do_absent():
                    for start in range(0, len(absent_paths), 200):
                        batch = absent_paths[start : start + 200]
                        _check_restore_head()
                        require(
                            all(_worktree_signature(p) == reviewed_wt[p] for p in batch),
                            "Local destination files changed during restore. Preview again.",
                        )
                        self.git(
                            "checkout-index",
                            "--",
                            *batch,
                            index=priv_index,
                            no_replace=True,
                        )

                deleted_prefixes = tuple(d + "/" for d in deleted_paths)
                needs_delete_first = any(p.startswith(deleted_prefixes) for p in absent_paths)
                if needs_delete_first:
                    _do_deletes()
                    _do_absent()
                else:
                    _do_absent()
                    _do_deletes()
                for start in range(0, len(existing_paths), 200):
                    batch = existing_paths[start : start + 200]
                    _check_restore_head()
                    require(
                        all(_worktree_signature(p) == reviewed_wt[p] for p in batch),
                        "Local files changed during restore before overwrite. Preview again.",
                    )
                    self.git(
                        "checkout-index",
                        "-f",
                        "--",
                        *batch,
                        index=priv_index,
                        no_replace=True,
                    )
                cand = {
                    "branch": preview["branch"],
                    "local_head": preview["local_head"],
                    "index": priv_index,
                    "committed_paths": committed_paths,
                    "reconcile_real_index_snapshot": restore_real_index,
                    "files": changed,
                    "candidate_tree": candidate_tree,
                }
                return self._commit_verified(
                    cand,
                    "Restore " + oid[:10],
                    expected_branch=preview["branch"],
                    expected_parent=preview["local_head"],
                )

    def _sync_plan_internal(
        self,
        action,
        *,
        allow_secrets=False,
        allow_binary=False,
        allow_public=False,
        allow_unknown_visibility=False,
        for_preview=False,
        fetch_remote=True,
    ):
        tip = "@{u}"
        if for_preview:
            status, tip = self._preview_fetch()
        else:
            status = self.fetch() if fetch_remote else self.status()
        require(not status["conflict"], "Resolve conflicts first.")
        branch = self.branch()
        local_head = self.head_oid()
        require(status["upstream"] in ("", "origin/" + branch), "Review nonstandard upstream manually.")
        remote_info = self.resolve_remote("origin")

        if status["behind"]:
            require(
                action != "push" and not status["ahead"] and not status["files"],
                "Remote changes overlap local work. Review and integrate manually; no rebase was attempted.",
            )
            oid = self.git("rev-parse", "--verify", tip, no_replace=True)
            details = self.incoming_details(oid)
            bound_files = [
                [item["path"], item["new_mode"], item["new_oid"]] for item in details["items"]
            ]
            snapshot = {
                "action": "pull",
                "branch": branch,
                "local_head": local_head,
                "remote_oid": oid,
                "fetch_url": remote_info["fetch"]["url"],
                "files": bound_files,
            }
            return {
                "action": "pull",
                "resolved_action": "pull",
                "branch": branch,
                "local_head": local_head,
                "oid": oid,
                "files": details["files"],
                "warnings": details["warnings"],
                "notes": [],
                "review_token": compute_review_token(snapshot),
                "status": status,
            }

        if action == "sync" and status["files"]:
            with self._candidate_index(
                None, staged_only=False, allow_secrets=allow_secrets, allow_binary=allow_binary
            ) as cand:
                cand_head = cand["local_head"]
                push_ctx = self._prepare_push_context(
                    branch,
                    cand_head,
                    allow_secrets=allow_secrets,
                    allow_binary=allow_binary,
                    allow_public=allow_public,
                    allow_unknown_visibility=allow_unknown_visibility,
                    for_preview=for_preview,
                )
                snapshot = {
                    "action": "sync",
                    "resolved_action": "checkpoint-push",
                    "branch": branch,
                    "local_head": cand_head,
                    "staged_only": False,
                    "entries": cand["entries"],
                    "candidate_tree_oid": cand["candidate_tree"],
                    "push_url": push_ctx["push_url"],
                    "push_ref": push_ctx["push_ref"],
                    "dest_tip": push_ctx["dest_tip"] or "absent",
                    "outgoing_oids": push_ctx["outgoing_oids"],
                    "visibility": push_ctx["visibility"]["state"],
                }
                return {
                    "action": "sync",
                    "resolved_action": "checkpoint-push",
                    "branch": branch,
                    "local_head": cand_head,
                    "upstream": status["upstream"],
                    "ahead": len(push_ctx["outgoing_oids"]) + 1,
                    "dest_absent": not bool(push_ctx["dest_tip"]),
                    "files": cand["files"],
                    "candidate_tree_oid": cand["candidate_tree"],
                    "visibility": push_ctx["visibility"],
                    "warnings": cand["warnings"] + push_ctx["warnings"],
                    "notes": cand["notes"] + push_ctx["notes"],
                    "review_token": compute_review_token(snapshot),
                    "status": status,
                    "_push_ctx": push_ctx,
                }

        if action in ("push", "sync"):
            push_ctx = self._prepare_push_context(
                branch,
                local_head,
                allow_secrets=allow_secrets,
                allow_binary=allow_binary,
                allow_public=allow_public,
                allow_unknown_visibility=allow_unknown_visibility,
                for_preview=for_preview,
            )
            dest_absent = not bool(push_ctx["dest_tip"])
            outgoing = push_ctx["outgoing_oids"]
            if action == "sync" and not outgoing and not dest_absent:
                return {
                    "action": "noop",
                    "resolved_action": "noop",
                    "branch": branch,
                    "local_head": local_head,
                    "warnings": [],
                    "notes": [],
                    "status": status,
                }
            if action == "push" and not outgoing and not dest_absent and status["upstream"]:
                return {
                    "action": "push",
                    "resolved_action": "noop",
                    "branch": branch,
                    "local_head": local_head,
                    "ahead": 0,
                    "dest_absent": False,
                    "upstream": status["upstream"],
                    "visibility": push_ctx["visibility"],
                    "warnings": [],
                    "notes": [],
                    "status": status,
                }
            snapshot = {
                "action": "push",
                "branch": branch,
                "local_head": local_head,
                "upstream": status["upstream"],
                "push_url": push_ctx["push_url"],
                "push_ref": push_ctx["push_ref"],
                "dest_tip": push_ctx["dest_tip"] or "absent",
                "outgoing_oids": outgoing,
                "visibility": push_ctx["visibility"]["state"],
            }
            return {
                "action": "push",
                "resolved_action": "push",
                "branch": branch,
                "local_head": local_head,
                "ahead": len(outgoing),
                "dest_absent": dest_absent,
                "upstream": status["upstream"],
                "visibility": push_ctx["visibility"],
                "warnings": push_ctx["warnings"],
                "notes": push_ctx["notes"],
                "review_token": compute_review_token(snapshot),
                "status": status,
                "_push_ctx": push_ctx,
            }

        require(status["upstream"], "No upstream configured. Check the branch or push first.")
        return {
            "action": "noop",
            "resolved_action": "noop",
            "branch": branch,
            "local_head": local_head,
            "warnings": [],
            "notes": [],
            "status": status,
        }

    def sync_plan(
        self,
        action,
        *,
        allow_secrets=False,
        allow_binary=False,
        allow_public=False,
        allow_unknown_visibility=False,
    ):
        """Preview a pull, push, or sync against the live origin without saving anything."""
        with self._preview_objects():
            plan = self._sync_plan_internal(
                action,
                allow_secrets=allow_secrets,
                allow_binary=allow_binary,
                allow_public=allow_public,
                allow_unknown_visibility=allow_unknown_visibility,
                for_preview=True,
            )
        plan.pop("_push_ctx", None)
        return plan

    def sync(
        self,
        action,
        confirm,
        message="",
        *,
        expect_review=None,
        allow_secrets=False,
        allow_binary=False,
        allow_public=False,
        allow_unknown_visibility=False,
    ):
        plan = self._sync_plan_internal(
            action,
            allow_secrets=allow_secrets,
            allow_binary=allow_binary,
            allow_public=allow_public,
            allow_unknown_visibility=allow_unknown_visibility,
        )
        if expect_review is not None:
            require(
                plan.get("review_token") == expect_review,
                "Repository or remote state changed after review. Preview again.",
            )

        resolved = plan.get("resolved_action", plan["action"])
        if resolved == "noop":
            return plan["status"]

        warn_block = ("\n" + "\n".join(plan.get("warnings", []))) if plan.get("warnings") else ""

        if resolved == "pull":
            reviewed_token = plan["review_token"]
            reviewed_oid = plan["oid"]
            confirm(clean("Fast-forward: " + ", ".join(plan["files"]) + warn_block))
            recheck = self._sync_plan_internal("pull", fetch_remote=False)
            require(
                recheck.get("review_token") == reviewed_token,
                "Repository state changed after confirmation. Review again.",
            )
            backup(
                [HOME / p for p in recheck["files"] if (HOME / p).is_file() or (HOME / p).is_symlink()]
            )
            recheck2 = self._sync_plan_internal("pull", fetch_remote=False)
            require(
                recheck2.get("review_token") == reviewed_token,
                "Repository state changed during backup. Review again.",
            )
            emit_panel_event({"event": "progress", "stage": "pull"})
            with non_cancellable("pull"):
                self.git("merge", "--ff-only", reviewed_oid, no_replace=True)
            return self.status()

        if resolved == "checkpoint-push":
            reviewed_token = plan["review_token"]
            reviewed_branch = plan["branch"]
            confirm(clean("Commit tracked changes and push: " + ", ".join(plan["files"]) + warn_block))
            # Build ONE candidate, bind & verify its exact snapshot against reviewed_token, and commit it directly.
            with self._candidate_index(
                None, staged_only=False, allow_secrets=allow_secrets, allow_binary=allow_binary
            ) as cand:
                cand_branch = cand["branch"]
                cand_head = cand["local_head"]
                push_ctx = self._prepare_push_context(
                    cand_branch,
                    cand_head,
                    allow_secrets=allow_secrets,
                    allow_binary=allow_binary,
                    allow_public=allow_public,
                    allow_unknown_visibility=allow_unknown_visibility,
                    for_preview=False,
                )
                snapshot = {
                    "action": "sync",
                    "resolved_action": "checkpoint-push",
                    "branch": cand_branch,
                    "local_head": cand_head,
                    "staged_only": False,
                    "entries": cand["entries"],
                    "candidate_tree_oid": cand["candidate_tree"],
                    "push_url": push_ctx["push_url"],
                    "push_ref": push_ctx["push_ref"],
                    "dest_tip": push_ctx["dest_tip"] or "absent",
                    "outgoing_oids": push_ctx["outgoing_oids"],
                    "visibility": push_ctx["visibility"]["state"],
                }
                require(
                    compute_review_token(snapshot) == reviewed_token,
                    "Repository or remote state changed after confirmation. Review again.",
                )
                checkpoint = self._commit_verified(
                    cand, message, expected_branch=reviewed_branch, expected_parent=cand_head
                )
            if cancel_requested():
                checkpoint["push_error"] = "Canceled before push."
                return checkpoint
            try:
                self._push_oid(
                    checkpoint["id"],
                    reviewed_branch,
                    push_ctx,
                    expected_head=checkpoint["id"],
                    revalidate_visibility=True,
                    allow_public=allow_public,
                    allow_unknown_visibility=allow_unknown_visibility,
                )
            except (OSError, ValueError, subprocess.SubprocessError, OperationCanceled) as error:
                checkpoint["push_error"] = str(error)
                return checkpoint
            return self.status()

        if resolved == "push":
            reviewed_token = plan["review_token"]
            reviewed_branch = plan["branch"]
            reviewed_head = plan["local_head"]
            confirm(clean(f"Push {reviewed_branch} to origin?" + warn_block))
            recheck = self._sync_plan_internal(
                "push",
                allow_secrets=allow_secrets,
                allow_binary=allow_binary,
                allow_public=allow_public,
                allow_unknown_visibility=allow_unknown_visibility,
                fetch_remote=False,
            )
            require(
                recheck.get("review_token") == reviewed_token
                and recheck["local_head"] == reviewed_head
                and recheck["branch"] == reviewed_branch,
                "Repository or remote state changed after confirmation. Review again.",
            )
            require(reviewed_head, "Create a checkpoint before pushing.")
            self._push_oid(
                reviewed_head,
                reviewed_branch,
                recheck["_push_ctx"],
                expected_head=reviewed_head,
                revalidate_visibility=True,
                allow_public=allow_public,
                allow_unknown_visibility=allow_unknown_visibility,
            )
            return self.status()

        return plan["status"]

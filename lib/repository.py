"""Git with a fixed work tree. Nothing here searches the caller's current repo."""

import json
import os
import re
import subprocess
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from common import (
    BW_MISE,
    HOME,
    LOCAL,
    STATE,
    atomic,
    backup,
    dump,
    local,
    profile,
    read,
    require,
    run,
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
    # Sort by literal prefix before the first wildcard so `omarchy` precedes `omarchy-*`,
    # while any glob still precedes literal `!` negations that match it.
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


def relative(path):
    p = Path(path).expanduser()
    if p.is_absolute():
        p = p.relative_to(HOME)
    require(p.parts and ".." not in p.parts and ".git" not in p.parts, f"Invalid home path: {path}")
    s = str(p)
    require(not any(ord(c) < 32 for c in s) and "\ufffd" not in s, "Unsupported file name")
    require((HOME / p).parent.resolve() == (HOME / p).parent, f"Symlinked parent: {s}")
    return s


def sensitive(s):
    return any(s == p or s.startswith(p + "/") for p in PRIVATE) or bool(
        re.search(
            r"(^|/)(\.env($|\.)|id_(rsa|ed25519)|.*\.(pem|p12|key)$|.*credentials.*|.*secrets?.*)",
            s,
            re.IGNORECASE,
        )
    )


def check_file(s, allow_private=False):
    s = relative(s)
    require(s != ".dotfiles" and not s.startswith(".dotfiles/"), "Git metadata is protected.")
    require(allow_private or not sensitive(s), f"Protected path: {s}")
    return s


class Repo:
    def __init__(self, path=None):
        self.path = Path(path or local().get("repository", {}).get("path", "~/.dotfiles")).expanduser()
        require(self.path.is_absolute() and self.path != HOME, "Set an absolute bare repo path.")

    def git(self, *args, literal=True, index=None, **kw):
        env = {
            "GIT_OPTIONAL_LOCKS": "0",
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_LITERAL_PATHSPECS": "0" if args[0] == "check-ignore" or not literal else "1",
            "GIT_SSH_COMMAND": "ssh -o BatchMode=yes -o ConnectTimeout=8",
        }
        if index is not None:
            env["GIT_INDEX_FILE"] = str(index)
        if (HOME / ".bitwarden-ssh-agent.sock").is_socket() and not os.getenv("SSH_AUTH_SOCK"):
            env["SSH_AUTH_SOCK"] = str(HOME / ".bitwarden-ssh-agent.sock")
        return run(
            "git",
            "--no-pager",
            "--git-dir=" + str(self.path),
            "--work-tree=" + str(HOME),
            "-c",
            "color.ui=false",
            *args,
            env=env,
            **kw,
        )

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
            atomic(exclude, updated)

    def _internal_paths(self):
        internal = {".git", ".dotfiles", STATE.relative_to(HOME).as_posix()}
        for git_dir in (self.path, self.path.resolve()):
            if git_dir.is_relative_to(HOME):
                internal.add(git_dir.relative_to(HOME).as_posix())
        return internal

    def _scan_paths(self, folder=None):
        if folder:
            root = relative(folder)
            require(not sensitive(root), "Choose a configuration folder")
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
        data = "".join(t + "\0" for t in targets).encode()
        rules = iter(zlist(self.git("check-ignore", "-v", "-z", "--stdin", data=data, check=False)))
        for source, num, pattern, path in zip(rules, rules, rules, rules):
            if path in target_to_row:
                target_to_row[path]["rule"] = f"{source}:{num}  {pattern}"
        # Directories ignored via `dir/*` don't match `dir` itself; probe a child name.
        missing_dirs = [
            row for row in rows if row.get("folder") and not row.get("partial") and "rule" not in row
        ]
        if missing_dirs:
            probes = {row["name"] + "__omasync_probe__": row for row in missing_dirs}
            data = "".join(p + "\0" for p in probes).encode()
            rules = iter(zlist(self.git("check-ignore", "-v", "-z", "--stdin", data=data, check=False)))
            for source, num, pattern, path in zip(rules, rules, rules, rules):
                if path in probes:
                    probes[path]["rule"] = f"{source}:{num}  {pattern}"

    def _dir_rule(self, folder):
        probes = [folder, folder + "/__omasync_probe__"]
        data = "".join(p + "\0" for p in probes).encode()
        rules = iter(zlist(self.git("check-ignore", "-v", "-z", "--stdin", data=data, check=False)))
        found = {}
        for source, num, pattern, path in zip(rules, rules, rules, rules):
            found[path] = f"{source}:{num}  {pattern}"
        return found.get(folder) or found.get(folder + "/__omasync_probe__", "")

    def _status_ignored_and_untracked(self, paths):
        raw = iter(
            zlist(
                self.git(
                    "status",
                    "--porcelain=v1",
                    "-z",
                    "-uall",
                    "--ignored=matching",
                    "--",
                    *paths,
                    literal=False,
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

    def files(self, view="changed", folder=None, *, query="", offset=0, limit=None):
        if view == "changed":
            items = iter(zlist(self.git("status", "--porcelain=v1", "-uno", "-z")))
            rows = []
            for line in items:
                row = {"name": line[3:], "code": line[:2]}
                if "R" in line[:2] or "C" in line[:2]:
                    row["original"] = next(items)
                rows.append(row)
            rows.sort(key=lambda r: path_sort_key(r["name"]))
            return rows
        if view == "tracked":
            rows = [{"name": p, "code": "tracked"} for p in zlist(self.git("ls-files", "-z"))]
            rows.sort(key=lambda r: path_sort_key(r["name"]))
            return rows
        require(view in ("ignored", "untracked"), "Unknown file view")
        paths = self._scan_paths(folder)
        if not paths:
            return []
        flags = ["--ignored"] if view == "ignored" else []
        names = zlist(
            self.git(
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
            require(not sensitive(root), "Choose a configuration folder")
            target_dir = HOME / root
            require(target_dir.is_dir() and not target_dir.is_symlink(), f"Not a folder: {root}")
        q = query.casefold()
        if view == "tracked":
            names = (
                zlist(self.git("ls-files", "-z", "--", root))
                if root
                else zlist(self.git("ls-files", "-z"))
            )
            if q:
                matches = [p for p in names if q in p.casefold()]
                matches.sort(key=path_sort_key)
                page = matches[offset : offset + limit]
                rows = [{"name": p, "code": "tracked", "folder": False} for p in page[: limit - 1]]
                return {
                    "rows": rows,
                    "more": len(page) > limit - 1,
                    "folder": {"path": root, "view": "tracked"},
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
            return {
                "rows": page[: limit - 1],
                "more": len(page) > limit - 1,
                "folder": {"path": root, "view": "tracked"},
            }

        # view == "untracked"
        paths = self._scan_paths(root or None)
        if not paths:
            return {"rows": [], "more": False, "folder": {"path": root, "view": "untracked"}}
        names = zlist(
            self.git("ls-files", "--others", "--exclude-standard", "-z", "--", *paths, literal=False)
        )
        names = [p for p in names if not p.endswith("/") and ".git/" not in p]
        if q:
            matches = [p for p in names if q in p.casefold()]
            matches.sort(key=path_sort_key)
            page = matches[offset : offset + limit]
            rows = [
                {"name": p, "code": "untracked", "folder": False, "protected": sensitive(p)}
                for p in page[: limit - 1]
            ]
            return {
                "rows": rows,
                "more": len(page) > limit - 1,
                "folder": {"path": root, "view": "untracked"},
            }

        tracked = (
            zlist(self.git("ls-files", "-z", "--", root)) if root else zlist(self.git("ls-files", "-z"))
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
                    {"name": full, "code": "untracked", "folder": False, "protected": sensitive(full)}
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
                    "protected": sensitive(full),
                    "can_ignore": not sensitive(full) and full != ".config",
                }
            )
        rows = folder_rows + file_rows
        rows.sort(key=lambda r: path_sort_key(r["name"]))
        page = rows[offset : offset + limit]
        folder_meta = {
            "path": root,
            "view": "untracked",
            "partial": bool(root) and root in tracked_parents,
            "protected": bool(root and sensitive(root)),
            "can_ignore": bool(root) and not sensitive(root) and root != ".config",
        }
        return {"rows": page[: limit - 1], "more": len(page) > limit - 1, "folder": folder_meta}

    def ignored_page(self, folder="", *, query="", offset=0, limit=251):
        root = relative(folder) if folder else ""
        if root:
            require(not sensitive(root), "Choose a configuration folder")
            target_dir = HOME / root
            require(target_dir.is_dir() and not target_dir.is_symlink(), f"Not a folder: {root}")
        paths = self._scan_paths(root or None)
        if not paths:
            return {"rows": [], "more": False, "folder": {"path": root, "view": "ignored"}}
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
                            "protected": sensitive(clean_p),
                        }
                    )
            folder_matches.sort(
                key=lambda r: (1 if r["name"].startswith(".cache/") else 0, path_sort_key(r["name"]))
            )
            all_files = zlist(
                self.git(
                    "ls-files",
                    "--others",
                    "--exclude-standard",
                    "--ignored",
                    "-z",
                    "--",
                    *paths,
                    literal=False,
                )
            )
            file_matches = []
            for p in all_files:
                if p.endswith("/") or ".git/" in p or p in seen or q not in p.casefold():
                    continue
                file_matches.append(
                    {"name": p, "code": "ignored", "folder": False, "protected": sensitive(p)}
                )
            file_matches.sort(
                key=lambda r: (1 if r["name"].startswith(".cache/") else 0, path_sort_key(r["name"]))
            )
            combined = folder_matches + file_matches
            page = combined[offset : offset + limit]
            rows = page[: limit - 1]
            self._annotate_ignore_rules(rows)
            return {
                "rows": rows,
                "more": len(page) > limit - 1,
                "folder": {"path": root, "view": "ignored"},
            }

        raw, untracked = self._status_ignored_and_untracked(paths)
        raw = [p for p in raw if ".git/" not in p and p.rstrip("/") not in internal]
        tracked = (
            zlist(self.git("ls-files", "-z", "--", root)) if root else zlist(self.git("ls-files", "-z"))
        )
        dir_rule = self._dir_rule(root) if root else ""

        # When browsing inside any fully ignored directory (including empty folders or
        # directories nested beneath an ignored ancestor), read its immediate children directly.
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
                            "protected": sensitive(rel),
                        }
                    )
                else:
                    rows.append(
                        {
                            "name": rel,
                            "code": "ignored",
                            "folder": False,
                            "protected": sensitive(rel),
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
                "protected": sensitive(root),
                "rule": dir_rule,
                "can_unignore": not sensitive(root),
            }
            return {"rows": out, "more": len(page) > limit - 1, "folder": folder_meta}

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
                        "protected": sensitive(full),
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
                    "protected": sensitive(full),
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
            "protected": bool(root and sensitive(root)),
            "rule": dir_rule,
            "can_unignore": bool(root and dir_rule and not sensitive(root)),
        }
        return {"rows": out, "more": len(page) > limit - 1, "folder": folder_meta}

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
        raw = self.git("status", "--porcelain=v2", "--branch", "-uno", "-z")
        for line in zlist(raw):
            if line.startswith("# branch.head "):
                result["branch"] = line[14:]
            if line.startswith("# branch.upstream "):
                result["upstream"] = line[18:]
            if line.startswith("# branch.ab "):
                _, _, a, b = line.split()
                result.update(ahead=int(a), behind=-int(b))
        result["files"] = self.files()
        result["conflict"] = any("U" in r["code"] or r["code"] in ("AA", "DD") for r in result["files"])
        memo = json.loads(read(STATE / "network.json", "{}"))
        result.update(checked=memo.get("checked", 0), error=memo.get("error", ""))
        return result

    def branch(self):
        branch = self.git("symbolic-ref", "--short", "HEAD", check=False)
        require(branch and not branch.startswith("-"), "Switch to a branch first.")
        return branch

    def fetch(self):
        saved = STATE / "network.json"
        try:
            self.git(
                "fetch",
                "--no-tags",
                "--no-recurse-submodules",
                "origin",
                "+refs/heads/*:refs/remotes/origin/*",
                timeout=50,
            )
            branch = self.branch()
            if (
                not self.git("config", "--get", f"branch.{branch}.remote", check=False)
                and self.git("rev-parse", "--verify", f"refs/remotes/origin/{branch}", check=False)
                and self.git("rev-parse", "--verify", "HEAD", check=False)
            ):
                self.git("branch", "--set-upstream-to=origin/" + branch, branch)
            dump(saved, {"checked": int(time.time())})
        except Exception:
            dump(
                saved, {**json.loads(read(saved, "{}")), "error": "Check origin and Git authentication."}
            )
            raise
        return self.status()

    def history(self, path=None, limit=80):
        if not self.git("rev-parse", "--verify", "HEAD", check=False):
            return []
        args = ["--", relative(path)] if path else []
        data = self.git("log", f"-{limit}", "--format=%H%x00%at%x00%s", "-z", *args).split("\0")
        return [{"id": h, "time": int(t), "name": s[:220]} for h, t, s in zip(*[iter(data)] * 3)]

    def revision(self, rev):
        require(re.fullmatch("[0-9a-f]{5,64}", rev or ""), "Use a checkpoint hash.")
        return self.git("rev-parse", "--verify", rev + "^{commit}")

    def diff(self, path=None, rev=None):
        args = (
            [self.revision(rev), "HEAD"]
            if rev
            else (["HEAD"] if self.git("rev-parse", "--verify", "HEAD", check=False) else ["--cached"])
        )
        if path:
            return self.git("diff", "--no-ext-diff", "--no-textconv", *args, "--", check_file(path))
        changed = zlist(self.git("diff", "--name-only", "--no-renames", "-z", *args))
        excludes = [":(exclude,literal)" + p for p in changed if sensitive(p)]
        return self.git("diff", "--no-ext-diff", "--no-textconv", *args, "--", *excludes, literal=False)

    def file_action(self, action, paths):
        require(paths, "Select a file")
        files = [
            check_file(p, action in ("untrack", "untrack-ignore", "unstage", "ignore")) for p in paths
        ]
        if action not in ("ignore", "unignore"):
            for p in files:
                require(
                    not (HOME / p).is_dir() or (HOME / p).is_symlink(),
                    "Select individual files, not directories.",
                )
        if action in ("stage", "add"):
            for p in files:
                self.guard(p)
            self.git("add", "--", *files)
        elif action == "unstage":
            if self.history(limit=1):
                self.git("restore", "--staged", "--", *files)
            else:
                self.git("rm", "--cached", "--", *files)
        elif action == "untrack":
            self.git("rm", "--cached", "--", *files)
        elif action == "discard":
            require(
                all(self.git("ls-tree", "--name-only", "HEAD", "--", p) for p in files),
                "Use Unstage for newly tracked files.",
            )
            backup([HOME / p for p in files])
            self.git("restore", "--source=HEAD", "--staged", "--worktree", "--", *files)
        elif action in ("ignore", "unignore", "untrack-ignore"):
            self.ignore_files(files, action)
        else:
            raise ValueError("Unknown file action")
        return {"action": action, "files": files}

    def ignore_files(self, files, action):
        target = HOME / ".gitignore"
        require(".gitignore" not in files and not target.is_symlink(), "Review .gitignore manually.")
        original = read(target)
        existed = target.exists()
        backup([target])
        keep_custom = has_custom_ignore_comments(original)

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
            if content != read(target):
                atomic(target, content)

        try:
            text = original
            checked = []
            for path in dict.fromkeys(files):
                is_dir = is_dir_entry(path)
                checked.append((path, is_dir))
                p_rule = rule(path)
                if action == "ignore":
                    tracked_here = zlist(self.git("ls-files", "-z", "--", path))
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
                        # Clean up now-redundant `!path/...` negations when a wildcard rule was removed.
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
                        # Git can't re-include a path under an excluded directory.
                        # Reopen each parent while keeping its other children ignored.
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
                self.git("rm", "--cached", "--", *files)
        except (Exception, KeyboardInterrupt):
            if existed:
                atomic(target, original)
            else:
                target.unlink(missing_ok=True)
            raise

    def guard(self, path):
        check_file(path)
        f = HOME / path
        if f.is_file() and not f.is_symlink():
            require(f.stat().st_size <= 8_000_000, f"Review large file manually: {path}")
            require(
                not re.search(
                    rb"-----BEGIN [^\n]*PRIVATE KEY-----|gh[pousr]_[\w]{30,}|github_pat_[\w]{30,}|sk-[a-zA-Z0-9_-]{32,}",
                    f.read_bytes(),
                ),
                f"Possible credential in {path}; review manually.",
            )

    def staged_deletion(self, path):
        """Validate a staged deletion without reading or restaging protected metadata."""
        path = relative(path)
        if path.startswith(".dotfiles/"):
            require(
                not self.git("ls-files", "-z", "--", path),
                "Git metadata is protected.",
            )
            return path
        return check_file(path)

    @contextmanager
    def selection(self, paths):
        """Build just the reviewed changes without touching unrelated Git staging."""
        require(paths, "Select at least one file.")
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
            "Finish the Git operation before selecting files.",
        )
        rows = {r["name"]: r for r in self.files()}
        require(not self.git("ls-files", "-u"), "Resolve conflicts first.")
        staged, edits, added = [], [], []
        for path in dict.fromkeys(paths):
            require(path in rows, f"Changes moved or disappeared. Refresh: {path}")
            row = rows[path]
            x, y = row["code"]
            require(x == " " or y == " ", f"Review partially staged file: {path}")
            if x == "D":
                path = self.staged_deletion(path)
            else:
                path = check_file(path)
                self.guard(path)
            if x == "R":
                staged.append(self.staged_deletion(row["original"]))
            if x != " ":
                staged.append(path)
            elif y == "A":
                added.append(path)
            else:
                edits.append(path)
        with tempfile.TemporaryDirectory(dir=self.path) as tmp:
            index = Path(tmp) / "index"
            if self.git("rev-parse", "--verify", "HEAD", check=False):
                self.git("read-tree", "HEAD", index=index)
            else:
                self.git("read-tree", "--empty", index=index)
            if staged:
                # An index deletion can mean "untrack, keep local". Never re-add that file.
                self.git("update-index", "--force-remove", "--", *staged, index=index)
                entries = self.git("ls-files", "--stage", "-z", "--", *staged)
                self.git("update-index", "-z", "--index-info", index=index, data=entries.encode())
            if edits:
                self.git("add", "-u", "--", *edits, index=index)
            if added:
                self.git("add", "--", *added, index=index)
            require(
                set(self.check_index(index)) == set(staged + edits + added),
                "Selection changed. Refresh first.",
            )
            yield index, edits + added

    def commit_files(self, paths, message):
        with self.selection(paths) as (index, edits):
            self.save_commit(message, paths, index)
            if edits:
                self.git("reset", "-q", "HEAD", "--", *edits)
        return self.history(limit=1)[0]

    def checkpoint_push(self, paths, message):
        """Check the remote first. A rejected push leaves a usable local checkpoint."""
        status = self.fetch()
        branch = self.branch()
        require(not status["conflict"], "Resolve conflicts first.")
        require(status["upstream"] in ("", "origin/" + branch), "Review nonstandard upstream manually.")
        require(
            not status["behind"], "Incoming commits. Review remote changes before creating and pushing."
        )
        checkpoint = self.commit_files(paths, message)
        try:
            require(
                self.branch() == branch and self.git("rev-parse", "HEAD") == checkpoint["id"],
                "Branch changed. Review local history before pushing.",
            )
            self.git("push", "-u", "origin", f"HEAD:refs/heads/{branch}", timeout=60)
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            checkpoint["push_error"] = str(error)
        return checkpoint

    def check_index(self, index=None):
        pending = zlist(self.git("diff", "--cached", "--no-renames", "--name-only", "-z", index=index))
        require(pending, "No staged changes.")
        # The CLI can untrack a previously committed credential without reading it.
        # Review selections already checked both names, including deletions.
        for p in zlist(
            self.git("diff", "--cached", "--name-only", "--diff-filter=ACMRT", "-z", index=index)
        ):
            self.guard(p)
            require(
                not self.git("diff", "--name-only", "--", p, index=index),
                f"Review partially staged file: {p}",
            )
        return pending

    def save_commit(self, message, paths, index=None):
        self.git(
            "commit", "-m", message.strip() or subject(paths), "-m", "Profile: " + profile(), index=index
        )

    def commit(self, message="", staged=False):
        rows = self.files()
        dirty = [r["name"] for r in rows if r["code"][1] != " "]
        if not staged and dirty:
            require(
                not any(r["code"][0] != " " and r["code"][1] != " " for r in rows),
                "Partially staged file. Stage the rest or unstage it before checkpointing.",
            )
            for p in dirty:
                self.guard(p)
            self.git("add", "-u", "--", *dirty)
        self.save_commit(message, self.check_index())
        return self.history(limit=1)[0]

    def incoming(self, rev, paths=()):
        paths = [relative(p) for p in paths]
        changed = zlist(self.git("diff", "--no-renames", "--name-only", "-z", "HEAD", rev, "--", *paths))
        tracked = set(zlist(self.git("ls-files", "-z")))
        for s in changed:
            check_file(s)
            f = HOME / s
            require(
                s in tracked or not (f.exists() or f.is_symlink()),
                f"Local file would be overwritten: {s}",
            )
        return changed

    def restore(self, rev, paths):
        require(not self.files(), "Checkpoint your changes before restoring.")
        oid = self.revision(rev)
        changed = self.incoming(oid, paths)
        require(changed, "No changes to restore.")
        backup([HOME / s for s in changed])
        self.git("restore", "--staged", "--worktree", "--source=" + oid, "--", *changed)
        return self.commit("Restore " + oid[:10], True)

    def sync_plan(self, action):
        status = self.fetch()
        require(not status["conflict"], "Resolve conflicts first.")
        branch = self.branch()
        require(status["upstream"] in ("", "origin/" + branch), "Review nonstandard upstream manually.")
        if status["behind"]:
            require(
                action != "push" and not status["ahead"] and not status["files"],
                "Remote changes overlap local work. Review and integrate manually; no rebase was attempted.",
            )
            oid = self.git("rev-parse", "@{u}")
            changed = self.incoming(oid)
            return {"action": "pull", "branch": branch, "oid": oid, "files": changed, "status": status}
        if action == "sync" and status["files"]:
            return {
                "action": "sync",
                "branch": branch,
                "files": [r["name"] for r in status["files"]],
                "status": status,
            }
        if action == "push" or (action == "sync" and (status["ahead"] or not status["upstream"])):
            return {
                "action": "push",
                "branch": branch,
                "ahead": status["ahead"],
                "upstream": status["upstream"],
                "status": status,
            }
        require(status["upstream"], "No upstream configured. Check the branch or push first.")
        return {"action": "noop", "branch": branch, "status": status}

    def sync(self, action, confirm, message=""):
        plan = self.sync_plan(action)
        if plan["action"] == "pull":
            confirm("Fast-forward: " + ", ".join(plan["files"]))
            backup([HOME / p for p in plan["files"] if (HOME / p).is_file() or (HOME / p).is_symlink()])
            self.git("merge", "--ff-only", plan["oid"])
            return self.status()
        if plan["action"] == "sync":
            confirm("Commit tracked changes and push: " + ", ".join(plan["files"]))
            self.commit(message)
        elif plan["action"] == "push":
            confirm(f"Push {plan['branch']} to origin?")
        else:
            return plan["status"]
        self.git("push", "-u", "origin", "HEAD:refs/heads/" + plan["branch"], timeout=60)
        return self.status()

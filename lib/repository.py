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
    ".config/dotfiles/local.toml",
    ".config/opencode/service.json",
    ".local/state/dotfiles",
    ".config/omarchy/plugins/dotfiles",
    ".local/bin/dotfiles",
    ".config/systemd/user/dotfiles.timer",
    ".config/systemd/user/dotfiles.service",
    ".config/systemd/user/timers.target.wants/dotfiles.timer",
    ".config/hypr/input-local.lua",
    ".agents/skills/dotfiles",
    ".aws",
    ".git-credentials",
)
EXCLUDES = (
    str(BW_MISE.relative_to(HOME)),
    ".config/dotfiles/local.toml",
    ".config/omarchy/plugins/dotfiles",
    ".local/bin/dotfiles",
    ".local/state/dotfiles/",
    ".agents/skills/dotfiles",
    ".config/systemd/user/dotfiles.*",
    ".config/systemd/user/timers.target.wants/dotfiles.timer",
    ".config/hypr/input-local.lua",
)


def zlist(s):
    return [p for p in s.split("\0") if p]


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
        require(self.exists(), "Run dotfiles setup first.")
        self.git("config", "--local", "status.showUntrackedFiles", "no")
        exclude = self.path / "info/exclude"
        old = read(exclude)
        extra = ["/" + s for s in EXCLUDES if "/" + s not in old.splitlines()]
        if extra:
            atomic(exclude, old.rstrip() + "\n" + "\n".join(extra) + "\n")

    def files(self, view="changed", folder=None, *, query="", offset=0, limit=None):
        if view == "changed":
            items = iter(zlist(self.git("status", "--porcelain=v1", "-uno", "-z")))
            rows = []
            for line in items:
                row = {"name": line[3:], "code": line[:2]}
                if "R" in line[:2] or "C" in line[:2]:
                    row["original"] = next(items)
                rows.append(row)
            return rows
        if view == "tracked":
            return [{"name": p, "code": "tracked"} for p in zlist(self.git("ls-files", "-z"))]
        require(view in ("ignored", "untracked"), "Unknown file view")
        if folder:
            root = relative(folder)
            require(not sensitive(root), "Choose a configuration folder")
            roots = [root]
        else:
            roots = [entry.name for entry in HOME.iterdir() if entry.name.startswith(".")]
        if not roots:
            return []
        internal = {".git", ".dotfiles", STATE.relative_to(HOME).as_posix()}
        for git_dir in (self.path, self.path.resolve()):
            if git_dir.is_relative_to(HOME):
                internal.add(git_dir.relative_to(HOME).as_posix())
        paths = [":(literal)" + root for root in roots]
        paths.extend(":(exclude,literal)" + path for path in sorted(internal))
        flags = ["--ignored"] if view == "ignored" else []
        names = zlist(
            self.git(
                "ls-files", "--others", "--exclude-standard", "-z", *flags, "--", *paths, literal=False
            )
        )
        query = query.casefold()
        names = [p for p in names if not p.endswith("/") and ".git/" not in p and query in p.casefold()]
        if limit is not None:
            names = names[offset : offset + limit]
        rows = [{"name": p, "code": view} for p in names]
        if view == "ignored" and rows:
            data = "".join(r["name"] + "\0" for r in rows).encode()
            rules = iter(zlist(self.git("check-ignore", "-v", "-z", "--stdin", data=data, check=False)))
            by_name = {r["name"]: r for r in rows}
            for source, num, pattern, path in zip(rules, rules, rules, rules):
                if path in by_name:
                    by_name[path]["rule"] = f"{source}:{num}  {pattern}"
        return rows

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

        def ignored(path):
            return bool(self.git("check-ignore", "--no-index", "--", path, check=False))

        def rule(path):
            return "/" + re.sub(r"([\\?*\[\] ])", r"\\\1", path)

        try:
            text = original
            for path in dict.fromkeys(files):
                if action == "ignore":
                    require(not self.git("ls-files", "--", path), "Untrack the file before ignoring it.")
                if action == "unignore":
                    if not ignored(path):
                        continue
                    text = "".join(
                        line for line in text.splitlines(True) if line.rstrip("\n") != rule(path)
                    )
                    if text != read(target):
                        atomic(target, text)
                    if ignored(path):
                        # Git can't re-include a file under an excluded directory.
                        # Reopen each parent while keeping its other children ignored.
                        for parent in reversed(Path(path).parents):
                            if parent != Path(".") and ignored(str(parent)):
                                prefix = rule(str(parent))
                                text = text.rstrip("\n") + f"\n!{prefix}/\n{prefix}/*\n"
                                atomic(target, text)
                        text = text.rstrip("\n") + "\n!" + rule(path) + "\n"
                elif not ignored(path):
                    text = text.rstrip("\n") + "\n" + rule(path) + "\n"
                if text != read(target):
                    atomic(target, text)
                require(
                    ignored(path) == (action != "unignore"),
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
        staged, edits = [], []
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
            (edits if x == " " else staged).append(path)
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
            require(
                set(self.check_index(index)) == set(staged + edits), "Selection changed. Refresh first."
            )
            yield index, edits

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

    def sync(self, action, confirm, message=""):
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
            confirm("Fast-forward: " + ", ".join(changed))
            backup([HOME / p for p in changed if (HOME / p).is_file() or (HOME / p).is_symlink()])
            self.git("merge", "--ff-only", oid)
        elif action == "sync" and status["files"]:
            confirm("Commit tracked changes and push: " + ", ".join(r["name"] for r in status["files"]))
            self.commit(message)
        elif action == "push" or (action == "sync" and (status["ahead"] or not status["upstream"])):
            confirm(f"Push {branch} to origin?")
        else:
            require(status["upstream"], "No upstream configured. Check the branch or push first.")
            return status
        if action != "pull" and not status["behind"]:
            self.git("push", "-u", "origin", "HEAD:refs/heads/" + branch, timeout=60)
        return self.status()

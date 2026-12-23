"""Git with a fixed work tree. Nothing here searches the caller's current repo."""

import json
import os
import re
import time
from datetime import datetime
from pathlib import Path

from common import (
    BW_MISE,
    CONFIG,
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
    str(BW_MISE.relative_to(HOME)),
    ".config/Bitwarden CLI",
    ".config/Bitwarden",
    ".ssh",
    ".gnupg",
    ".secrets.env",
    ".config/gh/hosts.yml",
    ".config/dotfiles/local.toml",
    ".config/opencode/service.json",
    ".local/state/bw.dotfiles",
    ".config/omarchy/plugins/bw.dotfiles",
    ".local/bin/dotfiles",
    ".agents/skills/dotfiles",
    ".aws",
    ".git-credentials",
)
LEGACY = (".dotfiles/bootstrap", ".dotfiles/setup", ".dotfiles/ups-setup", ".dotfiles/nut/")
EXCLUDES = (
    str(BW_MISE.relative_to(HOME)),
    ".config/dotfiles/local.toml",
    ".config/omarchy/plugins/bw.dotfiles/",
    ".local/bin/dotfiles",
    ".local/state/bw.dotfiles/",
    ".agents/skills/dotfiles",
    ".config/systemd/user/bw-dotfiles.*",
    ".config/systemd/user/timers.target.wants/bw-dotfiles.timer",
)


def zlist(s):
    return [p for p in s.split("\0") if p]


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
    require(
        not s.startswith(".dotfiles/") or s in LEGACY or s.startswith(LEGACY[-1]),
        "Git metadata is protected.",
    )
    require(allow_private or not sensitive(s), f"Protected path: {s}")
    return s


class Repo:
    def __init__(self, path=None):
        self.path = Path(path or local().get("repository", {}).get("path", "~/.dotfiles")).expanduser()
        require(self.path.is_absolute() and self.path != HOME, "Set an absolute bare repo path.")

    def git(self, *args, literal=True, **kw):
        env = {
            "GIT_OPTIONAL_LOCKS": "0",
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_LITERAL_PATHSPECS": "0" if args[0] == "check-ignore" or not literal else "1",
            "GIT_SSH_COMMAND": "ssh -o BatchMode=yes -o ConnectTimeout=8",
        }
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

    def files(self, view="changed", folder=None):
        if view == "changed":
            items = iter(zlist(self.git("status", "--porcelain=v1", "-uno", "-z")))
            rows = []
            for line in items:
                if "R" in line[:2] or "C" in line[:2]:
                    next(items)
                rows.append({"name": line[3:], "code": line[:2]})
            return rows
        if view == "tracked":
            return [{"name": p, "code": "tracked"} for p in zlist(self.git("ls-files", "-z"))]
        require(view in ("ignored", "untracked"), "Unknown file view")
        roots = [relative(folder)] if folder else [".config", ".agents/skills", ".local/bin"]
        paths = [
            s for s in roots if not s.startswith((".dotfiles", ".local/state")) and not sensitive(s)
        ]
        require(paths, "Choose a configuration folder")
        if not folder:
            paths.extend(
                p.name
                for p in HOME.iterdir()
                if p.name.startswith(".") and p.is_file() and not p.is_symlink()
            )
        flags = ["--ignored"] if view == "ignored" else []
        collapse = [] if folder else ["--directory"]
        names = zlist(
            self.git("ls-files", "--others", "--exclude-standard", *collapse, "-z", *flags, "--", *paths)
        )
        rows = [{"name": p, "code": view} for p in names[:2000] if ".git/" not in p]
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
        if (CONFIG / "templates").is_dir():
            from configuration import config, render

            changes = render(config(), templates_only=True)
            result["drift"] = [str(p.relative_to(HOME)) for p in changes]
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
        files = [check_file(p, action in ("untrack", "unstage", "ignore", "unignore")) for p in paths]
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
        elif action in ("ignore", "unignore"):
            target = HOME / ".gitignore"
            text = read(target)
            for p in files:
                rule = "/" + re.sub(r"([\\?*\[\] ])", r"\\\1", p)
                if action == "ignore":
                    require(not self.git("ls-files", "--", p), "Untrack the file before ignoring it.")
                    if rule not in text.splitlines():
                        text = text.rstrip("\n") + "\n" + rule + "\n"
                else:
                    if rule in text.splitlines():
                        text = "".join(l for l in text.splitlines(True) if l.rstrip("\n") != rule)
                    if (
                        self.git("check-ignore", "--", p, check=False)
                        and "!" + rule not in text.splitlines()
                    ):
                        text = text.rstrip("\n") + "\n!" + rule + "\n"
            backup([target])
            atomic(target, text)
        else:
            raise ValueError("Unknown file action")
        return {"action": action, "files": files}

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
        pending = zlist(self.git("diff", "--cached", "--name-only", "--diff-filter=ACMRT", "-z"))
        for p in pending:
            self.guard(p)
            require(self.git("diff", "--name-only", "--", p) == "", f"Review partially staged file: {p}")
        require(self.git("diff", "--cached", "--name-only"), "No staged changes.")
        label = message.strip() or "Checkpoint"
        self.git(
            "commit",
            "-m",
            datetime.now().strftime("%Y-%m-%d %H:%M ") + label,
            "-m",
            "Profile: " + profile(),
        )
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
        require(
            not status.get("drift"),
            "Review machine settings first: dotfiles plan, then capture or apply.",
        )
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

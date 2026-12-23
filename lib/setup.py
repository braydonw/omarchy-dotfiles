"""Interactive first run and desktop integration. No shell interpolation."""

import json
import os
import re
import shutil
import socket
import subprocess
import time
from pathlib import Path

import configuration as cfg
from common import (
    CONFIG,
    HOME,
    LOCAL,
    ROOT,
    SHARED,
    STATE,
    atomic,
    backup,
    dump,
    load,
    name,
    read,
    require,
    run,
    update,
)
from repository import Repo, check_file, sensitive, zlist


def link(src, dest):
    if dest.is_symlink() and dest.resolve() == src.resolve():
        return
    require(not dest.exists() and not dest.is_symlink(), f"Already exists: {dest}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.symlink_to(src)


def integrate():
    link(ROOT / "bin/dotfiles", HOME / ".local/bin/dotfiles")
    link(ROOT / "skills/dotfiles", HOME / ".agents/skills/dotfiles")
    for p in (ROOT / "systemd").iterdir():
        link(p, HOME / ".config/systemd/user" / p.name)
    run("systemctl", "--user", "daemon-reload")
    run("systemctl", "--user", "enable", "--now", "bw-dotfiles.timer")


def choice(prompt, options):
    require(options, "No matching options")
    args = ["gum", "filter", "--header", prompt, "--height", "14"]
    # Gum draws the menu on stderr and returns only the selection on stdout.
    proc = subprocess.run(args, check=False, input="\n".join(options), stdout=subprocess.PIPE, text=True)
    item = proc.stdout.strip()
    require(proc.returncode == 0 and item in options, "Canceled.")
    return item


def yes(prompt):
    return input(prompt + " [y/N] ").strip().lower() in ("y", "yes")


def remote_choice(confirm):
    auth = choice("Authentication", ["HTTPS · GitHub CLI", "SSH · Bitwarden", "Manual Git URL"])
    if auth.startswith("Manual"):
        url = input("HTTPS or SSH repository URL: ").strip()
        require(
            re.fullmatch(r"(https://[\w.-]+/|git@[\w.-]+:|ssh://git@[\w.-]+/)[\w./-]+", url),
            "Enter an HTTPS or SSH URL without passwords.",
        )
        return url
    ssh = auth.startswith("SSH")
    if ssh:
        if not shutil.which("bitwarden"):
            confirm("Install Bitwarden?")
            run("omarchy", "pkg", "add", "bitwarden", interactive=True)
        input("Sign into Bitwarden and enable Settings > SSH agent. Press Enter to test. ")
        os.environ["SSH_AUTH_SOCK"] = str(HOME / ".bitwarden-ssh-agent.sock")
        run("ssh-add", "-l")
    if not (
        shutil.which("gh")
        and run("gh", "api", "user", "--jq", ".login", check=False)
        and run("git", "config", "--global", "user.email", check=False)
    ):
        print("Omarchy will offer GitHub sign-in. Credentials stay with GitHub CLI.")
        run("omarchy", "setup", "git", interactive=True)
    user = name(run("gh", "api", "user", "--jq", ".login"))
    create = "Create a new private repository"
    repos = run(
        "gh",
        "api",
        "--paginate",
        "user/repos?per_page=100&sort=updated",
        "--jq",
        ".[].full_name",
        timeout=90,
    )
    ids = [s for s in repos.splitlines() if re.fullmatch(r"[\w.-]+/[\w.-]+", s)][:5000]
    selected = choice("Search GitHub repositories", [create, *ids])
    if selected == create:
        selected = user + "/" + name(input("New private repository name: ").strip())
        confirm("Create private GitHub repository " + selected + "?")
        run("gh", "repo", "create", selected, "--private", interactive=True)
    return ("git@github.com:" if ssh else "https://github.com/") + selected + ".git"


def checkout(repo, confirm):
    # A bare clone has no index. Materialize only reviewed paths, never Git's metadata.
    if not repo.history(limit=1):
        return
    tree = zlist(repo.git("ls-tree", "-rz", "HEAD"))
    require(len(tree) <= 10000, "Review this repository manually (over 10,000 entries).")
    files = []
    for entry in tree:
        meta, path = entry.split("\t", 1)
        if meta.startswith("160000") or sensitive(path):
            print("Keep local:", repr(path))
            continue
        check_file(path)
        require(
            not path.startswith(
                (
                    ".config/dotfiles/local.toml",
                    ".config/systemd/user/bw-dotfiles.",
                    ".config/omarchy/plugins/bw.dotfiles/",
                )
            ),
            "Protected plugin configuration",
        )
        files.append(path)
    conflicts = [HOME / p for p in files if (HOME / p).exists() or (HOME / p).is_symlink()]
    print(f"{len(files)} files, {len(conflicts)} conflicts. Review before trusting shell code.")
    for p in files:
        print("Back up +" if HOME / p in conflicts else "Restore  ", p)
    if ".config/dotfiles/config.toml" in files:
        print(
            re.sub(
                r"[\x00-\x09\x0b-\x1f]",
                "?",
                repo.git("show", "HEAD:.config/dotfiles/config.toml")[:16000],
            )
        )
    confirm("Trust this repository and restore the listed files?")
    dest = backup(conflicts)
    print("Backups:", dest)
    repo.git("read-tree", "HEAD")
    for entry in tree:
        meta, path = entry.split("\t", 1)
        if sensitive(path):
            repo.git("update-index", "--skip-worktree", "--", path)
    if files:
        for start in range(0, len(files), 200):
            repo.git("checkout-index", "-f", "--", *files[start : start + 200])


def wizard(confirm, choose):
    repo = Repo()
    if not repo.exists():
        action = choice(
            "Connect your dotfiles",
            ["GitHub or Git URL", "Existing local bare repository", "Start locally"],
        )
        if action.startswith("Existing"):
            repo = Repo(Path(input("Bare repository path: ").strip()).expanduser())
            require(repo.exists(), "No Git repository there.")
        else:
            require(
                not repo.path.exists(),
                "The target folder already exists. Choose an existing bare repository.",
            )
            if action == "Start locally":
                run("git", "init", "--bare", "-b", "main", repo.path)
            else:
                url = remote_choice(confirm)
                confirm(f"Clone {url} into {repo.path}?")
                run("git", "clone", "--bare", "--", url, repo.path, interactive=True)
                repo.git("config", "remote.origin.fetch", "+refs/heads/*:refs/remotes/origin/*")
                if repo.history(limit=1):
                    repo.fetch()
    else:
        confirm("Adopt existing repository " + str(repo.path) + "?")
    require(
        run("git", "--git-dir=" + str(repo.path), "rev-parse", "--is-bare-repository") == "true",
        "Expected a bare repository.",
    )
    if not (repo.path / "index").exists() and repo.history(limit=1):
        checkout(repo, confirm)
    repo.prepare()
    for src in (ROOT / "examples").glob("*.toml"):
        target = SHARED if src.name == "config.toml" else CONFIG / "profiles" / src.name
        if not target.exists():
            atomic(target, read(src))
    laptop = any(Path("/sys/class/power_supply").glob("BAT*"))
    which = choice(
        "Machine profile", sorted(cfg.profiles(), key=lambda p: p != ("laptop" if laptop else "desktop"))
    )
    update(LOCAL, "repository", {"path": str(repo.path)})
    update(LOCAL, "machine", {"name": socket.gethostname(), "profile": which})
    if "sync" not in load(LOCAL):
        update(LOCAL, "sync", {"check_interval": "off"})
    if yes("Install the CLI, agent skill and two-minute local status timer?"):
        integrate()
    if not (HOME / ".secrets.env").exists() and yes("Create an empty private ~/.secrets.env?"):
        atomic(HOME / ".secrets.env", "# Machine-local secrets\n", 0o600)
    if yes("Install interactive df shortcuts in Bash?"):
        rc = HOME / ".bashrc"
        line = '[ -r "$HOME/.config/omarchy/plugins/bw.dotfiles/shell.bash" ] && source "$HOME/.config/omarchy/plugins/bw.dotfiles/shell.bash"'
        if line not in read(rc):
            backup([rc])
            atomic(rc, read(rc).rstrip() + "\n\n" + line + "\n")
    if not (CONFIG / "omarchy-baseline.json").exists():
        cfg.audit(True)
    print(
        "Track config.toml and profiles through Files > Untracked. Review sensitive paths before syncing."
    )
    return cfg.apply(which, confirm, choose)


def tick(repo):
    if not repo.exists() or not LOCAL.is_file():
        return
    path = STATE / "tick.json"
    memo = json.loads(read(path, "{}"))
    now = int(time.time())
    # Background network access always needs machine-local opt-in.
    interval = cfg.seconds(load(LOCAL).get("sync", {}).get("check_interval", "off"))
    if interval and now - memo.get("attempt", 0) >= max(900, interval):
        memo["attempt"] = now
        try:
            repo.fetch()
        except (ValueError, subprocess.TimeoutExpired):
            pass
    s = repo.status()
    settings = cfg.config().get("notifications", {})

    def remind(key, condition, delay, body):
        if not condition:
            memo.pop(key, None)
            return
        saved = memo.setdefault(key, now)
        if saved and now - saved >= delay:
            run("omarchy", "notification", "send", "Dotfiles", body, check=False)
            memo[key] = 0

    remind(
        "remote",
        s["behind"] and interval and settings.get("remote_changes", True),
        0,
        "New commits are available. Open Dotfiles to review.",
    )
    for key, condition, msg in [
        ("uncommitted", s["files"], "Local changes are waiting for review."),
        ("unpushed", s["ahead"], "You have unpublished checkpoints."),
    ]:
        delay = cfg.seconds(settings.get(key + "_after", "off"))
        remind(key, condition and delay, delay, msg)
    dump(path, memo)
    dump(STATE / "status.json", s)

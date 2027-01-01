"""Interactive first run and desktop integration. No shell interpolation."""

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import configuration as cfg
import secret_scan
from common import (
    CONFIG,
    HOME,
    LOCAL,
    ROOT,
    SHARED,
    atomic,
    backup,
    clean,
    name,
    read,
    require,
    run,
    scrubbed_git_env,
    update,
)
from repository import Repo, _worktree_signature, zlist


def link(src, dest):
    if dest.is_symlink() and dest.resolve() == src.resolve():
        return
    require(not dest.exists() and not dest.is_symlink(), f"Already exists: {dest}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.symlink_to(src)


def integrate():
    link(ROOT / "bin/omasync", HOME / ".local/bin/omasync")
    link(ROOT / "skills/omasync", HOME / ".agents/skills/omasync")
    for p in (ROOT / "systemd").iterdir():
        link(p, HOME / ".config/systemd/user" / p.name)
    run("systemctl", "--user", "daemon-reload")
    run("systemctl", "--user", "enable", "--now", "omasync.timer")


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


def bitwarden_agent():
    """Probe Bitwarden only. Keep key fingerprints and comments out of wizard output."""
    sock = HOME / ".bitwarden-ssh-agent.sock"
    if not sock.is_socket():
        return "Bitwarden's SSH agent socket is missing (~/.bitwarden-ssh-agent.sock)."
    try:
        result = subprocess.run(
            ["ssh-add", "-l"],
            env={**os.environ, "SSH_AUTH_SOCK": str(sock)},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=10,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return "Bitwarden did not respond. Check for an unlock prompt."
    if result.returncode == 0:
        os.environ["SSH_AUTH_SOCK"] = str(sock)
        return ""
    if result.returncode == 1:
        return (
            "The agent has no available keys. Unlock and sync the vault containing your GitHub SSH key."
        )
    return "Cannot reach the Bitwarden SSH agent. Restart Bitwarden and check its SSH agent setting."


def setup_bitwarden(confirm):
    require(shutil.which("ssh-add"), "Install OpenSSH to use Bitwarden, or select HTTPS.")
    problem = bitwarden_agent()
    if not problem:
        return True
    desktop = shutil.which("bitwarden-desktop") or shutil.which("bitwarden")
    if not desktop:
        confirm("Install Bitwarden Desktop?")
        run("omarchy", "pkg", "add", "bitwarden", interactive=True)
        desktop = shutil.which("bitwarden-desktop") or shutil.which("bitwarden")
    print("Sign in to Bitwarden Desktop and unlock your vault.")
    print("In Settings > App settings, turn on Enable SSH agent. Leave Bitwarden running.")
    if desktop:
        subprocess.Popen(
            [desktop],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    while problem:
        print(problem)
        answer = input("Enter to retry, H to use HTTPS, or Q to cancel: ").strip().lower()
        if answer == "h":
            return False
        require(answer != "q", "Canceled.")
        problem = bitwarden_agent()
    return True


def github_login(confirm, ssh):
    if not shutil.which("gh"):
        confirm("Install GitHub CLI for the repository picker?")
        run("omarchy", "pkg", "add", "curated", "github-cli", interactive=True)
    query = ("gh", "api", "--hostname", "github.com", "user", "--jq", ".login")
    user = run(*query, check=False)
    if not user:
        if os.getenv("GH_TOKEN") or os.getenv("GITHUB_TOKEN"):
            raise ValueError("GitHub sign-in failed. Check GH_TOKEN or GITHUB_TOKEN before retrying.")
        print("GitHub CLI needs access to list repositories, even when Git uses SSH.")
        confirm("Sign in to GitHub in your browser?")
        run(
            "gh",
            "auth",
            "login",
            "--hostname",
            "github.com",
            "--web",
            "--git-protocol",
            "ssh" if ssh else "https",
            "--skip-ssh-key",
            interactive=True,
        )
        user = run(*query)
    return name(user)


def token_remote():
    selected = input("Existing GitHub repository (owner/repo): ").strip().removesuffix(".git")
    require(
        re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9-]{0,38}/[\w.-]{1,100}", selected, re.ASCII)
        and selected.split("/")[1] not in (".", ".."),
        "Enter owner/repo only.",
    )
    require(
        (
            Path(run("git", "--exec-path", env=scrubbed_git_env(), replace_env=True))
            / "git-credential-libsecret"
        ).is_file(),
        "Git's libsecret helper is unavailable. Choose GitHub CLI or a manual URL.",
    )
    page = "https://github.com/settings/personal-access-tokens"
    print("Choose only", selected, "and grant Contents: Read and write for sync.")
    print("Enter your GitHub username and paste the token only at Git's password prompt.")
    print("Git will use the desktop keyring for this repository.")
    print(page)
    if yes("Open the fine-grained token page?"):
        run("omarchy", "launch", "browser", page, check=False, interactive=True)
    return "https://github.com/" + selected + ".git", "libsecret"


def remote_choice(confirm):
    auth = choice(
        "Authentication",
        [
            "HTTPS · GitHub CLI",
            "SSH · Bitwarden",
            "HTTPS · Fine-grained token",
            "Manual Git URL",
        ],
    )
    if auth.startswith("Manual"):
        url = input("HTTPS or SSH repository URL: ").strip()
        require(
            re.fullmatch(r"(https://[\w.-]+/|git@[\w.-]+:|ssh://git@[\w.-]+/)[\w./-]+", url),
            "Enter an HTTPS or SSH URL without passwords.",
        )
        return url, ""
    if "Fine-grained" in auth:
        return token_remote()
    ssh = auth.startswith("SSH") and setup_bitwarden(confirm)
    user = github_login(confirm, ssh)
    create = "Create a new private repository"
    repos = run(
        "gh",
        "api",
        "--hostname",
        "github.com",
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
        run(
            "gh",
            "repo",
            "create",
            selected,
            "--private",
            env={"GH_HOST": "github.com"},
            interactive=True,
        )
    if ssh:
        return "git@github.com:" + selected + ".git", ""
    return "https://github.com/" + selected + ".git", "!gh auth git-credential"


def _resolve_clone_url(url):
    return run(
        "git",
        "-c",
        "core.hooksPath=/dev/null",
        "ls-remote",
        "--get-url",
        url,
        env=scrubbed_git_env({"GIT_TERMINAL_PROMPT": "0"}),
        replace_env=True,
        max_stdout=4096,
        timeout=5,
    )


def clone(repo, confirm):
    url, helper = remote_choice(confirm)
    secret_scan.validate_remote_url(url)
    eff_url = _resolve_clone_url(url)
    info = secret_scan.validate_remote_url(eff_url)
    require(
        _resolve_clone_url(eff_url) == eff_url,
        "Remote URL rewrite is ambiguous (chained insteadOf). Review Git url.*.insteadOf configuration.",
    )
    confirm(clean(f"Clone {secret_scan.redact_url(eff_url)} into {repo.path}?"))
    # Revalidate effective URL after confirmation and lock clone to the approved transport protocol.
    eff_after = _resolve_clone_url(url)
    info_after = secret_scan.validate_remote_url(eff_after)
    require(
        eff_after == eff_url and info_after["identity"] == info["identity"],
        "Remote URL changed after review. Retry setup.",
    )
    require(
        _resolve_clone_url(eff_after) == eff_url,
        "Remote URL rewrite changed after review. Retry setup.",
    )
    proto = "file" if info["kind"] == "local" else info["kind"]
    options = []
    if helper:
        # Reset inherited helpers for this host in the clone only, including the initial fetch.
        prefix = "credential.https://github.com."
        options = ["--config", prefix + "helper=", "--config", prefix + "helper=" + helper]
        if helper == "libsecret":
            options.extend(["--config", prefix + "useHttpPath=true"])
    run(
        "git",
        "-c",
        "protocol.allow=never",
        "-c",
        f"protocol.{proto}.allow=always",
        "clone",
        "--bare",
        *options,
        "--",
        eff_url,
        repo.path,
        env=scrubbed_git_env(),
        replace_env=True,
        interactive=True,
    )
    repo.git("config", "remote.origin.fetch", "+refs/heads/*:refs/remotes/origin/*")
    if repo.history(limit=1):
        repo.fetch()


def commit_identity(repo):
    for field in ("name", "email"):
        key = "user." + field
        if not repo.git("config", "--get", key, check=False):
            value = input(f"Git commit {field} for this repository only (Enter to skip): ").strip()
            if value:
                require(value.isprintable() and len(value) <= 254, "Invalid Git identity")
                repo.git("config", "--local", key, value)


def configure_hostname(confirm):
    if not shutil.which("hostnamectl"):
        return
    current = run("hostnamectl", "--static", check=False).strip() or os.uname().nodename
    desired = input(f"Machine hostname [{current}] (Enter to keep): ").strip()
    if not desired or desired == current:
        return
    require(
        re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?", desired, re.ASCII),
        "Use letters, digits, and hyphens only (1-63 characters, no leading or trailing hyphen).",
    )
    confirm(f"Set system hostname to {desired}?")
    run("hostnamectl", "set-hostname", desired, interactive=True)


def checkout(repo, confirm):
    # A bare clone has no index. Materialize only reviewed paths from an immutable OID.
    target_oid = repo.head_oid()
    if not target_oid:
        return
    tree = zlist(repo.git_names("ls-tree", "-rz", target_oid, no_replace=True))
    require(len(tree) <= 10000, "Review this repository manually (over 10,000 entries).")
    files = []
    risk_entries = []
    shell_blob_oid = None
    for entry in tree:
        meta, path = entry.split("\t", 1)
        mode, _, obj_oid = meta.split(" ", 2)
        if mode == "160000" or repo.is_sensitive(path):
            print("Keep local:", repr(clean(path)))
            continue
        repo.check_file(path)
        require(
            not path.startswith(
                (
                    ".config/omasync/local.toml",
                    ".config/systemd/user/omasync.",
                    ".config/omarchy/plugins/braydonw.omasync/",
                )
            ),
            "Protected plugin configuration",
        )
        files.append(path)
        risk_entries.append((path, mode))
        if path == ".config/omarchy/shell.json":
            shell_blob_oid = obj_oid

    reviewed_sigs = {p: _worktree_signature(p) for p in files}
    orig_index_sha = repo.index_sha256()
    conflicts = [HOME / p for p in files if reviewed_sigs[p]["exists"]]
    warnings = secret_scan.high_risk_incoming_warnings(risk_entries)
    if shell_blob_oid is not None:
        res = repo.read_blobs([shell_blob_oid])
        if res["oversized"] or res["aggregate_exceeded"] or res["missing"] or res["non_blob"]:
            warnings.append(
                "Warning: incoming .config/omarchy/shell.json could not be inspected; "
                "verify braydonw.omasync remains on your bar."
            )
        else:
            shell_warn = secret_scan.check_shell_json_widget(res["blobs"].get(shell_blob_oid))
            if shell_warn:
                warnings.append(shell_warn)

    print(f"{len(files)} files, {len(conflicts)} conflicts. Review before trusting shell code.")
    for p in files:
        print("Back up +" if reviewed_sigs[p]["exists"] else "Restore  ", clean(p))
    for w in warnings:
        print(clean(w))
    if ".config/omasync/config.toml" in files:
        print(
            clean(repo.git("show", f"{target_oid}:.config/omasync/config.toml", no_replace=True)[:16000])
        )
    confirm("Trust this repository and restore the listed files?")

    recheck_sigs = {p: _worktree_signature(p) for p in files}
    require(
        recheck_sigs == reviewed_sigs,
        "Local destination files changed during review. Re-run setup to review conflicts again.",
    )
    dest = backup(conflicts)
    print("Backups:", clean(str(dest)))

    existing_files = [p for p in files if reviewed_sigs[p]["exists"]]
    new_files = [p for p in files if not reviewed_sigs[p]["exists"]]
    with tempfile.TemporaryDirectory(dir=repo.path) as tmp:
        priv_index = Path(tmp) / "index"
        repo.git("read-tree", target_oid, index=priv_index, no_replace=True)
        for entry in tree:
            meta, path = entry.split("\t", 1)
            if meta.startswith("160000") or repo.is_sensitive(path):
                repo.git("update-index", "--skip-worktree", "--", path, index=priv_index)
        require(
            {p: _worktree_signature(p) for p in files} == reviewed_sigs,
            "Local destination files changed before checkout. Re-run setup to review conflicts again.",
        )
        require(
            repo.index_sha256() == orig_index_sha,
            "Git index changed during setup review. Re-run setup.",
        )
        for start in range(0, len(new_files), 200):
            batch = new_files[start : start + 200]
            require(
                all(_worktree_signature(p) == reviewed_sigs[p] for p in batch),
                "Local destination files changed during checkout. Re-run setup to review conflicts again.",
            )
            # Never force-overwrite files that were reviewed as non-existent.
            repo.git("checkout-index", "--", *batch, index=priv_index, no_replace=True)
        for start in range(0, len(existing_files), 200):
            batch = existing_files[start : start + 200]
            require(
                all(_worktree_signature(p) == reviewed_sigs[p] for p in batch),
                "Local destination files changed during checkout. Re-run setup to review conflicts again.",
            )
            repo.git("checkout-index", "-f", "--", *batch, index=priv_index, no_replace=True)
        repo.replace_real_index_if_unchanged(priv_index, expected_sha256=orig_index_sha)


PREINSTALL_MARKER = HOME / ".local/state/omarchy/preinstalls-removed"
PREINSTALL_PACKAGES = (
    "aether",
    "cliamp",
    "libreoffice-fresh",
    "pinta",
    "obsidian",
    "omacut",
    "monologue",
    "omacalc",
    "omawrite",
    "hype",
    "signed",
    "fantasi",
    "flowtunes",
)


def _preinstalls_available():
    return bool(shutil.which("omarchy") and shutil.which("omarchy-remove-preinstalls"))


def remove_preinstalls_preview(which=None, *, fresh=None):
    conf = cfg.config(which)
    requested = bool(conf.get("setup", {}).get("remove_preinstalls", False))
    marker_exists = PREINSTALL_MARKER.exists()
    if fresh is None:
        fresh = not LOCAL.exists()
    available = _preinstalls_available()
    if not requested:
        status = "disabled"
    elif marker_exists:
        status = "already-removed"
    elif not fresh:
        status = "not-first-setup"
    elif not available:
        status = "unavailable"
    else:
        status = "ready"
    packages = ", ".join(PREINSTALL_PACKAGES)
    return {
        "action": "remove-preinstalls",
        "status": status,
        "requested": requested,
        "marker": str(PREINSTALL_MARKER),
        "marker_exists": marker_exists,
        "available": available,
        "would_run": status == "ready",
        "command": ["omarchy", "remove", "preinstalls"],
        "packages": list(PREINSTALL_PACKAGES),
        "warnings": [
            "Removes matching web shortcuts, including custom web apps, and their icons.",
            "Removes matching terminal shortcuts, including custom TUIs, and their icons. Some stock shortcuts and hotkeys change.",
            f"Omarchy may remove these packages (the list varies by release): {packages}.",
        ],
    }


def maybe_remove_preinstalls(which=None, *, fresh=None):
    preview = remove_preinstalls_preview(which, fresh=fresh)
    if not preview["would_run"]:
        if preview["requested"] and preview["status"] == "unavailable":
            print("Skipping preinstall removal: omarchy remove preinstalls is unavailable.")
        return preview
    print("Review Omarchy preinstall removal before installing saved preferences:")
    for warning in preview["warnings"]:
        print("  - " + clean(warning))
    print("  - Writes Omarchy's local preinstalls-removed marker so cleanup is not repeated.")
    prompt = (
        "Remove Omarchy preinstalls now? This can delete custom web apps, "
        "custom TUIs, their icons, and packages including " + ", ".join(PREINSTALL_PACKAGES) + "."
    )
    if not yes(clean(prompt)):
        print("Skipped Omarchy preinstall removal.")
        return {**preview, "status": "declined"}
    run("omarchy", "remove", "preinstalls", interactive=True)
    require(
        PREINSTALL_MARKER.exists(),
        "Preinstall removal was canceled or did not complete; no installs were started. "
        "Review ~/.local/state/omarchy/preinstalls-removed before retrying setup.",
    )
    print("Preinstalls removed. Recalculating the remaining plan before installs.")
    return {**preview, "status": "removed", "marker_exists": True, "would_run": False}


def wizard(confirm, choose, recover=None, *, trust_plugins=False):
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
                run(
                    "git",
                    "init",
                    "--bare",
                    "-b",
                    "main",
                    repo.path,
                    env=scrubbed_git_env(),
                    replace_env=True,
                )
            else:
                clone(repo, confirm)
    else:
        confirm(clean("Adopt existing repository " + str(repo.path) + "?"))
    require(
        run(
            "git",
            "--git-dir=" + str(repo.path),
            "rev-parse",
            "--is-bare-repository",
            env=scrubbed_git_env(),
            replace_env=True,
        )
        == "true",
        "Expected a bare repository.",
    )
    if not (repo.path / "index").exists() and repo.history(limit=1):
        checkout(repo, confirm)
    repo.prepare()
    commit_identity(repo)
    for src in (ROOT / "examples").glob("*.toml"):
        if src.name == "local.toml":
            continue  # Reference only. A missing local.toml marks a first setup.
        target = SHARED if src.name == "config.toml" else CONFIG / "profiles" / src.name
        if not target.exists():
            atomic(target, read(src))
    configure_hostname(confirm)
    laptop = any(Path("/sys/class/power_supply").glob("BAT*"))
    which = choice(
        "Machine profile", sorted(cfg.profiles(), key=lambda p: p != ("laptop" if laptop else "desktop"))
    )
    fresh_setup = not LOCAL.exists()
    if not LOCAL.exists():
        atomic(LOCAL, "version = 1\n")
    if repo.path != HOME / ".dotfiles":
        update(LOCAL, "repository", {"path": str(repo.path)})
    update(LOCAL, "machine", {"profile": which})
    interval = cfg.check_interval(cfg.config())
    remote = "remote checks off" if interval == "off" else f"fetch origin every {interval} if configured"
    if yes(f"Install the CLI, agent skill, and two-minute status timer ({remote})?"):
        integrate()
    if not (HOME / ".secrets.env").exists() and yes("Create an empty private ~/.secrets.env?"):
        atomic(HOME / ".secrets.env", "# Machine-local secrets\n", 0o600)
    if yes("Install Bash tab completion for omasync?"):
        rc = HOME / ".bashrc"
        line = '[ -r "$HOME/.config/omarchy/plugins/braydonw.omasync/shell.bash" ] && source "$HOME/.config/omarchy/plugins/braydonw.omasync/shell.bash"'
        if "plugins/braydonw.omasync/shell.bash" not in read(rc):
            backup([rc])
            atomic(rc, read(rc).rstrip() + "\n\n" + line + "\n")
    if not (CONFIG / "omarchy-baseline.json").exists():
        cfg.audit(True)
    maybe_remove_preinstalls(which, fresh=fresh_setup)
    print(
        "Track config.toml and profiles through Files > Untracked. Review sensitive paths before syncing."
    )
    return cfg.apply(which, confirm, choose, recover, trust_plugins=trust_plugins)

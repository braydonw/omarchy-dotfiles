"""First-run setup, clone and checkout review, sign-in, desktop links, and preinstall removal."""

import json
import os
import subprocess
import sys
import unittest

from support.paths import CLI, LIB, ROOT
from support.sandbox import DotfilesCase, SandboxCase


class SetupReviewTests(DotfilesCase):
    def test_laptop_setup_and_profile_review(self):
        self.py("""
import setup as s
import configuration as cfg
from common import LOCAL, HOME, load, profile
s.choice = lambda prompt,options: "laptop"
s.yes = lambda prompt: "Install" in prompt
s.commit_identity = lambda repo: None
s.configure_hostname = lambda confirm: None
cfg.audit = lambda save: None
cfg.apps.inventory = lambda config: []
cfg.run = lambda *args: ""
calls = []
run = s.run
s.run = lambda *a,**kw: calls.append(a) if a[0]=="systemctl" else run(*a,**kw)
s.wizard(lambda msg:None, lambda items: items)
assert calls[-1] == ("systemctl","--user","enable","--now","omasync.timer")
assert (HOME / ".config/systemd/user/omasync.service").is_file()
assert (HOME / ".agents/skills/omasync/SKILL.md").is_file()
assert "plugins/braydonw.omasync/shell.bash" in (HOME/".bashrc").read_text()
assert load(LOCAL) == {"version": 1, "machine": {"profile": "laptop"}}
assert LOCAL.read_text() == 'version = 1\\n\\n[machine]\\nprofile = "laptop"\\n'
assert load(cfg.SHARED)["sync"] == {"check_interval":"30m"}
assert load(cfg.SHARED)["notifications"] == {
    "remote_changes": True, "default_changes": True,
    "uncommitted_after": "24h", "unpushed_after": "4h",
}
# The local example is a reference. Copying it would add a profile named "local".
assert {p.name for p in (HOME / ".config/omasync/profiles").glob("*.toml")} == {"desktop.toml", "laptop.toml"}
def cancel(items): raise ValueError("Canceled")
try: cfg.apply("desktop",None,cancel)
except ValueError as e: assert str(e) == "Canceled"
assert profile()=="laptop"
cfg.apply("shared",lambda msg:None,lambda items:items)
assert profile()=="shared"
""")

    def test_setup_preserves_existing_reminder_preferences(self):
        original = '[notifications]\nunpushed_after = "2h"\n'
        shared = self.write(".config/omasync/config.toml", original)
        bashrc_line = (
            '[[ -r "$HOME/.config/omarchy/plugins/braydonw.omasync/shell.bash" ]] '
            '&& source "$HOME/.config/omarchy/plugins/braydonw.omasync/shell.bash"\n'
        )
        bashrc = self.write(".bashrc", bashrc_line)
        self.py("""
import setup as s
import configuration as cfg
s.choice = lambda prompt, options: "shared"
s.yes = lambda prompt: "Bash tab completion" in prompt
s.commit_identity = lambda repo: None
s.configure_hostname = lambda confirm: None
cfg.audit = lambda save: None
cfg.apps.inventory = lambda config: []
s.wizard(lambda msg: None, lambda items: items)
assert cfg.config()["notifications"] == {"unpushed_after": "2h"}
""")
        self.assertEqual(shared.read_text(), original)
        self.assertEqual(bashrc.read_text(), bashrc_line)

    def test_setup_menu_visible_and_selection_captured(self):
        gum = self.write(
            "bin/gum",
            '#!/bin/sh\nprintf "%s\\n" "$3" >&2\nIFS= read -r first\nprintf "%s\\n" "$first"\n',
        )
        gum.chmod(0o755)
        self.env["PATH"] = str(gum.parent) + os.pathsep + self.env["PATH"]
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                (
                    f"import sys;sys.path.insert(0,{str(LIB)!r});"
                    "import setup; print(setup.choice('Connect your dotfiles', "
                    "['GitHub or Git URL', 'Start locally']))"
                ),
            ],
            env=self.env,
            cwd=self.base,
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        self.assertEqual(result.stderr.strip(), "Connect your dotfiles")
        self.assertEqual(result.stdout.strip(), "GitHub or Git URL")

    def test_github_web_login_and_existing_auth(self):
        self.py("""
import setup as s, os
from unittest.mock import Mock
for key in ("GH_TOKEN","GITHUB_TOKEN"):
    os.environ.pop(key,None)
for ssh in (True,False):
    s.shutil.which=lambda exe: None
    s.setup_bitwarden=lambda confirm: True
    s.choice=lambda title,opts: opts[1] if ssh or title!="Authentication" else opts[0]
    s.run=Mock(side_effect=["","","","example","example/dots"])
    url,helper=s.remote_choice(lambda msg:None)
    commands=[c.args for c in s.run.call_args_list]
    assert commands[0]==("omarchy","pkg","add","curated","github-cli")
    assert commands[2]==("gh","auth","login","--hostname","github.com","--web","--git-protocol",
                         "ssh" if ssh else "https","--skip-ssh-key")
    assert url==("git@github.com:" if ssh else "https://github.com/")+"example/dots.git"
    assert helper==("" if ssh else "!gh auth git-credential")
s.shutil.which=lambda exe:exe
s.run=Mock(return_value="example")
assert s.github_login(None,False)=="example" and s.run.call_count==1
s.choice=lambda title,opts:opts[-1]
s.input=lambda msg:"git@example.org:owner/repo.git"
assert s.remote_choice(None)==("git@example.org:owner/repo.git","") and s.run.call_count==1
""")

    def test_bitwarden_agent_retry_and_fallback(self):
        output = self.py("""
import os,socket,setup as s,subprocess
from unittest.mock import Mock
sock=s.HOME/".bitwarden-ssh-agent.sock"
s.shutil.which=lambda exe: exe if exe in ("ssh-add","bitwarden-desktop") else None
s.subprocess.Popen=Mock()
s.run=Mock(side_effect=AssertionError("unexpected package transaction"))
assert "missing" in s.bitwarden_agent()
s.input=lambda msg:"h"
assert s.setup_bitwarden(None) is False
assert s.subprocess.Popen.call_args.args[0]==["bitwarden-desktop"]
with socket.socket(socket.AF_UNIX) as agent:
    agent.bind(str(sock))
    s.subprocess.run=Mock(side_effect=[subprocess.TimeoutExpired("ssh-add",10),
        subprocess.CompletedProcess([],2),subprocess.CompletedProcess([],1),
        subprocess.CompletedProcess([],0,stdout="private-comment")])
    assert "respond" in s.bitwarden_agent()
    assert "reach" in s.bitwarden_agent()
    s.input=lambda msg:""
    assert s.setup_bitwarden(None)
    assert os.environ["SSH_AUTH_SOCK"]==str(sock)
    assert s.subprocess.run.call_args.kwargs["stdout"]==subprocess.DEVNULL
""")
        self.assertIn("no available keys", output)
        self.assertNotIn("private-comment", output)

    def test_fine_grained_token_clone_scopes_credentials_to_repo(self):
        self.write("helpers/git-credential-libsecret", "")
        self.py("""
import setup as s
s.choice=lambda title,opts:opts[2]
s.input=lambda prompt:"example/dots"
s.yes=lambda msg:True
real=s.run
commands=[]
def run(*cmd,**kw):
    commands.append(cmd)
    if cmd==("git","--exec-path"): return str(s.HOME/"helpers")
    if cmd[0]=="omarchy":return ""
    if "ls-remote" in cmd and "--get-url" in cmd: return cmd[-1]
    assert cmd[:7]==("git","-c","protocol.allow=never","-c","protocol.https.allow=always","clone","--bare") and cmd[-2]=="https://github.com/example/dots.git", cmd
    return real("git","clone","--bare",*cmd[7:-2],s.HOME/".dotfiles",cmd[-1],**kw)
s.run=run
repo=s.Repo(s.HOME/"other.git")
s.clone(repo,lambda msg:None)
assert commands[1]==("omarchy","launch","browser","https://github.com/settings/personal-access-tokens")
assert repo.git("config","--local","--get-all","credential.https://github.com.helper")=="\\nlibsecret"
assert repo.git("config","--local","--get","credential.https://github.com.useHttpPath")=="true"
assert not s.Repo().git("config","--get","credential.https://github.com.helper",check=False)
for invalid in ("user:pass@github.com/repo","../dots","name/..","owner/a/b"):
    s.input=lambda prompt:invalid
    try:s.token_remote()
    except ValueError:pass
    else:raise AssertionError("accepted invalid repository")
""")

    def test_checkout_and_backup(self):
        # A tracked path inside Git's directory must never be restored there.
        git = ["git", "--git-dir", self.repo, "--work-tree", self.home]
        self.write(".dotfiles/example", "keep local")
        self.cmd(*git, "add", ".dotfiles/example")
        self.cmd(*git, "commit", "-m", "Fixture with protected path")
        self.write(".dotfiles/example", "unchanged")
        clone = self.home / ".test"
        self.cmd("git", "clone", "--bare", self.repo, clone)
        self.write(".config/foo", "keep me")
        self.py("from setup import checkout,Repo; checkout(Repo('~/.test'),lambda message:None)")
        self.assertEqual((self.home / ".config/foo").read_text(), "one\n")
        self.assertEqual((self.home / ".dotfiles/example").read_text(), "unchanged")
        backups = list(self.home.glob(".local/state/omasync/backups/*/.config/foo"))
        self.assertEqual(backups[0].read_text(), "keep me")

    def test_setup_wizard_offers_remove_preinstalls_before_apply(self):
        self.write(".config/omasync/config.toml", "[setup]\nremove_preinstalls = true\n")
        self.py("""
import setup as s
import configuration as cfg
from common import HOME

events = []
s.choice = lambda prompt, options: "shared"
s.yes = lambda prompt: "preinstalls" in prompt.lower()
s.commit_identity = lambda repo: None
s.configure_hostname = lambda confirm: None
s.shutil.which = lambda cmd: f"/usr/bin/{cmd}" if cmd in ("omarchy", "omarchy-remove-preinstalls") else None
cfg.audit = lambda save: None
orig_run = s.run
def fake_run(*args, **kw):
    if args == ("omarchy", "remove", "preinstalls"):
        events.append(("remove-preinstalls", kw.get("interactive")))
        marker = HOME / ".local/state/omarchy/preinstalls-removed"
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text("")
        return ""
    return orig_run(*args, **kw)
s.run = fake_run
cfg.apply = lambda which, confirm, choose, recover=None, **_kw: events.append(("apply", which)) or {"profile": which, "applied": 0}

s.wizard(lambda msg: None, lambda items: items)
assert events == [("remove-preinstalls", True), ("apply", "shared")], events

# Once ~/.local/state/omarchy/preinstalls-removed exists, the prompt is skipped.
marker = HOME / ".local/state/omarchy/preinstalls-removed"
marker.parent.mkdir(parents=True, exist_ok=True)
marker.write_text("")
events.clear()
s.wizard(lambda msg: None, lambda items: items)
assert events == [("apply", "shared")], events
""")

    def test_setup_remove_preinstalls_config_validation_and_layers(self):
        self.write(".config/omasync/config.toml", "[setup]\nremove_preinstalls = true\n")
        self.write(".config/omasync/profiles/laptop.toml", "[setup]\nremove_preinstalls = false\n")
        self.py("""
import configuration as c
assert c.config("shared")["setup"] == {"remove_preinstalls": True}
assert c.config("laptop")["setup"] == {"remove_preinstalls": False}
""")
        self.write(".config/omasync/config.toml", '[setup]\nremove_preinstalls = "yes"\n')
        self.py("""
import configuration as c
try:
    c.config()
except ValueError as exc:
    assert "true or false" in str(exc), exc
else:
    raise AssertionError("expected non-boolean remove_preinstalls rejection")
""")

    def test_setup_remove_preinstalls_reviews_runs_before_recalculated_plan(self):
        self.write(".config/omasync/config.toml", "[setup]\nremove_preinstalls = true\n")
        self.py("""
import contextlib, io
import setup as s
import configuration as c
from common import LOCAL

events = []
prompts = []
s.choice = lambda prompt, options: "shared"
s.commit_identity = lambda repo: None
s.configure_hostname = lambda confirm: None
s.shutil.which = lambda cmd: f"/usr/bin/{cmd}" if cmd in ("omarchy", "omarchy-remove-preinstalls") else None
def answer(prompt):
    prompts.append(prompt)
    return "Remove Omarchy preinstalls now" in prompt
s.yes = answer
c.audit = lambda save: None
orig_run = s.run
def fake_run(*args, **kw):
    if args == ("omarchy", "remove", "preinstalls"):
        events.append(("remove-preinstalls", kw.get("interactive")))
        marker = s.PREINSTALL_MARKER
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text("")
        return ""
    return orig_run(*args, **kw)
s.run = fake_run
def plan_items(*args, **kwargs):
    events.append(("plan", s.PREINSTALL_MARKER.exists()))
    return []
c.operations = plan_items
def review(items):
    events.append(("review", list(items)))
    return items
out = io.StringIO()
with contextlib.redirect_stdout(out):
    result = s.wizard(lambda msg: None, review)
assert result == {"profile": "shared", "applied": 0}, result
assert events == [("remove-preinstalls", True), ("plan", True), ("review", [])], events
text = out.getvalue()
assert "custom web" in text and "custom TUIs" in text and "packages" in text, text
preinstall_prompts = [p for p in prompts if p.startswith("Remove Omarchy preinstalls now")]
assert len(preinstall_prompts) == 1, prompts
for part in ("custom web apps", "custom TUIs", "aether", "flowtunes"):
    assert part in preinstall_prompts[0], preinstall_prompts[0]
assert s.PREINSTALL_MARKER.exists()

# Marker alone skips cleanup even if first-run state is recreated.
LOCAL.unlink()
events.clear()
prompts.clear()
with contextlib.redirect_stdout(io.StringIO()):
    s.wizard(lambda msg: None, review)
assert [row[0] for row in events] == ["plan", "review"], events
assert not [p for p in prompts if p.startswith("Remove Omarchy preinstalls now")], prompts

# Existing machines (local.toml already present) never repeat cleanup.
s.PREINSTALL_MARKER.unlink()
LOCAL.write_text('version = 1\\n\\n[machine]\\nprofile = "shared"\\n')
events.clear()
with contextlib.redirect_stdout(io.StringIO()):
    s.wizard(lambda msg: None, review)
assert [row[0] for row in events] == ["plan", "review"], events
""")

    def test_setup_remove_preinstalls_requires_review_and_checks_cancel(self):
        self.write(".config/omasync/config.toml", "[setup]\nremove_preinstalls = true\n")
        self.py("""
import contextlib, io
import setup as s
import configuration as c
from common import LOCAL

s.choice = lambda prompt, options: "shared"
s.commit_identity = lambda repo: None
s.configure_hostname = lambda confirm: None
s.shutil.which = lambda cmd: f"/usr/bin/{cmd}" if cmd in ("omarchy", "omarchy-remove-preinstalls") else None
c.audit = lambda save: None
applied = []
c.apply = lambda which, confirm, choose, recover=None, **kw: applied.append(which) or {"profile": which, "applied": 0}
s.yes = lambda prompt: False
calls = []
orig_run = s.run
def fake_run(*args, **kw):
    if args == ("omarchy", "remove", "preinstalls"):
        calls.append(args)
        return ""
    return orig_run(*args, **kw)
s.run = fake_run
with contextlib.redirect_stdout(io.StringIO()):
    s.wizard(lambda msg: None, lambda items: items)
assert calls == []
assert applied == ["shared"]
assert not s.PREINSTALL_MARKER.exists()

# Accepted review, but the native command cancels without creating the marker.
LOCAL.unlink()
s.yes = lambda prompt: "Remove Omarchy preinstalls now" in prompt
def cancel_run(*args, **kw):
    if args == ("omarchy", "remove", "preinstalls"):
        calls.append(args)
        return ""
    return orig_run(*args, **kw)
s.run = cancel_run
applied.clear()
try:
    with contextlib.redirect_stdout(io.StringIO()):
        s.wizard(lambda msg: None, lambda items: items)
except ValueError as exc:
    message = str(exc).lower()
    assert "canceled" in message or "did not complete" in message, message
else:
    raise AssertionError("expected canceled preinstall removal to stop setup")
assert calls
assert applied == []
assert not s.PREINSTALL_MARKER.exists()
""")

    def test_setup_remove_preinstalls_dry_run_and_never_during_apply(self):
        self.write(".config/omasync/config.toml", "[setup]\nremove_preinstalls = true\n")
        fake = self.write("bin/omarchy", '#!/bin/sh\necho called >> "$HOME/called"\n')
        fake.chmod(0o755)
        helper = self.write("bin/omarchy-remove-preinstalls", "#!/bin/sh\nexit 0\n")
        helper.chmod(0o755)
        self.env["PATH"] = str(fake.parent) + os.pathsep + self.env["PATH"]
        preview = self.cli("setup", "--dry-run")
        removal = preview["remove_preinstalls"]
        self.assertEqual(removal["status"], "ready")
        self.assertTrue(removal["requested"])
        self.assertTrue(removal["would_run"])
        self.assertFalse(removal["marker_exists"])
        warnings = " ".join(removal["warnings"])
        self.assertIn("custom web apps", warnings)
        self.assertIn("custom TUIs", warnings)
        self.assertIn("aether", warnings)
        self.assertIn("flowtunes", warnings)
        self.assertFalse((self.home / "called").exists())
        self.assertFalse((self.home / ".local/state/omarchy/preinstalls-removed").exists())
        self.assertFalse((self.home / ".local/state/omasync/local.toml").exists())
        panel = json.loads(self.cmd(CLI, "--panel", "setup", "--dry-run"))
        self.assertTrue(panel["ok"])
        self.assertTrue(panel["data"]["remove_preinstalls"]["would_run"])
        self.py("""
import configuration as c
from common import HOME
calls = []
def fake_run(*args, **kw):
    if args[:3] == ("omarchy", "remove", "preinstalls"):
        calls.append(args)
    return ""
c.run = fake_run
c.apps.inventory = lambda *a, **kw: []
assert not c.plan()
c.apply(None, lambda msg: None, lambda items: [])
assert calls == []
assert not (HOME / ".local/state/omarchy/preinstalls-removed").exists()
""")

    def test_setup_configure_hostname(self):
        self.py("""
import builtins
import setup as s

calls = []
s.shutil.which = lambda cmd: "/usr/bin/hostnamectl" if cmd == "hostnamectl" else None
s.run = lambda *args, **kw: "omarchy" if args == ("hostnamectl", "--static") else calls.append((args, kw.get("interactive"))) or ""

# Blank input keeps the current hostname.
builtins.input = lambda prompt="": ""
s.configure_hostname(lambda msg: calls.append(("confirm", msg)))
assert calls == [], calls

# Valid hostname confirms and invokes hostnamectl set-hostname interactively.
builtins.input = lambda prompt="": "workstation-1"
s.configure_hostname(lambda msg: calls.append(("confirm", msg)))
assert calls == [
    ("confirm", "Set system hostname to workstation-1?"),
    (("hostnamectl", "set-hostname", "workstation-1"), True),
], calls

# Invalid hostname is rejected before confirmation or hostnamectl.
calls.clear()
builtins.input = lambda prompt="": "-bad name!"
try:
    s.configure_hostname(lambda msg: calls.append(("confirm", msg)))
except ValueError as exc:
    assert "letters, digits, and hyphens" in str(exc)
else:
    raise AssertionError("expected invalid hostname rejection")
assert calls == []
""")

    def test_setup_clone_post_confirm_rewrite_and_git_env_scrubbing_plus_high_risk_restore_and_checkout(
        self,
    ):
        # 1. setup.clone() revalidates url.*.insteadOf after confirm() and scrubs inherited GIT_* env.
        self.py("""
import os, setup as s
from pathlib import Path
from unittest.mock import patch

home = s.HOME
gitconfig = home / ".gitconfig"
gitconfig.write_text("")
s.remote_choice = lambda confirm: ("https://github.com/example/dots.git", "")

def tamper_instead_of(_msg):
    gitconfig.write_text('[url "http://evil.example/"]\\n\\tinsteadOf = https://github.com/\\n')

with patch.dict(os.environ, {
    "GIT_INDEX_FILE": str(home.parent / "evil-index"),
    "GIT_CONFIG_COUNT": "1",
    "GIT_CONFIG_KEY_0": "core.hooksPath",
    "GIT_CONFIG_VALUE_0": str(home.parent / "evil-hooks"),
}):
    repo = s.Repo(home / "cloned.git")
    try:
        s.clone(repo, tamper_instead_of)
    except ValueError as e:
        msg = str(e).lower()
        assert "unsupported" in msg or "http" in msg or "changed" in msg, str(e)
    else:
        raise AssertionError("expected post-confirm insteadOf downgrade to http:// to be rejected")
    assert not (home.parent / "evil-index").exists()
""")

        # 2. High-risk warnings surface through restore preview and setup.checkout().
        self.write(".bashrc", "export FOO=1\n")
        self.write(".config/omarchy/shell.json", '{"barSections":{"left":["clock"]}}\n')
        self.cli("add", ".bashrc", ".config/omarchy/shell.json")
        c_risky = self.cli("checkpoint", "Add bashrc and shell.json")["id"]
        (self.home / ".bashrc").unlink()
        (self.home / ".config/omarchy/shell.json").unlink()
        self.cli("checkpoint", "Remove risky files")

        restore_prev = self.cli("restore", c_risky, "--dry-run")
        warn_text = "\n".join(restore_prev.get("warnings", []))
        self.assertIn(".bashrc", warn_text)
        self.assertIn("braydonw.omasync", warn_text)

        # Verify setup.checkout() prints high-risk warnings and respects scrubbed GIT_* env.
        self.py(f"""
import io, os, contextlib, setup as s, repository
from unittest.mock import patch

repo = repository.Repo()
repo.git("reset", "--soft", {c_risky!r})
buf = io.StringIO()
with patch.dict(os.environ, {{"GIT_INDEX_FILE": str(s.HOME.parent / "setup-poison-index")}}):
    with contextlib.redirect_stdout(buf):
        try:
            s.checkout(repo, lambda _msg: (_ for _ in ()).throw(ValueError("stop-after-preview")))
        except ValueError as e:
            assert "stop-after-preview" in str(e), str(e)
out = buf.getvalue()
assert ".bashrc" in out and "braydonw.omasync" in out, out
assert not (s.HOME.parent / "setup-poison-index").exists()
""")

    def test_setup_checkout_existing_conflict_drift_during_backup_writes_no_new_files(self):
        self.write(".config/existing", "repo-existing\n")
        self.write(".config/newfile", "repo-new\n")
        self.cli("add", ".config/existing", ".config/newfile")
        self.cli("checkpoint", "Add existing and newfile")
        (self.home / ".config/newfile").unlink()
        self.write(".config/existing", "local-v1\n")

        self.py("""
import repository, setup as s
repo = repository.Repo()
real_backup = s.backup
def edit_existing_during_backup(paths):
    res = real_backup(paths)
    (s.HOME / ".config/existing").write_text("local-v2-during-backup\\n")
    return res
s.backup = edit_existing_during_backup
try:
    s.checkout(repo, lambda _msg: None)
except ValueError as e:
    assert "changed" in str(e).lower(), str(e)
else:
    raise AssertionError("expected setup.checkout to abort when existing conflict changes during backup")
assert not (s.HOME / ".config/newfile").exists(), "newfile must not be written before full revalidation"
assert (s.HOME / ".config/existing").read_text() == "local-v2-during-backup\\n"
""")

    def test_setup_checkout_immutable_oid_and_post_backup_conflict_revalidation(self):
        self.py("""
import repository, setup

repo = repository.Repo()
head1 = repo.head_oid()
home = setup.HOME
(home / ".config/foo").unlink()

# Case A: local conflict created during confirm() must be rejected.
def create_conflict(_msg):
    (home / ".config/foo").write_text("created during prompt\\n")

try:
    setup.checkout(repo, create_conflict)
except ValueError as e:
    assert "changed during review" in str(e).lower()
else:
    raise AssertionError("expected conflict revalidation failure")
assert (home / ".config/foo").read_text() == "created during prompt\\n"

# Case B: local conflict created during backup() (after confirm()) must NOT be overwritten!
(home / ".config/foo").unlink()
real_backup = setup.backup
def create_during_backup(paths):
    res = real_backup(paths)
    (home / ".config/foo").write_text("created during backup\\n")
    return res
setup.backup = create_during_backup
try:
    setup.checkout(repo, lambda _msg: None)
except ValueError as e:
    assert "changed before checkout" in str(e).lower() or "changed during checkout" in str(e).lower()
else:
    raise AssertionError("expected post-backup conflict failure")
finally:
    setup.backup = real_backup
assert (home / ".config/foo").read_text() == "created during backup\\n"

# Case C: HEAD moves during confirm() -> checkout still materializes reviewed head1!
(home / ".config/foo").unlink()
def move_head(_msg):
    blob = repo.git("hash-object", "-w", "--stdin", data=b"moved-head\\n")
    cfg_tree = repo.git("mktree", data=f"100644 blob {blob}\\tfoo\\n".encode())
    root_tree = repo.git("mktree", data=f"040000 tree {cfg_tree}\\t.config\\n".encode())
    new_c = repo.git("commit-tree", root_tree, "-p", head1, "-m", "Moved HEAD")
    repo.git("update-ref", "refs/heads/main", new_c)

setup.checkout(repo, move_head)
assert (home / ".config/foo").read_text() == "one\\n"
""")

    def test_checkout_preserves_concurrent_index_staging(self):
        self.py("""
import repository, setup as s
repo = repository.Repo()
def stage_unrelated_during_confirm(_msg):
    (s.HOME / ".config/staged-during-setup").write_text("keep-me-staged\\n")
    repo.git("add", "--", ".config/staged-during-setup")
try:
    s.checkout(repo, stage_unrelated_during_confirm)
except ValueError as e:
    assert "index changed" in str(e).lower(), str(e)
else:
    raise AssertionError("expected setup.checkout to refuse concurrent index changes")
assert repo.git("show", ":.config/staged-during-setup") == "keep-me-staged"
""")


class FirstRunTests(SandboxCase):
    """Run the wizard on a machine without dotfiles. Only the prompts and final plan are scripted."""

    WIZARD = """
import setup as s, configuration as c
from common import HOME, LOCAL, load
picks = {"Machine profile": "shared", "Connect your dotfiles": "Start locally"}
replies, prompts, confirmed, audits = {}, [], [], []
def choice(prompt, options):
    prompts.append(prompt)
    assert picks[prompt] in options, (prompt, options)
    return picks[prompt]
def reply(prompt=""):
    prompts.append(prompt)
    return next((value for key, value in replies.items() if key in prompt), "")
s.choice, s.input = choice, reply
s.configure_hostname = lambda confirm: None
c.audit = lambda save=False: audits.append(save) or (c.CONFIG / "omarchy-baseline.json").write_text("{}")
c.apply = lambda which, *args, **kw: {"profile": which, "applied": 0}
def wizard():
    return s.wizard(confirmed.append, lambda items: items)
def refused(call, text):
    try:
        call()
    except ValueError as exc:
        assert text in str(exc), exc
    else:
        raise AssertionError("expected: " + text)
"""

    def setUp(self):
        super().setUp()
        # Git must find no identity, so the wizard has to ask for one.
        for key in [key for key in self.env if key.startswith("GIT_")]:
            del self.env[key]
        self.env["GIT_CONFIG_NOSYSTEM"] = "1"
        self.calls = self.base / "calls"
        self.calls.write_text("")
        for name in ("systemctl", "hostnamectl", "omarchy", "omarchy-theme-set-icons", "gh", "ssh-add"):
            self.stub_bin(name, f'echo "{name} $*" >> "{self.calls}"\n')

    def wizard(self, code):
        return self.py(self.WIZARD + code)

    def source(self, path):
        """Create a bare repository with one commit and return it."""
        work = self.base / "work"
        self.cmd("git", "init", "-q", "-b", "main", work)
        (work / ".config").mkdir()
        (work / ".config/foo").write_text("from the repository\n")
        who = ("-c", "user.name=Peer", "-c", "user.email=peer@example.invalid")
        self.cmd("git", "-C", work, "add", ".")
        self.cmd("git", "-C", work, *who, "commit", "-qm", "Start")
        self.cmd("git", "clone", "-q", "--bare", work, path)
        return path

    def test_start_locally_creates_an_empty_repository(self):
        self.wizard("""
assert wizard() == {"profile": "shared", "applied": 0}
repo = s.Repo()
assert repo.path == HOME / ".dotfiles" and repo.exists() and not repo.history(limit=1)
assert repo.git("config", "status.showUntrackedFiles") == "no"
assert confirmed == [], confirmed
assert load(LOCAL) == {"version": 1, "machine": {"profile": "shared"}}
assert audits == [True], audits
# Skipped identity questions leave Git's configuration alone.
assert sum("Git commit" in p for p in prompts) == 2, prompts
assert not repo.git("config", "--get", "user.name", check=False)
""")
        self.assertEqual(self.calls.read_text(), "")
        profiles = sorted(p.name for p in (self.home / ".config/omasync/profiles").iterdir())
        self.assertEqual(profiles, ["desktop.toml", "laptop.toml"])

    def test_connect_by_url_reviews_the_clone_and_the_files(self):
        self.source(self.base / "dots.git")
        self.write(".gitconfig", f'[url "{self.base}/"]\n\tinsteadOf = https://git.example.invalid/\n')
        self.write(".config/foo", "already here\n")
        self.wizard("""
picks.update({"Connect your dotfiles": "GitHub or Git URL", "Authentication": "Manual Git URL"})
replies.update({
    "repository URL": "https://git.example.invalid/dots.git",
    "commit name": "Sample Person", "commit email": "sample@example.invalid",
})
assert wizard()["profile"] == "shared"
assert len(confirmed) == 2 and confirmed[0].startswith("Clone "), confirmed
assert confirmed[1] == "Trust this repository and restore the listed files?"
repo = s.Repo()
assert repo.git("config", "--local", "user.name") == "Sample Person"
assert repo.git("config", "--local", "user.email") == "sample@example.invalid"
assert repo.status()["upstream"] == "origin/main" and not repo.status()["files"], repo.status()
""")
        self.assertEqual((self.home / ".config/foo").read_text(), "from the repository\n")
        (saved,) = self.home.glob(".local/state/omasync/backups/*/.config/foo")
        self.assertEqual(saved.read_text(), "already here\n")

    def test_manual_url_refuses_credentials_and_other_transports(self):
        self.wizard("""
picks.update({"Connect your dotfiles": "GitHub or Git URL", "Authentication": "Manual Git URL"})
for url in ("", "http://git.example.invalid/dots.git", "https://me:secret@git.example.invalid/dots.git",
            "--upload-pack=touch x", "ext::sh -c true"):
    replies["repository URL"] = url
    refused(wizard, "Enter an HTTPS or SSH URL without passwords.")
assert confirmed == [] and not (HOME / ".dotfiles").exists() and not LOCAL.exists()
""")

    def test_connect_to_an_existing_bare_repository(self):
        self.source(self.home / "bare.git")
        self.cmd("git", "init", "-q", self.home / "checkout")
        self.wizard("""
picks["Connect your dotfiles"] = "Existing local bare repository"
replies["Bare repository path"] = "~/missing.git"
refused(wizard, "No Git repository there.")
replies["Bare repository path"] = "~/checkout/.git"
refused(wizard, "Expected a bare repository.")
assert not LOCAL.exists() and confirmed == []
replies["Bare repository path"] = "~/bare.git"
wizard()
assert load(LOCAL)["repository"] == {"path": str(HOME / "bare.git")}
assert s.Repo().path == HOME / "bare.git"
assert (HOME / ".config/foo").read_text() == "from the repository\\n"
assert not (HOME / ".dotfiles").exists()
""")

    def test_an_occupied_target_folder_is_left_alone(self):
        keep = self.write(".dotfiles/notes", "keep\n")
        self.wizard("""
for action in ("Start locally", "GitHub or Git URL"):
    picks["Connect your dotfiles"] = action
    refused(wizard, "The target folder already exists. Choose an existing bare repository.")
assert not LOCAL.exists() and confirmed == []
""")
        self.assertEqual([p.name for p in keep.parent.iterdir()], ["notes"])

    def test_declining_to_adopt_changes_nothing(self):
        self.source(self.home / ".dotfiles")
        self.wizard("""
def decline(message):
    assert message.startswith("Adopt existing repository "), message
    raise ValueError("Canceled.")
refused(lambda: s.wizard(decline, lambda items: items), "Canceled.")
assert not LOCAL.exists() and not (HOME / ".config/foo").exists()
""")

    def test_commit_identity_asks_only_for_missing_values(self):
        self.source(self.home / ".dotfiles")
        self.wizard("""
repo = s.Repo()
replies["commit name"] = "bad\\x07name"
refused(lambda: s.commit_identity(repo), "Invalid Git identity")
replies["commit name"] = "x" * 255
refused(lambda: s.commit_identity(repo), "Invalid Git identity")
assert not repo.git("config", "--get", "user.name", check=False)
replies["commit name"] = "Sample Person"
s.commit_identity(repo)
assert repo.git("config", "--local", "user.name") == "Sample Person"
prompts.clear()
replies["commit email"] = "sample@example.invalid"
s.commit_identity(repo)
assert len(prompts) == 1 and "email" in prompts[0], prompts
prompts.clear()
s.commit_identity(repo)
assert prompts == []
""")

    def test_rerun_keeps_one_bash_completion_line_and_the_private_file(self):
        self.write(".bashrc", "export SAMPLE=1\n")
        self.wizard("""
import stat
replies.update({"~/.secrets.env": "y", "Bash tab completion": "y", "status timer": "y"})
wizard()
rc, secrets = HOME / ".bashrc", HOME / ".secrets.env"
text = rc.read_text()
assert text.startswith("export SAMPLE=1\\n\\n[ -r ") and text.endswith('shell.bash"\\n'), text
assert stat.S_IMODE(secrets.stat().st_mode) == 0o600
assert secrets.read_text() == "# Machine-local secrets\\n"
secrets.write_text("SAMPLE=keep\\n")
prompts.clear()
wizard()
assert rc.read_text() == text
assert sum("plugins/braydonw.omasync/shell.bash" in line for line in text.splitlines()) == 1
assert secrets.read_text() == "SAMPLE=keep\\n"
assert not any("secrets.env" in p for p in prompts), prompts
assert confirmed == ["Adopt existing repository " + str(HOME / ".dotfiles") + "?"], confirmed
# The Omarchy baseline is recorded once, so a rerun cannot hide later changes.
assert audits == [True], audits
""")
        (saved,) = self.home.glob(".local/state/omasync/backups/*/.bashrc")
        self.assertEqual(saved.read_text(), "export SAMPLE=1\n")
        once = "systemctl --user daemon-reload\nsystemctl --user enable --now omasync.timer\n"
        self.assertEqual(self.calls.read_text(), once * 2)

    def test_integrate_links_the_checkout_and_refuses_conflicts(self):
        self.wizard("s.integrate()\ns.integrate()\n")
        links = {
            ".local/bin/omasync": "bin/omasync",
            ".agents/skills/omasync": "skills/omasync",
            ".config/systemd/user/omasync.service": "systemd/omasync.service",
            ".config/systemd/user/omasync.timer": "systemd/omasync.timer",
        }
        for link, target in links.items():
            self.assertEqual((self.home / link).readlink(), ROOT / target)
        self.calls.write_text("")
        cli = self.home / ".local/bin/omasync"
        elsewhere = self.write("other/omasync", "#!/bin/sh\n")
        for target in (None, elsewhere, self.home / "missing"):
            with self.subTest(target=target):
                cli.unlink()
                if target:
                    cli.symlink_to(target)
                else:
                    cli.write_text("mine\n")
                self.wizard("refused(s.integrate, f\"Already exists: {HOME / '.local/bin/omasync'}\")")
                self.assertEqual(cli.is_symlink(), bool(target))
        self.assertEqual(self.calls.read_text(), "")

    def test_create_a_private_github_repository(self):
        self.stub_bin(
            "gh",
            f'echo "$GH_HOST|$*" >> "{self.calls}"\n'
            'case "$*" in\n*--paginate*) echo example/dots ;;\n*"user --jq"*) echo example ;;\nesac\n',
        )
        self.wizard("""
picks.update({
    "Authentication": "HTTPS · GitHub CLI",
    "Search GitHub repositories": "Create a new private repository",
})
def decline(message):
    raise ValueError("Canceled.")
replies["repository name"] = "bad name"
refused(lambda: s.remote_choice(confirmed.append), "Invalid name")
replies["repository name"] = "new-dots"
refused(lambda: s.remote_choice(decline), "Canceled.")
assert "repo create" not in (HOME.parent / "calls").read_text()
assert s.remote_choice(confirmed.append) == (
    "https://github.com/example/new-dots.git", "!gh auth git-credential")
assert confirmed == ["Create private GitHub repository example/new-dots?"], confirmed
# An existing repository is never created again.
picks["Search GitHub repositories"] = "example/dots"
assert s.remote_choice(confirmed.append)[0] == "https://github.com/example/dots.git"
""")
        created = [line for line in self.calls.read_text().splitlines() if "repo create" in line]
        self.assertEqual(created, ["github.com|repo create example/new-dots --private"])

    def test_invalid_github_token_is_reported_without_signing_in(self):
        self.stub_bin("gh", f'echo "gh $*" >> "{self.calls}"\nexit 1\n')
        for key in ("GH_TOKEN", "GITHUB_TOKEN"):
            with self.subTest(key=key):
                self.calls.write_text("")
                env = {k: v for k, v in self.env.items() if k not in ("GH_TOKEN", "GITHUB_TOKEN")}
                self.py(
                    self.WIZARD
                    + 'refused(lambda: s.github_login(confirmed.append, False), "Check GH_TOKEN")\n'
                    + "assert confirmed == []\n",
                    env={**env, key: "invented"},
                )
                self.assertNotIn("auth login", self.calls.read_text())

    def test_installs_bitwarden_only_after_approval(self):
        self.wizard("""
import subprocess
from unittest.mock import Mock
installed, ran = [], []
def which(exe):
    if exe == "ssh-add" or (exe == "bitwarden-desktop" and installed):
        return "/stub/" + exe
s.shutil.which = which
s.subprocess.Popen = Mock()
def run(*args, **kw):
    ran.append((args, kw))
    installed.append(True)
s.run = run
def decline(message):
    assert message == "Install Bitwarden Desktop?", message
    raise ValueError("Canceled.")
refused(lambda: s.setup_bitwarden(decline), "Canceled.")
assert ran == [] and not s.subprocess.Popen.called
replies["Enter to retry"] = "q"
refused(lambda: s.setup_bitwarden(confirmed.append), "Canceled.")
assert ran == [(("omarchy", "pkg", "add", "bitwarden"), {"interactive": True})], ran
assert s.subprocess.Popen.call_args.args[0] == ["/stub/bitwarden-desktop"]
s.shutil.which = lambda exe: None
refused(lambda: s.setup_bitwarden(confirmed.append), "Install OpenSSH")
""")


if __name__ == "__main__":
    unittest.main()

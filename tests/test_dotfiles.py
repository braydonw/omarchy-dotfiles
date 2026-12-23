"""All writes and Git operations stay inside a disposable HOME."""

import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "bin/dotfiles"


class Dotfiles(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.home = self.base / "home"
        self.home.mkdir()
        self.repo = self.home / ".dotfiles"
        self.env = {
            **os.environ,
            "HOME": str(self.home),
            "XDG_CONFIG_HOME": str(self.home / ".config"),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_AUTHOR_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "test@example.invalid",
            "GIT_COMMITTER_NAME": "Test",
            "GIT_COMMITTER_EMAIL": "test@example.invalid",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        self.cmd("git", "init", "--bare", "-b", "main", self.repo)
        self.write(".config/foo", "one\n")
        self.cli("add", ".config/foo")
        self.initial = self.cli("checkpoint", "First")["id"]

    def cmd(self, *cmd, fail=False):
        p = subprocess.run(
            cmd, check=False, cwd=self.base, env=self.env, text=True, capture_output=True, timeout=20
        )
        self.assertEqual(bool(p.returncode), fail, p.stdout + p.stderr)
        return p.stdout

    def cli(self, *args, fail=False):
        return json.loads(self.cmd(CLI, "--json", *args, fail=fail))

    def py(self, code):
        return self.cmd(
            sys.executable, "-c", f"import sys;sys.path.insert(0,{str(ROOT / 'lib')!r});" + code
        )

    def write(self, path, data):
        f = self.home / path
        f.parent.mkdir(exist_ok=True, parents=True)
        f.write_text(data)
        return f

    def test_checkpoint_restore_keeps_history(self):
        f = self.write(".config/foo", "two")
        self.write(".config/new", "untracked")
        self.cli("checkpoint", "<img src='bad'>")
        self.assertIn("+two", self.cli("compare", self.initial))
        self.assertEqual(self.cli("history")[0]["name"].split(" ", 2)[2], "<img src='bad'>")
        self.cli("restore", self.initial, "--yes")
        self.assertEqual(f.read_text(), "one\n")
        self.assertEqual(len(self.cli("history")), 3)
        self.assertEqual(len(self.cli("tracked")), 1)
        self.assertEqual(self.cli("status")["files"], [])
        f.write_text("uncommitted")
        self.cli("restore", self.initial, "--yes", fail=True)
        self.assertEqual(f.read_text(), "uncommitted")

    def test_file_operations(self):
        key = ".config/a [x] & spaces"
        f = self.write(key, "x")
        self.cli("add", key)
        self.cli("unstage", key)
        self.cli("ignore", key)
        row = next(r for r in self.cli("ignored") if r["name"] == key)
        self.assertIn(".gitignore:", row["rule"])
        self.cli("unignore", key)
        self.cli("stage", key)
        self.cli("commit", "--staged")
        self.cli("untrack", key)
        self.assertTrue(f.exists())
        self.assertEqual(self.cli("status")["files"][0]["code"], "D ")

    def test_protected(self):
        for path in (
            ".secrets.env",
            ".ssh/id_rsa",
            ".config/gh/hosts.yml",
            ".config/Bitwarden CLI/data.json",
            ".config/mise/conf.d/bw-dotfiles-bitwarden.toml",
            ".config/dotfiles/local.toml",
        ):
            self.write(path, "# private")
            self.cli("add", path, fail=True)
        for path in ("../outside", ".config", ".dotfiles/config", "/etc/passwd", "."):
            self.cli("add", path, fail=True)
        (self.home / "outside").symlink_to(self.base)
        self.cli("add", "outside/test", fail=True)
        self.write("oops", "-----BEGIN OPENSSH PRIVATE KEY-----")
        self.cli("add", "oops", fail=True)
        self.assertEqual(self.cli("status")["files"], [])

    def test_sync_and_divergence(self):
        remote = self.base / "origin"
        other = self.base / "laptop"
        self.cmd("git", "init", "--bare", "-b", "main", remote)
        self.cmd("git", "--git-dir", self.repo, "remote", "add", "origin", remote)
        self.cli("push", "--yes")
        self.cmd("git", "clone", remote, other)
        f = other / ".config/foo"
        f.write_text("remote")
        self.cmd("git", "-C", other, "commit", "-am", "laptop")
        self.cmd("git", "-C", other, "push")
        self.assertEqual(self.cli("fetch")["behind"], 1)
        self.cli("pull", "--yes")
        self.assertEqual((self.home / ".config/foo").read_text(), "remote")
        f.write_text("again")
        self.cmd("git", "-C", other, "commit", "-am", "another")
        self.cmd("git", "-C", other, "push")
        self.write(".config/foo", "desktop")
        self.cli("commit")
        self.cli("sync", "--yes", fail=True)
        self.assertEqual((self.home / ".config/foo").read_text(), "desktop")
        self.assertEqual(self.cli("status")["ahead"], 1)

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
                    f"import sys;sys.path.insert(0,{str(ROOT / 'lib')!r});"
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
    assert cmd[:3]==("git","clone","--bare") and cmd[-2]=="https://github.com/example/dots.git"
    return real(*cmd[:-2],s.HOME/".dotfiles",cmd[-1],**kw)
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
        clone = self.home / ".test"
        self.cmd("git", "clone", "--bare", self.repo, clone)
        self.write(".config/foo", "keep me")
        self.py("from setup import checkout,Repo; checkout(Repo('~/.test'),lambda message:None)")
        self.assertEqual((self.home / ".config/foo").read_text(), "one\n")
        backups = list(self.home.glob(".local/state/bw.dotfiles/backups/*/.config/foo"))
        self.assertEqual(backups[0].read_text(), "keep me")

    def test_profiles(self):
        config = self.write(
            ".config/dotfiles/config.toml", 'version=1\n[apps]\ninstall = [\n "test",\n]\n# retain\n'
        )
        self.write(".config/dotfiles/profiles/laptop.toml", '[apps]\nremove=["test"]\ninstall=["abc"]')
        self.cli("apps", "remember", "new", "install")
        self.assertIn("# retain", config.read_text())
        data = json.loads(
            self.py('import configuration as c,json; print(json.dumps(c.config("laptop")))')
        )
        self.assertEqual(data["apps"]["install"], ["new", "abc"])
        self.assertEqual(data["apps"]["remove"], ["test"])
        self.cli("settings", "checks", "30m")
        self.assertEqual(self.cli("info")["checks"], "30m")
        self.cli("settings", "checks", "1m", fail=True)
        config.write_text('[apps]\ninstall=["--danger"]')
        self.cli("validate", fail=True)

    def test_templates(self):
        shell = self.write(
            ".config/omarchy/shell.json",
            '{"bar":{"layout":{"right":[{"id":"ups","type":"qml"},{"id":"bw.dotfiles"}]}}}',
        )
        prefs = self.write(
            ".config/superwhisper/preferences.json",
            '{"useDefaultInputDevice":false,"priorityInputDevices":{"device":"secret"},"p2t":true}',
        )
        self.cli("add", str(shell), str(prefs))
        self.cli("commit")
        self.write(
            ".config/dotfiles/profiles/laptop.toml", '[bar]\nenable=["omarchy.power"]\ndisable=["ups"]'
        )
        self.cli("migrate", "--yes")
        self.assertTrue(shell.exists() and prefs.exists())
        self.assertNotIn(
            "secret", (self.home / ".config/dotfiles/templates/preferences.json").read_text()
        )
        self.py('import configuration as c; c.apply_files(c.render(c.config("laptop"),"laptop"))')
        self.assertIn("omarchy.power", shell.read_text())
        self.assertNotIn("ups", shell.read_text())
        self.assertIn("secret", prefs.read_text())

    def test_dry_run(self):
        self.cli("discard", ".config/foo", "--dry-run")
        self.cli("settings", "checks", "30m", "--dry-run")
        self.assertFalse((self.home / ".config/dotfiles/local.toml").exists())
        self.assertEqual(tomllib.loads((ROOT / "examples/config.toml").read_text())["version"], 1)

    def test_plain_text(self):
        view = (ROOT / "Dashboard.qml").read_text()
        self.assertEqual(view.count(": Text {"), view.count("textFormat: Text.PlainText"))
        self.assertNotIn("Text.AutoText", view)
        self.assertIn("text: page.tipText(message)", view)
        self.assertIn(
            'tooltipText: page.tipText(page.t("tip.install").arg(page.displayName(cell.r)))', view
        )
        plugin = (ROOT / "Dotfiles.qml").read_text()
        self.assertIn('tooltipText: translations.t("status." + root.indicator)', plugin)
        self.assertNotIn("bar.run(", view)
        self.assertNotIn("shell=True", (ROOT / "lib/common.py").read_text())

    @unittest.skipUnless(shutil.which("node"), "Node is needed to run the QML JavaScript helper")
    def test_tooltip_text(self):
        view = (ROOT / "Dashboard.qml").read_text()
        start = view.index("function tipText(")
        helper = view[start : view.index("\n  }", start) + 4]
        value = 'Install <img src="https://example.invalid/icon">\x01\n' + "x" * 400
        result = self.cmd("node", "-e", helper + f"\nprocess.stdout.write(tipText({json.dumps(value)}))")
        self.assertEqual(len(result), 360)
        self.assertTrue(result.startswith('Install ‹img src="https://example.invalid/icon"› \n'))

    def test_protected_path_never_in_diff(self):
        self.write(".config/gh/hosts.yml", "example-credential")
        self.cmd("git", "--git-dir", self.repo, "--work-tree", self.home, "add", ".config/gh/hosts.yml")
        self.assertNotIn("example-credential", self.cli("diff"))
        self.cli("diff", ".config/gh/hosts.yml", fail=True)
        self.cli("checkpoint", fail=True)

    def test_curated_install_and_source_override(self):
        result = self.py("""
import apps,json
apps.run=lambda *args,**kw: 'pkg'
row=dict(name="brave-origin-bin",route=["browser","brave-origin"],manual=False,aur=False)
commands=[apps.command(row,"install")]
row["manual"]=True
commands.append(apps.command(row,"install"))
row.update(aur=True,manual=False)
commands.append(apps.command(row,"install"))
print(json.dumps(commands))
""")
        self.assertEqual(
            json.loads(result),
            [
                ["omarchy", "install", "browser", "brave-origin"],
                ["omarchy", "pkg", "add", "brave-origin-bin"],
                ["yay", "-Sa", "--", "brave-origin-bin"],
            ],
        )

    def test_node_conflict_uses_standalone_bitwarden(self):
        self.write(".config/dotfiles/config.toml", '[apps]\ninstall=["bitwarden-cli"]')
        self.py("""
import apps,configuration as c
from types import SimpleNamespace
apps.shutil=SimpleNamespace(which=lambda name:name)
apps.catalog=lambda:{}
apps.defaults=lambda:set()
apps.launchers=lambda:set()
provider="nodejs"
installed=False
calls=[]
def run(*args,**kw):
    global installed
    if args[:2]==("pacman","-Si"):return "Depends On      : nodejs-lts-jod  argon2  semver\\nOptional Deps : None"
    if args[:2]==("pacman","-Qq"):return provider
    if args[0]=="pacman":return ""
    if args[:2]==("mise","which"):return "bitwarden" if installed else ""
    assert args==("mise","use","--path",str(apps.BW_MISE),"bitwarden@latest")
    calls.append(args)
    installed=True
apps.run=run
row=c.plan()[0]["app"]
for provider in ("nodejs-lts-jod",""):
    assert apps.command(row,"install")==["omarchy","pkg","add","bitwarden-cli"]
provider="nodejs"
assert not apps.node_conflict("Depends On : nodejs\\nOptional Deps : nodejs-lts-jod")
try: apps.command(dict(row,manual=True),"install")
except apps.InstallError:pass
else:raise AssertionError("overrode explicit package source")
assert apps.command(dict(row,aur=True),"install")[0]=="yay"
confirmed=[]
assert c.apply(None,confirmed.append,lambda items:items)["applied"]==1
assert len(calls)==1 and "standalone" in confirmed[0]
assert not c.plan()
assert apps.inventory(c.config())[0]["source"]=="mise"
assert not c.LOCAL.exists()
""")

    def test_install_failure_recovery(self):
        self.write(".config/dotfiles/config.toml", '[apps]\ninstall=["one","two"]')
        self.py("""
import apps,configuration as c
apps.catalog=lambda:{}
apps.defaults=lambda:set()
apps.launchers=lambda:set()
attempts=[]
def run(*args,**kw):
    if args[0]=="pacman":return "package" if args[1]=="-Si" else ""
    attempts.append(args[-1])
    if args[-1]=="one":raise ValueError("omarchy exited with 1")
apps.run=run
choose=lambda items:items
try:c.apply(None,lambda msg:None,choose)
except apps.InstallError:pass
else:raise AssertionError("ignored failure without consent")
assert attempts==["one"]
steps=iter(["retry","skip"])
result=c.apply(None,lambda msg:None,choose,lambda key,e:next(steps))
assert result["skipped"]==["one"] and result["applied"]==1
assert attempts==["one","one","one","two"] and not c.LOCAL.exists()
c.apply(None,lambda msg:None,choose,lambda key,e:"ignore")
assert c.config()["apps"]["install"]==["two"]
assert c.load(c.LOCAL)["apps"]["ignore"]==["one"]
assert c.load(c.SHARED)["apps"]["install"]==["one","two"]
""")

    def test_launcher_types(self):
        cases = {
            "web": ('Exec=omarchy-launch-webapp "https://example.org/"', "web"),
            "handler": ("Exec=omarchy-webapp-handler-hey %u", "web"),
            "app": ("Exec=/usr/bin/chromium --app=https://example.org", "web"),
            "tui": ("Exec=omarchy-launch-tui btop\nTerminal=false", "tui"),
            "terminal": ("Exec=xdg-terminal-exec --app-id=TUI.tile -e gitui", "tui"),
            "stock": ("Exec=htop\nTerminal=true", "tui"),
            "native": ("Exec=localsend\n[Desktop Action Other]\nExec=omarchy-launch-tui htop", "native"),
            "invalid": ('Exec="unterminated', "unknown"),
            "inert": ("Exec=touch should-never-exist", "native"),
        }
        for title, (entry, _) in cases.items():
            self.write(f"{title}.desktop", f"[Desktop Entry]\n{entry}\n")
        actual = self.py("""
import apps,json
print(json.dumps({p.stem:apps.launcher_type(p) for p in apps.HOME.glob("*.desktop")}))
""")
        self.assertEqual(json.loads(actual), {title: kind for title, (_, kind) in cases.items()})
        self.assertFalse((self.base / "should-never-exist").exists())

    def test_app_types_and_preferences_are_independent_of_installation(self):
        self.write("stock/applications/Maps.desktop", "[Desktop Entry]\nExec=omarchy-launch-webapp %u")
        self.write(
            ".local/share/applications/Monitor.desktop", "[Desktop Entry]\nExec=omarchy-launch-tui btop"
        )
        rows = self.py("""
import apps,json
apps.OM = apps.HOME/"stock"
apps.defaults = lambda: {"localsend","btop"}
apps.catalog = lambda: {}
apps.launchers = lambda: {"Maps","Monitor"}
apps.run = lambda *args,**kw: "localsend 1.0\\nbtop 1.0" if args[1]=="-Q" else ""
cfg={"apps":{"remove":["localsend"]},"webapps":{"install":["Maps"]}}
print(json.dumps({r["name"]:[r["app_type"], r["installed"], r["desired"]]
                  for r in apps.inventory(cfg,"defaults")}))
""")
        self.assertEqual(
            json.loads(rows),
            {
                "localsend": ["native", True, "remove"],
                "btop": ["tui", True, ""],
                "launcher:Maps": ["web", False, "install"],
                "launcher:Monitor": ["tui", True, ""],
            },
        )

    def test_bindings_and_conflicts(self):
        result = self.py("""
import configuration as c
cfg=c.merge([{"keybindings":{"add":[{"key":"SUPER + CTRL + G","panel":"bw.dotfiles"}]}}])
c.run=lambda *args: 'SUPER CTRL + G   → Existing'
try: c.bindings(cfg)
except ValueError as e: print(e)
else:raise AssertionError("overrode an existing shortcut")
""")
        self.assertIn("already in use", result)

    def test_custom_web_capture_plan_repair_and_forget(self):
        self.write(".config/dotfiles/config.toml", "version=1\n# Preserve this comment\n")
        self.write(".config/dotfiles/profiles/laptop.toml", "[apps]\ninstall=[]\n")
        self.write(
            ".local/share/applications/Example.desktop",
            """[Desktop Entry]
Name=Example
Type=Application
Exec=omarchy-launch-webapp "https://example.org/a%%20b"
Icon=example
""",
        )
        icon = self.write(".local/share/icons/hicolor/256x256/apps/example.png", "")
        icon.write_bytes(
            base64.b64decode(
                "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII="
            )
        )
        result = self.py("""
import apps,configuration as c,launchers as l,json
from pathlib import Path
apps.defaults=lambda:set()
apps.catalog=lambda:{}
apps.launchers=lambda:set()
apps.run=lambda *a,**kw:""
calls=[]
def native(*args,**kw):
    if args[0]=="update-desktop-database":return
    calls.append(args[:4])
    dest=Path(kw['env']['HOME'])/'.local/share/applications/Example.desktop'
    dest.parent.mkdir(parents=True)
    dest.write_text('[Desktop Entry]\\nName=Example\\nType=Application\\nIcon=example\\nExec=omarchy-launch-webapp "https://example.org/a%%20b"\\n')
l.run=native
key="launcher:Example"
saved=c.remember(key,"install","shared")
assert c.plan()==[]
assert l.definitions(c.config())['Example'][1]['url']=='https://example.org/a%20b'
c.remember(key,"remove","laptop")
assert c.plan("laptop")[0]["kind"]=="remove" and not c.plan()
c.remember(key,"forget","laptop")
assert not c.plan("laptop")
file=l.DESKTOP/'Example.desktop'
file.write_text(file.read_text().replace("example.org","different.example"))
assert c.plan()[0]["app"]["change"]=="Launch target changed"
file.unlink()
(l.ICONS/'example.png').unlink()
assert c.plan()[0]["name"]==key
c.apply(None,lambda msg:None,lambda items:items)
assert not c.plan()
(l.ICONS/'example.png').write_bytes(b'corrupt')
assert c.plan()[0]["app"]["change"]
c.apply(None,lambda msg:None,lambda items:items)
assert not c.plan()
c.remember(key,"remove","shared")
c.apply(None,lambda msg:None,lambda items:items)
assert not file.exists() and not c.plan()
c.remember(key,"forget","shared")
assert key not in [r["name"] for r in apps.inventory(c.config())]
print(json.dumps([saved["track_icon"],calls]))
""")
        path, calls = json.loads(result)
        self.assertEqual((self.home / path).read_bytes(), icon.read_bytes())
        self.assertEqual(calls, [["omarchy", "webapp", "install", "Example"]] * 2)
        self.assertIn("# Preserve", (self.home / ".config/dotfiles/config.toml").read_text())

    def test_create_tui_and_local_favicon(self):
        self.py("""
import launchers as l,configuration as c
from pathlib import Path
calls=[]
def native(*args,**kw):
    if args[0]=="update-desktop-database":return
    calls.append(args)
    dest=Path(kw["env"]["HOME"])/".local/share/applications"/(args[3]+".desktop")
    dest.parent.mkdir(parents=True)
    dest.write_text("[Desktop Entry]")
l.run=native
l.favicon=lambda url: l.PNG+b"1234IHDR"+b"\\x00\\x00\\x00\\x01"*2
for args in [["web","Docs","https://example.org","","local"],["tui","Monitor","btop","terminal","shared","float"]]:
    l.create(args,["shared","local"],c.config(),lambda msg:None)
assert calls[1]==("omarchy","tui","install","Monitor","btop","float","terminal")
assert l.icon_source(l.definitions(c.config())["Docs"][1])==l.STATE/"icons/docs.png"
assert "Docs" not in c.SHARED.read_text()
assert not (c.CONFIG/"icons/docs.png").exists()
assert l.definitions(c.config())["Monitor"][1]["command"]=="btop"
""")

    def test_reject_unsafe_launchers(self):
        for title, url in [
            ("../Example", "https://example.org"),
            ("Docs", "file:///etc/passwd"),
            ("Docs", "https://secret@example.org/"),
            ("Docs", "https://example.org/\\nExec=bad"),
        ]:
            self.cli("apps", "create", "web", title, url, "browser", "--yes", fail=True)
        self.cli("apps", "create", "tui", "Test", "sh -c whoami", "terminal", "--yes", fail=True)
        self.assertFalse((self.home / ".config/dotfiles/config.toml").exists())
        self.write(
            ".local/share/applications/Test.desktop",
            "[Desktop Entry]\nName=Test\nType=Application\nIcon=test\nExec=sh -c 'echo test'\n",
        )
        self.write(
            ".config/dotfiles/config.toml", '[[launchers.web]]\nname="Test"\nurl="https://example.org"\n'
        )
        self.py("""
import launchers as l,configuration as c
assert not l.inspect_entry("Test")
row=l.metadata("Test",l.definitions(c.config())["Test"],True)
assert row["protected"] and row["change"]
""")
        self.write(
            ".config/dotfiles/config.toml",
            '[[launchers.web]]\nname="Test"\nurl="https://example.org"\nicon="../other.png"\n',
        )
        self.cli("validate", fail=True)

    def test_favicon_uses_only_origin_and_never_shares_local_override(self):
        self.write(
            ".config/dotfiles/local.toml",
            '[[launchers.web]]\nname="Docs"\nurl="https://private.example/"\n',
        )
        self.py("""
import configuration as c,launchers as l
from types import SimpleNamespace
c.apps.launchers=lambda:set()
calls=[]
def fetch(args,**kw):
    calls.append(args[-1])
    return SimpleNamespace(returncode=0,stdout=b"not an image")
l.subprocess.run=fetch
assert l.favicon("https://example.org/path?query=private") is None
assert len(calls)==3 and all(url.startswith("https://example.org/") and "private" not in url for url in calls)
try: c.remember("launcher:Docs","install","shared")
except ValueError: pass
else: raise AssertionError("shared a local URL")
assert not c.SHARED.exists()
""")

    def test_no_background_fetch_without_local_consent(self):
        self.write(".config/dotfiles/config.toml", '[sync]\ncheck_interval="15m"')
        self.write(".config/dotfiles/local.toml", '[machine]\nprofile="shared"')
        self.cmd(CLI, "tick")
        self.assertFalse((self.home / ".local/state/bw.dotfiles/network.json").exists())
        self.assertTrue((self.home / ".local/state/bw.dotfiles/status.json").exists())


if __name__ == "__main__":
    unittest.main()

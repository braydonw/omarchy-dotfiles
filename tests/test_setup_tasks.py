"""Setup task planning, review, execution, receipts, risk signals, and service units."""

import os
import unittest

from support.paths import CLI
from support.sandbox import DotfilesCase, SandboxCase


class SetupTaskTests(DotfilesCase):
    def test_setup_tasks_merge_profiles_and_local(self):
        self.write(
            ".config/omasync/config.toml", '[setup]\nremove_preinstalls = true\nrun = ["shared-task"]\n'
        )
        self.write(".config/omasync/profiles/laptop.toml", '[setup]\nrun = ["laptop-task"]\n')
        self.write(".config/omasync/profiles/desktop.toml", '[setup]\nrun = ["desktop-task"]\n')
        self.write(
            ".config/omasync/local.toml",
            '[machine]\nprofile = "laptop"\n\n[setup]\nrun = ["local-task"]\n',
        )
        for task in ("shared-task", "laptop-task", "desktop-task", "local-task"):
            install = self.write(
                f".config/omasync/setup/{task}/install",
                f'#!/bin/sh\necho {task} >> "$HOME/marker"\n',
            )
            install.chmod(0o755)
        self.py("""
import configuration as c
from common import HOME
c.apps.inventory = lambda config: []
assert c.config("laptop")["setup"]["remove_preinstalls"] is True
assert c.config("laptop")["setup"]["run"] == ["shared-task", "laptop-task", "local-task"]
assert c.config("desktop")["setup"]["run"] == ["shared-task", "desktop-task", "local-task"]
for which, expected in [("laptop", ["shared-task", "laptop-task", "local-task"]),
                        ("desktop", ["shared-task", "desktop-task", "local-task"])]:
    rows = c.plan(which)
    assert sorted(row["name"] for row in rows if row["kind"] == "setup") == sorted(expected)
assert not (HOME / "marker").exists()
c.apply("laptop", lambda message: None, lambda items: items)
assert sorted((HOME / "marker").read_text().splitlines()) == [
    "laptop-task", "local-task", "shared-task"]
assert [row["name"] for row in c.plan("desktop")] == ["desktop-task"]
c.apply("desktop", lambda message: None, lambda items: items)
assert sorted((HOME / "marker").read_text().splitlines()) == [
    "desktop-task", "laptop-task", "local-task", "shared-task"]
assert c.profile() == "desktop" and not c.plan()
""")

    def test_setup_task_plan_execution_cancel_and_receipt(self):
        self.write(".config/omasync/config.toml", '[setup]\nrun = ["example"]\n')
        install = self.write(
            ".config/omasync/setup/example/install",
            '#!/bin/sh\nprintf "run\\n" >> "$HOME/marker"\n',
        )
        install.chmod(0o755)
        asset = self.write(".config/omasync/setup/example/files/asset.txt", "one\n")
        self.py(f"""
import importlib.machinery, importlib.util, configuration as c
from common import HOME
from pathlib import Path
from types import SimpleNamespace
c.apps.inventory = lambda config: []
marker = HOME / "marker"
def setup_rows(rows):
    return [(row["kind"], row["name"]) for row in rows if row["kind"] == "setup"]
assert setup_rows(c.plan()) == [("setup", "example")]
loader = importlib.machinery.SourceFileLoader("omasync_cli", {str(CLI)!r})
spec = importlib.util.spec_from_loader(loader.name, loader)
cli = importlib.util.module_from_spec(spec)
loader.exec_module(cli)
def run(module, command, args=(), dry=False):
    return module.main(SimpleNamespace(command=command, args=list(args), dry_run=dry, yes=True))
for command, args, dry in (("plan", [], False), ("apply", [], True),
                           ("profile", ["use", "shared"], True)):
    assert setup_rows(run(cli, command, args, dry)) == [("setup", "example")]
assert not marker.exists()
assert run(cli, "status")["profile"] == "shared"
assert run(cli, "doctor")["profile"] == "shared"
assert not marker.exists()
try:
    run(cli, "apply")
except ValueError as error:
    assert "without --yes" in str(error)
else:
    raise AssertionError("unattended task execution")
def canceled(items):
    raise ValueError("Canceled")
for choose in (canceled, lambda items: []):
    try:
        c.apply(None, lambda message: None, choose)
    except ValueError:
        pass
    assert not marker.exists()
c.apply(None, lambda message: None, lambda items: items)
assert marker.read_text().splitlines() == ["run"]
assert not c.plan()
c.apply(None, lambda message: None, lambda items: items)
assert marker.read_text().splitlines() == ["run"]
Path({str(asset)!r}).write_text("two\\n")
assert setup_rows(c.plan()) == [("setup", "example")]
c.apply(None, lambda message: None, lambda items: items)
assert marker.read_text().splitlines() == ["run", "run"]
assert not c.plan()
assert sorted(p.name for p in (HOME / ".config/omasync/setup/example").rglob("*")) == [
    "asset.txt", "files", "install"]
""")
        self.py("""
import configuration as c
from common import HOME
c.apps.inventory = lambda config: []
assert not c.plan()
c.apply(None, lambda message: None, lambda items: items)
assert (HOME / "marker").read_text().splitlines() == ["run", "run"]
""")

    def test_setup_task_failure_leaves_task_for_retry(self):
        self.write(".config/omasync/config.toml", '[setup]\nrun = ["example"]\n')
        install = self.write(
            ".config/omasync/setup/example/install",
            '#!/bin/sh\nprintf "run\\n" >> "$HOME/marker"\ntest -f "$HOME/allow"\n',
        )
        install.chmod(0o755)
        self.py("""
import configuration as c
from common import HOME
c.apps.inventory = lambda config: []
def setup_names(rows):
    return [row["name"] for row in rows if row["kind"] == "setup"]
failed = False
try:
    c.apply(None, lambda message: None, lambda items: items)
except Exception:
    failed = True
assert failed, "failed setup task was reported as successful"
assert (HOME / "marker").read_text().splitlines() == ["run"]
assert setup_names(c.plan()) == ["example"]
(HOME / "allow").write_text("")
c.apply(None, lambda message: None, lambda items: items)
assert (HOME / "marker").read_text().splitlines() == ["run", "run"]
assert not c.plan()
""")

    def test_setup_task_requires_packages_and_rechecks_choice(self):
        self.write(".config/omasync/config.toml", '[setup]\nrun = ["example"]\n')
        install = self.write(
            ".config/omasync/setup/example/install",
            '#!/bin/sh\nprintf "run\\n" >> "$HOME/marker"\n',
        )
        install.chmod(0o755)
        self.write(".config/omasync/setup/example/packages", "missing-dependency\n")
        fakebin = self.base / "fakebin"
        fakebin.mkdir()
        pacman = fakebin / "pacman"
        pacman.write_text("#!/bin/sh\nexit 1\n")
        pacman.chmod(0o755)
        self.env["PATH"] = str(fakebin) + os.pathsep + self.env["PATH"]
        self.py("""
import configuration as c
from common import HOME
c.apps.inventory = lambda config: []
try:
    c.apply(None, lambda message: None, lambda items: items)
except Exception:
    pass
assert not (HOME / "marker").exists(), "executed with a missing package dependency"
(HOME / ".config/omasync/setup/example/packages").unlink()
c.apply(None, lambda message: None, lambda items: items)
assert (HOME / "marker").read_text().splitlines() == ["run"]
assert not c.plan()
(HOME / "marker").unlink()
(HOME / ".config/omasync/setup/example/asset.txt").write_text("reviewed\\n")
called = []
def changed(items):
    called.append(items)
    task = HOME / ".config/omasync/setup/example"
    (task / "asset.txt").write_text("changed after choice\\n")
    return items
try:
    c.apply(None, lambda message: None, changed)
except Exception:
    pass
assert called, "changed setup task was not offered for selection"
assert not (HOME / "marker").exists(), "executed after the task changed since choice"
c.apply(None, lambda message: None, lambda items: items)
assert (HOME / "marker").read_text().splitlines() == ["run"]
""")

    def test_desktop_wizard_installs_packages_before_tasks(self):
        self.write(".config/omasync/config.toml", "")
        self.write(
            ".config/omasync/profiles/desktop.toml",
            '[apps]\ninstall = ["example"]\n[setup]\nrun = ["example"]\n',
        )
        self.write(".config/omasync/setup/example/packages", "example\n")
        self.write(
            ".config/omasync/setup/example/install",
            '#!/bin/sh\ntest -f "$HOME/installed" && echo task >> "$HOME/order"\n',
        ).chmod(0o755)
        pacman = self.write("bin/pacman", '#!/bin/sh\ntest -f "$HOME/installed" && echo "example 1"\n')
        pacman.chmod(0o755)
        self.env["PATH"] = str(pacman.parent) + os.pathsep + self.env["PATH"]
        self.py("""
import setup as s, configuration as c
from common import HOME
s.choice = lambda prompt, options: "desktop"
s.yes = lambda prompt: False
s.commit_identity = lambda repo: None
s.configure_hostname = lambda confirm: None
c.audit = lambda save: None
c.apps.inventory = lambda cfg: [dict(name="example", desired="install", installed=(HOME/"installed").exists())]
def install(app, action, confirm):
    assert action == "install"
    (HOME/"installed").touch()
    with (HOME/"order").open("a") as out: print("package", file=out)
c.apps.apply = install
for _ in range(2):
    s.wizard(lambda message:None, lambda items:items)
    assert not c.plan()
    (HOME/"installed").unlink()
assert (HOME/"order").read_text().splitlines()==["package","task"]*2
""")

    def test_setup_service_health_is_read_only(self):
        self.write(".config/omasync/config.toml", '[setup]\nrun = ["example"]\n')
        script = self.write(
            ".config/omasync/setup/example/install", '#!/bin/sh\necho run >> "$HOME/ran"\n'
        )
        script.chmod(0o755)
        self.write(".config/omasync/setup/example/services", "example.service\n")
        fake = self.write(
            "bin/systemctl",
            '#!/bin/sh\ncase "$1" in\n'
            '  is-enabled) test -f "$HOME/enabled" && echo enabled;;\n'
            '  is-active) test -f "$HOME/active" && echo active;;\n'
            '  *) echo unexpected >> "$HOME/ran"; exit 1;;\nesac\n',
        )
        fake.chmod(0o755)
        self.env["PATH"] = str(fake.parent) + os.pathsep + self.env["PATH"]
        self.py("""
import configuration as c
from common import HOME
c.apps.inventory = lambda config: []
for flag in ("enabled","active"):
    (HOME / flag).touch()
c.apply(None, lambda msg:None, lambda items:items)
assert not c.plan()
for flag in ("enabled","active"):
    (HOME / flag).unlink()
    assert [r["kind"] for r in c.plan()]==["setup"]
    (HOME / flag).touch()
assert (HOME / "ran").read_text().splitlines()==["run"]
""")

    def test_doctor_checks_active_tasks_and_validate_checks_all_profiles(self):
        self.write(".config/omasync/profiles/desktop.toml", '[setup]\nrun = ["example"]\n')
        self.assertEqual(self.cli("doctor")["profile"], "shared")
        self.assertIn("example", self.cli("validate", fail=True)["failure"])
        self.write(".config/omasync/local.toml", '[machine]\nprofile = "desktop"\n')
        self.assertIn("example", self.cli("doctor", fail=True)["failure"])
        self.write(".config/omasync/setup/example/install", "#!/bin/sh\nexit 1\n").chmod(0o755)
        self.assertTrue(self.cli("validate")["valid"])
        self.assertEqual(self.cli("doctor")["profile"], "desktop")

    def test_setup_task_rejects_unsafe_paths_and_symlinks(self):
        self.py("""
import os, shutil, configuration as c
from common import HOME
c.apps.inventory = lambda config: []
base = HOME / ".config/omasync/setup"
config = HOME / ".config/omasync/config.toml"
config.parent.mkdir(parents=True, exist_ok=True)
marker = HOME / "marker"
script = '#!/bin/sh\\nprintf "run\\\\n" >> "$HOME/marker"\\n'
outside = HOME / "outside-install"
outside.write_text(script)
outside.chmod(0o755)
def reset():
    if base.is_symlink():
        base.unlink()
    elif base.exists():
        shutil.rmtree(base)
    base.mkdir(parents=True)
def task():
    path = base / "example"
    path.mkdir(parents=True)
    install = path / "install"
    install.write_text(script)
    install.chmod(0o755)
    return path
def rejected(label):
    try:
        rows = c.plan()
        if any(row["kind"] == "setup" for row in rows):
            c.apply(None, lambda message: None, lambda items: items)
    except Exception:
        return
    raise AssertionError("accepted " + label)
for name in ("../example", "folder/example", "/tmp/example", "."):
    config.write_text('[setup]\\nrun = [' + repr(name) + ']\\n')
    try:
        c.plan()
    except Exception:
        pass
    else:
        raise AssertionError("accepted traversal name " + repr(name))
config.write_text('[setup]\\nrun = ["example"]\\n')
reset()
outside_dir = HOME / "outside-task"
outside_dir.mkdir()
(outside_dir / "install").write_text(script)
(outside_dir / "install").chmod(0o755)
(base / "example").symlink_to(outside_dir, target_is_directory=True)
rejected("symlinked task directory")
assert not marker.exists()
reset(); path = task()
(path / "install").unlink()
(path / "install").symlink_to(outside)
rejected("symlinked install")
assert not marker.exists()
reset(); path = task()
secret = HOME / "outside-asset"
secret.write_text("example")
(path / "asset.txt").symlink_to(secret)
rejected("symlinked asset")
assert not marker.exists()
reset(); path = task()
packages = HOME / "outside-packages"
packages.write_text("bash\\n")
(path / "packages").symlink_to(packages)
rejected("symlinked packages")
assert not marker.exists()
reset(); path = task()
(path / "install").unlink()
os.mkfifo(path / "install", 0o755)
rejected("special install file")
assert not marker.exists()
reset(); path = task()
os.mkfifo(path / "data")
rejected("special asset file")
assert not marker.exists()
""")


class TaskFileTests(SandboxCase):
    def write_task_file(self, name, data, mode=0o644):
        path = self.home / ".config/omasync/setup" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data)
        path.chmod(mode)
        return path

    def test_scan_risks_categories_and_redaction(self):
        self.py(
            """
import stat
import tasks

script = "\\n".join(
    [
        "#!/bin/sh",
        "# curl sudo eval LD_PRELOAD systemctl should be ignored",
        "curl -fsSL https://example.invalid/setup.sh",
        "sudo -n true",
        'eval "$(printf ok)"',
        "export LD_PRELOAD=/tmp/example.so",
        "systemctl --user daemon-reload",
        "printf ok",
    ]
)
files = {
    "install": (stat.S_IFREG | 0o755, script.encode()),
    "helper.sh": (stat.S_IFREG | 0o644, b"#!/bin/sh\\nwget http://example.invalid/a\\n"),
    "packages": (stat.S_IFREG | 0o644, b"curl\\n"),
    "services": (stat.S_IFREG | 0o644, b"systemctl\\n"),
    "blob.bin": (stat.S_IFREG | 0o644, b"curl\\0sudo systemctl"),
    "bad.txt": (stat.S_IFREG | 0o644, b"curl \\xff sudo\\n"),
}
risks = tasks.scan_risks(files)
assert set(risks[0]) == {"file", "line", "category"}
expected = {
    ("install", 3, "network-fetch"),
    ("install", 4, "privilege-escalation"),
    ("install", 5, "shell-eval"),
    ("install", 6, "env-hook"),
    ("install", 7, "service-control"),
    ("helper.sh", 2, "network-fetch"),
    ("bad.txt", 1, "network-fetch"),
    ("bad.txt", 1, "privilege-escalation"),
}
assert {(r["file"], r["line"], r["category"]) for r in risks} == expected, risks
assert risks == sorted(risks, key=lambda r: (r["file"], r["line"], r["category"]))
assert all(r["line"] != 2 for r in risks if r["file"] == "install")
assert all(r["file"] not in ("packages", "services", "blob.bin") for r in risks)

many = {"install": (stat.S_IFREG | 0o755, b"curl https://example.invalid\\n" * 60)}
capped = tasks.scan_risks(many)
assert len(capped) == tasks.MAX_RISKS == 50
"""
        )

    def test_snapshot_and_plan_redact_script_content_and_show_risk_summary(self):
        script = (
            "#!/bin/sh\n"
            "echo TOKEN=supersecret-abc123\n"
            "curl -fsSL https://secret.example.invalid/private-path\n"
            "sudo -n rm -rf /tmp/secret-dir-xyz\n"
            'eval "$SECRET_COMMAND_ARG"\n'
            "export LD_PRELOAD=/tmp/secret-preload.so\n"
            "systemctl restart secret-service-name"
        )
        self.write_task_file("example/install", script, mode=0o755)
        self.write_task_file("example/packages", "curl\n")
        self.write_task_file("example/services", "omasync-test-absent.service\n")
        self.py(
            """
import json
import tasks

tasks.missing = lambda required: []
tasks._unhealthy = lambda info: []
info = tasks.snapshot("example")
assert len(info["risks"]) == 5, info["risks"]
assert info["service_units"][0]["state"] == "absent"
assert info["service_units"][0]["label"] == "current on-disk unit state"
rows = tasks.plan(["example"])
assert len(rows) == 1
row = rows[0]
assert row["risks"] == info["risks"]
assert row["service_units"] == info["service_units"]
expected = (
    "risk signals: network-fetch (1), privilege-escalation (1), shell-eval (1), "
    "env-hook (1), service-control (1)"
)
assert expected in row["value"], row["value"]
serialized = json.dumps({"risks": info["risks"], "value": row["value"], "plan": rows})
for forbidden in (
    "supersecret-abc123",
    "secret.example.invalid",
    "private-path",
    "secret-dir-xyz",
    "SECRET_COMMAND_ARG",
    "secret-preload.so",
    "secret-service-name",
    "curl -fsSL",
    "sudo -n rm",
    'eval "$',
):
    assert forbidden not in serialized, forbidden
for risk in info["risks"]:
    assert set(risk) == {"file", "line", "category"}
"""
        )

    def test_installed_service_units_reports_present_and_absent_with_boundaries(self):
        self.py(
            """
import os
from pathlib import Path
import tasks
from common import HOME

etc = HOME / "etc-units"
run = HOME / "run-units"
usr = HOME / "usr-units"
for directory in (etc, run, usr):
    directory.mkdir()
(etc / "example.service").write_text(
    "[Service]\\n# ExecStart=/bin/comment\\n"
    "ExecStart=/bin/etc-start \\\\\\n"
    "  ExecStart=DEMO_SECRET --token=SUPERSECRET\\n"
)
(etc / "quote.service").write_text('[Service]\\nExecStart="\\n')
(etc / "masked.service").symlink_to("/dev/null")
(usr / "masked.service").write_text("[Service]\\nExecStart=/usr/bin/should-not-win\\n")
(usr / "example.service").write_text(
    "[Service]\\nExecStart=/usr/bin/fallback\\n"
)
(usr / "fallback.service").write_text(
    "[Service]\\nExecStart=/usr/bin/first\\nExecStart=/usr/bin/second\\n"
)
outside = HOME / "outside.service"
outside.write_text("[Service]\\nExecStart=/bin/outside\\n")
os.symlink(outside, etc / "linked.service")
(usr / "linked.service").write_text("[Service]\\nExecStart=/usr/bin/shadowed\\n")
(etc / "huge.service").write_bytes(b"ExecStart=/bin/huge\\n" * 40000)

units = tasks.installed_service_units(
    [
        "example.service",
        "quote.service",
        "masked.service",
        "fallback.service",
        "absent.service",
        "linked.service",
        "huge.service",
    ],
    unit_dirs=[str(etc), str(run), str(usr)],
)
by_name = {unit["service"]: unit for unit in units}
assert by_name["example.service"] == {
    "service": "example.service",
    "path": str(etc / "example.service"),
    "exec_start": ["/bin/etc-start"],
    "state": "present",
    "label": "current on-disk unit state",
}, by_name["example.service"]
assert "SUPERSECRET" not in repr(by_name["example.service"])
assert "DEMO_SECRET" not in repr(by_name["example.service"])
assert by_name["quote.service"]["exec_start"] == [], by_name["quote.service"]
assert by_name["quote.service"]["state"] == "present", by_name["quote.service"]
assert by_name["masked.service"] == {
    "service": "masked.service",
    "path": str(etc / "masked.service"),
    "exec_start": [],
    "state": "masked",
    "label": "current on-disk unit state",
}, by_name["masked.service"]
assert by_name["fallback.service"]["exec_start"] == ["/usr/bin/first", "/usr/bin/second"]
assert by_name["fallback.service"]["state"] == "present"
assert by_name["absent.service"] == {
    "service": "absent.service",
    "path": "",
    "exec_start": [],
    "state": "absent",
    "label": "current on-disk unit state",
}, by_name["absent.service"]
assert by_name["linked.service"]["state"] == "symlink", by_name["linked.service"]
assert by_name["linked.service"]["path"] == str(etc / "linked.service")
assert by_name["huge.service"]["state"] == "too_large", by_name["huge.service"]
assert by_name["huge.service"]["path"] == str(etc / "huge.service")
"""
        )

    def test_verify_detects_changes_and_rejects_symlinked_task_files(self):
        self.write_task_file("example/install", "#!/bin/sh\necho one\n", mode=0o755)
        self.py(
            """
import os
from pathlib import Path
import tasks
from common import HOME

info = tasks.snapshot("example")
item = {"kind": "setup", "name": "example", "digest": info["digest"]}
assert tasks.verify(item)["digest"] == info["digest"]
task_dir = HOME / ".config/omasync/setup/example"
(task_dir / "install").write_text("#!/bin/sh\\necho two\\n")
try:
    tasks.verify(item)
except ValueError as error:
    assert "changed after review" in str(error), error
else:
    raise AssertionError("changed task was accepted")

updated = tasks.snapshot("example")
task_dir.joinpath("install").unlink()
outside = HOME / "outside-install"
outside.write_text("#!/bin/sh\\necho outside\\n")
outside.chmod(0o755)
os.symlink(outside, task_dir / "install")
for call in (
    lambda: tasks.snapshot("example"),
    lambda: tasks.verify({"kind": "setup", "name": "example", "digest": updated["digest"]}),
):
    try:
        call()
    except ValueError as error:
        assert "symlink" in str(error).lower(), error
    else:
        raise AssertionError("symlinked task file was accepted")
"""
        )

    def test_receipt_and_plan_semantics_stay_unchanged(self):
        self.write_task_file("example/install", "#!/bin/sh\necho plain\n", mode=0o755)
        self.py(
            """
import tasks
from common import HOME

tasks.missing = lambda required: []
tasks._unhealthy = lambda info: []
info = tasks.snapshot("example")
assert info["risks"] == []
assert len(tasks.plan(["example"])) == 1
tasks._record(info)
assert tasks.plan(["example"]) == []
receipts = tasks.receipts()
assert receipts["example"] == {"digest": info["digest"], "packages": []}
assert (HOME / ".local/state/omasync/tasks.json").is_file()
task_dir = HOME / ".config/omasync/setup/example"
(task_dir / "install").write_text("#!/bin/sh\\necho changed\\n")
rows = tasks.plan(["example"])
assert [row["name"] for row in rows] == ["example"]
try:
    tasks.execute({"kind": "setup", "name": "example", "digest": info["digest"]}, lambda _: None)
except ValueError as error:
    assert "changed after review" in str(error), error
else:
    raise AssertionError("changed task executed")
try:
    tasks.verify({"kind": "setup", "name": "example"})
except ValueError as error:
    assert "review setup task" in str(error).lower()
else:
    raise AssertionError("task without digest was accepted")
"""
        )

    def test_untracked_discovery_handles_symlink_loops(self):
        self.cmd("git", "init", "--bare", "-b", "main", str(self.home / ".dotfiles"))
        loop_dir = self.home / ".config/loopdir"
        loop_dir.mkdir(parents=True)
        (loop_dir / "file.txt").write_text("ordinary\n")
        os.symlink("loop", loop_dir / "loop")
        os.symlink(".", loop_dir / "self")
        os.symlink("../../..", loop_dir / "up")
        self.py(
            """
from repository import Repo

repo = Repo()
names = [row["name"] for row in repo.files("untracked")]
assert ".config/loopdir/file.txt" in names, names
folder_names = [
    row["name"] for row in repo.files("untracked", folder=".config/loopdir")
]
assert ".config/loopdir/file.txt" in folder_names, folder_names
page = repo.browse_page("untracked")
assert isinstance(page["rows"], list)
folder_page = repo.browse_page("untracked", ".config/loopdir")
assert isinstance(folder_page["rows"], list)
assert folder_page["folder"]["view"] == "untracked"
"""
        )

    def test_unit_files_that_cannot_be_read_report_their_state(self):
        self.py(
            """
import os, stat
import tasks
from common import HOME

first, second = HOME / "first", HOME / "second"
first.mkdir()
second.mkdir()
names = ("folder", "fifo", "denied", "grown", "edge", "bytes")
for name in names:
    (second / f"{name}.service").write_text("[Service]\\nExecStart=/usr/bin/shadowed\\n")
(first / "folder.service").mkdir()
os.mkfifo(first / "fifo.service")
(first / "denied.service").write_text("[Service]\\nExecStart=/usr/bin/denied\\n")
(first / "grown.service").write_bytes(b"#" * (tasks.MAX_FILE + 1))
(first / "edge.service").write_bytes(b"ExecStart=/usr/bin/edge\\n".ljust(tasks.MAX_FILE, b"#"))
(first / "bytes.service").write_bytes(b"[Service]\\nDescription=\\xff\\xfe\\nExecStart=-/usr/bin/bytes \\xff\\n")
real = os.open
def denied(path, *args, **kw):
    if str(path).endswith("denied.service"):
        raise PermissionError(13, "Permission denied")
    return real(path, *args, **kw)
tasks.os.open = denied
units = tasks.installed_service_units([name + ".service" for name in names], unit_dirs=[first, second])
found = {unit["service"].removesuffix(".service"): (unit["state"], unit["exec_start"]) for unit in units}
# A unit that cannot be read still wins over the same name in a later directory.
assert found == {
    "folder": ("unreadable", []),
    "fifo": ("unreadable", []),
    "denied": ("unreadable", []),
    "grown": ("too_large", []),
    "edge": ("present", ["/usr/bin/edge"]),
    "bytes": ("present", ["/usr/bin/bytes"]),
}, found
assert all(unit["path"].startswith(str(first)) for unit in units)
for bad in ("../x.service", "x.timer", "x", 3):
    try:
        tasks.installed_service_units([bad], unit_dirs=[first])
    except ValueError as error:
        assert "Invalid service name" in str(error)
    else:
        raise AssertionError(f"accepted {bad!r}")
"""
        )

    def test_package_and_service_lists_must_be_valid_text(self):
        self.write_task_file("example/install", "#!/bin/sh\n", mode=0o755)
        folder = self.home / ".config/omasync/setup/example"
        cases = (
            ("packages", b"sample\n\xff\xfe\n", "Review setup task packages file: example"),
            ("services", b"sample\xff.service\n", "Review setup task services file: example"),
            ("packages", b"--root=/\n", "Invalid package in setup task example"),
            ("services", b"sample.timer\n", "Invalid service in setup task example"),
            ("services", b"a..b.service\n", "Invalid service in setup task example"),
        )
        self.write(".config/omasync/config.toml", '[setup]\nrun = ["example"]\n')
        for name, data, message in cases:
            with self.subTest(name=name, data=data):
                (folder / name).write_bytes(data)
                self.assertIn(message, self.cli("validate", fail=True)["failure"])
                (folder / name).unlink()
        (folder / "packages").write_bytes("# café\n\n  beta  \nalpha\nbeta\n".encode())
        self.assertTrue(self.cli("validate")["valid"])
        self.py('import tasks\nassert tasks.snapshot("example")["packages"] == ("alpha", "beta")\n')

    def test_oversized_task_files_are_refused(self):
        self.write_task_file("example/install", "#!/bin/sh\n", mode=0o755)
        self.py(
            """
import tasks
folder = tasks.TASKS / "example"
def refused(text):
    try:
        tasks.snapshot("example")
    except ValueError as error:
        assert text in str(error), error
    else:
        raise AssertionError("expected: " + text)
big = folder / "big"
big.write_bytes(b"x" * (tasks.MAX_FILE + 1))
refused("Setup task file too large: big")
big.unlink()
for number in range(4):
    (folder / f"part{number}").write_bytes(b"x" * (tasks.MAX_TOTAL // 4))
refused("Setup task files too large")
for number in range(4):
    (folder / f"part{number}").unlink()
for number in range(tasks.MAX_FILES):
    (folder / f"f{number}").touch()
refused("Too many files in setup task")
"""
        )

    def test_corrupt_receipts_block_the_plan_until_reviewed(self):
        self.write_task_file("example/install", '#!/bin/sh\necho run >> "$HOME/ran"\n', mode=0o755)
        digest = "a" * 64
        cases = (
            b"{broken",
            b"\xff\xfe",
            b"[]",
            b'{"example": "text"}',
            b'{"example": {"digest": "short"}}',
            b'{"../example": {"digest": "' + digest.encode() + b'"}}',
            b'{"example": {"digest": "' + digest.encode() + b'", "packages": ["--root"]}}',
        )
        for data in cases:
            with self.subTest(data=data):
                saved = self.write(".local/state/omasync/tasks.json", data)
                self.py(
                    """
import tasks
info = tasks.snapshot("example")
item = {"kind": "setup", "name": "example", "digest": info["digest"]}
for call in (lambda: tasks.plan(["example"]), lambda: tasks.execute(item, lambda message: None)):
    try:
        call()
    except ValueError as error:
        assert str(error) == f"Review {tasks.RECEIPTS}", error
    else:
        raise AssertionError("accepted corrupt receipts")
"""
                )
                # The damaged file stays for the user to look at, and nothing has run.
                self.assertEqual(saved.read_bytes(), data)
                self.assertFalse((self.home / "ran").exists())
        saved.unlink()
        self.py(
            """
import tasks
info = tasks.snapshot("example")
assert [row["name"] for row in tasks.plan(["example"])] == ["example"]
tasks.execute({"kind": "setup", "name": "example", "digest": info["digest"]}, lambda message: None)
assert tasks.plan(["example"]) == []
"""
        )
        self.assertEqual((self.home / "ran").read_text(), "run\n")

    def test_linked_receipts_are_refused(self):
        self.write_task_file("example/install", "#!/bin/sh\n", mode=0o755)
        outside = self.write("outside.json", "{}")
        link = self.home / ".local/state/omasync/tasks.json"
        link.parent.mkdir(parents=True)
        link.symlink_to(outside)
        self.py(
            """
import tasks
try:
    tasks.plan(["example"])
except ValueError as error:
    assert "Refusing symlink" in str(error), error
else:
    raise AssertionError("followed a link")
"""
        )


if __name__ == "__main__":
    unittest.main()

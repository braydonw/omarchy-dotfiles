"""Phase 3 setup task risk summaries, unit reporting, and symlink-loop safety tests."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "lib"


class Phase3TasksTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.home = self.base / "home"
        self.home.mkdir()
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

    def cmd(self, *args):
        result = subprocess.run(
            args,
            check=False,
            cwd=self.base,
            env=self.env,
            stdin=subprocess.DEVNULL,
            text=True,
            capture_output=True,
            timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout

    def py(self, code):
        prefix = f"import sys; sys.path.insert(0, {str(LIB)!r});\n"
        result = subprocess.run(
            [sys.executable, "-B", "-c", prefix + code],
            check=False,
            cwd=self.base,
            env=self.env,
            stdin=subprocess.DEVNULL,
            text=True,
            capture_output=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout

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


if __name__ == "__main__":
    unittest.main()

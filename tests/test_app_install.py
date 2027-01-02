"""Install and removal commands, pacman database checks, and AUR preflight."""

import http.client
import io
import json
import sys
import tarfile
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

from support.cli_module import load_cli_module
from support.fake_pacman import sample_sync_db_bytes
from support.paths import LIB
from support.sandbox import SandboxCase

sys.path.insert(0, str(LIB))
import apps
from common import RunResult


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload if isinstance(payload, bytes) else json.dumps(payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, limit=-1):
        return self.payload if limit is None or limit < 0 else self.payload[:limit]


def make_sync_dir(core=None, extra=None, *, default_valid=True):
    temp = tempfile.TemporaryDirectory()
    path = Path(temp.name)
    valid = sample_sync_db_bytes() if default_valid else None
    core_data = valid if (core is None and default_valid) else core
    extra_data = valid if (extra is None and default_valid) else extra
    for name, data in (("core.db", core_data), ("extra.db", extra_data)):
        if data is not None:
            (path / name).write_bytes(data)
    return temp, path


def package_row(key, **overrides):
    row = {
        "name": key,
        "route": [],
        "manual": False,
        "aur": False,
        "package": False,
        "protected": False,
        "installer_kind": "package",
        "installer_packages": [key],
    }
    row.update(overrides)
    return row


class AppCommandTests(unittest.TestCase):
    """Command selection and database checks with patched pacman results."""

    def test_sync_db_findings_healthy(self):
        temp, path = make_sync_dir()
        with temp:
            self.assertEqual(apps.sync_db_findings(path), [])

    def test_sync_db_findings_missing_both(self):
        temp, path = make_sync_dir(core=None, extra=None, default_valid=False)
        with temp:
            findings = apps.sync_db_findings(path)
        self.assertEqual(len(findings), 2)
        joined = "\n".join(findings)
        self.assertIn("omarchy-update", joined)
        self.assertNotIn("pacman -Sy", joined)

    def test_sync_db_findings_empty_and_unreadable(self):
        temp, path = make_sync_dir(core=b"", extra=None, default_valid=False)
        with temp:
            (path / "extra.db").mkdir()
            findings = apps.sync_db_findings(path)
        self.assertEqual(len(findings), 2)
        joined = "\n".join(findings)
        self.assertIn("core.db", joined)
        self.assertIn("empty", joined)
        self.assertIn("extra.db", joined)
        self.assertIn("omarchy-update", joined)
        self.assertNotIn("pacman -Sy", joined)

    def test_sync_db_findings_rejects_zero_filled_db(self):
        temp, path = make_sync_dir(core=b"\x00" * 1024, extra=sample_sync_db_bytes())
        with temp:
            findings = apps.sync_db_findings(path)
        self.assertEqual(len(findings), 1)
        self.assertIn("core.db", findings[0])
        self.assertIn("corrupt", findings[0])
        self.assertIn("omarchy-update", findings[0])

    def test_sync_db_findings_tarfile_fallback_without_bsdtar(self):
        temp, path = make_sync_dir(core=b"\x00" * 1024, extra=sample_sync_db_bytes())
        with temp, patch.object(apps.shutil, "which", return_value=None):
            findings = apps.sync_db_findings(path)
        self.assertEqual(len(findings), 1)
        self.assertIn("core.db", findings[0])
        self.assertIn("corrupt", findings[0])
        self.assertIn("omarchy-update", findings[0])

    def test_lookup_prefers_exact_names_and_refuses_ties(self):
        def row(name, display, *aliases):
            return {"name": name, "display_name": display, "search_aliases": [*aliases, name]}

        rows = [
            row("dev-ruby", "Ruby on Rails", "ruby"),
            row("ruby", "Ruby"),
            row("ai-herdr-desktop", "Herdr Desktop", "herdr"),
            row("herdr", "Herdr"),
            row("launcher:agent", "Claude Code", "gpu-lib32"),
            row("claude-code", "Claude Code", "agent-x"),
            row("go", "Go (pacman)"),
            row("dev-go", "Go"),
            row("rust", "Rust (pacman)"),
            row("dev-rust", "Rust (mise)"),
            row("claude-desktop", "Claude Desktop", "agent-x"),
        ]
        helper = {"key": "gpu-lib32", "route": ["gaming", "gpu-lib32"], "helper": True}
        with patch.object(apps, "enriched_catalog", return_value={"gpu-lib32": helper}):
            for key, expected in {
                "Ruby": "ruby",
                "Herdr": "herdr",
                "claude code": "claude-code",
                "ruby on rails": "dev-ruby",
                # The displayed name decides. The exact package name still reaches the package.
                "Go": "dev-go",
                "go": "go",
                "Rust": "dev-rust",
                "Go (pacman)": "go",
                "gpu-lib32": "gpu-lib32",
            }.items():
                self.assertEqual(apps.lookup(rows, key)["name"], expected)
            self.assertEqual(apps.lookup(rows, "gpu-lib32")["route"], helper["route"])
            with self.assertRaisesRegex(ValueError, "claude-code, claude-desktop"):
                apps.lookup(rows, "agent-x")

    def test_display_url_hides_tokens_in_hosts_and_dotted_webhooks(self):
        token = "gh" + "p_" + "a" * 30
        self.assertEqual(apps._display_url(f"https://{token}.example.org/x"), "")
        mixed = "AK" + "IA" + "B" * 16
        for host in (mixed, f"user@{mixed}:8443"):
            self.assertEqual(apps._display_url(f"https://{host}/x"), "")
        hook = "https://discord.com./api/webhooks/123/" + "b" * 20
        self.assertEqual(apps._display_url(hook), "https://discord.com.")
        self.assertEqual(apps._display_url("https://example.org/docs?x=1"), "https://example.org/docs")

    def test_pacman_sync_lookup_found(self):
        result = RunResult(0, b"Name            : foo\n", b"")
        with (
            patch.object(apps, "run", return_value=result) as run_mock,
            patch.object(apps, "sync_db_findings", return_value=[]),
        ):
            status, detail = apps.pacman_sync_lookup("foo")
        self.assertEqual(status, "found")
        self.assertIn("Name", detail)
        run_mock.assert_called_once_with(
            "pacman", "-Si", "--", "foo", env={"LC_ALL": "C"}, check=False, return_result=True
        )

    def test_pacman_sync_lookup_exact_not_found_only_when_db_healthy(self):
        result = RunResult(1, b"", b"error: package 'foo' was not found\n")
        with (
            patch.object(apps, "run", return_value=result),
            patch.object(apps, "sync_db_findings", return_value=[]),
        ):
            status, detail = apps.pacman_sync_lookup("foo")
        self.assertEqual(status, "not_found")
        self.assertIn("was not found", detail)

        with (
            patch.object(apps, "run", return_value=result),
            patch.object(apps, "sync_db_findings", return_value=["missing core.db"]),
        ):
            status, _ = apps.pacman_sync_lookup("foo")
        self.assertEqual(status, "error")

    def test_pacman_sync_lookup_other_errors_are_error(self):
        for result in (
            RunResult(1, b"", b"error: failed to prepare transaction\n"),
            RunResult(1, b"", b"error: database file could not be opened\n"),
            RunResult(
                1,
                b"",
                b"error: could not open file core.db: Unrecognized archive format\n"
                b"error: package 'foo' was not found\n",
            ),
            RunResult(
                1,
                b"",
                b"warning: database file for 'multilib' does not exist\n"
                b"error: package 'foo' was not found\n",
            ),
            RunResult(1, b"unexpected stdout\n", b"error: package 'foo' was not found\n"),
            RunResult(0, b"", b"error: package 'foo' was not found\n"),
            RunResult(0, b"", b""),
        ):
            with (
                patch.object(apps, "run", return_value=result),
                patch.object(apps, "sync_db_findings", return_value=[]),
            ):
                status, _ = apps.pacman_sync_lookup("foo")
            self.assertEqual(status, "error")

    def test_sync_db_findings_checks_configured_repos(self):
        temp, path = make_sync_dir()
        with (
            temp,
            patch.object(apps, "SYNC_DB", path),
            patch.object(apps, "_configured_sync_repos", return_value=("core", "extra", "multilib")),
        ):
            findings = apps.sync_db_findings()
        self.assertEqual(len(findings), 1)
        self.assertIn("multilib.db", findings[0])
        self.assertIn("omarchy-update", findings[0])

    def test_pacman_lookup_escapes_regex_in_package_name(self):
        result = RunResult(1, b"", b"error: package 'gtk+extra' was not found\n")
        with (
            patch.object(apps, "run", return_value=result),
            patch.object(apps, "sync_db_findings", return_value=[]),
        ):
            status, _ = apps.pacman_sync_lookup("gtk+extra")
        self.assertEqual(status, "not_found")

    def test_curated_fallback_branches(self):
        row = package_row("curatedapp", installer_kind="curated", installer_packages=["curatedpkg"])
        with patch.object(apps.shutil, "which", return_value=None):
            with patch.object(apps, "pacman_sync_lookup", return_value=("found", "info")):
                self.assertEqual(apps.command(row, "install"), ["omarchy", "pkg", "add", "curatedpkg"])
            with patch.object(apps, "pacman_sync_lookup", return_value=("not_found", "missing")):
                self.assertEqual(apps.command(row, "install"), ["yay", "-Sa", "--", "curatedpkg"])
            with (
                patch.object(apps, "pacman_sync_lookup", return_value=("error", "db failed")),
                patch.object(apps, "sync_db_findings", return_value=["core.db is missing"]),
            ):
                with self.assertRaises(ValueError) as ctx:
                    apps.command(row, "install")
                self.assertIn("omarchy-update", str(ctx.exception))
                self.assertNotIn("pacman -Sy", str(ctx.exception))

            multi = package_row(
                "curatedmulti", installer_kind="curated", installer_packages=["pkg-a", "pkg-b"]
            )
            with (
                patch.object(
                    apps,
                    "pacman_sync_lookup",
                    side_effect=lambda p: ("found", "info") if p == "pkg-a" else ("not_found", ""),
                ),
                self.assertRaisesRegex(ValueError, "mixed repository and AUR"),
            ):
                apps.command(multi, "install")

    def test_regular_package_lookup_branches(self):
        row = package_row("foo")
        with patch.object(apps, "pacman_sync_lookup", return_value=("found", "info")):
            self.assertEqual(apps.command(row, "install"), ["omarchy", "pkg", "add", "foo"])
        with patch.object(apps, "pacman_sync_lookup", return_value=("not_found", "missing")):
            self.assertEqual(apps.command(row, "install"), ["yay", "-Sa", "--", "foo"])
        with (
            patch.object(apps, "pacman_sync_lookup", return_value=("error", "db failed")),
            patch.object(apps, "sync_db_findings", return_value=["core.db is missing"]),
        ):
            with self.assertRaises(ValueError) as ctx:
                apps.command(row, "install")
            self.assertIn("omarchy-update", str(ctx.exception))
            self.assertNotIn("pacman -Sy", str(ctx.exception))

    def test_regular_manual_package_error_still_raises(self):
        row = package_row("foo", manual=True)
        with (
            patch.object(apps, "pacman_sync_lookup", return_value=("error", "db failed")),
            self.assertRaises(ValueError),
        ):
            apps.command(row, "install")
        with patch.object(apps, "pacman_sync_lookup", return_value=("not_found", "missing")):
            with self.assertRaises(ValueError) as ctx:
                apps.command(row, "install")
            self.assertIn("missing from enabled repositories", str(ctx.exception))

    def test_explicit_aur_bypasses_pacman_lookup_even_with_bad_dbs(self):
        row = package_row("aurpkg", aur=True)
        with (
            patch.object(apps, "pacman_sync_lookup", side_effect=AssertionError("should not run")),
            patch.object(apps, "sync_db_findings", return_value=["core.db is missing"]),
        ):
            self.assertEqual(apps.command(row, "install"), ["yay", "-Sa", "--", "aurpkg"])

    def test_bitwarden_cli_node_conflict_with_found_lookup(self):
        row = package_row("bitwarden-cli")
        info = "Name            : bitwarden-cli\nDepends On      : nodejs-lts-iron\n"
        with (
            patch.object(apps, "pacman_sync_lookup", return_value=("found", info)),
            patch.object(apps, "run", return_value="nodejs"),
            patch.object(apps.shutil, "which", return_value="/usr/bin/mise"),
            patch.object(apps, "BW_MISE", Path("/tmp/omasync-test-bitwarden.toml")),
            patch.object(apps, "load", return_value={}),
        ):
            self.assertEqual(
                apps.command(row, "install"),
                ["mise", "use", "--path", "/tmp/omasync-test-bitwarden.toml", "bitwarden@latest"],
            )
        with (
            patch.object(apps, "pacman_sync_lookup", return_value=("found", info)),
            patch.object(apps, "run", return_value="nodejs"),
            patch.object(apps.shutil, "which", return_value=None),
            self.assertRaises(apps.InstallError),
        ):
            apps.command(row, "install")

    def test_aur_rpc_check_found_and_missing_and_encoding(self):
        calls = []

        def fake_urlopen(url, timeout=None):
            calls.append((url, timeout))
            return FakeResponse({"resultcount": 1, "results": [{"Name": "gtk+"}]})

        with patch.object(apps.urllib.request, "urlopen", fake_urlopen):
            result = apps.aur_rpc_check("gtk+")
        self.assertEqual(result["state"], "found")
        self.assertEqual(calls[0][1], 5)
        self.assertEqual(calls[0][0], "https://aur.archlinux.org/rpc/v5/info?arg[]=gtk%2B")

        with patch.object(
            apps.urllib.request,
            "urlopen",
            lambda url, timeout=None: FakeResponse({"resultcount": 0, "results": []}),
        ):
            result = apps.aur_rpc_check("missingpkg")
        self.assertEqual(result["state"], "missing")
        self.assertIn("missingpkg", result["warning"])

    def test_aur_rpc_check_offline_and_invalid_response(self):
        def fail(url, timeout=None):
            raise TimeoutError("timed out")

        with patch.object(apps.urllib.request, "urlopen", fail):
            self.assertEqual(apps.aur_rpc_check("foo")["state"], "offline")

        with patch.object(
            apps.urllib.request, "urlopen", lambda url, timeout=None: FakeResponse(b"not json")
        ):
            self.assertEqual(apps.aur_rpc_check("foo")["state"], "offline")

        with patch.object(
            apps.urllib.request, "urlopen", lambda url, timeout=None: FakeResponse({"resultcount": "x"})
        ):
            self.assertEqual(apps.aur_rpc_check("foo")["state"], "offline")

        with patch.object(
            apps.urllib.request,
            "urlopen",
            lambda url, timeout=None: FakeResponse(
                {"version": 5, "type": "error", "error": "rate limit", "resultcount": 0, "results": []}
            ),
        ):
            self.assertEqual(apps.aur_rpc_check("foo")["state"], "offline")

        class IncompleteResponse(FakeResponse):
            def read(self, limit=-1):
                raise http.client.IncompleteRead(b'{"resultcount":')

        with patch.object(
            apps.urllib.request, "urlopen", lambda url, timeout=None: IncompleteResponse(b"")
        ):
            self.assertEqual(apps.aur_rpc_check("foo")["state"], "offline")

        oversized = b" " * (apps.AUR_RPC_MAX_BYTES + 10)
        with patch.object(
            apps.urllib.request, "urlopen", lambda url, timeout=None: FakeResponse(oversized)
        ):
            result = apps.aur_rpc_check("foo")
            self.assertEqual(result["state"], "offline")
            self.assertIn("size limit", result["warning"])

    def test_apply_aur_missing_warning_in_confirm_before_yay(self):
        row = package_row("missingpkg", aur=True)
        prompts = []
        run_calls = []
        stderr = io.StringIO()
        with (
            patch.object(
                apps, "aur_rpc_check", return_value={"state": "missing", "warning": "not in AUR"}
            ),
            patch.object(apps, "run", side_effect=lambda *cmd, **kw: run_calls.append((cmd, kw)) or ""),
            patch.object(apps, "dump", return_value=None),
            patch.object(apps, "read_json_under", return_value=[]),
            redirect_stderr(stderr),
        ):
            apps.apply(row, "install", prompts.append)
        self.assertEqual(len(prompts), 1)
        self.assertIn("not in AUR", prompts[0])
        self.assertIn("not in AUR", stderr.getvalue())
        self.assertIn("yay -Sa -- missingpkg", prompts[0])
        self.assertEqual(run_calls[0][0][0], "yay")
        self.assertTrue(run_calls[0][1].get("interactive"))

    def test_apply_does_not_call_aur_rpc_for_repo_package(self):
        row = package_row("foo")
        with (
            patch.object(apps, "pacman_sync_lookup", return_value=("found", "info")),
            patch.object(apps, "aur_rpc_check", side_effect=AssertionError("should not run")),
            patch.object(apps, "run", return_value=""),
            patch.object(apps, "dump", return_value=None),
            patch.object(apps, "read_json_under", return_value=[]),
        ):
            apps.apply(row, "install", lambda message: None)

    def test_doctor_includes_sync_db_findings(self):
        module = load_cli_module()

        class FakeRepo:
            path = Path("/tmp/fake-repo")

            def exists(self):
                return False

        with (
            patch.object(module.apps, "sync_db_findings", return_value=["sync db finding"]),
            patch.object(module.cfg, "validate", return_value=None),
            patch.object(module.cfg, "config", return_value={}),
            patch.object(module.cfg, "plugin_drift", return_value=[{"value": "plugin drift notice"}]),
            patch.object(
                module.extras,
                "snapshot",
                return_value={"launchers": [], "plugins": [], "themes": []},
            ),
            patch.object(module, "profile", return_value="test"),
        ):
            result = module.checkup(FakeRepo())
        self.assertIn("sync db finding", result["findings"])
        self.assertIn("plugin drift notice", result["findings"])


class PermissionTests(unittest.TestCase):
    """Which rows Omasync offers to install or remove."""

    def test_protected_packages_plugins_and_themes_are_never_offered(self):
        installed = {"package": True, "installed": True}
        for row in (
            package_row("sudo", protected=True, **installed),
            package_row("sudo", protected=True, manual=True, aur=True, custom=True, **installed),
            package_row("plugin:example.sample", **installed),
            package_row("theme:aurora", manual=True, **installed),
            package_row("sample", app_type="plugin", aur=True, **installed),
            package_row("sample", app_type="theme", default=True, **installed),
        ):
            with self.subTest(row=row["name"], app_type=row.get("app_type")):
                self.assertFalse(apps.can_install(row))
                self.assertFalse(apps.can_remove(row))

    def test_other_rows_follow_their_installer(self):
        for installer, offered in (
            ("package", True),
            ("curated", True),
            ("omarchy", True),
            ("manual", False),
            ("unavailable", False),
        ):
            with self.subTest(installer):
                row = package_row("sample", installer_kind=installer)
                self.assertEqual(apps.can_install(row), offered)
                # Saving an exact package or AUR name overrides how Omarchy lists it.
                self.assertTrue(apps.can_install({**row, "manual": True}))
                self.assertTrue(apps.can_install({**row, "aur": True}))
        self.assertTrue(apps.can_remove(package_row("sample", package=True)))
        self.assertFalse(apps.can_remove(package_row("dev-ruby", route=["dev-env", "ruby"])))
        self.assertTrue(apps.can_remove(package_row("launcher:Maps", default=True)))
        self.assertFalse(apps.can_remove(package_row("launcher:Mica", default=False)))
        self.assertTrue(apps.can_remove(package_row("launcher:Docs", custom=True)))

    def test_protected_packages_refuse_the_remove_command(self):
        with self.assertRaisesRegex(ValueError, "manually"):
            apps.command(package_row("sudo", protected=True, package=True), "remove")


class DatabaseArchiveTests(unittest.TestCase):
    """The package database check used when bsdtar is not installed."""

    def archive(self, names, mode="w:gz"):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        path = Path(temp.name) / "sample.db"
        with tarfile.open(path, mode) as archive:
            for name in names:
                archive.addfile(tarfile.TarInfo(name))
        return path

    def test_truncated_archive_is_refused(self):
        path = self.archive(["sample-1.0-1", "sample-1.0-1/desc"])
        self.assertTrue(apps._sync_db_tarfile_ok(path))
        whole = path.read_bytes()
        for size in (0, 5, 20, len(whole) // 2):
            with self.subTest(size=size):
                path.write_bytes(whole[:size])
                self.assertFalse(apps._sync_db_tarfile_ok(path))
        path.unlink()
        self.assertFalse(apps._sync_db_tarfile_ok(path))

    def test_plain_archive_cut_inside_a_later_header_is_refused(self):
        path = self.archive(["sample-1.0-1", "sample-1.0-1/desc"], "w:")
        path.write_bytes(path.read_bytes()[: tarfile.BLOCKSIZE + 100])
        self.assertFalse(apps._sync_db_tarfile_ok(path))

    def test_only_the_first_thousand_members_are_read(self):
        folders = [f"sample-{number}-1" for number in range(1100)]
        self.assertFalse(apps._sync_db_tarfile_ok(self.archive([*folders, "sample-0-1/desc"])))
        self.assertTrue(
            apps._sync_db_tarfile_ok(self.archive([*folders[:999], "sample-0-1/desc", *folders[999:]]))
        )
        self.assertFalse(apps._sync_db_tarfile_ok(self.archive(folders[:3])))


class AppInstallTests(SandboxCase):
    """Installs planned and applied against a disposable home."""

    def test_curated_install_and_source_override(self):
        result = self.py("""
import apps,json
from common import RunResult
apps.run=lambda *args,**kw: RunResult(0, b'pkg\\n', b'') if kw.get('return_result') else 'pkg'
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
        self.write(".config/omasync/config.toml", '[apps]\ninstall=["bitwarden-cli"]')
        self.py("""
import apps,configuration as c
from types import SimpleNamespace
apps.shutil=SimpleNamespace(which=lambda name:name)
apps.OM=apps.HOME/"stock"
apps.LOCAL_DB=apps.HOME/"pacman-local"
apps.APPLICATIONS=apps.HOME/"usr-apps"
apps.catalog=lambda:{}
apps.defaults=lambda:set()
apps.launchers=lambda:set()
provider="nodejs"
installed=False
calls=[]
from common import RunResult
def run(*args,**kw):
    global installed
    if args[:2]==("pacman","-Si"):
        info="Depends On      : nodejs-lts-jod  argon2  semver\\nOptional Deps : None"
        return RunResult(0, info.encode(), b"") if kw.get("return_result") else info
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
        self.write(".config/omasync/config.toml", '[apps]\ninstall=["one","two"]')
        self.py("""
import apps,configuration as c
apps.OM=apps.HOME/"stock"
apps.LOCAL_DB=apps.HOME/"pacman-local"
apps.APPLICATIONS=apps.HOME/"usr-apps"
apps.catalog=lambda:{}
apps.defaults=lambda:set()
apps.launchers=lambda:set()
attempts=[]
from common import RunResult
def run(*args,**kw):
    if args[0]=="pacman":
        if args[1]=="-Si":
            return RunResult(0, b"package\\n", b"") if kw.get("return_result") else "package"
        return ""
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

    def test_curated_menu_install_and_overrides(self):
        self.py("""
import apps
from common import RunResult
from types import SimpleNamespace
row = {
    "name": "sample-pkg",
    "route": [],
    "installer_kind": "curated",
    "installer_packages": ["sample-pkg", "sample-extra"],
    "manual": False,
    "aur": False,
}
import io, tarfile
db_dir = apps.HOME / "sync-db"
db_dir.mkdir(exist_ok=True)
buf = io.BytesIO()
with tarfile.open(fileobj=buf, mode="w:gz") as tf:
    payload = b"%NAME%\\nsample\\n"
    info = tarfile.TarInfo("sample-1.0-1/desc")
    info.size = len(payload)
    tf.addfile(info, io.BytesIO(payload))
db_bytes = buf.getvalue()
for db in ("core.db", "extra.db"):
    (db_dir / db).write_bytes(db_bytes)
apps.SYNC_DB = db_dir
apps.shutil = SimpleNamespace(which=lambda exe: "/usr/bin/" + exe if exe == "omarchy-pkg-add-curated" else None)
apps.run = lambda *args, **kw: (
    RunResult(0, b"repo-info\\n", b"") if kw.get("return_result") else "repo-info"
) if args[:2] == ("pacman", "-Si") else ""
assert apps.command(row, "install") == ["omarchy-pkg-add-curated", "sample-pkg", "sample-extra"]

# Fallback when helper is absent.
apps.shutil = SimpleNamespace(which=lambda exe: None)
assert apps.command(row, "install") == ["omarchy", "pkg", "add", "sample-pkg", "sample-extra"]

# Fallback to AUR when absent from sync repos (keeps all curated packages).
apps.run = lambda *args, **kw: (
    RunResult(1, b"", f"error: package '{args[-1]}' was not found\\n".encode())
    if kw.get("return_result")
    else ""
)
assert apps.command(row, "install") == ["yay", "-Sa", "--", "sample-pkg", "sample-extra"]

# Explicit apps.packages / apps.aur overrides take precedence over curated helper.
apps.shutil = SimpleNamespace(which=lambda exe: "/usr/bin/" + exe)
apps.run = lambda *args, **kw: (
    RunResult(0, b"repo-info\\n", b"") if kw.get("return_result") else "repo-info"
) if args[:2] == ("pacman", "-Si") else ""
assert apps.command(dict(row, manual=True), "install") == ["omarchy", "pkg", "add", "sample-pkg"]
assert apps.command(dict(row, aur=True), "install") == ["yay", "-Sa", "--", "sample-pkg"]

# Manual menu-only metadata refuses automated install.
try:
    apps.command(dict(row, name="ollama", installer_kind="manual", installer_packages=[]), "install")
except ValueError as exc:
    assert "manually" in str(exc).lower()
else:
    raise AssertionError("expected manual install refusal")
""")

    def apply(self, row, action, prelude=""):
        """Apply one row in the sandbox and return its prompts, result, and error."""
        return json.loads(
            self.py(f"""
import apps, json
{prelude}
out = {{"prompts": []}}
try:
    out["result"] = apps.apply({row!r}, {action!r}, out["prompts"].append)
except Exception as exc:
    out["error"] = [type(exc).__name__, str(exc)]
print("\\n" + json.dumps(out))
""").splitlines()[-1]
        )

    def test_failed_removal_keeps_the_original_error(self):
        self.stub_bin("sudo", 'echo "$*" > "$HOME/sudo-args"\nexit 3\n')
        row = package_row("sample", package=True)
        out = self.apply(row, "remove")
        self.assertEqual(out["prompts"], ["sudo pacman -R -- sample"])
        self.assertEqual((self.home / "sudo-args").read_text(), "pacman -R -- sample\n")
        self.assertEqual(out["error"], ["ValueError", "sudo exited with 3"])

    def test_failed_install_names_the_package(self):
        self.stub_bin("omarchy", "exit 4\n")
        out = self.apply(package_row("sample", route=["service", "sample"]), "install")
        self.assertEqual(out["error"][0], "InstallError")
        self.assertIn("Could not install sample: omarchy exited with 4", out["error"][1])

    def test_terminal_install_warns_that_the_default_changes(self):
        self.stub_bin("omarchy", 'echo "$*" > "$HOME/omarchy-args"\n')
        out = self.apply(package_row("kitty", route=["terminal", "kitty"]), "install")
        self.assertEqual(
            out["prompts"], ["omarchy install terminal kitty (also changes the default terminal)"]
        )
        self.assertEqual(out["result"], {"action": "install", "name": "kitty"})
        self.assertEqual((self.home / "omarchy-args").read_text(), "install terminal kitty\n")
        out = self.apply(package_row("zen", route=["browser", "zen"]), "install")
        self.assertEqual(out["prompts"], ["omarchy install browser zen"])

    def test_cancelled_install_runs_nothing(self):
        self.stub_bin("omarchy", 'touch "$HOME/ran"\n')
        self.py(f"""
import apps
def cancel(message):
    raise KeyboardInterrupt
try:
    apps.apply({package_row("kitty", route=["terminal", "kitty"])!r}, "install", cancel)
except KeyboardInterrupt:
    pass
else:
    raise AssertionError("ignored the cancellation")
""")
        self.assertFalse((self.home / "ran").exists())

    def test_mise_install_must_provide_bitwarden(self):
        self.stub_bin(
            "pacman",
            'case "$1" in -Si) printf "Name : bitwarden-cli\\nDepends On : nodejs-lts-jod\\n" ;;'
            " -Qq) echo nodejs ;; esac\n",
        )
        self.stub_bin(
            "mise",
            'echo "$*" >> "$HOME/mise-args"\n'
            '[ "$1" = which ] && [ -f "$HOME/bw-ready" ] && echo bitwarden\nexit 0\n',
        )
        row = package_row("bitwarden-cli")
        out = self.apply(row, "install")
        self.assertIn("standalone CLI?", out["prompts"][0])
        self.assertEqual(out["error"][0], "InstallError")
        self.assertIn("mise could not resolve bw", out["error"][1])
        calls = (self.home / "mise-args").read_text().splitlines()
        self.assertTrue(calls[0].startswith("use --path "), calls)
        self.assertEqual(calls[1], "which bw --plugin")
        self.write("bw-ready", "")
        self.assertEqual(self.apply(row, "install")["result"]["name"], "bitwarden-cli")


if __name__ == "__main__":
    unittest.main()

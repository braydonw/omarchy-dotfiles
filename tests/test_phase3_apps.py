"""Phase 3 app diagnostics and AUR preflight tests."""

import http.client
import importlib.machinery
import importlib.util
import io
import json
import sys
import tarfile
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
import apps
from common import RunResult

CLI = ROOT / "bin/omasync"


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload if isinstance(payload, bytes) else json.dumps(payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, limit=-1):
        return self.payload if limit is None or limit < 0 else self.payload[:limit]


def make_valid_db(name="sample-1.0-1"):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        data = b"%NAME%\nsample\n"
        info = tarfile.TarInfo(f"{name}/desc")
        info.size = len(data)
        tf.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def make_sync_dir(core=None, extra=None, *, default_valid=True):
    temp = tempfile.TemporaryDirectory()
    path = Path(temp.name)
    valid = make_valid_db() if default_valid else None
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


class Phase3AppsTests(unittest.TestCase):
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
        temp, path = make_sync_dir(core=b"\x00" * 1024, extra=make_valid_db())
        with temp:
            findings = apps.sync_db_findings(path)
        self.assertEqual(len(findings), 1)
        self.assertIn("core.db", findings[0])
        self.assertIn("corrupt", findings[0])
        self.assertIn("omarchy-update", findings[0])

    def test_sync_db_findings_tarfile_fallback_without_bsdtar(self):
        temp, path = make_sync_dir(core=b"\x00" * 1024, extra=make_valid_db())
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
        loader = importlib.machinery.SourceFileLoader("omasync_cli_phase3", str(CLI))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        module = importlib.util.module_from_spec(spec)
        loader.exec_module(module)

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


if __name__ == "__main__":
    unittest.main()

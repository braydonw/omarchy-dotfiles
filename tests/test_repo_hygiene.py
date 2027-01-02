"""Static checks on the shipped files, and removal of tracked Git metadata."""

import json
import re
import shutil
import unittest

from support.paths import ROOT, shipped_js_files, shipped_qml_files
from support.sandbox import DotfilesCase, SandboxCase


class ShippedFileTests(SandboxCase):
    def test_plain_text(self):
        view = "\n".join(p.read_text() for p in shipped_qml_files())
        self.assertEqual(view.count("Text {"), view.count("textFormat: Text.PlainText"))
        self.assertNotIn("Text.AutoText", view)
        self.assertIn("text: Safe.tipText(message)", view)
        app_row = (ROOT / "components/AppRow.qml").read_text()
        self.assertIn("tooltipText: Safe.tipText(", app_row)
        self.assertIn('row.panel.t("tip.install").arg(row.displayLabel)', app_row)
        plugin = (ROOT / "Omasync.qml").read_text()
        manifest = json.loads((ROOT / "manifest.json").read_text())
        self.assertEqual(manifest["id"], "braydonw.omasync")
        self.assertEqual(manifest["entryPoints"]["barWidget"], "Omasync.qml")
        self.assertIn('moduleName: "braydonw.omasync"', plugin)
        self.assertIn('ipcTarget: "braydonw.omasync"', plugin)
        self.assertIn('return translations.t("status." + root.indicator)', plugin)
        self.assertIn('translations.t("status.dirtyBehind")', plugin)
        self.assertIn('translations.t("status.conflict")', plugin)
        shell_rc = (ROOT / "shell.bash").read_text()
        self.assertIn(" -o default omasync", shell_rc)
        self.assertIn(" changed ", shell_rc)
        self.assertIn(" edit ", shell_rc)
        self.assertNotIn("df()", shell_rc)
        self.assertNotIn("bar.run(", view)
        self.assertNotIn("shell=True", (ROOT / "lib/common.py").read_text())

    @unittest.skipUnless(shutil.which("node"), "Node is needed to run the QML JavaScript helper")
    def test_tooltip_text(self):
        helper = (ROOT / "components/Safe.js").read_text().removeprefix(".pragma library")
        value = 'Install & <img src="https://example.invalid/icon">\x01\x85\u202e\n' + "x" * 400
        result = self.cmd("node", "-e", helper + f"\nprocess.stdout.write(tipText({json.dumps(value)}))")
        self.assertEqual(len(result), 360)
        self.assertTrue(result.startswith('Install ＆ ‹img src="https://example.invalid/icon"›   \n'))
        self.assertNotIn("&", result)
        self.assertNotIn("\u202e", result)
        self.assertNotIn("\x85", result)

    def test_stdio_collector_is_banned_across_qml(self):
        for qml_file in shipped_qml_files():
            self.assertNotIn("StdioCollector", qml_file.read_text(), str(qml_file))

    def test_repo_hygiene_png_metadata_and_changelog_version_sync(self):
        self.py(f"""
import pathlib, secret_scan
for p in sorted(pathlib.Path({str(ROOT / "docs/screenshots")!r}).glob("*.png")):
    ok, reason = secret_scan.validate_png_icon(p.read_bytes())
    assert ok, f"{{p.name}}: {{reason}}"
""")
        manifest = json.loads((ROOT / "manifest.json").read_text())
        version = manifest["version"]
        changelog = (ROOT / "CHANGELOG.md").read_text()
        self.assertRegex(changelog, rf"(?m)^## \[{re.escape(version)}\] - \d{{4}}-\d{{2}}-\d{{2}}$")
        self.assertIn(
            f"[Unreleased]: https://github.com/braydonw/omasync/compare/v{version}...HEAD", changelog
        )
        self.assertRegex(
            changelog,
            rf"(?m)^\[{re.escape(version)}\]: https://github\.com/braydonw/omasync/compare/v.+\.\.\.v{re.escape(version)}$",
        )
        self.assertTrue((ROOT / "SECURITY.md").is_file())
        dashboard = (ROOT / "Dashboard.qml").read_text()
        self.assertIn("acknowledgePush", dashboard)
        self.assertIn("isNetworkArgs", dashboard)
        file_row = (ROOT / "components/FileRow.qml").read_text()
        self.assertIn("owner_only", file_row)
        self.assertIn("tip.ownerOnly", file_row)

    @unittest.skipUnless((ROOT / ".git").exists(), "A Git checkout is needed to list shipped files")
    def test_every_tracked_qml_file_is_checked(self):
        # A screen in a new folder would otherwise escape the checks in this file.
        listed = self.cmd("git", "-C", ROOT, "ls-files", "--", "*.qml", "*.js").splitlines()
        shipped = {path for path in listed if not path.startswith("tests/")}
        checked = {str(path.relative_to(ROOT)) for path in (*shipped_qml_files(), *shipped_js_files())}
        self.assertEqual(shipped - checked, set())


class MetadataRemovalTests(DotfilesCase):
    def track_metadata(self, path=".dotfiles/legacy", content="metadata\n"):
        self.write(path, content)
        self.git("add", "-f", path)
        self.git("commit", "-m", "Track metadata")
        return self.git("rev-parse", "HEAD").strip()

    def test_staged_metadata_deletion_is_checkpointed_without_reading_file(self):
        metadata = self.track_metadata(content="local metadata\n")
        self.git("rm", "--cached", ".dotfiles/legacy")
        self.py("""
import repository
from unittest.mock import patch
calls = []
real = repository.Repo.guard
def guard(self, path):
    calls.append(path)
    return real(self, path)
with patch.object(repository.Repo, "guard", guard):
    repository.Repo().commit_files([".dotfiles/legacy"], "Remove metadata")
assert ".dotfiles/legacy" not in calls
""")
        self.assertEqual(self.cli("status")["files"], [])
        self.assertEqual(self.cli("tracked"), [{"name": ".config/foo", "code": "tracked"}])
        self.assertEqual((self.home / ".dotfiles/legacy").read_text(), "local metadata\n")
        self.assertNotIn(".dotfiles/legacy", self.git("ls-tree", "-r", "--name-only", "HEAD"))
        failure = self.cli("restore", metadata, "--yes", fail=True)["failure"]
        self.assertIn("Git metadata", failure)

    def test_staged_metadata_rename_out_is_checkpointed(self):
        self.track_metadata(content="moved\n")
        moved = self.home / ".config/moved"
        (self.home / ".dotfiles/legacy").rename(moved)
        self.git("add", "-A", "--", ".dotfiles/legacy", ".config/moved")
        self.assertEqual(
            self.cli("status")["files"],
            [{"name": ".config/moved", "code": "R ", "original": ".dotfiles/legacy"}],
        )
        saved = self.cli("checkpoint-files", "--", "Move metadata", ".config/moved")
        self.assertEqual(saved["name"], "Move metadata")
        self.assertEqual(self.cli("status")["files"], [])
        self.assertEqual(moved.read_text(), "moved\n")
        tracked = self.git("ls-tree", "-r", "--name-only", "HEAD").splitlines()
        self.assertIn(".config/moved", tracked)
        self.assertNotIn(".dotfiles/legacy", tracked)

    def test_metadata_rename_destination_is_still_guarded(self):
        self.track_metadata(content="-----BEGIN OPENSSH PRIVATE KEY-----\n")
        moved = self.home / ".config/moved"
        (self.home / ".dotfiles/legacy").rename(moved)
        self.git("add", "-A", "--", ".dotfiles/legacy", ".config/moved")
        failure = self.cli("checkpoint-files", "--", "Move", ".config/moved", fail=True)["failure"]
        self.assertIn("Possible credential", failure)
        self.assertEqual(self.cli("status")["files"][0]["code"], "R ")

    def test_other_metadata_changes_stay_blocked(self):
        self.track_metadata()
        self.write(".dotfiles/legacy", "changed\n")
        self.git("add", "-f", ".dotfiles/legacy")
        failure = self.cli("checkpoint-files", "--", "x", ".dotfiles/legacy", fail=True)["failure"]
        self.assertIn("Git metadata", failure)
        self.git("reset", "-q", "HEAD", "--", ".dotfiles/legacy")
        self.git("restore", "--source=HEAD", "--worktree", "--", ".dotfiles/legacy")
        (self.home / ".dotfiles/legacy").unlink()
        failure = self.cli("checkpoint-files", "--", "x", ".dotfiles/legacy", fail=True)["failure"]
        self.assertIn("Git metadata", failure)
        self.git("restore", "--source=HEAD", "--worktree", "--", ".dotfiles/legacy")
        self.write(".dotfiles/new", "metadata\n")
        self.git("add", "-f", ".dotfiles/new")
        failure = self.cli("checkpoint-files", "--", "x", ".dotfiles/new", fail=True)["failure"]
        self.assertIn("Git metadata", failure)

    def test_suggestion_still_blocks_metadata_deletion(self):
        self.track_metadata()
        self.git("rm", "--cached", ".dotfiles/legacy")
        self.py("""
import repository, suggestion
from unittest.mock import patch
with patch.object(suggestion, "generate") as generate:
    try:
        suggestion.suggest(repository.Repo(), [".dotfiles/legacy"])
    except ValueError as error:
        assert "sensitive" in str(error).lower()
    else:
        raise AssertionError("expected refusal")
assert not generate.called
""")


if __name__ == "__main__":
    unittest.main()

"""Disposable tests for checkpointing removal of tracked Git metadata paths."""

import unittest

import test_dotfiles


class TestMetadataRemoval(unittest.TestCase):
    setUp = test_dotfiles.Dotfiles.setUp
    cmd = test_dotfiles.Dotfiles.cmd
    cli = test_dotfiles.Dotfiles.cli
    py = test_dotfiles.Dotfiles.py
    write = test_dotfiles.Dotfiles.write

    def git(self, *args):
        return self.cmd("git", "--git-dir", self.repo, "--work-tree", self.home, *args)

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

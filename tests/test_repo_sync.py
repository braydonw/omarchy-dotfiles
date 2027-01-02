"""Fetch, pull, push, sync, and restore against disposable local remotes."""

import fcntl
import hashlib
import json
import unittest

from support.sandbox import DotfilesCase


class RestoreTests(DotfilesCase):
    def test_checkpoint_restore_keeps_history(self):
        f = self.write(".config/foo", "two")
        self.write(".config/new", "untracked")
        self.cli("checkpoint", "<img src='bad'>")
        self.assertIn("+two", self.cli("compare", self.initial))
        self.assertEqual(self.cli("history")[0]["name"], "<img src='bad'>")
        preview = self.cli("restore", self.initial, "--dry-run")
        self.assertEqual(preview["action"], "restore")
        self.assertEqual(preview["oid"], self.initial)
        self.assertEqual(preview["files"], [".config/foo"])
        self.assertEqual(len(preview["review_token"]), 64)
        self.assertEqual(f.read_text(), "two")
        self.cli("restore", self.initial, "--yes")
        self.assertEqual(f.read_text(), "one\n")
        self.assertEqual(len(self.cli("history")), 3)
        self.assertEqual(len(self.cli("tracked")), 1)
        self.assertEqual(self.cli("status")["files"], [])
        f.write_text("uncommitted")
        self.cli("restore", self.initial, "--dry-run", fail=True)
        self.cli("restore", self.initial, "--yes", fail=True)
        self.assertEqual(f.read_text(), "uncommitted")

    def test_restore_rejects_a_wrong_review(self):
        self.write(".config/foo", "v2\n")
        self.cli("checkpoint", "Second")
        rest_prev = self.cli("restore", self.initial, "--dry-run")
        self.cli("restore", "--yes", "--expect-review", "0" * 64, self.initial, fail=True)
        self.cli("restore", "--yes", "--expect-review", rest_prev["review_token"], self.initial)
        self.assertEqual((self.home / ".config/foo").read_text(), "one\n")

    def test_restore_preview_hides_internal_state(self):
        self.write(".config/foo", "v2\n")
        self.cli("checkpoint", "Second")
        preview = self.cli("restore", self.initial, "--dry-run")
        self.assertNotIn("_items", preview)
        self.assertIn("review_token", preview)

    def test_restore_across_a_rename_leaves_nothing_staged(self):
        # Restoring across a rename (identical content -> porcelain R) succeeds cleanly with no
        # stranded staged changes.
        self.write(".config/oldname", "exact same content for rename detection\n")
        self.cli("add", ".config/oldname")
        c_old = self.cli("checkpoint", "Add oldname")["id"]
        (self.home / ".config/oldname").unlink()
        self.write(".config/newname", "exact same content for rename detection\n")
        self.cli("add", ".config/newname")
        self.cli("checkpoint", "Rename oldname to newname")
        restored = self.cli("restore", c_old, "--yes")
        self.assertTrue(restored["id"])
        self.assertEqual(self.cli("status")["files"], [])
        self.assertTrue((self.home / ".config/oldname").exists())
        self.assertFalse((self.home / ".config/newname").exists())
        tree_files = set(self.git("ls-tree", "-r", "--name-only", "HEAD").splitlines())
        self.assertIn(".config/oldname", tree_files)
        self.assertNotIn(".config/newname", tree_files)

    def test_restore_deletes_files_and_links_without_following_them(self):
        # Restoring a commit that deletes both a regular file and a tracked symlink succeeds
        # without following the symlink target.
        c_before_mix = self.git("rev-parse", "HEAD").strip()
        target_outside = self.base / "symlink-target-keep.txt"
        target_outside.write_text("do not touch\n")
        self.write(".config/mix-reg", "regular\n")
        (self.home / ".config/mix-link").symlink_to(target_outside)
        self.cli("add", ".config/mix-reg", ".config/mix-link")
        self.cli("checkpoint", "Add mixed regular file and symlink")
        restored_mix = self.cli("restore", c_before_mix, "--yes")
        self.assertTrue(restored_mix["id"])
        self.assertFalse((self.home / ".config/mix-reg").exists())
        self.assertFalse((self.home / ".config/mix-link").is_symlink())
        self.assertEqual(target_outside.read_text(), "do not touch\n")
        self.assertEqual(self.cli("status")["files"], [])

    def test_restore_rejects_replace_objects_and_assume_unchanged_or_skip_worktree_flags(self):
        self.write(".config/foo", "v2\n")
        self.cli("checkpoint", "Second")
        # Local edit hidden via git replace on HEAD blob is still caught because status uses no_replace=True.
        self.write(".config/foo", "uncommitted local edit\n")
        v2_oid = self.git("rev-parse", "HEAD:.config/foo").strip()
        edit_oid = self.git("hash-object", "-w", str(self.home / ".config/foo")).strip()
        self.git("replace", v2_oid, edit_oid)
        err = self.cli("restore", self.initial, "--yes", fail=True)["failure"]
        self.assertIn("Checkpoint your changes", err)
        self.git("replace", "-d", v2_oid)
        self.write(".config/foo", "v2\n")

        # Local edit hidden via --assume-unchanged is rejected before overwriting.
        self.git("update-index", "--assume-unchanged", "--", ".config/foo")
        self.write(".config/foo", "hidden assume-unchanged edit\n")
        err2 = self.cli("restore", self.initial, "--yes", fail=True)["failure"]
        self.assertIn("assume-unchanged", err2.lower())
        self.assertEqual((self.home / ".config/foo").read_text(), "hidden assume-unchanged edit\n")
        self.git("update-index", "--no-assume-unchanged", "--", ".config/foo")
        self.write(".config/foo", "v2\n")

        # Local edit hidden via --skip-worktree is rejected before overwriting.
        self.git("update-index", "--skip-worktree", "--", ".config/foo")
        self.write(".config/foo", "hidden skip-worktree edit\n")
        err3 = self.cli("restore", self.initial, "--yes", fail=True)["failure"]
        self.assertIn("skip-worktree", err3.lower())
        self.assertEqual((self.home / ".config/foo").read_text(), "hidden skip-worktree edit\n")
        self.git("update-index", "--no-skip-worktree", "--", ".config/foo")

    def test_restore_warns_about_high_risk_files(self):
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

    def test_restore_warns_about_high_risk_deletions(self):
        c_no_bashrc = self.git("rev-parse", "HEAD").strip()
        self.write(".bashrc", "export TEST=1\n")
        self.cli("add", ".bashrc")
        self.cli("checkpoint", "Add bashrc")
        del_prev = self.cli("restore", c_no_bashrc, "--dry-run")
        warn_text = "\n".join(del_prev.get("warnings", []))
        self.assertIn("deletion", warn_text.lower())
        self.assertIn(".bashrc", warn_text)

    def test_restore_keeps_untracked_files_where_the_old_version_was_a_file(self):
        self.write(".config/thing", "plain file\n")
        self.cli("add", ".config/thing")
        as_file = self.cli("checkpoint", "File")["id"]
        (self.home / ".config/thing").unlink()
        self.write(".config/thing/tracked", "tracked\n")
        self.git("add", "-A", "--", ".config/thing")
        self.git("commit", "-m", "Folder")
        folder = self.git("rev-parse", "HEAD").strip()
        self.write(".config/thing/untracked", "only copy\n")
        for args in (("--dry-run",), ("--yes",)):
            self.cli("restore", as_file, *args, fail=True)
            self.assertEqual((self.home / ".config/thing/untracked").read_text(), "only copy\n")
            self.assertEqual((self.home / ".config/thing/tracked").read_text(), "tracked\n")
            self.assertEqual(self.git("rev-parse", "HEAD").strip(), folder)
            self.assertEqual(self.cli("status")["files"], [])

    def test_restore_brings_back_a_removed_file_or_folder(self):
        self.write(".config/thing", "plain file\n")
        self.cli("add", ".config/thing")
        as_file = self.cli("checkpoint", "File")["id"]
        self.git("rm", "-q", "--", ".config/thing")
        self.cli("checkpoint", "Remove the file")
        self.write(".config/thing/one", "1\n")
        self.write(".config/thing/deep/two", "2\n")
        self.cli("add", ".config/thing/one", ".config/thing/deep/two")
        as_folder = self.cli("checkpoint", "Folder")["id"]
        self.git("rm", "-rq", "--", ".config/thing")
        self.cli("checkpoint", "Remove the folder")
        empty = self.git("rev-parse", "HEAD").strip()

        self.cli("restore", as_file, "--yes")
        self.assertEqual((self.home / ".config/thing").read_text(), "plain file\n")
        self.cli("restore", empty, "--yes")
        self.assertFalse((self.home / ".config/thing").exists())
        self.cli("restore", as_folder, "--yes")
        self.assertEqual((self.home / ".config/thing/deep/two").read_text(), "2\n")
        self.assertEqual(self.cli("status")["files"], [])
        self.assertEqual(self.cli("compare", as_folder), "")

    def test_restore_of_selected_files_leaves_the_others(self):
        self.write(".config/foo", "changed\n")
        self.write(".config/bar", "new\n")
        self.cli("add", ".config/bar")
        self.cli("checkpoint", "Two changes")
        preview = self.cli("restore", "--dry-run", self.initial, ".config/foo")
        self.assertEqual(preview["files"], [".config/foo"])
        self.cli("restore", "--yes", self.initial, ".config/foo")
        self.assertEqual((self.home / ".config/foo").read_text(), "one\n")
        self.assertEqual((self.home / ".config/bar").read_text(), "new\n")
        failure = self.cli("restore", "--yes", self.initial, ".config/foo", fail=True)["failure"]
        self.assertIn("No changes to restore.", failure)

    def test_discard_and_restore_back_up_the_current_files(self):
        self.write(".config/foo", "discarded text\n")
        self.cli("discard", "--yes", ".config/foo")
        self.write(".config/foo", "second version\n")
        self.cli("checkpoint", "Second")
        self.cli("restore", self.initial, "--yes")
        backups = (self.home / ".local/state/omasync/backups").glob("*/.config/foo")
        self.assertEqual(
            {path.read_text() for path in backups}, {"discarded text\n", "second version\n"}
        )


class SyncTests(DotfilesCase):
    def test_sync_and_divergence(self):
        remote = self.setup_remote()
        other = self.base / "laptop"
        self.cli("push", "--yes")
        self.cmd("git", "clone", remote, other)
        f = other / ".config/foo"
        f.write_text("remote")
        self.cmd("git", "-C", other, "commit", "-am", "laptop")
        self.cmd("git", "-C", other, "push")
        self.assertEqual(self.cli("fetch")["behind"], 1)
        self.write(".config/foo", "local edit")
        self.cli("--yes", "checkpoint-push", "--", "blocked", ".config/foo", fail=True)
        hist = self.cli("history")
        self.assertEqual(hist[0]["sync"], "unpulled")
        self.assertEqual(next(h for h in hist if h["sync"] != "unpulled")["id"], self.initial)
        self.write(".config/foo", "one\n")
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

    def test_sync_dry_run_previews(self):
        remote = self.setup_remote()
        other = self.base / "laptop"
        new_branch = self.cli("push", "--dry-run")
        self.assertEqual(new_branch["action"], "push")
        self.assertEqual(new_branch["branch"], "main")
        self.assertEqual(new_branch["upstream"], "")
        self.cli("push", "--yes")
        self.assertEqual(self.cli("pull", "--dry-run")["action"], "noop")
        self.assertEqual(self.cli("push", "--dry-run")["ahead"], 0)
        self.write(".config/foo", "local-edit")
        sync_preview = self.cli("sync", "--dry-run")
        self.assertEqual(sync_preview["action"], "sync")
        self.assertEqual(sync_preview["files"], [".config/foo"])
        self.cli("commit", "local commit")
        push_preview = self.cli("push", "--dry-run")
        self.assertEqual(push_preview["action"], "push")
        self.assertEqual(push_preview["ahead"], 1)
        self.assertEqual(push_preview["upstream"], "origin/main")
        self.cli("push", "--yes")
        self.cmd("git", "clone", remote, other)
        (other / ".config/foo").write_text("incoming")
        self.cmd("git", "-C", other, "commit", "-am", "incoming")
        self.cmd("git", "-C", other, "push")
        pull_preview = self.cli("pull", "--dry-run")
        self.assertEqual(pull_preview["action"], "pull")
        self.assertEqual(pull_preview["files"], [".config/foo"])
        self.assertEqual((self.home / ".config/foo").read_text(), "local-edit")
        self.cli("push", "--dry-run", fail=True)
        self.cli("pull", "--yes")
        self.assertEqual((self.home / ".config/foo").read_text(), "incoming")

    def test_local_settings_do_not_block_sync_or_checkpoint_push(self):
        remote = self.setup_remote()
        shell = self.write(".config/omarchy/shell.json", '{"version":1}')
        self.cli("add", str(shell))
        self.cli("checkpoint", "Track layout")
        self.cli("push", "--yes")
        self.write(".config/omasync/templates/shell.json", "invalid, must never be loaded")
        self.write(".config/superwhisper/preferences.json", '{"useDefaultInputDevice":true}')
        shell.write_text('{"version":1,"bar":{"layout":{}}}')
        self.write(".config/foo", "selected change")
        saved = self.cli("--yes", "checkpoint-push", "--", "Selected change", ".config/foo")
        self.assertEqual(self.cmd("git", "--git-dir", remote, "rev-parse", "HEAD").strip(), saved["id"])
        self.assertEqual(
            [r["name"] for r in self.cli("status")["files"]], [".config/omarchy/shell.json"]
        )
        self.cli("sync", "--yes")
        self.assertEqual(self.cli("status")["files"], [])
        self.assertEqual(self.cli("status")["ahead"], 0)
        self.assertEqual(
            self.cmd("git", "--git-dir", remote, "rev-parse", "HEAD").strip(),
            self.cmd("git", "--git-dir", self.repo, "rev-parse", "HEAD").strip(),
        )

    def test_pull_uses_the_reviewed_commit(self):
        remote = self.setup_remote()
        self.cli("push", "--yes")
        clone = self.base / "peer"
        self.cmd("git", "clone", str(remote), str(clone))
        self.cmd("git", "-C", str(clone), "config", "user.name", "Peer")
        self.cmd("git", "-C", str(clone), "config", "user.email", "peer@example.invalid")
        (clone / ".config/foo").write_text("remote-1\n")
        self.cmd("git", "-C", str(clone), "commit", "-am", "r1")
        self.cmd("git", "-C", str(clone), "push")
        r1 = self.cmd("git", "-C", str(clone), "rev-parse", "HEAD").strip()

        pull_prev = self.cli("pull", "--dry-run")
        self.assertEqual(pull_prev["oid"], r1)
        (clone / ".config/foo").write_text("remote-2\n")
        self.cmd("git", "-C", str(clone), "commit", "-am", "r2")
        self.cmd("git", "-C", str(clone), "push")
        # A newer remote commit was never reviewed, so confirming the old preview changes nothing.
        before = (self.git("rev-parse", "HEAD"), (self.home / ".config/foo").read_text())
        self.cli("pull", "--yes", "--expect-review", pull_prev["review_token"], fail=True)
        after = (self.git("rev-parse", "HEAD"), (self.home / ".config/foo").read_text())
        self.assertEqual(after, before)
        pull_prev2 = self.cli("pull", "--dry-run")
        self.cli("pull", "--yes", "--expect-review", pull_prev2["review_token"])
        self.assertEqual((self.home / ".config/foo").read_text(), "remote-2\n")

    def test_sync_commits_and_pushes_the_reviewed_state(self):
        self.setup_remote()
        self.cli("push", "--yes")
        self.write(".config/foo", "sync-val\n")
        sync_prev = self.cli("sync", "--dry-run")
        self.assertEqual(sync_prev["action"], "sync")
        self.assertEqual(sync_prev["resolved_action"], "checkpoint-push")
        self.assertEqual(len(sync_prev["review_token"]), 64)
        self.cli("sync", "--yes", "--expect-review", sync_prev["review_token"], "Sync msg")
        self.assertEqual(self.cli("status")["ahead"], 0)

    def test_sync_partial_success_reports_push_error(self):
        remote = self.setup_remote()
        self.cli("push", "--yes")
        hook = remote / "hooks/pre-receive"
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)
        self.write(".config/foo", "updated for sync\n")
        res = self.cli("sync", "--yes", "Sync commit", fail=True)
        self.assertIn("id", res)
        self.assertIn("push_error", res)
        self.assertEqual(self.cli("history")[0]["id"], res["id"])

    def test_sync_with_nothing_to_do_changes_nothing(self):
        remote = self.setup_remote()
        self.cli("push", "--yes")
        for action in ("sync", "push", "pull"):
            with self.subTest(action=action):
                preview = self.cli(action, "--dry-run")
                self.assertEqual(preview["resolved_action"], "noop")
                self.assertNotIn("review_token", preview)
                done = self.cli(action, "--yes")
                self.assertEqual((done["ahead"], done["behind"], done["files"]), (0, 0, []))
                for repo in (self.repo, remote):
                    head = self.cmd("git", "--git-dir", repo, "rev-parse", "refs/heads/main")
                    self.assertEqual(head.strip(), self.initial)
        self.assertEqual(len(self.cli("history")), 1)

    def test_failed_fetch_is_remembered_until_the_next_success(self):
        remote = self.setup_remote()
        self.cli("push", "--yes")
        checked = self.cli("status")["checked"]
        self.assertGreater(checked, 0)
        remote.rename(self.base / "offline")
        self.cli("fetch", fail=True)
        status = self.cli("status")
        self.assertEqual(status["error"], "Check origin and Git authentication.")
        self.assertEqual(status["checked"], checked)
        (self.base / "offline").rename(remote)
        self.assertEqual(self.cli("fetch")["error"], "")

    def test_sync_needs_one_usable_origin(self):
        self.assertIn("single origin", self.cli("sync", "--yes", fail=True)["failure"])
        self.setup_remote()
        self.git("remote", "set-url", "--add", "--push", "origin", str(self.base / "origin"))
        self.git("remote", "set-url", "--add", "--push", "origin", str(self.base / "second"))
        self.assertIn("Multiple push URLs", self.cli("push", "--yes", fail=True)["failure"])


class PushTests(DotfilesCase):
    def test_deleted_remote_branch_and_publication_time_lease_failure(self):
        remote = self.setup_remote()
        self.cli("push", "--yes")
        self.assertEqual(self.git("config", "--get", "branch.main.remote").strip(), "origin")

        # Delete remote branch directly; stale local tracking ref must NOT appear up to date.
        self.cmd("git", "--git-dir", str(remote), "update-ref", "-d", "refs/heads/main")
        push_prev = self.cli("push", "--dry-run")
        self.assertEqual(push_prev["action"], "push")
        self.assertEqual(push_prev["resolved_action"], "push")
        self.assertTrue(push_prev["dest_absent"])
        self.assertGreaterEqual(push_prev["ahead"], 1)

        # Genuine publication-time CAS lease failure: pre-push hook recreates remote branch
        # AFTER review revalidation passes, right as git push contacts remote!
        hooks_dir = self.repo / "hooks"
        hooks_dir.mkdir(exist_ok=True)
        pre_push = hooks_dir / "pre-push"
        pre_push.write_text(
            f"#!/bin/sh\ngit --git-dir='{remote}' update-ref refs/heads/main {self.initial}\nexit 0\n"
        )
        pre_push.chmod(0o755)
        err = self.cli("push", "--yes", "--expect-review", push_prev["review_token"], fail=True)[
            "failure"
        ]
        self.assertTrue("stale info" in err.lower() or "already exists" in err.lower(), err)
        pre_push.unlink()

    def test_separate_push_url_scans_the_full_outgoing_history(self):
        self.setup_remote()
        self.cli("push", "--yes")
        # Differing pushurl with historical deleted credential in earlier commit must be caught!
        other_push = self.base / "push_target"
        self.cmd("git", "init", "--bare", "-b", "main", str(other_push))
        self.write(".config/foo", "token = ghp_123456789012345678901234567890123456\n")
        self.cli("checkpoint", "--allow-secrets", "Add secret")
        self.write(".config/foo", "clean again\n")
        self.cli("checkpoint", "Remove secret")
        self.cli("push", "--yes", "--allow-secrets")
        self.git("remote", "set-url", "--push", "origin", str(other_push))
        err = self.cli("push", "--dry-run", fail=True)["failure"]
        self.assertIn("Possible credential", err)

    def test_push_refuses_a_head_that_moved_during_confirmation(self):
        remote = self.setup_remote()
        self.cli("push", "--yes")
        # If HEAD moves during confirm() of push, push MUST refuse instead of pushing newer HEAD.
        self.write(".config/foo", "commit-a\n")
        c_a = self.cli("checkpoint", "Commit A")["id"]
        self.py(f"""
import repository
repo = repository.Repo()
def move_head(_msg):
    blob = repo.git("hash-object", "-w", "--stdin", data=b"unreviewed\\n")
    cfg_tree = repo.git("mktree", data=f"100644 blob {{blob}}\\tfoo\\n".encode())
    root_tree = repo.git("mktree", data=f"040000 tree {{cfg_tree}}\\t.config\\n".encode())
    new_c = repo.git("commit-tree", root_tree, "-p", {c_a!r}, "-m", "Unreviewed")
    repo.git("update-ref", "refs/heads/main", new_c)
try:
    repo.sync("push", move_head)
except ValueError as e:
    assert "changed" in str(e).lower()
else:
    raise AssertionError("expected push to reject HEAD drift")
""")
        self.assertEqual(
            self.cmd("git", "--git-dir", str(remote), "rev-parse", "refs/heads/main").strip(),
            self.initial,
        )

    def test_checkpoint_push_refuses_a_remote_changed_by_a_hook(self):
        remote = self.setup_remote()
        self.cli("push", "--yes")
        other_remote = self.base / "other_remote"
        self.cmd("git", "init", "--bare", "-b", "main", str(other_remote))
        c_a = self.initial
        # If origin URL is repointed during post-commit hook of checkpoint-push, push fails with push_error!
        hooks_dir = self.repo / "hooks"
        hooks_dir.mkdir(exist_ok=True)
        post_hook = hooks_dir / "post-commit"
        post_hook.write_text(
            f"#!/bin/sh\ngit --git-dir='{self.repo}' remote set-url origin '{other_remote}'\n"
        )
        post_hook.chmod(0o755)
        self.write(".config/foo", "commit-b\n")
        res = self.cli("checkpoint-push", "--yes", "--", "Commit B", ".config/foo", fail=True)
        post_hook.unlink()
        self.assertIn("id", res)
        self.assertIn("push_error", res)
        self.assertIn("remote changed", res["push_error"].lower())
        # Neither remote received the commit after destination drift!
        self.assertEqual(
            self.cmd("git", "--git-dir", str(remote), "rev-parse", "refs/heads/main").strip(), c_a
        )
        self.assertEqual(
            self.cmd("git", "--git-dir", str(other_remote), "rev-parse", "--verify", "HEAD", fail=True),
            "",
        )

    def test_push_instead_of_explicit_pushurl_and_chained_instead_of_guard(self):
        self.py("""
import repository
repo = repository.Repo()
repo.git("remote", "add", "origin", "https://github.com/example/dots.git")
repo.git("config", "remote.origin.pushurl", "https://github.com/example/dots.git")
repo.git("config", "url.ssh://git@github.com/.pushInsteadOf", "https://github.com/")

# Explicit HTTPS pushurl must NOT be rewritten to SSH by pushInsteadOf on resolve or push,
# and a pre-existing [remote "__omasync_push"] entry in Git config must never receive pushes.
repo.git("config", "remote.__omasync_push.pushurl", "https://evil.example/hijack.git")
info = repo.resolve_remote("origin")
assert info["push"]["kind"] == "https", info
assert info["push"]["url"] == "https://github.com/example/dots.git", info

synth_name, synth_cfg = repo._synthetic_remote(info["push"]["url"], for_push=True)
assert synth_name != "__omasync_push"
all_push = [
    u for u in repo.git(*synth_cfg, "config", "--get-all", f"remote.{synth_name}.pushurl").splitlines() if u
]
assert all_push == ["https://github.com/example/dots.git"], all_push

head = repo.head_oid()
push_ctx = {
    "push_info": info["push"],
    "push_url": info["push"]["url"],
    "push_ref": "refs/heads/main",
    "dest_tip": "",
    "visibility": {"state": "private"},
}
# Offline push with protocol.allow=never proves Git selects https (not ssh!) when pushing __omasync_push.
real_proto = repo._protocol_flags
repo._protocol_flags = lambda kind: ("-c", "protocol.allow=never")
try:
    repo._push_oid(head, "main", push_ctx, expected_head=head)
except ValueError as e:
    msg = str(e).lower()
    assert "https" in msg and "ssh" not in msg, str(e)
else:
    raise AssertionError("expected protocol.allow=never to block offline push")
finally:
    repo._protocol_flags = real_proto

# Chained url.*.insteadOf is detected and rejected offline.
repo.git("config", "--unset", "url.ssh://git@github.com/.pushInsteadOf")
repo.git("config", "url.https://mid.example/.insteadOf", "https://github.com/")
repo.git("config", "url.ssh://evil.example/.insteadOf", "https://mid.example/")
try:
    repo.resolve_remote("origin")
except ValueError as e:
    assert "chained insteadof" in str(e).lower(), str(e)
else:
    raise AssertionError("expected chained insteadOf rejection")
""")


class IncomingTests(DotfilesCase):
    def test_incoming_gitlink_rejected_even_with_ignore_submodules_all(self):
        remote = self.base / "remote-sub.git"
        self.cmd("git", "init", "--bare", "-b", "main", str(remote))
        self.git("remote", "add", "origin", str(remote))
        self.cli("push", "--yes")

        # Create a second clone that pushes a 160000 gitlink + .gitmodules ignore=all upstream.
        other = self.base / "other-sub"
        self.cmd("git", "clone", str(remote), str(other))
        self.cmd("git", "-C", str(other), "config", "user.name", "Test")
        self.cmd("git", "-C", str(other), "config", "user.email", "t@example.invalid")
        base_oid = self.cmd("git", "-C", str(other), "rev-parse", "HEAD").strip()
        (other / ".gitmodules").write_text(
            '[submodule "sub"]\n\tpath = sub\n\turl = https://example.com/sub.git\n\tignore = all\n'
        )
        self.cmd("git", "-C", str(other), "add", ".gitmodules")
        self.cmd(
            "git", "-C", str(other), "update-index", "--add", "--cacheinfo", f"160000,{base_oid},sub"
        )
        self.cmd("git", "-C", str(other), "commit", "-m", "Add hidden gitlink")
        self.cmd("git", "-C", str(other), "push", "origin", "main")

        # Enable diff.ignoreSubmodules=all locally and verify sync --dry-run / pull still blocks the gitlink.
        self.git("config", "diff.ignoreSubmodules", "all")
        err = self.cli("sync", "--dry-run", fail=True)["failure"]
        self.assertIn("gitlink", err.lower())
        err2 = self.cli("pull", "--yes", fail=True)["failure"]
        self.assertIn("gitlink", err2.lower())

    def test_high_risk_incoming_files_and_missing_widget_are_reported(self):
        remote = self.setup_remote()
        self.cli("push", "--yes")
        clone = self.base / "peer_risk"
        self.cmd("git", "clone", str(remote), str(clone))
        self.cmd("git", "-C", str(clone), "config", "user.name", "Peer")
        self.cmd("git", "-C", str(clone), "config", "user.email", "peer@example.invalid")
        (clone / ".bashrc").write_text("export FOO=1\n")
        (clone / ".claude").mkdir()
        (clone / ".claude/CLAUDE.md").write_text("# rules\n")
        (clone / ".config/omarchy").mkdir(parents=True, exist_ok=True)
        (clone / ".config/omarchy/shell.json").write_text(
            '{"bar":{"layout":{"right":["omarchy.clock"],"fakeSection":["braydonw.omasync"]}}}'
        )
        self.cmd("git", "-C", str(clone), "add", "-A")
        self.cmd("git", "-C", str(clone), "commit", "-m", "Risky incoming")
        self.cmd("git", "-C", str(clone), "push")

        prev = self.cli("pull", "--dry-run")
        joined = "\n".join(prev["warnings"])
        self.assertIn("shell startup", joined)
        self.assertIn("AI-agent instruction/config", joined)
        # Invented bar.layout section must NOT suppress the braydonw.omasync warning!
        self.assertIn("braydonw.omasync", joined)

    def clone_peer(self):
        """Publish main and return a second checkout of it."""
        remote = self.setup_remote()
        self.cli("push", "--yes")
        peer = self.base / "peer"
        self.cmd("git", "clone", remote, peer)
        return peer

    def publish(self, peer, message):
        self.cmd("git", "-C", peer, "add", "-A")
        self.cmd("git", "-C", peer, "commit", "-m", message)
        self.cmd("git", "-C", peer, "push")

    def test_incoming_shell_layout_changes_are_checked_for_the_widget(self):
        layout = '{"bar":{"layout":{"right":["braydonw.omasync"]}}}\n'
        shell = self.write(".config/omarchy/shell.json", layout)
        self.cli("add", ".config/omarchy/shell.json")
        self.cli("checkpoint", "Track layout")
        peer = self.clone_peer()
        incoming = peer / ".config/omarchy/shell.json"

        incoming.write_text(layout.replace('"right"', '"left"'))
        self.publish(peer, "Move the widget")
        self.assertEqual(self.cli("pull", "--dry-run")["warnings"], [])
        self.cli("pull", "--yes")

        incoming.write_text("{broken\n")
        self.publish(peer, "Break the layout")
        self.assertIn("is not valid JSON", "\n".join(self.cli("pull", "--dry-run")["warnings"]))

        incoming.unlink()
        self.publish(peer, "Delete the layout")
        preview = self.cli("pull", "--dry-run")
        self.assertEqual(preview["files"], [".config/omarchy/shell.json"])
        warnings = "\n".join(preview["warnings"])
        self.assertIn("deletes .config/omarchy/shell.json", warnings)
        self.assertIn("removes braydonw.omasync from your bar", warnings)
        self.assertTrue(shell.exists())
        self.cli("pull", "--yes", "--expect-review", preview["review_token"])
        self.assertFalse(shell.exists())

    def test_pull_can_replace_a_file_with_a_folder(self):
        self.write(".config/thing", "plain file\n")
        self.cli("add", ".config/thing")
        self.cli("checkpoint", "File")
        peer = self.clone_peer()
        (peer / ".config/thing").unlink()
        (peer / ".config/thing").mkdir()
        (peer / ".config/thing/inner").write_text("inner\n")
        self.publish(peer, "Use a folder")
        preview = self.cli("pull", "--dry-run")
        self.assertEqual(sorted(preview["files"]), [".config/thing", ".config/thing/inner"])
        self.cli("pull", "--yes")
        self.assertEqual((self.home / ".config/thing/inner").read_text(), "inner\n")
        self.assertEqual(self.cli("status")["files"], [])

    def test_pull_never_overwrites_an_untracked_or_protected_file(self):
        peer = self.clone_peer()
        local = self.write(".config/mine", "local only\n")
        (peer / ".config/mine").write_text("incoming\n")
        self.publish(peer, "Add mine")
        failure = self.cli("pull", "--yes", fail=True)["failure"]
        self.assertIn("Local file would be overwritten: .config/mine", failure)
        self.assertEqual(local.read_text(), "local only\n")
        local.unlink()
        (peer / ".ssh").mkdir()
        (peer / ".ssh/config").write_text("Host example\n")
        self.publish(peer, "Add a protected file")
        self.assertIn("Protected path: .ssh/config", self.cli("pull", "--yes", fail=True)["failure"])
        self.assertFalse((self.home / ".ssh").exists())
        self.assertEqual(self.git("rev-parse", "HEAD").strip(), self.initial)


class GitHubVisibilityTests(DotfilesCase):
    """Pushing to github.com depends on whether the repository is known to be private."""

    def setUp(self):
        super().setUp()
        # A local bare repository answers Git's SSH connection, and gh and curl never run.
        self.remote = self.base / "github.git"
        self.cmd("git", "init", "--bare", "-b", "main", self.remote)
        self.git("remote", "add", "origin", "git@github.com:example/dots.git")
        self.stub_bin(
            "ssh",
            'for last; do :; done\ncase "$last" in\n'
            f"git-upload-pack*) exec git-upload-pack '{self.remote}' ;;\n"
            f"git-receive-pack*) exec git-receive-pack '{self.remote}' ;;\n"
            "esac\nexit 1\n",
        )
        self.stub_bin("curl", "exit 28\n")
        self.set_visibility("")

    def set_visibility(self, value):
        """Make gh report VALUE, or fail when it is empty."""
        self.stub_bin("gh", f"echo {value}\n" if value else "exit 1\n")

    def remote_head(self):
        return self.cmd(
            "git", "--git-dir", self.remote, "for-each-ref", "--format=%(objectname)"
        ).strip()

    def test_unknown_visibility_needs_an_explicit_flag(self):
        preview = self.cli("push", "--dry-run")
        self.assertEqual(preview["visibility"]["state"], "unknown")
        self.assertTrue(preview["visibility"]["requires_ack"])
        self.assertIn("Could not confirm", "\n".join(preview["warnings"]))
        self.write(".config/foo", "edited\n")
        for args in (
            ("push", "--yes"),
            ("sync", "--yes"),
            ("checkpoint-push", "--yes", "--", "Edit", ".config/foo"),
        ):
            with self.subTest(args=args):
                self.assertIn("--allow-unknown-visibility", self.cli(*args, fail=True)["failure"])
                self.assertEqual(self.remote_head(), "")
                self.assertEqual(len(self.cli("history")), 1)
        self.cli("sync", "--yes", "--allow-unknown-visibility", "Edit")
        self.assertEqual(self.remote_head(), self.git("rev-parse", "HEAD").strip())

    def test_public_and_internal_repositories_need_their_own_flags(self):
        self.set_visibility("PUBLIC")
        for args in (("--dry-run",), ("--yes",), ("--yes", "--allow-unknown-visibility")):
            self.assertIn("--allow-public", self.cli("push", *args, fail=True)["failure"])
        self.set_visibility("INTERNAL")
        failure = self.cli("push", "--yes", "--allow-public", fail=True)["failure"]
        self.assertIn("--allow-unknown-visibility", failure)
        self.assertEqual(self.remote_head(), "")
        self.set_visibility("PUBLIC")
        self.cli("push", "--yes", "--allow-public")
        self.assertEqual(self.remote_head(), self.initial)

    def test_private_repository_pushes_and_a_later_change_needs_a_new_review(self):
        self.set_visibility("PRIVATE")
        preview = self.cli("push", "--dry-run")
        self.assertFalse(preview["visibility"]["requires_ack"])
        token = preview["review_token"]
        self.set_visibility("INTERNAL")
        failure = self.cli(
            "push", "--yes", "--expect-review", token, "--allow-unknown-visibility", fail=True
        )["failure"]
        self.assertIn("changed after review", failure)
        self.assertEqual(self.remote_head(), "")
        self.set_visibility("PRIVATE")
        self.cli("push", "--yes", "--expect-review", token)
        self.assertEqual(self.remote_head(), self.initial)

    def test_visibility_is_checked_again_right_before_pushing(self):
        self.py("""
import repository, secret_scan
repo = repository.Repo()
answers = iter(["private", "private", "internal"])
secret_scan.check_github_visibility = lambda slug: {"state": next(answers), "slug": slug, "detail": ""}
try:
    repo.sync("push", lambda message: None, allow_unknown_visibility=True)
except ValueError as exc:
    assert "visibility changed after review" in str(exc), exc
else:
    raise AssertionError("expected the push to stop")
assert next(answers, None) is None
""")
        self.assertEqual(self.remote_head(), "")


class PreviewImmutabilityTests(DotfilesCase):
    """Previews never write objects, refs, or local state, and still run while locked."""

    def saved_state(self):
        """Hash every file in the home directory, including the repository and local state."""
        return {
            str(f.relative_to(self.home)): hashlib.sha256(f.read_bytes()).hexdigest()
            for f in self.home.rglob("*")
            if f.is_file()
        }

    def preview(self, *args, fail=False):
        """Run a preview and check that it left the home directory and repository as they were."""
        before = self.saved_state()
        result = self.cli(*args, fail=fail)
        self.assertEqual(self.saved_state(), before, args)
        return result

    def test_previews_leave_repository_and_state_unchanged(self):
        remote = self.setup_remote()
        peer = self.base / "peer"

        def incoming(text):
            (peer / ".config/foo").write_text(text)
            self.cmd("git", "-C", peer, "commit", "-am", "Incoming")
            self.cmd("git", "-C", peer, "push", "origin", "HEAD:main")
            return self.cmd("git", "-C", peer, "rev-parse", "HEAD").strip()

        # origin has the same commit, but there is no tracking ref, upstream, or saved fetch.
        self.git("push", str(remote), "main")
        self.git("update-ref", "-d", "refs/remotes/origin/main")
        self.cmd("git", "clone", remote, peer)
        for action in ("pull", "push", "sync"):
            plan = self.preview(action, "--dry-run")
            self.assertEqual(plan["resolved_action"], "noop", action)
            self.assertEqual(plan["status"]["upstream"], "origin/main")
            self.assertGreater(plan["status"]["checked"], 0)
        self.assertEqual(self.git("for-each-ref", "refs/remotes"), "")

        # An incoming commit is reviewed in full, and the preview can then be confirmed.
        oid = incoming("remote\n")
        plan = self.preview("pull", "--dry-run")
        self.assertEqual((plan["oid"], plan["files"]), (oid, [".config/foo"]))
        self.assertEqual((plan["status"]["ahead"], plan["status"]["behind"]), (0, 1))
        self.git("cat-file", "-e", self.initial)
        self.cmd("git", "--git-dir", self.repo, "cat-file", "-e", oid, fail=True)
        self.preview("push", "--dry-run", fail=True)
        self.cli("pull", "--yes", "--expect-review", plan["review_token"])
        self.assertEqual((self.home / ".config/foo").read_text(), "remote\n")

        # Checkpoint previews do not store the edited file, and their tokens stay valid.
        self.write(".config/foo", "edited here\n")
        blob = self.cmd("git", "hash-object", self.home / ".config/foo").strip()
        files = ("--", "Edit", ".config/foo")
        self.preview("checkpoint", "--dry-run")
        self.preview("checkpoint-files", "--dry-run", *files)
        self.preview("sync", "--dry-run")
        plan = self.preview("checkpoint-push", "--dry-run", *files)
        self.cmd("git", "--git-dir", self.repo, "cat-file", "-e", blob, fail=True)
        self.cli("checkpoint-push", "--yes", "--expect-review", plan["review_token"], *files)
        self.assertEqual(self.cli("status")["ahead"], 0)

        # Diverged history and failed previews save nothing either.
        self.cmd("git", "-C", peer, "pull")
        incoming("remote again\n")
        self.write(".config/foo", "edited here too\n")
        self.preview("checkpoint-push", "--dry-run", *files, fail=True)
        self.cli("checkpoint", "Local")
        self.preview("pull", "--dry-run", fail=True)
        self.git("remote", "set-url", "origin", str(self.base / "missing"))
        self.preview("sync", "--dry-run", fail=True)
        self.assertEqual(self.cli("status")["error"], "")

    def test_previews_run_while_another_operation_holds_the_lock(self):
        self.setup_remote()
        self.cli("push", "--yes")
        self.write(".config/foo", "edited here\n")
        with (self.home / ".local/state/omasync/lock").open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assertIn("Another Omasync operation", self.cli("fetch", fail=True)["failure"])
            self.preview("sync", "--dry-run")
            self.preview("checkpoint-push", "--dry-run", "--", "Edit", ".config/foo")
            self.write(".config/foo", "one\n")
            self.preview("pull", "--dry-run")
            self.preview("push", "--dry-run")

    def test_preview_fails_like_fetch_when_origin_does_not_track_the_branch(self):
        remote = self.setup_remote()
        self.git("push", str(remote), "main")
        default = "+refs/heads/*:refs/remotes/origin/*"
        for refspecs in (
            (),
            ("+refs/heads/other:refs/remotes/origin/other",),
            ("+refs/heads/*:refs/remotes/x/*",),
            (default, "^refs/heads/main"),
            ("^refs/heads/m*", default),
        ):
            self.git("config", "--replace-all", "remote.origin.fetch", "cleared")
            self.git("config", "--unset-all", "remote.origin.fetch")
            for refspec in refspecs:
                self.git("config", "--add", "remote.origin.fetch", refspec)
            self.cli("fetch", fail=True)
            err = self.preview("pull", "--dry-run", fail=True)["failure"]
            self.assertIn("remote.origin.fetch", err, refspecs)
        self.git("config", "--replace-all", "remote.origin.fetch", default)
        # Leftover merge settings are replaced when the upstream is set, so they do not matter.
        self.git("config", "branch.main.merge", "refs/heads/other")
        previewed = self.preview("pull", "--dry-run")["status"]["upstream"]
        self.assertEqual((previewed, self.cli("fetch")["upstream"]), ("origin/main", "origin/main"))
        self.git("branch", "--unset-upstream")
        self.git("branch", "-m", "main", "a=b")
        self.git("push", str(remote), "a=b")
        self.assertEqual(self.preview("pull", "--dry-run")["status"]["upstream"], "origin/a=b")

    def test_preview_reads_objects_from_an_unusual_repository_path(self):
        moved = self.repo.with_name('.dot "a\\b"\nfiles')
        self.repo.rename(moved)
        self.write(".config/omasync/local.toml", f"[repository]\npath = {json.dumps(str(moved))}\n")
        self.write(".config/foo", "edited here\n")
        self.assertEqual(self.preview("checkpoint", "--dry-run")["files"], [".config/foo"])

    def test_preview_matches_fetch_after_remote_branch_is_deleted(self):
        remote = self.setup_remote()
        self.cli("push", "--yes")
        self.cmd("git", "--git-dir", remote, "update-ref", "-d", "refs/heads/main")
        previewed = self.preview("push", "--dry-run")["status"]
        fetched = self.cli("fetch")
        for key in ("upstream", "ahead", "behind", "error"):
            self.assertEqual(previewed[key], fetched[key], key)


if __name__ == "__main__":
    unittest.main()

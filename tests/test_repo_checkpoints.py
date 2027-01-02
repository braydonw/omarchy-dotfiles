"""Checkpoint creation: selection, partial staging, review tokens, credential scans, and commit integrity."""

import subprocess
import unittest

from support.images import make_png
from support.sandbox import DotfilesCase


class CheckpointSelectionTests(DotfilesCase):
    def test_checkpoint_selection_preserves_index(self):
        self.write(".config/foo", "updated")
        self.write("also", "not in this commit")
        self.cli("add", "also")
        result = self.cli("checkpoint-files", "--", "", ".config/foo")
        self.assertEqual(result["name"], "Update .config/foo")
        self.assertEqual(self.cli("status")["files"], [{"name": "also", "code": "A "}])
        self.assertNotIn("also", self.cli("compare", self.initial))
        self.cli("checkpoint-files", "--", "Track the extra file", "also")
        self.cli("untrack", "also")
        self.cli("checkpoint-files", "--", "Untrack", "also")
        self.assertTrue((self.home / "also").exists())
        self.assertEqual(self.cli("status")["files"], [])
        self.assertEqual(len(self.cli("tracked")), 1)

    def test_selection_rejects_partial_and_untracked(self):
        self.write(".config/foo", "version 2")
        self.cli("stage", ".config/foo")
        self.write(".config/foo", "version 3")
        self.write("new", "other")
        for args in ([".config/foo"], ["new"], []):
            self.cli("checkpoint-files", "--", "invalid", *args, fail=True)
        self.assertEqual(self.cli("history")[0]["name"], "First")
        self.assertEqual(self.cli("status")["files"][0]["code"], "MM")

    def test_rename_and_delete_selection(self):
        self.write(".config/hypr/input.lua", "input")
        self.cli("add", ".config/hypr/input.lua")
        self.assertEqual(self.cli("checkpoint")["name"], "Update Hyprland configuration")
        (self.home / ".config/foo").rename(self.home / ".config/new")
        self.cli("stage", ".config/foo", ".config/new")
        (self.home / ".config/hypr/input.lua").unlink()
        self.cli("checkpoint-files", "--", "Rename", ".config/new")
        self.assertEqual(self.cli("status")["files"], [{"name": ".config/hypr/input.lua", "code": " D"}])
        self.cli("checkpoint-files", "--", "", ".config/hypr/input.lua")
        self.assertEqual(self.cli("tracked"), [{"name": ".config/new", "code": "tracked"}])

    def test_intent_to_add_file_can_be_checkpointed(self):
        # Intent-to-add files can be checkpointed directly via checkpoint-files.
        self.write(".config/intent.conf", "intent\n")
        self.cmd(
            "git",
            "--git-dir=" + str(self.repo),
            "--work-tree=" + str(self.home),
            "add",
            "-N",
            "--",
            ".config/intent.conf",
        )
        self.assertEqual(self.cli("status")["files"][0], {"name": ".config/intent.conf", "code": " A"})
        self.cli("checkpoint-files", "--", "Add intent file", ".config/intent.conf")
        self.assertIn(".config/intent.conf", [r["name"] for r in self.cli("tracked")])

    def test_literal_tilde_path_never_aliases_a_home_path(self):
        self.write("~/example", "literal-tilde-v1\n")
        self.write("example", "home-example-v1\n")
        self.git("add", "-f", "--", "~/example", "example")
        self.git("commit", "-m", "Tilde baseline")
        self.write("~/example", "literal-tilde-edited\n")
        self.write("example", "unselected edit\n")
        prev_tilde = self.cli("checkpoint-files", "--dry-run", "--", "Commit literal tilde", "~/example")
        self.cli(
            "checkpoint-files",
            "--expect-review",
            prev_tilde["review_token"],
            "--",
            "Commit literal tilde",
            "~/example",
        )
        self.assertEqual(self.git("show", "HEAD:~/example"), "literal-tilde-edited\n")
        self.assertEqual(self.git("show", "HEAD:example"), "home-example-v1\n")

    def test_literal_tilde_user_path_can_be_checkpointed(self):
        self.write("~invented-example-user/note.conf", "ok\n")
        self.git("add", "-f", "--", "~invented-example-user/note.conf")
        prev_u = self.cli(
            "checkpoint-files",
            "--dry-run",
            "--",
            "Literal tilde user",
            "~invented-example-user/note.conf",
        )
        self.cli(
            "checkpoint-files",
            "--expect-review",
            prev_u["review_token"],
            "--",
            "Literal tilde user",
            "~invented-example-user/note.conf",
        )
        self.assertEqual(self.git("show", "HEAD:~invented-example-user/note.conf"), "ok\n")

    def test_protected_sensitive_staged_deletion_succeeds_without_reading_file(self):
        self.write(".env", "SECRET_TOKEN=supersecretvalue12345\n")
        self.git("add", "-f", ".env")
        self.git("commit", "-m", "Accidentally tracked env")
        self.git("rm", "--cached", ".env")
        saved = self.cli("checkpoint-files", "--", "Untrack env", ".env")
        self.assertEqual(saved["name"], "Untrack env")
        self.assertEqual(self.cli("status")["files"], [])
        self.assertNotIn(".env", self.git("ls-tree", "-r", "--name-only", "HEAD"))
        self.assertTrue((self.home / ".env").exists())

    def test_whole_checkpoint_with_a_staged_rename_and_intent_to_add(self):
        self.git("mv", "--", ".config/foo", ".config/renamed")
        self.write(".config/planned", "planned\n")
        self.git("add", "-N", "--", ".config/planned")
        self.assertEqual(
            self.cli("status")["files"],
            [
                {"name": ".config/planned", "code": " A"},
                {"name": ".config/renamed", "code": "R ", "original": ".config/foo"},
            ],
        )
        preview = self.cli("checkpoint", "--dry-run")
        self.assertEqual(sorted(preview["files"]), [".config/planned", ".config/renamed"])
        saved = self.cli("checkpoint", "--expect-review", preview["review_token"])
        self.assertEqual(saved["name"], "Update 2 configuration files")
        self.assertEqual(
            self.cli("show", saved["id"]),
            [
                {"name": ".config/foo", "code": "D "},
                {"name": ".config/planned", "code": "A "},
                {"name": ".config/renamed", "code": "A "},
            ],
        )
        self.assertEqual(self.git("show", "HEAD:.config/planned"), "planned\n")
        self.assertEqual(self.git("show", "HEAD:.config/renamed"), "one\n")
        self.assertEqual(self.cli("status")["files"], [])

    def test_checkpoint_without_changes_is_refused(self):
        self.assertIn("No changes to checkpoint.", self.cli("checkpoint", fail=True)["failure"])
        self.write(".config/foo", "edited\n")
        failure = self.cli("checkpoint", "--staged", fail=True)["failure"]
        self.assertIn("No staged changes.", failure)
        self.assertEqual(len(self.cli("history")), 1)

    def test_checkpoint_waits_for_an_unfinished_git_operation(self):
        self.write(".config/foo", "edited\n")
        for marker in ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge"):
            with self.subTest(marker=marker):
                (self.repo / marker).write_text(self.initial + "\n")
                failure = self.cli("checkpoint", fail=True)["failure"]
                self.assertIn("Finish the Git operation", failure)
                (self.repo / marker).unlink()
        self.git("update-ref", "--no-deref", "HEAD", self.initial)
        self.assertIn("Switch to a branch first.", self.cli("checkpoint", fail=True)["failure"])


class StagedCheckpointTests(DotfilesCase):
    def test_staged_checkpoint_accepts_partially_staged_files(self):
        # Set up baseline files for MM, AM, MD, and RM partial staging scenarios.
        body = "".join(f"line-{i}\n" for i in range(25))
        self.write(".config/foo", body)
        self.write(".config/del-later", "old text\n")
        self.write(".config/old-name", "rename-base\n")
        self.cli("add", ".config/del-later", ".config/old-name")
        self.cli("checkpoint", "Baseline for partial staging")

        # MM: stage only hunk 1 via git apply --cached while leaving hunk 2 unstaged.
        self.write(
            ".config/foo",
            body.replace("line-1\n", "ONE\n").replace("line-22\n", "TWENTYTWO\n"),
        )
        raw_diff = self.git("diff", "-U0", "--", ".config/foo")
        header, rest = raw_diff.split("@@ ", 1)
        first_hunk = ("@@ " + rest).split("\n@@ ", 1)[0]
        patch_file = self.base / "hunk1.patch"
        patch_file.write_text(header + first_hunk + "\n")
        self.git("apply", "--cached", "--unidiff-zero", str(patch_file))

        # AM: stage a new file, then edit it again in the worktree.
        self.write(".config/new-am", "staged-v1\n")
        self.cli("add", ".config/new-am")
        self.write(".config/new-am", "staged-v1\nunstaged-v2\n")

        # MD: stage an edit, then delete the file from the worktree.
        self.write(".config/del-later", "staged-before-delete\n")
        self.cli("stage", ".config/del-later")
        (self.home / ".config/del-later").unlink()

        # RM: stage a rename, then modify the destination in the worktree.
        (self.home / ".config/old-name").rename(self.home / ".config/new-name")
        self.cli("stage", ".config/old-name", ".config/new-name")
        self.write(".config/new-name", "rename-base\nworktree-extra\n")

        # Whole-file checkpoint and checkpoint-files must still reject partially staged files.
        self.assertIn("Partially staged", self.cli("checkpoint", "Whole", fail=True)["failure"])
        self.assertIn(
            "partially staged",
            self.cli("checkpoint-files", "--", "Whole", ".config/foo", fail=True)["failure"],
        )

        # checkpoint --staged previews and commits only the staged index entries.
        preview = self.cli("checkpoint", "--staged", "--dry-run", "Staged hunks")
        self.assertEqual(preview["action"], "checkpoint")
        self.assertEqual(len(preview["review_token"]), 64)
        self.assertIn(".config/foo", preview["files"])
        self.assertIn(".config/new-am", preview["files"])
        self.assertIn(".config/del-later", preview["files"])
        self.assertIn(".config/new-name", preview["files"])

        commit_res = self.cli(
            "checkpoint", "--staged", "--expect-review", preview["review_token"], "Staged hunks"
        )
        self.assertEqual(commit_res["name"], "Staged hunks")
        self.assertIn("ONE\n", self.git("show", "HEAD:.config/foo"))
        self.assertNotIn("TWENTYTWO\n", self.git("show", "HEAD:.config/foo"))
        self.assertEqual(self.git("show", "HEAD:.config/new-am"), "staged-v1\n")
        self.assertEqual(self.git("show", "HEAD:.config/del-later"), "staged-before-delete\n")
        self.assertEqual(self.git("show", "HEAD:.config/new-name"), "rename-base\n")

        # Unstaged worktree edits remain intact and ready for normal whole-file checkpoints.
        status_map = {r["name"]: r["code"] for r in self.cli("status")["files"]}
        self.assertEqual(
            status_map,
            {
                ".config/del-later": " D",
                ".config/foo": " M",
                ".config/new-am": " M",
                ".config/new-name": " M",
            },
        )
        self.assertIn("TWENTYTWO\n", (self.home / ".config/foo").read_text())
        self.assertEqual((self.home / ".config/new-am").read_text(), "staged-v1\nunstaged-v2\n")

    def test_staged_secret_is_rejected_after_the_worktree_was_cleaned(self):
        self.write(".config/foo", 'api_key = "example_secret_token_value_123456"\n')
        self.git("add", "--", ".config/foo")
        self.write(".config/foo", "clean worktree\n")
        self.assertIn(
            "Possible credential detected",
            self.cli("checkpoint", "--staged", "Leak", fail=True)["failure"],
        )
        self.git("reset", "-q", "--", ".config/foo")
        self.git("checkout", "--", ".config/foo")

    def test_staged_deletion_with_intent_to_add_commits_the_deletion(self):
        # DA (staged deletion + git add -N intent-to-add) must commit the deletion, never an empty blob.
        self.write(".config/intent-del", "original content\n")
        self.cli("add", ".config/intent-del")
        self.cli("checkpoint", "Add intent-del")
        self.git("rm", "--cached", "--", ".config/intent-del")
        self.git("add", "-N", "--", ".config/intent-del")
        self.assertIn("DA .config/intent-del", self.git("status", "--porcelain", "-uno"))
        da_prev = self.cli("checkpoint", "--staged", "--dry-run", "Delete intent-del")
        self.assertEqual(da_prev["file_oids"].get(".config/intent-del"), "deleted")
        self.cli(
            "checkpoint",
            "--staged",
            "--expect-review",
            da_prev["review_token"],
            "Delete intent-del",
        )
        # HEAD must not contain .config/intent-del, worktree file must be preserved, AND intent-to-add (` A`) must remain.
        self.cmd(
            "git",
            "--git-dir",
            self.repo,
            "--work-tree",
            self.home,
            "cat-file",
            "-e",
            "HEAD:.config/intent-del",
            fail=True,
        )
        self.assertEqual((self.home / ".config/intent-del").read_text(), "original content\n")
        self.assertIn(" A .config/intent-del", self.git("status", "--porcelain", "-uno"))

    def test_staged_rename_with_a_recreated_intent_to_add_source(self):
        # Whole-file checkpoint accepts a staged rename with a recreated intent-to-add source.
        self.write(".config/mv-src.conf", "src-v1\n")
        self.cli("add", ".config/mv-src.conf")
        self.cli("checkpoint", "Add mv-src")
        self.git("mv", "--", ".config/mv-src.conf", ".config/mv-dst.conf")
        self.write(".config/mv-src.conf", "src-recreated\n")
        self.git("add", "-N", "--", ".config/mv-src.conf")
        mv_prev = self.cli("checkpoint", "--dry-run")
        self.cli("checkpoint", "--expect-review", mv_prev["review_token"], "Rename and recreate source")
        self.assertEqual(self.git("show", "HEAD:.config/mv-dst.conf"), "src-v1\n")
        self.assertEqual(self.git("show", "HEAD:.config/mv-src.conf"), "src-recreated\n")

    def test_ignored_staged_deletion_keeps_intent_to_add(self):
        # Ignored DA file (git add -N -f on ignored *.log) commits deletion and preserves ` A` cleanly.
        self.write(".gitignore", "*.log\n")
        self.write(".config/keep.log", "old-log\n")
        self.git("add", "-f", "--", ".gitignore", ".config/keep.log")
        self.git("commit", "-m", "Add gitignore and keep.log")
        self.git("rm", "--cached", "--", ".config/keep.log")
        self.git("add", "-N", "-f", "--", ".config/keep.log")
        ign_da_prev = self.cli("checkpoint", "--staged", "--dry-run", "Drop keep.log")
        self.cli(
            "checkpoint",
            "--staged",
            "--expect-review",
            ign_da_prev["review_token"],
            "Drop keep.log",
        )
        self.assertIn(" A .config/keep.log", self.git("status", "--porcelain", "-uno"))

    def test_staged_deletion_keeps_intent_to_add_when_the_file_is_gone(self):
        # DD intent-to-add (file deleted from disk after git add -N) still preserves ITA in index.
        self.write(".config/dd-ita.conf", "dd-v1\n")
        self.cli("add", ".config/dd-ita.conf")
        self.cli("checkpoint", "Add dd-ita")
        self.git("rm", "--cached", "--", ".config/dd-ita.conf")
        self.git("add", "-N", "--", ".config/dd-ita.conf")
        (self.home / ".config/dd-ita.conf").unlink()
        self.assertIn("DD .config/dd-ita.conf", self.git("status", "--porcelain", "-uno"))
        dd_prev = self.cli("checkpoint", "--staged", "--dry-run", "Delete dd-ita")
        self.cli("checkpoint", "--staged", "--expect-review", dd_prev["review_token"], "Delete dd-ita")
        self.assertIn(" D .config/dd-ita.conf", self.git("status", "--porcelain", "-uno"))

    def test_staged_add_then_deleted_and_staged_rename_then_deleted(self):
        # AD: staged addition then deleted from worktree.
        self.write(".config/ad-file.conf", "staged-add\n")
        self.git("add", "--", ".config/ad-file.conf")
        (self.home / ".config/ad-file.conf").unlink()
        ad_prev = self.cli("checkpoint", "--staged", "--dry-run", "Commit AD")
        self.cli("checkpoint", "--staged", "--expect-review", ad_prev["review_token"], "Commit AD")
        self.assertEqual(self.git("show", "HEAD:.config/ad-file.conf"), "staged-add\n")
        self.assertFalse((self.home / ".config/ad-file.conf").exists())
        self.git("checkout", "--", ".config/ad-file.conf")

        # RD: staged rename then destination deleted from worktree.
        self.git("mv", "--", ".config/ad-file.conf", ".config/rd-dst.conf")
        (self.home / ".config/rd-dst.conf").unlink()
        rd_prev = self.cli("checkpoint", "--staged", "--dry-run", "Commit RD")
        self.cli("checkpoint", "--staged", "--expect-review", rd_prev["review_token"], "Commit RD")
        self.assertEqual(self.git("show", "HEAD:.config/rd-dst.conf"), "staged-add\n")
        self.git("checkout", "--", ".config/rd-dst.conf")

        # DM: staged deletion + recreated file on disk (without add -N, git reports D  + untracked; verify deletion commits).
        self.git("rm", "--cached", "--", ".config/rd-dst.conf")
        self.write(".config/rd-dst.conf", "recreated-after-rm\n")
        dm_prev = self.cli("checkpoint", "--staged", "--dry-run", "Commit DM")
        self.cli("checkpoint", "--staged", "--expect-review", dm_prev["review_token"], "Commit DM")
        self.assertEqual((self.home / ".config/rd-dst.conf").read_text(), "recreated-after-rm\n")
        (self.home / ".config/rd-dst.conf").unlink()

    def test_staged_edit_then_replaced_with_a_symlink(self):
        # MT: staged modification then replaced with symlink in worktree.
        self.write(".config/mt-file.conf", "v1\n")
        self.cli("add", ".config/mt-file.conf")
        self.cli("checkpoint", "Add mt-file")
        self.write(".config/mt-file.conf", "v2-staged\n")
        self.git("add", "--", ".config/mt-file.conf")
        (self.home / ".config/mt-file.conf").unlink()
        (self.home / ".config/mt-file.conf").symlink_to("target")
        mt_prev = self.cli("checkpoint", "--staged", "--dry-run", "Commit MT")
        self.cli("checkpoint", "--staged", "--expect-review", mt_prev["review_token"], "Commit MT")
        self.assertEqual(self.git("show", "HEAD:.config/mt-file.conf"), "v2-staged\n")
        self.assertTrue((self.home / ".config/mt-file.conf").is_symlink())

    def test_staged_checkpoint_rejects_unresolved_conflicts(self):
        # Unresolved conflict must still be rejected by checkpoint --staged.
        conflict_src = self.write(".config/conflict-src.tmp", "conflict-line\n")
        oid = self.git("hash-object", "-w", str(conflict_src)).strip()
        conflict_src.unlink()
        subprocess.run(
            [
                "git",
                "--git-dir",
                str(self.repo),
                "--work-tree",
                str(self.home),
                "update-index",
                "--index-info",
            ],
            input=f"100644 {oid} 1\t.config/conflict.conf\n100644 {oid} 2\t.config/conflict.conf\n",
            text=True,
            check=True,
            env=self.env,
        )
        self.assertIn(
            "Resolve conflicts", self.cli("checkpoint", "--staged", "Blocked", fail=True)["failure"]
        )


class CheckpointReviewTests(DotfilesCase):
    def test_checkpoint_and_commit_reject_a_changed_review(self):
        self.write(".config/foo", "v2\n")
        cp_prev = self.cli("checkpoint", "Msg", "--dry-run")
        self.assertEqual(cp_prev["action"], "checkpoint")
        self.assertEqual(len(cp_prev["review_token"]), 64)
        self.write(".config/foo", "v3\n")
        self.cli("checkpoint", "Msg", "--expect-review", cp_prev["review_token"], fail=True)

        commit_prev = self.cli("commit", "Msg", "--dry-run")
        self.assertEqual(commit_prev["action"], "commit")
        self.cli("commit", "Msg", "--expect-review", commit_prev["review_token"])

    def test_staged_checkpoint_rejects_a_changed_review(self):
        self.write(".config/foo", "v4\n")
        self.cli("stage", ".config/foo")
        staged_prev = self.cli("checkpoint", "--staged", "Staged", "--dry-run")
        self.write(".config/foo", "v5 edited\n")
        self.cli("stage", ".config/foo")
        self.cli(
            "checkpoint", "--staged", "Staged", "--expect-review", staged_prev["review_token"], fail=True
        )
        staged_prev2 = self.cli("checkpoint", "--staged", "Staged", "--dry-run")
        self.cli("checkpoint", "--staged", "Staged", "--expect-review", staged_prev2["review_token"])

    def test_checkpoint_files_rejects_a_changed_review(self):
        self.write(".config/foo", "v6\n")
        cf_prev = self.cli("checkpoint-files", "--dry-run", "--", "Msg", ".config/foo")
        self.assertEqual(cf_prev["action"], "checkpoint-files")
        self.write(".config/foo", "v7\n")
        self.cli(
            "checkpoint-files",
            "--expect-review",
            cf_prev["review_token"],
            "--",
            "Msg",
            ".config/foo",
            fail=True,
        )

    def test_checkpoint_push_rejects_a_changed_review(self):
        self.setup_remote()
        self.cli("push", "--yes")
        self.write(".config/foo", "cp-push-1\n")
        cpp_prev = self.cli("checkpoint-push", "--dry-run", "--", "CP push", ".config/foo")
        self.assertEqual(cpp_prev["action"], "checkpoint-push")
        self.write(".config/foo", "cp-push-2\n")
        self.cli(
            "checkpoint-push",
            "--yes",
            "--expect-review",
            cpp_prev["review_token"],
            "--",
            "CP push",
            ".config/foo",
            fail=True,
        )


class CheckpointPushTests(DotfilesCase):
    def test_checkpoint_push_and_rejection(self):
        remote = self.setup_remote()
        self.cli("push", "--yes")
        self.write(".config/foo", "change")
        self.write("other", "unrelated")
        self.cli("stage", "other")
        args = ("--yes", "checkpoint-push", "--", "Update sample", ".config/foo")
        self.cli(*args[1:], fail=True)
        saved = self.cli(*args)
        self.assertEqual(self.cmd("git", "--git-dir", remote, "rev-parse", "HEAD").strip(), saved["id"])
        self.assertEqual(self.cli("status")["files"], [{"name": "other", "code": "A "}])
        hook = remote / "hooks/pre-receive"
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)
        self.write(".config/foo", "next")
        rejected = self.cli(*args, fail=True)
        self.assertIn("push_error", rejected)
        self.assertEqual(self.cli("history")[0]["id"], rejected["id"])
        self.assertEqual(self.cli("status")["ahead"], 1)


class CheckpointIntegrityTests(DotfilesCase):
    def test_commit_integrity_catches_hook_altered_tree_extra_parent_and_allows_root(self):
        fresh = self.base / "fresh.git"
        self.cmd("git", "init", "--bare", "-b", "main", str(fresh))
        self.cmd("git", "--git-dir", str(fresh), "config", "--local", "user.name", "Test")
        self.cmd("git", "--git-dir", str(fresh), "config", "--local", "user.email", "t@example.invalid")
        self.write(".config/omasync/local.toml", f'version = 1\n[repository]\npath = "{fresh}"\n')
        self.write(".config/rootfile", "root\n")
        self.cli("add", ".config/rootfile")
        root_commit = self.cli("checkpoint", "Root commit")
        self.assertEqual(len(root_commit["id"]), 40)

        remote = self.base / "hook_remote"
        self.cmd("git", "init", "--bare", "-b", "main", str(remote))
        self.cmd("git", "--git-dir", str(fresh), "remote", "add", "origin", str(remote))
        self.cli("push", "--yes")
        hooks_dir = fresh / "hooks"
        hooks_dir.mkdir(exist_ok=True)
        post_hook = hooks_dir / "post-commit"

        # hook alters committed tree
        post_hook.write_text(
            "#!/bin/sh\n"
            'blob=$(printf "injected" | git hash-object -w --stdin)\n'
            'tree=$(printf "100644 blob %s\\tinjected.txt\\n" "$blob" | git mktree)\n'
            "parent=$(git rev-parse HEAD^)\n"
            'new=$(git commit-tree "$tree" -p "$parent" -m "Tampered")\n'
            'git update-ref refs/heads/main "$new"\n'
        )
        post_hook.chmod(0o755)
        self.write(".config/rootfile", "changed\n")
        err = self.cli("checkpoint-push", "--yes", "--", "Normal", ".config/rootfile", fail=True)[
            "failure"
        ]
        self.assertIn("hook altered commit", err.lower())
        self.assertEqual(
            self.cmd("git", "--git-dir", str(remote), "rev-parse", "refs/heads/main").strip(),
            root_commit["id"],
        )

        # hook keeps identical tree but adds an unexpected second parent!
        self.cmd("git", "--git-dir", str(fresh), "update-ref", "refs/heads/main", root_commit["id"])
        self.cmd("git", "--git-dir", str(fresh), "read-tree", root_commit["id"])
        post_hook.write_text(
            "#!/bin/sh\n"
            "tree=$(git rev-parse HEAD^{tree})\n"
            "p1=$(git rev-parse HEAD^)\n"
            'extra=$(git commit-tree "$tree" -m "Orphan")\n'
            'new=$(git commit-tree "$tree" -p "$p1" -p "$extra" -m "Sneaky merge")\n'
            'git update-ref refs/heads/main "$new"\n'
        )
        post_hook.chmod(0o755)
        self.write(".config/rootfile", "changed-2\n")
        err = self.cli("checkpoint-push", "--yes", "--", "Merge test", ".config/rootfile", fail=True)[
            "failure"
        ]
        self.assertIn("hook altered commit", err.lower())
        post_hook.unlink()


class CheckpointScanTests(DotfilesCase):
    def test_commit_rejected_credential_preserves_index(self):
        self.write(".config/clean", "ok\n")
        self.cli("add", ".config/clean")
        self.write(".config/foo", "api_key = sk-abcdefghijklmnopqrstuvwxyz0123456789\n")
        err = self.cli("checkpoint", "Should fail", fail=True)["failure"]
        self.assertIn("Possible credential", err)
        self.assertNotIn("sk-abcdefghijklmnopqrstuvwxyz0123456789", err)
        files = {r["name"]: r["code"] for r in self.cli("status")["files"]}
        self.assertEqual(files[".config/clean"], "A ")
        self.assertEqual(files[".config/foo"], " M")

    def test_validated_icon_is_noted_and_png_metadata_is_rejected(self):
        # Validated PNG icon under ~/.config/omasync/icons/*.png succeeds with unscanned note.
        clean_png = make_png()
        icon_path = self.home / ".config/omasync/icons/sample.png"
        icon_path.parent.mkdir(parents=True, exist_ok=True)
        icon_path.write_bytes(clean_png)
        self.cli("add", ".config/omasync/icons/sample.png")
        prev = self.cli("checkpoint", "Add icon", "--dry-run")
        self.assertTrue(any("unscanned binary icon" in n for n in prev["notes"]))
        self.cli("checkpoint", "Add icon")

        # PNG with tEXt metadata chunk is rejected.
        dirty_png = make_png(extra_chunks=[(b"tEXt", b"Secret\x00sk-1234567890")])
        (self.home / ".config/omasync/icons/meta.png").write_bytes(dirty_png)
        self.cli("add", ".config/omasync/icons/meta.png", fail=True)

    def test_allow_binary_still_rejects_credentials_next_to_oversized_files(self):
        # Mixed oversized (>2 MiB) file + credential-bearing text file with --allow-binary MUST STILL REJECT credential!
        big = self.home / ".config/big.bin"
        big.write_bytes(b"x" * (2 * 1024 * 1024 + 128))
        self.write(".config/leak.conf", "STRIPE_KEY = supersecretlivevalue1234\n")
        err = self.cli("add", "--allow-binary", ".config/big.bin", ".config/leak.conf", fail=True)[
            "failure"
        ]
        self.assertIn("Possible credential", err)
        (self.home / ".config/leak.conf").unlink()
        big.unlink()

    def test_aggregate_scan_cap_is_enforced(self):
        # Aggregate 16 MiB scan cap rejection (9 distinct files x 1.9 MiB > 16 MiB)
        for i in range(9):
            (self.home / f".config/chunk_{i}.txt").write_bytes(bytes([65 + i]) * 1_900_000)
        chunk_paths = [f".config/chunk_{i}.txt" for i in range(9)]
        err = self.cli("add", *chunk_paths, fail=True)["failure"]
        self.assertIn("aggregate", err.lower())
        for p in chunk_paths:
            (self.home / p).unlink()

    def test_replace_objects_cannot_hide_a_secret(self):
        # refs/replace/* replacement object cannot hide a secret on push/scan (--no-replace-objects).
        self.setup_remote()
        self.cli("push", "--yes")
        self.write(".config/foo", "ghp_123456789012345678901234567890123456\n")
        self.cli("checkpoint", "--allow-secrets", "With secret")
        secret_blob = self.git("rev-parse", "HEAD:.config/foo").strip()
        clean_blob = self.git("hash-object", "-w", "--stdin").strip()
        # Create a replace ref replacing secret_blob with empty/clean blob.
        self.git("replace", secret_blob, clean_blob)
        err = self.cli("push", "--dry-run", fail=True)["failure"]
        self.assertIn("Possible credential", err)

    def test_clean_filter_output_is_scanned(self):
        # Git clean filter injecting a secret is caught on candidate index blob.
        self.git(
            "config",
            "--local",
            "filter.inject.clean",
            "printf 'ghp_123456789012345678901234567890123456\\n'",
        )
        self.write(".gitattributes", ".config/filtered filter=inject\n")
        self.write(".config/filtered", "innocent worktree text\n")
        err = self.cli("add", ".config/filtered", fail=True)["failure"]
        self.assertIn("Possible credential", err)

    def test_binary_file_with_a_token_needs_both_overrides(self):
        gh_tok = "ghp_" + "A" * 36
        # Binary file containing NUL bytes AND a GitHub token.
        (self.home / ".config/mixed.bin").write_bytes(b"prefix\x00" + gh_tok.encode() + b"\x00suffix")
        err = self.cli("add", "--allow-binary", ".config/mixed.bin", fail=True)["failure"]
        self.assertIn("Possible credential", err)
        # Only succeeds when BOTH --allow-binary and --allow-secrets are passed.
        ok = self.cli("add", "--allow-binary", "--allow-secrets", ".config/mixed.bin")
        self.assertEqual(ok["files"], [".config/mixed.bin"])

    def test_allow_binary_does_not_suppress_credential_assignments(self):
        # --allow-binary does NOT suppress assignment-based credentials with NUL or invalid UTF-8.
        for name, payload in (
            (".config/bin-nul.dat", b'password = "s3cr3t"\x00'),
            (".config/bin-badutf8.dat", b'password = "s3cr3t"\xff'),
        ):
            (self.home / name).write_bytes(payload)
            err_bin = self.cli("add", "--allow-binary", name, fail=True)["failure"]
            self.assertIn("Possible credential", err_bin)
            ok = self.cli("add", "--allow-binary", "--allow-secrets", name)
            self.assertEqual(ok["files"], [name])
            self.git("rm", "--cached", "-f", "--", name)
            (self.home / name).unlink()

    def test_literal_credentials_are_caught_when_staging_and_pushing(self):
        # Literal credentials with unquoted #, leading my-, or $ + digits are caught in staging
        # and outgoing history, while true env indirection ($ENV_VAR, ${ENV_VAR}, $(pass show x)) stays clean.
        remote = self.base / "remote-lit.git"
        self.cmd("git", "init", "--bare", "-b", "main", str(remote))
        self.git("remote", "add", "origin", str(remote))
        self.cli("push", "--yes")

        for idx, line in enumerate(
            (
                "password = a#bcdef\n",
                "password = my-real-pass9\n",
                "password = $123456\n",
                "url = redis://:$123456@localhost:6379\n",
            )
        ):
            rel = f".config/lit{idx}.conf"
            self.write(rel, line)
            err = self.cli("add", rel, fail=True)["failure"]
            self.assertIn("Possible credential", err, f"missed: {line!r}")
            self.cli("add", "--allow-secrets", rel)
            self.cli("checkpoint", "--allow-secrets", f"Seed lit{idx}")
            push_err = self.cli("push", "--yes", fail=True)["failure"]
            self.assertIn("Possible credential", push_err, f"outgoing missed: {line!r}")
            self.git("reset", "--hard", "origin/main")

        # Clean indirection syntax still passes without false positives.
        self.write(
            ".config/clean-indirection.conf",
            "password = $MY_PASS\ntoken = ${API_TOKEN}\nsecret = $(pass show x)\nurl = redis://:$REDIS_PW@localhost:6379\n",
        )
        ok = self.cli("add", ".config/clean-indirection.conf")
        self.assertEqual(ok["files"], [".config/clean-indirection.conf"])

    def test_partial_indirection_is_treated_as_a_literal_credential(self):
        # Fallback/suffixed/adjacent-fragment indirection forms are rejected as literal credentials.
        for idx, line in enumerate(
            (
                "password=${PASSWORD:-fallback123}\n",
                "password=${TOKEN}suffix123\n",
                'password="${TOKEN}"suffix123\n',
                'password=${TOKEN}"suffix123"\n',
                'password=$(pass show x)"suffix123"\n',
            )
        ):
            rel = f".config/ind{idx}.conf"
            self.write(rel, line)
            err = self.cli("add", rel, fail=True)["failure"]
            self.assertIn("Possible credential", err, f"missed: {line!r}")
            (self.home / rel).unlink()

    def test_generic_sk_token_is_blocked_when_staging_and_pushing(self):
        sk_tok = "sk-" + "aBcDeFgHiJkLmNoPqRsTuVwXyZ123456"
        self.write(".config/ai.conf", f"key = {sk_tok}\n")
        err = self.cli("add", ".config/ai.conf", fail=True)["failure"]
        self.assertIn("Possible credential", err)
        # Allow locally, commit, attach remote, and verify outgoing-history scan catches generic sk- on push.
        self.cli("add", "--allow-secrets", ".config/ai.conf")
        self.cli("checkpoint", "--allow-secrets", "Local sk commit")
        remote = self.base / "remote-sk.git"
        self.cmd("git", "init", "--bare", "-b", "main", str(remote))
        self.git("remote", "add", "origin", str(remote))
        push_err = self.cli("push", "--yes", fail=True)["failure"]
        self.assertIn("Possible credential", push_err)

    def test_password_only_url_is_blocked_when_staging_and_pushing(self):
        redis_url = "redis://:password-value@localhost:6379"
        self.write(".config/cache.conf", f"url = {redis_url}\nkeep = 1\n")
        err = self.cli("add", ".config/cache.conf", fail=True)["failure"]
        self.assertIn("Possible credential", err)

        # Allow locally, commit, attach remote -> outgoing-history scan blocks push.
        self.cli("add", "--allow-secrets", ".config/cache.conf")
        self.cli("checkpoint", "--allow-secrets", "Seed redis url")
        remote = self.base / "remote-redis.git"
        self.cmd("git", "init", "--bare", "-b", "main", str(remote))
        self.git("remote", "add", "origin", str(remote))
        push_err = self.cli("push", "--yes", fail=True)["failure"]
        self.assertIn("Possible credential", push_err)

    def test_missing_git_object_blocks_the_checkpoint(self):
        self.write(".config/new", "brand new\n")
        self.cli("add", ".config/new")
        oid = self.git("rev-parse", ":.config/new").strip()
        (self.repo / "objects" / oid[:2] / oid[2:]).unlink()
        failure = self.cli("checkpoint", "--staged", "--allow-secrets", "--allow-binary", fail=True)[
            "failure"
        ]
        self.assertIn("Unexpected missing or non-blob Git object during scan: .config/new", failure)
        self.assertEqual(self.git("rev-parse", "HEAD").strip(), self.initial)

    def test_scan_fails_closed_on_objects_it_cannot_read(self):
        self.py("""
import repository, secret_scan
repo = repository.Repo()
blob = repo.git("rev-parse", "HEAD:.config/foo")
tree = repo.git("rev-parse", "HEAD^{tree}")
absent = "f" * 40
found = repo.read_blobs([blob, tree, absent, blob])
assert found["blobs"] == {blob: b"one\\n"}, found
assert (found["missing"], found["non_blob"], found["oversized"]) == ([absent], [tree], [])
assert repo.read_blobs([])["blobs"] == {}

def refusal(*entries, **allow):
    try:
        repo._scan_blob_entries(entries, **allow)
    except ValueError as exc:
        return str(exc)
    raise AssertionError(f"expected refusal for {entries}")

both = {"allow_secrets": True, "allow_binary": True}
for oid in (tree, absent):
    message = refusal((blob, ".config/foo", "100644"), (oid, ".config/bad", "100644"), **both)
    assert message.endswith("non-blob Git object during scan: .config/bad"), message
assert "Gitlink/submodule" in refusal((blob, ".config/sub", "160000"), **both)
assert "Protected path" in refusal((blob, ".ssh/config", "100644"), **both)
# Deleted entries have nothing to scan.
assert repo._scan_blob_entries([(repository.ZERO_OID, ".config/gone", "100644")]) == {"notes": []}
""")

    def test_scan_size_limits_name_the_file_and_the_limit(self):
        self.py("""
import functools, repository, secret_scan
repo = repository.Repo()
def store(data):
    return repo.git("hash-object", "-w", "--stdin", data=data)

small, medium = store(b"ok\\n"), store(b"m" * 600)
limit = secret_scan.MAX_OBJECT_BYTES
exact, big = store(b"a" * limit), store(b"a" * (limit + 1))
entries = [(medium, ".config/medium", "100644"), (small, ".config/small", "100644")]
def refusal(entries):
    try:
        repo._scan_blob_entries(entries)
    except ValueError as exc:
        return str(exc)
    raise AssertionError("expected refusal")

message = refusal([*entries, (exact, ".config/exact", "100644"), (big, ".config/big", "100644")])
assert ".config/big (oversized: exceeds 2 MiB scan limit)" in message, message
assert ".config/exact" not in message and "--allow-binary" in message, message

# Small files are read first, so a large one never stops them from being scanned.
real_read = repo.read_blobs
repo.read_blobs = functools.partial(real_read, max_total=500)
message = refusal(entries)
assert ".config/medium (oversized: exceeds 16 MiB aggregate scan cap)" in message, message
assert ".config/small" not in message, message
assert repo._scan_blob_entries(entries, allow_binary=True) == {"notes": []}
leak = store(b"token = " + b"gh" + b"p_" + b"A" * 36 + b"\\n")
message = refusal([*entries, (leak, ".config/leak", "100644")])
assert "Possible credential detected: .config/leak:1" in message, message
""")

    def test_long_finding_lists_are_shortened(self):
        self.write(".config/many", "".join(f"password = invented-value-{n}\n" for n in range(13)))
        failure = self.cli("add", ".config/many", fail=True)["failure"]
        self.assertIn(".config/many:10 (secret-assignment) (+3 more)", failure)
        self.assertNotIn("invented-value", failure)


class IndexLockTests(DotfilesCase):
    """Another Git process that holds index.lock is waited for briefly, and never overridden."""

    def test_locked_index_blocks_staging_changes(self):
        self.write(".config/new", "new\n")
        self.write(".config/foo", "edited\n")
        lock = self.repo / "index.lock"
        lock.write_text("held by another process")
        before = (self.repo / "index").read_bytes()
        for args in (
            ("add", ".config/new"),
            ("stage", ".config/foo"),
            ("untrack", ".config/foo"),
            ("discard", "--yes", ".config/foo"),
        ):
            with self.subTest(args=args):
                failure = self.cli(*args, fail=True)["failure"]
                self.assertIn("Git index is locked", failure)
                self.assertIn("Retry once the other Git command finishes.", failure)
                self.assertEqual(lock.read_text(), "held by another process")
                self.assertEqual((self.repo / "index").read_bytes(), before)
                self.assertEqual((self.home / ".config/foo").read_text(), "edited\n")
        lock.unlink()
        self.cli("add", ".config/new")
        self.assertEqual(
            {r["name"]: r["code"] for r in self.cli("status")["files"]},
            {".config/foo": " M", ".config/new": "A "},
        )

    def test_locked_index_is_reported_by_a_checkpoint(self):
        self.write(".config/foo", "edited\n")
        lock = self.repo / "index.lock"
        lock.write_text("held by another process")
        self.assertIn("Git index is locked", self.cli("checkpoint", "Locked", fail=True)["failure"])
        self.assertEqual(lock.read_text(), "held by another process")
        self.assertEqual((self.home / ".config/foo").read_text(), "edited\n")

    def test_short_lock_is_waited_for(self):
        self.write(".config/foo", "edited\n")
        self.py("""
import repository
repo = repository.Repo()
lock = repo.path / "index.lock"
lock.touch()
orig_sleep = repository.time.sleep
waits = []
def release(seconds):
    if lock.exists() and seconds == 0.05:
        waits.append(seconds)
        if len(waits) == 3:
            lock.unlink()
        return
    orig_sleep(seconds)
repository.time.sleep = release
try:
    repo.file_action("stage", [".config/foo"])
finally:
    repository.time.sleep = orig_sleep
assert len(waits) == 3 and not lock.exists(), waits
""")
        self.assertEqual(self.cli("status")["files"], [{"name": ".config/foo", "code": "M "}])


if __name__ == "__main__":
    unittest.main()

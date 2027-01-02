"""Phase 1 security, reviewed-state contract, secret scanning, and descriptor I/O tests."""

import fcntl
import hashlib
import json
import re
import struct
import subprocess
import unittest
import zlib
from pathlib import Path

import test_omasync

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "bin/omasync"
QMLTESTRUNNER = Path("/usr/lib/qt6/bin/qmltestrunner")


def make_png(width=2, height=2, extra_chunks=()):
    """Create a valid minimal PNG with optional extra chunks (e.g. metadata chunks)."""

    def chunk(ctype, payload):
        crc = zlib.crc32(ctype + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + ctype + payload + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw = b"".join(b"\x00" + b"\xff\x00\x00" * width for _ in range(height))
    idat = zlib.compress(raw)
    body = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
    for ctype, payload in extra_chunks:
        body += chunk(ctype, payload)
    body += chunk(b"IDAT", idat) + chunk(b"IEND", b"")
    return body


class Phase1SecurityTests(unittest.TestCase):
    setUp = test_omasync.Omasync.setUp
    cmd = test_omasync.Omasync.cmd
    cli = test_omasync.Omasync.cli
    py = test_omasync.Omasync.py
    write = test_omasync.Omasync.write

    def git(self, *args):
        return self.cmd("git", "--git-dir", self.repo, "--work-tree", self.home, *args)

    def setup_remote(self, name="origin"):
        remote = self.base / name
        self.cmd("git", "init", "--bare", "-b", "main", remote)
        self.git("remote", "add", name, str(remote))
        return remote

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

    def test_reviewed_state_tokens_reject_mismatch_across_mutations(self):
        remote = self.setup_remote()
        self.cli("push", "--yes")

        # 1. checkpoint / commit / checkpoint --staged / checkpoint-files
        self.write(".config/foo", "v2\n")
        cp_prev = self.cli("checkpoint", "Msg", "--dry-run")
        self.assertEqual(cp_prev["action"], "checkpoint")
        self.assertEqual(len(cp_prev["review_token"]), 64)
        self.write(".config/foo", "v3\n")
        self.cli("checkpoint", "Msg", "--expect-review", cp_prev["review_token"], fail=True)

        commit_prev = self.cli("commit", "Msg", "--dry-run")
        self.assertEqual(commit_prev["action"], "commit")
        self.cli("commit", "Msg", "--expect-review", commit_prev["review_token"])

        self.write(".config/foo", "v4\n")
        self.cli("stage", ".config/foo")
        staged_prev = self.cli("checkpoint", "--staged", "Staged", "--dry-run")
        self.write(".config/foo", "v5\n")
        self.cli("stage", ".config/foo")
        self.cli(
            "checkpoint", "--staged", "Staged", "--expect-review", staged_prev["review_token"], fail=True
        )
        staged_prev2 = self.cli("checkpoint", "--staged", "Staged", "--dry-run")
        self.cli("checkpoint", "--staged", "Staged", "--expect-review", staged_prev2["review_token"])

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

        # 2. discard / ignore / unignore / untrack / untrack-ignore + folder ignore descendant binding
        disc_prev = self.cli("discard", ".config/foo", "--dry-run")
        self.write(".config/foo", "v8\n")
        self.cli(
            "discard", "--yes", "--expect-review", disc_prev["review_token"], ".config/foo", fail=True
        )
        disc_prev2 = self.cli("discard", ".config/foo", "--dry-run")
        self.cli("discard", "--yes", "--expect-review", disc_prev2["review_token"], ".config/foo")
        self.assertEqual((self.home / ".config/foo").read_text(), "v5\n")

        self.write(".config/sub/a", "a\n")
        self.write(".config/sub/b", "b\n")
        self.cli("add", ".config/sub/a")
        folder_ign_1 = self.cli("ignore", ".config/sub", "--dry-run")
        self.cli("add", ".config/sub/b")
        folder_ign_2 = self.cli("ignore", ".config/sub", "--dry-run")
        self.assertNotEqual(folder_ign_1["review_token"], folder_ign_2["review_token"])
        self.cli(
            "ignore", "--yes", "--expect-review", folder_ign_1["review_token"], ".config/sub", fail=True
        )
        self.cli("unstage", ".config/sub/a", ".config/sub/b")
        (self.home / ".config/sub/a").unlink()
        (self.home / ".config/sub/b").unlink()
        (self.home / ".config/sub").rmdir()

        self.write(".config/untracked.txt", "u\n")
        ign_prev = self.cli("ignore", ".config/untracked.txt", "--dry-run")
        self.write(".gitignore", "/.other\n")
        self.cli(
            "ignore",
            "--yes",
            "--expect-review",
            ign_prev["review_token"],
            ".config/untracked.txt",
            fail=True,
        )
        ign_prev2 = self.cli("ignore", ".config/untracked.txt", "--dry-run")
        self.cli(
            "ignore", "--yes", "--expect-review", ign_prev2["review_token"], ".config/untracked.txt"
        )
        unign_prev = self.cli("unignore", ".config/untracked.txt", "--dry-run")
        self.cli("unignore", "--yes", "--expect-review", "0" * 64, ".config/untracked.txt", fail=True)
        self.cli(
            "unignore", "--yes", "--expect-review", unign_prev["review_token"], ".config/untracked.txt"
        )

        # untrack and untrack-ignore mismatch
        self.cli("add", ".config/untracked.txt")
        self.cli("checkpoint", "Track extra")
        ut_prev = self.cli("untrack", ".config/untracked.txt", "--dry-run")
        self.cli("untrack", "--yes", "--expect-review", "0" * 64, ".config/untracked.txt", fail=True)
        self.cli("untrack", "--yes", "--expect-review", ut_prev["review_token"], ".config/untracked.txt")
        self.cli("checkpoint", "Commit untrack")
        self.cli("add", ".config/untracked.txt")
        self.cli("checkpoint", "Retrack extra")
        uti_prev = self.cli("untrack-ignore", ".config/untracked.txt", "--dry-run")
        self.cli(
            "untrack-ignore", "--yes", "--expect-review", "0" * 64, ".config/untracked.txt", fail=True
        )
        self.cli(
            "untrack-ignore",
            "--yes",
            "--expect-review",
            uti_prev["review_token"],
            ".config/untracked.txt",
        )
        self.cli("checkpoint", "Drop extra")
        (self.home / ".gitignore").unlink()
        (self.home / ".config/untracked.txt").unlink()

        # 3. push / pull / restore / sync / checkpoint-push
        push_prev = self.cli("push", "--dry-run")
        self.assertEqual(push_prev["action"], "push")
        self.assertIn("review_token", push_prev)
        self.cli("push", "--yes", "--expect-review", push_prev["review_token"])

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

        rest_prev = self.cli("restore", self.initial, "--dry-run")
        self.cli("restore", "--yes", "--expect-review", "0" * 64, self.initial, fail=True)
        self.cli("restore", "--yes", "--expect-review", rest_prev["review_token"], self.initial)
        self.assertEqual((self.home / ".config/foo").read_text(), "one\n")

        self.write(".config/foo", "sync-val\n")
        sync_prev = self.cli("sync", "--dry-run")
        self.assertEqual(sync_prev["action"], "sync")
        self.assertEqual(sync_prev["resolved_action"], "checkpoint-push")
        self.assertEqual(len(sync_prev["review_token"]), 64)
        self.cli("sync", "--yes", "--expect-review", sync_prev["review_token"], "Sync msg")
        self.assertEqual(self.cli("status")["ahead"], 0)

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

    def test_terminal_show_distinguishes_previews_from_completed_actions(self):
        self.setup_remote()
        for args in (("push", "--dry-run"), ("sync", "--dry-run")):
            out = self.cmd(CLI, *args)
            self.assertTrue(out.strip())
            self.assertNotIn("KeyError", out)
        self.write(".config/foo", "edited\n")
        for args in (
            ("checkpoint", "--dry-run"),
            ("checkpoint-files", "--dry-run", "--", "Msg", ".config/foo"),
            ("checkpoint-push", "--dry-run", "--", "Msg", ".config/foo"),
            ("discard", "--dry-run", ".config/foo"),
        ):
            out = self.cmd(CLI, *args)
            self.assertTrue(out.strip())
        # Completed stage action must NOT say "Preview stage"!
        staged_out = self.cmd(CLI, "stage", ".config/foo")
        self.assertNotIn("Preview", staged_out)
        self.assertIn("stage: .config/foo", staged_out)

    def test_deleted_remote_branch_pushurl_history_and_publication_time_lease_failure(self):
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

    def test_push_head_drift_and_post_commit_remote_revalidation(self):
        remote = self.setup_remote()
        self.cli("push", "--yes")
        other_remote = self.base / "other_remote"
        self.cmd("git", "init", "--bare", "-b", "main", str(other_remote))

        # 1. If HEAD moves during confirm() of push, push MUST refuse instead of pushing newer HEAD.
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

        # 2. If origin URL is repointed during post-commit hook of checkpoint-push, push fails with push_error!
        self.git("update-ref", "refs/heads/main", c_a)
        self.cli("push", "--yes")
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

        # Case A: hook alters committed tree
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

        # Case B: hook keeps identical tree but adds an unexpected second parent!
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

    def test_binary_oversized_mixed_batch_aggregate_cap_replace_objects_and_clean_filter(self):
        # 1. Validated PNG icon under ~/.config/omasync/icons/*.png succeeds with unscanned note.
        clean_png = make_png()
        icon_path = self.home / ".config/omasync/icons/sample.png"
        icon_path.parent.mkdir(parents=True, exist_ok=True)
        icon_path.write_bytes(clean_png)
        self.cli("add", ".config/omasync/icons/sample.png")
        prev = self.cli("checkpoint", "Add icon", "--dry-run")
        self.assertTrue(any("unscanned binary icon" in n for n in prev["notes"]))
        self.cli("checkpoint", "Add icon")

        # 2. PNG with tEXt metadata chunk is rejected.
        dirty_png = make_png(extra_chunks=[(b"tEXt", b"Secret\x00sk-1234567890")])
        (self.home / ".config/omasync/icons/meta.png").write_bytes(dirty_png)
        self.cli("add", ".config/omasync/icons/meta.png", fail=True)

        # 3. Mixed oversized (>2 MiB) file + credential-bearing text file with --allow-binary MUST STILL REJECT credential!
        big = self.home / ".config/big.bin"
        big.write_bytes(b"x" * (2 * 1024 * 1024 + 128))
        self.write(".config/leak.conf", "STRIPE_KEY = supersecretlivevalue1234\n")
        err = self.cli("add", "--allow-binary", ".config/big.bin", ".config/leak.conf", fail=True)[
            "failure"
        ]
        self.assertIn("Possible credential", err)
        (self.home / ".config/leak.conf").unlink()
        big.unlink()

        # 4. Aggregate 16 MiB scan cap rejection (9 distinct files x 1.9 MiB > 16 MiB)
        for i in range(9):
            (self.home / f".config/chunk_{i}.txt").write_bytes(bytes([65 + i]) * 1_900_000)
        chunk_paths = [f".config/chunk_{i}.txt" for i in range(9)]
        err = self.cli("add", *chunk_paths, fail=True)["failure"]
        self.assertIn("aggregate", err.lower())
        for p in chunk_paths:
            (self.home / p).unlink()

        # 5. refs/replace/* replacement object cannot hide a secret on push/scan (--no-replace-objects).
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

        # 6. Git clean filter injecting a secret is caught on candidate index blob.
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

    def test_restore_revalidates_after_backup_excludes_unrelated_staging_and_handles_renames(self):
        self.write(".config/foo", "v2\n")
        self.cli("checkpoint", "Second")
        # Public preview_restore must not leak internal _items.
        preview = self.cli("restore", self.initial, "--dry-run")
        self.assertNotIn("_items", preview)
        self.assertIn("review_token", preview)

        # 1. Backup-time modification aborts restore before overwriting the newer edit.
        self.py(f"""
import repository
repo = repository.Repo()
real_backup = repository.backup
def mutate_during_backup(paths):
    res = real_backup(paths)
    (repository.HOME / ".config/foo").write_text("edited during backup\\n")
    return res
repository.backup = mutate_during_backup
try:
    repo.restore({self.initial!r})
except ValueError as e:
    assert any(w in str(e).lower() for w in ("backup", "changed", "checkpoint")), str(e)
else:
    raise AssertionError("expected post-backup revalidation failure")
assert (repository.HOME / ".config/foo").read_text() == "edited during backup\\n"
""")
        # Revert the simulated backup-time edit to clean state.
        self.write(".config/foo", "v2\n")

        # 2. Tampering with the real index after revalidation (both an unrelated staged file and a
        # tampered blob for the restored path) cannot leak into the restore commit because restore
        # builds its candidate directly from immutable local_head + reviewed target OIDs.
        self.py(f"""
import repository
repo = repository.Repo()
real_commit = repo._commit_verified
injected_oid = [None]
def inject_real_index(cand, *args, **kwargs):
    (repository.HOME / ".config/unrelated").write_text("unrelated staged\\n")
    repo.git("add", "--", ".config/unrelated")
    # Also stage a newer blob for the restored path itself!
    bad_oid = repo.git("hash-object", "-w", "--stdin", data=b"tampered blob\\n")
    injected_oid[0] = bad_oid
    repo.git("update-index", "--cacheinfo", f"100644,{{bad_oid}},.config/foo")
    return real_commit(cand, *args, **kwargs)
repo._commit_verified = inject_real_index
saved = repo.restore({self.initial!r})
tree_files = set(repo.git("ls-tree", "-r", "--name-only", saved["id"]).splitlines())
assert ".config/unrelated" not in tree_files, tree_files
assert repo.git("show", f"{{saved['id']}}:.config/foo") == "one", repo.git("show", f"{{saved['id']}}:.config/foo")
# BOTH unrelated staging AND concurrent staging on the restored path were preserved in real index!
assert ".config/unrelated" in repo.git("diff", "--cached", "--name-only").splitlines()
assert repo.git("rev-parse", ":.config/foo") == injected_oid[0], repo.git("rev-parse", ":.config/foo")
repo.git("rm", "--cached", "-f", "--", ".config/unrelated")
(repository.HOME / ".config/unrelated").unlink()
repo.git("restore", "--staged", "--", ".config/foo")
""")

        # 3. Restoring across a rename (identical content -> porcelain R) succeeds cleanly with no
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

        # 4. Concurrent file created during write-tree is NOT overwritten by restore.
        self.write(".config/later-created", "from old commit\n")
        self.cli("add", ".config/later-created")
        c_with_file = self.cli("checkpoint", "Add later-created")["id"]
        (self.home / ".config/later-created").unlink()
        self.cli("checkpoint", "Remove later-created")
        self.py(f"""
import repository
repo = repository.Repo()
real_git = repo.git
created = [False]
def create_during_write_tree(*args, **kw):
    res = real_git(*args, **kw)
    if args and args[0] == "write-tree" and not created[0]:
        created[0] = True
        (repository.HOME / ".config/later-created").write_text("concurrent user edit\\n")
    return res
repo.git = create_during_write_tree
try:
    repo.restore({c_with_file!r})
except ValueError as e:
    assert "changed" in str(e).lower() or "overwritten" in str(e).lower(), str(e)
else:
    raise AssertionError("expected restore to abort when absent path appears during write-tree")
assert (repository.HOME / ".config/later-created").read_text() == "concurrent user edit\\n"
""")
        (self.home / ".config/later-created").unlink()

        # 5. Restoring a commit that deletes both a regular file and a tracked symlink succeeds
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

    def test_push_instead_of_explicit_pushurl_and_chained_instead_of_guard(self):
        self.py("""
import repository
repo = repository.Repo()
repo.git("remote", "add", "origin", "https://github.com/example/dots.git")
repo.git("config", "remote.origin.pushurl", "https://github.com/example/dots.git")
repo.git("config", "url.ssh://git@github.com/.pushInsteadOf", "https://github.com/")

# 1. Explicit HTTPS pushurl must NOT be rewritten to SSH by pushInsteadOf on resolve or push,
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

# 2. Chained url.*.insteadOf is detected and rejected offline.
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

    def test_ignore_files_rejects_concurrent_gitignore_edits_without_clobbering(self):
        self.write(".gitignore", "/.existing\n")
        self.write(".config/to-ignore", "cache\n")
        # 1. Concurrent edit during backup aborts before writing and preserves external edit.
        self.py("""
import repository
repo = repository.Repo()
preview = repo.preview_file_action("ignore", [".config/to-ignore"])
real_backup = repository.backup
def edit_during_backup(paths):
    res = real_backup(paths)
    (repository.HOME / ".gitignore").write_text("/.existing\\n/.external_rule\\n")
    return res
repository.backup = edit_during_backup
try:
    repo.file_action("ignore", [".config/to-ignore"], expect_review=preview["review_token"])
except ValueError as e:
    assert ".gitignore changed" in str(e), str(e)
else:
    raise AssertionError("expected .gitignore backup race rejection")
assert (repository.HOME / ".gitignore").read_text() == "/.existing\\n/.external_rule\\n"
""")
        # 2. Concurrent edit mid-operation is rejected and rollback does NOT clobber the external edit.
        self.py("""
import repository
repo = repository.Repo()
real_atomic = repository.atomic
injected = [False]
def race_on_second_write(path, data, *args, **kwargs):
    res = real_atomic(path, data, *args, **kwargs)
    if not injected[0] and path.name == ".gitignore":
        injected[0] = True
        # Simulate another process editing .gitignore right after our first write.
        path.write_text("/.existing\\n/.external_mid\\n")
    return res
repository.atomic = race_on_second_write
# Trigger a multi-write unignore path (directory + rule) or format_gitignore second write.
(repository.HOME / ".gitignore").write_text("/.existing\\n")
(repository.HOME / ".config/to-ignore2").write_text("cache2\\n")
try:
    repo.file_action("ignore", [".config/to-ignore2"])
except ValueError as e:
    assert "concurrently" in str(e).lower() or "changed" in str(e).lower(), str(e)
else:
    raise AssertionError("expected concurrent .gitignore write rejection")
assert (repository.HOME / ".gitignore").read_text() == "/.existing\\n/.external_mid\\n"
""")

    def test_online_suggestion_rejects_deleted_gitlab_token_and_passes_no_replace(self):
        # Commit a file with a synthetic GitLab token (including after an embedded CR) using --allow-secrets,
        # then remove those lines and confirm neither reaches OpenCode.
        gitlab_tok = "glpat-" + "AbCdEf1234567890_xyz"
        (self.home / ".config/notes").write_bytes(f"prefix\rold = {gitlab_tok}\nkeep = 1\n".encode())
        self.cli("add", "--allow-secrets", ".config/notes")
        self.cli("checkpoint", "--allow-secrets", "Seed token")
        self.write(".config/notes", "keep = 1\n")
        self.py("""
import repository, suggestion
from unittest.mock import patch

repo = repository.Repo()
calls = []
real_git = repo.git
def spy_git(*args, **kw):
    if args and args[0] == "diff":
        calls.append((args, kw.get("no_replace")))
    return real_git(*args, **kw)

with patch.object(repo, "git", side_effect=spy_git), \
     patch.object(suggestion, "generate", side_effect=AssertionError("must not call generate")):
    try:
        suggestion.suggest(repo, [".config/notes"])
    except ValueError as e:
        assert "sensitive" in str(e).lower(), str(e)
    else:
        raise AssertionError("expected deleted GitLab token after CR to be blocked from online suggestion")
assert len(calls) >= 2 and all(nr is True for _, nr in calls), calls
# Both diff --cached calls must bind the exact local_head OID.
head = real_git("rev-parse", "--verify", "HEAD")
assert all(head in args for args, _ in calls), calls

# Direct check on changed_lines() preserving embedded carriage returns and unicode line separators.
tok = "glpat" + "-AbCdEf1234567890_xyz"
lines = suggestion.changed_lines(f"diff --git a/x b/x\\n@@ -1 +1 @@\\n-safe\\r{tok}\\u2028more\\n+ok\\n")
assert any(tok in ln for ln in lines), lines
""")

    def test_binary_with_embedded_secret_still_blocked_under_allow_binary_and_scoped_exemptions(self):
        gh_tok = "ghp_" + "A" * 36
        # Binary file containing NUL bytes AND a GitHub token.
        (self.home / ".config/mixed.bin").write_bytes(b"prefix\x00" + gh_tok.encode() + b"\x00suffix")
        err = self.cli("add", "--allow-binary", ".config/mixed.bin", fail=True)["failure"]
        self.assertIn("Possible credential", err)
        # Only succeeds when BOTH --allow-binary and --allow-secrets are passed.
        ok = self.cli("add", "--allow-binary", "--allow-secrets", ".config/mixed.bin")
        self.assertEqual(ok["files"], [".config/mixed.bin"])

        self.py("""
import secret_scan

# Scoped exemptions, quoted passwords containing # / ;, and multiple assignments per line.
f1 = secret_scan.scan_text_bytes(b'password = "s3cr3t" # org.freedesktop.secrets\\n')
assert f1, "expected password assignment with D-Bus comment to be caught"
f2 = secret_scan.scan_text_bytes(b"password = abcd\\n")
assert f2, "expected 4-char password assignment to be caught"
f3 = secret_scan.scan_text_bytes(b"service = org.freedesktop.secrets\\nprimary_key = id\\n")
assert not f3, f"expected clean config, got {f3}"
f4 = secret_scan.scan_text_bytes(b'password = "a#bcdef"\\n')
assert f4, "expected quoted password containing # to be caught"
f5 = secret_scan.scan_text_bytes(b"password = 'a;bcdef'\\n")
assert f5, "expected single-quoted password containing ; to be caught"
f6 = secret_scan.scan_text_bytes(b"token=$ENV_VAR password=realpass\\n")
assert f6, "expected second assignment on same line after $ENV_VAR to be caught"
f7 = secret_scan.scan_text_bytes(b'{"token": "$ENV_VAR", "api_key": "a#secret"}\\n')
assert f7, "expected JSON second assignment with # to be caught"
f8 = secret_scan.scan_text_bytes(b"token = pass show work/api\\n")
assert not f8, f"expected pass indirection to stay clean, got {f8}"
""")

    def test_generic_sk_token_blocked_in_staging_and_outgoing_history(self):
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

    def test_concurrent_staging_during_checkpoint_push_and_reconciliation_preserved(self):
        remote = self.base / "remote-race.git"
        self.cmd("git", "init", "--bare", "-b", "main", str(remote))
        self.git("remote", "add", "origin", str(remote))
        self.cli("push", "--yes")

        self.write(".config/foo", "v2\n")
        self.cli("add", ".config/foo")
        # 1. Staging a newer blob during _scan_blob_entries() is detected before commit and preserved.
        self.py("""
import repository
repo = repository.Repo()
head_before = repo.head_oid()
real_scan = repo._scan_blob_entries
def stage_during_scan(entries, **kw):
    res = real_scan(entries, **kw)
    (repository.HOME / ".config/foo").write_text("v2-during-scan\\n")
    repo.git("add", "--", ".config/foo")
    return res
repo._scan_blob_entries = stage_during_scan
try:
    repo.commit("Should abort on scan-time staging")
except ValueError as e:
    assert "changed after review" in str(e).lower(), str(e)
else:
    raise AssertionError("expected commit to reject concurrent staging during _scan_blob_entries")
assert repo.head_oid() == head_before
assert repo.git("show", ":.config/foo") == "v2-during-scan"
""")

        # 2. Staging a newer blob during destination_tip() aborts checkpoint_push without losing it,
        # and staging during ls-tree in locked reconciliation also preserves the newer staged blob.
        self.py("""
import repository
repo = repository.Repo()
head_before = repo.head_oid()
real_dest_tip = repo.destination_tip
def stage_newer_during_probe(branch, push_info):
    res = real_dest_tip(branch, push_info)
    (repository.HOME / ".config/foo").write_text("v3-newer\\n")
    repo.git("add", "--", ".config/foo")
    return res
repo.destination_tip = stage_newer_during_probe
try:
    repo.checkpoint_push([".config/foo"], "Should abort on newer staging")
except ValueError as e:
    assert "changed after review" in str(e).lower(), str(e)
else:
    raise AssertionError("expected checkpoint_push to reject concurrent staging during destination probe")
assert repo.head_oid() == head_before
assert repo.git("show", ":.config/foo") == "v3-newer", repo.git("show", ":.config/foo")

# Reconciliation holds index.lock: staging a newer blob during ls-tree is detected under lock and preserved.
expected_snap = repo._real_index_snapshot([".config/foo"])
real_git = repo.git
staged_during_ls_tree = [False]
def stage_during_ls_tree(*args, **kw):
    res = real_git(*args, **kw)
    if args and args[0] == "ls-tree" and not staged_during_ls_tree[0]:
        staged_during_ls_tree[0] = True
        (repository.HOME / ".config/foo").write_text("v4-during-ls-tree\\n")
        real_git("add", "--", ".config/foo")
    return res
repo.git = stage_during_ls_tree
repo._reconcile_real_index_to_commit(head_before, [".config/foo"], expected_real_index=expected_snap)
repo.git = real_git
assert repo.git("show", ":.config/foo") == "v4-during-ls-tree", repo.git("show", ":.config/foo")
""")

    def test_restore_rejects_replace_objects_and_assume_unchanged_or_skip_worktree_flags(self):
        self.write(".config/foo", "v2\n")
        self.cli("checkpoint", "Second")
        # 1. Local edit hidden via git replace on HEAD blob is still caught because status uses no_replace=True.
        self.write(".config/foo", "uncommitted local edit\n")
        v2_oid = self.git("rev-parse", "HEAD:.config/foo").strip()
        edit_oid = self.git("hash-object", "-w", str(self.home / ".config/foo")).strip()
        self.git("replace", v2_oid, edit_oid)
        err = self.cli("restore", self.initial, "--yes", fail=True)["failure"]
        self.assertIn("Checkpoint your changes", err)
        self.git("replace", "-d", v2_oid)
        self.write(".config/foo", "v2\n")

        # 2. Local edit hidden via --assume-unchanged is rejected before overwriting.
        self.git("update-index", "--assume-unchanged", "--", ".config/foo")
        self.write(".config/foo", "hidden assume-unchanged edit\n")
        err2 = self.cli("restore", self.initial, "--yes", fail=True)["failure"]
        self.assertIn("assume-unchanged", err2.lower())
        self.assertEqual((self.home / ".config/foo").read_text(), "hidden assume-unchanged edit\n")
        self.git("update-index", "--no-assume-unchanged", "--", ".config/foo")
        self.write(".config/foo", "v2\n")

        # 3. Local edit hidden via --skip-worktree is rejected before overwriting.
        self.git("update-index", "--skip-worktree", "--", ".config/foo")
        self.write(".config/foo", "hidden skip-worktree edit\n")
        err3 = self.cli("restore", self.initial, "--yes", fail=True)["failure"]
        self.assertIn("skip-worktree", err3.lower())
        self.assertEqual((self.home / ".config/foo").read_text(), "hidden skip-worktree edit\n")
        self.git("update-index", "--no-skip-worktree", "--", ".config/foo")

    def test_frozen_index_prevents_staging_loss_in_checkpoint_restore_untrack_ignore_and_ad_stage(self):
        # 1. Staging a newer blob immediately after files() returns in _candidate_index() is caught
        # before commit and preserved untouched because status + snapshot use one frozen index copy.
        self.write(".config/foo", "v2-worktree\n")
        self.py("""
import repository
repo = repository.Repo()
head_before = repo.head_oid()
real_files = repo.files
injected = [False]
def stage_after_files(*args, **kw):
    res = real_files(*args, **kw)
    if not injected[0] and kw.get("index") is not None:
        injected[0] = True
        bad_oid = repo.git("hash-object", "-w", "--stdin", data=b"concurrent-staged-v3\\n")
        repo.git("update-index", "--cacheinfo", f"100644,{bad_oid},.config/foo")
    return res
repo.files = stage_after_files
try:
    repo.commit("Should reject post-files staging")
except ValueError as e:
    assert "changed after review" in str(e).lower(), str(e)
else:
    raise AssertionError("expected commit to reject staging injected after files()")
assert repo.head_oid() == head_before
assert repo.git("show", ":.config/foo") == "concurrent-staged-v3"
repo.git("restore", "--staged", "--", ".config/foo")
""")
        self.cli("checkpoint", "Second")

        # 2. Staging immediately after restore's clean-status recheck is caught against immutable HEAD
        # BEFORE mutating the worktree, preserving the newly staged blob.
        self.py(f"""
import repository
repo = repository.Repo()
real_files = repo.files
calls = [0]
def stage_after_recheck(*args, **kw):
    res = real_files(*args, **kw)
    calls[0] += 1
    # Call 1: initial preview_restore; Call 2: recheck preview_restore; Call 3: restore's not self.files()
    if calls[0] == 3:
        bad_oid = repo.git("hash-object", "-w", "--stdin", data=b"post-recheck-staged\\n")
        repo.git("update-index", "--cacheinfo", f"100644,{{bad_oid}},.config/foo")
    return res
repo.files = stage_after_recheck
try:
    repo.restore({self.initial!r})
except ValueError as e:
    assert "staged index changed" in str(e).lower(), str(e)
else:
    raise AssertionError("expected restore to reject staging injected after recheck")
assert repo.git("show", ":.config/foo") == "post-recheck-staged"
assert (repository.HOME / ".config/foo").read_text() == "v2-worktree\\n"
repo.git("restore", "--staged", "--", ".config/foo")
""")

        # 3. untrack-ignore revalidates targets before atomic index removal and preserves concurrent staging.
        self.write(".gitignore", "/.existing\n")
        self.py("""
import repository
repo = repository.Repo()
real_atomic = repository.atomic
staged = [False]
def stage_during_gitignore_write(path, data, *args, **kw):
    res = real_atomic(path, data, *args, **kw)
    if not staged[0] and path.name == ".gitignore":
        staged[0] = True
        (repository.HOME / ".config/foo").write_text("edited-during-untrack\\n")
        repo.git("add", "--", ".config/foo")
    return res
repository.atomic = stage_during_gitignore_write
try:
    repo.file_action("untrack-ignore", [".config/foo"])
except ValueError as e:
    assert "changed" in str(e).lower(), str(e)
else:
    raise AssertionError("expected untrack-ignore to reject concurrent edit/staging")
assert repo.git("show", ":.config/foo") == "edited-during-untrack"
assert (repository.HOME / ".gitignore").read_text() == "/.existing\\n"
repo.git("restore", "--staged", "--worktree", "--", ".config/foo")
""")

        # 4. Staging a deleted newly added file (AD status) cleanly removes it from the index.
        self.write(".config/ephemeral", "temp\n")
        self.cli("add", ".config/ephemeral")
        (self.home / ".config/ephemeral").unlink()
        codes = {r["name"]: r["code"] for r in self.cli("status")["files"]}
        self.assertEqual(codes.get(".config/ephemeral"), "AD")
        self.cli("stage", ".config/ephemeral")
        self.assertEqual(self.cli("status")["files"], [])

        # 5. untrack-ignore preserves Git's rm --cached safety check on AM partially staged files.
        self.write(".config/partial", "v1-staged\n")
        self.cli("add", ".config/partial")
        self.write(".config/partial", "v2-worktree\n")
        err_am = self.cli("untrack-ignore", ".config/partial", "--yes", fail=True)["failure"]
        self.assertTrue(err_am)
        self.assertEqual(self.git("show", ":.config/partial").strip(), "v1-staged")
        self.assertEqual((self.home / ".gitignore").read_text(), "/.existing\n")
        self.git("rm", "--cached", "-f", "--", ".config/partial")
        (self.home / ".config/partial").unlink()

        # 6. untrack-ignore with expect_review derives expected index/worktree from the exact
        # snapshot that passed token validation, catching an edit+restage right after recheck.
        self.py("""
import repository
repo = repository.Repo()
preview = repo.preview_file_action("untrack-ignore", [".config/foo"])
real_prev = repo._preview_file_action_internal
calls = [0]
def tamper_right_after_recheck(action, paths):
    res = real_prev(action, paths)
    calls[0] += 1
    # Call 1: initial file_action check; Call 2: post-backup recheck in ignore_files()
    if calls[0] == 2:
        (repository.HOME / ".config/foo").write_text("post-recheck-edit\\n")
        repo.git("add", "--", ".config/foo")
    return res
repo._preview_file_action_internal = tamper_right_after_recheck
try:
    repo.file_action("untrack-ignore", [".config/foo"], expect_review=preview["review_token"])
except ValueError as e:
    assert "changed" in str(e).lower(), str(e)
else:
    raise AssertionError("expected untrack-ignore to reject edit+restage immediately after recheck")
assert repo.git("show", ":.config/foo") == "post-recheck-edit"
assert (repository.HOME / ".gitignore").read_text() == "/.existing\\n"
repo.git("restore", "--staged", "--worktree", "--", ".config/foo")
""")

        # 7. stage/add publishes atomically under index.lock: an AD file recreated and staged
        # externally during _scan_blob_entries() is NOT overwritten or removed.
        self.write(".config/race-ad", "v1\n")
        self.cli("add", ".config/race-ad")
        (self.home / ".config/race-ad").unlink()
        self.py("""
import repository
repo = repository.Repo()
real_scan = repo._scan_blob_entries
injected = [False]
def recreate_during_scan(entries, **kw):
    res = real_scan(entries, **kw)
    if not injected[0]:
        injected[0] = True
        (repository.HOME / ".config/race-ad").write_text("v2-recreated\\n")
        repo.git("add", "--", ".config/race-ad")
    return res
repo._scan_blob_entries = recreate_during_scan
try:
    repo.file_action("stage", [".config/race-ad"])
except ValueError as e:
    assert "changed concurrently" in str(e).lower(), str(e)
else:
    raise AssertionError("expected stage to reject concurrent restaging of AD file during scan")
assert repo.git("show", ":.config/race-ad") == "v2-recreated"
""")

    def test_df_conflicts_plain_untrack_discard_oid_and_setup_index_preservation(self):
        # 1a. Staging file `a` while another process stages `a/b` during scan rejects and preserves `a/b`.
        self.write(".config/df1", "file-a\n")
        self.py("""
import repository
repo = repository.Repo()
real_scan = repo._scan_blob_entries
injected = [False]
def stage_descendant(entries, **kw):
    res = real_scan(entries, **kw)
    if not injected[0]:
        injected[0] = True
        oid = repo.git("hash-object", "-w", "--stdin", data=b"descendant-blob\\n")
        repo.git("update-index", "--add", "--cacheinfo", f"100644,{oid},.config/df1/child")
    return res
repo._scan_blob_entries = stage_descendant
try:
    repo.file_action("stage", [".config/df1"])
except ValueError as e:
    assert "changed concurrently" in str(e).lower(), str(e)
else:
    raise AssertionError("expected stage(a) to reject concurrent descendant a/b")
assert repo.git("show", ":.config/df1/child") == "descendant-blob"
repo.git("update-index", "--force-remove", "--", ".config/df1/child")
""")
        (self.home / ".config/df1").unlink()

        # 1b. Staging `a/b` while another process stages ancestor file `a` during scan rejects and preserves `a`.
        self.write(".config/df2/child", "child-b\n")
        self.py("""
import repository
repo = repository.Repo()
real_scan = repo._scan_blob_entries
injected = [False]
def stage_ancestor(entries, **kw):
    res = real_scan(entries, **kw)
    if not injected[0]:
        injected[0] = True
        oid = repo.git("hash-object", "-w", "--stdin", data=b"ancestor-blob\\n")
        repo.git("update-index", "--add", "--cacheinfo", f"100644,{oid},.config/df2")
    return res
repo._scan_blob_entries = stage_ancestor
try:
    repo.file_action("stage", [".config/df2/child"])
except ValueError as e:
    assert "changed concurrently" in str(e).lower(), str(e)
else:
    raise AssertionError("expected stage(a/b) to reject concurrent ancestor a")
assert repo.git("show", ":.config/df2") == "ancestor-blob"
repo.git("update-index", "--force-remove", "--", ".config/df2")
""")
        (self.home / ".config/df2/child").unlink()

        # 2. Plain untrack rejects edit+restage injected immediately after token validation.
        self.py("""
import repository
repo = repository.Repo()
preview = repo.preview_file_action("untrack", [".config/foo"])
real_prev = repo._preview_file_action_internal
tampered = [False]
def tamper_after_validate(action, paths):
    res = real_prev(action, paths)
    if not tampered[0]:
        tampered[0] = True
        (repository.HOME / ".config/foo").write_text("restaged-after-untrack-preview\\n")
        repo.git("add", "--", ".config/foo")
    return res
repo._preview_file_action_internal = tamper_after_validate
try:
    repo.file_action("untrack", [".config/foo"], expect_review=preview["review_token"])
except ValueError as e:
    assert "changed" in str(e).lower(), str(e)
else:
    raise AssertionError("expected plain untrack to reject concurrent edit+restage")
assert repo.git("show", ":.config/foo") == "restaged-after-untrack-preview"
repo.git("restore", "--staged", "--worktree", "--", ".config/foo")
""")

        # 3. discard binds immutable reviewed OID and rejects HEAD move + restage after post-backup recheck.
        self.write(".config/foo", "dirty-before-discard\n")
        self.py("""
import repository
repo = repository.Repo()
preview = repo.preview_file_action("discard", [".config/foo"])
real_prev = repo._preview_file_action_internal
calls = [0]
def move_head_and_restage_after_recheck(action, paths):
    res = real_prev(action, paths)
    calls[0] += 1
    # Call 1: initial token check; Call 2: post-backup recheck
    if calls[0] == 2:
        (repository.HOME / ".config/other").write_text("advance-head\\n")
        repo.git("add", "--", ".config/other")
        repo.git("commit", "-m", "Advance HEAD during discard", "--", ".config/other")
        (repository.HOME / ".config/foo").write_text("newer-edit-after-recheck\\n")
        repo.git("add", "--", ".config/foo")
    return res
repo._preview_file_action_internal = move_head_and_restage_after_recheck
try:
    repo.file_action("discard", [".config/foo"], expect_review=preview["review_token"])
except ValueError as e:
    assert "changed" in str(e).lower(), str(e)
else:
    raise AssertionError("expected discard to reject HEAD move + restage after recheck")
assert repo.git("show", ":.config/foo") == "newer-edit-after-recheck"
assert (repository.HOME / ".config/foo").read_text() == "newer-edit-after-recheck\\n"
repo.git("restore", "--staged", "--worktree", "--", ".config/foo")
""")

        # 4. setup.checkout() preserves concurrent index staging and refuses to overwrite index.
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

    def test_round9_discard_df_and_save_race_restore_batch_recheck_binary_assignments_and_untrack_ignore_lock(
        self,
    ):
        # 1. Discard of deleted a/b rejects conflicting staged ancestor a (and token binds df_conflicts).
        self.write(".config/dfdisc/sub", "sub-v1\n")
        self.cli("add", ".config/dfdisc/sub")
        self.cli("checkpoint", "Add dfdisc/sub")
        self.git("rm", "--", ".config/dfdisc/sub")
        tok_before = self.cli("discard", "--dry-run", ".config/dfdisc/sub")["review_token"]
        anc_file = self.base / "anc-blob.txt"
        anc_file.write_text("ancestor-staged\n")
        anc_oid = self.git("hash-object", "-w", str(anc_file)).strip()
        self.git("update-index", "--add", "--cacheinfo", f"100644,{anc_oid},.config/dfdisc")
        err_df = self.cli(
            "discard", "--yes", "--expect-review", tok_before, ".config/dfdisc/sub", fail=True
        )["failure"]
        self.assertIn("conflicting", err_df.lower())
        self.assertEqual(self.git("show", ":.config/dfdisc").strip(), "ancestor-staged")
        self.git("rm", "--cached", "-f", "--", ".config/dfdisc")
        self.git("checkout", "HEAD", "--", ".config/dfdisc/sub")

        # 2. Discard aborts before publish/checkout when an editor saves during update-index.
        self.write(".config/foo", "dirty-v1\n")
        self.py("""
import repository
repo = repository.Repo()
real_git = repo.git
edited = [False]
def save_during_update_index(*args, **kw):
    res = real_git(*args, **kw)
    if args and args[0] == "update-index" and not edited[0]:
        edited[0] = True
        (repository.HOME / ".config/foo").write_text("saved-during-update-index\\n")
    return res
repo.git = save_during_update_index
try:
    repo.file_action("discard", [".config/foo"])
except ValueError as e:
    assert "changed before discard" in str(e).lower(), str(e)
else:
    raise AssertionError("expected discard to abort on save during update-index")
assert (repository.HOME / ".config/foo").read_text() == "saved-during-update-index\\n"
""")
        self.git("restore", "--staged", "--worktree", "--", ".config/foo")

        # 3. Restore revalidates each destructive batch: an edit during absent checkout aborts
        # before force-checking out existing files.
        self.write(".config/foo", "foo-v1\n")
        self.write(".config/absent-f", "absent-v1\n")
        self.cli("add", ".config/foo", ".config/absent-f")
        c1 = self.cli("checkpoint", "C1 foo and absent-f")["id"]
        self.write(".config/foo", "foo-v2\n")
        (self.home / ".config/absent-f").unlink()
        self.cli("checkpoint", "C2 edit foo and delete absent-f")
        self.py(f"""
import repository
repo = repository.Repo()
real_git = repo.git
saved = [False]
def edit_existing_during_absent_batch(*args, **kw):
    res = real_git(*args, **kw)
    if args and args[0] == "checkout-index" and "-f" not in args and not saved[0]:
        saved[0] = True
        (repository.HOME / ".config/foo").write_text("intervening-editor-save\\n")
    return res
repo.git = edit_existing_during_absent_batch
try:
    repo.restore({c1!r})
except ValueError as e:
    assert "changed during restore" in str(e).lower(), str(e)
else:
    raise AssertionError("expected restore to abort when existing file changes during earlier batch")
assert (repository.HOME / ".config/foo").read_text() == "intervening-editor-save\\n"
""")
        (self.home / ".config/absent-f").unlink()
        self.git("restore", "--staged", "--worktree", "--", ".config/foo")

        # 4. --allow-binary does NOT suppress assignment-based credentials with NUL or invalid UTF-8.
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

        # 5. untrack-ignore revalidates worktree inside index.lock (catches edit during git rm --cached).
        self.write(".gitignore", "/.existing\n")
        self.py("""
import repository
repo = repository.Repo()
real_git = repo.git
edited = [False]
def edit_during_rm_cached(*args, **kw):
    res = real_git(*args, **kw)
    if args and args[:2] == ("rm", "--cached") and not edited[0]:
        edited[0] = True
        (repository.HOME / ".config/foo").write_text("edited-under-lock\\n")
    return res
repo.git = edit_during_rm_cached
try:
    repo.file_action("untrack-ignore", [".config/foo"])
except ValueError as e:
    assert "changed during untrack-ignore" in str(e).lower(), str(e)
else:
    raise AssertionError("expected untrack-ignore to reject edit during locked rm --cached")
assert repo.git("ls-files", "--", ".config/foo") == ".config/foo"
assert (repository.HOME / ".gitignore").read_text() == "/.existing\\n"
""")

    def test_round10_restore_head_drift_untrack_ignore_gitignore_race_preexisting_df_and_literal_passwords(
        self,
    ):
        # 1. Restore revalidates branch/HEAD before every destructive batch (aborts before overwriting worktree).
        self.write(".config/foo", "v2\n")
        self.cli("checkpoint", "Second")
        self.py(f"""
import repository
repo = repository.Repo()
real_snap = repo._real_index_snapshot
advanced = [False]
def advance_head_after_snap(paths, **kw):
    res = real_snap(paths, **kw)
    if not advanced[0]:
        advanced[0] = True
        (repository.HOME / ".config/other-head").write_text("move-head\\n")
        repo.git("add", "--", ".config/other-head")
        repo.git("commit", "-m", "Advance HEAD right before checkout", "--", ".config/other-head")
    return res
repo._real_index_snapshot = advance_head_after_snap
try:
    repo.restore({self.initial!r})
except ValueError as e:
    assert "head changed" in str(e).lower(), str(e)
else:
    raise AssertionError("expected restore to abort when HEAD advances before worktree mutation")
assert (repository.HOME / ".config/foo").read_text() == "v2\\n"
""")

        # 2. untrack-ignore verifies .gitignore digest and effective ignore rules inside index.lock,
        # preserving external .gitignore edits and keeping the file tracked on failure.
        self.write(".gitignore", "/.existing\n")
        self.py("""
import repository
repo = repository.Repo()
real_git = repo.git
tampered = [False]
def edit_gitignore_during_rm_cached(*args, **kw):
    res = real_git(*args, **kw)
    if args and args[:2] == ("rm", "--cached") and not tampered[0]:
        tampered[0] = True
        (repository.HOME / ".gitignore").write_text("/.existing\\n# external edit removed rule\\n")
    return res
repo.git = edit_gitignore_during_rm_cached
try:
    repo.file_action("untrack-ignore", [".config/foo"])
except ValueError as e:
    assert ".gitignore changed" in str(e).lower() or "ignore rules" in str(e).lower(), str(e)
else:
    raise AssertionError("expected untrack-ignore to reject .gitignore edit during locked rm --cached")
assert repo.git("ls-files", "--", ".config/foo") == ".config/foo"
assert (repository.HOME / ".gitignore").read_text() == "/.existing\\n# external edit removed rule\\n"
""")

        # 3a. Pre-existing staged descendant a/b blocks staging file a and preserves a/b.
        self.write(".config/pre1/child", "staged-child\n")
        self.cli("add", ".config/pre1/child")
        (self.home / ".config/pre1/child").unlink()
        (self.home / ".config/pre1").rmdir()
        self.write(".config/pre1", "replacement-file\n")
        err_a = self.cli("stage", ".config/pre1", fail=True)["failure"]
        self.assertIn("conflicting staged path", err_a.lower())
        self.assertEqual(self.git("show", ":.config/pre1/child").strip(), "staged-child")
        self.git("rm", "--cached", "-f", "--", ".config/pre1/child")
        (self.home / ".config/pre1").unlink()

        # 3b. Pre-existing staged ancestor a blocks staging a/b and preserves a.
        self.write(".config/pre2", "staged-ancestor\n")
        self.cli("add", ".config/pre2")
        (self.home / ".config/pre2").unlink()
        self.write(".config/pre2/child", "replacement-child\n")
        err_b = self.cli("stage", ".config/pre2/child", fail=True)["failure"]
        self.assertIn("conflicting staged path", err_b.lower())
        self.assertEqual(self.git("show", ":.config/pre2").strip(), "staged-ancestor")
        self.git("rm", "--cached", "-f", "--", ".config/pre2")
        (self.home / ".config/pre2/child").unlink()
        (self.home / ".config/pre2").rmdir()

        # 4. Literal credentials with unquoted #, leading my-, or $ + digits are caught in staging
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

    def test_round11_branch_drift_fallback_indirection_high_risk_deletions_and_system_ai_cli_symlink(
        self,
    ):
        # 1. Switching to another branch at the same commit aborts discard, untrack, and untrack-ignore.
        self.git("branch", "other-branch")
        self.write(".config/foo", "dirty-branch-test\n")
        self.py("""
import repository
repo = repository.Repo()
preview = repo.preview_file_action("discard", [".config/foo"])
real_prev = repo._preview_file_action_internal
calls = [0]
def switch_branch_after_recheck(action, paths):
    res = real_prev(action, paths)
    calls[0] += 1
    if calls[0] == 2:
        repo.git("symbolic-ref", "HEAD", "refs/heads/other-branch")
    return res
repo._preview_file_action_internal = switch_branch_after_recheck
try:
    repo.file_action("discard", [".config/foo"], expect_review=preview["review_token"])
except ValueError as e:
    assert "branch or head changed" in str(e).lower(), str(e)
else:
    raise AssertionError("expected discard to reject same-commit branch switch")
repo.git("symbolic-ref", "HEAD", "refs/heads/main")
repo.git("restore", "--staged", "--worktree", "--", ".config/foo")

# Same check for plain untrack and untrack-ignore.
for act in ("untrack", "untrack-ignore"):
    prev = repo.preview_file_action(act, [".config/foo"])
    swapped = [False]
    def swap_branch(action, paths):
        res = real_prev(action, paths)
        if not swapped[0]:
            swapped[0] = True
            repo.git("symbolic-ref", "HEAD", "refs/heads/other-branch")
        return res
    repo._preview_file_action_internal = swap_branch
    try:
        repo.file_action(act, [".config/foo"], expect_review=prev["review_token"])
    except ValueError as e:
        assert "branch or head changed" in str(e).lower() or "changed" in str(e).lower(), str(e)
    else:
        raise AssertionError(f"expected {act} to reject same-commit branch switch")
    repo.git("symbolic-ref", "HEAD", "refs/heads/main")
""")

        # 2. Fallback/suffixed/adjacent-fragment indirection forms are rejected as literal credentials.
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

        # 2b. Reviewed ignore and unignore also reject same-commit branch drift before writing .gitignore.
        self.write(".config/branch-ign", "x\n")
        self.write(".gitignore", "/.existing\n")
        self.py("""
import repository
repo = repository.Repo()
real_prev = repo._preview_file_action_internal
for act, target_file in (("ignore", ".config/branch-ign"), ("unignore", ".existing")):
    if act == "unignore":
        (repository.HOME / ".existing").write_text("y\\n")
    prev = repo.preview_file_action(act, [target_file])
    calls = [0]
    def switch_after_recheck(action, paths):
        res = real_prev(action, paths)
        calls[0] += 1
        if calls[0] == 2:
            repo.git("symbolic-ref", "HEAD", "refs/heads/other-branch")
        return res
    repo._preview_file_action_internal = switch_after_recheck
    try:
        repo.file_action(act, [target_file], expect_review=prev["review_token"])
    except ValueError as e:
        assert "branch or head changed" in str(e).lower(), str(e)
    else:
        raise AssertionError(f"expected {act} to reject branch drift before writing .gitignore")
    repo.git("symbolic-ref", "HEAD", "refs/heads/main")
assert (repository.HOME / ".gitignore").read_text() == "/.existing\\n"
""")
        (self.home / ".config/branch-ign").unlink()
        if (self.home / ".existing").exists():
            (self.home / ".existing").unlink()

        # 3. High-risk incoming deletions (e.g. restore deleting .bashrc) emit deletion warnings.
        c_no_bashrc = self.git("rev-parse", "HEAD").strip()
        self.write(".bashrc", "export TEST=1\n")
        self.cli("add", ".bashrc")
        self.cli("checkpoint", "Add bashrc")
        del_prev = self.cli("restore", c_no_bashrc, "--dry-run")
        warn_text = "\n".join(del_prev.get("warnings", []))
        self.assertIn("deletion", warn_text.lower())
        self.assertIn(".bashrc", warn_text)

        # 4. apps.catalog() follows root-owned /usr/share/omarchy/bin/omarchy-install-ai-cli -> /usr/bin/...
        self.py("""
import apps
from pathlib import Path
from unittest.mock import patch

if Path("/usr/bin/omarchy-install-ai-cli").is_file():
    fake_om = apps.HOME / "fake-om"
    (fake_om / "bin").mkdir(parents=True)
    (fake_om / "bin/omarchy-install-ai-cli").symlink_to("/usr/bin/omarchy-install-ai-cli")
    fake_cmds = {"commands": [{"group": "install", "hidden": False, "name": "ai cli", "args": ""}]}
    with patch.object(apps, "OM", fake_om), \
         patch.object(apps, "run", return_value=__import__("json").dumps(fake_cmds)):
        cat = apps.catalog()
        assert cat, "expected AI CLI entries parsed via /usr/bin symlink"
""")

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

    def test_password_only_credentialed_url_blocked_in_staging_outgoing_and_deleted_suggestion(self):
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

        # Delete the line -> online suggestion still blocks it without calling generate().
        self.write(".config/cache.conf", "keep = 1\n")
        self.py("""
import repository, suggestion
from unittest.mock import patch

repo = repository.Repo()
with patch.object(suggestion, "generate", side_effect=AssertionError("must not call generate")):
    try:
        suggestion.suggest(repo, [".config/cache.conf"])
    except ValueError as e:
        assert "sensitive" in str(e).lower(), str(e)
    else:
        raise AssertionError("expected deleted password-only redis URL to be blocked from suggestion")
""")

    def test_untracked_symlink_loop_terminates_cleanly(self):
        loop_dir = self.home / ".config/loop"
        loop_dir.mkdir(parents=True, exist_ok=True)
        (loop_dir / "self").symlink_to("..")
        (loop_dir / "real.txt").write_text("ok\n")
        res = self.cli("files", "untracked")
        self.assertIsInstance(res, list)
        page = self.cli("file-page", "untracked", "0", "")
        self.assertIn("rows", page)

    def test_non_default_bare_repo_path_protected_and_git_env_scrubbed(self):
        custom = self.home / ".my-bare-dotfiles"
        self.cmd("git", "init", "--bare", "-b", "main", str(custom))
        self.cmd("git", "--git-dir", str(custom), "config", "--local", "user.name", "Test")
        self.cmd("git", "--git-dir", str(custom), "config", "--local", "user.email", "t@example.invalid")
        self.write(".config/omasync/local.toml", f'version = 1\n[repository]\npath = "{custom}"\n')
        err = self.cli("add", ".my-bare-dotfiles/HEAD", fail=True)["failure"]
        self.assertIn("Git metadata", err)

        hostile_env = {
            **self.env,
            "GIT_INDEX_FILE": str(self.base / "poison-index"),
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "core.hooksPath",
            "GIT_CONFIG_VALUE_0": str(self.base / "evil-hooks"),
        }
        p = subprocess.run(
            [str(CLI), "--json", "status"],
            cwd=self.base,
            env=hostile_env,
            stdin=subprocess.DEVNULL,
            text=True,
            capture_output=True,
            timeout=20,
            check=False,
        )
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertFalse((self.base / "poison-index").exists())

    def test_three_state_github_visibility_resolver_and_cli_yes_enforcement(self):
        self.py("""
import json, os, repository, secret_scan
from types import SimpleNamespace
from unittest.mock import patch

# 1. Authenticated gh responses (PUBLIC, PRIVATE, INTERNAL) and GH_HOST stripping.
seen_envs = []
def fake_gh(*cmd, **kw):
    seen_envs.append(kw.get("env", {}))
    assert cmd[0] == "gh" and "github.com/example/dots" in cmd
    return SimpleNamespace(returncode=0, stdout=vis_out, stderr=b"")

with patch.dict(os.environ, {"GH_HOST": "evil.example"}), \
     patch.object(secret_scan.shutil, "which", side_effect=lambda b: "/usr/bin/" + b), \
     patch.object(secret_scan, "run", side_effect=fake_gh):
    for raw, expected in ((b"PUBLIC\\n", "public"), (b"PRIVATE\\n", "private"), (b"INTERNAL\\n", "internal")):
        vis_out = raw
        res = secret_scan.check_github_visibility("example/dots")
        assert res["state"] == expected, res
    assert all("GH_HOST" not in e for e in seen_envs)

# 2. Anonymous curl fallback (200 private:false, 200 private:true, 404, 302 redirect, timeout).
def fake_curl(*cmd, **kw):
    assert "--max-redirs" in cmd and "0" in cmd
    return SimpleNamespace(returncode=curl_rc, stdout=curl_out, stderr=b"")

with patch.object(secret_scan.shutil, "which", side_effect=lambda b: None if b == "gh" else "/usr/bin/curl"), \
     patch.object(secret_scan, "run", side_effect=fake_curl):
    curl_rc = 0
    curl_out = (json.dumps({"private": False}) + "\\n200").encode()
    assert secret_scan.check_github_visibility("example/dots")["state"] == "public"
    curl_out = (json.dumps({"private": True}) + "\\n200").encode()
    assert secret_scan.check_github_visibility("example/dots")["state"] == "private"
    curl_out = b'{"message":"Not Found"}\\n404'
    assert secret_scan.check_github_visibility("example/dots")["state"] == "unknown"
    curl_out = b"\\n302"
    assert secret_scan.check_github_visibility("example/dots")["state"] == "unknown"
    curl_rc = 28
    curl_out = b""
    assert secret_scan.check_github_visibility("example/dots")["state"] == "unknown"

# 3. Enforcement: --yes never bypasses PUBLIC or INTERNAL/UNKNOWN.
repo = repository.Repo()
push_info = {"kind": "https", "url": "https://github.com/example/dots.git", "identity": ("github.com", "example/dots"), "github_slug": "example/dots"}
with patch.object(secret_scan, "check_github_visibility", return_value={"state": "public", "slug": "example/dots", "detail": "GitHub repository example/dots is PUBLIC."}):
    try:
        repo._enforce_visibility(push_info, allow_public=False, for_preview=False)
    except ValueError as e:
        assert "--allow-public" in str(e)
    else:
        raise AssertionError("expected public block")
    assert repo._enforce_visibility(push_info, allow_public=True, for_preview=False)["state"] == "public"

for st in ("internal", "unknown"):
    with patch.object(secret_scan, "check_github_visibility", return_value={"state": st, "slug": "example/dots", "detail": st}):
        assert repo._enforce_visibility(push_info, for_preview=True)["requires_ack"] is True
        try:
            repo._enforce_visibility(push_info, allow_unknown_visibility=False, for_preview=False)
        except ValueError as e:
            assert "--allow-unknown-visibility" in str(e)
        else:
            raise AssertionError(f"expected block for {st}")
        assert repo._enforce_visibility(push_info, allow_unknown_visibility=True, for_preview=False)["state"] == st
""")

    def test_remote_url_transport_allowlist_and_linear_scanner(self):
        non_bare = self.base / "not_bare"
        non_bare.mkdir()
        (non_bare / "HEAD").write_text("ref: refs/heads/main\n")

        self.py(
            test_omasync.ASSERT_LINEAR
            + f"""
import secret_scan

for good in (
    "https://github.com/Example/Dots.git",
    "git@github.com:example/dots.git",
    "ssh://git@github.com/example/dots.git",
    "ssh://git@ssh.github.com:443/Example/Dots.git",
):
    info = secret_scan.validate_remote_url(good)
    assert info["identity"] == ("github.com", "example/dots"), (good, info)
    assert info["github_slug"].lower() == "example/dots"

for bad in (
    "-oProxyCommand=evil",
    "ext::sh -c id",
    "fd::1",
    "custom::helper",
    "ftp://example.com/repo.git",
    "foo://example.com/repo.git",
    "http://github.com/example/dots.git",
    "https://user:s3cr3tpass@github.com/example/dots.git",
    "file:///tmp/repo",
    {str(non_bare)!r},
):
    try:
        secret_scan.validate_remote_url(bad)
    except ValueError as e:
        assert "s3cr3tpass" not in str(e), str(e)
    else:
        raise AssertionError(f"expected rejection for {{bad}}")

# Linear-time scan check on 16 KiB uninterrupted text + generic *_KEY assignment rule.
assert secret_scan.scan_text_bytes(b"a" * 16384) == []
assert_linear(secret_scan.scan_text_bytes, lambda size: b"a" * size, 4096)
assert secret_scan.scan_text_bytes(b"STRIPE_KEY = live_secret_value_1234\\n") == [(1, "secret-assignment")]
"""
        )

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

    def test_high_risk_incoming_and_shell_json_widget_guard(self):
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

        self.py("""
import secret_scan
assert secret_scan.check_shell_json_widget(b'{"bar":{"layout":{"right":["braydonw.omasync"]}}}') is None
assert secret_scan.check_shell_json_widget(b'{"bar":{"layout":{"centerEnd":[{"id":"braydonw.omasync"}]}}}') is None
assert "does not include braydonw.omasync" in secret_scan.check_shell_json_widget(b'{"bar":{"layout":{"invented":["braydonw.omasync"]}}}')
assert "not valid JSON" in secret_scan.check_shell_json_widget(b"{broken")
assert "deletes" in secret_scan.check_shell_json_widget(None)
""")

    def test_owner_only_0600_warnings_in_page_checkpoint_and_doctor(self):
        secret_like = self.write(".config/private-note", "regular text\n")
        secret_like.chmod(0o600)
        page = self.cli("file-page", "untracked", "0", "--", "", ".config")
        row = next(r for r in page["rows"] if r["name"] == ".config/private-note")
        self.assertTrue(row.get("owner_only"))
        self.assertEqual(page["folder"].get("owner_only_count"), 1)
        self.assertIn("0600", page["folder"].get("owner_only_notice", ""))

        # Ignored view does not show Git permission warnings for ignored files.
        ignored_like = self.write(".config/ignored-private", "ignored\n")
        ignored_like.chmod(0o600)
        self.write(".gitignore", "/.config/ignored-private\n")
        ign_page = self.cli("file-page", "ignored", "0", "--", "", ".config")
        self.assertNotIn("owner_only_notice", ign_page["folder"])

        self.cli("add", ".config/private-note")
        # Changed view (status) annotates 0600 files with owner_only + count + notice.
        st = self.cli("status")
        st_row = next(r for r in st["files"] if r["name"] == ".config/private-note")
        self.assertTrue(st_row.get("owner_only"))
        self.assertEqual(st.get("owner_only_count"), 1)
        self.assertIn("0600", st.get("owner_only_notice", ""))

        cp_prev = self.cli("checkpoint", "Note", "--dry-run")
        self.assertTrue(any("0600" in w for w in cp_prev["warnings"]))
        self.cli("checkpoint", "Note")

        # Default doctor omits reviewed/committed 0600 files; --permissions lists all with no cap.
        doc = self.cli("doctor")
        self.assertFalse(any("0600" in f for f in doc["findings"]))

        for idx in range(7):
            extra = self.write(f".config/private-{idx}", f"note {idx}\n")
            extra.chmod(0o600)
            self.cli("add", f".config/private-{idx}")
        self.cli("checkpoint", "More owner-only files")

        doc_perm = self.cli("doctor", "--permissions")
        perm_finding = next((f for f in doc_perm["findings"] if "0600" in f), "")
        self.assertTrue(perm_finding)
        self.assertNotIn("more)", perm_finding)
        self.assertIn(".config/private-note", perm_finding)
        for idx in range(7):
            self.assertIn(f".config/private-{idx}", perm_finding)

        plain_doc = self.cmd(CLI, "doctor", "--permissions")
        self.assertNotIn("\\n", plain_doc)
        self.assertIn("\n  .config/private-note\n", plain_doc)
        for idx in range(7):
            self.assertIn(f"\n  .config/private-{idx}", plain_doc)

    def test_linked_dev_plugin_works_with_descriptor_hardening(self):
        self.py("""
import common, configuration as cfg
from unittest.mock import patch

dev_checkout = common.HOME / "Work/sample-plugin"
(dev_checkout / ".git").mkdir(parents=True)
(dev_checkout / ".git/config").write_text('[remote "origin"]\\n\\turl = https://github.com/example/sample.git\\n')
plugins_dir = common.HOME / ".config/omarchy/plugins"
plugins_dir.mkdir(parents=True)
(plugins_dir / "example.sample").symlink_to(dev_checkout)

with patch.object(cfg.apps, "inventory", return_value=[]):
    ops = cfg.operations({"plugins": {"install": ["https://github.com/example/sample"]}})
assert ops == [], ops
""")

    def test_trusted_root_dir_fd_rejects_symlinked_intermediate_directories(self):
        self.py("""
import common, app_catalog, configuration
from pathlib import Path

home = common.HOME
outside = home.parent / "outside"
outside.mkdir()
(outside / "secret.toml").write_text("version = 1\\n")
(outside / "evil.desktop").write_text("[Desktop Entry]\\nName=Evil\\n")

cfg_parent = home / ".config"
cfg_parent.mkdir(exist_ok=True)
(cfg_parent / "omasync").symlink_to(outside)

for fn in (
    lambda: common.load(home / ".config/omasync/secret.toml"),
    lambda: common.atomic(home / ".config/omasync/out.toml", "version = 1\\n", root=home),
    lambda: common.unlink_under(home, home / ".config/omasync/secret.toml"),
):
    try:
        fn()
    except ValueError as e:
        assert "symlink" in str(e).lower(), str(e)
    else:
        raise AssertionError("expected symlink rejection")

assert app_catalog.read_bounded(home / ".config/omasync/secret.toml", root=home) is None

icons_dir = home / ".config/omarchy/icons"
icons_dir.mkdir(parents=True)
(outside / "custom.svg").write_text("<svg/>")
(icons_dir / "linked").symlink_to(outside)
called = []
configuration.run = lambda *a, **kw: called.append(a)
configuration.shutil.which = lambda name: "/usr/bin/" + name
configuration.refresh_custom_icons()
assert not called, called

share = home / ".local/share"
share.mkdir(parents=True)
(share / "applications").symlink_to(outside)
try:
    common.unlink_under(home, home / ".local/share/applications/evil.desktop")
except ValueError as e:
    assert "symlink" in str(e).lower()
else:
    raise AssertionError("expected symlinked parent rejection on unlink")

# Operation-level checks: common.lock(), common.backup(), apps.apply(), launchers.apply().
import apps, launchers, os, shutil
from unittest.mock import patch

# 1. common.lock() rejects symlinked STATE directory and symlinked/FIFO lock file.
state_parent = home / ".local/state"
state_parent.mkdir(parents=True, exist_ok=True)
if (state_parent / "omasync").exists() or (state_parent / "omasync").is_symlink():
    shutil.rmtree(state_parent / "omasync")
(state_parent / "omasync").symlink_to(outside)
try:
    with common.lock():
        pass
except ValueError as e:
    assert "symlink" in str(e).lower(), str(e)
else:
    raise AssertionError("expected common.lock() to reject symlinked STATE dir")
(state_parent / "omasync").unlink()
(state_parent / "omasync").mkdir()
os.mkfifo(state_parent / "omasync/lock")
try:
    with common.lock():
        pass
except ValueError as e:
    assert "regular" in str(e).lower() or "lock" in str(e).lower(), str(e)
else:
    raise AssertionError("expected common.lock() to reject FIFO lock file")
(state_parent / "omasync/lock").unlink()
(state_parent / "omasync/lock").symlink_to(outside / "secret.toml")
try:
    with common.lock():
        pass
except ValueError as e:
    assert "symlink" in str(e).lower(), str(e)
else:
    raise AssertionError("expected common.lock() to reject symlinked lock file")
(state_parent / "omasync/lock").unlink()

# 2. common.backup() rejects symlinked intermediate directory under HOME.
(home / ".config/linkdir").symlink_to(outside)
try:
    common.backup([home / ".config/linkdir/secret.toml"])
except ValueError as e:
    assert "symlink" in str(e).lower(), str(e)
else:
    raise AssertionError("expected common.backup() to reject symlinked parent dir")

# 3. apps.apply() stock launcher copy/remove rejects symlinked applications dir.
fake_om = home.parent / "fake-omarchy"
om_apps = fake_om / "applications"
om_apps.mkdir(parents=True, exist_ok=True)
(om_apps / "DemoApp.desktop").write_text("[Desktop Entry]\\nType=Application\\nName=DemoApp\\nExec=demo\\n")
row = {"name": "launcher:DemoApp", "custom": False, "stock_launcher": True, "manual": False}
with patch.object(apps, "OM", fake_om), patch.object(apps, "command", return_value=["launcher", "install", "DemoApp"]):
    try:
        apps.apply(row, "install", lambda _msg: None)
    except ValueError as e:
        assert "symlink" in str(e).lower(), str(e)
    else:
        raise AssertionError("expected apps.apply() stock launcher install to reject symlinked dir")

# 4. launchers.apply() remove rejects both initial and TOCTOU-swapped symlinked launchers.
(share / "applications").unlink()
(share / "applications").mkdir()
(share / "applications/CustomApp.desktop").symlink_to(outside / "evil.desktop")
custom_row = {"name": "launcher:CustomApp", "custom": True, "definition": ("web", {"name": "CustomApp", "url": "https://example.com", "icon": ""})}
with patch.object(launchers, "command", return_value=["omarchy-webapp-remove", "CustomApp"]):
    try:
        launchers.apply(custom_row, "remove", lambda _msg: None)
    except ValueError as e:
        assert "unsafe" in str(e).lower() or "symlink" in str(e).lower(), str(e)
    else:
        raise AssertionError("expected launchers.apply() remove to reject symlinked launcher")

    # TOCTOU swap: valid launcher becomes a symlink during confirm(), caught by backup/unlink_under.
    (share / "applications/CustomApp.desktop").unlink()
    (share / "applications/CustomApp.desktop").write_text(
        "[Desktop Entry]\\nType=Application\\nName=CustomApp\\nExec=omarchy-launch-webapp https://example.com\\nIcon=CustomApp.png\\n"
    )
    def swap_to_symlink(_msg):
        (share / "applications/CustomApp.desktop").unlink()
        (share / "applications/CustomApp.desktop").symlink_to(outside / "evil.desktop")
    try:
        launchers.apply(custom_row, "remove", swap_to_symlink)
    except ValueError as e:
        assert "symlink" in str(e).lower(), str(e)
    else:
        raise AssertionError("expected launchers.apply() remove to reject TOCTOU symlink")
    assert (outside / "evil.desktop").exists()
""")

    def test_bounded_clipboard_paste_cli_and_clean_bidi(self):
        fake_bin = self.base / "fakebin"
        fake_bin.mkdir()
        wl = fake_bin / "wl-paste"
        env = {**self.env, "PATH": f"{fake_bin}:{self.env.get('PATH', '')}"}

        def run_paste(script_body, *args, fail=False):
            wl.write_text("#!/bin/sh\n" + script_body + "\n")
            wl.chmod(0o755)
            p = subprocess.run(
                [str(CLI), "--json", "paste", *args],
                cwd=self.base,
                env=env,
                stdin=subprocess.DEVNULL,
                text=True,
                capture_output=True,
                timeout=10,
                check=False,
            )
            self.assertEqual(bool(p.returncode), fail, p.stdout + p.stderr)
            p.stdout.encode("ascii")
            return json.loads(p.stdout)

        res = run_paste("printf 'hello café'", "--max-bytes", "64", "--max-chars", "20")
        self.assertEqual(res["text"], "hello café")
        run_paste("printf '1234567890'", "--max-bytes", "64", "--max-chars", "5", fail=True)
        run_paste("printf '0123456789abcdef'", "--max-bytes", "8", "--max-chars", "20", fail=True)
        run_paste("printf 'line1\\nline2'", "--max-bytes", "64", "--max-chars", "20", fail=True)
        run_paste("printf 'ok\\342\\200\\256bad'", "--max-bytes", "64", "--max-chars", "20", fail=True)
        run_paste("printf '\\377\\376'", "--max-bytes", "64", "--max-chars", "20", fail=True)
        run_paste("sleep 5", "--max-bytes", "64", "--max-chars", "20", fail=True)

        self.py("""
import common
cleaned = common.clean("ok\\u202ebad\\u0085end")
assert "\\u202e" not in cleaned and "\\u0085" not in cleaned
""")

    @unittest.skipUnless(QMLTESTRUNNER.is_file(), "qmltestrunner is needed for QML Field tests")
    def test_field_qml_paste_events_overlapping_requests_and_stale_invalidation(self):
        # Set up isolated QML test directory with deterministic stub Quickshell.Io + qs.Commons
        # importing the REAL components/Field.qml and components/Label.qml!
        qml_dir = self.base / "qml_test"
        qml_dir.mkdir()
        qs_commons = qml_dir / "qs/Commons"
        qs_commons.mkdir(parents=True)
        (qs_commons / "qmldir").write_text(
            "module qs.Commons\nsingleton Style 1.0 Style.qml\nsingleton Color 1.0 Color.qml\n"
        )
        (qs_commons / "Style.qml").write_text(
            "pragma Singleton\nimport QtQuick\nQtObject {\n"
            "  function space(n) { return n }\n"
            "  property var font: ({ family: 'sans', body: 13 })\n"
            "}\n"
        )
        (qs_commons / "Color.qml").write_text(
            "pragma Singleton\nimport QtQuick\nQtObject {\n"
            "  property var popups: ({ text: '#ffffff' })\n"
            "  property color accent: '#ffff00'\n"
            "}\n"
        )
        qs_ui = qml_dir / "qs/Ui"
        qs_ui.mkdir()
        (qs_ui / "qmldir").write_text("module qs.Ui\nPanelToolTip 1.0 PanelToolTip.qml\n")
        (qs_ui / "PanelToolTip.qml").write_text(
            "import QtQuick\nItem {\n  property string text\n  property real implicitContentWidth: 0\n"
            "  property real leftPadding: 0\n  property real rightPadding: 0\n}\n"
        )
        qs_io = qml_dir / "Quickshell/Io"
        qs_io.mkdir(parents=True)
        (qs_io / "qmldir").write_text(
            "module Quickshell.Io\nProcess 1.0 Process.qml\nSplitParser 1.0 SplitParser.qml\n"
            "singleton MockBus 1.0 MockBus.qml\n"
        )
        (qs_io / "MockBus.qml").write_text(
            "pragma Singleton\nimport QtQuick\nQtObject {\n"
            "  property var procs: []\n"
            "  function reset() { procs = [] }\n"
            "}\n"
        )
        (qs_io / "SplitParser.qml").write_text(
            "import QtQuick\nQtObject {\n"
            "  property string splitMarker: '\\n'\n"
            "  signal read(string data)\n"
            "}\n"
        )
        (qs_io / "Process.qml").write_text(
            "import QtQuick\nQtObject {\n"
            "  property var command: []\n"
            "  property bool running: false\n"
            "  property var stdout: null\n"
            "  signal exited(int exitCode, int exitStatus)\n"
            "  onRunningChanged: if (running) { MockBus.procs = MockBus.procs.concat([this]) }\n"
            "  function emitStdout(s) { if (stdout) stdout.read(s) }\n"
            "  function finish(code) { running = false; exited(code, 0) }\n"
            "}\n"
        )
        comp_link = qml_dir / "components"
        comp_link.symlink_to(ROOT / "components")
        (qml_dir / "Actions.js").symlink_to(ROOT / "Actions.js")

        (qml_dir / "tst_field.qml").write_text(
            "import QtQuick\n"
            "import QtTest\n"
            "import Quickshell.Io\n"
            "import 'components'\n"
            "Item {\n"
            "  width: 300; height: 160\n"
            "  property var fakeStrings: ({ t: function(k) { return 'TR:' + k } })\n"
            "  property bool enterHit: false\n"
            "  property bool downHit: false\n"
            "  property string checkpointAction: ''\n"
            "  property int checkpointFocus: -1\n"
            "  Field {\n"
            "    id: searchField\n"
            "    width: 240; height: 32\n"
            "    executable: '/fake/omasync'\n"
            "    strings: fakeStrings\n"
            "    maximumLength: 10\n"
            "    property int edits: 0\n"
            "    onTextEdited: edits += 1\n"
            "    Keys.onReturnPressed: event => { event.accepted = true; enterHit = true }\n"
            "    Keys.onDownPressed: event => { event.accepted = true; downHit = true }\n"
            "  }\n"
            "  Field {\n"
            "    id: messageField\n"
            "    y: 40; width: 240; height: 32\n"
            "    executable: '/fake/omasync'\n"
            "    strings: fakeStrings\n"
            "    maximumLength: 10\n"
            "    Keys.onPressed: event => {\n"
            "      if (event.accepted) return\n"
            "      if ((event.modifiers & Qt.ControlModifier) && [Qt.Key_Return, Qt.Key_Enter].includes(event.key)) {\n"
            "        event.accepted = true\n"
            "        checkpointAction = (event.modifiers & Qt.ShiftModifier) ? 'publish' : 'confirm'\n"
            "      } else if ([Qt.Key_Tab, Qt.Key_Backtab, Qt.Key_Return, Qt.Key_Enter].includes(event.key)) {\n"
            "        event.accepted = true\n"
            "        checkpointFocus = event.key === Qt.Key_Backtab ? 0 : 1\n"
            "      }\n"
            "    }\n"
            "  }\n"
            "  TestCase {\n"
            "    name: 'FieldPasteTests'\n"
            "    when: windowShown\n"
            "    function test_ctrl_v_selection_replacement_and_capacity() {\n"
            "      MockBus.reset()\n"
            "      searchField.text = 'abcdef'\n"
            "      searchField.forceActiveFocus()\n"
            "      searchField.select(2, 4)\n"
            "      keyClick(Qt.Key_V, Qt.ControlModifier)\n"
            "      compare(MockBus.procs.length, 1)\n"
            "      const p = MockBus.procs[0]\n"
            "      verify(p.command.indexOf('paste') >= 0)\n"
            "      verify(p.command.indexOf('--primary') < 0)\n"
            "      compare(p.command[p.command.length - 1], '6')\n"
            "      p.emitStdout(JSON.stringify({text: 'XY'}))\n"
            "      p.finish(0)\n"
            "      compare(searchField.text, 'abXYef')\n"
            "      // Capacity rejection when returned paste exceeds remaining capacity\n"
            "      MockBus.reset()\n"
            "      searchField.select(0, 0)\n"
            "      keyClick(Qt.Key_Insert, Qt.ShiftModifier)\n"
            "      compare(MockBus.procs.length, 1)\n"
            "      MockBus.procs[0].emitStdout(JSON.stringify({text: '12345'}))\n"
            "      MockBus.procs[0].finish(0)\n"
            "      compare(searchField.text, 'abXYef')\n"
            "      compare(searchField.pasteError, 'TR:pasteTooLong')\n"
            "    }\n"
            "    function test_clear_button() {\n"
            "      searchField.text = ''\n"
            "      searchField.edits = 0\n"
            "      messageField.forceActiveFocus()\n"
            "      // An empty field has no button, so the same spot only takes focus.\n"
            "      mouseClick(searchField, 230, 16)\n"
            "      compare(searchField.edits, 0)\n"
            "      messageField.forceActiveFocus()\n"
            "      searchField.text = 'abcdef'\n"
            "      searchField.pasteError = 'old'\n"
            "      mouseClick(searchField, 100, 16)\n"
            "      compare(searchField.text, 'abcdef')\n"
            "      messageField.forceActiveFocus()\n"
            "      mouseClick(searchField, 230, 16)\n"
            "      compare(searchField.text, '')\n"
            "      compare(searchField.edits, 1)\n"
            "      compare(searchField.pasteError, '')\n"
            "      verify(searchField.activeFocus)\n"
            "      searchField.undo()\n"
            "      compare(searchField.text, 'abcdef')\n"
            "      searchField.readOnly = true\n"
            "      mouseClick(searchField, 230, 16)\n"
            "      compare(searchField.text, 'abcdef')\n"
            "      searchField.readOnly = false\n"
            "    }\n"
            "    function test_overlapping_requests_and_nonzero_exit() {\n"
            "      MockBus.reset()\n"
            "      messageField.text = 'hi'\n"
            "      messageField.forceActiveFocus()\n"
            "      messageField.cursorPosition = 2\n"
            "      keyClick(Qt.Key_V, Qt.ControlModifier)\n"
            "      const p1 = MockBus.procs[0]\n"
            "      mouseClick(messageField, 10, 10, Qt.MiddleButton)\n"
            "      compare(MockBus.procs.length, 2)\n"
            "      const p2 = MockBus.procs[1]\n"
            "      verify(p2.command.indexOf('--primary') >= 0)\n"
            "      // p2 succeeds, then stale p1 exits late -> p1 must be ignored!\n"
            "      p2.emitStdout(JSON.stringify({text: '!'}))\n"
            "      p2.finish(0)\n"
            "      compare(messageField.text, 'hi!')\n"
            "      p1.emitStdout(JSON.stringify({text: 'STALE'}))\n"
            "      p1.finish(0)\n"
            "      compare(messageField.text, 'hi!')\n"
            "      // Nonzero exit code sets translated error\n"
            "      MockBus.reset()\n"
            "      keyClick(Qt.Key_V, Qt.ControlModifier)\n"
            "      MockBus.procs[0].finish(1)\n"
            "      compare(messageField.pasteError, 'TR:pasteRejected')\n"
            "    }\n"
            "    function test_stale_cursor_move_and_key_handler_coexistence() {\n"
            "      MockBus.reset()\n"
            "      enterHit = false; downHit = false; checkpointAction = ''; checkpointFocus = -1\n"
            "      searchField.text = 'abc'\n"
            "      searchField.forceActiveFocus()\n"
            "      searchField.cursorPosition = 3\n"
            "      keyClick(Qt.Key_V, Qt.ControlModifier)\n"
            "      const p = MockBus.procs[0]\n"
            "      searchField.cursorPosition = 1\n"
            "      p.emitStdout(JSON.stringify({text: 'Z'}))\n"
            "      p.finish(0)\n"
            "      compare(searchField.text, 'abc')\n"
            "      // Dashboard search field Return and Down handlers still fire alongside Field paste\n"
            "      keyClick(Qt.Key_Return)\n"
            "      verify(enterHit)\n"
            "      keyClick(Qt.Key_Down)\n"
            "      verify(downHit)\n"
            "      // CheckpointView message field Ctrl+Return, Ctrl+Shift+Return, and Tab handlers fire\n"
            "      messageField.forceActiveFocus()\n"
            "      keyClick(Qt.Key_Return, Qt.ControlModifier)\n"
            "      compare(checkpointAction, 'confirm')\n"
            "      keyClick(Qt.Key_Return, Qt.ControlModifier | Qt.ShiftModifier)\n"
            "      compare(checkpointAction, 'publish')\n"
            "      keyClick(Qt.Key_Tab)\n"
            "      compare(checkpointFocus, 1)\n"
            "      // Preedit / IME invalidation hook exists and unfocus discards in-flight paste\n"
            "      MockBus.reset()\n"
            "      messageField.text = 'ime'\n"
            "      messageField.forceActiveFocus()\n"
            "      messageField.cursorPosition = 3\n"
            "      keyClick(Qt.Key_V, Qt.ControlModifier)\n"
            "      const pIme = MockBus.procs[0]\n"
            "      searchField.forceActiveFocus()\n"
            "      pIme.emitStdout(JSON.stringify({text: 'X'}))\n"
            "      pIme.finish(0)\n"
            "      compare(messageField.text, 'ime')\n"
            "    }\n"
            "  }\n"
            "}\n"
        )
        p = subprocess.run(
            [str(QMLTESTRUNNER), "-input", str(qml_dir / "tst_field.qml"), "-import", str(qml_dir)],
            cwd=qml_dir,
            env=test_omasync.headless_qt_env(self.home),
            stdin=subprocess.DEVNULL,
            text=True,
            capture_output=True,
            timeout=20,
            check=False,
        )
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("0 failed, 0 skipped", p.stdout + p.stderr)
        self.assertIn("test_ctrl_v_selection_replacement_and_capacity", p.stdout + p.stderr)
        self.assertIn("test_overlapping_requests_and_nonzero_exit", p.stdout + p.stderr)
        self.assertIn("test_stale_cursor_move_and_key_handler_coexistence", p.stdout + p.stderr)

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


if __name__ == "__main__":
    unittest.main()

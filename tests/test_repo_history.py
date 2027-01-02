"""Checkpoint history, comparison, and per-checkpoint browsing through the CLI and repository API."""

import json
import os
import unittest
from pathlib import Path

from support.cli_module import load_cli_module
from support.paths import CLI, ROOT
from support.sandbox import DotfilesCase


class HistorySyncStateTests(DotfilesCase):
    """Each history row says whether the commit is local, unpushed, unpulled, synced, or detached."""

    def setUp(self):
        super().setUp()
        self.remote = self.setup_remote()
        self.peer = self.base / "peer"

    def repo_json(self, expression, repo=None):
        """Evaluate a Repo method call and return its JSON value."""
        return json.loads(
            self.py(
                "import json; from repository import Repo; "
                f"print(json.dumps(Repo({str(repo or self.repo)!r}).{expression}))"
            )
        )

    def states(self, *args):
        return [(r["id"], r["sync"]) for r in self.cli("history", *args)]

    def push_main(self):
        self.git("push", "-u", "origin", "main")

    def fetch_origin(self):
        self.git("fetch", "origin")

    def setup_peer(self):
        self.cmd("git", "clone", self.remote, self.peer)

    def peer_commit(self, rel_path, content, msg):
        target = self.peer / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)
        self.cmd("git", "-C", self.peer, "add", "--", rel_path)
        self.cmd("git", "-C", self.peer, "commit", "-m", msg)
        self.cmd("git", "-C", self.peer, "push", "origin", "main")
        return self.cmd("git", "-C", self.peer, "rev-parse", "HEAD").strip()

    def test_no_upstream_marks_all_local_commits_unpushed(self):
        self.write(".config/foo", "two\n")
        second = self.cli("checkpoint", "Second")["id"]
        self.assertEqual(self.states(), [(second, "unpushed"), (self.initial, "unpushed")])

    def test_local_only_repo_without_origin_marks_commits_local(self):
        self.git("remote", "remove", "origin")
        self.write(".config/foo", "two\n")
        second = self.cli("checkpoint", "Second")["id"]
        self.assertEqual(self.states(), [(second, "local"), (self.initial, "local")])

    def test_synced_and_ahead_states(self):
        self.push_main()
        self.assertEqual(self.states(), [(self.initial, "synced")])
        self.write(".config/foo", "two\n")
        second = self.cli("checkpoint", "Second")["id"]
        self.assertEqual(self.states(), [(second, "unpushed"), (self.initial, "synced")])

    def test_behind_and_compare_unpulled(self):
        self.push_main()
        self.setup_peer()
        remote_oid = self.peer_commit(".config/foo", "remote\n", "Remote edit")
        self.fetch_origin()
        self.assertEqual(self.states(), [(remote_oid, "unpulled"), (self.initial, "synced")])

        diff_text = self.cli("compare", remote_oid)
        self.assertIn("-one", diff_text)
        self.assertIn("+remote", diff_text)

        limited = self.repo_json("history(limit=1)")
        self.assertEqual([(r["id"], r["sync"]) for r in limited], [(remote_oid, "unpulled")])

    def test_diverged_and_single_file_filter(self):
        self.push_main()
        self.setup_peer()

        self.write(".config/foo", "local-foo\n")
        local_foo = self.cli("checkpoint", "Local foo")["id"]
        self.write(".config/other", "local-other\n")
        self.cli("add", ".config/other")
        local_other = self.cli("checkpoint", "Local other")["id"]

        remote_foo = self.peer_commit(".config/foo", "remote-foo\n", "Remote foo")
        remote_other = self.peer_commit(".config/bar", "remote-bar\n", "Remote bar")
        self.fetch_origin()

        self.assertEqual(
            dict(self.states()),
            {
                remote_foo: "unpulled",
                remote_other: "unpulled",
                local_foo: "unpushed",
                local_other: "unpushed",
                self.initial: "synced",
            },
        )
        # The single-file filter keeps only commits that touched the file, on either side.
        self.assertEqual(
            dict(self.states(".config/foo")),
            {remote_foo: "unpulled", local_foo: "unpushed", self.initial: "synced"},
        )

    def test_single_file_filter_excluding_incoming_commits(self):
        self.push_main()
        self.setup_peer()
        self.peer_commit(".config/unrelated", "other\n", "Unrelated remote edit")
        self.fetch_origin()
        self.assertEqual(self.states(".config/foo"), [(self.initial, "synced")])

    def test_history_preserves_git_order_with_skewed_author_dates(self):
        self.push_main()
        self.write(".config/foo", "child\n")
        self.git("add", ".config/foo")
        self.env["GIT_AUTHOR_DATE"] = "2000-01-01T00:00:00Z"
        self.git("commit", "-m", "Old author date")
        child_oid = self.git("rev-parse", "HEAD").strip()
        self.assertEqual(self.states(), [(child_oid, "unpushed"), (self.initial, "synced")])

        anc_diff = self.cli("compare", self.initial)
        self.assertIn("-one", anc_diff)
        self.assertIn("+child", anc_diff)

    def test_long_history_is_limited_and_long_subjects_are_shortened(self):
        tree = self.git("rev-parse", "HEAD^{tree}").strip()
        parent = self.initial
        for index in range(81):
            subject = "s" * 300 if index == 80 else f"Checkpoint {index}"
            parent = self.git("commit-tree", tree, "-p", parent, "-m", subject).strip()
        self.git("update-ref", "refs/heads/main", parent)
        rows = self.cli("history")
        self.assertEqual(len(rows), 80)
        self.assertEqual(rows[0]["id"], parent)
        self.assertEqual(rows[0]["name"], "s" * 220)
        self.assertEqual(rows[-1]["name"], "Checkpoint 1")

    def test_unborn_head_compare_diffs_from_empty_tree(self):
        # Set up a fresh remote and an unborn local repo with a fetched upstream tracking ref.
        remote = self.base / "unborn-origin"
        unborn = self.base / "unborn-repo"
        self.cmd("git", "init", "--bare", "-b", "main", remote)
        self.cmd("git", "clone", remote, self.peer)
        remote_oid = self.peer_commit("hello.txt", "hello\n", "Remote initial")
        self.cmd("git", "init", "--bare", "-b", "main", unborn)
        git = ("git", "--git-dir", unborn)
        self.cmd(*git, "remote", "add", "origin", remote)
        self.assertEqual(self.repo_json("history()", unborn), [])

        self.cmd(*git, "fetch", "origin", "+refs/heads/*:refs/remotes/origin/*")
        self.cmd(*git, "config", "branch.main.remote", "origin")
        self.cmd(*git, "config", "branch.main.merge", "refs/heads/main")
        rows = self.repo_json("history()", unborn)
        self.assertEqual([(r["id"], r["sync"]) for r in rows], [(remote_oid, "unpulled")])
        diff_text = self.repo_json(f"diff(None, {remote_oid!r})", unborn)
        self.assertIn("+hello", diff_text)
        self.assertNotIn("-hello", diff_text)

    def test_detached_head_marks_commits_detached_and_reattaches_cleanly(self):
        self.push_main()
        # Detached at a pushed commit: detached, not unpushed.
        self.git("update-ref", "--no-deref", "HEAD", self.initial)
        self.assertEqual(self.states(), [(self.initial, "detached")])

        # A commit made while detached, ahead of origin/main: both rows are detached.
        self.write(".config/foo", "detached-two\n")
        self.git("add", ".config/foo")
        self.git("commit", "-m", "Detached local commit")
        local_oid = self.git("rev-parse", "HEAD").strip()
        self.assertEqual(self.states(), [(local_oid, "detached"), (self.initial, "detached")])

        limited = self.repo_json("history('.config/foo', limit=1)")
        self.assertEqual([(r["id"], r["sync"]) for r in limited], [(local_oid, "detached")])

        diff_text = self.cli("compare", self.initial)
        self.assertIn("-one", diff_text)
        self.assertIn("+detached-two", diff_text)

        # Restoring an older, different commit needs a branch.
        failure = self.cli("restore", "--dry-run", self.initial, fail=True)["failure"]
        self.assertIn("Switch to a branch first.", failure)

        # Detached behind origin/main: no unpulled rows, and HEAD's commits are still detached.
        self.setup_peer()
        remote_oid = self.peer_commit(".config/foo", "remote-two\n", "Remote commit")
        self.fetch_origin()
        self.git("update-ref", "--no-deref", "HEAD", self.initial)
        self.assertEqual(self.states(), [(self.initial, "detached")])

        # Reattaching to main restores the normal incoming and synced states.
        self.git("symbolic-ref", "HEAD", "refs/heads/main")
        self.assertEqual(self.states(), [(remote_oid, "unpulled"), (self.initial, "synced")])

    def test_detached_head_without_origin_marks_commits_detached(self):
        self.git("remote", "remove", "origin")
        self.git("update-ref", "--no-deref", "HEAD", self.initial)
        self.assertEqual(self.states(), [(self.initial, "detached")])

    def test_sync_states_reach_the_panel_and_the_terminal(self):
        self.push_main()
        self.write(".config/foo", "two\n")
        self.cli("checkpoint", "Second")
        env = self.panel("history")
        self.assertEqual([r["sync"] for r in env["data"]], ["unpushed", "synced"])
        out = self.cmd(CLI, "history")
        self.assertIn("Second", out)
        self.assertIn("First", out)


class HistoryBrowseTests(DotfilesCase):
    """`omasync show` lists what a checkpoint changed, and never prints a protected file."""

    def git(self, *args, fail=False):
        return super().git(*args, fail=fail).strip()

    def commit(self, message, *paths):
        self.git("add", "-A", "--", *paths)
        self.git("commit", "-m", message)
        return self.git("rev-parse", "HEAD")

    def fail(self, *args):
        return self.cli(*args, fail=True)["failure"]

    def test_add_modify_delete_sorting_and_human_output(self):
        self.write(".config/old", "old\n")
        self.commit("Base", ".config/old")
        self.write(".config/foo", "two\n")
        self.write(".config/Zed/a", "z\n")
        self.write(".config/alpha/b", "b\n")
        (self.home / ".config/old").unlink()
        oid = self.commit("Mixed", ".config")
        self.assertEqual(
            self.cli("show", oid),
            [
                {"name": ".config/alpha/b", "code": "A "},
                {"name": ".config/Zed/a", "code": "A "},
                {"name": ".config/foo", "code": "M "},
                {"name": ".config/old", "code": "D "},
            ],
        )
        diff = self.cli("show", oid, ".config/foo")
        self.assertIn("--- a/.config/foo\n+++ b/.config/foo", diff)
        self.assertIn("-one\n+two", diff)
        self.assertNotIn("alpha", diff)
        self.assertIn("-old", self.cli("show", oid, ".config/old"))
        self.assertIn("M   .config/foo", self.cmd(CLI, "show", oid))
        self.assertIn("+two", self.cmd(CLI, "show", oid, ".config/foo"))

    def test_diff_is_against_parent_not_head(self):
        self.write(".config/foo", "two\n")
        second = self.commit("Second", ".config/foo")
        self.write(".config/foo", "three\n")
        self.commit("Third", ".config/foo")
        self.write(".config/foo", "uncommitted\n")
        diff = self.cli("show", second[:10], ".config/foo")
        self.assertIn("-one\n+two", diff)
        self.assertNotIn("three", diff)
        self.assertNotIn("uncommitted", diff)

    def test_root_commit_uses_empty_tree(self):
        self.assertEqual(self.cli("show", self.initial), [{"name": ".config/foo", "code": "A "}])
        self.assertIn("+one", self.cli("show", self.initial, ".config/foo"))

    def test_merge_uses_first_parent(self):
        self.git("checkout", "-b", "side")
        self.write(".config/side", "side\n")
        self.commit("Side", ".config/side")
        self.git("checkout", "main")
        self.write(".config/main", "main\n")
        self.commit("Main", ".config/main")
        self.git("merge", "--no-ff", "-m", "Merge side", "side")
        merge = self.git("rev-parse", "HEAD")
        self.assertEqual(self.cli("show", merge), [{"name": ".config/side", "code": "A "}])
        self.assertIn("+side", self.cli("show", merge, ".config/side"))

    def test_mode_type_and_empty_changes(self):
        os.chmod(self.home / ".config/foo", 0o755)
        mode = self.commit("Executable", ".config/foo")
        self.assertEqual(self.cli("show", mode), [{"name": ".config/foo", "code": "M "}])
        self.assertIn("new mode 100755", self.cli("show", mode, ".config/foo"))
        (self.home / ".config/foo").unlink()
        (self.home / ".config/foo").symlink_to("bar")
        typed = self.commit("Link", ".config/foo")
        self.assertEqual(self.cli("show", typed), [{"name": ".config/foo", "code": "T "}])
        self.assertIn("new file mode 120000", self.cli("show", typed, ".config/foo"))
        self.git("commit", "--allow-empty", "-m", "Empty")
        self.assertEqual(self.cli("show", self.git("rev-parse", "HEAD")), [])

    def test_renames_are_delete_and_add(self):
        (self.home / ".config/foo").rename(self.home / ".config/moved")
        oid = self.commit("Rename", ".config")
        self.assertEqual(
            self.cli("show", oid),
            [{"name": ".config/foo", "code": "D "}, {"name": ".config/moved", "code": "A "}],
        )

    def test_spaces_unicode_globs_and_leading_dash(self):
        names = [".config/two words", ".config/ünï–✓", ".config/[a]*", "-dash"]
        for name in names:
            self.write(name, f"in {name}\n")
        self.write(".config/a", "decoy\n")
        oid = self.commit("Names", *names, ".config/a")
        self.assertEqual({r["name"] for r in self.cli("show", oid)}, {*names, ".config/a"})
        for name in names:
            diff = self.panel("show", oid, "--", name)["data"]
            self.assertIn(f"+in {name}", diff)
            self.assertNotIn("decoy", diff)

    def test_sensitive_paths_are_listed_but_never_shown(self):
        self.write(".config/app/credentials.json", "invented-value\n")
        self.write(".config/app/plain", "plain\n")
        oid = self.commit("Protected", ".config/app")
        self.assertEqual(
            self.cli("show", oid),
            [
                {"name": ".config/app/credentials.json", "code": "A ", "protected": True},
                {"name": ".config/app/plain", "code": "A "},
            ],
        )
        self.assertIn(
            "Protected path: .config/app/credentials.json",
            self.fail("show", oid, ".config/app/credentials.json"),
        )
        self.assertIn("(protected)", self.cmd(CLI, "show", oid))
        # A folder is not a changed file, so it cannot reveal what it contains.
        self.assertIn("not changed in this checkpoint", self.fail("show", oid, ".config/app"))

    def test_file_replaced_by_folder_does_not_reveal_nested_files(self):
        (self.home / ".config/foo").unlink()
        self.write(".config/foo/secret.txt", "invented-value\n")
        self.write(".config/foo/plain", "nested\n")
        oid = self.commit("Folder", ".config/foo")
        self.assertIn({"name": ".config/foo", "code": "D "}, self.cli("show", oid))
        diff = self.cli("show", oid, ".config/foo")
        self.assertIn("-one", diff)
        self.assertNotIn("invented-value", diff)
        self.assertNotIn("nested", diff)

    def assert_protected_contents_hidden(self, *hidden):
        """Commit a folder that replaces .config/foo, then check every diff and every listing."""
        (self.home / ".config/foo").unlink()
        self.write(".config/foo/plain", "visible\n")
        for name in hidden:
            Path(os.fsdecode(os.fsencode(self.home / ".config/foo") + b"/" + name)).write_text(
                "invented-value\n"
            )
        self.git("add", "-A", "--", ".config/foo")
        diffs = [self.cli("diff"), self.cli("diff", ".config/foo")]
        self.cli("status")
        json.loads((self.home / ".local/state/omasync/status.json").read_text("utf-8"))
        # Every staging route refuses these names instead of guessing at them.
        before = self.git("rev-parse", "HEAD")
        self.cli("checkpoint", "No", "--staged", fail=True)
        self.assertEqual(self.git("rev-parse", "HEAD"), before)
        self.git("commit", "-m", "Folder")
        oid = self.git("rev-parse", "HEAD")
        for args in (("compare", self.initial), ("compare", self.initial, ".config/foo")):
            diffs += [self.cli(*args), self.panel(*args)["data"], self.cmd(CLI, *args)]
        for diff in diffs:
            self.assertIn("+visible", diff)
            self.assertNotIn("invented-value", diff)
        former = self.cli("show", oid, ".config/foo")
        self.assertIn("-one", former)
        self.assertNotIn("invented-value", former)
        rows = self.cli("show", oid)
        self.assertEqual(self.panel("show", oid)["data"], rows)
        self.assertEqual(len(rows), len(hidden) + 2)
        self.assertEqual(sum(bool(r.get("protected")) for r in rows), len(hidden))
        for row in rows:
            if row.get("protected"):
                self.cli("show", oid, "--", row["name"], fail=True)
        self.assertEqual(len(self.cli("tracked")), len(hidden) + 1)
        self.cmd(CLI, "show", oid)
        self.assertTrue(self.panel("file-page", "tracked", "0", "--", "", ".config/foo")["ok"])

    def test_invalid_utf8_names_keep_protected_contents_hidden(self):
        # Both names look the same once decoded with replacement characters.
        self.assert_protected_contents_hidden(b"secret-\xff.txt", b"secret-\xfe.txt")

    def test_newline_names_keep_protected_contents_hidden(self):
        self.assert_protected_contents_hidden(b"a\nsecrets.txt", b"a\nb.pem", b"b\nid_rsa")

    def test_bad_requests(self):
        self.write(".config/other", "x\n")
        oid = self.commit("Other", ".config/other")
        self.assertIn("Use a checkpoint hash.", self.fail("show", "HEAD"))
        self.assertIn("Use a checkpoint hash.", self.fail("show", "--", "--output=x"))
        self.fail("show", "0" * 40)
        self.assertIn("Expected a checkpoint hash", self.fail("show"))
        self.assertIn("Expected a checkpoint hash", self.fail("show", oid, "a", "b"))
        self.assertIn(
            "File not changed in this checkpoint: .config/foo", self.fail("show", oid, ".config/foo")
        )
        self.assertFalse(self.panel("show", oid, "--", ".config/foo", fail=True)["ok"])

    def test_replace_refs_and_external_diffs_are_ignored(self):
        self.write(".config/foo", "two\n")
        oid = self.commit("Second", ".config/foo")
        self.git("replace", oid, self.initial)
        self.git("config", "diff.external", "false")
        self.assertEqual(self.cli("show", oid), [{"name": ".config/foo", "code": "M "}])
        self.assertIn("+two", self.cli("show", oid, ".config/foo"))

    def test_panel_truncation(self):
        mod = load_cli_module()
        for group in (mod.READ, mod.TRUNCATE_PANEL_OPS, mod.PANEL_BUDGETS):
            self.assertIn("show", group)
        self.assertEqual(mod.PANEL_BUDGETS["show"], 256 * 1024)
        rows = [{"name": f".config/{'n' * 200}{i}", "code": "M "} for i in range(3000)]
        raw = mod.encode_panel_envelope(rows, "show")
        env = json.loads(raw)
        self.assertLess(len(raw), 256 * 1024)
        self.assertTrue(env["truncated"])
        self.assertGreater(env["omitted_bytes"], 0)
        self.assertEqual(env["data"], rows[: len(env["data"])])
        self.write(".config/big", "line of text\n" * 40000)
        oid = self.commit("Big", ".config/big")
        env = self.panel("show", oid, "--", ".config/big")
        self.assertTrue(env["truncated"])
        self.assertGreater(env["omitted_bytes"], 0)

    def test_bash_completion_and_usage(self):
        script = (
            f"source {ROOT / 'shell.bash'}; COMP_WORDS=(omasync sh); COMP_CWORD=1; "
            "_omasync_complete; printf '%s\\n' \"${COMPREPLY[@]}\""
        )
        self.assertIn("show", self.cmd("bash", "--norc", "-c", script).splitlines())
        self.assertIn("show HASH [file]", self.cmd(CLI, "help"))


if __name__ == "__main__":
    unittest.main()

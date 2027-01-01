"""Phase 3 Section 3.5 tests for history sync indicators and action routing."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "bin/omasync"


class Phase3HistoryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.home = self.base / "home"
        self.home.mkdir()
        self.repo = self.home / ".dotfiles"
        self.remote = self.base / "remote.git"
        self.peer_home = self.base / "peer"
        self.peer_home.mkdir()
        self.peer_repo = self.peer_home / ".dotfiles"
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
        self.cmd("git", "init", "--bare", "-b", "main", self.remote)
        self.cmd("git", "init", "--bare", "-b", "main", self.repo)
        self.cmd("git", "--git-dir", self.repo, "config", "--local", "user.name", "Test")
        self.cmd(
            "git", "--git-dir", self.repo, "config", "--local", "user.email", "test@example.invalid"
        )
        self.cmd("git", "--git-dir", self.repo, "remote", "add", "origin", self.remote)
        self.cmd(
            "git",
            "--git-dir",
            self.repo,
            "config",
            "remote.origin.fetch",
            "+refs/heads/*:refs/remotes/origin/*",
        )
        self.write(self.home, ".config/foo", "one\n")
        self.cli("add", ".config/foo")
        self.initial = self.cli("checkpoint", "First")["id"]

    def cmd(self, *cmd, env=None, fail=False):
        p = subprocess.run(
            cmd,
            check=False,
            cwd=self.base,
            env=env or self.env,
            stdin=subprocess.DEVNULL,
            text=True,
            capture_output=True,
            timeout=20,
        )
        self.assertEqual(bool(p.returncode), fail, p.stdout + p.stderr)
        return p.stdout

    def cli(self, *args, fail=False):
        return json.loads(self.cmd(CLI, "--json", *args, fail=fail))

    def py(self, code):
        return self.cmd(
            sys.executable, "-c", f"import sys;sys.path.insert(0,{str(ROOT / 'lib')!r});" + code
        )

    def write(self, root, path, data):
        f = root / path
        f.parent.mkdir(exist_ok=True, parents=True)
        f.write_text(data)
        return f

    def push_main(self):
        self.cmd(
            "git",
            "--git-dir",
            self.repo,
            "-c",
            "protocol.file.allow=always",
            "push",
            "-u",
            "origin",
            "main",
        )

    def fetch_origin(self):
        self.cmd(
            "git",
            "--git-dir",
            self.repo,
            "-c",
            "protocol.file.allow=always",
            "fetch",
            "origin",
        )

    def setup_peer(self):
        peer_env = {
            **self.env,
            "HOME": str(self.peer_home),
            "XDG_CONFIG_HOME": str(self.peer_home / ".config"),
        }
        self.cmd(
            "git",
            "-c",
            "protocol.file.allow=always",
            "clone",
            "--bare",
            self.remote,
            self.peer_repo,
            env=peer_env,
        )
        self.cmd(
            "git",
            "--git-dir",
            self.peer_repo,
            f"--work-tree={self.peer_home}",
            "checkout",
            "-f",
            "main",
            env=peer_env,
        )
        return peer_env

    def peer_commit(self, peer_env, rel_path, content, msg, timestamp=None):
        self.write(self.peer_home, rel_path, content)
        commit_env = dict(peer_env)
        if timestamp is not None:
            commit_env["GIT_AUTHOR_DATE"] = f"{timestamp} +0000"
            commit_env["GIT_COMMITTER_DATE"] = f"{timestamp} +0000"
        self.cmd(
            "git",
            "--git-dir",
            self.peer_repo,
            f"--work-tree={self.peer_home}",
            "add",
            "--",
            rel_path,
            env=commit_env,
        )
        self.cmd(
            "git",
            "--git-dir",
            self.peer_repo,
            f"--work-tree={self.peer_home}",
            "commit",
            "-m",
            msg,
            env=commit_env,
        )
        oid = self.cmd("git", "--git-dir", self.peer_repo, "rev-parse", "HEAD", env=commit_env).strip()
        self.cmd(
            "git",
            "--git-dir",
            self.peer_repo,
            "-c",
            "protocol.file.allow=always",
            "push",
            "origin",
            "main",
            env=commit_env,
        )
        return oid

    def test_no_upstream_marks_all_local_commits_unpushed(self):
        self.write(self.home, ".config/foo", "two\n")
        second = self.cli("checkpoint", "Second")["id"]
        rows = self.cli("history")
        self.assertEqual(
            [(r["id"], r["sync"]) for r in rows], [(second, "unpushed"), (self.initial, "unpushed")]
        )

    def test_local_only_repo_without_origin_marks_commits_local(self):
        self.cmd("git", "--git-dir", self.repo, "remote", "remove", "origin")
        self.write(self.home, ".config/foo", "two\n")
        second = self.cli("checkpoint", "Second")["id"]
        rows = self.cli("history")
        self.assertEqual(
            [(r["id"], r["sync"]) for r in rows], [(second, "local"), (self.initial, "local")]
        )

    def test_synced_and_ahead_states(self):
        self.push_main()
        rows = self.cli("history")
        self.assertEqual([(r["id"], r["sync"]) for r in rows], [(self.initial, "synced")])

        self.write(self.home, ".config/foo", "two\n")
        second = self.cli("checkpoint", "Second")["id"]
        rows = self.cli("history")
        self.assertEqual(
            [(r["id"], r["sync"]) for r in rows],
            [(second, "unpushed"), (self.initial, "synced")],
        )

    def test_behind_and_compare_unpulled(self):
        self.push_main()
        peer_env = self.setup_peer()
        remote_oid = self.peer_commit(peer_env, ".config/foo", "remote\n", "Remote edit")
        self.fetch_origin()

        rows = self.cli("history")
        self.assertEqual(
            [(r["id"], r["sync"]) for r in rows],
            [(remote_oid, "unpulled"), (self.initial, "synced")],
        )

        diff_text = self.py(
            f"from repository import Repo; print(Repo({str(self.repo)!r}).diff(None, {remote_oid!r}))"
        )
        self.assertIn("-one", diff_text)
        self.assertIn("+remote", diff_text)

        limited = json.loads(
            self.py(
                f"import json; from repository import Repo; "
                f"print(json.dumps(Repo({str(self.repo)!r}).history(limit=1)))"
            )
        )
        self.assertEqual([(r["id"], r["sync"]) for r in limited], [(remote_oid, "unpulled")])

    def test_diverged_and_single_file_filter(self):
        self.push_main()
        peer_env = self.setup_peer()

        self.write(self.home, ".config/foo", "local-foo\n")
        local_foo = self.cli("checkpoint", "Local foo")["id"]
        self.write(self.home, ".config/other", "local-other\n")
        self.cli("add", ".config/other")
        local_other = self.cli("checkpoint", "Local other")["id"]

        remote_foo = self.peer_commit(peer_env, ".config/foo", "remote-foo\n", "Remote foo")
        remote_other = self.peer_commit(peer_env, ".config/bar", "remote-bar\n", "Remote bar")
        self.fetch_origin()

        all_rows = self.cli("history")
        by_id = {r["id"]: r["sync"] for r in all_rows}
        self.assertEqual(by_id[remote_foo], "unpulled")
        self.assertEqual(by_id[remote_other], "unpulled")
        self.assertEqual(by_id[local_foo], "unpushed")
        self.assertEqual(by_id[local_other], "unpushed")
        self.assertEqual(by_id[self.initial], "synced")

        foo_rows = json.loads(
            self.py(
                "import json; from repository import Repo; "
                f"print(json.dumps(Repo({str(self.repo)!r}).history('.config/foo')))"
            )
        )
        self.assertEqual(
            {r["id"]: r["sync"] for r in foo_rows},
            {
                remote_foo: "unpulled",
                local_foo: "unpushed",
                self.initial: "synced",
            },
        )
        self.assertNotIn(local_other, {r["id"] for r in foo_rows})
        self.assertNotIn(remote_other, {r["id"] for r in foo_rows})

    def test_ui_files_i18n_and_action_routing(self):
        en = json.loads((ROOT / "i18n/en.json").read_text())
        for key in (
            "history.unpushed",
            "history.unpulled",
            "history.local",
            "history.detached",
            "history.unpushedShort",
            "history.unpulledShort",
            "history.localShort",
            "history.detachedShort",
        ):
            self.assertIn(key, en)
            self.assertTrue(en[key])

        history_qml = (ROOT / "views/HistoryView.qml").read_text()
        self.assertIn('import "../components/Safe.js" as Safe', history_qml)
        self.assertIn("Safe.tipText(", history_qml)
        self.assertIn('text: "󰜘"', history_qml)
        self.assertNotIn(r"\u{F0167}", history_qml)
        self.assertNotIn(r"\u{F0162}", history_qml)
        self.assertIn("row.panel.warning", history_qml)
        self.assertIn("row.panel.accent", history_qml)
        self.assertIn("row.panel.ink", history_qml)
        self.assertIn("isLocal", history_qml)
        self.assertIn("isDetached", history_qml)
        self.assertIn("showSyncLabel", history_qml)
        self.assertIn("history.unpushedShort", history_qml)
        self.assertIn("history.unpulledShort", history_qml)
        self.assertIn("history.localShort", history_qml)
        self.assertIn("history.detachedShort", history_qml)
        self.assertIn("history.local", history_qml)
        self.assertIn("history.detached", history_qml)

        dashboard_qml = (ROOT / "Dashboard.qml").read_text()
        self.assertIn(
            'if (item.id && item.sync === "detached") return ["back","compare"]',
            dashboard_qml,
        )
        self.assertIn(
            'if (item.id) return item.sync === "unpulled" ? ["back","compare","pull"] : ["back","compare","restore"]',
            dashboard_qml,
        )
        self.assertIn("if (tabIdx === 1 || tabIdx === 2) return AppGroups.rowKey(r)", dashboard_qml)
        self.assertIn('if (tabIdx === 3) return r.id ? "commit:" + String(r.id) : ""', dashboard_qml)

    def test_history_preserves_git_order_with_skewed_author_dates(self):
        self.push_main()
        self.write(self.home, ".config/foo", "child\n")
        self.cmd("git", "--git-dir", self.repo, "--work-tree", self.home, "add", ".config/foo")
        env = dict(os.environ, GIT_AUTHOR_DATE="2000-01-01T00:00:00Z")
        subprocess.run(
            [
                "git",
                "--git-dir",
                str(self.repo),
                "--work-tree",
                str(self.home),
                "commit",
                "-m",
                "Old author date",
            ],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        child_oid = self.cmd("git", "--git-dir", self.repo, "rev-parse", "HEAD").strip()
        rows = self.cli("history")
        self.assertEqual(rows[0]["id"], child_oid)
        self.assertEqual(rows[0]["sync"], "unpushed")
        self.assertEqual(rows[1]["id"], self.initial)
        self.assertEqual(rows[1]["sync"], "synced")

        anc_diff = self.py(
            f"from repository import Repo; print(Repo({str(self.repo)!r}).diff(None, {self.initial!r}))"
        )
        self.assertIn("-one", anc_diff)
        self.assertIn("+child", anc_diff)

    def test_single_file_filter_excluding_incoming_commits(self):
        self.push_main()
        peer_env = self.setup_peer()
        self.peer_commit(peer_env, ".config/unrelated", "other\n", "Unrelated remote edit")
        self.fetch_origin()
        foo_rows = json.loads(
            self.py(
                f"import json; from repository import Repo; "
                f"print(json.dumps(Repo({str(self.repo)!r}).history('.config/foo')))"
            )
        )
        self.assertEqual([(r["id"], r["sync"]) for r in foo_rows], [(self.initial, "synced")])

    def test_unborn_head_compare_diffs_from_empty_tree(self):
        # Set up a fresh remote and unborn local repo with fetched upstream tracking ref.
        remote = self.base / "unborn-origin"
        other = self.base / "unborn-peer"
        unborn = self.base / "unborn-repo"
        self.cmd("git", "init", "--bare", "-b", "main", remote)
        self.cmd("git", "clone", remote, other)
        (other / "hello.txt").write_text("hello\n")
        self.cmd("git", "-C", other, "add", "hello.txt")
        self.cmd("git", "-C", other, "commit", "-m", "Remote initial")
        self.cmd("git", "-C", other, "push", "-u", "origin", "main")
        remote_oid = self.cmd("git", "-C", other, "rev-parse", "HEAD").strip()
        self.cmd("git", "init", "--bare", "-b", "main", unborn)
        self.cmd("git", "--git-dir", unborn, "remote", "add", "origin", remote)
        empty_rows = json.loads(
            self.py(
                f"import json; from repository import Repo; print(json.dumps(Repo({str(unborn)!r}).history()))"
            )
        )
        self.assertEqual(empty_rows, [])
        self.cmd("git", "--git-dir", unborn, "fetch", "origin", "+refs/heads/*:refs/remotes/origin/*")
        self.cmd("git", "--git-dir", unborn, "config", "branch.main.remote", "origin")
        self.cmd("git", "--git-dir", unborn, "config", "branch.main.merge", "refs/heads/main")
        unborn_rows = json.loads(
            self.py(
                f"import json; from repository import Repo; print(json.dumps(Repo({str(unborn)!r}).history()))"
            )
        )
        self.assertEqual([(r["id"], r["sync"]) for r in unborn_rows], [(remote_oid, "unpulled")])
        diff_text = self.py(
            f"from repository import Repo; print(Repo({str(unborn)!r}).diff(None, {remote_oid!r}))"
        )
        self.assertIn("+hello", diff_text)
        self.assertNotIn("-hello", diff_text)

    def test_detached_head_marks_commits_detached_and_reattaches_cleanly(self):
        self.push_main()
        # Detach at pushed commit: detached (not unpushed)
        self.cmd("git", "--git-dir", self.repo, "update-ref", "--no-deref", "HEAD", self.initial)
        rows = self.cli("history")
        self.assertEqual([(r["id"], r["sync"]) for r in rows], [(self.initial, "detached")])

        # Local commit while detached (ahead of origin/main): both detached
        self.write(self.home, ".config/foo", "detached-two\n")
        self.cmd("git", "--git-dir", self.repo, "--work-tree", self.home, "add", ".config/foo")
        self.cmd(
            "git",
            "--git-dir",
            self.repo,
            "--work-tree",
            self.home,
            "commit",
            "-m",
            "Detached local commit",
        )
        local_oid = self.cmd("git", "--git-dir", self.repo, "rev-parse", "HEAD").strip()
        rows = self.cli("history")
        self.assertEqual(
            [(r["id"], r["sync"]) for r in rows],
            [(local_oid, "detached"), (self.initial, "detached")],
        )

        # File filter and limit=1 while detached
        limited = json.loads(
            self.py(
                f"import json; from repository import Repo; "
                f"print(json.dumps(Repo({str(self.repo)!r}).history('.config/foo', limit=1)))"
            )
        )
        self.assertEqual([(r["id"], r["sync"]) for r in limited], [(local_oid, "detached")])

        # Compare works on detached HEAD against older commit
        diff_text = self.py(
            f"from repository import Repo; print(Repo({str(self.repo)!r}).diff(None, {self.initial!r}))"
        )
        self.assertIn("-one", diff_text)
        self.assertIn("+detached-two", diff_text)

        # Restore rejects detached HEAD on an older, different commit
        with self.assertRaisesRegex(Exception, "Switch to a branch first."):
            self.cli("restore", "--dry-run", self.initial)

        # Detached behind origin/main: no unpulled rows, HEAD commits still detached
        peer_env = self.setup_peer()
        self.peer_commit(peer_env, ".config/foo", "remote-two\n", "Remote commit")
        self.fetch_origin()
        self.cmd("git", "--git-dir", self.repo, "update-ref", "--no-deref", "HEAD", self.initial)
        behind_rows = self.cli("history")
        self.assertEqual([(r["id"], r["sync"]) for r in behind_rows], [(self.initial, "detached")])

        # Reattaching to main restores normal incoming + synced classifications
        self.cmd("git", "--git-dir", self.repo, "symbolic-ref", "HEAD", "refs/heads/main")
        reattached = self.cli("history")
        self.assertEqual([r["sync"] for r in reattached], ["unpulled", "synced"])

    def test_detached_head_without_origin_marks_commits_detached(self):
        self.cmd("git", "--git-dir", self.repo, "remote", "remove", "origin")
        self.cmd("git", "--git-dir", self.repo, "update-ref", "--no-deref", "HEAD", self.initial)
        rows = self.cli("history")
        self.assertEqual([(r["id"], r["sync"]) for r in rows], [(self.initial, "detached")])


if __name__ == "__main__":
    unittest.main()

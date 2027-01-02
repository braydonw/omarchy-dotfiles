"""Browsing, ignoring, tracking, and comparing files in the dotfiles repository."""

import json
import os
import subprocess
import unittest
from pathlib import Path

from support.paths import CLI
from support.sandbox import DotfilesCase


class FileActionTests(DotfilesCase):
    def test_file_operations(self):
        key = ".config/a [x] & spaces"
        f = self.write(key, "x")
        self.cli("add", key)
        self.cli("unstage", key)
        self.cli("ignore", key)
        row = next(r for r in self.cli("ignored") if r["name"] == key)
        self.assertIn(".gitignore:", row["rule"])
        self.cli("unignore", key)
        self.cli("stage", key)
        self.cli("commit", "--staged")
        self.cli("untrack", key)
        self.assertTrue(f.exists())
        self.assertEqual(self.cli("status")["files"][0]["code"], "D ")

    def test_protected(self):
        for path in (
            ".secrets.env",
            ".ssh/id_rsa",
            ".config/gh/hosts.yml",
            ".config/Bitwarden CLI/data.json",
            ".config/mise/conf.d/omasync-bitwarden.toml",
            ".config/mise/conf.d/dotfiles-bitwarden.toml",
            ".config/omasync/local.toml",
            ".config/dotfiles/local.toml",
            ".local/state/omasync/tasks.json",
            ".local/state/dotfiles/tasks.json",
        ):
            self.write(path, "# private")
            self.cli("add", path, fail=True)
        for path in ("../outside", ".config", "/etc/passwd", "."):
            self.cli("add", path, fail=True)
        for path in (".dotfiles", ".dotfiles/config", ".dotfiles/subfolder/example"):
            failure = self.cli("add", path, fail=True)["failure"]
            self.assertIn("Git metadata", failure)
        (self.home / "outside").symlink_to(self.base)
        self.cli("add", "outside/test", fail=True)
        self.write("oops", "-----BEGIN OPENSSH PRIVATE KEY-----")
        self.cli("add", "oops", fail=True)
        self.assertEqual(self.cli("status")["files"], [])

    def test_staging_a_deleted_new_file_removes_it_from_the_index(self):
        self.write(".config/ephemeral", "temp\n")
        self.cli("add", ".config/ephemeral")
        (self.home / ".config/ephemeral").unlink()
        codes = {r["name"]: r["code"] for r in self.cli("status")["files"]}
        self.assertEqual(codes.get(".config/ephemeral"), "AD")
        self.cli("stage", ".config/ephemeral")
        self.assertEqual(self.cli("status")["files"], [])

    def test_staged_descendant_blocks_staging_the_replacement_file(self):
        self.write(".config/pre1/child", "staged-child\n")
        self.cli("add", ".config/pre1/child")
        (self.home / ".config/pre1/child").unlink()
        (self.home / ".config/pre1").rmdir()
        self.write(".config/pre1", "replacement-file\n")
        err_a = self.cli("stage", ".config/pre1", fail=True)["failure"]
        self.assertIn("conflicting staged path", err_a.lower())
        self.assertEqual(self.git("show", ":.config/pre1/child").strip(), "staged-child")

    def test_staged_ancestor_blocks_staging_the_replacement_folder(self):
        self.write(".config/pre2", "staged-ancestor\n")
        self.cli("add", ".config/pre2")
        (self.home / ".config/pre2").unlink()
        self.write(".config/pre2/child", "replacement-child\n")
        err_b = self.cli("stage", ".config/pre2/child", fail=True)["failure"]
        self.assertIn("conflicting staged path", err_b.lower())
        self.assertEqual(self.git("show", ":.config/pre2").strip(), "staged-ancestor")

    def test_discard_rejects_a_changed_review(self):
        self.write(".config/foo", "v5\n")
        self.cli("checkpoint", "Fifth")
        self.write(".config/foo", "edited\n")
        disc_prev = self.cli("discard", ".config/foo", "--dry-run")
        self.write(".config/foo", "v8\n")
        self.cli(
            "discard", "--yes", "--expect-review", disc_prev["review_token"], ".config/foo", fail=True
        )
        disc_prev2 = self.cli("discard", ".config/foo", "--dry-run")
        self.cli("discard", "--yes", "--expect-review", disc_prev2["review_token"], ".config/foo")
        self.assertEqual((self.home / ".config/foo").read_text(), "v5\n")

    def test_discard_preview_changes_nothing(self):
        self.write(".config/foo", "edited\n")
        preview = self.cli("discard", ".config/foo", "--dry-run")
        self.assertEqual((preview["action"], preview["files"]), ("discard", [".config/foo"]))
        self.assertEqual((self.home / ".config/foo").read_text(), "edited\n")
        self.assertEqual(self.cli("status")["files"], [{"name": ".config/foo", "code": " M"}])

    def test_discard_needs_a_committed_version(self):
        self.write(".config/new", "new\n")
        self.cli("add", ".config/new")
        failure = self.cli("discard", "--yes", ".config/new", fail=True)["failure"]
        self.assertIn("Use Unstage for newly tracked files.", failure)
        self.assertEqual((self.home / ".config/new").read_text(), "new\n")

    def test_file_actions_reject_folders_and_symlinked_parents(self):
        self.write(".config/app/one", "1\n")
        (self.home / ".linked").symlink_to(".config", target_is_directory=True)
        for action in ("add", "stage", "unstage", "untrack"):
            with self.subTest(action=action):
                failure = self.cli(action, ".config/app", fail=True)["failure"]
                self.assertIn("Select individual files", failure)
        self.assertIn("Symlinked parent", self.cli("add", ".linked/foo", fail=True)["failure"])

    def test_symlink_is_tracked_as_a_link(self):
        (self.home / ".config/link").symlink_to("foo")
        self.cli("add", ".config/link")
        self.assertTrue(self.git("ls-files", "--stage", ".config/link").startswith("120000 "))
        self.assertEqual(self.git("show", ":.config/link"), "foo")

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


class IgnoreTests(DotfilesCase):
    def test_gitignore_tree_sorting_and_custom_comments(self):
        self.write(".config/tool/keep.toml", "k")
        self.write(".config/tool/skip.toml", "s")
        self.write(".z-file", "z")
        self.write(".a-folder/item", "a")
        self.write(
            ".gitignore",
            "*.log\ntmp/\n/Work/\n/Desktop/\n/.z-file\n"
            "/.agents/skills/superwhisper\n/.agents/skills/omarchy-*\n"
            "/.agents/skills/omarchy\n/.agents/skills/omasync\n"
            "!/.config/tool/keep.toml\n/.config/tool/*\n/.a-folder/\n",
        )
        self.write(".config/demo.conf", "d")
        self.cli("ignore", ".config/demo.conf")
        text = (self.home / ".gitignore").read_text()
        self.assertEqual(
            text,
            "# Global\n"
            "tmp/\n"
            "*.log\n"
            "\n"
            "# Home\n"
            "/Desktop/\n"
            "/Work/\n"
            "\n"
            "# Dotfiles\n"
            "/.a-folder/\n"
            "/.agents/skills/omarchy\n"
            "/.agents/skills/omarchy-*\n"
            "/.agents/skills/omasync\n"
            "/.agents/skills/superwhisper\n"
            "/.config/tool/*\n"
            "!/.config/tool/keep.toml\n"
            "/.config/demo.conf\n"
            "/.z-file\n",
        )
        # Negation still wins after sorting.
        self.assertIn(".config/tool/keep.toml", [r["name"] for r in self.cli("untracked")])
        self.assertIn(".config/tool/skip.toml", [r["name"] for r in self.cli("ignored")])
        # Custom comments are preserved without rewriting manual sections.
        custom = "# My custom notes\n/.z-file\n"
        self.write(".gitignore", custom)
        self.write(".extra", "e")
        self.cli("ignore", ".extra")
        self.assertIn("# My custom notes\n", (self.home / ".gitignore").read_text())

    def test_prepare_cleans_default_exclude_boilerplate(self):
        exclude = self.repo / "info/exclude"
        exclude.write_text(
            "# git ls-files --others --exclude-from=.git/info/exclude\n"
            "# Lines that start with '#' are comments.\n"
            "# For a project mostly in C, the following would be a good set of\n"
            "# *.[oa]\n"
            "/.custom-local\n"
        )
        self.py("import repository; repository.Repo().prepare()")
        text = exclude.read_text()
        self.assertNotIn("mostly in C", text)
        self.assertIn("git ls-files --others --exclude-from=.git/info/exclude", text)
        self.assertIn("/.custom-local", text)
        self.assertIn("/.config/omasync/local.toml", text)

    def test_nested_unignore_keeps_siblings_ignored(self):
        self.write(".gitignore", "/.config/cache/\n")
        key = ".config/cache/one/sample [x]"
        for path in [key, ".config/cache/one/other", ".config/cache/two/file"]:
            self.write(path, "demo")
        self.cli("unignore", key)
        self.assertIn(key, [r["name"] for r in self.cli("untracked")])
        self.assertEqual(
            {r["name"] for r in self.cli("ignored")},
            {".config/cache/one/other", ".config/cache/two/file"},
        )
        self.cli("ignore", key)
        self.assertEqual(len(self.cli("ignored")), 3)
        self.cli("unignore", ".config/omasync/local.toml", fail=True)

    def test_untrack_ignore_and_rollback(self):
        self.cli("untrack-ignore", ".config/foo", "missing", fail=True)
        self.assertFalse((self.home / ".gitignore").exists())
        self.assertEqual(len(self.cli("tracked")), 1)
        self.cli("untrack-ignore", ".config/foo")
        self.assertEqual((self.home / ".config/foo").read_text(), "one\n")
        self.assertEqual(self.cli("tracked"), [])
        self.assertEqual(self.cli("ignored")[0]["name"], ".config/foo")

    def test_ignoring_a_folder_refuses_unsupported_tracked_names(self):
        self.write(".gitignore", "")
        for name in (b"caf\xe9", b"a\n!b"):
            path = Path(os.fsdecode(os.fsencode(self.home / ".config/app") + b"/" + name))
            path.parent.mkdir(exist_ok=True)
            path.write_text("x\n")
            self.git("add", "--", ".config/app")
            for flags in (("--dry-run",), ()):
                with self.subTest(name=name, flags=flags):
                    self.assertIn(
                        "unsupported name",
                        self.cli(*flags, "ignore", ".config/app", fail=True)["failure"],
                    )
                    self.assertEqual((self.home / ".gitignore").read_text(), "")
            self.git("rm", "-rq", "--cached", "--", ".config/app")
            path.unlink()

    def test_folder_ignore_review_covers_tracked_files_inside(self):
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

    def test_ignore_and_unignore_reject_a_changed_review(self):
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

    def test_untrack_and_untrack_ignore_reject_a_changed_review(self):
        self.write(".config/untracked.txt", "u\n")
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

    def test_untrack_ignore_refuses_a_partially_staged_file(self):
        self.write(".gitignore", "/.existing\n")
        # untrack-ignore preserves Git's rm --cached safety check on AM partially staged files.
        self.write(".config/partial", "v1-staged\n")
        self.cli("add", ".config/partial")
        self.write(".config/partial", "v2-worktree\n")
        err_am = self.cli("untrack-ignore", ".config/partial", "--yes", fail=True)["failure"]
        self.assertTrue(err_am)
        self.assertEqual(self.git("show", ":.config/partial").strip(), "v1-staged")
        self.assertEqual((self.home / ".gitignore").read_text(), "/.existing\n")

    def test_anchored_double_star_rules_sort_before_named_folders(self):
        self.write(
            ".gitignore",
            "/.config/zed/state\n!/.config/**/keep.log\n/.config/app/cache\n"
            "/.config/**/*.log\n/.config/app/*\n",
        )
        self.write(".config/tool/deep/keep.log", "keep\n")
        self.write(".config/tool/deep/drop.log", "drop\n")
        self.write(".config/extra", "extra\n")
        self.cli("ignore", ".config/extra")
        self.assertEqual(
            (self.home / ".gitignore").read_text(),
            "# Dotfiles\n"
            "/.config/**/*.log\n"
            "!/.config/**/keep.log\n"
            "/.config/app/*\n"
            "/.config/app/cache\n"
            "/.config/zed/state\n"
            "/.config/extra\n",
        )
        untracked = [r["name"] for r in self.cli("untracked")]
        self.assertIn(".config/tool/deep/keep.log", untracked)
        self.assertNotIn(".config/tool/deep/drop.log", untracked)

    def test_unignoring_a_path_that_is_not_ignored_changes_nothing(self):
        rules = "# Dotfiles\n/.config/other\n"
        self.write(".gitignore", rules)
        self.write(".config/plain", "plain\n")
        self.cli("unignore", ".config/plain", ".config/foo")
        self.assertEqual((self.home / ".gitignore").read_text(), rules)
        self.assertEqual(len(self.cli("tracked")), 1)

    def test_untracking_an_untracked_path_is_refused(self):
        rules = "# Dotfiles\n/.config/other\n"
        self.write(".gitignore", rules)
        self.write(".config/plain", "plain\n")
        for action in ("untrack", "untrack-ignore"):
            with self.subTest(action=action):
                failure = self.cli(action, ".config/foo", ".config/plain", fail=True)["failure"]
                self.assertIn("Path is not tracked in Git: .config/plain", failure)
                self.assertEqual([r["name"] for r in self.cli("tracked")], [".config/foo"])
                self.assertEqual((self.home / ".gitignore").read_text(), rules)

    def test_paths_that_cannot_be_ignored(self):
        self.write(".config/app/one", "1\n")
        for path, reason in (
            (".config", "Ignore specific folders inside .config instead."),
            (".config/foo", "Untrack the file before ignoring it."),
            (".gitignore", "Review .gitignore manually."),
        ):
            with self.subTest(path=path):
                self.assertIn(reason, self.cli("ignore", path, fail=True)["failure"])
                self.assertFalse((self.home / ".gitignore").exists())
        # A linked .gitignore is never followed or replaced.
        shared = self.write("shared-ignore", "/.other\n")
        (self.home / ".gitignore").symlink_to("shared-ignore")
        failure = self.cli("ignore", ".config/app", fail=True)["failure"]
        self.assertIn("Review .gitignore manually.", failure)
        self.assertEqual(shared.read_text(), "/.other\n")

    def test_higher_precedence_rule_rolls_back_the_gitignore(self):
        rules = "# Dotfiles\n/.config/other\n"
        self.write(".config/app/.gitignore", "!kept\n")
        self.write(".config/app/kept", "kept\n")
        self.write(".gitignore", rules)
        failure = self.cli("ignore", ".config/app/kept", fail=True)["failure"]
        self.assertIn("Another ignore rule takes precedence", failure)
        self.assertEqual((self.home / ".gitignore").read_text(), rules)


class BrowseTests(DotfilesCase):
    def test_flat_views_and_search_across_pages(self):
        self.write(".gitignore", "/.outside/cache/\n/.outside/private.txt\n")
        (self.home / ".config/empty").mkdir()
        self.write(".config/app/nested/file", "example")
        self.write(".outside/nested/file", "inside a hidden folder")
        self.write(".local/share/example", "inside a previously unscanned folder")
        self.write(".sample [config]/file", "literal folder name")
        self.write(".outside/private.txt", "ignored file")
        self.write("Documents/file", "outside the discovery roots")
        (self.home / ".shortcut").symlink_to("Documents", target_is_directory=True)
        for n in range(252):
            self.write(f".outside/cache/file-{n:03}", "demo")
        files = [row["name"] for row in self.cli("untracked")]
        self.assertEqual(
            set(files),
            {
                ".config/app/nested/file",
                ".gitignore",
                ".local/share/example",
                ".outside/nested/file",
                ".sample [config]/file",
                ".shortcut",
            },
        )
        top = self.cli("file-page", "ignored", "0", "--", "")
        self.assertFalse(top["more"])
        self.assertEqual([row["name"] for row in top["rows"]], [".outside/"])
        self.assertTrue(top["rows"][0]["folder"])
        self.assertTrue(top["rows"][0]["partial"])
        outside = self.cli("file-page", "ignored", "0", "--", "", ".outside")
        self.assertEqual(
            [row["name"] for row in outside["rows"]],
            [".outside/cache/", ".outside/private.txt"],
        )
        self.assertTrue(outside["rows"][0]["folder"])
        self.assertFalse(outside["rows"][0]["partial"])
        self.assertFalse(outside["rows"][1]["folder"])
        first = self.cli("file-page", "ignored", "0", "--", "", ".outside/cache")
        self.assertTrue(first["more"])
        self.assertEqual(len(first["rows"]), 250)
        self.assertFalse(first["folder"]["partial"])
        last = self.cli("file-page", "ignored", "250", "--", "", ".outside/cache")
        self.assertFalse(last["more"])
        self.assertEqual(len(last["rows"]), 2)
        self.assertEqual(last["rows"][-1]["name"], ".outside/cache/file-251")
        self.assertEqual(
            [row["name"] for row in self.cli("file-page", "ignored", "0", "--", "FILE-251")["rows"]],
            [".outside/cache/file-251"],
        )

    def test_folders_first_sorting_across_views(self):
        self.write(".z-root", "root file")
        self.write(".a-root", "root file")
        self.write(".config/zeta.conf", "file in config")
        self.write(".config/Alpha/item.conf", "nested file")
        self.write(".config/beta/item.conf", "nested file")
        self.cli("add", ".z-root", ".a-root", ".config/zeta.conf", ".config/Alpha/item.conf")
        self.assertEqual(
            [r["name"] for r in self.cli("status")["files"]],
            [".config/Alpha/item.conf", ".config/zeta.conf", ".a-root", ".z-root"],
        )
        self.cli("checkpoint", "Add sample tree")
        self.assertEqual(
            [r["name"] for r in self.cli("tracked")],
            [".config/Alpha/item.conf", ".config/foo", ".config/zeta.conf", ".a-root", ".z-root"],
        )
        self.write(".b-untracked", "u")
        self.write(".alpha/file.conf", "u")
        self.assertEqual(
            [r["name"] for r in self.cli("untracked")],
            [".alpha/file.conf", ".config/beta/item.conf", ".b-untracked"],
        )

    def test_ignored_drill_down_partial_and_folder_unignore(self):
        self.write(
            ".gitignore",
            "# Global\n*.log\n\n# Dotfiles\n"
            "/.app/*\n!/.app/data/\n/.app/data/*\n!/.app/data/settings.json\n"
            "/.config/only-child/state.json\n"
            "/.config/whole/*\n"
            "/.ssh/\n",
        )
        self.write(".app/cache/blob", "c")
        self.write(".app/data/logs/run.txt", "l")
        self.write(".app/data/settings.json", "{}")
        (self.home / ".app/empty").mkdir(parents=True)
        self.write(".app/tools/cloud/v1/bin", "b")
        self.write(".config/only-child/state.json", "{}")
        self.write(".config/whole/one.conf", "1")
        self.write(".config/whole/two.conf", "2")
        self.write(".ssh/id_sample", "key")
        self.write(".root.log", "log")
        self.cli("add", ".app/data/settings.json")

        # Empty ignored folder and deeply nested ignored folder both browse cleanly.
        empty = self.cli("file-page", "ignored", "0", "--", "", ".app/empty")
        self.assertEqual(empty["rows"], [])
        self.assertTrue(empty["folder"]["can_unignore"])
        nested = self.cli("file-page", "ignored", "0", "--", "", ".app/tools/cloud")
        self.assertEqual([r["name"] for r in nested["rows"]], [".app/tools/cloud/v1/"])
        self.assertTrue(nested["folder"]["can_unignore"])

        # Tracked and untracked views also support folder drill-down and search.
        tracked_top = self.cli("file-page", "tracked", "0", "--", "")
        self.assertEqual([r["name"] for r in tracked_top["rows"]], [".app/", ".config/"])
        tracked_app = self.cli("file-page", "tracked", "0", "--", "", ".app")
        self.assertEqual([r["name"] for r in tracked_app["rows"]], [".app/data/"])
        tracked_search = self.cli("file-page", "tracked", "0", "--", "settings")
        self.assertEqual([r["name"] for r in tracked_search["rows"]], [".app/data/settings.json"])

        # Ignoring a partial folder keeps tracked files unignored and ignores untracked siblings.
        self.write(".config/mix/keep.conf", "k")
        self.write(".config/mix/nested/stay.conf", "s")
        self.write(".config/mix/drop.conf", "d")
        self.cli("add", ".config/mix/keep.conf", ".config/mix/nested/stay.conf")
        untracked_mix = self.cli("file-page", "untracked", "0", "--", "", ".config/mix")
        self.assertTrue(untracked_mix["folder"]["partial"])
        self.assertTrue(untracked_mix["folder"]["can_ignore"])
        self.cli("ignore", ".config/mix")
        self.assertNotIn(".config/mix/drop.conf", [r["name"] for r in self.cli("untracked")])
        self.assertIn(".config/mix/drop.conf", [r["name"] for r in self.cli("ignored")])
        gi = (self.home / ".gitignore").read_text()
        self.assertIn("/.config/mix/*", gi)
        self.assertIn("!/.config/mix/keep.conf", gi)
        self.assertIn("!/.config/mix/nested/stay.conf", gi)
        # Unignoring the partial folder removes the wildcard and redundant negations.
        self.cli("unignore", ".config/mix")
        self.assertIn(".config/mix/drop.conf", [r["name"] for r in self.cli("untracked")])
        gi = (self.home / ".gitignore").read_text()
        self.assertNotIn("/.config/mix/*", gi)
        self.assertNotIn("!/.config/mix/keep.conf", gi)

        top = self.cli("file-page", "ignored", "0", "--", "")
        self.assertEqual(
            [r["name"] for r in top["rows"]],
            [".app/", ".config/", ".ssh/", ".root.log"],
        )
        by_name = {r["name"]: r for r in top["rows"]}
        self.assertTrue(by_name[".app/"]["partial"])
        self.assertTrue(by_name[".ssh/"]["protected"])
        self.assertFalse(by_name[".root.log"]["folder"])

        # Drilling into a protected folder is refused.
        self.cli("file-page", "ignored", "0", "--", "", ".ssh", fail=True)

        # Container folder with only an ignored child file is marked partial so folder unignore isn't offered.
        only_child = self.cli("file-page", "ignored", "0", "--", "", ".config/only-child")
        self.assertTrue(only_child["folder"]["partial"])
        self.assertEqual(only_child["folder"]["rule"], "")
        self.assertEqual([r["name"] for r in only_child["rows"]], [".config/only-child/state.json"])

        # Fully ignored folder (via /*) can be browsed and unignored as a whole.
        whole = self.cli("file-page", "ignored", "0", "--", "", ".config/whole")
        self.assertFalse(whole["folder"]["partial"])
        self.assertIn("/.config/whole/*", whole["folder"]["rule"])
        self.assertEqual(
            [r["name"] for r in whole["rows"]],
            [".config/whole/one.conf", ".config/whole/two.conf"],
        )
        self.cli("unignore", ".config/whole")
        self.assertIn(".config/whole/one.conf", [r["name"] for r in self.cli("untracked")])
        self.assertIn(".config/whole/two.conf", [r["name"] for r in self.cli("untracked")])

        # Folder ignore re-excludes the folder cleanly.
        self.cli("ignore", ".config/whole")
        self.assertNotIn(".config/whole/one.conf", [r["name"] for r in self.cli("untracked")])
        self.assertIn("/.config/whole/", (self.home / ".gitignore").read_text())

        # Search prioritizes non-cache folder and file matches ahead of .cache/.
        self.write(".cache/whole/thumb.png", "img")
        self.write(".gitignore", (self.home / ".gitignore").read_text() + "/.cache/\n")
        hits = self.cli("file-page", "ignored", "0", "--", "whole")["rows"]
        self.assertEqual(hits[0]["name"], ".config/whole/")
        self.assertTrue(hits[0]["folder"])
        self.assertEqual(hits[-1]["name"], ".cache/whole/thumb.png")

    def test_untracked_and_ignored_lists_accept_invalid_utf8(self):
        for name in (b"caf\xe9", b"caf\xe8", b"secret-\xff"):
            path = os.fsencode(self.home / ".config") + b"/" + name
            Path(os.fsdecode(path)).write_text("x\n")
        rows = self.cli("untracked", ".config")
        self.assertEqual(len([r for r in rows if "\ufffd" in r["name"]]), 3)
        page = self.panel("file-page", "untracked", "0", "--", "", ".config")["data"]["rows"]
        self.assertEqual(sum(r["protected"] for r in page if not r["folder"]), 1)
        self.assertIn(
            "Unsupported file name", self.cli("add", ".config/caf\ufffd", fail=True)["failure"]
        )
        self.write(".gitignore", "/.config/caf*\n/.config/secret*\n")
        for query in ("", "caf"):
            page = self.panel("file-page", "ignored", "0", "--", query, ".config")["data"]["rows"]
            self.assertEqual(len([r for r in page if "caf" in r["name"]]), 2)
            self.assertTrue(all(r["rule"] for r in page))

    def test_untracked_symlink_loop_terminates_cleanly(self):
        loop_dir = self.home / ".config/loop"
        loop_dir.mkdir(parents=True, exist_ok=True)
        (loop_dir / "self").symlink_to("..")
        (loop_dir / "real.txt").write_text("ok\n")
        res = self.cli("files", "untracked")
        self.assertIsInstance(res, list)
        page = self.cli("file-page", "untracked", "0", "")
        self.assertIn("rows", page)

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

    def test_untracked_search_pages_cover_every_match_once(self):
        for n in range(252):
            self.write(f".local/share/demo/Item-{n:03}", "demo")
        self.write(".local/share/demo/item-secret.key", "invented\n")
        self.write(".local/share/unrelated", "no match")
        first = self.cli("file-page", "untracked", "0", "--", "ITEM-")
        self.assertEqual((len(first["rows"]), first["more"], first["total"]), (250, True, 253))
        self.assertEqual(first["folder"], {"path": "", "view": "untracked"})
        last = self.cli("file-page", "untracked", "250", "--", "item-")
        self.assertEqual((len(last["rows"]), last["more"], last["total"]), (3, False, 253))
        rows = first["rows"] + last["rows"]
        self.assertEqual(len({r["name"] for r in rows}), 253)
        self.assertFalse(any(r["folder"] for r in rows))
        protected = [r["name"] for r in rows if r["protected"]]
        self.assertEqual(protected, [".local/share/demo/item-secret.key"])
        for args in (("500", "--", "item-"), ("0", "--", "absent"), ("0", "--", "item-", ".config")):
            page = self.cli("file-page", "untracked", *args)
            self.assertEqual((page["rows"], page["more"]), ([], False), args)
            self.assertEqual(page["total"], 253 if args[0] == "500" else 0, args)

    def test_small_pages_agree_across_views(self):
        self.write(".gitignore", "/.config/ignored-*\n")
        for n in range(5):
            self.write(f".config/tracked-{n}", "t")
            self.write(f".config/ignored-{n}", "i")
        self.cli("add", *(f".config/tracked-{n}" for n in range(5)))
        for n in range(5):
            self.write(f".config/untracked-{n}", "u")
        out = self.py("""
import json, repository
repo = repository.Repo()
result = {}
for view in ("tracked", "untracked", "ignored"):
    for query in (view + "-", ""):
        names, offset = [], 0
        while True:
            page = repo.browse_page(view, ".config", query=query, offset=offset, limit=3)
            assert len(page["rows"]) <= 2
            names += [row["name"] for row in page["rows"]]
            if not page["more"]:
                break
            offset += 2
        assert len(names) == page["total"], (view, query, names, page)
        result[view + "|" + query] = names
print(json.dumps(result))
""")
        pages = json.loads(out)
        for view in ("tracked", "untracked", "ignored"):
            expected = [f".config/{view}-{n}" for n in range(5)]
            self.assertEqual(pages[f"{view}|{view}-"], expected)
            extra = [".config/foo"] if view == "tracked" else []
            self.assertEqual(pages[f"{view}|"], extra + expected)

    def test_bad_page_requests_are_refused(self):
        (self.home / ".config/link").symlink_to("..", target_is_directory=True)
        for args, reason in (
            (("changed", "0", "--", ""), "Expected view"),
            (("tracked", "--", "-1", ""), "Invalid page offset"),
            (("tracked", "0", "--", "", ".config/foo"), "Not a folder"),
            (("untracked", "0", "--", "", ".config/link"), "Not a folder"),
            (("ignored", "0", "--", "", ".config/absent"), "Not a folder"),
            (("tracked", "0", "--", "", ".ssh"), "Choose a configuration folder"),
        ):
            with self.subTest(args=args):
                self.assertIn(reason, self.cli("file-page", *args, fail=True)["failure"])


# Replaces Git's ignored-file listing with the output of a small Python program, so the real
# process, pipe, and timeout handling runs without creating huge folders.
STREAM = """
import subprocess, sys, time
import repository
from common import OperationCanceled

repo = repository.Repo()
real_cmd = repo._git_cmd

def stream(script):
    def fake(args, **kw):
        if args[0] == "ls-files" and "--ignored" in args:
            return [sys.executable, "-S", "-c", "import os, sys, time\\n" + script]
        return real_cmd(args, **kw)
    repo._git_cmd = fake

def expect(error, text, **kw):
    started = time.monotonic()
    try:
        repo._stream_ignored_matches([], "", **kw)
    except error as exc:
        assert text in str(exc), exc
    else:
        raise AssertionError(f"expected {error.__name__}")
    assert time.monotonic() - started < 15, "the listing was not stopped"
"""


class IgnoredSearchTests(DotfilesCase):
    """Searching ignored files streams Git's listing instead of holding it in memory."""

    def stream(self, code):
        return self.py(STREAM + code)

    def test_search_streams_past_the_normal_output_limit(self):
        self.write(".gitignore", "/.cache/\n/.config/hit/\n")
        self.write(".config/hit/target.conf", "ok\n")
        self.stream("""
stream('''
sys.stdout.buffer.write((b".cache/junk/" + b"x" * 100 + b".bin" + bytes(1)) * 90000)
sys.stdout.buffer.write(b".config/hit/target.conf" + bytes(1))
''')
res = repo.ignored_page("", query="target")
assert [r["name"] for r in res["rows"]] == [".config/hit/target.conf"], res
assert res["rows"][0]["rule"].endswith("/.config/hit/"), res
assert res["more"] is False and res["truncated"] is False and res["total"] == 1, res
""")

    def test_search_reports_truncation_at_the_match_cap(self):
        self.stream("""
stream("for i in range(5005): sys.stdout.write(f'.config/hit/file-{i:04d}.conf' + chr(0))")
res = repo.ignored_page("", query="hit")
assert len(res["rows"]) == 250, len(res["rows"])
assert res["more"] is True and res["truncated"] is True, res
assert res["total"] == 5000, res["total"]
# Deeper pages raise the cap, so the last page is complete.
deep = repo.ignored_page("", query="hit", offset=5000)
assert deep["total"] == 5005 and deep["truncated"] is False and deep["more"] is False, deep
assert [r["name"][-9:] for r in deep["rows"]] == [f"{i}.conf" for i in range(5000, 5005)]
""")

    def test_cache_matches_are_listed_last_and_capped_separately(self):
        self.stream("""
stream('''
for name in (".cache/hit-a", ".zz/hit", ".cache/hit-b", ".aa/hit", ".cache/hit-c", ".git/hit",
             ".dir/hit/", "", ".other"):
    sys.stdout.write(name + chr(0))
sys.stdout.write(".unterminated-hit")
''')
def find(**kw):
    return repo._stream_ignored_matches([], "hit", **kw)
cached = [".cache/hit-a", ".cache/hit-b", ".cache/hit-c"]
assert find() == ([".zz/hit", ".aa/hit", ".unterminated-hit"], cached, False), find()
assert find(seen={".zz/hit"}) == ([".aa/hit", ".unterminated-hit"], cached, False)
assert find(max_matches=2) == ([".zz/hit", ".aa/hit"], cached[:2], True)
names = [r["name"] for r in repo.ignored_page("", query="hit")["rows"]]
assert names == [".aa/hit", ".zz/hit", ".unterminated-hit", *cached], names
""")

    def test_cancellation_stops_the_listing(self):
        self.stream("""
stream("time.sleep(60)")
repository.cancel_requested = lambda: True
expect(OperationCanceled, "Cancelled.")
""")

    def test_slow_listing_times_out(self):
        self.stream("""
stream("sys.stdout.write('.config/a' + chr(0)); sys.stdout.flush(); time.sleep(60)")
expect(subprocess.TimeoutExpired, "timed out", timeout=0.5)
# The limit also applies when the process closes its output and keeps running.
stream("os.close(1); os.close(2); time.sleep(60)")
expect(subprocess.TimeoutExpired, "timed out", timeout=0.5)
""")

    def test_oversized_entry_is_refused(self):
        self.stream("""
stream("sys.stdout.write('x' * 200000); sys.stdout.flush(); time.sleep(60)")
expect(ValueError, "output exceeded limit")
# The limit is for one name, not for the whole listing.
stream("sys.stdout.write(('x' * 1000 + chr(0)) * 200)")
assert len(repo._stream_ignored_matches([], "x")[0]) == 200
""")

    def test_git_errors_are_reported_without_credentials(self):
        self.stream("""
stream("sys.stderr.write('fatal: https://user:invented@example.invalid/x failed'); sys.exit(128)")
expect(ValueError, "fatal: https://***@example.invalid/x failed")
stream("sys.stderr.write('e' * 90000); sys.exit(1)")
expect(ValueError, "e" * 1500)
stream("sys.exit(3)")
expect(ValueError, "git exited with 3")
""")


class DiffTests(DotfilesCase):
    def test_protected_path_never_in_diff(self):
        self.write(".config/gh/hosts.yml", "example-credential")
        self.cmd("git", "--git-dir", self.repo, "--work-tree", self.home, "add", ".config/gh/hosts.yml")
        self.assertNotIn("example-credential", self.cli("diff"))
        self.cli("diff", ".config/gh/hosts.yml", fail=True)
        self.cli("checkpoint", fail=True)

    def test_sensitive_names_match_across_newlines(self):
        code = (
            "from repository import sensitive; import json;"
            "print(json.dumps([sensitive(n) for n in json.loads(%r)]))"
        )
        names = [
            "a\nsecrets.txt",
            "x/a\ncredentials",
            "a\nb.key",
            "a\n.env",
            "a.pem\n",
            "a\nplain",
            "notes",
        ]
        out = self.py(code % json.dumps(names))
        self.assertEqual(json.loads(out), [True] * 5 + [False] * 2)

    def test_diff_compares_the_worktree_with_the_last_checkpoint(self):
        self.assertEqual(self.cli("diff"), "")
        self.assertEqual(self.cli("diff", ".config/foo"), "")
        self.write(".config/foo", "staged version\n")
        self.cli("stage", ".config/foo")
        self.assertIn("-one\n+staged version", self.cli("diff", ".config/foo"))
        self.write(".config/foo", "newest\n")
        both = self.cli("diff")
        self.assertIn("-one\n+newest", both)
        self.assertNotIn("staged version", both)
        (self.home / ".config/foo").unlink()
        self.assertIn("deleted file mode 100644", self.cli("diff", ".config/foo"))

    def test_diff_shows_staged_files_before_the_first_checkpoint(self):
        fresh = self.base / "fresh.git"
        self.cmd("git", "init", "--bare", "-b", "main", fresh)
        self.write(".config/omasync/local.toml", f'version = 1\n[repository]\npath = "{fresh}"\n')
        self.cli("add", ".config/foo")
        self.assertIn("+one", self.cli("diff"))

    def test_folder_diff_and_compare_leave_out_protected_files(self):
        self.write(".config/app/credentials.json", "invented-value\n")
        self.write(".config/app/plain", "visible\n")
        self.write(".config/other", "elsewhere\n")
        self.git("add", "-f", "--", ".config/app", ".config/other")
        before = self.cli("diff", ".config/app")
        self.git("commit", "-m", "Mixed")
        for diff in (before, self.cli("compare", self.initial, ".config/app")):
            self.assertIn("+visible", diff)
            for hidden in ("invented-value", "credentials", "elsewhere"):
                self.assertNotIn(hidden, diff)
        self.assertIn("+elsewhere", self.cli("compare", self.initial))
        self.assertEqual(self.cli("compare", self.initial, ".config/foo"), "")
        for args in (("diff", ".config/app/credentials.json"), ("diff", "../outside")):
            self.cli(*args, fail=True)

    def test_diff_ignores_external_diff_and_prefix_settings(self):
        self.git("config", "diff.external", "false")
        self.git("config", "diff.noprefix", "true")
        self.write(".config/foo", "two lines\n")
        self.assertIn("--- a/.config/foo\n+++ b/.config/foo", self.cli("diff"))


if __name__ == "__main__":
    unittest.main()

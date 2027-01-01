"""Tests for browsing a checkpoint's changed files and diffs."""

import json
import os
import subprocess
import unittest
from pathlib import Path

import test_omasync
import test_phase2_panel as panel_tests

ROOT = Path(__file__).resolve().parents[1]


class HistoryBrowseCliTests(unittest.TestCase):
    setUp = test_omasync.Omasync.setUp
    cmd = test_omasync.Omasync.cmd
    cli = test_omasync.Omasync.cli
    write = test_omasync.Omasync.write
    panel = panel_tests.Phase2PanelTests.panel

    def git(self, *args, fail=False):
        return self.cmd(
            "git", "--git-dir", self.repo, f"--work-tree={self.home}", *args, fail=fail
        ).strip()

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
        self.assertIn("M   .config/foo", self.cmd(panel_tests.CLI, "show", oid))
        self.assertIn("+two", self.cmd(panel_tests.CLI, "show", oid, ".config/foo"))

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
        self.assertIn("(protected)", self.cmd(panel_tests.CLI, "show", oid))
        # A folder is not a changed file, so it cannot reveal what it contains.
        self.assertIn("not changed in this checkpoint", self.fail("show", oid, ".config/app"))

    def test_folder_diff_and_compare_leave_out_protected_files(self):
        self.write(".config/app/credentials.json", "invented-value\n")
        self.write(".config/app/plain", "visible\n")
        self.git("add", "--", ".config/app")
        staged = self.cli("diff", ".config/app")
        self.git("commit", "-m", "Mixed")
        for diff in (staged, self.cli("compare", self.initial, ".config")):
            self.assertIn("+visible", diff)
            self.assertNotIn("invented-value", diff)
            self.assertNotIn("credentials", diff)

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
            diffs += [self.cli(*args), self.panel(*args)["data"], self.cmd(panel_tests.CLI, *args)]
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
        self.cmd(panel_tests.CLI, "show", oid)
        self.assertTrue(self.panel("file-page", "tracked", "0", "--", "", ".config/foo")["ok"])

    def test_invalid_utf8_names_keep_protected_contents_hidden(self):
        # Both names look the same once decoded with replacement characters.
        self.assert_protected_contents_hidden(b"secret-\xff.txt", b"secret-\xfe.txt")

    def test_newline_names_keep_protected_contents_hidden(self):
        self.assert_protected_contents_hidden(b"a\nsecrets.txt", b"a\nb.pem", b"b\nid_rsa")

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
        out = test_omasync.Omasync.py(self, code % json.dumps(names))
        self.assertEqual(json.loads(out), [True] * 5 + [False] * 2)

    def test_untracked_and_ignored_lists_accept_invalid_utf8(self):
        for name in (b"caf\xe9", b"caf\xe8", b"secret-\xff"):
            path = os.fsencode(self.home / ".config") + b"/" + name
            Path(os.fsdecode(path)).write_text("x\n")
        rows = self.cli("untracked", ".config")
        self.assertEqual(len([r for r in rows if "\ufffd" in r["name"]]), 3)
        page = self.panel("file-page", "untracked", "0", "--", "", ".config")["data"]["rows"]
        self.assertEqual(sum(r["protected"] for r in page if not r["folder"]), 1)
        self.assertIn("Unsupported file name", self.fail("add", ".config/caf\ufffd"))
        self.write(".gitignore", "/.config/caf*\n/.config/secret*\n")
        for query in ("", "caf"):
            page = self.panel("file-page", "ignored", "0", "--", query, ".config")["data"]["rows"]
            self.assertEqual(len([r for r in page if "caf" in r["name"]]), 2)
            self.assertTrue(all(r["rule"] for r in page))

    def test_ignoring_a_folder_refuses_unsupported_tracked_names(self):
        self.write(".gitignore", "")
        for name in (b"caf\xe9", b"a\n!b"):
            path = Path(os.fsdecode(os.fsencode(self.home / ".config/app") + b"/" + name))
            path.parent.mkdir(exist_ok=True)
            path.write_text("x\n")
            self.git("add", "--", ".config/app")
            for flags in (("--dry-run",), ()):
                with self.subTest(name=name, flags=flags):
                    self.assertIn("unsupported name", self.fail(*flags, "ignore", ".config/app"))
                    self.assertEqual((self.home / ".gitignore").read_text(), "")
            self.git("rm", "-rq", "--cached", "--", ".config/app")
            path.unlink()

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
        mod = panel_tests.load_cli_module()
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
        self.assertRegex((ROOT / "shell.bash").read_text(), r"local commands='[^']*\bshow\b")
        self.assertIn("show HASH [file]", self.cmd(panel_tests.CLI, "help"))


QML = r"""
import QtQuick
import QtTest
import Quickshell.Io
Item {
  width: 526; height: 484
  QtObject {
    id: fakeHost
    property string executable: "/fake/omasync"
    property bool fetching: false
    property bool closed: false
    property var glyphs: ({})
    signal summaryAboutToChange()
    property var summary: ({ ready: true, configured: true, branch: "main", upstream: "origin/main",
      profile: "shared", ahead: 0, behind: 0, checked: 1700000000, files: [] })
    function refresh() {}
    function close() { closed = true }
  }
  QtObject {
    id: fakeStrings
    property var words: (WORDS)
    function t(k) { return words[k] || "MISSING:" + k }
    function tn(k, n) { return k + n + "%1" }
  }
  Dashboard { id: dash; anchors.fill: parent; host: fakeHost; strings: fakeStrings }
  TestCase {
    name: "HistoryBrowse"
    when: windowShown
    readonly property string a: "a".repeat(40)
    readonly property string b: "b".repeat(40)
    readonly property string c: "c".repeat(40)
    readonly property var changed: [
      { name: ".config/quill/keys.conf", code: "M " },
      { name: ".config/quill/secrets.conf", code: "A ", protected: true },
      { name: ".config/quill/theme.conf", code: "D " }
    ]
    function commits() {
      return [{ id: a, time: 3, name: "Outgoing edit", sync: "unpushed" },
              { id: b, time: 2, name: "Update <b>quill</b>", sync: "unpulled" },
              { id: c, time: 1, name: "Synced edit", sync: "synced" }]
    }
    function last() { return MockBus.procs[MockBus.procs.length - 1] }
    function args() { return last().command.slice(2) }
    function reply(data, omitted) {
      const p = last()
      p.emitStdout(JSON.stringify({ v: 1, ok: true, data: data, truncated: !!omitted, omitted_bytes: omitted || 0 }))
      p.finish(0)
    }
    function replyError(text) {
      const p = last()
      p.emitStdout(JSON.stringify({ v: 1, ok: false, what: text, todo: "", details: "", failure: text }))
      p.finish(1)
    }
    function walk(o, out) {
      if (!o) return out
      out.push(o)
      const kids = o.children || []
      for (let i = 0; i < kids.length; i++) walk(kids[i], out)
      return out
    }
    function find(fn) { return walk(dash, []).find(fn) || null }
    function shown(text) { return find(o => o.visible && o.text === text) }
    function view() { return find(o => o.checkpoint !== undefined && o.syncKey !== undefined) }
    function rowFor(name) { return find(o => o.committed === true && o.entry && o.entry.name === name) }
    function key(k, mod) { keyClick(k, mod || Qt.NoModifier); wait(1) }
    function init() {
      MockBus.reset()
      fakeHost.closed = false
      dash.resetPanel()
      dash.switchTab(3)
      reply(commits())
      wait(5)
      compare(dash.entries.length, 3)
    }
    function open(index) {
      dash.list.currentIndex = index
      key(Qt.Key_Return)
      compare(args(), ["show", commits()[index].id])
      reply(changed)
      wait(5)
    }
    function test_open_list_diff_and_back_order() {
      open(1)
      verify(dash.browsingCheckpoint)
      compare(dash.actionFocus, -1)
      verify(!!shown(fakeStrings.t("checkpointKeys")))
      const title = shown("Update <b>quill</b>")
      verify(!!title)
      compare(title.textFormat, Text.PlainText)
      verify(!!find(o => o.visible && String(o.text || "").endsWith("·  bbbbbbbbbb") && o.tip === b))
      verify(!!find(o => o.visible && o.text === "  ·  Incoming" && o.tip === fakeStrings.t("history.unpulled")))
      compare(rowFor(changed[0].name).stateTip("M "), "In this checkpoint: modified")
      verify(!!shown("M") && !!shown("A") && !!shown("D"))
      key(Qt.Key_Down); key(Qt.Key_Down)
      compare(view().currentIndex, 2)
      key(Qt.Key_Return)
      compare(args(), ["show", b, "--", changed[2].name])
      reply("-old <i>line</i>")
      compare(dash.detail, "-old <i>line</i>")
      compare(dash.actions, ["back"])
      verify(!view().visible)
      key(Qt.Key_Backspace)
      verify(dash.browsingCheckpoint)
      compare(view().currentIndex, 2)
      key(Qt.Key_Return); reply("-old"); key(Qt.Key_Escape)
      verify(dash.browsingCheckpoint)
      key(Qt.Key_Return); reply("-old"); key(Qt.Key_Return)
      verify(dash.browsingCheckpoint)
      compare(view().currentIndex, 2)
      key(Qt.Key_Backspace)
      verify(dash.browsing)
      compare(dash.list.currentIndex, 1)
      key(Qt.Key_Backspace)
      verify(!fakeHost.closed)
      key(Qt.Key_Escape)
      verify(fakeHost.closed)
    }
    function test_actions_per_sync_state_and_tab_order() {
      const expected = { unpushed: ["back","compare","restore"], unpulled: ["back","compare","pull"],
        local: ["back","compare","restore"], detached: ["back","compare"], synced: ["back","compare","restore"] }
      for (const sync in expected) {
        dash.entries = [{ id: a, time: 1, name: "Edit", sync: sync }]
        dash.openRow(dash.entries[0])
        reply(changed)
        compare(dash.actions, expected[sync])
        compare(view().syncKey, sync === "synced" ? "" : "history." + sync)
        key(Qt.Key_Tab); compare(dash.focusedAction, "back")
        key(Qt.Key_Right); compare(dash.focusedAction, "compare")
        key(Qt.Key_Backtab, Qt.ShiftModifier); compare(dash.focusedAction, "back")
        key(Qt.Key_Backtab, Qt.ShiftModifier); compare(dash.focusedAction, expected[sync][expected[sync].length - 1])
        key(Qt.Key_Down); compare(dash.actionFocus, -1)
        key(Qt.Key_Escape)
        verify(dash.browsing)
      }
    }
    function test_compare_returns_to_file_list() {
      open(0)
      key(Qt.Key_Down)
      dash.action("compare")
      compare(args(), ["compare", a])
      reply("+whole")
      key(Qt.Key_Backspace)
      verify(dash.browsingCheckpoint)
      compare(view().currentIndex, 1)
      dash.action("restore")
      compare(args(), ["restore", a, "--dry-run"])
      reply({})
    }
    function test_protected_row_stays_closed_and_mouse_opens_files() {
      open(0)
      const row = rowFor(changed[1].name)
      const count = MockBus.procs.length
      mouseClick(row, 200, 10)
      compare(view().currentIndex, 1)
      key(Qt.Key_Return)
      compare(MockBus.procs.length, count)
      verify(dash.browsingCheckpoint)
      verify(walk(row, []).some(o => o.text === "Protected" && o.tip === fakeStrings.t("tip.protectedFile")))
      verify(walk(row, []).some(o => o.text === changed[1].name && o.tip.includes(fakeStrings.t("tip.protectedFile"))))
      mouseClick(rowFor(changed[2].name), 200, 10)
      compare(args(), ["show", a, "--", changed[2].name])
      reply("-x")
      compare(dash.detail, "-x")
    }
    function test_refresh_keeps_checkpoint_and_updates_sync() {
      open(0)
      key(Qt.Key_Down); key(Qt.Key_Down)
      key(Qt.Key_R)
      compare(args(), ["history"])
      const next = commits()
      next[0].sync = "synced"
      next.unshift({ id: "d".repeat(40), time: 4, name: "Newer", sync: "unpushed" })
      const count = MockBus.procs.length
      reply(next)
      wait(5)
      compare(MockBus.procs.length, count)
      verify(dash.browsingCheckpoint)
      compare(dash.item.sync, "synced")
      compare(view().currentIndex, 2)
      key(Qt.Key_Escape)
      compare(dash.list.current.id, a)
    }
    function test_reopen_keeps_checkpoint_and_closes_diff() {
      open(0)
      key(Qt.Key_Down); key(Qt.Key_Down); key(Qt.Key_Return); reply("-x")
      dash.reopenPanel()
      reply(commits())
      wait(5)
      verify(dash.browsingCheckpoint)
      compare(view().currentIndex, 2)
      compare(dash.checkpointFiles.length, 3)
    }
    function test_interrupted_load_resumes_after_refresh() {
      dash.openRow(dash.entries[0])
      compare(args(), ["show", a])
      dash.reopenPanel()
      last().finish(1)
      tryVerify(() => args()[0] === "history", 500)
      reply(commits())
      tryVerify(() => args()[0] === "show", 500)
      reply(changed)
      compare(dash.checkpointFiles.length, 3)
    }
    function test_missing_checkpoint_returns_to_list() {
      open(0)
      key(Qt.Key_R)
      reply(commits().slice(1))
      wait(5)
      compare(dash.item, null)
      compare(dash.problem, fakeStrings.t("checkpointGone"))
      key(Qt.Key_Escape)
      verify(dash.browsing)
      verify(!fakeHost.closed)
      compare(dash.list.current.id, b)
    }
    function test_late_reads_do_not_open_after_leaving() {
      open(0)
      key(Qt.Key_Return)
      key(Qt.Key_Escape)
      reply("late diff")
      wait(5)
      verify(dash.browsing)
      compare(dash.detail, "")
      dash.openRow(dash.entries[0])
      key(Qt.Key_Escape)
      reply(changed)
      wait(5)
      verify(dash.browsing)
      compare(dash.checkpointFiles, [])
    }
    function test_errors_empty_and_truncated() {
      dash.openRow(dash.entries[0])
      verify(!!shown(fakeStrings.t("loading")))
      replyError("Cannot read checkpoint.")
      compare(dash.problem, "Cannot read checkpoint.")
      key(Qt.Key_Escape)
      verify(dash.browsingCheckpoint)
      verify(!!shown(fakeStrings.t("checkpointFilesUnavailable")))
      key(Qt.Key_R)
      reply(commits())
      tryVerify(() => args()[0] === "show", 500)
      reply([])
      verify(!!shown(fakeStrings.t("noCheckpointFiles")))
      key(Qt.Key_Return)
      verify(dash.browsingCheckpoint)
      key(Qt.Key_Escape)
      dash.openRow(dash.entries[1])
      reply(changed, 4096)
      const notice = fakeStrings.t("outputTruncated").replace("%1", "4096")
      verify(!!shown(notice))
      key(Qt.Key_Return); replyError("Diff failed."); key(Qt.Key_Escape)
      verify(dash.browsingCheckpoint)
      key(Qt.Key_Escape)
      verify(!shown(notice))
    }
    function test_deferred_open_keeps_refreshed_history() {
      open(0)
      compare(dash.actions, ["back", "compare", "restore"])
      key(Qt.Key_R)
      compare(args(), ["history"])
      const count = MockBus.procs.length
      key(Qt.Key_Return)
      compare(MockBus.procs.length, count)
      compare(MockBus.signalCalls, 0)
      const next = commits()
      next[0].sync = "detached"
      reply(next)
      compare(args(), ["show", a, "--", changed[0].name])
      reply("-kept")
      compare(dash.detail, "-kept")
      compare(dash.item.sync, "detached")
      key(Qt.Key_Escape)
      compare(dash.actions, ["back", "compare"])
      key(Qt.Key_Escape)
      compare(dash.entries[0].sync, "detached")
      // Opening a checkpoint waits for the refresh as well.
      key(Qt.Key_R)
      dash.openRow(dash.entries[1])
      compare(args(), ["history"])
      reply(commits())
      compare(args(), ["show", b])
      reply(changed)
      compare(dash.checkpointFiles.length, 3)
      compare(dash.entries[0].sync, "unpushed")
      // Leaving before the refresh ends drops the waiting read.
      key(Qt.Key_R)
      key(Qt.Key_Return)
      key(Qt.Key_Escape)
      const before = MockBus.procs.length
      reply(commits())
      wait(5)
      compare(MockBus.procs.length, before)
      verify(dash.browsing)
      // So does a refresh that fails.
      open(0)
      key(Qt.Key_R)
      key(Qt.Key_Return)
      const failed = MockBus.procs.length
      replyError("Cannot read history.")
      wait(5)
      compare(MockBus.procs.length, failed)
      compare(dash.problem, "Cannot read history.")
    }
    function test_reopened_panel_refreshes_before_opening_a_file() {
      open(0)
      key(Qt.Key_R)
      dash.reopenPanel()
      key(Qt.Key_Return)
      last().finish(1)
      tryVerify(() => args()[0] === "history" && last().running, 500)
      reply(commits())
      compare(args(), ["show", a, "--", changed[0].name])
      reply("-x")
      compare(dash.detail, "-x")
    }
    function latePreview(leave) {
      const preview = last()
      verify(args().includes("--dry-run"), JSON.stringify(args()))
      leave()
      const fixed = { pending: dash.pending, detail: dash.detail, problem: dash.problem }
      preview.emitStdout(JSON.stringify({ v: 1, ok: true, truncated: false, data: { action: "restore",
        oid: a, files: [".config/quill/keys.conf"], notes: [], warnings: [], review_token: "t".repeat(64) } }))
      preview.finish(0)
      wait(5)
      compare(fixed.pending, null)
      compare(dash.pending, null)
      compare(dash.problem, "")
      compare(dash.previewContext, null)
    }
    function test_late_previews_do_not_confirm_after_going_back() {
      for (const leave of [() => key(Qt.Key_Escape), () => key(Qt.Key_Backspace), () => dash.navigateBack()]) {
        for (const state of [["restore", 0], ["pull", 1]]) {
          open(state[1])
          dash.action(state[0])
          latePreview(leave)
          verify(dash.browsing)
        }
      }
      const file = { name: ".config/quill/keys.conf", code: " M" }
      for (const name of ["discard", "untrack", "untrack-ignore", "ignore", "unignore"]) {
        dash.tab = 0
        dash.item = file
        dash.action(name)
        latePreview(() => key(Qt.Key_Escape))
        compare(dash.item, null)
        dash.selected = [file.name]
        dash.action(name)
        latePreview(() => key(Qt.Key_Escape))
        compare(dash.selected, [])
      }
      const app = { name: "launcher:Quill", display_name: "Quill", app_type: "web", custom: true, installed: true,
        desired: "install", preference_scope: "shared", preference_scopes: ["shared"],
        preference_actions: { shared: "install" }, category_path: ["launchers", "web"], description: "",
        icon_options: { current: "quill", existing: { available: true }, suggestions: [], default: "web-browser" } }
      dash.tab = 2
      dash.openRow(app)
      dash.action("changeIcon")
      verify(dash.launcherIconEditing)
      dash.action("save")
      latePreview(() => key(Qt.Key_Escape))
      verify(!dash.launcherIconEditing)
      compare(dash.item.name, app.name)
      dash.action("forget")
      latePreview(() => key(Qt.Key_Escape))
      compare(dash.item, null)
      // A preview still opens when the user stays.
      dash.switchTab(3)
      tryVerify(() => args()[0] === "history", 500)
      reply(commits())
      open(0)
      dash.action("restore")
      reply({ action: "restore", oid: a, files: ["x"], notes: [], warnings: [], review_token: "t".repeat(64) })
      verify(!!dash.pending)
      key(Qt.Key_Escape)
    }
    function test_real_file_names_keep_extra_prefixes() {
      const names = ["plugin:notes", "theme:notes", "launcher:notes"]
      dash.openRow(dash.entries[0])
      reply(names.map(n => ({ name: n, code: "A " })))
      wait(5)
      for (const name of names) verify(!!shown(name), name)
      key(Qt.Key_Escape)
      dash.tab = 0
      compare(dash.displayName({ name: "theme:notes", code: " M" }), "theme:notes")
      dash.tab = 2
      compare(dash.displayName({ name: "theme:notes" }), "notes")
      dash.tab = 3
    }
    function test_search_stays_with_checkpoint_list_and_tabs_reset() {
      key(Qt.Key_Slash)
      verify(dash.searching)
      for (const ch of "synced") keyClick(ch)
      compare(dash.filtered.length, 1)
      key(Qt.Key_Return); key(Qt.Key_Return)
      compare(args(), ["show", c])
      reply(changed)
      key(Qt.Key_Slash)
      compare(view().current.name, changed[0].name)
      compare(dash.checkpointFiles.length, 3)
      key(Qt.Key_Escape)
      verify(dash.searching)
      compare(dash.list.current.id, c)
      dash.openRow(dash.list.current); reply(changed)
      dash.switchTab(4)
      compare(dash.item, null)
      compare(dash.checkpointFiles, [])
    }
  }
}
"""


class HistoryBrowsePanelTests(unittest.TestCase):
    setUp = test_omasync.Omasync.setUp
    cmd = test_omasync.Omasync.cmd
    cli = test_omasync.Omasync.cli
    write = test_omasync.Omasync.write

    @unittest.skipUnless(panel_tests.QMLTESTRUNNER.is_file(), "qmltestrunner is needed for QML tests")
    def test_checkpoint_browsing(self):
        qml_dir = self.base / "qml"
        qml_dir.mkdir()
        panel_tests._write_qml_stubs(qml_dir)
        words = (ROOT / "i18n/en.json").read_text()
        (qml_dir / "tst_history.qml").write_text(QML.replace("WORDS", words))
        p = subprocess.run(
            [str(panel_tests.QMLTESTRUNNER), "-input", "tst_history.qml", "-import", str(qml_dir)],
            cwd=qml_dir,
            env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
            stdin=subprocess.DEVNULL,
            text=True,
            capture_output=True,
            timeout=60,
            check=False,
        )
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("0 failed, 0 skipped", p.stdout)
        self.assertNotIn("TypeError", p.stdout + p.stderr)
        self.assertNotIn("Binding loop", p.stdout + p.stderr)


if __name__ == "__main__":
    unittest.main()

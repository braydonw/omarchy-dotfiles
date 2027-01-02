import QtQuick
import QtTest
import Quickshell.Io
import qs.Commons

Item {
  id: root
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
  Translations { id: en }
  Dashboard { id: board; anchors.fill: parent; host: fakeHost; strings: en }

  PanelCase {
    name: "History"
    dash: board
    host: fakeHost
    words: en
    readonly property string a: "a".repeat(40)
    readonly property string b: "b".repeat(40)
    readonly property string c: "c".repeat(40)
    readonly property var changed: [
      { name: ".config/quill/keys.conf", code: "M " },
      { name: ".config/quill/secrets.conf", code: "A ", protected: true },
      { name: ".config/quill/theme.conf", code: "D " }
    ]
    readonly property var states: ({
      unpushed: ["Outgoing", "Local checkpoint not yet pushed"],
      unpulled: ["Incoming", "Remote checkpoint not yet pulled"],
      local: ["Local", "Local checkpoint (no origin remote configured)"],
      detached: ["Detached", "Detached HEAD; switch to a branch to sync or restore"],
      synced: ["", ""]
    })

    function commits() {
      return [{ id: a, time: 3, name: "Outgoing edit", sync: "unpushed" },
              { id: b, time: 2, name: "Update <b>quill</b>", sync: "unpulled" },
              { id: c, time: 1, name: "Synced edit", sync: "synced" }]
    }
    function everyState() {
      return Object.keys(states).map(function(sync, i) {
        return { id: String(i + 1).repeat(40), time: 1700000000 + i * 60, name: "Edit " + sync, sync: sync }
      })
    }
    function token() { return "t".repeat(64) }
    function view() { return find(o => o.checkpoint !== undefined && o.syncKey !== undefined) }
    function rowFor(name) { return find(o => o.committed === true && o.entry && o.entry.name === name) }
    function commitRow(id) { return find(o => o.syncState !== undefined && o.entry && o.entry.id === id) }
    function button(label) { return find(o => o.visible && o.label === label && o.shortcut !== undefined) }
    function truncated(data, bytes) { reply(data, { truncated: true, omitted_bytes: bytes }) }

    // New buttons overlap until the next layout pass, so wait for it before clicking.
    function press(target, x, y, mouseButton) {
      for (let item = target; item && item !== root; item = item.parent) tryVerify(() => !isPolishScheduled(item))
      mouseClick(target, x, y, mouseButton || Qt.LeftButton)
    }

    function init() {
      MockBus.reset()
      fakeHost.closed = false
      mouseMove(root, 1, 1)
      board.resetPanel()
      board.switchTab(3)
      reply(commits())
      compare(board.entries.length, 3)
    }
    function cleanup() { drain() }

    function open(index) {
      board.list.currentIndex = index
      key(Qt.Key_Return)
      compare(args(), ["show", commits()[index].id])
      reply(changed)
    }
    function openState(sync) {
      board.entries = [{ id: a, time: 1, name: "Edit", sync: sync }]
      board.openRow(board.entries[0])
      reply(changed)
    }

    // The list

    function test_every_sync_state_has_its_label_tooltip_and_color() {
      const rows = everyState()
      board.entries = rows
      wait(5)
      for (const commit of rows) {
        const sync = commit.sync
        const row = commitRow(commit.id)
        verify(!!row, sync)
        compare(row.syncState, sync)
        const glyph = find(o => o.text === "\u{F0718}", row)
        verify(!!glyph, "commit glyph missing for " + sync)
        const shortId = commit.id.slice(0, 10)
        compare(glyph.tip, sync === "synced" ? shortId : states[sync][1] + " · " + shortId)
        const color = sync === "unpushed" ? board.warning : sync === "synced" ? board.accent : board.ink
        verify(Qt.colorEqual(glyph.color, color), sync + " glyph color " + glyph.color)
        fuzzyCompare(glyph.opacity, sync === "local" || sync === "detached" ? 0.55 : 1, 0.001)
        for (const other in states) {
          if (other === "synced") continue
          compare(!!shown(states[other][0], row), other === sync, "label " + other + " on " + sync)
        }
        if (sync !== "synced")
          verify(Qt.colorEqual(shown(states[sync][0], row).color, sync === "unpushed" ? board.warning : board.ink))
        verify(!!shown(board.date(commit.time), row), "date missing for " + sync)
      }
    }
    function test_missing_sync_counts_as_synced() {
      board.entries = [{ id: a, time: 1, name: "Edit" }]
      wait(5)
      compare(commitRow(a).syncState, "synced")
      compare(commitRow(a).showSyncLabel, false)
    }
    function test_hovering_the_commit_icon_shows_its_tooltip() {
      const glyph = find(o => o.text === "\u{F0718}", commitRow(b))
      const hint = find(o => o.hot !== undefined && o.message !== undefined, glyph)
      compare(hint.visible, false)
      mouseMove(glyph, 3, 3)
      tryCompare(hint, "visible", true)
      compare(hint.text, "Remote checkpoint not yet pulled · bbbbbbbbbb")
      mouseMove(root, 1, 1)
      tryCompare(hint, "visible", false)
    }
    function test_commit_names_stay_plain_text() {
      const title = shown("Update <b>quill</b>")
      verify(!!title)
      compare(title.textFormat, Text.PlainText)
    }
    function test_loading_empty_and_truncated_history() {
      board.refresh()
      compare(args(), ["history"])
      compare(board.busy, true)
      verify(!!shown("Working…"))
      truncated([], 2048)
      compare(board.busy, false)
      verify(!!shown("No matching entries"))
      verify(!!shown("Output truncated in panel (2048 bytes omitted). Run omasync in the terminal for full output."))
    }
    function test_failed_history_read_shows_the_error_and_returns() {
      key(Qt.Key_R)
      replyError({ what: "Cannot read history.", todo: "Check the repository.", details: "fatal: bad object" })
      verify(!!shown("Cannot read history."))
      verify(!!shown("Check the repository."))
      verify(!!shown("fatal: bad object"))
      compare(board.actions, ["back"])
      press(button("Back"))
      compare(board.problem, "")
      verify(board.browsing)
      compare(board.entries.length, 3)
    }
    function test_arrows_move_through_checkpoints_and_mouse_opens_one() {
      key(Qt.Key_Down)
      compare(board.list.currentIndex, 1)
      key(Qt.Key_Down); key(Qt.Key_Down)
      compare(board.list.currentIndex, 2)
      key(Qt.Key_Up)
      compare(board.list.current.id, b)
      press(commitRow(c), 200, 10)
      compare(args(), ["show", c])
      compare(board.item.id, c)
    }

    // Actions per sync state

    function test_actions_per_sync_state_and_tab_order() {
      const expected = { unpushed: ["back","compare","restore"], unpulled: ["back","compare","pull"],
        local: ["back","compare","restore"], detached: ["back","compare"], synced: ["back","compare","restore"] }
      for (const sync in expected) {
        openState(sync)
        compare(board.actions, expected[sync])
        compare(view().syncKey, sync === "synced" ? "" : "history." + sync)
        key(Qt.Key_Tab); compare(board.focusedAction, "back")
        key(Qt.Key_Right); compare(board.focusedAction, "compare")
        key(Qt.Key_Backtab, Qt.ShiftModifier); compare(board.focusedAction, "back")
        key(Qt.Key_Backtab, Qt.ShiftModifier); compare(board.focusedAction, expected[sync][expected[sync].length - 1])
        key(Qt.Key_Down); compare(board.actionFocus, -1)
        key(Qt.Key_Escape)
        verify(board.browsing)
      }
    }
    function test_buttons_offered_per_sync_state() {
      for (const sync in states) {
        openState(sync)
        verify(!!button("Back"), sync)
        verify(!!button("Compare with current"), sync)
        compare(!!button("Restore checkpoint"), sync !== "detached" && sync !== "unpulled", sync)
        compare(!!button("Pull"), sync === "unpulled", sync)
        compare(button("Compare with current").tip, "Compare with current")
        key(Qt.Key_Escape)
      }
    }
    function test_opened_checkpoint_repeats_its_sync_state() {
      for (const sync in states) {
        openState(sync)
        const header = find(o => o.visible && o.tip === a, view())
        verify(!!header, sync)
        compare(header.text, board.date(1) + "  ·  aaaaaaaaaa")
        const label = find(o => o.visible && o.text === "  ·  " + states[sync][0] && o.tip === states[sync][1], view())
        compare(!!label, sync !== "synced", sync)
        key(Qt.Key_Escape)
      }
    }
    function restorePreview(more) {
      return Object.assign({ action: "restore", oid: a, files: [".config/quill/keys.conf", ".config/quill/theme.conf"],
        notes: [], warnings: [], review_token: token() }, more || {})
    }
    function test_restore_waits_out_the_lockout_before_it_runs() {
      open(0)
      press(button("Restore checkpoint"))
      compare(args(), ["restore", a, "--dry-run"])
      reply(restorePreview({ notes: ["Two files will be backed up."] }))
      compare(board.confirmLocked, true)
      compare(board.focusedAction, "cancel")
      verify(!!shown("Confirm this operation?"))
      verify(!!shown("Create a restore commit from aaaaaaaaaa for these files? Local copies will be backed up.\n\n" +
        ".config/quill/keys.conf\n.config/quill/theme.conf"))
      verify(!!shown("Two files will be backed up."))
      compare(button("Confirm").enabled, false)
      compare(button("Cancel").enabled, true)
      const count = MockBus.procs.length
      key(Qt.Key_Right)
      compare(board.focusedAction, "confirm")
      key(Qt.Key_Return)
      press(button("Confirm"))
      compare(MockBus.procs.length, count)
      verify(!!board.pending)
      wait(300)
      compare(board.confirmLocked, true)
      tryCompare(board, "confirmLocked", false, 1000)
      compare(button("Confirm").enabled, true)
      key(Qt.Key_Return)
      compare(args(), ["--yes", "--expect-review", token(), "restore", a])
      compare(board.pending, null)
      reply({ restored: true })
      tryVerify(() => args()[0] === "history", 500)
      reply(commits())
      verify(board.browsing)
      compare(board.item, null)
    }
    function test_restore_can_be_cancelled_by_key_and_mouse() {
      for (const cancel of [() => key(Qt.Key_Escape), () => key(Qt.Key_Return), () => press(button("Cancel"))]) {
        open(0)
        board.action("restore")
        reply(restorePreview())
        const count = MockBus.procs.length
        cancel()
        compare(board.pending, null)
        compare(board.confirmLocked, false)
        verify(board.browsingCheckpoint)
        compare(MockBus.procs.length, count)
        key(Qt.Key_Escape)
      }
    }
    function test_failed_restore_reports_the_error() {
      open(0)
      board.action("restore")
      reply(restorePreview())
      tryCompare(board, "confirmLocked", false, 1000)
      board.action("confirm")
      replyError({ what: "Files changed since the preview.", todo: "Review the restore again." })
      tryVerify(() => args()[0] === "history", 500)
      reply(commits())
      compare(board.problem, "Files changed since the preview.")
      verify(!!shown("Review the restore again."))
      key(Qt.Key_Escape)
      verify(board.browsingCheckpoint)
    }
    function test_restore_without_a_review_token_is_refused() {
      open(0)
      board.action("restore")
      reply(restorePreview({ review_token: "" }))
      compare(board.pending, null)
      compare(board.problem, "Preview response is missing a review token. Preview again.")
    }
    function test_pull_an_incoming_checkpoint() {
      open(1)
      press(button("Pull"))
      compare(args(), ["pull", "--dry-run"])
      reply({ action: "pull", branch: "main", files: [".config/quill/keys.conf"], notes: [], warnings: [], review_token: token() })
      compare(board.confirmLocked, false)
      verify(!!shown("Fast-forward main with these incoming files?\n\n.config/quill/keys.conf"))
      key(Qt.Key_Right)
      key(Qt.Key_Return)
      compare(args(), ["--yes", "--expect-review", token(), "pull"])
      compare(fakeHost.fetching, true)
      reply({ pulled: true })
      compare(fakeHost.fetching, false)
    }
    function test_pull_with_warnings_is_locked_at_first() {
      open(1)
      board.action("pull")
      reply({ action: "pull", branch: "main", files: ["x"], notes: [], warnings: ["Runs a new service."], review_token: token() })
      compare(board.confirmLocked, true)
      verify(!!shown("Runs a new service."))
      key(Qt.Key_Escape)
      verify(board.browsingCheckpoint)
    }
    function test_pull_when_already_current() {
      open(1)
      board.action("pull")
      reply({ action: "noop", upstream: "origin/main" })
      verify(!!shown("Already up to date with origin/main."))
      key(Qt.Key_Escape)
      verify(board.browsingCheckpoint)
    }

    // An open checkpoint

    function test_open_list_diff_and_back_order() {
      open(1)
      verify(board.browsingCheckpoint)
      compare(board.actionFocus, -1)
      verify(!!shown("← → Actions    ? Help"))
      verify(!!shown("Update <b>quill</b>"))
      compare(rowFor(changed[0].name).stateTip("M "), "In this checkpoint: modified")
      compare(rowFor(changed[1].name).stateTip("A "), "In this checkpoint: added")
      compare(rowFor(changed[2].name).stateTip("D "), "In this checkpoint: deleted")
      verify(!!shown("M") && !!shown("A") && !!shown("D"))
      key(Qt.Key_Down); key(Qt.Key_Down)
      compare(view().currentIndex, 2)
      key(Qt.Key_Return)
      compare(args(), ["show", b, "--", changed[2].name])
      reply("-old <i>line</i>")
      compare(board.detail, "-old <i>line</i>")
      compare(shown("-old <i>line</i>").textFormat, Text.PlainText)
      compare(board.actions, ["back"])
      verify(!view().visible)
      key(Qt.Key_Backspace)
      verify(board.browsingCheckpoint)
      compare(view().currentIndex, 2)
      key(Qt.Key_Return); reply("-old"); key(Qt.Key_Escape)
      verify(board.browsingCheckpoint)
      key(Qt.Key_Return); reply("-old"); key(Qt.Key_Return)
      verify(board.browsingCheckpoint)
      compare(view().currentIndex, 2)
      key(Qt.Key_Backspace)
      verify(board.browsing)
      compare(board.list.currentIndex, 1)
      key(Qt.Key_Backspace)
      verify(!fakeHost.closed)
      key(Qt.Key_Escape)
      verify(fakeHost.closed)
    }
    function test_empty_diff_and_arrow_scrolling() {
      open(0)
      key(Qt.Key_Return)
      reply("")
      verify(!!shown("No differences"))
      key(Qt.Key_Escape)
      key(Qt.Key_Return)
      reply("+line\n".repeat(200))
      const flick = find(o => o.visible && o.contentY !== undefined && typeof o.move === "function" && o.count === undefined)
      verify(!!flick)
      board.actionFocus = -1
      tryVerify(() => flick.contentHeight > flick.height)
      compare(flick.contentY, 0)
      key(Qt.Key_Down)
      verify(flick.contentY > 0)
      key(Qt.Key_Up)
      compare(flick.contentY, 0)
    }
    function test_compare_returns_to_file_list() {
      open(0)
      key(Qt.Key_Down)
      press(button("Compare with current"))
      compare(args(), ["compare", a])
      reply("+whole")
      verify(!!shown("+whole"))
      key(Qt.Key_Backspace)
      verify(board.browsingCheckpoint)
      compare(view().currentIndex, 1)
    }
    function test_protected_row_stays_closed_and_mouse_opens_files() {
      open(0)
      const row = rowFor(changed[1].name)
      compare(row.protectedFile, true)
      const count = MockBus.procs.length
      press(row, 200, 10)
      compare(view().currentIndex, 1)
      key(Qt.Key_Return)
      compare(MockBus.procs.length, count)
      verify(board.browsingCheckpoint)
      const tip = "Protected file, its contents are never shown"
      compare(shown("Protected", row).tip, tip)
      compare(shown(changed[1].name, row).tip, tip)
      compare(rowFor(changed[0].name).protectedFile, false)
      compare(shown("Protected", rowFor(changed[0].name)), null)
      press(rowFor(changed[2].name), 200, 10)
      compare(args(), ["show", a, "--", changed[2].name])
      reply("-x")
      compare(board.detail, "-x")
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
      compare(MockBus.procs.length, count)
      verify(board.browsingCheckpoint)
      compare(board.item.sync, "synced")
      compare(view().currentIndex, 2)
      key(Qt.Key_Escape)
      compare(board.list.current.id, a)
    }
    function test_reopen_keeps_checkpoint_and_closes_diff() {
      open(0)
      key(Qt.Key_Down); key(Qt.Key_Down); key(Qt.Key_Return); reply("-x")
      board.reopenPanel()
      reply(commits())
      verify(board.browsingCheckpoint)
      compare(view().currentIndex, 2)
      compare(board.checkpointFiles.length, 3)
    }
    function test_interrupted_load_resumes_after_refresh() {
      board.openRow(board.entries[0])
      compare(args(), ["show", a])
      board.reopenPanel()
      last().finish(1)
      tryVerify(() => args()[0] === "history", 500)
      reply(commits())
      tryVerify(() => args()[0] === "show", 500)
      reply(changed)
      compare(board.checkpointFiles.length, 3)
    }
    function test_missing_checkpoint_returns_to_list() {
      open(0)
      key(Qt.Key_R)
      reply(commits().slice(1))
      compare(board.item, null)
      verify(!!shown("This checkpoint is no longer in recent history."))
      key(Qt.Key_Escape)
      verify(board.browsing)
      verify(!fakeHost.closed)
      compare(board.list.current.id, b)
    }
    function test_late_reads_do_not_open_after_leaving() {
      open(0)
      key(Qt.Key_Return)
      key(Qt.Key_Escape)
      reply("late diff")
      verify(board.browsing)
      compare(board.detail, "")
      board.openRow(board.entries[0])
      key(Qt.Key_Escape)
      reply(changed)
      verify(board.browsing)
      compare(board.checkpointFiles, [])
    }
    function test_errors_empty_and_truncated() {
      board.openRow(board.entries[0])
      verify(!!shown("Working…"))
      replyError({ what: "Cannot read checkpoint." })
      compare(board.problem, "Cannot read checkpoint.")
      key(Qt.Key_Escape)
      verify(board.browsingCheckpoint)
      verify(!!shown("Files not loaded. Press R to try again."))
      key(Qt.Key_R)
      reply(commits())
      tryVerify(() => args()[0] === "show", 500)
      reply([])
      verify(!!shown("No files changed in this checkpoint"))
      key(Qt.Key_Return)
      verify(board.browsingCheckpoint)
      key(Qt.Key_Escape)
      board.openRow(board.entries[1])
      truncated(changed, 4096)
      const notice = "Output truncated in panel (4096 bytes omitted). Run omasync in the terminal for full output."
      verify(!!shown(notice))
      key(Qt.Key_Return); replyError({ what: "Diff failed." }); key(Qt.Key_Escape)
      verify(board.browsingCheckpoint)
      key(Qt.Key_Escape)
      verify(!shown(notice))
    }
    function test_deferred_open_keeps_refreshed_history() {
      open(0)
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
      compare(board.detail, "-kept")
      compare(board.item.sync, "detached")
      key(Qt.Key_Escape)
      compare(board.actions, ["back", "compare"])
      key(Qt.Key_Escape)
      compare(board.entries[0].sync, "detached")
      // Opening a checkpoint waits for the refresh as well.
      key(Qt.Key_R)
      board.openRow(board.entries[1])
      compare(args(), ["history"])
      reply(commits())
      compare(args(), ["show", b])
      reply(changed)
      compare(board.checkpointFiles.length, 3)
      compare(board.entries[0].sync, "unpushed")
      // Leaving before the refresh ends drops the waiting read.
      key(Qt.Key_R)
      key(Qt.Key_Return)
      key(Qt.Key_Escape)
      const before = MockBus.procs.length
      reply(commits())
      compare(MockBus.procs.length, before)
      verify(board.browsing)
      // So does a refresh that fails.
      open(0)
      key(Qt.Key_R)
      key(Qt.Key_Return)
      const failed = MockBus.procs.length
      replyError({ what: "Cannot read history." })
      compare(MockBus.procs.length, failed)
      compare(board.problem, "Cannot read history.")
    }
    function test_reopened_panel_refreshes_before_opening_a_file() {
      open(0)
      key(Qt.Key_R)
      board.reopenPanel()
      key(Qt.Key_Return)
      last().finish(1)
      tryVerify(() => args()[0] === "history" && last().running, 500)
      reply(commits())
      compare(args(), ["show", a, "--", changed[0].name])
      reply("-x")
      compare(board.detail, "-x")
    }

    // Late previews

    function latePreview(leave) {
      verify(args().includes("--dry-run"), JSON.stringify(args()))
      leave()
      compare(board.pending, null)
      reply(restorePreview())
      compare(board.pending, null)
      compare(board.problem, "")
      compare(board.previewContext, null)
    }
    function test_late_previews_do_not_confirm_after_going_back() {
      for (const leave of [() => key(Qt.Key_Escape), () => key(Qt.Key_Backspace), () => board.navigateBack()]) {
        for (const state of [["restore", 0], ["pull", 1]]) {
          open(state[1])
          board.action(state[0])
          latePreview(leave)
          verify(board.browsing)
        }
      }
      // A preview still opens when the user stays.
      open(0)
      board.action("restore")
      reply(restorePreview())
      verify(!!board.pending)
    }
    function test_late_file_previews_do_not_confirm_after_going_back() {
      const file = { name: ".config/quill/keys.conf", code: " M" }
      for (const name of ["discard", "untrack", "untrack-ignore", "ignore", "unignore"]) {
        board.tab = 0
        board.item = file
        board.action(name)
        latePreview(() => key(Qt.Key_Escape))
        compare(board.item, null)
        board.selected = [file.name]
        board.action(name)
        latePreview(() => key(Qt.Key_Escape))
        compare(board.selected, [])
      }
    }
    function test_late_launcher_previews_do_not_confirm_after_going_back() {
      const app = { name: "launcher:Quill", display_name: "Quill", app_type: "web", custom: true, installed: true,
        desired: "install", preference_scope: "shared", preference_scopes: ["shared"],
        preference_actions: { shared: "install" }, category_path: ["launchers", "web"], description: "",
        icon_options: { current: "quill", existing: { available: true }, suggestions: [], default: "web-browser" } }
      board.tab = 2
      board.openRow(app)
      board.action("changeIcon")
      verify(board.launcherIconEditing)
      board.action("save")
      latePreview(() => key(Qt.Key_Escape))
      verify(!board.launcherIconEditing)
      compare(board.item.name, app.name)
      board.action("forget")
      latePreview(() => key(Qt.Key_Escape))
      compare(board.item, null)
    }

    // Names, search, and the mouse's back button

    function test_real_file_names_keep_extra_prefixes() {
      const names = ["plugin:notes", "theme:notes", "launcher:notes"]
      board.openRow(board.entries[0])
      reply(names.map(n => ({ name: n, code: "A " })))
      for (const name of names) verify(!!shown(name), name)
      key(Qt.Key_Escape)
      board.tab = 0
      compare(board.displayName({ name: "theme:notes", code: " M" }), "theme:notes")
      board.tab = 2
      compare(board.displayName({ name: "theme:notes" }), "notes")
    }
    function test_search_stays_with_checkpoint_list_and_tabs_reset() {
      key(Qt.Key_Slash)
      verify(board.searching)
      for (const ch of "synced") keyClick(ch)
      compare(board.filtered.length, 1)
      key(Qt.Key_Return); key(Qt.Key_Return)
      compare(args(), ["show", c])
      reply(changed)
      key(Qt.Key_Slash)
      compare(view().current.name, changed[0].name)
      compare(board.checkpointFiles.length, 3)
      key(Qt.Key_Escape)
      verify(board.searching)
      compare(board.list.current.id, c)
      board.openRow(board.list.current); reply(changed)
      board.switchTab(4)
      compare(board.item, null)
      compare(board.checkpointFiles, [])
    }
    function test_mouse_back_button_climbs_one_level_and_keeps_the_panel_open() {
      open(0)
      key(Qt.Key_Return); reply("-x")
      press(board, 250, 250, Qt.BackButton)
      verify(board.browsingCheckpoint)
      press(board, 250, 250, Qt.BackButton)
      verify(board.browsing)
      press(board, 250, 250, Qt.BackButton)
      compare(fakeHost.closed, false)
    }
  }
}

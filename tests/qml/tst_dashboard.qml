import QtQuick
import QtTest
import Quickshell
import Quickshell.Io
import qs.Commons

Item {
  id: root
  width: 526; height: 484

  Translations { id: translations }
  QtObject {
    id: fakeHost
    property string executable: "/fake/omasync"
    property bool fetching: false
    property int refreshCount: 0
    property bool closed: false
    property var build: ({ version: "1.2.3", branch: "main" })
    property var summary: ({ files: [] })
    signal summaryAboutToChange()
    function applySummary(next) { summaryAboutToChange(); summary = next }
    function refresh() { refreshCount += 1 }
    function close() { closed = true }
  }
  Dashboard {
    id: page
    anchors.fill: parent
    host: fakeHost
    strings: translations
  }

  PanelCase {
    name: "Dashboard"
    dash: page
    host: fakeHost
    words: translations
    readonly property string token: "d".repeat(64)
    readonly property var apps: [
      { name: "zed", display_name: "Zed", category_path: ["editor"], installed: true },
      { name: "firefox", display_name: "Firefox", category_path: ["browser"], installed: true }
    ]
    readonly property var launchers: [
      { name: "launcher:Docs", display_name: "Docs", category_path: ["launchers", "web"], app_type: "web", installed: true, custom: true },
      { name: "launcher:Maps", display_name: "Maps", category_path: ["launchers", "web"], app_type: "web", installed: true, stock_launcher: true },
      { name: "launcher:Stats", display_name: "Stats", category_path: ["launchers", "tui"], app_type: "tui", installed: true, custom: true,
        search_aliases: ["monitor"] }
    ]
    readonly property var info: ({ profile: "desktop", profiles: ["shared", "desktop"], checks: "30m", sharedChecks: "30m",
      model: "m", defaultModel: true })

    function files(names) { return names.map(function(n) { return { name: ".config/" + n, code: " M" } }) }

    function summary(more) {
      host.applySummary(Object.assign({
        ready: true, configured: true, branch: "main", upstream: "origin/main", profile: "shared",
        ahead: 0, behind: 0, checked: 1700000000, error: "", files: files(["a", "b", "c"])
      }, more || {}))
      wait(5)
    }

    function init() {
      MockBus.reset()
      Quickshell.detachedCalls = []
      host.fetching = false
      summary()
      dash.visible = true
      dash.resetPanel()
      host.closed = false
      host.refreshCount = 0
    }

    function cleanup() {
      Util.rtlMode = false
      drain()
      dash.resetPanel()
      drain()
    }

    function liveProcs() { return MockBus.procs.filter(function(p) { return p && p.running }) }

    function row(name) {
      return find(function(o) { return o.visible && o.entry && o.entry.name === name && o.activated })
    }

    function folderRow(id) {
      return find(function(o) { return o.visible && o.entry && o.entry.folder && o.entry.id === id && o.activated })
    }

    function button(label) {
      return find(function(o) { return o.visible && o.label === label && typeof o.clicked === "function" })
    }

    // New and changed items get their position on the next frame, so wait for every layout above them.
    function settle(item) {
      for (let i = 0; i < 100; i++) {
        let moving = item.width <= 0
        for (let o = item; o && !moving; o = o.parent) moving = isPolishScheduled(o)
        if (!moving) return
        wait(5)
      }
      fail("the layout never settled")
    }

    function click(item, mouseButton) {
      verify(item, "nothing to click")
      settle(item)
      mouseClick(item, item.width / 2, item.height / 2, mouseButton || Qt.LeftButton)
      wait(1)
    }

    function history(count) {
      const rows = []
      for (let i = 0; i < count; i++) rows.push({ id: String(i).repeat(40), time: 1700000000 - i, name: "Checkpoint " + i })
      return rows
    }

    function openTab(tab, filter, data) {
      dash.switchTab(tab, filter || 0)
      if (data !== undefined) reply(data)
      tryCompare(dash, "busy", false)
      dash.forceActiveFocus()
    }

    // Reads and changes run in separate workers

    function test_change_stops_a_read_and_runs_at_once() {
      dash.switchTab(3)
      const read = last()
      compare(args(read), ["history"])
      dash.ask("done", ["fetch"])
      const change = last()
      compare(args(change), ["fetch"])
      compare(read.running, true)
      compare(change.running, true)
      compare(MockBus.signalsSent.length, 1)
      verify(MockBus.signalsSent[0].proc === read)
      compare(MockBus.signalsSent[0].sig, 15)
      // The list that was being read is out of date now.
      read.emitStdout(JSON.stringify({ v: 1, ok: true, data: history(2) }))
      read.finish(0)
      wait(10)
      compare(dash.entries.length, 0)
      reply({ files: [] })
      tryVerify(function() { return liveProcs().length === 1 }, 500)
      compare(args(), ["history"])
      reply(history(2))
      compare(dash.entries.length, 2)
    }

    function test_browsing_during_a_change_waits_for_it() {
      dash.ask("done", ["fetch"])
      const change = last()
      compare(dash.busy, true)
      compare(button("Fetch").enabled, false)
      dash.switchTab(1)
      compare(dash.tab, 1)
      compare(dash.pendingRefreshAfterMutation, true)
      dash.ask("done", ["push"])
      dash.ask("show", ["plan"])
      compare(MockBus.procs.length, 1)
      compare(MockBus.signalCalls, 0)
      compare(change.running, true)
      reply({ files: [] })
      tryVerify(function() { return MockBus.procs.length === 2 }, 500)
      compare(args(), ["list", "apps", "user"])
      compare(dash.pendingRefreshAfterMutation, false)
      reply(apps)
      compare(dash.entries.length, 2)
    }

    function test_cancelled_change_runs_the_waiting_refresh_without_an_error() {
      dash.ask("done", ["fetch"])
      dash.switchTab(3)
      last().emitStdout('{"v":1,"ok":false,"cancelled":true,"what":"Stopped"}')
      last().finish(1)
      tryVerify(function() { return MockBus.procs.length === 2 }, 500)
      compare(args(), ["history"])
      compare(dash.problem, "")
      reply(history(1))
      compare(dash.entries.length, 1)
    }

    function test_network_work_marks_the_bar_busy_data() {
      return [
        { tag: "fetch", args: ["fetch"], busy: true },
        { tag: "push", args: ["--yes", "push"], busy: true },
        { tag: "local change", args: ["stage", "--", ".config/a"], busy: false },
        { tag: "file named like a command", args: ["stage", "--", "push"], busy: false }
      ]
    }

    function test_network_work_marks_the_bar_busy(row) {
      dash.ask("done", row.args)
      compare(host.fetching, row.busy)
      reply({})
      compare(host.fetching, false)
    }

    function test_newest_read_wins() {
      dash.switchTab(1)
      const first = last()
      dash.switchTab(3)
      // The second request waits for the first process to end.
      compare(MockBus.procs.length, 1)
      compare(MockBus.signalsSent[0].sig, 15)
      dash.switchTab(0)
      first.emitStdout(JSON.stringify({ v: 1, ok: true, data: apps }))
      first.finish(0)
      wait(30)
      compare(dash.entries.length, 0)
      compare(liveProcs().length, 0)
      dash.switchTab(1)
      dash.switchTab(3)
      last().finish(143)
      tryVerify(function() { return liveProcs().length === 1 }, 500)
      compare(args(), ["history"])
      reply(history(1))
      compare(dash.entries.length, 1)
    }

    function test_icon_prompt_holds_the_refresh_until_dismissed_data() {
      return [{ tag: "after changing tabs", tab: 3 }, { tag: "on the same tab", tab: 1 }]
    }

    function test_icon_prompt_holds_the_refresh_until_dismissed(row) {
      openTab(1, 0, apps)
      dash.ask("done", ["apps", "remember", "zed", "install", "shared"])
      if (row.tab !== 1) dash.switchTab(row.tab)
      const before = MockBus.procs.length
      reply({ track_icon: ".local/share/icons/zed.png" })
      verify(shown("Preference saved. Stage this icon for the next checkpoint?\n\n.local/share/icons/zed.png"))
      compare(MockBus.procs.length, before)
      key(Qt.Key_Escape)
      compare(dash.pending, null)
      tryVerify(function() { return MockBus.procs.length === before + 1 }, 500)
      compare(args()[0], row.tab === 3 ? "history" : "list")
      reply(row.tab === 3 ? history(1) : apps)
      compare(dash.entries.length, row.tab === 3 ? 1 : 2)
    }

    // Errors

    function failPush() {
      dash.ask("done", ["--yes", "checkpoint-push", "--", "msg", ".config/a"])
      replyError({ what: "Checkpoint deadbeef saved locally", todo: "Retry Push", details: "network down",
        failure: "Push failed", data: { id: "deadbeef1234", push_error: "network down" } })
      tryVerify(function() { return liveProcs().length === 1 }, 500)
      compare(dash.problem, "Checkpoint deadbeef saved locally")
    }

    function test_background_refresh_keeps_the_error_until_dismissed() {
      openTab(3, 0, history(1))
      failPush()
      compare(args(), ["history"])
      reply(history(2))
      compare(dash.entries.length, 2)
      verify(shown("Checkpoint deadbeef saved locally"))
      verify(shown("Retry Push"))
      verify(shown("network down"))
      // A failing refresh does not replace what the user still has to read.
      dash.refresh(true)
      replyError({ what: "Another failure" })
      verify(shown("Checkpoint deadbeef saved locally"))
      compare(dash.actions, ["back"])
      key(Qt.Key_Escape)
      compare(dash.problem, "")
      verify(!shown("Checkpoint deadbeef saved locally"))
      compare(host.closed, false)
    }

    function test_new_work_replaces_the_error() {
      openTab(3, 0, history(1))
      failPush()
      reply(history(2))
      click(button("Refresh local status (R)"))
      compare(args(), ["history"])
      compare(dash.problem, "")
      replyError({ what: "Another failure" })
      verify(shown("Another failure"))
      click(button("Files"))
      compare(dash.tab, 0)
      compare(dash.problem, "")
    }

    function test_reopening_clears_the_error() {
      openTab(3, 0, history(1))
      failPush()
      reply(history(1))
      dash.reopenPanel()
      compare(dash.tab, 3)
      compare(dash.problem, "")
      reply(history(1))
    }

    function test_change_that_fails_while_browsing_elsewhere_is_still_reported() {
      dash.ask("done", ["--yes", "checkpoint-push", "--", "msg", ".config/a"])
      dash.switchTab(3)
      dash.refresh()
      replyError({ what: "Checkpoint deadbeef saved locally", data: { id: "deadbeef1234", push_error: "network down" } })
      tryVerify(function() { return liveProcs().length === 1 }, 500)
      compare(args(), ["history"])
      reply(history(1))
      compare(dash.problem, "Checkpoint deadbeef saved locally")
    }

    function test_read_failure_shows_what_to_do() {
      dash.switchTab(3)
      replyError({ what: "Git is locked.", todo: "Close the other Git program.", details: "index.lock" })
      verify(shown("Git is locked."))
      verify(shown("Close the other Git program."))
      verify(shown("index.lock"))
      compare(dash.focusedAction, "back")
      key(Qt.Key_Return)
      compare(dash.problem, "")
      key(Qt.Key_R)
      reply(history(1))
      verify(row("Checkpoint 0"))
    }

    function test_preview_without_a_review_token_is_refused() {
      dash.action("push")
      reply({ action: "push", branch: "main", ahead: 1 })
      compare(dash.pending, null)
      verify(shown("Preview response is missing a review token. Preview again."))
    }

    function test_checkpoint_preview_error_stays_in_the_review() {
      dash.action("commit")
      dash.action("publish")
      replyError({ what: "Possible credential detected.", failure: "Possible credential detected. Pass --allow-secrets." })
      compare(dash.composing, true)
      compare(dash.problem, "")
      verify(shown("Possible credential detected. Pass --allow-secrets."))
      dash.reopenPanel()
      compare(dash.composing, true)
      compare(dash.reviewError, "")
      key(Qt.Key_Escape)
      compare(dash.composing, false)
    }

    function test_truncated_lists_say_so() {
      dash.switchTab(3)
      reply(history(1), { truncated: true, omitted_bytes: 1234 })
      compare(dash.omittedBytes, 1234)
      const text = "Output truncated in panel (1234 bytes omitted). Run omasync in the terminal for full output."
      verify(shown(text))
      openTab(0)
      verify(!shown(text))
    }

    // Plans

    function test_plan_offers_apply_only_when_something_is_pending() {
      openTab(4, 0, info)
      function plan(rows) {
        dash.detail = ""
        click(button("Preview changes"))
        compare(args(), ["plan"])
        reply(rows)
        return dash.detail
      }
      const pendingText = "Nothing has changed yet. Choose Review and apply to make these changes."
      verify(plan([{ kind: "install", name: "mica" }]).endsWith(pendingText))
      compare(dash.actions, ["back", "apply"])
      verify(plan([{ kind: "info", name: "mica", advisory: true }]).indexOf(pendingText) < 0)
      compare(dash.actions, ["back"])
      compare(plan([]), "Nothing to apply. This machine matches your settings.")
      plan([{ kind: "install", name: "mica" }])
      click(button("Review and apply"))
      compare(Quickshell.detachedCalls, [["xdg-terminal-exec", "-e", "/fake/omasync", "--terminal", "apply"]])
      compare(host.closed, true)
      key(Qt.Key_Escape)
      compare(dash.planReady, false)
    }

    // Destructive confirmations

    function previewDiscard() {
      dash.ask("preview", ["discard", "--dry-run", "--", ".config/a"])
      reply({ action: "discard", files: [".config/a"], review_token: token, warnings: ["Local edits will be lost."], notes: ["A backup is kept."] })
    }

    function test_destructive_confirmation_ignores_early_and_repeated_activation() {
      previewDiscard()
      verify(shown("Confirm this operation?"))
      verify(shown("Local edits will be lost."))
      verify(shown("A backup is kept."))
      // Cancel has the focus, and Confirm is off for 600 ms.
      compare(dash.focusedAction, "cancel")
      compare(dash.confirmLocked, true)
      compare(button("Confirm").enabled, false)
      const started = MockBus.procs.length
      key(Qt.Key_Tab)
      compare(dash.focusedAction, "confirm")
      key(Qt.Key_Return)
      click(button("Confirm"))
      verify(dash.pending)
      compare(MockBus.procs.length, started)
      tryCompare(dash, "confirmLocked", false, 2000)
      compare(button("Confirm").enabled, true)
      key(Qt.Key_Return)
      key(Qt.Key_Return)
      compare(dash.pending, null)
      compare(MockBus.procs.length, started + 1)
      compare(args(), ["--yes", "--expect-review", token, "discard", "--", ".config/a"])
      reply({ action: "discard", files: [".config/a"] })
    }

    function test_lockout_restarts_for_each_confirmation() {
      previewDiscard()
      wait(400)
      key(Qt.Key_Escape)
      compare(dash.confirmLocked, false)
      previewDiscard()
      wait(350)
      compare(dash.confirmLocked, true)
      tryCompare(dash, "confirmLocked", false, 2000)
      verify(dash.pending)
    }

    function test_escape_and_cancel_leave_everything_alone_data() {
      return [
        { tag: "Escape", run: function() { key(Qt.Key_Escape) } },
        { tag: "Enter on Cancel", run: function() { key(Qt.Key_Return) } },
        { tag: "Cancel button", run: function() { click(button("Cancel")) } },
        { tag: "mouse Back", run: function() { mouseClick(dash, 250, 300, Qt.BackButton) } }
      ]
    }

    function test_escape_and_cancel_leave_everything_alone(row) {
      previewDiscard()
      const started = MockBus.procs.length
      row.run()
      compare(dash.pending, null)
      compare(dash.confirmLocked, false)
      compare(MockBus.procs.length, started)
      compare(host.closed, false)
      compare(dash.browsing, true)
    }

    function test_escape_during_a_preview_drops_its_reply() {
      dash.ask("preview", ["discard", "--dry-run", "--", ".config/a"])
      const p = last()
      dash.openRow(dash.list.current)
      key(Qt.Key_Escape)
      p.emitStdout(JSON.stringify({ v: 1, ok: true, data: { action: "discard", files: [".config/a"], review_token: token } }))
      p.finish(0)
      wait(10)
      compare(dash.pending, null)
    }

    function test_unknown_visibility_needs_its_own_confirmation() {
      dash.action("push")
      reply({
        action: "push", branch: "main", upstream: "origin/main", ahead: 1, dest_absent: false, review_token: token,
        visibility: { state: "unknown", requires_ack: true }, warnings: ["Could not verify repository visibility."], notes: []
      })
      compare(dash.confirmLocked, true)
      compare(dash.actions, ["cancel", "acknowledgePush"])
      compare(button("Confirm visibility and push").enabled, false)
      dash.action("acknowledgePush")
      verify(dash.pending)
      tryCompare(dash, "confirmLocked", false, 2000)
      // A plain confirmation is never enough.
      dash.action("confirm")
      verify(dash.pending)
      click(button("Confirm visibility and push"))
      compare(dash.pending, null)
      compare(args(), ["--yes", "--expect-review", token, "--allow-unknown-visibility", "push"])
      reply({})
    }

    // Keyboard

    function test_tab_cycles_through_the_actions_of_every_tab_data() {
      return [
        { tag: "files", tab: 0, actions: ["Checkpoint", "Push", "Pull", "Fetch"] },
        { tag: "apps", tab: 1, data: "apps", actions: ["Preview changes", "Review and apply", "Create launcher"] },
        { tag: "extras", tab: 2, data: "launchers", actions: ["Preview changes", "Review and apply", "Create launcher"] },
        { tag: "history", tab: 3, data: "history", actions: [] },
        { tag: "settings", tab: 4, data: "info", actions: ["Preview changes", "Review and apply"] }
      ]
    }

    function test_tab_cycles_through_the_actions_of_every_tab(row) {
      const replies = { apps: apps, launchers: launchers, history: history(2), info: info }
      openTab(row.tab, 0, row.data ? replies[row.data] : undefined)
      compare(dash.actions.map(function(a) { return dash.actionLabel(a) }), row.actions)
      compare(dash.actionFocus, -1)
      // Forward through every action and around again.
      for (let i = 0; i <= row.actions.length; i++) {
        key(Qt.Key_Tab)
        if (!row.actions.length) { compare(dash.actionFocus, -1); continue }
        const label = row.actions[i % row.actions.length]
        compare(dash.actionLabel(dash.focusedAction), label)
        compare(button(label).chosen, true)
        verify(shown(label, dash))
      }
      dash.actionFocus = -1
      // Backward starts at the last one.
      for (let i = 0; i <= row.actions.length; i++) {
        key(Qt.Key_Backtab, Qt.ShiftModifier)
        if (!row.actions.length) { compare(dash.actionFocus, -1); continue }
        compare(dash.actionLabel(dash.focusedAction), row.actions[(row.actions.length * 2 - 1 - i) % row.actions.length])
      }
      // Moving in the list gives the focus back to it.
      key(Qt.Key_Down)
      compare(dash.actionFocus, -1)
    }

    function test_arrows_move_between_actions_and_follow_reading_direction() {
      key(Qt.Key_Tab)
      key(Qt.Key_Right)
      compare(dash.focusedAction, "push")
      key(Qt.Key_Left)
      compare(dash.focusedAction, "commit")
      Util.rtlMode = true
      key(Qt.Key_Left)
      compare(dash.focusedAction, "push")
      compare(dash.tab, 0)
    }

    function test_arrows_and_clicks_change_tabs() {
      compare(dash.tabs, ["files", "apps", "extras", "history", "settings"])
      key(Qt.Key_Left)
      compare(dash.tabName, "settings")
      key(Qt.Key_Right)
      compare(dash.tabName, "files")
      const labels = ["Apps", "Extras", "History", "Settings", "Files"]
      for (let i = 0; i < labels.length; i++) {
        click(button(labels[i]))
        compare(dash.tabName, labels[i].toLowerCase())
        compare(button(labels[i]).chosen, true)
      }
    }

    function test_number_keys_and_ctrl_arrows_change_filters() {
      openTab(2, 0, launchers)
      key(Qt.Key_3)
      compare(dash.sub, 2)
      compare(dash.extrasPath, ["themes"])
      key(Qt.Key_1)
      compare(dash.sub, 0)
      compare(dash.extrasPath, ["launchers"])
      key(Qt.Key_Left, Qt.ControlModifier)
      compare(dash.sub, 2)
      key(Qt.Key_Right, Qt.ControlModifier)
      compare(dash.sub, 0)
      // There is no fourth filter.
      key(Qt.Key_4)
      compare(dash.sub, 0)
      click(button("Plugins"))
      compare(dash.sub, 1)
    }

    function test_help_opens_scrolls_and_closes() {
      keyClick("?")
      compare(dash.helpOpen, true)
      verify(shown("Files help"))
      const tab = dash.tab
      key(Qt.Key_PageDown)
      key(Qt.Key_Right)
      compare(dash.tab, tab)
      key(Qt.Key_Escape)
      compare(dash.helpOpen, false)
      compare(host.closed, false)
      keyClick("?")
      mouseClick(dash, 250, 300, Qt.BackButton)
      compare(dash.helpOpen, false)
    }

    function test_escape_closes_the_panel_from_the_top() {
      key(Qt.Key_Escape)
      compare(host.closed, true)
    }

    // Mouse Back and Forward

    function back() { mouseClick(dash, 250, 300, Qt.BackButton); wait(5) }
    function forward() { mouseClick(dash, 250, 300, Qt.ForwardButton); wait(5) }

    function test_mouse_back_and_forward_through_app_folders_data() {
      return [
        { tag: "apps", tab: 1, folder: "editor", path: "appPath", inside: "editor", top: "", rows: "apps" },
        { tag: "extras", tab: 2, folder: "web", path: "extrasPath", inside: "launchers/web", top: "launchers", rows: "launchers" }
      ]
    }

    function test_mouse_back_and_forward_through_app_folders(row) {
      openTab(row.tab, 0, row.rows === "apps" ? apps : launchers)
      click(folderRow(row.folder))
      compare(dash[row.path].join("/"), row.inside)
      back()
      compare(dash[row.path].join("/"), row.top)
      tryVerify(function() { return dash.list.current && dash.list.current.id === row.folder }, 500)
      forward()
      compare(dash[row.path].join("/"), row.inside)
      // Opening a folder by hand drops the forward history.
      back()
      click(folderRow(row.folder))
      back()
      forward()
      forward()
      compare(dash[row.path].join("/"), row.inside)
    }

    function test_mouse_back_and_forward_through_settings() {
      openTab(4, 0, info)
      const row = find(function(o) { return o.visible && o.entry && o.entry.key === "profiles" && o.activated })
      click(row)
      compare(dash.list.group, "profiles")
      back()
      compare(dash.list.group, "")
      forward()
      compare(dash.list.group, "profiles")
    }

    function test_mouse_back_steps_out_but_never_closes_the_panel() {
      dash.beginSearch()
      keyClick(Qt.Key_A)
      compare(dash.query, "a")
      back()
      compare(dash.searching, false)
      dash.select(dash.list.current)
      back()
      compare(dash.selected, [])
      dash.openRow(dash.list.current)
      verify(dash.item)
      forward()
      verify(dash.item)
      back()
      compare(dash.item, null)
      back()
      forward()
      compare(host.closed, false)
      compare(dash.browsing, true)
    }

    // Header

    function test_header_shows_the_profile_and_branch() {
      summary({ profile: "desktop", ahead: 2, behind: 3 })
      verify(shown("v1.2.3"))
      verify(shown("main"))
      compare(shown("3 changes").tip, "Tracked files with staged or unstaged changes")
      compare(shown("↑2").tip, "2 local commits to push")
      compare(shown("↓3").tip, "3 remote commits to pull at last check")
      const label = shown("desktop")
      verify(label)
      const tips = findAll(function(o) { return o.message !== undefined }, label.parent)
      compare(tips.length, 1)
      compare(tips[0].message, "Profile: desktop\ndesktop.toml")
      click(label)
      compare(dash.tab, 4)
      compare(dash.list.group, "profiles")
      reply(info)
      verify(shown("Machine profile"))
      summary({ profile: "", files: files(["a"]) })
      verify(!shown("desktop"))
      verify(shown("1 change"))
    }

    function test_profile_label_waits_for_an_open_confirmation() {
      summary({ profile: "laptop" })
      dash.ask("preview", ["push", "--dry-run"])
      reply({ action: "push", branch: "main", upstream: "origin/main", ahead: 1, review_token: token })
      verify(dash.pending)
      click(shown("laptop"))
      compare(dash.tab, 0)
      verify(dash.pending)
      click(button("Apps"))
      compare(dash.tab, 0)
    }

    // Cursor recovery

    function test_changed_cursor_follows_its_file_then_the_nearest_row() {
      dash.list.currentIndex = 1
      compare(dash.list.current.name, ".config/b")
      summary({ files: files(["0", "a", "b", "c"]) })
      tryCompare(dash.list, "currentIndex", 2)
      summary({ files: files(["0", "a"]) })
      tryCompare(dash.list, "currentIndex", 1)
      summary({ files: [] })
      tryCompare(dash.list, "currentIndex", -1)
      summary({ files: files(["z"]) })
      tryCompare(dash.list, "currentIndex", 0)
    }

    function reopen(data) {
      dash.reopenPanel()
      reply(data)
    }

    function test_tracked_cursor_follows_its_file_then_the_nearest_row() {
      function rows(names) {
        return { rows: names.map(function(n) { return { name: ".config/" + n, code: "tracked", folder: false } }),
                 more: false, total: names.length, folder: {} }
      }
      openTab(0, 1, rows(["t1", "t2"]))
      dash.list.currentIndex = 1
      reopen(rows(["t0", "t1", "t2"]))
      tryCompare(dash.list, "currentIndex", 2)
      reopen(rows(["t0", "t1"]))
      tryVerify(function() { return dash.list.currentIndex === 1 && dash.list.current.name === ".config/t1" }, 500)
    }

    function test_app_folder_cursor_follows_its_folder_then_the_nearest_row() {
      openTab(1, 3, apps)
      dash.list.currentIndex = 1
      compare(dash.list.current.id, "editor")
      reopen(apps.concat([{ name: "steam", display_name: "Steam", category_path: ["gaming"], installed: false }]))
      tryVerify(function() { return dash.list.current && dash.list.current.id === "editor" }, 500)
      reopen([apps[1]])
      tryVerify(function() { return dash.list.currentIndex === 0 && dash.list.current.id === "browser" }, 500)
    }

    function test_extras_cursor_follows_its_folder_then_the_nearest_row() {
      openTab(2, 0, launchers)
      dash.list.currentIndex = 1
      compare(dash.list.current.id, "tui")
      reopen([launchers[2], launchers[0]])
      tryVerify(function() { return dash.list.current && dash.list.current.id === "tui" }, 500)
      reopen([launchers[0]])
      tryVerify(function() { return dash.list.currentIndex === 0 && dash.list.current.id === "web" }, 500)
    }

    function test_history_cursor_follows_the_commit_not_its_subject() {
      const a = { id: "a".repeat(40), time: 2, name: "Same subject" }
      const b = { id: "b".repeat(40), time: 1, name: "Same subject" }
      const c = { id: "c".repeat(40), time: 3, name: "Same subject" }
      openTab(3, 0, [a, b])
      dash.list.currentIndex = 1
      reopen([c, a, b])
      tryVerify(function() { return dash.list.currentIndex === 2 && dash.list.current.id === b.id }, 500)
      reopen([c, a])
      tryVerify(function() { return dash.list.currentIndex === 1 && dash.list.current.id === a.id }, 500)
    }

    function test_settings_cursor_survives_a_refresh() {
      openTab(4, 0, info)
      const checks = dash.list.model.find(function(r) { return r.key === "checks" })
      compare(checks.note, "Every 30 minutes")
      verify(!dash.list.model.find(function(r) { return r.key === "timer" }))
      dash.list.currentIndex = 3
      const expected = dash.list.current.key
      reopen(info)
      tryVerify(function() { return dash.list.current && dash.list.current.key === expected }, 500)
      dash.list.show("profiles")
      dash.list.currentIndex = 1
      reopen(info)
      tryVerify(function() { return dash.list.current && dash.list.current.name === "desktop" }, 500)
      reopen(Object.assign({}, info, { profiles: ["shared"] }))
      tryVerify(function() { return dash.list.currentIndex === 0 && dash.list.current.name === "shared" }, 500)
    }

    function test_open_app_closes_when_it_disappears() {
      openTab(1, 3, apps)
      click(folderRow("editor"))
      click(row("zed"))
      compare(dash.item.name, "zed")
      dash.refresh()
      reply([Object.assign({}, apps[0], { installed: false }), apps[1]])
      compare(dash.item.installed, false)
      dash.refresh()
      reply([apps[1]])
      compare(dash.item, null)
      // Its folder is gone as well.
      compare(dash.appPath, [])
      tryVerify(function() { return dash.list.current && dash.list.current.id === "browser" }, 500)
    }

    function test_detached_checkpoint_offers_no_restore() {
      openTab(3, 0, [{ id: "d".repeat(40), time: 1700000001, name: "Detached commit", sync: "detached" }])
      click(row("Detached commit"))
      compare(dash.actions, ["back", "compare"])
      compare(dash.focusedAction, "")
      reply([])
    }

    // Apps and Extras navigation

    function test_filters_per_tab() {
      const filters = [["changed", "tracked", "untracked", "ignored"], ["user", "defaults", "catalog", "all"],
                       ["launchers", "plugins", "themes"], [], []]
      for (let i = 0; i < filters.length; i++) {
        dash.switchTab(i)
        compare(dash.filters, filters[i])
      }
    }

    function test_extras_folders_search_and_return() {
      openTab(2, 0, launchers)
      // Web and TUI folders show directly, without a Launchers folder around them.
      compare(dash.appRows.map(function(r) { return r.id }), ["web", "tui"])
      compare(dash.browsingAppFolder, false)
      click(folderRow("web"))
      compare(dash.extrasPath, ["launchers", "web"])
      verify(shown("Launchers / Web"))
      compare(dash.appRows.length, 2)
      dash.list.currentIndex = 1
      keyClick("/")
      compare(dash.searching, true)
      const typed = "monitor"
      for (let i = 0; i < typed.length; i++) keyClick(typed[i])
      compare(dash.query, "monitor")
      tryVerify(function() { return dash.appRows.length === 1 && dash.appRows[0].name === "launcher:Stats" }, 500)
      key(Qt.Key_Escape)
      tryVerify(function() { return dash.extrasPath.length === 2 && dash.list.currentIndex === 1 }, 500)
      click(button("Go up one folder or category"))
      compare(dash.extrasPath, ["launchers"])
      tryVerify(function() { return dash.list.current && dash.list.current.id === "web" }, 500)
    }

    function test_apps_and_extras_keep_separate_paths() {
      dash.tab = 2
      dash.appPath = ["editor"]
      dash.openAppFolder(["launchers", "web"])
      compare(dash.extrasPath, ["launchers", "web"])
      compare(dash.appPath, ["editor"])
      dash.tab = 1
      dash.extrasPath = ["themes"]
      dash.openAppFolder(["editor"])
      compare(dash.appPath, ["editor"])
      compare(dash.extrasPath, ["themes"])
      dash.switchTab(1, 3)
      compare(dash.appPath, [])
      compare(dash.extrasPath, [])
    }

    function test_plugins_and_themes_are_flat_lists() {
      const base = { installed: true, supported: true }
      openTab(2, 1, [Object.assign({ name: "plugin:https://github.com/example/sample", display_name: "Sample", extra_id: "sample",
        category_path: ["plugins"], app_type: "plugin", installer_kind: "plugin" }, base)])
      compare(dash.appRows.length, 1)
      verify(!dash.appRows[0].folder)
      compare(dash.extrasPath, ["plugins"])
      compare(dash.browsingAppFolder, false)
      openTab(2, 2, [Object.assign({ name: "theme:https://github.com/example/omarchy-aurora-theme", display_name: "Aurora",
        extra_id: "aurora", category_path: ["themes"], app_type: "theme", installer_kind: "theme" }, base)])
      compare(dash.appRows.length, 1)
      verify(!dash.appRows[0].folder)
      compare(dash.extrasPath, ["themes"])
    }
  }
}

import QtQuick
import QtTest
import Quickshell.Io
import qs.Commons

Item {
  id: root
  width: 526; height: 484
  property var widgets: []
  property var fakeBar: ({ moduleWidgets: function(id) { return id === "braydonw.omasync" ? root.widgets : [] } })
  readonly property var clean: ({ ready: true, configured: true, branch: "main", ahead: 0, behind: 0, files: [] })

  Translations { id: translations }
  Component { id: widgetComp; Omasync {} }
  Component {
    id: panelComp
    Item {
      width: 526; height: 484
      property alias plugin: omasync
      property alias page: dashboard
      Omasync { id: omasync }
      Dashboard { id: dashboard; anchors.fill: parent; host: omasync; strings: translations }
    }
  }

  PanelCase {
    name: "BarWidget"
    dash: root
    host: null
    words: translations

    function init() {
      MockBus.reset()
      root.widgets = []
    }

    function cleanup() {
      drain()
      root.widgets = []
    }

    // One widget per monitor, like the bar creates them.
    function monitors(count) {
      const made = []
      for (let i = 0; i < count; i++) made.push(createTemporaryObject(widgetComp, root, { bar: root.fakeBar }))
      root.widgets = made
      tryVerify(function() { return MockBus.procs.length === 1 }, 500)
      return made
    }

    function ready(count) {
      const made = monitors(count)
      reply(root.clean)
      return made
    }

    function icon(w) {
      return find(function(o) { return o.tooltipText !== undefined && o.text !== undefined }, w)
    }

    function summary(more) { return Object.assign({}, root.clean, more || {}) }

    // Answer a running request by name, since a refresh starts more than one.
    function answer(name, data) {
      const p = liveProcs().filter(function(p) { return args(p)[0] === name })[0]
      verify(p, name + " is not running")
      p.emitStdout(JSON.stringify({ v: 1, ok: true, data: data, truncated: false }))
      p.finish(0)
      wait(5)
    }

    function liveProcs() { return MockBus.procs.filter(function(p) { return p && p.running }) }

    // Icon and tooltip

    function test_states_data() {
      const edit = [{ name: ".config/a", code: " M" }]
      return [
        { tag: "clean", data: {}, tip: "Omasync: no local changes" },
        { tag: "dirty", data: { files: edit }, tip: "Omasync: changes to review" },
        { tag: "ahead", data: { ahead: 2, files: edit }, tip: "Omasync: push available" },
        { tag: "behind", data: { behind: 1 }, tip: "Omasync: incoming commits" },
        { tag: "behind with edits", indicator: "behind", data: { behind: 1, files: edit },
          tip: "Omasync: review local changes before pulling" },
        { tag: "diverged", data: { ahead: 1, behind: 1 }, tip: "Omasync: branches diverged", active: true },
        { tag: "conflict", indicator: "error", data: { conflict: true, files: [{ name: ".config/a", code: "UU" }] },
          tip: "Omasync: resolve Git conflicts before pulling", active: true },
        { tag: "error", data: { error: "Check origin." }, tip: "Omasync: needs attention", active: true },
        { tag: "not configured", indicator: "setup", data: { configured: false }, tip: "Omasync: run setup" },
        { tag: "no repository", indicator: "setup", data: { ready: false }, tip: "Omasync: run setup" }
      ]
    }

    function test_states(row) {
      const w = monitors(1)[0]
      reply(summary(row.data))
      const indicator = row.indicator || row.tag
      compare(w.indicator, indicator)
      compare(icon(w).text, w.glyphs[indicator])
      verify(!!w.glyphs[indicator])
      compare(icon(w).tooltipText, row.tip)
      compare(icon(w).active, !!row.active)
      // Network work replaces any state until it ends.
      w.fetching = true
      compare(w.indicator, "busy")
      compare(icon(w).text, w.glyphs.busy)
      compare(icon(w).tooltipText, row.data.conflict ? row.tip : "Omasync: refreshing")
      w.fetching = false
      compare(icon(w).tooltipText, row.tip)
    }

    function test_every_state_has_its_own_glyph_and_preview() {
      const w = ready(1)[0]
      const names = Object.keys(w.glyphs)
      compare(names.length, 8)
      const seen = []
      for (let i = 0; i < names.length; i++) {
        w.preview = names[i]
        compare(icon(w).text, w.glyphs[names[i]])
        verify(icon(w).tooltipText.indexOf("Omasync: ") === 0, names[i])
        verify(seen.indexOf(icon(w).text) < 0, names[i])
        seen.push(icon(w).text)
      }
    }

    function test_first_status_has_not_arrived() {
      const w = monitors(1)[0]
      compare(w.indicator, "setup")
      compare(args(), ["status"])
      verify(last().command[0].endsWith("/bin/omasync"))
    }

    // Mouse buttons

    function test_left_click_toggles_and_middle_click_refreshes() {
      const w = ready(1)[0]
      icon(w).pressed(Qt.MiddleButton)
      compare(w.opened, false)
      compare(MockBus.procs.length, 2)
      compare(args(), ["status"])
      reply(summary({ ahead: 1 }))
      compare(icon(w).tooltipText, "Omasync: push available")
      icon(w).pressed(Qt.LeftButton)
      compare(w.opened, true)
      reply(root.clean)
      icon(w).pressed(Qt.LeftButton)
      compare(w.opened, false)
    }

    // Closing and reopening

    function openedPanel(w) {
      w.opened = true
      const page = find(function(o) { return typeof o.reopenPanel === "function" }, w)
      verify(page, "Dashboard was not created")
      reply(root.clean)
      return page
    }

    function test_reopening_soon_keeps_the_view_and_reloads() {
      const w = ready(1)[0]
      const page = openedPanel(w)
      compare(page.tab, 0)
      page.switchTab(3)
      answer("status", root.clean)
      answer("history", [{ id: "a".repeat(40), time: 1, name: "First" }, { id: "b".repeat(40), time: 1, name: "Second" }])
      page.list.currentIndex = 1
      w.opened = false
      verify(w.closedAt > 0)
      w.closedAt = Date.now() - w.resetIdleMs + 20000
      const before = MockBus.procs.length
      w.opened = true
      compare(page.tab, 3)
      // Both the status and the open list reload.
      const started = MockBus.procs.slice(before).map(function(p) { return args(p)[0] })
      compare(started.sort(), ["history", "status"])
      answer("history", [{ id: "c".repeat(40), time: 1, name: "New" }, { id: "a".repeat(40), time: 1, name: "First" },
                         { id: "b".repeat(40), time: 1, name: "Second" }])
      tryVerify(function() { return page.list.current && page.list.current.name === "Second" }, 500)
      w.opened = false
    }

    function test_reopening_after_five_minutes_starts_over() {
      const w = ready(1)[0]
      compare(w.resetIdleMs, 300000)
      const page = openedPanel(w)
      page.switchTab(3)
      answer("status", root.clean)
      answer("history", [])
      page.toggleHelp()
      w.opened = false
      w.closedAt = Date.now() - w.resetIdleMs
      const before = MockBus.procs.length
      w.opened = true
      compare(page.tab, 0)
      compare(page.sub, 0)
      compare(page.helpOpen, false)
      compare(MockBus.procs.slice(before).map(function(p) { return args(p) }), [["status"]])
      w.opened = false
    }

    function test_review_message_survives_a_short_close_only() {
      const w = monitors(1)[0]
      const files = [{ name: ".config/a", code: " M" }, { name: ".config/b", code: " M" }]
      reply(summary({ files: files }))
      w.opened = true
      const page = find(function(o) { return typeof o.reopenPanel === "function" }, w)
      reply(summary({ files: files }))
      page.action("commit")
      const review = find(function(o) { return typeof o.skipGroup === "function" }, page)
      const message = find(function(o) { return o.pasteError !== undefined }, review)
      message.text = "Half-written"
      w.opened = false
      w.opened = true
      compare(page.composing, true)
      compare(review.subject, "Half-written")
      w.opened = false
      w.closedAt = Date.now() - w.resetIdleMs - 1
      w.opened = true
      compare(page.composing, false)
      w.opened = false
    }

    // Status requests

    function test_refresh_during_a_check_runs_once_more() {
      const w = ready(1)[0]
      w.refresh()
      w.refresh()
      w.refresh()
      compare(MockBus.procs.length, 2)
      compare(w.refreshQueued, true)
      reply(summary({ ahead: 1 }))
      tryCompare(MockBus.procs, "length", 3)
      compare(w.refreshQueued, false)
      compare(w.summary.ahead, 1)
      reply(summary({ ahead: 2 }))
      wait(20)
      compare(MockBus.procs.length, 3)
      compare(w.summary.ahead, 2)
    }

    function test_queued_refresh_also_runs_after_a_failure() {
      const w = ready(1)[0]
      w.refresh()
      w.refresh()
      replyError({ what: "Git is locked." })
      compare(w.summary.error, "Git is locked.")
      tryVerify(function() { return liveProcs().length === 1 }, 500)
      reply(root.clean)
      compare(w.indicator, "clean")
    }

    function test_failed_status_data() {
      return [
        { tag: "error", send: function() { replyError({ what: "Repository is missing.", todo: "Run setup." }) },
          error: "Repository is missing.", todo: "Run setup." },
        { tag: "only a failure line", send: function() { replyError({ what: "", failure: "Broken pipe" }) },
          error: "Broken pipe", todo: "Do" },
        { tag: "no file list", send: function() { reply({ ready: true }) }, error: "Unable to read Omasync output", todo: undefined },
        { tag: "crash", send: function() { last().finish(1) }, error: "Omasync exited unexpectedly.",
          todo: "Run this command in the terminal to inspect details." }
      ]
    }

    function test_failed_status(row) {
      const w = monitors(1)[0]
      reply(summary({ omasync: { version: "1.2.3", branch: "main" } }))
      w.refresh()
      row.send()
      compare(w.summary.error, row.error)
      compare(w.summary.todo, row.todo)
      compare(w.summary.statusError, true)
      compare(w.summary.files, [])
      compare(icon(w).tooltipText, "Omasync: needs attention")
      compare(icon(w).active, true)
      // The header still shows which version is running.
      compare(w.build.version, "1.2.3")
    }

    function test_cancelled_status_keeps_the_last_summary() {
      const w = monitors(1)[0]
      reply(summary({ ahead: 4 }))
      w.refresh()
      w.refresh()
      w.cancelPendingRefresh()
      compare(w.refreshQueued, false)
      last().finish(143)
      wait(10)
      compare(w.summary.ahead, 4)
      compare(liveProcs().length, 0)
    }

    // Status file and several monitors

    function test_monitors_share_one_status_check() {
      const made = monitors(2)
      const views = MockBus.fileViews.slice()
      compare(views.length, 2)
      for (let i = 0; i < 2; i++) {
        compare(views[i].path, "/tmp/fake-home/.local/state/omasync/status.json")
        compare(views[i].preload, false)
        compare(views[i].watchChanges, true)
      }
      wait(30)
      compare(MockBus.procs.length, 1)
      reply(root.clean)
      // Every monitor sees the file change, and only one of them checks.
      views[0].fileChanged()
      views[1].fileChanged()
      views[0].fileChanged()
      tryVerify(function() { return MockBus.procs.length === 2 }, 500)
      wait(80)
      compare(MockBus.procs.length, 2)
      // The file is only a signal. Its content is never read.
      compare(MockBus.fileReadCalls, 0)
      reply(summary({ ahead: 2, files: [{ name: ".config/a", code: " M" }] }))
      for (let i = 0; i < 2; i++) {
        compare(made[i].summary.ahead, 2)
        compare(made[i].summary.files.length, 1)
      }
    }

    function test_older_result_cannot_replace_a_newer_one() {
      const made = ready(2)
      made[0].refresh()
      const first = last()
      made[1].opened = true
      tryVerify(function() { return MockBus.procs.length === 3 }, 500)
      const second = last()
      verify(MockBus.signalCalls >= 1)
      reply(summary({ ahead: 3 }))
      compare(made[0].summary.ahead, 3)
      compare(made[1].summary.ahead, 3)
      verify(first !== second)
      first.emitStdout(JSON.stringify({ v: 1, ok: true, data: summary({ ahead: 99 }) }))
      first.finish(0)
      made[0].broadcastSummary(summary({ ahead: 88 }), 1)
      compare(made[0].summary.ahead, 3)
      compare(made[1].summary.ahead, 3)
      made[1].opened = false
    }

    function test_late_monitor_copies_the_latest_summary() {
      const first = monitors(1)[0]
      reply(summary({ ahead: 5, omasync: { version: "1.2.3", branch: "feature/x" } }))
      const second = createTemporaryObject(widgetComp, root, { bar: root.fakeBar })
      root.widgets = [first, second]
      tryVerify(function() { return second.summary.ahead === 5 }, 500)
      compare(second.build.branch, "feature/x")
      compare(second.summaryEpoch, first.summaryEpoch)
      compare(icon(second).tooltipText, "Omasync: push available")
      compare(MockBus.procs.length, 1)
      // It also receives every later result.
      first.refresh()
      reply(summary({ behind: 1 }))
      compare(icon(second).tooltipText, "Omasync: incoming commits")
    }

    function test_late_monitor_keeps_the_version_after_an_error() {
      const first = monitors(1)[0]
      reply(summary({ omasync: { version: "1.2.3", branch: "main" } }))
      first.refresh()
      replyError({ what: "Broken repository." })
      const second = createTemporaryObject(widgetComp, root, { bar: root.fakeBar })
      root.widgets = [first, second]
      tryVerify(function() { return second.summary.error === "Broken repository." }, 500)
      compare(second.build.version, "1.2.3")
    }

    function test_removing_the_leading_monitor_hands_over() {
      const made = ready(2)
      const views = MockBus.fileViews.slice()
      // Without the lead, a file change does nothing.
      views[1].fileChanged()
      wait(80)
      compare(MockBus.procs.length, 1)
      root.widgets = [made[1]]
      views[1].fileChanged()
      tryVerify(function() { return MockBus.procs.length === 2 }, 500)
      reply(summary({ ahead: 7 }))
      compare(made[1].summary.ahead, 7)
      compare(made[0].summary.ahead, 0)
    }

    function test_open_monitor_leads() {
      const made = ready(2)
      made[1].opened = true
      reply(root.clean)
      const views = MockBus.fileViews.slice()
      const before = MockBus.procs.length
      views[0].fileChanged()
      wait(80)
      compare(MockBus.procs.length, before)
      views[1].fileChanged()
      tryVerify(function() { return MockBus.procs.length === before + 1 }, 500)
      reply(summary({ behind: 2 }))
      compare(made[0].summary.behind, 2)
      made[1].opened = false
    }

    // Version and branch in the panel header

    function panel() {
      const made = createTemporaryObject(panelComp, root)
      tryVerify(function() { return MockBus.procs.length === 1 }, 500)
      return made
    }

    function test_header_shows_the_version_or_branch_data() {
      return [
        { tag: "main", build: { version: "1.2.3", branch: "main" }, text: "v1.2.3", tip: "Omasync version: 1.2.3" },
        { tag: "installed without Git", build: { version: "1.2.3", branch: "" }, text: "v1.2.3", tip: "Omasync version: 1.2.3" },
        { tag: "branch", build: { version: "1.2.3", branch: "feature/x" }, text: "feature/x",
          tip: "Omasync is running from a development branch.\nVersion: 1.2.3\nBranch: feature/x" },
        // Branch names can contain anything that looks like a placeholder.
        { tag: "placeholder", build: { version: "1.2.3", branch: "fix/%1" }, text: "fix/%1",
          tip: "Omasync is running from a development branch.\nVersion: 1.2.3\nBranch: fix/%1" }
      ]
    }

    function test_header_shows_the_version_or_branch(row) {
      const made = panel()
      made.plugin.applySummary(summary({ omasync: row.build }))
      const label = shown(row.text, made.page)
      verify(label)
      compare(label.tip, row.tip)
      compare(!!shown("v1.2.3", made.page), row.text === "v1.2.3")
      // An error summary has no build, so the last one stays.
      made.plugin.applySummary({ files: [], error: "broken", statusError: true })
      verify(shown(row.text, made.page))
    }

    function test_header_shrinks_long_names() {
      const made = panel()
      const longName = "feature/" + "long-".repeat(40)
      const crowded = summary({ branch: "dotfiles-" + longName, profile: longName, ahead: 200, behind: 80 })
      const branches = ["main", longName]
      for (let i = 0; i < branches.length; i++) {
        made.plugin.applySummary(Object.assign({ omasync: { version: "1.2.3", branch: branches[i] } }, crowded))
        tryVerify(function() {
          const refresh = find(function(o) { return o.label === "Refresh local status (R)" }, made.page)
          return refresh.width > 0 && refresh.mapToItem(made.page, refresh.width, 0).x <= made.page.width
        })
      }
    }
  }
}

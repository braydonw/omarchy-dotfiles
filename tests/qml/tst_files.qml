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
    name: "Files"
    dash: page
    host: fakeHost
    words: translations
    readonly property string token: "e".repeat(64)
    readonly property var filterNames: ["changed", "tracked", "untracked", "ignored"]

    function summary(more) {
      host.applySummary(Object.assign({
        ready: true, configured: true, branch: "main", upstream: "origin/main", profile: "shared",
        ahead: 0, behind: 0, checked: 1700000000, error: "",
        files: [{ name: ".config/a", code: " M" }, { name: ".config/b", code: "M " }, { name: ".config/c", code: " D" }]
      }, more || {}))
      wait(5)
    }

    function init() {
      MockBus.reset()
      Quickshell.detachedCalls = []
      summary()
      dash.resetPanel()
      host.closed = false
      host.refreshCount = 0
    }

    function cleanup() {
      drain()
      dash.resetPanel()
      drain()
    }

    function liveProcs() { return MockBus.procs.filter(function(p) { return p && p.running }) }

    function row(name) {
      return find(function(o) { return o.visible && o.entry && o.entry.name === name && o.activated })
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

    function click(item, modifiers) {
      verify(item, "nothing to click")
      settle(item)
      mouseClick(item, item.width / 2, item.height / 2, Qt.LeftButton, modifiers || Qt.NoModifier)
      wait(1)
    }

    function type(text) { for (let i = 0; i < text.length; i++) keyClick(text[i]) }

    function file(name, code, more) { return Object.assign({ name: name, code: code, folder: false }, more || {}) }
    function folder(name, code, more) {
      return Object.assign({ name: name + "/", code: code, folder: true, count: 2, partial: false }, more || {})
    }

    function listing(rows, more) {
      return Object.assign({ rows: rows, more: false, total: rows.length, folder: {} }, more || {})
    }

    function many(count, code) {
      const rows = []
      for (let i = 0; i < count; i++) rows.push(file(".config/file" + i, code))
      return rows
    }

    // Open a filter with its number key and answer its first page.
    function openFilter(sub, rows, more) {
      key(Qt.Key_1 + sub)
      compare(dash.sub, sub)
      compare(args(), ["file-page", filterNames[sub], "0", "--", ""])
      reply(listing(rows, more))
      compare(dash.entries.length, rows.length)
    }

    function confirm(expected) {
      tryCompare(dash, "confirmLocked", false, 2000)
      click(button("Confirm"))
      compare(dash.pending, null)
      compare(args(), ["--yes", "--expect-review", token].concat(expected))
    }

    function actionLabels() { return dash.actions.map(function(a) { return dash.actionLabel(a) }) }

    // Changed

    function test_changed_rows_show_status_and_details() {
      summary({ files: [
        { name: ".config/a", code: " M" }, { name: ".config/b", code: "A ", owner_only: true },
        { name: ".config/c", code: "MD" }, { name: ".config/d", code: "UU" },
        { name: ".config/new", code: "R ", original: ".config/old" }
      ] })
      const expected = [["M", "Unstaged: modified"], ["A", "Staged: added"], ["MD", "Staged: modified\nUnstaged: deleted"],
                        ["UU", "Unresolved Git conflict"], ["R", "Staged: renamed"]]
      const names = [".config/a", ".config/b", ".config/c", ".config/d", ".config/new"]
      for (let i = 0; i < names.length; i++) {
        const code = shown(expected[i][0], row(names[i]))
        verify(code, names[i])
        compare(code.tip, expected[i][1])
        verify(shown(names[i], row(names[i])))
      }
      compare(shown("0600", row(".config/b")).tip, "Owner-only permissions (0600)")
      compare(shown(".config/new", row(".config/new")).tip, ".config/old → .config/new")
      verify(shown("5 changes"))
    }

    function test_changed_empty_messages() {
      summary({ files: [] })
      verify(shown("✓  No pending changes"))
      summary({ files: [], ahead: 1 })
      verify(shown("No local file changes"))
    }

    function test_network_error_keeps_files_usable() {
      summary({ error: "Check origin and Git authentication." })
      compare(dash.hasStatusError, false)
      verify(row(".config/a"))
      verify(shown("Check origin and Git authentication."))
      compare(dash.actions, ["commit", "push", "pull", "check"])
    }

    function test_status_error_replaces_the_list() {
      host.applySummary({ files: [], error: "Output exceeds the panel size limit.", todo: "Review in terminal.", statusError: true })
      compare(dash.hasStatusError, true)
      verify(shown("Output exceeds the panel size limit."))
      verify(shown("Review in terminal."))
      compare(dash.list.count, 0)
      compare(dash.actions, [])
      // It must not look like a machine without a repository.
      verify(!shown("Connect a repository"))
      key(Qt.Key_Return)
      key(Qt.Key_C)
      compare(dash.composing, false)
      compare(Quickshell.detachedCalls.length, 0)
    }

    // Shortcuts

    function test_c_opens_a_review_of_the_staged_files() {
      key(Qt.Key_C)
      compare(dash.composing, true)
      verify(shown("1 of 3 selected"))
      compare(MockBus.procs.length, 0)
      key(Qt.Key_Escape)
      compare(dash.composing, false)
      compare(host.closed, false)
    }

    function test_g_also_starts_the_message() {
      key(Qt.Key_G)
      compare(dash.composing, true)
      compare(args(), ["suggest", "--", ".config/b"])
    }

    function test_shift_g_groups_the_changes() {
      key(Qt.Key_G, Qt.ShiftModifier)
      compare(dash.composing, true)
      verify(shown("Select at least two files to group."))
      compare(MockBus.procs.length, 0)
      key(Qt.Key_Escape)
      summary({ files: [{ name: ".config/a", code: " M" }, { name: ".config/b", code: " M" }] })
      key(Qt.Key_G, Qt.ShiftModifier)
      compare(args(), ["suggest", "--groups", "--", ".config/a", ".config/b"])
    }

    function test_checkpoint_shortcuts_need_the_changed_filter_data() {
      return [{ tag: "tracked", sub: 1 }, { tag: "untracked", sub: 2 }, { tag: "ignored", sub: 3 }]
    }

    function test_checkpoint_shortcuts_need_the_changed_filter(data) {
      openFilter(data.sub, [file(".config/a", filterNames[data.sub])])
      const started = MockBus.procs.length
      key(Qt.Key_C)
      key(Qt.Key_G)
      key(Qt.Key_G, Qt.ShiftModifier)
      compare(dash.composing, false)
      compare(MockBus.procs.length, started)
      // The button still works from every filter.
      compare(actionLabels().slice(0, 4), ["Checkpoint", "Push", "Pull", "Fetch"])
      click(button("Checkpoint"))
      compare(dash.composing, true)
    }

    function test_shortcuts_wait_while_busy() {
      click(button("Fetch"))
      compare(args(), ["fetch"])
      key(Qt.Key_C)
      key(Qt.Key_P)
      compare(dash.composing, false)
      compare(MockBus.procs.length, 1)
      compare(button("Push").enabled, false)
    }

    // Push and pull

    function test_p_previews_then_pushes_data() {
      return [
        { tag: "one commit", data: { ahead: 1, upstream: "origin/main" }, text: "Push 1 local commit on main to origin/main?" },
        { tag: "several commits", data: { ahead: 3, upstream: "origin/main" }, text: "Push 3 local commits on main to origin/main?" },
        { tag: "remote branch is gone", data: { ahead: 2, upstream: "origin/main", dest_absent: true },
          text: "Remote branch main is absent. Publish 2 local commits on main?" },
        { tag: "new branch", data: { ahead: 2, upstream: "" }, text: "Publish main and set its upstream branch on origin?" }
      ]
    }

    function test_p_previews_then_pushes(data) {
      key(Qt.Key_P)
      compare(args(), ["push", "--dry-run"])
      reply(Object.assign({ action: "push", branch: "main", review_token: token }, data.data))
      verify(shown(data.text))
      // Nothing was flagged, so there is no delay.
      compare(dash.confirmLocked, false)
      confirm(["push"])
      compare(host.fetching, true)
      reply({})
      compare(host.fetching, false)
      tryVerify(function() { return host.refreshCount > 0 }, 500)
    }

    function test_push_shortcut_works_on_every_filter() {
      for (let sub = 1; sub < 4; sub++) {
        openFilter(sub, [])
        key(Qt.Key_P)
        compare(args(), ["push", "--dry-run"])
        last().finish(1)
        wait(5)
        key(Qt.Key_Escape)
      }
    }

    function test_pull_that_is_up_to_date_data() {
      return [
        { tag: "upstream", data: { upstream: "origin/main" }, text: "Already up to date with origin/main." },
        { tag: "nested status", data: { status: { upstream: "origin/work" } }, text: "Already up to date with origin/work." },
        { tag: "no upstream", data: {}, text: "Already up to date with origin." }
      ]
    }

    function test_pull_that_is_up_to_date(data) {
      click(button("Pull"))
      compare(args(), ["pull", "--dry-run"])
      reply(Object.assign({ action: "noop" }, data.data))
      verify(shown(data.text))
      compare(dash.pending, null)
      compare(dash.actions, ["back"])
      compare(host.refreshCount, 1)
      key(Qt.Key_Return)
      compare(dash.detail, "")
      verify(row(".config/a"))
    }

    function test_pull_confirmation_shows_incoming_warnings() {
      click(button("Pull"))
      reply({ action: "pull", branch: "main", files: [".config/x", ".config/y"], review_token: token,
        warnings: ["Incoming .config/x runs at login."], notes: ["2 commits"] })
      verify(shown("Fast-forward main with these incoming files?\n\n.config/x\n.config/y"))
      verify(shown("Incoming .config/x runs at login."))
      verify(shown("2 commits"))
      compare(dash.confirmLocked, true)
      compare(dash.focusedAction, "cancel")
      confirm(["pull"])
      reply({})
    }

    function test_pull_failure_shows_the_reason() {
      click(button("Pull"))
      replyError({ what: "Local changes block this pull.", todo: "Create a checkpoint first." })
      verify(shown("Local changes block this pull."))
      verify(shown("Create a checkpoint first."))
      key(Qt.Key_Escape)
      verify(row(".config/a"))
    }

    // Diff, details, and discard

    function test_d_shows_the_diff() {
      key(Qt.Key_Down)
      key(Qt.Key_D)
      compare(args(), ["diff", "--", ".config/b"])
      reply("-old\n+new")
      verify(shown("-old\n+new"))
      compare(dash.actions, ["back"])
      key(Qt.Key_Escape)
      compare(dash.detail, "")
      compare(dash.list.currentIndex, 1)
      key(Qt.Key_D)
      reply("")
      verify(shown("No differences"))
      key(Qt.Key_Escape)
      key(Qt.Key_D)
      reply("+new", { truncated: true, omitted_bytes: 99 })
      verify(shown("+new\n\nOutput truncated in panel (99 bytes omitted). Run omasync in the terminal for full output."))
    }

    function test_enter_opens_file_actions() {
      key(Qt.Key_Return)
      compare(dash.item.name, ".config/a")
      verify(shown(".config/a"))
      compare(actionLabels(), ["Back", "View diff", "Open in editor", "Stage", "Restore from HEAD"])
      compare(dash.focusedAction, "diff")
      key(Qt.Key_Return)
      compare(args(), ["diff", "--", ".config/a"])
      reply("+x")
      key(Qt.Key_Escape)
      // One step at a time: the diff, then the file.
      verify(dash.item)
      key(Qt.Key_Escape)
      compare(dash.item, null)
      compare(host.closed, false)
    }

    function test_file_actions_run_without_a_review_data() {
      return [
        { tag: "stage", name: ".config/a", label: "Stage", args: ["stage", "--", ".config/a"] },
        { tag: "unstage", name: ".config/b", label: "Unstage", args: ["unstage", "--", ".config/b"] },
        { tag: "edit", name: ".config/a", label: "Open in editor", args: ["edit", "--", ".config/a"] }
      ]
    }

    function test_file_actions_run_without_a_review(data) {
      click(row(data.name))
      click(button(data.label))
      compare(args(), data.args)
      reply({})
      compare(dash.item, null)
      tryVerify(function() { return host.refreshCount > 0 }, 500)
    }

    function test_discard_asks_first() {
      click(row(".config/a"))
      click(button("Restore from HEAD"))
      compare(args(), ["discard", "--dry-run", "--", ".config/a"])
      reply({ action: "discard", files: [".config/a"], review_token: token })
      verify(shown("Confirm this operation?"))
      verify(shown("discard -- .config/a"))
      // Losing edits always takes a moment, even without a warning.
      compare(dash.confirmLocked, true)
      const started = MockBus.procs.length
      key(Qt.Key_Escape)
      compare(dash.pending, null)
      compare(MockBus.procs.length, started)
      compare(dash.item.name, ".config/a")
      click(button("Restore from HEAD"))
      reply({ action: "discard", files: [".config/a"], review_token: token })
      confirm(["discard", "--", ".config/a"])
      reply({})
      compare(dash.item, null)
    }

    function test_discard_failure_returns_to_the_file() {
      click(row(".config/a"))
      click(button("Restore from HEAD"))
      reply({ action: "discard", files: [".config/a"], review_token: token })
      confirm(["discard", "--", ".config/a"])
      replyError({ what: "The file changed after the review.", todo: "Review it again." })
      verify(shown("The file changed after the review."))
      key(Qt.Key_Escape)
      compare(dash.item.name, ".config/a")
    }

    // Selection

    function test_space_selects_and_escape_clears_first() {
      key(Qt.Key_Space)
      compare(dash.selected, [".config/a"])
      verify(shown("1 selected"))
      verify(shown("✓", row(".config/a")))
      key(Qt.Key_Down)
      key(Qt.Key_Space)
      verify(shown("2 selected"))
      key(Qt.Key_Space)
      compare(dash.selected, [".config/a"])
      click(row(".config/c"), Qt.ControlModifier)
      compare(dash.selected, [".config/a", ".config/c"])
      compare(dash.item, null)
      compare(actionLabels(), ["Checkpoint", "Stage", "Unstage"])
      key(Qt.Key_Escape)
      compare(dash.selected, [])
      compare(host.closed, false)
      key(Qt.Key_Escape)
      compare(host.closed, true)
    }

    function test_changed_batch_actions() {
      key(Qt.Key_Space)
      key(Qt.Key_Down)
      key(Qt.Key_Down)
      key(Qt.Key_Space)
      click(button("Checkpoint"))
      compare(dash.composing, true)
      // The selection wins over what is staged.
      verify(shown("2 of 3 selected"))
      key(Qt.Key_Escape)
      compare(dash.selected, [".config/a", ".config/c"])
      click(button("Stage"))
      compare(args(), ["stage", "--", ".config/a", ".config/c"])
      reply({})
      compare(dash.selected, [])
    }

    function test_batch_actions_data() {
      return [
        { tag: "untrack", sub: 1, actions: ["Untrack, keep local", "Untrack and ignore"], label: "Untrack, keep local", action: "untrack",
          text: "untrack -- .config/a .config/b" },
        { tag: "untrack and ignore", sub: 1, label: "Untrack and ignore", action: "untrack-ignore", locked: true,
          text: "Keep the local file, stop tracking it, and add it to .gitignore\n\n.config/a\n.config/b" },
        { tag: "ignore", sub: 2, actions: ["Track", "Ignore"], label: "Ignore", action: "ignore", text: "ignore -- .config/a .config/b" },
        { tag: "unignore", sub: 3, actions: ["Unignore"], label: "Unignore", action: "unignore", text: "unignore -- .config/a .config/b" }
      ]
    }

    function test_batch_actions(data) {
      const code = filterNames[data.sub]
      openFilter(data.sub, [file(".config/a", code), file(".config/b", code), file(".config/c", code)])
      click(row(".config/a"), Qt.ControlModifier)
      click(row(".config/b"), Qt.ControlModifier)
      if (data.actions) compare(actionLabels().slice(0, data.actions.length), data.actions)
      click(button(data.label))
      compare(args(), [data.action, "--dry-run", "--", ".config/a", ".config/b"])
      reply({ action: data.action, files: [".config/a", ".config/b"], review_token: token })
      verify(shown(data.text))
      compare(dash.confirmLocked, !!data.locked)
      key(Qt.Key_Escape)
      compare(dash.selected, [".config/a", ".config/b"])
      click(button(data.label))
      reply({ action: data.action, files: [".config/a", ".config/b"], review_token: token })
      confirm([data.action, "--", ".config/a", ".config/b"])
      reply({})
      compare(dash.selected, [])
      tryVerify(function() { return liveProcs().length === 1 }, 500)
      compare(args().slice(0, 2), ["file-page", code])
      reply(listing([file(".config/c", code)]))
      verify(row(".config/c"))
    }

    function test_untracked_files_are_added_without_a_review() {
      openFilter(2, [file(".config/a", "untracked"), file(".config/b", "untracked")])
      key(Qt.Key_Space)
      click(button("Track"))
      compare(args(), ["add", "--", ".config/a"])
      reply({})
    }

    function test_which_folders_can_be_selected_data() {
      return [
        { tag: "tracked", sub: 1, more: {}, ok: false },
        { tag: "untracked", sub: 2, more: { can_ignore: true }, ok: true, actions: ["Ignore"] },
        { tag: "untracked .config", sub: 2, more: { can_ignore: false }, ok: false },
        { tag: "ignored by its own rule", sub: 3, more: { rule: ".gitignore:1:/x/" }, ok: true },
        { tag: "ignored without a rule", sub: 3, more: {}, ok: false },
        { tag: "partly ignored", sub: 3, more: { rule: "x", partial: true }, ok: false },
        { tag: "protected", sub: 3, more: { rule: "x", protected: true }, ok: false }
      ]
    }

    function test_which_folders_can_be_selected(data) {
      openFilter(data.sub, [folder(".config/app", filterNames[data.sub], data.more)])
      key(Qt.Key_Space)
      compare(dash.selected, data.ok ? [".config/app/"] : [])
      // Track works on files only.
      if (data.actions) compare(actionLabels(), data.actions)
    }

    // Folders

    function test_folders_open_and_step_up_data() {
      return [{ tag: "tracked", sub: 1 }, { tag: "untracked", sub: 2 }, { tag: "ignored", sub: 3 }]
    }

    function test_folders_open_and_step_up(data) {
      const view = filterNames[data.sub]
      openFilter(data.sub, [folder(".config", view), file(".bashrc", view)])
      compare(dash.browsingFolder, false)
      key(Qt.Key_Return)
      compare(args(), ["file-page", view, "0", "--", "", ".config"])
      reply(listing([folder(".config/app", view), file(".config/a", view)], { folder: { path: ".config", rule: "some rule" } }))
      verify(shown("~/.config/"))
      compare(shown("~/.config/").tip, "some rule")
      // Names inside a folder are short, and the full path is in the tooltip.
      compare(shown("a", row(".config/a")).tip, ".config/a")
      click(row(".config/app/"))
      compare(args(), ["file-page", view, "0", "--", "", ".config/app"])
      reply(listing([]))
      verify(shown("~/.config/app/"))
      verify(shown("Empty folder"))
      key(Qt.Key_Backspace)
      compare(args(), ["file-page", view, "0", "--", "", ".config"])
      reply(listing([file(".config/a", view)]))
      click(button("Up one folder"))
      compare(args(), ["file-page", view, "0", "--", ""])
      reply(listing([folder(".config", view)]))
      compare(dash.browsingFolder, false)
      // Backspace has nowhere to go from the top, and never closes the panel.
      const started = MockBus.procs.length
      key(Qt.Key_Backspace)
      compare(MockBus.procs.length, started)
      compare(host.closed, false)
    }

    function test_escape_steps_out_of_folders_then_closes() {
      openFilter(1, [folder(".config", "tracked")])
      key(Qt.Key_Return)
      reply(listing([file(".config/a", "tracked")]))
      key(Qt.Key_Escape)
      compare(dash.folder, "")
      compare(host.closed, false)
      reply(listing([folder(".config", "tracked")]))
      key(Qt.Key_Escape)
      compare(host.closed, true)
    }

    function test_mouse_back_and_forward_through_folders() {
      openFilter(1, [folder(".config", "tracked")])
      click(row(".config/"))
      reply(listing([folder(".config/app", "tracked")]))
      click(row(".config/app/"))
      reply(listing([]))
      const expected = [[Qt.BackButton, ".config"], [Qt.BackButton, ""], [Qt.ForwardButton, ".config"], [Qt.ForwardButton, ".config/app"]]
      for (let i = 0; i < expected.length; i++) {
        mouseClick(dash, 250, 300, expected[i][0])
        compare(dash.folder, expected[i][1])
        reply(listing([folder(".config/other", "tracked")]))
      }
      mouseClick(dash, 250, 300, Qt.BackButton)
      reply(listing([folder(".config/other", "tracked")]))
      // Opening another folder drops the forward history.
      click(row(".config/other/"))
      reply(listing([]))
      mouseClick(dash, 250, 300, Qt.ForwardButton)
      compare(dash.folder, ".config/other")
    }

    function test_folder_badges_and_protected_folders() {
      openFilter(3, [folder(".cache", "ignored", { count: 7, partial: true }), folder(".local", "ignored", { count: 3, rule: "x" }),
                     folder(".ssh", "ignored", { protected: true, rule: "x" })])
      verify(shown("7 ignored", row(".cache/")))
      compare(shown("\u{F0256}", row(".cache/")).tip, "Contains ignored and other files")
      compare(shown("\u{F024B}", row(".local/")).tip, "Ignored folder")
      verify(shown("Protected", row(".ssh/")))
      compare(shown("\u{F024B}", row(".ssh/")).tip, "Protected folder")
      // A protected folder opens its details, never its contents.
      const started = MockBus.procs.length
      click(row(".ssh/"))
      compare(MockBus.procs.length, started)
      compare(dash.folder, "")
      compare(dash.actions, ["back"])
    }

    function test_folder_wide_rules_step_up_when_done_data() {
      return [
        { tag: "ignore", sub: 2, info: { can_ignore: true }, label: "Ignore folder", action: "ignore", text: "ignore -- .config/app/" },
        { tag: "ignore the rest", sub: 2, info: { can_ignore: true, partial: true }, label: "Ignore untracked files in folder", action: "ignore",
          text: "Ignore all untracked files in .config/app/ while keeping tracked files tracked?" },
        { tag: "unignore", sub: 3, info: { can_unignore: true }, label: "Unignore folder", action: "unignore", text: "unignore -- .config/app/" },
        { tag: "unignore the rest", sub: 3, info: { can_unignore: true, partial: true }, label: "Unignore folder", action: "unignore",
          text: "Remove the folder-wide ignore rule on .config/app/ and reveal ignored files in Untracked?" }
      ]
    }

    function test_folder_wide_rules_step_up_when_done(data) {
      const view = filterNames[data.sub]
      openFilter(data.sub, [folder(".config/app", view)])
      key(Qt.Key_Return)
      reply(listing([file(".config/app/a", view)], { folder: data.info }))
      compare(actionLabels()[0], data.label)
      click(button(data.label))
      compare(args(), [data.action, "--dry-run", "--", ".config/app"])
      const preview = { action: data.action, files: [".config/app/"], review_token: token }
      reply(preview)
      verify(shown(data.text))
      // Changing your mind stays in the folder.
      key(Qt.Key_Escape)
      compare(dash.folder, ".config/app")
      click(button(data.label))
      reply(preview)
      confirm([data.action, "--", ".config/app/"])
      reply({})
      tryCompare(dash, "folder", ".config")
      tryVerify(function() { return liveProcs().length === 1 }, 500)
      compare(args(), ["file-page", view, "0", "--", "", ".config"])
      reply(listing([file(".config/z", view)]))
      verify(row(".config/z"))
      compare(dash.problem, "")
      compare(dash.pending, null)
    }

    function test_failed_folder_ignore_stays_in_the_folder() {
      openFilter(2, [folder(".config/app", "untracked")])
      key(Qt.Key_Return)
      reply(listing([file(".config/app/a", "untracked")], { folder: { can_ignore: true } }))
      click(button("Ignore folder"))
      reply({ action: "ignore", files: [".config/app/"], review_token: token })
      confirm(["ignore", "--", ".config/app/"])
      replyError({ what: "Cannot write .gitignore." })
      wait(20)
      compare(dash.folder, ".config/app")
      verify(shown("Cannot write .gitignore."))
      tryVerify(function() { return liveProcs().length === 1 }, 500)
      reply(listing([file(".config/app/a", "untracked")], { folder: { can_ignore: true } }))
      // A later change in the same folder does not step up either.
      key(Qt.Key_Escape)
      key(Qt.Key_Space)
      click(button("Track"))
      reply({})
      wait(20)
      compare(dash.folder, ".config/app")
    }

    // Pages

    function pageButtons() { return [button("Previous page"), button("Next page")] }

    function test_single_page_hides_the_page_buttons_data() {
      return [{ tag: "tracked", sub: 1 }, { tag: "untracked", sub: 2 }, { tag: "ignored", sub: 3 }]
    }

    function test_single_page_hides_the_page_buttons(data) {
      openFilter(data.sub, many(3, filterNames[data.sub]))
      verify(!button("Previous page"))
      verify(!button("Next page"))
      compare(dash.actions.indexOf("previous"), -1)
      verify(!find(function(o) { return o.visible && typeof o.text === "string" && o.text.indexOf("Page ") === 0 }))
    }

    function test_page_buttons_follow_the_position() {
      openFilter(1, many(250, "tracked"), { more: true, total: 600 })
      verify(shown("Page 1 of 3"))
      compare(pageButtons().map(function(b) { return b.enabled }), [false, true])
      const started = MockBus.procs.length
      click(button("Previous page"))
      compare(MockBus.procs.length, started)
      dash.list.currentIndex = 40
      click(button("Next page"))
      compare(args(), ["file-page", "tracked", "250", "--", ""])
      reply(listing(many(250, "tracked"), { more: true, total: 600 }))
      compare(dash.list.currentIndex, 0)
      verify(shown("Page 2 of 3"))
      compare(pageButtons().map(function(b) { return b.enabled }), [true, true])
      click(button("Next page"))
      compare(args(), ["file-page", "tracked", "500", "--", ""])
      reply(listing(many(100, "tracked"), { total: 600 }))
      verify(shown("Page 3 of 3"))
      compare(pageButtons().map(function(b) { return b.enabled }), [true, false])
      click(button("Next page"))
      compare(dash.offset, 500)
      click(button("Previous page"))
      compare(args(), ["file-page", "tracked", "250", "--", ""])
      reply(listing(many(250, "tracked"), { more: true, total: 600 }))
      verify(shown("Page 2 of 3"))
      // Without a total, only the current page is known.
      dash.refresh()
      reply(listing(many(250, "tracked"), { more: true, total: 0 }))
      verify(shown("Page 2"))
    }

    function test_page_keys_keep_the_folder() {
      openFilter(2, [folder(".config", "untracked")])
      key(Qt.Key_Return)
      reply(listing(many(250, "untracked"), { more: true, total: 300 }))
      key(Qt.Key_Backtab, Qt.ShiftModifier)
      compare(dash.focusedAction, "next")
      key(Qt.Key_Return)
      compare(args(), ["file-page", "untracked", "250", "--", "", ".config"])
      reply(listing(many(50, "untracked"), { total: 300 }))
      verify(shown("Page 2 of 2"))
      // Stepping up starts at the first page again.
      key(Qt.Key_Backspace)
      compare(args(), ["file-page", "untracked", "0", "--", ""])
    }

    function test_vanished_page_returns_to_the_first() {
      openFilter(1, many(250, "tracked"), { more: true, total: 251 })
      click(button("Next page"))
      reply(listing([file(".config/last", "tracked")], { total: 251 }))
      key(Qt.Key_R)
      compare(args(), ["file-page", "tracked", "250", "--", ""])
      reply(listing([]))
      compare(args(), ["file-page", "tracked", "0", "--", ""])
      reply(listing(many(2, "tracked")))
      compare(dash.entries.length, 2)
      compare(dash.offset, 0)
    }

    function test_truncated_ignored_search_says_so() {
      openFilter(3, [folder(".cache", "ignored")])
      search("log")
      reply(listing(many(250, "ignored"), { more: true, total: 750, truncated: true }))
      const text = shown("Page 1 of 3+ (narrow search)")
      verify(text)
      compare(text.tip, "Non-.cache/ matches shown first; refine search for more")
      click(button("Next page"))
      compare(args(), ["file-page", "ignored", "250", "--", "log"])
      reply(listing(many(250, "ignored"), { more: true, total: 750, truncated: true }))
      verify(shown("Page 2 of 3+ (narrow search)"))
    }

    // Search

    function searchField() {
      return find(function(o) { return o.visible && o.pasteError !== undefined && o.hint === "Search…" })
    }

    function search(text) {
      key(Qt.Key_Slash)
      verify(searchField().activeFocus)
      const started = MockBus.procs.length
      type(text)
      compare(searchField().text, text)
      tryVerify(function() { return MockBus.procs.length === started + 1 }, 1000)
    }

    function test_changed_search_filters_without_a_request() {
      click(button("Search this list (/)"))
      type("b")
      compare(dash.list.count, 1)
      verify(row(".config/b"))
      type("zz")
      verify(shown("No matching files"))
      wait(220)
      compare(MockBus.procs.length, 0)
      // Backspace edits the text here.
      key(Qt.Key_Backspace)
      key(Qt.Key_Backspace)
      compare(searchField().text, "b")
      key(Qt.Key_Return)
      verify(dash.activeFocus)
      // A checkpoint from here covers only the matches.
      key(Qt.Key_C)
      verify(shown("1 of 3 selected"))
    }

    function test_shortcut_letters_type_into_the_search() {
      key(Qt.Key_Slash)
      type("cgpdr 2?")
      compare(searchField().text, "cgpdr 2?")
      compare(dash.composing, false)
      compare(dash.helpOpen, false)
      compare(dash.sub, 0)
      compare(dash.selected, [])
      compare(MockBus.procs.length, 0)
      key(Qt.Key_Escape)
      compare(dash.searching, false)
      compare(dash.query, "")
      compare(dash.list.count, 3)
      compare(host.closed, false)
    }

    function test_paged_search_waits_for_typing_to_pause_data() {
      return [{ tag: "tracked", sub: 1 }, { tag: "untracked", sub: 2 }, { tag: "ignored", sub: 3 }]
    }

    function test_paged_search_waits_for_typing_to_pause(data) {
      const view = filterNames[data.sub]
      openFilter(data.sub, many(2, view))
      const started = MockBus.procs.length
      key(Qt.Key_Slash)
      type("Foo")
      // The old rows are gone at once, and one request covers all three letters.
      compare(dash.entries.length, 0)
      compare(MockBus.procs.length, started)
      tryVerify(function() { return MockBus.procs.length === started + 1 }, 1000)
      compare(args(), ["file-page", view, "0", "--", "foo"])
      verify(shown("Working…"))
      reply(listing([file(".config/foo", view)]))
      verify(row(".config/foo"))
      // The clear button reloads the whole list.
      const field = searchField()
      const before = MockBus.procs.length
      click(field)
      mouseClick(field, field.width - 10, field.height / 2)
      compare(field.text, "")
      verify(field.activeFocus)
      tryVerify(function() { return MockBus.procs.length === before + 1 }, 1000)
      compare(args(), ["file-page", view, "0", "--", ""])
      reply(listing(many(2, view)))
      compare(dash.entries.length, 2)
    }

    function test_reply_to_an_older_search_is_dropped() {
      openFilter(3, [])
      search("fo")
      const older = last()
      type("o")
      older.emitStdout(JSON.stringify({ v: 1, ok: true, data: listing([file(".config/fo", "ignored")]) }))
      older.finish(0)
      wait(5)
      compare(dash.entries.length, 0)
      tryVerify(function() { return liveProcs().length === 1 }, 1000)
      compare(args(), ["file-page", "ignored", "0", "--", "foo"])
      reply(listing([file(".config/foo", "ignored")]))
      verify(row(".config/foo"))
      verify(!row(".config/fo"))
    }

    function test_search_inside_a_folder_shows_full_paths() {
      openFilter(1, [folder(".config", "tracked")])
      key(Qt.Key_Return)
      reply(listing([file(".config/a", "tracked")]))
      search("a")
      compare(args(), ["file-page", "tracked", "0", "--", "a", ".config"])
      reply(listing([file(".config/a", "tracked")]))
      verify(shown(".config/a", row(".config/a")))
      // Escape leaves the search first and the folder second.
      key(Qt.Key_Escape)
      compare(dash.folder, ".config")
      tryVerify(function() { return liveProcs().length === 1 }, 1000)
      reply(listing([file(".config/a", "tracked")]))
      verify(shown("a", row(".config/a")))
      key(Qt.Key_Escape)
      compare(dash.folder, "")
    }

    function test_search_paste_error_shows_in_the_status_line() {
      key(Qt.Key_Slash)
      keyClick(Qt.Key_V, Qt.ControlModifier)
      last().emitStdout('{"failure":"Clipboard has no text."}')
      last().finish(1)
      verify(shown("Clipboard has no text."))
      type("a")
      verify(!shown("Clipboard has no text."))
    }

    // Loading ignored files

    function test_ignored_list_loads_and_reports_empty_results() {
      key(Qt.Key_4)
      compare(args(), ["file-page", "ignored", "0", "--", ""])
      verify(shown("Working…"))
      verify(!shown("No ignored files"))
      reply(listing([folder(".cache", "ignored", { partial: true }), file(".config/app.log", "ignored", { rule: ".gitignore:1:*.log" })]))
      compare(dash.list.count, 2)
      verify(!shown("Working…"))
      compare(actionLabels().slice(-1), ["Open .gitignore in editor"])
      search("nothing")
      compare(args(), ["file-page", "ignored", "0", "--", "nothing"])
      reply(listing([]))
      verify(shown("No matching files"))
      key(Qt.Key_Escape)
      tryVerify(function() { return liveProcs().length === 1 }, 1000)
      reply(listing([]))
      verify(shown("No ignored files"))
    }

    function test_empty_lists_data() {
      return [{ tag: "tracked", sub: 1, text: "No tracked files" }, { tag: "untracked", sub: 2, text: "No untracked files" },
              { tag: "ignored", sub: 3, text: "No ignored files" }]
    }

    function test_empty_lists(data) {
      openFilter(data.sub, [])
      verify(shown(data.text))
      key(Qt.Key_Return)
      key(Qt.Key_Space)
      key(Qt.Key_D)
      compare(dash.item, null)
      compare(dash.selected, [])
    }

    function test_ignored_load_failure_can_be_retried() {
      key(Qt.Key_4)
      replyError({ what: "git output exceeded limit.", todo: "Narrow the search." })
      verify(shown("git output exceeded limit."))
      key(Qt.Key_Escape)
      key(Qt.Key_R)
      compare(args(), ["file-page", "ignored", "0", "--", ""])
      reply(listing([file(".config/app.log", "ignored")]))
      verify(row(".config/app.log"))
    }

    function test_quick_filter_changes_load_only_the_last_one() {
      key(Qt.Key_2)
      key(Qt.Key_3)
      key(Qt.Key_4)
      compare(MockBus.procs.length, 1)
      reply(listing([file(".config/tracked", "tracked")]))
      compare(dash.entries.length, 0)
      tryVerify(function() { return liveProcs().length === 1 }, 500)
      compare(MockBus.procs.length, 2)
      compare(args(), ["file-page", "ignored", "0", "--", ""])
      reply(listing([file(".config/app.log", "ignored")]))
      verify(row(".config/app.log"))
    }

    function test_ignored_file_actions_and_rule() {
      openFilter(3, [file(".config/app.log", "ignored", { rule: ".gitignore:1:*.log" })])
      click(row(".config/app.log"))
      verify(shown(".gitignore:1:*.log"))
      compare(actionLabels(), ["Back", "Unignore"])
      key(Qt.Key_Escape)
      click(button("Open .gitignore in editor"))
      compare(args(), ["edit", "--", ".gitignore"])
      reply({})
    }

    function test_file_actions_by_filter_data() {
      return [
        { tag: "tracked", sub: 1, actions: ["Back", "Open in editor", "History", "Untrack, keep local", "Untrack and ignore"] },
        { tag: "untracked", sub: 2, actions: ["Back", "Open in editor", "Track", "Ignore"] }
      ]
    }

    function test_file_actions_by_filter(data) {
      openFilter(data.sub, [file(".config/a", filterNames[data.sub], { owner_only: true })])
      compare(shown("0600", row(".config/a")).tip, "Owner-only permissions (0600)")
      key(Qt.Key_Return)
      compare(actionLabels(), data.actions)
    }

    function test_file_history() {
      openFilter(1, [file(".config/a", "tracked")])
      key(Qt.Key_Return)
      // The History tab has the same name, but no icon.
      click(find(function(o) { return o.visible && o.icon && o.label === "History" }))
      compare(args(), ["history", "--", ".config/a"])
      reply([{ id: "a".repeat(40), time: 1700000000, name: "First" }])
      verify(dash.detail.endsWith("  First"))
      key(Qt.Key_Escape)
      compare(dash.item.name, ".config/a")
      compare(dash.tab, 0)
    }

    // No repository yet

    function test_setup_row_opens_the_wizard_data() {
      return [
        { tag: "Enter", run: function() { key(Qt.Key_Return) } },
        { tag: "row", run: function() { click(find(function(o) { return o.visible && o.entry && o.entry.key === "setup" && o.activated })) } },
        { tag: "button", run: function() { click(button("Connect a repository")) } }
      ]
    }

    function test_setup_row_opens_the_wizard(data) {
      host.applySummary({ ready: false, configured: false, files: [] })
      verify(shown("Connect a repository"))
      verify(shown("Choose an existing repository or create one in the setup wizard."))
      compare(dash.actions, ["setup"])
      // There is nothing to filter, push, or save yet.
      verify(!button("Tracked"))
      key(Qt.Key_2)
      key(Qt.Key_C)
      key(Qt.Key_P)
      key(Qt.Key_Space)
      compare(dash.sub, 0)
      compare(dash.composing, false)
      compare(MockBus.procs.length, 0)
      data.run()
      compare(Quickshell.detachedCalls, [["xdg-terminal-exec", "-e", "/fake/omasync", "--terminal", "setup"]])
      compare(host.closed, true)
    }

    // Timer warning

    function test_timer_warning_data() {
      return [
        { tag: "inactive", timer: { state: "inactive", active_state: "inactive" }, text: "Background timer is not active.",
          todo: "Click to enable.", args: ["timer", "enable"] },
        { tag: "missing", timer: { state: "inactive", active_state: "not-found", reason: "missing" },
          text: "Background timer unit is not installed.", todo: "Click to run omasync setup in a terminal.", terminal: ["setup"] },
        { tag: "failed check", timer: { state: "error", reason: "service_failed", result: "exit-code" },
          text: "Last background check failed (exit-code).", todo: "Click to inspect in a terminal.", terminal: ["timer", "status"] },
        { tag: "failed timer", timer: { state: "error", reason: "timer_failed", active_state: "failed" },
          text: "Background timer failed (failed).", todo: "Click to inspect in a terminal.", terminal: ["timer", "status"] }
      ]
    }

    function test_timer_warning(data) {
      summary({ timer: data.timer })
      verify(shown(data.todo))
      click(shown(data.text))
      if (data.terminal) {
        compare(MockBus.procs.length, 0)
        compare(Quickshell.detachedCalls, [["xdg-terminal-exec", "-e", "/fake/omasync", "--terminal"].concat(data.terminal)])
        compare(host.closed, true)
        return
      }
      compare(args(), data.args)
      compare(Quickshell.detachedCalls, [])
      // A second click while it runs does nothing.
      click(shown(data.text))
      compare(MockBus.procs.length, 1)
      reply({ state: "active", next_in_seconds: 120 })
      summary({ timer: { state: "active", next_in_seconds: 120 } })
      verify(!shown(data.text))
    }

    function test_timer_warning_shows_only_on_changed() {
      const text = "Background timer is not active."
      const states = [{ state: "active", next_in_seconds: 60 }, { state: "unavailable" }, undefined]
      for (let i = 0; i < states.length; i++) {
        summary({ timer: states[i] })
        compare(dash.hasTimerWarning, false)
      }
      summary({ timer: { state: "inactive", active_state: "inactive" } })
      verify(shown(text))
      openFilter(1, [])
      verify(!shown(text))
      click(button("Changed"))
      verify(shown(text))
      key(Qt.Key_Return)
      verify(!shown(text))
    }
  }
}

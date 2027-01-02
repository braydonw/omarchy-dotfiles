import QtQuick
import QtTest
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
    name: "Checkpoint"
    dash: page
    host: fakeHost
    words: translations
    property var review: null
    property var message: null

    readonly property string token: "f".repeat(64)
    readonly property string bindings: ".config/hypr/bindings.lua"
    readonly property string editor: ".config/nvim/init.lua"
    readonly property string style: ".config/waybar/style.css"
    readonly property string binary: ".config/app/icon.bin"
    readonly property var baseFiles: [
      { name: bindings, code: " M" }, { name: editor, code: " M" }, { name: style, code: " M" }, { name: binary, code: "A " }
    ]
    readonly property string staleText: "Selected files changed after grouping. Review or regenerate the message, then create the checkpoint again."
    readonly property string changedText: "Selection or message changed during review. Create the checkpoint again."

    function summary(more) {
      host.applySummary(Object.assign({
        ready: true, configured: true, branch: "main", upstream: "origin/main", profile: "desktop",
        ahead: 0, behind: 0, checked: 1700000000, error: "", files: baseFiles
      }, more || {}))
      wait(5)
    }

    function initTestCase() {
      review = find(function(o) { return typeof o.skipGroup === "function" })
      message = find(function(o) { return o.pasteError !== undefined }, review)
      verify(review)
      verify(message)
    }

    function init() {
      MockBus.reset()
      summary()
      dash.visible = true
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

    function row(name, parent) {
      return find(function(o) { return o.visible && o.entry && o.entry.name === name && o.activated }, parent)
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

    function click(item) {
      verify(item, "nothing to click")
      settle(item)
      mouseClick(item, item.width / 2, item.height / 2)
      wait(1)
    }

    function type(text) { for (let i = 0; i < text.length; i++) keyClick(text[i]) }

    // Open the review with plain edits, so every file starts selected.
    function compose(names) {
      summary({ files: names.map(function(n) { return { name: n, code: " M" } }) })
      key(Qt.Key_C)
      compare(dash.composing, true)
      compare(review.picked, names)
    }

    function fileArgs(names, subject) { return ["checkpoint-files", "--dry-run", "--", subject || ""].concat(names) }

    function preview(names, more) {
      const oids = {}
      for (let i = 0; i < names.length; i++) oids[names[i]] = "100644:" + names[i]
      reply(Object.assign({ action: "checkpoint-files", branch: "main", files: names, file_oids: oids, review_token: token,
                            warnings: [], notes: [] }, more || {}))
    }

    function waitForSave() {
      tryVerify(function() { return liveProcs().length === 1 && args(liveProcs()[0]).indexOf("--dry-run") < 0 }, 500)
    }

    // Checklist

    function test_initial_selection_data() {
      return [
        { tag: "staged files only", files: [[" M", "a"], ["M ", "b"], ["MM", "c"]], picked: ["b", "c"] },
        { tag: "everything when nothing is staged", files: [[" M", "a"], [" D", "b"]], picked: ["a", "b"] }
      ]
    }

    function test_initial_selection(data) {
      summary({ files: data.files.map(function(f) { return { name: f[1], code: f[0] } }) })
      key(Qt.Key_C)
      compare(review.picked, data.picked)
      verify(shown(data.picked.length + " of " + data.files.length + " selected"))
      compare(MockBus.procs.length, 0)
      verify(shown("Create checkpoint", review))
      verify(shown("Optional, leave blank for a local summary"))
    }

    function test_space_enter_click_and_a_change_the_selection() {
      compose(["a", "b", "c"])
      key(Qt.Key_Space)
      compare(review.picked, ["b", "c"])
      const mark = find(function(o) { return o.tip === "Space to select" }, row("a", review))
      verify(mark && mark.visible)
      key(Qt.Key_Down)
      compare(review.currentIndex, 1)
      key(Qt.Key_Return)
      compare(review.picked, ["c"])
      click(row("a", review))
      compare(review.picked, ["c", "a"])
      compare(mark.tip, "Selected (Space to deselect)")
      // A selects everything first, then nothing.
      key(Qt.Key_A)
      verify(shown("3 of 3 selected"))
      key(Qt.Key_A)
      verify(shown("0 of 3 selected"))
      compare(dash.composing, true)
    }

    function test_nothing_selected_cannot_be_saved() {
      compose(["a", "b"])
      key(Qt.Key_A)
      compare(review.canSave, false)
      const labels = ["Create checkpoint", "Create and push", "Generate commit message", "Group changes"]
      for (let i = 0; i < labels.length; i++) {
        compare(button(labels[i]).enabled, false)
        click(button(labels[i]))
      }
      key(Qt.Key_G)
      key(Qt.Key_Return, Qt.ControlModifier)
      key(Qt.Key_Return, Qt.ControlModifier | Qt.ShiftModifier)
      compare(MockBus.procs.length, 0)
      compare(dash.composing, true)
      compare(button("Cancel").enabled, true)
    }

    function test_live_changes_update_the_open_review() {
      compose(["a", "b", "c"])
      message.text = "Draft"
      summary({ files: [{ name: "b", code: " M" }, { name: "d", code: " M" }] })
      // New files show up unselected, and files that are gone leave the selection.
      compare(review.picked, ["b"])
      verify(shown("1 of 2 selected"))
      verify(row("d", review))
      compare(review.subject, "Draft")
    }

    // Keyboard

    function test_m_focuses_the_message_where_letters_are_text() {
      compose(["a", "b"])
      key(Qt.Key_M)
      verify(message.activeFocus)
      type("amg 1")
      compare(review.subject, "amg 1")
      compare(review.picked, ["a", "b"])
      compare(MockBus.procs.length, 0)
      key(Qt.Key_Escape)
      compare(dash.composing, false)
    }

    function test_leaving_the_message_lands_on_an_action_data() {
      return [
        { tag: "Tab", key: Qt.Key_Tab, mods: Qt.NoModifier, action: "confirm", label: "Create checkpoint" },
        { tag: "Enter", key: Qt.Key_Return, mods: Qt.NoModifier, action: "confirm", label: "Create checkpoint" },
        { tag: "Shift+Tab", key: Qt.Key_Backtab, mods: Qt.ShiftModifier, action: "cancel", label: "Cancel" }
      ]
    }

    function test_leaving_the_message_lands_on_an_action(data) {
      compose(["a"])
      key(Qt.Key_M)
      type("x")
      key(data.key, data.mods)
      verify(!message.activeFocus)
      compare(dash.focusedAction, data.action)
      compare(button(data.label).chosen, true)
      // Nothing is saved by leaving the field.
      compare(MockBus.procs.length, 0)
      key(Qt.Key_Return)
      if (data.action === "cancel") compare(dash.composing, false)
      else compare(args(), fileArgs(["a"], "x"))
    }

    function test_tab_cycles_through_the_review_actions() {
      compose(["a", "b"])
      const expected = ["cancel", "confirm", "publish", "cancel"]
      for (let i = 0; i < expected.length; i++) {
        key(Qt.Key_Tab)
        compare(dash.focusedAction, expected[i])
      }
      key(Qt.Key_Backtab, Qt.ShiftModifier)
      compare(dash.focusedAction, "publish")
      // Letters do not change the selection while an action has the focus.
      key(Qt.Key_Space)
      key(Qt.Key_A)
      compare(review.picked, ["a", "b"])
      key(Qt.Key_Down)
      compare(dash.focusedAction, "")
      key(Qt.Key_Space)
      compare(review.picked, ["a"])
    }

    function test_ctrl_enter_saves_from_anywhere_data() {
      return [
        { tag: "list", field: false, mods: Qt.ControlModifier, command: "checkpoint-files" },
        { tag: "message", field: true, mods: Qt.ControlModifier, command: "checkpoint-files" },
        { tag: "list and push", field: false, mods: Qt.ControlModifier | Qt.ShiftModifier, command: "checkpoint-push" },
        { tag: "message and push", field: true, mods: Qt.ControlModifier | Qt.ShiftModifier, command: "checkpoint-push" }
      ]
    }

    function test_ctrl_enter_saves_from_anywhere(data) {
      compose(["a", "b"])
      if (data.field) {
        key(Qt.Key_M)
        type("hi")
      }
      key(Qt.Key_Return, data.mods)
      compare(MockBus.procs.length, 1)
      compare(args(), [data.command, "--dry-run", "--", data.field ? "hi" : "", "a", "b"])
      // Nothing else starts until the preview returns.
      key(Qt.Key_Return, data.mods)
      compare(MockBus.procs.length, 1)
      compare(message.readOnly, true)
    }

    function test_escape_waits_for_a_running_preview() {
      compose(["a"])
      key(Qt.Key_Return, Qt.ControlModifier)
      key(Qt.Key_Escape)
      compare(dash.composing, true)
      replyError({ what: "Stop" })
      key(Qt.Key_Escape)
      compare(dash.composing, false)
    }

    // Message suggestions

    function hintShown(text) { return !!shown(text, message) }

    function test_suggestion_fills_an_empty_message() {
      compose(["a", "b"])
      key(Qt.Key_G)
      compare(args(), ["suggest", "--", "a", "b"])
      verify(hintShown("Generating…"))
      compare(button("Cancel generation").enabled, true)
      compare(button("Create checkpoint").enabled, false)
      // The selection must match what was sent.
      key(Qt.Key_Space)
      key(Qt.Key_A)
      compare(review.picked, ["a", "b"])
      reply("Update both files")
      compare(review.subject, "Update both files")
      verify(!hintShown("Generating…"))
      compare(button("Create checkpoint").enabled, true)
      compare(MockBus.procs.length, 1)
      // The button asks again and replaces an untouched suggestion.
      click(button("Generate commit message"))
      reply("Better message")
      compare(review.subject, "Better message")
    }

    function test_typed_message_wins_over_a_late_suggestion() {
      compose(["a"])
      key(Qt.Key_G)
      key(Qt.Key_M)
      type("mine")
      reply("Suggested")
      compare(review.subject, "mine")
      compare(review.error, "")
    }

    function test_failed_suggestion_keeps_the_typed_message_and_says_why_data() {
      return [{ tag: "typed", typed: "mine" }, { tag: "empty", typed: "" }]
    }

    function test_failed_suggestion_keeps_the_typed_message_and_says_why(data) {
      compose(["a", "b"])
      key(Qt.Key_G)
      key(Qt.Key_M)
      type(data.typed)
      replyError({ what: "OpenCode timed out.", failure: "OpenCode timed out. Try another model." })
      compare(review.subject, data.typed)
      verify(shown("OpenCode timed out. Try another model."))
      compare(review.picked, ["a", "b"])
      compare(dash.problem, "")
      // Saving by hand still works, and a new attempt clears the error.
      compare(button("Create checkpoint").enabled, true)
      click(button("Generate commit message"))
      compare(review.error, "")
      reply("Fresh")
      compare(review.subject, "Fresh")
    }

    function test_escape_cancels_only_the_suggestion() {
      compose(["a"])
      key(Qt.Key_G)
      const p = last()
      key(Qt.Key_Escape)
      compare(review.generating, false)
      compare(MockBus.signalsSent[0].sig, 15)
      compare(dash.composing, true)
      p.emitStdout(JSON.stringify({ v: 1, ok: true, data: "Late" }))
      p.finish(0)
      compare(review.subject, "")
      compare(review.error, "")
      key(Qt.Key_Escape)
      compare(dash.composing, false)
    }

    function test_leaving_the_review_drops_its_suggestion() {
      compose(["a"])
      key(Qt.Key_G)
      const p = last()
      click(button("Cancel generation"))
      key(Qt.Key_Escape)
      key(Qt.Key_C)
      p.emitStdout(JSON.stringify({ v: 1, ok: true, data: "From the last review" }))
      p.finish(0)
      compare(review.subject, "")
      compare(dash.composing, true)
    }

    // Saving

    function test_clean_preview_saves_without_another_question() {
      compose(["a", "b"])
      key(Qt.Key_M)
      type("msg")
      key(Qt.Key_Return, Qt.ControlModifier)
      preview(["a", "b"])
      compare(dash.pending, null)
      waitForSave()
      compare(args(), ["--expect-review", token, "checkpoint-files", "--", "msg", "a", "b"])
      compare(dash.composing, true)
      compare(dash.busy, true)
      const refreshes = host.refreshCount
      reply({ id: "abc1234", name: "msg" })
      compare(dash.composing, false)
      tryVerify(function() { return host.refreshCount > refreshes }, 500)
      compare(dash.browsing, true)
    }

    function test_flagged_preview_asks_first_data() {
      return [
        { tag: "0600 file", warnings: ["Owner-only files (0600): a"], notes: [], locked: true },
        { tag: "note only", warnings: [], notes: ["a is new"], locked: false }
      ]
    }

    function test_flagged_preview_asks_first(data) {
      compose(["a", "b"])
      message.text = "msg"
      key(Qt.Key_Return, Qt.ControlModifier)
      preview(["a", "b"], { warnings: data.warnings, notes: data.notes })
      compare(dash.composing, false)
      verify(shown("Create a checkpoint for these files?\n\na\nb"))
      verify(shown(data.warnings.concat(data.notes).join("")))
      compare(dash.confirmLocked, data.locked)
      compare(dash.focusedAction, "cancel")
      // Cancel returns to the review as it was.
      key(Qt.Key_Escape)
      compare(dash.composing, true)
      compare(review.subject, "msg")
      compare(review.picked, ["a", "b"])
      compare(MockBus.procs.length, 1)
      key(Qt.Key_Return, Qt.ControlModifier)
      preview(["a", "b"], { warnings: data.warnings, notes: data.notes })
      tryCompare(dash, "confirmLocked", false, 2000)
      click(button("Confirm"))
      compare(args(), ["--expect-review", token, "checkpoint-files", "--", "msg", "a", "b"])
      reply({ id: "abc1234" })
      compare(dash.composing, false)
      compare(dash.pending, null)
    }

    function pushPreview(more) {
      reply(Object.assign({ action: "checkpoint-push", branch: "main", ahead: 1, files: ["a"], file_oids: {}, review_token: token,
                            warnings: [], notes: [] }, more || {}))
    }

    function test_create_and_push_always_asks_data() {
      return [{ tag: "one", ahead: 1, text: "Create a checkpoint and push 1 outgoing commit on main?\n\na" },
              { tag: "several", ahead: 3, text: "Create a checkpoint and push 3 outgoing commits on main?\n\na" }]
    }

    function test_create_and_push_always_asks(data) {
      compose(["a"])
      click(button("Create and push"))
      pushPreview({ ahead: data.ahead })
      verify(shown(data.text))
      compare(dash.confirmLocked, false)
      click(button("Confirm"))
      compare(args(), ["--yes", "--expect-review", token, "checkpoint-push", "--", "", "a"])
      compare(host.fetching, true)
      reply({ id: "abc1234" })
      compare(dash.composing, false)
    }

    function test_create_and_push_to_unknown_visibility() {
      compose(["a"])
      click(button("Create and push"))
      pushPreview({ visibility: { requires_ack: true }, warnings: ["Could not verify repository visibility."] })
      verify(shown("Could not verify repository visibility."))
      compare(dash.actions, ["cancel", "acknowledgePush"])
      tryCompare(dash, "confirmLocked", false, 2000)
      click(button("Confirm visibility and push"))
      compare(args(), ["--yes", "--expect-review", token, "--allow-unknown-visibility", "checkpoint-push", "--", "", "a"])
      reply({ id: "abc1234" })
    }

    function test_preview_failures_stay_in_the_review_data() {
      return [
        { tag: "error", send: function() { replyError({ failure: "Possible credential detected in a." }) }, text: "Possible credential detected in a." },
        { tag: "no token", send: function() { preview(["a", "b"], { review_token: "" }) },
          text: "Preview response is missing a review token. Preview again." }
      ]
    }

    function test_preview_failures_stay_in_the_review(data) {
      compose(["a", "b"])
      message.text = "msg"
      key(Qt.Key_Return, Qt.ControlModifier)
      data.send()
      wait(20)
      compare(MockBus.procs.length, 1)
      compare(dash.composing, true)
      verify(shown(data.text))
      compare(dash.problem, "")
      compare(review.subject, "msg")
      // Changing the selection dismisses it.
      key(Qt.Key_Space)
      compare(review.error, "")
    }

    function test_failed_save_keeps_the_message_and_selection_data() {
      return [{ tag: "saved directly", warnings: [] }, { tag: "after a confirmation", warnings: ["Owner-only files (0600): a"] }]
    }

    function test_failed_save_keeps_the_message_and_selection(data) {
      compose(["a", "b", "c"])
      key(Qt.Key_Space)
      message.text = "Careful words"
      key(Qt.Key_Return, Qt.ControlModifier)
      compare(args(), fileArgs(["b", "c"], "Careful words"))
      preview(["b", "c"], { warnings: data.warnings })
      if (data.warnings.length) {
        tryCompare(dash, "confirmLocked", false, 2000)
        click(button("Confirm"))
      }
      waitForSave()
      const refreshes = host.refreshCount
      replyError({ what: "Index is locked.", failure: "Index is locked. Try again." })
      compare(dash.composing, true)
      verify(shown("Index is locked. Try again."))
      compare(dash.problem, "")
      compare(review.subject, "Careful words")
      compare(review.picked, ["b", "c"])
      tryVerify(function() { return host.refreshCount > refreshes }, 500)
      verify(shown("Index is locked. Try again."))
      // Trying again works from here.
      key(Qt.Key_Return, Qt.ControlModifier)
      preview(["b", "c"])
      waitForSave()
      reply({ id: "abc1234" })
      compare(dash.composing, false)
    }

    function test_cancelled_save_returns_to_the_review() {
      compose(["a"])
      message.text = "msg"
      key(Qt.Key_Return, Qt.ControlModifier)
      preview(["a"], { warnings: ["Owner-only warning"] })
      tryCompare(dash, "confirmLocked", false, 2000)
      click(button("Confirm"))
      compare(dash.composing, false)
      last().emitStdout('{"v":1,"ok":false,"cancelled":true,"what":"Canceled."}')
      last().finish(1)
      compare(dash.composing, true)
      compare(review.subject, "msg")
      compare(review.error, "")
    }

    function test_saved_checkpoint_that_could_not_be_pushed_data() {
      return [
        { tag: "error reply", send: function() {
            replyError({ what: "Checkpoint deadbeef12 saved locally.", todo: "Retry Push.", details: "network down",
                         data: { id: "deadbeef1234", push_error: "network down" } })
          }, what: "Checkpoint deadbeef12 saved locally." },
        { tag: "success reply", send: function() { reply({ id: "deadbeef1234", push_error: "network down" }) },
          what: "Checkpoint deadbeef12 saved locally. Push failed. Review the error before retrying Push." }
      ]
    }

    function test_saved_checkpoint_that_could_not_be_pushed(data) {
      compose(["a"])
      click(button("Create and push"))
      pushPreview()
      click(button("Confirm"))
      const refreshes = host.refreshCount
      data.send()
      // The files are saved, so the review must not offer to save them again.
      compare(dash.composing, false)
      compare(dash.pending, null)
      verify(shown(data.what))
      verify(shown("network down"))
      compare(dash.actions, ["back"])
      tryVerify(function() { return host.refreshCount > refreshes }, 500)
      verify(shown(data.what))
      key(Qt.Key_Escape)
      compare(dash.problem, "")
      compare(dash.browsing, true)
    }

    // Grouped checkpoints

    function plan(more) {
      const digests = {}
      digests[style] = "100644:aaa"
      digests[bindings] = "100644:bbb"
      digests[editor] = "100644:ccc"
      return Object.assign({
        groups: [
          { subject: "Update waybar margin", files: [style] },
          { subject: "Update Hyprland bindings", files: [bindings] },
          { subject: "Update Neovim config", files: [editor] }
        ],
        not_sent: [{ path: binary, reason: "binary" }],
        digests: digests,
        model: "opencode/deepseek-v4.1-flash-free"
      }, more || {})
    }

    function oids(name, value) {
      const map = {}
      map[name] = "100644:" + value
      return { file_oids: map }
    }

    function startGroups(more) {
      summary()
      if (!dash.composing) key(Qt.Key_C)
      if (!review.allPicked) review.toggleAll()
      review.group()
      reply(plan(more))
      compare(review.groupingActive, true)
    }

    function without() {
      const gone = Array.prototype.slice.call(arguments)
      return baseFiles.filter(function(f) { return gone.indexOf(f.name) < 0 })
    }

    function test_group_plan_orders_and_labels_the_files() {
      key(Qt.Key_C)
      // One staged file is selected, and grouping needs two.
      compare(review.picked, [binary])
      compare(button("Group changes").enabled, false)
      key(Qt.Key_A)
      key(Qt.Key_G, Qt.ShiftModifier)
      compare(args(), ["suggest", "--groups", "--", bindings, editor, style, binary])
      verify(shown("Grouping…", message))
      reply(plan())
      verify(shown("Group 1 of 3"))
      compare(review.picked, [style])
      compare(review.subject, "Update waybar margin")
      verify(shown("1 file was not sent."))
      // The current group comes first, then files that were not sent, then the next groups.
      compare(review.displayChanges.map(function(r) { return r.name }), [style, binary, bindings, editor])
      verify(shown("\u2460", row(style, review)))
      compare(shown("Not sent · binary", row(binary, review)).tip, "Not sent to OpenCode: binary or oversized file")
      compare(shown("\u2461", row(bindings, review)).tip, "Group 2: Update Hyprland bindings")
      compare(shown("\u2462", row(editor, review)).tip, "Group 3: Update Neovim config")
      compare(dash.actions, ["cancel", "skipGroup", "confirm"])
      verify(button("Exit grouping"))
      compare(button("Skip group").enabled, true)
      compare(review.canGroup, false)
    }

    function test_group_badges_for_other_files() {
      startGroups({
        groups: [{ subject: "", files: [style] }, { subject: "Rest", files: [bindings], ungrouped: true }],
        not_sent: [{ path: binary, reason: "sensitive" }, { path: editor, reason: "other" }], not_sent_count: 5
      })
      compare(shown("\u2460", row(style, review)).tip, "Group 1")
      compare(shown("\u2461 · Ungrouped", row(bindings, review)).tip, "Group 2 (ungrouped)")
      verify(shown("Not sent · sensitive", row(binary, review)))
      compare(shown("Not sent · other", row(editor, review)).tip, "Not sent · other")
      verify(shown("5 files were not sent."))
      click(button("Skip group"))
      verify(shown("Group 2 of 2 · Ungrouped"))
      compare(review.rowBadge({ name: binary, owner_only: true }), "0600 · Not sent · sensitive")
      compare(review.groupGlyph(21), "(21)")
    }

    function test_group_step_skip_stale_and_warning_modal() {
      startGroups()
      // Leaving the message lands on Create checkpoint, not on Skip group.
      message.forceActiveFocus()
      key(Qt.Key_Return)
      compare(dash.focusedAction, "confirm")
      // Only the last group can also push.
      const before = MockBus.procs.length
      key(Qt.Key_Return, Qt.ControlModifier | Qt.ShiftModifier)
      message.forceActiveFocus()
      key(Qt.Key_Return, Qt.ControlModifier | Qt.ShiftModifier)
      compare(MockBus.procs.length, before)

      click(button("Skip group"))
      compare(review.groupStepNumber, 2)
      compare(review.picked, [bindings])
      compare(review.subject, "Update Hyprland bindings")
      compare(MockBus.procs.length, before)
      compare(dash.actions, ["cancel", "skipGroup", "confirm"])

      // A file edited after grouping stops the save once.
      key(Qt.Key_Return, Qt.ControlModifier)
      preview([bindings], oids(bindings, "bbb-changed"))
      compare(dash.composing, true)
      verify(shown(staleText))
      compare(review.groupStepNumber, 2)

      // Canceling the warning returns to the same group.
      key(Qt.Key_Return, Qt.ControlModifier)
      preview([bindings], Object.assign({ warnings: ["Owner-only file warning"] }, oids(bindings, "bbb-changed")))
      compare(dash.composing, false)
      verify(dash.pending)
      key(Qt.Key_Escape)
      compare(dash.composing, true)
      compare(review.groupStepNumber, 2)
      compare(review.picked, [bindings])

      // A clean save moves on to the last group, which can push.
      key(Qt.Key_Return, Qt.ControlModifier)
      preview([bindings], oids(bindings, "bbb-changed"))
      waitForSave()
      reply({ id: "abc1234", name: "Update Hyprland bindings" })
      compare(dash.composing, true)
      verify(shown("Group 3 of 3"))
      compare(review.picked, [editor])
      compare(review.subject, "Update Neovim config")
      compare(dash.actions, ["cancel", "confirm", "publish"])

      // The first Escape leaves grouping and restores the remaining selection. The second leaves the review.
      key(Qt.Key_Escape)
      compare(dash.composing, true)
      compare(review.groupingActive, false)
      compare(review.subject, "")
      compare(review.picked, [editor, style, binary])
      key(Qt.Key_Escape)
      compare(dash.composing, false)
    }

    function test_last_group_closes_the_review() {
      startGroups()
      click(button("Skip group"))
      click(button("Skip group"))
      verify(shown("Group 3 of 3"))
      compare(button("Skip group"), null)
      key(Qt.Key_Return, Qt.ControlModifier)
      preview([editor], oids(editor, "ccc"))
      waitForSave()
      reply({ id: "abc1234" })
      compare(dash.composing, false)
      compare(review.groupingActive, false)
    }

    function test_exit_grouping_button_keeps_an_edited_message() {
      startGroups()
      message.forceActiveFocus()
      keyClick(Qt.Key_End)
      type("!")
      click(button("Exit grouping"))
      compare(review.groupingActive, false)
      compare(review.subject, "Update waybar margin!")
      compare(review.picked.length, 4)
    }

    function test_single_group_fills_the_review() {
      startSingle([{ subject: "All of it", files: [style, editor] }])
      compare(review.groupingActive, false)
      compare(review.subject, "All of it")
      compare(review.picked, [style, editor])
      compare(review.displayChanges.map(function(r) { return r.name }), [style, editor, binary, bindings])
      compare(dash.actions, ["cancel", "confirm", "publish"])
      verify(shown("1 file was not sent."))
      key(Qt.Key_Escape)
      // No usable group leaves the selection alone.
      startSingle([{ subject: "Gone", files: [".config/gone"] }])
      compare(review.groupingActive, false)
      compare(review.picked.length, 4)
      compare(review.subject, "")
    }

    function startSingle(groups) {
      key(Qt.Key_C)
      key(Qt.Key_A)
      key(Qt.Key_G, Qt.ShiftModifier)
      reply(plan({ groups: groups }))
    }

    function test_shift_g_with_one_staged_file_explains_and_recovers() {
      key(Qt.Key_G, Qt.ShiftModifier)
      compare(dash.composing, true)
      compare(review.picked.length, 1)
      compare(MockBus.procs.length, 0)
      verify(shown("Select at least two files to group."))
      // The notice goes away once two files are selected.
      key(Qt.Key_Space)
      compare(review.picked.length, 2)
      compare(review.notice, "")
      key(Qt.Key_Space)
      key(Qt.Key_G, Qt.ShiftModifier)
      verify(shown("Select at least two files to group."))
      key(Qt.Key_A)
      compare(review.notice, "")
    }

    function test_grouping_failure_keeps_the_checklist_and_error() {
      key(Qt.Key_C)
      key(Qt.Key_A)
      click(button("Group changes"))
      const text = "Grouping timed out with Nemotron 3.5 Lightning Free. Try DeepSeek V4.1 Flash in Settings, or pick files manually."
      replyError({ what: text, failure: text })
      compare(dash.composing, true)
      compare(review.groupingActive, false)
      compare(review.picked.length, 4)
      verify(shown(text))
      // Closing and reopening soon after keeps it.
      dash.visible = false
      dash.visible = true
      dash.reopenPanel()
      compare(dash.composing, true)
      verify(shown(text))
      key(Qt.Key_Escape)
      compare(dash.composing, false)
    }

    function test_background_generation_survives_closing_the_panel() {
      key(Qt.Key_C)
      key(Qt.Key_A)
      key(Qt.Key_G, Qt.ShiftModifier)
      const p = last()
      dash.visible = false
      compare(p.running, true)
      compare(review.generating, true)
      compare(MockBus.signalCalls, 0)
      reply(plan())
      compare(review.generating, false)
      dash.visible = true
      dash.reopenPanel()
      compare(dash.composing, true)
      verify(shown("Group 1 of 3"))
      compare(review.subject, "Update waybar margin")
      // Escape stops a message request without leaving the group.
      key(Qt.Key_G)
      compare(review.generating, true)
      verify(button("Cancel generation"))
      key(Qt.Key_Escape)
      compare(review.generating, false)
      compare(review.groupingActive, true)
      last().finish(143)
      // Starting over clears everything.
      key(Qt.Key_G)
      compare(review.generating, true)
      dash.resetPanel()
      compare(dash.composing, false)
      compare(review.generating, false)
    }

    function test_status_error_keeps_the_plan() {
      startGroups()
      host.applySummary({ files: [], error: "Transient error", statusError: true })
      compare(review.groupStepTotal, 3)
      compare(review.picked, [style])
      summary()
      compare(review.groupingActive, true)
      compare(review.picked, [style])
    }

    function test_editing_during_a_preview_discards_it() {
      startGroups()
      key(Qt.Key_Return, Qt.ControlModifier)
      const started = MockBus.procs.length
      review.edits += 1
      preview([style], oids(style, "aaa-changed"))
      wait(30)
      compare(MockBus.procs.length, started)
      compare(dash.composing, true)
      verify(shown(changedText))
    }

    function test_late_message_does_not_reach_the_next_group() {
      startGroups()
      key(Qt.Key_G)
      const p = last()
      summary({ files: without(style) })
      compare(review.groupStepNumber, 2)
      compare(review.subject, "Update Hyprland bindings")
      p.emitStdout(JSON.stringify({ v: 1, ok: true, data: "Stale waybar subject" }))
      p.finish(0)
      compare(review.subject, "Update Hyprland bindings")
      const changed = {}
      changed[bindings] = "100644:bbb-changed"
      compare(review.hasStaleDigests(changed), true)
    }

    function test_early_status_does_not_skip_a_group() {
      startGroups()
      key(Qt.Key_Return, Qt.ControlModifier)
      preview([style], oids(style, "aaa"))
      waitForSave()
      // The status check can see the commit before the process ends.
      summary({ ahead: 1, files: without(style) })
      reply({ id: "1111111", name: "Update waybar margin" })
      compare(review.groupingActive, true)
      compare(review.groupStepNumber, 2)
      compare(review.picked, [bindings])
    }

    function test_new_message_accepts_edits_only_for_its_own_group() {
      startGroups()
      click(button("Skip group"))
      review.toggle({ name: editor })
      key(Qt.Key_G)
      reply("Fresh Hyprland subject")
      compare(review.subject, "Fresh Hyprland subject")
      review.toggle({ name: editor })
      const mine = {}
      mine[bindings] = "100644:bbb-new"
      compare(review.hasStaleDigests(mine), false)
      const next = {}
      next[editor] = "100644:ccc-changed"
      compare(review.hasStaleDigests(next, [editor], true, "Update Neovim config"), true)
    }

    function test_reopening_on_a_warning_returns_to_the_group() {
      startGroups()
      click(button("Skip group"))
      key(Qt.Key_Return, Qt.ControlModifier)
      preview([bindings], Object.assign({ warnings: ["Owner-only warning"] }, oids(bindings, "bbb")))
      compare(dash.composing, false)
      verify(dash.pending)
      dash.reopenPanel()
      compare(dash.composing, true)
      compare(dash.pending, null)
      compare(review.groupStepNumber, 2)
    }

    function test_skipped_group_stays_skipped() {
      startGroups()
      click(button("Skip group"))
      click(button("Skip group"))
      compare(review.groupStepNumber, 3)
      verify(shown("\u2461", row(bindings, review)))
      // The last group vanishes elsewhere. Earlier skipped groups do not come back.
      summary({ files: without(editor) })
      compare(review.groupingActive, false)
      compare(dash.composing, true)
    }

    // Files in a saved checkpoint

    readonly property var commit: ({ id: "a".repeat(40), time: 1700000000, name: "Update panel", sync: "unpushed" })
    readonly property var savedFiles: [
      { name: ".config/a", code: "M " }, { name: ".config/b", code: "A " },
      { name: ".ssh/key", code: "D ", protected: true }
    ]

    function view() { return find(function(o) { return o.checkpoint !== undefined && typeof o.reset === "function" }) }

    function openCheckpoint(saved, sync) {
      dash.switchTab(3)
      reply([Object.assign({}, commit, { sync: sync || "unpushed" }), { id: "b".repeat(40), time: 1600000000, name: "Older", sync: "synced" }])
      key(Qt.Key_Return)
      compare(args(), ["show", commit.id])
      if (saved) reply(saved)
    }

    function test_checkpoint_lists_its_files() {
      openCheckpoint(savedFiles)
      compare(view().visible, true)
      verify(shown("Update panel"))
      const line = find(function(o) { return o.visible && o.tip === commit.id }, view())
      verify(line.text.endsWith("  ·  aaaaaaaaaa"))
      compare(shown("  ·  Outgoing").tip, "Local checkpoint not yet pushed")
      compare(shown("M", row(".config/a", view())).tip, "In this checkpoint: modified")
      compare(shown("A", row(".config/b", view())).tip, "In this checkpoint: added")
      compare(shown("Protected", row(".ssh/key", view())).tip, "Protected file, its contents are never shown")
      verify(shown("← → Actions    ? Help"))
    }

    function test_checkpoint_sync_states_data() {
      return [
        { tag: "incoming", sync: "unpulled", text: "  ·  Incoming", actions: ["back", "compare", "pull"] },
        { tag: "local", sync: "local", text: "  ·  Local", actions: ["back", "compare", "restore"] },
        { tag: "detached", sync: "detached", text: "  ·  Detached", actions: ["back", "compare"] },
        { tag: "synced", sync: "synced", text: "", actions: ["back", "compare", "restore"] }
      ]
    }

    function test_checkpoint_sync_states(data) {
      openCheckpoint([], data.sync)
      compare(dash.actions, data.actions)
      compare(view().syncKey !== "", data.text !== "")
      if (data.text) verify(shown(data.text))
      verify(shown("No files changed in this checkpoint"))
    }

    function test_checkpoint_keyboard() {
      openCheckpoint(savedFiles)
      key(Qt.Key_Down)
      compare(view().currentIndex, 1)
      key(Qt.Key_Return)
      compare(args(), ["show", commit.id, "--", ".config/b"])
      reply("+new file")
      verify(shown("+new file"))
      key(Qt.Key_Escape)
      // Back in the checkpoint, on the same file.
      compare(view().visible, true)
      compare(view().currentIndex, 1)
      // Protected content stays closed.
      key(Qt.Key_Down)
      const started = MockBus.procs.length
      key(Qt.Key_Return)
      click(row(".ssh/key", view()))
      compare(MockBus.procs.length, started)
      // Arrows reach the actions, and moving in the list leaves them.
      key(Qt.Key_Right)
      compare(dash.focusedAction, "back")
      key(Qt.Key_Right)
      compare(dash.focusedAction, "compare")
      key(Qt.Key_Up)
      compare(dash.focusedAction, "")
      compare(view().currentIndex, 1)
      compare(dash.tab, 3)
      key(Qt.Key_Backspace)
      compare(dash.item, null)
      compare(dash.browsing, true)
      compare(host.closed, false)
    }

    function test_checkpoint_click_opens_a_diff() {
      openCheckpoint(savedFiles)
      click(row(".config/a", view()))
      compare(args(), ["show", commit.id, "--", ".config/a"])
      reply("")
      verify(shown("No differences"))
    }

    function test_checkpoint_files_that_fail_to_load() {
      openCheckpoint()
      verify(shown("Working…", view()))
      replyError({ what: "Git is busy." })
      verify(shown("Git is busy."))
      key(Qt.Key_Escape)
      verify(shown("Files not loaded. Press R to try again."))
      key(Qt.Key_R)
      compare(args(), ["history"])
      reply([commit])
      tryVerify(function() { return liveProcs().length === 1 }, 500)
      compare(args(), ["show", commit.id])
      reply(savedFiles)
      verify(row(".config/a", view()))
    }

    function test_checkpoint_files_arriving_late_stay_closed() {
      openCheckpoint()
      const p = last()
      key(Qt.Key_Escape)
      compare(dash.item, null)
      p.emitStdout(JSON.stringify({ v: 1, ok: true, data: savedFiles }))
      p.finish(0)
      wait(10)
      compare(dash.checkpointFiles, [])
      compare(dash.browsing, true)
    }

    function test_checkpoint_truncation_and_refresh() {
      openCheckpoint()
      reply(savedFiles, { truncated: true, omitted_bytes: 77 })
      verify(shown("Output truncated in panel (77 bytes omitted). Run omasync in the terminal for full output."))
      key(Qt.Key_Right)
      key(Qt.Key_Right)
      compare(dash.focusedAction, "compare")
      // A refresh updates the sync label and keeps the files and the focused action.
      dash.refresh()
      reply([Object.assign({}, commit, { sync: "synced" })])
      compare(view().syncKey, "")
      compare(dash.focusedAction, "compare")
      compare(dash.checkpointFiles.length, 3)
      dash.refresh()
      reply([{ id: "c".repeat(40), time: 1, name: "Other" }])
      verify(shown("This checkpoint is no longer in recent history."))
      compare(dash.item, null)
    }

    function test_checkpoint_compare_and_restore() {
      openCheckpoint(savedFiles)
      click(button("Compare with current"))
      compare(args(), ["compare", commit.id])
      reply("-a\n+b")
      verify(shown("-a\n+b"))
      key(Qt.Key_Escape)
      click(button("Restore checkpoint"))
      compare(args(), ["restore", commit.id, "--dry-run"])
      reply({ action: "restore", oid: commit.id, files: [".config/a"], review_token: token })
      verify(shown("Create a restore commit from aaaaaaaaaa for these files? Local copies will be backed up.\n\n.config/a"))
      compare(dash.confirmLocked, true)
      key(Qt.Key_Escape)
      compare(dash.item.id, commit.id)
      click(button("Restore checkpoint"))
      reply({ action: "restore", oid: commit.id, files: [".config/a"], review_token: token })
      tryCompare(dash, "confirmLocked", false, 2000)
      click(button("Confirm"))
      compare(args(), ["--yes", "--expect-review", token, "restore", commit.id])
      reply({})
      compare(dash.item, null)
    }
  }
}

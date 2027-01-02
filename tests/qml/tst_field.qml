import QtQuick
import QtTest
import Quickshell.Io
import qs.Commons
import "components"

Item {
  id: root
  width: 300; height: 160
  property bool enterHit: false
  property bool downHit: false
  property string checkpointAction: ""
  property int checkpointFocus: -1

  Translations { id: translations }

  Field {
    id: searchField
    width: 240; height: 32
    executable: "/fake/omasync"
    strings: translations
    hint: "Search…"
    maximumLength: 10
    property int edits: 0
    onTextEdited: edits += 1
    Keys.onReturnPressed: event => { event.accepted = true; root.enterHit = true }
    Keys.onDownPressed: event => { event.accepted = true; root.downHit = true }
  }
  Field {
    id: messageField
    y: 40; width: 240; height: 32
    executable: "/fake/omasync"
    strings: translations
    maximumLength: 10
    Keys.onPressed: event => {
      if (event.accepted) return
      if ((event.modifiers & Qt.ControlModifier) && [Qt.Key_Return, Qt.Key_Enter].includes(event.key)) {
        event.accepted = true
        root.checkpointAction = (event.modifiers & Qt.ShiftModifier) ? "publish" : "confirm"
      } else if ([Qt.Key_Tab, Qt.Key_Backtab, Qt.Key_Return, Qt.Key_Enter].includes(event.key)) {
        event.accepted = true
        root.checkpointFocus = event.key === Qt.Key_Backtab ? 0 : 1
      }
    }
  }
  Field {
    id: bareField
    y: 80; width: 240; height: 32
    maximumLength: 10
  }

  PanelCase {
    name: "Field"
    dash: root
    host: null
    words: translations

    function init() {
      MockBus.reset()
      root.enterHit = false
      root.downHit = false
      root.checkpointAction = ""
      root.checkpointFocus = -1
      const fields = [searchField, messageField, bareField]
      for (let i = 0; i < fields.length; i++) {
        fields[i].readOnly = false
        fields[i].visible = true
        fields[i].text = ""
        fields[i].pasteError = ""
      }
      bareField.executable = ""
      searchField.edits = 0
      searchField.forceActiveFocus()
    }

    function cleanup() {
      const fields = [searchField, messageField, bareField]
      for (let i = 0; i < fields.length; i++) fields[i].invalidatePaste()
      drain()
      for (let i = 0; i < fields.length; i++) compare(fields[i].liveRunners.length, 0)
    }

    function paste() {
      keyClick(Qt.Key_V, Qt.ControlModifier)
      return last()
    }

    function answer(p, data, code) {
      p.emitStdout(typeof data === "string" ? data : JSON.stringify(data))
      p.finish(code || 0)
    }

    function clearHint(field) {
      return find(function(o) { return o.message === "Clear text" }, field)
    }

    // Paste

    function test_ctrl_v_replaces_the_selection() {
      searchField.text = "abcdef"
      searchField.select(2, 4)
      const p = paste()
      compare(MockBus.procs.length, 1)
      compare(p.command, ["/fake/omasync", "--json", "paste", "--max-bytes", "2048", "--max-chars", "6"])
      answer(p, { text: "XY" })
      compare(searchField.text, "abXYef")
      compare(searchField.cursorPosition, 4)
      compare(searchField.pasteError, "")
    }

    function test_shift_insert_pastes() {
      searchField.text = "ab"
      searchField.cursorPosition = 1
      keyClick(Qt.Key_Insert, Qt.ShiftModifier)
      compare(MockBus.procs.length, 1)
      verify(last().command.indexOf("--primary") < 0)
      answer(last(), { text: "-" })
      compare(searchField.text, "a-b")
    }

    function test_middle_click_pastes_the_primary_selection() {
      searchField.text = "hi"
      messageField.forceActiveFocus()
      mouseClick(searchField, 100, 16, Qt.MiddleButton)
      verify(searchField.activeFocus)
      compare(MockBus.procs.length, 1)
      verify(last().command.indexOf("--primary") >= 0)
      const at = searchField.cursorPosition
      answer(last(), { text: "!" })
      compare(searchField.text, at === 0 ? "!hi" : "hi!")
    }

    function test_paste_over_capacity_is_refused_whole() {
      searchField.text = "abcdef"
      searchField.cursorPosition = 0
      answer(paste(), { text: "12345" })
      compare(searchField.text, "abcdef")
      compare(searchField.pasteError, "Paste exceeds remaining field capacity")
      // Typing dismisses the error.
      keyClick(Qt.Key_Z)
      compare(searchField.pasteError, "")
    }

    function test_full_field() {
      searchField.text = "0123456789"
      compare(searchField.length, searchField.maximumLength)
      keyClick(Qt.Key_X)
      compare(searchField.text, "0123456789")
      compare(paste(), undefined)
      compare(MockBus.procs.length, 0)
      compare(searchField.pasteError, "Field is at maximum length")
      mouseClick(searchField, 100, 16, Qt.MiddleButton)
      compare(MockBus.procs.length, 0)
      compare(searchField.pasteError, "Field is at maximum length")
      // Selected text makes room for its own length.
      searchField.select(0, 3)
      const p = paste()
      compare(searchField.pasteError, "")
      compare(p.command[p.command.length - 1], "3")
      answer(p, { text: "abc" })
      compare(searchField.text, "abc3456789")
    }

    function test_oversized_reply_stops_the_process() {
      searchField.text = "ab"
      const p = paste()
      p.emitStdout("x".repeat(4000))
      compare(p.running, true)
      p.emitStdout("x".repeat(97))
      compare(p.running, false)
      p.emitStdout(JSON.stringify({ text: "late" }))
      p.finish(0)
      compare(searchField.text, "ab")
      compare(searchField.pasteError, "Paste rejected")
    }

    function test_failed_paste_messages_data() {
      return [
        { tag: "no output", out: "", code: 1, error: "Paste rejected" },
        { tag: "reason", out: '{"failure":"Clipboard has no text."}', code: 1, error: "Clipboard has no text." },
        { tag: "no reason", out: '{"ok":false}', code: 1, error: "Paste rejected" },
        { tag: "malformed failure", out: "{broken", code: 1, error: "Paste rejected" },
        { tag: "malformed success", out: "{broken", code: 0, error: "Paste rejected" },
        { tag: "no text", out: "{}", code: 0, error: "Paste rejected" },
        { tag: "reason with success", out: '{"failure":"Clipboard is empty."}', code: 0, error: "Clipboard is empty." }
      ]
    }

    function test_failed_paste_messages(row) {
      searchField.text = "ab"
      answer(paste(), row.out, row.code)
      compare(searchField.text, "ab")
      compare(searchField.pasteError, row.error)
      // The next attempt starts clean.
      paste()
      compare(searchField.pasteError, "")
    }

    function test_fallback_messages_without_translations() {
      bareField.forceActiveFocus()
      bareField.text = "ab"
      compare(paste(), undefined)
      bareField.executable = "/fake/omasync"
      const p = paste()
      verify(p)
      p.finish(1)
      compare(bareField.pasteError, "Paste rejected")
    }

    function test_read_only_field_ignores_paste_and_typing() {
      searchField.text = "ab"
      searchField.readOnly = true
      compare(paste(), undefined)
      mouseClick(searchField, 100, 16, Qt.MiddleButton)
      keyClick(Qt.Key_X)
      compare(MockBus.procs.length, 0)
      compare(searchField.text, "ab")
    }

    // Stale replies

    function test_newest_of_two_requests_wins() {
      messageField.text = "hi"
      messageField.forceActiveFocus()
      messageField.cursorPosition = 2
      const first = paste()
      mouseClick(messageField, 10, 10, Qt.MiddleButton)
      compare(MockBus.procs.length, 2)
      const second = last()
      verify(second.command.indexOf("--primary") >= 0)
      compare(first.running, false)
      answer(second, { text: "!" })
      compare(messageField.text, "hi!")
      answer(first, { text: "STALE" })
      compare(messageField.text, "hi!")
      compare(messageField.pasteError, "")
    }

    function test_changes_discard_a_pending_paste_data() {
      return [
        { tag: "cursor", change: function() { searchField.cursorPosition = 1 }, text: "abc" },
        { tag: "selection", change: function() { searchField.select(0, 2) }, text: "abc" },
        { tag: "focus", change: function() { messageField.forceActiveFocus() }, text: "abc" },
        { tag: "typing", change: function() { keyClick(Qt.Key_X) }, text: "abcx" },
        { tag: "hiding", change: function() { searchField.visible = false }, text: "abc" },
        { tag: "clearing", change: function() { searchField.clearText() }, text: "" }
      ]
    }

    function test_changes_discard_a_pending_paste(row) {
      searchField.text = "abc"
      searchField.cursorPosition = 3
      const p = paste()
      compare(MockBus.procs.length, 1)
      row.change()
      compare(p.running, false)
      answer(p, { text: "Z" })
      compare(searchField.text, row.text)
      compare(searchField.pasteError, "")
    }

    function test_hiding_dismisses_the_error() {
      searchField.pasteError = "old"
      searchField.visible = false
      compare(searchField.pasteError, "")
    }

    // Clear button

    function test_clear_button_shows_only_with_editable_text() {
      const button = clearHint(searchField).parent
      compare(button.visible, false)
      searchField.text = "a"
      compare(button.visible, true)
      searchField.readOnly = true
      compare(button.visible, false)
      searchField.readOnly = false
      compare(button.visible, true)
      searchField.text = ""
      compare(button.visible, false)
    }

    function test_clear_button_empties_and_refocuses() {
      messageField.forceActiveFocus()
      // An empty field has no button, so the same spot only takes focus.
      mouseClick(searchField, 230, 16)
      compare(searchField.edits, 0)
      messageField.forceActiveFocus()
      searchField.text = "abcdef"
      searchField.pasteError = "old"
      mouseClick(searchField, 100, 16)
      compare(searchField.text, "abcdef")
      messageField.forceActiveFocus()
      mouseClick(searchField, 230, 16)
      compare(searchField.text, "")
      // It counts as an edit, like typing, and can be undone.
      compare(searchField.edits, 1)
      compare(searchField.pasteError, "")
      verify(searchField.activeFocus)
      searchField.undo()
      compare(searchField.text, "abcdef")
      searchField.readOnly = true
      mouseClick(searchField, 230, 16)
      compare(searchField.text, "abcdef")
    }

    function test_clear_button_tooltip_follows_the_pointer() {
      searchField.text = "abc"
      const tip = clearHint(searchField)
      mouseMove(root, 150, 150)
      tryCompare(tip, "visible", false)
      mouseMove(searchField, 230, 16)
      tryCompare(tip, "visible", true)
      compare(tip.text, "Clear text")
      mouseMove(root, 150, 150)
      tryCompare(tip, "visible", false)
    }

    // Surrounding behavior

    function test_hint_shows_only_while_empty() {
      verify(shown("Search…", searchField))
      keyClick(Qt.Key_A)
      compare(searchField.text, "a")
      verify(!shown("Search…", searchField))
    }

    function test_owner_key_handlers_still_run() {
      keyClick(Qt.Key_Return)
      verify(root.enterHit)
      keyClick(Qt.Key_Down)
      verify(root.downHit)
      messageField.forceActiveFocus()
      keyClick(Qt.Key_Return, Qt.ControlModifier)
      compare(root.checkpointAction, "confirm")
      keyClick(Qt.Key_Return, Qt.ControlModifier | Qt.ShiftModifier)
      compare(root.checkpointAction, "publish")
      keyClick(Qt.Key_Tab)
      compare(root.checkpointFocus, 1)
    }
  }
}

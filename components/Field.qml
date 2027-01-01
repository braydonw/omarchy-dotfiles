import QtQuick
import QtQuick.Layouts
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import "../Actions.js" as Actions

TextInput {
  id: field
  Layout.fillWidth: true
  Layout.preferredHeight: Style.space(32)
  property string hint
  property string executable: ""
  property var strings: null
  property string pasteError: ""
  property int pasteToken: 0
  property int pendingStart: -1
  property int pendingEnd: -1
  property string pendingSnapshot: ""
  property var liveRunners: []
  readonly property int maxPasteStdoutBytes: 4096

  color: Commons.Color.popups.text
  font.family: Style.font.family
  font.pixelSize: Style.font.body
  verticalAlignment: TextInput.AlignVCenter
  rightPadding: Style.space(26)
  clip: true
  maximumLength: 200

  function tr(key, fallback) {
    if (strings && typeof strings.t === "function") {
      const value = strings.t(key)
      if (value && value !== key) return value
    }
    return fallback
  }

  function _stopAllRunners() {
    const runners = liveRunners.slice()
    liveRunners = []
    for (let i = 0; i < runners.length; i++) {
      const proc = runners[i]
      if (!proc) continue
      proc.cancelled = true
      if (proc.running) proc.running = false
    }
  }

  function invalidatePaste() {
    pasteToken += 1
    pendingStart = -1
    pendingEnd = -1
    pendingSnapshot = ""
    _stopAllRunners()
  }

  function clearText() {
    if (readOnly || !length) return
    // This reports the change like typing, so the panel state that follows this field changes too.
    remove(0, length)
    forceActiveFocus()
  }

  function requestPaste(primary) {
    pasteError = ""
    invalidatePaste()
    if (!executable || readOnly) return
    const selStart = Math.min(selectionStart, selectionEnd)
    const selEnd = Math.max(selectionStart, selectionEnd)
    const remaining = maximumLength - (text.length - (selEnd - selStart))
    if (remaining <= 0) {
      pasteError = tr("pasteFull", "Field is at maximum length")
      return
    }
    const token = pasteToken
    pendingStart = selStart
    pendingEnd = selEnd
    pendingSnapshot = text
    const args = [executable, "--json", "paste"]
    if (primary) args.push("--primary")
    args.push("--max-bytes", "2048", "--max-chars", String(remaining))
    const proc = pasteProcComp.createObject(field, {
      reqToken: token,
      command: args
    })
    if (!proc) {
      pasteError = tr("pasteRejected", "Paste rejected")
      return
    }
    liveRunners = liveRunners.concat([proc])
    proc.running = true
  }

  function settlePaste(reqToken, exitCode, overflow, raw) {
    if (reqToken !== pasteToken) return
    if (overflow) {
      pasteError = tr("pasteRejected", "Paste rejected")
      return
    }
    if (exitCode !== 0) {
      try {
        const parsedErr = raw ? JSON.parse(raw) : null
        pasteError = (parsedErr && typeof parsedErr.failure === "string" && parsedErr.failure)
          ? parsedErr.failure
          : tr("pasteRejected", "Paste rejected")
      } catch (e) {
        pasteError = tr("pasteRejected", "Paste rejected")
      }
      return
    }
    if (!activeFocus || preeditText.length > 0) return
    if (text !== pendingSnapshot) return
    const curStart = Math.min(selectionStart, selectionEnd)
    const curEnd = Math.max(selectionStart, selectionEnd)
    if (curStart !== pendingStart || curEnd !== pendingEnd) return
    try {
      const data = JSON.parse(raw)
      if (!data || typeof data.text !== "string") {
        pasteError = (data && typeof data.failure === "string" && data.failure)
          ? data.failure
          : tr("pasteRejected", "Paste rejected")
        return
      }
      const pasted = data.text
      const selLen = curEnd - curStart
      if (text.length - selLen + pasted.length > maximumLength) {
        pasteError = tr("pasteTooLong", "Paste exceeds remaining field capacity")
        return
      }
      invalidatePaste()
      if (selLen > 0) remove(curStart, curEnd)
      insert(curStart, pasted)
    } catch (e) {
      pasteError = tr("pasteRejected", "Paste rejected")
    }
  }

  onTextEdited: { pasteError = ""; invalidatePaste() }
  onCursorPositionChanged: invalidatePaste()
  onSelectionStartChanged: invalidatePaste()
  onSelectionEndChanged: invalidatePaste()
  onActiveFocusChanged: invalidatePaste()
  onVisibleChanged: if (!visible) { pasteError = ""; invalidatePaste() }
  onPreeditTextChanged: invalidatePaste()
  Component.onDestruction: invalidatePaste()

  Keys.onPressed: function(event) {
    if (event.matches(StandardKey.Paste) || ((event.modifiers & Qt.ShiftModifier) && event.key === Qt.Key_Insert)) {
      event.accepted = true
      requestPaste(false)
    }
  }

  MouseArea {
    anchors.fill: parent
    acceptedButtons: Qt.MiddleButton
    onPressed: function(mouse) {
      mouse.accepted = true
      field.forceActiveFocus()
      field.requestPaste(true)
    }
  }

  Item {
    anchors { right: parent.right; top: parent.top; bottom: parent.bottom }
    width: Style.space(22)
    visible: field.length > 0 && !field.readOnly
    Accessible.role: Accessible.Button
    Accessible.name: field.tr("clearField", "Clear text")
    Accessible.onPressAction: field.clearText()
    Label {
      anchors.centerIn: parent
      text: Actions.icons(false).cancel
      font.pixelSize: Style.font.icon
      color: clearArea.containsMouse ? Commons.Color.accent : Commons.Color.popups.text
      opacity: clearArea.containsMouse ? 1 : 0.65
    }
    MouseArea {
      id: clearArea
      anchors.fill: parent
      hoverEnabled: true
      cursorShape: Qt.PointingHandCursor
      onClicked: field.clearText()
    }
    Hint { message: field.tr("clearField", "Clear text"); hot: parent.visible && clearArea.containsMouse }
  }

  Component {
    id: pasteProcComp
    Process {
      id: proc
      property int reqToken: 0
      property string buf: ""
      property bool overflow: false
      property bool cancelled: false
      stdout: SplitParser {
        splitMarker: ""
        onRead: function(chunk) {
          if (proc.cancelled || proc.overflow || proc.reqToken !== field.pasteToken) return
          if (proc.buf.length + chunk.length > field.maxPasteStdoutBytes) {
            proc.overflow = true
            proc.buf = ""
            if (proc.running) proc.running = false
            return
          }
          proc.buf += chunk
        }
      }
      onExited: function(exitCode) {
        field.liveRunners = field.liveRunners.filter(p => p !== proc)
        if (!proc.cancelled) {
          field.settlePaste(proc.reqToken, exitCode, proc.overflow, proc.buf)
        }
        proc.destroy()
      }
    }
  }

  Label { anchors.verticalCenter: parent.verticalCenter; visible: !parent.text; text: parent.hint; opacity: 0.55 }
}

import QtQuick
import QtQuick.Layouts
import qs.Commons
import qs.Commons as Commons
import "../components"

ColumnLayout {
  id: review
  required property var panel
  property var changes: []
  property var picked: []
  property string error: ""
  property int edits: 0
  property int startEdits: 0
  property int genRequestId: 0
  readonly property bool entering: message.activeFocus
  readonly property bool busy: generator.running || panel.busy
  readonly property bool canSave: !!picked.length && !busy
  readonly property bool allPicked: !!changes.length && changes.every(r => picked.includes(r.name))
  readonly property string subject: message.text
  readonly property int currentIndex: list.currentIndex
  spacing: Style.space(8)

  function begin(files, selected, matches) {
    changes = files
    const staged = matches.filter(r => r.code[0] !== " ").map(r => r.name)
    picked = selected.length ? files.filter(r=>selected.includes(r.name)).map(r=>r.name) :
             staged.length ? staged : matches.map(r => r.name)
    message.text = ""; error = ""; genRequestId = 0
    list.currentIndex = 0
    panel.actionFocus = -1
    panel.forceActiveFocus()
  }
  function toggle(r) {
    if (!r || busy) return
    picked = picked.includes(r.name) ? picked.filter(p => p !== r.name) : picked.concat(r.name)
    error = ""
  }
  function toggleAll() {
    if (busy || !changes.length) return
    picked = allPicked ? [] : changes.map(r => r.name)
    error = ""
  }
  function generate() {
    if (!canSave) return
    error = ""
    startEdits = edits
    genRequestId = generator.activeId + 1
    const started = generator.start(
      [panel.host.executable, "--panel", "suggest", "--"].concat(picked),
      { expectedType: "string" }
    )
    if (started <= 0 && !error) error = panel.t("failed")
  }
  function handle(k,dy,ctrl) {
    if (dy) {
      panel.forceActiveFocus()
      panel.actionFocus = -1
      list.move(dy)
    } else if (k===Qt.Key_Space && panel.actionFocus < 0) toggle(list.current)
    else if (k===Qt.Key_A && !ctrl && panel.actionFocus < 0) toggleAll()
    else if (k===Qt.Key_G && !ctrl && panel.actionFocus < 0) generate()
    else if (k===Qt.Key_M) message.forceActiveFocus()
  }
  onVisibleChanged: if (!visible && !panel.helpOpen) {
    genRequestId = 0
    generator.cancel()
  }
  BoundedProcess {
    id: generator
    maxStdoutBytes: 65 * 1024
    expectedType: "string"
    onSucceeded: function(data, meta) {
      if (!review.visible || !meta || meta.reqId !== review.genRequestId) return
      // Keep anything typed, pasted, or cleared since the request.
      if (review.edits === review.startEdits) message.text = data
    }
    onFailed: function(err) {
      if (!review.visible || !err || err.reqId !== review.genRequestId || err.outcome === "cancelled") return
      review.error = (err && (err.failure || err.what)) || review.panel.t("failed")
    }
  }
  RowLayout {
    Label { Layout.fillWidth: true; text: review.panel.t("newCheckpoint"); font.bold: true }
    Label {
      color: review.panel.accent
      text: review.panel.t("ofSelected").arg(Commons.I18n.formatNumber(review.picked.length))
            .arg(Commons.I18n.formatNumber(review.changes.length))
    }
  }
  EntryList {
    id: list
    Layout.fillWidth: true
    Layout.fillHeight: true
    panel: review.panel
    model: review.changes
    emptyText: review.panel.t("clean")
    delegate: FileRow {
      checkbox: true
      chosen: review.picked.includes(entry.name)
      onActivated: review.toggle(entry)
    }
  }
  Label {
    Layout.topMargin: Style.space(10)
    text: review.panel.t("message")
    font.bold: true
  }
  RowLayout {
    Layout.fillWidth: true
    Rectangle {
      Layout.fillWidth: true
      implicitHeight: Style.space(34)
      color: "transparent"
      border.color: message.activeFocus ? review.panel.accent : review.panel.selectedFill
      radius: Style.cornerRadius
      Field {
        id: message
        anchors.fill: parent
        anchors.margins: Style.space(6)
        executable: review.panel.host.executable
        strings: review.panel.strings
        onTextEdited: review.edits += 1
        hint: generator.running ? review.panel.t("generating") : review.panel.t("commitHint")
        onActiveFocusChanged: if (activeFocus) review.panel.actionFocus = -1
        Keys.onPressed: event => {
          if (event.accepted) return
          if ((event.modifiers & Qt.ControlModifier) && [Qt.Key_Return, Qt.Key_Enter].includes(event.key)) {
            event.accepted = true
            if (!event.isAutoRepeat) review.panel.action(event.modifiers & Qt.ShiftModifier ? "publish" : "confirm")
          } else if ([Qt.Key_Tab,Qt.Key_Backtab,Qt.Key_Return,Qt.Key_Enter].includes(event.key)) {
            event.accepted = true
            review.panel.forceActiveFocus()
            review.panel.actionFocus = event.key === Qt.Key_Backtab ? 0 : 1
          }
        }
      }
    }
    ActionButton {
      icon: "\u{F0674}"
      label: review.panel.t("generate")
      enabled: review.canSave
      onClicked: review.generate()
    }
  }
  TipLabel {
    Layout.fillWidth: true
    visible: !!(review.error || message.pasteError)
    text: review.error || message.pasteError
    tip: truncated ? text : ""
    font.pixelSize: Style.font.bodySmall
  }
}

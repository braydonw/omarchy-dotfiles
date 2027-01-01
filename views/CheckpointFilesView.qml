import QtQuick
import QtQuick.Layouts
import qs.Commons
import "../components"

ColumnLayout {
  id: view
  required property var panel
  readonly property var checkpoint: panel.tab === 3 ? panel.item : null
  readonly property string sync: checkpoint?.sync || "synced"
  readonly property string syncKey: ["unpushed","unpulled","local","detached"].includes(sync) ? "history." + sync : ""
  readonly property alias current: list.current
  readonly property alias currentIndex: list.currentIndex
  spacing: Style.space(7)

  function move(d) { list.move(d) }
  function reset() {
    list.currentIndex = list.count ? 0 : -1
    list.positionViewAtBeginning()
  }

  RowLayout {
    Layout.fillWidth: true
    spacing: 0
    TipLabel {
      font.pixelSize: Style.font.bodySmall
      opacity: 0.72
      text: view.checkpoint ? view.panel.date(view.checkpoint.time) + "  ·  " + String(view.checkpoint.id || "").slice(0,10) : ""
      tip: String(view.checkpoint?.id || "")
    }
    TipLabel {
      visible: !!view.syncKey
      font.pixelSize: Style.font.bodySmall
      color: view.sync === "unpushed" ? view.panel.warning : view.panel.ink
      opacity: view.sync === "local" || view.sync === "detached" ? 0.65 : 0.85
      text: view.syncKey ? "  ·  " + view.panel.t(view.syncKey + "Short") : ""
      tip: view.syncKey ? view.panel.t(view.syncKey) : ""
    }
    Item { Layout.fillWidth: true }
  }
  EntryList {
    id: list
    Layout.fillWidth: true
    Layout.fillHeight: true
    panel: view.panel
    model: view.panel.checkpointFiles
    emptyText: view.panel.t(view.panel.checkpointFilesLoaded ? "noCheckpointFiles" : "checkpointFilesUnavailable")
    delegate: FileRow {
      committed: true
      onActivated: view.panel.openCheckpointFile(entry)
    }
  }
}

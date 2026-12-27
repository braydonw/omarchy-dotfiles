import QtQuick
import QtQuick.Layouts
import qs.Commons
import "../components"

EntryList {
  id: history
  model: panel.tab === 2 ? panel.filtered : []
  delegate: EntryRow {
    id: row
    onActivated: history.panel.openRow(entry)
    TipLabel {
      text: "󰜘"
      color: row.panel.accent
      tip: String(row.entry.id).slice(0,10)
    }
    TipLabel {
      Layout.fillWidth: true
      text: row.entry.name
      tip: truncated ? text : ""
    }
    Label {
      font.pixelSize: Style.font.bodySmall
      opacity: 0.72
      text: row.panel.date(row.entry.time)
    }
  }
}

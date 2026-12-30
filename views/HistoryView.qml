import QtQuick
import QtQuick.Layouts
import qs.Commons
import "../components"
import "../components/Safe.js" as Safe

EntryList {
  id: history
  model: panel.tab === 2 ? panel.filtered : []
  delegate: EntryRow {
    id: row
    readonly property string syncState: row.entry.sync || "synced"
    readonly property bool isUnpushed: syncState === "unpushed"
    readonly property bool isUnpulled: syncState === "unpulled"
    onActivated: history.panel.openRow(entry)
    TipLabel {
      text: "󰜘"
      color: row.isUnpushed
        ? row.panel.warning
        : (row.isUnpulled ? row.panel.ink : row.panel.accent)
      tip: row.isUnpushed
        ? row.panel.t("history.unpushed") + " · " + Safe.tipText(String(row.entry.id).slice(0,10))
        : (row.isUnpulled
          ? row.panel.t("history.unpulled") + " · " + Safe.tipText(String(row.entry.id).slice(0,10))
          : Safe.tipText(String(row.entry.id).slice(0,10)))
    }
    TipLabel {
      Layout.fillWidth: true
      text: row.entry.name
      tip: truncated ? Safe.tipText(text) : ""
    }
    RowLayout {
      spacing: 0
      Label {
        visible: row.isUnpushed || row.isUnpulled
        font.pixelSize: Style.font.bodySmall
        color: row.isUnpushed ? row.panel.warning : row.panel.ink
        opacity: 0.85
        text: row.panel.t(row.isUnpushed ? "history.unpushedShort" : "history.unpulledShort")
      }
      Label {
        visible: row.isUnpushed || row.isUnpulled
        font.pixelSize: Style.font.bodySmall
        text: "  "
      }
      Label {
        font.pixelSize: Style.font.bodySmall
        opacity: 0.72
        text: row.panel.date(row.entry.time)
      }
    }
  }
}

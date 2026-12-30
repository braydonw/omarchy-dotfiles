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
    readonly property bool isLocal: syncState === "local"
    onActivated: history.panel.openRow(entry)
    TipLabel {
      text: "󰜘"
      color: row.isUnpushed
        ? row.panel.warning
        : (row.isUnpulled || row.isLocal ? row.panel.ink : row.panel.accent)
      opacity: row.isLocal ? 0.55 : 1.0
      tip: row.isUnpushed
        ? row.panel.t("history.unpushed") + " · " + Safe.tipText(String(row.entry.id).slice(0,10))
        : (row.isUnpulled
          ? row.panel.t("history.unpulled") + " · " + Safe.tipText(String(row.entry.id).slice(0,10))
          : (row.isLocal
            ? row.panel.t("history.local") + " · " + Safe.tipText(String(row.entry.id).slice(0,10))
            : Safe.tipText(String(row.entry.id).slice(0,10))))
    }
    TipLabel {
      Layout.fillWidth: true
      text: row.entry.name
      tip: truncated ? Safe.tipText(text) : ""
    }
    RowLayout {
      spacing: 0
      Label {
        visible: row.isUnpushed || row.isUnpulled || row.isLocal
        font.pixelSize: Style.font.bodySmall
        color: row.isUnpushed ? row.panel.warning : row.panel.ink
        opacity: row.isLocal ? 0.65 : 0.85
        text: row.panel.t(
          row.isUnpushed ? "history.unpushedShort" :
          (row.isUnpulled ? "history.unpulledShort" : "history.localShort")
        )
      }
      Label {
        visible: row.isUnpushed || row.isUnpulled || row.isLocal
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

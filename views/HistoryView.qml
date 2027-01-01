import QtQuick
import QtQuick.Layouts
import qs.Commons
import "../components"
import "../components/Safe.js" as Safe

EntryList {
  id: history
  model: panel.tab === 3 ? panel.filtered : []
  delegate: EntryRow {
    id: row
    readonly property string syncState: row.entry.sync || "synced"
    readonly property bool isUnpushed: syncState === "unpushed"
    readonly property bool isUnpulled: syncState === "unpulled"
    readonly property bool isLocal: syncState === "local"
    readonly property bool isDetached: syncState === "detached"
    readonly property bool showSyncLabel: isUnpushed || isUnpulled || isLocal || isDetached
    readonly property string shortId: Safe.tipText(String(row.entry.id).slice(0,10))
    onActivated: history.panel.openRow(entry)
    TipLabel {
      text: "󰜘"
      color: row.isUnpushed
        ? row.panel.warning
        : (row.isUnpulled || row.isLocal || row.isDetached ? row.panel.ink : row.panel.accent)
      opacity: row.isLocal || row.isDetached ? 0.55 : 1.0
      tip: row.isUnpushed
        ? row.panel.t("history.unpushed") + " · " + row.shortId
        : (row.isUnpulled
          ? row.panel.t("history.unpulled") + " · " + row.shortId
          : (row.isLocal
            ? row.panel.t("history.local") + " · " + row.shortId
            : (row.isDetached
              ? row.panel.t("history.detached") + " · " + row.shortId
              : row.shortId)))
    }
    TipLabel {
      Layout.fillWidth: true
      text: row.entry.name
      tip: truncated ? Safe.tipText(text) : ""
    }
    RowLayout {
      spacing: 0
      Label {
        visible: row.showSyncLabel
        font.pixelSize: Style.font.bodySmall
        color: row.isUnpushed ? row.panel.warning : row.panel.ink
        opacity: row.isLocal || row.isDetached ? 0.65 : 0.85
        text: row.panel.t(
          row.isUnpushed ? "history.unpushedShort" :
          (row.isUnpulled ? "history.unpulledShort" :
          (row.isLocal ? "history.localShort" : "history.detachedShort"))
        )
      }
      Label {
        visible: row.showSyncLabel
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

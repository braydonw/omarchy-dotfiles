import QtQuick
import QtQuick.Layouts
import qs.Commons

EntryRow {
  id: row
  property bool checkbox: false
  property bool committed: false
  property string badge: ""
  property string badgeTip: ""
  readonly property bool protectedFile: committed && !!entry.protected
  highlightSelection: !checkbox
  function stateTip(code) {
    if (!code || code.length !== 2) return ""
    if (committed) return panel.t("tip.checkpointFile").arg(panel.t("file."+code[0]))
    if (code.includes("U") || code === "AA" || code === "DD") return panel.t("tip.conflict")
    return code.split("").map((c,i) => "MADRCT".includes(c)
      ? panel.t(i ? "tip.unstaged" : "tip.stagedFile").arg(panel.t("file."+c)) : "").filter(Boolean).join("\n")
  }
  TipLabel {
    visible: row.checkbox
    text: row.chosen ? "\u{F0132}" : "\u{F0131}"
    color: row.chosen ? row.panel.accent : row.panel.ink
    font.pixelSize: Style.font.icon
    tip: row.panel.t(row.chosen ? "tip.selected" : "tip.unselected")
  }
  TipLabel {
    visible: !!text
    Layout.preferredWidth: Style.space(22)
    color: row.entry.folder && !row.chosen ? row.panel.ink : row.panel.accent
    opacity: row.entry.folder && !row.chosen ? 0.78 : 1
    font.bold: !row.entry.folder || row.chosen
    text: row.chosen && !row.checkbox ? "✓" :
          row.entry.folder ? (row.entry.partial ? "\u{F0256}" : "\u{F024B}") :
          row.entry.code?.length === 2 ? row.entry.code.trim() : ""
    tip: {
      if (!row.entry.folder) return row.stateTip(row.entry.code)
      if (row.entry.protected) return row.panel.t("tip.protectedFolder")
      if (row.entry.code === "tracked") return row.panel.t("tip.trackedFolder")
      if (row.entry.code === "untracked") return row.panel.t(row.entry.partial ? "tip.partialUntrackedFolder" : "tip.untrackedFolder")
      return row.panel.t(row.entry.partial ? "tip.partialFolder" : "tip.ignoredFolder")
    }
  }
  TipLabel {
    Layout.fillWidth: true
    text: row.panel.displayName(row.entry)
    elide: Text.ElideMiddle
    tip: row.protectedFile ? (truncated ? text + "\n" : "") + row.panel.t("tip.protectedFile") :
         row.entry.original ? row.entry.original + " → " + text :
         (row.entry.name && text !== row.entry.name ? row.entry.name : truncated ? text : "")
  }
  TipLabel {
    visible: !!text
    Layout.maximumWidth: row.width * 0.4
    font.pixelSize: Style.font.bodySmall
    opacity: 0.72
    text: {
      if (row.badge) return row.badge
      if (row.entry.note) return row.entry.note
      if (row.protectedFile) return row.panel.t("protected")
      if (!row.entry.folder) return row.entry.owner_only ? "0600" : ""
      if (row.entry.protected) return row.panel.t("protected")
      if (!row.entry.count) return ""
      if (row.entry.code === "tracked") return row.panel.count("trackedCount", row.entry.count)
      if (row.entry.code === "untracked") return row.panel.count("untrackedCount", row.entry.count)
      if (row.entry.partial) return row.panel.count("ignoredCount", row.entry.count)
      return ""
    }
    tip: {
      if (row.badge) return row.badgeTip || (truncated ? text : "")
      if (row.protectedFile) return row.panel.t("tip.protectedFile")
      if (!row.entry.folder && row.entry.owner_only) return row.panel.t("tip.ownerOnly")
      return truncated ? text : ""
    }
  }
}

import QtQuick
import QtQuick.Layouts
import qs.Commons

EntryRow {
  id: row
  property bool checkbox: false
  highlightSelection: !checkbox
  function stateTip(code) {
    if (!code || code.length !== 2) return ""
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
    color: row.panel.accent
    font.bold: true
    text: row.chosen && !row.checkbox ? "✓" : row.entry.code?.length === 2 ? row.entry.code.trim() : ""
    tip: row.stateTip(row.entry.code)
  }
  TipLabel {
    Layout.fillWidth: true
    text: row.panel.displayName(row.entry)
    elide: Text.ElideMiddle
    tip: row.entry.original ? row.entry.original + " → " + text : truncated ? text : ""
  }
  TipLabel {
    visible: !!text
    Layout.maximumWidth: row.width * 0.4
    font.pixelSize: Style.font.bodySmall
    opacity: 0.72
    text: row.entry.note || ""
    tip: truncated ? text : ""
  }
}

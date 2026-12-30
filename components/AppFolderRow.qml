import QtQuick
import QtQuick.Layouts
import qs.Commons
import qs.Commons as Commons

EntryRow {
  id: row
  readonly property int totalCount: Number(entry.count || 0)
  readonly property int managedCount: Number(entry.managedCount || 0)
  readonly property string totalLabel: Commons.I18n.formatNumber(totalCount)
  readonly property string managedLabel: Commons.I18n.formatNumber(managedCount)
  rowHeight: 34
  Accessible.role: Accessible.Button
  Accessible.name: row.managedCount > 0
    ? row.panel.displayName(row.entry) + ", " + row.panel.count("appCount", row.totalCount) + ", " + row.panel.count("managedCount", row.managedCount)
    : row.panel.displayName(row.entry) + ", " + row.panel.count("appCount", row.totalCount)
  Accessible.onPressAction: row.panel.openRow(row.entry)
  onActivated: panel.openRow(entry)
  Label {
    Layout.preferredWidth: Style.space(22)
    text: "\u{F024B}"
    color: row.panel.ink
    opacity: 0.78
  }
  TipLabel {
    Layout.fillWidth: true
    text: row.panel.displayName(row.entry)
    tip: truncated ? text : ""
  }
  TipLabel {
    visible: row.managedCount > 0
    text: "\u{F0403} " + row.managedLabel
    color: row.panel.accent
    opacity: 0.88
    font.pixelSize: Style.font.bodySmall
    tip: row.panel.count("managedCount", row.managedCount)
  }
  Label {
    visible: row.managedCount > 0
    text: "·"
    opacity: 0.45
    font.pixelSize: Style.font.bodySmall
  }
  TipLabel {
    text: row.totalLabel
    opacity: 0.72
    font.pixelSize: Style.font.bodySmall
    tip: row.managedCount > 0
      ? row.panel.t("tip.appFolderManaged").arg(row.panel.count("appCount", row.totalCount)).arg(row.panel.count("managedCount", row.managedCount))
      : row.panel.count("appCount", row.totalCount)
  }
  Label {
    Layout.preferredWidth: Style.space(14)
    horizontalAlignment: Text.AlignHCenter
    text: Commons.I18n.rightToLeft ? "\u{F0141}" : "\u{F0142}"
    opacity: 0.52
  }
}

import QtQuick
import QtQuick.Layouts
import qs.Commons
import qs.Ui as Ui
import "Safe.js" as Safe

EntryRow {
  id: row
  readonly property bool canInstall: entry.installed === false && !entry.protected
  rowHeight: 34
  reserved: canInstall ? Style.space(39) : 0
  onActivated: panel.openRow(entry)
  TipLabel {
    Layout.fillWidth: true
    text: row.panel.displayName(row.entry)
    tip: truncated ? text : ""
    opacity: row.entry.installed === false ? 0.52 : 1
  }
  TipLabel {
    visible: row.entry.source === "AUR"
    font.pixelSize: Style.font.bodySmall
    text: "AUR"
    color: row.panel.accent
    tip: row.panel.t("help.aur")
  }
  TipLabel {
    visible: !!row.entry.desired
    text: "󰐃"
    color: row.panel.accent
    tip: row.panel.preference(row.entry)
  }
  TipLabel {
    visible: !!row.entry.desired
    Layout.preferredWidth: Style.space(105)
    text: row.panel.preference(row.entry)
    tip: row.panel.t(row.entry.desired === "install" ? "tip.keep" : "tip.exclude")
    font.pixelSize: Style.font.bodySmall
  }
  TipLabel {
    Layout.preferredWidth: Style.space(67)
    horizontalAlignment: Text.AlignRight
    font.pixelSize: Style.font.bodySmall
    opacity: 0.8
    text: row.panel.appType(row.entry)
    tip: row.panel.t("help."+ (row.entry.app_type || "unknown"))
  }
  Item {
    implicitWidth: Style.space(34)
    implicitHeight: Style.space(28)
    TipLabel {
      visible: !!row.entry.installed
      anchors.fill: parent
      horizontalAlignment: Text.AlignHCenter
      text: row.entry.change ? "󰀦" : "󰄬"
      tip: row.entry.change || [row.panel.t("installed"), row.entry.version, row.entry.source].filter(Boolean).join(" · ")
      Accessible.name: tip
      color: row.panel.accent
      font.pixelSize: Style.font.icon
    }
    Ui.PanelActionButton {
      visible: row.canInstall
      anchors.fill: parent
      iconText: row.panel.actionIcons.install
      foreground: row.panel.accent
      outlined: true
      tooltipText: Safe.tipText(row.panel.t("tip.install").arg(row.panel.displayName(row.entry)))
      Accessible.role: Accessible.Button
      Accessible.name: tooltipText
      Accessible.onPressAction: clicked()
      onClicked: row.panel.terminal(["apps","install",row.entry.name])
    }
  }
}

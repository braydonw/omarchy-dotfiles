import QtQuick
import QtQuick.Layouts
import qs.Commons
import qs.Ui as Ui
import "Safe.js" as Safe

EntryRow {
  id: row
  readonly property bool isSearch: !!panel.query
  readonly property bool canInstall: entry.installed === false && !entry.protected && entry.installer_kind !== "manual"
  readonly property bool drifted: panel.isAppDrifted(entry)
  readonly property string displayLabel: panel.displayName(entry)
  readonly property string canonicalName: String(entry.name || "").replace(/^launcher:/, "")
  readonly property string canonicalIfDifferent: canonicalName && canonicalName.toLowerCase() !== displayLabel.toLowerCase() ? canonicalName : ""
  readonly property string subtitle: isSearch
    ? [panel.appCategoryLabel(entry.category_path || []), canonicalIfDifferent].filter(Boolean).join(" · ")
    : ""
  function driftTip() {
    if (entry.change) return entry.change
    if (entry.desired === "install" && !entry.installed) return panel.t("tip.driftKeep")
    if (entry.desired === "remove" && entry.installed) return panel.t("tip.driftExclude")
    return ""
  }
  rowHeight: isSearch && subtitle ? 46 : 34
  reserved: canInstall ? Style.space(27) : 0
  onActivated: panel.openRow(entry)
  ColumnLayout {
    Layout.fillWidth: true
    spacing: Style.space(1)
    TipLabel {
      Layout.fillWidth: true
      text: row.displayLabel
      opacity: row.entry.installed === false ? 0.56 : 1
      tip: [truncated ? text : "", row.canonicalIfDifferent].filter(Boolean).join("\n")
    }
    TipLabel {
      visible: row.isSearch && !!row.subtitle
      Layout.fillWidth: true
      text: row.subtitle
      font.pixelSize: Style.font.caption
      opacity: 0.65
      elide: Text.ElideRight
      tip: truncated ? text : ""
    }
  }
  Row {
    visible: row.drifted || row.entry.source === "AUR" || !!row.entry.desired
    spacing: Style.space(12)
    Layout.rightMargin: row.canInstall ? 0 : Style.space(2)
    TipLabel {
      visible: row.drifted
      anchors.verticalCenter: parent.verticalCenter
      text: "\u{F0026}"
      color: row.panel.warning
      font.pixelSize: Style.font.icon
      tip: row.driftTip()
      Accessible.name: tip
    }
    TipLabel {
      visible: row.entry.source === "AUR"
      anchors.verticalCenter: parent.verticalCenter
      font.pixelSize: Style.font.bodySmall
      text: "AUR"
      color: row.panel.accent
      tip: row.panel.t("help.aur")
    }
    TipLabel {
      visible: !!row.entry.desired
      anchors.verticalCenter: parent.verticalCenter
      text: "\u{F0403} " + row.panel.t(row.entry.desired === "install" ? "keepShort" : "excludeShort")
      color: row.panel.accent
      font.pixelSize: Style.font.bodySmall
      tip: [
        row.panel.preference(row.entry),
        row.entry.preference_scope ? row.panel.scopeLabel(row.entry.preference_scope) : ""
      ].filter(Boolean).join(" · ")
    }
  }
  Item {
    implicitWidth: row.canInstall ? Style.space(22) : Style.space(16)
    implicitHeight: Style.space(24)
    Layout.rightMargin: row.canInstall ? 0 : Style.space(3)
    TipLabel {
      visible: !row.canInstall
      anchors.fill: parent
      horizontalAlignment: Text.AlignHCenter
      text: row.entry.installed ? "\u{F012C}" : "—"
      tip: {
        if (!row.entry.installed) {
          return row.drifted && row.driftTip()
            ? row.driftTip() + "\n" + row.panel.t("tip.manualInstall")
            : row.panel.t("tip.manualInstall")
        }
        return [row.panel.t("installed"), row.entry.version, row.entry.source].filter(Boolean).join(" · ")
      }
      Accessible.name: tip
      color: row.entry.installed ? row.panel.accent : row.panel.ink
      opacity: !row.entry.installed ? 0.48 : 1
      font.pixelSize: row.entry.installed ? Style.font.icon : Style.font.body
    }
    Ui.PanelActionButton {
      visible: row.canInstall
      anchors.fill: parent
      size: Style.space(22)
      iconText: row.panel.actionIcons.install
      foreground: row.panel.accent
      outlined: true
      tooltipText: Safe.tipText(
        row.drifted && row.driftTip()
          ? row.panel.t("tip.install").arg(row.displayLabel) + " · " + row.driftTip()
          : row.panel.t("tip.install").arg(row.displayLabel)
      )
      Accessible.role: Accessible.Button
      Accessible.name: tooltipText
      Accessible.onPressAction: clicked()
      onClicked: row.panel.terminal(["apps","install",row.entry.name])
    }
  }
}

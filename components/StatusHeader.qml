import QtQuick
import QtQuick.Layouts
import qs.Commons
import qs.Commons as Commons

RowLayout {
  required property var panel
  component ShrinkingLabel: Label {
    Layout.fillWidth: true
    Layout.minimumWidth: Math.min(implicitWidth, Style.space(40))
    Layout.maximumWidth: Math.min(Math.ceil(implicitWidth), panel.width*0.20)
  }
  Layout.fillWidth: true
  spacing: Style.space(9)
  Label { text: panel.t("title"); font.pixelSize: Style.font.title; font.bold: true }
  TipLabel {
    visible: !!text
    text: panel.buildBranch ? panel.buildBranch : panel.build.version ? "v" + panel.build.version : ""
    tip: panel.buildBranch ? panel.t("tip.buildBranch").arg(panel.build.version || "").arg(panel.buildBranch) : panel.t("tip.version").arg(panel.build.version || "")
    color: panel.buildBranch ? panel.accent : panel.ink
    opacity: panel.buildBranch ? 1 : 0.6
    font.pixelSize: Style.font.bodySmall
    // Takes only the free space, and keeps the end of a long branch name.
    elide: Text.ElideLeft
    Layout.fillWidth: true
    Layout.minimumWidth: Math.min(implicitWidth, Style.space(40))
    Layout.maximumWidth: Math.ceil(implicitWidth)
  }
  Rectangle {
    visible: !!panel.s.branch || !!panel.s.profile
    implicitWidth: 1
    implicitHeight: Style.space(15)
    color: panel.ink
    opacity: 0.25
  }
  RowLayout {
    visible: !!panel.s.branch
    spacing: Style.space(6)
    Label { text: "󰘬"; color: panel.accent; font.pixelSize: Style.font.title }
    ShrinkingLabel { text: panel.s.branch || "" }
    HoverHandler { id: branchHover }
    Hint { hot: branchHover.hovered; message: panel.t("tip.branch").arg(panel.s.branch || "").arg(panel.s.upstream || panel.t("tip.noUpstream")) }
  }
  RowLayout {
    visible: !!panel.s.profile
    spacing: Style.space(6)
    Label {
      text: panel.s.profile==="desktop" ? "󰍹" : panel.s.profile==="laptop" ? "󰌢" : "󰀓"
      color: panel.accent
      font.pixelSize: Style.font.title
    }
    ShrinkingLabel { text: panel.s.profile || "" }
    HoverHandler { id: profileHover; cursorShape: Qt.PointingHandCursor }
    TapHandler { enabled: !panel.modal && panel.ready; onTapped: panel.showProfiles() }
    Hint { hot: profileHover.hovered; message: panel.t("tip.profile").arg(panel.s.profile || "") + (panel.s.profile ? "\n" + panel.scopeFile(panel.s.profile) : "") }
  }
  Item { Layout.fillWidth: true }
  RowLayout {
    visible: !!panel.s.ready
    spacing: Style.space(9)
    TipLabel {
      color: panel.accent
      text: panel.count("changes",panel.s.files.length)
      tip: panel.t("tip.changes")
    }
    TipLabel {
      color: panel.accent
      text: "↑"+Commons.I18n.formatNumber(panel.s.ahead || 0)
      tip: panel.count("tip.ahead",panel.s.ahead || 0)
    }
    TipLabel {
      color: panel.accent
      text: "↓"+Commons.I18n.formatNumber(panel.s.behind || 0)
      tip: panel.count("tip.behind",panel.s.behind || 0)
    }
  }
  ActionButton { icon: "󰑐"; label: panel.t("tip.refresh"); enabled: !panel.modal; onClicked: panel.refresh() }
}

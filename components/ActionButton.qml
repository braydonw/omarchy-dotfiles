import QtQuick
import QtQuick.Layouts
import qs.Commons
import qs.Commons as Commons

Rectangle {
  id: chip
  property string label
  property string icon: ""
  property color iconColor: "transparent"
  property string tip: ""
  property string shortcut: ""
  property bool chosen: false
  signal clicked()
  implicitHeight: Style.space(29)
  implicitWidth: icon ? Style.space(34) : chipText.implicitWidth+Style.space(18)
  Accessible.role: Accessible.Button
  Accessible.name: label
  Accessible.onPressAction: if (enabled) clicked()
  opacity: enabled ? 1 : 0.45
  color: chosen || area.containsMouse ? Style.selectedFillFor(Commons.Color.popups.text, Commons.Color.accent) : "transparent"
  radius: Style.cornerRadius
  Row {
    id: chipText
    anchors.centerIn: parent
    spacing: Style.space(6)
    Label {
      visible: !!text
      text: chipText.parent.shortcut
      opacity: 0.65
      font.pixelSize: Style.font.bodySmall
      anchors.baseline: caption.baseline
    }
    Label {
      id: caption
      text: chip.icon || chip.label
      font.pixelSize: chip.icon ? (chip.icon === "\u{F04AD}" ? Math.round(Style.font.icon * 1.35) : Style.font.icon) : Style.font.body
      font.bold: chipText.parent.chosen
      color: chip.iconColor.a > 0 ? chip.iconColor : (chipText.parent.chosen ? Commons.Color.accent : Commons.Color.popups.text)
    }
  }
  MouseArea {
    id: area; anchors.fill: parent; hoverEnabled: true
    cursorShape: Qt.PointingHandCursor
    onClicked: parent.clicked()
  }
  Hint { message: chip.tip || (chip.icon ? chip.label : ""); hot: chip.visible && area.containsMouse }
}

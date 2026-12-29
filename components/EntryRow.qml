import QtQuick
import QtQuick.Layouts
import qs.Commons

Column {
  id: row
  required property int index
  required property var modelData
  property var list: ListView.view
  property bool isCurrent: ListView.isCurrentItem
  readonly property var panel: list.panel
  readonly property var entry: modelData
  property bool chosen: false
  property bool highlightSelection: true
  property int reserved: 0
  property string heading: ""
  property real headingHeight: 26
  property real rowHeight: 32
  default property alias contents: layout.data
  signal activated(bool multi)
  width: list ? list.width : 0
  Label {
    visible: !!row.heading
    height: Style.space(row.headingHeight)
    text: row.heading
    font.bold: true
    color: row.panel.accent
  }
  Rectangle {
    width: row.width
    height: Style.space(row.rowHeight)
    radius: Style.cornerRadius
    color: hit.containsMouse || (row.highlightSelection && row.chosen) || (row.isCurrent && row.panel.actionFocus < 0)
           ? row.panel.selectedFill : "transparent"
    MouseArea {
      id: hit
      anchors.fill: parent
      anchors.rightMargin: row.reserved
      hoverEnabled: true
      cursorShape: Qt.PointingHandCursor
      onClicked: mouse => {
        if (!row.list) return
        row.list.currentIndex = row.index
        row.panel.actionFocus = -1
        row.panel.forceActiveFocus()
        row.activated(!!(mouse.modifiers & Qt.ControlModifier))
      }
    }
    RowLayout {
      id: layout
      anchors.fill: parent
      anchors.leftMargin: Style.space(8)
      anchors.rightMargin: Style.space(5)
      spacing: Style.space(8)
    }
  }
}

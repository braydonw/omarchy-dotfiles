import QtQuick

Item {
  property var bar: null
  property string text: ""
  property bool active: false
  property string tooltipText: ""
  signal pressed(int mouseButton)
  implicitWidth: 24
  implicitHeight: 24
}

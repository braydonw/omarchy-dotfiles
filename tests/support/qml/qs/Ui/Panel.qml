import QtQuick

Item {
  property var bar: null
  property string moduleName: ""
  property string ipcTarget: ""
  property bool opened: false
  function toggle() { opened = !opened }
  function close() { opened = false }
}

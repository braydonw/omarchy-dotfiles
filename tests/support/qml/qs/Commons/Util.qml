pragma Singleton
import QtQuick

QtObject {
  property bool rtlMode: false
  function alpha(c, a) { return Qt.rgba(c ? c.r : 0, c ? c.g : 0, c ? c.b : 0, a) }
  function readingKey(event) {
    if (!rtlMode) return event.key
    if (event.key === Qt.Key_Left) return Qt.Key_Right
    if (event.key === Qt.Key_Right) return Qt.Key_Left
    return event.key
  }
}

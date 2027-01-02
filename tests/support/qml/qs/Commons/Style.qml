pragma Singleton
import QtQuick

QtObject {
  function space(n) { return n }
  function duration(ms) { return 0 }
  function selectedFillFor(a, b) { return "#33445566" }
  property int cornerRadius: 4
  property var font: ({ family: "sans", body: 13, bodySmall: 11, caption: 10, title: 15, icon: 15 })
}

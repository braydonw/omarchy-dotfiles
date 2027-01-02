pragma Singleton
import QtQuick

QtObject {
  property var procs: []
  property var fileViews: []
  property int fileReadCalls: 0
  property int signalCalls: 0
  property var signalsSent: []
  property int nextPid: 1000
  property bool autoAssignPid: true
  function reset() {
    procs = []
    fileViews = []
    fileReadCalls = 0
    signalCalls = 0
    signalsSent = []
    autoAssignPid = true
  }
}

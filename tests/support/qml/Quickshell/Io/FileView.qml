import QtQuick

QtObject {
  property string path: ""
  property bool preload: true
  property bool watchChanges: false
  property bool printErrors: true
  signal fileChanged()
  signal loaded()
  function reload() { MockBus.fileReadCalls += 1 }
  function text() { MockBus.fileReadCalls += 1; return "" }
  Component.onCompleted: {
    if (preload) MockBus.fileReadCalls += 1
    MockBus.fileViews = MockBus.fileViews.concat([this])
  }
}

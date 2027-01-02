import QtQuick

QtObject {
  property var command: []
  property bool running: false
  property int processId: 0
  property var stdout: null
  property var stderr: null
  property bool autoAssignPid: true
  signal exited(int exitCode, int exitStatus)
  onRunningChanged: {
    if (running) {
      if (MockBus.autoAssignPid && processId === 0) processId = ++MockBus.nextPid
      MockBus.procs = MockBus.procs.concat([this])
    }
  }
  function signal(sig) {
    MockBus.signalCalls += 1
    MockBus.signalsSent = MockBus.signalsSent.concat([{ proc: this, sig: sig, pid: processId }])
  }
  function emitStdout(s) { if (stdout) stdout.read(s) }
  function emitStderr(s) { if (stderr) stderr.read(s) }
  function finish(code) { running = false; exited(code, 0) }
}

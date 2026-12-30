import QtQuick
import Quickshell.Io

Item {
  id: root
  visible: false

  property int maxStdoutBytes: 513 * 1024
  property int maxStderrLineBytes: 8192
  property int startupTimeoutMs: 2000
  property int cancelTimeoutMs: 1500
  property string expectedType: ""
  property bool running: false
  property int activeId: 0
  property int settledId: 0
  property int startedId: 0
  property int cancelTargetId: 0
  property bool cancellable: true
  property string progressStage: ""
  property string lastOutcome: ""
  property var currentRunner: null

  signal succeeded(var data, var meta)
  signal failed(var err)

  function _matchesType(value, expected) {
    if (!expected) return true
    if (expected === "string") return typeof value === "string"
    if (expected === "array") return Array.isArray(value)
    if (expected === "object") return value !== null && typeof value === "object" && !Array.isArray(value)
    return true
  }

  function _stopRunner(runner) {
    if (!runner) return
    if (runner.processId > 0) runner.signal(15)
    if (runner.running) runner.running = false
  }

  function _settleSuccess(runner, data, truncated, omittedBytes) {
    if (!runner || runner.reqId !== root.activeId || root.settledId === runner.reqId) return
    root.settledId = runner.reqId
    root.running = false
    root.currentRunner = null
    root.lastOutcome = "ok"
    startupTimer.stop()
    cancelTimer.stop()
    root.succeeded(data, {
      truncated: !!truncated,
      omittedBytes: Number(omittedBytes || 0),
      reqId: runner.reqId
    })
  }

  function _settleFailure(runner, outcome, what, todo, details, failureText, data) {
    if (!runner || runner.reqId !== root.activeId || root.settledId === runner.reqId) return
    root.settledId = runner.reqId
    root.running = false
    root.currentRunner = null
    root.lastOutcome = outcome
    startupTimer.stop()
    cancelTimer.stop()
    const w = String(what || "")
    const f = String(failureText || w)
    root.failed({
      outcome: outcome,
      what: w,
      todo: String(todo || ""),
      details: String(details || ""),
      failure: f,
      data: data === undefined ? null : data,
      reqId: runner.reqId
    })
  }

  function _processStderrLine(runner, line) {
    const cleanLine = line.replace(/\r$/, "")
    if (!cleanLine.startsWith("@omasync ")) return
    const payload = cleanLine.slice(9)
    if (/[^\x00-\x7f]/.test(payload)) return
    try {
      const ev = JSON.parse(payload)
      if (!ev || typeof ev !== "object") return
      if (ev.event === "boundary" && ev.cancellable === false) {
        runner.sawBoundary = true
        if (runner.reqId === root.activeId) root.cancellable = false
      } else if (ev.event === "progress" && typeof ev.stage === "string") {
        if (runner.reqId === root.activeId) root.progressStage = ev.stage
      }
    } catch (e) {
    }
  }

  function _handleStderrChunk(runner, chunk) {
    if (!chunk) return
    let pos = 0
    while (pos < chunk.length) {
      const nl = chunk.indexOf("\n", pos)
      if (nl < 0) {
        const tail = chunk.slice(pos)
        if (runner.stderrOverflow) {
          runner.stderrBuf = ""
        } else if (runner.stderrBuf.length + tail.length > root.maxStderrLineBytes) {
          runner.stderrOverflow = true
          runner.stderrBuf = ""
        } else {
          runner.stderrBuf += tail
        }
        break
      }
      const seg = chunk.slice(pos, nl)
      if (runner.stderrOverflow) {
        runner.stderrOverflow = false
        runner.stderrBuf = ""
      } else if (runner.stderrBuf.length + seg.length <= root.maxStderrLineBytes) {
        const fullLine = runner.stderrBuf + seg
        runner.stderrBuf = ""
        if (fullLine) _processStderrLine(runner, fullLine)
      } else {
        runner.stderrBuf = ""
      }
      pos = nl + 1
    }
  }

  function _onRunnerExited(runner, exitCode, exitStatus) {
    if (!runner || runner.reqId !== root.activeId || root.settledId === runner.reqId) return
    if (runner.overflowed) {
      root._settleFailure(
        runner,
        "output_overflow",
        "Output exceeds the panel size limit.",
        "Review this operation in the terminal.",
        ""
      )
      return
    }
    if (runner.nonAscii) {
      root._settleFailure(
        runner,
        "unknown_outcome",
        "Panel received non-ASCII output.",
        "Run this command in the terminal to inspect details.",
        ""
      )
      return
    }

    const raw = runner.buf
    if (raw) {
      try {
        const env = JSON.parse(raw)
        if (env && typeof env === "object" && env.v === 1) {
          if (env.ok === true) {
            if (runner.cancelRequested && !runner.sawBoundary) {
              root._settleFailure(runner, "cancelled", "Operation canceled.", "", "", "Canceled.")
              return
            }
            if (exitCode !== 0 || !root._matchesType(env.data, runner.expectedType)) {
              root._settleFailure(
                runner,
                "unknown_outcome",
                "Unexpected Omasync panel response.",
                "Run this command in the terminal if the state looks stale.",
                ""
              )
              return
            }
            root._settleSuccess(runner, env.data, !!env.truncated, env.omitted_bytes)
            return
          }
          if (env.ok === false) {
            const hasPushPartial = !!(env.data && typeof env.data === "object" && env.data.push_error)
            if ((env.cancelled === true || runner.cancelRequested) && !runner.sawBoundary && !hasPushPartial) {
              root._settleFailure(runner, "cancelled", "Operation canceled.", "", "", "Canceled.")
              return
            }
            root._settleFailure(
              runner,
              "error",
              env.what || env.failure || "Operation failed.",
              env.todo || "",
              env.details || "",
              env.failure || env.what || "Operation failed.",
              env.data
            )
            return
          }
        }
        root._settleFailure(
          runner,
          "unknown_outcome",
          "Unexpected Omasync panel response.",
          "Run this command in the terminal to inspect details.",
          ""
        )
        return
      } catch (e) {
        if (runner.cancelRequested && !runner.sawBoundary) {
          root._settleFailure(runner, "cancelled", "Operation canceled.", "", "", "Canceled.")
          return
        }
        root._settleFailure(
          runner,
          "unknown_outcome",
          "Unable to parse Omasync output.",
          "Run this command in the terminal to inspect details.",
          ""
        )
        return
      }
    }

    if (runner.cancelRequested && !runner.sawBoundary) {
      root._settleFailure(runner, "cancelled", "Operation canceled.", "", "", "Canceled.")
      return
    }
    if (!runner.sawPid && exitCode !== 0) {
      root._settleFailure(
        runner,
        "startup_failed",
        "Unable to start Omasync.",
        "Verify the omasync CLI is installed and executable.",
        ""
      )
      return
    }
    root._settleFailure(
      runner,
      "unknown_outcome",
      "Omasync exited unexpectedly.",
      "Run this command in the terminal to inspect details.",
      ""
    )
  }

  function start(command, options) {
    const opts = options || ({})
    if (root.currentRunner && root.settledId !== root.activeId) {
      if (!root.cancellable || root.currentRunner.sawBoundary) return -1
      const oldRunner = root.currentRunner
      oldRunner.cancelRequested = true
      if (oldRunner.processId > 0) oldRunner.signal(15)
      if (oldRunner.running) oldRunner.running = false
      root._settleFailure(oldRunner, "cancelled", "Operation canceled.", "", "", "Canceled.")
    }
    startupTimer.stop()
    cancelTimer.stop()
    root.cancelTargetId = 0
    root.activeId += 1
    const reqId = root.activeId
    root.startedId = reqId
    root.cancellable = opts.cancellable !== false
    root.progressStage = ""
    root.lastOutcome = ""
    root.running = true

    const runner = runnerComp.createObject(root, {
      reqId: reqId,
      command: command,
      maxStdout: opts.maxStdoutBytes || root.maxStdoutBytes,
      expectedType: opts.expectedType !== undefined ? String(opts.expectedType) : root.expectedType
    })
    if (!runner) {
      root.settledId = reqId
      root.running = false
      root.lastOutcome = "startup_failed"
      root.failed({
        outcome: "startup_failed",
        what: "Unable to start Omasync.",
        todo: "",
        details: "",
        failure: "Unable to start Omasync.",
        data: null,
        reqId: reqId
      })
      return -1
    }
    root.currentRunner = runner
    startupTimer.restart()
    runner.running = true
    return reqId
  }

  function cancel() {
    const runner = root.currentRunner
    if (!runner || !root.running || root.settledId === runner.reqId) return false
    if (!root.cancellable || runner.sawBoundary) return false
    runner.cancelRequested = true
    root.cancelTargetId = runner.reqId
    if (runner.processId > 0) runner.signal(15)
    cancelTimer.restart()
    return true
  }

  Timer {
    id: startupTimer
    interval: root.startupTimeoutMs
    repeat: false
    onTriggered: {
      const runner = root.currentRunner
      if (!runner || runner.reqId !== root.activeId || root.settledId === runner.reqId) return
      if (!runner.sawPid && runner.processId <= 0) {
        if (runner.running) runner.running = false
        root._settleFailure(
          runner,
          "startup_failed",
          "Unable to start Omasync.",
          "Verify the omasync CLI is installed and executable.",
          ""
        )
      }
    }
  }

  Timer {
    id: cancelTimer
    interval: root.cancelTimeoutMs
    repeat: false
    onTriggered: {
      const runner = root.currentRunner
      if (!runner || runner.reqId !== root.activeId || runner.reqId !== root.cancelTargetId || root.settledId === runner.reqId) return
      if (!root.cancellable || runner.sawBoundary) return
      if (runner.processId > 0) runner.signal(9)
      if (runner.running) runner.running = false
      root._settleFailure(runner, "cancelled", "Operation canceled.", "", "", "Canceled.")
    }
  }

  Component {
    id: runnerComp
    Process {
      id: proc
      property int reqId: 0
      property int maxStdout: 513 * 1024
      property string expectedType: ""
      property string buf: ""
      property string stderrBuf: ""
      property bool stderrOverflow: false
      property bool overflowed: false
      property bool nonAscii: false
      property bool cancelRequested: false
      property bool exitedSeen: false
      property bool sawPid: false
      property bool sawBoundary: false

      stdout: SplitParser {
        splitMarker: ""
        onRead: function(chunk) {
          if (proc.overflowed || proc.nonAscii) return
          if (/[^\x00-\x7f]/.test(chunk)) {
            proc.nonAscii = true
            proc.buf = ""
            if (!proc.sawBoundary) {
              root._stopRunner(proc)
              root._settleFailure(
                proc,
                "unknown_outcome",
                "Panel received non-ASCII output.",
                "Run this command in the terminal to inspect details.",
                ""
              )
            }
            return
          }
          if (proc.buf.length + chunk.length > proc.maxStdout) {
            proc.overflowed = true
            proc.buf = ""
            if (!proc.sawBoundary) {
              root._stopRunner(proc)
              root._settleFailure(
                proc,
                "output_overflow",
                "Output exceeds the panel size limit.",
                "Review this operation in the terminal.",
                ""
              )
            }
            return
          }
          proc.buf += chunk
        }
      }

      stderr: SplitParser {
        splitMarker: ""
        onRead: function(chunk) {
          root._handleStderrChunk(proc, chunk)
        }
      }

      onProcessIdChanged: {
        if (processId > 0) {
          proc.sawPid = true
          if (proc.reqId === root.activeId) startupTimer.stop()
          if (proc.cancelRequested && !proc.sawBoundary) proc.signal(15)
        }
      }

      onRunningChanged: {
        if (running && processId > 0) {
          proc.sawPid = true
          if (proc.reqId === root.activeId) startupTimer.stop()
        }
        if (!running && proc.reqId === root.activeId && root.settledId !== proc.reqId && !proc.exitedSeen) {
          Qt.callLater(function() {
            if (proc.reqId === root.activeId && root.settledId !== proc.reqId && !proc.exitedSeen && !proc.running) {
              root._settleFailure(
                proc,
                "startup_failed",
                "Unable to start Omasync.",
                "Verify the omasync CLI is installed and executable.",
                ""
              )
              proc.destroy()
            }
          })
        }
      }

      onExited: function(exitCode, exitStatus) {
        proc.exitedSeen = true
        if (proc.reqId === root.activeId) {
          startupTimer.stop()
          cancelTimer.stop()
        }
        root._onRunnerExited(proc, exitCode, exitStatus)
        proc.destroy()
      }
    }
  }
}

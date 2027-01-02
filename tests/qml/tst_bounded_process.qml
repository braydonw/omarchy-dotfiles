import QtQuick
import QtTest
import Quickshell.Io
import qs.Commons
import "components"
import "views"

Item {
  id: root
  width: 526; height: 484
  property var okResults: []
  property var failResults: []

  Translations { id: translations }

  BoundedProcess {
    id: bp
    maxStdoutBytes: 64
    startupTimeoutMs: 120
    cancelTimeoutMs: 120
    onSucceeded: (data, meta) => root.okResults = root.okResults.concat([{ data: data, meta: meta }])
    onFailed: err => root.failResults = root.failResults.concat([err])
  }

  Item {
    id: fakePanel
    property var host: ({ executable: "/fake/omasync", summary: { ready: true, configured: true, files: [] } })
    property var strings: translations
    property bool busy: false
    property bool composing: true
    property int actionFocus: -1
    property color accent: "#4488ff"
    property color selectedFill: "#33445566"
    property color ink: "#ffffff"
    property var actions: ["cancel", "confirm", "publish"]
    function t(k) { return translations.t(k) }
    function count(k, n) { return translations.tn(k, n).arg(n) }
    function displayName(r) { return r ? String(r.name || "") : "" }
    function action(a) {}
  }
  CheckpointView {
    id: review
    panel: fakePanel
    width: 400; height: 300
  }

  PanelCase {
    name: "BoundedProcess"
    dash: root
    host: fakePanel.host
    words: translations

    function init() {
      MockBus.reset()
      root.okResults = []
      root.failResults = []
      bp.maxStdoutBytes = 64
    }

    function cleanup() {
      fakePanel.composing = false
      drain()
      compare(bp.running, false)
    }

    function begin(options) {
      bp.start(["omasync", "--panel", "status"], options || {})
      return last()
    }

    function boundary(p) {
      p.emitStderr('@omasync {"event":"boundary","cancellable":false}\n')
    }

    function onlyFailure(outcome) {
      compare(root.okResults.length, 0)
      compare(root.failResults.length, 1)
      compare(root.failResults[0].outcome, outcome)
      compare(bp.lastOutcome, outcome)
      compare(bp.running, false)
      return root.failResults[0]
    }

    // Startup

    function test_start_failure_is_reported_without_a_signal() {
      MockBus.autoAssignPid = false
      bp.start(["/no/such/bin"])
      last().running = false
      tryVerify(function() { return root.failResults.length === 1 }, 500)
      const err = onlyFailure("startup_failed")
      compare(err.what, "Unable to start Omasync.")
      compare(err.todo, "Verify the omasync CLI is installed and executable.")
      compare(MockBus.signalCalls, 0)
    }

    function test_watchdog_reports_a_process_that_never_gets_a_pid() {
      MockBus.autoAssignPid = false
      const p = begin()
      compare(bp.running, true)
      tryVerify(function() { return root.failResults.length === 1 }, 1000)
      onlyFailure("startup_failed")
      // A late exit cannot settle the same request twice.
      p.exited(1, 0)
      compare(root.failResults.length, 1)
    }

    function test_nonzero_exit_before_a_pid_is_a_start_failure() {
      MockBus.autoAssignPid = false
      begin().finish(127)
      onlyFailure("startup_failed")
    }

    function test_watchdog_leaves_a_started_process_alone() {
      const p = begin()
      wait(180)
      compare(bp.running, true)
      compare(root.failResults.length, 0)
      p.emitStdout('{"v":1,"ok":true,"data":1}')
      p.finish(0)
      compare(root.okResults.length, 1)
    }

    // Output limits and malformed replies

    function test_output_overflow_stops_the_process_once() {
      const p = begin()
      p.emitStdout("x".repeat(40))
      compare(bp.running, true)
      p.emitStdout("x".repeat(25))
      const err = onlyFailure("output_overflow")
      compare(err.what, "Output exceeds the panel size limit.")
      compare(MockBus.signalsSent.map(s => s.sig), [15])
      p.finish(0)
      compare(root.failResults.length, 1)
    }

    function test_overflow_limit_can_be_raised_per_request() {
      const p = begin({ maxStdoutBytes: 256 })
      p.emitStdout(JSON.stringify({ v: 1, ok: true, data: "x".repeat(150) }))
      p.finish(0)
      compare(root.okResults[0].data.length, 150)
    }

    function test_non_ascii_output_is_rejected_immediately() {
      const p = begin()
      p.emitStdout('{"v":1,"ok":true,"data":"caf\u00e9"}')
      const err = onlyFailure("unknown_outcome")
      compare(err.what, "Panel received non-ASCII output.")
      compare(MockBus.signalsSent.map(s => s.sig), [15])
      p.finish(0)
      compare(root.failResults.length, 1)
    }

    function test_non_ascii_output_after_the_boundary_waits_for_exit() {
      const p = begin()
      boundary(p)
      p.emitStdout('{"v":1,"ok":true,"data":"caf\u00e9"}')
      // The change may already be saved, so the process is never interrupted.
      compare(bp.running, true)
      compare(root.failResults.length, 0)
      compare(MockBus.signalCalls, 0)
      p.emitStdout('{"v":1,"ok":true,"data":"plain"}')
      p.finish(0)
      compare(onlyFailure("unknown_outcome").what, "Panel received non-ASCII output.")
      compare(MockBus.signalCalls, 0)
    }

    function test_overflow_after_the_boundary_waits_for_exit() {
      const p = begin()
      // A long complete line does not hide the event that follows it.
      p.emitStderr("z".repeat(9000) + "\n")
      boundary(p)
      compare(bp.cancellable, false)
      p.emitStdout("x".repeat(65))
      compare(bp.running, true)
      compare(root.failResults.length, 0)
      p.finish(0)
      onlyFailure("output_overflow")
      compare(MockBus.signalCalls, 0)
    }

    function test_unknown_outcomes_data() {
      return [
        { tag: "malformed JSON", out: "{broken", code: 0, what: "Unable to parse Omasync output." },
        { tag: "no output", out: "", code: 0, what: "Omasync exited unexpectedly." },
        { tag: "crash without output", out: "", code: 139, what: "Omasync exited unexpectedly." },
        { tag: "unknown version", out: '{"v":2,"ok":true,"data":1}', code: 0, what: "Unexpected Omasync panel response." },
        { tag: "missing ok", out: '{"v":1,"data":1}', code: 0, what: "Unexpected Omasync panel response." },
        { tag: "not an envelope", out: "[1,2]", code: 0, what: "Unexpected Omasync panel response." },
        { tag: "success with a failing exit", out: '{"v":1,"ok":true,"data":1}', code: 3, what: "Unexpected Omasync panel response." }
      ]
    }

    function test_unknown_outcomes(row) {
      const p = begin()
      if (row.out) p.emitStdout(row.out)
      p.finish(row.code)
      const err = onlyFailure("unknown_outcome")
      compare(err.what, row.what)
      verify(err.todo.indexOf("terminal") >= 0)
      compare(err.data, null)
    }

    function test_expected_types_data() {
      return [
        { tag: "array accepts array", type: "array", data: [1], ok: true },
        { tag: "array rejects object", type: "array", data: { not: "array" }, ok: false },
        { tag: "object rejects array", type: "object", data: [], ok: false },
        { tag: "object rejects null", type: "object", data: null, ok: false },
        { tag: "object accepts object", type: "object", data: {}, ok: true },
        { tag: "string rejects number", type: "string", data: 4, ok: false },
        { tag: "string accepts empty", type: "string", data: "", ok: true },
        { tag: "no type accepts anything", type: "", data: 4, ok: true }
      ]
    }

    function test_expected_types(row) {
      const p = begin({ expectedType: row.type })
      p.emitStdout(JSON.stringify({ v: 1, ok: true, data: row.data }))
      p.finish(0)
      compare(root.okResults.length, row.ok ? 1 : 0)
      if (!row.ok) onlyFailure("unknown_outcome")
    }

    function test_split_output_and_truncation_metadata() {
      const p = begin({ maxStdoutBytes: 256 })
      const text = JSON.stringify({ v: 1, ok: true, data: [1, 2], truncated: true, omitted_bytes: 1234 })
      p.emitStdout(text.slice(0, 11))
      p.emitStdout(text.slice(11))
      p.finish(0)
      compare(root.okResults[0].data, [1, 2])
      compare(root.okResults[0].meta.truncated, true)
      compare(root.okResults[0].meta.omittedBytes, 1234)
      compare(bp.lastOutcome, "ok")
    }

    function test_error_envelope_fields_and_fallbacks() {
      let p = begin({ maxStdoutBytes: 4096 })
      p.emitStdout(JSON.stringify({ v: 1, ok: false, what: "Saved", todo: "Retry", details: "net",
        failure: "Saved net", data: { id: "deadbeef", push_error: "net" } }))
      p.finish(1)
      let err = onlyFailure("error")
      compare([err.what, err.todo, err.details, err.failure], ["Saved", "Retry", "net", "Saved net"])
      compare(err.data.id, "deadbeef")
      compare(err.data.push_error, "net")
      root.failResults = []
      p = begin()
      p.emitStdout('{"v":1,"ok":false}')
      p.finish(1)
      err = onlyFailure("error")
      compare(err.what, "Operation failed.")
      compare(err.failure, "Operation failed.")
    }

    // Cancellation

    function test_cancel_sends_sigterm_and_settles_as_cancelled() {
      compare(bp.cancel(), false)
      const p = begin()
      verify(p.processId > 0)
      compare(bp.cancel(), true)
      compare(MockBus.signalsSent.length, 1)
      compare(MockBus.signalsSent[0].sig, 15)
      p.finish(1)
      onlyFailure("cancelled")
      compare(bp.cancel(), false)
    }

    function test_cancel_kills_a_process_that_ignores_sigterm() {
      const p = begin()
      compare(bp.cancel(), true)
      tryVerify(function() { return root.failResults.length === 1 }, 1000)
      onlyFailure("cancelled")
      compare(MockBus.signalsSent.map(s => s.sig), [15, 9])
      p.finish(1)
      compare(root.failResults.length, 1)
    }

    function test_cancel_before_the_pid_arrives_signals_once_it_does() {
      MockBus.autoAssignPid = false
      const p = begin()
      compare(bp.cancel(), true)
      compare(MockBus.signalCalls, 0)
      p.processId = 2222
      compare(MockBus.signalsSent.length, 1)
      compare(MockBus.signalsSent[0].sig, 15)
      p.finish(1)
      onlyFailure("cancelled")
    }

    function test_replies_after_cancel_settle_as_cancelled_data() {
      return [
        { tag: "success that raced the signal", out: '{"v":1,"ok":true,"data":[]}', code: 0 },
        { tag: "partial JSON", out: '{"v":1,"ok":tr', code: 143 },
        { tag: "error", out: '{"v":1,"ok":false,"what":"Interrupted"}', code: 1 },
        { tag: "no output", out: "", code: 143 }
      ]
    }

    function test_replies_after_cancel_settle_as_cancelled(row) {
      const p = begin()
      compare(bp.cancel(), true)
      if (row.out) p.emitStdout(row.out)
      p.finish(row.code)
      compare(onlyFailure("cancelled").what, "Operation canceled.")
    }

    function test_cli_reported_cancellation() {
      const p = begin()
      p.emitStdout('{"v":1,"ok":false,"cancelled":true,"what":"Stopped"}')
      p.finish(1)
      const err = onlyFailure("cancelled")
      compare(err.failure, "Canceled.")
      compare(MockBus.signalCalls, 0)
    }

    function test_cli_cancellation_after_the_boundary_is_an_error() {
      const p = begin()
      boundary(p)
      p.emitStdout('{"v":1,"ok":false,"cancelled":true,"what":"Stopped"}')
      p.finish(1)
      compare(onlyFailure("error").what, "Stopped")
    }

    function test_cancellation_never_hides_a_saved_checkpoint() {
      const p = begin({ maxStdoutBytes: 4096 })
      compare(bp.cancel(), true)
      p.emitStdout('{"v":1,"ok":false,"cancelled":true,"what":"Saved","data":{"id":"abc","push_error":"net"}}')
      p.finish(1)
      compare(onlyFailure("error").data.push_error, "net")
    }

    function test_boundary_prevents_cancellation() {
      const p = begin()
      compare(bp.cancellable, true)
      boundary(p)
      compare(bp.cancellable, false)
      compare(bp.cancel(), false)
      // A new request cannot replace one that is already saving.
      compare(bp.start(["omasync", "--panel", "other"]), -1)
      compare(MockBus.procs.length, 1)
      compare(MockBus.signalCalls, 0)
      p.emitStdout('{"v":1,"ok":true,"data":{"id":"abc123"}}')
      p.finish(0)
      compare(root.okResults.length, 1)
      compare(root.okResults[0].data.id, "abc123")
      compare(root.failResults.length, 0)
    }

    function test_boundary_after_cancel_reports_what_happened() {
      let p = begin()
      compare(bp.cancel(), true)
      boundary(p)
      // The kill timer also stands down.
      wait(180)
      compare(MockBus.signalsSent.map(s => s.sig), [15])
      compare(bp.running, true)
      p.emitStdout('{"v":1,"ok":true,"data":1}')
      p.finish(0)
      compare(root.okResults.length, 1)
      root.okResults = []
      p = begin()
      compare(bp.cancel(), true)
      boundary(p)
      p.emitStdout("{broken")
      p.finish(1)
      compare(onlyFailure("unknown_outcome").what, "Unable to parse Omasync output.")
    }

    function test_requests_can_opt_out_of_cancellation() {
      const p = begin({ cancellable: false })
      compare(bp.cancel(), false)
      p.emitStdout('{"v":1,"ok":true,"data":1}')
      p.finish(0)
      compare(root.okResults.length, 1)
      // The next request starts cancellable again.
      begin()
      compare(bp.cancellable, true)
    }

    function test_new_request_replaces_the_previous_one() {
      const oldReq = bp.start(["omasync", "--panel", "list"])
      const oldProc = last()
      const newReq = bp.start(["omasync", "--panel", "list"])
      const newProc = last()
      compare(root.failResults.length, 1)
      compare(root.failResults[0].outcome, "cancelled")
      compare(root.failResults[0].reqId, oldReq)
      wait(160)
      compare(bp.running, true)
      compare(root.failResults.length, 1)
      newProc.emitStdout('{"v":1,"ok":true,"data":[]}')
      newProc.finish(0)
      oldProc.finish(1)
      compare(root.okResults.length, 1)
      compare(root.okResults[0].meta.reqId, newReq)
      compare(root.failResults.length, 1)
    }

    // Progress events on stderr

    function test_progress_events_ignore_noise_and_reset() {
      const p = begin()
      p.emitStderr("arbitrary noisy utf8 stderr caf\u00e9\n")
      p.emitStderr("@omasync not json\n@omasync 4\n@omasync null\n")
      p.emitStderr('@omasync {"event":"progress","stage":"caf\u00e9"}\n')
      compare(bp.progressStage, "")
      p.emitStderr('@omasync {"event":"prog')
      p.emitStderr('ress","stage":"fetch"}\r\n@omasync {"event":"progress","stage":"merge"}\n')
      compare(bp.progressStage, "merge")
      p.emitStdout('{"v":1,"ok":true,"data":{}}')
      p.finish(0)
      compare(root.okResults.length, 1)
      compare(root.failResults.length, 0)
      begin()
      compare(bp.progressStage, "")
    }

    function test_oversized_stderr_line_hides_events_until_the_newline() {
      const p = begin()
      p.emitStderr("z".repeat(9000))
      boundary(p)
      compare(bp.cancellable, true)
      boundary(p)
      compare(bp.cancellable, false)
      p.emitStdout('{"v":1,"ok":true,"data":{}}')
      p.finish(0)
      compare(root.okResults.length, 1)
    }

    // Checkpoint review owns a worker of its own.

    function test_checkpoint_generation_survives_hiding_and_stops_on_leaving() {
      const row = { name: ".config/a", code: " M" }
      fakePanel.composing = true
      review.visible = true
      review.begin([row], [], [row])
      review.generate()
      compare(MockBus.procs.length, 1)
      compare(args(), ["suggest", "--", ".config/a"])
      compare(last().command.slice(0, 2), ["/fake/omasync", "--panel"])
      review.visible = false
      compare(MockBus.signalsSent.length, 0)
      fakePanel.composing = false
      compare(MockBus.signalsSent.length, 1)
      last().finish(1)
      compare(review.error, "")
      review.visible = true
    }
  }
}

import QtQuick
import QtTest
import Quickshell
import Quickshell.Io

TestCase {
  id: tc
  required property var dash
  required property var host
  required property var words
  when: windowShown

  function last() {
    return MockBus.procs[MockBus.procs.length - 1]
  }

  function args(p) {
    const proc = p || last()
    return proc && proc.command ? proc.command.slice(2) : []
  }

  function reply(data, more) {
    const p = last()
    p.emitStdout(JSON.stringify(Object.assign({ v: 1, ok: true, data: data, truncated: false }, more || {})))
    p.finish(0)
    wait(5)
  }

  function replyError(e) {
    const p = last()
    p.emitStdout(
      JSON.stringify(
        Object.assign(
          { v: 1, ok: false, what: "Broken", todo: "Do", details: "", failure: "Broken Do" },
          e || {}
        )
      )
    )
    p.finish(1)
    wait(5)
  }

  function walk(o, out) {
    if (!o) return out
    out.push(o)
    const kids = o.children || []
    for (let i = 0; i < kids.length; i++) walk(kids[i], out)
    return out
  }

  function find(fn, root) {
    const items = walk(root || dash, [])
    for (let i = 0; i < items.length; i++) {
      if (fn(items[i])) return items[i]
    }
    return null
  }

  function findAll(fn, root) {
    return walk(root || dash, []).filter(fn)
  }

  function shown(text, root) {
    return find(function(o) { return o.visible && o.text === text }, root)
  }

  function key(k, m) {
    keyClick(k, m || Qt.NoModifier)
    wait(1)
  }

  // Finish every active process, including refreshes started by replies, before the next test.
  function drain() {
    for (let i = 0; i < 20; i++) {
      const live = MockBus.procs.filter(function(p) { return p && p.running })
      if (!live.length) {
        wait(5)
        if (!MockBus.procs.some(function(p) { return p && p.running })) return
      }
      for (let j = 0; j < live.length; j++) live[j].finish(1)
      wait(5)
    }
    fail("processes never settled")
  }
}

import QtQuick
import qs.Commons
import "../components"

EntryList {
  id: files
  readonly property bool changes: panel.sub === 0
  model: {
    if (panel.tab !== 0) return []
    if (!panel.ready) return [{label:"setup", key:"setup", note:panel.t("setupHint")}]
    if (!changes) return panel.filtered
    const drift = panel.s.drift || []
    return (drift.length ? [{key:"plan",label:"plan",note:drift.join(", ")}] : []).concat(
      panel.filterRows(panel.s.files))
  }
  emptyText: panel.query ? panel.t("noMatchingFiles") : !changes ?
             panel.t(["","noTracked","noUntracked","noIgnored"][panel.sub] || "empty") :
             panel.s.ahead || panel.s.behind || panel.s.error ? panel.t("noEdits") : "✓  " + panel.t("clean")
  actions: {
    if (!panel.ready) return ["setup"]
    const result = panel.selected.length ?
      [["commit","stage","unstage"],["untrack","untrack-ignore"],["add","ignore"],["unignore"]][panel.sub] || [] :
      ["commit","push","pull","check"]
    if (panel.offset) result.push("previous")
    if (panel.more) result.push("next")
    return result
  }
  delegate: FileRow {
    id: row
    chosen: files.panel.selected.includes(entry.name)
    onActivated: multi => multi ? files.panel.select(entry) : files.panel.openRow(entry)
  }
  function fileActions(r) {
    if (r.code === "untracked") return ["edit","add","ignore"]
    if (r.code === "ignored") return ["unignore"]
    if (r.code === "tracked") return ["edit","history","untrack","untrack-ignore"]
    return ["diff","edit",r.code[0] !== " " ? "unstage" : "stage","discard"]
  }
}

import QtQuick
import qs.Commons
import "../components"

EntryList {
  id: files
  readonly property bool changes: panel.sub === 0
  model: {
    if (panel.tab !== 0) return []
    if (panel.hasStatusError) return []
    if (!panel.ready) return [{label:"setup", key:"setup", note:panel.t("setupHint")}]
    return changes ? panel.filterRows(panel.s.files) : panel.filtered
  }
  emptyText: panel.hasStatusError ? "" :
             panel.query ? panel.t("noMatchingFiles") :
             panel.folder ? panel.t("emptyFolder") :
             !changes ? panel.t(["","noTracked","noUntracked","noIgnored"][panel.sub] || "empty") :
             panel.s.ahead || panel.s.behind || panel.s.error ? panel.t("noEdits") : "✓  " + panel.t("clean")
  actions: {
    if (panel.hasStatusError) return []
    if (!panel.ready) return ["setup"]
    const hasSelectedDir = panel.selected.some(p => p.endsWith("/"))
    const result = panel.selected.length ?
      (panel.sub === 2 && hasSelectedDir ? ["ignore"] :
      [["commit","stage","unstage"],["untrack","untrack-ignore"],["add","ignore"],["unignore"]][panel.sub] || []) :
      ["commit","push","pull","check"]
    if (!panel.selected.length && panel.folder && !panel.query) {
      if (panel.sub === 2 && panel.folderInfo.can_ignore) result.unshift("ignore-folder")
      if (panel.sub === 3 && panel.folderInfo.can_unignore) result.unshift("unignore-folder")
    }
    if (!panel.selected.length && panel.sub === 3) result.push("edit-gitignore")
    if (panel.paged && (panel.offset > 0 || panel.more)) result.push("previous", "next")
    return result
  }
  delegate: FileRow {
    id: row
    chosen: files.panel.selected.includes(entry.name)
    onActivated: multi => multi ? files.panel.select(entry) : files.panel.openRow(entry)
  }
  function fileActions(r) {
    if (r.code === "untracked") return ["edit","add","ignore"]
    if (r.code === "ignored") return r.protected ? [] : ["unignore"]
    if (r.code === "tracked") return ["edit","history","untrack","untrack-ignore"]
    return ["diff","edit",r.code[0] !== " " ? "unstage" : "stage","discard"]
  }
}

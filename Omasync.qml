import QtQuick
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui

Panel {
  id: root
  moduleName: "braydonw.omasync"
  ipcTarget: "braydonw.omasync"
  implicitWidth: icon.implicitWidth
  implicitHeight: icon.implicitHeight
  readonly property string executable: decodeURIComponent(String(Qt.resolvedUrl("bin/omasync")).replace(/^file:\/\//, ""))
  property var summary: ({ files: [] })
  property string preview: ""
  property bool fetching: false
  property double closedAt: 0
  readonly property int resetIdleMs: 5 * 60 * 1000
  readonly property string indicator: {
    const s = summary
    if (preview) return preview
    if (fetching) return "busy"
    if (s.error || s.conflict) return "error"
    if (!s.configured || !s.ready) return "setup"
    if (s.ahead && s.behind) return "diverged"
    if (s.behind) return "behind"
    if (s.ahead) return "ahead"
    return s.files.length ? "dirty" : "clean"
  }
  readonly property var glyphs: ({
    clean: "󰘬", dirty: "󱓊", ahead: "󰅧", behind: "󰅢",
    diverged: "󰘭", error: "󰧠", busy: "󱓍", setup: "󱁿"
  })
  Commons.Translations { id: translations; directory: Qt.resolvedUrl("i18n") }
  function refresh() {
    if (!status.running) status.running = true
  }
  function accept(raw) {
    try {
      const next = JSON.parse(raw)
      if (!Array.isArray(next.files)) throw new Error(next.failure || translations.t("failed"))
      summary = next
    } catch (e) { summary = {files: [], error: String(e)} }
  }
  Component.onCompleted: refresh()
  onOpenedChanged: {
    if (opened) {
      refresh()
      const page = card.ensureContent()
      if (page) {
        if (!closedAt || Date.now() - closedAt >= resetIdleMs) page.resetPanel()
        else page.reopenPanel()
      }
    } else {
      closedAt = Date.now()
    }
  }
  Process {
    id: status
    command: [root.executable, "--json", "status"]
    stdout: StdioCollector { onStreamFinished: root.accept(text) }
  }
  FileView {
    path: Quickshell.env("HOME") + "/.local/state/omasync/status.json"
    watchChanges: true
    printErrors: false
    onFileChanged: reload()
    onLoaded: if (!status.running && text()) root.accept(text())
  }
  BarIconButton {
    id: icon
    anchors.fill: parent
    bar: root.bar
    text: root.glyphs[root.indicator] || "󰘬"
    active: root.indicator === "error" || root.indicator === "diverged"
    tooltipText: {
      if (!root.preview && root.summary.conflict) return translations.t("status.conflict")
      if (root.indicator === "behind" && root.summary.files.length) return translations.t("status.dirtyBehind")
      return translations.t("status." + root.indicator)
    }
    onPressed: function(b) {
      if (b === Qt.MiddleButton) root.refresh()
      else root.toggle()
    }
  }
  KeyboardPanel {
    id: card
    owner: root
    bar: root.bar
    anchorItem: icon
    open: root.opened
    focusTarget: loadedContent
    contentWidth: fittedContentWidth(Style.space(526))
    contentHeight: fittedContentHeight(Style.space(484))
    content: Dashboard {
      host: root
      strings: translations
      anchors.fill: parent
    }
  }
}

import QtQuick
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "components"

Panel {
  id: root
  moduleName: "braydonw.omasync"
  ipcTarget: "braydonw.omasync"
  implicitWidth: icon.implicitWidth
  implicitHeight: icon.implicitHeight
  readonly property string executable: decodeURIComponent(String(Qt.resolvedUrl("bin/omasync")).replace(/^file:\/\//, ""))
  property var summary: ({ files: [] })
  // Kept apart from the summary, so the header still shows it after an error.
  property var build: ({})
  property string preview: ""
  property bool fetching: false
  property bool refreshQueued: false
  property int summaryEpoch: 0
  property int _pendingEpoch: 0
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
  signal summaryAboutToChange()
  Commons.Translations { id: translations; directory: Qt.resolvedUrl("i18n") }

  function _peers() {
    return bar && typeof bar.moduleWidgets === "function" ? bar.moduleWidgets(moduleName) : []
  }

  function _statusLeader() {
    const peers = _peers()
    if (!peers || !peers.length) return root
    for (let i = 0; i < peers.length; i++) {
      if (peers[i] && peers[i].opened) return peers[i]
    }
    return peers[0] || root
  }

  function _isStatusLeader() {
    return _statusLeader() === root
  }

  function _bumpStatusEpoch() {
    let maxEpoch = root.summaryEpoch
    const peers = _peers()
    if (peers && peers.length) {
      for (let i = 0; i < peers.length; i++) {
        const peer = peers[i]
        if (peer && typeof peer.summaryEpoch === "number" && peer.summaryEpoch > maxEpoch) {
          maxEpoch = peer.summaryEpoch
        }
      }
    }
    const nextEpoch = maxEpoch + 1
    root.summaryEpoch = nextEpoch
    if (peers && peers.length) {
      for (let i = 0; i < peers.length; i++) {
        const peer = peers[i]
        if (peer && peer !== root && typeof peer.summaryEpoch === "number") {
          peer.summaryEpoch = nextEpoch
        }
      }
    }
    return nextEpoch
  }

  function cancelPendingRefresh() {
    refreshQueued = false
    if (statusProc.running) statusProc.cancel()
  }

  function applySummary(next, epoch) {
    if (typeof epoch === "number" && epoch > summaryEpoch) summaryEpoch = epoch
    summaryAboutToChange()
    if (next && next.omasync) build = next.omasync
    summary = next
  }

  function broadcastSummary(next, epoch) {
    if (typeof epoch === "number" && epoch < root.summaryEpoch) return
    applySummary(next, epoch)
    const peers = _peers()
    if (!peers || !peers.length) return
    for (let i = 0; i < peers.length; i++) {
      const peer = peers[i]
      if (peer && peer !== root && typeof peer.applySummary === "function") {
        peer.applySummary(next, epoch)
      }
    }
  }

  function refresh() {
    const leader = _statusLeader()
    if (leader && leader !== root && typeof leader.refresh === "function") {
      leader.refresh()
      return
    }
    if (statusProc.running) {
      refreshQueued = true
      return
    }
    const peers = _peers()
    if (peers && peers.length) {
      for (let i = 0; i < peers.length; i++) {
        const peer = peers[i]
        if (peer && peer !== root && typeof peer.cancelPendingRefresh === "function") {
          peer.cancelPendingRefresh()
        }
      }
    }
    root._pendingEpoch = _bumpStatusEpoch()
    statusProc.start([root.executable, "--panel", "status"], { expectedType: "object" })
  }

  function onStatusFileChanged() {
    if (!_isStatusLeader()) return
    statusCoalesce.restart()
  }

  Component.onCompleted: Qt.callLater(function() {
    if (_isStatusLeader()) refresh()
    else {
      const peers = _peers()
      if (peers && peers.length) {
        let best = null
        for (let i = 0; i < peers.length; i++) {
          const peer = peers[i]
          if (peer && peer !== root && peer.summary) {
            if (!best || (peer.summaryEpoch || 0) >= (best.summaryEpoch || 0)) best = peer
          }
        }
        if (best) {
          // The latest summary can be an error, which has no build.
          if (best.build) build = best.build
          applySummary(best.summary, best.summaryEpoch || 0)
        }
      }
    }
  })
  onOpenedChanged: {
    if (opened) {
      const page = card.ensureContent()
      if (page) {
        if (!closedAt || Date.now() - closedAt >= resetIdleMs) page.resetPanel()
        else page.reopenPanel()
      } else {
        refresh()
      }
    } else {
      closedAt = Date.now()
    }
  }

  Timer {
    id: statusCoalesce
    interval: 40
    repeat: false
    onTriggered: root.refresh()
  }

  BoundedProcess {
    id: statusProc
    maxStdoutBytes: 513 * 1024
    expectedType: "object"
    onSucceeded: function(data) {
      if (Array.isArray(data && data.files)) {
        root.broadcastSummary(data, root._pendingEpoch)
      } else {
        root.broadcastSummary(
          { files: [], error: translations.t("failed"), statusError: true },
          root._pendingEpoch
        )
      }
      if (root.refreshQueued) {
        root.refreshQueued = false
        Qt.callLater(root.refresh)
      }
    }
    onFailed: function(err) {
      if (err && err.outcome !== "cancelled") {
        root.broadcastSummary({
          files: [],
          error: (err.what || err.failure || translations.t("failed")),
          todo: (err.todo || ""),
          statusError: true
        }, root._pendingEpoch)
      }
      if (root.refreshQueued) {
        root.refreshQueued = false
        Qt.callLater(root.refresh)
      }
    }
  }

  FileView {
    id: statusWatcher
    path: Quickshell.env("HOME") + "/.local/state/omasync/status.json"
    preload: false
    watchChanges: true
    printErrors: false
    onFileChanged: root.onStatusFileChanged()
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

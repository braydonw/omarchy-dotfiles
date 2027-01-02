import QtQuick
import QtQuick.Layouts
import qs.Commons
import qs.Commons as Commons
import "../components"

ColumnLayout {
  id: review
  required property var panel
  property var changes: []
  property var picked: []
  property string error: ""
  property string notice: ""
  property int edits: 0
  property int startEdits: 0
  property int groupStartEdits: 0
  property int genRequestId: 0
  property string genMode: ""
  property var groups: []
  property int groupIndex: -1
  property int groupStepNumber: 0
  property int groupStepTotal: 0
  property var notSent: []
  property int notSentCount: 0
  property var groupDigests: ({})
  readonly property bool entering: message.activeFocus
  readonly property bool busy: generator.running || panel.busy
  readonly property bool canSave: !!picked.length && !busy
  readonly property bool canGroup: !groupingActive && picked.length >= 2 && !busy
  readonly property bool groupingActive: groupIndex >= 0 && groupIndex < groups.length
  readonly property bool hasNextGroup: groupingActive && groupIndex < groups.length - 1
  readonly property bool isLastGroup: !groupingActive || groupIndex === groups.length - 1
  readonly property bool canSkip: groupingActive && hasNextGroup && !busy
  readonly property bool allPicked: !!changes.length && changes.every(r => picked.includes(r.name))
  readonly property string subject: message.text
  readonly property int currentIndex: list.currentIndex
  readonly property var displayChanges: {
    if (!groupingActive) return changes
    const cur = groups[groupIndex]
    const inGroup = (cur && Array.isArray(cur.files)) ? cur.files : []
    if (!inGroup.length) return changes
    const inSet = {}
    for (let i = 0; i < inGroup.length; i++) inSet[inGroup[i]] = true
    const head = []
    const tail = []
    for (let j = 0; j < changes.length; j++) {
      const row = changes[j]
      if (inSet[row.name]) head.push(row)
      else tail.push(row)
    }
    return head.concat(tail)
  }
  readonly property var currentChange: displayChanges[list.currentIndex] || null
  spacing: Style.space(8)

  function _baseNotice() {
    const count = Math.max(notSentCount, notSent.length)
    return count ? panel.count("groupNotSent", count) : ""
  }
  function clearPlan() {
    groups = []
    groupIndex = -1
    groupStepNumber = 0
    groupStepTotal = 0
    notSent = []
    notSentCount = 0
    groupDigests = ({})
    notice = ""
    groupStartEdits = edits
  }
  function _applyGroup(idx, stepNum, stepTotal, keepMessage) {
    groupIndex = idx
    groupStepNumber = stepNum
    groupStepTotal = stepTotal
    const grp = groups[idx] || ({ files: [], subject: "" })
    const available = {}
    for (let i = 0; i < changes.length; i++) available[changes[i].name] = true
    picked = (grp.files || []).filter(p => !!available[p])
    if (!keepMessage) {
      message.text = grp.subject || ""
      groupStartEdits = edits
    }
    error = ""
    notice = _baseNotice()
    list.currentIndex = 0
    list.positionViewAtBeginning()
  }
  function begin(files, selected, matches) {
    changes = files
    const staged = matches.filter(r => r.code[0] !== " ").map(r => r.name)
    picked = selected.length ? files.filter(r=>selected.includes(r.name)).map(r=>r.name) :
             staged.length ? staged : matches.map(r => r.name)
    message.text = ""; error = ""; genRequestId = 0; genMode = ""
    clearPlan()
    list.currentIndex = 0
    list.positionViewAtBeginning()
    panel.actionFocus = -1
    panel.forceActiveFocus()
  }
  function toggle(r) {
    if (!r || busy) return
    picked = picked.includes(r.name) ? picked.filter(p => p !== r.name) : picked.concat(r.name)
    error = ""
  }
  function toggleAll() {
    if (busy || !changes.length) return
    picked = allPicked ? [] : changes.map(r => r.name)
    error = ""
  }
  function generate() {
    if (!canSave) return
    error = ""
    startEdits = edits
    genMode = "subject"
    genRequestId = generator.activeId + 1
    const started = generator.start(
      [panel.host.executable, "--panel", "suggest", "--"].concat(picked),
      { expectedType: "string" }
    )
    if (started <= 0 && !error) error = panel.t("failed")
  }
  function group() {
    if (!canGroup) return
    error = ""
    notice = ""
    startEdits = edits
    genMode = "group"
    genRequestId = generator.activeId + 1
    const started = generator.start(
      [panel.host.executable, "--panel", "suggest", "--groups", "--"].concat(picked),
      { expectedType: "object" }
    )
    if (started <= 0 && !error) error = panel.t("failed")
  }
  function skipGroup() {
    if (!canSkip) return
    _applyGroup(groupIndex + 1, groupStepNumber + 1, groupStepTotal, false)
    panel.actionFocus = -1
    panel.forceActiveFocus()
  }
  function hasStaleDigests(fileOids) {
    if (!fileOids || typeof fileOids !== "object") return false
    if (edits !== groupStartEdits || !message.text.trim()) return false
    for (let i = 0; i < picked.length; i++) {
      const p = picked[i]
      if (Object.prototype.hasOwnProperty.call(groupDigests, p) && fileOids[p] && groupDigests[p] !== fileOids[p]) {
        return true
      }
    }
    return false
  }
  function markStaleDigests(fileOids) {
    const next = Object.assign({}, groupDigests)
    if (fileOids && typeof fileOids === "object") {
      const keys = Object.keys(fileOids)
      for (let i = 0; i < keys.length; i++) next[keys[i]] = fileOids[keys[i]]
    }
    groupDigests = next
    notice = panel.t("groupStaleEdit")
  }
  function advanceAfterCommit(committedPaths) {
    const doneSet = {}
    const committed = Array.isArray(committedPaths) ? committedPaths : []
    for (let i = 0; i < committed.length; i++) doneSet[committed[i]] = true
    changes = changes.filter(r => !doneSet[r.name])
    const prevNotSentLen = notSent.length
    notSent = notSent.filter(item => item && !doneSet[item.path])
    notSentCount = Math.max(notSent.length, notSentCount - (prevNotSentLen - notSent.length))
    if (!groupingActive) {
      clearPlan()
      return false
    }
    const after = groups.slice(groupIndex + 1)
    const remaining = []
    for (let i = 0; i < after.length; i++) {
      const grp = after[i]
      const files = (grp.files || []).filter(p => !doneSet[p])
      if (files.length) remaining.push({ subject: grp.subject || "", files: files, ungrouped: !!grp.ungrouped })
    }
    if (!remaining.length) {
      clearPlan()
      return false
    }
    const dropped = after.length - remaining.length
    const nextStep = groupStepNumber + 1
    const nextTotal = Math.max(nextStep, groupStepTotal - dropped)
    groups = remaining
    _applyGroup(0, nextStep, nextTotal, false)
    panel.actionFocus = -1
    panel.forceActiveFocus()
    return true
  }
  function syncLiveChanges(freshFiles) {
    if (!Array.isArray(freshFiles)) return
    const liveSet = {}
    for (let i = 0; i < freshFiles.length; i++) liveSet[freshFiles[i].name] = true
    changes = freshFiles
    picked = picked.filter(p => !!liveSet[p])
    const prevNotSentLen = notSent.length
    notSent = notSent.filter(item => item && !!liveSet[item.path])
    notSentCount = Math.max(notSent.length, notSentCount - (prevNotSentLen - notSent.length))
    if (!groupingActive) return
    const cur = groups[groupIndex]
    const nextGroups = []
    for (let i = 0; i < groups.length; i++) {
      const grp = groups[i]
      const files = (grp.files || []).filter(p => !!liveSet[p])
      if (files.length || i === groupIndex) {
        nextGroups.push({ subject: grp.subject || "", files: files, ungrouped: !!grp.ungrouped })
      }
    }
    if (!nextGroups.length) {
      clearPlan()
      return
    }
    const curFiles = (cur && Array.isArray(cur.files)) ? cur.files.filter(p => !!liveSet[p]) : []
    if (!curFiles.length && nextGroups.length > 1) {
      nextGroups.splice(groupIndex, 1)
      groups = nextGroups
      const nextIdx = Math.min(groupIndex, groups.length - 1)
      const nextTotal = Math.max(groupStepNumber, groupStepTotal - 1)
      _applyGroup(nextIdx, groupStepNumber, nextTotal, false)
    } else {
      groups = nextGroups
      if (notice !== panel.t("groupStaleEdit")) notice = _baseNotice()
    }
  }
  function handle(k,dy,ctrl,shift) {
    if (dy) {
      panel.forceActiveFocus()
      panel.actionFocus = -1
      list.move(dy)
    } else if (k===Qt.Key_Space && panel.actionFocus < 0) toggle(list.current)
    else if (k===Qt.Key_A && !ctrl && panel.actionFocus < 0) toggleAll()
    else if (k===Qt.Key_G && !ctrl && panel.actionFocus < 0) {
      if (shift) {
        if (canGroup) group()
        else if (!groupingActive && !busy) notice = panel.t("tip.groupNeedTwo")
      } else generate()
    }
    else if (k===Qt.Key_M) message.forceActiveFocus()
  }
  onVisibleChanged: if (!visible && !panel.helpOpen) {
    genRequestId = 0
    generator.cancel()
  }
  BoundedProcess {
    id: generator
    maxStdoutBytes: 65 * 1024
    expectedType: "string"
    onSucceeded: function(data, meta) {
      if (!review.visible || !meta || meta.reqId !== review.genRequestId) return
      if (review.genMode === "group") {
        const rawGroups = (data && Array.isArray(data.groups)) ? data.groups : []
        const available = {}
        for (let i = 0; i < review.changes.length; i++) available[review.changes[i].name] = true
        const valid = []
        for (let i = 0; i < rawGroups.length; i++) {
          const grp = rawGroups[i]
          const files = (grp && Array.isArray(grp.files)) ? grp.files.filter(p => !!available[p]) : []
          if (files.length) valid.push({ subject: String(grp.subject || ""), files: files, ungrouped: !!grp.ungrouped })
        }
        review.notSent = (data && Array.isArray(data.not_sent)) ? data.not_sent : []
        review.notSentCount = (data && typeof data.not_sent_count === "number")
          ? Math.max(data.not_sent_count, review.notSent.length)
          : review.notSent.length
        review.groupDigests = (data && data.digests && typeof data.digests === "object") ? data.digests : ({})
        const keepMsg = review.edits !== review.startEdits
        if (!valid.length) {
          review.groups = []
          review.groupIndex = -1
          review.groupStepNumber = 0
          review.groupStepTotal = 0
          review.notice = review._baseNotice()
          return
        }
        if (valid.length === 1) {
          review.groups = []
          review.groupIndex = -1
          review.groupStepNumber = 0
          review.groupStepTotal = 0
          review.picked = valid[0].files
          if (!keepMsg) {
            message.text = valid[0].subject
            review.groupStartEdits = review.edits
          }
          review.error = ""
          review.notice = review._baseNotice()
          list.currentIndex = 0
          list.positionViewAtBeginning()
          return
        }
        review.groups = valid
        review._applyGroup(0, 1, valid.length, keepMsg)
        return
      }
      // Keep anything typed, pasted, or cleared since the request.
      if (review.edits === review.startEdits) {
        message.text = data
        review.groupStartEdits = review.edits
        if (review.notice === review.panel.t("groupStaleEdit")) review.notice = review._baseNotice()
      }
    }
    onFailed: function(err) {
      if (!review.visible || !err || err.reqId !== review.genRequestId || err.outcome === "cancelled") return
      review.error = (err && (err.failure || err.what)) || review.panel.t("failed")
    }
  }
  RowLayout {
    Layout.fillWidth: true
    Label {
      Layout.fillWidth: true
      text: {
        if (!review.groupingActive) return review.panel.t("newCheckpoint")
        const cur = review.groups[review.groupIndex]
        const key = cur && cur.ungrouped ? "groupStepUngrouped" : "groupStep"
        return review.panel.t(key)
          .arg(Commons.I18n.formatNumber(review.groupStepNumber))
          .arg(Commons.I18n.formatNumber(review.groupStepTotal))
      }
      font.bold: true
    }
    Label {
      color: review.panel.accent
      text: review.panel.t("ofSelected").arg(Commons.I18n.formatNumber(review.picked.length))
            .arg(Commons.I18n.formatNumber(review.changes.length))
    }
    ActionButton {
      icon: "\u{F0328}"
      label: review.panel.t("groupChanges")
      tip: review.groupingActive ? review.panel.t("tip.groupActive") :
           review.picked.length < 2 && !review.busy ? review.panel.t("tip.groupNeedTwo") : review.panel.t("tip.groupChanges")
      enabled: review.canGroup
      onClicked: review.group()
    }
  }
  EntryList {
    id: list
    Layout.fillWidth: true
    Layout.fillHeight: true
    panel: review.panel
    model: review.displayChanges
    emptyText: review.panel.t("clean")
    delegate: FileRow {
      checkbox: true
      chosen: review.picked.includes(entry.name)
      onActivated: review.toggle(entry)
    }
  }
  Label {
    Layout.topMargin: Style.space(10)
    text: review.panel.t("message")
    font.bold: true
  }
  RowLayout {
    Layout.fillWidth: true
    Rectangle {
      Layout.fillWidth: true
      implicitHeight: Style.space(34)
      color: "transparent"
      border.color: message.activeFocus ? review.panel.accent : review.panel.selectedFill
      radius: Style.cornerRadius
      Field {
        id: message
        anchors.fill: parent
        anchors.margins: Style.space(6)
        executable: review.panel.host.executable
        strings: review.panel.strings
        onTextEdited: review.edits += 1
        hint: generator.running ? review.panel.t(review.genMode === "group" ? "grouping" : "generating") : review.panel.t("commitHint")
        onActiveFocusChanged: if (activeFocus) review.panel.actionFocus = -1
        Keys.onPressed: event => {
          if (event.accepted) return
          if ((event.modifiers & Qt.ControlModifier) && [Qt.Key_Return, Qt.Key_Enter].includes(event.key)) {
            event.accepted = true
            if (!event.isAutoRepeat) {
              const shift = !!(event.modifiers & Qt.ShiftModifier)
              if (!shift) review.panel.action("confirm")
              else if (review.isLastGroup) review.panel.action("publish")
            }
          } else if ([Qt.Key_Tab,Qt.Key_Backtab,Qt.Key_Return,Qt.Key_Enter].includes(event.key)) {
            event.accepted = true
            review.panel.forceActiveFocus()
            const confirmIdx = review.panel.actions.indexOf("confirm")
            review.panel.actionFocus = event.key === Qt.Key_Backtab ? 0 : (confirmIdx >= 0 ? confirmIdx : 1)
          }
        }
      }
    }
    ActionButton {
      icon: "\u{F0674}"
      label: review.panel.t("generate")
      enabled: review.canSave
      onClicked: review.generate()
    }
  }
  TipLabel {
    Layout.fillWidth: true
    visible: !!(review.error || message.pasteError || review.notice)
    text: review.error || message.pasteError || review.notice
    tip: truncated ? text : ""
    wrapMode: Text.Wrap
    maximumLineCount: 2
    opacity: (review.error || message.pasteError) ? 1 : 0.78
    font.pixelSize: Style.font.bodySmall
  }
}

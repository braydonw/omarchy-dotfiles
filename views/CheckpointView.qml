import QtQuick
import QtQuick.Layouts
import qs.Commons
import qs.Commons as Commons
import "../components"
import "../components/Safe.js" as Safe

ColumnLayout {
  id: review
  required property var panel
  property var changes: []
  property var picked: []
  property var preGroupPicked: []
  property var singleGroupFiles: []
  property string error: ""
  property bool errorFromGeneration: false
  property string notice: ""
  property int edits: 0
  property int startEdits: 0
  property int groupStartEdits: 0
  property int genRequestId: 0
  property string genMode: ""
  property var genPicked: []
  property int genGroupStep: 0
  property var groups: []
  property int groupIndex: -1
  property int groupStepNumber: 0
  property int groupStepTotal: 0
  property var notSent: []
  property int notSentCount: 0
  property var groupDigests: Object.create(null)
  readonly property bool entering: message.activeFocus
  readonly property bool composingActive: !!(panel && panel.composing)
  readonly property bool generating: generator.running && genRequestId > 0
  readonly property bool busy: generating || panel.busy
  readonly property bool canSave: !!picked.length && !busy
  readonly property bool canGroup: !groupingActive && picked.length >= 2 && !busy
  readonly property bool groupingActive: groupIndex >= 0 && groupIndex < groups.length
  readonly property bool hasNextGroup: {
    if (!groupingActive) return false
    for (let i = groupIndex + 1; i < groups.length; i++) {
      if (groups[i] && groups[i].state === "pending" && groups[i].files && groups[i].files.length) return true
    }
    return false
  }
  readonly property bool isLastGroup: !groupingActive || !hasNextGroup
  readonly property bool canSkip: groupingActive && hasNextGroup && !busy
  readonly property bool allPicked: !!changes.length && changes.every(r => picked.includes(r.name))
  readonly property string subject: message.text
  readonly property int currentIndex: list.currentIndex
  readonly property var notSentMap: {
    const map = Object.create(null)
    for (let i = 0; i < notSent.length; i++) {
      const item = notSent[i]
      if (item && item.path) map[item.path] = String(item.reason || "")
    }
    return map
  }
  readonly property var groupInfoMap: {
    const map = Object.create(null)
    if (!groupingActive) return map
    for (let i = 0; i < groups.length; i++) {
      const grp = groups[i]
      if (!grp || grp.state === "done") continue
      const files = Array.isArray(grp.files) ? grp.files : []
      for (let j = 0; j < files.length; j++) {
        map[files[j]] = {
          step: grp.step,
          index: i,
          subject: String(grp.subject || ""),
          ungrouped: !!grp.ungrouped
        }
      }
    }
    return map
  }
  readonly property var displayChanges: {
    if (!groupingActive && !notSent.length) return changes
    const byName = Object.create(null)
    for (let i = 0; i < changes.length; i++) byName[changes[i].name] = changes[i]
    const placed = Object.create(null)
    const out = []
    function pushPath(p) {
      if (p && !placed[p] && byName[p]) {
        placed[p] = true
        out.push(byName[p])
      }
    }
    if (groupingActive) {
      // 1. Current group at top
      const cur = groups[groupIndex]
      const curFiles = (cur && Array.isArray(cur.files)) ? cur.files : []
      for (let i = 0; i < curFiles.length; i++) pushPath(curFiles[i])
      // 2. Excluded (not_sent) files directly below current group
      for (let i = 0; i < changes.length; i++) {
        if (notSentMap[changes[i].name]) pushPath(changes[i].name)
      }
      // 3. Upcoming pending groups in group order
      for (let g = groupIndex + 1; g < groups.length; g++) {
        const grp = groups[g]
        if (!grp || grp.state !== "pending") continue
        const gFiles = Array.isArray(grp.files) ? grp.files : []
        for (let j = 0; j < gFiles.length; j++) pushPath(gFiles[j])
      }
      // 4. Skipped earlier groups (in order), then any remaining dirty files
      for (let g = 0; g < groups.length; g++) {
        const grp = groups[g]
        if (!grp || grp.state !== "skipped") continue
        const gFiles = Array.isArray(grp.files) ? grp.files : []
        for (let j = 0; j < gFiles.length; j++) pushPath(gFiles[j])
      }
      for (let i = 0; i < changes.length; i++) pushPath(changes[i].name)
      return out
    }
    // Single-group result with excluded files: grouped files -> not_sent -> other dirty files.
    for (let i = 0; i < singleGroupFiles.length; i++) pushPath(singleGroupFiles[i])
    for (let i = 0; i < changes.length; i++) {
      if (notSentMap[changes[i].name]) pushPath(changes[i].name)
    }
    for (let i = 0; i < changes.length; i++) pushPath(changes[i].name)
    return out
  }
  readonly property var currentChange: displayChanges[list.currentIndex] || null
  spacing: Style.space(8)

  onComposingActiveChanged: {
    if (!composingActive) cancelGeneration()
  }
  Component.onDestruction: cancelGeneration()

  function groupGlyph(n) {
    if (n >= 1 && n <= 20) return String.fromCharCode(0x245F + n)
    return "(" + Commons.I18n.formatNumber(n) + ")"
  }
  function rowBadge(entry) {
    if (!entry || entry.folder) return ""
    const reason = notSentMap[entry.name] || ""
    const ginfo = groupInfoMap[entry.name] || null
    if (!reason && !ginfo) return ""
    const parts = []
    if (entry.owner_only) parts.push(panel.t("ownerOnly"))
    if (reason) {
      const key = "notSent." + reason
      const tr = panel.t(key)
      const label = (tr && tr !== key) ? tr : reason
      parts.push(panel.t("notSentBadge").arg(label))
    } else if (ginfo) {
      const glyph = groupGlyph(ginfo.step)
      parts.push(ginfo.ungrouped ? panel.t("groupRowUngrouped").arg(glyph) : glyph)
    }
    return parts.join(" · ")
  }
  function rowBadgeTip(entry) {
    if (!entry || entry.folder) return ""
    const reason = notSentMap[entry.name] || ""
    const ginfo = groupInfoMap[entry.name] || null
    if (!reason && !ginfo) return ""
    const tips = []
    if (entry.owner_only) tips.push(panel.t("tip.ownerOnly"))
    if (reason) {
      const key = "tip.notSent." + reason
      const tr = panel.t(key)
      tips.push((tr && tr !== key) ? tr : panel.t("notSentBadge").arg(reason))
    } else if (ginfo) {
      const stepStr = Commons.I18n.formatNumber(ginfo.step)
      if (ginfo.ungrouped) tips.push(panel.t("tip.groupRowUngrouped").arg(stepStr))
      else if (ginfo.subject) tips.push(panel.t("tip.groupRowSubject").arg(stepStr).arg(Safe.tipText(ginfo.subject)))
      else tips.push(panel.t("tip.groupRow").arg(stepStr))
    }
    return tips.join("\n")
  }
  function cancelGeneration() {
    genRequestId = 0
    if (generator.running) generator.cancel()
  }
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
    groupDigests = Object.create(null)
    preGroupPicked = []
    singleGroupFiles = []
    notice = ""
    groupStartEdits = edits
  }
  function _findNextPending(listGroups, startIdx) {
    for (let i = Math.max(0, startIdx); i < listGroups.length; i++) {
      if (listGroups[i] && listGroups[i].state === "pending" && listGroups[i].files && listGroups[i].files.length) {
        return i
      }
    }
    return -1
  }
  function _recomputeUpcomingSteps(listGroups, activeIdx) {
    const cur = listGroups[activeIdx]
    const baseStep = cur ? cur.step : 0
    let nextStep = baseStep
    for (let i = activeIdx + 1; i < listGroups.length; i++) {
      if (listGroups[i] && listGroups[i].state === "pending" && listGroups[i].files && listGroups[i].files.length) {
        nextStep += 1
        listGroups[i].step = nextStep
      }
    }
    return nextStep
  }
  function setError(msg, fromGen) {
    errorFromGeneration = !!fromGen && !!msg
    error = String(msg || "")
  }
  function clearError() {
    errorFromGeneration = false
    error = ""
  }
  function exitGrouping() {
    if (!groupingActive || busy) return
    const available = Object.create(null)
    for (let i = 0; i < changes.length; i++) available[changes[i].name] = true
    const restored = (preGroupPicked || []).filter(p => !!available[p])
    const keepMsg = edits !== groupStartEdits
    clearPlan()
    if (restored.length) picked = restored
    if (!keepMsg) message.text = ""
    clearError()
    list.currentIndex = 0
    list.positionViewAtBeginning()
    panel.actionFocus = -1
    panel.forceActiveFocus()
  }
  function _applyGroup(idx, stepNum, stepTotal, keepMessage) {
    groupIndex = idx
    groupStepNumber = stepNum
    groupStepTotal = stepTotal
    const grp = groups[idx] || ({ files: [], subject: "" })
    const available = Object.create(null)
    for (let i = 0; i < changes.length; i++) available[changes[i].name] = true
    picked = (grp.files || []).filter(p => !!available[p])
    if (!keepMessage) {
      message.text = grp.subject || ""
      groupStartEdits = edits
    }
    clearError()
    notice = _baseNotice()
    list.currentIndex = 0
    list.positionViewAtBeginning()
  }
  function begin(files, selected, matches) {
    cancelGeneration()
    changes = files
    const staged = matches.filter(r => r.code[0] !== " ").map(r => r.name)
    picked = selected.length ? files.filter(r=>selected.includes(r.name)).map(r=>r.name) :
             staged.length ? staged : matches.map(r => r.name)
    message.text = ""; clearError(); genMode = ""
    clearPlan()
    list.currentIndex = 0
    list.positionViewAtBeginning()
    panel.actionFocus = -1
    panel.forceActiveFocus()
  }
  function toggle(r) {
    if (!r || busy) return
    picked = picked.includes(r.name) ? picked.filter(p => p !== r.name) : picked.concat(r.name)
    clearError()
    if (notice === panel.t("groupNeedTwo") && picked.length >= 2) notice = _baseNotice()
  }
  function toggleAll() {
    if (busy || !changes.length) return
    picked = allPicked ? [] : changes.map(r => r.name)
    clearError()
    if (notice === panel.t("groupNeedTwo") && picked.length >= 2) notice = _baseNotice()
  }
  function generate() {
    if (!canSave) return
    clearError()
    startEdits = edits
    genMode = "subject"
    genPicked = picked.slice()
    genGroupStep = groupingActive ? groupStepNumber : 0
    genRequestId = generator.activeId + 1
    const started = generator.start(
      [panel.host.executable, "--panel", "suggest", "--"].concat(picked),
      { expectedType: "string" }
    )
    if (started <= 0 && !error) setError(panel.t("failed"), true)
  }
  function group() {
    if (!canGroup) return
    clearError()
    notice = ""
    startEdits = edits
    preGroupPicked = picked.slice()
    singleGroupFiles = []
    genMode = "group"
    genRequestId = generator.activeId + 1
    const started = generator.start(
      [panel.host.executable, "--panel", "suggest", "--groups", "--"].concat(picked),
      { expectedType: "object" }
    )
    if (started <= 0 && !error) setError(panel.t("failed"), true)
  }
  function skipGroup() {
    if (!canSkip) return
    const updated = groups.map((g, i) => ({
      step: g.step,
      subject: g.subject || "",
      files: (g.files || []).slice(),
      ungrouped: !!g.ungrouped,
      state: i === groupIndex ? "skipped" : g.state
    }))
    const nextIdx = _findNextPending(updated, groupIndex + 1)
    if (nextIdx < 0) return
    const total = _recomputeUpcomingSteps(updated, nextIdx)
    groups = updated
    _applyGroup(nextIdx, updated[nextIdx].step, total, false)
    panel.actionFocus = -1
    panel.forceActiveFocus()
  }
  function hasStaleDigests(fileOids, checkedPaths, unedited, subjectText) {
    if (!fileOids || typeof fileOids !== "object") return false
    const paths = Array.isArray(checkedPaths) ? checkedPaths : picked
    const isUnedited = (unedited !== undefined) ? !!unedited : (edits === groupStartEdits)
    const subj = (subjectText !== undefined) ? String(subjectText || "") : message.text
    if (!isUnedited || !subj.trim()) return false
    for (let i = 0; i < paths.length; i++) {
      const p = paths[i]
      if (Object.prototype.hasOwnProperty.call(groupDigests, p) && fileOids[p] && groupDigests[p] !== fileOids[p]) {
        return true
      }
    }
    return false
  }
  function markStaleDigests(fileOids) {
    const next = Object.assign(Object.create(null), groupDigests)
    if (fileOids && typeof fileOids === "object") {
      const keys = Object.keys(fileOids)
      for (let i = 0; i < keys.length; i++) next[keys[i]] = fileOids[keys[i]]
    }
    groupDigests = next
    notice = panel.t("groupStaleEdit")
  }
  function advanceAfterCommit(committedPaths) {
    const doneSet = Object.create(null)
    const committed = Array.isArray(committedPaths) ? committedPaths : []
    for (let i = 0; i < committed.length; i++) doneSet[committed[i]] = true
    changes = changes.filter(r => !doneSet[r.name])
    preGroupPicked = preGroupPicked.filter(p => !doneSet[p])
    singleGroupFiles = singleGroupFiles.filter(p => !doneSet[p])
    const prevNotSentLen = notSent.length
    notSent = notSent.filter(item => item && !doneSet[item.path])
    notSentCount = Math.max(notSent.length, notSentCount - (prevNotSentLen - notSent.length))
    if (!groupingActive) {
      clearPlan()
      return false
    }
    const nextGroups = []
    let nextActive = -1
    for (let i = 0; i < groups.length; i++) {
      const grp = groups[i]
      const state = i === groupIndex ? "done" : grp.state
      if (state === "done") continue
      const files = (grp.files || []).filter(p => !doneSet[p])
      if (!files.length) continue
      const rec = {
        step: grp.step,
        subject: grp.subject || "",
        files: files,
        ungrouped: !!grp.ungrouped,
        state: state
      }
      if (nextActive < 0 && i > groupIndex && state === "pending") nextActive = nextGroups.length
      nextGroups.push(rec)
    }
    if (nextActive < 0) {
      clearPlan()
      return false
    }
    const total = _recomputeUpcomingSteps(nextGroups, nextActive)
    groups = nextGroups
    _applyGroup(nextActive, nextGroups[nextActive].step, total, false)
    panel.actionFocus = -1
    panel.forceActiveFocus()
    return true
  }
  function syncLiveChanges(freshFiles) {
    if (!Array.isArray(freshFiles)) return
    const curFocusedName = currentChange ? currentChange.name : ""
    const liveSet = Object.create(null)
    for (let i = 0; i < freshFiles.length; i++) liveSet[freshFiles[i].name] = true
    changes = freshFiles
    picked = picked.filter(p => !!liveSet[p])
    preGroupPicked = preGroupPicked.filter(p => !!liveSet[p])
    singleGroupFiles = singleGroupFiles.filter(p => !!liveSet[p])
    const prevNotSentLen = notSent.length
    notSent = notSent.filter(item => item && !!liveSet[item.path])
    notSentCount = Math.max(notSent.length, notSentCount - (prevNotSentLen - notSent.length))
    if (!groupingActive) {
      if (notice !== panel.t("groupStaleEdit") && notice !== panel.t("groupNeedTwo")) notice = _baseNotice()
      if (curFocusedName) {
        const idx = displayChanges.findIndex(r => r && r.name === curFocusedName)
        if (idx >= 0) list.currentIndex = idx
      }
      return
    }
    const nextGroups = []
    let nextCurIdx = -1
    let nextPendingAfterCur = -1
    for (let i = 0; i < groups.length; i++) {
      const grp = groups[i]
      if (!grp || grp.state === "done") continue
      const files = (grp.files || []).filter(p => !!liveSet[p])
      if (!files.length) continue
      const rec = {
        step: grp.step,
        subject: grp.subject || "",
        files: files,
        ungrouped: !!grp.ungrouped,
        state: grp.state
      }
      if (i === groupIndex) nextCurIdx = nextGroups.length
      else if (i > groupIndex && grp.state === "pending" && nextPendingAfterCur < 0) {
        nextPendingAfterCur = nextGroups.length
      }
      nextGroups.push(rec)
    }
    if (nextCurIdx >= 0) {
      const total = _recomputeUpcomingSteps(nextGroups, nextCurIdx)
      groups = nextGroups
      groupIndex = nextCurIdx
      groupStepNumber = nextGroups[nextCurIdx].step
      groupStepTotal = total
      if (notice !== panel.t("groupStaleEdit")) notice = _baseNotice()
      if (curFocusedName) {
        const idx = displayChanges.findIndex(r => r && r.name === curFocusedName)
        if (idx >= 0) list.currentIndex = idx
      }
      return
    }
    if (nextPendingAfterCur >= 0) {
      const total = _recomputeUpcomingSteps(nextGroups, nextPendingAfterCur)
      groups = nextGroups
      _applyGroup(nextPendingAfterCur, nextGroups[nextPendingAfterCur].step, total, false)
      return
    }
    // No pending groups remain (never resurrect skipped earlier groups).
    const restored = preGroupPicked.slice()
    const keepMsg = edits !== groupStartEdits
    clearPlan()
    if (restored.length) picked = restored
    if (!keepMsg) message.text = ""
    if (curFocusedName) {
      const idx = displayChanges.findIndex(r => r && r.name === curFocusedName)
      if (idx >= 0) list.currentIndex = idx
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
        else if (!groupingActive && !busy) notice = panel.t("groupNeedTwo")
      } else generate()
    }
    else if (k===Qt.Key_M) message.forceActiveFocus()
  }
  BoundedProcess {
    id: generator
    maxStdoutBytes: 65 * 1024
    expectedType: "string"
    onSucceeded: function(data, meta) {
      if (!panel.composing || !meta || meta.reqId !== review.genRequestId) return
      if (review.genMode === "group") {
        const rawGroups = (data && Array.isArray(data.groups)) ? data.groups : []
        const available = Object.create(null)
        for (let i = 0; i < review.changes.length; i++) available[review.changes[i].name] = true
        const valid = []
        for (let i = 0; i < rawGroups.length; i++) {
          const grp = rawGroups[i]
          const files = (grp && Array.isArray(grp.files)) ? grp.files.filter(p => !!available[p]) : []
          if (files.length) {
            valid.push({
              step: valid.length + 1,
              subject: String(grp.subject || ""),
              files: files,
              ungrouped: !!grp.ungrouped,
              state: "pending"
            })
          }
        }
        review.notSent = (data && Array.isArray(data.not_sent)) ? data.not_sent : []
        review.notSentCount = (data && typeof data.not_sent_count === "number")
          ? Math.max(data.not_sent_count, review.notSent.length)
          : review.notSent.length
        review.groupDigests = (data && data.digests && typeof data.digests === "object")
          ? Object.assign(Object.create(null), data.digests)
          : Object.create(null)
        const keepMsg = review.edits !== review.startEdits
        if (!valid.length) {
          review.groups = []
          review.groupIndex = -1
          review.groupStepNumber = 0
          review.groupStepTotal = 0
          review.singleGroupFiles = []
          review.notice = review._baseNotice()
          return
        }
        if (valid.length === 1) {
          review.groups = []
          review.groupIndex = -1
          review.groupStepNumber = 0
          review.groupStepTotal = 0
          review.singleGroupFiles = valid[0].files.slice()
          review.picked = valid[0].files
          if (!keepMsg) {
            message.text = valid[0].subject
            review.groupStartEdits = review.edits
          }
          review.clearError()
          review.notice = review._baseNotice()
          list.currentIndex = 0
          list.positionViewAtBeginning()
          return
        }
        review.singleGroupFiles = []
        review.groups = valid
        review._applyGroup(0, 1, valid.length, keepMsg)
        return
      }
      // Keep anything typed, pasted, or cleared since the request, and discard if the group or selection changed.
      const curStep = review.groupingActive ? review.groupStepNumber : 0
      const samePicked = Array.isArray(review.genPicked) &&
        review.genPicked.length === review.picked.length &&
        review.genPicked.every((p, i) => review.picked[i] === p)
      if (review.edits === review.startEdits && curStep === review.genGroupStep && samePicked) {
        message.text = data
        review.groupStartEdits = review.edits
        // Regenerating a fresh subject from live disk contents clears stale digest expectations
        // only for the intersection of generated files and the current group's files.
        const nextDigests = Object.assign(Object.create(null), review.groupDigests)
        const curGrp = review.groupingActive ? review.groups[review.groupIndex] : null
        const basis = Array.isArray(review.genPicked) ? review.genPicked : review.picked
        const basisSet = Object.create(null)
        for (let i = 0; i < basis.length; i++) basisSet[basis[i]] = true
        const scopeFiles = (curGrp && Array.isArray(curGrp.files))
          ? curGrp.files.filter(p => !!basisSet[p])
          : basis
        for (let i = 0; i < scopeFiles.length; i++) delete nextDigests[scopeFiles[i]]
        review.groupDigests = nextDigests
        if (review.notice === review.panel.t("groupStaleEdit")) review.notice = review._baseNotice()
      }
    }
    onFailed: function(err) {
      if (!panel.composing || !err || err.reqId !== review.genRequestId || err.outcome === "cancelled") return
      review.setError((err && (err.failure || err.what)) || review.panel.t("failed"), true)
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
      icon: review.groupingActive ? "\u{F0329}" : "\u{F0328}"
      label: review.panel.t(review.groupingActive ? "exitGrouping" : "groupChanges")
      tip: review.groupingActive ? review.panel.t("tip.exitGrouping") :
           review.picked.length < 2 && !review.busy ? review.panel.t("tip.groupNeedTwo") : review.panel.t("tip.groupChanges")
      enabled: review.groupingActive ? !review.busy : review.canGroup
      onClicked: review.groupingActive ? review.exitGrouping() : review.group()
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
      badge: review.rowBadge(entry)
      badgeTip: review.rowBadgeTip(entry)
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
        readOnly: review.panel.busy
        executable: review.panel.host.executable
        strings: review.panel.strings
        onTextEdited: review.edits += 1
        hint: review.generating ? review.panel.t(review.genMode === "group" ? "grouping" : "generating") : review.panel.t("commitHint")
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

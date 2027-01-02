import QtQuick
import QtQuick.Layouts
import Quickshell
import qs.Commons
import qs.Commons as Commons
import "components"
import "views"
import "Actions.js" as Actions
import "AppGroups.js" as AppGroups

Item {
  id: page
  required property var host
  required property var strings
  readonly property color ink: Commons.Color.popups.text
  readonly property color accent: Commons.Color.accent
  readonly property color warning: Commons.Color.warning
  readonly property color urgent: Commons.Color.urgent
  readonly property color selectedFill: Style.selectedFillFor(ink, accent)
  readonly property var s: host.summary
  readonly property var build: host.build || ({})
  // Releases run from main. Any other branch is a development checkout.
  readonly property string buildBranch: build.branch && build.branch !== "main" ? build.branch : ""
  readonly property bool hasStatusError: !!(s && (s.statusError || (!s.ready && s.error)))
  readonly property bool hasTimerWarning: !!(ready && !hasStatusError && s.timer && (s.timer.state === "inactive" || s.timer.state === "error"))
  readonly property string timerWarnHeadline: {
    const tm = s && s.timer
    if (!tm || !hasTimerWarning) return ""
    if (tm.state === "error") {
      const detailText = tm.result || tm.active_state || "failed"
      return tm.reason === "timer_failed"
        ? t("timerWarnTimerFailed").arg(detailText)
        : t("timerWarnServiceFailed").arg(detailText)
    }
    return tm.active_state === "not-found" ? t("timerWarnMissing") : t("timerWarnInactive")
  }
  readonly property string timerWarnTodo: {
    const tm = s && s.timer
    if (!tm || !hasTimerWarning) return ""
    if (tm.state === "error") return t("timerTodoInspect")
    return tm.active_state === "not-found" ? t("timerTodoMissing") : t("timerTodoEnable")
  }
  readonly property bool ready: !!s.ready && !!s.configured
  readonly property var tabs: ["files","apps","extras","history","settings"]
  readonly property string tabName: tabs[tab]
  readonly property var actionIcons: Actions.icons(Commons.I18n.rightToLeft)
  readonly property var filters: tab===0 ? ["changed","tracked","untracked","ignored"] :
                                 tab===1 ? ["user","defaults","catalog","all"] :
                                 tab===2 ? ["launchers","plugins","themes"] : []
  readonly property var list: [files,apps,extrasView,history,settings][tab]
  readonly property bool browsing: !item && !detail && !problem && !modal
  readonly property bool modal: !!pending || composing
  readonly property bool browsingCheckpoint: tab===3 && !!item && !detail && !problem && !modal
  readonly property bool busy: mutationWorker.running || readWorker.running
  readonly property string query: searching ? search.text.trim().toLowerCase() : ""
  readonly property bool paged: tab===0 && sub>=1
  readonly property bool browsingFolder: browsing && tab===0 && sub>=1 && !!folder
  readonly property var activeAppPath: tab===2 ? extrasPath : appPath
  readonly property var appBasePath: basePathFor(tab, sub)
  readonly property bool browsingAppFolder: browsing && (tab===1 || tab===2) && activeAppPath.length > appBasePath.length && !query
  readonly property var appRows: (tab===1 || tab===2) ? AppGroups.buildRows(entries, activeAppPath, query, k => page.t(k)) : []
  readonly property var filtered: paged ? entries : filterRows(entries)
  readonly property var scopes: s.profile && s.profile !== "shared" ? ["shared",s.profile,"local"] : ["shared","local"]
  property int tab: 0
  property int sub: 0
  property var entries: []
  property var selected: []
  property var info: ({})
  property var item: null
  property var pending: null
  property bool confirmLocked: false
  property var previewContext: null
  property string scope: "shared"
  property string launcherIconMode: "existing"
  property string launcherIconName: ""
  property string launcherIconFilter: ""
  property bool launcherIconEditing: false
  onItemChanged: if (launcherIconEditing && !apps.hasSavedIcon(item)) launcherIconEditing = false
  property string folder: ""
  property var folderInfo: ({})
  property var folderForward: []
  property var appPath: []
  property var appPathHistory: []
  property var appForward: []
  property var extrasPath: []
  property var extrasPathHistory: []
  property var extrasForward: []
  property string settingsForward: ""
  property string pendingAppFocusKey: ""
  property string pendingExtrasFocusKey: ""
  property string preSearchAppKey: ""
  property bool hadAppQuery: false
  property var tabFocusKeys: ({})
  property var tabFocusIndices: ({})
  property bool pagePreserveCursor: false
  property bool restoringSelection: false
  onQueryChanged: {
    if (tab !== 1 && tab !== 2) {
      hadAppQuery = false
      return
    }
    const hasQuery = !!query
    if (hasQuery && !hadAppQuery) {
      hadAppQuery = true
    } else if (!hasQuery && hadAppQuery) {
      hadAppQuery = false
      const key = preSearchAppKey
      preSearchAppKey = ""
      Qt.callLater(() => restoreAppSelection(key))
    }
  }
  property bool stepUpAfterAction: false
  property int offset: 0
  property bool more: false
  property int pageTotal: 0
  property bool searchTruncated: false
  property var models: ({})
  property string detail: ""
  property bool planReady: false
  onDetailChanged: if (!detail) planReady = false
  property string problem: ""
  property var problemInfo: null
  readonly property string reviewError: review.error
  property bool composing: false
  property bool searching: false
  property bool helpOpen: false
  property int actionFocus: -1
  property string readRequest: ""
  property bool readKeepError: false
  property int readEpoch: 0
  property int activeReadEpoch: 0
  property int listOmittedBytes: 0
  property var checkpointFiles: []
  property bool checkpointFilesLoaded: false
  property int checkpointOmittedBytes: 0
  readonly property int omittedBytes: browsingCheckpoint ? checkpointOmittedBytes : listOmittedBytes
  property var queuedRead: null
  property var readArgs: []
  property var deferredRead: null
  property bool pendingRefreshAfterMutation: false
  property var activeCommitPaths: []
  property bool activeCommitFromReview: false
  readonly property var actions: {
    if (composing) {
      if (review.groupingActive && review.hasNextGroup) return ["cancel","skipGroup","confirm"]
      return ["cancel","confirm","publish"]
    }
    if (pending) return pending.requiresVisibilityAck ? ["cancel","acknowledgePush"] : ["cancel","confirm"]
    if (detail && planReady && !problem) return ["back","apply"]
    if (detail || problem) return ["back"]
    if (!item) return list.actions
    if (item.id && item.sync === "detached") return ["back","compare"]
    if (item.id) return item.sync === "unpulled" ? ["back","compare","pull"] : ["back","compare","restore"]
    if (launcherIconEditing) return ["back","save"]
    return ["back"].concat(tab===1 || tab===2 ? apps.appActions(item, scope) : files.fileActions(item))
  }
  readonly property string focusedAction: actions[actionFocus] || ""
  function actionLabel(key) {
    if (key === "cancel" && composing && review.generating) return t("cancelGeneration")
    if (key === "cancel" && composing && review.groupingActive) return t("exitGrouping")
    if (key === "confirm" && composing) return t("newCheckpoint")
    if (key === "save" && launcherIconEditing) return t("saveIcon")
    if (key === "confirm" && pending?.terminal) return t("apply")
    if (key === "ignore-folder") return t(folderInfo.partial ? "ignoreUntrackedFolder" : "ignoreFolder")
    if (key === "unignore-folder") return t("unignoreFolder")
    if (key === "edit-gitignore") return t("editGitignore")
    return t(key)
  }
  function savedPreferenceAction(r, selectedScope) {
    if (!r) return ""
    const scopeName = selectedScope || scope || "shared"
    return r.preference_actions?.[scopeName] ||
      (scopeName === r.preference_scope ? r.desired : scopeName === r.inherited_scope ? r.inherited_action : "") || ""
  }
  function actionIcon(key) {
    if (key === "save" && launcherIconEditing) return actionIcons.confirm
    if (key === "forget" && (tab === 1 || tab === 2) && item) {
      const prefGlyph = Actions.preferenceIcon(savedPreferenceAction(item, scope))
      if (prefGlyph) return prefGlyph
    }
    return actionIcons[key] || ""
  }
  function actionTip(key) {
    if (key === "keep" || key === "exclude" || key === "skip" || key === "skipGroup") return t("tip." + key)
    if (key === "save") return t(launcherIconEditing ? "tip.saveIcon" : "tip.save")
    if (key === "forget" && (tab === 1 || tab === 2) && item) {
      const saved = savedPreferenceAction(item, scope)
      if (saved === "install") return t("clearPreference").arg(t("keep"))
      if (saved === "remove") return t("clearPreference").arg(t("exclude"))
      if (saved === "skip") return t("clearPreference").arg(t("skip"))
    }
    return actionLabel(key)
  }

  function t(k) { return strings.t(k) }
  function count(k,n) { return strings.tn(k,n).arg(Commons.I18n.formatNumber(n)) }
  function date(sec) { return new Date(sec*1000).toLocaleString(Qt.locale(Commons.I18n.formatLocale),"MMM d  HH:mm") }
  function listOf(v) { return AppGroups.toList(v) }
  function basePathFor(tabIdx, subIdx) {
    if (tabIdx !== 2) return []
    return [["launchers","plugins","themes"][subIdx] || "launchers"]
  }
  function displayName(r) {
    if (!r) return ""
    if (r.label) return t(r.label)
    if ((tab===1 || tab===2) && r.folder) return r.labelKey ? t(r.labelKey) : AppGroups.categoryLabel(r.path, k => page.t(k))
    if ((tab===1 || tab===2) && r.display_name) return r.display_name
    const name = String(r.name || "")
    const raw = tab===1 || tab===2 ? name.replace(/^(?:launcher|plugin|theme):/,"") : name
    if (browsingFolder && !query && raw.startsWith(folder+"/"))
      return raw.slice(folder.length+1)
    return raw
  }
  function appCategoryLabel(path) { return AppGroups.categoryPathLabel(path, k => page.t(k)) }
  function appBreadcrumb() {
    return AppGroups.breadcrumbText(activeAppPath, t(filters[sub]), k => page.t(k), appBasePath.length)
  }
  function scopeLabel(s) { return s==="local" ? t("localScope") : s==="shared" ? t("sharedScope") : settings.label(s) }
  function scopeFile(s) {
    return s==="shared" ? "config.toml" : s==="local" ? "local.toml" : s+".toml"
  }
  function scopePath(s) {
    const file = s==="shared" ? "config.toml" : s==="local" ? "local.toml" : "profiles/"+s+".toml"
    return "~/.config/omasync/" + file
  }
  function isAppDrifted(r) { return AppGroups.isDrifted(r) }
  function setScope(nextScope) {
    const previous = focusedAction
    scope=nextScope
    if (previous) actionFocus=Math.max(0, actions.indexOf(previous))
  }
  function appType(r) { return r.app_type ? t("app."+r.app_type) : "" }
  function preference(r) { return r.desired==="install" ? t("keep") : r.desired==="remove" ? t("exclude") : r.desired==="skip" ? t("skip") : "" }
  function launcherAdoptable(r) { return apps.isAdoptableLauncher(r) }
  function launcherPicking(r) { return !!r && (launcherIconEditing || launcherAdoptable(r)) }
  // Start from the icon in use. An empty search keeps every suggestion visible.
  function presetLauncherIcon(r) {
    const opts = (r && r.icon_options) || ({})
    const current = String(opts.current || "")
    launcherIconFilter = ""
    if (opts.mode === "default") {
      launcherIconMode = "default"
      launcherIconName = ""
    } else if (opts.mode !== "theme" && opts.existing?.available) {
      launcherIconMode = "existing"
      launcherIconName = current
    } else {
      launcherIconMode = "theme"
      launcherIconName = current.replace(/\.(png|svg)$/i, "")
    }
  }
  function canSaveLauncher() {
    if (!item || !launcherPicking(item)) return true
    if (launcherIconEditing && !apps.canChangeIcon(item, scope)) return false
    if (launcherIconMode === "theme") {
      const name = String(launcherIconName || "").trim()
      return /^[a-zA-Z0-9_][a-zA-Z0-9._+-]{0,100}$/.test(name) && !name.endsWith(".png")
    }
    if (launcherIconMode === "existing")
      return !!(item.icon_options && item.icon_options.existing && item.icon_options.existing.available)
    return true
  }
  function launcherFileUrl(path) {
    const p = String(path || "")
    if (!p) return ""
    let full = p
    if (!p.startsWith("/")) {
      const home = String(Quickshell.env("HOME") || "").replace(/\/+$/, "")
      if (!home) return ""
      full = home + "/" + p
    }
    return "file://" + full.split("/").map(segment => encodeURIComponent(segment)).join("/")
  }
  function launcherSystemIconSource(iconName) {
    const name = String(iconName || "").trim()
    if (name !== "web-browser" && name !== "utilities-terminal") return ""
    if (typeof Quickshell.iconPath !== "function") return ""
    let resolved = ""
    try {
      resolved = String(Quickshell.iconPath(name, true) || "")
    } catch (e) {
      return ""
    }
    if (!resolved) return ""
    if (resolved.indexOf("file://") === 0) return resolved
    if (resolved.charAt(0) === "/") return launcherFileUrl(resolved)
    return ""
  }
  function launcherPreviewSource(r) {
    if (!r || !r.icon_options) return ""
    const opts = r.icon_options
    if (launcherIconMode === "theme") {
      const name = String(launcherIconName || "").trim()
      if (!name || !/^[A-Za-z0-9_][A-Za-z0-9._+-]*$/.test(name)) return ""
      const list = launcherSuggestionList(r)
      for (let i = 0; i < list.length; i++) {
        const suggestion = list[i]
        if (suggestion && suggestion.name === name && suggestion.preview)
          return launcherFileUrl(suggestion.preview)
      }
      return ""
    }
    if (launcherIconMode === "existing") {
      const existing = opts.existing || ({})
      return existing.preview ? launcherFileUrl(existing.preview) : ""
    }
    if (launcherIconMode === "default") return launcherSystemIconSource(opts.default)
    return ""
  }
  function launcherIconNote(r) {
    const opts = r && r.icon_options ? r.icon_options : null
    if (!opts) return ""
    if (launcherIconMode === "theme") {
      const name = String(launcherIconName || "").trim()
      const match = launcherSuggestionList(r).find(s => s.name === name)
      if (match && !match.active) return t("launcherInactiveIcon").arg(String(opts.active_set || ""))
      return t("launcherIconThemeNote")
    }
    if (launcherIconMode === "default") return t("launcherIconDefaultNote").arg(String(opts.default || ""))
    return t("launcherIconExistingNote").arg(String(opts.current || ""))
  }
  function launcherSourceLabel(source) {
    return source === "user" ? t("launcherIconUserSource") : t("launcherIconBuiltinSource")
  }
  // A preview covers only the scope and icon it was asked for.
  onScopeChanged: dropPreview()
  onLauncherIconModeChanged: dropPreview()
  onLauncherIconNameChanged: dropPreview()
  function askLauncher(args) {
    previewContext = {
      launcherArgs: args,
      definitionId: String(item?.definition_id || ""),
      imageId: String(item?.icon_options?.image_id || ""),
      scope: scope
    }
    ask("preview", ["--dry-run"].concat(args))
  }
  // Confirm what the selected scope will save, and stop when it is not what the details showed.
  function reviewLauncher(ctx, data) {
    const args = ctx.launcherArgs
    const differs = data.preference !== "forget" && (String(data.definition_id || "") !== ctx.definitionId
      || (data.icon_mode === "existing" && String(data.image_id || "") !== ctx.imageId))
    actionFocus = 0
    if (differs) {
      setProblem({
        what: t("launcherDiffers").arg(scopeLabel(ctx.scope)),
        todo: t("launcherDiffersTodo"),
        details: [data.launch_target, data.icon].filter(Boolean).join("\n")
      })
      return
    }
    if (!data.review_token) { setProblem(t("missingReviewToken")); return }
    const notes = []
    if (data.launch_target) notes.push(t("opensTarget").arg(data.launch_target))
    if (data.icon) notes.push(t("usesIcon").arg(data.icon))
    listOf(data.removed_icons).forEach(path => notes.push(t("deletesIcon").arg("~/" + path)))
    listOf(data.replaced_icons).forEach(path => notes.push(t("replacesIcon").arg("~/" + path)))
    setPending({ args: ["--yes","--expect-review",data.review_token].concat(args), description: args.join(" "), notes: notes })
  }
  // Every launcher shares one list, which arrives with the first row that has icon choices.
  function launcherSuggestionList(r) {
    const own = listOf(r?.icon_options?.suggestions)
    if (own.length) return own
    const first = listOf(entries).find(e => listOf(e?.icon_options?.suggestions).length > 0)
    return first ? listOf(first.icon_options.suggestions) : []
  }
  function launcherSuggestions(r) {
    if (!r || !r.icon_options) return []
    const all = launcherSuggestionList(r)
    const q = String(launcherIconFilter || "").trim().toLowerCase()
    return !q ? all : all.filter(suggestion => suggestion && String(suggestion.name || "").toLowerCase().includes(q))
  }
  function launcherSuggestionTotal(r) { return launcherSuggestions(r).length }
  function filterRows(rows) {
    return !query ? rows : rows.filter(r => [r.name,r.display_name,r.category,r.source,r.rule,r.desired,r.change,r.url,r.extra_id,
      r.unmanaged?t("unmanaged"):"",appType(r),preference(r),r.desired?t("configured"):"",r.custom?t("custom"):""].join(" ").toLowerCase().includes(query))
  }

  function rowIdentityFor(tabIdx, r) {
    if (!r) return ""
    if (tabIdx === 0) return r.name ? "file:" + String(r.name) : (r.key ? "key:" + String(r.key) : "")
    if (tabIdx === 1 || tabIdx === 2) return AppGroups.rowKey(r)
    if (tabIdx === 3) return r.id ? "commit:" + String(r.id) : ""
    if (tabIdx === 4) return "settings:" + String(settings.group || "") + ":" + String(r.key || "") + ":" + String(r.name || "")
    return ""
  }

  function captureCursor(tabIdx) {
    const lst = [files, apps, extrasView, history, settings][tabIdx]
    if (!lst) return
    const targetRow = (tabIdx === tab && item) ? item : lst.current
    if (!targetRow && !lst.count) return
    const key = rowIdentityFor(tabIdx, targetRow)
    const idx = Math.max(0, lst.currentIndex)
    const nextKeys = Object.assign({}, tabFocusKeys)
    const nextIndices = Object.assign({}, tabFocusIndices)
    if (key) nextKeys[tabIdx] = key
    else delete nextKeys[tabIdx]
    nextIndices[tabIdx] = idx
    tabFocusKeys = nextKeys
    tabFocusIndices = nextIndices
    if (tabIdx === 1 && !pendingAppFocusKey && key) pendingAppFocusKey = key
    if (tabIdx === 2 && !pendingExtrasFocusKey && key) pendingExtrasFocusKey = key
  }

  function clearCursor(tabIdx) {
    const nextKeys = Object.assign({}, tabFocusKeys)
    const nextIndices = Object.assign({}, tabFocusIndices)
    delete nextKeys[tabIdx]
    nextIndices[tabIdx] = 0
    tabFocusKeys = nextKeys
    tabFocusIndices = nextIndices
  }

  function restoreCursor(tabIdx) {
    if (tab !== tabIdx) return
    if (tabIdx === 1) {
      const focusKey = pendingAppFocusKey || ""
      pendingAppFocusKey = ""
      restoreAppSelection(focusKey)
      return
    }
    if (tabIdx === 2) {
      const focusKey = pendingExtrasFocusKey || ""
      pendingExtrasFocusKey = ""
      restoreAppSelection(focusKey)
      return
    }
    const lst = [files, apps, extrasView, history, settings][tabIdx]
    if (!lst) return
    const rows = lst.model || []
    const rowCount = rows.length || 0
    if (!rowCount) {
      lst.currentIndex = -1
      return
    }
    const key = tabFocusKeys[tabIdx] || ""
    const prevIdx = Number(tabFocusIndices[tabIdx] || 0)
    let idx = -1
    if (key) {
      for (let i = 0; i < rowCount; i++) {
        if (rowIdentityFor(tabIdx, rows[i]) === key) {
          idx = i
          break
        }
      }
    }
    if (idx < 0) idx = Math.min(Math.max(0, prevIdx), rowCount - 1)
    restoringSelection = true
    lst.currentIndex = idx
    lst.positionViewAtIndex(idx, ListView.Contain)
    restoringSelection = false
  }

  function setPending(obj) {
    pending = obj
    if (obj && obj.lockout) {
      confirmLocked = true
      confirmLockTimer.restart()
    } else {
      confirmLockTimer.stop()
      confirmLocked = false
    }
  }

  function clearProblem() {
    problemInfo = null
    problem = ""
  }

  function setProblem(errOrMsg) {
    if (!errOrMsg) {
      clearProblem()
      return
    }
    if (typeof errOrMsg === "string") {
      problemInfo = { what: errOrMsg, todo: "", details: "", failure: errOrMsg }
      problem = errOrMsg
      return
    }
    const headline = errOrMsg.what || errOrMsg.failure || t("failed")
    problemInfo = {
      what: headline,
      todo: errOrMsg.todo || "",
      details: errOrMsg.details || "",
      failure: errOrMsg.failure || headline
    }
    problem = headline
  }

  function resetPanel() { switchTab(0) }
  function reopenPanel() {
    captureCursor(tab)
    readEpoch += 1
    queuedRead = null
    previewContext = null
    listOmittedBytes = 0
    if (readWorker.running) readWorker.cancel()
    if (!mutationWorker.running) pendingRefreshAfterMutation = false
    const returnToReview = !!(pending && pending.returnToReview)
    setPending(null)
    clearProblem()
    if (returnToReview) {
      composing = true
      if (ready && !hasStatusError && Array.isArray(s && s.files)) review.syncLiveChanges(s.files)
    }
    if (!composing || !review.errorFromGeneration) review.clearError()
    detail = ""
    actionFocus = -1
    forceActiveFocus()
    refresh(true)
  }
  function switchTab(n, filter=0) {
    readEpoch += 1
    queuedRead = null
    previewContext = null
    activeCommitFromReview = false
    activeCommitPaths = []
    listOmittedBytes = 0
    if (readWorker.running) readWorker.cancel()
    if (!mutationWorker.running) pendingRefreshAfterMutation = false
    helpOpen=false; item=null; clearCheckpointFiles(); setPending(null); composing=false; stepUpAfterAction=false
    review.clearPlan()
    review.clearError()
    folder=""; folderInfo=({}); folderForward=[]; appPath=[]; appPathHistory=[]; appForward=[]; settingsForward=""
    const nextTab=(n+tabs.length)%tabs.length
    const filterCount=nextTab===0 || nextTab===1 ? 4 : nextTab===2 ? 3 : 1
    const filterIdx=Math.max(0,Math.min(Number(filter)||0,filterCount-1))
    extrasPath=basePathFor(nextTab, filterIdx); extrasPathHistory=[]; extrasForward=[]
    pendingAppFocusKey=""; pendingExtrasFocusKey=""; preSearchAppKey=""; hadAppQuery=false; pagePreserveCursor=false
    offset=0; more=false; pageTotal=0; searchTruncated=false; clearProblem(); detail=""; selected=[]; searching=false; actionFocus=-1
    settings.group=""; search.text=""; search.pasteError=""; entries=[]; sub=filterIdx
    tab=nextTab
    clearCursor(tab)
    list.currentIndex=0
    searchDelay.stop()
    forceActiveFocus()
    refresh()
  }
  function showProfiles() { switchTab(4); settings.show("profiles") }
  function toggleHelp() { helpOpen=!helpOpen; forceActiveFocus() }
  function refresh(keepError=false) {
    captureCursor(tab)
    host.refresh()
    if (tab===0 && (sub===0 || !ready)) {
      if (mutationWorker.running) pendingRefreshAfterMutation = true
    } else if (paged) loadPage(offset, false, keepError)
    else if (tab===0) ask("list",["files",filters[sub]], { keepError })
    else if (tab===1) {
      if (!pendingAppFocusKey)
        pendingAppFocusKey = item ? AppGroups.rowKey(item) : AppGroups.rowKey(list.current)
      ask("list",["list","apps",filters[sub]], { keepError })
    } else if (tab===2) {
      if (!pendingExtrasFocusKey)
        pendingExtrasFocusKey = item ? AppGroups.rowKey(item) : AppGroups.rowKey(list.current)
      ask("list",["list","extras",filters[sub]], { keepError })
    } else if (tab===3) ask("list",["history"], { keepError })
    else ask("info",["info"], { keepError })
  }
  function openAppFolder(path, keepForward=false) {
    const currentKey = AppGroups.rowKey(list.current)
    if (tab===2) {
      if (!keepForward) extrasForward=[]
      extrasPathHistory=AppGroups.toList(extrasPathHistory).concat([currentKey])
      extrasPath=AppGroups.toList(path)
    } else {
      if (!keepForward) appForward=[]
      appPathHistory=AppGroups.toList(appPathHistory).concat([currentKey])
      appPath=AppGroups.toList(path)
    }
    preSearchAppKey=""
    hadAppQuery=false
    searching=false; search.text=""; search.pasteError=""; actionFocus=-1
    list.currentIndex=0; list.positionViewAtBeginning()
  }
  function parentAppFolder(recordForward=false) {
    const currentPath=AppGroups.toList(activeAppPath)
    const base=AppGroups.toList(appBasePath)
    if (currentPath.length <= base.length) return
    if (recordForward) {
      if (tab===2) extrasForward=AppGroups.toList(extrasForward).concat([currentPath])
      else appForward=AppGroups.toList(appForward).concat([currentPath])
    }
    if (tab===2) {
      const history=AppGroups.toList(extrasPathHistory)
      const key=history.length ? history.pop() : ""
      extrasPathHistory=history
      extrasPath=currentPath.slice(0, currentPath.length-1)
      preSearchAppKey=""
      hadAppQuery=false
      actionFocus=-1
      Qt.callLater(() => restoreAppSelection(key))
    } else {
      const history=AppGroups.toList(appPathHistory)
      const key=history.length ? history.pop() : ""
      appPathHistory=history
      appPath=currentPath.slice(0, currentPath.length-1)
      preSearchAppKey=""
      hadAppQuery=false
      actionFocus=-1
      Qt.callLater(() => restoreAppSelection(key))
    }
  }
  function restoreAppSelection(key) {
    if (tab!==1 && tab!==2) return
    const rows=appRows
    const idx=key ? rows.findIndex(r => AppGroups.rowKey(r)===key) : -1
    if (idx>=0) {
      list.currentIndex=idx
      list.positionViewAtIndex(idx, ListView.Contain)
    } else {
      list.currentIndex=Math.min(Math.max(0, list.currentIndex), Math.max(0, rows.length-1))
    }
  }
  function loadPage(start, resetCursor=true, keepError=false) {
    if (resetCursor) {
      clearCursor(0)
      pagePreserveCursor=false
      listOmittedBytes=0
    } else {
      captureCursor(0)
      pagePreserveCursor=true
    }
    offset=start; more=false; pageTotal=0; searchTruncated=false; entries=[]; actionFocus=-1
    const args=["file-page",filters[sub],String(offset),"--",query]
    if (sub>=1 && folder) args.push(folder)
    ask("page",args, { keepError })
  }
  function openFolder(path, keepForward=false) {
    if (!keepForward) folderForward=[]
    folder=String(path || "").replace(/\/+$/,"")
    searching=false; search.text=""; search.pasteError=""; searchDelay.stop()
    selected=[]; offset=0; actionFocus=-1
    loadPage(0, true)
  }
  function parentFolder(recordForward=false) {
    if (!folder) return
    if (recordForward) folderForward=folderForward.concat([folder])
    const idx=folder.lastIndexOf("/")
    openFolder(idx>=0 ? folder.slice(0,idx) : "", true)
  }
  function clearCheckpointFiles() {
    checkpointFiles=[]; checkpointFilesLoaded=false; checkpointOmittedBytes=0
  }
  function loadCheckpointFiles() {
    clearCheckpointFiles()
    ask("checkpoint",["show",item.id])
  }
  function openCheckpointFile(r) {
    if (!browsingCheckpoint || !r || r.protected) return
    ask("show",["show",item.id,"--",r.name])
  }
  function dropReads(kinds) {
    if (queuedRead && kinds.includes(queuedRead.kind)) queuedRead=null
    if (!queuedRead && readWorker.running && kinds.includes(readRequest)) {
      readEpoch += 1
      readWorker.cancel()
    }
  }
  // Going back abandons any preview, so its late reply cannot open a confirmation.
  function dropPreview() {
    dropReads(["preview"])
    previewContext=null
  }
  // Checkpoint reads wait for a history refresh instead of replacing it.
  function runDeferredRead() {
    const next=deferredRead
    deferredRead=null
    if (next && item && next.epoch===readEpoch && !readWorker.running) ask(next.kind, next.args)
  }
  function closeItem() {
    if (tab===3) {
      // A late file list or diff must not open over the checkpoint list.
      deferredRead=null
      dropReads(["checkpoint","show"])
      clearCheckpointFiles()
    }
    item=null
  }
  // Commits never change, so a refresh only updates the open checkpoint's sync state.
  function syncCheckpoint(rows) {
    const updated=rows.find(r => r.id===item.id)
    if (updated) {
      const focused=focusedAction
      item=updated
      if (focused) actionFocus=actions.indexOf(focused)
      if (!checkpointFilesLoaded) loadCheckpointFiles()
      return
    }
    detail=""
    closeItem()
    setProblem(t("checkpointGone"))
    actionFocus=0
  }
  function _dismissModal() {
    const returnToReview = !!(pending && pending.returnToReview)
    setPending(null)
    if (returnToReview) {
      composing = true
      if (ready && !hasStatusError && Array.isArray(s && s.files)) review.syncLiveChanges(s.files)
      actionFocus = -1
      forceActiveFocus()
      return
    }
    if (composing && review.generating) {
      review.cancelGeneration()
      actionFocus = -1
      forceActiveFocus()
      return
    }
    if (composing && review.groupingActive) {
      review.exitGrouping()
      return
    }
    if (composing) review.clearPlan()
    composing = false
    if (pendingRefreshAfterMutation && !mutationWorker.running) {
      pendingRefreshAfterMutation = false
      Qt.callLater(() => page.refresh(true))
    }
  }
  function navigateBack() {
    if (helpOpen) { toggleHelp(); return }
    if (composing && busy) return
    dropPreview()
    if (modal) { _dismissModal() }
    else if (detail || problem) { detail=""; clearProblem() }
    else if (launcherIconEditing) launcherIconEditing=false
    else if (item) closeItem()
    else if (tab===4 && settings.group) { settingsForward=settings.group; settings.show("") }
    else if (searching) {
      const key=(tab===1 || tab===2) ? preSearchAppKey : ""
      preSearchAppKey=""
      hadAppQuery=false
      searching=false; search.text=""; search.pasteError=""
      if ((tab===1 || tab===2) && key) Qt.callLater(() => restoreAppSelection(key))
    }
    else if (selected.length) selected=[]
    else if (tab===0 && sub>=1 && folder) parentFolder(true)
    else if ((tab===1 || tab===2) && activeAppPath.length > appBasePath.length) parentAppFolder(true)
    else return
    actionFocus=-1
    forceActiveFocus()
  }
  function navigateForward() {
    if (helpOpen || modal || detail || problem || item || busy) return
    if (tab===0 && sub>=1 && folderForward.length) {
      const stack=folderForward.slice()
      const next=stack.pop()
      folderForward=stack
      openFolder(next, true)
    } else if ((tab===1 || tab===2) && (tab===2 ? extrasForward : appForward).length) {
      const source = tab===2 ? extrasForward : appForward
      const stack=AppGroups.toList(source)
      const next=stack.pop()
      if (tab===2) extrasForward=stack
      else appForward=stack
      openAppFolder(next, true)
    } else if (tab===4 && !settings.group && settingsForward) {
      const next=settingsForward
      settingsForward=""
      settings.show(next)
    }
  }
  Connections {
    target: host
    function onSummaryAboutToChange() {
      if (page.tab === 0 && page.sub === 0) page.captureCursor(0)
    }
    function onSummaryChanged() {
      if (page.composing && page.ready && !page.hasStatusError &&
          !page.activeCommitFromReview && !mutationWorker.running &&
          Array.isArray(page.s && page.s.files)) {
        review.syncLiveChanges(page.s.files)
      }
      if (page.tab === 0 && page.sub === 0) Qt.callLater(() => page.restoreCursor(0))
    }
  }
  Timer {
    id: confirmLockTimer
    interval: 600
    repeat: false
    onTriggered: page.confirmLocked = false
  }
  Timer {
    id: searchDelay
    interval: 180
    onTriggered: if (page.paged) page.loadPage(0, true)
  }
  function isNetworkArgs(args) {
    for (let i = 0; i < args.length; i++) {
      if (args[i] === "--") break
      if (["fetch","push","pull","checkpoint-push","sync"].includes(args[i])) return true
    }
    return false
  }
  function ask(kind, args, options) {
    const opts = options || ({})
    const keepError = !!opts.keepError
    if (kind === "ignore") return
    if (kind === "done") {
      if (mutationWorker.running) return
      readEpoch += 1
      if (readWorker.running) {
        queuedRead = null
        readWorker.cancel()
      }
      clearProblem()
      host.fetching = isNetworkArgs(args)
      mutationWorker.start([host.executable, "--panel"].concat(args), {
        expectedType: "object",
        maxStdoutBytes: 513 * 1024,
        cancellable: true
      })
      return
    }
    if (mutationWorker.running) {
      if (["list","page","info","checkpoint"].includes(kind)) pendingRefreshAfterMutation = true
      return
    }
    if (tab === 3 && item && ["checkpoint","show"].includes(kind) &&
        (queuedRead ? queuedRead.kind === "list" : readWorker.running && readRequest === "list")) {
      deferredRead = { kind: kind, args: args, epoch: readEpoch }
      return
    }
    if (readWorker.running) {
      queuedRead = { kind: kind, args: args, keepError: keepError, epoch: readEpoch }
      readWorker.cancel()
      return
    }
    if (!keepError) clearProblem()
    readRequest = kind
    readArgs = args
    readKeepError = keepError
    activeReadEpoch = readEpoch
    host.fetching = isNetworkArgs(args)
    let expType = ""
    if (["page","info","models","preview"].includes(kind)) expType = "object"
    else if (kind === "list" || kind === "checkpoint") expType = "array"
    else if (kind === "show") {
      const subCmd = args[0] || ""
      if (["diff","compare","show"].includes(subCmd)) expType = "string"
      else if (subCmd === "history" || subCmd === "plan") expType = "array"
      else if (subCmd === "doctor" || subCmd === "audit") expType = "object"
    }
    const budget = (kind === "list" && (args[0] === "apps" || args[0] === "list")) ? 1025 * 1024 : 513 * 1024
    readWorker.start([host.executable, "--panel"].concat(args), {
      expectedType: expType,
      maxStdoutBytes: budget,
      cancellable: true
    })
  }
  function handleReadSuccess(data, meta) {
    if (queuedRead) return
    if (readRequest === "page") {
      if (searchDelay.running) return
      folderInfo = data.folder || ({})
      if (!data.rows.length && offset && !data.more) { loadPage(0, true, readKeepError); return }
      more = data.more
      pageTotal = Math.max(0, Number(data.total) || 0)
      searchTruncated = Boolean(data.truncated)
      entries = data.rows
      if (pagePreserveCursor) {
        pagePreserveCursor = false
        Qt.callLater(() => restoreCursor(0))
      } else {
        list.currentIndex = 0
        list.positionViewAtBeginning()
      }
    } else if (readRequest === "models") {
      models = data
      settings.show("models")
    } else if (readRequest === "info") {
      captureCursor(4)
      info = data
      Qt.callLater(() => restoreCursor(4))
    } else if (readRequest === "preview") {
      const ctx = previewContext || ({})
      previewContext = null
      if (data.action === "launcher-remember") {
        if (ctx.launcherArgs) reviewLauncher(ctx, data)
        return
      }
      const notesList = [].concat(data.notes || [])
      const warnList = [].concat(data.warnings || [])
      const requiresVisAck = !!data.visibility?.requires_ack
      const hasWarnings = warnList.length > 0 || requiresVisAck
      const isNoop = data.action === "noop" || data.resolved_action === "noop"
      const hasReviewToken = typeof data.review_token === "string" && data.review_token.length > 0
      if (!isNoop && !hasReviewToken) {
        const tokenErr = t("missingReviewToken")
        if (composing) review.setError(tokenErr, false)
        else { setProblem(tokenErr); actionFocus = 0 }
        return
      }
      const reviewFlags = hasReviewToken ? ["--expect-review", data.review_token] : []
      if (isNoop) {
        detail = t("upToDate").arg(data.upstream || data.status?.upstream || "origin")
        actionFocus = 0
        host.refresh()
      } else if (data.action === "push") {
        const description = data.dest_absent ?
          strings.tn("confirmPushAbsent", data.ahead).arg(Commons.I18n.formatNumber(data.ahead)).arg(data.branch) :
          data.upstream ?
            strings.tn("confirmPush",data.ahead).arg(Commons.I18n.formatNumber(data.ahead)).arg(data.branch).arg(data.upstream) :
            t("confirmPushNewBranch").arg(data.branch)
        setPending({
          args: ["--yes"].concat(reviewFlags, ["push"]),
          ackArgs: ["--yes"].concat(reviewFlags, ["--allow-unknown-visibility", "push"]),
          requiresVisibilityAck: requiresVisAck,
          lockout: hasWarnings,
          warnings: warnList,
          notes: notesList,
          description: description
        })
        actionFocus = 0
      } else if (data.action === "pull") {
        setPending({
          args: ["--yes"].concat(reviewFlags, ["pull"]),
          lockout: hasWarnings,
          warnings: warnList,
          notes: notesList,
          description: t("confirmPull").arg(data.branch).arg(data.files.join("\n"))
        })
        actionFocus = 0
      } else if (data.action === "restore") {
        setPending({
          args: ["--yes"].concat(reviewFlags, ["restore", data.oid]),
          lockout: true,
          warnings: warnList,
          notes: notesList,
          description: t("confirmRestore").arg(data.oid.slice(0,10)).arg(data.files.join("\n"))
        })
        actionFocus = 0
      } else if (data.action === "checkpoint-files") {
        if (ctx.fromReview) {
          const pickedChanged = !Array.isArray(ctx.picked) ||
            ctx.picked.length !== review.picked.length ||
            ctx.picked.some((p, i) => review.picked[i] !== p)
          if (!composing || review.edits !== ctx.edits || review.groupStepNumber !== ctx.groupStep || pickedChanged) {
            if (composing) review.notice = t("groupPreviewStale")
            return
          }
          if (ctx.checkStale && review.hasStaleDigests(data.file_oids, ctx.picked, ctx.edits === ctx.groupStartEdits, ctx.subject)) {
            review.markStaleDigests(data.file_oids)
            composing = true
            actionFocus = -1
            forceActiveFocus()
            return
          }
        }
        const pickedFiles = ctx.picked || data.files
        const targetArgs = reviewFlags.concat(["checkpoint-files","--",ctx.subject || ""], pickedFiles)
        if (!notesList.length && !warnList.length && ctx.autoConfirm) {
          activeCommitPaths = pickedFiles
          activeCommitFromReview = !!ctx.returnToReview
          Qt.callLater(() => page.ask("done", targetArgs))
        } else {
          setPending({
            args: targetArgs,
            lockout: hasWarnings,
            warnings: warnList,
            notes: notesList,
            returnToReview: !!ctx.returnToReview,
            committedPaths: pickedFiles,
            description: t("confirmCheckpointFiles").arg(data.files.join("\n"))
          })
          composing = false
          actionFocus = 0
        }
      } else if (data.action === "checkpoint-push") {
        if (ctx.fromReview) {
          const pickedChanged = !Array.isArray(ctx.picked) ||
            ctx.picked.length !== review.picked.length ||
            ctx.picked.some((p, i) => review.picked[i] !== p)
          if (!composing || review.edits !== ctx.edits || review.groupStepNumber !== ctx.groupStep || pickedChanged) {
            if (composing) review.notice = t("groupPreviewStale")
            return
          }
          if (ctx.checkStale && review.hasStaleDigests(data.file_oids, ctx.picked, ctx.edits === ctx.groupStartEdits, ctx.subject)) {
            review.markStaleDigests(data.file_oids)
            composing = true
            actionFocus = -1
            forceActiveFocus()
            return
          }
        }
        const description = strings.tn("confirmCheckpointPush", data.ahead)
          .arg(Commons.I18n.formatNumber(data.ahead))
          .arg(data.branch)
          + "\n\n" + data.files.join("\n")
        const pickedFiles = ctx.picked || data.files
        const tail = ["checkpoint-push","--",ctx.subject || ""].concat(pickedFiles)
        setPending({
          args: ["--yes"].concat(reviewFlags, tail),
          ackArgs: ["--yes"].concat(reviewFlags, ["--allow-unknown-visibility"], tail),
          requiresVisibilityAck: requiresVisAck,
          lockout: hasWarnings,
          warnings: warnList,
          notes: notesList,
          returnToReview: !!ctx.returnToReview,
          committedPaths: pickedFiles,
          description: description
        })
        composing = false
        actionFocus = 0
      } else {
        const baseDesc = ctx.description || (data.action + " -- " + data.files.join(" "))
        setPending({
          args: ["--yes"].concat(reviewFlags, [data.action,"--"], data.files),
          description: baseDesc,
          warnings: warnList,
          notes: notesList,
          lockout: data.action === "discard" || data.action === "untrack-ignore" || hasWarnings,
          stepUp: !!ctx.stepUp
        })
        actionFocus = 0
      }
    } else if (readRequest === "list") {
      listOmittedBytes = (meta && meta.truncated && meta.omittedBytes > 0) ? meta.omittedBytes : 0
      if (tab === 1 || tab === 2) {
        entries = data
        if (item) {
          const updated = data.find(r => r.name === item.name)
          item = updated || null
        }
        const base = AppGroups.toList(appBasePath)
        if (tab === 2) {
          const nextPath = AppGroups.validPath(entries, extrasPath, base)
          if (nextPath.length !== extrasPath.length) {
            extrasPath = nextPath
            extrasPathHistory = extrasPathHistory.slice(0, Math.max(0, nextPath.length - base.length))
          }
        } else {
          const nextPath = AppGroups.validPath(entries, appPath)
          if (nextPath.length !== appPath.length) {
            appPath = nextPath
            appPathHistory = appPathHistory.slice(0, nextPath.length)
          }
        }
        const focusKey = tab === 2 ? pendingExtrasFocusKey : pendingAppFocusKey
        if (tab === 2) pendingExtrasFocusKey = ""
        else pendingAppFocusKey = ""
        Qt.callLater(() => restoreAppSelection(focusKey))
      } else {
        entries = data
        if (tab === 3 && item) syncCheckpoint(data)
        runDeferredRead()
        if (tab === 0 || tab === 3) Qt.callLater(() => restoreCursor(tab))
      }
    } else if (readRequest === "checkpoint") {
      checkpointOmittedBytes = (meta && meta.truncated && meta.omittedBytes > 0) ? meta.omittedBytes : 0
      checkpointFiles = data
      checkpointFilesLoaded = true
      checkpointView.reset()
    } else if (readRequest === "show") {
      actionFocus = 0
      let textOut = ""
      if (typeof data === "string") textOut = data || t("noDiff")
      else if (Array.isArray(data)) textOut = data.map(r => r.id ? date(r.time)+"  "+r.name :
        [r.kind,r.name,r.value].filter(Boolean).join("  ")+(r.diff?"\n"+r.diff:"")).join("\n\n") || t("noDiff")
      else if (data.findings) textOut = data.findings.join("\n") || t("healthy")
      else textOut = JSON.stringify(data,null,2)
      if (meta && meta.truncated && meta.omittedBytes > 0) {
        textOut += "\n\n" + t("outputTruncated").arg(Commons.I18n.formatNumber(meta.omittedBytes))
      }
      const pending = readArgs[0]==="plan" && Array.isArray(data) && data.some(r => !r.advisory && r.kind!=="plugin-drift")
      if (readArgs[0]==="plan" && Array.isArray(data) && !data.length) textOut = t("planEmpty")
      if (pending) textOut += "\n\n" + t("planPending")
      detail = textOut
      planReady = pending
    }
  }
  function handleMutationSuccess(data) {
    const committedPaths = activeCommitPaths
    const fromReview = activeCommitFromReview
    activeCommitPaths = []
    activeCommitFromReview = false
    if (tab === 1 && item) pendingAppFocusKey = AppGroups.rowKey(item)
    else if (tab === 2 && item) pendingExtrasFocusKey = AppGroups.rowKey(item)
    else captureCursor(tab)
    if (fromReview && !data?.push_error && review.groupingActive && review.hasNextGroup) {
      if (review.advanceAfterCommit(committedPaths)) {
        composing = true
        item = null
        selected = []
        actionFocus = -1
        pendingRefreshAfterMutation = false
        host.refresh()
        return
      }
    }
    review.clearPlan()
    composing = false; item = null; selected = []; actionFocus = -1
    const stepUp = stepUpAfterAction
    stepUpAfterAction = false
    if (data?.push_error) {
      setProblem({
        what: t("pushFailed").arg(String(data.id || "").slice(0,10)),
        todo: "",
        details: data.push_error,
        failure: t("pushFailed").arg(String(data.id || "").slice(0,10)) + "\n\n" + data.push_error
      })
      actionFocus = 0
      pendingRefreshAfterMutation = false
      host.refresh()
    } else if (data?.track_icon) {
      setPending({ args: ["add","--",data.track_icon], description: t("stageIcon").arg(data.track_icon) })
      pendingRefreshAfterMutation = true
      actionFocus = 0
      host.refresh()
    } else if (stepUp && folder) {
      pendingRefreshAfterMutation = false
      host.refresh()
      Qt.callLater(page.parentFolder)
    } else {
      pendingRefreshAfterMutation = false
      Qt.callLater(() => page.refresh(true))
    }
  }
  function activateTimerWarning() {
    if (!hasTimerWarning || busy) return
    const tm = s && s.timer
    if (!tm) return
    if (tm.state === "error") terminal(["timer", "status"])
    else if (tm.active_state === "not-found") terminal(["setup"])
    else ask("done", ["timer", "enable"])
  }
  function terminal(args) {
    Quickshell.execDetached(["xdg-terminal-exec","-e",host.executable,"--terminal"].concat(args))
    host.close()
  }
  function back() {
    if (helpOpen) { toggleHelp(); return }
    if (composing && busy) return
    dropPreview()
    if (modal) { _dismissModal() }
    else if (detail || problem) { detail=""; clearProblem() }
    else if (launcherIconEditing) launcherIconEditing=false
    else if (item) closeItem()
    else if (tab===4 && settings.group) settings.show("")
    else if (searching) {
      const key=(tab===1 || tab===2) ? preSearchAppKey : ""
      preSearchAppKey=""
      hadAppQuery=false
      searching=false; search.text=""; search.pasteError=""
      if ((tab===1 || tab===2) && key) Qt.callLater(() => restoreAppSelection(key))
    }
    else if (selected.length) selected=[]
    else if (tab===0 && sub>=1 && folder) parentFolder()
    else if ((tab===1 || tab===2) && activeAppPath.length > appBasePath.length) parentAppFolder()
    else host.close()
    actionFocus=-1
    forceActiveFocus()
  }
  function openRow(r) {
    if (!r || !browsing) return
    forceActiveFocus()
    if (tab===4) { settings.activate(r); return }
    if (r.key==="setup") { terminal(["setup"]); return }
    if (tab===0 && sub>=1 && r.folder && !r.protected) { openFolder(r.name); return }
    if ((tab===1 || tab===2) && r.folder) { openAppFolder(r.path); return }
    item=r
    if (tab===3) { actionFocus=-1; loadCheckpointFiles(); return }
    launcherIconEditing = false
    if ((tab===1 || tab===2) && launcherAdoptable(r)) presetLauncherIcon(r)
    else {
      launcherIconMode = "existing"
      launcherIconName = ""
      launcherIconFilter = ""
    }
    scope=(tab===1 || tab===2) && r.preference_scope && scopes.includes(r.preference_scope) ? r.preference_scope : "shared"
    actionFocus=actions.includes("save") ? actions.indexOf("save") : actions.length>1 && actions[1]!=="remove" && actions[1]!=="forget" ? 1 : 0
  }
  function select(r) {
    if (tab!==0 || !r?.name) return
    if (r.folder) {
      if (sub===2 && !r.can_ignore) return
      if (sub===3 && (r.partial || r.protected || !r.rule)) return
      if (sub!==2 && sub!==3) return
    }
    actionFocus=-1
    selected=selected.includes(r.name) ? selected.filter(p=>p!==r.name) : selected.concat(r.name)
  }
  function action(a) {
    if (a==="cancel" || a==="back") { back(); return }
    if (busy) return
    if (a==="previous") { if (offset > 0) loadPage(Math.max(0, offset - 250), true); return }
    if (a==="next") { if (more) loadPage(offset + 250, true); return }
    if (a==="skipGroup") { if (composing) review.skipGroup(); return }
    if (a==="commit") {
      composing=true
      const matches = sub===0 && query && !selected.length ? filterRows(s.files) : s.files
      review.begin(s.files,selected,matches)
      return
    }
    if (a==="confirm" || a==="publish" || a==="acknowledgePush") {
      if (composing) {
        if (!review.canSave) return
        const snap = {
          fromReview: true,
          subject: review.subject,
          picked: review.picked.slice(),
          edits: review.edits,
          groupStartEdits: review.groupStartEdits,
          groupIndex: review.groupIndex,
          groupStep: review.groupStepNumber,
          checkStale: true,
          returnToReview: true
        }
        if (a==="publish") {
          if (!review.isLastGroup) return
          previewContext = snap
          ask("preview", ["checkpoint-push","--dry-run","--",review.subject].concat(review.picked))
        } else {
          previewContext = Object.assign({ autoConfirm: true }, snap)
          ask("preview", ["checkpoint-files","--dry-run","--",review.subject].concat(review.picked))
        }
      } else if (pending) {
        if (page.confirmLocked) return
        if (pending.terminal) { terminal(pending.args); return }
        if (pending.requiresVisibilityAck && a !== "acknowledgePush") return
        const args = a === "acknowledgePush" && pending.ackArgs ? pending.ackArgs : pending.args
        stepUpAfterAction=!!pending.stepUp
        activeCommitPaths = pending.committedPaths || []
        activeCommitFromReview = !!pending.returnToReview
        setPending(null); actionFocus=-1
        ask("done",args)
      }
      return
    }
    if (a==="check") { ask("done",["fetch"]); return }
    if (a==="plan") { ask("show",["plan"]); return }
    if (["push","pull"].includes(a)) { ask("preview",[a,"--dry-run"]); return }
    if (["setup","apply"].includes(a)) { terminal([a]); return }
    if (a==="create") { terminal(["apps","create"]); return }
    if (["install","remove","repair"].includes(a)) { terminal(["apps",a==="repair"?"install":a,item.name]); return }
    if (a==="restore") { ask("preview",["restore",item.id,"--dry-run"]); return }
    if (a==="compare") { ask("show",["compare",item.id]); return }
    if (["diff","history","edit"].includes(a)) { ask(a==="edit"?"done":"show",[a,"--",item.name]); return }
    if (a==="edit-gitignore") { ask("done",["edit","--",".gitignore"]); return }
    if (a==="ignore-folder") {
      const description=folderInfo.partial ? t("confirmIgnorePartial").arg(folder+"/") : "ignore -- "+folder+"/"
      previewContext={description,stepUp:true}
      ask("preview",["ignore","--dry-run","--",folder])
      return
    }
    if (a==="unignore-folder") {
      const description=folderInfo.partial ? t("confirmUnignorePartial").arg(folder+"/") : "unignore -- "+folder+"/"
      previewContext={description,stepUp:true}
      ask("preview",["unignore","--dry-run","--",folder])
      return
    }
    if (a==="changeIcon") {
      if (!item || !apps.canChangeIcon(item, scope)) return
      presetLauncherIcon(item)
      launcherIconEditing = true
      actionFocus = actions.indexOf("save")
      return
    }
    let args=[a,"--"].concat(item?[item.name]:selected)
    if (a === "save") {
      if (!item || !canSaveLauncher()) return
      const mode = launcherIconMode || "existing"
      const saveArgs = ["apps","remember",item.name,"install",scope,"--icon",mode]
      if (mode === "theme") saveArgs.push("--icon-name", String(launcherIconName || "").trim())
      askLauncher(saveArgs)
      return
    }
    if (["keep","exclude","skip","forget"].includes(a)) {
      const rememberTarget = item && (item.app_type === "plugin" || item.app_type === "theme") && item.url
        ? item.app_type + ":" + item.url
        : item.name
      args=["apps","remember",rememberTarget,a==="keep"?"install":a==="exclude"?"remove":a,scope]
      // Any change to a custom launcher can touch icon files, so review the exact result first.
      if (item?.custom && String(item.name || "").startsWith("launcher:")) { askLauncher(args); return }
    }
    if (["stage","unstage","add"].includes(a)) { ask("done",args); return }
    const description=a==="untrack-ignore" ? t("help.untrack-ignore")+"\n\n"+args.slice(2).join("\n") :
                      args.join(" ")+(item?.custom ? "\n\n"+item.description : "")
    if (["discard","untrack","untrack-ignore","ignore","unignore"].includes(a)) {
      previewContext={description}
      ask("preview",[a,"--dry-run","--"].concat(args.slice(2)))
      return
    }
    setPending({args:["--yes"].concat(args),description})
    actionFocus=0
  }
  Keys.onPressed: function(event) {
    const k=Util.readingKey(event)
    const dx=k===Qt.Key_Left?-1:k===Qt.Key_Right?1:0
    const dy=k===Qt.Key_Up?-1:k===Qt.Key_Down?1:0
    const ctrl=!!(event.modifiers & Qt.ControlModifier)
    const shift=!!(event.modifiers & Qt.ShiftModifier)
    event.accepted=true
    if (k===Qt.Key_Escape) { back(); return }
    if (k===Qt.Key_Question && !search.activeFocus && !review.entering) { toggleHelp(); return }
    if (helpOpen) { help.scroll(dy || (k===Qt.Key_PageDown?6:k===Qt.Key_PageUp?-6:0)); return }
    if (event.isAutoRepeat && !dy && !dx) return
    if (composing && ctrl && [Qt.Key_Return,Qt.Key_Enter].includes(k)) {
      if (!shift) action("confirm")
      else if (review.isLastGroup) action("publish")
      return
    }
    if (browsing && tab===0 && ready && !search.activeFocus && !busy) {
      if (sub===0 && event.modifiers===Qt.NoModifier && (k===Qt.Key_C || k===Qt.Key_G)) {
        action("commit")
        if (k===Qt.Key_G) review.generate()
        return
      }
      if (sub===0 && event.modifiers===Qt.ShiftModifier && k===Qt.Key_G) {
        action("commit")
        if (review.canGroup) review.group()
        else review.notice = t("groupNeedTwo")
        return
      }
      if (event.modifiers===Qt.NoModifier && k===Qt.Key_P) { action("push"); return }
    }
    if (scopeRow.visible && ctrl && dx) {
      setScope(scopes[(scopes.indexOf(scope)+dx+scopes.length)%scopes.length])
    } else if (filterRow.visible && !search.activeFocus && k>=Qt.Key_1 && k<Qt.Key_1+filters.length)
      switchTab(tab,k-Qt.Key_1)
    else if (filterRow.visible && !search.activeFocus && ctrl && dx) switchTab(tab,(sub+dx+filters.length)%filters.length)
    else if (k===Qt.Key_Tab || k===Qt.Key_Backtab || (dx && (modal || item || actionFocus>=0))) {
      if (!actions.length) return
      forceActiveFocus()
      const d=dx || (k===Qt.Key_Backtab || (event.modifiers & Qt.ShiftModifier) ? -1 : 1)
      actionFocus=focusedAction ? (actionFocus+d+actions.length)%actions.length : d<0 ? actions.length-1 : 0
    } else if (k===Qt.Key_Return || k===Qt.Key_Enter) {
      if (focusedAction) action(focusedAction)
      else if (composing) review.toggle(review.currentChange)
      else if (browsingCheckpoint) openCheckpointFile(checkpointView.current)
      else if (!browsing) back()
      else openRow(list.current)
    } else if (composing) review.handle(k,dy,ctrl,shift)
    else if (k===Qt.Key_Backspace && tab===3 && item && !modal) back()
    else if (browsingCheckpoint) {
      if (dy) { actionFocus=-1; checkpointView.move(dy) }
      else if (k===Qt.Key_R) refresh()
    }
    else if (!browsing) details.move(dy)
    else if (dx && !search.activeFocus) switchTab(tab+dx)
    else if (dy) { actionFocus=-1; list.move(dy) }
    else if (k===Qt.Key_R && !search.activeFocus) refresh()
    else if (k===Qt.Key_Backspace && (browsingFolder || browsingAppFolder) && !search.activeFocus) {
      if (browsingFolder) parentFolder(); else parentAppFolder()
    }
    else if (k===Qt.Key_Space && !search.activeFocus) select(list.current)
    else if (k===Qt.Key_D && tab===0 && list.current?.name && !search.activeFocus) ask("show",["diff","--",list.current.name])
    else if (k===Qt.Key_Slash && tab!==4 && !search.activeFocus) beginSearch()
    else if (search.activeFocus) event.accepted=false
  }
  function beginSearch() {
    if ((tab===1 || tab===2) && !query) preSearchAppKey=AppGroups.rowKey(list.current)
    search.pasteError=""
    searching=true; actionFocus=-1; search.forceActiveFocus()
  }
  MouseArea {
    anchors.fill: parent
    z: 100
    acceptedButtons: Qt.BackButton | Qt.ForwardButton
    hoverEnabled: false
    onPressed: function(mouse) {
      mouse.accepted = true
      if (mouse.button === Qt.BackButton) page.navigateBack()
      else if (mouse.button === Qt.ForwardButton) page.navigateForward()
    }
  }
  BoundedProcess {
    id: readWorker
    maxStdoutBytes: 513 * 1024
    onSucceeded: function(data, meta) {
      if (!mutationWorker.running) page.host.fetching = false
      if (page.queuedRead) {
        const next = page.queuedRead
        page.queuedRead = null
        Qt.callLater(() => {
          if (next.epoch === page.readEpoch) {
            page.ask(next.kind, next.args, { keepError: next.keepError })
          }
        })
        return
      }
      if (page.activeReadEpoch !== page.readEpoch || mutationWorker.running) return
      page.handleReadSuccess(data, meta)
    }
    onFailed: function(err) {
      if (!mutationWorker.running) page.host.fetching = false
      if (page.queuedRead) {
        const next = page.queuedRead
        page.queuedRead = null
        Qt.callLater(() => {
          if (next.epoch === page.readEpoch) {
            page.ask(next.kind, next.args, { keepError: next.keepError })
          }
        })
        return
      }
      if (err && err.outcome === "cancelled") return
      if (page.activeReadEpoch !== page.readEpoch) return
      page.deferredRead = null
      if (page.readRequest === "preview") page.previewContext = null
      if (page.composing) {
        if (page.readRequest === "preview" || !page.readKeepError || !review.error) {
          review.setError((err && (err.failure || err.what)) || page.t("failed"), false)
        }
        return
      }
      if (!page.readKeepError || !page.problem) {
        page.setProblem(err)
        page.actionFocus = 0
      }
    }
  }
  BoundedProcess {
    id: mutationWorker
    maxStdoutBytes: 513 * 1024
    onSucceeded: function(data) {
      page.host.fetching = false
      page.handleMutationSuccess(data)
    }
    onFailed: function(err) {
      page.host.fetching = false
      page.stepUpAfterAction = false
      if (err && err.outcome === "cancelled") {
        const fromReview = page.activeCommitFromReview
        page.activeCommitPaths = []
        page.activeCommitFromReview = false
        if (fromReview) {
          page.composing = true
          page.actionFocus = -1
          page.forceActiveFocus()
        }
        if (page.pendingRefreshAfterMutation) {
          page.pendingRefreshAfterMutation = false
          Qt.callLater(() => page.refresh(true))
        }
        return
      }
      if (err && err.data && err.data.push_error) {
        page.activeCommitPaths = []
        page.activeCommitFromReview = false
        review.clearPlan()
        page.composing = false
        page.item = null
        page.selected = []
        page.actionFocus = 0
        page.setProblem(err)
        page.pendingRefreshAfterMutation = false
        Qt.callLater(() => page.refresh(true))
        return
      }
      const fromReview = page.activeCommitFromReview
      page.activeCommitPaths = []
      page.activeCommitFromReview = false
      page.pendingRefreshAfterMutation = false
      if (page.composing || fromReview) {
        page.composing = true
        review.setError((err && (err.failure || err.what)) || page.t("failed"), false)
      } else {
        page.setProblem(err)
        page.actionFocus = 0
      }
      Qt.callLater(() => page.refresh(true))
    }
  }
  HelpView { id: help; panel: page; anchors.fill: parent; visible: page.helpOpen }
  ColumnLayout {
    visible: !page.helpOpen
    anchors.fill: parent
    spacing: Style.space(7)
    StatusHeader { panel: page }
    RowLayout {
      Layout.fillWidth: true
      spacing: 0
      enabled: !page.modal
      Repeater {
        model: page.tabs
        ActionButton {
          required property string modelData
          required property int index
          Layout.fillWidth: true
          Layout.preferredWidth: 1
          label: page.t(modelData)
          chosen: index===page.tab
          onClicked: page.switchTab(index)
          Rectangle {
            anchors.bottom: parent.bottom; width: parent.width; height: Style.space(2)
            visible: parent.chosen; color: page.accent
          }
        }
      }
    }
    RowLayout {
      id: filterRow
      visible: page.ready && page.browsing && page.filters.length>0
      Layout.fillWidth: true
      Repeater {
        model: page.filters
        ActionButton {
          required property string modelData
          required property int index
          label: page.t(modelData)
          shortcut: Commons.I18n.formatNumber(index+1)
          tip: page.t("tip."+modelData)
          chosen: index===page.sub
          onClicked: page.switchTab(page.tab,index)
        }
      }
      Item { Layout.fillWidth: true }
      ActionButton { icon:"󰍉"; label:page.t("tip.search"); onClicked:page.beginSearch() }
    }
    Field {
      id: search
      visible: page.searching && page.browsing
      executable: page.host.executable
      strings: page.strings
      hint: page.t("search")
      onTextChanged: {
        if (page.tab===1 || page.tab===2) {
          const hasQuery=!!text.trim()
          if (hasQuery && !page.preSearchAppKey)
            page.preSearchAppKey=AppGroups.rowKey(page.list.current)
          if (hasQuery) page.list.currentIndex=0
        } else if (page.list) {
          page.clearCursor(page.tab)
          page.list.currentIndex=0
        }
        if (page.paged) { page.entries=[]; page.more=false; page.pageTotal=0; page.searchTruncated=false; page.offset=0; searchDelay.restart() }
      }
      Keys.onReturnPressed: event => {event.accepted=true;page.forceActiveFocus()}
      Keys.onEnterPressed: event => {event.accepted=true;page.forceActiveFocus()}
      Keys.onDownPressed: event => {event.accepted=true;page.forceActiveFocus()}
    }
    RowLayout {
      visible: page.browsingFolder
      Layout.fillWidth: true
      spacing: Style.space(6)
      ActionButton {
        icon: page.actionIcons.back
        label: page.t("parentFolder")
        onClicked: page.parentFolder()
      }
      TipLabel {
        Layout.fillWidth: true
        text: "~/" + page.folder + "/"
        elide: Text.ElideMiddle
        font.bold: true
        tip: truncated ? text : page.folderInfo.rule || ""
      }
    }
    RowLayout {
      visible: page.browsingAppFolder
      Layout.fillWidth: true
      spacing: Style.space(6)
      ActionButton {
        icon: page.actionIcons.back
        label: page.t("tip.backFolder")
        onClicked: page.parentAppFolder()
      }
      TipLabel {
        Layout.fillWidth: true
        text: page.appBreadcrumb()
        elide: Text.ElideMiddle
        font.bold: true
        tip: truncated ? text : ""
      }
    }
    TipLabel {
      visible: page.browsing && page.tab===0 && page.ready && !!text
      Layout.fillWidth: true
      text: page.searching && search.pasteError ? search.pasteError :
            page.selected.length ? page.count("selected",page.selected.length) :
            page.paged && (page.more || page.offset) ? (
              page.pageTotal > 0 ?
                page.t(page.searchTruncated ? "pageOfMore" : "pageOf")
                  .arg(Commons.I18n.formatNumber(1 + Math.floor(page.offset / 250)))
                  .arg(Commons.I18n.formatNumber(
                    page.searchTruncated
                      ? Math.max(1, Math.floor(page.pageTotal / 250))
                      : Math.max(1, Math.ceil(page.pageTotal / 250))
                  )) :
                page.t("pageNumber").arg(Commons.I18n.formatNumber(1 + Math.floor(page.offset / 250)))
            ) :
            page.s.error || (page.s.checked ? page.t("checkTime").arg(page.date(page.s.checked)) : page.t("unknown"))
      tip: page.paged && (page.more || page.offset) && page.searchTruncated
        ? page.t("tip.ignoredSearchTruncated")
        : (truncated ? text : "")
      opacity: page.searching && search.pasteError ? 1.0 : 0.72
      font.pixelSize: Style.font.bodySmall
    }
    Rectangle {
      id: browseNotice
      Layout.fillWidth: true
      visible: (page.browsingCheckpoint && page.omittedBytes > 0) || page.browsing && ((page.tab === 0 && (page.hasStatusError || (page.sub === 0 && page.hasTimerWarning))) || ((page.tab === 1 || page.tab === 2 || page.tab === 3) && page.omittedBytes > 0))
      readonly property bool isStatusErr: page.tab === 0 && page.hasStatusError
      readonly property bool isTimerWarn: page.tab === 0 && page.sub === 0 && !isStatusErr && page.hasTimerWarning
      readonly property color ruleColor: isStatusErr ? page.urgent : page.warning
      implicitHeight: browseNoticeCol.implicitHeight + Style.space(10)
      color: Util.alpha(ruleColor, isTimerWarn && timerNoticeHover.containsMouse && !page.busy ? 0.16 : 0.10)
      radius: Style.cornerRadius
      Rectangle {
        anchors.left: parent.left
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        width: Style.space(2)
        color: browseNotice.ruleColor
      }
      Column {
        id: browseNoticeCol
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.leftMargin: Style.space(10)
        anchors.rightMargin: Style.space(8)
        anchors.topMargin: Style.space(5)
        spacing: Style.space(2)
        Label {
          width: parent.width
          wrapMode: Text.Wrap
          elide: Text.ElideNone
          font.bold: browseNotice.isStatusErr || browseNotice.isTimerWarn
          font.pixelSize: Style.font.bodySmall
          text: browseNotice.isStatusErr ? (page.s.error || "") :
                browseNotice.isTimerWarn ? page.timerWarnHeadline :
                page.t("outputTruncated").arg(Commons.I18n.formatNumber(page.omittedBytes))
        }
        Label {
          width: parent.width
          visible: (browseNotice.isStatusErr && !!(page.s && page.s.todo)) || (browseNotice.isTimerWarn && !!page.timerWarnTodo)
          wrapMode: Text.Wrap
          elide: Text.ElideNone
          color: page.accent
          font.pixelSize: Style.font.bodySmall
          text: browseNotice.isStatusErr ? ((page.s && page.s.todo) || "") :
                browseNotice.isTimerWarn ? page.timerWarnTodo : ""
        }
      }
      MouseArea {
        id: timerNoticeHover
        anchors.fill: parent
        enabled: browseNotice.isTimerWarn && !page.busy
        hoverEnabled: enabled
        cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
        onClicked: page.activateTimerWarning()
      }
    }
    StackLayout {
      visible: page.browsing
      Layout.fillWidth: true
      Layout.fillHeight: true
      currentIndex: page.tab
      FilesView { id: files; panel: page }
      AppsView { id: apps; panel: page }
      AppsView { id: extrasView; panel: page }
      HistoryView { id: history; panel: page }
      SettingsView { id: settings; panel: page }
    }
    CheckpointView {
      id: review
      panel: page
      visible: page.composing
      Layout.fillWidth: true
      Layout.fillHeight: true
    }
    TipLabel {
      visible: !page.composing && (page.modal || !!page.item) && !page.problem && !page.detail
      Layout.fillWidth: true
      font.bold: true
      text: page.pending ? page.t("danger") : page.item ? page.displayName(page.item) || page.t(page.item.key) : ""
      tip: truncated ? text : ""
    }
    CheckpointFilesView {
      id: checkpointView
      panel: page
      visible: page.browsingCheckpoint
      Layout.fillWidth: true
      Layout.fillHeight: true
    }
    Flickable {
      id: details
      visible: !page.browsing && !page.composing && !page.browsingCheckpoint
      Layout.fillWidth: true
      Layout.fillHeight: true
      clip: true
      contentHeight: detailColumn.implicitHeight
      boundsBehavior: Flickable.StopAtBounds
      function move(d) { contentY=Math.max(0,Math.min(contentHeight-height,contentY+d*Style.space(42))) }
      Column {
        id: detailColumn
        width: details.width
        spacing: Style.space(10)
        readonly property bool appDetail: (page.tab===1 || page.tab===2) && !!page.item && !page.modal && !page.problem && !page.detail
        readonly property var appMeta: appDetail ? apps.metadataRows(page.item) : []
        onAppDetailChanged: details.contentY=0
        Rectangle {
          id: noticeBanner
          width: parent.width
          visible: !!page.problem || (!!page.pending && !page.detail && !!(page.pending.warnings && page.pending.warnings.length))
          readonly property bool isError: !!page.problem
          readonly property color ruleColor: isError ? page.urgent : page.warning
          implicitHeight: noticeContent.implicitHeight + Style.space(12)
          color: Util.alpha(ruleColor, 0.10)
          radius: Style.cornerRadius
          Rectangle {
            anchors.left: parent.left
            anchors.top: parent.top
            anchors.bottom: parent.bottom
            width: Style.space(2)
            color: noticeBanner.ruleColor
          }
          Column {
            id: noticeContent
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.leftMargin: Style.space(10)
            anchors.rightMargin: Style.space(8)
            anchors.topMargin: Style.space(6)
            spacing: Style.space(4)
            Label {
              width: parent.width
              visible: noticeBanner.isError && !!(page.problemInfo?.what || page.problem)
              wrapMode: Text.Wrap
              elide: Text.ElideNone
              font.bold: true
              text: page.problemInfo?.what || page.problem
            }
            Label {
              width: parent.width
              visible: noticeBanner.isError && !!(page.problemInfo?.todo)
              wrapMode: Text.Wrap
              elide: Text.ElideNone
              color: page.accent
              font.pixelSize: Style.font.bodySmall
              text: page.problemInfo?.todo || ""
            }
            Label {
              width: parent.width
              visible: noticeBanner.isError && !!(page.problemInfo?.details)
              wrapMode: Text.Wrap
              elide: Text.ElideNone
              opacity: 0.8
              font.pixelSize: Style.font.bodySmall
              text: page.problemInfo?.details || ""
            }
            Label {
              width: parent.width
              visible: !noticeBanner.isError
              wrapMode: Text.Wrap
              elide: Text.ElideNone
              font.pixelSize: Style.font.bodySmall
              text: (page.pending?.warnings || []).join("\n")
            }
          }
        }
        GridLayout {
          width: parent.width
          visible: detailColumn.appDetail && !launcherAdoptForm.visible && detailColumn.appMeta.length > 0
          columns: 2
          columnSpacing: Style.space(14)
          rowSpacing: Style.space(3)
          Repeater {
            model: detailColumn.appMeta.length * 2
            Label {
              required property int index
              readonly property var rowData: detailColumn.appMeta[Math.floor(index / 2)] || ({})
              readonly property bool isKey: index % 2 === 0
              Layout.fillWidth: !isKey
              Layout.alignment: Qt.AlignTop
              wrapMode: isKey ? Text.NoWrap : Text.Wrap
              elide: Text.ElideNone
              opacity: isKey ? 0.68 : 1.0
              color: !isKey && rowData.accent ? page.accent : page.ink
              text: isKey ? String(rowData.label || "") : String(rowData.value || "")
            }
          }
        }
        Label {
          id: detailScopeNotes
          width: parent.width
          visible: detailColumn.appDetail && !!text
          wrapMode: Text.Wrap
          elide: Text.ElideNone
          opacity: 0.72
          text: detailColumn.appDetail ? apps.scopeNotes(page.item) : ""
        }
        Label {
          id: detailDrift
          width: parent.width
          visible: detailColumn.appDetail && !launcherAdoptForm.visible && !!text
          wrapMode: Text.Wrap
          elide: Text.ElideNone
          color: page.warning
          text: detailColumn.appDetail ? apps.driftLine(page.item) : ""
        }
        Column {
          id: launcherAdoptForm
          width: parent.width
          visible: detailColumn.appDetail && page.launcherPicking(page.item)
          spacing: Style.space(6)
          TipLabel {
            width: parent.width
            text: page.appType(page.item || {}) + " · " + String(page.item?.description || "")
            tip: truncated ? text : ""
          }
          Row {
            spacing: Style.space(4)
            Label {
              anchors.verticalCenter: parent.verticalCenter
              text: page.t("launcherIcon")
              font.bold: true
            }
            ActionButton {
              label: page.t("launcherIconExisting")
              tip: page.t("tip.launcherIconExisting")
              chosen: page.launcherIconMode === "existing"
              enabled: !!(page.item?.icon_options?.existing?.available)
              onClicked: page.launcherIconMode = "existing"
            }
            ActionButton {
              label: page.t("launcherIconTheme")
              tip: page.t("tip.launcherIconTheme")
              chosen: page.launcherIconMode === "theme"
              onClicked: page.launcherIconMode = "theme"
            }
            ActionButton {
              label: page.t("launcherIconDefault")
              tip: page.t("tip.launcherIconDefault")
              chosen: page.launcherIconMode === "default"
              onClicked: page.launcherIconMode = "default"
            }
          }
          Rectangle {
            id: launcherIconFieldBox
            width: parent.width
            visible: page.launcherIconMode === "theme"
            implicitHeight: Style.space(34)
            color: "transparent"
            border.color: themeIconField.activeFocus ? page.accent : page.selectedFill
            radius: Style.cornerRadius
            Field {
              id: themeIconField
              anchors.fill: parent
              anchors.margins: Style.space(6)
              executable: page.host.executable
              strings: page.strings
              hint: page.t("launcherIconNameHint")
              maximumLength: 101
              text: page.launcherIconFilter
              onTextEdited: {
                page.launcherIconFilter = text
                page.launcherIconName = text
              }
              onActiveFocusChanged: if (activeFocus) page.actionFocus = -1
              Keys.onPressed: event => {
                if ([Qt.Key_Tab, Qt.Key_Backtab, Qt.Key_Return, Qt.Key_Enter, Qt.Key_Escape].includes(event.key)) {
                  event.accepted = true
                  page.forceActiveFocus()
                  page.actionFocus = -1
                }
              }
            }
          }
          Connections {
            target: page
            function onLauncherIconFilterChanged() {
              if (themeIconField.text !== page.launcherIconFilter)
                themeIconField.text = page.launcherIconFilter
            }
          }
          RowLayout {
            width: parent.width
            spacing: Style.space(8)
            Rectangle {
              Layout.preferredWidth: Style.space(36)
              Layout.preferredHeight: Style.space(30)
              HoverHandler { id: previewHover; blocking: false }
              Hint {
                hot: previewHover.hovered
                message: page.t(launcherIconPreview.status === Image.Ready ? "launcherIconPreview" : "tip.noIconPreview")
              }
              radius: Style.cornerRadius
              color: Util.alpha(page.ink, 0.08)
              Image {
                id: launcherIconPreview
                anchors.centerIn: parent
                width: Style.space(22)
                height: Style.space(22)
                source: page.launcherPreviewSource(page.item)
                sourceSize.width: width
                sourceSize.height: height
                fillMode: Image.PreserveAspectFit
                visible: status === Image.Ready
              }
              Label {
                anchors.centerIn: parent
                visible: launcherIconPreview.status !== Image.Ready
                text: page.t("launcherIconUnavailable")
                font.pixelSize: Style.font.caption
                opacity: 0.55
              }
            }
            Label {
              Layout.fillWidth: true
              wrapMode: Text.Wrap
              elide: Text.ElideNone
              font.pixelSize: Style.font.bodySmall
              opacity: 0.72
              text: page.launcherIconNote(page.item)
            }
          }
          Label {
            width: parent.width
            visible: page.launcherIconMode === "theme"
            wrapMode: Text.Wrap
            elide: Text.ElideNone
            font.pixelSize: Style.font.bodySmall
            opacity: 0.72
            text: page.t("launcherIconActiveSet").arg(String(page.item?.icon_options?.active_set || ""))
          }
          Label {
            width: parent.width
            visible: page.launcherIconMode === "theme" && page.launcherSuggestionTotal(page.item) > 0
            font.pixelSize: Style.font.bodySmall
            opacity: 0.72
            text: page.t("launcherIconSuggestions")
          }
          Flow {
            width: parent.width
            visible: page.launcherIconMode === "theme" && page.launcherSuggestions(page.item).length > 0
            spacing: Style.space(4)
            Repeater {
              model: page.launcherIconMode === "theme" ? page.launcherSuggestions(page.item) : []
              ActionButton {
                required property var modelData
                label: String((modelData && modelData.name) || "")
                tip: page.launcherSourceLabel(modelData && modelData.source) + (chosen ? "\n" + page.t("tip.clearSuggestion") : "")
                chosen: page.launcherIconName === String((modelData && modelData.name) || "")
                onClicked: page.launcherIconName = chosen ? "" : String(modelData.name)
              }
            }
          }
        }
        Label {
          id: body
          width: parent.width
          visible: !!text && !page.problem
          wrapMode: Text.Wrap
          elide: Text.ElideNone
          text: {
            const r=page.item
            if (page.detail) return page.detail
            if (page.pending) return page.pending.description
            if (!r) return ""
            if (page.tab===1 || page.tab===2) return launcherAdoptForm.visible ? "" : apps.description(r)
            return r.rule || r.note || r.code || ""
          }
          onTextChanged: details.contentY=0
        }
        Label {
          id: pendingNotes
          width: parent.width
          visible: !!page.pending && !page.problem && !page.detail && !!(page.pending.notes && page.pending.notes.length)
          wrapMode: Text.Wrap
          elide: Text.ElideNone
          opacity: 0.75
          font.pixelSize: Style.font.bodySmall
          text: (page.pending?.notes || []).join("\n")
        }
      }
    }
    Label {
      id: detailFooter
      Layout.fillWidth: true
      visible: (page.tab===1 || page.tab===2) && !!page.item && !page.modal && !page.problem && !page.detail && !!text
      wrapMode: Text.Wrap
      elide: Text.ElideNone
      opacity: 0.6
      text: (page.tab===1 || page.tab===2) && page.item && !page.modal && !page.problem && !page.detail
        ? (page.launcherIconEditing ? apps.iconScopeNote(page.item, page.scope) : apps.footer(page.item)) : ""
    }
    RowLayout {
      id: scopeRow
      visible: (page.tab===1 || page.tab===2) && !!page.item && !page.modal && !page.problem && !page.detail
        && !(page.item.supported === false && (page.item.app_type === "plugin" || page.item.app_type === "theme"))
        && (!page.item.protected || !!page.item.desired || page.listOf(page.item.preference_scopes).length>0)
      Label { text: page.t("scope") + ":" }
      Repeater {
        model: page.scopes
        ActionButton {
          required property string modelData
          label: page.scopeLabel(modelData)
          tip: page.t("tip.scopePath").arg(page.scopeFile(modelData))
          chosen: page.scope===modelData
          onClicked: page.setScope(modelData)
        }
      }
    }
    Rectangle { Layout.fillWidth:true; height:1; color:page.ink; opacity:0.15 }
    Row {
      spacing: Style.space(3)
      visible: page.actions.length>0
      Repeater {
        model: page.actions
        Row {
          required property string modelData
          required property int index
          spacing: Style.space(3)
          readonly property bool showDivider: (page.tab===1 || page.tab===2) && !!page.item && !page.modal && !page.detail && !page.problem
            && index>0
            && ["install","remove","repair"].includes(page.actions[index-1])
            && ["save","changeIcon","keep","exclude","skip","forget"].includes(modelData)
          Rectangle {
            visible: parent.showDivider
            anchors.verticalCenter: parent.verticalCenter
            width: 1
            height: Style.space(18)
            color: page.ink
            opacity: 0.2
          }
          ActionButton {
            label: page.actionLabel(parent.modelData)
            icon: page.actionIcon(parent.modelData)
            iconColor: parent.modelData === "forget" && (page.tab === 1 || page.tab === 2) && page.item ? page.urgent : "transparent"
            tip: page.actionTip(parent.modelData)
            chosen: page.actionFocus===parent.index
            enabled: parent.modelData==="back" || parent.modelData==="cancel" ||
                     (!page.busy &&
                      (parent.modelData!=="previous" || page.offset > 0) &&
                      (parent.modelData!=="next" || page.more) &&
                      (parent.modelData!=="save" || page.canSaveLauncher()) &&
                      (!page.pending || !page.confirmLocked || !["confirm","acknowledgePush"].includes(parent.modelData)) &&
                      (!page.composing || parent.modelData==="cancel" || (parent.modelData==="skipGroup" ? review.canSkip : review.canSave)))
            onClicked: page.action(parent.modelData)
          }
        }
      }
    }
    RowLayout {
      Layout.fillWidth:true
      Label {
        Layout.fillWidth:true; opacity:0.72; font.pixelSize:Style.font.caption
        text: page.focusedAction ? page.actionLabel(page.focusedAction) : page.busy ? page.t("loading") :
              page.composing ? page.t("reviewKeys") : filterRow.visible ? page.t(page.tab===2 ? "filterHintExtras" : "filterHint") : page.t("hint")
      }
      Label {
        opacity:0.72; font.pixelSize:Style.font.caption
        text: page.focusedAction ? page.t("actionKeys") :
              page.composing ? page.t(review.groupingActive ? "reviewExitGrouping" : "reviewCancel") :
              page.t(page.browsingCheckpoint ? "checkpointKeys" : "keys")
      }
    }
  }
}

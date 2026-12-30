import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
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
  readonly property color selectedFill: Style.selectedFillFor(ink, accent)
  readonly property var s: host.summary
  readonly property bool ready: !!s.ready && !!s.configured
  readonly property var tabs: ["files","apps","history","settings"]
  readonly property string tabName: tabs[tab]
  readonly property var actionIcons: Actions.icons(Commons.I18n.rightToLeft)
  readonly property var filters: tab===0 ? ["changed","tracked","untracked","ignored"] :
                                 tab===1 ? ["user","defaults","catalog","all"] : []
  readonly property var list: [files,apps,history,settings][tab]
  readonly property bool browsing: !item && !detail && !problem && !modal
  readonly property bool modal: !!pending || composing
  readonly property bool busy: worker.running
  readonly property string query: searching ? search.text.trim().toLowerCase() : ""
  readonly property bool paged: tab===0 && sub>=1
  readonly property bool browsingFolder: browsing && tab===0 && sub>=1 && !!folder
  readonly property bool browsingAppFolder: browsing && tab===1 && appPath.length>0 && !query
  readonly property var appRows: tab===1 ? AppGroups.buildRows(entries, appPath, query, k => page.t(k)) : []
  readonly property var filtered: paged ? entries : filterRows(entries)
  readonly property var scopes: s.profile && s.profile !== "shared" ? ["shared",s.profile,"local"] : ["shared","local"]
  property int tab: 0
  property int sub: 0
  property var entries: []
  property var selected: []
  property var info: ({})
  property var item: null
  property var pending: null
  property var previewContext: null
  property string scope: "shared"
  property string folder: ""
  property var folderInfo: ({})
  property var folderForward: []
  property var appPath: []
  property var appPathHistory: []
  property var appForward: []
  property string settingsForward: ""
  property string pendingAppFocusKey: ""
  property string preSearchAppKey: ""
  property bool hadAppQuery: false
  onQueryChanged: {
    if (tab !== 1) {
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
  property var models: ({})
  property string detail: ""
  property string problem: ""
  property bool composing: false
  property bool searching: false
  property bool helpOpen: false
  property int actionFocus: -1
  property string request: ""
  property var queued: null
  readonly property var actions: {
    if (composing) return ["cancel","confirm","publish"]
    if (pending) return pending.requiresVisibilityAck ? ["cancel","acknowledgePush"] : ["cancel","confirm"]
    if (detail || problem) return ["back"]
    if (!item) return list.actions
    if (item.id) return ["back","compare","restore"]
    return ["back"].concat(tab===1 ? apps.appActions(item, scope) : files.fileActions(item))
  }
  readonly property string focusedAction: actions[actionFocus] || ""
  function actionLabel(key) {
    if (key === "confirm" && composing) return t("newCheckpoint")
    if (key === "confirm" && pending?.terminal) return t("apply")
    if (key === "ignore-folder") return t(folderInfo.partial ? "ignoreUntrackedFolder" : "ignoreFolder")
    if (key === "unignore-folder") return t("unignoreFolder")
    if (key === "edit-gitignore") return t("editGitignore")
    return t(key)
  }

  function t(k) { return strings.t(k) }
  function count(k,n) { return strings.tn(k,n).arg(Commons.I18n.formatNumber(n)) }
  function date(sec) { return new Date(sec*1000).toLocaleString(Qt.locale(Commons.I18n.formatLocale),"MMM d  HH:mm") }
  function listOf(v) { return AppGroups.toList(v) }
  function displayName(r) {
    if (!r) return ""
    if (r.label) return t(r.label)
    if (tab===1 && r.folder) return r.labelKey ? t(r.labelKey) : AppGroups.categoryLabel(r.path, k => page.t(k))
    if (tab===1 && r.display_name) return r.display_name
    const raw = String(r.name || "").replace(/^launcher:/,"")
    if (browsingFolder && !query && raw.startsWith(folder+"/"))
      return raw.slice(folder.length+1)
    return raw
  }
  function appCategoryLabel(path) { return AppGroups.categoryPathLabel(path, k => page.t(k)) }
  function appBreadcrumb() { return AppGroups.breadcrumbText(appPath, t(filters[sub]), k => page.t(k)) }
  function scopeLabel(s) { return s==="local" ? t("localScope") : s==="shared" ? t("sharedScope") : settings.label(s) }
  function isAppDrifted(r) { return AppGroups.isDrifted(r) }
  function setScope(nextScope) {
    scope=nextScope
    if (actionFocus>=actions.length) actionFocus=Math.max(0, actions.length-1)
  }
  function appType(r) { return r.app_type ? t("app."+r.app_type) : "" }
  function preference(r) { return r.desired==="install" ? t("keep") : r.desired==="remove" ? t("exclude") : "" }
  function filterRows(rows) {
    return !query ? rows : rows.filter(r => [r.name,r.category,r.source,r.rule,r.desired,r.change,
      appType(r),preference(r),r.desired?t("configured"):"",r.custom?t("custom"):""].join(" ").toLowerCase().includes(query))
  }
  function resetPanel() { switchTab(0) }
  function reopenPanel() {
    pending=null; problem=""; detail=""; actionFocus=-1
    forceActiveFocus()
    refresh()
  }
  function switchTab(n, filter=0) {
    helpOpen=false; item=null; pending=null; composing=false; stepUpAfterAction=false
    folder=""; folderInfo=({}); folderForward=[]; appPath=[]; appPathHistory=[]; appForward=[]; settingsForward=""
    pendingAppFocusKey=""; preSearchAppKey=""; hadAppQuery=false
    offset=0; more=false; problem=""; detail=""; selected=[]; searching=false; actionFocus=-1
    settings.group=""; search.text=""; search.pasteError=""; entries=[]; sub=filter
    tab=(n+tabs.length)%tabs.length
    list.currentIndex=0
    searchDelay.stop()
    forceActiveFocus()
    refresh()
  }
  function showProfiles() { switchTab(3); settings.show("profiles") }
  function toggleHelp() { helpOpen=!helpOpen; forceActiveFocus() }
  function refresh() {
    host.refresh()
    if (tab===0 && (sub===0 || !ready)) {
      if (busy) queued=["ignore",[]]
    } else if (paged) loadPage(offset)
    else if (tab===0) ask("list",["files",filters[sub]])
    else if (tab===1) {
      if (!pendingAppFocusKey)
        pendingAppFocusKey = item ? AppGroups.rowKey(item) : AppGroups.rowKey(list.current)
      ask("list",["apps",filters[sub]])
    } else if (tab===2) ask("list",["history"])
    else ask("info",["info"])
    if (tab!==1) list.currentIndex=0
  }
  function openAppFolder(path, keepForward=false) {
    if (!keepForward) appForward=[]
    appPathHistory=AppGroups.toList(appPathHistory).concat([AppGroups.rowKey(list.current)])
    appPath=AppGroups.toList(path)
    preSearchAppKey=""
    hadAppQuery=false
    searching=false; search.text=""; search.pasteError=""; actionFocus=-1
    list.currentIndex=0; list.positionViewAtBeginning()
  }
  function parentAppFolder(recordForward=false) {
    const currentPath=AppGroups.toList(appPath)
    if (!currentPath.length) return
    if (recordForward) appForward=AppGroups.toList(appForward).concat([currentPath])
    const history=AppGroups.toList(appPathHistory)
    const key=history.length ? history.pop() : ""
    appPathHistory=history
    appPath=currentPath.slice(0, currentPath.length-1)
    preSearchAppKey=""
    hadAppQuery=false
    actionFocus=-1
    Qt.callLater(() => restoreAppSelection(key))
  }
  function restoreAppSelection(key) {
    if (tab!==1) return
    const rows=appRows
    const idx=key ? rows.findIndex(r => AppGroups.rowKey(r)===key) : -1
    if (idx>=0) {
      list.currentIndex=idx
      list.positionViewAtIndex(idx, ListView.Contain)
    } else {
      list.currentIndex=Math.min(Math.max(0, list.currentIndex), Math.max(0, rows.length-1))
    }
  }
  function loadPage(start) {
    offset=start; more=false; entries=[]; actionFocus=-1
    const args=["file-page",filters[sub],String(offset),"--",query]
    if (sub>=1 && folder) args.push(folder)
    ask("page",args)
  }
  function openFolder(path, keepForward=false) {
    if (!keepForward) folderForward=[]
    folder=String(path || "").replace(/\/+$/,"")
    searching=false; search.text=""; search.pasteError=""; searchDelay.stop()
    selected=[]; offset=0; actionFocus=-1
    loadPage(0)
  }
  function parentFolder(recordForward=false) {
    if (!folder) return
    if (recordForward) folderForward=folderForward.concat([folder])
    const idx=folder.lastIndexOf("/")
    openFolder(idx>=0 ? folder.slice(0,idx) : "", true)
  }
  function navigateBack() {
    if (helpOpen) { toggleHelp(); return }
    if (composing && busy) return
    if (modal) { pending=null; composing=false }
    else if (detail || problem) { detail=""; problem="" }
    else if (item) item=null
    else if (tab===3 && settings.group) { settingsForward=settings.group; settings.show("") }
    else if (searching) {
      const key=tab===1 ? preSearchAppKey : ""
      preSearchAppKey=""
      hadAppQuery=false
      searching=false; search.text=""; search.pasteError=""
      if (tab===1 && key) Qt.callLater(() => restoreAppSelection(key))
    }
    else if (selected.length) selected=[]
    else if (tab===0 && sub>=1 && folder) parentFolder(true)
    else if (tab===1 && appPath.length) parentAppFolder(true)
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
    } else if (tab===1 && appForward.length) {
      const stack=AppGroups.toList(appForward)
      const next=stack.pop()
      appForward=stack
      openAppFolder(next, true)
    } else if (tab===3 && !settings.group && settingsForward) {
      const next=settingsForward
      settingsForward=""
      settings.show(next)
    }
  }
  Timer {
    id: searchDelay
    interval: 180
    onTriggered: if (page.paged) page.loadPage(0)
  }
  function isNetworkArgs(args) {
    for (let i = 0; i < args.length; i++) {
      if (args[i] === "--") break
      if (["fetch","push","pull","checkpoint-push","sync"].includes(args[i])) return true
    }
    return false
  }
  function ask(kind,args) {
    if (busy) { queued=[kind,args]; return }
    if (kind==="ignore") return
    request=kind; problem=""
    host.fetching=isNetworkArgs(args)
    worker.command=[host.executable,"--json"].concat(args)
    worker.running=true
  }
  function receive(raw) {
    if (queued) return
    try {
      const data=JSON.parse(raw)
      if (data?.failure) {
        if (composing) review.error=data.failure
        else { problem=data.failure; actionFocus=0 }
        return
      }
      if (request==="page") {
        if (searchDelay.running) return
        folderInfo=data.folder || ({})
        if (!data.rows.length && offset && !data.more) { loadPage(0); return }
        more=data.more; entries=data.rows; list.currentIndex=0; list.positionViewAtBeginning()
      } else if (request==="models") {
        models=data; settings.show("models")
      } else if (request==="info") {
        info=data
        if (settings.group==="profiles") settings.show("profiles")
      } else if (request==="preview") {
        const ctx = previewContext || ({})
        previewContext = null
        const extraLines = [].concat(data.notes || [], data.warnings || [])
        const extraBlock = extraLines.length ? "\n\n" + extraLines.join("\n") : ""
        const requiresVisAck = !!data.visibility?.requires_ack
        const reviewFlags = data.review_token ? ["--expect-review", data.review_token] : []
        if (data.action==="noop" || data.resolved_action==="noop") {
          detail=t("upToDate").arg(data.upstream || data.status?.upstream || "origin")
          actionFocus=0
          host.refresh()
        } else if (data.action==="push") {
          const description = (data.dest_absent ?
            strings.tn("confirmPushAbsent", data.ahead).arg(Commons.I18n.formatNumber(data.ahead), data.branch) :
            data.upstream ?
              strings.tn("confirmPush",data.ahead).arg(Commons.I18n.formatNumber(data.ahead),data.branch,data.upstream) :
              t("confirmPushNewBranch").arg(data.branch)) + extraBlock
          pending={
            args:["--yes"].concat(reviewFlags, ["push"]),
            ackArgs:["--yes"].concat(reviewFlags, ["--allow-unknown-visibility", "push"]),
            requiresVisibilityAck:requiresVisAck,
            description
          }
          actionFocus=0
        } else if (data.action==="pull") {
          pending={
            args:["--yes"].concat(reviewFlags, ["pull"]),
            description:t("confirmPull").arg(data.branch,data.files.join("\n")) + extraBlock
          }
          actionFocus=0
        } else if (data.action==="restore") {
          pending={
            args:["--yes"].concat(reviewFlags, ["restore",data.oid]),
            description:t("confirmRestore").arg(data.oid.slice(0,10),data.files.join("\n")) + extraBlock
          }
          actionFocus=0
        } else if (data.action==="checkpoint-files") {
          const targetArgs = reviewFlags.concat(["checkpoint-files","--",ctx.subject || ""], ctx.picked || data.files)
          if (!extraLines.length && ctx.autoConfirm) {
            Qt.callLater(() => page.ask("done", targetArgs))
          } else {
            const description = t("confirmCheckpointFiles").arg(data.files.join("\n")) + extraBlock
            pending={args:targetArgs, description}
            composing=false
            actionFocus=0
          }
        } else if (data.action==="checkpoint-push") {
          const description = strings.tn("confirmCheckpointPush", data.ahead)
            .arg(Commons.I18n.formatNumber(data.ahead), data.branch)
            + "\n\n" + data.files.join("\n") + extraBlock
          const tail = ["checkpoint-push","--",ctx.subject || ""].concat(ctx.picked || data.files)
          pending={
            args:["--yes"].concat(reviewFlags, tail),
            ackArgs:["--yes"].concat(reviewFlags, ["--allow-unknown-visibility"], tail),
            requiresVisibilityAck:requiresVisAck,
            description
          }
          composing=false
          actionFocus=0
        } else {
          const baseDesc = ctx.description || (data.action + " -- " + data.files.join(" "))
          pending={
            args:["--yes"].concat(reviewFlags, [data.action,"--"], data.files),
            description:baseDesc + extraBlock,
            stepUp:!!ctx.stepUp
          }
          actionFocus=0
        }
      } else if (request==="list") {
        entries=data
        if (tab===1) {
          if (item) {
            const updated=data.find(r => r.name===item.name)
            item=updated || null
          }
          const nextPath=AppGroups.validPath(entries, appPath)
          if (nextPath.length!==appPath.length) {
            appPath=nextPath
            appPathHistory=appPathHistory.slice(0, nextPath.length)
          }
          const focusKey=pendingAppFocusKey
          pendingAppFocusKey=""
          Qt.callLater(() => restoreAppSelection(focusKey))
        }
      }
      else if (request==="show") {
        actionFocus=0
        if (typeof data==="string") detail=data || t("noDiff")
        else if (Array.isArray(data)) detail=data.map(r => r.id ? date(r.time)+"  "+r.name :
          [r.kind,r.name,r.value].filter(Boolean).join("  ")+(r.diff?"\n"+r.diff:"")).join("\n\n") || t("noDiff")
        else if (data.findings) detail=data.findings.join("\n") || t("healthy")
        else detail=JSON.stringify(data,null,2)
      } else {
        if (tab===1 && item) pendingAppFocusKey = AppGroups.rowKey(item)
        composing=false; item=null; selected=[]; actionFocus=-1
        const stepUp=stepUpAfterAction
        stepUpAfterAction=false
        if (data?.push_error) {
          problem=t("pushFailed").arg(data.id.slice(0,10))+"\n\n"+data.push_error
          host.refresh()
        } else if (data?.track_icon) {
          pending={args:["add","--",data.track_icon],description:t("stageIcon").arg(data.track_icon)}
          actionFocus=0
        } else if (stepUp && folder) {
          host.refresh()
          Qt.callLater(page.parentFolder)
        } else Qt.callLater(page.refresh)
      }
    } catch(e) {
      if (composing) review.error=t("failed")
      else problem=t("failed")
    }
  }
  function terminal(args) {
    Quickshell.execDetached(["xdg-terminal-exec","-e",host.executable,"--terminal"].concat(args))
    host.close()
  }
  function back() {
    if (helpOpen) { toggleHelp(); return }
    if (composing && busy) return
    if (modal) { pending=null; composing=false }
    else if (detail || problem) { detail=""; problem="" }
    else if (item) item=null
    else if (tab===3 && settings.group) settings.show("")
    else if (searching) {
      const key=tab===1 ? preSearchAppKey : ""
      preSearchAppKey=""
      hadAppQuery=false
      searching=false; search.text=""; search.pasteError=""
      if (tab===1 && key) Qt.callLater(() => restoreAppSelection(key))
    }
    else if (selected.length) selected=[]
    else if (tab===0 && sub>=1 && folder) parentFolder()
    else if (tab===1 && appPath.length) parentAppFolder()
    else host.close()
    actionFocus=-1
    forceActiveFocus()
  }
  function openRow(r) {
    if (!r || !browsing) return
    forceActiveFocus()
    if (tab===3) { settings.activate(r); return }
    if (r.key==="setup") { terminal(["setup"]); return }
    if (tab===0 && sub>=1 && r.folder && !r.protected) { openFolder(r.name); return }
    if (tab===1 && r.folder) { openAppFolder(r.path); return }
    item=r
    scope=tab===1 && r.preference_scope && scopes.includes(r.preference_scope) ? r.preference_scope : "shared"
    actionFocus=actions.length>1 && actions[1]!=="remove" && actions[1]!=="forget" ? 1 : 0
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
    if (a==="previous" || a==="next") { loadPage(offset+(a==="next"?250:-250)); return }
    if (a==="commit") {
      composing=true
      const matches = sub===0 && query && !selected.length ? filterRows(s.files) : s.files
      review.begin(s.files,selected,matches)
      return
    }
    if (a==="confirm" || a==="publish" || a==="acknowledgePush") {
      if (composing) {
        if (!review.canSave) return
        if (a==="publish") {
          previewContext = { subject: review.subject, picked: review.picked }
          ask("preview", ["checkpoint-push","--dry-run","--",review.subject].concat(review.picked))
        } else {
          previewContext = { subject: review.subject, picked: review.picked, autoConfirm: true }
          ask("preview", ["checkpoint-files","--dry-run","--",review.subject].concat(review.picked))
        }
      } else if (pending) {
        if (pending.terminal) { terminal(pending.args); return }
        if (pending.requiresVisibilityAck && a !== "acknowledgePush") return
        const args = a === "acknowledgePush" && pending.ackArgs ? pending.ackArgs : pending.args
        stepUpAfterAction=!!pending.stepUp
        pending=null; actionFocus=-1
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
    let args=[a,"--"].concat(item?[item.name]:selected)
    if (["keep","exclude","forget"].includes(a))
      args=["apps","remember",item.name,a==="keep"?"install":a==="exclude"?"remove":"forget",scope]
    if (["stage","unstage","add"].includes(a)) { ask("done",args); return }
    const description=a==="untrack-ignore" ? t("help.untrack-ignore")+"\n\n"+args.slice(2).join("\n") :
                      args.join(" ")+(item?.custom ? "\n\n"+item.description : "")
    if (["discard","untrack","untrack-ignore","ignore","unignore"].includes(a)) {
      previewContext={description}
      ask("preview",[a,"--dry-run","--"].concat(args.slice(2)))
      return
    }
    pending={args:["--yes"].concat(args),description}
    actionFocus=0
  }
  Keys.onPressed: function(event) {
    const k=Util.readingKey(event)
    const dx=k===Qt.Key_Left?-1:k===Qt.Key_Right?1:0
    const dy=k===Qt.Key_Up?-1:k===Qt.Key_Down?1:0
    const ctrl=!!(event.modifiers & Qt.ControlModifier)
    event.accepted=true
    if (k===Qt.Key_Escape) { back(); return }
    if (k===Qt.Key_Question && !search.activeFocus && !review.entering) { toggleHelp(); return }
    if (helpOpen) { help.scroll(dy || (k===Qt.Key_PageDown?6:k===Qt.Key_PageUp?-6:0)); return }
    if (event.isAutoRepeat && !dy && !dx) return
    if (composing && ctrl && [Qt.Key_Return,Qt.Key_Enter].includes(k)) {
      action(event.modifiers & Qt.ShiftModifier ? "publish" : "confirm")
      return
    }
    if (browsing && tab===0 && ready && !search.activeFocus && !busy) {
      if (sub===0 && event.modifiers===Qt.NoModifier && (k===Qt.Key_C || k===Qt.Key_G)) {
        action("commit")
        if (k===Qt.Key_G) review.generate()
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
      else if (composing) review.toggle(review.changes[review.currentIndex])
      else if (!browsing) back()
      else openRow(list.current)
    } else if (composing) review.handle(k,dy,ctrl)
    else if (!browsing) details.move(dy)
    else if (dx && !search.activeFocus) switchTab(tab+dx)
    else if (dy) { actionFocus=-1; list.move(dy) }
    else if (k===Qt.Key_R && !search.activeFocus) refresh()
    else if (k===Qt.Key_Backspace && (browsingFolder || browsingAppFolder) && !search.activeFocus) {
      if (browsingFolder) parentFolder(); else parentAppFolder()
    }
    else if (k===Qt.Key_Space && !search.activeFocus) select(list.current)
    else if (k===Qt.Key_D && tab===0 && list.current?.name && !search.activeFocus) ask("show",["diff","--",list.current.name])
    else if (k===Qt.Key_Slash && tab!==3 && !search.activeFocus) beginSearch()
    else if (search.activeFocus) event.accepted=false
  }
  function beginSearch() {
    if (tab===1 && !query) preSearchAppKey=AppGroups.rowKey(list.current)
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
  Process {
    id: worker
    stdout: StdioCollector { onStreamFinished: page.receive(text) }
    onExited: {
      page.host.fetching=false
      if (page.queued) {
        const next=page.queued
        page.queued=null
        Qt.callLater(()=>page.ask(next[0],next[1]))
      }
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
        if (page.tab===1) {
          const hasQuery=!!text.trim()
          if (hasQuery && !page.preSearchAppKey)
            page.preSearchAppKey=AppGroups.rowKey(page.list.current)
          if (hasQuery) page.list.currentIndex=0
        } else if (page.list) {
          page.list.currentIndex=0
        }
        if (page.paged) { page.entries=[]; page.more=false; page.offset=0; searchDelay.restart() }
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
            page.paged && (page.more || page.offset) ? page.t("pageNumber").arg(Commons.I18n.formatNumber(1+page.offset/250)) :
            page.s.error || (page.s.checked ? page.t("checkTime").arg(page.date(page.s.checked)) : page.t("unknown"))
      tip: truncated ? text : ""
      opacity: page.searching && search.pasteError ? 1.0 : 0.72
      font.pixelSize: Style.font.bodySmall
    }
    StackLayout {
      visible: page.browsing
      Layout.fillWidth: true
      Layout.fillHeight: true
      currentIndex: page.tab
      FilesView { id: files; panel: page }
      AppsView { id: apps; panel: page }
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
    Label {
      visible: !page.composing && (page.modal || !!page.item)
      Layout.fillWidth: true
      font.bold: true
      text: page.pending ? page.t("danger") : page.item ? page.displayName(page.item) || page.t(page.item.key) : ""
    }
    Flickable {
      id: details
      visible: !page.browsing && !page.composing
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
        readonly property bool appDetail: page.tab===1 && !!page.item && !page.modal && !page.problem && !page.detail
        readonly property var appMeta: appDetail ? apps.metadataRows(page.item) : []
        onAppDetailChanged: details.contentY=0
        GridLayout {
          width: parent.width
          visible: detailColumn.appDetail && detailColumn.appMeta.length > 0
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
          visible: detailColumn.appDetail && !!text
          wrapMode: Text.Wrap
          elide: Text.ElideNone
          color: page.warning
          text: detailColumn.appDetail ? apps.driftLine(page.item) : ""
        }
        Label {
          id: body
          width: parent.width
          visible: !!text
          wrapMode: Text.Wrap
          elide: Text.ElideNone
          text: {
            const r=page.item
            if (page.problem || page.detail) return page.problem || page.detail
            if (page.pending) return page.pending.description
            if (!r) return ""
            if (r.id) return page.date(r.time)+"\n"+r.id
            if (page.tab===1) return apps.description(r)
            return r.rule || r.note || r.code || ""
          }
          onTextChanged: details.contentY=0
        }
      }
    }
    Label {
      id: detailFooter
      Layout.fillWidth: true
      visible: page.tab===1 && !!page.item && !page.modal && !page.problem && !page.detail && !!text
      wrapMode: Text.Wrap
      elide: Text.ElideNone
      opacity: 0.6
      text: page.tab===1 && page.item && !page.modal && !page.problem && !page.detail ? apps.footer(page.item) : ""
    }
    RowLayout {
      id: scopeRow
      visible: page.tab===1 && !!page.item && !page.modal && !page.problem && !page.detail && (!page.item.protected || !!page.item.desired || page.listOf(page.item.preference_scopes).length>0)
      Label { text: page.t("scope") + ":" }
      Repeater {
        model: page.scopes
        ActionButton {
          required property string modelData
          label: page.scopeLabel(modelData)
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
          readonly property bool showDivider: page.tab===1 && !!page.item && !page.modal && !page.detail && !page.problem
            && index>0
            && ["install","remove","repair"].includes(page.actions[index-1])
            && ["keep","exclude","forget"].includes(modelData)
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
            icon: page.actionIcons[parent.modelData] || ""
            chosen: page.actionFocus===parent.index
            enabled: parent.modelData==="back" || (!page.busy && (!page.composing || parent.modelData==="cancel" || review.canSave))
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
              page.composing ? page.t("reviewKeys") : filterRow.visible ? page.t("filterHint") : page.t("hint")
      }
      Label {
        opacity:0.72; font.pixelSize:Style.font.caption
        text: page.focusedAction ? page.t("actionKeys") : page.composing ? page.t("reviewCancel") : page.t("keys")
      }
    }
  }
}

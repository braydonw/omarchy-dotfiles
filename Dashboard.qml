import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui as Ui

Item {
  id: page
  required property var host
  required property var strings
  readonly property color ink: Commons.Color.popups.text
  readonly property color accent: Commons.Color.accent
  readonly property color selectedFill: Style.selectedFillFor(ink, accent)
  readonly property var s: host.summary
  readonly property var tabs: ["overview","files","apps","profiles","history","settings"]
  readonly property var filters: tab === 1 ? ["changed","tracked","untracked","ignored"]
                                          : tab === 2 ? ["defaults","catalog","user","all"] : []
  readonly property bool filtersVisible: filters.length>0 && !item && !detail && !problem && !modal
  readonly property var indicators: Object.keys(host.glyphs)
  readonly property var actionIcons: ({
    check:"\u{F0957}", pull:"\u{F0B7D}", push:"\u{F0B7E}", sync:"\u{F12D6}",
    commit:"\u{F0818}", staged:"\u{F18EB}", compare:"\u{F1492}", restore:"\u{F006F}",
    back:Commons.I18n.rightToLeft ? "\u{F0054}" : "\u{F004D}",
    edit:"\u{F0CB6}", diff:"\u{F08AA}", history:"\u{F02DA}",
    browse:"\u{F0DCF}", stage:"\u{F0412}", unstage:"\u{F0410}", discard:"\u{F103C}",
    add:"\u{F0EED}", untrack:"\u{F1AA2}", ignore:"\u{F06D1}", unignore:"\u{F06D0}",
    create:"\u{F11DA}", install:"\u{F01DA}", remove:"\u{F0A7A}", repair:"\u{F0BE0}",
    keep:"\u{F0931}", exclude:"\u{F073A}", forget:"\u{F0930}",
    plan:"\u{F06D0}", apply:"\u{F08A8}", capture:"\u{F0D5D}", migrate:"\u{F00FB}",
    use:"\u{F04CB}", setup:"\u{F14DF}", cancel:"\u{F0156}", confirm:"\u{F012C}"
  })
  property int tab: 0
  property int sub: 0
  property var entries: []
  property var selected: []
  property var item: null
  property string folder: ""
  property string detail: ""
  property string problem: ""
  property var pending: null
  property bool composing: false
  property bool stagedOnly: false
  property string scope: "shared"
  property bool searching: false
  property int actionFocus: -1
  readonly property bool modal: !!pending || composing
  readonly property var rows: {
    if (tab === 0) {
      if (!s.ready || !s.configured) return [{label:"setup", key:"setup", note:t("setupHint")}]
      let files = s.files || []
      const drift = s.drift?.length ? [{label:"plan",key:"plan",note:s.drift.join(", ")}] : []
      return drift.concat(files,entries.slice(0,4))
    }
    if (tab === 3) return (info.profiles || []).map(p => ({name:p, note:p===s.profile?t("active"):""}))
    if (tab === 5) return [
      {label:"shared",key:"shared",note:"config.toml"},
      {label:"local",key:"local",note:"local.toml"},
      {label:"checks",key:"checks",note:info.checks==="off"?t("off"):info.checks},
      {label:"icons",key:"icons",note:host.glyphs[host.indicator]},
      {label:"doctor",key:"doctor",note:info.repo},
      {label:"audit",key:"audit"},{label:"plan",key:"plan"},
      {label:"openSetup",key:"setup"}
    ]
    if (!searching || !search.text) return entries
    let q = search.text.toLowerCase()
    return entries.filter(r => [r.name,r.category,r.source,r.rule,r.desired,r.change,
      appType(r),preference(r),r.desired?t("configured"):"",r.custom?t("custom"):""].join(" ").toLowerCase().includes(q))
  }
  property var info: ({})
  property string request: ""
  property var queued: null
  readonly property var actions: {
    if (modal) return ["cancel","confirm"]
    if (detail || problem) return ["back"]
    if (item) {
      let a = ["back"]
      if (item.id) return a.concat(["compare","restore"])
      if (tab===2) {
        if (!item.protected && item.custom && item.change) a.push("repair")
        else if (!item.protected && (!item.installed || item.package || item.default || item.custom)) a.push(item.installed?"remove":"install")
        if (!item.protected) a.push("keep","exclude")
        if (item.desired) a.push("forget")
        return a
      }
      if (tab===3) return a.concat(["edit","use","capture"])
      if (item.key==="checks") return a.concat(["off","30m","1h","4h"])
      if (item.key==="icons") return a
      if (item.name.endsWith("/")) return item.code==="untracked" ? a.concat(["browse"]) : a
      if (item.code==="untracked") return a.concat(["edit","add","ignore"])
      if (item.code==="ignored") return a.concat(["unignore"])
      if (item.code==="tracked") return a.concat(["edit","history","untrack"])
      return a.concat(["diff","edit",item.code[0]!==" "?"unstage":"stage","discard"])
    }
    if (tab===0) return s.ready && s.configured ? ["check","pull","push","commit","sync"] : ["setup"]
    if (tab===1) {
      if (selected.length) return sub===0 ? ["stage","unstage"] : sub===1?["untrack"]:sub===2?["add","ignore"]:["unignore"]
      return folder ? ["back"] : ["commit","staged"]
    }
    if (tab===2) return ["plan","apply","create"]
    if (tab===3) return info.split ? ["plan","apply","capture"] : ["plan","apply","migrate"]
    if (tab===4) return ["commit","staged"]
    return ["apply"]
  }
  readonly property string focusedAction: actions[actionFocus] || ""
  function t(k) { return strings.t(k) }
  function fileHint(code) {
    if (!code || code.length!==2) return ""
    if (code.includes("U") || code==="AA" || code==="DD") return t("tip.conflict")
    return code.split("").map((c,i) => {
      if (!"MADRCT".includes(c)) return ""
      return t(i ? "tip.unstaged" : "tip.stagedFile").arg(t("file."+c))
    }).filter(Boolean).join("\n")
  }
  function tipText(value) {
    return String(value || "").replace(/</g,"‹").replace(/>/g,"›").replace(/[\x00-\x09\x0b-\x1f\x7f]/g," ").slice(0,360)
  }
  function appType(r) { return r.app_type ? t("app."+r.app_type) : "" }
  function preference(r) { return r.desired==="install" ? t("keep") : r.desired==="remove" ? t("exclude") : "" }
  function appCategory(r) { return r.category==="Launcher" ? "" : r.category || "" }
  function displayName(r) { return r.label ? t(r.label) : String(r.name || "").replace(/^launcher:/,"") }
  function count(k,n) {return strings.tn(k,n).arg(Commons.I18n.formatNumber(n))}
  function date(sec) {return new Date(sec*1000).toLocaleString(Qt.locale(Commons.I18n.formatLocale),"MMM d  HH:mm")}
  function resetPanel() { switchTab(0) }
  function switchTab(n, filter) {
    tab = (n + tabs.length) % tabs.length
    sub = filter || 0
    folder = ""; detail = ""; problem = ""; item = null; pending = null
    selected = []; searching = false; composing = false; actionFocus = -1
    search.text = ""; entries = []
    page.forceActiveFocus()
    refresh()
  }
  function refresh() {
    host.refresh()
    if (tab===1) ask("list",["files",filters[sub]].concat(folder?[folder]:[]))
    else if (tab===2) ask("list",["apps",filters[sub]])
    else if (tab===3 || tab===5) ask("info",["info"])
    else if (s.ready) ask("list",["history"])
    list.currentIndex=0
  }
  function ask(kind,args) {
    if (worker.running) { queued=[kind,args]; return }
    request=kind
    problem=""
    host.fetching = args[0]==="fetch"
    worker.command=[host.executable,"--json"].concat(args)
    worker.running=true
  }
  function receive(raw) {
    if (queued) return
    try {
      const data=JSON.parse(raw)
      if (data && data.failure) {problem=data.failure;return}
      if (request==="done" && data?.track_icon) {
        item=null;actionFocus=0
        pending={args:["add","--",data.track_icon],description:t("stageIcon").arg(data.track_icon)}
        return
      }
      if (request==="info") info=data
      else if (request==="list") entries=data
      else if (request==="show") {
        if (typeof data==="string") detail = data || t("noDiff")
        else if (Array.isArray(data)) detail=data.map(r => r.id ? page.date(r.time)+"  "+r.name :
          [r.kind,r.name,r.value].filter(Boolean).join("  ")+(r.diff?"\n"+r.diff:"")).join("\n\n") || t("noDiff")
        else if (data.findings) detail=data.findings.join("\n") || t("healthy")
        else detail=JSON.stringify(data,null,2)
      }
      else {
        item=null; selected=[]; actionFocus=-1
        Qt.callLater(page.refresh)
      }
    } catch(e) {problem=t("failed")}
  }
  function terminal(args) {
    Quickshell.execDetached(["xdg-terminal-exec","-e",host.executable,"--terminal"].concat(args))
    host.close()
  }
  function back() {
    if (modal) {pending=null;composing=false;refresh()}
    else if (detail || problem) {detail="";problem=""}
    else if (item) item=null
    else if (searching) {searching=false;search.text=""}
    else if (selected.length) selected=[]
    else if (folder) {folder="";refresh()}
    else host.close()
    actionFocus=-1
    page.forceActiveFocus()
  }
  function openRow(r) {
    if (!r || modal) return
    if (r.key && r.key!=="checks" && r.key!=="icons") {
      if (r.key==="setup") terminal(["setup"])
      else if (r.key==="shared" || r.key==="local") ask("done",["edit",r.key])
      else ask("show",[r.key])
      return
    }
    item=r; scope="shared"; actionFocus=actions.length>1 && actions[1]!=="remove"?1:0; page.forceActiveFocus()
  }
  function select(r) {
    if (!r || tab!==1 || r.name.endsWith("/")) return
    actionFocus=-1
    selected=selected.includes(r.name)?selected.filter(p=>p!==r.name):selected.concat([r.name])
  }
  function action(a) {
    if (a==="cancel" || a==="back") {back();return}
    if (a==="confirm") {
      const args=composing ? ["checkpoint"].concat(stagedOnly?["--staged"]:[]).concat(["--",message.text]) : pending.args
      composing=false;pending=null;actionFocus=-1;page.forceActiveFocus()
      ask("done",args)
      return
    }
    if (a==="commit" || a==="staged") {
      stagedOnly=a==="staged"
      composing=true;message.text="";actionFocus=1;Qt.callLater(()=>message.forceActiveFocus());return
    }
    if (a==="check") {ask("done",["fetch"]); return}
    if (a==="plan") {ask("show",["plan"]); return}
    if (["sync","push","pull","setup","apply","migrate"].includes(a)) {terminal([a]);return}
    if (a==="capture") {terminal(["capture",item?item.name:"shared"]);return}
    if (a==="use") {terminal(["profile","use",item.name]);return}
    if (a==="create") {terminal(["apps","create"]);return}
    if (a==="install" || a==="remove" || a==="repair") {terminal(["apps",a==="repair"?"install":a,item.name]);return}
    if (a==="restore") {terminal(["restore",item.id]);return}
    if (a==="compare") {ask("show",["compare",item.id]);return}
    if (a==="browse") {folder=item.name; item=null;actionFocus=-1;selected=[];entries=[];refresh();return}
    if (["diff","history","edit"].includes(a)) {
      ask(a==="edit"?"done":"show",[a,"--",item.name]);return
    }
    let args=[a,"--"].concat(item?[item.name]:selected)
    if (["keep","exclude","forget"].includes(a))
      args=["apps","remember",item.name,a==="keep"?"install":a==="exclude"?"remove":"forget",scope]
    if (item && item.key==="checks") args=["settings","checks",a]
    if (["stage","unstage","add"].includes(a)) {ask("done",args);return}
    pending={args:["--yes"].concat(args),description:args.join(" ")+(item?.custom ? "\n\n"+item.description : "")};actionFocus=0
  }
  Keys.onPressed: function(event) {
    const k=Util.readingKey(event)
    const dx=k===Qt.Key_Left?-1:k===Qt.Key_Right?1:0
    const dy=k===Qt.Key_Up?-1:k===Qt.Key_Down?1:0
    event.accepted=true
    if (k===Qt.Key_Escape) back()
    else if (filtersVisible && !search.activeFocus && k>=Qt.Key_1 && k<Qt.Key_1+filters.length)
      switchTab(tab,k-Qt.Key_1)
    else if (filtersVisible && dx && (event.modifiers & Qt.ControlModifier))
      switchTab(tab,(sub+dx+filters.length)%filters.length)
    else if (k===Qt.Key_Tab || k===Qt.Key_Backtab || (dx && (modal || item || actionFocus>=0))) {
      const d=dx || (k===Qt.Key_Backtab || (event.modifiers & Qt.ShiftModifier) ? -1 : 1)
      if (search.activeFocus) page.forceActiveFocus()
      actionFocus=focusedAction ? (actionFocus+d+actions.length)%actions.length : d<0 ? actions.length-1 : 0
    } else if (k===Qt.Key_Return || k===Qt.Key_Enter) {
      if (modal || item || actionFocus>=0 || detail || problem) action(focusedAction || "back")
      else openRow(rows[list.currentIndex])
    } else if (problem || detail) {
      scroll.contentY=Math.max(0,Math.min(scroll.contentHeight-scroll.height,scroll.contentY+dy*Style.space(42)))
    } else if (modal || item) return
    else if (dx) switchTab(tab+dx)
    else if (dy) {
      actionFocus=-1
      list.currentIndex=Math.max(0,Math.min(rows.length-1,list.currentIndex+dy))
    } else if (k===Qt.Key_R) refresh()
    else if (k===Qt.Key_Space) select(rows[list.currentIndex])
    else if (k===Qt.Key_D && rows[list.currentIndex] && tab<2 && !rows[list.currentIndex].id && rows[list.currentIndex].name)
      ask("show",["diff","--",rows[list.currentIndex].name])
    else if (k===Qt.Key_Slash && [1,2,4].includes(tab)) {searching=true;search.forceActiveFocus()}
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
  component Hint: Ui.PanelToolTip {
    property string message: ""
    property bool hot: false
    visible: hot && !!message && page.visible
    implicitWidth: Math.min(implicitContentWidth + leftPadding + rightPadding, Style.space(320))
    text: page.tipText(message)
  }
  component Label: Text {
    textFormat: Text.PlainText
    color: page.ink
    font.family: Style.font.family
    font.pixelSize: Style.font.body
    elide: Text.ElideRight
    verticalAlignment: Text.AlignVCenter
  }
  component TipLabel: Label {
    id: labelText
    required property string tip
    HoverHandler { id: labelHover; enabled: !!labelText.tip; blocking: false }
    Hint { message: labelText.tip; hot: labelText.visible && labelHover.hovered }
  }
  component Chip: Rectangle {
    id: chip
    property string label
    property string icon: ""
    property string tip: ""
    property string shortcut: ""
    property bool chosen: false
    signal clicked()
    implicitHeight: Style.space(29)
    implicitWidth: icon ? Style.space(34) : chipText.implicitWidth+Style.space(18)
    Accessible.role: Accessible.Button
    Accessible.name: label
    Accessible.onPressAction: clicked()
    color: chosen || area.containsMouse ? page.selectedFill : "transparent"
    radius: Style.cornerRadius
    Row {
      id: chipText
      anchors.centerIn: parent
      spacing: Style.space(6)
      Label {
        visible: !!text
        text: chipText.parent.shortcut
        opacity: 0.65
        font.pixelSize: Style.font.bodySmall
        anchors.baseline: caption.baseline
      }
      Label {
        id: caption
        text: chip.icon || chip.label
        font.pixelSize: chip.icon ? Style.font.icon : Style.font.body
        font.bold: chipText.parent.chosen
        color: chipText.parent.chosen ? page.accent : page.ink
      }
    }
    MouseArea {
      id: area; anchors.fill: parent; hoverEnabled: true
      cursorShape: Qt.PointingHandCursor
      onClicked: parent.clicked()
    }
    Hint { message: chip.tip || (chip.icon ? chip.label : ""); hot: chip.visible && area.containsMouse }
  }
  component Field: TextInput {
    Layout.fillWidth: true
    Layout.preferredHeight: Style.space(32)
    property string hint
    color: page.ink
    font.family: Style.font.family
    font.pixelSize: Style.font.body
    verticalAlignment: TextInput.AlignVCenter
    clip: true
    maximumLength: 200
    Label { anchors.verticalCenter: parent.verticalCenter; visible: !parent.text; text: parent.hint; opacity: 0.55 }
    Keys.onEscapePressed: event => {event.accepted=true;page.back()}
  }
  ColumnLayout {
    anchors.fill: parent
    spacing: Style.space(7)
    RowLayout {
      Layout.fillWidth: true
      spacing: Style.space(13)
      Label { text: page.t("title"); font.pixelSize: Style.font.title; font.bold: true }
      Rectangle {
        visible: !!page.s.branch || !!page.s.profile
        implicitWidth: 1
        implicitHeight: Style.space(15)
        color: page.ink
        opacity: 0.25
      }
      RowLayout {
        visible: !!page.s.branch
        spacing: Style.space(6)
        Label { text: "󰘬"; color: page.accent; font.pixelSize: Style.font.title }
        Label { text: page.s.branch || ""; Layout.maximumWidth: page.width*0.20 }
        HoverHandler { id: branchHover }
        Hint { hot: branchHover.hovered; message: page.t("tip.branch").arg(page.s.branch || "").arg(page.s.upstream || page.t("tip.noUpstream")) }
      }
      RowLayout {
        visible: !!page.s.profile
        spacing: Style.space(6)
        Label {
          text: page.s.profile==="desktop" ? "󰍹" : page.s.profile==="laptop" ? "󰌢" : "󰀓"
          color: page.accent
          font.pixelSize: Style.font.title
        }
        Label { text: page.s.profile || ""; Layout.maximumWidth: page.width*0.20 }
        HoverHandler { id: profileHover }
        Hint { hot: profileHover.hovered; message: page.t("tip.profile").arg(page.s.profile || "") }
      }
      Item { Layout.fillWidth: true }
      RowLayout {
        visible: !!page.s.ready
        spacing: Style.space(9)
        TipLabel {
          color: page.accent
          text: page.count("changes",page.s.files.length)
          tip: page.t("tip.changes")
        }
        TipLabel {
          color: page.accent
          text: "↑"+Commons.I18n.formatNumber(page.s.ahead || 0)
          tip: page.count("tip.ahead",page.s.ahead || 0)
        }
        TipLabel {
          color: page.accent
          text: "↓"+Commons.I18n.formatNumber(page.s.behind || 0)
          tip: page.count("tip.behind",page.s.behind || 0)
        }
      }
      Chip { icon: "󰑐"; label: page.t("tip.refresh"); onClicked: page.refresh() }
    }
    RowLayout {
      Layout.fillWidth: true
      spacing: 0
      Repeater {
        model: page.tabs
        Chip {
          required property string modelData
          required property int index
          Layout.fillWidth: true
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
      visible: page.filtersVisible
      Layout.fillWidth: true
      Repeater {
        model: page.filters
        Chip {
          required property string modelData
          required property int index
          label: page.t(modelData)
          shortcut: Commons.I18n.formatNumber(index+1)
          tip: page.t("tip."+modelData)
          chosen: index===page.sub
          onClicked: page.switchTab(page.tab,index)
        }
      }
      Item {Layout.fillWidth: true}
      Chip {icon:"󰍉"; label:page.t("tip.search"); onClicked:{page.searching=true;search.forceActiveFocus()}}
    }
    Field {
      id: search
      visible: page.searching && !page.item
      hint: page.t("search")
      onActiveFocusChanged: if (activeFocus) page.actionFocus=-1
      onTextChanged: list.currentIndex=0
      Keys.onReturnPressed: event => {event.accepted=true;page.forceActiveFocus()}
      Keys.onDownPressed: event => {event.accepted=true;page.forceActiveFocus()}
    }
    Label {
      Layout.fillWidth:true
      visible: !!text && !page.item && !page.modal && !page.detail && !page.problem
      text: page.selected.length ? page.count("selected",page.selected.length) : page.folder ||
            (page.tab===0 ? page.s.error || (page.s.checked ? page.t("checkTime").arg(page.date(page.s.checked)) : page.t("unknown")) : "")
      font.pixelSize: Style.font.bodySmall
      opacity: 0.72
    }
    ListView {
      id: list
      Layout.fillWidth:true
      Layout.fillHeight:true
      visible: !page.item && !page.modal && !page.detail && !page.problem
      clip: true
      model: page.rows
      boundsBehavior: Flickable.StopAtBounds
      currentIndex: 0
      highlightMoveDuration: Style.duration(80)
      onCountChanged: if (count && currentIndex<0) currentIndex=0
      delegate: Column {
        id: cell
        required property int index
        required property var modelData
        readonly property var r: modelData
        readonly property bool chosen: page.selected.includes(r.name)
        readonly property bool app: page.tab===2
        readonly property bool canInstall: app && r.installed===false && !r.protected
        width: list.width
        Label {
          visible: page.tab===0 && page.s.ready===true && (cell.index===0 || cell.index===(page.s.files.length+(page.s.drift?.length ? 1:0)))
          height: Style.space(27)
          font.bold:true
          color: page.accent
          text: cell.r.id ? page.t("recent") : page.t("pending")
        }
        Rectangle {
          width: parent.width
          height: Style.space(cell.app ? 34 : 32)
          radius: Style.cornerRadius
          color: hit.containsMouse || cell.chosen || (list.currentIndex===cell.index && page.actionFocus<0) ? page.selectedFill : "transparent"
          // Keep the row click target below the labels so their hover handlers receive events.
          MouseArea {
            id: hit
            anchors.fill: parent
            anchors.rightMargin: cell.canInstall ? appStatus.width+Style.space(5) : 0
            hoverEnabled:true
            cursorShape:Qt.PointingHandCursor
            onClicked: mouse => {
              list.currentIndex=cell.index
              if (mouse.modifiers & Qt.ControlModifier) page.select(cell.r)
              else page.openRow(cell.r)
            }
          }
          RowLayout {
            anchors.fill: parent
            anchors.leftMargin: Style.space(cell.app ? 10 : 5)
            anchors.rightMargin: Style.space(5)
            spacing: Style.space(9)
            TipLabel {
              visible: !cell.app
              Layout.preferredWidth: Style.space(22)
              color: page.accent
              font.bold: true
              text: cell.chosen ? "✓" : cell.r.id ? "󰜘" : cell.r.code && cell.r.code.length<=2 ? cell.r.code.trim() :
                    cell.r.name?.endsWith("/") ? "▸" : "·"
              tip: cell.chosen ? page.t("tip.selected") : cell.r.id ? String(cell.r.id).slice(0,10) : page.fileHint(cell.r.code)
            }
            TipLabel {
              Layout.fillWidth: true
              text: page.displayName(cell.r)
              tip: truncated ? text : ""
              opacity: cell.r.installed===false ? 0.48 : 1
              elide: page.tab===1 ? Text.ElideMiddle : Text.ElideRight
            }
            TipLabel {
              visible: !cell.app
              Layout.maximumWidth: list.width*0.4
              font.pixelSize: Style.font.bodySmall
              opacity: 0.72
              text: cell.r.id ? page.date(cell.r.time) : cell.r.note || ""
              tip: truncated ? text : ""
            }
            Label {
              visible: cell.app && cell.r.source==="AUR"
              font.pixelSize: Style.font.bodySmall
              text: "AUR"
              color: page.accent
            }
            RowLayout {
              visible: cell.app && !!cell.r.desired
              spacing: Style.space(5)
              TipLabel {
                text: "󰐃"
                tip: page.preference(cell.r)
                font.pixelSize: Style.font.subtitle
                color: page.accent
              }
              TipLabel {
                Layout.preferredWidth: Style.space(98)
                text: page.preference(cell.r)
                tip: cell.r.desired ? page.t(cell.r.desired==="install"?"tip.keep":"tip.exclude") : ""
                font.pixelSize: Style.font.bodySmall
              }
            }
            Label {
              visible: cell.app
              Layout.preferredWidth: Style.space(page.sub===1 ? 78 : 61)
              horizontalAlignment: Text.AlignRight
              font.pixelSize: Style.font.bodySmall
              opacity: 0.75
              text: page.sub===1 && page.appCategory(cell.r) ? page.appCategory(cell.r) : page.appType(cell.r)
            }
            Item {
              id: appStatus
              visible: cell.app
              implicitWidth: Style.space(34)
              implicitHeight: Style.space(28)
              TipLabel {
                id: installedLabel
                visible: cell.r.installed===true
                anchors.fill: parent
                horizontalAlignment: Text.AlignHCenter
                text: cell.r.change ? "󰀦" : "󰄬"
                tip: cell.r.change || [page.t("installed"),cell.r.version,cell.r.source].filter(Boolean).join(" · ")
                Accessible.name: tip
                color: page.accent
                font.pixelSize: Style.font.icon
              }
              Ui.PanelActionButton {
                id: installButton
                visible: cell.canInstall
                anchors.fill: parent
                iconText: page.actionIcons.install
                foreground: page.accent
                outlined: true
                tooltipText: page.tipText(page.t("tip.install").arg(page.displayName(cell.r)))
                Accessible.role: Accessible.Button
                Accessible.name: tooltipText
                Accessible.onPressAction: clicked()
                onClicked: page.terminal(["apps","install",cell.r.name])
              }
            }
          }
        }
      }
      Label {
        anchors.centerIn: parent
        visible: !list.count
        opacity: 0.65
        text: worker.running ? page.t("loading") : page.tab===0 || (page.tab===1 && page.sub===0) ? page.t("clean") : page.t("empty")
      }
    }
    Label {
      visible: page.modal || !!page.item
      Layout.fillWidth: true
      font.bold:true
      text: page.composing ? page.t(page.stagedOnly?"staged":"commit") : page.pending ? page.t("danger") :
        page.item ? page.displayName(page.item) || page.t(page.item.key) : ""
    }
    Field {
      id: message
      visible: page.composing
      hint: page.t("commitHint")
      Keys.onReturnPressed: event => {event.accepted=true;page.action(page.focusedAction || "confirm")}
    }
    RowLayout {
      visible: page.tab===2 && !!page.item && !page.modal && !page.problem && !page.item?.protected
      Label { text: page.t("scope") }
      Repeater {
        model: page.s.profile && page.s.profile!=="shared" ? ["shared",page.s.profile,"local"]:["shared","local"]
        Chip {
          required property string modelData
          label: modelData
          chosen: page.scope===modelData
          onClicked: page.scope=modelData
        }
      }
    }
    Flickable {
      id: scroll
      Layout.fillWidth: true
      Layout.fillHeight: true
      clip:true
      visible: !list.visible
      contentHeight: legend.visible ? legend.implicitHeight : body.implicitHeight
      boundsBehavior: Flickable.StopAtBounds
      Column {
        id: legend
        width: scroll.width
        visible: page.item?.key==="icons" && !page.problem
        Repeater {
          model: legend.visible ? page.indicators : []
          RowLayout {
            required property string modelData
            width: legend.width
            height: Style.space(32)
            spacing: Style.space(10)
            Label {
              Layout.preferredWidth: Style.space(24)
              horizontalAlignment: Text.AlignHCenter
              font.pixelSize: Style.font.title
              text: page.host.glyphs[parent.modelData]
              color: page.accent
            }
            Label { Layout.fillWidth: true; text: page.t("status."+parent.modelData) }
            Label { visible: page.host.indicator===parent.modelData; text: page.t("active"); color: page.accent }
          }
        }
      }
      Label {
        id: body
        visible: !legend.visible
        width: scroll.width
        wrapMode:Text.WrapAnywhere
        elide:Text.ElideNone
        text: {
          const r=page.item
          if (page.problem) return page.problem
          if (page.detail) return page.detail
          if (page.pending) return page.pending.description
          if (page.composing) return page.s.files.filter(f=>!page.stagedOnly||f.code[0]!==" ").map(f=>f.code+"  "+f.name).join("\n")
          if (!r || r.key==="icons") return ""
          if (r.id) return page.date(r.time)+"\n"+r.id
          if (r.key==="checks") return page.t("checks")+": "+page.info.checks
          if (page.tab===2) {
            const status=[page.t(r.installed?"installed":"absent"),r.version,page.appType(r),
                          r.default?page.t("bundled"):r.custom?page.t("custom"):r.source,page.appCategory(r)]
            return [status.filter(Boolean).join("  ·  "),
              r.desired?"󰐃  "+page.t("preference").arg(page.preference(r)):"",
              r.description,r.change,r.route.length?"omarchy install "+r.route.join(" "):""].filter(Boolean).join("\n\n")
          }
          return r.rule || r.note || r.code || ""
        }
        onTextChanged: scroll.contentY=0
      }
    }
    Rectangle { Layout.fillWidth:true; height:1; color:page.ink; opacity:0.15 }
    Flow {
      Layout.fillWidth:true
      spacing: Style.space(3)
      Repeater {
        model: page.actions
        Chip {
          required property string modelData
          required property int index
          label: page.t(modelData)
          icon: page.actionIcons[modelData] || ""
          chosen: page.actionFocus===index
          onClicked: page.action(modelData)
        }
      }
    }
    RowLayout {
      Layout.fillWidth:true
      Label {
        Layout.fillWidth:true; opacity:0.65; font.pixelSize: Style.font.caption
        text: page.focusedAction ? page.t(page.focusedAction) :
          worker.running ? page.t("loading") :
          page.filtersVisible ? page.t("filterHint") : page.t("hint")
      }
      Label {
        opacity:0.65; font.pixelSize:Style.font.caption
        text: page.focusedAction ? page.t("actionKeys") : page.tab===1 ? page.t("select") : page.t("keys")
      }
    }
  }
}

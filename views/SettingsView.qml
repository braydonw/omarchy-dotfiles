import QtQuick
import QtQuick.Layouts
import qs.Commons
import qs.Commons as Commons
import "../components"

EntryList {
  id: settings
  property string group: ""
  readonly property string active: panel.s.profile || "shared"
  readonly property var profiles: panel.info.profiles || [active]
  readonly property var intervals: ["off","30m","1h","4h"]
  readonly property var defaultApps: panel.info.defaults || []
  readonly property int unsavedDefaults: defaultApps.filter(r => ["changed","unsaved"].includes(r.state)).length
  readonly property string currentModel: panel.info.model || ""
  function intervalLabel() {
    const key=panel.info.checks || "30m"
    return intervals.includes(key) ? panel.t(key) : key
  }
  function label(name) {
    return ["desktop","laptop","shared"].includes(name) ? panel.t("profile."+name) : name
  }
  function show(key) {
    group = key
    currentIndex = Math.max(0,model.findIndex(r=>r.checked))
    positionViewAtBeginning()
    panel.actionFocus = -1
    panel.forceActiveFocus()
  }
  actions: group ? ["back"] : ["plan","apply"]
  model: {
    if (group === "profiles")
      return profiles.map(name => ({key:"use", name, title:label(name), checked:name===active}))
    if (group === "models")
      return Object.keys(panel.models).map(name => ({key:"chooseModel",name,title:panel.models[name],checked:name===currentModel}))
    if (group === "checks")
      return intervals.map(name=>({key:"interval",name,title:panel.t(name),checked:name===panel.info.sharedChecks}))
    if (group === "settingsFiles")
      return [{key:"edit",name:"shared",label:"shared",note:"config.toml"}].concat(
        profiles.filter(p => p !== "shared").map(name => ({key:"edit",name,
          title:panel.t("profileSettings").arg(label(name)),note:name+".toml"})),
        [{key:"edit",name:"local",label:"local",note:"local.toml"}])
    if (group === "defaultApps")
      return defaultApps.map(r => ({
        key:"default", name:r.name, title:panel.t("default."+r.name), row:r,
        note:r.state==="unset" ? panel.t("default.unset") :
             r.state==="unknown" ? panel.t("default.unknown") :
             r.state==="unsaved" ? panel.t("default.unsaved").arg(r.current) :
             r.state==="changed" ? panel.t("default.changed").arg(r.current).arg(r.saved) : r.current,
        tip:r.state==="saved" ? panel.t("default.tip.saved").arg(panel.scopePath(r.scope)) :
            r.state==="unsupported" ? panel.t("default.tip.unsupported").arg(r.current) : "",
        fixed:!["changed","unsaved"].includes(r.state)
      }))
    return [
      {key:"profiles", label:"machineProfile", section:"configuration", note:label(active)},
      {key:"settingsFiles",note:panel.t("settingsFilesNote")},
      {key:"defaultApps",note:!defaultApps.length ? "" : unsavedDefaults ?
        panel.strings.tn("defaultsUnsaved",unsavedDefaults).arg(Commons.I18n.formatNumber(unsavedDefaults)) :
        panel.t(defaultApps.some(r => r.state==="unknown") ? "default.unknown" :
          defaultApps.every(r => r.state==="saved") ? "defaultsSaved" : "defaultsNone")},
      {key:"models",section:"synchronization",note:panel.models[currentModel] ||
        (panel.info.defaultModel ? panel.t("defaultModel") : currentModel.replace(/^opencode\//,""))},
      {key:"checks",note:intervalLabel()},
      {key:"doctor",section:"maintenance"}, {key:"audit"}, {key:"openSetup"}
    ]
  }
  header: Column {
    width: settings.width
    visible: !!settings.group
    height: visible ? implicitHeight : 0
    spacing: Style.space(5)
    Label {
      font.bold: true
      color: settings.panel.accent
      text: settings.group ? settings.panel.t(settings.group === "profiles" ? "machineProfile" : settings.group) : ""
    }
    Label {
      visible: ["profiles","checks","models","defaultApps","settingsFiles"].includes(settings.group)
      width: parent.width
      wrapMode: Text.Wrap
      elide: Text.ElideNone
      text: settings.group==="checks" ?
            (settings.panel.info.checks!==settings.panel.info.sharedChecks ?
              settings.panel.t("help.checksOverride").arg(settings.intervalLabel()) :
              settings.panel.t("help.checks")) :
            settings.group==="models" ? settings.panel.t("help.models") :
            settings.group==="settingsFiles" ? settings.panel.t("help.settingsFiles") :
            settings.group==="defaultApps" ? settings.panel.t("help.defaultApps") :
            settings.active === "shared" ? settings.panel.t("sharedLayers") :
            settings.panel.t("layers").arg(settings.label(settings.active))
      opacity: 0.75
    }
    Item { width: 1; height: Style.space(4) }
  }
  delegate: EntryRow {
    id: row
    topPadding: heading && index > 0 ? Style.space(12) : 0
    headingHeight: 19
    rowHeight: 29
    heading: entry.section ? panel.t(entry.section) : ""
    onActivated: panel.openRow(entry)
    Label {
      visible: row.entry.checked !== undefined
      color: row.panel.accent
      text: row.entry.checked ? "●" : "○"
    }
    TipLabel {
      Layout.fillWidth: true
      tip: ["edit","use"].includes(row.entry.key) ? row.panel.scopePath(row.entry.name) : truncated ? text : ""
      text: row.entry.title || row.panel.t(row.entry.label || row.entry.key)
    }
    Label {
      visible: settings.group === "profiles" && ["desktop","laptop","shared"].includes(row.entry.name)
      text: visible ? row.panel.t("about."+row.entry.name) : ""
      font.pixelSize: Style.font.bodySmall
      opacity: 0.72
      Layout.maximumWidth: settings.width*0.52
    }
    TipLabel {
      Layout.maximumWidth: settings.width * 0.48
      text: row.entry.note || ""
      tip: row.entry.key==="edit" ? row.panel.scopePath(row.entry.name) : row.entry.tip || (truncated ? text : "")
      opacity: 0.7
    }
    Label { visible: row.entry.checked === undefined && !row.entry.fixed; text: Commons.I18n.rightToLeft ? "‹" : "›"; opacity: 0.65 }
  }
  function activate(r) {
    switch (r.key) {
    case "default":
      if (!r.fixed) panel.setPending({args:["defaults","save",r.name,"--expect-review",r.row.review_token],
        description:panel.t("saveDefault").arg(r.row.current).arg(r.title.toLowerCase())
          .arg(panel.scopePath(r.row.scope || "shared")),
        notes:r.row.saved ? [panel.t("useSavedDefault").arg(r.row.saved)] : []})
      break
    case "profiles": case "settingsFiles": case "checks": case "defaultApps": show(r.key); break
    case "edit": panel.ask("done",["edit",r.name]); break
    case "use":
      if (r.name === active) show("")
      else panel.setPending({terminal:true,args:["profile","use",r.name],
        description:panel.t("switchProfile").arg(label(r.name))})
      break
    case "openSetup": panel.terminal(["setup"]); break
    case "models": panel.ask("models",["models"]); break
    case "chooseModel": case "interval":
      if (!r.checked) panel.ask("done",["settings",r.key==="interval"?"checks":"model",r.name])
      show("")
      break
    default: panel.ask("show",[r.key])
    }
  }
}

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
  readonly property string currentModel: panel.info.model || ""
  function intervalLabel() {
    const key=panel.info.checks || "off"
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
      return intervals.map(name=>({key:"interval",name,title:panel.t(name),checked:name===panel.info.checks}))
    if (group === "capture" || group === "editProfile") {
      const names = group === "capture" ? profiles.concat(["local"]) : profiles.filter(p => p !== "shared")
      return names.map(name => ({key:group==="capture" ? "save" : "edit", name, title:name==="shared" ?
        panel.t("sharedScope") : name==="local" ? panel.t("localScope") : label(name)}))
    }
    if (group === "advanced") return [
      {key:panel.info.split ? "capture" : "migrate"}, {key:"editProfile"}, {key:"openSetup"}
    ]
    const result = [
      {key:"profiles", label:"machineProfile", section:"configuration", note:label(active)},
      {key:"edit", name:"shared", label:"shared", note:"config.toml"}
    ]
    if (active !== "shared")
      result.push({key:"edit",name:active,title:panel.t("profileSettings").arg(label(active)),note:active+".toml"})
    result.push(
      {key:"edit",name:"local",label:"local",note:"local.toml"},
      {key:"models",section:"checkpoints",note:panel.models[currentModel] ||
        (panel.info.defaultModel ? panel.t("defaultModel") : currentModel.replace(/^opencode\//,""))},
      {key:"checks",section:"synchronization",note:intervalLabel()},
      {key:"doctor",section:"maintenance"}, {key:"audit"}, {key:"advanced"}
    )
    return result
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
      visible: ["profiles","checks","models"].includes(settings.group)
      width: parent.width
      wrapMode: Text.Wrap
      elide: Text.ElideNone
      text: settings.group==="checks" || settings.group==="models" ? settings.panel.t("help."+settings.group) :
            settings.active === "shared" ? settings.panel.t("sharedLayers") :
            settings.panel.t("layers").arg(settings.label(settings.active))
      opacity: 0.75
    }
    Item { width: 1; height: Style.space(4) }
  }
  delegate: EntryRow {
    id: row
    headingHeight: 21
    rowHeight: settings.group ? 29 : 26
    heading: entry.section ? panel.t(entry.section) : ""
    onActivated: panel.openRow(entry)
    Label {
      visible: row.entry.checked !== undefined
      color: row.panel.accent
      text: row.entry.checked ? "●" : "○"
    }
    Label {
      Layout.fillWidth: true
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
      tip: truncated ? text : ""
      opacity: 0.7
    }
    Label { visible: row.entry.checked === undefined; text: Commons.I18n.rightToLeft ? "‹" : "›"; opacity: 0.65 }
  }
  function activate(r) {
    switch (r.key) {
    case "profiles": case "advanced": case "editProfile": case "capture": case "checks": show(r.key); break
    case "edit": panel.ask("done",["edit",r.name]); break
    case "save": panel.terminal(["capture",r.name]); break
    case "use":
      if (r.name === active) show("")
      else panel.pending = {terminal:true,args:["profile","use",r.name],
        description:panel.t("switchProfile").arg(label(r.name))}
      break
    case "openSetup": panel.terminal(["setup"]); break
    case "migrate": panel.terminal(["migrate"]); break
    case "models": panel.ask("models",["models"]); break
    case "chooseModel": case "interval":
      if (!r.checked) panel.ask("done",["settings",r.key==="interval"?"checks":"model",r.name])
      show("")
      break
    default: panel.ask("show",[r.key])
    }
  }
}

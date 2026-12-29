import QtQuick
import QtQuick.Layouts
import qs.Commons
import "../components"

ColumnLayout {
  id: help
  required property var panel
  readonly property var sections: ({
    files:[
      ["views","changed","tracked","untracked","ignored"],
      ["fileStatus","M","A","D","R","C","T","U"],
      ["folders","folderSolid","folderPartial"],
      ["actions","commit","publish","push","pull","check","stage","unstage","add","untrack","untrack-ignore","ignore","unignore"]
    ],
    apps:[
      ["views","user","defaults","catalog","all"],
      ["folders","folderApps","folderManaged"],
      ["installationStatus","installed","absent","drift","manualStatus"],
      ["appTypes","app.native","app.web","app.tui","app.cli","app.system","app.unknown"],
      ["sources","aur","omarchy","mise"],
      ["preferences","install","remove","keep","exclude","forget","scope"]
    ],
    history:[["checkpoints","commit"],["comparison","compare","restore"]],
    settings:[
      ["configuration","shared","machineProfile","local","plan","apply"],
      ["checkpoints","models"],["synchronization","checks"],
      ["maintenance","doctor","audit","editProfile","openSetup"]
    ]
  })
  readonly property var shortcuts: ({
    files:["parent","search","filters","select","selectAll","diff","commit","generate","message","save","publish","push"],
    apps:["parent","search","filters","scope"],history:["search"],settings:[]
  })
  readonly property var folderGlyphs: ({ folderSolid: "\u{F024B}", folderPartial: "\u{F0256}", folderApps: "\u{F024B}", folderManaged: "\u{F0403}" })
  readonly property var statusGlyphs: ({ installed: "\u{F012C}", drift: "\u{F0026}", manualStatus: "—" })
  function termLabel(k) {
    if (k.length===1) return k
    if (folderGlyphs[k]) return folderGlyphs[k] + "  " + panel.t(k)
    if (statusGlyphs[k]) return statusGlyphs[k] + "  " + panel.t(k)
    return panel.t(k)
  }
  function meaning(k) {
    if (k.length===1) return panel.t(k==="U" ? "tip.conflict" : "file."+k)
    if (["user","defaults","catalog","all","changed","tracked","untracked","ignored","keep","exclude"].includes(k))
      return panel.t("tip."+k)
    return panel.t("help."+k.replace(/^app\./,""))
  }
  function scroll(d) {
    body.contentY = Math.max(0,Math.min(body.contentHeight-body.height,body.contentY+d*Style.space(40)))
  }
  onVisibleChanged: if (visible) body.contentY = 0
  RowLayout {
    ActionButton { icon: help.panel.actionIcons.back; label: help.panel.t("back"); onClicked: help.panel.toggleHelp() }
    Label { text: help.panel.t("helpTitle").arg(help.panel.t(help.panel.tabName)); font.bold: true; font.pixelSize: Style.font.title }
  }
  Flickable {
    id: body
    Layout.fillWidth: true
    Layout.fillHeight: true
    contentHeight: column.implicitHeight
    clip: true
    boundsBehavior: Flickable.StopAtBounds
    Column {
      id: column
      width: body.width
      component Title: Label {
        property bool first: false
        topPadding: first ? 0 : Style.space(12)
        height: Style.space(31) + topPadding
        font.bold: true
        color: help.panel.accent
      }
      component Definition: RowLayout {
        required property string term
        required property string description
        width: column.width
        height: Math.max(Style.space(28),implicitHeight+Style.space(6))
        spacing: Style.space(12)
        Label {
          Layout.preferredWidth: column.width*0.32
          text: parent.term
          wrapMode: Text.Wrap
          elide: Text.ElideNone
        }
        Label {
          Layout.fillWidth: true
          text: parent.description
          wrapMode: Text.Wrap
          elide: Text.ElideNone
          opacity: 0.78
          font.pixelSize: Style.font.bodySmall
        }
      }
      Repeater {
        model: help.sections[help.panel.tabName] || []
        Column {
          id: section
          required property int index
          required property var modelData
          width: column.width
          Title {
            first: section.index === 0
            text: help.panel.t(section.modelData[0])
          }
          Repeater {
            model: section.modelData.slice(1)
            Definition {
              required property string modelData
              term: help.termLabel(modelData)
              description: help.meaning(modelData)
            }
          }
        }
      }
      Title { text: help.panel.t("shortcuts") }
      Repeater {
        model: ["navigate","actions"].concat(help.shortcuts[help.panel.tabName] || [],["refresh","back"])
        Definition {
          required property string modelData
          term: help.panel.t("key."+modelData)
          description: help.panel.t("shortcut."+modelData)
        }
      }
      Title { visible: help.panel.tabName==="files"; text: help.panel.t("icons") }
      Repeater {
        model: help.panel.tabName==="files" ? Object.keys(help.panel.host.glyphs) : []
        Definition {
          required property string modelData
          term: help.panel.host.glyphs[modelData]
          description: help.panel.t("legend."+modelData)
        }
      }
    }
  }
  Label { text: help.panel.t("helpKeys"); opacity: 0.7; font.pixelSize: Style.font.caption }
}

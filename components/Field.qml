import QtQuick
import QtQuick.Layouts
import qs.Commons
import qs.Commons as Commons

TextInput {
  Layout.fillWidth: true
  Layout.preferredHeight: Style.space(32)
  property string hint
  color: Commons.Color.popups.text
  font.family: Style.font.family
  font.pixelSize: Style.font.body
  verticalAlignment: TextInput.AlignVCenter
  clip: true
  maximumLength: 200
  Label { anchors.verticalCenter: parent.verticalCenter; visible: !parent.text; text: parent.hint; opacity: 0.55 }
}

import QtQuick
import QtQuick.Layouts
import qs.Commons
import qs.Commons as Commons
import qs.Ui as Ui
import "Safe.js" as Safe

Ui.PanelToolTip {
  property string message: ""
  property bool hot: false
  visible: hot && !!message
  implicitWidth: Math.min(implicitContentWidth + leftPadding + rightPadding, Style.space(320))
  text: Safe.tipText(message)
}

import QtQuick
import QtQuick.Layouts
import qs.Commons
import qs.Commons as Commons

Label {
  id: labelText
  required property string tip
  HoverHandler { id: labelHover; enabled: !!labelText.tip; blocking: false }
  Hint { message: labelText.tip; hot: labelText.visible && labelHover.hovered }
}

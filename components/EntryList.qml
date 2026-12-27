import QtQuick
import qs.Commons

ListView {
  id: list
  required property var panel
  property string emptyText: panel.t("empty")
  property var actions: []
  property var current: count && currentIndex >= 0 ? model[currentIndex] : null
  clip: true
  boundsBehavior: Flickable.StopAtBounds
  highlightMoveDuration: Style.duration(80)
  onCountChanged: if (count && currentIndex < 0) currentIndex = 0
  function move(d) {
    currentIndex = Math.max(0, Math.min(count - 1, currentIndex + d))
    positionViewAtIndex(currentIndex, ListView.Contain)
  }
  Label {
    anchors.centerIn: parent
    visible: !list.count
    opacity: 0.7
    text: list.panel.busy ? list.panel.t("loading") : list.emptyText
  }
}

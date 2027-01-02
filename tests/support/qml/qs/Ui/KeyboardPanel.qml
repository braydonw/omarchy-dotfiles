import QtQuick

Item {
  property var owner: null
  property var bar: null
  property var anchorItem: null
  property bool open: false
  property var focusTarget: null
  property real contentWidth: 526
  property real contentHeight: 484
  property Component content: null
  property var loadedContent: null
  function fittedContentWidth(w) { return w }
  function fittedContentHeight(h) { return h }
  function ensureContent() {
    if (!loadedContent && content) loadedContent = content.createObject(this)
    return loadedContent
  }
}

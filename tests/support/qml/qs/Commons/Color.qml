pragma Singleton
import QtQuick

QtObject {
  property color accent: "#4488ff"
  property color warning: "#ccaa44"
  property color urgent: "#dd4444"
  property var popups: ({ text: "#ffffff", background: "#111111" })
}

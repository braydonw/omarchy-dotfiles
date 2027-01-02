pragma Singleton
import QtQuick

QtObject {
  property var envVars: ({ HOME: "/tmp/fake-home" })
  property var detachedCalls: []
  function env(k) { return envVars[k] || "" }
  function execDetached(cmd) { detachedCalls = detachedCalls.concat([cmd]) }
}

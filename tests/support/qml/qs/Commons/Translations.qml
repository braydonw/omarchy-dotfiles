import QtQuick
import "EnCatalog.js" as EnCatalog

QtObject {
  property string directory: ""
  function t(k) {
    const v = EnCatalog.DATA[k]
    if (typeof v === "string") return v
    if (v && typeof v === "object") return v.other || v.one || k
    return k
  }
  function tn(k, n) {
    const v = EnCatalog.DATA[k]
    if (v && typeof v === "object") return n === 1 ? (v.one || v.other || k) : (v.other || v.one || k)
    if (typeof v === "string") return v
    return k
  }
}

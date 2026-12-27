import QtQuick
import "../components"

EntryList {
  model: panel.tab === 1 ? panel.filtered : []
  actions: ["plan","apply","create"]
  delegate: AppRow {}
  function appActions(r) {
    const result = []
    if (r.protected) return r.desired ? ["forget"] : []
    if (r.custom && r.change) result.push("repair")
    else if (!r.installed || r.package || r.default || r.custom) result.push(r.installed ? "remove" : "install")
    result.push("keep","exclude")
    if (r.desired) result.push("forget")
    return result
  }
  function description(r) {
    const status = [panel.t(r.installed ? "installed" : "absent"),r.version,panel.appType(r),
                    r.default ? panel.t("bundled") : r.custom ? panel.t("custom") : r.source,
                    r.category === "Launcher" ? "" : r.category]
    return [status.filter(Boolean).join("  ·  "),
      r.desired ? "󰐃  "+panel.t("preference").arg(panel.preference(r)) : "",
      r.description, r.change, r.route?.length ? "omarchy install "+r.route.join(" ") : "",
      r.protected ? "" : panel.t("appActions")].filter(Boolean).join("\n\n")
  }
}

import QtQuick
import "../components"

EntryList {
  id: apps
  model: panel.tab === 1 ? panel.appRows : []
  emptyText: panel.query ? panel.t("noMatchingApps") : panel.t("emptyApps")
  actions: ["plan","apply","create"]
  delegate: Item {
    id: delegateRoot
    required property int index
    required property var modelData
    readonly property var ownerList: ListView.view
    readonly property bool currentItem: ListView.isCurrentItem
    width: ownerList ? ownerList.width : 0
    implicitHeight: loader.implicitHeight
    Component {
      id: folderDelegate
      AppFolderRow {
        index: delegateRoot.index
        modelData: delegateRoot.modelData
        list: delegateRoot.ownerList
        isCurrent: delegateRoot.currentItem
      }
    }
    Component {
      id: appDelegate
      AppRow {
        index: delegateRoot.index
        modelData: delegateRoot.modelData
        list: delegateRoot.ownerList
        isCurrent: delegateRoot.currentItem
      }
    }
    Loader {
      id: loader
      width: parent.width
      sourceComponent: delegateRoot.modelData && delegateRoot.modelData.folder ? folderDelegate : appDelegate
    }
  }
  function appActions(r, selectedScope) {
    const scopeName = selectedScope || panel.scope || "shared"
    const ownedScopes = r.preference_scopes !== undefined && r.preference_scopes !== null
      ? panel.listOf(r.preference_scopes)
      : (r.desired ? [r.preference_scope || "shared"] : [])
    const canForget = ownedScopes.includes(scopeName)
    if (r.protected) return canForget ? ["forget"] : []
    const result = []
    if (r.custom && r.change && r.desired !== "remove") result.push("repair")
    else if (r.installed) {
      if (r.package || r.default || r.custom) result.push("remove")
    } else if (r.installer_kind !== "manual") {
      result.push("install")
    }
    result.push("keep","exclude")
    if (canForget) result.push("forget")
    return result
  }
  function metadataRows(r) {
    if (!r) return []
    const rows = []
    const statusText = panel.t(r.installed ? "installed" : "absent")
    rows.push({
      label: panel.t("labelStatus") + ":",
      value: r.installed && r.version ? statusText + " (" + r.version + ")" : statusText,
      accent: false
    })
    const categoryText = panel.appCategoryLabel(r.category_path || [])
    if (categoryText) rows.push({ label: panel.t("labelCategory") + ":", value: categoryText, accent: false })
    const typeText = panel.appType(r)
    if (typeText) rows.push({ label: panel.t("labelType") + ":", value: typeText, accent: false })
    const isLauncher = String(r.name || "").startsWith("launcher:")
    const canonicalName = String(r.name || "").replace(/^launcher:/, "")
    if (canonicalName) {
      rows.push({
        label: panel.t(isLauncher ? "labelLauncher" : "labelPackage") + ":",
        value: canonicalName,
        accent: false
      })
    }
    const sourceText = r.default ? panel.t("bundled")
      : r.custom ? panel.t("custom")
      : r.source ? r.source
      : (!isLauncher && (r.package || r.installer_kind === "package") ? panel.t("repoSource") : "")
    if (sourceText) rows.push({ label: panel.t("labelSource") + ":", value: sourceText, accent: false })
    if (r.desired) {
      const prefVal = r.preference_scope
        ? panel.preference(r) + " (" + panel.scopeLabel(r.preference_scope) + ")"
        : panel.preference(r)
      rows.push({ label: panel.t("labelSaved") + ":", value: "\u{F0403} " + prefVal, accent: true })
    }
    return rows
  }
  function scopeNotes(r) {
    if (!r || !r.desired) return ""
    const lines = []
    const prefScopes = panel.listOf(r.preference_scopes)
    if (prefScopes.length > 1) {
      const otherScopes = prefScopes
        .filter(s => s !== r.preference_scope)
        .map(s => panel.scopeLabel(s))
        .join(", ")
      if (otherScopes) lines.push(panel.t("alsoConfiguredIn").arg(otherScopes))
    }
    const selectedScope = panel.scope || "shared"
    if (selectedScope === r.preference_scope && r.inherited_scope) {
      if (r.inherited_action === "ignore") {
        lines.push(
          panel.t("clearRevealsIgnored").arg(panel.scopeLabel(selectedScope), panel.scopeLabel(r.inherited_scope))
        )
      } else if (r.inherited_action) {
        lines.push(
          panel.t("clearRevealsInherited").arg(panel.scopeLabel(selectedScope), panel.scopeLabel(r.inherited_scope))
        )
      }
    }
    return lines.join("\n")
  }
  function description(r) {
    const route = panel.listOf(r.route)
    const pkgs = panel.listOf(r.installer_packages)
    let installCmd = ""
    if (r.installer_kind === "omarchy" && route.length) {
      installCmd = panel.t("installCommand") + "\nomarchy install " + route.join(" ")
    } else if (r.installer_kind === "curated" && pkgs.length) {
      installCmd = panel.t("installCommand") + "\nomarchy-pkg-add-curated " + pkgs.join(" ")
    } else if (r.installer_kind === "package" && r.manual && pkgs.length) {
      installCmd = panel.t("installCommand") + "\nomarchy pkg add " + pkgs.join(" ")
    } else if (r.installer_kind === "aur" && r.aur && pkgs.length) {
      installCmd = panel.t("installCommand") + "\nyay -Sa " + pkgs.join(" ")
    }
    return [
      r.description,
      r.note,
      installCmd
    ].filter(Boolean).join("\n\n")
  }
  function driftLine(r) {
    let driftText = r.change || ""
    if (!driftText && panel.isAppDrifted(r)) {
      driftText = r.desired === "install" && !r.installed ? panel.t("tip.driftKeep") :
                  r.desired === "remove" && r.installed ? panel.t("tip.driftExclude") : ""
    }
    return driftText ? "\u{F0026}  " + driftText : ""
  }
  function footer(r) {
    const isLauncher = String(r.name || "").startsWith("launcher:")
    if (r.protected)
      return panel.t(isLauncher ? "protectedLauncherNote" : "protectedPackageNote")
    return !r.package && !r.default && !r.custom && r.installed
      ? panel.t("manualUninstallNote") + "\n\n" + panel.t("appActions")
      : panel.t("appActions")
  }
}

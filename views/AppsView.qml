import QtQuick
import "../Actions.js" as Actions
import "../components"

EntryList {
  id: apps
  model: (panel.tab === 1 || panel.tab === 2) ? panel.appRows : []
  emptyText: panel.query ? panel.t(panel.tab === 2 ? "noMatchingExtras" : "noMatchingApps") : panel.t(panel.tab === 2 ? "emptyExtras" : "emptyApps")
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
  function isExtra(r) { return !!(r && (r.app_type === "plugin" || r.app_type === "theme")) }
  function isAdoptableLauncher(r) {
    return !!(r && r.custom && r.unmanaged && !r.protected
      && (r.app_type === "web" || r.app_type === "tui") && r.icon_options)
  }
  function savedAction(r, scopeName) {
    return r.preference_actions?.[scopeName] ||
      (scopeName === r.preference_scope ? r.desired : scopeName === r.inherited_scope ? r.inherited_action : "") || ""
  }
  function hasSavedIcon(r) {
    return !!(r && r.custom && !r.unmanaged && !r.protected && r.desired === "install" && r.icon_options)
  }
  // The CLI refuses to copy a local entry into a shared scope, and saving would undo Keep removed.
  function canChangeIcon(r, scopeName) {
    return hasSavedIcon(r) && savedAction(r, scopeName) !== "remove"
      && (scopeName === "local" || !panel.listOf(r.preference_scopes).includes("local"))
  }
  function iconScopeNote(r, scopeName) {
    if (!r) return ""
    const label = panel.scopeLabel(scopeName)
    if (savedAction(r, scopeName) === "remove") return panel.t("iconScopeRemoved").arg(label)
    if (!canChangeIcon(r, scopeName)) return panel.t("iconScopeLocal").arg(panel.scopeLabel("local"))
    const note = panel.t(panel.listOf(r.preference_scopes).includes(scopeName) ? "iconScopeSave" : "iconScopeOverride").arg(label)
    const overridden = panel.scopes.indexOf(scopeName) < panel.scopes.indexOf(r.preference_scope)
    return overridden ? note + " " + panel.t("iconScopeInactive").arg(panel.scopeLabel(r.preference_scope)) : note
  }
  function appActions(r, selectedScope) {
    const scopeName = selectedScope || panel.scope || "shared"
    const ownedScopes = r.preference_scopes !== undefined && r.preference_scopes !== null
      ? panel.listOf(r.preference_scopes)
      : (r.desired ? [r.preference_scope || "shared"] : [])
    const canForget = ownedScopes.includes(scopeName)
    const saved = savedAction(r, scopeName)
    if (isExtra(r)) {
      if (!r.supported) {
        return r.installed && r.removable
          ? (canForget ? ["remove", "forget"] : ["remove"])
          : (canForget ? ["forget"] : [])
      }
      const extraResult = []
      if (r.installed) {
        if (r.removable && !r.protected) extraResult.push("remove")
      } else if (!r.protected && r.installer_kind !== "manual" && r.installer_kind !== "unavailable") {
        extraResult.push("install")
      }
      let placedForget = false
      if (saved === "install") {
        if (canForget) { extraResult.push("forget"); placedForget = true }
      } else {
        extraResult.push("keep")
      }
      if (saved === "skip") {
        if (canForget && !placedForget) { extraResult.push("forget"); placedForget = true }
      } else {
        extraResult.push("skip")
      }
      if (canForget && !placedForget) extraResult.push("forget")
      return extraResult
    }
    if (isAdoptableLauncher(r)) {
      const adoptResult = []
      if (r.installed) adoptResult.push("remove")
      adoptResult.push("save", "exclude")
      if (canForget) adoptResult.push("forget")
      return adoptResult
    }
    if (r.protected) return canForget ? ["forget"] : []
    const result = []
    if (r.custom && r.change && r.desired !== "remove") result.push("repair")
    else if (r.installed) {
      if (r.package || r.default || r.custom) result.push("remove")
    } else if (r.installer_kind !== "manual" && r.installer_kind !== "unavailable") {
      result.push("install")
    }
    let placedForget = false
    if (saved === "install") {
      if (canForget) { result.push("forget"); placedForget = true }
    } else {
      result.push("keep")
    }
    if (saved === "remove") {
      if (canForget && !placedForget) { result.push("forget"); placedForget = true }
    } else {
      result.push("exclude")
    }
    if (canForget && !placedForget) result.push("forget")
    if (canChangeIcon(r, scopeName)) result.push("changeIcon")
    return result
  }
  function metadataRows(r) {
    if (!r) return []
    const rows = []
    if (isExtra(r)) {
      const statusText = panel.t(r.installed ? "installed" : "absent")
      let statusValue = r.installed && r.version ? statusText + " (" + r.version + ")" : statusText
      if (r.active_theme) statusValue += " · " + panel.t("activeTheme")
      if (r.linked) statusValue += " · " + panel.t("linkedCheckout")
      rows.push({ label: panel.t("labelStatus") + ":", value: statusValue, accent: false })
      const extraCategory = panel.appCategoryLabel(r.category_path || [])
      if (extraCategory) rows.push({ label: panel.t("labelCategory") + ":", value: extraCategory, accent: false })
      const extraType = panel.appType(r)
      if (extraType) rows.push({ label: panel.t("labelType") + ":", value: extraType, accent: false })
      let extraId = String(r.extra_id || "")
      if (r.app_type === "theme" && r.expected_slug && r.extra_id && r.extra_id !== r.expected_slug)
        extraId += " (" + panel.t("expectedSlug").arg(r.expected_slug) + ")"
      if (extraId) {
        rows.push({
          label: panel.t(r.app_type === "theme" ? "labelTheme" : "labelPlugin") + ":",
          value: extraId,
          accent: false
        })
      }
      rows.push({
        label: panel.t("labelRepository") + ":",
        value: r.supported && r.url ? r.url : panel.t("unsupportedRemote"),
        accent: false
      })
      if (r.pin) rows.push({ label: panel.t("labelPin") + ":", value: String(r.pin).slice(0, 12), accent: false })
      if (r.source) rows.push({ label: panel.t("labelSource") + ":", value: r.source, accent: false })
      if (r.desired) {
        const prefVal = r.preference_scope
          ? panel.preference(r) + " (" + panel.scopeLabel(r.preference_scope) + ")"
          : panel.preference(r)
        rows.push({ label: panel.t("labelSaved") + ":", value: Actions.preferenceIcon(r.desired) + " " + prefVal, accent: true })
      } else if (r.unmanaged) {
        rows.push({ label: panel.t("labelSaved") + ":", value: panel.t("unmanaged"), accent: false })
      }
      return rows
    }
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
    if (isLauncher) {
      if (r.launch_target)
        rows.push({ label: panel.t("labelOpens") + ":", value: String(r.launch_target), accent: false })
      if (r.launch_found === true || r.launch_found === false)
        rows.push({
          label: panel.t("labelCommandFound") + ":",
          value: panel.t(r.launch_found ? "yes" : "no"),
          accent: false
        })
    }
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
      rows.push({ label: panel.t("labelSaved") + ":", value: Actions.preferenceIcon(r.desired) + " " + prefVal, accent: true })
    } else if (r.unmanaged) {
      rows.push({ label: panel.t("labelSaved") + ":", value: panel.t("unmanaged"), accent: false })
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
          panel.t("clearRevealsIgnored").arg(panel.scopeLabel(selectedScope)).arg(panel.scopeLabel(r.inherited_scope))
        )
      } else if (r.inherited_action) {
        lines.push(
          panel.t("clearRevealsInherited").arg(panel.scopeLabel(selectedScope)).arg(panel.scopeLabel(r.inherited_scope))
        )
      }
    }
    return lines.join("\n")
  }
  function description(r) {
    if (isExtra(r)) {
      return [
        r.description,
        r.note,
        r.installed && !r.removable && r.remove_reason ? r.remove_reason : ""
      ].filter(Boolean).join("\n\n")
    }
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
    // A launcher's description is its raw target. The Opens row shows a safe form of it.
    return [
      String(r.name || "").startsWith("launcher:") ? "" : r.description,
      r.note,
      installCmd
    ].filter(Boolean).join("\n\n")
  }
  function driftLine(r) {
    if (isExtra(r)) {
      if (r.change) return "\u{F0026}  " + r.change
      if (r.unmanaged) return "\u{F0026}  " + (r.supported === false ? panel.t("unmanagedUnsupportedNote") : panel.t("unmanagedExtraNote"))
      if (r.desired === "install" && !r.installed) return "\u{F0026}  " + panel.t("tip.driftKeep")
      return ""
    }
    if (isAdoptableLauncher(r)) return "\u{F0026}  " + panel.t("unmanagedLauncherNote")
    let driftText = r.change || ""
    if (!driftText && panel.isAppDrifted(r)) {
      driftText = r.desired === "install" && !r.installed ? panel.t("tip.driftKeep") :
                  r.desired === "remove" && r.installed ? panel.t("tip.driftExclude") : ""
    }
    return driftText ? "\u{F0026}  " + driftText : ""
  }
  function isSystemLauncher(r) {
    const path = panel.listOf(r && r.category_path)
    return path.length >= 2 && path[0] === "launchers" && path[1] === "system"
  }
  function launcherRemoveNote(r) {
    if (!r || !String(r.name || "").startsWith("launcher:")) return ""
    if (r.app_type !== "tui" && !isSystemLauncher(r)) return ""
    return r.installed && appActions(r).includes("remove") ? panel.t("launcherRemoveNote") : ""
  }
  function footer(r) {
    if (isExtra(r)) {
      if (!r.supported) return panel.t("unsupportedExtraNote")
      if (r.protected) return panel.t("protectedExtraNote")
      return panel.t("appExtraActions")
    }
    const isLauncher = String(r.name || "").startsWith("launcher:")
    if (r.protected)
      return panel.t(isLauncher ? "protectedLauncherNote" : "protectedPackageNote")
    let base = panel.t("appActions")
    if (isAdoptableLauncher(r)) base = panel.t("launcherAdoptNote")
    else if (!r.package && !r.default && !r.custom && r.installed)
      base = panel.t("manualUninstallNote") + "\n\n" + panel.t("appActions")
    const note = launcherRemoveNote(r)
    return note && base ? note + "\n\n" + base : (base || note)
  }
}

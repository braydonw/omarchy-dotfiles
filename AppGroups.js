.pragma library

var TOP_ORDER = [
  "desktop", "launchers", "browser", "service", "editor",
  "terminal", "ai", "dictation", "development", "cli",
  "tui", "gaming", "plugins", "themes", "system", "other"
]

var SUB_ORDER = {
  launchers: ["web", "tui", "system"],
  ai: ["desktop", "cli"],
  system: ["core", "appearance", "libraries"]
}

function toList(v) {
  if (!v || typeof v === "string") return []
  if (Array.isArray(v)) return v.slice()
  if (typeof v.length === "number" && v.length >= 0) {
    var out = []
    for (var i = 0; i < v.length; i++) out.push(v[i])
    return out
  }
  return []
}

function normPath(r) {
  var p = toList(r && r.category_path)
  return p.length ? p : ["other"]
}

function startsWithPath(entryPath, prefix) {
  if (entryPath.length < prefix.length) return false
  for (var i = 0; i < prefix.length; i++) {
    if (entryPath[i] !== prefix[i]) return false
  }
  return true
}

function categoryKey(path) {
  var parts = toList(path).filter(function(seg) { return !!seg })
  return parts.length ? "category." + parts.join(".") : ""
}

function categoryLabel(path, t) {
  var parts = toList(path).filter(function(seg) { return !!seg })
  if (!parts.length) return ""
  var key = "category." + parts.join(".")
  var val = typeof t === "function" ? t(key) : key
  return val && val !== key ? val : String(parts[parts.length - 1])
}

function categoryPathLabel(path, t) {
  var parts = toList(path).filter(function(seg) { return !!seg })
  if (!parts.length) return ""
  var labels = []
  for (var i = 0; i < parts.length; i++) {
    labels.push(categoryLabel(parts.slice(0, i + 1), t))
  }
  return labels.join(" / ")
}

function breadcrumbText(path, filterLabel, t, skip) {
  var parts = toList(path).filter(function(seg) { return !!seg })
  var skipCount = Number(skip) || 0
  var labels = []
  if (filterLabel) labels.push(String(filterLabel))
  for (var i = 0; i < parts.length; i++) {
    if (i < skipCount) continue
    labels.push(categoryLabel(parts.slice(0, i + 1), t))
  }
  return labels.join(" / ")
}

function isDrifted(r) {
  return !!(r && (r.change || r.unmanaged || (r.desired === "install" && !r.installed) || (r.desired === "remove" && !!r.installed)))
}

function entryLabel(r) {
  return String((r && (r.display_name || r.name)) || "").replace(/^(launcher|plugin|theme):/, "")
}

function rowKey(r) {
  return r ? (r.folder ? "folder:" + toList(r.path).join("/") : "app:" + String(r.name || "")) : ""
}

function matchesQuery(r, q, t) {
  if (!q) return true
  if (!r) return false
  var tr = typeof t === "function" ? t : function(k) { return k }
  var name = String(r.name || "")
  var pathArr = toList(r.category_path)
  var installedTerm = String(tr("installed") || "").toLowerCase()
  var absentTerm = String(tr("absent") || "").toLowerCase()
  if (installedTerm && q === installedTerm) return !!r.installed
  if (q === "absent" || q === "missing" || (absentTerm && q === absentTerm)) return !r.installed
  var parts = [
    entryLabel(r),
    name,
    name.replace(/^launcher:/, ""),
    toList(r.search_aliases).join(" "),
    categoryPathLabel(pathArr, tr),
    pathArr.join(" "),
    String(r.category || ""),
    String(r.source || ""),
    String(r.desired || ""),
    String(r.change || ""),
    String(r.preference_scope || ""),
    String(r.url || ""),
    String(r.extra_id || ""),
    String(r.expected_slug || ""),
    String(r.pin || ""),
    r.unmanaged ? tr("unmanaged") : "",
    r.app_type ? tr("app." + r.app_type) : "",
    r.desired === "install" ? tr("keep") : r.desired === "remove" ? tr("exclude") : r.desired === "skip" ? tr("skip") : "",
    r.desired === "skip" ? tr("skipShort") : "",
    r.desired ? tr("configured") : "",
    r.custom ? tr("custom") : "",
    r.default ? tr("defaults") : "",
    r.default ? tr("bundled") : "",
    r.installed ? tr("installed") : ""
  ]
  if (parts.join(" ").toLowerCase().indexOf(q) !== -1) return true
  if (!r.installed && (
    absentTerm && absentTerm.indexOf(q) !== -1 && (!installedTerm || installedTerm.indexOf(q) === -1)
  )) return true
  return false
}

function compareApps(a, b) {
  var la = entryLabel(a).toLowerCase()
  var lb = entryLabel(b).toLowerCase()
  if (la < lb) return -1
  if (la > lb) return 1
  var na = String((a && a.name) || "").toLowerCase()
  var nb = String((b && b.name) || "").toLowerCase()
  if (na < nb) return -1
  if (na > nb) return 1
  return 0
}

function buildRows(entries, path, query, t) {
  var list = toList(entries)
  var p = toList(path)
  var q = String(query || "").trim().toLowerCase()

  if (q) {
    var seen = Object.create(null)
    var matches = []
    for (var i = 0; i < list.length; i++) {
      var item = list[i]
      if (!item || !matchesQuery(item, q, t)) continue
      var key = String(item.name || "")
      if (seen[key]) continue
      seen[key] = true
      matches.push(item)
    }
    matches.sort(compareApps)
    return matches
  }

  var groups = Object.create(null)
  var directApps = []
  for (var j = 0; j < list.length; j++) {
    var entry = list[j]
    if (!entry) continue
    var ep = normPath(entry)
    if (!startsWithPath(ep, p)) continue
    if (ep.length > p.length) {
      var seg = ep[p.length]
      if (!groups[seg]) {
        groups[seg] = { count: 0, managedCount: 0, installedCount: 0 }
      }
      groups[seg].count += 1
      if (entry.desired) groups[seg].managedCount += 1
      if (entry.installed) groups[seg].installedCount += 1
    } else {
      directApps.push(entry)
    }
  }

  var orderList = p.length === 0 ? TOP_ORDER : p.length === 1 ? (SUB_ORDER[p[0]] || []) : []
  var segs = Object.keys(groups)
  segs.sort(function(a, b) {
    var ia = orderList.indexOf(a)
    var ib = orderList.indexOf(b)
    if (ia !== -1 && ib !== -1) return ia - ib
    if (ia !== -1) return -1
    if (ib !== -1) return 1
    if (a < b) return -1
    if (a > b) return 1
    return 0
  })

  var folderRows = []
  for (var k = 0; k < segs.length; k++) {
    var id = segs[k]
    var folderPath = p.concat([id])
    var g = groups[id]
    folderRows.push({
      folder: true,
      id: id,
      path: folderPath,
      name: folderPath.join("/"),
      labelKey: categoryKey(folderPath),
      count: g.count,
      managedCount: g.managedCount,
      installedCount: g.installedCount
    })
  }

  directApps.sort(compareApps)
  return folderRows.concat(directApps)
}

function validPath(entries, path, minimum) {
  var list = toList(entries)
  var base = toList(minimum)
  var p = toList(path)
  if (base.length && !startsWithPath(p, base)) p = base.slice()
  while (p.length > base.length) {
    var found = false
    for (var i = 0; i < list.length; i++) {
      if (startsWithPath(normPath(list[i]), p)) {
        found = true
        break
      }
    }
    if (found) break
    p.pop()
  }
  return p
}

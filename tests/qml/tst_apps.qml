import QtQuick
import QtTest
import Quickshell
import Quickshell.Io
import qs.Commons
import "Actions.js" as Actions
import "components"

Item {
  id: root
  width: 526; height: 560
  property var entry: ({ name: "" })

  QtObject {
    id: fakeHost
    property string executable: "/fake/omasync"
    property bool fetching: false
    property bool closed: false
    property int refreshCount: 0
    property var glyphs: ({})
    signal summaryAboutToChange()
    property var summary: ({ files: [] })
    function refresh() { refreshCount += 1 }
    function close() { closed = true }
  }
  Translations { id: en }
  Dashboard { id: board; width: 526; height: 484; host: fakeHost; strings: en }
  QtObject { id: fakeList; property var panel: board; property real width: 460 }
  AppRow { id: row; y: 500; index: 0; modelData: root.entry; list: fakeList }

  PanelCase {
    id: suite
    name: "Apps"
    dash: board
    host: fakeHost
    words: en
    readonly property string warningGlyph: "\u{F0026}"
    readonly property string removeNote: "Removing this shortcut does not uninstall the app."

    function summary(profile) {
      return { ready: true, configured: true, branch: "main", upstream: "origin/main", profile: profile,
        ahead: 0, behind: 0, checked: 1700000000, files: [] }
    }
    function app(name, over) {
      return Object.assign({
        name: name, display_name: name, category_path: ["development"], app_type: "cli", installed: true,
        desired: "", preference_scope: "", preference_scopes: [], preference_actions: ({}), unmanaged: false,
        protected: false, custom: false, default: false, package: true, source: "extra", version: "",
        description: "", note: "", change: "", installer_kind: "package", installer_packages: [name], route: []
      }, over || {})
    }
    function launcher(name, kind, over) {
      return app("launcher:" + name, Object.assign({
        display_name: name, category_path: ["launchers", kind], app_type: kind === "system" ? "native" : kind,
        package: false, default: true, stock_launcher: true, source: "", installer_kind: "launcher", installer_packages: []
      }, over || {}))
    }
    function extra(kind, name, over) {
      const url = "https://github.com/example/" + name
      return Object.assign({
        name: kind + ":" + url, display_name: name, extra_id: name, app_type: kind, installed: true, supported: true,
        installer_kind: kind, category_path: [kind + "s"], desired: "", preference_scope: "", preference_scopes: [],
        unmanaged: false, protected: false, removable: true, linked: false, active_theme: false, source: "GitHub",
        url: url, spec: url, pin: "", expected_slug: "", version: "", description: "", note: "", remove_reason: ""
      }, over || {})
    }
    function saved(scope, over) {
      const actions = {}
      actions[scope] = "install"
      return Object.assign({ desired: "install", preference_scope: scope, preference_scopes: [scope],
        preference_actions: actions }, over || {})
    }
    function inventory() {
      return [
        app("quill", saved("shared", { display_name: "Quill", category_path: ["editor"], app_type: "native" })),
        app("plume-bin", { display_name: "Plume", category_path: ["ai", "desktop"], source: "AUR" }),
        app("fennel", { display_name: "Fennel (mise)", search_aliases: ["fennel-lang"] }),
        app("fennel-pkg", { display_name: "Fennel (pacman)", installed: false }),
        app("pebble", { display_name: "Pebble", category_path: ["ai", "cli"], installed: false })
      ]
    }
    function shortcuts() {
      return [
        launcher("Docs", "web", { launch_target: "https://docs.example/", launch_found: null }),
        launcher("Monitor", "tui", { launch_target: "pebble", launch_found: true, default: false, stock_launcher: false, custom: true }),
        launcher("Foot", "system", { launch_target: "foot", launch_found: false })
      ]
    }
    function load(tab, sub, rows) {
      board.switchTab(tab, sub)
      reply(rows)
    }
    function ids() { return board.list.model.map(r => r.folder ? r.id : r.name) }
    function rowOf(name) { return find(o => o.badgeWidth !== undefined && o.entry && o.entry.name === name, board.list) }
    function folderOf(path) { return find(o => o.managedCount !== undefined && o.entry && o.entry.name === path, board.list) }
    function glyph(text, item) { return find(o => o.visible && o.text === text, item) }
    function button(label) { return find(o => o.visible && o.label === label && o.shortcut !== undefined) }
    function icon(tip) { return find(o => o.visible && o.icon && (o.tip || o.label) === tip) }
    function field() { return find(o => o.visible && o.pasteToken !== undefined) }
    function typeText(text) { for (const ch of text) keyClick(ch) }
    function openApp(r, tab) {
      load(tab === undefined ? 1 : tab, 0, [])
      board.openRow(r)
      wait(5)
    }
    function metadata() {
      const rows = {}
      for (const r of board.list.metadataRows(board.item)) rows[r.label] = r.value
      return rows
    }
    function terminalCall() {
      const calls = Quickshell.detachedCalls
      return calls.length ? calls[calls.length - 1].slice(4) : null
    }
    // New buttons overlap until the next layout pass, so wait for it before clicking.
    function press(target, x, y, mouseButton) {
      for (let item = target; item && item !== root; item = item.parent) tryVerify(() => !isPolishScheduled(item))
      mouseClick(target, x, y, mouseButton || Qt.LeftButton)
    }

    function init() {
      MockBus.reset()
      Quickshell.detachedCalls = []
      fakeHost.closed = false
      fakeHost.summary = summary("desktop")
      root.entry = app("")
      mouseMove(root, 1, 1)
      board.resetPanel()
    }
    function cleanup() {
      I18n.rightToLeft = false
      Util.rtlMode = false
      drain()
    }

    // One row

    function showRow(r) { board.tab = 1; root.entry = r; wait(5) }
    function test_skip_badge_and_unmanaged_warning_glyph() {
      showRow(extra("plugin", "sample", { desired: "skip", preference_scope: "shared", preference_scopes: ["shared"] }))
      const badge = glyph("\u{F04AD}", row)
      verify(!!badge, "skip badge missing")
      compare(badge.font.pixelSize, Math.round(Style.font.icon * 1.35))
      compare(badge.tip, "Skip install · All machines")
      compare(glyph(warningGlyph, row), null)
      showRow(extra("plugin", "sample", { unmanaged: true }))
      compare(glyph(warningGlyph, row).tip, "Git install not saved in Omasync")
      showRow(extra("plugin", "sample", { unmanaged: true, supported: false }))
      compare(glyph(warningGlyph, row).tip, "Non-GitHub or missing remote")
    }
    function test_drift_tooltip_explains_each_difference() {
      const cases = [
        [app("quill", { change: "Target differs" }), "Target differs"],
        [launcher("Docs", "web", { custom: true, unmanaged: true }), "Unmanaged"],
        [app("quill", saved("shared", { installed: false })), "Keep installed, but not installed here"],
        [app("quill", { desired: "remove", preference_scope: "shared" }), "Keep removed, but still installed here"]
      ]
      for (const c of cases) {
        showRow(c[0])
        compare(glyph(warningGlyph, row).tip, c[1])
      }
      for (const fine of [app("quill", saved("shared")), app("quill", { desired: "remove", installed: false }), app("quill")]) {
        showRow(fine)
        compare(glyph(warningGlyph, row), null)
      }
    }
    function installButton() { return find(o => o.visible && o.iconText !== undefined, row) }
    function test_quick_install_button_supported_and_unsupported() {
      showRow(extra("plugin", "sample", { installed: false }))
      const quick = installButton()
      verify(!!quick, "install button missing")
      compare(quick.iconText, board.actionIcons.install)
      compare(quick.tooltipText, "Install sample")
      compare(quick.Accessible.name, "Install sample")
      quick.clicked()
      compare(terminalCall(), ["apps", "install", "plugin:https://github.com/example/sample"])
      compare(fakeHost.closed, true)
      const hidden = [{ installed: false, supported: false }, { installed: true }, { installed: false, protected: true },
        { installed: false, installer_kind: "manual" }, { installed: false, installer_kind: "unavailable" }]
      for (const over of hidden) {
        showRow(extra("plugin", "sample", over))
        compare(installButton(), null, JSON.stringify(over))
      }
      showRow(app("quill", saved("shared", { installed: false, display_name: "Quill" })))
      compare(installButton().tooltipText, "Install Quill · Keep installed, but not installed here")
    }
    function test_installed_and_manual_status_marks() {
      showRow(app("quill", { version: "1.2", source: "extra" }))
      compare(glyph("\u{F012C}", row).tip, "Installed · 1.2 · extra")
      showRow(app("quill", { installed: false, installer_kind: "manual" }))
      compare(glyph("—", row).tip, "Not available for one-click install")
      fuzzyCompare(glyph("quill", row).opacity, 0.56, 0.001)
      showRow(app("quill", saved("shared", { installed: false, installer_kind: "manual" })))
      compare(glyph("—", row).tip, "Keep installed, but not installed here\nNot available for one-click install")
    }
    function test_markup_metadata_is_plain_text_and_tooltips_are_neutralized() {
      const markup = "<img src=\"https://example.invalid/x\">"
      showRow(extra("plugin", "sample", { installed: false, display_name: markup, extra_id: "<img src=\"https://example.invalid/y\">" }))
      const label = glyph(markup, row)
      verify(!!label, "display label missing")
      compare(label.textFormat, Text.PlainText)
      const quick = installButton()
      compare(quick.tooltipText.indexOf("<"), -1)
      verify(quick.tooltipText.indexOf("\u2039img") !== -1, quick.tooltipText)
      const tips = findAll(o => typeof o.text === "string" && o.text.indexOf("\u2039img src=") !== -1, row)
      verify(tips.length >= 1, "expected neutralized tip text")
      compare(tips[0].text.indexOf("<"), -1)
    }
    function test_icons_alignment_aur_and_preference_tooltip() {
      showRow(extra("plugin", "sample", saved("shared", { unmanaged: true, stock_launcher: true, source: "AUR" })))
      const warn = glyph(warningGlyph, row)
      const aur = glyph("\u{F303}", row)
      const preference = glyph("\u{F0403}", row)
      const stock = glyph("\ue900", row)
      compare(glyph("AUR", row), null)
      compare(glyph("\u{F0205}", row), null)
      for (const badge of [stock, warn, aur, preference]) {
        verify(!!badge)
        compare(badge.width, row.badgeWidth)
        compare(badge.horizontalAlignment, Text.AlignHCenter)
        compare(badge.Accessible.name, badge.tip)
        verify(badge.tip.length > 0)
      }
      verify(Qt.colorEqual(warn.color, board.warning))
      verify(Qt.colorEqual(aur.color, board.accent))
      compare(aur.tip, "Arch User Repository (AUR)")
      compare(stock.tip, "Supplied by Omarchy")
      compare(preference.tip, "Keep installed · All machines")
      const order = findAll(o => [warn, stock, aur, preference].includes(o), warn.parent)
      compare(order.map(o => o.text), [warningGlyph, "\ue900", "\u{F303}", "\u{F0403}"])
      compare(warn.transform[0].x, -Style.space(2))
      compare(stock.font.family, "omarchy")
      compare(stock.font.pixelSize, Math.round(Style.font.icon * 0.85))
      compare(stock.transform[0].y, -Style.space(1))
      compare(aur.font.pixelSize, Math.round(Style.font.icon * 0.86))
      compare(preference.font.pixelSize, Style.font.icon)
    }

    // Lists, filters, and folders

    function test_filters_by_key_mouse_and_arrows() {
      const views = [["user", "Custom", "Added apps and saved preferences"],
        ["defaults", "Defaults", "Apps and packages included with Omarchy"],
        ["catalog", "Available", "Apps offered through Omarchy’s installers"],
        ["all", "All", "Installed, available, and configured items"]]
      load(1, 0, inventory())
      for (let i = 0; i < views.length; i++) {
        key(Qt.Key_1 + i)
        compare(args(), ["list", "apps", views[i][0]])
        reply([app("only-" + i)])
        compare(board.sub, i)
        compare(ids(), ["development"])
        const chip = button(views[i][1])
        compare(chip.chosen, true)
        compare(chip.shortcut, String(i + 1))
        compare(chip.tip, views[i][2])
      }
      key(Qt.Key_Right, Qt.ControlModifier)
      compare(args(), ["list", "apps", "user"])
      reply([])
      key(Qt.Key_Left, Qt.ControlModifier)
      compare(args(), ["list", "apps", "all"])
      reply([])
      press(button("Available"))
      compare(args(), ["list", "apps", "catalog"])
      reply([])
      compare(board.tab, 1)
      verify(!!shown("No apps in this view"))
    }
    function test_loading_error_and_truncated_lists() {
      board.switchTab(1)
      verify(!!shown("Working…"))
      replyError({ what: "Cannot list apps.", todo: "Run omasync doctor." })
      verify(!!shown("Cannot list apps.") && !!shown("Run omasync doctor."))
      key(Qt.Key_Escape)
      key(Qt.Key_R)
      reply(inventory(), { truncated: true, omitted_bytes: 99 })
      verify(!!shown("Output truncated in panel (99 bytes omitted). Run omasync in the terminal for full output."))
    }
    function test_categories_drill_down_and_climb_back() {
      load(1, 0, inventory())
      compare(ids(), ["editor", "ai", "development"])
      const ai = folderOf("ai")
      verify(!!shown("AI", ai))
      compare(shown("2", ai).tip, "2 apps")
      compare(ai.Accessible.name, "AI, 2 apps")
      const editor = folderOf("editor")
      compare(shown("\u{F0403} 1", editor).tip, "1 managed")
      compare(shown("1", editor).tip, "1 app · 1 managed")
      compare(editor.Accessible.name, "Editors, 1 app, 1 managed")
      key(Qt.Key_Down)
      key(Qt.Key_Return)
      compare(board.appPath, ["ai"])
      compare(ids(), ["desktop", "cli"])
      verify(!!shown("Custom / AI"))
      press(folderOf("ai/cli"), 100, 10)
      compare(board.appPath, ["ai", "cli"])
      compare(ids(), ["pebble"])
      verify(!!shown("Custom / AI / CLI"))
      key(Qt.Key_Backspace)
      wait(5)
      compare(board.appPath, ["ai"])
      compare(board.list.current.id, "cli")
      press(icon("Go up one folder or category"))
      wait(5)
      compare(board.appPath, [])
      compare(board.list.current.id, "ai")
      key(Qt.Key_Backspace)
      compare(fakeHost.closed, false)
      key(Qt.Key_Return)
      key(Qt.Key_Escape)
      wait(5)
      compare(board.appPath, [])
      compare(fakeHost.closed, false)
      key(Qt.Key_Escape)
      compare(fakeHost.closed, true)
    }
    function test_mouse_back_and_forward_walk_categories() {
      load(1, 0, inventory())
      board.openAppFolder(["ai"])
      board.openAppFolder(["ai", "desktop"])
      press(board, 250, 250, Qt.BackButton)
      press(board, 250, 250, Qt.BackButton)
      compare(board.appPath, [])
      press(board, 250, 250, Qt.ForwardButton)
      compare(board.appPath, ["ai"])
      press(board, 250, 250, Qt.ForwardButton)
      compare(board.appPath, ["ai", "desktop"])
      press(board, 250, 250, Qt.ForwardButton)
      compare(board.appPath, ["ai", "desktop"])
    }
    function test_refresh_leaves_a_category_that_emptied() {
      load(1, 0, inventory())
      board.openAppFolder(["ai", "cli"])
      key(Qt.Key_R)
      reply(inventory().slice(0, 2))
      compare(board.appPath, ["ai"])
      key(Qt.Key_R)
      reply(inventory().slice(0, 1))
      compare(board.appPath, [])
    }
    function test_refresh_keeps_the_selected_row() {
      load(1, 0, inventory())
      board.openAppFolder(["development"])
      key(Qt.Key_Down)
      compare(board.list.current.name, "fennel-pkg")
      key(Qt.Key_R)
      reply([app("alpha")].concat(inventory()))
      compare(board.list.current.name, "fennel-pkg")
    }
    function test_badges_and_tool_suffixes_in_the_list() {
      load(1, 0, inventory())
      board.openAppFolder(["development"])
      wait(5)
      verify(!!shown("Fennel (mise)", rowOf("fennel")))
      verify(!!shown("Fennel (pacman)", rowOf("fennel-pkg")))
      compare(glyph("\u{F303}", rowOf("fennel")), null)
      compare(shown("Fennel (mise)", rowOf("fennel")).tip, "fennel")
      board.openAppFolder(["ai", "desktop"])
      wait(5)
      compare(glyph("\u{F303}", rowOf("plume-bin")).tip, "Arch User Repository (AUR)")
    }
    function test_right_to_left_mirrors_keys_and_arrows() {
      I18n.rightToLeft = true
      Util.rtlMode = true
      load(1, 0, inventory())
      verify(!!shown("\u{F0141}", folderOf("ai")))
      compare(board.actionIcon("back"), "\u{F0054}")
      key(Qt.Key_Left)
      compare(board.tab, 2)
    }

    // Search

    function test_search_filters_every_category_and_clears() {
      load(1, 0, inventory())
      board.openAppFolder(["ai"])
      key(Qt.Key_Slash)
      const input = field()
      compare(input.activeFocus, true)
      verify(!!shown("Search…", input))
      typeText("fennel")
      compare(ids(), ["fennel", "fennel-pkg"])
      const hit = rowOf("fennel")
      verify(!!shown("Development · fennel", hit))
      compare(hit.rowHeight, 46)
      compare(shown("Custom / AI"), null)
      const clear = find(o => o.visible && o.parent === input && o.Accessible.name === "Clear text")
      verify(!!clear, "clear button missing")
      press(clear)
      compare(input.text, "")
      compare(input.activeFocus, true)
      compare(clear.visible, false)
      compare(board.searching, true)
      compare(ids(), ["desktop", "cli"])
      typeText("zzz")
      compare(ids(), [])
      verify(!!shown("No matching apps"))
      key(Qt.Key_Escape)
      compare(board.searching, false)
      compare(board.appPath, ["ai"])
    }
    function test_search_returns_to_the_row_it_started_from() {
      load(1, 0, inventory())
      key(Qt.Key_Down); key(Qt.Key_Down)
      compare(board.list.current.id, "development")
      press(icon("Search this list (/)"))
      typeText("plume")
      key(Qt.Key_Return)
      compare(field().activeFocus, false)
      key(Qt.Key_Return)
      compare(board.item.name, "plume-bin")
      key(Qt.Key_Escape)
      compare(board.query, "plume")
      key(Qt.Key_Escape)
      wait(5)
      compare(board.searching, false)
      compare(board.list.current.id, "development")
    }
    function test_search_matches_state_and_alias() {
      load(1, 0, inventory())
      board.beginSearch()
      const cases = [["not installed", ["fennel-pkg", "pebble"]], ["managed", ["quill"]], ["fennel-lang", ["fennel"]],
        ["editors", ["quill"]], ["aur", ["plume-bin"]]]
      for (const c of cases) {
        field().text = c[0]
        compare(ids(), c[1], c[0])
      }
    }

    // App details

    function test_app_details_show_metadata_and_notes() {
      openApp(app("plume-bin", saved("shared", { display_name: "Plume", source: "AUR", version: "2.1", description: "Writes notes",
        note: "Needs a restart", category_path: ["ai", "desktop"], app_type: "native" })))
      compare(metadata(), { "Status:": "Installed (2.1)", "Category:": "AI / Desktop", "Type:": "Desktop",
        "Package:": "plume-bin", "Source:": "AUR", "Saved:": "\u{F0403} Keep installed (All machines)" })
      for (const text of ["Plume", "Status:", "Installed (2.1)", "Source:", "Writes notes\n\nNeeds a restart"]) verify(!!shown(text), text)
      verify(Qt.colorEqual(shown("\u{F0403} Keep installed (All machines)").color, board.accent))
      verify(!!shown(en.t("appActions")))
    }
    function test_app_source_names() {
      const cases = [[{ default: true }, "Omarchy default"], [{ custom: true }, "Custom launcher"],
        [{ source: "" }, "Arch repository"], [{ source: "AUR" }, "AUR"]]
      for (const c of cases) {
        openApp(app("quill", c[0]))
        compare(metadata()["Source:"], c[1])
      }
    }
    function test_install_command_formats() {
      const cases = [
        [{ installer_kind: "omarchy", route: ["dev-env", "fennel"] }, "omarchy install dev-env fennel"],
        [{ installer_kind: "curated", installer_packages: ["plume", "plume-fonts"] }, "omarchy-pkg-add-curated plume plume-fonts"],
        [{ installer_kind: "package", manual: true, installer_packages: ["quill"] }, "omarchy pkg add quill"],
        [{ installer_kind: "aur", aur: true, installer_packages: ["plume-bin"] }, "yay -Sa plume-bin"]
      ]
      for (const c of cases) {
        openApp(app("quill", Object.assign({ installed: false, description: "A tool" }, c[0])))
        verify(!!shown("A tool\n\nInstall command:\n" + c[1]), c[1])
      }
      openApp(app("quill", { description: "A tool" }))
      verify(!!shown("A tool"))
    }
    function test_install_uninstall_and_repair_run_in_a_terminal() {
      const cases = [
        [app("pebble", { installed: false }), "Install", ["apps", "install", "pebble"]],
        [app("quill"), "Uninstall", ["apps", "remove", "quill"]],
        [launcher("Docs", "web", { default: false, custom: true, change: "Target differs" }), "Restore launcher",
          ["apps", "install", "launcher:Docs"]]
      ]
      for (const c of cases) {
        for (const mouse of [true, false]) {
          fakeHost.closed = false
          Quickshell.detachedCalls = []
          openApp(c[0])
          const count = MockBus.procs.length
          const control = icon(c[1])
          verify(!!control, c[1])
          if (mouse) press(control)
          else {
            board.actionFocus = board.actions.indexOf(c[2][1] === "remove" ? "remove" : c[0].change ? "repair" : "install")
            key(Qt.Key_Return)
          }
          compare(terminalCall(), c[2])
          compare(fakeHost.closed, true)
          compare(MockBus.procs.length, count)
        }
      }
    }
    function test_list_actions_preview_apply_and_create() {
      load(1, 0, inventory())
      compare(board.actions, ["plan", "apply", "create"])
      press(icon("Create launcher"))
      compare(terminalCall(), ["apps", "create"])
      press(icon("Review and apply"))
      compare(terminalCall(), ["apply"])
      press(icon("Preview changes"))
      compare(args(), ["plan"])
      reply([])
      verify(!!shown("Nothing to apply. This machine matches your settings."))
    }
    function test_keep_removed_is_confirmed_then_saved() {
      load(1, 0, inventory())
      board.openAppFolder(["development"])
      press(rowOf("fennel"), 100, 10)
      compare(board.item.name, "fennel")
      press(icon("Pin to keep removed"))
      compare(board.pending.args, ["--yes", "apps", "remember", "fennel", "remove", "shared"])
      verify(!!shown("apps remember fennel remove shared"))
      key(Qt.Key_Escape)
      compare(board.pending, null)
      compare(board.item.name, "fennel")
      board.action("exclude")
      key(Qt.Key_Right)
      key(Qt.Key_Return)
      compare(args(), ["--yes", "apps", "remember", "fennel", "remove", "shared"])
      reply({ preference: "remove" })
      tryVerify(() => args()[0] === "list", 500)
      compare(args(), ["list", "apps", "user"])
      reply(inventory())
      compare(board.item, null)
      compare(board.appPath, ["development"])
      compare(board.list.current.name, "fennel")
    }
    function test_failed_preference_keeps_the_app_open() {
      openApp(app("quill"))
      board.action("keep")
      board.action("confirm")
      replyError({ what: "config.toml changed.", todo: "Try again." })
      tryVerify(() => args()[0] === "list", 500)
      reply([app("quill")])
      verify(!!shown("config.toml changed.") && !!shown("Try again."))
      key(Qt.Key_Escape)
      compare(board.item.name, "quill")
    }
    function test_clear_preference_replaces_the_saved_choice_in_place() {
      const cases = [
        [app("quill", saved("shared")), "\u{F0403}", "Clear Keep installed", ["back", "remove", "forget", "exclude"]],
        [app("quill", { desired: "remove", preference_scope: "shared", preference_scopes: ["shared"] }), "\u{F0404}",
          "Clear Keep removed", ["back", "remove", "keep", "forget"]],
        [extra("plugin", "sample", { desired: "skip", preference_scope: "shared", preference_scopes: ["shared"] }), "\u{F04AD}",
          "Clear Skip install", ["back", "remove", "keep", "forget"]]
      ]
      for (const c of cases) {
        openApp(c[0], c[0].app_type === "plugin" ? 2 : 1)
        compare(board.actions, c[3])
        const clear = find(o => o.visible && o.label === "Clear preference" && o.shortcut !== undefined)
        verify(!!clear)
        compare(clear.icon, c[1])
        compare(clear.tip, c[2])
        verify(Qt.colorEqual(clear.iconColor, board.urgent))
        press(clear)
        compare(board.pending.args.slice(-2), ["forget", "shared"])
      }
      openApp(app("quill", saved("shared")))
      const remove = icon("Uninstall")
      compare(remove.iconColor.a, 0)
    }
    function test_scope_shortcuts_and_filename_tooltips() {
      openApp(app("quill", saved("desktop")))
      compare(board.scope, "desktop")
      compare(button("All machines").tip, "Save preference to config.toml")
      compare(button("Desktop").tip, "Save preference to desktop.toml")
      compare(button("This machine").tip, "Save preference to local.toml")
      compare(button("Desktop").chosen, true)
      board.actionFocus = board.actions.indexOf("exclude")
      key(Qt.Key_Right, Qt.ControlModifier)
      compare(board.scope, "local")
      compare(board.focusedAction, "exclude")
      compare(board.actions, ["back", "remove", "keep", "exclude"])
      key(Qt.Key_Right, Qt.ControlModifier)
      compare(board.scope, "shared")
      key(Qt.Key_Left, Qt.ControlModifier)
      compare(board.scope, "local")
      key(Qt.Key_Left, Qt.ControlModifier)
      compare(board.scope, "desktop")
      press(button("All machines"))
      compare(board.scope, "shared")
      board.action("keep")
      compare(board.pending.args, ["--yes", "apps", "remember", "quill", "install", "shared"])
      compare(button("All machines"), null)
      fakeHost.summary = summary("shared")
      compare(board.scopes, ["shared", "local"])
    }
    function test_scope_row_hides_for_protected_apps() {
      openApp(app("quill", { protected: true }))
      compare(board.actions, ["back"])
      compare(shown("Applies to:"), null)
      verify(!!shown("Protected system package. Manage it directly with pacman if needed."))
      openApp(app("quill", saved("shared", { protected: true })))
      compare(board.actions, ["back", "forget"])
      verify(!!shown("Applies to:"))
      openApp(app("fennel", { package: false }))
      verify(!!shown(en.t("manualUninstallNote") + "\n\n" + en.t("appActions")))
    }

    // Action, metadata, and note rules

    function test_extra_actions_supported_unsupported_active_linked_protected() {
      load(1, 0, [])
      const apps = board.list
      const pref = scope => ({ desired: "install", preference_scope: scope, preference_scopes: [scope] })
      const pinned = launcher("Demo", "web", { default: false, custom: true, desired: "install", preference_scope: "local",
        preference_scopes: ["shared", "local"], preference_actions: { shared: "remove", local: "install" } })
      compare(apps.appActions(pinned, "local"), ["remove", "forget", "exclude"])
      compare(apps.appActions(pinned, "shared"), ["remove", "keep", "forget"])
      compare(apps.appActions(pinned, "desktop"), ["remove", "keep", "exclude"])
      const cases = [
        ["plugin", {}, "shared", ["remove", "keep", "skip"]],
        ["plugin", { installed: false }, "shared", ["install", "keep", "skip"]],
        ["plugin", Object.assign({ installed: false }, pref("shared")), "shared", ["install", "forget", "skip"]],
        ["plugin", pref("shared"), "local", ["remove", "keep", "skip"]],
        ["theme", { active_theme: true, removable: false }, "shared", ["keep", "skip"]],
        ["plugin", { linked: true, removable: false }, "shared", ["keep", "skip"]],
        ["plugin", { protected: true }, "shared", ["keep", "skip"]],
        ["plugin", { supported: false }, "shared", ["remove"]],
        ["plugin", Object.assign({ supported: false }, pref("shared")), "shared", ["remove", "forget"]],
        ["plugin", { supported: false, removable: false }, "shared", []],
        ["theme", { supported: false, removable: false, desired: "skip", preference_scope: "local", preference_scopes: ["local"] },
          "local", ["forget"]]
      ]
      for (const c of cases) compare(apps.appActions(extra(c[0], "sample", c[1]), c[2]), c[3], JSON.stringify(c[1]))
    }
    function test_extra_metadata_rows() {
      const pin = "a".repeat(40)
      openApp(extra("theme", "aurora", saved("shared", { version: "1.2.3", active_theme: true, linked: true, expected_slug: "aurora", pin: pin })), 2)
      compare(metadata(), {
        "Status:": "Installed (1.2.3) · Active theme · Linked checkout",
        "Category:": "Themes", "Type:": "Theme", "Theme:": "aurora",
        "Repository:": "https://github.com/example/aurora", "Pinned:": "a".repeat(12), "Source:": "GitHub",
        "Saved:": "\u{F0403} Keep installed (All machines)"
      })
      openApp(extra("plugin", "sample", { installed: false, url: "", supported: false, unmanaged: true }), 2)
      const plugin = metadata()
      compare(plugin["Status:"], "Not installed")
      compare(plugin["Plugin:"], "sample")
      compare(plugin["Type:"], "Plugin")
      compare(plugin["Repository:"], "Unsupported or missing GitHub remote")
      compare(plugin["Saved:"], "Unmanaged")
      openApp(extra("theme", "folder", { expected_slug: "aurora" }), 2)
      compare(metadata()["Theme:"], "folder (expected folder: aurora)")
    }
    function test_scope_notes_and_drift_lines() {
      openApp(extra("plugin", "sample", saved("shared", { preference_scopes: ["shared", "desktop"], inherited_scope: "desktop",
        inherited_action: "install" })), 2)
      verify(!!shown("Also configured in: Desktop\nClearing All machines reveals Desktop"))
      const apps = board.list
      compare(apps.scopeNotes(extra("plugin", "sample", saved("shared", { inherited_scope: "local", inherited_action: "ignore" }))),
        "Clearing All machines will fall back to ignored in This machine.")
      compare(apps.scopeNotes(extra("plugin", "sample")), "")
      const lines = [
        [{ change: "ahead of pin" }, "ahead of pin"],
        [{ unmanaged: true }, en.t("unmanagedExtraNote")],
        [{ unmanaged: true, supported: false }, en.t("unmanagedUnsupportedNote")],
        [{ installed: false, desired: "install" }, "Keep installed, but not installed here"],
        [{ desired: "skip" }, ""],
        [{}, ""]
      ]
      for (const l of lines)
        compare(apps.driftLine(extra("plugin", "sample", l[0])), l[1] ? warningGlyph + "  " + l[1] : "", JSON.stringify(l[0]))
      compare(apps.driftLine(app("quill", { desired: "remove" })), warningGlyph + "  Keep removed, but still installed here")
      openApp(extra("plugin", "sample", { change: "ahead of pin" }), 2)
      verify(Qt.colorEqual(shown(warningGlyph + "  ahead of pin").color, board.warning))
    }

    // Extras

    function test_extras_filters_and_flat_lists() {
      board.switchTab(2)
      compare(args(), ["list", "extras", "launchers"])
      reply(shortcuts())
      compare(button("Launchers").tip, "Web, TUI, and System launcher shortcuts")
      compare(ids(), ["web", "tui", "system"])
      verify(!!shown("1–3 Views    / Search    Tab Actions"))
      key(Qt.Key_2)
      compare(args(), ["list", "extras", "plugins"])
      reply([extra("plugin", "sample"), extra("plugin", "another")])
      compare(ids(), ["plugin:https://github.com/example/another", "plugin:https://github.com/example/sample"])
      compare(board.browsingAppFolder, false)
      verify(!!shown("another"))
      key(Qt.Key_3)
      compare(args(), ["list", "extras", "themes"])
      reply([extra("theme", "dusk"), extra("theme", "aurora")])
      compare(ids(), ["theme:https://github.com/example/aurora", "theme:https://github.com/example/dusk"])
      const count = MockBus.procs.length
      key(Qt.Key_4)
      compare(MockBus.procs.length, count)
      key(Qt.Key_Backspace)
      compare(board.extrasPath, ["themes"])
      key(Qt.Key_Right, Qt.ControlModifier)
      compare(args(), ["list", "extras", "launchers"])
      reply([])
      verify(!!shown("No extras in this view"))
      board.beginSearch()
      field().text = "zzz"
      verify(!!shown("No matching extras"))
    }
    function test_launcher_folders_open_each_kind() {
      load(2, 0, shortcuts())
      for (const kind of [["web", "Web", "launcher:Docs"], ["tui", "TUI", "launcher:Monitor"], ["system", "System", "launcher:Foot"]]) {
        press(folderOf("launchers/" + kind[0]), 100, 10)
        compare(board.extrasPath, ["launchers", kind[0]])
        compare(ids(), [kind[2]])
        verify(!!shown("Launchers / " + kind[1]))
        key(Qt.Key_Backspace)
        wait(5)
        compare(board.list.current.id, kind[0])
      }
      compare(board.extrasPath, ["launchers"])
      key(Qt.Key_Backspace)
      compare(board.extrasPath, ["launchers"])
      compare(fakeHost.closed, false)
    }
    function test_apps_and_extras_keep_separate_navigation() {
      load(1, 0, inventory())
      board.openAppFolder(["ai"])
      const appList = board.list
      board.tab = 2
      board.extrasPath = ["launchers"]
      board.entries = shortcuts()
      const extrasList = board.list
      verify(appList !== extrasList)
      board.openAppFolder(["launchers", "tui"])
      compare(board.extrasPath, ["launchers", "tui"])
      compare(board.appPath, ["ai"])
      compare(board.appPathHistory.length, 1)
      compare(board.extrasPathHistory.length, 1)
      board.parentAppFolder(true)
      compare(board.extrasForward.length, 1)
      compare(board.appForward.length, 0)
      wait(5)
      board.tab = 1
      board.entries = inventory()
      compare(board.appPath, ["ai"])
      compare(board.extrasPath, ["launchers"])
      compare(board.list, appList)
      compare(ids(), ["desktop", "cli"])
      // Choosing a tab starts both from the top again.
      load(2, 0, shortcuts())
      compare(board.appPath, [])
      compare(board.extrasPath, ["launchers"])
    }
    function test_launcher_detail_rows_and_remove_note() {
      const shortcut = shortcuts()
      openApp(shortcut[2], 2)
      compare(metadata()["Opens:"], "foot")
      compare(metadata()["Command found:"], "No")
      compare(metadata()["Launcher:"], "Foot")
      for (const text of ["Opens:", "foot", "Command found:", "No"]) verify(!!shown(text), text)
      verify(!!shown(removeNote + "\n\n" + en.t("appActions")))
      openApp(shortcut[1], 2)
      compare(metadata()["Opens:"], "pebble")
      compare(metadata()["Command found:"], "Yes")
      verify(!!shown(removeNote + "\n\n" + en.t("appActions")))
      const apps = board.list
      compare(apps.footer(Object.assign({}, shortcut[1], { change: "Target differs" })).indexOf(removeNote), -1)
      compare(apps.footer(Object.assign({}, shortcut[2], { installed: false })).indexOf(removeNote), -1)
      const secret = "https://docs.example/?key=secret"
      openApp(Object.assign({}, shortcut[0], { description: secret }), 2)
      compare(metadata()["Opens:"], "https://docs.example/")
      compare(metadata()["Command found:"], undefined)
      compare(find(o => o.visible && String(o.text || "").indexOf("secret") >= 0), null)
      compare(apps.footer(shortcut[0]).indexOf(removeNote), -1)
      openApp(launcher("Broken", "system", { protected: true }), 2)
      compare(metadata()["Opens:"], undefined)
      compare(metadata()["Command found:"], undefined)
      verify(!!shown("Unrecognized launcher. Review its .desktop file manually before modifying it."))
    }
    function test_theme_rows_show_pin_drift_and_saved_state() {
      load(2, 2, [
        extra("theme", "aurora", saved("shared", { active_theme: true, pin: "b".repeat(40), change: "Installed theme is ahead of pinned commit" })),
        extra("theme", "dusk", { unmanaged: true, linked: true }),
        extra("theme", "moss", { installed: false, desired: "skip", preference_scope: "local", preference_scopes: ["local"] })
      ])
      const name = id => "theme:https://github.com/example/" + id
      compare(glyph(warningGlyph, rowOf(name("aurora"))).tip, "Installed theme is ahead of pinned commit")
      compare(glyph("\u{F0403}", rowOf(name("aurora"))).tip, "Keep installed · All machines")
      compare(glyph(warningGlyph, rowOf(name("dusk"))).tip, "Git install not saved in Omasync")
      compare(glyph(warningGlyph, rowOf(name("moss"))), null)
      compare(glyph("\u{F04AD}", rowOf(name("moss"))).tip, "Skip install · This machine")
      press(rowOf(name("aurora")), 100, 10)
      verify(!!shown("Installed · Active theme"))
      verify(!!shown("b".repeat(12)))
      verify(!!shown(warningGlyph + "  Installed theme is ahead of pinned commit"))
      key(Qt.Key_Escape)
      press(rowOf(name("dusk")), 100, 10)
      verify(!!shown("Installed · Linked checkout"))
      compare(board.extrasPath, ["themes"])
    }
    function test_extras_explain_why_removal_is_unavailable() {
      openApp(extra("theme", "aurora", { removable: false, remove_reason: "Switch themes first.", description: "Calm colors" }), 2)
      compare(board.actions, ["back", "keep", "skip"])
      verify(!!shown("Calm colors\n\nSwitch themes first."))
      verify(!!shown(en.t("appExtraActions")))
      openApp(extra("plugin", "sample", { protected: true }), 2)
      verify(!!shown("Protected checkout. Manage this folder manually."))
    }
    function test_scope_row_hidden_for_unsupported_extras() {
      for (const kind of ["plugin", "theme"]) {
        openApp(extra(kind, "sample", { supported: false }), 2)
        compare(shown("Applies to:"), null)
        verify(!!shown(en.t("unsupportedExtraNote")))
        openApp(extra(kind, "sample"), 2)
        verify(!!shown("Applies to:"))
      }
    }
    function dividers() {
      const out = {}
      for (const o of findAll(o => typeof o.showDivider === "boolean")) out[o.modelData] = o.showDivider
      return out
    }
    function test_skip_action_and_action_row_divider() {
      openApp(extra("plugin", "sample"), 2)
      compare(board.actions, ["back", "remove", "keep", "skip"])
      compare(dividers(), { back: false, remove: false, keep: true, skip: false })
      board.action("skip")
      compare(board.pending.args, ["--yes", "apps", "remember", "plugin:https://github.com/example/sample", "skip", "shared"])
      compare(board.pending.description, "apps remember plugin:https://github.com/example/sample skip shared")
      openApp(extra("plugin", "sample", { installed: false }), 2)
      compare(board.actions, ["back", "install", "keep", "skip"])
      compare(dividers(), { back: false, install: false, keep: true, skip: false })
    }
    function test_extra_remember_preserves_exact_url_casing() {
      const url = "https://github.com/Example/Omarchy-Rose-Theme"
      const base = extra("theme", "omarchy-rose-theme", { name: "theme:" + url.toLowerCase(), url: url, spec: url, unmanaged: true,
        preference_scope: "shared", preference_scopes: ["shared"] })
      for (const c of [["keep", "install", "skip"], ["skip", "skip", "install"], ["forget", "forget", "skip"]]) {
        openApp(Object.assign({}, base, { desired: c[2] }), 2)
        verify(board.actions.indexOf(c[0]) >= 0, "action missing: " + c[0])
        compare(board.actions.indexOf(c[2] === "install" ? "keep" : "skip"), -1)
        board.action(c[0])
        compare(board.pending.args, ["--yes", "apps", "remember", "theme:" + url, c[1], "shared"])
        verify(board.pending.description.indexOf("theme:" + url) >= 0, board.pending.description)
      }
    }
  }
}

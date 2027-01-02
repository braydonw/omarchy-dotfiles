import QtQuick
import QtTest
import Quickshell
import Quickshell.Io
import qs.Commons

Item {
  id: root
  width: 526; height: 484

  QtObject {
    id: fakeHost
    property string executable: "/fake/omasync"
    property bool fetching: false
    property bool closed: false
    property var glyphs: ({})
    signal summaryAboutToChange()
    property var summary: ({ ready: true, configured: true, branch: "main", upstream: "origin/main",
      profile: "desktop", ahead: 0, behind: 0, checked: 1700000000, files: [] })
    function refresh() {}
    function close() { closed = true }
  }
  Translations { id: en }
  Dashboard { id: board; anchors.fill: parent; host: fakeHost; strings: en }

  PanelCase {
    name: "Launchers"
    dash: board
    host: fakeHost
    words: en
    // The staged directory stands in for the home directory and holds the preview images.
    readonly property string home: String(Qt.resolvedUrl(".")).replace(/^file:\/\//, "").replace(/\/$/, "")
    readonly property string installedIcon: ".local/share/icons/hicolor/256x256/apps/demo.png"
    readonly property string themeIcon: ".local/state/omarchy/current/icons/demo.png"

    function launcherRow() {
      return {
        name: "launcher:Demo", display_name: "Demo", category_path: ["launchers", "web"], app_type: "web",
        installed: true, custom: true, unmanaged: true, protected: false, desired: "", preference_scope: "",
        preference_scopes: [], description: "https://example.org/", launch_target: "https://example.org/",
        definition_id: "shown", change: "", installer_kind: "custom_launcher", route: [], default: false, source: "",
        package: false,
        icon_options: {
          image_id: "image", current: "demo", default: "web-browser", active_set: "papercraft",
          existing: { available: true, image: true, preview: installedIcon },
          suggestions: [
            { name: "demo", source: "user", active: true, preview: themeIcon },
            { name: "alpha", source: "built-in", active: true, preview: "" },
            { name: "beta", source: "user", active: false, preview: "" }
          ]
        }
      }
    }
    function savedRow(fields) {
      const row = launcherRow()
      row.unmanaged = false
      row.desired = "install"
      row.preference_scope = "shared"
      row.preference_scopes = ["shared"]
      row.preference_actions = { shared: "install" }
      row.icon_options.current = "demo.png"
      row.icon_options.mode = "existing"
      return Object.assign(row, fields || {})
    }
    function openRow(row) {
      board.switchTab(2)
      reply([row])
      board.openRow(row)
      wait(5)
    }
    function button(label) { return find(o => o.visible && o.label === label && o.shortcut !== undefined) }
    function icon(tip) { return find(o => o.visible && o.icon && (o.tip || o.label) === tip) }
    function field() { return find(o => o.visible && o.maximumLength === 101) }
    function previewImage() { return find(o => o.fillMode !== undefined && o.sourceSize !== undefined) }
    function suggestions() { return board.launcherSuggestions(board.item).map(s => s.name) }
    function typeText(text) { for (const ch of text) keyClick(ch) }
    // New buttons overlap until the next layout pass, so wait for it before clicking.
    function press(target, x, y, mouseButton) {
      for (let item = target; item && item !== root; item = item.parent) tryVerify(() => !isPolishScheduled(item))
      mouseClick(target, x, y, mouseButton || Qt.LeftButton)
    }
    // Answer the review request with what the selected scope would save.
    function review(fields) {
      const dry = args()
      compare(dry[0], "--dry-run")
      reply(Object.assign({
        action: "launcher-remember", name: "Demo", preference: dry[4], icon_mode: dry[7] || "", icon: "demo",
        definition_id: "shown", image_id: "image", launch_target: "https://example.org/", review_token: "token"
      }, fields || {}))
      return dry.slice(1)
    }
    function reviewed(args) { return ["--yes", "--expect-review", "token"].concat(args) }
    function remember(scope, tail) { return ["apps", "remember", "launcher:Demo", "install", scope, "--icon"].concat(tail) }

    function init() {
      MockBus.reset()
      Quickshell.envVars = { HOME: home }
      Quickshell.iconLookups.length = 0
      Quickshell.iconPaths = { "web-browser": home + "/system/web-browser.png",
        "utilities-terminal": "file://" + home + "/system/utilities-terminal.png" }
      fakeHost.closed = false
      mouseMove(root, 1, 1)
      board.resetPanel()
    }
    function cleanup() {
      board.composing = false
      drain()
    }

    // Saving an unmanaged launcher

    function test_adoption_actions_metadata_and_notes() {
      const row = launcherRow()
      openRow(row)
      const view = board.list
      compare(view.isAdoptableLauncher(row), true)
      compare(board.actions, ["back", "remove", "save", "exclude"])
      compare(board.focusedAction, "save")
      const rows = {}
      for (const r of view.metadataRows(row)) rows[r.label] = r.value
      compare(rows["Saved:"], "Unmanaged")
      compare(view.driftLine(row), "\u{F0026}  Not saved in any Omasync config. Choose an icon and scope, then select Keep installed.")
      compare(view.footer(row).indexOf("Removing this shortcut"), -1)
      verify(!!shown("Choose an icon and scope, then select Keep installed."))
      verify(!!shown("Web app · https://example.org/"))
      verify(!!shown("Icon:"))
      compare(icon("Pin launcher with chosen icon").enabled, true)
      for (const mode of [["Existing", "Capture installed icon or keep current"], ["Themed", "Use an Omarchy theme icon name"],
          ["Default", "Use default web or terminal icon"]])
        compare(button(mode[0]).tip, mode[1])
      const plain = launcherRow()
      plain.icon_options = undefined
      compare(view.appActions(plain, "shared"), ["remove", "keep", "exclude"])
      const tui = launcherRow()
      tui.app_type = "tui"
      compare(view.footer(tui), "Removing this shortcut does not uninstall the app.\n\n" +
        "Choose an icon and scope, then select Keep installed.")
    }
    function test_icon_modes_switch_notes_and_previews() {
      openRow(launcherRow())
      const image = previewImage()
      compare(board.launcherIconMode, "existing")
      compare(board.launcherIconName, "demo")
      compare(button("Existing").chosen, true)
      compare(field(), null)
      verify(!!shown("Copies the installed icon image when available, otherwise keeps demo."))
      compare(String(image.source), "file://" + home + "/" + installedIcon)
      tryCompare(image, "status", Image.Ready)
      tryCompare(image, "visible", true)
      compare(shown("N/A"), null)

      press(button("Themed"))
      compare(board.launcherIconMode, "theme")
      compare(button("Themed").chosen, true)
      compare(button("Existing").chosen, false)
      verify(!!field())
      verify(!!shown("Theme icon name without .png"))
      verify(!!shown("Saves the theme icon name in your configuration."))
      verify(!!shown("Active icon set: papercraft"))
      verify(!!shown("Suggestions:"))
      compare(String(image.source), "file://" + home + "/" + themeIcon)
      tryCompare(image, "status", Image.Ready)

      press(button("Default"))
      compare(board.launcherIconMode, "default")
      compare(field(), null)
      compare(shown("Suggestions:"), null)
      verify(!!shown("Saves no icon and uses web-browser."))
      compare(String(image.source), "file://" + home + "/system/web-browser.png")
      tryCompare(image, "status", Image.Ready)
      press(button("Existing"))
      compare(board.launcherIconMode, "existing")
    }
    function test_default_preview_uses_the_system_icon_lookup() {
      openRow(launcherRow())
      press(button("Default"))
      compare(Quickshell.iconLookups[Quickshell.iconLookups.length - 1], ["web-browser", true])
      key(Qt.Key_Escape)
      const tui = launcherRow()
      tui.app_type = "tui"
      tui.icon_options.default = "utilities-terminal"
      openRow(tui)
      press(button("Default"))
      compare(Quickshell.iconLookups[Quickshell.iconLookups.length - 1], ["utilities-terminal", true])
      compare(String(previewImage().source), "file://" + home + "/system/utilities-terminal.png")
      const odd = launcherRow()
      odd.icon_options.default = "unknown-default"
      compare(board.launcherPreviewSource(odd), "")
      Quickshell.iconPaths = ({})
      openRow(launcherRow())
      press(button("Default"))
      verify(!!shown("N/A"), "N/A fallback label missing")
      compare(previewImage().visible, false)
    }
    function test_hovering_the_preview_says_whether_it_loaded() {
      openRow(launcherRow())
      const image = previewImage()
      tryCompare(image, "status", Image.Ready)
      const box = image.parent
      const hint = find(o => o.hot !== undefined && o.message !== undefined, box)
      mouseMove(box, 10, 10)
      tryCompare(hint, "visible", true)
      compare(hint.text, "Preview")
      mouseMove(root, 1, 1)
      board.launcherIconMode = "theme"
      board.launcherIconName = "alpha"
      verify(!!shown("N/A"))
      mouseMove(box, 10, 10)
      tryCompare(hint, "visible", true)
      compare(hint.text, "No preview available")
    }
    function test_saving_each_icon_mode() {
      const modes = [
        ["Themed", ["theme", "--icon-name", "demo"]],
        ["Default", ["default"]],
        ["Existing", ["existing"]]
      ]
      openRow(launcherRow())
      board.setScope("local")
      for (const mode of modes) {
        press(button(mode[0]))
        press(icon("Pin launcher with chosen icon"))
        compare(args(), ["--dry-run"].concat(remember("local", mode[1])))
        review()
        compare(board.pending.args, reviewed(remember("local", mode[1])))
        verify(!!shown(remember("local", mode[1]).join(" ")))
        verify(!!shown("Opens: https://example.org/\nIcon: demo"))
        key(Qt.Key_Escape)
        compare(board.pending, null)
        compare(board.item.name, "launcher:Demo")
      }
    }
    function test_confirmed_save_refreshes_and_offers_to_stage_the_icon() {
      openRow(launcherRow())
      board.action("save")
      review()
      key(Qt.Key_Right)
      key(Qt.Key_Return)
      compare(args(), reviewed(remember("shared", ["existing"])))
      reply({ preference: "install", track_icon: ".config/omasync/icons/demo.png" })
      verify(!!shown("Preference saved. Stage this icon for the next checkpoint?\n\n.config/omasync/icons/demo.png"))
      compare(board.pending.args, ["add", "--", ".config/omasync/icons/demo.png"])
      key(Qt.Key_Escape)
      compare(board.pending, null)
      tryVerify(() => args()[0] === "list", 500)
      compare(args(), ["list", "extras", "launchers"])
      reply([savedRow()])
      compare(board.item, null)

      openRow(launcherRow())
      board.action("save")
      review()
      board.action("confirm")
      reply({ preference: "install", track_icon: ".config/omasync/icons/demo.png" })
      board.action("confirm")
      compare(args(), ["add", "--", ".config/omasync/icons/demo.png"])
    }
    function test_keep_removed_is_reviewed_too() {
      openRow(launcherRow())
      press(icon("Pin to keep removed"))
      compare(args(), ["--dry-run", "apps", "remember", "launcher:Demo", "remove", "shared"])
      review()
      compare(board.pending.args, reviewed(["apps", "remember", "launcher:Demo", "remove", "shared"]))
    }
    function test_without_an_installed_image_the_theme_icon_is_offered() {
      const row = launcherRow()
      row.icon_options.existing.available = false
      row.icon_options.current = "demo.png"
      openRow(row)
      compare(button("Existing").enabled, false)
      compare(board.launcherIconMode, "theme")
      compare(board.launcherIconName, "demo")
      press(button("Existing"))
      compare(board.launcherIconMode, "theme")
    }

    // Searching theme icons

    function test_suggestions_show_their_source_and_toggle() {
      openRow(launcherRow())
      press(button("Themed"))
      compare(suggestions(), ["demo", "alpha", "beta"])
      compare(button("demo").tip, "User template\nClick again to restore previous filter")
      compare(button("demo").chosen, true)
      compare(button("alpha").tip, "Built-in template")
      press(button("demo"))
      compare(board.launcherIconName, "")
      compare(icon("Pin launcher with chosen icon").enabled, false)
      press(button("beta"))
      compare(board.launcherIconName, "beta")
      verify(!!shown("This template is missing from papercraft. Choose another icon or add the template."))
      compare(icon("Pin launcher with chosen icon").enabled, true)
    }
    function test_typing_filters_suggestions_and_names_the_icon() {
      openRow(launcherRow())
      press(button("Themed"))
      press(field(), 20, 10)
      compare(field().activeFocus, true)
      typeText("al")
      compare(board.launcherIconFilter, "al")
      compare(board.launcherIconName, "al")
      compare(suggestions(), ["alpha"])
      compare(button("demo"), null)
      press(button("alpha"))
      compare(board.launcherIconName, "alpha")
      compare(board.launcherIconFilter, "al")
      compare(field().text, "al")
      press(button("alpha"))
      compare(board.launcherIconName, "")
      compare(suggestions(), ["alpha"])
      press(field(), 20, 10)
      typeText("zz")
      compare(suggestions(), [])
      compare(shown("Suggestions:"), null)
      compare(board.canSaveLauncher(), true)
      typeText(".png")
      compare(board.canSaveLauncher(), false)
      const count = MockBus.procs.length
      board.action("save")
      compare(MockBus.procs.length, count)
    }
    function test_clear_button_restores_every_suggestion() {
      openRow(launcherRow())
      press(button("Themed"))
      const input = field()
      const clear = find(o => o.parent === input && o.Accessible.name === "Clear text", input)
      verify(!!clear)
      compare(clear.visible, false)
      press(input, 20, 10)
      typeText("alpha")
      compare(clear.visible, true)
      press(clear)
      compare(input.text, "")
      compare(input.activeFocus, true)
      compare(clear.visible, false)
      compare(board.launcherIconFilter, "")
      compare(board.launcherIconName, "")
      compare(suggestions(), ["demo", "alpha", "beta"])
      compare(board.canSaveLauncher(), false)
    }
    function test_keys_leave_the_icon_search_without_leaving_the_launcher() {
      openRow(launcherRow())
      press(button("Themed"))
      for (const k of [Qt.Key_Escape, Qt.Key_Return, Qt.Key_Tab]) {
        press(field(), 20, 10)
        compare(field().activeFocus, true)
        key(k)
        compare(field().activeFocus, false)
        compare(board.item.name, "launcher:Demo")
        compare(board.launcherIconMode, "theme")
        compare(board.actionFocus, -1)
      }
      key(Qt.Key_Escape)
      compare(board.item, null)
    }

    // Changing a saved launcher's icon

    function test_change_icon_actions_follow_the_selected_scope() {
      board.switchTab(2)
      reply([])
      const view = board.list
      let row = savedRow()
      compare(view.appActions(row, "shared"), ["remove", "forget", "exclude", "changeIcon"])
      compare(view.appActions(row, "local"), ["remove", "keep", "exclude", "changeIcon"])
      compare(view.iconScopeNote(row, "shared"), "Saves the icon for All machines.")
      compare(view.iconScopeNote(row, "local"), "No entry for This machine yet. Saving creates one there.")
      // A machine-only entry must not reach a shared scope.
      row = savedRow({ preference_scope: "local", preference_scopes: ["shared", "local"],
        preference_actions: { shared: "install", local: "install" } })
      compare(view.appActions(row, "shared").indexOf("changeIcon"), -1)
      verify(view.appActions(row, "local").indexOf("changeIcon") > 0)
      compare(view.iconScopeNote(row, "shared"),
        "An entry for This machine overrides this launcher. Select that scope, or clear its entry first.")
      // A profile entry still decides this machine after the shared icon changes.
      row = savedRow({ preference_scope: "desktop", preference_scopes: ["shared", "desktop"],
        preference_actions: { shared: "install", desktop: "install" } })
      compare(view.iconScopeNote(row, "shared"), "Saves the icon for All machines. This machine uses the entry for Desktop.")
      // Saving an icon would turn Keep removed into Keep installed.
      row = savedRow({ preference_scope: "desktop", preference_scopes: ["shared", "desktop"],
        preference_actions: { shared: "remove", desktop: "install" } })
      compare(view.appActions(row, "shared").indexOf("changeIcon"), -1)
      compare(view.iconScopeNote(row, "shared"), "Kept removed for All machines. Select another scope.")
      compare(view.canChangeIcon(savedRow({ desired: "remove" }), "shared"), false)
      compare(view.canChangeIcon(savedRow({ protected: true }), "shared"), false)
      compare(view.canChangeIcon(launcherRow(), "shared"), false)
    }
    function test_change_icon_on_saved_web_and_tui_launchers() {
      for (const kind of ["web", "tui"]) {
        openRow(savedRow({ app_type: kind, category_path: ["launchers", kind] }))
        compare(board.actions, ["back", "remove", "forget", "exclude", "changeIcon"])
        compare(button("Themed"), null)
        press(icon("Change icon"))
        compare(board.actions, ["back", "save"])
        compare(board.focusedAction, "save")
        verify(!!icon("Save icon to selected scope"))
        compare(board.actionLabel("save"), "Save icon")
        compare(board.launcherIconMode, "existing")
        verify(!!shown("Saves the icon for All machines."))
        press(button("This machine"))
        verify(!!shown("No entry for This machine yet. Saving creates one there."))
        press(button("All machines"))
        press(button("Themed"))
        press(button("alpha"))
        key(Qt.Key_Tab)
        board.actionFocus = 1
        key(Qt.Key_Return)
        const saveArgs = remember("shared", ["theme", "--icon-name", "alpha"])
        compare(args(), ["--dry-run"].concat(saveArgs))
        review({ icon: "alpha", removed_icons: [".config/omasync/icons/demo.png"], replaced_icons: [".local/demo.png"] })
        compare(board.pending.args, reviewed(saveArgs))
        verify(!!shown("Opens: https://example.org/\nIcon: alpha\nDeletes icon: ~/.config/omasync/icons/demo.png\n" +
          "Replaces installed icon: ~/.local/demo.png"))
        // Back leaves the review, then the picker, then the details.
        key(Qt.Key_Escape)
        compare(board.launcherIconEditing, true)
        compare(board.launcherIconName, "alpha")
        key(Qt.Key_Escape)
        compare(board.launcherIconEditing, false)
        compare(board.item.name, "launcher:Demo")
        board.action("changeIcon")
        press(board, 250, 450, Qt.BackButton)
        compare(board.launcherIconEditing, false)
        key(Qt.Key_Escape)
        compare(board.item, null)
      }
    }
    function test_change_icon_preselects_the_current_choice_and_blocks_other_scopes() {
      let row = savedRow()
      row.icon_options.mode = "default"
      row.icon_options.current = ""
      openRow(row)
      board.action("changeIcon")
      compare(board.launcherIconMode, "default")
      compare(board.canSaveLauncher(), true)

      row = savedRow({ preference_scope: "local", preference_scopes: ["local"], preference_actions: { local: "install" } })
      row.icon_options.mode = "theme"
      row.icon_options.current = "demo"
      // Only the first row carries the shared suggestion list.
      row.icon_options.suggestions = []
      openRow(row)
      board.entries = [savedRow(), row]
      board.action("changeIcon")
      compare(board.scope, "local")
      compare(board.launcherIconMode, "theme")
      compare(board.launcherIconName, "demo")
      compare(suggestions().length, 3)
      compare(board.canSaveLauncher(), true)
      press(button("All machines"))
      compare(board.canSaveLauncher(), false)
      compare(icon("Save icon to selected scope").enabled, false)
      const count = MockBus.procs.length
      board.action("save")
      compare(MockBus.procs.length, count)
      board.item = null
      compare(board.launcherIconEditing, false)
    }
    function test_every_custom_launcher_clear_is_reviewed() {
      openRow(savedRow())
      press(icon("Clear Keep installed"))
      compare(board.pending, null)
      review({ definition_id: "another entry" })
      compare(board.pending.args, reviewed(["apps", "remember", "launcher:Demo", "forget", "shared"]))
      compare(board.pending.notes.length, 2)
      // An unrecognized shortcut has no icon choices, but its saved PNG can still be deleted.
      const row = savedRow({ protected: true })
      delete row.icon_options
      openRow(row)
      compare(board.actions, ["back", "forget"])
      board.action("forget")
      review({ removed_icons: [".config/omasync/icons/demo.png"] })
      compare(board.pending.notes,
        ["Opens: https://example.org/", "Icon: demo", "Deletes icon: ~/.config/omasync/icons/demo.png"])
    }
    function test_saving_something_else_than_shown_is_refused() {
      const differs = "All machines would save a different target or icon than the one shown."
      const cases = [
        ["existing", { definition_id: "another target" }, differs],
        ["existing", { image_id: "another image" }, differs],
        ["theme", { definition_id: "another target" }, differs],
        ["existing", { review_token: "" }, "Preview response is missing a review token. Preview again."]
      ]
      for (const c of cases) {
        openRow(savedRow())
        board.action("changeIcon")
        board.launcherIconMode = c[0]
        board.launcherIconName = "alpha"
        board.action("save")
        review(c[1])
        compare(board.pending, null)
        verify(!!shown(c[2]), JSON.stringify(c[1]))
        key(Qt.Key_Escape)
        compare(board.launcherIconEditing, true)
      }
      // The image only matters when it is the one being saved.
      board.launcherIconMode = "theme"
      board.action("save")
      review({ image_id: "" })
      verify(!!board.pending)
      openRow(savedRow())
      board.setScope("local")
      board.action("exclude")
      review({ definition_id: "another target" })
      compare(board.pending, null)
      verify(!!shown("This machine would save a different target or icon than the one shown."))
      verify(!!shown(en.t("launcherDiffersTodo")))
    }
    function test_failed_preview_returns_to_the_picker() {
      openRow(savedRow())
      board.action("changeIcon")
      board.action("save")
      replyError({ what: "Icon not found.", todo: "Choose another icon." })
      verify(!!shown("Icon not found.") && !!shown("Choose another icon."))
      compare(board.previewContext, null)
      key(Qt.Key_Escape)
      compare(board.launcherIconEditing, true)
    }

    // Leaving while a preview loads

    function test_changing_the_scope_or_icon_drops_a_running_preview() {
      const changes = [
        () => press(button("This machine")),
        () => press(button("Default")),
        () => press(button("beta"))
      ]
      for (let i = 0; i < changes.length; i++) {
        openRow(savedRow())
        board.action("changeIcon")
        press(button("Themed"))
        press(button("alpha"))
        board.action("save")
        changes[i]()
        compare(board.previewContext, null)
        review()
        compare(board.pending, null, "late reply confirmed for case " + i)
        compare(board.problem, "")
        // Saving again reviews the new choice.
        board.action("save")
        const saved = review()
        compare(board.pending.args, reviewed(saved))
        compare(saved[4], i === 0 ? "local" : "shared")
        compare(saved[6], i === 1 ? "default" : "theme")
        if (i === 2) compare(saved[8], "beta")
      }
    }
    function test_leaving_while_a_preview_loads_never_confirms_later() {
      const ways = [
        () => key(Qt.Key_Escape),
        () => press(icon("Back")),
        () => press(board, 250, 450, Qt.BackButton)
      ]
      for (const leave of ways) {
        for (const editing of [false, true]) {
          openRow(editing ? savedRow() : launcherRow())
          if (editing) board.action("changeIcon")
          board.action("save")
          compare(board.busy, true)
          leave()
          review()
          compare(board.pending, null)
          compare(board.problem, "")
          compare(board.previewContext, null)
          // Leaving the picker shows the details again. Leaving the details closes them.
          compare(board.launcherIconEditing, false)
          compare(!!board.item, editing)
        }
      }
    }
    function test_switching_tabs_while_a_preview_loads_never_confirms_later() {
      openRow(launcherRow())
      board.action("save")
      board.switchTab(4)
      review()
      tryVerify(() => args()[0] === "info", 500)
      reply({ profile: "desktop", profiles: ["desktop", "shared"], defaults: [] })
      compare(board.tab, 4)
      compare(board.pending, null)
    }

    // The same clear button serves the commit message

    function test_generated_message_does_not_undo_a_clear() {
      const review = find(o => o.startEdits !== undefined)
      const files = [{ name: "a", code: " M" }]
      review.begin(files, [], files)
      board.composing = true
      wait(5)
      const message = find(o => o.maximumLength === 200 && o.visible)
      const generator = find(o => o.maxStdoutBytes !== undefined, review)
      verify(!!message && !!generator)
      const generated = text => generator.succeeded(text, { reqId: review.genRequestId })
      review.genPicked = review.picked.slice()
      review.startEdits = review.edits
      generated("First")
      compare(message.text, "First")
      review.startEdits = review.edits
      message.forceActiveFocus()
      message.clearText()
      compare(message.text, "")
      generated("Second")
      compare(message.text, "")
    }
  }
}

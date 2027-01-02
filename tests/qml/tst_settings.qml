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
    property int refreshCount: 0
    property var glyphs: ({})
    signal summaryAboutToChange()
    property var summary: ({ files: [] })
    function refresh() { refreshCount += 1 }
    function close() { closed = true }
  }
  Translations { id: en }
  Dashboard { id: board; anchors.fill: parent; host: fakeHost; strings: en }

  PanelCase {
    name: "Settings"
    dash: board
    host: fakeHost
    words: en

    function summary(profile) {
      return { ready: true, configured: true, branch: "main", upstream: "origin/main", profile: profile,
        ahead: 0, behind: 0, checked: 1700000000, files: [] }
    }
    function info(more) {
      return Object.assign({
        profile: "desktop",
        profiles: ["desktop", "laptop", "studio", "shared"],
        model: "opencode/quill-free",
        defaultModel: false,
        checks: "1h",
        sharedChecks: "1h",
        defaults: defaults()
      }, more || {})
    }
    function defaults() {
      return [
        { name: "browser", current: "fennel", saved: "fennel", scope: "desktop", state: "saved" },
        { name: "terminal", current: "pebble", saved: "", scope: "", state: "unsaved", review_token: "t-terminal" },
        { name: "editor", current: "quill", saved: "plain", scope: "local", state: "changed", review_token: "t-editor" },
        { name: "dictation", current: "", saved: "", scope: "", state: "unset" },
        { name: "agent", current: "odd.desktop", saved: "", scope: "", state: "unsupported" }
      ]
    }
    function settings() { return board.list }
    function row(key, name) {
      return find(o => o.headingHeight === 19 && o.entry && o.entry.key === key && (name === undefined || o.entry.name === name))
    }
    function button(label) { return find(o => o.visible && o.label === label && o.shortcut !== undefined) }
    function click(target) { press(target, target.width / 2, target.height - 10) }
    function focusRow(key, name) {
      const index = settings().model.findIndex(r => r.key === key && (name === undefined || r.name === name))
      verify(index >= 0, key + " " + name)
      settings().currentIndex = index
    }
    function enter(key_, name) { focusRow(key_, name); key(Qt.Key_Return) }
    function terminalCall() {
      const calls = Quickshell.detachedCalls
      return calls.length ? calls[calls.length - 1] : null
    }
    function terminalArgs(args) { return ["xdg-terminal-exec", "-e", "/fake/omasync", "--terminal"].concat(args) }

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
      board.models = ({})
      board.info = ({})
      mouseMove(root, 1, 1)
      board.resetPanel()
      board.switchTab(4)
      compare(args(), ["info"])
      reply(info())
    }
    function cleanup() { drain() }

    // The top level

    function test_sections_rows_and_notes() {
      const expected = [
        ["profiles", "Machine profile", "Desktop", "Configuration"],
        ["settingsFiles", "Settings files", "Shared · Profiles · Local", ""],
        ["defaultApps", "Default apps", "2 not saved", ""],
        ["models", "Commit message model", "quill-free", "Checkpoints and sync"],
        ["checks", "Check remote for updates", "Every hour", ""],
        ["doctor", "Check repository", "", "Maintenance"],
        ["audit", "Check Omarchy updates", "", ""],
        ["openSetup", "Setup wizard", "", ""]
      ]
      compare(settings().model.map(r => r.key), expected.map(e => e[0]))
      for (const e of expected) {
        const item = row(e[0])
        verify(!!item, e[0])
        verify(!!shown(e[1], item), e[1])
        if (e[2]) verify(!!shown(e[2], item), e[2])
        compare(item.heading, e[3])
        verify(!!shown("›", item), "chevron missing on " + e[0])
      }
      compare(board.actions, ["plan", "apply"])
    }
    function test_rows_work_before_the_settings_load() {
      board.info = ({})
      compare(row("profiles").entry.note, "Desktop")
      compare(row("defaultApps").entry.note, "")
      compare(row("models").entry.note, "")
      compare(row("checks").entry.note, "Every 30 minutes")
      enter("profiles")
      compare(settings().model.map(r => r.name), ["desktop"])
    }
    function test_default_app_summary_covers_each_result() {
      const saved = defaults()[0]
      const unset = defaults()[3]
      const unknown = { name: "agent", current: "", saved: "", scope: "", state: "unknown" }
      const cases = [
        [[saved, saved], "All saved"],
        [[saved, unset], "Nothing to save"],
        [[saved, unknown], "Could not check"],
        [[saved, unknown, defaults()[1]], "1 not saved"],
        [[], ""]
      ]
      for (const c of cases) {
        board.info = info({ defaults: c[0] })
        compare(row("defaultApps").entry.note, c[1])
      }
    }
    function test_arrows_enter_backspace_and_escape() {
      compare(settings().currentIndex, 0)
      key(Qt.Key_Down)
      compare(settings().currentIndex, 1)
      key(Qt.Key_Up); key(Qt.Key_Up)
      compare(settings().currentIndex, 0)
      for (let i = 0; i < 12; i++) key(Qt.Key_Down)
      compare(settings().currentIndex, 7)
      enter("checks")
      compare(settings().group, "checks")
      compare(board.actions, ["back"])
      key(Qt.Key_Escape)
      compare(settings().group, "")
      compare(fakeHost.closed, false)
      // Backspace only climbs folders and checkpoints, so Settings ignores it.
      enter("checks")
      key(Qt.Key_Backspace)
      compare(settings().group, "checks")
      key(Qt.Key_Escape)
      key(Qt.Key_Backspace)
      compare(fakeHost.closed, false)
      key(Qt.Key_Escape)
      compare(fakeHost.closed, true)
    }
    function test_slash_does_not_start_a_search() {
      key(Qt.Key_Slash)
      compare(board.searching, false)
    }
    function test_back_button_returns_from_every_group() {
      for (const group of ["profiles", "settingsFiles", "defaultApps", "checks"]) {
        click(row(group))
        compare(settings().group, group)
        press(button("Back"))
        compare(settings().group, "")
      }
    }
    function test_mouse_back_and_forward_buttons() {
      enter("settingsFiles")
      press(board, 250, 250, Qt.BackButton)
      compare(settings().group, "")
      press(board, 250, 250, Qt.ForwardButton)
      compare(settings().group, "settingsFiles")
      press(board, 250, 250, Qt.BackButton)
      press(board, 250, 250, Qt.BackButton)
      compare(fakeHost.closed, false)
    }
    function test_refresh_reloads_and_keeps_the_row() {
      focusRow("checks")
      key(Qt.Key_R)
      compare(args(), ["info"])
      reply(info({ checks: "4h", sharedChecks: "4h" }))
      compare(settings().current.key, "checks")
      compare(row("checks").entry.note, "Every 4 hours")
    }
    function test_failed_settings_read_keeps_the_tab_usable() {
      key(Qt.Key_R)
      replyError({ what: "Cannot read config.toml.", todo: "Fix line 3." })
      verify(!!shown("Cannot read config.toml."))
      verify(!!shown("Fix line 3."))
      key(Qt.Key_Escape)
      verify(board.browsing)
      compare(settings().model.length, 8)
    }

    // Settings files

    function test_settings_files_list_every_layer_with_its_path() {
      click(row("settingsFiles"))
      verify(!!shown("Settings files", settings()))
      verify(!!shown("Open the shared settings, a profile, or this machine’s local settings in your editor. " +
        "Local settings override the profile, and the profile overrides shared settings."))
      const expected = [
        ["shared", "Shared settings", "config.toml", "~/.config/omasync/config.toml"],
        ["desktop", "Desktop settings", "desktop.toml", "~/.config/omasync/profiles/desktop.toml"],
        ["laptop", "Laptop settings", "laptop.toml", "~/.config/omasync/profiles/laptop.toml"],
        ["studio", "studio settings", "studio.toml", "~/.config/omasync/profiles/studio.toml"],
        ["local", "Local settings", "local.toml", "~/.config/omasync/local.toml"]
      ]
      compare(settings().model.map(r => r.name), expected.map(e => e[0]))
      for (const e of expected) {
        const item = row("edit", e[0])
        compare(shown(e[1], item).tip, e[3])
        compare(shown(e[2], item).tip, e[3])
      }
    }
    function test_hovering_a_settings_file_shows_its_full_path() {
      enter("settingsFiles")
      const label = shown("Shared settings", row("edit", "shared"))
      const hint = find(o => o.hot !== undefined && o.message !== undefined, label)
      mouseMove(label, 10, 5)
      tryCompare(hint, "visible", true)
      compare(hint.text, "~/.config/omasync/config.toml")
    }
    function test_settings_files_open_in_the_editor() {
      const opens = [["shared", r => key(Qt.Key_Return)], ["laptop", r => click(r)], ["local", r => key(Qt.Key_Enter)]]
      for (const open of opens) {
        board.info = info()
        settings().show("settingsFiles")
        focusRow("edit", open[0])
        open[1](row("edit", open[0]))
        compare(args(), ["edit", open[0]])
        reply({ opened: true })
        tryVerify(() => args()[0] === "info", 500)
        reply(info())
        compare(settings().group, "settingsFiles")
        compare(settings().current.name, open[0])
      }
      compare(fakeHost.closed, false)
    }
    function test_editor_failure_is_shown() {
      enter("settingsFiles")
      enter("edit", "local")
      replyError({ what: "Choose an existing file." })
      tryVerify(() => args()[0] === "info", 500)
      reply(info())
      verify(!!shown("Choose an existing file."))
      key(Qt.Key_Escape)
      compare(settings().group, "settingsFiles")
    }

    // Default apps

    function test_default_apps_compare_each_kind() {
      click(row("defaultApps"))
      verify(!!shown("Compare Omarchy’s default apps with your settings. Select one that is not saved to save it. " +
        "Review and apply sets the saved apps."))
      const expected = [
        ["browser", "Browser", "fennel", "Saved in ~/.config/omasync/profiles/desktop.toml", true],
        ["terminal", "Terminal", "pebble · not saved", "", false],
        ["editor", "Editor", "quill · plain saved", "", false],
        ["dictation", "Dictation", "Not set", "", true],
        ["agent", "Agent", "odd.desktop", "Omarchy cannot set odd.desktop by name, so it cannot be saved.", true]
      ]
      for (const e of expected) {
        const item = row("default", e[0])
        verify(!!shown(e[1], item), e[1])
        compare(shown(e[2], item).tip, e[3])
        compare(!!item.entry.fixed, e[4])
        compare(!!shown("›", item), !e[4])
      }
      board.info = info({ defaults: [{ name: "agent", current: "", saved: "", scope: "", state: "unknown" }] })
      verify(!!shown("Could not check", row("default", "agent")))
    }
    function test_saving_a_changed_default_carries_its_review_token() {
      enter("defaultApps")
      enter("default", "editor")
      verify(!!shown("Confirm this operation?"))
      verify(!!shown("Save quill as the editor in ~/.config/omasync/local.toml?"))
      verify(!!shown("To go back to plain, cancel and choose Review and apply."))
      compare(board.actions, ["cancel", "confirm"])
      key(Qt.Key_Tab); key(Qt.Key_Right)
      compare(board.focusedAction, "confirm")
      key(Qt.Key_Return)
      compare(args(), ["defaults", "save", "editor", "--expect-review", "t-editor"])
      reply({ saved: ["editor"] })
      tryVerify(() => args()[0] === "info", 500)
      const next = defaults()
      next[2] = { name: "editor", current: "quill", saved: "quill", scope: "local", state: "saved" }
      reply(info({ defaults: next }))
      compare(settings().group, "defaultApps")
      compare(settings().current.name, "editor")
      compare(row("default", "editor").entry.fixed, true)
    }
    function test_saving_an_unsaved_default_goes_to_shared_settings() {
      enter("defaultApps")
      click(row("default", "terminal"))
      verify(!!shown("Save pebble as the terminal in ~/.config/omasync/config.toml?"))
      compare(board.pending.notes, [])
      press(button("Confirm"))
      compare(args(), ["defaults", "save", "terminal", "--expect-review", "t-terminal"])
    }
    function test_dismissing_a_default_saves_nothing() {
      enter("defaultApps")
      const count = MockBus.procs.length
      for (const dismiss of [() => key(Qt.Key_Escape), () => press(button("Cancel")), () => board.navigateBack()]) {
        enter("default", "editor")
        verify(!!board.pending)
        dismiss()
        compare(board.pending, null)
        compare(settings().group, "defaultApps")
        compare(MockBus.procs.length, count)
      }
    }
    function test_fixed_defaults_cannot_be_saved() {
      enter("defaultApps")
      for (const name of ["browser", "dictation", "agent"]) {
        enter("default", name)
        compare(board.pending, null)
        click(row("default", name))
        compare(board.pending, null)
      }
    }
    function test_stale_default_review_shows_the_error() {
      enter("defaultApps")
      enter("default", "editor")
      board.action("confirm")
      replyError({ what: "The default changed since the review.", todo: "Review it again." })
      tryVerify(() => args()[0] === "info", 500)
      reply(info())
      verify(!!shown("The default changed since the review."))
      verify(!!shown("Review it again."))
      key(Qt.Key_Escape)
      compare(settings().group, "defaultApps")
    }

    // Checkpoints and sync

    function test_update_intervals_list_and_save() {
      click(row("checks"))
      verify(!!shown("Save the fetch interval in shared config.toml. Checks never change local files."))
      compare(settings().model.map(r => r.title), ["Off", "Every 30 minutes", "Every hour", "Every 4 hours"])
      compare(settings().current.name, "1h")
      compare(!!shown("●", row("interval", "1h")), true)
      compare(!!shown("○", row("interval", "off")), true)
      for (const name of ["off", "30m", "4h"]) {
        settings().show("checks")
        enter("interval", name)
        compare(args(), ["settings", "checks", name])
        compare(settings().group, "")
        reply({ checks: name, sharedChecks: name })
        tryVerify(() => args()[0] === "info", 500)
        reply(info({ checks: name, sharedChecks: name }))
        compare(row("checks").entry.note, { off: "Off", "30m": "Every 30 minutes", "4h": "Every 4 hours" }[name])
      }
    }
    function test_choosing_the_current_interval_changes_nothing() {
      enter("checks")
      const count = MockBus.procs.length
      click(row("interval", "1h"))
      compare(MockBus.procs.length, count)
      compare(settings().group, "")
    }
    function test_an_interval_override_is_explained() {
      board.info = info({ checks: "45m", sharedChecks: "4h" })
      compare(row("checks").entry.note, "45m")
      enter("checks")
      verify(!!shown("This machine uses an override (45m). Changes here update the shared interval in config.toml."))
      compare(settings().current.name, "4h")
    }
    function test_model_picker_loads_and_saves() {
      click(row("models"))
      compare(args(), ["models"])
      verify(!!shown("Working…"))
      compare(settings().group, "")
      reply({ "opencode/plume-free": "Plume Free", "opencode/quill-free": "Quill Free" })
      compare(settings().group, "models")
      verify(!!shown("Choose a free OpenCode model for commit messages on this machine."))
      compare(settings().current.name, "opencode/quill-free")
      verify(!!shown("●", row("chooseModel", "opencode/quill-free")))
      verify(!!shown("Plume Free", row("chooseModel", "opencode/plume-free")))
      enter("chooseModel", "opencode/plume-free")
      compare(args(), ["settings", "model", "opencode/plume-free"])
      reply({ model: "opencode/plume-free" })
      tryVerify(() => args()[0] === "info", 500)
      reply(info({ model: "opencode/plume-free" }))
      compare(settings().group, "")
      compare(row("models").entry.note, "Plume Free")
    }
    function test_choosing_the_current_model_changes_nothing() {
      enter("models")
      reply({ "opencode/quill-free": "Quill Free" })
      const count = MockBus.procs.length
      enter("chooseModel", "opencode/quill-free")
      compare(MockBus.procs.length, count)
      compare(settings().group, "")
    }
    function test_default_model_has_a_name_before_models_load() {
      board.info = info({ defaultModel: true })
      compare(row("models").entry.note, "DeepSeek Flash Free")
    }
    function test_model_errors_return_to_settings() {
      enter("models")
      replyError({ what: "Install OpenCode to generate commit messages." })
      verify(!!shown("Install OpenCode to generate commit messages."))
      key(Qt.Key_Escape)
      verify(board.browsing)
      compare(settings().group, "")
    }

    // Profile

    function test_profile_list_marks_the_active_profile() {
      click(row("profiles"))
      verify(!!shown("Machine profile", settings()))
      verify(!!shown("Shared settings → Desktop settings → Local settings\nLocal settings take precedence and stay on this machine."))
      compare(settings().model.map(r => r.title), ["Desktop", "Laptop", "studio", "Shared only"])
      compare(settings().current.name, "desktop")
      verify(!!shown("●", row("use", "desktop")))
      verify(!!shown("Apply desktop overrides", row("use", "desktop")))
      verify(!!shown("Apply laptop overrides", row("use", "laptop")))
      verify(!!shown("Skip profile overrides", row("use", "shared")))
      compare(shown("Laptop", row("use", "laptop")).tip, "~/.config/omasync/profiles/laptop.toml")
      compare(shown("Shared only", row("use", "shared")).tip, "~/.config/omasync/config.toml")
      key(Qt.Key_Escape)
      fakeHost.summary = summary("shared")
      enter("profiles")
      verify(!!shown("Shared settings → Local settings\nLocal settings take precedence and stay on this machine."))
    }
    function test_switching_profiles_is_reviewed_in_a_terminal() {
      enter("profiles")
      enter("use", "laptop")
      verify(!!shown("Switch to Laptop? Review changes in the terminal before applying them. Local settings still take precedence."))
      verify(!button("Confirm"))
      const count = MockBus.procs.length
      press(button("Review and apply"))
      compare(terminalCall(), terminalArgs(["profile", "use", "laptop"]))
      compare(MockBus.procs.length, count)
      compare(fakeHost.closed, true)
    }
    function test_cancelled_profile_switch_keeps_the_profile() {
      enter("profiles")
      click(row("use", "studio"))
      verify(!!board.pending)
      key(Qt.Key_Escape)
      compare(board.pending, null)
      compare(settings().group, "profiles")
      compare(terminalCall(), null)
      compare(fakeHost.closed, false)
    }
    function test_choosing_the_active_profile_returns() {
      enter("profiles")
      enter("use", "desktop")
      compare(board.pending, null)
      compare(settings().group, "")
    }
    function test_header_profile_opens_the_profile_list() {
      const name = shown("desktop")
      verify(!!name, "profile missing from the header")
      board.switchTab(3)
      drain()
      press(name, 5, 5)
      compare(board.tab, 4)
      compare(settings().group, "profiles")
    }

    // Maintenance

    function test_doctor_results_and_clean_state() {
      click(row("doctor"))
      compare(args(), ["doctor"])
      reply({ findings: ["config.toml: unknown key", "Remote is missing"], profile: "desktop" })
      verify(!!shown("config.toml: unknown key\nRemote is missing"))
      key(Qt.Key_Escape)
      verify(board.browsing)
      enter("doctor")
      reply({ findings: [], profile: "desktop" })
      verify(!!shown("No issues found."))
      press(button("Back"))
      verify(board.browsing)
      compare(settings().current.key, "doctor")
    }
    function test_audit_shows_its_report() {
      enter("audit")
      compare(args(), ["audit"])
      const report = { previous: "1.0", version: "1.1", baseline: true, packages: { added: ["fennel"], removed: [] } }
      reply(report)
      compare(board.detail, JSON.stringify(report, null, 2))
      compare(board.actions, ["back"])
      key(Qt.Key_Escape)
      enter("audit")
      replyError({ what: "No saved baseline." })
      verify(!!shown("No saved baseline."))
    }
    function test_maintenance_reads_reject_the_wrong_shape() {
      enter("doctor")
      reply(["not", "an", "object"])
      compare(board.detail, "")
      compare(board.problem, "Unexpected Omasync panel response.")
    }
    function test_setup_opens_in_a_terminal() {
      for (const open of [() => key(Qt.Key_Return), () => click(row("openSetup"))]) {
        Quickshell.detachedCalls = []
        fakeHost.closed = false
        focusRow("openSetup")
        open()
        compare(terminalCall(), terminalArgs(["setup"]))
        compare(fakeHost.closed, true)
      }
    }
    function test_preview_changes_then_review_and_apply() {
      press(button("Preview changes"))
      compare(args(), ["plan"])
      reply([{ kind: "install", name: "fennel", value: "package" },
             { kind: "file", name: "quill.conf", value: "", diff: "+theme = dusk" }])
      verify(!!shown("install  fennel  package\n\nfile  quill.conf\n+theme = dusk\n\n" +
        "Nothing has changed yet. Choose Review and apply to make these changes."))
      compare(board.actions, ["back", "apply"])
      compare(board.focusedAction, "back")
      key(Qt.Key_Right)
      key(Qt.Key_Return)
      compare(terminalCall(), terminalArgs(["apply"]))
      compare(fakeHost.closed, true)
    }
    function test_preview_without_changes_offers_no_apply() {
      const cases = [
        [[], "Nothing to apply. This machine matches your settings."],
        [[{ kind: "note", name: "quill", value: "advice", advisory: true }], "note  quill  advice"],
        [[{ kind: "plugin-drift", name: "sample", value: "ahead" }], "plugin-drift  sample  ahead"]
      ]
      for (const c of cases) {
        key(Qt.Key_Tab)
        compare(board.focusedAction, "plan")
        key(Qt.Key_Return)
        reply(c[0])
        compare(board.detail, c[1])
        compare(board.actions, ["back"])
        key(Qt.Key_Escape)
        verify(board.browsing)
      }
    }
    function test_truncated_preview_says_so() {
      board.action("plan")
      reply([{ kind: "install", name: "fennel", value: "" }], { truncated: true, omitted_bytes: 512 })
      verify(board.detail.includes("Output truncated in panel (512 bytes omitted)."), board.detail)
    }
    function test_review_and_apply_from_the_top_level() {
      key(Qt.Key_Tab); key(Qt.Key_Right)
      compare(board.focusedAction, "apply")
      key(Qt.Key_Return)
      compare(terminalCall(), terminalArgs(["apply"]))
    }
    function test_leaving_the_tab_drops_a_slow_read() {
      enter("doctor")
      const doctor = last()
      board.switchTab(3)
      doctor.emitStdout(JSON.stringify({ v: 1, ok: true, data: { findings: ["late"] }, truncated: false }))
      doctor.finish(0)
      tryVerify(() => args()[0] === "history", 500)
      compare(board.detail, "")
      reply([])
      compare(board.tab, 3)
    }
  }
}

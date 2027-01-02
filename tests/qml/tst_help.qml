import QtQuick
import QtTest
import Quickshell.Io
import qs.Commons
import "Actions.js" as Actions

Item {
  id: root
  width: 526; height: 484

  QtObject {
    id: fakeHost
    property string executable: "/fake/omasync"
    property bool fetching: false
    property bool closed: false
    property int refreshCount: 0
    property var glyphs: ({ clean: "g-clean", dirty: "g-dirty", ahead: "g-ahead", behind: "g-behind",
      diverged: "g-diverged", error: "g-error", busy: "g-busy", setup: "g-setup" })
    signal summaryAboutToChange()
    property var summary: ({ ready: true, configured: true, branch: "main", upstream: "origin/main",
      profile: "shared", ahead: 0, behind: 0, checked: 1700000000,
      files: [{ name: ".config/quill/keys.conf", code: " M" }, { name: ".config/quill/theme.conf", code: " M" }] })
    function refresh() { refreshCount += 1 }
    function close() { closed = true }
  }
  Translations { id: en }
  Dashboard { id: board; anchors.fill: parent; host: fakeHost; strings: en }

  PanelCase {
    name: "Help"
    dash: board
    host: fakeHost
    words: en
    readonly property var tabNames: ["files", "apps", "extras", "history", "settings"]

    function help() { return find(o => o.sections !== undefined && o.shortcuts !== undefined) }
    function body() { return find(o => o.contentY !== undefined && o.boundsBehavior !== undefined, help()) }
    function definitions() { return findAll(o => o.termKey !== undefined && o.term !== undefined, help()) }
    function definition(termKey) { return definitions().find(o => o.termKey === termKey) || null }
    function button(label) { return find(o => o.visible && o.label === label && o.shortcut !== undefined) }
    function toggle() { keyClick("?"); wait(1) }

    // New buttons overlap until the next layout pass, so wait for it before clicking.
    function press(target, x, y, mouseButton) {
      for (let item = target; item && item !== root; item = item.parent) tryVerify(() => !isPolishScheduled(item))
      mouseClick(target, x, y, mouseButton || Qt.LeftButton)
    }

    function init() {
      MockBus.reset()
      fakeHost.closed = false
      board.resetPanel()
      compare(board.helpOpen, false)
    }
    function cleanup() {
      if (board.helpOpen) board.toggleHelp()
      drain()
    }

    // Content

    function test_help_icons() {
      board.switchTab(1)
      toggle()
      const view = help()
      compare(view.termLabel("aur"), "\u{F303}")
      compare(view.termTip("aur"), "Arch User Repository (AUR)")
      verify(Qt.colorEqual(view.termColor("aur"), "#4488ff"))
      compare(view.termTip("keep"), "")
      verify(Qt.colorEqual(view.termColor("keep"), "#ffffff"))
      compare(view.termLabel("keep"), "\u{F0403}  Keep installed")
      compare(view.termLabel("save"), "\u{F0403}  Keep installed")
      compare(view.termLabel("exclude"), "\u{F0404}  Keep removed")
      compare(view.termLabel("skip"), "\u{F04AD}  Skip install")
      compare(view.termLabel("forget"), "\u{F073A}  Clear preference")
      compare(view.termLabel("drift"), "\u{F0026}  Needs attention")
      compare(view.termLabel("unmanaged"), "\u{F0026}  Unmanaged")
      compare(view.termLabel("installed"), "\u{F012C}  Installed")
      compare(view.termLabel("manualStatus"), "—  Manual install")
      compare(view.termLabel("folderApps"), "\u{F024B}  Category folder")
      compare(view.termLabel("folderManaged"), "\u{F0403}  Managed count")
      compare(view.termLabel("changeIcon"), Actions.icons(false).changeIcon + "  Change icon")
      compare(view.termLabel("M"), "M")
      const aur = shown("\u{F303}", view)
      verify(!!aur, "AUR help term missing")
      verify(Qt.colorEqual(aur.color, "#4488ff"))
      compare(aur.tip, "Arch User Repository (AUR)")
      compare(aur.Accessible.name, "Arch User Repository (AUR)")
      compare(shown("AUR", view), null)
    }
    function test_meanings_by_kind() {
      const view = help()
      compare(view.meaning("ownerOnly"), "Owner-only permissions (0600)")
      compare(view.meaning("history.localShort"), "Local checkpoint (no origin remote configured)")
      compare(view.meaning("U"), "Unresolved Git conflict")
      compare(view.meaning("M"), "modified")
      compare(view.meaning("plugins"), "Git-installed Omarchy plugins")
      compare(view.meaning("app.tui"), en.t("help.tui"))
      compare(view.meaning("restore"), en.t("help.restore"))
    }
    function test_every_tab_shows_its_own_translated_sections() {
      const first = { files: "Views", apps: "Views", extras: "Views", history: "Checkpoints", settings: "Configuration" }
      for (let i = 0; i < tabNames.length; i++) {
        const name = tabNames[i]
        board.switchTab(i)
        toggle()
        const view = help()
        verify(!!shown(en.t(name) + " help", view), name)
        verify(!!shown(first[name], view), name)
        verify(!!shown("Keyboard shortcuts", view), name)
        let expected = 0
        for (const section of view.sections[name]) {
          verify(!!shown(en.t(section[0]), view), section[0])
          expected += section.length - 1
        }
        expected += 4 + view.shortcuts[name].length + (name === "files" ? 8 : 0)
        const shownTerms = definitions()
        compare(shownTerms.length, expected, name)
        for (const d of shownTerms) {
          verify(d.term.length > 0 && d.description.length > 0, d.termKey)
          // An unknown key comes back unchanged.
          for (const prefix of ["help.", "tip.", "key.", "shortcut.", "legend.", "file.", "history.", "category.", "app."])
            verify(!d.term.startsWith(prefix) && !d.description.startsWith(prefix), d.term + " / " + d.description)
        }
        toggle()
      }
    }
    function test_bar_icons_are_explained_on_the_files_tab_only() {
      toggle()
      verify(!!shown("Bar icons", help()))
      compare(definition("diverged").term, "g-diverged")
      compare(definition("diverged").description, "Local and remote histories have diverged")
      toggle()
      board.switchTab(4)
      toggle()
      compare(shown("Bar icons", help()), null)
      compare(definition("diverged"), null)
    }
    function test_filter_shortcut_matches_the_number_of_views() {
      for (const pair of [[0, "1–4 / Ctrl + ← →"], [1, "1–4 / Ctrl + ← →"], [2, "1–3 / Ctrl + ← →"]]) {
        board.switchTab(pair[0])
        toggle()
        compare(definition("filters").term, pair[1])
        toggle()
      }
    }

    // Opening, closing, and scrolling

    function test_question_mark_toggles_help() {
      const header = button("Changed")
      verify(!!header)
      toggle()
      compare(board.helpOpen, true)
      compare(help().visible, true)
      compare(header.visible, false)
      toggle()
      compare(board.helpOpen, false)
      compare(help().visible, false)
      compare(header.visible, true)
      compare(fakeHost.closed, false)
    }
    function test_escape_back_button_and_mouse_close_only_help() {
      const closers = [
        () => key(Qt.Key_Escape),
        () => press(button("Back")),
        () => press(board, 250, 250, Qt.BackButton)
      ]
      for (const close of closers) {
        toggle()
        compare(board.helpOpen, true)
        close()
        compare(board.helpOpen, false)
        compare(fakeHost.closed, false)
        compare(board.tab, 0)
      }
      key(Qt.Key_Escape)
      compare(fakeHost.closed, true)
    }
    function test_question_mark_is_typed_while_searching() {
      key(Qt.Key_Slash)
      compare(board.searching, true)
      toggle()
      compare(board.helpOpen, false)
      compare(board.query, "?")
    }
    function test_scrolling_stays_in_bounds_and_resets() {
      toggle()
      const flick = body()
      tryVerify(() => flick.contentHeight > flick.height * 2)
      compare(flick.contentY, 0)
      key(Qt.Key_Up)
      compare(flick.contentY, 0)
      key(Qt.Key_Down)
      compare(flick.contentY, 40)
      key(Qt.Key_PageDown)
      compare(flick.contentY, 280)
      key(Qt.Key_PageUp)
      compare(flick.contentY, 40)
      const bottom = flick.contentHeight - flick.height
      for (let i = 0; i < 60; i++) key(Qt.Key_PageDown)
      compare(flick.contentY, bottom)
      toggle()
      toggle()
      compare(flick.contentY, 0)
    }
    function test_keys_do_not_reach_the_list_behind_help() {
      const count = MockBus.procs.length
      toggle()
      for (const k of [Qt.Key_Down, Qt.Key_Return, Qt.Key_Right, Qt.Key_2, Qt.Key_C, Qt.Key_P, Qt.Key_R, Qt.Key_Tab, Qt.Key_Slash])
        key(k)
      toggle()
      compare(board.tab, 0)
      compare(board.sub, 0)
      compare(board.item, null)
      compare(board.composing, false)
      compare(board.searching, false)
      compare(board.actionFocus, -1)
      compare(board.list.currentIndex, 0)
      compare(MockBus.procs.length, count)
    }
    function test_switching_tabs_closes_help() {
      toggle()
      board.switchTab(3)
      compare(board.helpOpen, false)
    }

    // Returning to what was open

    function test_help_over_a_review_returns_to_it() {
      key(Qt.Key_C)
      compare(board.composing, true)
      const review = find(o => o.startEdits !== undefined)
      const message = find(o => o.visible && o.maximumLength === 200, review)
      verify(!!message, "message field missing")
      message.text = "Adjust quill colors"
      key(Qt.Key_Down)
      const picked = review.picked.slice()
      compare(picked.length, 2)
      for (const close of [() => key(Qt.Key_Escape), () => toggle(), () => press(button("Back"))]) {
        toggle()
        compare(board.helpOpen, true)
        compare(review.visible, false)
        close()
        compare(board.helpOpen, false)
        compare(board.composing, true)
        compare(review.visible, true)
        compare(review.subject, "Adjust quill colors")
        compare(review.picked, picked)
        compare(fakeHost.closed, false)
      }
      key(Qt.Key_Escape)
      compare(board.composing, false)
      compare(fakeHost.closed, false)
    }
    function test_question_mark_is_typed_in_the_commit_message() {
      key(Qt.Key_C)
      key(Qt.Key_M)
      toggle()
      compare(board.helpOpen, false)
      compare(find(o => o.startEdits !== undefined).subject, "?")
    }
    function test_help_over_a_confirmation_and_an_open_item() {
      const file = fakeHost.summary.files[0]
      board.openRow(file)
      compare(board.item.name, file.name)
      toggle()
      key(Qt.Key_Escape)
      compare(board.item.name, file.name)
      board.setPending({ args: ["--yes", "push"], description: "Push this?" })
      toggle()
      key(Qt.Key_Return)
      verify(!!board.pending)
      key(Qt.Key_Escape)
      verify(!!board.pending)
      verify(!!shown("Push this?"))
      key(Qt.Key_Escape)
      compare(board.pending, null)
      compare(board.item.name, file.name)
    }
  }
}

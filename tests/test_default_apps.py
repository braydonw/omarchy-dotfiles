"""Omarchy's default apps: names, drift, saving, reminders, and the local example."""

import json
import re
import tomllib
import unittest

from support.paths import ROOT
from support.sandbox import SandboxCase

CONFIG = ".config/omasync/"
EDITOR = """#!/bin/bash
if (($# == 0)); then
  cat "$HOME/editor"
  exit 0
fi
case "$1" in
plain) editor="plain" ;;
quill | quilledit) selection="quill"; editor="quilledit" ;;
*)
  exit 1
  ;;
esac
"""
# Reports the defaults saved under ~/current, records each one it is asked to set, and records every
# other call with its arguments split by \037 and ended by \036.
OMARCHY = r"""#!/bin/sh
if [ "$1" = default ] && [ "$#" -eq 2 ]; then
  [ -e "$HOME/broken" ] && exit 2
  value=
  [ -f "$HOME/current/$2" ] && read -r value < "$HOME/current/$2"
  if [ "$2" = dictation ] && [ -z "$value" ]; then
    echo "No dictation backend configured. Select one in Setup." >&2
    exit 1
  fi
  printf '%s\n' "$value"
  exit 0
fi
{ printf '%s\037' "$@"; printf '\036'; } >> "$HOME/messages"
if [ "$1" = default ]; then
  printf '%s\n' "$3" > "$HOME/current/$2"
fi
"""
FAILING_OMARCHY = OMARCHY.replace("{ printf", "exit 1\n{ printf")


class DefaultAppTests(SandboxCase):
    def setUp(self):
        super().setUp()
        for program in ("omarchy", "omarchy-shell"):
            self.stub_bin(program, OMARCHY)
        self.env["OMARCHY_PATH"] = str(self.base / "omarchy")
        scripts = self.base / "omarchy/bin"
        scripts.mkdir(parents=True)
        (scripts / "omarchy-default-editor").write_text(EDITOR)
        self.write(CONFIG + "config.toml", "version = 1\n")
        self.write(CONFIG + "local.toml", '[machine]\nprofile = "desk"\n')
        self.write(CONFIG + "profiles/desk.toml", "version = 1\n")
        self.current(editor="plain")

    def current(self, **values):
        for kind in ("browser", "terminal", "editor", "dictation", "agent"):
            self.write(f"current/{kind}", values.get(kind, "") + "\n")

    def messages(self):
        """Return the arguments of every recorded omarchy call."""
        records = (self.home / "messages").read_text().split("\036")[:-1]
        return [record.split("\037")[:-1] for record in records]

    def rows(self):
        return {r["name"]: r for r in self.cli("defaults")["defaults"]}

    def load(self, path):
        return tomllib.loads((self.home / CONFIG / path).read_text()).get("defaults", {})

    def test_names_for_the_same_choice_match(self):
        # Omarchy accepts quill and then reports quilledit.
        self.write(CONFIG + "config.toml", '[defaults]\neditor = "quill"\n')
        self.current(editor="quilledit")
        self.assertEqual(self.rows()["editor"]["state"], "saved")
        out = self.py(
            "import configuration as c\n"
            "from unittest.mock import patch\n"
            "with patch.object(c.apps, 'inventory', return_value=[]), "
            "patch.object(c.extras, 'plan_items', return_value=[]):\n"
            "    print([o['name'] for o in c.operations({'defaults': {'editor': 'quill'}})])\n"
            "    print([o['name'] for o in c.operations({'defaults': {'editor': 'plain'}})])\n"
        )
        self.assertEqual(out.splitlines(), ["[]", "['editor']"])

    def test_states_cover_every_default(self):
        self.write(CONFIG + "config.toml", '[defaults]\neditor = "quill"\nterminal = "foot"\n')
        self.current(editor="plain", terminal="foot", agent="sample", browser="")
        states = {k: r["state"] for k, r in self.rows().items()}
        self.assertEqual(
            states,
            {
                "browser": "unset",
                "terminal": "saved",
                "editor": "changed",
                "dictation": "unset",
                "agent": "unsaved",
            },
        )
        # Omarchy's editor script does not list this one, so it could not set it elsewhere.
        self.current(editor="other.desktop")
        self.assertEqual(self.rows()["editor"]["state"], "unsupported")
        self.cli("defaults", "save", "editor", fail=True)
        self.assertEqual(self.load("config.toml")["editor"], "quill")

    def test_save_uses_the_scope_that_already_sets_it(self):
        self.write(CONFIG + "config.toml", '# Keep\n[defaults]\n# note\nterminal = "foot"\n')
        self.write(CONFIG + "profiles/desk.toml", '[defaults]\neditor = "quill"\n')
        self.current(editor="plain", terminal="kitty", agent="sample")
        self.assertEqual(self.cli("defaults", "save", "editor")["saved"], ["editor"])
        self.assertEqual(self.load("profiles/desk.toml"), {"editor": "plain"})
        self.assertEqual(self.load("config.toml"), {"terminal": "foot"})
        self.assertEqual(sorted(self.cli("defaults", "save", "all")["saved"]), ["agent", "terminal"])
        self.assertEqual(self.load("config.toml"), {"terminal": "kitty", "agent": "sample"})
        self.assertIn("# Keep\n[defaults]\n# note\n", (self.home / CONFIG / "config.toml").read_text())
        self.assertEqual(self.cli("defaults", "save", "all")["saved"], [])

    def test_save_refuses_a_scope_that_would_have_no_effect(self):
        self.write(CONFIG + "local.toml", '[machine]\nprofile = "desk"\n[defaults]\neditor = "quill"\n')
        for args in (("editor", "shared"), ("editor", "missing"), ("other",), ("browser",)):
            self.cli("defaults", "save", *args, fail=True)
        self.cli("defaults", "other", fail=True)
        self.assertEqual(self.load("config.toml"), {})
        self.cli("defaults", "save", "editor", "--dry-run")
        self.assertEqual(self.load("local.toml"), {"editor": "quill"})
        self.cli("defaults", "save", "editor", "local")
        self.assertEqual(self.load("local.toml"), {"editor": "plain"})

    def notice(self, enabled=True):
        """Run one timer check and return what it sent."""
        self.write("messages", "")
        self.py(
            "import json, notifications as n\n"
            "memo = n.read_json_under(n.HOME, n.TICK, default={})\n"
            f"n.default_notice({enabled}, memo, n.strings())\n"
            "n.dump(n.TICK, memo)\n"
        )
        return self.messages()

    def test_a_changed_default_is_reported_once(self):
        self.write(CONFIG + "config.toml", '[defaults]\neditor = "plain"\n')
        # An old difference is not a change, so the first check stays quiet.
        self.current(editor="plain", agent="sample")
        self.assertEqual(self.notice(), [])
        self.current(editor="quilledit", agent="sample")
        sent = self.notice()
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0][3], "Omarchy default changed")
        self.assertIn("Editor is now quilledit.", sent[0][4])
        self.assertNotIn("sample", sent[0][4])
        self.assertEqual(self.notice(), [])
        # A second change replaces the reminder and keeps the first one in it.
        self.current(editor="quilledit", agent="other")
        sent = self.notice()
        self.assertEqual(sent[0], ["notifications", "dismiss", "Omarchy default changed"])
        self.assertIn("Agent is now other. Editor is now quilledit.", sent[1][4])
        self.cli("defaults", "save", "all")
        self.assertEqual(self.notice(), [["notifications", "dismiss", "Omarchy default changed"]])
        self.assertEqual(self.notice(), [])

    def test_matching_reverted_and_silenced_changes(self):
        self.write(CONFIG + "config.toml", '[defaults]\neditor = "quill"\n')
        self.assertEqual(self.notice(), [])
        # Apply moves the default to the saved one.
        self.current(editor="quilledit")
        self.assertEqual(self.notice(), [])
        self.current(editor="plain")
        self.assertEqual(len(self.notice()), 1)
        self.current(editor="quilledit")
        self.assertEqual(self.notice(), [["notifications", "dismiss", "Omarchy default changed"]])
        self.current(editor="plain")
        self.assertEqual(self.notice(enabled=False), [])
        self.assertEqual(self.notice(), [])

    def test_a_reminder_that_fails_is_sent_again(self):
        self.notice()
        self.current(editor="quilledit")
        self.stub_bin("omarchy", FAILING_OMARCHY)
        self.assertEqual(self.notice(), [])
        self.stub_bin("omarchy", OMARCHY)
        self.assertEqual(len(self.notice()), 1)

    def test_the_first_choice_of_an_unset_default_is_reported(self):
        self.current()
        self.assertEqual(self.notice(), [])
        self.current(agent="sample")
        self.assertIn("Agent is now sample.", self.notice()[0][4])
        # An empty reading is not a change.
        self.current()
        self.assertEqual(self.notice(), [["notifications", "dismiss", "Omarchy default changed"]])
        self.current(agent="sample")
        self.assertEqual(self.notice(), [])

    def test_a_failed_reading_is_neither_a_change_nor_a_resolution(self):
        broken = self.write("broken", "")
        self.assertEqual({r["state"] for r in self.rows().values()}, {"unknown"})
        self.assertEqual(self.notice(), [])
        broken.unlink()
        self.assertEqual(self.notice(), [])
        self.current(editor="quilledit")
        self.assertEqual(len(self.notice()), 1)
        broken.write_text("")
        self.assertEqual(self.notice(), [])
        broken.unlink()
        self.assertEqual(self.notice(), [])
        self.cli("defaults", "save", "editor")
        self.assertEqual(self.notice(), [["notifications", "dismiss", "Omarchy default changed"]])

    def test_a_cleanup_respects_silenced_reminders(self):
        self.current(editor="plain", terminal="foot")
        self.notice()
        self.current(editor="quilledit", terminal="kitty")
        self.notice()
        self.write("messages", "")
        self.write(CONFIG + "config.toml", "[notifications]\ndefault_changes = false\n")
        self.py("import notifications as n\nn.clear_resolved({'files': [], 'ahead': 0, 'behind': 0})\n")
        self.assertEqual(
            [call[:2] for call in self.messages()],
            [["notifications", "dismiss"]],
        )

    def test_completion_offers_scopes_without_running_file_names(self):
        self.write(CONFIG + "profiles/$BASH_VERSION.toml", "")
        script = (
            f"source {ROOT / 'shell.bash'}; COMP_WORDS=(omasync defaults save editor '$1'); "
            "COMP_CWORD=4; _omasync_complete; printf '%s\\n' \"${COMPREPLY[@]}\""
        )
        everything = ["shared", "local", "desk"]
        for typed, settings, expected in (
            ("", '[machine]\nprofile = "desk"\n', everything),
            ("l", '[machine]\nprofile = "desk"\n', ["local"]),
            ("", "[machine]\nprofile = 'desk'", everything),
            ("", 'machine.profile = "desk"', everything),
            ("", 'machine = { profile = "desk" }', everything),
            ("", 'profile = "$BASH_VERSION"', ["shared", "local"]),
        ):
            self.write(CONFIG + "local.toml", settings)
            out = self.cmd("bash", "-c", script.replace("$1", typed), cwd=self.home)
            self.assertEqual(out.split(), expected)

    def test_a_partly_saved_reminder_names_only_the_rest(self):
        self.current(editor="plain", terminal="foot")
        self.notice()
        self.current(editor="quilledit", terminal="kitty")
        self.assertIn("Editor is now quilledit. Terminal is now kitty.", self.notice()[0][4])
        self.cli("defaults", "save", "editor")
        sent = self.notice()
        self.assertEqual([m[1] for m in sent], ["dismiss", "send"])
        self.assertIn("Terminal is now kitty.", sent[1][4])
        self.assertNotIn("Editor", sent[1][4])
        self.assertEqual(self.notice(), [])

    def test_a_default_changed_by_apply_is_expected(self):
        self.current(editor="plain", terminal="foot", agent="one")
        self.notice()
        self.current(editor="plain", terminal="foot", agent="two")
        # Installing a terminal also makes it the default. The agent changed before that.
        self.py(
            "import notifications as n\n"
            "try:\n"
            "    with n.expected_defaults():\n"
            "        (n.HOME / 'current/terminal').write_text('kitty')\n"
            "        raise ValueError('later step')\n"
            "except ValueError as e:\n"
            "    assert str(e) == 'later step'\n"
        )
        # A failed first reading cannot tell who changed the editor.
        self.py(
            "import notifications as n\n"
            "from unittest.mock import patch\n"
            "real, calls = n.cfg.current_default, []\n"
            "def flaky(kind):\n"
            "    calls.append(kind)\n"
            "    return None if calls.count(kind) == 1 else 'quilledit' if kind == 'editor' else real(kind)\n"
            "with patch.object(n.cfg, 'current_default', flaky):\n"
            "    with n.expected_defaults():\n        pass\n"
            "assert n.read_json_under(n.HOME, n.TICK)['defaults']['editor'] == 'plain'\n"
        )
        sent = self.notice()
        self.assertEqual(len(sent), 1)
        self.assertIn("Agent is now two.", sent[0][4])
        self.assertNotIn("kitty", sent[0][4])

    def test_missing_omarchy_is_reported_without_failing(self):
        out = self.py(
            "import configuration as c\n"
            "from unittest.mock import patch\n"
            "with patch.object(c, 'run', side_effect=FileNotFoundError('omarchy')):\n"
            "    print({r['state'] for r in c.default_rows()})\n"
            "    try:\n        c.save_defaults('editor')\n"
            "    except ValueError as e:\n        print(e)\n"
        )
        self.assertEqual(out.splitlines(), ["{'unknown'}", "Could not read Omarchy's default editor."])

    def test_a_confirmation_covers_only_what_was_shown(self):
        self.write(CONFIG + "config.toml", '[defaults]\neditor = "quill"\n')
        token = self.rows()["editor"]["review_token"]
        preview = self.cli("defaults", "save", "editor", "--dry-run")
        self.assertEqual(preview["review_token"], token)
        self.assertEqual(
            preview["changes"],
            [{"name": "editor", "current": "plain", "saved": "quill", "scope": "shared"}],
        )
        self.write(CONFIG + "local.toml", '[machine]\nprofile = "desk"\n[defaults]\neditor = "quill"\n')
        self.cli("defaults", "save", "editor", "--expect-review", token, fail=True)
        self.write(CONFIG + "local.toml", '[machine]\nprofile = "desk"\n')
        self.cli("defaults", "save", "editor", "--expect-review", token)
        self.assertEqual(self.load("config.toml"), {"editor": "plain"})
        self.cli("defaults", "save", "editor", "--expect-review", token, fail=True)
        self.cli("defaults", "save", "browser", "bogus", "--dry-run", fail=True)

    def test_save_all_writes_every_file_or_none(self):
        self.write(CONFIG + "config.toml", '[defaults]\nbrowser = "one"\n')
        # Omasync cannot edit a dotted key in place.
        self.write(CONFIG + "profiles/desk.toml", 'defaults.editor = "quill"\n')
        self.current(browser="two", editor="plain")
        self.cli("defaults", "save", "all", fail=True)
        self.assertEqual(self.load("config.toml"), {"browser": "one"})
        self.write(CONFIG + "profiles/desk.toml", '[defaults]\neditor = "quill"\n')
        self.py(
            "import configuration as c\n"
            "from unittest.mock import patch\n"
            "real, calls = c.atomic, []\n"
            "def broken(path, text):\n"
            "    calls.append(path)\n"
            "    if len(calls) == 2:\n        raise OSError('disk full')\n"
            "    real(path, text)\n"
            "with patch.object(c, 'atomic', broken):\n"
            "    try:\n        c.save_defaults('all')\n"
            "    except ValueError as e:\n        assert 'Rolled back' in str(e), e\n"
            "    else:\n        raise AssertionError('expected a failure')\n"
        )
        self.assertEqual(self.load("config.toml"), {"browser": "one"})
        self.assertEqual(self.load("profiles/desk.toml"), {"editor": "quill"})

    def test_choices_come_from_the_setter_or_its_installers(self):
        scripts = self.base / "omarchy/bin"
        (scripts / "omarchy-default-terminal").write_text(
            '#!/bin/bash\nhelper() {\n  case "$1" in\n  foot.desktop) echo foot ;;\n  esac\n}\n'
            'case "$1" in\nfoot) terminal=foot ;;\n*) exit 1 ;;\nesac\n'
        )
        (scripts / "omarchy-default-dictation").write_text(
            '#!/bin/bash\ninstaller="omarchy-install-dictation-$backend"\n'
        )
        (scripts / "omarchy-install-dictation-sample").write_text("#!/bin/bash\n")
        self.current(terminal="foot.desktop", dictation="retired")
        rows = self.rows()
        self.assertEqual(rows["terminal"]["state"], "unsupported")
        self.assertEqual(rows["dictation"]["state"], "unsupported")
        self.current(terminal="foot", dictation="sample")
        rows = self.rows()
        self.assertEqual(rows["terminal"]["state"], "unsaved")
        self.assertEqual(rows["dictation"]["state"], "unsaved")

    def test_choices_survive_script_formatting(self):
        script = self.base / "omarchy/bin/omarchy-default-editor"
        self.write(CONFIG + "config.toml", '[defaults]\neditor = "quill"\n')
        for text in (
            EDITOR.replace('case "$1" in', 'case "$1" in # names'),
            EDITOR.replace('case "$1" in', "case ${1} in"),
            EDITOR.replace("esac", "  esac"),
            EDITOR.replace("quill | quilledit)", '  ("quill"|"quilledit")'),
            EDITOR.replace("plain)", 'plain)\n  case "$x" in\n  a) ;;\n  esac\n'),
        ):
            script.write_text(text)
            self.current(editor="quilledit")
            self.assertEqual(self.rows()["editor"]["state"], "saved", text)
            self.current(editor="other")
            self.assertEqual(self.rows()["editor"]["state"], "unsupported", text)
        # Without a readable list, a name can still be saved but a desktop file's ID cannot.
        script.write_text("#!/bin/bash\n")
        self.assertEqual(self.rows()["editor"]["state"], "changed")
        self.current(editor="other.desktop")
        self.assertEqual(self.rows()["editor"]["state"], "unsupported")

    def test_provided_package_name_uses_the_repository(self):
        script = (
            "import apps, subprocess\n"
            "from unittest.mock import patch\n"
            "row = {'name': 'sample', 'default': %s, 'aur': False, 'manual': False, 'route': [], "
            "'installer_packages': [], 'protected': False, 'installed': False, 'source': ''}\n"
            "result = subprocess.CompletedProcess([], %d, %r, %r)\n"
            "with patch.object(apps, 'pacman_sync_lookup', return_value=('not_found', '')), "
            "patch.object(apps, 'sync_db_findings', return_value=[]), "
            "patch.object(apps, 'run', return_value=result):\n"
            "    try:\n        print(apps.command(row, 'install'))\n"
            "    except ValueError:\n        print('refused')\n"
        )
        miss = b"error: target not found: sample\n"
        repo = "['omarchy', 'pkg', 'add', 'sample-full']"
        aur = "['yay', '-Sa', '--', 'sample']"
        for default, code, out, err, expected in (
            (True, 0, b"sample-full\n", b"", repo),
            (True, 1, b"", miss, aur),
            (False, 0, b"sample-full\n", b"", aur),
            # Anything but a clean answer must not reach the AUR.
            (True, 1, b"", b"error: failed to prepare transaction\n", "refused"),
            (True, 1, b"", b"", "refused"),
            (True, 0, b"", b"", "refused"),
            (True, 0, b"sample-full\nlibrary\n", b"", "refused"),
        ):
            with self.subTest(code=code, out=out, err=err):
                self.assertEqual(self.py(script % (default, code, out, err)).strip(), expected)

    def test_displayed_mise_name_selects_its_row(self):
        self.py(
            "import apps\n"
            "from unittest.mock import patch\n"
            "rows = [{'name': 'go', 'display_name': 'Go (pacman)'}, "
            "{'name': 'dev-go', 'display_name': 'Go (mise)'}]\n"
            "with patch.object(apps, 'enriched_catalog', return_value={}):\n"
            "    assert apps.lookup(rows, 'Go (mise)')['name'] == 'dev-go'\n"
            "    assert apps.lookup(rows, 'Go (pacman)')['name'] == 'go'\n"
        )

    def test_local_example_validates_with_every_line_enabled(self):
        example = (ROOT / "examples/local.toml").read_text()
        enabled = re.sub(r"(?m)^# (?=\w+ = |\[)", "", example)
        self.assertGreater(len(tomllib.loads(enabled)), len(tomllib.loads(example)))
        for text in (example, enabled):
            self.write(CONFIG + "local.toml", text)
            self.write(CONFIG + "profiles/desktop.toml", "version = 1\n")
            self.assertEqual(self.cli("info")["profile"], "desktop")
            self.py("import configuration as c; c.validate(); c.config()")

    def apply(self, rows=(), *, confirm="prompts.append", recover="None"):
        """Apply every planned change with these app rows and no plugins or themes."""
        out = self.py(f"""
import configuration as c, json
from unittest.mock import patch
prompts = []
def cancel(message):
    raise ValueError("Canceled")
with patch.object(c.apps, "inventory", return_value={list(rows)!r}), \\
        patch.object(c.extras, "plan_items", return_value=[]):
    try:
        result = c.apply(None, {confirm}, lambda items: items, {recover})
    except ValueError as exc:
        result = str(exc)
print("\\n" + json.dumps([prompts, result]))
""")
        return json.loads(out.splitlines()[-1])

    def test_apply_sets_each_changed_default_after_confirmation(self):
        self.write(CONFIG + "config.toml", '[defaults]\neditor = "quill"\nterminal = "foot"\n')
        self.current(editor="plain", terminal="foot")
        self.assertEqual(self.apply(confirm="cancel"), [[], "Canceled"])
        self.assertFalse((self.home / "messages").exists())
        prompts, result = self.apply()
        self.assertEqual(prompts, ["Set editor to quill"])
        self.assertEqual(result["applied"], 1)
        self.assertEqual(self.messages(), [["default", "editor", "quill"]])
        self.assertEqual(self.apply(), [[], {"profile": "desk", "applied": 0}])

    def test_a_skipped_install_also_skips_its_default(self):
        failing = OMARCHY.replace("{ printf", '[ "$1" = install ] && exit 1\n{ printf', 1)
        self.stub_bin("omarchy", failing)
        for kind, choice, package in (
            ("browser", "brave", "brave-bin"),
            ("browser", "firefox", "firefox"),
            ("terminal", "kitty", "kitty"),
        ):
            with self.subTest(choice):
                (self.home / "messages").unlink(missing_ok=True)
                self.write(
                    CONFIG + "config.toml", f'[defaults]\n{kind} = "{choice}"\neditor = "quill"\n'
                )
                self.current(editor="plain")
                row = {
                    "name": package,
                    "desired": "install",
                    "installed": False,
                    "category": kind,
                    "route": [kind, choice],
                    "installer_kind": "omarchy",
                    "manual": False,
                    "aur": False,
                    "protected": False,
                }
                prompts, result = self.apply([row], recover='lambda key, error: "skip"')
                self.assertEqual(result["skipped"], [package, f"default {kind}"])
                self.assertEqual(result["applied"], 1)
                # The unrelated editor default is still set.
                self.assertEqual(self.messages(), [["default", "editor", "quill"]])
                self.assertNotIn(f"Set {kind} to {choice}", prompts)


if __name__ == "__main__":
    unittest.main()

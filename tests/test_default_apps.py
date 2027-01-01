"""Omarchy's default apps: names, drift, saving, reminders, and the local example."""

import json
import os
import re
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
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
OMARCHY = """#!/usr/bin/env python3
import json, pathlib, sys
home = pathlib.Path.home()
if sys.argv[1:2] == ["default"]:
    if (home / "broken").exists():
        sys.exit(2)
    if sys.argv[2] == "dictation" and not json.loads((home / "current.json").read_text()).get("dictation"):
        sys.exit("No dictation backend configured. Select one in Setup.")
    print(json.loads((home / "current.json").read_text()).get(sys.argv[2], ""))
else:
    with (home / "messages").open("a") as f:
        print(json.dumps(sys.argv[1:]), file=f)
"""


class DefaultAppTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name) / "home"
        self.home.mkdir()
        self.env = {
            **os.environ,
            "HOME": str(self.home),
            "XDG_CONFIG_HOME": str(self.home / ".config"),
            "OMARCHY_PATH": str(self.home.parent / "omarchy"),
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        for program in ("omarchy", "omarchy-shell"):
            self.write("bin/" + program, OMARCHY).chmod(0o755)
        self.env["PATH"] = str(self.home / "bin") + os.pathsep + self.env["PATH"]
        scripts = self.home.parent / "omarchy/bin"
        scripts.mkdir(parents=True)
        (scripts / "omarchy-default-editor").write_text(EDITOR)
        self.write(CONFIG + "config.toml", "version = 1\n")
        self.write(CONFIG + "local.toml", '[machine]\nprofile = "desk"\n')
        self.write(CONFIG + "profiles/desk.toml", "version = 1\n")
        self.current(editor="plain")

    def write(self, path, text):
        target = self.home / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
        return target

    def current(self, **values):
        self.write("current.json", json.dumps(values))

    def cli(self, *args, fail=False):
        p = subprocess.run(
            [sys.executable, "-B", str(ROOT / "bin/omasync"), "--json", *args],
            check=False,
            env=self.env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(bool(p.returncode), fail, p.stdout + p.stderr)
        return json.loads(p.stdout)

    def py(self, code):
        p = subprocess.run(
            [
                sys.executable,
                "-B",
                "-c",
                f"import sys; sys.path.insert(0, {str(ROOT / 'lib')!r})\n{code}",
            ],
            check=False,
            env=self.env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout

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
        messages = self.write("messages", "")
        self.py(
            "import json, notifications as n\n"
            "memo = n.read_json_under(n.HOME, n.TICK, default={})\n"
            f"n.default_notice({enabled}, memo, n.strings())\n"
            "n.dump(n.TICK, memo)\n"
        )
        return [json.loads(line) for line in messages.read_text().splitlines()]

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
        stub = self.home / "bin/omarchy"
        stub.write_text(OMARCHY.replace("else:", "elif True:\n    sys.exit(1)\nelse:"))
        self.assertEqual(self.notice(), [])
        stub.write_text(OMARCHY)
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
        messages = self.write("messages", "")
        self.write(CONFIG + "config.toml", "[notifications]\ndefault_changes = false\n")
        self.py("import notifications as n\nn.clear_resolved({'files': [], 'ahead': 0, 'behind': 0})\n")
        self.assertEqual(
            [json.loads(line)[:2] for line in messages.read_text().splitlines()],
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
            p = subprocess.run(
                ["bash", "-c", script.replace("$1", typed)],
                check=False,
                env=self.env,
                cwd=self.home,
                capture_output=True,
                text=True,
            )
            self.assertEqual(p.stdout.split(), expected, p.stderr)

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
            "import json, notifications as n\n"
            "try:\n"
            "    with n.expected_defaults():\n"
            "        (n.HOME / 'current.json').write_text(json.dumps("
            "{'editor': 'plain', 'terminal': 'kitty', 'agent': 'two'}))\n"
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
        scripts = self.home.parent / "omarchy/bin"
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
        script = self.home.parent / "omarchy/bin/omarchy-default-editor"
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


if __name__ == "__main__":
    unittest.main()

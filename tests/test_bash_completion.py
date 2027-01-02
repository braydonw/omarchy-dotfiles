"""Bash tab completion, driven through the real shell.bash with the words a person has typed."""

import shutil
import unittest

from support.cli_module import load_cli_module
from support.paths import ROOT
from support.sandbox import SandboxCase

APPS = ["defaults", "catalog", "user", "all"]
EXTRAS = ["list", "all", "unmanaged", "adopt", "keep", "skip", "forget", "install", "remove"]


@unittest.skipUnless(shutil.which("bash"), "Bash is needed to test its completion")
class BashCompletionTests(SandboxCase):
    def complete(self, *words):
        """Return the suggestions for the last word, which may be empty."""
        script = (
            'source "$1" || exit 1\nshift\nCOMP_WORDS=(omasync "$@")\nCOMP_CWORD=$#\n'
            'COMPREPLY=()\n_omasync_complete\nprintf "%s\\n" "${COMPREPLY[@]}"\n'
        )
        command = ("bash", "--noprofile", "--norc", "-c", script, "bash", ROOT / "shell.bash", *words)
        return self.cmd(*command).split()

    def assert_completes(self, cases):
        for line, expected in cases.items():
            words = line.split(" ")
            with self.subTest(line=line):
                self.assertEqual(self.complete(*words), expected)

    def test_registers_for_omasync_with_file_names_as_a_fallback(self):
        out = self.cmd(
            "bash",
            "--noprofile",
            "--norc",
            "-c",
            'source "$1"; complete -p omasync',
            "bash",
            ROOT / "shell.bash",
        )
        self.assertEqual(out.strip(), "complete -o default -F _omasync_complete omasync")

    def test_commands(self):
        names = self.complete("")
        self.assertEqual(len(names), len(set(names)))
        # Every suggestion is a command that help describes, or another name for one.
        help_text = load_cli_module().HELP
        for name in names:
            with self.subTest(name=name):
                self.assertRegex(help_text + " commit help ", rf"(?<![\w-]){name}(?![\w-])")
        self.assert_completes(
            {
                "check": ["checkpoint", "checkpoint-files", "checkpoint-push"],
                "checkpoint-": ["checkpoint-files", "checkpoint-push"],
                "un": ["untracked", "unstage", "untrack", "untrack-ignore", "unignore"],
                "di": ["diff", "discard"],
                "s": ["status", "stage", "suggest", "show", "sync", "setup", "settings"],
                "the": ["themes"],
                "missing": [],
            }
        )

    def test_list(self):
        self.assert_completes(
            {
                "list ": ["apps", "extras"],
                "list e": ["extras"],
                "list apps ": APPS,
                "list apps c": ["catalog"],
                "list extras ": ["launchers", "plugins", "themes", "all"],
                "list extras t": ["themes"],
            }
        )

    def test_apps(self):
        self.assert_completes(
            {
                "apps ": [*APPS, "unmanaged", "create", "remember", "install", "remove"],
                "apps re": ["remember", "remove"],
                "apps create ": ["web", "tui"],
                "apps remember launcher:Docs install --": [
                    "--icon",
                    "--icon-name",
                    "--dry-run",
                    "--expect-review",
                ],
                "apps remember launcher:Docs install --icon ": ["existing", "theme", "default"],
                "apps remember launcher:Docs install --icon t": ["theme"],
            }
        )

    def test_plugins_and_themes(self):
        for kind in ("plugins", "themes"):
            self.assert_completes(
                {f"{kind} ": EXTRAS, f"{kind} a": ["all", "adopt"], f"{kind} un": ["unmanaged"]}
            )

    def test_other_commands_with_their_own_words(self):
        self.assert_completes(
            {
                "timer ": ["status", "enable"],
                "timer e": ["enable"],
                "defaults ": ["save"],
                "defaults save ": ["agent", "browser", "dictation", "editor", "terminal", "all"],
                "defaults save a": ["agent", "all"],
                "suggest --": ["--groups", "--dry-run", "--json", "--panel"],
                "suggest --g": ["--groups"],
                "suggest .conf": [],
            }
        )

    def test_files_and_hashes_are_left_to_bash(self):
        # No suggestions means Bash offers file names.
        for line in (
            "diff .config/",
            "restore 0a1b2c .config/",
            "show 0a1b2c .config/",
            "checkpoint .config/",
            "edit .config/",
        ):
            with self.subTest(line=line):
                self.assertEqual(self.complete(*line.split(" ")), [])

    def test_options_come_before_commands(self):
        self.assert_completes({"--dry-run pu": ["push", "pull"]})

    def test_default_scopes_include_the_profile_on_this_machine(self):
        line = "defaults save editor "
        self.assert_completes({line: ["shared", "local"]})
        cases = {
            '[machine]\nprofile = "laptop"\n': ["shared", "local", "laptop"],
            "[machine]\nprofile='laptop'": ["shared", "local", "laptop"],
            'machine.profile = "laptop"\n': ["shared", "local", "laptop"],
            'machine = { profile = "laptop" }\n': ["shared", "local", "laptop"],
            '[machine]\nprofile = "shared"\n': ["shared", "local"],
            '# profile = "old"\n': ["shared", "local"],
            '[machine]\nprofile = "$(touch hacked)"\n': ["shared", "local"],
        }
        for text, expected in cases.items():
            self.write(".config/omasync/local.toml", text)
            with self.subTest(text=text):
                self.assert_completes({line: expected})
        self.write(".config/omasync/local.toml", '[machine]\nprofile = "laptop"\n')
        self.assert_completes({line + "l": ["local", "laptop"], line + "lap": ["laptop"]})
        self.assert_completes({line + "shared ": []})
        self.assertFalse((self.base / "hacked").exists())


if __name__ == "__main__":
    unittest.main()

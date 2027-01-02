"""Saved app names, unmanaged launchers, the plan note, and Bash completion."""

import json
import subprocess
import tomllib
import unittest
from pathlib import Path

import test_omasync

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "bin/omasync"
SHORTCUT = "[Desktop Entry]\nType=Application\nName={0}\nExec={1}\nIcon={2}\n"


class AppNameTests(unittest.TestCase):
    cmd = test_omasync.Omasync.cmd
    cli = test_omasync.Omasync.cli
    py = test_omasync.Omasync.py
    write = test_omasync.Omasync.write
    fake_pacman = test_omasync.Omasync.fake_pacman

    def setUp(self):
        test_omasync.Omasync.setUp(self)
        self.config = self.write(".config/omasync/config.toml", "version = 1\n")
        self.fake_pacman(
            installed={"quill": "quill-editor", "quill-editor": "quill-editor", "ember": "ember"},
            repository={"sketch": "sketch-bin", "sketch-bin": "sketch-bin", "mica": "mica"},
        )

    def remember(self, *args, fail=False):
        """Check that the preview and the real command agree, then return the saved name."""
        before = self.config.read_text()
        preview = self.cli("--dry-run", "apps", "remember", *args, fail=fail)
        self.assertEqual(self.config.read_text(), before)
        result = self.cli("apps", "remember", *args, fail=fail)
        if fail:
            self.assertEqual(self.config.read_text(), before)
            self.assertEqual(preview["failure"], result["failure"])
            return result["failure"]
        return preview["name"]

    def saved(self, group):
        return tomllib.loads(self.config.read_text()).get("apps", {}).get(group, [])

    def shortcut(self, title, command, icon="sample"):
        self.write(f".local/share/applications/{title}.desktop", SHORTCUT.format(title, command, icon))

    def test_the_real_package_name_is_saved(self):
        for typed, real in (("quill", "quill-editor"), ("Ember", "ember"), ("sketch", "sketch-bin")):
            self.assertEqual(self.remember(typed, "install"), real)
            self.assertIn(real, self.saved("install"))
            self.assertNotIn(typed, self.saved("install"))
        self.assertEqual(self.remember("sketch", "packages"), "sketch-bin")
        self.assertEqual(self.saved("packages"), ["sketch-bin"])
        # This one is installed, but it did not come from a repository.
        self.assertIn("remember quill-editor aur", self.remember("quill", "packages", fail=True))

    def test_unknown_names_need_an_explicit_aur_choice(self):
        for action in ("install", "packages"):
            self.assertIn("apps remember nowhere aur", self.remember("nowhere", action, fail=True))
        for action in ("remove", "ignore"):
            self.assertIn("Check the spelling", self.remember("nowhere", action, fail=True))
        self.assertEqual(self.remember("nowhere", "aur"), "nowhere")
        self.assertEqual(self.saved("aur"), ["nowhere"])
        # A saved name can always be cleared, even when nothing else knows it.
        self.remember("nowhere", "forget")
        self.assertEqual(self.saved("aur"), [])
        self.config.write_text('[apps]\naur = ["nowhere"]\n[sample]\nkey = 1\n')
        self.cli("apps", fail=True)  # Even when the rest of the file does not load.
        self.assertEqual(self.remember("nowhere", "forget"), "nowhere")

    def test_a_known_aur_package_can_be_excluded_when_it_is_not_installed(self):
        self.remember("nowhere", "aur")
        self.assertEqual(self.remember("nowhere", "remove"), "nowhere")
        self.assertEqual((self.saved("aur"), self.saved("remove")), ([], ["nowhere"]))
        self.write(".local/state/omasync/aur.json", '["elsewhere"]')
        self.assertEqual(self.remember("elsewhere", "ignore"), "elsewhere")

    def test_an_exact_package_name_wins_over_a_loose_search_match(self):
        self.fake_pacman(
            installed={"example-quill-bin": "example-quill-bin"},
            repository={"quill": "quill", "quill-desktop": "quill-desktop"},
        )
        code = """
import apps
row = dict(name="example-quill-bin", display_name="Example", search_aliases=["quill", "pen"],
    route=[], installer_kind="package", installed=True)
apps.enriched_catalog = lambda: {}
assert apps.find_app([row], "quill")["name"] == "quill"
assert apps.find_app([row], "pen") is row
assert apps.find_app([row], "example") is row
"""
        self.py(code)

    def test_install_remove_and_remember_agree_on_an_exact_name(self):
        self.fake_pacman(
            installed={"lumen": "lumen"}, repository={k: k for k in ("lumen", "mica", "vellum")}
        )
        for title in ("Mica", "Vellum", "VELLUM"):
            self.shortcut(title, "omarchy-launch-webapp https://sample.example/", "web-browser")
        preview = self.cli("--dry-run", "apps", "remember", "Mica", "install")
        self.assertEqual((preview["action"], preview["name"]), ("launcher-remember", "Mica"))
        self.assertIn("Only packages", self.remember("Mica", "packages", fail=True))
        for name in ("mica", "vellum"):  # Beats one shortcut, and settles a tie between two.
            self.assertEqual(self.remember(name, "install"), name)
            self.assertEqual(
                self.cli("--dry-run", "apps", "install", name), ["omarchy", "pkg", "add", name]
            )

    def test_a_displayed_name_wins_for_every_action(self):
        code = """
import apps
apps.enriched_catalog = lambda: {}
apps.defaults = lambda: set()
apps.run = lambda *a, **kw: "lumen" if a[:2] == ("pacman", "-Qq") else ""
row = dict(name="dev-lumen", display_name="Lumen (mise)", search_aliases=["lumen"],
    route=["dev-env", "lumen"], installer_kind="omarchy", installed=False)
assert apps.find_app([row], "lumen") is row
for action in ("install", "remove", "ignore", "forget"):
    assert apps.saved_name([row], "lumen", action) == "dev-lumen"
"""
        self.py(code)

    def test_a_name_that_several_packages_provide_is_refused(self):
        self.fake_pacman(
            repository={"runtime": ["rt-one", "rt-two"], "rt-one": "rt-one", "rt-two": "rt-two"}
        )
        for args in (("remember", "runtime", "install"), ("install", "runtime")):
            failure = self.cli("--dry-run", "apps", *args, fail=True)["failure"]
            self.assertIn("Use an exact name: rt-one, rt-two", failure)
        self.assertEqual(self.remember("rt-two", "install"), "rt-two")

    def test_a_broken_database_refuses_guesses_but_not_listed_names(self):
        code = """
import apps
apps.enriched_catalog = lambda: {}
apps.defaults = lambda: {"sketch"}
apps.run = lambda *a, **kw: ""
apps.pacman_sync_lookup = lambda key: ("error", "broken")
apps.sync_db_findings = lambda: ["extra.db is missing"]
def row(name, label, **kw):
    return dict(dict(name=name, display_name=label, search_aliases=["quill"], route=[],
        installer_kind="package", installed=False), **kw)
loose, default, web = row("example", "Example"), row("sketch", "Sketch", default=True), row("launcher:Docs", "Docs", app_type="web")
rows = [loose, default, web]
try:
    apps.find_app(rows, "quill")
except ValueError as exc:
    assert "omarchy-update" in str(exc), exc
else:
    raise AssertionError("guessed from a loose match")
assert apps.saved_name(rows, "sketch", "remove") == "sketch"
assert apps.saved_name(rows, "Docs", "install") == "launcher:Docs"
assert apps.saved_name(rows, "recorded", "remove", known={"recorded"}) == "recorded"
"""
        self.py(code)

    def test_extra_previews_refuse_a_review_token_like_the_real_command(self):
        for dry in ((), ("--dry-run",)):
            args = ("apps", "remember", "plugin:https://github.com/example/clock", "install")
            failure = self.cli(*dry, *args, "--expect-review", "abc", fail=True)["failure"]
            self.assertIn("only to a custom launcher", failure)

    def test_install_and_remove_resolve_provided_names(self):
        for typed, real in (("sketch", "sketch-bin"), ("mica", "mica")):
            result = self.cli("--dry-run", "apps", "install", typed)
            self.assertEqual(result, ["omarchy", "pkg", "add", real])
        result = self.cli("--dry-run", "apps", "remove", "quill")
        self.assertEqual(result, ["sudo", "pacman", "-R", "--", "quill-editor"])
        self.assertEqual(
            self.cli("--dry-run", "apps", "install", "nowhere"), ["yay", "-Sa", "--", "nowhere"]
        )

    def test_a_package_name_is_kept_when_another_package_provides_it(self):
        self.fake_pacman(
            installed={"node": "node-lts", "node-lts": "node-lts"},
            repository={"node": "node", "node-lts": "node-lts"},
            defaults=["node"],
        )
        for action in ("install", "remove", "ignore"):
            self.assertEqual(self.remember("node", action), "node")
        self.assertEqual(self.remember("node-lts", "install"), "node-lts")

    def test_a_saved_provider_marks_the_default_it_provides(self):
        self.fake_pacman(
            repository={"sketch": "sketch-bin", "sketch-bin": "sketch-bin"}, defaults=["sketch"]
        )
        self.assertEqual(self.remember("sketch", "install"), "sketch-bin")
        rows = [r for r in self.cli("apps") if "sketch" in r["name"]]
        self.assertEqual([(r["name"], r["desired"]) for r in rows], [("sketch-bin", "install")])

    def test_a_missing_database_never_counts_as_a_clean_miss(self):
        self.py("""
import apps
from common import RunResult
apps.run = lambda *a, **kw: RunResult(1, b"", b"error: target not found: sketch")
apps.sync_db_findings = lambda: []
assert apps.repository_provider("sketch") == ""
apps.sync_db_findings = lambda: ["extra.db is missing"]
try:
    apps.repository_provider("sketch")
except ValueError as exc:
    assert "omarchy-update" in str(exc), exc
else:
    raise AssertionError("treated a missing database as a clean miss")
""")

    def test_a_provided_name_is_classified_as_its_package(self):
        self.py("""
import app_catalog, apps
assert app_catalog.classify_package("nvim", provider="neovim")[0] == ["editor"]
assert apps.package_type("neovim", "") == "tui"
""")

    def test_ambiguous_names_are_refused(self):
        self.shortcut("Demo", "omarchy-launch-webapp https://demo.example/")
        self.shortcut("DEMO", "omarchy-launch-webapp https://other.example/")
        failure = self.remember("demo", "install", fail=True)
        self.assertIn("matches more than one item", failure)
        self.assertIn("launcher:DEMO, launcher:Demo", failure)

    def test_refusals_do_not_repeat_a_private_url(self):
        for action in ("install", "aur", "packages", "forget", "skip"):
            failure = self.remember("https://user:hidden@sample.invalid/x", action, fail=True)
            self.assertNotIn("hidden", failure)
            self.assertNotIn("sample.invalid", failure)

    def test_a_package_wins_over_a_shortcut_omasync_cannot_manage(self):
        self.shortcut("Mica", "mica --open")
        self.assertEqual(self.remember("Mica", "install", fail=True)[:13], "Omasync found")
        self.assertEqual(self.remember("mica", "install"), "mica")
        code = """
import apps, configuration as c
rows = apps.inventory(c.config())
assert any(r["name"] == "launcher:Mica" for r in rows)
assert apps.lookup(rows, "mica")["name"] == "mica"
assert apps.lookup(rows, "launcher:Mica")["name"] == "launcher:Mica"
"""
        self.py(code)

    def test_unmanaged_lists_only_launchers_omasync_can_manage(self):
        self.shortcut("Docs", "omarchy-launch-webapp https://docs.example/", "web-browser")
        self.shortcut("Mica", "mica --open")
        rows = self.cli("apps", "unmanaged")
        launchers = [row["name"] for row in rows if row["name"].startswith("launcher:")]
        self.assertEqual(launchers, ["launcher:Docs"])

    def test_plan_says_how_to_apply_only_when_something_is_pending(self):
        self.assertEqual(self.cmd(CLI, "plan").strip(), "Nothing to apply.")
        self.assertEqual(self.cli("plan"), [])
        self.config.write_text('version = 1\n[apps]\ninstall = ["mica"]\n')
        self.write(".config/omasync/profiles/desk.toml", '[apps]\ninstall = ["sketch-bin"]\n')
        text = self.cmd(CLI, "plan")
        self.assertIn("mica", text)
        self.assertTrue(
            text.rstrip().endswith("Run omasync apply to review and make these changes."), text
        )
        self.assertIn("Run omasync profile use desk to", self.cmd(CLI, "plan", "desk"))
        self.assertNotIn("omasync apply", json.dumps(self.cli("plan")))

    def test_an_advisory_only_plan_does_not_ask_for_apply(self):
        self.py(f"""
import importlib.machinery, importlib.util
loader = importlib.machinery.SourceFileLoader("cli_mod", {str(CLI)!r})
mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("cli_mod", loader))
loader.exec_module(mod)
assert mod._plan_note([{{"kind": "info", "advisory": True}}, {{"kind": "plugin-drift"}}], []) == ""
assert "omasync apply" in mod._plan_note([{{"kind": "info", "advisory": True}}, {{"kind": "install"}}], [])
""")

    def test_completion_offers_timer_and_its_actions(self):
        for words, expected in (
            ("omasync tim", ["timer"]),
            ("omasync timer ", ["status", "enable", "disable"]),
            ("omasync defaults save ", ["agent", "browser", "dictation", "editor", "terminal", "all"]),
        ):
            parts = words.split(" ")
            script = (
                f"source {ROOT / 'shell.bash'}; COMP_WORDS=({' '.join(p or chr(39) * 2 for p in parts)}); "
                f"COMP_CWORD={len(parts) - 1}; _omasync_complete; printf '%s\\n' \"${{COMPREPLY[@]}}\""
            )
            out = subprocess.run(
                ["bash", "-c", script], capture_output=True, text=True, check=True
            ).stdout
            self.assertEqual(out.split(), expected)


if __name__ == "__main__":
    unittest.main()

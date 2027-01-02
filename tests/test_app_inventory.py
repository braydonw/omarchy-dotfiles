"""App names, catalog discovery, installed state, and the Apps and Extras inventories."""

import json
import shlex
import subprocess
import tomllib
import unittest
from pathlib import Path

from support.paths import CLI, ROOT
from support.sandbox import DotfilesCase, SandboxCase

SHORTCUT = "[Desktop Entry]\nType=Application\nName={0}\nExec={1}\nIcon={2}\n"


class AppNameTests(DotfilesCase):
    """Typed app names resolve to the real package to save, install, or remove."""

    def setUp(self):
        super().setUp()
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

    def test_a_provider_whose_name_means_another_app_is_saved_literally_or_refused(self):
        self.fake_pacman(
            repository={"sample-editor": "emacs", "emacs": "emacs", "omarchy-emacs": "omarchy-emacs"}
        )
        failure = self.remember("sample-editor", "install", fail=True)
        self.assertIn("omasync apps remember sample-editor packages", failure)
        self.assertEqual(self.remember("sample-editor", "packages"), "emacs")
        plan = [(x["kind"], x["name"]) for x in self.cli("plan") if x["kind"] == "install"]
        self.assertEqual(plan, [("install", "emacs")])
        self.assertEqual(self.remember("sample-editor", "install"), "emacs")
        self.assertEqual(self.saved("packages"), ["emacs"])
        self.remember("sample-editor", "forget")
        self.assertEqual(self.saved("packages"), [])
        for name in ("omarchy-emacs", "emacs"):
            self.config.write_text(f'[apps]\ninstall = ["{name}"]\n')
            self.remember("sample-editor", "forget")
            self.assertEqual(self.saved("install"), [name])
        self.fake_pacman(
            repository={"sample-editor": "emacs", "emacs": "emacs", "omarchy-emacs": "omarchy-emacs"},
            defaults=["sample-editor"],
        )
        for before, after in (('"emacs"', ["emacs"]), ('"emacs", "sample-editor"', ["emacs"])):
            self.config.write_text(f"[apps]\ninstall = [{before}]\n")
            self.remember("sample-editor", "forget")
            self.assertEqual(self.saved("install"), after)
        local = self.write(".config/omasync/local.toml", '[apps]\npackages = ["emacs"]\n')
        self.config.write_text("version = 1\n")
        self.assertIn("packages", self.remember("sample-editor", "install", "shared", fail=True))
        self.assertEqual(self.remember("sample-editor", "install", "local"), "emacs")
        self.config.write_text('[apps]\ninstall = ["emacs"]\n')
        self.remember("sample-editor", "forget", "shared")
        self.assertEqual(self.saved("install"), ["emacs"])
        self.write(".config/omasync/profiles/desk.toml", '[apps]\npackages = ["emacs"]\n')
        local.write_text('[machine]\nprofile = "desk"\n')
        self.config.write_text("version = 1\n")
        for action in ("install", "remove", "ignore"):
            failure = self.remember("sample-editor", action, "local", fail=True)
            self.assertIn(f"apps.{action} reads emacs as omarchy-emacs", failure)
        self.config.write_text('[apps]\npackages = ["emacs"]\n')
        for action in ("install", "remove", "ignore"):
            self.assertEqual(self.remember("sample-editor", action, "local"), "emacs")
        local.write_text('[apps]\nremove = ["emacs", "sample-editor"]\n')
        self.remember("sample-editor", "forget", "local")
        self.assertNotIn("emacs", local.read_text())

    def test_an_installed_package_named_like_another_app_is_not_saved_as_that_app(self):
        both = {"emacs": "emacs", "omarchy-emacs": "omarchy-emacs"}
        for installed in ({"emacs": "emacs"}, both, {}):
            self.fake_pacman(installed=installed, repository=both)
            self.config.write_text("version = 1\n")
            for scope, suffix in (("shared", ""), ("local", " local")):
                failure = self.remember("emacs", "install", scope, fail=True)
                self.assertIn("apps.install reads emacs as omarchy-emacs", failure)
                self.assertIn(f"omasync apps remember emacs packages{suffix}.", failure)
            for action in ("remove", "ignore"):
                failure = self.remember("emacs", action, fail=True)
                self.assertIn(f"apps.{action} reads emacs as omarchy-emacs", failure)
                self.assertNotIn("apps remember", failure)
            self.assertEqual(self.remember("emacs", "packages"), "emacs")
            plan = [x["name"] for x in self.cli("plan") if x["kind"] == "install"]
            self.assertEqual(plan, [] if installed else ["emacs"])
            self.assertEqual(self.remember("emacs", "install"), "emacs")
            self.assertEqual((self.saved("packages"), self.saved("install")), (["emacs"], []))
        self.fake_pacman(installed={"emacs": "emacs"}, repository=both)
        self.config.write_text('[apps]\ninstall = ["emacs"]\n')
        self.remember("emacs", "install", fail=True)
        self.remember("emacs", "packages")
        self.assertEqual((self.saved("packages"), self.saved("install")), (["emacs"], []))
        self.assertEqual([x for x in self.cli("plan") if x["kind"] == "install"], [])
        self.remember("emacs", "forget")
        self.assertEqual((self.saved("packages"), self.saved("install")), ([], []))

    def test_a_pin_in_another_file_keeps_its_meaning(self):
        both = {"emacs": "emacs", "omarchy-emacs": "omarchy-emacs"}
        self.fake_pacman(installed={"emacs": "emacs"}, repository=both)
        local = self.write(".config/omasync/local.toml", "")
        self.config.write_text('[apps]\npackages = ["emacs"]\n')
        for action in ("remove", "ignore"):
            self.assertEqual(self.remember("emacs", action, "local"), "emacs")
            self.assertEqual(tomllib.loads(local.read_text())["apps"][action], ["emacs"])
        self.assertEqual(self.remember("emacs", "install", "local"), "emacs")
        self.assertEqual(tomllib.loads(local.read_text())["apps"]["packages"], ["emacs"])
        self.remember("emacs", "forget", "shared")
        self.assertEqual([x for x in self.cli("plan") if x["kind"] == "install"], [])
        self.write(".config/omasync/profiles/desk.toml", '[apps]\npackages = ["emacs"]\n')
        local.write_text('[machine]\nprofile = "desk"\n')
        for action in ("install", "remove", "ignore"):
            failure = self.remember("emacs", action, "local", fail=True)
            self.assertIn(f"apps.{action} reads emacs as omarchy-emacs", failure)

    def test_ignoring_a_failed_install_never_ignores_another_app(self):
        self.write(".config/omasync/profiles/desk.toml", '[apps]\npackages = ["emacs"]\n')
        local = self.write(".config/omasync/local.toml", "")
        for start in (
            '[machine]\nprofile = "desk"\n',
            '[apps]\npackages = ["emacs"]\n',
        ):
            local.write_text(start)
            self.py("""
import apps, configuration as c
def fail(*args):
    raise apps.InstallError("omarchy exited with 1")
apps.apply = fail
c.operations = lambda *a, **kw: [dict(kind="install", name="emacs", app={})]
c.refresh_custom_icons = lambda: None
before, asked = c.LOCAL.read_text(), []
def recover(key, error):
    asked.append(error)
    return "ignore" if len(asked) == 1 else "skip"
result = c.apply(None, lambda msg: None, lambda items: items, recover)
assert result["skipped"] == ["emacs"], result
assert len(asked) == 2 and "aliases omarchy-emacs" in asked[1], asked
assert c.LOCAL.read_text() == before
asked.clear()
def stop(key, error):
    asked.append(error)
    return "ignore" if len(asked) == 1 else "stop"
try:
    c.apply(None, lambda msg: None, lambda items: items, stop)
except apps.InstallError as exc:
    assert "exited with 1" in str(exc)
else:
    raise AssertionError("ignored failure without consent")
""")

    def test_names_known_from_the_aur_or_a_displayed_name(self):
        self.py("""
import apps
emacs = dict(name="omarchy-emacs", display_name="Emacs", search_aliases=["omarchy-emacs", "emacs"],
    route=["editor", "emacs"], installer_kind="omarchy", installed=False)
plain = dict(name="emacs", display_name="Emacs (pacman)", search_aliases=["emacs"], route=[],
    installer_kind="package", installed=True)
apps.enriched_catalog = lambda: {}
apps.defaults = lambda: set()
apps.run = lambda *a, **kw: ""
apps.pacman_sync_lookup = lambda key: (
    ("found", f"Name : {key}") if key in ("emacs", "omarchy-emacs") else ("not_found", ""))
apps.sync_db_findings = lambda: []
def refused(*args, **kw):
    try:
        apps.saved_name(*args, **kw)
    except ValueError as exc:
        return str(exc)
    raise AssertionError(args)
for scope, command in (("shared", "emacs packages."), ("desk", "emacs packages desk.")):
    assert command in refused([emacs], "emacs", "install", known={"emacs"}, scope=scope)
assert apps.saved_name([emacs], "emacs", "packages", known={"emacs"}) == "emacs"
assert apps.saved_name([emacs], "emacs", "packages") == "omarchy-emacs"
assert apps.saved_name([plain], "Emacs (pacman)", "forget", saved_in_scope={"emacs"}) == "emacs"
assert "Nothing is saved for the emacs package" in refused([plain], "Emacs (pacman)", "forget")
apps.pacman_sync_lookup = lambda key: ("error", "broken")
apps.sync_db_findings = lambda: ["extra.db is missing"]
assert "omarchy-update" in refused([plain], "emacs", "install")
assert "Manage the emacs package directly" in refused([plain], "emacs", "remove")
assert apps.saved_name([plain], "emacs", "forget", saved_in_scope={"emacs"}) == "emacs"
assert "Nothing is saved for the emacs package" in refused([plain], "emacs", "forget")
""")

    def test_an_older_duplicate_entry_does_not_mark_the_other_app(self):
        self.config.write_text('[apps]\ninstall = ["emacs"]\npackages = ["emacs"]\n')
        self.py("""
import configuration as c
prov = c.config_with_provenance()[1]
assert "omarchy-emacs" not in prov and prov["emacs"]["literal"], prov
""")
        both = {"emacs": "emacs", "omarchy-emacs": "omarchy-emacs"}
        self.fake_pacman(installed=both, repository=both)
        duplicate = 'install = ["emacs"]\npackages = ["emacs"]\n'
        local = self.write(".config/omasync/local.toml", "")
        for shared, here in (("", duplicate), (duplicate, "")):
            self.config.write_text(f'[apps]\nremove = ["omarchy-emacs"]\n{shared}')
            local.write_text(f"[apps]\n{here}")
            plan = [(x["kind"], x["name"]) for x in self.cli("plan")]
            self.assertEqual(plan, [("remove", "omarchy-emacs")])

    def test_clearing_an_unsaved_package_keeps_the_other_app(self):
        for name, other, recorded in (("emacs", "omarchy-emacs", "[]"), ("hex", "hex-bin", '["hex"]')):
            self.fake_pacman(installed={name: name}, repository={other: other})
            self.write(".local/state/omasync/aur.json", recorded)
            self.config.write_text(f'[apps]\ninstall = ["{other}"]\n')
            failure = self.remember(name, "forget", fail=True)
            self.assertIn(f"Nothing is saved for the {name} package", failure)
            self.assertEqual(self.saved("install"), [other])
            self.remember(other, "forget")
            self.assertEqual(self.saved("install"), [])

    def test_an_aur_package_named_like_another_app_points_to_the_aur_choice(self):
        self.fake_pacman(installed={"hex": "hex"}, repository={"hex-bin": "hex-bin"})
        for recorded in ("[]", '["hex"]'):
            self.write(".local/state/omasync/aur.json", recorded)
            self.config.write_text("version = 1\n")
            failure = self.remember("hex", "install", fail=True)
            self.assertIn("apps.install reads hex as hex-bin", failure)
            self.assertIn("omasync apps remember hex aur", failure)
            for action in ("remove", "ignore"):
                self.assertIn("reads hex as hex-bin", self.remember("hex", action, fail=True))
            self.config.write_text('[apps]\ninstall = ["hex"]\n')
            self.assertEqual(self.remember("hex", "aur"), "hex")
            self.assertEqual(self.cli("plan"), [])
            self.assertEqual(self.remember("hex", "install"), "hex")
            self.assertEqual((self.saved("aur"), self.saved("install")), (["hex"], []))
            self.remember("hex", "forget")
            self.assertEqual(self.saved("aur"), [])

    def test_a_broken_database_refuses_guesses_but_not_listed_names(self):
        code = """
import apps
apps.enriched_catalog = lambda: {}
apps.defaults = lambda: {"sketch", "nodejs"}
apps.run = lambda *a, **kw: "nodejs-lts-jod" if a == ("pacman", "-Qq", "--", "nodejs") else ""
apps.pacman_sync_lookup = lambda key: ("error", "broken")
apps.sync_db_findings = lambda: ["extra.db is missing"]
def row(name, label, **kw):
    return dict(dict(name=name, display_name=label, search_aliases=["quill"], route=[],
        installer_kind="package", installed=False), **kw)
loose = row("example", "Example")
default = row("sketch", "Sketch App", default=True)
web = row("launcher:Docs", "Docs", app_type="web")
node = row("nodejs-lts-jod", "Node.js", search_aliases=["nodejs"], default=True, installed=True)
rows = [loose, default, web, node]
for bad in ("quill", "docs"):
    try:
        apps.find_app(rows, bad)
    except ValueError as exc:
        assert "omarchy-update" in str(exc), (bad, exc)
    else:
        raise AssertionError(f"guessed from {bad}")
for args in (("nodejs", "install"), ("sketch", "forget")):
    try:
        apps.saved_name(rows, *args)
    except ValueError as exc:
        assert "omarchy-update" in str(exc), (args, exc)
    else:
        raise AssertionError(f"guessed for {args}")
assert apps.saved_name(rows, "Sketch App", "forget", saved_in_scope={"sketch"}) == "sketch"
assert apps.saved_name(rows, "sketch", "remove") == "sketch"
assert apps.saved_name(rows, "Docs", "install") == "launcher:Docs"
assert apps.saved_name(rows, "recorded", "remove", known={"recorded"}) == "recorded"
"""
        self.py(code)

    def test_a_resolved_provider_never_fuzzy_matches_an_alias_or_shortcut(self):
        self.shortcut("Sketch-Bin", "omarchy-launch-webapp https://sketch.example/", "web-browser")
        self.assertEqual(self.remember("sketch", "install"), "sketch-bin")
        self.assertEqual(
            self.cli("--dry-run", "apps", "install", "sketch"), ["omarchy", "pkg", "add", "sketch-bin"]
        )
        code = """
import apps
apps.enriched_catalog = lambda: {
    "dingtalk-bin": dict(key="dingtalk-bin", display_name="DingTalk", category_path=["service"],
        search_aliases=["dingtalk-bin", "dingtalk"], route=["service", "dingtalk"],
        installer_kind="omarchy", eligible=False, note=""),
}
apps.defaults = lambda: set()
apps.run = lambda *a, **kw: ""
apps.pacman_sync_lookup = lambda key: ("found", f"Name : {key}") if key in ("code", "dingtalk-bin") else ("not_found", "")
apps.sync_db_findings = lambda: []
apps._only_provider = lambda key: {"runtime": "code", "dingtalk": "dingtalk-bin"}.get(key, "")
alias_row = dict(name="t3code-bin", display_name="T3 Code", search_aliases=["t3code-bin", "code"],
    route=["ai", "t3", "code"], installer_kind="omarchy", installed=False)
found = apps.find_app([alias_row], "runtime")
assert found["name"] == "code", found
assert apps.saved_name([alias_row], "runtime", "install") == "code"
gated = apps.find_app([], "dingtalk")
assert gated["name"] == "dingtalk-bin" and not gated["eligible"], gated
try:
    apps.command(gated, "install")
except ValueError as exc:
    assert "not available" in str(exc), exc
else:
    raise AssertionError("bypassed region/eligibility gate for resolved provider")
"""
        self.py(code)

    def test_removing_a_dependency_package_and_pinning_a_repo_package(self):
        code = """
import apps
apps.enriched_catalog = lambda: {}
apps.defaults = lambda: set()
installed = {"dep-pkg": "dep-pkg", "awk": "gawk", "glibc": "glibc", "yay": "yay-bin"}
apps.run = lambda *a, **kw: installed.get(a[-1], "") if a[:2] == ("pacman", "-Qq") else ""
repo = {"python", "dep-pkg", "gawk", "quill", "omarchy-emacs", "emacs"}
apps.pacman_sync_lookup = lambda key: ("found", f"Name : {key}") if key in repo else ("not_found", "")
apps.sync_db_findings = lambda: []
dep = apps.find_app([], "dep-pkg")
assert dep["installed"] and dep["package"] and not dep["protected"], dep
assert apps.command(dep, "remove") == ["sudo", "pacman", "-R", "--", "dep-pkg"]
virt = apps.find_app([], "awk")
assert virt["name"] == "gawk" and virt["package"], virt
assert apps.command(virt, "remove") == ["sudo", "pacman", "-R", "--", "gawk"]
for protected_name in ("glibc", "yay"):
    prot = apps.find_app([], protected_name)
    assert prot["protected"], (protected_name, prot)
    try:
        apps.command(prot, "remove")
    except ValueError as exc:
        assert "manually" in str(exc), exc
    else:
        raise AssertionError(f"allowed removing protected dependency {protected_name}")
dev = dict(name="dev-python", display_name="Python", search_aliases=["dev-python", "python"],
    route=["dev-env", "python"], installer_kind="omarchy", installed=False)
aur_display = dict(name="quill-bin", display_name="Quill", search_aliases=["quill-bin", "quill"],
    route=[], installer_kind="aur", installed=True)
omarchy_emacs = dict(name="omarchy-emacs", display_name="Emacs", search_aliases=["omarchy-emacs", "emacs"],
    route=["editor", "emacs"], installer_kind="omarchy", installed=False)
assert apps.saved_name([dev], "python", "install") == "dev-python"
assert apps.saved_name([dev], "python", "packages") == "python"
assert apps.saved_name([aur_display], "quill", "packages") == "quill"
assert apps.saved_name([omarchy_emacs], "emacs", "packages") == "omarchy-emacs"
"""
        self.py(code)
        for virt, provider in (("yay", "yay-bin"), ("git", "git-alt")):
            for is_default in (False, True):
                for is_explicit in (False, True):
                    for saved_group in (None, "install", "ignore", "remove", "aur"):
                        self.config.write_text(
                            f'version = 1\n[apps]\n{saved_group} = ["{virt}"]\n'
                            if saved_group
                            else "version = 1\n"
                        )
                        self.fake_pacman(
                            installed={virt: provider, provider: provider, "ember": "ember"},
                            defaults=[virt] if is_default else [],
                            explicit=[provider, "ember"] if is_explicit else ["ember"],
                        )
                        for target in (virt, provider):
                            failure = self.cli("--dry-run", "apps", "remove", target, fail=True)[
                                "failure"
                            ]
                            self.assertIn(
                                "manually", failure, (virt, is_default, is_explicit, saved_group)
                            )
        self.config.write_text("version = 1\n")
        self.assertEqual(
            self.cli("--dry-run", "apps", "remove", "ember"), ["sudo", "pacman", "-R", "--", "ember"]
        )

    def test_a_protected_package_cannot_be_saved_for_removal(self):
        self.fake_pacman(
            installed={"git": "git", "yay": "yay-bin", "yay-bin": "yay-bin", "ember": "ember"},
            repository={"linux": "linux"},
        )
        for typed, real in (("git", "git"), ("yay", "yay-bin"), ("yay-bin", "yay-bin"), ("linux",) * 2):
            failure = self.remember(typed, "remove", fail=True)
            self.assertEqual(failure, f"{real} is a protected package, so Omasync never removes it.")
        self.write(".local/state/omasync/aur.json", '["yay-bin", "ember"]')
        self.assertIn("protected package", self.remember("yay-bin", "remove", fail=True))
        self.assertEqual(self.remember("ember", "remove"), "ember")
        for action in ("install", "ignore", "forget"):
            self.assertEqual(self.remember("git", action), "git")
        self.assertEqual(self.saved("remove"), ["ember"])
        self.write(".local/state/omasync/aur.json", "[]")
        self.config.write_text('version = 1\n[apps]\naur = ["yay-bin"]\n')
        self.assertIn("protected package", self.remember("yay-bin", "remove", fail=True))
        manifest = '{"id": "braydonw.omasync", "name": "Omasync", "version": "1.0.0"}'
        plugin = self.write(".config/omarchy/plugins/braydonw.omasync/manifest.json", manifest).parent
        self.cmd("git", "init", "-q", str(plugin))
        self.cmd(
            *("git", "-C", str(plugin), "remote", "add", "origin"),
            "https://github.com/braydonw/omasync",
        )
        self.config.write_text(
            'version = 1\n[plugins]\ninstall = ["https://github.com/braydonw/omasync"]\n'
        )
        self.assertEqual(self.remember("Omasync", "remove", fail=True), "Unknown preference")

    def test_a_protected_package_named_like_another_app_keeps_both_rules(self):
        self.fake_pacman(installed={"hex": "hex", "yay": "hex"}, repository={"hex-bin": "hex-bin"})
        for recorded in ("[]", '["hex"]'):
            self.write(".local/state/omasync/aur.json", recorded)
            self.config.write_text('[apps]\ninstall = ["hex-bin"]\n')
            self.assertIn("hex is a protected package", self.remember("hex", "remove", fail=True))
            self.assertIn("omasync apps remember hex aur", self.remember("hex", "install", fail=True))
            self.assertIn("reads hex as hex-bin", self.remember("hex", "ignore", fail=True))
            self.assertIn("Nothing is saved for the hex", self.remember("hex", "forget", fail=True))
            self.assertEqual(self.saved("install"), ["hex-bin"])

    def test_the_plan_explains_a_saved_removal_of_a_protected_package(self):
        self.fake_pacman(
            installed={"git": "git", "yay": "yay-bin", "yay-bin": "yay-bin", "ember": "ember"},
            defaults=["yay"],
        )
        local = self.write(".config/omasync/local.toml", '[apps]\nremove = ["yay"]\n')
        self.config.write_text('version = 1\n[apps]\nremove = ["git", "linux"]\n')
        plan = self.cli("plan")
        self.assertEqual(
            [(r["kind"], r["name"]) for r in plan], [("package-protected", r) for r in ("git", "yay")]
        )
        self.assertTrue(all(r["advisory"] for r in plan))
        text = self.cmd(CLI, "plan")
        self.assertIn("Omasync never removes it", text)
        self.assertNotIn("omasync apply", text)
        self.assertEqual(self.cli("--yes", "apply")["applied"], 0)
        for row, scope in zip(plan, ("shared", "local")):
            command = f"omasync apps remember {row['name']} forget {scope}"
            self.assertIn(command, row["value"])
            self.cli(*command.split()[1:])
        self.assertEqual(self.cli("plan"), [])
        self.assertNotIn("yay", local.read_text())
        desk = self.write(".config/omasync/profiles/desk.toml", '[apps]\nremove = ["git"]\n')
        (row,) = self.cli("plan", "desk")
        self.assertIn("omasync apps remember git forget desk", row["value"])
        self.cli("apps", "remember", "git", "forget", "desk")
        self.assertNotIn("git", desk.read_text())
        self.config.write_text('version = 1\n[apps]\nremove = ["ember", "yay-bin"]\n')
        self.assertEqual(
            [(r["kind"], r["name"]) for r in self.cli("plan")],
            [("package-protected", "yay-bin"), ("remove", "ember")],
        )
        self.assertIn("omasync apply", self.cmd(CLI, "plan"))

    def test_launcher_previews_agree_with_real_command(self):
        omarchy = Path(self.env["OMARCHY_PATH"])
        (omarchy / "default/regions/us").mkdir(parents=True, exist_ok=True)
        (omarchy / "default/regions/us/applications").write_text("Maps\nFoo&Bar\n")
        (omarchy / "applications").mkdir(parents=True, exist_ok=True)
        for title in ("Maps", "Foo&Bar"):
            (omarchy / "applications" / f"{title}.desktop").write_text(
                SHORTCUT.format(title, "omarchy-launch-webapp https://sample.example/", "web-browser")
            )
        failure = self.remember("launcher:Maps", "install", "--expect-review", "abc", fail=True)
        self.assertIn("only to a custom launcher", failure)
        self.assertEqual(self.remember("launcher:Foo&Bar", "install"), "Foo&Bar")
        self.shortcut("Notes", "omarchy-launch-webapp https://notes.example/", "web-browser")
        stale = self.remember("launcher:Notes", "install", "--expect-review", "stale", fail=True)
        self.assertIn("changed after the review", stale)
        self.assertEqual(self.remember("launcher:Notes", "install"), "Notes")
        stale_forget = self.remember("launcher:Notes", "forget", "--expect-review", "stale", fail=True)
        self.assertIn("changed after the review", stale_forget)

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
assert app_catalog.classify_package("my-lib", provider="libfoo")[0] == ["system", "libraries"]
assert app_catalog.classify_package("jack", provider="pipewire-jack")[0] == ["system", "core"]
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
            ("omasync timer ", ["status", "enable"]),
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

    def damage_databases(self):
        for database in (self.base / "fake-pacman").glob("*.db"):
            database.write_bytes(b"damaged")

    def test_a_damaged_database_marks_saved_names_as_unresolved(self):
        self.fake_pacman(
            installed={"ember": "ember"},
            repository={"quill": "quill-editor", "quill-editor": "quill-editor"},
            defaults=["quill", "ember"],
        )
        self.config.write_text('version = 1\n[apps]\ninstall = ["quill"]\n')
        rows = {row["name"]: row for row in self.cli("apps", "all")}
        self.assertEqual(rows["quill"]["unresolved"] + rows["ember"]["unresolved"], "")
        self.assertEqual([item["name"] for item in self.cli("plan")], ["quill"])
        self.damage_databases()
        rows = {row["name"]: row for row in self.cli("apps", "all")}
        self.assertIn("Could not check enabled repositories for quill.", rows["quill"]["unresolved"])
        self.assertIn("omarchy-update", rows["quill"]["unresolved"])
        self.assertEqual(rows["ember"]["unresolved"], "")
        self.assertEqual(self.cli("plan", fail=True)["failure"], rows["quill"]["unresolved"])

    def test_a_displayed_shortcut_name_survives_a_failed_repository_check(self):
        self.shortcut("Docs", "omarchy-launch-webapp https://docs.example/", "web-browser")
        self.damage_databases()
        code = """
import apps, configuration as c
rows = apps.inventory(c.config())
assert apps.find_app(rows, "Docs")["name"] == "launcher:Docs"
try:
    apps.find_app(rows, "docs")
except ValueError as exc:
    assert "Could not check enabled repositories for docs" in str(exc), exc
else:
    raise AssertionError("lowercase package-shaped name bypassed broken sync DB check")
"""
        self.py(code)
        # A name that nothing lists cannot be checked, so it is refused.
        failure = self.cli("--dry-run", "apps", "install", "nowhere", fail=True)["failure"]
        self.assertIn("Could not check enabled repositories for nowhere.", failure)


class InventoryTests(SandboxCase):
    """Rows, installed state, and saved preferences for packages, tools, and shortcuts."""

    def test_app_categories(self):
        self.py("""
import apps
for key,kind in {"nut":"system","xpadneo-dkms":"system","opencode":"tui","nodejs":"cli",
                 "bitwarden-cli":"cli","t3code-bin":"native","unknown-package":"unknown"}.items():
    assert apps.package_type(key,"")==kind
""")

    def test_mise_display_suffix_and_plain_name_lookup(self):
        self.write(".local/share/mise/installs/node/26.1.0/bin/node", "")
        self.write(".local/share/mise/installs/ruby/3.3.0/bin/ruby", "")
        self.write(".config/mise/conf.d/omasync-bitwarden.toml", '[tools]\nbitwarden = "latest"\n')
        self.write(
            "stock/default/omarchy/omarchy-menu.jsonc",
            json.dumps(
                {
                    "install.service.bitwarden": {
                        "label": "Bitwarden",
                        "action": "omarchy-install-and-launch Bitwarden bitwarden bitwarden",
                    },
                    **{
                        f"install.development.{env}": {
                            "label": label,
                            "action": f"omarchy-install-dev-env {env}",
                        }
                        for env, label in {
                            "node": "Node.js",
                            "ruby": "Ruby on Rails",
                            "rust": "Rust",
                            "python": "Python",
                            "laravel": "Laravel",
                        }.items()
                    },
                }
            ),
        )
        self.py("""
import json
import apps, configuration as c
apps.OM = apps.HOME / "stock"
apps.LOCAL_DB = apps.HOME / "pacman-local"
apps.APPLICATIONS = apps.HOME / "usr-apps"
apps._region = lambda: "global"
apps.defaults = lambda: set()
apps.catalog = lambda: {
    "dev-node": ("dev-env", ["dev-env", "node"], "node"),
    "dev-ruby": ("dev-env", ["dev-env", "ruby"], "ruby"),
    "dev-rust": ("dev-env", ["dev-env", "rust"], "rust"),
    "dev-ocaml": ("dev-env", ["dev-env", "ocaml"], "ocaml"),
    "dev-python": ("dev-env", ["dev-env", "python"], "python"),
    "dev-laravel": ("dev-env", ["dev-env", "laravel"], "laravel"),
}
apps.launchers = lambda: set()
def fake_run(*args, **kw):
    if args[:2] == ("pacman", "-Q"):
        return "nodejs 26.15.1-1"
    if args[:2] == ("pacman", "-Qqe"):
        return "nodejs"
    if args[:2] == ("mise", "which"):
        return "bitwarden"
    return ""
apps.run = fake_run
which = {"mise": "/usr/bin/mise", "rustc": "/usr/bin/rustc", "ocaml": "/usr/bin/ocaml", "laravel": "/usr/bin/laravel"}
apps.shutil.which = lambda cmd: which.get(cmd)
conf, prov = c.config_with_provenance()
rows = {r["name"]: r for r in apps.inventory(conf, "all", provenance=prov)}
assert rows["dev-node"]["display_name"] == "Node.js (mise)", rows["dev-node"]
assert rows["dev-node"]["name"] == "dev-node"
assert rows["dev-node"]["installed"] is True
assert "node.js" in rows["dev-node"]["search_aliases"]
assert "(mise)" not in " ".join(rows["dev-node"]["search_aliases"])
assert rows["dev-ruby"]["display_name"] == "Ruby on Rails (mise)", rows["dev-ruby"]
assert rows["dev-rust"]["display_name"] == "Rust", rows["dev-rust"]
assert rows["dev-rust"]["installed"] is True
assert rows["dev-laravel"]["display_name"] == "Laravel" and rows["dev-laravel"]["installed"] is True
pinned = json.loads(json.dumps(conf))
pinned.setdefault("apps", {})["packages"] = ["bitwarden-cli"]
pinned_rows = {r["name"]: r for r in apps.inventory(pinned, "all")}
assert pinned_rows["bitwarden-cli"]["display_name"] == "Bitwarden CLI", pinned_rows["bitwarden-cli"]
assert pinned_rows["bitwarden-cli"]["installed"] is False
assert rows["dev-python"]["display_name"] == "Python", rows["dev-python"]
assert rows["dev-python"]["installed"] is False
# Without a menu label, the command's own argument is shown.
assert rows["dev-ocaml"]["display_name"] == "ocaml", rows["dev-ocaml"]
assert rows["nodejs"]["display_name"] == "Node.js (pacman)", rows["nodejs"]
assert "(mise)" not in rows["nodejs"]["display_name"]
assert rows["bitwarden-cli"]["display_name"] == "Bitwarden CLI (mise)", rows["bitwarden-cli"]
assert rows["bitwarden-cli"]["name"] == "bitwarden-cli"
assert rows["bitwarden-cli"]["source"] == "mise"
assert apps.lookup(list(rows.values()), "Node.js")["name"] == "dev-node"
assert apps.lookup(list(rows.values()), "dev-node")["name"] == "dev-node"

def fake_run_installed(*args, **kw):
    if args[:2] == ("pacman", "-Q"):
        return "bitwarden-cli 2026.1-1\\nnodejs 26.15.1-1"
    if args[:2] == ("pacman", "-Qqe"):
        return "bitwarden-cli\\nnodejs"
    if args[:2] == ("mise", "which"):
        return "bitwarden"
    return ""
apps.run = fake_run_installed
rows = {r["name"]: r for r in apps.inventory(conf, "all", provenance=prov)}
assert rows["bitwarden-cli"]["display_name"] == "Bitwarden CLI", rows["bitwarden-cli"]
assert rows["bitwarden-cli"]["source"] != "mise"
""")

    def test_app_types_and_preferences_are_independent_of_installation(self):
        self.write("stock/applications/Maps.desktop", "[Desktop Entry]\nExec=omarchy-launch-webapp %u")
        self.write(
            ".local/share/applications/Monitor.desktop", "[Desktop Entry]\nExec=omarchy-launch-tui btop"
        )
        rows = self.py("""
import apps,json
apps.OM = apps.HOME/"stock"
apps.LOCAL_DB = apps.HOME/"pacman-local"
apps.APPLICATIONS = apps.HOME/"usr-apps"
apps.defaults = lambda: {"localsend","btop"}
apps.catalog = lambda: {}
apps.launchers = lambda: {"Maps","Monitor"}
apps.run = lambda *args,**kw: "localsend 1.0\\nbtop 1.0" if args[1]=="-Q" else ""
cfg={"apps":{"remove":["localsend"]},"launchers":{"omarchy":{"install":["Maps"]}}}
print(json.dumps({r["name"]:[r["app_type"], r["installed"], r["desired"]]
                  for r in apps.inventory(cfg,"defaults")}))
""")
        self.assertEqual(
            json.loads(rows),
            {
                "localsend": ["native", True, "remove"],
                "btop": ["tui", True, ""],
                "launcher:Maps": ["web", False, "install"],
                "launcher:Monitor": ["tui", True, ""],
            },
        )

    def test_enriched_inventory_and_user_view(self):
        menu = {
            "install.service.bitwarden": {
                "label": "Bitwarden",
                "action": 'omarchy-install-and-launch "Bitwarden" "bitwarden bitwarden-cli" "bitwarden-desktop"',
            },
            "install.service.sample-curated": {
                "label": "Sample Curated",
                "action": "omarchy-pkg-add-curated sample-curated",
            },
            "install.service.cn-only": {
                "label": "CN Only",
                "when": "omarchy-region-cn",
                "action": "omarchy-pkg-add-curated cn-only-pkg",
            },
            "install.ai.cli.ollama": {
                "label": "Ollama",
                "action": "omarchy-install-ai-cli ollama",
            },
        }
        self.write("stock/default/omarchy/omarchy-menu.jsonc", json.dumps(menu))
        for title, exec_line in (
            ("Google Maps", "omarchy-launch-webapp https://maps.example/"),
            ("foot", "foot"),
        ):
            self.write(f"stock/applications/{title}.desktop", f"[Desktop Entry]\nExec={exec_line}\n")
        self.write(
            ".local/share/applications/Docs.desktop",
            "[Desktop Entry]\nName=Docs\nType=Application\nExec=omarchy-launch-webapp https://docs.example/\nIcon=web-browser\n",
        )
        self.write(
            ".local/share/applications/Unlisted.desktop",
            "[Desktop Entry]\nName=Unlisted\nType=Application\nExec=omarchy-launch-tui htop\nIcon=utilities-terminal\n",
        )
        self.write(
            ".config/omasync/config.toml",
            '[apps]\ninstall = ["absent-wanted", "sample-curated"]\nremove = ["localsend"]\n'
            'ignore = ["ignored-pkg"]\n'
            '[launchers.omarchy]\nremove = ["Google Maps"]\nignore = ["Ignored Web"]\n'
            '[[launchers.web]]\nname = "Docs"\nurl = "https://docs.example/"\n'
            '[[launchers.tui]]\nname = "Remote TUI"\ncommand = "top"\n',
        )
        self.write(
            ".local/share/applications/Ignored Web.desktop",
            "[Desktop Entry]\nName=Ignored Web\nType=Application\nExec=omarchy-launch-webapp https://ig.example/\nIcon=web-browser\n",
        )
        self.py("""
import apps, configuration as c
apps.OM = apps.HOME / "stock"
apps.LOCAL_DB = apps.HOME / "pacman-local"
apps.APPLICATIONS = apps.HOME / "usr-apps"
apps._region = lambda: "global"
apps.defaults = lambda: {"localsend", "btop"}
apps.catalog = lambda: {"firefox": ("browser", ["browser", "firefox"], "firefox")}
apps.launchers = lambda: {"Google Maps", "foot"}
def fake_run(*args, **kw):
    if args[:2] == ("pacman", "-Q"):
        return "localsend 1.0\\nbtop 1.0\\nignored-pkg 1.0\\nextra-pkg 2.0"
    if args[:2] == ("pacman", "-Qqe"):
        return "localsend\\nbtop\\nignored-pkg\\nextra-pkg"
    return ""
apps.run = fake_run

conf, prov = c.config_with_provenance()
all_rows = {r["name"]: r for r in apps.inventory(conf, "all", provenance=prov)}
expected_keys = {
    "display_name", "category_path", "search_aliases", "preference_scope",
    "preference_scopes", "installer_kind", "installer_packages", "note",
}
for r in all_rows.values():
    assert expected_keys <= set(r), f"Missing keys on {r['name']}"

# Non-eligible region and manual ollama metadata hidden when absent and unconfigured.
assert "cn-only-pkg" not in all_rows
assert "ollama" not in all_rows

# Bitwarden curated metadata & note.
bw = all_rows["bitwarden"]
assert bw["display_name"] == "Bitwarden"
assert bw["category_path"] == ["service"]
assert bw["installer_kind"] == "curated"
assert bw["installer_packages"] == ["bitwarden"]
assert bw["source"] == "Omarchy"
assert "Bitwarden CLI" in bw["note"]

# Stock web app vs stock internal launcher vs custom web/tui launchers.
assert all_rows["launcher:Google Maps"]["category_path"] == ["launchers", "web"]
assert all_rows["launcher:Google Maps"]["stock_launcher"]
assert not all_rows["launcher:Docs"]["stock_launcher"]
assert all_rows["launcher:Google Maps"]["installer_kind"] == "launcher"
assert all_rows["launcher:Google Maps"]["preference_scope"] == "shared"
assert all_rows["launcher:foot"]["category_path"] == ["launchers", "system"]
assert all_rows["launcher:Docs"]["category_path"] == ["launchers", "web"]
assert all_rows["launcher:Docs"]["installer_kind"] == "custom_launcher"
assert all_rows["launcher:Remote TUI"]["category_path"] == ["launchers", "tui"]
assert all_rows["launcher:Remote TUI"]["installer_kind"] == "custom_launcher"

# Catalog includes eligible curated items and routes, excludes launchers and ollama.
cat_rows = {r["name"]: r for r in apps.inventory(conf, "catalog", provenance=prov)}
assert "firefox" in cat_rows and "sample-curated" in cat_rows and "bitwarden" in cat_rows
assert "ollama" not in cat_rows and "cn-only-pkg" not in cat_rows
assert not any(name.startswith("launcher:") for name in cat_rows)

# Widened user ("My apps") view includes absent Keep installed and managed built-ins.
user_rows = {r["name"]: r for r in apps.inventory(conf, "user", provenance=prov)}
assert {
    "absent-wanted", "sample-curated", "localsend", "extra-pkg", "ignored-pkg",
    "launcher:Google Maps", "launcher:Docs", "launcher:Remote TUI", "launcher:Unlisted",
} <= set(user_rows)
assert "firefox" not in user_rows
assert "btop" not in user_rows
assert "launcher:foot" not in user_rows

# Unmanaged remains unchanged: excludes managed and ignored items.
unmanaged = {r["name"] for r in apps.inventory(conf, "unmanaged", provenance=prov)}
# Omasync cannot manage the unrecognized shortcut, so it is not listed.
assert unmanaged == {"extra-pkg"}
""")

    def test_preference_provenance_and_ignore_clearing(self):
        self.write(
            ".config/omasync/config.toml",
            '[apps]\ninstall = ["cli-basecamp", "alpha", "beta", "gamma"]\n'
            'remove = ["localsend"]\n'
            '[launchers.omarchy]\ninstall = ["Maps"]\n'
            '[[launchers.web]]\nname = "Docs"\nurl = "https://shared.example/"\n',
        )
        self.write(
            ".config/omasync/profiles/laptop.toml",
            '[apps]\nremove = ["alpha"]\nignore = ["beta"]\n'
            'install = ["vscode"]\n'
            '[[launchers.web]]\nname = "Docs"\nurl = "https://laptop.example/"\n',
        )
        self.write(
            ".config/omasync/local.toml",
            '[machine]\nprofile = "laptop"\n'
            '[apps]\ninstall = ["beta"]\nignore = ["gamma"]\n'
            '[launchers.omarchy]\nignore = ["Maps"]\n',
        )
        self.py("""
import apps, configuration as c
apps.OM = apps.HOME / "stock"
apps.LOCAL_DB = apps.HOME / "pacman-local"
apps.APPLICATIONS = apps.HOME / "usr-apps"
apps.defaults = lambda: {"localsend"}
apps.catalog = lambda: {
    "cli-basecamp": ("cli", ["cli", "basecamp"], "basecamp"),
    "visual-studio-code-bin": ("editor", ["editor", "vscode"], "vscode"),
}
apps.launchers = lambda: {"Maps"}
apps.subprocess.run = lambda *args, **kw: (_ for _ in ()).throw(AssertionError(f"unexpected subprocess call: {args}"))
apps.run = lambda *args, **kw: "gamma 1.0\\nlocalsend 1.0" if args[:2] == ("pacman", "-Q") else "gamma\\nlocalsend" if args[:2] == ("pacman", "-Qqe") else ""
conf, prov = c.config_with_provenance("laptop")
assert prov["basecamp-cli"] == {
    "actions_by_scope": {"shared": "install"},
    "scope": "shared", "scopes": ["shared"], "inherited_scope": "", "inherited_action": ""
}
assert prov["visual-studio-code-bin"] == {
    "actions_by_scope": {"laptop": "install"},
    "scope": "laptop", "scopes": ["laptop"], "inherited_scope": "", "inherited_action": ""
}
assert prov["alpha"] == {
    "actions_by_scope": {"shared": "install", "laptop": "remove"},
    "scope": "laptop", "scopes": ["shared", "laptop"], "inherited_scope": "shared", "inherited_action": "install"
}
assert prov["beta"] == {
    "actions_by_scope": {"shared": "install", "laptop": "ignore", "local": "install"},
    "scope": "local", "scopes": ["shared", "local"], "inherited_scope": "laptop", "inherited_action": "ignore"
}
assert prov["gamma"] == {
    "actions_by_scope": {"shared": "install", "local": "ignore"},
    "scope": "", "scopes": ["shared"], "inherited_scope": "", "inherited_action": ""
}
assert prov["launcher:Maps"] == {
    "actions_by_scope": {"shared": "install", "local": "ignore"},
    "scope": "", "scopes": ["shared"], "inherited_scope": "", "inherited_action": ""
}
assert prov["launcher:Docs"] == {
    "actions_by_scope": {"shared": "install", "laptop": "install"},
    "scope": "laptop", "scopes": ["shared", "laptop"], "inherited_scope": "shared", "inherited_action": "install"
}
# Never leak raw URLs or layer contents into provenance.
assert "https://" not in repr(prov)

rows = {r["name"]: r for r in apps.inventory(conf, "all", provenance=prov)}
assert rows["gamma"]["desired"] == ""
assert rows["gamma"]["preference_scope"] == ""
assert rows["gamma"]["preference_scopes"] == ["shared"]
assert rows["gamma"]["inherited_scope"] == ""
assert rows["gamma"]["inherited_action"] == ""
assert rows["alpha"]["preference_scope"] == "laptop"
assert rows["alpha"]["preference_scopes"] == ["shared", "laptop"]
assert rows["alpha"]["inherited_scope"] == "shared"
assert rows["alpha"]["inherited_action"] == "install"
assert rows["beta"]["preference_scope"] == "local"
assert rows["beta"]["inherited_scope"] == "laptop"
assert rows["beta"]["inherited_action"] == "ignore"
assert rows["basecamp-cli"]["preference_scope"] == "shared"
assert rows["visual-studio-code-bin"]["preference_scope"] == "laptop"
assert rows["launcher:Maps"]["preference_scope"] == ""
assert rows["launcher:Maps"]["preference_scopes"] == ["shared"]
unmanaged = {r["name"] for r in apps.inventory(conf, "unmanaged", provenance=prov)}
assert "gamma" not in unmanaged

# Clearing local on beta actually falls through to laptop's ignore, suppressing shared's install.
c.remember("beta", "forget", "local")
conf2, prov2 = c.config_with_provenance("laptop")
assert prov2["beta"] == {
    "actions_by_scope": {"shared":"install", "laptop":"ignore"},
    "scope": "", "scopes": ["shared"], "inherited_scope": "", "inherited_action": ""
}
apps.run = lambda *args, **kw: "beta 1.0\\ngamma 1.0\\nlocalsend 1.0" if args[:2] == ("pacman", "-Q") else "beta\\ngamma\\nlocalsend" if args[:2] == ("pacman", "-Qqe") else ""
rows2 = {r["name"]: r for r in apps.inventory(conf2, "all", provenance=prov2)}
assert rows2["beta"]["desired"] == ""
assert rows2["beta"]["preference_scope"] == ""
assert rows2["beta"]["preference_scopes"] == ["shared"]
assert rows2["beta"]["inherited_scope"] == ""
assert rows2["beta"]["inherited_action"] == ""
""")

    def test_bitwarden_herdr_independence_and_split_detection(self):
        menu = {
            "install.service.bitwarden": {
                "label": "Bitwarden",
                "action": 'omarchy-install-and-launch "Bitwarden" "bitwarden bitwarden-cli" "bitwarden-desktop"',
            },
            "install.ai.desktop.herdr": {
                "label": "Herdr",
                "action": "omarchy-install-ai-herdr",
            },
        }
        self.write("stock/default/omarchy/omarchy-menu.jsonc", json.dumps(menu))
        self.write(
            "stock/applications/Herdr.desktop", "[Desktop Entry]\nExec=omarchy-launch-tui herdr\n"
        )
        self.write(".config/mise/conf.d/omasync-bitwarden.toml", '[tools]\nbitwarden = "latest"\n')
        self.write(
            ".config/omasync/config.toml",
            '[apps]\ninstall = ["bitwarden", "herdr"]\n[launchers.omarchy]\nremove = ["Herdr"]\n',
        )
        self.write(".local/share/herdr-app/herdr-app", "")
        self.write(".local/share/applications/Xbox Cloud Gaming.desktop", "[Desktop Entry]\n")
        for f in (
            "Microsoft Outlook.desktop",
            "Microsoft Word.desktop",
            "Microsoft Excel.desktop",
            "Microsoft PowerPoint.desktop",
            "Microsoft Teams.desktop",
            "Microsoft OneDrive.desktop",
        ):
            self.write(f".local/share/applications/{f}", "[Desktop Entry]\n")
        (self.home / "Games/battlenet").mkdir(parents=True)
        self.py("""
import apps, configuration as c
from types import SimpleNamespace
apps.OM = apps.HOME / "stock"
apps.LOCAL_DB = apps.HOME / "pacman-local"
apps.APPLICATIONS = apps.HOME / "usr-apps"
apps._region = lambda: "global"
apps.defaults = lambda: set()
apps.launchers = lambda: {"Herdr"}
apps.catalog = lambda: {
    "herdr": ("ai", ["ai", "herdr"], "herdr"),
    "t3code-bin": ("ai", ["ai", "t3", "code"], "t3-code"),
    "hermes": ("ai", ["ai", "hermes"], "hermes"),
    "cli-basecamp": ("cli", ["cli", "basecamp"], "basecamp"),
    "cli-hey": ("cli", ["cli", "hey"], "hey"),
    "xbox-cloud": ("gaming", ["gaming", "xbox-cloud"], "xbox-cloud"),
    "umu-launcher": ("gaming", ["gaming", "battlenet"], "battlenet"),
    "microsoft": ("service", ["service", "microsoft"], "microsoft"),
}
apps.shutil = SimpleNamespace(
    which=lambda exe: "/usr/bin/" + exe if exe in ("mise", "basecamp", "hey", "hermes-desktop") else None
)
def fake_run(*args, **kw):
    if args[:2] == ("pacman", "-Q"):
        return "herdr 1.0\\nt3code-nightly-bin 0.9"
    if args[:2] == ("pacman", "-Qqe"):
        return "herdr\\nt3code-nightly-bin"
    if args[:2] == ("mise", "which"):
        return "bitwarden"
    return ""
apps.run = fake_run

conf, prov = c.config_with_provenance()
rows = {r["name"]: r for r in apps.inventory(conf, "all", provenance=prov)}
assert rows["bitwarden"]["desired"] == "install"
assert rows["bitwarden"]["installed"] is False
assert rows["bitwarden-cli"]["desired"] == ""
assert rows["bitwarden-cli"]["installed"] is True
assert rows["bitwarden-cli"]["source"] == "mise"
assert rows["bitwarden-cli"]["installer_kind"] == "mise"

assert rows["herdr"]["desired"] == "install"
assert rows["herdr"]["installed"] is True
assert rows["ai-herdr-desktop"]["desired"] == ""
assert rows["ai-herdr-desktop"]["installed"] is True
assert rows["ai-herdr-desktop"]["category_path"] == ["ai", "desktop"]
assert rows["launcher:Herdr"]["desired"] == "remove"

assert rows["t3code-bin"]["installed"] is True
assert rows["hermes-desktop"]["installed"] is True
assert rows["basecamp-cli"]["installed"] is True
assert rows["hey-cli"]["installed"] is True
assert rows["xbox-cloud"]["installed"] is True
assert rows["battlenet"]["installed"] is True
assert "umu-launcher" not in rows
assert rows["microsoft"]["installed"] is True

assert apps.lookup(list(rows.values()), "cli-basecamp")["name"] == "basecamp-cli"
assert apps.lookup(list(rows.values()), "cli-hey")["name"] == "hey-cli"
assert apps.lookup(list(rows.values()), "hermes")["name"] == "hermes-desktop"
assert apps.lookup(list(rows.values()), "herdr")["name"] == "herdr"
assert apps.lookup(list(rows.values()), "ai-herdr-desktop")["name"] == "ai-herdr-desktop"
""")

    def test_cli_show_formats_enriched_apps(self):
        output = self.py(f"""
import importlib.machinery, importlib.util
loader = importlib.machinery.SourceFileLoader("omasync_cli", {str(CLI)!r})
spec = importlib.util.spec_from_loader(loader.name, loader)
cli = importlib.util.module_from_spec(spec)
loader.exec_module(cli)
rows = [
    {{
        "name": "nordvpn-bin",
        "display_name": "NordVPN",
        "category_path": ["service"],
        "installed": False,
        "category": "service",
        "app_type": "system",
        "source": "Omarchy",
        "desired": "install",
        "preference_scope": "laptop",
    }},
    {{
        "name": "launcher:Docs",
        "display_name": "Docs",
        "category_path": ["launchers", "web"],
        "installed": True,
        "category": "Launcher",
        "app_type": "web",
        "source": "",
        "desired": "install",
        "preference_scope": "shared",
        "change": "Icon changed",
    }},
]
print(cli.show(rows))
""")
        self.assertIn("NordVPN [nordvpn-bin]", output)
        self.assertIn("service", output)
        self.assertIn("Keep installed (laptop)", output)
        self.assertIn("Docs [launcher:Docs]", output)
        self.assertIn("launchers/web", output)
        self.assertIn("Icon changed", output)

    def test_no_duplicate_operations_for_aliased_and_literal_apps(self):
        self.write(".config/omasync/config.toml", '[apps]\npackages = ["hermes"]\n')
        self.py("""
import apps, configuration as c
apps.OM = apps.HOME / "stock"
apps.LOCAL_DB = apps.HOME / "pacman-local"
apps.APPLICATIONS = apps.HOME / "usr-apps"
apps.defaults = lambda: set()
apps.launchers = lambda: set()
apps.catalog = lambda: {"hermes": ("ai", ["ai", "hermes"], "hermes")}
apps.run = lambda *args, **kw: ""
ops = c.operations(c.config())
assert [(o["kind"], o["name"], o["app"]["manual"]) for o in ops] == [("install", "hermes", True)]

# Remove literal hermes when both hermes and hermes-desktop are installed produces exactly one removal of hermes.
c.SHARED.write_text('[apps]\\nremove = ["hermes"]\\n')
apps.run = lambda *args, **kw: (
    "hermes 1.0\\nhermes-desktop 1.0" if args[:2] == ("pacman", "-Q")
    else "hermes\\nhermes-desktop" if args[:2] == ("pacman", "-Qqe")
    else ""
)
conf, prov = c.config_with_provenance()
ops = c.operations(conf, provenance=prov)
assert [(o["kind"], o["name"]) for o in ops] == [("remove", "hermes")]

# Cross-layer literal pin in shared + remove in local removes the literal package with local ownership.
c.SHARED.write_text('[apps]\\npackages = ["hermes", "emacs"]\\n')
c.LOCAL.write_text('[apps]\\nremove = ["hermes", "emacs"]\\n')
apps.run = lambda *args, **kw: (
    "hermes 1.0\\nhermes-desktop 1.0\\nemacs 1.0\\nomarchy-emacs 1.0" if args[:2] == ("pacman", "-Q")
    else "hermes\\nhermes-desktop\\nemacs\\nomarchy-emacs" if args[:2] == ("pacman", "-Qqe")
    else ""
)
conf, prov = c.config_with_provenance()
ops = c.operations(conf, provenance=prov)
assert [(o["kind"], o["name"]) for o in ops] == [("remove", "emacs"), ("remove", "hermes")]
rows = {r["name"]: r for r in apps.inventory(conf, "all", provenance=prov)}
assert rows["emacs"]["preference_scope"] == "local"
assert rows["omarchy-emacs"]["desired"] == ""
assert rows["hermes"]["preference_scope"] == "local"
assert rows["hermes-desktop"]["desired"] == ""
c.LOCAL.write_text("")

# Same-scope remove on literal hermes targets hermes; remove on alias emacs (pinned or unpinned) refuses silent re-aliasing.
c.SHARED.write_text('[apps]\\npackages = ["hermes", "emacs"]\\n')
c.remember("hermes", "remove", "shared")
assert c.load(c.SHARED)["apps"]["remove"] == ["hermes"]
for raw_cfg in ('[apps]\\npackages = ["emacs"]\\n', ""):
    c.SHARED.write_text(raw_cfg)
    try:
        c.remember("emacs", "remove", "shared")
    except ValueError as exc:
        assert "aliases omarchy-emacs" in str(exc)
    else:
        raise AssertionError("expected alias collision guard for emacs")

# Reaffirming Keep installed preserves explicit packages/aur overrides instead of downgrading to install.
c.SHARED.write_text('[apps]\\npackages = ["ollama"]\\naur = ["custom-aur"]\\n')
c.remember("ollama", "install", "shared")
c.remember("custom-aur", "install", "shared")
assert c.load(c.SHARED)["apps"]["packages"] == ["ollama"]
assert c.load(c.SHARED)["apps"]["aur"] == ["custom-aur"]
assert "install" not in c.load(c.SHARED)["apps"]

# remember() + forget roundtrip preserves distinct literal vs aliased entries.
c.SHARED.write_text("")
c.remember("hermes", "packages", "shared")
c.remember("hermes-desktop", "install", "shared")
assert c.load(c.SHARED)["apps"]["packages"] == ["hermes"]
assert c.load(c.SHARED)["apps"]["install"] == ["hermes-desktop"]
c.remember("hermes-desktop", "forget", "shared")
assert c.load(c.SHARED)["apps"]["packages"] == ["hermes"]
assert c.load(c.SHARED)["apps"].get("install", []) == []
c.remember("hermes", "forget", "shared")
assert c.load(c.SHARED)["apps"].get("packages", []) == []

c.remember("cli-basecamp", "install", "shared")
c.remember("basecamp-cli", "forget", "shared")
assert c.load(c.SHARED)["apps"].get("install", []) == []
""")

    def test_gaming_tools_and_battlenet_independence(self):
        self.write(".config/omasync/config.toml", '[apps]\ninstall = ["gaming-tools"]\n')
        self.py("""
import apps, app_catalog, configuration as c
apps.OM = apps.HOME / "stock"
apps.LOCAL_DB = apps.HOME / "pacman-local"
apps.APPLICATIONS = apps.HOME / "usr-apps"
apps.defaults = lambda: set()
apps.launchers = lambda: set()
apps.catalog = lambda: {
    "gaming-tools": ("gaming", ["gaming", "tools"], "tools"),
    "umu-launcher": ("gaming", ["gaming", "battlenet"], "battlenet"),
}
apps.run = lambda *args, **kw: (
    "mangohud 1.0\\numu-launcher 1.0" if args[:2] == ("pacman", "-Q")
    else "mangohud\\numu-launcher" if args[:2] == ("pacman", "-Qqe")
    else ""
)
conf, prov = c.config_with_provenance()
for view in ("catalog", "user", "all"):
    rows = {r["name"]: r for r in apps.inventory(conf, view, provenance=prov)}
    gt = rows["gaming-tools"]
    assert gt["desired"] == "install", view
    assert gt["installed"] is False, view
    assert gt["package"] is False, view
    assert gt["display_name"] == "Gaming Tools", view

all_rows = {r["name"]: r for r in apps.inventory(conf, "all", provenance=prov)}
# umu-launcher stays independent and is not labeled Battle.net.
assert all_rows["umu-launcher"]["display_name"] == "umu-launcher"
assert all_rows["umu-launcher"]["package"] is True
assert all_rows["battlenet"]["display_name"] == "Battlenet"
assert all_rows["battlenet"]["installed"] is False
assert all_rows["battlenet"]["package"] is False
for manual_row in (all_rows["battlenet"], all_rows["gaming-tools"]):
    try:
        apps.command(manual_row, "remove")
    except ValueError as exc:
        assert "manually" in str(exc).lower()
    else:
        raise AssertionError(f"expected manual removal refusal for {manual_row['name']}")

# Full Gaming Tools package set marks it installed (respecting arch) and Keep removed does not emit failing ops.
orig_x86 = app_catalog.is_x86
app_catalog.is_x86 = lambda arch=None: True
apps.run = lambda *args, **kw: (
    "mangohud 1.0\\ngamescope 1.0\\ngamemode 1.0" if args[:2] == ("pacman", "-Q") else ""
)
assert {r["name"]: r for r in apps.inventory(conf, "all", provenance=prov)}["gaming-tools"]["installed"] is False
apps.run = lambda *args, **kw: (
    "mangohud 1.0\\ngamescope 1.0\\ngamemode 1.0\\nlib32-mangohud 1.0\\nlib32-gamemode 1.0"
    if args[:2] == ("pacman", "-Q") else ""
)
assert {r["name"]: r for r in apps.inventory(conf, "all", provenance=prov)}["gaming-tools"]["installed"] is True
(apps.HOME / "Games/battlenet").mkdir(parents=True, exist_ok=True)
c.SHARED.write_text('[apps]\\nremove = ["gaming-tools", "battlenet"]\\n')
rm_conf, rm_prov = c.config_with_provenance()
assert c.operations(rm_conf, provenance=rm_prov) == []
app_catalog.is_x86 = lambda arch=None: False
apps.run = lambda *args, **kw: (
    "mangohud 1.0\\ngamescope 1.0\\ngamemode 1.0" if args[:2] == ("pacman", "-Q") else ""
)
assert {r["name"]: r for r in apps.inventory(conf, "all", provenance=prov)}["gaming-tools"]["installed"] is True
app_catalog.is_x86 = orig_x86
""")

    def test_helper_installer_stays_out_of_lists_but_keeps_its_command(self):
        self.write(".config/omasync/config.toml", "[apps]\n")
        self.write("stock/bin/omarchy-install-gaming-drivers", "#!/bin/bash\n")
        self.write("stock/bin/omarchy-install-gaming-demo", "omarchy-install-gaming-drivers\n")
        self.write(
            "stock/bin/omarchy-install-gaming-other",
            "# Like omarchy-install-gaming-solo\necho omarchy-install-gaming-solo\n"
            "omarchy-install-gaming-solo-extra\n",
        )
        broken = self.write("stock/bin/omarchy-install-gaming-broken", "")
        broken.write_bytes(b"omarchy-install-gaming-solo \xff\n")
        menu = self.write(
            "stock/default/omarchy/omarchy-menu.jsonc",
            '{"install.gaming.demo": {"label": "Demo", "action": "omarchy-install-gaming-demo"}}',
        )
        self.py("""
import apps, configuration as c
apps.OM = apps.HOME / "stock"
apps.LOCAL_DB = apps.HOME / "pacman-local"
apps.APPLICATIONS = apps.HOME / "usr-apps"
apps._region = lambda: "global"
apps.defaults = lambda: set()
apps.launchers = lambda: set()
apps.catalog = lambda: {
    "drivers": ("gaming", ["gaming", "drivers"], "drivers"),
    "solo": ("gaming", ["gaming", "solo"], "solo"),
    "demo": ("gaming", ["gaming", "demo"], "demo"),
}
apps.run = lambda *args, **kw: ""
conf, prov = c.config_with_provenance()
for view in ("catalog", "user", "all"):
    names = {r["name"] for r in apps.inventory(conf, view, provenance=prov)}
    assert "drivers" not in names, view
    # Missing from the menu alone is not enough to hide an installer.
    assert view == "user" or "solo" in names, view
row = apps.lookup(apps.inventory(conf, "all", provenance=prov), "drivers")
assert apps.command(row, "install") == ["omarchy", "install", "gaming", "drivers"]

# A saved preference is still listed.
c.SHARED.write_text('[apps]\\ninstall = ["drivers"]\\n')
conf, prov = c.config_with_provenance()
assert "drivers" in {r["name"] for r in apps.inventory(conf, "all", provenance=prov)}
""")
        # Without a menu there is no way to tell a helper from an app, so everything is listed.
        menu.write_text("not a menu")
        self.py("""
import apps
apps.OM = apps.HOME / "stock"
apps._region = lambda: "global"
apps.catalog = lambda: {"drivers": ("gaming", ["gaming", "drivers"], "drivers")}
assert not apps.enriched_catalog()["drivers"].get("helper")
""")

    def test_virtual_default_and_its_package_share_one_row(self):
        self.write(".config/omasync/config.toml", "[apps]\n")
        self.py("""
import apps, configuration as c
apps.OM = apps.HOME / "stock"
apps.LOCAL_DB = apps.HOME / "pacman-local"
apps.APPLICATIONS = apps.HOME / "usr-apps"
apps.defaults = lambda: {"nvim"}
apps.sync_db_findings = lambda: []
apps.launchers = lambda: set()
apps.catalog = lambda: {}
explicit = "neovim"
def fake_run(*args, **kw):
    if args[:2] == ("pacman", "-Q"):
        return "neovim 1.0"
    if args[:2] == ("pacman", "-Qqe"):
        return explicit
    if args[:2] == ("pacman", "-T"):
        return apps.subprocess.CompletedProcess(args, 0, b"", b"")
    if args[:3] == ("pacman", "-Qq", "--") and set(args[3:]) & {"nvim", "neovim"}:
        return "neovim"
    return ""
apps.run = fake_run
def rows(conf, prov):
    return {r["name"]: r for r in apps.inventory(conf, "all", provenance=prov)}
conf, prov = c.config_with_provenance()
both = rows(conf, prov)
assert list(both) == ["neovim"], both
assert both["neovim"]["default"] and both["neovim"]["version"] == "1.0"
assert apps.lookup(list(both.values()), "nvim")["name"] == "neovim"

# A saved preference for the virtual name keeps its name, scope, and the real package's details.
for saved in ("install", "remove"):
    c.SHARED.write_text(f'[apps]\\n{saved} = ["nvim"]\\n')
    conf, prov = c.config_with_provenance()
    only = rows(conf, prov)
    assert list(only) == ["nvim"], only
    row = only["nvim"]
    assert (row["desired"], row["preference_scope"], row["version"]) == (saved, "shared", "1.0"), row
    assert apps.lookup(list(only.values()), "neovim") is row
    assert apps.can_remove(row) and apps.command(row, "remove")[-1] == "neovim"
    assert not [r for r in apps.inventory(conf, "unmanaged", provenance=prov) if "vim" in r["name"]]
# Both names follow one choice. A later layer wins, and the same file cannot disagree with itself.
from unittest.mock import patch
def plan(shared, local):
    c.SHARED.write_text("[apps]\\n" + shared)
    c.LOCAL.write_text("[apps]\\n" + local)
    conf, prov = c.config_with_provenance()
    with patch.object(c.extras, "plan_items", lambda *a, **k: []):
        return [(o["kind"], o["name"]) for o in c.operations(conf, provenance=prov)]
assert plan('install = ["nvim", "neovim"]', "") == []
assert list(rows(*c.config_with_provenance())) == ["neovim"]
assert plan('remove = ["nvim", "neovim"]', "") == [("remove", "neovim")]
assert plan('remove = ["nvim"]', 'install = ["neovim"]') == []
assert plan('remove = ["neovim"]', 'install = ["nvim"]') == []
assert plan('install = ["nvim"]', 'remove = ["neovim"]') == [("remove", "neovim")]
assert plan('remove = ["neovim"]', 'ignore = ["nvim"]') == []
try:
    plan('install = ["neovim"]\\nremove = ["nvim"]', "")
except ValueError as e:
    assert "same package" in str(e), e
else:
    raise AssertionError("expected a conflict")
# The list still opens, so the conflict can be cleared there.
assert set(rows(*c.config_with_provenance())) == {"neovim", "nvim"}

# Clearing the choice that applies reveals the other name's choice.
plan('remove = ["nvim"]', 'install = ["neovim"]')
row = rows(*c.config_with_provenance())["neovim"]
assert (row["inherited_scope"], row["inherited_action"]) == ("shared", "remove"), row

# The same rules apply before the package is installed, so repeated runs settle.
there = fake_run
present = False
def fake_run(*args, **kw):
    result = lambda code, out=b"", err=b"": apps.subprocess.CompletedProcess(args, code, out, err)
    if args[:2] == ("pacman", "-Slq"):
        return "neovim\\nother"
    if args[:2] == ("pacman", "-Sddp"):
        return result(0, b"neovim\\n")
    if present:
        return there(*args, **kw)
    if args[:2] == ("pacman", "-T"):
        return result(127, b"nvim\\n")
    return ""
apps.run = fake_run
for shared, local, expected in (
    ('install = ["nvim"]', 'remove = ["neovim"]', []),
    ('remove = ["neovim"]', 'install = ["nvim"]', [("install", "nvim")]),
    ('install = ["nvim", "neovim"]', "", [("install", "neovim")]),
    ('remove = ["nvim"]', 'install = ["neovim"]', [("install", "neovim")]),
):
    present = False
    assert plan(shared, local) == expected, (shared, local, plan(shared, local))
    if expected:
        present, explicit = True, "neovim"
        assert plan(shared, local) == [], (shared, local)
present = False

# When pacman cannot say what nvim is, installing neovim could undo the choice to remove it.
known = fake_run
apps.sync_db_findings = lambda: []
def fake_run(*args, **kw):
    if args[:2] == ("pacman", "-Sddp"):
        return apps.subprocess.CompletedProcess(args, 1, b"", b"error: failed to prepare transaction")
    return known(*args, **kw)
apps.run = fake_run
for shared, local in (
    ('install = ["neovim"]', 'remove = ["nvim"]'),
    ('install = ["neovim"]', 'ignore = ["nvim"]'),
    # A later lookup could succeed and install what the local file removes.
    ('install = ["nvim"]', 'remove = ["neovim"]'),
):
    try:
        plan(shared, local)
    except ValueError as e:
        assert "nvim" in str(e), e
    else:
        raise AssertionError("expected a refusal")
    assert "nvim" in rows(*c.config_with_provenance())
assert plan("", 'remove = ["nvim"]') == []
apps.run = fake_run = known
assert plan('install = ["nvim"]', "") == [("install", "nvim")]

# Saving or clearing either name replaces both in that file.
for item in ("nvim", "neovim"):
    c.LOCAL.write_text("")
    c.SHARED.write_text('[apps]\\ninstall = ["nvim", "neovim", "other"]\\n')
    c.remember(item, "forget", "shared")
    assert c.load(c.SHARED)["apps"]["install"] == ["other"]
for item, kept in (("nvim", ([], ["neovim"])), ("neovim", (["nvim"], []))):
    c.SHARED.write_text('[apps]\\ninstall = ["nvim"]\\nremove = ["neovim"]\\n')
    c.remember(item, "forget", "shared")
    saved = c.load(c.SHARED)["apps"]
    assert (saved["install"], saved["remove"]) == kept, saved
c.SHARED.write_text('[apps]\\ninstall = ["nvim", "other"]\\n')
c.remember("neovim", "remove", "shared")
saved = c.load(c.SHARED)["apps"]
assert (saved["install"], saved["remove"]) == (["other"], ["neovim"]), saved
present = True
plan('ignore = ["nvim"]', 'install = ["neovim"]')
row = rows(*c.config_with_provenance())["neovim"]
assert (row["inherited_scope"], row["inherited_action"]) == ("shared", "ignore"), row
present = False
try:
    plan('install = ["nvim"]\\nremove = ["neovim"]', "")
except ValueError as e:
    assert "same package" in str(e), e
else:
    raise AssertionError("expected a conflict")
present = True
c.LOCAL.unlink()

# An automatically installed provider is shown under the default's name.
c.SHARED.write_text("")
explicit = ""
assert list(rows(*c.config_with_provenance())) == ["nvim"]
""")

    def test_explicit_override_uses_literal_presence(self):
        self.write(
            ".config/omasync/config.toml",
            '[apps]\npackages = ["t3code-bin", "basecamp-cli", "hey-cli", "hermes-desktop"]\n'
            'aur = ["aur-override"]\n',
        )
        self.write(".local/share/t3code/T3-Code.AppImage", "")
        self.py("""
import apps, configuration as c
from types import SimpleNamespace
apps.OM = apps.HOME / "stock"
apps.LOCAL_DB = apps.HOME / "pacman-local"
apps.APPLICATIONS = apps.HOME / "usr-apps"
apps.defaults = lambda: set()
apps.launchers = lambda: set()
apps.catalog = lambda: {
    "t3code-bin": ("ai", ["ai", "t3", "code"], "t3-code"),
    "cli-basecamp": ("cli", ["cli", "basecamp"], "basecamp"),
    "cli-hey": ("cli", ["cli", "hey"], "hey"),
    "hermes": ("ai", ["ai", "hermes"], "hermes"),
}
apps.shutil = SimpleNamespace(
    which=lambda exe: "/usr/bin/" + exe if exe in ("t3", "basecamp", "hey", "hermes-desktop") else None
)
apps.run = lambda *args, **kw: (
    "t3code-nightly-bin 0.9" if args[:2] == ("pacman", "-Q")
    else "t3code-nightly-bin" if args[:2] == ("pacman", "-Qqe")
    else ""
)
conf, prov = c.config_with_provenance()
rows = {r["name"]: r for r in apps.inventory(conf, "all", provenance=prov)}
for pkg in ("t3code-bin", "basecamp-cli", "hey-cli", "hermes-desktop"):
    assert rows[pkg]["installed"] is False, pkg
    assert rows[pkg]["installer_kind"] == "package", pkg
    assert rows[pkg]["installer_packages"] == [pkg], pkg
assert rows["aur-override"]["installed"] is False
assert rows["aur-override"]["installer_kind"] == "aur"
assert rows["aur-override"]["installer_packages"] == ["aur-override"]
""")

    def test_installed_aur_installer_kind(self):
        self.write(".local/state/omasync/aur.json", json.dumps(["sample-aur"]))
        self.write(
            ".cache/yay/completion.cache",
            "other-pkg\tAUR\ncompletion-aur\tAUR\nabsent-aur\tAUR\nrepo-pkg\textra\n",
        )
        self.write(".cache/paru/clone/paru-aur/.SRCINFO", "pkgbase = paru-aur\n")
        self.py("""
import apps
apps.OM = apps.HOME / "stock"
apps.LOCAL_DB = apps.HOME / "pacman-local"
apps.APPLICATIONS = apps.HOME / "usr-apps"
apps.defaults = lambda: set()
apps.launchers = lambda: set()
apps.catalog = lambda: {}
def fake_run(*args, **kw):
    if args[:2] == ("pacman", "-Q"):
        return "sample-aur 1.0\\ncompletion-aur 1.0\\nparu-aur 1.0\\nlocal-only 1.0"
    if args[:2] == ("pacman", "-Qqe"):
        return "sample-aur\\ncompletion-aur\\nparu-aur\\nlocal-only"
    if args[:2] == ("pacman", "-Qqm"):
        return "sample-aur\\ncompletion-aur\\nparu-aur\\nlocal-only"
    return ""
apps.run = fake_run
rows = {r["name"]: r for r in apps.inventory({"apps": {"install": ["absent-aur"]}}, "all")}
for pkg in ("sample-aur", "completion-aur", "paru-aur", "absent-aur"):
    assert rows[pkg]["source"] == "AUR", (pkg, rows[pkg]["source"])
    assert rows[pkg]["installer_kind"] == "aur", (pkg, rows[pkg]["installer_kind"])
assert rows["local-only"]["source"] == "Foreign"
""")


def install_command(name, args="", *, group="install", hidden=False):
    """Describe one command the way `omarchy commands --json` does."""
    words = f"omarchy {group} {name}"
    return {
        "route": words,
        "binary": words.replace(" ", "-"),
        "group": group,
        "name": name,
        "summary": "Invented command",
        "requires_sudo": True,
        "hidden": hidden,
        "args": args,
        "examples": [],
        "aliases": [],
        "routes": [words],
    }


class InstallerDiscoveryTests(SandboxCase):
    """Omarchy's installer commands and how each app is found on this machine."""

    def setUp(self):
        super().setUp()
        self.env["OMARCHY_PATH"] = str(self.base / "stock")
        self.env["PATH"] = str(self.base / "stubs")  # Nothing installed on the real machine counts.
        self.defaults = ()
        self.packages()
        self.omarchy()

    def stock(self, rel_path, text):
        target = self.base / "stock" / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)

    def omarchy(self, *commands):
        listing = shlex.quote(json.dumps({"commands": list(commands)}))
        defaults = " ".join(map(shlex.quote, self.defaults)) or "''"
        self.stub_bin(
            "omarchy",
            f'case "$1" in\ncommands) printf "%s\\n" {listing} ;;\n'
            f'pkg) printf "%s\\n" {defaults} ;;\nregion) echo global ;;\nesac\n',
        )
        self.stock("default/regions/global/applications", "")

    def packages(self, *names):
        lines = "".join(f"{name} 1.0-1\\n" for name in names)
        explicit = "".join(f"{name}\\n" for name in names)
        self.stub_bin(
            "pacman",
            f'case "$1" in\n-Q) printf "{lines}" ;;\n-Qqe) printf "{explicit}" ;;\n'
            '-T) shift; for item in "$@"; do echo "$item"; done; exit 127 ;;\nesac\n',
        )

    def program(self, name):
        self.stub_bin(name, "exit 0\n")

    def rows(self, view="all", prelude=""):
        out = self.py(f"""
import apps, configuration, json
apps.LOCAL_DB = apps.HOME / "pacman-local"
apps.APPLICATIONS = apps.HOME / "usr-apps"
{prelude}
print(json.dumps(apps.inventory(configuration.config(), {view!r})))
""")
        return {row["name"]: row for row in json.loads(out)}

    def catalog(self):
        return json.loads(self.py("import apps, json; print(json.dumps(apps.catalog()))"))

    def test_catalog_reads_omarchy_commands(self):
        self.omarchy(
            install_command("browser", "<chrome|firefox|zen>"),
            install_command("dev-env", "<ruby|rust>"),
            install_command("terminal"),
            install_command("docker dbs"),
            install_command("gaming tools"),
            install_command("gaming battlenet"),
            install_command("gaming xbox-controllers"),
            install_command("ai t3 code", "[stable|nightly] [--no-launch]"),
            install_command("cli hey"),
            install_command("service sample", hidden=True),
            install_command("app", "<sample|other>"),
            install_command("fonts nerd"),
            install_command("browser", "<removed>", group="remove"),
        )
        self.assertEqual(
            self.catalog(),
            {
                "google-chrome": ["browser", ["browser", "chrome"], "chrome"],
                "firefox": ["browser", ["browser", "firefox"], "firefox"],
                "zen-browser-bin": ["browser", ["browser", "zen"], "zen"],
                "dev-ruby": ["dev-env", ["dev-env", "ruby"], "ruby"],
                "dev-rust": ["dev-env", ["dev-env", "rust"], "rust"],
                "docker-dbs": ["docker", ["docker", "dbs"], "dbs"],
                "gaming-tools": ["gaming", ["gaming", "tools"], "tools"],
                "umu-launcher": ["gaming", ["gaming", "battlenet"], "battlenet"],
                "xpadneo-dkms": ["gaming", ["gaming", "xbox-controllers"], "xbox-controllers"],
                "t3code-bin": ["ai", ["ai", "t3", "code"], "t3-code"],
                "cli-hey": ["cli", ["cli", "hey"], "hey"],
            },
        )

    def test_ai_agents_come_from_the_installer_script(self):
        self.omarchy(install_command("ai cli", "[--check|--package] <agent>"))
        self.assertEqual(self.catalog(), {})
        self.stock(
            "bin/omarchy-install-ai-cli",
            "#!/bin/bash\n"
            "# sample) package=commented-out ;;\n"
            'case "$1" in\n'
            "claude) package=claude-code ;;\n"
            "cursor-agent) package=cursor-cli ;;\n"
            "  indented) package=indented ;;\n"
            "two) package=two-words other ;;\n"
            "*) exit 1 ;;\n"
            "esac\n",
        )
        self.assertEqual(
            self.catalog(),
            {
                "claude-code": ["AI CLI", ["ai", "cli", "claude"], "claude"],
                "cursor-cli": ["AI CLI", ["ai", "cli", "cursor-agent"], "cursor-agent"],
            },
        )
        row = self.rows()["claude-code"]
        self.assertEqual((row["app_type"], row["installed"]), ("tui", False))

    @unittest.skipUnless(
        Path("/usr/bin/omarchy-install-ai-cli").is_file(),
        "Requires /usr/bin/omarchy-install-ai-cli on an Omarchy system",
    )
    def test_catalog_follows_system_ai_cli_symlink(self):
        self.py("""
import apps, json
from unittest.mock import patch

fake_om = apps.HOME / "fake-om"
(fake_om / "bin").mkdir(parents=True)
(fake_om / "bin/omarchy-install-ai-cli").symlink_to("/usr/bin/omarchy-install-ai-cli")
fake_cmds = {"commands": [{"group": "install", "hidden": False, "name": "ai cli", "args": ""}]}
with patch.object(apps, "OM", fake_om), patch.object(apps, "run", return_value=json.dumps(fake_cmds)):
    cat = apps.catalog()
    assert cat, "expected AI CLI entries parsed via /usr/bin symlink"
""")

    def test_development_environments_are_found_by_their_tools(self):
        self.omarchy(install_command("dev-env", "<ruby|rust|symfony>"))
        names = ("dev-ruby", "dev-rust", "dev-symfony")
        self.write(
            ".config/omasync/config.toml",
            '[apps]\ninstall = ["dev-ruby", "dev-rust", "dev-symfony"]\n',
        )

        def pending():
            plan = json.loads(
                self.py("import configuration, json; print(json.dumps(configuration.plan()))")
            )
            self.assertEqual({item["kind"] for item in plan} - {"install"}, set())
            return [item["name"] for item in plan]

        (self.home / ".local/share/mise/installs/ruby").mkdir(parents=True)
        rows = self.rows()
        self.assertEqual([rows[name]["installed"] for name in names], [False] * 3)
        self.assertEqual(sorted(pending()), list(names))
        self.program("rustc")
        (self.home / ".local/share/mise/installs/ruby/3.4.1").mkdir()
        rows = self.rows()
        self.assertEqual([rows[name]["installed"] for name in names], [True, True, False])
        # mise provides Ruby, while Rust has its own toolchain.
        self.assertTrue(rows["dev-ruby"]["display_name"].endswith("(mise)"))
        self.assertFalse(rows["dev-rust"]["display_name"].endswith("(mise)"))
        self.assertEqual(pending(), ["dev-symfony"])
        self.program("symfony")
        self.assertEqual(pending(), [])

    def test_region_falls_back_to_global(self):
        def region():
            return self.py("import apps; print(apps._region())").strip()

        self.stub_bin("omarchy", "echo cn\n")
        self.assertEqual(region(), "global")  # Without a menu, nothing depends on the region.
        self.stock("default/omarchy/omarchy-menu.jsonc", "{}")
        self.assertEqual(region(), "cn")
        for script in ("echo cn\nexit 1\n", "exit 0\n", "echo '  '\n"):
            with self.subTest(script):
                self.stub_bin("omarchy", script)
                self.assertEqual(region(), "global")
        (self.base / "stubs/omarchy").unlink()
        self.assertEqual(region(), "global")

    def test_t3_code_is_found_as_an_appimage_or_command(self):
        self.omarchy(install_command("ai t3 code"))
        self.assertFalse(self.rows()["t3code-bin"]["installed"])
        image = self.write(".local/share/t3code/T3-Code.AppImage", "sample")
        self.assertTrue(self.rows()["t3code-bin"]["installed"])
        image.unlink()
        self.program("t3")
        row = self.rows()["t3code-bin"]
        self.assertTrue(row["installed"])
        self.assertFalse(row["package"])  # pacman cannot remove this copy.

    def test_xbox_cloud_and_microsoft_are_found_by_their_shortcuts(self):
        self.omarchy(install_command("gaming xbox-cloud"), install_command("service microsoft"))
        names = ("xbox-cloud", "microsoft")

        def found():
            rows = self.rows()
            return [rows[name]["installed"] for name in names]

        def shortcut(title):
            self.write(f".local/share/applications/{title}.desktop", SHORTCUT.format(title, "x", "x"))

        self.assertEqual(found(), [False, False])
        shortcut("Xbox Cloud Gaming")
        for title in ("Outlook", "Word", "Excel", "PowerPoint", "Teams"):
            shortcut(f"Microsoft {title}")
        self.assertEqual(found(), [True, False])
        shortcut("Microsoft OneDrive")
        self.assertEqual(found(), [True, True])
        self.assertEqual(self.rows()["xbox-cloud"]["app_type"], "web")

    def test_gaming_tools_need_32_bit_packages_only_on_x86(self):
        self.omarchy(install_command("gaming tools"))
        shared = ("mangohud", "gamescope", "gamemode")

        def found(arch):
            prelude = f"import platform\nplatform.machine = lambda: {arch!r}"
            return self.rows(prelude=prelude)["gaming-tools"]["installed"]

        self.packages(*shared)
        self.assertEqual((found("x86_64"), found("aarch64")), (False, True))
        self.packages(*shared, "lib32-mangohud", "lib32-gamemode")
        self.assertEqual((found("x86_64"), found("aarch64")), (True, True))
        self.packages(*shared[:2], "lib32-mangohud", "lib32-gamemode")
        self.assertEqual((found("x86_64"), found("aarch64")), (False, False))

    def test_other_packages_are_typed_by_their_files(self):
        entry = "usr/share/applications/sample.desktop"
        manifests = {
            "native": [entry, "usr/bin/sample"],
            "service": ["usr/lib/systemd/user/sample.service", "usr/bin/sample"],
            "module": ["usr/lib/modules/sample.ko"],
            "program": ["usr/bin/", "usr/bin/sample", "usr/share/doc/sample"],
            "nested": ["usr/bin/sample/nested"],
            "blank": [],
            "broken": ["usr/share/applications/absent.desktop", "usr/bin/sample"],
        }
        for key, files in manifests.items():
            text = "\n".join(["%FILES%", *files, ""])
            self.write(f"pacman-local/{key}-1.0-1/files", text)
        self.write("usr-apps/sample.desktop", SHORTCUT.format("Sample", "sample", "sample"))
        found = json.loads(
            self.py(f"""
import apps, json
apps.LOCAL_DB = apps.HOME / "pacman-local"
apps.APPLICATIONS = apps.HOME / "usr-apps"
print(json.dumps({{key: apps.package_type(key, "", "1.0-1") for key in {[*manifests, "absent"]!r}}}))
""")
        )
        self.assertEqual(
            found,
            {
                "native": "native",
                "service": "system",
                "module": "system",
                "program": "cli",
                "nested": "unknown",
                "blank": "unknown",
                "broken": "cli",
                "absent": "unknown",
            },
        )

    def test_same_package_needs_omarchy_defaults(self):
        code = "import apps; print(sorted(apps.same_package('nvim', {'nvim', 'neovim', 'mica'})))"
        self.defaults = ("nvim",)
        self.omarchy()
        self.stub_bin("pacman", '[ "$1" = -Qq ] && echo neovim\n')
        self.assertEqual(self.py(code).strip(), "['neovim']")
        self.stub_bin("omarchy", "exit 1\n")
        self.assertEqual(self.py(code).strip(), "[]")
        (self.base / "stubs/omarchy").unlink()
        self.assertEqual(self.py(code).strip(), "[]")


class ExtrasInventoryTests(SandboxCase):
    """The Apps and Extras tabs split one shared inventory."""

    def git(self, cwd, *args):
        proc = subprocess.run(
            ["git", "-C", str(cwd), *args],
            env=self.env,
            check=True,
            capture_output=True,
            text=True,
        )
        return proc.stdout.strip()

    def make_git_extra(self, path, origin, files):
        path.mkdir(parents=True, exist_ok=True)
        self.git(path, "init", "-q", "-b", "main")
        for rel, content in files.items():
            target = path / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content)
        self.git(path, "add", "-A")
        self.git(path, "commit", "-q", "-m", "Initial")
        self.git(path, "remote", "add", "origin", origin)
        self.git(path, "update-ref", "refs/remotes/origin/main", "HEAD")

    def seed_inventory(self):
        self.write("stock/default/regions/global/applications", "Maps\nfoot\n")
        self.write(
            "stock/applications/Maps.desktop",
            "[Desktop Entry]\nName=Maps\nType=Application\n"
            "Exec=omarchy-launch-webapp https://maps.example/\n",
        )
        self.write(
            "stock/applications/foot.desktop",
            "[Desktop Entry]\nName=Foot\nType=Application\nExec=foot\nTerminal=false\n"
            "Categories=System;TerminalEmulator;\n",
        )
        self.write(
            ".local/share/applications/Docs.desktop",
            "[Desktop Entry]\nName=Docs\nType=Application\n"
            "Exec=omarchy-launch-webapp https://docs.example/\nIcon=web-browser\n",
        )
        self.write(
            ".local/share/applications/Unlisted.desktop",
            "[Desktop Entry]\nName=Unlisted\nType=Application\n"
            "Exec=omarchy-launch-tui htop\nIcon=utilities-terminal\n",
        )
        self.write(
            ".local/share/applications/com.example.UrlHandler.desktop",
            "[Desktop Entry]\nName=Example URL Handler\nType=Application\n"
            "Exec=/usr/bin/example-url %U\nNoDisplay=true\n",
        )
        self.write(
            ".local/share/applications/Native Tool.desktop",
            "[Desktop Entry]\nName=Native Tool\nType=Application\nExec=native-tool\nIcon=native\n",
        )
        self.write(
            ".local/share/applications/Quest Game.desktop",
            "[Desktop Entry]\nName=Quest Game\nType=Application\n"
            "Exec=steam steam://rungameid/12345\nCategories=Game;\n",
        )
        self.write(
            ".config/omasync/config.toml",
            'version = 1\n[apps]\ninstall = ["absent-wanted"]\n'
            '[[launchers.web]]\nname = "Planned"\nurl = "https://planned.example/"\n',
        )
        self.make_git_extra(
            self.home / ".config/omarchy/plugins/example.sample",
            "https://github.com/Example/Sample.git",
            {
                "manifest.json": '{"id":"example.sample","name":"Sample",'
                '"version":"1.0.0","description":"Sample plugin"}\n',
                "service.sh": "#!/bin/sh\n",
            },
        )
        self.make_git_extra(
            self.home / ".config/omarchy/themes/aurora",
            "https://github.com/Example/Omarchy-Aurora-Theme.git",
            {"colors.toml": 'background = "#101010"\n'},
        )

    def test_apps_and_extras_inventories_use_one_shared_source(self):
        self.seed_inventory()
        self.py(
            """
import apps, configuration as c
apps.OM = apps.HOME / "stock"
apps.LOCAL_DB = apps.HOME / "pacman-local"
apps.APPLICATIONS = apps.HOME / "usr-apps"
apps._region = lambda: "global"
apps.defaults = lambda: {"btop"}
apps.catalog = lambda: {}
apps.launchers = lambda: {"Maps", "foot"}
apps.shutil.which = lambda cmd: "/usr/bin/" + cmd if cmd in {"foot", "htop"} else None
def fake_run(*args, **kw):
    if args[:2] == ("pacman", "-Q"):
        return "btop 1.0\\nneovim 1.0\\nlazygit 1.0\\nextra-pkg 2.0"
    if args[:2] == ("pacman", "-Qqe"):
        return "btop\\nneovim\\nlazygit\\nextra-pkg"
    if args[:2] == ("pacman", "-Qqm"):
        return "extra-pkg"
    return ""
apps.run = fake_run
conf, prov = c.config_with_provenance()

hidden_names = (
    "launcher:com.example.UrlHandler",
    "launcher:Native Tool",
    "launcher:Quest Game",
)

# Existing combined inventory still includes launchers, plugins, and themes.
combined = {r["name"]: r for r in apps.inventory(conf, "all", provenance=prov)}
for name in (
    "launcher:Maps",
    "launcher:Docs",
    "launcher:Unlisted",
    "launcher:Planned",
    "launcher:foot",
    *hidden_names,
    "plugin:https://github.com/example/sample",
    "theme:https://github.com/example/omarchy-aurora-theme",
):
    assert name in combined, (name, sorted(combined))
assert combined["btop"]["category_path"] == ["tui"]
assert combined["launcher:foot"]["category_path"] == ["launchers", "system"]
assert combined["launcher:foot"]["display_name"] == "Foot"
assert combined["launcher:foot"]["launch_target"] == "foot"
assert combined["launcher:foot"]["launch_found"] is True
assert "foot" in combined["launcher:foot"]["search_aliases"]
assert combined["launcher:com.example.UrlHandler"]["category_path"] == ["desktop"]
assert combined["launcher:Native Tool"]["category_path"] == ["desktop"]
assert combined["launcher:Quest Game"]["category_path"] == ["gaming"]
assert combined["launcher:Maps"]["launch_target"] == "https://maps.example/"
assert "launch_found" not in combined["launcher:Maps"]
assert combined["launcher:Unlisted"]["launch_target"] == "htop"
assert combined["launcher:Unlisted"]["launch_found"] is True
assert combined["launcher:Planned"]["launch_target"] == "https://planned.example/"
rows = list(combined.values())
assert apps.lookup(rows, "Foot")["name"] == "launcher:foot"
assert apps.lookup(rows, "foot")["name"] == "launcher:foot"
assert apps.lookup(rows, "launcher:foot")["name"] == "launcher:foot"

# Apps views exclude launcher shortcuts, plugins, and themes while keeping TUI packages.
apps_all = apps.apps_inventory(conf, "all", provenance=prov)
app_names = {r["name"] for r in apps_all}
assert {"btop", "neovim", "lazygit"} <= app_names, sorted(app_names)
for name in (
    "launcher:Maps",
    "launcher:Docs",
    "launcher:Unlisted",
    "launcher:Planned",
    "launcher:foot",
    *hidden_names,
    "plugin:https://github.com/example/sample",
    "theme:https://github.com/example/omarchy-aurora-theme",
):
    assert name not in app_names, name
assert any(r["app_type"] == "tui" and r["category_path"] != ["launchers"] for r in apps_all)
for view in ("user", "defaults", "catalog", "all"):
    rows = apps.apps_inventory(conf, view, provenance=prov)
    assert all((r.get("category_path") or [])[:1] != ["launchers"] for r in rows), view
    assert not any(r["name"].startswith("launcher:") for r in rows), view
    assert all(r.get("app_type") not in ("plugin", "theme") for r in rows), view
    assert not any(r["name"].startswith(("plugin:", "theme:")) for r in rows), view
user_names = {r["name"] for r in apps.apps_inventory(conf, "user", provenance=prov)}
assert "absent-wanted" in user_names, user_names
assert "btop" not in user_names, user_names
assert "launcher:Planned" not in user_names, user_names
assert "launcher:Maps" not in user_names, user_names
assert all(name not in user_names for name in hidden_names)

launchers = apps.extras_inventory(conf, "launchers", provenance=prov)
by_name = {r["name"]: r for r in launchers}
assert {
    "launcher:Maps",
    "launcher:Docs",
    "launcher:Unlisted",
    "launcher:Planned",
    "launcher:foot",
} <= set(by_name), sorted(by_name)
for name in hidden_names:
    assert name not in by_name, name
assert all(r["category_path"][:1] == ["launchers"] for r in launchers), launchers
assert {tuple(r["category_path"]) for r in launchers} == {
    ("launchers", "system"),
    ("launchers", "web"),
    ("launchers", "tui"),
}, {tuple(r["category_path"]) for r in launchers}
assert by_name["launcher:foot"]["stock_launcher"] is True
assert by_name["launcher:foot"]["category_path"] == ["launchers", "system"]
assert by_name["launcher:Maps"]["stock_launcher"] is True
assert by_name["launcher:Docs"]["stock_launcher"] is False
assert by_name["launcher:Planned"]["installed"] is False
assert by_name["launcher:Planned"]["desired"] == "install"

plugins = apps.extras_inventory(conf, "plugins", provenance=prov)
assert [r["name"] for r in plugins] == ["plugin:https://github.com/example/sample"], plugins
assert plugins[0]["app_type"] == "plugin" and plugins[0]["category_path"] == ["plugins"]
themes = apps.extras_inventory(conf, "themes", provenance=prov)
assert [r["name"] for r in themes] == ["theme:https://github.com/example/omarchy-aurora-theme"], themes
assert themes[0]["app_type"] == "theme" and themes[0]["category_path"] == ["themes"]

all_extras = apps.extras_inventory(conf, "all", provenance=prov)
expected = set(by_name) | {plugins[0]["name"], themes[0]["name"]}
assert {r["name"] for r in all_extras} == expected, sorted(r["name"] for r in all_extras)
assert not any(r["name"] in {"btop", "neovim", "lazygit", *hidden_names} for r in all_extras)
try:
    apps.extras_inventory(conf, "invalid", provenance=prov)
except ValueError:
    pass
else:
    raise AssertionError("expected unknown extras view rejection")
"""
        )


if __name__ == "__main__":
    unittest.main()

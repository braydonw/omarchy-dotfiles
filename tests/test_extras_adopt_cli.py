"""Saving, adopting, listing, and previewing plugins and themes through the CLI and panel."""

import json
import os
import pty
import subprocess
import sys
import tomllib
import unittest

from support.extras_repos import VALID_PLUGIN_MANIFEST, ExtrasRepoCase
from support.images import PNG_1X1
from support.paths import CLI


class ExtrasCliTests(ExtrasRepoCase):
    """Plugin and theme preferences, commands, and envelopes."""

    def test_apply_filters_advisories_legacy_drift_dispatches_theme_and_rejects_unknown(self):
        self.py(
            """
import configuration as cfg
calls = []
def forbidden(*args, **kwargs):
    raise AssertionError("unexpected apps.apply call")
cfg.apps.apply = forbidden
def fake_theme(item, confirm, snapshot=None):
    calls.append(("theme", item["name"]))
    return "aurora"
def forbidden_plugin(*args, **kwargs):
    raise AssertionError("unexpected plugin install")
cfg.install_theme = fake_theme
cfg.install_plugin = forbidden_plugin
cfg.refresh_custom_icons = lambda: None
cfg.operations = lambda cfg_, provenance=None: [
    {"kind": "plugin-unmanaged", "advisory": True, "name": "a", "value": "x"},
    {"kind": "plugin-drift", "advisory": True, "name": "b", "value": "y"},
    {"kind": "plugin-drift", "name": "legacy", "value": "ahead"},
    {"kind": "theme-collision", "advisory": True, "name": "c", "value": "z"},
    {"kind": "theme", "name": "https://github.com/Example/Omarchy-Aurora-Theme"},
]
result = cfg.apply(None, lambda message: None, lambda items: items)
assert result["applied"] == 1, result
assert calls == [("theme", "https://github.com/Example/Omarchy-Aurora-Theme")], calls
cfg.operations = lambda cfg_, provenance=None: [{"kind": "bogus", "name": "x", "value": ""}]
try:
    cfg.apply(None, lambda message: None, lambda items: items)
except ValueError as exc:
    assert "Unsupported plan operation: bogus" in str(exc), exc
else:
    raise AssertionError("unknown operation did not raise")
"""
        )

    def test_native_detection_ignores_plain_symlinks_self_and_bad_manifests(self):
        themes_dir = self.home / ".config/omarchy/themes"
        plain = themes_dir / "aether"
        plain.mkdir(parents=True)
        (plain / "colors.toml").write_text("x = 1\n")
        dev_theme = self.make_theme_repo("theme-dev")
        (themes_dir / "linked").symlink_to(dev_theme)
        hidden = themes_dir / ".hidden"
        hidden.mkdir()
        self.write_file(hidden / ".git/config", "")
        self.make_installed_theme("aurora", origin="https://github.com/example/omarchy-aurora-theme.git")
        plugins_dir = self.home / ".config/omarchy/plugins"
        dev_plugin = self.make_plugin_repo(
            "plugin-dev",
            manifest={**VALID_PLUGIN_MANIFEST, "id": "example.linked"},
        )
        plugins_dir.mkdir(parents=True, exist_ok=True)
        (plugins_dir / "example.linked").symlink_to(dev_plugin)
        self.make_installed_plugin(
            "braydonw.omasync",
            origin="https://github.com/example/omasync.git",
            manifest={**VALID_PLUGIN_MANIFEST, "id": "braydonw.omasync"},
        )
        self.make_installed_plugin("example.valid", origin="https://github.com/Example/Valid.git")
        malformed = self.make_installed_plugin(
            "example.malformed", origin="https://github.com/Example/Malformed.git"
        )
        (malformed / "manifest.json").write_text("{not json")
        oversized = self.make_installed_plugin(
            "example.oversized", origin="https://github.com/Example/Oversized.git"
        )
        (oversized / "manifest.json").write_text('{"id":"' + "a" * 300_000 + '"}')
        invalid_utf8 = self.make_installed_plugin(
            "example.invalidutf8", origin="https://github.com/Example/InvalidUtf8.git"
        )
        (invalid_utf8 / "manifest.json").write_bytes(b'\xff\xfe{"id":"bad"}')
        self.py(
            """
import configuration as cfg
snapshot = cfg.snapshot()
theme_slugs = [entry["slug"] for entry in snapshot["themes"]]
assert theme_slugs == ["aurora"], theme_slugs
plugins = {entry["id"]: entry for entry in snapshot["plugins"]}
assert "example.linked" in plugins and plugins["example.linked"]["linked"] is True
assert plugins["example.linked"]["eligible_adopt"] is False
assert plugins["braydonw.omasync"]["is_self"] is True
for folder in ("example.malformed", "example.oversized", "example.invalidutf8"):
    entry = plugins[folder]
    assert entry["manifest_id"] == "" and entry["manifest_name"] == "", (folder, entry)
    assert entry["manifest_version"] == "" and entry["manifest_description"] == "", (folder, entry)
unmanaged_plugins = cfg.unmanaged_plugins({})
unmanaged_ids = {item["extra_id"] for item in unmanaged_plugins}
assert "example.linked" not in unmanaged_ids, unmanaged_ids
assert "braydonw.omasync" not in unmanaged_ids, unmanaged_ids
assert "example.valid" in unmanaged_ids, unmanaged_ids
assert {"example.malformed", "example.oversized", "example.invalidutf8"} <= unmanaged_ids
unmanaged_themes = cfg.unmanaged_themes({})
assert [item["extra_id"] for item in unmanaged_themes] == ["aurora"], unmanaged_themes
assert unmanaged_themes[0]["supported"] is True
assert unmanaged_themes[0]["url"] == "https://github.com/example/omarchy-aurora-theme"
rows = cfg.inventory_rows({}, view="all")
row_names = {row["name"] for row in rows}
assert "plugin:unsupported:example.linked" not in row_names, row_names
assert not any("braydonw.omasync" in name for name in row_names), row_names
assert "theme:https://github.com/example/omarchy-aurora-theme" in row_names, row_names
assert "plugin:https://github.com/example/valid" in row_names, row_names
malformed_row = next(row for row in rows if row.get("extra_id") == "example.malformed")
assert malformed_row["display_name"] == "example.malformed", malformed_row
assert malformed_row["unmanaged"] is True and malformed_row["supported"] is True
assert snapshot["themes"][0]["linked"] is False
"""
        )

    def test_credential_private_local_and_ssh_origins_never_leak(self):
        for folder, origin in (
            ("p_cred", "https://user:secret@gitlab.example/o/r?token=abc"),
            ("p_path", "/home/user/private-repo"),
            ("p_ssh", "git@gitlab.example:Example/Private.git"),
        ):
            self.make_installed_plugin(folder, origin=origin)
        for slug, origin in (
            ("t_cred", "https://user:secret@gitlab.example/o/r?token=xyz"),
            ("t_path", "/home/user/private-theme"),
            ("t_ssh", "git@gitlab.example:Example/Private-Theme.git"),
        ):
            self.make_installed_theme(slug, origin=origin)
        self.make_installed_plugin(
            "p_dirty",
            origin="https://user:secret@gitlab.example/o/r?token=dirty",
        )
        dirty = self.home / ".config/omarchy/plugins/p_dirty/service.sh"
        dirty.write_text("#!/bin/sh\necho dirty\n")
        secrets = [
            "user:secret",
            "token=abc",
            "token=xyz",
            "token=dirty",
            "/home/user/private",
            "gitlab.example",
            "git@gitlab",
        ]

        def assert_clean(value, label):
            text = value if isinstance(value, str) else json.dumps(value)
            for secret in secrets:
                self.assertNotIn(secret, text, f"{label}: {secret}")

        self.py(
            """
import configuration as cfg
import json
secrets = ["user:secret", "token=abc", "token=xyz", "token=dirty",
           "/home/user/private", "gitlab.example", "git@gitlab"]
def check(value, label):
    text = value if isinstance(value, str) else json.dumps(value, default=str)
    for secret in secrets:
        assert secret not in text, (label, secret, text)
    return value
rows = check(cfg.inventory_rows({}, view="all"), "inventory")
assert any(row["extra_id"] == "p_cred" and row["supported"] is False for row in rows)
assert any(row["extra_id"] == "t_cred" and row["supported"] is False for row in rows)
assert all(row["url"] == "" for row in rows if row["extra_id"] in ("p_cred", "t_cred"))
check(cfg.inventory_rows({}, view="unmanaged"), "inventory-unmanaged")
check(cfg.unmanaged_plugins({}), "unmanaged-plugins")
check(cfg.unmanaged_themes({}), "unmanaged-themes")
check(cfg.plan_items({}), "plan-items")
for target in ("p_cred", "p_path", "p_ssh"):
    preview = check(cfg.preview_remove("plugin", target), "preview-plugin-" + target)
    assert preview["entry"].get("origin") is None, preview
    assert "unsupported Git origin" in preview["message"], preview
for target in ("t_cred", "t_path", "t_ssh"):
    preview = check(cfg.preview_remove("theme", target), "preview-theme-" + target)
    assert preview["entry"].get("origin") is None, preview
    assert "unsupported Git origin" in preview["message"], preview
try:
    cfg.preview_remove("plugin", "p_dirty")
except ValueError as exc:
    check(str(exc), "preview-error")
    assert "dirty plugin p_dirty" in str(exc), exc
else:
    raise AssertionError("expected dirty plugin removal preview refusal")
"""
        )
        doctor = self.cli_call("--json", "doctor")
        assert_clean(doctor.stdout, "doctor")
        doctor_data = json.loads(doctor.stdout)
        assert_clean(doctor_data, "doctor-json")
        self.assertTrue(any("Unmanaged plugin p_cred" in finding for finding in doctor_data["findings"]))
        plan = self.cli_call("--json", "plan")
        assert_clean(plan.stdout, "plan")
        for command in (
            ("themes", "list"),
            ("themes", "unmanaged"),
            ("plugins", "list"),
            ("plugins", "unmanaged"),
        ):
            result = self.cli_call("--json", *command)
            assert_clean(result.stdout, "cli-" + "-".join(command))
            data = json.loads(result.stdout)
            assert data, (command, data)
        for command in (
            ("themes", "remove", "t_cred", "--dry-run"),
            ("plugins", "remove", "p_cred", "--dry-run"),
        ):
            result = self.cli_call("--json", *command)
            assert_clean(result.stdout, "preview-" + command[0])
        for command in (
            ("themes", "install", "t_cred"),
            ("plugins", "install", "p_cred"),
            ("themes", "keep", "t_cred"),
            ("plugins", "keep", "p_cred"),
        ):
            result = self.cli_call("--json", *command, check=False)
            self.assertNotEqual(result.returncode, 0, command)
            assert_clean(result.stdout, "error-" + command[0])
            payload = json.loads(result.stdout)
            self.assertIn("failure", payload)

    def test_pin_preservation_layer_isolation_and_skip_forget_provenance(self):
        pin = "a" * 40
        theme_url = "https://github.com/example/omarchy-aurora-theme"
        plugin_url = "https://github.com/example/sample"
        pinned_theme = theme_url + "@" + pin
        pinned_plugin = plugin_url + "@" + pin
        self.py(
            f"""
import configuration as cfg
import tomllib
from pathlib import Path
pin = {pin!r}
theme_url = {theme_url!r}
plugin_url = {plugin_url!r}
pinned_theme = {pinned_theme!r}
pinned_plugin = {pinned_plugin!r}
shared = cfg.SHARED
local = cfg.LOCAL
shared.parent.mkdir(parents=True, exist_ok=True)
shared.write_text(
    "version = 1\\n"
    "[themes]\\n"
    'install = ["' + pinned_theme + '"]\\n'
    "[plugins]\\n"
    'install = ["' + pinned_plugin + '"]\\n'
)
result = cfg.remember_extra("themes", theme_url, "install", "shared")
assert result == {{"name": theme_url, "scope": "shared", "preference": "install"}}, result
data = tomllib.loads(shared.read_text())
assert data["themes"]["install"] == [pinned_theme], data
result = cfg.remember_extra("plugins", plugin_url, "install", "shared")
assert result["preference"] == "install"
data = tomllib.loads(shared.read_text())
assert data["plugins"]["install"] == [pinned_plugin], data

# Shared edits never promote a local pin.
local.write_text(
    "version = 1\\n"
    "[themes]\\n"
    'install = ["' + pinned_theme + '"]\\n'
    "[plugins]\\n"
    'install = ["' + pinned_plugin + '"]\\n'
)
local_before = local.read_text()
shared.write_text("version = 1\\n")
cfg.remember_extra("themes", theme_url, "install", "shared")
cfg.remember_extra("plugins", plugin_url, "install", "shared")
shared_data = tomllib.loads(shared.read_text())
assert shared_data["themes"]["install"] == [theme_url], shared_data
assert shared_data["plugins"]["install"] == [plugin_url], shared_data
assert local.read_text() == local_before
merged = cfg.config()
assert merged["themes"]["install"] == [pinned_theme], merged
assert merged["plugins"]["install"] == [pinned_plugin], merged

# Skip owns provenance; forget reveals the inherited pinned layer.
shared.write_text(
    "version = 1\\n"
    "[themes]\\n"
    'install = ["' + pinned_theme + '"]\\n'
)
local.write_text(
    "version = 1\\n"
    "[themes]\\n"
    'skip = ["' + theme_url + '"]\\n'
)
cfg_merged, prov = cfg.config_with_provenance()
key = "theme:" + theme_url
entry = prov[key]
assert entry["scope"] == "local" and entry["action"] == "skip", entry
assert entry["pin"] == "" and entry["inherited_scope"] == "shared", entry
assert entry["inherited_action"] == "install" and entry["inherited_pin"] == pin, entry
assert entry["scopes"] == ["shared", "local"], entry
assert cfg_merged["themes"]["install"] == [] and cfg_merged["themes"]["skip"] == [theme_url]
cfg.remember_extra("themes", theme_url, "forget", "local")
cfg_merged, prov = cfg.config_with_provenance()
entry = prov[key]
assert entry["scope"] == "shared" and entry["action"] == "install", entry
assert entry["pin"] == pin and entry["inherited_pin"] == "", entry
assert cfg_merged["themes"]["install"] == [pinned_theme], cfg_merged
assert cfg_merged["themes"].get("skip", []) == [], cfg_merged
"""
        )
        shared_path = self.write_shared(
            "version = 1\n"
            "[themes]\n"
            f'install = ["{pinned_theme}"]\n'
            "[plugins]\n"
            f'install = ["{pinned_plugin}"]\n'
        )
        local_path = self.write_local(f'version = 1\n[plugins]\ninstall = ["{pinned_plugin}"]\n')
        preview_plugin = self.cli_json(
            "apps",
            "install",
            "plugin:" + plugin_url,
            "--dry-run",
        )
        self.assertEqual(preview_plugin["action"], "plugin-install")
        self.assertEqual(preview_plugin["pin"], pin)
        self.assertEqual(preview_plugin["url"], plugin_url)
        preview_theme = self.cli_json("themes", "install", "aurora", "--dry-run")
        self.assertEqual(preview_theme["action"], "theme-install")
        self.assertEqual(preview_theme["pin"], pin)
        self.assertEqual(preview_theme["slug"], "aurora")
        self.cli_json("themes", "keep", theme_url, "shared")
        self.assertIn(pinned_theme, shared_path.read_text())
        self.cli_json("plugins", "keep", plugin_url, "local")
        self.assertIn(pinned_plugin, local_path.read_text())

    def test_prewrite_collision_bulk_adopt_cancel_and_section_insertion(self):
        self.write_profile(
            "desktop",
            'version = 1\n[themes]\ninstall = ["https://github.com/example/omarchy-aurora-theme"]\n',
        )
        shared = self.write_shared("version = 1\n")
        before = shared.read_text()
        self.py(
            """
import configuration as cfg
shared = cfg.SHARED
before = shared.read_text()
try:
    cfg.remember_extra("themes", "https://github.com/other/aurora", "install", "shared")
except ValueError as exc:
    assert "Conflicting theme folder name: aurora" in str(exc), exc
else:
    raise AssertionError("shared theme slug collision did not fail before writing")
assert shared.read_text() == before, shared.read_text()
assert not (cfg.CONFIG / "profiles/desktop.toml").read_text().count("other/aurora")

# New [plugins]/[themes] sections are inserted before [[launchers.web]].
shared.write_text(
    "version = 1\\n"
    "[defaults]\\n"
    'browser = "firefox"\\n'
    "\\n"
    "[[launchers.web]]\\n"
    'name = "Demo"\\n'
    'url = "https://example.com"\\n'
    'icon = "web-browser"\\n'
)
cfg.remember_extra("themes", "https://github.com/example/omarchy-forest-theme", "install", "shared")
cfg.remember_extra("plugins", "https://github.com/example/other", "install", "shared")
text = shared.read_text()
assert text.index("[themes]") < text.index("[[launchers.web]]"), text
assert text.index("[plugins]") < text.index("[[launchers.web]]"), text
import tomllib
parsed = tomllib.loads(text)
assert parsed["themes"]["install"] == ["https://github.com/example/omarchy-forest-theme"], parsed
assert parsed["plugins"]["install"] == ["https://github.com/example/other"], parsed
assert parsed["defaults"]["browser"] == "firefox"
assert parsed["launchers"]["web"][0]["name"] == "Demo"
assert (cfg.CONFIG / "profiles/desktop.toml").is_file()
"""
        )
        self.assertEqual(before, "version = 1\n")

        # Bulk adopt cancellation must leave all config files untouched.
        self.make_installed_theme("aurora", origin="https://github.com/example/omarchy-aurora-theme.git")
        self.make_installed_theme("forest", origin="https://github.com/example/omarchy-forest-theme.git")
        shared.write_text("version = 1\n")
        local = self.home / ".config/omasync/local.toml"
        shared_before = shared.read_text()
        local_before = local.read_text() if local.exists() else None
        master, slave = pty.openpty()
        try:
            os.write(master, b"y\nq\n")
            proc = subprocess.run(
                [str(CLI), "themes", "adopt", "shared"],
                cwd=self.base,
                env=self.env,
                stdin=slave,
                text=True,
                capture_output=True,
                timeout=30,
                check=False,
            )
        finally:
            os.close(slave)
            os.close(master)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("No changes saved.", proc.stdout)
        self.assertEqual(shared.read_text(), shared_before)
        self.assertEqual(local.read_text() if local.exists() else None, local_before)

    def test_cli_inventory_preferences_and_adopt_for_themes_and_plugins(self):
        self.make_installed_theme("aurora", origin="https://github.com/example/omarchy-aurora-theme.git")
        self.make_installed_plugin("example.sample", origin="https://github.com/example/sample.git")
        listed = self.cli_json("themes", "list")
        self.assertTrue(listed)
        row = next(item for item in listed if item.get("extra_id") == "aurora")
        self.assertTrue(row["unmanaged"])
        self.assertTrue(row["supported"])
        self.assertEqual(row["url"], "https://github.com/example/omarchy-aurora-theme")
        unmanaged = self.cli_json("themes", "unmanaged")
        self.assertEqual([item["extra_id"] for item in unmanaged], ["aurora"])
        plugins_unmanaged = self.cli_json("plugins", "unmanaged")
        self.assertEqual([item["extra_id"] for item in plugins_unmanaged], ["example.sample"])

        keep = self.cli_json("themes", "keep", "aurora", "shared")
        self.assertEqual(keep["preference"], "install")
        self.assertEqual(keep["scope"], "shared")
        shared = self.home / ".config/omasync/config.toml"
        self.assertIn("https://github.com/example/omarchy-aurora-theme", shared.read_text())
        skip = self.cli_json("themes", "skip", "aurora", "shared")
        self.assertEqual(skip["preference"], "skip")
        self.assertIn("skip", shared.read_text())
        forget = self.cli_json("themes", "forget", "aurora", "shared")
        self.assertEqual(forget["preference"], "forget")
        import tomllib

        theme_data = tomllib.loads(shared.read_text())
        self.assertEqual(theme_data.get("themes", {}).get("install", []), [])
        self.assertEqual(theme_data.get("themes", {}).get("skip", []), [])

        plugin_keep = self.cli_json("plugins", "keep", "example.sample", "local")
        self.assertEqual(plugin_keep["preference"], "install")
        self.assertEqual(plugin_keep["scope"], "local")
        local = self.home / ".config/omasync/local.toml"
        self.assertIn("https://github.com/example/sample", local.read_text())
        plugin_skip = self.cli_json("plugins", "skip", "example.sample", "local")
        self.assertEqual(plugin_skip["preference"], "skip")
        plugin_forget = self.cli_json("plugins", "forget", "example.sample", "local")
        self.assertEqual(plugin_forget["preference"], "forget")
        local_data = tomllib.loads(local.read_text())
        self.assertEqual(local_data.get("plugins", {}).get("install", []), [])
        self.assertEqual(local_data.get("plugins", {}).get("skip", []), [])

        preview = self.cli_json("themes", "adopt", "--dry-run")
        self.assertEqual(preview["action"], "theme-adopt")
        self.assertEqual([item["extra_id"] for item in preview["candidates"]], ["aurora"])
        self.assertEqual(preview["unsupported"], [])
        self.assertEqual(tomllib.loads(shared.read_text()).get("themes", {}).get("install", []), [])
        adopted = self.cli_json("--yes", "themes", "adopt", "shared")
        self.assertEqual(adopted["action"], "adopt")
        self.assertEqual(adopted["kind"], "theme")
        self.assertEqual(
            [item["name"] for item in adopted["adopted"]],
            ["https://github.com/example/omarchy-aurora-theme"],
        )
        self.assertIn("https://github.com/example/omarchy-aurora-theme", shared.read_text())
        plugins_preview = self.cli_json("plugins", "adopt", "--dry-run")
        self.assertEqual(
            [item["extra_id"] for item in plugins_preview["candidates"]],
            ["example.sample"],
        )
        plugin_adopted = self.cli_json("--yes", "plugins", "adopt", "local")
        self.assertEqual(plugin_adopted["kind"], "plugin")
        self.assertEqual(
            [item["name"] for item in plugin_adopted["adopted"]],
            ["https://github.com/example/sample"],
        )
        self.assertIn("https://github.com/example/sample", local.read_text())

    def test_cli_trust_gates_pin_honoring_apps_extra_install_remove_and_remember(self):
        theme_repo = self.make_theme_repo("omarchy-aurora-theme")
        theme_c0 = self.git(theme_repo, "rev-parse", "HEAD")
        self.commit(theme_repo, "Theme second", files={"colors.toml": 'background = "#222222"\n'})
        theme_url = "https://github.com/Example/omarchy-aurora-theme"
        self.map_clone(theme_url + ".git", theme_repo)
        plugin_repo = self.make_plugin_repo("sample-plugin")
        plugin_p0 = self.git(plugin_repo, "rev-parse", "HEAD")
        self.commit(plugin_repo, "Plugin second", files={"service.sh": "#!/bin/sh\necho 2\n"})
        plugin_url = "https://github.com/Example/Sample"
        self.map_clone(plugin_url + ".git", plugin_repo)
        other_repo = self.make_plugin_repo(
            "other-plugin",
            manifest={**VALID_PLUGIN_MANIFEST, "id": "example.other"},
        )
        other_url = "https://github.com/Example/Other"
        self.map_clone(other_url + ".git", other_repo)
        self.map_clone("https://github.com/example/other.git", other_repo)
        forest_repo = self.make_theme_repo("omarchy-forest-theme")
        forest_url = "https://github.com/Example/omarchy-forest-theme"
        self.map_clone(forest_url + ".git", forest_repo)
        self.map_clone("https://github.com/example/omarchy-forest-theme.git", forest_repo)
        shared = self.write_shared(
            "version = 1\n"
            "[themes]\n"
            f'install = ["{theme_url}@{theme_c0}"]\n'
            "[plugins]\n"
            f'install = ["{plugin_url}@{plugin_p0}"]\n'
        )

        for command in (
            ("--yes", "plugins", "install", plugin_url),
            ("--yes", "apps", "install", "plugin:" + plugin_url),
            ("--yes", "apply"),
        ):
            result = self.cli_call("--json", *command, check=False)
            self.assertNotEqual(result.returncode, 0, command)
            payload = json.loads(result.stdout)
            self.assertIn("--trust-plugins", payload.get("failure", ""), payload)
        self.assertFalse((self.home / ".config/omarchy/plugins/example.sample").exists())
        self.assertFalse((self.home / ".config/omarchy/themes/aurora").exists())

        theme_install = self.cli_json("--yes", "themes", "install", "aurora")
        self.assertEqual(theme_install["action"], "install")
        self.assertEqual(theme_install["name"], "aurora")
        self.assertEqual(theme_install["url"], theme_url)
        theme_path = self.home / ".config/omarchy/themes/aurora"
        self.assertEqual(self.git(theme_path, "rev-parse", "HEAD"), theme_c0)
        detached = self.cmd("git", "-C", str(theme_path), "symbolic-ref", "-q", "HEAD", check=False)
        self.assertNotEqual(detached.returncode, 0)
        self.assertNotIn("omarchy theme set", self.log.read_text())

        self.list_json.write_text(json.dumps([{"id": "example.sample"}, {"id": "example.other"}]))
        apps_plugin = self.cli_json(
            "--yes", "--trust-plugins", "apps", "install", "plugin:" + plugin_url
        )
        self.assertEqual(apps_plugin["action"], "install")
        self.assertEqual(apps_plugin["name"], "example.sample")
        plugin_path = self.home / ".config/omarchy/plugins/example.sample"
        self.assertEqual(self.git(plugin_path, "rev-parse", "HEAD"), plugin_p0)
        detached = self.cmd("git", "-C", str(plugin_path), "symbolic-ref", "-q", "HEAD", check=False)
        self.assertNotEqual(detached.returncode, 0)
        log = self.log.read_text()
        self.assertIn("omarchy plugin validate", log)
        self.assertIn("omarchy-shell shell rescanPlugins", log)
        self.assertIn("omarchy-plugin-enable example.sample", log)

        plugins_install = self.cli_json("--yes", "--trust-plugins", "plugins", "install", other_url)
        self.assertEqual(plugins_install["action"], "install")
        self.assertEqual(plugins_install["name"], "example.other")
        self.assertEqual(plugins_install["url"], "https://github.com/Example/Other")
        plugins_remove = self.cli_json("--yes", "plugins", "remove", "example.other")
        self.assertTrue(plugins_remove["removed"])
        self.assertEqual(plugins_remove["kind"], "plugin")
        self.assertEqual(plugins_remove["id"], "example.other")
        self.assertFalse((self.home / ".config/omarchy/plugins/example.other").exists())

        app_theme = self.cli_json("--yes", "apps", "install", "theme:" + forest_url)
        self.assertEqual(app_theme["action"], "install")
        self.assertEqual(app_theme["name"], "forest")
        self.assertTrue((self.home / ".config/omarchy/themes/forest").is_dir())
        app_theme_remove = self.cli_json("--yes", "apps", "remove", "theme:forest")
        self.assertTrue(app_theme_remove["removed"])
        self.assertEqual(app_theme_remove["slug"], "forest")
        self.assertFalse((self.home / ".config/omarchy/themes/forest").exists())

        theme_remove = self.cli_json("--yes", "themes", "remove", "aurora")
        self.assertTrue(theme_remove["removed"])
        self.assertEqual(theme_remove["slug"], "aurora")
        self.assertFalse(theme_path.exists())
        log = self.log.read_text()
        self.assertIn("omarchy theme remove aurora", log)
        self.assertIn("omarchy plugin remove example.other --yes", log)

        app_plugin_remove = self.cli_json("--yes", "apps", "remove", "plugin:example.sample")
        self.assertTrue(app_plugin_remove["removed"])
        self.assertEqual(app_plugin_remove["id"], "example.sample")
        self.assertFalse(plugin_path.exists())

        remembered_plugin = self.cli_json("apps", "remember", "plugin:" + other_url, "install", "local")
        self.assertEqual(remembered_plugin["preference"], "install")
        self.assertEqual(remembered_plugin["name"], "https://github.com/Example/Other")
        remembered_theme = self.cli_json("apps", "remember", "theme:" + forest_url, "skip", "local")
        self.assertEqual(remembered_theme["preference"], "skip")
        self.assertEqual(remembered_theme["name"], "https://github.com/Example/omarchy-forest-theme")
        local = self.home / ".config/omasync/local.toml"
        self.assertIn("https://github.com/Example/Other", local.read_text())
        self.assertIn("https://github.com/Example/omarchy-forest-theme", local.read_text())
        self.assertEqual(shared.read_text().count(theme_url), 1)

    def test_cli_panel_protocol_envelopes_and_live_mutation_rejections(self):
        self.make_installed_theme("aurora", origin="https://github.com/example/omarchy-aurora-theme.git")
        self.make_installed_plugin("example.sample", origin="https://github.com/example/sample.git")
        for args in (
            ("themes", "list"),
            ("themes", "unmanaged"),
            ("plugins", "list"),
            ("plugins", "unmanaged"),
        ):
            code, env = self.panel_call(*args)
            self.assertEqual(code, 0, (args, env))
            self.assertTrue(env["ok"], (args, env))
            self.assertTrue(env["data"], args)
        code, env = self.panel_call("--dry-run", "themes", "adopt")
        self.assertEqual(code, 0, env)
        self.assertEqual([item["extra_id"] for item in env["data"]["candidates"]], ["aurora"])
        code, env = self.panel_call("--dry-run", "plugins", "adopt")
        self.assertEqual([item["extra_id"] for item in env["data"]["candidates"]], ["example.sample"])
        code, env = self.panel_call(
            "--dry-run", "themes", "install", "https://github.com/Example/omarchy-forest-theme"
        )
        self.assertEqual(code, 0, env)
        self.assertEqual(env["data"]["action"], "theme-install")
        self.assertEqual(env["data"]["slug"], "forest")
        code, env = self.panel_call("--dry-run", "themes", "remove", "aurora")
        self.assertEqual(code, 0, env)
        self.assertEqual(env["data"]["kind"], "theme")
        self.assertTrue(env["data"]["removable"])
        code, env = self.panel_call("--dry-run", "plugins", "remove", "example.sample")
        self.assertEqual(code, 0, env)
        self.assertEqual(env["data"]["extra_id"], "example.sample")
        self.assertTrue((self.home / ".config/omarchy/themes/aurora").is_dir())
        self.assertTrue((self.home / ".config/omarchy/plugins/example.sample").is_dir())

        code, env = self.panel_call("themes", "keep", "aurora", "shared")
        self.assertEqual(code, 0, env)
        self.assertEqual(env["data"]["preference"], "install")
        code, env = self.panel_call("themes", "skip", "aurora", "shared")
        self.assertEqual(env["data"]["preference"], "skip")
        code, env = self.panel_call("themes", "forget", "aurora", "shared")
        self.assertEqual(env["data"]["preference"], "forget")
        code, env = self.panel_call("plugins", "keep", "example.sample", "local")
        self.assertEqual(env["data"]["preference"], "install")
        code, env = self.panel_call("plugins", "skip", "example.sample", "local")
        self.assertEqual(env["data"]["preference"], "skip")
        code, env = self.panel_call("plugins", "forget", "example.sample", "local")
        self.assertEqual(env["data"]["preference"], "forget")

        rejected = (
            ("themes", "adopt"),
            ("themes", "install", "https://github.com/Example/omarchy-forest-theme"),
            ("themes", "remove", "aurora", "--yes"),
            ("plugins", "adopt"),
            ("plugins", "install", "https://github.com/Example/Other"),
            ("plugins", "remove", "example.sample", "--yes"),
        )
        for args in rejected:
            code, env = self.panel_call(*args)
            self.assertEqual(code, 1, (args, env))
            self.assertFalse(env["ok"], (args, env))
            text = " ".join(
                str(env.get(key, "")) for key in ("what", "todo", "details", "failure")
            ).lower()
            self.assertIn("terminal", text, (args, env))
        self.assertTrue((self.home / ".config/omarchy/themes/aurora").is_dir())
        self.assertTrue((self.home / ".config/omarchy/plugins/example.sample").is_dir())
        self.assertFalse((self.home / ".config/omarchy/themes/forest").exists())
        self.assertFalse((self.home / ".config/omarchy/plugins/example.other").exists())

    def test_cli_apps_user_ranks_extras_in_group_zero_and_doctor_plan_report_them(self):
        self.make_installed_theme("aurora", origin="https://github.com/example/omarchy-aurora-theme.git")
        self.make_installed_plugin("example.sample", origin="https://github.com/example/sample.git")
        self.extra_pkgs.write_text("1")
        rows = self.cli_json("apps", "user")
        names = [row["name"] for row in rows]
        self.assertIn("custompkg", names)
        plugin_name = "plugin:https://github.com/example/sample"
        theme_name = "theme:https://github.com/example/omarchy-aurora-theme"
        self.assertIn(plugin_name, names)
        self.assertIn(theme_name, names)
        custom_index = names.index("custompkg")
        self.assertLess(names.index(plugin_name), custom_index)
        self.assertLess(names.index(theme_name), custom_index)
        by_name = {row["name"]: row for row in rows}
        self.assertEqual(by_name[plugin_name]["category_path"], ["plugins"])
        self.assertEqual(by_name[theme_name]["category_path"], ["themes"])

        doctor = self.cli_json("doctor")
        findings = "\n".join(doctor["findings"])
        self.assertIn("Unmanaged plugin example.sample", findings)
        self.assertIn("Unmanaged theme aurora", findings)

        self.write_shared(
            'version = 1\n[themes]\ninstall = ["https://github.com/Example/omarchy-forest-theme"]\n'
        )
        plan = self.cli_json("plan")
        by_kind = {}
        for item in plan:
            by_kind.setdefault(item["kind"], []).append(item)
        self.assertIn("theme", by_kind)
        theme_op = by_kind["theme"][0]
        self.assertEqual(theme_op["slug"], "forest")
        self.assertEqual(theme_op["canonical"], "https://github.com/example/omarchy-forest-theme")
        self.assertIn("plugin-unmanaged", by_kind)
        self.assertIn("theme-unmanaged", by_kind)
        self.assertFalse(any(item["kind"] == "install" for item in plan))

    def test_cli_list_apps_and_extras_split_inventory_and_panel_envelopes(self):
        (self.omarchy / "applications/Maps.desktop").write_text(
            "[Desktop Entry]\nName=Maps\nType=Application\n"
            "Exec=omarchy-launch-webapp https://maps.example/\n"
        )
        (self.omarchy / "default/regions/global/applications").write_text("Maps\n")
        self.write_file(
            self.home / ".local/share/applications/Docs.desktop",
            "[Desktop Entry]\nName=Docs\nType=Application\n"
            "Exec=omarchy-launch-webapp https://docs.example/\nIcon=web-browser\n",
        )
        self.write_shared(
            "version = 1\n"
            '[launchers.omarchy]\ninstall = ["Maps"]\n'
            '[[launchers.web]]\nname = "Custom Web"\nurl = "https://custom.example/"\n'
            '[[launchers.tui]]\nname = "Custom TUI"\ncommand = "top"\n'
        )
        self.make_installed_theme("aurora", origin="https://github.com/example/omarchy-aurora-theme.git")
        self.make_installed_plugin("example.sample", origin="https://github.com/example/sample.git")
        self.write_exec(
            "pacman",
            'case "$1" in\n'
            '  -Q) printf "btop 1.0\\nneovim 1.0\\n" ;;\n'
            '  -Qqe) printf "btop\\nneovim\\n" ;;\n'
            "  -Qqm) true ;;\n"
            "esac\nexit 0\n",
        )

        plugin_name = "plugin:https://github.com/example/sample"
        theme_name = "theme:https://github.com/example/omarchy-aurora-theme"
        apps_rows = self.cli_json("list", "apps", "all")
        app_names = {row["name"] for row in apps_rows}
        self.assertIn("btop", app_names)
        self.assertIn("neovim", app_names)
        for name in (
            "launcher:Maps",
            "launcher:Docs",
            "launcher:Custom Web",
            "launcher:Custom TUI",
            plugin_name,
            theme_name,
        ):
            self.assertNotIn(name, app_names)
        self.assertTrue(all((row.get("category_path") or [])[:1] != ["launchers"] for row in apps_rows))
        self.assertTrue(all(row.get("app_type") not in ("plugin", "theme") for row in apps_rows))
        self.assertTrue(any(row["app_type"] == "tui" for row in apps_rows))

        launchers = self.cli_json("list", "extras", "launchers")
        launcher_names = {row["name"] for row in launchers}
        self.assertEqual(
            launcher_names,
            {"launcher:Maps", "launcher:Docs", "launcher:Custom Web", "launcher:Custom TUI"},
        )
        self.assertTrue(all((row.get("category_path") or [])[:1] == ["launchers"] for row in launchers))
        by_name = {row["name"]: row for row in launchers}
        self.assertTrue(by_name["launcher:Maps"]["stock_launcher"])
        self.assertFalse(by_name["launcher:Docs"]["stock_launcher"])
        self.assertEqual(by_name["launcher:Custom TUI"]["category_path"], ["launchers", "tui"])
        plugins = self.cli_json("list", "extras", "plugins")
        self.assertEqual([row["name"] for row in plugins], [plugin_name])
        self.assertEqual(plugins[0]["category_path"], ["plugins"])
        themes = self.cli_json("list", "extras", "themes")
        self.assertEqual([row["name"] for row in themes], [theme_name])
        self.assertEqual(themes[0]["category_path"], ["themes"])
        all_extras = self.cli_json("list", "extras", "all")
        self.assertEqual(
            {row["name"] for row in all_extras},
            launcher_names | {plugin_name, theme_name},
        )
        self.assertNotIn("btop", {row["name"] for row in all_extras})
        self.assertNotIn("neovim", {row["name"] for row in all_extras})

        # Existing combined `omasync apps user` CLI behavior stays intact.
        legacy_names = {row["name"] for row in self.cli_json("apps", "user")}
        self.assertIn(plugin_name, legacy_names)
        self.assertIn(theme_name, legacy_names)
        self.assertIn("launcher:Custom Web", legacy_names)

        code, env = self.panel_call("list", "extras", "all")
        self.assertEqual(code, 0, env)
        self.assertTrue(env["ok"], env)
        self.assertEqual(
            {row["name"] for row in env["data"]},
            launcher_names | {plugin_name, theme_name},
        )
        panel_by_name = {row["name"]: row for row in env["data"]}
        self.assertEqual(panel_by_name["launcher:Maps"]["launch_target"], "https://maps.example/")
        self.assertEqual(
            panel_by_name["launcher:Custom Web"]["launch_target"], "https://custom.example/"
        )
        self.assertEqual(panel_by_name["launcher:Custom TUI"]["launch_target"], "top")
        self.assertIn("launch_found", panel_by_name["launcher:Custom TUI"])
        code, env = self.panel_call("list", "apps", "user")
        self.assertEqual(code, 0, env)
        self.assertTrue(env["ok"], env)
        self.assertTrue(all(row.get("app_type") not in ("plugin", "theme") for row in env["data"]))
        code, env = self.panel_call("list", "extras", "invalid")
        self.assertEqual(code, 1, env)
        self.assertFalse(env["ok"], env)
        self.assertIn("extras view", env["what"])

    def test_rewrite_and_credential_dry_run_errors_never_leak(self):
        secret_url = "https://user:secret@evil.invalid/o/r?token=xyz"
        secret_owner_url = "https://github.com/user:secret/repo"
        commands = (
            ("--dry-run", "apps", "remember", "theme:" + secret_url, "skip", "shared"),
            ("--dry-run", "apps", "remember", "plugin:" + secret_url, "skip", "shared"),
            ("--dry-run", "apps", "remember", secret_url, "install", "shared"),
            ("--dry-run", "apps", "remember", secret_owner_url, "install", "shared"),
            ("--dry-run", "themes", "keep", secret_url, "shared"),
            ("--dry-run", "plugins", "keep", secret_url, "shared"),
            ("--dry-run", "themes", "keep", secret_owner_url, "shared"),
            ("--dry-run", "themes", "install", secret_url),
            ("--dry-run", "plugins", "install", secret_url),
        )
        secrets = ("secret", "token=xyz", "evil.invalid")
        for command in commands:
            result = self.cli_call("--json", *command, check=False)
            self.assertNotEqual(result.returncode, 0, command)
            for leaked in secrets:
                self.assertNotIn(leaked, result.stdout, command)
            payload = json.loads(result.stdout)
            self.assertIn("failure", payload, command)
            code, env = self.panel_call(*command)
            self.assertEqual(code, 1, (command, env))
            self.assertFalse(env["ok"], (command, env))
            dumped = json.dumps(env)
            for leaked in secrets:
                self.assertNotIn(leaked, dumped, command)

        self.write_exec(
            "git",
            f"#!{sys.executable}\n"
            "import os\n"
            "import subprocess\n"
            "import sys\n"
            "args = sys.argv[1:]\n"
            "if 'ls-remote' in args and '--get-url' in args:\n"
            "    print(os.environ['OMASYNC_TEST_REWRITE_URL'])\n"
            "    sys.exit(0)\n"
            f"result = subprocess.run([{self.real_git!r}, *args])\n"
            "sys.exit(result.returncode)\n",
        )
        env = {**self.env, "OMASYNC_TEST_REWRITE_URL": secret_url}
        result = self.cli_call(
            "--json",
            "themes",
            "install",
            "https://github.com/Example/omarchy-aurora-theme",
            check=False,
            env=env,
        )
        self.assertNotEqual(result.returncode, 0)
        for leaked in secrets:
            self.assertNotIn(leaked, result.stdout)
        payload = json.loads(result.stdout)
        self.assertIn("resolved to an unsupported remote", payload.get("failure", ""), payload)
        self.assertFalse((self.home / ".config/omarchy/themes/aurora").exists())

    def test_skip_pin_lookup_and_no_local_pin_promotion(self):
        theme_repo = self.make_theme_repo("skip-pin-theme-src")
        theme_pin = self.git(theme_repo, "rev-parse", "HEAD")
        self.commit(theme_repo, "Second", files={"colors.toml": 'background = "#222222"\n'})
        theme_url = "https://github.com/Example/omarchy-aurora-theme"
        self.map_clone(theme_url + ".git", theme_repo)
        plugin_repo = self.make_plugin_repo(
            "skip-pin-plugin-src",
            manifest={**VALID_PLUGIN_MANIFEST, "id": "example.sample"},
        )
        plugin_pin = self.git(plugin_repo, "rev-parse", "HEAD")
        self.commit(plugin_repo, "Second", files={"service.sh": "#!/bin/sh\necho 2\n"})
        plugin_url = "https://github.com/Example/Sample"
        self.map_clone(plugin_url + ".git", plugin_repo)
        self.list_json.write_text(json.dumps([{"id": "example.sample"}]))
        self.write_shared(
            "version = 1\n"
            "[themes]\n"
            f'skip = ["{theme_url}@{theme_pin}"]\n'
            "[plugins]\n"
            f'skip = ["{plugin_url}@{plugin_pin}"]\n'
        )
        preview_theme = self.cli_json("themes", "install", theme_url, "--dry-run")
        self.assertEqual(preview_theme["pin"], theme_pin)
        self.assertEqual(preview_theme["slug"], "aurora")
        self.assertEqual(preview_theme["url"], theme_url)
        preview_plugin = self.cli_json("plugins", "install", plugin_url, "--dry-run")
        self.assertEqual(preview_plugin["pin"], plugin_pin)
        self.assertEqual(preview_plugin["url"], plugin_url)
        installed_theme = self.cli_json("--yes", "themes", "install", theme_url)
        self.assertEqual(installed_theme["name"], "aurora")
        self.assertEqual(installed_theme["url"], theme_url)
        theme_path = self.home / ".config/omarchy/themes/aurora"
        self.assertEqual(self.git(theme_path, "rev-parse", "HEAD"), theme_pin)
        installed_plugin = self.cli_json("--yes", "--trust-plugins", "plugins", "install", plugin_url)
        self.assertEqual(installed_plugin["name"], "example.sample")
        self.assertEqual(installed_plugin["url"], plugin_url)
        plugin_path = self.home / ".config/omarchy/plugins/example.sample"
        self.assertEqual(self.git(plugin_path, "rev-parse", "HEAD"), plugin_pin)

        self.write_shared("version = 1\n")
        local_text = f'version = 1\n[themes]\ninstall = ["{theme_url}@{theme_pin}"]\n'
        local_path = self.write_local(local_text)
        kept = self.cli_json("themes", "keep", "aurora", "shared")
        self.assertEqual(kept["preference"], "install")
        shared_text = (self.home / ".config/omasync/config.toml").read_text()
        self.assertIn(theme_url, shared_text)
        self.assertNotIn(theme_pin, shared_text)
        self.assertEqual(local_path.read_text(), local_text)

    def test_local_preference_conflicts_with_inactive_profile(self):
        self.write_profile(
            "desktop",
            'version = 1\n[themes]\ninstall = ["https://github.com/example/omarchy-aurora-theme"]\n',
        )
        local = self.write_local("version = 1\n")
        for args in (
            ("--json", "themes", "keep", "https://github.com/other/aurora", "local"),
            ("--json", "--dry-run", "themes", "keep", "https://github.com/other/aurora", "local"),
        ):
            result = self.cli_call(*args, check=False)
            self.assertNotEqual(result.returncode, 0, args)
            payload = json.loads(result.stdout)
            self.assertIn("Conflicting theme folder name: aurora", payload.get("failure", ""), payload)
            self.assertEqual(local.read_text(), "version = 1\n", args)

    def test_bulk_adopt_render_failure_and_write_rollback(self):
        self.write_shared("version = 1\n")
        self.write_profile(
            "desktop",
            'version = 1\nthemes.install = ["https://github.com/other/nonconflict-theme"]\n',
        )
        self.py(
            """
import configuration as cfg
from pathlib import Path

shared = cfg.SHARED
desktop = cfg.CONFIG / "profiles/desktop.toml"
assignments = [
    ("https://github.com/example/omarchy-aurora-theme", "install", "shared"),
    ("https://github.com/example/omarchy-forest-theme", "install", "desktop"),
]
shared_before = shared.read_text()
desktop_before = desktop.read_text()
try:
    cfg.apply_bulk_extras("themes", assignments)
except ValueError:
    pass
else:
    raise AssertionError("expected dotted-key TOML render failure")
assert shared.read_text() == shared_before
assert desktop.read_text() == desktop_before

shared.write_text("version = 1\\n")
desktop.write_text("version = 1\\n")
shared_before = shared.read_text()
desktop_before = desktop.read_text()
orig_atomic = cfg.atomic
failed = {"desktop": False}

def flaky_atomic(path, text, **kw):
    if Path(path) == desktop and not failed["desktop"]:
        failed["desktop"] = True
        raise OSError("simulated write failure")
    return orig_atomic(path, text, **kw)

cfg.atomic = flaky_atomic
try:
    cfg.apply_bulk_extras("themes", assignments)
except ValueError as exc:
    assert "Rolled back changes to 1 configuration file(s)." in str(exc), exc
else:
    raise AssertionError("expected write failure rollback")
finally:
    cfg.atomic = orig_atomic
assert failed["desktop"] is True
assert shared.read_text() == shared_before
assert desktop.read_text() == desktop_before
"""
        )

    def test_trust_plugins_alone_does_not_bypass_yes(self):
        plugin_repo = self.make_plugin_repo("twoflag-plugin-src")
        plugin_url = "https://github.com/Example/Sample"
        self.map_clone(plugin_url + ".git", plugin_repo)
        self.list_json.write_text(json.dumps([{"id": "example.sample"}]))
        self.write_shared(f'version = 1\n[plugins]\ninstall = ["{plugin_url}"]\n')
        plugin_path = self.home / ".config/omarchy/plugins/example.sample"
        result = self.cli_call(
            "--json", "--trust-plugins", "plugins", "install", plugin_url, check=False
        )
        self.assertNotEqual(result.returncode, 0)
        payload = json.loads(result.stdout)
        failure = payload.get("failure", "")
        self.assertTrue("--yes" in failure or "Canceled" in failure, payload)
        self.assertFalse(plugin_path.exists())
        self.assertFalse(list((self.home / ".config/omarchy").glob(".omasync-plugin-stage.*")))

        apply_result = self.cli_call("--json", "--trust-plugins", "apply", check=False)
        self.assertNotEqual(apply_result.returncode, 0)
        apply_payload = json.loads(apply_result.stdout)
        self.assertTrue(apply_payload.get("failure"), apply_payload)
        self.assertFalse(plugin_path.exists())

        applied = self.cli_json("--yes", "--trust-plugins", "apply")
        self.assertGreaterEqual(applied["applied"], 1)
        self.assertTrue(plugin_path.is_dir())

    def test_mixed_case_repo_casing_and_derived_slug(self):
        rose_repo = self.make_theme_repo("rose-theme-src")
        rose_url = "https://github.com/Example/Omarchy-Rose-Theme"
        self.map_clone(rose_url + ".git", rose_repo)
        shared = self.write_shared("version = 1\n")
        preview = self.cli_json("themes", "install", rose_url, "--dry-run")
        self.assertEqual(preview["slug"], "omarchy-rose-theme")
        self.assertEqual(preview["url"], rose_url)
        installed = self.cli_json("--yes", "themes", "install", rose_url)
        self.assertEqual(installed["name"], "omarchy-rose-theme")
        self.assertEqual(installed["url"], rose_url)
        theme_path = self.home / ".config/omarchy/themes/omarchy-rose-theme"
        self.assertTrue(theme_path.is_dir())
        kept = self.cli_json("themes", "keep", "omarchy-rose-theme", "shared")
        self.assertEqual(kept["preference"], "install")
        shared_text = shared.read_text()
        self.assertIn(rose_url, shared_text)
        self.assertNotIn("https://github.com/example/omarchy-rose-theme", shared_text)

        shared.write_text("version = 1\n")
        adopt_preview = self.cli_json("themes", "adopt", "--dry-run")
        candidate = next(
            item for item in adopt_preview["candidates"] if item.get("extra_id") == "omarchy-rose-theme"
        )
        self.assertEqual(candidate["url"], rose_url)
        self.assertEqual(candidate["extra_id"], "omarchy-rose-theme")
        adopted = self.cli_json("--yes", "themes", "adopt", "shared")
        self.assertEqual(adopted["adopted"][0]["name"], rose_url)
        shared_text = shared.read_text()
        self.assertIn(rose_url, shared_text)
        self.assertNotIn("https://github.com/example/omarchy-rose-theme", shared_text)

    def test_cleanup_stage_leaves_replaced_directory_untouched(self):
        repo = self.make_theme_repo("stage-swap-src")
        url = "https://github.com/Example/omarchy-swap-theme"
        code = (
            self.install_patch({url + ".git": str(repo)})
            + """
import os
from pathlib import Path

om = cfg.HOME / ".config/omarchy"

def confirm(message):
    stages = list(om.glob(".omasync-theme-stage.*"))
    assert len(stages) == 1, stages
    stage = stages[0]
    moved = om / "moved-stage"
    os.rename(stage, moved)
    stage.mkdir()
    (stage / "keep.txt").write_text("replacement\\\\n")
    raise ValueError("Canceled by reviewer.")

try:
    cfg.install_theme("https://github.com/Example/omarchy-swap-theme", confirm)
except ValueError as exc:
    assert "Canceled by reviewer" in str(exc), exc
else:
    raise AssertionError("expected cancellation")
replacement = next(om.glob(".omasync-theme-stage.*"))
assert replacement.is_dir(), replacement
assert (replacement / "keep.txt").read_text() == "replacement\\\\n"
moved = om / "moved-stage"
assert moved.is_dir() and (moved / "colors.toml").is_file(), list(moved.iterdir())
assert not (om / "themes/swap").exists()
"""
        )
        self.py(code)

    def test_duplicate_origin_names_and_expected_slug(self):
        self.make_installed_plugin("example.one", origin="https://github.com/example/sample.git")
        self.make_installed_plugin("example.two", origin="https://github.com/example/sample.git")
        self.make_installed_theme(
            "rose-custom", origin="https://github.com/Example/Omarchy-Rose-Theme.git"
        )
        expected_names = {
            "example.one": "plugin:https://github.com/example/sample#example.one",
            "example.two": "plugin:https://github.com/example/sample#example.two",
        }

        def check_duplicate_rows(rows):
            by_id = {
                row["extra_id"]: row["name"] for row in rows if row.get("extra_id") in expected_names
            }
            self.assertEqual(by_id, expected_names)

        rows = self.cli_json("plugins", "list")
        check_duplicate_rows(rows)
        for name in expected_names.values():
            preview = self.cli_json("plugins", "remove", name, "--dry-run")
            self.assertIn(preview["extra_id"], ("example.one", "example.two"))
            self.assertTrue(preview["removable"])

        self.write_shared('version = 1\n[plugins]\ninstall = ["https://github.com/example/sample"]\n')
        configured_rows = self.cli_json("plugins", "list")
        check_duplicate_rows(configured_rows)

        theme_rows = self.cli_json("themes", "list")
        row = next(item for item in theme_rows if item.get("extra_id") == "rose-custom")
        self.assertEqual(row["expected_slug"], "omarchy-rose-theme")
        self.assertEqual(row["url"], "https://github.com/Example/Omarchy-Rose-Theme")

    def test_bare_url_fragments_rejected_and_row_suffix_stripped(self):
        bad_theme = "https://github.com/example/omarchy-aurora-theme#branch"
        bad_plugin = "https://github.com/example/sample#branch"
        for command in (
            ("--dry-run", "themes", "keep", bad_theme, "shared"),
            ("--dry-run", "plugins", "keep", bad_plugin, "shared"),
            ("--dry-run", "themes", "install", bad_theme),
            ("--dry-run", "plugins", "install", bad_plugin),
        ):
            result = self.cli_call("--json", *command, check=False)
            self.assertNotEqual(result.returncode, 0, command)
            payload = json.loads(result.stdout)
            self.assertIn("GitHub HTTPS", payload.get("failure", ""), payload)
        self.assertFalse((self.home / ".config/omasync/config.toml").exists())
        valid = self.cli_json(
            "--dry-run", "plugins", "keep", "plugin:https://github.com/example/sample#dir1", "shared"
        )
        self.assertEqual(valid["name"], "https://github.com/example/sample")
        self.assertEqual(valid["action"], "plugin-keep")
        self.assertEqual(valid["scope"], "shared")
        remembered = self.cli_json(
            "--dry-run",
            "apps",
            "remember",
            "plugin:https://github.com/example/sample#dir1",
            "install",
            "shared",
        )
        self.assertEqual(remembered["name"], "https://github.com/example/sample")
        self.assertEqual(remembered["preference"], "install")
        self.assertEqual(remembered["scope"], "shared")

    def test_absent_row_preserves_url_case(self):
        self.write_shared(
            'version = 1\n[themes]\ninstall = ["https://github.com/Example/Omarchy-Rose-Theme"]\n'
        )
        self.py(
            """
import configuration as cfg
rows = cfg.inventory_rows(cfg.config(), view="all")
row = next(item for item in rows if item.get("extra_id") == "omarchy-rose-theme")
assert row["installed"] is False, row
assert row["name"] == "theme:https://github.com/example/omarchy-rose-theme", row
assert row["url"] == "https://github.com/Example/Omarchy-Rose-Theme", row
"""
        )
        listed = self.cli_json("themes", "list")
        row = next(item for item in listed if item.get("extra_id") == "omarchy-rose-theme")
        self.assertEqual(row["url"], "https://github.com/Example/Omarchy-Rose-Theme")

    def test_post_replace_atomic_failure_rolls_back_all_files(self):
        self.py(
            """
import configuration as cfg
from pathlib import Path

shared = cfg.SHARED
desktop = cfg.CONFIG / "profiles/desktop.toml"
shared.parent.mkdir(parents=True, exist_ok=True)
desktop.parent.mkdir(parents=True, exist_ok=True)
shared.write_text("version = 1\\n")
desktop.write_text("version = 1\\n")
assignments = [
    ("https://github.com/example/omarchy-aurora-theme", "install", "shared"),
    ("https://github.com/example/omarchy-forest-theme", "install", "desktop"),
]
orig_atomic = cfg.atomic
failed = [False]

def failing_atomic(path, text, **kw):
    if Path(path) == desktop and not failed[0]:
        failed[0] = True
        orig_atomic(path, text, **kw)
        raise OSError("fsync failed")
    return orig_atomic(path, text, **kw)

cfg.atomic = failing_atomic
try:
    cfg.apply_bulk_extras("themes", assignments)
except ValueError as exc:
    assert "fsync failed" in str(exc), exc
else:
    raise AssertionError("expected post-replace atomic failure rollback")
finally:
    cfg.atomic = orig_atomic
assert failed[0] is True
assert shared.read_text() == "version = 1\\n", shared.read_text()
assert desktop.read_text() == "version = 1\\n", desktop.read_text()
"""
        )

    def test_config_size_limit_enforced_before_write(self):
        self.py(
            """
import configuration as cfg
shared = cfg.SHARED
shared.parent.mkdir(parents=True, exist_ok=True)
header = "version = 1\\n"
pad_line = "#" + "x" * 98 + "\\n"
target_size = 511_980
count, remainder = divmod(target_size - len(header), len(pad_line))
text = header + pad_line * count
if remainder:
    text += "#" + "y" * (remainder - 2) + "\\n"
assert len(text.encode("utf-8")) == target_size
shared.write_text(text)
before = shared.read_text()
try:
    cfg.remember_extra(
        "themes", "https://github.com/example/omarchy-aurora-theme", "install", "shared"
    )
except ValueError as exc:
    assert "exceeds the maximum supported file size" in str(exc), exc
else:
    raise AssertionError("expected config size limit refusal")
assert shared.read_text() == before
assert cfg.load(shared) == {"version": 1}
"""
        )

    def test_apps_remember_terminal_preview_complete(self):
        result = self.cli_call(
            "apps",
            "remember",
            "theme:https://github.com/Example/Omarchy-Rose-Theme",
            "install",
            "shared",
            "--dry-run",
        )
        self.assertEqual(result.returncode, 0)
        self.assertIn("Preview theme-remember:", result.stdout)
        self.assertIn("https://github.com/Example/Omarchy-Rose-Theme", result.stdout)
        self.assertIn("install", result.stdout)
        self.assertIn("shared", result.stdout)
        self.assertFalse((self.home / ".config/omasync/config.toml").exists())

    def test_same_layer_keep_preserves_last_effective_pin(self):
        pin = "b" * 40
        unpinned = "https://github.com/example/omarchy-aurora-theme"
        pinned = unpinned + "@" + pin
        self.write_shared('version = 1\n[themes]\ninstall = ["' + unpinned + '", "' + pinned + '"]\n')
        self.py(
            f"""
import configuration as cfg
import tomllib
pin = {pin!r}
unpinned = {unpinned!r}
pinned = {pinned!r}
result = cfg.remember_extra("themes", unpinned, "install", "shared")
assert result == {{"name": unpinned, "scope": "shared", "preference": "install"}}, result
data = tomllib.loads(cfg.SHARED.read_text())
assert data["themes"]["install"] == [pinned], data
"""
        )

    def test_valid_name_containing_dot_bak_dot_is_discovered(self):
        self.make_installed_theme(
            "sky.bak.blue",
            origin="https://github.com/example/omarchy-sky.bak.blue-theme.git",
        )
        self.make_installed_theme(
            ".sky.bak.blue.bak.20260101000000",
            origin="https://github.com/example/omarchy-sky.bak.blue-theme.git",
        )
        self.write_shared(
            "version = 1\n[themes]\n"
            'install = ["https://github.com/example/omarchy-sky.bak.blue-theme"]\n'
        )
        self.py(
            """
import configuration as cfg
entries = cfg.installed_themes()
matching = [item for item in entries if item["slug"] == "sky.bak.blue"]
assert len(matching) == 1, entries
entry = matching[0]
assert entry["supported"] is True, entry
assert entry["canonical"] == "https://github.com/example/omarchy-sky.bak.blue-theme", entry
assert all(not item["slug"].startswith(".") for item in entries), entries
config = cfg.config()
rows = cfg.inventory_rows(config, view="all")
row = next((item for item in rows if item.get("extra_id") == "sky.bak.blue"), None)
assert row is not None, rows
assert row["installed"] is True, row
assert row["desired"] == "install", row
assert row["supported"] is True and row["unsupported_reason"] == "", row
unmanaged_rows = cfg.inventory_rows({}, view="all")
unmanaged = next(
    (item for item in unmanaged_rows if item.get("extra_id") == "sky.bak.blue"), None
)
assert unmanaged is not None and unmanaged["installed"] is True, unmanaged_rows
ops = cfg.operations(config)
assert not [op for op in ops if op.get("slug") == "sky.bak.blue"], ops
assert not [op for op in ops if op.get("kind") in ("theme", "theme-collision")], ops
"""
        )

    def test_saving_one_theme_preserves_other_themes_effective_pin(self):
        pin = "c" * 40
        other = "https://github.com/example/omarchy-other-theme"
        other_pinned = other + "@" + pin
        aurora = "https://github.com/example/omarchy-aurora-theme"
        self.write_shared(f'version = 1\n[themes]\ninstall = ["{other_pinned}", "{other}"]\n')
        self.py(
            f"""
import tomllib
import configuration as cfg
other = {other!r}
other_pinned = {other_pinned!r}
aurora = {aurora!r}
cfg.remember_extra("themes", aurora, "install", "shared")
data = tomllib.loads(cfg.SHARED.read_text())
entries = data["themes"]["install"]
assert entries.index(other_pinned) < entries.index(other), entries
merged = cfg.config()
assert other in merged["themes"]["install"] and other_pinned not in merged["themes"]["install"], merged
"""
        )
        self.write_shared(f'version = 1\n[themes]\ninstall = ["{other}", "{other_pinned}"]\n')
        self.py(
            f"""
import tomllib
import configuration as cfg
other = {other!r}
other_pinned = {other_pinned!r}
aurora = {aurora!r}
cfg.remember_extra("themes", aurora, "install", "shared")
data = tomllib.loads(cfg.SHARED.read_text())
entries = data["themes"]["install"]
assert entries.index(other) < entries.index(other_pinned), entries
merged = cfg.config()
assert other_pinned in merged["themes"]["install"], merged
"""
        )


class TerminalCase(ExtrasRepoCase):
    """Commands that ask questions, answered through a real terminal."""

    with_git_clone_wrapper = False

    def terminal(self, *args, answers=(), check=True):
        """Type one line for each question and return the printed output."""
        master, slave = pty.openpty()
        try:
            os.write(master, "".join(f"{answer}\n" for answer in answers).encode())
            result = subprocess.run(
                [sys.executable, "-B", str(CLI), *args],
                cwd=self.base,
                env=self.env,
                stdin=slave,
                text=True,
                capture_output=True,
                timeout=60,
                check=False,
            )
        finally:
            os.close(slave)
            os.close(master)
        self.assertEqual(not result.returncode, check, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def saved(self, path="config.toml"):
        file = self.home / ".config/omasync" / path
        return tomllib.loads(file.read_text()) if file.exists() else {}


class InteractiveAdoptTests(TerminalCase):
    """Installed plugins and themes saved one at a time."""

    def setUp(self):
        super().setUp()
        self.write_shared("version = 1\n")
        self.write_profile("desk", "version = 1\n")
        for slug in ("aurora", "ember", "fjord", "glade"):
            self.make_installed_theme(slug, origin=f"https://github.com/example/{slug}.git")

    def themes(self, path="config.toml"):
        return self.saved(path).get("themes", {})

    def url(self, slug):
        return f"https://github.com/example/{slug}"

    def test_answers_by_number_name_skip_and_not_now(self):
        # Scopes are numbered in the order shown, here shared, desk, and local.
        out = self.terminal("themes", "adopt", answers=("1", "desk", "s", "n"))
        self.assertIn("Scope [1: shared, 2: desk, 3: local], [s]kip", out)
        self.assertEqual(self.themes(), {"install": [self.url("aurora")]})
        self.assertEqual(self.themes("profiles/desk.toml"), {"install": [self.url("ember")]})
        self.assertEqual(self.themes("local.toml"), {"skip": [self.url("fjord")]})
        self.assertIn(f"adopt: {self.url('aurora')} -> install (shared)", out)
        self.assertIn(f"adopt: {self.url('ember')} -> install (desk)", out)
        self.assertIn(f"skip: {self.url('fjord')} (local)", out)
        self.assertNotIn(f": {self.url('glade')}", out)
        # Not now leaves it unmanaged, so it is offered again.
        unmanaged = [row["extra_id"] for row in self.cli_json("themes", "unmanaged")]
        self.assertIn("glade", unmanaged)
        self.assertNotIn("aurora", unmanaged)

    def test_invalid_answers_ask_again(self):
        out = self.terminal("themes", "adopt", answers=("0", "4", "nowhere", "3", "n", "no", "not now"))
        self.assertEqual(out.count("Scope ["), 7)
        self.assertEqual(self.themes("local.toml"), {"install": [self.url("aurora")]})
        self.assertEqual(self.themes(), {})

    def test_declining_everything_or_quitting_saves_nothing(self):
        for answers in (("n", "n", "n", "n"), ("1", "desk", "q"), ("1", "")):
            with self.subTest(answers):
                out = self.terminal("themes", "adopt", answers=answers)
                self.assertIn("No changes saved.", out)
                self.assertEqual((self.themes(), self.themes("profiles/desk.toml")), ({}, {}))
                self.assertFalse((self.home / ".config/omasync/local.toml").exists())

    def test_a_chosen_scope_asks_yes_skip_or_not_now(self):
        out = self.terminal("themes", "adopt", "desk", answers=("y", "maybe", "skip", "no", "yes"))
        self.assertIn("[y]es save to desk, [s]kip (save to local skip)", out)
        self.assertEqual(
            self.themes("profiles/desk.toml"), {"install": [self.url("aurora"), self.url("glade")]}
        )
        self.assertEqual(self.themes("local.toml"), {"skip": [self.url("ember")]})

    def test_unsupported_plugins_are_noted_but_not_asked_about(self):
        self.make_installed_plugin("example.sample", origin="https://github.com/example/sample.git")
        self.make_installed_plugin("example.local", origin="/srv/sample/local.git")
        out = self.terminal("plugins", "adopt", answers=("shared",))
        self.assertEqual(out.count("Scope ["), 1)
        self.assertIn("Note: ", out)
        self.assertEqual(self.saved()["plugins"], {"install": [self.url("sample")]})


class ExtrasTextTests(TerminalCase):
    """What the plugin and theme commands print without --json."""

    def line(self, output, text):
        found = [line for line in output.splitlines() if text in line]
        self.assertEqual(len(found), 1, output)
        return found[0]

    def test_list_rows(self):
        theme = self.make_installed_theme("aurora", origin="https://github.com/example/aurora.git")
        pin = self.git(theme, "rev-parse", "HEAD")
        self.make_installed_theme("ember", origin="https://github.com/example/ember.git")
        self.make_installed_theme("local", origin="/srv/sample/local.git")
        self.make_installed_plugin(
            "example.linked",
            origin="https://github.com/example/linked.git",
            manifest={**VALID_PLUGIN_MANIFEST, "id": "example.linked", "name": "Linked Sample"},
            linked=True,
        )
        self.write_file(self.home / ".local/state/omarchy/current/theme.name", "aurora\n")
        self.write_shared(f"""
[themes]
install = ["https://github.com/example/aurora@{pin}", "https://github.com/example/fjord"]
[plugins]
skip = ["https://github.com/example/linked"]
""")
        themes = self.cli_call("themes", "list").stdout
        aurora = self.line(themes, "https://github.com/example/aurora")
        for part in ("theme", "Installed", "Keep installed (shared)", f"@{pin[:12]}", "active"):
            self.assertIn(part, aurora)
        self.assertIn("Unmanaged", self.line(themes, "https://github.com/example/ember"))
        self.assertIn("Absent", self.line(themes, "https://github.com/example/fjord"))
        self.assertIn("folder=local", self.line(themes, "(unsupported remote)"))
        plugins = self.cli_call("plugins", "list").stdout
        linked = self.line(plugins, "https://github.com/example/linked")
        for part in ("plugin", "Linked Sample", "Skip (shared)", "folder=example.linked"):
            self.assertIn(part, linked)
        self.assertTrue(linked.endswith(" linked"), linked)

    def test_install_adopt_and_keep_previews(self):
        pin = "0123456789abcdef" * 2 + "01234567"
        url = "https://github.com/example/omarchy-aurora-theme"
        out = self.cli_call("--dry-run", "themes", "install", f"{url}@{pin}").stdout
        self.assertEqual(
            out.splitlines(),
            [f"Preview theme-install: {url}@{pin}", f"  {url}", f"  Pin: {pin}", "  Folder: aurora"],
        )
        out = self.cli_call(
            "--dry-run", "plugins", "install", "https://github.com/example/sample"
        ).stdout
        self.assertEqual(
            out.splitlines(),
            [
                "Preview plugin-install: https://github.com/example/sample",
                "  https://github.com/example/sample",
            ],
        )
        self.assertEqual(
            self.cli_call("--dry-run", "themes", "adopt").stdout.splitlines(),
            ["Preview theme-adopt:", "  No adoptable items."],
        )
        self.make_installed_theme("aurora", origin=url)
        self.make_installed_theme("local", origin="/srv/sample/local.git")
        out = self.cli_call("--dry-run", "themes", "adopt", "shared").stdout.splitlines()
        self.assertEqual(out[:2], ["Preview theme-adopt for shared:", f"  aurora  {url}"])
        self.assertTrue(out[2].startswith("Note: "), out)
        out = self.cli_call("--dry-run", "themes", "keep", "aurora", "local").stdout
        self.assertEqual(out.splitlines(), [f"Preview theme-keep: {url}", "  Scope: local"])
        out = self.cli_call("--dry-run", "themes", "install", url).stdout
        self.assertIn("already installed as aurora", out)
        self.assertFalse((self.home / ".config/omasync").exists())

    def test_results_name_the_saved_url(self):
        url = "https://github.com/example/aurora"
        self.make_installed_theme("aurora", origin=f"{url}.git")
        self.write_shared("version = 1\n")
        for action in ("keep", "skip", "forget"):
            with self.subTest(action):
                out = self.cli_call("--yes", "themes", action, "aurora").stdout.strip()
                expected = "install" if action == "keep" else action
                self.assertEqual(out, f"{expected}: {url} (shared)")
        out = self.cli_call("--yes", "themes", "adopt", "shared").stdout.strip()
        self.assertEqual(out, f"adopt: {url} -> install (shared)")


class ThemeInstallTargetTests(ExtrasRepoCase):
    """The address, pin, and folder name forms that themes install accepts."""

    with_git_clone_wrapper = False

    def preview(self, target, **kw):
        return self.cli_json("--dry-run", "themes", "install", target, **kw)

    def test_url_pin_and_folder_forms(self):
        url = "https://github.com/example/omarchy-aurora-theme"
        saved, other = "a" * 40, "b" * 40
        self.write_shared(f'[themes]\ninstall = ["{url}@{saved}"]\n')
        for target, pin in (
            (url, saved),
            (f"{url}.git", saved),
            (f"theme:{url}", saved),
            ("aurora", saved),
            (f"{url}@{other}", other),
        ):
            with self.subTest(target):
                found = self.preview(target)
                self.assertEqual((found["url"], found["slug"]), (url, "aurora"))
                self.assertEqual(found["pin"], pin)
        found = self.preview("https://github.com/example/omarchy-ember-theme")
        self.assertEqual((found["slug"], found["pin"]), ("ember", ""))
        failure = self.preview("ember", check=False)["failure"]
        self.assertIn("No installed or configured theme matches ember.", failure)

    def test_two_saved_themes_with_one_folder_name_need_a_url(self):
        one = "https://github.com/example/omarchy-aurora-theme"
        two = "https://github.com/sample/aurora"
        self.write_shared(f'[themes]\ninstall = ["{one}"]\nskip = ["{two}"]\n')
        failure = self.preview("aurora", check=False)["failure"]
        self.assertIn("Multiple configured themes use folder name aurora; install by GitHub", failure)
        for url in (one, two):
            self.assertEqual(self.preview(url)["url"], url)
        failure = self.cli_json("--dry-run", "themes", "keep", "aurora", check=False)["failure"]
        self.assertIn("use by GitHub HTTPS URL instead", failure)


class LauncherIconStagingTests(TerminalCase):
    """New shared launcher images can join the next checkpoint right away."""

    ICON = ".config/omasync/icons/docs.png"
    URL = "https://docs.example/"

    def setUp(self):
        super().setUp()
        self.write_shared("version = 1\n")
        self.write_exec(
            "omarchy",
            """case "$1" in
region) echo global ;;
commands) echo '{"commands":[]}' ;;
webapp)
  apps="$HOME/.local/share/applications"; mkdir -p "$apps"
  printf '[Desktop Entry]\\nType=Application\\nName=%s\\nExec=omarchy-launch-webapp %s\\nIcon=docs\\n' \\
    "$3" "$4" > "$apps/$3.desktop" ;;
esac
""",
        )
        self.picture = self.write_bytes(self.home / "Pictures/sample.png", PNG_1X1)
        self.repo = self.home / ".dotfiles"
        self.cmd("git", "init", "-q", "--bare", "-b", "main", self.repo)

    def staged(self):
        out = self.cmd("git", "--git-dir", self.repo, "--work-tree", self.home, "ls-files").stdout
        return out.splitlines()

    def create(self, *answers):
        answers = ("web", "Docs", self.URL, self.picture, "", "y", "y", *answers)
        return self.terminal("apps", "create", answers=answers)

    def test_created_launcher_offers_its_image(self):
        out = self.create("n")
        self.assertIn(f"Stage {self.ICON} for your next checkpoint?", out)
        self.assertEqual((self.home / self.ICON).read_bytes(), PNG_1X1)
        self.assertEqual(self.saved()["launchers"]["web"][0]["icon"], "docs.png")
        self.assertEqual(self.staged(), [])  # Declining keeps the launcher and stages nothing.

    def test_local_launcher_and_missing_repository_do_not_ask(self):
        answers = ("web", "Docs", self.URL, self.picture, "local", "y", "y")
        self.assertNotIn("Stage ", self.terminal("apps", "create", answers=answers))
        self.assertEqual(self.staged(), [])
        (self.home / ".local/share/applications/Docs.desktop").unlink()
        (self.home / ".config/omasync/local.toml").unlink()
        self.repo.rename(self.base / "moved.git")
        self.assertNotIn("Stage ", self.create())

    def test_adopted_launcher_offers_its_image(self):
        self.write_file(
            self.home / ".local/share/applications/Docs.desktop",
            "[Desktop Entry]\nType=Application\nName=Docs\n"
            f"Exec=omarchy-launch-webapp {self.URL}\nIcon=docs\n",
        )
        self.write_bytes(self.home / ".local/share/icons/hicolor/256x256/apps/docs.png", PNG_1X1)
        command = ("apps", "remember", "launcher:Docs", "install", "shared")
        self.assertIn(f"Stage {self.ICON}", self.terminal(*command, answers=("n",)))
        self.assertEqual(self.staged(), [])
        self.assertEqual(self.saved()["launchers"]["web"][0]["icon"], "docs.png")
        # An image that is already tracked needs no question.
        config = self.home / ".config/omasync/config.toml"
        config.write_text("version = 1\n")
        self.cmd(
            "git", "--git-dir", self.repo, "--work-tree", self.home, "add", "--", self.home / self.ICON
        )
        self.assertNotIn("Stage ", self.terminal(*command))
        self.assertEqual(self.saved()["launchers"]["web"][0]["icon"], "docs.png")

    def test_scripts_are_told_which_image_to_add(self):
        result = self.cli_json(
            "--yes", "apps", "create", "web", "Docs", self.URL, str(self.picture), "shared"
        )
        self.assertEqual(result["track_icon"], self.ICON)
        self.assertEqual(self.staged(), [])


if __name__ == "__main__":
    unittest.main()

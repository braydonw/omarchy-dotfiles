"""Tests for AppGroups.js executed via Node."""

import json
import pathlib
import shutil
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
APP_GROUPS_JS = ROOT / "AppGroups.js"

TRANSLATIONS = {
    "category.desktop": "Desktop",
    "category.web": "Web Apps",
    "category.web.builtin": "Built-In",
    "category.web.custom": "Custom",
    "category.browser": "Browsers",
    "category.service": "Services",
    "category.editor": "Editors",
    "category.terminal": "Terminals",
    "category.ai": "AI",
    "category.ai.desktop": "Desktop",
    "category.ai.cli": "CLI",
    "category.dictation": "Dictation",
    "category.development": "Development",
    "category.cli": "CLI",
    "category.tui": "TUI",
    "category.gaming": "Gaming",
    "category.system": "System",
    "category.system.core": "Core",
    "category.system.fonts": "Fonts",
    "category.system.libraries": "Libraries",
    "category.system.launchers": "Launchers",
    "category.other": "Other",
    "app.native": "Desktop",
    "app.web": "Web app",
    "app.tui": "Terminal",
    "app.cli": "CLI",
    "app.system": "System",
    "keep": "Keep installed",
    "exclude": "Keep removed",
    "configured": "Managed",
    "custom": "Custom launcher",
    "defaults": "Omarchy",
    "bundled": "Omarchy default",
    "installed": "Installed",
    "absent": "Not installed",
}


def run_js(script: str, payload: dict) -> dict:
    source = APP_GROUPS_JS.read_text(encoding="utf-8")
    source = source.replace(".pragma library", "", 1)
    harness = f"""
{source}
const input = {json.dumps(payload)};
const dict = {json.dumps(TRANSLATIONS)};
const t = (k) => Object.prototype.hasOwnProperty.call(dict, k) ? dict[k] : k;
const output = (() => {{
{script}
}})();
process.stdout.write(JSON.stringify(output));
"""
    proc = subprocess.run(
        ["node", "-e", harness],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(proc.stdout)


def make_entries() -> list[dict]:
    return [
        {
            "name": "neovim",
            "display_name": "Neovim",
            "category_path": ["editor"],
            "app_type": "tui",
            "installed": True,
            "desired": "install",
            "preference_scope": "shared",
        },
        {
            "name": "firefox",
            "display_name": "Firefox",
            "category_path": ["browser"],
            "app_type": "native",
            "installed": True,
            "default": True,
        },
        {
            "name": "launcher:my-mail",
            "display_name": "My Mail",
            "category_path": ["web", "custom"],
            "app_type": "web",
            "installed": True,
            "custom": True,
            "desired": "install",
            "search_aliases": ["email", "inbox"],
        },
        {
            "name": "omarchy-docs",
            "display_name": "Omarchy Docs",
            "category_path": ["web", "builtin"],
            "app_type": "web",
            "installed": False,
            "default": True,
        },
        {
            "name": "claude-desktop",
            "display_name": "Claude Desktop",
            "category_path": ["ai", "desktop"],
            "app_type": "native",
            "installed": True,
            "desired": "install",
        },
        {
            "name": "codex-cli",
            "display_name": "Codex CLI",
            "category_path": ["ai", "cli"],
            "app_type": "cli",
            "installed": False,
            "desired": "install",
        },
        {
            "name": "systemd-core",
            "display_name": "Core Service",
            "category_path": ["system", "core"],
            "app_type": "system",
            "installed": True,
        },
        {
            "name": "jetbrains-mono",
            "display_name": "JetBrains Mono",
            "category_path": ["system", "fonts"],
            "app_type": "system",
            "installed": True,
        },
        {
            "name": "libfoo",
            "display_name": "libfoo",
            "category_path": ["system", "libraries"],
            "app_type": "system",
            "installed": True,
        },
        {
            "name": "app-launcher",
            "display_name": "App Launcher",
            "category_path": ["system", "launchers"],
            "app_type": "system",
            "installed": False,
        },
        {
            "name": "zeta-svc",
            "display_name": "Zeta Service",
            "category_path": ["service"],
            "app_type": "system",
            "installed": True,
            "desired": "remove",
        },
        {
            "name": "mystery-pkg",
            "category_path": [],
            "installed": False,
        },
        {
            "name": "custom-group-app",
            "display_name": "Custom Group App",
            "category_path": ["zzz_extra"],
            "installed": True,
        },
        {
            "name": "alpha-group-app",
            "display_name": "Alpha Group App",
            "category_path": ["aaa_extra"],
            "installed": False,
        },
    ]


@unittest.skipUnless(shutil.which("node"), "Node is needed to run the QML JavaScript helper")
class TestAppGroups(unittest.TestCase):
    def test_top_level_ordering_hides_empty_and_aggregates_counts(self):
        rows = run_js(
            "return buildRows(input.entries, [], '', t);",
            {"entries": make_entries()},
        )
        ids = [r["id"] for r in rows]
        self.assertEqual(
            ids,
            [
                "web",
                "browser",
                "service",
                "editor",
                "ai",
                "system",
                "other",
                "aaa_extra",
                "zzz_extra",
            ],
        )
        by_id = {r["id"]: r for r in rows}
        self.assertTrue(all(r["folder"] for r in rows))
        self.assertEqual(by_id["web"]["count"], 2)
        self.assertEqual(by_id["web"]["managedCount"], 1)
        self.assertEqual(by_id["web"]["installedCount"], 1)
        self.assertEqual(by_id["web"]["name"], "web")
        self.assertEqual(by_id["web"]["labelKey"], "category.web")
        self.assertEqual(by_id["ai"]["count"], 2)
        self.assertEqual(by_id["ai"]["managedCount"], 2)
        self.assertEqual(by_id["ai"]["installedCount"], 1)
        self.assertEqual(by_id["system"]["count"], 4)
        self.assertEqual(by_id["system"]["managedCount"], 0)
        self.assertEqual(by_id["system"]["installedCount"], 3)
        self.assertEqual(by_id["other"]["count"], 1)

    def test_two_level_subfolders_and_ordering(self):
        entries = make_entries()
        ai_rows = run_js(
            "return buildRows(input.entries, ['ai'], '', t);",
            {"entries": entries},
        )
        self.assertEqual([r["id"] for r in ai_rows], ["desktop", "cli"])
        self.assertEqual(ai_rows[0]["path"], ["ai", "desktop"])
        self.assertEqual(ai_rows[0]["name"], "ai/desktop")
        self.assertEqual(ai_rows[0]["labelKey"], "category.ai.desktop")

        sys_rows = run_js(
            "return buildRows(input.entries, ['system'], '', t);",
            {"entries": entries},
        )
        self.assertEqual([r["id"] for r in sys_rows], ["core", "fonts", "libraries", "launchers"])

        sys_fonts = run_js(
            "return buildRows(input.entries, ['system', 'fonts'], '', t);",
            {"entries": entries},
        )
        self.assertEqual([r["name"] for r in sys_fonts], ["jetbrains-mono"])

    def test_web_never_bypasses_subfolders_for_single_child(self):
        only_builtin = [
            {
                "name": "omarchy-docs",
                "display_name": "Omarchy Docs",
                "category_path": ["web", "builtin"],
                "installed": True,
            }
        ]
        only_custom = [
            {
                "name": "launcher:my-app",
                "display_name": "My App",
                "category_path": ["web", "custom"],
                "installed": True,
                "custom": True,
            }
        ]
        builtin_rows = run_js(
            "return buildRows(input.entries, ['web'], '', t);",
            {"entries": only_builtin},
        )
        self.assertEqual(len(builtin_rows), 1)
        self.assertTrue(builtin_rows[0]["folder"])
        self.assertEqual(builtin_rows[0]["path"], ["web", "builtin"])

        custom_rows = run_js(
            "return buildRows(input.entries, ['web'], '', t);",
            {"entries": only_custom},
        )
        self.assertEqual(len(custom_rows), 1)
        self.assertTrue(custom_rows[0]["folder"])
        self.assertEqual(custom_rows[0]["path"], ["web", "custom"])

    def test_global_search_matches_fields_deduplicates_and_sorts(self):
        entries = make_entries() + [
            {
                "name": "launcher:my-mail",
                "display_name": "My Mail Duplicate",
                "category_path": ["other"],
                "installed": True,
                "search_aliases": ["inbox"],
            }
        ]
        by_alias = run_js(
            "return buildRows(input.entries, ['system'], 'inbox', t);",
            {"entries": entries},
        )
        self.assertEqual([r["name"] for r in by_alias], ["launcher:my-mail"])
        self.assertEqual(by_alias[0]["display_name"], "My Mail")

        by_display = run_js(
            "return buildRows(input.entries, [], 'my mail', t);",
            {"entries": entries},
        )
        self.assertEqual([r["name"] for r in by_display], ["launcher:my-mail"])

        by_canonical = run_js(
            "return buildRows(input.entries, [], 'codex-cli', t);",
            {"entries": entries},
        )
        self.assertEqual([r["name"] for r in by_canonical], ["codex-cli"])

        by_cat_label = run_js(
            "return buildRows(input.entries, [], 'web apps / custom', t);",
            {"entries": entries},
        )
        self.assertEqual([r["name"] for r in by_cat_label], ["launcher:my-mail"])

        by_managed = run_js(
            "return buildRows(input.entries, [], 'managed', t);",
            {"entries": entries},
        )
        self.assertEqual(
            [r["name"] for r in by_managed],
            ["claude-desktop", "codex-cli", "launcher:my-mail", "neovim", "zeta-svc"],
        )

        by_custom = run_js(
            "return buildRows(input.entries, [], 'custom launcher', t);",
            {"entries": entries},
        )
        self.assertEqual([r["name"] for r in by_custom], ["launcher:my-mail"])

        by_absent = run_js(
            "return buildRows(input.entries, [], 'not installed', t);",
            {"entries": entries},
        )
        self.assertEqual(
            [r["name"] for r in by_absent],
            ["alpha-group-app", "app-launcher", "codex-cli", "mystery-pkg", "omarchy-docs"],
        )

    def test_search_installed_excludes_absent(self):
        entries = make_entries()
        by_installed = run_js(
            "return buildRows(input.entries, [], 'installed', t);",
            {"entries": entries},
        )
        self.assertTrue(by_installed)
        self.assertTrue(all(r["installed"] for r in by_installed))
        self.assertEqual(len(by_installed), sum(1 for r in entries if r["installed"]))

        for absent_query in ("not installed", "absent", "not", "missing"):
            with self.subTest(query=absent_query):
                res = run_js(
                    "return buildRows(input.entries, [], input.q, t);",
                    {"entries": entries, "q": absent_query},
                )
                self.assertEqual(
                    [r["name"] for r in res],
                    ["alpha-group-app", "app-launcher", "codex-cli", "mystery-pkg", "omarchy-docs"],
                )

    def test_valid_path_climbs_when_folders_empty(self):
        entries = make_entries()
        self.assertEqual(
            run_js("return validPath(input.entries, ['web', 'custom']);", {"entries": entries}),
            ["web", "custom"],
        )
        self.assertEqual(
            run_js("return validPath(input.entries, ['web', 'missing']);", {"entries": entries}),
            ["web"],
        )
        self.assertEqual(
            run_js("return validPath(input.entries, ['gaming', 'emulators']);", {"entries": entries}),
            [],
        )
        self.assertEqual(
            run_js("return validPath(input.entries, ['missing']);", {"entries": entries}),
            [],
        )

    def test_is_drifted(self):
        res = run_js(
            """
            return {
              none: isDrifted(null),
              syncedInstalled: isDrifted({desired: 'install', installed: true}),
              syncedRemoved: isDrifted({desired: 'remove', installed: false}),
              unmanaged: isDrifted({installed: true}),
              changed: isDrifted({change: 'modified', installed: true}),
              missingDesired: isDrifted({desired: 'install', installed: false}),
              presentExcluded: isDrifted({desired: 'remove', installed: true})
            };
            """,
            {},
        )
        self.assertFalse(res["none"])
        self.assertFalse(res["syncedInstalled"])
        self.assertFalse(res["syncedRemoved"])
        self.assertFalse(res["unmanaged"])
        self.assertTrue(res["changed"])
        self.assertTrue(res["missingDesired"])
        self.assertTrue(res["presentExcluded"])

    def test_labels_and_row_keys(self):
        res = run_js(
            """
            return {
              webCustom: categoryPathLabel(['web', 'custom'], t),
              service: categoryPathLabel(['service'], t),
              empty: categoryPathLabel([], t),
              fallback: categoryLabel(['unknown_cat'], t),
              crumb1: breadcrumbText(['service'], 'Custom', t),
              crumb2: breadcrumbText(['ai', 'desktop'], 'All', t),
              crumbEmpty: breadcrumbText([], 'All', t),
              entryStrip: entryLabel({name: 'launcher:demo'}),
              entryDisplay: entryLabel({name: 'launcher:demo', display_name: 'Demo App'}),
              folderKey: rowKey({folder: true, path: ['ai', 'cli']}),
              appKey: rowKey({name: 'neovim'}),
              nullKey: rowKey(null)
            };
            """,
            {},
        )
        self.assertEqual(res["webCustom"], "Web Apps / Custom")
        self.assertEqual(res["service"], "Services")
        self.assertEqual(res["empty"], "")
        self.assertEqual(res["fallback"], "unknown_cat")
        self.assertEqual(res["crumb1"], "Custom / Services")
        self.assertEqual(res["crumb2"], "All / AI / Desktop")
        self.assertEqual(res["crumbEmpty"], "All")
        self.assertEqual(res["entryStrip"], "demo")
        self.assertEqual(res["entryDisplay"], "Demo App")
        self.assertEqual(res["folderKey"], "folder:ai/cli")
        self.assertEqual(res["appKey"], "app:neovim")
        self.assertEqual(res["nullKey"], "")

    def test_qt_sequence_like_arrays_are_supported(self):
        res = run_js(
            """
            const qtSeq = (...items) => {
              const obj = { length: items.length };
              items.forEach((v, i) => { obj[i] = v; });
              return obj;
            };
            const entries = qtSeq(
              {
                name: 'nordvpn-bin',
                display_name: 'NordVPN',
                category_path: qtSeq('service'),
                search_aliases: qtSeq('nordvpn'),
                installed: true,
                desired: 'install',
              },
              {
                name: 'launcher:Docs',
                display_name: 'Docs',
                category_path: qtSeq('web', 'custom'),
                search_aliases: qtSeq('docs'),
                installed: true,
                custom: true,
              }
            );
            const top = buildRows(entries, qtSeq(), '', t);
            const webSub = buildRows(entries, qtSeq('web'), '', t);
            const search = buildRows(entries, qtSeq('service'), 'nordvpn', t);
            return {
              isArrayFalse: Array.isArray(qtSeq('service')),
              top: top.map(r => [r.id, r.labelKey, r.count, r.managedCount]),
              webSub: webSub.map(r => [r.id, r.labelKey, r.count]),
              search: search.map(r => r.name),
              label: categoryLabel(qtSeq('web', 'custom'), t),
              pathLabel: categoryPathLabel(qtSeq('web', 'custom'), t),
              crumb: breadcrumbText(qtSeq('web', 'custom'), 'Custom', t),
              key: rowKey({ folder: true, path: qtSeq('web', 'custom') }),
              valid: validPath(entries, qtSeq('web', 'custom')),
            };
            """,
            {},
        )
        self.assertFalse(res["isArrayFalse"])
        self.assertEqual(
            res["top"],
            [["web", "category.web", 1, 0], ["service", "category.service", 1, 1]],
        )
        self.assertEqual(res["webSub"], [["custom", "category.web.custom", 1]])
        self.assertEqual(res["search"], ["nordvpn-bin"])
        self.assertEqual(res["label"], "Custom")
        self.assertEqual(res["pathLabel"], "Web Apps / Custom")
        self.assertEqual(res["crumb"], "Custom / Web Apps / Custom")
        self.assertEqual(res["key"], "folder:web/custom")
        self.assertEqual(res["valid"], ["web", "custom"])


if __name__ == "__main__":
    unittest.main()

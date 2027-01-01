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
    "category.launchers": "Launchers",
    "category.launchers.system": "System",
    "category.launchers.tui": "TUI",
    "category.launchers.web": "Web",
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
    "category.system.appearance": "Appearance",
    "category.system.libraries": "Libraries",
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
    "defaults": "Defaults",
    "bundled": "Omarchy default",
    "installed": "Installed",
    "absent": "Not installed",
    "unmanaged": "Unmanaged",
    "skip": "Skip install",
    "skipShort": "Skip",
    "app.plugin": "Plugin",
    "app.theme": "Theme",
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
            "category_path": ["launchers", "web"],
            "app_type": "web",
            "installed": True,
            "custom": True,
            "desired": "install",
            "search_aliases": ["email", "inbox"],
        },
        {
            "name": "omarchy-docs",
            "display_name": "Omarchy Docs",
            "category_path": ["launchers", "web"],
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
            "category_path": ["system", "appearance"],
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
            "name": "launcher:foot",
            "display_name": "Foot",
            "category_path": ["launchers", "system"],
            "app_type": "native",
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
                "launchers",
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
        self.assertEqual(by_id["launchers"]["count"], 3)
        self.assertEqual(by_id["launchers"]["managedCount"], 1)
        self.assertEqual(by_id["launchers"]["installedCount"], 1)
        self.assertEqual(by_id["launchers"]["name"], "launchers")
        self.assertEqual(by_id["launchers"]["labelKey"], "category.launchers")
        self.assertEqual(by_id["ai"]["count"], 2)
        self.assertEqual(by_id["ai"]["managedCount"], 2)
        self.assertEqual(by_id["ai"]["installedCount"], 1)
        self.assertEqual(by_id["system"]["count"], 3)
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
        self.assertEqual([r["id"] for r in sys_rows], ["core", "appearance", "libraries"])

        sys_appearance = run_js(
            "return buildRows(input.entries, ['system', 'appearance'], '', t);",
            {"entries": entries},
        )
        self.assertEqual([r["name"] for r in sys_appearance], ["jetbrains-mono"])

    def test_launchers_group_by_kind_across_origins(self):
        entries = make_entries()
        script = "return buildRows(input.entries, ['launchers'], '', t);"
        web = run_js(script, {"entries": entries})
        self.assertEqual([(r["id"], r["count"]) for r in web], [("web", 2), ("system", 1)])
        entries.append({"name": "launcher:Monitor", "category_path": ["launchers", "tui"]})
        folders = run_js(script, {"entries": entries})
        self.assertEqual([r["id"] for r in folders], ["web", "tui", "system"])
        system = run_js(
            "return buildRows(input.entries, ['launchers', 'system'], '', t);",
            {"entries": entries},
        )
        self.assertEqual([r["name"] for r in system], ["launcher:foot"])
        rows = run_js(
            "return buildRows(input.entries, ['launchers', 'web'], '', t);",
            {"entries": entries},
        )
        self.assertEqual([r["name"] for r in rows], ["launcher:my-mail", "omarchy-docs"])
        self.assertTrue(all(not r.get("folder") for r in rows))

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
            "return buildRows(input.entries, [], 'launchers / web', t);",
            {"entries": entries},
        )
        self.assertEqual([r["name"] for r in by_cat_label], ["launcher:my-mail", "omarchy-docs"])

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
            ["alpha-group-app", "codex-cli", "launcher:foot", "mystery-pkg", "omarchy-docs"],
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
                    ["alpha-group-app", "codex-cli", "launcher:foot", "mystery-pkg", "omarchy-docs"],
                )

    def test_valid_path_climbs_when_folders_empty(self):
        entries = make_entries()
        self.assertEqual(
            run_js("return validPath(input.entries, ['launchers', 'web']);", {"entries": entries}),
            ["launchers", "web"],
        )
        self.assertEqual(
            run_js("return validPath(input.entries, ['launchers', 'missing']);", {"entries": entries}),
            ["launchers"],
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
              webCustom: categoryPathLabel(['launchers', 'web'], t),
              service: categoryPathLabel(['service'], t),
              empty: categoryPathLabel([], t),
              fallback: categoryLabel(['unknown_cat'], t),
              crumb1: breadcrumbText(['service'], 'Custom', t),
              crumb2: breadcrumbText(['ai', 'desktop'], 'All', t),
              crumbEmpty: breadcrumbText([], 'All', t),
              crumbSkip: breadcrumbText(['launchers', 'web'], 'Launchers', t, 1),
              crumbAllRoot: breadcrumbText(['launchers'], 'All', t, 0),
              entryStrip: entryLabel({name: 'launcher:demo'}),
              entryDisplay: entryLabel({name: 'launcher:demo', display_name: 'Demo App'}),
              folderKey: rowKey({folder: true, path: ['ai', 'cli']}),
              appKey: rowKey({name: 'neovim'}),
              nullKey: rowKey(null)
            };
            """,
            {},
        )
        self.assertEqual(res["webCustom"], "Launchers / Web")
        self.assertEqual(res["service"], "Services")
        self.assertEqual(res["empty"], "")
        self.assertEqual(res["fallback"], "unknown_cat")
        self.assertEqual(res["crumb1"], "Custom / Services")
        self.assertEqual(res["crumb2"], "All / AI / Desktop")
        self.assertEqual(res["crumbEmpty"], "All")
        self.assertEqual(res["crumbSkip"], "Launchers / Web")
        self.assertEqual(res["crumbAllRoot"], "All / Launchers")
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
                category_path: qtSeq('launchers', 'web'),
                search_aliases: qtSeq('docs'),
                installed: true,
                custom: true,
              }
            );
            const top = buildRows(entries, qtSeq(), '', t);
            const webSub = buildRows(entries, qtSeq('launchers'), '', t);
            const search = buildRows(entries, qtSeq('service'), 'nordvpn', t);
            return {
              isArrayFalse: Array.isArray(qtSeq('service')),
              top: top.map(r => [r.id, r.labelKey, r.count, r.managedCount]),
              webSub: webSub.map(r => [r.id, r.labelKey, r.count]),
              search: search.map(r => r.name),
              label: categoryLabel(qtSeq('launchers', 'web'), t),
              pathLabel: categoryPathLabel(qtSeq('launchers', 'web'), t),
              crumb: breadcrumbText(qtSeq('launchers', 'web'), 'Custom', t),
              key: rowKey({ folder: true, path: qtSeq('launchers', 'web') }),
              valid: validPath(entries, qtSeq('launchers', 'web')),
            };
            """,
            {},
        )
        self.assertFalse(res["isArrayFalse"])
        self.assertEqual(
            res["top"],
            [["launchers", "category.launchers", 1, 0], ["service", "category.service", 1, 1]],
        )
        self.assertEqual(res["webSub"], [["web", "category.launchers.web", 1]])
        self.assertEqual(res["search"], ["nordvpn-bin"])
        self.assertEqual(res["label"], "Web")
        self.assertEqual(res["pathLabel"], "Launchers / Web")
        self.assertEqual(res["crumb"], "Custom / Launchers / Web")
        self.assertEqual(res["key"], "folder:launchers/web")
        self.assertEqual(res["valid"], ["launchers", "web"])

    def test_extra_top_order_places_plugins_and_themes_before_system_and_other(self):
        order = run_js("return TOP_ORDER;", {})
        self.assertEqual(order[-5:], ["gaming", "plugins", "themes", "system", "other"])
        self.assertLess(order.index("gaming"), order.index("plugins"))
        self.assertLess(order.index("plugins"), order.index("themes"))
        self.assertLess(order.index("themes"), order.index("system"))
        self.assertLess(order.index("system"), order.index("other"))

    def test_is_drifted_for_unmanaged_pin_drift_and_skip(self):
        res = run_js(
            """
            return {
              unmanaged: isDrifted({unmanaged: true, installed: true}),
              pinDrift: isDrifted({change: 'Installed plugin is ahead of pinned commit', installed: true}),
              absentInstall: isDrifted({desired: 'install', installed: false}),
              skippedInstalled: isDrifted({desired: 'skip', installed: true}),
              skippedAbsent: isDrifted({desired: 'skip', installed: false}),
              skippedDrift: isDrifted({desired: 'skip', installed: false, change: 'ahead'})
            };
            """,
            {},
        )
        self.assertTrue(res["unmanaged"])
        self.assertTrue(res["pinDrift"])
        self.assertTrue(res["absentInstall"])
        self.assertFalse(res["skippedInstalled"])
        self.assertFalse(res["skippedAbsent"])
        self.assertTrue(res["skippedDrift"])

    def test_matches_query_extra_fields(self):
        entries = [
            {
                "name": "plugin:https://github.com/example/sample",
                "display_name": "Sample Plugin",
                "category_path": ["plugins"],
                "app_type": "plugin",
                "installed": True,
                "unmanaged": True,
                "supported": True,
                "url": "https://github.com/example/sample",
                "extra_id": "only-extra-id",
                "expected_slug": "only-expected-slug",
                "pin": "a" * 40,
                "search_aliases": [],
            },
            {
                "name": "theme:https://github.com/example/omarchy-aurora-theme",
                "display_name": "Aurora",
                "category_path": ["themes"],
                "app_type": "theme",
                "installed": False,
                "desired": "skip",
                "supported": True,
                "url": "https://github.com/example/omarchy-aurora-theme",
                "extra_id": "",
                "expected_slug": "aurora",
                "pin": "",
                "search_aliases": [],
            },
        ]
        fields = {
            "url": "github.com/example/sample",
            "extra_id": "only-extra-id",
            "expected_slug": "only-expected-slug",
            "pin": "a" * 40,
            "unmanaged": "unmanaged",
            "skip": "skip install",
            "skipShort": "skip",
        }
        for field, query in fields.items():
            with self.subTest(field=field, query=query):
                rows = run_js(
                    "return buildRows(input.entries, [], input.q, t);",
                    {"entries": entries, "q": query},
                )
                names = [r["name"] for r in rows]
                if field in ("url", "extra_id", "expected_slug", "pin"):
                    self.assertIn("plugin:https://github.com/example/sample", names)
                elif field == "unmanaged":
                    self.assertEqual(names, ["plugin:https://github.com/example/sample"])
                else:
                    self.assertIn("theme:https://github.com/example/omarchy-aurora-theme", names)
        skip_rows = run_js(
            "return buildRows(input.entries, [], 'skip install', t);",
            {"entries": entries},
        )
        self.assertEqual(
            [r["name"] for r in skip_rows],
            ["theme:https://github.com/example/omarchy-aurora-theme"],
        )
        skip_short_rows = run_js(
            "return buildRows(input.entries, [], 'skip', t);",
            {"entries": entries},
        )
        self.assertEqual(
            [r["name"] for r in skip_short_rows],
            ["theme:https://github.com/example/omarchy-aurora-theme"],
        )

    def test_extra_folder_counts_managed_skip_and_unmanaged(self):
        entries = [
            {
                "name": "plugin:https://github.com/example/one",
                "display_name": "One",
                "category_path": ["plugins"],
                "app_type": "plugin",
                "installed": True,
                "desired": "install",
            },
            {
                "name": "plugin:https://github.com/example/two",
                "display_name": "Two",
                "category_path": ["plugins"],
                "app_type": "plugin",
                "installed": False,
                "desired": "skip",
            },
            {
                "name": "plugin:unsupported:three",
                "display_name": "Three",
                "category_path": ["plugins"],
                "app_type": "plugin",
                "installed": True,
                "unmanaged": True,
            },
            {
                "name": "theme:https://github.com/example/omarchy-aurora-theme",
                "display_name": "Aurora",
                "category_path": ["themes"],
                "app_type": "theme",
                "installed": True,
                "desired": "skip",
            },
            {
                "name": "theme:unsupported:forest",
                "display_name": "Forest",
                "category_path": ["themes"],
                "app_type": "theme",
                "installed": True,
                "unmanaged": True,
            },
            {
                "name": "steam",
                "display_name": "Steam",
                "category_path": ["gaming"],
                "installed": True,
            },
            {
                "name": "systemd",
                "display_name": "Systemd",
                "category_path": ["system", "core"],
                "installed": True,
            },
        ]
        rows = run_js(
            "return buildRows(input.entries, [], '', t);",
            {"entries": entries},
        )
        self.assertEqual([r["id"] for r in rows], ["gaming", "plugins", "themes", "system"])
        by_id = {r["id"]: r for r in rows}
        self.assertEqual(by_id["plugins"]["count"], 3)
        self.assertEqual(by_id["plugins"]["managedCount"], 2)
        self.assertEqual(by_id["plugins"]["installedCount"], 2)
        self.assertEqual(by_id["themes"]["count"], 2)
        self.assertEqual(by_id["themes"]["managedCount"], 1)
        self.assertEqual(by_id["themes"]["installedCount"], 2)
        self.assertEqual(by_id["plugins"]["labelKey"], "category.plugins")
        self.assertEqual(by_id["themes"]["labelKey"], "category.themes")

        dedup = entries + [
            {
                "name": "plugin:https://github.com/example/one",
                "display_name": "Duplicate One",
                "category_path": ["plugins"],
                "app_type": "plugin",
                "installed": True,
                "unmanaged": True,
            }
        ]
        search_rows = run_js(
            "return buildRows(input.entries, [], 'github.com/example/one', t);",
            {"entries": dedup},
        )
        self.assertEqual(len(search_rows), 1)
        self.assertEqual(search_rows[0]["name"], "plugin:https://github.com/example/one")
        self.assertEqual(search_rows[0]["display_name"], "One")

    def test_valid_path_minimum_clamps_to_active_extras_root(self):
        entries = [
            {"name": "launcher:my-mail", "category_path": ["launchers", "web"]},
            {"name": "plugin:https://github.com/example/sample", "category_path": ["plugins"]},
        ]
        res = run_js(
            """
            return {
              web: validPath(input.entries, ['launchers', 'web'], ['launchers']),
              missing: validPath(input.entries, ['launchers', 'missing'], ['launchers']),
              outside: validPath(input.entries, ['launchers', 'web'], ['plugins']),
              plugins: validPath(input.entries, ['plugins'], ['plugins']),
              emptyRoot: validPath(input.entries, ['themes', 'aurora'], ['themes']),
              emptyEntries: validPath([], ['plugins'], ['plugins']),
              legacy: validPath(input.entries, ['gaming', 'emulators'])
            };
            """,
            {"entries": entries},
        )
        self.assertEqual(res["web"], ["launchers", "web"])
        self.assertEqual(res["missing"], ["launchers"])
        self.assertEqual(res["outside"], ["plugins"])
        self.assertEqual(res["plugins"], ["plugins"])
        self.assertEqual(res["emptyRoot"], ["themes"])
        self.assertEqual(res["emptyEntries"], ["plugins"])
        self.assertEqual(res["legacy"], [])

    def test_extras_subfilter_roots_folder_layout_and_search(self):
        entries = [
            {
                "name": "launcher:my-mail",
                "display_name": "My Mail",
                "category_path": ["launchers", "web"],
                "app_type": "web",
                "installed": True,
                "custom": True,
                "search_aliases": ["inbox"],
            },
            {
                "name": "omarchy-docs",
                "display_name": "Omarchy Docs",
                "category_path": ["launchers", "web"],
                "app_type": "web",
                "installed": False,
                "default": True,
            },
            {
                "name": "launcher:Stats",
                "display_name": "Stats",
                "category_path": ["launchers", "tui"],
                "app_type": "tui",
                "installed": True,
                "custom": True,
                "search_aliases": ["monitor"],
            },
            {
                "name": "plugin:https://github.com/example/sample",
                "display_name": "Sample Plugin",
                "category_path": ["plugins"],
                "app_type": "plugin",
                "installed": True,
                "desired": "install",
            },
            {
                "name": "theme:https://github.com/example/omarchy-aurora-theme",
                "display_name": "Aurora",
                "category_path": ["themes"],
                "app_type": "theme",
                "installed": True,
                "desired": "skip",
            },
        ]
        res = run_js(
            """
            const root = buildRows(input.entries, [], '', t);
            const launchers = buildRows(input.entries, ['launchers'], '', t);
            const web = buildRows(input.entries, ['launchers', 'web'], '', t);
            const tui = buildRows(input.entries, ['launchers', 'tui'], '', t);
            const plugins = buildRows(input.entries, ['plugins'], '', t);
            const themes = buildRows(input.entries, ['themes'], '', t);
            const allSearch = buildRows(input.entries, [], 'inbox', t);
            const launcherSearch = buildRows(input.entries, ['launchers'], 'monitor', t);
            const pluginSearch = buildRows(input.entries, ['plugins'], '', t);
            return {
              root: root.map(r => [r.id, r.labelKey, r.count]),
              launchers: launchers.map(r => [r.id, r.count]),
              web: web.map(r => r.name),
              tui: tui.map(r => r.name),
              plugins: plugins.map(r => [r.name, !!r.folder]),
              themes: themes.map(r => [r.name, !!r.folder]),
              allSearch: allSearch.map(r => r.name),
              launcherSearch: launcherSearch.map(r => r.name),
              pluginNames: pluginSearch.map(r => r.name)
            };
            """,
            {"entries": entries},
        )
        self.assertEqual(
            res["root"],
            [
                ["launchers", "category.launchers", 3],
                ["plugins", "category.plugins", 1],
                ["themes", "category.themes", 1],
            ],
        )
        self.assertEqual(res["launchers"], [["web", 2], ["tui", 1]])
        self.assertEqual(res["web"], ["launcher:my-mail", "omarchy-docs"])
        self.assertEqual(res["tui"], ["launcher:Stats"])
        self.assertEqual(
            res["plugins"],
            [["plugin:https://github.com/example/sample", False]],
        )
        self.assertEqual(
            res["themes"],
            [["theme:https://github.com/example/omarchy-aurora-theme", False]],
        )
        self.assertEqual(res["allSearch"], ["launcher:my-mail"])
        self.assertEqual(res["launcherSearch"], ["launcher:Stats"])
        self.assertEqual(res["pluginNames"], ["plugin:https://github.com/example/sample"])

    def test_mise_suffix_plain_name_search(self):
        entries = [
            {
                "name": "dev-node",
                "display_name": "Node.js (mise)",
                "category_path": ["development"],
                "app_type": "cli",
                "installed": True,
                "search_aliases": ["dev-node", "node.js"],
            },
            {
                "name": "dev-rust",
                "display_name": "Rust",
                "category_path": ["development"],
                "app_type": "cli",
                "installed": True,
                "search_aliases": ["dev-rust", "rust"],
            },
        ]
        for query in ("node.js", "node", "mise"):
            with self.subTest(query=query):
                rows = run_js(
                    "return buildRows(input.entries, [], input.q, t);",
                    {"entries": entries, "q": query},
                )
                self.assertEqual([r["name"] for r in rows], ["dev-node"])
        plain = run_js(
            "return buildRows(input.entries, [], 'rust', t);",
            {"entries": entries},
        )
        self.assertEqual([r["name"] for r in plain], ["dev-rust"])
        self.assertEqual(plain[0]["display_name"], "Rust")

    def test_entry_label_strips_extra_prefixes(self):
        res = run_js(
            """
            return {
              plugin: entryLabel({name: 'plugin:https://github.com/example/sample'}),
              theme: entryLabel({name: 'theme:https://github.com/example/omarchy-aurora-theme'}),
              launcher: entryLabel({name: 'launcher:my-mail'}),
              displayPlugin: entryLabel({name: 'plugin:https://github.com/example/sample', display_name: 'plugin:Sample'}),
              displayTheme: entryLabel({name: 'theme:https://github.com/example/omarchy-aurora-theme', display_name: 'Aurora'}),
              unsupported: entryLabel({name: 'plugin:unsupported:folder'})
            };
            """,
            {},
        )
        self.assertEqual(res["plugin"], "https://github.com/example/sample")
        self.assertEqual(res["theme"], "https://github.com/example/omarchy-aurora-theme")
        self.assertEqual(res["launcher"], "my-mail")
        self.assertEqual(res["displayPlugin"], "Sample")
        self.assertEqual(res["displayTheme"], "Aurora")
        self.assertEqual(res["unsupported"], "unsupported:folder")


if __name__ == "__main__":
    unittest.main()

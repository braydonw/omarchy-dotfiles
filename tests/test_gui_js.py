"""Tests for the panel's JavaScript helpers, run with Node."""

import functools
import json
import os
import re
import shutil
import subprocess
import unittest

from support.paths import I18N_EN, ROOT, shipped_js_files

ACTIONS_JS = ROOT / "Actions.js"
APP_GROUPS_JS = ROOT / "AppGroups.js"
SAFE_JS = ROOT / "components/Safe.js"

# Dashboard.qml labels these actions with another entry.
RELABELED_ACTIONS = {
    "edit-gitignore": "editGitignore",
    "ignore-folder": "ignoreFolder",
    "unignore-folder": "unignoreFolder",
}


@functools.cache
def translations() -> dict:
    """Return the shipped labels, with plural entries reduced to their general form."""
    raw = json.loads(I18N_EN.read_text(encoding="utf-8"))
    return {k: v if isinstance(v, str) else v["other"] for k, v in raw.items()}


def run_js(script: str, payload: dict | None = None, source=APP_GROUPS_JS):
    """Run a function body after a helper file, with its input and a t() lookup, and return its result."""
    code = source.read_text(encoding="utf-8").removeprefix(".pragma library")
    harness = f"""
{code}
const {{ input, dict }} = JSON.parse(require("fs").readFileSync(0, "utf8"));
const t = (k) => Object.prototype.hasOwnProperty.call(dict, k) ? dict[k] : k;
const output = (() => {{
{script}
}})();
process.stdout.write(JSON.stringify(output));
"""
    proc = subprocess.run(
        ["node", "-e", harness],
        input=json.dumps({"input": payload or {}, "dict": translations()}),
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    if proc.returncode:
        raise AssertionError(proc.stderr)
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


def _require_node(case: unittest.TestCase) -> None:
    if shutil.which("node"):
        return
    if os.environ.get("OMASYNC_REQUIRE_QML") == "1":
        case.fail("OMASYNC_REQUIRE_QML=1 is set, but Node was not found")
    case.skipTest("Node is needed to run the QML JavaScript helpers")


class NodeJsCase(unittest.TestCase):
    def setUp(self):
        super().setUp()
        _require_node(self)


class AppGroupsTests(NodeJsCase):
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

    def test_every_ordered_category_has_a_label(self):
        missing = run_js("""
            const keys = TOP_ORDER.map(id => [id]);
            for (const top in SUB_ORDER) SUB_ORDER[top].forEach(sub => keys.push([top, sub]));
            return keys.filter(path => t(categoryKey(path)) === categoryKey(path));
        """)
        self.assertEqual(missing, [])

    def test_empty_and_malformed_input(self):
        res = run_js("""
            return {
              lists: [null, undefined, "", "abc", 7, {}, {length: -1}].map(toList),
              copies: (() => { const a = [1]; return toList(a) !== a })(),
              noEntries: [buildRows(null, null, null, t), buildRows([], [], "x", t)],
              nullEntry: buildRows([null, {name: "quill"}], [], "", t).map(r => r.id),
              nullSearch: buildRows([null, {name: "quill"}], [], "quill", t).map(r => r.name),
              noTranslator: buildRows([{name: "quill", category_path: ["editor"]}], [], "editor").map(r => r.name),
              label: [categoryLabel([], t), categoryLabel(null, t), categoryLabel(["editor"])],
              key: [categoryKey([]), categoryKey(["", "ai", null, "cli"])],
              match: [matchesQuery(null, "x", t), matchesQuery(null, "", t)],
              entry: [entryLabel(null), entryLabel({}), rowKey({}), rowKey(undefined)],
              crumb: [breadcrumbText(null, "", t), breadcrumbText(["ai"], "All", t, "nope")],
              valid: [validPath(null, ["ai"]), validPath([], null)]
            };
        """)
        self.assertEqual(res["lists"], [[]] * 7)
        self.assertTrue(res["copies"])
        self.assertEqual(res["noEntries"], [[], []])
        self.assertEqual(res["nullEntry"], ["other"])
        self.assertEqual(res["nullSearch"], ["quill"])
        self.assertEqual(res["noTranslator"], ["quill"])
        self.assertEqual(res["label"], ["", "", "editor"])
        self.assertEqual(res["key"], ["", "category.ai.cli"])
        self.assertEqual(res["match"], [False, True])
        self.assertEqual(res["entry"], ["", "", "app:", ""])
        self.assertEqual(res["crumb"], ["", "All / AI"])
        self.assertEqual(res["valid"], [[], []])

    def test_names_that_look_like_object_members_stay_ordinary(self):
        names = ["constructor", "__proto__", "toString"]
        entries = [{"name": n, "category_path": [n]} for n in names]
        res = run_js(
            """
            return {
              folders: buildRows(input.entries, [], "", t).map(r => [r.id, r.count]),
              search: buildRows(input.entries, [], "o", t).map(r => r.name)
            };
            """,
            {"entries": entries},
        )
        self.assertEqual(sorted(res["folders"]), sorted([n, 1] for n in names))
        self.assertEqual(sorted(res["search"]), sorted(names))

    def test_same_labels_sort_by_name(self):
        entries = [
            {"name": n, "display_name": "Quill", "category_path": ["editor"]} for n in ("b", "C", "a")
        ]
        rows = run_js(
            "return buildRows(input.entries, ['editor'], '', t).map(r => r.name);", {"entries": entries}
        )
        self.assertEqual(rows, ["a", "b", "C"])

    def test_building_rows_leaves_the_entries_alone(self):
        self.assertTrue(
            run_js(
                """
                const before = JSON.stringify(input.entries);
                buildRows(input.entries, [], "", t);
                buildRows(input.entries, [], "e", t);
                validPath(input.entries, ["ai", "none"]);
                return before === JSON.stringify(input.entries);
                """,
                {"entries": make_entries()},
            )
        )


class ActionsTests(NodeJsCase):
    def icons(self, rtl=False) -> dict:
        return run_js(f"return icons({json.dumps(rtl)});", source=ACTIONS_JS)

    def test_preference_icons(self):
        res = run_js(
            """
            return ["install", "remove", "skip", "", "forget", "INSTALL", null, undefined, 0].map(preferenceIcon);
            """,
            source=ACTIONS_JS,
        )
        self.assertEqual(res, ["\U000f0403", "\U000f0404", "\U000f04ad"] + [""] * 6)

    def test_icons_are_single_private_use_glyphs(self):
        for name, glyph in self.icons().items():
            with self.subTest(action=name):
                self.assertEqual(len(glyph), 1)
                self.assertTrue(0xF0000 <= ord(glyph) <= 0xFFFFD, hex(ord(glyph)))

    def test_saved_preferences_reuse_their_badge(self):
        icons = self.icons()
        self.assertEqual(icons["keep"], "\U000f0403")
        self.assertEqual(icons["save"], "\U000f0403")
        self.assertEqual(icons["exclude"], "\U000f0404")
        self.assertEqual(icons["skip"], "\U000f04ad")
        self.assertEqual(icons["skipGroup"], "\U000f04ad")
        self.assertEqual(icons["forget"], "\U000f073a")
        self.assertEqual(icons["push"], icons["publish"])

    def test_right_to_left_mirrors_only_the_direction_arrows(self):
        ltr, rtl = self.icons(), self.icons(True)
        self.assertEqual(list(ltr), list(rtl))
        self.assertEqual({k for k in ltr if ltr[k] != rtl[k]}, {"back", "previous", "next"})
        self.assertEqual(rtl["back"], ltr["next"])
        self.assertEqual(rtl["previous"], ltr["next"])
        self.assertEqual(rtl["next"], ltr["previous"])

    def test_each_call_returns_its_own_object(self):
        self.assertEqual(
            run_js("icons(false).back = 'x'; return icons(false).back;", source=ACTIONS_JS), "\U000f004d"
        )

    def test_every_icon_action_has_a_label(self):
        labels = translations()
        for name in self.icons():
            with self.subTest(action=name):
                self.assertTrue(labels.get(RELABELED_ACTIONS.get(name, name)))


class SafeTextTests(NodeJsCase):
    def tips(self, *values) -> list[str]:
        return run_js("return input.values.map(tipText);", {"values": list(values)}, SAFE_JS)

    def test_tooltip_markup_cannot_become_an_entity(self):
        value = "<img src='&lt;private&gt;'> A & B\nA | B\x00"
        self.assertEqual(self.tips(value), ["‹img src='＆lt;private＆gt;'› A ＆ B\nA | B "])

    def test_mixed_unsafe_text_is_cleaned_and_cut(self):
        value = 'Install & <img src="https://example.invalid/icon">\x01\x85\u202e\n' + "x" * 400
        (tip,) = self.tips(value)
        self.assertEqual(len(tip), 360)
        self.assertTrue(tip.startswith('Install ＆ ‹img src="https://example.invalid/icon"›   \n'))
        self.assertTrue(tip.endswith("x"))

    def test_every_occurrence_is_replaced(self):
        self.assertEqual(self.tips("<<&&>>", "&amp;&#60;"), ["‹‹＆＆››", "＆amp;＆#60;"])

    def test_control_characters_become_spaces_except_newlines(self):
        controls = [chr(c) for c in (*range(0x20), *range(0x7F, 0xA0))]
        for char, tip in zip(controls, self.tips(*(f"a{c}b" for c in controls)), strict=True):
            with self.subTest(char=hex(ord(char))):
                self.assertEqual(tip, "a\nb" if char == "\n" else "a b")

    def test_bidirectional_controls_become_spaces(self):
        marks = [
            chr(c) for c in (0x061C, 0x200E, 0x200F, *range(0x202A, 0x202F), *range(0x2066, 0x206A))
        ]
        self.assertEqual(self.tips(*(f"a{m}b" for m in marks)), ["a b"] * len(marks))

    def test_ordinary_unicode_is_kept(self):
        values = ["Omarchy’s “quotes” · 50 %", "עברית العربية", "日本語 é ñ", "󰘬 \ue900", "👍🏽"]
        self.assertEqual(self.tips(*values), values)

    def test_missing_and_non_text_values(self):
        res = run_js(
            "return [null, undefined, '', 0, false, NaN].map(tipText).concat([42, true, ['a<b']].map(tipText));",
            source=SAFE_JS,
        )
        self.assertEqual(res, [""] * 6 + ["42", "true", "a‹b"])

    def test_long_text_is_cut(self):
        exact, long, markup = self.tips("x" * 360, "x" * 5000, "<" * 400)
        self.assertEqual(exact, "x" * 360)
        self.assertEqual(long, "x" * 360)
        self.assertEqual(markup, "‹" * 360)


class HelperFileTests(NodeJsCase):
    def test_helpers_are_shared_libraries_without_qml_globals(self):
        """A .pragma library file has no access to the component that imports it."""
        for path in shipped_js_files():
            with self.subTest(file=path.name):
                source = path.read_text(encoding="utf-8")
                self.assertTrue(source.startswith(".pragma library\n"))
                self.assertIsNone(re.search(r"\b(?:Qt|panel|page|console)\.", source))
                run_js("return true;", source=path)


if __name__ == "__main__":
    unittest.main()

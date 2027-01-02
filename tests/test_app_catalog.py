"""Unit tests for pure-data app catalog discovery and taxonomy."""

import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

from support.paths import CLI, LIB, ROOT
from support.sandbox import SandboxCase

sys.path.insert(0, str(LIB))

import app_catalog


def _write_menu(root: Path, text: str) -> Path:
    menu_dir = root / "default/omarchy"
    menu_dir.mkdir(parents=True, exist_ok=True)
    menu_file = menu_dir / "omarchy-menu.jsonc"
    menu_file.write_text(text, encoding="utf-8")
    return root


class AppCatalogTest(unittest.TestCase):
    def test_parse_jsonc_comments_strings_and_trailing_commas(self):
        raw = """
        {
          // line comment
          "url": "https://example.com//not-a-comment",
          "quoted": "say \\"hello\\" /* keep */ , ]",
          "slash": "trailing\\\\", /* block
          comment */
          "list": [
            1,
            2,
          ],
          "obj": {
            "a": true,
          },
        }
        """
        parsed = app_catalog.parse_jsonc(raw)
        self.assertEqual(parsed["url"], "https://example.com//not-a-comment")
        self.assertEqual(parsed["quoted"], 'say "hello" /* keep */ , ]')
        self.assertEqual(parsed["slash"], "trailing\\")
        self.assertEqual(parsed["list"], [1, 2])
        self.assertEqual(parsed["obj"], {"a": True})

    def test_parse_jsonc_rejects_invalid_and_oversized(self):
        with self.assertRaises(ValueError):
            app_catalog.parse_jsonc("[1, 2, 3]")
        with self.assertRaises(ValueError):
            app_catalog.parse_jsonc('{"a": /* unterminated')
        with self.assertRaises(ValueError):
            app_catalog.parse_jsonc('{"a": "unterminated')
        with self.assertRaises(ValueError):
            app_catalog.parse_jsonc('{"a": 1, } bad')
        huge = '{"x":"' + ("a" * app_catalog.MAX_JSONC_BYTES) + '"}'
        with self.assertRaises(ValueError):
            app_catalog.parse_jsonc(huge)

    def test_menu_entries_missing_or_corrupt_returns_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(app_catalog.menu_entries(root), {})
            _write_menu(root, "{broken jsonc")
            self.assertEqual(app_catalog.menu_entries(root), {})

    def test_menu_entries_actions_overrides_eligibility_and_safety(self):
        menu = {
            # Ignored interactive entries and submenus
            "install.style": {"label": "Style"},
            "install.style.theme": {"label": "Theme", "action": "omarchy-theme-install"},
            "install.style.font.fira": {
                "label": "Fira",
                "action": "omarchy-install-font Fira ttf-fira-nerd 'Fira Nerd'",
            },
            "install.package": {"label": "Package", "action": "omarchy-pkg-install"},
            "install.aur": {"label": "AUR", "action": "omarchy-pkg-aur-install"},
            "install.webapp": {"label": "Web App", "action": "omarchy-webapp-install"},
            "install.tui": {"label": "TUI", "action": "omarchy-tui-install"},
            "install.preinstalls": {"label": "Preinstalls", "action": "omarchy-install-preinstalls"},
            "install.windows": {"label": "Windows", "action": "omarchy-windows-vm install"},
            "install.gaming.vibes": {"label": "Vibes", "action": "omarchy-games-vibes-install"},
            "install.gaming.retro-launcher": {
                "label": "Retro",
                "action": "omarchy-games-retro-install",
            },
            "install.ai": {"label": "AI"},
            "install.ai.desktop": {"label": "Desktop"},
            # Valid action forms
            "install.service.bitwarden": {
                "label": "Bitwarden",
                "action": "omarchy-install-and-launch Bitwarden 'bitwarden bitwarden-cli' bitwarden",
            },
            "install.editor.cursor": {
                "label": "Grok Build",
                "when": "omarchy-region-global",
                "action": "omarchy-install-and-launch 'Grok Build' cursor-bin cursor",
            },
            "install.editor.vim": {
                "label": "Vim",
                "action": "omarchy-install-app Vim vim",
            },
            "install.cli.cloudflare": {
                "label": "Cloudflare",
                "action": "omarchy-launch-floating-terminal-with-presentation omarchy-pkg-add-curated cloudflare-cli",
            },
            "install.cli.github": {
                "label": "GitHub",
                "action": "omarchy-pkg-add-curated github-cli",
            },
            "install.browser.firefox": {
                "label": "Firefox",
                "action": "omarchy-launch-floating-terminal-with-presentation 'omarchy-install-browser firefox'",
            },
            "install.service.dropbox": {
                "label": "Dropbox",
                "when": "[[ $(getconf PAGESIZE) == 4096 ]] && omarchy-region-global",
                "action": "omarchy-launch-floating-terminal-with-presentation omarchy-install-service-dropbox",
            },
            "install.service.dingtalk": {
                "label": "DingTalk",
                "when": "omarchy-hw-x86 && omarchy-region-cn",
                "action": "omarchy-install-and-launch DingTalk dingtalk-bin dingtalk",
            },
            "install.service.mystery": {
                "label": "Mystery",
                "when": "omarchy-unknown-predicate",
                "action": "omarchy-install-app Mystery mystery-app",
            },
            "install.development.javascript.node": {
                "label": "Node.js",
                "action": "omarchy-launch-floating-terminal-with-presentation 'omarchy-install-dev-env node'",
            },
            "install.development.docker-dbs": {
                "label": "Docker DB",
                "action": "omarchy-launch-floating-terminal-with-presentation omarchy-install-docker-dbs",
            },
            "install.ai.cli.ollama": {
                "label": "Ollama",
                "action": 'if omarchy-cmd-present nvidia-smi; then ollama_pkg=ollama-cuda; else ollama_pkg=ollama; fi; omarchy-install-app Ollama "$ollama_pkg"',
            },
            "install.ai.cli.claude": {
                "label": "Claude Code",
                "action": "omarchy-launch-floating-terminal-with-presentation 'omarchy-install-ai-cli claude'",
            },
            "install.ai.desktop.t3-code": {
                "label": "T3 Code",
                "action": "omarchy-launch-floating-terminal-with-presentation omarchy-install-ai-t3-code",
            },
            # Malicious / malformed actions (must all be rejected)
            "install.service.evil-subshell": {
                "label": "Evil1",
                "action": "omarchy-install-app Evil $(whoami)",
            },
            "install.service.evil-semi": {
                "label": "Evil2",
                "action": "omarchy-pkg-add-curated good; rm -rf /",
            },
            "install.service.evil-pipe": {
                "label": "Evil3",
                "action": "omarchy-pkg-add-curated good | cat",
            },
            "install.service.evil-tick": {
                "label": "Evil4",
                "action": "omarchy-install-app Evil `id`",
            },
            "install.service.evil-wrapper": {
                "label": "Evil5",
                "action": "omarchy-launch-floating-terminal-with-presentation 'omarchy-launch-floating-terminal-with-presentation omarchy-install-service-nordvpn'",
            },
            "install.service.evil-unknown-wrapper": {
                "label": "Evil6",
                "action": "sh -c 'omarchy-pkg-add-curated foo'",
            },
            "install.service.evil-pkg": {
                "label": "Evil7",
                "action": "omarchy-pkg-add-curated ../badpkg",
            },
            "install.service.evil-extra": {
                "label": "Evil8",
                "action": "omarchy-install-browser firefox extra",
            },
            "install.service.evil-wrapped-extra": {
                "label": "Evil9",
                "action": "omarchy-launch-floating-terminal-with-presentation omarchy-install-browser chromium",
            },
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = _write_menu(Path(tmp), json.dumps(menu))
            entries = app_catalog.menu_entries(root, region="global", arch="x86_64", page_size=4096)

            # Bitwarden split
            self.assertEqual(entries["bitwarden"]["installer_packages"], ["bitwarden"])
            self.assertEqual(entries["bitwarden"]["installer_kind"], "curated")
            self.assertIn("Bitwarden CLI", entries["bitwarden"]["note"])

            # Menu labels are used as they are, and the package name stays searchable
            self.assertEqual(entries["cursor-bin"]["display_name"], "Grok Build")
            self.assertIn("cursor-bin", entries["cursor-bin"]["search_aliases"])

            # Curated and omarchy forms (including unquoted wrapper for omarchy-pkg-add-curated)
            self.assertEqual(entries["vim"]["installer_packages"], ["vim"])
            self.assertEqual(entries["cloudflare-cli"]["installer_packages"], ["cloudflare-cli"])
            self.assertEqual(entries["cloudflare-cli"]["installer_kind"], "curated")
            self.assertEqual(entries["github-cli"]["installer_packages"], ["github-cli"])
            self.assertEqual(entries["firefox"]["route"], ["browser", "firefox"])
            self.assertEqual(entries["firefox"]["installer_kind"], "omarchy")
            self.assertEqual(entries["dev-node"]["category_path"], ["development"])
            self.assertEqual(entries["docker-dbs"]["route"], ["docker", "dbs"])
            self.assertEqual(entries["t3code-bin"]["route"], ["ai", "t3", "code"])
            self.assertEqual(entries["t3code-bin"]["category_path"], ["ai", "desktop"])

            # Eligibility checks
            self.assertTrue(entries["dropbox"]["eligible"])
            self.assertFalse(entries["dingtalk-bin"]["eligible"])
            self.assertFalse(entries["mystery-app"]["eligible"])

            # Ollama is non-executable metadata
            self.assertEqual(entries["ollama"]["installer_kind"], "manual")
            self.assertEqual(entries["ollama"]["route"], [])
            self.assertFalse(entries["ollama"]["eligible"])
            self.assertEqual(entries["ollama"]["category_path"], ["ai", "cli"])

            # Non-matching page size / arch / region
            arm_entries = app_catalog.menu_entries(root, region="cn", arch="aarch64", page_size=16384)
            self.assertFalse(arm_entries["dropbox"]["eligible"])
            self.assertFalse(arm_entries["dingtalk-bin"]["eligible"])
            self.assertFalse(arm_entries["cursor-bin"]["eligible"])

            # Ignored & malicious entries absent
            for bad in (
                "evil",
                "good",
                "foo",
                "../badpkg",
                "ttf-fira-nerd",
                "chromium",
                "evil-wrapped-extra",
            ):
                self.assertNotIn(bad, entries)
            # Only the single valid firefox entry should exist (not from evil-extra or evil-wrapped-extra)
            self.assertEqual(
                [k for k, v in entries.items() if v["route"] == ["browser", "firefox"]],
                ["firefox"],
            )

    def test_discover_catalog_normalizes_collisions_and_merges_menu(self):
        command_catalog = {
            "herdr": ("ai", ["ai", "herdr"], "herdr"),
            "hermes": ("ai", ["ai", "hermes"], "hermes"),
            "cli-basecamp": ("cli", ["cli", "basecamp"], "basecamp"),
            "cli-hey": ("cli", ["cli", "hey"], "hey"),
            "t3code-bin": ("ai", ["ai", "t3", "code"], "t3-code"),
            "claude-code": ("AI CLI", ["ai", "cli", "claude"], "claude"),
            "dev-ruby": ("dev-env", ["dev-env", "ruby"], "ruby"),
        }
        menu = {
            "install.ai.desktop.herdr": {
                "label": "Herdr Desktop",
                "action": "omarchy-launch-floating-terminal-with-presentation omarchy-install-ai-herdr",
            },
            "install.ai.cli.claude": {
                "label": "Claude Code",
                "action": "omarchy-launch-floating-terminal-with-presentation 'omarchy-install-ai-cli claude'",
            },
            "install.service.slack": {
                "label": "Slack",
                "when": "omarchy-region-global",
                "action": "omarchy-install-and-launch Slack slack-desktop slack",
            },
            "install.editor.cursor": {
                "label": "Grok Build",
                "action": "omarchy-install-and-launch 'Grok Build' cursor-bin cursor",
            },
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = _write_menu(Path(tmp), json.dumps(menu))
            cat = app_catalog.discover_catalog(command_catalog, root, region="global")

            self.assertNotIn("herdr", cat)
            self.assertEqual(cat["ai-herdr-desktop"]["route"], ["ai", "herdr"])
            self.assertEqual(cat["ai-herdr-desktop"]["category_path"], ["ai", "desktop"])
            self.assertEqual(cat["ai-herdr-desktop"]["op_category"], "ai")
            self.assertFalse(cat["ai-herdr-desktop"]["menu_only"])

            self.assertNotIn("hermes", cat)
            self.assertEqual(cat["hermes-desktop"]["route"], ["ai", "hermes"])
            self.assertEqual(cat["hermes-desktop"]["category_path"], ["ai", "desktop"])

            self.assertNotIn("cli-basecamp", cat)
            self.assertEqual(cat["basecamp-cli"]["route"], ["cli", "basecamp"])
            self.assertIn("cli-basecamp", cat["basecamp-cli"]["search_aliases"])
            self.assertIn("basecamp", cat["basecamp-cli"]["search_aliases"])

            self.assertNotIn("cli-hey", cat)
            self.assertEqual(cat["hey-cli"]["route"], ["cli", "hey"])
            self.assertIn("cli-hey", cat["hey-cli"]["search_aliases"])
            self.assertIn("hey", cat["hey-cli"]["search_aliases"])

            self.assertEqual(cat["t3code-bin"]["category_path"], ["ai", "desktop"])
            self.assertIn("t3-code", cat["t3code-bin"]["search_aliases"])
            self.assertIn("t3", cat["t3code-bin"]["search_aliases"])

            self.assertEqual(cat["claude-code"]["category_path"], ["ai", "cli"])
            self.assertEqual(cat["claude-code"]["display_name"], "Claude Code")
            self.assertEqual(cat["claude-code"]["route"], ["ai", "cli", "claude"])
            self.assertEqual(cat["claude-code"]["op_category"], "AI CLI")

            self.assertEqual(cat["dev-ruby"]["display_name"], "ruby")
            self.assertEqual(cat["dev-ruby"]["category_path"], ["development"])

            # Menu-only curated entries keep op_category empty and route empty
            self.assertTrue(cat["slack-desktop"]["menu_only"])
            self.assertEqual(cat["slack-desktop"]["op_category"], "")
            self.assertEqual(cat["slack-desktop"]["route"], [])
            self.assertEqual(cat["slack-desktop"]["installer_packages"], ["slack-desktop"])
            self.assertEqual(cat["cursor-bin"]["display_name"], "Grok Build")
            self.assertEqual(cat["cursor-bin"]["category_path"], ["editor"])

    def test_names_come_from_the_menu_desktop_files_or_the_package(self):
        with tempfile.TemporaryDirectory() as temp:
            om, apps_dir = Path(temp), Path(temp) / "apps"
            menu = om / "default/omarchy/omarchy-menu.jsonc"
            menu.parent.mkdir(parents=True)
            menu.write_text(
                json.dumps(
                    {
                        "install.development.node": {"label": "Node.js", "action": "x"},
                        "install.service.vault": {"label": "Vault", "action": "x"},
                        "setup.default.editor.demo": {"label": "Demo Editor", "action": "x"},
                        "setup.default.editor": {"label": "Editor"},
                        "remove.service.jq": {"label": "Wrong", "action": "x"},
                    }
                )
            )
            known = app_catalog.menu_labels(om)
            apps_dir.mkdir()
            for entry in ("Suite", "Suite Writer", "Suite Calc"):
                (apps_dir / f"{entry}.desktop").write_text(f"[Desktop Entry]\nName={entry}\n")
            files = om / "db/suite-pkg-1/files"
            files.parent.mkdir(parents=True)
            files.write_text(
                "".join(f"usr/share/applications/{p.name}\n" for p in sorted(apps_dir.iterdir()))
            )

            def label(key, **kw):
                _, display, aliases = app_catalog.classify_package(
                    key, known=known, local_db=om / "db", applications_dir=apps_dir, **kw
                )
                self.assertIn(key, aliases)
                return display

            self.assertEqual(label("nodejs"), "Node.js")
            self.assertEqual(label("vault-cli", app_type="cli"), "Vault CLI")
            self.assertEqual(label("demo-bin", app_type="native"), "Demo Editor")
            self.assertEqual(label("suite-pkg", version="1"), "Suite")
            self.assertEqual(label("some-app-bin", app_type="native"), "Some App")
            # Commands and system packages keep the exact package name.
            for key, kind in (("jq", "cli"), ("docker-compose", "cli"), ("mytui-bin", "tui")):
                self.assertEqual(label(key, app_type=kind), key)
            for key in ("noto-fonts", "bluez", "qt6-base", "foo-firmware-dkms", "lib32-foo-bin"):
                self.assertEqual(label(key), key)
            self.assertEqual(app_catalog.menu_labels(om / "missing"), {})

    def test_classify_package_curated_desktop_and_fallbacks(self):
        # Bundled desktop apps and LibreOffice not misclassified as library
        self.assertEqual(app_catalog.classify_package("libreoffice-fresh")[0], ["desktop"])
        self.assertEqual(app_catalog.classify_package("obsidian")[1], "Obsidian")
        self.assertEqual(app_catalog.classify_package("herdr")[0], ["tui"])
        self.assertEqual(app_catalog.classify_package("btop")[0], ["tui"])
        self.assertEqual(app_catalog.classify_package("pi-coding-agent")[0], ["ai", "cli"])
        self.assertEqual(app_catalog.classify_package("clang")[0], ["development"])
        self.assertEqual(app_catalog.classify_package("efibootmgr")[0], ["system", "core"])
        self.assertEqual(app_catalog.classify_package("gst-plugin-pipewire")[0], ["system", "libraries"])
        self.assertEqual(app_catalog.classify_package("ollama-cuda")[0], ["ai", "cli"])

        # Appearance, libraries, and system core
        self.assertEqual(
            app_catalog.classify_package("ttf-jetbrains-mono-nerd-basic")[0], ["system", "appearance"]
        )
        self.assertEqual(app_catalog.classify_package("qt6-base")[0], ["system", "libraries"])
        self.assertEqual(app_catalog.classify_package("hyprland")[0], ["system", "core"])
        self.assertEqual(app_catalog.classify_package("libfoo-extra")[0], ["system", "libraries"])
        self.assertEqual(app_catalog.classify_package("otf-custom-mono")[0], ["system", "appearance"])
        self.assertEqual(app_catalog.classify_package("arc-gtk-theme")[0], ["system", "appearance"])
        self.assertEqual(app_catalog.classify_package("gnome-themes-extra")[0], ["system", "appearance"])
        self.assertEqual(app_catalog.classify_package("adwaita-cursors")[0], ["system", "appearance"])

        # Unknown fallback
        self.assertEqual(app_catalog.classify_package("mysterypkg")[0], ["other"])

        # Desktop metadata: NoDisplay=true ignored, visible Name extracted
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            local_db = base / "local"
            apps_dir = base / "applications"
            (local_db / "hiddenpkg-1.0").mkdir(parents=True)
            (local_db / "visiblepkg-2.0").mkdir(parents=True)
            (local_db / "termapp-1.0").mkdir(parents=True)
            apps_dir.mkdir(parents=True)

            (local_db / "hiddenpkg-1.0/files").write_text(
                "usr/share/applications/hidden.desktop\n", encoding="utf-8"
            )
            (apps_dir / "hidden.desktop").write_text(
                "[Desktop Entry]\nName=Hidden Tool\nNoDisplay=true\n", encoding="utf-8"
            )

            (local_db / "visiblepkg-2.0/files").write_text(
                "usr/share/applications/visible.desktop\n", encoding="utf-8"
            )
            (apps_dir / "visible.desktop").write_text(
                "[Desktop Entry]\nName=Visible App\nTerminal=false\n", encoding="utf-8"
            )

            (local_db / "termapp-1.0/files").write_text(
                "usr/share/applications/term.desktop\n", encoding="utf-8"
            )
            (apps_dir / "term.desktop").write_text(
                "[Desktop Entry]\nName=Term Tool\nTerminal=true\n", encoding="utf-8"
            )

            (local_db / "gamepkg-1.0").mkdir(parents=True)
            (local_db / "gamepkg-1.0/files").write_text(
                "usr/share/applications/space-quest.desktop\n", encoding="utf-8"
            )
            (apps_dir / "space-quest.desktop").write_text(
                "[Desktop Entry]\nName=Space Quest\nCategories=Game;AdventureGame;\n",
                encoding="utf-8",
            )

            self.assertEqual(
                app_catalog.classify_package(
                    "hiddenpkg", version="1.0", local_db=local_db, applications_dir=apps_dir
                )[0],
                ["other"],
            )
            self.assertEqual(
                app_catalog.classify_package(
                    "visiblepkg", version="2.0", local_db=local_db, applications_dir=apps_dir
                )[:2],
                (["desktop"], "Visible App"),
            )
            self.assertEqual(
                app_catalog.classify_package(
                    "termapp", version="1.0", local_db=local_db, applications_dir=apps_dir
                )[:2],
                (["tui"], "termapp"),
            )
            self.assertEqual(
                app_catalog.classify_package(
                    "gamepkg", version="1.0", local_db=local_db, applications_dir=apps_dir
                )[:2],
                (["gaming"], "Space Quest"),
            )

    def test_classify_launcher(self):
        self.assertEqual(
            app_catalog.classify_launcher("omarchy-browser", stock=True, app_type="native")[0],
            ["launchers", "system"],
        )
        self.assertEqual(
            app_catalog.classify_launcher("foot", stock=True, app_type="native")[0],
            ["launchers", "system"],
        )
        self.assertEqual(
            app_catalog.classify_launcher("Basecamp", stock=True, app_type="web")[0],
            ["launchers", "web"],
        )
        self.assertEqual(
            app_catalog.classify_launcher("My App", stock=False, app_type="web", custom=True)[0],
            ["launchers", "web"],
        )
        self.assertEqual(
            app_catalog.classify_launcher("Lazygit", stock=False, app_type="tui")[0],
            ["launchers", "tui"],
        )
        self.assertEqual(
            app_catalog.classify_launcher("Custom Tool", stock=False, app_type="native")[0],
            ["desktop"],
        )
        self.assertEqual(
            app_catalog.classify_launcher("omarchy-agent", stock=True, app_type="tui")[:2],
            (["launchers", "tui"], "Agent"),
        )

        with tempfile.TemporaryDirectory() as tmp:
            apps_dir = Path(tmp)
            agent = apps_dir / "omarchy-agent-example.desktop"
            agent.write_text("[Desktop Entry]\nName=Example CLI\nExec=omarchy-agent --agent example\n")
            path, display, aliases = app_catalog.classify_launcher(
                agent.stem, stock=False, app_type="tui", desktop_path=agent
            )
            self.assertEqual(path, ["launchers", "tui"])
            self.assertEqual(display, "Example CLI")
            self.assertIn(agent.stem, aliases)
            steam_game = apps_dir / "Sample Game.desktop"
            steam_game.write_text(
                "[Desktop Entry]\nName=Sample Game\nExec=steam steam://rungameid/12345\nCategories=Game;\n",
                encoding="utf-8",
            )
            steam_exec_only = apps_dir / "Launch Quest.desktop"
            steam_exec_only.write_text(
                "[Desktop Entry]\nName=Launch Quest\nExec=env PROTON_LOG=1 steam steam://rungameid/999\n",
                encoding="utf-8",
            )
            hidden_handler = apps_dir / "com.example.UrlHandler.desktop"
            hidden_handler.write_text(
                "[Desktop Entry]\nName=Example URL Handler\nExec=/usr/bin/example-url %U\nNoDisplay=true\n",
                encoding="utf-8",
            )
            ai_appimage = apps_dir / "sample-ai.desktop"
            ai_appimage.write_text(
                "[Desktop Entry]\nName=Sample AI\nExec=/home/user/.local/share/sample-ai/App.AppImage\nCategories=Development;\n",
                encoding="utf-8",
            )
            stock_game_web = apps_dir / "Game Vibes.desktop"
            stock_game_web.write_text(
                "[Desktop Entry]\nName=Game Vibes\nExec=omarchy-games-vibes-launch\nCategories=Game;\n",
                encoding="utf-8",
            )

            self.assertEqual(
                app_catalog.classify_launcher(
                    "Sample Game", stock=False, app_type="native", desktop_path=steam_game
                )[0],
                ["gaming"],
            )
            self.assertEqual(
                app_catalog.classify_launcher(
                    "Launch Quest", stock=False, app_type="native", desktop_path=steam_exec_only
                )[0],
                ["gaming"],
            )
            self.assertEqual(
                app_catalog.classify_launcher(
                    "com.example.UrlHandler",
                    stock=False,
                    app_type="native",
                    desktop_path=hidden_handler,
                )[0],
                ["desktop"],
            )
            invented_stock = apps_dir / "sample-native.desktop"
            invented_stock.write_text(
                "[Desktop Entry]\nName=Sample Native\nExec=sample-native %U\n",
                encoding="utf-8",
            )
            path, display, aliases = app_catalog.classify_launcher(
                "sample-native",
                stock=True,
                app_type="native",
                desktop_path=invented_stock,
            )
            self.assertEqual(path, ["launchers", "system"])
            self.assertEqual(display, "Sample Native")
            self.assertIn("sample-native", aliases)
            self.assertIn("sample native", aliases)
            self.assertEqual(
                app_catalog.classify_launcher(
                    "sample-ai",
                    stock=False,
                    app_type="native",
                    desktop_path=ai_appimage,
                    catalog_paths={"sample-ai-bin": ["ai", "desktop"]},
                )[0],
                ["ai", "desktop"],
            )
            # Stock web launchers stay under Launchers / Web even with Categories=Game;
            self.assertEqual(
                app_catalog.classify_launcher(
                    "Game Vibes", stock=True, app_type="web", desktop_path=stock_game_web
                )[0],
                ["launchers", "web"],
            )

    def test_eval_when_rejects_non_string_falsy_values(self):
        self.assertTrue(app_catalog._eval_when(None, region="global"))
        self.assertTrue(app_catalog._eval_when("", region="global"))
        for bad in (False, 0, [], {}):
            self.assertFalse(app_catalog._eval_when(bad, region="global"))

    def test_menu_entries_bounded_reads_and_deep_nesting(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            huge = '{"x":"' + ("a" * (app_catalog.MAX_JSONC_BYTES + 10)) + '"}'
            _write_menu(root, huge)
            self.assertEqual(app_catalog.menu_entries(root), {})

            nested = ("{" * 5000) + ("}" * 5000)
            _write_menu(root, nested)
            self.assertEqual(app_catalog.menu_entries(root), {})

            link_dir = root / "link"
            link_dir.mkdir()
            target = link_dir / "real.txt"
            target.write_text("ok", encoding="utf-8")
            symlink = link_dir / "sym.txt"
            symlink.symlink_to(target)
            self.assertIsNone(app_catalog.read_bounded(symlink, 1024))
            self.assertIsNone(app_catalog.read_bounded(target, 1))
            self.assertEqual(app_catalog.read_bounded(target, 2), b"ok")

    def test_discover_catalog_battlenet_gaming_tools_and_route_eligibility(self):
        command_catalog = {
            "umu-launcher": ("gaming", ["gaming", "battlenet"], "battlenet"),
            "gaming-tools": ("gaming", ["gaming", "tools"], "tools"),
            "dropbox": ("service", ["service", "dropbox"], "dropbox"),
        }
        menu = {
            "install.service.dropbox": {
                "label": "Dropbox",
                "when": "omarchy-region-global",
                "action": "omarchy-launch-floating-terminal-with-presentation omarchy-install-service-dropbox",
            },
            "install.gaming.battlenet": {
                "label": "Battle.net",
                "action": "omarchy-launch-floating-terminal-with-presentation omarchy-install-gaming-battlenet",
            },
            "install.gaming.tools": {
                "label": "Gaming Tools",
                "action": "omarchy-launch-floating-terminal-with-presentation omarchy-install-gaming-tools",
            },
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = _write_menu(Path(tmp), json.dumps(menu))
            global_cat = app_catalog.discover_catalog(command_catalog, root, region="global")
            self.assertNotIn("umu-launcher", global_cat)
            self.assertEqual(global_cat["battlenet"]["display_name"], "Battle.net")
            self.assertEqual(global_cat["battlenet"]["route"], ["gaming", "battlenet"])
            self.assertNotIn("umu-launcher", global_cat["battlenet"]["search_aliases"])
            self.assertEqual(global_cat["gaming-tools"]["display_name"], "Gaming Tools")
            self.assertEqual(global_cat["gaming-tools"]["route"], ["gaming", "tools"])
            self.assertTrue(global_cat["dropbox"]["eligible"])

            cn_cat = app_catalog.discover_catalog(command_catalog, root, region="cn")
            self.assertFalse(cn_cat["dropbox"]["eligible"])


class CatalogInventoryTests(SandboxCase):
    """Menu and command catalogs as the inventory and the CLI use them."""

    def test_baseline_catalog_unchanged_by_menu_only_items(self):
        self.write(
            "stock/default/omarchy/omarchy-menu.jsonc",
            json.dumps(
                {
                    "install.service.bitwarden": {
                        "label": "Bitwarden",
                        "action": 'omarchy-install-and-launch "Bitwarden" "bitwarden" "bitwarden-desktop"',
                    },
                    "install.service.menu-extra": {
                        "label": "Menu Extra",
                        "action": "omarchy-pkg-add-curated menu-extra",
                    },
                }
            ),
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
    "firefox": ("browser", ["browser", "firefox"], "firefox"),
    "cli-basecamp": ("cli", ["cli", "basecamp"], "basecamp"),
    "hermes": ("ai", ["ai", "hermes"], "hermes"),
}
c.run = lambda *args, **kw: "1.0.0"
base = c.baseline()
assert base["catalog"] == ["cli-basecamp", "firefox", "hermes"]
enriched = apps.enriched_catalog()
assert "bitwarden" in enriched and "menu-extra" in enriched
assert "basecamp-cli" in enriched and "hermes-desktop" in enriched
""")

    def test_manual_ollama_lookup_and_remember_refusal(self):
        menu = {
            "install.ai.cli.ollama": {
                "label": "Ollama",
                "action": "omarchy-install-ai-cli ollama",
            }
        }
        self.write("stock/default/omarchy/omarchy-menu.jsonc", json.dumps(menu))
        self.py(f"""
import importlib.machinery, importlib.util, apps, configuration as c
from types import SimpleNamespace
loader = importlib.machinery.SourceFileLoader("omasync_cli", {str(CLI)!r})
spec = importlib.util.spec_from_loader(loader.name, loader)
cli = importlib.util.module_from_spec(spec)
loader.exec_module(cli)

apps.OM = apps.HOME / "stock"
apps.LOCAL_DB = apps.HOME / "pacman-local"
apps.APPLICATIONS = apps.HOME / "usr-apps"
apps._region = lambda: "global"
apps.defaults = lambda: set()
apps.launchers = lambda: set()
apps.catalog = lambda: {{}}
apps.run = lambda *args, **kw: ""

c.SHARED.parent.mkdir(parents=True, exist_ok=True)
for config_text in ("", '[apps]\\ninstall = ["ollama"]\\n'):
    c.SHARED.write_text(config_text)
    try:
        cli.main(SimpleNamespace(command="apps", args=["install", "ollama"], dry_run=True, yes=False, json=True))
    except ValueError as exc:
        assert "manually" in str(exc).lower()
    else:
        raise AssertionError(f"expected manual install refusal for config {{config_text!r}}")

try:
    cli.main(SimpleNamespace(command="apps", args=["remember", "ollama", "install"], dry_run=False, yes=False, json=True))
except ValueError as exc:
    assert "ollama-cuda" in str(exc)
else:
    raise AssertionError("expected remember refusal for manual ollama")

# Explicit package variant via apps.packages is allowed.
c.remember("ollama", "packages", "shared")
assert c.load(c.SHARED)["apps"]["packages"] == ["ollama"]
""")

    def test_command_route_menu_eligibility(self):
        menu = {
            "install.service.dropbox": {
                "label": "Dropbox",
                "when": "omarchy-region-global",
                "action": "omarchy-launch-floating-terminal-with-presentation omarchy-install-service-dropbox",
            },
            "install.service.microsoft": {
                "label": "Microsoft",
                "when": "omarchy-region-global",
                "action": "omarchy-launch-floating-terminal-with-presentation omarchy-install-service-microsoft",
            },
        }
        self.write("stock/default/omarchy/omarchy-menu.jsonc", json.dumps(menu))
        self.py("""
import apps, configuration as c
apps.OM = apps.HOME / "stock"
apps.LOCAL_DB = apps.HOME / "pacman-local"
apps.APPLICATIONS = apps.HOME / "usr-apps"
apps._region = lambda: "cn"
apps.defaults = lambda: set()
apps.launchers = lambda: set()
apps.catalog = lambda: {
    "dropbox": ("service", ["service", "dropbox"], "dropbox"),
    "microsoft": ("service", ["service", "microsoft"], "microsoft"),
}
apps.run = lambda *args, **kw: ""

# Absent and unconfigured Dropbox/Microsoft are hidden under region=cn.
for view in ("catalog", "all"):
    names = {r["name"] for r in apps.inventory({}, view)}
    assert "dropbox" not in names and "microsoft" not in names

# Looking up an ineligible route refuses installation instead of fabricating yay -Sa.
ms_row = apps.lookup(apps.inventory({}, "all"), "microsoft")
assert ms_row["installer_kind"] == "unavailable"
try:
    apps.command(ms_row, "install")
except ValueError as exc:
    assert "not available" in str(exc)
else:
    raise AssertionError("expected unavailable route refusal for microsoft")

# Visible when configured, but ineligible route is still refused for install and omitted from executable ops.
cfg = {"apps": {"install": ["dropbox"]}}
for view in ("catalog", "all"):
    rows = {r["name"]: r for r in apps.inventory(cfg, view)}
    assert "dropbox" in rows
    assert rows["dropbox"]["installer_kind"] == "unavailable"
    assert rows["dropbox"]["eligible"] is False
try:
    apps.command(apps.lookup(apps.inventory(cfg, "all"), "dropbox"), "install")
except ValueError as exc:
    assert "not available" in str(exc)
else:
    raise AssertionError("expected unavailable route refusal for configured dropbox")
assert c.operations(cfg) == []

# Visible when installed.
apps.run = lambda *args, **kw: (
    "dropbox 1.0" if args[:2] == ("pacman", "-Q")
    else "dropbox" if args[:2] == ("pacman", "-Qqe")
    else ""
)
assert "dropbox" in {r["name"] for r in apps.inventory({}, "all")}
""")


WRAPPER = "omarchy-launch-floating-terminal-with-presentation"


class MenuActionTests(unittest.TestCase):
    """Menu actions are parsed as data, so anything unexpected is ignored."""

    def parse(self, action, menu_id="install.service.sample"):
        return app_catalog._parse_action(menu_id, action)

    def test_unusable_actions_are_ignored(self):
        cases = {
            "not text": 7,
            "blank": "   ",
            "only empty quotes": "''",
            "unbalanced quotes": "omarchy-install-app 'Sample sample",
            "unbalanced quotes inside the wrapper": f'{WRAPPER} "omarchy-install-app \'Sample"',
            "wrapper without a command": WRAPPER,
            "wrapper with a blank command": f"{WRAPPER} ' '",
            "nested wrapper": f"{WRAPPER} '{WRAPPER} omarchy-install-browser'",
            "wrapper with loose words": f"{WRAPPER} omarchy-install-browser firefox",
            "command substitution": "omarchy-install-app Sample $(sample)",
            "chained commands": "omarchy-install-app Sample sample; sample",
            "unknown command": "sample-installer sample",
        }
        for reason, action in cases.items():
            with self.subTest(reason):
                self.assertIsNone(self.parse(action))

    def test_wrong_argument_counts_are_ignored(self):
        for action in (
            "omarchy-install-and-launch Sample sample",
            "omarchy-install-and-launch Sample sample sample extra",
            "omarchy-install-app Sample",
            "omarchy-install-app Sample sample extra",
            "omarchy-pkg-add-curated",
            "omarchy-install-browser",
            "omarchy-install-browser firefox zen",
            "omarchy-install-terminal",
            "omarchy-install-dev-env ruby extra",
            "omarchy-install-docker-dbs extra",
            "omarchy-install-service-dropbox extra",
        ):
            with self.subTest(action):
                self.assertIsNone(self.parse(action))

    def test_invalid_package_and_choice_names_are_ignored(self):
        for action in (
            "omarchy-install-and-launch Sample 'sample ../other' sample",
            "omarchy-install-and-launch Sample '' sample",
            "omarchy-install-app Sample --overwrite",
            "omarchy-install-app Sample Sample",
            "omarchy-install-app Sample ''",
            "omarchy-pkg-add-curated sample /tmp/other",
            "omarchy-install-browser ../firefox",
            "omarchy-install-service-Dropbox",
            "omarchy-install-gaming-",
        ):
            with self.subTest(action):
                self.assertIsNone(self.parse(action))

    def test_valid_actions_keep_packages_and_routes(self):
        several = self.parse("omarchy-pkg-add-curated sample sample-extra")
        self.assertEqual(several["key"], "sample")
        self.assertEqual(several["installer_packages"], ["sample", "sample-extra"])
        self.assertEqual(several["route"], [])
        wrapped = self.parse(f"{WRAPPER} 'omarchy-install-dev-env ruby'")
        self.assertEqual((wrapped["key"], wrapped["route"]), ("dev-ruby", ["dev-env", "ruby"]))
        databases = self.parse("omarchy-install-docker-dbs")
        self.assertEqual((databases["key"], databases["route"]), ("docker-dbs", ["docker", "dbs"]))

    def test_when_with_an_empty_or_unreadable_part_is_not_met(self):
        for when in ("omarchy-hw-x86 && ", "&& omarchy-hw-x86", "omarchy-hw-x86 && && x", " ", ["x"]):
            with self.subTest(when):
                self.assertFalse(app_catalog._eval_when(when, region="global", arch="x86_64"))
        for when in (None, "", "omarchy-hw-x86", "omarchy-hw-x86 && omarchy-region-global"):
            with self.subTest(when):
                self.assertTrue(app_catalog._eval_when(when, region="global", arch="x86_64"))

    def test_damaged_menu_has_no_labels(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(app_catalog.menu_labels(root), {})
            for text in ("{broken", "[]", '{"install.cli.sample": {"label": "Sample"', "[" * 100_000):
                with self.subTest(text[:20]):
                    _write_menu(root, text)
                    self.assertEqual(app_catalog.menu_labels(root), {})
            _write_menu(
                root,
                json.dumps(
                    {
                        "install.cli.sample": {"label": "Sample App", "action": "x"},
                        "install.cli.label-only": {"label": "No Action"},
                        "install.cli.blank": {"label": "...", "action": "x"},
                        "install.cli.list": ["not", "an", "entry"],
                    }
                ),
            )
            self.assertEqual(app_catalog.menu_labels(root), {"sampleapp": "Sample App"})


class DesktopEntryTests(unittest.TestCase):
    """Package desktop entries decide the folder and name of apps that Omarchy does not list."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.local_db = Path(temp.name) / "local"
        self.applications = Path(temp.name) / "applications"
        self.applications.mkdir()

    def classify(self, *entries):
        """Classify an invented package that ships the given desktop entries."""
        package = self.local_db / "samplepkg-1.0-1"
        package.mkdir(parents=True, exist_ok=True)
        manifest = ["%FILES%", "usr/bin/samplepkg"]
        for number, entry in enumerate(entries):
            name = f"sample-{number}.desktop"
            (self.applications / name).write_text("[Desktop Entry]\n" + entry)
            manifest.append(f"usr/share/applications/{name}")
        (package / "files").write_text("\n".join(manifest) + "\n")
        path, name, _aliases = app_catalog.classify_package(
            "samplepkg",
            app_type="cli",
            local_db=self.local_db,
            applications_dir=self.applications,
            version="1.0-1",
        )
        return path, name

    def test_browsers_terminals_and_editors_by_category(self):
        cases = {
            "Categories=Network;WebBrowser;": ["browser"],
            "Categories=System;TerminalEmulator;": ["terminal"],
            "Categories=Utility;TextEditor;": ["editor"],
            "Categories=Utility;TextEditor;\nTerminal=false": ["editor"],
            "Categories=Utility;TextEditor;\nTerminal=true": ["tui"],
            "Categories=Graphics;": ["desktop"],
            "Categories=Graphics;\nTerminal=true": ["tui"],
        }
        for fields, folder in cases.items():
            with self.subTest(fields):
                self.assertEqual(self.classify(f"Name=Sample\nExec=sample\n{fields}\n")[0], folder)

    def test_games_by_category_or_command(self):
        for command in (
            "steam",
            "/usr/bin/steam %U",
            "env A=1 steam",
            "/usr/bin/env -i A=1 /usr/bin/lutris",
            "xdg-open steam://rungameid/1",
            "flatpak run --branch=stable com.valvesoftware.Steam",
        ):
            with self.subTest(command):
                self.assertEqual(self.classify(f"Name=Sample\nExec={command}\n")[0], ["gaming"])
        self.assertEqual(self.classify("Name=Sample\nExec=sample\nCategories=Game;\n")[0], ["gaming"])

    def test_other_commands_are_not_games(self):
        for command in (
            "'steam",
            "",
            "env A=1",
            "sample steam",
            "flatpak run org.example.Sample",
            "flatpak info com.valvesoftware.Steam",
        ):
            with self.subTest(command):
                self.assertEqual(self.classify(f"Name=Sample\nExec={command}\n")[0], ["desktop"])

    def test_hidden_entries_do_not_name_a_package(self):
        browser = "Name=Helper\nExec=sample\nCategories=WebBrowser;\n"
        for flag in ("NoDisplay=true", "Hidden=true", "NoDisplay=True"):
            with self.subTest(flag):
                self.assertEqual(self.classify(f"{browser}{flag}\n"), (["cli"], "samplepkg"))
                self.assertEqual(
                    self.classify(f"{browser}{flag}\n", "Name=Sample Paint\nExec=sample\n"),
                    (["desktop"], "Sample Paint"),
                )
        self.assertEqual(self.classify(f"{browser}NoDisplay=false\n"), (["browser"], "Helper"))

    def test_suites_use_shared_words_or_their_first_entry(self):
        self.assertEqual(
            self.classify("Name=Sample Office Writer\n", "Name=Sample Office Calc\n")[1],
            "Sample Office",
        )
        self.assertEqual(self.classify("Name=Writer\n", "Name=Calc\n")[1], "Writer")


class CatalogOrderTests(unittest.TestCase):
    """The command line and the panel list folders in the same order."""

    def javascript(self, name):
        source = (ROOT / "AppGroups.js").read_text()
        value = re.search(rf"^var {name} = (\[.*?^\]|\{{.*?^\}})", source, re.MULTILINE | re.DOTALL)
        return json.loads(re.sub(r"(?m)^(\s*)(\w+):", r'\1"\2":', value[1]))

    def test_panel_and_python_folder_orders_match(self):
        panel = self.javascript("TOP_ORDER")
        # Plugins and themes come from Extras, so only the panel has folders for them.
        self.assertEqual(set(panel) - set(app_catalog.TOP_ORDER), {"plugins", "themes"})
        self.assertEqual(
            [name for name in panel if name not in ("plugins", "themes")], list(app_catalog.TOP_ORDER)
        )
        self.assertEqual(
            self.javascript("SUB_ORDER"),
            {key: list(value) for key, value in app_catalog.SUB_ORDER.items()},
        )


if __name__ == "__main__":
    unittest.main()

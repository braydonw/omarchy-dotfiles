---
name: omasync
description: Manage personal dotfiles, the ~/.dotfiles bare Git repository, machine profiles, Omarchy app, launcher, plugin, and theme preferences, setup tasks, and Omarchy update audits with the omasync CLI. Use when tracking, ignoring, diffing, checkpointing, syncing, or restoring home configs, switching profiles, managing apps, launchers, plugins, or themes, or auditing an Omarchy update.
---

# Omasync

Omasync manages a bare Git repository (`~/.dotfiles` by default) with `$HOME` as its work tree. All file paths passed to `omasync` are relative to `$HOME` and work from any directory. The panel has five top-level tabs: **Files**, **Apps**, **Extras** (**Launchers**, **Plugins**, **Themes**), **History**, and **Settings**.

## Orient first

Run these read-only commands before making changes:

```sh
omasync status --json
omasync doctor
omasync validate
omasync plan --json
```

- Shared configuration lives in `~/.config/omasync/`. Machine-local settings live in `~/.config/omasync/local.toml`, and local state and backups live in `~/.local/state/omasync/` (backups under `~/.local/state/omasync/backups/`).
- Configuration merges shared, profile, and local layers in that order. Local settings win. `[plugins]` and `[themes]` sections (`install` and `skip`) accept HTTPS GitHub URLs with optional `@<40-hex-commit>` pins in shared, profile, and local TOML configs; `skip` suppresses an item on that machine.
- `omasync doctor` checks required commands, configured pacman sync databases (falling back to `core.db` and `extra.db`, advising `omarchy-update` when missing, empty, corrupt, or unreadable), upstream and conflict state, the last network error, sensitive tracked paths, broken symlinks, pinned plugin and theme drift, and unmanaged Git-installed plugins and themes, and validates configuration without modifying files. If remote checks or reminders are on, it also reports when the background timer is missing, stopped, or failing. Pass `omasync doctor --permissions` to list all tracked owner-only (`0600`) files without truncation.
- `omasync plan` reports pinned plugin and theme drift (`ahead`, `diverged`, `unavailable`) plus unmanaged Git-installed plugins and themes as advisory rows alongside pending installs; raw non-GitHub origins are never exposed. A saved `remove` for an installed protected package is an advisory `package-protected` row with the command that clears it, because Omasync never removes those packages. Theme installs clone into `~/.config/omarchy/themes/<slug>` without changing the active theme or running `omarchy-theme-set`; unpinned themes track their default branch with `pull.ff=only`, while pinned themes check out detached commits.

## Safety rules

- Never stage the whole home directory, force-push, or reset the `$HOME` work tree.
- Never dump credential files, and keep secrets, backups, and machine identifiers out of public repos, screenshots, and reports.
- Keep `local.toml`, `~/.local/state/omasync/`, and the plugin checkout outside the Git index.
- Previews of `pull`, `push`, `sync`, and `checkpoint-push` contact `origin` but leave the repository and `~/.local/state/omasync/` unchanged. Run `omasync fetch` to save the remote state. Passing `--expect-review` fetches again and refuses if `origin` moved since the preview.
- Preview mutating commands with `--dry-run`: repository file, checkpoint, restore, and sync mutations return a canonical `review_token` that can be revalidated with `--expect-review`, whereas `setup`, `plan`, `apps`, `plugins`, and `themes` `--dry-run` commands return structured previews without a review token, except `apps remember` on a custom launcher. Review before passing `--yes`, running package transactions, pushing, or running destructive commands (`discard`, `restore`, `audit save`, `themes remove`, `plugins remove`). Standalone `--yes` never bypasses credential (`--allow-secrets`), binary/oversized (`--allow-binary`), GitHub visibility (`--allow-public`, `--allow-unknown-visibility`), setup task, or unsandboxed plugin (`--trust-plugins`) gates; `--trust-plugins` with `--yes` is required for noninteractive plugin installs across `apply`, `setup`, `profile use`, `plugins install`, and `apps install plugin:...`.
- Plugin and theme removals refuse the active theme, symlinked folders, linked development checkouts or worktrees, Omasync itself, manifest or folder mismatches, ambiguous URL matches, dirty, untracked, or ignored checkouts, stashed changes, and unpublished local commits or branches, and leave saved `[plugins]`/`[themes]` configuration intact. Git themes never activate via `omarchy-theme-set` during install; use `omarchy theme set` yourself after review.
- Never run `omasync suggest` (with or without `--groups`) unless the user explicitly asks to send the selected diff to the free OpenCode model. Check `omasync models` for free choices. Model selection stays local.
- Pulls are fast-forward only. On branch divergence, show both sides and agree on an integration plan first.
- Preserve the existing user timer state and remote interval unless asked to change them. With the timer installed, local checks run every two minutes and `origin` is fetched every 30 minutes by default. Fetches never apply changes.
- `omasync settings checks off|30m|1h|4h` writes `[sync].check_interval` in shared `config.toml`. Profile and local overrides win. Compare `checks` (effective) and `sharedChecks` in `omasync settings --json`. The timer reads pulled preferences on its next tick.
- Sticky remote alerts open the panel. They distinguish safe fast-forwards, tracked edits, divergence, existing conflicts, and other pull blockers. Use `remote_changes = false` under `[notifications]` to silence remote alerts while keeping fetches.
- Omasync adds missing sections in canonical order and edits existing sections and launchers in place. Setup copies the example only when the shared config is missing. Its sticky local reminders use `uncommitted_after = "24h"` and `unpushed_after = "4h"` under `[notifications]`. Each works independently of remote checks, clears when resolved, and can be disabled with `"off"`.
- The timer reminds once when a default browser, terminal, editor, dictation app, or agent changes and the configuration does not have it. Use `omasync defaults` to compare and, when the user asks, `omasync defaults save`. Never save one without a request. `default_changes = false` under `[notifications]` silences it.
- Track `~/.config/omarchy/shell.json` directly to share a bar layout; profile switches leave it untouched. Keep microphone preferences local.

## CLI reference

`omasync help` lists the commands, `omasync help COMMAND` or `omasync COMMAND --help` explains one, and `omasync version` prints the version and, off `main`, the branch (`--json` returns `version` and `branch`).

Common flags: `--json` (structured CLI output), `--panel` (bounded ASCII-only v1 envelope used by the desktop panel), `--dry-run` (preview without changes), `--search TEXT` (only matching paths in `files`), `--staged` (staged-only checkpoint, including partially staged files), `--groups` (propose reviewed file groups and subjects with `suggest`), `--yes` (noninteractive confirmation after review), `--permissions` (list all tracked `0600` files in `omasync doctor`), `--trust-plugins` (explicitly confirm unsandboxed plugin installs with `--yes` for `apply`, `setup`, `profile use`, `plugins install`, and `apps install plugin:...`), `--expect-review TOKEN`, `--allow-secrets`, `--allow-binary`, `--allow-public`, and `--allow-unknown-visibility`.

### Files and history

- `omasync files [changed|tracked|ignored|untracked] [folder] [--search TEXT]` (every view accepts a folder; `--search` matches any part of the path, ignoring case; folders-first alphabetical order; Tracked, Untracked, and Ignored support folder drill-down in the panel)
- `omasync diff [FILE]`
- `omasync history [FILE]` (`--json` includes `sync`: `synced`, `unpushed`, `unpulled` for fetched incoming commits, `local` when no `origin` remote is configured, or `detached` on detached `HEAD`) and `omasync compare HASH [FILE]`
- `omasync show HASH [FILE]` lists the files a checkpoint changed against its first parent, or prints one file's diff. Protected files have `"protected": true`, and their diffs are refused. Use `compare` to diff a checkpoint against `HEAD`.
- `omasync add|stage|unstage|untrack|untrack-ignore|ignore|unignore|discard PATH ...` (`ignore` and `unignore` accept whole or partial folders as well as files, and keep `~/.gitignore` tree-sorted under `# Global`, `# Home`, and `# Dotfiles` when no custom comments are present)
- `omasync restore HASH [FILE ...]` (creates a new restore commit, preserving later history)

### Checkpoints and sync

- `omasync checkpoint [MESSAGE] [--staged]` (commits all tracked changes unless `--staged` is given; `--staged` accepts partially staged files such as hunks staged with `git add -p` or `lazygit`, while keeping unstaged worktree edits intact)
- `omasync checkpoint-files -- "Message" FILE ...` (commits only the reviewed subset; leave the subject blank for a local summary)
- `omasync checkpoint-push -- "Message" FILE ...` (only when authorized to checkpoint and push all outgoing commits; if push fails, check local history before retrying)
- `omasync suggest [--groups] -- FILE ...` (online via verified free OpenCode models; `--groups` proposes reviewed file groups and commit subjects, excludes sensitive, binary, and partially staged files from the online request, and never commits)
- `omasync fetch`, `omasync pull`, `omasync push`, and `omasync sync [MESSAGE]`

### Profiles, apps, and settings

- `omasync profile list`, `omasync plan [PROFILE]`, `omasync profile use NAME`, and `omasync apply` (`plan` changes nothing and ends with the command that applies it)
- `omasync apps [defaults|catalog|user|all|unmanaged]` (combined CLI inventory that keeps launchers, plugins, and themes for `install`, `remove`, `remember`, and existing scripts, including native shortcuts created by other apps or Steam; `--json` includes `display_name`, `category_path`, `search_aliases`, `preference_scope`, `preference_scopes`, `preference_actions`, `installer_kind`, `installer_packages`, and launcher `launch_target` plus `launch_found` for TUI and System shortcuts; `user` includes installed extras, custom launchers, and all saved preferences; `unmanaged` excludes managed and ignored entries and launchers Omasync cannot manage; rows currently provided by mise have a `display_name` ending in `(mise)` while `name`, preferences, and aliases stay unchanged)
- `omasync list apps [defaults|catalog|user|all]` and `omasync list extras [launchers|plugins|themes|all]` (panel list views: `list apps` returns app and package rows only, keeping real TUI packages such as `neovim`, `btop`, and `lazygit` while excluding every `launcher:` row, plugin, and theme; `list extras` returns stock and web or TUI shortcuts under `launchers/web`, `launchers/tui`, or `launchers/system`, plugins under `["plugins"]`, and themes under `["themes"]`; native shortcuts from other apps or Steam are omitted from both lists while `omasync apps` keeps them; the CLI accepts `all` while the panel **Extras** tab exposes only **Launchers**, **Plugins**, and **Themes** views)
- `omasync apps install|remove NAME` (immediate operation for packages, `launcher:`, `plugin:`, or `theme:` targets; AUR fallback runs only on clean `"not found"` `pacman -Si` results with healthy sync DBs, and interactive AUR installs run an offline-safe RPC preflight warning if a package is absent)
- `omasync apps remember NAME install|remove|ignore|packages|aur|skip|forget [SCOPE]` (saved preference for future `setup` or `apply`; names resolve as in `apps install` and the real package name is saved; ambiguous and unknown names are refused, as is `remove` for a protected package, and only `aur` saves a name Omasync cannot find, so confirm with the user that it is an AUR package first; a package whose name is also Omasync's short name for another app, such as `emacs` for `omarchy-emacs`, can be saved only with `packages` or `aur`, unless shared settings already list it there and the choice is for a profile or `local`; `skip` applies to `plugin:` and `theme:` GitHub URL targets such as `plugin:https://github.com/example/clock`, saving `[plugins].skip` or `[themes].skip`; check scope before clearing)
- `omasync apps remember launcher:NAME install [SCOPE] [--icon existing|theme|default] [--icon-name NAME]` for an unmanaged or saved custom shortcut; icon options need `install`. Preview with `--dry-run --json`, which returns the resolved `launch_target` and `icon`, any `removed_icons` and `replaced_icons`, and a `review_token`; pass it back with `--expect-review` to refuse a save that changed since the review (custom launchers only)
- `omasync apps create [web|tui NAME TARGET [ICON [SCOPE [STYLE]]]]`
- `omasync defaults` (each default with `current`, `saved`, `scope`, and a `state` of `saved`, `changed`, `unsaved`, `unset`, `unknown`, or `unsupported`) and `omasync defaults save NAME|all [SCOPE]` (saves to the scope that already sets it, or `shared`; `--dry-run --json` returns the `changes` and a `review_token` for `--expect-review`)
- `omasync settings`, `omasync settings checks off|30m|1h|4h`, `omasync settings model ID`, and `omasync edit FILE`
- `omasync timer [status|enable|disable]` (the background timer's state; `disable` stops it and keeps the unit installed so `enable` works again; change it only when asked)

### Plugins and themes

- `omasync themes [list|all|unmanaged]` and `omasync plugins [list|all|unmanaged]` (inventory of configured and installed Git plugins or themes, with drift and unmanaged indicators; `--json` includes `url`, `pin`, `linked`, `removable`, and `active_theme` fields plus drift and unmanaged metadata)
- `omasync themes adopt [SCOPE]` and `omasync plugins adopt [SCOPE]` (save unmanaged Git-installed items into a scope; choose `skip` to save to local skip, or run noninteractively with an explicit scope and `--yes`)
- `omasync themes keep|skip|forget TARGET [SCOPE]` and `omasync plugins keep|skip|forget TARGET [SCOPE]` (save `[themes].install` or `[plugins].install`, save `.skip`, or clear the preference; default scope is `shared`; targets accept a GitHub HTTPS URL, an installed folder slug or plugin ID, or a configured theme slug, and ambiguous matches are refused)
- `omasync themes install|remove TARGET` and `omasync plugins install|remove TARGET` (install from a verified HTTPS GitHub URL into `~/.config/omarchy/themes/<slug>` or `~/.config/omarchy/plugins/<id>`, or safely remove an unambiguous Git-installed item through Omarchy; plugin installs with `--yes` need `--trust-plugins`)
- `omasync plugins install` and `omasync apps install plugin:...` enforce the same `--trust-plugins` confirmation gate as `apply`, `setup`, and `profile use`; theme installs never call `omarchy-theme-set` or change the active theme.

## Launchers and fresh setup

- Use `[launchers.omarchy]` for stock `install`, `remove`, and `ignore` preferences. Use desktop filenames without `.desktop`. Reserve stock names across layers. Custom shortcuts use `[[launchers.web]]` and `[[launchers.tui]]`.
- Browse **Extras → Launchers → Web**, **TUI**, or **System** for stock and custom shortcuts. System holds stock desktop launchers with names from their desktop files; filenames remain search aliases. **Apps → System → Appearance** holds fonts, cursors, icon packs, GTK themes, and theme media installed as packages, while Git themes stay under **Extras → Themes**. Omarchy's logo marks stock entries. **Plugins** and **Themes** are flat lists. Use keys 1–3 for Extras, 1–4 for Apps or Files, and `/` to search the active view.
- Review an unmanaged launcher's target, choose a scope and icon, and select **Keep installed**. **Existing** can capture a PNG for staging. Review it first. An icon choice updates a recognized installed shortcut immediately when its scope is in effect on this machine. Use **Change icon** on a saved launcher. Deleted saved icons appear as deletions in Files and are never staged automatically. Selecting a themed suggestion again restores the previous filter. **N/A** means the preview is unavailable. Launcher details show **Opens** with the redacted web URL, or the program name without arguments for TUI and System shortcuts, plus **Command found** for TUI and System shortcuts; removing a shortcut does not uninstall the app.
- Newer Omarchy installs include the `nodejs` package, and Arch's `bitwarden-cli` can require a conflicting Node.js LTS package. Omasync detects that conflict and offers Bitwarden's standalone binary through mise, which needs no system Node.js; keep `bitwarden-cli` in `apps.install`, not `apps.packages`, because pinning it in `apps.packages` disables the fallback.
- Hover over a scope or the profile header for its filename and over a Settings entry for the full path. **Clear preference** replaces the saved action in place. Check which inherited preference will take effect before clearing an override.
- Preview `[setup].remove_preinstalls` with `omasync setup --dry-run`. Cleanup requires interactive review and can remove custom shortcuts, icons, and packages. It is offered only on first setup, with no existing `local.toml` or `~/.local/state/omarchy/preinstalls-removed` marker and with the Omarchy helper available. Never run it during routine apply, profile changes, or sync.

## Setup tasks

- Profiles declare executable tasks under `[setup] run`, backed by an executable `~/.config/omasync/setup/NAME/install` script.
- Optional `packages` and `services` files in the task directory list required Arch packages and system service units, one per line. Prefer `apps.install` for packages.
- Review task files in a terminal before approving them. Scripts run as the normal user after package installs and may request `sudo`.
- Omasync rejects symlinks in task directories and refuses `--yes` when setup tasks are pending. `omasync plan` includes an advisory risk summary (`file`, `line`, `category` only—never raw script lines) for `network-fetch`, `privilege-escalation`, `shell-eval`, `env-hook`, and `service-control`, plus current on-disk `ExecStart` state for declared `.service` units.
- Successful runs record a fingerprint under `~/.local/state/omasync/`. Changed task files, missing packages, and inactive or disabled services put the task back in the plan.
- `plan`, `fetch`, `pull`, `restore`, `sync`, and `status` never execute task scripts.

## After an Omarchy update

1. Run `omasync audit` and `omarchy version`. Compare `~/.config/omasync/omarchy-baseline.json` against `omarchy pkg defaults`, the regional launcher list, `omarchy commands --json`, the shipped `config/omarchy/shell.json`, and `default/hypr/bindings/*.lua` under `$OMARCHY_PATH`. Check `omarchy menu keybindings --print` for binding conflicts.
2. Run `omasync apps unmanaged`. Separate bundled defaults, optional installers, dependencies, and packages the user explicitly configured in shared or profile settings.
3. Report added and removed defaults, replacements, conflicting overrides, changed setup steps, and cleanup candidates. Explain how each candidate is used before suggesting removal. Do not automatically drop packages, overwrite settings, or run scripts from downloaded config.
4. Validate Hyprland binding changes with `hyprctl reload` and `hyprctl configerrors`.
5. Only after review, run `omasync audit save` to advance the baseline.

## Maintaining the plugin itself

If the task involves modifying the Omasync plugin rather than personal dotfiles, resolve `~/.config/omarchy/plugins/braydonw.omasync`, read the `AGENTS.md` in that checkout, work in a separate worktree as it describes, and load the `omarchy` and `omarchy-make-plugin` skills. During an Omarchy update audit for the plugin, also review package mappings in `lib/apps.py` and `lib/app_catalog.py` against installed installer scripts and `default/omarchy/omarchy-menu.jsonc` (split packages, CLI agents, renamed commands, web apps, and native equivalents of custom widgets) and run the verification suite in `AGENTS.md`.

# Changelog

This project follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.15.0] - 2026-12-31

### Added

- Distinguished detached `HEAD` in `Repo.history()` with `sync: "detached"` (regardless of `origin` configuration), a muted **Detached** label and tooltip in `views/HistoryView.qml`, and `["back", "compare"]` action routing in `Dashboard.qml` so **Restore** is hidden when no branch is checked out.

### Changed

- Qualified restore documentation and in-panel Help copy to note that restoring requires an attached branch.

## [0.14.0] - 2026-12-30

### Added

- Added a dedicated `checks` job in `.github/workflows/tests.yml` running pinned `ruff==0.17.8` lint and format checks (`--line-length 105`) plus a tracked-file whitespace and conflict-marker check, and installed Qt 6 QML test packages on Python 3.14 with `QT_QPA_PLATFORM=offscreen` so the `qmltestrunner` suites run in CI (keeping the `quickshell` real-`FileView` test gracefully skipped when unavailable).
- Distinguished pure local-only repositories (no `origin` remote configured) in `Repo.history()` with `sync: "local"` and a muted **Local** label and tooltip in `views/HistoryView.qml`, while keeping **Outgoing** (`sync: "unpushed"`) for branches without an upstream when `origin` is configured.
- Added `"truncated"` reporting to `Repo.ignored_page()` search responses and inline `"Page X of Y+ (narrow search)"` status with tooltip when `_stream_ignored_matches()` hits its sliding lookahead limit.
- Added `"total"` counts to all paginated `Repo.browse_page()` and `Repo.ignored_page()` responses so **Files → Tracked**, **Untracked**, and **Ignored** display `Page X of Y` at the top of multi-page views.

### Changed

- Kept both previous and next pagination buttons visible on multi-page **Files** views, graying out the unavailable direction on the first and last pages while hiding both on single-page views.
- Refreshed `docs/screenshots/history.png` with invented data showcasing the current **Incoming**, **Outgoing**, and **Synced** history states and updated its alt text in `README.md`.

### Fixed

- Chained multi-argument QML `String.arg()` calls in `Dashboard.qml` and `components/AppFolderRow.qml` for compatibility with Qt 6.4 on Ubuntu 24.04.

## [0.13.0] - 2026-12-30

### Added

- Pacman sync database checks covering configured pacman sync databases (falling back to `core.db` and `extra.db`) in `omasync doctor` and package lookup failures, advising `omarchy-update` when databases are missing, empty, corrupt, or unreadable.
- Canonical `[plugins]` string syntax supporting optional `.git` and `@<40-hex-commit>` pins plus `[plugins].skip` overrides across shared, profile, and local layers, exact normalized `origin` matching, advisory pin drift reporting (`ahead`, `diverged`, `unavailable`) in `omasync plan` and `omasync doctor`, and explicit `--trust-plugins` confirmation for noninteractive plugin installs.
- Isolated pre-activation staging for both pinned and unpinned plugin installs on the same filesystem under `~/.config/omarchy/` (scrubbed protocol-locked clone, effective origin/rewrite verification, exact commit OID checkout, full symlink-tree rejection, manifest and registry/destination collision checks, `omarchy plugin validate`, atomic `renameat2(RENAME_NOREPLACE)` publish, and post-publish activation with recovery guidance that preserves existing checkouts).
- Advisory `[setup]` task risk summary in `snapshot()` and `plan()` scanning the exact hashed bytes for `network-fetch`, `privilege-escalation`, `shell-eval`, `env-hook`, and `service-control` without printing raw script lines, alongside on-disk `.service` unit `ExecStart` inspection labeled as current on-disk unit state.
- Optional reviewed AUR RPC preflight (`https://aur.archlinux.org/rpc/v5/info`, 5 s timeout, `%2B`-encoded, offline-safe) during interactive terminal `yay -Sa` installs to warn before continuing when a package is absent from AUR.
- Sync state indicators in `Repo.history()` (`sync: "synced" | "unpushed" | "unpulled"`) and `views/HistoryView.qml` distinguishing outgoing local checkpoints, fetched incoming remote checkpoints, and synced checkpoints in Git order, with `Dashboard.qml` offering **Compare with current** (diffing incoming commits forward from `HEAD`) and **Pull** for unpulled commits.

### Changed

- Updated both the curated-fallback and regular package lookup branches in `apps.command()` to classify `pacman -Si` (`LC_ALL=C`) exit status and stderr strictly, falling back to AUR only on an exact `"error: package '<pkg>' was not found"` match with empty stdout when configured sync databases are healthy and refusing ambiguous fallback on database or pacman errors.
- Guarded `omasync apply --yes` against silently installing unsandboxed plugins unless `--trust-plugins` is explicitly supplied, and kept `plugin-drift` plan rows strictly advisory.
- Documented optional `~/.gitignore` hygiene examples (`*.wants/`, editor swap/backup files, and Electron state directories) in `README.md` without silently hiding untracked files.

### Fixed

- Replaced buffered `git ls-files --others --exclude-standard --ignored -z` reading in **Files → Ignored** search (`Repo.ignored_page()`) with bounded streaming `_stream_ignored_matches()` so large ignored trees (> 8 MiB) no longer fail with `git output exceeded limit.`, keeping non-`.cache/` matches prioritized ahead of `.cache/` matches.
- Added a stdlib `tarfile` fallback (`_sync_db_tarfile_ok()`) when `bsdtar` is unavailable so zero-filled or corrupt pacman sync databases still fail closed.

## [0.12.0] - 2026-12-30

### Added

- Versioned ASCII-only `--panel` wire envelope (`v: 1`) in `bin/omasync` with strict byte budgets, explicit `truncated` / `omitted_bytes` metadata for string (`diff`, `compare`, `suggest`) and array (`history`, `apps`) payloads, fail-closed limits on confirmation and selection lists, partial-success `push_error` envelopes, and structured `{what, todo, details}` errors with `failure` fallback.
- `components/BoundedProcess.qml` using bounded `SplitParser` streaming, non-ASCII rejection, `FailedToStart` detection (`onRunningChanged` + `Qt.callLater` + startup watchdog), guarded `processId > 0` signalling, monotonic request IDs for exactly-once settlement (`cancelled`, `startup_failed`, `output_overflow`, `unknown_outcome`), and `non_cancellable()` backend boundaries (`SIGTERM` deferral + stderr `@omasync` events) so commits and writes cannot be marked cancelled while continuing in the background.
- Coalesced watch-only `FileView` (`preload: false`) in `Omasync.qml` paired with `bar.moduleWidgets("braydonw.omasync")` summary broadcasting across multi-monitor bars without spawning duplicate `status` processes.
- Background timer health check (`systemctl --user show omasync.timer omasync.service`) surfaced as a clickable 2 px warning banner on **Files → Changed** when background checks or local reminders are enabled and the timer/service is inactive (`omasync timer enable`), missing (`omasync setup`), or failed (`systemctl --user status`), while keeping **Settings → Synchronization** focused on **Check remote for updates** without calling `timer_status()` on `info`, a compact 2 px left-rule warning/error block in the panel, and a 600 ms anti-double-activation lockout on destructive confirmations (`restore`, `discard`, `untrack-ignore`, and warning-flagged pushes or pulls) without an auto-disarm timer.
- `omasync doctor --permissions` to report all tracked owner-only (`0600`) files with no truncation cap, while keeping `0600` notices out of default `omasync doctor` / **Check Repository** once reviewed files are committed (retaining preview warnings on new or modified `0600` files).

### Changed

- Separated `Dashboard.qml` read/browse requests (`readWorker`) from mutating operations (`mutationWorker`) so background refreshes queued during a mutation never discard `push_error`, `track_icon`, or failure responses, while preserving active errors (`keepError`) until dismissed, superseded, or reopened (`reopenPanel()`).
- Extended identity-tracked cursor restoration and missing-row recovery across all four panel tabs (**Files** `entry.name` including **Changed** via `summaryAboutToChange`, **Apps** `AppGroups.rowKey()`, **History** full commit OID `entry.id`, and **Settings** `(group, key, name)`) and across 5-minute `reopenPanel()` reloads.
- Replaced all `StdioCollector` blocks across `Omasync.qml`, `Dashboard.qml`, and `views/CheckpointView.qml` with `BoundedProcess`.

### Fixed

- `omasync tick` now exits cleanly (`0`) when another Omasync operation (such as a checkpoint or push) holds `~/.local/state/omasync/lock`, preventing `systemd` (`omasync.service`) from entering `failed` state during routine lock overlap.
- `timer_status()` now reads systemd's numeric `ExecMainStatus` when `Result=exit-code`, reporting specific failures such as `exit 1` instead of `(exit-code)`.

## [0.11.0] - 2026-12-30

### Added

- Backend-enforced reviewed-state tokens (`review_token` and `--expect-review`) binding previews to exact Git objects, destination tips, worktree digests, and `~/.gitignore` state across `pull`, `push`, `sync`, `restore`, `discard`, `ignore`, `unignore`, `untrack`, `untrack-ignore`, `checkpoint`, `commit`, `checkpoint-files`, and `checkpoint-push`.
- Unified credential and binary blob scanner (`lib/secret_scan.py`) using raw-byte streaming `git cat-file --batch` with `--no-replace-objects`, per-object (2 MiB) and aggregate (16 MiB) scan budgets, full outgoing-history scanning on push (including root commits, merge commits, deleted historical secrets, and differing `pushurl` targets), a validated `~/.config/omasync/icons/*.png` icon exception (size `<= 512 KiB`, valid PNG chunk framing and CRCs, zero `tEXt`/`iTXt`/`zTXt`/`eXIf` chunks), and explicit CLI overrides (`--allow-secrets`, `--allow-binary`).
- Three-state GitHub visibility gate on explicit `push`, `checkpoint-push`, and `sync` targeting `github.com`, blocking confirmed `PUBLIC` repositories unless `--allow-public` is passed and requiring explicit confirmation (`--allow-unknown-visibility`) for `INTERNAL` or unverified repositories.
- High-risk incoming path warnings (symlinks, gitlinks, executables, shell startup files, Git config, Omarchy hooks, and AI-agent instruction/config files), `.config/omarchy/shell.json` `braydonw.omasync` bar-widget guard, and owner-only (`0600`) permission notices on file rows, checkpoint previews, and `omasync doctor`.
- Bounded Wayland clipboard paste (`omasync paste`) wired into `components/Field.qml` (intercepting keyboard and middle-click paste while preserving native `TextInput` IME composition and selection), mouse Back/Forward folder navigation in the panel, and a dedicated [SECURITY.md](SECURITY.md) policy.

### Changed

- Hardened Git execution to strip all ambient `GIT_*` environment variables, protect non-default `[repository].path` directories under `$HOME` alongside `.dotfiles`, disable hooks (`core.hooksPath=/dev/null`) on read/fetch/merge/restore commands, enforce an offline positive transport allowlist on remote URLs, verify post-commit tree and complete parent lists after user hooks, and push exact reviewed commit OIDs guarded by `--force-with-lease` (`push.followTags=false`) with explicit upstream branch setup.
- Upgraded configuration, state, lock, backup, setup-task, launcher, catalog, and baseline I/O to trusted-root `dir_fd` / `O_NOFOLLOW` traversal and durable `dir_fd` atomic writes, and upgraded non-interactive subprocess execution to a `selectors`-based engine with separate stdout/stderr byte budgets and process-group cleanup.
- Framed untrusted diffs sent to OpenCode with `<<< BEGIN UNTRUSTED DIFF` / `<<< END UNTRUSTED DIFF` markers and updated **Create checkpoint** to show `Generating…` inline while OpenCode runs.
- Extended `components/Safe.js` and CLI `clean()` to neutralize `&`, C1 control characters, and Unicode bidirectional override characters.

### Fixed

- Fixed unbound inline panel previews (`pull`, `push`, `restore`, `checkpoint-push`, and `setup.checkout()` local conflict revalidation) so execution materializes only the reviewed commit OID and conflict set.
- Fixed `omasync push --dry-run` (and other structured previews) crashing terminal formatting with `KeyError: 'ready'` in `bin/omasync`.
- Fixed `Repo.commit()` index contamination when a staged or dirty file fails credential scanning by building and validating candidate state in a temporary `GIT_INDEX_FILE` before reconciling the real index.
- Fixed `Repo.restore()` to inspect and scan target blobs before mutating `$HOME` or the index, and added consistent `{id, ..., push_error}` partial-success reporting to `Repo.sync()`.

## [0.10.0] - 2026-12-29

### Changed

- Renamed the plugin, CLI, and agent skill from **Dotfiles** (`omarchy-dotfiles`, plugin ID `dotfiles`) to **Omasync** (`omasync`, plugin ID and panel IPC target `braydonw.omasync`, entrypoint `Omasync.qml`) to separate the tool cleanly from the `~/.dotfiles` bare Git repository.
- Moved Omasync's configuration directory to `~/.config/omasync/`, local state and backups to `~/.local/state/omasync/`, systemd user units to `omasync.service` and `omasync.timer`, and Bitwarden mise override to `~/.config/mise/conf.d/omasync-bitwarden.toml`, while keeping `~/.dotfiles` as the default bare Git repository path, retaining built-in sensitive-path protection for legacy `dotfiles` local files during migration, and documenting one-time migration steps in `README.md`.
- Updated `shell.bash` to provide interactive Bash tab completion for `omasync` only (including `changed` and `edit`), removing the `df` command wrapper, and avoided duplicating an existing `braydonw.omasync/shell.bash` source line in `~/.bashrc` during `omasync setup`.

## [0.9.1] - 2026-12-29

### Fixed

- Fixed OpenCode commit message generation failing with `429` free-tier refusals by replacing the agent-level `permissions` deny-all block in the sandboxed `opencode.json` with a top-level `tool.use` hard-deny policy, keeping all tool execution blocked while allowing free models to succeed.
- Added `--inter-hunk-context=0` to `dotfiles suggest` Git diffs so local `diff.interHunkContext` settings cannot leak unchanged lines between hunks.
- Reduced false-positive sensitive-change rejections in `lib/suggestion.py` by scanning added and deleted hunk content separately from diff headers, matching credential keywords only within single lines, avoiding false matches on long Unix file paths and generated commit subjects such as `Update token handling`, and preserving credential, email, and high-entropy secret checks.
- Expanded OpenCode catalog cold-start retries (~8 seconds total), distinguished catalog startup failures from catalogs with no free models, hardened JSON event and commit subject parsing (accepting balanced code fences and blank-line-separated bodies while rejecting ambiguous multiline output), and reported distinct errors for free-tier refusals, rate limits, unavailable models, subprocess failures, and invalid model output.
- Preserved typed commit messages while still displaying generation errors in **Create checkpoint** if the user starts typing before OpenCode finishes.

## [0.9.0] - 2026-12-29

### Added

- Automatic `omarchy-theme-set-icons` refresh at the end of `dotfiles apply` and `dotfiles setup` whenever custom `.svg` or `.svg.tpl` icon templates exist under `~/.config/omarchy/icons/`.
- Added an **Open .gitignore in editor** action button in **Files → Ignored**.

### Fixed

- Normalized blank lines when updating TOML sections in `lib/common.py`, kept newly inserted keys above trailing blank lines and following section comments, pruned empty sections when removing their last override (such as resetting `[checkpoints].model` to the default), wrote `version = 1` when `dotfiles setup` creates `local.toml`, and validated `version` in `local.toml`.

## [0.8.1] - 2026-12-29

### Changed

- Refreshed the README demo screenshots (`files.png`, `apps.png`, `help.png`, and `settings.png`) with sample data matching the current **Files → Changed**, **Apps → Custom** category folder view, updated **Apps help**, and default 30-minute remote check interval.
- Updated `README.md` to document the 5-minute panel state retention, the updated Apps indicator order and aligned App Details table, offline `yay`/`paru` AUR detection, explicit `version = 1` in profile examples, and uninstall instructions without managed keybindings.

## [0.8.0] - 2026-12-29

### Added

- Category folder navigation across all four **Apps** filters (**Custom**, **Omarchy**, **Available**, and **All**) aligned with Omarchy's Install menu, including **Web Apps** (**Built-In** and **Custom**), **AI** (**Desktop** and **CLI**), **TUI**, **Gaming**, and **System** (**Core**, **Fonts**, **Libraries**, and **Launchers**) subfolders.
- Read-only discovery of Omarchy's shipped `omarchy-menu.jsonc` Install entries in `lib/app_catalog.py`, surfacing curated packages such as Bitwarden, Slack, Notion, Cursor, Sublime Text, Vim, LM Studio, GitHub CLI, Minecraft, and Moonlight with safe synchronous installs via `omarchy-pkg-add-curated`.
- Preference provenance (`preference_scope` and `preference_scopes`) in `dotfiles apps --json` and the app details view, defaulting the scope selector to the owning scope and explaining when clearing an override reveals an inherited preference.
- Managed item counts on Apps folder rows, aligned key/value App Details metadata (`Status:`, `Category:`, `Type:`, `Package:`/`Launcher:`, `Source:`, `Saved:`), theme-yellow (`Commons.Color.warning`) `⚠` drift warnings, compact preference and AUR badges, two-line category and package subtitles in flat search results, an `Applies to:` scope selector placed directly above the app action bar, and a visual divider between immediate machine actions and saved preference actions.
- Optional early `omarchy remove preinstalls` prompt in `dotfiles setup` (before applying saved preferences, skipped when `~/.local/state/omarchy/preinstalls-removed` already exists) so fresh machines can start clean and re-add only desired preinstalls.
- Optional hostname prompt in `dotfiles setup` (showing the current static hostname and allowing you to keep it or set a new one via `hostnamectl`).
- Panel state retention for 5 minutes after closing (preserving the active tab, filter, folder path, search, and open app details with an in-place live refresh on reopen before resetting back to **Files → Changed** after 5 minutes idle).

### Changed

- Renamed the first two **Apps** filters to **Custom** (`dotfiles apps user`) and **Omarchy** (`dotfiles apps defaults`) so personal additions and preferences contrast clearly with Omarchy defaults. **Custom** now includes all saved **Keep installed** and **Keep removed** preferences alongside installed extras and custom launchers, including absent apps and managed Omarchy defaults, while keeping `dotfiles apps unmanaged` and `version = 1` TOML configuration unchanged.
- Saved `[apps]` and `[webapps]` lists now sort alphabetically and write one entry per line whenever a list has more than one entry, while preserving user ordering for order-sensitive lists such as `[setup].run`.
- Expanded offline AUR source detection to check `yay`'s local `completion.cache` and `paru`'s local cache alongside `.SRCINFO` and `aur.json`, keeping the **AUR** badge visible even when a configured AUR package is uninstalled.
- Separated the bundled `herdr` package, `launcher:Herdr`, and `ai-herdr-desktop`, kept `bitwarden` and `bitwarden-cli` independent, fixed detection for split/AppImage installers (`basecamp-cli`, `hey-cli`, `hermes-desktop`, `t3code-bin`, `xbox-cloud`, `microsoft`), and kept `omarchy-baseline.json` audit keys compatible.
- Added explicit `version = 1` headers to `examples/desktop.toml` and `examples/laptop.toml`, added `[webapps].install = []` to `examples/config.toml`, and documented auto-themed `.svg.tpl` icons for custom launchers in `README.md`.

### Removed

- Removed `[keybindings]` TOML management (`bindings.lua` marked block writes) so Hyprland shortcuts are managed directly in `~/.config/hypr/bindings.lua`.

## [0.7.0] - 2026-12-28

### Added

- **Tracked**, **Untracked**, and **Ignored** now share drill-down folder navigation with breadcrumb controls, `Esc` / `Backspace` to move up a folder, and folder-level ignore and unignore actions, including partial folders that mix tracked and untracked files.
- Automatic tree-order sorting for `~/.gitignore` under `# Global`, `# Home`, and `# Dotfiles` sections (folders first, then files, preserving `!` negations), while leaving files with custom `#` comments untouched.
- Support for checkpointing intent-to-add (`git add -N`) files in `checkpoint-files`.
- Sticky, clickable alerts for incoming commits distinguish ready pulls, uncommitted changes, diverged branches, unresolved conflicts, and blocked pulls. They update when the remote tip or pull state changes and clear after a successful pull.
- Local reminders open the Dotfiles panel when clicked.

### Changed

- **Push**, **Pull**, and **Restore checkpoint** now preview changes and confirm inline in the panel instead of opening a terminal. Already up-to-date pushes and pulls report status inline without a confirmation prompt.
- `dotfiles push --dry-run`, `dotfiles pull --dry-run`, `dotfiles sync --dry-run`, and `dotfiles restore HASH --dry-run` now return structured action previews (including the branch, commit count, and files to fast-forward or restore) without modifying local files or remotes.
- Remote checks default to every 30 minutes when the user timer is installed and `origin` exists. Settings and the CLI save the interval in shared `config.toml`. Profile and local overrides still take precedence.
- Setup describes the effective fetch interval when offering the timer and no longer writes a local interval. The bar explains when local changes block a pull.
- Reminders for uncommitted changes and unpushed commits stay visible until clicked, dismissed, disabled, or resolved. Each reminder clears independently and appears once while the work remains pending.
- When Settings adds a missing `[sync]` section, it places it before notifications and custom launchers. The example explains the two local reminder delays and where new launchers go.
- Renamed the **Changes** filter to **Changed** so all four Files filters (**Changed**, **Tracked**, **Untracked**, and **Ignored**) match.
- **Changed**, **Tracked**, **Untracked**, and **Ignored** now sort folders first, then files, in case-insensitive alphabetical order.
- Searching in **Ignored** prioritizes matching folders and non-cache paths ahead of `.cache/` matches.
- `Repo.prepare()` replaces Git's default C boilerplate comment in `.dotfiles/info/exclude` with a short description of local excludes.
- Unwrapped Markdown paragraphs and list items in `README.md`, `CHANGELOG.md`, `AGENTS.md`, and `docs/ROADMAP.md` so single newlines do not create jagged line breaks in Markdown editors.

## [0.6.0] - 2026-12-27

### Added

- **Untracked** and **Ignored** now discover top-level dotfiles and the contents of dotfolders throughout your home directory. Use Git ignore rules to exclude whole folders or individual files from Untracked.
- Press `A` in checkpoint review to select or deselect all changes.

### Changed

- Press `G` instead of Ctrl + G to request a commit message from OpenCode.

## [0.5.0] - 2026-12-27

### Added

- Profiles can list private setup tasks under `[setup] run`. Review them in the terminal before they run after package installation. Changed task files, missing packages, and inactive or disabled services put tasks back in the plan.
- Doctor validates the active profile's task files without running them.

### Changed

- Track `~/.config/omarchy/shell.json` directly to share a bar layout. Switching profiles leaves it in place.
- Files shows Git changes. Differences in local settings no longer block sync.
- Edit profiles and run setup from **Settings → Maintenance**.
- Added space above the commit message and between Settings and Help sections.
- Git metadata under `~/.dotfiles/` is protected. You can still checkpoint staged removals of files previously tracked there.

### Removed

- Configuration templates, `[bar]` rules, `capture`, and `migrate`. Dotfiles no longer writes Superwhisper preferences.

## [0.4.0] - 2026-12-27

### Added

- Review individual files before a checkpoint. Unselected staged changes stay staged. Blank messages get a local subject without a timestamp.
- Press `C` for review or Ctrl + G to request an editable subject immediately. Choose a free OpenCode model in Settings. Only an explicit request sends selected changes. Dotfiles checks for sensitive or binary content before sending. If OpenCode rate-limits a request, you can still write a message or leave it blank for a local summary.
- Use Ctrl + Enter to save locally or Ctrl + Shift + Enter to create and push. A rejected push leaves the checkpoint in local history.
- Press `?` for filter definitions and shortcuts. Files help explains the bar icons.
- Untrack and ignore keeps the local copy. Unignore handles nested files without exposing the other files in an ignored folder.

### Changed

- Files opens on Changes with Checkpoint, Push, Pull, and Fetch. Sync stays in the CLI. History handles comparison and restore. Machine profiles now live in Settings.
- Untracked and Ignored list individual files. Search covers all pages and skips empty folders.
- Apps opens on My apps. Package and launcher metadata identify Desktop, Web app, Terminal, CLI, System, and Other separately from the source.
- Setup reads the hostname from the OS and omits the default repository path. Remote checks remain off by default.

## [0.3.1] - 2026-12-23

### Changed

- All six tabs now use compact action icons. Hover over an icon or highlight it with Tab and the arrow keys to see the same action name.
- Tooltips explain Git counts, file status, filters, and app preferences. Hover over a shortened name to read it in full.
- Apps now lists Preview changes, Review and apply, then Create launcher.

### Fixed

- Shift + Tab goes directly to the last action from the list. Enter in the checkpoint prompt respects the selected action, including Cancel.

## [0.3.0] - 2026-12-23

### Added

- The GitHub repository picker now offers browser sign-in. You can also connect an existing repository with a fine-grained token and the desktop keyring.
- SSH setup detects Bitwarden Desktop on Arch, opens it when needed, and lets you retry the agent check or switch to HTTPS.
- When Arch's Bitwarden CLI requires a conflicting Node.js version, Dotfiles offers Bitwarden's standalone build through mise.
- If a package install fails in setup or apply, retry, skip, or ignore the app locally without restarting the wizard.

## [0.2.1] - 2026-12-23

### Fixed

- The setup wizard now shows its interactive menus in the terminal. Previously, **Connect a repository** could open a blank window while waiting for input.

## [0.2.0] - 2026-12-23

### Added

- Create and capture custom HTTPS web apps and terminal launchers from Apps or the CLI.
- Save launcher definitions and PNG icons across machines, override them by profile, or keep them local. Look up a favicon when creating a web app.
- Preview missing or changed launchers, restore them with Omarchy, and back up replaced files. Unsupported launcher commands stay protected.

## [0.1.0] - 2026-12-23

### Added

- An Omarchy bar widget with Git status indicators and a keyboard-driven panel.
- A `dotfiles` CLI and setup wizard for new or existing bare Git repositories.
- File selection, diffs, staging, checkpoints, fast-forward pulls, and restores that preserve later history.
- Shared, profile, and local TOML settings for apps, keybindings, and bar layouts. Superwhisper microphone preferences stay on each machine.
- An app inventory with Omarchy defaults, curated installers, user apps, and saved installation preferences.
- Optional systemd checks and notifications. Background fetches require permission on each machine.
- An audit command and maintenance skill for reviewing Omarchy updates.

[Unreleased]: https://github.com/braydonw/omasync/compare/v0.15.0...HEAD
[0.15.0]: https://github.com/braydonw/omasync/compare/v0.14.0...v0.15.0
[0.14.0]: https://github.com/braydonw/omasync/compare/v0.13.0...v0.14.0
[0.13.0]: https://github.com/braydonw/omasync/compare/v0.12.0...v0.13.0
[0.12.0]: https://github.com/braydonw/omasync/compare/v0.11.0...v0.12.0
[0.11.0]: https://github.com/braydonw/omasync/compare/v0.10.0...v0.11.0
[0.10.0]: https://github.com/braydonw/omasync/compare/v0.9.1...v0.10.0
[0.9.1]: https://github.com/braydonw/omasync/compare/v0.9.0...v0.9.1
[0.9.0]: https://github.com/braydonw/omasync/compare/v0.8.1...v0.9.0
[0.8.1]: https://github.com/braydonw/omasync/compare/v0.8.0...v0.8.1
[0.8.0]: https://github.com/braydonw/omasync/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/braydonw/omasync/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/braydonw/omasync/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/braydonw/omasync/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/braydonw/omasync/compare/v0.3.1...v0.4.0
[0.3.1]: https://github.com/braydonw/omasync/compare/v0.3.0...v0.3.1
[0.3.0]: https://github.com/braydonw/omasync/compare/v0.2.1...v0.3.0
[0.2.1]: https://github.com/braydonw/omasync/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/braydonw/omasync/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/braydonw/omasync/tree/v0.1.0

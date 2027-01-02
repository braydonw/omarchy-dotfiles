# Changelog

This project follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.20.0] - 2027-01-02

### Added

- `omasync help COMMAND`, `omasync COMMAND --help`, and `-h` explain every command and its options, including what `omasync doctor` checks. `omasync help` now groups commands by task with a short description of each.
- `omasync version`, `--version`, and `-V` print the version, and the branch when it is not `main`.
- `omasync timer disable` stops background checks and keeps the timer installed, so `omasync timer enable` works again.
- `omasync files --search TEXT` lists only paths that contain the text, in any view.
- `omasync doctor` reports a missing, stopped, or failing background timer when remote checks or reminders are on.
- Bash completion covers subcommands, scopes, profiles, and the options each command accepts.

### Changed

- `omasync timer` prints readable text instead of JSON. `--json` output is unchanged.
- Options must be written in full. Abbreviations such as `--js` are refused.

### Fixed

- `omasync files changed FOLDER` and `omasync files tracked FOLDER` list only that folder instead of every file, and every view reports a folder that does not exist.
- `omasync edit FILE --dry-run` no longer opens the editor.
- `--dry-run` rejects unknown commands and invalid arguments, and commands that only read show their usual output.
- Missing or extra arguments show how to use the command instead of `list index out of range` or being ignored. Before, `omasync apply PROFILE EXTRA` still switched profiles.
- `--staged`, `--expect-review`, `--permissions`, and `--icon` are refused by commands that would ignore them. Before, `omasync checkpoint-files --staged` committed unstaged changes.
- `--dry-run` previews for `add`, `stage`, and `unstage` check the files and return a review token.
- The timer warning in Files and `omasync status` also appears when only reminders about default apps need the timer. These are on unless `default_changes = false`.
- `omasync profile` and `omasync audit` work while another operation is running.
- Bash completion no longer suggests command names where a file name belongs.

## [0.19.5] - 2027-01-02

### Changed

- Confirming a reviewed `pull`, `push`, or `sync` with `--expect-review` now fetches from `origin` again, as `checkpoint-push` already did. If a new commit arrived after the preview, `pull` refuses and asks for a new preview instead of applying the older commit.
- Previews of `pull`, `push`, `sync`, and `checkpoint-push` now work while another Omasync operation is running, like other previews.

### Fixed

- `--dry-run` for `pull`, `push`, `sync`, and `checkpoint-push` no longer saves the results of its fetch. It used to update remote-tracking refs, set the branch's upstream, and write `network.json` and `status.json`. Use **Fetch** or `omasync fetch` to update the saved remote state.
- `--dry-run` for `checkpoint`, `commit`, `checkpoint-files`, `checkpoint-push`, and `sync` no longer leaves the contents of edited files in the repository's object store.

## [0.19.4] - 2027-01-02

### Fixed

- `omasync apps remember NAME install` no longer saves a package whose name Omasync reads as another app, such as `emacs` for `omarchy-emacs`, which made the plan install the other app. It now refuses and points to `packages`, or to `aur` for an AUR package, in the scope you chose. **Keep installed** in the panel shows the same message. `remove` and `ignore` also refuse such a name on this machine when only the active profile lists it under `packages` or `aur`.
- Saving such a package under `packages` or `aur` replaces the wrong `install` entry from an older version, and saving it under `install` in a profile or on this machine keeps its meaning after the shared entry is cleared.
- Ignoring such a package after its installer fails no longer stops `apply` or ignores the other app. Omasync says why it cannot be ignored and asks again.
- `omasync apps remember NAME forget` accepts the displayed name of such a package. When nothing is saved for it in that scope, Omasync says so instead of clearing the other app's choice.
- A settings file that lists such a package under both `install` and `packages` or `aur` no longer overrides the choice for the other app.

## [0.19.3] - 2027-01-02

### Fixed

- For development, the tests for slow secret-scan patterns no longer fail on a busy machine. They compare CPU time as the input grows, or check that the scan is skipped, instead of using wall-clock limits.

## [0.19.2] - 2027-01-02

### Fixed

- `omasync apps remember NAME remove` refuses protected packages, such as `git`, and installed packages that provide one, such as `yay-bin`. Before, it reported success but the package was never removed. `omasync plan` and `omasync apply` now list a removal that is already saved for one, and how to clear it.

## [0.19.1] - 2027-01-02

### Changed

- `AGENTS.md` now asks agents to credit every model that worked on a pull request as a co-author of its squash commit on `main`.

### Fixed

- App resolution no longer lets a resolved package provider fuzzy-match an unrelated alias or shortcut, preserves catalog eligibility checks and removal protection for packages that provide protected names, allows removing installed dependency packages, and lets `apps remember NAME packages` fall back to an exact repository package when the resolved app is not in a repository.
- `apps remember NAME install` no longer saves a package provider under a name that `apps.install` reads as another app, such as `emacs` for `omarchy-emacs`. It points to `apps remember NAME packages` instead, `remove` and `ignore` refuse such names unless a shared pin keeps them exact, and `forget` no longer clears the other app.
- With a broken pacman sync database, lowercase package names that match a shortcut display name, defaults provided locally by another release, and `forget` for unsaved defaults are refused instead of guessed, while clearing a saved entry by its displayed name still works.
- Package category fallback in `classify_package` now uses the resolved provider name for system package families and heuristic categories.
- `apps remember launcher:... --dry-run` now validates stock launcher names and `--expect-review` tokens identically to the real command for both stock and custom launchers.
- `scripts/live` now snapshots the live target once in `toggle`, rolls back or keeps the reset target safely if updating secondary links fails, cleans up temporary symlinks on failed link replacement, and changes to `/` before background resets so deleting an active preview worktree does not leave it with a removed working directory. Its failure notification now says the preview did not end cleanly, because the plugin may already be back on the main checkout.
- `scripts/tag-version` now checks existing tags via `commits/refs/tags/$tag` instead of `commits/tags/$tag`, so rerunning the `main` tagging job succeeds cleanly.

## [0.19.0] - 2027-01-02

### Added

- Grouped checkpoint review (`Shift + G` or the **Group changes** button in checkpoint review, and `omasync suggest --groups -- FILE ...` in the CLI) asks the configured free OpenCode model to split selected changes into coherent file groups with editable commit subjects, then steps through one reviewed group at a time (`Group k of N`) with circled per-row group badges (`①`, `②`, …), inline `Not sent · …` badges placed directly below the current group, **Create checkpoint**, **Skip group**, **Create and push** on the final group, and two-step **Exit grouping** (`Esc` / **Cancel** / header toggle) that keeps you in checkpoint review with your remaining selection restored.
- Message and group generation keep running in the background if the panel is closed and stay ready when reopened within the 5-minute idle reset window.
- Per-file pre-scan and water-filling 24 KiB diff budgeting for grouped suggestions exclude sensitive, binary, oversized, and partially staged files locally (`not_sent`) without sending their names or contents online, detect files edited after grouping so you can recheck stale messages, tighten sensitive-path and rename/copy origin checks across both single and grouped suggestions, and recommend DeepSeek V4.1 Flash in Settings (with the active model's friendly Settings name) when grouping fails on another free model.
- `omasync checkpoint --staged` and `omasync commit --staged` now accept partially staged files (such as hunks staged with `git add -p` or `lazygit`), committing only the staged index entries with full secret, binary, and review-token verification while leaving unstaged worktree edits intact. Whole-file checkpoints continue to reject partially staged files.

## [0.18.0] - 2027-01-01

### Added

- For development, `scripts/look.py` renders and checks the bar widget and popup panel completely offscreen using deterministic stock theme and language defaults, without opening floating windows on the live desktop or reading personal dotfiles.

### Changed

- Test runs and verification now strip live Wayland, X11, Hyprland, D-Bus, runtime socket, and ambient Git variables across the test suite and use `scripts/look.py` instead of `omarchy agent look plugin`, keeping background checks isolated while working on other branches or worktrees.

## [0.17.0] - 2027-01-01

### Added

- The panel header shows the Omasync version, or the branch name when it runs from a development branch. `omasync status --json` reports both under `omasync`.
- For development, `scripts/live toggle` keeps running while a preview is live and goes back to the main checkout when it stops. A notification says when a preview starts and ends.

### Changed

- The README explains how to reload a linked checkout.
- Every change merged into `main` has its own version, so the version in the panel, README, and changelog matches what an update installs.

## [0.16.0] - 2027-01-01

### Added

- **Extras** sits between **Apps** and **History**. Browse stock and custom shortcuts together in **Launchers → Web**, **TUI**, or **System**, or open **Plugins** and **Themes** for flat lists. Apps and Extras keep separate navigation and selection state.
- `omasync list apps defaults|catalog|user|all` and `omasync list extras launchers|plugins|themes|all` split the inventory for scripts and the panel. The combined Extras view is CLI-only. `omasync apps` retains the full inventory and ranks plugins and themes alongside managed apps. JSON rows include `preference_actions` for each scope and launcher `launch_target` plus `launch_found` for TUI and System shortcuts.
- Save stock shortcut names in `[launchers.omarchy]` with `install`, `remove`, or `ignore`. It replaces `[webapps]`, which is now an unknown section. Omasync restores individual shortcuts and rejects conflicting stock and custom names across layers. Stock desktop launchers such as the terminal, browser, and editor appear under **Extras → Launchers → System** with display names from their desktop files while staying searchable by filename.
- Adopt unmanaged web and TUI shortcuts with **Keep installed**. Choose **Existing**, **Themed**, or **Default**, search built-in and user icon sets, and preview the result. The CLI accepts `--icon` and `--icon-name`. An icon choice updates a recognized installed shortcut immediately when its scope is in effect on this machine.
- **Change icon** on saved web and TUI launchers, in the panel and through `apps remember --icon`, without clearing the preference.
- Manage GitHub themes through `[themes].install` and `[themes].skip`, with optional commit pins. Installs never activate themes. Unpinned themes track the default branch with fast-forward pulls, and pinned themes use a detached checkout.
- Use `omasync plugins` and `omasync themes` to list, adopt, keep, skip, forget, install, or remove items. Preview changes with `--dry-run`. The existing `apps` commands also accept `plugin:` and `theme:` targets.
- `plan` and `doctor` report unmanaged Git installs and drift from pinned commits. Plans also warn about theme folder collisions. Extras identifies active themes, linked checkouts, unsupported remotes, and duplicate origins.
- Launcher details show **Opens** and **Command found**, plus a note that removing a TUI or System shortcut does not uninstall the app. **Opens** omits URL credentials, query strings, fragments, and command arguments.
- Open a checkpoint in **History** to browse the files it changed and view each file's diff. `omasync show HASH [FILE]` does the same in the terminal, with JSON output and Bash completion.
- Optional `[setup].remove_preinstalls` offers interactive cleanup before first-time installation. `omasync setup --dry-run` reports eligibility and warns about affected custom shortcuts, icons, and packages.
- **Settings → Default apps** and `omasync defaults` compare Omarchy's default browser, terminal, editor, dictation app, and agent with your settings and save a changed one in one step. A reminder appears once when a default changes on a machine. Set `[notifications].default_changes = false` to turn it off.
- Search, commit message, and icon name boxes have a button that clears the text.
- Preview a saved preference with `omasync apps remember NAME ACTION --dry-run`. Previews of custom launcher preferences and saved defaults return a review token, and `--expect-review` refuses the save if anything changed since.
- `omasync plan` and **Preview changes** say that nothing has changed yet and how to apply the plan. The panel offers **Review and apply** right there.
- `examples/local.toml` shows the settings that stay on one machine. Setup does not copy it.
- For development, `scripts/live` runs the plugin, CLI, and skill from a chosen Git worktree and switches back. Pull requests now have version and title checks.
- Transparent pixel-art Omasync wordmark (`docs/brand/omasync-wordmark.png` and `.svg`) in the Miasma palette for the README header.

### Changed

- Refreshed the README screenshots in the Miasma theme using sample data and added `extras.png`.
- **Apps** keeps packages, including TUI programs. Agent and system shortcuts show friendly names and remain searchable by filename. **Fonts** becomes **Appearance** under **Apps → System**, holding fonts, cursors, icon packs, GTK themes, and theme media installed as packages. Updated badges, scope tooltips, and Help explain AUR packages, stock and unmanaged shortcuts, file permissions, and checkpoint sync status.
- Apps and Extras lists omit unmanageable native shortcuts created by other apps or Steam, including hidden protocol handlers; `omasync apps` keeps them for scripts. Rows currently provided by mise end in `(mise)` without changing package names, saved preferences, or search by the plain name.
- The **Omarchy** filter under Apps is now **Defaults**, matching `omasync list apps defaults`.
- App names now come from Omarchy's menu, then the app's own desktop file, then the package name, instead of a list built into Omasync, so they follow Omarchy's renames. When two apps share a name, the one from Arch's repositories ends in `(pacman)`. Installers that are missing from Omarchy's menu and only run as a step of other installers, such as the 32-bit graphics drivers, are no longer listed.
- First setup offers to remove Omarchy's preinstalled apps only when `[setup].remove_preinstalls = true`. It used to ask whenever they had not been removed yet.
- Unknown sections in `local.toml` now fail validation, as they already did in shared and profile files.
- `examples/config.toml` explains setup tasks and lists every `[defaults]` key.
- New config sections follow one documented order, and launcher edits stay in place instead of moving to the end of the file. Omasync never reorders existing sections. New `[defaults]` keys are added in alphabetical order.
- **Settings files** in Settings replaces the separate entries for the shared, profile, and local files, and **Checkpoints and sync** groups the commit message model with remote checks.
- `omasync apps remember` resolves names the same way as `apps install` and saves the real package name. It refuses names that match more than one item, names that several packages provide, and names it cannot find, unless you save them with `aur`.
- `omasync apps unmanaged` lists only launchers that Omasync can manage.
- The README no longer covers migrating from the `dotfiles` plugin (`v0.9.x` and earlier).
- **Clear preference** replaces the saved action in place, using its icon and a warning color. Scope selectors show filenames on hover, and Settings tooltips show full paths.
- Plugin and theme installs verify origins, commits, and staged trees before publishing without overwriting existing folders. Noninteractive plugin installs require both `--yes` and `--trust-plugins`, including direct installs.
- Removal rechecks identity and local Git state after confirmation, protects active themes, linked checkouts, and unpublished work, and leaves saved preferences intact. Unsupported or ambiguous Git origins stay out of reports and previews.
- Stock launcher, plugin, and theme preference edits back up files and preserve surrounding TOML. Stock launcher, plugin, and theme writes reject rendered files of 512,000 bytes or more. Plugin and theme previews validate merged layers and preserve same-scope pins. Bulk plugin and theme edits roll back on write failure.
- Bash completion now covers inventory views, launcher types, and plugin and theme commands. The panel supports bounded inventory responses and read-only setup previews. Live plugin and theme adoption, installation, and removal require a terminal.

### Fixed

- Fixed checkpoint-and-push confirmations and inherited preference notes on Qt versions that require chained string substitutions.
- `omasync diff` and `omasync compare` now leave out protected files when given a folder path, and protected files whose names hold line breaks or invalid characters no longer slip past the filter.
- **Ignored** now shows the matching rule for file names that are not valid UTF-8, and ignoring a folder refuses tracked files whose names cannot be written as ignore rules.
- Changing a setting keeps the comment beside its value and the file's line endings.
- `omasync plan` no longer lists a default editor or agent as pending forever when Omarchy reports it under another accepted name, such as `zeditor` for `zed`.
- Installing an Omarchy default listed by a name that another package provides, such as `nvim` from `neovim`, now uses the Arch package instead of the AUR.
- Saved choices for a default and the package that provides it, such as `nvim` and `neovim`, now count as one. The latest settings layer wins, and `omasync plan` refuses different choices in the same file.
- Launcher changes no longer fail when `update-desktop-database` is missing.
- Leaving an item while a preview is loading no longer brings its confirmation back.
- `apps install` and `apps remove` resolve a name that another package provides, and a package with exactly the typed name wins over a shortcut or a looser search match.
- `apps install` and `apps remove` no longer pick a shortcut that Omasync cannot manage over a package with the same name.
- Bash completion now offers `timer`, `timer status`, and `timer enable`.
- CLI commands match the app name shown in the panel first and refuse names that match more than one item.
- Clearing a launcher, changing its icon, or uninstalling it no longer leaves unused PNGs behind. Omasync backs them up, lists them in previews, keeps any still in use, removes the saved icons folder when it ends up empty, and refuses to replace an installed icon that another launcher uses.
- Launcher creation now directs users to **Keep installed** when a shortcut already exists.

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

[Unreleased]: https://github.com/braydonw/omasync/compare/v0.20.0...HEAD
[0.20.0]: https://github.com/braydonw/omasync/compare/v0.19.5...v0.20.0
[0.19.5]: https://github.com/braydonw/omasync/compare/v0.19.4...v0.19.5
[0.19.4]: https://github.com/braydonw/omasync/compare/v0.19.3...v0.19.4
[0.19.3]: https://github.com/braydonw/omasync/compare/v0.19.2...v0.19.3
[0.19.2]: https://github.com/braydonw/omasync/compare/v0.19.1...v0.19.2
[0.19.1]: https://github.com/braydonw/omasync/compare/v0.19.0...v0.19.1
[0.19.0]: https://github.com/braydonw/omasync/compare/v0.18.0...v0.19.0
[0.18.0]: https://github.com/braydonw/omasync/compare/v0.17.0...v0.18.0
[0.17.0]: https://github.com/braydonw/omasync/compare/v0.16.0...v0.17.0
[0.16.0]: https://github.com/braydonw/omasync/compare/v0.15.0...v0.16.0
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

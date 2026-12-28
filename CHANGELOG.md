# Changelog

This project follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and [Semantic Versioning](https://semver.org/).

## [Unreleased]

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

[Unreleased]: https://github.com/braydonw/omarchy-dotfiles/compare/v0.7.0...HEAD
[0.7.0]: https://github.com/braydonw/omarchy-dotfiles/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/braydonw/omarchy-dotfiles/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/braydonw/omarchy-dotfiles/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/braydonw/omarchy-dotfiles/compare/v0.3.1...v0.4.0
[0.3.1]: https://github.com/braydonw/omarchy-dotfiles/compare/v0.3.0...v0.3.1
[0.3.0]: https://github.com/braydonw/omarchy-dotfiles/compare/v0.2.1...v0.3.0
[0.2.1]: https://github.com/braydonw/omarchy-dotfiles/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/braydonw/omarchy-dotfiles/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/braydonw/omarchy-dotfiles/tree/v0.1.0

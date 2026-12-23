# Changelog

This project follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/)
and [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.2.3] - 2026-12-23

### Changed

- All six tabs now use compact action icons. Hover over an icon or highlight
  it with Tab and the arrow keys to see the same action name.
- Tooltips explain Git counts, file status, filters and app preferences.
  Hover over a shortened name to read it in full.
- Apps now lists Preview changes, Review and apply, then Create launcher.

### Fixed

- Shift + Tab goes directly to the last action from the list. Enter in the
  checkpoint prompt respects the selected action, including Cancel.

## [0.2.2] - 2026-12-23

### Fixed

- The GitHub repository picker now offers browser sign-in. You can also
  connect an existing repository with a fine-grained token and the desktop keyring.
- SSH setup detects Bitwarden Desktop on Arch, opens it when needed and
  lets you retry the agent check or switch to HTTPS.
- When Arch's Bitwarden CLI requires a conflicting Node.js version, Dotfiles
  offers Bitwarden's standalone build through mise.
- If a package install fails in setup or apply, retry, skip, or ignore the
  app locally without restarting the wizard.

## [0.2.1] - 2026-12-23

### Fixed

- The setup wizard now shows its interactive menus in the terminal. Previously,
  **Connect a repository** could open a blank window while waiting for input.

## [0.2.0] - 2026-12-23

### Added

- Create and capture custom HTTPS web apps and terminal launchers from Apps or the CLI.
- Save launcher definitions and PNG icons across machines, override them by
  profile or keep them local. Look up a favicon when creating a web app.
- Preview missing or changed launchers, restore them with Omarchy and back
  up replaced files. Unsupported launcher commands stay protected.

## [0.1.0] - 2026-12-23

### Added

- An Omarchy bar widget with Git status indicators and a keyboard-driven panel.
- A `dotfiles` CLI and setup wizard for new or existing bare Git repositories.
- File selection, diffs, staging, checkpoints, fast-forward pulls and restores
  that preserve later history.
- Shared, profile and local TOML settings for apps, keybindings and bar layouts.
  Superwhisper microphone preferences stay on each machine.
- An app inventory with Omarchy defaults, curated installers, user apps and
  saved installation preferences.
- Optional systemd checks and notifications. Background fetches require
  permission on each machine.
- An audit command and maintenance skill for reviewing Omarchy updates.

[Unreleased]: https://github.com/braydonw/omarchy-dotfiles/compare/v0.2.3...HEAD
[0.2.3]: https://github.com/braydonw/omarchy-dotfiles/compare/v0.2.2...v0.2.3
[0.2.2]: https://github.com/braydonw/omarchy-dotfiles/compare/v0.2.1...v0.2.2
[0.2.1]: https://github.com/braydonw/omarchy-dotfiles/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/braydonw/omarchy-dotfiles/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/braydonw/omarchy-dotfiles/tree/v0.1.0

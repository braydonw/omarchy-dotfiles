---
name: dotfiles
description: Manage personal dotfiles, the ~/.dotfiles bare Git repository, machine profiles, Omarchy app preferences, setup tasks, and Omarchy update audits with the dotfiles CLI. Use when tracking, ignoring, diffing, checkpointing, syncing, or restoring home configs, switching profiles, managing apps, or auditing an Omarchy update.
---

# Dotfiles for Omarchy

Dotfiles manages a bare Git repository (`~/.dotfiles` by default) with `$HOME` as its work tree. All file paths passed to `dotfiles` are relative to `$HOME` and work from any directory.

## Orient first

Run these read-only commands before making changes:

```sh
dotfiles status --json
dotfiles doctor
dotfiles validate
dotfiles plan --json
```

- Shared configuration lives in `~/.config/dotfiles/`. Machine-local settings live in `~/.config/dotfiles/local.toml`, and local state and backups live in `~/.local/state/dotfiles/` (backups under `~/.local/state/dotfiles/backups/`).
- Configuration merges shared, profile, and local layers in that order. Local settings win.
- `dotfiles doctor` checks required commands, upstream and conflict state, the last network error, sensitive tracked paths, broken symlinks, and configuration validity without modifying files.

## Safety rules

- Never stage the whole home directory, force-push, or reset the `$HOME` work tree.
- Never dump credential files, and keep secrets, backups, and machine identifiers out of public repos, screenshots, and reports.
- Keep `local.toml`, `~/.local/state/dotfiles/`, and the plugin checkout outside the Git index.
- Preview mutating commands with `--dry-run`. Review before passing `--yes`, running package transactions, pushing, or running destructive commands (`discard`, `restore`, `audit save`).
- Never run `dotfiles suggest` unless the user explicitly asks to send the selected diff to the free OpenCode model. Check `dotfiles models` for free choices. Model selection stays local.
- Pulls are fast-forward only. On branch divergence, show both sides and agree on an integration plan first.
- Preserve the existing user timer state and remote interval unless asked to change them. With the timer installed, local checks run every two minutes and `origin` is fetched every 30 minutes by default. Fetches never apply changes.
- `dotfiles settings checks off|30m|1h|4h` writes `[sync].check_interval` in shared `config.toml`. Profile and local overrides win. Compare `checks` (effective) and `sharedChecks` in `dotfiles settings --json`. The timer reads pulled preferences on its next tick.
- Sticky remote alerts open the panel. They distinguish safe fast-forwards, tracked edits, divergence, existing conflicts, and other pull blockers. Use `remote_changes = false` under `[notifications]` to silence remote alerts while keeping fetches.
- Keep `[sync]` and `[notifications]` together above appended custom launchers. Setup copies the example only when the shared config is missing. Its sticky local reminders use `uncommitted_after = "24h"` and `unpushed_after = "4h"` under `[notifications]`. Each works independently of remote checks, clears when resolved, and can be disabled with `"off"`.
- Track `~/.config/omarchy/shell.json` directly to share a bar layout; profile switches leave it untouched. Keep microphone preferences local.

## CLI reference

Common flags: `--json` (structured output), `--dry-run` (preview without changes), `--staged` (staged-only checkpoint), and `--yes` (noninteractive confirmation after review).

### Files and history

- `dotfiles files [changed|tracked|ignored|untracked] [folder]` (folders-first alphabetical order; Tracked, Untracked, and Ignored support folder drill-down in the panel)
- `dotfiles diff [FILE]`
- `dotfiles history [FILE]` and `dotfiles compare HASH [FILE]`
- `dotfiles add|stage|unstage|untrack|untrack-ignore|ignore|unignore|discard PATH ...` (`ignore` and `unignore` accept whole or partial folders as well as files, and keep `~/.gitignore` tree-sorted under `# Global`, `# Home`, and `# Dotfiles` when no custom comments are present)
- `dotfiles restore HASH [FILE ...]` (creates a new restore commit, preserving later history)

### Checkpoints and sync

- `dotfiles checkpoint [MESSAGE] [--staged]` (commits all tracked changes unless `--staged` is given)
- `dotfiles checkpoint-files -- "Message" FILE ...` (commits only the reviewed subset; leave the subject blank for a local summary)
- `dotfiles checkpoint-push -- "Message" FILE ...` (only when authorized to checkpoint and push all outgoing commits; if push fails, check local history before retrying)
- `dotfiles fetch`, `dotfiles pull`, `dotfiles push`, and `dotfiles sync [MESSAGE]`

### Profiles, apps, and settings

- `dotfiles profile list`, `dotfiles plan [PROFILE]`, `dotfiles profile use NAME`, and `dotfiles apply`
- `dotfiles apps [defaults|catalog|user|all|unmanaged]` (`--json` includes `display_name`, `category_path`, `search_aliases`, `preference_scope`, `preference_scopes`, `installer_kind`, and `installer_packages`; `user` includes installed extras, custom launchers, and all saved preferences; `unmanaged` excludes managed and ignored entries)
- `dotfiles apps install|remove NAME` (immediate package operation)
- `dotfiles apps remember NAME install|remove|ignore|forget [SCOPE]` (saved preference for future `setup` or `apply`; check scope before clearing)
- `dotfiles apps create [web|tui NAME TARGET [ICON [SCOPE [STYLE]]]]`
- `dotfiles settings`, `dotfiles settings checks off|30m|1h|4h`, `dotfiles settings model ID`, and `dotfiles edit FILE`

## Setup tasks

- Profiles declare executable tasks under `[setup] run`, backed by an executable `~/.config/dotfiles/setup/NAME/install` script.
- Optional `packages` and `services` files in the task directory list required Arch packages and system service units, one per line. Prefer `apps.install` for packages.
- Review task files in a terminal before approving them. Scripts run as the normal user after package installs and may request `sudo`.
- Dotfiles rejects symlinks in task directories and refuses `--yes` when setup tasks are pending.
- Successful runs record a fingerprint under `~/.local/state/dotfiles/`. Changed task files, missing packages, and inactive or disabled services put the task back in the plan.
- `plan`, `fetch`, `pull`, `restore`, `sync`, and `status` never execute task scripts.

## After an Omarchy update

1. Run `dotfiles audit` and `omarchy version`. Compare `~/.config/dotfiles/omarchy-baseline.json` against `omarchy pkg defaults`, the regional launcher list, `omarchy commands --json`, the shipped `config/omarchy/shell.json`, and `default/hypr/bindings/*.lua` under `$OMARCHY_PATH`. Check `omarchy menu keybindings --print` for binding conflicts.
2. Run `dotfiles apps unmanaged`. Separate bundled defaults, optional installers, dependencies, and packages the user explicitly configured in shared or profile settings.
3. Report added and removed defaults, replacements, conflicting overrides, changed setup steps, and cleanup candidates. Explain how each candidate is used before suggesting removal. Do not automatically drop packages, overwrite settings, or run scripts from downloaded config.
4. Validate Hyprland binding changes with `hyprctl reload` and `hyprctl configerrors`.
5. Only after review, run `dotfiles audit save` to advance the baseline.

## Maintaining the plugin itself

If the task involves modifying the Dotfiles plugin rather than personal dotfiles, resolve `~/.config/omarchy/plugins/dotfiles`, work in the plugin checkout, read its `AGENTS.md`, and load the `omarchy` and `omarchy-make-plugin` skills. During an Omarchy update audit for the plugin, also review package mappings in `lib/apps.py` and `lib/app_catalog.py` against installed installer scripts and `default/omarchy/omarchy-menu.jsonc` (split packages, CLI agents, renamed commands, web apps, and native equivalents of custom widgets) and run the verification suite in `AGENTS.md`.

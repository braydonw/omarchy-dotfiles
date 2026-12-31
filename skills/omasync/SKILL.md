---
name: omasync
description: Manage personal dotfiles, the ~/.dotfiles bare Git repository, machine profiles, Omarchy app preferences, setup tasks, and Omarchy update audits with the omasync CLI. Use when tracking, ignoring, diffing, checkpointing, syncing, or restoring home configs, switching profiles, managing apps, or auditing an Omarchy update.
---

# Omasync

Omasync manages a bare Git repository (`~/.dotfiles` by default) with `$HOME` as its work tree. All file paths passed to `omasync` are relative to `$HOME` and work from any directory.

## Orient first

Run these read-only commands before making changes:

```sh
omasync status --json
omasync doctor
omasync validate
omasync plan --json
```

- Shared configuration lives in `~/.config/omasync/`. Machine-local settings live in `~/.config/omasync/local.toml`, and local state and backups live in `~/.local/state/omasync/` (backups under `~/.local/state/omasync/backups/`).
- Configuration merges shared, profile, and local layers in that order. Local settings win.
- `omasync doctor` checks required commands, configured pacman sync databases (falling back to `core.db` and `extra.db`, advising `omarchy-update` when missing, empty, corrupt, or unreadable), upstream and conflict state, the last network error, sensitive tracked paths, broken symlinks, pinned plugin drift, and configuration validity without modifying files. Pass `omasync doctor --permissions` to list all tracked owner-only (`0600`) files without truncation.

## Safety rules

- Never stage the whole home directory, force-push, or reset the `$HOME` work tree.
- Never dump credential files, and keep secrets, backups, and machine identifiers out of public repos, screenshots, and reports.
- Keep `local.toml`, `~/.local/state/omasync/`, and the plugin checkout outside the Git index.
- Preview mutating commands with `--dry-run` (which returns a canonical `review_token` that can be revalidated with `--expect-review`). Review before passing `--yes`, running package transactions, pushing, or running destructive commands (`discard`, `restore`, `audit save`). Standalone `--yes` never bypasses credential (`--allow-secrets`), binary/oversized (`--allow-binary`), GitHub visibility (`--allow-public`, `--allow-unknown-visibility`), setup task, or unsandboxed plugin (`--trust-plugins`) gates.
- Never run `omasync suggest` unless the user explicitly asks to send the selected diff to the free OpenCode model. Check `omasync models` for free choices. Model selection stays local.
- Pulls are fast-forward only. On branch divergence, show both sides and agree on an integration plan first.
- Preserve the existing user timer state and remote interval unless asked to change them. With the timer installed, local checks run every two minutes and `origin` is fetched every 30 minutes by default. Fetches never apply changes.
- `omasync settings checks off|30m|1h|4h` writes `[sync].check_interval` in shared `config.toml`. Profile and local overrides win. Compare `checks` (effective) and `sharedChecks` in `omasync settings --json`. The timer reads pulled preferences on its next tick.
- Sticky remote alerts open the panel. They distinguish safe fast-forwards, tracked edits, divergence, existing conflicts, and other pull blockers. Use `remote_changes = false` under `[notifications]` to silence remote alerts while keeping fetches.
- Keep `[sync]` and `[notifications]` together above appended custom launchers. Setup copies the example only when the shared config is missing. Its sticky local reminders use `uncommitted_after = "24h"` and `unpushed_after = "4h"` under `[notifications]`. Each works independently of remote checks, clears when resolved, and can be disabled with `"off"`.
- Track `~/.config/omarchy/shell.json` directly to share a bar layout; profile switches leave it untouched. Keep microphone preferences local.

## CLI reference

Common flags: `--json` (structured CLI output), `--panel` (bounded ASCII-only v1 envelope used by the desktop panel), `--dry-run` (preview without changes), `--staged` (staged-only checkpoint), `--yes` (noninteractive confirmation after review), `--permissions` (list all tracked `0600` files in `omasync doctor`), `--trust-plugins` (explicitly confirm unsandboxed plugin installs with `--yes`), `--expect-review TOKEN`, `--allow-secrets`, `--allow-binary`, `--allow-public`, and `--allow-unknown-visibility`.

### Files and history

- `omasync files [changed|tracked|ignored|untracked] [folder]` (folders-first alphabetical order; Tracked, Untracked, and Ignored support folder drill-down in the panel)
- `omasync diff [FILE]`
- `omasync history [FILE]` (`--json` includes `sync`: `synced`, `unpushed`, `unpulled` for fetched incoming commits, `local` when no `origin` remote is configured, or `detached` on detached `HEAD`) and `omasync compare HASH [FILE]`
- `omasync add|stage|unstage|untrack|untrack-ignore|ignore|unignore|discard PATH ...` (`ignore` and `unignore` accept whole or partial folders as well as files, and keep `~/.gitignore` tree-sorted under `# Global`, `# Home`, and `# Dotfiles` when no custom comments are present)
- `omasync restore HASH [FILE ...]` (creates a new restore commit, preserving later history)

### Checkpoints and sync

- `omasync checkpoint [MESSAGE] [--staged]` (commits all tracked changes unless `--staged` is given)
- `omasync checkpoint-files -- "Message" FILE ...` (commits only the reviewed subset; leave the subject blank for a local summary)
- `omasync checkpoint-push -- "Message" FILE ...` (only when authorized to checkpoint and push all outgoing commits; if push fails, check local history before retrying)
- `omasync fetch`, `omasync pull`, `omasync push`, and `omasync sync [MESSAGE]`

### Profiles, apps, and settings

- `omasync profile list`, `omasync plan [PROFILE]`, `omasync profile use NAME`, and `omasync apply`
- `omasync apps [defaults|catalog|user|all|unmanaged]` (`--json` includes `display_name`, `category_path`, `search_aliases`, `preference_scope`, `preference_scopes`, `installer_kind`, and `installer_packages`; `user` includes installed extras, custom launchers, and all saved preferences; `unmanaged` excludes managed and ignored entries)
- `omasync apps install|remove NAME` (immediate package operation; AUR fallback runs only on clean `"not found"` `pacman -Si` results with healthy sync DBs, and interactive AUR installs run an offline-safe RPC preflight warning if a package is absent)
- `omasync apps remember NAME install|remove|ignore|forget [SCOPE]` (saved preference for future `setup` or `apply`; check scope before clearing)
- `omasync apps create [web|tui NAME TARGET [ICON [SCOPE [STYLE]]]]`
- `omasync settings`, `omasync settings checks off|30m|1h|4h`, `omasync settings model ID`, and `omasync edit FILE`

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

If the task involves modifying the Omasync plugin rather than personal dotfiles, resolve `~/.config/omarchy/plugins/braydonw.omasync`, work in the plugin checkout, read its `AGENTS.md`, and load the `omarchy` and `omarchy-make-plugin` skills. During an Omarchy update audit for the plugin, also review package mappings in `lib/apps.py` and `lib/app_catalog.py` against installed installer scripts and `default/omarchy/omarchy-menu.jsonc` (split packages, CLI agents, renamed commands, web apps, and native equivalents of custom widgets) and run the verification suite in `AGENTS.md`.

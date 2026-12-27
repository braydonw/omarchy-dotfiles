---
name: dotfiles
description: Maintain Dotfiles for Omarchy, audit Omarchy updates, review machine profiles, and manage personal dotfiles with the dotfiles CLI.
---

Use `dotfiles status --json`, `dotfiles doctor`, `dotfiles validate`, and `dotfiles plan --json` to establish the current state. The home directory is the work tree of a bare repo. Work in the separate plugin checkout for code changes. Resolve `~/.config/omarchy/plugins/dotfiles` before editing it. Load the Omarchy and plugin development skills when working on the desktop. Read the plugin's `AGENTS.md`. Preserve the previous timer state and remote check interval. Backups live in `~/.local/state/dotfiles/backups/`.

## After an Omarchy update

1. Run `dotfiles audit` and `omarchy version`. Compare the saved `~/.config/dotfiles/omarchy-baseline.json` with `omarchy pkg defaults`, the regional launcher list, `omarchy commands --json`, the shipped `config/omarchy/shell.json`, and `default/hypr/bindings/*.lua` under `$OMARCHY_PATH`. Check `omarchy menu keybindings --print` for conflicts.
2. Review the package mapping in `lib/apps.py` against installed installer scripts, especially split packages, CLI agents, renamed commands, web apps, and native equivalents of custom widgets. Run `dotfiles apps unmanaged`. Distinguish bundled defaults, optional installers, dependencies, and changes the user explicitly requested in the shared config or a profile.
3. Report added and removed defaults, replacements, conflicting overrides, changed setup steps, and cleanup candidates. Explain how each candidate is used before suggesting removal. Do not automatically drop packages, overwrite settings, or run scripts from downloaded config. Keep secrets and machine identifiers out of public code, screenshots, and reports.
4. Make requested compatibility changes in the plugin. Test with `python -B -m unittest discover -s tests -v`, `omarchy plugin validate .`, and `omarchy agent look plugin .`. Check clean, dirty, offline, outgoing, and incoming states. Test profile plans and a disposable clone. Validate Hyprland changes with `hyprctl reload` and `hyprctl configerrors`.
5. Only after review, use `dotfiles audit save` to advance the baseline. Ask before publishing, pushing, or running package transactions. Never force push or reset a home work tree.

## Day to day

Untracked and Ignored discover top-level dotfiles and the contents of dotfolders in the home directory. Use `~/.gitignore` for folders or files that should stay out of Untracked. In checkpoint review, press `A` to select or deselect all changes and `G` to request an online message.

Track `~/.config/omarchy/shell.json` directly to share a layout. Review bar edits in Files like any other Git change. Profile switches leave the layout alone. Keep microphone preferences local.

Use `dotfiles files changed`, `dotfiles diff FILE`, `dotfiles history`, and `dotfiles compare HASH` for review. All paths are relative to home. Never dump credential files. Use `dotfiles add FILE` for specific new files. The CLI `checkpoint` includes tracked changes unless `--staged` is given. Use `dotfiles checkpoint-files -- "Message" FILE ...` for a reviewed subset. Leave the subject blank for a local summary. Never run `suggest` without an explicit request to send the selected diff to the free OpenCode model. Check `dotfiles models` for free choices. The selection stays local. Use `checkpoint-push` only when authorized to create a checkpoint and push all outgoing commits. If the push fails, check local history before retrying. Confirm destructive changes. For a branch divergence, show both sides and agree on an integration plan. Keep the local settings file and the plugin checkout outside the index.

Files opens on Changes. Use History to compare and restore. In Apps, separate immediate package operations from preferences for the next setup or apply. Check the scope before clearing a preference. Settings → Machine profile controls which overrides follow shared settings. Local settings win. Use `dotfiles plan PROFILE` before switching, `systemctl --user status dotfiles.timer` for the local timer, and `dotfiles settings` for remote checks. Press `?` outside a text field for shortcuts. Files help includes the bar legend.

Setup tasks use `[setup] run` in a profile and an executable `~/.config/dotfiles/setup/NAME/install`. Optional `packages` and `services` files list required Arch packages and system service units, one per line. Use `apps.install` to install the packages. Review the task files in a terminal before approving a task. Scripts run as the normal user after package installs and may request `sudo`. Dotfiles rejects symlinks in task directories and refuses `--yes` when tasks are pending. Successful runs record a fingerprint under `~/.local/state/dotfiles/`. Changed files, missing packages, and inactive or disabled services put the task back in the plan. Plans, fetch, pull, restore, sync, and status never run task scripts.

`dotfiles doctor` checks required commands, upstream and conflict state, the last network error, sensitive tracked paths, broken symlinks, and configuration validity without changing files.

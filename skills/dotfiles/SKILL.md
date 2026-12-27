---
name: dotfiles
description: Maintain Dotfiles for Omarchy, audit Omarchy updates, review profile drift, and manage personal dotfiles with the dotfiles CLI.
---

Use `dotfiles status --json`, `dotfiles doctor`, `dotfiles validate`, and
`dotfiles plan --json` to establish the current state. The home directory is
the work tree of a bare repo. Work in the separate plugin checkout for code
changes. Resolve `~/.config/omarchy/plugins/dotfiles` before editing it.
Load the Omarchy and plugin development skills when working on the desktop.
Read the plugin's `AGENTS.md`. For installations older than 0.4.0, follow
the README upgrade steps before changing any links. Preserve the previous
timer state and remote check interval. Backups live in
`~/.local/state/dotfiles/backups/`.

## After an Omarchy update

1. Run `dotfiles audit` and `omarchy version`. Compare the saved
   `~/.config/dotfiles/omarchy-baseline.json` with `omarchy pkg defaults`,
   the regional launcher list, `omarchy commands --json`, the shipped
   `config/omarchy/shell.json`, and `default/hypr/bindings/*.lua` under
   `$OMARCHY_PATH`. Check `omarchy menu keybindings --print` for conflicts.
2. Review the package mapping in `lib/apps.py` against installed installer
   scripts, especially split packages, CLI agents, renamed commands, web apps,
   and native equivalents of custom widgets. Run `dotfiles apps unmanaged`.
   Distinguish bundled defaults, optional installers, dependencies, and changes
   the user explicitly requested in the shared config or a profile.
3. Report added and removed defaults, replacements, conflicting overrides,
   changed setup steps, and cleanup candidates. Explain how each candidate is
   used before suggesting removal. Do not automatically drop packages, overwrite
   settings, or run scripts from downloaded config. Keep secrets and machine
   identifiers out of public code, screenshots, and reports.
4. Make requested compatibility changes in the plugin. Test with
   `python -B -m unittest discover -s tests -v`, `omarchy plugin validate .`,
   and `omarchy agent look plugin .`. Check clean, dirty, offline, outgoing, and
   incoming states. Test profile plans and a disposable clone. Validate
   Hyprland changes with `hyprctl reload` and `hyprctl configerrors`.
5. Only after review, use `dotfiles audit save` to advance the baseline.
   Ask before publishing, pushing, or running package transactions. Never
   force push or reset a home work tree.

## Day to day

Use `dotfiles files changed`, `dotfiles diff FILE`, `dotfiles history`, and
`dotfiles compare HASH` for review. All paths are relative to home. Never dump
credential files. Use `dotfiles add FILE` for specific new files. The CLI
`checkpoint` includes tracked changes unless `--staged` is given. Use
`dotfiles checkpoint-files -- "Message" FILE ...` for a reviewed subset.
Leave the subject blank for a local summary. Never run `suggest` without
an explicit request to send the selected diff to the free OpenCode model.
Check `dotfiles models` for free choices. The selection stays local. Use
`checkpoint-push` only when authorized to create a checkpoint and push all
outgoing commits. If the push fails, check local history before retrying.
Confirm destructive changes. For a branch divergence, show both sides and agree on an integration
plan. Keep the local settings file and the plugin checkout outside the index.

Files opens on Changes. Use History to compare and restore. In Apps, separate
immediate package operations from preferences for the next setup or apply.
Check the scope before clearing a preference. Settings → Machine profile
controls which overrides follow shared settings. Local settings win.
Use `dotfiles plan PROFILE` before switching, `systemctl --user status
dotfiles.timer` for the local timer, and `dotfiles settings` for remote checks.
Press `?` outside a text field for shortcuts. Files help includes the bar legend.

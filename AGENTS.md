# Working on Dotfiles

This is the public `omarchy-dotfiles` plugin. The plugin ID, panel IPC target, CLI, and skill are `dotfiles`. Resolve `~/.config/omarchy/plugins/dotfiles` first. A development link means changes here can reload the running shell. Load the `dotfiles`, `omarchy`, and `omarchy-make-plugin` skills for desktop work.

## Boundaries

- Check `git status -sb` in this checkout. The separate bare Git repository at `~/.dotfiles` uses `$HOME` as its work tree. Use `dotfiles status --json` to review it. Never stage a whole home directory or reset it. Preserve existing edits.
- Keep personal TOML, launcher images, backups, secrets, machine details, and private repository history out of this project, tests, screenshots, and reports. Use invented data for fixtures and screenshots.
- Review plans before applying settings. Ask before package transactions, destructive changes, or publication. Never use a real diff to test an online suggestion. No automatic commits, pushes, or paid model fallback. Send selected changes to OpenCode only on explicit request. Keep pulls fast-forward only.
- Review and trust setup task files before running them. `dotfiles plan` lists pending setup entries without executing them. Selected tasks run as the normal user in their directory after packages during reviewed setup, apply, or profile use; scripts may request `sudo` in the terminal. Only successful runs record local fingerprints under `~/.local/state/dotfiles/`, and changes to task files put them back in the plan. Reject symlinks in task directories. Never run tasks on fetch, pull, restore, sync, or status.

## Code

- `Dotfiles.qml` owns bar status, IPC, and panel lifetime. `Dashboard.qml` coordinates state, keyboard input, and CLI requests. Keep reusable controls in `components/`, screens in `views/`, and labels in `i18n/en.json`. Use PascalCase QML filenames, Omarchy controls, `Style`, translations, contextual tooltips, concise help, and Oxford commas. Render data as plain text. Pass dynamic tooltip text through `Safe.tipText`.
- `bin/dotfiles` dispatches CLI and JSON requests. Update CLI names, JSON keys, documentation, and tests together. The Python code in `lib/` uses the standard library. Pass argument arrays, validate paths, and keep Git's directory and work tree explicit. Test partial staging, unrelated changes, and cancellation.
- Configuration merges shared, profile, and local layers in that order. Shared configuration lives in `~/.config/dotfiles/`; `local.toml` and `~/.local/state/dotfiles/` stay local. Keep setup, setup task scripts and optional package and service lists, example files, exclusions, `shell.bash`, systemd units, and the skill in sync.
- Keep Markdown paragraphs and list items unwrapped (one line per block, no 80-column hard wraps) so files render cleanly in editors and viewers that treat single newlines as line breaks.

## Verification

```sh
python -B -m unittest discover -s tests -v
uvx --offline ruff check lib tests bin/dotfiles
uvx --offline ruff format --check --line-length 105 lib tests bin/dotfiles
git diff --check
omarchy plugin validate .
omarchy agent look plugin . --set preview=dirty
```

Use disposable homes and local remotes. Exercise setup, profile overrides, restore, and sync there. Check empty and changed lists, incoming and outgoing commits, errors, both Tab directions, tooltips, text input, Help, and Escape. Check the panel separately from the bar preview. Whenever you change any QML, JS, or `i18n` file, restart the running shell with `omarchy restart shell` (do not rely on `omarchy-shell shell reloadPlugins` alone, as it can leave stale QML loaded in the live panel) and verify the actual running panel before reporting completion. Keep personal data out of screenshots. After an authorized desktop change, run `dotfiles validate`, `dotfiles doctor`, and `dotfiles plan --json`. Run `hyprctl reload` followed by `hyprctl configerrors` after binding edits. Review `dotfiles audit` after Omarchy updates before saving a new baseline.

## Versioning

Bump the version once per unreleased release batch relative to the latest Git tag using Semantic Versioning (`MAJOR.MINOR.PATCH`), unless the user specifies a version or asks not to bump it. If the working tree already has an unreleased version bump ahead of the latest tag, update that section instead of stacking another version. Choose major, minor, or patch from the scope of the unreleased changes.

Whenever you bump the version, update every file that references it:

- `manifest.json` (`version`)
- `CHANGELOG.md` (dated `## [X.Y.Z] - YYYY-MM-DD` section under `## [Unreleased]`, plus the `[Unreleased]` and `[X.Y.Z]` comparison links at the bottom)
- Any other file in the repo that references the version number

## Releases

Only commit, tag, push, or publish when explicitly authorized. Confirm the target branch, remote, and version. Update `manifest.json`, the dated changelog and comparison links, README, demo screenshots, and skill. Review the staged diff including all new files.

Use `17246072+braydonw@users.noreply.github.com` for the public commit and annotated `vMAJOR.MINOR.PATCH` tag. Set identity per command. Verify the tag points to the intended commit and matches the manifest. Push `main` and the tag together with `git push --atomic origin main refs/tags/vMAJOR.MINOR.PATCH`. Verify remote refs and GitHub Actions on both refs for Python 3.11 and 3.14. Publish the reviewed changelog section as release notes. Verify the URL, published version, and clean working tree. Never include the personal dotfiles repo in a plugin release.

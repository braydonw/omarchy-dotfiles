# Working on Omasync

This is the public `omasync` plugin for Omarchy. The plugin ID and panel IPC target are `braydonw.omasync`; the CLI and skill are `omasync`. The desktop runs whichever checkout `~/.config/omarchy/plugins/braydonw.omasync` links to. Run `scripts/live status` to see which, because edits there can reload the running shell. Load the `omasync`, `omarchy`, and `omarchy-make-plugin` skills for desktop work.

## Development workflow

- `main` is the only long-lived branch. `omarchy plugin update` installs whatever is on it, so merge only finished, tested work. Never push to it directly.
- Before your first edit, check that you are in your own worktree and that its pull request has not merged. If a T3 Code thread is in the main checkout, move it with `t3_worktree_handoff`, starting from `origin/main`. Uncommitted edits stay behind, so if there are any, ask the user what to do with them first. Use one thread, branch, and pull request for each change.
- Branch from `origin/main` in your own worktree with a prefix that fits the work, such as `feat/…`, `fix/…`, `docs/…`, or `refactor/…`, and open the pull request against `main` with a plain title that says what changed. Keep the name T3 Code generates if it says what the branch does. Otherwise rename it before your first push, because the panel header shows it during a preview. Squash merge. After the user approves, `gh pr merge NUMBER --squash --auto` merges when the checks pass.
- `~/Projects/omasync` is the normal live checkout and stays on `main`. Do not edit it while working in a worktree. After a merge you were asked to make, fast-forward it to `origin/main` and run `scripts/live reset`, unless a preview is live.
- Agents may commit to and push their own branch, open pull requests, and file issues without asking. Open the pull request when the work is finished and tested, and give the user its link and anything to check in a live preview. Merging, turning on auto-merge, starting a new version, and changing repository settings need the user's approval. Use `17246072+braydonw@users.noreply.github.com` for every public commit and merge, and set it per command.
- Check UI changes offscreen. The user previews a worktree with the **Toggle live preview** action in T3 Code, which runs `scripts/live toggle`. `scripts/live status` is always safe to run. Run `toggle`, `preview`, or `reset` only when they ask, because they change which checkout runs against the real dotfiles, and only one can be live. Never remove a worktree that is live. Ask to run `scripts/live reset` first.
- A branch that is behind `main` is fine while you work. Before opening its pull request, or when it conflicts, merge `origin/main` into it instead of rebasing, and rerun the tests. Resolve conflicts by keeping what both sides meant to do, including both sets of changelog notes. If the changes disagree, ask the user which to keep.
- Add changelog notes under `[Unreleased]`. Only a release pull request changes the version. Released sections are final. Merging or rebasing across a release can move your note into one without a conflict, so check where it landed and move it back.
- Look for issues only when asked. If you notice an unrelated bug while working, search for duplicates and file it instead of fixing it there. Issues and pull requests are public, so leave out personal data. Report security problems to the user privately.
- If CI fails on a pull request, push the fix to the same branch. Never move a published tag.

## Boundaries

- Check `git status -sb` in this checkout. The separate bare Git repository at `~/.dotfiles` uses `$HOME` as its work tree. Use `omasync status --json` to review it. Never stage a whole home directory or reset it. Preserve existing edits.
- Keep personal TOML, launcher images, backups, secrets, machine details, and private repository history out of this project, tests, screenshots, and reports. Use invented data for fixtures and screenshots.
- Review plans before applying settings. Ask before package transactions, destructive changes, or publication. Never use a real diff to test an online suggestion. Omasync never commits or pushes dotfiles by itself, or falls back to a paid model. Send selected changes to OpenCode only on explicit request. Keep pulls fast-forward only.
- Review and trust setup task files before running them. `omasync plan` lists pending setup entries without executing them. Selected tasks run as the normal user in their directory after packages during reviewed setup, apply, or profile use; scripts may request `sudo` in the terminal. Only successful runs record local fingerprints under `~/.local/state/omasync/`, and changes to task files put them back in the plan. Reject symlinks in task directories. Never run tasks on fetch, pull, restore, sync, or status.

## Code

- `Omasync.qml` owns bar status, IPC, and panel lifetime. `Dashboard.qml` coordinates state, keyboard input, and CLI requests. Keep reusable controls in `components/`, screens in `views/`, and labels in `i18n/en.json`. Use PascalCase QML filenames, Omarchy controls, `Style`, translations, contextual tooltips, concise help, and Oxford commas. Render data as plain text. Pass dynamic tooltip text through `Safe.tipText`.
- `bin/omasync` dispatches CLI and JSON requests. Update CLI names, JSON keys, documentation, and tests together. The Python code in `lib/` uses the standard library. Pass argument arrays, validate paths, and keep Git's directory and work tree explicit. Test partial staging, unrelated changes, and cancellation.
- Configuration merges shared, profile, and local layers in that order. Shared configuration lives in `~/.config/omasync/`; `local.toml` and `~/.local/state/omasync/` stay local. Keep setup, setup task scripts and optional package and service lists, example files, exclusions, `shell.bash`, systemd units, and the skill in sync.
- Keep Markdown paragraphs and list items unwrapped (one line per block, no 80-column hard wraps) so files render cleanly in editors and viewers that treat single newlines as line breaks.

## Verification

```sh
python -B -m unittest discover -s tests -v
uvx --offline ruff check lib tests scripts bin/omasync
uvx --offline ruff format --check --line-length 105 lib tests scripts bin/omasync
git diff --check
omarchy plugin validate .
omarchy agent look plugin . --set preview=dirty
```

Use disposable homes and local remotes. Exercise setup, profile overrides, restore, and sync there. Check empty and changed lists, incoming and outgoing commits, errors, both Tab directions, tooltips, text input, Help, and Escape. Check the panel separately from the bar preview. When your checkout is the live one and you change any QML, JS, or `i18n` file, restart the running shell with `omarchy restart shell` (do not rely on `omarchy-shell shell reloadPlugins` alone, as it can leave stale QML loaded in the live panel) and verify the actual running panel before reporting completion. In any other checkout, check offscreen and list what is left to check live in the pull request. For any UI change, include an offscreen panel-sized screenshot (using invented data, never personal dotfiles or history) for the user to review. Keep personal data out of screenshots. After an authorized desktop change, run `omasync validate`, `omasync doctor`, and `omasync plan --json`. Run `hyprctl reload` followed by `hyprctl configerrors` after binding edits. Review `omasync audit` after Omarchy updates before saving a new baseline.

## Versioning

Only a release pull request bumps the version, once for everything in `[Unreleased]`, using Semantic Versioning (`MAJOR.MINOR.PATCH`) relative to the latest Git tag. Use the version the user gives, if any. CI rejects a version change in any other pull request.

Choose the bump level from the scope of the unreleased changes, not from the changelog heading they sit under. New capabilities belong under `### Added`, even when they solve a problem:

- **Major (`1.0.0`+)**: Only when explicitly requested. Stay on `0.Y.Z` otherwise.
- **Minor (`0.Y.0`)**: New features, UI/CLI/config additions, or significant behavioral changes.
- **Patch (`0.Y.Z`)**: Isolated bug fixes, typos, documentation updates, or small polish with no new capabilities.

## New versions

Start one only when the user asks. Fetch, create `release/vX.Y.Z` from `origin/main`, work through this list there, and report anything skipped.

1. Compare the full diff against the latest tag with every entry in the unreleased changelog section. Several agents may have contributed, so add what is missing and correct what later work made stale.
2. Run every command under [Verification](#verification). Ask the user before checking the version in the live panel.
3. Update README, `skills/omasync/SKILL.md`, in-panel Help, `shell.bash` completions, `examples/`, and `SECURITY.md` for any changed behavior.
4. Re-render the screenshots in `docs/screenshots/` that no longer match the UI. Use invented data and the Miasma theme, look at each image, and strip its metadata.
5. Check the whole diff, including new files and images, for personal data, secrets, and leftover debug code.
6. Get one independent review of the final diff and fix or answer its findings.
7. Run `python scripts/bump_version.py minor` or `patch`. It updates `manifest.json`, the dated changelog section, and the comparison links. Update any other file that names the version.
8. Open a pull request titled `Release vX.Y.Z: short overview`. The user merges it like any other.

GitHub then tests `main` and adds the annotated tag `vX.Y.Z` to that commit. Never create or move a tag by hand. If the run on `main` fails, rerun it. If it needs a fix, leave that version untagged and start the next patch version.

There are no GitHub Releases. `CHANGELOG.md` is the only place for release notes. Publish a GitHub Release only when the user asks for one.

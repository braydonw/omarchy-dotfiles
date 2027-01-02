# Working on Omasync

This is the public `omasync` plugin for Omarchy. The plugin ID and panel IPC target are `braydonw.omasync`; the CLI and skill are `omasync`. The desktop runs whichever checkout `~/.config/omarchy/plugins/braydonw.omasync` links to. Run `scripts/live status` to see which, because edits there can reload the running shell. Load the `omasync`, `omarchy`, and `omarchy-make-plugin` skills for desktop work.

## Development workflow

- `main` holds releases only, because `omarchy plugin update` installs it. Every commit on `main` is `Release vX.Y.Z: short overview`, with no pull request number. Never push to it directly.
- `dev` holds finished work for the next release. Branch from `origin/dev` as `feature/…`, `fix/…`, or `docs/…` in your own worktree, and open the pull request against `dev` with a plain title that says what changed. T3 Code starts new worktrees from `main`, so confirm the base before your first commit.
- `~/Projects/omasync` is the normal live checkout and stays on `dev`. Do not edit it while working in a worktree.
- Agents may commit to and push their own branch, open pull requests, and file issues without asking. Merging, tagging, releasing, and changing repository settings need the user's approval. Use `17246072+braydonw@users.noreply.github.com` for every public commit, merge, and tag, and set it per command.
- Check UI changes offscreen. The user previews a worktree with the **Preview live** action in T3 Code, which runs `scripts/live toggle`. Run `scripts/live` yourself only when they ask: it runs the branch against their real dotfiles, and only one checkout can be live. Run `scripts/live reset` from the main checkout before removing that worktree.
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

Whenever you bump the version, update every file that references it:

- `manifest.json` (`version`)
- `CHANGELOG.md` (dated `## [X.Y.Z] - YYYY-MM-DD` section under `## [Unreleased]`, plus the `[Unreleased]` and `[X.Y.Z]` comparison links at the bottom)
- Any other file in the repo that references the version number

## Before a release

Fetch, then create `release/vX.Y.Z` from `origin/dev`, work through this list there, and report anything skipped before asking for release approval.

1. Compare the full diff against the latest tag with every entry in the unreleased changelog section. Several agents may have contributed, so add what is missing and correct what later work made stale.
2. Run every command under [Verification](#verification). Ask the user before checking the release in the live panel with `scripts/live preview`.
3. Update README, `skills/omasync/SKILL.md`, in-panel Help, `shell.bash` completions, `examples/`, and `SECURITY.md` for any changed behavior.
4. Re-render the screenshots in `docs/screenshots/` that no longer match the UI. Use invented data and the Miasma theme, look at each image, and strip its metadata.
5. Check the whole diff, including new files and images, for personal data, secrets, and leftover debug code.
6. Get one independent review of the final diff and fix or answer its findings.
7. Confirm that the version in `manifest.json`, the changelog heading and date, and the comparison links agree.
8. Open a pull request into `main` titled `Release vMAJOR.MINOR.PATCH: short overview`. List `Closes #N` for every issue it resolves, because GitHub ignores those lines in pull requests into `dev`.

## Releases

Only merge, tag, or publish a release when explicitly authorized. Confirm the version and that CI passes on the release pull request for Python 3.11 and 3.14 first.

1. Squash merge with the exact message, because GitHub's button appends the pull request number: `gh pr merge NUMBER --squash --match-head-commit SHA --author-email 17246072+braydonw@users.noreply.github.com --subject "Release vMAJOR.MINOR.PATCH: short overview" --body ""`. Keep the local release branch for step 4. The pull request lists older `dev` commits too, so review its file diff instead.
2. Wait for GitHub Actions to pass on `main`. Then create the annotated tag `vMAJOR.MINOR.PATCH`, with the version as its message, on that commit, and push only the tag. Verify that it matches the manifest and that its Actions run passes.
3. Publish the GitHub Release using the format below. Verify the URL and published version. Never include the personal dotfiles repo in a plugin release.
4. Sync `dev`: fetch, merge `origin/main` into the local release branch, and check that this made a merge commit and changed no files, then merge `origin/dev` and move any note that landed in the released section back under `[Unreleased]`. Push it as `sync/vMAJOR.MINOR.PATCH`, open a pull request into `dev`, and merge it with a merge commit once CI passes. Do not squash it, or the next release will show old changes again.
5. Fast-forward `~/Projects/omasync` to `origin/dev`, then run `scripts/live reset` there.

Format every GitHub Release consistently:

- Title: `vMAJOR.MINOR.PATCH` only, with no subtitle.
- Publish with `--verify-tag` as a published non-draft, non-prerelease release unless explicitly requested otherwise.
- Body: include the reviewed `CHANGELOG.md` subsections (`### Added`, `### Changed`, `### Fixed`, etc., without the top `## [X.Y.Z] - YYYY-MM-DD` heading), followed by the `### Install or update` section and footer links:

````markdown
<Reviewed CHANGELOG.md subsections>

### Install or update

Fresh install:

```sh
omarchy plugin add https://github.com/braydonw/omasync.git --enable
```

Update an existing installation:

```sh
omarchy plugin update braydonw.omasync
```

[README](https://github.com/braydonw/omasync/blob/vMAJOR.MINOR.PATCH/README.md#install) · [Changelog](https://github.com/braydonw/omasync/blob/vMAJOR.MINOR.PATCH/CHANGELOG.md) · [Full diff](https://github.com/braydonw/omasync/compare/vPREV...vMAJOR.MINOR.PATCH)
````

Omit the `Full diff` link on the initial release where no previous tag exists.

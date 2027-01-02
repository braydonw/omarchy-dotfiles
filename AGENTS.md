# Working on Omasync

This is the public `omasync` plugin for Omarchy. The plugin ID and panel IPC target are `braydonw.omasync`; the CLI and skill are `omasync`. The desktop runs whichever checkout `~/.config/omarchy/plugins/braydonw.omasync` links to. Run `scripts/live status` to see which, because edits there can reload the running shell. Load the `omasync`, `omarchy`, and `omarchy-make-plugin` skills for desktop work.

## Development workflow

- `main` is the only long-lived branch. `omarchy plugin update` installs whatever is on it, so merge only finished, tested work. Never push to it directly.
- Before your first edit, check that you are in your own worktree and that its pull request has not merged. If a T3 Code thread is in the main checkout, move it with `t3_worktree_handoff`, starting from `origin/main`. Uncommitted edits stay behind, so if there are any, ask the user what to do with them first. Use one thread, branch, and pull request for each change.
- Branch from `origin/main` in your own worktree with a prefix that fits the work, such as `feat/…`, `fix/…`, `docs/…`, or `refactor/…`, and open the pull request against `main` with a plain title that says what changed. Keep the name T3 Code generates if it says what the branch does. Otherwise rename it before your first push, because the panel header shows it during a preview. Squash merge. After the user approves, `gh pr merge NUMBER --squash --auto` merges when the checks pass.
- `~/Projects/omasync` is the normal live checkout and stays on `main`. Do not edit it while working in a worktree. After a merge you were asked to make, fast-forward it to `origin/main` and run `scripts/live reset`, unless a preview is live.
- Agents may commit to and push their own branch, open pull requests, and file issues without asking. Open the pull request when the work is finished and tested and has its [version](#versioning), and give the user its link and anything to check in a live preview. Merging, turning on auto-merge, and changing repository settings need the user's approval. Use `17246072+braydonw@users.noreply.github.com` for every public commit and merge, and set it per command.
- Check UI changes offscreen. The user previews a worktree with the **Toggle live preview** action in T3 Code, which runs `scripts/live toggle`. `scripts/live status` is always safe to run. Run `toggle`, `preview`, or `reset` only when they ask, because they change which checkout runs against the real dotfiles, and only one can be live. Never remove a worktree that is live. Ask to run `scripts/live reset` first.
- A branch that is behind `main` is fine while you work. Before opening its pull request, or when it conflicts, merge `origin/main` into it instead of rebasing, and rerun the tests. Resolve conflicts by keeping what both sides meant to do, and [give your change the next version](#versioning). If the changes disagree, ask the user which to keep.
- Every pull request gets its own version and changelog section, including documentation changes. Released sections are final.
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

## Tests

- Update tests in the same commit as the behavior. Add tests for new features, flags, and edge cases, update existing tests when behavior changes, and remove tests when behavior is removed. Start bug fixes with a regression test that fails before the fix.
- Cover both the CLI and the GUI for every user-facing feature. CLI, library, and JSON changes need CLI and unit tests, and if the panel uses them, GUI tests too. New or changed views, tabs, actions, keyboard shortcuts, mouse interactions, confirmations, banners, tooltips, and settings need GUI tests covering keyboard and mouse use, cancellation, and failure states.
- Name test files `tests/test_<area>.py` by feature or subsystem, never by phase, review round, or date. Name GUI test wrappers `tests/test_gui_<area>.py` with their QML cases in `tests/qml/tst_<area>.qml`. Extend the matching file before creating a new one, and keep all `test_*.py` files directly in `tests/` because CI runs each file by basename.
- Put shared fixtures, fakes, CLI loaders, and QML stubs in `tests/support/`. Never import one test file from another or duplicate a helper across files.
- Test real behavior rather than grepping source text. GUI tests load the real QML components with the real `i18n/en.json`, fail on unexpected QML warnings, and wait for running processes to finish between tests. Keep QML and JavaScript compatible with Qt 6.4, which CI runs.
- When adding, changing, or removing UI text, update `i18n/en.json` together so i18n checks catch missing keys, unused keys, and placeholder mismatches.

## Verification

```sh
python -B scripts/run_tests.py --timing
uvx --offline ruff check lib tests scripts bin/omasync
uvx --offline ruff format --check --line-length 105 lib tests scripts bin/omasync
git diff --check
omarchy plugin validate .
python scripts/look.py . --set preview=dirty
```

Use disposable homes and local remotes. Exercise setup, profile overrides, restore, and sync there. Check empty and changed lists, incoming and outgoing commits, errors, both Tab directions, tooltips, text input, Help, and Escape. GUI tests require `qmltestrunner` and Node (`OMASYNC_REQUIRE_QML=1` turns a missing Qt test runner into a failure, as in CI); if any GUI test is skipped locally, report it in the pull request. Check the panel separately from the bar preview using `python scripts/look.py . --panel` (with a disposable `--home` and optional `--theme miasma` when showing sample data; its offscreen `KeyboardPanel` shim does not simulate Wayland layer-shell keyboard focus or small-screen size caps, so note those for live checks when changed). Do not run `omarchy agent look plugin` during verification or tests, because it opens a visible floating window via `hyprctl` whenever the display is on. When your checkout is the live one and you change any QML, JS, or `i18n` file, restart the running shell with `omarchy restart shell` (do not rely on `omarchy-shell shell reloadPlugins` alone, as it can leave stale QML loaded in the live panel) and verify the actual running panel before reporting completion. In any other checkout, check offscreen and list what is left to check live in the pull request. Whenever proposing or suggesting UI/UX changes (or comparing UI/UX options), render and include offscreen panel-sized screenshots (using invented data, never personal dotfiles or history) showing how each option looks and feels across all applicable scenarios before editing. For any implemented UI change, also include an offscreen panel-sized screenshot for the user to review. Keep personal data out of screenshots. After an authorized desktop change, run `omasync validate`, `omasync doctor`, and `omasync plan --json`. Run `hyprctl reload` followed by `hyprctl configerrors` after binding edits. Review `omasync audit` after Omarchy updates before saving a new baseline.

## Versioning

Every pull request raises the version in `manifest.json` by one step from `main`, using Semantic Versioning (`MAJOR.MINOR.PATCH`), so the version on `main` always matches what is there. CI rejects a pull request that does not. Use the version the user gives, if any. Otherwise choose the step from what the whole pull request changes:

- **Major (`1.0.0`+)**: Only when explicitly requested. Stay on `0.Y.Z` otherwise.
- **Minor (`0.Y.0`)**: New features, UI/CLI/config additions, or significant behavioral changes. Put new capabilities under `### Added`, even when they solve a problem. CI rejects a patch with an `### Added` section.
- **Patch (`0.Y.Z`)**: Isolated bug fixes, typos, documentation updates, or small polish with no new capabilities.

Write the notes under `[Unreleased]`, then run `python scripts/bump_version.py minor` or `patch` as the last step. It moves the notes into a dated section and updates `manifest.json` and the comparison links. For later changes in the same pull request, edit that section.

If another pull request merges first, yours conflicts because both added a version. Merge `origin/main`, take its `manifest.json` version and its whole `CHANGELOG.md`, put only your notes back under `[Unreleased]`, and run the script again. Keep any other `manifest.json` changes.

After the merge, GitHub tests `main` and adds the annotated tag `vX.Y.Z` to that commit. Never create or move a tag by hand. If the run on `main` fails, rerun it. If it needs a fix, leave that version untagged and fix it in the next pull request.

There are no GitHub Releases. `CHANGELOG.md` is the only place for release notes. Publish a GitHub Release only when the user asks for one.

## Before opening a pull request

Do what applies to the change, and report anything skipped.

1. Compare the full diff against `origin/main` with your changelog notes. Add what is missing and correct what later work made stale. Check that every added, changed, or removed behavior has matching CLI and GUI test additions, updates, or removals, and that no obsolete tests remain.
2. Run every command under [Verification](#verification).
3. Update README, `skills/omasync/SKILL.md`, in-panel Help, `shell.bash` completions, `examples/`, and `SECURITY.md` for any changed behavior.
4. Re-render the screenshots in `docs/screenshots/` that no longer match the UI. A different version number alone is no reason to. Use invented data and the Miasma theme, look at each image, and strip its metadata.
5. Check the whole diff, including new files and images, for personal data, secrets, and leftover debug code.
6. For a minor or major version, get one independent review of the final diff and fix or answer its findings.
7. Raise the [version](#versioning).
8. Credit every agent that worked on it. See [Agent credits](#agent-credits).

## Agent credits

Every agent that worked on a pull request is a co-author of its squash commit on `main`. GitHub copies `Co-authored-by` lines from the branch's commits into the squash commit, so the last commit before merging carries the full list.

- **Who**: The main agent, every model used after a switch in the middle of a thread, workers, and reviewers, including reviewers that found nothing wrong. Skip agents that failed, were cancelled, or returned nothing useful, and runs that were rolled back. List each model once, however many threads or rounds it had.
- **Format**: Put the lines together at the very end of the commit message, with no blank lines between them. Use the name of the model that did the work and its provider's address, as below. For any other provider, ask the user instead of guessing an address. Keep thread links, thread IDs, and personal data out of commits.

  ```text
  Co-authored-by: Claude Opus 5.6 <noreply@anthropic.com>
  Co-authored-by: GPT-6.3 Astra <noreply@openai.com>
  Co-authored-by: Antigravity <noreply@google.com>
  ```
- **Antigravity**: Use the line above exactly, once, for any model that ran through Antigravity. Never use `antigravity@google.com`. GitHub links it to the user account `antigravity-google-bot`, not to Google's `google-antigravity` organization, and adds that account to the contributors. GitHub cannot credit an organization, so this line shows as plain text without a profile.
- **Which commit**: The last one after reviews and fixes, usually the version bump. If another agent contributes later, credit it in the next commit. If there will not be one, add an empty commit with the missing lines. Do not amend or force-push just for credits.
- **Merging**: Do not replace the squash message in a way that drops these lines. After a merge you were asked to make, check the commit on `main` and tell the user if any are missing.

Look the list up instead of relying on memory, because more than one thread may have used the worktree:

1. Call `t3_thread_list` with `includeSubagents: true` and follow `nextCursor` to the end. Repeat with `archived: true`, and make sure settled threads are covered.
2. The list does not show worktrees or branches. Call `t3_thread_read` with `limit: 1` and `runLimit: 50` on each top-level thread active since the branch began, and keep those whose `worktreePath` or `branch` matches this one. If the worktree was reused, leave out work for other pull requests.
3. For each match, take every completed model from `recentRuns`, not just the thread's current model. If `runCount` is over 50, check the older messages for switches too.
4. Add their subagents by following `parentThreadId` through every level. The list already shows each one's model and status.
5. If the T3 Code tools are not available, use what you know and tell the user the list may be incomplete.

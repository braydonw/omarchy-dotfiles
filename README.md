# Omasync

[![Latest tag](https://img.shields.io/github/v/tag/braydonw/omasync?sort=semver&label=version&style=flat-square&color=607d45)](CHANGELOG.md)
[![Omarchy 4.6](https://img.shields.io/badge/Omarchy-4.6-475569?style=flat-square)](https://omarchy.org/)
[![Python 3.11 or newer](https://img.shields.io/badge/Python-3.11%2B-3776ab?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![Tests](https://img.shields.io/github/actions/workflow/status/braydonw/omasync/tests.yml?branch=main&label=tests&style=flat-square)](https://github.com/braydonw/omasync/actions/workflows/tests.yml)
[![License](https://img.shields.io/github/license/braydonw/omasync?style=flat-square&color=64748b)](LICENSE)

Review changes, save Git checkpoints, and manage apps from the Omarchy bar. Share settings across machines while keeping hardware choices local.

<p align="center">
  <img src="docs/screenshots/files.png" width="556" alt="Files showing four changed files and one outgoing commit">
</p>

- [Use the keyboard](#panel) to inspect diffs, stage files, and restore a checkpoint.
- [Manage apps](#apps) by comparing what's installed with what each machine should keep.
- [Create web and terminal launchers](#custom-launchers) and restore them on another machine.
- [Switch profiles](#shared-settings-and-profiles) to customize each machine.
- [Use the CLI](#cli) to preview changes or export status as JSON.

Omasync uses a bare Git repository (`~/.dotfiles` by default) with `$HOME` as its work tree. The plugin lives in a separate checkout. Your files and profiles stay in your own repository.

## Install

Tested on Omarchy 4.6.3. You'll need Python 3.11 or newer, Git, gum, and systemd user services. GitHub setup uses the `gh` CLI. Review the plugin before enabling it.

```sh
omarchy plugin add https://github.com/braydonw/omasync.git --enable
```

Choose a bar position, click the Omasync icon, and select **Connect a repository**. You can also start the setup wizard from a terminal:

```sh
~/.config/omarchy/plugins/braydonw.omasync/bin/omasync setup
```

<details>
<summary>Develop from a local checkout</summary>

If you cloned the plugin into `~/Work/omasync`, skip `plugin add` and link that checkout into the user plugins directory:

```sh
ln -s "$HOME/Work/omasync" "$HOME/.config/omarchy/plugins/braydonw.omasync"
omarchy bar put braydonw.omasync --section right
```

Then run the setup wizard above.

</details>

### First setup

The wizard can adopt `~/.dotfiles`, connect another bare repo, create a local one, browse your GitHub repositories, or create a private GitHub repo. For **HTTPS · GitHub CLI** and **SSH · Bitwarden**, the repository picker uses your existing GitHub CLI session or offers browser sign-in. If `gh` is missing, the wizard offers to install it. GitHub CLI manages the credentials. If no credential store is available, `gh` can fall back to a plaintext file. Check the storage location with `gh auth status`. If your Git name or email is missing after checkout, the wizard offers to set it for this repository.

For **SSH · Bitwarden**, sign in to Bitwarden Desktop, unlock your vault, and turn on **Settings → App settings → Enable SSH agent**. Keep the app running. Return to the wizard and press Enter to retry, or press `H` for GitHub CLI over HTTPS. The SSH check looks for a key at `~/.bitwarden-ssh-agent.sock`. GitHub must also recognize your public key. The SSH agent works without the Bitwarden CLI.

For **HTTPS · Fine-grained token**, enter an existing `owner/repo`. The wizard can open [GitHub's fine-grained token settings](https://github.com/settings/personal-access-tokens). Limit access to that repository and grant **Contents: Read and write** for sync. Enter the token only at Git's password prompt. Git uses `libsecret` and your desktop keyring, with the repository path included in the lookup. This option and **Manual Git URL** skip the picker. Manual URLs use your existing Git credentials.

Only clone repositories you trust. They may include shell startup files, executable bar widgets, and bindings. Review the listed paths before restoring. Files that would be replaced are copied under `~/.local/state/omasync/backups/`. Existing repos with an index keep their work tree. The wizard skips nested repositories and protected credential paths during a fresh checkout.

Choose a machine profile and review the setup plan. You can select individual operations and rerun `omasync apply` later. New configs are created from `examples/`; explicitly track them through Files or `omasync add`. The CLI and agent skill are symlinked from the plugin checkout. Open a new shell for optional Bash tab completion for `omasync`. Installing the user timer enables [background checks](#updates-and-privacy) according to your configuration. The default fetch interval is 30 minutes.

### Resuming an interrupted install

Once you've selected a profile, `omasync apply` reviews what remains. If a package installer fails during interactive setup or apply, you can retry, skip it once, ignore it on this machine, or stop. `--yes` and `--json` stop on failure. Use `omasync apps remember NAME forget local` to clear a local override.

If `apps.install` includes `bitwarden-cli` and Arch requires a conflicting Node.js LTS package, Omasync offers Bitwarden's standalone `bw` through mise. It leaves system Node.js and your development tools in place. The local mise setting lives in `~/.config/mise/conf.d/omasync-bitwarden.toml`. Check it with `mise which bw` and update it with `mise up bitwarden`. Existing Arch installations still count as installed. Explicit `apps.packages` and `apps.aur` entries keep their requested source.

## Panel

Click the icon or add a shortcut in `~/.config/hypr/bindings.lua` that runs `omarchy-shell braydonw.omasync toggle`. Hover over an action icon to see its name. Press **Tab** to highlight an action and see the same name at the bottom of the panel. The panel remembers your active tab, filter, folder, search, and open app details for 5 minutes after closing (refreshing in place on reopen) before resetting to **Files → Changed**.

| Keys | Action |
| --- | --- |
| Left / Right | Change tabs, or cycle actions when an action is highlighted |
| 1 through 4 or Ctrl + Left / Right | Change filters in Files or Apps. In app details, Ctrl + Left / Right changes the scope. |
| Up / Down, Enter | Select and open |
| Tab / Shift + Tab | Cycle footer actions |
| Space or Ctrl + click | Select multiple files |
| `/`, `D`, `R` | Search, show a diff, or refresh |
| `C` | Open checkpoint review from Changed |
| `A` | Select or deselect all changes during checkpoint review |
| `G` | Request an online message in Changed or checkpoint review |
| `M` | Edit the message during review |
| Ctrl + Enter | Create the reviewed checkpoint locally |
| Ctrl + Shift + Enter | Create the checkpoint and push all outgoing commits |
| `P` | Review and push existing checkpoints from Files |
| `?` | Open help for the current tab outside text fields |
| Escape | Back or close |

<img src="docs/screenshots/help.png" width="556" alt="Apps help with app types and filter definitions">

Press `?` in Files or Apps for filter definitions at the top of Help. Files help also explains the bar icons. **Refresh** checks local status. **Fetch** checks the remote without changing local files. **Push**, **Pull**, and **Restore checkpoint** preview changes and confirm inline in the panel. Setup, **Review and apply**, switching profiles, launcher creation, and app installs open a terminal for review and authentication. The combined sync command is available as `omasync sync` in the CLI.

### Checkpoints

<img src="docs/screenshots/checkpoint.png" width="556" alt="Reviewing two selected files before creating a checkpoint">

**Files → Changed** opens by default. Press `C` to review changed files. Omasync uses your explicit selection first. Otherwise it selects staged files, or all changed tracked files if nothing is staged. A search limits automatic selection to matching files. Click a row or press Space to toggle it. Press `A` to select all changes, or clear the selection if all changes are selected. Unselected staged files stay staged. Finish partial staging in Git first.

Type a message or leave it blank for a local subject such as `Update Hyprland configuration`. Git records the date separately. **Create checkpoint** saves the selected files locally. **Create and push** checks `origin` first and stops if there are incoming changes. **Create and push** sends the new checkpoint and any earlier outgoing commits. If the push fails, the checkpoint stays local. Use **Push** to retry.

The sparkle button or **G** sends the selected diff, including paths and deleted lines, to OpenCode for an editable subject. In Changed, **G** opens review and sends the selection immediately. To check the selection before sending it, press `C` first.

**Settings → Commit message model** lists free OpenCode chat models. The default is `opencode/deepseek-v4.1-flash-free`. Overrides stay in `local.toml`. Omasync checks prices before each request and never switches models automatically. A rate limit shows the retry interval when available. You can still type a message or use the local summary.

Generation requires OpenCode v2 at `/usr/bin/opencode` and `bubblewrap`. The local OpenCode service supplies model metadata. A separate process receives the diff with no access to your home, saved credentials, or agent tools.

Sensitive paths, suspected credentials, binary changes, and large diffs block generation. Filters can miss private information. Review your selection before sending it and see [OpenCode's model privacy terms](https://opencode.ai/docs/console/models/#privacy).

<img src="docs/screenshots/history.png" width="556" alt="History showing incoming, outgoing, and synced checkpoints with dates">

Open a checkpoint in **History** to compare it with the latest commit or restore it on an attached branch. Restoring creates a new commit and keeps the existing history.

## CLI

Paths are home-relative or absolute under `$HOME`. Filenames are passed as arguments, never interpolated into shell commands. Use `--` before a filename starting with a dash. `omasync help` lists the commands. Use `--json` for scripts, `--dry-run` for a read-only preview (including a canonical `review_token` that can be passed back with `--expect-review`), and `--yes` only after review. Explicit overrides (`--allow-secrets`, `--allow-binary`, `--allow-public`, and `--allow-unknown-visibility`) are required to bypass credential, binary/oversized, or GitHub repository visibility gates. See [SECURITY.md](SECURITY.md) for Omasync's trust boundaries and threat model.

```sh
omasync status
omasync files tracked
omasync files untracked .config/nvim
omasync ignored
omasync add .config/nvim/init.lua
omasync untrack .config/example/state.json
omasync diff
omasync checkpoint "Update my editor"
omasync checkpoint-files -- "Update shortcuts" .config/hypr/bindings.lua
omasync models
omasync settings model opencode/deepseek-v4.1-flash-free
omasync history
omasync compare abc1234
omasync restore abc1234 .config/nvim/init.lua
omasync fetch
omasync sync "Laptop changes"
```

`checkpoint` commits staged files and edits to tracked files. Use `--staged` for the staged set alone. Finish partially staged files manually. No command adds your whole home directory. `checkpoint-push -- MESSAGE FILE ...` combines a reviewed checkpoint with a push after confirmation.

**Tracked** covers the whole Git index. **Untracked** and **Ignored** list top-level dotfiles and files inside dotfolders in your home directory. All four Files views sort folders first, then files, alphabetically. **Tracked**, **Untracked**, and **Ignored** share drill-down folder navigation: press Enter to open a folder, `Esc` or `Backspace` to move up, and use **Ignore folder** or **Unignore folder** on whole or partial folders. These views skip Git metadata and Omasync's local state directory. Add rules to `~/.gitignore` to exclude noisy folders or artifacts from Untracked (for example, `/.example-cache/`, `*.wants/`, editor swap or backup files such as `*.swp`, `*~`, and `*.bak`, or Electron state directories like `Cache/`, `GPUCache/`, and `Code Cache/`), or ignore and unignore files and folders directly. When `~/.gitignore` uses only the managed `# Global`, `# Home`, and `# Dotfiles` headers (or no comments), Omasync keeps it sorted in folders-first tree order automatically while preserving `!` negations. Each page shows up to 250 entries. Search checks across folders and prioritizes non-cache matches in Ignored. Use **Track** to stage new files. **Untrack** keeps a local copy. **Untrack and ignore** also updates `~/.gitignore`. **Unignore** can add exceptions for nested files while keeping siblings ignored.

Checkpoints are normal commits. The **History** tab marks unpushed local checkpoints (`Outgoing`), fetched incoming remote checkpoints (`Incoming`), local-only checkpoints when no `origin` remote is configured (`Local`), checkpoints viewed on a detached `HEAD` (`Detached`), and synced checkpoints distinctly; selecting an incoming commit offers **Compare with current** (diffing incoming changes forward from `HEAD`) and **Pull**, while detached `HEAD` hides **Restore** and keeps **Compare**. Restoring requires a clean tree on an attached branch and creates a new commit, keeping later history. Package versions, secrets, other untracked files, and OS state are outside Git. Review `omasync plan` after a pull or restore to reconcile machine settings. Pull only fast-forwards. Diverged branches, conflicts, protected files, or incoming changes with local edits stop sync. For manual integration use `git --git-dir="$HOME/.dotfiles" --work-tree="$HOME"` with the intended Git subcommand. Use `origin` and matching local and remote branch names.

## Shared settings and profiles

<img src="docs/screenshots/settings.png" width="556" alt="Settings for the desktop profile, configuration files, commit message model, and remote checks">

Select the profile in the header or open **Settings → Machine profile**. Desktop and Laptop add their respective overrides. Shared only skips the profile layer. Use **Preview changes** in Settings to review the plan before applying it. Under **Maintenance**, you can edit any profile or run setup. The hostname comes from the OS. You can omit `[repository].path` in `local.toml` when using `~/.dotfiles`.

`~/.config/omasync/config.toml` defines the shared setup. Profiles manage apps, defaults, launchers, plugins, and setup tasks. Layer `profiles/<profile>.toml` and then `local.toml` on top. Lists merge by item and the later action wins. A package removed in one profile can be installed in another. Keep the local file, plugin checkout, credentials, and caches out of Git. The wizard adds repository-local excludes for its integration files.

```toml
version = 1

[apps]
install = [
  "bitwarden",
  "firefox",
  "vscode",
]
remove = ["pinta"]
packages = [] # Force repository packages
aur = []      # Force an AUR installation

[webapps]
install = ["Discord"]

[defaults]
browser = "firefox"
```

Manage Hyprland shortcuts directly in `~/.config/hypr/bindings.lua` and track it in your dotfiles repository. Plugin entries in `[plugins].install` and `[plugins].skip` must be HTTPS GitHub URLs with an optional `.git` suffix and optional `@<40-hex-commit>` pin (for example, `https://github.com/example/clock@0123456789abcdef0123456789abcdef01234567`). Layers merge by canonical `owner/repo` identity so case, `.git`, and pin variations replace cleanly and `[plugins].skip` in `local.toml` suppresses a shared plugin on that machine. Both pinned and unpinned plugin installs clone into an isolated private staging directory under `~/.config/omarchy/`, verify the effective origin and exact commit OID, reject symlinks and manifest/ID collisions, run `omarchy plugin validate`, require explicit confirmation (never bypassed by standalone `--yes` without `--trust-plugins`), and publish atomically without replacing existing checkouts. Pinning governs initial installation plus advisory drift reporting (`ahead`, `diverged`, or `unavailable`) in `omasync plan` and `omasync doctor`, because `omarchy plugin update` fast-forwards installed plugins; Omasync never modifies linked development checkouts or dirty plugin directories automatically.

```sh
omasync validate
omasync plan laptop
omasync profile use laptop
omasync apply
omasync doctor
omasync doctor --permissions
```

`omasync doctor` checks required commands (`git`, `omarchy`, `pacman`, `gum`, and `hyprctl`), configured pacman sync databases (falling back to `core.db` and `extra.db`, advising `omarchy-update` when missing, empty, corrupt, or unreadable), the upstream branch, Git conflicts, the last network error, tracked sensitive paths, broken symlinks, and pinned plugin drift, and validates the active profile and its task files without changing files or running any tasks. Pass `--permissions` (`omasync doctor --permissions`) to list all tracked owner-only (`0600`) files with no truncation cap.

To share your bar layout, track `~/.config/omarchy/shell.json` in Files. Changes made in Omarchy appear in **Files → Changed**. Switching profiles leaves the layout alone. Widgets such as the battery indicator can hide when their hardware is absent. Keep Superwhisper preferences local because they include microphone choices and device counts.

### Private setup tasks

Profiles can declare machine-specific setup tasks. For example, add this to `profiles/desktop.toml`:

```toml
version = 1

[setup]
run = ["example"]
```

Place an executable `~/.config/omasync/setup/example/install` for the task. An optional `packages` file beside `install` lists required Arch packages, one per line; list them under `apps.install` to install them. Omasync checks those packages before running the task. An optional `services` file lists system services, one `.service` unit per line. An inactive or disabled service puts the task back in the plan for review.

Review and trust executable task files before running them. Scripts run as your normal user in the task directory and may request `sudo` in the terminal. `omasync plan` lists pending tasks without executing them and includes an advisory risk summary (filename, line number, and category only—never raw script lines) covering `network-fetch`, `privilege-escalation`, `shell-eval`, `env-hook`, and `service-control`, alongside current on-disk `ExecStart` state for declared `.service` units (which may be absent before installation or differ from what the task installs). During reviewed setup, apply, or profile use, selected tasks run after packages. Review pending tasks in a terminal without `--yes`. After a successful run, Omasync saves a fingerprint under `~/.local/state/omasync/`. Changes to task files put the task back in the plan. Omasync rejects symlinks in the task directory. Tasks never run automatically on fetch, pull, restore, sync, or status.

## Apps

<img src="docs/screenshots/apps.png" width="556" alt="Custom apps organized into category folders with item and managed preference counts">

Apps organizes software into category folders matching Omarchy's Install menu—**Desktop**, **Web Apps** (**Built-In** and **Custom**), **Browsers**, **Services**, **Editors**, **Terminals**, **AI** (**Desktop** and **CLI**), **Dictation**, **Development**, **CLI**, **TUI**, **Gaming**, **System** (**Core**, **Fonts**, **Libraries**, and **Launchers**), and **Other**. Press `Enter` to open a folder and `Backspace` or `Esc` to step back up. Folder rows show the item count along with a pin count when items inside have saved preferences. Press `/` to search flat across every category by friendly name, package name, alias, category, type, source, or `managed` / `custom`.

The pin marks a saved **Keep installed** (`Keep`) or **Keep removed** (`Remove`) preference, **AUR** identifies AUR packages, and a yellow warning icon on the left of the indicator cluster marks an item that drifts from its saved preference or launcher definition. The far-right column shows the current machine status: a checkmark when installed, an install button when an absent app can be installed directly, or a dash when it must be handled manually. Opening an app shows an aligned metadata table (`Status:`, `Category:`, `Type:`, `Package:`/`Launcher:`, `Source:`, `Saved:`), any drift warning or install command, and the **Applies to:** scope selector directly above the action buttons (defaulting to the owning scope and noting when clearing an override reveals an inherited preference). Omasync reads Omarchy's shipped menu metadata, package manifests, and launcher headers as plain data without executing menu scripts or launchers. The CLI keeps the `launcher:` prefix for commands.

The default **Custom** filter corresponds to `omasync apps user` and includes installed extras, custom launchers, and every app with a saved **Keep installed** or **Keep removed** preference (including absent apps and managed Omarchy defaults). **Omarchy**, **Available**, and **All** use `defaults`, `catalog`, and `all`.

`omasync apps defaults` reads `omarchy pkg defaults` for this hardware plus the current region's launcher list. `catalog` combines Omarchy's dedicated installer routes with curated packages from Omarchy's Install menu (`omarchy-menu.jsonc`). `user` covers extra explicitly installed packages, custom launchers, and all managed preferences. `all` combines them. Each row includes `display_name`, `category_path`, `search_aliases`, `preference_scope`, `preference_scopes`, `installer_kind`, and `installer_packages` in `--json` output while keeping `version = 1` configuration files unchanged. Detection for multi-package installers and development environments is approximate. Packages receive an **AUR** badge using local evidence from `yay` (`.SRCINFO` or `completion.cache`), `paru`, recorded Omasync installs, or explicit `apps.aur` entries, and keep the badge even when uninstalled. No package inventory is sent online.

```sh
omasync apps unmanaged
omasync apps install firefox --dry-run
omasync apps remember firefox install desktop
omasync apps remember 'launcher:Google Maps' remove shared
omasync apps remember firefox forget desktop
```

**Install** and **Uninstall** act on this machine now. **Applies to** selects where to save a preference for the next setup or apply. The resolver uses curated installers first, then repository packages, and falls back to an interactive AUR build only when `pacman -Si` cleanly reports a package as not found with healthy sync databases (refusing ambiguous fallback on database or pacman errors). During interactive terminal AUR installs, Omasync performs an optional offline-safe RPC preflight check to warn if a package is absent from the AUR before running `yay`. Check what installers do: Omarchy's terminal installer also switches the default. Removals use pacman's transaction prompt. Stock launchers can be restored individually.

### Custom launchers

In **Apps**, select **Create launcher** to open the terminal wizard. For an existing launcher, open **Custom**, search for `custom`, and select **Keep installed**. Review the target and choose a scope. The panel offers to stage a captured PNG. Track the configuration file too if it's new.

To give a custom launcher an icon that automatically matches Omarchy's active theme (like built-in Papercraft or Arcade icons), save an SVG template using Omarchy's palette placeholders (`{{ icon_main }}`, `{{ icon_main_end }}`, `{{ icon_mark }}`, `{{ icon_shadow }}`) to `~/.config/omarchy/icons/<set>/<slug>.svg.tpl` (check your active set with `omarchy-icons-current`), run `omarchy-theme-set-icons`, reference the theme icon name without `.png` (`icon = "<slug>"`) in `[[launchers.web]]` or `[[launchers.tui]]`, and track the `.svg.tpl` file in your dotfiles. On fresh setups and applies, `omasync setup` and `omasync apply` automatically run `omarchy-theme-set-icons` whenever custom `.svg` or `.svg.tpl` files exist under `~/.config/omarchy/icons/`.

```sh
omasync apps create
omasync apps create web Docs https://docs.python.org/ web-browser shared
omasync apps create tui Monitor btop utilities-terminal shared float
omasync apps remember 'launcher:Docs' remove laptop
omasync apps remember 'launcher:Docs' forget laptop
omasync plan
```

An equivalent shared configuration looks like this:

```toml
[[launchers.web]]
name = "Docs"
url = "https://docs.python.org/"
icon = "web-browser"

[[launchers.tui]]
name = "Monitor"
command = "btop"
style = "float"
icon = "utilities-terminal"
```

Use a theme icon name or a PNG file in `~/.config/omasync/icons/`. During creation you can supply a local PNG path. Leave the web icon blank to have Omasync try common favicon paths on the HTTPS origin, with a browser icon as fallback. This lookup only happens during creation, after confirmation or with `--yes`. Local preferences store PNGs in `~/.local/state/omasync/icons/`. Review URLs for private paths, tokens, or account details before sharing.

Definitions match by name. A profile or local definition replaces the whole entry. **Keep removed** saves `state = "remove"` and **Clear preference** clears the entry from the chosen scope. Preview and apply changes to recreate missing launchers, repair changed targets or icons, or remove shortcuts. Removing a shortcut leaves its icon and the underlying app in place.

Keep `[sync]` and `[notifications]` together above the custom launchers. Omasync appends new and updated web and terminal launcher entries to the end of the file.

Omasync uses Omarchy's native installers to generate `.desktop` files. It supports simple HTTPS web apps and single executable names for terminal apps with `tile` or `float` windows. Install the terminal program separately. Launchers with extra actions, shell commands, or custom arguments require manual review. Omasync won't overwrite an unrecognized launcher.

## Updates and privacy

The optional user timer checks local changes every two minutes and fetches `origin` when due. Repositories without `origin` get local checks only. Fetching never commits, pulls, pushes, or runs setup tasks.

**Settings → Check remote for updates** and `omasync settings checks 30m` edit `[sync].check_interval` in shared `~/.config/omasync/config.toml`. Choose `off`, `30m` (default), `1h`, or `4h`. The minimum interval is 15 minutes. If checks or local reminders are enabled and `omasync.timer` or `omasync.service` is inactive, missing, or failed, **Files → Changed** displays a clickable warning banner to enable the timer (`omasync timer enable`), run `omasync setup`, or inspect status in a terminal. Checkpoint and push the file to share the change. After a pull, the next timer tick reads it without Apply or a restart. A profile or local value overrides the shared choice. In `omasync settings --json`, `checks` is the effective interval and `sharedChecks` is the shared choice.

With checks off, manual Fetch, Pull, and Push still contact the remote. To keep fetching without remote alerts, set `remote_changes = false` under `[notifications]`.

Setup copies the [example](examples/config.toml) only when the shared config is missing after checkout. The example sets `uncommitted_after = "24h"` and `unpushed_after = "4h"` under `[notifications]`. Setup preserves an existing file, including omitted keys. Edit **Settings → Shared settings** to change either delay using minutes (`30m`), hours (`4h`), days (`1d`), or `"off"`. A delay missing from all layers disables that reminder.

Local reminders work with remote checks off. Each delay starts when the two-minute timer first observes the pending changes or outgoing commits on that machine. The timer resets the delay when it observes that condition has cleared.

Click any alert to open Omasync. All alerts stay until clicked, dismissed, replaced, or cleared. Dismissing a remote alert silences the same pending update. A new remote tip, a change in commit counts, or a different pull state can replace it. A successful pull clears the alert. The timer only uses commit counts and fixed messages, keeping paths and commit text out of notifications.

| Alert | When it appears |
| --- | --- |
| Omasync update available | A fast-forward is possible and incoming paths pass pull checks. |
| Omasync update needs review | Tracked edits or staged changes block a fast-forward. |
| Omasync branches diverged | Both branches have new commits. Integrate manually. |
| Omasync has unresolved conflicts | Git already reports unresolved conflicts with incoming commits pending. |
| Omasync pull blocked | The upstream is nonstandard or incoming paths fail safety checks. |
| Omasync has uncommitted changes | Tracked changes remain for the configured delay. |
| Omasync has unpushed commits | Local commits remain ahead for the configured delay. |

Each local reminder appears once while its condition remains true. A checkpoint that leaves no tracked changes clears the first reminder. A push that leaves no outgoing commits clears the second. The next timer tick picks up work resolved outside Omasync or a reminder disabled in the configuration.

Divergence alone does not establish a merge conflict. Pull checks again before making changes and only fast-forwards.

`omasync audit` compares the installed Omarchy defaults, routes, bindings, and shell layout with `omarchy-baseline.json`. Use `omasync audit save` after reviewing the changes. The bundled `omasync` agent skill covers maintenance. Update a published install with `omarchy plugin update braydonw.omasync`. For a linked checkout, update the checkout itself and reload the shell plugins.

### Migrating from Dotfiles (`v0.9.x` and earlier)

Because the plugin ID changed from `dotfiles` to `braydonw.omasync`, `omarchy plugin update` cannot migrate an older `dotfiles` installation in place. On each existing machine:

1. Disable the old timer (`systemctl --user disable --now dotfiles.timer`) and remove old symlinks (`~/.config/omarchy/plugins/dotfiles`, `~/.local/bin/dotfiles`, `~/.agents/skills/dotfiles`, and `~/.config/systemd/user/dotfiles.{service,timer}`).
2. Preserve machine-local files before pulling or running `omasync setup`: move `~/.config/dotfiles/local.toml` to `~/.config/omasync/local.toml` (`chmod 600`), move `~/.local/state/dotfiles` to `~/.local/state/omasync` (`chmod 700`), and rename `~/.config/mise/conf.d/dotfiles-bitwarden.toml` to `omasync-bitwarden.toml` if present.
3. On your primary machine, move tracked files from `~/.config/dotfiles/` to `~/.config/omasync/`, update `~/.gitignore` and `~/.dotfiles/info/exclude`, and checkpoint the rename. On secondary machines (such as a laptop), pull `~/.dotfiles` after moving `local.toml` and `~/.local/state/dotfiles` so your local profile and task receipts stay intact and `omasync setup` does not create conflicting example files before the pull.
4. Install the new plugin (`omarchy plugin add https://github.com/braydonw/omasync.git --enable`, or link your checkout to `~/.config/omarchy/plugins/braydonw.omasync`), update `~/.config/omarchy/shell.json` (`"dotfiles"` → `"braydonw.omasync"`), `~/.config/hypr/bindings.lua` (`panel = "braydonw.omasync"`), `~/.bashrc` (`plugins/braydonw.omasync/shell.bash`), and any custom scripts reading `dotfiles/local.toml` or `.local/state/dotfiles`.
5. Run `omasync setup` to refresh integration links and enable `omasync.timer`, restart the shell (`omarchy restart shell`), reload Hyprland (`hyprctl reload`), and verify with `omasync validate`, `omasync doctor`, and `omasync plan`.

Before uninstalling, disable `omasync.timer` with `systemctl --user disable --now omasync.timer`. Remove the integration symlinks, any shortcut you added to `~/.config/hypr/bindings.lua`, and the Bash source line. Keep the repo, local files, and backups.

## Development

The Python tests use temporary home directories and local Git repositories. Run the last two checks on an Omarchy desktop. The screenshots above use sample data.

```sh
python -B -m unittest discover -s tests -v
omarchy plugin validate .
omarchy agent look plugin . --set preview=dirty
```

See the [changelog](CHANGELOG.md) for release notes. Omasync is available under the [MIT license](LICENSE).

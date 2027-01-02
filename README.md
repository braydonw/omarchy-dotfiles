<p align="center">
  <img src="docs/brand/omasync-wordmark.png" width="420" alt="Omasync">
</p>

<p align="center">
  <a href="CHANGELOG.md"><img src="https://img.shields.io/github/v/tag/braydonw/omasync?sort=semver&amp;label=version&amp;style=flat-square&amp;labelColor=3c4125&amp;color=78824b" alt="Latest tag"></a>
  <a href="https://omarchy.org/"><img src="https://img.shields.io/badge/Omarchy-4.6-78824b?style=flat-square&amp;labelColor=3c4125" alt="Omarchy 4.6"></a>
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/Python-3.11%2B-78824b?style=flat-square&amp;labelColor=3c4125&amp;logo=python&amp;logoColor=white" alt="Python 3.11 or newer"></a>
  <a href="https://github.com/braydonw/omasync/actions/workflows/tests.yml"><img src="https://img.shields.io/github/actions/workflow/status/braydonw/omasync/tests.yml?branch=main&amp;label=tests&amp;style=flat-square&amp;labelColor=3c4125&amp;color=78824b" alt="Tests"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/braydonw/omasync?style=flat-square&amp;labelColor=3c4125&amp;color=78824b" alt="License"></a>
</p>

<p align="center">
  Review changes, save Git checkpoints, and manage apps, launchers, plugins, and themes from the Omarchy bar. Share settings across machines while keeping hardware choices local.
</p>

<p align="center">
  <img src="docs/screenshots/files.png" width="556" alt="Files showing eight changes on the desktop profile and one outgoing checkpoint">
</p>

- [Use the keyboard](#panel) to inspect diffs, stage files, and restore a checkpoint.
- [Manage apps](#apps) by comparing what's installed with what each machine should keep.
- [Manage Extras](#extras) to restore launchers, plugins, and themes on another machine.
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

If you cloned the plugin into `~/Projects/omasync`, skip `plugin add` and link that checkout into the user plugins directory:

```sh
ln -s "$HOME/Projects/omasync" "$HOME/.config/omarchy/plugins/braydonw.omasync"
omarchy bar put braydonw.omasync --section right
```

Then run the setup wizard above. To try another Git worktree on your desktop, run `scripts/live toggle` inside it. Press Enter or run it again to go back to the main checkout. `scripts/live reset` does the same from anywhere in the repository.

</details>

### First setup

The wizard can adopt `~/.dotfiles`, connect another bare repo, create a local one, browse your GitHub repositories, or create a private GitHub repo. For **HTTPS · GitHub CLI** and **SSH · Bitwarden**, the repository picker uses your existing GitHub CLI session or offers browser sign-in. If `gh` is missing, the wizard offers to install it. GitHub CLI manages the credentials. If no credential store is available, `gh` can fall back to a plaintext file. Check the storage location with `gh auth status`. If your Git name or email is missing after checkout, the wizard offers to set it for this repository.

For **SSH · Bitwarden**, sign in to Bitwarden Desktop, unlock your vault, and turn on **Settings → App settings → Enable SSH agent**. Keep the app running. Return to the wizard and press Enter to retry, or press `H` for GitHub CLI over HTTPS. The SSH check looks for a key at `~/.bitwarden-ssh-agent.sock`. GitHub must also recognize your public key. The SSH agent works without the Bitwarden CLI.

For **HTTPS · Fine-grained token**, enter an existing `owner/repo`. The wizard can open [GitHub's fine-grained token settings](https://github.com/settings/personal-access-tokens). Limit access to that repository and grant **Contents: Read and write** for sync. Enter the token only at Git's password prompt. Git uses `libsecret` and your desktop keyring, with the repository path included in the lookup. This option and **Manual Git URL** skip the picker. Manual URLs use your existing Git credentials.

Only clone repositories you trust. They may include shell startup files, executable bar widgets, and bindings. Review the listed paths before restoring. Files that would be replaced are copied under `~/.local/state/omasync/backups/`. Existing repos with an index keep their work tree. The wizard skips nested repositories and protected credential paths during a fresh checkout.

Choose a machine profile and review the setup plan. You can select individual operations and rerun `omasync apply` later. New configs are created from `examples/`; explicitly track them through Files or `omasync add`. The CLI and agent skill are symlinked from the plugin checkout. Open a new shell for optional Bash tab completion for `omasync`. Installing the user timer enables [background checks](#updates-and-privacy) according to your configuration. The default fetch interval is 30 minutes.

### Resuming an interrupted install

Once you've selected a profile, `omasync apply` reviews what remains. If a package installer fails during interactive setup or apply, you can retry, skip it once, ignore it on this machine, or stop. `--yes` and `--json` stop on failure. Use `omasync apps remember NAME forget local` to clear a local override.

Newer Omarchy installs include the `nodejs` package, while Arch's `bitwarden-cli` can require a Node.js LTS package that conflicts with it. When `apps.install` includes `bitwarden-cli`, Omasync detects the conflict and offers Bitwarden's standalone `bw` through mise, which needs no system Node.js. It leaves system Node.js and your development tools in place. The local mise setting lives in `~/.config/mise/conf.d/omasync-bitwarden.toml`. Check it with `mise which bw` and update it with `mise up bitwarden`. Existing Arch installations still count as installed. Keep `bitwarden-cli` in `apps.install`. Explicit `apps.packages` and `apps.aur` entries keep their requested source, which turns this fallback off.

## Panel

The five tabs are **Files**, **Apps**, **Extras**, **History**, and **Settings**. Click the icon or add a shortcut in `~/.config/hypr/bindings.lua` that runs `omarchy-shell braydonw.omasync toggle`. Hover over an action icon to see its name. Press **Tab** to highlight an action and see the same name at the bottom of the panel. The panel remembers your active tab, filter, folder, search, and open app details for 5 minutes after closing (refreshing in place on reopen) before resetting to **Files → Changed**.

| Keys | Action |
| --- | --- |
| Left / Right | Change tabs, or cycle actions when an action is highlighted |
| 1–4 in Files or Apps, 1–3 in Extras | Choose a view |
| Ctrl + Left / Right | Cycle views, or change the scope in Apps and Extras details |
| Up / Down, Enter | Select and open |
| Tab / Shift + Tab | Cycle footer actions |
| Space or Ctrl + click | Select multiple files |
| `/` | Search Files, Apps, Extras, or History |
| `D`, `R` | Show a file diff or refresh |
| `C` | Open checkpoint review from Changed |
| `A` | Select or deselect all changes during checkpoint review |
| `G` | Request an online message in Changed or checkpoint review |
| `Shift + G` | Group selected changes into checkpoints with OpenCode in Changed or checkpoint review |
| `M` | Edit the message during review |
| Ctrl + Enter | Create the reviewed checkpoint locally |
| Ctrl + Shift + Enter | Create the checkpoint and push all outgoing commits |
| `P` | Review and push existing checkpoints from Files |
| `?` | Open help for the current tab outside text fields |
| Escape | Back or close |

<img src="docs/screenshots/help.png" width="556" alt="Files help explaining the four views, Git status codes, and owner-only permissions">

Press `?` in Files, Apps, or Extras for filter definitions at the top of Help. Files help also explains file status codes, owner-only permissions, and bar icons. **Refresh** checks local status. **Fetch** checks the remote without changing local files. **Push**, **Pull**, and **Restore checkpoint** preview changes and confirm inline in the panel. Setup, **Review and apply**, switching profiles, launcher creation, and app, plugin, and theme installs and removals open a terminal for review and authentication. The combined sync command is available as `omasync sync` in the CLI.

### Checkpoints

<img src="docs/screenshots/checkpoint.png" width="556" alt="Checkpoint review with two of eight files selected and an optional commit message">

**Files → Changed** opens by default. Press `C` to review changed files. Omasync uses your explicit selection first. Otherwise it selects staged files, or all changed tracked files if nothing is staged. A search limits automatic selection to matching files. Click a row or press Space to toggle it. Press `A` to select all changes, or clear the selection if all changes are selected. Unselected staged files stay staged. Finish partial staging in Git first.

Type a message or leave it blank for a local subject such as `Update Hyprland configuration`. Git records the date separately. **Create checkpoint** saves the selected files locally. **Create and push** checks `origin` first and stops if there are incoming changes. **Create and push** sends the new checkpoint and any earlier outgoing commits. If the push fails, the checkpoint stays local. Use **Push** to retry.

The sparkle button or **G** sends the selected diff, including paths and deleted lines, to OpenCode for an editable subject. In Changed, **G** opens review and sends the selection immediately. To check the selection before sending it, press `C` first.

The **Group changes** button or **Shift + G** sends two or more selected files to OpenCode to propose coherent file groups and subjects, then steps through one group at a time inside checkpoint review (`Group 1 of N`) without committing automatically. Generation keeps running in the background if you close the panel, and remains ready when you reopen within five minutes. Each group's files sort to the top and are preselected with its editable message, excluded files appear directly below with inline `Not sent · …` labels, and remaining rows show circled group numbers (`①`, `②`, …) sorted in group order. **Create checkpoint** commits the current group and loads the next one, **Skip group** leaves it uncommitted and moves on, **Create and push** appears on the final group, and **Exit grouping** (or `Escape` / `Cancel` once) exits grouping while staying in checkpoint review with your remaining selection restored. Sensitive, binary, and partially staged files are never sent online. If a file changes on disk after grouping and you have not edited its generated message, Omasync pauses before committing so you can recheck or regenerate the message. If grouping fails with another free model, Omasync recommends switching to DeepSeek V4.1 Flash in Settings and leaves the checklist open so you can pick files manually.

**Settings → Commit message model** lists free OpenCode chat models. The default is `opencode/deepseek-v4.1-flash-free`. Overrides stay in `local.toml`. Omasync checks prices before each request and never switches models automatically. A rate limit shows the retry interval when available. You can still type a message or use the local summary.

Generation requires OpenCode v2 at `/usr/bin/opencode` and `bubblewrap`. The local OpenCode service supplies model metadata. A separate process receives the diff with no access to your home, saved credentials, or agent tools.

Sensitive paths, suspected credentials, binary changes, and large diffs block generation. Filters can miss private information. Review your selection before sending it and see [OpenCode's model privacy terms](https://opencode.ai/docs/console/models/#privacy).

<img src="docs/screenshots/history.png" width="556" alt="History listing incoming, outgoing, and synced checkpoints with dates and times">

Open a checkpoint in **History** to see the files it changed, then open a file to see its diff. Protected files are listed, but their contents stay hidden. Use **Compare with current** to compare the whole checkpoint with the latest commit. Incoming checkpoints offer **Pull**. Local checkpoints on an attached branch offer **Restore checkpoint**. Restoring creates a new commit and keeps the existing history.

## CLI

Paths are home-relative or absolute under `$HOME`. Filenames are passed as arguments, never interpolated into shell commands. Use `--` before a filename starting with a dash. `omasync help` lists the commands, `omasync help COMMAND` or `omasync COMMAND --help` explains one, and `omasync version` prints the version. Use `--json` for scripts, `--dry-run` for a read-only preview, and `--yes` only after review. Previews of `pull`, `push`, `sync`, and `checkpoint-push` contact `origin` but save nothing, so run `omasync fetch` to update the incoming and outgoing counts. Confirming a preview checks `origin` again and stops if anything you reviewed has changed. Repository file, checkpoint, restore, and sync previews return a `review_token` for `--expect-review`. Previews for saving or clearing a custom launcher return one too. Other app, setup, plugin, and theme previews do not. Explicit overrides (`--allow-secrets`, `--allow-binary`, `--allow-public`, and `--allow-unknown-visibility`) are required to bypass credential, binary/oversized, or GitHub repository visibility gates. See [SECURITY.md](SECURITY.md) for Omasync's trust boundaries and threat model.

```sh
omasync status
omasync files tracked
omasync files untracked .config/nvim
omasync files changed .config --search theme
omasync ignored
omasync add .config/nvim/init.lua
omasync untrack .config/example/state.json
omasync diff
omasync checkpoint "Update my editor"
omasync checkpoint-files -- "Update shortcuts" .config/hypr/bindings.lua
omasync suggest --groups -- .config/hypr/bindings.lua .config/waybar/style.css
omasync models
omasync settings model opencode/deepseek-v4.1-flash-free
omasync history
omasync compare abc1234
omasync show abc1234
omasync show abc1234 .config/hypr/bindings.lua
omasync restore abc1234 .config/nvim/init.lua
omasync fetch
omasync sync "Laptop changes"
```

`checkpoint` commits staged files and edits to tracked files. Use `--staged` for the staged set alone, including hunks staged with `git add -p` or `lazygit`. Whole-file checkpoints still reject partially staged files. No command adds your whole home directory. `checkpoint-push -- MESSAGE FILE ...` combines a reviewed checkpoint with a push after confirmation. `suggest --groups -- FILE ...` proposes reviewed file groups and commit subjects online without committing.

**Tracked** covers the whole Git index. **Untracked** and **Ignored** list top-level dotfiles and files inside dotfolders in your home directory. All four Files views sort folders first, then files, alphabetically. **Tracked**, **Untracked**, and **Ignored** share drill-down folder navigation: press Enter to open a folder, `Esc` or `Backspace` to move up, and use **Ignore folder** or **Unignore folder** on whole or partial folders. These views skip Git metadata and Omasync's local state directory. Add rules to `~/.gitignore` to exclude noisy folders or artifacts from Untracked (for example, `/.example-cache/`, `*.wants/`, editor swap or backup files such as `*.swp`, `*~`, and `*.bak`, or Electron state directories like `Cache/`, `GPUCache/`, and `Code Cache/`), or ignore and unignore files and folders directly. When `~/.gitignore` uses only the managed `# Global`, `# Home`, and `# Dotfiles` headers (or no comments), Omasync keeps it sorted in folders-first tree order automatically while preserving `!` negations. Each page shows up to 250 entries. Search checks across folders and prioritizes non-cache matches in Ignored. Use **Track** to stage new files. **Untrack** keeps a local copy. **Untrack and ignore** also updates `~/.gitignore`. **Unignore** can add exceptions for nested files while keeping siblings ignored.

Checkpoints are normal commits. The **History** tab marks unpushed local checkpoints (`Outgoing`), fetched incoming remote checkpoints (`Incoming`), local-only checkpoints when no `origin` remote is configured (`Local`), checkpoints viewed on a detached `HEAD` (`Detached`), and synced checkpoints distinctly; selecting an incoming commit offers **Compare with current** (diffing incoming changes forward from `HEAD`) and **Pull**, while detached `HEAD` hides **Restore** and keeps **Compare**. Restoring requires a clean tree on an attached branch and creates a new commit, keeping later history. Package versions, secrets, other untracked files, and OS state are outside Git. Review `omasync plan` after a pull or restore to reconcile machine settings. Pull only fast-forwards. Diverged branches, conflicts, protected files, or incoming changes with local edits stop sync. For manual integration use `git --git-dir="$HOME/.dotfiles" --work-tree="$HOME"` with the intended Git subcommand. Use `origin` and matching local and remote branch names.

## Shared settings and profiles

<img src="docs/screenshots/settings.png" width="556" alt="Settings showing the desktop profile, two default apps that are not saved, and 30-minute remote checks">

Select the profile in the header or open **Settings → Machine profile**. Desktop and Laptop add their respective overrides. Shared only skips the profile layer. Use **Preview changes** in Settings to see the plan, which changes nothing by itself, and then **Review and apply** to make the changes. **Settings files** opens the shared settings, any profile, or this machine's local settings in your editor. Run setup again under **Maintenance**. The hostname comes from the OS. You can omit `[repository].path` in `local.toml` when using `~/.dotfiles`.

`~/.config/omasync/config.toml` defines the shared setup. Profiles manage apps, defaults, launchers, plugins, themes, and setup tasks. Layer `profiles/<profile>.toml` and then `local.toml` on top. Lists merge by item and the later action wins. A package removed in one profile can be installed in another. Keep the local file, plugin checkout, credentials, and caches out of Git. The wizard adds repository-local excludes for its integration files.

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

[defaults]
browser = "firefox"
editor = "nvim"

[launchers.omarchy]
install = ["Atlas Notes"] # Replace with a bundled shortcut name
```

`[defaults]` accepts `browser`, `editor`, `terminal`, `dictation`, and `agent`. Use the name that `omarchy default browser` or the matching command prints. See [`examples/config.toml`](examples/config.toml) for every section and [`examples/local.toml`](examples/local.toml) for settings that stay on one machine.

When you change one of these defaults in Omarchy, Omasync reminds you once if your settings do not have the new choice. **Settings → Default apps** shows each current default beside the saved one. Select a default that is not saved to save it in the file that already sets it, or in shared settings. In a terminal, `omasync defaults` lists them and `omasync defaults save browser` or `save all` saves them, with an optional scope. Omasync never saves a default by itself. Checkpoint and push the file to share it, then run **Review and apply** on your other machines.

Manage Hyprland shortcuts directly in `~/.config/hypr/bindings.lua` and track it in your dotfiles repository.

See [Plugins and themes](#plugins-and-themes) for GitHub URLs, commit pins, and machine-specific exclusions.

```sh
omasync validate
omasync plan laptop
omasync profile use laptop
omasync apply
omasync doctor
omasync doctor --permissions
```

`omasync doctor` checks required commands (`git`, `omarchy`, `pacman`, `gum`, and `hyprctl`), configured pacman sync databases (falling back to `core.db` and `extra.db`, advising `omarchy-update` when missing, empty, corrupt, or unreadable), the upstream branch, Git conflicts, the last network error, tracked sensitive paths, broken symlinks, pinned plugin and theme drift, and unmanaged Git-installed plugins and themes, and validates the active profile and its task files without changing files or running any tasks. If remote checks or reminders are on, it also reports when the background timer is missing, stopped, or failing. Pass `--permissions` (`omasync doctor --permissions`) to list all tracked owner-only (`0600`) files with no truncation cap.

To share your bar layout, track `~/.config/omarchy/shell.json` in Files. Changes made in Omarchy appear in **Files → Changed**. Switching profiles leaves the layout alone. Widgets such as the battery indicator can hide when their hardware is absent. Keep Superwhisper preferences local because they include microphone choices and device counts.

### Fresh setup

Set `remove_preinstalls = true` under `[setup]` to offer cleanup when `local.toml` is absent at the start of setup. Preview eligibility and warnings with `omasync setup --dry-run`. **Cleanup can delete custom web and TUI shortcuts, icons, and packages.** Review the interactive prompt before approving `omarchy remove preinstalls`.

Omasync skips cleanup if the helper is unavailable or `~/.local/state/omarchy/preinstalls-removed` already exists. After cleanup, setup checks the marker and recalculates the install plan. Routine apply, profile changes, and sync never run cleanup.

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

<img src="docs/screenshots/apps.png" width="556" alt="Apps in the Custom view with category folders, saved preference counts, and totals">

The Apps tab groups applications and packages by category. **System** holds **Core**, **Appearance**, and **Libraries**; **Appearance** collects fonts, cursors, icon packs, GTK themes, and theme media installed as packages, while Git-installed themes stay under Extras. Terminal programs stay here, while their shortcuts appear in [Extras](#extras). Press Enter to open a folder and Backspace or Escape to go up. Each folder shows its total and a pin count for saved preferences. Press `/` to search the current view across folders by name, package, alias, category, type, source, or `managed` / `custom`. Rows currently provided by mise end in `(mise)`; package names, saved preferences, and search by the plain name stay unchanged. Names come from Omarchy's menu first, then the app's own desktop file, so renames and new apps need no plugin update. Command-line tools, TUI programs, development tools, and **System** packages without a menu name show the package name. When two apps share a name, the one from Arch's repositories ends in `(pacman)`. Search and details always include the package name.

| Apps view | CLI | Contents |
| --- | --- | --- |
| 1 Custom | `omasync list apps user` | Extra installed packages and saved app preferences, including absent apps and managed defaults |
| 2 Defaults | `omasync list apps defaults` | Packages every Omarchy install includes for this hardware |
| 3 Available | `omasync list apps catalog` | Optional apps from Omarchy's Install menu, installed or not |
| 4 All | `omasync list apps all` | All three views combined |

The Arch logo marks AUR packages based on local evidence from yay, paru, recorded installs, or `apps.aur`. A checkmark means installed, a download button offers installation, and a dash means manual installation. A warning triangle flags a mismatch or an unmanaged item. Detection for multi-package installers and development environments is approximate. Inventory stays local.

A pin means **Keep installed** and a crossed-out pin means **Keep removed**. Hover over a preference to see its scope. In details, **Applies to** selects the scope to edit. The saved action becomes **Clear preference** in the same position, with the same icon in a warning color. Check the inheritance note before clearing an override. Hover over the scope or profile header for the filename, or over a Settings entry for the full path.

For scripts, `omasync apps` still includes launchers, plugins, and themes, including unmanageable native shortcuts created by other apps or Steam. The Apps and Extras lists show only stock shortcuts and web or TUI shortcuts, so those native entries stay out of both lists. JSON rows include `display_name`, `category_path`, `search_aliases`, `preference_scope`, `preference_scopes`, `preference_actions`, `installer_kind`, and `installer_packages`. Launcher rows also include `launch_target` and, for TUI and System shortcuts, `launch_found`.

```sh
omasync apps unmanaged
omasync apps install firefox --dry-run
omasync apps remember firefox install desktop
omasync apps remember firefox forget desktop
```

`omasync apps remember` accepts the same names as `omasync apps install` and saves the real package name, so `nvim` is saved as `neovim`. The name shown in the panel comes first, then a package with exactly the name you typed, and then a shortcut or looser search match. Use `launcher:NAME` to choose a shortcut. Omasync refuses a name that matches more than one item, that several packages provide, or that it cannot find. It also refuses to save `remove` for protected system packages, such as `git`, and installed packages that provide one, such as `yay-bin`, because it never removes them. If a settings file already has such a choice, `omasync plan` says so. To save an AUR package that is not installed, run `omasync apps remember NAME aur`. A few package names are also Omasync's short names for other apps, such as `emacs` for `omarchy-emacs`. When you choose the package with such a name, Omasync refuses to save it under `install`, `remove`, or `ignore`. To keep it, use `packages`, or `aur` for an AUR package. Once shared settings list it there, profiles and this machine can save any choice for it. `omasync apps unmanaged` lists installed packages and the web and TUI launchers that Omasync can manage but no settings file covers.

**Install** and **Uninstall** act on this machine now. **Applies to** selects where to save a preference for the next setup or apply. The resolver uses curated installers first, then repository packages, and falls back to an interactive AUR build only when `pacman -Si` cleanly reports a package as not found with healthy sync databases (refusing ambiguous fallback on database or pacman errors). During interactive terminal AUR installs, Omasync performs an optional offline-safe RPC preflight check to warn if a package is absent from the AUR before running `yay`. Check what installers do: Omarchy's terminal installer also switches the default. Removals use pacman's transaction prompt.

## Extras

<img src="docs/screenshots/extras.png" width="556" alt="Extras showing Launchers folders for Web, TUI, and System with counts and saved preferences">

Choose **1 Launchers**, **2 Plugins**, or **3 Themes**. The Launchers view starts with **Web**, **TUI**, and **System** folders. Plugins and Themes each show a flat list. Press `/` to search the active view. Apps and Extras remember their folders and cursor positions separately.

Use `omasync list extras launchers|plugins|themes|all` in scripts. Only the CLI offers `all` for Extras. Native shortcuts created by other apps or Steam are omitted from both Apps and Extras lists and remain visible to `omasync apps`.

### Stock launchers

The Omarchy logo identifies bundled shortcuts. Use **Install** to restore a regional shortcut once or **Keep installed** to save its name in `[launchers.omarchy].install`. Use desktop filenames without `.desktop` for `install`, `remove`, and `ignore`. System shortcuts show the desktop file's name, agent shortcuts show friendly names, and all remain searchable by filename.

Launcher details show **Opens** with the web address, or the program name for TUI and System shortcuts, plus **Command found** for TUI and System shortcuts. **Opens** omits URL credentials, query strings, fragments, and command arguments. It is left out when the target is unclear. The adoption form shows an unmanaged shortcut's full target so you can review it before saving. Removing a TUI or System shortcut does not uninstall the app.

Preferences merge by stock name across layers, and custom definitions cannot reuse stock names.

### Custom launchers

Create a shortcut through Omarchy's **Install → Web App** or **Install → TUI**, or use **Create launcher** in Omasync. To adopt an unmanaged shortcut, open it under **Extras → Launchers**, review its target, choose a scope and icon, and select **Keep installed**.

- **Existing** captures the installed image when available. Review captured PNGs before staging them, and track the configuration file if it is new.
- **Themed** searches user and built-in templates and identifies the active icon set. Click a selected suggestion again to restore your filter. **N/A** means the preview is unavailable.
- **Default** omits the icon field and uses the standard web or terminal icon.

Saving an icon choice also updates a recognized installed shortcut immediately, including its PNG, when the chosen scope is the one in effect on this machine. To change a saved launcher's icon, open it, select **Change icon**, choose **Existing**, **Themed**, or **Default**, and save it to the selected scope. Preview either change in the CLI with `omasync apps remember 'launcher:Docs' install shared --icon theme --icon-name docs --dry-run`. Omit `--dry-run` to save, or replace the icon options with `--icon existing` or `--icon default`.

To give a custom launcher an icon that automatically matches Omarchy's active theme (like built-in Papercraft or Arcade icons), save an SVG template using Omarchy's palette placeholders (`{{ icon_main }}`, `{{ icon_main_end }}`, `{{ icon_mark }}`, `{{ icon_shadow }}`) to `~/.config/omarchy/icons/<set>/<slug>.svg.tpl` (check your active set with `omarchy-icons-current`), run `omarchy-theme-set-icons`, reference the theme icon name without `.png` (`icon = "<slug>"`) in `[[launchers.web]]` or `[[launchers.tui]]`, and track the `.svg.tpl` file in your dotfiles. On fresh setups and applies, `omasync setup` and `omasync apply` automatically run `omarchy-theme-set-icons` whenever custom `.svg` or `.svg.tpl` files exist under `~/.config/omarchy/icons/`.

```sh
omasync apps create
omasync apps create web Docs https://docs.example.org/ web-browser shared
omasync apps create tui Monitor btop utilities-terminal shared float
omasync apps remember 'launcher:Docs' remove laptop
omasync apps remember 'launcher:Docs' forget laptop
omasync plan
```

An equivalent shared configuration looks like this:

```toml
[[launchers.web]]
name = "Docs"
url = "https://docs.example.org/"
icon = "web-browser"

[[launchers.tui]]
name = "Monitor"
command = "btop"
style = "float"
icon = "utilities-terminal"
```

Use a theme icon name or a PNG file in `~/.config/omasync/icons/`. During creation you can supply a local PNG path. Leave the web icon blank to have Omasync try common favicon paths on the HTTPS origin, with a browser icon as fallback. This lookup only happens during creation, after confirmation or with `--yes`. Local preferences store PNGs in `~/.local/state/omasync/icons/`. Review URLs for private paths, tokens, or account details before sharing.

Definitions match by name. A profile or local definition replaces the whole entry. **Keep removed** saves `state = "remove"` and **Clear preference** clears the entry from the chosen scope. Preview and apply changes to recreate missing launchers, repair changed targets or icons, or remove shortcuts. Uninstalling a custom shortcut also deletes its installed icon when that shortcut names it and no other shortcut uses it, and leaves the underlying app in place. Omasync never replaces an installed icon that another launcher uses. If it cannot check every launcher, it keeps the icon and refuses the replacement. If Omarchy later ships a launcher with the same name as a saved custom one, clear the custom entry with `omasync apps remember launcher:NAME forget SCOPE`. Clearing a preference or changing its icon deletes the saved PNG when no other scope uses it, along with the icons folder if that leaves it empty. Omasync backs up both files first, and previews list them.

Omasync adds missing sections in this order: `[sync]`, `[notifications]`, `[apps]`, `[setup]`, `[defaults]`, `[plugins]`, `[themes]`, `[launchers.omarchy]`, `[[launchers.web]]`, and `[[launchers.tui]]`. It edits existing sections and launchers in place, never reorders them, and keeps sorted launcher lists sorted, so you can arrange the file however you like.

Omasync uses Omarchy's native installers to generate `.desktop` files. It supports simple HTTPS web apps and single executable names for terminal apps with `tile` or `float` windows. Install the terminal program separately. Launchers with extra actions, shell commands, or custom arguments require manual review. Omasync won't overwrite an unrecognized launcher.

### Plugins and themes

Use **Keep installed** to request installation during setup or apply. **Skip install** suppresses installation in the selected scope and leaves an existing checkout in place. **Clear preference** removes that scope's choice. **Install** and **Uninstall** act immediately. Uninstalling leaves the saved preference intact, so a later apply may reinstall the item.

Both `[plugins]` and `[themes]` accept `install` and `skip` lists of HTTPS GitHub URLs with an optional `.git` suffix and optional `@<40-hex-commit>` pin. Layers match by owner and repository regardless of case, suffix, or pin. For example, put a shared theme's URL under `[themes].skip` in `local.toml` to omit it on one machine.

```toml
[plugins]
install = ["https://github.com/example/studio-clock"]

[themes]
install = ["https://github.com/example/omarchy-harbor-theme@0123456789abcdef0123456789abcdef01234567"]
```

Run `omasync themes [list|all|unmanaged]` or `omasync plugins [list|all|unmanaged]` to inspect the inventory. These independent previews use the example configuration above. Removal requires an installed checkout. For plugins, replace `themes` with `plugins` and supply the plugin URL or ID.

```sh
omasync themes adopt shared --dry-run
omasync themes keep https://github.com/example/omarchy-harbor-theme shared --dry-run
omasync themes skip harbor local --dry-run
omasync themes forget harbor local --dry-run
omasync themes install harbor --dry-run
omasync themes remove harbor --dry-run
```

Use a URL, installed plugin ID, installed theme folder, or configured theme slug as the target. For duplicate origins, inventory names include a `#<folder>` suffix. Use the installed ID or folder to disambiguate. Interactive `adopt` lets you choose per item. An explicit scope with `--yes` saves all supported candidates as **Keep installed**. Choosing **Skip** during interactive adoption writes a local exclusion.

The panel labels linked checkouts, active themes, and unsupported remotes. Details show the expected folder and any pin drift. `omasync plan` and `omasync doctor` report unmanaged Git installs and pin drift (`ahead`, `diverged`, or `unavailable`) without revealing raw unsupported origins.

Omasync verifies staged checkouts before installation and never replaces existing folders. **Plugins run unsandboxed.** Review their code before confirming. Noninteractive plugin installs require both `--yes` and `--trust-plugins`, including through setup, apply, profile use, and `apps install plugin:...`. See [security checks](SECURITY.md#plugins-and-themes) for removal safeguards.

The combined CLI also accepts `omasync apps install|remove plugin:TARGET` and `theme:TARGET`. With `omasync apps remember`, these targets accept `install`, `skip`, or `forget`. Changing between install and skip preserves an existing pin in the same scope unless you supply another pin.

Theme installs leave the active theme unchanged. Omasync strips the `omarchy-` prefix and `-theme` suffix and lowercases the repository name. The example above installs into `~/.config/omarchy/themes/harbor`. Check the plan for folder collisions and bundled theme warnings. Unpinned themes track their default branch with fast-forward pulls. Pinned themes use a detached commit. Track ordinary non-Git theme directories as dotfiles.

## Updates and privacy

The optional user timer checks local changes every two minutes and fetches `origin` when due. Repositories without `origin` get local checks only. Fetching never commits, pulls, pushes, or runs setup tasks. `omasync timer` shows its state, `omasync timer disable` stops it, and `omasync timer enable` starts it again.

**Settings → Check remote for updates** and `omasync settings checks 30m` edit `[sync].check_interval` in shared `~/.config/omasync/config.toml`. Choose `off`, `30m` (default), `1h`, or `4h`. The minimum interval is 15 minutes. If checks or local reminders are enabled and `omasync.timer` or `omasync.service` is inactive, missing, or failed, **Files → Changed** displays a clickable warning banner to enable the timer (`omasync timer enable`), run `omasync setup`, or inspect status in a terminal. Checkpoint and push the file to share the change. After a pull, the next timer tick reads it without Apply or a restart. A profile or local value overrides the shared choice. In `omasync settings --json`, `checks` is the effective interval and `sharedChecks` is the shared choice.

With checks off, manual Fetch, Pull, and Push still contact the remote. To keep fetching without remote alerts, set `remote_changes = false` under `[notifications]`. Set `default_changes = false` there to turn off reminders about changed default apps.

Setup copies the [example](examples/config.toml) only when the shared config is missing after checkout. The example sets `uncommitted_after = "24h"` and `unpushed_after = "4h"` under `[notifications]`. Setup preserves an existing file, including omitted keys. Edit **Settings → Settings files → Shared settings** to change either delay using minutes (`30m`), hours (`4h`), days (`1d`), or `"off"`. A delay missing from all layers disables that reminder.

Local reminders work with remote checks off. Each delay starts when the two-minute timer first observes the pending changes or outgoing commits on that machine. The timer resets the delay when it observes that condition has cleared.

Click any alert to open Omasync. All alerts stay until clicked, dismissed, replaced, or cleared. Dismissing a remote alert silences the same pending update. A new remote tip, a change in commit counts, or a different pull state can replace it. A successful pull clears the alert. Notifications contain commit counts, fixed messages, and the names of changed default apps, and keep paths and commit text out.

| Alert | When it appears |
| --- | --- |
| Omasync update available | A fast-forward is possible and incoming paths pass pull checks. |
| Omasync update needs review | Tracked edits or staged changes block a fast-forward. |
| Omasync branches diverged | Both branches have new commits. Integrate manually. |
| Omasync has unresolved conflicts | Git already reports unresolved conflicts with incoming commits pending. |
| Omasync pull blocked | The upstream is nonstandard or incoming paths fail safety checks. |
| Omasync has uncommitted changes | Tracked changes remain for the configured delay. |
| Omasync has unpushed commits | Local commits remain ahead for the configured delay. |
| Omarchy default changed | A default app changed on this machine and the settings do not have it. |

Each local reminder appears once while its condition remains true. A checkpoint that leaves no tracked changes clears the first reminder. A push that leaves no outgoing commits clears the second. The next timer tick picks up work resolved outside Omasync or a reminder disabled in the configuration.

Divergence alone does not establish a merge conflict. Pull checks again before making changes and only fast-forwards.

`omasync audit` compares the installed Omarchy defaults, routes, bindings, and shell layout with `omarchy-baseline.json`. Use `omasync audit save` after reviewing the changes. The bundled `omasync` agent skill covers maintenance. Update a published install with `omarchy plugin update braydonw.omasync`. For a linked checkout, update the checkout itself and run `omarchy restart shell`.

Before uninstalling, stop the background timer with `omasync timer disable`. Remove the integration symlinks, any shortcut you added to `~/.config/hypr/bindings.lua`, and the Bash source line. Keep the repo, local files, and backups.

## Development

Work happens on branches. Each pull request merges into `main` with its own version and changelog notes. The panel header shows the version, or the branch name when the plugin runs from any other branch. The Python tests use temporary home directories and local Git repositories. Run the last two checks on an Omarchy desktop; `scripts/look.py` renders the bar widget (or `--panel`) completely offscreen without opening a window on screen. The screenshots above use sample data.

```sh
python -B -m unittest discover -s tests -v
omarchy plugin validate .
python scripts/look.py . --set preview=dirty
```

See the [changelog](CHANGELOG.md) for release notes. Omasync is available under the [MIT license](LICENSE).

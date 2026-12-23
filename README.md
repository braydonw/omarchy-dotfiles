# Dotfiles for Omarchy

[![Latest tag](https://img.shields.io/github/v/tag/braydonw/omarchy-dotfiles?sort=semver&label=version&style=flat-square&color=607d45)](CHANGELOG.md)
[![Omarchy 4.6](https://img.shields.io/badge/Omarchy-4.6-475569?style=flat-square)](https://omarchy.org/)
[![Python 3.11 or newer](https://img.shields.io/badge/Python-3.11%2B-3776ab?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![Tests](https://img.shields.io/github/actions/workflow/status/braydonw/omarchy-dotfiles/tests.yml?branch=main&label=tests&style=flat-square)](https://github.com/braydonw/omarchy-dotfiles/actions/workflows/tests.yml)
[![License](https://img.shields.io/github/license/braydonw/omarchy-dotfiles?style=flat-square&color=64748b)](LICENSE)

Review changes, save Git checkpoints and manage apps from the Omarchy bar.
Share settings across machines while keeping hardware choices local.

<p align="center">
  <img src="docs/screenshots/overview.png" width="556" alt="Overview with four changed files, recent Git checkpoints and sync controls">
</p>

- [Use the keyboard](#panel) to inspect diffs, stage files and restore a checkpoint.
- [Manage apps](#apps) by comparing what's installed with what each machine should keep.
- [Create web and TUI launchers](#custom-launchers) and restore them on another machine.
- [Switch profiles](#shared-settings-and-profiles) to use a battery widget on a laptop and a UPS widget on a desktop.
- [Use the CLI](#cli) to preview changes or export status as JSON.

Dotfiles uses a bare Git repository with `$HOME` as its work tree.
The plugin lives in a separate checkout. Your files and profiles stay in
your own repository.

## Install

Tested on Omarchy 4.6.1. You'll need Python 3.11 or newer, Git, gum and systemd
user services. GitHub setup uses the `gh` CLI. Review the plugin before enabling it.

```sh
omarchy plugin add https://github.com/braydonw/omarchy-dotfiles.git --enable
```

Choose a bar position, click the Dotfiles icon and select **Connect a repository**.
You can also start the setup wizard from a terminal:

```sh
~/.config/omarchy/plugins/bw.dotfiles/bin/dotfiles setup
```

<details>
<summary>Develop from a local checkout</summary>

If you cloned the plugin into `~/Work/omarchy-dotfiles`, skip `plugin add`
and link that checkout into the user plugins directory:

```sh
ln -s "$HOME/Work/omarchy-dotfiles" "$HOME/.config/omarchy/plugins/bw.dotfiles"
omarchy bar put bw.dotfiles --section right
```

Then run the setup wizard above.

</details>

### First setup

The wizard can adopt `~/.dotfiles`, connect another bare repo, create a
local one, browse your GitHub repositories or create a private GitHub repo.
For **HTTPS · GitHub CLI** and **SSH · Bitwarden**, the repository picker
uses your existing GitHub CLI session or offers browser sign-in. If `gh` is
missing, the wizard offers to install it. GitHub CLI manages the credentials.
If no credential store is available, `gh` can fall back to a plaintext file.
Check the storage location with `gh auth status`. If your Git name or email
is missing after checkout, the wizard offers to set it for this repository.

For **SSH · Bitwarden**, sign in to Bitwarden Desktop, unlock your vault and
turn on **Settings → App settings → Enable SSH agent**. Keep the app running.
Return to the wizard and press Enter to retry, or press `H` for GitHub CLI
over HTTPS. The SSH check looks for a key at `~/.bitwarden-ssh-agent.sock`.
GitHub must also recognize your public key. The SSH agent works without
the Bitwarden CLI.

For **HTTPS · Fine-grained token**, enter an existing `owner/repo`.
The wizard can open [GitHub's fine-grained token settings](https://github.com/settings/personal-access-tokens).
Limit access to that repository and grant **Contents: Read and write** for
sync. Enter the token only at Git's password prompt. Git uses `libsecret`
and your desktop keyring, with the repository path included in the lookup.
This option and **Manual Git URL** skip the picker. Manual URLs use your
existing Git credentials.

Only clone dotfiles you trust. They may include shell startup files, executable
bar widgets and bindings. Review the listed paths before restoring. Files that
would be replaced are copied under `~/.local/state/bw.dotfiles/backups/`.
Existing repos with an index keep their work tree. The wizard skips nested
repositories and protected credential paths during a fresh checkout.

Choose a machine profile and review the setup plan. You can select individual
operations and rerun `dotfiles apply` later. New configs are created from
`examples/`; explicitly track them through Files or `dotfiles add`. The CLI
and agent skill are symlinked from the plugin checkout. Open a new shell for
the optional Bash `df` shorthand. `df -h` still invokes the system utility.

### Resuming an interrupted install

Once you've selected a profile, `dotfiles apply` reviews what remains.
If a package installer fails during interactive setup or apply, you can retry,
skip it once, ignore it on this machine or stop. `--yes` and `--json` stop on
failure. Use `dotfiles apps remember NAME forget local` to clear a local override.

If `apps.install` includes `bitwarden-cli` and Arch requires a conflicting
Node.js LTS package, Dotfiles offers Bitwarden's standalone `bw` through
mise. It leaves system Node.js and your development tools in place. The local
mise setting lives in `~/.config/mise/conf.d/bw-dotfiles-bitwarden.toml`.
Check it with `mise which bw` and update it with `mise up bitwarden`.
Existing Arch installations still count as installed. Explicit `apps.packages`
and `apps.aur` entries keep their requested source.

## Panel

Click the icon or press **Super + Ctrl + G** after applying the sample binding.
If another action owns that shortcut, edit `[[keybindings.add]]` first.
Hover over an action icon to see its name. Press **Tab** to highlight an
action and see the same name at the bottom of the panel.

| Keys | Action |
| --- | --- |
| Left / Right | Change tabs, or cycle actions when an action is highlighted |
| 1 through 4 or Ctrl + Left / Right | Choose a view in Files or Apps. Press 2 in Apps for Catalog. |
| Up / Down, Enter | Select and open |
| Tab / Shift + Tab | Cycle footer actions |
| Space or Ctrl + click | Select multiple files |
| `/`, `D`, `R` | Search, show a diff, refresh |
| Escape | Back or close |

Open **Settings → Bar icons** for the full legend and current state.
The branch icon changes for edits, pending pushes, incoming commits,
divergence and errors. Fetch updates remote information. A local status check
cannot tell whether a remote has advanced. Sync, setup, restore, app installs
and other interactive operations open a terminal for review and authentication.

## CLI

Paths are home-relative or absolute under `$HOME`. Filenames are passed as
arguments, never interpolated into shell commands. Use `--` before a filename
starting with a dash. `dotfiles help` lists the commands. Use `--json` for
scripts, `--dry-run` for a read-only preview, and `--yes` only after review.
The generic dry run reports the proposed command and current local state.
`plan`, app installation dry runs and `migrate --dry-run` give specific details.

```sh
dotfiles status
dotfiles files tracked
dotfiles files untracked .config/nvim
dotfiles ignored
dotfiles add .config/nvim/init.lua
dotfiles untrack .config/example/state.json
dotfiles diff
dotfiles checkpoint "Update my editor"
dotfiles history
dotfiles compare abc1234
dotfiles restore abc1234 .config/nvim/init.lua
dotfiles fetch
dotfiles sync "Laptop changes"
```

`checkpoint` commits staged files and edits to tracked files. Use `--staged`
for the staged set alone. Finish partially staged files manually. No command
adds your whole home directory. The untracked browser starts with `.config`,
`.agents/skills`, `.local/bin` and home dotfiles. Drill into a folder to see
files. Ignore changes affect the home `.gitignore`. Git may require a parent
directory exception before a nested file can be unignored.

Checkpoints are normal commits. Restoring requires a clean tree and creates a
new commit, keeping later history. Package versions, secrets, other untracked
files and OS state are outside Git. Review `dotfiles plan` after a pull or
restore to reconcile machine settings. Pull only fast-forwards. Diverged
branches, conflicts, protected files or incoming changes with local edits
stop sync. For manual integration use `git --git-dir="$HOME/.dotfiles"
--work-tree="$HOME"` with the intended Git subcommand. Use `origin` and
matching local and remote branch names.

## Shared settings and profiles

<img src="docs/screenshots/profiles.png" width="556" alt="Profiles with desktop active and shared and laptop settings available">

`~/.config/dotfiles/config.toml` defines the shared setup. Layer
`profiles/<profile>.toml` and then `local.toml` on top. Lists merge by item
and the later action wins. A package removed in one profile can be installed
in another. Keep the local file, plugin checkout, credentials and caches out
of Git. The wizard adds repository-local excludes for its integration files.

```toml
version = 1

[apps]
install = ["vscode", "firefox", "bitwarden"]
remove = ["pinta"]
packages = [] # Force repository packages
aur = []      # Force an AUR installation

[webapps]
remove = ["Google Maps"]

[defaults]
browser = "firefox"

[bar]
enable = ["omarchy.power"]
disable = ["ups"]

[keybindings]
remove = ["SUPER + SHIFT + E"]

[[keybindings.replace]]
key = "SUPER + SHIFT + O"
description = "Editor"
omarchy = "editor"

[[keybindings.add]]
key = "SUPER + CTRL + G"
description = "Dotfiles"
panel = "bw.dotfiles"
```

Bindings support `panel`, `launch`, `omarchy`, `webapp` or `command`.
Review executable config before applying it. Keybindings are written in a
marked block in `~/.config/hypr/bindings.lua`. The CLI checks Hyprland after
changes. Plugin URLs in `plugins.install` must be HTTPS GitHub URLs.

```sh
dotfiles validate
dotfiles plan laptop
dotfiles profile use laptop
dotfiles apply
dotfiles doctor
```

For an existing repo tracking live `shell.json` or Superwhisper preferences,
review `dotfiles migrate --dry-run` and then `dotfiles migrate` with an empty
index. This backs up the originals, stages templates and ignore rules, and
keeps the live files on disk. Microphone selection and device counts stay
local. Profile and local overrides replace changed top-level JSON keys.
Widget definitions are stored with the templates so disabling a custom widget
doesn't erase its configuration. After changing settings in Omarchy, use
`dotfiles plan` to inspect differences. `dotfiles capture shared`, `dotfiles
capture laptop` or `dotfiles capture local` saves the current preferences.
Track new template files explicitly. `dotfiles apply` writes the configured
values back. Other files remain normal Git files.

## Apps

<img src="docs/screenshots/apps.png" width="556" alt="Apps showing pinned preferences beside native apps, web apps and terminal applications">

The pin marks a saved **Keep installed** or **Keep removed** preference.
The last column shows the current installation state. Search for `managed`
to see the saved preferences in the current view. Search by `Web App`, `TUI`
or `Native` to filter by type. Catalog shows installer categories in the list;
open a row for its type. Dotfiles reads launcher metadata without executing it
and uses Omarchy's shipped launcher when the local copy is missing. Custom
wrappers may appear as Native. The CLI keeps the `launcher:` prefix for commands.

`dotfiles apps defaults` reads `omarchy pkg defaults` for this hardware plus
the current region's launcher list. It also includes system packages. `catalog`
uses the Omarchy installer routes. `user` covers extra explicitly installed
packages, launchers and detected optional tools. `all` combines them.
Detection for multi-package installers and development environments is
approximate. Foreign packages only receive an AUR badge with local evidence
from yay or a recorded installation. No package inventory is sent online.

```sh
dotfiles apps unmanaged
dotfiles apps install firefox --dry-run
dotfiles apps remember firefox install desktop
dotfiles apps remember 'launcher:Google Maps' remove shared
dotfiles apps remember firefox forget desktop
```

Installing changes this machine. Saving a preference records future setup
intent. The resolver uses curated installers first, then repository packages,
then an interactive AUR build. Check what installers do: Omarchy's terminal
installer also switches the default. Removals use pacman's transaction prompt.
Stock launchers can be restored individually.

### Custom launchers

In **Apps**, select **Create launcher** to open the terminal wizard. For an
existing launcher, open **My apps**, search for `custom` and select **Keep
installed**. Review the target and choose a scope. The panel offers to stage
a captured PNG. Track the configuration file too if it's new.

```sh
dotfiles apps create
dotfiles apps create web Docs https://docs.python.org/ web-browser shared
dotfiles apps create tui Monitor btop utilities-terminal shared float
dotfiles apps remember 'launcher:Docs' remove laptop
dotfiles apps remember 'launcher:Docs' forget laptop
dotfiles plan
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

Use a theme icon name or a PNG file in `~/.config/dotfiles/icons/`. During
creation you can supply a local PNG path. Leave the web icon blank to have
Dotfiles try common favicon paths on the HTTPS origin, with a browser icon
as fallback. This lookup only happens during creation, after confirmation
or with `--yes`. Local preferences store PNGs in `~/.local/state/bw.dotfiles/icons/`.
Review URLs for private paths, tokens or account details before sharing.

Definitions match by name. A profile or local definition replaces the whole
entry. **Keep removed** saves `state = "remove"` and **Forget preference**
clears the entry from the chosen scope. Preview and apply changes to recreate
missing launchers, repair changed targets or icons, or remove shortcuts.
Removing a shortcut leaves its icon and the underlying app in place.

Dotfiles uses Omarchy's native installers to generate `.desktop` files.
It supports simple HTTPS web apps and single executable names for TUIs
with `tile` or `float` windows. Install the terminal program separately.
Launchers with extra actions, shell commands or custom arguments require
manual review. Dotfiles won't overwrite an unrecognized launcher.

## Updates and privacy

The optional user timer checks tracked files every two minutes. Background
network access defaults to off. `dotfiles settings checks 30m` opts this
machine into periodic Git fetches from `origin`; `dotfiles settings checks off`
disables them. Fetch never commits or deploys. Configure reminder intervals
in `[notifications]` as shown in the example. Use `off` to suppress reminders.
Notifications use fixed text and are sent once per pending state.

`dotfiles audit` compares the installed Omarchy defaults, routes, bindings and
shell layout with `omarchy-baseline.json`. Use `dotfiles audit save` after
reviewing the changes. The bundled `dotfiles` agent skill covers maintenance.
Update a published install with `omarchy plugin update bw.dotfiles`. For a
linked checkout, update the checkout itself and reload the shell plugins.

Before uninstalling, disable `bw-dotfiles.timer` with `systemctl --user
disable --now bw-dotfiles.timer`. Remove the integration symlinks and the
managed binding and Bash source line. Keep the repo, local files and backups.

## Development

The Python tests use temporary home directories and local Git repositories.
Run the last two checks on an Omarchy desktop. The screenshots above use
sample data.

```sh
python -B -m unittest discover -s tests -v
omarchy plugin validate .
omarchy agent look plugin . --set preview=dirty
```

See the [changelog](CHANGELOG.md) for release notes. Dotfiles is available
under the [MIT license](LICENSE).

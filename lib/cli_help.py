"""Text for `omasync help`, `omasync help COMMAND`, and `omasync COMMAND --help`."""

from common import clean, require

HELP = """Omasync: sync dotfiles, apps, defaults, launchers, plugins, and themes across
Omarchy machines from the bar or CLI.

Usage: omasync COMMAND [ARGUMENTS] [OPTIONS]
Paths are relative to $HOME, from any directory. Put -- before names that start with a dash.
Run omasync help COMMAND, or omasync COMMAND --help, for details and options.

Repository & files
  status                         Show the branch, sync state, and changed files
  files [VIEW] [FOLDER]          List changed, tracked, ignored, or untracked files
  diff [FILE]                    Show changes since the last checkpoint
  add | stage FILE ...           Start tracking files, or stage their changes
  unstage FILE ...               Remove changes from the staged set
  untrack FILE ...               Stop tracking files and keep the local copies
  untrack-ignore FILE ...        Untrack files and add them to ~/.gitignore
  ignore | unignore PATH ...     Add or remove ~/.gitignore rules
  discard FILE ...               Back up files, then restore them from HEAD
  edit FILE                      Open a file in your default editor

Checkpoints & sync
  checkpoint [MESSAGE]           Commit tracked changes
  checkpoint-files -- MESSAGE FILE ...
                                 Commit only these files
  checkpoint-push -- MESSAGE FILE ...
                                 Commit only these files, then push
  suggest -- FILE ...            Suggest a commit message online
  fetch                          Check origin for new checkpoints
  pull | push                    Fast-forward from origin, or publish checkpoints
  sync [MESSAGE]                 Pull, or checkpoint and push, as needed

History
  history [FILE]                 List checkpoints
  show HASH [file]               List a checkpoint's files, or show one file's diff
  compare HASH [FILE]            Compare a checkpoint with HEAD
  restore HASH [FILE ...]        Bring files back in a new checkpoint

Setup & maintenance
  setup                          Connect a repository and set up this machine
  plan [PROFILE]                 List pending changes without making them
  apply [PROFILE]                Review and make the pending changes
  profile [list | use NAME]      List profiles, or switch this machine to one
  validate                       Check the settings of every profile
  doctor                         Look for problems without changing anything
  timer [status | enable | disable]
                                 Control background checks
  audit [save]                   Compare Omarchy's defaults with the saved baseline

Apps & launchers
  apps [VIEW]                    List apps, launchers, plugins, and themes
  apps install | remove NAME     Install or remove one now
  apps remember NAME ACTION [SCOPE]
                                 Save a choice for future setups
  apps create [web | tui NAME TARGET ...]
                                 Create a launcher
  list apps | extras [VIEW]      List apps and extras separately, like the panel

Plugins & themes
  plugins | themes [VIEW]        List installed and saved plugins or themes
  plugins | themes adopt [SCOPE] Save unmanaged installs to your settings
  plugins | themes keep | skip | forget TARGET [SCOPE]
                                 Save or clear a choice
  plugins | themes install | remove TARGET
                                 Install or remove one now

Settings & defaults
  settings                       Show the current settings
  settings checks INTERVAL       Set how often to check origin
  settings model ID              Choose the model for suggestions
  models                         List the free models for suggestions
  defaults                       Compare default apps with your settings
  defaults save NAME | all [SCOPE]
                                 Save current default apps

Options
  -h, --help                     Show help for Omasync or a command
  -V, --version                  Show the version (also omasync version)
  --json                         Print JSON for scripts
  --dry-run                      Preview without changing anything
  --yes                          Skip confirmation, after you have reviewed
  --search TEXT                  List only matching paths (files)
  --staged                       Commit only the staged changes (checkpoint)
  --groups                       Suggest several checkpoints (suggest)
  --permissions                  List every tracked 0600 file (doctor)
  --trust-plugins                Allow plugin installs with --yes, after review
  --icon MODE, --icon-name NAME  Choose a launcher icon (apps remember)
  --expect-review TOKEN          Stop if anything changed since the preview
  --allow-secrets                Allow content that looks like a credential
  --allow-binary                 Allow content that cannot be scanned
  --allow-public                 Allow a push to a public repository
  --allow-unknown-visibility     Allow a push when visibility is unknown"""

_REVIEW = """  --expect-review TOKEN          Stop unless the preview still matches this token
  --allow-secrets                Allow content that looks like a credential
  --allow-binary                 Allow content that cannot be scanned"""
_PUSH = """  --allow-public                 Allow a push to a public repository
  --allow-unknown-visibility     Allow a push when visibility is unknown"""
_DRY_RUN = "  --dry-run                      Preview without changing anything"
_DRY_RUN_ORIGIN = "  --dry-run                      Check origin and preview, but save nothing"
_YES = "  --yes                          Skip confirmation, after you have reviewed"
_TRUST = "  --trust-plugins                Allow plugin installs with --yes, after review"

_EXTRAS = """Usage: omasync {section} [list|all|unmanaged]
       omasync {section} adopt [SCOPE]
       omasync {section} keep|skip|forget TARGET [SCOPE]
       omasync {section} install|remove TARGET

List, save, install, and remove {section}.
TARGET is a GitHub HTTPS URL or {name}.
SCOPE is shared, local, or a profile name.

  list, all       List installed and saved {section} (the default)
  unmanaged       List Git installs that your settings do not mention
  adopt           Choose which unmanaged {section} to save
  keep            Save a {kind} to install on future setups
  skip            Never offer a {kind} in this scope
  forget          Clear a saved choice
  install         Install a {kind} now
  remove          Remove an installed {kind} now

Options
{options}"""

COMMANDS = {
    "status": """Usage: omasync status

Show the branch, its upstream, incoming and outgoing checkpoints, the active
profile, and changed files. With --json, it also has the version and, when checks
or reminders are on, the state of the background timer.""",
    "files": """Usage: omasync files [changed|tracked|ignored|untracked] [FOLDER]
       omasync changed|tracked|ignored|untracked [FOLDER]

List files, optionally only those inside one folder. Without a view, files lists
tracked files. Untracked and ignored cover dotfiles and dotfolders in $HOME.

Options
  --search TEXT                  List only paths that contain this text, in any case""",
    "diff": """Usage: omasync diff [FILE]

Show changes since the last checkpoint, for one file or all tracked files. Diffs of
protected files are never shown.""",
    "add": """Usage: omasync add|stage|unstage|untrack|untrack-ignore|discard FILE ...
       omasync ignore|unignore PATH ...

Change which files the repository tracks. Only ignore and unignore accept folders.

  add, stage      Start tracking files, or stage their current changes
  unstage         Remove changes from the staged set and keep the files
  untrack         Stop tracking files and keep the local copies
  untrack-ignore  Untrack files and add them to ~/.gitignore
  ignore          Add files or folders to ~/.gitignore
  unignore        Remove rules from ~/.gitignore, or add an exception
  discard         Back up files, then restore them from HEAD after you confirm

Options
"""
    f"{_DRY_RUN}\n"
    "  --yes                          Skip the discard confirmation, after you have reviewed\n"
    f"{_REVIEW}",
    "edit": f"""Usage: omasync edit FILE

Open a file in your default editor. FILE can also be shared, local, or a profile
name, which opens those settings.

Options
{_DRY_RUN}""",
    "checkpoint": f"""Usage: omasync checkpoint [MESSAGE] [--staged]
       omasync commit [MESSAGE] [--staged]

Commit staged files and every change to tracked files. Without a message, Omasync
writes a short summary. Nothing is pushed.

Options
  --staged                       Commit only the staged changes, including partial ones
{_DRY_RUN}
{_REVIEW}""",
    "checkpoint-files": f"""Usage: omasync checkpoint-files -- MESSAGE FILE ...

Commit only these files and leave other changes alone. Pass '' as the message for a
short summary. Nothing is pushed.

Options
{_DRY_RUN}
{_REVIEW}""",
    "checkpoint-push": f"""Usage: omasync checkpoint-push -- MESSAGE FILE ...

Commit only these files, then push every outgoing checkpoint to origin after you
confirm. If the push fails, the checkpoint stays on this machine.

Options
{_DRY_RUN_ORIGIN}
{_YES}
{_REVIEW}
{_PUSH}""",
    "suggest": """Usage: omasync suggest [--groups] -- FILE ...

Send the changes in these files to a free OpenCode model and print a suggested commit
message. This is an online request. It never commits anything.

Options
  --groups                       Sort the files into several suggested checkpoints
  --dry-run                      Preview without sending anything""",
    "models": """Usage: omasync models

List the free OpenCode models that suggest can use. This is an online request. Choose
one with omasync settings model ID.""",
    "fetch": f"""Usage: omasync fetch

Check origin for new checkpoints without changing your files.

Options
{_DRY_RUN}""",
    "sync": f"""Usage: omasync sync [MESSAGE]
       omasync pull
       omasync push

Exchange checkpoints with origin after you confirm. Diverged branches, conflicts, and
incoming changes that would overwrite local edits stop it.

  sync            Pull when origin is ahead. Otherwise commit tracked changes and push
  pull            Fast-forward to origin
  push            Push outgoing checkpoints

Options
{_DRY_RUN_ORIGIN}
{_YES}
{_REVIEW}
{_PUSH}""",
    "history": """Usage: omasync history [FILE]

List checkpoints, newest first, for the repository or one file. With --json, each has
a sync state that says whether it is on this machine, on origin, or both.""",
    "show": """Usage: omasync show HASH [FILE]

List the files a checkpoint changed, or show what it changed in one file. Diffs of
protected files are never shown.""",
    "compare": """Usage: omasync compare HASH [FILE]

Show what changed between a checkpoint and HEAD, for all files or one file.""",
    "restore": f"""Usage: omasync restore HASH [FILE ...]

Bring back files from a checkpoint after you confirm. Without files, everything
tracked goes back to that checkpoint. This needs a clean tree, and adds a new
checkpoint so that later history is kept.

Options
{_DRY_RUN}
{_YES}
{_REVIEW}""",
    "setup": f"""Usage: omasync setup

Connect or create a repository, choose this machine's profile, and install the CLI
link and background timer. Then review the apps and settings to apply. Run it in a
terminal. It is safe to run again.

Options
{_DRY_RUN}
{_YES}
{_TRUST}""",
    "plan": """Usage: omasync plan [PROFILE]

List what apply would change on this machine, for the active profile or another one.
It never changes anything or runs setup tasks.""",
    "apply": f"""Usage: omasync apply [PROFILE]

Choose from the pending changes in omasync plan and make them. With PROFILE, this also
switches this machine to that profile, like omasync profile use. Run it in a terminal.

Options
  --dry-run                      Show the plan
{_YES}
{_TRUST}""",
    "profile": f"""Usage: omasync profile [list]
       omasync profile use NAME

List the profiles and the active one, or switch this machine to another profile and
choose which of its changes to make.

Options
  --dry-run                      Show the plan for that profile
{_YES}
{_TRUST}""",
    "validate": """Usage: omasync validate

Check that the shared, profile, and local settings are valid, and that the setup task
files of every profile are safe to run. It changes nothing and runs no tasks.""",
    "doctor": """Usage: omasync doctor [--permissions]

Look for problems with this machine, the repository, and your settings. Doctor is
read-only: it changes no files, runs no setup tasks, and does not contact origin. It
prints one line for each problem, or "No issues found."

It checks:
  Required commands   git, omarchy, pacman, gum, and hyprctl are installed
  Package databases   The pacman sync databases are present, readable, and not
                      corrupt. If not, run omarchy-update
  Repository          One is set up, its branch has an upstream, it has no Git
                      conflicts, and the last network check worked
  Sensitive files     No tracked path looks like it holds credentials
  Broken links        No tracked symlink points to a missing file
  Settings            The active profile's settings and setup task files are valid.
                      Doctor stops with an error if not
  Plugins and themes  Installs match their pinned commits, and every Git install is in
                      your settings
  Background timer    When checks or reminders are on, omasync.timer is installed and
                      running, and its last check worked

Options
  --permissions                  Also list every tracked file with 0600 permissions,
                                 which Git does not preserve on other machines""",
    "timer": f"""Usage: omasync timer [status|enable|disable]

Control the systemd user timer that checks for local changes every two minutes and
fetches origin when due. It never commits, pulls, or pushes.

  status          Show whether the timer is running (the default)
  enable          Start the timer now and at every login
  disable         Stop the timer and keep it installed, so enable works again

Set how often it checks origin with omasync settings checks.

Options
{_DRY_RUN}""",
    "audit": f"""Usage: omasync audit [save]

Compare Omarchy's packages, launchers, commands, bindings, and shell layout with the
saved baseline, such as after an Omarchy update. Use save to replace the baseline
after you confirm.

Options
{_DRY_RUN}
{_YES}""",
    "apps": f"""Usage: omasync apps [defaults|catalog|user|all|unmanaged]
       omasync apps install|remove NAME
       omasync apps remember NAME install|remove|ignore|packages|aur|skip|forget [SCOPE]
       omasync apps create [web|tui NAME TARGET [ICON [SCOPE [STYLE]]]]

List, install, and remove apps, launchers, plugins, and themes. NAME can start with
launcher:, plugin:, or theme:. SCOPE is shared (the default), local, or a profile name.

  install, remove Install or remove one now, after you confirm
  remember        Save a choice without installing or removing anything now:
                    install    Keep it installed
                    remove     Keep it removed (refused for protected packages)
                    ignore     Leave it out of unmanaged
                    packages   Save an exact repository package name
                    aur        Save an exact AUR package name
                    skip       Never offer this plugin or theme
                    forget     Clear the saved choice
  create          Create a web or terminal launcher. STYLE is tile or float. Without
                  details, it asks for them

Options
{_DRY_RUN}
{_YES}
{_TRUST}
  --icon existing|theme|default  Choose a saved launcher's icon (remember)
  --icon-name NAME               Theme icon to use with --icon theme (remember)
  --expect-review TOKEN          Stop unless the preview still matches this token""",
    "list": """Usage: omasync list apps [defaults|catalog|user|all]
       omasync list extras [launchers|plugins|themes|all]

List what the Apps and Extras tabs show. Use omasync apps for both in one list.""",
    "plugins": _EXTRAS.format(
        section="plugins",
        kind="plugin",
        name="an installed plugin ID",
        options=f"{_DRY_RUN}\n{_YES}\n{_TRUST}",
    ),
    "themes": _EXTRAS.format(
        section="themes", kind="theme", name="a theme folder name", options=f"{_DRY_RUN}\n{_YES}"
    ),
    "settings": f"""Usage: omasync settings
       omasync settings checks off|30m|1h|4h
       omasync settings model ID

Show this machine's profile, repository, model, check interval, and default apps, or
change a setting. omasync info also shows them.

  checks          Set how often to check origin, in the shared settings
  model           Choose the model for suggest on this machine. See omasync models

Options
{_DRY_RUN}""",
    "defaults": f"""Usage: omasync defaults
       omasync defaults save browser|terminal|editor|dictation|agent|all [SCOPE]

Compare this machine's default apps with your settings, or save the current ones. SCOPE
is shared, local, or the active profile. Without it, each default is saved where it is
already set, or in shared.

Options
{_DRY_RUN}
  --expect-review TOKEN          Stop unless the preview still matches this token""",
    "help": """Usage: omasync help [COMMAND]
       omasync COMMAND --help

Show every command, or the details of one.""",
    "version": """Usage: omasync version
       omasync --version

Show the version, and the Git branch when it is not main.""",
}
ALIASES = {
    "commit": "checkpoint",
    "info": "settings",
    "pull": "sync",
    "push": "sync",
    **dict.fromkeys(("changed", "tracked", "untracked", "ignored"), "files"),
    **dict.fromkeys(
        ("stage", "unstage", "untrack", "untrack-ignore", "ignore", "unignore", "discard"), "add"
    ),
}
# The timer and panel run these, so help does not list them.
INTERNAL = {"tick", "paste", "file-page"}


def known(command):
    return command in COMMANDS or command in ALIASES or command in INTERNAL


def help_text(command=""):
    """Return the overview, or the help for one command or alias."""
    if not command:
        return HELP
    if command in INTERNAL:
        return f"omasync {command} is for the panel and background timer. You do not need to run it."
    topic = ALIASES.get(command, command)
    require(topic in COMMANDS, f"Unknown command: {clean(command)}. Use omasync help.")
    return COMMANDS[topic]

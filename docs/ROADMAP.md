# Roadmap

Potential future features and improvements for Dotfiles for Omarchy. Items here are exploratory ideas rather than committed release plans.

## Guided setup and post-install flows

Extend `dotfiles setup` and `dotfiles apply` so fresh machine setup handles as much as possible automatically and walks the user through unavoidable manual steps at the right time, instead of relying on static notes.

### Goals

- **Order of operations based on selected apps:** Run setup stages in a predictable precedence order derived from the apps and profiles being installed, for example:
  1. Credential and authentication foundations first (password manager, SSH agent, CLI logins) so later steps can authenticate cleanly.
  2. Networking and sync tools (VPN, mesh networking services, cloud storage).
  3. Core packages, plugins, custom launchers, and automated setup tasks.
  4. Interactive and manual finish steps last.
- **App-aware setup flows:** Support optional per-app or task-attached setup flows that only trigger when the corresponding app or profile is active.
- **Automate what's safe, prompt for the rest:** Handle repeatable machine actions after review (such as enabling optional system services or verifying prerequisites), then present an interactive checklist for steps that require human interaction (signing into desktop or web apps, selecting machine-local hardware like a microphone, or creating local secret files).
- **Resumable local progress:** Record completed interactive steps locally under `~/.local/state/dotfiles/` (alongside setup task fingerprints) so skipped or interrupted steps can be resumed later via `dotfiles plan` and `dotfiles apply`, without re-prompting for completed ones.

# Only interactive shells source this. Leave disk usage invocations with coreutils.
if [[ ${BASH_ALIASES[dotfiles]-} == 'git --git-dir=$HOME/.dotfiles --work-tree=$HOME' ]]; then
  unalias df dotfiles dfs dft dfd dfl dfa dfr 2>/dev/null || :
  unset -f dfp 2>/dev/null || :
fi
df() {
  case "${1-}" in
    status|diff|files|tracked|untracked|ignored|add|stage|unstage|untrack|untrack-ignore|ignore|unignore|discard|commit|checkpoint|checkpoint-files|checkpoint-push|models|suggest|history|compare|restore|fetch|push|pull|sync|plan|apply|capture|profile|apps|doctor|audit|validate|setup|migrate|settings|help)
      dotfiles "$@" ;;
    *) command df "$@" ;;
  esac
}
complete -W 'status diff files tracked untracked ignored add stage unstage untrack untrack-ignore ignore unignore discard commit checkpoint checkpoint-files checkpoint-push models suggest history compare restore fetch push pull sync plan apply capture profile apps doctor audit validate setup migrate settings help' -o default dotfiles df

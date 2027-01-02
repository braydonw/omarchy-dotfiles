# Interactive Bash tab completion for omasync.
_omasync_complete() {
    local cur="${COMP_WORDS[COMP_CWORD]}"
    local prev="${COMP_WORDS[COMP_CWORD-1]}"
    local commands='status diff files changed tracked untracked ignored add stage unstage untrack untrack-ignore ignore unignore discard commit checkpoint checkpoint-files checkpoint-push models suggest history compare show restore fetch push pull sync plan apply profile apps list plugins themes doctor audit validate setup settings defaults timer edit help'
    local extra_commands='list all unmanaged adopt keep skip forget install remove'
    case "$prev" in
        list)
            COMPREPLY=( $(compgen -W 'apps extras' -- "$cur") )
            ;;
        apps)
            if [[ ${COMP_WORDS[1]} == list ]]; then
                COMPREPLY=( $(compgen -W 'defaults catalog user all' -- "$cur") )
            else
                COMPREPLY=( $(compgen -W 'defaults catalog user all unmanaged create remember install remove' -- "$cur") )
            fi
            ;;
        extras)
            if [[ ${COMP_WORDS[1]} == list ]]; then
                COMPREPLY=( $(compgen -W 'launchers plugins themes all' -- "$cur") )
            fi
            ;;
        create)
            if [[ ${COMP_WORDS[1]} == apps ]]; then
                COMPREPLY=( $(compgen -W 'web tui' -- "$cur") )
            fi
            ;;
        defaults)
            if [[ ${COMP_WORDS[1]} == defaults ]]; then
                COMPREPLY=( $(compgen -W 'save' -- "$cur") )
            fi
            ;;
        save)
            if [[ ${COMP_WORDS[1]} == defaults ]]; then
                COMPREPLY=( $(compgen -W 'agent browser dictation editor terminal all' -- "$cur") )
            fi
            ;;
        timer)
            if [[ ${COMP_WORDS[1]} == timer ]]; then
                COMPREPLY=( $(compgen -W 'status enable' -- "$cur") )
            fi
            ;;
        --icon)
            COMPREPLY=( $(compgen -W 'existing theme default' -- "$cur") )
            ;;
        plugins|themes)
            COMPREPLY=( $(compgen -W "$extra_commands" -- "$cur") )
            ;;
        suggest)
            if [[ $cur == -* ]]; then
                COMPREPLY=( $(compgen -W '--groups --dry-run --json --panel' -- "$cur") )
            fi
            ;;
        *)
            if [[ ${COMP_WORDS[1]} == defaults ]]; then
                if (( COMP_CWORD == 4 )); then
                    local line scope scopes=(shared local)
                    local pattern='^[[:space:]]*(machine[[:space:]]*([.]|=[[:space:]]*[{])[[:space:]]*)?profile[[:space:]]*=[[:space:]]*["'\''"]([A-Za-z0-9_][A-Za-z0-9._+-]*)["'\''"]'
                    while IFS= read -r line || [[ -n $line ]]; do
                        if [[ $line =~ $pattern ]]; then scopes+=("${BASH_REMATCH[3]}"); fi
                    done 2>/dev/null < "$HOME/.config/omasync/local.toml"
                    COMPREPLY=()
                    for scope in "${scopes[@]}"; do
                        [[ $scope == "$cur"* && " ${COMPREPLY[*]} " != *" $scope "* ]] && COMPREPLY+=("$scope")
                    done
                fi
            elif [[ ${COMP_WORDS[1]} == apps && ${COMP_WORDS[2]} == remember && $cur == -* ]]; then
                COMPREPLY=( $(compgen -W '--icon --icon-name --dry-run --expect-review' -- "$cur") )
            else
                COMPREPLY=( $(compgen -W "$commands" -- "$cur") )
            fi
            ;;
    esac
}
complete -F _omasync_complete -o default omasync

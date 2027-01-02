# Interactive Bash tab completion for omasync.
_omasync_profiles() {
    # compgen -W expands its words, so only offer names that Omasync accepts.
    local file name valid='^[A-Za-z0-9_][A-Za-z0-9._+-]*$'
    for file in "$HOME"/.config/omasync/profiles/*.toml; do
        name="${file##*/}"
        name="${name%.toml}"
        [[ $name =~ $valid && $name != shared && $name != local ]] && printf '%s\n' "$name"
    done
}
_omasync_complete() {
    local cur="${COMP_WORDS[COMP_CWORD]}"
    local commands='status diff files changed tracked untracked ignored add stage unstage untrack untrack-ignore ignore unignore discard commit checkpoint checkpoint-files checkpoint-push models suggest history compare show restore fetch push pull sync plan apply profile apps list plugins themes doctor audit validate setup settings info defaults timer edit help version'
    local review='--dry-run --expect-review --allow-secrets --allow-binary'
    local push='--yes --allow-public --allow-unknown-visibility'
    # Words before the cursor without flags and their values, so words[0] is the command.
    local words=() word flag='' value_of='' joined='' only_words='' after_value='' i
    for (( i = 1; i < COMP_CWORD; i++ )); do
        word="${COMP_WORDS[i]}"
        if [[ ( $word == : || $word == = || -n $joined ) && ( -n $after_value || ${#words[@]} -gt 0 ) ]]; then
            # Bash splits words such as launcher:Docs at the colon. Skip the rest of a flag's value.
            [[ -z $after_value ]] && words[${#words[@]}-1]+="$word"
            if [[ $word == : || $word == = ]]; then joined=1; else joined=''; fi
            continue
        fi
        after_value=''
        if [[ -n $only_words ]]; then
            words+=("$word")
        else
            case "$word" in
                --) only_words=1 ;;
                --search|--expect-review|--icon|--icon-name|--max-bytes|--max-chars)
                    flag=$word
                    if [[ ${COMP_WORDS[i+1]} == = ]]; then i=$(( i + 1 )); fi
                    i=$(( i + 1 ))
                    if (( i >= COMP_CWORD )); then
                        value_of=$flag
                    elif [[ ${COMP_WORDS[i]} == : || ${COMP_WORDS[i]} == = ]]; then
                        joined=1
                    fi
                    after_value=1
                    ;;
                -*) ;;
                *) words+=("$word") ;;
            esac
        fi
    done
    local cmd="${words[0]}" sub="${words[1]}" count=${#words[@]} choices=''
    # Without a match, Bash completes file names.
    COMPREPLY=()
    if [[ -n $value_of ]]; then
        [[ $cur == = ]] && cur=''
        [[ $value_of == --icon ]] && COMPREPLY=( $(compgen -W 'existing theme default' -- "$cur") )
        return 0
    fi
    [[ -n $joined || $cur == : || $cur == = ]] && return 0

    if [[ $cur == -* && -z $only_words ]]; then
        choices='--help --json'
        case "$cmd" in
            '') choices+=" --version --search --staged --groups --permissions --trust-plugins --icon --icon-name $review $push" ;;
            files|changed|tracked|untracked|ignored) choices+=' --search' ;;
            checkpoint|commit) choices+=" --staged $review" ;;
            add|stage|unstage|untrack|untrack-ignore|ignore|unignore|checkpoint-files) choices+=" $review" ;;
            discard|restore) choices+=" --yes $review" ;;
            checkpoint-push|push|pull|sync) choices+=" $review $push" ;;
            suggest) choices+=' --groups --dry-run' ;;
            doctor) choices+=' --permissions' ;;
            setup|apply|profile|plugins) choices+=' --dry-run --yes --trust-plugins' ;;
            themes|audit) choices+=' --dry-run --yes' ;;
            defaults) choices+=' --dry-run --expect-review' ;;
            fetch|edit|settings|timer) choices+=' --dry-run' ;;
            apps)
                case "$sub" in
                    remember) choices+=' --icon --icon-name --dry-run --expect-review' ;;
                    *) choices+=' --dry-run --yes --trust-plugins' ;;
                esac
                ;;
        esac
        COMPREPLY=( $(compgen -W "$choices" -- "$cur") )
        return 0
    fi

    case "$cmd:$count" in
        :0|help:1) choices=$commands ;;
        files:1) choices='changed tracked ignored untracked' ;;
        plan:1|apply:1) choices="shared $(_omasync_profiles)" ;;
        profile:1) choices='list use' ;;
        profile:2) [[ $sub == use ]] && choices="shared $(_omasync_profiles)" ;;
        settings:1) choices='checks model' ;;
        settings:2) [[ $sub == checks ]] && choices='off 30m 1h 4h' ;;
        timer:1) choices='status enable disable' ;;
        audit:1|defaults:1) choices='save' ;;
        defaults:2) [[ $sub == save ]] && choices='agent browser dictation editor terminal all' ;;
        defaults:3)
            [[ $sub == save ]] || return 0
            local line scope scopes=(shared local)
            local pattern='^[[:space:]]*(machine[[:space:]]*([.]|=[[:space:]]*[{])[[:space:]]*)?profile[[:space:]]*=[[:space:]]*["'\''"]([A-Za-z0-9_][A-Za-z0-9._+-]*)["'\''"]'
            while IFS= read -r line || [[ -n $line ]]; do
                if [[ $line =~ $pattern ]]; then scopes+=("${BASH_REMATCH[3]}"); fi
            done 2>/dev/null < "$HOME/.config/omasync/local.toml"
            for scope in "${scopes[@]}"; do
                [[ $scope == "$cur"* && " ${COMPREPLY[*]} " != *" $scope "* ]] && COMPREPLY+=("$scope")
            done
            return 0
            ;;
        apps:1) choices='defaults catalog user all unmanaged create remember install remove' ;;
        apps:2) [[ $sub == create ]] && choices='web tui' ;;
        apps:3)
            if [[ $sub == remember ]]; then
                case "${words[2]}" in
                    launcher:*) choices='install remove ignore forget' ;;
                    plugin:*|theme:*) choices='install skip forget' ;;
                    *) choices='install remove ignore packages aur forget' ;;
                esac
            fi
            ;;
        apps:4) [[ $sub == remember ]] && choices="shared local $(_omasync_profiles)" ;;
        apps:6) [[ $sub == create ]] && choices="shared local $(_omasync_profiles)" ;;
        apps:7) [[ $sub == create && ${words[2]} == tui ]] && choices='tile float' ;;
        list:1) choices='apps extras' ;;
        list:2)
            case "$sub" in
                apps) choices='defaults catalog user all' ;;
                extras) choices='launchers plugins themes all' ;;
            esac
            ;;
        plugins:1|themes:1) choices='list all unmanaged adopt keep skip forget install remove' ;;
        plugins:2|themes:2) [[ $sub == adopt ]] && choices="shared local $(_omasync_profiles)" ;;
        plugins:3|themes:3)
            [[ $sub == keep || $sub == skip || $sub == forget ]] && choices="shared local $(_omasync_profiles)"
            ;;
    esac
    [[ -n $choices ]] && COMPREPLY=( $(compgen -W "$choices" -- "$cur") )
    return 0
}
complete -F _omasync_complete -o default omasync

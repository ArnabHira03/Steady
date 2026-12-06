#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
TODO_BIN="${TODO_BIN:-$HOME/.local/bin/todo}"
EWW_BIN="${EWW_BIN:-$HOME/.local/bin/eww}"

usage() {
    printf '%s\n' "usage: action.sh add [title] | toggle <id> | delete <id> | refresh" >&2
    exit 2
}

refresh() {
    local tasks
    if tasks="$("$TODO_BIN" list --json)"; then
        "$EWW_BIN" --config "$DIR" update tasks="$tasks" || true
        return 0
    fi
    return 1
}

[ "$#" -ge 1 ] || usage
command="$1"
shift

status=0
case "$command" in
    add)
        [ "$#" -le 1 ] || usage
        if [ "$#" -eq 1 ]; then
            title="$1"
        else
            title="$(cat)"
        fi
        "$TODO_BIN" add -- "$title" >/dev/null || status=$?
        ;;
    toggle | delete)
        [ "$#" -eq 1 ] || usage
        [[ "$1" =~ ^[0-9]+$ ]] || usage
        "$TODO_BIN" "$command" "$1" >/dev/null || status=$?
        ;;
    refresh)
        [ "$#" -eq 0 ] || usage
        refresh || status=$?
        exit "$status"
        ;;
    *)
        usage
        ;;
esac

refresh || true
exit "$status"

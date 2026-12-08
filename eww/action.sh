#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
STEADY_BIN="${STEADY_BIN:-$HOME/.local/bin/steady}"
EWW_BIN="${EWW_BIN:-$HOME/.local/bin/eww}"

usage() {
    printf '%s\n' "usage: action.sh add [title] | toggle <id> | delete <id> | remove <id> | switch <id> | list-new [name] | list-rename <id> [name] | list-delete <id> | refresh" >&2
    exit 2
}

valid_id() {
    [[ "$1" =~ ^[0-9]+$ ]] || usage
}

refresh() {
    local payload rc=0
    payload="$("$STEADY_BIN" state)" || rc=$?
    if [ "$rc" -ne 0 ]; then
        return "$rc"
    fi
    "$EWW_BIN" --config "$DIR" update "state=$payload" || true
    return 0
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
        "$STEADY_BIN" add -- "$title" >/dev/null || status=$?
        ;;
    toggle | delete | remove)
        [ "$#" -eq 1 ] || usage
        valid_id "$1"
        "$STEADY_BIN" "$command" "$1" >/dev/null || status=$?
        ;;
    switch)
        [ "$#" -eq 1 ] || usage
        valid_id "$1"
        "$STEADY_BIN" switch --id "$1" >/dev/null || status=$?
        ;;
    list-delete)
        [ "$#" -eq 1 ] || usage
        valid_id "$1"
        "$STEADY_BIN" lists delete --id "$1" >/dev/null || status=$?
        ;;
    list-new)
        [ "$#" -le 1 ] || usage
        if [ "$#" -eq 1 ]; then
            name="$1"
        else
            name="$(cat)"
        fi
        "$STEADY_BIN" lists new -- "$name" >/dev/null || status=$?
        ;;
    list-rename)
        [ "$#" -ge 1 ] && [ "$#" -le 2 ] || usage
        valid_id "$1"
        if [ "$#" -eq 2 ]; then
            name="$2"
        else
            name="$(cat)"
        fi
        "$STEADY_BIN" lists rename --id "$1" -- "$name" >/dev/null || status=$?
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

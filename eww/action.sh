#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
TODO_BIN="${TODO_BIN:-$HOME/.local/bin/todo}"
EWW_BIN="${EWW_BIN:-$HOME/.local/bin/eww}"

usage() {
    printf '%s\n' "usage: action.sh add [title] | toggle <id> | delete <id> | remove <id> | switch <id> | list-new [name] | list-rename <id> [name] | list-delete <id> | refresh" >&2
    exit 2
}

valid_id() {
    [[ "$1" =~ ^[0-9]+$ ]] || usage
}

refresh() {
    local tasks lists rc=0 code
    local -a mappings=()
    if tasks="$("$TODO_BIN" list --json)"; then
        mappings+=("tasks=$tasks")
    else
        rc=$?
    fi
    if lists="$("$TODO_BIN" lists --json)"; then
        mappings+=("lists=$lists")
    else
        code=$?
        [ "$rc" -ne 0 ] || rc=$code
    fi
    if [ "${#mappings[@]}" -gt 0 ]; then
        "$EWW_BIN" --config "$DIR" update "${mappings[@]}" || true
    fi
    return "$rc"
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
    toggle | delete | remove)
        [ "$#" -eq 1 ] || usage
        valid_id "$1"
        "$TODO_BIN" "$command" "$1" >/dev/null || status=$?
        ;;
    switch)
        [ "$#" -eq 1 ] || usage
        valid_id "$1"
        "$TODO_BIN" switch --id "$1" >/dev/null || status=$?
        ;;
    list-delete)
        [ "$#" -eq 1 ] || usage
        valid_id "$1"
        "$TODO_BIN" lists delete --id "$1" >/dev/null || status=$?
        ;;
    list-new)
        [ "$#" -le 1 ] || usage
        if [ "$#" -eq 1 ]; then
            name="$1"
        else
            name="$(cat)"
        fi
        "$TODO_BIN" lists new -- "$name" >/dev/null || status=$?
        ;;
    list-rename)
        [ "$#" -ge 1 ] && [ "$#" -le 2 ] || usage
        valid_id "$1"
        if [ "$#" -eq 2 ]; then
            name="$2"
        else
            name="$(cat)"
        fi
        "$TODO_BIN" lists rename --id "$1" -- "$name" >/dev/null || status=$?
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

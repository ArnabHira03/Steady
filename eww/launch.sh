#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
EWW_BIN="${EWW_BIN:-$HOME/.local/bin/eww}"
TIMEOUT="${EWW_LAUNCH_TIMEOUT:-5}"
WINDOW="steady"

eww() {
    "$EWW_BIN" --config "$DIR" "$@"
}

ping_daemon() {
    eww ping >/dev/null 2>&1
}

if ! ping_daemon; then
    eww daemon >/dev/null 2>&1 || true
    tries="$(awk -v t="$TIMEOUT" 'BEGIN { n = int(t * 10); if (n < 1) n = 1; print n }')"
    until ping_daemon; do
        tries=$((tries - 1))
        if [ "$tries" -le 0 ]; then
            printf '%s\n' "launch.sh: eww daemon did not answer within ${TIMEOUT}s" >&2
            exit 1
        fi
        sleep 0.1
    done
fi

windows="$(eww active-windows 2>/dev/null || true)"
if ! printf '%s\n' "$windows" | awk -F': ' -v w="$WINDOW" '$1 == w || $2 == w { found = 1 } END { exit !found }'; then
    eww open "$WINDOW"
fi

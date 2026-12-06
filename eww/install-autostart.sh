#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
LAUNCH="$DIR/launch.sh"
AUTOSTART_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/autostart"
DESKTOP_FILE="$AUTOSTART_DIR/eww-todo.desktop"

if [[ "$LAUNCH" =~ ^[A-Za-z0-9_/.+,:@=-]+$ ]]; then
    exec_value="$LAUNCH"
else
    escaped="${LAUNCH//\\/\\\\\\\\}"
    escaped="${escaped//\"/\\\\\"}"
    escaped="${escaped//\`/\\\\\`}"
    escaped="${escaped//\$/\\\\\$}"
    escaped="${escaped//%/%%}"
    exec_value="\"$escaped\""
fi

mkdir -p "$AUTOSTART_DIR"
cat >"$DESKTOP_FILE" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Eww To-Do
Exec=$exec_value
Terminal=false
X-KDE-autostart-phase=2
DESKTOP
printf '%s\n' "$DESKTOP_FILE"

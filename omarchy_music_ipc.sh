#!/usr/bin/env bash
# One action to the music engine with no Python start-up, for the media keys: omarchy-music-ipc toggle
sock="${XDG_RUNTIME_DIR:-/run/user/$UID}/omarchy-music.sock"
printf '{"action":"%s"}\n' "${1:-status}" | socat - "UNIX-CONNECT:$sock" 2>/dev/null || exec omarchy-music "${1:-status}"

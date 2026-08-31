#!/usr/bin/env bash
# Ultra-fast 1ms socket IPC client for Omarchy Music Player
ACTION="${1:-status}"
ARG="${2:-}"

if [ -n "$ARG" ]; then
  PAYLOAD="{\"action\":\"$ACTION\",\"volume\":$ARG,\"index\":$ARG,\"folder\":\"$ARG\"}"
else
  PAYLOAD="{\"action\":\"$ACTION\"}"
fi

# Send directly to Unix domain socket
if [ -S "/tmp/omarchy_music.sock" ]; then
  exec socat - UNIX-CONNECT:/tmp/omarchy_music.sock <<< "$PAYLOAD"
else
  # Fallback to python starter if daemon not yet spawned
  exec /home/heaven/.local/bin/omarchy-music "$ACTION" "$ARG"
fi

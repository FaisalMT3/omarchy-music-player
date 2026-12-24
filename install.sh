#!/usr/bin/env bash
# Links everything to this folder, so the installed copy can never drift from the source.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
plugin="$HOME/.config/omarchy/plugins/local.music"
mkdir -p ~/.local/bin ~/.local/share/applications ~/.config/systemd/user "$(dirname "$plugin")"
ln -sfn "$here/omarchy_music.py" ~/.local/bin/omarchy-music
ln -sfn "$here/omarchy_music_ipc.sh" ~/.local/bin/omarchy-music-ipc
cp "$here/omarchy-music.desktop" ~/.local/share/applications/
cp "$here/omarchy-music.service" ~/.config/systemd/user/
if [ -d "$plugin" ] && [ ! -L "$plugin" ]; then gio trash "$plugin"; fi
ln -sfn "$here/plugin" "$plugin"
systemctl --user daemon-reload
systemctl --user enable omarchy-music
systemctl --user restart omarchy-music
omarchy-shell shell rescanPlugins

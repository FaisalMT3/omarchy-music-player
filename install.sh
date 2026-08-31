#!/usr/bin/env bash
# ==============================================================================
# Omarchy Local Music Player - 1-Click Installer
# ==============================================================================
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN_DIR="$HOME/.local/bin"
APP_DIR="$HOME/.local/share/applications"
PLUGIN_DIR="$HOME/.config/omarchy/plugins/local.music"

echo "🎵 Installing Omarchy Local Music Player..."

# 1. Create directories
mkdir -p "$BIN_DIR" "$APP_DIR" "$PLUGIN_DIR"

# 2. Install executables and symlinks
chmod +x "$SCRIPT_DIR/omarchy_music.py" "$SCRIPT_DIR/omarchy_music_ipc.sh"
ln -sf "$SCRIPT_DIR/omarchy_music.py" "$BIN_DIR/omarchy-music"
ln -sf "$SCRIPT_DIR/omarchy_music_ipc.sh" "$BIN_DIR/omarchy-music-ipc"

# 3. Install desktop launcher
cp "$SCRIPT_DIR/omarchy-music.desktop" "$APP_DIR/omarchy-music.desktop"
update-desktop-database "$APP_DIR" 2>/dev/null || true

# 4. Install Omarchy Bar Plugin
cp "$SCRIPT_DIR/plugin/BarWidget.qml" "$PLUGIN_DIR/BarWidget.qml"
cp "$SCRIPT_DIR/plugin/manifest.json" "$PLUGIN_DIR/manifest.json"

# 5. Restart shell if available
if command -v omarchy-restart-shell >/dev/null 2>&1; then
  echo "🔄 Reloading Omarchy Shell..."
  omarchy-restart-shell >/dev/null 2>&1 || true
fi

echo "✅ Installation complete!"
echo "Run 'omarchy-music play' or click the top bar widget to start listening."

# 🎧 Omarchy Local Music Player & Logitech Media Engine

[![Platform](https://img.shields.io/badge/platform-Arch%20Linux%20%7C%20Hyprland%20%7C%20Omarchy-blue.svg)](https://github.com/)
[![License](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Latency](https://img.shields.io/badge/IPC%20Latency-%3C3ms-brightgreen.svg)](https://github.com/)

A lightweight, ultra-low latency background music player and Omarchy top bar widget featuring a smooth sliding marquee with pixel-perfect freeze on pause/stop, multi-monitor support, independent app sound volume, and native hardware Logitech media key integration for Hyprland.

---

## ✨ Key Features

- **🏎️ Ultra-Fast 1ms Socket IPC**: Direct Unix domain socket client (`omarchy_music_ipc.sh`) responding in <3ms without Python startup delays.
- **📜 Smooth Sliding Marquee**: Real-time sliding song title on your top bar that **freezes in place at the exact pixel position** when paused or stopped.
- **🖥️ Dual / Multi-Monitor Ready**: Independent popup overlay bound to each screen's geometry.
- **🔊 Independent App Sound Volume**: Control the music player volume (`0%` to `130%`) with an interactive slider, mute button, or mouse wheel without changing the master system volume.
- **⌨️ Logitech Media Keys Integration**: Play, Pause, Next, Previous, and Stop hardware keys bound directly via Hyprland.
- **🔁 Infinite Playback Modes**: Loop All (`🔁`), Loop Track (`🔂`), and Sequential / Shuffle playback with gapless audio.
- **📁 Folder Switcher**: 1-click folder selection to switch music directories on the fly.

---

## 🚀 Quick Installation

1. **Clone the repository:**
   ```bash
   git clone https://github.com/FaisalMT3/omarchy-music-player.git
   cd omarchy-music-player
   ```

2. **Run the 1-click installer:**
   ```bash
   chmod +x install.sh
   ./install.sh
   ```

3. **Add the widget to your top bar:**
   In `~/.config/omarchy/shell.json`, add `"local.music"` to your `layout.right`:
   ```json
   "layout": {
     "right": [
       "local.music",
       "omarchy.system-update",
       "omarchy.clock"
     ]
   }
   ```

---

## ⌨️ Hyprland Logitech Media Key Setup

Add to `~/.config/hypr/bindings.lua` (or `hyprland.conf`):

```lua
-- Unbind defaults first
hl.unbind("XF86AudioPlay")
hl.unbind("XF86AudioNext")
hl.unbind("XF86AudioPrev")
hl.unbind("XF86AudioStop")

-- Bind to ultra-fast IPC client
o.bind("", "XF86AudioPlay", function() hl.exec("omarchy-music-ipc toggle") end)
o.bind("", "XF86AudioNext", function() hl.exec("omarchy-music-ipc next") end)
o.bind("", "XF86AudioPrev", function() hl.exec("omarchy-music-ipc prev") end)
o.bind("", "XF86AudioStop", function() hl.exec("omarchy-music-ipc stop") end)
```

---

## 💻 CLI Commands

```bash
# Basic Playback
omarchy-music play       # Start or resume playback
omarchy-music pause      # Pause (freezes marquee in place)
omarchy-music toggle     # Toggle Play / Pause
omarchy-music next       # Skip to next song
omarchy-music prev       # Previous song
omarchy-music stop       # Stop & seek to 0:00 (keeps metadata)

# Volume & Loops
omarchy-music volup      # Increase player volume (+5%)
omarchy-music voldn      # Decrease player volume (-5%)
omarchy-music mute       # Toggle mute
omarchy-music loop       # Cycle loops (All -> Track -> Off)
omarchy-music shuffle    # Toggle shuffle

# Folders & Status
omarchy-music folder ~/Music   # Switch music folder
omarchy-music status           # View live playback status
omarchy-music kill             # Cleanly terminate player daemon
```

---

## 📄 License

MIT License © 2026 Faisal Fahad Almutairi

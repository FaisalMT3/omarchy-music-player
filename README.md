# Omarchy Music

A small music player for Omarchy (Hyprland). One window, opened from the bar, that takes its colours from the system theme. It has no buttons: you click songs and drag things.

An engine runs in the background (Python and mpv, about 26 MB). The window and the bar label talk to it over a socket, so nothing polls. Playlists are plain `.m3u8` files next to the songs, so Syncthing can carry both to a phone and any player there can read them.

## Install

Needs `mpv`, `ffmpeg`, `yt-dlp`, `socat` and Omarchy with its Quickshell bar.

```bash
git clone https://github.com/FaisalMT3/omarchy-music-player.git
cd omarchy-music-player
./install.sh
omarchy-music folder ~/Music
```

`install.sh` links to this folder, so keep it where it is. Then add `"local.music"` to the bar layout in `~/.config/omarchy/shell.json`. After changing any `.qml` file, run `omarchy restart shell`.

To let the window float, so you can drag into it from the window behind, add this to `~/.config/hypr/hyprland.lua`:

```lua
o.window({ class = "^org.quickshell$", title = "^Music$" }, { float = true, center = true, size = "900 600" })
```

## Use

| Do this | To |
|---|---|
| Click a song | Play it |
| Click the cover or the title | Pause or resume |
| Drag the line at the bottom | Seek |
| Scroll over the playing song | Change the volume |
| Drag a song up or down in a playlist | Reorder it |
| Drag a song onto a playlist | Add it |
| Drag a song onto "drop for new playlist" | Start a playlist |
| Drag a song or playlist onto the bin | Remove it |
| Double-click a playlist | Rename it |
| Drag a YouTube link or audio files onto the bar label, then into the window | Add them |

A song dropped on the bin from a playlist only leaves that playlist. From All songs, its file goes to the system trash, and opening the bin lets you put it back.

A YouTube playlist stays linked: it is checked once a day and new songs are added.

Keys: type to search, Enter plays, Space pauses, Delete removes, Alt+Up/Down reorders, Ctrl+Z undoes, Ctrl+V adds a copied link, Esc closes.

A name too long for the bar label slides round while the song plays. On the label, click opens the window, right click pauses, middle click skips and scrolling changes the volume.

The window closes when another window gets the focus. That is why links go through the bar label: it opens the window under your drag. Letting go on the label itself adds to All songs.

## Commands

```bash
omarchy-music status | list
omarchy-music toggle | next | prev | stop
omarchy-music volume 40
omarchy-music add URL...       # YouTube song or playlist
omarchy-music folder ~/Music
```

For media keys, bind `omarchy-music-ipc toggle` (or `next`, `prev`, `stop`), which skips Python's start-up.

## Test

```bash
python3 test_omarchy_music.py
```

It runs the real engine in a throwaway home folder and does not touch your music.

## License

MIT

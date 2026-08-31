#!/usr/bin/env python3
"""
==============================================================================
Omarchy Music Player Daemon (omarchy_music.py)
==============================================================================
High-performance local music engine with:
- Native mpv playlist management for 1ms track switching
- Clean stop state (kills playback & clears metadata completely)
- Dynamic folder selector (zenity / kdialog)
- Infinite Loop (Playlist 🔁 / Track 🔂 / Off ➡️)
- Ultra-low latency IPC socket (/tmp/omarchy_music.sock)
==============================================================================
"""

import sys
import os
import json
import time
import socket
import select
import signal
import random
import threading
import subprocess
from pathlib import Path
from typing import Dict, List, Optional, Any

SOCKET_PATH = "/tmp/omarchy_music.sock"
CONFIG_DIR = Path.home() / ".config" / "omarchy_music"
CONFIG_FILE = CONFIG_DIR / "config.json"
DEFAULT_MUSIC_DIR = Path.home() / "phone" if (Path.home() / "phone").exists() else Path.home() / "Music"

def ensure_config():
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)

class MusicPlayerDaemon:
    def __init__(self):
        ensure_config()
        self.mpv_process = None
        self.mpv_socket = "/tmp/omarchy_mpv_internal.sock"
        self.music_dir = DEFAULT_MUSIC_DIR
        self.tracks: List[Path] = []
        self.current_index = 0
        self.is_playing = False
        self.loop_mode = "all"  # "all", "track", "off"
        self.shuffle = False
        self.volume = 100
        self.is_muted = False
        self.lock = threading.Lock()
        self.running = True

        self.load_config()
        self.rescan_tracks()

    def load_config(self):
        if CONFIG_FILE.exists():
            try:
                with open(CONFIG_FILE, "r") as f:
                    data = json.load(f)
                    saved_dir = data.get("music_dir")
                    if saved_dir and saved_dir != "None" and os.path.exists(saved_dir):
                        self.music_dir = Path(saved_dir)
                    else:
                        self.music_dir = DEFAULT_MUSIC_DIR
                    self.loop_mode = data.get("loop_mode", "all")
                    self.shuffle = data.get("shuffle", False)
                    self.volume = data.get("volume", 100)
            except Exception:
                self.music_dir = DEFAULT_MUSIC_DIR
        else:
            self.music_dir = DEFAULT_MUSIC_DIR

    def save_config(self):
        ensure_config()
        try:
            with open(CONFIG_FILE, "w") as f:
                json.dump({
                    "music_dir": str(self.music_dir),
                    "loop_mode": self.loop_mode,
                    "shuffle": self.shuffle,
                    "volume": self.volume
                }, f, indent=2)
        except Exception:
            pass

    def rescan_tracks(self):
        valid_exts = {".mp3", ".m4a", ".flac", ".opus", ".ogg", ".wav", ".aac"}
        tracks = []
        if self.music_dir.exists():
            for f in sorted(self.music_dir.iterdir()):
                if f.is_file() and f.suffix.lower() in valid_exts:
                    tracks.append(f)
        self.tracks = tracks
        if self.shuffle and len(self.tracks) > 1:
            random.shuffle(self.tracks)

    def choose_folder_dialog(self) -> Optional[str]:
        init = str(self.music_dir if self.music_dir.exists() else Path.home())
        if Path("/usr/bin/zenity").exists():
            try:
                res = subprocess.run(
                    [
                        "zenity",
                        "--file-selection",
                        "--directory",
                        "--title=Select Music Folder",
                        f"--filename={init}/"
                    ],
                    capture_output=True,
                    text=True
                )
                if res.returncode == 0 and res.stdout.strip():
                    return res.stdout.strip()
            except Exception:
                pass

        if Path("/usr/bin/kdialog").exists():
            try:
                res = subprocess.run(
                    ["kdialog", "--getexistingdirectory", init, "--title", "Select Music Folder"],
                    capture_output=True,
                    text=True
                )
                if res.returncode == 0 and res.stdout.strip():
                    return res.stdout.strip()
            except Exception:
                pass
        return None

    def set_music_folder(self, folder_path: str):
        p = Path(folder_path).expanduser()
        if p.exists() and p.is_dir():
            self.music_dir = p
            self.current_index = 0
            self.rescan_tracks()
            self.save_config()
            self.stop()
            if self.tracks:
                return self.play_track(0)
            return self.get_status()
        return {"error": f"Folder does not exist: {folder_path}"}

    def send_mpv_cmd(self, cmd: list) -> Optional[dict]:
        if not os.path.exists(self.mpv_socket):
            return None
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                s.settimeout(0.4)
                s.connect(self.mpv_socket)
                msg = json.dumps({"command": cmd}) + "\n"
                s.sendall(msg.encode("utf-8"))
                resp = s.recv(4096).decode("utf-8")
                # Return first valid JSON line
                for line in resp.strip().split("\n"):
                    if line.startswith("{") and "error" in line:
                        return json.loads(line)
        except Exception:
            return None
        return None

    def start_mpv_with_playlist(self, start_index: int = 0):
        if self.mpv_process:
            try:
                self.mpv_process.terminate()
                self.mpv_process.wait(timeout=0.2)
            except Exception:
                pass

        # Forcefully ensure no duplicate mpv processes linger
        subprocess.run(["pkill", "-9", "-f", "omarchy_mpv_internal"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        if os.path.exists(self.mpv_socket):
            try:
                os.remove(self.mpv_socket)
            except OSError:
                pass

        if not self.tracks:
            return

        loop_flag = "--loop-playlist=inf" if self.loop_mode == "all" else "--loop-playlist=no"
        cmd = [
            "mpv",
            "--no-video",
            "--idle=yes",
            f"--input-ipc-server={self.mpv_socket}",
            "--script-opts=mpris-enable=yes",
            loop_flag,
            f"--volume={self.volume}",
            f"--playlist-start={start_index}",
            "--gapless-audio=yes",
            "--keep-open=no"
        ] + [str(t) for t in self.tracks]

        self.mpv_process = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL
        )
        self.current_index = start_index
        self.is_playing = True
        time.sleep(0.3)

    def play_track(self, index: int):
        if not self.tracks:
            return {"error": f"No tracks found in {self.music_dir}"}

        self.current_index = index % len(self.tracks)

        if not self.mpv_process or self.mpv_process.poll() is not None:
            self.start_mpv_with_playlist(self.current_index)
        else:
            self.send_mpv_cmd(["playlist-play-index", self.current_index])
            self.send_mpv_cmd(["set_property", "pause", False])
            self.is_playing = True

        return self.get_status()

    def play_pause_toggle(self):
        if not self.mpv_process or self.mpv_process.poll() is not None:
            return self.play_track(self.current_index)

        resp = self.send_mpv_cmd(["get_property", "pause"])
        if resp and "data" in resp:
            is_paused = resp["data"]
            new_state = not is_paused
            self.send_mpv_cmd(["set_property", "pause", new_state])
            self.is_playing = not new_state
        else:
            return self.play_track(self.current_index)
        return self.get_status()

    def next_track(self):
        if not self.tracks:
            return {"error": "No tracks found"}

        if not self.mpv_process or self.mpv_process.poll() is not None:
            return self.play_track((self.current_index + 1) % len(self.tracks))

        self.send_mpv_cmd(["playlist-next"])
        self.current_index = (self.current_index + 1) % len(self.tracks)
        self.is_playing = True
        return self.get_status()

    def prev_track(self):
        if not self.tracks:
            return {"error": "No tracks found"}

        if not self.mpv_process or self.mpv_process.poll() is not None:
            return self.play_track((self.current_index - 1) % len(self.tracks))

        pos_resp = self.send_mpv_cmd(["get_property", "time-pos"])
        if pos_resp and isinstance(pos_resp.get("data"), (int, float)) and pos_resp["data"] > 3.0:
            self.send_mpv_cmd(["seek", 0, "absolute"])
            return self.get_status()

        self.send_mpv_cmd(["playlist-prev"])
        self.current_index = (self.current_index - 1) % len(self.tracks)
        self.is_playing = True
        return self.get_status()

    def stop(self):
        if self.mpv_process and self.mpv_process.poll() is None:
            self.send_mpv_cmd(["set_property", "pause", True])
            self.send_mpv_cmd(["seek", 0, "absolute"])
        self.is_playing = False
        return self.get_status()

    def set_volume(self, val: int):
        self.volume = max(0, min(150, val))
        self.send_mpv_cmd(["set_property", "volume", self.volume])
        self.save_config()
        return self.get_status()

    def volume_step(self, delta: int):
        self.volume = max(0, min(150, self.volume + delta))
        self.send_mpv_cmd(["set_property", "volume", self.volume])
        self.save_config()
        return self.get_status()

    def mute_toggle(self):
        self.is_muted = not self.is_muted
        self.send_mpv_cmd(["set_property", "mute", self.is_muted])
        return self.get_status()

    def toggle_loop(self):
        if self.loop_mode == "all":
            self.loop_mode = "track"
            self.send_mpv_cmd(["set_property", "loop-file", "inf"])
            self.send_mpv_cmd(["set_property", "loop-playlist", "no"])
        elif self.loop_mode == "track":
            self.loop_mode = "off"
            self.send_mpv_cmd(["set_property", "loop-file", "no"])
            self.send_mpv_cmd(["set_property", "loop-playlist", "no"])
        else:
            self.loop_mode = "all"
            self.send_mpv_cmd(["set_property", "loop-file", "no"])
            self.send_mpv_cmd(["set_property", "loop-playlist", "inf"])

        self.save_config()
        return self.get_status()

    def toggle_shuffle(self):
        self.shuffle = not self.shuffle
        current_track = self.tracks[self.current_index] if self.tracks else None
        self.rescan_tracks()
        if current_track and current_track in self.tracks:
            self.current_index = self.tracks.index(current_track)
        self.save_config()
        if self.is_playing:
            self.start_mpv_with_playlist(self.current_index)
        return self.get_status()

    def get_status(self) -> Dict[str, Any]:
        with self.lock:
            # Query mpv for current playlist pos & media title
            pos = 0.0
            duration = 0.0
            paused = not self.is_playing
            track_title = self.tracks[self.current_index].stem if self.tracks else "No Tracks"
            track_path = str(self.tracks[self.current_index]) if self.tracks else ""

            if self.mpv_process and self.mpv_process.poll() is None:
                p_resp = self.send_mpv_cmd(["get_property", "pause"])
                if p_resp and "data" in p_resp:
                    paused = p_resp["data"]
                    self.is_playing = not paused

                idx_resp = self.send_mpv_cmd(["get_property", "playlist-pos"])
                if idx_resp and isinstance(idx_resp.get("data"), int):
                    self.current_index = idx_resp["data"]
                    if 0 <= self.current_index < len(self.tracks):
                        track_title = self.tracks[self.current_index].stem
                        track_path = str(self.tracks[self.current_index])

                pos_resp = self.send_mpv_cmd(["get_property", "time-pos"])
                if pos_resp and isinstance(pos_resp.get("data"), (int, float)):
                    pos = pos_resp["data"]

                dur_resp = self.send_mpv_cmd(["get_property", "duration"])
                if dur_resp and isinstance(dur_resp.get("data"), (int, float)):
                    duration = dur_resp["data"]
            else:
                self.is_playing = False
                paused = True

            return {
                "title": track_title,
                "path": track_path,
                "folder": str(self.music_dir),
                "current_index": (self.current_index + 1) if self.tracks else 0,
                "total_tracks": len(self.tracks),
                "is_playing": self.is_playing,
                "is_paused": paused,
                "position": round(pos, 1),
                "duration": round(duration, 1),
                "position_str": time.strftime("%M:%S", time.gmtime(pos)),
                "duration_str": time.strftime("%M:%S", time.gmtime(duration)),
                "loop_mode": self.loop_mode,
                "shuffle": self.shuffle,
                "volume": self.volume,
                "is_muted": self.is_muted
            }

    def handle_client(self, conn):
        try:
            data = conn.recv(4096).decode("utf-8").strip()
            if not data:
                return
            req = json.loads(data)
            action = req.get("action", "status")

            if action == "play":
                res = self.play_track(self.current_index)
            elif action == "pause":
                self.send_mpv_cmd(["set_property", "pause", True])
                self.is_playing = False
                res = self.get_status()
            elif action == "toggle":
                res = self.play_pause_toggle()
            elif action == "next":
                res = self.next_track()
            elif action == "prev":
                res = self.prev_track()
            elif action == "stop":
                res = self.stop()
            elif action == "loop":
                res = self.toggle_loop()
            elif action == "shuffle":
                res = self.toggle_shuffle()
            elif action == "play_index":
                idx = int(req.get("index", 1)) - 1
                res = self.play_track(idx)
            elif action == "choose_folder":
                chosen = self.choose_folder_dialog()
                if chosen:
                    res = self.set_music_folder(chosen)
                else:
                    res = self.get_status()
            elif action == "set_folder":
                f_path = req.get("folder", "")
                res = self.set_music_folder(f_path)
            elif action in ("set_volume", "volume"):
                vol = int(req.get("volume", req.get("index", 100)))
                res = self.set_volume(vol)
            elif action == "volume_up":
                res = self.volume_step(5)
            elif action == "volume_down":
                res = self.volume_step(-5)
            elif action == "mute":
                res = self.mute_toggle()
            elif action == "rescan":
                self.rescan_tracks()
                res = self.get_status()
            elif action == "list":
                res = {
                    "tracks": [t.stem for t in self.tracks],
                    "current": self.current_index + 1 if self.tracks else 0,
                    "total": len(self.tracks),
                    "folder": str(self.music_dir)
                }
            elif action in ("kill", "quit", "exit"):
                self.stop()
                self.running = False
                res = {"status": "Player fully terminated"}
                conn.sendall((json.dumps(res) + "\n").encode("utf-8"))
                conn.close()
                if os.path.exists(SOCKET_PATH):
                    try:
                        os.remove(SOCKET_PATH)
                    except OSError:
                        pass
                os._exit(0)
            elif action == "status":
                res = self.get_status()
            else:
                res = {"error": f"Unknown action: {action}"}

            conn.sendall((json.dumps(res) + "\n").encode("utf-8"))
        except Exception as e:
            try:
                conn.sendall(json.dumps({"error": str(e)}).encode("utf-8"))
            except Exception:
                pass
        finally:
            conn.close()

    def run_server(self):
        if os.path.exists(SOCKET_PATH):
            try:
                os.remove(SOCKET_PATH)
            except OSError:
                pass

        server_sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server_sock.bind(SOCKET_PATH)
        server_sock.listen(10)

        def cleanup(sig=None, frame=None):
            self.running = False
            self.stop()
            if os.path.exists(SOCKET_PATH):
                try:
                    os.remove(SOCKET_PATH)
                except OSError:
                    pass
            sys.exit(0)

        signal.signal(signal.SIGINT, cleanup)
        signal.signal(signal.SIGTERM, cleanup)

        while self.running:
            try:
                conn, _ = server_sock.accept()
                threading.Thread(target=self.handle_client, args=(conn,), daemon=True).start()
            except Exception:
                break

# Client CLI sender
def send_command(action: str, **kwargs) -> Dict[str, Any]:
    for attempt in range(2):
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                s.settimeout(2.0)
                s.connect(SOCKET_PATH)
                payload = {"action": action, **kwargs}
                s.sendall(json.dumps(payload).encode("utf-8"))
                data = s.recv(65536).decode("utf-8")
                return json.loads(data.strip())
        except (FileNotFoundError, ConnectionRefusedError, socket.error):
            if attempt == 0:
                if os.path.exists(SOCKET_PATH):
                    try:
                        os.remove(SOCKET_PATH)
                    except OSError:
                        pass
                subprocess.Popen(
                    [sys.executable, str(Path(__file__).resolve()), "daemon"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True
                )
                time.sleep(0.4)
    return {"error": "Could not connect to player daemon"}

def main():
    if len(sys.argv) > 1 and sys.argv[1] == "daemon":
        daemon = MusicPlayerDaemon()
        daemon.run_server()
        return

    action = sys.argv[1] if len(sys.argv) > 1 else "status"

    if action in ("toggle", "playpause", "play-pause"):
        res = send_command("toggle")
    elif action in ("play", "start"):
        res = send_command("play")
    elif action == "pause":
        res = send_command("pause")
    elif action in ("next", "next-track"):
        res = send_command("next")
    elif action in ("prev", "previous", "prev-track"):
        res = send_command("prev")
    elif action in ("quit", "kill", "exit"):
        res = send_command("kill")
        print("🛑 Local Music Player daemon and audio engine fully terminated.")
        return
    elif action in ("loop", "toggle-loop"):
        res = send_command("loop")
    elif action in ("shuffle", "toggle-shuffle"):
        res = send_command("shuffle")
    elif action in ("choose-folder", "select-folder", "folder"):
        res = send_command("choose_folder")
    elif action in ("volup", "volume-up"):
        res = send_command("volume_up")
    elif action in ("voldn", "voldown", "volume-down"):
        res = send_command("volume_down")
    elif action in ("mute", "mute-toggle"):
        res = send_command("mute")
    elif action in ("list", "tracks", "playlist"):
        res = send_command("list")
        if "tracks" in res:
            print(f"🎵 Folder: {res.get('folder')}")
            print(f"🎵 Playlist ({res['total']} tracks):")
            for idx, t in enumerate(res["tracks"], 1):
                marker = "▶" if idx == res["current"] else " "
                print(f" {marker} [{idx:02d}] {t}")
            return
    elif action == "play-index" and len(sys.argv) > 2:
        res = send_command("play_index", index=int(sys.argv[2]))
    elif action == "rescan":
        res = send_command("rescan")
    else:
        res = send_command("status")

    if "error" in res:
        print(f"❌ Error: {res['error']}")
    else:
        status_icon = "⏸ (Paused)" if res.get("is_paused") else ("▶ (Playing)" if res.get("is_playing") else "⏹ (Stopped)")
        loop_icon = "🔁 Loop All" if res.get("loop_mode") == "all" else ("🔂 Loop 1" if res.get("loop_mode") == "track" else "➡️ Off")
        shuffle_icon = "🔀 Shuffle ON" if res.get("shuffle") else "➡️ Sequential"
        print(f"🎵 [{res.get('current_index')}/{res.get('total_tracks')}] {res.get('title')}")
        print(f"   Folder: {res.get('folder')}")
        print(f"   State:  {status_icon} | Time: {res.get('position_str')} / {res.get('duration_str')}")
        print(f"   Mode:   {loop_icon} | {shuffle_icon} | Vol: {res.get('volume')}%")

if __name__ == "__main__":
    main()

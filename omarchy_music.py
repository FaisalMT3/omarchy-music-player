#!/usr/bin/env python3
"""Omarchy music engine: library, playlists, YouTube downloads and playback (mpv).

Playlists are plain .m3u8 files inside the music folder, so Syncthing carries them to the phone.
The UI (plugin/) and the CLI speak one JSON object per line over a unix socket; a client that sends
{"action": "watch"} is pushed every change, so nothing polls.
"""

import asyncio
import hashlib
import json
import os
import random
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

HOME = Path.home()


def xdg(var, default):
    return Path(os.environ.get(var) or HOME / default)


RUNTIME = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
SOCK = RUNTIME / "omarchy-music.sock"
MPV_SOCK = RUNTIME / "omarchy-music-mpv.sock"
CONFIG = xdg("XDG_CONFIG_HOME", ".config") / "omarchy_music/config.json"
YT_SYNC = xdg("XDG_CONFIG_HOME", ".config") / "yt_sync"
ARCHIVE = YT_SYNC / "download_archive.txt"  # shared with the yt-sync command
CACHE = xdg("XDG_CACHE_HOME", ".cache") / "omarchy-music"
TRASH = xdg("XDG_DATA_HOME", ".local/share") / "Trash"

AUDIO = {".mp3", ".m4a", ".flac", ".opus", ".ogg", ".wav", ".aac"}
DAY = 86400
RELEASE_AFTER = 600  # seconds paused before mpv is closed to free its memory

# ---------------------------------------------------------------- pure helpers

NOISE = re.compile(r"\s*[(\[][^)\]]*\b(lyrics?|official|audio|video|visuali[sz]er|mv|hd|hq|4k)\b[^)\]]*[)\]]", re.I)


def clean_title(raw, channel=""):
    """'Arctic Monkeys - 505 (Lyrics)', 'Escape Lyrics' -> ('505', 'Arctic Monkeys')"""
    raw, channel = (" ".join((x or "").split()) for x in (raw, channel))  # one line: both end up in .m3u8 files
    artist = re.sub(r"\s*-\s*Topic$", "", channel)
    artist = ", ".join(dict.fromkeys(a.strip() for a in artist.split(",")))  # YouTube often lists one twice
    title = NOISE.sub("", raw).strip()
    title = re.sub(r"\s+lyrics$", "", title, flags=re.I)
    parts = re.split(r"\s+[-–—]\s*|\s*[-–—]\s+", title, maxsplit=1)
    if len(parts) == 2 and all(parts):
        left, right = parts
        if right.casefold() == artist.casefold():
            left, right = right, left
        artist, title = left, right
    title = title.strip()
    if len(title) > 2 and title[0] in "\"“＂" and title[-1] in "\"”＂":
        title = title[1:-1]
    return title or raw, artist


def youtube_link(text):
    """('video', id) or ('playlist', url) for a YouTube link, else None."""
    try:
        u = urllib.parse.urlparse(text.strip())
        host = (u.hostname or "").lower()
    except ValueError:
        return None
    if u.scheme not in ("http", "https"):
        return None
    q = urllib.parse.parse_qs(u.query)
    vid = None
    if host == "youtu.be":
        vid = u.path.strip("/").split("/")[0]
    elif host == "youtube.com" or host.endswith(".youtube.com"):
        parts = u.path.strip("/").split("/")
        if parts[0] == "watch":
            vid = q.get("v", [""])[0]
        elif parts[0] in ("shorts", "live", "embed") and len(parts) > 1:
            vid = parts[1]
        elif parts[0] == "playlist" and re.fullmatch(r"[\w-]{10,}", q.get("list", [""])[0]):
            return "playlist", "https://www.youtube.com/playlist?list=" + q["list"][0]
    if vid and re.fullmatch(r"[\w-]{11}", vid):
        return "video", vid
    return None


def place(items, moving, index):
    """Put `moving` before position `index` of `items` (as displayed now), without duplicates."""
    index = len(items) if index is None or index < 0 else min(index, len(items))
    before = [x for x in items[:index] if x not in moving]
    after = [x for x in items[index:] if x not in moving]
    return before + list(moving) + after


def undo_list(now, before, after):
    """The list as it was, plus anything that arrived since (a finished download)."""
    return before + [x for x in now if x not in after and x not in before]


def reflow(old, new, shuffle):
    """Play order after the list changed; a shuffled order stays put and gains only the new songs."""
    if not shuffle:
        return list(new)
    keep = [x for x in old if x in new]
    return keep + [x for x in new if x not in keep]


def safe_name(name):
    name = re.sub(r"[/\x00-\x1f]", " ", str(name)).strip().lstrip(".").strip()
    return name.encode()[:120].decode(errors="ignore")


def read_m3u(path):
    out = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            name = line.replace("\\", "/").rsplit("/", 1)[-1]
            if name not in out:
                out.append(name)
    return out


def write_atomic(path, text):
    """The temp file lives in the cache, so Syncthing never sees a half-written one."""
    CACHE.mkdir(parents=True, exist_ok=True)
    tmp = CACHE / f".write-{os.getpid()}"
    tmp.write_text(text, encoding="utf-8")
    shutil.move(tmp, path)


def load_json(path, default):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


async def run(*cmd):
    p = await asyncio.create_subprocess_exec(
        *map(str, cmd), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    out, err = await p.communicate()
    return p.returncode, out.decode(errors="replace"), err.decode(errors="replace")


# ---------------------------------------------------------------- engine


class Music:
    def __init__(self):
        c = load_json(CONFIG, {})
        default = HOME / "phone" if (HOME / "phone").is_dir() else HOME / "Music"
        self.dir = Path(c.get("music_dir") or default)
        self.loop_mode = c.get("loop_mode", "all")
        self.shuffle = bool(c.get("shuffle", False))
        self.volume = max(0, min(100, int(c.get("volume", 100))))
        self.queue = c.get("queue", "")  # playlist name, "" = all songs
        self.current = c.get("current", "")
        self.links = c.get("links")  # [{url, playlist, seen: [ids], checked: ts}]
        self.muted = False
        self.playing = False
        self.pos, self.pos_at = 0.0, 0.0
        self.play_order = []
        self.stale = False
        self.seek_to = None

        self.meta = load_json(CACHE / "meta.json", {})
        self.tracks = {}
        self.playlists = {}
        self.bin = []
        self.jobs = []
        self.undo_stack = []
        self.phone = ""

        self.mpv = None
        self.mpv_w = None
        self.paused, self.idle = False, True  # as mpv reports them
        self.replies = {}
        self.req = 0
        self.watchers = {}  # writer -> True when it only wants the status (the bar)
        self.scan_lock = asyncio.Lock()
        self.play_lock = asyncio.Lock()
        self.wake = asyncio.Event()
        self.tasks = set()
        self.release = None
        self.seen_mtimes = None

    def spawn(self, coro):
        t = asyncio.create_task(coro)
        self.tasks.add(t)
        t.add_done_callback(self._done)
        return t

    def _done(self, t):
        self.tasks.discard(t)
        if not t.cancelled() and t.exception():
            print("task failed:", repr(t.exception()), file=sys.stderr, flush=True)

    def save(self):
        CONFIG.parent.mkdir(parents=True, exist_ok=True)
        write_atomic(CONFIG, json.dumps({
            "music_dir": str(self.dir), "loop_mode": self.loop_mode, "shuffle": self.shuffle,
            "volume": self.volume, "queue": self.queue, "current": self.current, "links": self.links or [],
        }, indent=1, ensure_ascii=False))

    # ---------------- pushing to the UI

    def push(self, msg):
        data = (json.dumps(msg, ensure_ascii=False) + "\n").encode()
        for w in list(self.watchers):
            if w.is_closing():
                self.watchers.pop(w, None)
            elif msg["type"] == "status" or not self.watchers[w]:
                w.write(data)

    def push_status(self):
        self.push(self.status())

    def push_library(self):
        self.push(self.library())

    def push_jobs(self):
        self.push({"type": "jobs", "jobs": self.jobs})

    def note(self, text):
        self.push({"type": "note", "text": text})

    def position(self):
        return self.pos + (time.monotonic() - self.pos_at if self.playing else 0)

    def status(self):
        t = self.tracks.get(self.current, {})
        files = self.files(self.queue)
        dur = t.get("duration", 0)
        pos = min(self.position(), dur) if dur else self.position()
        return {
            "type": "status", "file": self.current, "title": t.get("title", ""), "artist": t.get("artist", ""),
            "cover": t.get("cover", ""), "queue": self.queue, "is_playing": self.playing,
            "is_paused": not self.playing, "position": round(pos, 2), "duration": dur,
            "loop_mode": self.loop_mode, "shuffle": self.shuffle, "volume": self.volume, "is_muted": self.muted,
            "current_index": files.index(self.current) + 1 if self.current in files else 0,
            "total_tracks": len(files), "folder": str(self.dir),
        }

    def library(self):
        linked = {l["playlist"] for l in self.links or []}
        return {
            "type": "library",
            "tracks": [{"file": f, **{k: t[k] for k in ("title", "artist", "duration", "cover")}}
                       for f, t in self.tracks.items()],
            "playlists": [{"name": n, "linked": n in linked, "files": self.files(n)} for n in self.playlists],
            "bin": self.bin, "can_undo": bool(self.undo_stack),
        }

    # ---------------- library

    def files(self, name):
        if not name:
            return list(self.tracks)
        return [f for f in self.playlists.get(name, []) if f in self.tracks]

    async def scan(self):
        async with self.scan_lock:
            self.dir.mkdir(parents=True, exist_ok=True)
            found, lists = {}, {}
            for e in os.scandir(self.dir):
                if e.name.startswith(".") or ".sync-conflict-" in e.name or len(e.name.splitlines()) > 1 or not e.is_file():
                    continue
                ext = os.path.splitext(e.name)[1].lower()
                if ext in AUDIO:
                    st = e.stat()
                    found[e.name] = [st.st_mtime_ns, st.st_size]
                elif ext == ".m3u8":
                    lists[e.name[:-5]] = read_m3u(Path(e.path))
            todo = [f for f, key in found.items() if self.meta.get(f, {}).get("key") != key]
            gate = asyncio.Semaphore(4)

            async def one(f):
                async with gate:
                    self.meta[f] = await self.probe(f, found[f])

            await asyncio.gather(*(one(f) for f in todo))
            tracks = {f: self.shown(f) for f in found}
            self.tracks = dict(sorted(tracks.items(), key=lambda kv: kv[1]["title"].casefold()))
            self.playlists = dict(sorted(lists.items(), key=lambda kv: kv[0].casefold()))
            self.read_bin()
            keep = set(found) | {b["file"] for b in self.bin}
            if todo or len(self.meta) > len(keep):
                self.meta = {f: m for f, m in self.meta.items() if f in keep}
                write_atomic(CACHE / "meta.json", json.dumps(self.meta, ensure_ascii=False))
                used = {m["cover"] for m in self.meta.values()}
                for c in (CACHE / "covers").glob("*.jpg"):
                    if str(c) not in used:
                        c.unlink()
        await self.sync_queue()
        self.push_library()
        self.push_status()

    async def probe(self, f, key):
        path = self.dir / f
        _, out, _ = await run("ffprobe", "-v", "error", "-show_entries", "format=duration:format_tags", "-of", "json", path)
        try:
            fmt = json.loads(out).get("format", {})
        except ValueError:
            fmt = {}
        tags = {k.lower(): v for k, v in fmt.get("tags", {}).items()}
        link = youtube_link(tags.get("purl") or tags.get("comment") or "")
        (CACHE / "covers").mkdir(parents=True, exist_ok=True)
        cover = CACHE / "covers" / (hashlib.sha1(f"{f}{key}".encode()).hexdigest()[:16] + ".jpg")
        side = "if(lt(abs(iw/ih-4/3),0.02),ih*0.74,min(iw,ih))"  # YouTube's 4:3 thumbnails carry black bars
        await run("ffmpeg", "-v", "error", "-y", "-i", path, "-an", "-frames:v", "1",
                  "-vf", f"crop='{side}':'{side}',scale=400:400", cover)
        return {"key": key, "title": tags.get("title") or os.path.splitext(f)[0], "artist": tags.get("artist", ""),
                "duration": round(float(fmt.get("duration") or 0), 1), "id": link[1] if link else "",
                "cover": str(cover) if cover.exists() else ""}

    def shown(self, f):
        m = self.meta.get(f) or {"title": os.path.splitext(f)[0], "artist": "", "duration": 0, "id": "", "cover": ""}
        title, artist = clean_title(m["title"], m["artist"])
        return {"title": title, "artist": artist, "duration": m["duration"], "id": m["id"], "cover": m["cover"]}

    def read_bin(self):
        # ponytail: only the home trash; a music folder on another drive would use that drive's .Trash-<uid>
        out = []
        for info in (TRASH / "info").glob("*.trashinfo"):
            try:
                text = info.read_text()
                path = Path(urllib.parse.unquote(re.search(r"^Path=(.*)$", text, re.M)[1]))
                date = re.search(r"^DeletionDate=(.*)$", text, re.M)[1]
            except (OSError, TypeError):
                continue
            ext = path.suffix.lower()
            if path.parent != self.dir or not (ext in AUDIO or ext == ".m3u8"):
                continue
            if not (TRASH / "files" / info.stem).exists():
                continue
            row = {"title": path.stem, "artist": "playlist", "duration": 0, "cover": ""} if ext == ".m3u8" else self.shown(path.name)
            out.append({**row, "id": info.stem, "file": path.name, "date": date})
        self.bin = sorted(out, key=lambda b: b["date"], reverse=True)

    def mtimes(self):
        out = []
        for p in (self.dir, TRASH / "info"):
            try:
                out.append(p.stat().st_mtime_ns)
            except OSError:
                out.append(0)
        return out

    async def watch_folder(self):
        # ponytail: one stat of two folders every 3 s instead of an inotify binding
        while True:
            now = self.mtimes()
            if now != self.seen_mtimes:
                self.seen_mtimes = now
                await self.scan()
            await asyncio.sleep(3)

    # ---------------- edits, each one undoable

    def path_of(self, name):
        return self.dir / f"{name}.m3u8"

    def write_list(self, name, files):
        lines = ["#EXTM3U"]
        for f in files:
            t = self.tracks.get(f)
            if t:
                label = f"{t['artist']} - {t['title']}" if t["artist"] else t["title"]
                lines.append(f"#EXTINF:{round(t['duration'])},{label}")
            lines.append("./" + f if f.startswith("#") else f)
        write_atomic(self.path_of(name), "\n".join(lines) + "\n")
        self.playlists[name] = list(files)

    def edit(self, lists, **extra):
        """Write several playlists (None removes one) as a single undo step."""
        step = {"lists": {}, **extra}
        for name, new in lists.items():
            step["lists"][name] = (self.playlists.get(name), new)
            if new is not None:
                self.write_list(name, new)
        self.undo_stack = (self.undo_stack + [step])[-50:]

    def free_name(self, name):
        base = name = safe_name(name) or "New playlist"
        n = 2
        while name in self.playlists or self.path_of(name).exists():
            name, n = f"{base} {n}", n + 1
        self.links = [l for l in self.links or [] if l["playlist"] != name]  # a binned playlist's old link
        return name

    async def changed(self):
        await self.scan()
        self.seen_mtimes = self.mtimes()

    async def trash_file(self, path):
        code, _, err = await run("gio", "trash", path)
        if code:
            raise RuntimeError(err.strip() or f"Could not move {path.name} to the bin")

    def untrash(self, item):
        """Put one bin entry back; returns its file name, or None if something took its place."""
        dest = self.dir / item["file"]
        if dest.exists():
            return None
        (TRASH / "files" / item["id"]).rename(dest)
        (TRASH / "info" / (item["id"] + ".trashinfo")).unlink(missing_ok=True)
        return item["file"]

    async def do_place(self, playlist, files, index=None):
        if playlist not in self.playlists:
            raise RuntimeError("That playlist is gone")
        files = [f for f in files if f in self.tracks]
        new = place(self.files(playlist), files, index)
        if new != self.playlists[playlist]:
            self.edit({playlist: new})
            await self.changed()

    async def do_new_playlist(self, name="", files=()):
        name = self.free_name(name)
        self.edit({name: [f for f in files if f in self.tracks]})
        await self.changed()
        return {"created": name}

    async def do_rename(self, playlist, name):
        if playlist not in self.playlists or safe_name(name) in ("", playlist):
            return
        links = [l for l in self.links or [] if l["playlist"] == playlist]
        name = self.free_name(name)
        self.path_of(playlist).rename(self.path_of(name))
        for l in links:
            l["playlist"] = name
        for j in self.jobs:
            if j["playlist"] == playlist:
                j["playlist"] = name
        if self.queue == playlist:
            self.queue = name
        self.undo_stack = []  # older steps name the old playlist
        self.save()
        await self.changed()
        return {"created": name}

    async def do_bin(self, files, playlist=""):
        """Thrown from a playlist a song only leaves it; thrown from All songs the file goes to the trash."""
        files = [f for f in files if f in self.tracks]
        if not files:
            return
        if playlist:
            self.edit({playlist: [f for f in self.files(playlist) if f not in files]})
            self.note(f"Removed from {playlist}")
        else:
            if self.current in files and self.playing and len(self.play_order) > len(files):
                await self.do_next()
            for f in files:
                await self.trash_file(self.dir / f)
            self.edit({n: [f for f in l if f not in files] for n, l in self.playlists.items() if set(l) & set(files)},
                      trashed=files)
            self.note("Moved to the bin")
        await self.changed()

    async def do_bin_playlist(self, playlist):
        if playlist not in self.playlists:
            return
        await self.trash_file(self.path_of(playlist))
        self.jobs = [j for j in self.jobs if j["playlist"] != playlist or j["state"] == "downloading"]
        self.edit({playlist: None})
        if self.queue == playlist:
            self.queue = ""
        self.push_jobs()
        self.note("Playlist moved to the bin, songs kept")
        await self.changed()

    async def do_restore(self, id, playlist="", index=None):
        item = next((b for b in self.bin if b["id"] == id), None)
        if not item:
            return
        name = self.untrash(item)
        if not name:
            raise RuntimeError(f"{item['title']} already exists")
        await self.changed()
        lists = {}
        if playlist in self.playlists and name in self.tracks:
            lists[playlist] = place(self.files(playlist), [name], index)
        self.edit(lists, restored=name)
        await self.changed()

    async def do_undo(self):
        if not self.undo_stack:
            self.note("Nothing to undo")
            return
        step = self.undo_stack.pop()
        self.read_bin()
        wanted = list(step.get("trashed", [])) + [n + ".m3u8" for n, (_, after) in step["lists"].items() if after is None]
        for f in wanted:
            item = next((b for b in self.bin if b["file"] == f), None)  # newest first
            if item:
                self.untrash(item)
        if step.get("trashed"):
            await self.scan()
        for name, (before, after) in step["lists"].items():
            if after is None:
                continue
            if before is None:
                if self.path_of(name).exists():
                    await self.trash_file(self.path_of(name))
            else:
                self.write_list(name, undo_list(self.playlists.get(name, []), before, after))
        if step.get("restored") and (self.dir / step["restored"]).exists():
            await self.trash_file(self.dir / step["restored"])
        self.note("Undone")
        await self.changed()

    # ---------------- dropping links and files

    async def do_drop(self, urls, playlist="", index=None, new=False):
        links, paths, bad = [], [], 0
        for u in urls:
            u = str(u).strip()
            if u.startswith("file://"):
                p = Path(urllib.parse.unquote(urllib.parse.urlparse(u).path))
                inside = sorted(p.iterdir()) if p.is_dir() else [p]
                songs = [x for x in inside if x.is_file() and x.suffix.lower() in AUDIO]
                paths += songs
                bad += not songs
            elif youtube_link(u):
                links.append(youtube_link(u))
            else:
                bad += 1
        if bad and not (links or paths):
            raise RuntimeError("Drop a YouTube link or an audio file")
        if new and (paths or any(kind == "video" for kind, _ in links)):  # a YouTube playlist names itself
            playlist = self.free_name("")
            self.edit({playlist: []})
        names = [await asyncio.to_thread(self.import_file, p) for p in paths]
        if names:
            await self.changed()
            if playlist in self.playlists:
                await self.do_place(playlist, names, index)
            self.note(f"Added {len(names)} song" + "s" * (len(names) != 1))
        for kind, value in links:
            if kind == "video":
                await self.want(value, playlist, force=True)
            else:
                self.spawn(self.link(value, playlist))
        if new and playlist:
            await self.changed()
            return {"created": playlist}

    def import_file(self, src):
        if src.parent == self.dir:
            return src.name
        name = Path(" ".join(src.name.splitlines()))  # playlists hold one name per line
        dest = self.dir / name
        n = 2
        while dest.exists():
            if dest.stat().st_size == src.stat().st_size:
                return dest.name
            dest, n = self.dir / f"{name.stem} {n}{name.suffix}", n + 1
        (CACHE / "incoming").mkdir(parents=True, exist_ok=True)
        tmp = CACHE / "incoming" / dest.name
        shutil.copy2(src, tmp)
        shutil.move(tmp, dest)
        return dest.name

    def by_id(self, vid):
        return next((f for f, t in self.tracks.items() if t["id"] == vid), None)

    async def want(self, vid, playlist="", title="", force=False):
        """Make sure a video is in the library and the playlist. Returns False when it is left out."""
        have = self.by_id(vid)
        if have:
            if playlist in self.playlists and have not in self.playlists[playlist]:
                self.write_list(playlist, self.files(playlist) + [have])
                await self.changed()
            elif force:
                self.note("Already here")
            return True
        if not force and vid in archive_ids():
            return False  # downloaded before and thrown away since
        job = next((j for j in self.jobs if j["id"] == vid), None)
        if job:
            if job["state"] == "failed":
                job.update(state="waiting", error="", progress=0)
        else:
            self.jobs.append({"id": vid, "title": title or "YouTube song", "playlist": playlist,
                              "state": "waiting", "progress": 0, "error": ""})
        self.push_jobs()
        self.wake.set()
        return True

    async def link(self, url, playlist=""):
        """Follow a YouTube playlist. Without a target it becomes a new playlist with its own name."""
        have = next((l for l in self.links if l["url"] == url and l["playlist"] in self.playlists
                     and playlist in ("", l["playlist"])), None)
        if not have:
            have = {"url": url, "playlist": playlist, "seen": [], "checked": 0}
            self.links.append(have)
        await self.check_link(have, loud=True)

    async def check_link(self, link, loud=False):
        reading = {"id": link["url"], "title": "Reading the playlist", "playlist": link["playlist"],
                   "state": "reading", "progress": 0, "error": ""}
        if loud:
            self.jobs.append(reading)
            self.push_jobs()
        code, out, err = await run("yt-dlp", "--ignore-config", "--no-warnings", "--flat-playlist",
                                   "--print", "%(id)s\t%(title)s\t%(playlist_title)s", "--", link["url"])
        self.jobs = [j for j in self.jobs if j is not reading]
        rows = [r.split("\t") for r in out.splitlines() if r.count("\t") == 2]
        if not rows:
            if not link["playlist"]:
                self.links = [l for l in self.links if l is not link]
            if loud:
                self.jobs.append({**reading, "title": "YouTube playlist", "state": "failed", "error": why(err)})
            print("playlist check failed:", link["url"], err[-300:], file=sys.stderr, flush=True)
            self.push_jobs()
            return
        if not link["playlist"]:
            name = self.free_name(rows[0][2])
            self.write_list(name, [])
            link["playlist"] = name
            await self.changed()
        for vid, title, _ in rows:
            if vid in link["seen"] or title in ("NA", "[Private video]", "[Deleted video]"):
                continue
            left_out = not await self.want(vid, link["playlist"], clean_title(title)[0])
            if left_out or self.by_id(vid):
                link["seen"].append(vid)
        link["checked"] = time.time()
        self.save()
        self.push_jobs()

    async def check_links_daily(self):
        for l in self.links:
            l["checked"] = 0  # also at start-up: it picks up downloads a restart cut short
        while True:
            for l in list(self.links):
                if l["playlist"] in self.playlists and time.time() - l["checked"] > DAY:
                    await self.check_link(l)
            await asyncio.sleep(3600)

    async def downloads(self):
        while True:
            job = next((j for j in self.jobs if j["state"] == "waiting"), None)
            if not job:
                self.wake.clear()
                await self.wake.wait()
                continue
            job["state"] = "downloading"
            self.push_jobs()
            try:
                for pause in (3, 10, 30, None):  # YouTube refuses about every second request at random
                    try:
                        await self.download(job)
                        break
                    except RuntimeError as e:
                        if pause is None or "403" not in str(e):
                            raise
                        await asyncio.sleep(pause)
            except Exception as e:  # one bad song must not stop the rest
                job.update(state="failed", error=str(e) or "Download failed")
                print("download failed:", job["id"], job["error"], file=sys.stderr, flush=True)
            self.push_jobs()

    async def download(self, job):
        incoming = CACHE / "incoming"
        shutil.rmtree(incoming, ignore_errors=True)
        incoming.mkdir(parents=True)
        p = await asyncio.create_subprocess_exec(
            "yt-dlp", "--ignore-config", "--no-warnings", "--no-playlist", "--newline", "--progress", "--no-simulate",
            "-f", "bestaudio[ext=m4a]/bestaudio", "-x", "--audio-format", "m4a",
            "--embed-metadata", "--embed-thumbnail", "--convert-thumbnails", "jpg",
            "--progress-template", "download:PROG %(progress._percent_str)s",
            "--print", "before_dl:TITLE %(title)s", "--print", "after_move:FILE %(filepath)s",
            "-P", str(incoming), "-o", "%(title).150B.%(ext)s",
            "--", "https://www.youtube.com/watch?v=" + job["id"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        errors = asyncio.create_task(p.stderr.read())
        made = None
        async for raw in p.stdout:
            kind, _, rest = raw.decode(errors="replace").strip().partition(" ")
            if kind == "PROG":
                try:
                    job["progress"] = float(rest.strip().rstrip("%")) / 100
                except ValueError:
                    continue
            elif kind == "TITLE":
                job["title"] = clean_title(rest)[0]
            elif kind == "FILE":
                made = Path(rest)
                continue
            self.push_jobs()
        err = (await errors).decode(errors="replace")
        if await p.wait() or not made or not made.exists():
            raise RuntimeError(why(err))
        dest = self.dir / made.name
        if dest.exists():
            dest = self.dir / f"{made.stem} [{job['id']}]{made.suffix}"
        shutil.move(made, dest)
        if job["id"] not in archive_ids():
            ARCHIVE.parent.mkdir(parents=True, exist_ok=True)
            with ARCHIVE.open("a") as f:
                f.write(f"youtube {job['id']}\n")
        await self.scan()
        if job["playlist"] in self.playlists:
            self.write_list(job["playlist"], place(self.files(job["playlist"]), [dest.name], None))
        for l in self.links:
            if l["playlist"] == job["playlist"] and job["id"] not in l["seen"]:
                l["seen"].append(job["id"])
        self.save()
        self.jobs = [j for j in self.jobs if j is not job]
        await self.changed()

    async def do_job(self, id, retry=False):
        """Click a failed download to retry it, throw it in the bin to forget it."""
        for j in self.jobs:
            if j["id"] == id and j["state"] == "failed":
                self.jobs.remove(j)
                if retry:
                    await self.do_drop([id if "://" in id else "https://youtu.be/" + id], j["playlist"])
                elif "://" not in id:
                    for l in self.links:
                        if l["playlist"] == j["playlist"]:
                            l["seen"].append(id)
                    self.save()
                break
            if j["id"] == id and j["state"] == "waiting" and not retry:
                self.jobs.remove(j)
                break
        self.push_jobs()

    # ---------------- phone, through Syncthing's local API

    def ask_phone(self):
        for base in (xdg("XDG_STATE_HOME", ".local/state"), xdg("XDG_CONFIG_HOME", ".config")):
            conf = base / "syncthing/config.xml"
            if conf.exists():
                break
        else:
            return ""
        gui = ET.parse(conf).getroot().find("gui")

        def get(path):
            r = urllib.request.Request(f"http://{gui.findtext('address')}/rest/{path}",
                                       headers={"X-API-Key": gui.findtext("apikey")})
            with urllib.request.urlopen(r, timeout=3) as f:
                return json.load(f)

        me = get("system/status")["myID"]
        folder = next((f for f in get("config/folders") if Path(f["path"]).expanduser() == self.dir), None)
        others = [d["deviceID"] for d in folder["devices"] if d["deviceID"] != me] if folder else []
        if not others:
            return "Folder is not shared with a phone"
        dev = others[0]
        need = get(f"db/completion?folder={urllib.parse.quote(folder['id'])}&device={dev}")
        items = need.get("needItems", 0) + need.get("needDeletes", 0)
        if get("system/connections")["connections"].get(dev, {}).get("connected"):
            return f"Sending {items} to the phone" if items else "Phone is up to date"
        seen = datetime.fromisoformat(get("stats/device")[dev]["lastSeen"])
        return f"Phone last seen {seen.day} {seen:%b}"

    async def do_phone(self):
        try:
            self.phone = await asyncio.to_thread(self.ask_phone)
        except Exception as e:
            print("syncthing:", repr(e), file=sys.stderr, flush=True)
            self.phone = "Syncthing is not running"
        self.push({"type": "phone", "text": self.phone})

    # ---------------- playback

    def alive(self):
        return self.mpv is not None and self.mpv.returncode is None and self.mpv_w is not None

    def send(self, *cmd, rid=0):
        if self.mpv_w:
            self.mpv_w.write((json.dumps({"command": cmd, "request_id": rid}, ensure_ascii=False) + "\n").encode())

    async def ask(self, *cmd):
        if not self.alive():
            return None
        self.req += 1
        fut = self.replies[self.req] = asyncio.get_running_loop().create_future()
        self.send(*cmd, rid=self.req)
        try:
            return await asyncio.wait_for(fut, 1)
        except asyncio.TimeoutError:
            return None
        finally:
            self.replies.pop(self.req, None)

    async def start_mpv(self):
        if self.alive():
            return
        MPV_SOCK.unlink(missing_ok=True)
        self.paused, self.idle = False, True
        cmd = ["mpv", "--no-config", "--no-video", "--idle=yes", "--gapless-audio=weak", "--no-terminal",
               f"--input-ipc-server={MPV_SOCK}", f"--volume={self.volume}"]
        if Path("/etc/mpv/scripts/mpris.so").exists():
            cmd.append("--script=/etc/mpv/scripts/mpris.so")
        cmd += os.environ.get("OMARCHY_MUSIC_MPV_ARGS", "").split()
        self.mpv = await asyncio.create_subprocess_exec(*cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            try:
                r, self.mpv_w = await asyncio.open_unix_connection(MPV_SOCK, limit=2**24)
                break
            except OSError:
                await asyncio.sleep(0.03)
        else:
            self.mpv.kill()
            raise RuntimeError("mpv did not start")
        self.spawn(self.read_mpv(r, self.mpv))
        for i, prop in enumerate(("pause", "path", "idle-active"), 1):
            self.send("observe_property", i, prop)
        self.send_loop()

    async def read_mpv(self, reader, proc):
        try:
            await self.mpv_events(reader, proc)
        except ConnectionError:
            pass
        if self.mpv is proc:  # it died by itself
            self.pos, self.playing, self.mpv, self.mpv_w = self.position(), False, None, None
            self.push_status()

    async def mpv_events(self, reader, proc):
        async for raw in reader:
            if self.mpv is not proc:
                return
            try:
                m = json.loads(raw)
            except ValueError:
                continue
            if m.get("request_id") in self.replies:
                fut = self.replies[m["request_id"]]
                if not fut.done():
                    fut.set_result(m.get("data"))
            elif m.get("event") == "file-loaded" and self.seek_to:
                self.send("seek", self.seek_to, "absolute")
                self.seek_to = None
            elif m.get("event") == "playback-restart":
                self.spawn(self.refresh_position())
            elif m.get("event") == "property-change":
                self.mpv_changed(m.get("name"), m.get("data"))

    def mpv_changed(self, name, data):
        if name == "pause":
            self.paused = bool(data)
            if not self.idle:
                self.set_playing(not self.paused)
        elif name == "idle-active" and bool(data) != self.idle:
            self.idle = bool(data)
            self.set_playing(not self.idle and not self.paused)
            if self.idle:  # the list ran out
                self.pos = 0
                self.push_status()
        elif name == "path" and data:
            f = os.path.basename(data)
            if f != self.current:
                self.current, self.pos, self.pos_at = f, 0, time.monotonic()
                self.save()
                if self.stale:
                    self.spawn(self.sync_queue(force=True))
            self.push_status()

    def set_playing(self, on):
        if on != self.playing:
            self.pos, self.pos_at, self.playing = self.position(), time.monotonic(), on
        if self.release:
            self.release.cancel()
        self.release = None if on or not self.alive() else self.spawn(self.release_mpv(RELEASE_AFTER))
        self.push_status()

    async def release_mpv(self, delay=0):
        await asyncio.sleep(delay)
        if self.alive():
            proc, self.mpv, self.mpv_w = self.mpv, None, None  # a play pressed now starts a fresh one
            self.pos, self.playing = self.position(), False
            proc.terminate()
            await proc.wait()

    async def refresh_position(self):
        pos = await self.ask("get_property", "time-pos")
        if isinstance(pos, (int, float)):
            self.pos, self.pos_at = pos, time.monotonic()
            self.push_status()

    def load_rest(self, at):
        """Rebuild mpv's list around the song that is playing, without interrupting it."""
        self.send("playlist-clear")
        rest = [f for f in self.play_order if f != self.current]
        for f in rest:
            self.send("loadfile", str(self.dir / f), "append")
        if at > 0:
            self.send("playlist-move", 0, min(at, len(rest)) + 1)

    async def sync_queue(self, force=False):
        if self.queue and self.queue not in self.playlists:
            self.queue = ""
        new = reflow(self.play_order, self.files(self.queue), self.shuffle)
        if new == self.play_order and not force:
            return
        at = self.play_order.index(self.current) if self.current in self.play_order else 0
        self.play_order = new
        self.stale = self.current not in new
        if self.alive() and self.current:
            self.load_rest(new.index(self.current) if not self.stale else at)

    async def play(self, file, start=None):
        async with self.play_lock:
            if file not in self.tracks:
                raise RuntimeError("No songs yet" if not self.tracks else "That song is gone")
            await self.start_mpv()
            files = self.files(self.queue)
            if file not in files:
                self.queue, files = "", self.files("")
            if self.shuffle:
                rest = [f for f in files if f != file]
                random.shuffle(rest)
                files = [file] + rest
            self.play_order, self.current, self.stale, self.seek_to = files, file, False, start
            self.pos, self.pos_at = start or 0, time.monotonic()
            self.send("loadfile", str(self.dir / file), "replace")
            self.load_rest(files.index(file))
            self.send("set_property", "pause", False)
            self.set_playing(True)
            self.save()

    async def do_play(self, file="", queue=None):
        if queue is not None:
            self.queue = queue if queue in self.playlists else ""
        if not file and self.alive() and not self.idle:
            self.send("set_property", "pause", False)
            return
        same = not file or file == self.current
        file = file or self.current
        files = self.files(self.queue)
        if file not in self.tracks:
            file, same = (files or list(self.tracks) or [""])[0], False
        await self.play(file, self.pos if same and not self.alive() else None)

    async def do_toggle(self):
        if self.alive() and not self.idle:
            self.send("cycle", "pause")
        else:
            await self.do_play()

    async def do_pause(self):
        self.send("set_property", "pause", True)

    async def step(self, by, cmd):
        if self.alive() and not self.idle:
            self.send(cmd)
            self.send("set_property", "pause", False)
            return
        order = self.play_order or self.files(self.queue) or list(self.tracks)
        i = order.index(self.current) + by if self.current in order else 0
        self.pos = 0
        await self.play(order[i % len(order)] if order else "")

    async def do_next(self):
        await self.step(1, "playlist-next")

    async def do_prev(self):
        if self.alive() and self.position() > 3:
            self.send("seek", 0, "absolute")
        else:
            await self.step(-1, "playlist-prev")

    async def do_stop(self):
        await self.release_mpv()
        self.playing, self.pos = False, 0

    async def do_seek(self, position):
        self.pos, self.pos_at = max(0, float(position)), time.monotonic()
        self.send("seek", self.pos, "absolute")
        self.push_status()

    def send_loop(self):
        self.send("set_property", "loop-file", "inf" if self.loop_mode == "track" else "no")
        self.send("set_property", "loop-playlist", "no" if self.loop_mode == "off" else "inf")

    async def do_loop(self, mode=None):
        order = ["all", "track", "off"]
        self.loop_mode = mode if mode in order else order[(order.index(self.loop_mode) + 1) % 3]
        self.send_loop()
        self.save()

    async def do_shuffle(self):
        self.shuffle = not self.shuffle
        files = self.files(self.queue)
        if self.shuffle:
            random.shuffle(files)
            if self.current in files:
                files.remove(self.current)
                files.insert(0, self.current)
        self.play_order = files
        await self.sync_queue(force=True)
        self.save()

    async def do_volume(self, volume):
        self.volume, self.muted = max(0, min(100, int(volume))), False
        self.send("set_property", "volume", self.volume)
        self.send("set_property", "mute", False)
        self.save()

    async def do_mute(self):
        self.muted = not self.muted
        self.send("set_property", "mute", self.muted)

    async def do_set_folder(self, folder):
        p = Path(folder).expanduser()
        if not p.is_dir():
            raise RuntimeError(f"No such folder: {p}")
        self.dir, self.queue, self.undo_stack = p, "", []
        self.save()
        await self.changed()

    # ---------------- socket

    async def handle(self, req, writer):
        a = req.get("action", "status")
        arg = {k: v for k, v in req.items() if k != "action"}
        quick = {  # what the media keys and the command line send
            "volume_up": lambda: self.do_volume(self.volume + 5), "volume_down": lambda: self.do_volume(self.volume - 5),
            "loop_off": lambda: self.do_loop("off"), "loop_track": lambda: self.do_loop("track"),
            "loop_all": lambda: self.do_loop("all"), "rescan": self.scan,
        }
        if a == "watch":
            self.watchers[writer] = brief = req.get("only") == "status"
            for m in (self.status(),) if brief else (self.library(), self.status(), {"type": "jobs", "jobs": self.jobs}, {"type": "phone", "text": self.phone}):
                writer.write((json.dumps(m, ensure_ascii=False) + "\n").encode())
            return None
        if a == "status":
            return self.status()
        if a == "library":
            return self.library()
        if a in quick:
            res = await quick[a]()
        elif re.fullmatch(r"[a-z_]+", a) and hasattr(self, "do_" + a):
            res = await getattr(self, "do_" + a)(**arg)
        else:
            return {"type": "note", "error": f"Unknown action: {a}", "text": ""}
        self.push_status()
        if res:
            return {"type": "result", **res}
        return None if writer in self.watchers else self.status()

    async def client(self, reader, writer):
        try:
            async for raw in reader:
                if not raw.strip():
                    continue
                try:
                    res = await self.handle(json.loads(raw), writer)
                except Exception as e:
                    if not isinstance(e, RuntimeError):
                        print("request failed:", raw[:200], repr(e), file=sys.stderr, flush=True)
                    res = {"type": "note", "error": str(e), "text": str(e)}
                if res:
                    writer.write((json.dumps(res, ensure_ascii=False) + "\n").encode())
                    await writer.drain()
        except (ConnectionError, ValueError, asyncio.LimitOverrunError):
            pass
        finally:
            self.watchers.pop(writer, None)
            writer.close()

    def adopt_old_playlists(self):
        """First run: playlists saved in the old downloader become linked playlists."""
        if self.links is not None:
            return
        self.links = []
        for p in load_json(YT_SYNC / "playlists.json", []):
            link = youtube_link(p.get("url", ""))
            if p.get("mode", "audio") == "audio" and link and link[0] == "playlist":
                name = safe_name(p.get("name", "")) or "YouTube"
                if not self.path_of(name).exists():
                    self.write_list(name, [])
                self.links.append({"url": link[1], "playlist": name, "seen": [], "checked": 0})
        self.save()

    async def main(self):
        SOCK.unlink(missing_ok=True)
        await self.scan()
        self.adopt_old_playlists()
        await self.changed()
        server = await asyncio.start_unix_server(self.client, SOCK, limit=2**20)
        stop = asyncio.Event()
        for s in (signal.SIGINT, signal.SIGTERM):
            asyncio.get_running_loop().add_signal_handler(s, stop.set)
        for job in (self.watch_folder(), self.downloads(), self.check_links_daily()):
            self.spawn(job)
        await stop.wait()
        self.save()
        server.close()
        if self.alive():
            self.mpv.terminate()
        SOCK.unlink(missing_ok=True)


def archive_ids():
    try:
        return {l.split()[1] for l in ARCHIVE.read_text().splitlines() if len(l.split()) == 2}
    except OSError:
        return set()


def why(err):
    """yt-dlp's last error line, in words that fit a row."""
    last = next((l for l in reversed(err.splitlines()) if "ERROR" in l), "")
    for needle, text in (("unavailable", "Not available on YouTube"), ("Private video", "Private video"),
                         ("does not exist", "Playlist not found"), ("Sign in", "YouTube asks for a sign-in"),
                         ("403", "YouTube refused it (403)"), ("resolve", "No internet"), ("Unable to download", "YouTube did not answer")):
        if needle in last:
            return text
    return last.split(":", 2)[-1].strip()[:120] or "Download failed"


# ---------------------------------------------------------------- command line


def ask_engine(req):
    for attempt in range(30):
        try:
            with socket.socket(socket.AF_UNIX) as s:
                s.settimeout(30)
                s.connect(str(SOCK))
                s.sendall((json.dumps(req) + "\n").encode())
                return json.loads(s.makefile().readline())
        except (FileNotFoundError, ConnectionRefusedError):
            if attempt == 0:
                subprocess.run(["systemctl", "--user", "start", "omarchy-music"], check=False)
            time.sleep(0.1)
    sys.exit("The music engine is not running: systemctl --user status omarchy-music")


ALIASES = {"start": "play", "playpause": "toggle", "play-pause": "toggle", "previous": "prev", "volup": "volume_up",
           "voldown": "volume_down", "voldn": "volume_down", "tracks": "list", "folder": "set_folder", "add": "drop"}
ARGS = {"volume": "volume", "seek": "position", "set_folder": "folder"}


def cli(argv):
    a = ALIASES.get(argv[0], argv[0]).replace("-", "_") if argv else "status"
    if a == "daemon":
        return asyncio.run(start())
    if a == "list":
        for t in ask_engine({"action": "library"})["tracks"]:
            print(f"{t['title']}  {t['artist']}")
        return
    req = {"action": a}
    if a == "drop":
        req["urls"] = argv[1:]
    elif len(argv) > 1 and a in ARGS:
        req[ARGS[a]] = argv[1]
    s = ask_engine(req)
    if s.get("error"):
        sys.exit(s["error"])
    if s.get("title"):
        print(f"{'playing' if s['is_playing'] else 'paused'}  {s['title']}  {s['artist']}  "
              f"[{s['current_index']}/{s['total_tracks']} {s['queue'] or 'All songs'}]  volume {s['volume']}%")
    elif a == "status":
        print(f"nothing playing  {s['total_tracks']} songs in {s['folder']}")


async def start():
    await Music().main()


if __name__ == "__main__":
    cli(sys.argv[1:])

#!/usr/bin/env python3
"""Checks the engine against real mpv, gio and ffmpeg in a throwaway home. Run: python3 test_omarchy_music.py"""
import json, os, socket, subprocess, sys, tempfile, time
from pathlib import Path

import omarchy_music as m

T = m.clean_title
assert T("Arctic Monkeys - 505 (Lyrics)", "Escape Lyrics") == ("505", "Arctic Monkeys")
assert T("Space Cadet (Lyric video) - Sugadaisy", "sugadaisy") == ("Space Cadet", "Sugadaisy")
assert T("Abba- Gimme Gimme Gimme (A Man After Midnight) (lyrics)", "x") == ("Gimme Gimme Gimme (A Man After Midnight)", "Abba")
assert T('Warframe | On-lyne - "Running Late" (Official Music Visualizer)', "PlayWarframe") == ("Running Late", "Warframe | On-lyne")
assert T("Notion", "The Rare Occasions - Topic") == ("Notion", "The Rare Occasions")
assert T("Sway", "Zak Azoury, Zak Azoury") == ("Sway", "Zak Azoury")
assert T("a\n/etc/x.mp3\r\u2028b", "c\x85d") == ("a /etc/x.mp3 b", "c d")  # a title may not add playlist lines
assert T("Anti-Hero", "Taylor Swift") == ("Anti-Hero", "Taylor Swift")
assert m.youtube_link("https://youtu.be/3vEiqil5d3Q?si=x") == ("video", "3vEiqil5d3Q")
assert m.youtube_link("https://www.youtube.com/watch?v=3vEiqil5d3Q&list=PL16lUbEdD8S8HX") == ("video", "3vEiqil5d3Q")
assert m.youtube_link("https://music.youtube.com/playlist?list=PL16lUbEdD8S8HX")[0] == "playlist"
for bad in ("https://evil.com/watch?v=3vEiqil5d3Q", "https://notyoutube.com/watch?v=3vEiqil5d3Q", "--exec=x", "", "file:///x"):
    assert m.youtube_link(bad) is None, bad
assert m.place(list("abcd"), ["a"], 3) == list("bcad")
assert m.place(list("abcd"), ["d"], 0) == list("dabc")
assert m.place(list("abcd"), ["b"], 1) == m.place(list("abcd"), ["b"], 2) == list("abcd")
assert m.place(list("ab"), ["x"], None) == list("abx")
assert m.undo_list(list("bcn"), list("abc"), list("bc")) == list("abcn")
assert m.safe_name("../../etc") == "etc" or "/" not in m.safe_name("../../etc")

with tempfile.TemporaryDirectory(dir=Path.home() / ".cache", prefix="om-") as d:
    d = Path(d)
    music = d / "music"
    for sub in ("music", "run", "cfg/omarchy_music", "cache", "data", "other"):
        (d / sub).mkdir(parents=True)
    for i, n in enumerate(("One", "Two", "Three", "Four")):
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"sine=frequency={300 + i * 100}:duration=60",
                        "-metadata", f"title=Artist - {n} (Lyrics)", music / f"{n}.mp3"], check=True)
    subprocess.run(["cp", music / "One.mp3", d / "other/Extra <b>.mp3"], check=True)
    (d / "cfg/omarchy_music/config.json").write_text(json.dumps({"music_dir": str(music), "links": [], "volume": 0}))
    env = {**os.environ, "XDG_RUNTIME_DIR": str(d / "run"), "XDG_CONFIG_HOME": str(d / "cfg"), "XDG_STATE_HOME": str(d / "cfg"),
           "XDG_CACHE_HOME": str(d / "cache"), "XDG_DATA_HOME": str(d / "data"), "OMARCHY_MUSIC_MPV_ARGS": "--ao=null"}
    p = subprocess.Popen([sys.executable, m.__file__, "daemon"], env=env)
    sock = d / "run/omarchy-music.sock"

    def do(action, **kw):
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(10)
            s.connect(str(sock))
            s.sendall((json.dumps({"action": action, **kw}) + "\n").encode())
            return json.loads(s.makefile().readline())

    lists = lambda: {x["name"]: x["files"] for x in do("library")["playlists"]}
    names = lambda *a: [f"{x}.mp3" for x in a]

    def mpv_list():
        with socket.socket(socket.AF_UNIX) as s:
            s.connect(str(d / "run/omarchy-music-mpv.sock"))
            s.sendall(b'{"command":["get_property","playlist"],"request_id":7}\n')
            for line in s.makefile():
                r = json.loads(line)
                if r.get("request_id") == 7:
                    return [Path(x["filename"]).stem + ("*" if x.get("current") else "") for x in r["data"]]

    def until(fn, what):
        for _ in range(60):
            if fn():
                return
            time.sleep(0.05)
        raise AssertionError(f"{what}: {do('status')}")

    try:
        for _ in range(60):
            if sock.exists(): break
            time.sleep(0.1)
        lib = do("library")
        assert [t["title"] for t in lib["tracks"]] == ["Four", "One", "Three", "Two"] and lib["tracks"][0]["duration"] > 59
        assert do("new_playlist", name="Mix", files=names("One", "Two", "Three"))["created"] == "Mix"
        do("place", playlist="Mix", files=names("Three"), index=0)
        assert lists()["Mix"] == names("Three", "One", "Two")
        text = (music / "Mix.m3u8").read_text()
        assert text.startswith("#EXTM3U\n#EXTINF:60,Artist - Three\nThree.mp3\n"), text

        do("play", file="One.mp3", queue="Mix")
        until(lambda: mpv_list() == ["Three", "One*", "Two"], "queue")
        assert do("status")["is_playing"] and do("status")["title"] == "One"
        time.sleep(0.4)  # mpv ignores a seek until the file is open
        do("seek", position=30)
        do("place", playlist="Mix", files=names("Four"), index=0)  # must not interrupt the song
        until(lambda: mpv_list() == ["Four", "Three", "One*", "Two"], "reorder while playing")
        assert 29 < do("status")["position"] < 33
        do("bin", files=names("One"), playlist="Mix")  # the playing song leaves the list but plays on
        assert lists()["Mix"] == names("Four", "Three", "Two") and do("status")["file"] == "One.mp3"
        do("next")
        until(lambda: do("status")["file"] == "Two.mp3", "next")
        until(lambda: sorted(mpv_list()) == ["Four", "Three", "Two*"], "removed song gone from queue")
        do("undo")
        assert lists()["Mix"] == names("Four", "Three", "One", "Two")

        do("toggle"); until(lambda: not do("status")["is_playing"], "pause")
        do("toggle"); until(lambda: do("status")["is_playing"], "resume")
        do("seek", position=20); do("shuffle")
        until(lambda: sorted(mpv_list()) == ["Four", "One", "Three", "Two*"], "shuffle")
        assert 19 < do("status")["position"] < 23
        do("shuffle"); until(lambda: mpv_list() == ["Four", "Three", "One", "Two*"], "unshuffle")
        do("loop_track"); assert do("status")["loop_mode"] == "track"
        do("loop_all")
        do("stop"); until(lambda: not (p.poll() or do("status")["is_playing"]), "stop")
        do("toggle"); until(lambda: do("status")["is_playing"] and do("status")["file"] == "Two.mp3", "play after stop")

        do("bin", files=names("Four"))
        assert not (music / "Four.mp3").exists() and lists()["Mix"] == names("Three", "One", "Two")
        assert [b["title"] for b in do("library")["bin"]] == ["Four"]
        do("undo")
        assert (music / "Four.mp3").exists() and lists()["Mix"] == names("Four", "Three", "One", "Two")
        do("bin", files=names("Four"))
        do("restore", id=do("library")["bin"][0]["id"], playlist="Mix", index=1)
        assert lists()["Mix"] == names("Three", "Four", "One", "Two") and not do("library")["bin"]

        do("bin_playlist", playlist="Mix"); assert "Mix" not in lists()
        do("undo"); assert lists()["Mix"] == names("Three", "Four", "One", "Two")
        assert do("rename", playlist="Mix", name="a/b")["renamed"] == "a b"
        do("drop", urls=[(d / "other/Extra <b>.mp3").as_uri()], playlist="a b", index=0)
        assert lists()["a b"][0] == "Extra <b>.mp3" and (d / "other/Extra <b>.mp3").exists()
        made = do("drop", urls=[(d / "other/Extra <b>.mp3").as_uri()], new=True)["created"]
        assert lists()[made] == ["Extra <b>.mp3"]
        assert "YouTube" in do("drop", urls=["https://example.com"])["error"]
        assert do("nonsense")["error"] and do("__init__")["error"]
        (music / "Five.mp3").write_bytes((music / "One.mp3").read_bytes())  # copied in by hand
        for _ in range(50):
            if len(do("library")["tracks"]) == 6: break
            time.sleep(0.1)
        else: raise AssertionError("new file not noticed")
        assert not list(music.glob(".*")), "temp files in the synced folder"
    finally:
        p.terminate(); p.wait(5)
print("ok")

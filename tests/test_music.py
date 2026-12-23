"""Music: which folder plays when, own files before those of the game, and nothing but music gets out."""
import os
import shutil
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import client  # noqa: E402

import music  # noqa: E402
import rpgpaths  # noqa: E402
import server  # noqa: E402
import web  # noqa: E402
import world  # noqa: E402


class MusicTests(unittest.TestCase):
    def setUp(self):
        for f in os.listdir(client.SAVE):
            path = os.path.join(client.SAVE, f)
            shutil.rmtree(path) if os.path.isdir(path) else os.remove(path)
        self.shipped = os.path.join(client.SAVE, "shipped")
        p = mock.patch.object(music, "SHIPPED", self.shipped)
        p.start()
        self.addCleanup(p.stop)
        world.start_save("de", world.builtin("de"), overwrite=True)
        self.host = client.Client()

    def put(self, *paths, root=None, what="music"):
        for x in paths:
            path = os.path.join(root or self.shipped, what, "neon_ash", x)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(b"0123456789")

    def state(self, foes=None, kind="shop", danger=1):
        return {"character_created": True, "player": {"name": "A"}, "location": {"name": "X", "node": "x", "danger_level": danger}, "map": {"nodes": [{"id": "x", "name": "X", "type": kind}]}} | (
            {"fight": {"foes": [{"name": "F", "hp": 3, "max_hp": 3, "level": foes}]}} if foes else {})

    def playing(self, **what):
        return music.now(self.state(**what))["key"]

    def test_every_situation_has_its_music(self):
        self.put(*(f"{k}/a.mp3" for k in music.KINDS))
        self.assertEqual([self.playing(), self.playing(foes="weak"), self.playing(foes="boss", kind="bar"), self.playing(kind="bar"), self.playing(danger=5), music.now({})["key"]],
                         [f"neon_ash/{k}" for k in ("ambient", "combat", "boss", "bar", "danger", "title")])

    def test_an_empty_folder_is_no_problem(self):
        self.assertEqual(music.now(self.state()), {"key": "", "tracks": []})
        self.put("ambient/a.mp3", "ambient/notes.txt", "ambient/.gitkeep")
        self.assertEqual(self.playing(foes="boss"), "neon_ash/ambient")
        self.put("combat/a.mp3")
        self.assertEqual((self.playing(foes="boss"), self.playing(danger=5)), ("neon_ash/combat", "neon_ash/ambient"))
        self.assertEqual(len(music.now(self.state())["tracks"]), 1)

    def test_own_files_take_the_place_of_those_of_the_game(self):
        self.put("ambient/game.mp3", "combat/game.mp3")
        self.put("ambient/mine.mp3", root=music.OWN)
        self.assertIn("mine.mp3", music.now(self.state())["tracks"][0])
        self.assertIn("game.mp3", music.now(self.state(foes="weak"))["tracks"][0])

    def test_a_world_of_its_own(self):
        self.put("ambient/game.mp3", "bar/game.mp3")
        made = world.keep(world.builtin("de") | {"name": "Piraten"})
        music.folders()
        self.assertEqual(set(os.listdir(os.path.join(music.OWN, "music", "piraten"))), set(music.KINDS))
        with mock.patch.object(world, "current", lambda: made):
            self.assertEqual(self.playing(), "neon_ash/ambient")  # as long as it has none
            server.app.answer("POST", "/api/music/add?kind=boss&name=a.mp3", {"Host": "127.0.0.1"}, b"x")  # the first one goes to this world, not to Neon Ash
            self.assertEqual((os.listdir(os.path.join(music.OWN, "music", "piraten", "boss")), self.playing(foes="boss"), self.playing()), (["a.mp3"], "piraten/boss", "neon_ash/ambient"))
            self.assertEqual(self.host.post("/api/music", {"base": "bar"}).json()["base"], "bar")
            self.assertEqual(self.playing(), "neon_ash/bar")
            shutil.copytree(os.path.join(self.shipped, "music", "neon_ash", "ambient"), os.path.join(music.OWN, "music", "piraten", "ambient"), dirs_exist_ok=True)
            self.assertEqual(self.playing(foes="weak"), "piraten/ambient")
            self.host.post("/api/music", {"set": "neon_ash"})
            self.assertEqual(self.playing(), "neon_ash/bar")
        self.assertEqual(self.playing(), "neon_ash/ambient")  # the other world is not touched

    def test_what_is_heard_around(self):
        heard = lambda sky=None, **what: [x["key"] for x in music.around(self.state(**what) | ({"weather": {"kind": sky, "since": 0}} if sky else {}))]
        self.assertEqual(heard("rain", kind="market"), ["", ""])  # nothing there: silent
        self.put("street/a.opus", "bar/a.opus", "rain/a.opus", what="sounds")
        self.assertEqual([heard("rain", kind="gang"), heard("storm", kind="market"), heard("rain", kind="bar"), heard("clear", kind="gang"), heard(kind="power")],
                         [["neon_ash/street", "neon_ash/rain"], ["neon_ash/street", "neon_ash/rain"], ["neon_ash/bar", ""], ["neon_ash/street", ""], ["", ""]])
        self.assertEqual([x["key"] for x in music.around({})], ["", ""])  # no character yet
        st = self.state(kind="bar")
        st["map"]["nodes"][0]["name"] = "Bar"  # the player is at X, a spot of the story
        self.assertEqual((music.around(st)[0]["key"], music.situation(st)), ("", "ambient"))
        r = server.app.answer("GET", music.around(self.state(kind="bar"))[0]["tracks"][0], {"Host": "127.0.0.1"})
        self.assertEqual((r.status_code, r.media_type), (200, "audio/ogg"))
        made = world.keep(world.builtin("de") | {"name": "Piraten"})
        with mock.patch.object(world, "current", lambda: made):
            self.assertEqual(heard("rain", kind="gang"), ["", "neon_ash/rain"])  # no neon street among pirates, but rain is rain

    def test_files_for_a_world_that_is_not_made_yet(self):
        add = lambda q: server.app.answer("POST", "/api/music/add?new=1&" + q, {"Host": "127.0.0.1"}, b"x").status_code
        self.assertEqual([add("what=music&kind=combat&name=a.mp3"), add("what=sounds&kind=street&name=b.opus"), add("what=sounds&kind=street&name=c.opus"), add("what=..&kind=street&name=b.opus")], [200, 200, 200, 400])
        self.host.post("/api/music", {"remove": ["street", "c.opus", "sounds"], "new": True})
        there = self.host.get("/api/music?new=1").json()["kinds"]
        self.assertEqual([(k["what"], k["kind"], k["files"]) for k in there if k["files"]], [("music", "combat", ["a.mp3"]), ("sounds", "street", ["b.opus"])])
        self.assertNotIn(music.NEW, music.collections())
        made = world.keep(world.builtin("de") | {"name": "Piraten"})
        music.move_in(made["id"])
        self.assertEqual((music.tracks("piraten", "combat")[1], music.tracks("piraten", "street", "sounds")[1]), (["a.mp3"], ["b.opus"]))
        self.assertFalse(any(k["files"] for k in self.host.get("/api/music?new=1").json()["kinds"]))

    def test_all_devices_hear_the_same(self):
        self.put("ambient/a.mp3", "ambient/b.mp3", "boss/a.mp3")
        clock = [1000.0]
        with mock.patch.object(music.time, "monotonic", lambda: clock[0]), mock.patch.dict(music._air, clear=True):
            ask = lambda *over, key="music/neon_ash/ambient": self.host.post("/api/music/air", {"keys": [key], "over": list(over)}).json()["play"].get(key)
            first = ask()
            clock[0] += 20
            self.assertEqual(ask(), first)  # somebody else, a little later: the same song since the same moment
            second = ask(first["url"])
            self.assertEqual((second["url"] != first["url"], second["since"]), (True, 1020))
            clock[0] += 1
            self.assertEqual(ask(first["url"]), second)  # the other device is at the end of the first one as well
            clock[0] += 10
            ask()
            clock[0] += 300  # a fight: nobody listens
            self.assertEqual(ask()["since"], 1320)
            self.assertEqual(ask(key="music/neon_ash/boss"), ask(key="music/neon_ash/boss") | {"since": clock[0]})
            self.assertEqual([ask(key=k) for k in ("music/neon_ash/title", "music/../ambient", "music/neon_ash/../..", "x")], [None] * 4)
            self.assertEqual(self.host.post("/api/music/air", {"keys": "x"}).json()["play"], {})

    def test_adding_and_removing(self):
        with mock.patch.object(music.shutil, "which", lambda name: None):
            ask = lambda name, kind="combat", data=b"x" * 3_000_000: server.app.answer("POST", f"/api/music/add?kind={kind}&name={name}", {"Host": "127.0.0.1"}, data)
            self.assertEqual(ask("..%2F..%2FMein%20Lied.mp3").status_code, 200)
            self.assertEqual(os.listdir(os.path.join(music.OWN, "music", "neon_ash", "combat")), ["Mein Lied.mp3"])
            self.assertEqual([ask("a.exe").status_code, ask("a.mp3", "..").status_code, ask("a.mp3", data=b"").status_code], [400, 400, 400])
        self.put("ambient/game.mp3")
        self.host.post("/api/music", {"remove": ["ambient", "game.mp3"]})
        self.assertTrue(os.path.exists(os.path.join(self.shipped, "music", "neon_ash", "ambient", "game.mp3")))  # belongs to the game
        self.host.post("/api/music", {"remove": ["combat", "Mein Lied.mp3"]})
        self.assertEqual(music.tracks("neon_ash", "combat")[1], [])

    def test_only_music_gets_out_and_in_pieces(self):
        self.put("ambient/Regen & Neon #1.mp3")
        url = music.now(self.state())["tracks"][0]
        ask = lambda path, **h: server.app.answer("GET", path, {"Host": "127.0.0.1"} | h)
        r = ask(url)
        self.assertEqual((r.status_code, r.media_type, r.body), (200, "audio/mpeg", b"0123456789"))
        r = ask(url, Range="bytes=2-4")
        self.assertEqual((r.status_code, r.body, r.headers["Content-Range"]), (206, b"234", "bytes 2-4/10"))
        self.assertEqual([ask(url, Range=x).body for x in ("bytes=7-", "bytes=-2", "bytes=0-99")], [b"789", b"89", b"0123456789"])
        self.assertEqual(ask(url, Range="bytes=20-").status_code, 416)
        for bad in ("/music/neon_ash/ambient/..%2F..%2F..%2Fsettings.json", "/music/..%2F/ambient/a.mp3", "/music/neon_ash/..%2F..%2F/settings.json"):
            self.assertEqual(ask(bad).status_code, 404, bad)


if __name__ == "__main__":
    unittest.main()

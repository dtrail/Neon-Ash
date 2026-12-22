"""Playing together: the door for guests, their seats in the save, and what they can and cannot reach."""
import http.client
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import unittest
from unittest import mock

from client import GAME as ROOT, SAVE, Client

import engine  # noqa: E402
import hud  # noqa: E402
import party  # noqa: E402
import rpgpaths  # noqa: E402
import savecheck  # noqa: E402
import world  # noqa: E402

FORM = {"cc_gender": "weiblich", "cc_STR": "1", "cc_look": ""}


def character(name, seat=""):
    role = next(iter(engine.load_roles()))
    r = subprocess.run([sys.executable, os.path.join(ROOT, "engine.py"), "create"], input=json.dumps(FORM | {"cc_name": name, "cc_role": role}),
                       capture_output=True, text=True, env=os.environ | {"NEON_ASH_SEAT": seat})
    return r.stdout


class Device:
    """A browser on another device: keeps its cookie."""

    def __init__(self, port):
        self.port, self.cookie = port, None

    def ask(self, method, path, body=None, host=None, **headers):
        con = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        head = {"Content-Type": "application/json", "Host": host or f"127.0.0.1:{self.port}"} | ({"Cookie": self.cookie} if self.cookie else {}) | headers
        con.request(method, path, json.dumps(body).encode() if body is not None else None, head)
        r = con.getresponse()
        raw = r.read().decode("utf-8", "replace")
        if r.getheader("Set-Cookie"):
            self.cookie = r.getheader("Set-Cookie").split(";")[0]
        con.close()
        return r.status, raw


class PartyTests(unittest.TestCase):
    def setUp(self):
        for f in os.listdir(SAVE):
            path = os.path.join(SAVE, f)
            shutil.rmtree(path) if os.path.isdir(path) else os.remove(path)
        world.start_save("de", world.builtin("de"), overwrite=True)
        self.host = Client()
        self.httpd = party.door.open(0)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        party._code = "123456"
        party._wrong.clear()

    def tearDown(self):
        party.shut()

    def device(self, name=None):
        d = Device(self.httpd.server_port)
        if name:
            self.assertEqual(d.ask("POST", "/api/join", {"code": "123 456", "name": name})[0], 200)
        return d

    def state(self):
        return rpgpaths.load_json(rpgpaths.STATE_PATH)

    def test_without_a_seat_nothing_but_the_door(self):
        d = self.device()
        status, page = d.ask("GET", "/")
        self.assertEqual((status, "/api/join" in page, "{{" in page), (200, True, False))
        for path in ("/api/page", "/api/turn?id=1", "/api/latest_scene", "/map.svg", "/img/x.png", "/api/settings"):
            self.assertEqual(d.ask("GET", path)[0], 401, path)
        self.assertEqual(d.ask("POST", "/api/play", {"cmd": ["luck"]})[0], 401)
        self.assertEqual(d.ask("GET", "/api/page", Cookie=f"{party.COOKIE}=made-up")[0], 401)

    def test_a_guest_never_reaches_what_is_the_hosts(self):
        rpgpaths.save_json(rpgpaths.SETTINGS_PATH, {"gemini_api_key": "geheim-1", "gm_models": [{"url": "https://x/v1", "model": "m", "key": "geheim-2"}]})
        character("Godis")
        d = self.device("Kira")
        self.assertEqual(party.door.routes and d.ask("GET", "/")[0], 200)
        self.assertNotIn("geheim", d.ask("GET", "/")[1] + d.ask("GET", "/api/page")[1])
        mine = {(m, p.pattern) for m, p, *_ in party.door.routes}
        self.assertEqual(len(mine), 12)  # whoever adds one has to think about it here
        import server
        for method, pattern, *_ in server.app.routes:
            path = pattern.pattern.replace("\\", "")
            if (method, pattern.pattern) not in mine and "(" not in path:
                self.assertEqual(d.ask(method, path, {} if method == "POST" else None)[0], 404, path)
        for what in ({"cmd": ["newgame"]}, {"cmd": ["credits", "+500"]}, {"cmd": ["language", "en"]}, {"text": "hallo"}, {"form": "world", "fields": {"wg_idea": "x"}}, {"cmd": ["act", "x"]}):
            self.assertEqual(d.ask("POST", "/api/play", what)[0], 400, what)

    def test_only_private_addresses_and_no_foreign_pages(self):
        d = self.device("Kira")
        self.assertEqual(d.ask("GET", "/api/page", host="evil.example:9")[0], 403)
        self.assertEqual(d.ask("POST", "/api/play", {}, Origin="http://evil.example")[0], 403)
        for ip, ok in (("192.168.1.5", True), ("10.0.0.3", True), ("100.101.1.2", True), ("::ffff:192.168.1.5", True), ("8.8.8.8", False), ("", False)):
            self.assertEqual(party.near(ip), ok, ip)
        party._code = ""  # closed
        self.assertEqual(d.ask("GET", "/")[0], 403)

    def test_guessing_the_code_ends_soon(self):
        d = self.device()
        for _ in range(party.TRIES):
            self.assertEqual(d.ask("POST", "/api/join", {"code": "000000", "name": "x"})[0], 403)
        self.assertEqual(d.ask("POST", "/api/join", {"code": "123456", "name": "x"})[0], 429)

    def test_four_and_no_more(self):
        for n in range(party.GUESTS_MAX):
            self.device(f"Gast {n}")
        self.assertEqual(self.device().ask("POST", "/api/join", {"code": "123456", "name": "zu viel"})[0], 409)

    def test_who_comes_back_gets_the_seat_back(self):
        """The address over the internet is another one each time, so the browser does not know its cookie any more."""
        old = self.device("Kira")
        seat = next(iter(party.guests()))
        new = Device(self.httpd.server_port)
        self.assertEqual(old.ask("GET", "/api/page")[0], 200)
        self.assertEqual(new.ask("POST", "/api/join", {"code": "123456", "name": "kira"})[0], 409)  # she is there
        party._seen.clear()
        self.assertEqual(new.ask("POST", "/api/join", {"code": "111111", "name": "kira"})[0], 403)
        self.assertEqual(new.ask("POST", "/api/join", {"code": "123456", "name": "kira"})[0], 200)
        self.assertEqual(list(party.guests()), [seat])
        self.assertEqual((new.ask("GET", "/api/page")[0], old.ask("GET", "/api/page")[0]), (200, 401))

    def test_the_internet_reaches_only_the_door_of_this_game(self):
        lines = ["INF |  https://api.trycloudflare.com |\n", "INF |  https://some-nice-words.trycloudflare.com  |\n", "INF Registered tunnel connection connIndex=0\n"]
        ended, asked = threading.Event(), []

        class Program:
            def __init__(self, cmd, **kw):
                asked.append(cmd)
                self.stderr = self.out()

            def out(self):
                yield from lines
                ended.wait(10)

            def poll(self):
                return 0 if ended.is_set() else None

            def terminate(self):
                ended.set()

            def wait(self):
                pass
        online = party.online
        with mock.patch.object(online, "program", lambda: "cloudflared"), mock.patch.object(online.subprocess, "Popen", Program), mock.patch.object(party, "let_in", lambda: None):
            self.host.post("/api/party", {"online": True})
            for _ in range(100):
                there = self.host.get("/api/party").json()["online"]
                if there["state"] == "on":
                    break
                time.sleep(0.02)
        self.assertEqual(there["url"], "https://some-nice-words.trycloudflare.com")
        self.assertEqual(asked[0][-1], f"http://127.0.0.1:{party.port()}")  # the door of the guests, not the game of the host
        name = "some-nice-words.trycloudflare.com"
        ask = lambda host, origin=None: party.door.answer("GET", "/", {"Host": host} | ({"Origin": origin} if origin else {}), client="127.0.0.1").status_code
        self.assertEqual([ask(name), ask(name, "https://" + name), ask(name, "https://evil.example"), ask("other.trycloudflare.com")], [200, 200, 403, 403])
        self.assertEqual(self.host.post("/api/party", {"online": False}).json()["online"]["state"], "off")
        self.assertTrue(ended.is_set())
        self.assertEqual(ask(name), 403)

    def test_everybody_has_a_character_of_their_own(self):
        d = self.device("Kira")
        wait = json.loads(d.ask("GET", "/api/page")[1])
        self.assertIn("richtet das Spiel noch ein", json.dumps(wait["form"], ensure_ascii=False))
        character("Godis")
        st = self.state()
        st.pop("world", None)  # a game from before there were several worlds
        rpgpaths.save_json(rpgpaths.STATE_PATH, st)
        before = self.state()
        form = json.loads(d.ask("GET", "/api/page")[1])["form"]
        self.assertIn("cc_name", json.dumps(form))
        role = next(iter(engine.load_roles()))
        taken = {"form": "character", "fields": FORM | {"cc_name": "godis", "cc_role": role}}
        d.ask("POST", "/api/play", taken)
        self.assertIn("heißt schon jemand", json.dumps(json.loads(d.ask("GET", "/api/page")[1])["form"], ensure_ascii=False))
        self.assertEqual(d.ask("POST", "/api/play", {"form": "character", "fields": FORM | {"cc_name": "Nova", "cc_role": role}})[0], 200)
        now = self.state()
        self.assertEqual((now["player"], now["location"], "seat" in now), (before["player"], before["location"], False))
        self.assertEqual([p["player"]["name"] for p in now["party"].values()], ["Nova"])
        mine, hosts = json.loads(d.ask("GET", "/api/page")[1]), self.host.get("/api/page").json()
        self.assertEqual((mine["name"], hosts["name"]), ("Nova", "Godis"))
        self.assertIn("Mit dabei: Godis", json.dumps(mine["status"], ensure_ascii=False))
        self.assertIn("Mit dabei: Nova", json.dumps(hosts["status"], ensure_ascii=False))

    def test_what_a_guest_does_changes_only_their_own_character(self):
        character("Godis")
        d = self.device("Kira")
        seat = next(iter(party.guests()))
        character("Nova", seat)
        self.assertEqual(d.ask("POST", "/api/play", {"cmd": ["luck"]})[0], 200)
        self.assertEqual(d.ask("POST", "/api/play", {"cmd": ["unequip", "weapon"]})[0], 200)
        st = self.state()
        guest, host = st["party"][seat]["player"], st["player"]
        self.assertTrue(engine.lucky(guest) and not engine.lucky(host))
        # the other way round: the host plays on, the guest's character stays as it is
        subprocess.run([sys.executable, os.path.join(ROOT, "engine.py"), "credits", "-50"], capture_output=True, env=os.environ | {"NEON_ASH_SEAT": ""})
        self.assertEqual((self.state()["player"]["credits"], self.state()["party"][seat]["player"]), (host["credits"] - 50, guest))

    def test_backups_and_repairs_know_the_seats(self):
        character("Godis")
        character("Nova", "g1")
        with rpgpaths.sitting("g1"):
            savecheck.check()
        with open(savecheck._backups()[-1], encoding="utf-8") as f:
            self.assertEqual(json.load(f)["player"]["name"], "Godis")
        with open(rpgpaths.STATE_PATH, "w") as f:
            f.write("kaputt")
        with rpgpaths.sitting("g1"):
            st, _ = savecheck.check()
            self.assertEqual(st["player"]["name"], "Nova")
        self.assertEqual((self.state()["player"]["name"], self.state()["party"]["g1"]["player"]["name"]), ("Godis", "Nova"))

    def test_whose_words_are_whose(self):
        character("Godis")
        character("Nova", "g1")
        rpgpaths.save_json(rpgpaths.LATEST_SCENE_PATH, {"id": "5", "text": "[Narrator]: Regen.", "after": "x", "said": {"to": None, "how": "here", "words": "Hallo!"}, "actions": []})
        page = lambda: hud.page(self.state(), lambda items: ({}, False))  # noqa: E731
        self.assertTrue(page()["stage"]["lines"][0].get("me"))
        with rpgpaths.sitting("g1"):
            p = page()
            self.assertEqual((p["stage"]["lines"][0]["who"], p["chat"][0]["said"], p["name"]), ("Godis", None, "Nova"))

    def test_removing_a_guest(self):
        character("Godis")
        d = self.device("Kira")
        seat = next(iter(party.guests()))
        character("Nova", seat)
        self.assertEqual(self.host.get("/api/party").json()["guests"], [{"seat": seat, "name": "Kira", "here": False, "character": "Nova"}])
        self.assertEqual(self.host.post("/api/party", {"remove": seat}).json()["guests"], [])
        self.assertEqual((d.ask("GET", "/api/page")[0], self.state()["party"]), (401, {}))

    def test_a_game_alone_is_stored_as_before(self):
        character("Godis")
        st = self.state()
        self.assertFalse({"party", "seat"} & set(st))
        self.assertIs(rpgpaths.unseated(st), st)
        self.assertEqual(rpgpaths.others(st), [])
        self.assertNotIn("Mit dabei", json.dumps(self.host.get("/api/page").json(), ensure_ascii=False))

    def test_the_host_opens_and_closes(self):
        party.shut()
        with mock.patch.object(party, "port", lambda: 18999), mock.patch.object(party, "addresses", lambda: ["192.168.0.9"]):
            there = self.host.post("/api/party", {"open": True}).json()
            self.assertEqual((there["open"], len(there["code"]), there["urls"]), (True, 6, ["http://192.168.0.9:18999"]))
            self.assertEqual(Device(18999).ask("GET", "/")[0], 200)
            self.assertEqual(self.host.post("/api/party", {"open": False}).json()["urls"], [])
            with self.assertRaises(OSError):
                Device(18999).ask("GET", "/")


if __name__ == "__main__":
    unittest.main()

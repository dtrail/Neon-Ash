"""A whole game with a pretend provider: no network, no keys.   python3 -m unittest discover -s tests"""
import json
import os
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from client import SAVE, Client  # noqa: E402

import engine  # noqa: E402
import gm  # noqa: E402
import hud  # noqa: E402
import rpgpaths  # noqa: E402
import weather  # noqa: E402
import world  # noqa: E402

climate, weather.climate = weather.climate, lambda: {}  # a sky that changes by chance would make every other test one of luck: test_weather.py puts it back
MOODS = ["Der Regen trommelt auf das Vordach, irgendwo heult eine Sirene", "Neonlicht flackert über nassen Beton und niemand sagt ein Wort",
         "Ein Aufzug rattert nach oben, es riecht nach Ozon und altem Öl"]


def scene(name):
    """A new scene every time: a nearly equal one counts as the last one told again."""
    mood = MOODS[sum(map(ord, name)) % len(MOODS)]
    return f'''[Narrator]: {name} beginnt. {mood}.
[Mira|f|ruhig]: "{" ".join(reversed(mood.split()))}"
AT: Safehouse
ACTIONS: Zuhören | Das Schloss hacken [Hacking 15]
DO: item add "Chip {name}"
LOG: {name} passiert etwas.'''


class Provider(BaseHTTPRequestHandler):
    """Answers with the next entry of `script`: a text, or (status, error)."""
    script, seen = [], []

    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.seen.append(body | {"auth": self.headers.get("Authorization")})
        answer = self.script.pop(0)
        if isinstance(answer, tuple):
            self.send_response(answer[0])
            self.end_headers()
            self.wfile.write(json.dumps({"error": {"message": answer[1]}}).encode())
            return
        text, _, cut = answer.partition("<CUT>")
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        self.wfile.write(b": waiting\n\n")
        for i in range(0, len(text), 9):
            self.wfile.write(b"data: " + json.dumps({"choices": [{"delta": {"content": text[i:i + 9]}}]}).encode() + b"\n\n")
        if not _:
            self.wfile.write(b"data: [DONE]\n\n")


class GameTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = Client()
        cls.http = HTTPServer(("127.0.0.1", 0), Provider)
        cls.url = f"http://127.0.0.1:{cls.http.server_port}/v1"
        threading.Thread(target=cls.http.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.http.shutdown()
        cls.http.server_close()

    def setUp(self):
        for f in ("history.jsonl", "open_turn.json", "latest_scene.json", "log.md", "state.json", "settings.json", "assistant.json"):
            if os.path.exists(os.path.join(SAVE, f)):
                os.remove(os.path.join(SAVE, f))
        world.start_save("de")
        st = rpgpaths.load_json(rpgpaths.STATE_PATH)
        st |= {"language": "de", "character_created": True}
        st["player"] |= {"name": "Vex", "role": "Hacker", "hp": 10, "max_hp": 10, "credits": 100}
        rpgpaths.save_json(rpgpaths.STATE_PATH, st)
        Provider.script.clear()
        Provider.seen.clear()
        gm._fits.clear()
        gm.current, gm.GOODS_TRIES = None, 0
        self.use("one")

    def use(self, *models, key="secret"):
        self.client.post("/api/gm", json={"models": [{"id": m, "url": self.url, "model": m, "key": key} for m in models]})

    def play(self, *answers, args=None, **data):
        """One whole turn -> its last state."""
        Provider.script[:] = answers
        turn = gm.start(args or [data["text"]], rpgpaths.load_dict(rpgpaths.SETTINGS_PATH), background=False)
        return turn.state()

    def page(self):
        return self.client.get("/api/page").json()

    # --- connections ---
    def test_keys_stay_on_the_server_and_with_their_provider(self):
        for answer in (self.client.get("/api/gm").text, self.client.get("/api/settings").text, self.client.get("/api/page").text):
            self.assertNotIn("secret", answer)
        stored = lambda: rpgpaths.load_dict(rpgpaths.SETTINGS_PATH)["gm_models"][0]  # noqa: E731
        self.client.post("/api/gm", json={"models": [{"id": "one", "url": self.url, "model": "two", "key": ""}]})
        self.assertEqual((stored()["model"], stored()["key"]), ("two", "secret"))  # an empty field keeps it
        self.client.post("/api/settings", json={"images_enabled": False, "gm_models": []})
        self.assertEqual(stored()["key"], "secret")  # the other settings never touch it
        self.client.post("/api/gm", json={"models": [{"id": "one", "url": "https://example.org/v1", "model": "two", "key": ""}]})
        self.assertEqual(stored()["key"], "")  # another address never gets it

    def test_gemini_uses_the_key_of_the_voices(self):
        sett = {"gemini_api_key": "g", "gm_models": [{"id": "1", "url": gm.PROVIDERS[1][1], "model": "x"}, {"id": "2", "url": "https://example.org", "model": "x"}]}
        self.assertEqual([c["key"] for c in gm.connections(sett)], ["g", ""])

    def test_addresses(self):
        self.assertEqual(gm.clean_url(" openrouter.ai/api/v1/chat/completions/ "), "https://openrouter.ai/api/v1")
        self.assertEqual(gm.clean_url("http://127.0.0.1:11434/v1/"), "http://127.0.0.1:11434/v1")
        for bad in ("", "file:///etc/passwd", "ftp://x.org", None):
            self.assertEqual(gm.clean_url(bad), "")

    def test_thinking_is_off_and_refused_fields_are_left_out(self):
        self.assertIsNone(self.client.post("/api/gm/test", json={"id": "zz", "url": "nope://x", "model": "m"}).json().get("seconds"))
        Provider.script[:] = [(400, "unknown field"), (400, "unknown field"), "ready", "ready"]
        ask = lambda: self.client.post("/api/gm/test", json={"id": "one", "url": self.url, "model": "one", "key": ""})  # noqa: E731
        self.assertEqual(ask().status_code, 200)
        self.assertEqual([x.get("reasoning_effort") for x in Provider.seen], ["none", "low", None])
        self.assertEqual(ask().status_code, 200)
        self.assertEqual(len(Provider.seen), 4)  # learned: no second round of refusals
        self.assertEqual(Provider.seen[-1]["auth"], "Bearer secret")
        self.assertEqual(gm.extras("https://openrouter.ai/api/v1")[0]["reasoning"], {"enabled": False})

    # --- the assistant ---
    def test_the_assistant_answers_and_changes_nothing(self):
        before = rpgpaths.load_json(rpgpaths.STATE_PATH)
        Provider.script[:] = ["Jede Strecke kostet **2 Ticks** zu Fuß.", "Stimmt, du bist noch im Safehouse.\nNOTE: Der Spieler ist im Safehouse."]
        data = self.client.post("/api/assistant", json={"text": "Wie funktioniert Bewegung?"}).json()
        self.assertEqual((data["name"], data["talk"][-1]["q"], data["talk"][-1]["a"]), ("Echo", "Wie funktioniert Bewegung?", "Jede Strecke kostet 2 Ticks zu Fuß."))
        sent = Provider.seen[-1]["messages"]
        for known in ("## 9. Zeit und Reisen", "Known places: Safehouse", "Vex (Hacker)", "Deutsch"):
            self.assertIn(known, sent[0]["content"])
        data = self.client.post("/api/assistant", json={"text": "Wieso bin ich in der Klinik?"}).json()
        self.assertIn("Wie funktioniert Bewegung?", [m["content"] for m in Provider.seen[-1]["messages"]])
        self.assertEqual((data["talk"][-1]["a"], data["talk"][-1]["note"]), ("Stimmt, du bist noch im Safehouse.", "Der Spieler ist im Safehouse."))
        self.assertEqual(rpgpaths.load_json(rpgpaths.STATE_PATH), before)
        self.assertFalse(os.path.exists(rpgpaths.OPEN_TURN_PATH))
        for _ in range(2):  # pressed twice: told once
            data = self.client.post("/api/assistant", json={"tell": data["talk"][-1]["id"]}).json()
        self.assertTrue(data["talk"][-1]["told"])
        self.assertEqual(rpgpaths.load_json(rpgpaths.STATE_PATH)["corrections"], ["Der Spieler ist im Safehouse."])
        self.play(scene("Eins"), text="Weiter")
        self.assertIn("CORRECTION", Provider.seen[-1]["messages"][-1]["content"])
        self.assertNotIn("corrections", {k for k, v in rpgpaths.load_json(rpgpaths.STATE_PATH).items() if v})

    def test_the_assistant_in_trouble(self):
        ask = lambda **d: self.client.post("/api/assistant", json=d)  # noqa: E731
        self.assertEqual(ask(text=" ").status_code, 400)
        self.assertEqual(ask(tell="17").status_code, 400)
        Provider.script[:] = [(429, "quota")]
        r = ask(text="Was kann ich?")
        self.assertEqual(r.status_code, 400)
        self.assertNotIn("secret", r.text)
        self.use("one", "two")
        Provider.script[:] = [(429, "quota"), "Hacken."]
        self.assertEqual(ask(text="Was kann ich?").json()["talk"][-1]["a"], "Hacken.")

    def test_no_roll_for_looking_up_contacts(self):
        self.play(scene("Eins"), text="Ich sehe mich um")
        end = self.play("ROLL: Hacking 11\n", scene("Zwei"), text="Habe ich Kontakte im Deck?")
        self.assertEqual((end["step"], end["error"]), ("done", ""))
        self.assertFalse(rpgpaths.load_json(rpgpaths.LATEST_SCENE_PATH).get("rolls"))
        self.assertNotIn("FIRST decide", Provider.seen[-1]["messages"][-1]["content"])

    # --- a turn ---
    def test_one_request_and_the_scripts_do_the_rest(self):
        end = self.play(scene("Eins"), text="Ich sehe mich um")
        self.assertEqual((end["step"], end["error"], len(Provider.seen)), ("done", "", 1))
        page = self.page()
        self.assertEqual(page["chat"][-1]["action"], "Ich sehe mich um")
        self.assertIn("Das Schloss hacken", page["buttons"][1]["label"])
        self.assertIn("Chip Eins", json.dumps(page["tabs"]["inventory"], ensure_ascii=False))
        self.assertFalse(os.path.exists(rpgpaths.OPEN_TURN_PATH))
        sent = Provider.seen[0]["messages"][1]["content"]
        for needed in ("PLAYER ACTION: Ich sehe mich um", "Vex (Hacker)", "FIRST scene", "ACTIONS:"):
            self.assertIn(needed, sent)
        for machinery in ("engine.py", "turn.py", "EOF", "python3"):  # nothing here is run or copied by the model
            self.assertNotIn(machinery, sent)

    def test_button_with_a_chance_rolls_once_also_after_a_failed_request(self):
        self.play(scene("Eins"), text="los")
        args = ["--pick", "Das Schloss hacken"]
        self.assertIn("429", self.play((429, "quota"), args=args)["error"])
        rolls = rpgpaths.load_dict(rpgpaths.OPEN_TURN_PATH)["rolls"]
        self.assertEqual((len(rolls), rolls[0]["on"]), (1, "Hacking"))
        self.assertEqual(self.play(scene("Zwei"), args=args)["step"], "done")
        self.assertEqual(rpgpaths.load_dict(rpgpaths.LATEST_SCENE_PATH)["rolls"], rolls)
        self.assertIn("ROLLED for this action", Provider.seen[-1]["messages"][1]["content"])
        self.assertNotIn("FIRST decide", Provider.seen[-1]["messages"][1]["content"])

    def test_typed_action_can_ask_for_a_roll_once(self):
        self.play(scene("Eins"), text="los")
        end = self.play("ROLL: Stealth 12", scene("Zwei"), text="Ich schleiche vorbei")
        self.assertEqual((end["step"], len(Provider.seen)), ("done", 3))
        self.assertIn("FIRST decide", Provider.seen[1]["messages"][1]["content"])
        self.assertIn("ROLLED for this action", Provider.seen[2]["messages"][1]["content"])
        self.assertIn("🎲", end["ui"][0]["title"])  # on the screen while the model still writes
        last = rpgpaths.load_dict(rpgpaths.LATEST_SCENE_PATH)
        self.assertEqual([r["on"] for r in last["rolls"]], ["Stealth"])
        self.assertNotIn("ROLL", last["text"])

    def test_next_model_steps_in(self):
        self.use("one", "two")
        for n, bad in enumerate(((401, "bad key secret"), (503, "busy"), "Gerne! Hier ist die Szene:", "[Narrator]: Er hebt die Hand und<CUT>")):
            end = self.play(bad, scene("abcd"[n]), text=f"Versuch {n}")
            self.assertEqual((end["step"], end["error"]), ("done", ""), bad)
            self.assertEqual(Provider.seen[-1]["model"], "two")
        end = self.play((401, "bad key secret"), (429, "quota"), text="nichts geht")
        self.assertTrue(end["done"])
        self.assertIn("one: ", end["error"])
        self.assertIn("two: ", end["error"])
        self.assertNotIn("secret", end["error"])

    def test_last_scene_once_more_is_no_answer(self):
        self.play(scene("Eins"), text="los")
        self.assertTrue(self.play(scene("Eins"), text="weiter")["error"])
        self.assertEqual(len(self.page()["chat"]), 1)

    def test_missing_options_and_refused_changes_are_asked_for(self):
        bare = scene("Eins").split("ACTIONS:")[0]
        self.play(bare, "ACTIONS: Warten | Rennen [Athletics 13]", text="los")
        self.assertEqual([a["label"] for a in rpgpaths.load_dict(rpgpaths.LATEST_SCENE_PATH)["actions"]], ["Warten", "Rennen"])
        self.play(scene("Zwei").replace('item add "Chip Zwei"', "zaubern 5"), 'DO: credits -30', text="weiter")
        self.assertEqual(rpgpaths.load_json(rpgpaths.STATE_PATH)["player"]["credits"], 70)
        self.assertEqual(len(self.page()["chat"]), 2)  # the correction is no scene of its own

    def test_wrapping_and_thoughts_are_removed(self):
        raw = f"<think>ROLL: Hacking 3\n[Narrator]: geheim</think>Hier ist die Szene:\n\n```\n{scene('Eins')}\n```"
        self.assertEqual(gm.answer(raw), scene("Eins"))
        self.assertIsNone(gm.wanted_roll(raw, True))
        self.assertEqual(gm.visible("<think>noch nicht fertig"), "")
        self.assertEqual(gm.visible("[Narrator]: Regen.\nACTI"), "[Narrator]: Regen.")
        self.assertEqual(gm.visible("[Narrator]: Regen.\n[Mira|f"), "[Narrator]: Regen.")
        self.assertEqual(gm.visible("[Narrator]: Regen.\nAT: Bar\nACTIONS: Gehen"), "[Narrator]: Regen.")

    # --- the page ---
    def test_only_known_commands_and_never_a_shell(self):
        for cmd in (["rm", "-rf", "/"], ["damage", "5"], ["create"], [], ["act"], ["act", ""], "act x"):
            self.assertEqual(self.client.post("/api/play", json={"cmd": cmd}).status_code, 400, cmd)
        self.assertEqual(rpgpaths.load_json(rpgpaths.STATE_PATH)["player"]["hp"], 10)
        nasty = 'Gehen; touch /tmp/x & $(id) `id` "so" <EOF>'
        self.play(scene("Eins"), text=nasty)
        self.assertEqual(self.page()["chat"][-1]["action"], nasty)

    def test_every_button_of_every_tab_is_understood(self):
        self.play(scene("Eins"), text="los")
        page, found = self.page(), []

        def walk(x):
            if isinstance(x, dict):
                if x.get("type") == "button":
                    found.append(x)
                list(map(walk, x.values()))
            elif isinstance(x, list):
                list(map(walk, x))
        walk(page)
        self.assertGreaterEqual(len(found), 2)
        for b in found:
            self.assertIn(b["cmd"][0], gm.MENU + ("act",), b)

    def test_one_turn_at_a_time_and_stop(self):
        gm.current = gm.Turn("läuft")
        self.assertEqual(self.client.post("/api/play", json={"text": "zweite"}).status_code, 409)
        self.assertEqual(self.page()["turn"], gm.current.id)
        self.client.post("/api/turn/stop")
        now = self.client.get(f"/api/turn?id={gm.current.id}&seen=-1").json()
        self.assertEqual((now["done"], now["step"]), (True, "stopped"))
        self.assertIsNone(self.page()["turn"])
        self.assertTrue(self.client.get("/api/turn?id=old").json()["gone"])

    def test_too_late_to_stop(self):
        """A scene that is being saved is saved: else the next turn would start while the script still writes the save."""
        gm.current = turn = gm.Turn("läuft")
        gm.saving(turn)
        self.client.post("/api/turn/stop")
        self.assertEqual((turn.done, turn.stopped), (False, False))
        self.assertEqual(self.client.post("/api/toggle_pause").status_code, 409)
        turn.show(done=True)
        gm.current = turn = gm.Turn("läuft")
        gm.stop()
        self.assertRaises(gm.Stopped, gm.saving, turn)

    def test_odd_pieces_of_an_answer(self):
        conn = {"model": "x", "key": ""}
        for data in ([], None, {"choices": None}, {"choices": [None]}, {"choices": [{"delta": None, "message": None}]}):
            self.assertEqual(gm._words(data, conn), "", data)

    def test_no_model_or_no_text(self):
        self.client.post("/api/gm", json={"models": []})
        self.assertFalse(self.page()["ready"])
        self.assertEqual(self.client.post("/api/play", json={"text": "los"}).status_code, 400)
        self.use("one")
        self.assertEqual(self.client.post("/api/play", json={"text": "  "}).status_code, 400)

    def test_history_keeps_every_scene_once(self):
        rpgpaths.save_json(rpgpaths.LATEST_SCENE_PATH, {"id": "1", "text": "[Narrator]: Eine Szene, lange bevor es den Verlauf gab.", "after": "früher"})
        self.play(scene("Eins"), text="los")
        self.assertEqual([s["action"] for s in self.page()["chat"]], ["früher", "los"])
        with open(rpgpaths.HISTORY_PATH, "a", encoding="utf-8") as f:
            f.write('{"id": "kaputt", "te\n')
        self.play(scene("Zwei"), text="weiter")
        self.assertEqual([s["action"] for s in self.page()["chat"]], ["früher", "los", "weiter"])
        self.assertNotIn("Erzähler:", json.dumps(self.page()["chat"], ensure_ascii=False))  # a page to read, not a chat with tags

    def test_new_game_shows_the_form_and_tells_the_first_scene(self):
        self.play(scene("Eins"), text="los")
        self.assertEqual(self.client.post("/api/play", json={"cmd": ["newgame"]}).json(), {"changed": True})
        self.assertEqual(hud.history(), [])
        self.assertIn("form", self.page())
        self.client.post("/api/play", json={"cmd": ["language", "de"]})
        self.assertIn("wg_idea", json.dumps(self.page()["form"]))
        self.client.post("/api/play", json={"cmd": ["world", "neon_ash"]})
        self.assertIn("cc_name", json.dumps(self.page()["form"]))
        form = {"cc_name": "", "cc_gender": "weiblich", "cc_role": "Hacker"} | {"cc_" + k: "0" for k in engine.STATS}
        self.client.post("/api/play", json={"form": "character", "fields": form})
        self.assertIn("form", self.page())
        with mock.patch.object(gm, "start", return_value=mock.Mock(id="t")) as start:
            got = self.client.post("/api/play", json={"form": "character", "fields": form | {"cc_name": 'Nyx, "die" $1'}}).json()
        self.assertEqual((got, start.call_args[0][0]), ({"turn": "t"}, ["Das Spiel beginnt"]))
        self.assertEqual(rpgpaths.load_json(rpgpaths.STATE_PATH)["player"]["name"], 'Nyx, "die" $1')

    def test_broken_value_costs_one_tab_not_the_page(self):
        st = rpgpaths.load_json(rpgpaths.STATE_PATH)
        st["quests"] = [7, None]
        rpgpaths.save_json(rpgpaths.STATE_PATH, st)
        with mock.patch.object(hud, "tab_map", side_effect=KeyError("x")):
            page = self.page()
        self.assertEqual(page["tabs"]["map"][0]["type"], "alert")
        self.assertTrue(page["tabs"]["character"])


if __name__ == "__main__":
    unittest.main()

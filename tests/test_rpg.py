"""Offline tests: python3 -m unittest discover -s tests   (no API keys / network needed)."""
import base64
import io
import json
import time
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from client import GAME as ROOT, SAVE, Client  # noqa: E402

import i18n  # noqa: E402
import rpgpaths  # noqa: E402
import savecheck  # noqa: E402
import scene_tags  # noqa: E402
import hud  # noqa: E402
import world  # noqa: E402

STATE = {
    "name": "Godis", "archetype": "Netrunner", "hp": 9, "max_hp": 11, "essenz": 5.5,
    "credits": 150, "xp": 3, "edge": "2/2", "location": "Sektor 4 – Rostgasse",
    "world_tick": 6, "paused": False, "pending_events": ["Drohnen über Sektor 4."],
    "inventory": ["Stimpack (Heilt 1d6+2 HP)", {"name": "Kommlink", "price": 40}],
    "equipment": {"head": "Leer", "cyberdeck": "Mk.II"},
    "skills": {"Icebreaking": "+1"}, "attributes": {"KOER": "-1", "TEC": "+2"},
    "quests": {"active": "Der kalte Datenkern", "target": "Daten zu Mirek bringen", "danger": "2/5"},
    "factions": {"Kurogane Corp": 0}, "discovered_sectors": ["Sektor 4 – Rostgasse", "Sektor 3"],
    "vehicles": [], "humanity": 48, "conditions": {"Stress": 1},
}


# A save as the game writes it (nested "player"/"location")
NEON = {
    "campaign": "Neon Ash", "paused": True, "world_tick": 22, "world_time": "2089-11-14 14:30",
    "player": {
        "name": "Godis", "archetype": "Netrunner", "hp": 3, "max_hp": 11, "essence": 5.5,
        "max_essence": 6.0, "edge": 2, "max_edge": 2, "armor": 0, "credits": 2370, "xp": 3,
        "stats": {"KOER": -1, "TEC": 2}, "skills": {"Icebreaking": 1}, "conditions": ["Blutung"],
        "cyberware": [{"name": "Neural-Link", "essence_cost": 0.5, "effect": "Deck-Interface"}],
        "inventory": [
            {"name": "Stimpack", "type": "consumable", "qty": 1, "effect": "Heilt 1d6+2 HP", "value": 60},
            {"name": "Kommlink", "type": "gear", "slot": None, "bonus": "Kommunikation", "value": 40},
            {"name": "Smartlink-Brille", "type": "gear", "slot": "head", "value": 250}],
        "equipped": {"head": None, "body": {"name": "Regenmantel", "bonus": "+0 Rüstung"}, "hands": None,
                     "deck": {"name": "Cyberdeck Mk.I", "bonus": "+0 Hacking"}},
    },
    "location": {"name": "Bar 'Datenfluss' – Sektor 3", "danger_level": 2, "notes": "Sicher."},
    "quests": [{"title": "Kurogane-Server-Raid", "status": "completed", "notes": "2.000 Cr erhalten."}],
    "factions": {"Kurogane_Corp": -1}, "pending_events": [], "log_entries": [], "available_jobs": [],
}


def each(ui, kind=None):
    """Every node of a page, at any depth."""
    if isinstance(ui, list):
        for x in ui:
            yield from each(x, kind)
    elif isinstance(ui, dict):
        if "type" in ui and kind in (None, ui["type"]):
            yield ui
        for x in ui.values():
            yield from each(x, kind)


def page(st=None):
    """What the player sees of this save."""
    if st is not None:
        rpgpaths.save_json(rpgpaths.STATE_PATH, st)
    return hud.page(rpgpaths.load_json(rpgpaths.STATE_PATH), lambda items: ({}, False))


def texts(ui):
    """Every word the player can read."""
    return "\n".join(str(v) for n in each(ui) for k, v in n.items() if k in ("value", "label", "message", "title", "name", "note", "items"))


def commands(ui):
    """{button label: what it does}"""
    return {b.get("hint") or b["label"]: b.get("cmd") or b.get("form") for b in each(ui, "button")}


def form(body=0, **other):
    """The answer of the character form."""
    return json.dumps({"cc_name": "Vex", "cc_handle": "Glitch", "cc_gender": "weiblich", "cc_role": "Hacker", "cc_BODY": body, "cc_REF": 1,
                       "cc_TECH": 2, "cc_MIND": 1, "cc_PRES": 0, "cc_look": "silberner Undercut", "cc_background": "Straße"} | other)


class SceneTagTests(unittest.TestCase):
    def test_narrator_reset_and_aliases(self):
        text = 'Regen.\n\n[Dex|m]: "Hallo."\n\nEr geht.\n[Erzähler]: Stille.\n```json\n{}\n```'
        self.assertEqual(scene_tags.parse_segments(text), [
            ("Narrator", "Regen."), ("Dex|m", '"Hallo."'), ("Narrator", "Er geht.\nStille.")])

    def test_unquoted_line_after_npc_quote_is_narrator(self):
        self.assertEqual(scene_tags.parse_segments('[Dex]: „Gute Wahl."\n„Noch was?"\nEr grinst.'), [
            ("Dex", '„Gute Wahl."\n„Noch was?"'), ("Narrator", "Er grinst.")])

    def test_speakers(self):
        self.assertEqual(scene_tags.speakers("[Mira|w|ruhig]: a\n[GM]: b"), ["Mira", "Narrator"])




class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import server
        cls.server = server
        cls.client = Client()

    def setUp(self):
        shutil.rmtree(rpgpaths.VOICED_DIR, ignore_errors=True)  # every test makes its own recording
        rpgpaths.save_json(rpgpaths.STATE_PATH, STATE)
        rpgpaths.save_json(rpgpaths.LATEST_SCENE_PATH, {"id": "1", "text": 'Regen.\n[Mira|w]: "Hallo."\nSie geht.'})
        self.client.post("/api/settings", json={"gemini_api_key": "g-key", "elevenlabs_api_key": "e-key",
                                                "audio_enabled": True, "voice_narrator": True})

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_webui_javascript_parses(self):
        # The page script lives in a Python string: a stray "\n" or a duplicate
        # `let` silently breaks every button (see commit be70215).
        import re
        html = self.client.get("/").text
        scripts = re.findall(r"<script>(.*?)</script>", html, re.S)
        self.assertIn("function checkNewScene", "".join(scripts))
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
            f.write("\n;\n".join(scripts))  # together: they share their names in the browser too
        res = subprocess.run(["node", "--check", f.name], capture_output=True, text=True)
        os.unlink(f.name)
        self.assertEqual(res.returncode, 0, res.stderr)

    def test_the_page_and_its_data(self):
        self.assertIn("Neon Ash", self.client.get("/").text)
        self.assertIn("Godis", self.client.get("/api/page").json()["status"]["children"][1]["value"])
        self.assertEqual(self.client.get("/api/health").json()["game"], "Neon Ash")
        self.assertEqual(self.client.get("/nothing/here").status_code, 404)

    def test_waiting_page_gets_the_new_scene_at_once(self):
        import threading
        import time
        t0 = time.monotonic()
        same = self.client.get("/api/latest_scene?after=1&wait=0.5").json()
        self.assertEqual(same["scene"]["id"], "1")
        self.assertGreaterEqual(time.monotonic() - t0, 0.4)  # nothing new: the question stays open
        t0 = time.monotonic()
        later = threading.Timer(0.3, lambda: rpgpaths.save_json(rpgpaths.LATEST_SCENE_PATH, {"id": "2", "text": "Neu."}))
        later.start()
        self.assertEqual(self.client.get("/api/latest_scene?after=1&wait=15").json()["scene"]["id"], "2")
        self.assertLess(time.monotonic() - t0, 8)
        later.join()
        self.assertEqual(self.client.get("/api/latest_scene?after=1&wait=15").json()["scene"]["id"], "2")  # missed one

    def test_settings_keep_keys(self):
        self.client.post("/api/settings", json={"gemini_api_key": "", "tts_engine": "elevenlabs"})
        s = self.client.get("/api/settings").json()
        self.assertEqual((s["gemini_api_key"], s["tts_engine"]), ("", "elevenlabs"))  # keys never leave the server
        self.assertIn("gemini_api_key", s["stored_keys"])
        self.assertNotIn("g-key", json.dumps(s))
        self.assertEqual(rpgpaths.load_json(rpgpaths.SETTINGS_PATH)["gemini_api_key"], "g-key")

    def test_only_this_device_may_use_the_server(self):
        own = self.client._url
        self.assertEqual(self.client.get("/api/settings", headers={"Host": "evil.example:8001"}).status_code, 403)
        for origin in ("https://evil.example", "null", own.replace("127.0.0.1", "localhost")):
            self.assertEqual(self.client.post("/api/toggle_pause", headers={"Origin": origin}).status_code, 403, origin)
        self.assertEqual(self.client.get("/api/page", headers={"Origin": own}).status_code, 200)

    def test_model_list_keeps_settings_saved_meanwhile_and_the_last_good_list(self):
        def slow(key):
            self.client.post("/api/settings", json={"azure_api_key": "typed-meanwhile"})
            return ["gemini-9-tts"]
        with mock.patch.object(self.server, "list_gemini_tts_models", side_effect=slow), \
                mock.patch.object(self.server, "list_elevenlabs_models", return_value=["eleven_x"]):
            self.client.get("/api/models")
        err = self.server.HTTPException(status_code=502, detail="offline")
        with mock.patch.object(self.server, "list_gemini_tts_models", side_effect=err), \
                mock.patch.object(self.server, "list_elevenlabs_models", side_effect=err):
            self.assertIn("gemini-9-tts", self.client.get("/api/models").json()["gemini"])
        s = rpgpaths.load_json(rpgpaths.SETTINGS_PATH)
        self.assertEqual((s["azure_api_key"], s["available_gemini_models"], s["available_eleven_models"]),
                         ("typed-meanwhile", ["gemini-9-tts"], ["eleven_x"]))

    def test_reroll_gives_another_voice_of_the_same_gender(self):
        genders = {v["voice_id"]: v["gender"] for v in self.server.ELEVENLABS_FALLBACK_VOICES}
        old = self.client.get("/api/characters").json()["dex"]["resolved_elevenlabs_voice"]
        for _ in range(5):
            self.client.post("/api/characters/reset_voices", json={"key": "dex"})
            new = self.client.get("/api/characters").json()["dex"]["resolved_elevenlabs_voice"]
            self.assertNotEqual(new, old)
            self.assertEqual(genders[new], "male")
            old = new

    def test_reroll_changes_the_offline_voice_too(self):
        have = {f"kokoro-{n}": {"gender": g, "lang": "en", "family": "kokoro"} for n, g in (("a", "male"), ("b", "male"), ("c", "female"))}
        have |= {"ryan": {"gender": "male", "lang": "en", "family": "piper"}, "thorsten": {"gender": "male", "lang": "de", "family": "piper"}}
        sett = rpgpaths.load_dict(rpgpaths.SETTINGS_PATH) | {"local_voice_family": "kokoro"}
        rpgpaths.save_json(rpgpaths.SETTINGS_PATH, sett)
        with mock.patch.object(self.server.providers, "local_voices", return_value=have), mock.patch.object(self.server, "game_lang", return_value="en"):
            for _ in range(4):
                old = self.server.assign_voice("dex", "male", "local", sett, self.server.load_characters())
                self.client.post("/api/characters/reset_voices", json={"key": "dex"})
                new = self.server.assign_voice("dex", "male", "local", sett, self.server.load_characters())
                self.assertEqual({old, new}, {"kokoro-a", "kokoro-b"})

    def test_every_file_can_be_read_by_the_oldest_python(self):
        """The README promises Python 3.9. Since 3.12 an f-string may hold its own quotes again, older ones stop with a syntax error."""
        import ast, glob, io, tokenize
        if not hasattr(tokenize, "FSTRING_START"):
            self.skipTest("this Python is old enough to find it by itself")
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        files = [f for d in ("", "game", "tests") for f in glob.glob(os.path.join(root, d, "*.py"))]
        self.assertGreater(len(files), 30)
        for path in files:
            with open(path, encoding="utf-8") as f:
                source = f.read()
            ast.parse(source, path, feature_version=(3, 9))
            open_ = []  # the quotes of the f-strings we are in
            for x in tokenize.generate_tokens(io.StringIO(source).readline):
                where = f"{os.path.basename(path)}:{x.start[0]}"
                if x.type in (tokenize.FSTRING_START, tokenize.STRING) and open_:
                    self.assertFalse(any(q in x.string for q in open_), where)
                    self.assertNotIn("\\", x.string, where)
                if x.type == tokenize.FSTRING_START:
                    open_.append(x.string.lstrip("rRbBfFuU"))
                elif x.type == tokenize.FSTRING_END:
                    open_.pop()

    def test_empty_style_field_keeps_the_style(self):
        self.client.post("/api/characters", json={"name": "Ada", "style": "calm"})
        self.client.post("/api/characters", json={"name": "Ada", "gender": "female", "style": ""})
        ada = self.client.get("/api/characters").json()["ada"]
        self.assertEqual((ada["style"], ada["gender"]), ("calm", "female"))

    def test_broken_character_registry_is_kept_as_a_copy(self):
        with open(rpgpaths.CHARACTERS_PATH, "w", encoding="utf-8") as f:
            f.write('{"mira": {"gender": "female"}}}')
        self.server.load_characters()
        copies = [f for f in os.listdir(SAVE) if f.startswith("characters.json.broken-")]
        self.assertTrue(copies)
        with open(os.path.join(SAVE, copies[0]), encoding="utf-8") as f:
            self.assertIn("mira", f.read())

    def test_silent_lines_are_skipped(self):
        sent = []
        with mock.patch.object(self.server, "call_elevenlabs_tts", side_effect=lambda t, *a: sent.append(t) or b"x"):
            self.server.synthesize_segments([("mira", "Mira", "f", "", '"…"'), ("gm", "Narrator", "", "", "Привет.")],
                                            "elevenlabs", {"elevenlabs_api_key": "k"}, self.server.load_characters(), {})
        self.assertEqual(sent, ["Привет."])

    def test_elevenlabs_voices_follow_all_pages(self):
        pages = [{"voices": [{"voice_id": "a"}], "has_more": True, "next_page_token": "t/2"},
                 {"voices": [{"voice_id": "b"}], "has_more": False}]
        urls = []
        with mock.patch("urllib.request.urlopen", side_effect=lambda req, timeout: urls.append(req.full_url) or io.BytesIO(
                json.dumps(pages[len(urls) - 1]).encode())):
            self.assertEqual([v["voice_id"] for v in self.server.fetch_elevenlabs_voices("k")], ["a", "b"])
        self.assertIn("next_page_token=t%2F2", urls[1])

    def test_v3_gets_only_valid_settings(self):
        self.assertEqual(self.server._eleven_settings({"stability": 0.64, "speed": 1.02}, "eleven_v3"), {"stability": 0.5})

    def test_gemini_scene_request_and_wav(self):
        sent = []
        pcm = b"\x01\x00" * 2400

        def fake_urlopen(req, timeout=0):
            sent.append(req)
            body = json.dumps({"candidates": [{"content": {"parts": [{"inlineData": {
                "mimeType": "audio/L16;codec=pcm;rate=24000", "data": base64.b64encode(pcm).decode()}}]}}]})
            r = mock.MagicMock()
            r.__enter__.return_value = r
            r.read.return_value = body.encode()
            r.headers = {}
            return r

        with mock.patch("urllib.request.urlopen", fake_urlopen):
            res = self.client.post("/api/tts_scene", json={"engine": "gemini"})
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.content[:4], b"RIFF")
        self.assertEqual(len(sent), 1)  # narrator + Mira + narrator = one 2-speaker request
        payload = json.loads(sent[0].data)
        self.assertEqual(set(payload["generationConfig"]), {"responseModalities", "speechConfig"})
        self.assertNotIn("speech_metadata", json.dumps(payload))
        self.assertIn("preview-tts", sent[0].full_url)
        chars = self.client.get("/api/characters").json()
        self.assertEqual(chars["mira"]["gender"], "female")

    def test_elevenlabs_scene_request(self):
        sent = []

        def fake_urlopen(req, timeout=0):
            sent.append(req)
            r = mock.MagicMock()
            r.__enter__.return_value = r
            r.read.return_value = b"ID3fake"
            r.headers = {}
            return r

        with mock.patch("urllib.request.urlopen", fake_urlopen):
            res = self.client.post("/api/tts_scene", json={"engine": "elevenlabs"})
        self.assertEqual(res.status_code, 200, res.text)
        self.assertIn("output_format=mp3_44100_128", sent[0].full_url)
        self.assertNotIn("output_format", json.loads(sent[0].data))

    def test_a_scene_is_voiced_once(self):
        made = []

        def voice(segs, engine, sett, chars, catalog, sizes=None):
            made.append(engine)
            chars.setdefault("mira", {})["voice"] = "Aoede"  # a new person gets a voice while the scene is voiced
            self.server.save_json(self.server.CHARACTERS_PATH, chars)
            return b"RIFF" + bytes(len(made)), "audio/wav"

        with mock.patch.object(self.server, "synthesize_segments", voice):
            first = self.client.post("/api/tts_scene", json={"engine": "gemini"})
            again = self.client.post("/api/tts_scene", json={"engine": "gemini"})
            self.assertEqual((made, again.content, again.headers["X-Kept"], again.headers["X-Cues"]),
                             (["gemini"], first.content, "1", first.headers["X-Cues"]))
            self.client.post("/api/tts_scene", json={"engine": "edge"})  # another engine sounds different
            self.client.post("/api/settings", json={"auto_narrate": False})  # changes nothing in the sound
            self.client.post("/api/tts_scene", json={"engine": "gemini"})
            self.assertEqual(made, ["gemini", "edge"])
            for n in range(2, 6):
                rpgpaths.save_json(rpgpaths.LATEST_SCENE_PATH, {"id": str(n), "text": f"Szene {n}."})
                self.client.post("/api/tts_scene", json={"engine": "gemini"})
                time.sleep(0.02)
        names = os.listdir(rpgpaths.VOICED_DIR)
        self.assertEqual((len(made), len(names)), (6, 2 * self.server.VOICED_KEEP))

    def test_only_the_conversations(self):
        heard = []

        def voice(segs, engine, sett, chars, catalog, sizes=None):
            heard.append([s[4] for s in segs])
            return b"RIFF", "audio/wav"

        self.client.post("/api/settings", json={"voice_narrator": None})  # not chosen: only the conversations
        with mock.patch.object(self.server, "synthesize_segments", voice):
            res = self.client.post("/api/tts_scene", json={"engine": "gemini"})
            self.assertEqual(heard, [["", '"Hallo."', ""]])  # the parts keep their places
            rpgpaths.save_json(rpgpaths.LATEST_SCENE_PATH, {"id": "9", "text": "Nur Regen."})
            res = self.client.post("/api/tts_scene", json={"engine": "gemini"})
            self.assertEqual((res.status_code, len(heard)), (204, 1))  # nobody speaks: nothing is paid for
            self.client.post("/api/settings", json={"voice_narrator": True})
            self.assertEqual(self.client.post("/api/tts_scene", json={"engine": "gemini"}).status_code, 200)
            self.assertEqual(heard[-1], ["Nur Regen."])

    def test_line_by_line(self):
        made = []

        class Speaker:  # local_tts.py parts: writes each part when it is done
            def __init__(self, cmd, **kw):
                self.folder, self.stdin, self.done = cmd[-1], self, False

            def write(self, data):
                self.req = json.loads(data)

            def close(self):
                made.append([x["part"] for x in self.req["segments"]])
                for x in self.req["segments"][:1]:  # the first is there, the rest not yet
                    open(os.path.join(self.folder, f"{x['part']}.wav"), "wb").write(b"RIFF" + x["text"].encode())

            def poll(self):
                return 0 if self.done else None

        local = {"kokoro-af_bella": {"gender": "female", "lang": "de", "family": "kokoro"}}
        self.client.post("/api/settings", json={"voice_narrator": None, "voice_lines": True})
        with mock.patch.object(self.server.subprocess, "Popen", Speaker), mock.patch.object(self.server.providers, "venv_ready", return_value=True), \
                mock.patch.object(self.server.providers, "local_voices", return_value=local):
            res = self.client.post("/api/tts_scene", json={"engine": "local"})
            self.assertEqual((res.status_code, res.json()["parts"], made), (200, [1], [[1]]))  # only Mira speaks: the narrator is silent
            name = res.headers["X-Lines"]
            self.assertEqual(self.client.post("/api/tts_scene", json={"engine": "local"}).headers["X-Lines"], name)
            self.assertEqual(len(made), 1)  # asked again while it speaks: nothing is made twice
            line = self.client.get(f"/api/tts_line?name={name}&part=1")
            self.assertEqual((line.status_code, line.content), (200, b'RIFF"Hallo."'))
            self.assertEqual(self.client.get(f"/api/tts_line?name={name}&part=2&wait=0").status_code, 404)  # the narrator: nobody makes it
            os.remove(os.path.join(rpgpaths.VOICED_DIR, name + ".lines", "local", "1.wav"))
            self.assertEqual(self.client.get(f"/api/tts_line?name={name}&part=1&wait=0").status_code, 202)  # still being made
            self.server._lines[name]["local"].done = True
            self.assertEqual(self.client.get(f"/api/tts_line?name={name}&part=1&wait=0").status_code, 404)  # it ended without it
            self.assertEqual(self.client.get("/api/tts_line?name=../x&part=1").status_code, 400)
            self.client.post("/api/settings", json={"voice_lines": False})
            with mock.patch.object(self.server, "synthesize_segments", return_value=(b"RIFF", "audio/wav")):
                self.assertNotIn("X-Lines", self.client.post("/api/tts_scene", json={"engine": "local"}).headers)  # the whole scene as before

    def narrated(self, voice, people="elevenlabs", narrator="edge", **more):
        """Voices the scene with a narrator of its own -> (answer, {part: (status, sound, kind)})."""
        self.addCleanup(rpgpaths.save_json, rpgpaths.SETTINGS_PATH, rpgpaths.load_json(rpgpaths.SETTINGS_PATH))
        self.client.post("/api/settings", json={"voice_narrator": True, "voice_narrator_engine": narrator, "elevenlabs_api_key": "k", "gemini_api_key": "k"} | more)
        with mock.patch.object(self.server, "synthesize_segments", voice), mock.patch.object(self.server.providers, "venv_ready", return_value=True):
            res = self.client.post("/api/tts_scene", json={"engine": people})
            got = {}
            for n in res.json()["parts"] if "X-Lines" in res.headers else []:
                line = self.client.get(f"/api/tts_line?name={res.headers['X-Lines']}&part={n}&wait=5")
                got[n] = (line.status_code, line.content, line.headers.get("content-type", ""))
            for maker in self.server._lines.get(res.headers.get("X-Lines"), {}).values():
                maker.join(5)
        return res, got

    def test_the_narrator_has_an_engine_of_its_own(self):
        asked = []

        def voice(segs, engine, *_):
            asked.append((engine, [s[4] for s in segs]))
            return (engine + ":" + segs[0][4]).encode(), "audio/mpeg" if engine == "edge" else "audio/wav"

        res, got = self.narrated(voice)
        self.assertEqual(sorted(got), [0, 1, 2])
        self.assertEqual([got[n][0] for n in got], [200] * 3)
        self.assertTrue(got[0][1].startswith(b"edge:") and got[2][1].startswith(b"edge:"), got)
        self.assertEqual((got[1][1], got[1][2][:9], got[0][2][:10]), (b'elevenlabs:"Hallo."', "audio/wav", "audio/mpeg"))
        self.assertEqual(sorted(e for e, _t in asked), ["edge", "edge", "elevenlabs"])
        again, _ = self.narrated(voice)
        self.assertEqual((again.headers["X-Lines"], len(asked)), (res.headers["X-Lines"], 3))  # voiced once
        other, _ = self.narrated(voice, narrator="")
        self.assertNotIn("X-Lines", other.headers)  # the same engine for all: one recording as before
        self.assertEqual(asked[-1][0], "elevenlabs")
        self.client.post("/api/settings", json={"voice_narrator": False, "voice_narrator_engine": "edge"})
        with mock.patch.object(self.server, "synthesize_segments", voice):
            self.assertNotIn("X-Lines", self.client.post("/api/tts_scene", json={"engine": "elevenlabs"}).headers)  # silent: needs no engine

    def test_one_engine_fails_the_other_goes_on(self):
        asked, broken = [], [True]

        def voice(segs, engine, *_):
            asked.append(engine)
            if engine == "edge" and broken[0]:
                raise self.server.HTTPException(status_code=502, detail="no network")
            return b"x", "audio/wav"

        _res, got = self.narrated(voice)
        self.assertEqual([got[n][0] for n in (0, 1, 2)], [500, 200, 500])
        self.assertIn(b"no network", got[0][1])
        broken[0] = False
        _res, got = self.narrated(voice)
        self.assertEqual([got[n][0] for n in (0, 1, 2)], [200] * 3)
        self.assertEqual(asked.count("elevenlabs"), 1)  # what was there is not paid for again
        with mock.patch.object(self.server.providers, "venv_ready", return_value=False):
            self.client.post("/api/settings", json={"voice_narrator_engine": "edge", "elevenlabs_api_key": "k"})
            rpgpaths.save_json(rpgpaths.LATEST_SCENE_PATH, {"id": "77", "text": "Regen.\n\n[Mira|f]: \"Hallo.\""})
            res = self.client.post("/api/tts_scene", json={"engine": "elevenlabs"})
            self.assertEqual((res.status_code, "Edge voices are not installed" in res.json()["detail"]), (400, True))

    def test_gemini_speaks_for_two_in_one_request(self):
        rate, asked = 8000, []
        loud = lambda sec: struct.pack("<h", 8000) * int(rate * sec)

        def voice(segs, engine, *_):
            asked.append((engine, len(segs)))
            if engine == "edge":
                return b"mp3", "audio/mpeg"
            pcm = loud(1) + bytes(2 * int(rate * 0.4)) + loud(1)
            return self.server.wav_header(sample_rate=rate, data_size=len(pcm)) + pcm, "audio/wav"

        rpgpaths.save_json(rpgpaths.LATEST_SCENE_PATH, {"id": "78", "text": "Regen.\n\n[Mira|f]: \"Hallo du da.\"\n\n[Dex|m]: \"Hallo auch du.\""})
        _res, got = self.narrated(voice, people="gemini")
        self.assertEqual(sorted(asked), [("edge", 1), ("gemini", 2)])
        long = [len(self.server.providers.wav_to_pcm(got[n][1])[0]) / 2 / rate for n in (1, 2)]
        self.assertTrue(all(1.0 < x < 1.4 for x in long) and abs(sum(long) - 2.4) < 0.01, long)  # cut in the pause

    def test_cues_move_into_the_pauses(self):
        import math
        rate = 8000
        tone = lambda sec: b"".join(struct.pack("<h", int(8000 * math.sin(i / 3))) for i in range(int(rate * sec)))
        pcm = tone(1.0) + bytes(2 * int(rate * 0.4)) + tone(2.0) + bytes(2 * int(rate * 0.3)) + tone(1.0)  # 4.7 s, pauses at 1.0-1.4 and 3.4-3.7
        wav = self.server.wav_header(sample_rate=rate, data_size=len(pcm)) + pcm
        at = self.server.quiet_cues(wav, [0, 0.15, 0.15, 0.6, 0.6])  # guessed from the text: far off; silent parts keep their twins
        self.assertEqual((at[0], at[1], at[2], at[3], at[4]), (0, at[1], at[1], at[3], at[3]))
        self.assertTrue(1.0 / 4.7 < at[1] < 1.4 / 4.7 and 3.4 / 4.7 < at[3] < 3.7 / 4.7, at)
        self.assertEqual(self.server.quiet_cues(b"ID3mp3", [0, 0.5]), [0, 0.5])  # no WAV: as it was

    def test_provider_error_is_readable(self):
        import urllib.error

        def boom(req, timeout=0):
            raise urllib.error.HTTPError(req.full_url, 429, "Too Many", {}, io.BytesIO(b'{"error":"quota"}'))

        with mock.patch("urllib.request.urlopen", boom):
            res = self.client.post("/api/tts_scene", json={"engine": "gemini"})
        self.assertEqual(res.status_code, 502)
        self.assertIn("429", res.json()["detail"])




def tearDownModule():
    shutil.rmtree(SAVE, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()


def red_state(lang="de"):
    """Fresh copy of the Neon Ash template (map, no character yet) in a game language."""
    return world.start_state(world.builtin(lang), lang) | {"world": "neon_ash"}


def full_state():
    """A long game: many things, quests and people, the whole map, an injury."""
    st = lite_state()
    st["player"].update(xp=9, hp=7, conditions=["digital markiert", "Rippe geprellt"], inventory=st["player"]["inventory"] + [
        {"name": f"Fund {i} aus Sektor {i}", "type": ("gear", "weapon", "consumable")[i % 3], "qty": 1 + i % 2, "value": 40 * i,
         "effect": "ein altes Gerät mit einer langen Geschichte, die niemand mehr ganz erzählen kann"} for i in range(13)])
    st["quests"] = [{"title": f"Auftrag {i}: Daten für den Hehler", "status": "done" if i % 3 else "active",
                     "notes": "Den Kontakt finden, den Preis drücken und vor Sonnenaufgang zurück in der Bar sein"} for i in range(17)]
    st["contacts"] = {f"Person {i}": "Hehler in Sektor 3, will den Chip zurück und zahlt gut dafür" for i in range(10)}
    st["factions"] = {"Kurogane_Corp": -2, "Rostkrallen": 1, "Polizei": 0}
    for n in st["map"]["nodes"]:
        n["discovered"] = True
    return st


def lite_state(lang="de"):
    """Template + a created Neon Ash Lite netrunner (BODY 1, REF 1, TECH 2, MIND 0, PRES 0)."""
    st = red_state(lang)
    st["character_created"] = True
    st["paused"] = False
    st["ruleset"] = "neon_ash_lite"
    st["player"].update({
        "name": "Vex", "handle": "Glitch", "role": "Hacker", "gender": "female",
        "stats": {"BODY": 1, "REF": 1, "TECH": 2, "MIND": 0, "PRES": 0},
        "skills": {"Hacking": 2, "Tech": 1, "Perception": 1, "Stealth": 1, "Shooting": 1},
        "hp": 12, "max_hp": 12, "armor": 1, "credits": 500, "xp": 0,
        "inventory": [
            {"name": "Cyberdeck", "type": "tool", "bonus": {"Hacking": 1}, "value": 500},
            {"name": "Light pistol", "type": "weapon", "damage": "1d6", "skill": "Shooting", "value": 50},
            {"name": "Stimpack", "type": "consumable", "heal": "1d6", "qty": 2, "value": 60},
            {"name": "Vest", "type": "armor", "armor": 1, "value": 100}],
        "equipped": {"weapon": "Light pistol", "armor": "Vest"}, "points": 0,
        "cyberware": [{"name": "Neural link", "effect": "deck port"}]})
    return st


class LiteRulesTests(unittest.TestCase):
    def setUp(self):
        import engine
        self.engine = engine
        rpgpaths.save_json(rpgpaths.STATE_PATH, lite_state())

    def run_engine(self, *args):
        out = io.StringIO()
        with mock.patch("sys.stdout", out):
            self.engine.main(list(args))
        return out.getvalue()

    def p(self):
        return rpgpaths.load_json(rpgpaths.STATE_PATH)["player"]

    def test_check_is_2d6_plus_attribute_skill_and_gear(self):
        with mock.patch("random.randint", side_effect=[4, 3]):  # 7 + TECH 2 + Hacking 2 + deck 1 = 12
            out = self.run_engine("check", "Hacken", "13")  # German name works
        self.assertIn("→ 12", out)
        self.assertIn("gear +1 (Cyberdeck)", out)
        self.assertIn("FAILURE vs DV 13", out)
        with mock.patch("random.randint", side_effect=[6, 6]):
            self.assertIn("CRITICAL SUCCESS", self.run_engine("check", "MIND", "18"))
        with mock.patch("random.randint", side_effect=[1, 1]):
            self.assertIn("CRITICAL FAILURE", self.run_engine("check", "Shooting", "10"))
        with mock.patch("random.randint", side_effect=[5, 5]):  # 10 + REF 1 + 1 = 12 >= 12
            self.assertIn("SUCCESS vs DV 12", self.run_engine("check", "schießen", "12"))
        self.assertIn("Unknown skill", self.run_engine("check", "Icebreaking"))

    def test_badly_hurt_and_down(self):
        with mock.patch("random.randint", side_effect=[6, 3]):  # 9 - armor 1 = 8 -> HP 4 of 12
            self.assertIn("Badly hurt", self.run_engine("damage", "2d6"))
        self.assertEqual(self.p()["hp"], 4)
        with mock.patch("random.randint", side_effect=[3, 3]):
            self.assertIn("badly hurt -1", self.run_engine("check", "Hacking"))
        with mock.patch("random.randint", side_effect=[6, 6]):
            self.assertIn("DOWN", self.run_engine("damage", "2d6", "--ap"))
        self.assertEqual(self.p()["hp"], 0)
        self.assertEqual(self.p()["conditions"], ["außer Gefecht (0 TP)"])
        self.assertIn("DOWN", self.run_engine("check", "Hacking"))
        with mock.patch("random.randint", return_value=4):
            self.run_engine("item", "use", "Stimpack")
        self.assertEqual((self.p()["hp"], self.p()["conditions"]), (4, []))
        self.assertEqual(self.p()["inventory"][2]["qty"], 1)

    def test_attack_uses_equipped_weapon(self):
        with mock.patch("random.randint", side_effect=[5, 5, 4]):  # 10+1+1 = 12 vs 12 -> hit, 1d6 = 4
            out = self.run_engine("attack", "12")
        self.assertIn("HIT with Light pistol: damage 1d6 [4] = 4", out)
        with mock.patch("random.randint", side_effect=[6, 6, 2, 5]):
            self.assertIn("critical", self.run_engine("attack"))
        self.assertIn("No weapon", self.run_engine("attack", "Railgun"))

    def test_money_and_items_cannot_go_wrong(self):
        self.assertIn("NOT ENOUGH MONEY", self.run_engine("credits", "-600"))
        self.assertIn("= 450", self.run_engine("credits", "-50"))
        self.run_engine("item", "use", "Stimpack")
        self.run_engine("item", "use", "Stimpack")
        self.assertIn("not in the inventory", self.run_engine("item", "use", "Stimpack"))
        self.assertIn("not used up", self.run_engine("item", "use", "Cyberdeck"))
        self.run_engine("item", "add", "Katana", "--damage", "2d6", "--skill", "Melee")
        self.assertIn("EQUIPPED", self.run_engine("equip", "Katana"))
        self.run_engine("item", "add", "Kevlar", "--armor", "3")
        self.run_engine("equip", "Kevlar")
        p = self.p()
        self.assertEqual((p["equipped"], p["armor"]), ({"weapon": "Katana", "armor": "Kevlar"}, 3))
        self.assertEqual(p["inventory"][-2]["skill"], "Melee")
        self.run_engine("item", "remove", "Kevlar")
        self.assertEqual((self.p()["armor"], self.p()["equipped"]["armor"]), (0, None))
        self.run_engine("item", "add", "Ramen", "2", "--heal", "1")
        self.run_engine("item", "add", "Ramen")
        self.assertEqual(self.p()["inventory"][-1]["qty"], 3)

    def test_a_stimpack_of_the_story_heals(self):
        rpgpaths.save_json(world.GOODS_PATH, {"goods": [{"kind": "medicine", "tier": 2, "name": "Heil-Paste"}]})  # made list without it
        self.addCleanup(os.remove, world.GOODS_PATH)
        for _ in range(3):
            self.run_engine("item", "use", "Stimpack")
        self.run_engine("item", "add", "Stimpack")  # only a role starts with it
        it = self.p()["inventory"][-1]
        self.assertEqual((it["type"], it["heal"], it["qty"]), ("consumable", "1d6", 1))
        self.assertIn("USED Stimpack", self.run_engine("item", "use", "Stimpack"))
        st = rpgpaths.load_json(rpgpaths.STATE_PATH)  # a save from before: the story gave it as plain gear
        st["player"]["inventory"] += [{"name": "Stimpack", "type": "gear"}, {"name": "Ein Brief", "type": "gear"}]
        rpgpaths.save_json(rpgpaths.STATE_PATH, st)
        st, fixes = savecheck.check()
        self.assertEqual([(x["name"], x["type"]) for x in st["player"]["inventory"][-2:]], [("Stimpack", "consumable"), ("Ein Brief", "gear")])
        self.assertIn("Stimpack: gear → consumable", " ".join(fixes))
        self.assertEqual(self.p()["inventory"][-2]["type"], "consumable")  # written back

    def test_quests_contacts_xp_upgrade_status(self):
        self.run_engine("quest", "add", "Find Mira", "Dataflow bar")
        self.assertIn("2 XP (booked already)", self.run_engine("quest", "done", "find mira"))
        self.assertNotIn("XP", self.run_engine("quest", "done", "find mira"))  # told twice, paid once
        self.run_engine("contact", "Mira", "bartender, owes you")
        self.assertIn("costs 3 XP", self.run_engine("upgrade", "Hacking"))
        self.run_engine("xp", "1")
        self.assertIn("2 → 3", self.run_engine("upgrade", "hacken"))
        self.assertEqual((self.p()["skills"]["Hacking"], self.p()["xp"]), (3, 0))
        st = rpgpaths.load_json(rpgpaths.STATE_PATH)
        st["pending_events"] = ["A drone circles."]
        rpgpaths.save_json(rpgpaths.STATE_PATH, st)
        out = self.run_engine("status")
        self.assertIn("Mira: bartender, owes you", out)
        self.assertIn("WAITING EVENTS", out)
        self.assertEqual(rpgpaths.load_json(rpgpaths.STATE_PATH)["pending_events"], [])
        self.assertNotIn("WAITING", self.run_engine("status"))

    def test_sloppy_model_input(self):
        with mock.patch("random.randint", side_effect=[1, 2]):  # "DV13" must stay DV 13, not 0
            self.assertIn("FAILURE vs DV 13", self.run_engine("check", "Hacking", "DV13"))
        self.assertIn("= 700", self.run_engine("credits", "+200Cr"))
        self.run_engine("item", "add", "Stim")  # a new item, not one more Stimpack
        self.assertEqual(self.p()["inventory"][2]["qty"], 2)
        self.run_engine("quest", "add", "Find the data courier")
        self.assertIn("QUEST DONE", self.run_engine("quest", "done", "courier"))

    def test_turn_clears_shown_events(self):
        st = rpgpaths.load_json(rpgpaths.STATE_PATH)
        st["pending_events"] = ["Drone overhead."]
        rpgpaths.save_json(rpgpaths.STATE_PATH, st)
        r = subprocess.run([sys.executable, os.path.join(ROOT, "turn.py")], input="[Narrator]: Rain.\n",
                           capture_output=True, text=True, env=dict(os.environ))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Drone overhead.", texts(page()["chat"][-1]))  # shown with this scene
        self.assertEqual(rpgpaths.load_json(rpgpaths.STATE_PATH)["pending_events"], [])

    def test_luck(self):
        """A switch before the dice fall: three dice, the best two count. It costs a point only when it was used."""
        luck = lambda: rpgpaths.load_json(rpgpaths.STATE_PATH)["player"]["luck"]["cur"]  # noqa: E731
        usual = self.engine.chance(lite_state()["player"], "Hacking", 15)[1]
        self.assertIn("ON", self.run_engine("luck"))
        self.assertIn("OFF", self.run_engine("luck"))
        self.assertEqual(luck(), 3)
        self.run_engine("luck")
        self.assertGreater(self.engine.chance(rpgpaths.load_json(rpgpaths.STATE_PATH)["player"], "Hacking", 15)[1], usual)
        with mock.patch("random.randint", side_effect=[1, 5, 4]):
            self.assertIn("2d6 [4, 5] with luck → 14", self.run_engine("check", "Hacking", "13"))
        self.assertEqual(luck(), 2)
        self.assertIn("2d6 [", self.run_engine("check", "Hacking", "13"))  # only the one roll
        self.assertEqual(luck(), 2)
        self.run_engine("quest", "add", "Der Chip", "Bring ihn zurück")
        self.run_engine("quest", "done", "Der Chip")
        self.run_engine("quest", "done", "Der Chip")
        self.assertEqual(luck(), 3)  # a finished job brings one back, once
        for _ in range(3):
            self.run_engine("luck")
            self.run_engine("check", "Hacking", "13")
        self.assertIn("No luck left", self.run_engine("luck"))
        self.change_hp(4)
        self.assertIn("RESTED: HP 10/12, luck 3", self.run_engine("rest"))

    def change_hp(self, hp):
        st = rpgpaths.load_json(rpgpaths.STATE_PATH)
        st["player"]["hp"] = hp
        rpgpaths.save_json(rpgpaths.STATE_PATH, st)

    def test_at_moves_the_circle_lifts_the_fog_and_costs_time(self):
        st = lambda: rpgpaths.load_json(rpgpaths.STATE_PATH)  # noqa: E731
        node = lambda i: next(n for n in st()["map"]["nodes"] if n["id"] == i)  # noqa: E731
        for name in ("Bar „Datenfluss“", "datenfluss", "Bar 'Datenfluss' – Sektor 3", "Bar Datenfluss, Hinterzimmer", "Bar"):
            self.run_engine("at", "Safehouse")
            tick = st()["world_tick"]
            self.assertIn("NOW AT: Bar 'Datenfluss'", self.run_engine("at", name))
            self.assertEqual((st()["location"]["node"], st()["world_tick"]), ("datenfluss", tick + 2))
            self.assertEqual(self.run_engine("at", name), "")  # still there: no time, nothing to tell
        self.assertTrue(node("datenfluss")["visited"])
        self.assertFalse(node("markt")["discovered"])
        self.run_engine("at", "Gasse hinter der Bar")  # near the bar: only the name changes
        self.assertEqual((st()["location"]["name"], st()["location"]["node"]), ("Gasse hinter der Bar", "datenfluss"))
        self.run_engine("at", "Schwarzmarkt")  # the story found it
        self.assertEqual((st()["location"]["node"], node("markt")["discovered"]), ("markt", True))
        before = st()
        for junk in ("", " ", "<where the player is at the end of this scene>", "."):
            self.run_engine("at", junk)
        self.assertEqual(st(), before)
        self.run_engine("at", "Safehouse")
        self.assertEqual(st()["location"]["node"], "safehouse")
        self.assertIn("Discovered", self.run_engine("discover", "Hinterhofklinik"))
        self.assertEqual(st()["location"]["node"], "safehouse")

    def test_init_from_template_never_overwrites(self):
        rpgpaths.save_json(rpgpaths.STATE_PATH, {"mine": True})
        world.start_save()
        self.assertEqual(rpgpaths.load_json(rpgpaths.STATE_PATH), {"mine": True})


class MapTests(unittest.TestCase):
    def setUp(self):
        import mapview
        self.mapview = mapview
        self.st = red_state()

    def test_svg_hides_undiscovered_places(self):
        svg = self.mapview.svg(self.st)
        self.assertIn("Safehouse", svg)
        self.assertNotIn("Kurogane", svg)
        self.assertIn("Entdeckt: 4/12", svg)
        import xml.dom.minidom
        xml.dom.minidom.parseString(svg)  # well-formed

    def test_places_with_the_same_short_name_keep_their_sector(self):
        for n in self.st["map"]["nodes"]:
            if n["id"] == "datenfluss":
                n["name"] = "Kiosk 24/7 – Sektor 9"
        import engine
        self.assertLessEqual({"Kiosk 24/7 – Sektor 1", "Kiosk 24/7 – Sektor 9"}, set(engine.places(self.st)[0]))
        self.assertEqual(engine.find_node(self.st, "Kiosk 24/7 – Sektor 9")["id"], "datenfluss")
        self.assertIsNone(engine.find_node(self.st, "Kiosk 24/7"))  # which one? then it is only a name

    def test_status_line_skill_totals_and_buttons(self):
        st = lite_state()
        st["player"].update(xp=2, conditions=["digital markiert"])
        ui = page(st)
        self.assertEqual([b["value"] for b in each(ui["status"], "badge")], ["HP 12/12", "Glück 3/3", "500 Cr", "XP 2", "Rüst 1"])
        self.assertIn("Zustände: digital markiert", texts(ui["status"]))
        sheet = ui["tabs"]["character"]
        self.assertIn(["Hacken 2", "+5", ""], next(each(sheet, "table"))["rows"])  # TECH 2 + 2 + Cyberdeck 1
        self.assertIn({"head": ["Körper", "+1", ""]}, next(each(sheet, "table"))["rows"])
        self.assertEqual(commands(sheet)["Schießen → 2 (2 XP)"], ["upgrade", "Shooting"])
        self.assertNotIn("Hacken → 3", texts(sheet))  # costs 3
        self.assertEqual(commands(ui["tabs"]["inventory"])["Nutzen: Stimpack"], ["act", "--use", "Stimpack"])
        self.assertIn("/map.svg?v=", next(each(ui["tabs"]["map"], "image"))["url"])


class ProviderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import server
        import providers
        cls.server, cls.providers = server, providers
        cls.client = Client()

    def setUp(self):
        shutil.rmtree(rpgpaths.VOICED_DIR, ignore_errors=True)
        rpgpaths.save_json(rpgpaths.STATE_PATH, red_state())
        rpgpaths.save_json(rpgpaths.LATEST_SCENE_PATH, {"id": "2", "text": '[Erzähler]: Regen.\n[Mira|w]: "Hallo."'})
        self.client.post("/api/settings", json={"audio_enabled": True, "azure_api_key": "az", "azure_region": "westeurope",
                                                "voice_narrator": True})

    def test_map_svg_endpoint(self):
        r = self.client.get("/map.svg")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers["content-type"].split(";")[0], "image/svg+xml")

    def test_azure_ssml_and_gendered_voices(self):
        sent = []
        def fake(req, timeout=0):
            sent.append(req)
            buf = io.BytesIO()
            import wave
            with wave.open(buf, "wb") as w:
                w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000); w.writeframes(b"\x01\x00" * 100)
            return mock.MagicMock(__enter__=lambda s: mock.MagicMock(read=lambda: buf.getvalue()), __exit__=lambda *a: False)
        with mock.patch("urllib.request.urlopen", fake):
            r = self.client.post("/api/tts_scene", json={"engine": "azure"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.content[:4], b"RIFF")
        self.assertEqual(sent[0].full_url, "https://westeurope.tts.speech.microsoft.com/cognitiveservices/v1")
        self.assertEqual(sent[0].headers["Ocp-apim-subscription-key"], "az")
        self.assertEqual(len(sent), 1)  # whole scene in one SSML request
        voice = sent[0].data.decode().split('voice name="')[2].split('"')[0]  # 2nd voice = Mira
        self.assertEqual(self.providers.neural_voices("azure")[voice], "female")

    def test_local_and_edge_without_install_give_hint(self):
        with mock.patch.object(self.providers, "VENV_DIR", "/nonexistent"):
            for engine in ("local", "edge"):
                r = self.client.post("/api/tts_scene", json={"engine": engine})
                self.assertEqual(r.status_code, 400, r.text)
                self.assertIn("free voices", r.json()["detail"])

    def test_bad_image_ids_rejected(self):
        self.assertEqual(self.client.get("/img/../../etc").status_code, 404)
        self.assertEqual(self.client.get("/img/0123456789abcdef").status_code, 404)

    def test_pollinations_retries_after_rate_limit(self):
        err = self.providers.ProviderError(402, "Pollinations: HTTP 402 Free limit reached. Retry after 3s")
        with mock.patch.object(self.providers, "_http", side_effect=[err, b"img"]) as h, \
                mock.patch("time.sleep") as sl:
            self.assertEqual(self.providers.gen_pollinations("x", {}), b"img")
        self.assertEqual(h.call_count, 2)
        sl.assert_called_once_with(5)


class SaveGuardTests(unittest.TestCase):
    def setUp(self):
        import savecheck
        self.sc = savecheck
        shutil.rmtree(savecheck.BACKUP_DIR, ignore_errors=True)
        rpgpaths.save_json(rpgpaths.STATE_PATH, red_state())

    def test_values_repaired_and_backed_up(self):
        st = lite_state()
        st["player"].update(hp=99, credits="1.200 Cr")
        st["player"]["stats"]["REF"] = "2 (verbessert)"
        st["paused"] = "false"
        rpgpaths.save_json(rpgpaths.STATE_PATH, st)
        fixed, msgs = self.sc.check()
        self.assertEqual((fixed["player"]["hp"], fixed["player"]["credits"]), (12, 1200))
        self.assertEqual(fixed["player"]["stats"]["REF"], 2)
        self.assertIs(fixed["paused"], False)
        self.assertTrue(msgs)
        self.assertEqual(rpgpaths.load_json(rpgpaths.STATE_PATH)["player"]["hp"], 12)
        self.assertEqual(len(self.sc._backups()), 1)
        self.sc.check()  # unchanged -> no extra backup
        self.assertEqual(len(self.sc._backups()), 1)

    def test_broken_file_restored_from_backup(self):
        rpgpaths.save_json(rpgpaths.STATE_PATH, lite_state())
        self.sc.check()
        with open(rpgpaths.STATE_PATH, "w") as f:
            f.write('{"player": {"hp": 3')
        st, msgs = self.sc.check()
        self.assertEqual(st["player"]["hp"], 12)
        self.assertIn("wiederhergestellt", msgs[0])  # German save

    def test_an_odd_save_costs_one_tab_and_never_the_game(self):
        with mock.patch.object(hud, "tab_quests", side_effect=KeyError("boom")):
            ui = page(lite_state())
        self.assertIn("KeyError", texts(ui["tabs"]["quests"]))
        self.assertIn("Vex", texts(ui["status"]))
        self.assertIn("Stimpack", texts(ui["tabs"]["inventory"]))


class VisualNovelTests(unittest.TestCase):
    NARR = ('[Erzähler]: Regen trommelt.\n[Mira|w|kühl]: "Du bist spät."\n[Name]: "Stau."\n'
            '[Dex|m]: "Ruhe."\n[Erzähler]: Stille.')

    def setUp(self):
        rpgpaths.save_json(rpgpaths.STATE_PATH, red_state())
        for f in (hud.VISUALS_PATH, rpgpaths.SETTINGS_PATH):
            if os.path.exists(f):
                os.remove(f)

    def test_vn_cards_name_the_speaker(self):
        blocks = hud.vn_blocks(self.NARR)
        self.assertEqual([b["type"] for b in blocks], ["text", "quote", "quote", "quote", "text"])
        self.assertEqual(blocks[1]["source"], "Mira")
        blocks = hud.vn_blocks(self.NARR + '\n[Mira]: "Noch was."', {"char:mira": "http://x/1", "loc:x": "http://x/2"})
        self.assertEqual([b["type"] for b in blocks], ["text", "avatar", "quote", "quote", "quote", "text", "quote"])  # once per scene

    def test_portraits_follow_look_and_gender(self):
        st = red_state()
        st["player"] = dict(st["player"], name="Vex", look="tall, red hair", gender="female")
        hud.remember_looks(["Mira=woman, silver undercut", "Mira=something else", "x", "=y"], "", st)
        by = {i["key"]: i["prompt"] for i in hud.speakers('[Narrator]: A.\n[Mira|f|ruhig]: "B."\n[Dex|m]: "C."\n[Vex|m]: "D."\n[Mira]: "E."', st)}
        self.assertEqual(by, {"char:mira": "a woman, feminine face, female, woman, silver undercut",
                              "char:dex": "a man, masculine face, male",
                              "char:vex": "a woman, feminine face, female, tall, red hair"})  # the form counts, not the tag

    def test_the_first_description_of_a_place_stays(self):
        st = red_state()
        hud.remember_looks([], "rusty safehouse, bunk bed", st)
        hud.remember_looks([], "something else", st)
        self.assertEqual(hud.location_item(st), {"kind": "location", "key": "loc:safehouse", "prompt": "rusty safehouse, bunk bed"})
        st["location"]["name"] = "Dach"  # a spot near it has no picture of its own
        self.assertEqual(hud.location_item(st)["key"], "loc:safehouse")

class ImageLibraryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import providers
        cls.providers = providers
        cls.client = Client()

    def test_subject_painted_once_and_reused(self):
        import server
        shutil.rmtree(self.providers.IMAGE_DIR, ignore_errors=True)
        self.client.post("/api/settings", json={"images_enabled": True, "image_engine": "pollinations"})
        png = b"\x89PNG\r\n\x1a\n" + b"0" * 20
        calls = []
        gen = lambda p, s, w, h: calls.append((p, w, h)) or png  # noqa: E731
        me = lambda look: [{"kind": "portrait", "key": "char:mira", "prompt": look}]  # noqa: E731
        url = lambda: "/img/" + self.providers.address(self.providers.image_id("portrait", "char:mira"))  # noqa: E731
        with mock.patch.dict(self.providers.GENERATORS, {"pollinations": gen}):
            self.assertEqual(server._paint(me("woman")), ({}, True))  # not painted yet: the page leaves it out
            self.assertEqual(self.client.get(url()).content, png)
            u1 = server._paint(me("a woman described differently"))
            self.assertEqual(u1, ({"char:mira": url()}, False))
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][1:], (512, 512))
        self.assertIn("portrait", calls[0][0])
        # new game: same subject, new picture -> new URL, so the browser's cache can't show the old one
        shutil.rmtree(self.providers.IMAGE_DIR, ignore_errors=True)
        with mock.patch("time.strftime", return_value="2099-01-01T00:00:00"), mock.patch.object(self.providers, "enqueue"):
            server._paint(me("woman"))
            self.assertNotEqual(u1[0]["char:mira"], url())

    def test_a_place_is_painted_before_waiting_portraits(self):
        p = self.providers
        shutil.rmtree(p.IMAGE_DIR, ignore_errors=True)
        with mock.patch.multiple(p, _queue=[], _queued=set(), _worker=object()):
            for iid, first in (("face1", False), ("face2", False), ("bar", True)):
                p.enqueue(iid, first)
            self.assertEqual(p._queue, ["face1", "bar", "face2"])  # face1 is on the easel already

    def test_switch_off(self):
        import server
        self.client.post("/api/settings", json={"images_enabled": False})
        self.assertEqual(server._paint([{"kind": "portrait", "key": "x", "prompt": "y"}]), ({}, False))


class CheapTtsTests(unittest.TestCase):
    def test_gemini_groups_max_two_speakers(self):
        import server
        items = [("Narrator", "Kore", "", "a"), ("Mira", "Zephyr", "", "b"), ("Narrator", "Kore", "", "c"),
                 ("Dex", "Charon", "", "d"), ("Narrator", "Kore", "", "e")]
        groups = server.gemini_groups(items)
        self.assertEqual([[g[0] for g in grp] for grp in groups], [["Narrator", "Mira", "Narrator"], ["Dex", "Narrator"]])

    def test_gemini_multi_speaker_payload(self):
        import server
        sent = []
        pcm = base64.b64encode(b"\x00\x01" * 10).decode()
        def fake(req, timeout=60):
            sent.append(json.loads(req.data))
            return json.dumps({"candidates": [{"content": {"parts": [{"inlineData": {
                "mimeType": "audio/L16;codec=pcm;rate=24000", "data": pcm}}]}}]}).encode(), "application/json"
        with mock.patch.object(server, "_http_json", fake):
            server.call_gemini_multi([("Narrator", "Kore", "", "a"), ("Mira", "Zephyr", "kühl", "b")], "k")
        cfg = sent[0]["generationConfig"]["speechConfig"]["multiSpeakerVoiceConfig"]["speakerVoiceConfigs"]
        self.assertEqual([c["speaker"] for c in cfg], ["Narrator", "Mira"])
        self.assertIn("Mira: (kühl) b", sent[0]["contents"][0]["parts"][0]["text"])

    def test_azure_scene_is_one_request(self):
        import providers
        import wave
        sent = []
        def fake(req, label, timeout=120):
            sent.append(req.data.decode())
            buf = io.BytesIO()
            with wave.open(buf, "wb") as w:
                w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000); w.writeframes(b"\x00\x00" * 10)
            return buf.getvalue()
        with mock.patch.object(providers, "_http", fake):
            providers.azure_tts_scene([("a", "de-DE-ConradNeural", 1.0, ""), ("b", "de-DE-KatjaNeural", 1.03, "wütend")], "k", "r")
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0].count("<voice "), 2)
        self.assertIn('style="angry"', sent[0])


class ImageRetryTests(unittest.TestCase):
    def test_busy_provider_is_retried_by_worker(self):
        import providers
        shutil.rmtree(providers.IMAGE_DIR, ignore_errors=True)
        sett = {"images_enabled": True, "image_engine": "pollinations"}
        png = b"\x89PNG\r\n\x1a\n" + b"1" * 20
        busy = providers.ProviderError(503, "busy")
        gen = mock.Mock(side_effect=[busy, png])
        with mock.patch.dict(providers.GENERATORS, {"pollinations": gen}), \
                mock.patch.object(providers, "RETRY_PAUSE", 0), \
                mock.patch.object(providers, "_settings_loader", lambda: sett):
            iid = providers.register("location", "loc:test", "alley", sett)
            providers.enqueue(iid)
            got = providers.wait_for(iid, timeout=10)
        self.assertIsNotNone(got)
        self.assertEqual(gen.call_count, 2)


class ReviewRegressionTests(unittest.TestCase):
    """One test per finding of the 2026-12-14 code review."""

    def setUp(self):
        rpgpaths.save_json(rpgpaths.STATE_PATH, red_state())

    def test_local_tts_mixed_sample_rates(self):
        import local_tts
        import wave
        audio = lambda rate: mock.Mock(sample_rate=rate, samples=[0.1] * rate)  # 1 s each
        engines = {"thorsten-medium": mock.Mock(generate=mock.Mock(return_value=audio(22050))),
                   "kerstin-low": mock.Mock(generate=mock.Mock(return_value=audio(16000)))}
        with mock.patch.object(local_tts, "installed", return_value={k: {} for k in engines}), \
                mock.patch.object(local_tts, "engine", side_effect=lambda v: engines[v]):
            wav = local_tts.synth({"segments": [{"text": "a", "voice": "thorsten-medium"},
                                                {"text": "b", "voice": "kerstin-low"}], "pause_ms": 0})
        with wave.open(io.BytesIO(wav)) as w:
            self.assertEqual(w.getframerate(), 22050)
            self.assertAlmostEqual(w.getnframes() / 22050, 2.0, delta=0.05)  # both still 1 s long

    def test_local_tts_parts_one_by_one(self):
        import local_tts
        import math
        import wave
        folder = tempfile.mkdtemp()
        with self.subTest("a new rate keeps the tone"):
            tone = lambda rate, n: [math.sin(2 * math.pi * 5000 * i / rate) for i in range(n)]
            made = local_tts.resample(tone(24000, 6000), 24000 / 22050)
            self.assertEqual(len(made), 5512)
            self.assertLess(max(abs(a - b) for a, b in zip(made[100:-100], tone(22050, 5512)[100:-100])), 0.01)  # straight lines: 0.2
        kokoro = mock.Mock(generate=mock.Mock(return_value=mock.Mock(sample_rate=24000, samples=[0.1] * 2400)))
        with mock.patch.object(local_tts, "installed", return_value={"kokoro-bm_george": {}}), \
                mock.patch.object(local_tts, "engine", return_value=kokoro):
            local_tts.parts({"segments": [{"text": "a", "voice": "kokoro-bm_george", "part": 1},
                                          {"text": "b", "voice": "kokoro-bm_george", "part": 3}]}, folder)
        self.assertEqual(sorted(os.listdir(folder)), ["1.wav", "3.wav", "done"])
        self.assertEqual(kokoro.generate.call_args.kwargs["sid"], 9)  # George's place in the model
        with wave.open(os.path.join(folder, "1.wav")) as w:
            self.assertEqual((w.getframerate(), w.getnframes()), (24000, 2400))  # Kokoro's sound as it is
        with mock.patch.object(local_tts, "engine", return_value=kokoro):
            local_tts.speak({"text": '"It\'s late," he said. “Go!”', "voice": "kokoro-af"}, {"kokoro-af": {}}, 24000)
        self.assertEqual(kokoro.generate.call_args.args[0], "It's late, he said. Go!")  # a closing mark becomes a loud noise
        self.assertEqual(local_tts.VOICES["kokoro_hd-bm_lewis"]["kokoro"], 27)  # places as in the model's speaker_names
        with mock.patch.object(local_tts, "installed", return_value={}), self.assertRaises(SystemExit):
            local_tts.parts({"segments": []}, folder)
        self.assertIn("No offline voices", open(os.path.join(folder, "error")).read())

    def test_savecheck_keeps_structured_values(self):
        import savecheck
        st = red_state()
        st["player"]["stats"]["REF"] = {"cur": 6, "max": 8}
        st["player"]["hp"] = {"cur": 30, "max": 40}
        savecheck.repair(st)
        self.assertEqual(st["player"]["stats"]["REF"], {"cur": 6, "max": 8})
        self.assertEqual(st["player"]["hp"], {"cur": 30, "max": 40})

    def test_parallel_save_json(self):
        import threading
        path = os.path.join(SAVE, "parallel.json")
        errors = []
        def w(i):
            try:
                for _ in range(20):
                    rpgpaths.save_json(path, {"i": i})
            except Exception as e:
                errors.append(e)
        ts = [threading.Thread(target=w, args=(i,)) for i in range(4)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(errors, [])
        self.assertIn(rpgpaths.load_json(path)["i"], range(4))
        self.assertFalse([f for f in os.listdir(SAVE) if f.startswith("parallel.json.") and f.endswith(".tmp")])

    def test_webui_poll_keeps_settings_form_and_queues_narration(self):
        import server
        html = server.get_index().body.decode() if hasattr(server.get_index(), "body") else server.get_index()
        poll = html.split("async function checkNewScene")[1].split("async function watchScenes")[0]
        self.assertNotIn("loadData()", poll)
        self.assertNotIn("setInterval(checkNewScene", html)  # timers sleep in background tabs: the server answers instead
        self.assertIn("loadStatus()", poll)
        self.assertIn("narratePending = true", poll)
        self.assertIn("lastSceneId = ''", poll)

    def test_http_timeout_is_readable(self):
        import server
        with mock.patch("urllib.request.urlopen", side_effect=TimeoutError("read timed out")):
            with self.assertRaises(server.HTTPException) as cm:
                server._http_json(urllib_request())
        self.assertEqual(cm.exception.status_code, 504)
        with self.assertRaises(server.HTTPException) as cm:
            server._json_or_502(b"<html>", "X")
        self.assertEqual(cm.exception.status_code, 502)

    def test_azure_break_inside_voice(self):
        import providers
        import xml.dom.minidom
        parts = [("a", "de-DE-ConradNeural", 1.0, ""), ("b", "de-DE-KatjaNeural", 1.0, "")]
        body = "".join(providers._azure_voice_xml(*p, pause=i == 0) for i, p in enumerate(parts))
        dom = xml.dom.minidom.parseString(f"<speak>{body}</speak>")
        for br in dom.getElementsByTagName("break"):
            self.assertEqual(br.parentNode.tagName, "voice")

    def test_page_survives_odd_location_and_map(self):
        st = lite_state()
        st["location"]["notes"] = ["verregnet", "Polizei"]
        self.assertIn("verregnet", texts(page(st)["tabs"]["map"]))
        st["map"] = ["kaputt"]
        ui = page(st)
        self.assertIn("Vex", texts(ui["status"]))
        self.assertTrue(ui["tabs"]["map"])

    def test_inline_speaker_tags(self):
        self.assertEqual(scene_tags.parse_segments('[Narrator]: Er dreht sich um. [Dex|m]: "Was?"'),
                         [("Narrator", "Er dreht sich um."), ("Dex|m", '"Was?"')])

    def test_stale_model_names_fall_back(self):
        import server
        self.assertEqual(server._gemini_model({"gemini_model": "gemini-3.8-flash-tts"}), server.GEMINI_TTS_MODELS[0])
        self.assertEqual(server._eleven_model({"eleven_model": "eleven_v4"}), "eleven_multilingual_v2")
        self.assertEqual(server._gemini_model({"gemini_model": "gemini-x-tts", "available_gemini_models": ["gemini-x-tts"]}),
                         "gemini-x-tts")

    def test_gemini_labels_stay_unique(self):
        import server
        keys = [server.speaker_key_from_name(n)[0] for n in ("Jörg|m", "Jürg|m")]
        labels = ["".join(w.capitalize() for w in re.split(r"[^a-z0-9]+", k) if w) for k in keys]
        self.assertEqual(len(set(labels)), 2)

    def test_edge_text_starting_with_dash(self):
        import providers
        with mock.patch.object(providers, "venv_ready", return_value=True), \
                mock.patch.object(providers, "_run") as run, \
                mock.patch("builtins.open", mock.mock_open(read_data=b"mp3")):
            providers.edge_tts("- Verschwinde.", "de-DE-ConradNeural")
        self.assertIn("--text=- Verschwinde.", run.call_args[0][0])


def urllib_request():
    import urllib.request
    return urllib.request.Request("http://127.0.0.1:9/")




class CharacterCreationTests(unittest.TestCase):
    def setUp(self):
        import engine
        self.engine = engine
        rpgpaths.save_json(rpgpaths.STATE_PATH, red_state())
        for f in (engine.DRAFT_PATH, hud.VISUALS_PATH):
            if os.path.exists(f):
                os.remove(f)

    def run_engine(self, *args):
        out = io.StringIO()
        with mock.patch("sys.stdout", out):
            self.engine.main(list(args))
        return out.getvalue()

    def test_form_has_two_genders_and_valid_start_values(self):
        form = hud.creation_form()
        self.assertEqual(next(g for g in each(form, "radio_group") if g["id"] == "cc_gender")["options"], ["männlich", "weiblich"])
        sliders = list(each(form, "slider"))
        self.assertEqual(len(sliders), 5)
        self.assertEqual(sum(x["value"] for x in sliders), 4)
        self.assertEqual((sliders[0]["min"], sliders[0]["max"]), (-1, 3))
        create = next(b for b in each(form, "button"))
        self.assertEqual(create["form"], "character")
        self.assertLessEqual({n["id"] for n in each(form) if n.get("id")}, set(create["fields"]))  # nothing typed gets lost

    def test_create_valid_character(self):
        out = self.run_engine("create", form(body=0, cc_role="Hacker – whatever the description says",
                                                 cc_look="young woman, neon green braids, scar"))
        self.assertIn("CREATED", out)
        st = rpgpaths.load_json(rpgpaths.STATE_PATH)
        p = st["player"]
        self.assertTrue(st["character_created"])
        self.assertFalse(st["paused"])
        self.assertEqual((p["name"], p["gender"], p["role"]), ("Vex", "female", "Hacker"))
        self.assertEqual(p["stats"], {"BODY": 0, "REF": 1, "TECH": 2, "MIND": 1, "PRES": 0})
        self.assertEqual((p["hp"], p["max_hp"], p["luck"]), (10, 10, {"cur": 3, "max": 3}))  # 10 + 2 x BODY
        self.assertEqual(p["skills"]["Hacking"], 2)
        self.assertEqual(p["equipped"]["weapon"], "Leichte Pistole")
        self.assertEqual(st["ruleset"], "neon_ash_lite")
        self.assertEqual(p["look"], "young woman, neon green braids, scar")  # commas inside the value survive
        self.assertEqual(hud.load_visuals()["characters"]["vex"]["look"], p["look"])

    def test_wrong_sum_is_balanced_without_asking(self):
        out = self.run_engine("create", form(body=3))  # sum 7
        self.assertIn("CREATED", out)
        stats = rpgpaths.load_json(rpgpaths.STATE_PATH)["player"]["stats"]
        self.assertEqual(sum(stats.values()), 4)
        self.assertTrue(all(-1 <= v <= 3 for v in stats.values()))
        self.assertGreaterEqual(stats["BODY"], stats["REF"])  # priorities kept
        self.assertGreaterEqual(stats["REF"], stats["PRES"])

    def test_all_sliders_maxed(self):
        import engine
        stats = engine.balance_stats({k: 3 for k in engine.STATS})
        self.assertEqual(sum(stats.values()), 4)
        self.assertLessEqual(max(stats.values()) - min(stats.values()), 1)  # evenly spread

    def test_missing_name_keeps_draft_for_form(self):
        out = self.run_engine("create", form(body=0, cc_name=""))
        self.assertIn("Name fehlt", out)
        self.assertFalse(rpgpaths.load_json(rpgpaths.STATE_PATH)["character_created"])
        again = json.dumps(hud.creation_form(), ensure_ascii=False)
        self.assertIn("Name fehlt", again)
        self.assertIn('"value": "Glitch"', again)

class LanguageTests(unittest.TestCase):
    """Game language: packs, language picker, English world, legacy German saves, voices."""

    def setUp(self):
        import engine
        self.engine, self.i18n = engine, i18n
        for f in (rpgpaths.STATE_PATH, engine.DRAFT_PATH):
            if os.path.exists(f):
                os.remove(f)
        shutil.rmtree(i18n.save_pack_dir(), ignore_errors=True)

    def run_engine(self, *args):
        out = io.StringIO()
        with mock.patch("sys.stdout", out):
            self.engine.main(list(args))
        return out.getvalue()

    def test_packs_match_and_every_key_used_exists(self):
        en = rpgpaths.load_json(os.path.join(ROOT, "lang", "en.json"))
        de = rpgpaths.load_json(os.path.join(ROOT, "lang", "de.json"))
        self.assertEqual(set(en), set(de))
        self.assertEqual(self.i18n.check_pack(de, en)[1], [])  # same {placeholders}
        used = set()
        for name in ("hud.py", "engine.py", "mapview.py", "savecheck.py"):
            with open(os.path.join(ROOT, name), encoding="utf-8") as f:
                used |= set(re.findall(r'\bt\("([a-z_A-Z]+)"', f.read()))
        used |= {"stat_" + k for k in self.engine.STATS} | {"skill_" + k for k in self.engine.load_skills()}
        used |= {f"talent_{x}{end}" for info in self.engine.load_skills().values() for x in info["talents"] for end in ("", "_info")}
        used = {k for k in used if not k.endswith("_")}  # t("stat_" + k): prefixes, covered above
        self.assertEqual(sorted(used - set(en)), [])

    def test_normalize(self):
        n = self.i18n.normalize
        self.assertEqual(n("Responded with: action: set_language, lang: de"), "de")
        self.assertEqual(n("Responded with: action: set_language, lang_other: Español"), "es")
        self.assertEqual(n("Englisch"), "en")
        self.assertEqual(n("pt-BR"), "pt")
        self.assertIsNone(n("Klingonisch!!"))

    def test_new_game_picker_then_english_world_and_form(self):
        self.run_engine("newgame")
        self.assertEqual(commands(hud.creation_form())["Deutsch"], ["language", "de"])
        self.assertIn("LANGUAGE: English", self.run_engine("language", "Englisch"))
        st = rpgpaths.load_json(rpgpaths.STATE_PATH)
        self.assertEqual(st["language"], "en")
        self.assertIn("Sector 1", st["location"]["name"])
        self.assertEqual(commands(hud.creation_form())["Play here"], ["world", "neon_ash"])
        self.run_engine("world", "neon_ash")
        dumped = json.dumps(hud.creation_form(), ensure_ascii=False)
        self.assertIn('"options": ["male", "female"]', dumped)
        self.assertIn("Hacker – ", dumped)
        self.assertIn("CREATED", self.run_engine("create", form(body=0, cc_gender="female")))
        p = rpgpaths.load_json(rpgpaths.STATE_PATH)["player"]
        self.assertEqual((p["skills"], p["points"]), ({"Hacking": 2, "Security": 1, "Tech": 1, "Stealth": 1}, 3))
        self.assertEqual(p["inventory"][1]["name"], "Light pistol")
        self.assertIn("CHECK Security (TECH +2, skill 1)", self.run_engine("check", "Sicherheit", "13"))
        ui = json.dumps(page(), ensure_ascii=False)
        for german in ("Aktion", "Rucksack", "Reisen", "Glück", "Ausrüsten", "Standort", "Fertigkeit"):
            self.assertNotIn(german, ui)

    def test_german_world_and_legacy_saves(self):
        self.run_engine("init")
        self.run_engine("language", "Deutsch")
        st = rpgpaths.load_json(rpgpaths.STATE_PATH)
        self.assertIn("Sektor 1", st["location"]["name"])
        self.assertEqual(self.i18n.current({"player": {}, "character_created": True}), "de")
        self.assertEqual(self.i18n.current({"player": {}}), "de")  # very old saves
        self.assertIsNone(self.i18n.current({"character_created": False}))
        self.assertIsNone(self.i18n.current({}))

    def test_language_switch_mid_game_keeps_the_world(self):
        rpgpaths.save_json(rpgpaths.STATE_PATH, red_state("de") | {"character_created": True})
        self.run_engine("language", "en")
        st = rpgpaths.load_json(rpgpaths.STATE_PATH)
        self.assertEqual(st["language"], "en")
        self.assertIn("Sektor 1", st["location"]["name"])  # nothing re-created
        import gm
        i18n._cache.clear()
        sent = gm.messages("FACTS: Vincent steht im Regen.", False, False)
        self.assertIn("Write in English", sent[0]["content"])  # the earlier scenes are German: the model is told twice
        self.assertIn("next scene, in English", sent[1]["content"])
        self.assertIn("Steady pace", sent[0]["content"])  # not chosen: normal
        for pace, words in ((1, "Calm pace"), (5, "Hot pace"), ("x", "Steady pace"), (9, "Hot pace")):
            rpgpaths.save_json(rpgpaths.SETTINGS_PATH, {"pace": pace})
            self.assertIn(words, gm.messages("FACTS", False, False)[0]["content"])
        self.assertNotIn("{pace}", gm.messages("FACTS", False, False)[0]["content"])

    def test_extra_language_pack_install(self):
        en = rpgpaths.load_json(os.path.join(ROOT, "lang", "en.json"))
        tmp = os.path.join(SAVE, "lang_es.json")
        es = {k: "ES " + v for k, v in en.items()}
        es["_language"] = "Español"
        es["tick"] = "ticks"  # placeholder lost -> this key falls back to English
        rpgpaths.save_json(tmp, es)
        with mock.patch("sys.stdout", io.StringIO()) as o:
            self.assertEqual(self.i18n.install("es", tmp), 0)
        self.assertIn("tick", o.getvalue())
        self.assertEqual(self.i18n.t("create", "es"), "ES " + en["create"])
        self.assertEqual(self.i18n.t("tick", "es", n=2), self.i18n.t("tick", "en", n=2))
        self.assertIn("es", self.i18n.available())
        rpgpaths.save_json(tmp, {"create": "Crear"})
        with mock.patch("sys.stdout", io.StringIO()) as o:
            self.assertEqual(self.i18n.install("fr", tmp), 1)  # far too incomplete
        self.assertIn("FAILED", o.getvalue())

    def test_unknown_language_is_for_the_story_only(self):
        self.run_engine("newgame")
        self.assertIn("buttons and menus stay English", self.run_engine("language", "Español"))
        self.assertEqual(rpgpaths.load_json(rpgpaths.STATE_PATH)["language"], "es")
        self.assertIn("Which world", json.dumps(hud.creation_form()))  # English until installed

    def test_voices_follow_the_language(self):
        import providers
        import server
        en = providers.neural_voices("edge", "en")
        self.assertTrue(en and all(v.startswith("en-") for v in en))
        self.assertIn("de-DE-ConradNeural", providers.neural_voices("edge", "de"))
        self.assertTrue(all("Multilingual" in v for v in providers.neural_voices("edge", "xx")))
        self.assertEqual(server.assign_voice("gm", "male", "edge", {}, {}, lang="en"), "en-US-AndrewNeural")
        v = server.assign_voice("mira", "female", "edge", {}, {}, lang="fr")
        self.assertTrue(v.startswith("fr-") and providers.neural_voices("edge", "fr")[v] == "female")
        cat = {"local": {"thorsten-medium": {"gender": "male", "lang": "de"},
                         "en_US-ryan-medium": {"gender": "male", "lang": "en"}}}
        self.assertEqual(server.assign_voice("dex", "male", "local", {}, {}, cat, lang="en"), "en_US-ryan-medium")
        self.assertEqual(server.assign_voice("dex", "male", "local", {}, {}, cat, lang="de"), "thorsten-medium")
        cat["local"]["kokoro-am_adam"] = {"gender": "male", "lang": "en", "family": "kokoro"}
        self.assertEqual(server.assign_voice("dex", "male", "local", {"local_voice_family": "kokoro"}, {}, cat, lang="en"), "kokoro-am_adam")
        self.assertEqual(server.assign_voice("dex", "male", "local", {"local_voice_family": "kokoro_hd"}, {}, cat, lang="en"), "kokoro-am_adam")  # not there yet
        cat["local"]["kokoro_hd-am_echo"] = {"gender": "male", "lang": "en", "family": "kokoro_hd"}
        self.assertEqual(server.assign_voice("dex", "male", "local", {"local_voice_family": "kokoro_hd"}, {}, cat, lang="en"), "kokoro_hd-am_echo")
        self.assertEqual(server.assign_voice("dex", "male", "local", {}, {}, cat, lang="en"), "en_US-ryan-medium")  # Piper unless chosen
        self.assertEqual(server.assign_voice("dex", "male", "local", {"local_voice_family": "kokoro"}, {}, cat, lang="de"), "thorsten-medium")

    def test_data_is_consistent(self):
        skills = self.engine.load_skills()
        de_names = [v["de"] for v in skills.values()]
        self.assertEqual(len(de_names), len(set(de_names)))
        for role, pack in self.engine.load_roles().items():
            for k in pack["skills"]:
                self.assertIn(k, skills, role)
        for sid, info in skills.items():
            self.assertIn(info["stat"], self.engine.STATS)
            self.assertEqual(self.engine.resolve(info["de"]), ("skill", sid))
        shape = lambda x: {k: shape(v) for k, v in x.items()} if isinstance(x, dict) else [shape(v) for v in x] if isinstance(x, list) else x if isinstance(x, int) else 0  # noqa: E731
        en, de = world.builtin("en"), world.builtin("de")
        for key in en:
            self.assertEqual(shape(en[key]), shape(de[key]), key)  # the same world in both languages
        for lang, w in (("en", en), ("de", de)):
            self.assertEqual(len(world.check_goods(json.dumps(w["goods"], ensure_ascii=False))), len(w["goods"]), lang)
            for kind in world.ITEMS:
                self.assertEqual({g["tier"] for g in w["goods"] if g["kind"] == kind}, {1, 2, 3, 4}, kind)
            ids = {p["id"] for p in w["places"]}
            self.assertLessEqual({i for r in w["roads"] for i in r}, ids)
            for role in w["roles"]:
                self.assertTrue(role["about"])
                for g in role["gear"]:
                    self.assertIn(g["kind"], [*world.ITEMS, "vehicle"])
        self.assertEqual([n["id"] for n in red_state("en")["map"]["nodes"]],
                         [n["id"] for n in red_state("de")["map"]["nodes"]])




class MapVersionTests(unittest.TestCase):
    def test_map_url_changes_with_names_and_language(self):
        import mapview
        en, de = red_state("en"), red_state("de")
        for st in (en, de):
            st["character_created"] = True
        self.assertNotEqual(mapview.version(en), mapview.version(de))  # the browser must not show the cached English map






class NewGameTests(unittest.TestCase):
    def test_newgame_archives_old_game_and_asks_for_language(self):
        st = red_state("de") | {"character_created": True}
        rpgpaths.save_json(rpgpaths.STATE_PATH, st)
        d = rpgpaths.SAVE_DIR
        rpgpaths.save_json(os.path.join(d, "visuals.json"), {"characters": {"mira": {"look": "x"}}})
        rpgpaths.save_json(os.path.join(d, "settings.json"), {"gemini_api_key": "k"})
        os.makedirs(os.path.join(d, "images"), exist_ok=True)
        out = io.StringIO()
        import engine
        with mock.patch("sys.stdout", out):
            engine.main(["newgame"])
        self.assertIn("OLD GAME ARCHIVED", out.getvalue())
        self.assertFalse(os.path.exists(os.path.join(d, "visuals.json")))
        self.assertFalse(os.path.exists(os.path.join(d, "images")))
        self.assertEqual(rpgpaths.load_json(os.path.join(d, "settings.json")), {"gemini_api_key": "k"})
        new = rpgpaths.load_json(rpgpaths.STATE_PATH)
        self.assertFalse(new.get("character_created"))
        self.assertIsNone(i18n.current(new))  # -> language picker
        archived = os.listdir(os.path.join(d, "archive"))[-1]
        self.assertTrue(os.path.exists(os.path.join(d, "archive", archived, "visuals.json")))
        ui = json.dumps(hud.creation_form(), ensure_ascii=False)
        self.assertIn('"form": "language"', ui)


class TurnScriptTests(unittest.TestCase):
    SCENE = ('[Narrator]: Regen trommelt.\n[Mira|f|ruhig]: "Du bist spät."\n[Narrator]: Sie schiebt einen Chip rüber.\n'
             'ACTIONS: Chip nehmen | Nach dem Job fragen | Gehen\nLOG: Mira bietet einen Job an.\n'
             "AT: Bar 'Datenfluss'\nLOOK: Mira=young woman, silver undercut\nPLACE: smoky bar, neon signs\n")

    def setUp(self):
        rpgpaths.save_json(rpgpaths.STATE_PATH, lite_state())
        for f in (rpgpaths.LOG_PATH, rpgpaths.HISTORY_PATH, hud.VISUALS_PATH, rpgpaths.LATEST_SCENE_PATH, rpgpaths.OPEN_TURN_PATH):
            if os.path.exists(f):
                os.remove(f)

    def run_turn(self, text):
        r = subprocess.run([sys.executable, os.path.join(ROOT, "turn.py")], input=text,
                           capture_output=True, text=True, env=dict(os.environ))
        self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def test_one_answer_does_scene_log_and_looks(self):
        r, ui = self.run_turn(self.SCENE), page()
        for want in ("Regen trommelt.", "Du bist spät.", "Chip nehmen"):
            self.assertIn(want, texts(ui) + "".join(q["text"] for q in each(ui, "quote")))
        self.assertEqual(commands(ui["buttons"])["Nach dem Job fragen"], ["act", "--pick", "Nach dem Job fragen"])
        for never in ("ACTIONS:", "LOG:", "LOOK:", "\nAT:", "silver undercut", "|f|", "[Narrator]"):
            self.assertNotIn(never, r.stdout + json.dumps(ui["chat"], ensure_ascii=False))
        self.assertIn("[Mira|f|ruhig]", rpgpaths.load_json(rpgpaths.LATEST_SCENE_PATH)["text"])  # for the voices
        with open(rpgpaths.LOG_PATH, encoding="utf-8") as f:
            self.assertIn("Mira bietet einen Job an.", f.read())
        self.assertEqual(hud.load_visuals()["locations"], {"datenfluss": {"look": "smoky bar, neon signs"}})
        self.assertEqual(hud.load_visuals()["characters"], {"mira": {"look": "young woman, silver undercut"}})

    def test_parse_is_case_insensitive_and_caps_actions(self):
        self.run_turn("Text\nactions: a | b | c | d | e\nalert: T|M|success")
        last = rpgpaths.load_json(rpgpaths.LATEST_SCENE_PATH)
        self.assertEqual((last["text"], len(last["actions"])), ("[Narrator]: Text", 4))
        self.assertEqual([(a["title"], a["message"], a["severity"]) for a in last["alerts"]], [("T", "M", "success")])

    DO = ('[Narrator]: Eine Klinge blitzt.\nDO: damage 3 --ap | credits -50 | quest add „Finde V“ "vor Sonnenaufgang" | '
          'contact "V" "Kurierin" | condition add digital markiert | item add Keycard gold\nLOG: V ist weg.')

    def player(self):
        return rpgpaths.load_json(rpgpaths.STATE_PATH)["player"]

    def test_do_line_books_the_changes(self):
        self.run_turn(self.DO)
        ui = texts(page())
        st, p = rpgpaths.load_json(rpgpaths.STATE_PATH), self.player()
        self.assertEqual((p["hp"], p["credits"], p["conditions"]), (9, 450, ["digital markiert"]))
        self.assertEqual([(q["title"], q["notes"]) for q in st["quests"]], [("Finde V", "vor Sonnenaufgang")])
        self.assertEqual(p["inventory"][-1]["name"], "Keycard gold")
        for want in ("HP 9/12", "450 Cr", "Finde V", "Kurierin", "Zustände: digital markiert"):
            self.assertIn(want, ui)

    def test_the_same_turn_twice_books_nothing_twice(self):
        self.run_turn(self.DO)
        st = rpgpaths.load_json(rpgpaths.STATE_PATH)
        scene = rpgpaths.load_json(rpgpaths.LATEST_SCENE_PATH)
        self.assertIn("already done", self.run_turn(self.DO).stdout)
        self.assertEqual(rpgpaths.load_json(rpgpaths.STATE_PATH), st)
        self.assertEqual(rpgpaths.load_json(rpgpaths.LATEST_SCENE_PATH), scene)  # the WebUI voices nothing again
        self.run_turn(self.DO.replace("blitzt", "blitzt auf"))  # the GM only corrects its text
        self.assertEqual(rpgpaths.load_json(rpgpaths.STATE_PATH), st)
        self.assertNotEqual(rpgpaths.load_json(rpgpaths.LATEST_SCENE_PATH)["id"], scene["id"])
        with open(rpgpaths.LOG_PATH, encoding="utf-8") as f:
            self.assertEqual(f.read().count("V ist weg."), 1)

    def test_a_change_made_by_command_is_not_booked_again(self):
        command = lambda: subprocess.run([sys.executable, os.path.join(ROOT, "engine.py"), "credits", "-50"],  # noqa: E731
                                         capture_output=True, env=dict(os.environ))
        self.run_turn("[Narrator]: Der Wirt schiebt dir ein Glas hin.")
        command()  # the GM forgot it in the scene, then shows the HUD again with the new number
        self.run_turn("[Narrator]: Der Wirt schiebt dir ein Glas hin.\nDO: credits -50")
        self.assertEqual(self.player()["credits"], 450)
        for act in (False, True):  # with and without the first step of a turn
            if act:
                subprocess.run([sys.executable, os.path.join(ROOT, "engine.py"), "act", "Trinken"], capture_output=True, env=dict(os.environ))
            command()
            self.run_turn(f"[Narrator]: Runde {act}. Noch eins, sagt jemand hinter dir und lacht.\nDO: credits -50")
            self.assertEqual(self.player()["credits"], 350 if act else 400)

    def payment_rows(self):
        return [b for b in page()["buttons"] if b.get("type") == "row" and "💰" in json.dumps(b, ensure_ascii=False)]

    def test_a_price_is_taken_once_however_often_it_is_talked_about(self):
        talk = ("Nilo will hundertfünfzig im Voraus.", "Er seufzt und tippt weiter auf seinem Deck herum.", "Halbe, halbe, sagt er, dann gilt es.", "Das Geld ist da. Er taucht ab ins Netz.")
        for i, words in enumerate(talk):  # a real game: 500 Cr, three times 150 gone before the player had paid at all
            self.run_turn(f"[Narrator]: {words}\nDO: credits -150")
            self.assertEqual(self.player()["credits"], 350, words)
            row = self.payment_rows()
            self.assertEqual((len(row), "Trotzdem bezahlen" in json.dumps(row, ensure_ascii=False)), (1, i > 0))
            self.assertNotIn("Nicht genug Geld", texts(page()))
        self.run_turn("[Narrator]: Ein anderer Preis zählt für sich, der Wirt kassiert.\nDO: credits -5")
        self.assertEqual(self.player()["credits"], 345)

    def test_the_player_puts_a_payment_right(self):
        import gm
        press = lambda: gm.press({"cmd": self.payment_rows()[0]["children"][1]["cmd"]}, {})  # noqa: E731
        self.run_turn("[Narrator]: Nilo nennt seinen Preis und wartet.\nDO: credits -150")
        press()
        self.assertEqual(self.player()["credits"], 500)
        self.assertIn("not paid so far", json.dumps(rpgpaths.load_json(rpgpaths.STATE_PATH)["since"]))
        self.run_turn("[Narrator]: Jetzt fließt das Geld wirklich, er nickt dir zu.\nDO: credits -150")  # taken back: so this one counts
        self.assertEqual(self.player()["credits"], 350)
        self.run_turn("[Narrator]: Noch einmal derselbe Betrag für etwas ganz anderes.\nDO: credits -150")
        press()  # pay it anyway
        self.assertEqual(self.player()["credits"], 200)
        self.assertEqual(self.payment_rows()[0]["children"][1]["label"], "Stimmt nicht, zurückholen")
        self.run_turn('[Narrator]: Juna hat einen Auftrag für dich.\nDO: quest add "Der Speicher" "Hol ihn" pay 600')
        self.run_turn('[Narrator]: Zahltag, Juna schiebt dir einen Chip zu.\nDO: quest done "Der Speicher" | credits +600')
        self.assertEqual((self.player()["credits"], len(self.payment_rows()[0]["children"])), (800, 1))
        for wrong in ("1", "x", str(rpgpaths.load_json(rpgpaths.STATE_PATH)["payments"][-1]["at"])):
            subprocess.run([sys.executable, os.path.join(ROOT, "engine.py"), "payment", wrong], capture_output=True, env=dict(os.environ))
        self.assertEqual(self.player()["credits"], 800)

    def test_the_same_price_counts_again_after_some_scenes(self):
        words = "Regen Neon Taxi Hafen Katze Funk Markt Treppe".split()
        self.run_turn("[Narrator]: Ein Glas Synthbier.\nDO: credits -5")
        for w in words:
            self.run_turn(f"[Narrator]: {w} {w[::-1]} {w * 2}.")
        self.run_turn("[Narrator]: Am nächsten Abend wieder ein Glas an derselben Theke.\nDO: credits -5")
        self.assertEqual(self.player()["credits"], 490)

    def test_a_new_scene_without_act_books_its_own_changes(self):
        self.run_turn("[Narrator]: Der erste Schuss trifft dich an der Schulter.\nDO: damage 3 --ap\nLOG: Kampf.")
        self.run_turn("[Narrator]: Noch im Fallen siehst du das Messer, zu spät.\nDO: damage 3 --ap\nLOG: Kampf.")
        self.assertEqual(self.player()["hp"], 6)
        with open(rpgpaths.LOG_PATH, encoding="utf-8") as f:
            self.assertEqual(f.read().count("Kampf."), 2)

    def test_two_equal_changes_in_one_line_count_twice(self):
        for _ in range(2):  # the second call is only a repetition
            self.run_turn("[Narrator]: Zwei Treffer.\nDO: damage 3 --ap | damage 3 --ap")
            self.assertEqual(self.player()["hp"], 6)

    def test_a_wound_removed_and_added_in_one_line_survives_a_repetition(self):
        for _ in range(2):  # "remove" changes nothing the first time, the second time it would undo "add"
            self.run_turn("[Narrator]: Der Verband reißt.\nDO: condition remove verletzt | condition add verletzt")
            self.assertEqual(self.player()["conditions"], ["verletzt"])

    def test_a_refused_change_can_be_corrected_with_the_same_scene(self):
        r = self.run_turn("[Narrator]: Klinge.\nDO: damage viel | xp 1 | hp -2 | dance | condition")
        for want in ("DO failed 'damage viel'", "DO skipped 'dance'", "DO failed 'condition': something is missing"):
            self.assertIn(want, r.stdout)
        self.assertEqual((self.player()["hp"], self.player()["xp"]), (10, 1))
        self.run_turn("[Narrator]: Klinge.\nDO: damage 3 | xp 1 | hp -2")
        self.assertEqual((self.player()["hp"], self.player()["xp"]), (8, 1))  # 3 - armor 1

    def test_what_cannot_be_paid_is_not_handed_over(self):
        buy = ("[Narrator]: Der Händler schiebt dir das Gewehr hin.\nDO: item add Sturmgewehr | credits -800 | xp 1\n"
               "LOG: Gewehr gekauft.")
        had = self.player()["inventory"]
        for _ in range(2):  # the second call is refused as well and not "already done"
            r = self.run_turn(buy)
            for want in ("NOT ENOUGH MONEY", "DO skipped 'item add sturmgewehr': not paid"):
                self.assertIn(want, r.stdout)
            self.assertIn("Du hast nur 500 Cr", texts(page()["chat"][-1]))  # the text tells of a purchase: the player must know
            p = self.player()
            self.assertEqual((p["credits"], p["inventory"], p["xp"]), (500, had, 1))
        with open(rpgpaths.LOG_PATH, encoding="utf-8") as f:
            self.assertEqual(f.read().count("Du hast nur 500 Cr"), 1)  # and so must the GM of the next turn
        r = self.run_turn(buy.replace("-800", "-400"))  # a lower price for the same scene
        p = self.player()
        self.assertEqual((p["credits"], p["inventory"][-1]["name"], p["xp"]), (100, "Sturmgewehr", 1))

    def test_a_refused_payment_is_not_remembered_as_done(self):
        engine_py = lambda *a: subprocess.run([sys.executable, os.path.join(ROOT, "engine.py"), *a],  # noqa: E731
                                              capture_output=True, env=dict(os.environ))
        engine_py("act", "Zahlen")
        engine_py("credits", "-800")
        with_roll = rpgpaths.load_json(rpgpaths.OPEN_TURN_PATH) | {"rolls": [{"on": "Persuasion", "ok": True, "dv": 15}]}
        rpgpaths.save_json(rpgpaths.OPEN_TURN_PATH, with_roll)
        for left in (100, 100):  # first earned, then spent; the second call is only a repetition
            self.run_turn("[Narrator]: Zahltag.\nDO: credits +400 | credits -800")
            self.assertEqual(self.player()["credits"], left)

    def test_people_use_the_nickname(self):
        import engine
        st = rpgpaths.load_json(rpgpaths.STATE_PATH)
        for nick, there in (("Godis", True), (st["player"]["name"], False), ("", False)):
            st["player"]["handle"] = nick
            rpgpaths.save_json(rpgpaths.STATE_PATH, st)
            self.assertEqual('Whoever knows the player says "Godis"' in engine.scene_format()[1], there)
            out = subprocess.run([sys.executable, os.path.join(ROOT, "engine.py"), "status"], capture_output=True, text=True, env=dict(os.environ)).stdout
            self.assertEqual('known as "Godis"' in out, there)
            said = engine.say_text(st, {"to": "Nilo", "how": "call", "words": "Hi"})
            self.assertTrue(said.startswith(("Godis" if there else st["player"]["name"]) + " says to Nilo"), said)

    def rolled(self, ok=True, on="Persuasion", dv=10, **more):
        rpgpaths.save_json(rpgpaths.OPEN_TURN_PATH, {"action": "Versuch", "at": 1, "did": [], "rolls": [{"on": on, "ok": ok, "dv": dv} | more]})

    def test_money_is_never_made_up(self):
        for n, line in enumerate(("credits +20000", "credits +5", 'item add "Credstick mit 20.000 Cr"', 'item add "20000 Credits"', 'item add "Bargeld"', 'item add "Rolex" --value 900')):
            had = self.player()["inventory"]
            r = self.run_turn(f"[Narrator]: Unter der Diele Nummer {n} liegt {'etwas ' * (n + 1)}Schönes.\nDO: {line}")
            self.assertIn("DO skipped", r.stdout, line)
            self.assertEqual((self.player()["credits"], self.player()["inventory"]), (500, had), line)
        self.run_turn("[Narrator]: Der Chip ist da, sagt die Geschichte.\nDO: credits +20000")
        self.assertIn("Nicht verdient", texts(page()["chat"][-1]))
        self.run_turn('[Narrator]: Eine Karte aus Plastik, sonst nichts.\nDO: item add "Keycard"')  # things of the story are free
        self.assertEqual(self.player()["inventory"][-1]["name"], "Keycard")

    def test_a_roll_brings_money_within_limits(self):
        for n, (roll, want) in enumerate((({"ok": True}, 300), ({"ok": True, "dv": 8}, 100), ({"ok": True, "dv": 14}, 1200), ({"ok": False}, 0),
                                          ({"ok": True, "on": "Toughness"}, 0), ({"ok": True, "hit": "Messer"}, 0))):
            before = self.player()["credits"]
            self.rolled(**roll)
            self.run_turn(f"[Narrator]: {'Regen ' * (n + 1)} und jemand zählt Scheine ab, Nummer {n}.\nDO: credits +20000")
            self.assertEqual(self.player()["credits"] - before, want, roll)
        before = self.player()["credits"]
        self.rolled()
        self.run_turn("[Narrator]: Er gibt dir, was er hat, mehr ist es nicht.\nDO: credits +40")
        self.assertEqual(self.player()["credits"] - before, 40)

    def test_rolls_fit_the_dice(self):
        import engine, gm
        p = {"stats": {"BODY": 1, "TECH": 1}, "skills": {"Athletics": 0, "Hacking": 3}, "inventory": []}
        self.assertEqual(engine.DV_GUIDE, "DV: 8 easy, 10 normal, 12 hard, 14 very hard")
        self.assertGreater(engine.chance(p, "Athletics", engine.DV_NORMAL)[1], 0.25)  # untrained, normal: possible
        self.assertGreater(engine.chance(p, "Hacking", engine.DV_NORMAL)[1], 0.7)  # their best skill, normal: likely
        self.assertLess(engine.chance(p, "Hacking", engine.DV_SCALE["very hard"])[1], 0.2)
        self.assertEqual(engine.option_check("Hack the drone [Hacking]"), ["Hacking", 10])
        rpgpaths.save_json(rpgpaths.OPEN_TURN_PATH, {"action": "Ich renne zur Luke"})
        task = gm.messages("PLAYER ACTION: Ich renne zur Luke", True, False)[1]["content"]
        for want in ("Most actions simply work", "whatever help", "one step easier", engine.DV_GUIDE):
            self.assertIn(want, task)
        self.assertIn("Keep things in proportion", gm.messages("x", True, False)[0]["content"])

    def test_a_job_pays_what_was_agreed_on(self):
        self.run_turn('[Narrator]: Juna nennt den Preis und wartet auf ein Wort.\nDO: quest add "Der Speicher" "Hol ihn" pay 99999')
        self.assertIn("Lohn: 1000 Cr", texts(page()))
        self.run_turn('[Narrator]: Sie rückt keinen Schein mehr heraus, ganz ohne Grund.\nDO: quest pay "Der Speicher" 400')
        self.run_turn('[Narrator]: Auf einmal will sie wieder viel mehr zahlen.\nDO: quest pay "Der Speicher" 900')
        self.assertIn("Lohn: 400 Cr", texts(page()))
        self.rolled()
        self.run_turn('[Narrator]: Gut geredet, sie legt seufzend etwas drauf.\nDO: quest pay "Der Speicher" 600')
        for _ in range(2):
            self.run_turn('[Narrator]: Der Speicher liegt auf dem Tisch, sie zahlt.\nDO: credits +600 | quest done "Der Speicher"')
            self.assertEqual(self.player()["credits"], 1100)
        self.assertNotIn("Nicht verdient", texts(page()["chat"][-1]))
        self.run_turn('[Narrator]: Noch ein Job, den Preis nannte keiner.\nDO: quest add "Botengang" "Bring es hin"')
        self.run_turn('[Narrator]: Abgeliefert, er greift in die Tasche.\nDO: quest done "Botengang" | credits +5000')
        self.run_turn('[Narrator]: Später tut er so, als schuldete er noch etwas.\nDO: credits +200')
        self.assertEqual(self.player()["credits"], 1400)

    def test_bought_things_are_handed_over(self):
        self.run_turn('[Narrator]: Der Händler kassiert und packt es ein.\nDO: item add "Messer" --damage 1d6 | credits -60')
        self.assertEqual((self.player()["credits"], self.player()["inventory"][-1]["name"]), (440, "Messer"))

    def test_nobody_speaks_for_the_player(self):
        self.run_turn('[Narrator]: Es wird still.\n[V|m|kalt]: "Plan B war immer der klügere."\n[Wache|m|wütend]: "Was hast du gesagt?"')
        text = rpgpaths.load_json(rpgpaths.LATEST_SCENE_PATH)["text"]
        self.assertIn("Was hast du gesagt", text)
        self.assertEqual("Plan B" in text, self.player()["name"].split()[0].lower() != "v" and self.player()["handle"].lower() != "v")

    def test_do_lines_as_models_write_them(self):
        import engine
        import turn
        for line, want in (
                ("damage 1d6 | credits -50", [["damage", "1d6"], ["credits", "-50"]]),
                ('quest add "A | B; C" "x"; xp 1', [["quest", "add", "A | B; C", "x"], ["xp", "1"]]),
                ("quest add „Finde V“ «bald»", [["quest", "add", "Finde V", "bald"]]),
                ('foe "Rust Angel Enforcer" normal, foe "Rust Angel Scout" weak', [["foe", "Rust Angel Enforcer", "normal"], ["foe", "Rust Angel Scout", "weak"]]),
                ('credits -50, item add "Seil, foe und Haken", xp 1', [["credits", "-50"], ["item", "add", "Seil, foe und Haken"], ["xp", "1"]]),
                ("condition add müde, rest nötig", [["condition", "add", "müde,", "rest", "nötig"]]),
                ("contact \"V\" \"it's bad\"", [["contact", "V", "it's bad"]]),
                ("item add 'Data chip' | item add Dex's knife", [["item", "add", "Data chip"], ["item", "add", "Dex's", "knife"]]),
                ("`python3 engine.py damage 2`", [["damage", "2"]]), ("Damage: 2", [["damage", "2"]]),
                ('item add "Key', [["item", "add", "Key"]]), ("<what this scene changes>", []), ("Nichts", []), ("", [])):
            self.assertEqual(engine.parse_do(line), want, line)
        for block in ("DO: xp 1 | heal 2", "**DO:** xp 1 | heal 2", "DO:\n- xp 1\n- heal 2", "CHANGES: xp 1 | heal 2"):
            scene, opts = turn.parse(f"[Narrator]: Rain.\n{block}\nLOG: x")
            self.assertEqual((scene, engine.parse_do(" | ".join(opts["DO"]))), ("[Narrator]: Rain.", [["xp", "1"], ["heal", "2"]]), block)

    def test_values_starting_with_a_dash_cost_no_turn(self):
        self.run_turn("[Narrator]: Au.\nALERT: -3HP|Treffer|error\nLOOK: -Mira=woman\nPLACE: -dark")
        ui = texts(page())
        self.assertIn("Treffer", ui)
        self.assertIn("Au.", ui)

class NoCharacterTests(unittest.TestCase):
    """2026-12-15: the GM made up its own form, `create` failed and the game ran on with an all-zero sheet."""

    def setUp(self):
        import engine
        self.engine = engine
        for f in (rpgpaths.LOG_PATH, rpgpaths.LATEST_SCENE_PATH, engine.DRAFT_PATH, hud.VISUALS_PATH):
            if os.path.exists(f):
                os.remove(f)
        rpgpaths.save_json(rpgpaths.STATE_PATH, red_state("de"))

    def run_engine(self, *args):
        with mock.patch("sys.stdout", io.StringIO()) as o:
            self.engine.main(list(args))
        return o.getvalue()

    def test_turn_without_character_stores_nothing(self):
        r = subprocess.run([sys.executable, os.path.join(ROOT, "turn.py")], input="[Narrator]: Rain.\nDO: credits +5",
                           capture_output=True, text=True, env=dict(os.environ))
        self.assertIn("there is no character yet", r.stdout)
        self.assertFalse(rpgpaths.load_dict(rpgpaths.LATEST_SCENE_PATH).get("text"))

    def test_every_setup_step_leads_to_the_next_screen(self):
        self.run_engine("newgame")
        picker = [b for b in each(hud.creation_form(), "button") if b.get("form") == "language"]
        self.assertEqual(picker[0]["fields"], ["lang_other"])
        self.run_engine("language", "Deutsch")
        self.assertEqual([b["form"] for b in each(hud.creation_form(), "button") if b.get("form")], ["world"])
        self.run_engine("world", "neon_ash")
        self.assertEqual([b["form"] for b in each(hud.creation_form(), "button")], ["character"])
        self.assertIn("NOT CREATED", self.run_engine("create", form(body=0, cc_name="")))
        self.assertIn("Glitch", json.dumps(hud.creation_form()))  # the other answers are still there
        self.assertIn("CREATED: Vex", self.run_engine("create", form(body=0)))
        self.assertEqual(rpgpaths.load_json(rpgpaths.STATE_PATH)["player"]["stats"]["TECH"], 2)

class PlayerVoiceTests(unittest.TestCase):
    def setUp(self):
        import server
        self.server = server
        if os.path.exists(rpgpaths.CHARACTERS_PATH):
            os.remove(rpgpaths.CHARACTERS_PATH)

    tearDown = setUp

    def voice_gender(self, key, sett, hint=""):
        s = self.server
        chars = s.load_characters()
        rec = s.resolve_character(key, key, hint, None, sett, chars)
        vid = s.assign_voice(key, rec["gender"], "elevenlabs", sett, chars)
        return {v["voice_id"]: v["gender"] for v in s.ELEVENLABS_FALLBACK_VOICES}.get(
            vid, s.ELEVENLABS_LEGACY_GENDERS.get(vid))

    def test_saved_female_default_never_voices_the_male_player(self):
        rpgpaths.save_json(rpgpaths.STATE_PATH, lite_state() | {"character_created": False})
        old = {"elevenlabs_voices": {"godis": "AZnzlk1XvdvUeBnXmlld"}}  # as saved by earlier versions
        self.assertEqual(self.voice_gender("godis", old, "m"), "male")
        self.assertEqual(self.voice_gender("godis", {"elevenlabs_voices": self.server.DEFAULT_SETTINGS["elevenlabs_voices"]}), "male")

    def test_first_name_tag_is_the_player_too(self):
        st = lite_state()
        st["player"].update(name="Johnny Silver", handle="", gender="male")
        rpgpaths.save_json(rpgpaths.STATE_PATH, st)
        self.assertEqual(self.voice_gender("johnny", {}), "male")
        self.assertEqual(self.voice_gender("johnny_silver", {}, "f"), "male")

    def test_player_gender_comes_from_the_form(self):
        for gender in ("male", "female"):
            for name in ("Vex", "Godis"):
                st = lite_state()
                st["player"].update(name=name, gender=gender)
                rpgpaths.save_json(rpgpaths.STATE_PATH, st)
                self.assertEqual(self.voice_gender(name.lower(), {}, "f" if gender == "male" else "m"), gender)




class ReviewRound2Tests(unittest.TestCase):
    """Full review 2026-12-15: lost games, wrong numbers, sloppy scene formats, other scripts."""

    def setUp(self):
        import engine
        self.engine = engine
        for f in (engine.DRAFT_PATH, rpgpaths.LATEST_SCENE_PATH):
            if os.path.exists(f):
                os.remove(f)
        shutil.rmtree(os.path.join(SAVE, "backups"), ignore_errors=True)
        rpgpaths.save_json(rpgpaths.STATE_PATH, lite_state())

    def run_engine(self, *args):
        with mock.patch("sys.stdout", io.StringIO()) as o, mock.patch("sys.stderr", io.StringIO()):
            self.engine.main(list(args))
        return o.getvalue()

    def st(self):
        return rpgpaths.load_json(rpgpaths.STATE_PATH)

    # --- a running game is never lost
    def test_language_switch_keeps_saves_without_the_flag(self):
        st = lite_state()
        del st["character_created"]
        rpgpaths.save_json(rpgpaths.STATE_PATH, st)
        self.run_engine("language", "en")
        self.assertEqual((self.st()["player"]["name"], self.st()["language"]), ("Vex", "en"))

    def test_language_switch_in_game_keeps_the_character(self):
        self.run_engine("language", "en")
        self.assertIn("Vex", texts(page()["status"]))
        self.assertIn("Luck", texts(page()["status"]))

    def test_create_never_replaces_a_running_game(self):
        out = self.run_engine("create", form(cc_name="Other"))
        self.assertIn("already exists", out)
        self.assertEqual(self.st()["player"]["credits"], 500)

    def test_gutted_or_damaged_save_comes_back_from_the_backup(self):
        import savecheck
        savecheck.check()
        for broken in (b'{"language": "en"}', b'{"player": {"name": "V', b'{"player": {"name": "J\xfcrg"}}'):
            for action in (lambda: hud.save_scene("[Narrator]: x"), lambda: self.run_engine("language", "de"),
                           lambda: self.run_engine("status")):
                with open(rpgpaths.STATE_PATH, "wb") as f:
                    f.write(broken)
                action()
                savecheck.check()
                self.assertEqual(self.st()["player"]["name"], "Vex", broken)

    def test_lost_game_without_backup_is_explained(self):
        import savecheck
        with open(rpgpaths.LOG_PATH, "w", encoding="utf-8") as f:
            f.write("my story")
        rpgpaths.save_json(rpgpaths.STATE_PATH, {"language": "en"})
        self.assertIn("backups/broken-", " ".join(savecheck.check()[1]).replace(os.sep, "/"))
        with open(rpgpaths.LOG_PATH, encoding="utf-8") as f:
            self.assertEqual(f.read(), "my story")

    # --- numbers
    def test_numbers(self):
        for raw, want in (("-50.00", -50), ("2.0", 2), ("1.200 Cr", 1200), ("1,200", 1200), ("−50", -50), ("DV13", 13)):
            self.assertEqual(self.engine._int(raw), want, raw)
        import savecheck
        self.assertEqual((savecheck._num("1,200 Cr"), savecheck._num("5,5")), (1200, 5.5))

    def test_dice(self):
        self.assertEqual(self.engine.parse_dice("2W6+1d4+2"), ([(2, 6), (1, 4)], 2))
        self.assertEqual(self.engine.parse_dice("3d6 fire"), ([(3, 6)], 0))
        before = self.st()
        for args in (("damage", "much"), ("roll", "1d0"), ("roll", "99999999d6"), ("heal", "-5"),
                     ("item", "add", "Gun", "--damage", "lots")):
            self.assertIn("INVALID DICE", self.run_engine(*args))
        for args in (("credits", "abc"), ("xp", "-5"), ("xp", "abc"), ("item", "remove", "Stimpack", "99")):
            self.assertIn("Nothing changed", self.run_engine(*args))
        self.assertEqual(self.st(), before)

    def test_signed_number_is_a_modifier(self):
        out = self.run_engine("check", "Hacking", "+2")
        self.assertIn("mod +2", out)
        self.assertNotIn("vs DV 2", out)
        out = self.run_engine("check", "Hacking", "-1", "DV13")
        self.assertIn("mod -1", out)

    def test_balance_always_spends_all_points(self):
        import itertools
        for combo in itertools.product((-1, 0, 3), repeat=5):
            got = self.engine.balance_stats(dict(zip(self.engine.STATS, combo)))
            self.assertEqual(sum(got.values()), 4, combo)
            self.assertTrue(all(-1 <= v <= 3 for v in got.values()))

    def test_item_quantity_and_melee(self):
        st = self.st()
        st["player"]["hp"] = 1
        rpgpaths.save_json(rpgpaths.STATE_PATH, st)
        with mock.patch("random.randint", return_value=2):
            self.run_engine("item", "use", "Stimpack", "2")
        self.assertEqual(self.st()["player"]["hp"], 5)
        self.assertNotIn("Stimpack", [i["name"] for i in self.st()["player"]["inventory"]])
        self.assertIn("rolls Melee", self.run_engine("item", "add", "Katana", "--damage", "2d6"))
        self.assertIn("rolls Shooting", self.run_engine("item", "add", "Combat rifle", "--damage", "2d6"))
        self.assertIn("rolls Melee", self.run_engine("item", "add", "Stab", "--damage", "1d6", "--skill", "Nahkampf"))

    def test_a_trip_moves_the_clock(self):
        self.run_engine("at", "datenfluss")
        self.assertEqual(self.st()["world_time"], "2089-11-14 09:00")
        st = {"world_time": "Day 1, 23:30", "world_tick": 0}
        self.engine.advance(st, 2)
        self.assertEqual(st["world_time"], "Day 2, 00:30")
        st = self.st()
        st["location"] = {"name": "road", "node": None, "between": ["datenfluss", "markt"]}  # interrupted trip of an old save
        rpgpaths.save_json(rpgpaths.STATE_PATH, st)
        self.run_engine("at", "markt")
        self.assertEqual(self.st()["location"]["node"], "markt")

    # --- form, buttons, map
    def test_form_needs_five_numbers(self):
        rpgpaths.save_json(rpgpaths.STATE_PATH, red_state())
        out = self.run_engine("create", "name: Godis, gender: m, role: Hacker, body: slim, ref: 1, tech: 1, mind: 1, pres: 0")
        self.assertIn("NOT CREATED", out)

    def test_special_characters_survive(self):
        rpgpaths.save_json(rpgpaths.STATE_PATH, red_state())
        r = subprocess.run([sys.executable, os.path.join(ROOT, "engine.py"), "create"], input=form(body=0, cc_handle='$hade `x` "Q"'),
                           capture_output=True, text=True, env=dict(os.environ))
        self.assertIn("CREATED", r.stdout)
        self.assertEqual(self.st()["player"]["handle"], '$hade `x` "Q"')
        for name in ('Deck "Nova"', "$5 chip", "it's", "Heavy pistol"):
            st = lite_state()
            st["player"]["inventory"] = [{"name": name, "type": "weapon"}, {"name": name + "x", "type": "consumable"}]
            do = commands(page(st)["tabs"]["inventory"])
            self.assertEqual(do["Ausrüsten: " + name], ["equip", name])
            self.assertEqual(do[f"Nutzen: {name}x"], ["act", "--use", name + "x"])

    def test_incomplete_map_place_is_repaired(self):
        import savecheck
        st = self.st()
        st["map"]["nodes"].append({"id": "x1", "discovered": True, "x": "12"})
        st["map"]["edges"].append(["kiosk", "x1"])
        rpgpaths.save_json(rpgpaths.STATE_PATH, st)
        savecheck.check()
        self.assertNotIn(i18n.t("tab_error", err="")[:20], texts(page()))
        self.assertIn("x1", [n.get("name") for n in self.st()["map"]["nodes"]])

    def test_map_version_knows_where_the_player_is(self):
        import mapview
        a, b = self.st(), self.st()
        a["location"], b["location"] = {"name": "r", "node": "kiosk"}, {"name": "r", "node": "datenfluss"}
        self.assertNotEqual(mapview.version(a), mapview.version(b))

    # --- scene formats and scripts
    def test_sloppy_actions_never_end_up_in_the_story(self):
        import turn
        for block in ("**ACTIONS:** Fight | Run", "- ACTIONS: Fight | Run", "AKTIONEN: Fight | Run",
                      "ACTIONS:\n1. Fight\n2. Run", "**ACTIONS:**\n\n- **Fight**\n- Run", "ACTIONS:\nFight | Run"):
            scene, opts = turn.parse(f"[Narrator]: Rain.\n{block}\nLOG: x")
            self.assertEqual(scene, "[Narrator]: Rain.", block)
            self.assertEqual([x.strip() for line in opts["ACTIONS"] for x in line.split("|")], ["Fight", "Run"], block)

    def test_fenced_scene_is_kept_and_copied_hud_dropped(self):
        self.assertEqual(scene_tags.parse_segments("```\n[Narrator]: Rain.\n```"), [("Narrator", "Rain.")])
        self.assertEqual(scene_tags.parse_segments('```json\n{"a": 1}\n```\n[Narrator]: Rain.'), [("Narrator", "Rain.")])

    def test_quote_over_two_lines_stays_with_the_speaker(self):
        for a, b in (('"', '"'), ("„", "“"), ("“", "”"), ("»", "«")):
            self.assertEqual(scene_tags.parse_segments(f"[Mira]: {a}Sit.\nWe talk.{b}\nShe nods."),
                             [("Mira", f"{a}Sit.\nWe talk.{b}"), ("Narrator", "She nods.")])
        self.assertEqual(scene_tags.parse_segments('[Mira]: "Sit.\nShe nods.')[1][0], "Narrator")  # never closed

    def test_other_scripts_keep_people_and_buttons_apart(self):
        import server
        import turn
        self.assertNotEqual(hud.subject_key("Михаил"), hud.subject_key("Анна"))
        self.assertNotEqual(server.speaker_key_from_name("Михаил"), server.speaker_key_from_name("Анна"))
        self.assertNotEqual(turn.slug("Атаковать"), turn.slug("Бежать"))
        self.assertEqual(commands(hud.story_buttons(hud.view(self.st()), [{"label": "Бежать"}]))["Бежать"], ["act", "--pick", "Бежать"])

    def test_voices_by_locale(self):
        import providers
        self.assertTrue(all(v.startswith("nb-NO") for v in providers.neural_voices("edge", "no")))
        self.assertTrue(providers.narrator_voice("edge", "es", "female").startswith("es-ES"))
        import local_tts
        self.assertEqual(local_tts.resample([], 0.7), [])


class GuttedSaveTests(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(os.path.join(SAVE, "backups"), ignore_errors=True)  # no earlier game to restore

    def test_model_overwrote_save_with_language_only(self):
        rpgpaths.save_json(rpgpaths.STATE_PATH, {"language": "en"})
        import server
        ui = json.dumps(server.api_page())
        st = rpgpaths.load_json(rpgpaths.STATE_PATH)
        self.assertEqual(st["language"], "en")
        self.assertIn("Sector 1", st["location"]["name"])
        self.assertFalse(st["character_created"])
        self.assertIn("Which world", ui)

    def test_gutted_without_language_gets_picker(self):
        rpgpaths.save_json(rpgpaths.STATE_PATH, {"foo": 1})
        self.assertIn('"form": "language"', json.dumps(hud.creation_form()))

class StoryTurnTests(unittest.TestCase):
    """What the two ends of a turn do: engine.py act and turn.py."""

    def setUp(self):
        import engine
        self.engine = engine
        for c in ("newgame", "language de"):
            self.run_engine(*c.split())
        self.run_engine("create", form(body=1, cc_TECH=1, cc_look="x"))

    def run_engine(self, *args):
        with mock.patch("sys.stdout", io.StringIO()) as o, mock.patch("sys.stdin", io.StringIO()):
            self.engine.main(list(args))
        return o.getvalue()

    def turn(self, scene):
        """-> the page after this answer of the game master"""
        import turn
        with mock.patch("sys.stdout", io.StringIO()):
            turn.finish(scene)
        return page()

    def turn_after(self, action, scene):
        self.run_engine("act", action)
        return self.turn(scene)

    def change(self, **player):
        st = rpgpaths.load_json(rpgpaths.STATE_PATH)
        st["player"].update(player)
        rpgpaths.save_json(rpgpaths.STATE_PATH, st)

    def test_every_button_works(self):
        import gm
        full = full_state()
        rpgpaths.save_json(rpgpaths.STATE_PATH, full)
        ui = self.turn("[Narrator]: Regen.\nACTIONS: Nimm den \"Chip\" | Zahle $5 | Geh")
        for label in ('Nimm den "Chip"', "Zahle $5", "Geh"):
            self.assertEqual(commands(ui)[label], ["act", "--pick", label])
        self.assertGreater(len(commands(ui)), 20)
        for label, cmd in commands(ui).items():
            self.assertIn(cmd[0], gm.MENU + ("act",), label)
            rpgpaths.save_json(rpgpaths.STATE_PATH, full)
            if os.path.exists(rpgpaths.OPEN_TURN_PATH):
                os.remove(rpgpaths.OPEN_TURN_PATH)
            out = self.run_engine(*cmd)
            self.assertNotRegex(out, "Unknown|NOT DONE|not in the inventory|not used up", label)
            if cmd[0] != "act" or "--use" in cmd:
                self.assertNotEqual(rpgpaths.load_json(rpgpaths.STATE_PATH), full, label)  # and it did something

    def test_the_scene_says_where_the_player_is(self):
        """2026-12-16: the story went to the bar, map and status line stayed at the safehouse."""
        where = lambda: rpgpaths.load_json(rpgpaths.STATE_PATH)["location"]  # noqa: E731
        arrived = lambda: rpgpaths.load_json(rpgpaths.LATEST_SCENE_PATH)["arrived"]  # noqa: E731  only then it gets a picture
        self.turn_after("Los", "[Narrator]: Regen am Fenster.\nAT: Safehouse")
        self.assertTrue(arrived())
        self.turn_after("Warten", "[Narrator]: Nichts geschieht in dieser Nacht.\nAT: Safehouse")
        self.assertFalse(arrived())
        ask = " ".join(self.engine.scene_format())
        self.assertIn("AT = Safehouse or Bar 'Datenfluss' or Kiosk 24/7 or Ripperdoc 'Zweite Haut', copied exactly", ask)
        self.assertIn("Hinterhofklinik 'Nadel'", ask)  # next to a known place, the story may lead there
        self.assertNotIn("Containerhafen", ask)
        self.assertIn("AT:", ask)
        self.run_engine("act", "Zur Bar")
        for scene in ("[Narrator]: Die Bar liegt vor dir, rotes Licht.\nAT: Bar 'Datenfluss'\nPLACE: smoky bar, neon",
                      "[Narrator]: Die Bar liegt vor dir, rotes Licht überall.\nAT: Bar 'Datenfluss'"):  # once more, corrected
            self.assertIn("Bar 'Datenfluss'", texts(self.turn(scene)["status"]))
            self.assertTrue(arrived())
        self.assertEqual(where()["node"], "datenfluss")
        tick = rpgpaths.load_json(rpgpaths.STATE_PATH)["world_tick"]
        for n, at in enumerate(("Bar 'Datenfluss'", "Hinterhof der Bar", "Bar 'Datenfluss'")):  # inside or near it
            self.turn_after(f"Weiter {n}", f"[Narrator]: Szene bei {at}, {n} {at[::-1]}.\nAT: {at}")
            self.assertFalse(arrived(), at)
            self.assertIn(at, where()["name"])
        self.assertEqual(rpgpaths.load_json(rpgpaths.STATE_PATH)["world_tick"], tick)
        self.turn_after("Zurück", "[Narrator]: Wieder daheim, endlich trocken.\n**AT:** Safehouse – Sektor 1")
        self.assertTrue(arrived())
        self.turn_after("Essen", "[Narrator]: Kalte Nudeln aus dem Automaten.")  # AT forgotten
        self.assertEqual((where()["node"], arrived()), ("safehouse", False))
        self.assertNotIn("AT:", rpgpaths.load_json(rpgpaths.LATEST_SCENE_PATH)["text"])

    def test_using_happens_in_the_same_call_and_only_once(self):
        self.turn("[Narrator]: Regen.")
        self.change(hp=1)
        with mock.patch("random.randint", return_value=3):
            out = self.run_engine("act", "--use", "Stimpack")
            for want in ("PLAYER ACTION: use Stimpack", "booked already", "USED Stimpack"):
                self.assertIn(want, out)
            after = rpgpaths.load_json(rpgpaths.STATE_PATH)["player"]
            self.assertGreater(after["hp"], 1)
            self.assertIn("USED Stimpack (1 left)" if "1 left" in out else "USED Stimpack", self.run_engine("act", "--use", "Stimpack"))  # the same answer, nothing used again
            self.turn("[Narrator]: Besser.\nDO: item use \"Stimpack\"")  # the GM books it once more
        self.assertEqual(rpgpaths.load_json(rpgpaths.STATE_PATH)["player"], after)

    def test_unfilled_placeholders_change_nothing(self):
        before = rpgpaths.load_json(rpgpaths.STATE_PATH)
        self.turn("[Narrator]: Regen.\nAT: <where the player is at the end of this scene>\nDO: damage <dice> | item add <name> | <what this scene changes>")
        self.assertEqual(rpgpaths.load_json(rpgpaths.STATE_PATH), before)

    def test_act_tells_the_story_from_the_files(self):
        """Facts never depend on the model's memory: every request knows as much as the last one."""
        self.turn("[Narrator]: Regen über Sektor 3.\nDO: contact \"V\" \"will den Chip\" | condition add fiebrig\nLOG: V hat angerufen.")
        out = self.run_engine("act", "Los")
        for want in ("V hat angerufen.", "Regen über Sektor 3.", "V: will den Chip", "conditions: fiebrig", "Stimpack"):
            self.assertIn(want, out)
        rpgpaths.save_json(rpgpaths.STATE_PATH, full_state())
        self.turn("[Narrator]: " + "Wort " * 900 + "Ende.")
        out = self.run_engine("act", "Weiter")
        self.assertIn("Last scene: … Wort", out)
        self.assertIn("Ende.", out)
        self.assertLess(len(out), 7000)
        st = full_state()
        st["pending_events"] = ["Drohne " * 99] * 70
        st["contacts"] = {f"P{i}": "x" * 999 for i in range(99)}
        st["quests"] = [{"title": f"Q{i}", "notes": "x" * 999, "status": "active"} for i in range(99)]
        rpgpaths.save_json(rpgpaths.STATE_PATH, st)
        out = self.run_engine("act", "Und weiter")
        self.assertLess(len(out), 14500)  # a long game costs no more than a short one
        for want in ("PLAYER ACTION: Und weiter", "P98", "Q98"):
            self.assertIn(want, out)

    def test_conditions(self):
        self.assertIn("ADD: broken arm. Now: broken arm", self.run_engine("condition", "add", "broken", "arm"))
        self.assertIn("unchanged", self.run_engine("condition", "add", "Broken arm"))
        self.assertIn("Now: none", self.run_engine("condition", "remove", "arm"))
        self.assertIn("unchanged", self.run_engine("condition", "remove", "arm"))

    def test_act_opens_the_turn_and_the_scene_closes_it(self):
        out = self.run_engine("act", "Den Chip nehmen")
        for want in ("PLAYER ACTION: Den Chip nehmen", 'Vex, known as "Glitch" (Hacker)'):
            self.assertIn(want, out)
        self.assertTrue(os.path.exists(rpgpaths.OPEN_TURN_PATH))
        self.turn("[Narrator]: Der Chip ist warm.")
        self.assertFalse(os.path.exists(rpgpaths.OPEN_TURN_PATH))

    def test_the_player_sees_every_roll_and_never_hears_it(self):
        latest = lambda ui: texts(ui["chat"][-1])  # noqa: E731
        dice = lambda *n: mock.patch("random.randint", side_effect=list(n))  # noqa: E731
        self.run_engine("act", "Hacken")
        with dice(3, 5):
            out = self.run_engine("check", "Hacken", "13")
        self.assertIn("no numbers in the scene", out)
        total = re.search(r"→ (\d+)", out)[1]
        ui = self.turn("[Narrator]: Das Schloss summt.\nACTIONS: Weiter")
        self.assertRegex(latest(ui), r"🎲 Hacken: (Erfolg|Fehlschlag)")
        self.assertIn("2W6 (3 und 5)", latest(ui))
        self.assertIn(f"= {total} · nötig: 13", latest(ui))
        self.assertEqual(ui["chat"][-1]["ui"][0]["type"], "alert")  # above the story
        self.assertEqual(rpgpaths.load_json(rpgpaths.LATEST_SCENE_PATH)["text"], "[Narrator]: Das Schloss summt.")  # all the voices get
        self.assertIn("🎲", latest(self.turn("[Narrator]: Das Schloss summt laut.\nACTIONS: Weiter")))  # only corrected
        self.assertNotIn("🎲", latest(self.turn_after("Weiter", "[Narrator]: Dahinter liegt ein leerer Gang voller Staub.")))
        with dice(6, 6, 4, 2):  # outside of a turn: for the next scene
            with mock.patch.object(self.engine, "roll", return_value=(4, "x")):
                self.run_engine("attack")
        ui = self.turn("[Narrator]: Ein Schuss, dann Stille über dem Hof.")
        self.assertIn("Kritischer Erfolg", latest(ui))
        self.assertIn("8 Schaden", latest(ui))
        self.run_engine("act", "Reden")
        for _ in range(9):
            self.run_engine("check", "PRES", "10")
        ui = self.turn("[Narrator]: Er hört dir zu und nickt am Ende.")
        self.assertEqual(sum("🎲" in (n.get("title") or "") for n in each(ui["chat"][-1], "alert")), hud.MAX_ROLLS)
        self.assertIn("Präsenz", latest(ui))
        with open(rpgpaths.HISTORY_PATH, encoding="utf-8") as f:
            *older, newest = f.read().splitlines()
        for junk in ([{"on": 5}], ["x"], 7):  # never at the price of the scene
            with open(rpgpaths.HISTORY_PATH, "w", encoding="utf-8") as f:
                f.write("\n".join([*older, json.dumps(json.loads(newest) | {"rolls": junk})]) + "\n")
            self.assertIn("Er hört dir zu", latest(page()))

    def test_a_button_shows_its_chance_and_the_script_rolls(self):
        """The GM names only skill and difficulty; chance, dice and the result come from the script, in one command."""
        load = lambda p: rpgpaths.load_dict(p)  # noqa: E731
        ui = self.turn("[Narrator]: Die Drohne sucht dich.\nACTIONS: Drohne hacken [Hacking 13] | Leise gehen (Schleichen DV 10) | "
                       "Schießen [attack 18] | Warten [leise]")
        labels = list(commands(ui["buttons"]))
        self.assertEqual([x.split(" · ")[0] for x in labels], ["Drohne hacken", "Leise gehen", "Schießen", "Warten [leise]", "🍀 Glück einsetzen (3/3)"])
        self.assertRegex(labels[0], " · [🟢🟡🔴] Hacken$")
        self.assertRegex(labels[1], " · [🟢🟡🔴] Schleichen$")
        self.assertRegex(labels[2], " · 🔴 Schießen$")
        self.assertEqual(commands(ui)[labels[0]], ["act", "--pick", "Drohne hacken"])  # the mark is not part of the command
        self.assertIn("🟢", ui["buttons"][-1]["value"])  # what the colours mean
        with mock.patch("random.randint", side_effect=[1, 1]):
            out = self.run_engine("act", "--pick", "Drohne hacken")
        self.assertRegex(out, r"ROLLED for this action: CHECK Hacking .*CRITICAL FAILURE")
        for again in (("act", "--pick", "Drohne hacken"), ("check", "Hacken", "10")):  # no second try until it fits
            self.assertIn("CRITICAL FAILURE", self.run_engine(*again))
        self.assertEqual(len(load(rpgpaths.OPEN_TURN_PATH)["rolls"]), 1)
        self.assertIn("🎲 Hacken: Kritischer Fehlschlag", texts(self.turn("[Narrator]: Alarm!\nACTIONS: Auf sie schießen [Shooting 10] | Weg")))
        self.change(equipped={"weapon": "Pistole"}, inventory=[{"name": "Pistole", "skill": "Shooting", "damage": "1d6"}])
        with mock.patch("random.randint", side_effect=[6, 6, 4, 3]):
            self.assertIn("HIT with Pistole", self.run_engine("act", "auf sie schießen"))  # typed, the same words
        self.assertIn("7 Schaden", texts(self.turn("[Narrator]: Sie stürzt ab.\nACTIONS: Weiter [<skill> <DV>] | Hacken [Hacking]")))
        self.assertNotIn("ROLLED", self.run_engine("act", "--pick", "Weiter"))  # no check named: the GM decides as before
        self.assertEqual([a.get("check") for a in load(rpgpaths.LATEST_SCENE_PATH)["actions"]], [None, ["Hacking", 10]])
        self.turn('[Narrator]: Sie wartet.\nACTIONS: Gehen | "Dafür bezahle ich dich, Juna." [Liebe 10] DO LOG')  # no such skill, and the next lines ran in
        self.assertEqual([(a["label"], a.get("check")) for a in load(rpgpaths.LATEST_SCENE_PATH)["actions"]],
                         [("Gehen", None), ('"Dafür bezahle ich dich, Juna."', None)])

    def test_the_chance_is_the_one_of_the_dice(self):
        engine = sys.modules["engine"]
        p = {"stats": {"TECH": 2}, "skills": {"Hacking": 2}, "hp": 9, "max_hp": 10}
        hits = sum(d1 == d2 == 6 or (d1, d2) != (1, 1) and d1 + d2 + 4 >= 13 for d1 in range(1, 7) for d2 in range(1, 7))
        self.assertEqual(engine.chance(p, "Hacking", 13), ("Hacking", hits / 36))
        self.assertAlmostEqual(engine.chance(p, "Hacking", 99)[1], 1 / 36)  # a double six always works
        self.assertAlmostEqual(engine.chance(p, "TECH", 0)[1], 35 / 36)     # a double one never does

    def test_damaged_turn_files_cost_no_scene(self):
        for junk in ("[1, 2]", '"x"', "null", "{", ""):
            for f in (rpgpaths.LATEST_SCENE_PATH, rpgpaths.OPEN_TURN_PATH):
                with open(f, "w", encoding="utf-8") as out:
                    out.write(junk)
            self.assertIn("PLAYER ACTION: Warten", self.run_engine("act", "--pick", "Warten"))
            with open(rpgpaths.OPEN_TURN_PATH, "w", encoding="utf-8") as out:
                out.write(junk)
            page()
            self.turn(f"[Narrator]: Regen {junk!r}.")
            self.assertIn("Regen", rpgpaths.load_json(rpgpaths.LATEST_SCENE_PATH)["text"])

    def test_acting_ends_the_pause(self):
        self.run_engine("pause")
        out = self.run_engine("act", "Los")
        self.assertNotIn("PAUSED", out)
        self.assertFalse(rpgpaths.load_json(rpgpaths.STATE_PATH)["paused"])

    def test_act_without_a_character_leads_to_the_form(self):
        self.run_engine("newgame")
        out = self.run_engine("act", "Los")
        self.assertIn("NO CHARACTER YET", out)



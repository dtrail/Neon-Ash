"""A speech server of one's own: the answers of the usual ones, over a real connection."""
import array
import json
import shutil
import os
import struct
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from client import Client  # noqa: E402

import providers  # noqa: E402
import rpgpaths  # noqa: E402
import server  # noqa: E402
import speech  # noqa: E402


def wav(samples=2400, rate=24000, kind=1, bits=16, channels=1, size=None):
    body = {(1, 16): b"\x00\x40", (1, 24): b"\x00\x00\x40", (1, 32): b"\x00\x00\x00\x40", (3, 32): struct.pack("<f", 0.5)}[kind, bits] * channels * samples
    step = bits // 8 * channels
    return struct.pack("<4sI8sIHHIIHH4sI", b"RIFF", 36 + len(body), b"WAVEfmt ", 16, kind, channels, rate, rate * step, step, bits,
                       b"data", len(body) if size is None else size) + body


class Fake(BaseHTTPRequestHandler):
    lists, sound, refuse, asked, key = {}, wav(), None, [], ""

    def log_message(self, *a):
        pass

    def answer(self, code, body):
        body = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if Fake.key and self.headers.get("Authorization") != f"Bearer {Fake.key}":
            return self.answer(401, {"detail": "no key"})
        self.answer(*((200, Fake.lists[self.path]) if self.path in Fake.lists else (404, {"detail": "Not Found"})))

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        Fake.asked.append((self.path, body, self.headers.get("Authorization")))
        wrong = Fake.refuse and Fake.refuse(body)
        self.answer(*((400, {"detail": wrong}) if wrong else (200, Fake.sound)))


class SpeechServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.http = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=cls.http.serve_forever, daemon=True).start()
        cls.host = f"127.0.0.1:{cls.http.server_port}"
        cls.client = Client()

    @classmethod
    def tearDownClass(cls):
        cls.http.shutdown()
        cls.http.server_close()

    def setUp(self):
        Fake.lists, Fake.sound, Fake.refuse, Fake.asked, Fake.key = {}, wav(), None, [], ""
        os.makedirs(rpgpaths.SAVE_DIR, exist_ok=True)  # other tests clear it away
        self.before = {p: rpgpaths.load_json(p) for p in (rpgpaths.STATE_PATH, server.SETTINGS_PATH, server.CHARACTERS_PATH)}
        rpgpaths.save_json(rpgpaths.STATE_PATH, {"language": "de", "character_created": True, "player": {"name": "Vex", "gender": "männlich"}})
        rpgpaths.save_json(rpgpaths.LATEST_SCENE_PATH, {"id": "2", "text": '[Erzähler]: Regen.\n[Mira|w]: "Hallo."\n[Bolt|m]: "Weg da."'})
        rpgpaths.save_json(server.SETTINGS_PATH, {"voice_narrator": True})  # the whole scene
        shutil.rmtree(rpgpaths.VOICED_DIR, ignore_errors=True)  # every test makes its own recording
        rpgpaths.save_json(server.CHARACTERS_PATH, {k: dict(v) for k, v in server.SEED_CHARACTERS.items()})
        self.post("settings", speech_url=self.host)

    def tearDown(self):
        for path, data in self.before.items():
            rpgpaths.save_json(path, data) if data is not None else os.path.exists(path) and os.unlink(path)

    def post(self, path, **body):
        return self.client.post(f"/api/{path}", json=body)

    def scene(self):
        return self.post("tts_scene", engine="server")

    def stored(self):
        return rpgpaths.load_json(server.SETTINGS_PATH)

    def test_chatterbox(self):
        Fake.lists = {"/v1/audio/voices": {"status": "ok", "voices": ["Abigail.wav", "Elena.wav", "Adrian.wav", "Jordan.wav"]}}
        r = self.post("speech/voices")
        self.assertEqual(r.json()["voices"], {"Abigail.wav": "female", "Elena.wav": "female", "Adrian.wav": "male", "Jordan.wav": "unknown"})
        r = self.scene()
        self.assertEqual((r.status_code, r.content[:4]), (200, b"RIFF"), r.text[:200])
        bodies = [b for _, b, _ in Fake.asked]
        self.assertEqual([b["input"] for b in bodies], ["Regen.", "Hallo.", "Weg da."])
        self.assertEqual({b["voice"] for b in bodies[:2]}, {"Abigail.wav", "Elena.wav"})  # two women, two voices
        self.assertEqual((bodies[2]["voice"], bodies[0]["language"], bodies[0]["response_format"]), ("Adrian.wav", "de", "wav"))
        self.assertEqual(len(r.content), 44 + 3 * 2 * (2400 + 6000))
        self.assertEqual(r.headers["x-cues"], "0.0,0.3333,0.6667")

    def test_qwen_gets_the_name_of_the_language(self):
        Fake.lists = {"/v1/audio/voices": {"voices": [{"id": "Vivian", "name": "Vivian", "description": "x"}, {"id": "clone:Bär", "description": "Male voice"}],
                                           "languages": ["Auto", "german"]}}
        self.assertEqual(self.post("speech/voices").json()["voices"], {"Vivian": "female", "clone:Bär": "male"})
        self.assertEqual(self.scene().status_code, 200)
        self.assertEqual(Fake.asked[0][1]["language"], "german")
        self.assertEqual(speech.language({"speech_model": "Qwen/Qwen3-TTS"}, "de"), "German")
        self.assertIsNone(speech.language({"speech_languages": ["English"]}, "de"))

    def test_list_at_another_address_and_web_page_in_the_way(self):
        Fake.lists = {"/v1/voices": b"<html>hello</html>", "/voices": {"voices": [{"name": "anna", "language": "de"}], "count": 1}}
        self.assertEqual(self.post("speech/voices").json(), {"found": 1, "voices": {"anna": "female"}})

    def test_without_a_list_the_player_types_the_names(self):
        self.assertEqual(self.post("speech/voices").json(), {"found": 0, "voices": {}})
        self.assertIn("Stimmen", self.scene().json()["detail"])
        self.post("speech/voice", voice="onyx")
        self.assertEqual(self.post("speech/voice", voice="alloy", gender="female").json()["voices"], {"onyx": "male", "alloy": "female"})
        self.assertEqual(self.scene().status_code, 200)
        self.assertEqual(self.post("speech/voice", voice="onyx", gender="").json()["voices"], {"alloy": "female"})
        self.assertEqual(self.post("speech/voice", voice="onyx", gender="loud").status_code, 400)

    def test_what_the_player_set_survives_loading_again(self):
        Fake.lists = {"/v1/audio/voices": ["Jordan", "Emma"]}
        self.post("speech/voices")
        self.post("speech/voice", voice="Emma", gender="off")
        self.post("speech/voice", voice="mine.wav", gender="male")
        self.assertEqual(self.post("speech/voices").json()["voices"], {"Jordan": "unknown", "Emma": "off", "mine.wav": "male"})
        self.assertNotIn("Emma", speech.fitting("female", self.stored()))

    def test_a_server_that_refuses_the_language(self):
        Fake.refuse = lambda body: "Unrecognized request argument: language" if "language" in body else None
        self.post("speech/voice", voice="nova")
        self.assertEqual(self.scene().status_code, 200)
        self.assertEqual(["language" in b for _, b, _ in Fake.asked], [True, False, False, False])  # asked twice only once

    def test_the_reason_names_the_voice(self):
        Fake.refuse = lambda body: "Voice file not found"
        self.post("speech/voice", voice="gone.wav", gender="female")
        r = self.scene()
        self.assertEqual(r.status_code, 400)
        self.assertIn("Voice file not found", r.json()["detail"])
        self.assertIn("gone.wav", r.json()["detail"])

    def test_server_off(self):
        self.post("settings", speech_url="http://127.0.0.1:9/v1")
        r = self.post("speech/voices")
        self.assertEqual(r.status_code, 502)
        self.assertIn("antwortet nicht", r.json()["detail"])

    def test_the_key_stays_with_its_server(self):
        Fake.key, Fake.lists = "geheim", {"/v1/audio/voices": ["Emma"]}
        self.assertEqual(self.post("speech/voices").status_code, 401)
        self.post("settings", speech_key="geheim")
        self.assertEqual(self.post("speech/voices").json()["found"], 1)
        self.scene()
        self.assertEqual(Fake.asked[0][2], "Bearer geheim")
        shown = self.client.get("/api/settings").json()
        self.assertEqual((shown["speech_key"], "speech_key" in shown["stored_keys"]), ("", True))
        self.post("settings", speech_url=self.host + "/v1/", speech_key="")  # the same one, written differently
        self.assertEqual((self.stored()["speech_key"], len(self.stored()["speech_voices"])), ("geheim", 1))
        self.post("settings", audio_enabled=True)
        self.assertEqual(self.stored()["speech_key"], "geheim")
        self.post("settings", speech_url="http://192.168.0.7:8004", speech_key="")
        self.assertEqual((self.stored()["speech_key"], self.stored()["speech_voices"]), ("", {}))

    def test_everyone_keeps_their_voice(self):
        sett = {"speech_voices": {"a": "female", "b": "male", "c": "male"}}
        chars = {k: {"gender": g} for k, g in (("mira", "female"), ("bolt", "male"), ("rex", "male"), ("gm", "female"), ("it", "unknown"))}
        self.assertTrue(speech.cast(chars, sett))
        self.assertFalse(speech.cast(chars, sett))
        self.assertEqual({chars["bolt"]["speech_voice"], chars["rex"]["speech_voice"]}, {"b", "c"})
        before = {k: c["speech_voice"] for k, c in chars.items()}
        sett["speech_voices"] |= {"d": "female", "e": "male"}
        speech.cast(chars, sett)
        self.assertEqual({k: c["speech_voice"] for k, c in chars.items()}, before)
        sett["speech_voices"]["b"] = "female"  # corrected by the player: only who had it changes
        speech.cast(chars, sett)
        self.assertEqual({chars["bolt"]["speech_voice"], chars["rex"]["speech_voice"]}, {"c", "e"})
        self.assertFalse(speech.cast({"gm": {"gender": "female"}}, {}))

    def test_another_voice_for_one(self):
        for v in ("emma", "lucy"):
            self.post("speech/voice", voice=v)
        self.client.get("/api/characters")
        now = self.client.get("/api/characters").json()["gm"]["speech_voice"]
        self.post("characters/reset_voices", key="gm")
        self.assertEqual({now, self.client.get("/api/characters").json()["gm"]["speech_voice"]}, {"emma", "lucy"})

    def test_every_kind_of_wav(self):
        for kind, bits in ((1, 16), (1, 24), (1, 32), (3, 32)):
            for channels in (1, 2):
                pcm, rate = speech.wav_to_pcm(wav(100, 44100, kind, bits, channels))
                a = array.array("h", pcm)
                self.assertEqual((len(a), rate), (100, 44100), (kind, bits, channels))
                self.assertTrue(all(abs(x - 16384) < 3 for x in a), a[:3])
        for size in (0, 0xFFFFFFFF):  # streams don't know their length
            self.assertEqual(len(speech.wav_to_pcm(wav(100, size=size))[0]), 200)
        for broken in (b"", b"RIFF", b"hello, this is no sound at all", wav()[:30]):
            with self.assertRaises(providers.ProviderError):
                speech.wav_to_pcm(broken)
        self.assertEqual(len(speech.resample(speech.wav_to_pcm(wav(480, 48000))[0], 2)), 480)

    def test_mp3_although_wav_was_asked_for(self):
        Fake.sound = b"\xff\xfb\x90\x00" + bytes(100)
        self.post("speech/voice", voice="nova")
        r = self.scene()
        self.assertEqual((r.status_code, r.headers["content-type"], len(r.content)), (200, "audio/mpeg", 312))
        self.assertEqual(self.post("speech/try", voice="nova").status_code, 200)

    def test_addresses(self):
        for typed, url in {"192.168.0.5:8004": "http://192.168.0.5:8004/v1", "mein-pc:8880/v1/audio/speech": "http://mein-pc:8880/v1",
                           "http://localhost:4123/": "http://localhost:4123/v1", "api.openai.com/v1": "https://api.openai.com/v1",
                           "pc.local:1/api/v1/": "http://pc.local:1/api/v1", "": "", "ftp://x": "", "http://x:port": ""}.items():
            self.assertEqual(speech.clean_url(typed), url, typed)

    def test_guessed_genders(self):
        for name, gender in {"Abigail.wav": "female", "am_adam": "male", "bf_emma": "female", "Uncle_Fu": "male", "alloy": "unknown", "voice-7": "unknown"}.items():
            self.assertEqual(speech.guess(name), gender, name)
        self.assertEqual(speech.guess("Ryan", "Female voice"), "female")


if __name__ == "__main__":
    unittest.main()

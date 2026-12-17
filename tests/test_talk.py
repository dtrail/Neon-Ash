"""Who is with the player, talking to them, and the stage."""
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_world  # noqa: E402

import engine  # noqa: E402
import gm  # noqa: E402
import hud  # noqa: E402
import providers  # noqa: E402
import rpgpaths  # noqa: E402
import scene_tags  # noqa: E402
import server  # noqa: E402

MEET = """[Narrator]: Die Tür geht auf, Regen weht herein.
[V|m|kühl]: "Da bist du ja."
HERE: V, Mira (remote)
ACTIONS: Setzen | Gehen"""


class TalkTests(test_world.Base):
    def present(self):
        return [(x["name"], x["how"]) for x in self.state().get("present") or []]

    def test_who_is_there_is_kept_and_told(self):
        self.turn(MEET)
        self.assertEqual(self.present(), [("V", "here"), ("Mira", "call")])
        out = self.run_engine("act", "Ich setze mich")
        self.assertIn("With the player right now: V (face to face). Reachable from afar (radio, phone): Mira.", out)
        self.turn("[Narrator]: Der Stuhl knarrt, der Regen wird lauter.\nACTIONS: Gehen")  # line forgotten: they are still there
        self.assertEqual(self.present(), [("V", "here"), ("Mira", "call")])
        self.turn("[Narrator]: Du trittst hinaus in die Nacht und gehst.\nAT: Schwarzmarkt\nACTIONS: Weiter")  # forgotten on the way: left behind
        self.assertEqual(self.present(), [])
        self.assertIn("Nobody is with the player.", self.run_engine("act", "Weiter"))

    def test_sloppy_lines(self):
        for line, want in (("nobody", []), ("niemand.", []), ("Vex, V", [("V", "here")]), ("<who is with the player>", []), ("V (über Funk); Dr. No (am Tresen)", [("V", "call"), ("Dr. No", "here")]),
                           ("V, v, [V]", [("V", "here")]), ("-", []), (", ".join(f"P{i}" for i in range(20)), [(f"P{i}", "here") for i in range(8)])):
            self.turn(f"[Narrator]: Es ist still, {line} und der Regen fällt.\nHERE: {line}\nACTIONS: Weiter")
            self.assertEqual(self.present(), want, line)

    def test_words_in_quotes_are_speech(self):
        self.turn(MEET)
        out = self.run_engine("act", "\"Sag mal, V. Kennst du gute Händler?\"")
        self.assertIn('PLAYER ACTION: Vex says to V, who is right here: "Sag mal, V. Kennst du gute Händler?"', out)
        page = self.turn("[V|m|kühl]: \"Old Wu. Frag nach Sprit.\"\nACTIONS: \"Danke.\" | \"Wo ist er?\"")
        self.assertEqual((page["talk"], page["chat"][-1]["said"]["words"]), ("V", "Sag mal, V. Kennst du gute Händler?"))
        out = self.run_engine("act", "--pick", "\"Wo ist er?\"")  # a suggested answer goes to the same person
        self.assertIn("says to V", out)
        for known in ("THE CONVERSATION SO FAR", "Kennst du gute Händler", "Old Wu. Frag nach Sprit."):
            self.assertIn(known, out)
        for text in ('Ich rufe "Halt!" und renne', '"Nein!" Ich gehe. "Nie!"', '""'):
            self.assertIsNone(engine.speech(self.state(), [text]), text)
        self.assertEqual(engine.speech(self.state(), ["„Mira, hörst du mich?“"])["to"], "Mira")

    def test_addressed_and_the_form_of_a_conversation(self):
        self.turn(MEET)
        self.assertIn("over radio or phone", self.run_engine("act", "--say", "Mira", "Bist du da?"))
        lines, meaning = engine.scene_format()
        self.assertTrue(lines.startswith("[Mira|"))
        self.assertIn("CONVERSATION", meaning)
        page = self.turn('[Mira|f|müde]: "Immer."\nHERE: V, Mira (remote)\nACTIONS: "Gut."')
        self.assertEqual(page["talk"], "Mira")
        end = next(b for x, b in self.buttons(page["buttons"]).items() if x == "Gespräch beenden")
        self.run_engine(*end["cmd"])
        self.assertTrue(engine.scene_format()[0].startswith("[Narrator]"))
        self.assertIsNone(self.turn("[Narrator]: Das Rauschen im Ohr verstummt langsam.\nACTIONS: Weiter")["talk"])

    def test_nobody_to_talk_to(self):
        self.turn("[Narrator]: Du bist allein, nur der Regen redet.\nHERE: nobody\nACTIONS: Weiter")
        self.assertIn('Vex says aloud: "Hallo?"', self.run_engine("act", '"Hallo?"'))
        self.assertTrue(engine.scene_format()[0].startswith("[Narrator]"))

    def test_a_bold_answer_is_rolled(self):
        self.turn(MEET.replace("Setzen", '"Ich zahle später." [Persuasion 13]'))
        out = self.run_engine("act", "--pick", '"Ich zahle später."')
        self.assertIn("says to V", out)
        self.assertIn("ROLLED for this action: CHECK Persuasion", out)

    def test_the_stage_tells_one_thing_after_the_other(self):
        self.turn(MEET)
        self.run_engine("act", "--say", "V", "Na und?")
        lines = self.turn("[Narrator]: Er lacht.\nDann nicht mehr.\n[V|m|kalt]: \"Setz dich.\"\nHERE: V\nACTIONS: \"Nein.\"")["stage"]["lines"]
        self.assertEqual([x.get("text") for x in lines], ["Na und?", "Er lacht.", "Dann nicht mehr.", '"Setz dich."'])
        self.assertEqual((lines[0].get("me"), lines[3]["who"], [x.get("part") for x in lines]), (True, "V", [0, 1, 1, 2]))
        self.assertGreater(lines[2]["at"], 0)

    def test_the_player_has_a_voice(self):
        """2026-12-17: what the player says was never voiced. Only the words, never what they do."""
        self.assertEqual(scene_tags.own_words({"after": "Tür öffnen"}), "")
        self.assertEqual(scene_tags.own_words({"after": 'Ich ziele auf ihn und frage "wer schickt euch?" Dann: „Rede!“'}), "wer schickt euch? Rede!")
        self.assertEqual(scene_tags.own_words({"after": "x", "said": {"words": "Na und?"}}), "Na und?")
        for words, heard in (("Ich suche Arbeit.", "Ich suche Arbeit."), ("Ich gebe ihm das Geld", ""), ("Ich setze mich neben V", ""), ("Ich gebe dir das Geld", "Ich gebe dir das Geld"),
                             ('Ich beuge mich vor. "Wer bist du?"', "Wer bist du?"), ("*lehnt sich vor* Wer bist du?", "Wer bist du?"), ("*nickt*", ""), ("Was weißt du über ihn?", "Was weißt du über ihn?")):
            self.assertEqual(scene_tags.own_words({"after": f'A says to V: "{words}"', "said": {"to": "V", "words": words}}), heard, words)
        for action, heard in (('Ich gehe in die Bar "Datenfluss"', ""), ('Ich rufe "Halt" und ziele', "Halt"), ('Ich sage zu ihm: "Geh"', "Geh"), ("Ich drücke ab und ziele auf den Kopf", ""),
                              ('Den Stick "Kurogane 7" einstecken und gehen', "")):
            self.assertEqual(scene_tags.own_words({"after": action}), heard, action)
        self.turn(MEET)
        self.run_engine("act", "--say", "V", "Na und?")
        lines = self.turn("[Narrator]: Er lacht.\n[V|m|kalt]: \"Setz dich.\"\nHERE: V\nACTIONS: \"Nein.\"")["stage"]["lines"]
        heard = []
        rpgpaths.save_json(rpgpaths.SETTINGS_PATH, {})
        self.addCleanup(os.remove, rpgpaths.SETTINGS_PATH)
        with mock.patch.object(server, "synthesize_segments", lambda segs, *a: heard.extend(segs) or (b"x", "audio/wav")):
            server.api_tts_scene({"engine": "edge"})
        name = self.state()["player"]["name"]
        self.assertEqual([(s[1], s[4]) for s in heard], [(name, "Na und?"), ("Narrator", "Er lacht."), ("V", '"Setz dich."')])
        self.assertEqual([x["part"] for x in lines], [0, 1, 2])  # the stage counts like the voices

    def test_voice_cues(self):
        segs = [("gm", "Narrator", "", "", "aaaa"), ("v", "V", "", "", "…"), ("v", "V", "", "", "aaaaaaaaaaaa")]
        self.assertEqual(server.cues(segs, []), [0, 0.25, 0.25])
        self.assertEqual(server.cues(segs, [100, 100]), [0, 0.5, 0.5])

    def test_a_face_without_description_is_asked_for_and_painted_anew(self):
        self.turn(MEET)
        rpgpaths.save_json(rpgpaths.SETTINGS_PATH, {"images_enabled": True, "image_engine": "pollinations"})
        self.addCleanup(os.remove, rpgpaths.SETTINGS_PATH)
        self.assertIn("still missing for: V, Mira", engine.scene_format()[1])
        sett = rpgpaths.load_dict(rpgpaths.SETTINGS_PATH)
        with mock.patch.object(providers, "enqueue"):
            item = hud.portrait_item("V", ["V", "m", "kühl"])
            iid = providers.register(item["kind"], item["key"], item["prompt"], sett, item["rough"])
            with open(providers.image_path(iid), "wb") as f:
                f.write(b"old")
            self.turn("[V|m|kühl]: \"Schau mich nicht so an, Kleiner.\"\nHERE: V\nLOOK: V=tall man around forty, shaved head, grey coat\nACTIONS: Weiter")
            item = hud.portrait_item("V", ["V", "m", "kühl"])
            providers.register(item["kind"], item["key"], item["prompt"], sett, item["rough"])
            self.assertFalse(os.path.exists(providers.image_path(iid)))
            with open(providers.image_path(iid), "wb") as f:
                f.write(b"new")
            providers.register(item["kind"], item["key"], item["prompt"] + ", older", sett, False)
            self.assertTrue(os.path.exists(providers.image_path(iid)))  # described once: the face stays
        self.assertNotIn("V", hud.without_look(self.state(), ["V"]))


class TalkTurnTests(test_world.GeneratorTests):
    def test_idea_to_first_scene(self):
        """Instead of the inherited ones: a short answer is a whole scene in a conversation."""
        gm.GOODS_TRIES = 0
        self.turn(MEET)
        self.provider.script[:] = ['[V|m|kalt]: "Nein."\nHERE: V\nACTIONS: "Warum?" | "Schade."']
        with mock.patch.object(gm, "start", side_effect=lambda args, sett: gm.Turn(args)) as start:
            self.client.post("/api/play", json={"text": "Hilfst du mir?", "to": "V"})
        self.assertEqual(start.call_args[0][0], ["--say", "V", "Hilfst du mir?"])
        end = gm.start(["--say", "V", "Hilfst du mir?"], self.sett, background=False).state()
        self.assertEqual((end["error"], end["said"]["to"]), ("", "V"))
        self.assertIn("do these words lie", json.dumps(self.provider.seen[-1]["messages"]))
        self.assertEqual(self.page()["chat"][-1]["said"]["words"], "Hilfst du mir?")

    test_repair_next_model_and_failure = test_goods_come_after_a_scene_and_never_into_another_game = test_an_idea_is_needed = None


if __name__ == "__main__":
    unittest.main()

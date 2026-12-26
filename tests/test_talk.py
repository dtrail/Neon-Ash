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
import turn  # noqa: E402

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

    def test_only_who_can_answer_can_be_spoken_to(self):
        for line, want in (("Enforcer, drone overhead", ["Enforcer"]), ("Überwachungsdrohne, V", ["V"]), ("cameras on the wall", []), ("guard at the door, Drone pilot", ["guard at the door", "Drone pilot"]),
                           ("Shadow", ["Shadow"])):
            self.turn(f"[Narrator]: Es ist still, {line} und der Regen fällt.\nHERE: {line}\nACTIONS: Weiter")
            self.assertEqual([n for n, _ in self.present()], want, line)
        self.turn('[Narrator]: Etwas surrt heran und bleibt in der Luft stehen.\n[Drohne|w|blechern]: "Ausweis."\nHERE: Drohne\nACTIONS: Weiter')
        self.assertEqual(self.present(), [("Drohne", "here")])  # it has a voice

    def test_nobody_speaks_for_the_player(self):
        me = {"name": "Vic Mora", "handle": "Ghost"}
        for tag in ("You", "Du", "Player", 'Vic "Ghost" Mora', "ghost", "Ghost (you)"):
            self.assertEqual(scene_tags.without(f'[Narrator]: Rain.\n[{tag}|m|calm]: "Mine."\n[Vex|m|dry]: "His."', me), '[Narrator]: Rain.\n\n[Vex|m|dry]: "His."', tag)
        self.assertIn("Hers", scene_tags.without('[Narrator]: Rain.\n[Ana Mora|f|calm]: "Hers."', me))
        for told, left in (('Rain falls. "Back off," you growl, raising the pistol. The guard laughs.', "Rain falls. The guard laughs."),
                           ('Er dreht sich um. „Lass das“, sagst du leise. Er nickt.', "Er dreht sich um. Er nickt."),
                           ('He waits. You say: "I have the chip." He nods.', "He waits. He nods."),
                           ('"Who are you?" you ask. "Nobody," he says.', '"Nobody," he says.'),
                           ('"Not today," Ghost mutters, "maybe never." Silence.', "Silence.")):
            self.assertEqual(scene_tags.without("[Narrator]: " + told, me), "[Narrator]: " + left)
        self.assertIn("Sister", scene_tags.without('[Narrator]: Rain.\n[Mora|m|calm]: "Sister, sit down."', me))  # the father
        for told, left in (('"Back off," you growl, and the guard sneers: "Make me."', 'The guard sneers: "Make me."'),
                           ('"Back off," you growl, "or else." The guard sneers: "Make me."', 'The guard sneers: "Make me."'),
                           ('"Back off," you growl. "Never," he says. "No," you say.', '"Never," he says.')):
            self.assertEqual(scene_tags.without("[Narrator]: " + told, me), "[Narrator]: " + left)
        for stays in ('You ask about the job, and Juna answers: "Two hundred, no more."', 'Du fragst nach dem Job, und Juna antwortet: „Zweihundert.“', '"Get down," says Ghost\'s brother.',
                      'You call Juna and she says: "Not now."',
                      '"Watch out!" You call the elevator.', '"Come in," he tells you. You step inside.', 'You hear laughter: "Ha!"', 'The sign says "Closed". You ask yourself why.',
                      '"Ghost," she whispers. "You came."', 'Er fragt dich: „Und du?“ Du schweigst.'):
            self.assertEqual(scene_tags.without("[Narrator]: " + stays, me), "[Narrator]: " + stays)

    def test_what_is_handed_over_is_there_at_once(self):
        """The model tells it and forgets to write it down."""
        def things(text, **turn_):
            if turn_:
                rpgpaths.save_json(rpgpaths.OPEN_TURN_PATH, {"action": "x", "did": []} | turn_)
            turn.finish(text + "\nACTIONS: A | B")
            if os.path.exists(rpgpaths.OPEN_TURN_PATH):
                os.remove(rpgpaths.OPEN_TURN_PATH)
            return [(x["name"], x.get("qty", 1)) for x in engine.load_state()["player"]["inventory"]]
        me = engine.load_state()["player"]["name"].split()[0]
        old = things("[Narrator]: Juna wartet am Tresen.")
        self.assertEqual(things(f"[Narrator]: Juna slides a microchip across the wet table toward {me}, her fingernail tapping it."), old + [("Microchip", 1)])
        self.assertEqual(things("[Narrator]: Der Regen fällt auf die Straße.\nDO: item add \"Encrypted microchip\" | weather rain"), old + [("Microchip", 1)])  # written down a turn late
        self.assertEqual(engine.load_state()["weather"]["kind"], "rain")
        old = things("[Narrator]: Juna drückt dir einen kleinen Schlüssel in die Hand.\nDO: item add \"Schlüssel\"")
        self.assertEqual(old[-1], ("Schlüssel", 1))  # both: once
        for nothing in ('Juna hands you a coffee.', 'Juna gives you a long look.', f'{me} hands Juna a cable.', 'Juna wirft dir einen Blick zu.', 'Juna sets a datapad down on the counter.',
                        'Juna slides a scanner toward you.\n[Juna|f|calm]: "Eighty credits."', 'Juna would hand you a scanner.', 'If you agree, Juna gives you a scanner.', 'Juna hands you a stimpack.'):
            self.assertEqual(things("[Narrator]: " + nothing), old, nothing)
        self.assertEqual(things("[Narrator]: Juna hands you a scanner.", rolls=[{"on": "Charm", "ok": False}]), old)

    def test_every_trouble_once(self):
        for x in ("pistol grip loose", "Pistol grip loose.", "pistol grip is loose", "loose pistol grip"):
            self.run_engine("condition", "add", x)
        self.assertEqual(self.state()["player"]["conditions"], ["pistol grip loose"])
        self.run_engine("condition", "add", "pistol jammed")
        st = self.state()
        st["player"]["conditions"] += ["Pistol grip loose."]  # a save from before
        rpgpaths.save_json(rpgpaths.STATE_PATH, st)
        self.turn("[Narrator]: Der Regen fällt weiter auf die leere Straße.\nACTIONS: Weiter")
        self.assertEqual(self.state()["player"]["conditions"], ["pistol grip loose", "pistol jammed"])
        self.run_engine("condition", "remove", "loose pistol grip")
        self.assertEqual(self.state()["player"]["conditions"], ["pistol jammed"])

    def test_sloppy_lines(self):
        for line, want in (("nobody", []), ("niemand.", []), ("Vex, V", [("V", "here")]), ("<who is with the player>", []), ("V (über Funk); Dr. No (am Tresen)", [("V", "call"), ("Dr. No", "here")]),
                           ("Varga (standing close, arms crossed)", [("Varga", "here")]),
                           ("Varga, arms crossed", [("Varga", "here")]), ("Varga – eyes on the door, V (remote, over the radio)", [("Varga", "here"), ("V", "call")]),
                           ("Varga (eyes on the wall screen), Mr. Hand", [("Varga", "here"), ("Mr. Hand", "here")]), ("Varga (leaning on the bar", [("Varga", "here")]),
                           ("V, v, [V]", [("V", "here")]), ("-", []), (", ".join(f"P{i}" for i in range(20)), [(f"P{i}", "here") for i in range(8)])):
            self.turn(f"[Narrator]: Es ist still, {line} und der Regen fällt.\nHERE: {line}\nACTIONS: Weiter")
            self.assertEqual(self.present(), want, line)

    def test_a_save_with_half_a_bracket_is_mended(self):
        rpgpaths.save_json(rpgpaths.STATE_PATH, self.state() | {"present": [{"name": "Varga (standing close", "how": "here"}, {"name": "arms crossed)", "how": "here"}, {"name": "Dr. No", "how": "call"}]})
        self.assertEqual([x["name"] for x in engine.people(self.state())], ["Varga", "Dr. No"])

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

    # --- 2026-12-17: after a fight, "do I have any friendly contacts in my deck?" ---
    ASKED = "Habe ich irgendwelche freundlichen Kontakte im Deck? Ich würde sonst mal jemanden anrufen und fragen, wie ich am besten zum Kiosk komme."

    def test_opponents_can_be_spoken_to_whatever_the_scene_says(self):
        self.turn("[Narrator]: Er zieht ein Messer und kommt näher.\nHERE: nobody\nDO: foe \"Konzernwache\" normal\nACTIONS: Weiter")
        page = self.page()
        self.assertEqual([(x["name"], x["foe"]) for x in page["people"]], [("Konzernwache", True)])
        self.assertIn("Opponents who are still there", engine.scene_format()[1])
        self.assertEqual(engine.speech(self.state(), ["--say", "Konzernwache", "Gib auf!"])["how"], "here")
        self.turn("[Narrator]: Die Wache lauert hinter dem Gitter und atmet schwer.\nHERE: Konzernwache\nACTIONS: Weiter")
        self.assertEqual(len(self.page()["people"]), 1)  # not twice

    def test_a_fight_nobody_is_left_in_ends(self):
        self.turn("[Narrator]: Er zieht ein Messer und kommt näher.\nDO: foe \"Konzernwache\" normal\nACTIONS: Weiter")
        self.turn("[Narrator]: Das Gitter fällt zu, du bist allein im Dunst.\nHERE: niemand\nACTIONS: Weiter")
        self.assertTrue(engine.foes(self.state()))  # once may be a slip
        page = self.turn("[Narrator]: Stille. Nur der Regen und das Summen der Rohre.\nHERE: niemand\nACTIONS: Weiter")
        self.assertFalse(engine.foes(self.state()))
        self.assertIn("Der Kampf ist vorbei", json.dumps(page["chat"][-1], ensure_ascii=False))

    def test_contacts_from_the_start(self):
        page = self.page()
        self.assertEqual(page["reach"], ["Juna", "Nilo"])
        out = self.run_engine("act", self.ASKED)
        self.assertIn("Nilo: Hacker aus alten Tagen", out)
        self.assertIn("never a roll", out)
        self.turn("[Narrator]: Du blätterst durch das Deck, zwei Namen leuchten auf.\nHERE: nobody\nACTIONS: [Hacking 11] Kontakt zu Deck-Bekannten aufnehmen | [Medizin 9] Wunde versorgen | Juna anrufen")
        options = rpgpaths.load_json(rpgpaths.LATEST_SCENE_PATH)["actions"]
        self.assertEqual([(x["label"], x.get("check")) for x in options], [
            ("Kontakt zu Deck-Bekannten aufnehmen", None), ("Wunde versorgen", ["Medicine", 9]), ("Juna anrufen", None)])
        out = self.run_engine("act", "--say", "Nilo", "Wie komme ich zum Kiosk?")
        self.assertIn('says to Nilo, over radio or phone: "Wie komme ich zum Kiosk?"', out)
        self.assertIn("The player talks to Nilo: Hacker aus alten Tagen", out)
        page = self.turn('[Nilo|m|hastig]: "Durch den Tunnel, dann links."\nHERE: Nilo\nACTIONS: "Danke."')
        self.assertEqual((self.present(), page["talk"], page["reach"]), ([("Nilo", "call")], "Nilo", ["Juna"]))  # "(remote)" was forgotten
        self.turn('[Narrator]: Die Verbindung bricht ab, ein Schuss fällt.\nDO: contact "Nilo" "erschossen"\nACTIONS: Weiter')
        self.assertEqual(engine.contacts(self.state())["Nilo"], "erschossen")

    def test_other_worlds_have_no_phone(self):
        with mock.patch.object(test_world.world, "current", return_value={"id": "sumpf", "name": "Sumpf"}):
            self.assertEqual((engine.contacts(self.state()), engine.reachable(self.state()), hud.assistant()["name"]), ({}, [], "Assistent"))

    def test_only_machines_need_no_roll_for_a_call(self):
        for text, sid, free in ((self.ASKED, "Hacking", True), ("Ich rufe Juna an", "Tech", True), ("Juna anrufen und anlügen", "Persuasion", False),
                                ("Den Anruf der Wache abfangen", "Hacking", False), ("Das Schloss knacken", "Security", False)):
            self.assertEqual(engine.harmless(text, sid), free, text)

    def test_own_messages_are_read_without_a_roll(self):
        import turn
        for text, free in (("Check messages on cyberdeck", True), ("Nachrichten auf dem Deck lesen", True), ("Ich checke meine Nachrichten", True), ("See what's in my inbox", True),
                           ("Read the message from Nilo", True), ("Nilo eine Nachricht schreiben", True), ("Read the guard's messages", False), ("Seine Nachrichten lesen", False),
                           ("Die Nachrichten der Wache lesen", False), ("Die verschlüsselte Nachricht öffnen", False), ("Decrypt the message", False),
                           ("Hack into the inbox", False), ("Read messages on the terminal", False), ("Hack the camera", False)):
            self.assertEqual(engine.harmless(text, "Hacking"), free, text)
        self.assertNotIn("check", turn.option("Check messages on cyberdeck [Hacking 10]"))
        self.assertFalse(engine.harmless("Nilo eine Nachricht schreiben und lügen", "Persuasion"))

    def test_a_question_moves_nobody(self):
        """The game master wrote AT: clinic, though the scene still took place in the sewer."""
        scene = "[Narrator]: Du klemmst in der düsteren Weite der Kanalisation, {}.\nAT: Hinterhofklinik 'Nadel'\nACTIONS: Weiter"
        where = lambda: self.state()["location"]["node"]  # noqa: E731
        self.run_engine("act", self.ASKED)
        self.turn(scene.format("das Deck summt"))
        self.assertEqual(where(), "safehouse")
        for n, words in enumerate(("Ich gehe zur Klinik", "Weiter", "Ich folge ihm")):
            self.setUp()
            self.run_engine("act", words)
            self.turn(scene.format(f"der Regen rauscht {n}"))
            self.assertEqual(where(), "clinic", words)
        self.setUp()
        self.run_engine("act", "Ich warte ab")
        self.turn("[Narrator]: Zwei Sanitäter tragen dich in die Klinik, es riecht nach Jod.\nAT: Hinterhofklinik 'Nadel'\nACTIONS: Weiter")
        self.assertEqual(where(), "clinic")  # the scene tells of it
        self.setUp()
        for n, now in ((1, "safehouse"), (2, "clinic")):  # told twice: the story is there
            self.run_engine("act", f"Ich warte ab {n}")
            self.turn(scene.format(f"Tropfen fallen {n * 7}"))
            self.assertEqual(where(), now)
        self.assertNotIn("slip", self.state())

    def test_a_correction_reaches_the_next_scene_only(self):
        self.run_engine("correct", "Der Spieler ist in der Kanalisation.")
        out = self.run_engine("act", "Weiter")
        self.assertIn("CORRECTION", out)
        self.assertIn("Der Spieler ist in der Kanalisation.", out)
        self.run_engine("correct", "Es regnet nicht.")  # while the scene is being written
        self.turn("[Narrator]: Das Wasser steht knöcheltief, es tropft von der Decke.\nACTIONS: Weiter")
        self.assertEqual(self.state()["corrections"], ["Es regnet nicht."])

    def test_the_facts_change_nothing(self):
        self.run_engine("event", "Eine Nachricht von Kurogane")
        before = self.state()
        out = self.run_engine("facts")
        for want in ("Skills: ", "Shooting 2", "Known places: Safehouse", "the player is here", "Juna"):
            self.assertIn(want, out)
        self.assertNotIn("Kurogane", out.split("Known places")[0])  # it has not happened for the player yet
        self.assertNotIn("Containerhafen", out.split("Known places")[1].split("\n")[0])
        self.assertEqual(self.state(), before)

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
        rpgpaths.save_json(rpgpaths.SETTINGS_PATH, {"voice_narrator": True})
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

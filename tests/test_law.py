"""Crimes, those who have seen them, and what the police make of it."""
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_ripperdoc  # noqa: E402
from test_ripperdoc import ALWAYS, NEVER, dice  # noqa: E402

import engine  # noqa: E402
import law  # noqa: E402
import police  # noqa: E402
import rpgpaths  # noqa: E402
import world  # noqa: E402

SEEN = mock.patch.object(law, "seen", return_value=True)


class WordTests(unittest.TestCase):
    def test_what_is_a_crime(self):
        for text, skill, want in (
                ("Steal the wallet", "Stealth", "theft"), ("Ich klaue ihm die Karte", "Stealth", "theft"), ("Rob the store", "Intimidation", "theft"), ("Pick the lock", "Security", "burglary"),
                ("Ich breche in das Lager ein", "Security", "burglary"), ("Ich breche die Tür auf", "Toughness", "burglary"), ("Break into the office", "Athletics", "burglary"),
                ("Hack the terminal", "Hacking", "hacking"), ("Ich zapfe das Terminal an", "Hacking", "hacking"), ("Disable the cameras", "Tech", "hacking"), ("Threaten the clerk", "Intimidation", "threat"),
                ("Ich bedrohe den Händler", "Intimidation", "threat"), ("Shoot the guard at the door", "Shooting", "assault"), ("Punch the man", "Melee", "assault"), ("Kill Dex by the window", "Shooting", "murder"),
                ("Ich bringe ihn um", "Melee", "murder"), ("Steal a bag on the train", "Stealth", "theft")):
            self.assertEqual(law.crime(text, skill, ["Dex"]), want, text)

    def test_and_what_is_none(self):
        for text, skill in (("Hack my own deck", "Hacking"), ("Read the crowd", "Perception"), ("Stare them down", "Intimidation"), ("Shoot the lock", "Shooting"), ("Spar with Juna", "Melee"), ("Crack a joke", "Persuasion"),
                            ("Kill the lights", "Tech"), ("Climb the wall", "Athletics"), ("Haggle about the stolen chip", "Persuasion"), ("Examine the hacked terminal", "Tech"), ("Ask who killed him", "Persuasion"),
                            ('Ich sage: "Ich klaue nie"', "Stealth"), ("Follow Rob to the store", "Stealth"), ("Repair the drone", "Tech"), ("Ich lenke sie mit der Drohne ab", "Persuasion"), ("Shoot the vending machine", "Shooting")):
            self.assertIsNone(law.crime(text, skill, ["Rob", "Juna"]), text)

    def test_a_world_has_its_own_laws(self):
        with mock.patch.object(world, "extra", lambda key: {"laws": {"hacking": 3, "theft": 0, "murder": "x", "threat": True}}.get(key)):
            self.assertEqual((law.weight("hacking"), law.weight("theft"), law.weight("murder"), law.weight("threat")), (3, 0, 3, 1))
            self.assertIsNone(law.crime("Steal the wallet", "Stealth"))

    def test_how_likely_it_is_seen(self):
        self.assertEqual((law.risk("market", "theft", False, None), law.risk("market", "theft", True, None)), (80, 40))
        self.assertLess(law.risk("market", "hacking", True, None), law.risk("market", "assault", True, None))
        self.assertEqual((law.risk("market", "theft", True, "crit"), law.risk("market", "theft", False, "fumble")), (0, 100))
        for place in ("gang", "home", "nature", "ruin", "danger", "blackdoc"):
            self.assertEqual(law.risk(place, "murder", False, "fumble"), 0, place)

    def test_the_police_forget_slowly(self):
        p = {}
        law.charge(p, "bar", 10, "theft", "assault")
        self.assertEqual((law.stars(p), p["wanted"]["for"]), (3, ["theft", "assault"]))
        self.assertFalse(law.fade(p, 57, 48))
        self.assertTrue(law.fade(p, 58, 48))
        self.assertEqual(law.stars(p), 2)
        self.assertTrue(law.fade(p, 300, 48))
        self.assertNotIn("wanted", p)
        for _ in range(4):
            law.charge(p, None, 0, "murder")
        self.assertEqual(law.stars(p), law.MOST)


class WitnessTests(test_ripperdoc.Base):
    def setUp(self):
        super().setUp()
        self.stand("kiosk")
        self.change(skills={"Stealth": 2, "Persuasion": 2, "Melee": 2}, cyberware=[], abilities=[])

    def steal(self, *faces, scene="Der Chip ist in deiner Tasche", extra="WITNESS: Alte Frau", here="Alte Frau", place="Kiosk 24/7"):
        self.turn("[Narrator]: Auf dem Tresen liegt ein Chip.\nAT: Kiosk 24/7\nHERE: nobody\nACTIONS: Den Chip klauen [Stealth 9] | Warten")
        with SEEN, dice(*(faces or (5, 5))):
            self.told = self.run_engine("act", "--pick", "Den Chip klauen")
        return self.scene(scene, extra, here, place)

    def scene(self, text, extra="", here="Alte Frau", place="Kiosk 24/7"):
        with NEVER:
            return self.turn(f"[Narrator]: {text}.\nAT: {place}\nHERE: {here}\n{extra}\nACTIONS: Weiter | Warten")

    def do(self, *args, faces=(5, 5), scene="Es ist still im Laden"):
        with mock.patch.object(law, "seen", return_value=False), dice(*faces):
            self.told = self.run_engine("act", *args)
        return self.scene(scene + f" ({args[-1]})")

    def test_a_stranger_gets_a_name_and_four_buttons(self):
        ui = self.steal()
        self.assertIn("SOMEBODY HAS SEEN IT: a stranger", self.told)
        self.assertEqual(law.witness(self.player())["name"], "Alte Frau")
        shown = json.dumps(ui, ensure_ascii=False)
        self.assertIn("Gegen das Gesetz: Diebstahl", shown)
        self.assertNotIn("WITNESS", shown)
        self.assertEqual([b["cmd"][2] for b in self.buttons(ui).values() if b.get("cmd", [])[:2] == ["act", "--witness"]], ["talk", "scare", "pay", "stop"])
        self.assertIn("A WITNESS: Alte Frau", self.run_engine("status"))
        self.assertEqual(law.stars(self.player()), 0)  # nobody has called yet

    def test_without_a_name_it_goes_on(self):
        self.steal(extra="", here="nobody")
        self.assertEqual(law.witness(self.player())["name"], "Zeuge")
        self.assertIn("Zeuge", [x["name"] for x in engine.present(self.state())])

    def test_nobody_has_seen_it(self):
        self.turn("[Narrator]: Ein Chip liegt da.\nAT: Kiosk 24/7\nHERE: nobody\nACTIONS: Den Chip klauen [Stealth 9] | Warten")
        with mock.patch.object(law, "seen", return_value=False), dice(5, 5):
            self.assertNotIn("A CRIME", self.run_engine("act", "--pick", "Den Chip klauen"))
        self.assertIn("Niemand hat es gesehen", json.dumps(self.scene("Er gehört dir"), ensure_ascii=False))
        self.assertIsNone(law.witness(self.player()))

    def test_four_ways_to_silence(self):
        for move, faces in (("talk", (6, 5)), ("scare", (6, 5)), ("pay", ()), ("stop", (6, 5))):
            with self.subTest(move):
                self.steal(scene=f"Der Chip für {move} ist weg")
                money = self.player()["credits"]
                ui = self.do("--witness", move, faces=faces)
                p = self.player()
                self.assertEqual((law.witness(p), law.stars(p), money - p["credits"]), (None, 0, 100 if move == "pay" else 0))
                self.assertIn("Alte Frau schweigt", json.dumps(ui, ensure_ascii=False))
        self.assertLess(self.player()["ties"]["Alte Frau"]["mood"], 0)  # was threatened

    def test_the_money_is_paid_once(self):
        self.steal()
        money = self.player()["credits"]
        self.run_engine("act", "--witness", "pay")
        self.scene("Sie nickt", "DO: credits -100")
        self.assertEqual(self.player()["credits"], money - 100)

    def test_it_goes_wrong(self):
        self.steal()
        ui = self.do("--witness", "stop", faces=(1, 2))
        p = self.player()
        self.assertEqual((law.witness(p), law.stars(p), p["wanted"]["for"]), (None, 3, ["theft", "assault"]))
        self.assertIn("Gesucht ★★★", json.dumps(ui, ensure_ascii=False))
        self.assertIn("🚨 ★★★", json.dumps(self.page(), ensure_ascii=False))

    def test_two_turns_then_they_call(self):
        self.steal()
        self.do("Ich schaue mir die Regale an")
        self.assertIsNotNone(law.witness(self.player()))
        ui = self.do("Ich lese die Zeitung")
        self.assertEqual((law.witness(self.player()), law.stars(self.player())), (None, 1))
        self.assertIn("Alte Frau hat die Polizei gerufen", json.dumps(ui, ensure_ascii=False))
        self.assertIn("been reported to the police", self.run_engine("status"))

    def test_whoever_leaves_is_reported(self):
        self.steal()
        with NEVER:
            self.go("bahnhof")
        self.assertEqual(law.stars(self.player()), 1)

    def test_typed_answers(self):
        self.steal()
        st = self.state()
        for text, want in (("Ich bitte die alte Frau, nichts zu sagen, ich rede ruhig mit ihr", "talk"), ("Ich drohe ihr", "scare"), ("Ich besteche sie", "pay"), ("Ich schlage sie nieder", "stop"), ("I bribe her", "pay"),
                           ("I grab the witness", "stop"), ("Ich kaufe ein Bier", None), ("Ich gehe zur Tür", None)):
            self.assertEqual(engine.witness_move(st, text), want, text)
        self.assertEqual(engine.witness_move(st, "Bitte, kein Wort.", {"to": "Alte Frau"}), "talk")
        self.assertIsNone(engine.witness_move(st, "Hallo!", {"to": "Juna"}))
        self.assertIsNone(engine.witness_move(st, "Schöner Tag heute.", {"to": ""}))
        self.assertIsNone(engine.witness_move(st, "Ich schicke die Drohne zu ihr"))

    def test_nobody_waits_for_days(self):
        self.change(wanted={"stars": 2, "for": ["theft"], "tick": 0, "node": "kiosk"})
        self.stand("bahnhof")
        self.assertNotIn("node", self.player()["wanted"])
        self.change(control={"node": "kiosk"})  # left over from a fight they have fled from
        with NEVER:
            self.go("kiosk")
        self.assertFalse(engine.controlled(self.state()))
        self.change(control={"node": "kiosk"}, shortcut=True)
        self.put(fight={"foes": [{"name": "X", "hp": 3, "max_hp": 3, "level": "weak"}]})
        self.run_engine("fight", "end")
        self.put(location={"node": "bahnhof", "name": "Magnetbahnhof"})  # by a way that is no arrival
        self.run_engine("act", "Ich atme durch")
        self.turn("[Narrator]: Alles ruhig.\nAT: Magnetbahnhof\nACTIONS: Weiter | Warten")
        self.assertNotIn("control", self.player())

    def test_an_officer_needs_nobody_to_call(self):
        self.turn("[Narrator]: Ein Polizist steht am Tresen, daneben ein Chip.\nAT: Kiosk 24/7\nHERE: Polizist\nACTIONS: Den Chip klauen [Stealth 9] | Warten")
        with SEEN, dice(1, 2):
            self.assertIn("CAUGHT IN THE ACT", self.run_engine("act", "--pick", "Den Chip klauen"))
        ui = self.scene("Er hebt die Hand", here="Polizist")
        self.assertTrue(engine.controlled(self.state()))
        self.assertIn("gesucht wegen Diebstahl", json.dumps(ui, ensure_ascii=False))

    def test_friends_keep_quiet(self):
        self.change(ties={"Juna": {"mood": 3}})
        self.turn("[Narrator]: Juna lehnt am Regal, da liegt ein Chip.\nAT: Kiosk 24/7\nHERE: Juna\nACTIONS: Den Chip klauen [Stealth 9] | Warten")
        with SEEN, ALWAYS, dice(5, 5):
            self.assertIn("a stranger", self.run_engine("act", "--pick", "Den Chip klauen"))

    def test_a_fight_is_no_crime(self):
        self.run_engine("act", "Ich warte")
        self.run_engine("foe", "Schläger", "normal")
        with SEEN, dice(6, 5):
            self.assertNotIn("A CRIME", self.run_engine("act", "Ich töte den Schläger"))
        self.assertIsNone(law.witness(self.player()))

    def test_one_who_is_wanted_pays_and_is_free(self):
        self.change(wanted={"stars": 2, "for": ["assault"], "tick": 0})
        with ALWAYS:
            ui = self.go("bahnhof")
        self.assertTrue(engine.controlled(self.state()))
        self.assertIn("gesucht wegen Körperverletzung", json.dumps(ui, ensure_ascii=False))
        self.assertIn("wanted for assault", self.run_engine("status"))
        money = self.player()["credits"]
        self.run_engine("act", "--law", "hold")
        self.assertEqual((money - self.player()["credits"], law.stars(self.player())), (300, 0))

    def test_too_poor_to_be_free(self):
        self.change(wanted={"stars": 4, "for": ["murder"], "tick": 0}, credits=100)
        with ALWAYS:
            self.go("bahnhof")
        self.run_engine("act", "--law", "hold")
        self.assertEqual((self.player()["credits"], law.stars(self.player())), (0, 2))

    def test_they_come_to_the_place_of_the_crime(self):
        self.steal()
        self.do("--witness", "talk", faces=(1, 2))
        self.put(patrol=None)
        self.assertEqual(self.player()["wanted"]["node"], "kiosk")
        self.run_engine("act", "Ich bleibe einfach hier")
        with ALWAYS:
            self.turn("[Narrator]: Sirenen.\nAT: Kiosk 24/7\nHERE: nobody\nACTIONS: Weiter | Warten")
        self.assertTrue(engine.controlled(self.state()))
        self.assertNotIn("node", self.player()["wanted"])

    def test_the_page_lists_the_law(self):
        page = json.dumps(self.page()["tabs"]["character"], ensure_ascii=False)
        self.assertIn("Diebstahl ★, Einbruch ★", page)
        self.assertIn("Die Polizei will nichts von dir", page)

    def test_a_failed_request_books_nothing_twice(self):
        self.steal()
        for _ in range(2):
            with mock.patch.object(law, "seen", return_value=True), dice(1, 2):
                self.run_engine("act", "--witness", "talk")
        self.assertEqual(law.stars(self.player()), 1)


if __name__ == "__main__":
    unittest.main()

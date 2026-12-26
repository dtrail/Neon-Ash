"""The cell: who gets in, how one gets out, and that it never is easy."""
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_ripperdoc  # noqa: E402
from test_ripperdoc import ALWAYS, NEVER, dice  # noqa: E402

import engine  # noqa: E402
import gm  # noqa: E402
import jail  # noqa: E402
import law  # noqa: E402
import police  # noqa: E402


class Base(test_ripperdoc.Base):
    def setUp(self):
        super().setUp()
        self.stand("kiosk")
        self.change(skills={s: 4 for s in engine.load_skills()}, cyberware=[], abilities=[], hp=10)

    def arrest(self, stars=2, credits=0):
        self.change(wanted={"stars": stars, "for": ["theft"], "tick": 0}, credits=credits)
        with ALWAYS:
            self.go("bahnhof")
        self.told = self.run_engine("act", "--law", "hold")
        return self.scene("Die Tür fällt ins Schloss")

    def scene(self, text, extra="", place="Magnetbahnhof", actions="Weiter | Warten"):
        with NEVER:
            return self.turn(f"[Narrator]: {text}.\nAT: {place}\nHERE: nobody\n{extra}\nACTIONS: {actions}")

    def do(self, *args, faces=(5, 5), text="Es riecht nach Rost"):
        with dice(*faces):
            self.told = self.run_engine("act", *args)
        return self.scene(f"{text} ({args[-1]})")

    def cell(self):
        return jail.of(self.player())

    def place(self):
        return self.state()["location"]["name"]


class JailTests(Base):
    def test_whoever_cannot_pay_sits(self):
        ui = self.arrest(2, credits=100)
        self.assertIn("ARRESTED", self.told)
        self.assertEqual((self.cell()["left"], self.player()["credits"], self.place()), (3, 100, "Zelle (Stadtpolizei)"))
        shown = json.dumps(ui, ensure_ascii=False)
        self.assertIn("Runden in der Zelle: 3", shown)
        self.assertIn("⛓ 3", shown)
        self.assertEqual([b["cmd"][-1] for b in self.buttons(ui).values() if b.get("cmd", [])[:2] == ["act", "--jail"]], ["crack", "slip", "talk", "bribe", "sit"])
        self.assertIn("THE PLAYER IS IN A CELL", self.run_engine("status"))

    def test_the_sentence_depends_on_the_crime(self):
        for stars, rounds in jail.TERM.items():
            self.assertEqual(jail.sentence({"wanted": {"stars": stars}}), rounds)
        self.assertFalse(police.arrests({"credits": 9000, "wanted": {"stars": 3}}))
        self.assertTrue(police.arrests({"credits": 9000, "wanted": {"stars": 4}}))  # money does not help any more
        self.assertFalse(police.arrests({"credits": 0}))  # a fine for hardware alone puts nobody behind bars

    def test_the_button_says_what_comes(self):
        self.change(wanted={"stars": 4, "for": ["murder"], "tick": 0})
        with ALWAYS:
            ui = self.go("bahnhof")
        self.assertIn("Nachgeben · Zelle, 6 Runden", self.buttons(ui))

    def test_nobody_walks_out(self):
        self.arrest()
        self.run_engine("act", "Ich gehe nach Hause")
        self.scene("Du bist zu Hause", place="Safehouse")
        self.assertEqual((self.place(), self.cell()["left"]), ("Zelle (Stadtpolizei)", 2))

    def test_the_game_master_cannot_move_them_either(self):
        self.arrest()
        self.run_engine("act", "Ich warte")
        self.scene("Alles still", extra='DO: at "Safehouse"')
        self.assertEqual(self.place(), "Zelle (Stadtpolizei)")
        self.assertIn("NOT DONE", self.run_engine("at", "Safehouse"))

    def test_an_escape(self):
        self.arrest()
        self.do("--jail", "crack", faces=(6, 5))
        p = self.player()
        self.assertEqual((self.cell(), self.place(), law.stars(p), p["wanted"]["for"]), (None, "Magnetbahnhof", 3, ["theft", "jailbreak"]))
        self.assertIn("It is an escape", self.told)

    def test_with_the_blessing_of_the_police(self):
        for move, price in (("talk", 0), ("bribe", 300)):
            with self.subTest(move):
                self.arrest(2, credits=0)
                self.change(credits=1000)
                self.do("--jail", move, faces=(6, 5))
                p = self.player()
                self.assertEqual((self.cell(), law.stars(p), p["credits"]), (None, 0, 1000 - price))
                self.put(patrol=None)
                self.stand("kiosk")

    def test_it_goes_wrong(self):
        self.arrest(3)
        self.do("--jail", "slip", faces=(1, 2))
        self.assertEqual(self.cell()["left"], 4)  # one round has passed, one has come on top
        self.do("--jail", "talk", faces=(1, 1))
        self.assertEqual(self.cell()["left"], 5)
        self.assertIn("make the sentence longer", self.told)

    def test_ideas_are_hard_and_two_of_them_open_the_door(self):
        self.arrest(5)
        ui = self.scene("Der Zellennachbar flüstert", actions="Den Nachbarn aushorchen [Streetwise 8] | Das Gitter lockern [Tech 20] | Warten")
        scene = [a.get("check") for a in ui["scenes"][-1]["actions"]] if ui.get("scenes") else [a.get("check") for a in self.last()["actions"]]
        self.assertEqual(scene[:2], [["Streetwise", 13], ["Tech", 17]])
        easier = jail.test(self.player(), "crack")[1]
        self.do("--pick", "Den Nachbarn aushorchen", faces=(6, 5))
        self.assertIn("does not open the door yet", self.told)
        self.assertEqual((jail.edge(self.player()), jail.test(self.player(), "crack")[1]), (1, easier - 2))
        self.scene("Ein Rohr klappert", actions="Das Gitter lockern [Tech 13] | Warten")
        self.do("--pick", "Das Gitter lockern", faces=(6, 5))
        self.assertIsNone(self.cell())

    def last(self):
        import rpgpaths
        return rpgpaths.load_json(rpgpaths.LATEST_SCENE_PATH)

    def test_creativity_pays(self):
        self.arrest(3)
        self.run_engine("act", "Ich stelle mich tot und nehme dem Wärter den Schlüssel ab")
        with dice(5, 5):
            out = self.run_engine("try", "Stealth 12 CREATIVE")
        self.assertIn("vs DV 12", out)
        self.assertIn("THE PLAYER IS OUT", out)
        self.scene("Der Schlüssel dreht sich")
        self.assertIsNone(self.cell())

    def test_a_creative_plan_that_fails_costs_nothing(self):
        self.arrest(3)
        left = self.cell()["left"]
        self.run_engine("act", "Ich stelle mich tot")
        with dice(1, 2):
            self.assertIn("nobody has noticed", self.run_engine("try", "Stealth 12 CREATIVE"))
        self.assertEqual(self.cell()["left"], left - 1)

    def test_an_ordinary_one_is_never_easy(self):
        self.arrest(3)
        self.run_engine("act", "Ich trete gegen die Tür")
        with dice(3, 3):
            self.assertIn("vs DV 13", self.run_engine("try", "Toughness 8"))

    def test_it_is_hard_for_the_best_as_well(self):
        self.change(stats={s: 3 for s in engine.STATS}, cyberware=[{"name": f"C{n}", "bonus": {"Security": 3, "Stealth": 3}, "addon": {"name": "M", "bonus": {"Security": 2}}} for n in range(2)])
        self.arrest(3)
        p = self.player()
        for move in jail.MOVES:
            self.assertLess(engine.chance(p, *engine.cell_test(p, move))[1], 0.45, move)
        self.assertLess(engine.chance(p, *engine.cell_test(p, None, ["Security", 13]))[1], 0.45)
        self.assertLess(engine.chance(p, *engine.cell_test(p, None, ["Security", 12], True))[1], 0.75)
        self.assertGreater(engine.chance(p, *engine.cell_test(p, None, ["Security", 12], True))[1], 0.6)
        self.scene("Die Lampe flackert", actions="Das Gitter lockern [Security 13] | Warten")
        shown = self.last()["actions"][0]["check"]
        self.assertEqual(shown, engine.cell_test(p, None, ["Security", 13]))
        self.do("--pick", "Das Gitter lockern", faces=(4, 3))
        self.assertIn(f"FAILURE vs DV {shown[1]}", self.told)  # what the button says is what is rolled

    def test_steady_fingers_count_half_in_there(self):
        self.change(abilities=["masterkey"], stats={s: 3 for s in engine.STATS})
        self.arrest(3)
        odds = lambda: round(engine.chance(self.player(), *engine.cell_test(self.player(), "crack"))[1], 2)  # noqa: E731
        self.assertEqual(odds(), 0.42)
        self.assertIn("+2 on the next lock", self.run_engine("ability", "masterkey"))
        self.assertEqual((dict(engine.weights(self.player(), "skill", "Security")), odds()), ({"ability_masterkey": 2}, 0.72))
        self.change(talents=["locksmith"])  # and a second try on top
        self.assertEqual(odds(), 0.92)
        self.change(jail=None)  # outside it is worth all of it again
        self.assertEqual(dict(engine.weights(self.player(), "skill", "Security")), {"ability_masterkey": 4})

    def test_only_what_is_called_creative(self):
        for words, dv in (("Stealth 14 (not creative)", 14), ("Stealth 14 unkreativ", 14), ("Stealth 12 CREATIVE", 12), ("Schleichen 12 KREATIV", 12)):
            self.arrest(3)
            self.run_engine("act", f"Ich stelle mich tot {words}")
            with dice(1, 2):
                self.assertIn(f"vs DV {dv}", self.run_engine("try", words), words)
            self.scene("Nichts")
            self.change(jail=None, wanted=None)
            self.stand("kiosk")

    def test_nothing_to_call_with(self):
        self.assertIn("always possible and never a roll", self.run_engine("status"))
        self.change(armor=3)
        self.arrest()
        told = self.run_engine("status")
        self.assertNotIn("always possible and never a roll", told)
        self.assertNotIn("Pistole", told)
        self.assertEqual(engine.armor_value(self.player()), 0)
        self.run_engine("act", "Ich rufe Juna an")
        self.assertFalse(gm.needless("Hacking 14"))

    def test_who_belongs_to_the_police(self):
        for name, yes in (("Stadtpolizei", True), ("Polizist 2", True), ("Police officer", True), ("Cop", True), ("Wache", False), ("Copperhead", False), ("Konzernwächter", False)):
            self.assertEqual(police.is_force(name), yes, name)

    def test_serving_it_alone(self):
        self.arrest(2)
        tick = self.state()["world_tick"]
        self.do("--jail", "sit")
        self.assertEqual((self.cell(), law.stars(self.player()), self.place()), (None, 0, "Magnetbahnhof"))
        self.assertEqual(self.state()["world_tick"] - tick, 3 * jail.TICKS)

    def test_round_by_round(self):
        self.arrest(1)
        self.do("Ich zähle die Risse in der Wand")
        self.assertEqual(self.cell()["left"], 1)
        ui = self.do("Ich zähle sie noch einmal")
        self.assertIsNone(self.cell())
        self.assertIn("THE SENTENCE IS OVER", self.told)
        self.assertIn("abgesessen", json.dumps(ui, ensure_ascii=False))

    def test_the_same_attempt_is_rolled_once(self):
        self.arrest(3)
        with dice(1, 2):
            first = self.run_engine("act", "--jail", "crack")
        with dice(6, 6):
            self.assertIn("IT DOES NOT WORK", self.run_engine("act", "--jail", "crack"))
        self.assertIn("IT DOES NOT WORK", first)
        self.assertEqual(self.cell()["left"], 4)

    def test_the_second_opinion_does_not_open_doors(self):
        self.arrest(3)
        self.run_engine("act", "Ich trete gegen die Tür")
        with mock.patch("decide.easy", return_value=True):
            self.assertFalse(gm.needless("Toughness 14"))
            self.change(jail=None)
            self.assertTrue(gm.needless("Toughness 14"))

    def test_what_the_game_master_is_asked(self):
        self.arrest(3)
        brief = self.run_engine("act", "Ich trete gegen die Tür")
        asked = gm.messages(brief, True, False)[1]["content"]
        self.assertIn("ROLL: <skill> 12 CREATIVE", asked)
        self.assertNotIn("Most actions simply work", asked)

    def test_things_are_locked_away_implants_are_not(self):
        self.carry({"name": "Dietrich", "type": "tool", "bonus": {"Security": 2}})
        self.change(cyberware=[{"name": "Fingerspitzen", "bonus": {"Security": 1}}])
        self.assertEqual(engine.gear_bonus(self.player(), "Security")[0], 3)
        self.arrest()
        self.assertEqual(engine.gear_bonus(self.player(), "Security")[0], 1)
        self.assertEqual(engine.weapon_at_hand(self.player()), (None, "Melee"))
        self.assertIn("locked away", self.run_engine("act", "--use", "Dietrich"))
        self.scene("Nichts")
        self.assertEqual(engine.shops_here(self.state()), [])

    def test_beaten_by_the_police(self):
        self.change(wanted={"stars": 1, "for": ["theft"], "tick": 0})
        with ALWAYS:
            self.go("bahnhof")
        with dice(1, 2, 1):
            self.run_engine("act", "Ich schieße auf den Polizisten")
        self.scene("Schüsse")
        self.assertTrue(engine.foes(self.state()))
        self.change(hp=0)
        self.assertIn("ARRESTED", self.run_engine("act", "Aufwachen"))
        self.scene("Gitter")
        self.assertEqual((self.place(), engine.foes(self.state())), ("Zelle (Stadtpolizei)", []))
        self.assertGreater(self.cell()["left"], 2)
        self.assertGreater(self.player()["hp"], 0)

    def test_no_police_and_no_witness_in_there(self):
        self.arrest(2)
        with ALWAYS, dice(5, 5):
            self.run_engine("act", "Ich klaue dem Nachbarn die Decke")
            self.scene("Er schläft")
        self.assertFalse(engine.controlled(self.state()) or engine.watched(self.state()))

    def test_a_failed_request_costs_no_second_round(self):
        self.arrest(3)
        for _ in range(3):
            self.run_engine("act", "Ich warte ab")
        self.assertEqual(self.cell()["left"], 3)


if __name__ == "__main__":
    unittest.main()

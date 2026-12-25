"""Abilities, and what chrome and fights leave behind: humanity, critical injuries, worn armor, reputation."""
import json
import os
import re
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_ripperdoc  # noqa: E402

import abilities  # noqa: E402
import decide  # noqa: E402
import engine  # noqa: E402
import flesh  # noqa: E402
import gm  # noqa: E402
import hud  # noqa: E402
import i18n  # noqa: E402
import police  # noqa: E402
import rpgpaths  # noqa: E402
import world  # noqa: E402

dice = test_ripperdoc.dice


class Base(test_ripperdoc.Base):
    def setUp(self):
        super().setUp()
        self.change(skills={sid: 2 for sid in engine.load_skills()}, xp=50, stats={"REF": 1, "PRES": 0}, hp=6)

    def fight(self, *foes, **player):
        self.change(**player)
        self.run_engine("act", "Ich warte")
        for f in foes or ("Wache normal 2",):
            self.run_engine("foe", *f.split())

    def use(self, aid, *faces):
        with dice(*faces):
            if abilities.ACTIVE[aid][3]:
                out = self.run_engine("act", "--do", aid)
            else:
                out = self.run_engine("ability", aid)
        return out

    def foes(self):
        return engine.foes(self.state())


class AbilityTests(Base):
    def test_every_one_has_its_texts_and_its_place(self):
        skills = engine.load_skills()
        self.assertEqual(sorted({s for s, *_ in abilities.ACTIVE.values()}), sorted(skills))  # one active ability for each skill
        for aid in abilities.every():
            self.assertIn(abilities.skill_of(aid), skills)
            for lang in ("de", "en"):
                for key in (f"ability_{aid}", f"ability_{aid}_info"):
                    self.assertNotEqual(i18n.t(key, lang), key)
        self.assertFalse(set(abilities.every()) & {x for info in skills.values() for x in info["talents"]})

    def test_learning(self):
        self.change(skills={"Hacking": 2, "Tech": 1}, xp=3)
        self.assertIn("NOT DONE", self.run_engine("learn", "fieldrepair"))  # level 1 is not enough
        self.assertIn("LEARNED", self.run_engine("learn", "overload"))
        self.assertEqual(self.player()["xp"], 3)  # the first one is free
        self.assertIn("NOT DONE", self.run_engine("learn", "overload"))
        self.change(skills={"Hacking": 2, "Tech": 2})
        self.run_engine("learn", "chromed")
        self.assertEqual((self.player()["xp"], self.player()["abilities"]), (0, ["overload", "chromed"]))
        self.assertIn("Not enough XP", self.run_engine("learn", "fieldrepair"))
        page = json.dumps(self.page()["tabs"]["character"], ensure_ascii=False)
        self.assertIn("✴ Überlasten", page)
        self.assertIn("✦ Platz für mehr", page)
        for menu in (gm.MENU, gm.GUEST_MENU):
            self.assertLessEqual({"learn", "ability", "therapy", "treat", "repair", "settle"}, set(menu))

    def test_buttons_only_when_they_fit(self):
        self.change(abilities=["overload", "secondwind", "insight", "chromed"])
        shown = lambda: [b["cmd"][-1] for label, b in self.buttons(self.page()["buttons"]).items() if label.startswith("✴") and b.get("enabled") is not False]  # noqa: E731
        self.assertEqual(shown(), ["insight"])
        self.fight()
        self.assertEqual(shown(), ["overload", "secondwind"])
        self.use("overload", 1, 1)
        self.assertEqual(shown(), ["secondwind"])
        self.assertIn("✴ Überlasten (3)", self.buttons(self.page()["buttons"]))
        self.assertNotIn("ABILITY", self.run_engine("ability", "secondwind-x") + self.run_engine("ability", "overload"))  # a turn is a turn

    def test_some_rounds_of_rest_or_a_day(self):
        self.change(abilities=["secondwind", "insight"])
        self.fight()
        self.assertIn("heals", self.use("secondwind", 3))
        self.assertIn("NOT DONE", self.use("secondwind", 3))
        self.run_engine("fight", "end")
        for n in range(5):  # the rounds count, not the fights
            self.assertFalse(engine.ability_left(self.state() | {"fight": {"foes": [{"name": "X", "hp": 1, "max_hp": 1, "level": "weak"}]}}, "secondwind"), n)
            self.run_engine("act", f"Ich warte {n}")
            self.run_engine("act", f"Ich warte {n}")  # the same request once more is not another round
        self.fight()
        self.assertIn("heals", self.use("secondwind", 1))
        self.run_engine("fight", "end")
        self.assertIn("true, concrete and useful clue", self.use("insight"))
        self.assertFalse(engine.ability_left(self.state(), "insight"))
        self.run_engine("rest")
        self.assertTrue(engine.ability_left(self.state(), "insight"))

    def test_the_whole_room(self):
        self.change(abilities=["whirl"], inventory=[{"name": "Katana", "type": "weapon", "damage": "1d6", "skill": "Melee"}])
        self.fight("Schläger weak 3")
        self.assertEqual(self.use("whirl", *[6, 5, 6] * 3).count("HIT with Katana"), 3)
        self.assertFalse(self.foes())

    def test_nobody_strikes(self):
        self.change(abilities=["suppress", "vanish", "facedown"], hp=12)
        self.fight("Wache tough 2", "Boss boss")
        self.assertIn("nobody strikes", self.use("suppress", 6, 5))
        self.assertTrue(self.state()["fight"]["aim"])
        self.assertIn("Nobody strikes", self.use("vanish"))
        out = self.use("facedown", 6, 5)
        self.assertRegex(out, r"Wache \d backs off")
        self.assertEqual(sorted(x["level"] for x in self.foes()), ["boss", "tough"])
        self.assertNotIn("STRIKE BACK", out)
        self.assertEqual(self.player()["hp"], 12)
        with dice(6, 5, 1, 4, 1, 1):
            self.assertIn("vanish", self.run_engine("act", "--fight", "attack", "Boss").replace("Abtauchen", "vanish") + json.dumps(rpgpaths.load_dict(rpgpaths.OPEN_TURN_PATH)["rolls"]))

    def test_a_failed_one_is_gone_as_well(self):
        self.change(abilities=["suppress"], hp=12)
        self.fight()
        self.assertIn("STRIKE BACK", self.use("suppress", 1, 2))
        self.assertFalse(engine.ability_left(self.state(), "suppress"))

    def test_two_ways_out(self):
        self.change(abilities=["breakaway", "ceasefire"])
        self.fight()
        self.assertIn("ESCAPED", self.use("breakaway"))
        self.fight("Boss boss")
        self.assertIn("lower their weapons", self.use("ceasefire", 6, 6))
        self.assertFalse(self.foes())

    def test_help_that_comes_at_once(self):
        self.change(abilities=["analyse", "favour", "surgery", "fieldrepair", "masterkey"], hp=3, injuries=["arm", "leg"], equipped={"weapon": "Pistole", "armor": "Weste"},
                    inventory=[{"name": "Pistole", "type": "weapon", "damage": "1d6", "skill": "Shooting"}, {"name": "Weste", "type": "armor", "armor": 3, "wear": 2}], armor=1)
        self.fight("Boss boss")
        before = engine.chance(self.player(), "attack", 12, engine.attack_mod(self.state(), self.player(), self.foes()[0]))[1]
        for aid in ("analyse", "favour", "surgery", "fieldrepair", "masterkey"):
            self.assertIn("ABILITY", self.use(aid, 4, 4), aid)
        p = self.player()
        self.assertEqual((p["hp"], p["injuries"], p["armor"], engine.armor_value(p)), (11, [], 3, 4))
        self.assertGreater(engine.chance(p, "attack", 12, engine.attack_mod(self.state(), p, self.foes()[0]))[1], before)
        with dice(1, 1, 5):  # a fumble, then the one who has come to help
            self.run_engine("act", "--fight", "attack", "Boss")
        self.assertEqual((self.state()["fight"]["ally"], self.foes()[0]["hp"]), (2, 13))
        self.assertEqual(dict(engine.weights(p, "skill", "Security")), {"ability_masterkey": 4})
        self.run_engine("fight", "end")
        self.run_engine("act", "Ich knacke das Schloss")
        self.assertIn("Steady fingers +4", self.run_engine("check", "Security", "10"))
        self.assertFalse(engine.weights(self.player(), "skill", "Security"))

    def test_the_one_who_helps_ends_it(self):
        """Nobody is left for the trap, or to strike back."""
        self.change(abilities=["favour"], talents=["trapper"], hp=12)
        self.fight("Wache weak")
        self.use("favour")
        with dice(6):
            out = self.run_engine("act", "--fight", "cover")
        self.assertIn("NOBODY STRIKES BACK", out)
        self.assertIn("FIGHT WON", out)

    def test_a_way_nobody_watches(self):
        self.stand("kiosk")
        self.change(abilities=["fastlane"])
        tick = self.state()["world_tick"]
        self.use("fastlane")
        with test_ripperdoc.ALWAYS:
            self.assertNotIn("Eine Streife", json.dumps(self.go("bahnhof"), ensure_ascii=False))
        self.assertEqual(self.state()["world_tick"], tick)

    def deed(self, n, *faces):
        """A turn with a roll on hacking."""
        self.turn(f"[Narrator]: Das Schloss blinkt zum {n}. Mal.\nACTIONS: Terminal {n} anzapfen [Hacking 8] | Warten")
        with dice(*faces):
            return self.run_engine("act", "--pick", f"Terminal {n} anzapfen")

    def test_doing_is_learning(self):
        self.change(skills={"Hacking": 1})
        for n in range(4):
            self.assertNotIn("LEARNED", self.deed(n, 4, 5))
        self.assertIn("Hacken 4/5", json.dumps(self.page()["tabs"]["character"], ensure_ascii=False))
        self.assertNotIn("LEARNED", self.deed(4, 1, 2))  # only a success counts
        out = self.deed(5, 4, 5)
        self.assertIn("LEARNED something for good by doing this: Overload", out)
        self.assertEqual(out.count("ABILITY: <a name"), 1)
        p = self.player()
        self.assertEqual((p["abilities"], p["earned"], p["deeds"]["Hacking"], abilities.cost(p)), (["overload"], ["overload"], 0, 0))
        ui = self.turn("[Narrator]: Funken laufen über deine Finger.\nABILITY: \"Geisterstrom\" | Blaue Funken springen von deinen Fingern.\nACTIONS: Weiter | Warten")
        self.assertIn("Neue Fähigkeit: Geisterstrom (Überlasten)", json.dumps(ui, ensure_ascii=False))
        self.assertNotIn("ABILITY", json.dumps(ui))
        page = json.dumps(self.page()["tabs"]["character"], ensure_ascii=False)
        self.assertIn("„Geisterstrom“ Blaue Funken", page)
        self.fight()
        self.assertIn("✴ Geisterstrom", self.buttons(self.page()["buttons"]))
        with dice(6, 6):
            self.assertIn("ABILITY Geisterstrom", self.run_engine("act", "Ich entfessle den Geisterstrom"))

    def test_a_double_six_teaches_at_once(self):
        self.change(skills={"Hacking": 0}, abilities=[])
        self.assertNotIn("LEARNED", self.deed(1, 6, 6))  # whoever knows nothing of it was only lucky
        self.change(skills={"Hacking": 1, "Stealth": 1})
        self.assertIn("LEARNED", self.deed(2, 6, 6))
        self.assertNotIn("LEARNED", self.deed(3, 6, 6))  # there is no second one for hacking
        self.assertEqual(self.player()["abilities"], ["overload"])

    def test_a_name_that_is_none(self):
        self.change(skills={"Hacking": 1})
        for bad in ("<a name> | <look>", "Analyse | wie ein Scanner", "…", "Ein Name der viel zu lang ist um noch auf einen Knopf zu passen"):
            self.change(abilities=[], earned=[], ability_names={})
            self.deed(bad.count("e") + 10, 6, 6)
            self.turn(f"[Narrator]: Etwas {len(bad)} geschieht.\nABILITY: {bad}\nACTIONS: Weiter | Warten")
            self.assertEqual(abilities.label("overload", self.player()), "Überlasten", bad)

    def test_typed_by_its_name(self):
        self.change(abilities=["overload"])
        self.fight()
        with dice(6, 6):
            self.assertIn("ABILITY Überlasten", self.run_engine("act", "Ich will ihn überlasten"))

    def test_passive_ones(self):
        self.change(abilities=["fortune", "chromed", "ironwill", "coolhead", "fastheal", "streetname", "ghost"], hp=1, injuries=["arm", "leg"], rep=3)
        p = self.player()
        self.assertEqual((engine.luck_max(p), engine.implants_max(p)), (4, 4))
        self.assertEqual(engine.weights(p, "skill", "Hacking"), [])  # badly hurt, but …
        self.assertEqual(engine.weights(p, "skill", "Intimidation"), [("reputation", 2)])
        self.run_engine("rest")
        p = self.player()
        self.assertEqual((p["hp"], p["injuries"], p["luck"]["cur"]), (p["max_hp"], [], 4))
        self.assertEqual(police.test(self.state(), "slip", 2)[1] + 2, police.test(self.state(), "slip")[1])


class FleshTests(Base):
    def test_implants_cost_humanity(self):
        self.assertEqual(flesh.humanity(self.player()), 50)
        self.carry(world.make_item("implant", 3, "Zielhilfe", "", "Shooting"))
        self.stand("ripperdoc")
        ask = next(b for label, b in self.buttons(self.page()).items() if label.startswith("Einbauen: Zielhilfe"))["ask"]
        self.assertIn("2W6 Menschlichkeit, du hast 50", ask)
        with dice(6, 5):
            self.assertIn("humanity -11", self.run_engine("equip", "Zielhilfe"))
        self.assertEqual(self.player()["humanity"], 39)
        self.assertIn("Menschl. 39", json.dumps(self.page()["status"]))
        self.assertNotIn("Humanity", self.run_engine("status").replace("humanity by it", ""))  # nothing to tell yet

    def test_a_cold_heart(self):
        self.change(humanity=20)
        self.assertEqual(engine.weights(self.player(), "skill", "Persuasion"), [("humanity", -1)])
        self.assertIn("made them cold", self.run_engine("status"))
        self.change(humanity=5)
        self.assertEqual(engine.weights(self.player(), "skill", "Persuasion"), [("humanity", -2)])
        self.assertEqual(engine.weights(self.player(), "skill", "Shooting"), [])
        self.carry(world.make_item("implant", 1, "Auge", "", "Perception"))
        self.stand("ripperdoc")
        self.assertIn("refuses", self.run_engine("equip", "Auge"))
        self.stand("untergrund")  # there nobody asks
        self.assertIn("BUILT IN", self.run_engine("equip", "Auge"))

    def test_and_how_it_gets_warm_again(self):
        self.change(humanity=20)
        self.stand("clinic")
        money, tick = self.player()["credits"], self.state()["world_tick"]
        with dice(4, 4):
            self.assertIn("humanity +8", self.run_engine("therapy"))
        self.assertEqual((self.player()["humanity"], self.player()["credits"], self.state()["world_tick"]), (28, money - 150, tick + 16))
        self.run_engine("rest")
        self.assertEqual(self.player()["humanity"], 30)
        with dice(5):
            self.assertEqual(engine.feelings({"warm": 0.95, "cruel": 0.1})[2], "success")
        self.assertEqual(self.player()["humanity"], 35)
        self.assertIsNone(engine.feelings({"warm": 0.99}))  # once a day
        self.assertIsNone(engine.feelings({"warm": None, "cruel": 0.9}))  # not sure enough
        with dice(3):
            self.assertEqual(engine.feelings({"cruel": 0.99})[2], "warning")
        self.assertEqual(self.player()["humanity"], 32)

    def test_the_second_opinion_is_asked(self):
        asked = decide.questions("Vex", [], [])
        self.assertLessEqual({"cruel", "warm"}, set(asked))

    def test_a_critical_injury(self):
        self.fight("Wache normal", hp=12)
        with dice(1, 2, 6, 6, 1), mock.patch("random.choice", lambda x: x[0]):
            out = self.run_engine("act", "--fight", "attack", "Wache")
        self.assertIn("CRITICAL INJURY of the player: Broken arm", out)
        self.assertEqual(self.player()["injuries"], ["arm"])
        ui = self.turn("[Narrator]: Es knackt hässlich.")
        self.assertIn("Gebrochener Arm: −1 auf Nahkampf, Schießen, Technik", json.dumps(ui, ensure_ascii=False))
        self.assertIn("Injured until treated: Broken arm", self.run_engine("status"))
        self.assertEqual(engine.weights(self.player(), "skill", "Shooting"), [("injury_arm", -1)])
        self.run_engine("fight", "end")
        self.stand("clinic")
        self.assertIn("Behandeln: Gebrochener Arm · 60", " ".join(self.buttons(self.page())))
        self.run_engine("treat")
        self.assertEqual(self.player()["injuries"], [])
        self.assertIn("NOT DONE", self.run_engine("treat"))

    def test_a_night_heals_one(self):
        self.change(injuries=["arm", "leg"])
        self.run_engine("rest")
        self.assertEqual(self.player()["injuries"], ["leg"])

    def test_waking_up_after_a_lost_fight(self):
        self.change(hp=0)
        out = self.run_engine("act", "Aufwachen")
        self.assertEqual(len(self.player()["injuries"]), 1)
        self.assertIn("with an injury", out)

    def test_armor_wears_down(self):
        vest = {"name": "Weste", "type": "armor", "armor": 2, "value": 220}
        self.fight("Boss boss", hp=12, inventory=[vest], equipped={"weapon": None, "armor": "Weste"}, armor=2)
        with dice(1, 2, 5, 5, 6, 5):  # hits, 11 damage, 9 get through
            self.run_engine("act", "--fight", "attack", "Boss")
        p = self.player()
        self.assertEqual((p["hp"], p["armor"], p["inventory"][0]["wear"]), (3, 1, 1))
        self.assertIn("2 (−1)", json.dumps(self.page()["tabs"]["inventory"], ensure_ascii=False))
        self.run_engine("fight", "end")
        self.stand("markt")
        self.assertIn("Rüstung reparieren (1) · 40", " ".join(self.buttons(self.page())))
        self.run_engine("repair")
        self.assertEqual(self.player()["armor"], 2)

    def test_a_name(self):
        self.run_engine("quest", "add", "Großer Coup", "alles holen", "pay", "600")
        self.run_engine("quest", "add", "Botengang", "Paket", "pay", "100")
        self.run_engine("act", "Fertig")
        self.run_engine("quest", "done", "Botengang")
        self.assertEqual(flesh.rep(self.player()), 0)
        self.run_engine("quest", "done", "Großer Coup")
        self.assertEqual(flesh.rep(self.player()), 1)
        self.fight("Boss boss")
        st = self.state()
        st["fight"]["foes"][0]["hp"] = 1
        rpgpaths.save_json(rpgpaths.STATE_PATH, st)
        with dice(6, 5, 6):
            self.run_engine("act", "--fight", "attack", "Boss")
        self.assertEqual(flesh.rep(self.player()), 2)
        self.change(rep=4)
        self.assertIn("Reputation 4/10", self.run_engine("status"))

    def test_the_game_master_reads_no_german(self):
        self.change(hp=2, injuries=["arm"], rep=6, humanity=5)
        self.run_engine("act", "Ich drohe ihm")
        out = self.run_engine("check", "Intimidation", "10")
        self.assertIn("badly hurt -1", out)
        self.assertIn("Reputation +2", out)
        self.assertFalse(re.search(r"schwer verletzt|Ruf|Menschlichkeit", out))

    def test_an_old_save_shows_it_all(self):
        p = self.player()
        self.assertFalse({"humanity", "injuries", "rep", "abilities"} & set(p))
        ui = json.dumps(self.page()["tabs"]["character"], ensure_ascii=False)
        self.assertIn("Menschlichkeit: 50/50", ui)
        self.assertIn("Ruf: 0/10", ui)
        self.assertNotIn("lässt sich gerade nicht anzeigen", json.dumps(self.page(), ensure_ascii=False))


if __name__ == "__main__":
    unittest.main()

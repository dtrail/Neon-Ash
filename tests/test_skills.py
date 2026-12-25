"""15 skills, free points, talents."""
import itertools
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_world import Base, engine, hud, rpgpaths, world  # noqa: E402

KNIFE = {"name": "Messer", "type": "weapon", "damage": "1d6", "skill": "Melee", "value": 30}
GUN = {"name": "Pistole", "type": "weapon", "damage": "1d6", "skill": "Shooting", "value": 60}


def dice(*numbers):
    return mock.patch("random.randint", side_effect=list(numbers))


class SkillTests(Base):
    def p(self):
        return self.state()["player"]

    def rolls(self):
        return rpgpaths.load_dict(rpgpaths.OPEN_TURN_PATH).get("rolls") or []

    def fight(self, *foes, **player):
        self.change(**player)
        for f in foes:
            self.run_engine("foe", *f.split())

    def foe(self, n=0):
        return self.state()["fight"]["foes"][n]

    def test_three_skills_for_each_attribute_and_two_talents_for_each_skill(self):
        table = engine.load_skills()
        self.assertEqual(tuple(table), world.SKILLS)
        self.assertEqual([sum(x["stat"] == s for x in table.values()) for s in engine.STATS], [3] * 5)
        talents = [t for x in table.values() for t in x["talents"]]
        self.assertEqual(len(set(talents)), 30)
        with open(engine.__file__, encoding="utf-8") as f:
            code = f.read()
        for t in talents:  # every one of them does something
            self.assertIn(f'"{t}"', code)

    def test_other_words_for_a_skill(self):
        table = engine.load_skills()
        words = [w for x in table.values() for w in x["also"].split()]
        self.assertEqual(len(words), len(set(words)))
        for word, sid in (("Lockpicking", "Security"), ("Schlösser", "Security"), ("drohen", "Intimidation"), ("Investigation", "Knowledge"),
                          ("Piloting", "Driving"), ("endurance", "Toughness"), ("Technik", "Tech"), ("TECH", "Tech"), ("Reflexe", None)):
            self.assertEqual(engine.resolve(word)[1] if sid else engine.resolve(word)[0], sid or "stat", word)
        self.assertEqual(engine.option_check("Security (locks, alarms, traps) 15"), ["Security", 15])
        self.assertEqual(engine.option_check("Fallen entschärfen 13"), ["Security", 13])

    def test_the_names_of_a_world_come_first(self):
        self.assertEqual(world.skill_id("Sicherheit", {"Hacking": "Sicherheit", "Security": "Schlösser"}), "Hacking")
        self.assertEqual(world.skill_id("Schlösser", {"Hacking": "Magie", "Security": "Schlösser"}), "Security")
        self.assertIsNone(world.skill_id("", {"Hacking": ""}))

    def test_free_points(self):
        """Also for a character from before there were any: the key is missing, the points are there."""
        self.change(xp=0, skills={"Shooting": 2})
        self.assertNotIn("points", self.p())
        ui = self.page()
        self.assertEqual(ui["news"], ["character"])
        self.assertIn("Freie Punkte: 3", json.dumps(ui["tabs"]["character"], ensure_ascii=False))
        self.assertIn("costs 3 XP", self.run_engine("upgrade", "Shooting"))  # not for level 3
        for left in (2, 1):
            self.assertIn(f"free, {left} points left", self.run_engine("upgrade", "Fahren"))
        self.run_engine("upgrade", "Wissen")
        self.assertEqual((self.p()["skills"], self.p()["points"], self.p()["xp"]), ({"Shooting": 2, "Driving": 2, "Knowledge": 1}, 0, 0))
        self.assertIn("Not enough XP", self.run_engine("upgrade", "Wissen"))
        self.assertEqual(self.page()["news"], ["character"])  # the first ability is free
        self.run_engine("learn", "suppress")
        self.assertEqual(self.page()["news"], [])

    def test_free_points_in_the_form(self):
        world.start_save("de", overwrite=True)
        form = {"cc_name": "Nyx", "cc_gender": "weiblich", "cc_role": "Hacker", "cc_free1": "Hacken", "cc_free2": "Fahren", "cc_free3": "später verteilen"}
        shown = json.dumps(hud.character_form() if hasattr(hud, "character_form") else hud.creation_form(), ensure_ascii=False)
        self.assertNotIn("Error", shown)
        with mock.patch("sys.stdin.read", return_value=json.dumps(form)):
            self.assertIn("CREATED", self.run_engine("create"))
        self.assertEqual((self.p()["skills"], self.p()["points"]), ({"Hacking": 2, "Security": 1, "Tech": 1, "Stealth": 1, "Driving": 1}, 2))  # Hacking is at 2 already

    def test_choosing_a_talent(self):
        self.change(skills={"Toughness": 3, "Shooting": 2}, points=0)
        ui = self.page()
        self.assertEqual(ui["news"], ["character"])
        offers = [b["cmd"][1] for b in self.buttons(ui["tabs"]["character"]).values() if b["cmd"][0] == "talent"]
        self.assertEqual(offers, ["sturdy", "laststand"])
        self.assertIn("NOT DONE", self.run_engine("talent", "sniper"))
        self.assertIn("NOT DONE", self.run_engine("talent", "nonsense"))
        self.run_engine("talent", "sturdy")
        self.assertEqual((self.p()["talents"], self.p()["max_hp"], self.p()["hp"]), (["sturdy"], 16, 16))
        self.assertIn("NOT DONE", self.run_engine("talent", "laststand"))  # one for each skill
        self.assertIn("Dickes Fell", json.dumps(self.page()["tabs"]["character"], ensure_ascii=False))
        self.assertIn("known for: Dickes Fell", self.run_engine("status"))

    def test_a_job_teaches_and_pays(self):
        self.change(xp=0, credits=100, talents=["courier"])
        self.run_engine("quest", "add", "Paket")
        self.run_engine("quest", "done", "Paket")
        self.run_engine("quest", "done", "Paket")
        self.assertEqual((self.p()["xp"], self.p()["credits"]), (2, 160))

    def test_quick_learner(self):
        self.change(xp=2, points=0, skills={"Shooting": 2}, talents=["quicklearner"])
        self.assertIn("-2 XP", self.run_engine("upgrade", "Shooting"))
        self.assertEqual(engine.upgrade_cost({"points": 0, "talents": ["quicklearner"]}, "Melee"), (1, False))

    def test_second_try_once_a_day(self):
        self.change(stats={}, skills={}, talents=["locksmith"])
        alone = engine.chance({"stats": {}, "skills": {}}, "Security", 10)[1]
        self.assertAlmostEqual(engine.chance(self.p(), "Security", 10)[1], 1 - (1 - alone) ** 2)
        with dice(1, 2, 6, 5):
            self.assertIn("SUCCESS", self.run_engine("check", "Security", "10"))
        self.assertAlmostEqual(engine.chance(self.p(), "Security", 10)[1], alone)
        with dice(1, 2):
            self.assertIn("FAILURE", self.run_engine("check", "Security", "10"))
        self.run_engine("rest")
        self.assertEqual(self.p()["used"], {})
        st = self.state()
        st["player"]["used"] = {"locksmith": st["world_tick"]}
        engine.advance(st, engine.A_DAY - 1)
        self.assertIn("locksmith", st["player"]["used"])
        engine.advance(st, 1)
        self.assertEqual(st["player"]["used"], {})

    def test_haggling_uses_the_second_try_up(self):
        self.change(stats={}, skills={}, talents=["silvertongue"])
        st = self.state()
        st["shops"] = [{"name": "Kiosk", "place": st["location"]["name"], "node": st["location"].get("node"), "kinds": ["gear"], "tick": 0,
                        "stock": [{"item": {"name": "Seil", "type": "gear", "value": 100}, "price": 100, "qty": 1}]}]
        rpgpaths.save_json(rpgpaths.STATE_PATH, st)
        with dice(1, 2, 6, 6):
            self.assertIn("HAGGLED: yes", self.run_engine("haggle", "Kiosk"))
        self.assertIn("silvertongue", self.p()["used"])

    def test_something_on_the_side(self):
        self.change(stats={"TECH": 2}, skills={"Hacking": 3}, talents=["datathief"], credits=0)
        rpgpaths.save_json(rpgpaths.OPEN_TURN_PATH, {"action": "x", "at": 0, "did": []})
        with dice(5, 5, 4):
            self.run_engine("check", "Hacking", "13")
        self.assertEqual(self.p()["credits"], 40)
        self.assertIn("✦ Nebenbei mitgenommen (+40 Cr)", hud.roll_cards(self.rolls())[0]["message"])

    def test_prices(self):
        for value, level, talents in itertools.product([x[0] for rows in world.ITEMS.values() for x in rows], (0.85, 1, 1.2), ([], ["friends"], ["trader"], ["friends", "trader"])):
            price = max(5, round(value * level / 5) * 5)
            haggled = max(5, round(price * 0.85 / 5) * 5)
            p = {"talents": talents}
            self.assertLessEqual(engine.sell_price({"value": value}, p), engine.buy_price(p, {"price": haggled}), (value, level, talents))  # nobody gets rich by trading in circles
        self.assertEqual((engine.buy_price({"talents": ["friends"]}, {"price": 100}), engine.sell_price({"value": 100}, {"talents": ["trader"]})), (90, 60))

    def test_medicine(self):
        self.change(hp=1, max_hp=20, talents=["medic"], inventory=[{"name": "Stim", "type": "consumable", "heal": "1d6", "qty": 1}])
        with dice(2, 5):
            self.run_engine("item", "use", "Stim")
        self.assertEqual(self.p()["hp"], 8)

    def test_blows(self):
        for talents, weapon, numbers, left in (
                ([], KNIFE, (5, 5, 2), 9), (["heavy"], KNIFE, (5, 5, 2), 7), (["gunsmith"], GUN, (5, 5, 2), 8), (["heavy"], GUN, (5, 5, 2), 9),
                (["ambush"], GUN, (5, 5, 2, 4), 5), (["sniper"], GUN, (5, 5, 2), 9),
                (["weakspot"], GUN, (5, 5, 2), 9), (["weakspot"], GUN, (6, 6, 2, 1, 1), 7), ([], GUN, (6, 6, 2, 1), 8)):
            self.setUp()
            self.fight("Wache tough", talents=talents, inventory=[weapon], equipped={"weapon": weapon["name"]}, stats={"REF": 1, "BODY": 1}, skills={"Melee": 2, "Shooting": 2})
            with dice(*numbers):
                self.run_engine("attack")
            armor = 0 if "weakspot" in talents else 1
            self.assertEqual(self.foe()["hp"], left + armor, talents)

    def test_steady_hand_after_cover_and_knowing_the_enemy(self):
        self.fight("Wache tough", talents=["sniper", "knowfoe"])
        st = self.state()
        self.assertEqual(engine.attack_mod(st, st["player"], self.foe()), 2)
        st["fight"]["aim"] = True
        rpgpaths.save_json(rpgpaths.STATE_PATH, st)
        self.assertEqual(engine.attack_mod(st, st["player"], self.foe()), 4)
        with dice(5, 5, 2, 6):
            self.run_engine("attack")
        self.assertEqual(self.foe()["hp"], 11 - 7)
        self.assertEqual(engine.attack_mod(st, st["player"], {"level": "weak"}), 2)

    def test_double_shot_once_per_fight(self):
        self.fight("Wache tough", talents=["doubleshot"])
        with dice(5, 5, 2, 5, 5, 3):
            self.run_engine("attack")
        self.assertEqual(self.foe()["hp"], 11 - 1 - 2)
        with dice(5, 5, 2):
            self.run_engine("attack")
        self.run_engine("foe", "gone", "Wache")
        self.fight("Ratte weak")
        with dice(5, 5, 6, 1):  # down at the first shot: nobody left for the second
            self.assertIn("FIGHT WON", self.run_engine("attack"))

    def test_giving_up(self):
        self.fight("Wache normal", talents=["surrender"])
        rpgpaths.save_json(rpgpaths.OPEN_TURN_PATH, {"action": "x", "at": 0, "did": []})
        with dice(5, 5, 4, 1, 1):
            out = self.run_engine("attack")
        self.assertIn("GIVES UP", out)
        self.assertIn("FIGHT WON", out)
        self.assertIn("went down in this round", self.run_engine("foe", "Wache", "normal"))  # the scene names him once more
        self.assertIn("Wache gibt auf", json.dumps(hud.roll_cards(self.rolls()), ensure_ascii=False))

    def test_weak_ones_run(self):
        self.change(talents=["terror"])
        with mock.patch("random.random", return_value=0.1):
            self.run_engine("foe", "Schläger", "weak", "3")
        self.assertFalse(engine.foes(self.state()))
        self.assertIn("frightened off: Schläger 1, Schläger 2, Schläger 3", self.run_engine("status"))
        with mock.patch("random.random", side_effect=[0.1, 0.9]):
            self.run_engine("foe", "Dieb", "weak", "2")
        self.assertEqual([x["name"] for x in engine.foes(self.state())], ["Dieb 2"])
        with mock.patch("random.random", return_value=0.1):
            self.run_engine("foe", "Wache", "normal")
        self.assertEqual(len(engine.foes(self.state())), 2)

    def test_their_turn(self):
        """What the opponent needs to hit: 10 + REF 1 - its bonus 2 = 9."""
        for talents, cover, total, hit in (([], False, 9, True), ([], False, 8, False), (["dodge"], False, 9, False), (["sixthsense"], False, 10, False),
                                           (["sixthsense"], False, 11, True), (["shadow"], True, 12, True), (["shadow"], True, 11, False), ([], True, 11, False)):
            self.setUp()
            self.fight("Wache normal", talents=talents, hp=12)
            with dice(total - total // 2, total // 2, 3):
                engine.foes_act(cover)
            self.assertEqual(self.p()["hp"], 9 if hit or total == 12 else 12, (talents, cover, total))

    def test_jammer_in_the_first_round(self):
        self.fight("Wache normal", talents=["jam"], hp=12)
        with dice():
            engine.foes_act()
        with dice(6, 5, 4):
            engine.foes_act()
        self.assertEqual(self.p()["hp"], 8)

    def test_riposte_and_trap_can_end_the_fight(self):
        self.fight("Ratte weak", talents=["riposte"], inventory=[KNIFE], equipped={"weapon": "Messer"})
        st = self.state()
        st["fight"]["foes"][0]["hp"] = 1
        rpgpaths.save_json(rpgpaths.STATE_PATH, st)
        with dice(1, 1, 2, 1):
            engine.foes_act()
        self.assertIsNone(self.state()["fight"])
        self.setUp()
        self.fight("Ratte weak", talents=["trapper"])
        with dice(6, 1):
            engine.foes_act(True)
        self.assertIsNone(self.state()["fight"])

    def test_last_stand(self):
        self.change(hp=3, talents=["laststand"])
        self.assertIn("stays on their feet", self.run_engine("damage", "9"))
        self.assertEqual(self.p()["hp"], 1)
        self.run_engine("damage", "9")
        self.assertEqual(self.p()["hp"], 0)
        self.run_engine("rest")
        self.change(hp=0)
        self.run_engine("damage", "9")
        self.assertEqual(self.p()["hp"], 0)  # who is down already does not get up by it

    def test_after_the_fight(self):
        self.fight("Wache normal", talents=["patchup", "scavenger"], hp=5, credits=0, xp=0)
        st = self.state()
        st["fight"]["foes"][0]["hp"] = 1
        rpgpaths.save_json(rpgpaths.STATE_PATH, st)
        with dice(5, 5, 4, 3, 3, 4):
            self.run_engine("attack")
        self.assertEqual((self.p()["hp"], self.p()["credits"], self.p()["xp"]), (9, 45, 1))

    def test_getting_away(self):
        self.change(stats={"BODY": 0, "REF": 2}, skills={"Driving": 2}, talents=["getaway", "sprinter"])
        self.assertEqual(engine.way_out(self.p()), ("Athletics", 3))  # no vehicle
        self.change(vehicles=["Motorrad"])
        self.assertEqual(engine.way_out(self.p()), ("Driving", 3))

    def test_reinforced_armor(self):
        self.change(armor=2, talents=["plating"])
        self.run_engine("damage", "5")
        self.assertEqual(self.p()["hp"], 10)
        self.assertIn("Rüst 3", json.dumps(self.page()["status"], ensure_ascii=False))
        self.assertEqual(engine.armor_value({"armor": 0, "talents": ["plating"]}), 0)

    def test_odd_values_in_the_save(self):
        for odd in ({"talents": "heavy"}, {"talents": None}, {"talents": ["??"]}, {"points": None}, {"points": "x"}, {"points": -4}, {"used": None}):
            self.change(**odd)
            self.page()
            self.assertIn("CHECK", self.run_engine("check", "Security", "13"), odd)

    def test_the_game_master_knows_all_skills(self):
        ask = " ".join(engine.scene_format())
        for sid in world.SKILLS:
            self.assertIn(sid, ask)


if __name__ == "__main__":
    unittest.main()

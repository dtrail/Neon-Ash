"""Implants, those who build them in, and the police who look for what is forbidden."""
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_world  # noqa: E402

import engine  # noqa: E402
import hud  # noqa: E402
import mapview  # noqa: E402
import police  # noqa: E402
import ripperdoc  # noqa: E402
import rpgpaths  # noqa: E402
import savecheck  # noqa: E402
import world  # noqa: E402

ALWAYS, NEVER = mock.patch("random.random", return_value=0.0), mock.patch("random.random", return_value=0.99)


def dice(*faces):
    return mock.patch("random.randint", side_effect=list(faces) + [3] * 200)


class Base(test_world.Base):
    def setUp(self):
        super().setUp()
        self.change(credits=20000)

    def put(self, **changes):
        rpgpaths.save_json(rpgpaths.STATE_PATH, self.state() | changes)

    def go(self, node, scene="Regen läuft über das Glas"):
        """A scene that leads to a place of the map."""
        name = next(n["name"] for n in self.state()["map"]["nodes"] if n["id"] == node)
        self.run_engine("act", f"Ich gehe zu {name}")
        return self.turn(f"[Narrator]: {scene}, du stehst vor {name}.\nAT: {name}\nACTIONS: Weiter | Warten")

    def stand(self, node):
        """There, without a patrol on the way."""
        with NEVER:
            return self.go(node)

    def carry(self, *items):
        self.change(inventory=self.state()["player"]["inventory"] + list(items))

    def player(self):
        return self.state()["player"]


class RipperdocTests(Base):
    def test_both_kinds_are_on_the_map(self):
        for lang in ("de", "en"):
            w = world.builtin(lang)
            types = {p["type"]: p for p in w["places"]}
            self.assertTrue(types["ripperdoc"]["known"])
            self.assertFalse(types["blackdoc"]["known"])
            roads = {x for r in w["roads"] for x in r}
            self.assertLessEqual({types["ripperdoc"]["id"], types["blackdoc"]["id"]}, roads)
            self.assertEqual(sum(bool(g.get("military")) for g in w["goods"]), 7)
            self.assertGreaterEqual(sum(g["kind"] == "addon" for g in w["goods"]), 5)
        self.assertLessEqual({"ripperdoc", "blackdoc"}, set(mapview.TYPE_STYLE))

    def test_only_a_ripperdoc_builds_in(self):
        self.carry(world.make_item("implant", 3, "Zielhilfe", "", "Shooting"))
        for place in ("kiosk", "clinic", "markt"):  # a clinic may sell one, but does not build it in as long as there is a ripperdoc
            self.stand(place)
            self.assertIn("NOT DONE: only a Ripperdoc", self.run_engine("equip", "Zielhilfe"), place)
        ui, before = self.stand("ripperdoc"), self.state()
        self.assertIn("Einbauen: Zielhilfe · 180", " ".join(self.buttons(ui)))
        self.assertIn("BUILT IN", self.run_engine("equip", "Zielhilfe"))
        p = self.player()
        self.assertEqual(p["credits"], before["player"]["credits"] - 180)  # 15 % of 1200
        self.assertEqual(self.state()["world_tick"], before["world_tick"] + ripperdoc.TICKS)
        self.assertEqual([c["name"] for c in p["cyberware"]], ["Zielhilfe"])
        self.assertNotIn("type", p["cyberware"][0])
        self.assertEqual(engine.gear_bonus(p, "Shooting"), (2, ["Zielhilfe"]))
        self.assertIn("had Zielhilfe built in", self.run_engine("status"))

    def test_what_is_bought_there_is_built_in_for_nothing(self):
        self.stand("ripperdoc")
        st = self.state()
        shop = next(s for s in st["shops"] if s.get("node") == "ripperdoc")
        shop["stock"] = [{"item": world.make_item("implant", 1, "Altes Auge", "", "Perception"), "price": 350, "qty": 1}]
        self.put(shops=st["shops"])
        self.run_engine("buy", "Altes Auge", shop["name"])
        money = self.player()["credits"]
        self.assertIn("kostenlos", " ".join(self.buttons(self.page())))
        self.run_engine("equip", "Altes Auge")
        p = self.player()
        self.assertEqual((p["credits"], len(p["cyberware"])), (money, 1))
        self.assertNotIn("fitting", p["cyberware"][0])

    def test_without_the_money_nothing_happens(self):
        self.carry(world.make_item("implant", 4, "Teuer", "", "Stealth"))
        self.stand("ripperdoc")
        self.change(credits=10)
        self.assertIn("NOT ENOUGH MONEY", self.run_engine("equip", "Teuer"))
        self.assertEqual((self.player()["credits"], self.player().get("cyberware") or []), (10, []))
        self.assertFalse(next(b for label, b in self.buttons(self.page()).items() if label.startswith("Einbauen: Teuer"))["enabled"])

    def test_it_comes_out_again_there(self):
        self.change(cyberware=["Alt", {"name": "Zielhilfe", "bonus": {"Shooting": 2}, "value": 1200, "addon": {"name": "Tuner", "bonus": {"Shooting": 1}}}])
        self.assertIn("NOT DONE", self.run_engine("unequip", "Zielhilfe"))
        self.stand("ripperdoc")
        self.assertIn("TAKEN OUT", self.run_engine("unequip", "Zielhilfe"))
        p = self.player()
        self.assertEqual(p["cyberware"], ["Alt"])
        self.assertEqual({x["name"]: x["type"] for x in p["inventory"][-2:]}, {"Tuner": "addon", "Zielhilfe": "implant"})

    def test_add_ons_need_nobody(self):
        self.carry(world.make_item("addon", 1, "Zoom", "", "Perception"), world.make_item("addon", 2, "Haftpads", "", "Athletics"))
        self.assertEqual(engine.gear_bonus(self.player(), "Perception")[0], 0)
        self.assertIn("NOT DONE", self.run_engine("equip", "Zoom"))  # nothing to plug it into
        self.change(cyberware=[{"name": "Angeboren"}, {"name": "Auge", "bonus": {"Perception": 2}}])
        self.assertIn("PLUGGED IN: Zoom into Auge", self.run_engine("equip", "Zoom"))
        self.assertEqual(engine.gear_bonus(self.player(), "Perception")[0], 3)
        self.assertIn("NOT DONE", self.run_engine("equip", "Haftpads"))  # one into each
        self.assertIn("Auge with Zoom", self.run_engine("status"))
        self.assertIn("Herausnehmen: Zoom", self.buttons(self.page()))
        self.run_engine("unequip", "Zoom")
        self.assertIn("PLUGGED IN", self.run_engine("equip", "Haftpads"))
        self.assertEqual(engine.gear_bonus(self.player(), "Perception")[0], 2)

    def test_the_secret_one_has_what_nobody_else_has(self):
        for place in ("ripperdoc", "clinic", "markt"):
            self.stand(place)
        self.assertFalse([r for s in self.state()["shops"] for r in s["stock"] if r["item"].get("military")])
        self.stand("untergrund")
        shop = next(s for s in self.state()["shops"] if s.get("node") == "untergrund")
        special = [r for r in shop["stock"] if r["item"].get("military")]
        self.assertEqual(len(special), 3)
        self.assertEqual(sorted(special[0]["item"]["bonus"].values()), [2, 3])
        self.run_engine("buy", special[0]["item"]["name"], shop["name"])
        self.assertIn("BUILT IN", self.run_engine("equip", special[0]["item"]["name"]))
        self.assertTrue(police.forbidden(self.player())[0][1])
        self.put(world_tick=self.state()["world_tick"] + engine.RESTOCK)
        self.stand("untergrund")  # new goods, still something special
        self.assertTrue([r for s in self.state()["shops"] if s.get("node") == "untergrund" for r in s["stock"] if r["item"].get("military")])

    def test_every_kind_of_shop_has_its_own_shelves(self):
        for shop, plan in world.SHELVES.items():
            for _ in range(40):
                got = [("military" if r["item"].get("military") else world._kind(r["item"])) for r in world.stock(world.shelf(world.SHOP_KINDS[shop], shop == "blackdoc"))]
                self.assertEqual(set(got), set(plan), shop)
                for kind, (least, most) in plan.items():
                    self.assertTrue(least <= got.count(kind) <= most, (shop, kind, got))
        self.assertEqual(set(world.shelf(["gun"])), {"gun"})  # somebody the story brings

    def test_a_new_delivery(self):
        plan = world.shelf(world.SHOP_KINDS["ripperdoc"])
        old = world.stock(plan)
        new = world.stock(plan, keep=old[:4])
        names = [r["item"]["name"] for r in new]
        self.assertLessEqual({r["item"]["name"] for r in old[:4]}, set(names))
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual({world._kind(r["item"]) for r in new}, set(plan))
        ui = json.dumps(self.stand("ripperdoc")["tabs"]["shop"], ensure_ascii=False)
        self.assertLess(ui.index('"Implantate"'), ui.index("Module für Implantate"))

    def test_better_modules_help_twice(self):
        g = {"kind": "addon", "tier": 3, "name": "Schockpuffer", "skill": "Toughness", "second": "Melee"}
        self.assertEqual(world.thing(g)["bonus"], {"Toughness": 1, "Melee": 1})
        self.assertEqual(world.thing(g | {"tier": 4})["bonus"], {"Toughness": 2, "Melee": 1})
        self.assertEqual(world.thing(g | {"tier": 1})["bonus"], {"Toughness": 1})

    def test_one_hears_of_it_by_asking_around(self):
        self.assertNotIn("untergrund", {n["id"] for n in self.state()["map"]["nodes"] if n["discovered"]})
        self.run_engine("act", "Ich höre mich um")
        with dice(5, 5):
            self.assertIn("Kalter Schnitt", self.run_engine("check", "Streetwise", "8"))
        self.assertTrue(next(n for n in self.state()["map"]["nodes"] if n["id"] == "untergrund")["discovered"])
        self.assertIn("Kalter Schnitt", json.dumps(self.turn("[Narrator]: Jemand flüstert dir eine Adresse zu."), ensure_ascii=False))

    def test_a_running_game_gets_the_places(self):
        st = self.state()
        new = {"ripperdoc", "untergrund"}
        st["map"]["nodes"] = [n for n in st["map"]["nodes"] if n["id"] not in new]
        st["map"]["edges"] = [e for e in st["map"]["edges"] if not set(e) & new]
        old = len(st["map"]["edges"])
        rpgpaths.save_json(rpgpaths.STATE_PATH, st)
        _, msgs = savecheck.check()
        self.assertTrue(any("Zweite Haut" in m and "Kalter" not in m for m in msgs), msgs)
        st = self.state()
        self.assertLessEqual(new, {n["id"] for n in st["map"]["nodes"]})
        self.assertEqual(len(st["map"]["edges"]), old + 5)
        self.assertFalse(savecheck.check()[1])  # only once
        self.assertTrue(mapview.route(st, "safehouse", "ripperdoc"))

    def test_a_world_without_one(self):
        """Made before there were ripperdocs: whoever comes closest does it."""
        st = self.state()
        st["map"]["nodes"] = [n for n in st["map"]["nodes"] if n["type"] not in ("ripperdoc", "blackdoc")]
        self.assertEqual(ripperdoc.kinds(st), ("clinic",))
        st["map"]["nodes"] = [n for n in st["map"]["nodes"] if n["type"] != "clinic"]
        self.assertEqual(ripperdoc.kinds(st), ("market",))

    def test_one_who_comes_with_the_story(self):
        self.carry(world.make_item("implant", 1, "Auge", "", "Perception"))
        self.turn('[Narrator]: Ein Van hält, die Tür geht auf.\nDO: shop "Doc Vex" ripperdoc')
        self.assertIn("BUILT IN", self.run_engine("equip", "Auge"))

    def test_goods_of_a_made_world(self):
        rows = [{"kind": k, "tier": n, "name": f"{k} {n}", "skill": "Stealth"} for k in ("gun", "blade", "armor", "medicine", "tool") for n in (1, 2, 3, 4)] + [
            {"kind": "implant", "tier": 4, "name": "Kriegsrune", "skill": "Melee", "second": "Toughness", "military": True}]
        found = world.check_goods(json.dumps(rows))
        rune = world.thing(next(g for g in found if g["name"] == "Kriegsrune"))
        self.assertEqual((rune["bonus"], rune["military"]), ({"Melee": 3, "Toughness": 2}, True))
        rpgpaths.save_json(world.GOODS_PATH, {"goods": [g for g in found if not g.get("military")]})  # a list from before: filled up
        self.assertTrue([g for g in world.goods() if g["kind"] == "addon"] and [g for g in world.goods() if g.get("military")])


class PoliceTests(Base):
    def setUp(self):
        super().setUp()
        self.stand("kiosk")
        self.change(skills={"Shooting": 2, "Stealth": 2}, cyberware=[world.thing({"kind": "implant", "tier": 4, "name": "Sturm-Servos", "skill": "Melee", "military": True})])
        self.change(cyberware=[ripperdoc.bare(self.player()["cyberware"][0])])
        self.put(world_tick=100)

    def caught(self):
        with ALWAYS:
            return self.go("bahnhof")

    def answer(self, *args, scene="Die Streife blättert in deinen Daten"):
        self.run_engine("act", *args)
        return self.turn(f"[Narrator]: {scene}.\nAT: Magnetbahnhof")

    def test_now_and_then_by_chance(self):
        with NEVER:
            self.assertNotIn("Eine Streife", json.dumps(self.go("bahnhof"), ensure_ascii=False))
        self.assertFalse(engine.controlled(self.state()))
        self.put(patrol=100, world_tick=101)
        with ALWAYS:  # not at every corner
            self.assertFalse(police.comes(self.state(), True))
        self.put(patrol=None)
        with ALWAYS:
            self.assertTrue(police.comes(self.state(), True))
            for node in ("safehouse", "rostengel", "hafen", "untergrund"):
                self.assertFalse(police.comes(self.state() | {"location": {"node": node, "name": "x"}}, True), node)

    def test_whoever_is_clean_goes_on(self):
        self.change(cyberware=[{"name": "Auge", "bonus": {"Perception": 1}}])
        ui = self.caught()
        self.assertIn("Nichts gefunden", json.dumps(ui, ensure_ascii=False))
        self.assertFalse(engine.controlled(self.state()))
        self.assertIn("scanned by a patrol", self.run_engine("status"))

    def test_four_ways_on_the_screen(self):
        ui = self.caught()
        self.assertTrue(engine.controlled(self.state()))
        found = [b["cmd"][2] for b in self.buttons(ui).values() if b.get("cmd", [])[:2] == ["act", "--law"]]
        self.assertEqual(sorted(found), ["bribe", "hold", "slip", "talk"])
        self.assertIn("A PATROL", self.run_engine("status"))

    def test_giving_in_costs_a_fine(self):
        self.caught()
        money = self.player()["credits"]
        self.answer("--law", "hold")
        p = self.player()
        self.assertEqual(p["credits"], money - 720)  # 20 % of 3600
        self.assertEqual(len(p["cyberware"]), 1)  # nobody cuts it out
        self.assertFalse(engine.controlled(self.state()))

    def test_the_dice_decide(self):
        self.caught()
        money = self.player()["credits"]
        with dice(6, 5):
            self.answer("--law", "slip")
        self.assertEqual((self.player()["credits"], engine.controlled(self.state())), (money, False))
        self.put(patrol=None)
        self.stand("kiosk")
        self.carry(world.thing({"kind": "implant", "tier": 4, "name": "Loses Teil", "skill": "Stealth", "military": True}))
        self.caught()
        with dice(1, 2):
            ui = self.answer("Ich verschwinde heimlich in der Menge")
        self.assertEqual(self.player()["credits"], money - 2160)  # half as much again, for two of them
        self.assertNotIn("Loses Teil", [x["name"] for x in self.player()["inventory"]])
        self.assertIn("Beschlagnahmt: Loses Teil", json.dumps(ui, ensure_ascii=False))

    def test_a_bribe(self):
        self.caught()
        money = self.player()["credits"]
        with dice(6, 5):
            self.answer("Ich will die Beamten bestechen")
        self.assertEqual(self.player()["credits"], money - 360)

    def test_what_was_typed(self):
        for text, move in (("Ich halte still und lasse sie machen", "hold"), ("Ich renne weg", "slip"), ("Ich schieße auf den Polizisten", "fight"), ("Ich stecke ihm Geld zu", "bribe"),
                           ("Ich erkläre, dass das ein medizinisches Gerät ist", "talk"), ("I comply", "hold"), ("I run away", "slip"), ("I offer them 200 credits", "bribe"),
                           ("I tell them it is a medical device", "talk"), ("I punch him", "fight"), ("Ich schaue auf die Uhr", None)):
            self.assertEqual(engine.law_move(text), move, text)
        self.assertEqual(engine.law_move("Lauf!", {"to": "Juna", "words": "Lauf!"}), None)
        self.assertEqual(engine.law_move("Alles legal.", {"to": "", "words": "Alles legal."}), "talk")

    def test_nobody_leaves_before_it_is_settled(self):
        self.caught()
        self.run_engine("act", "Ich schaue auf die Uhr")
        self.turn("[Narrator]: Du bist wieder zu Hause im Safehouse.\nAT: Safehouse")
        self.assertEqual(self.state()["location"]["node"], "bahnhof")
        self.assertTrue(engine.controlled(self.state()))

    def test_fighting_the_law(self):
        self.caught()
        with dice(6, 5, 1):
            self.answer("Ich schieße auf den Polizisten")
        self.assertTrue(engine.foes(self.state()))
        self.assertFalse(engine.controlled(self.state()))
        self.assertTrue(all("Stadtpolizei" in x["name"] and x["level"] == "tough" for x in engine.foes(self.state())))

    def test_the_story_books_nothing_twice(self):
        self.caught()
        money = self.player()["credits"]
        self.run_engine("act", "--law", "hold")
        self.turn("[Narrator]: Der Beamte nickt.\nAT: Magnetbahnhof\nDO: credits -720 | item remove \"Pistole\"")
        self.assertEqual(self.player()["credits"], money - 720)
        self.assertIn("Pistole", [x["name"] for x in self.player()["inventory"]])

    def test_other_worlds_have_their_own(self):
        with mock.patch.object(world, "extra", lambda key: {"police": "Inquisition", "doctor": "Runenstecher"}.get(key)):
            self.assertEqual((police.word(), ripperdoc.word()), ("Inquisition", "Runenstecher"))
            self.assertTrue(police.is_one("Inquisition"))
        with mock.patch.object(world, "extra", lambda key: None):
            self.assertEqual(police.word(), "Wache")


if __name__ == "__main__":
    unittest.main()

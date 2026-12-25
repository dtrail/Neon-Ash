"""Fights, shops and worlds: everything where the model brings the names and the scripts the numbers."""
import contextlib
import io
import json
import os
import shutil
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_game  # noqa: E402
from client import SAVE  # noqa: E402

import engine  # noqa: E402
import gm  # noqa: E402
import hud  # noqa: E402
import rpgpaths  # noqa: E402
import world  # noqa: E402

WORLD = {
    "name": "Salzkrone", "about": "Inseln und Flüche.", "setting": "Eine Inselkette um 1720. " * 6, "currency": "Dublonen", "time": "Tag 1, 08:00",
    "skills": {"Hacking": "Schlösser", "Shooting": "Schießen", "Unsinn": "x"}, "implants": "Tattoos",
    "roles": [{"name": n, "about": "…", "skills": ["Schlösser", "Melee", "Stealth"], "trait": "Seebeine", "gear": [
        {"kind": "blade", "name": "Entermesser"}, {"kind": "tool", "name": "Dietrich", "skill": "Schlösser"}, {"kind": "kanone", "name": "x"}, "y"]}
        for n in ("Freibeuter", "Navigatorin", "Schmuggler", "Schmuggler")],
    "places": [{"name": "Kajüte", "type": "home", "danger": 1, "near": ["Hafen"]}, {"name": "Hafen", "type": "market", "danger": 2, "near": ["Kajüte", "Taverne"]},
               {"name": "Taverne", "type": "bar", "danger": "3", "near": []}, {"name": "Bucht", "type": "lagune", "danger": 99, "near": ["Nirgendwo"]},
               {"name": "Ruine", "type": "ruin", "near": "Bucht"}, {"name": "Fort", "type": "power", "danger": 4, "near": ["Ruine"]}],
    "factions": ["Krone", "Bruderschaft", 7], "foes": [{"name": "Seewolf", "level": "weak"}, {"name": "Kapitän Rabe", "level": "gott"}],
    "picture_style": "oil painting, golden light"}


def goods_list(n=30):
    return "Gern! [" + ",\n".join(json.dumps({"kind": list(world.ITEMS)[i % 7], "tier": i % 4 + 1, "name": f"Ware {i}", "about": "alt", "skill": "Stealth", "price": 1})
                                  for i in range(n)) + ',\n{"kind": "gun", "ti'


class Base(unittest.TestCase):
    def setUp(self):
        for f in ("history.jsonl", "open_turn.json", "latest_scene.json", "log.md", "state.json", "world.json", "goods.json", "creation_draft.json"):
            if os.path.exists(os.path.join(SAVE, f)):
                os.remove(os.path.join(SAVE, f))
        shutil.rmtree(world.WORLDS_DIR, ignore_errors=True)
        world.start_save("de")
        self.change(hp=12, max_hp=12, armor=0, credits=500, name="Vex", role="Hacker", stats={"REF": 1}, skills={"Shooting": 2},
                    inventory=[{"name": "Pistole", "type": "weapon", "damage": "1d6", "skill": "Shooting", "value": 60}], equipped={"weapon": "Pistole"})

    def state(self):
        return rpgpaths.load_json(rpgpaths.STATE_PATH)

    def change(self, **player):
        st = self.state()
        st["character_created"] = True
        st["player"].update(player)
        rpgpaths.save_json(rpgpaths.STATE_PATH, st)

    def run_engine(self, *args):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            engine.main(list(args))
        return out.getvalue()

    def turn(self, scene):
        import turn
        with contextlib.redirect_stdout(io.StringIO()):
            turn.finish(scene)
        return self.page()

    def page(self):
        return hud.page(self.state(), lambda items: ({}, False))

    def buttons(self, ui):
        found = []

        def walk(x):
            if isinstance(x, dict):
                if x.get("type") == "button":
                    found.append(x)
                x = list(x.values())
            if isinstance(x, list):
                for y in x:
                    walk(y)
        walk(ui)
        return {b["label"]: b for b in found}


class FightTests(Base):
    def fight(self, do='foe "Rostengel" normal'):
        return self.turn(f"[Narrator]: Jemand zieht ein Messer und kommt näher.\nACTIONS: Schießen [attack 13] | Reden [Persuasion 10]\nDO: {do}")

    def test_the_script_runs_the_fight(self):
        ui = self.fight()
        labels = list(self.buttons(ui["buttons"]))
        self.assertTrue(labels[0].startswith("Rostengel angreifen · "))
        self.assertFalse(any(x.startswith("Schießen") for x in labels))  # the script's attack has the true chance
        self.assertTrue(any(x.startswith("Reden") for x in labels))
        with mock.patch("random.randint", side_effect=[5, 4, 2, 1, 1]):  # hit for 2, the opponent rolls a double one
            out = self.run_engine("act", "--fight", "attack", "Rostengel")
        self.assertIn("Rostengel takes 2, still standing", out)
        self.assertIn("Rostengel misses", out)
        self.assertEqual(self.state()["fight"]["foes"][0]["hp"], 4)
        with mock.patch("random.randint", side_effect=AssertionError("rolled twice")):  # a failed request repeats nothing
            self.assertIn("takes 2", self.run_engine("act", "--fight", "attack", "Rostengel"))
        ui = self.turn("[Narrator]: Er taumelt, fängt sich und hebt das Messer.\nACTIONS: Reden\nDO: damage 5 | foe \"Rostengel\" normal")
        self.assertEqual(self.state()["player"]["hp"], 12)  # the hits of the round were booked by the script
        self.assertEqual(len(self.state()["fight"]["foes"]), 1)
        self.assertIn("Gegner am Zug", json.dumps(ui["chat"][-1], ensure_ascii=False))

    def test_victory_brings_loot_once_and_the_dead_stay_down(self):
        self.fight('foe "Kampfdrohne" tough')
        st = self.state()
        st["fight"]["foes"][0]["hp"] = 1
        rpgpaths.save_json(rpgpaths.STATE_PATH, st)
        with mock.patch("random.randint", return_value=5):
            out = self.run_engine("act", "--fight", "attack", "Kampfdrohne")
        self.assertIn("FIGHT WON", out)
        self.assertNotIn("STRIKE BACK", out)
        p = self.state()["player"]
        self.assertEqual((p["credits"], p["xp"], self.state()["fight"]), (650, 1, None))
        ui = self.turn('[Narrator]: Die Drohne stürzt in den Regen und liegt still.\nACTIONS: Weiter\nDO: foe "Kampfdrohne" tough')
        self.assertFalse(self.state()["fight"])
        self.assertIn("Kampf gewonnen", json.dumps(ui["chat"][-1], ensure_ascii=False))

    def test_many_names_and_levels(self):
        self.fight('foe "Schläger" weak 3 | foe "Boss Karl" endgegner | foe Ratte | foe "Noch einer" weak')
        self.assertEqual([(x["name"], x["level"]) for x in self.state()["fight"]["foes"]], [
            ("Schläger 1", "weak"), ("Schläger 2", "weak"), ("Schläger 3", "weak"), ("Boss Karl", "boss"), ("Ratte", "normal")])
        self.run_engine("foe", "gone", "Karl")
        self.run_engine("foe", "hurt", "Ratte", "99")
        self.assertEqual([x["name"] for x in engine.foes(self.state())], ["Schläger 1", "Schläger 2", "Schläger 3"])
        self.run_engine("fight", "end")
        self.assertFalse(engine.foes(self.state()))

    def test_a_failed_escape_is_no_victory(self):
        self.fight('foe "Schläger" normal 2')
        flee = {"action": "Fliehen", "at": 1, "did": [], "rolls": [{"on": "Athletics", "ok": False, "dv": 10}, {"foes": [["Schläger 1", 0]]}]}
        before, here = self.state()["player"], self.state()["location"]
        for n, do in enumerate(('foe gone "Schläger 1"', 'foe down "Schläger 2"', "fight end", 'foe hurt "Schläger 1" 99')):
            rpgpaths.save_json(rpgpaths.OPEN_TURN_PATH, flee)
            self.turn(f"[Narrator]: {'Du rennst ' * (n + 2)} und sie verlieren dich, Versuch {n}.\nACTIONS: Weiter\nHERE: nobody\nAT: Datenfluss\nDO: {do}")
            self.assertEqual(len(engine.foes(self.state())), 2, do)
        p = self.state()["player"]
        self.assertEqual((p["credits"], p["xp"], self.state()["location"]), (before["credits"], before["xp"], here))
        # no roll has failed: they may give up, but who walks away leaves no loot
        self.turn('[Narrator]: Sirenen. Die beiden sehen sich an und laufen davon.\nACTIONS: Weiter\nDO: foe gone "Schläger 1" | foe gone "Schläger 2"')
        p = self.state()["player"]
        self.assertEqual((engine.foes(self.state()), p["credits"], p["xp"]), ([], before["credits"], before["xp"]))

    def test_told_again_is_not_more(self):
        for _ in range(3):
            self.fight('foe "Wache" weak 2 | shop "Rosa" weapons')
        self.assertEqual(len(engine.foes(self.state())), 2)
        self.assertEqual(len(self.state()["shops"]), 1)

    def test_cover_flight_and_a_good_idea(self):
        self.fight()
        with mock.patch("random.randint", side_effect=[6, 5]):  # 11 + 2 against 10 + REF 1 + cover 3
            self.assertIn("misses", self.run_engine("act", "--fight", "cover"))
        self.assertTrue(self.state()["fight"]["aim"])
        self.turn("[Narrator]: Kugeln schlagen in den Beton, du bleibst unten.\nACTIONS: Reden [Persuasion 10]")
        with mock.patch("random.randint", side_effect=[6, 6]):
            out = self.run_engine("act", "--pick", "Reden")
        self.assertIn("SUCCESS", out)
        self.assertNotIn("STRIKE BACK", out)
        self.turn("[Narrator]: Der Mann zögert und senkt das Messer ein Stück.\nACTIONS: Reden")
        with mock.patch("random.randint", side_effect=[6, 5]):
            self.assertIn("ESCAPED", self.run_engine("act", "--fight", "flee"))
        self.assertFalse(self.state()["fight"])

    def test_typed_words_in_a_fight_cost_the_round(self):
        self.fight()
        out = self.run_engine("act", "Ich rede auf ihn ein")  # nothing the script would roll by itself, the model may still ask for it
        self.assertIn("RESULT of this action: THEY STRIKE BACK", out)
        self.assertNotIn("ROLLED", out)
        self.assertRegex(self.run_engine("try", "Athletics 10"), "^ROLLED")
        self.assertEqual(sum("foes" in r for r in rpgpaths.load_dict(rpgpaths.OPEN_TURN_PATH)["rolls"]), 1)

    def test_going_down_ends_no_game(self):
        self.change(hp=1, credits=400)
        self.fight('foe "Cyborg" boss')
        with mock.patch("random.randint", side_effect=[1, 2, 6, 6, 5, 5]):
            out = self.run_engine("act", "--fight", "attack", "Cyborg")
        self.assertIn("FIGHT LOST", out)
        self.assertFalse(self.state()["fight"])
        self.turn("[Narrator]: Dir wird schwarz vor Augen, der Regen wird leise.\nACTIONS: Aufwachen | Träumen")
        out = self.run_engine("act", "--pick", "Aufwachen")
        self.assertIn("HOURS LATER", out)
        p = self.state()["player"]
        self.assertEqual((p["hp"], p["credits"], p["conditions"]), (4, 300, []))

    def test_a_typed_deed_in_a_fight_is_rolled_by_the_script(self):
        """2026-12-16: the player disarmed a guard with luck switched on. The model asked for no roll: a free success, no luck spent."""
        self.fight('foe "Konzernwache" normal')
        self.run_engine("luck")
        with mock.patch("random.randint", side_effect=[3, 1, 4]):  # 7 + Melee 0 against 9: not enough; then they strike
            with mock.patch.object(engine, "foes_act") as strike:
                out = self.run_engine("act", "Mit der freien Hand zieh ich den Konzerne mit einem ruck herunter und enteaffne ihn.")
        self.assertRegex(out, "CHECK Melee .*with luck → 7 → FAILURE vs DV 9")
        self.assertTrue(strike.called)
        self.assertEqual(self.state()["player"]["luck"], {"cur": 2, "max": 3, "on": False})

    def test_what_a_typed_deed_rests_on(self):
        self.fight('foe "Wache" normal | foe "Drohne" normal')
        for words, sid in (("Ich schieße auf die Drohne", "Shooting"), ("Ich springe über den Tresen", "Athletics"), ("ich verstecke mich hinter der Kiste", "Stealth"),
                           ("I hack the drone", "Hacking"), ("Irgendwas Verrücktes", "Athletics"), ("Ich warte ab", None), ("Ich ergebe mich", None),
                           ("Ich sage nichts", None), ("Ich überrede ihn aufzugeben", "Persuasion"), ("Ich trete ihm die Waffe weg", "Melee")):
            self.assertEqual(engine.deed(words), sid, words)
        with mock.patch("random.randint", side_effect=[5, 5, 2]), mock.patch.object(engine, "foes_act"):
            self.assertIn("Drohne takes 2", self.run_engine("act", "Ich schieße auf die Drohne"))  # with the gun in the hand: a real attack

    def test_a_blow_without_a_weapon_for_it_hurts_as_well(self):
        """2026-12-17: "Im Nahkampf zuschlagen" with a gun in the hand succeeded and did nothing."""
        self.fight('foe "Wache" normal')
        with mock.patch("random.randint", side_effect=[5, 5, 2]), mock.patch.object(engine, "foes_act") as strike:
            self.assertIn("HIT with bare hands: Wache takes 2", self.run_engine("act", "Ich schlage ihm ins Gesicht"))
            self.assertFalse(strike.called)  # that close it takes their chance
        self.run_engine("item", "add", "Messer", "--damage", "1d6")
        with mock.patch("random.randint", side_effect=[5, 5, 3]), mock.patch.object(engine, "foes_act") as strike:
            self.assertIn("HIT with Messer: Wache takes 3", self.run_engine("act", "Ich steche zu"))
            self.assertTrue(strike.called)

    def test_whoever_gets_away_has_no_fight_any_more(self):
        """2026-12-17: only the script's own button ended it, an option or typed words did not."""
        scene = '[Narrator]: %s. Jemand zieht ein Messer und kommt näher.\nACTIONS: Zur Tür flüchten [Athletics 10] | Über die Theke springen [Athletics 10]\nDO: foe "Wache" normal'
        for action, over in ((("--pick", "Zur Tür flüchten"), True), (("--pick", "Über die Theke springen"), False), (("Ich muss hier verschwinden",), True),
                             (("Ich laufe weg",), True), (("Ich laufe ihm in den Weg",), False), (("Ich lasse ihn nicht entkommen und renne los",), False)):
            self.turn(scene % f"Davor: {action[-1]}")  # the same scene again would book nothing
            self.assertTrue(engine.foes(self.state()))
            with mock.patch("random.randint", return_value=5), mock.patch.object(engine, "foes_act"):
                self.run_engine("act", *action)
            self.assertEqual(not engine.foes(self.state()), over, action)
            self.run_engine("fight", "end")

    def test_another_place_leaves_the_fight_behind(self):
        there = [n["name"] for n in self.state()["map"]["nodes"] if n["id"] != self.state()["location"]["node"]]
        self.fight('foe "Wache" normal')
        self.turn("[Narrator]: Er weicht ins Treppenhaus aus, die Wache folgt ihm.\nACTIONS: a | b\nAT: Treppenhaus")
        self.assertEqual(len(engine.foes(self.state())), 1)  # a spot of the same place
        self.turn(f"[Narrator]: Draußen. Niemand folgt, aber hier wartet schon wer.\nACTIONS: a | b\nAT: {there[0]}\nDO: foe \"Schläger\" weak")
        self.assertEqual([x["name"] for x in engine.foes(self.state())], ["Schläger"])
        self.turn(f"[Narrator]: Weiter durch den Regen, endlich ist es still.\nACTIONS: a | b\nAT: {there[1]}")
        self.assertIsNone(self.state()["fight"])

    def test_down_by_the_story_ends_the_fight(self):
        self.fight('foe "Wache" normal | damage 99')
        self.assertEqual((self.state()["player"]["hp"], self.state()["fight"]), (0, None))

    def test_the_end_of_a_lost_fight_is_told(self):
        """2026-12-17: the game master forgot to tell that the player went down. The next action vanished, hours and a place further, paid twice."""
        self.fight('foe "Wache" tough')
        self.change(hp=1, credits=400, luck={"cur": 3, "max": 3, "on": False})
        with mock.patch("random.randint", side_effect=[1, 2] + [6] * 9):
            self.assertIn("END of the fight", self.run_engine("act", "Ich schlage zu"))
        ui = self.turn("[Narrator]: Die Wache rammt dir den Ellenbogen in die Rippen.\nACTIONS: Schießen [attack 13] | Reden")
        self.assertEqual([b["label"] for b in ui["buttons"]], ["Wieder zu mir kommen"])
        self.assertEqual(ui["chat"][-1]["ui"][-1]["title"], "💀 Kampf verloren")  # below the text
        self.assertEqual(ui["stage"]["lines"][-1]["ui"][0]["title"], "💀 Kampf verloren")
        self.run_engine("luck")
        place = self.state()["location"]["name"]
        out = self.run_engine("act", "Ich drücke ab")
        self.assertIn("did NOT happen", out)
        self.assertIn(f"wakes up where they fell: {place}", out)
        ui = self.turn("[Narrator]: Stunden später öffnest du die Augen, die Taschen sind leer.\nACTIONS: Aufstehen | Liegen\n"
                       "DO: credits -100 | damage 3 | condition add Bewusstlos | item add Verband")
        p = self.state()["player"]
        self.assertEqual((p["credits"], p["hp"], p["conditions"], p["luck"]["cur"]), (300, p["max_hp"] // 3, [], 3))
        self.assertTrue(any(i["name"] == "Verband" for i in p["inventory"]))
        card = next(x for x in ui["chat"][-1]["ui"] if x.get("title") == "⏳ Du warst bewusstlos")
        for part in ("4 Stunden", "100", "letzte Aktion", "3 übrig"):
            self.assertIn(part, card["message"])

    def test_waking_up_by_the_button_loses_no_action(self):
        self.fight('foe "Wache" normal | damage 99')
        self.assertTrue(any("fell" in r for r in hud.history()[-1]["rolls"]))  # rolled while the scene was booked
        self.assertNotIn("did NOT happen", self.run_engine("act", "Wieder zu mir kommen"))

    def test_words_that_only_look_like_a_deed(self):
        for words, sid in (("Ich ergebe mich und hebe die Hand", None), ("I surrender and put my hands up", None), ("Ich gebe auf", None), ("Ich sage ihm, er soll nicht schießen", None),
                           ("Ich rede auf ihn ein und schlage dann zu", "Melee"), ("Ich nehme mein Handy und rufe Mira an", None), ("I turn right and wait", None),
                           ("I kick the guard on the right", "Melee"), ("Ich laufe ins Haus", "Athletics"), ("Ich greife nach dem Rucksack", "Athletics")):
            self.assertEqual(engine.deed(words), sid, words)

    def test_a_deed_is_not_said(self):
        """2026-12-17: the guard was picked below the story and "Ich halte ihn mit der Waffe in Schach" was told to him, without a roll."""
        self.fight('foe "Wache" normal | foe "Drohne" normal')
        st = self.state()
        for words, said in (("Ich halte ihn mit der Waffe in Schach", False), ("Ich schlage zu", False), ("Gib auf!", True), ('"Ich schieße!"', True),
                            ("Ich schieße, wenn du dich bewegst", True), ("Ich warne Sie", True), ("I hit him", False), ("I warn you", True)):
            self.assertEqual(engine.spoken(st, words), said, words)
        self.assertIn(engine.deed("Ich halte ihn mit der Waffe in Schach"), ("Intimidation", "Persuasion"))  # what these rules have
        sent = []
        with mock.patch.object(gm, "start", lambda args, sett: sent.append(args) or mock.Mock(id="1")):
            for words in ("Ich schlage zu", "Gib auf!"):
                gm.press({"text": words, "to": "Drohne"}, {})
        self.assertEqual(sent, [["Ich schlage zu (Drohne)"], ["--say", "Drohne", "Gib auf!"]])
        with mock.patch.object(engine, "foes_act"):  # shouted in quotes: nobody is shot
            self.assertNotIn("CHECK", self.run_engine("act", '"Ich schieße gleich!"'))
        self.assertTrue(engine.spoken({}, "Ich suche Arbeit"))  # no fight: whoever is picked is spoken to

    def test_luck_counts_for_typed_words_without_asking_the_model(self):
        self.turn("[Narrator]: Ein Terminal summt in der Ecke des Raumes.\nACTIONS: a | b")
        self.run_engine("luck")
        self.assertNotIn("CHECK", self.run_engine("act", "Ich sehe mich um"))  # nothing that tells the skill: the model decides
        self.assertIn("CHECK Hacking", self.run_engine("act", "Ich hacke das Terminal"))
        self.assertEqual(self.state()["player"]["luck"]["cur"], 2)
        self.assertNotIn("CHECK", self.run_engine("act", "Ich hacke die Tür"))  # luck is off again

    def test_no_rest_in_a_fight(self):
        self.fight()
        self.assertIn("NOT DONE", self.run_engine("rest"))


class ShopTests(Base):
    def test_a_shop_on_the_map_opens_when_the_player_comes(self):
        self.assertEqual(self.page()["tabs"]["shop"], [])
        self.turn("[Narrator]: Dichtes Gedränge zwischen den Ständen, es riecht nach Öl.\nAT: Schwarzmarkt\nACTIONS: Weiter")
        (shop,) = self.state()["shops"]
        self.assertGreaterEqual(len(shop["stock"]), 5)
        ui = self.page()
        self.assertTrue(any(x.startswith("🛒") for x in self.buttons(ui["buttons"])))
        stock = [r["item"]["name"] for r in shop["stock"]]
        self.turn("[Narrator]: Du gehst zurück, die Tür fällt schwer ins Schloss.\nAT: Safehouse\nACTIONS: Weiter")
        self.assertEqual(self.page()["tabs"]["shop"], [])
        self.turn("[Narrator]: Wieder der Markt, dieselben Stände, derselbe Rauch.\nAT: Schwarzmarkt\nACTIONS: Weiter")
        self.assertEqual([r["item"]["name"] for r in self.state()["shops"][0]["stock"]], stock)  # still the same goods
        st = self.state()
        st["world_tick"] += engine.RESTOCK
        rpgpaths.save_json(rpgpaths.STATE_PATH, st)
        engine.settle()
        self.assertNotEqual([r["item"]["name"] for r in self.state()["shops"][0]["stock"]], stock)

    def trader(self):
        self.turn('[Narrator]: Eine Frau klappt ihren Mantel auf, innen glänzt Metall.\nDO: shop "Rosa" Waffen und Medizin\nACTIONS: Weiter')
        return self.state()["shops"][-1]

    def test_buying_selling_haggling_need_no_model(self):
        shop = self.trader()
        self.assertEqual((shop["name"], set(shop["kinds"]), shop["place"]), ("Rosa", {"gun", "blade", "medicine"}, self.state()["location"]["name"]))
        with mock.patch("random.randint", return_value=6):
            self.run_engine("haggle", "Rosa")
        self.assertIn("NOT DONE", self.run_engine("haggle", "Rosa"))
        row = min(self.state()["shops"][-1]["stock"], key=lambda r: r["price"])
        self.assertIn("BOUGHT", self.run_engine("buy", row["item"]["name"], "Rosa"))
        p = self.state()["player"]
        self.assertEqual(p["credits"], 500 - row["price"])
        self.assertIn(row["item"]["name"], [x["name"] for x in p["inventory"]])
        self.assertIn("NOT DONE", self.run_engine("sell", "Pistole", "Rosa"))  # it is in the hand
        self.assertIn("SOLD", self.run_engine("sell", row["item"]["name"], "Rosa"))
        self.assertLess(self.state()["player"]["credits"], 500)  # nobody gets rich by buying and selling
        out = self.run_engine("act", "Weiter")
        self.assertIn(f"bought {row['item']['name']} from Rosa", out)  # the story gets to know it, once
        self.turn("[Narrator]: Rosa nickt und verschwindet im Dampf der Küchen.\nACTIONS: Weiter")
        self.assertNotIn("bought", self.run_engine("act", "Los"))

    def test_what_is_not_there_or_too_dear(self):
        self.trader()
        self.change(credits=0)
        name = self.state()["shops"][-1]["stock"][0]["item"]["name"]
        self.assertIn("NOT ENOUGH MONEY", self.run_engine("buy", name, "Rosa"))
        self.assertIn("NOT DONE", self.run_engine("buy", "Mond", "Rosa"))
        self.assertIn("NOT DONE", self.run_engine("buy", name, "Niemand"))
        self.assertTrue(all(b["enabled"] is False for x, b in self.buttons(self.page()["tabs"]["shop"]).items() if x.startswith("Kaufen")))

    def test_shops_differ_and_numbers_come_from_the_table(self):
        stocks = [tuple(r["item"]["name"] for r in world.stock(world.shelf(("gun", "armor", "gear", "tool")))) for _ in range(12)]
        self.assertGreater(len(set(stocks)), 6)
        for kind, rows in world.ITEMS.items():
            values = [world.make_item(kind, n, "x")["value"] for n in range(1, 5)]
            self.assertEqual(values, sorted(values))
        self.assertEqual(world.make_item("gun", 99, "x")["damage"], "2d6+2")

    def test_implants_are_built_in_and_help(self):
        for n in range(4):
            self.change(inventory=self.state()["player"]["inventory"] + [world.make_item("implant", 4, f"Auge {n}", "", "Perception")])
        p = self.state()["player"]
        self.assertEqual(engine.gear_bonus(p, "Perception")[0], 0)  # not yet
        self.assertIn("NOT DONE", self.run_engine("equip", "Auge 0"))  # not by oneself
        self.change(credits=5000)
        rpgpaths.save_json(rpgpaths.STATE_PATH, self.state() | {"location": {"name": "Ripperdoc", "node": "ripperdoc"}})
        self.turn("[Narrator]: Es riecht nach Desinfektion, eine Lampe summt.")
        for n in range(3):
            self.run_engine("equip", f"Auge {n}")
        self.assertIn("NO ROOM", self.run_engine("equip", "Auge 3"))
        p = self.state()["player"]
        self.assertEqual((len(p["cyberware"]), engine.gear_bonus(p, "Perception")[0]), (3, 3))  # the best one counts, not the sum

    def test_old_saves_play_on(self):
        st = self.state()
        for key in ("fight", "shops", "world"):
            st.pop(key, None)
        node = next(n for n in st["map"]["nodes"] if n["id"] == "clinic")
        node |= {"id": "ripperdoc", "type": "ripperdoc"}
        st["location"] = {"name": node["name"], "node": "ripperdoc"}
        st["player"] |= {"role": "Netrunner", "cyberware": ["Alt", {"name": "Neural", "effect": "x"}]}
        rpgpaths.save_json(rpgpaths.STATE_PATH, st)
        ui = self.turn("[Narrator]: Es riecht nach Desinfektion, eine Lampe summt.\nACTIONS: Weiter")
        self.assertTrue(ui["tabs"]["shop"])
        self.assertNotIn("lässt sich gerade nicht anzeigen", json.dumps(ui, ensure_ascii=False))


class WorldTests(Base):
    def test_a_made_world_is_checked_and_completed(self):
        made, wrong = world.check_world("Klar:\n```json\n" + json.dumps(WORLD) + "\n```", "de")
        self.assertEqual(wrong, [])
        self.assertEqual([r["name"] for r in made["roles"]], ["Freibeuter", "Navigatorin", "Schmuggler"])
        self.assertEqual(list(made["roles"][0]["skills"].items())[:2], [("Hacking", 2), ("Melee", 2)])
        self.assertEqual([g["name"] for g in made["roles"][0]["gear"]], ["Entermesser", "Dietrich"])
        self.assertEqual([p["type"] for p in made["places"]], ["home", "market", "bar", "place", "ruin", "power"])
        self.assertEqual([p["danger"] for p in made["places"]], [1, 2, 3, 5, 2, 4])
        self.assertEqual(made["foes"][1]["level"], "normal")
        reached = {made["places"][0]["id"]}
        for _ in made["places"]:
            reached |= {x for r in made["roads"] if reached & set(r) for x in r}
        self.assertEqual(len(reached), 6)  # no place without a way to it
        self.assertEqual(len({(p["x"], p["y"]) for p in made["places"]}), 6)

    def test_useless_answers_say_what_is_wrong(self):
        for raw in ("", "Sorry!", "[]", "{", json.dumps({"name": 5, "places": "x", "roles": None, "skills": []}), json.dumps(WORLD)[:400]):
            made, wrong = world.check_world(raw, "de")
            self.assertIsNone(made)
            self.assertTrue(wrong)

    def test_goods_survive_a_broken_end(self):
        found = world.check_goods(goods_list())
        self.assertEqual(len(found), 30)
        self.assertNotIn("price", found[0])
        self.assertEqual(world.check_goods(goods_list(5)), [])
        self.assertEqual(world.check_goods('[{"kind": "gun"}, {"kind": ["x"], "name": {}}, 7]'), [])


class GeneratorTests(Base):
    """From the player's idea to the first scene, with a pretend provider."""

    @classmethod
    def setUpClass(cls):
        test_game.GameTests.setUpClass.__func__(cls)

    @classmethod
    def tearDownClass(cls):
        test_game.GameTests.tearDownClass.__func__(cls)

    def setUp(self):
        super().setUp()
        self.provider = test_game.Provider
        self.provider.script.clear()
        self.provider.seen.clear()
        gm._fits.clear()
        gm.current, gm.GOODS_TRIES = None, 3
        gm._goods.update(game=None, tries=0)
        test_game.GameTests.use(self, "one", "two")
        self.sett = rpgpaths.load_dict(rpgpaths.SETTINGS_PATH)

    def make(self, *answers, **fields):
        self.run_engine("newgame")
        self.run_engine("language", "de")
        self.provider.script[:] = answers
        return gm.start_world({"wg_idea": "Piraten"} | fields, self.sett, background=False).state()

    def test_idea_to_first_scene(self):
        end = self.make(json.dumps(WORLD), goods_list(), wg_avoid="Spinnen")
        self.assertEqual((end["step"], end["error"]), ("done", ""))
        asked = self.provider.seen[0]["messages"][0]["content"]
        self.assertIn("- Idea: Piraten", asked)
        self.assertIn("- Must NOT appear: Spinnen", asked)
        self.assertNotRegex(asked, r"\{(language|wishes)\}")
        form = json.dumps(self.client.get("/api/page").json()["form"], ensure_ascii=False)
        for want in ("Salzkrone", "Freibeuter", "cc_name"):
            self.assertIn(want, form)
        out = io.StringIO('{"cc_name": "Anne", "cc_gender": "weiblich", "cc_role": "Freibeuter – …"}')
        with mock.patch("sys.stdin", out):
            self.assertIn("300 Dublonen", self.run_engine("create"))
        self.provider.script[:] = [test_game.scene("Eins").replace("Safehouse", "Hafen")]
        gm.start(["los"], self.sett, background=False)
        system = self.provider.seen[-1]["messages"][0]["content"]
        self.assertIn('Game Master of "Salzkrone"', system)
        self.assertIn("Seewolf (weak)", system)
        self.assertNotIn("Neon", system)
        self.assertIn("Schlösser", self.provider.seen[-1]["messages"][1]["content"])
        ui = self.page()
        self.assertIn("Ware ", json.dumps(ui["tabs"]["shop"], ensure_ascii=False))
        self.assertNotIn("lässt sich gerade nicht anzeigen", json.dumps(ui, ensure_ascii=False))
        self.assertEqual(self.provider.script, [])  # the goods are there already: no further request
        self.run_engine("newgame")  # the world stays for the next game
        self.run_engine("language", "de")
        self.assertIn("Salzkrone", json.dumps(hud.creation_form(), ensure_ascii=False))
        self.run_engine("world", "salzkrone")
        self.assertEqual(self.state()["location"]["name"], "Kajüte")
        self.assertTrue(world.has_goods())

    def test_repair_next_model_and_failure(self):
        end = self.make("{}", json.dumps(WORLD), "nichts", goods_list())
        self.assertEqual(end["error"], "")
        self.assertIn("places", self.provider.seen[1]["messages"][-1]["content"])
        end = self.make((500, "kaputt"), "{}", "{}")
        self.assertIn("keine spielbare Welt", end["error"])
        self.assertFalse(self.state().get("world"))  # back at the choice

    def test_goods_come_after_a_scene_and_never_into_another_game(self):
        self.provider.script[:] = [test_game.scene("Eins"), goods_list()]
        gm.start(["los"], self.sett, background=False)
        self.assertTrue(world.has_goods())
        os.remove(world.GOODS_PATH)
        with mock.patch.object(gm, "ask_goods", side_effect=lambda *a: self.change(name="Andere") or world.check_goods(goods_list())):
            gm.stock_up(self.sett)
        self.assertFalse(world.has_goods())

    def test_an_idea_is_needed(self):
        self.run_engine("newgame")
        for press in ({"form": "world", "fields": {"wg_idea": " "}}, {"cmd": ["world", "../../settings"]}):
            self.client.post("/api/play", json=press)
        self.assertFalse(self.state().get("world"))


class SmallThingsTests(Base):
    """Found by the review of 2026-12-17."""

    def test_the_second_of_a_kind_can_be_sold(self):
        st = self.state()
        st["player"] |= {"inventory": [{"name": "Pistole", "type": "weapon", "damage": "1d6", "qty": 2, "value": 60}], "equipped": {"weapon": "Pistole", "armor": None}}
        st["shops"] = [{"name": "Laden", "kinds": ["gun"], "stock": [], "node": st["location"]["node"], "tick": 0}]
        rpgpaths.save_json(rpgpaths.STATE_PATH, st)
        self.assertIn("SOLD", self.run_engine("sell", "Pistole", "Laden"))
        self.assertIn("NOT DONE", self.run_engine("sell", "Pistole", "Laden"))  # the one in the hand stays

    def test_how_models_write_amounts_and_names(self):
        self.run_engine("item", "add", "Medkit", "x2")
        self.assertEqual([i.get("qty") for i in self.state()["player"]["inventory"] if i["name"] == "Medkit"], [2])
        self.turn("[Narrator]: Zwei Leute kommen herein und setzen sich.\nACTIONS: a | b\nHERE: the player, Mira und Dex")
        self.assertEqual([x["name"] for x in self.state()["present"]], ["Mira", "Dex"])


class GearTests(Base):
    """2026-12-17: the body with its slots and the sorted bag."""

    def setUp(self):
        super().setUp()
        self.change(inventory=[{"name": "Lederjacke", "type": "armor", "armor": 1}, {"name": "Einsatzhelm", "type": "armor", "armor": 2}, {"name": "Regenhose", "type": "gear"},
                               {"name": "Taktikstiefel", "type": "armor", "armor": 1}, {"name": "Messer", "type": "weapon", "damage": "1d6"}, {"name": "Stim", "type": "consumable", "qty": 2},
                               {"name": "Auge", "type": "implant", "bonus": {"Perception": 1}}, {"name": "Seil", "type": "gear"}],
                    equipped={"weapon": None, "armor": None}, armor=0, cyberware=[])

    def gear(self):
        return next(n for n in hud.tab_inventory(hud.view(self.state())) if n["type"] == "gear")

    def test_where_things_are_worn(self):
        for name, kind, slot in (("Kletterhandschuhe", "tool", "hands"), ("Laufschuhe", "gear", "feet"), ("Infrarotbrille", "tool", "head"), ("Schutzhut", "gear", "head"), ("Cargohose mit Kevlar", "armor", "legs"),
                                 ("Kevlar", "armor", "armor"), ("Riot helmet", "armor", "head"), ("Rain poncho", "gear", "armor"), ("Seil", "gear", None), ("Suitcase", "gear", None), ("Hosentasche voller Kram", "gear", None),
                                 ("Helmut", "gear", None), ("Katana", "weapon", "weapon"), ("Auge", "implant", "implant"), ("Schuhcreme", "consumable", None)):
            self.assertEqual(world.slot_of({"name": name, "type": kind}), slot, name)
        self.assertEqual(world.slot_of({"name": "Bottes", "type": "armor", "slot": "feet"}), "feet")  # any language: the list of goods says it
        found = world.check_goods(goods_list()[:-1] + ', {"kind": "armor", "tier": 1, "name": "Casque", "slot": "body"}]')
        self.assertEqual(found[-1].get("slot"), "armor")

    def test_the_best_piece_counts_and_a_set_gives_one_more(self):
        for name, armor in (("Lederjacke", 1), ("Einsatzhelm", 2), ("Regenhose", 2), ("Taktikstiefel", 3)):
            self.assertIn("EQUIPPED", self.run_engine("equip", name))
            self.assertEqual(self.state()["player"]["armor"], armor, name)
        self.assertIn("wears: Einsatzhelm, Lederjacke, Regenhose, Taktikstiefel", self.run_engine("status"))
        self.assertIn("TAKEN OFF", self.run_engine("unequip", "Einsatzhelm"))
        self.assertEqual(self.state()["player"]["armor"], 1)
        self.run_engine("item", "remove", "Lederjacke")
        self.assertEqual((self.state()["player"]["armor"], self.state()["player"]["equipped"]["armor"]), (1, None))
        self.assertIn("not equipped", self.run_engine("unequip", "Seil"))

    def test_the_page_can_do_every_move(self):
        self.run_engine("equip", "Lederjacke")
        gear = self.gear()
        self.assertEqual([s["id"] for s in gear["slots"] if s["name"]], ["armor"])
        self.assertEqual(next(s for s in gear["slots"] if s["name"])["off"]["cmd"], ["unequip", "Lederjacke"])
        bag = {x["name"]: x for x in gear["bag"]}
        self.assertEqual({n: x["group"] for n, x in bag.items()}, {"Lederjacke": "wear", "Einsatzhelm": "wear", "Regenhose": "wear", "Taktikstiefel": "wear", "Messer": "weapon",
                                                                  "Stim": "use", "Auge": "implant", "Seil": "other"})
        self.assertEqual({n: x["do"]["cmd"] for n, x in bag.items() if "do" in x}, {"Einsatzhelm": ["equip", "Einsatzhelm"], "Regenhose": ["equip", "Regenhose"], "Taktikstiefel": ["equip", "Taktikstiefel"],
                                                                                   "Messer": ["equip", "Messer"], "Stim": ["act", "--use", "Stim"], "Auge": ["equip", "Auge"]})
        self.assertFalse(bag["Auge"]["do"]["enabled"])
        self.assertIn("Zweite Haut", bag["Auge"]["do"]["hint"])  # where to go for it
        self.assertTrue({x["group"] for x in gear["bag"]} <= {f["id"] for f in gear["filters"]})
        self.assertIn("unequip", gm.MENU)

    def test_an_old_save_with_the_helmet_on_the_chest(self):
        self.change(equipped={"weapon": None, "armor": "Einsatzhelm"}, armor=2)
        self.run_engine("equip", "Einsatzhelm")
        self.assertEqual(self.state()["player"]["equipped"], {"weapon": None, "armor": None, "head": "Einsatzhelm"})


if __name__ == "__main__":
    unittest.main()

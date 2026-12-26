"""Weather: hints for the story, and the one rule that things get wet."""
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_world import WORLD, Base, engine, gm, hud, rpgpaths, world  # noqa: E402

import providers  # noqa: E402
import test_game  # noqa: E402
import weather  # noqa: E402

DECK = {"name": "Ghost-Deck", "type": "tool", "bonus": {"Hacking": 3}, "value": 900}
GUN = {"name": "Pistole", "type": "weapon", "damage": "1d6", "skill": "Shooting", "value": 60}
ROPE = {"name": "Seil", "type": "gear"}


class WeatherTests(Base):
    def setUp(self):
        super().setUp()
        self.change(inventory=[dict(GUN), dict(DECK), dict(ROPE)])

    def go(self, node, name=None):
        st = self.state()
        n = next(x for x in st["map"]["nodes"] if x["id"] == node)
        rpgpaths.save_json(rpgpaths.STATE_PATH, st | {"location": {"name": name or n["name"], "node": node}})

    def badge(self):
        return next(((b["value"], b["color"]) for b in hud.status_card(hud.view(self.state()))["children"][0]["children"]
                     if any(m in b["value"] for m in weather.MARKS.values())), None)

    def item(self, name="Ghost-Deck"):
        return next(x for x in self.state()["player"]["inventory"] if x["name"] == name)

    def row(self, name="Ghost-Deck"):
        gear = next(n for n in hud.tab_inventory(hud.view(self.state())) if n["type"] == "gear")
        return next(x for x in gear["bag"] if x["name"] == name)

    def test_words_for_the_weather(self):
        for words, k in (("rain", "rain"), ("Regen", "rain"), ("heavy rain", "rain"), ("Gewitter", "storm"), ("Schneesturm", "snow"), ("Nebel", "fog"),
                         ("klar", "clear"), ("the rain stops", "clear"), ("kein Regen", "clear"), ("lava", None), ("", None)):
            self.assertEqual(weather.kind(words), k, words)

    def test_the_game_master_sets_it_and_it_stays(self):
        self.assertNotIn("Weather:", self.run_engine("status"))
        self.go("markt")
        self.turn('[Narrator]: Es gießt.\nDO: weather Regen\nLOG: Regen.')
        self.assertEqual(self.state()["weather"]["kind"], "rain")
        self.assertIn("Weather: rain.", self.run_engine("status"))
        st = self.state()
        engine.advance(st, 6)
        self.assertIn("for 3 hours now", weather.told(st, engine.TICK_MINUTES))
        self.assertIn("still rain", self.run_engine("weather", "rain"))
        self.assertIn("Unknown weather", self.run_engine("weather", "lava"))
        self.assertEqual(self.state()["weather"]["kind"], "rain")
        self.run_engine("weather", "clear")
        self.assertIsNone(self.badge())
        self.assertEqual(engine.parse_do('credits -5, weather rain'), [["credits", "-5"], ["weather", "rain"]])

    def test_outside_inside_and_unknown(self):
        self.run_engine("weather", "rain")
        self.go("markt")
        said = self.run_engine("status")
        self.assertIn("Exposed to the rain: Ghost-Deck.", said)
        self.assertIn("Nothing breaks", said)
        self.assertEqual(self.badge(), ("🌧️ Regen", "error"))
        self.go("datenfluss")
        self.assertIn("indoors and dry", self.run_engine("status"))
        self.assertNotIn("xposed", self.run_engine("status"))
        self.assertEqual(self.badge(), ("🌧️ Regen", "secondary"))
        self.go("datenfluss", "Gasse hinter der Bar")
        self.assertIn("The player is outside", self.run_engine("status"))
        for node, name in (("datenfluss", "Irgendwo im Viertel"), ("bahnhof", None)):
            self.go(node, name)
            self.assertIn("Not known whether there is a roof", self.run_engine("status"))
            self.assertEqual(self.badge()[1], "secondary")

    def test_a_spot_of_the_story_has_a_roof_or_not(self):
        for name, roof in (("Sector Two Alleys", False), ("Alley behind the bar", False), ("Back room of the market", True), ("Market hall", True), ("Hinterhof", False), ("Bahnhof", None),
                           ("Under the bridge", True), ("Dach der Klinik", False), ("Werkstatt am Hafen", True), ("Kellerraum", None), ("Synth Squid Stall", None), ("", None)):
            self.assertIs(weather.by_name(name), roof, name)

    def test_the_player_gets_soaked_and_dries(self):
        self.run_engine("weather", "rain")
        self.go("datenfluss", "Dunkle Gasse")
        soaked = lambda: any("durchn" in c for c in self.state()["player"].get("conditions") or [])  # noqa: E731
        self.turn("[Narrator]: Der Regen läuft dir in den Kragen.\nAT: Dunkle Gasse")
        self.assertFalse(soaked())
        self.turn("[Narrator]: Deine Jacke klebt an dir, das Deck tropft.\nAT: Dunkle Gasse")
        self.assertTrue(soaked() and self.item()["wet"])
        self.turn("[Narrator]: Ein Heizlüfter rauscht, es riecht nach Öl.\nAT: Kleine Werkstatt")
        self.assertFalse(soaked() or self.item().get("wet"))

    def test_fog_wets_nothing(self):
        self.go("markt")
        self.run_engine("weather", "fog")
        self.assertNotIn("xposed", self.run_engine("status"))
        self.assertEqual(self.badge(), ("🌫️ Nebel", "secondary"))

    def test_what_minds_the_water(self):
        for it, wet in ((DECK, True), (GUN, False), (ROPE, False), ({"name": "Datapad", "type": "gear"}, True), ({"name": "Kommlink", "type": "gear"}, True),
                        ({"name": "Alte Karte", "type": "gear", "fragile": "water"}, True), ({"name": "Kletterhandschuhe", "type": "tool", "bonus": {"Athletics": 2}}, False),
                        ({"name": "Dietrich-Set", "type": "tool", "bonus": {"Security": 1}}, False), ({"name": "Lockpick set", "type": "tool", "bonus": {"Security": 1}}, False),
                        ({"name": "Werkzeugkoffer", "type": "tool", "bonus": {"Tech": 1}}, False), ({"name": "Toolkit", "type": "tool", "bonus": {"Tech": 1}}, False),
                        ({"name": "Alarm-Attrappe", "type": "tool", "bonus": {"Security": 3}}, True), ({"name": "Elektronischer Dietrich", "type": "tool", "bonus": {"Security": 2}}, True),
                        ({"name": "Kartoffelchips", "type": "gear"}, False), ({"name": "Wolldecke", "type": "gear"}, False), ({"name": "Deck of cards", "type": "gear"}, False),
                        ({"name": "Auge", "type": "implant", "bonus": {"Hacking": 1}}, False), ("Datapad", False)):
            self.assertEqual(weather.sensitive(it), wet, it)

    def test_pack_and_unpack(self):
        self.go("markt")
        self.run_engine("weather", "storm")
        self.assertEqual(self.row()["pack"]["cmd"], ["pack", "Ghost-Deck"])
        self.assertNotIn("pack", self.row("Seil"))
        with mock.patch.object(gm, "busy", return_value=False):
            gm.press({"cmd": self.row()["pack"]["cmd"]}, {})
            self.assertTrue(self.item()["packed"])
            with self.assertRaises(gm.GMError):  # the page can pack, not hand out things
                gm.press({"cmd": ["item", "add", "Railgun"]}, {})
        said = self.run_engine("status")
        self.assertIn("Packed away, safe from water: Ghost-Deck", said)
        self.assertNotIn("Exposed", said)
        self.assertEqual(self.badge()[1], "secondary")
        self.assertEqual(self.row()["pack"]["cmd"], ["unpack", "Ghost-Deck"])
        self.assertTrue(self.row()["packed"])
        self.assertIn("already", self.run_engine("item", "pack", "Ghost-Deck"))
        self.turn('[Narrator]: Du holst das Deck heraus.\nDO: item unpack "Ghost-Deck"')
        self.assertNotIn("packed", self.item())
        self.assertIn("unequip it first", self.run_engine("item", "pack", "Pistole"))
        self.assertIn("not in the inventory", self.run_engine("item", "pack", "Railgun"))

    def test_a_roll_takes_the_tool_out_and_keeps_its_bonus(self):
        self.run_engine("item", "pack", "Ghost-Deck")
        said = self.run_engine("check", "Stealth", "10")
        self.assertNotIn("Unpacked", said)
        self.assertTrue(self.item()["packed"])
        said = self.run_engine("check", "Hacking", "10")
        self.assertIn("gear +3 (Ghost-Deck)", said)
        self.assertIn("Unpacked for it: Ghost-Deck", said)
        self.assertNotIn("packed", self.item())

    def test_two_scenes_in_the_open_make_it_wet_and_a_roof_dries_it(self):
        self.go("markt")
        self.run_engine("weather", "rain")
        dry = engine.chance(self.state()["player"], "Hacking", 10)[1]
        ui = self.turn("[Narrator]: Der Regen prasselt auf den Markt nieder.")
        self.assertNotIn("nass", json.dumps(ui["chat"], ensure_ascii=False))
        self.turn("[Narrator]: Der Regen prasselt auf den Markt nieder.")  # the same scene once more is no second one
        self.assertEqual((self.item().get("damp"), self.item().get("wet")), (1, None))
        ui = self.turn("[Narrator]: Eine Händlerin zieht fluchend ihre Plane enger um die Kisten.")
        self.assertIn("Ghost-Deck ist nass", json.dumps(ui, ensure_ascii=False))
        self.assertTrue(self.item()["wet"])
        self.assertIn("💧", self.row()["wet"])
        self.assertLess(engine.chance(self.state()["player"], "Hacking", 10)[1], dry)
        self.assertIn("gear +2", self.run_engine("check", "Hacking", "10"))
        self.assertIn("until it has dried indoors: Ghost-Deck", self.run_engine("status"))
        self.run_engine("weather", "clear")
        self.turn("[Narrator]: Die Wolken reißen auf, und der Markt dampft in der Sonne.")
        self.assertTrue(self.item()["wet"])  # only a roof helps
        self.go("datenfluss")
        self.turn("[Narrator]: In der Bar ist es warm, die Heizung klackert leise.")
        self.assertEqual(self.item(), DECK)

    def test_packed_or_not_surely_outside_nothing_gets_wet(self):
        self.run_engine("weather", "rain")
        for node, pack in (("markt", True), ("bahnhof", False)):
            self.go(node)
            self.run_engine("item", "pack" if pack else "unpack", "Ghost-Deck")
            for n in range(3):
                self.turn(f"[Narrator]: Szene {n} {node} " + "abcdefgh"[n] * 60)
            self.assertFalse(self.item().get("wet") or self.item().get("damp"))

    def test_the_weather_alone_changes_no_number(self):
        self.go("markt")
        before = self.state()["player"]
        chance = engine.chance(before, "Hacking", 10)
        self.run_engine("weather", "storm")
        self.run_engine("status")
        self.assertEqual((self.state()["player"], engine.chance(self.state()["player"], "Hacking", 10)), (before, chance))

    def test_fragile_keeps_the_values_of_a_known_thing(self):
        self.run_engine("item", "add", "Drohnenauge", "--fragile", "water")
        self.assertEqual((self.item("Drohnenauge")["fragile"], self.item("Drohnenauge")["type"]), ("water", "tool"))
        self.run_engine("item", "add", "Brief", "--fragile", "water")
        self.assertTrue(weather.sensitive(self.item("Brief")))
        self.assertEqual(world.fill({"name": "Drohnenauge", "type": "gear", "packed": True})["packed"], True)

    def test_an_odd_save_breaks_nothing(self):
        for odd in ("rain", ["rain"], 7, {"kind": ["x"]}, {"kind": "rain", "since": "x"}, None):
            rpgpaths.save_json(rpgpaths.STATE_PATH, self.state() | {"weather": odd})
            self.run_engine("status")
            self.badge()
        self.assertNotIn("weather", json.dumps(hud.view(self.state())["extras"]))

    def test_everybody_is_told(self):
        lines = " ".join(engine.scene_format())
        self.assertIn("DO: weather <rain", lines)
        self.assertIn("Weather never damages gear", lines)
        self.go("markt")
        self.run_engine("weather", "rain")
        self.assertIn("Exposed to the rain: Ghost-Deck", self.run_engine("facts"))  # what the assistant reads
        self.assertIn("Wetter:", gm.rules())


class SkyTests(Base):
    """It changes by itself, as the climate of the world has it."""
    def setUp(self):
        super().setUp()
        weather.dice.seed(7)
        real = mock.patch.object(weather, "climate", test_game.climate)
        real.start()
        self.addCleanup(real.stop)

    def sky(self, **more):
        w = {"kind": "rain", "since": 0, "steps": 0, "lasts": 3} | more
        rpgpaths.save_json(rpgpaths.STATE_PATH, self.state() | {"weather": w})

    def test_the_shares_of_the_climate_come_out(self):
        for lang in ("de", "en"):
            self.assertEqual((sum(world.builtin(lang)["climate"].values()), world.builtin(lang)["climate"]["rain"]), (100, 40))
        for steps_a_turn in (0, 2):  # only scenes, and with ways in between
            st, seen, spells = {"world_tick": 0}, dict.fromkeys(weather.KINDS, 0), []
            for _ in range(60000):
                before = weather.now(st)[0]
                weather.goes_on(st)
                seen[st["weather"]["kind"]] += 1
                spells += [1] if before != st["weather"]["kind"] else []
                st["world_tick"] += steps_a_turn
            for k, share in world.builtin("de")["climate"].items():
                self.assertAlmostEqual(seen[k] / 600, share, delta=3, msg=(k, steps_a_turn))
            self.assertTrue(15 < 60000 / len(spells) < 25 if not steps_a_turn else 60000 / len(spells) < 5, len(spells))

    def test_a_new_game_begins_with_some_weather(self):
        self.assertNotIn("weather", self.state())
        self.assertIn("Weather: ", self.run_engine("act", "Ich sehe mich um."))
        self.assertIn(self.state()["weather"]["kind"], weather.KINDS)

    def test_the_change_is_told_once(self):
        self.go_out()
        self.sky(steps=1)
        said = self.run_engine("act", "Ich warte.")
        self.assertIn("Weather: rain", said)
        self.assertNotIn("This is new", said)
        self.turn("[Narrator]: Der Regen trommelt auf die Planen.")
        with mock.patch.object(weather.dice, "choices", lambda kinds, shares: ["fog"]):
            said = self.run_engine("act", "Ich warte weiter.")
        self.assertIn("Weather: fog. This is new, until a moment ago it was rain", said)
        self.assertIn("no longer rain", self.run_engine("weather", "rain"))  # the game master writes it out of habit
        self.assertEqual(self.state()["weather"]["kind"], "fog")
        self.assertIn("This is new", self.run_engine("act", "Ich warte weiter."))  # the request has failed, it comes once more
        self.turn("[Narrator]: Nebel kriecht zwischen die Stände, das Trommeln hört auf.")
        self.assertNotIn("This is new", self.run_engine("act", "Ich gehe los."))
        self.assertEqual(set(self.state()["weather"]), {"kind", "since", "steps", "lasts"})
        self.assertIn("WEATHER: rain", self.run_engine("weather", "rain"))  # later the story can bring it back
        self.assertEqual((self.state()["weather"]["kind"], self.state()["weather"]["steps"]), ("rain", 0))

    def go_out(self):
        st = self.state()
        n = next(x for x in st["map"]["nodes"] if x["id"] == "markt")
        rpgpaths.save_json(rpgpaths.STATE_PATH, st | {"location": {"name": n["name"], "node": "markt"}})

    def test_the_clock_counts_and_a_fight_holds_it(self):
        st = self.state() | {"weather": {"kind": "rain", "since": 0, "steps": 0, "lasts": 20}}
        weather.goes_on(st)
        self.assertEqual(st["weather"]["kind"], "rain")
        engine.advance(st, 16)  # a night's sleep
        weather.goes_on(st, calm=False)
        self.assertEqual(st["weather"]["kind"], "rain")
        weather.goes_on(st)
        self.assertNotEqual(st["weather"]["kind"], "rain")
        self.assertEqual((st["weather"]["since"], st["weather"]["was"], st["weather"]["news"]), (16, "rain", 1))

    def test_a_round_of_four_is_one_scene_and_each_is_told(self):
        st = {"world_tick": 0, "weather": {"kind": "rain", "since": 0, "steps": 0, "lasts": 2}}
        for _ in range(7):
            weather.goes_on(st, 4)
        self.assertEqual((st["weather"]["kind"], st["weather"]["steps"]), ("rain", 1.75))
        weather.goes_on(st, 4)
        self.assertEqual(st["weather"]["news"], 4)
        for left in (3, 2, 1, None):
            self.assertTrue(weather.just_changed(st))
            weather.after_scene(st)
            self.assertEqual(st["weather"].get("news"), left)
        self.assertIsNone(weather.just_changed(st))

    def test_a_save_from_before_and_odd_ones(self):
        for odd in ("rain", {"kind": "rain", "since": 0}, {"kind": "rain", "since": "x", "steps": "y", "lasts": None}, {"kind": "rain", "news": "x", "was": ["y"], "lasts": 5}):
            st = {"world_tick": 40, "weather": odd}
            self.assertTrue(weather.goes_on(st))
            self.assertNotEqual(st["weather"]["kind"], "rain", odd)  # 20 hours of it are enough
            weather.told(st, 30), weather.after_scene(st)
        st = {"weather": ["rain"], "world_tick": "x"}
        self.assertTrue(weather.goes_on(st) and st["weather"]["kind"])

    def test_worlds_with_a_climate_of_their_own(self):
        made = lambda **more: world.check_world(json.dumps(WORLD | more, ensure_ascii=False), "de")[0]["climate"]  # noqa: E731
        self.assertEqual(made(climate={"clear": 90, "storm": 10, "rain": 0, "lava": 5, "snow": "x", "fog": True}), {"clear": 90, "storm": 10})
        self.assertEqual((made(), made(climate="dry"), made(climate={"clear": 100})), ({}, {}, {"clear": 100}))
        here = lambda c: mock.patch.object(world, "current", lambda: {"id": "x", "climate": c})  # noqa: E731
        with here({"clear": 100}):  # no sky at all: nothing is said about it, and what the story brings goes away again
            st = {"world_tick": 0}
            self.assertFalse(weather.goes_on(st) or "weather" in st)
            st["weather"] = {"kind": "rain", "since": 0, "steps": 90, "lasts": 9}
            weather.goes_on(st)
            self.assertEqual(st["weather"]["kind"], "clear")
            for _ in range(900):
                weather.goes_on(st)
            self.assertEqual(st["weather"]["kind"], "clear")
        with here({}):  # made before there was a climate: the game master alone, with a hint
            st = {"world_tick": 0}
            self.assertFalse(weather.goes_on(st))
            st["weather"] = {"kind": "rain", "since": 0}
            for _ in range(30):
                weather.goes_on(st)
            self.assertEqual(st["weather"]["kind"], "rain")
            self.assertIn("like that for long", weather.told(st, 30))
            self.assertIn("when the scene begins or changes", " ".join(engine.scene_format()))
        self.assertIn("it also changes by itself", " ".join(engine.scene_format()))

    def test_pictures(self):
        self.go_out()
        self.sky(kind="fog")
        self.assertIn("thick fog", hud.location_item(self.state())["prompt"])
        self.assertEqual(weather.painted(self.state(), {"type": "bar"}), "")
        self.assertNotIn("rain", providers.DEFAULT_IMAGE_STYLE)
        for style in (providers.DEFAULT_IMAGE_STYLE, *providers.OLD_IMAGE_STYLES):
            self.assertTrue(providers.full_prompt("location", "a market", {"image_style": style}).endswith(providers.DEFAULT_IMAGE_STYLE))
        self.assertTrue(providers.full_prompt("location", "a market", {"image_style": "oil, rain"}).endswith("oil, rain"))  # written by the player: stays


if __name__ == "__main__":
    unittest.main()

"""Weather: hints for the story, and the one rule that things get wet."""
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_world import Base, engine, gm, hud, rpgpaths, world  # noqa: E402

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


if __name__ == "__main__":
    unittest.main()

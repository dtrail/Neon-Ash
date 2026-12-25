"""What is between the player and others: debts, moods, and the decision model as a second opinion."""
import json
import os
import re
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_world  # noqa: E402

import decide  # noqa: E402
import engine  # noqa: E402
import gm  # noqa: E402
import hud  # noqa: E402
import rpgpaths  # noqa: E402
import server  # noqa: E402
import ties  # noqa: E402
import turn  # noqa: E402


class TiesTests(test_world.Base):
    def tell(self, text, action="x", judged=None, **more):
        rpgpaths.save_json(rpgpaths.OPEN_TURN_PATH, {"action": action, "at": 1, "did": []} | ({"judged": judged} if judged else {}) | more)
        turn.finish(text if "ACTIONS" in text else text + "\nACTIONS: A | B")
        return self.me()

    def me(self):
        return engine.load_state()["player"]

    def facts(self):
        import contextlib
        import io
        with contextlib.redirect_stdout(io.StringIO()) as out:
            engine.main(["status"])
        return out.getvalue()

    def pages(self):
        return json.dumps(hud.page(engine.load_state(), lambda items: ({}, False)), ensure_ascii=False)

    def test_a_bill_stays_until_it_is_paid(self):
        have = self.tell('[Juna|f|calm]: "Das macht dreißig."\nHERE: Juna\nDO: owe "Juna" 30 "bar tab"')["credits"]
        self.assertEqual(ties.debts(ties.of(self.me())["Juna"]), [{"what": "bar tab", "amount": 30}])
        self.assertIn("owes Juna 30", self.facts())
        self.assertIn('"settle", "Juna"', self.pages())
        self.tell('[Juna|f|calm]: "Deine Rechnung ist noch offen, mein Lieber."\nHERE: Juna\nDO: owe "Juna" 30 "the bar tab"')
        self.assertEqual(len(ties.debts(ties.of(self.me())["Juna"])), 1)  # the same one
        self.tell('[Narrator]: Du behauptest, längst bezahlt zu haben.\nHERE: Juna\nDO: owe done "Juna"', "Ich habe doch schon bezahlt")
        self.assertEqual(ties.money(ties.of(self.me())["Juna"]), 30)  # words alone
        me = self.tell("[Narrator]: Der Regen schlägt dir ins Gesicht, hinter dir fällt die Tür zu.\nHERE: nobody")
        self.assertEqual((ties.of(me)["Juna"]["mood"], ties.money(ties.of(me)["Juna"])), (-1, 30))
        self.assertIn("left without paying", self.facts())
        me = self.tell("[Narrator]: Die Gasse liegt still da, nur der Regen ist zu hören.\nHERE: nobody")
        self.assertEqual(ties.of(me)["Juna"]["mood"], -1)  # only once
        me = self.tell('[Narrator]: Du legst das Geld auf den Tresen, Juna zählt nach.\nHERE: Juna\nDO: owe done "Juna" | credits -30', "Ich zahle")
        self.assertEqual((ties.money(ties.of(me)["Juna"]), me["credits"]), (0, have - 30))
        engine.main(["payment", str(engine.load_state()["payments"][-1]["at"])])  # taken back: the debt is there again
        self.assertEqual((ties.money(ties.of(self.me())["Juna"]), self.me()["credits"]), (30, have))

    def test_the_button_pays(self):
        have = self.tell('[Juna|f|calm]: "Dreißig."\nHERE: Juna\nDO: owe "Juna" 30 "bar tab"')["credits"]
        engine.main(["settle", "Juna"])
        engine.main(["settle", "Juna"])
        self.assertEqual((self.me()["credits"], ties.debts(ties.of(self.me())["Juna"])), (have - 30, []))
        self.assertIn("paid Juna", self.facts())
        me = self.tell('[Narrator]: Juna steckt die Scheine ein und nickt.\nHERE: Juna\nDO: credits -30 | owe done "Juna"')
        self.assertEqual(me["credits"], have - 30)  # not twice
        self.tell('[Narrator]: Du stehst im Regen vor der Bar und wartest.\nHERE: nobody\nDO: owe "Juna" 20 "drinks"')
        engine.main(["settle", "Juna"])
        self.assertEqual(ties.money(ties.of(self.me())["Juna"]), 20)  # she is not here

    def test_a_favour_takes_a_deed(self):
        self.tell('[Narrator]: Du gibst Juna dein Wort.\nHERE: Juna\nDO: owe "Juna" "a favour"')
        self.tell('[Narrator]: Du redest dich heraus, und Juna seufzt nur.\nHERE: Juna\nDO: owe done "Juna"')
        self.assertEqual(len(ties.debts(ties.of(self.me())["Juna"])), 1)
        self.tell('[Narrator]: Der Server ist offen, Juna strahlt über das ganze Gesicht.\nHERE: Juna\nDO: owe done "Juna"', rolls=[{"on": "Hacking", "ok": True, "dv": 10}])
        self.assertEqual(ties.debts(ties.of(self.me())["Juna"]), [])

    def test_moods_move_one_step_a_scene(self):
        for n in range(5):
            self.tell(f'[Narrator]: Szene {n}: {"abcde"[n] * 40}, Juna funkelt dich an.\nHERE: Juna\nDO: mood "Juna" worse "insulted" | mood "Juna" worse "again"')
            self.assertEqual(ties.of(self.me())["Juna"]["mood"], -min(3, n + 1))
        self.assertIn("hates", self.facts())

    def test_walking_out_is_never_rolled(self):
        check = lambda label, scene="": bool(turn.option(label, scene).get("check"))  # noqa: E731
        for easy in ("Leave the bar [Athletics 10]", "Leave the Dataflow for Sector 2 [Stealth 10]", "Follow Ahmed to sector 2 [Athletics 10]", "Die Bar verlassen [Athletics 12]", "Zum Bahnhof gehen [Athletics 10]"):
            self.assertFalse(check(easy), easy)
        for hard in ("Sneak out of the bar [Stealth 10]", "Leave through the window past the guards [Athletics 10]", "An den Wachen vorbei gehen [Stealth 12]", "Follow the drone unseen [Stealth 10]", "Climb the wall [Athletics 10]"):
            self.assertTrue(check(hard), hard)
        for easy in ("Take the train to sector 2 [Streetwise 8]", "Go home [Athletics 8]", "Head back [Athletics 8]", "Move on [Athletics 8]", "Leave the bar and go home [Athletics 8]", "Zurück zur Bar [Athletik 8]", "Gehen [Athletik 8]"):
            self.assertFalse(check(easy), easy)
        for hard in ("Take his wallet [Stealth 12]", "Take the keycard [Stealth 10]", "Move the crate [Athletics 10]", "Return fire [Shooting 10]", "Head-butt him [Melee 10]", "Go for his gun [Athletics 12]", "Leave a bug under the table [Stealth 10]",
                     "Walk up to him and draw [Intimidation 10]", "Geheime Tür suchen [Wahrnehmung 10]", "Zurückschlagen [Nahkampf 10]"):
            self.assertTrue(check(hard), hard)
        self.assertTrue(check("Leave the bar [Athletics 10]", "Two thugs block the door."))
        engine.main(["foe", "Wache", "normal"])
        self.assertTrue(check("Leave the bar [Athletics 10]"))

    def test_the_second_opinion(self):
        me = self.tell('[Narrator]: Juna winkt dir nach. "Zahl erst mal deine Rechnung", ruft sie.\nHERE: Juna\nACTIONS: Lift the crate [Athletics 10] | Hack the door [Hacking 12] | Go',
                       judged={"handed": 0.01, "owes": {"Juna": 0.97}, "mood": {"Juna": ["worse", 0.95]}, "rolls": {"Lift the crate": 0.1, "Hack the door": 0.99}})
        self.assertEqual(ties.of(me)["Juna"], {"owes": [{"what": "rechnung"}], "mood": -1})
        self.assertEqual([bool(a.get("check")) for a in rpgpaths.load_dict(rpgpaths.LATEST_SCENE_PATH)["actions"]], [False, True, False])
        me = self.tell("[Narrator]: Juna legt einen Datenträger auf den Tresen, er gehört jetzt dir.\nHERE: Juna", judged={"handed": 0.98, "owes": {"Juna": 0.5}, "mood": {"Juna": ["better", 0.7]}, "rolls": {}})
        self.assertEqual((me["inventory"][-1]["name"], ties.of(me)["Juna"]["mood"]), ("Datenträger", -1))
        n = len(me["inventory"])
        self.assertEqual(len(self.tell("[Narrator]: Juna hands you a scanner and takes it back at once.\nHERE: Juna", judged={"handed": 0.05})["inventory"]), n)

    def test_the_bar_tab_of_ahmed(self):
        """Juna only teases, the next scene is about somebody else, and both have left: it is not forgotten."""
        judged = {"handed": 0.26, "owes": {"Juna": 0.4}, "mood": {}, "rolls": {}}
        me = self.tell("[Juna|f|sardonic]: \"Don't go getting yourself turned into scrap metal before you've paid off your bar tab.\"\nHERE: Juna", judged=judged)
        self.assertEqual(ties.of(me)["Juna"], {"owes": [{"what": "tab"}]})
        me = self.tell("[Narrator]: Ihr tretet hinaus in den Regen, die Tür fällt ins Schloss.\nHERE: nobody", judged={"owes": {}})
        self.assertEqual(ties.of(me)["Juna"]["mood"], -1)
        self.assertIn("something, no price named yet (tab)", self.facts())
        self.assertIn("ohne zu zahlen gegangen", self.pages())
        me = self.tell('[Juna|f|calm]: "Der Regen hört heute nicht mehr auf, was?"\nHERE: Juna', judged={"owes": {"Mira": 0.4}})
        self.assertNotIn("Mira", ties.of(me))

    def test_asking_it(self):
        sett = {"gm_models": [{"url": "https://openrouter.ai/api/v1", "model": "m", "key": "K1"}], "gemini_api_key": "G",
                "decide": {"url": "https://openrouter.ai/api/v1", "model": "d", "key": ""}}
        self.assertEqual(decide.connection(sett)["key"], "K1")
        self.assertEqual(decide.connection(sett | {"decide": {"url": "https://generativelanguage.googleapis.com/v1beta", "model": "g"}})["key"], "G")
        self.assertEqual(decide.connection(sett | {"decide": {"url": "https://example.org/v1", "model": "g"}})["key"], "")  # never to somebody else
        self.assertIsNone(decide.connection({}))
        seen = []

        def ask(conn, state, questions):
            seen.append((state, questions))
            return {"handed": {"noul": 0.2}, "owes0": {"noul": 0.95}, "mood0": {"choice": "worse", "probabilities": {"worse": 0.93}}, "roll0": {"noul": 0.1}}
        raw = '[Narrator]: Juna schaut auf.\n[Juna|f|kalt]: "Und wer zahlt?"\nACTIONS: Rausgehen | Klettern [Athletics 10]'
        with mock.patch.object(decide, "ask", ask), mock.patch.object(decide, "_rest_until", 0.0):
            self.assertEqual(decide.scene(sett, raw, engine.load_state()), {"handed": 0.2, "outside": None, "cruel": None, "warm": None, "owes": {"Juna": 0.95}, "mood": {"Juna": ["worse", 0.93]}, "rolls": {"Klettern": 0.1}})
            self.assertEqual(decide.scene({}, raw, engine.load_state()), {})
        self.assertEqual(len(seen), 1)
        with mock.patch.object(decide, "ask", side_effect=OSError("gone")) as down, mock.patch.object(decide, "_rest_until", 0.0):
            self.assertEqual([decide.scene(sett, raw, engine.load_state()) for _ in range(3)], [{}] * 3)
            self.assertEqual(down.call_count, 2)  # tried once more, then nobody waits for it again and again
        for first, tries in ((OSError("timed out"), 2), (ValueError("429 busy"), 2), (ValueError("503 busy"), 2), (ValueError("401 bad key"), 1), (ValueError("404 no such model"), 1)):
            with mock.patch.object(decide, "ask", side_effect=[first, {"handed": {"noul": 0.7}}]) as model, mock.patch.object(decide, "_rest_until", 0.0), mock.patch.object(decide.time, "sleep"):
                self.assertEqual(bool(decide.scene(sett, raw, engine.load_state())), tries == 2, first)  # one hiccup costs nothing
                self.assertEqual(model.call_count, tries, first)

    def test_everyday_things_are_never_rolled(self):
        check = lambda label, scene="": bool(turn.option(label, scene).get("check"))  # noqa: E731
        for easy in ("Sit down at the bar [Persuasion 8]", "Take a seat [Athletics 8]", "Order a drink [Persuasion 10]", "Buy a coffee [Streetwise 8]", "Look around the room [Perception 8]", "Look around [Perception 10]",
                     "Wait a moment [Stealth 10]", "Read the menu [Knowledge 8]", "Check your gear [Tech 8]", "Check the map [Knowledge 8]", "Check messages [Perception 10]", "Read your messages [Knowledge 8]", "Get some rest [Toughness 8]",
                     "Thank Juna [Persuasion 8]", "Greet the barkeeper [Persuasion 10]", "Pay the bill [Persuasion 8]", "Sich an den Tresen setzen [Überreden 8]", "Dich umsehen [Wahrnehmung 8]", "Ein Bier bestellen [Überreden 10]",
                     "Kurz warten [Schleichen 8]", "Nachrichten lesen [Wissen 8]", "Die Speisekarte lesen [Wissen 8]", "Den Wirt grüßen [Überreden 8]", "Rechnung bezahlen [Überreden 8]"):
            self.assertFalse(check(easy), easy)
        for hard in ("Sit down to distract the guard [Persuasion 10]", "Order a drink for free [Persuasion 10]", "Look around for hidden wires [Perception 12]", "Look around and listen [Perception 10]", "Wait for the guards to pass [Stealth 10]",
                     "Pay less than agreed [Persuasion 12]", "Pay the guard to look away [Persuasion 10]", "Drink the strange potion [Toughness 10]", "Read his messages [Hacking 10]", "Read the encrypted messages [Hacking 12]",
                     "Hack the camera [Hacking 10]", "Open the gate [Security 10]", "Take the keycard [Stealth 10]", "Alles auf eine Karte setzen [Überreden 12]", "Die Wache grüßen und ablenken [Überreden 10]", "Try to haggle the price down [Persuasion 10]",
                     "Get the coffee machine running [Tech 10]", "Check the lock [Security 10]", "Open your eyes to the net [Hacking 10]"):
            self.assertTrue(check(hard), hard)
        engine.main(["foe", "Wache", "normal"])
        self.assertTrue(check("Wait a moment [Stealth 10]"))
        self.assertTrue(check("Look around [Perception 10]"))

    def test_a_typed_action_and_the_second_opinion_on_its_roll(self):
        import gm
        def needless(action, p, said=None, sett=True):
            rpgpaths.save_json(rpgpaths.OPEN_TURN_PATH, {"action": action} | ({"said": said} if said else {}))
            conn = {"url": "u", "model": "m", "key": ""} if sett else None
            with mock.patch.object(decide, "connection", return_value=conn), mock.patch.object(decide, "_rest_until", 0.0), mock.patch.object(decide, "ask", side_effect=p if isinstance(p, Exception) else [{"roll": {"noul": p}}]) as model:
                return gm.needless("Perception 10"), model.call_count
        self.assertEqual(needless("I water the plant on the counter", 0.02), (True, 1))
        self.assertEqual(needless("I water the plant on the counter", 0.4), (False, 1))  # in doubt the game master is right
        self.assertEqual(needless("I water the plant on the counter", OSError("gone")), (False, 1))
        self.assertEqual(needless("I water the plant on the counter", 0.02, sett=False), (False, 0))
        self.assertEqual(needless("I look around", 1.0), (True, 0))  # the rules know it already
        self.assertEqual(needless('Vex says to Juna: "Trust me"', 0.02, {"to": "Juna", "words": "Trust me"}), (False, 0))
        engine.main(["foe", "Wache", "normal"])
        self.assertEqual(needless("I water the plant on the counter", 0.02), (False, 0))
        os.remove(rpgpaths.OPEN_TURN_PATH)

    def test_a_paid_job_does_not_fail_afterwards(self):
        engine.main(["quest", "add", "Bring the chip", "to Juna", "pay", "100"])
        engine.main(["quest", "done", "Bring the chip"])
        have = self.me()["credits"]
        engine.main(["quest", "fail", "Bring the chip"])
        self.assertEqual(([q["status"] for q in self.state()["quests"] if q["title"] == "Bring the chip"], self.me()["credits"]), (["done"], have))

    def test_a_vendor_without_a_name_can_be_spoken_to(self):
        here = lambda: [(x["name"], x["how"]) for x in engine.people(engine.load_state())]  # noqa: E731
        said = '[Vendor|m|rough]: "Get those fingers away from my box!"'
        self.tell(f"[Narrator]: The squid vendor swats at the plastic sheet.\n\n{said}\nHERE: nobody")
        self.assertEqual(here(), [("Vendor", "here")])
        self.assertIn("Vendor", [x["name"] for x in hud.page(engine.load_state(), lambda items: ({}, False))["people"]])
        self.tell(f"{said}\n\n[Narrator]: He pulls the shutter down and is gone, the alley is empty.\nHERE: nobody")
        self.assertEqual(here(), [])
        self.tell('[Narrator]: Your phone rings in the rain.\n\n[Dex|m|calm]: "Where are you?"\nHERE: nobody')
        self.assertEqual(here(), [])
        self.tell(f"[Narrator]: The vendor and his guard look up.\n\n{said}\nHERE: Vendor, Guard")
        self.assertEqual(here(), [("Vendor", "here"), ("Guard", "here")])

    def test_strangers_do_not_know_the_name(self):
        name = engine.called(self.me())[0]
        rule = lambda: re.search(r"WHO KNOWS THEIR NAMES: .*", engine.scene_format()[1])[0]  # noqa: E731
        knows = lambda who: who in engine.who_knows(engine.load_state(), self.me())  # noqa: E731
        friend = next(iter(engine.contacts(engine.load_state())))
        self.assertIn(friend, rule())
        said = lambda words, here: f'[Narrator]: Rain on the tarp, {len(words)} drops.\n\n[Vendor|m|rough]: "{words}"\nHERE: {here}'  # noqa: E731
        self.tell(said(f"Next time watch your cyberware, {name}.", "Vendor, Mira"))  # made up: it does not make it known
        self.assertFalse(knows("Vendor"))
        self.assertNotIn("Vendor", rule())
        self.tell(said("What do you want?", "Vendor, Mira"), f'{name} says to Vendor, who is right here: "How much is it?"', said={"to": "Vendor", "how": "here", "words": "How much is it?"})
        self.assertFalse(knows("Vendor"))  # the script's own sentence is no introduction
        self.tell(said("Fine by me then.", "Vendor, Mira"), "x", said={"to": "Vendor", "how": "here", "words": f"I am {name}."})
        self.assertTrue(knows("Vendor") and knows("Mira"))
        self.assertIn("Vendor", rule())
        self.tell("[Narrator]: The alley is empty, only the gutters are gurgling.\nHERE: nobody")
        self.assertEqual((knows("Vendor"), knows("Mira")), (False, True))  # the next vendor is another one
        self.tell(f'[Narrator]: Two shapes in the steam of the soup.\n\n[{friend}|f|warm]: "There you are, {name}!"\nHERE: {friend}, Dex')
        self.assertTrue(knows("Dex"))
        self.tell("[Narrator]: The old captain listens and strokes his beard.\nHERE: Bruno", "I introduce myself to the captain")
        self.assertTrue(knows("Bruno"))

    def test_another_part_of_the_town_moves_the_circle(self):
        import mapview
        here = lambda: (engine.load_state()["location"]["name"], mapview.map_data(engine.load_state())[2])  # noqa: E731
        node = next(n for n in engine.load_state()["map"]["nodes"] if n["id"] == "datenfluss")
        engine.at(node["name"])
        two = "Sektor Zwei" if "Sektor" in node["name"] else "Sector Two"
        self.tell(f"[Narrator]: Weiter durch den Regen.\nAT: On the way to {two}\nHERE: nobody")
        self.assertEqual(here()[1], "datenfluss")
        self.tell(f"[Narrator]: Enge Gassen, nasser Beton.\nAT: {two} Alleys\nHERE: nobody")
        self.assertEqual(here(), (f"{two} Alleys", "bahnhof"))
        self.assertTrue(next(n for n in engine.load_state()["map"]["nodes"] if n["id"] == "bahnhof")["discovered"])
        self.assertIn(f"{two} Alleys", mapview.svg(engine.load_state()))
        self.assertEqual(engine.shops_here(engine.load_state()), [])  # near the place, not in it
        self.tell("[Narrator]: Ein Hinterhof voller Schrott.\nAT: Hinterhof\nHERE: nobody")
        self.assertEqual(here(), ("Hinterhof", "bahnhof"))
        old = engine.load_state() | {"location": {"name": f"{two} Alleys", "node": "datenfluss", "danger_level": 2, "notes": ""}}
        engine.save_state(old)  # a save from before
        self.tell(f"[Narrator]: Noch immer dieselben Gassen, nur dunkler.\nAT: {two} Alleys\nHERE: nobody")
        self.assertEqual(here()[1], "bahnhof")
        self.tell("[Narrator]: Vor dir ragt der Turm der Klinik auf.\nAT: Dunkler Hof\nHERE: nobody", judged={"where": ["clinic", 0.97]})
        self.assertEqual(here(), ("Dunkler Hof", "clinic"))
        self.tell("[Narrator]: Du denkst an den Bahnhof und gehst im Kreis.\nAT: Dunkler Gang\nHERE: nobody", judged={"where": ["bahnhof", 0.6]})
        self.assertEqual(here(), ("Dunkler Gang", "clinic"))

    def test_a_reason_to_know_the_name(self):
        name = engine.called(self.me())[0]
        said = f'[Narrator]: Rain.\n\n[Mira|f|cold]: "Your data leaves tracks in my terminal, {name}."\nHERE: Mira'
        knows = lambda: "Mira" in engine.who_knows(engine.load_state(), self.me())  # noqa: E731
        self.tell(said, judged={"knows": {"Mira": 0.2}})
        self.assertFalse(knows())
        self.tell(said.replace("Rain", "Fog and rain"), judged={"knows": {"Mira": 0.9}})
        self.assertTrue(knows())
        self.tell('[Narrator]: The screen flashes red.\n\n[Dex|m|cold]: "Hands off!"\nHERE: Dex', rolls=[{"on": "Hacking", "ok": False, "dv": 10}])
        self.assertIn("Dex", engine.who_knows(engine.load_state(), self.me()))

    def test_the_colour_keeps_its_word(self):
        """Green works four times out of five, and the difficulty counts on the button just as in the roll."""
        import contextlib
        import io
        import random
        random.seed(7)
        p = self.me()
        p["stats"]["TECH"], p["skills"]["Hacking"], p["inventory"], p["hp"] = 1, 3, [], p["max_hp"]
        engine.save_state(engine.load_state() | {"player": p})
        for level, share, colour in ((1, 33, "🟢"), (2, 30, "🟢"), (3, 26, "🟡"), (4, 21, "🟡"), (5, 15, "🟡"), ("x", 26, "🟡")):
            rpgpaths.save_json(rpgpaths.SETTINGS_PATH, {"difficulty": level})
            told = engine.chance(self.me(), "Hacking", 10)[1]
            self.assertEqual((round(told * 36), hud.mark(told)), (share, colour), level)
            with contextlib.redirect_stdout(io.StringIO()):
                real = sum(engine.check("Hacking", 10, quiet=True)[0] for _ in range(1500)) / 1500
            self.assertAlmostEqual(real, told, delta=0.05)

    def test_the_settings_keep_the_key_to_themselves(self):
        import client
        host = client.Client()
        saved = host.post("/api/decide", {"url": "https://openrouter.ai/api/v1", "model": "d", "key": "SECRET"}).json()
        self.assertEqual(saved, {"url": "https://openrouter.ai/api/v1", "model": "d", "stored": True})
        self.assertNotIn("SECRET", json.dumps([host.get("/api/decide").json(), host.get("/api/settings").json(), host.get("/api/gm").json()]))
        host.post("/api/settings", {"decide": {}})
        host.post("/api/decide", {"url": "https://openrouter.ai/api/v1", "model": "e", "key": ""})
        self.assertEqual(rpgpaths.load_dict(rpgpaths.SETTINGS_PATH)["decide"], {"url": "https://openrouter.ai/api/v1", "model": "e", "key": "SECRET"})
        host.post("/api/decide", {"url": "https://example.org/v1", "model": "e", "key": ""})
        self.assertEqual(rpgpaths.load_dict(rpgpaths.SETTINGS_PATH)["decide"]["key"], "")
        self.assertEqual(host.post("/api/decide", {"url": "", "model": ""}).json(), {"url": "", "model": "", "stored": False})


if __name__ == "__main__":
    unittest.main()

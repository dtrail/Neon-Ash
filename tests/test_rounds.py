"""Playing together in rounds: who acts when, what the clock does, one fight for all, and the voices for the guests."""
import contextlib
import io
import json
import os
import re
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_party
from test_party import FORM, character, engine, hud, party, rpgpaths

import gm  # noqa: E402
import providers  # noqa: E402
import rounds  # noqa: E402
import scene_tags  # noqa: E402
import server  # noqa: E402

START = '[Narrator]: Der Regen fällt auf den Schwarzmarkt, Händler rufen durcheinander.\nACTIONS: Umsehen | Das Terminal knacken [Hacking 8] | Gehen'


class RoundTests(unittest.TestCase):
    made = None
    state, device = test_party.PartyTests.state, test_party.PartyTests.device

    def setUp(self):
        test_party.PartyTests.setUp(self)
        rounds._finish()
        rounds._rest.clear()
        rpgpaths.save_json(rpgpaths.SETTINGS_PATH, {"round_seconds": 60})
        self.seen, self.answers = [], []

        def ask(conn, talk, stopped=lambda: False, *a):
            self.seen.append(talk)
            n = len(self.seen)
            said = self.answers.pop(0) if self.answers else f"[Narrator]: {'Szene Nummer ' + str(n) + ' ' + 'abcdefghij'[n % 10] * 70}.\nACTIONS: Weiter | Warten | Reden\nLOG: Szene {n}."
            if isinstance(said, Exception):
                raise said
            yield said
        for p in (mock.patch.object(gm, "ask", ask), mock.patch.object(gm, "connections", lambda sett: [{"model": "m"}]), mock.patch.object(gm, "stock_up", lambda sett: None)):
            p.start()
            self.addCleanup(p.stop)
        self.kira = self.device("Kira")
        self.seat = next(iter(party.guests()))
        if not RoundTests.made:  # once for all tests: every character takes a process of its own
            character("Godis")
            character("Nova", self.seat)
            with open(rpgpaths.STATE_PATH, encoding="utf-8") as f:
                RoundTests.made = f.read().replace(self.seat, "SEAT")
        with open(rpgpaths.STATE_PATH, "w", encoding="utf-8") as f:
            f.write(RoundTests.made.replace("SEAT", self.seat))
        import turn
        turn.finish(START)
        self.kira.ask("GET", "/api/page")

    def tearDown(self):
        self.finished()
        rounds._finish()  # a move that still waits would start its round as soon as the door is shut: in the middle of the next test
        party.shut()

    def finished(self):
        for _ in range(600):
            if not rounds._running and not gm.busy():
                return
            if rounds._trouble:  # it waits for a decision and would never end
                error = rounds._trouble
                rounds._finish()
                self.fail(f"the round is stuck: {error}")
            time.sleep(0.05)
        self.fail("the round does not end")

    def stuck(self):
        for _ in range(200):
            if rounds._trouble:
                return
            time.sleep(0.05)
        self.fail("the round is not stuck")

    def played(self):
        for _ in range(100):
            if rounds._running or not rounds._moves:
                break
            time.sleep(0.05)
        self.finished()

    def guest(self, **what):
        status, raw = self.kira.ask("POST", "/api/play", what)
        return status, json.loads(raw)

    def change(self, seat="", **player):
        st = self.state()
        (st["party"][seat]["player"] if seat else st["player"]).update(player)
        rpgpaths.save_json(rpgpaths.STATE_PATH, st)

    def fight(self, *foes):
        for f in foes:
            engine.main(["foe", *f.split()])

    def request(self, n):
        return self.seen[n][1]["content"]

    def test_everybody_gets_a_turn_whoever_is_first_goes_first(self):
        self.assertEqual(self.guest(text="Ich klettere auf das Dach"), (200, {"entered": True, "changed": True}))
        self.assertFalse(self.seen)  # the others are still thinking
        now = self.host.get("/api/round").json()
        self.assertEqual([(p["name"], p["what"]) for p in now["players"]], [("Godis", "open"), ("Nova", "in")])
        self.assertTrue(50 < now["left"] <= 60)
        self.assertIsNone(now["mine"])
        self.host.post("/api/play", {"text": "Ich sehe mich um"})
        self.played()
        self.assertEqual(len(self.seen), 2)
        first, second = self.request(0), self.request(1)
        self.assertIn("PLAYER ACTION: Ich klettere auf das Dach", first)
        self.assertIn("It is the turn of Nova", first)
        self.assertIn("GROUP of 2 players", first)
        self.assertIn("Godis (", first)
        self.assertIn("It is the turn of Godis", second)
        self.assertIn("third person", self.seen[0][0]["content"])
        self.assertNotIn("second person", self.seen[0][0]["content"])
        self.assertEqual([s.get("by", "") for s in hud.history(2)], [self.seat, ""])
        self.assertFalse(os.path.exists(rpgpaths.ROUND_PATH))
        self.assertEqual(self.host.get("/api/round").json()["players"][0]["what"], "open")

    def test_newcomers_are_brought_in_once(self):
        for n in range(2):
            self.guest(text=f"Ich winke {n}")
            self.host.post("/api/play", {"text": f"Ich nicke {n}"})
            self.played()
        self.assertEqual(["NEW in the group: Nova" in self.request(n) for n in range(4)], [True, False, False, False])

    def talk(self, body=None, seat=True):
        if seat:
            status, raw = self.kira.ask("POST" if body else "GET", "/api/table", body)
            return status, json.loads(raw)
        r = self.host.post("/api/table", body) if body else self.host.get("/api/table")
        return r.status_code, r.json()

    def test_the_others_see_what_somebody_has_chosen(self):
        self.guest(cmd=["act", "--pick", "Umsehen"])
        for row, text, pick in ((self.host.get("/api/round").json()["players"][1], "Umsehen", ["--pick", "Umsehen"]),
                                (json.loads(self.kira.ask("GET", "/api/round")[1])["players"][1], None, None)):  # one's own is there already
            self.assertEqual((row["what"], row.get("text"), row.get("pick")), ("in", text, pick))
        self.guest(round="back")
        self.assertNotIn("text", self.host.get("/api/round").json()["players"][1])

    def test_the_players_talk_among_themselves(self):
        stamp = self.host.get("/api/round").json()["stamp"]
        self.assertEqual(self.talk({"writing": True})[0], 200)
        self.assertEqual(self.host.get("/api/round").json()["talk"]["writing"], ["Nova"])
        self.assertEqual(json.loads(self.kira.ask("GET", "/api/round")[1])["talk"]["writing"], [])
        self.assertEqual(self.talk({"text": " Links oder <b>rechts</b>? "})[0], 200)
        self.assertEqual(self.talk({"text": "Links"}, seat=False)[0], 200)
        now = self.host.get("/api/round").json()
        self.assertNotEqual(now["stamp"], stamp)
        self.assertEqual((now["talk"]["last"], now["talk"]["writing"], now["left"], rounds._moves, self.seen), (2, [], None, {}, []))  # no turn, no clock
        self.assertEqual([(m["name"], m["text"], m["me"]) for m in self.talk()[1]["messages"]], [("Nova", "Links oder <b>rechts</b>?", True), ("Godis", "Links", False)])
        self.guest(text="Ich gehe los")
        self.host.post("/api/play", {"text": "Ich auch"})
        self.played()
        self.assertNotIn("rechts", json.dumps(self.seen) + json.dumps(self.state()))  # the game master never reads it

    def test_talk_has_limits_and_an_end(self):
        import tabletalk
        self.assertEqual(self.talk({"text": "  "})[0], 400)
        self.assertEqual(test_party.Device(self.httpd.server_port).ask("GET", "/api/table")[0], 401)
        self.talk({"text": "x" * 900})
        self.assertEqual(len(self.talk()[1]["messages"][0]["text"]), tabletalk.LONGEST)
        self.assertEqual([self.talk({"text": "y"})[0] for _ in range(tabletalk.MANY)][-1], 429)
        self.assertEqual(self.talk({"text": "z"}, seat=False)[0], 200)  # only the one who floods has to wait
        before = self.talk()[1]["table"]
        party.shut()
        self.assertEqual(self.talk({"text": "?"}, seat=False)[0], 409)
        self.assertIsNone(self.host.get("/api/round").json()["talk"])
        after = self.talk(seat=False)[1]
        self.assertEqual((after["messages"], after["table"] == before), ([], False))

    def test_the_clock_and_who_stands_still(self):
        self.guest(text="Ich klettere auf das Dach")
        rounds._end = time.monotonic()
        self.played()
        self.assertEqual(len(self.seen), 1)  # standing still costs no request
        self.assertIn("Godis stood still and did nothing", self.request(0))
        self.assertNotIn("idle", self.state())

    def test_a_break_stops_the_clock_for_all(self):
        left = lambda: self.host.get("/api/round").json()["left"]  # noqa: E731
        self.host.post("/api/play", {"text": "Ich sehe mich um"})
        self.assertEqual(self.guest(round="rest")[0], 200)
        rounds._end = time.monotonic() + 0.6
        with mock.patch.dict(party._seen, {self.seat: time.monotonic() - 999}):  # its page asks for nothing during the break
            time.sleep(1.2)
            now = self.host.get("/api/round").json()
            self.assertEqual([(p["name"], p["paused"]) for p in now["players"]], [("Godis", False), ("Nova", True)])
            self.assertEqual((now["running"], self.seen, left() <= 1), (False, [], True))
        self.guest(text="Ich klettere auf das Dach")  # both are ready, but one of them is still away
        time.sleep(0.6)
        self.assertFalse(self.seen)
        self.assertEqual(self.guest(round="resume")[0], 400)  # only the host
        self.assertFalse(self.host.get("/api/round").json()["host_rests"])  # a guest's break is only their own
        self.guest(round="rest_end")
        self.played()
        self.assertEqual(len(self.seen), 2)

    def test_a_break_is_counted_once(self):
        """Taken back and entered anew at once: two threads look at the clock for a moment, or for good."""
        self.guest(round="rest")
        for _ in range(4):
            self.host.post("/api/play", {"text": "Ich sehe mich um"})
            self.host.post("/api/play", {"round": "back"})
        self.host.post("/api/play", {"text": "Ich sehe mich um"})
        time.sleep(1.5)
        self.assertLessEqual(self.host.get("/api/round").json()["left"], 60)
        self.host.post("/api/play", {"round": "back"})

    def test_the_host_need_not_wait_for_ever(self):
        self.guest(round="rest")
        self.host.post("/api/play", {"text": "Ich sehe mich um"})
        rounds._end = time.monotonic() + 0.3
        time.sleep(0.8)
        self.assertFalse(self.seen)
        self.host.post("/api/play", {"round": "resume"})
        self.played()
        self.assertEqual(len(self.seen), 1)
        self.host.post("/api/play", {"round": "rest"})  # the host's own break holds the others too
        self.assertTrue(json.loads(self.kira.ask("GET", "/api/round")[1])["host_rests"])
        self.guest(text="Ich klettere auf das Dach")
        rounds._end = time.monotonic()
        time.sleep(0.6)
        self.assertEqual(len(self.seen), 1)
        self.host.post("/api/play", {"round": "rest_end"})
        self.played()

    def test_without_an_entry_nothing_runs(self):
        self.assertIsNone(self.host.get("/api/round").json()["left"])
        self.guest(text="Ich warte")
        self.guest(round="back")
        now = self.host.get("/api/round").json()
        self.assertEqual((now["left"], now["running"]), (None, False))
        time.sleep(0.5)
        self.assertFalse(self.seen)

    def test_alone_it_is_played_at_once(self):
        engine.main(["round", json.dumps(["", self.seat])])
        party._seen.clear()  # the guest has gone home
        self.assertFalse(self.host.get("/api/round").json()["together"])
        self.assertIn("turn", self.host.post("/api/play", {"text": "Ich sehe mich um"}).json())
        self.finished()
        self.assertNotIn("GROUP", self.request(0))
        self.assertIn("second person", self.seen[0][0]["content"])

    def test_a_button_keeps_its_roll_when_others_were_faster(self):
        self.host.post("/api/play", {"text": "Ich sehe mich um"})
        self.guest(cmd=["act", "--pick", "Das Terminal knacken"])
        self.played()
        self.assertIn("CHECK Hacking", self.request(1))
        self.assertTrue(hud.history(1)[0]["rolls"])

    def test_initiative_in_a_fight(self):
        self.fight("Wache tough 2")
        self.change(self.seat, stats={"REF": 20})  # the dice fall in a process of their own
        self.change(stats={"REF": 0})
        self.host.post("/api/play", {"cmd": ["act", "--fight", "cover"]})
        self.guest(cmd=["act", "--fight", "cover"])
        self.played()
        self.assertIn("It is the turn of Nova", self.request(0))
        self.assertIn("It is the turn of Godis", self.request(1))
        first = self.state()["fight"]["initiative"]
        self.assertEqual(set(first), {"", self.seat})
        self.guest(cmd=["act", "--fight", "cover"])
        self.host.post("/api/play", {"cmd": ["act", "--fight", "cover"]})
        self.played()
        self.assertEqual(self.state()["fight"]["initiative"], first)  # rolled once for the whole fight

    def test_each_opponent_strikes_once_in_a_round(self):
        self.fight("Wache tough 2")
        self.change(hp=50, max_hp=50)
        self.change(self.seat, hp=50, max_hp=50)
        self.host.post("/api/play", {"cmd": ["act", "--fight", "cover"]})
        self.guest(cmd=["act", "--fight", "cover"])
        self.played()
        blows = [name for s in hud.history(2) for r in s["rolls"] for name, _ in r.get("foes") or []]
        self.assertEqual(sorted(blows), ["Wache 1", "Wache 2"])
        self.assertTrue(self.state()["fight"]["by"][self.seat]["aim"] and self.state()["fight"]["aim"])  # each has their own

    def test_whoever_stands_still_is_attacked_and_the_story_tells_it(self):
        self.fight("Wache tough 2")
        self.change(hp=50, max_hp=50)
        self.guest(cmd=["act", "--fight", "cover"])
        rounds._end = time.monotonic()
        self.played()
        self.assertRegex(self.request(0), r"What happened to Godis: THEY STRIKE BACK")
        mine = [r for r in hud.history(1)[0]["rolls"] if r.get("who") == "Godis"]
        self.assertTrue(mine)
        self.assertIn("Godis: ", hud.roll_cards(mine)[0]["title"])

    def test_one_goes_down_the_other_fights_on_and_helps(self):
        self.fight("Wache weak")
        engine.main(["round", json.dumps(["", self.seat])])
        self.change(hp=0)
        self.assertIn("anderen kämpfen weiter", json.dumps(self.host.get("/api/page").json()["buttons"], ensure_ascii=False))
        self.assertEqual(self.host.post("/api/play", {"text": "Ich stehe auf"}).status_code, 400)
        self.change(self.seat, stats={"REF": 3}, skills={"Shooting": 4, "Melee": 4}, hp=30, max_hp=30, credits=0, xp=0, talents=[])
        before = self.state()["player"]["credits"]
        for _ in range(12):  # nobody waits for the one who is down
            self.guest(cmd=["act", "--fight", "attack", "Wache"])
            self.played()
            if not self.state().get("fight"):
                break
        st = self.state()
        self.assertIsNone(st["fight"])
        self.assertEqual(st["player"]["hp"], 1)
        won = next(r["won"] for r in hud.history(1)[0]["rolls"] if "won" in r)
        self.assertEqual((st["player"]["credits"] - before, st["party"][self.seat]["player"]["credits"]), (won, won))

    def test_down_and_the_others_gone_there_is_a_way_on(self):
        self.fight("Wache weak")
        engine.main(["round", json.dumps(["", self.seat])])
        self.change(hp=0)
        party._seen.clear()  # the last one standing has lost the connection
        self.assertIn('"act"', json.dumps(self.host.get("/api/page").json()["buttons"]))
        self.host.post("/api/play", {"cmd": ["act", "Wieder zu mir kommen"]})
        self.finished()
        self.assertGreater(self.state()["player"]["hp"], 0)

    def test_flight_takes_the_whole_group_along(self):
        self.fight("Wache weak")
        self.change(hp=50, max_hp=50)
        self.change(self.seat, stats={"BODY": 40}, hp=50, max_hp=50)
        for _ in range(4):  # two ones fail whatever the bonus is
            self.guest(cmd=["act", "--fight", "flee"])
            self.host.post("/api/play", {"round": "wait"})
            self.played()
            if not engine.foes(self.state()):
                break
        self.assertFalse(engine.foes(self.state()))

    def test_going_down_ends_the_fight_only_for_the_last(self):
        self.fight("Wache boss")
        self.change(hp=1, stats={"REF": -1}, armor=0, inventory=[], equipped={}, talents=[])
        engine.main(["round", json.dumps(["", self.seat])])
        engine.main(["damage", "9"])
        self.assertTrue(self.state()["fight"])
        with rpgpaths.sitting(self.seat):
            engine.main(["damage", "99"])
        self.assertIsNone(self.state()["fight"])

    def test_a_fight_that_breaks_out_in_a_round(self):
        """Everybody after that is gone for, but each opponent strikes only once."""
        self.change(hp=50, max_hp=50)
        self.change(self.seat, hp=50, max_hp=50)
        self.answers = ['[Narrator]: Drei Wachen springen aus dem Schatten und ziehen ihre Waffen, der Markt leert sich.\nHERE: Wache\nACTIONS: A | B\nDO: foe "Wache" tough 3']
        self.guest(text="Ich pfeife laut")
        self.host.post("/api/play", {"text": "Ich lehne mich an die Wand"})
        self.played()
        self.assertEqual(self.state()["fight"]["targets"], {"": ["Wache 1", "Wache 2", "Wache 3"]})  # only the host still had a turn
        engine.main(["round", json.dumps(["", self.seat])])
        with rpgpaths.sitting(self.seat):
            engine.main(["idle"])
        engine.main(["foe", "Scharfschütze", "normal"])  # comes in while one has acted already
        goals = self.state()["fight"]["targets"]
        self.assertEqual(sorted(x for names in goals.values() for x in names), ["Scharfschütze", "Wache 1", "Wache 2", "Wache 3"])
        self.assertIn("Scharfschütze", goals[""])

    def test_a_wound_of_somebody_else_is_booked(self):
        engine.main(["round", json.dumps(["", self.seat])])
        self.change(self.seat, hp=9, armor=0, equipped={}, inventory=[])
        rpgpaths.save_json(rpgpaths.OPEN_TURN_PATH, {"action": "x", "did": [], "rolls": [{"foes": [["Wache", 1]]}]})
        engine.do(['damage 2 "Nova" | damage 5'])
        self.assertEqual(self.state()["party"][self.seat]["player"]["hp"], 7)
        self.assertEqual(self.state()["player"]["hp"], self.state()["player"]["max_hp"])  # those hits are booked already

    def test_an_ability_of_one_helps_all(self):
        self.change(self.seat, abilities=["suppress", "surgery"], hp=12, max_hp=12, stats={"REF": 3}, skills={"Shooting": 4})
        self.change(hp=2, max_hp=12, injuries=["arm"])
        engine.main(["round", json.dumps(["", self.seat])])
        self.fight("Wache tough 2")
        engine.main(["round", json.dumps(["", self.seat])])
        self.assertEqual(self.guest(cmd=["ability", "surgery"])[0], 200)  # no turn, for whoever is worst off
        self.assertGreater(self.state()["player"]["hp"], 2)
        self.assertEqual(self.state()["player"]["injuries"], [])
        with rpgpaths.sitting(self.seat), mock.patch("random.randint", side_effect=[5, 5]):
            engine.main(["act", "--do", "suppress"])
        self.assertEqual(self.state()["fight"]["targets"], {})
        with contextlib.redirect_stdout(io.StringIO()) as out:
            engine.main(["act", "--fight", "cover"])
        self.assertIn("NOBODY STRIKES at this player", out.getvalue())

    def test_a_patrol_wants_only_the_one_with_the_hardware(self):
        servos = {"name": "Sturm-Servos", "bonus": {"Melee": 3}, "value": 3600, "military": True}
        engine.main(["round", json.dumps(["", self.seat])])
        self.change(self.seat, cyberware=[servos], credits=1000)
        self.change(credits=1000, cyberware=[])
        engine.main(["at", "Kiosk 24/7"])
        with mock.patch("random.random", return_value=0.0):
            told = engine.patrol()
        self.assertIn("Nova: Sturm-Servos", told[0][1])
        self.assertNotIn("Godis", told[0][1])
        host, guest = json.dumps(self.host.get("/api/page").json()), json.loads(self.kira.ask("GET", "/api/page")[1])
        self.assertNotIn("--law", host)
        self.assertIn("--law", json.dumps(guest["buttons"]))
        self.assertEqual(self.guest(cmd=["act", "--law", "hold"])[0], 200)
        self.assertEqual(rounds._moves[self.seat]["text"], "Nachgeben und Strafe zahlen")
        self.host.post("/api/play", {"text": "Ich warte"})
        self.played()
        self.assertEqual((self.state()["party"][self.seat]["player"]["credits"], self.state()["player"]["credits"]), (280, 1000))
        self.assertIn("takes a fine", self.request(0))

    def test_a_witness_concerns_only_the_one_who_did_it(self):
        engine.main(["round", json.dumps(["", self.seat])])
        engine.main(["at", "Kiosk 24/7"])
        self.change(credits=1000)
        self.change(self.seat, credits=1000, witness={"name": "Alte Frau", "crime": "theft", "node": "kiosk", "left": 2})
        host, guest = json.dumps(self.host.get("/api/page").json()["buttons"]), json.dumps(json.loads(self.kira.ask("GET", "/api/page")[1])["buttons"])
        self.assertNotIn("--witness", host)
        self.assertIn("--witness", guest)
        self.assertEqual(self.guest(cmd=["act", "--witness", "pay"])[0], 200)
        self.assertEqual(rounds._moves[self.seat]["text"], "Alte Frau Schweigegeld zahlen")
        self.host.post("/api/play", {"text": "Ich warte"})
        self.played()
        guest = self.state()["party"][self.seat]["player"]
        self.assertEqual((guest["credits"], guest.get("witness"), self.state()["player"]["credits"]), (900, None, 1000))
        self.assertIn("has seen nothing", self.request(0))

    def jailed(self, seat, stars=2, at="datenfluss"):
        engine.main(["round", json.dumps(["", self.seat])])
        engine.main(["at", at])
        self.change(seat, wanted={"stars": stars, "for": ["theft"], "tick": 0})
        with rpgpaths.sitting(seat):
            engine.lock_up(engine.load_state())
            engine.serve()  # the turn of the arrest is over

    def cell(self, seat=""):
        return engine.jail.of(self.seen_by(seat)["player"])

    def test_one_sits_in_a_cell_and_watches(self):
        self.jailed(self.seat)
        bar = self.spot()
        self.assertNotEqual(bar, self.spot(self.seat))
        self.assertEqual(self.cell(self.seat)["left"], 3)
        guest = json.dumps(json.loads(self.kira.ask("GET", "/api/page")[1])["buttons"])
        self.assertIn('"jail", "sit"', guest)
        self.assertNotIn("--jail", json.dumps(self.host.get("/api/page").json()["buttons"]))
        self.assertEqual(self.guest(cmd=["jail", "sit"])[0], 200)
        self.assertNotIn("--jail", json.dumps(json.loads(self.kira.ask("GET", "/api/page")[1])["buttons"]))
        self.assertEqual([p["what"] for p in self.host.get("/api/round").json()["players"]], ["open", "jail"])
        self.assertNotEqual(self.guest(text="Ich rufe um Hilfe")[0], 200)  # the decision holds until it is taken back
        for left in (3, 2):
            self.assertEqual(self.cell(self.seat)["left"], left)
            asked = len(self.seen)
            self.host.post("/api/play", {"text": "Ich sehe mich um"})  # nobody waits for the one in the cell
            self.played()
            self.assertEqual(len(self.seen), asked + 1)
        self.assertIsNotNone(self.cell(self.seat))
        self.host.post("/api/play", {"text": "Ich trinke aus"})
        self.played()
        self.assertEqual((self.cell(self.seat), self.spot(self.seat), self.state().get("spots")), (None, bar, None))  # free, and with the others again
        self.assertNotIn("wanted", self.state()["party"][self.seat]["player"])

    def test_trying_something_after_all(self):
        self.jailed(self.seat)
        self.guest(cmd=["jail", "sit"])
        self.assertTrue(json.loads(self.kira.ask("GET", "/api/round")[1])["sits"])
        self.assertEqual(self.guest(round="try")[0], 200)
        self.assertFalse(json.loads(self.kira.ask("GET", "/api/round")[1])["sits"])
        self.assertEqual(self.guest(cmd=["act", "--jail", "crack"])[0], 200)
        self.assertEqual(rounds._moves[self.seat]["text"], "Am Schloss arbeiten")

    def test_all_of_them_sit(self):
        self.jailed(self.seat)
        with rpgpaths.sitting(""):
            self.change(wanted={"stars": 3, "for": ["assault"], "tick": 0})
            engine.lock_up(engine.load_state())
        self.assertEqual(self.spot(), self.spot(self.seat))  # the same cell
        self.assertIsNone(self.state().get("spots"))
        self.guest(cmd=["jail", "sit"])
        self.assertIsNotNone(self.cell())
        self.host.post("/api/play", {"cmd": ["jail", "sit"]})
        self.assertEqual((self.cell(), self.cell(self.seat), self.spot(), self.state().get("spots")), (None, None, self.spot(self.seat), None))

    def test_an_escape_takes_the_cellmate_along(self):
        self.jailed(self.seat)
        self.change(wanted={"stars": 1, "for": ["theft"], "tick": 0})
        engine.lock_up(engine.load_state())
        state = engine.set_free(engine.load_state(), "escape")
        engine.save_state(state)
        self.assertEqual((self.cell(), self.cell(self.seat)), (None, None))
        self.assertEqual([p["wanted"]["stars"] for p in (self.state()["player"], self.state()["party"][self.seat]["player"])], [2, 3])

    def test_the_way_of_the_law_is_for_one(self):
        self.jailed(self.seat)
        self.change(wanted={"stars": 1, "for": ["theft"], "tick": 0})
        engine.lock_up(engine.load_state())
        engine.save_state(engine.set_free(engine.load_state(), "talk"))
        self.assertEqual((self.cell(), bool(self.cell(self.seat)), self.spot() == self.spot(self.seat)), (None, True, False))

    def test_the_others_pay_the_bail(self):
        self.jailed(self.seat)
        self.change(credits=599)
        self.assertIn('"bail"', json.dumps(self.host.get("/api/page").json()["buttons"]))
        with contextlib.redirect_stdout(io.StringIO()) as out:
            engine.main(["bail", "Nova"])
        self.assertIn("NOT ENOUGH", out.getvalue())
        self.change(credits=1000)
        self.assertEqual(self.host.post("/api/play", {"cmd": ["bail", "Nova"]}).status_code, 200)
        self.assertEqual((self.cell(self.seat), self.state()["player"]["credits"], self.spot(self.seat)), (None, 400, self.spot()))

    def test_what_can_be_done_after_a_release(self):
        self.jailed(self.seat)
        self.both("[Narrator]: Godis bleibt am Tresen sitzen und dreht das leere Glas.\nACTIONS: Zahlen | Tür", "[Narrator]: Nova lauscht den Schritten der Wache auf dem Gang.\nACTIONS: Wache necken [Persuasion 14] | Gitter", guest_first=False)
        self.change(credits=5000)
        self.host.post("/api/play", {"cmd": ["bail", "Nova"]})
        host, guest = json.dumps(self.host.get("/api/page").json()["buttons"], ensure_ascii=False), json.dumps(json.loads(self.kira.ask("GET", "/api/page")[1])["buttons"], ensure_ascii=False)
        for page in (host, guest):  # they stand at the bar again, nobody is in the cell any more
            self.assertTrue("Zahlen" in page and "Wache necken" not in page)
        self.assertTrue("Kaution bezahlt" in guest and "Kaution bezahlt" not in host)
        self.guest(text="Ich danke Godis")
        self.host.post("/api/play", {"text": "Ich nicke"})
        self.played()
        self.assertNotIn("Kaution bezahlt", self.kira.ask("GET", "/api/page")[1])
        self.assertIn("has paid the bail", self.request(2) + self.request(3))

    def test_the_others_break_in(self):
        self.jailed(self.seat)
        turn_ = rpgpaths.load_dict(rpgpaths.OPEN_TURN_PATH)
        for rolls, out in (([], False), ([{"ok": True, "dv": 10}], False), ([{"ok": False, "dv": 14}], False), ([{"ok": True, "dv": 13}], True)):
            rpgpaths.save_json(rpgpaths.OPEN_TURN_PATH, turn_ | {"rolls": rolls})
            engine.main(["free", "Nova"])
            self.assertEqual(self.cell(self.seat) is None, out, rolls)
        self.assertEqual((self.spot(self.seat), self.state().get("spots")), (self.spot(), None))
        self.assertEqual(self.state()["party"][self.seat]["player"]["wanted"]["stars"], 3)

    def test_nobody_is_offered_to_talk_to_themselves(self):
        """The options come with the scene of one of them, but everybody sees them."""
        me, other = (self.state()["player"]["name"].split()[0], self.state()["party"][self.seat]["player"]["name"].split()[0])
        scene = rpgpaths.load_json(rpgpaths.LATEST_SCENE_PATH)
        labels = [f"Discuss the route with {other}", f"Look at {other}'s datapad", f"Ask {me} for help", "Leave the bar"]
        rpgpaths.save_json(rpgpaths.LATEST_SCENE_PATH, scene | {"actions": [{"label": x, "event": "x"} for x in labels]})
        host, guest = json.dumps(self.host.get("/api/page").json()["buttons"]), json.dumps(json.loads(self.kira.ask("GET", "/api/page")[1])["buttons"])
        self.assertEqual([x in host for x in labels], [True, True, False, True])
        self.assertEqual([x in guest for x in labels], [False, True, True, True])

    def test_what_one_owes_is_not_the_others(self):
        with rpgpaths.sitting(self.seat):
            engine.main(["owe", "Juna", "30", "bar tab"])
        st = self.state()
        self.assertEqual((st["player"].get("ties"), st["party"][self.seat]["player"]["ties"]), (None, {"Juna": {"owes": [{"what": "bar tab", "amount": 30}]}}))
        self.change(self.seat, credits=100)
        rpgpaths.save_json(rpgpaths.STATE_PATH, self.state() | {"present": [{"name": "Juna", "how": "here"}]})
        self.assertNotIn('"settle"', json.dumps(self.host.get("/api/page").json()["buttons"]))
        self.assertIn('"settle"', self.kira.ask("GET", "/api/page")[1])
        self.assertEqual(self.guest(cmd=["settle", "Juna"])[0], 200)
        self.assertEqual(self.state()["party"][self.seat]["player"]["credits"], 70)

    def both(self, first, second, guest_first=True, texts=("Ich gehe los", "Ich bleibe hier")):
        """One round: the answers of the model for the one who is first and for the other."""
        self.answers += [x.replace(".", ". " + f"Der Regen trommelt auf Blech und Beton, Runde {len(self.seen) + n}, und irgendwo heult eine Sirene. ", 1) for n, x in enumerate((first, second))]
        one, two = ((lambda t: self.guest(text=t)), (lambda t: self.host.post("/api/play", {"text": t})))[::1 if guest_first else -1]
        one(texts[0])
        two(texts[1])
        self.played()

    def seen_by(self, seat=""):
        return rpgpaths.seated(self.state(), seat)

    def spot(self, seat=""):
        return self.seen_by(seat)["location"]["name"]

    def test_each_can_be_at_a_place_of_their_own(self):
        engine.at("datenfluss")
        bar, seat = self.spot(), self.seat
        self.both("[Narrator]: Nova läuft allein in den Regen hinaus, die Bar bleibt zurück.\nAT: Dunkle Gasse\nHERE: Dex\nAPART: Godis\nACTIONS: Dex fragen | Weiter",
                  '[Narrator]: Godis bleibt am Tresen sitzen und dreht das Glas.\n\n[Juna|f|ruhig]: "Noch eins?"\nAT: ' + bar + "\nHERE: Juna\nACTIONS: Bestellen | Zahlen")
        self.assertEqual((self.spot(), self.spot(seat)), (bar, "Dunkle Gasse"))
        page, other = self.host.get("/api/page").json(), json.loads(self.kira.ask("GET", "/api/page")[1])
        self.assertEqual([[x["name"] for x in p["people"]] for p in (page, other)], [["Juna"], ["Dex"]])
        self.assertTrue("Bestellen" in json.dumps(page["buttons"]) and "Bestellen" not in json.dumps(other["buttons"]) and "Dex fragen" in json.dumps(other["buttons"]))
        self.assertIn("📍 Dunkle Gasse", json.dumps(page["status"], ensure_ascii=False))
        self.assertIn("ELSEWHERE, not in this scene: Nova is at Dunkle Gasse", self.request(1))
        self.assertIn("SPLIT UP", self.seen[1][0]["content"])
        # another part of the town: only the circle of the one who goes there moves
        self.both("[Narrator]: Nova steigt am Bahnhof aus dem Schacht.\nAT: Sektor 2 Gassen\nHERE: nobody\nACTIONS: Weiter | Warten", "[Narrator]: In der Bar flackert das Licht, sonst nichts.\nHERE: Juna\nACTIONS: Weiter | Warten")
        import mapview
        self.assertEqual([mapview.map_data(self.seen_by(s))[2] for s in ("", seat)], ["datenfluss", "bahnhof"])
        self.assertIn("Dunkle Gasse", self.request(2).split("STORY SO FAR")[1])  # goes on where this one was, not in the bar
        self.assertNotIn("Glas", self.request(2).split("Last scene:")[1][:300])
        self.assertIn("Nova", mapview.svg(self.state()))
        self.assertIn("Godis", self.kira.ask("GET", "/map.svg")[1])
        # one of them fights, the other has nothing to do with it
        with rpgpaths.sitting(seat):
            engine.main(["foe", "Schläger", "weak"])
        self.assertEqual([len(engine.foes(self.seen_by(s))) for s in ("", seat)], [0, 1])
        engine.main(["round", json.dumps(["", seat])])
        self.assertEqual(list(self.seen_by(seat)["fight"]["initiative"]), [seat])
        hp = self.state()["player"]["hp"]
        engine.main(["idle"])
        self.assertEqual(self.state()["player"]["hp"], hp)
        self.assertNotIn('"--fight"', json.dumps(self.host.get("/api/page").json()["buttons"]))
        with rpgpaths.sitting(seat):
            engine.main(["give", "Stimpack", "Godis"])  # too far away
            engine.main(["fight", "end"])
        self.assertTrue(any(i["name"] == "Stimpack" for i in self.state()["party"][seat]["player"]["inventory"]))
        # and they meet again: the host comes to Nova
        self.both("[Narrator]: Godis findet Nova im Regen zwischen den Gassen.\nAT: Sektor 2 Gassen\nHERE: Nova\nACTIONS: Reden | Weiter", "[Narrator]: Beide stellen sich unter ein Vordach.\nACTIONS: Reden | Weiter",
                  guest_first=False, texts=("Ich gehe zu Nova", "Ich winke"))
        st = self.state()
        self.assertEqual((self.spot(), self.spot(seat), st.get("spots"), st["party"][seat].get("at")), ("Sektor 2 Gassen", "Sektor 2 Gassen", None, None))
        self.assertIn("THIS IS A GROUP of 2 players at the same place", self.request(len(self.seen) - 1))

    def test_the_host_goes_and_the_guest_stays(self):
        engine.at("datenfluss")
        bar = self.spot()
        self.both("[Narrator]: Godis verschwindet durch den Hinterausgang, Nova bleibt sitzen.\nAT: Hinterhof\nHERE: nobody\nAPART: Nova\nACTIONS: A | B", "[Narrator]: Nova trinkt aus und lauscht dem Regen.\nACTIONS: C | D", guest_first=False)
        self.assertEqual((self.spot(), self.spot(self.seat)), ("Hinterhof", bar))
        self.assertEqual(rpgpaths.unseated(self.seen_by(self.seat)), self.state())  # nothing gets lost on the way
        self.assertIn("ELSEWHERE", self.request(1))
        # Nova follows, and says nothing but the name of the place
        self.both("[Narrator]: Die Tür schlägt hinter Nova zu, der Hof riecht nach Öl.\nAT: Hinterhof\nACTIONS: A | B", "[Narrator]: Zu zweit sieht der Hof gleich kleiner aus.\nACTIONS: A | B")
        self.assertEqual((self.spot(), self.spot(self.seat), self.state().get("spots")), ("Hinterhof", "Hinterhof", None))

    def test_together_unless_somebody_says_otherwise(self):
        engine.at("datenfluss")
        self.both("[Narrator]: Nova tritt in die Gasse, der Regen wird stärker.\nAT: Gasse\nACTIONS: A | B", "[Narrator]: Die Laterne summt über euren Köpfen.\nACTIONS: A | B")
        self.assertEqual((self.spot(), self.spot(self.seat), self.state().get("spots")), ("Gasse", "Gasse", None))
        engine.main(["round", json.dumps(["", self.seat])])
        before = self.state()
        engine.at("Lager")
        engine.regroup(before, "Nova", "", {"apart": {"Nova": 0.1}})  # the second opinion knows better
        self.assertIsNone(self.state().get("spots"))
        before = self.state()
        engine.at("Keller")
        engine.regroup(before, "", "", {"apart": {"Nova": 0.96}})
        self.assertEqual((self.spot(), self.spot(self.seat)), ("Keller", "Lager"))
        engine.main(["round", json.dumps([""])])  # the guest has gone home: their place stays, the host plays on
        engine.at("Dach")
        self.assertEqual((self.spot(), self.spot(self.seat)), ("Dach", "Lager"))
        engine.main(["round", json.dumps(["", self.seat])])
        engine.regroup(self.state(), "", "", {"met": {"Nova": 0.97}})
        self.assertEqual((self.spot(), self.spot(self.seat), self.state().get("spots")), ("Dach", "Dach", None))

    def test_nobody_is_left_alone_in_a_fight(self):
        engine.at("datenfluss")
        engine.main(["round", json.dumps(["", self.seat])])
        self.fight("Wache weak")
        before = self.state()
        engine.at("Gasse")
        engine.regroup(before, "Nova", "", {"apart": {"Nova": 0.99}})
        self.assertIsNone(self.state().get("spots"))

    def test_guests_pack_their_things(self):
        self.change(self.seat, inventory=[{"name": "Cyberdeck", "type": "tool"}])
        self.assertEqual(self.guest(cmd=["pack", "Cyberdeck"])[0], 200)
        self.assertTrue(self.state()["party"][self.seat]["player"]["inventory"][0].get("packed"))

    def test_a_job_pays_everybody(self):
        engine.main(["round", json.dumps(["", self.seat])])
        a, b = self.state()["player"], self.state()["party"][self.seat]["player"]
        engine.main(["quest", "add", "Der Koffer", "holen", "pay", "300"])
        engine.main(["quest", "done", "Der Koffer"])
        st = self.state()
        self.assertEqual([st["player"]["credits"] - a["credits"], st["party"][self.seat]["player"]["credits"] - b["credits"]], [150, 150])
        self.assertEqual([st["player"]["xp"] - a["xp"], st["party"][self.seat]["player"]["xp"] - b["xp"]], [engine.JOB_XP] * 2)

    def test_giving_and_healing(self):
        engine.main(["round", json.dumps(["", self.seat])])
        self.change(inventory=[{"name": "Stimpack", "type": "consumable", "heal": "1d6", "qty": 2}])
        self.change(self.seat, hp=1, inventory=[])
        engine.do(['give "Stimpack" "Nova" | heal 4 "Nova" | give "Mond" "Nova"'])
        st = self.state()
        self.assertEqual((st["player"]["inventory"][0]["qty"], st["party"][self.seat]["player"]["inventory"][0]["qty"], st["party"][self.seat]["player"]["hp"]), (1, 1, 5))

    def test_nobody_speaks_for_the_others(self):
        self.answers = ['[Narrator]: Nova klopft an die Tür des Ladens, drinnen rumpelt es laut und lange.\n[Godis|m|laut]: "Ich bin auch da!"\n[Händler|m|müde]: "Was?"\nHERE: Händler, Godis\nACTIONS: A | B']
        self.guest(text="Ich klopfe")
        self.host.post("/api/play", {"round": "wait"})
        self.played()
        scene = hud.history(2)[0]
        self.assertNotIn("Ich bin auch da", scene["text"])
        self.assertIn("Händler", scene["text"])

    def test_a_round_that_is_stuck_goes_on(self):
        self.answers = [gm.GMError("kein Netz")]
        self.guest(text="Ich klettere")
        self.host.post("/api/play", {"text": "Ich schaue zu"})
        self.stuck()
        now = json.loads(self.kira.ask("GET", "/api/round")[1])
        self.assertIn("kein Netz", now["trouble"])
        self.assertEqual(self.guest(round="drop")[0], 400)  # only the host
        self.guest(round="again")
        self.finished()
        self.assertEqual([s.get("by", "") for s in hud.history(2)], [self.seat, ""])
        self.answers = [gm.GMError("weg")]
        self.guest(text="Ich springe")
        self.host.post("/api/play", {"text": "Ich lache"})
        self.stuck()
        self.host.post("/api/play", {"round": "drop"})
        self.assertFalse(rounds.busy())

    def test_everybody_reads_at_their_own_pace(self):
        self.guest(text="Ich klettere")
        self.host.post("/api/play", {"text": "Ich schaue zu"})
        self.played()
        mine, hosts = json.loads(self.kira.ask("GET", "/api/page")[1]), self.host.get("/api/page").json()
        self.assertEqual([x["id"] for x in mine["recent"]], [x["id"] for x in hosts["recent"]])
        self.assertEqual(len(mine["recent"]), 3)
        self.assertEqual(mine["round"]["players"][1]["me"], True)
        self.assertTrue(mine["buttons"])

    def test_guests_hear_the_recording_of_the_host(self):
        self.answers = ['[Narrator]: Eine Tür geht auf, und eine Frau sieht heraus in den Regen.\n[Mira|f|leise]: "Kommt rein."\nHERE: Mira\nACTIONS: A | B']
        self.guest(text="Ich klopfe")
        self.host.post("/api/play", {"round": "wait"})
        self.played()
        scene, made = hud.history(2)[0]["id"], []

        def speak(segs, engine_, *a):
            made.append(engine_)
            return b"RIFFton", "audio/wav"
        self.assertEqual(self.kira.ask("POST", "/api/tts_scene", {"scene": scene})[0], 403)  # the host has them off
        rpgpaths.save_json(rpgpaths.SETTINGS_PATH, {"audio_enabled": True, "tts_engine": "gemini", "gemini_api_key": "geheim"})
        with mock.patch.object(server, "synthesize_segments", speak):
            status, sound = self.kira.ask("POST", "/api/tts_scene", {"scene": scene, "engine": "elevenlabs"})
            self.assertEqual((status, sound), (200, "RIFFton"))
            r = self.host.post("/api/tts_scene", {"scene": scene, "engine": "gemini"})
            self.assertEqual((r.content, r.headers["X-Kept"], made), (b"RIFFton", "1", ["gemini"]))  # made once
        self.assertEqual(self.kira.ask("POST", "/api/tts_scene", {"scene": "1"})[0], 404)

    def test_everybody_sees_the_faces_of_the_others(self):
        """2026-12-23: the portrait of another player was never painted for anybody but themselves."""
        self.answers = ['[Narrator]: Es regnet, und der Schwarzmarkt leert sich langsam, bis nur noch zwei Händler da sind.\n[Mira|f]: "Kommt rein."\nHERE: Mira\nACTIONS: A | B']
        self.guest(text='Ich rufe "Hallo, ist da jemand?"')
        self.host.post("/api/play", {"round": "wait"})
        self.played()
        self.change(self.seat, handle="Sparks", look="short white hair, green jacket")
        rpgpaths.save_json(rpgpaths.SETTINGS_PATH, {"images_enabled": True, "image_engine": "pollinations"})
        with mock.patch.object(providers, "enqueue"):
            self.host.get("/api/page")
            index = rpgpaths.load_json(providers.IMAGE_INDEX, {})
            nova, godis = (next(i for i, x in index.items() if x["key"] == "char:" + n) for n in ("nova", "godis"))
            self.assertIn("short white hair, green jacket", index[nova]["prompt"])
            self.assertNotIn("char:sparks", [x["key"] for x in index.values()])
            for iid in (nova, godis):
                with open(providers.image_path(iid), "wb") as f:
                    f.write(b"x")
                self.addCleanup(os.remove, providers.image_path(iid))
            host, guest = self.host.get("/api/page").json(), json.loads(self.kira.ask("GET", "/api/page")[1])
        face, mine = ("/img/" + providers.address(i) for i in (nova, godis))
        self.assertEqual((host["face"], guest["face"]), (mine, face))
        for page in (host, guest):
            self.assertEqual((page["party"]["Nova"], page["party"]["Sparks"], page["party"]["Godis"]), (face, face, mine))
        told = host["recent"][-2]["lines"]  # the last scene is the one of the host, who only waits
        self.assertEqual([(x["who"], x["face"]) for x in told if x.get("who")][:1], [("Nova", face)])
        self.assertEqual([x["key"] for x in hud.speakers('[Sparks|f]: "Hier lang."\n[Nova]: "Los."\n[Mira]: "Ja."', rpgpaths.load_json(rpgpaths.STATE_PATH))], ["char:nova", "char:mira"])  # one picture, whatever they are called
        scenes = hud.history()
        scenes[-2]["said"] = {"to": "Mira", "words": "Hallo?"}
        with mock.patch.object(hud, "history", lambda *a: scenes), mock.patch.object(providers, "enqueue"):
            self.assertEqual(self.host.get("/api/page").json()["chat"][-2]["ui"][0], {"type": "avatar", "name": "Nova", "imageUrl": face, "size": 64})  # in the log as well
        self.assertTrue(guest["recent"][-2]["lines"][0]["me"])
        with rpgpaths.sitting(self.seat):
            self.assertEqual(hud.without_look(rpgpaths.load_json(rpgpaths.STATE_PATH), ["Godis", "Sparks", "Mira"]), ["Mira"])  # nobody else describes them

    def test_the_time_is_the_hosts_choice(self):
        self.assertEqual(self.host.post("/api/party", {"seconds": 5}).json()["seconds"], rounds.LEAST)
        self.assertEqual(self.host.post("/api/party", {"seconds": 120}).json()["seconds"], 120)
        self.assertEqual(self.kira.ask("POST", "/api/party", {"seconds": 40})[0], 404)


if __name__ == "__main__":
    unittest.main()

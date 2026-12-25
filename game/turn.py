"""The end of a turn: the game master's answer comes in on stdin, everything it changes goes into the save.

    [Narrator]: Rain drums on the window. The datapad blinks.
    [Mira|f|calm, mocking]: "You're late, runner."
    [Narrator]: She slides a chip across the table.
    ACTIONS: Take the chip | Haggle for more [Persuasion 10] | Leave
    DO: contact "Mira" "offers a job in the Dataflow bar" | item add "Data chip"
    LOG: Met Mira in the Dataflow bar, she offers a job.
    AT: Dataflow bar
    HERE: Mira, Dex (remote)
    LOOK: Mira=young woman, silver undercut, red jacket
    PLACE: smoky bar, neon signs, rain on the windows

Lines starting with ACTIONS:, DO:, LOG:, AT:, HERE:, LOOK:, PLACE: or ALERT: (Title|Text|success) are instructions, everything else is
the scene. [<skill> <DV>] behind an option: the button shows the chance, the script rolls when it is pressed. DO = commands of
engine.py. AT = where the player is at the end of the scene, HERE = who is with them. LOOK and PLACE describe new people and places for their picture.
The same call twice changes nothing twice: to correct a DO line that was refused, send the same scene once more.
"""
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import engine  # noqa: E402
import handover  # noqa: E402
import hud  # noqa: E402
import i18n  # noqa: E402
import rpgpaths  # noqa: E402
import mapview  # noqa: E402
import scene_tags  # noqa: E402
import ties  # noqa: E402

KEYS = ("APART", "ACTIONS", "DO", "LOG", "AT", "PLACE", "ALERT", "LOOK", "HERE", "TAB", "ABILITY", "WITNESS")
ALIASES = {"ACTION": "ACTIONS", "AKTIONEN": "ACTIONS", "OPTIONS": "ACTIONS", "OPTIONEN": "ACTIONS", "CHANGES": "DO", "ORT": "AT", "LOCATION": "AT", "PRESENT": "HERE", "ANWESEND": "HERE", "FÄHIGKEIT": "ABILITY", "ZEUGE": "WITNESS", "ZEUGIN": "WITNESS"}
MARKUP = r"[*_`#>\s]*"  # models like **ACTIONS:** or "- ACTIONS:"
KEY_RE = re.compile(rf"\s*(?:-\s+)?{MARKUP}({'|'.join(KEYS + tuple(ALIASES))}){MARKUP}:{MARKUP}(.*)$", re.I)
BULLET_RE = re.compile(r"\s*(?:[-*•]|\d+[.)])\s+(.+)$")


def parse(raw):
    scene, opts = [], {k: [] for k in KEYS}
    in_list = None  # after an empty "ACTIONS:" or "DO:" the entries may follow as a list
    for line in raw.splitlines():
        m = KEY_RE.match(line)
        if m:
            key, val = m.group(1).upper(), m.group(2).strip().rstrip("*_`").strip()
            key = ALIASES.get(key, key)
            in_list = key if key in ("ACTIONS", "DO") and not val else None
            if val:
                opts[key].append(val)
            continue
        b = BULLET_RE.match(line) if in_list else None
        if in_list and not line.strip():
            continue
        if b or (in_list and "|" in line and not line.lstrip().startswith("[")):
            opts[in_list].append((b.group(1) if b else line).strip().strip("*_`").strip())
            continue
        in_list = None
        scene.append(line)
    return "\n".join(scene).strip(), opts


def slug(label):
    s = re.sub(r"[\W_]+", "_", label.strip().lower()).strip("_")
    return s[:40] or "action"


CHECK_RE = re.compile(r"\s*[\[(]([^\[\]()]+)[\])]\W*$")
CHECK_FIRST = re.compile(r"\W*\[([^\[\]]+)\]\s*(?=\w|[\"„“])")


KEYS_LEFT = re.compile(r"(?:\s+(?:" + "|".join(KEYS) + r")\b:?)+\s*$")  # 'Pay her [Charm 10] DO LOG': the next lines ran into it
TAG_RE = re.compile(r"\s*\[([^\[\]]*\d[^\[\]]*)\]")  # a tag with a number, anywhere


SURE = 0.5  # the decision model says "this takes a roll" with less than that: no dice. Measured with 53 actions: everyday ones 0.00-0.20, risky ones 0.42-1.00


def option(label, scene=""):
    """'Hack the drone [Hacking 10]' -> {"label": "Hack the drone", "event": …, "check": ["Hacking", 10]}."""
    label = KEYS_LEFT.sub("", label).strip()
    for where in (CHECK_RE, CHECK_FIRST):  # some models put it in front
        m = where.search(label) if where is CHECK_RE else where.match(label)
        check = engine.option_check(m[1]) if m else None
        if check or m and "<" in m[1]:  # "[<skill> <DV>]": copied from the template
            label = (label[:m.start()] + label[m.end():]).strip()
            break
    if not check:  # '[Love 10]': no skill of this game, so no roll and nothing on the button that looks like one
        label = TAG_RE.sub("", label).strip() or label
    if check and (engine.harmless(label, check[0]) or engine.walking(label, scene) or engine.everyday(label, check[0])):
        check = None
    return {"label": label, "event": slug(label)} | ({"check": check} if check else {})


def corrected(old, new, alike=0.5):
    """The last scene once more with a better text. A new scene shares only tags and small words with it."""
    import difflib
    return difflib.SequenceMatcher(None, old.split()[:300], new.split()[:300], autojunk=False).ratio() > alike


def handed_over(text, orders, before, book):
    """The DO lines, and with them what somebody hands the player in the scene if they leave it out. What was booked that way in the last
    turn of this player and is written down only now does not come twice."""
    p = before["player"]
    has = [a for line in orders for a in engine.parse_do(line)]
    was, new = handover.core(p.get("handed")), None
    names = lambda q: {n for n in (q.get("name"), q.get("handle"), str(q.get("name") or "").split(" ")[0]) if n}  # noqa: E731
    if not (engine.foes(before) or any(a[0] == "shop" or a[:2] == ["item", "add"] for a in has) or any(isinstance(r, dict) and r.get("ok") is False for r in book.get("rolls") or [])):
        new = handover.found(text, names(p), {n for _, q in rpgpaths.others(before) for n in names(q)})
        if new and (engine.is_money(new) or any(isinstance(x, dict) and handover.core(x.get("name")) == handover.core(new) for x in p.get("inventory") or [])
                    or engine.item_gain(["item", "add", new]) > engine.TRIFLE):  # things of value are never just given
            new = None
        sure = (book.get("judged") or {}).get("handed")
        if sure is not None:  # the second opinion: it knows better whether, but only the text can say what
            new = None if sure < 0.3 else new or (handover.loose(text, names(p)) if sure > 0.9 else None)
            if new and (engine.is_money(new) or engine.item_gain(["item", "add", new]) > engine.TRIFLE):
                new = None
    if was and any(a[:2] == ["item", "add"] for a in has):
        late = lambda x: any(a[:2] == ["item", "add"] and len(a) > 2 and handover.core(a[2]) == was for a in engine.parse_do(x))  # noqa: E731
        orders = [x for line in orders for x in line.split("|") if not late(x)]
    if was or new:
        state = engine.load_state()
        state["player"].pop("handed", None)
        engine.save_state(state)
    return orders + ([f'item add "{new}"'] if new else []), new


AMOUNT = re.compile(r"\b(\d{1,4})\s*(?:cr\b|credits?|coins?|gold|münzen|bucks|eddies)", re.I)


YOUR_BILL = re.compile(r"\b(?:your|deine[nr]?|eure[nr]?)\s+(?:\w+\s+)?" + ties.DUE.pattern, re.I)


def relations(text, judged, did, log):
    """What the second opinion has seen and the game master has not written down: a new debt, somebody's anger or gratitude."""
    state = engine.load_state()
    p, changed = state["player"], False
    for who, sure in (judged.get("owes") or {}).items():
        if sure is not None and sure > (0.35 if YOUR_BILL.search(text) else 0.9) and not any(d.startswith("owe ") for d in did) and not ties.debts(ties.find(p, who)[1]):
            found = [int(n) for n in AMOUNT.findall(text)]
            what = ties.DUE.search(text)
            changed = ties.owe(p, who, found[0] if len(set(found)) == 1 else None, what[0].lower() if what else "") or changed
    for who, (what, sure) in (judged.get("mood") or {}).items():
        if sure > 0.9 and not any(d.startswith(f"mood {who} ".lower()) for d in did):
            changed = ties.feel(p, who, what == "better", log[-1] if log else "") or changed
    if changed:
        engine.save_state(state)


def name_of(state):
    return (state.get("player") or {}).get("name") or "?"


def finish(raw):
    """Books the changes, stores the scene. What could not be done is printed (DO failed … / DO skipped …), gm.py reads it."""
    scene, opts = parse(raw)
    before = rpgpaths.load_json(rpgpaths.STATE_PATH)
    scene = scene_tags.without(scene, (before.get("player") or {}) if isinstance(before, dict) else {}, *(p for _, p in rpgpaths.others(before if isinstance(before, dict) else {})))
    if not scene or not rpgpaths.has_character(before):
        print("Nothing saved: " + ("there is no character yet." if scene else "no scene text."))
        return 2
    last, turn = rpgpaths.load_dict(rpgpaths.LATEST_SCENE_PATH), rpgpaths.load_dict(rpgpaths.OPEN_TURN_PATH)
    text, old = scene_tags.normalize_scene(scene), str(last.get("text") or "")
    repeated = text == old or not turn and corrected(old, text)
    book, path = (last, rpgpaths.LATEST_SCENE_PATH) if repeated else (
        turn or {"action": "", "at": int(time.time()), "did": last.get("late"), "rolls": last.get("late_rolls")}, rpgpaths.OPEN_TURN_PATH)
    if not repeated and not turn:
        rpgpaths.save_json(path, book)  # what the changes roll belongs to this scene
    orders, new = (opts["DO"], None) if repeated else handed_over(text, opts["DO"], before, book)
    did, problems = engine.do(orders, book.get("did") or [])
    if new and any(d.startswith("item add") for d in did):
        state = engine.load_state()
        state["player"]["handed"] = new
        engine.save_state(state)
    prior = engine.load_state()  # where everybody was before this scene leads somewhere else
    held = engine.foes(before) and engine.missed() or engine.controlled(prior) or engine.jail.of(prior["player"])  # the dice have said that the player does not get away, a patrol waits, or they are in a cell
    for place in [] if held else opts["AT"][-1:]:
        if engine.may_go(place, text):
            engine.at(place)
    now = engine.load_state()
    where = (book.get("judged") or {}).get("where")
    if where and where[1] > 0.9 and not held and not repeated and mapview.map_data(now)[2] == mapview.map_data(before)[2]:  # the name of the spot says nothing, but the scene does
        named = next((p for p in opts["AT"][-1:] if not engine.find_node(now, p)), "") or next((n["name"] for n in mapview.map_data(now)[0] if n["id"] == where[0]), "")
        if not engine.UNDERWAY.search(named):
            engine.at(named, where[0])
        now = engine.load_state()
    if hud.place_key(now) != hud.place_key(before):
        engine.left_behind(before, now)
    if not repeated:
        engine.regroup(prior, " ".join(opts["APART"]), " ".join(opts["HERE"][-1:]), book.get("judged") or {})
    rpgpaths.save_json(path, book | rpgpaths.load_dict(path) | {"did": did})  # with what the changes have rolled; at once: a call that is stopped halfway and repeated must not book twice
    if opts["ABILITY"] and not repeated:
        engine.christen(opts["ABILITY"])
    spot = lambda st: (st.get("location") or {}).get("name") if isinstance(st.get("location"), dict) else st.get("location")  # noqa: E731
    end = (scene_tags.parse_segments(text) or [("Narrator", "")])[-1][0].split("|")[0].strip()  # nobody who has the last word has left, unless it came over the radio
    voice = "" if end == "Narrator" or engine.FAR.search(text) else end
    if engine.meet(opts["HERE"], [n for n in scene_tags.speakers(text) if n != "Narrator"], spot(before) != spot(engine.load_state()), voice):
        opts["ALERT"].append(f"{i18n.t('fight_gone_title')}|{i18n.t('fight_gone')}|info")
    engine.names_told(before, [(tag.split("|")[0].strip(), line) for tag, line in scene_tags.parse_segments(text) if tag.split("|")[0].strip() != "Narrator"])
    open_air = (book.get("judged") or {}).get("outside")
    now = engine.load_state()
    if not repeated and open_air is not None and isinstance(now.get("location"), dict):
        now["location"].pop("roof", None)
        engine.save_state(now | {"location": now["location"] | ({"roof": False} if open_air > 0.8 else {"roof": True} if open_air < 0.2 else {})})
    opts["ALERT"] += [f"{i18n.t('wet_title')}|{i18n.t('wet_text', name=name.replace('|', '/'))}|warning" for name in engine.settle(not repeated)]
    if not repeated:
        opts["ALERT"] += [f"{title}|{what}|{kind}" for title, what, kind in engine.patrol() + engine.eyes(opts["WITNESS"])]
        relations(text, book.get("judged") or {}, did, opts["LOG"])
        felt = engine.feelings(book.get("judged") or {})
        opts["ALERT"] += ["|".join(felt)] if felt else []
        now = engine.load_state()
        if ties.walked_out(now, engine.present(before)):
            engine.save_state(now)
    for title, what in problems:  # the scene may tell of a purchase or a find that never happened: player and next turn get the truth
        opts["ALERT"].append(f"{i18n.t(title)}|{what}|warning")
        opts["LOG"].append(what)
    logged = "\n".join(engine.last_log(5)) if repeated else ""
    for x in opts["LOG"]:
        if x not in logged:
            here = engine.load_state()
            engine.log(f"{name_of(here)} at {engine.place_of(here, here.get('seat') or rpgpaths.HOST)}: {x}" if here.get("spots") else x)
    labels = [x.strip() for line in opts["ACTIONS"] for x in line.split("|") if x.strip()]
    options, sure = [option(x, text) for x in labels[:4]], (book.get("judged") or {}).get("rolls") or {}
    inside = engine.jail.of((engine.load_state() or {}).get("player"))
    for o in options:
        if inside and o.get("check"):
            o["check"] = engine.cell_test(engine.load_state()["player"], None, o["check"])
        elif o.get("check") and sure.get(o["label"]) is not None and sure[o["label"]] < SURE and not engine.foes(engine.load_state()):
            o.pop("check")
    now = engine.load_state()
    if rpgpaths.playing(now) or now.get("spots"):  # each place has its own
        engine.save_state(now | {"offers": options})
    hud.save_scene(scene, options, opts["LOOK"], "".join(opts["PLACE"][-1:]), opts["ALERT"], did)
    st, seen = rpgpaths.load_json(rpgpaths.STATE_PATH), before.get("pending_events")
    if isinstance(st, dict) and isinstance(st.get("pending_events"), list) and st["pending_events"]:
        # shown with this scene; only those: another one may have come in meanwhile
        st["pending_events"] = [e for e in st["pending_events"] if e not in seen] if isinstance(seen, list) else []
        rpgpaths.save_json(rpgpaths.STATE_PATH, st)
    return 0


if __name__ == "__main__":
    sys.exit(finish(sys.stdin.read()))

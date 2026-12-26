"""What the player sees, built from the save: status line, story, quests, character, inventory, map and the forms of a new game.

Everything is a list of small nodes ({"type": "text", "value": …}, {"type": "button", "label": …, "cmd": […]}), page.html draws
them. No model writes any of it, so the screen looks the same with every model and costs no waiting time.
All texts come from lang/<code>.json via i18n.t() in the game language.
"""
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import i18n  # noqa: E402
import flesh  # noqa: E402
import jail  # noqa: E402
import law  # noqa: E402
import mapview  # noqa: E402
import ripperdoc  # noqa: E402
import rpgpaths  # noqa: E402
import savecheck  # noqa: E402
import scene_tags  # noqa: E402
import weather  # noqa: E402
import world  # noqa: E402

t = i18n.t
NARRATOR_TAGS = scene_tags.NARRATOR_ALIASES
VISUALS_PATH = os.path.join(rpgpaths.SAVE_DIR, "visuals.json")
MAX_EVENTS = 5
MAX_ROLLS = 5
RECENT = 8  # playing together: so many scenes back everybody can read at their own pace
SLOT_KEYS = {"armor": "slot_armor", "head": "slot_head", "body": "slot_body", "torso": "slot_body", "hands": "slot_hands",
             "hands_weapon": "slot_hands", "weapon": "slot_weapon", "deck": "slot_deck", "cyberdeck": "slot_deck"}
DEFAULT_SLOTS = ["head", "body", "hands", "deck"]
# Extra stats important enough for the status bar (shown there, not repeated in "Weitere Stats").
BADGE_EXTRAS = {"humanity", "menschlichkeit", "heat", "fahndung", "ram", "stamina", "ausdauer", "luck", "glueck", "glück"}

# Keys the view model understands; anything else that is a plain value or a
# flat dict is shown under "Weitere Stats" (extended rule sets).
PLAYER_KEYS = {
    "name", "archetype", "gender", "hp", "max_hp", "essence", "essenz", "max_essence", "credits",
    "xp", "edge", "max_edge", "armor", "stats", "attributes", "skills", "conditions", "cyberware",
    "inventory", "equipped", "equipment", "vehicles", "ip", "luck", "humanity", "max_humanity",
    "spots", "at", "offers", "ties", "known_to", "soaking", "handed", "programs", "handle", "role", "role_rank", "death_saves", "points", "talents", "used",
    "control", "abilities", "injuries", "rep", "focus", "shortcut", "heart", "cool", "deeds", "earned", "ability_names", "witness", "wanted", "jail", "freed",
}
STATE_KEYS = PLAYER_KEYS | {
    "player", "campaign", "paused", "character_created", "world_tick", "world_time", "datetime",
    "game_time", "date", "time", "location", "quests", "factions", "pending_events", "log_entries",
    "available_jobs", "discovered_sectors", "ruleset", "map", "fight", "patrol", "came", "shops", "since", "present", "corrections", "slip", "world", "language", "contacts", "weather", "party", "seat", "table", "acted", "idle", "newcomers",
}


# --------------------------------------------------------------------------
# State -> view model (one place that knows every save layout)
# --------------------------------------------------------------------------
def _num(v, default=0):
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return v
    try:
        return float(str(v).replace("+", "").split("/")[0])
    except ValueError:
        return default

def engine_ties(st):
    import ties
    return ties.of(st.get("player"))


def same_name(a, b):
    import engine
    return engine.same(a, b)


def known_people(st):
    import engine
    return engine.contacts(st)


def view(st):
    p = st.get("player") if isinstance(st.get("player"), dict) else st
    loc = st.get("location")
    loc_name, danger, loc_notes = loc, None, None
    if isinstance(loc, dict):
        loc_name, danger, loc_notes = loc.get("name"), loc.get("danger_level"), loc.get("notes")

    quests = st.get("quests")
    qlist = []
    if isinstance(quests, list):
        qlist = [q if isinstance(q, dict) else {"title": str(q)} for q in quests]
    elif isinstance(quests, dict) and ("active" in quests or "target" in quests):
        qlist = [{"title": quests.get("active"), "notes": quests.get("target"), "status": "active"}]
        danger = danger or quests.get("danger")
    elif isinstance(quests, dict):
        qlist = [{"title": k, "notes": str(v)} for k, v in quests.items()]

    extras = {}
    for src, known in ((st, STATE_KEYS), (p, PLAYER_KEYS)):
        if src is st and src is p and known is PLAYER_KEYS:
            continue
        for k, v in src.items():
            if k not in known and not isinstance(v, list):
                extras[k] = v

    return {
        "name": p.get("name", "Runner"), "archetype": p.get("archetype") or p.get("role"),
        "hp": p.get("hp"), "max_hp": p.get("max_hp", p.get("hp")),
        "essence": p.get("essence", p.get("essenz")), "max_essence": p.get("max_essence"),
        "credits": p.get("credits"), "xp": p.get("xp"),
        "edge": p.get("edge"), "max_edge": p.get("max_edge"), "armor": p.get("armor"),
        "stats": p.get("stats") or p.get("attributes") or {},
        "skills": p.get("skills") or {}, "conditions": p.get("conditions") or [],
        "cyberware": p.get("cyberware") or [], "inventory": p.get("inventory") or [],
        "equipped": p.get("equipped") or p.get("equipment") or {},
        "vehicles": p.get("vehicles") or st.get("vehicles") or [],
        "location": loc_name, "danger": danger, "location_notes": loc_notes,
        "time": st.get("world_time") or st.get("datetime") or st.get("game_time") or st.get("date"),
        "tick": st.get("world_tick"), "paused": bool(st.get("paused")),
        "pending_events": st.get("pending_events") or [],
        "quests": qlist, "factions": st.get("factions") or {},
        "jobs": st.get("available_jobs") or [], "sectors": st.get("discovered_sectors") or [],
        "extras": extras,
        "ip": p.get("ip"), "luck": p.get("luck"), "humanity": p.get("humanity"),
        "max_humanity": p.get("max_humanity"), "programs": p.get("programs") or [],
        "role": p.get("role") or p.get("archetype"), "role_rank": p.get("role_rank"),
        "handle": p.get("handle"), "red": str(st.get("ruleset", "")).startswith("neon_ash_red"),
        "lite": st.get("ruleset") == "neon_ash_lite", "contacts": known_people(st) | {k: "" for k in engine_ties(st) if not any(same_name(k, x) for x in known_people(st))},
        "state": st,
    }


# --------------------------------------------------------------------------
# Nodes
# --------------------------------------------------------------------------
def text(value, style=None, bold=None, color=None):
    n = {"type": "text", "value": str(value)}
    if style:
        n["style"] = style
    if bold:
        n["bold"] = True
    if color:
        n["color"] = color
    return n


def button(label, variant="outlined", **what):
    """what: cmd = words for engine.py ("act …" starts a story turn), form = name of a form, fields = ids of its inputs."""
    return {"type": "button", "label": label, "variant": variant} | what


def each_button(entries, *cmd):
    """One button per entry = (button text, last word of the command)."""
    return [{"type": "row", "children": [button(label, cmd=[*cmd, str(value)]) for label, value in entries]}] if entries else []


def clip(s, n):
    s = str(s)
    return s if len(s) <= n else s[:max(1, n - 1)].rstrip() + "…"

def bullets(lines):
    return {"type": "list", "items": [text(x) for x in lines]}

def alert(message, title=None, severity="info"):
    n = {"type": "alert", "message": str(message), "severity": severity}
    if title:
        n["title"] = title
    return n

def badge(value, color="secondary"):
    return {"type": "badge", "value": value, "color": color}

def fmt(v):
    if isinstance(v, bool):
        return t("yes") if v else t("no")
    if isinstance(v, float):
        return f"{v:g}"
    if isinstance(v, dict):
        if "name" in v:
            return str(v["name"]) + (f" ({v['bonus']})" if v.get("bonus") else "")
        if "max" in v and ("cur" in v or "current" in v):
            return f"{v.get('cur', v.get('current'))}/{v['max']}"
        return ", ".join(f"{k}: {fmt(x)}" for k, x in v.items())
    if isinstance(v, list):
        return ", ".join(fmt(x) for x in v)
    return str(v)

def signed(v):
    n = _num(v, None)
    if n is None:
        return str(v)
    n = int(n) if n == int(n) else n
    return f"+{n}" if n > 0 else str(n)

def slot_label(slot):
    return t(SLOT_KEYS[slot]) if slot in SLOT_KEYS else slot


# --------------------------------------------------------------------------
# Pictures: what they are called and how they are described
# --------------------------------------------------------------------------
GENDER_WORDS = {"m": "man", "male": "man", "mann": "man", "w": "woman", "f": "woman", "female": "woman",
                "frau": "woman", "männlich": "man", "maennlich": "man", "weiblich": "woman",
                "d": "androgynous person", "n": "androgynous person"}

GENDER_HINT = re.compile(r"\b(man|woman|male|female|guy|girl|boy|lady|gentleman|androgynous|"
                         r"mann|frau|männlich|weiblich|junge|mädchen)\b", re.I)

GENDER_LEAD = {"man": "a man, masculine face, male", "woman": "a woman, feminine face, female"}

def subject_key(name):
    """Key for pictures. Letters of every script count, or all Cyrillic/Chinese names would share one face."""
    return re.sub(r"[\W_]+", "_", str(name).strip().lower()).strip("_") or "unknown"

def load_visuals():
    vis = rpgpaths.load_json(VISUALS_PATH, {}) or {}
    vis.setdefault("characters", {})
    vis.setdefault("locations", {})
    return vis

def remember_looks(looks, place_look, st):
    """LOOK and PLACE: how new people and places look -> visuals.json. The first description stays: each is painted once."""
    vis, place = load_visuals(), place_key(st)
    found = [("characters", name.strip(), look.strip()) for name, _, look in (x.partition("=") for x in looks)]
    found.append(("locations", place or "", place_look.strip()))
    for group, name, look in found:
        if name and look:
            vis[group].setdefault(subject_key(name), {}).setdefault("look", look)
    if any(name and look for _, name, look in found):
        rpgpaths.save_json(VISUALS_PATH, vis)

def place_key(st):
    """The place a picture belongs to: a place of the map. A spot near it ("alley behind the bar") has none of its own."""
    loc = st.get("location") if isinstance(st.get("location"), dict) else {"name": st.get("location")}
    place = mapview.map_data(st)[2] if mapview.has_map(st) else loc.get("name")
    return subject_key(place) if place else None

def location_item(st):
    key = place_key(st)
    if not key:
        return None
    loc = st.get("location") if isinstance(st.get("location"), dict) else {"name": st.get("location")}
    look = load_visuals()["locations"].get(key, {}).get("look")
    m = st.get("map") if isinstance(st.get("map"), dict) else {}
    nodes = m.get("nodes") if isinstance(m.get("nodes"), list) else []
    node = next((n for n in nodes if isinstance(n, dict) and n.get("id") == loc.get("node")), {})
    if not look:
        notes = loc.get("notes")
        notes = ", ".join(map(str, notes)) if isinstance(notes, list) else notes
        look = ", ".join(str(x) for x in (str(loc["name"]).split(" – ")[0], node.get("type"), notes, weather.painted(st, node)) if x)
    return {"kind": "location", "key": "loc:" + key, "prompt": look}

def known_gender(key, name, tag_parts, player=None):
    """Gender for a portrait: the player's own choice, then the speaker tag, then the voice registry (characters.json)."""
    g = str(player.get("gender") or "") if player else ""
    if not g and len(tag_parts) > 1:
        g = tag_parts[1].strip()
    if not g:
        reg = rpgpaths.load_json(os.path.join(rpgpaths.SAVE_DIR, "characters.json"), {}) or {}
        rec = reg.get(key) or next((r for r in reg.values() if isinstance(r, dict)
                                    and subject_key(str(r.get("name", ""))) == key), {})
        g = str((rec or {}).get("gender", ""))
    return GENDER_WORDS.get(g.lower())

def portrait_item(name, tag_parts, player=None):
    key = subject_key(name)
    vis = load_visuals()["characters"].get(key, {})
    look = vis.get("look") or (player or {}).get("look")
    gender = known_gender(key, name, tag_parts, player)
    if not look:
        style = tag_parts[2].strip() if len(tag_parts) > 2 else ""
        look = ", ".join(x for x in (GENDER_LEAD.get(gender, gender or "person"), style) if x)
    elif gender in GENDER_LEAD:
        # Free picture models drift to androgynous/female faces in neon styles, even with "male" in the
        # middle of the prompt. The gender must lead, stated plainly and with the face it implies.
        look = f"{GENDER_LEAD[gender]}, {look}"
    elif gender and not GENDER_HINT.search(look):
        look = f"{gender}, {look}"
    return {"kind": "portrait", "key": "char:" + key, "prompt": look, "rough": not (vis.get("look") or (player or {}).get("look"))}

def cast(st):
    """Everybody who plays along, by every name they are called by -> {key: player}. A first name that belongs to somebody of the story stays theirs."""
    import engine
    who = [p for p in (st.get("player"), *(p for _, p in rpgpaths.others(st))) if isinstance(p, dict) and p.get("name")]
    taken = {subject_key(n) for n in (*engine.contacts(st), *(x["name"] for x in engine.present(st)))}
    out = {subject_key(n): p for x in ("handle", "name") for p in reversed(who) for n in [p.get(x)] if n}
    for p in who:
        for n in engine.called(p):
            if subject_key(n) not in taken:
                out.setdefault(subject_key(n), p)
    return out


def without_look(st, names):
    """Who of them, and of the speakers of the last scene, has never been described. Players describe their characters themselves."""
    known, players = load_visuals()["characters"], cast(st)
    last = scene_tags.speakers(str(rpgpaths.load_dict(rpgpaths.LATEST_SCENE_PATH).get("text") or ""))
    return [n for n in dict.fromkeys([*names, *last]) if subject_key(n) != "narrator" and subject_key(n) not in players and not (known.get(subject_key(n)) or {}).get("look")]


def speakers(narration, st, players=None):
    """Pictures of everyone who speaks in this scene. Whoever plays along has one picture, whatever they are called."""
    items = {}
    players = cast(st) if players is None else players
    for tag, _ in scene_tags.parse_segments(narration or ""):
        parts = tag.split("|")
        p = players.get(subject_key(parts[0]))
        name = p["name"] if p else parts[0].strip()
        key = subject_key(name)
        if parts[0].strip().lower() not in NARRATOR_TAGS and key not in items:
            items[key] = portrait_item(name, [name, *parts[1:]], p)
    return list(items.values())


# --------------------------------------------------------------------------
# Parts of the page
# --------------------------------------------------------------------------
def status_card(v, others=()):
    badges = []
    if v["hp"] is not None:
        low = _num(v["hp"]) <= max(3, _num(v["max_hp"]) // 3) if not v["red"] else _num(v["hp"]) <= _num(v["max_hp"]) / 2
        badges.append(badge(f"HP {v['hp']}/{v['max_hp']}", "error" if low else "primary"))
    armor = v["armor"]
    if isinstance(armor, dict):
        sp = lambda loc: _num((armor.get(loc) or {}).get("sp", 0)) if isinstance(armor.get(loc), dict) else 0
        badges.append(badge(f"SP {sp('head'):g}/{sp('body'):g}"))
    if v["luck"] is not None:
        badges.append(badge(t("badge_luck", v=fmt(v["luck"])), "primary"))
    if v["humanity"] is not None and not v["lite"]:
        badges.append(badge(t("badge_humanity", v=v["humanity"]), "error" if _num(v["humanity"]) < 20 else "secondary"))
    if v["essence"] is not None:
        badges.append(badge(t("badge_essence", v=fmt(v["essence"]))))
    me = v["state"].get("player") or {}
    if v["lite"] and flesh.humanity(me) < flesh.most(me):
        badges.append(badge(t("badge_humanity", v=flesh.humanity(me)), "error" if flesh.cold(me) else "secondary"))
    if v["lite"] and jail.of(me):
        badges.append(badge(t("badge_jail", n=jail.of(me)["left"]), "error"))
    elif v["lite"] and law.stars(me):
        badges.append(badge(t("badge_wanted", v="★" * law.stars(me)), "error"))
    if v["credits"] is not None:
        badges.append(badge(world.money(v["credits"])))
    if v["ip"] is not None:
        badges.append(badge(f"IP {v['ip']}", "primary"))
    if v["xp"] is not None:
        badges.append(badge(f"XP {v['xp']}", "primary"))
    if v["edge"] is not None:
        badges.append(badge(f"Edge {v['edge']}/{v['max_edge']}" if v["max_edge"] is not None else f"Edge {v['edge']}", "primary"))
    if v["lite"]:
        import engine
        armor = engine.armor_value(v["state"].get("player") or {})
    if not isinstance(armor, dict) and armor and _num(armor) > 0:
        badges.append(badge(t("badge_armor", v=armor)))
    for k, val in v["extras"].items():
        if k.lower() in BADGE_EXTRAS:
            badges.append(badge(f"{k.capitalize()} {fmt(val)}"))
    sky = weather.now(v["state"])[0]
    if sky in weather.MARKS:  # red as long as something that minds the water lies open in it
        badges.append(badge(f"{weather.MARKS[sky]} {t('weather_' + sky)}", "error" if weather.exposed(v["state"]) else "secondary"))
    if v["paused"]:
        badges.append(badge(t("badge_paused"), "error"))
    who = v["name"] + (f" „{v['handle']}“" if v["handle"] and v["handle"] != v["name"] else "")
    role = v["archetype"] + (f" {v['role_rank']}" if v["role_rank"] else "") if v["archetype"] else None
    line = " • ".join(str(x) for x in (
        f"{who} ({role})" if role else who,
        v["location"], v["time"] or (t("tick", n=v["tick"]) if v["tick"] is not None else None),
    ) if x)
    return {"type": "card", "children": [{"type": "row", "children": badges}, text(line, "caption", color="secondary")] + (
        [text(t("conditions", list=clip(fmt(v["conditions"]), 200)), "caption", color="error")] if v["conditions"] else []) + (
        [text("🩸 " + t("injured", list=", ".join(map(flesh.label, flesh.injuries(me)))), "caption", color="error")] if v["lite"] and flesh.injuries(me) else []) + (
        [text(t("party_with", list=", ".join(f"{p['name']} (HP {p.get('hp')}/{p.get('max_hp')}{', 📍 ' + p['where'] if p.get('where') else ''})" for _, p in others)), "caption")] if others else [])}

def vn_blocks(narration, urls=None, narrator=None):
    """Visual-novel view of a tagged scene: narrator text plain, every spoken line as a quote with the speaker's name,
    before the first one their portrait. narrator = what stands before the narrator's text."""
    narrator = t("narrator") + ": " if narrator is None else narrator
    out, urls = [], dict(urls or {})
    for tag, body in scene_tags.parse_segments(narration):
        parts = tag.split("|")
        name = parts[0].strip()
        if name.lower() in NARRATOR_TAGS:
            # who speaks stays visible (it is read by the narrator's voice); control parts never are
            out.append(text(narrator + body, "body"))
            continue
        face = urls.pop("char:" + subject_key(name), None)  # once per scene: the GM types every address again
        if face:
            out.append({"type": "avatar", "name": name, "imageUrl": face, "size": 64})
        out.append({"type": "quote", "text": body, "source": name})
    return out


def author(scene, st):
    """Whose turn this scene was -> the name, None = of the one who is looking."""
    by = str(scene.get("by") or rpgpaths.HOST)
    return None if by == rpgpaths.seat() else str((rpgpaths.player_at(st, by) or {}).get("name") or t("party_someone"))


def stage_lines(scene, urls, done=True, other=None):
    """The scene as a play: one thing after the other. What the player said, the dice, then every paragraph and every spoken line.
    part, at = which part of the voices' recording it belongs to, and where in it (0-1). other = it was not the viewer who spoke."""
    said, cards = scene.get("said"), roll_cards(scene.get("rolls")) + [alert(e, t("bg_event"), "warning") for e in scene.get("events") or []] + [
        a for a in scene.get("alerts") or [] if isinstance(a, dict)]
    own = scene_tags.own_words(scene)  # voiced as the first part
    words = said["words"] if isinstance(said, dict) and said.get("words") else own
    out = [({"who": other, "face": urls.get("char:" + subject_key(other))} if other else {"me": True}) | {"text": words} | ({"part": 0, "at": 0} if own else {})] if words else []
    out += [{"ui": cards}] if cards else []
    segments = scene_tags.parse_segments(scene.get("text") or "")
    for n, (tag, body) in enumerate(segments, 1 if own else 0):
        name, at = tag.split("|")[0].strip(), 0
        who = {} if name.lower() in NARRATOR_TAGS else {"who": name, "face": urls.get("char:" + subject_key(name))}
        pieces = [x.strip() for x in body.split("\n") if x.strip()]
        for x in pieces:
            out.append({"text": x, "part": n, "at": round(at / max(1, len(body)), 3)} | who)
            at += len(x)
    end = fallen(scene.get("rolls"))
    return out + ([{"ui": end}] if end else []) if done else out[:-1]


def fallen(rolls):
    """Below the story: the player is down. The game master may forget to tell it, the player must know."""
    fell = next((r for r in (rolls if isinstance(rolls, list) else []) if isinstance(r, dict) and "fell" in r and not r.get("who")), None)
    if fell and fell.get("helped"):
        return [alert(t("fell_other"), t("fell_title_other"), "error")]
    return [alert(t("fell_text"), t("fell_fight" if fell["fell"] else "fell_title"), "error")] if fell else []


def mark(p):
    """A chance, roughly: the player should weigh things up, not calculate."""
    return "🟢" if p >= 0.8 else "🟡" if p >= 0.35 else "🔴"


def chance_mark(v, check, label=""):
    import engine
    sid, p = engine.chance(v["state"]["player"], check[0], engine.blow_dv(v["state"], check[0], check[1], label))
    return f" · {mark(p)} {t('stat_' + sid) if sid in engine.STATS else engine.skill_label(sid)}"


def story_buttons(v, actions):
    out = []
    for a in actions or []:
        label = str(a.get("label") or a.get("event") or "?") if isinstance(a, dict) else str(a)
        try:
            hint = chance_mark(v, a["check"], label) if isinstance(a, dict) and a.get("check") else ""
        except Exception:  # an odd save costs the hint, never the button
            hint = ""
        out.append(button(label + hint, "tonal", cmd=["act", "--pick", label]))  # all alike: none of them is chosen already
    return out


def fight_buttons(v):
    """The fight as the script runs it: who stands how well, and the moves that always work."""
    import engine
    st, p = v["state"], v["state"]["player"]
    up = engine.foes(st)
    if not up:
        return []
    bar = lambda x: "▰" * max(1, round(6 * x["hp"] / x["max_hp"])) + "▱" * (6 - max(1, round(6 * x["hp"] / x["max_hp"])))  # noqa: E731
    out = [{"type": "card", "children": [text(t("fight_title"), "title")] + [
        text(f"{bar(x)}  {x['name']} · {t('level_' + x['level'])}") for x in up]}]
    for n, x in enumerate(up[:3]):
        chance = engine.chance(p, "attack", engine.foe_stats(x)["dv"], engine.attack_mod(st, p, x))[1]
        out.append(button(f"{t('fight_attack', foe=x['name'])} · {mark(chance)}", "filled" if n == 0 else "tonal", cmd=["act", "--fight", "attack", x["name"]]))
    way, plus = engine.way_out(p)
    flee = mark(engine.chance(p, way, engine.flee_dv(st), plus)[1])
    return out + [{"type": "row", "children": [button(t("fight_cover"), cmd=["act", "--fight", "cover"]),
                                               button(f"{t('fight_flee')} · {flee}", cmd=["act", "--fight", "flee"])]}]


def is_attack(v, a):
    import engine
    return isinstance(a, dict) and bool(a.get("check")) and a["check"][0] in ("attack", engine.weapon_at_hand(v["state"]["player"])[1])


WHY = {"left without paying": "why_unpaid", "has paid": "why_paid"}  # the reasons of the script itself, stored in English for the game master


def why(reason):
    return t(WHY[reason]) if reason in WHY else str(reason)


def between(p, name):
    """'annoyed · you owe 30 Cr (bar tab)' for the list of people."""
    import engine
    _, tie = engine.ties.find(p, name)
    mood, out = (tie or {}).get("mood"), []
    if isinstance(mood, int) and mood:
        out.append(t(f"mood_{max(-3, min(3, mood))}") + (f" ({why(tie['why'])})" if tie.get("why") else ""))
    for d in engine.ties.debts(tie):
        out.append(t("debt", v=world.money(d["amount"]) if d.get("amount") else "?") + (f" ({d['what']})" if d.get("what") else ""))
    return " · ".join(out)


def to_oneself(action, player):
    """"Discuss the route with Ahmed" is an option for everybody but Ahmed. "Look at Ahmed's datapad" is one for Ahmed too."""
    names = {n for n in (player.get("name"), player.get("handle"), str(player.get("name") or "").split(" ")[0]) if n and len(str(n)) > 1}
    label = str(action.get("label") if isinstance(action, dict) else action)
    return any(re.search(rf"(?<!\w){re.escape(str(n))}(?!['’]?\w)", label, re.I) for n in names)


def choice_row(v, actions):
    """What the player can press below the story: the fight, the options of the scene, luck, the shop."""
    import engine
    if v["lite"] and v["hp"] is not None and _num(v["hp"]) <= 0 and engine.foes(v["state"]) and _others_fight_on():
        return fight_buttons(v)[:1] + [text(t("down_wait"), "body")]
    if v["lite"] and v["hp"] is not None and _num(v["hp"]) <= 0:  # nothing else is possible
        return [button(t("wake_up"), "filled", cmd=["act", t("wake_up")])]
    fight = fight_buttons(v)
    actions = [a for a in actions if not (fight and is_attack(v, a))]
    locked = jail_buttons(v)
    if locked and _sits():
        return locked[:1] + [text(t("jail_waits"), "body")]
    if locked:  # somebody else in the cell is watched for other things
        actions = [a | {"check": engine.cell_test(v["state"]["player"], None, a["check"])} if isinstance(a, dict) and a.get("check") else a for a in actions]
    police = locked or patrol_buttons(v) or witness_buttons(v)
    risky = fight or police or any(isinstance(a, dict) and a.get("check") for a in actions)
    luck = v["luck"] if isinstance(v["luck"], dict) else {}
    extra = [button(f"🍀 {t('luck_on' if engine.lucky(v['state']['player']) else 'luck_off')} ({luck.get('cur')}/{luck.get('max')})",
                    "tonal" if luck.get("on") else "outlined", cmd=["luck"])] if risky and _num(luck.get("cur")) > 0 else []
    extra = (ability_buttons(v) if v["lite"] else []) + extra
    extra += [button(f"🛒 {s['name']}", tab="shop") for s in engine.shops_here(v["state"])]
    talk = engine.partner(v["state"]) if not fight else None
    if talk:
        extra.append(button(t("talk_end"), cmd=["act", t("talk_end_action", name=talk["name"])]))
    for x in engine.present(v["state"]) if not fight else []:
        name, tie = engine.ties.find(v["state"]["player"], x["name"])
        if engine.ties.money(tie):
            extra.append(button(t("debt_pay", name=name, v=world.money(engine.ties.money(tie))), cmd=["settle", name], enabled=_num(v["credits"]) >= engine.ties.money(tie)))
    for _, x in rpgpaths.others(v["state"]) if v["lite"] else []:
        if jail.of(x):
            extra.append(button(t("jail_bail", name=x.get("name"), v=world.money(jail.bail(x))), cmd=["bail", str(x.get("name"))], enabled=_num(v["credits"]) >= jail.bail(x)))
    freed = v["state"]["player"].get("freed") if v["lite"] else None
    return (([alert(t("cell_served" if freed == "served" else "cell_bail"), None, "success")] if freed else []) + fight + police + story_buttons(v, actions) + ([{"type": "row", "children": extra}] if extra else [])
            + ([text(t("chance_hint"), "caption")] if risky else []))


def money_rows(v, scenes):
    """What the game master has booked in the newest scene, with a way to put it right."""
    import engine
    ids = [engine._int(s.get("id")) for s in scenes[-2:]]
    since = ids[-2] if len(ids) > 1 else 0
    rows = []
    for x in engine.payments(v["state"]):
        if not engine._int(x.get("n")) or not ids or not since < engine._int(x.get("at")) <= ids[-1]:
            continue
        n, price = engine._int(x["n"]), world.money(abs(engine._int(x["n"])))
        key = "got" if n > 0 else "paid" if x.get("done") else "again" if x.get("again") else "back"
        rows.append({"type": "row", "children": [text(t("pay_" + key, v=price, have=world.money(_num(v["credits"]))), "caption")] + (
            [] if n > 0 else [button(t("pay_undo" if x.get("done") else "pay_do"), "text", cmd=["payment", str(x["at"])],
                                     enabled=bool(x.get("done")) or _num(v["credits"]) >= -n)])})
    return rows


def _sits():
    """In a cell, and only watches the others."""
    import rounds
    return rounds.sits(rounds.saved(), rpgpaths.seat())


def jail_buttons(v):
    """The cell: how long it takes, the ways out that always exist, and sitting it out."""
    import engine
    import rounds
    st, p = v["state"], v["state"]["player"]
    j = jail.of(p)
    if not v["lite"] or not j or engine.foes(st):
        return []
    group = len(rounds.seats(rounds.saved())) > 1
    out = [{"type": "card", "children": [text(t("jail_title"), "title"), text(t("jail_text", n=j["left"]) + (" " + t("jail_edge") if jail.edge(p) else "")), text(t("jail_hint"), "caption", color="secondary")]}]
    for move in jail.MOVES:
        odds, price = mark(engine.chance(p, *engine.cell_test(p, move))[1]), jail.bribe(p) if move == "bribe" else 0
        out.append(button(" · ".join(x for x in (t("jail_" + move), world.money(price) if price else "", odds) if x), "tonal", cmd=["act", "--jail", move], enabled=_num(v["credits"]) >= price))
    return out + [button(t("jail_sit_group" if group else "jail_sit"), cmd=["jail", "sit"] if group else ["act", "--jail", "sit"])]


def patrol_buttons(v):
    """A patrol has found something and waits: the four ways that always exist, each with what it costs or how likely it is."""
    import engine
    from police import MOVES, arrests, bribe, fine, reasons, test
    st, p = v["state"], v["state"]["player"]
    if not engine.controlled(st):
        return []
    out = [{"type": "card", "children": [text(t("law_title"), "title"), text(t("law_found", list=", ".join(reasons(p))))]}]
    for n, move in enumerate(MOVES):
        if move == "hold" and arrests(p):
            out.append(button(t("law_arrest", n=jail.sentence(p)), "filled", cmd=["act", "--law", move]))
            continue
        cost = {"hold": min(fine(p), _num(v["credits"])), "bribe": bribe(p)}.get(move)
        odds = mark(engine.chance(p, *test(st, move))[1]) if MOVES[move] else None
        out.append(button(" · ".join(str(x) for x in (t("law_" + move), world.money(cost) if cost is not None else None, odds) if x), "tonal" if n else "filled",
                          cmd=["act", "--law", move], enabled=move != "bribe" or _num(v["credits"]) >= cost))
    return out


def witness_buttons(v):
    """Somebody has seen a crime and hesitates: what can be done about them, with its odds or its price."""
    import engine
    st, p = v["state"], v["state"]["player"]
    if not v["lite"] or not engine.watched(st):
        return []
    w = law.witness(p)
    mood = engine._int((engine.ties.find(p, w["name"])[1] or {}).get("mood"))
    out = [{"type": "card", "children": [text(t("eye_title"), "title"), text(t("eye_text", who=w["name"], what=law.label(w["crime"]), n=max(1, engine._int(w.get("left")))))]}]
    for move, skill in law.MOVES.items():
        extra = mark(engine.chance(p, *law.test(p, move, mood))[1]) if skill else world.money(law.hush(p))
        out.append(button(f"{t('eye_' + move, who=w['name'])} · {extra}", "tonal", cmd=["act", "--witness", move], enabled=bool(skill) or _num(v["credits"]) >= law.hush(p)))
    return out


def ability_buttons(v):
    """The active abilities that fit this moment. Those that need some more rounds say how many."""
    import engine
    from abilities import ACTIVE, fitting, label, of, waits
    st, p = v["state"], v["state"]["player"]
    ready = {x: engine.ability_left(st, x) for x in of(p) if x in ACTIVE}
    return [button(f"✴ {label(x, p)}" + ("" if ok else f" ({waits(p, x)})"), cmd=["act", "--do", x] if ACTIVE[x][3] else ["ability", x], enabled=ok,
                   hint=t(f"ability_{x}_info") + ("" if ok else " " + t("cool_now", n=waits(p, x))))
            for x, ok in ready.items() if ok or waits(p, x) and fitting(x, bool(engine.foes(st))) and not engine.controlled(st)]


def talent_line(r):
    """'✦ Riposte (Karl: −2 HP)': a talent that has just worked."""
    what = (f"{r['foe']}: −{r['hurt']} HP" + (" " + t("foe_down") if r.get("down") else "") if "hurt" in r else f"+{r['hp']} HP" if "hp" in r else
            f"+{world.money(r['money'])}" if "money" in r else t("foe_runs", foe=r["gone"]) if "gone" in r else
            t("foe_yields", foe=r["yields"]) if "yields" in r else "")
    import engine
    return f"{'✴' if r['talent'] in engine.abilities.ACTIVE else '✦'} {r.get('name') or engine.gift(r['talent'])}" + (f" ({what})" if what else "")


def _others_fight_on():
    """The player is down, but somebody of the group who is still connected stands."""
    import rounds
    return rounds.is_down(rounds.saved(), rpgpaths.seat())


def roll_cards(rolls):
    """The dice of this scene. Playing together: what happened to somebody who stood still has their name on it."""
    cards, names = [], list(dict.fromkeys(r.get("who") or "" for r in rolls or [] if isinstance(r, dict)))
    for who in names:
        found = _roll_cards([r for r in rolls if isinstance(r, dict) and (r.get("who") or "") == who])
        cards += [c | {"title": f"{who}: {c.get('title') or ''}".rstrip(": ")} for c in found] if who else found
    return cards[-MAX_ROLLS:]


def _roll_cards(rolls):
    """The dice as engine.py rolled them: what was tested, how the number came about, what came out."""
    import engine
    skill, cards = engine.skill_label, []
    for r in rolls or []:
        if "talent" in r:  # belongs to what it changed: the card before it
            line = talent_line(r)
            if cards:
                cards[-1]["message"] += " · " + line
            else:
                cards.append(alert(line))
            continue
        if "hit" in r:
            if cards:
                cards[-1]["message"] += " · " + t("roll_hit", weapon=r["hit"] or t("roll_fists"), n=r["damage"]) + (
                    f" · {r['foe']} " + t("foe_down") if r.get("down") else "")
            continue
        if "foes" in r:
            hurt = sum(n for _, n in r["foes"])
            cards.append(alert(" · ".join(f"{who}: −{n} HP" if n else f"{who}: {t('foe_misses')}" for who, n in r["foes"]),
                               t("foes_strike"), "error" if hurt else "success"))
            continue
        if "fell" in r:
            if r.get("who"):
                cards.append(alert(t("fell_other"), t("fell_title_other"), "error"))
            continue
        if "shared" in r:
            cards.append(alert(t("job_shared", v=world.money(r["shared"])) + f" · +{r['xp']} XP", t("job_done"), "success"))
            continue
        if "woke" in r:
            cards.append(alert(t("woke_text", h=r["woke"], v=world.money(r["lost"])) + (" " + t("woke_late") if r.get("late") else "") + (
                " " + t("woke_luck", n=r["luck"]) if r.get("luck") else ""), t("woke_title"), "warning"))
            continue
        if "injury" in r:
            cards.append(alert(t("injury_text", what=flesh.label(r["injury"]), list=", ".join(map(skill, flesh.INJURIES.get(r["injury"], ())))), t("injury_title"), "error"))
            continue
        if "wear" in r:
            cards.append(alert(t("wear_text", name=r["wear"]), t("wear_title"), "warning"))
            continue
        if "rep" in r:
            cards.append(alert(t("rep_text", n=r["now"], max=flesh.REP_MAX), t("rep_title", n=signed(r["rep"])), "success" if r["rep"] > 0 else "warning"))
            continue
        if "fine" in r:
            cards.append(alert(t("fine_bribe" if r.get("bribe") else "fine_paid", v=world.money(r["fine"])) + (" " + t("fine_gone", list=", ".join(r["gone"])) if r.get("gone") else ""), t("law_title"), "warning"))
            continue
        if "arrested" in r:
            cards.append(alert(t("arrested_text", n=r["arrested"]) + (" " + t("fine_gone", list=", ".join(r["gone"])) if r.get("gone") else ""), t("arrested_title"), "error"))
            continue
        if "cell" in r:
            kind = r["cell"]
            cards.append(alert(t("cell_out_legal" if r.get("how") in jail.LEGAL else "cell_out") if kind == "out" else t("cell_freed", name=r.get("whom")) if kind == "freed" else
                               t("cell_failed", n=r["left"]) if kind == "failed" else t("cell_" + kind), t("jail_title"), "error" if kind == "failed" else "success"))
            continue
        if "crime" in r:
            title = t("crime_title", what=law.label(r["crime"]))
            cards.append(alert(t("crime_caught", who=r["caught"]), title, "error") if "caught" in r else alert(
                t("crime_seen_by", who=r["seen"]) if r.get("seen") else t("crime_seen") if "seen" in r else t("crime_unseen"), title, "warning" if "seen" in r else "info"))
            continue
        if "quiet" in r:
            cards.append(alert(t("quiet_paid", v=world.money(r["hush"])) if r.get("hush") else t("quiet_text"), t("quiet_title", who=r["quiet"]), "success"))
            continue
        if "reported" in r:
            cards.append(alert(t("reported_run", who=r["reported"]), t("reported_title", stars="★" * r["stars"]), "error"))
            continue
        if "unlocked" in r:
            label = engine.gift(r["unlocked"])
            cards.append(alert(t("unlocked_text", what=t(f"ability_{r['unlocked']}_info")), t("unlocked_title", name=f"{r['name']} ({label})" if r.get("name") else label), "success"))
            continue
        if "found" in r:
            cards.append(alert(t("blackdoc_found", name=r["found"]), t("blackdoc_title"), "success"))
            continue
        if "won" in r:
            cards.append(alert(t("fight_loot", v=world.money(r["won"])) + (f" ({t('each')})" if r.get("each") else "") + (f" · +{r['xp']} XP" if r.get("xp") else ""), t("fight_won"), "success"))
            continue
        ok, dv = r.get("ok"), r.get("dv")
        plus = [(t("stat_" + r["stat"]), r["attr"]), (t("roll_skill"), r["level"]), (clip(r["gear"][1], 40), r["gear"][0]),
                *([(t(what), n) for what, n in r["why"]] if "why" in r else [(t("roll_hurt"), r["hurt"])]), (t("roll_mod"), r["mod"]), (t("roll_ease"), r.get("ease") or 0)]
        name = t("stat_" + r["on"]) if r["on"] == r["stat"] else skill(r["on"])
        result = t({"crit": "roll_crit", "fumble": "roll_fumble"}.get(r.get("crit"), "roll_ok" if ok else "roll_open" if ok is None else "roll_fail"))
        line = " ".join([t("roll_dice", a=r["dice"][0], b=r["dice"][1])] + ([t("roll_luck", n=r["luck"])] if "luck" in r else []) + [f"{signed(n)} {what}" for what, n in plus if n])
        cards.append(alert(f"{line} = {r['total']}" + (" · " + t("roll_dv", dv=dv) if dv is not None else ""),
                           f"🎲 {name}: {result}", "success" if ok else "info" if ok is None else "error"))
    return cards

def tab_character(v):
    who = " · ".join(str(x) for x in (v["handle"] if v["handle"] != v["name"] else None, v["role"]) if x)
    ch = [text(v["name"], "title")] + ([text(who, "caption")] if who else [])
    if v["lite"]:
        return ch + lite_character(v)
    if v["stats"]:
        ch.append({"type": "table", "headers": [t("h_stat"), t("h_value")],
                   "rows": [[k, str(x) if v["red"] else signed(x)] for k, x in v["stats"].items()]})
    ch.append(text(t("skills"), "title"))
    ch.append({"type": "list", "items": [text(f"{k}: {signed(x)}") for k, x in v["skills"].items()]
               or [text(t("no_skills"))]})
    if v["humanity"] is not None:
        ch.append(text(t("humanity_line", cur=v["humanity"], max=v["max_humanity"] or "?",
                         emp=int(_num(v["humanity"]) // 10)), "caption",
                       color="error" if _num(v["humanity"]) < 20 else "secondary"))
    extra_rows = []
    for k, val in v["extras"].items():
        if k.lower() in BADGE_EXTRAS:
            continue
        if isinstance(val, dict):
            ch.append(text(k.replace("_", " ").title(), "title"))
            ch.append({"type": "table", "headers": [t("h_stat"), t("h_value")],
                       "rows": [[kk, fmt(vv)] for kk, vv in val.items()]})
        else:
            extra_rows.append([k.replace("_", " "), fmt(val)])
    if extra_rows:
        ch.append(text(t("more_stats"), "title"))
        ch.append({"type": "table", "headers": [t("h_stat"), t("h_value")], "rows": extra_rows})
    points, label, need = (v["ip"], "IP", 20) if v["ip"] is not None else (v["xp"], "XP", 3)
    if points is not None and _num(points) >= need:
        ch.append(button(t("invest", label=label, points=points), "tonal", cmd=["act", t("invest", label=label, points=points)]))
    elif points is not None:
        ch.append(text(t("next_upgrade", label=label, points=points, need=need), "caption", color="secondary"))
    return ch

def lite_character(v):
    """Neon Ash Lite: 5 attributes with 3 skills each and the value you roll, upgrades behind them, talents."""
    import engine
    stats, p, ch, rows = v["stats"], v["state"].get("player") or {}, [], []
    xp, free = int(_num(v["xp"]) or 0), engine.points_left(p)
    if free:
        ch.append(alert(t("points_hint", most=engine.FREE_MAX), t("points_left", n=free), "success"))
    for sid, pair in engine.open_talents(p):
        ch.append({"type": "card", "children": [text(t("talent_pick", skill=engine.skill_label(sid)), "title")] + [
            x for tid in pair for x in (button(t("talent_" + tid), "tonal", cmd=["talent", tid]), text(t(f"talent_{tid}_info"), "caption"))]})
    table = engine.load_skills()
    for stat in engine.STATS:
        rows.append({"head": [t("stat_" + stat), signed(stats.get(stat, 0)), ""]})
        for sid in (s for s, info in table.items() if info["stat"] == stat):
            name, lvl, cost = engine.skill_label(sid), int(_num(v["skills"].get(sid, 0))), engine.upgrade_cost(p, sid)
            up = button("＋" if cost[1] else f"＋ {cost[0]} XP", "small", cmd=["upgrade", sid], hint=t(
                "upgrade_free" if cost[1] else "upgrade_to", skill=name, lvl=lvl + 1, cost=cost[0])) if cost and (cost[1] or xp >= cost[0]) else ""
            rows.append([f"{name} {lvl}", signed(int(_num(stats.get(stat, 0))) + lvl + engine.gear_bonus(p, sid)[0]), up])
    ch.append({"type": "table", "headers": [f"{t('h_skill')} ({t('h_level')})", t("h_roll"), ""], "rows": rows})
    ch.append(text(t("sheet_hint"), "caption", color="secondary"))
    mine = [tid for info in table.values() for tid in info["talents"] if engine.has(p, tid)]
    ch.append(text(t("talents"), "title"))
    ch += [text(f"✦ {t('talent_' + tid)}: {t(f'talent_{tid}_info')}" + (" " + t("talent_used") if tid in (p.get("used") or {}) else "")) for tid in mine]
    ch.append(text(t("talents_hint", lvl=engine.TALENT_LEVEL), "caption", color="secondary"))
    return ch + ability_page(p, xp) + [text(t("person"), "title"), text(t("humanity_now", n=flesh.humanity(p), max=flesh.most(p)), color="error" if flesh.cold(p) else None),
                                       text(t("rep_now", n=flesh.rep(p), max=flesh.REP_MAX)), text(t("person_hint"), "caption", color="secondary")] + law_page(p)


def law_page(p):
    """What is forbidden in this world, and what the police know."""
    kinds = [f"{law.label(k)} {'★' * law.weight(k)}" for k in law.LAWS if law.weight(k)]
    n = law.stars(p)
    return [text(t("law_page"), "title"), text(t("wanted_now", stars="★" * n, list=", ".join(law.wanted_for(p)), v=world.money(law.FINE * n) if n < jail.ALWAYS_FROM else t("wanted_cell")) if n else t("wanted_not"), color="error" if n else None),
            text(t("law_list", list=", ".join(kinds)), "caption"), text(t("law_hint", v=world.money(law.FINE)), "caption", color="secondary")]


def ability_page(p, xp):
    """Abilities: what is there, and what could be learned."""
    from abilities import ACTIVE, DAY, DEEDS, SKILL_NEEDED, cost, every, label, next_deed, of, open_to, own, skill_of, waits
    import engine
    rest = lambda x: "" if x not in ACTIVE else f" ({t('per_day') if ACTIVE[x][1] == DAY else t('cool_every', n=ACTIVE[x][1])})"  # noqa: E731
    line = lambda x: f"{'✴' if x in ACTIVE else '✦'} {label(x)}: {t(f'ability_{x}_info')}" + rest(x)  # noqa: E731
    ch = [text(t("abilities"), "title")]
    for x in of(p):
        ch.append(text(line(x) + (" " + t("talent_used") if x in (p.get("used") or {}) else " " + t("cool_now", n=waits(p, x)) if waits(p, x) else "")))
        if own(p, x):
            ch.append(text(": ".join(filter(None, (label(x, p), own(p, x).get("look")))), "caption", color="secondary"))
    ch.append(text(t("abilities_hint", lvl=SKILL_NEEDED, n=DEEDS), "caption", color="secondary"))
    under_way = [(engine.skill_label(sid), x) for sid in engine.load_skills() for x in [next_deed(p, sid)] if x and x[1]]
    if under_way:
        ch.append(text(t("deeds_now", list=", ".join(f"{name} {done}/{need}" for name, (_, done, need) in under_way)), "caption"))
    price = cost(p)
    for x in open_to(p):
        ch.append({"type": "card", "children": [text(f"{line(x)} [{engine.skill_label(skill_of(x))}]"),
                                                button(f"{t('learn')} · " + (f"{price} XP" if price else t("for_free")), "small", cmd=["learn", x], enabled=xp >= price, hint=f"{t('learn')}: {label(x)}")]})
    later = [x for x in every() if x not in of(p) and x not in open_to(p)]
    return ch + ([text(t("abilities_later", lvl=SKILL_NEEDED, list=", ".join(f"{label(x)} ({engine.skill_label(skill_of(x))})" for x in later)), "caption", color="secondary")] if later else [])


def news(v):
    """Tabs where something waits for the player."""
    import engine
    p = v["state"].get("player") or {}
    return ["character"] if v["lite"] and (engine.points_left(p) or engine.open_talents(p) or engine.abilities.open_to(p) and not engine.abilities.of(p)) else []


def dice(spec):
    """'2d6+1' -> '2W6+1' in a language that says so."""
    return str(spec).replace("d", t("die"))


def item_effect(it):
    """What the rules do with a thing: damage, armor, healing, bonus."""
    import engine
    bonus = it.get("bonus") if isinstance(it.get("bonus"), dict) else {}
    if it.get("wear"):
        it = it | {"armor": f"{it.get('armor')} (−{it['wear']})"}
    out = [t(key, v=dice(it[field])) for field, key in (("damage", "fx_damage"), ("armor", "badge_armor"), ("heal", "fx_heal")) if it.get(field)]
    return " • ".join(out + [f"{engine.skill_label(k)} {signed(n)}" for k, n in bonus.items() if _num(n)] + ([t("fx_military")] if it.get("military") else []))


def item_info(item):
    """-> (name, line for the player, what the engine can do with it: use | equip | other)."""
    if isinstance(item, dict):
        name = item.get("name", t("item"))
        itype = item.get("type", "gear")
        effect = " • ".join(x for x in (item_effect(item), fmt(item.get("effect") or item.get("desc") or "")) if x)
        price = item.get("value", item.get("price"))
        details = " • ".join(str(x) for x in (effect, world.money(price) if price is not None else None) if x)
        qty = f"{item['qty']}x " if item.get("qty") else ""
        desc = f"{qty}{name}" + (f" ({details})" if details else "")
        slot = item.get("slot")
    else:
        name, desc = str(item).split(" (")[0], str(item)
        itype, slot = ("consumable" if "stim" in str(item).lower() else "gear"), None
    return name, desc, "use" if itype == "consumable" else "equip" if slot or itype in ("weapon", "armor", "implant", "addon") else "other"

BAG = ("weapon", "wear", "use", "implant", "other")  # the filters of the bag
MARKS = {"weapon": "⚔️", "head": "🪖", "armor": "🦺", "hands": "🧤", "legs": "👖", "feet": "🥾", "implant": "🦾", "addon": "🔌", "use": "💊", "other": "📦"}


def needs_doctor(v):
    where = ripperdoc.known(v["state"])
    return t("needs_doctor", who=ripperdoc.word()) + (" " + t("needs_doctor_at", list=", ".join(where)) if where else "")


def build_in_button(v, it, doctor, full):
    """What the button for an implant needs to say -> parts of the node."""
    import engine
    if not doctor:
        return {"enabled": False, "hint": needs_doctor(v)}
    p = v["state"]["player"]
    if full >= engine.implants_max(p):
        return {"enabled": False, "hint": t("build_in_full", n=engine.implants_max(p))}
    if flesh.humanity(p) < flesh.BRINK and not doctor.get("black"):
        return {"enabled": False, "hint": t("build_in_cold")}
    price, n = ripperdoc.fee(it, doctor), flesh.loss_dice(it)
    return {"ask": t("build_in_ask", name=it["name"], v=world.money(price)) + " " + t("build_in_loss", dice=dice(f"{n}d6") + ("/2" if engine.has(p, "coolhead") else ""), n=flesh.humanity(p)),
            "enabled": _num(v["credits"]) >= price}


def services(v, s):
    """What else is done here for money: treating injuries, therapy, mending armor."""
    import engine
    p, money, ch = v["state"]["player"], _num(v["credits"]), []
    offer = lambda key, price, **kw: ch.append(button(f"{t(key, **kw)} · {world.money(price)}", "tonal", cmd=[key], enabled=money >= price))  # noqa: E731
    if s is engine.healer_here(v["state"]):
        if flesh.injuries(p):
            offer("treat", flesh.TREAT_COST * len(flesh.injuries(p)), list=", ".join(map(flesh.label, flesh.injuries(p))))
        if flesh.humanity(p) < flesh.most(p):
            offer("therapy", flesh.THERAPY_COST, dice=dice(f"{flesh.THERAPY}d6"), n=flesh.humanity(p), max=flesh.most(p))
    worn = sum(int(_num(x.get("wear"))) for x in p.get("inventory") or [] if isinstance(x, dict))
    if worn and "armor" in (s.get("kinds") or []):
        offer("repair", flesh.REPAIR_COST * worn, n=worn)
    return ch


def tab_doctor(v, doctor):
    """The table of a ripperdoc, on the shop page: what the player carries can be built in, what is inside can come out."""
    import engine
    p, ch = v["state"]["player"], []
    inside = [c for c in ripperdoc.built_in(p) if c.get("bonus")]
    for it in ripperdoc.loose(p):
        fee = ripperdoc.fee(it, doctor)
        ch.append(button(f"{t('build_in')}: {it['name']} · {world.money(fee) if fee else t('for_free')}", "tonal", cmd=["equip", it["name"]]) | build_in_button(v, it, doctor, len(inside)))
    for c in inside:
        ch.append(button(f"{t('cut_out')}: {c['name']} · {world.money(ripperdoc.FEE_MIN)}", cmd=["unequip", c["name"]], enabled=_num(v["credits"]) >= ripperdoc.FEE_MIN)
                  | {"ask": t("cut_out_ask", name=c["name"], v=world.money(ripperdoc.FEE_MIN))})
    return [text(t("doctor_title"), "title"), text(t("doctor_hint", n=len(inside), max=engine.implants_max(p)), "caption")] + ch


def gear_node(v):
    """The body with its slots, and the bag below it: the page lets the player drag things from one to the other, every move has a button as well."""
    import engine
    eq, p = v["equipped"], v["state"]["player"]
    things = [x if isinstance(x, dict) else {"name": str(x), "type": "gear"} for x in v["inventory"]]
    slots, on = [], {}
    for s in ("head", "armor", "weapon", "hands", "legs", "feet"):
        name = str(eq.get(s) or "")
        it = next((x for x in things if str(x.get("name")) == name), {}) if name else {}
        slots.append({"id": s, "label": t("gear_" + s), "mark": MARKS[s], "name": name, "note": item_effect(it) if it else ""} | (
            {"off": button(f"{t('take_off')}: {name}", cmd=["unequip", name])} if name else {}))
        if name:
            on[name] = s
    full, doctor = sum(bool(c.get("bonus")) for c in v["cyberware"] if isinstance(c, dict)), engine.doctor_here(v["state"])
    items = []
    for it in things[::-1]:  # newest first
        name, slot = str(it.get("name") or t("item")), world.slot_of(it)
        kind = item_info(it)[2]
        group = slot if slot in ("weapon", "implant") else "implant" if slot == "addon" else "wear" if slot else "use" if kind == "use" else "other"
        price, qty = it.get("value", it.get("price")), int(_num(it.get("qty"), 1))
        row = {"name": name, "qty": qty, "group": group, "slot": slot or "", "mark": MARKS.get(slot or group, MARKS["other"]), "on": name in on,
               "note": " • ".join(str(x) for x in (item_effect(it), fmt(it.get("effect") or it.get("desc") or ""), world.money(price) if price is not None else None) if x)}
        if group == "use":
            row["do"] = button(f"{t('use')}: {name}", cmd=["act", "--use", name]) | {"short": t("use")}
        elif slot and name not in on:
            row["do"] = button(f"{t('equip')}: {name}", cmd=["equip", name]) | {"short": t({"implant": "build_in", "addon": "plug_in"}.get(slot, "equip"))}
            if slot == "implant":
                row["do"] |= build_in_button(v, it, doctor, full)
                if not doctor:
                    row["note"] += (" • " if row["note"] else "") + needs_doctor(v)
            elif slot == "addon" and not ripperdoc.socket(p):
                row["do"] |= {"enabled": False, "hint": t("plug_in_none")}
                row["note"] += (" • " if row["note"] else "") + t("plug_in_none")
        if it.get("wet"):
            row["wet"] = t("wet_note")
        if it.get("packed"):
            row |= {"packed": t("packed"), "pack": button(f"{t('unpack')}: {name}", cmd=["unpack", name]) | {"short": t("unpack")}}
        elif weather.sensitive(it) and name not in on:
            row["pack"] = button(f"{t('pack')}: {name}", cmd=["pack", name]) | {"short": t("pack")}
        items.append(row)
    return {"type": "gear", "slots": slots, "bag": items, "armor": t("gear_total", v=_num(p.get("armor"))), "set": t("gear_set", n=engine.FULL_SET),
            "filters": [{"id": g, "label": t("bag_" + g)} for g in ("all", *BAG)], "none": t("bag_none"), "empty": t("backpack_empty"), "hint": t("gear_hint")}


def tab_inventory(v):
    return ([gear_node(v)] if v["lite"] else plain_inventory(v)) + built_in(v)


def plain_inventory(v):
    """Saves of older rule sets with slots of their own."""
    eq = v["equipped"]
    slots = list(dict.fromkeys((DEFAULT_SLOTS if "body" in eq or not eq else []) + list(eq)))
    items = [item_info(it) for it in v["inventory"]]
    ch = [text(t("equipped_slots"), "title"),
          bullets(f"{slot_label(s)}: {fmt(eq[s]) if eq.get(s) else t('empty_slot')}" for s in slots),
          text(t("backpack"), "title"),
          bullets(line for _, line, _ in items) if items else text(t("backpack_empty"), "caption")]
    worn = {str(x.get("name")) if isinstance(x, dict) else str(x) for x in eq.values() if x}
    use, wear = ([(f"{label}: {n}", n) for n in dict.fromkeys(str(n) for n, _, k in items[::-1] if k == kind)
                  if n not in worn] for kind, label in (("use", t("use")), ("equip", t("equip"))))  # newest first
    return ch + each_button(use, "act", "--use") + each_button(wear, "equip")


def built_in(v):
    """What else the player has: implants, programs, vehicles."""
    ch = []
    if v["essence"] is not None:
        ess = t("essence_paren", v=fmt(v["essence"]) + (f" / {fmt(v['max_essence'])}" if v["max_essence"] else ""))
    elif v["humanity"] is not None:
        ess = t("humanity_paren", v=v["humanity"])
    else:
        ess = ""
    cyber = []
    for c in v["cyberware"]:
        if isinstance(c, dict) and ("essence_cost" in c or "humanity_cost" in c):
            cost = t("essence_cost", v=c["essence_cost"]) if "essence_cost" in c else t("humanity_cost", v=c.get("humanity_cost", 0))
            cyber.append(text(f"{c.get('name')} ({cost} | {c.get('effect', '')})"))
        elif isinstance(c, dict):
            plug = c["addon"] if isinstance(c.get("addon"), dict) else None
            cyber.append(text(" – ".join(x for x in (str(c.get("name")), item_effect(c), fmt(c.get("effect") or "")) if x) + (f" + 🔌 {plug.get('name')} ({item_effect(plug)})" if plug else "")))
        else:
            cyber.append(text(str(c)))
    if cyber or ess:
        ch += [text(world.implant_word() + ess, "title"), {"type": "list", "items": cyber or [text(t("no_cyberware"))]}]
        ch += [button(f"{t('unplug')}: {x['name']}", cmd=["unequip", x["name"]]) for x in ripperdoc.addons(v["state"].get("player") or {})]
    if isinstance(v["armor"], dict):
        rows = [[slot_label(loc), a.get("name", "?"), f"{a.get('sp', 0)}/{a.get('max_sp', a.get('sp', 0))}"]
                for loc, a in v["armor"].items() if isinstance(a, dict)]
        if rows:
            ch.append(text(t("armor_title"), "title"))
            ch.append({"type": "table", "headers": [t("h_location"), t("h_armor"), "SP"], "rows": rows})
    if v["programs"]:
        ch.append(text(t("programs"), "title"))
        ch.append({"type": "list", "items": [text(fmt(x)) for x in v["programs"]]})
    if v["vehicles"]:
        ch.append(text(t("vehicles", list=fmt(v["vehicles"])), "caption"))
    return ch

def tab_shop(v):
    """Buying and selling without a word of the model: the goods of this world, dealt out by chance."""
    import engine
    st, p, ch = v["state"], v["state"].get("player") or {}, []
    for s in engine.shops_here(st):
        ch += [text(s["name"], "headline"), text(t("shop_purse", v=world.money(_num(v["credits"]))), "caption")]
        shown = None
        for r in s.get("stock") or []:
            it = r["item"]
            kind = "military" if it.get("military") else world._kind(it)
            if kind != shown:
                shown = kind
                ch.append(text(t("shelf_" + kind), "title"))
            ch.append({"type": "card", "children": [
                text(it["name"] + (f" ({r['qty']}x)" if r["qty"] > 1 else ""), bold=True),
                text(" • ".join(x for x in (item_effect(it), str(it.get("effect") or "")) if x), "caption"),
                button(t("shop_buy", v=world.money(engine.buy_price(p, r))), "tonal", cmd=["buy", it["name"], s["name"]],
                       enabled=_num(v["credits"]) >= engine.buy_price(p, r))]})
        ch += services(v, s)
        if s is engine.doctor_here(st):
            ch += tab_doctor(v, s)
        if not s.get("stock"):
            ch.append(text(t("shop_empty")))
        elif not s.get("haggled"):
            ch.append(button(f"{t('shop_haggle')} · {mark(engine.chance(p | {'luck': {}}, 'Persuasion', engine.DV_NORMAL)[1])}", cmd=["haggle", s["name"]]))
        else:
            ch.append(text(t("haggled_" + s["haggled"]), "caption"))
        mine = [it for it in p.get("inventory") or [] if isinstance(it, dict) and engine.sell_price(it, p) and not engine.in_use(p, it)]
        if mine:
            ch += [text(t("shop_sell_title"), "title"), {"type": "row", "children": [
                button(t("shop_sell", name=it["name"], v=world.money(engine.sell_price(it, p))), cmd=["sell", it["name"], s["name"]]) for it in mine]}]
    return ch


CLOSED = {"completed": "✅", "done": "✅", "erledigt": "✅", "failed": "❌"}

def tab_quests(v):
    title = lambda q: str(q.get("title") or q.get("name") or t("quest"))  # noqa: E731
    mark = lambda q: CLOSED.get(str(q.get("status", "")).lower())  # noqa: E731
    pay = lambda q: " · " + t("job_pay", v=world.money(q["pay"])) if q.get("pay") else ""  # noqa: E731
    ch = [alert((q.get("notes") or q.get("desc") or q.get("target") or "") + pay(q), title(q))
          for q in v["quests"] if not mark(q)] or [text(t("no_quests"))]
    for job in v["jobs"]:
        job = job if isinstance(job, dict) else {"title": job}
        name = str(job.get("title", t("quest")))
        ch.append({"type": "card", "children": [text(name, bold=True), text(job.get("notes", ""), "caption"),
                                                button(t("accept"), "tonal", cmd=["act", f'{t("accept")}: {name}'])]})
    closed = [q for q in v["quests"] if mark(q)]
    if closed:
        ch.append(text(" · ".join(f"{mark(q)} {title(q)}" for q in closed[::-1]), "caption"))
    if v["contacts"]:
        import engine
        far = {x["name"] for x in engine.reachable(v["state"])}
        ch += [text(t("contacts"), "title")] + [{"type": "contact", "name": str(k), "note": "\n".join(filter(None, (fmt(x), between(v["state"]["player"], k)))), "call": t("call") if k in far else None}
                                                for k, x in v["contacts"].items()]
    factions = " · ".join(f"{k.replace('_', ' ')} {signed(x)}" for k, x in v["factions"].items() if _num(x, 1))
    info = [t("danger", v=v["danger"] if "/" in str(v["danger"]) else f"{v['danger']}/5") if v["danger"] is not None else None,
            t("factions", v=factions) if factions else None]
    return ch + [text(x, "caption", color="secondary") for x in info if x]

def tab_map(v):
    """Only to look at: what is known and where the player is. Going somewhere is part of the story, dangers included."""
    st = v["state"]
    ch = [text(fmt(v["location_notes"]))] if v["location_notes"] else []
    if not mapview.has_map(st):  # worlds without a map: the sectors found so far
        ch.append(bullets([("📍 " if s == v["location"] else "") + str(s) for s in v["sectors"]] or [f"📍 {v['location']}"]))
    else:
        ch.append({"type": "image", "url": f"/map.svg?v={mapview.version(st)}", "alt": t("tab_map")})
    return ch + [text(t("map_hint"), "caption")]


# --------------------------------------------------------------------------
# Scenes
# --------------------------------------------------------------------------
def keep_history(scene, last, new):
    """Adds the scene to the chat. "fix" = the last one once more with a better text: it takes its place."""
    import turn
    keys = ("id", "after", "text", "rolls", "alerts", "events", "place", "arrived", "said", "by", "seats")
    entry, first = {k: scene[k] for k in keys if k in scene}, not os.path.exists(rpgpaths.HISTORY_PATH) and last.get("text")
    if not new and last.get("text") and turn.corrected(last["text"], scene["text"]):
        entry["fix"] = True
    with open(rpgpaths.HISTORY_PATH, "a", encoding="utf-8") as f:
        for e in ([{k: last[k] for k in keys if k in last}] if first else []) + [entry]:  # a game from before the history: its last scene too
            f.write(json.dumps(e, ensure_ascii=False) + "\n")

def history(most=40):
    """The newest scenes, oldest first. Saves from before the history have only the last one."""
    out = []
    try:
        with open(rpgpaths.HISTORY_PATH, encoding="utf-8", errors="replace") as f:
            lines = f.read().split("\n")[-most * 2 - 1:]  # not splitlines(): odd line breaks inside of a text are no end of a scene
    except OSError:
        lines = []
    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:  # a line cut off by a crash costs this scene, not the chat
            continue
        if isinstance(entry, dict) and entry.get("text"):
            if entry.get("fix") and out:
                out.pop()
            out.append(entry)
    last = rpgpaths.load_dict(rpgpaths.LATEST_SCENE_PATH)
    if last.get("text") and (not out or out[-1].get("id") != last.get("id")):
        out.append(last)
    return out[-most:]

def scenes_of(state, most=40):
    """The newest scenes this player was in. While all are together that is every scene."""
    seat = (state or {}).get("seat") or rpgpaths.HOST
    return [s for s in history(most * 3) if not isinstance(s.get("seats"), list) or seat in s["seats"]][-most:] if (state or {}).get("spots") else history(most)


def last_scene(state):
    return (scenes_of(state, 1) or [{}])[-1] if (state or {}).get("spots") else rpgpaths.load_dict(rpgpaths.LATEST_SCENE_PATH)


def write_latest_scene(narration, v, actions=(), did=(), alerts=()):
    """-> the saved scene. "arrived" = the player has come to another place of the map: only then it has a picture."""
    tagged = scene_tags.normalize_scene(narration)
    if not tagged:
        return None
    turn, last = rpgpaths.load_dict(rpgpaths.OPEN_TURN_PATH), rpgpaths.load_dict(rpgpaths.LATEST_SCENE_PATH)
    place = place_key(v["state"])
    scene = {
        "place": place, "arrived": bool(place) and (place != last_scene(v["state"]).get("place") or not turn and bool(last.get("arrived"))),
        "id": f"{int(time.time() * 1000)}",
        "created": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "tick": v["tick"], "location": v["location"],
        "speakers": scene_tags.speakers(tagged), "text": tagged,
        "actions": list(actions),
        "did": list(did),  # what its DO line changed: a repeated turn.py must not do it twice
        "after": str((turn.get("action") if turn else last.get("after")) or ""),  # what led to it (no turn = a correction)
        # what was rolled for it: shown above the text, not part of the text and so never voiced
        "rolls": (turn.get("rolls") if turn else (last.get("rolls") or []) + (last.get("late_rolls") or [])) or [],
        "alerts": list(alerts), "events": [fmt(e) for e in v["pending_events"][-MAX_EVENTS:]],
    }
    said = turn.get("said") if turn else last.get("said")
    if isinstance(said, dict):
        scene["said"] = said
    if v["state"].get("spots"):  # they are at different places: who was there
        scene["seats"] = [rpgpaths.seat(), *(s for s, _ in rpgpaths.beside(v["state"]))]
    if rpgpaths.seat():
        scene["by"] = rpgpaths.seat()  # whose turn it was: a guest's
    os.makedirs(rpgpaths.SAVE_DIR, exist_ok=True)
    rpgpaths.save_json(rpgpaths.LATEST_SCENE_PATH, scene)
    try:
        keep_history(scene, last, bool(turn))
    except (OSError, ValueError, TypeError) as e:  # only for looking back: never worth a turn
        print(f"history not written: {e}", file=sys.stderr)
    try:
        os.remove(rpgpaths.OPEN_TURN_PATH)  # the player's action has its scene
    except OSError:
        pass
    return scene

def parse_alert(spec):
    parts = [p.strip() for p in spec.split("|")]
    if len(parts) == 1:
        return alert(parts[0])
    sev = parts[2] if len(parts) > 2 and parts[2] in ("info", "success", "warning", "error") else "info"
    return alert(parts[1], parts[0], sev)

def save_scene(narration, actions=(), looks=(), place_look="", alerts=(), did=()):
    """A finished scene -> the save, the chat and the voices. Looks after the save first, as after every turn."""
    st, repairs = savecheck.check()
    nodes = [parse_alert(x) for x in alerts] + [alert(m, t("save_guard"), "warning") for m in repairs]
    if not scene_tags.normalize_scene(narration) or not isinstance(st, dict):
        return None
    if scene_tags.normalize_scene(narration) != rpgpaths.load_dict(rpgpaths.LATEST_SCENE_PATH).get("text"):  # else it would be voiced again
        write_latest_scene(narration, view(st), actions, did, nodes)
    remember_looks(looks, place_look, st)


def page(st, paint):
    """Everything the page shows while a game is running. paint(items) -> ({key: url of a finished picture}, are some still being painted)."""
    import engine
    v = view(st)

    def part(build):
        try:
            return build(v)
        except Exception as e:  # an odd value in the save may cost the player one tab, never the game
            return [alert(t("tab_error", err=f"{type(e).__name__}: {e}"), severity="warning")]

    scenes, player = history(), st.get("player") if isinstance(st.get("player"), dict) else {}
    players = cast(st)
    faces = {i["key"]: i for s in scenes for i in speakers(s["text"], st, players)}
    places = {"loc:" + str(s["place"]): {"kind": "location", "key": "loc:" + str(s["place"]), "prompt": ""}
              for s in scenes if s.get("arrived") and s.get("place")}
    here = location_item(st)
    if here:
        places[here["key"]] = here
    for x in engine.present(st):
        if subject_key(x["name"]) not in players:
            faces.setdefault("char:" + subject_key(x["name"]), portrait_item(x["name"], [x["name"]]))
    for p in players.values():  # last: only the newest faces are painted, and those who play are always among them
        me = portrait_item(p["name"], [p["name"]], p)
        faces.pop(me["key"], None)
        faces[me["key"]] = me
    urls, waiting = paint([*places.values(), *list(faces.values())[-24:]])
    urls |= {"char:" + k: urls["char:" + subject_key(p["name"])] for k, p in players.items() if "char:" + subject_key(p["name"]) in urls}
    chat = []
    for s in scenes:
        key = "loc:" + str(s.get("place"))
        other = author(s, st)
        said = s.get("said") if not other else None
        action = [{"type": "quote", "text": s["said"]["words"], "source": other}] if other and isinstance(s.get("said"), dict) and s["said"].get("words") else []
        if action and "char:" + subject_key(other) in urls:
            action.insert(0, {"type": "avatar", "name": other, "imageUrl": urls["char:" + subject_key(other)], "size": 64})
        chat.append({"id": s.get("id"), "action": "" if action else (f"{other}: " if other and s.get("after") else "") + (s.get("after") or ""), "said": said, "ui": action + [
            *([{"type": "image", "url": urls[key], "aspectRatio": 1.5}] if s.get("arrived") and key in urls else []),
            *part(lambda v, s=s: roll_cards(s.get("rolls"))),
            *[alert(e, t("bg_event"), "warning") for e in s.get("events") or []],
            *[a for a in s.get("alerts") or [] if isinstance(a, dict)],
            *part(lambda v, s=s: vn_blocks(s["text"], urls, narrator="") + fallen(s.get("rolls")))]})
    last = {"actions": st.get("offers") or []} if st.get("spots") else rpgpaths.load_dict(rpgpaths.LATEST_SCENE_PATH)
    actions = [a for a in last.get("actions") if not to_oneself(a, st.get("player") or {})] if isinstance(last.get("actions"), list) else []
    talk = engine.partner(st)
    return {"people": [x | {"face": urls.get("char:" + subject_key(x["name"]))} for x in engine.people(st)], "talk": talk["name"] if talk else None,
            "party": {n: urls["char:" + subject_key(n)] for p in players.values() for n in engine.called(p) if "char:" + subject_key(n) in urls} if rpgpaths.others(st) else {},
            "reach": [x["name"] for x in engine.reachable(st)], "assistant": assistant(),
            "name": v["name"], "stage": {"background": urls.get(here["key"]) if here else None,
                                         "lines": part(lambda v: stage_lines(scenes[-1], urls, other=author(scenes[-1], st))) if scenes else []},
            "status": status_card(v, [(s, p | ({"where": engine.place_of(st, s)} if rpgpaths.spot_of(st, s) != rpgpaths.spot_of(st, st.get("seat") or rpgpaths.HOST) else {})) for s, p in rpgpaths.others(st)]), "face": urls.get("char:" + subject_key(player.get("name"))) if player.get("name") else None,
            "events": [fmt(e) for e in v["pending_events"][-MAX_EVENTS:]],
            "recent": [{"id": s.get("id"), "lines": part(lambda v, s=s: stage_lines(s, urls, other=author(s, st)))} for s in scenes[-RECENT:]] if rpgpaths.others(st) else [],
            "chat": chat, "buttons": part(lambda v: money_rows(v, scenes)) + part(lambda v: choice_row(v, actions)), "painting": waiting, "paused": v["paused"],
            "hint": t("free_action_hint", name=v["name"]), "news": news(v),
            "tabs": {"quests": part(tab_quests), "character": part(tab_character), "inventory": part(tab_inventory), "shop": part(tab_shop), "map": part(tab_map)}}


def assistant():
    """Who answers questions outside of the story."""
    who = world.extra("assistant")
    who = who if isinstance(who, dict) and who.get("name") else {}
    return {"name": str(who.get("name") or t("assistant")), "about": str(who.get("about") or t("assistant_about"))}


# --------------------------------------------------------------------------
# A new game
# --------------------------------------------------------------------------
def language_picker():
    """First screen of a new game: bilingual, so everyone can read it."""
    ch = [text("🌐 " + t("lang_title", "en") + " · " + t("lang_title", "de"), "headline"),
          text(t("lang_hint", "en") + "\n" + t("lang_hint", "de"), "caption"),
          {"type": "column", "children": [button(n, "filled" if c == "en" else "tonal", cmd=["language", c]) for c, n in i18n.available().items()]},
          {"type": "divider"},
          {"type": "text_input", "id": "lang_other", "label": t("lang_other", "en")},
          button(t("lang_other_button", "en"), form="language", fields=["lang_other"])]
    return {"type": "column", "children": ch}

WORLD_FIELDS = ("wg_idea", "wg_place", "wg_mood", "wg_foes", "wg_avoid")
IDEAS = ("fantasy", "western", "space", "noir", "wasteland", "pirates")


def world_picker():
    """Which world: the built-in one, one made before, or a new one from the player's idea."""
    import music
    built_in = world.builtin()
    cards = [{"type": "card", "children": [text(name, bold=True), text(about, "caption"), button(t("world_play"), style, cmd=["world", i])]}
             for i, name, about, style in [(world.BUILTIN, built_in["name"], built_in["about"], "filled")] + [(*w, "tonal") for w in world.own_worlds()]]
    fields = [{"type": "text_input", "id": f, "label": t(f), "placeholder": t(f + "_hint"), "value": "", "multiline": f == "wg_idea"} for f in WORLD_FIELDS]
    return {"type": "column", "children": [text(t("world_title"), "headline"), *cards, {"type": "card", "children": [
        text(t("world_own"), "title"), text(t("world_own_hint"), "caption"),
        {"type": "row", "children": [button(t("idea_" + i), fill={"wg_idea": t("idea_" + i + "_text")}) for i in IDEAS]},
        *fields, {"type": "select", "id": "wg_music", "label": t("wg_music"), "options": [t("wg_music_own"), *music.collections().values()], "selected": t("wg_music_own")},
        text(t("wg_music_hint"), "caption"), {"type": "files", "label": t("wg_files")}, button(t("world_make"), "filled", form="world", fields=[*WORLD_FIELDS, "wg_music"])]}]}


def creation_form():
    """The form of a new character, with the answers so far if something was missing. Before it: the language."""
    import engine
    st = rpgpaths.load_json(rpgpaths.STATE_PATH, {}) or {}
    if not st.get("language") and not rpgpaths.has_character(st):
        return language_picker()
    if not st.get("world") and not rpgpaths.seat():  # a guest comes into a world that is there, also into an older game without this entry
        return world_picker()
    draft = rpgpaths.load_json(engine.draft_path(), {}) or {}
    val = draft.get("values", {})
    roles = engine.load_roles()
    role_opts = [f"{r} – {d['about']}" if d.get("about") else r for r, d in roles.items()]
    sel_role = next((o for o in role_opts if o.split(" – ")[0] == val.get("cc_role", "").split(" – ")[0]), role_opts[0])
    genders = [t("male"), t("female")]
    sel_gender = {"male": genders[0], "female": genders[1]}.get(engine.gender_from(val.get("cc_gender")), genders[0])
    here = world.current()
    ch = [text(f"{here['name']}: {t('new_character')}", "headline"), text(here.get("about") or "", "caption")]
    if draft.get("errors") and any(val.values()):
        ch.append(alert(" ".join(draft["errors"]), t("fix_errors"), "error"))
    extra = [f"cc_free{n}" for n in range(1, engine.FREE_POINTS + 1)]
    ids = ["cc_name", "cc_handle", "cc_gender", "cc_role"] + ["cc_" + k for k in engine.STATS] + extra + ["cc_look"]
    ch.append({"type": "card", "children": [
        {"type": "text_input", "id": "cc_name", "label": t("f_name"), "value": val.get("cc_name", "")},
        {"type": "text_input", "id": "cc_handle", "label": t("f_handle"), "value": val.get("cc_handle", "")},
        {"type": "radio_group", "id": "cc_gender", "label": t("f_gender"), "options": genders,
         "selected": sel_gender},
        {"type": "select", "id": "cc_role", "label": t("f_role"), "options": role_opts, "selected": sel_role},
        text("\n".join(f"{r}: " + ", ".join(f"{engine.skill_label(s)} {n}" for s, n in d["skills"].items()) for r, d in roles.items()), "caption"),
    ]})
    sliders = [text(t("stats_title"), "title"),
               alert(t("stats_hint", total=engine.STAT_POINTS), t("stats_points"), "info")]
    start = engine.STAT_START
    for k in engine.STATS:
        sliders.append({"type": "slider", "id": "cc_" + k, "label": t("stat_" + k) + " · " + (", ".join(
            engine.skill_label(s) for s, x in engine.load_skills().items() if x["stat"] == k)),
                        "min": engine.STAT_MIN, "max": engine.STAT_MAX, "step": 1,
                        "value": int(_num(val.get("cc_" + k, start[k]), start[k]))})
    ch.append({"type": "card", "children": sliders})
    later = [t("free_later")] + [engine.skill_label(s) for s in engine.load_skills()]
    ch.append({"type": "card", "children": [text(t("free_title", n=engine.FREE_POINTS), "title"), text(t("free_hint", most=engine.FREE_MAX), "caption")] + [
        {"type": "select", "id": x, "label": f"{n}.", "options": later, "selected": val.get(x) if val.get(x) in later else later[0]}
        for n, x in enumerate(extra, 1)]})
    ch.append({"type": "card", "children": [
        {"type": "text_input", "id": "cc_look", "label": t("f_look"), "placeholder": t("f_look_hint"),
         "value": val.get("cc_look", ""), "multiline": True},
    ]})
    ch.append(button(t("create"), "filled", form="character", fields=ids))
    return {"type": "column", "children": ch}

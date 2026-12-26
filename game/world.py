"""The world a game takes place in: one JSON file with everything that is not rules. Places, roles, names of skills, money, goods.

    game/worlds/neon_ash.<lang>.json    the built-in world, and the example for every other one
    <save>/worlds/<id>.json             worlds a model has made from the player's idea (gm.py), can be shared as a file
    <save>/world.json                   the world of the running game
    <save>/goods.json                   what its shops can have in stock

A model only brings names and descriptions. Every number comes from the tables here, so no world can be unfair or break a rule:
the same kind and quality costs and does the same everywhere.
"""
import glob
import json
import os
import random
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import i18n  # noqa: E402
import rpgpaths  # noqa: E402

BUILTIN = "neon_ash"
BUILTIN_DIR = os.path.join(rpgpaths.RPG_ROOT, "worlds")
WORLDS_DIR = os.path.join(rpgpaths.SAVE_DIR, "worlds")
WORLD_PATH = os.path.join(rpgpaths.SAVE_DIR, "world.json")
GOODS_PATH = os.path.join(rpgpaths.SAVE_DIR, "goods.json")
SKILLS = ("Melee", "Athletics", "Toughness", "Shooting", "Stealth", "Driving", "Hacking", "Tech", "Security",
          "Medicine", "Perception", "Knowledge", "Persuasion", "Intimidation", "Streetwise")
TIERS = 4  # quality: 1 cheap, 2 solid, 3 good, 4 the best there is

# kind -> [(price, what it does)] for each quality
ITEMS = {
    "gun": [(60, "1d6"), (160, "1d6+2"), (420, "2d6"), (1000, "2d6+2")],
    "blade": [(30, "1d6"), (110, "1d6+1"), (320, "2d6"), (800, "2d6+1")],
    "armor": [(60, 1), (250, 2), (700, 3), (1600, 4)],
    "medicine": [(40, "1d6"), (90, "2d6"), (170, "3d6"), (300, "4d6")],
    "tool": [(120, 1), (200, 1), (500, 2), (1400, 3)],
    "implant": [(350, 1), (500, 1), (1200, 2), (2800, 3)],
    "addon": [(120, 1), (220, 1), (420, 1), (900, 2)],
    "gear": [(15, None), (45, None), (130, None), (350, None)],
}
MILITARY = (3600, 3, 2)  # an implant only a blackdoc has: price, bonus for its skill, bonus for a second one
WORDS = {"gun": "gun guns firearm ranged schusswaffe schusswaffen fernkampf weapon weapons waffe waffen",
         "blade": "blade blades melee nahkampf nahkampfwaffe nahkampfwaffen weapon weapons waffe waffen",
         "armor": "armor armour rüstung rüstungen protection schutz clothes kleidung",
         "medicine": "medicine medical medizin drugs potions tränke heilung heilmittel healing arznei",
         "tool": "tool tools werkzeug werkzeuge devices geräte tech technik",
         "implant": "ripperdoc implant implants implantate implantat cyberware upgrade upgrades",
         "addon": "addon addons attachment attachments mod mods module modules modul erweiterung erweiterungen",
         "gear": "gear ausrüstung stuff misc kram supplies vorräte food essen"}

# type of a place -> what its shop sells (no entry = no shop)
PLACE_TYPES = ("home", "bar", "shop", "weapons", "clinic", "market", "transit", "power", "gang", "temple", "nature", "ruin", "danger", "place", "ripperdoc", "blackdoc")
SHELVES = {  # what each kind of shop has, and how much of it: every category is always there, which goods it is the dice decide
    "shop": {"medicine": (2, 3), "tool": (2, 2), "gear": (2, 3)}, "weapons": {"gun": (2, 3), "blade": (2, 2), "armor": (2, 3)},
    "clinic": {"medicine": (3, 4), "implant": (1, 2)}, "ripperdoc": {"implant": (3, 4), "addon": (3, 4), "medicine": (1, 2)},
    "blackdoc": {"military": (3, 3), "implant": (1, 2), "addon": (2, 3), "medicine": (1, 1)}, "market": {k: (1, 2) for k in ITEMS}}
SHOP_KINDS = {shop: tuple(k for k in shelf if k in ITEMS) for shop, shelf in SHELVES.items()}
LEVELS = ("weak", "normal", "tough", "boss")


# --------------------------------------------------------------------------
# The world of the running game
# --------------------------------------------------------------------------
_cache = {}


def _read(path):
    """A world file, read once as long as it does not change."""
    try:
        stamp = os.stat(path).st_mtime_ns
    except OSError:
        return {}
    if _cache.get(path, (0,))[0] != stamp:
        _cache[path] = stamp, rpgpaths.load_dict(path)
    return _cache[path][1]


def builtin(lang=None):
    path = os.path.join(BUILTIN_DIR, f"{BUILTIN}.{lang or i18n.current() or 'en'}.json")
    return _read(path) or _read(os.path.join(BUILTIN_DIR, f"{BUILTIN}.en.json"))


def current():
    """Saves from before the worlds have no world.json: they play in the built-in one."""
    return _read(WORLD_PATH) or builtin()


def own_worlds():
    """The made ones -> [(id, name, about)]."""
    found = [(os.path.basename(f)[:-5], _read(f)) for f in sorted(glob.glob(os.path.join(WORLDS_DIR, "*.json")))]
    return [(i, str(w["name"]), str(w.get("about") or "")) for i, w in found if w.get("name") and w.get("places")]


def find(world_id, lang):
    if world_id == BUILTIN:
        return builtin(lang)
    return _read(os.path.join(WORLDS_DIR, world_id + ".json")) if re.fullmatch(r"\w+", world_id) else {}


def money(n):
    return f"{n} {current().get('currency') or 'Cr'}"


def extra(key):
    """Something only some worlds have. Games begun before the built-in world had it get it as well."""
    here = current()
    return here.get(key) or (builtin().get(key) if here.get("id") in (None, "", BUILTIN) else None)


def implant_word():
    return current().get("implants") or i18n.t("cyberware")


# --------------------------------------------------------------------------
# A new game in it
# --------------------------------------------------------------------------
def start_state(world, lang=None):
    """The save at the beginning: the place, the map, nobody in it yet."""
    places = [{k: p[k] for k in ("id", "name", "type", "x", "y", "danger")} | {"discovered": bool(p.get("known")), "visited": n == 0}
              for n, p in enumerate(world["places"])]
    first = places[0]
    return {
        "campaign": world["name"], "ruleset": "neon_ash_lite", "paused": True, "character_created": False, "world_tick": 0,
        "world_time": world["time"],
        "player": {"name": "Runner", "handle": "", "role": "", "gender": "", "look": "", "skills": {}, "stats": {}, "hp": 10, "max_hp": 10,
                   "armor": 0, "luck": {"cur": 3, "max": 3}, "credits": 0, "xp": 0, "inventory": [],
                   "equipped": {"weapon": None, "armor": None}, "cyberware": [], "conditions": []},
        "location": {"name": first["name"], "node": first["id"], "danger_level": first["danger"], "notes": ""},
        "map": {"nodes": places, "edges": [list(r) for r in world["roads"]]},
        "quests": [], "factions": {f: 0 for f in world.get("factions") or []}, "pending_events": [], "available_jobs": [], "contacts": {},
    } | ({"language": lang} if lang else {})


def start_save(lang=None, world=None, overwrite=False):
    """Creates what is missing of a save (overwrite: all of it). Without a language the player is asked for it first, without a
    world after that."""
    os.makedirs(rpgpaths.SAVE_DIR, mode=0o700, exist_ok=True)
    chosen = world or builtin(lang)
    if overwrite or not os.path.exists(rpgpaths.STATE_PATH):
        rpgpaths.save_json(rpgpaths.STATE_PATH, start_state(chosen, lang) | ({"world": chosen["id"]} if world else {}))
    if overwrite or not os.path.exists(rpgpaths.LOG_PATH):
        with open(rpgpaths.LOG_PATH, "w", encoding="utf-8") as f:
            f.write(f"# {chosen['name']}\n\n")
    if world:
        rpgpaths.save_json(WORLD_PATH, {k: v for k, v in world.items() if k != "goods"})
        if world["id"] != BUILTIN and world.get("goods"):
            save_goods(world["goods"])
        elif overwrite and os.path.exists(GOODS_PATH):  # those of a world chosen before
            os.remove(GOODS_PATH)


def newer_places(state):
    """A game of the built-in world that began before it had ripperdocs gets them on its map. Changes `state` -> [their names]."""
    m = state.get("map") if isinstance(state.get("map"), dict) else {}
    ids = {n.get("id") for n in m.get("nodes") or [] if isinstance(n, dict)}
    if current().get("id") != BUILTIN or not {"markt", "bahnhof"} <= ids:
        return []
    here = builtin(i18n.current(state))
    new = [p for p in here["places"] if p["type"] in ("ripperdoc", "blackdoc") and p["id"] not in ids]
    m["nodes"] += [{k: p[k] for k in ("id", "name", "type", "x", "y", "danger")} | {"discovered": bool(p.get("known")), "visited": False} for p in new]
    ids |= {p["id"] for p in new}
    m["edges"] = [*(m.get("edges") or []), *(list(r) for r in here["roads"] if set(r) <= ids and set(r) & {p["id"] for p in new})]
    return [p["name"] for p in new if p.get("known")]


# --------------------------------------------------------------------------
# Things and shops
# --------------------------------------------------------------------------
SLOTS = ("head", "armor", "hands", "legs", "feet")  # "armor" = the upper body, so it is called in every save
WEAR = {  # what a thing is worn on, told by its name; the order counts: "Handschuhe" before "Schuhe"
    "hands": r"handschuh|fäustling|armschien|\bgloves?\b|gauntlet|bracer",
    "feet": r"stiefel|schuhe?\b|sneaker|sandal|\bboots?\b|\bshoes?\b",
    "legs": r"(?<!neben)hosen?\b|\bjeans\b|leggings|beinschien|beinschutz|knieschon|knieschütz|\bpants\b|trousers|\bshorts\b|\bskirt\b|greaves|knee ?pads?",
    "head": r"helm\b|helmet|\w+hut\b|\bhut\b|mütze|kappe\b|kapuze\b|haube\b|brille\b|maske\b|visier\b|\bcap\b|\bhat\b|\bhood\b|goggles|glasses|\bmask\b|\bvisor\b",
    "armor": r"jacke\b|mantel\b|weste\b|hemd\b|pullover|hoodie|anzug\b|uniform\b|poncho|umhang|\brobe\b|harnisch|panzerung|jacket|\bcoat\b|\bvest\b|shirt\b|\bsuit\b|cloak|\bcape\b"}


def slot_of(it):
    """Where on the body a thing belongs -> "weapon", one of SLOTS, "implant", "addon" or None."""
    kind = it.get("type")
    if kind in ("weapon", "implant", "addon"):
        return kind
    if it.get("slot") in SLOTS:
        return it["slot"]
    if kind == "consumable":
        return None
    return next((s for s, words in WEAR.items() if re.search(words, str(it.get("name")), re.I)), "armor" if kind == "armor" else None)


def make_item(kind, tier, name, about="", skill=None, slot=None):
    """Names from the world, numbers from the table."""
    tier = min(TIERS, max(1, tier))
    value, what = ITEMS[kind][tier - 1]
    it = {"name": name, "type": {"gun": "weapon", "blade": "weapon", "medicine": "consumable"}.get(kind, kind), "value": value}
    if kind in ("gun", "blade"):
        it |= {"damage": what, "skill": "Shooting" if kind == "gun" else "Melee"}
    elif kind == "armor":
        it["armor"] = what
    elif kind == "medicine":
        it |= {"heal": what, "qty": 1}
    elif kind in ("tool", "implant", "addon"):
        it["bonus"] = {skill if skill in SKILLS else SKILLS[sum(map(ord, name)) % len(SKILLS)]: what}
    if about:
        it["effect"] = about
    if slot in SLOTS and kind in ("armor", "gear"):
        it["slot"] = slot
    return it


def thing(g):
    """An entry of the goods as something to carry."""
    it = make_item(g["kind"], g.get("tier", 1), g["name"], g.get("about", ""), g.get("skill"), g.get("slot"))
    if g.get("military") and g["kind"] == "implant":
        value, first, second = MILITARY
        main = next(iter(it["bonus"]))
        it |= {"value": value, "bonus": {main: first, _second(g, main): second}, "military": True}
    elif g["kind"] == "addon" and g.get("tier", 1) > 2:  # the better modules help with a second skill as well
        main = next(iter(it["bonus"]))
        it["bonus"][_second(g, main)] = 1
    return it


def _second(g, main):
    return g["second"] if g.get("second") in SKILLS and g["second"] != main else SKILLS[(SKILLS.index(main) + 1) % len(SKILLS)]


def known(name):
    """A thing of this world by its name: the goods of the shops, then what the roles start with. -> {kind, tier, name, …} or None."""
    w = current()
    things = goods() + (builtin().get("goods") or [] if w.get("id") == BUILTIN else []) \
        + [g for r in w.get("roles") or [] if isinstance(r, dict) for g in r.get("gear") or [] if isinstance(g, dict)]
    low = str(name).strip().lower()
    return next(({"tier": 1} | g for g in things if g.get("kind") in ITEMS and str(g.get("name", "")).lower() == low), None)


def fill(it):
    """A thing the story handed out by its name only ("Stimpack", type gear): the values of the same thing in the shops. -> new or None."""
    if not isinstance(it, dict) or it.get("type") != "gear" or set(it) - {"name", "type", "qty", "packed", "fragile", "damp", "wet"}:
        return None
    g = known(it.get("name"))
    if not g:
        return None
    return thing(g) | {k: it[k] for k in ("qty", "packed", "fragile", "damp", "wet") if k in it}


def save_goods(goods):
    rpgpaths.save_json(GOODS_PATH, {"goods": goods})


def has_goods():
    """Has a model made a list for this game?"""
    return bool(_read(GOODS_PATH).get("goods"))


def goods():
    """What the shops of this world can have. Until the model's list is there, or if it never comes: the one of the built-in
    world, in any other world plain things without a name of their own."""
    own = (builtin() if current().get("id") == BUILTIN else {}).get("goods")
    made = _read(GOODS_PATH).get("goods") or own
    if not made:
        return _plain()
    late = [test for test in (lambda g: g.get("kind") == "addon", lambda g: g.get("military")) if not any(map(test, made))]  # a list from before there was such a thing
    return made + [g for g in own or _plain() if any(test(g) for test in late)] if late else made


def _plain():
    label = lambda sid: (current().get("skills") or {}).get(sid) or i18n.t("skill_" + sid)  # noqa: E731
    return [{"kind": k, "tier": n, "name": f"{i18n.t('kind_' + k)} ({i18n.t(f'tier_{n}')})", "plain": True} for k in ITEMS for n in range(1, TIERS + 1)] + [
        {"kind": "implant", "tier": TIERS, "name": i18n.t("military_plain", skill=label(sid)), "skill": sid, "military": True, "plain": True} for sid in ("Shooting", "Melee", "Stealth", "Hacking", "Toughness")]


def kinds(words):
    """'weapons and armor' -> ('gun', 'blade', 'armor'); nothing known -> one or two at random."""
    found = [k for k, names in WORDS.items() if set(re.findall(r"\w+", str(words).lower())) & set(names.split())]
    if found:
        return found
    return list(ITEMS) if re.search(r"mix|gemischt|\ball|every", str(words).lower()) else random.sample(list(ITEMS), 2)


def shelf(shop_kinds, black=False):
    """The categories of a shop and how much of each -> {category: (least, most)}. A trader of the story has more of the little they deal in."""
    if black:
        return SHELVES["blackdoc"]
    n = max(1, 6 // max(1, len(shop_kinds)))
    return next((SHELVES[x] for x, kinds_ in SHOP_KINDS.items() if x != "blackdoc" and set(kinds_) == set(shop_kinds)), {k: (n, n + 1) for k in shop_kinds})


def stock(plan, rich=None, keep=()):
    """Fills the shelves with random goods of this world -> [{item, price, qty}]. plan = shelf(), keep = what is left of the last delivery.
    rich 0-2: a poor stall has cheap things, a good house the best."""
    rich = random.choice((0, 0, 1, 1, 2)) if rich is None else rich
    weight = ((6, 3, 1, 0), (3, 5, 3, 1), (1, 3, 5, 3))[rich]
    level, picked = random.uniform(0.85, 1.2), list(keep)
    category = lambda g: "military" if g.get("military") else g.get("kind")  # noqa: E731
    for kind, (least, most) in plan.items():
        there = {r["item"]["name"] for r in picked}
        have = sum(kind == ("military" if r["item"].get("military") else _kind(r["item"])) for r in picked)
        pool = [g for g in goods() if category(g) == kind and g["name"] not in there]
        for _ in range(random.randint(least, most) - have):
            if not pool:
                break
            g = random.choices(pool, [weight[g["tier"] - 1] or 0.1 for g in pool])[0]  # 0.1: a list with nothing cheap in it
            pool.remove(g)
            it = thing(g)
            step = 50 if g.get("military") else 5
            picked.append({"item": it, "price": max(5, round(it["value"] * level / step) * step), "qty": random.randint(2, 5) if kind in ("medicine", "gear") else 1})
    return sorted(picked, key=lambda x: (not x["item"].get("military"), list(ITEMS).index(_kind(x["item"])), x["price"]))


def _kind(it):
    return {"weapon": "gun" if it.get("skill") == "Shooting" else "blade", "consumable": "medicine"}.get(it["type"], it["type"])


def worth(it):
    """What a thing is worth. 0 = nobody buys it: things of the story have no price."""
    if it.get("value"):
        return int(it["value"])
    if it.get("damage"):
        return 60 if str(it["damage"]).startswith("1") else 250
    return 80 * int(it["armor"]) if str(it.get("armor") or "").isdigit() else 0


# --------------------------------------------------------------------------
# What a model has made, checked
# --------------------------------------------------------------------------
def objects(raw):
    """Every flat {…} of an answer. A list that breaks off in the middle still has all entries before that."""
    out = []
    for m in re.finditer(r"\{[^{}]*\}", raw):
        try:
            x = json.loads(re.sub(r",(\s*\})", r"\1", m[0]))
        except ValueError:
            continue
        if isinstance(x, dict):
            out.append(x)
    return out


def _text(v, most):
    return re.sub(r"\s+", " ", str(v)).strip()[:most] if isinstance(v, (str, int, float)) and not isinstance(v, bool) else ""


def _number(v, lo, hi, default):
    n = rpgpaths.number(v)
    return default if n is None else int(min(hi, max(lo, n)))


def skill_id(name, labels=None):
    """'Hacking', or the name the skill has in this world -> 'Hacking' | None."""
    key = _text(name, 60).lower()
    if not key:
        return None
    own = next((sid for sid in SKILLS if key == str((labels or {}).get(sid, "")).lower()), None)  # what this world says comes first
    return own or next((sid for sid in SKILLS if key in (sid.lower(), *(i18n.t("skill_" + sid, c).lower() for c in ("en", "de")))), None)


def check_goods(raw, labels=None):
    """The model's list -> [{kind, tier, name, about, skill}], [] if it is of no use."""
    out, seen = [], set()
    for x in objects(raw):
        kind, name = _text(x.get("kind"), 20).lower(), _text(x.get("name"), 48)
        if kind not in ITEMS or not name or name.lower() in seen:
            continue
        seen.add(name.lower())
        g = {"kind": kind, "tier": _number(x.get("tier"), 1, TIERS, 1), "name": name, "about": _text(x.get("about"), 120)}
        if kind in ("tool", "implant", "addon"):
            g["skill"] = skill_id(x.get("skill"), labels) or SKILLS[len(out) % len(SKILLS)]
        if kind == "implant" and x.get("military") in (True, "true", 1):
            g["military"] = True
        if (kind == "addon" or g.get("military")) and skill_id(x.get("second"), labels):
            g["second"] = skill_id(x.get("second"), labels)
        part = {"body": "armor"}.get(slot := _text(x.get("slot"), 10).lower(), slot)
        if kind in ("armor", "gear") and part in SLOTS:
            g["slot"] = part
        out.append(g)
    return out if len(out) >= 15 and len({g["kind"] for g in out}) >= 4 else []


def _layout(n, roads):
    """Places near each other on the map when a road joins them: they push each other away, the roads pull."""
    rnd = random.Random(n * 1000 + len(roads))
    at = [[rnd.uniform(0, 100), rnd.uniform(0, 100)] for _ in range(n)]
    for step in range(300):
        push = [[0.0, 0.0] for _ in range(n)]
        for a in range(n):
            for b in range(a):
                dx, dy = at[a][0] - at[b][0], at[a][1] - at[b][1]
                far = max(1.0, (dx * dx + dy * dy) ** 0.5)
                force = 900 / far - (far * far / 30 if (a, b) in roads or (b, a) in roads else 0)
                for who, sign in ((a, 1), (b, -1)):
                    push[who][0] += sign * dx / far * force
                    push[who][1] += sign * dy / far * force
        heat = 12 * (1 - step / 300)
        for p, (dx, dy) in zip(at, push):
            size = max(1.0, (dx * dx + dy * dy) ** 0.5)
            p[0] += dx / size * min(size, heat)
            p[1] += dy / size * min(size, heat)
    for axis in (0, 1):
        lo, hi = min(p[axis] for p in at), max(p[axis] for p in at)
        for p in at:
            p[axis] = round(6 + 88 * (p[axis] - lo) / max(1.0, hi - lo))
    return at


def check_world(raw, lang):
    """The model's answer -> (a world that can be played | None, what is wrong with it)."""
    start, end = raw.find("{"), raw.rfind("}")
    data = rpgpaths.parse_json(raw[start:end + 1]) if 0 <= start < end else None
    if not isinstance(data, dict):
        return None, ["The answer is no complete JSON object."]
    rows = lambda key: [x for x in data.get(key) or [] if isinstance(x, dict)] if isinstance(data.get(key), list) else []  # noqa: E731
    wrong, name, setting = [], _text(data.get("name"), 40), _text(data.get("setting"), 1500)
    if not name:
        wrong.append('"name" is missing.')
    if len(setting) < 60:
        wrong.append('"setting" is missing or too short.')

    labels = {}
    for sid, label in (data.get("skills") if isinstance(data.get("skills"), dict) else {}).items():
        label = _text(label, 24)
        if sid in SKILLS and label and label.lower() not in (x.lower() for x in labels.values()):
            labels[sid] = label

    places, near = [], {}
    for x in rows("places")[:14]:
        label = _text(x.get("name"), 48)
        if not label or label.lower() in near:
            continue
        kind = _text(x.get("type"), 20).lower()
        near[label.lower()] = [_text(y, 48).lower() for y in x.get("near") or []] if isinstance(x.get("near"), list) else []
        places.append({"id": f"p{len(places) + 1}", "name": label, "type": kind if kind in PLACE_TYPES else "place",
                       "danger": _number(x.get("danger"), 1, 5, 2)})
    if len(places) < 5:
        wrong.append('"places" needs at least 5 entries with a name.')
    index, roads = {p["name"].lower(): n for n, p in enumerate(places)}, set()
    for label, others in near.items():
        for other in others:
            if other in index and index[other] != index[label]:
                roads.add(tuple(sorted((index[label], index[other]))))
    reached = {0}
    while places and len(reached) < len(places):  # every place can be reached from the first one
        more = {b for a, b in roads if a in reached} | {a for a, b in roads if b in reached}
        if more <= reached:
            lost = min(set(range(len(places))) - reached)
            roads.add((lost - 1, lost) if lost - 1 in reached else (0, lost))
        else:
            reached |= more
    if places and not any(p["type"] in SHOP_KINDS for p in places[1:]):
        places[1]["type"] = "shop"
    for p, (x, y) in zip(places, _layout(len(places), roads) if places else []):
        p |= {"x": x, "y": y}
    known = {0} | set(sorted(b if a == 0 else a for a, b in roads if 0 in (a, b))[:3])
    for n, p in enumerate(places):
        p["known"] = n in known

    roles = []
    for x in rows("roles")[:8]:
        label = _text(x.get("name"), 30).replace(" – ", "-")
        if not label or label.lower() in (r["name"].lower() for r in roles):
            continue
        wanted = list(dict.fromkeys(filter(None, (skill_id(s, labels) for s in x.get("skills") or [])))) if isinstance(x.get("skills"), list) else []
        wanted += [s for s in SKILLS[len(roles):] + SKILLS if s not in wanted][:max(0, 4 - len(wanted))]
        gear = []
        for g in x.get("gear") if isinstance(x.get("gear"), list) else []:
            kind, thing = (_text(g.get("kind"), 20).lower(), _text(g.get("name"), 48)) if isinstance(g, dict) else ("", "")
            if (kind in ITEMS or kind == "vehicle") and kind not in ("implant", "addon") and thing and len(gear) < 5:
                gear.append({"kind": kind, "name": thing} | ({"skill": skill_id(g.get("skill"), labels) or wanted[0]} if kind == "tool" else {}))
        if not any(g["kind"] in ("gun", "blade") for g in gear):
            gear.append({"kind": "blade", "name": i18n.t("kind_blade", lang)})
        roles.append({"name": label, "about": _text(x.get("about"), 120), "skills": {s: 2 if n < 2 else 1 for n, s in enumerate(wanted[:5])},
                      "money": 300, "gear": gear} | ({"trait": {"name": _text(x["trait"], 60)}} if _text(x.get("trait"), 60) else {}))
    if len(roles) < 3:
        wrong.append('"roles" needs at least 3 entries with a name.')
    if wrong:
        return None, wrong

    import law
    import weather
    when = _text(data.get("time"), 40)
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}|\D+\d+\D+\d{1,2}:\d{2}", when):
        when = i18n.t("day_one", lang)
    foes = [{"name": _text(x.get("name"), 40), "level": x["level"] if x.get("level") in LEVELS else "normal"}
            for x in rows("foes")[:10] if _text(x.get("name"), 40)]
    return {"format": 1, "id": "", "name": name, "language": lang, "about": _text(data.get("about"), 300), "setting": setting,
            "currency": _text(data.get("currency"), 12) or "Cr", "time": when, "skills": labels, "implants": _text(data.get("implants"), 24),
            "doctor": _text(data.get("doctor"), 30), "police": _text(data.get("police"), 30),
            "laws": {k: v for k, v in data["laws"].items() if k in law.LAWS and type(v) is int and 0 <= v <= 3} if isinstance(data.get("laws"), dict) else {},
            "climate": {k: v for k, v in data["climate"].items() if k in weather.KINDS and type(v) is int and 0 < v <= 100} if isinstance(data.get("climate"), dict) else {}, "roles": roles, "places": places, "roads": [[places[a]["id"], places[b]["id"]] for a, b in sorted(roads)],
            "factions": [f for f in (_text(x, 40) for x in data.get("factions") or []) if f][:6] if isinstance(data.get("factions"), list) else [],
            "foes": foes, "picture_style": _text(data.get("picture_style"), 200)}, []


def keep(world):
    """Stores a made world for this and later games -> the world with its id."""
    os.makedirs(WORLDS_DIR, exist_ok=True)
    base = re.sub(r"\W+", "_", world["name"].lower()).strip("_")[:40] or "world"
    world_id, n = base, 1
    while world_id == BUILTIN or os.path.exists(os.path.join(WORLDS_DIR, world_id + ".json")):
        n += 1
        world_id = f"{base}_{n}"
    world = world | {"id": world_id}
    rpgpaths.save_json(os.path.join(WORLDS_DIR, world_id + ".json"), world)
    return world


def keep_goods(goods):
    """The list for the running game, and for later games in the same made world."""
    save_goods(goods)
    path = os.path.join(WORLDS_DIR, f"{current().get('id')}.json")
    if os.path.exists(path):
        rpgpaths.save_json(path, rpgpaths.load_dict(path) | {"goods": goods})

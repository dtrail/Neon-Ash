"""The rules of Neon Ash Lite: every change of the game is a command, nobody edits state.json by hand.

    act "<what the player does>"       start of a turn: where things stand, for the game master's request (gm.py)
    act --pick "<option>"              the same for a button of the last scene; rolls by itself if the option has a chance
    act --use "<item>"                 the same, uses the item as well
    try "<skill> <DV>"                 the roll the game master asks for after a typed action
    status                             where, health, money, gear, quests, contacts, events
    check <skill|attribute> [DV] [mod] 2d6 + attribute + skill + gear
    attack [weapon] [DV]               the player attacks: check + weapon damage
    damage <dice|n> [--ap]             the player is hit (armor absorbs, --ap ignores it)
    heal <dice|n> | luck [rest] | credits <+n|-n>
    item add "<name>" [qty] [--type weapon|armor|consumable|tool|gear] [--damage 2d6 [--skill Melee]] [--armor 1]
                            [--heal 1d6] [--bonus Skill:1] [--effect "…"] [--value n]
    item use|remove "<name>" [qty] | equip "<name>"
    quest add "<title>" ["notes"] | done|fail "<title>" | note "<title>" "<notes>"
    contact "<name>" "<who they are / what they want>" | condition add|remove "<wound or trouble>"
    xp <n> | upgrade "<skill>" | at "<place>" | discover "<place>" | event "<text>" | log "<text>"
    pause | unpause | toggle | roll <dice> | newgame
    language <name> | create           read the player's text from stdin (create: the form as JSON)

The DO: line of a scene uses the same commands (turn.py). Output is English, for the game master; text the player sees
(items, quests, events) is in the game language.
"""
import contextlib
import datetime
import io
import json
import os
import random
import re
import shutil
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import i18n  # noqa: E402
import mapview  # noqa: E402
import rpgpaths  # noqa: E402

STATE_PATH = rpgpaths.STATE_PATH
SKILLS_PATH = os.path.join(rpgpaths.RPG_ROOT, "data", "skills.json")
ROLES_PATH = os.path.join(rpgpaths.RPG_ROOT, "data", "roles.json")
DRAFT_PATH = os.path.join(rpgpaths.SAVE_DIR, "creation_draft.json")
RULESET = "neon_ash_lite"
STATS = ["BODY", "REF", "TECH", "MIND", "PRES"]
STAT_MIN, STAT_MAX, STAT_POINTS = -1, 3, 4
STAT_START = dict(zip(STATS, (1, 1, 1, 1, 0)))  # form defaults, sum = STAT_POINTS
SKILL_MAX = 4
LUCK_MAX = 3
DV_GUIDE = "DV: 10 easy, 13 normal, 15 hard, 18 very hard"
GENDERS = {"männlich": "male", "maennlich": "male", "m": "male", "male": "male",
           "weiblich": "female", "w": "female", "f": "female", "female": "female",
           "mann": "male", "man": "male", "junge": "male", "frau": "female", "woman": "female", "mädchen": "female"}


def load_state():
    return rpgpaths.load_json(STATE_PATH)


def load_checked():
    """State for commands that depend on a running game. If none is there, the save guard looks first:
    a model may have damaged or overwritten the file, then the backup comes back."""
    state = load_state()
    if not rpgpaths.has_character(state) and os.path.exists(STATE_PATH):
        import savecheck
        state, msgs = savecheck.check()
        if msgs:
            print("\n".join(msgs))
    return state


saves = 0  # how often this run wrote the save: a refused change ("NOT ENOUGH CREDITS") never gets that far


def save_state(state):
    global saves
    saves += 1
    rpgpaths.save_json(STATE_PATH, state)


def booked(args):
    """Run a command -> did it change the save? Only then it counts as done and must not be repeated."""
    before = saves
    _main(args)
    return saves > before


def _int(v, default=0):
    """'13', '+200', 'DV13', '200Cr', '-50 Cr', 2.0 -> int (models don't always write bare numbers)."""
    n = float(v) if isinstance(v, (int, float)) else rpgpaths.number(v)
    return default if n is None else int(n)


def _need_state():
    state = load_checked()
    if not state:
        print(f"No save in {STATE_PATH}.")
        sys.exit(1)
    return state


def _need_char():
    """State + player for commands that change the character (Neon Ash Lite saves only)."""
    state = _need_state()
    if not rpgpaths.has_character(state):
        print("No character yet.")
        sys.exit(1)
    if state.get("ruleset") != RULESET:
        print("This save uses other rules. Start a new game (the old one is archived, not deleted).")
        sys.exit(1)
    return state, state["player"]


def loc(texts, lang=None):
    """{"en": .., "de": ..} -> text in the game language (fallback English)."""
    if not isinstance(texts, dict):
        return texts
    return texts.get(lang or i18n.current() or "en") or texts.get("en") or next(iter(texts.values()), "")


# --------------------------------------------------------------------------
# Dice
# --------------------------------------------------------------------------
class BadDice(ValueError):
    """Not a dice expression: the command must refuse instead of rolling something else."""


class Incomplete(ValueError):
    """Unknown command, or one without the words it needs."""


def parse_dice(spec):
    """'2d6+1', '2W6 + 1d4', '4', '3d6 fire' -> ([(count, sides)], bonus). Anything else raises BadDice."""
    m = re.fullmatch(r"\s*((?:\d*\s*[dDwW]\s*\d+|\d+)(?:\s*[+-]\s*(?:\d*\s*[dDwW]\s*\d+|\d+))*)(?:\s+[^\d]*)?", str(spec))
    if not m:
        raise BadDice(f"'{spec}' is not dice. Use e.g. 2d6, 1d6+2, 2d6+1d4 or a plain number. Nothing changed.")
    dice, bonus = [], 0
    for sign, term in re.findall(r"([+-]?)([\ddw]+)", re.sub(r"\s", "", m.group(1)).lower()):
        if term.isdigit():
            bonus += int(sign + term)
            continue
        n, sides = re.split("[dw]", term)
        n, sides = int(n or 1), int(sides)
        if sign == "-" or not 1 <= n <= 100 or not 2 <= sides <= 1000:
            raise BadDice(f"'{spec}' can't be rolled (1-100 dice with 2-1000 sides). Nothing changed.")
        dice.append((n, sides))
    return dice, bonus


def roll(spec):
    """-> (total, text) e.g. (8, '2d6 [3, 5] = 8')."""
    dice, bonus = parse_dice(spec)
    total, parts = bonus, []
    for n, sides in dice:
        got = [random.randint(1, sides) for _ in range(n)]
        total += sum(got)
        parts.append(f"{n}d{sides} {got}")
    if not dice:
        return total, str(total)
    return total, " + ".join(parts) + (f" {bonus:+d}" if bonus else "") + f" = {total}"


# --------------------------------------------------------------------------
# Skills, attributes, gear
# --------------------------------------------------------------------------
def load_skills():
    return {k: v for k, v in (rpgpaths.load_json(SKILLS_PATH, {}) or {}).items() if not k.startswith("_")}


STAT_NAMES = {"body": "BODY", "körper": "BODY", "koerper": "BODY", "reflexes": "REF", "reflex": "REF",
              "reflexe": "REF", "ref": "REF", "tech": "TECH", "technik": "TECH", "mind": "MIND",
              "verstand": "MIND", "presence": "PRES", "präsenz": "PRES", "praesenz": "PRES", "pres": "PRES"}


def resolve(name, table=None):
    """Skill or attribute name in any built-in language -> ('skill', id) | ('stat', id) | (None, None)."""
    table = table or load_skills()
    key = str(name).strip().lower()
    for sid, info in table.items():
        if key in (sid.lower(), str(info.get("de", "")).lower()):
            return "skill", sid
    if key.upper() in STATS:
        return "stat", key.upper()
    if key in STAT_NAMES:
        return "stat", STAT_NAMES[key]
    for code in i18n.available():  # translated packs: "Hackeo" etc.
        for sid in table:
            if key == i18n.t("skill_" + sid, code).lower():
                return "skill", sid
        for s in STATS:
            if key == i18n.t("stat_" + s, code).lower():
                return "stat", s
    return None, None


def skill_label(sid, lang=None):
    lang = lang or i18n.current() or "en"
    label = i18n.t("skill_" + sid, lang)
    return sid if label == "skill_" + sid else label


def gear_bonus(p, sid):
    """Tools you carry help automatically (cyberdeck +1 Hacking …) -> (bonus, [names])."""
    total, names = 0, []
    for it in p.get("inventory") or []:
        b = _int((it.get("bonus") or {}).get(sid), 0) if isinstance(it, dict) else 0
        if b:
            total += b
            names.append(it.get("name", "?"))
    return total, names


def _hurt(p):
    return 0 < _int(p.get("hp")) <= _int(p.get("max_hp")) // 3


def boni(p, kind, sid):
    """What is added to 2d6 -> (attribute, its value, skill level, gear bonus, [tools], -1 when badly hurt)."""
    stat = sid if kind == "stat" else load_skills()[sid]["stat"]
    gear, tools = gear_bonus(p, sid) if kind == "skill" else (0, [])
    return (stat, _int((p.get("stats") or {}).get(stat)), _int((p.get("skills") or {}).get(sid)) if kind == "skill" else 0,
            gear, tools, -1 if _hurt(p) else 0)


def weapon_at_hand(p):
    """-> (weapon in the hand or None, the skill it needs)."""
    name = (p.get("equipped") or {}).get("weapon")
    w = _find_item(p, str(name)) if name else None
    return w, (w or {}).get("skill") or "Melee"


def chance(p, name, dv):
    """How likely a check succeeds -> (skill or attribute, 0-1). "attack" = with the weapon at hand."""
    kind, sid = resolve(weapon_at_hand(p)[1] if name == "attack" else name)
    _, attr, lvl, gear, _, hurt = boni(p, kind, sid)
    need = dv - attr - lvl - gear - hurt
    return sid, sum(a == b == 6 or a + b > 2 and a + b >= need for a in range(1, 7) for b in range(1, 7)) / 36


def option_check(text):
    """'Hacking 13' at the end of an option -> ["Hacking", 13], None if it names no skill."""
    words = re.sub(r"[^\w\s]+|\b(?:DV|SG|check|probe)\b", " ", text, flags=re.I).split()
    dv = next((int(w) for w in words if w.isdigit()), 13)
    names = [w for w in words if not w.isdigit()]
    for name in [" ".join(names)] + names:
        sid = "attack" if name.lower() in ("attack", "angriff", "angreifen") else resolve(name)[1]
        if sid:
            return [sid, min(20, max(8, dv))]
    return None


def check(name, dv=None, mod=0, quiet=False):
    state, p = _need_char()
    kind, sid = resolve(name)
    if not kind:
        print(f"Unknown skill or attribute '{name}'. Skills: {', '.join(load_skills())}. Attributes: {', '.join(STATS)}.")
        return None
    if _int(p.get("hp")) <= 0:
        print(f"{p.get('name')} is DOWN (0 HP) and cannot act. Heal first.")
        return None
    turn = rpgpaths.load_dict(rpgpaths.OPEN_TURN_PATH)
    if turn.get("rolled_for") == sid and not quiet:  # a second roll until it fits would make the chance on the button a lie
        print(f"ALREADY ROLLED for this action, this result counts: {turn.get('result')}")
        return None
    stat, attr, lvl, gear, tools, hurt = boni(p, kind, sid)
    d1, d2 = random.randint(1, 6), random.randint(1, 6)
    total = d1 + d2 + attr + lvl + gear + hurt + mod
    parts = [f"{stat} {attr:+d}"] + ([f"skill {lvl}"] if kind == "skill" else []) \
        + ([f"gear +{gear} ({', '.join(tools)})"] if gear else []) + (["badly hurt -1"] if hurt else []) \
        + ([f"mod {mod:+d}"] if mod else [])
    head = f"CHECK {sid} ({', '.join(parts)}): 2d6 [{d1}, {d2}] → {total}"
    crit = "crit" if d1 == d2 == 6 else "fumble" if d1 == d2 == 1 else None
    if crit == "crit":
        verdict, ok = "CRITICAL SUCCESS (double six): success with a bonus", True
    elif crit == "fumble":
        verdict, ok = "CRITICAL FAILURE (double one): fails with a complication", False
    elif dv is None:
        verdict, ok = DV_GUIDE, None
    elif total >= dv:
        verdict, ok = f"SUCCESS vs DV {dv} (+{total - dv})", True
    else:
        verdict, ok = f"FAILURE vs DV {dv} ({total - dv}): fail forward – it goes wrong or succeeds at a cost", False
    if not quiet:
        remember_roll({"on": sid, "dice": [d1, d2], "stat": stat, "attr": attr, "level": lvl, "gear": [gear, ", ".join(map(str, tools))],
                       "hurt": hurt, "mod": mod, "total": total, "dv": dv, "ok": ok, "crit": crit})
        print(f"{head} → {verdict}\nThe screen shows the player this roll by itself: tell only what happens, no numbers in the scene.")
    return ok, total, crit


def remember_roll(entry):
    """What was rolled belongs to the scene of this turn: the screen shows it above the text, the voices never read it."""
    turn, last = (rpgpaths.load_json(f) for f in (rpgpaths.OPEN_TURN_PATH, rpgpaths.LATEST_SCENE_PATH))
    if isinstance(turn, dict):
        rpgpaths.save_json(rpgpaths.OPEN_TURN_PATH, turn | {"rolls": (turn.get("rolls") or []) + [entry]})
    elif isinstance(last, dict):  # rolled outside of a turn: kept for the next scene
        rpgpaths.save_json(rpgpaths.LATEST_SCENE_PATH, last | {"late_rolls": (last.get("late_rolls") or []) + [entry]})


# --------------------------------------------------------------------------
# Combat and health
# --------------------------------------------------------------------------
def _find_item(p, name):
    key = name.strip().lower()
    items = [it for it in p.get("inventory") or [] if isinstance(it, dict)]
    exact = [it for it in items if str(it.get("name", "")).lower() == key]
    if exact:
        return exact[0]
    part = [it for it in items if key in str(it.get("name", "")).lower()]
    return part[0] if len(part) == 1 else None


def attack(weapon=None, dv=13):
    state, p = _need_char()
    w = _find_item(p, weapon) if weapon else weapon_at_hand(p)[0]
    if weapon and not w:
        print(f"No weapon '{weapon}' in the inventory.")
        return
    skill = (w or {}).get("skill") or "Melee"
    dmg = (w or {}).get("damage") or "1d3"
    res = check(skill, dv)
    if not res:
        return
    ok, _, crit = res
    if ok:
        total, txt = roll(dmg)
        extra = ""
        if crit == "crit":
            bonus, btxt = roll("1d6")
            extra = f" + critical {btxt} = {total + bonus}"
            total += bonus
        remember_roll({"hit": (w or {}).get("name") or "", "damage": total})
        print(f"HIT with {(w or {}).get('name', 'bare hands')}: damage {txt}{extra}. Describe the effect on the target "
              "(a normal enemy drops after about 2 hits, a tough one after 3-4).")
    else:
        print(f"MISS with {(w or {}).get('name', 'bare hands')}.")


def damage(spec, ap=False):
    state, p = _need_char()
    raw, txt = roll(spec)
    armor = 0 if ap else _int(p.get("armor"))
    taken = max(0, raw - armor)
    p["hp"] = max(0, _int(p.get("hp")) - taken)
    conds = p.setdefault("conditions", [])
    down = i18n.t("cond_down")
    msg = f"DAMAGE {txt}" + (f" − armor {armor} = {taken}" if armor else " (armor ignored)" if ap else "") \
        + f" → HP {p['hp']}/{p.get('max_hp')}"
    if p["hp"] == 0:
        if down not in conds:
            conds.append(down)
        msg += (". DOWN: out of action. Not dead: someone can save, capture or rob them. Death only if the "
                "situation is truly lethal and nobody helps.")
    elif _hurt(p):
        msg += ". Badly hurt: -1 on all checks."
    save_state(state)
    print(msg)


def heal(spec, times=1):
    state, p = _need_char()
    rolls = [roll(spec) for _ in range(times)]
    amount, txt = sum(r[0] for r in rolls), " + ".join(r[1] for r in rolls)
    before = _int(p.get("hp"))
    p["hp"] = min(_int(p.get("max_hp")), before + max(0, amount))
    if p["hp"] > 0:
        down = i18n.t("cond_down")
        p["conditions"] = [c for c in p.get("conditions") or [] if c != down]
    save_state(state)
    print(f"HEAL {txt} → HP {before} → {p['hp']}/{p.get('max_hp')}")


def luck(arg=None):
    state, p = _need_char()
    lk = p.setdefault("luck", {"cur": LUCK_MAX, "max": LUCK_MAX})
    if arg in ("rest", "voll", "refill"):
        lk["cur"] = lk.get("max", LUCK_MAX)
        save_state(state)
        print(f"Luck refilled: {lk['cur']}/{lk['max']}")
        return
    if _int(lk.get("cur")) <= 0:
        print("No luck left. Luck refills after a long rest.")
        return
    lk["cur"] = _int(lk["cur"]) - 1
    save_state(state)
    turn = rpgpaths.load_dict(rpgpaths.OPEN_TURN_PATH)
    if turn.pop("rolled_for", None):  # the roll of a button may be repeated now
        turn.pop("result", None)
        rpgpaths.save_json(rpgpaths.OPEN_TURN_PATH, turn)
    print(f"Luck spent ({lk['cur']}/{lk.get('max', LUCK_MAX)} left): reroll the last check.")


# --------------------------------------------------------------------------
# Money, items, quests, contacts, progress
# --------------------------------------------------------------------------
def credits(delta):
    state, p = _need_char()
    d = _int(delta, None)
    if d is None:
        print(f"'{delta}' is not an amount. Use e.g. credits +200 or credits -50. Nothing changed.")
        return
    have = _int(p.get("credits"))
    if have + d < 0:
        print(f"NOT ENOUGH CREDITS: has {have} Cr, needs {-d} Cr. Nothing changed.")
        return
    p["credits"] = have + d
    save_state(state)
    print(f"CREDITS {have} {d:+d} = {p['credits']} Cr")


MELEE_WORDS = re.compile(r"katana|messer|knife|blade|klinge|schwert|sword|machete|dolch|dagger|schläger|baton|"
                         r"schlagstock|hammer|\b(?:axe|axt|bat|club|staff|fist|faust|spear|speer|whip)\b", re.I)


def _weapon_skill(name, kw):
    """--skill wins, then the type ('melee'), then the name; everything else shoots."""
    kind, sid = resolve(kw["skill"]) if kw.get("skill") else (None, None)
    if kind == "skill":
        return sid
    return "Melee" if "melee" in kw.get("type", "").lower() or MELEE_WORDS.search(name) else "Shooting"


def _opts(args):
    """['Stim', '2', '--heal', '1d6'] -> (positional, {heal: 1d6})."""
    pos, kw, i = [], {}, 0
    while i < len(args):
        if args[i].startswith("--") and i + 1 < len(args):
            kw[args[i][2:]] = args[i + 1]
            i += 2
        else:
            pos.append(args[i])
            i += 1
    return pos, kw


def item(args):
    state, p = _need_char()
    if not args:
        print("item add|use|remove \"<name>\" [qty] …")
        return
    op, rest = args[0], args[1:]
    pos, kw = _opts(rest)
    if not pos:
        print("Item name missing.")
        return
    qty = max(1, int(pos.pop())) if len(pos) > 1 and pos[-1].isdigit() else 1
    name = " ".join(pos)  # a name of several words may come without quotes
    inv = p.setdefault("inventory", [])
    it = _find_item(p, name)
    if op == "add":
        same = next((x for x in inv if isinstance(x, dict) and str(x.get("name", "")).lower() == name.lower()), None)
        if same:  # exact name only: "Stim" must not stack onto "Stimpack"
            same["qty"] = _int(same.get("qty"), 1) + qty
            save_state(state)
            print(f"ITEM +{qty} {same['name']} (now {same['qty']})")
            return
        for k in ("damage", "heal"):
            if k in kw:
                parse_dice(kw[k])  # refuse now, not in the middle of a fight
        new = {"name": name, "type": kw.get("type", "consumable" if "heal" in kw else "gear")}
        for k in ("damage", "heal", "effect"):
            if k in kw:
                new[k] = kw[k]
        if "armor" in kw:
            new["armor"] = _int(kw["armor"])
            new["type"] = "armor"
        if "damage" in kw:
            new["type"] = "weapon"
            new["skill"] = _weapon_skill(name, kw)
        if "bonus" in kw and ":" in kw["bonus"]:
            sk, b = kw["bonus"].split(":", 1)
            kind, sid = resolve(sk)
            if kind == "skill":
                new["bonus"] = {sid: _int(b, 1)}
        if "value" in kw:
            new["value"] = _int(kw["value"])
        if qty > 1 or new["type"] == "consumable":
            new["qty"] = qty
        inv.append(new)
        save_state(state)
        print(f"ITEM ADDED: {name}" + (f" x{qty}" if qty > 1 else "")
              + f" ({new['type']}" + (f", rolls {new['skill']}; change with --skill" if "skill" in new else "") + ")")
        return
    if not it:
        print(f"'{name}' is not in the inventory. Nothing changed. Inventory: "
              + (", ".join(str(x.get('name')) for x in inv if isinstance(x, dict)) or "empty"))
        return
    have = max(1, _int(it.get("qty"), 1))
    if op in ("use", "remove") and qty > have and not (op == "use" and it.get("type") != "consumable"):
        print(f"NOT ENOUGH: only {have}x {it['name']}, not {qty}. Nothing changed.")
        return
    if op == "use":
        if it.get("type") != "consumable":
            print(f"'{it['name']}' is not used up ({it.get('type')}). Just narrate using it.")
            return
        if it.get("heal"):
            parse_dice(it["heal"])  # unreadable value: refuse before the item is gone
        it["qty"] = have - qty
        if it["qty"] <= 0:
            inv.remove(it)
        save_state(state)
        print(f"USED {it['name']}" + (f" x{qty}" if qty > 1 else "") + f" ({it['qty']} left)")
        if it.get("heal"):
            heal(it["heal"], qty)
        return
    if op == "remove":
        if have > qty:
            it["qty"] = have - qty
        else:
            inv.remove(it)
            eq = p.get("equipped") or {}
            for slot in ("weapon", "armor"):
                if eq.get(slot) == it["name"]:
                    eq[slot] = None
                    if slot == "armor":
                        p["armor"] = 0
        save_state(state)
        print(f"ITEM REMOVED: {it['name']}" + (f" x{qty}" if qty > 1 else ""))
        return
    print(f"Unknown item operation '{op}'.")


def equip(name):
    state, p = _need_char()
    it = _find_item(p, name)
    if not it:
        print(f"'{name}' is not in the inventory.")
        return
    eq = p.setdefault("equipped", {"weapon": None, "armor": None})
    if it.get("type") == "weapon":
        eq["weapon"] = it["name"]
    elif it.get("type") == "armor":
        eq["armor"] = it["name"]
        p["armor"] = _int(it.get("armor"))
    else:
        print(f"'{it['name']}' can't be equipped (only weapons and armor).")
        return
    save_state(state)
    print(f"EQUIPPED: {it['name']}" + (f" (armor {p['armor']})" if it.get("type") == "armor" else ""))


def quest(args):
    state = _need_state()
    if len(args) < 2:
        print('quest add "<title>" ["notes"] | done|fail "<title>" | note "<title>" "<notes>"')
        return
    op, title, notes = args[0], args[1], args[2] if len(args) > 2 else ""
    if len(args) > 3:  # a title of several words without quotes
        title, notes = " ".join(args[1:]), ""
    qs = state.setdefault("quests", [])
    found = next((q for q in qs if isinstance(q, dict) and str(q.get("title", "")).lower() == title.lower()), None)
    if not found and op != "add":  # unique part of the title is enough
        part = [q for q in qs if isinstance(q, dict) and title.lower() in str(q.get("title", "")).lower()]
        found = part[0] if len(part) == 1 else None
    if op == "add":
        if found:
            print(f"Quest already exists: {found['title']}")
            return
        qs.append({"title": title, "notes": notes, "status": "active"})
        msg = f"QUEST ADDED: {title}"
    elif not found:
        print(f"No quest '{title}'. Active: " + ", ".join(q.get("title", "?") for q in qs if isinstance(q, dict)))
        return
    elif op in ("done", "fail"):
        found["status"] = "done" if op == "done" else "failed"
        msg = f"QUEST {found['status'].upper()}: {found['title']}" + (
            ". Reward XP: xp 1 (2 for a big one)." if op == "done" else "")
    elif op == "note":
        found["notes"] = notes
        msg = f"QUEST NOTE: {found['title']}"
    else:
        print(f"Unknown quest operation '{op}'.")
        return
    save_state(state)
    print(msg)


def contact(name, note):
    """NPCs the player met, so the GM remembers who they are and what they want."""
    state = _need_state()
    state.setdefault("contacts", {})[name] = note
    save_state(state)
    print(f"CONTACT: {name} – {note}")


def condition(args):
    """Wounds and trouble that last ('broken arm', 'marked by Kurogane'). The status line always shows them."""
    state, p = _need_char()
    op, what = (args[0], " ".join(args[1:])) if args[0] in ("add", "remove") else ("add", " ".join(args))
    conds = p.setdefault("conditions", [])
    hits = [c for c in conds if what.lower() == str(c).lower()] or [c for c in conds if what and what.lower() in str(c).lower()]
    if op == "add" and what and not hits:
        conds.append(what)
    elif op == "remove" and hits:
        conds.remove(hits[0])
    else:
        print(f"CONDITION unchanged. Now: {', '.join(map(str, conds)) or 'none'}")
        return
    save_state(state)
    print(f"CONDITION {op.upper()}: {what}. Now: {', '.join(map(str, conds)) or 'none'}")


def xp(amount):
    state, p = _need_char()
    n = _int(amount, 0)
    if n < 1:
        print(f"'{amount}' is not an XP reward. Use e.g. xp 1. Skills are bought with upgrade \"<skill>\". Nothing changed.")
        return
    p["xp"] = _int(p.get("xp")) + n
    save_state(state)
    print(f"XP +{n} → {p['xp']}")


def upgrade(name):
    state, p = _need_char()
    kind, sid = resolve(name)
    if kind != "skill":
        print(f"Unknown skill '{name}'. Skills: {', '.join(load_skills())}.")
        return
    cur = _int((p.get("skills") or {}).get(sid))
    if cur >= SKILL_MAX:
        print(f"{sid} is already at the maximum ({SKILL_MAX}).")
        return
    cost = cur + 1
    if _int(p.get("xp")) < cost:
        print(f"Not enough XP: {sid} {cur} → {cur + 1} costs {cost} XP, has {_int(p.get('xp'))}.")
        return
    p.setdefault("skills", {})[sid] = cur + 1
    p["xp"] = _int(p.get("xp")) - cost
    save_state(state)
    print(f"UPGRADE {sid} {cur} → {cur + 1} (-{cost} XP, {p['xp']} left)")


def status(most=None):
    """Everything the GM needs for the next scene in a few lines; hands over waiting events once.
    most = only the newest entries per list and no endless ones, so that a long game costs no more than a short one."""
    state = _need_state()
    if not rpgpaths.has_character(state):
        print("NO CHARACTER YET, no game is running.")
        return

    def short(entry, n=250):
        return entry if not most or len(entry) <= n else entry[:n - 1] + "…"

    def newest(entries, sep):
        entries = list(entries)
        left = len(entries) - most if most else 0
        return (sep.join(map(short, entries[-most:] if most else entries)) or "–") + (
            f" (+{left} older)" if left > 0 else "")

    p = state.get("player") or {}
    where = (state.get("location") or {}).get("name") if isinstance(state.get("location"), dict) else state.get("location")
    inv = newest((f"{i.get('name')}" + (f" x{i['qty']}" if i.get("qty", 1) != 1 else "")
                  for i in p.get("inventory") or [] if isinstance(i, dict)), ", ")
    quests = newest((f"{q.get('title')} ({q.get('notes', '')})" for q in state.get("quests") or []
                     if isinstance(q, dict) and q.get("status") == "active"), "; ")
    contacts = newest((f"{k}: {v}" for k, v in (state.get("contacts") or {}).items()), "; ")
    print(f"{p.get('name')} ({p.get('role')}) at {where}, {state.get('world_time') or 'tick ' + str(state.get('world_tick', 0))}. "
          f"HP {p.get('hp')}/{p.get('max_hp')}, armor {p.get('armor', 0)}, {p.get('credits', 0)} Cr, "
          f"luck {(p.get('luck') or {}).get('cur', 0)}, XP {p.get('xp', 0)}"
          + (f", conditions: {short(', '.join(map(str, p['conditions'])))}" if p.get("conditions") else "") + "."
          + (f" Looks: {short(str(p['look']), 120)}." if p.get("look") else ""))
    print(f"Gear: {inv}. Active quests: {quests}. Contacts: {contacts}.")
    events = state.get("pending_events") or []
    if events:
        print("WAITING EVENTS (weave them into this scene; they are now cleared): "
              + " | ".join(short(str(e), 200) for e in events[-MAX_WAITING:]))
        state["pending_events"] = []
        save_state(state)
    if state.get("paused"):
        print("Game is PAUSED (a new action of the player ends it).")


MAX_WAITING = 20


def add_event(text):
    """An event waits until the player's next turn (shown on the screen, handed over by `status`)."""
    state = _need_state()
    state["pending_events"] = ((state.get("pending_events") or []) + [text.strip()])[-MAX_WAITING:]
    save_state(state)
    print(f"EVENT WAITING: {text.strip()}")


def scene_format():
    """How a scene is written -> (the lines, what they mean): the game master's whole answer."""
    known, unknown = places(load_state() or {})
    looks = ("\nSomeone speaks for the first time: add the line LOOK: <Name>=<how they look, in English>, for the portrait."
             if rpgpaths.load_dict(rpgpaths.SETTINGS_PATH).get("images_enabled") else "")
    return f"""[Narrator]: <what happens, 2-3 short paragraphs in {i18n.name(i18n.current())}>
[<Name>|<m or f>|<tone>]: "<spoken line>"
AT: <where the player is at the end of this scene>
ACTIONS: <option, 2-6 words> | <option that could fail> [<skill> <DV>] | <option>
DO: <what this scene changes>
LOG: <one sentence>""", f"""[<skill> <DV>] behind every option that could fail, e.g. [Hacking 13]: the player sees the chance on the button, the script rolls when it is pressed. DV 10 easy, 13 normal, 15 hard, 18 very hard. Skills: {", ".join(load_skills())}; a fight: [attack 13].
AT = {" or ".join(known) or "the name of the place"}, copied exactly, if the player is there at the end{f"; not found yet, only if the story leads there: {' or '.join(unknown)}" if unknown else ""}. Anywhere else: a short name of your own. Only AT moves the player, on the map and in the status line.
DO = engine commands separated by |, e.g. damage 1d6 | credits -50 | item add "Keycard" | quest add "<title>" "<goal>" | quest done "<title>" | contact "<name>" "<who, what they want>" | condition add "<wound or trouble>" | xp 1
Only DO is remembered: a wound, money, an item, a job or a new person that stands only in the text is lost. Nothing changed: leave DO out.{looks}"""


def last_log(n):
    """The newest entries of the story log."""
    try:
        with open(rpgpaths.LOG_PATH, encoding="utf-8") as f:
            return [ln.strip() for ln in f if ln.startswith("- ")][-n:]
    except (OSError, UnicodeDecodeError):
        return []


def recap():
    """The story so far, from the files: the GM remembers nothing between two requests."""
    lines = [ln[:200] for ln in last_log(6)]
    scene = str(rpgpaths.load_dict(rpgpaths.LATEST_SCENE_PATH).get("text") or "").replace("\n\n", "\n")
    if lines or scene:
        print("STORY SO FAR (already told, go on from here):")
        end = "… " + scene[-500:].split(" ", 1)[-1] if len(scene) > 500 else scene
        print("\n".join(lines + ([f"Last scene: {end}"] if scene else [])))


def act(args):
    """Start of every story turn: prints all the game master has to know. The same action again = its request failed: nothing
    is used up or rolled a second time."""
    state = _need_state()
    if not rpgpaths.has_character(state):
        return status()
    how = args[0] if args[:1] in (["--pick"], ["--use"]) else None  # a button of the last scene, an item, or typed text
    what = " ".join(args[1:] if how else args).strip()
    text = f"use {what}" if how == "--use" else what
    last = rpgpaths.load_dict(rpgpaths.OPEN_TURN_PATH)
    again = last.get("action") == text
    option = {} if again or how == "--use" else button(text, how == "--pick")  # typed in the same words: the same roll
    if not again:
        rpgpaths.save_json(rpgpaths.OPEN_TURN_PATH, {"action": text, "at": int(time.time()), "did": []})
    print(f"PLAYER ACTION: {text}")
    if state.get("paused"):  # whoever acts wants to play
        state["paused"] = False
        save_state(state)
    if how == "--use" and not again:
        print("Result, already in the save (leave it out of DO):")
        if booked(["item", "use", what]):
            remember_done(["item", "use", what])
    elif how == "--use":
        print("The item is used up already (leave it out of DO).")
    result = last.get("result") if again else roll_for(option) if option.get("check") else ""
    recap()
    status(most=12)
    if result:
        print(f"ROLLED for this action: {result}")


def button(text, loose):
    """The option of the last scene the player took (loose = quotes or dots may differ) or {}."""
    import difflib
    def plain(x): return re.sub(r"\W+", "", str(x)).lower()
    options = {plain(a.get("label")): a for a in rpgpaths.load_dict(rpgpaths.LATEST_SCENE_PATH).get("actions") or [] if isinstance(a, dict)}
    best = difflib.get_close_matches(plain(text), options, 1, 0.75 if loose else 1.0)
    return options[best[0]] if best and plain(text) else {}


def roll_for(option):
    """The button named its check, so it is rolled before the game master writes a word -> the result."""
    name, dv = option["check"]
    if name == weapon_at_hand(_need_char()[1])[1]:  # [Shooting 13] with a gun in the hand: the damage belongs to it
        name = "attack"
    with contextlib.redirect_stdout(io.StringIO()) as out:
        attack(dv=dv) if name == "attack" else check(name, dv)
    result, turn = " ".join(out.getvalue().split()), rpgpaths.load_dict(rpgpaths.OPEN_TURN_PATH)
    if turn.get("rolls"):
        rpgpaths.save_json(rpgpaths.OPEN_TURN_PATH, turn | {"result": result, "rolled_for": turn["rolls"][0]["on"]})
    return result


def remember_done(args):
    """A change made by a command of its own: the DO line of the same turn must not book it a second time."""
    key = " ".join(args).lower()
    turn, last = (rpgpaths.load_json(f) for f in (rpgpaths.OPEN_TURN_PATH, rpgpaths.LATEST_SCENE_PATH))
    if isinstance(turn, dict):
        rpgpaths.save_json(rpgpaths.OPEN_TURN_PATH, turn | {"did": (turn.get("did") or []) + [key]})
    elif isinstance(last, dict):  # added to the last scene, or the GM skipped `act`: then the next scene ("late")
        rpgpaths.save_json(rpgpaths.LATEST_SCENE_PATH, last | {k: (last.get(k) or []) + [key] for k in ("did", "late")})


DO_COMMANDS = ("damage", "heal", "credits", "item", "equip", "quest", "contact", "condition", "xp", "luck", "discover", "at")


PLACEHOLDER = re.compile(r"<[^<>]+>")  # "<what this scene changes>": copied from the template


def parse_do(line):
    """'damage 1d6 | quest add "Find V" "before dawn"' -> [["damage", "1d6"], ["quest", "add", "Find V", "before dawn"]].
    Quotes of every style hold a text together, an apostrophe inside a word does not open one."""
    line = re.sub(r"[“”„‟«»]", '"', line)
    parts = re.split(r'[|;](?=(?:[^"]*"[^"]*")*[^"]*$)', line) if line.count('"') % 2 == 0 else line.split("|")
    out = []
    for part in parts:
        part = part.strip().strip("`").strip()
        words = [a or b or c for a, b, c in
                 re.findall(r"""\"([^"]*)\"|(?<!\S)'([^']*)'(?!\S)|([^\s"]+)""", part + '"' * (part.count('"') % 2))]
        while words and (words[0] == "python3" or words[0].endswith("engine.py")):
            words.pop(0)
        if words and not PLACEHOLDER.search(part) and words[0].lower() not in ("none", "nothing", "nichts", "-", "–"):
            out.append([words[0].lower().rstrip(":")] + words[1:])
    return out


def do(lines, done=()):
    """The DO lines of a scene -> (everything booked in this turn, what to tell the player if money was missing).
    done = booked by an earlier call: each of those covers one equal entry here, so a repeated call books nothing
    twice, but two hits in one line count twice. A change that fails is reported and never stops the turn."""
    did, covered, unpaid = list(done), list(done), ""
    # money first: the GM writes "item add … | credits -800" before anyone has looked into the purse
    for args in sorted((a for line in lines for a in parse_do(line)), key=lambda a: a[0] != "credits"):
        m = re.match(r"([+−-])(\d+)", args[1]) if args[0] == "hp" and args[1:] else None
        if m:  # models like to write "hp -3"
            args = ["heal", m.group(2)] if m.group(1) == "+" else ["damage", m.group(2), "--ap"]
        key = " ".join(args).lower()
        if args[0] not in DO_COMMANDS:
            print(f"DO skipped '{' '.join(args)}'. Possible: {', '.join(DO_COMMANDS)}.")
        elif key in covered:
            covered.remove(key)
            print(f"DO skipped '{key}': already done in this turn.")
        elif unpaid and args[:2] == ["item", "add"]:
            print(f"DO skipped '{key}': not paid, so not handed over. The screen tells the player.")
        else:
            out, ok = io.StringIO(), False
            try:
                with contextlib.redirect_stdout(out):
                    ok = booked(args) or args[0] == "condition"  # unchanged = it was like that already
                print(out.getvalue().strip()[:200])
            except (Exception, SystemExit) as e:
                print(f"DO failed '{key}': {e}")
            if ok:
                did.append(key)
            elif args[0] == "credits" and _int(" ".join(args[1:]), 0) < 0:
                unpaid = i18n.t("unpaid", have=_int(_need_char()[1].get("credits")))
    return did, unpaid


def log(text):
    state = load_state() or {}
    when = state.get("world_time") or f"tick {state.get('world_tick', 0)}"
    with open(rpgpaths.LOG_PATH, "a", encoding="utf-8") as f:
        f.write(f"- [{when}] {text.strip()}\n")


def set_pause(mode):
    state = _need_state()
    state["paused"] = (not state.get("paused", False)) if mode == "toggle" else (mode == "pause")
    save_state(state)
    print("paused" if state["paused"] else "running")


# --------------------------------------------------------------------------
# Map (fog of war) and places
# --------------------------------------------------------------------------
def short_name(node):
    """'Bar 'Datenfluss' – Sektor 3' -> "Bar 'Datenfluss'" (as on the map)."""
    return str(node.get("name") or node.get("id") or "?").split(" – ")[0]


def find_node(state, ref):
    """A place by id, name or whole words only its name has; "Kiosk 24/7, back room" is the kiosk. Quotes don't count."""
    def plain(s):
        return " " + re.sub(r"[\W_]+", " ", str(s or "").lower()).strip() + " "
    ref, nodes = plain(ref), [n for n in (state.get("map") or {}).get("nodes") or [] if isinstance(n, dict)]
    if not ref.strip():
        return None
    for hits in ([n for n in nodes if ref in (plain(n.get("id")), plain(n.get("name")))],
                 [n for n in nodes if ref in plain(short_name(n))],
                 [n for n in nodes if ref.startswith(plain(short_name(n)))]):
        if hits:
            return hits[0] if len(hits) == 1 else None
    return None


def discover(ref):
    state = _need_state()
    node = find_node(state, ref)
    if not node:
        print(f"Place '{ref}' is not on the map. New place? Add it to map.nodes in state.json "
              f"(id, name in the game language, type, x 0-100, y 0-100, danger, discovered) and connect it in map.edges.")
        return
    if node.get("discovered"):
        print(f"'{node['name']}' is already discovered.")
        return
    node["discovered"] = True
    save_state(state)
    print(f"Discovered: {node['name']}")


TICK_MINUTES = 30


def advance(state, ticks):
    """Move the world clock: world_tick and the readable world_time ('2089-11-14 08:00' or 'Day 1, 08:00')."""
    state["world_tick"] = _int(state.get("world_tick")) + ticks
    when = str(state.get("world_time") or "")
    delta = datetime.timedelta(minutes=ticks * TICK_MINUTES)
    try:
        state["world_time"] = (datetime.datetime.strptime(when, "%Y-%m-%d %H:%M") + delta).strftime("%Y-%m-%d %H:%M")
        return
    except (ValueError, OverflowError):
        pass
    m = re.fullmatch(r"(\D*)(\d+)(\D+)(\d{1,2}):(\d{2})", when)
    if m:
        total = (int(m.group(2)) * 24 + int(m.group(4))) * 60 + int(m.group(5)) + ticks * TICK_MINUTES
        state["world_time"] = f"{m.group(1)}{total // 1440}{m.group(3)}{total % 1440 // 60:02d}:{total % 60:02d}"


def at(place):
    """Where the player is at the end of a scene (the AT line of turn.py). A place of the map moves the circle there, is
    known from now on and costs the time of the way; everything else is a spot near it and only changes the name."""
    state = _need_state()
    place = re.sub(r"\s+", " ", place).strip(' ."')[:60]
    old = state["location"] if isinstance(state.get("location"), dict) else {"name": state.get("location")}
    node, here = find_node(state, place), mapview.map_data(state)[2]
    if not place or PLACEHOLDER.search(place) or (node["name"] if node else place) == old.get("name"):
        return
    cost, ticks = 1 if (state.get("player") or {}).get("vehicles") else 2, 0
    if not node:
        state["location"] = old | {"name": place}
        ticks = 0 if mapview.has_map(state) else cost
    else:
        node["discovered"] = node["visited"] = True
        if node["id"] != here:
            ticks = cost * (len(mapview.route(state, here, node["id"]) or [0, 0]) - 1)
        state["location"] = {"name": node["name"], "node": node["id"], "danger_level": _int(node.get("danger"), 1), "notes": ""}
    advance(state, ticks)
    save_state(state)
    print(f"NOW AT: {state['location']['name']}" + (f" (+{ticks} ticks)" if ticks else ""))


def places(state):
    """For the AT line: the places the player knows, and those only the story can lead to."""
    nodes, edges, _ = mapview.map_data(state)
    hint, short = mapview.hinted(nodes, edges), [short_name(n) for n in nodes]
    name = lambda n: short_name(n) if short.count(short_name(n)) == 1 else n["name"]  # noqa: E731
    return [name(n) for n in nodes if n.get("discovered")][:15], [name(n) for n in nodes if n["id"] in hint][:8]


# --------------------------------------------------------------------------
# Character creation (form: hud.creation_form)
# --------------------------------------------------------------------------
def gender_from(value):
    v = str(value or "").strip().lower()
    if v in GENDERS:
        return GENDERS[v]
    for code in i18n.available():  # "masculino" etc. from installed packs
        if v == i18n.t("male", code).lower():
            return "male"
        if v == i18n.t("female", code).lower():
            return "female"
    return None


def load_roles():
    return {k: v for k, v in (rpgpaths.load_json(ROLES_PATH, {}) or {}).items() if not k.startswith("_")}


def parse_form(raw):
    """The answer of the form: a JSON object {"cc_name": …, "cc_BODY": "2", …} -> the same with texts only."""
    try:
        form = json.loads(raw)
    except ValueError:
        form = {}
    return {str(k): str(v) for k, v in form.items() if v is not None} if isinstance(form, dict) else {}


def balance_stats(stats, total=STAT_POINTS, lo=STAT_MIN, hi=STAT_MAX):
    """Sliders don't limit each other, so the sum is fixed here: the points above the
    minimum are scaled to fit, keeping the player's priorities (all maxed -> evenly spread)."""
    keys = list(stats)
    pool = total - lo * len(keys)
    want = {k: max(0, min(hi, stats[k]) - lo) for k in keys}
    cap = hi - lo
    if sum(want.values()) == 0:
        want = {k: 1 for k in keys}
    share, fixed, free, left = {}, {}, dict(want), pool
    while free:  # water-filling: scale, pin stats that hit the cap, repeat with the rest
        scale = left / sum(free.values()) if sum(free.values()) else 0
        over = [k for k in free if free[k] * scale >= cap]
        if not over:
            share.update({k: free[k] * scale for k in free})
            break
        for k in over:
            fixed[k] = cap
            left -= cap
            free.pop(k)
    share.update(fixed)
    base = {k: int(share.get(k, 0)) for k in keys}
    rest = pool - sum(base.values())
    order = sorted(keys, key=lambda k: (share.get(k, 0) - base[k], want[k]), reverse=True)
    while rest > 0 and any(base[k] < cap for k in keys):  # more than one round if most sliders are at the minimum
        for k in order:
            if rest > 0 and base[k] < cap:
                base[k] += 1
                rest -= 1
    return {k: lo + base[k] for k in keys}


def validate_form(f):
    errors = []
    name = f.get("cc_name", "").strip()
    if not name:
        errors.append(i18n.t("err_name"))
    if gender_from(f.get("cc_gender")) is None:
        errors.append(i18n.t("err_gender"))
    role = f.get("cc_role", "").split(" – ")[0].strip()
    if role not in load_roles():
        errors.append(i18n.t("err_role"))
    stats = {}
    for k in STATS:
        v = _int(f.get("cc_" + k), STAT_START[k])
        if not STAT_MIN <= v <= STAT_MAX:
            errors.append(i18n.t("err_stat", stat=k, v=v))
        stats[k] = v
    return errors, name, role, stats


def create_character(raw):
    state = _need_state()
    if rpgpaths.has_character(state):  # a form that was still open in another tab must not wipe the game
        print(f"NOT CREATED: {(state.get('player') or {}).get('name', 'the character')} already exists, nothing changed.")
        return
    form = parse_form(raw)
    errors, name, role, stats = validate_form(form)
    if errors:
        rpgpaths.save_json(DRAFT_PATH, {"values": form, "errors": errors})
        print("NOT CREATED: " + " ".join(errors))  # the form comes back with the values
        return
    lang = i18n.current(state) or "en"
    pack = load_roles()[role]
    stats = balance_stats(stats)
    inventory, vehicles, weapon, armor_item = [], [], None, None
    for g in pack.get("gear", []):
        it = {"name": loc(g["name"], lang), "type": g["kind"], "effect": loc(g["effect"], lang), "value": g["value"]}
        for k in ("damage", "skill", "armor", "heal", "bonus", "qty"):
            if k in g:
                it[k] = g[k]
        if g["kind"] == "vehicle":
            vehicles.append(it["name"])
            continue
        inventory.append(it)
        if g["kind"] == "weapon" and not weapon:
            weapon = it["name"]
        if g["kind"] == "armor" and not armor_item:
            armor_item = it
    look = form.get("cc_look", "").strip()
    max_hp = 10 + 2 * stats["BODY"]
    p = {
        "name": name, "handle": form.get("cc_handle", "").strip() or name, "role": role,
        "gender": gender_from(form["cc_gender"]), "look": look, "stats": stats,
        "skills": dict(pack["skills"]), "hp": max_hp, "max_hp": max_hp,
        "armor": _int((armor_item or {}).get("armor")), "luck": {"cur": LUCK_MAX, "max": LUCK_MAX},
        "credits": pack.get("credits", 300), "xp": 0, "inventory": inventory,
        "equipped": {"weapon": weapon, "armor": (armor_item or {}).get("name")},
        "cyberware": [{"name": loc(c["name"], lang), "effect": loc(c["effect"], lang)} for c in pack.get("cyberware", [])],
        "conditions": [],
    }
    if vehicles:
        p["vehicles"] = vehicles
    state["player"] = p
    state["ruleset"] = RULESET
    state["character_created"] = True
    state["paused"] = False
    state.setdefault("language", lang)
    save_state(state)
    if look:  # portrait description for the picture library (hud.py)
        vpath = os.path.join(rpgpaths.SAVE_DIR, "visuals.json")
        vis = rpgpaths.load_json(vpath, {}) or {}
        import hud
        key = hud.subject_key(name)
        vis.setdefault("characters", {})[key] = {"name": name, "look": look}
        vis.setdefault("locations", {})
        rpgpaths.save_json(vpath, vis)
    if os.path.exists(DRAFT_PATH):
        os.remove(DRAFT_PATH)
    print(f"CREATED: {name} \"{p['handle']}\" – {role}, {p['gender']}. HP {max_hp}, armor {p['armor']}, "
          f"{p['credits']} Cr, gear: {', '.join(x['name'] for x in inventory) or '–'}"
          f"{', vehicle: ' + ', '.join(vehicles) if vehicles else ''}.")


def _pristine(state, template):
    """Nobody has edited this world yet (apart from the language): it may be replaced by the translated template."""
    import glob
    skip = ("language", "template", "world_tick")
    mine = {k: v for k, v in state.items() if k not in skip}
    return any(mine == {k: v for k, v in (rpgpaths.load_json(f, {}) or {}).items() if k not in skip}
               for f in glob.glob(os.path.join(rpgpaths.RPG_ROOT, "templates", template, "state*.json")))


def set_language(raw):
    """Game language. Before character creation the world is re-created in that language."""
    code = i18n.normalize(raw)
    if not code:
        print(f"Unknown language '{raw}'. Use a name (English, Deutsch, Español …) or a code (en, de, es …).")
        return
    state = load_checked() or {}
    running = rpgpaths.has_character(state)
    template = state.get("template") or "neon_ash"
    if not running and (template == "neon_ash" or _pristine(state, template)):
        rpgpaths.ensure_save_dir(template, code, overwrite=True)
        state = load_state()
        state["template"] = template
    state["language"] = code
    save_state(state)
    i18n._cache.clear()
    print(f"LANGUAGE: {i18n.name(code)} ({code})" + ("" if i18n.has_pack(code) else ", buttons and menus stay English"))


GAME_FILES = ("state.json", "log.md", "visuals.json", "characters.json", "latest_scene.json", "history.jsonl",
              "creation_draft.json", "open_turn.json", "images", "backups")


def new_game(template=None):
    """Archive everything that belongs to the current game and start a fresh one.
    Kept: settings (API keys), offline voices, language packs, the voice catalog."""
    old = load_state() or {}
    if not template and not old.get("language") and old.get("character_created") is False \
            and _pristine(old, old.get("template") or "neon_ash"):
        print("NEW GAME is already prepared, language not chosen yet.")
        return
    base = dest = os.path.join(rpgpaths.SAVE_DIR, "archive", time.strftime("%Y%m%d-%H%M%S"))
    n = 1
    while os.path.exists(dest):  # two new games within one second must not share (and overwrite) an archive
        n += 1
        dest = f"{base}-{n}"
    moved = []
    for name in GAME_FILES:
        src = os.path.join(rpgpaths.SAVE_DIR, name)
        if os.path.exists(src):
            os.makedirs(dest, exist_ok=True)
            shutil.move(src, os.path.join(dest, name))
            moved.append(name)
    template = template or old.get("template") or "neon_ash"
    rpgpaths.ensure_save_dir(template, "en", overwrite=True)
    save_state((load_state() or {}) | {"template": template})
    i18n._cache.clear()
    who = (old.get("player") or {}).get("name") if isinstance(old.get("player"), dict) else None
    print((f"OLD GAME ARCHIVED{' (' + who + ')' if who else ''}: {dest}\n" if moved else "")
          + "NEW GAME ready, language not chosen yet.")


# --------------------------------------------------------------------------
def main(args):
    try:
        if booked(args) and args[0].lower() in DO_COMMANDS:
            remember_done(args)
    except Incomplete:
        print(__doc__)
        return 2
    except BadDice as e:
        print(f"INVALID DICE: {e}")
    return 0


def _main(args):
    cmd = args[0].lower() if args else ""
    a = args[1:]
    if cmd == "newgame":
        new_game(a[0] if a else None)
    elif cmd in ("language", "create"):
        raw = " ".join(a) or sys.stdin.read().strip()
        (set_language if cmd == "language" else create_character)(raw)
    elif cmd == "check" and a:
        mods = [x for x in a[1:] if re.fullmatch(r"[+-]\d+", x)]  # a sign means modifier, never the DV
        nums = [x for x in a[1:] if re.fullmatch(r"(?i)(dv|sw)?\d+", x)]
        name = " ".join([a[0]] + [x for x in a[1:] if x not in nums + mods])
        if not resolve(name)[0]:
            name = a[0]
        check(name, _int(nums[0], None) if nums else None, sum(_int(x) for x in nums[1:2] + mods))
    elif cmd == "try" and a:
        option = {"check": option_check(" ".join(a))}
        print(f"ROLLED for this action: {roll_for(option)}" if option["check"] else "NOT ROLLED: no such skill")
    elif cmd == "attack":
        nums = [x for x in a if re.fullmatch(r"(?i)(dv|sw)?\d+", x)]
        words = [x for x in a if x not in nums]
        attack(" ".join(words) or None, _int(nums[0]) if nums else 13)
    elif cmd == "damage" and a:
        damage(" ".join(x for x in a if x != "--ap"), "--ap" in a)
    elif cmd == "heal" and a:
        heal(" ".join(a))
    elif cmd == "luck":
        luck(a[0] if a else None)
    elif cmd == "credits" and a:
        credits(" ".join(a))
    elif cmd == "item":
        item(a)
    elif cmd == "equip" and a:
        equip(" ".join(a))
    elif cmd == "quest":
        quest(a)
    elif cmd == "contact" and len(a) >= 2:
        contact(a[0], " ".join(a[1:]))
    elif cmd == "condition" and a:
        condition(a)
    elif cmd == "xp" and a:
        xp(a[0])
    elif cmd == "upgrade" and a:
        upgrade(" ".join(a))
    elif cmd == "status":
        status()
    elif cmd == "act":
        act(a)
    elif cmd == "event" and " ".join(a).strip():
        add_event(" ".join(a))
    elif cmd == "log" and a:
        log(" ".join(a))
        print("logged")
    elif cmd == "roll" and a:
        print(roll(" ".join(a))[1])
    elif cmd in ("pause", "unpause", "toggle"):
        set_pause(cmd)
    elif cmd == "discover" and a:
        discover(" ".join(a))
    elif cmd == "at" and a:
        at(" ".join(a))
    else:
        raise Incomplete("something is missing")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

"""The rules of Neon Ash Lite: every change of the game is a command, nobody edits state.json by hand.

    act "<what the player does>"       start of a turn: where things stand, for the game master's request (gm.py)
    act --pick "<option>"              the same for a button of the last scene; rolls by itself if the option has a chance
    act --use "<item>"                 the same, uses the item as well
    act --fight attack "<foe>" | cover | flee     the moves of a fight
    act --do <ability>                            an active ability as the action of a turn (abilities.py)
    act --law hold | slip | talk | bribe          what to do when a patrol has found something (police.py)
    act --witness talk | scare | pay | stop       what to do about somebody who has seen a crime (law.py)
    act --jail crack | slip | talk | bribe | sit  ways out of a cell (jail.py)
    act --say "<name>" "<words>"       the player speaks to somebody; typed words in quotes are the same
    try "<skill> <DV>"                 the roll the game master asks for after a typed action
    status                             where, health, money, gear, quests, contacts, events
    check <skill|attribute> [DV] [mod] 2d6 + attribute + skill + gear
    attack [weapon] [DV]               the player attacks: check + weapon damage, in a fight against the foe named last
    foe "<name>" weak|normal|tough|boss [how many] | foe gone "<name>" | foe hurt "<name>" <dice> | fight end
    damage <dice|n> [--ap]             the player is hit (armor absorbs, --ap ignores it)
    heal <dice|n> | rest | credits <+n|-n>
    luck                               switch: the next check rolls three dice, the best two count, and costs a point
    shop "<name>" <what it sells>      somebody to trade with, the script fills the shelves
    buy|sell "<item>" ["<shop>"] | haggle ["<shop>"]     the buttons of the shop page
    item add "<name>" [qty] [--type weapon|armor|consumable|tool|gear] [--damage 2d6 [--skill Melee]] [--armor 1]
                            [--heal 1d6] [--bonus Skill:1] [--effect "…"] [--value n]
                            [--slot head|body|hands|legs|feet] [--fragile water]
    item use|remove "<name>" [qty] | equip|unequip "<name>"     implants only where a ripperdoc is (ripperdoc.py)
    item pack|unpack "<name>"          into a waterproof bag and out again; a roll with it takes it out as well
    weather rain|storm|snow|fog|clear  two scenes out in the wet: electronics get wet, 1 less until dried indoors. It also changes by itself
    quest add "<title>" ["notes"] [pay <n>] | pay "<title>" <n> | done|fail "<title>" | note "<title>" "<notes>"
    contact "<name>" "<who they are / what they want>" | condition add|remove "<wound or trouble>"
    jail sit | act                     in a group: wait and watch, or try something after all
    bail "<name>" | free "<name>"      pay for one of the others, or get them out after a hard roll
    learn <ability> | ability <id>     bought with XP; the active ones that take no turn
    therapy | treat | repair           at a ripperdoc or clinic, armor where armor is sold (flesh.py)
    xp <n> | upgrade "<skill>" | talent <id> | at "<place>" | discover "<place>" | event "<text>" | log "<text>"
    pause | unpause | toggle | roll <dice> | newgame
    give "<item>" "<player>" | heal <dice> "<player>" | damage <dice> "<player>"     playing together: to one of the others
    round <seats as JSON> | idle       playing together: a round begins; whoever entered nothing stands still
    language <name> | create           read the player's text from stdin (create: the form as JSON)

The DO: line of a scene uses the same commands (turn.py). Output is English, for the game master; text the player sees
(items, quests, events) is in the game language.
"""
import contextlib
import datetime
import io
import itertools
import json
import os
import random
import re
import shutil
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import abilities  # noqa: E402
import flesh  # noqa: E402
import i18n  # noqa: E402
import jail  # noqa: E402
import law  # noqa: E402
import mapview  # noqa: E402
import police  # noqa: E402
import ripperdoc  # noqa: E402
import rpgpaths  # noqa: E402
import ties  # noqa: E402
import weather  # noqa: E402
import world  # noqa: E402

STATE_PATH = rpgpaths.STATE_PATH
SKILLS_PATH = os.path.join(rpgpaths.RPG_ROOT, "data", "skills.json")
DRAFT_PATH = os.path.join(rpgpaths.SAVE_DIR, "creation_draft.json")


def draft_path():
    """What was typed into the form of a new character: everybody who plays along has one."""
    return DRAFT_PATH.replace(".json", f"-{rpgpaths.seat()}.json") if rpgpaths.seat() else DRAFT_PATH


RULESET = "neon_ash_lite"
STATS = ["BODY", "REF", "TECH", "MIND", "PRES"]
STAT_MIN, STAT_MAX, STAT_POINTS = -1, 3, 4
STAT_START = dict(zip(STATS, (1, 1, 1, 1, 0)))  # form defaults, sum = STAT_POINTS
SKILL_MAX = 4
FREE_POINTS, FREE_MAX = 3, 2  # a new character has these on top of the role, for skills up to this level
TALENT_LEVEL = 3  # from here on a skill has one of its two talents
REROLL = {"Security": "locksmith", "Persuasion": "silvertongue"}  # once a day a failure is rolled again
A_DAY = 48  # ticks
LUCK_MAX = 3
BONUS_MAX = 4  # what tools, implants and their add-ons together can add
IMPLANTS_MAX = 3
DV_SCALE = {"easy": 8, "normal": 10, "hard": 12, "very hard": 14}  # for 2d6 + a bonus of 1-4 at the start, of 6 and more later
DV_GUIDE = "DV: " + ", ".join(f"{dv} {word}" for word, dv in DV_SCALE.items())
DV_NORMAL = DV_SCALE["normal"]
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
    mine = world.skill_id(name, world.current().get("skills"))  # the name it has in this world comes first
    if mine:
        return "skill", mine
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
    return next((("skill", sid) for sid, info in table.items() if key in str(info.get("also", "")).split()), (None, None))


def skill_label(sid, lang=None):
    own = (world.current().get("skills") or {}).get(sid)
    label = own or i18n.t("skill_" + sid, lang or i18n.current() or "en")
    return sid if label == "skill_" + sid else label


def has(p, talent):
    """A talent, or an ability."""
    return any(isinstance(p.get(k), list) and talent in p[k] for k in ("talents", "abilities"))


def luck_max(p):
    return LUCK_MAX + has(p, "fortune")


def implants_max(p):
    return IMPLANTS_MAX + has(p, "chromed")


def ready(p, talent):
    """A talent that works once a day and has not been used yet."""
    return has(p, talent) and talent not in (p.get("used") or {})


def mine(state):
    """What the running fight keeps for this player alone: their aim, their rounds, their talents. The opponents belong to all."""
    seat = state.get("seat") or rpgpaths.HOST
    return state["fight"].setdefault("by", {}).setdefault(seat, {}) if seat else state["fight"]


def standing(state):
    """The others of the group who can still fight."""
    return [(s, p) for s, p in rpgpaths.table(state) if _int(p.get("hp")) > 0]


def everybody(state):
    """All players of the round, this one first."""
    return [state["player"], *(p for _, p in rpgpaths.table(state))]


def spend(state, talent, per="fight"):
    """Use a talent that works once per fight or once a day -> does it work now? The caller saves."""
    p, fight = state["player"], state.get("fight")
    if per == "day":
        if not ready(p, talent):
            return False
        p["used"] = (p.get("used") or {}) | {talent: _int(state.get("world_tick"))}
        return True
    if not has(p, talent) or not isinstance(fight, dict):
        return False
    fight = mine(state)
    if talent in (fight.get("used") or []):
        return False
    fight["used"] = [*(fight.get("used") or []), talent]
    return True


def open_talents(p):
    """Skills that have reached the level for a talent, and none is chosen yet -> [(skill, [two ids])]."""
    return [(sid, info["talents"]) for sid, info in load_skills().items()
            if _int((p.get("skills") or {}).get(sid)) >= TALENT_LEVEL and not any(has(p, x) for x in info["talents"])]


def talent(tid):
    state, p = _need_char()
    sid = next((sid for sid, pair in open_talents(p) if tid in pair), None)
    if not sid:
        print(f"NOT DONE: no choice of '{tid}' now. A talent comes with level {TALENT_LEVEL} of its skill, one for each skill.")
        return
    p["talents"] = [*(p["talents"] if isinstance(p.get("talents"), list) else []), tid]
    if tid == "sturdy":
        p |= {"max_hp": _int(p.get("max_hp")) + 4, "hp": _int(p.get("hp")) + 4}
    save_state(state)
    print(f"TALENT: {i18n.t('talent_' + tid)} ({sid})")


def points_left(p):
    """Free points for skills. A character from before there were any gets them as well."""
    return max(0, _int(p.get("points", FREE_POINTS)))


def upgrade_cost(p, sid):
    """What the next level costs -> (XP, is it paid with a free point instead?), None at the top."""
    cur = _int((p.get("skills") or {}).get(sid))
    if cur >= SKILL_MAX:
        return None
    return (0, True) if points_left(p) and cur < FREE_MAX else (max(1, cur + 1 - has(p, "quicklearner")), False)


def armor_value(p):
    worn = 0 if jail.of(p) else _int(p.get("armor"))
    return worn + has(p, "plating") + ("fieldrepair" in (p.get("used") or {})) if worn else worn


def gear_bonus(p, sid):
    """The best tool you carry, the best implant and the best add-on help automatically -> (bonus, [names])."""
    total, names = 0, []
    for things in (() if jail.of(p) else p.get("inventory"), p.get("cyberware"), ripperdoc.addons(p)):
        best = max(((_int((it.get("bonus") or {}).get(sid)) - bool(it.get("wet")), str(it.get("name", "?"))) for it in things or []
                    if isinstance(it, dict) and it.get("type") not in ("implant", "addon")), default=(0, ""))  # an implant in the bag helps nobody
        if best[0] > 0:
            total += best[0]
            names.append(best[1])
    return min(BONUS_MAX, total), names


def take_out(p, names):
    """Whoever works with a thing has it out of the bag -> [names of what was packed]."""
    out = [it for it in p.get("inventory") or [] if isinstance(it, dict) and it.get("packed") and it.get("name") in names]
    for it in out:
        del it["packed"]
    return [it["name"] for it in out]


def _hurt(p):
    return 0 < _int(p.get("hp")) <= _int(p.get("max_hp")) // 3


def weights(p, kind, sid):
    """Everything about somebody's state that counts in a check -> [(key of the text, number)]."""
    out = [("roll_hurt", -1)] if _hurt(p) and not has(p, "ironwill") else []
    if kind != "skill":
        return out
    focus = _int((p.get("focus") if isinstance(p.get("focus"), dict) else {}).get(sid))
    if jail.of(p):  # it stays hard in there: with all of it the lock would open nearly every time
        focus //= 2
    return out + flesh.weight(p, sid, has(p, "streetname")) + ([("ability_masterkey", focus)] if focus else [])


def boni(p, kind, sid):
    """What is added to 2d6 -> (attribute, its value, skill level, gear bonus, [tools], what the state of the character adds or takes)."""
    stat = sid if kind == "stat" else load_skills()[sid]["stat"]
    gear, tools = gear_bonus(p, sid) if kind == "skill" else (0, [])
    return (stat, _int((p.get("stats") or {}).get(stat)), _int((p.get("skills") or {}).get(sid)) if kind == "skill" else 0,
            gear, tools, sum(n for _, n in weights(p, kind, sid)))


def weapon_at_hand(p):
    """-> (weapon in the hand or None, the skill it needs)."""
    if jail.of(p):  # the guards have it
        return None, "Melee"
    name = (p.get("equipped") or {}).get("weapon")
    w = _find_item(p, str(name)) if name else None
    return w, (w or {}).get("skill") or "Melee"


def lucky(p):
    """The player has switched luck on for the next check."""
    lk = p.get("luck") if isinstance(p.get("luck"), dict) else {}
    return bool(lk.get("on")) and _int(lk.get("cur")) > 0


def ease():
    """The difficulty from the settings as a bonus on every roll: 2 very easy, 0 normal, -2 very hard. For the whole table."""
    n = rpgpaths.load_dict(rpgpaths.SETTINGS_PATH).get("difficulty")
    return 3 - max(1, min(5, n)) if isinstance(n, int) and not isinstance(n, bool) else 0


def chance(p, name, dv, mod=0):
    """How likely a check succeeds -> (skill or attribute, 0-1). "attack" = with the weapon at hand. A talent that rolls a
    failure again counts."""
    kind, sid = resolve(weapon_at_hand(p)[1] if name == "attack" else name)
    _, attr, lvl, gear, _, hurt = boni(p, kind, sid)
    need, six = dv - attr - lvl - gear - hurt - mod - ease(), range(1, 7)
    rolls = [sorted(d)[-2:] for d in itertools.product(six, repeat=3 if lucky(p) else 2)]
    good = sum(a == b == 6 or a + b > 2 and a + b >= need for a, b in rolls) / len(rolls)
    return sid, 1 - (1 - good) ** 2 if kind == "skill" and ready(p, REROLL.get(sid)) else good


CALLING = re.compile(r"\b(?:kontakt\w*|adressbuch|telefonbuch|anruf\w*|ruf\w*\b.*\ban\b|bekannte\w*|contacts?\b|phone ?book|address book|call\b|calling\b)", re.I)
RISKY = re.compile(r"hack|knack|fremd|abhör|abfang|verfolg|kontaktmin|versteck|stehl|stiehl|crack|steal|tap into|trace|intercept", re.I)
MESSAGES = re.compile(r"\b(?:nachricht(?:en)?|mails?|e-?mails?|posteingang|postfach|mailbox|voicemails?|benachrichtigung\w*|messages?|inbox|notifications?|news ?feed)\b", re.I)
NOT_MINE = re.compile(r"\b(?:his|her|their|sein\w*|ihr\w*|dessen|deren)\b|(?<!what)(?<!let)(?<!it)['’]s\b|\b(?:nachricht(?:en)?|mails?|messages?|postfach|inbox)\s+(?:der|des|of)\b|"
                      r"verschlüssel|entschlüssel|crypt|gesperrt|gesichert|locked|secured|gelöscht|deleted|wiederherstell|recover|gefälscht|fake|terminal|server|netzwerk|network|system", re.I)


GO_AWAY = re.compile(r"^\W*(?:just |einfach )?(?:leave(?! (?:an?|him|her|them|it|no|your|my|something)\b)|exit|follow|(?:walk|go|head|step|return|travel|move)(?!-)(?=\W*$| (?:to|into|out|outside|back|home|on|over|towards?|away|down|up|inside|along|in|with|north|south|east|west)\b)|"
                     r"take (?:the|a|an) (?:\w+ )?(?:train|bus|tram|metro|subway|monorail|taxi|cab|stairs|elevator|lift|ferry|boat|road|street|path|way|route|exit|door)|"
                     r"verlass\w*|geh(?:e|en|t|st)?|hinausgehen|lauf\w*|folg\w*|zurück(?:gehen|kehren|laufen|fahren)?|weitergeh\w*|aufbrech\w*)\b|"
                     r"\b(?:verlassen|hinausgehen|rausgehen|folgen|weitergehen|aufbrechen|zurückkehren|gehen)\W*$", re.I)
IN_THE_WAY = re.compile(r"sneak|slip|escape|flee|run|rush|chas|climb|jump|swim|crawl|past|unseen|unnoticed|quiet|secret|without|guard|patrol|drone|fight|force|break|roof|ledge|trail|shadow|tail|dark|"
                        r"schleich|unbemerkt|heimlich|leise|flieh|flücht|renn|kletter|spring|schwimm|kriech|vorbei|wache|patrouille|drohne|kampf|gewalt|aufbrechen der|dach|verfolg|ohne|dunkel|"
                        r"steal|stehl|grab|fight|cover|risk|shortcut|abkürz|durch", re.I)
ALSO = re.compile(r"\b(?:and|und)\b(?! (?:leave|go|walk|head|return|geh|verlass|lauf))", re.I)  # "Walk up to him and draw": a second deed
BLOCKED = re.compile(r"block(?:s|ed|ing)?\b|bars? (?:the|your)|in (?:the|your) way|surround|locked|versperr|blockier|umzingel|verriegel|abgeschlossen|in den weg|umstell", re.I)


def walking(text, scene=""):
    """Walking out of a bar or on to another place: nothing that could fail, unless somebody stands in the way."""
    return bool(GO_AWAY.search(text)) and not ALSO.search(text) and not IN_THE_WAY.search(text) and not BLOCKED.search(scene) and not foes(load_state() or {})


def harmless(text, sid):
    """Looking up or calling the people one knows, reading and writing one's own messages: everyday use of a device, no skill with
    machines. What is said to them may need a roll, and so do the messages of others."""
    return sid in ("Hacking", "Tech", "Security") and not RISKY.search(text) and bool(
        CALLING.search(text) or MESSAGES.search(text) and not NOT_MINE.search(text))


PLAIN = r"(?: (?!(?:to|and|so|while|but|until|with|without|for|um|und|bis|damit|ohne|für|mit)\b)[\w’'-]+){0,4}"  # a few words more, no second deed and no purpose
FOOD = r"(?:drinks?|beers?|coffees?|teas?|water|soup|noodles|meal|food|snack|bite|breakfast|lunch|dinner|round|something to (?:eat|drink)|bier|kaffee|tee|wasser|suppe|nudeln|essen|etwas zu (?:essen|trinken)|getränk|runde)"
EVERYDAY = re.compile(r"\W*(?:i |ich )?(?:just |simply |calmly |einfach |kurz |in ruhe )?(?:" + "|".join((
    rf"sit(?: back)?(?: down)?{PLAIN}", r"(?:take|find|have|get) (?:a|an|some|your|my) (?:\w+ )?(?:seat|chair|stool|breath|break|moment|rest|nap|shower|sleep)" + PLAIN,
    rf"(?:order|buy|have|get|drink|eat) (?:yourself |myself )?(?:a |an |another |some |the |one more )?(?:\w+ )?{FOOD}(?: (?:at|in) the \w+)?",
    r"(?:wait|rest|relax|sleep|pause)(?: here)?(?: quietly| patiently)?(?: (?:for )?an? (?:little )?(?:while|moment|bit|minute|hour))?", r"look (?:around|about)(?: you| here| the \w+)?",
    r"(?:check|read|study|look at|open) (?:(?:the|your|my) (?:menu|map|time|news|clock|watch)|(?:your|my) (?:\w+ )?(?:gear|bag|backpack|inventory|equipment|things|notes|weapons?|gun|ammo|money|credits|account|balance|jobs?|quests?))",
    rf"(?:thank|greet|say (?:hello|hi|goodbye|thanks|thank you)(?: to)?|nod (?:at|to)|smile at|wave (?:at|to)|pay){PLAIN}",
    r"(?:(?:sich|dich|mich) (?:[\w-]+ ){0,4})?(?:hin)?setzen", r"setze mich(?: [\w-]+){0,4}", r"(?:[\w-]+ ){0,2}platz nehmen",
    rf"(?:bestelle |kaufe |trinke |esse )?(?:mir |dir |sich )?(?:eine?n? |etwas |noch \w+ )?(?:\w+ )?{FOOD}(?: bestellen| kaufen| trinken)?",
    r"(?:(?:sich|dich|mich) )?(?:hier |eine weile |einen moment |kurz |etwas )*(?:warten?|ausruhen|umsehen|umschauen|schlafen)", r"(?:sehe|schaue) mich (?:\w+ )?um", r"ruhe mich (?:\w+ )?aus",
    r"(?:auf )?(?:die|deine?n?|meine?n?) (?:karte|speisekarte|uhr|nachrichten|ausrüstung|tasche|rucksack|sachen|waffen?|notizen|konto|aufträge) (?:lesen|ansehen|anschauen|schauen|prüfen|checken|studieren)",
    r"(?:[\w-]+ ){0,3}(?:danken|grüßen|begrüßen|zunicken)", r"(?:die )?rechnung (?:be)?zahlen")) + r")\W*", re.I)
TRICKY = re.compile(r"guard|wache|enem|feind|poison|gift|stolen|gestohlen|secret|geheim|\bfree\b|gratis|umsonst|\bbets?\b|\bless\b|half|hälfte|bribe|bestech", re.I)
READING = re.compile(r"\W*(?:i |ich )?(?:check|read|open|see|view|look (?:at|through)|go through|lese|prüfe|öffne)\b|\b(?:lesen|checken|prüfen|ansehen|öffnen|durchsehen|abrufen)\W*$", re.I)


def everyday(text, sid):
    """Sitting down, ordering, waiting, looking around, reading one's own things: whatever skill the game master has written behind it, it
    simply works. Only plain words count: a purpose ("… to distract him") or a second deed makes it something else, and so does a fight."""
    if sid == "attack" or RISKY.search(text) or TRICKY.search(text) or foes(load_state() or {}):
        return False
    own = MESSAGES.search(text) and READING.search(text) and not NOT_MINE.search(text) and not re.search(r"\b(?:and|to|und|um)\b", text, re.I)
    return bool(own or EVERYDAY.fullmatch(text))


def option_check(text):
    """'Hacking 13' at the end of an option -> ["Hacking", 13], None if it names no skill."""
    words = re.sub(r"[^\w\s]+|\b(?:DV|SG|check|probe)\b", " ", text, flags=re.I).split()
    dv = next((int(w) for w in words if w.isdigit()), DV_NORMAL)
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
    why = weights(p, kind, sid)
    count = 3 if lucky(p) and not quiet else 2
    easy = ease()
    plus = attr + lvl + gear + hurt + mod + easy

    def throw():
        dice = [random.randint(1, 6) for _ in range(count)]
        return dice, *(sorted(dice)[-2:] if count == 3 else dice)
    dice, d1, d2 = throw()
    again = dv is not None and kind == "skill" and d1 + d2 < 12 and (d1 + d2 == 2 or d1 + d2 + plus < dv) and spend(state, REROLL.get(sid), "day")
    if again:
        dice, d1, d2 = throw()
    if count == 3:
        p["luck"] |= {"cur": _int(p["luck"]["cur"]) - 1, "on": False}
    out = take_out(p, tools)
    focused = isinstance(p.get("focus"), dict) and p["focus"].pop(sid, None)
    if count == 3 or again or out or focused:
        save_state(state)
    total = d1 + d2 + plus
    parts = [f"{stat} {attr:+d}"] + ([f"skill {lvl}"] if kind == "skill" else []) \
        + ([f"gear +{gear} ({', '.join(tools)})"] if gear else []) + [f"{i18n.t(what, 'en')} {n:+d}" for what, n in why] \
        + ([f"mod {mod:+d}"] if mod else []) + ([f"difficulty setting {easy:+d}"] if easy else [])
    head = f"CHECK {sid} ({', '.join(parts)}): 2d6 [{d1}, {d2}]{' with luck' if len(dice) == 3 else ''} → {total}"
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
        verdict, ok = f"FAILURE vs DV {dv} ({total - dv}): " + ("it does NOT work. Opponents are not hurt, disarmed, frightened or gone, nobody gets away"
                                                              if foes(state) else "fail forward – it goes wrong or succeeds at a cost as small as the action: time, noise, a scratch, a worse spot. Never the loss of important gear or of a job for a small slip, and never money or valuables"), False
    if not quiet:
        remember_roll({"on": sid, "dice": [d1, d2], "stat": stat, "attr": attr, "level": lvl, "gear": [gear, ", ".join(map(str, tools))],
                       "hurt": hurt, "why": [list(x) for x in why], "mod": mod, "ease": easy, "total": total, "dv": dv, "ok": ok, "crit": crit} | ({"luck": min(dice)} if len(dice) == 3 else {}))
        if again:
            remember_roll({"talent": REROLL[sid]})
        hidden = next((n for n in mapview.map_data(state)[0] if n.get("type") == "blackdoc" and not n.get("discovered")), None) if ok and sid == "Streetwise" else None
        if hidden:  # those who work in secret are on no sign: one has to ask around
            next(n for n in state["map"]["nodes"] if n.get("id") == hidden["id"])["discovered"] = True
            save_state(state)
            remember_roll({"found": hidden["name"]})
            verdict += f". On top somebody lets slip where forbidden hardware is built in: {hidden['name']} (on the map now)"
        if ok and kind == "skill" and not any(r.get("on") == sid and r.get("ok") for r in turn.get("rolls") or [] if isinstance(r, dict)):  # one deed a turn
            verdict += practice(state, p, sid, crit == "crit")
        if ok and sid == "Hacking" and has(p, "datathief"):
            n = 10 * random.randint(1, 6)
            p["credits"] = _int(p.get("credits")) + n
            save_state(state)
            remember_roll({"talent": "datathief", "money": n})
        print(f"{head} → {verdict}\nThe screen shows the player this roll by itself: tell only what happens, no numbers in the scene."
              + (f"\nUnpacked for it: {', '.join(out)}." if out else ""))
    return ok, total, crit


def remember_roll(entry):
    """What was rolled belongs to the scene of this turn: the screen shows it above the text, the voices never read it."""
    turn, last = (rpgpaths.load_json(f) for f in (rpgpaths.OPEN_TURN_PATH, rpgpaths.LATEST_SCENE_PATH))
    if entry.get("talent") in abilities.every():
        name = abilities.own((load_state() or {}).get("player"), entry["talent"]).get("name")
        entry = entry | ({"name": name} if name else {})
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


FOES = {  # level: hit points, how hard to hit, its bonus to hit, damage, armor, what it carries is worth
    "weak": {"hp": 4, "dv": 8, "hit": 1, "damage": "1d6-1", "armor": 0, "loot": ("1d6", 5)},
    "normal": {"hp": 6, "dv": 9, "hit": 2, "damage": "1d6", "armor": 0, "loot": ("2d6", 5)},
    "tough": {"hp": 11, "dv": 11, "hit": 3, "damage": "1d6+2", "armor": 1, "loot": ("3d6", 10)},
    "boss": {"hp": 18, "dv": 12, "hit": 4, "damage": "2d6", "armor": 1, "loot": ("6d6", 10)},
}
LEVEL_WORDS = {"schwach": "weak", "easy": "weak", "minion": "weak", "stark": "tough", "hart": "tough", "zäh": "tough", "hard": "tough",
               "strong": "tough", "elite": "tough", "endgegner": "boss", "deadly": "boss"}
FOES_MAX, ATTACKERS_MAX = 5, 3
COVER, AIM = 3, 2  # in cover: harder to hit, and the next attack is aimed
STANCE = ("cover", "flee")


def foes(state):
    """The opponents who still stand."""
    f = state.get("fight")
    return [x for x in f.get("foes") or [] if isinstance(x, dict) and _int(x.get("hp")) > 0] if isinstance(f, dict) else []


def foe_stats(x):
    return FOES.get(x.get("level"), FOES["normal"])


def find_foe(state, name):
    """By name, else the one that has taken the most already."""
    up, key = foes(state), str(name or "").strip().lower()
    hits = [x for x in up if x["name"].lower() == key] or [x for x in up if key and (key in x["name"].lower() or x["name"].lower() in key)]
    return hits[0] if hits else None if key else min(up, key=lambda x: x["hp"] / x["max_hp"], default=None)


def attack_mod(state, p, x):
    """What helps against this opponent: the aim taken in cover, and knowing their kind."""
    return (AIM if mine(state).get("aim") else 0) + (2 if state["fight"].get("analysed") else 0) + (2 if has(p, "knowfoe") and x["level"] in ("tough", "boss") else 0)


def way_out(p):
    """How the player runs -> (skill, bonus): on foot, or with the vehicle if that is the better way."""
    way = "Athletics"
    if has(p, "getaway") and p.get("vehicles"):
        way = max(("Athletics", "Driving"), key=lambda sid: sum(boni(p, "skill", sid)[1:4]))
    return way, 3 if has(p, "sprinter") else 0


def flee_dv(state):
    return 9 + max((list(FOES).index(x["level"]) for x in foes(state)), default=0)


def foe(args):
    """Opponents enter (or leave) the scene. The game master names them and says how strong, the rest is in the table."""
    state, p = _need_char()
    op = args[0].lower()
    if op in ("gone", "down", "dead", "remove", "flees"):
        x = find_foe(state, " ".join(args[1:]) or None)
        if x:  # not beaten, so no loot for this one
            state["fight"]["foes"] = [y for y in state["fight"]["foes"] if y is not x]
            if state["fight"]["foes"]:
                settle_fight(state)
            else:
                state["fight"] = None
                save_state(state)
            print(f"FOE GONE: {x['name']}")
        else:
            print("No such opponent in the fight.")
        return
    if op == "hurt" and len(args) > 2:
        x, (n, txt) = find_foe(state, args[1]), roll(args[2])
        if x:
            x["hp"] = max(0, x["hp"] - n)
            settle_fight(state)
            print(f"FOE HURT: {x['name']} {txt} → {x['hp']}/{x['max_hp']}")
        else:
            print(f"No opponent '{args[1]}' in the fight.")
        return
    if op == "add":
        args = args[1:]
    words, count, level = list(args), 1, "normal"
    if len(words) > 1 and words[-1].isdigit():
        count = min(FOES_MAX, max(1, int(words.pop())))
    if len(words) > 1 and LEVEL_WORDS.get(words[-1].lower(), words[-1].lower()) in FOES:
        level = LEVEL_WORDS.get(words[-1].lower(), words.pop().lower())
    name = " ".join(words).strip(" ,;.")[:40]
    if not name:
        raise Incomplete("foe without a name")
    if _int(p.get("hp")) <= 0:
        print("The player is out of action, there is no fight.")
        return
    kin = lambda n: re.sub(r" \d+$", "", str(n)).lower() == name.lower()  # noqa: E731  ("Guard 2" is one of the guards)
    if any(isinstance(r, dict) and r.get("down") and (kin(r.get("foe")) or str(r.get("foe")).lower() == name.lower())
           for r in rpgpaths.load_dict(rpgpaths.OPEN_TURN_PATH).get("rolls") or []):
        print(f"FOE: {name} went down in this round.")
        return
    up = foes(state)
    if any(kin(x["name"]) or x["name"].lower() == name.lower() for x in up):  # told once more, not a second one
        print(f"FOE: {name} is in the fight already.")
        return
    fight, ran = state["fight"] if up else {"round": 0, "foes": []}, []
    for n in range(1, count + 1):
        if len(up) >= FOES_MAX:
            break
        x = {"name": f"{name} {n}" if count > 1 else name, "level": level, "hp": FOES[level]["hp"], "max_hp": FOES[level]["hp"]}
        if level == "weak" and has(p, "terror") and random.random() < 0.5:
            ran.append(x["name"])
            continue
        fight["foes"].append(x)
        up.append(x)
    if up:
        state["fight"] = fight
        share_out(state)
    if ran:
        note(state, f"frightened off: {', '.join(ran)}, gone without a fight")
    save_state(state)
    for who in ran:
        remember_roll({"talent": "terror", "gone": who})
    print(f"FIGHT: {', '.join(x['name'] for x in up) or 'nobody dares'}")


def gift(tid):
    """The name of a talent or an ability, as every player knows it."""
    return abilities.label(tid) if tid in abilities.every() else i18n.t("talent_" + tid)


def wear_down(p):
    """A heavy hit: the piece of armor that protects best is one point weaker. Changes `p`."""
    eq = [(p.get("equipped") or {}).get(s) for s in world.SLOTS]
    worn = [x for x in p.get("inventory") or [] if isinstance(x, dict) and x.get("name") in eq and _int(x.get("armor")) > _int(x.get("wear"))]
    if worn:
        best = max(worn, key=lambda x: _int(x.get("armor")) - _int(x.get("wear")))
        best["wear"] = _int(best.get("wear")) + 1
        dress(p)
        remember_roll({"wear": best["name"]})


def injured(state, p):
    """A critical injury -> what the game master is told. Saves."""
    new = flesh.injure(p)
    save_state(state)
    if not new:
        return ""
    remember_roll({"injury": new})
    return f"CRITICAL INJURY of the player: {flesh.label(new, 'en')} (booked already, tell it). It stays until it is treated."


def famous(state, n):
    """The whole group is talked about. Changes `state` -> did it change for this player?"""
    changed = [flesh.fame(p, n) for p in everybody(state)]
    if changed[0]:
        remember_roll({"rep": changed[0], "now": flesh.rep(state["player"])})


def settle_fight(state, told=True):
    """Nobody left standing: the fight is won -> what it brought ('' while it goes on). Saves."""
    fight = state.get("fight") or {}
    if foes(state) or not fight:
        save_state(state)
        return ""
    levels = [x.get("level") for x in fight["foes"]]
    loot = sum(roll(FOES.get(x, FOES["normal"])["loot"][0])[0] * FOES.get(x, FOES["normal"])["loot"][1] for x in levels)
    points = 2 if "boss" in levels else 1 if set(levels) - {"weak"} or len(levels) > 2 else 0
    p, group = state["player"], rpgpaths.table(state)
    loot //= len(group) + 1
    for _, x in group:
        x["credits"], x["xp"] = _int(x.get("credits")) + (loot * 3 // 2 if has(x, "scavenger") else loot), _int(x.get("xp")) + points
    if has(p, "scavenger"):
        loot = loot * 3 // 2
    patched = min(_int(p.get("max_hp")) - _int(p.get("hp")), roll("1d6")[0]) if has(p, "patchup") and _int(p.get("hp")) > 0 else 0
    p["credits"], p["xp"], p["hp"] = _int(p.get("credits")) + loot, _int(p.get("xp")) + points, _int(p.get("hp")) + patched
    state["fight"] = None
    if "boss" in levels:
        famous(state, 1)
    helped = help_up(state) if group else []
    save_state(state)
    if told:
        remember_roll({"won": loot, "xp": points} | ({"each": True} if group else {}))
        if patched > 0:
            remember_roll({"talent": "patchup", "hp": patched})
    return f"FIGHT WON. Found things worth {world.money(loot)}" + (f", {points} XP" if points else "") + (" for each of the group" if group else "") + " (booked already)." + (
        f" Back on their feet, badly hurt, with the help of the others: {', '.join(helped)}." if helped else "")


def help_up(state):
    """Whoever went down is helped up by those who still stand, as soon as nobody fights any more -> [names]. Changes `state`."""
    all_, up = everybody(state), []
    if foes(state) or not any(_int(x.get("hp")) > 0 for x in all_):
        return []
    for x in all_:
        if _int(x.get("hp")) <= 0:
            x["hp"] = 1
            awake({"player": x})
            up.append(str(x.get("name")))
    return up


def attack(weapon=None, dv=DV_NORMAL, target=None):
    state, p = _need_char()
    w = None if weapon == FISTS else _find_item(p, weapon) if weapon else weapon_at_hand(p)[0]
    if weapon and weapon != FISTS and not w:
        print(f"No weapon '{weapon}' in the inventory.")
        return
    name, skill = (w or {}).get("name", "bare hands"), (w or {}).get("skill") or "Melee"
    x = find_foe(state, target) or find_foe(state, None)
    aimed = bool(x and mine(state).get("aim"))
    res = check(skill, foe_stats(x)["dv"] if x else dv, attack_mod(state, p, x) if x else 0)
    if not res:
        return
    if not x:
        strike(w, name, skill, None, res, aimed)
        return
    strike(w, name, skill, x["name"], res, aimed)
    state = load_state()
    if foes(state) and skill == "Shooting" and spend(state, "doubleshot"):
        save_state(state)
        x = find_foe(state, x["name"]) or find_foe(state, None)
        res = check(skill, foe_stats(x)["dv"], attack_mod(state, state["player"], x))
        remember_roll({"talent": "doubleshot"})
        if res:
            strike(w, name, skill, x["name"], res, False)


def strike(w, name, skill, target, res, aimed):
    """What comes of an attack once the dice have fallen."""
    state, p = _need_char()  # luck may have been spent
    (ok, _, crit), x = res, find_foe(state, target) if target else None
    if x:
        mine(state)["aim"] = False
    if not ok:
        print(f"MISS with {name}" + (f": {x['name']} is not hit." if x else "."))
        if x:
            save_state(state)
        return
    total, txt = roll((w or {}).get("damage") or "1d3")
    plus, used = (2 if skill == "Melee" and has(p, "heavy") else 0) + (1 if w and has(p, "gunsmith") else 0), []
    if plus:
        txt, total = f"{txt} + {plus} = {total + plus}", total + plus
    extra = ["critical"] * ((2 if has(p, "weakspot") else 1) if crit == "crit" else 0)
    if aimed and skill == "Shooting" and has(p, "sniper"):
        used.append("sniper")
    if x and not _int(mine(state).get("round")) and spend(state, "ambush"):
        used.append("ambush")
    if x and mine(state).pop("hidden", None):
        used.append("vanish")
    for why in extra + used:
        bonus, btxt = roll("1d6")
        txt, total = f"{txt} + {why} {btxt} = {total + bonus}", total + bonus
    if not x:
        remember_roll({"hit": (w or {}).get("name") or "", "damage": total})
        print(f"HIT with {name}: damage {txt}. Describe the effect. If the opponent still stands, add DO: foe \"<name>\" <weak, normal, tough or boss>.")
        return
    total = max(1, total - (0 if has(p, "weakspot") else foe_stats(x)["armor"]))
    x["hp"] = max(0, x["hp"] - total)
    remember_roll({"hit": (w or {}).get("name") or "", "damage": total, "foe": x["name"], "down": not x["hp"]})
    for tid in used:
        remember_roll({"talent": tid})
    if 0 < x["hp"] <= x["max_hp"] / 3 and x["level"] != "boss" and has(p, "surrender"):
        x["hp"] = 0
        remember_roll({"talent": "surrender", "yields": x["name"], "foe": x["name"], "down": True})
        print(f"HIT with {name}: {x['name']} takes {total} and GIVES UP, out of the fight, alive.")
        print(settle_fight(state))
        return
    print(f"HIT with {name}: {x['name']} takes {total}" + (" and is DOWN, out of the fight." if not x["hp"] else
          f", still standing ({'badly hurt' if x['hp'] <= x['max_hp'] / 3 else 'hurt'})."))
    print(settle_fight(state))


def foes_act(cover=False):
    """Their half of the round: up to three of them attack, everything is booked at once."""
    state, p = _need_char()
    up = foes(state)
    goals = state["fight"].get("targets") if up and rpgpaths.table(state) else None
    if isinstance(goals, dict):  # a group: each of them strikes once in a round, at the one they have picked
        up = [x for x in up if x["name"] in (goals.get(state.get("seat") or rpgpaths.HOST) or [])]
        if not up:
            print("NOBODY STRIKES at this player in this round.")
    if not up or _int(p.get("hp")) <= 0:
        return
    helped = _int(mine(state).get("ally"))
    first, strikers, told, broken = not _int(mine(state).get("round")), min(ATTACKERS_MAX, len(up)), [], 0
    defence = 10 + _int((p.get("stats") or {}).get("REF")) + ((COVER + (2 if has(p, "shadow") else 0)) if cover else 0) \
        + (1 if has(p, "dodge") else 0) + (2 if first and has(p, "sixthsense") else 0)

    def wound(tid, x, spec):
        n = roll(spec)[0]
        x["hp"] = max(0, x["hp"] - n)
        told.append({"talent": tid, "hurt": n, "foe": x["name"], "down": not x["hp"]})
        print(f"{gift(tid)}: {x['name']} takes {n}" + (" and is DOWN." if not x["hp"] else "."))
    if helped:
        mine(state)["ally"] = helped - 1
        wound("favour", min(up, key=lambda x: x["hp"]), "1d6")
        up = [x for x in up if _int(x.get("hp")) > 0]
        strikers = min(strikers, len(up))
    if up and cover and spend(state, "trapper"):
        wound("trapper", random.choice(up), "1d6")
        up = [x for x in up if _int(x.get("hp")) > 0]
        strikers = min(strikers, len(up))
    if first and strikers and spend(state, "jam"):
        strikers -= 1
        told.append({"talent": "jam"})
    blows, lost = [], 0
    for x in random.sample(up, strikers):
        f, dice = foe_stats(x), random.randint(1, 6) + random.randint(1, 6)
        taken = max(1, roll(f["damage"])[0] - armor_value(p)) if dice == 12 or dice > 2 and dice + f["hit"] >= defence else 0
        blows.append([x["name"], taken])
        lost += taken
        broken += dice == 12
        if taken >= flesh.WEAR_FROM:
            wear_down(p)
    if has(p, "riposte") and weapon_at_hand(p)[1] == "Melee":
        missed = next((n for n, taken in blows if not taken), None)
        if missed:
            wound("riposte", next(x for x in up if x["name"] == missed), "1d3")
    mine(state)["round"] = _int(mine(state).get("round")) + 1
    save_state(state)
    if blows:
        remember_roll({"foes": blows})
    for entry in told:
        remember_roll(entry)
    print("THEY STRIKE BACK (booked already, no damage in DO): " + ", ".join(f"{n} {'hits for ' + str(d) if d else 'misses'}" for n, d in blows) + "."
          if blows else "NOBODY STRIKES BACK in this round.")
    if broken and not (has(p, "rollwith") and random.random() < 0.5):
        print(injured(state, p))
    if lost:
        damage(str(lost), True)
        if _int(load_state()["player"]["hp"]) <= 0 and standing(state):
            print("THE PLAYER GOES DOWN, out of action until the fight is over. The others of the group fight on: the fight is NOT over.")
        elif _int(load_state()["player"]["hp"]) <= 0:
            state = load_state()
            state["fight"] = None
            save_state(state)
            print("FIGHT LOST: the player goes down and loses consciousness, this is the END of the fight. Tell what the action above brought, "
                  "then how the player falls and everything goes black. Stop there, at the same place, nobody speaks to the player any more.")
    state = load_state()
    if state.get("fight") and not foes(state):
        print(settle_fight(state))


def fight_move(move, target):
    """The fight buttons -> did the move take the opponents' chance to strike?"""
    state, _ = _need_char()
    if not foes(state):
        print("The fight is over.")
    elif move == "attack":
        attack(target=target)
    elif move == "cover":
        mine(state)["aim"] = True
        save_state(state)
        print(f"IN COVER: harder to hit in this round, the next attack is aimed (+{AIM}).")
        foes_act(cover=True)
        return True
    elif move == "flee":
        way, plus = way_out(state["player"])
        res = check(way, flee_dv(state), plus)
        if res and res[0]:
            get_away()
            return True
    return False


def get_away():
    state = load_state()
    state["fight"] = None
    save_state(state)
    print("ESCAPED: the fight is over, the player got away.")


def missed():
    """Has the player's roll of this turn failed? Then the scene must not give them what the dice have refused."""
    rolls = [r for r in rpgpaths.load_dict(rpgpaths.OPEN_TURN_PATH).get("rolls") or [] if isinstance(r, dict) and "on" in r]
    return any(r.get("ok") is False for r in rolls) and not any(r.get("ok") for r in rolls)


def left_behind(before, now):
    """The scene has brought the player to another place of the map: whoever they fought there has stayed behind. Opponents who
    have only come with this scene are at the new place."""
    old = [x["name"] for x in foes(before)]
    if old and foes(now):
        now["fight"]["foes"] = [x for x in now["fight"]["foes"] if x.get("name") not in old]
        if not foes(now):
            now["fight"] = None
        save_state(now)


FISTS = "bare hands"
LEAVING = re.compile(r"flieh|flücht|flucht|entkomm|entwisch|verschwind|abhau|\bhau\w* ab\b|weglauf|wegrenn|\b(?:renn|lauf)\w*\b(?!.*\bde[nrm] weg\b).*\bweg\b|"
                     r"escape|\bflee|(?:run|get|slip) away|get out of", re.I)
STOPPING = re.compile(r"\bnicht\b|hinder|versperr|\bstopp?|block|\bnot\b|n't\b", re.I)  # "I don't let him escape"


def leaving(text):
    return bool(LEAVING.search(text)) and not STOPPING.search(text)


def other_weapon(p, sid):
    """What the player attacks with if it is not the weapon in the hand -> a name from the bag, FISTS, or None."""
    fitting = [it for it in p.get("inventory") or [] if isinstance(it, dict) and it.get("damage") and (it.get("skill") or "Melee") == sid and not jail.of(p)]
    return max(fitting, key=lambda it: _int(it.get("value")))["name"] if fitting and sid in ("Melee", "Shooting") else FISTS if sid == "Melee" else None


def blow_dv(state, name, dv, text=""):
    """In a fight the opponent decides how hard a blow is, not the number the game master has written behind it."""
    x = find_foe(state, text) or find_foe(state, None)
    return foe_stats(x)["dv"] if x and (name == "attack" or other_weapon(state["player"], name)) else dv


def venture(name, dv, text):
    """A roll for an option, for typed words, or asked for by the game master -> did it take the opponents' chance to strike?"""
    state, p = _need_char()
    if name in ("attack", weapon_at_hand(p)[1]):  # [Shooting 13] with a gun in the hand: the damage belongs to it
        attack(dv=dv, target=text)
        return False
    other = other_weapon(p, name) if foes(state) else None
    if other:
        attack(other, dv, text)
        return other == FISTS and any("hit" in r for r in rpgpaths.load_dict(rpgpaths.OPEN_TURN_PATH).get("rolls") or [])
    res = check(name, dv)
    if not (res and res[0]):
        return False
    if foes(state) and name in ("Athletics", "Stealth", "Driving") and leaving(text):
        get_away()
    return True  # a good idea that works costs them their chance


def controlled(state):
    """Does a patrol wait for this player's answer? Whoever has got to another place meanwhile is out of it."""
    p = state.get("player") or {}
    c = p.get("control")
    return bool(c) and isinstance(c, dict) and not foes(state) and c.get("node") == mapview.map_data(state)[2] and police.trouble(p)


def patrol():
    """At the end of a scene: now and then the police scan whoever arrives, and they come to the place of a crime somebody has reported as long as
    the player is still there -> [(title, text, kind)] for the screen."""
    state = load_state()
    if not rpgpaths.has_character(state):
        return []
    group, who, spot, came = everybody(state), police.word(), mapview.map_data(state)[2], state.pop("came", None)
    gone = False
    for p in group:  # whoever has left a place, by whatever way, has left its patrol behind, and nobody waits there for days
        if p.get("control") and (came or not isinstance(p["control"], dict) or p["control"].get("node") != spot or not police.trouble(p)):
            gone = bool(p.pop("control"))
        if law.stars(p) and "node" in p["wanted"] and p["wanted"]["node"] != spot:
            del p["wanted"]["node"]
            gone = True
    called = [p for p in group if law.stars(p) and spot and p["wanted"].get("node") == spot and not p.get("control")]
    if not came and not called:
        if gone:
            save_state(state)
        return []
    found = [(p, police.reasons(p)) for p in group if _int(p.get("hp")) > 0 and police.trouble(p)]
    out = []
    if not foes(state) and found and called and random.random() < 0.5 or not foes(state) and came and police.comes(
            state, bool(found), any(has(p, "ghost") for p, _ in found), max((law.stars(p) for p, _ in found), default=0)):
        state["patrol"] = _int(state.get("world_tick"))
        for p, _ in found:
            p["control"] = {"node": spot}
            if law.stars(p):
                p["wanted"].pop("node", None)
        if not found:
            note(state, f"been scanned by a patrol ({who}) on arrival, was clean and could go on")
        out = [(i18n.t("patrol_title", who=who), i18n.t("patrol_found", list="; ".join((f"{p.get('name')}: " if len(group) > 1 else "") + ", ".join(names) for p, names in found))
                if found else i18n.t("patrol_clean"), "warning" if found else "info")]
    save_state(state)
    return out


def law_move(text, said=None):
    """What a typed action means to a patrol that waits -> one of police.MOVES, "fight", or None."""
    if said and said.get("to") and not police.is_one(said["to"]):  # to a friend, not to them
        return None
    if police.BRIBE.search(text):
        return "bribe"
    if said:
        return "talk"
    on = deed(text, sure=True)
    if on in ("Shooting", "Melee"):
        return "fight"
    if leaving(text) or on in ("Stealth", "Athletics", "Driving"):
        return "slip"
    return "hold" if police.HOLD.search(text) else "talk" if police.TALK.search(text) or on in ("Persuasion", "Intimidation") else "bribe" if on == "Streetwise" else None


def face_patrol(move, test=None):
    """The player's answer to the patrol. test = [skill, DV] of an idea of their own."""
    state, p = _need_char()
    who, names = police.word(), ", ".join(police.reasons(p, "en"))
    if not controlled(state):
        print("There is no patrol any more.")
        return
    if move == "fight":
        for x in everybody(state):
            x.pop("control", None)
        law.charge(p, None, _int(state.get("world_tick")), "assault")
        save_state(state)
        foe([who[:1].upper() + who[1:], "tough" if police.here(state) in police.STRICT else "normal", "2"])
        fight_move("attack", "")
        return
    if not move and not test:
        print(f"The patrol ({who}) still stands in front of the player because of {names} and lets nobody go before it has an answer. Do not decide how it ends.")
        return
    if move == "bribe" and _int(p.get("credits")) < police.bribe(p):
        print(f"NOT ENOUGH MONEY for a bribe, they want {world.money(police.bribe(p))}. The patrol ({who}) still waits for an answer.")
        return
    if move == "hold":
        return let_off(state, p, False)
    ok = check(*(test or police.test(state, move, 2 * has(p, "ghost"))))
    if not ok:  # nothing was rolled: the patrol goes on waiting
        return
    state, p = _need_char()
    if not ok[0]:
        return let_off(state, p, True)
    p.pop("control", None)
    paid = police.bribe(p) if move == "bribe" else 0
    if paid:
        p["credits"] = _int(p.get("credits")) - paid
        remember_roll({"fine": paid, "bribe": True})
    save_state(state)
    kept = [x["name"] for x, _ in police.forbidden(p)]
    print(f"THE PATROL ({who}) LETS THE PLAYER GO" + (f", {', '.join(kept)} stays with them" if kept else "") + (", they are still wanted" if law.stars(p) else "") + (f", {world.money(paid)} have changed hands (booked already, no credits in DO)" if paid else "") + ". Tell how.")


def let_off(state, p, worse):
    """The patrol gets its way: a fine, and what is not built in is gone if they were lied to or the money is short."""
    if police.arrests(p, worse):
        gone = [x["name"] for x, inside in police.forbidden(p) if not inside]
        p["inventory"] = [x for x in p.get("inventory") or [] if not (isinstance(x, dict) and x.get("military"))]
        lock_up(state, 1 if worse else 0)
        remember_roll({"arrested": jail.of(load_state()["player"])["left"], "gone": gone})
        print(ARRESTED.format(who=police.word(), why=", ".join(law.wanted_for(load_state()["player"], "en"))) + (f" Seized: {', '.join(gone)}." if gone else ""))
        return
    want, who = police.fine(p, worse), police.word()
    paid = min(want, max(0, _int(p.get("credits"))))
    gone = [x for x, inside in police.forbidden(p) if not inside] if worse or paid < want else []
    p["credits"] = _int(p.get("credits")) - paid
    p["inventory"] = [x for x in p.get("inventory") or [] if not any(x is y for y in gone)]
    p.pop("control", None)
    p.pop("wanted", None)
    save_state(state)
    remember_roll({"fine": paid, "gone": [x["name"] for x in gone]})
    print(f"THE PATROL ({who}) takes a fine of {world.money(paid)}" + (f" and seizes {', '.join(x['name'] for x in gone)}" if gone else "")
          + " (booked already, no credits or item in DO), notes the name and lets the player go. Nobody is arrested. Tell it.")


# --------------------------------------------------------------------------
# The cell
# --------------------------------------------------------------------------
ARRESTED = ("ARRESTED: the police ({who}) take the player with them for {why}, their things are locked away (booked already). The scene ends in a cell. Tell the way there in two sentences, then the cell: "
            "who else is there, and one small thing that could become an opportunity.")


def cell_test(p, move, test=None, creative=False):
    """The roll for a way out of the cell -> [skill, DV]. test = the one of an idea."""
    if move in jail.MOVES:
        return jail.test(p, move, sum(boni(p, *resolve(jail.MOVES[move][0]))[1:4]))
    sid = "Melee" if test[0] == "attack" else test[0]
    kind, sid = resolve(sid)
    return [sid, jail.bounded(test[1], creative, sum(boni(p, kind, sid)[1:4]) if kind else 0)]


def _where(state):
    loc = state.get("location")
    return ((loc.get("node"), loc.get("name")) if isinstance(loc, dict) else (None, loc))


def lock_up(state, more=0, together=False):
    """The police take this player with them, or everybody who has gone down with them. The others stay where they are. Saves."""
    group = {s for s, _ in rpgpaths.table(state)} if together else set()
    stay = [s for s, _ in rpgpaths.beside(state) if s not in group]
    if stay:
        state = part_ways(state, state, stay)
    old = state["location"] if isinstance(state.get("location"), dict) else {"name": state.get("location")}
    for p in everybody(state) if together else [state["player"]]:
        p["jail"] = {"left": jail.sentence(p, more), "of": jail.sentence(p, more), "from": dict(old), "edge": 0, "sit": False, "fresh": True}
        for k in ("control", "witness"):
            p.pop(k, None)
    state |= {"location": {"name": i18n.t("jail_place", who=police.word()), "node": None, "danger_level": 2, "notes": "", "roof": True}, "present": [], "offers": [], "fight": None}
    mate = next((s for s, x in rpgpaths.playing(state) if jail.of(x) and rpgpaths.spot_of(state, s) != rpgpaths.spot_of(state, state.get("seat") or rpgpaths.HOST)), None)
    if mate is not None:  # one of the group sits there already
        state = come_together(state, mate, True)
    save_state(state)


def set_free(state, how):
    """Out of the cell and back to where it happened. Whoever breaks out takes the others in the cell along. -> the save, not stored yet."""
    legal, cellmates = how in jail.LEGAL, rpgpaths.beside(state)
    old = (state["player"].get("jail") or {}).get("from")
    if legal and cellmates:
        state = part_ways(state, state, [s for s, _ in cellmates])
    for p in [state["player"]] if legal else [state["player"], *(x for _, x in cellmates)]:
        p.pop("jail", None)
        if legal:
            p.pop("wanted", None)
        else:
            law.charge(p, None, _int(state.get("world_tick")), "jailbreak")
    state |= {"location": old if isinstance(old, dict) and old.get("name") else state.get("location"), "present": [], "offers": [], "fight": None}
    here = rpgpaths.spot_of(state, state.get("seat") or rpgpaths.HOST)
    again = next((s for s, x in rpgpaths.playing(state) if not jail.of(x) and rpgpaths.spot_of(state, s) != here
                  and _where(rpgpaths.seated(rpgpaths.unseated(state), s)) == _where(state)), None)
    return state if again is None else come_together(state, again, True)


def freed(state, how):
    """Released without a scene of one's own: the page says it, and shows the options of the place where this one is now. Saves."""
    state["player"]["freed"] = how
    save_state(state)
    last = rpgpaths.load_json(rpgpaths.LATEST_SCENE_PATH)
    if not state.get("spots") and isinstance(last, dict):
        rpgpaths.save_json(rpgpaths.LATEST_SCENE_PATH, last | {"actions": state.get("offers") or []})


def serve():
    """One round in the cell is over -> what there is to tell, '' as long as it goes on. Saves."""
    state, p = _need_char()
    j = jail.of(p)
    if not j:
        return ""
    if j.pop("fresh", None):  # the round of the arrest does not count
        save_state(state)
        return ""
    if j["left"] > 1:
        j["left"] -= 1
        save_state(state)
        return ""
    state = set_free(state, "served")
    save_state(state)
    return f"THE SENTENCE IS OVER: {state['player'].get('name')} has served it, gets everything back, is free and at {_where(state)[1]} again (booked already)."


def face_jail(move, test=None, creative=False):
    """A way out of the cell. test = [skill, DV] of an idea, creative = the game master finds it especially clever."""
    state, p = _need_char()
    j = jail.of(p)
    if not j or foes(state):
        print("There is no cell to get out of right now.")
        return
    if move == "sit":
        hours = j["left"] * jail.TICKS * TICK_MINUTES // 60
        advance(state, j["left"] * jail.TICKS)
        state = set_free(state, "served")
        save_state(state)
        remember_roll({"cell": "served"})
        print(f"THE PLAYER HAS SERVED THE SENTENCE: {hours} hours later they get everything back, are free and at {_where(state)[1]} (booked already). Tell in a few sentences how the time went by, then the first steps outside.")
        return
    if move == "bribe" and _int(p.get("credits")) < jail.bribe(p):
        print(f"NOT ENOUGH MONEY: a guard would take {world.money(jail.bribe(p))}. The player stays in the cell.")
        return
    skill, dv = cell_test(p, move, test, creative)
    res = check(skill, dv)
    if not res:
        return
    state, p = _need_char()
    j, (ok, _, crit) = jail.of(p), res
    if not ok:
        more = 2 if crit == "fumble" else 0 if creative else 1
        j["left"] = min(jail.MOST, j["left"] + more)
        save_state(state)
        remember_roll({"cell": "failed", "more": more, "left": j["left"]})
        print("IT DOES NOT WORK: the player is still in the cell" + (", and the guards make the sentence longer" if more else ", but nobody has noticed") + ". Tell why, and what is different now.")
        return
    j["edge"] = jail.edge(p) + 1
    if not (move or creative or crit == "crit" or j["edge"] >= jail.EDGES):
        save_state(state)
        remember_roll({"cell": "edge"})
        print("THAT WORKS, but it does not open the door yet: the player has an advantage now and is still in the cell. Tell what it is. The next idea that works gets them out.")
        return
    price = jail.bribe(p) if move == "bribe" else 0
    p["credits"] = _int(p.get("credits")) - price
    how = move if move in jail.LEGAL else "talk" if not move and skill in jail.TALKERS else "escape"
    along = [str(x.get("name")) for _, x in rpgpaths.table(state)] if how == "escape" else []
    state = set_free(state, how)
    save_state(state)
    remember_roll({"cell": "out", "how": how} | ({"hush": price} if price else {}))
    print(f"THE PLAYER IS OUT{' together with ' + ', '.join(along) if along else ''} and has everything back, near {_where(state)[1]} (booked already"
          + (f", {world.money(price)} paid, no credits in DO" if price else "") + "). "
          + ("The police let them go, nothing is held against them any more." if how in jail.LEGAL else "It is an escape: they are wanted even more now.") + " Tell how it went.")


def cell(what):
    """In a group: sit it out and watch, or try something after all. When nobody is left outside, the time passes for all of them at once."""
    state, p = _need_char()
    if not jail.of(p) or foes(state):
        print("NOT DONE: not in a cell.")
        return
    p["jail"]["sit"] = what == "sit"
    save_state(state)
    others = rpgpaths.playing(state)
    if what != "sit" or not all(jail.sits(x) for _, x in others):
        print("SITS IT OUT" if what == "sit" else "TRIES SOMETHING")
        return
    advance(state, max(jail.of(x)["left"] for x in [p, *(x for _, x in others)]) * jail.TICKS)
    save_state(state)
    for s in [state.get("seat") or rpgpaths.HOST, *(s for s, _ in others)]:
        with rpgpaths.sitting(s):
            mine_ = set_free(load_state(), "served")
            note(mine_, "served the sentence in the cell, is free and has everything back")
            freed(mine_, "served")
    print("SERVED: free again")


def _inmate(state, name):
    return next(((s, x) for s, x in rpgpaths.others(state) if jail.of(x) and any(same(name, n) for n in (x.get("name"), x.get("handle"), str(x.get("name")).split(" ")[0]) if n)), (None, None))


def bail(name):
    """One of the group pays for another one, from wherever they are."""
    state, p = _need_char()
    seat, x = _inmate(state, name)
    if x is None:
        print(f"NOT DONE: '{name}' is in no cell.")
        return
    price = jail.bail(x)
    if _int(p.get("credits")) < price:
        print(f"NOT ENOUGH MONEY: the bail is {world.money(price)}. Nothing changed.")
        return
    p["credits"] = _int(p.get("credits")) - price
    note(state, f"paid {world.money(price)} bail for {x.get('name')}")
    save_state(state)
    with rpgpaths.sitting(seat):
        theirs = set_free(load_state(), "bail")
        note(theirs, f"been released from the cell, {p.get('name')} has paid the bail")
        freed(theirs, "bail")
    print(f"RELEASED: {x.get('name')}, {world.money(p['credits'])} left")


def free(name):
    """The scene gets one of the others out of a cell: only after a hard roll in this turn."""
    state, _ = _need_char()
    seat, x = _inmate(state, name)
    if x is None or jail.of(state["player"]):
        print(f"NOT DONE: '{name}' can't be freed.")
        return
    if not any(r.get("ok") and _int(r.get("dv")) >= jail.LEAST for r in rpgpaths.load_dict(rpgpaths.OPEN_TURN_PATH).get("rolls") or [] if isinstance(r, dict)):
        print(f"NOT DONE: getting {x.get('name')} out takes a successful roll of {jail.LEAST} or more in this turn. They are still in the cell.")
        return
    with rpgpaths.sitting(seat):
        theirs = set_free(load_state(), "rescue")
        note(theirs, "been broken out of the cell by the others")
        save_state(theirs)
    state = load_state()
    if rpgpaths.spot_of(state, seat) != rpgpaths.spot_of(state, state.get("seat") or rpgpaths.HOST):
        save_state(come_together(state, seat, False))
    remember_roll({"cell": "freed", "whom": x.get("name")})
    print(f"FREED: {x.get('name')} is out and with the player, and wanted")


# --------------------------------------------------------------------------
# Crimes and those who have seen them
# --------------------------------------------------------------------------
def misdeed():
    """After the dice of an action: was that against the law, and has somebody seen it? Prints what the game master has to know."""
    state, turn = load_state(), rpgpaths.load_dict(rpgpaths.OPEN_TURN_PATH)
    rolls = [r for r in turn.get("rolls") or [] if isinstance(r, dict) and not r.get("who")]
    r, p = next((r for r in rolls if "on" in r), None), state["player"]
    if not r or turn.get("said") or foes(state) or controlled(state) or jail.of(p) or any("crime" in x for x in rolls):
        return
    kind = law.crime(turn.get("action"), r["on"], [x["name"] for x in present(state)])
    if kind and law.witness(p):  # the one who is watching anyway has seen that as well
        p["witness"]["crime"] = max(kind, p["witness"]["crime"], key=law.weight)
        save_state(state)
    elif kind:
        offend(state, kind, bool(r.get("ok")), r.get("crit"), str(turn.get("action")))


def offend(state, kind, ok, crit, text, besides=""):
    """A crime was committed. besides = somebody who can't be the witness of it. Saves and prints."""
    p, spot, what = state["player"], mapview.map_data(state)[2], law.label(kind, "en")
    if not law.EYES.get(police.here(state) or "place"):
        return  # nobody there who would call the police
    if not law.seen(police.here(state), kind, ok, crit, has(p, "ghost")):
        remember_roll({"crime": kind})
        return
    around = [x["name"] for x in present(state) if x.get("how") == "here" and not same(x["name"], besides)]
    officer = next((n for n in around if police.is_one(n)), None)
    if officer:
        law.charge(p, None, _int(state.get("world_tick")), kind)
        p["control"], state["patrol"] = {"node": spot}, _int(state.get("world_tick"))
        save_state(state)
        remember_roll({"crime": kind, "caught": officer})
        print(f"CAUGHT IN THE ACT: {officer} has seen the player's crime ({what}) and stands in front of them. The screen has buttons for the answer: do not decide how it ends.")
        return
    mood = lambda n: _int((ties.find(p, n)[1] or {}).get("mood"))  # noqa: E731
    free = [n for n in around if mood(n) < 2 and not (ok and re.search(rf"(?<!\w){re.escape(n)}(?!\w)", text, re.I))]  # friends keep quiet, and the victim has noticed nothing if it worked
    name = random.choice(free) if free and random.random() < 0.6 else ""
    p["witness"] = {"name": name, "crime": kind, "node": spot, "left": law.PATIENCE, "fresh": True}
    save_state(state)
    remember_roll({"crime": kind, "seen": name})
    print(f"A CRIME ({what}), AND SOMEBODY HAS SEEN IT: {name or 'a stranger who fits this place, bring them in now'}. They stare at the player and have not called the police ({police.word()}) yet: "
          "end the scene with that look and do not decide what they do." + ("" if name else " Add this line at the end: WITNESS: <what to call them, 1-3 words, as in their voice tag>"))


def watched(state):
    """Does somebody who has seen a crime wait for what this player does about it?"""
    w = law.witness(state.get("player"))
    return bool(w) and not w.get("fresh") and not foes(state) and not controlled(state) and w.get("node") == mapview.map_data(state)[2]


def witness_move(state, text, said=None, test=None):
    """What an action means for the witness -> one of law.MOVES | None: it has nothing to do with them."""
    name = str(law.witness(state["player"]).get("name") or "")
    if said:
        if not same(said.get("to") or "", name):  # to somebody else, or to nobody
            return None
        return "pay" if police.BRIBE.search(text) else "scare" if law.WORDS["threat"].search(text) or law.WORDS["murder"].search(text) else "talk"
    if not (law.WITNESS.search(text) or name and re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text, re.I)):
        return None
    on = test[0] if test else deed(text, sure=True)
    if police.BRIBE.search(text) and not test:
        return "pay"
    return "stop" if on in ("Melee", "Shooting") else "scare" if on == "Intimidation" or law.WORDS["threat"].search(text) else "talk" if on in ("Persuasion", "Streetwise") or not on and police.TALK.search(text) else None


def face_witness(move, test=None, text=""):
    """The player deals with whoever has seen it. test = [skill, DV] that was on the button of an idea of the game master."""
    state, p = _need_char()
    w = law.witness(p)
    if not watched(state) or move not in law.MOVES:
        print("Nobody has seen anything.")
        return
    who, kind, price = w["name"], w["crime"], law.hush(p)
    if move == "pay":
        if _int(p.get("credits")) < price:
            print(f"NOT ENOUGH MONEY: {who} wants {world.money(price)} to forget it and still waits.")
            return
        p["credits"] = _int(p.get("credits")) - price
        p.pop("witness")
        save_state(state)
        remember_roll({"quiet": who, "hush": price})
        print(f"{who} takes {world.money(price)} (booked already, no credits in DO) and has seen nothing. Tell how.")
        return
    mood = _int((ties.find(p, who)[1] or {}).get("mood"))
    res = check(*(test or law.test(p, move, mood)))
    if not res:
        return
    state, p = _need_char()
    p.pop("witness", None)
    blow = ("murder" if law.WORDS["murder"].search(text) else "assault") if move == "stop" else None
    if not res[0]:
        n = law.charge(p, w["node"], _int(state.get("world_tick")), kind, *([blow] if blow else []))
        save_state(state)
        remember_roll({"reported": who, "stars": n})
        print(f"{who} GETS AWAY AND CALLS THE POLICE ({police.word()}): the player is wanted now (booked already). Nobody has arrived yet. Tell it.")
        return
    if move == "scare" and who != i18n.t("eye_somebody"):  # the next nameless one is somebody else
        ties.feel(p, who, False, "was threatened to keep quiet")
    save_state(state)
    remember_roll({"quiet": who})
    print(f"{who} " + ("is stopped and will tell nobody" if blow else "is frightened and keeps quiet" if move == "scare" else "understands and keeps quiet") + ". Tell how.")
    if blow and law.weight(blow):
        offend(state, blow, True, res[2], text, besides=who)


def eyes(named):
    """At the end of a scene: a witness gets their name, and one who has waited long enough or was left behind calls the police.
    named = the WITNESS lines -> [(title, text, kind)] for the screen."""
    state = load_state()
    p = state.get("player") or {}
    w, spot = law.witness(p), mapview.map_data(state)[2]
    if not w or foes(state):
        return []
    if w.pop("fresh", None):
        name = " ".join(re.sub(r'["“”„*_`\[\]<>|]', "", named[-1]).split())[:40] if named and not PLACEHOLDER.search(named[-1]) else ""
        everyone = [n for x in everybody(state) for n in (x.get("name"), x.get("handle")) if n]
        if not w.get("name"):
            w["name"] = name if name and not NOBODY.fullmatch(name) and not any(same(name, n) for n in everyone) else i18n.t("eye_somebody")
        if w.get("node") == spot and not any(same(w["name"], x["name"]) for x in present(state)):
            state["present"] = [*present(state), {"name": w["name"], "how": "here"}][-PRESENT_MAX:]
    elif not controlled(state):
        w["left"] = _int(w.get("left")) - 1
    if w.get("node") == spot and _int(w.get("left")) > 0:
        save_state(state)
        return []
    p.pop("witness")
    n = law.charge(p, w.get("node"), _int(state.get("world_tick")), w["crime"])
    note(state, f"been reported to the police ({police.word()}) by {w['name']} for {law.label(w['crime'], 'en')} and is wanted now")
    save_state(state)
    return [(i18n.t("reported_title", stars="★" * n), i18n.t("reported_text", who=w["name"], what=law.label(w["crime"])), "error")]


FAINTED = re.compile(r"bewusstlos|bewußtlos|ohnmächtig|unconscious|knocked out|passed out", re.I)


def awake(state):
    """Whoever is up again is no longer called unconscious, not even in the words of the game master."""
    p = state["player"]
    p["conditions"] = [c for c in p.get("conditions") or [] if c != i18n.t("cond_down") and not FAINTED.search(str(c))]


def come_round(state, action=""):
    """The turn after going down: the story goes on, at a price. Nobody is stuck at 0."""
    p, beaten_by = state["player"], [str(x.get("name")) for x in (state.get("fight") or {}).get("foes") or []]
    price, hours = _int(p.get("credits")) // 4, 8 * TICK_MINUTES // 60
    p |= {"hp": max(1, _int(p.get("max_hp")) // 3), "credits": _int(p.get("credits")) - price}
    awake(state)
    for _, x in rpgpaths.table(state):  # nobody was left standing: the hours have passed for all of them
        if _int(x.get("hp")) <= 0:
            x |= {"hp": max(1, _int(x.get("max_hp")) // 3), "credits": _int(x.get("credits")) * 3 // 4}
            awake({"player": x})
    broken = flesh.injure(p)
    late = bool(action) and action != i18n.t("wake_up")  # typed all the same: it must not vanish without a word
    state["fight"] = None
    advance(state, 8)
    save_state(state)
    if broken:
        remember_roll({"injury": broken})
    remember_roll({"woke": hours, "lost": price, "late": late} | ({"luck": p["luck"]["cur"]} if late and lucky(p) else {}))
    place = state["location"].get("name") if isinstance(state.get("location"), dict) else state.get("location")
    cell_ = any(map(police.is_force, beaten_by)) and not jail.of(p)
    if cell_:  # the police do not leave anybody lying there
        for x in everybody(state):
            if not law.stars(x):
                law.charge(x, None, _int(state.get("world_tick")), "assault")
        lock_up(state, together=True)
        state = load_state()
        remember_roll({"arrested": (jail.of(state["player"]) or {}).get("left"), "gone": []})
        print("" + ("The action above did NOT happen, the player was unconscious already. " if late else "") + f"{hours} HOURS LATER the player comes round, badly hurt, {world.money(price)} poorer (booked already). "
              + ARRESTED.format(who=police.word(), why=", ".join(law.wanted_for(state["player"], "en")) or "the fight"))
        return
    print("" + ("The action above did NOT happen, the player was unconscious already. " if late else "")
          + f"{hours} HOURS LATER the player comes round, badly hurt, {world.money(price)} poorer{' and with an injury: ' + flesh.label(broken, 'en') if broken else ''} (booked already, no credits or damage in DO). "
          f"Begin with one sentence on how it ended before everything went black. The player wakes up where they fell: {place}. Do not take them "
          "to another place. Tell who robbed or helped them meanwhile, and why. It has consequences.")


def damage(spec, ap=False):
    state, p = _need_char()
    raw, txt = roll(spec)
    armor = 0 if ap else armor_value(p)
    taken = max(0, raw - armor) if raw <= 0 else max(1, raw - armor)  # every hit hurts a little
    stays = 0 < _int(p.get("hp")) <= taken and spend(state, "laststand", "day")
    p["hp"] = 1 if stays else max(0, _int(p.get("hp")) - taken)
    conds = p.setdefault("conditions", [])
    down = i18n.t("cond_down")
    msg = f"DAMAGE {txt}" + (f" − armor {armor} = {taken}" if armor else "") + f" → HP {p['hp']}/{p.get('max_hp')}"
    if p["hp"] == 0:
        helped = bool(standing(state))
        remember_roll({"fell": bool(foes(state))} | ({"helped": True} if helped else {}))
        if not helped:
            state["fight"] = None  # they have won
        if down not in conds:
            conds.append(down)
        msg += (". DOWN: out of action. Not dead: someone can save, capture or rob them. Death only if the "
                "situation is truly lethal and nobody helps.")
    elif _hurt(p):
        msg += ". Badly hurt: -1 on all checks."
    save_state(state)
    if stays:
        remember_roll({"talent": "laststand"})
        msg += " Should have gone down, but stays on their feet."
    print(msg)


def heal(spec, times=1, extra=None):
    state, p = _need_char()
    rolls = [roll(x) for _ in range(times) for x in (spec, extra) if x]
    amount, txt = sum(r[0] for r in rolls), " + ".join(r[1] for r in rolls)
    before = _int(p.get("hp"))
    p["hp"] = min(_int(p.get("max_hp")), before + max(0, amount))
    if p["hp"] > 0:
        awake(state)
    save_state(state)
    print(f"HEAL {txt} → HP {before} → {p['hp']}/{p.get('max_hp')}")


def luck():
    """Switches luck on or off for the next check. The point is gone when the dice fall."""
    state, p = _need_char()
    lk = p["luck"] = p["luck"] if isinstance(p.get("luck"), dict) else {"cur": luck_max(p), "max": luck_max(p)}
    if _int(lk.get("cur")) <= 0:
        print("No luck left. It comes back after a night's rest, and with a finished job.")
        return
    lk["on"] = not lk.get("on")
    save_state(state)
    print(f"LUCK {'ON' if lk['on'] else 'OFF'} for the next check ({lk['cur']} left)")


def rest():
    """A night in safety: luck is full again, half of the hit points come back."""
    state, p = _need_char()
    if foes(state):
        print("NOT DONE: no rest in the middle of a fight.")
        return
    healed = sleep(p)
    p["conditions"] = [c for c in p.get("conditions") or [] if c != i18n.t("cond_down")]
    for _, x in rpgpaths.table(state):  # the group sleeps at the same place
        sleep(x)
        awake({"player": x})
    advance(state, 16)
    save_state(state)
    print(f"RESTED: HP {p['hp']}/{p.get('max_hp')}, luck {luck_max(p)}, 8 hours later" + (f", healed: {', '.join(map(flesh.label, healed))}" if healed else ""))


def sleep(p):
    """What a night in safety does to one of them -> [injuries that are gone]. Changes `p`."""
    p["luck"], p["used"] = {"cur": luck_max(p), "max": luck_max(p)}, {}
    p.pop("cool", None)
    whole = _int(p.get("max_hp"))
    p["hp"] = whole if has(p, "fastheal") else min(whole, max(0, _int(p.get("hp"))) + (whole + 1) // 2)
    old = flesh.injuries(p)
    healed = old if has(p, "fastheal") else old[:1]
    if healed:
        p["injuries"] = old[len(healed):]
    if flesh.humanity(p) < flesh.most(p):
        flesh.change(p, flesh.REST)
    if _int((p.get("skills") or {}).get("Tech")) > 0:
        mend(p)
    return healed


def mend(p):
    """The armor is as good as new. Changes `p` -> how many points that were."""
    worn = [x for x in p.get("inventory") or [] if isinstance(x, dict) and x.get("wear")]
    n = sum(_int(x.pop("wear")) for x in worn)
    if n:
        dress(p)
    return n


def healer_here(state):
    """Somebody who treats bodies: a ripperdoc, or a clinic."""
    return doctor_here(state) or next((s for s in shops_here(state) if s.get("fixed") and "implant" in (s.get("kinds") or []) and len(s["kinds"]) <= 3), None)


def service(what):
    """therapy, treat, repair: paid on the shop page, without a turn."""
    state, p = _need_char()
    s = next((x for x in shops_here(state) if "armor" in (x.get("kinds") or [])), None) if what == "repair" else healer_here(state)
    n = sum(_int(x.get("wear")) for x in p.get("inventory") or [] if isinstance(x, dict)) if what == "repair" else len(flesh.injuries(p)) if what == "treat" else flesh.most(p) - flesh.humanity(p)
    if not s or not n:
        print("NOT DONE: " + ("nobody here does that." if not s else "there is nothing to do."))
        return
    price = {"repair": flesh.REPAIR_COST * n, "treat": flesh.TREAT_COST * n, "therapy": flesh.THERAPY_COST}[what]
    if _int(p.get("credits")) < price:
        print(f"NOT ENOUGH MONEY: that costs {world.money(price)}. Nothing changed.")
        return
    p["credits"] = _int(p.get("credits")) - price
    if what == "repair":
        mend(p)
        done = "had the armor repaired"
    elif what == "treat":
        done = "had treated: " + ", ".join(map(flesh.label, flesh.injuries(p)))
        p["injuries"] = []
    else:
        got = flesh.change(p, flesh.d6(flesh.THERAPY))
        advance(state, flesh.THERAPY_TICKS)
        done = f"spent hours in therapy (humanity +{got})"
    note(state, f"{done} at {s['name']} for {world.money(price)}")
    save_state(state)
    print(f"DONE: {done}, {world.money(p['credits'])} left")


def feelings(judged):
    """What the second opinion says about the heart of a scene, once a day each -> (title, text, kind) for the screen | None. Saves."""
    state = load_state()
    p, day = state.get("player") or {}, _int(state.get("world_tick"))
    seen = p.get("heart") if isinstance(p.get("heart"), dict) else {}
    for kind, sign, need in (("cruel", -1, 0.95), ("warm", 1, 0.9)):
        if (judged.get(kind) or 0) > need and (kind not in seen or day - _int(seen[kind]) >= A_DAY):
            n = flesh.change(p, sign * flesh.d6(1))
            if n:
                p["heart"] = seen | {kind: day}
                save_state(state)
                return i18n.t("humanity_title", n=f"{n:+d}"), i18n.t("humanity_" + kind), "success" if n > 0 else "warning"
    return None


# --------------------------------------------------------------------------
# Abilities
# --------------------------------------------------------------------------
def learn(aid):
    state, p = _need_char()
    if aid not in abilities.open_to(p):
        print(f"NOT DONE: '{aid}' can't be learned now. It takes level {abilities.SKILL_NEEDED} of its skill.")
        return
    price = abilities.cost(p)
    if _int(p.get("xp")) < price:
        print(f"Not enough XP: that costs {price} XP, has {_int(p.get('xp'))}.")
        return
    p["xp"] = _int(p.get("xp")) - price
    acquire(p, aid)
    save_state(state)
    print(f"LEARNED: {abilities.label(aid)} (-{price} XP, {p['xp']} left)")


def acquire(p, aid):
    """One more ability. Changes `p`."""
    p["abilities"] = [*abilities.of(p), aid]
    if aid == "fortune":
        lk = p["luck"] if isinstance(p.get("luck"), dict) else {"cur": LUCK_MAX}
        p["luck"] = lk | {"cur": _int(lk.get("cur")) + 1, "max": luck_max(p)}


def practice(state, p, sid, brilliant):
    """Doing is learning: a success with a skill counts, enough of them or a double six bring an ability of it for nothing. Saves.
    -> what the game master has to know about it, mostly ''."""
    ahead = abilities.next_deed(p, sid)
    if not ahead or _int((p.get("skills") or {}).get(sid)) < 1:
        return ""
    aid, done, need = ahead
    won = brilliant or done + 1 >= need
    p["deeds"] = (p["deeds"] if isinstance(p.get("deeds"), dict) else {}) | {sid: 0 if won else done + 1}
    if won:
        acquire(p, aid)
        p["earned"] = [*abilities.earned(p), aid]
    save_state(state)
    if not won:
        return ""
    remember_roll({"unlocked": aid})
    return (f". On top the player has just LEARNED something for good by doing this: {i18n.t('ability_' + aid, 'en')} ({i18n.t(f'ability_{aid}_info', 'en')}) "
            "Tell in one sentence how they notice it, without rules or numbers, and add this line at the end: ABILITY: <a name for it that fits this scene and this world, 1-3 words> | <what it looks like, one short sentence>")


def christen(lines):
    """The name the game master has found for what was learned in this turn. Without one it keeps its plain name."""
    turn = rpgpaths.load_dict(rpgpaths.OPEN_TURN_PATH)
    new = [r for r in turn.get("rolls") or [] if isinstance(r, dict) and r.get("unlocked") in abilities.every() and not r.get("name")]
    state = load_state()
    p = state.get("player") or {}
    for r, line in zip(new, lines):
        name, _, look = (" ".join(re.sub(r'["“”„*_`\[\]]', "", x).split()) for x in line.partition("|"))
        taken = [abilities.label(x, q) for x in abilities.every() for q in (None, p)]
        if not re.search(r"\w", name) or len(name) > 40 or PLACEHOLDER.search(line) or any(same(name, x) for x in taken):
            continue
        p["ability_names"] = (p["ability_names"] if isinstance(p.get("ability_names"), dict) else {}) | {r["unlocked"]: {"name": name, "look": look[:160]}}
        r["name"] = name
        save_state(state)
        rpgpaths.save_json(rpgpaths.OPEN_TURN_PATH, turn)


def breathe():
    """A turn of this player is over: what was used needs one round less, the police forget slowly, and the sky moves on. -> what there is to tell about the cell."""
    state = load_state()
    p = state.get("player") or {}
    calmer = law.fade(p, _int(state.get("world_tick")), A_DAY) if law.stars(p) and not jail.of(p) else False
    cool = p.pop("cool", None)
    left = {x: abilities.waits({"cool": cool}, x) - 1 for x in cool if abilities.waits({"cool": cool}, x) > 1} if isinstance(cool, dict) else {}
    if left:
        p["cool"] = left
    sky = weather.goes_on(state, 1 + len(rpgpaths.playing(state)), not foes(state))
    if calmer or cool is not None or sky:
        save_state(state)
    return serve()


def ability_left(state, aid):
    """Can this active ability be used right now?"""
    p = state["player"]
    if aid not in abilities.ACTIVE or not has(p, aid) or not abilities.fitting(aid, bool(foes(state))) or _int(p.get("hp")) <= 0 or controlled(state):
        return False
    return ready(p, aid) if abilities.ACTIVE[aid][1] == abilities.DAY else not abilities.waits(p, aid)


def use_ability(aid):
    """An active ability -> did it take the opponents' chance to strike? Those that are the action of a turn print what the game master tells."""
    state, p = _need_char()
    if not ability_left(state, aid):
        print(f"NOT DONE: '{aid}' can't be used now.")
        return False
    _, rest, _, turn = abilities.ACTIVE[aid]
    if rest == abilities.DAY:
        spend(state, aid, "day")
    else:
        p["cool"] = (p["cool"] if isinstance(p.get("cool"), dict) else {}) | {aid: rest + turn}  # the round it is used in does not count
    save_state(state)
    up, name = foes(state), abilities.label(aid, p)
    print(f"ABILITY {name}:")
    if aid == "whirl":
        w, skill = weapon_at_hand(p)
        blade = w["name"] if w and skill == "Melee" else other_weapon(p, "Melee")
        for x in sorted(up, key=lambda x: x["hp"])[:3]:
            if find_foe(load_state(), x["name"]):
                attack(blade, target=x["name"])
        return False
    if aid == "breakaway":
        get_away()
        return True
    if aid in ("suppress", "vanish"):
        if aid == "suppress":
            res = check("Shooting", DV_NORMAL)
            if not (res and res[0]):
                return False
            state = load_state()
            if isinstance(state["fight"].get("targets"), dict):  # it keeps all of them down, not only those who aim at this player
                state["fight"]["targets"] = {}
        else:
            mine(state)["hidden"] = True
        mine(state)["aim"] = True
        save_state(state)
        print("Nobody strikes at the player in this round, the next attack is aimed." if aid == "vanish" else "The opponents keep their heads down, nobody strikes in this round. The next attack is aimed.")
        return True
    if aid == "overload":
        x, (n, txt) = max(up, key=lambda x: x["hp"]), roll("2d6")
        x["hp"] = max(0, x["hp"] - n)
        remember_roll({"talent": aid, "hurt": n, "foe": x["name"], "down": not x["hp"]})
        print(f"{x['name']} takes {n}, armor does not help" + (" and is DOWN, out of the fight." if not x["hp"] else ", still standing."))
        print(settle_fight(state))
        return False
    if aid == "ceasefire":
        res = check("Persuasion", flee_dv(state) + 1)
        if not (res and res[0]):
            return False
        state = load_state()
        state["fight"] = None
        save_state(state)
        print("The fight is over: both sides lower their weapons and nobody has won (no loot). Tell what the opponents want for it or what they have understood.")
        return True
    if aid == "facedown":
        x = max((x for x in up if x["level"] != "boss"), key=lambda x: (list(FOES).index(x["level"]), x["hp"]), default=None)
        res = check("Intimidation", foe_stats(x)["dv"] if x else 14)
        if not (res and res[0]):
            return False
        state = load_state()
        if x:
            state["fight"]["foes"] = [y for y in state["fight"]["foes"] if y["name"] != x["name"]]
            if not foes(state):
                state["fight"] = None
            save_state(state)
            remember_roll({"talent": aid, "gone": x["name"]})
        print((f"{x['name']} backs off and is gone, not beaten. " if x else "") + "The others hesitate, nobody strikes in this round.")
        return True
    if aid == "insight":
        remember_roll({"talent": aid})
        print("In this scene the player understands something nobody has told them: give them ONE true, concrete and useful clue for what they are after right now (a quest, somebody's secret, a way in). "
              "It is really so from now on. No roll.")
        return False
    told = instant(state, p, aid)
    note(state, f"used {name}: {told}")
    save_state(state)
    print(told)
    return False


def instant(state, p, aid):
    """Those that work at once, without a turn. Changes `state` -> what came of it."""
    if aid in ("secondwind", "surgery"):
        who = min(everybody(state), key=lambda x: _int(x.get("hp")) / max(1, _int(x.get("max_hp")))) if aid == "surgery" else p
        n = roll("2d6" if aid == "surgery" else "1d6+2")[0]
        before = max(0, _int(who.get("hp")))
        who["hp"] = min(_int(who.get("max_hp")), before + n)
        awake({"player": who})
        gone = [flesh.label(x) for x in flesh.injuries(who)] if aid == "surgery" else []
        if gone:
            who["injuries"] = []
        return f"{who.get('name')} heals {who['hp'] - before} HP" + (f", treated: {', '.join(gone)}" if gone else "")
    if aid == "analyse":
        state["fight"]["analysed"] = True
        return "the weak points of the opponents are known, +2 on attacks in this fight"
    if aid == "favour":
        mine(state)["ally"] = 3
        return "somebody who owed the player a favour has come and fights on their side for three rounds"
    if aid == "fieldrepair":
        mend(p)
        return "the armor is as good as new and protects better for a day"
    if aid == "masterkey":
        p["focus"] = {"Security": 4}
        return f"full concentration, +{dict(weights(p, 'skill', 'Security')).get('ability_masterkey')} on the next lock, alarm or trap"
    p["shortcut"] = True
    return "knows a way without patrols that takes no time, for the next trip"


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
        print(f"NOT ENOUGH MONEY: has {world.money(have)}, needs {-d}. Nothing changed.")
        return
    p["credits"] = have + d
    save_state(state)
    print(f"MONEY {have} {d:+d} = {world.money(p['credits'])}")


def payments(state):
    found = (state or {}).get("payments")
    return [x for x in found if isinstance(x, dict)] if isinstance(found, list) else []


GAIN = ((9, 100), (11, 300), (13, 600), (99, 1200))  # what a roll against this difficulty can bring at most
NO_GAIN = ("Melee", "Shooting", "Toughness", "attack")  # skills nobody earns anything with by a roll alone
JOB_PAY, JOB_OPEN = 1000, 300  # the most a job can pay, and one nobody has named a price for
TRIFLE = 10  # what a trader would give for it: a find of no importance
MONEY_ITEM = re.compile(r"\d[\d.,' ]*\s*(?:cr|credits?|eddies|€|\$|dollars?|euros?|gold|silver|coins?|münzen|gulden|taler)\b|\bcred\W?(?:sticks?|chips?)\b|\b(?:cash|money|banknotes?|bargeld|geld\w*|geldbörse|wallet|purse)\b", re.I)


def allowed_gain(state):
    """How much the game master may hand out in this turn. Money and things of value are never just found or claimed: they take a
    fitting roll that succeeds. What a job pays is agreed on before and booked by quest(), the loot of a fight by settle_fight()."""
    rolls = [r for r in rpgpaths.load_dict(rpgpaths.OPEN_TURN_PATH).get("rolls") or [] if isinstance(r, dict)]
    if foes(state) or any("hit" in r or "won" in r or "foes" in r for r in rolls):
        return 0
    return max((next(most for dv, most in GAIN if _int(r.get("dv"), 10) <= dv) for r in rolls if r.get("ok") and r.get("on") not in NO_GAIN and "on" in r), default=0) \
        + sum(JOB_OPEN for q in state.get("quests") or [] if isinstance(q, dict) and q.get("paid") is False)


def haggled():
    return any(r.get("ok") and r.get("on") not in NO_GAIN for r in rpgpaths.load_dict(rpgpaths.OPEN_TURN_PATH).get("rolls") or [] if isinstance(r, dict) and "on" in r)


def is_money(name):
    currency = str(world.current().get("currency") or "")
    return bool(MONEY_ITEM.search(name) or len(currency) > 1 and re.search(rf"\d\s*{re.escape(currency)}\b", name, re.I))


def item_gain(args):
    """What a trader would pay for an 'item add …' of the game master."""
    pos, kw = _opts(args[2:])
    qty = max(1, _int(pos.pop().strip("xX×"))) if len(pos) > 1 and re.fullmatch(r"[xX×]?[0-9]{1,6}[xX×]?", pos[-1]) else 1
    name = " ".join(pos)
    known = world.known(name)
    it = next((x for x in (load_state()["player"].get("inventory") or []) if isinstance(x, dict) and str(x.get("name", "")).lower() == name.lower()), None) or (
        world.make_item(known["kind"], known["tier"], known["name"]) if known and not kw else kw)
    return qty * sell_price(it)


PAID_SCENES = 6  # so long the same price counts as the same payment


def paid_lately(n):
    """Has the game master taken the same amount in one of the last scenes? Models book a price when it is named, again
    when it is agreed and again when it is paid."""
    import hud
    ids = [_int(s.get("id")) for s in hud.history(PAID_SCENES + 1)]
    past = [x for x in payments(load_state()) if x.get("n") == n and x.get("done")]
    # a debt paid with the button counts at once: the scene about it comes after that
    return any((0 if x.get("owed") else 1) <= sum(i > _int(x.get("at")) for i in ids) <= PAID_SCENES for x in past)


def remember_payment(n, done=True):
    """What the game master took, gave or wanted to take: the scene shows it, and the player can put it right."""
    state = load_state()
    old = payments(state)
    at = max([int(time.time() * 1000)] + [_int(x.get("at")) + 1 for x in old])  # also the name of the entry
    state["payments"] = [*old, {"at": at, "n": n, "done": done} | ({} if done else {"again": True})][-12:]
    save_state(state)


def owe(args):
    """owe "Juna" 30 "bar tab" | owe "Juna" "a favour" | owe done "Juna"."""
    state, p = _need_char()
    if args[0].lower() in ("done", "paid", "settled"):
        turn = rpgpaths.load_dict(rpgpaths.OPEN_TURN_PATH)
        rolls = [r for r in turn.get("rolls") or [] if isinstance(r, dict)]
        entry = next((x for x in reversed(payments(state)) if x.get("done") and _int(x.get("n")) < 0 and "owed" not in x and _int(x.get("at")) >= _int(turn.get("at")) * 1000), None)
        gone, used = ties.settle(p, " ".join(args[1:]), -_int((entry or {}).get("n")), any(r.get("ok") for r in rolls) or bool(turn.get("job")))
        if not gone:
            print(f"DEBT STAYS: nothing was paid or done for {' '.join(args[1:])} in this turn.")
            return
        if entry and used:
            entry["owed"] = [ties.find(p, " ".join(args[1:]))[0], used, gone[0].get("what", "")]
        save_state(state)
        print(f"DEBT SETTLED: {', '.join(d.get('what') or '?' for d in gone)}")
        return
    pos = [x for x in args[1:] if x.lower() not in ("cr", "credits", "for", "für")]
    n = next((_int(x) for x in pos if x.isdigit()), None)
    if ties.owe(p, args[0], min(n, 5000) if n else None, " ".join(x for x in pos if not x.isdigit())):
        save_state(state)
        print(f"OWES {args[0]}: {n or '?'}")


def mood(args):
    state, p = _need_char()
    better = re.match(r"better|good|\+|besser|up", args[1], re.I)
    if not better and not re.match(r"worse|bad|-|−|schlechter|down", args[1], re.I):
        print("mood \"<name>\" better|worse \"<why>\"")
        return
    if ties.feel(p, args[0], bool(better), " ".join(args[2:])):
        save_state(state)
        print(f"MOOD {args[0]}: {ties.find(p, args[0])[1]['mood']:+d}")


def pay_back(name):
    """The button: everything the player owes somebody who is here, in money."""
    state, p = _need_char()
    name, t = ties.find(p, name)
    price, have = ties.money(t), _int(p.get("credits"))
    if not price or not any(same(name, x["name"]) for x in present(state)):
        print("NOT DONE: nothing to pay here.")
        return
    if have < price:
        print(f"NOT ENOUGH MONEY: has {world.money(have)}, needs {price}.")
        return
    gone, _ = ties.settle(p, name, price, False)
    p["credits"] = have - price
    what = ", ".join(d["what"] for d in gone if d.get("what"))
    if _int(t.get("mood")) < 0:
        ties.feel(p, name, True, "has paid")
    note(state, f"paid {name} {world.money(price)}" + (f" ({what})" if what else ""))
    save_state(state)
    remember_payment(-price)
    state = load_state()
    state["payments"][-1]["owed"] = [name, price, what]
    save_state(state)
    print(f"MONEY {have} -> {p['credits']}")


def payment(at):
    """The player takes a payment back, or makes one after all."""
    state, p = _need_char()
    entry = next((x for x in payments(state) if str(x.get("at")) == str(at)), None)
    if not entry or _int(entry.get("n")) >= 0:
        print("NOT DONE: there is no such payment.")
        return
    price, have = -_int(entry["n"]), _int(p.get("credits"))
    if not entry.get("done") and have < price:
        print(f"NOT ENOUGH MONEY: has {world.money(have)}, needs {price}.")
        return
    p["credits"] = have + price if entry.get("done") else have - price
    if isinstance(entry.get("owed"), list) and len(entry["owed"]) == 3:  # the money goes back and forth, and the debt with it
        who, n, what = entry["owed"]
        ties.owe(p, who, _int(n), what) if entry.get("done") else ties.settle(p, who, price, False)
    note(state, f"got {world.money(price)} back, booked by mistake: not paid so far" if entry.get("done") else f"paid {world.money(price)}")
    entry["done"] = not entry.get("done")
    entry.pop("again", None)
    save_state(state)
    print(f"MONEY {have} -> {p['credits']}")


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
        print("item add|use|remove|pack|unpack \"<name>\" [qty] …")
        return
    op, rest = args[0], args[1:]
    pos, kw = _opts(rest)
    if not pos:
        print("Item name missing.")
        return
    qty = max(1, _int(pos.pop().strip("xX×"))) if len(pos) > 1 and re.fullmatch(r"[xX×]?[0-9]{1,6}[xX×]?", pos[-1]) else 1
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
        known = world.known(name)
        fragile = {"fragile": "water"} if str(kw.pop("fragile", "")).lower() in ("water", "wasser") else {}
        if known and not kw:  # the story hands out something the shops have too: the same thing, the same values
            new = world.make_item(known["kind"], known["tier"], known["name"], known.get("about", ""), known.get("skill"), known.get("slot")) | fragile
            inv.append(new | ({"qty": qty} if qty > 1 else {}))
            save_state(state)
            print(f"ITEM ADDED: {known['name']} ({new['type']})")
            return
        new = {"name": name, "type": kw.get("type", "consumable" if "heal" in kw else "gear")} | fragile
        for k in ("damage", "heal", "effect"):
            if k in kw:
                new[k] = kw[k]
        part = {"body": "armor"}.get(str(kw.get("slot")).lower(), str(kw.get("slot")).lower())
        if part in world.SLOTS:
            new["slot"] = part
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
    if op in ("pack", "unpack"):
        if bool(it.get("packed")) == (op == "pack"):
            print(f"'{it['name']}' is {'packed away' if op == 'pack' else 'not packed'} already. Nothing changed.")
        elif op == "pack" and it.get("name") in (p.get("equipped") or {}).values():
            print(f"'{it['name']}' is worn or in the hand: unequip it first. Nothing changed.")
        else:
            it.pop("packed", None)
            it |= {"packed": True} if op == "pack" else {}
            save_state(state)
            print(f"PACKED AWAY: {it['name']}, safe from water" if op == "pack" else f"UNPACKED: {it['name']}")
        return
    if op == "use":
        if it.get("type") != "consumable":
            if take_out(p, [it["name"]]):
                save_state(state)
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
            heal(it["heal"], qty, "1d6" if has(p, "medic") else None)
        return
    if op == "remove":
        if have > qty:
            it["qty"] = have - qty
        else:
            inv.remove(it)
            take_off(p, it["name"])
        save_state(state)
        print(f"ITEM REMOVED: {it['name']}" + (f" x{qty}" if qty > 1 else ""))
        return
    print(f"Unknown item operation '{op}'.")


FULL_SET = 3  # so many pieces with armor protect better than the best of them alone


def dress(p):
    """What the clothes are worth together: the best piece counts, +1 for a set."""
    eq = p.get("equipped") or {}
    worn = [_int(x.get("armor")) - _int(x.get("wear")) for x in p.get("inventory") or [] if isinstance(x, dict) and x.get("name") in [eq.get(s) for s in world.SLOTS]]
    worn = [n for n in worn if n > 0]
    p["armor"] = max(worn, default=0) + (len(worn) >= FULL_SET)


def take_off(p, name):
    """-> was it in the hand or on the body?"""
    eq = p.get("equipped") or {}
    slots = [s for s in ("weapon", *world.SLOTS) if eq.get(s) and str(eq[s]).lower() == str(name).lower()]
    for s in slots:
        eq[s] = None
    if set(slots) - {"weapon"}:
        dress(p)
    return bool(slots)


def unequip(name):
    state, p = _need_char()
    host = next((c for c in ripperdoc.built_in(p) if str((c.get("addon") or {}).get("name", "")).lower() == name.lower()), None)
    if host:
        p.setdefault("inventory", []).append(host.pop("addon") | {"type": "addon"})
        save_state(state)
        print(f"UNPLUGGED: {name}")
        return
    inside = next((c for c in ripperdoc.built_in(p) if c.get("bonus") and str(c.get("name")).lower() == name.lower()), None)
    if inside:
        take_out_of_body(state, p, inside)
        return
    if not take_off(p, name):
        print(f"'{name}' is not equipped. Nothing changed.")
        return
    save_state(state)
    print(f"TAKEN OFF: {name} (armor {_int(p.get('armor'))})")


def doctor_here(state):
    return ripperdoc.at_work(state, shops_here(state))


def pay_doctor(state, p, price, what):
    """The hours on the table cost money and time. Changes `state` -> could they pay?"""
    if _int(p.get("credits")) < price:
        print(f"NOT ENOUGH MONEY: that costs {world.money(price)}. Nothing changed.")
        return False
    p["credits"] = _int(p.get("credits")) - price
    advance(state, ripperdoc.TICKS)
    note(state, what + (f" for {world.money(price)}" if price else ""))
    return True


def build_in(state, p, it):
    doctor = doctor_here(state)
    if not doctor:
        print(f"NOT DONE: only a {ripperdoc.word()} can build '{it['name']}' in, and there is none here. Known: {', '.join(ripperdoc.known(state)) or 'none yet'}. Nothing changed.")
        return
    if sum(bool(c.get("bonus")) for c in ripperdoc.built_in(p)) >= implants_max(p):
        print(f"NO ROOM: the body takes {implants_max(p)} of these, no more. Nothing changed.")
        return
    if flesh.humanity(p) < flesh.BRINK and not doctor.get("black"):
        print(f"NOT DONE: {doctor['name']} refuses, with so little humanity left ({flesh.humanity(p)}). Therapy first. Nothing changed.")
        return
    if not pay_doctor(state, p, ripperdoc.fee(it, doctor), f"had {it['name']} built in by {doctor['name']}"):
        return
    one_less(p, it)
    p["cyberware"] = [*(p.get("cyberware") or []), ripperdoc.bare(it)]
    lost = flesh.d6(flesh.loss_dice(it))
    lost = -flesh.change(p, -((lost + 1) // 2 if has(p, "coolhead") else lost))
    note(state, f"lost {lost} humanity by it ({flesh.humanity(p)}/{flesh.most(p)} left)")
    save_state(state)
    print(f"BUILT IN: {it['name']}, humanity -{lost}, {world.money(p['credits'])} left")


def take_out_of_body(state, p, c):
    doctor = doctor_here(state)
    if not doctor:
        print(f"NOT DONE: only a {ripperdoc.word()} can take '{c['name']}' out again. Nothing changed.")
        return
    if not pay_doctor(state, p, ripperdoc.FEE_MIN, f"had {c['name']} taken out by {doctor['name']}"):
        return
    p["cyberware"] = [x for x in p["cyberware"] if x is not c]
    p.setdefault("inventory", []).extend([*([c.pop("addon") | {"type": "addon"}] if c.get("addon") else []), c | {"type": "implant"}])
    save_state(state)
    print(f"TAKEN OUT: {c['name']}, {world.money(p['credits'])} left")


def one_less(p, it):
    if _int(it.get("qty"), 1) > 1:
        it["qty"] -= 1
    else:
        p["inventory"].remove(it)


def equip(name):
    state, p = _need_char()
    it = _find_item(p, name)
    if not it:
        print(f"'{name}' is not in the inventory.")
        return
    eq = p.setdefault("equipped", {"weapon": None, "armor": None})
    slot = world.slot_of(it)
    if slot == "weapon":
        eq["weapon"] = it["name"]
    elif slot in world.SLOTS:
        take_off(p, it["name"])  # an older save may have it in another place
        eq[slot] = it["name"]
        dress(p)
    elif slot == "implant":
        build_in(state, p, it)
        return
    elif slot == "addon":
        host = ripperdoc.socket(p)
        if not host:
            print(f"NOT DONE: '{it['name']}' needs an implant that is built in and has no add-on yet. Nothing changed.")
            return
        one_less(p, it)
        host["addon"] = ripperdoc.bare(it)
        save_state(state)
        print(f"PLUGGED IN: {it['name']} into {host['name']}")
        return
    else:
        print(f"'{it['name']}' can't be equipped (only weapons, armor, clothes, implants and add-ons).")
        return
    it.pop("packed", None)
    save_state(state)
    print(f"EQUIPPED: {it['name']}" + (f" (armor {p['armor']})" if it.get("armor") else ""))


SHOPS_MAX, RESTOCK = 12, 48  # ticks until half of the shelves have changed


def shops_here(state):
    """Whom the player can trade with right now. A trader belongs to the place where the story met them."""
    loc = state.get("location") if isinstance(state.get("location"), dict) else {"name": state.get("location")}
    if loc.get("area"):  # somewhere in that part of the town, not at the place itself
        loc = loc | {"node": None}
    mine = lambda s: s.get("node") == loc.get("node") if s.get("node") else s.get("place") == loc.get("name")  # noqa: E731
    return [] if foes(state) else [s for s in state.get("shops") or [] if isinstance(s, dict) and mine(s)]


def find_shop(state, name=None):
    here = shops_here(state)
    return next((s for s in here if s["name"].lower() == str(name or "").lower()), None if name else here[0] if here else None)


def open_shops(state):
    """After every scene: a shop on the map is stocked when the player comes there for the first time, traders get the place
    where they stand, and shelves change after a day. Changes `state` -> was there anything to do?"""
    loc, now = state.get("location") if isinstance(state.get("location"), dict) else {}, _int(state.get("world_tick"))
    shops, before = [s for s in state.get("shops") or [] if isinstance(s, dict)], json.dumps(state.get("shops"), sort_keys=True)
    node = next((n for n in (state.get("map") or {}).get("nodes") or [] if n.get("id") == loc.get("node") and not loc.get("area")), None)
    sells, black = world.SHOP_KINDS.get((node or {}).get("type")), (node or {}).get("type") == "blackdoc"
    if sells and not any(s.get("node") == node["id"] and s.get("fixed") for s in shops):
        shops.append({"name": short_name(node), "kinds": list(sells), "node": node["id"], "place": node["name"], "fixed": True,
                      "stock": world.stock(world.shelf(sells, black)), "tick": now} | ({"black": True} if black else {}))
    for s in shops:
        if not s.get("place"):
            s |= {"place": loc.get("name"), "node": None if loc.get("area") else loc.get("node")}
    for s in shops_here(state | {"shops": shops}):
        if now - _int(s.get("tick")) >= RESTOCK:
            old = s.get("stock") or []
            s |= {"stock": world.stock(world.shelf(s["kinds"], s.get("black")), keep=random.sample(old, len(old) // 2)), "tick": now, "haggled": None}
    if shops:
        state["shops"] = shops[-SHOPS_MAX:]
    return json.dumps(state.get("shops"), sort_keys=True) != before


def shop(args):
    """The story brings a trader: the game master says what they deal in, the goods of this world are dealt out at random."""
    state, _ = _need_char()
    name = args[0].strip()[:40]
    shops = state["shops"] = [s for s in state.get("shops") or [] if isinstance(s, dict)]
    known = next((s for s in shops if s["name"].lower() == name.lower()), None)
    if known:  # told once more, or met again somewhere else: the same goods
        if not known.get("fixed"):
            known.pop("place", None), known.pop("node", None)
            save_state(state)
        print(f"SHOP: {name} is known already and open.")
        return
    sells = world.kinds(" ".join(args[1:]))
    doctor = {"doctor": True} if ripperdoc.WORDS.search(" ".join(args)) or ripperdoc.word().lower() in " ".join(args).lower() else {}
    if doctor:
        sells = list(world.SHOP_KINDS["ripperdoc"])
    shops.append({"name": name, "kinds": sells, "stock": world.stock(world.shelf(sells)), "tick": _int(state.get("world_tick"))} | doctor)
    save_state(state)
    print(f"SHOP OPEN: {name} ({', '.join(sells)}). The screen shows the goods.")


def note(state, what):
    """Trading needs no request to the model: the next one tells it what was done in between."""
    state["since"] = [*(state.get("since") or []), what][-12:]


def buy(name, where=None):
    state, p = _need_char()
    s = find_shop(state, where)
    row = next((r for r in (s or {}).get("stock") or [] if r["item"]["name"].lower() == name.lower()), None)
    if not row:
        print(f"NOT DONE: nobody sells '{name}' here.")
        return
    price = buy_price(p, row)
    if _int(p.get("credits")) < price:
        print(f"NOT ENOUGH MONEY: {name} costs {world.money(price)}.")
        return
    p["credits"] -= price
    row["qty"] -= 1
    if row["qty"] <= 0:
        s["stock"].remove(row)
    inv = p.setdefault("inventory", [])
    same = next((x for x in inv if isinstance(x, dict) and x.get("name") == row["item"]["name"]), None)
    if same:
        same["qty"] = _int(same.get("qty"), 1) + 1
    else:
        same = dict(row["item"])
        inv.append(same)
    if same.get("type") == "implant" and s is doctor_here(state):  # whoever sells it builds it in for nothing
        same["fitting"] = s["name"]
    note(state, f"bought {row['item']['name']} from {s['name']} for {world.money(price)}")
    save_state(state)
    print(f"BOUGHT {row['item']['name']} for {price}, {world.money(p['credits'])} left")


def buy_price(p, row):
    return max(5, int(row["price"] * 0.9 / 5) * 5) if has(p, "friends") else row["price"]


def sell_price(it, p=None):
    """Traders live on the difference."""
    n = world.worth(it) * (3 if has(p or {}, "trader") else 2) // 5
    return max(1, n - n % 5) if n else 0


def in_use(p, it):
    """The only one of its kind is in the hand or on the body."""
    return it.get("name") in (p.get("equipped") or {}).values() and _int(it.get("qty"), 1) < 2


def sell(name, where=None):
    state, p = _need_char()
    s, it = find_shop(state, where), next((x for x in p.get("inventory") or [] if isinstance(x, dict) and x.get("name") == name), None)
    if not s or not it or not sell_price(it, p) or in_use(p, it):
        print(f"NOT DONE: '{name}' can't be sold here.")
        return
    price = sell_price(it, p)
    p["credits"] = _int(p.get("credits")) + price
    if _int(it.get("qty"), 1) > 1:
        it["qty"] -= 1
    else:
        p["inventory"].remove(it)
    note(state, f"sold {name} to {s['name']} for {world.money(price)}")
    save_state(state)
    print(f"SOLD {name} for {price}, {world.money(p['credits'])} now")


def haggle(where=None):
    """Once per shop and delivery: cheaper, or the trader is offended."""
    state, _ = _need_char()
    s = find_shop(state, where)
    if not s or s.get("haggled"):
        print("NOT DONE: nothing to haggle about.")
        return
    ok = check("Persuasion", DV_NORMAL, quiet=True)
    if not ok:
        return
    state = load_state()  # a talent may have been used
    s = find_shop(state, s["name"])
    s["haggled"] = "yes" if ok[0] else "no"
    for r in s.get("stock") or []:
        r["price"] = max(5, round(r["price"] * (0.85 if ok[0] else 1.1) / 5) * 5)
    note(state, f"haggled with {s['name']}: " + ("got a better price" if ok[0] else "the trader is annoyed, prices went up"))
    save_state(state)
    print(f"HAGGLED: {s['haggled']}")


JOB_XP, JOB_TIP = 2, 60


def quest(args):
    state = _need_state()
    if len(args) < 2:
        print('quest add "<title>" ["notes"] | done|fail "<title>" | note "<title>" "<notes>"')
        return
    pay = None
    if len(args) > 3 and args[-2].lower() in ("pay", "pays", "reward") and rpgpaths.number(args[-1]) is not None:
        args, pay = args[:-2], min(JOB_PAY, max(0, _int(args[-1])))
    elif args[0] == "pay" and len(args) > 2:
        args, pay = args[:-1], min(JOB_PAY, max(0, _int(args[-1])))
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
        qs.append({"title": title, "notes": notes, "status": "active"} | ({"pay": pay} if pay else {}))
        msg = f"QUEST ADDED: {title}" + (f", pays {world.money(pay)}" if pay else "")
    elif not found:
        print(f"No quest '{title}'. Active: " + ", ".join(q.get("title", "?") for q in qs if isinstance(q, dict)))
        return
    elif op in ("done", "fail"):
        if op == "fail" and str(found.get("status")).lower() in ("done", "completed"):  # it is paid: a slip of the game master takes nothing back
            print(f"Quest '{found['title']}' is done and stays so.")
            return
        news, p = found.get("status") == "active", state.get("player") or {}
        found["status"] = "done" if op == "done" else "failed"
        lk = (state.get("player") or {}).get("luck")
        if op == "done" and news and isinstance(lk, dict):  # a finished job is good for the spirit
            lk["cur"] = min(_int(lk.get("max"), LUCK_MAX), _int(lk.get("cur")) + 1)
        msg = f"QUEST {found['status'].upper()}: {found['title']}" + (
            f". The player learned from it: {JOB_XP} XP (booked already)." if op == "done" and news else "")
        if news and _int(found.get("pay")) >= flesh.REP_JOB:  # people talk about it
            for x in [p, *(x for _, x in rpgpaths.playing(state))]:
                changed = flesh.fame(x, 1 if op == "done" else -1)
                if x is p and changed:
                    remember_roll({"rep": changed, "now": flesh.rep(p)})
        if op == "done" and news:
            group = rpgpaths.playing(state)
            share = _int(found.get("pay")) // (len(group) + 1)
            for _, x in group:  # they have done it together
                x["credits"], x["xp"] = _int(x.get("credits")) + share, _int(x.get("xp")) + JOB_XP
                if isinstance(x.get("luck"), dict):
                    x["luck"]["cur"] = min(_int(x["luck"].get("max"), LUCK_MAX), _int(x["luck"].get("cur")) + 1)
            if _int(found.get("pay")):
                p["credits"] = _int(p.get("credits")) + share
            else:
                found["paid"] = False  # nobody has named a price: the game master may book a small one
            p["xp"] = _int(p.get("xp")) + JOB_XP
            if has(p, "courier"):
                p["credits"] = _int(p.get("credits")) + JOB_TIP
    elif op == "pay":
        if found.get("status") != "active" or pay is None or pay > _int(found.get("pay")) and _int(found.get("pay")) and not haggled():
            print(f"Pay of '{found['title']}' stays {world.money(_int(found.get('pay')))}: more takes a successful roll (Persuasion …).")
            return
        found["pay"] = pay
        msg = f"QUEST PAYS {world.money(pay)}: {found['title']}"
    elif op == "note":
        found["notes"] = notes
        msg = f"QUEST NOTE: {found['title']}"
    else:
        print(f"Unknown quest operation '{op}'.")
        return
    save_state(state)
    if op == "done" and news and _int(found.get("pay")):
        remember_payment(share)
        msg += f" PAY: {world.money(share)}{' for each of the group' if group else ''} (booked already)."
        if group:
            remember_roll({"shared": share, "xp": JOB_XP})
    print(msg)


def contact(name, note):
    """NPCs the player met, so the GM remembers who they are and what they want."""
    state = _need_state()
    state.setdefault("contacts", {})[name] = note
    save_state(state)
    print(f"CONTACT: {name} – {note}")


LITTLE = {"a", "an", "the", "is", "are", "your", "his", "her", "of", "in", "on", "at", "ist", "der", "die", "das", "ein", "eine", "dein", "deine", "am", "im"}


def alike(a, b):
    """The same trouble in slightly other words: "pistol grip loose", "Loose pistol grip.", "pistol grip is loose"."""
    a, b = ({w for w in re.sub(r"[\W_]+", " ", str(x)).lower().split() if w not in LITTLE} for x in (a, b))
    return bool(a) and a == b


def tidy_conditions(p):
    """Every trouble once."""
    kept = []
    for c in p.get("conditions") or []:
        if not any(alike(c, k) for k in kept):
            kept.append(c)
    return kept


def condition(args):
    """Wounds and trouble that last ('broken arm', 'marked by Kurogane'). The status line always shows them."""
    state, p = _need_char()
    op, what = (args[0], " ".join(args[1:])) if args[0] in ("add", "remove") else ("add", " ".join(args))
    conds = p.setdefault("conditions", [])
    what = what.strip(" .,;!\"'")
    hits = [c for c in conds if what.lower() == str(c).lower()] or [c for c in conds if what and (what.lower() in str(c).lower() or alike(what, c))]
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
    cur, price = _int((p.get("skills") or {}).get(sid)), upgrade_cost(p, sid)
    if not price:
        print(f"{sid} is already at the maximum ({SKILL_MAX}).")
        return
    cost, free = price
    if _int(p.get("xp")) < cost:
        print(f"Not enough XP: {sid} {cur} → {cur + 1} costs {cost} XP, has {_int(p.get('xp'))}.")
        return
    p.setdefault("skills", {})[sid] = cur + 1
    p["xp"], p["points"] = _int(p.get("xp")) - cost, points_left(p) - free
    save_state(state)
    print(f"UPGRADE {sid} {cur} → {cur + 1} (" + (f"free, {p['points']} points left)" if free else f"-{cost} XP, {p['xp']} left)"))


def contacts(state):
    """Whom the player knows -> {name: who they are}: the people from before the story, then everyone met in it. What the story
    says about somebody counts more than how it began."""
    role, met = (state.get("player") or {}).get("role"), state.get("contacts") or {}
    first = {c["name"]: c["about"] for c in world.extra("contacts") or [] if c.get("role") in (None, role)}
    return {k: v for k, v in first.items() if not any(same(k, x) for x in met)} | met


def reachable(state):
    """Who can be called from wherever the player is: only in worlds that have something to call with."""
    here = people(state)
    return [{"name": k, "how": "call"} for k in contacts(state) if not any(same(k, x["name"]) for x in here)] if world.extra("calls") else []


def status(most=None, peek=False):
    """Everything the GM needs for the next scene in a few lines; hands over waiting events once (peek: leaves them alone).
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

    p, group = state.get("player") or {}, rpgpaths.table(state)
    where = (state.get("location") or {}).get("name") if isinstance(state.get("location"), dict) else state.get("location")
    inv = newest((f"{i.get('name')}" + (f" x{i['qty']}" if i.get("qty", 1) != 1 else "")
                  for i in p.get("inventory") or [] if isinstance(i, dict)), ", ")
    quests = newest((f"{q.get('title')} ({q.get('notes', '')}{'; pays ' + world.money(q['pay']) if q.get('pay') else ''})" for q in state.get("quests") or []
                     if isinstance(q, dict) and q.get("status") == "active"), "; ")
    known = newest((f"{k}: {v}" for k, v in contacts(state).items()), "; ")
    nick = f', known as "{nickname(p)}"' if nickname(p) else ""
    print(f"{p.get('name')}{nick} ({p.get('role')}) at {where}, {state.get('world_time') or 'tick ' + str(state.get('world_tick', 0))}. "
          f"HP {p.get('hp')}/{p.get('max_hp')}, armor {armor_value(p)}, {world.money(p.get('credits', 0))}, "
          f"luck {(p.get('luck') or {}).get('cur', 0)}, XP {p.get('xp', 0)}"
          + (f", conditions: {short(', '.join(map(str, p['conditions'])))}" if p.get("conditions") else "") + "."
          + (f" Looks: {short(str(p['look']), 120)}." if p.get("look") else ""))
    if jail.of(p):
        inv = "locked away, all of it"
    if p.get("cyberware"):
        inv += "; built in: " + newest((str(c.get("name")) + (f" with {c['addon'].get('name')}" if isinstance(c.get("addon"), dict) else "") + (" (forbidden military hardware)" if c.get("military") else "")
                                        if isinstance(c, dict) else str(c) for c in p["cyberware"]), ", ")
    if ripperdoc.loose(p) and not jail.of(p):
        inv += f"; only carried and of no use until a {ripperdoc.word()} builds it in: " + ", ".join(str(x.get("name")) for x in ripperdoc.loose(p))
    if p.get("talents"):
        inv += "; known for: " + ", ".join(i18n.t(f"talent_{x}") for x in p["talents"])
    if abilities.of(p):
        inv += "; has learned: " + ", ".join(abilities.label(x, p) for x in abilities.of(p))
    hand, worn = weapon_at_hand(p)[0], [str(x) for x in ((p.get("equipped") or {}).get(s) for s in world.SLOTS) if x and not jail.of(p)]
    print(f"Gear: {inv}{'; in the hand: ' + hand['name'] if hand else ''}{'; wears: ' + ', '.join(worn) if worn else ''}. Active quests: {quests}. Contacts: {known}."
          + (f" Looking them up or calling them ({world.extra('calls')}) is always possible and never a roll." if known != "–" and world.extra("calls") and not jail.of(p) else " They have nothing with them to call anybody: that takes an idea of its own." if jail.of(p) else ""))
    if group:
        print(f"THIS IS A GROUP of {len(group) + 1} players at the same place. With {p.get('name')} are: " + "; ".join(comrade(x) for _, x in group)
              + ". Each has turns of their own: never tell what they do, decide or say now, only how the scene touches them.")
    away = [(s, x) for s, x in rpgpaths.playing(state) if s not in {y for y, _ in group}]
    if away:
        print("ELSEWHERE, not in this scene: " + "; ".join(f"{x.get('name')} is at {place_of(state, s)}" for s, x in away) + ". Nobody here sees or hears them, and nothing here happens to them.")
        held = [str(x.get("name")) for _, x in away if jail.of(x)]
        if held and not jail.of(p):
            print(f"In a cell of the police: {', '.join(held)}. Getting them out takes a successful roll of {jail.LEAST} or more by the player, at the place where they are held, and then DO: free \"<name>\" in that scene.")
    if group and state.get("newcomers"):
        print(f"NEW in the group: {', '.join(map(str, state['newcomers']))}. Let them come into this scene in a natural way, as somebody who belongs to the group.")
    sky = weather.told(state, TICK_MINUTES, most)
    if sky:
        print(sky)
    between = "; ".join(x for x in [ties.told(p, str(p.get("name")), world.money), *(ties.told(x, str(x.get("name")), world.money) for _, x in group)] if x)
    if between:
        print(f"Between them (kept by the script, words alone change nothing of it): {between}. Whoever is there remembers it and acts like it: they ask for their money, and somebody angry does no favours.")
    if isinstance(state.get("present"), list) and not foes(state):
        near, far = ([x["name"] for x in people(state) if x["how"] == how] for how in ("here", "call"))
        print((f"With the player right now: {', '.join(near)} (face to face)." if near else "Nobody is with the player.")
              + (f" Reachable from afar (radio, phone): {', '.join(far)}." if far else ""))
    if state.get("since"):
        print(f"Since the last scene the player has: {'; '.join(map(str, state['since']))} (booked already).")
    if shops_here(state):
        print(f"Can trade here with: {', '.join(s['name'] for s in shops_here(state))} (on the shop page, by themselves{', and have implants built in there' if doctor_here(state) else ''}).")
    if flesh.told(p):
        print(". ".join(flesh.told(p)) + ".")
    if controlled(state):
        print(f"A PATROL ({police.word()}) has stopped the player because of: {', '.join(police.reasons(p, 'en'))}. It stands in front of them "
              "and waits. The screen has buttons for giving in, slipping away, talking and a bribe: your ACTIONS are other ideas, and nothing is decided in this scene.")
    elif jail.of(p):
        print(f"THE PLAYER IS IN A CELL of the police ({police.word()}) for {', '.join(law.wanted_for(p, 'en')) or 'a crime'}, {jail.of(p)['left']} more rounds. Their things are locked away. "
              + ("They have an advantage already, tell it as it is. " if jail.edge(p) else "") + "Let every scene here bring up one small opportunity: a cellmate, the weakness of a guard, something forgotten, a noise, a favour. "
              f"The screen has buttons for the lock, the change of guards, talking and a bribe: your ACTIONS are other ideas that use such an opportunity, each with [<skill> {jail.LEAST} to {jail.HARDEST}], nothing is easy here. "
              "Only the script lets them out: no scene ends outside the cell, AT stays the cell.")
    elif law.stars(p):
        print(f"The player is {i18n.t('wanted_for', 'en', list=', '.join(law.wanted_for(p, 'en')))}, {law.stars(p)} of {law.MOST} (kept by the script).")
    if watched(state):
        w = law.witness(p)
        print(f"A WITNESS: {w['name']} has seen the player's crime ({law.label(w['crime'], 'en')}) and is about to call the police. The screen has buttons for talking, threatening, paying and "
              "stopping them: your ACTIONS are other ideas, and you never decide that they call or keep quiet.")
    if foes(state):
        print("FIGHT going on against: " + ", ".join(
            f"{x['name']} ({x['level']}, {'badly hurt' if x['hp'] <= x['max_hp'] / 3 else 'hurt' if x['hp'] < x['max_hp'] else 'unhurt'})" for x in foes(state)) + ".")
    events = state.get("pending_events") or []
    if events and not peek:
        print("WAITING EVENTS (weave them into this scene; they are now cleared): "
              + " | ".join(short(str(e), 200) for e in events[-MAX_WAITING:]))
        state["pending_events"] = []
        save_state(state)
    if state.get("paused"):
        print("Game is PAUSED (a new action of the player ends it).")


def comrade(p):
    """One of the other players in a few words, for the game master."""
    hand = weapon_at_hand(p)[0]
    facts = [str(p.get("role") or ""), f'known as "{nickname(p)}"' if nickname(p) else "", "DOWN, out of action" if _int(p.get("hp")) <= 0 else f"HP {p.get('hp')}/{p.get('max_hp')}",
             f"in the hand: {hand['name']}" if hand else "", f"conditions: {', '.join(map(str, p['conditions']))[:80]}" if p.get("conditions") else "",
             f"looks: {str(p['look'])[:80]}" if p.get("look") else ""]
    return f"{p.get('name')} ({', '.join(x for x in facts if x)})"


def comrade_seat(state, name):
    """The seat of one of the others by name or nickname | None."""
    return next((s for s, p in rpgpaths.table(state) if any(same(name, n) for n in (p.get("name"), p.get("handle"), str(p.get("name")).split(" ")[0]) if n)), None)


def give(name, to):
    """A thing goes to one of the others."""
    state, p = _need_char()
    it, seat = _find_item(p, name), comrade_seat(state, to)
    if not it or seat is None:
        print(f"NOT DONE: '{name}' is not in the inventory." if seat is not None else f"NOT DONE: '{to}' is nobody of the group.")
        return
    other = dict(rpgpaths.table(state))[seat]
    one = {k: v for k, v in it.items() if k not in ("qty", "packed")}
    if _int(it.get("qty"), 1) > 1:
        it["qty"] = _int(it["qty"]) - 1
    else:
        p["inventory"].remove(it)
        take_off(p, it["name"])
    inv = other.setdefault("inventory", [])
    there = next((x for x in inv if isinstance(x, dict) and x.get("name") == it["name"]), None)
    if there:
        there["qty"] = _int(there.get("qty"), 1) + 1
    else:
        inv.append(one | ({"qty": 1} if it.get("type") == "consumable" else {}))
    save_state(state)
    print(f"GIVEN: {it['name']} to {other.get('name')}")


def share_out(state):
    """A fight breaks out, or somebody joins it, while a round of the group is running: those who have not had their turn yet are gone for,
    each opponent once. Changes `state`."""
    if not rpgpaths.table(state):
        return
    fight = state["fight"]
    goals = fight["targets"] if isinstance(fight.get("targets"), dict) else {}
    fight["targets"] = goals
    busy = {name for names in goals.values() for name in names}
    left = [s for s in [state.get("seat") or rpgpaths.HOST, *(x for x, _ in rpgpaths.table(state))] if s in state["table"] and s not in (state.get("acted") or []) and _int((rpgpaths.player_at(state, s) or {}).get("hp")) > 0]
    for x in foes(state):
        if left and x["name"] not in busy:
            goals.setdefault(min(left, key=lambda s: (len(goals.get(s) or []), random.random())), []).append(x["name"])


def acted(state):
    """This player has had their turn in the running round. Changes `state`."""
    seat = state.get("seat") or rpgpaths.HOST
    if rpgpaths.playing(state) and seat not in (state.get("acted") or []):
        state["acted"] = [*(state.get("acted") or []), seat]


def place_of(state, seat):
    """The name of the place where a seat is."""
    loc = (rpgpaths.seated(rpgpaths.unseated(state), seat) or {}).get("location")
    return str((loc.get("name") if isinstance(loc, dict) else loc) or "?")


def _tidy_spots(full):
    """Places where nobody is any more are forgotten. Changes `full`, the save as it is stored."""
    used = {rpgpaths.spot_of(full, s) for s in full.get("party") or {}}
    spots = {k: v for k, v in (full.get("spots") or {}).items() if k in used and isinstance(v, dict)} if isinstance(full.get("spots"), dict) else {}
    for x in (full.get("party") or {}).values():
        if isinstance(x, dict) and x.get("at") not in spots:
            x.pop("at", None)
    full.pop("spots", None)
    if spots:
        full["spots"] = spots
    return full


def _move_all(full, old, new, seats=None):
    for s, x in (full.get("party") or {}).items():
        if isinstance(x, dict) and rpgpaths.spot_of(full, s) == old and (seats is None or s in seats):
            x["at"] = new
            if not new:
                x.pop("at")


def part_ways(state, before, stay):
    """The player has gone on, the seats in `stay` are still where they were. before = the save before the way -> the save as this player sees it."""
    old = json.loads(json.dumps({k: before[k] for k in rpgpaths.LOCAL if k in before}))
    me, full = state.get("seat") or rpgpaths.HOST, rpgpaths.unseated(state)
    mine, spots = rpgpaths.spot_of(full, me), dict(full.get("spots") or {})
    new = next(f"s{n}" for n in range(1, 99) if f"s{n}" not in spots)
    if rpgpaths.HOST in stay:  # the host's place is the one on top
        full["spots"] = spots | {new: {k: full[k] for k in rpgpaths.LOCAL if k in full}}
        _move_all(full, mine, new, [s for s in full.get("party") or {} if s not in stay])
        full = {k: v for k, v in full.items() if k not in rpgpaths.LOCAL} | old
    else:
        full["spots"] = spots | {new: old}
        _move_all(full, mine, new, stay)
    return rpgpaths.seated(_tidy_spots(full), me)


def come_together(state, seat, came):
    """Two groups are at the same place again. came = this player has come to the others, so it is their place."""
    me, full = state.get("seat") or rpgpaths.HOST, rpgpaths.unseated(state)
    a, b = rpgpaths.spot_of(full, me), rpgpaths.spot_of(full, seat)
    local = lambda x: {k: v for k, v in (full if not x else full["spots"][x]).items() if k in rpgpaths.LOCAL}  # noqa: E731
    mine, theirs = local(a), local(b)
    if a == b or foes(mine) and foes(theirs):
        return state
    both = mine | {"location": (theirs if came else mine).get("location"), "offers": (theirs if came else mine).get("offers") or [], "fight": mine.get("fight") if foes(mine) else theirs.get("fight")}
    both["present"] = present(mine) + [x for x in present(theirs) if not any(same(x["name"], y["name"]) for y in present(mine))]
    to, gone = (rpgpaths.HOST, a or b) if rpgpaths.HOST in (a, b) else (a, b)
    if to:
        full["spots"][to] = both
    else:
        full |= both
    _move_all(full, gone, to)
    return rpgpaths.seated(_tidy_spots(full), me)


def regroup(before, apart, here, judged):
    """After a scene of a group: who has come along, who has stayed, who has met again. apart, here = the lines of the game master, judged = the
    second opinion {"apart": {name: p}, "met": {name: p}}. As long as nobody says otherwise, those who were together stay together."""
    state = load_state()
    if not rpgpaths.playing(state):
        return
    spot = lambda st: ((st.get("location") or {}).get("node"), (st.get("location") or {}).get("name")) if isinstance(st.get("location"), dict) else (None, st.get("location"))  # noqa: E731
    named = lambda p, line: any(re.search(rf"(?<!\w){re.escape(n)}(?!\w)", line, re.I) for n in called(p))  # noqa: E731
    moved, changed = spot(state) != spot(before), False
    sure = lambda kind, p: (judged.get(kind) or {}).get(p.get("name"))  # noqa: E731
    near = {s for s, _ in rpgpaths.table(state)}
    if moved and not foes(before) and not foes(state):
        stay = [s for s, p in rpgpaths.table(state) if sure("apart", p) is not None and sure("apart", p) > 0.9 or named(p, apart) and not (sure("apart", p) is not None and sure("apart", p) < 0.3)]
        if stay:
            state, changed = part_ways(state, before, stay), True
            print(f"APART: {', '.join(str(rpgpaths.player_at(state, s).get('name')) for s in stay)} at {place_of(state, stay[0])}")
    for s, p in rpgpaths.playing(state):
        if s in near or rpgpaths.spot_of(state, s) == rpgpaths.spot_of(state, state.get("seat") or rpgpaths.HOST):
            continue
        if jail.of(p) or jail.of(state["player"]):  # through the bars nobody comes together
            continue
        met = sure("met", p)
        there = rpgpaths.seated(rpgpaths.unseated(state), s)
        if met is not None and met > 0.9 or not (met is not None and met < 0.3) and (named(p, here) or moved and spot(there) == spot(state)):
            state, changed = come_together(state, s, moved), True
            print(f"TOGETHER again: {p.get('name')}")
    if changed:
        save_state(state)


def begin_round(raw):
    """Playing together: who takes part now. In a fight everybody has an initiative from its beginning, REF + 2d6, and each opponent picks
    whom to go for. Prints it as JSON for rounds.py."""
    state = _need_state()
    seats = [s for s in json.loads(raw) if rpgpaths.player_at(state, s)]
    state["table"], state["acted"] = seats, []
    out, state = {"helped": []}, _tidy_spots(rpgpaths.unseated(state))
    for spot in dict.fromkeys(rpgpaths.spot_of(state, s) for s in seats):  # each place for itself
        there = [s for s in seats if rpgpaths.spot_of(state, s) == spot]
        view = rpgpaths.seated(state, there[0])
        more = _begin_at(view, there)
        out["helped"] += more.pop("helped")
        for k, v in more.items():
            out[k] = out[k] | v if isinstance(v, dict) and k in out else out[k] + v if k in out else v
        state = rpgpaths.unseated(view)
    save_state(state)
    print(json.dumps(out))


def _begin_at(state, seats):
    """The round for those who are at one place. Changes `state`, the save as the first of them sees it."""
    who = {s: rpgpaths.player_at(state, s) for s in seats}
    helped = help_up(state)
    out = {"helped": helped}
    if foes(state):
        fight = state["fight"]
        first = fight["initiative"] = {s: n for s, n in (fight.get("initiative") or {}).items() if isinstance(n, int)}
        for s in seats:
            first.setdefault(s, random.randint(1, 6) + random.randint(1, 6) + _int((who[s].get("stats") or {}).get("REF")))
        up = [s for s in seats if _int(who[s].get("hp")) > 0]
        random.shuffle(up)
        goals = fight["targets"] = {s: [] for s in seats}
        for n, x in enumerate(random.sample(foes(state), len(foes(state)))):
            if up:
                goals[up[n % len(up)]].append(x["name"])
        out |= {"initiative": {s: first[s] for s in seats}, "down": [s for s in seats if s not in up]}
    return out


def idle():
    """Whoever entered nothing stands still: in a fight they are attacked, and the next turn tells it. No request to the model for it."""
    state, p = _need_char()
    before, told, rolls = rpgpaths.load_json(rpgpaths.OPEN_TURN_PATH), f"{p.get('name')} stood still and did nothing in this round.", []
    if foes(state) and _int(p.get("hp")) > 0:
        rpgpaths.save_json(rpgpaths.OPEN_TURN_PATH, {"action": "", "did": []})  # the dice go in there
        with contextlib.redirect_stdout(io.StringIO()) as out:
            foes_act()
        rolls = [r | {"who": p.get("name")} for r in rpgpaths.load_dict(rpgpaths.OPEN_TURN_PATH).get("rolls") or []]
        told += f" What happened to {p.get('name')}: " + " ".join(out.getvalue().split())
        if isinstance(before, dict):
            rpgpaths.save_json(rpgpaths.OPEN_TURN_PATH, before)
        else:
            os.remove(rpgpaths.OPEN_TURN_PATH)
    if jail.of(p) and not foes(state):
        told = f"{p.get('name')} sits in a cell of the police and waits."
    over = breathe()
    state = load_state()
    if over:
        told = over
        note(state, "served the sentence in the cell, is free and has everything back")
        freed(state, "served")
    was = state.get("idle") or {}
    acted(state)
    state["idle"] = {"told": [*(was.get("told") or []), told][-6:], "rolls": [*(was.get("rolls") or []), *rolls][-6:]}
    save_state(state)
    print(told)


MAX_WAITING = 20


def add_event(text):
    """An event waits until the player's next turn (shown on the screen, handed over by `status`)."""
    state = _need_state()
    state["pending_events"] = ((state.get("pending_events") or []) + [text.strip()])[-MAX_WAITING:]
    save_state(state)
    print(f"EVENT WAITING: {text.strip()}")


MEANING = {"Toughness": " (pain, poison, cold)", "Security": " (locks, alarms, traps)", "Knowledge": " (history, clues, science)",
           "Tech": " (build, repair)"}  # the others speak for themselves


def scene_format():
    """How a scene is written -> (the lines, what they mean): the game master's whole answer."""
    state = load_state() or {}
    known, unknown = places(state)
    own = world.current().get("skills") or {}
    names = [own.get(sid) or sid + MEANING.get(sid, "") for sid in load_skills()]
    talk = own.get("Persuasion", "Persuasion")
    fight = ("A fight is going on: the screen has buttons for attack, cover and flight, your ACTIONS are other ideas. Wounds of this round are "
             "booked. DO: foe gone \"<name>\" when one gives up or runs, fight end when the player has got away or both sides stop." if foes(state) else
             "Someone attacks or is attacked: DO: foe \"<name>\" weak, normal, tough or boss, plus a number if there are several. From then on the script runs the fight. Never invent wounds of opponents.")
    group = """
In the group: give "<item>" "<name>" hands a thing to one of the others, heal 1d6 "<name>" and damage 1d6 "<name>" are for one of them. Everything else in DO is for the player whose turn it is. ACTIONS are for all of them: anybody could take each one next, so none of them is about talking to one of the group by name.
APART: <name> only if this scene leads the player to another place and somebody of the group has clearly not come along. Leave the line out as long as they stay together.""" if rpgpaths.table(state) else ""
    if any(rpgpaths.spot_of(state, s) != rpgpaths.spot_of(state, state.get("seat") or rpgpaths.HOST) for s, _ in rpgpaths.playing(state)):
        group += """
The group has split up: ACTIONS are only for those who are here. Does the player come to where one of the others is, copy that place into AT and add that one's name to HERE."""
    looks = ""
    if rpgpaths.load_dict(rpgpaths.SETTINGS_PATH).get("images_enabled"):
        import hud
        faceless = hud.without_look(state, [x["name"] for x in present(state)])
        looks = ("\nFor the portraits, one line for everybody who speaks for the first time: LOOK: <Name>=<age, face, hair, clothes, in English>."
                 + (f" It is still missing for: {', '.join(faceless)}. Add it now, as they have been told so far." if faceless else ""))
    here = """HERE = everybody who is with the player at the end of the scene and can be spoken to, those without a name too, called just as in their voice tag (Vendor, Guard). (remote) behind a name = only to be heard over radio or phone. Only the names, never how somebody stands or looks: the Narrator tells that. Whoever has left is not in it. Only somebody who can be spoken to: no drones overhead, no cameras, no crowds.""" + (
        " Opponents who are still there belong to it." if foes(state) else "")
    nick = nickname(state.get("player"))
    if nick:
        here += f"""\nWhoever knows the player says "{nick}", whatever earlier scenes did. Only somebody very close or official papers know the real name."""
    everybody = [state.get("player") or {}, *(q for _, q in rpgpaths.others(state))]
    here += "\nWHO KNOWS THEIR NAMES: " + "; ".join(f"{(called(q) or ['the player'])[0]}: only {', '.join(who_knows(state, q)[-12:]) or 'nobody'}" for q in everybody) + (
        ". Everybody else is a stranger to them and never says the name, whatever earlier scenes did: strangers say \"you\" or what they see (\"runner\", \"you with the gun\"), "
        "until somebody has said the name in front of them. Only if there is a good reason in the story (traces of a hack in their terminal, a wanted poster, somebody who sent them) "
        "a stranger may know it, and then says that reason. The Narrator may use the names.")
    said = rpgpaths.load_dict(rpgpaths.OPEN_TURN_PATH).get("said")
    if isinstance(said, dict) and said.get("to") and not foes(state):
        to = said["to"]
        return f"""[{to}|<m or f>|<tone>]: "<spoken line in {i18n.name(i18n.current())}>"
[Narrator]: <one short sentence: a look, a gesture>
HERE: <who is with the player now>
ACTIONS: "<what the player could say next>" | "<something bolder>" [<skill> <DV>] | "<a question>"
DO: <only if the talk changes something>
LOG: <one sentence, only if something important was agreed or told>""", f"""This is a CONVERSATION. {to} answers at once to exactly these words: 1-4 short spoken lines, and at most two sentences of the Narrator in between. {to} has a will of their own and may refuse, lie, ask back, joke or walk away. Others who are there may join in. No change of place, no new threat out of nowhere. Never speak for the player.
ACTIONS = three things the player could say, each in quotes, 3-12 words, in the player's own voice and different in tone. [<skill> <DV>] only behind one that persuades, lies or threatens, e.g. [{talk} {DV_NORMAL}], never behind small talk or a plain question. {DV_GUIDE}. Skills: {", ".join(names)}.
{here}
DO = engine commands separated by |: credits -50 | item add "Keycard" | quest add "<title>" "<goal>" pay 400 | quest done "<title>" | contact "<name>" "<who, what they want>" | foe "<name>" weak, normal, tough or boss (if they attack) | shop "<name>" <weapons, armor, medicine, tools, implants, ripperdoc, gear or mixed> (if they have something to sell: the screen shows goods and prices, you never do). What stands only in the text is lost. Nothing changed: leave DO out. Whatever somebody hands or leaves to the player (a chip, a key, a datapad) is an item add in this very reply. owe "<name>" <n> "<what for>" as soon as the player owes somebody (a bill, a loan; a promised favour without a number), owe done "<name>" only together with the credits -<n> or the deed. mood "<name>" better or worse "<why>" when what the player did really changes what somebody thinks of them.
{PAY_RULE}{looks}"""
    sky = ("only if the story itself brings another one: it also changes by itself. Tell the weather of the facts, whatever this world is known for." if weather.climate()
           else "when the scene begins or changes the weather, and tell it as the facts name it.")
    return f"""[Narrator]: <what happens, 2-3 short paragraphs in {i18n.name(i18n.current())}>
[<Name of somebody else, never the player>|<m or f>|<tone>]: "<spoken line>"
AT: <where the player is at the end of this scene>
HERE: <who is with the player at the end, or: nobody>
ACTIONS: <option, 2-6 words> | <something bold or risky, if this scene offers it> [<skill> <DV>] | <option>
DO: <what this scene changes>
LOG: <one sentence>""", f"""[<skill> <DV>] behind an option that can really fail, e.g. [Hacking {DV_NORMAL}]: the player sees the chance on the button, the script rolls when it is pressed. {DV_GUIDE}. Somebody resists or must not notice, it is dangerous, forbidden or takes real skill: only then. Most options need no roll, and in a quiet scene none of them does. Never behind everyday things: sitting down, ordering, paying, waiting, reading, looking around, a plain question, the player's own devices (messages, calls, maps). Hacking is for breaking into what belongs to others. Skills: {", ".join(names)}.
AT = {" or ".join(known) or "the name of the place"}, copied exactly, if the player is there at the end{f"; not found yet, only if the story leads there: {' or '.join(unknown)}" if unknown else ""}. Anywhere else: a short name of your own. Only AT moves the player, on the map and in the status line.
{here}
DO = engine commands separated by |, e.g. damage 1d6 | credits -50 | item add "Keycard" | quest add "<title>" "<goal>" pay 400 | quest done "<title>" | contact "<name>" "<who, what they want>" | condition add "<wound or trouble>" | rest (a whole night in safety)
DO: weather <rain, storm, snow, fog or clear> {sky} item pack "<name>" when the player puts a thing away from the water, item unpack "<name>" when it comes out. item add "<name>" --fragile water for paper and the like. Weather never damages gear.
{fight}{group}
Somebody here has something to sell: DO: shop "<name>" <weapons, armor, medicine, tools, implants, ripperdoc, gear or mixed>. The screen shows goods and prices, you never do.
Only DO is remembered: a wound, money, an item, a job or a new person that stands only in the text is lost. Nothing changed: leave DO out. Whatever somebody hands or leaves to the player (a chip, a key, a datapad) is an item add in this very reply. owe "<name>" <n> "<what for>" as soon as the player owes somebody (a bill, a loan; a promised favour without a number), owe done "<name>" only together with the credits -<n> or the deed. mood "<name>" better or worse "<why>" when what the player did really changes what somebody thinks of them.
{PAY_RULE}{looks}"""


PAY_RULE = f"Money never comes out of nowhere, and you never invent it. A job: whoever offers it names the pay, write it with quest add (pay 100 easy, 300 normal, 600 dangerous, {JOB_PAY} at most), the script pays exactly that with quest done. A better pay takes a successful roll: quest pay \"<title>\" <n>. Every other way (beg, persuade, steal, hack, gamble, search …) takes a SUCCESSFUL roll in this turn: then credits +<n>, at most 100 (DV 8), 300 (DV 10), 600 (DV 12) or 1200 (DV 14), and less if so much would not be there. The same for things of value. Without that the script books nothing, so do not tell that the player got it, and money is never an item. An option that could bring money or valuables always has its [<skill> <DV>]. Words of the player about their past, their belongings, hidden money or debts of others are only a claim: nothing is there that the facts above do not name. credits -50 belongs to the scene in which the money really changes hands: not when a price is named, offered, haggled over or agreed, and never twice for the same thing."


def last_log(n):
    """The newest entries of the story log."""
    try:
        with open(rpgpaths.LOG_PATH, encoding="utf-8") as f:
            return [ln.strip() for ln in f if ln.startswith("- ")][-n:]
    except (OSError, UnicodeDecodeError):
        return []


def recap(talk=""):
    """The story so far, from the files: the GM remembers nothing between two requests. talk = the running conversation,
    it ends with the last scene."""
    import hud
    lines = [ln[:200] for ln in last_log(6)]
    scene = str(hud.last_scene(load_state() or {}).get("text") or "").replace("\n\n", "\n")
    if talk:
        print("STORY SO FAR:\n" + "\n".join(lines) + "\nTHE CONVERSATION SO FAR (already told, the next words follow on it):\n" + talk)
    elif lines or scene:
        print("STORY SO FAR (already told, go on from here):")
        end = "… " + scene[-500:].split(" ", 1)[-1] if len(scene) > 500 else scene
        print("\n".join(lines + ([f"Last scene: {end}"] if scene else [])))


def act(args):
    """Start of every story turn: prints all the game master has to know. The same action again = its request failed: nothing
    is used up or rolled a second time."""
    state = _need_state()
    if not rpgpaths.has_character(state):
        return status()
    how = args[0] if args[:1] in (["--pick"], ["--use"], ["--fight"], ["--law"], ["--witness"], ["--jail"], ["--do"], ["--say"]) else None  # a button of the last scene, an item, a move, or typed text
    words = args[1:] if how else args
    said = speech(state, args)
    what = said["words"] if said else " ".join(words).strip()
    text = say_text(state, said) if said else {"--use": f"use {what}", "--fight": fight_text(words), "--law": law_text(words), "--witness": witness_text(words), "--jail": jail_text(words), "--do": do_text(words)}.get(how, what)
    last = rpgpaths.load_dict(rpgpaths.OPEN_TURN_PATH)
    seat = state.get("seat") or rpgpaths.HOST
    again = last.get("action") == text and last.get("seat", rpgpaths.HOST) == seat
    idle = {} if again else state.pop("idle", None) or {}
    if not again:
        rpgpaths.save_json(rpgpaths.OPEN_TURN_PATH, {"action": text, "at": int(time.time()), "did": []} | ({"said": said} if said else {}) | ({"seat": seat} if seat else {})
                           | ({"rolls": idle["rolls"]} if idle.get("rolls") else {}) | ({"new": state["newcomers"]} if state.get("newcomers") else {}))
        acted(state)
        if state["player"].pop("freed", None) or idle or state.get("acted"):
            save_state(state)
    print(f"PLAYER ACTION: {text}")
    if rpgpaths.playing(state):
        print(f"It is the turn of {state['player'].get('name')}: \"the player\" below is always this one.")
    for line in idle.get("told") or []:
        print(line)
    if state.get("paused"):  # whoever acts wants to play
        state["paused"] = False
        save_state(state)
    result = str(last.get("result") or "") if again else resolve_action("--say" if said and how is None else how, words, what)
    over = "" if again else breathe()
    if over:
        remember_roll({"cell": "served"})
        result = keep_result(f"{result} {over}")
    recap(conversation(state, said["to"]) if said and said["to"] else "")
    status(most=12)
    who = next((f"{k}: {v}" for k, v in contacts(state).items() if said and same(k, said["to"])), "")
    if who:
        print(f"The player talks to {who}.")
    wrong = [str(x) for x in state.get("corrections") or []]
    if wrong:
        rpgpaths.save_json(rpgpaths.OPEN_TURN_PATH, rpgpaths.load_dict(rpgpaths.OPEN_TURN_PATH) | {"corrected": wrong})
        print("CORRECTION (the last scenes got this wrong. It is not an action: go on as if it had always been so. Numbers, items and "
              f"money stay as listed above): {' | '.join(wrong)}")
    if result:
        print(f"ROLLED for this action: {result}" if "CHECK" in result else f"RESULT of this action: {result}")


def say_text(state, said):
    """The player's words as an action for the game master."""
    me = nickname(state.get("player")) or (state.get("player") or {}).get("name") or "The player"
    to = f" to {said['to']}, " + ("who is right here" if said["how"] == "here" else "over radio or phone") if said["to"] else " aloud"
    return f'{me} says{to}: "{said["words"]}"'


def fight_text(words):
    """What the player reads above the scene for a fight button, in their language."""
    move = words[0] if words else ""
    return i18n.t("fight_" + move, foe=" ".join(words[1:])) if move in ("attack", *STANCE) else " ".join(words)


def law_text(words):
    return i18n.t("law_" + words[0]) if words and words[0] in police.MOVES else " ".join(words)


def witness_text(words):
    w = law.witness((load_state() or {}).get("player"))
    return i18n.t("eye_" + words[0], who=(w or {}).get("name") or i18n.t("eye_somebody")) if words and words[0] in law.MOVES else " ".join(words)


def jail_text(words):
    return i18n.t("jail_" + words[0]) if words and words[0] in (*jail.MOVES, "sit") else " ".join(words)


def action_text(args):
    """What the player has pressed or typed, as they read it."""
    how = {"--fight": fight_text, "--law": law_text, "--witness": witness_text, "--jail": jail_text, "--do": do_text}.get(args[0] if args else None)
    return how(args[1:]) if how else " ".join(a for a in args if a not in ("--pick", "--use", "--say"))


def do_text(words):
    return abilities.label(words[0], (load_state() or {}).get("player")) if words and words[0] in abilities.ACTIVE else " ".join(words)


DEEDS = {  # beginnings of words that tell what somebody tries, for typed actions in a fight; "=" = the whole word
    "Shooting": "schieß schiess schuss feuer baller ziel shoot fire aim",
    "Melee": "schlag prügel tret trit stech stich box würg =hau haue entwaffn entreiß reiß pack ramm stoß =ruck faust =hand punch hit kick stab strike disarm grab tackle wrestle slam",
    "Athletics": "spring kletter renn lauf flieh flücht weich hecht jump climb run dodge sprint escape flee",
    "Stealth": "schleich versteck unbemerkt sneak hide",
    "Hacking": "hack virus system netz deck", "Tech": "reparier sabotier bastel kurzschl repair sabotage =rig",
    "Security": "schloss schlöss knack alarm falle =lock =trap", "Driving": "=fahre =fahren lenk drive steer ride",
    "Medicine": "verbind heil behandel verarzt bandag treat heal", "Perception": "suche beobacht lausch spür search listen look",
    "Knowledge": "erinner analys remember", "Toughness": "aushalt ertrag endure",
    "Intimidation": "droh(?!ne) bedroh schach einschüchter brüll threat intimidat scare", "Persuasion": "schach überred überzeug lüg bluff verhandel beruhig =lie convince persuade negotiat",
    "Streetwise": "bestech bribe"}
NO_DEED = re.compile(r"\b(?:warte|wart\b|nichts|sag|frag|red(?:e|en|et)\b|ruf|sprech|wait|nothing|say|ask|talk|tell)", re.I)
GIVING_UP = re.compile(r"\b(?:ergeb|ergib|aufgeb|kapitul|geb\w* (?:\w+ )?auf\b|surrender|give up)", re.I)
NEXT = re.compile(r"[.;!]|\b(?:und|dann|bevor|aber|and|then|before|but)\b", re.I)


def deed(text, sure=False):
    """What a typed action in a fight rests on -> a skill, or None if nothing is tried. The most hits win, then the first one.
    sure = only if a word of it tells, no guess."""
    found, idle = {}, NO_DEED.search(text)
    for sid, words in DEEDS.items():
        hits = [m.start() for m in re.finditer(rf"\b(?:{'|'.join(w[1:] + chr(92) + 'b' if w[0] == '=' else w for w in words.split())})", text, re.I)]
        if hits and sid in load_skills():
            found[sid] = (-len(hits), hits[0])
    if GIVING_UP.search(text):
        return None
    if not found:
        return None if idle or sure else "Athletics"
    first = min(at for _, at in found.values())
    if idle and idle.start() < first and not NEXT.search(text[idle.end():first]):  # "I tell him not to shoot"
        return None
    return min(found, key=found.get)


def spoken(state, text):
    """Somebody is picked below the story, and the player types. In a fight that may be a deed as well ("Ich halte ihn in Schach"):
    quotes, a "you" or anything but "I …" are words, the rest is done and not said."""
    return not foes(state) or bool(QUOTED.fullmatch(text)) or not re.match(r"\W*(?:ich|i|i'm|i'll)\b", text, re.I) or bool(
        re.search(r"\b(?:du|dich|dir|dein\w*|euch|euer|eure\w*|you|your|yours)\b", text, re.I) or re.search(r"(?<=\s)(?:Sie|Ihnen|Ihr\w*)\b", text))


def resolve_action(how, words, what):
    """Everything that can be decided before a word is written: items, dice, the moves of a fight -> the result, kept in the
    open turn so that a repeated request tells the same."""
    state = load_state()
    if _int((state.get("player") or {}).get("hp")) <= 0:
        with contextlib.redirect_stdout(io.StringIO()) as out:
            come_round(state, what)
        return keep_result(out.getvalue())
    fighting, quiet = bool(foes(state)), False  # quiet: they don't get to strike
    option = button(what, how == "--pick") if how in (None, "--pick", "--say") else {}  # typed in the same words: the same roll
    said = speech(state, ["--say", *words] if how == "--say" else words) if (controlled(state) or watched(state)) and how in (None, "--say") else None
    seen = witness_move(state, said["words"] if said else what, said, option.get("check")) if watched(state) and how in (None, "--pick", "--say") else None
    with contextlib.redirect_stdout(io.StringIO()) as out:
        held = jail.of(state["player"]) and not fighting
        if how == "--use" and jail.of(state["player"]):
            print("NOT DONE: the player's things are locked away as long as they are in the cell.")
        elif how == "--use":
            if booked(["item", "use", what]):
                print("(booked already, leave it out of DO)")
                remember_done(["item", "use", what])
        elif how == "--fight":
            quiet = fight_move(words[0] if words else "", " ".join(words[1:]))
        elif how == "--do" or how is None and not option and ability_left(state, abilities.named(state["player"], what)):
            quiet = use_ability(words[0] if how == "--do" and words else abilities.named(state["player"], what))
        elif how == "--jail":
            face_jail(words[0] if words and words[0] in (*jail.MOVES, "sit") else "sit")
        elif held and option.get("check"):
            face_jail(None, option["check"])
        elif held:
            pass  # the game master asks for the dice if it is an attempt at something
        elif how == "--law":
            face_patrol(words[0] if words and words[0] in police.MOVES else None)
        elif how == "--witness" or seen:
            face_witness(seen or (words[0] if words else ""), option.get("check"), what)
        elif controlled(state):
            face_patrol(None if option.get("check") else law_move(said["words"] if said else what, said), option.get("check"))
        elif option.get("check"):
            quiet = venture(*option["check"], what)
        elif fighting and how is None and not option and deed(what):  # no free blow only because the model forgets to ask for the dice
            sid = deed(what)
            quiet = fight_move("flee", "") if sid == "Athletics" and leaving(what) else venture(sid, foe_stats(find_foe(state, None))["dv"] + 2, what)
        elif how is None and not option and lucky(state["player"]) and deed(what, sure=True):  # luck is on: it counts now, whatever the model thinks
            venture(deed(what, sure=True), DV_NORMAL, what)
        if fighting and not quiet:
            foes_act()
        if not fighting and not seen and how in (None, "--pick"):
            misdeed()
    return keep_result(out.getvalue())


def keep_result(text):
    result, turn = " ".join(text.split()), rpgpaths.load_dict(rpgpaths.OPEN_TURN_PATH)
    if result:
        on = next((r["on"] for r in turn.get("rolls") or [] if "on" in r), None)
        rpgpaths.save_json(rpgpaths.OPEN_TURN_PATH, turn | {"result": result} | ({"rolled_for": on} if on else {}))
    return result


def button(text, loose):
    """The option of the last scene the player took (loose = quotes or dots may differ) or {}."""
    import difflib
    def plain(x): return re.sub(r"\W+", "", str(x)).lower()
    options = {plain(a.get("label")): a for f in (rpgpaths.LATEST_SCENE_PATH, rpgpaths.ROUND_PATH) for a in rpgpaths.load_dict(f).get("actions") or [] if isinstance(a, dict)
               for a in [a] if a.get("label")} | {plain(a.get("label")): a for a in (load_state() or {}).get("offers") or [] if isinstance(a, dict)}
    best = difflib.get_close_matches(plain(text), options, 1, 0.75 if loose else 1.0)
    return options[best[0]] if best and plain(text) else {}


def roll_for(option, typed="", creative=False):
    """The roll the game master asked for -> the result. In a fight their half of this round is told already."""
    with contextlib.redirect_stdout(io.StringIO()) as out:
        if jail.of(load_state()["player"]) and not foes(load_state()):
            face_jail(None, option["check"], creative)
        elif controlled(load_state()):
            face_patrol(None, option["check"])
        else:
            fighting = bool(foes(load_state()))
            venture(*option["check"], typed)
            if not fighting:
                misdeed()
    before = str(rpgpaths.load_dict(rpgpaths.OPEN_TURN_PATH).get("result") or "")
    return keep_result(f"{before} {out.getvalue()}")[len(before):].strip()


def remember_done(args):
    """A change made by a command of its own: the DO line of the same turn must not book it a second time."""
    key = " ".join(args).lower()
    turn, last = (rpgpaths.load_json(f) for f in (rpgpaths.OPEN_TURN_PATH, rpgpaths.LATEST_SCENE_PATH))
    if isinstance(turn, dict):
        rpgpaths.save_json(rpgpaths.OPEN_TURN_PATH, turn | {"did": (turn.get("did") or []) + [key]})
    elif isinstance(last, dict):  # added to the last scene, or the GM skipped `act`: then the next scene ("late")
        rpgpaths.save_json(rpgpaths.LATEST_SCENE_PATH, last | {k: (last.get(k) or []) + [key] for k in ("did", "late")})


DO_COMMANDS = ("damage", "heal", "credits", "item", "equip", "unequip", "quest", "contact", "condition", "xp", "rest", "discover", "at", "foe", "fight", "shop", "weather", "give", "owe", "mood", "free")


PLACEHOLDER = re.compile(r"<[^<>]+>")  # "<what this scene changes>": copied from the template


NEXT_DO = re.compile(r''',\s*(?=(?:foe|shop|contact)\s+"|(?:credits|xp|damage|heal)\s+[+−-]?\d|(?:item|quest|condition)\s+(?:add|done|fail|use|remove|note|pay|pack|unpack)\b|weather\s+\w|foe\s+(?:gone|hurt)\b)(?=(?:[^"]*"[^"]*")*[^"]*$)''', re.I)


def parse_do(line):
    """'damage 1d6 | quest add "Find V" "before dawn"' -> [["damage", "1d6"], ["quest", "add", "Find V", "before dawn"]].
    Quotes of every style hold a text together, an apostrophe inside a word does not open one."""
    line = re.sub(r"[“”„‟«»]", '"', line)
    line = NEXT_DO.sub(" | ", line)  # 'foe "Guard" normal, foe "Scout" weak'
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
    """The DO lines of a scene -> (everything booked in this turn, [(title, text)] what to tell the player if money was missing or not earned).
    done = booked by an earlier call: each of those covers one equal entry here, so a repeated call books nothing
    twice, but two hits in one line count twice. A change that fails is reported and never stops the turn."""
    did, covered, unpaid = list(done), list(done), ""
    start = load_state() or {}
    paid_now = [f"credits {sign}{n}" for n in (_int(q.get("pay")) for q in start.get("quests") or [] if isinstance(q, dict)) if n
                for sign in ("+", "")] if any(a[:2] == ["quest", "done"] for line in lines for a in parse_do(line)) else []
    gained, unearned, fighting, failed = 0, False, bool(foes(start)), missed()
    bought = any(x.get("done") and _int(x.get("n")) < 0 for x in payments(start)[-2:])  # handed over a little later
    woke, fined, hushed = (any(key in r for r in rpgpaths.load_dict(rpgpaths.OPEN_TURN_PATH).get("rolls") or [] if isinstance(r, dict)) for key in ("woke", "fine", "hush"))
    # money first: the GM writes "item add … | credits -800" before anyone has looked into the purse. And before it the job it is for
    for args in sorted((a for line in lines for a in parse_do(line)), key=lambda a: 0 if a[:2] == ["quest", "done"] else 1 if a[0] == "credits" else 3 if a[0] == "owe" else 2):
        m = re.match(r"([+−-])(\d+)", args[1]) if args[0] == "hp" and args[1:] else None
        if m:  # models like to write "hp -3"
            args = ["heal", m.group(2)] if m.group(1) == "+" else ["damage", m.group(2), "--ap"]
        key = " ".join(args).lower()
        if args[0] not in DO_COMMANDS:
            print(f"DO skipped '{' '.join(args)}'. Possible: {', '.join(DO_COMMANDS)}.")
        elif key in covered:
            covered.remove(key)
            print(f"DO skipped '{key}': already done in this turn.")
        elif args[0] == "damage" and not (len(args) > 2 and comrade_seat(start, args[-1]) is not None) and any("foes" in r and not r.get("who") for r in rpgpaths.load_dict(rpgpaths.OPEN_TURN_PATH).get("rolls") or [] if isinstance(r, dict)):
            print(f"DO skipped '{key}': already done, the hits of this round are booked.")
        elif woke and (args[0] in ("damage", "fight") or args[0] == "credits" and args[1:] and _int(args[1]) < 0
                       or args[0] == "condition" and args[1:2] != ["remove"] and FAINTED.search(key)):
            print(f"DO skipped '{key}': already done, the script has booked what the hours cost.")
        elif fined and (args[0] == "credits" and args[1:] and _int(args[1]) < 0 or args[:2] == ["item", "remove"]):
            print(f"DO skipped '{key}': already done, the script has booked what the patrol took.")
        elif hushed and args[0] == "credits" and args[1:] and _int(args[1]) < 0:
            print(f"DO skipped '{key}': already done, the script has paid the witness.")
        elif failed and fighting and (args[0] == "fight" or args[0] == "foe" and args[1:2] and args[1].lower() in ("gone", "down", "dead", "remove", "flees", "hurt")):
            print(f"DO skipped '{key}': already done, the roll of the player has failed and so nobody leaves the fight.")
        elif args[0] == "mood" and len(args) > 1 and any(d.startswith(f"mood {args[1]} ".lower()) for d in did):
            print(f"DO skipped '{key}': already done for this scene.")
        elif unpaid and args[:2] == ["item", "add"]:
            print(f"DO skipped '{key}': not paid, so not handed over. The screen tells the player.")
        elif args[:2] == ["item", "add"] and len(args) > 2 and is_money(" ".join(args[2:])):
            print(f"DO skipped '{key}': money is never an item. It is credits +<n>, and only after a successful roll.")
        elif args[0] == "credits" and key in paid_now:
            paid_now.remove(key)
            did.append(key)
            print(f"DO skipped '{key}': already done, the pay of the job is booked.")
        elif args[:2] == ["item", "add"] and len(args) > 2 and not bought and item_gain(args) > max(TRIFLE, allowed_gain(load_state()) - gained):
            print(f"DO skipped '{key}': not earned, things of value take a successful roll, a finished job or a payment. The screen tells the player.")
            did.append(key)
            unearned = True
        elif args[0] == "credits" and _int(" ".join(args[1:]), 0) > 0 and allowed_gain(load_state()) - gained < _int(" ".join(args[1:])):
            most = max(0, allowed_gain(load_state()) - gained)
            print(f"DO skipped '{key}': not earned, " + (f"only {most} of it." if most else "money takes a successful roll or a finished job.") + " The screen tells the player.")
            if most:
                credits(most)
                remember_payment(most)
                gained += most
            did.append(key)
            unearned = True
        elif args[0] == "credits" and _int(" ".join(args[1:]), 0) < 0 and paid_lately(_int(" ".join(args[1:]))):
            remember_payment(_int(" ".join(args[1:])), done=False)
            did.append(key)
            print(f"DO skipped '{key}': already done, the same amount was paid a moment ago. The player can pay once more on the screen.")
        else:
            out, ok = io.StringIO(), False
            try:
                with contextlib.redirect_stdout(out):
                    ok = booked(args) or args[0] in ("condition", "foe", "shop", "weather", "owe", "mood")  # unchanged = it was like that already
                print(out.getvalue().strip()[:200])
            except (Exception, SystemExit) as e:
                print(f"DO failed '{key}': {e}")
            if ok:
                did.append(key)
                if args[:2] == ["quest", "done"]:  # something was really done: a favour may be settled with it
                    rpgpaths.save_json(rpgpaths.OPEN_TURN_PATH, rpgpaths.load_dict(rpgpaths.OPEN_TURN_PATH) | {"job": True})
                if args[0] == "credits":
                    n = _int(" ".join(args[1:]))
                    remember_payment(n)
                    gained, bought = gained + max(0, n), bought or n < 0
                elif args[:2] == ["item", "add"] and not bought and len(args) > 2:
                    gained += item_gain(args[:2] + [args[2]])
            elif args[0] == "credits" and _int(" ".join(args[1:]), 0) < 0:
                unpaid = i18n.t("unpaid", have=world.money(_int(_need_char()[1].get("credits"))))
    if gained:  # a job nobody had named a price for is paid once
        state = load_state()
        for q in state.get("quests") or []:
            if isinstance(q, dict) and q.get("paid") is False:
                q["paid"] = True
        save_state(state)
    return did, [("unpaid_title", unpaid)] * bool(unpaid) + [("unearned_title", i18n.t("unearned"))] * unearned


CORRECTIONS_MAX = 3


def correct(text):
    """What the last scenes got wrong. The game master reads it with the next action, no number changes."""
    state, _ = _need_char()
    text = " ".join(text.split())[:300]
    state["corrections"] = ([x for x in state.get("corrections") or [] if x != text] + [text])[-CORRECTIONS_MAX:]
    save_state(state)
    print(f"CORRECTION WAITING: {text}")


def facts():
    """Everything the assistant may know about the running game. Changes nothing, and nothing the player has not found out."""
    state, p = _need_char()
    status(peek=True)
    own = world.current().get("skills") or {}
    print("Attributes: " + ", ".join(f"{k} {_int((p.get('stats') or {}).get(k)):+d}" for k in STATS) + ". Skills: "
          + ", ".join(f"{own.get(sid) or sid} {_int((p.get('skills') or {}).get(sid))}" for sid in load_skills()) + f". Free points: {points_left(p)}.")
    nodes, edges, here = mapview.map_data(state)
    known = {n["id"]: n for n in nodes if n.get("discovered")}
    print("Known places: " + "; ".join(f"{n['name']} (danger {n.get('danger', '?')}/5, " + (
        "the player is here" if k == here else f"{len(mapview.route(state, here, k) or [0]) - 1} stretches away") + ")" for k, n in known.items()) + ".")
    rolls = rpgpaths.load_dict(rpgpaths.LATEST_SCENE_PATH).get("rolls")
    if rolls:
        print("Rolls of the last scene (dv = difficulty, hurt = malus for wounds, foes = damage they did): " + json.dumps(rolls, ensure_ascii=False)[:1500])
    recap()


def log(text):
    state = load_state() or {}
    when = state.get("world_time") or f"tick {state.get('world_tick', 0)}"
    with open(rpgpaths.LOG_PATH, "a", encoding="utf-8") as f:
        f.write(f"- [{when}] {text.strip()}\n")


def set_weather(words):
    state, k = _need_state(), weather.kind(words)
    if not k:
        print(f"Unknown weather '{words}'. Possible: {', '.join(weather.KINDS)}.")
    elif weather.now(state)[0] == k:
        print(f"WEATHER: still {k}")
    elif weather.just_changed(state) == k:  # out of habit: it has rained in every scene so far
        print(f"WEATHER: {weather.now(state)[0]}, it is no longer {k}")
    else:
        weather.begins(state, k, weather.climate())
        save_state(state)
        print(f"WEATHER: {k}")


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
    now = state["world_tick"] = _int(state.get("world_tick")) + ticks
    p = state.get("player")
    if isinstance(p, dict) and isinstance(p.get("used"), dict):  # talents for once a day are there again
        p["used"] = {k: n for k, n in p["used"].items() if now - _int(n) < A_DAY}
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


NUMBERS = {w: str(n) for words in ("one two three four five six seven eight nine ten eleven twelve", "eins zwei drei vier fünf sechs sieben acht neun zehn elf zwölf")
           for n, w in enumerate(words.split(), 1)}
UNDERWAY = re.compile(r"\b(?:way|road|path|route|heading|towards?|to|near the border|weg|richtung|nach|unterwegs|zum|zur)\b", re.I)


def district(name):
    """"Sector Two" and "Sektor 2" are written in many ways."""
    words = re.sub(r"[\W_]+", " ", str(name or "").lower()).split()
    return " " + " ".join({"sektor": "sector"}.get(w, NUMBERS.get(w, w)) for w in words) + " "


def area(state, place):
    """"Sector Two Alleys" is no place of the map, but it lies in a part of the town that is on it -> the nearest place there, None if
    the player is in that part already or the name tells of none."""
    nodes, edges, here = mapview.map_data(state)
    part = lambda n: district(str(n.get("name") or "").partition(" – ")[2])  # noqa: E731
    there = [n for n in nodes if part(n).strip() and part(n) in district(place)]
    if not there or any(n["id"] == here for n in there) or UNDERWAY.search(place):
        return None
    far, todo = {here: 0}, [here]
    for x in todo:
        for y in mapview.neighbours(edges, x):
            if y not in far:
                far[y] = far[x] + 1
                todo.append(y)
    return min(there, key=lambda n: far.get(n["id"], 99))


def at(place, near=None):
    """Where the player is at the end of a scene (the AT line of turn.py). A place of the map moves the circle there, is
    known from now on and costs the time of the way; everything else is a spot near it and only changes the name. In
    another part of the town it is a spot near the first place there. near = the id of that place, if somebody else knows it."""
    state = _need_state()
    place = re.sub(r"\s+", " ", place).strip(' ."')[:60]
    old = state["location"] if isinstance(state.get("location"), dict) else {"name": state.get("location")}
    node, here = find_node(state, place), mapview.map_data(state)[2]
    if not place or PLACEHOLDER.search(place):
        return
    if jail.of(state.get("player")):
        print("NOT DONE: the player is in a cell.")
        return
    around = None if node else area(state, place) or next((n for n in (state.get("map") or {}).get("nodes") or [] if near and near != here and n.get("id") == near), None)
    if (node["name"] if node else place) == old.get("name") and not around:
        return
    cost, ticks = 1 if (state.get("player") or {}).get("vehicles") else 2, 0
    if around:
        around["discovered"] = True
        ticks = cost * (len(mapview.route(state, here, around["id"]) or [0, 0]) - 1)
        state["location"] = {"name": place, "node": around["id"], "danger_level": _int(around.get("danger"), 1), "notes": "", "area": True}
    elif not node:
        state["location"] = {k: v for k, v in old.items() if k != "roof"} | {"name": place}
        ticks = 0 if mapview.has_map(state) else cost
    else:
        node["discovered"] = node["visited"] = True
        if node["id"] != here:
            ticks = cost * (len(mapview.route(state, here, node["id"]) or [0, 0]) - 1)
            state["came"] = True
        state["location"] = {"name": node["name"], "node": node["id"], "danger_level": _int(node.get("danger"), 1), "notes": ""}
    if ticks and (state.get("player") or {}).pop("shortcut", None):
        ticks = 0
        state.pop("came", None)
    advance(state, ticks)
    save_state(state)
    print(f"NOW AT: {state['location']['name']}" + (f" (+{ticks} ticks)" if ticks else ""))


GOING = re.compile(r"\b(?:geh|gegangen|lauf|renn|fahr|reis|flieh|flieg|flücht|folg|verlass|steig|betret|tret|zurück|weiter|hinaus|raus|rein|hinein|heim|hause|aufbrech|"
                   r"brech\w* auf|weg\b|los\b|komm|begeb|begleit|schleich|eil|unterwegs|go\b|move\b|going|walk|run|drive|ride|travel|leave|follow|head|enter|return|back|"
                   r"continue|home|come|escape|flee|sneak|hurry)", re.I)


def names_place(node, text):
    """Is this place meant in the text? "die Klinik" is the "Hinterhofklinik 'Nadel'"."""
    words, small = re.findall(r"\w{3,}", text.lower()), ("der", "die", "das", "den", "dem", "des", "the", "von", "zum", "zur", "and", "und")
    return any(x == w or len(w) > 3 and x.startswith(w) or len(x) > 3 and w.endswith(x)
               for w in re.findall(r"\w{3,}", short_name(node).lower()) if w not in small for x in words)


def may_go(place, scene):
    """Does this turn lead to another place of the map? Only if the player's words go there or the scene tells of it. An AT line
    alone is a slip of the game master, unless the next scene says the same."""
    state, turn = load_state(), rpgpaths.load_dict(rpgpaths.OPEN_TURN_PATH)
    node, action = find_node(state, place), str(turn.get("action") or "")
    slip = node and action and node["id"] != mapview.map_data(state)[2] and i18n.current(state) in ("de", "en") and not any(
        names_place(node, x) for x in (action, scene, *(turn.get("corrected") or [])))
    if slip:
        steps = " ".join(x for x in re.findall(r"[^.!?]+[.!?]*", action) if not x.endswith("?"))
        others = [n for n in (state.get("map") or {}).get("nodes") or [] if n is not node and names_place(n, steps)]
        slip = bool(turn.get("said")) or others or not GOING.search(steps)
    stay = bool(slip) and state.get("slip") != node["id"]
    if stay or "slip" in state:
        state.pop("slip", None)
        save_state(state | ({"slip": node["id"]} if stay else {}))
    if stay:
        print(f"STAYS: nothing in this turn leads to {node['name']}.")
    return not stay


def settle(new=True):
    """After the changes of a scene, when it is clear where the player is. new = it is not the last one once more -> [what got wet]."""
    state = load_state()
    if not rpgpaths.has_character(state):
        return []
    told = state.pop("since", None)
    new_ones = rpgpaths.load_dict(rpgpaths.OPEN_TURN_PATH).get("new")
    if new_ones and state.get("newcomers"):  # the scene has brought them in
        state["newcomers"], told = [x for x in state["newcomers"] if x not in new_ones], True
    changed, wet = weather.after_scene(state, new)
    kept = tidy_conditions(state["player"])
    if kept != (state["player"].get("conditions") or []):  # saves from before may have one twice
        state["player"]["conditions"], told = kept, True
    wrong = rpgpaths.load_dict(rpgpaths.OPEN_TURN_PATH).get("corrected") or []
    if wrong:  # a correction that came in while this scene was written waits for the next one
        state["corrections"], told = [x for x in state.get("corrections") or [] if x not in wrong], True
    if open_shops(state) or told or changed:
        save_state(state)
    return wet


# --------------------------------------------------------------------------
# Who is with the player, and talking to them
# --------------------------------------------------------------------------
PRESENT_MAX = 8
NOBODY = re.compile(r"\W*(the player|player|you|me|der spieler|spieler|ich|du|nobody|no one|none|niemand|keiner|alone|allein|nothing|nichts|-)?\W*", re.I)
FAR = re.compile(r"remote|radio|phone|call|comm|screen|message|funk|telefon|anruf|nachricht|fern|bildschirm", re.I)


def nickname(p):
    """What people call the player, "" if it is no other than the name."""
    nick = str((p or {}).get("handle") or "").strip()
    return "" if not nick or same(nick, (p or {}).get("name")) else nick


INTRODUCE = re.compile(r"\b(?:introduc\w*|my name|our names?|tell\w* .*\bnames?|vorstell\w*|stell\w* (?:mich|uns)\b|mein\w* namen?|unser\w* namen?)\b", re.I)
ANYBODY = re.compile(r"(?:.*\s)?(?:vendor|seller|merchant|trader|shopkeeper|clerk|guard|soldier|officer|cop|patrol|man|woman|boy|girl|kid|stranger|passerby|voice|bartender|barkeeper|waiter|waitress|driver|thug|"
                     r"bouncer|worker|customer|beggar|händler(?:in)?|verkäufer(?:in)?|wache|wächter(?:in)?|wachmann|soldat(?:in)?|polizist(?:in)?|mann|frau|junge|mädchen|kind|fremder?|stimme|"
                     r"barkeeper(?:in)?|wirt(?:in)?|kellner(?:in)?|fahrer(?:in)?|schläger(?:in)?|türsteher(?:in)?|arbeiter(?:in)?|kund(?:e|in)|bettler(?:in)?)(?:\s+(?:\d+|[A-Z]))?", re.I)


def called(p):
    """Everything a player is called by."""
    return [n for n in dict.fromkeys(str(x or "").strip() for x in (p.get("handle"), p.get("name"), str(p.get("name") or "").split(" ")[0])) if n]


def who_knows(state, p):
    """Who can call this player by name: the contacts, and whoever has heard it."""
    heard = [str(n) for n in p.get("known_to") or []] if isinstance(p.get("known_to"), list) else []
    return list(dict.fromkeys([*contacts(state), *(n for n in heard if not any(same(n, k) for k in contacts(state)))]))


def names_told(before, spoken_lines):
    """After a scene: whoever was there when a name was said knows it from now on. A name out of the mouth of somebody who cannot
    know it counts for nothing. The next vendor is another one: people without a name of their own forget as soon as they are out of sight."""
    state, turn = load_state(), rpgpaths.load_dict(rpgpaths.OPEN_TURN_PATH)
    said = turn.get("said") if isinstance(turn.get("said"), dict) else {}
    action = str(turn.get("action") or "")
    words = str(said.get("words") or "") or " ".join(re.findall(r'["„“»]([^"„“”«»]+)["“”«]', action))
    now = [x["name"] for x in present(state)]
    traced = any(isinstance(r, dict) and r.get("on") == "Hacking" and r.get("ok") is False for r in turn.get("rolls") or [])  # whoever is caught at it has left traces
    told = {who for who, sure in ((turn.get("judged") or {}).get("knows") or {}).items() if sure is not None and sure > 0.7}
    there, changed = [*now, *(x["name"] for x in present(before)), *([said["to"]] if said.get("to") else [])], False
    for p in [state.get("player") or {}, *(q for _, q in rpgpaths.others(state))]:
        mine = re.compile("|".join(rf"(?<!\w){re.escape(n)}(?!\w)" for n in called(p)) or r"(?!)", re.I)
        knows = who_knows(state, p)
        new = list(there) if mine.search(words) or p is state.get("player") and not said and INTRODUCE.search(action) else []
        if traced and p is state.get("player"):
            new += now
        for who, line in spoken_lines:
            if mine.search(line) and (who in told or any(same(who, k) for k in knows + new)):
                new += now
        heard = [n for n in dict.fromkeys([*(str(n) for n in p.get("known_to") or []), *new]) if not ANYBODY.fullmatch(n) or any(same(n, x) for x in now)][-30:]
        if heard != (p.get("known_to") or []):
            p["known_to"], changed = heard, True
    if changed:
        save_state(state)


def same(a, b):
    key = lambda x: re.sub(r"[\W_]+", " ", str(x)).strip().lower()  # noqa: E731
    return key(a) == key(b)


def present(state):
    """Who is there, as the scenes tell it."""
    there = [x | {"name": str(x["name"]).split("(")[0].strip()} for x in state.get("present") or [] if isinstance(x, dict) and x.get("name")
             and not (")" in str(x["name"]) and "(" not in str(x["name"]))]  # saves from before: "Varga (standing close" and "arms crossed)"
    return [x for x in there if x["name"]]


def people(state):
    """Who can be spoken to: [{"name", "how": "here" | "call"}]. Opponents in a fight are there, whatever the scene says."""
    rivals = [{"name": x["name"], "how": "here", "foe": True} for x in foes(state)]
    kin = lambda n: any(same(n, x["name"]) or same(n, re.sub(r" \d+$", "", x["name"])) for x in rivals)  # noqa: E731
    return rivals + [x for x in present(state) if not kin(x["name"])]


THING = re.compile(r"(?:\w*(?:drones?|drohnen?|cameras?|kameras?|turrets?|geschütze?|sirens?|sirenen?|helicopters?|hubschrauber|vehicles?|fahrzeuge?|crowd|menschenmenge|traffic|verkehr|terminals?|"
                   r"sensors?|sensoren|footsteps|schritte|noises?|geräusche?))", re.I)
WHERE = re.compile(r"\s+(?:(?:overhead|above|nearby|outside|below|around|everywhere|draußen|oben|überall)\b.*|(?:in|at|on|by|behind|over|near|across|from|an|am|im|auf|über|hinter|vor|neben|bei|aus)\s.*)$", re.I)


def somebody(name):
    """Can this be spoken to? "Drone overhead" or "cameras on the wall" cannot, "guard at the door" can."""
    words = WHERE.sub("", name).split()
    return bool(words) and not THING.fullmatch(words[-1])


ASIDE = re.compile(r"(?:(?:his|her|their|with|mit|seine|ihre)\s+)?(?:arms?|hands?|eyes?|arme?|hände?|augen|blick)\b.*|(?:standing|sitting|leaning|watching|waiting|holding|smiling|looking|glaring|"
                   r"smoking|kneeling|crouching|lying|stehend|sitzend|lehnend|wartend|lächelnd|verschränkte)\b.*")  # in small letters: no name


def listed(line):
    """The names of a HERE line -> [(name, only over the radio?)]. Whatever else is told about somebody is no part of the name, and
    no second person either: "Varga (standing close, arms crossed)"."""
    far = lambda x: any(FAR.search(part) and len(part.split()) < 4 for part in x.split(","))  # noqa: E731  "(eyes on the wall screen)" is here
    line = re.sub(r"\(([^()]*)(?:\)|$)", lambda m: " (remote) " if far(m[1]) else " ", line)
    out = []
    for part in re.split(r"[,;|]|\s(?:und|and|&)\s", line):
        name = re.split(r"\s+[–—-]+\s+", part.replace("(remote)", " "))[0].strip(' ."*_[]')
        if name and not NOBODY.fullmatch(name) and not PLACEHOLDER.search(part) and not ASIDE.fullmatch(name):
            out.append((name[:40], "(remote)" in part))
    return out


def meet(lines, spoke, moved, last=""):
    """After a scene: the HERE line says who is with the player. Without it: whoever spoke has come, after a change of place the
    others are left behind. -> True if a fight has ended because nobody is there any more."""
    state, turn = load_state(), rpgpaths.load_dict(rpgpaths.OPEN_TURN_PATH)
    said = turn.get("said") if isinstance(turn.get("said"), dict) else {}
    p = state.get("player") or {}
    if lines:
        found = []
        for name, far in listed(lines[-1]):
            if somebody(name) or any(same(name, n) for n in [*spoke, *(state.get("contacts") or {})]):  # a thing only if it has a voice
                found.append({"name": name, "how": "call" if far else "here"})
        if last and not moved and not any(same(last, x["name"]) for x in found):  # had the last word and is forgotten in the list: a vendor, a guard
            found.append({"name": last, "how": "here"})
    else:
        stay = [] if moved else present(state)
        found = stay + [{"name": n, "how": "here"} for n in spoke if not any(same(n, x["name"]) for x in stay)]
    out = []
    for x in found:
        if x["name"] and not any(same(x["name"], n) for n in [p.get("name"), p.get("handle"), *(n for _, x in rpgpaths.others(state) for n in (x.get("name"), nickname(x)) if n), "Narrator", *(y["name"] for y in out)]):
            out.append(x | {"how": "call"} if said.get("how") == "call" and same(x["name"], said.get("to")) else x)
    over, fight = False, state.get("fight") if foes(state) else None
    if fight:  # told twice in a row that the player is alone: the game master forgot to end the fight
        alone = bool(lines) and NOBODY.fullmatch(lines[-1]) and not any("hit" in r for r in turn.get("rolls") or [] if isinstance(r, dict))
        fight["alone"] = 0 if missed() else _int(fight.get("alone")) + 1 if alone else 0
        over = fight["alone"] > 1
        state["fight"] = None if over else fight
    if fight or (state.get("present") if lines else state.get("present") or []) != out[:PRESENT_MAX]:
        state["present"] = out[:PRESENT_MAX]
        save_state(state)
    return over


def partner(state):
    """Whom the player is talking to since the last scene, as long as they are there -> {"name", "how"} | None."""
    import hud
    said = hud.last_scene(state).get("said")
    return next((x for x in people(state) if isinstance(said, dict) and same(x["name"], said.get("to"))), None)


QUOTED = re.compile(r"""\s*["„“”»«](.+)["“”«»]\s*[.!?]?\s*""", re.S)


def speech(state, args):
    """Is this action something the player says? -> {"to": name | "", "how", "words"} | None."""
    if args[:1] == ["--say"] and len(args) > 2:
        to, words = next((x for x in people(state) + reachable(state) if same(x["name"], args[1])), None), " ".join(args[2:]).strip()
        quoted = QUOTED.fullmatch(words)
        words = quoted[1].strip() if quoted else words
    else:
        m = QUOTED.fullmatch(" ".join(args[1:] if args[:1] == ["--pick"] else args)) if args[:1] not in (["--use"], ["--fight"], ["--law"], ["--witness"], ["--jail"], ["--do"]) else None
        if not m or re.search(r'["„“”»«]', m[1]):  # '"No!" I shout and run. "Never!"' is more than words
            return None
        words, around = m[1].strip(), people(state)
        near = [x for x in around if x["how"] == "here"]
        to = next((x for x in around + reachable(state) if re.search(rf"\b{re.escape(x['name'])}\b", words, re.I)), None) or partner(state) or (
            near[0] if len(near) == 1 else around[0] if len(around) == 1 else None)
    return {"to": to["name"] if to else "", "how": to["how"] if to else "here", "words": words[:2000]} if words else None


def conversation(state, name, most=4):
    """What the two have said since they began to talk: the model remembers nothing of it."""
    import hud
    me, out = (state.get("player") or {}).get("name"), []
    for s in hud.scenes_of(state, most + 1)[::-1]:
        said = s.get("said")
        if not isinstance(said, dict) or not same(said.get("to"), name):
            break
        out.append(f"{me}: \"{said.get('words', '')[:250]}\"\n" + re.sub(r"\n+", "\n", str(s.get("text")))[:400])
    return "\n".join(out[::-1][-most:])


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
    return {r["name"]: r for r in world.current().get("roles") or []}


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
    if name and any(same(name, x) for _, p in rpgpaths.others(state) for x in (p.get("name"), p.get("handle")) if x):
        errors.append(i18n.t("err_name_taken", name=name))  # the story must know who is meant
    if errors:
        rpgpaths.save_json(draft_path(), {"values": form, "errors": errors})
        print("NOT CREATED: " + " ".join(errors))  # the form comes back with the values
        return
    lang = i18n.current(state) or "en"
    pack = load_roles()[role]
    stats = balance_stats(stats)
    inventory, vehicles, weapon, worn = [], [], None, {}
    for g in pack.get("gear") or []:
        if g["kind"] == "vehicle":
            vehicles.append(g["name"])
            continue
        it = world.make_item(g["kind"], g.get("tier", 1), g["name"], g.get("about", ""), g.get("skill"), g.get("slot"))
        if g.get("qty"):
            it["qty"] = g["qty"]
        inventory.append(it)
        if it["type"] == "weapon" and not weapon:
            weapon = it["name"]
        if world.slot_of(it) in world.SLOTS:
            worn.setdefault(world.slot_of(it), it["name"])
    look = form.get("cc_look", "").strip()
    max_hp, skills, points = 10 + 2 * stats["BODY"], dict(pack["skills"]), FREE_POINTS
    for n in range(1, FREE_POINTS + 1):  # what the form leaves open can be spent later on the page of the character
        kind, sid = resolve(form.get(f"cc_free{n}", ""))
        if kind == "skill" and _int(skills.get(sid)) < FREE_MAX:
            skills[sid], points = _int(skills.get(sid)) + 1, points - 1
    p = {
        "name": name, "handle": form.get("cc_handle", "").strip() or name, "role": role,
        "gender": gender_from(form["cc_gender"]), "look": look, "stats": stats,
        "skills": skills, "points": points, "talents": [], "hp": max_hp, "max_hp": max_hp,
        "armor": 0, "luck": {"cur": LUCK_MAX, "max": LUCK_MAX},
        "credits": pack.get("money", 300), "xp": 0, "inventory": inventory,
        "equipped": {"weapon": weapon, "armor": None},
        "cyberware": [dict(pack["trait"])] if pack.get("trait") else [],
        "conditions": [],
    }
    p["equipped"] |= worn
    dress(p)
    if vehicles:
        p["vehicles"] = vehicles
    state["player"] = p
    state["ruleset"] = RULESET
    state["character_created"] = True
    if state.get("seat"):
        state["newcomers"] = [*(state.get("newcomers") or []), name]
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
    if os.path.exists(draft_path()):
        os.remove(draft_path())
    print(f"CREATED: {name} \"{p['handle']}\" – {role}, {p['gender']}. HP {max_hp}, armor {p['armor']}, "
          f"{world.money(p['credits'])}, gear: {', '.join(x['name'] for x in inventory) or '–'}"
          f"{', vehicle: ' + ', '.join(vehicles) if vehicles else ''}.")


def set_language(raw):
    """Game language. Before character creation the world starts over in that language."""
    code = i18n.normalize(raw)
    if not code:
        print(f"Unknown language '{raw}'. Use a name (English, Deutsch, Español …) or a code (en, de, es …).")
        return
    state = load_checked() or {}
    if not rpgpaths.has_character(state):
        chosen = state.get("world")
        world.start_save(code, world.find(chosen, code) if chosen else None, overwrite=True)
        state = load_state()
    state["language"] = code
    save_state(state)
    i18n._cache.clear()
    print(f"LANGUAGE: {i18n.name(code)} ({code})" + ("" if i18n.has_pack(code) else ", buttons and menus stay English"))


def choose_world(world_id):
    """The world of a new game, before there is a character."""
    state = load_checked() or {}
    found = world.find(world_id, state.get("language"))
    if rpgpaths.has_character(state) or not found:
        print("NOT CHOSEN: " + (f"there is no world '{world_id}'." if not found else "a game is running, start a new one first."))
        return
    world.start_save(state.get("language"), found, overwrite=True)
    print(f"WORLD: {found['name']}")


GAME_FILES = ("state.json", "log.md", "visuals.json", "characters.json", "latest_scene.json", "history.jsonl",
              "creation_draft.json", "open_turn.json", "assistant.json", "world.json", "goods.json", "images", "backups")


def new_game():
    """Archive everything that belongs to the current game and start a fresh one.
    Kept: settings (API keys), made worlds, offline voices, language packs, the voice catalog."""
    old = load_state() or {}
    if not old.get("language") and not old.get("world") and old.get("character_created") is False:
        print("NEW GAME is already prepared, language not chosen yet.")
        return
    base = dest = os.path.join(rpgpaths.SAVE_DIR, "archive", time.strftime("%Y%m%d-%H%M%S"))
    n = 1
    while os.path.exists(dest):  # two new games within one second must not share (and overwrite) an archive
        n += 1
        dest = f"{base}-{n}"
    moved = []
    drafts = [x for x in os.listdir(rpgpaths.SAVE_DIR) if re.fullmatch(r"creation_draft-\w+\.json", x)]  # of the guests
    for name in (*GAME_FILES, *drafts):
        src = os.path.join(rpgpaths.SAVE_DIR, name)
        if os.path.exists(src):
            os.makedirs(dest, exist_ok=True)
            shutil.move(src, os.path.join(dest, name))
            moved.append(name)
    world.start_save(overwrite=True)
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
        new_game()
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
        print(f"ROLLED for this action: {roll_for(option, rpgpaths.load_dict(rpgpaths.OPEN_TURN_PATH).get('action', ''), bool(re.search(r'(?<!not )(?<!nicht )(?<!un)[ck]reativ', ' '.join(a), re.I)))}" if option["check"] else "NOT ROLLED: no such skill")
    elif cmd == "attack":
        nums = [x for x in a if re.fullmatch(r"(?i)(dv|sw)?\d+", x)]
        words = [x for x in a if x not in nums]
        attack(" ".join(words) or None, _int(nums[0]) if nums else 13)
    elif cmd in ("damage", "heal") and len(a) > 1 and comrade_seat(load_state() or {}, a[-1]) is not None:
        with rpgpaths.sitting(comrade_seat(load_state(), a[-1])):
            _main([cmd, *a[:-1]])
    elif cmd == "owe" and len(a) > 1:
        owe(a)
    elif cmd == "mood" and len(a) > 1:
        mood(a)
    elif cmd == "jail" and a:
        cell(a[0])
    elif cmd == "bail" and a:
        bail(" ".join(a))
    elif cmd == "free" and a:
        free(" ".join(a))
    elif cmd == "settle" and a:
        pay_back(" ".join(a))
    elif cmd == "give" and len(a) > 1:
        give(" ".join(a[:-1]), a[-1])
    elif cmd == "round" and a:
        begin_round(a[0])
    elif cmd == "idle":
        idle()
    elif cmd == "damage" and a:
        damage(" ".join(x for x in a if x != "--ap"), "--ap" in a)
    elif cmd == "heal" and a:
        heal(" ".join(a))
    elif cmd == "luck":
        luck()
    elif cmd == "rest":
        rest()
    elif cmd == "foe" and a:
        foe(a)
    elif cmd == "fight" and a and a[0].lower() in ("end", "over", "ends"):
        state = _need_state()
        if foes(state):
            state["fight"] = None
            save_state(state)
            print("FIGHT ENDS without a winner")
    elif cmd == "shop" and a:
        shop(a)
    elif cmd in ("buy", "sell") and a:
        (buy if cmd == "buy" else sell)(*a[:2])
    elif cmd == "haggle":
        haggle(*a[:1])
    elif cmd == "world" and a:
        choose_world(a[0])
    elif cmd == "payment" and a:
        payment(a[0])
    elif cmd == "credits" and a:
        credits(" ".join(a))
    elif cmd == "item":
        item(a)
    elif cmd in ("pack", "unpack") and a:  # the button in the bag: nothing else of `item` is open to the page
        item([cmd, " ".join(a)])
    elif cmd == "weather" and a:
        set_weather(" ".join(a))
    elif cmd == "equip" and a:
        equip(" ".join(a))
    elif cmd == "unequip" and a:
        unequip(" ".join(a))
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
    elif cmd == "talent" and a:
        talent(a[0])
    elif cmd == "learn" and a:
        learn(a[0])
    elif cmd == "ability" and a and not abilities.ACTIVE.get(a[0], (0, 0, 0, True))[3]:
        use_ability(a[0])
    elif cmd in ("therapy", "treat", "repair"):
        service(cmd)
    elif cmd == "status":
        status()
    elif cmd == "facts":
        facts()
    elif cmd == "correct" and " ".join(a).strip():
        correct(" ".join(a))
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

"""The police. Now and then a patrol scans everybody who arrives somewhere, by chance. It looks for military hardware (ripperdoc.py), built in or
in the bag, and for whoever is wanted (law.py). The rest is waved through. The others decide what to do, and the dice decide whether it works.

    <save>: patrol = the time of the last one, player.control = {"with": [who was there before]} as long as the player has not dealt with it
"""
import random
import re

import i18n
import jail
import law
import mapview
import world

PATROLS = {"transit": 25, "power": 25, "shop": 12, "weapons": 12, "place": 12, "clinic": 10, "ripperdoc": 10, "bar": 8, "market": 8}  # percent on arrival. Not at home, not in the wild, and never where a gang rules
STRICT = ("transit", "power")
PAUSE = 8  # ticks until there can be another one
FINE = 20  # percent of what the hardware is worth, half as much again for whoever has tried something and failed
MOVES = {"hold": None, "slip": ("Stealth", 0), "talk": ("Persuasion", 0), "bribe": ("Streetwise", -2)}
OFFICER = re.compile(r"polic|poliz|patrol|patrouille|streife|officer|\bcops?\b|guard|wache|watch|beamt|sergeant|soldat|soldier", re.I)

FORCE = re.compile(r"\bpolic|\bpoliz|\bcops?\b|police\b|polizist|\bpatrol|\bstreife", re.I)

HOLD = re.compile(r"\b(?:let (?:them|him|her|it|the)|comply|cooperat\w*|(?:hold|stand|keep|stay) still|allow|lass\w* (?:sie|ihn|es|mich|den|die|das)|halt\w* still|stillhalt\w*|steh\w* still|kooperier\w*|ergehen)\b", re.I)
BRIBE = re.compile(r"\b(?:brib\w*|bestech\w*|bestich\w*|schmier\w*|schmiergeld|(?:slip|offer|give|hand|pay) \w+ (?:\w+ )?(?:money|cash|credits?|\d+)|(?:geld|credits?|scheine?) (?:zu|an|hin))", re.I)
TALK = re.compile(r"\b(?:talk\w*|tell\w*|say\w*|explain\w*|claim\w*|pretend\w*|act like|excuse\w*|argu\w*|flirt\w*|joke\w*|distract\w*|papers|id|red(?:e|en)|sag\w*|erklär\w*|behaupt\w*|tu\w* so|ausred\w*|ausweis\w*|papiere|ablenk\w*|lenk\w* \w+ ab|diskutier\w*)\b", re.I)


def word():
    return world.extra("police") or i18n.t("police")


def is_one(name):
    return bool(OFFICER.search(str(name)) or str(name).lower() in word().lower())


def is_force(name):
    """Somebody of the police itself, not just any guard."""
    return word().lower() in str(name).lower() or bool(FORCE.search(str(name)))


def forbidden(p):
    """-> [(thing, is it built in?)]"""
    return [(x, key == "cyberware") for key in ("cyberware", "inventory") for x in p.get(key) or [] if isinstance(x, dict) and x.get("military")]


def trouble(p):
    """Is there anything the police want from this one?"""
    return bool(forbidden(p) or law.stars(p))


def reasons(p, lang=None):
    """-> what they hold against this one, for the screen and for the game master (lang = "en")."""
    return [x["name"] for x, _ in forbidden(p)] + ([i18n.t("wanted_for", lang, list=", ".join(law.wanted_for(p, lang)))] if law.stars(p) else [])


def fine(p, worse=False):
    n = sum(int(x.get("value") or 0) * max(1, int(x.get("qty") or 1)) for x, _ in forbidden(p)) * FINE // 100 + law.FINE * law.stars(p)
    return round((n * 3 // 2 if worse else n) / 10) * 10


def arrests(p, worse=False):
    """Is it the cell instead of a fine?"""
    return bool(law.stars(p)) and (law.stars(p) >= jail.ALWAYS_FROM or int(p.get("credits") or 0) < fine(p, worse))


def bribe(p):
    return fine(p) // 2


def here(state):
    spot = mapview.map_data(state)[2]
    return next((n.get("type") for n in mapview.map_data(state)[0] if n["id"] == spot), None)


def test(state, move, easier=0):
    """The roll for a move -> [skill, DV]. easier = for somebody nobody notices."""
    skill, mod = MOVES[move]
    return [skill, (12 if here(state) in STRICT else 10) + mod + law.stars(state.get("player")) // 2 - (easier if move == "slip" else 0)]


def comes(state, carrying, unseen=False, stars=0):
    """Does a patrol stand there on this arrival? Without anything to find it is only a bit of colour, so half as often. They look for whoever is wanted."""
    if int(state.get("world_tick") or 0) - int(state.get("patrol") or -PAUSE) < PAUSE:
        return False
    n = PATROLS.get(here(state), 0)
    return random.random() * 100 < (n + 10 * stars if n else 0) / (1 if carrying and not unseen else 2)

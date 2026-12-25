"""What is forbidden, who has seen it, and what comes of it. The script recognises a crime by the words of an action together with the dice that
were rolled for it, and the dice decide whether somebody was watching. The game master only gives the witness a name. A witness hesitates for
two turns: they can be talked round, frightened, paid or stopped. After that, or when the player has gone, they call the police (police.py).

    <save>: player.witness = {"name", "crime", "node", "left": turns until they call, "fresh": the scene of the deed is not told yet},
            player.wanted = {"stars": 1-5, "for": [crimes], "tick": since when, "node": where the police are on their way to}
"""
import random
import re

import i18n
import world

LAWS = {"theft": 1, "burglary": 1, "hacking": 1, "threat": 1, "assault": 2, "murder": 3, "jailbreak": 1}  # what each is worth in stars. A world may have its own: "laws"
MOST = 5
FINE = 150  # for each star
HUSH = {1: 100, 2: 300, 3: 800}  # what a witness takes to forget it
PATIENCE = 2
EYES = {"power": 90, "market": 80, "transit": 70, "shop": 70, "weapons": 70, "bar": 60, "clinic": 60, "temple": 60, "place": 50, "ripperdoc": 50}
# percent that somebody has seen a deed that went wrong, half of it for one that worked. Elsewhere (a gang's turf, the wild, at home) nobody calls the police
MOVES = {"talk": "Persuasion", "scare": "Intimidation", "pay": None, "stop": "Melee"}

ARMED = ("Shooting", "Melee")
WORDS = {k: re.compile(rf"(?<!\w)(?:{v})", re.I) for k, v in {
    "murder": r"kill\w*|murder\w*|assassinat\w*|execute\w*|slit\w* \w+ throat|finish (?:him|her|them) off|töte\w*|erschlag\w*|ermord\w*|umbring\w*|bring\w* (?:\S+ ){1,4}um\b|hinricht\w*|erschieß\w*|erstech\w*|erstich\w*",
    "theft": r"steal\w*|stole\b|robs? (?:the|a|an|him|her|them|his|their|this|that|some)\b|robbing|pickpocket\w*|shoplift\w*|pick \w+ pockets?|snatch\w*|stehl\w*|stiehl\w*|klau\w*|beklau\w*|bestehl\w*|bestiehl\w*|raub\w*|beraub\w*|ausraub\w*|entwend\w*",
    "threat": r"threat\w*|blackmail\w*|extort\w*|bedroh\w*|droh(?!ne)\w*|erpress\w*|(?:hold|keep)\w* (?:\S+ ){1,4}at gunpoint",
    "hacking": r"hack(?!ed)\w*|breach(?!ed)\w*|jack\w* into|spoof\w*|hijack\w*|anzapf\w*|zapf\w* (?:\S+ ){1,5}an\b|(?:disable|bypass|loop|kill)\w* (?:\S+ ){0,3}(?:cameras?|alarms?|security)|schalt\w* (?:\S+ ){0,3}(?:kameras?|alarm\w*) (?:\S+ )?(?:aus|ab)\b",
    "burglary": r"break\w* in\w*|broke in\w*|burgl\w*|pick\w* (?:\S+ ){0,3}locks?|lockpick\w*|crack\w*|jimmy\w*|pry\w*|forc\w* (?:\S+ ){0,2}(?:door|lock|window|gate|safe|hatch)|einbrech\w*|einbruch\w*|bre?i?ch\w* (?:\S+ ){1,5}(?:ein|auf)\b|knack\w*|aufbrech\w*|aufhebel\w*|hebel\w* (?:\S+ ){1,5}auf\b"}.items()}
ROLLED = {"theft": ("Stealth", "Athletics", "Security", "Hacking", "Tech", "Driving", "Streetwise", "Intimidation", "Toughness", *ARMED), "threat": ("Intimidation", "Persuasion"), "hacking": ("Hacking", "Tech", "Security"),
          "burglary": ("Security", "Tech", "Hacking", "Athletics", "Toughness", "Stealth", "Melee")}
OWN = re.compile(r"\b(?:my own|mein\w* eigen\w*|training|train with|trainier\w*|spar(?:ring)?\b|practi[cs]\w*|übung\w*|üben?\b|schießstand|shooting range)", re.I)
OBJECT = re.compile(r"\b(?:(?:vending )?machines?|terminals?|cars?|vehicles?|containers?|scanners?|computers?|sensors?|turrets?|engines?|tires?|fences?|signs?|barrels?|pipes?|generators?|boxe?s?|consoles?|screens?|antennas?|"
                    r"automat\w*|maschinen?|autos?|fahrzeuge?|sensor\w*|geschütz\w*|reifen|zaun|schild\w*|fass|rohre?|bildschirme?|locks?|doors?|windows?|cameras?|drones?|lights?|lamps?|bottles?|targets?|walls?|glass|panels?|crates?|cables?|schl[oö]ss\w*|türe?n?|fenster\w*|scheiben?|kameras?|drohnen?|licht\w*|lampen?|flaschen?|ziel\w*|kisten?|kabel\w*)\b", re.I)
SOMEBODY = re.compile(r"\b(?:him|her|them|he|she|man|woman|guy|guards?|vendor|clerk|thugs?|driver|somebody|someone|ihn|ihm|ihr|mann|frau|typ\w*|wache\w*|händler\w*|verkäufer\w*|fahrer\w*|jemand\w*)\b", re.I)
WITNESS = re.compile(r"\b(?:witness\w*|zeug(?:e|en|in|innen)|him|her|them|ihn|ihm|ihr|ihnen|sie)\b", re.I)


def weight(kind):
    """How many stars a crime is worth in this world, 0 = nobody minds."""
    own = world.extra("laws")
    n = own.get(kind) if isinstance(own, dict) else None
    return max(0, min(3, n)) if isinstance(n, int) and not isinstance(n, bool) else LAWS[kind]


def label(kind, lang=None):
    return i18n.t("crime_" + kind, lang) if lang else i18n.t("crime_" + kind)


def crime(text, skill, names=()):
    """What an action was for the law, by its words and by the skill the dice were rolled on -> one of LAWS | None."""
    text = re.sub(r'"[^"]*"|“[^”]*”|„[^“”]*[“”]', " ", str(text))  # what is said is not done
    plain = re.sub("|".join(rf"(?<!\w){re.escape(n)}(?!\w)" for n in names if n) or r"(?!)", " ", text)  # somebody may be called Rob
    if OWN.search(text):
        return None
    if skill in ARMED and not WORDS["burglary"].search(plain) and not WORDS["theft"].search(plain):
        named = SOMEBODY.search(text) or plain != text
        kind = None if OBJECT.search(text) and not named else "murder" if WORDS["murder"].search(plain) else "assault"
    else:
        kind = next((k for k, skills in ROLLED.items() if skill in skills and WORDS[k].search(plain)), None)
    return kind if kind and weight(kind) else None


def risk(place, kind, ok, crit, unseen=False):
    """Percent that somebody has seen it. place = the type of the place."""
    n = EYES.get(place or "place", 0)
    if not n or crit == "crit":
        return 0
    if crit == "fumble":
        return 100
    n = n / 2 if ok else n
    return max(5, min(95, n + (20 if kind in ("assault", "murder") else -20 if kind == "hacking" else 0) - 15 * bool(unseen)))


def seen(place, kind, ok, crit, unseen=False):
    return random.random() * 100 < risk(place, kind, ok, crit, unseen)


def stars(p):
    w = (p or {}).get("wanted")
    n = w.get("stars") if isinstance(w, dict) else 0
    return max(0, min(MOST, n)) if isinstance(n, int) else 0


def charge(p, node, tick, *kinds):
    """The police know of it. Changes `p`. -> the stars now."""
    old = p.get("wanted") if stars(p) else {}
    n = min(MOST, stars(p) + sum(map(weight, kinds)))
    if n:
        p["wanted"] = {"stars": n, "for": list(dict.fromkeys([*(old.get("for") or []), *kinds])), "tick": tick, "node": node}
    return n


def fade(p, tick, day):
    """A day without a new crime takes a star. Changes `p` -> did it?"""
    n, w = stars(p), p.get("wanted")
    gone = min(n, max(0, tick - int(w.get("tick") or 0)) // day) if n else 0
    if gone == n:
        p.pop("wanted", None)
    elif gone:
        p["wanted"] = w | {"stars": n - gone, "tick": int(w.get("tick") or 0) + gone * day}
    return bool(gone)


def wanted_for(p, lang=None):
    w = (p or {}).get("wanted")
    return [label(k, lang) for k in w.get("for") or [] if k in LAWS] if isinstance(w, dict) else []


def witness(p):
    w = (p or {}).get("witness")
    return w if isinstance(w, dict) and w.get("crime") in LAWS else None


def hush(p):
    return HUSH[max(1, weight(witness(p)["crime"]))]


def test(p, move, mood=0):
    """The roll for a move -> [skill, DV]. The worse the crime, the harder; whoever likes the player is easier to win over."""
    return [MOVES[move], 9 + max(1, weight(witness(p)["crime"])) - (2 if mood > 0 else -2 if mood < 0 else 0)]

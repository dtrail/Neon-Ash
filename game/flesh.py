"""What the chrome and the fights leave behind: humanity, critical injuries, worn armor, and the name somebody has made for themselves.
Every number is here. The game master only hears of it when it matters.

    player.humanity  what is left of it (no entry = all of it) | player.injuries [ids] | player.rep 0-10 | <armor>.wear
"""
import random

import i18n

LOSS = ((500, 1), (1200, 2), (10 ** 9, 3))  # value of an implant up to … : so many d6 of humanity
LOSS_MILITARY, THERAPY = 5, 2  # d6
THERAPY_COST, THERAPY_TICKS = 150, 16
REST = 2  # humanity a night in safety brings back
BRINK = 10  # an honest ripperdoc builds nothing more in below this
TREAT_COST, REPAIR_COST = 60, 40  # for each injury, for each point of armor
WEAR_FROM = 5  # a hit that gets so much through the armor leaves it weaker
REP_MAX, REP_JOB = 10, 600  # a job has to pay this much to be talked about

INJURIES = {  # each costs 1 on these skills until it is treated
    "arm": ("Melee", "Shooting", "Tech"), "leg": ("Athletics", "Stealth", "Driving"), "head": ("Hacking", "Knowledge", "Perception"),
    "eye": ("Shooting", "Perception", "Driving"), "ribs": ("Athletics", "Melee", "Toughness"), "hand": ("Hacking", "Security", "Medicine"),
    "jaw": ("Persuasion", "Intimidation", "Streetwise")}
SOCIAL = ("Persuasion", "Streetwise")


def most(p):
    return 50 + 10 * int((p.get("stats") or {}).get("PRES") or 0)


def humanity(p):
    n = p.get("humanity")
    return most(p) if not isinstance(n, (int, float)) or isinstance(n, bool) else max(0, min(most(p), int(n)))


def change(p, n):
    """-> by how much it has really changed."""
    before = humanity(p)
    p["humanity"] = max(0, min(most(p), before + n))
    return p["humanity"] - before


def loss_dice(it):
    """What building this in takes."""
    return LOSS_MILITARY if it.get("military") else next(n for top, n in LOSS if int(it.get("value") or 0) <= top)


def d6(n):
    return sum(random.randint(1, 6) for _ in range(n))


def cold(p):
    """-> 0, -1 below half of the humanity, -2 below a quarter."""
    now, all_ = humanity(p), most(p)
    return -2 if now < all_ / 4 else -1 if now < all_ / 2 else 0


def injuries(p):
    return [x for x in p.get("injuries") or [] if x in INJURIES] if isinstance(p.get("injuries"), list) else []


def injure(p):
    """A critical injury -> its id, None if there is no part left for it."""
    left = [x for x in INJURIES if x not in injuries(p)]
    new = random.choice(left) if left else None
    if new:
        p["injuries"] = [*injuries(p), new]
    return new


def label(x, lang=None):
    return i18n.t("injury_" + x, lang)


def rep(p):
    n = p.get("rep")
    return max(0, min(REP_MAX, n)) if isinstance(n, int) and not isinstance(n, bool) else 0


def fame(p, n):
    """-> by how much the reputation has really changed."""
    before = rep(p)
    p["rep"] = max(0, min(REP_MAX, before + n))
    return p["rep"] - before


def weight(p, sid, big_name=False):
    """What all this adds to or takes from a check on a skill -> [(key of the text, number)]."""
    out = [("injury_" + x, -1) for x in injuries(p) if sid in INJURIES[x]]
    if sid in SOCIAL and cold(p):
        out.append(("humanity", cold(p)))
    known = rep(p) // 3 + (1 if big_name else 0)
    if sid in ("Intimidation", "Streetwise") and known:
        out.append(("reputation", known))
    return out


def told(p):
    """For the game master, only what matters now -> [sentences]."""
    out = []
    if injuries(p):
        out.append("Injured until treated: " + ", ".join(f"{label(x, 'en')} (-1 on {', '.join(INJURIES[x])})" for x in injuries(p)))
    if not humanity(p):
        out.append("Humanity 0: on the brink of losing their mind to the implants. They hear and see what is not there, people feel it and keep their distance")
    elif cold(p):
        out.append(f"Humanity {humanity(p)}/{most(p)}: the implants have made them cold, others notice")
    if rep(p) >= 3:
        out.append(f"Reputation {rep(p)}/{REP_MAX}: stories go around about somebody like them, though a stranger does not know the face or the name")
    return out

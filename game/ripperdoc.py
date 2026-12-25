"""Implants and the people who build them in. An implant works only in the body, and only a ripperdoc gets it there (in other worlds a
surgeon, a rune carver …: "doctor" in the world file). Add-ons are the exception: they plug into an implant that is there already,
anywhere, one into each, and come out again.

"ripperdoc" and "blackdoc" are types of places on the map. The second kind works in secret and sells military hardware, which nobody else
has. Whoever carries that is in trouble when the police scan them: police.py.
"""
import re

import i18n
import mapview
import world

DOCTORS = (("ripperdoc", "blackdoc"), ("clinic",), ("market",), ("shop",), ("weapons",))  # made worlds from before have no ripperdoc: there the next best does it
WORDS = re.compile(r"\b(?:ripper\w*|\w*surgeons?|\w*chirurg\w*)\b", re.I)
FEE, FEE_MIN = 15, 50  # percent of its value for building in what was bought somewhere else. Taking out costs the least there is
TICKS = 2  # so long it takes


def kinds(state):
    """The types of places where somebody builds in."""
    there = {n.get("type") for n in mapview.map_data(state)[0]}
    return next((group for group in DOCTORS if there & set(group)), ())


def at_work(state, shops):
    """Of the shops that are open for the player right now, the one of a ripperdoc | None."""
    types = {n["id"]: n.get("type") for n in mapview.map_data(state)[0]}
    return next((s for s in shops if s.get("doctor") or s.get("fixed") and types.get(s.get("node")) in kinds(state)), None)


def known(state):
    """Where the player could go for it -> [names]."""
    return [str(n.get("name")).split(" – ")[0] for n in mapview.map_data(state)[0] if n.get("discovered") and n.get("type") in kinds(state)]


def word():
    return world.extra("doctor") or i18n.t("doctor")


def fee(it, s):
    """Whoever sells an implant builds it in without asking for more."""
    return 0 if it.get("fitting") == s["name"] else max(FEE_MIN, round(world.worth(it) * FEE / 500) * 5)


def loose(p):
    """Implants that are only carried."""
    return [it for it in p.get("inventory") or [] if isinstance(it, dict) and it.get("type") == "implant"]


def built_in(p):
    return [c for c in p.get("cyberware") or [] if isinstance(c, dict)]


def socket(p):
    """The first implant without an add-on | None. What somebody was born with takes none."""
    return next((c for c in built_in(p) if c.get("bonus") and not c.get("addon")), None)


def addons(p):
    return [c["addon"] for c in built_in(p) if isinstance(c.get("addon"), dict)]


def bare(it):
    """A thing as it sits in the body."""
    return {k: v for k, v in it.items() if k not in ("type", "packed", "damp", "wet", "qty", "fitting")}

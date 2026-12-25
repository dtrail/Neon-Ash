"""The cell. Whoever is wanted and can't pay, has four stars or more, or loses a fight against the police sits for some rounds. In a group they can
sit it out and watch the others, alone the time passes at once. Getting out early takes hard rolls: the moves here, or ideas of one's own that use
what the scenes in the cell bring up. Two ideas that work open the door, an especially creative one does it alone. The others can pay the bail or
come and get somebody out. engine.py does it, every number is here.

    <save>: player.jail = {"left", "of": rounds, "from": where it happened, "edge": ideas that have worked, "sit": waits and only watches, "fresh"}
"""
import law

TERM = {1: 2, 2: 3, 3: 4, 4: 6, 5: 8}  # stars: rounds
MOST = 12
ALWAYS_FROM = 4  # so many stars can't be paid off any more
TICKS = 8  # four hours for each round, when nobody else is waiting
MOVES = {"crack": ("Security", 14), "slip": ("Stealth", 14), "talk": ("Persuasion", 15), "bribe": ("Streetwise", 13)}
LEAST, HARDEST, CREATIVE = 13, 17, 12  # for ideas of one's own
WATCHED, WATCHED_CREATIVE = 8, 6  # whoever is good at something is watched all the more: so much the dice themselves have to show at least (8 = 42 %, 6 = 72 %)
EDGES, EASIER = 2, 2  # so many ideas that work are a way out, each of them makes the moves above easier by that
LEGAL = ("served", "bail", "talk", "bribe")  # nothing is held against them afterwards
TALKERS = ("Persuasion", "Streetwise", "Knowledge")  # an idea that rests on these gets somebody out with the blessing of the police


def of(p):
    j = (p or {}).get("jail")
    return j if isinstance(j, dict) and isinstance(j.get("left"), int) and j["left"] > 0 else None


def sits(p):
    """Has this one decided to wait and only watch?"""
    return bool((of(p) or {}).get("sit"))


def sentence(p, more=0):
    return min(MOST, TERM[max(1, law.stars(p))] + more)


def edge(p):
    n = (of(p) or {}).get("edge")
    return max(0, min(EDGES, n)) if isinstance(n, int) else 0


def bribe(p):
    return law.FINE * max(1, law.stars(p))


def bail(p):
    return 2 * bribe(p)


def test(p, move, bonus=0):
    """The roll for a move -> [skill, DV]. bonus = attribute, skill and gear of this one."""
    skill, dv = MOVES[move]
    return [skill, max(dv + (law.stars(p) >= ALWAYS_FROM), bonus + WATCHED) - EASIER * edge(p)]


def bounded(dv, creative=False, bonus=0):
    """How hard an idea is: the game master says it, but it is never easy, not even for the best."""
    return max(CREATIVE, bonus + WATCHED_CREATIVE) if creative else max(LEAST, min(HARDEST, int(dv)), bonus + WATCHED)

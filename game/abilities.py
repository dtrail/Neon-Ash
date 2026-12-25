"""What a character can learn besides skills and talents. Talents (engine.py, skills.json) come by themselves with level 3 and always work.
Abilities come from doing: who succeeds often enough with a skill, or once brilliantly, gets one of it for nothing (engine.practice()), and the
game master gives it a name that fits the scene. Or they are bought with XP. What they do stands fixed here, whatever they are called.
The active ones are buttons for the right moment and need some rounds afterwards, the strongest a day. The passive ones always work.
engine.use_ability() has the effects of the active ones, the texts are ability_<id> and ability_<id>_info in lang/.
"""
import re

import i18n

DAY = "day"
# id: (its skill, the rounds until it works again or DAY, where: "fight" | "calm" | "any", is it the action of a turn? If not it works at once, like luck)
ACTIVE = {
    "whirl": ("Melee", 3, "fight", True), "suppress": ("Shooting", 3, "fight", True), "breakaway": ("Athletics", DAY, "fight", True),
    "secondwind": ("Toughness", 5, "fight", False), "vanish": ("Stealth", 4, "fight", True), "fastlane": ("Driving", DAY, "calm", False),
    "overload": ("Hacking", 3, "fight", True), "fieldrepair": ("Tech", DAY, "any", False), "masterkey": ("Security", 5, "any", False),
    "surgery": ("Medicine", DAY, "any", False), "analyse": ("Perception", 5, "fight", False), "insight": ("Knowledge", DAY, "calm", True),
    "ceasefire": ("Persuasion", DAY, "fight", True), "facedown": ("Intimidation", 4, "fight", True), "favour": ("Streetwise", DAY, "fight", False)}
PASSIVE = {"ironwill": "Toughness", "rollwith": "Athletics", "ghost": "Stealth", "chromed": "Tech", "fastheal": "Medicine", "fortune": "Perception",
           "coolhead": "Persuasion", "streetname": "Streetwise"}
SKILL_NEEDED = 2
COST = 2  # XP, and one more for each that was bought already. The first one is free
DEEDS = 5  # successes with a skill until it gives an ability, twice as many for the second one. A double six is enough by itself


def every():
    return [*ACTIVE, *PASSIVE]


def skill_of(aid):
    return ACTIVE[aid][0] if aid in ACTIVE else PASSIVE[aid]


def of(p):
    mine = p.get("abilities")
    return [x for x in mine if x in ACTIVE or x in PASSIVE] if isinstance(mine, list) else []


def earned(p):
    """Those that came from doing: they make the others no more expensive."""
    return [x for x in of(p) if x in (p.get("earned") or [])]


def cost(p):
    bought = len(of(p)) - len(earned(p))
    return COST + bought if bought else 0


def next_deed(p, skill):
    """-> (the ability that doing would bring next, successes so far, successes it takes) | None."""
    mine = [x for x in every() if skill_of(x) == skill]
    left = [x for x in mine if x not in of(p)]
    done = p["deeds"].get(skill) if isinstance(p.get("deeds"), dict) else 0
    return (left[0], int(done or 0), DEEDS * (1 + sum(x in earned(p) for x in mine))) if left else None


def waits(p, aid):
    """Rounds until this one works again."""
    n = p["cool"].get(aid) if isinstance(p.get("cool"), dict) else 0
    return n if isinstance(n, int) else 0


def open_to(p):
    """What could be learned now, as far as the skills go."""
    skills = p.get("skills") or {}
    return [x for x in every() if x not in of(p) and int(skills.get(skill_of(x)) or 0) >= SKILL_NEEDED]


def own(p, aid):
    """What the game master has called it and how it looks -> {"name", "look"} | {}."""
    names = (p or {}).get("ability_names")
    x = names.get(aid) if isinstance(names, dict) else None
    return x if isinstance(x, dict) and x.get("name") else {}


def label(aid, p=None):
    return str(own(p, aid).get("name") or i18n.t("ability_" + aid))


def fitting(aid, fighting):
    return ACTIVE[aid][2] in ("any", "fight" if fighting else "calm")


def named(p, text):
    """The ability somebody means who has typed its name | None."""
    return next((x for x in of(p) if x in ACTIVE for name in (label(x, p), label(x)) if re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text, re.I)), None)

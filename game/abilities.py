"""What a character can learn besides skills and talents. Talents (engine.py, skills.json) come by themselves with level 3 and always work.
Abilities are bought with XP in the course of the game. The active ones are buttons for the right moment, each once per fight or once a day. The passive ones
always work. engine.use_ability() has the effects of the active ones, the texts are ability_<id> and ability_<id>_info in lang/.
"""
import re

import i18n

FIGHT, DAY = "fight", "day"
# id: (its skill, how often, where: "fight" | "calm" | "any", is it the action of a turn? If not it works at once, like luck)
ACTIVE = {
    "whirl": ("Melee", FIGHT, "fight", True), "suppress": ("Shooting", FIGHT, "fight", True), "breakaway": ("Athletics", DAY, "fight", True),
    "secondwind": ("Toughness", FIGHT, "fight", False), "vanish": ("Stealth", FIGHT, "fight", True), "fastlane": ("Driving", DAY, "calm", False),
    "overload": ("Hacking", FIGHT, "fight", True), "fieldrepair": ("Tech", DAY, "any", False), "masterkey": ("Security", DAY, "any", False),
    "surgery": ("Medicine", DAY, "any", False), "analyse": ("Perception", FIGHT, "fight", False), "insight": ("Knowledge", DAY, "calm", True),
    "ceasefire": ("Persuasion", DAY, "fight", True), "facedown": ("Intimidation", FIGHT, "fight", True), "favour": ("Streetwise", DAY, "fight", False)}
PASSIVE = {"ironwill": "Toughness", "rollwith": "Athletics", "ghost": "Stealth", "chromed": "Tech", "fastheal": "Medicine", "fortune": "Perception",
           "coolhead": "Persuasion", "streetname": "Streetwise"}
SKILL_NEEDED = 2
COST = 2  # XP, and one more for each that is there already. The first one is free


def every():
    return [*ACTIVE, *PASSIVE]


def skill_of(aid):
    return ACTIVE[aid][0] if aid in ACTIVE else PASSIVE[aid]


def of(p):
    mine = p.get("abilities")
    return [x for x in mine if x in ACTIVE or x in PASSIVE] if isinstance(mine, list) else []


def cost(p):
    return COST + len(of(p)) if of(p) else 0


def open_to(p):
    """What could be learned now, as far as the skills go."""
    skills = p.get("skills") or {}
    return [x for x in every() if x not in of(p) and int(skills.get(skill_of(x)) or 0) >= SKILL_NEEDED]


def label(aid):
    return i18n.t("ability_" + aid)


def fitting(aid, fighting):
    return ACTIVE[aid][2] in ("any", "fight" if fighting else "calm")


def named(p, text):
    """The ability somebody means who has typed its name | None."""
    return next((x for x in of(p) if x in ACTIVE and re.search(rf"(?<!\w){re.escape(label(x))}(?!\w)", text, re.I)), None)

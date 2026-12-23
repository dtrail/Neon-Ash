"""The weather of the running game: what falls from the sky, whether it reaches the player, and which of their things it could harm.

The game master and the assistant read it as hints. One rule comes with it: a sensitive thing that lies open in the wet for two scenes gets
wet and helps 1 less until it has dried indoors. Nothing ever breaks.
The game master sets the weather (DO: weather rain), the type of the place says whether there is a roof.
"""
import re

import i18n
import mapview

KINDS = {  # what is stored -> other words a game master may use
    "rain": "rainy raining drizzle downpour shower regen regnerisch nieselregen niesel starkregen platzregen schauer",
    "storm": "stormy thunderstorm thunder gewitter sturm stürmisch unwetter",
    "snow": "snowy snowing snowfall blizzard hail sleet schnee schneefall schneesturm hagel schneeregen",
    "fog": "foggy mist misty haze smog nebel neblig dunst",
    "clear": "sunny sun dry fair cloudy overcast none klar sonnig sonne trocken heiter bewölkt wolkig",
}
WET = ("rain", "storm", "snow")
MARKS = {"rain": "🌧️", "storm": "⛈️", "snow": "🌨️", "fog": "🌫️"}
INDOORS = ("home", "bar", "shop", "weapons", "clinic", "temple", "safehouse", "ripperdoc", "club")  # the last three: older saves
OUTDOORS = ("market", "gang", "nature", "ruin", "danger")  # the rest (a station, a tower …) can be both
SKILLS = ("Hacking", "Tech", "Security")  # their tools are sensitive to water, except for plain metal
MECHANICAL = re.compile(r"dietrich|lock ?pick|\bpicks?\b|skeleton key|nachschlüssel|werkzeug|tool ?(?:kit|box|belt)|schraub|wrench|screwdriver|hammer|zange|pliers|"
                        r"brech(?:stange|eisen)|crowbar|\bsäge|\bsaw\b|\bfeile|\bdraht|\bwire\b", re.I)
ELECTRONICS = re.compile(r"\b(?:cyber|ghost|net|hack)?[- ]?deck\b(?! of\b)|datapad|\bpad\b|tablet|laptop|computer|terminal|konsole|console|drohne|drone|kom+link|comm?link|"
                         r"\bhandy\b|telefon|phone|funkgerät|\bradio\b|walkie|kamera|camera|scanner|sensor|\bholo|(?<!kartoffel)chip\b|elektro|electro|"
                         r"\bakku|batter(?:y|ie)|jammer|störsender|datenträger|festplatte|\busb\b", re.I)


OVER = re.compile(r"\b(?:no|not|kein\w*|stop\w*|end(?:s|ed|et)?|over|vorbei|aufgehört|hört auf)\b", re.I)


def kind(words):
    """'heavy rain' -> "rain", 'the rain stops' -> "clear", None if no word of it is a weather."""
    for w in re.findall(r"\w+", str(words).lower()):
        for k, others in KINDS.items():
            if w == k or w in others.split():
                return "clear" if OVER.search(str(words)) else k
    return None


def now(state):
    """-> (kind or None, since which tick). None: nobody has said anything about it yet."""
    w = state.get("weather")
    w = w if isinstance(w, dict) else {"kind": w}
    k, since = w.get("kind"), w.get("since")
    return (k if isinstance(k, str) and k in KINDS else None), (since if isinstance(since, int) else None)


OPEN = re.compile(r"\b\w*(?:alleys?|alleyways?|streets?|roads?|markets?|squares?|yards?|courtyards?|rooftops?|bridges?|piers?|docks?|parks?|plazas?|fields?|forests?|woods|beach|gassen?|straßen?|"
                  r"markt|platz|dächer|dach|brücke|wald|felder|feld|strand|friedhof|hinterhof|innenhof|schulhof|\bhof|parkplatz)\b", re.I)
ROOF = re.compile(r"\b\w*(?:rooms?|halls?|bar|shops?|stores?|workshops?|offices?|tunnels?|sewers?|cellars?|basements?|apartments?|lobby|elevators?|corridors?|hallways?|cabins?|cars?|trains?|clinic|"
                  r"warehouses?|inside|zimmer|räume?|halle|laden|werkstatt|büro|kanalisation|keller|wohnung|aufzug|flur|gang|kabine|wagen|zug|klinik|lagerhalle|drinnen)\b", re.I)
BEHIND = re.compile(r"\s+(?:behind|at|of|near|by|next to|outside|in front of|under|hinter|bei|am|an der|vor|neben|unter|der|des)\s", re.I)


def by_name(spot):
    """"Alley behind the bar" is out in the open, "Back room" is not, "The old station" could be both."""
    if re.match(r"\W*(?:inside|under|beneath|im inneren|unter)\b", spot, re.I):
        return True
    if re.match(r"\W*(?:outside|draußen|in front of|vor)\b", spot, re.I):
        return False
    head = BEHIND.split(spot, maxsplit=1)[0]
    last = max([(m.end(), roof) for kind, roof in ((OPEN, False), (ROOF, True)) for m in kind.finditer(head)], default=None)
    return last[1] if last else None


def indoors(state):
    """Has the player a roof over the head? True, False, or None: nobody knows. A place of the map says it by its type, a spot of the
    story by what the decision model has read in the scene (location["roof"]), or by its name."""
    loc = state.get("location") if isinstance(state.get("location"), dict) else {"name": state.get("location")}
    nodes, _, here = mapview.map_data(state)
    node = next((n for n in nodes if n["id"] == here), {})
    if node and loc.get("name") == node.get("name"):
        if node.get("type") in (*INDOORS, *OUTDOORS):
            return node["type"] in INDOORS
        return loc.get("roof") if isinstance(loc.get("roof"), bool) else None
    return loc["roof"] if isinstance(loc.get("roof"), bool) else by_name(str(loc.get("name") or ""))


def sensitive(it):
    """Would water harm this thing? Electronics by their name, tools for machines and locks unless they are plain metal, and whatever the story calls fragile."""
    if not isinstance(it, dict) or it.get("type") in ("implant", "consumable"):
        return False
    bonus, name = it.get("bonus") if isinstance(it.get("bonus"), dict) else {}, str(it.get("name") or "")
    return it.get("fragile") == "water" or bool(ELECTRONICS.search(name)) or (
        it.get("type") == "tool" and any(s in bonus for s in SKILLS) and not MECHANICAL.search(name))


def things(state, packed=False):
    """The sensitive things that lie open, or those that are packed away -> [names]."""
    inv = (state.get("player") or {}).get("inventory") or []
    return [str(it.get("name") or "?") for it in inv if isinstance(it, dict) and bool(it.get("packed")) == packed and (packed or sensitive(it))]


def exposed(state):
    """What gets wet right now, for sure -> [names]."""
    return things(state) if now(state)[0] in WET and indoors(state) is False else []


SOAKED = 2  # so many scenes out in the wet


def characters(state):
    """Everybody who plays: the guests of a game together stand in the same rain."""
    party = state.get("party") if isinstance(state.get("party"), dict) else {}
    return [p for p in [state.get("player"), *(x.get("player") for x in party.values() if isinstance(x, dict))] if isinstance(p, dict)]


def after_scene(state, new=True):
    """At the end of a scene: what lay open in the wet gets damp, then wet; under a roof everything dries. Out in the wet only the
    things of the one whose turn it was count, or a round of four would be four scenes. -> (changed?, [names that got wet now])."""
    inv = lambda p: [it for it in p.get("inventory") or [] if isinstance(it, dict)]  # noqa: E731
    dry, changed, wet = indoors(state), False, []
    for it in (it for p in characters(state) for it in inv(p)) if dry else ():
        changed = [it.pop(k, None) for k in ("damp", "wet")] != [None, None] or changed
    if new and dry is False and now(state)[0] in WET:
        for it in inv(state.get("player") or {}):
            if not it.get("packed") and not it.get("wet") and sensitive(it):
                n, changed = (it.pop("damp") if isinstance(it.get("damp"), int) else 0) + 1, True
                it |= {"wet": True} if n >= SOAKED else {"damp": n}
                wet += [str(it.get("name") or "?")] if n >= SOAKED else []
    rain, soaked = now(state)[0] in WET, i18n.t("cond_soaked")
    for p in characters(state):  # and the people themselves: only to be seen and told, it costs nothing
        if dry or not rain:
            had = p.get("conditions") or []
            changed = p.pop("soaking", None) is not None or soaked in had or changed
            if soaked in had:
                p["conditions"] = [c for c in had if c != soaked]
    p = state.get("player") or {}
    if new and dry is False and rain and soaked not in (p.get("conditions") or []):
        p["soaking"], changed = (p["soaking"] if isinstance(p.get("soaking"), int) else 0) + 1, True
        if p["soaking"] >= SOAKED:
            p.pop("soaking")
            p["conditions"] = [*(p.get("conditions") or []), soaked]
    return changed, wet


def told(state, minutes, most=None):
    """The facts for the game master and the assistant, "" as long as there is nothing to say."""
    k, since = now(state)
    names = lambda xs: ", ".join(xs[-most:] if most else xs) + (f" (+{len(xs) - most} more)" if most and len(xs) > most else "")  # noqa: E731
    out, open_, away = [], things(state), things(state, packed=True)
    if k:
        tick = state.get("world_tick")
        hours = (tick - since) * minutes // 60 if isinstance(tick, int) and since is not None else 0
        out.append(f"Weather: {k}" + (f", for {hours} hours now" if hours > 0 else "") + ".")
    if k in WET:
        roof = indoors(state)
        if roof:
            out.append("The player is indoors and dry.")
        elif roof is False:
            out.append("The player is outside." + (f" Exposed to the {k}: {names(open_)}." if open_ else " Nothing they carry openly minds the water."))
        else:
            out.append("Not known whether there is a roof here, go by the story." + (f" Without one these are exposed to the {k}: {names(open_)}." if open_ else ""))
        if open_ and not roof:
            out.append("Nothing breaks or gets lost because of it: what stays out in it for two scenes gets wet, the script counts that.")
    wet = [str(it.get("name")) for it in (state.get("player") or {}).get("inventory") or [] if isinstance(it, dict) and it.get("wet")]
    if wet:
        out.append(f"Wet, works a little worse until it has dried indoors: {names(wet)}.")
    if away:
        out.append(f"Packed away, safe from water: {names(away)}.")
    return " ".join(out)

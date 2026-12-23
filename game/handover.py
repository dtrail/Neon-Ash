"""Somebody hands the player a thing, and the game master forgets to write it down: then it is booked from the words of the scene.
Only where nothing else is possible: "Juna slides a microchip across the table toward Ahmed." In doubt nothing is booked."""
import re

GIVES = r"(?:hands|gives|passes|slides|pushes|tosses|throws|slips|presses|shoves|reicht|gibt|schiebt|wirft|drückt|steckt|überreicht|übergibt)"
ONE = r"(?:an?|the|einen|eine|ein|den|die|das)"
THING = r"(?P<thing>[\w'’-]+(?:\s+[\w'’-]+){0,3}?)"
END = r"(?=\s*[,.;:!?]|\s+(?:across|over|to|towards?|into|in|onto|with|from|and|that|which|before|as|while|for|back|über|auf|zu|mit|aus|von|und|bevor|während|hin|herüber|rüber|zurück)\b|\s*$)"
PART = re.compile(r"[^.!?\n]+[.!?]?")
NO_THING = re.compile(  # gestures, and what is eaten or drunk at once
    r"\b(?:look|glance|smile|grin|nod|wink|hand|finger|shoulder|elbow|arm|punch|blow|kick|word|warning|question|answer|message|sign|signal|chance|moment|choice|second|minute|"
    r"coffee|tea|beer|drink|glass|mug|cup|shot|water|bowl|plate|food|menu|bill|cigarette|chair|stool|door|price|discount|kiss|hug|name|address|job|"
    r"blick|lächeln|grinsen|nicken|wink|finger|schulter|ellbogen|schlag|tritt|wort|warnung|frage|antwort|nachricht|zeichen|chance|augenblick|wahl|sekunde|minute|"
    r"\w*kaffee|tee|\w*bier|getränk|glas|becher|tasse|wasser|schüssel|schale|teller|essen|karte|rechnung|zigarette|stuhl|hocker|tür|preis|rabatt|kuss|adresse|auftrag|schubs|stoß|stups)$", re.I)
PRICE = re.compile(r"\b(?:credits?|coins?|münzen|money|geld|price|costs?|sells?|buy|preis|kostet|verkauf\w*|kaufen)\b", re.I)


def found(text, names, others=()):
    """The thing somebody hands over to the player in this scene | None. names = the player's, others = those of the other players."""
    told = "\n".join(re.sub(r"^\[[^\]]*\]:?\s*", "", x) for x in text.splitlines() if not re.match(r"\s*\[(?!narrator|erzähler)[^\]]+\]", x, re.I))
    if PRICE.search(text):
        return None
    who = "(?:" + "|".join(["you", "dir", *(re.escape(n) for n in names if len(n) > 1)]) + r")(?!['’\w])"
    whose = "(?:your|deine[nr]?|" + "|".join(re.escape(n) + r"['’]?s" for n in names if len(n) > 1) + ")"
    first = re.compile(rf"\b{GIVES}\s+{who}\s+(?:(?:over|across|über)\s+\w+\s+\w+\s+)?{ONE}\s+{THING}{END}", re.I)
    last = re.compile(rf"\b{GIVES}\s+{ONE}\s+{THING}{END}[^.!?;\"„“]*?\b(?:(?:to|towards?|zu)\s+{who}|{who}\s+(?:zu|hin|herüber|rüber)\b|(?:into|in)\s+{whose}\s+(?:\w+\s+)?(?:hands?|palm|pocket|hand|hände|tasche)\b)", re.I)
    players = re.compile(r"\b(?:you|du|i|ich|" + "|".join(re.escape(n) for n in (*names, *others) if len(n) > 1) + r")\b(?!['’])", re.I)
    maybe = re.compile(r"\b(?:if|would|could|wants?|offers?|almost|not|never|wenn|falls|würde|könnte|will|fast|nicht|nie|beinahe)\b", re.I)
    for part in PART.findall(told):
        m = first.search(part) or last.search(part)
        if not m or maybe.search(part) or players.search(re.split(r"[,;]|\b(?:and|und|as|while|als|während)\b", part[:m.start()])[-1]):
            continue
        thing = " ".join(m["thing"].split())
        if re.search(r"\b(?:einen|eine|ein|den|die|das)\s+" + re.escape(m["thing"]), m[0]):  # "einen kleinen Chip": without the bent words
            thing = re.sub(r"^(?:[a-zäöüß][\w-]*\s+)+(?=[A-ZÄÖÜ])", "", thing)
        if not NO_THING.search(thing):
            return thing[0].upper() + thing[1:]
    return None


def loose(text, names):
    """The same when somebody else is sure that something was handed over: also what is laid down or left for the player."""
    verb = r"(?:hands?|gives?|passes|slides|pushes|tosses|throws|slips|presses|lends?|leaves|lays|sets|places|drops|reicht|gibt|schiebt|wirft|drückt|steckt|leiht|überlässt|legt|stellt)"
    told = "\n".join(re.sub(r"^\[[^\]]*\]:?\s*", "", x) for x in text.splitlines() if not re.match(r"\s*\[(?!narrator|erzähler)[^\]]+\]", x, re.I))
    for m in re.finditer(rf"\b{verb}\s+(?:[\w'’-]+\s+){{0,2}}?{ONE}\s+{THING}{END}", told, re.I):
        thing = " ".join(m["thing"].split())
        if re.search(r"\b(?:einen|eine|ein|den|die|das)\s+" + re.escape(m["thing"]), m[0]):
            thing = re.sub(r"^(?:[a-zäöüß][\w-]*\s+)+(?=[A-ZÄÖÜ])", "", thing)
        if not NO_THING.search(thing) and thing.lower() not in {n.lower() for n in names}:
            return thing[0].upper() + thing[1:]
    return None


def core(name):
    """'Small microchip' and 'Microchip' are the same thing."""
    words = re.findall(r"\w+", str(name).lower())
    return words[-1] if words else ""

"""Speaker-tag normalisation for GM scenes (used by hud.py and server.py).

Scene format:
    [Narrator]: Der Regen prasselt ...
    [Dex|m|trocken]: "Gute Wahl, Runner."
    [Narrator]: Er schiebt das Deck über die Theke.

normalize_scene() repairs what models get wrong most often:
  * untagged text before the first tag      -> [Narrator]
  * an untagged paragraph after an NPC line -> [Narrator] (the "narrator stays Dex" bug)
  * [Erzähler] / [GM]                       -> [Narrator]
  * code fences and markdown emphasis are removed
"""
import re

TAG_RE = re.compile(r"^\s*\[([^\]\n]{1,80})\]\s*:\s*", re.MULTILINE)
NARRATOR_ALIASES = {"narrator", "erzähler", "erzaehler", "erzählerin", "gm", "spielleiter",
                    "narrador", "narradora", "narrateur", "narratrice", "narratore", "narratrice"}
INLINE_TAG_RE = re.compile(r"(?<=\S)[ \t]+(?=\[[^\]\n]{1,80}\][ \t]*:)")
FENCE_RE = re.compile(r"```\s*json\b.*?```", re.DOTALL)  # data is never story
FENCE_LINE_RE = re.compile(r"^\s*```[\w-]*\s*$", re.MULTILINE)     # a fence around the scene: keep the scene
QUOTES = ('"', "„", "“", "»", "«", "‚", "'")


def _is_narrator(tag):
    return tag.split("|")[0].strip().lower() in NARRATOR_ALIASES


def _clean(text):
    text = FENCE_LINE_RE.sub("", FENCE_RE.sub("", text))
    text = re.sub(r"(\*\*|__|\*|`)", "", text)
    # a tag in the middle of a line ('Er dreht sich um. [Dex|m]: "Was?"') starts its own line
    text = INLINE_TAG_RE.sub("\n", text)
    return text.strip()


def _quote_open(s):
    """Has the text an opening quote mark that is not closed yet?"""
    if s.count('"') % 2:
        return True
    if "„" in s:
        return s.count("„") > s.count("“") + s.count("”") + s.count('"')
    return s.count("“") > s.count("”") or s.count("«") != s.count("»")


def parse_segments(text):
    """Return [(tag, body), ...]; tag is the raw tag content, e.g. 'Mira|w|ruhig'."""
    text = _clean(text or "")
    segments = []
    paragraphs = re.split(r"\n\s*\n", text)
    current = "Narrator"
    for para in paragraphs:
        para = para.strip()
        if not para:
            continue
        matches = list(TAG_RE.finditer(para))
        if not matches or matches[0].start() > 0:
            # Untagged start of a paragraph is always the narrator: a new
            # paragraph after NPC dialogue must not keep the NPC voice.
            head_end = matches[0].start() if matches else len(para)
            head = para[:head_end].strip()
            if head:
                current = "Narrator"
                segments.append((current, head))
        for i, m in enumerate(matches):
            tag = m.group(1).strip()
            end = matches[i + 1].start() if i + 1 < len(matches) else len(para)
            body = para[m.end():end].strip()
            current = "Narrator" if _is_narrator(tag) else tag
            if not body:
                continue
            lines = [ln.strip() for ln in body.split("\n") if ln.strip()]
            if current != "Narrator" and lines[0].startswith(QUOTES):
                # Quoted NPC speech: a following unquoted line is narration
                # ('"Hallo." \n Sie geht.'), not the NPC talking on.
                # A quote that is still open goes on in the next line (if it is closed at all).
                spoken = [lines[0]]
                for j, ln in enumerate(lines[1:], 1):
                    if ln.startswith(QUOTES) or (_quote_open("\n".join(spoken)) and any(
                            not _quote_open("\n".join(spoken + lines[j:k])) for k in range(j + 1, len(lines) + 1))):
                        spoken.append(ln)
                        continue
                    segments.append((current, "\n".join(spoken)))
                    segments.append(("Narrator", "\n".join(lines[j:])))
                    current = "Narrator"
                    break
                else:
                    segments.append((current, "\n".join(spoken)))
                continue
            segments.append((current, body))
    # Merge consecutive blocks of the same speaker (fewer TTS calls).
    merged = []
    for tag, body in segments:
        if merged and merged[-1][0] == tag:
            merged[-1] = (tag, merged[-1][1] + "\n" + body)
        else:
            merged.append((tag, body))
    return merged


def normalize_scene(text):
    """Canonical tagged text: one '[Tag]: body' block per speaker change."""
    return "\n\n".join(f"[{tag}]: {body}" for tag, body in parse_segments(text))


PLAYER_TAGS = {"you", "me", "i", "du", "ich", "sie selbst", "player", "the player", "player character", "pc", "spieler", "spielerin", "der spieler", "die spielerin", "spielfigur", "protagonist"}
TELLS = (r"(?:say|ask|reply|repl|answer|mutter|whisper|shout|yell|call|growl|snap|murmur|add|hiss|tell|respond|retort|demand|declare|announce|warn|explain|grunt|sneer|laugh|joke|beg|offer|insist|bark|quip|"
         r"sag|frag|antwort|murmel|flüster|ruf|schrei|brüll|knurr|zisch|erwider|entgegn|meint|meinst|füg|warn|erklär|scherz|fauch|brumm|bitte|forder|lach|spott|verkünd)\w*")
SPOKEN = r"""(?:"[^"\n]+"|„[^“”"\n]+[“”"]|“[^”\n]+”|«[^»\n]+»|»[^«\n]+«)"""


def _unsaid(body, names):
    """The narration without spoken words of the player: '"Back off," you growl.' or 'You say: "Back off."'. What somebody else says
    stays, in the same sentence too: '"Back off," you growl, and the guard sneers: "Make me."'. In doubt nothing goes."""
    called = "(?:" + ("|".join(re.escape(n) for n in sorted(names, key=len, reverse=True) if len(n) > 1) or "(?!)") + r")(?!['’\w])"  # not "Nova's brother"
    short = r"(?:(?!\b(?:and|und|while|während|as|als|but|aber)\b)[^.!?\n,;:\"„“”«»])*"  # still about the same one
    voice = r"(?:your|deine)\s+(?:voice|stimme)\b"
    # a small "you" goes on with the sentence of the quote, a large one begins a new one: '"Watch out!" You call the elevator.'
    after = re.compile(rf"{SPOKEN}\s*,?\s*(?:(?:(?-i:you|du)\b|{called})\s+(?:\w+ly\s+)?{TELLS}|{TELLS}\s+(?:du\b|{called})|{voice})", re.I)
    before = re.compile(rf"(?:(?<=[.!?…\"”“»«])|(?<=\n)|^)[ \t]*(?:(?:(?:you|du)\b|{called})\s+(?:\w+ly\s+)?{TELLS}|{voice}){short}[:,]\s*{SPOKEN}[ \t]*", re.I)
    more = re.compile(rf"{short}[,:]\s*{SPOKEN}", re.I)  # '…," you say, "and don't come back."'
    rest = re.compile(r"[^.!?\n\"„“”«»]*(?:[.!?…]+|(?=\n)|$)[ \t]*")  # the sentence ends without another quote
    out, at = [], 0
    for m in after.finditer(body):
        if m.start() < at:
            continue
        out.append(body[at:m.start()])
        at = m.end()
        again = more.match(body, at)
        at = again.end() if again else at
        ended = again and re.search(r"[.!?…]\W$", again[0])  # the sentence was over with the second quote
        whole = re.compile(r"[ \t]*").match(body, at) if ended else rest.match(body, at)
        if whole:
            at = whole.end()
        else:  # somebody else speaks in this sentence
            at = re.compile(rf"{short}[,;]?\s*(?:(?:and|und|while|während|as|als|but|aber)\b)?\s*", re.I).match(body, at).end()
            body = body[:at] + body[at:at + 1].upper() + body[at + 1:]
    return re.sub(r"[ \t]{2,}", " ", before.sub(" ", "".join(out) + body[at:])).strip()


def _words(x):
    return re.sub(r"[\W_]+", " ", str(x)).strip().lower()


def without(text, player, *others):
    """The scene without lines the game master has put into the player's mouth. What they really say is shown as their own words.
    others = who plays along: nobody speaks for them either."""
    for x in others:
        text = without(text, x)
    names = {re.sub(r"[\W_]+", " ", str(x)).strip().lower() for f in ("name", "handle") if str((player or {}).get(f) or "").strip() for x in (player[f], str(player[f]).split()[0])}
    full = {w for f in ("name", "handle") for w in _words((player or {}).get(f) or "").split()}  # 'Vic "Ghost" Mora', 'Ghost (you)'
    first = {n.split()[0] for n in names if n} | {n for n in names if n}

    def mine(tag):
        """A last name alone may be somebody of the family: only with the first name or the nickname it is the player."""
        said = _words(tag)
        return said in names | PLAYER_TAGS or bool(first & set(said.split())) and set(said.split()) <= full | {"you", "du", "player"}

    parts = parse_segments(text)
    told = [(tag, _unsaid(body, names) if tag == "Narrator" else body) for tag, body in parts if not mine(tag.split("|")[0])]
    left = [(tag, body) for tag, body in told if body]
    if left == parts:
        return text
    return "\n\n".join(f"[{tag}]: {body}" for tag, body in left) if left else text


QUOTE = re.compile(r"""["„“»«]([^"„“”»«]+)["“”«»]""")
SAYING = re.compile(r"(?::|\b(?:sag|frag|ruf|rief|schrei|brüll|flüster|antwort|mein|erwider|zisch|murmel|say|ask|shout|yell|whisper|answer|reply|tell|mutter)\w*)\W*(?:\w+\W+){0,3}$", re.I)
ABOUT = re.compile(r"\W*(?:ich|i|i'm|i'll)\b.*\b(?:ihm|ihn|ihr|ihre[mnrs]?|sie|ihnen|him|her|his|them|their)\b", re.I | re.S)
TO_YOU = re.compile(r"\b(?:du|dich|dir|dein\w*|euch|euer|eure\w*|you|your|yours)\b", re.I)


def own_words(scene):
    """What the player says out loud in this turn -> "" if nothing: never what they do. In doubt they stay silent. Quotes are speech if
    they are whole words to somebody and no name ("I enter the bar "Datenfluss""). Without quotes only what is said to somebody who was
    picked, and not if it tells of them ("I give him the money")."""
    said = scene.get("said")
    said = said if isinstance(said, dict) else {}
    words = re.sub(r"\*[^*]+\*", " ", str(said.get("words") or "")).strip()
    text = words or ("" if said.get("words") else str(scene.get("after") or ""))
    quotes = [m for m in QUOTE.finditer(text) if re.search(r"[^\W_]", m[1])]
    if quotes:
        return " ".join(m[1].strip() for m in quotes if re.search(r"[.!?…]\s*$", m[1]) or len(m[1].split()) > 3 or SAYING.search(text[:m.start()]))
    to = str(said.get("to") or "")
    about = ABOUT.match(words) or to and re.match(r"\W*(?:ich|i)\b.*\b" + re.escape(to) + r"\b", words, re.I | re.S)
    return "" if about and not TO_YOU.search(words) else words


def speakers(text):
    """Distinct speaker names (without gender/style hints), in order of appearance."""
    seen = []
    for tag, _ in parse_segments(text):
        name = tag.split("|")[0].strip()
        if name not in seen:
            seen.append(name)
    return seen

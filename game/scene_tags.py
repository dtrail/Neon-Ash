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


def own_words(scene):
    """What the player says out loud in this turn: the words to somebody, or what stands in quotes in their action -> "" if nothing."""
    said = scene.get("said")
    words = str(said.get("words") or "") if isinstance(said, dict) else ""
    quotes = [q.strip() for q in re.findall(r"""["„“»«]([^"„“”»«]+)["“”«»]""", words or str(scene.get("after") or "")) if re.search(r"[^\W_]", q)]
    return " ".join(quotes) or words


def speakers(text):
    """Distinct speaker names (without gender/style hints), in order of appearance."""
    seen = []
    for tag, _ in parse_segments(text):
        name = tag.split("|")[0].strip()
        if name not in seen:
            seen.append(name)
    return seen

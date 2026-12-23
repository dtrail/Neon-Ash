"""Where everything lives, and reading and writing it safely.

The code is in this folder, everything of the player in SAVE_DIR: an update of the game never touches a save, and the API keys in
settings.json never get near the code. Another place: environment variable NEON_ASH_SAVE.
"""
import contextlib
import contextvars
import json
import os
import re

RPG_ROOT = os.path.dirname(os.path.abspath(__file__))
SAVE_DIR = os.environ.get("NEON_ASH_SAVE") or os.path.join(os.path.expanduser("~"), "neon-ash-save")

STATE_PATH = os.path.join(SAVE_DIR, "state.json")
LOG_PATH = os.path.join(SAVE_DIR, "log.md")
SETTINGS_PATH = os.path.join(SAVE_DIR, "settings.json")
LATEST_SCENE_PATH = os.path.join(SAVE_DIR, "latest_scene.json")
HISTORY_PATH = os.path.join(SAVE_DIR, "history.jsonl")  # every scene, one per line: the chat
OPEN_TURN_PATH = os.path.join(SAVE_DIR, "open_turn.json")  # the player acted, the new scene is still missing
ROUND_PATH = os.path.join(SAVE_DIR, "round.json")  # playing together: what could be chosen when this round began
ASSISTANT_PATH = os.path.join(SAVE_DIR, "assistant.json")  # questions outside of the story, and the answers
CHARACTERS_PATH = os.path.join(SAVE_DIR, "characters.json")
VOICED_DIR = os.path.join(SAVE_DIR, "voiced")  # the recordings of the last scenes: listening again costs nothing
VOICE_CATALOG_PATH = os.path.join(SAVE_DIR, "voice_catalog.json")


# Playing together: the save has one "player", the host's, and the characters of the guests under "party". Whoever sits at a seat
# loads the save with their own character in the player's place, and saving puts everything back where it belongs. So the rest
# of the game knows only "the player". The seat comes from the server, or for the scripts from the environment.
HOST = ""
PERSONAL = ("player", "character_created", "since", "payments", "at")  # belongs to one character, everything else to all of them
# The players can be at different places. What belongs to a place stands at the top of the save for the host and everybody with them; whoever is
# elsewhere has "at" = the id of their spot, and state["spots"][id] holds the same things of that place. Loading the save as somebody there puts them
# on top, so again the rest of the game knows only "the place".
LOCAL = ("location", "present", "fight", "offers", "slip")
_seat = contextvars.ContextVar("seat", default=os.environ.get("NEON_ASH_SEAT") or HOST)


def seat():
    return _seat.get()


@contextlib.contextmanager
def sitting(who):
    before = _seat.set(who)
    try:
        yield
    finally:
        _seat.reset(before)


def _party(state):
    return {k: v for k, v in state["party"].items() if isinstance(v, dict)} if isinstance(state.get("party"), dict) else {}


def _spots(state):
    return {k: v for k, v in state["spots"].items() if isinstance(v, dict)} if isinstance(state.get("spots"), dict) else {}


def spot_of(state, who):
    """The id of the place where a seat is: "" = with the host."""
    full = unseated(state or {})
    at = (_party(full).get(who) or {}).get("at") if who != HOST else None
    return at if at in _spots(full) else HOST


def seated(state, who):
    """The save as `who` sees it."""
    if who == HOST or not isinstance(state, dict) or state.get("seat"):
        return state
    party, host = _party(state), {k: state[k] for k in PERSONAL if k in state}
    mine = party.pop(who, None) or {"character_created": False}
    view = {k: v for k, v in state.items() if k not in PERSONAL} | mine | {"party": party | {HOST: host}, "seat": who}
    spots = _spots(view)
    if view.get("at") not in spots:
        view.pop("at", None)
        return view
    there = spots.pop(view["at"])
    return {k: v for k, v in view.items() if k not in LOCAL} | {k: there[k] for k in LOCAL if k in there} | {"spots": spots | {HOST: {k: view[k] for k in LOCAL if k in view}}}


def unseated(state):
    """And as it is stored."""
    if not isinstance(state, dict) or not state.get("seat"):
        return state
    spots = _spots(state)
    if state.get("at") and HOST in spots:
        top = spots.pop(HOST)
        spots[state["at"]] = {k: state[k] for k in LOCAL if k in state}
        state = {k: v for k, v in state.items() if k not in LOCAL} | top | {"spots": spots}
    party, mine = _party(state), {k: state[k] for k in PERSONAL if k in state}
    host = party.pop(HOST, {})
    if mine.get("character_created"):
        party[state["seat"]] = mine
    return {k: v for k, v in state.items() if k not in (*PERSONAL, "seat")} | host | {"party": party}


def player_at(state, who):
    """The character of a seat | None."""
    one = seated(unseated(state), who) if who != HOST else unseated(state)
    return one.get("player") if isinstance(one, dict) and one.get("character_created") and isinstance(one.get("player"), dict) else None


def others(state):
    """The characters that play along with this one: [(seat, player)]."""
    here = (state or {}).get("seat") or HOST
    return [(s, p) for s in (HOST, *sorted(x for x in _party(unseated(state or {})) if x != HOST)) if s != here for p in [player_at(state, s)] if p]


def beside(state):
    """Those of the others who are at the same place."""
    here = spot_of(state, (state or {}).get("seat") or HOST)
    return [(s, p) for s, p in others(state) if spot_of(state, s) == here]


def table(state):
    """Those who take part in the running round and are at the same place: the ones this player can help, or fight with."""
    near = {s for s, _ in beside(state)}
    return [(s, p) for s, p in playing(state) if s in near]


def playing(state):
    """Those of them who take part in the running round (rounds.py keeps the list), wherever they are. Alone, or while nobody else is there: []."""
    there = (state or {}).get("table")
    return [(s, p) for s, p in others(state) if s in there] if isinstance(there, list) else []


def _lenient(raw):
    """Repair what models typically break in hand-written JSON: '+1' numbers and trailing commas."""
    raw = re.sub(r'(:\s*|\[\s*|,\s*)\+(\d)', r'\1\2', raw)
    return re.sub(r',(\s*[}\]])', r'\1', raw)


def parse_json(raw, default=None):
    for candidate in (raw, _lenient(raw)):
        try:
            return json.loads(candidate)
        except ValueError:
            continue
    return default


def load_json(path, default=None):
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = parse_json(f.read(), default)
        return seated(data, seat()) if path == STATE_PATH else data
    except (OSError, UnicodeDecodeError):  # a model saved it in another encoding / cut a character in half
        return default


def load_dict(path):
    """For the small files of a turn: the JSON object in it, {} if the file is missing, broken or holds something else."""
    data = load_json(path)
    return data if isinstance(data, dict) else {}


def number(v):
    """First number in a text -> float | None. '1.200 Cr' / '1,200' -> 1200, '5,5' / '5.5' -> 5.5, '−50' -> -50."""
    m = re.search(r"[-+]?\s*\d+(?:[.,]\d+)*", str(v if v is not None else "").replace("\u2212", "-"))
    if not m:
        return None
    txt = re.sub(r"\s", "", m.group(0))
    # groups of exactly three digits are thousands (1.200 / 1,200,000), anything else is a decimal part
    txt = re.sub(r"^([-+]?[1-9]\d{0,2})((?:[.,]\d{3})+)(?!\d)",
                 lambda g: g.group(1) + re.sub(r"[.,]", "", g.group(2)), txt)
    parts = re.split(r"[.,]", txt)
    return float(".".join(parts[:2]))


def has_character(state):
    """Is a game running in this save? Saves from before the flag existed count as running."""
    if not isinstance(state, dict):
        return False
    flag = state.get("character_created")
    if flag is None:
        return bool(state.get("player")) or "hp" in state or "name" in state
    return bool(flag)


def save_json(path, data):
    """Atomic write: a crash mid-write can never leave a half-written save."""
    import tempfile
    data = unseated(data)  # also the backups: every file of the save looks the same, whoever wrote it
    fd, tmp = tempfile.mkstemp(prefix=os.path.basename(path) + ".", suffix=".tmp",
                               dir=os.path.dirname(path) or ".")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        os.replace(tmp, path)  # unique temp name: parallel writers never clobber each other
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise

"""Where everything lives, and reading and writing it safely.

The code is in this folder, everything of the player in SAVE_DIR: an update of the game never touches a save, and the API keys in
settings.json never get near the code. Another place: environment variable NEON_ASH_SAVE.
"""
import json
import os
import re
import shutil

RPG_ROOT = os.path.dirname(os.path.abspath(__file__))
SAVE_DIR = os.environ.get("NEON_ASH_SAVE") or os.path.join(os.path.expanduser("~"), "neon-ash-save")

STATE_PATH = os.path.join(SAVE_DIR, "state.json")
LOG_PATH = os.path.join(SAVE_DIR, "log.md")
SETTINGS_PATH = os.path.join(SAVE_DIR, "settings.json")
LATEST_SCENE_PATH = os.path.join(SAVE_DIR, "latest_scene.json")
HISTORY_PATH = os.path.join(SAVE_DIR, "history.jsonl")  # every scene, one per line: the chat
OPEN_TURN_PATH = os.path.join(SAVE_DIR, "open_turn.json")  # the player acted, the new scene is still missing
CHARACTERS_PATH = os.path.join(SAVE_DIR, "characters.json")
VOICE_CATALOG_PATH = os.path.join(SAVE_DIR, "voice_catalog.json")


def _pick(*paths):
    return next((p for p in paths if os.path.exists(p)), None)


def ensure_save_dir(template="neon_ash", lang="en", overwrite=False):
    """Create the save dir and copy the world template in the game language.

    templates/neon_ash/state.<lang>.json + log.<lang>.md.
    Languages without their own template get the English one. Existing files are kept
    unless overwrite=True (used when the language is chosen before character creation).
    """
    os.makedirs(SAVE_DIR, mode=0o700, exist_ok=True)  # holds the API keys: not for other users of this computer
    tdir = os.path.join(RPG_ROOT, "templates", template)
    if not os.path.isdir(tdir):
        tdir = os.path.join(RPG_ROOT, "templates", "neon_ash")
    sources = {name: _pick(os.path.join(tdir, f"{stem}.{lang or 'en'}.{ext}"), os.path.join(tdir, f"{stem}.en.{ext}"))
               for name, stem, ext in (("state.json", "state", "json"), ("log.md", "log", "md"))}
    for name, src in sources.items():
        dst = os.path.join(SAVE_DIR, name)
        if src and (overwrite or not os.path.exists(dst)):
            shutil.copyfile(src, dst)


def _lenient(raw):
    """Repair what models typically break in hand-written JSON: '+1' numbers and trailing commas."""
    raw = re.sub(r'(:\s*|\[\s*|,\s*)\+(\d)', r'\1\2', raw)
    return re.sub(r',(\s*[}\]])', r'\1', raw)


def load_json(path, default=None):
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = f.read()
    except (OSError, UnicodeDecodeError):  # a model saved it in another encoding / cut a character in half
        return default
    for candidate in (raw, _lenient(raw)):
        try:
            return json.loads(candidate)
        except ValueError:
            continue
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

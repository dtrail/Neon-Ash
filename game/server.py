"""The server behind the page: the game (gm.py, hud.py), the voices, the pictures and the settings. Started by start.py."""
import contextlib
import json
import os
import subprocess
import urllib.request
import random
import shutil
import time
from urllib.parse import quote
import urllib.error
import base64
import struct
import re
import hashlib

import sys
import threading
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import decide  # noqa: E402
import gm  # noqa: E402
import hud  # noqa: E402
import mapview  # noqa: E402
import i18n  # noqa: E402
import party  # noqa: E402
import music  # noqa: E402
import providers  # noqa: E402
import rounds  # noqa: E402
import tabletalk  # noqa: E402
import rpgpaths  # noqa: E402
import savecheck  # noqa: E402
import speech  # noqa: E402
import world  # noqa: E402
import scene_tags  # noqa: E402
from web import App, HTTPException, Response  # noqa: E402

app = App(hosts={"127.0.0.1", "localhost", "::1"})

STATE_PATH = rpgpaths.STATE_PATH
SETTINGS_PATH = rpgpaths.SETTINGS_PATH
LATEST_SCENE_PATH = rpgpaths.LATEST_SCENE_PATH
CHARACTERS_PATH = rpgpaths.CHARACTERS_PATH
VOICE_CATALOG_PATH = rpgpaths.VOICE_CATALOG_PATH

# Cheapest adequate model first. The page replaces these lists with the
# models the provider actually offers for the stored key (/api/models).
GEMINI_TTS_MODELS = ["gemini-2.5-flash-preview-tts", "gemini-2.5-pro-preview-tts"]
ELEVEN_MODELS = ["eleven_flash_v2_5", "eleven_turbo_v2_5", "eleven_multilingual_v2", "eleven_v3"]

DEFAULT_SETTINGS = {
    "audio_enabled": False,
    "tts_engine": "gemini",  # 'gemini', 'elevenlabs', 'edge', 'azure', 'local', 'server', 'off'
    "azure_api_key": "",
    "azure_region": "westeurope",
    "speech_url": "",  # a speech server of one's own, see speech.py
    "speech_key": "",
    "speech_model": speech.MODEL,
    "speech_voices": {},  # voice -> female, male, unknown, off
    "images_enabled": False,
    "image_engine": "pollinations",  # 'pollinations', 'cloudflare', 'gemini', 'off'
    "image_style": providers.DEFAULT_IMAGE_STYLE,
    "cloudflare_account_id": "",
    "cloudflare_api_token": "",
    "pollinations_token": "",
    "gemini_image_model": providers.GEMINI_IMAGE_MODELS[0],
    "gemini_api_key": "",
    "elevenlabs_api_key": "",
    "voices": {
        "gm": "Kore",
        "dex": "Charon",
        "shiro": "Zephyr",
        "godis": "Puck"
    },
    "elevenlabs_voices": {
        "gm": "21m00Tcm4TlvDq8ikWAM",   # Rachel (f)
        "dex": "yoZ06aMxZJJ28mfd3POQ",    # Sam
        "shiro": "VR6AewLTigWG4xSOukaG", # Arnold
        "godis": "pNInz6obpgDQGcFmaJgB"  # Adam (m)
    },
    "visual_novel_mode": True,
    "auto_narrate": True,
    "voice_narrator": False,  # True: the whole scene is voiced; False: only what people say (spares the free quotas)
    "voice_narrator_engine": "",  # the narrator speaks with another engine than the people, "" = the same
    "difficulty": 3,  # a bonus on every roll, 1 very easy - 5 very hard (engine.ease)
    "pace": 3,  # how often trouble comes, 1 calm - 5 hot (gm.PACE)
    "voice_lines": False,  # offline voices: each line on its own, the first plays while the next ones are made (weaker devices)
    "local_voice_family": "piper",  # offline voices: piper (fast) | kokoro, kokoro_hd (English, nicer, need a strong device)
    "gemini_model": GEMINI_TTS_MODELS[0],
    "eleven_model": "eleven_multilingual_v2",
}


# ---------------------------------------------------------------------------
# Character Voice Registry
# ---------------------------------------------------------------------------
# Every speaker (incl. the narrator) has a FIXED gender. The gender is part
# of the character identity - changing it later would silently swap voices,
# so it is set once and only editable in the page character editor.
# genders: "male" | "female" | "neutral"  (German aliases m/w/d, männlich...)
#
# Unknown speakers are auto-registered from their scene tag
# ([Name|w|style...]: ...) or, if no gender is given, with gender "unknown"
# picked from the neutral/matched pool only after the GM fixes it.
# Voice assignment is DETERMINISTIC (hash of the normalized speaker key):
# the same character always gets the same base voice + same small style
# offsets - never re-rolled per scene.

GENDER_ALIASES = {
    "m": "male", "male": "male", "männlich": "male", "maennlich": "male", "mann": "male",
    "w": "female", "f": "female", "female": "female", "weiblich": "female", "frau": "female",
    "d": "neutral", "neutral": "neutral", "divers": "neutral", "nb": "neutral", "nonbinary": "neutral",
    "gm": "neutral", "erzähler": "neutral", "erzaehler": "neutral", "narrator": "neutral",
}

SPEAKER_ALIASES = {
    "erzähler": "gm", "erzaehler": "gm", "narrator": "gm", "gm": "gm",
    "godis": "godis", "runner": "godis", "spieler": "godis", "player_name": "godis", "player": "godis",
    "dex": "dex", "shiro": "shiro",
}

# Gemini prebuilt voices with known genders (fallback catalog; the GGUF of
# voice names is stable). Pitch is NOT a parameter on Gemini, so pitch/stylistic
# variation goes through a spoken style direction instead (see call_gemini_tts).
GEMINI_VOICE_GENDERS = {
    # male
    "Puck": "male", "Charon": "male", "Fenrir": "male", "Orus": "male",
    "Enceladus": "male", "Iapetus": "male", "Umbriel": "male", "Algieba": "male",
    "Algenib": "male", "Rasalgethi": "male", "Alnilam": "male", "Schedar": "male",
    "Sadachbia": "male", "Achird": "male", "Zubenelgenubi": "male", "Sadaltager": "male",
    # female
    "Kore": "female", "Leda": "female", "Aoede": "female", "Callirrhoe": "female",
    "Autonoe": "female", "Despina": "female", "Erinome": "female", "Laomedeia": "female",
    "Achernar": "female", "Pulcherrima": "female", "Vindemiatrix": "female",
    "Gacrux": "female", "Sulafat": "female", "Zephyr": "female",
}

# Bundled ElevenLabs fallback pool (real IDs from the voices API, gendered).
# Used only when the live catalog is unavailable / empty.
ELEVENLABS_FALLBACK_VOICES = [
    {
        "voice_id": "CwhRBWXzGAHq8TQ4Fs17",
        "name": "Roger - Laid-Back, Casual, Resonant",
        "gender": "male",
        "age": "middle_aged",
        "accent": "american"
    },
    {
        "voice_id": "EXAVITQu4vr4xnSDxMaL",
        "name": "Sarah - Mature, Reassuring, Confident",
        "gender": "female",
        "age": "young",
        "accent": "american"
    },
    {
        "voice_id": "FGY2WhTYpPnrIDTdsKH5",
        "name": "Laura - Enthusiast, Quirky Attitude",
        "gender": "female",
        "age": "young",
        "accent": "american"
    },
    {
        "voice_id": "IKne3meq5aSn9XLyUdCD",
        "name": "Charlie - Deep, Confident, Energetic",
        "gender": "male",
        "age": "young",
        "accent": "australian"
    },
    {
        "voice_id": "JBFqnCBsd6RMkjVDRZzb",
        "name": "George - Warm, Captivating Storyteller",
        "gender": "male",
        "age": "middle_aged",
        "accent": "british"
    },
    {
        "voice_id": "N2lVS1w4EtoT3dr4eOWO",
        "name": "Callum - Husky Trickster",
        "gender": "male",
        "age": "middle_aged",
        "accent": "american"
    },
    {
        "voice_id": "SAz9YHcvj6GT2YYXdXww",
        "name": "River - Relaxed, Neutral, Informative",
        "gender": "neutral",
        "age": "middle_aged",
        "accent": "american"
    },
    {
        "voice_id": "SOYHLrjzK2X1ezoPC6cr",
        "name": "Harry - Fierce Warrior",
        "gender": "male",
        "age": "young",
        "accent": "american"
    },
    {
        "voice_id": "TX3LPaxmHKxFdv7VOQHJ",
        "name": "Liam - Energetic, Social Media Creator",
        "gender": "male",
        "age": "young",
        "accent": "american"
    },
    {
        "voice_id": "Xb7hH8MSUJpSbSDYk0k2",
        "name": "Alice - Clear, Engaging Educator",
        "gender": "female",
        "age": "middle_aged",
        "accent": "british"
    },
    {
        "voice_id": "XrExE9yKIg1WjnnlVkGX",
        "name": "Matilda - Knowledgable, Professional",
        "gender": "female",
        "age": "middle_aged",
        "accent": "american"
    },
    {
        "voice_id": "bIHbv24MWmeRgasZH58o",
        "name": "Will - Relaxed Optimist",
        "gender": "male",
        "age": "young",
        "accent": "american"
    },
    {
        "voice_id": "cgSgspJ2msm6clMCkdW9",
        "name": "Jessica - Playful, Bright, Warm",
        "gender": "female",
        "age": "young",
        "accent": "american"
    },
    {
        "voice_id": "cjVigY5qzO86Huf0OWal",
        "name": "Eric - Smooth, Trustworthy",
        "gender": "male",
        "age": "middle_aged",
        "accent": "american"
    },
    {
        "voice_id": "hpp4J3VqNfWAUOO0d1Us",
        "name": "Bella - Professional, Bright, Warm",
        "gender": "female",
        "age": "middle_aged",
        "accent": "american"
    },
    {
        "voice_id": "iP95p4xoKVk53GoZ742B",
        "name": "Chris - Charming, Down-to-Earth",
        "gender": "male",
        "age": "middle_aged",
        "accent": "american"
    },
    {
        "voice_id": "nPczCjzI2devNBz1zQrb",
        "name": "Brian - Deep, Resonant and Comforting",
        "gender": "male",
        "age": "middle_aged",
        "accent": "american"
    },
    {
        "voice_id": "onwK4e9ZLuTAKqWW03F9",
        "name": "Daniel - Steady Broadcaster",
        "gender": "male",
        "age": "middle_aged",
        "accent": "british"
    },
    {
        "voice_id": "pFZP5JQG7iQjIQuC4Bku",
        "name": "Lily - Velvety Actress",
        "gender": "female",
        "age": "middle_aged",
        "accent": "british"
    },
    {
        "voice_id": "pNInz6obpgDQGcFmaJgB",
        "name": "Adam - Dominant, Firm",
        "gender": "male",
        "age": "middle_aged",
        "accent": "american"
    },
    {
        "voice_id": "pqHfZKP75CvOlQylNhV4",
        "name": "Bill - Wise, Mature, Balanced",
        "gender": "male",
        "age": "old",
        "accent": "american"
    },
    {
        "voice_id": "wGcFBfKz5yUQqhqr0mVy",
        "name": "Maria Moody | Grandmotherly Storykeeper",
        "gender": "female",
        "age": "old",
        "accent": "american"
    },
    {
        "voice_id": "cPoqAvGWCPfCfyPMwe4z",
        "name": "Kallixis - Demon, Devil, Monster, Deep ",
        "gender": "male",
        "age": "old",
        "accent": "american"
    },
    {
        "voice_id": "oR4uRy4fHDUGGISL0Rev",
        "name": "Myrddin - Magical Narrator & Wise Mentor",
        "gender": "male",
        "age": "old",
        "accent": "german"
    }
]

# Older default voices that are no longer in the pool above. Saved settings still contain them,
# so their gender must be known or the gender guard in assign_voice() lets them through.
ELEVENLABS_LEGACY_GENDERS = {
    "21m00Tcm4TlvDq8ikWAM": "female",  # Rachel
    "AZnzlk1XvdvUeBnXmlld": "female",  # Domi
    "yoZ06aMxZJJ28mfd3POQ": "male",    # Sam
    "VR6AewLTigWG4xSOukaG": "male",    # Arnold
}

# Seed characters: name -> fixed gender + optional fixed voices.
# godis = player character, male (state.json: "gender": "männlich").
# shiro = male per story log ("fängt ihn ab", "für nervös").
SEED_CHARACTERS = {
    "gm":    {"name": "Narrator", "gender": "female", "style": "calm, atmospheric, clear"},
    "dex":   {"name": "Dex", "gender": "male", "style": "dry, suspicious, curt"},
    "shiro": {"name": "Shiro", "gender": "male", "style": "nervous, fast, unsure"},
    "godis": {"name": "Godis", "gender": "male", "style": "direct, terse, confident"},
}


def normalize_gender(value, default="unknown"):
    if value is None:
        return default
    v = str(value).strip().lower()
    return GENDER_ALIASES.get(v, default)


def speaker_key_from_name(raw):
    """'[Dex|w|ruhig]: ...' -> ('dex', 'female', 'ruhig'). Plain names still work."""
    parts = [p.strip() for p in str(raw).replace('[', '').replace(']', '').split('|')]
    name = parts[0] if parts else ''
    gender = normalize_gender(parts[1]) if len(parts) > 1 else "unknown"
    style = parts[2] if len(parts) > 2 else None
    _nm = name.lower().replace('ä','ae').replace('ö','oe').replace('ü','ue').replace('ß','ss')
    # letters of every script count, or all Cyrillic/Chinese names would share one voice
    key = SPEAKER_ALIASES.get(name.lower(), re.sub(r'[\W_]+', '_', _nm).strip('_') or "gm")
    # Names with spaces/umlauts: keep a readable key but stable.
    if key == "gm" and name.lower() not in SPEAKER_ALIASES:
        _nm2 = normalize_speaker_name(name).lower().replace('ä','ae').replace('ö','oe').replace('ü','ue').replace('ß','ss')
        key = re.sub(r'[\W_]+', '_', _nm2).strip('_') or "gm"
    return key, gender, style


def normalize_speaker_name(name):
    return str(name).strip()


def player_gender(key):
    """Gender chosen in the character form if `key` is the player (name, handle or the 'runner' alias), else None."""
    try:
        st = rpgpaths.load_json(STATE_PATH)
        p = st.get("player") if isinstance(st, dict) and st.get("character_created") else None
        if not isinstance(p, dict):
            return None
        names = {speaker_key_from_name(x)[0] for f in ("name", "handle") if str(p.get(f) or "").strip()
                 for x in (p[f], str(p[f]).split()[0])}  # the GM often tags "Johnny Silver" as [Johnny]
        g = normalize_gender(p.get("gender"), "unknown")
        return g if g != "unknown" and key in names | {"godis"} else None
    except Exception:  # never let an odd save break the voices
        return None


def load_characters():
    """Voice registry; the player's gender always follows the character form."""
    chars = _load_characters()
    changed = False
    for key, rec in chars.items():
        g = player_gender(key) if isinstance(rec, dict) else None
        if g and rec.get("gender") != g:
            rec["gender"] = g
            changed = True
    if changed:
        save_characters(chars)
    return chars


def _load_characters():
    if os.path.exists(CHARACTERS_PATH):
        data = rpgpaths.load_json(CHARACTERS_PATH)
        if not isinstance(data, dict):  # damaged by a hand edit: keep a copy, the voices of all NPCs are in there
            shutil.copyfile(CHARACTERS_PATH, f"{CHARACTERS_PATH}.broken-{time.strftime('%Y%m%d-%H%M%S')}")
        try:
            if isinstance(data, dict) and data:
                # Backfill seeds/defaults created by earlier versions.
                try:
                    sett = load_json(SETTINGS_PATH)
                except Exception:
                    sett = {}
                catalog = load_voice_catalog()
                changed = False
                for k in SEED_CHARACTERS:
                    if k not in data:
                        data[k] = dict(SEED_CHARACTERS[k]); changed = True
                for k, rec in data.items():
                    if not isinstance(rec, dict):
                        continue
                    for field, val in character_defaults(k, rec.get("gender", "unknown"), data).items():
                        if rec.get(field) is None:
                            rec[field] = val; changed = True
                    if not rec.get("gemini_voice"):
                        rec["gemini_voice"] = assign_voice(k, rec.get("gender", "unknown"), "gemini", sett, data, catalog); changed = True
                    if not rec.get("elevenlabs_voice"):
                        rec["elevenlabs_voice"] = assign_voice(k, rec.get("gender", "unknown"), "elevenlabs", sett, data, catalog); changed = True
                    if k == "gm" and rec.get("name") == "Erzähler":
                        rec["name"] = "Narrator"; changed = True
                if changed:
                    save_json(CHARACTERS_PATH, data)
                return data
        except Exception as e:  # e.g. odd settings: the registry itself is fine, never replace it
            print(f"characters.json: defaults not filled in ({type(e).__name__}: {e})")
            return data
    chars = {k: dict(v) for k, v in SEED_CHARACTERS.items()}
    try:
        sett = load_json(SETTINGS_PATH)
    except Exception:
        sett = {}
    catalog = load_voice_catalog()
    for k, rec in chars.items():
        rec.update(character_defaults(k, rec.get("gender", "unknown"), chars))
        rec.setdefault("gemini_voice", assign_voice(k, rec.get("gender", "unknown"), "gemini", sett, chars, catalog))
        rec.setdefault("elevenlabs_voice", assign_voice(k, rec.get("gender", "unknown"), "elevenlabs", sett, chars, catalog))
    save_json(CHARACTERS_PATH, chars)
    return chars


def save_characters(chars):
    save_json(CHARACTERS_PATH, chars)


def _det_index(key, n):
    if n <= 0:
        return 0
    h = hashlib.sha256(key.encode('utf-8')).hexdigest()
    return int(h[:8], 16) % n


def _det_float(key, salt, lo, hi):
    h = hashlib.sha256(f"{key}:{salt}".encode('utf-8')).hexdigest()
    frac = int(h[:8], 16) / 0xFFFFFFFF
    return round(lo + frac * (hi - lo), 3)


def character_defaults(key, gender, chars):
    """Deterministic per-character offsets: same character, same offsets, every scene."""
    gender = normalize_gender(gender, "unknown")
    return {
        "pitch_factor": _det_float(key, "pitch", 0.94, 1.06),
        "speed": _det_float(key, "speed", 0.95, 1.05),
        "stability": _det_float(key, "stability", 0.45, 0.65),
        "similarity_boost": 0.75,
        "style_exaggeration": _det_float(key, "stylex", 0.0, 0.15),
    }


def game_lang():
    try:
        return i18n.current() or "en"
    except Exception:  # never let the language break the voices
        return "de"


def assign_voice(key, gender, engine, sett, chars, catalog=None, lang=None):
    """Pick a gender-matching base voice deterministically.

    Priority: explicit per-character override in settings/characters >
    gender-matched pool (Gemini known list / ElevenLabs live catalog) >
    any-gender pool > narrator default. Explicit settings always win, so
    existing manual mappings keep working.
    """
    gender = normalize_gender(gender, "unknown")
    char = chars.get(key, {}) if isinstance(chars, dict) else {}

    if engine in ("edge", "azure", "local"):
        lang = lang or game_lang()
        if engine == "local":
            installed = (catalog or {}).get("local") or providers.local_voices()
            table = {k: v.get("gender", "unknown") for k, v in installed.items() if v.get("lang", "de") == lang}
            wish = sett.get("local_voice_family") or "piper"
            for family in {"kokoro": ("kokoro", "kokoro_hd"), "kokoro_hd": ("kokoro_hd", "kokoro")}.get(wish, ("piper",)):  # not installed: the other Kokoro
                found = {k: g for k, g in table.items() if (installed[k].get("family") or "piper") == family}
                if found:
                    table = found
                    break  # none at all, as in German: whoever is there speaks
        else:
            table = providers.neural_voices(engine, lang)
        field = "local_voice" if engine == "local" else "neural_voice"
        explicit = char.get(field)
        if explicit in table and (gender == "unknown" or table[explicit] == gender):
            return explicit
        pool = sorted(v for v, g in table.items() if g == gender) or sorted(table)
        if not pool:
            return None
        if key == "gm" and engine != "local":
            return providers.narrator_voice(engine, lang, gender) or pool[0]
        return pool[_det_index(key, len(pool))]

    if engine == "gemini":
        explicit = (sett.get("voices") or {}).get(key) or char.get("gemini_voice")
        if explicit:
            # Gender guard: an explicit voice whose known gender contradicts a
            # FIXED character gender is ignored (that's how Dex ended up
            # female). "unknown" characters accept any explicit voice.
            known = GEMINI_VOICE_GENDERS.get(explicit)
            if gender != "unknown" and known is not None and known != gender:
                explicit = None
            else:
                return explicit
        pool = [v for v, g in GEMINI_VOICE_GENDERS.items() if g == gender]
        if not pool and gender == "unknown":
            pool = list(GEMINI_VOICE_GENDERS.keys())
        if pool:
            return pool[_det_index(key, len(pool))]
        return (sett.get("voices") or {}).get("gm", "Kore")

    # elevenlabs
    explicit = (sett.get("elevenlabs_voices") or {}).get(key) or char.get("elevenlabs_voice")
    if explicit:
        known = None
        if catalog and catalog.get("elevenlabs"):
            for v in catalog["elevenlabs"]:
                if v.get("voice_id") == explicit:
                    known = normalize_gender(v.get("gender"), "unknown")
                    break
        if known is None:
            for v in ELEVENLABS_FALLBACK_VOICES:
                if v.get("voice_id") == explicit:
                    known = normalize_gender(v.get("gender"), "unknown")
                    break
        if known in (None, "unknown"):
            known = ELEVENLABS_LEGACY_GENDERS.get(explicit, known)
        if gender != "unknown" and known not in (None, "unknown") and known != gender:
            explicit = None
        else:
            return explicit
    voices = []
    if catalog and catalog.get("elevenlabs"):
        voices = catalog["elevenlabs"]
    if not voices:
        voices = ELEVENLABS_FALLBACK_VOICES
    pool = [v["voice_id"] for v in voices if normalize_gender(v.get("gender"), "unknown") == gender]
    if not pool and gender == "unknown":
        pool = [v["voice_id"] for v in voices]
    if pool:
        return pool[_det_index(key, len(pool))]
    return (sett.get("elevenlabs_voices") or {}).get("gm", "21m00Tcm4TlvDq8ikWAM")


def resolve_character(key, display_name, gender_hint, style_hint, sett, chars, catalog=None):
    """Return the character record, creating it on first sight (auto-register)."""
    if key not in chars:
        gender = player_gender(key) or normalize_gender(gender_hint, "unknown")
        rec = {"name": display_name or key, "gender": gender, "style": style_hint or ""}
        rec.update(character_defaults(key, gender, chars))
        rec["gemini_voice"] = assign_voice(key, gender, "gemini", sett, chars, catalog)
        rec["elevenlabs_voice"] = assign_voice(key, gender, "elevenlabs", sett, chars, catalog)
        chars[key] = rec
        save_characters(chars)
        return rec
    rec = chars[key]
    for field, val in character_defaults(key, rec.get("gender", "unknown"), chars).items():
        if rec.get(field) is None:
            rec[field] = val
    # First explicit gender/style in a tag fixes the record; never silently flip.
    changed = False
    if gender_hint and normalize_gender(gender_hint, "unknown") != "unknown" and rec.get("gender") in (None, "unknown"):
        rec["gender"] = normalize_gender(gender_hint)
        changed = True
    if style_hint and not rec.get("style"):
        rec["style"] = style_hint
        changed = True
    if changed:
        save_characters(chars)
    return rec


def load_voice_catalog():
    if os.path.exists(VOICE_CATALOG_PATH):
        try:
            data = load_json(VOICE_CATALOG_PATH)
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {"elevenlabs": [], "gemini": [{"name": k, "gender": v} for k, v in GEMINI_VOICE_GENDERS.items()], "updated_at": None}


def _elevenlabs_voice_pages(path, api_key):
    """/v2/voices answers in pages (10 by default): follow them all."""
    voices, token = [], None
    for _ in range(20):
        query = "?page_size=100" + (f"&next_page_token={quote(token, safe='')}" if token else "") if path == "/v2/voices" else ""
        req = urllib.request.Request(f"https://api.elevenlabs.io{path}{query}",
                                     headers={"xi-api-key": api_key, "Accept": "application/json"}, method="GET")
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode('utf-8'))
        voices += data.get("voices") or []
        token = data.get("next_page_token") if data.get("has_more") else None
        if not token:
            break
    return voices


def fetch_elevenlabs_voices(api_key):
    """Live voice discovery: GET /v2/voices (fallback /v1/voices). Gender comes from labels."""
    if not api_key:
        raise HTTPException(status_code=400, detail="ElevenLabs API Key not set")
    last_err = None
    for path in ("/v2/voices", "/v1/voices"):
        try:
            out = []
            for v in _elevenlabs_voice_pages(path, api_key):
                labels = v.get("labels") or {}
                out.append({
                    "voice_id": v.get("voice_id"), "name": v.get("name"),
                    "gender": labels.get("gender") or v.get("gender") or "unknown",
                    "age": labels.get("age") or v.get("age") or "",
                    "accent": labels.get("accent") or v.get("accent") or "",
                    "description": v.get("description") or "",
                })
            return [v for v in out if v["voice_id"]]
        except Exception as e:
            last_err = e
    raise HTTPException(status_code=502, detail=f"ElevenLabs voice list failed: {last_err}")


def pitch_shift_pcm16(pcm, factor):
    """Tiny pitch shift for the ElevenLabs fallback path (no native pitch param).

    Resampling by linear interpolation; also shifts tempo slightly, which is
    acceptable for the small +/-6% factors used here. Keeps the SAME base
    voice recognizable as a *different person* sharing that voice.
    """
    if not pcm or abs(factor - 1.0) < 1e-6:
        return pcm
    import array as _array
    a = _array.array('h')
    a.frombytes(pcm[:len(pcm) - (len(pcm) % 2)])
    n = len(a)
    if n == 0:
        return pcm
    out_len = max(1, int(n / factor))
    out = _array.array('h', bytes(2 * out_len))
    for i in range(out_len):
        src = i * factor
        j = int(src)
        if j >= n - 1:
            out[i] = a[-1]
        else:
            frac = src - j
            out[i] = int(a[j] * (1 - frac) + a[j + 1] * frac)
            if out[i] > 32767: out[i] = 32767
            if out[i] < -32768: out[i] = -32768
    return out.tobytes()


world.start_save()


if not os.path.exists(SETTINGS_PATH):
    rpgpaths.save_json(SETTINGS_PATH, DEFAULT_SETTINGS)


def load_json(path):
    data = rpgpaths.load_json(path)
    if data is None:
        raise HTTPException(status_code=500, detail=f"{os.path.basename(path)} is missing or not valid JSON")
    return data

def save_json(path, data):
    rpgpaths.save_json(path, data)


def wav_header(sample_rate=24000, channels=1, sample_width=2, data_size=0):
    byte_rate = sample_rate * channels * sample_width
    block_align = channels * sample_width
    header = b"RIFF"
    header += struct.pack("<I", 36 + data_size)  # chunk size
    header += b"WAVE"
    header += b"fmt "
    header += struct.pack("<I", 16)  # subchunk1 size
    header += struct.pack("<H", 1)   # audio format (PCM)
    header += struct.pack("<H", channels)
    header += struct.pack("<I", sample_rate)
    header += struct.pack("<I", byte_rate)
    header += struct.pack("<H", block_align)
    header += struct.pack("<H", sample_width * 8)
    header += b"data"
    header += struct.pack("<I", data_size)
    return header


def strip_wav_header(data: bytes) -> bytes:
    """Entfernt 44-Byte WAV-Header falls vorhanden, gibt rohe PCM zurück."""
    if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return data[44:]
    return data


def _http_json(req, timeout=60):
    """urlopen that surfaces the provider's error body instead of a bare 'HTTP Error 400'."""
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read(), resp.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:500]
        raise HTTPException(status_code=502, detail=f"HTTP {e.code}: {body}")
    except urllib.error.URLError as e:
        raise HTTPException(status_code=502, detail=f"Network error: {e.reason}")
    except (TimeoutError, OSError) as e:  # read timeout on slow mobile data, connection reset
        raise HTTPException(status_code=504, detail=f"Timeout/network: {e}")


def _json_or_502(raw, label):
    try:
        return json.loads(raw)
    except ValueError:
        raise HTTPException(status_code=502, detail=f"{label}: no valid answer ({raw[:120]!r})")


def gemini_groups(items):
    """Split [(label, voice, style, text)] into runs with at most 2 different speakers:
    Gemini TTS can voice 2 speakers in ONE request (saves daily request quota)."""
    groups, cur, names = [], [], []
    for it in items:
        if it[0] not in names and len(names) == 2:
            groups.append(cur)
            cur, names = [], []
        if it[0] not in names:
            names.append(it[0])
        cur.append(it)
    if cur:
        groups.append(cur)
    return groups


def call_gemini_multi(group, api_key: str, model: str = GEMINI_TTS_MODELS[0]):
    """One request for a run with 1-2 speakers -> (pcm, rate). Styles go into the line text."""
    speakers = []
    for label, voice, _s, _t in group:
        if label not in [x[0] for x in speakers]:
            speakers.append((label, voice))
    if len(speakers) == 1:
        label, voice, style, _ = group[0]
        return call_gemini_tts(" ".join(t for *_x, t in group), voice, api_key, model, style)
    lines = "\n".join(f"{label}: {f'({style}) ' if style else ''}{t}" for label, _v, style, t in group)
    prompt = f"TTS the following conversation between {speakers[0][0]} and {speakers[1][0]}:\n{lines}"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": {"multiSpeakerVoiceConfig": {
            "speakerVoiceConfigs": [{"speaker": label, "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}}
                                    for label, voice in speakers]}}},
    }
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{quote(model, safe='-._')}:generateContent"
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-goog-api-key": api_key}, method="POST")
    return _gemini_audio(_json_or_502(_http_json(req)[0], "Gemini TTS"))


def _gemini_audio(j):
    for pt in (j.get("candidates") or [{}])[0].get("content", {}).get("parts", []):
        inline = pt.get("inlineData") or {}
        mime = inline.get("mimeType", "")
        if inline.get("data") and mime.startswith("audio/"):
            m = re.search(r"rate=(\d+)", mime)
            return strip_wav_header(base64.b64decode(inline["data"])), int(m.group(1)) if m else 24000
    err = (j.get("error") or {}).get("message") or json.dumps(j)[:300]
    raise HTTPException(status_code=502, detail=f"Gemini TTS returned no audio: {err}")


def call_gemini_tts(text: str, voice_name: str, api_key: str, model: str = GEMINI_TTS_MODELS[0], style: str = ""):
    """Gemini TTS -> (raw PCM16 mono bytes, sample_rate).

    Gemini has no pitch/style parameter: delivery is steered by a short
    natural-language direction in front of the text ("Say calmly: ...").
    The API answers with inline audio/L16 PCM (24 kHz by default).
    """
    prompt = f"Say in this tone ({style}): {text}" if style else text
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{quote(model, safe='-._')}:generateContent"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice_name}}},
        },
    }
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-goog-api-key": api_key}, method="POST")
    raw, _ctype = _http_json(req)
    return _gemini_audio(_json_or_502(raw, "Gemini TTS"))


def call_elevenlabs_tts(text: str, voice_id: str, api_key: str, model_id: str = "eleven_multilingual_v2", voice_settings=None) -> bytes:
    url = f"https://api.elevenlabs.io/v1/text-to-speech/{quote(str(voice_id), safe='')}?output_format=mp3_44100_128"
    body = {"text": text, "model_id": model_id}
    if voice_settings:
        body["voice_settings"] = voice_settings
    req = urllib.request.Request(
        url, data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "xi-api-key": api_key, "Accept": "audio/mpeg"},
        method="POST")
    raw, _ctype = _http_json(req)
    return raw


def list_gemini_tts_models(api_key):
    req = urllib.request.Request(
        "https://generativelanguage.googleapis.com/v1beta/models?pageSize=1000",
        headers={"x-goog-api-key": api_key}, method="GET")
    raw, _ = _http_json(req, timeout=20)
    names = [m.get("name", "").split("/")[-1] for m in _json_or_502(raw, "Gemini Modelle").get("models", [])]
    return sorted({n for n in names if "tts" in n.lower()})


def list_elevenlabs_models(api_key):
    req = urllib.request.Request("https://api.elevenlabs.io/v1/models",
                                 headers={"xi-api-key": api_key}, method="GET")
    raw, _ = _http_json(req, timeout=20)
    return [m.get("model_id") for m in _json_or_502(raw, "ElevenLabs Modelle") if m.get("can_do_text_to_speech", True) and m.get("model_id")]


PAGE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "page.html")


@app.get("/")
def get_index():
    return index_page()


def index_page(guest=False):
    """The page in the game language: {{key}} in HTML, T.key in the script (lang/<code>.json, keys w_*)."""
    import html as _html
    lang = i18n.current() or i18n.DEFAULT
    with open(PAGE, encoding="utf-8") as f:
        page = f.read()
    keys = {k for k in i18n._load(i18n.DEFAULT) if k.startswith("w_")}
    texts = {k: i18n.t(k, lang) for k in keys}
    page = re.sub(r"\{\{(w_\w+)\}\}", lambda m: _html.escape(texts.get(m.group(1), m.group(1))), page)
    page = page.replace("{{_lang}}", _html.escape(lang))
    page = page.replace("__GEMINI_FALLBACK__", json.dumps(GEMINI_TTS_MODELS))
    page = page.replace("__ELEVEN_FALLBACK__", json.dumps(ELEVEN_MODELS))
    page = page.replace("__GUEST__", json.dumps(guest))
    page = page.replace("__PROVIDERS__", json.dumps(gm.PROVIDERS)).replace("__DECIDERS__", json.dumps(decide.PROVIDERS))
    page = page.replace("__TEXTS__", json.dumps(texts, ensure_ascii=False).replace("</", "<\\/"))
    return Response(page, "text/html; charset=utf-8")


@app.get("/api/settings")
def api_get_settings():
    sett = dict(DEFAULT_SETTINGS)
    sett.update(rpgpaths.load_json(SETTINGS_PATH, {}) or {})
    if sett["image_style"] in providers.OLD_IMAGE_STYLES:
        sett["image_style"] = providers.DEFAULT_IMAGE_STYLE
    # Keys never leave the server: the form only needs to know which ones are stored.
    sett["stored_keys"] = [k for k in SECRET_KEYS if sett.get(k)]
    for k in SECRET_KEYS:
        sett[k] = ""
    sett.pop("gm_models", None)  # they hold keys too: /api/gm, /api/decide
    sett.pop("decide", None)
    return sett

SECRET_KEYS = ("gemini_api_key", "elevenlabs_api_key", "azure_api_key", "speech_key", "cloudflare_api_token", "pollinations_token")


@app.post("/api/settings")
def api_save_settings(data: dict):
    # Merge over existing settings so partial UI posts never wipe API keys
    # or per-character voice overrides registered in characters.json.
    try:
        current = load_json(SETTINGS_PATH)
    except Exception:
        current = {}
    if not isinstance(current, dict):
        current = {}
    merged = dict(current)
    for k, v in data.items():
        if k in ("voices", "elevenlabs_voices") and isinstance(v, dict) and isinstance(current.get(k), dict):
            m = dict(current[k]); m.update({kk: vv for kk, vv in v.items() if vv})
            merged[k] = m
        elif k in ("characters", "stored_keys", "gm_models", "decide", "speech_voices", "speech_languages"):
            continue  # registry lives in characters.json, the others have their own addresses: /api/gm, /api/speech/…
        else:
            merged[k] = v
    # Never let an empty string from the form erase a stored key on a
    # settings-only save... except explicit engine/model changes still apply.
    for k in SECRET_KEYS:
        if not data.get(k) and current.get(k):
            merged[k] = current[k]
    if "speech_url" in data:
        merged["speech_url"] = speech.clean_url(data["speech_url"])
        if speech.place(merged) != speech.place(current):  # another server: other voices, and it must not get the old key
            merged.update(speech_key=data.get("speech_key") or "", speech_voices={}, speech_languages=[])
    save_json(SETTINGS_PATH, merged)
    return {"success": True}

def _scene_stamp():
    try:
        st = os.stat(LATEST_SCENE_PATH)
        return st.st_mtime_ns, st.st_ino
    except OSError:
        return None


MAX_WAIT = 20  # seconds


@app.get("/api/latest_scene")
def api_latest_scene(after: str = None, wait: float = 0):
    """The last scene. after=<id the page knows> & wait=<s>: answer only when there is another one, at the latest
    after `wait` seconds. Background pages may run a timer once a minute at best, but a pending answer still
    arrives at once."""
    end, seen = time.monotonic() + min(max(wait, 0), MAX_WAIT), ()
    while True:
        stamp = _scene_stamp()
        if stamp != seen:
            seen = stamp
            scene = rpgpaths.load_dict(LATEST_SCENE_PATH) if stamp else {}
            found = {"exists": True, "scene": scene} if scene else {"exists": False}
            if after is None or scene and str(scene.get("id") or scene.get("text")) != after:
                return found
        if time.monotonic() >= end:
            return found
        time.sleep(0.4)

# ---------------------------------------------------------------------------
# The game (gm.py)
# ---------------------------------------------------------------------------
def _paint(items):
    """Pictures for the game page: only finished ones, the rest is painted meanwhile -> ({key: url}, is something missing)."""
    sett, urls, missing = _settings_or_empty(), {}, False
    if not providers.images_on(sett):
        return {}, False
    for item in items:
        if item["prompt"].strip():
            iid = providers.register(item["kind"], item["key"], item["prompt"][:600], sett, item.get("rough"))
        else:
            iid = providers.image_id(item["kind"], item["key"])  # a place of an earlier scene
        if os.path.exists(providers.image_path(iid)):
            urls[item["key"]] = "/img/" + providers.address(iid)
        elif item["prompt"].strip():
            providers.enqueue(iid, first=item["kind"] == "location")
            missing = True
    return urls, missing


@app.get("/api/page")
def api_page():
    """Everything the game page draws. form = there is no character yet: language or character creation."""
    st = rpgpaths.load_json(STATE_PATH)
    if not rpgpaths.has_character(st):  # a new game, or the save is missing or broken: the same repair as after every turn
        world.start_save()
        st, _ = savecheck.check()
    sett = _settings_or_empty()
    out = {"ready": bool(gm.connections(sett)), "turn": gm.current.id if gm.busy() else None, "language": i18n.current() or i18n.DEFAULT}
    if not rpgpaths.has_character(st):
        return out | {"form": hud.creation_form(), "music": music.now(st), "sounds": music.around(st)}
    return out | hud.page(st, _paint) | {"round": rounds.view(), "music": music.now(st), "sounds": music.around(st)}


@app.get("/api/languages")
def api_languages():
    return i18n.available()


@app.post("/api/play")
def api_play(data: dict):
    """A button ({"cmd": […]}), a form ({"form": …, "fields": {…}}) or typed text ({"text": …})."""
    try:
        return gm.press(data, _settings_or_empty())
    except (gm.GMError, ValueError) as e:
        raise HTTPException(status_code=409 if gm.busy() else 400, detail=str(e))


@app.get("/api/turn")
def api_turn(id: str, seen: int = -1, wait: float = 0):
    """The running turn. seen = the state the page knows: answer as soon as there is a newer one, at the latest after `wait` seconds."""
    end = time.monotonic() + min(max(wait, 0), MAX_WAIT)
    while True:
        now = gm.current
        if now is None or now.id != id:
            return {"id": id, "done": True, "gone": True, "scene": gm.scenes.get(id)}
        if now.rev != seen or time.monotonic() >= end:
            return now.state()
        time.sleep(0.05)


@app.get("/api/round")
def api_round(seen: str = "", wait: float = 0):
    """Playing together: who has entered something, whose turn it is. seen = the stamp the page knows, as in /api/turn."""
    end = time.monotonic() + min(max(wait, 0), MAX_WAIT)
    while True:
        now = rounds.view()
        stamp = rounds.stamp(now)
        if stamp != seen or time.monotonic() >= end:
            return now | {"stamp": stamp}
        time.sleep(0.25)


@app.get("/api/table")
def api_table():
    return tabletalk.messages()


@app.post("/api/table")
def api_say_at_the_table(data: dict):
    """{"text": to the other players} or {"writing": true}: somebody is at the keys. No turn, and the game master never reads it."""
    if data.get("writing"):
        tabletalk.writes()
        return {"success": True}
    tabletalk.say(data.get("text"))
    return tabletalk.messages()


@app.post("/api/turn/stop")
def api_turn_stop():
    gm.stop()
    return {"success": True}


def _assistant():
    return hud.assistant() | {"talk": gm.questions()}


@app.get("/api/assistant")
def api_assistant():
    return _assistant()


@app.post("/api/assistant")
def api_ask(data: dict):
    """A question outside of the story ({"text": …}), or a correction for the game master ({"tell": id})."""
    try:
        if data.get("tell"):
            gm.pass_on(str(data["tell"]))
        else:
            gm.assist(data.get("text"), _settings_or_empty())
    except gm.GMError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return _assistant()


@app.get("/api/gm")
def api_gm():
    return {"models": gm.public(_settings_or_empty())}


@app.post("/api/gm")
def api_save_gm(data: dict):
    sett = _settings_or_empty()
    sett["gm_models"] = gm.merged(data.get("models"), sett.get("gm_models"))
    save_json(SETTINGS_PATH, sett)
    return {"models": gm.public(sett)}


def _decider(sett):
    c, conn = sett.get("decide") or {}, decide.connection(sett)
    return {"url": c.get("url") or "", "model": c.get("model") or "", "stored": bool(conn and conn["key"])}


@app.get("/api/decide")
def api_decide():
    return _decider(_settings_or_empty())


@app.post("/api/decide")
def api_save_decide(data: dict):
    """{"url", "model", "key"}, an empty key = the stored one, an empty model = off. {"test": true}: one real question."""
    sett = _settings_or_empty()
    if "url" in data:
        new = gm.merged([data | {"id": "decide"}], [(sett.get("decide") or {}) | {"id": "decide"}])
        sett["decide"] = {k: new[0][k] for k in ("url", "model", "key")} if new and new[0]["model"] else {}
        save_json(SETTINGS_PATH, sett)
        decide._rest_until = 0.0
    if not data.get("test"):
        return _decider(sett)
    conn, start = decide.connection(sett), time.monotonic()
    if not conn:
        raise HTTPException(status_code=400, detail=i18n.t("gm_err_model"))
    try:
        p = decide.yes(decide.ask(conn, "Ahmed walks out of the bar without paying the 30 credits. Juna shouts after him.",
                                  {"owes": {"type": "noul", "instructions": "Does Ahmed owe Juna money?"}}).get("owes"))
    except (OSError, ValueError) as e:
        raise HTTPException(status_code=400, detail=f"{conn['model']}: {e}")
    return _decider(sett) | {"seconds": round(time.monotonic() - start, 1), "right": p is not None and p > 0.5}


def _connection(data):
    """One entry of the settings page as it stands there, with the stored key if none was typed."""
    sett = _settings_or_empty()
    found = gm.merged([data], sett.get("gm_models"))
    if not found:
        raise HTTPException(status_code=400, detail=i18n.t("gm_err_url"))
    return gm.connections(sett | {"gm_models": [found[0] | {"model": found[0]["model"] or "?"}]})[0]


@app.post("/api/gm/models")
def api_gm_models(data: dict):
    try:
        return {"models": gm.models(_connection(data))}
    except gm.GMError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/gm/test")
def api_gm_test(data: dict):
    """One short real request: address, key and model are right, and how long the player would wait for the first word."""
    conn, start, first, text = _connection(data), time.monotonic(), None, ""
    try:
        for piece in gm.ask(conn, [{"role": "user", "content": "Reply with the single word: ready"}]):
            first = first or (piece and time.monotonic() - start)
            text += piece
    except gm.GMError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not gm.answer(text):
        raise HTTPException(status_code=400, detail=f"{conn['model']}: {i18n.t('gm_err_empty')}")
    return {"seconds": round(first or 0, 1)}


@app.post("/api/toggle_pause")
def api_toggle_pause():
    if gm.busy():  # its scripts write the same file
        raise HTTPException(status_code=409, detail=i18n.t("gm_busy"))
    st = load_json(STATE_PATH)
    st["paused"] = not st.get("paused", False)
    save_json(STATE_PATH, st)
    return {"paused": st["paused"]}


def _gemini_model(sett):
    """Only models we know or the API listed for this key (old saves had invented names)."""
    m = str(sett.get("gemini_model") or "")
    ok = set(GEMINI_TTS_MODELS) | set(sett.get("available_gemini_models") or [])
    return m if m in ok else GEMINI_TTS_MODELS[0]


def _eleven_model(sett):
    m = str(sett.get("eleven_model") or "")
    ok = set(ELEVEN_MODELS) | set(sett.get("available_eleven_models") or [])
    return m if m in ok else "eleven_multilingual_v2"


def _eleven_settings(rec, model=""):
    if model == "eleven_v3":  # v3 only knows three stability steps and none of the other sliders
        return {"stability": min((0.0, 0.5, 1.0), key=lambda s: abs(s - float(rec.get("stability", 0.5))))}
    return {
        "stability": float(rec.get("stability", 0.55)),
        "similarity_boost": float(rec.get("similarity_boost", 0.75)),
        "style": float(rec.get("style_exaggeration", 0.0)),
        "speed": float(rec.get("speed", 1.0)),
        "use_speaker_boost": True,
    }


def _gemini_style(rec, style_hint=""):
    style = style_hint or rec.get("style", "")
    pitch = float(rec.get("pitch_factor", 1.0) or 1.0)
    if abs(pitch - 1.0) > 0.005:
        style = (style + (", slightly lower voice" if pitch < 1.0 else ", slightly higher voice")).strip(", ")
    return style


def cues(segments, sizes):
    """When each part of a scene begins in its recording, as a share of the whole (0-1): the page turns the lines to it. sizes = bytes
    of each spoken part, known for voices that are asked for one after the other; else the length of the text has to do."""
    spoken = [bool(re.search(r"[^\W_]", s[4])) for s in segments]
    long = iter(sizes if len(sizes) == sum(spoken) else [len(s[4]) for s, yes in zip(segments, spoken) if yes])
    parts, out, at = [next(long) if yes else 0 for yes in spoken], [], 0
    for n in parts:
        out.append(round(at / max(1, sum(parts)), 4))
        at += n
    return out


def quiet_cues(audio, at):
    """Cues guessed from the length of the text, moved into the nearest pause of a 16-bit WAV: where one speaker stops and the
    next begins. Gemini speaks two people in one piece, so only the sound itself tells where the change is."""
    import array
    i = audio.find(b"data", 12)
    if audio[:4] != b"RIFF" or i < 0 or audio.find(b"fmt ", 12) < 0:
        return at
    f = audio.find(b"fmt ", 12) + 8
    channels, rate, bits = struct.unpack("<H", audio[f + 2:f + 4])[0], struct.unpack("<I", audio[f + 4:f + 8])[0], struct.unpack("<H", audio[f + 14:f + 16])[0]
    if channels != 1 or bits != 16 or not rate:
        return at
    pcm = array.array("h", audio[i + 8:i + 8 + (len(audio) - i - 8) // 2 * 2])
    if sys.byteorder == "big":
        pcm.byteswap()
    n, frame = len(pcm), max(1, rate // 50)  # 20 ms
    if n < rate:
        return at
    loud = [sum(map(abs, pcm[f:f + frame])) for f in range(0, n, frame)]
    calm, moved, reach = 8, {}, 75  # 8 frames = 160 ms of the quietest sound, looked for 1.5 s around the guess
    marks = sorted({x for x in at if 0 < x < 1})
    prev = 0
    for k, v in enumerate(marks):
        nxt = marks[k + 1] if k + 1 < len(marks) else 1  # never past the cues next to it
        guess = int(v * len(loud))
        a, b = max(int(prev * len(loud)) + 1, guess - reach), min(int(nxt * len(loud)) - 1, guess + reach)
        if b - a >= calm:
            best = min(range(a, b - calm + 1), key=lambda f: (sum(loud[f:f + calm]), abs(f + calm // 2 - guess)))
            moved[v] = round((best + calm // 2) / len(loud), 4)
        prev = moved.get(v, v)
    return [moved.get(x, x) for x in at]


def synthesize_segments(segments, engine, sett, chars, catalog, sizes=None):
    """segments: [(key, display, gender_hint, style_hint, text)] -> (bytes, media_type). sizes = a list for the bytes of each part."""
    # '[Mira]: "…"' has nothing to say; some engines answer with an error and the whole scene stays silent
    segments = [s for s in segments if re.search(r"[^\W_]", s[4])]
    if not segments:
        raise HTTPException(status_code=404, detail="Scene has no text to speak")
    resolved = {}
    for key, display, gender_hint, style_hint, _t in segments:
        if key not in resolved:
            resolved[key] = resolve_character(key, display, gender_hint, style_hint or None, sett, chars, catalog)

    if engine == "gemini":
        api_key = sett.get("gemini_api_key", "")
        if not api_key:
            raise HTTPException(status_code=400, detail="Gemini API key missing (Settings)")
        items = []
        for key, display, _g, style_hint, diag in segments:
            rec = resolved[key]
            voice = assign_voice(key, rec.get("gender", "unknown"), "gemini", sett, chars, catalog)
            # label from the unique character key (umlauts transliterated), so Jörg and Jürg stay two speakers
            label = "".join(w.capitalize() for w in re.split(r"[^a-z0-9]+", key) if w) or "Speaker"
            if not key.isascii():  # other scripts: keep the labels different
                label += str(_det_index(key, 10000))
            items.append((label, voice, _gemini_style(rec, style_hint), diag))
        pcm, rate = [], 24000
        for group in gemini_groups(items):
            try:
                chunk, rate = call_gemini_multi(group, api_key, _gemini_model(sett))
            except HTTPException as e:
                raise HTTPException(status_code=e.status_code, detail=f"Gemini TTS ({group[0][0]}): {e.detail}")
            pcm.append(chunk + bytes(2 * int(rate * 0.25)))  # 250 ms pause between runs
        data = b"".join(pcm)
        return wav_header(sample_rate=rate, data_size=len(data)) + data, "audio/wav"

    if engine == "elevenlabs":
        api_key = sett.get("elevenlabs_api_key", "")
        if not api_key:
            raise HTTPException(status_code=400, detail="ElevenLabs API key missing (Settings)")
        out = []
        for key, _d, _g, _s, diag in segments:
            rec = resolved[key]
            voice = assign_voice(key, rec.get("gender", "unknown"), "elevenlabs", sett, chars, catalog)
            try:
                out.append(call_elevenlabs_tts(diag, voice, api_key, _eleven_model(sett),
                                               _eleven_settings(rec, _eleven_model(sett))))
            except HTTPException as e:
                raise HTTPException(status_code=e.status_code, detail=f"ElevenLabs TTS ({key}): {e.detail}")
        if sizes is not None:
            sizes += map(len, out)
        return b"".join(out), "audio/mpeg"

    try:
        if engine == "edge":
            out = []
            for key, _d, _g, _s, diag in segments:
                rec = resolved[key]
                voice = assign_voice(key, rec.get("gender", "unknown"), "edge", sett, chars, catalog)
                out.append(providers.edge_tts(diag, voice, rec.get("pitch_factor", 1.0), rec.get("speed", 1.0)))
            if sizes is not None:
                sizes += map(len, out)
            return b"".join(out), "audio/mpeg"

        if engine == "azure":
            parts = []
            for key, _d, _g, style_hint, diag in segments:
                rec = resolved[key]
                voice = assign_voice(key, rec.get("gender", "unknown"), "azure", sett, chars, catalog)
                parts.append((diag, voice, rec.get("pitch_factor", 1.0), style_hint or rec.get("style", "")))
            pcm, rate = providers.azure_tts_scene(parts, sett.get("azure_api_key", ""), sett.get("azure_region", ""),
                                                  i18n.locale(game_lang()))
            return wav_header(sample_rate=rate, data_size=len(pcm)) + pcm, "audio/wav"

        if engine == "local":
            return providers.local_tts(local_request(segments, resolved, sett, chars)), "audio/wav"

        if engine == "server":
            if speech.cast(chars, sett):
                save_characters(chars)
            parts = [(diag, resolved[key].get("speech_voice")) for key, _d, _g, _s, diag in segments]
            if not all(voice for _t, voice in parts):
                raise providers.ProviderError(400, i18n.t("speech_no_voices"))
            return speech.scene(parts, sett, game_lang(), sizes)
    except providers.ProviderError as e:
        raise HTTPException(status_code=e.status, detail=e.detail)

    raise HTTPException(status_code=400, detail="TTS engine is off or unknown")


def local_request(segments, resolved, sett, chars):
    """Segments -> what local_tts.py is asked for; "part" = the number of each in the list it was given."""
    cat = {"local": providers.local_voices()}
    lang = game_lang()
    if not any(v.get("lang", "de") == lang for v in cat["local"].values()):
        raise providers.ProviderError(
            400, f"No offline voice for '{lang}' installed (Settings → free voices) "
                 f"(offline voices exist for de and en; other languages: use the edge engine)")
    req = []
    for n, (key, _d, _g, style_hint, diag) in enumerate(segments):
        rec = resolved[key]
        req.append({"text": diag, "voice": assign_voice(key, rec.get("gender", "unknown"), "local", sett, chars, cat),
                    "pitch": rec.get("pitch_factor", 1.0), "style": style_hint or rec.get("style", ""), "part": n})
    return req


def scene_segments(text):
    """Tagged scene text -> synthesize_segments() input (uses scene_tags parser)."""
    segs = []
    for tag, body in scene_tags.parse_segments(text):
        key, gender_hint, style_hint = speaker_key_from_name(tag)
        display = "Narrator" if key == "gm" else tag.split("|")[0].strip()
        segs.append((key, display, gender_hint, style_hint or "", body))
    return segs


@app.get("/api/characters")
def api_get_characters():
    """Character voice registry: fixed gender + resolved voices + style offsets."""
    chars = load_characters()
    sett = load_json(SETTINGS_PATH)
    catalog = load_voice_catalog()
    if speech.cast(chars, sett):
        save_characters(chars)
    out = {}
    for key, rec in chars.items():
        gender = rec.get("gender", "unknown")
        item = dict(rec)
        item["resolved_gemini_voice"] = assign_voice(key, gender, "gemini", sett, chars, catalog)
        item["resolved_elevenlabs_voice"] = assign_voice(key, gender, "elevenlabs", sett, chars, catalog)
        out[key] = item
    return out


@app.post("/api/characters")
def api_save_character(data: dict):
    """Create/update one character. Gender is fixed once set (unless explicitly reset with force)."""
    key_raw = str(data.get("key") or data.get("name") or "").strip()
    if not key_raw:
        raise HTTPException(status_code=400, detail="Character key/name required")
    key, tag_gender, tag_style = speaker_key_from_name(key_raw)
    chars = load_characters()
    sett = load_json(SETTINGS_PATH)
    catalog = load_voice_catalog()
    display = str(data.get("name") or key_raw.split('|')[0]).strip()
    gender_in = normalize_gender(data.get("gender") or tag_gender, "unknown")
    existing = chars.get(key)
    if existing and existing.get("gender") not in (None, "unknown") and gender_in != "unknown" and gender_in != existing.get("gender") and not data.get("force"):
        raise HTTPException(status_code=409, detail=f"Gender for '{key}' is fixed as {existing.get('gender')} - set force=true to change")
    rec = dict(existing or {})
    rec["name"] = display or rec.get("name") or key
    if gender_in != "unknown":
        rec["gender"] = gender_in
    rec.setdefault("gender", "unknown")
    for field in ("style", "gemini_voice", "elevenlabs_voice"):
        if data.get(field) or (data.get(field) is not None and not existing):
            rec[field] = data.get(field)  # an empty field in the form never erases a stored style or voice
    for field in ("pitch_factor", "speed", "stability", "similarity_boost", "style_exaggeration"):
        if data.get(field) is not None:
            try:
                rec[field] = float(data[field])
            except Exception:
                pass
    # Fill deterministic defaults + resolved voices for new characters.
    for field, val in character_defaults(key, rec["gender"], chars).items():
        rec.setdefault(field, val)
    if not rec.get("gemini_voice"):
        rec["gemini_voice"] = assign_voice(key, rec["gender"], "gemini", sett, chars, catalog)
    if not rec.get("elevenlabs_voice"):
        rec["elevenlabs_voice"] = assign_voice(key, rec["gender"], "elevenlabs", sett, chars, catalog)
    chars[key] = rec
    save_characters(chars)
    return {"success": True, "character": rec}


@app.post("/api/voices/refresh")
def api_refresh_voices():
    """Fetch the REAL available ElevenLabs voices for the stored key (initial-run discovery)."""
    sett = load_json(SETTINGS_PATH)
    voices = fetch_elevenlabs_voices(sett.get("elevenlabs_api_key", ""))
    catalog = {
        "elevenlabs": voices,
        "gemini": [{"name": k, "gender": v} for k, v in GEMINI_VOICE_GENDERS.items()],
        "updated_at": __import__("datetime").datetime.now().isoformat(),
    }
    save_json(VOICE_CATALOG_PATH, catalog)
    return {"success": True, "count": len(voices), "voices": voices}


def _speech(ask, *args):
    try:
        return ask(*args)
    except providers.ProviderError as e:
        raise HTTPException(status_code=e.status, detail=e.detail)


@app.post("/api/speech/voices")
def api_speech_voices():
    """Asks the player's speech server for its voices. What the player has set or typed in stays."""
    found, languages = _speech(speech.fetch_voices, load_json(SETTINGS_PATH))
    sett = load_json(SETTINGS_PATH)  # the question took a while, the settings may have changed
    known = speech.voices(sett)
    sett["speech_voices"] = {v: g if known.get(v, "unknown") == "unknown" else known[v] for v, g in found.items()} \
        | {v: g for v, g in known.items() if v not in found}
    sett["speech_languages"] = languages
    save_json(SETTINGS_PATH, sett)
    return {"found": len(found), "voices": sett["speech_voices"]}


@app.post("/api/speech/voice")
def api_speech_voice(data: dict):
    """Sets one voice, also one the server does not list. Without a gender it is guessed, "" takes the voice off the list."""
    voice, gender = str(data.get("voice") or "").strip(), data.get("gender")
    if not voice or gender not in (None, "", *speech.GENDERS):
        raise HTTPException(status_code=400, detail="voice and gender needed")
    sett = load_json(SETTINGS_PATH)
    known = speech.voices(sett)
    if gender == "":
        known.pop(voice, None)
    else:
        known[voice] = gender or speech.guess(voice)
    sett["speech_voices"] = known
    save_json(SETTINGS_PATH, sett)
    return {"voices": known}


@app.post("/api/speech/try")
def api_speech_try(data: dict):
    """One sentence, so the player hears who it is."""
    audio, media = _speech(speech.scene, [(i18n.t("speech_sample"), str(data.get("voice") or ""))], load_json(SETTINGS_PATH), game_lang())
    return Response(content=audio, media_type=media)


@app.post("/api/characters/reset_voices")
def api_reset_character_voices(data: dict):
    """Give ONE character another random voice of the same gender (gender stays fixed)."""
    key = str(data.get("key") or "").strip().lower()
    chars = load_characters()
    if key not in chars:
        raise HTTPException(status_code=404, detail="Character not found")
    sett = load_json(SETTINGS_PATH)
    catalog = load_voice_catalog()
    gender = chars[key].get("gender", "unknown")
    voices = catalog.get("elevenlabs") or ELEVENLABS_FALLBACK_VOICES
    tables = {
        "gemini_voice": ("gemini", GEMINI_VOICE_GENDERS),
        "elevenlabs_voice": ("elevenlabs", {v["voice_id"]: normalize_gender(v.get("gender"), "unknown") for v in voices}),
        "neural_voice": ("edge", providers.neural_voices("edge", game_lang())),
    }
    installed = providers.local_voices()
    if installed:  # of the chosen kind only: assign_voice() takes no other
        now = assign_voice(key, gender, "local", sett, chars, {"local": installed})
        tables["local_voice"] = ("local", {v: x.get("gender", "unknown") for v, x in installed.items()
                                           if x.get("lang") == game_lang() and x.get("family") == installed.get(now, {}).get("family")})
    new = {}
    for field, (engine, table) in tables.items():
        now = assign_voice(key, gender, engine, sett, chars, catalog)
        pool = [v for v, g in table.items() if v != now and (g == gender or gender == "unknown")]
        new[field] = random.choice(pool) if pool else now
    if speech.voices(sett):
        taken = {rec.get("speech_voice") for rec in chars.values() if isinstance(rec, dict)}
        pool = [v for v in speech.fitting(gender, sett) if v != chars[key].get("speech_voice")]
        pool = [v for v in pool if v not in taken] or pool
        if pool:
            new["speech_voice"] = random.choice(pool)
    # explicit overrides in the settings would win over the new choice
    for mkey in ("voices", "elevenlabs_voices"):
        if isinstance(sett.get(mkey), dict):
            sett[mkey].pop(key, None)
    chars[key].update(new)
    save_json(SETTINGS_PATH, sett)
    save_characters(chars)
    return {"success": True, "character": chars[key]}


BOOT_ID = str(int(__import__("time").time() * 1000))


@app.get("/api/boot")
def api_boot():
    """Changes on every start: the page reloads once the restarted server answers."""
    return {"boot": BOOT_ID}


again = False  # start.py: start once more after the end


@app.post("/api/restart")
def api_restart():
    """New code after an update."""
    global again
    again = True
    party.shut()  # the tunnel would outlive this program
    app.close()
    return {"success": True}


@app.post("/api/stop")
def api_stop():
    app.close()
    return {"success": True}


_setup = None  # voices.py while it runs
SETUP_LOG = os.path.join(rpgpaths.SAVE_DIR, "voices.log")


@app.get("/api/voices/setup")
def api_voices_setup():
    """How far the installation of the free voices is."""
    try:
        with open(SETUP_LOG, encoding="utf-8", errors="replace") as f:
            log = f.read()[-1500:]
    except OSError:
        log = ""
    return {"running": _setup is not None and _setup.poll() is None, "log": log}


@app.post("/api/voices/setup")
def api_start_voices_setup(data: dict):
    global _setup
    what = [data["what"]] if data.get("what") in ("kokoro", "kokoro_hd") else []  # else edge-tts and the two offline voices of the game's language
    if _setup is None or _setup.poll() is not None:
        with open(SETUP_LOG, "w", encoding="utf-8") as log:
            _setup = subprocess.Popen([sys.executable, os.path.join(rpgpaths.RPG_ROOT, "voices.py")] + what, stdout=log, stderr=log,
                                      stdin=subprocess.DEVNULL, env=os.environ | {"PYTHONUTF8": "1"})
    return {"running": True, "log": ""}


@app.post("/api/tts_scene")
def api_tts_scene(data: dict):
    """Narrate latest_scene.json. Every [Tag]: block switches the speaker;
    untagged paragraphs fall back to the narrator (see scene_tags.py)."""
    if not os.path.exists(LATEST_SCENE_PATH):
        raise HTTPException(status_code=404, detail="No last scene found")
    scene = rpgpaths.load_dict(LATEST_SCENE_PATH)
    if data.get("scene") and str(data["scene"]) != str(scene.get("id")):  # playing together: everybody reads at their own pace
        scene = next((s for s in hud.history(hud.RECENT) if str(s.get("id")) == str(data["scene"])), None)
        if not scene:
            raise HTTPException(status_code=404, detail="This scene is too old")
    segs = scene_segments(scene.get("text", ""))
    own, me = scene_tags.own_words(scene), rpgpaths.player_at(rpgpaths.load_dict(STATE_PATH), str(scene.get("by") or rpgpaths.HOST)) or {}  # whose turn it was
    if segs and own:  # the player speaks first; hud.stage_lines counts the parts in the same way
        key, gender, _ = speaker_key_from_name(f"{me.get('name') or 'Player'}|{me.get('gender') or ''}")
        segs.insert(0, (key, str(me.get("name") or "Player"), gender, "", own))
    if not segs:
        raise HTTPException(status_code=404, detail="Scene is empty")
    sett = load_json(SETTINGS_PATH)
    engine = data.get("engine") or sett.get("tts_engine", "gemini")
    talk = sett.get("voice_narrator") is not True  # the narrator stays silent: its parts stay in the list, empty, so the parts keep their numbers
    if talk:
        segs = [(k, d, g, st, "" if k == "gm" else body) for k, d, g, st, body in segs]
        if not any(re.search(r"[^\W_]", x[4]) for x in segs):
            return Response(status_code=204, headers={"X-Scene-Id": str(scene.get("id", ""))})  # nobody speaks: nothing to pay
    own = sett.get("voice_narrator_engine")
    if own not in ENGINES or engine not in ENGINES:
        own = engine
    speaks = {n: own if x[0] == "gm" else engine for n, x in enumerate(segs) if re.search(r"[^\W_]", x[4])}
    used = set(speaks.values())
    if len(used) == 1:
        engine = used.pop()
    if used or engine == "local" and sett.get("voice_lines") is True:  # two engines: two kinds of sound files, never one recording
        return _voice_lines(scene, segs, speaks, sett)
    with _voicing:  # a second request for the same scene waits and gets the recording of the first
        name = _voiced_name(scene, segs, engine)
        try:
            with open(os.path.join(rpgpaths.VOICED_DIR, name + ".json"), encoding="utf-8") as f:
                info = json.load(f)
            with open(os.path.join(rpgpaths.VOICED_DIR, name + ".audio"), "rb") as f:
                audio, media, at, kept = f.read(), info["media"], info["cues"], "1"
            os.utime(os.path.join(rpgpaths.VOICED_DIR, name + ".json"))  # heard again: kept longer
        except (OSError, ValueError, KeyError, TypeError):
            sizes, kept = [], "0"
            audio, media = synthesize_segments(segs, engine, load_json(SETTINGS_PATH), load_characters(), load_voice_catalog(), sizes)
            at = cues(segs, sizes)
            if len(sizes) != sum(bool(re.search(r"[^\W_]", x[4])) for x in segs):  # guessed from the text: the pauses tell better
                at = quiet_cues(audio, at)
            _keep_voiced(_voiced_name(scene, segs, engine), audio, media, at)  # voices just given to new people count in the name
    return Response(content=audio, media_type=media, headers={"X-Scene-Id": str(scene.get("id", "")), "X-Cues": ",".join(map(str, at)), "X-Kept": kept})


_voicing = threading.Lock()
VOICED_KEEP = 3  # recordings of the last scenes


def _keep():
    """Playing together everybody listens at their own pace."""
    return hud.RECENT if party.is_open() else VOICED_KEEP


VOICED_AS = 2  # one more when the voices themselves get better: older recordings are not played again
VOICED_BY = ("gemini_model", "eleven_model", "azure_region", "speech_url", "speech_model", "speech_languages")  # and every "…voice…"


ENGINES = ("gemini", "elevenlabs", "edge", "azure", "local", "server")
_lines = {}  # name -> {engine: what speaks its lines, a process or a _LineMaker}


def _ready(engine, sett):
    """Says at once what is missing, before anything is asked for."""
    tool, key = {"edge": "edge-tts", "local": "python"}.get(engine), {"gemini": "gemini_api_key", "elevenlabs": "elevenlabs_api_key", "azure": "azure_api_key"}.get(engine)
    if tool and not providers.venv_ready(tool):
        raise HTTPException(status_code=400, detail=f"{'Edge' if engine == 'edge' else 'Offline'} voices are not installed yet (Settings → free voices)")
    if key and not sett.get(key):
        raise HTTPException(status_code=400, detail=f"{engine.capitalize()} API key missing (Settings)")


def cut(audio, at):
    """A recording of several parts -> one WAV for each, cut at its cues (shares of the whole)."""
    pcm, rate = providers.wav_to_pcm(audio)
    marks = [int(x * len(pcm) / 2) * 2 for x in at] + [len(pcm)]
    return [wav_header(sample_rate=rate, data_size=b - a) + pcm[a:b] for a, b in zip(marks, marks[1:])]


class _LineMaker(threading.Thread):
    """Speaks the parts of one online engine in order, as local_tts.py does for the offline voices: <part>.wav or .mp3, then 'done',
    or 'error' with the reason. Two people of Gemini share a request, as its free requests are few, and the recording is cut."""

    def __init__(self, folder, segs, todo, engine, *voices):
        super().__init__(daemon=True)
        self.folder, self.segs, self.engine, self.voices, self.stopped = folder, segs, engine, voices, False
        self.batches = [[n for _key, n in run] for run in gemini_groups([(segs[n][0], n) for n in todo])] if engine == "gemini" else [[n] for n in todo]

    def poll(self):
        return None if self.is_alive() else 0

    def kill(self):
        self.stopped = True

    def put(self, name, data):
        path = os.path.join(self.folder, name)
        with open(path + ".new", "wb") as f:
            f.write(data)
        os.replace(path + ".new", path)

    def run(self):
        try:
            for batch in self.batches:
                if self.stopped:
                    return
                part = [self.segs[n] for n in batch]
                audio, media = synthesize_segments(part, self.engine, *self.voices)
                sounds = [audio] if len(batch) == 1 else cut(audio, quiet_cues(audio, cues(part, [])))
                for n, sound in zip(batch, sounds):
                    self.put(f"{n}.mp3" if media == "audio/mpeg" else f"{n}.wav", sound)
            self.put("done", b"ok")
        except Exception as e:  # whatever it is: the page must learn why it stays silent
            with contextlib.suppress(OSError):  # the folder is gone: newer scenes took its place
                self.put("error", str(getattr(e, "detail", "") or e or type(e).__name__).encode("utf-8"))


def _voice_lines(scene, segs, speaks, sett):
    """Line by line: every part becomes its own file, in order, and the page fetches each part when it needs it (/api/tts_line).
    The first line plays while the others are made: for slow voices on weak devices, and for a narrator with an engine of its own.
    speaks = {part: engine}; each engine works on its own, at the same time, in its own folder."""
    by = {e: [n for n in speaks if speaks[n] == e] for e in sorted(set(speaks.values()))}
    for e in by:
        _ready(e, sett)
    with _voicing:
        chars, catalog = load_characters(), load_voice_catalog()
        resolved = {}  # first: someone new gets a voice here, and the voices are part of the name
        for key, display, gender_hint, style_hint, _t in segs:
            if key not in resolved:
                resolved[key] = resolve_character(key, display, gender_hint, style_hint or None, sett, chars, catalog)
        if "server" in by and speech.cast(chars, sett):
            save_characters(chars)
        name = _voiced_name(scene, segs, "+".join(by))
        folder, makers = os.path.join(rpgpaths.VOICED_DIR, name + ".lines"), _lines.get(name) or {}
        try:
            req = [r for r in local_request(segs, resolved, sett, chars) if r["part"] in by["local"]] if "local" in by else []
        except providers.ProviderError as e:
            raise HTTPException(status_code=e.status, detail=e.detail)
        for e, todo in by.items():
            own, going = os.path.join(folder, e), makers.get(e)
            if going and going.poll() is None or os.path.exists(os.path.join(own, "done")):
                continue  # what one engine has done stays, also when the other one failed
            shutil.rmtree(own, ignore_errors=True)
            os.makedirs(own, mode=0o700)
            rpgpaths.save_json(os.path.join(own, "parts.json"), {"parts": todo})
            if e == "local":
                makers[e] = subprocess.Popen([providers.venv_bin("python"), providers.LOCAL_TTS, "parts", own], stdin=subprocess.PIPE,
                                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                makers[e].stdin.write(json.dumps({"segments": req}).encode("utf-8"))
                makers[e].stdin.close()
            else:
                makers[e] = _LineMaker(own, segs, todo, e, sett, chars, catalog)
                makers[e].start()
        _lines[name] = makers
        _keep_lines(name)
    return Response(content=json.dumps({"lines": name, "parts": sorted(speaks)}), media_type="application/json",
                    headers={"X-Scene-Id": str(scene.get("id", "")), "X-Lines": name})


def _keep_lines(name):
    """Only the newest VOICED_KEEP scenes keep their lines; a process still speaking one that goes is stopped."""
    found = sorted((f for f in os.listdir(rpgpaths.VOICED_DIR) if f.endswith(".lines")),
                   key=lambda f: os.path.getmtime(os.path.join(rpgpaths.VOICED_DIR, f)), reverse=True)
    for f in found[_keep():]:
        old = f[:-6]
        if old != name:
            for maker in (_lines.pop(old, None) or {}).values():
                if maker.poll() is None:
                    maker.kill()
            shutil.rmtree(os.path.join(rpgpaths.VOICED_DIR, f), ignore_errors=True)


@app.get("/api/tts_line")
def api_tts_line(name: str = "", part: int = 0, wait: float = 20):
    """One line of a scene voiced line by line, as soon as it is there. 202: not yet, ask again."""
    if not re.fullmatch(r"[0-9a-f]{32}", name or ""):
        raise HTTPException(status_code=400, detail="bad name")
    folder, part, end = os.path.join(rpgpaths.VOICED_DIR, name + ".lines"), int(part), time.monotonic() + min(max(wait, 0), 25)
    engine = next((e for e in ENGINES if part in rpgpaths.load_dict(os.path.join(folder, e, "parts.json")).get("parts", [])), "")
    own = os.path.join(folder, engine)
    while True:
        maker = (_lines.get(name) or {}).get(engine)
        over = not engine or not (maker and maker.poll() is None)  # asked first: what it wrote last is there by now
        for end_of, media in (("wav", "audio/wav"), ("mp3", "audio/mpeg")):
            path = os.path.join(own, f"{part}.{end_of}")
            if engine and os.path.exists(path):
                with open(path, "rb") as f:
                    return Response(content=f.read(), media_type=media)
        if engine and os.path.exists(os.path.join(own, "error")):
            with open(os.path.join(own, "error"), encoding="utf-8", errors="replace") as f:
                raise HTTPException(status_code=500, detail=f"{'Offline voice' if engine == 'local' else engine.capitalize()}: " + f.read()[-300:])
        if over:
            raise HTTPException(status_code=404, detail="This line is not being voiced")
        if time.monotonic() >= end:
            return Response(status_code=202)
        time.sleep(0.25)


def _voiced_name(scene, segs, engine):
    """Changes with everything that changes the sound: the scene, the engine, the voices of its people, the settings of the voices."""
    sett = {k: v for k, v in load_json(SETTINGS_PATH).items() if k in VOICED_BY or "voice" in k}
    chars = load_characters()
    told = [VOICED_AS, scene.get("id"), scene.get("text"), engine, game_lang(), segs, sorted((k, chars.get(k)) for k in {s[0] for s in segs}), sett]
    return hashlib.sha256(json.dumps(told, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")).hexdigest()[:32]


def _keep_voiced(name, audio, media, at):
    """Keeps the recording; only the newest VOICED_KEEP stay. A full disk costs only the saving."""
    try:
        os.makedirs(rpgpaths.VOICED_DIR, mode=0o700, exist_ok=True)
        with open(os.path.join(rpgpaths.VOICED_DIR, name + ".audio"), "wb") as f:
            f.write(audio)
        rpgpaths.save_json(os.path.join(rpgpaths.VOICED_DIR, name + ".json"), {"media": media, "cues": at})  # last: it says complete
        kept = sorted((f for f in os.listdir(rpgpaths.VOICED_DIR) if f.endswith(".json")),
                      key=lambda f: os.path.getmtime(os.path.join(rpgpaths.VOICED_DIR, f)), reverse=True)
        for f in kept[_keep():]:
            for end in (".json", ".audio"):
                with contextlib.suppress(OSError):
                    os.remove(os.path.join(rpgpaths.VOICED_DIR, f[:-5] + end))
    except OSError:
        pass


@app.get("/api/models")
def api_models():
    """TTS models the provider really offers for the stored key (fallback: static list)."""
    sett = load_json(SETTINGS_PATH)
    out = {"gemini": GEMINI_TTS_MODELS, "elevenlabs": ELEVEN_MODELS, "errors": {},
           "local": providers.local_voices(), "edge_ready": providers.venv_ready("edge-tts"),
           "image_engines": providers.IMAGE_ENGINES}
    if sett.get("gemini_api_key"):
        try:
            out["gemini"] = list_gemini_tts_models(sett["gemini_api_key"]) or GEMINI_TTS_MODELS
        except HTTPException as e:
            out["errors"]["gemini"] = e.detail
    if sett.get("elevenlabs_api_key"):
        try:
            out["elevenlabs"] = list_elevenlabs_models(sett["elevenlabs_api_key"]) or ELEVEN_MODELS
        except HTTPException as e:
            out["errors"]["elevenlabs"] = e.detail
    # remember what the key really offers, so _gemini_model/_eleven_model accept those names.
    # The requests take a while: reload, or settings saved in the meantime would be undone.
    now = load_json(SETTINGS_PATH)
    for name, field, known in (("gemini", "available_gemini_models", GEMINI_TTS_MODELS),
                               ("elevenlabs", "available_eleven_models", ELEVEN_MODELS)):
        if name in out["errors"]:  # provider unreachable: keep the last good list
            out[name] = known + [m for m in now.get(field) or [] if m not in known]
        else:
            now[field] = [m for m in out[name] if m not in known]
    save_json(SETTINGS_PATH, now)
    return out


def _settings_or_empty():
    try:
        return load_json(SETTINGS_PATH)
    except HTTPException:
        return {}


providers._settings_loader = _settings_or_empty

with contextlib.suppress(OSError):  # the game ended in the middle of a round: its options must not count any more
    os.remove(rpgpaths.ROUND_PATH)


@app.get("/img/{name}")
def get_image(name: str):
    """Serve a painted picture. The page may ask before the worker is done:
    then wait a little; on a later turn the cached file is served instantly."""
    iid = providers.find_image(name)
    if not iid:
        raise HTTPException(status_code=404, detail="Unknown picture")
    providers.enqueue(iid)
    got = providers.wait_for(iid, timeout=25)
    if not got:
        err = providers._index().get(iid, {}).get("error")
        raise HTTPException(status_code=502 if err else 503, detail=err or "Bild wird noch gemalt")
    data, mime = got
    return Response(content=data, media_type=mime, headers={"Cache-Control": "max-age=31536000, immutable"})


@app.get("/map.svg")
def map_svg():
    """The map of the page (hud.py adds ?v=<hash>: a new picture only when something has changed)."""
    st = rpgpaths.load_json(STATE_PATH, {}) or {}
    if not mapview.has_map(st):
        raise HTTPException(status_code=404, detail="Spielstand hat keine Karte (map.nodes)")
    return Response(content=mapview.svg(st), media_type="image/svg+xml",
                    headers={"Cache-Control": "no-cache"})


# ---------------------------------------------------------------------------
# Music (music.py)
# ---------------------------------------------------------------------------
@app.get("/music/{where}/{kind}/{name}")
def get_music(where: str, kind: str, name: str):
    return _sound(music.read(where, kind, name))


@app.get("/sounds/{where}/{kind}/{name}")
def get_background(where: str, kind: str, name: str):
    return _sound(music.read(where, kind, name, "sounds"))


def _sound(found):
    if not found:
        raise HTTPException(status_code=404, detail="Unknown music")
    return Response(found[0], found[1], headers={"Accept-Ranges": "bytes", "Cache-Control": "private, max-age=31536000, immutable"})


@app.get("/api/music")
def api_music(new: int = 0):
    """new=1: what has been chosen for a world that is still to be made."""
    music.folders()
    return music.overview(bool(new))


@app.post("/api/music")
def api_change_music(data: dict):
    """{"set": collection}, {"base": background kind} or {"remove": [kind, file, "music" | "sounds"], "new": …}."""
    if data.get("remove"):
        music.remove(*[str(x) for x in data["remove"]][:3], new=bool(data.get("new")))
        return music.overview(bool(data.get("new")))
    music.choose(music.here(), data.get("set"), data.get("base"))
    return music.overview()


@app.post("/api/music/air")
def api_on_air(data: dict):
    """{"keys": what this device wants to hear, "over": songs that are at their end}: what plays now on all devices."""
    lists = [data.get(k) if isinstance(data.get(k), list) else [] for k in ("keys", "over")]
    return music.on_air(*lists)


@app.post("/api/music/add")
def api_add_music(raw: bytes, kind: str, name: str, what: str = "music", new: int = 0):
    try:
        music.add(kind, name, raw, what, bool(new))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=i18n.t("music_wrong_file", types=e))
    return music.overview(bool(new))


app.large["/api/music/add"] = music.MOST


# ---------------------------------------------------------------------------
# Playing together (party.py)
# ---------------------------------------------------------------------------
@app.get("/api/party")
def api_party():
    return party.overview()


@app.post("/api/party")
def api_change_party(data: dict):
    """{"open": true | false}, {"online": true | false}, {"seconds": time for a round} or {"remove": seat}."""
    if data.get("seconds"):
        save_json(SETTINGS_PATH, rpgpaths.load_dict(SETTINGS_PATH) | {"round_seconds": min(rounds.MOST, max(rounds.LEAST, int(data["seconds"])))})
    elif "online" in data:
        (party.go_online if data["online"] else party.online.stop)()
    elif "open" in data:
        (party.let_in if data["open"] else party.shut)()
    elif data.get("remove"):
        try:
            gm.forget(str(data["remove"]))
        except gm.GMError as e:
            raise HTTPException(status_code=409, detail=str(e))
        party.remove(str(data["remove"]))
    return party.overview()


@party.door.get("/")
def guest_index():
    return join_page() if rpgpaths.seat() == party.NOBODY else index_page(True)


def join_page():
    import html as _html
    with open(os.path.join(os.path.dirname(PAGE), "join.html"), encoding="utf-8") as f:
        page = f.read()
    lang = i18n.current() or i18n.DEFAULT
    return Response(re.sub(r"\{\{(\w+)\}\}", lambda m: _html.escape(lang if m[1] == "_lang" else i18n.t(m[1], lang)), page), "text/html; charset=utf-8")


@party.door.post("/api/join")
def guest_join(data: dict):
    key = party.join(data.get("code"), data.get("name"))
    return Response('{"success": true}', "application/json",
                    headers={"Set-Cookie": f"{party.COOKIE}={key}; Path=/; Max-Age=31536000; HttpOnly; SameSite=Lax"})


@party.door.get("/api/page")
def guest_page():
    st = rpgpaths.load_json(STATE_PATH)
    out = {"ready": True, "turn": gm.current.id if gm.busy() else None, "language": i18n.current() or i18n.DEFAULT}
    if not rpgpaths.player_at(st, rpgpaths.HOST):
        return out | {"turn": None, "form": {"type": "card", "children": [{"type": "text", "value": i18n.t("party_not_yet"), "style": "body"}]}, "music": music.now(st), "sounds": music.around(st)}
    if not rpgpaths.has_character(st):
        return out | {"turn": None, "form": hud.creation_form(), "music": music.now(st), "sounds": music.around(st)}
    sett = _settings_or_empty()
    voice = {"on": bool(sett.get("audio_enabled")) and sett.get("tts_engine") != "off", "mode": "all" if sett.get("voice_narrator") is True else "talk"}
    now = {"buttons": [{"type": "text", "value": i18n.t("party_not_yet"), "style": "caption"}]} if not rpgpaths.load_dict(LATEST_SCENE_PATH).get("text") else {}
    return out | hud.page(st, _paint) | {"round": rounds.view(), "voice": voice, "music": music.now(st), "sounds": music.around(st)} | now


@party.door.post("/api/tts_scene")
def guest_voice(data: dict):
    """The recording the host hears as well: made once with the host's voices, kept for everybody. A guest chooses nothing but the scene."""
    sett = _settings_or_empty()
    if not sett.get("audio_enabled") or sett.get("tts_engine") == "off":
        raise HTTPException(status_code=403, detail=i18n.t("party_no_voice"))
    return api_tts_scene({"scene": str(data.get("scene") or "")})


@party.door.post("/api/play")
def guest_play(data: dict):
    try:
        return gm.press_guest(data)
    except (gm.GMError, ValueError) as e:
        raise HTTPException(status_code=400, detail=str(e))


party.door.get("/api/latest_scene")(api_latest_scene)
party.door.get("/api/turn")(api_turn)
party.door.get("/api/round")(api_round)
party.door.get("/api/table")(api_table)
party.door.post("/api/table")(api_say_at_the_table)
party.door.get("/api/tts_line")(api_tts_line)
party.door.get("/img/{name}")(get_image)
party.door.get("/map.svg")(map_svg)
party.door.get("/music/{where}/{kind}/{name}")(get_music)
party.door.get("/sounds/{where}/{kind}/{name}")(get_background)
party.door.post("/api/music/air")(api_on_air)


@app.get("/api/health")
def api_health():
    return {"game": "Neon Ash", "folder": os.path.dirname(rpgpaths.RPG_ROOT), "save_dir": rpgpaths.SAVE_DIR, "state": os.path.exists(STATE_PATH),
            "local_voices": sorted(providers.local_voices()), "edge_ready": providers.venv_ready("edge-tts")}

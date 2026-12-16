"""Player-facing text in the game language.

Built-in packs live in lang/<code>.json (en, de). The story can be told in any language; for buttons and menus in another one,
translate lang/en.json (only the values, keep the {placeholders}) and install it with

    python3 game/i18n.py install <code> <file>

which checks every key and {placeholder} and stores the pack in <save>/lang/<code>.json.
Missing keys always fall back to English, so a pack can never break the page.

The game language is `language` in state.json. Old saves without it are German.
Internal text (prompts, engine output for the GM) is always English.
"""
import json
import os
import re
import string
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rpgpaths  # noqa: E402

BUILTIN_DIR = os.path.join(rpgpaths.RPG_ROOT, "lang")
DEFAULT = "en"

LANG_NAMES = {
    "en": "English", "de": "Deutsch", "es": "Español", "fr": "Français", "it": "Italiano",
    "pt": "Português", "nl": "Nederlands", "pl": "Polski", "tr": "Türkçe", "ru": "Русский",
    "uk": "Українська", "cs": "Čeština", "sv": "Svenska", "da": "Dansk", "no": "Norsk", "fi": "Suomi",
    "ja": "日本語", "zh": "中文", "ko": "한국어", "ar": "العربية", "hi": "हिन्दी", "el": "Ελληνικά",
    "hu": "Magyar", "ro": "Română", "id": "Bahasa Indonesia", "vi": "Tiếng Việt",
}
ALIASES = {
    "english": "en", "englisch": "en", "anglais": "en", "inglés": "en", "ingles": "en",
    "german": "de", "deutsch": "de", "allemand": "de", "alemán": "de", "aleman": "de",
    "spanish": "es", "spanisch": "es", "español": "es", "espanol": "es",
    "french": "fr", "französisch": "fr", "franzoesisch": "fr", "français": "fr", "francais": "fr",
    "italian": "it", "italienisch": "it", "italiano": "it",
    "portuguese": "pt", "portugiesisch": "pt", "português": "pt", "portugues": "pt",
    "dutch": "nl", "niederländisch": "nl", "nederlands": "nl",
    "polish": "pl", "polnisch": "pl", "polski": "pl", "turkish": "tr", "türkisch": "tr", "türkçe": "tr",
    "russian": "ru", "russisch": "ru", "русский": "ru", "ukrainian": "uk", "українська": "uk",
    "czech": "cs", "tschechisch": "cs", "swedish": "sv", "schwedisch": "sv", "danish": "da", "dänisch": "da",
    "norwegian": "no", "norwegisch": "no", "finnish": "fi", "finnisch": "fi",
    "japanese": "ja", "japanisch": "ja", "chinese": "zh", "chinesisch": "zh", "korean": "ko", "koreanisch": "ko",
    "arabic": "ar", "arabisch": "ar", "hindi": "hi", "greek": "el", "griechisch": "el",
    "hungarian": "hu", "ungarisch": "hu", "romanian": "ro", "rumänisch": "ro",
    "indonesian": "id", "indonesisch": "id", "vietnamese": "vi", "vietnamesisch": "vi",
}
# Speech locale for TTS engines that need one (Azure/Edge)
LOCALES = {
    "en": "en-US", "de": "de-DE", "es": "es-ES", "fr": "fr-FR", "it": "it-IT", "pt": "pt-BR", "nl": "nl-NL",
    "pl": "pl-PL", "tr": "tr-TR", "ru": "ru-RU", "uk": "uk-UA", "cs": "cs-CZ", "sv": "sv-SE", "da": "da-DK",
    "no": "nb-NO", "fi": "fi-FI", "ja": "ja-JP", "zh": "zh-CN", "ko": "ko-KR", "ar": "ar-SA", "hi": "hi-IN",
    "el": "el-GR", "hu": "hu-HU", "ro": "ro-RO", "id": "id-ID", "vi": "vi-VN",
}


def normalize(value):
    """'English' / 'en' / 'Responded with: action: set_language, lang: de' -> code or None."""
    v = str(value or "")
    m = re.search(r"\blang(?:_other)?:\s*([^,]+)", v)
    if m:
        v = m.group(1)
    v = v.strip().strip("\"'").lower()
    if not v:
        return None
    if v in LANG_NAMES:
        return v
    if v in ALIASES:
        return ALIASES[v]
    for code, name in LANG_NAMES.items():
        if v == name.lower():
            return code
    v = v.split("-")[0].split("_")[0]
    return v if re.fullmatch(r"[a-z]{2,3}", v) else None


def name(code):
    pack = _load(code) if code else {}
    return pack.get("_language") or LANG_NAMES.get(code, code or "?")


def locale(code):
    return LOCALES.get(code or DEFAULT, f"{code}-{(code or 'en').upper()}")


def save_pack_dir():
    return os.path.join(rpgpaths.SAVE_DIR, "lang")


def available():
    """Installed packs -> {code: name} (built-in first)."""
    out = {}
    for d in (BUILTIN_DIR, save_pack_dir()):
        if os.path.isdir(d):
            for f in sorted(os.listdir(d)):
                if f.endswith(".json"):
                    out.setdefault(f[:-5], None)
    return {c: name(c) for c in out}


_cache = {}  # code -> (when the file was last looked at, its path and date, texts)


def _load(code):
    """A language pack. Every single text asks for it: looking at the file each time would take a third of a page's time."""
    now, known = time.monotonic(), _cache.get(code)
    if known and now - known[0] < 1:
        return known[2]
    stamp = None
    for d in (BUILTIN_DIR, save_pack_dir()):
        path = os.path.join(d, f"{code}.json")
        if os.path.exists(path):
            stamp = (path, os.path.getmtime(path))
            break
    pack = known[2] if known and known[1] == stamp else (rpgpaths.load_json(stamp[0], {}) or {}) if stamp else {}
    _cache[code] = (now, stamp, pack)
    return pack


def has_pack(code):
    return bool(_load(code))


_state_lang = {}


def current(state=None):
    """Game language of the save. None = not chosen yet (new game). Old saves -> German."""
    if state is None:  # read the save file once per change, not once per text
        try:
            st = os.stat(rpgpaths.STATE_PATH)
            key = (rpgpaths.STATE_PATH, st.st_mtime_ns, st.st_size)
        except OSError:
            return None
        if key not in _state_lang:
            _state_lang.clear()
            _state_lang[key] = current(rpgpaths.load_json(rpgpaths.STATE_PATH, {}) or {})
        return _state_lang[key]
    if not isinstance(state, dict) or not state:
        return None
    if state.get("language"):
        return state["language"]
    if state.get("character_created") is False:
        return None  # fresh template: the player picks the language first
    return "de"  # saves from before the language switch were German


class _Safe(dict):
    def __missing__(self, key):
        return "{" + key + "}"


def t(key, lang=None, **kw):
    """Text for key in the game language (fallback English, then the key itself)."""
    code = lang or current() or DEFAULT
    text = _load(code).get(key)
    if not isinstance(text, str):
        text = _load(DEFAULT).get(key, key)
    return string.Formatter().vformat(text, (), _Safe(kw)) if kw else text


def placeholders(text):
    return {f for _, f, _, _ in string.Formatter().parse(text) if f}


def check_pack(pack, base=None):
    """-> (clean pack, problems). Keeps only keys whose placeholders match English."""
    base = base if base is not None else _load(DEFAULT)
    clean, problems = {}, []
    for key, en in base.items():
        if key.startswith("_"):
            continue
        val = pack.get(key)
        if not isinstance(val, str) or not val.strip():
            problems.append(f"missing: {key}")
            continue
        try:
            ok = placeholders(val) == placeholders(en)
        except ValueError:
            ok = False
        if not ok:
            problems.append(f"placeholders differ: {key} (need {sorted(placeholders(en))})")
            continue
        clean[key] = val
    return clean, problems


def install(code, path):
    code = normalize(code) or code
    pack = rpgpaths.load_json(path)
    if not isinstance(pack, dict):
        print(f"FAILED: {path} is not valid JSON. Fix it and run the install again.")
        return 1
    clean, problems = check_pack(pack)
    total = len([k for k in _load(DEFAULT) if not k.startswith("_")])
    if len(clean) < total * 0.9:
        print(f"FAILED: only {len(clean)}/{total} keys usable. Problems: " + "; ".join(problems[:15]))
        return 1
    clean["_language"] = pack.get("_language") or LANG_NAMES.get(code, code)
    os.makedirs(save_pack_dir(), exist_ok=True)
    rpgpaths.save_json(os.path.join(save_pack_dir(), f"{code}.json"), clean)
    _cache.clear()
    note = f" {len(problems)} key(s) fall back to English: " + "; ".join(problems[:10]) if problems else ""
    print(f"INSTALLED: {clean['_language']} ({code}), {len(clean) - 1}/{total} keys.{note}")
    return 0


def main(argv):
    if len(argv) >= 3 and argv[0] == "install":
        return install(argv[1], argv[2])
    if argv and argv[0] == "list":
        print(json.dumps(available(), ensure_ascii=False))
        return 0
    print(__doc__)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

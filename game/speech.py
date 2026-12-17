"""A speech server of your own: Chatterbox, Qwen3-TTS, Kokoro and others run on a PC and answer to the same address as OpenAI's
voices (POST <address>/audio/speech). One connection for all of them, on this device or another one in the home network.

Where the servers differ, and what is done about it:
  list of voices   at /audio/voices, /voices or /audio/speech/voices, as names or as objects; some have none: the player types names
  gender           hardly any server says it: guessed from the name, the player corrects it in the settings
  language         Chatterbox wants "de", Qwen "German", others refuse the field: then it is left out
  sound            WAV with 16, 24 or 32 bits or floats, sometimes MP3 although WAV was asked for
"""
import array
import hashlib
import http.client
import json
import re
import socket
import struct
import urllib.error
import urllib.request
from urllib.parse import urlsplit

import gm
import i18n
from providers import ProviderError

MODEL = "tts-1"  # the name most of these servers accept
LISTS = ("/audio/voices", "/voices", "/audio/speech/voices")
REACH, WHOLE_PART = 5, 300  # seconds; a slow PC may take minutes for a long part, but a PC that is off shows at once
PAUSE = 0.25  # seconds between two parts
GENDERS = ("female", "male", "unknown", "off")  # off = never used
LANGUAGES = {"en": "English", "de": "German", "fr": "French", "es": "Spanish", "it": "Italian", "pt": "Portuguese", "nl": "Dutch",
             "pl": "Polish", "tr": "Turkish", "ru": "Russian", "cs": "Czech", "sv": "Swedish", "da": "Danish", "no": "Norwegian",
             "fi": "Finnish", "ja": "Japanese", "zh": "Chinese", "ko": "Korean", "ar": "Arabic", "hi": "Hindi", "el": "Greek"}
NAMES = {
    "female": """abigail alice alina amalia amelie amy anna aria ava bella brigitte carla chloe clara claudia cora diana elena ella
        elisabeth emily emma eva eve fable female frau gianna girl grace hannah heidi helga ida ingrid isabella jade jessica jenny
        julia karin katja kerstin lara laura layla lea lena lily lisa lucy luna maria marie marlene mia mira monika nicole nina nova
        olivia ono petra ramona rosa sandra sarah serena shimmer sky sofia sohee sophia sophie stella susanne tina vivian weiblich
        woman zoe""",
    "male": """adam adrian aiden alex alexander andreas austin axel ben bernd boy brian bruno christoph connor daniel david dylan echo
        eli eric erik evan everett felix finn florian frank fritz gabriel george hans henry ian jack jakob jan jens jeremiah jonas
        julian kai karl klaus lars leo leonardo lewis liam lukas male man mann markus martin matthias max michael miles maennlich noah
        oliver onyx otto paul peter puck ralf ryan santa sebastian stefan thomas thorsten tim tobias tom uncle""",
}
GENDER_OF = {name: gender for gender, names in NAMES.items() for name in names.split()}
t = i18n.t


def clean_url(url):
    """'192.168.0.5:8004' -> 'http://192.168.0.5:8004/v1', '' if it is no web address."""
    url = re.sub(r"(/audio/(speech|voices))?/*$", "", str(url or "").strip())
    if url and "://" not in url:
        host = url.split("/")[0].split(":")[0]
        home = "." not in host or re.fullmatch(r"[\d.]+", host) or host.endswith((".local", ".lan", ".home", ".box"))
        url = ("http://" if home else "https://") + url
    try:
        parts = urlsplit(url)
        parts.port  # raises if it is not a number
    except ValueError:
        return ""
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return ""
    return url if parts.path.strip("/") else f"{parts.scheme}://{parts.netloc}/v1"


def place(sett):
    """Which server: another one has other voices and must not get this one's key."""
    return urlsplit(sett.get("speech_url") or "").netloc


def voices(sett):
    """{voice: gender} as the player set it."""
    known = sett.get("speech_voices")
    return {str(v): g if g in GENDERS else "unknown" for v, g in known.items()} if isinstance(known, dict) else {}


def guess(name, about=""):
    """The gender of a voice, from what the server says about it or from its name ('Abigail.wav', Kokoro's 'am_adam')."""
    words = re.findall(r"[a-z]+", name.lower())
    if re.match(r"[a-z][fm]_", name.lower()):
        return "female" if name[1].lower() == "f" else "male"
    said = re.findall(r"\b(female|male)\b", str(about).lower())
    return next((GENDER_OF[w] for w in said + words if w in GENDER_OF), "unknown")


# --------------------------------------------------------------------------
# Questions to the server
# --------------------------------------------------------------------------
def _ask(sett, url, body=None, timeout=20):
    parts = urlsplit(url)
    if parts.scheme == "http":  # a PC that is off would hold up the scene for the whole time limit
        try:
            socket.create_connection((parts.hostname, parts.port or 80), REACH).close()
        except OSError as e:
            raise ProviderError(502, f"{t('speech_away', host=parts.netloc)} ({e})")
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"})
    if sett.get("speech_key"):
        req.add_unredirected_header("Authorization", f"Bearer {sett['speech_key'].strip()}")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        raise ProviderError(e.code if e.code in (400, 401, 403, 404, 422, 429) else 502,
                            f"{parts.netloc}: HTTP {e.code} {gm._reason(e.read().decode('utf-8', 'replace'))}")
    except (OSError, http.client.HTTPException) as e:
        raise ProviderError(502, f"{t('speech_away', host=parts.netloc)} ({e})")


def _address(sett):
    url = clean_url(sett.get("speech_url"))
    if not url:
        raise ProviderError(400, t("speech_no_url"))
    return url


def _listed(data):
    """Every way a server may write its voices -> {voice: gender}."""
    found = data.get("voices", data.get("data")) if isinstance(data, dict) else data
    if isinstance(found, dict):
        found = [v | {"id": k} if isinstance(v, dict) else k for k, v in found.items()]
    out = {}
    for v in found if isinstance(found, list) else []:
        about = ""
        if isinstance(v, dict):
            about = f"{v.get('gender') or ''} {v.get('description') or ''}"
            v = next((v[k] for k in ("id", "voice_id", "name", "voice", "filename") if v.get(k)), "")
        if isinstance(v, str) and v.strip():
            out[v] = guess(v, about)
    return out


def fetch_voices(sett):
    """-> ({voice: guessed gender}, the languages the server names). Empty if it has no list."""
    url = _address(sett)
    root = re.sub(r"/v\d+$", "", url)
    for address in [url + path for path in LISTS] + [root + path for path in LISTS[:2]]:
        try:
            data = json.loads(_ask(sett, address))
        except ProviderError as e:
            if e.status in (401, 403) or e.status == 502 and "HTTP" not in e.detail:
                raise  # wrong key or nobody there: the next address won't do better
            continue
        except ValueError:
            continue  # a web page
        found = _listed(data)
        if found:
            named = data.get("languages") if isinstance(data, dict) else None
            return found, [x for x in named if isinstance(x, str)] if isinstance(named, list) else []
    return {}, []


def language(sett, lang):
    """The game language in the words of this server, None = better say nothing."""
    name, known = LANGUAGES.get(lang), {x.lower(): x for x in sett.get("speech_languages") or []}
    if known:
        return known.get(lang) or known.get((name or "").lower())
    return name if "qwen" in str(sett.get("speech_model")).lower() else lang


def scene(parts, sett, lang, sizes=None):
    """[(text, voice)] -> (sound, media type). sizes = a list for the bytes of each part."""
    url, say = _address(sett) + "/audio/speech", language(sett, lang)
    sounds = []
    for text, voice in parts:
        body = {"model": sett.get("speech_model") or MODEL, "input": text.strip(" \n\"„“”»«"), "voice": voice, "response_format": "wav"}
        try:
            try:
                sounds.append(_ask(sett, url, body | ({"language": say} if say else {}), WHOLE_PART))
            except ProviderError as e:
                if not say or e.status not in (400, 422):
                    raise
                sounds.append(_ask(sett, url, body, WHOLE_PART))  # does it only mind the language?
                say = None
        except ProviderError as e:
            raise ProviderError(e.status, f"{e.detail} [{voice}]")
    if all(s[:3] == b"ID3" or s[:1] == b"\xff" and len(s) > 1 and s[1] & 0xE0 == 0xE0 for s in sounds):
        if sizes is not None:
            sizes += map(len, sounds)
        return b"".join(sounds), "audio/mpeg"
    rate, out = None, []
    for s in sounds:
        pcm, r = wav_to_pcm(s)
        rate = rate or r
        out.append((pcm if r == rate else resample(pcm, r / rate)) + bytes(2 * int(rate * PAUSE)))
    if sizes is not None:
        sizes += map(len, out)
    data = b"".join(out)
    return struct.pack("<4sI8sIHHIIHH4sI", b"RIFF", 36 + len(data), b"WAVEfmt ", 16, 1, 1, rate, rate * 2, 2, 16,
                       b"data", len(data)) + data, "audio/wav"


# --------------------------------------------------------------------------
# Sound
# --------------------------------------------------------------------------
def wav_to_pcm(data):
    """Any usual WAV -> (16 bit, one channel; rate). Python's own reader knows neither floats nor the open length of a stream."""
    kind = channels = rate = bits = 0
    at = 12
    while data[:4] == b"RIFF" and at + 8 <= len(data):
        name, size = struct.unpack_from("<4sI", data, at)
        body = data[at + 8:at + 8 + size]
        if name == b"fmt " and len(body) >= 16:
            kind, channels, rate, _, _, bits = struct.unpack_from("<HHIIHH", body)
            if kind == 0xFFFE and len(body) >= 26:
                kind = struct.unpack_from("<H", body, 24)[0]
        elif name == b"data" and channels and rate:
            body = body or data[at + 8:]
            body = body[:len(body) - len(body) % (channels * bits // 8 or 1)]
            if (kind, bits) == (1, 16):
                pcm = array.array("h", body)
            elif (kind, bits) == (1, 24):
                top = bytearray(len(body) // 3 * 2)
                top[0::2], top[1::2] = body[1::3], body[2::3]
                pcm = array.array("h", bytes(top))
            elif (kind, bits) == (1, 32):
                pcm = array.array("h", (x >> 16 for x in array.array("i", body)))
            elif (kind, bits) == (3, 32):
                pcm = array.array("h", (int(max(-1.0, min(1.0, x)) * 32767) if x == x else 0 for x in array.array("f", body)))
            else:
                break
            return pcm[::channels].tobytes(), rate
        at += 8 + size + size % 2
    raise ProviderError(502, t("speech_no_sound"))


def resample(pcm, step):
    """step = old rate / new rate."""
    a = array.array("h", pcm)
    last = len(a) - 1
    return array.array("h", (int(a[int(x)] + (a[min(last, int(x) + 1)] - a[int(x)]) * (x % 1))
                             for x in (min(last, n * step) for n in range(int(len(a) / step))))).tobytes()


# --------------------------------------------------------------------------
# Who speaks with which voice
# --------------------------------------------------------------------------
def fitting(gender, sett):
    """Voices for a character: the right gender, else one nobody has set yet, else any."""
    usable = {v: g for v, g in voices(sett).items() if g != "off"}
    if gender not in ("female", "male"):
        return sorted(usable)
    return sorted(v for v, g in usable.items() if g == gender) or sorted(v for v, g in usable.items() if g == "unknown") or sorted(usable)


def cast(chars, sett):
    """Gives everyone a voice of their own as long as there are enough, and leaves it to them when more voices come. The narrator
    chooses first. -> True if something changed and has to be saved."""
    people = sorted(((k, rec) for k, rec in chars.items() if isinstance(rec, dict)), key=lambda x: x[0] != "gm")
    fits = {k: fitting(rec.get("gender"), sett) for k, rec in people}
    taken = {rec["speech_voice"] for k, rec in people if rec.get("speech_voice") in fits[k]}
    changed = False
    for key, rec in people:
        if fits[key] and rec.get("speech_voice") not in fits[key]:
            free = [v for v in fits[key] if v not in taken] or fits[key]
            rec["speech_voice"] = free[int(hashlib.sha256(key.encode()).hexdigest()[:8], 16) % len(free)]
            taken.add(rec["speech_voice"])
            changed = True
    return changed

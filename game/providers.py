"""Free / cheap extra providers for the server.

TTS
  edge   - Microsoft Edge online voices via the `edge-tts` package. Free, no key
           (unofficial: can break if Microsoft changes the endpoint).
  azure  - Azure AI Speech REST, free tier F0 (key + region). Same neural voices as edge.
  local  - Piper voices on the device via sherpa-onnx (local_tts.py). Free, offline.
  (gemini / elevenlabs stay in server.py)

Images (cached in <save>/images/, served by server.py under /img/<id>)
  pollinations - no key needed (optional token removes the watermark / raises limits)
  cloudflare   - Workers AI FLUX.1 schnell, free daily allowance (account id + API token)
  gemini       - Gemini image model with the Gemini API key (free tier not guaranteed)

edge + local run in their own venv (<save>/tts/venv), created by voices.py: the game itself needs nothing but Python.
"""
import base64
import hashlib
import io
import json
import os
import re
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
import wave
from urllib.parse import quote, urlencode

import i18n
import rpgpaths
import world

TTS_DIR = os.path.join(rpgpaths.SAVE_DIR, "tts")
VENV_DIR = os.path.join(TTS_DIR, "venv")
IMAGE_DIR = os.path.join(rpgpaths.SAVE_DIR, "images")
IMAGE_INDEX = os.path.join(IMAGE_DIR, "index.json")
LOCAL_TTS = os.path.join(rpgpaths.RPG_ROOT, "local_tts.py")


class ProviderError(Exception):
    def __init__(self, status, detail):
        super().__init__(detail)
        self.status = status
        self.detail = detail


# German neural voices (shared by edge + azure). gender for the pools.
NEURAL_DE_VOICES = {
    "de-DE-ConradNeural": "male", "de-DE-KillianNeural": "male", "de-DE-FlorianMultilingualNeural": "male",
    "de-DE-KatjaNeural": "female", "de-DE-AmalaNeural": "female", "de-DE-SeraphinaMultilingualNeural": "female",
    "de-AT-JonasNeural": "male", "de-AT-IngridNeural": "female",
    "de-CH-JanNeural": "male", "de-CH-LeniNeural": "female",
}
# Azure has more German voices than edge; these extra ones only exist there.
AZURE_ONLY_DE_VOICES = {
    "de-DE-BerndNeural": "male", "de-DE-ChristophNeural": "male", "de-DE-KasperNeural": "male",
    "de-DE-KlausNeural": "male", "de-DE-RalfNeural": "male", "de-DE-ElkeNeural": "female",
    "de-DE-KlarissaNeural": "female", "de-DE-LouisaNeural": "female", "de-DE-MajaNeural": "female",
    "de-DE-TanjaNeural": "female",
}

IMAGE_ENGINES = ["off", "pollinations", "cloudflare", "gemini"]
GEMINI_IMAGE_MODELS = ["gemini-2.5-flash-image"]
CLOUDFLARE_IMAGE_MODELS = ["@cf/black-forest-labs/flux-1-schnell"]
DEFAULT_IMAGE_STYLE = "cyberpunk, neon noir, cinematic lighting, detailed digital art, no text"
OLD_IMAGE_STYLES = ("cyberpunk, neon noir, rain, cinematic lighting, detailed digital art, no text",)  # stored in the settings of older games: nobody has written that


EDGE_CATALOG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "edge_voices.json")
NARRATOR_VOICES = {"de": ("de-DE-ConradNeural", "de-DE-KatjaNeural"), "en": ("en-US-AndrewNeural", "en-US-AvaNeural")}


def neural_voices(engine, lang="de"):
    """Edge/Azure voices for the game language -> {voice: gender}. Unknown languages get the
    multilingual voices (they speak almost any language)."""
    if lang == "de":
        v = dict(NEURAL_DE_VOICES)
        if engine == "azure":
            v.update(AZURE_ONLY_DE_VOICES)
        return v
    try:
        with open(EDGE_CATALOG, encoding="utf-8") as f:
            cat = {k: d for k, d in json.load(f).items() if not k.startswith("_")}
    except (OSError, ValueError):
        cat = {}
    prefix = i18n.locale(lang).split("-")[0]  # "no" is stored as nb-NO
    v = {name: g for loc, d in cat.items() if loc.split("-")[0] == prefix for name, g in d.items()}
    return v or {name: g for d in cat.values() for name, g in d.items() if "Multilingual" in name}


def narrator_voice(engine, lang, gender):
    """Steady narrator voice: fixed for de/en, else the first voice of the main locale."""
    if lang in NARRATOR_VOICES:
        return NARRATOR_VOICES[lang][1 if gender == "female" else 0]
    pool = neural_voices(engine, lang)
    want = "female" if gender == "female" else "male"
    order = sorted(pool, key=lambda v: (not v.startswith(i18n.locale(lang)), v))
    return next((v for v in order if pool[v] == want), None) or (order[0] if order else None)


# ---------------------------------------------------------------------------
# venv helpers
# ---------------------------------------------------------------------------
def venv_bin(name):
    return os.path.join(VENV_DIR, "Scripts", name + ".exe") if os.name == "nt" else os.path.join(VENV_DIR, "bin", name)


def venv_ready(tool="python"):
    return os.path.exists(venv_bin(tool))


def _run(cmd, stdin=None, timeout=180):
    try:
        p = subprocess.run(cmd, input=stdin, capture_output=True, timeout=timeout)
    except FileNotFoundError:
        raise ProviderError(400, "Offline voices are not installed yet (Settings → free voices)")
    except subprocess.TimeoutExpired:
        raise ProviderError(504, f"Timeout: {os.path.basename(cmd[0])}")
    if p.returncode != 0:
        err = (p.stderr or b"").decode("utf-8", "replace").strip().splitlines()
        raise ProviderError(502, (err[-1] if err else f"exit {p.returncode}")[:300])
    return p.stdout


def pitch_hz(factor):
    """pitch factor 0.94..1.06 -> edge/azure prosody offset (+-12 Hz)."""
    return f"{int(round((float(factor or 1.0) - 1.0) * 200)):+d}Hz"


# ---------------------------------------------------------------------------
# TTS
# ---------------------------------------------------------------------------
def edge_tts(text, voice, pitch=1.0, rate=1.0):
    if not venv_ready("edge-tts"):
        raise ProviderError(400, "edge-tts is not installed yet (Settings → free voices)")
    fd, out = tempfile.mkstemp(suffix=".mp3")
    os.close(fd)
    try:
        _run([venv_bin("python"), "-m", "edge_tts", "--voice", voice, f"--pitch={pitch_hz(pitch)}",
              f"--rate={int(round((float(rate or 1.0) - 1.0) * 100)):+d}%", f"--text={text}",
              "--write-media", out], timeout=90)
        with open(out, "rb") as f:
            data = f.read()
    finally:
        os.unlink(out)
    if not data:
        raise ProviderError(502, "edge-tts returned no audio (network? service changed?)")
    return data


def _xml(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;").replace("'", "&apos;"))


AZURE_STYLES = {  # style text -> mstts:express-as style (only some voices support styles; others ignore it)
    "cheerful": ("fröhlich", "heiter", "cheerful", "amüsiert"), "angry": ("wütend", "zornig", "aggressiv", "angry"),
    "sad": ("traurig", "sad", "bedrückt"), "whispering": ("flüster", "leise", "whisper"),
    "excited": ("aufgeregt", "hektisch", "excited", "gehetzt"), "terrified": ("panisch", "ängstlich", "terrified"),
}


def _azure_voice_xml(text, voice, pitch, style, pause=False):
    inner = _xml(text)
    s = (style or "").lower()
    ms_style = next((k for k, words in AZURE_STYLES.items() if any(w in s for w in words)), None)
    if ms_style:
        inner = f'<mstts:express-as style="{ms_style}">{inner}</mstts:express-as>'
    brk = '<break time="250ms"/>' if pause else ""
    return f'<voice name="{_xml(voice)}"><prosody pitch="{pitch_hz(pitch)}">{inner}</prosody>{brk}</voice>'


def azure_tts_scene(parts, key, region, lang="de-DE"):
    """Whole scene in ONE request: SSML may switch <voice> as often as needed.
    parts: [(text, voice, pitch, style)] -> (pcm16 bytes, sample_rate)."""
    if not key or not region:
        raise ProviderError(400, "Azure key and region missing (Settings)")
    # <break> must live inside a <voice>: every voice except the last ends with the pause
    body = "".join(_azure_voice_xml(*p, pause=i < len(parts) - 1) for i, p in enumerate(parts))
    ssml = ('<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" '
            f'xmlns:mstts="https://www.w3.org/2001/mstts" xml:lang="{lang}">{body}</speak>')
    req = urllib.request.Request(
        f"https://{region.strip()}.tts.speech.microsoft.com/cognitiveservices/v1", data=ssml.encode("utf-8"),
        headers={"Ocp-Apim-Subscription-Key": key.strip(), "Content-Type": "application/ssml+xml",
                 "X-Microsoft-OutputFormat": "riff-24khz-16bit-mono-pcm", "User-Agent": "Mozilla/5.0"})
    return wav_to_pcm(_http(req, "Azure TTS"))


def wav_to_pcm(data):
    with wave.open(io.BytesIO(data)) as w:
        return w.readframes(w.getnframes()), w.getframerate()


def local_voices():
    if not venv_ready():
        return {}
    try:
        return json.loads(_run([venv_bin("python"), LOCAL_TTS, "list"], timeout=30) or b"{}")
    except (ProviderError, ValueError):
        return {}


def local_tts(segments):
    """segments: [{"text","voice","pitch","style"}] -> wav bytes (one process for the whole scene)."""
    if not venv_ready():
        raise ProviderError(400, "Offline voices are not installed yet (Settings → free voices)")
    env_req = json.dumps({"segments": segments, "pause_ms": 250}).encode("utf-8")
    return _run([venv_bin("python"), LOCAL_TTS, "synth"], stdin=env_req, timeout=900)  # Kokoro on a slowed down phone


# ---------------------------------------------------------------------------
# Images
# ---------------------------------------------------------------------------
def _http(req, label, timeout=120):
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:300]
        raise ProviderError(e.code if e.code in (400, 401, 403, 404, 429) else 502, f"{label}: HTTP {e.code} {body}")
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ProviderError(502, f"{label}: {e}")


def gen_pollinations(prompt, sett, width=768, height=512):
    seed = int(hashlib.sha1(prompt.encode()).hexdigest()[:6], 16)
    q = {"width": width, "height": height, "seed": seed, "nologo": "true"}
    headers = {"User-Agent": "Mozilla/5.0"}
    if sett.get("pollinations_token"):
        headers["Authorization"] = f"Bearer {sett['pollinations_token'].strip()}"
    url = f"https://image.pollinations.ai/prompt/{quote(prompt)}?{urlencode(q)}"
    # Without a token: about 1 image / 45 s per IP. The error says "Retry after Ns" -> wait once or twice.
    for attempt in range(3):
        try:
            return _http(urllib.request.Request(url, headers=headers), "Pollinations", timeout=150)
        except ProviderError as e:
            m = re.search(r"Retry after (\d+)\s*s", e.detail)
            if attempt == 2 or e.status not in (402, 429, 502, 503) or not m:
                raise
            time.sleep(min(60, int(m.group(1)) + 2))


def gen_cloudflare(prompt, sett, width=768, height=512):
    acct, token = (sett.get("cloudflare_account_id") or "").strip(), (sett.get("cloudflare_api_token") or "").strip()
    if not acct or not token:
        raise ProviderError(400, "Cloudflare account ID and API token missing (Settings)")
    model = sett.get("cloudflare_image_model") or CLOUDFLARE_IMAGE_MODELS[0]
    req = urllib.request.Request(
        f"https://api.cloudflare.com/client/v4/accounts/{acct}/ai/run/{model}",
        data=json.dumps({"prompt": prompt[:2000], "steps": 4}).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    res = json.loads(_http(req, "Cloudflare"))
    img = (res.get("result") or {}).get("image")
    if not img:
        raise ProviderError(502, f"Cloudflare: no picture in the answer {str(res)[:200]}")
    return base64.b64decode(img)


def gen_gemini(prompt, sett, width=768, height=512):
    key = (sett.get("gemini_api_key") or "").strip()
    if not key:
        raise ProviderError(400, "Gemini API key missing (Settings)")
    model = sett.get("gemini_image_model") or GEMINI_IMAGE_MODELS[0]
    req = urllib.request.Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        data=json.dumps({"contents": [{"parts": [{"text": prompt + (", square image" if width == height else ", wide landscape image")}]}],
                         "generationConfig": {"responseModalities": ["IMAGE"]}}).encode(),
        headers={"x-goog-api-key": key, "Content-Type": "application/json"})
    res = json.loads(_http(req, "Gemini Bild"))
    for cand in res.get("candidates") or []:
        for part in (cand.get("content") or {}).get("parts") or []:
            data = (part.get("inlineData") or part.get("inline_data") or {}).get("data")
            if data:
                return base64.b64decode(data)
    raise ProviderError(502, f"Gemini image: no picture data {str(res)[:200]}")


GENERATORS = {"pollinations": gen_pollinations, "cloudflare": gen_cloudflare, "gemini": gen_gemini}


def sniff_type(data):
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return "application/octet-stream"


KIND_SIZE = {"portrait": (512, 512), "location": (768, 512), "scene": (768, 512)}


def images_on(sett):
    return bool(sett.get("images_enabled")) and sett.get("image_engine", "off") in GENERATORS


def image_id(kind, key):
    """Stable id per subject: a character or a place is painted once and reused
    (even if the model words the description differently next time)."""
    return hashlib.sha1(f"{kind}|{key}".encode("utf-8")).hexdigest()[:16]


_index_lock = threading.RLock()  # index.json is written by request threads AND the worker


def _index():
    with _index_lock:
        return rpgpaths.load_json(IMAGE_INDEX, {}) or {}


def _update_index(iid, **fields):
    with _index_lock:
        idx = _index()
        if iid in idx:
            idx[iid].update(fields)
            rpgpaths.save_json(IMAGE_INDEX, idx)


def image_path(iid):
    return os.path.join(IMAGE_DIR, f"{iid}.img")


def address(iid, idx=None):
    """The picture's name in its URL. It contains the prompt and
    the date: a new game's "safehouse" gets a new address, or the browser would show the old picture from its cache."""
    meta = (_index() if idx is None else idx).get(iid) or {}
    return hashlib.sha1(f"{iid}|{meta.get('prompt')}|{meta.get('created')}".encode()).hexdigest()[:7]


def find_image(name):
    """Address -> id | None."""
    idx = _index()
    return name if name in idx else next((iid for iid in idx if address(iid, idx) == name), None)


def full_prompt(kind, prompt, sett):
    style = sett.get("image_style", DEFAULT_IMAGE_STYLE)
    if style in (DEFAULT_IMAGE_STYLE, *OLD_IMAGE_STYLES):  # nobody has written a style of their own: the one of the world
        style = world.current().get("picture_style") or DEFAULT_IMAGE_STYLE
    if kind == "portrait":
        prompt = f"portrait of {prompt}, head and shoulders, looking at the viewer"
    elif kind == "location":
        prompt = f"establishing shot of a place, scenery only, no people, {prompt}"
    return f"{prompt.strip()}, {style}" if style else prompt.strip()


def register(kind, key, prompt, sett, rough=None):
    """Remember what to paint for a subject -> id. Existing subjects keep their first prompt. rough = painted without knowing how
    they look: once there is a description, they are painted anew."""
    if not images_on(sett):
        raise ProviderError(400, "Pictures are off (Settings → scene pictures)")
    iid = image_id(kind, key)
    os.makedirs(IMAGE_DIR, exist_ok=True)
    with _index_lock:
        idx = _index()
        old = idx.get(iid) or {}
        if old and rough is False and old.get("prompt") != prompt and old.get("rough", len(str(old.get("prompt")).split()) < 9):
            idx.pop(iid)
            if os.path.exists(image_path(iid)):
                os.remove(image_path(iid))
        if iid not in idx or (not os.path.exists(image_path(iid)) and idx[iid].get("prompt") != prompt):
            idx[iid] = {"kind": kind, "key": key, "prompt": prompt, "created": time.strftime("%Y-%m-%dT%H:%M:%S")} | ({"rough": True} if rough else {})
            rpgpaths.save_json(IMAGE_INDEX, idx)
    return iid


def generate(iid, sett):
    """Paint one subject (called by the single worker thread) -> (bytes, mime)."""
    path = image_path(iid)
    if os.path.exists(path):
        with open(path, "rb") as f:
            data = f.read()
        return data, sniff_type(data)
    meta = _index().get(iid)
    if not meta:
        raise ProviderError(404, "Unknown picture")
    engine = sett.get("image_engine", "off")
    gen = GENERATORS.get(engine)
    if not gen:
        raise ProviderError(400, f"Picture engine '{engine}' is off or unknown")
    w, h = KIND_SIZE.get(meta.get("kind"), (768, 512))
    data = gen(full_prompt(meta.get("kind"), meta["prompt"], sett), sett, w, h)
    if sniff_type(data) == "application/octet-stream":
        raise ProviderError(502, "The provider returned no picture")
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)
    return data, sniff_type(data)


# One worker paints one picture at a time: free tiers (Pollinations: ~1 picture / 45 s)
# hate parallel requests, and every subject is painted only once anyway.
_queue = []
_queued = set()
_cv = threading.Condition()
_worker = None
_settings_loader = None  # set by server.py: returns current settings
_attempts = {}
RETRY_PAUSE = 30


def _work():
    while True:
        with _cv:
            while not _queue:
                _cv.wait()
            iid = _queue[0]
        retry = False
        try:
            generate(iid, _settings_loader() if _settings_loader else {})
            _attempts.pop(iid, None)
        except ProviderError as e:
            _update_index(iid, error=e.detail)
            # free tiers are often just busy: try again later (max 4 rounds per subject)
            _attempts[iid] = _attempts.get(iid, 0) + 1
            retry = e.status in (402, 429, 502, 503, 504) and _attempts[iid] < 4
        except Exception as e:  # keep the worker alive
            _update_index(iid, error=str(e))
        with _cv:
            _queue.pop(0)
            if retry:
                _queue.append(iid)  # back of the queue; other pictures go first
            else:
                _queued.discard(iid)
            _cv.notify_all()
        if retry:
            time.sleep(RETRY_PAUSE)


def enqueue(iid, first=False):
    """first = before the waiting ones (index 0 is being painted): a place is on the screen right now."""
    global _worker
    if os.path.exists(image_path(iid)):
        return
    if iid not in _queued:
        _attempts.pop(iid, None)  # asked again (the next page): fresh retry budget
    with _cv:
        if _worker is None:
            _worker = threading.Thread(target=_work, daemon=True)
            _worker.start()
        if iid not in _queued:
            _queued.add(iid)
            _queue.insert(1 if first and _queue else len(_queue), iid)
            _cv.notify_all()


def wait_for(iid, timeout=20.0):
    """Wait until the worker has painted iid (or gave up) -> (bytes, mime) | None."""
    end = time.time() + timeout
    with _cv:
        while iid in _queued and time.time() < end:
            _cv.wait(timeout=max(0.1, end - time.time()))
    path = image_path(iid)
    if os.path.exists(path):
        with open(path, "rb") as f:
            data = f.read()
        return data, sniff_type(data)
    return None

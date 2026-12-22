"""Offline voices on the device, German and English (Piper voices via sherpa-onnx), and Kokoro for English: nicer, but it needs
a strong device (Snapdragon 865: 1-2 seconds for one second of speech, 6-9 when Android slows the game down). Free, no API key.

Runs inside its own venv (voices.py creates it in the save folder),
called by server.py:

    <venv>/bin/python local_tts.py synth  < request.json  > audio.wav
    <venv>/bin/python local_tts.py list                     # installed voices as JSON
    <venv>/bin/python local_tts.py parts <folder> < request.json   # each segment its own <part>.wav, as soon as it is done

request.json: {"segments": [{"text": "...", "voice": "thorsten-medium", "sid": 0,
                             "speed": 1.0, "pitch": 1.0, "part": 3}], "pause_ms": 250}
Benchmark on a Galaxy S22-class phone (3 cores): ~4x faster than real time.
"""
import array
import ctypes
import importlib.util
import io
import json
import math
import operator
import os
import re
import sys
import wave

TTS_DIR = os.path.join(os.environ.get("NEON_ASH_SAVE") or os.path.join(os.path.expanduser("~"), "neon-ash-save"), "tts")
MODELS_DIR = os.path.join(TTS_DIR, "models")

# voice id -> gender, label, speakers (sid -> style keyword) ; ids match the sherpa-onnx release names
VOICES = {
    "thorsten-medium": {"gender": "male", "label": "Thorsten (m, klar)"},
    "thorsten-high": {"gender": "male", "label": "Thorsten HQ (m, langsamer)"},
    "karlsson-low": {"gender": "male", "label": "Karlsson (m, rau)"},
    "pavoque-low": {"gender": "male", "label": "Pavoque (m, tief)"},
    "thorsten_emotional-medium": {"gender": "male", "label": "Thorsten emotional (m, 8 Stimmungen)",
                                  "speakers": {0: "amüsiert", 1: "wütend", 2: "angewidert", 3: "betrunken",
                                               4: "neutral", 5: "müde", 6: "überrascht", 7: "flüsternd"}},
    "kerstin-low": {"gender": "female", "label": "Kerstin (w)"},
    "eva_k-x_low": {"gender": "female", "label": "Eva (w, leicht)"},
    "ramona-low": {"gender": "female", "label": "Ramona (w)"},
    # English (ids carry the locale)
    "en_US-ryan-medium": {"gender": "male", "label": "Ryan (m, US)"},
    "en_US-joe-medium": {"gender": "male", "label": "Joe (m, US)"},
    "en_GB-alan-medium": {"gender": "male", "label": "Alan (m, UK)"},
    "en_GB-northern_english_male-medium": {"gender": "male", "label": "Northern English (m, UK)"},
    "en_US-amy-low": {"gender": "female", "label": "Amy (f, US)"},
    "en_US-lessac-medium": {"gender": "female", "label": "Lessac (f, US)"},
    "en_US-kristin-medium": {"gender": "female", "label": "Kristin (f, US)"},
    "en_GB-jenny_dioco-medium": {"gender": "female", "label": "Jenny (f, UK)"},
}
KOKORO = "kokoro-int8-en-v0_19"  # the smallest Kokoro, 98 MB, 11 English voices; sid = place in the model's speaker_names
KOKORO_SPEAKERS = [("af", "female", "Kokoro (f, US)"), ("af_bella", "female", "Bella (f, US)"), ("af_nicole", "female", "Nicole (f, US, leise)"),
                   ("af_sarah", "female", "Sarah (f, US)"), ("af_sky", "female", "Sky (f, US)"), ("am_adam", "male", "Adam (m, US)"),
                   ("am_michael", "male", "Michael (m, US)"), ("bf_emma", "female", "Emma (f, UK)"), ("bf_isabella", "female", "Isabella (f, UK)"),
                   ("bm_george", "male", "George (m, UK)"), ("bm_lewis", "male", "Lewis (m, UK)")]
VOICES.update({f"kokoro-{n}": {"gender": g, "label": label + " Kokoro", "kokoro": sid, "family": "kokoro"}
               for sid, (n, g, label) in enumerate(KOKORO_SPEAKERS)})
KOKORO_HD = "kokoro-multi-lang-v1_0"  # the newer Kokoro, not squeezed into small numbers: 333 MB, cleaner sound; its English voices
KOKORO_HD_SPEAKERS = ("af_alloy af_aoede af_bella af_heart af_jessica af_kore af_nicole af_nova af_river af_sarah af_sky am_adam am_echo am_eric "
                      "am_fenrir am_liam am_michael am_onyx am_puck am_santa bf_alice bf_emma bf_isabella bf_lily bm_daniel bm_fable bm_george "
                      "bm_lewis").split()
VOICES.update({f"kokoro_hd-{n}": {"gender": "female" if n[1] == "f" else "male", "kokoro": sid, "family": "kokoro_hd",
                                  "label": f"{n[3:].capitalize()} ({n[1]}, {'US' if n[0] == 'a' else 'UK'}) Kokoro 1.0"}
               for sid, n in enumerate(KOKORO_HD_SPEAKERS) if n != "am_santa"})  # nobody in these worlds is Santa
KOKORO_MODELS = {"kokoro": (KOKORO, "model.int8.onnx"), "kokoro_hd": (KOKORO_HD, "model.onnx")}  # family -> folder, file


def stem(vid):
    """File stem of a voice: German ids are short ('thorsten-medium'), others carry the locale."""
    return vid if re.match(r"[a-z]{2}_[A-Z]{2}-", vid) else f"de_DE-{vid}"
STYLE_WORDS = {  # style text from the speaker tag -> emotional speaker id
    1: ("wütend", "zornig", "aggressiv", "angry", "brüllt", "schreit"),
    7: ("flüster", "leise", "whisper", "gedämpft"),
    3: ("betrunken", "lallend", "drunk"),
    5: ("müde", "erschöpft", "sleepy", "verschlafen"),
    6: ("überrascht", "erschrocken", "surprised", "hektisch"),
    0: ("amüsiert", "spöttisch", "lachend", "ironisch", "amused"),
    2: ("angewidert", "verächtlich", "disgusted"),
}


def installed():
    out = {}
    for vid, meta in VOICES.items():
        if "kokoro" in meta:
            folder, model = KOKORO_MODELS[meta["family"]]
            d = os.path.join(MODELS_DIR, folder)
            if os.path.exists(os.path.join(d, model)) and os.path.exists(os.path.join(d, "voices.bin")):
                out[vid] = dict(meta, path=d, lang="en")
            continue
        d = os.path.join(MODELS_DIR, f"vits-piper-{stem(vid)}")
        onnx = os.path.join(d, f"{stem(vid)}.onnx")
        if os.path.exists(onnx):
            out[vid] = dict(meta, path=d, lang=stem(vid)[:2], family="piper")
    return out


def style_sid(voice, style):
    if not VOICES.get(voice, {}).get("speakers") or not style:
        return 4 if VOICES.get(voice, {}).get("speakers") else 0
    s = style.lower()
    for sid, words in STYLE_WORDS.items():
        if any(w in s for w in words):
            return sid
    return 4


_engines = {}
OUT_RATE, KOKORO_RATE = 22050, 24000


def library():
    """sherpa_onnx. Its Termux package looks for its own libonnxruntime.so only in the system's Python, never in this environment:
    loaded beforehand, it is found."""
    found = importlib.util.find_spec("sherpa_onnx")
    own = os.path.join(os.path.dirname(found.origin), "lib", "libonnxruntime.so") if found and found.origin else ""
    if os.path.exists(own):
        try:
            ctypes.CDLL(own, mode=ctypes.RTLD_GLOBAL)
        except OSError:
            pass  # the import says what is wrong
    import sherpa_onnx
    return sherpa_onnx


def engine(voice):
    sherpa_onnx = library()
    kokoro = "kokoro" in VOICES[voice]
    name, file = KOKORO_MODELS[VOICES[voice]["family"]] if kokoro else (voice, "")  # all voices of a Kokoro are one model
    if name not in _engines:
        d = installed()[voice]["path"]
        if kokoro:
            words = os.path.join(d, "lexicon-us-en.txt")
            more = {"lexicon": words} if os.path.exists(words) else {}  # the newer one wants to know the language
            model = sherpa_onnx.OfflineTtsModelConfig(kokoro=sherpa_onnx.OfflineTtsKokoroModelConfig(
                model=os.path.join(d, file), **more, voices=os.path.join(d, "voices.bin"), tokens=os.path.join(d, "tokens.txt"),
                data_dir=os.path.join(d, "espeak-ng-data")), num_threads=min(3, os.cpu_count() or 1))
        else:
            model = sherpa_onnx.OfflineTtsModelConfig(vits=sherpa_onnx.OfflineTtsVitsModelConfig(
                model=os.path.join(d, f"{stem(voice)}.onnx"), tokens=os.path.join(d, "tokens.txt"),
                data_dir=os.path.join(d, "espeak-ng-data")), num_threads=min(3, os.cpu_count() or 1))
        _engines[name] = sherpa_onnx.OfflineTts(sherpa_onnx.OfflineTtsConfig(model=model))
    return _engines[name]


def resample(samples, factor, half=16, phases=256):
    """Another sample rate or a tiny pitch nudge (also shifts tempo slightly). A windowed sinc: straight lines between the samples
    are much faster to write down, but they add a tinny noise to the high tones (9 dB below an 8 kHz tone, this: 53 dB)."""
    if not samples or abs(factor - 1.0) < 0.005:  # no samples: a line without anything to say
        return samples
    cut, table = 0.97 * min(1.0, 1 / factor), []
    for p in range(phases):  # the weights of the samples around a point, for each place it can have between two of them
        row = []
        for k in range(1 - half, half + 1):
            x = k - p / phases
            tone = math.sin(math.pi * cut * x) / (math.pi * x) if x else cut
            row.append(tone * (0.5 + 0.5 * math.cos(math.pi * x / half)))
        table.append([w / sum(row) for w in row])
    wide, res = [0.0] * half + list(samples) + [0.0] * (half + 2), []
    for i in range(max(1, int(len(samples) / factor))):
        j, p = divmod(round(i * factor * phases), phases)
        res.append(sum(map(operator.mul, table[p], wide[j + 1:j + 1 + 2 * half])))
    return res


def voice_of(seg, have):
    return seg.get("voice") if seg.get("voice") in have else next(iter(have))


def rate_of(segments, have):
    """The rate of a recording: Kokoro's own if it speaks in it, so its sound stays as it is."""
    return KOKORO_RATE if any("kokoro" in VOICES[voice_of(s, have)] for s in segments) else OUT_RATE


def speak(seg, have, rate):
    """One segment -> 16-bit samples at this rate."""
    voice, text = voice_of(seg, have), seg["text"]
    if "kokoro" in VOICES[voice]:
        text = re.sub(r'["“”„«»]', "", text)  # the small one makes a loud noise out of a closing quotation mark
    sid = seg.get("sid")
    if sid is None:
        sid = VOICES[voice]["kokoro"] if "kokoro" in VOICES[voice] else style_sid(voice, seg.get("style", ""))
    audio = engine(voice).generate(text, sid=int(sid), speed=float(seg.get("speed", 1.0)))
    pitch = max(0.94, min(1.06, float(seg.get("pitch", 1.0))))
    samples = resample(list(audio.samples), pitch * audio.sample_rate / rate)  # voices differ (16, 22.05, 24 kHz)
    return array.array("h", (max(-32768, min(32767, int(x * 32767))) for x in samples))


def wav(pcm, rate):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())
    return buf.getvalue()


def need():
    have = installed()
    if not have:
        raise SystemExit("No offline voices installed (voices.py).")
    return have


def synth(req):
    have, pcm = need(), array.array("h")
    rate = rate_of(req.get("segments", []), have)
    for seg in req.get("segments", []):
        pcm.extend(speak(seg, have, rate))
        pcm.extend([0] * int(rate * req.get("pause_ms", 250) / 1000))
    return wav(pcm, rate)


def parts(req, folder):
    """Line by line: every segment becomes <part>.wav, in order, each as soon as it is done (written under another name first, so a
    file that is there is whole). 'done' at the end, 'error' with the reason if one fails."""
    try:
        have = need()
        for seg in req.get("segments", []):
            path, rate = os.path.join(folder, f"{int(seg['part'])}.wav"), rate_of([seg], have)
            with open(path + ".new", "wb") as f:
                f.write(wav(speak(seg, have, rate), rate))
            os.replace(path + ".new", path)
    except BaseException as e:  # SystemExit too: the page must learn why it stays silent
        with open(os.path.join(folder, "error"), "w", encoding="utf-8") as f:
            f.write(str(e) or type(e).__name__)
        raise
    with open(os.path.join(folder, "done"), "w") as f:
        f.write("ok")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "list":
        print(json.dumps({k: {kk: vv for kk, vv in v.items() if kk != "path"} for k, v in installed().items()}))
    elif cmd == "synth":
        sys.stdout.buffer.write(synth(json.load(sys.stdin)))
    elif cmd == "parts" and len(sys.argv) > 2:
        parts(json.load(sys.stdin), sys.argv[2])
    else:
        print(__doc__)

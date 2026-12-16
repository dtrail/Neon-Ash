"""Offline voices on the device, German and English (Piper voices via sherpa-onnx). Free, no API key.

Runs inside its own venv (voices.py creates it in the save folder),
called by server.py:

    <venv>/bin/python local_tts.py synth  < request.json  > audio.wav
    <venv>/bin/python local_tts.py list                     # installed voices as JSON

request.json: {"segments": [{"text": "...", "voice": "thorsten-medium", "sid": 0,
                             "speed": 1.0, "pitch": 1.0}], "pause_ms": 250}
Benchmark on a Galaxy S22-class phone (3 cores): ~4x faster than real time.
"""
import array
import io
import json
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
        d = os.path.join(MODELS_DIR, f"vits-piper-{stem(vid)}")
        onnx = os.path.join(d, f"{stem(vid)}.onnx")
        if os.path.exists(onnx):
            out[vid] = dict(meta, path=d, lang=stem(vid)[:2])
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
OUT_RATE = 22050


def engine(voice):
    import sherpa_onnx
    if voice not in _engines:
        d = installed()[voice]["path"]
        cfg = sherpa_onnx.OfflineTtsConfig(model=sherpa_onnx.OfflineTtsModelConfig(
            vits=sherpa_onnx.OfflineTtsVitsModelConfig(
                model=os.path.join(d, f"{stem(voice)}.onnx"), tokens=os.path.join(d, "tokens.txt"),
                data_dir=os.path.join(d, "espeak-ng-data")),
            num_threads=min(3, os.cpu_count() or 1)))
        _engines[voice] = sherpa_onnx.OfflineTts(cfg)
    return _engines[voice]


def resample(samples, factor):
    """Tiny pitch nudge (also shifts tempo slightly) - same idea as server.pitch_shift_pcm16."""
    if not samples or abs(factor - 1.0) < 0.005:  # no samples: a line without anything to say
        return samples
    n = len(samples)
    out_len = max(1, int(n / factor))
    res = []
    for i in range(out_len):
        src = i * factor
        j = int(src)
        if j >= n - 1:
            res.append(samples[-1])
        else:
            frac = src - j
            res.append(samples[j] * (1 - frac) + samples[j + 1] * frac)
    return res


def synth(req):
    have = installed()
    if not have:
        raise SystemExit("No offline voices installed (voices.py).")
    pcm = array.array("h")
    rate = OUT_RATE  # voices differ (low = 16 kHz, medium = 22.05 kHz): everything is resampled to this
    for seg in req.get("segments", []):
        voice = seg.get("voice") if seg.get("voice") in have else next(iter(have))
        sid = seg.get("sid")
        if sid is None:
            sid = style_sid(voice, seg.get("style", ""))
        audio = engine(voice).generate(seg["text"], sid=int(sid), speed=float(seg.get("speed", 1.0)))
        pitch = max(0.94, min(1.06, float(seg.get("pitch", 1.0))))
        samples = resample(list(audio.samples), pitch * audio.sample_rate / OUT_RATE)
        pcm.extend(max(-32768, min(32767, int(x * 32767))) for x in samples)
        pcm.extend([0] * int(rate * req.get("pause_ms", 250) / 1000))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())
    return buf.getvalue()


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "list":
        print(json.dumps({k: {kk: vv for kk, vv in v.items() if kk != "path"} for k, v in installed().items()}))
    elif cmd == "synth":
        sys.stdout.buffer.write(synth(json.load(sys.stdin)))
    else:
        print(__doc__)

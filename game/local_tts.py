"""Offline voices on the device, German and English (Piper voices via sherpa-onnx), and Kokoro for English: nicer, but it needs
a strong device (on a mid-range phone one second of speech takes 2-10 seconds). Free, no API key.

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
KOKORO = "kokoro-int8-en-v0_19"  # the smallest Kokoro, 98 MB, 11 English voices; sid = place in the model's speaker_names
KOKORO_SPEAKERS = [("af", "female", "Kokoro (f, US)"), ("af_bella", "female", "Bella (f, US)"), ("af_nicole", "female", "Nicole (f, US, leise)"),
                   ("af_sarah", "female", "Sarah (f, US)"), ("af_sky", "female", "Sky (f, US)"), ("am_adam", "male", "Adam (m, US)"),
                   ("am_michael", "male", "Michael (m, US)"), ("bf_emma", "female", "Emma (f, UK)"), ("bf_isabella", "female", "Isabella (f, UK)"),
                   ("bm_george", "male", "George (m, UK)"), ("bm_lewis", "male", "Lewis (m, UK)")]
VOICES.update({f"kokoro-{n}": {"gender": g, "label": label + " Kokoro", "kokoro": sid, "family": "kokoro"}
               for sid, (n, g, label) in enumerate(KOKORO_SPEAKERS)})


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
            d = os.path.join(MODELS_DIR, KOKORO)
            if os.path.exists(os.path.join(d, "model.int8.onnx")) and os.path.exists(os.path.join(d, "voices.bin")):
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
OUT_RATE = 22050


def engine(voice):
    import sherpa_onnx
    kokoro = "kokoro" in VOICES[voice]
    name = KOKORO if kokoro else voice  # all Kokoro voices are one model
    if name not in _engines:
        d = installed()[voice]["path"]
        if kokoro:
            model = sherpa_onnx.OfflineTtsModelConfig(kokoro=sherpa_onnx.OfflineTtsKokoroModelConfig(
                model=os.path.join(d, "model.int8.onnx"), voices=os.path.join(d, "voices.bin"), tokens=os.path.join(d, "tokens.txt"),
                data_dir=os.path.join(d, "espeak-ng-data")), num_threads=min(3, os.cpu_count() or 1))
        else:
            model = sherpa_onnx.OfflineTtsModelConfig(vits=sherpa_onnx.OfflineTtsVitsModelConfig(
                model=os.path.join(d, f"{stem(voice)}.onnx"), tokens=os.path.join(d, "tokens.txt"),
                data_dir=os.path.join(d, "espeak-ng-data")), num_threads=min(3, os.cpu_count() or 1))
        _engines[name] = sherpa_onnx.OfflineTts(sherpa_onnx.OfflineTtsConfig(model=model))
    return _engines[name]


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


def speak(seg, have):
    """One segment -> 16-bit samples at OUT_RATE."""
    voice = seg.get("voice") if seg.get("voice") in have else next(iter(have))
    sid = seg.get("sid")
    if sid is None:
        sid = VOICES[voice]["kokoro"] if "kokoro" in VOICES[voice] else style_sid(voice, seg.get("style", ""))
    audio = engine(voice).generate(seg["text"], sid=int(sid), speed=float(seg.get("speed", 1.0)))
    pitch = max(0.94, min(1.06, float(seg.get("pitch", 1.0))))
    samples = resample(list(audio.samples), pitch * audio.sample_rate / OUT_RATE)  # voices differ (16, 22.05, 24 kHz)
    return array.array("h", (max(-32768, min(32767, int(x * 32767))) for x in samples))


def wav(pcm):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(OUT_RATE)
        w.writeframes(pcm.tobytes())
    return buf.getvalue()


def need():
    have = installed()
    if not have:
        raise SystemExit("No offline voices installed (voices.py).")
    return have


def synth(req):
    have, pcm = need(), array.array("h")
    for seg in req.get("segments", []):
        pcm.extend(speak(seg, have))
        pcm.extend([0] * int(OUT_RATE * req.get("pause_ms", 250) / 1000))
    return wav(pcm)


def parts(req, folder):
    """Line by line: every segment becomes <part>.wav, in order, each as soon as it is done (written under another name first, so a
    file that is there is whole). 'done' at the end, 'error' with the reason if one fails."""
    try:
        have = need()
        for seg in req.get("segments", []):
            path = os.path.join(folder, f"{int(seg['part'])}.wav")
            with open(path + ".new", "wb") as f:
                f.write(wav(speak(seg, have)))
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

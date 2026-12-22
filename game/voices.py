"""Sets up the free voices, on every system: an environment of its own in the save folder with edge-tts (Microsoft's voices, free,
online) and sherpa-onnx with two offline voices. The page starts this (Settings → free voices); by hand:

    python3 game/voices.py                      two offline voices in the language of the game
    python3 game/voices.py en                   the English pair (de: the German one)
    python3 game/voices.py thorsten_emotional-medium en_GB-alan-medium      single voices, names in local_tts.py
    python3 game/voices.py kokoro               Kokoro, 11 English voices (98 MB): nicer, but slow on weaker phones
    python3 game/voices.py kokoro_hd            the larger, newer Kokoro, 27 English voices (333 MB): cleaner sound

Each part is optional: where one cannot be installed (no sherpa-onnx for this system, say), the other one still works.
"""
import os
import shutil
import subprocess
import sys
import tarfile
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import i18n  # noqa: E402
import local_tts  # noqa: E402
import providers  # noqa: E402

PAIRS = {"de": ["thorsten-medium", "kerstin-low"], "en": ["en_US-ryan-medium", "en_US-amy-low"]}
SOURCE = "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/{}.tar.bz2"
PACKAGES = ("edge-tts", "sherpa-onnx<2")  # sherpa-onnx 2.x needs extra settings for these voices


def say(text):
    print(text, flush=True)


def run(*cmd):
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", stdin=subprocess.DEVNULL)
    if p.returncode:
        say("   " + (p.stdout.strip().splitlines() or ["?"])[-1][:300])
    return p.returncode == 0


def environment():
    """The environment with pip -> its Python | None."""
    python = providers.venv_bin("python")
    if os.path.exists(python) and run(python, "-m", "pip", "--version"):
        return python
    say("Creating an environment for the voices …")
    os.makedirs(providers.TTS_DIR, exist_ok=True)
    if run(sys.executable, "-m", "venv", "--clear", providers.VENV_DIR):
        return python
    say("FAILED: Python's venv is missing. Debian/Ubuntu: apt install python3-venv. Then start this again.")
    return None


def download(voice):
    kokoro = voice in local_tts.KOKORO_MODELS
    folder, model = local_tts.KOKORO_MODELS[voice] if kokoro else (f"vits-piper-{local_tts.stem(voice)}", f"{local_tts.stem(voice)}.onnx")
    place = os.path.join(local_tts.MODELS_DIR, folder)
    if os.path.exists(os.path.join(place, model)):
        return say(f"{voice}: already there")
    say(f"Downloading Kokoro ({333 if voice == 'kokoro_hd' else 98} MB) …" if kokoro else f"Downloading the voice {voice} (20-80 MB) …")
    fresh = os.path.join(local_tts.MODELS_DIR, f".new-{os.getpid()}")
    shutil.rmtree(fresh, ignore_errors=True)
    os.makedirs(fresh)
    try:
        packed = os.path.join(fresh, "voice.tar.bz2")
        with urllib.request.urlopen(SOURCE.format(folder), timeout=60) as r, open(packed, "wb") as f:
            shutil.copyfileobj(r, f)
        with tarfile.open(packed, "r:bz2") as t:
            for m in t.getmembers():
                if m.name.startswith(("/", "\\")) or ".." in m.name.replace("\\", "/").split("/") or not (m.isfile() or m.isdir()):
                    raise ValueError(f"unsafe path in the archive: {m.name}")
            t.extractall(fresh)
        shutil.rmtree(place, ignore_errors=True)
        os.replace(os.path.join(fresh, folder), place)  # only a complete voice gets its final name
        say(f"{voice}: ready" + (" (on weaker phones: Settings → read line by line)" if kokoro else ""))
    except (OSError, ValueError, tarfile.TarError) as e:
        say(f"FAILED: {voice}: {e}")
    finally:
        shutil.rmtree(fresh, ignore_errors=True)


def main(args):
    python = environment()
    if not python:
        return 1
    ready = []
    for package in PACKAGES:
        say(f"Installing {package} …")
        if run(python, "-m", "pip", "install", "-q", "--upgrade", package):
            ready.append(package)
        else:
            say(f"FAILED: {package} cannot be installed here.")
    if PACKAGES[1] in ready:
        for voice in [v for a in args or [i18n.current() or i18n.DEFAULT] for v in PAIRS.get(a, [a] if a in local_tts.VOICES or a in local_tts.KOKORO_MODELS else [])]:
            download(voice)
    say("Done." if ready else "Nothing could be installed. Gemini, ElevenLabs and Azure need no installation.")
    return 0 if ready else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

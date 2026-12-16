"""The game master: one request to a language model per turn, the scripts do the rest.

`engine.py act` (where things stand, the roll of a button) -> one request with exactly this -> `turn.py` with the answer. The
model types the scene and nothing else. Every request carries all facts from the save and nothing from earlier requests, so a
long game costs no more than a short one, and the model or the provider can change in the middle of it.

Any provider with an OpenAI-compatible address works (settings.json: gm_models, the first one that answers is used).
"""
import http.client
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hud  # noqa: E402
import i18n  # noqa: E402
import rpgpaths  # noqa: E402
import scene_tags  # noqa: E402
import turn as turn_py  # noqa: E402

PROVIDERS = [  # name, address, where to get a key
    ("OpenRouter", "https://openrouter.ai/api/v1", "https://openrouter.ai/settings/keys"),
    ("Google Gemini", "https://generativelanguage.googleapis.com/v1beta/openai", "https://aistudio.google.com/apikey"),
    ("Groq", "https://api.groq.com/openai/v1", "https://console.groq.com/keys"),
    ("Mistral", "https://api.mistral.ai/v1", "https://console.mistral.ai/api-keys"),
    ("Cerebras", "https://api.cerebras.ai/v1", "https://cloud.cerebras.ai"),
    ("NVIDIA", "https://integrate.api.nvidia.com/v1", "https://build.nvidia.com/settings/api-keys"),
    ("DeepSeek", "https://api.deepseek.com", "https://platform.deepseek.com/api_keys"),
    ("OpenAI", "https://api.openai.com/v1", "https://platform.openai.com/api-keys"),
    ("Ollama", "http://127.0.0.1:11434/v1", ""),
]
GEMINI_HOST = "generativelanguage.googleapis.com"
PROMPT = os.path.join(rpgpaths.RPG_ROOT, "prompts", "gm.txt")
MAX_TOKENS = 4000
SILENCE, FIRST_WORD, WHOLE_ANSWER = 60, 90, 240  # seconds until the next connection gets its chance
t = i18n.t


class GMError(Exception):
    """What went wrong, as a text for the player."""


class Stopped(Exception):
    """The player pressed stop."""


# --------------------------------------------------------------------------
# Connections
# --------------------------------------------------------------------------
def clean_url(url):
    """'openrouter.ai/api/v1/chat/completions' -> 'https://openrouter.ai/api/v1', '' if it is no web address."""
    url = re.sub(r"(/chat/completions|/models)?/*$", "", str(url or "").strip())
    if url and "://" not in url:
        url = "https://" + url
    parts = urlsplit(url)
    return url if parts.scheme in ("http", "https") and parts.hostname else ""


def connections(sett):
    """The usable entries of the settings. Gemini takes the key of the voices if it has none of its own."""
    out = []
    for c in sett.get("gm_models") or []:
        if isinstance(c, dict) and c.get("url") and c.get("model"):
            key = c.get("key") or (sett.get("gemini_api_key") if urlsplit(c["url"]).hostname == GEMINI_HOST else "")
            out.append(c | {"key": key or ""})
    return out


def merged(new, old):
    """The list from the settings page. Keys never go to the page, so an empty one means: keep the stored key, but only
    for the same address (a key must never reach another provider)."""
    known, out = {c.get("id"): c for c in old or [] if isinstance(c, dict)}, []
    for n, c in enumerate(x for x in new or [] if isinstance(x, dict)):
        url, before = clean_url(c.get("url")), known.get(c.get("id")) or {}
        key = str(c.get("key") or "").strip()
        if not key and urlsplit(url).netloc == urlsplit(before.get("url") or "").netloc:
            key = before.get("key") or ""
        if url:
            out.append({"id": str(c.get("id") or f"{int(time.time() * 1000)}{n}"), "url": url,
                        "model": str(c.get("model") or "").strip(), "key": key})
    return out


def public(sett):
    """The connections for the settings page, without the keys."""
    usable = {c["id"]: bool(c["key"]) for c in connections(sett) if c.get("id")}
    return [{"id": c.get("id"), "url": c.get("url"), "model": c.get("model"), "stored": bool(c.get("key")) or usable.get(c.get("id"), False)}
            for c in sett.get("gm_models") or [] if isinstance(c, dict)]


def _request(conn, path, body=None):
    headers = {"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"}  # some providers refuse Python's own name
    if conn.get("key"):
        headers["Authorization"] = f"Bearer {conn['key']}"
    return urllib.request.Request(conn["url"] + path, data=json.dumps(body).encode() if body is not None else None, headers=headers)


def _reason(raw):
    """The provider's own words from an error answer."""
    try:
        data = json.loads(raw)
        data = data[0] if isinstance(data, list) and data else data
        err = data.get("error", data.get("detail", data.get("message", ""))) if isinstance(data, dict) else data
        meta = err.get("metadata") if isinstance(err, dict) and isinstance(err.get("metadata"), dict) else {}
        text = meta.get("raw") or (err.get("message") if isinstance(err, dict) else err)
    except (ValueError, AttributeError):
        text = re.sub(r"<[^>]+>", " ", raw)
    return " ".join(str(text or "").split())[:200]


def _failed(conn, code, reason):
    kind = {401: "key", 403: "key", 402: "limit", 404: "model", 429: "limit"}.get(code, "away")
    reason = reason.replace(conn["key"], "…") if conn.get("key") else reason
    return GMError(f"{conn['model']}: {t('gm_err_' + kind)} ({code}{': ' + reason if reason else ''})")


def models(conn):
    """What the provider offers for this key."""
    try:
        with urllib.request.urlopen(_request(conn, "/models"), timeout=20) as r:
            data = json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise _failed(conn | {"model": urlsplit(conn["url"]).hostname}, e.code, _reason(e.read().decode("utf-8", "replace")))
    except (OSError, ValueError) as e:
        raise GMError(f"{urlsplit(conn['url']).hostname}: {t('gm_err_away')} ({e})")
    found = data.get("data") if isinstance(data, dict) else data
    return sorted({str(m["id"]).removeprefix("models/") for m in found or [] if isinstance(m, dict) and m.get("id")})


_fits = {}  # (address, model) -> which of the extras it accepts, learned from its first answer


def extras(url):
    """Thinking costs the player waiting time and the scripts have done it already: off, else as little as possible, else
    nothing of it, for providers that refuse a field they do not know."""
    off, low = ({"reasoning": {"enabled": False}}, {"reasoning": {"effort": "low"}}) if (
        urlsplit(url).hostname or "").endswith("openrouter.ai") else ({"reasoning_effort": "none"}, {"reasoning_effort": "low"})
    size = {"max_tokens": MAX_TOKENS}
    return [size | off, size | low, size, {}]


def _open(conn, messages):
    tries, key = extras(conn["url"]), (conn["url"], conn["model"])
    for n in range(_fits.get(key, 0), len(tries)):
        try:
            r = urllib.request.urlopen(_request(conn, "/chat/completions", {
                "model": conn["model"], "messages": messages, "stream": True} | tries[n]), timeout=SILENCE)
            _fits[key] = n
            return r
        except urllib.error.HTTPError as e:
            reason = _reason(e.read().decode("utf-8", "replace"))
            if e.code not in (400, 422) or n == len(tries) - 1:
                raise _failed(conn, e.code, reason)
        except OSError as e:
            raise GMError(f"{conn['model']}: {t('gm_err_away')} ({getattr(e, 'reason', e)})")


def _words(data, conn):
    """The new text in one piece of the answer ('' while the model thinks)."""
    if isinstance(data, dict) and data.get("error"):
        err = data["error"]
        raise _failed(conn, err.get("code") if isinstance(err, dict) else "", _reason(json.dumps(data)))
    choice = (data.get("choices") or [{}])[0] if isinstance(data, dict) else {}
    text = (choice.get("delta") or choice.get("message") or {}).get("content")
    if isinstance(text, list):
        text = "".join(str(x.get("text") or "") for x in text if isinstance(x, dict))
    return text or ""


def ask(conn, messages, stopped=lambda: False):
    """The model's answer, piece by piece; '' = still thinking."""
    start, wrote, ended = time.monotonic(), False, False
    try:
        with _open(conn, messages) as r:
            if "json" in (r.headers.get("Content-Type") or ""):  # the provider does not stream
                yield _words(json.loads(r.read()), conn)
                return
            for line in r:
                if stopped():
                    raise Stopped()
                if time.monotonic() - start > (WHOLE_ANSWER if wrote else FIRST_WORD):
                    raise GMError(f"{conn['model']}: {t('gm_err_slow')}")
                line = line.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                if line[5:].strip() == "[DONE]":
                    ended = True
                    break
                try:
                    data = json.loads(line[5:])
                except ValueError:
                    continue
                piece = _words(data, conn)
                ended = ended or bool((data.get("choices") or [{}])[0].get("finish_reason"))
                wrote = wrote or bool(piece)
                yield piece
        if not ended:  # the line broke: half a scene would be saved and read aloud
            raise GMError(f"{conn['model']}: {t('gm_err_away')}")
    except (OSError, ValueError, http.client.HTTPException) as e:
        raise GMError(f"{conn['model']}: {t('gm_err_away')} ({e})")


# --------------------------------------------------------------------------
# What the model writes
# --------------------------------------------------------------------------
THINK = re.compile(r"<(think|thinking|thought)>.*?(?:</\1>|\Z)", re.S | re.I)
WRAPPER = re.compile(r"\s*```.*")
ROLL = re.compile(r"[\W_]*(?:ROLL|PROBE|CHECK)[\W_]*:\s*(.+)", re.I)


def answer(raw):
    """Without thoughts and without the wrapping some models put around it ("Here is the scene:", ```)."""
    text = "\n".join(ln for ln in THINK.sub("", raw).splitlines() if not WRAPPER.fullmatch(ln)).strip()
    return re.sub(r"\A[^\[\n]{0,160}[:!.]\s*\n\s*(?=\[)", "", text)


def visible(raw):
    """The scene as far as it is written. The last line waits while it could still become ACTIONS: or a speaker's tag."""
    head, _, last = answer(raw).rpartition("\n")
    if re.fullmatch(r"[\W_]*[A-Z]{0,12}[\W_]*", last) or last.startswith("[") and "]" not in last:
        last = ""
    return turn_py.parse(f"{head}\n{last}")[0]


def wanted_roll(raw, finished=False):
    """'ROLL: Hacking 15' as the first line -> 'Hacking 15', else None."""
    first, rest, _ = answer(raw).partition("\n")
    m = ROLL.fullmatch(first.strip())
    return m[1].strip(" .*_`[]") if m and (rest or finished or raw.endswith("\n")) else None


def messages(brief, may_roll, first):
    import engine
    lines, meaning = engine.scene_format()
    task = ""
    if first:
        task = "This is the FIRST scene of a new game: a calm arrival and one quiet hook.\n\n"
    elif "ROLLED for this action" in brief:
        task = "Tell exactly the outcome that was ROLLED.\n\n"
    elif may_roll:
        task = ("FIRST decide: could this action fail (hack, sneak, fight, flee, climb, lie, search under pressure, leave or travel while "
                "someone threatens or hunts the player)? Then answer ONLY with this one line, the script rolls and asks you again:\n"
                "ROLL: <skill> <DV>      (in a fight: ROLL: attack <DV>)\nNothing at risk: write the scene.\n\n")
    with open(PROMPT, encoding="utf-8") as f:
        return [{"role": "system", "content": f.read()},
                {"role": "user", "content": f"{brief.strip()}\n\n{task}Your whole answer is the next scene, in these lines:\n{lines}\n\n{meaning}"}]


# --------------------------------------------------------------------------
# The game's scripts
# --------------------------------------------------------------------------
def script(name, *args, text=None, timeout=60):
    """Runs engine.py or turn.py as a program of its own, never through a shell -> its output. If one of them breaks, the server
    goes on, and the player gets the last line of it."""
    try:
        p = subprocess.run([sys.executable, os.path.join(rpgpaths.RPG_ROOT, name), *args], input=text, text=True, timeout=timeout,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", errors="replace",
                           env=os.environ | {"PYTHONUTF8": "1"}, **({} if text is not None else {"stdin": subprocess.DEVNULL}))
    except (OSError, subprocess.TimeoutExpired) as e:
        raise GMError(t("gm_err_script", err=e))
    if p.returncode not in (0, 2):
        print(p.stdout, file=sys.stderr)
        raise GMError(t("gm_err_script", err=p.stdout.strip().splitlines()[-1][:200] if p.stdout.strip() else name))
    return p.stdout


# --------------------------------------------------------------------------
# A turn
# --------------------------------------------------------------------------
class Turn:
    """One turn: what the page shows while it runs. It goes on when the page is closed or the phone sleeps."""

    def __init__(self, action):
        self.id, self.action = f"{time.time_ns()}", action
        self.rev, self.step, self.raw, self.error, self.note, self.done, self.stopped = 0, "start", "", "", "", False, False
        self.rolls = []

    def show(self, **now):
        self.__dict__.update(now)
        self.rev += 1

    def state(self):
        story = hud.vn_blocks(visible(self.raw), narrator="") if self.raw and self.step in ("write", "save") else []
        return {"id": self.id, "rev": self.rev, "action": self.action, "step": self.step, "error": self.error, "note": self.note,
                "done": self.done, "ui": hud.roll_cards(self.rolls) + story}  # the dice have fallen before the story goes on


_lock = threading.Lock()
current = None


def busy():
    return current is not None and not current.done


def start(args, sett, background=True):
    """args = words after `engine.py act`. One turn at a time."""
    global current
    with _lock:
        if busy():
            raise GMError(t("gm_busy"))
        if not connections(sett):
            raise GMError(t("gm_none"))
        shown = [a for a in args if a not in ("--pick", "--use")]
        current = Turn(" ".join(shown))
    if background:
        threading.Thread(target=_run, args=(current, args, sett), daemon=True).start()
    else:
        _run(current, args, sett)
    return current


def stop():
    if busy():
        current.stopped = True
        current.show(done=True, step="stopped")


def _run(turn, args, sett):
    try:
        play(turn, args, sett)
        turn.show(step="done", done=True, note="")
    except Stopped:
        pass
    except GMError as e:
        if not turn.stopped:
            turn.show(error=str(e), done=True)
    except Exception as e:  # whatever it is, the player must get the buttons back
        print(f"gm.py: {type(e).__name__}: {e}", file=sys.stderr)
        if not turn.stopped:
            turn.show(error=t("gm_err_script", err=f"{type(e).__name__}: {e}"), done=True)


def open_turn(args):
    """`engine.py act` -> (what it says, may the model ask for a roll). Tried again after a failed request, the same action gets
    the same facts and above all the same roll."""
    before = rpgpaths.load_dict(rpgpaths.OPEN_TURN_PATH)
    if before.get("asked") == args and before.get("brief"):
        return before["brief"]
    out = script("engine.py", "act", *args)
    now = rpgpaths.load_dict(rpgpaths.OPEN_TURN_PATH)
    if "PLAYER ACTION:" not in out or not now:
        raise GMError(t("gm_err_script", err=" ".join(out.split())[:200]))
    rpgpaths.save_json(rpgpaths.OPEN_TURN_PATH, now | {"asked": args, "brief": out})
    return out


def write(turn, conn, brief, may_roll, first):
    """One connection writes the scene -> its text. At most one roll, then one more request."""
    while True:
        turn.show(step="think", raw="", rolls=rpgpaths.load_dict(rpgpaths.OPEN_TURN_PATH).get("rolls") or [])
        shown, talk = 0.0, messages(brief, may_roll, first)
        for piece in ask(conn, talk, lambda: turn.stopped):
            turn.raw += piece
            if may_roll and wanted_roll(turn.raw):
                break
            if time.monotonic() - shown > 0.12 and visible(turn.raw) and not (may_roll and ROLL.match(answer(turn.raw))):
                shown = time.monotonic()
                turn.show(step="write")
        if turn.stopped:
            raise Stopped()
        roll = wanted_roll(turn.raw, True)
        if roll and may_roll:
            turn.show(step="roll", raw="")
            result = script("engine.py", "try", roll).strip()
            if result.startswith("ROLLED"):
                brief = f"{brief.strip()}\n{result}"
                now = rpgpaths.load_dict(rpgpaths.OPEN_TURN_PATH)
                rpgpaths.save_json(rpgpaths.OPEN_TURN_PATH, now | {"brief": brief})
            may_roll = False
            continue
        text = answer(turn.raw)
        scene, opts = turn_py.parse(text)
        told = str(rpgpaths.load_dict(rpgpaths.LATEST_SCENE_PATH).get("text") or "")
        if roll or len(scene) < 60 or "[" not in scene and not opts["ACTIONS"] or told and turn_py.corrected(told, scene_tags.normalize_scene(scene), 0.85):
            raise GMError(f"{conn['model']}: {t('gm_err_empty')}")  # nothing, small talk or the last scene once more
        if not opts["ACTIONS"]:
            text += "\n" + only(conn, talk, text, "ACTIONS", "The line with the player's options is missing. Answer ONLY with it: ACTIONS: … | … | …",
                                lambda: turn.stopped)
        return text, talk


def only(conn, talk, text, key, wish, stopped):
    """One line the answer lacks, asked for once -> "KEY: …" or "". A scene without it is still a scene."""
    try:
        got = answer("".join(ask(conn, talk + [{"role": "assistant", "content": text}, {"role": "user", "content": wish}], stopped)))
        found = turn_py.parse(got)[1][key]
        return f"{key}: {' | '.join(found)}" if found else ""
    except GMError as e:
        print(f"gm.py: no {key} line: {e}", file=sys.stderr)
        return ""


REFUSED = re.compile(r"^DO (?:failed|skipped) (?!.*(?:already done|not paid)).*$", re.M)


def play(turn, args, sett):
    brief = open_turn(args)
    last = rpgpaths.load_dict(rpgpaths.LATEST_SCENE_PATH)
    may_roll = not args[0].startswith("--") and "ROLLED for this action" not in brief
    errors = []
    for conn in connections(sett):
        try:
            text, talk = write(turn, conn, brief, may_roll and bool(last.get("text")), not last.get("text"))
            break
        except GMError as e:
            if turn.stopped:
                raise Stopped()
            errors.append(str(e))
            brief = rpgpaths.load_dict(rpgpaths.OPEN_TURN_PATH).get("brief") or brief  # it may have rolled already
            may_roll = may_roll and "ROLLED for this action" not in brief
            turn.show(note=str(e))
    else:
        raise GMError("\n".join(errors))
    turn.show(step="save")
    out = script("turn.py", text=text)
    wrong = REFUSED.findall(out)
    if wrong:
        do = only(conn, talk, text, "DO", "The scene is saved. These changes were not possible:\n" + "\n".join(wrong)
                  + "\nAnswer ONLY with one line that corrects them (DO: …), or DO: nothing", lambda: False)
        if do:
            script("turn.py", text=turn_py.parse(text)[0] + "\n" + do)


MENU = ("equip", "upgrade", "toggle", "language", "newgame")  # commands of the page that are no story turn


def press(data, sett):
    """A button or the text field of the page -> {"turn": id} for a story turn, {"changed": True} for everything else."""
    fields = data.get("fields") if isinstance(data.get("fields"), dict) else {}
    if data.get("text") is not None:
        text = str(data["text"]).strip()
        if not text:
            raise GMError(t("gm_no_text"))
        return {"turn": start([text[:2000]], sett).id}
    if busy():
        raise GMError(t("gm_busy"))
    if data.get("form") == "language":
        script("engine.py", "language", text=str(fields.get("lang_other") or ""))
        return {"changed": True}
    if data.get("form") == "character":
        out = script("engine.py", "create", text=json.dumps({k: v for k, v in fields.items() if k.startswith("cc_")}))
        if out.startswith("CREATED") and connections(sett):
            return {"turn": start([t("gm_begin")], sett).id}
        return {"changed": True}
    cmd = [str(x) for x in data.get("cmd") or []]
    if cmd[:1] == ["act"] and len(cmd) > 1 and cmd[-1]:
        return {"turn": start(cmd[1:], sett).id}
    if not cmd or cmd[0] not in MENU:
        raise GMError(t("gm_err_script", err=f"unknown command {' '.join(cmd[:1])}"))
    script("engine.py", *cmd)
    return {"changed": True}

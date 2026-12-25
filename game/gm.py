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
import decide  # noqa: E402
import hud  # noqa: E402
import i18n  # noqa: E402
import rpgpaths  # noqa: E402
import scene_tags  # noqa: E402
import turn as turn_py  # noqa: E402
import world  # noqa: E402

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
PROMPTS = os.path.join(rpgpaths.RPG_ROOT, "prompts")
MAX_TOKENS, LONG = 4000, 12000  # a scene, a whole world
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


def extras(url, most=MAX_TOKENS):
    """Thinking costs the player waiting time and the scripts have done it already: off, else as little as possible, else
    nothing of it, for providers that refuse a field they do not know."""
    off, low = ({"reasoning": {"enabled": False}}, {"reasoning": {"effort": "low"}}) if (
        urlsplit(url).hostname or "").endswith("openrouter.ai") else ({"reasoning_effort": "none"}, {"reasoning_effort": "low"})
    size = {"max_tokens": most}
    return [size | off, size | low, size, {}]


def _open(conn, messages, most):
    tries, key = extras(conn["url"], most), (conn["url"], conn["model"])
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
    choice = ((data.get("choices") or [{}])[0] if isinstance(data, dict) else {}) or {}
    text = (choice.get("delta") or choice.get("message") or {}).get("content")
    if isinstance(text, list):
        text = "".join(str(x.get("text") or "") for x in text if isinstance(x, dict))
    return text or ""


def ask(conn, messages, stopped=lambda: False, most=MAX_TOKENS):
    """The model's answer, piece by piece; '' = still thinking."""
    start, wrote, ended = time.monotonic(), False, False
    try:
        with _open(conn, messages, most) as r:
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
                if not isinstance(data, dict):
                    continue
                piece = _words(data, conn)
                ended = ended or bool(((data.get("choices") or [{}])[0] or {}).get("finish_reason"))
                wrote = wrote or bool(piece)
                yield piece
        if not ended:  # the line broke: half a scene would be saved and read aloud
            raise GMError(f"{conn['model']}: {t('gm_err_away')}")
    except (OSError, ValueError, http.client.HTTPException, AttributeError, LookupError, TypeError) as e:  # the last ones: an odd shape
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
    state = rpgpaths.load_dict(rpgpaths.STATE_PATH)
    return scene_tags.without(turn_py.parse(f"{head}\n{last}")[0], state.get("player"), *(p for _, p in rpgpaths.others(state)))


def wanted_roll(raw, finished=False):
    """'ROLL: Hacking 12' as the first line -> 'Hacking 15', else None."""
    first, rest, _ = answer(raw).partition("\n")
    m = ROLL.fullmatch(first.strip())
    return m[1].strip(" .*_`[]") if m and (rest or finished or raw.endswith("\n")) else None


def needless(roll):
    import engine
    check = engine.option_check(roll)
    action = str(rpgpaths.load_dict(rpgpaths.OPEN_TURN_PATH).get("action") or "")
    last, state = str(rpgpaths.load_dict(rpgpaths.LATEST_SCENE_PATH).get("text") or ""), rpgpaths.load_dict(rpgpaths.STATE_PATH)
    if not check or not action:
        return False
    if engine.jail.of(state.get("player")) and not engine.foes(state):  # whatever is tried in a cell does not simply work
        return engine.everyday(action, check[0])
    if engine.harmless(action, check[0]) or engine.everyday(action, check[0]) or len(action) < 60 and engine.walking(action, last):
        return True
    if engine.foes(state) or engine.lucky(state.get("player") or {}) or rpgpaths.load_dict(rpgpaths.OPEN_TURN_PATH).get("said"):  # these are for the dice
        return False
    return decide.easy(rpgpaths.load_dict(rpgpaths.SETTINGS_PATH), action, last)


def prompt(text, /, **words):
    """A text from prompts/ with its {gaps} filled. Other braces stay as they are, they belong to the JSON in it."""
    with open(os.path.join(PROMPTS, text + ".txt"), encoding="utf-8") as f:
        return re.sub(r"\{(\w+)\}", lambda m: str(words.get(m[1], m[0])), f.read())


ALONE = ("Tell the player's part in the second person (\"You climb the shaft\", in German \"Du\"), never with their name, \"he\" or \"she\".")
GROUP = ("A GROUP plays, and all of them read and hear every scene: tell each player by their name in the third person (\"Nova climbs the shaft\"), also the one "
         "whose turn it is, never \"you\". Only that one acts in this scene. The others are there, nobody forgets them: people may look at them, speak to them or "
         "threaten them, but what they do, decide or say is theirs alone. End the scene so that anybody of them could go on.")

SPLIT = (" Right now the group has SPLIT UP and is at different places: the scene is only about those who are here, the others are read about in scenes of their own.")

PACE = {  # Settings → pace: how often trouble comes. The dice and the rules stay the same.
    1: "Calm pace: trouble is rare and never comes out of nowhere, mostly when the player looks for it. After a danger the next "
       "scenes stay quiet: safe places stay safe, there is time to rest, heal, talk, trade and plan.",
    2: "Relaxed pace: a new complication only every few scenes. After a fight, a chase or an escape at least one quiet scene "
       "follows, to breathe, heal and plan. Safe places stay safe.",
    3: "Steady pace: build tension step by step, a complication in most scenes, but after a fight, a chase or an escape a "
       "quiet scene follows.",
    4: "Tense pace: build tension step by step, one complication per turn.",
    5: "Hot pace: pressure in every scene, enemies hunt the player, rest is short and never quite safe.",
}


def pace():
    """The pace of the settings, 1 (calm) to 5 (hot), 3 when not chosen."""
    try:
        return min(5, max(1, int(rpgpaths.load_dict(rpgpaths.SETTINGS_PATH).get("pace") or 3)))
    except (TypeError, ValueError):
        return 3


def messages(brief, may_roll, first):
    import engine
    here = world.current()
    foes = "; ".join(f"{x['name']} ({x['level']})" for x in here.get("foes") or [])
    lines, meaning = engine.scene_format()
    said = rpgpaths.load_dict(rpgpaths.OPEN_TURN_PATH).get("said") or {}
    task = ""
    if first:
        task = "This is the FIRST scene of a new game: a calm arrival and one quiet hook.\n\n"
    elif "ROLLED for this action" in brief or "RESULT of this action" in brief and not may_roll:
        task = "Tell exactly the outcome that was ROLLED or is the RESULT, all of it.\n\n"
    elif may_roll and engine.jail.of(rpgpaths.load_dict(rpgpaths.STATE_PATH).get("player")) and not engine.foes(rpgpaths.load_dict(rpgpaths.STATE_PATH)):
        task = (f"The player is in a cell. FIRST decide: do they try something to get out, or to gain an advantage for it? Then answer ONLY with this one line, the script rolls and asks you again:\n"
                f"ROLL: <skill> <DV>\nDV: {engine.jail.LEAST + 1} for an ordinary plan, {engine.jail.HARDEST - 1} for a desperate one. Only for a plan that is truly clever and uses something the story has shown: "
                f"ROLL: <skill> {engine.jail.CREATIVE} CREATIVE. Be sparing with that, and never give it for a mere claim.\nAnything else (waiting, talking, looking around): write the scene, they stay in the cell.\n\n")
    elif may_roll and engine.lucky(rpgpaths.load_dict(rpgpaths.STATE_PATH).get("player") or {}):
        task = ("The player has switched on LUCK for this action, so it is decided by the dice. Answer ONLY with this one line, the script rolls "
                "and asks you again:\nROLL: <skill> <DV>\n\n")
    elif may_roll:
        task = ("FIRST decide: do these words lie, threaten, ask for money or for something the other would rather not give? Then answer ONLY with this one "
                "line, the script rolls and asks you again:\nROLL: <skill> <DV>\nAnything else: write the answer.\n\n") if said.get("to") else (
                "FIRST decide whether this needs a roll. Most actions simply work: walking or running somewhere, opening, looking, talking, buying, "
                "using their own things, reading messages on their own device, remembering, calling somebody, whatever a capable person does without thinking, and whatever help, a plan, a "
                "distraction or enough time has made safe (somebody silenced the guards: the player gets past). A roll only when the outcome is really "
                "uncertain and failing would make the story better: hacking a secured system, sneaking past watchful guards, a fight, fleeing from "
                "somebody who chases the player, climbing something dangerous, lying, searching under pressure. And always when it could bring money "
                "or something valuable (ask for money, beg, steal, search, claim to own or find something). "
                f"{engine.DV_GUIDE}; help, preparation or good tools make it one step easier. Then answer ONLY with this one line, the script rolls and asks you again:\n"
                "ROLL: <skill> <DV>      (in a fight: ROLL: attack <DV>)\nNo roll needed: write the scene, the action works.\n\n")
    if may_roll and "RESULT of this action" in brief:
        task += "The RESULT above has happened as well, tell it in the scene.\n\n"
    lang = i18n.name(i18n.current() or i18n.DEFAULT)
    state = rpgpaths.load_dict(rpgpaths.STATE_PATH)
    group = rpgpaths.playing(state)
    split = len(rpgpaths.table(state)) < len(group)
    return [{"role": "system", "content": prompt("gm", person=(GROUP + SPLIT if split else GROUP) if group else ALONE, name=here.get("name"), setting=here.get("setting"), language=lang, pace=PACE[pace()],
                                                 foes=f"\nTypical opponents: {foes}." if foes else "")},
            {"role": "user", "content": f"{brief.strip()}\n\n{task}Your whole answer is the next scene, in {lang}, in these lines:\n{lines}\n\n{meaning}"}]


# --------------------------------------------------------------------------
# The game's scripts
# --------------------------------------------------------------------------
def script(name, *args, text=None, timeout=60):
    """Runs engine.py or turn.py as a program of its own, never through a shell -> its output. If one of them breaks, the server
    goes on, and the player gets the last line of it."""
    try:
        p = subprocess.run([sys.executable, os.path.join(rpgpaths.RPG_ROOT, name), *args], input=text, text=True, timeout=timeout,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", errors="replace",
                           env=os.environ | {"PYTHONUTF8": "1", "NEON_ASH_SEAT": rpgpaths.seat()}, **({} if text is not None else {"stdin": subprocess.DEVNULL}))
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
        self.rolls, self.said, self.seat, self.goods = [], None, rpgpaths.seat(), True

    def show(self, **now):
        self.__dict__.update(now)
        self.rev += 1

    def state(self):
        if self.step in ("world", "goods"):  # what the model has come up with so far
            names = re.findall(r'"name"\s*:\s*"([^"\\]{2,48})"', self.raw)[-12:]
            story = [hud.text(" · ".join(names), "caption")] if names else []
        else:
            story = hud.vn_blocks(visible(self.raw), narrator="") if self.raw and self.step in ("write", "save") else []
        other = hud.author({"by": self.seat}, rpgpaths.load_dict(rpgpaths.STATE_PATH)) if self.seat != rpgpaths.seat() else None  # somebody else is watching
        told = {"said": self.said, "after": self.action, "rolls": self.rolls, "text": visible(self.raw) if self.raw and self.step in ("write", "save") else ""}
        return {"id": self.id, "rev": self.rev, "action": (f"{other}: " if other else "") + self.action, "said": None if other else self.said, "lines": hud.stage_lines(told, {}, self.step == "save" or not told["text"], other), "step": self.step, "scene": scenes.get(self.id), "seat": self.seat, "error": self.error, "note": self.note,
                "done": self.done, "ui": hud.roll_cards(self.rolls) + story}  # the dice have fallen before the story goes on


_lock = threading.Lock()
_book = threading.RLock()  # whoever runs a script on the save: a stopped turn may still be in the middle of it when the next one starts
current = None
scenes = {}  # turn -> the scene it became: the page may ask when the next one is running already


def busy():
    return current is not None and not current.done


def booking():
    """Whoever changes the save from outside of a turn waits for the scripts that are at it."""
    return _book


def act(args, sett):
    """The player does something: at once, or in a group as their part of the round (rounds.py)."""
    import rounds
    if rounds.together():
        return rounds.enter(args)
    if not busy() and rpgpaths.playing(rpgpaths.load_dict(rpgpaths.STATE_PATH)):  # the others have gone: a game for one again
        with _book:
            script("engine.py", "round", json.dumps([rpgpaths.HOST]))
    return {"turn": start(args, sett).id}


def start(args, sett, background=True, goods=True):
    """args = words after `engine.py act`. One turn at a time. goods = look after the shops afterwards."""
    global current
    with _lock:
        if busy():
            raise GMError(t("gm_busy"))
        if not connections(sett):
            raise GMError(t("gm_none"))
        import engine
        current = Turn(engine.action_text(args))
        current.said, current.goods = engine.speech(rpgpaths.load_dict(rpgpaths.STATE_PATH), args), goods
    return _begin(play, args, sett, background)


def _begin(job, what, sett, background=True):
    if background:
        threading.Thread(target=_run, args=(current, job, what, sett), daemon=True).start()
    else:
        _run(current, job, what, sett)
    return current


def start_world(fields, sett, background=True):
    global current
    with _lock:
        if busy():
            raise GMError(t("gm_busy"))
        idea = " ".join(str(fields.get("wg_idea") or "").split())
        if not idea:
            raise GMError(t("err_world_idea"))
        if not connections(sett):
            raise GMError(t("gm_none"))
        if rpgpaths.has_character(rpgpaths.load_json(rpgpaths.STATE_PATH)):
            raise GMError(t("gm_busy"))
        current = Turn(t("world_making", idea=idea[:200]))
    return _begin(make_world, fields, sett, background)


def stop():
    """Ends the running turn, unless its scene is there already and only has to be saved."""
    with _lock:
        if busy() and current.step != "save":
            current.stopped = True
            current.show(done=True, step="stopped")


def saving(turn):
    """The point of no return of a turn."""
    with _lock:
        if turn.stopped:
            raise Stopped()
        turn.show(step="save")


def _run(turn, job, what, sett):
    try:
        with rpgpaths.sitting(turn.seat):
            job(turn, what, sett)
        if job is play:
            scenes[turn.id] = str(rpgpaths.load_dict(rpgpaths.LATEST_SCENE_PATH).get("id") or "")
            for old in list(scenes)[:-20]:
                del scenes[old]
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
    if job is play and turn.step == "done" and turn.goods:
        stock_up(sett)


def open_turn(args):
    """`engine.py act` -> (what it says, may the model ask for a roll). Tried again after a failed request, the same action gets
    the same facts and above all the same roll."""
    before = rpgpaths.load_dict(rpgpaths.OPEN_TURN_PATH)
    if before.get("asked") == args and before.get("brief") and before.get("seat", rpgpaths.HOST) == rpgpaths.seat():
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
        if roll and may_roll and needless(roll):  # once more, without the question for a roll
            may_roll = False
            continue
        if roll and may_roll:
            turn.show(step="roll", raw="")
            with _book:
                if turn.stopped:
                    raise Stopped()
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
        if roll or len(scene) < (12 if turn.said and turn.said["to"] else 60) or "[" not in scene and not opts["ACTIONS"] or told and turn_py.corrected(told, scene_tags.normalize_scene(scene), 0.85):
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


REFUSED = re.compile(r"^DO (?:failed|skipped) (?!.*(?:already done|not paid|not earned)).*$", re.M)


def play(turn, args, sett):
    with _book:
        if turn.stopped:
            raise Stopped()
        brief = open_turn(args)
    last = rpgpaths.load_dict(rpgpaths.LATEST_SCENE_PATH)
    may_roll = (args[0] == "--say" or not args[0].startswith("--")) and not re.search(r"ROLLED for this action|FIGHT LOST|HOURS LATER", brief)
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
    saving(turn)
    judged = decide.scene(sett, text, rpgpaths.load_dict(rpgpaths.STATE_PATH))
    with _book:
        if judged:
            rpgpaths.save_json(rpgpaths.OPEN_TURN_PATH, rpgpaths.load_dict(rpgpaths.OPEN_TURN_PATH) | {"judged": judged})
        out = script("turn.py", text=text)
    wrong = REFUSED.findall(out)
    if wrong:
        do = only(conn, talk, text, "DO", "The scene is saved. These changes were not possible:\n" + "\n".join(wrong)
                  + "\nAnswer ONLY with one line that corrects them (DO: …), or DO: nothing", lambda: False)
        if do:
            with _book:
                script("turn.py", text=turn_py.parse(text)[0] + "\n" + do)


# --------------------------------------------------------------------------
# Worlds and the goods of their shops
# --------------------------------------------------------------------------
def long_answer(conn, talk, stopped, show=lambda raw: None):
    raw, shown = "", 0.0
    for piece in ask(conn, talk, stopped, LONG):
        raw += piece
        if time.monotonic() - shown > 0.4:
            shown = time.monotonic()
            show(raw)
    return THINK.sub("", raw)


def ask_goods(conn, place, lang, stopped=lambda: False, show=lambda raw: None):
    """The list of everything the shops of a world can have -> [] if the answer is of no use."""
    wish = prompt("goods", name=place["name"], setting=place["setting"], language=i18n.name(lang), skills=", ".join(world.SKILLS),
                  implants=place.get("implants") or "cyberware")
    return world.check_goods(long_answer(conn, [{"role": "user", "content": wish}], stopped, show), place.get("skills"))


def make_world(turn, fields, sett):
    """The player's idea -> a world with places, roles, opponents and goods, ready for a character."""
    lang = i18n.current() or i18n.DEFAULT
    wishes = "\n".join(f"- {name}: {' '.join(str(fields.get(key) or '').split())[:600]}" for key, name in (
        ("wg_idea", "Idea"), ("wg_place", "Place and time"), ("wg_mood", "Mood"), ("wg_foes", "Opponents and powers"),
        ("wg_avoid", "Must NOT appear")) if str(fields.get(key) or "").strip())
    wish, errors = {"role": "user", "content": prompt("world", language=i18n.name(lang), wishes=wishes)}, []
    halt, show = lambda: turn.stopped, lambda raw: turn.show(raw=raw)
    for conn in connections(sett):
        try:
            turn.show(step="world", raw="")
            raw = long_answer(conn, [wish], halt, show)
            made, wrong = world.check_world(raw, lang)
            if not made:  # once more, with what is missing
                turn.show(step="check")
                raw = long_answer(conn, [wish, {"role": "assistant", "content": raw}, {"role": "user", "content": " ".join(wrong)
                                  + " Answer again with the whole JSON object, complete and correct."}], halt)
                made, wrong = world.check_world(raw, lang)
            if made:
                break
            errors.append(f"{conn['model']}: {t('gm_err_world')}")
        except GMError as e:
            errors.append(str(e))
        turn.show(note=errors[-1])
    else:
        raise GMError("\n".join(errors))
    for conn in [conn] + [c for c in connections(sett) if c is not conn]:
        try:
            turn.show(step="goods", raw="")
            made["goods"] = ask_goods(conn, made, lang, halt, show)
        except GMError as e:  # a world without it can be played: asked for again after the first scene
            print(f"gm.py: no goods: {e}", file=sys.stderr)
        if made.get("goods"):
            break
    if turn.stopped:
        raise Stopped()
    made = world.keep(made)
    import music
    music.folders()
    music.move_in(made["id"])
    music.choose(made["id"], next((i for i, name in music.collections().items() if name == fields.get("wg_music") and i != made["id"]), None))
    script("engine.py", "world", made["id"])


GOODS_TRIES = 3
_goods = {"game": None, "tries": 0}


def _game():
    """Which game is running: an answer that comes late must not end up in the next one."""
    p = (rpgpaths.load_dict(rpgpaths.STATE_PATH).get("player") or {})
    return [world.current().get("id"), i18n.current(), p.get("name"), p.get("handle"), p.get("role")]


def stock_up(sett):
    """After a scene, while the player reads: has the model filled the shops of this game yet? Never more than a few tries."""
    game = _game()
    if _goods["game"] != game:
        _goods.update(game=game, tries=0)
    if world.has_goods() or _goods["tries"] >= GOODS_TRIES:
        return
    _goods["tries"] += 1
    for conn in connections(sett):
        try:
            found = ask_goods(conn, world.current(), i18n.current() or i18n.DEFAULT)
        except GMError as e:
            print(f"gm.py: no goods: {e}", file=sys.stderr)
            continue
        if found and _game() == game:
            world.keep_goods(found)
        if found:
            return


# --------------------------------------------------------------------------
# The assistant: questions outside of the story
# --------------------------------------------------------------------------
QUESTIONS_KEPT, QUESTIONS_TOLD = 30, 3
NOTE = re.compile(r"^[\W_]*(?:NOTE|NOTIZ)[\W_]*:\s*(.+)$", re.I | re.M)
_asking = threading.Lock()


def questions():
    return [x for x in rpgpaths.load_dict(rpgpaths.ASSISTANT_PATH).get("talk") or [] if isinstance(x, dict) and x.get("q")]


def rules():
    docs = os.path.join(os.path.dirname(rpgpaths.RPG_ROOT), "docs")
    for name in (f"rules.{i18n.current()}.md", "rules.md"):
        try:
            with open(os.path.join(docs, name), encoding="utf-8") as f:
                return f.read().strip()
        except OSError:
            continue
    return "(not at hand)"


def assist(question, sett):
    """Answers a question about the game. Reads the save and never changes it -> the new entry."""
    question = " ".join(str(question or "").split())[:600]
    if not question:
        raise GMError(t("gm_no_text"))
    if not connections(sett):
        raise GMError(t("gm_none"))
    if not rpgpaths.has_character(rpgpaths.load_json(rpgpaths.STATE_PATH)):
        raise GMError(t("gm_err_script", err="no game"))
    if not _asking.acquire(blocking=False):
        raise GMError(t("ask_busy"))
    try:
        game, here, who = _game(), world.current(), hud.assistant()
        talk = [{"role": "system", "content": prompt(
            "assistant", who=f"{who['name']} ({who['about']})", name=here.get("name"), language=i18n.name(i18n.current() or i18n.DEFAULT),
            rules=rules(), setting=here.get("setting"), factions=", ".join(here.get("factions") or []) or "–", currency=here.get("currency") or "Cr",
            foes=", ".join(f"{x['name']} ({x['level']})" for x in here.get("foes") or []) or "–", facts=script("engine.py", "facts").strip())}]
        for x in questions()[-QUESTIONS_TOLD:]:
            talk += [{"role": "user", "content": x["q"]}, {"role": "assistant", "content": str(x.get("a") or "")[:600]}]
        talk.append({"role": "user", "content": question})
        errors = []
        for conn in connections(sett):
            try:
                said = answer("".join(ask(conn, talk)))
                note = NOTE.search(said)
                text = NOTE.sub("", said).replace("**", "").strip() or (note[1].strip() if note else "")
                if text:
                    break
                errors.append(f"{conn['model']}: {t('gm_err_empty')}")
            except GMError as e:
                errors.append(str(e))
        else:
            raise GMError("\n".join(errors))
        new = {"id": f"{time.time_ns()}", "q": question, "a": text[:2000]} | ({"note": note[1].strip()[:300]} if note and "<" not in note[1] else {})
        if _game() == game:  # not into the next game
            rpgpaths.save_json(rpgpaths.ASSISTANT_PATH, {"talk": (questions() + [new])[-QUESTIONS_KEPT:]})
        return new
    finally:
        _asking.release()


def pass_on(entry_id):
    """The player wants the game master to know what the assistant has found wrong in the story."""
    talk = questions()
    entry = next((x for x in talk if x.get("id") == entry_id and x.get("note")), None)
    if not entry:
        raise GMError(t("gm_err_script", err="no note"))
    if not entry.get("told"):
        with _book:
            script("engine.py", "correct", entry["note"])
        talk = questions()
        rpgpaths.save_json(rpgpaths.ASSISTANT_PATH, {"talk": [x | ({"told": True} if x.get("id") == entry_id else {}) for x in talk]})


# commands of the page that are no story turn
MENU = ("equip", "unequip", "pack", "unpack", "upgrade", "talent", "toggle", "language", "newgame", "world", "luck", "buy", "sell", "haggle", "payment", "settle", "learn", "ability", "therapy", "treat", "repair", "jail", "bail")


def press(data, sett):
    """A button or the text field of the page -> {"turn": id} for a story turn, {"changed": True} for everything else."""
    import rounds
    fields = data.get("fields") if isinstance(data.get("fields"), dict) else {}
    if data.get("round"):
        return rounds.press(str(data["round"]))
    if data.get("text") is not None:
        text = str(data["text"]).strip()
        if not text:
            raise GMError(t("gm_no_text"))
        to, state = str(data.get("to") or "").strip(), rpgpaths.load_dict(rpgpaths.STATE_PATH)
        import engine
        if to and not engine.spoken(state, text):
            if len(engine.foes(state)) > 1 and engine.find_foe(state, to) and to.lower() not in text.lower():
                text = f"{text} ({to})"  # picked: whom it is aimed at
            to = ""
        return act(["--say", to[:60], text[:2000]] if to else [text[:2000]], sett)
    if busy() or rounds.busy():
        raise GMError(t("gm_busy"))
    if data.get("form") == "language":
        script("engine.py", "language", text=str(fields.get("lang_other") or ""))
        return {"changed": True}
    if data.get("form") == "character":
        out = script("engine.py", "create", text=json.dumps({k: v for k, v in fields.items() if k.startswith("cc_")}))
        if out.startswith("CREATED") and connections(sett):
            return {"turn": start([t("gm_begin")], sett).id}
        return {"changed": True}
    if data.get("form") == "world":
        return {"turn": start_world(fields, sett).id}
    cmd = [str(x) for x in data.get("cmd") or []]
    if cmd[:1] == ["act"] and len(cmd) > 1 and cmd[-1]:
        return act(cmd[1:], sett)
    if not cmd or cmd[0] not in MENU:
        raise GMError(t("gm_err_script", err=f"unknown command {' '.join(cmd[:1])}"))
    if cmd[0] == "newgame":
        rounds.reset()
    with _book:
        script("engine.py", *cmd)
    return {"changed": True}


GUEST_MENU = ("equip", "unequip", "upgrade", "talent", "luck", "buy", "sell", "haggle", "payment", "pack", "unpack", "settle", "learn", "ability", "therapy", "treat", "repair", "jail", "bail")


def press_guest(data):
    """What a guest may do: their part of the round, make their character, and everything that concerns only that one."""
    import rounds
    fields = data.get("fields") if isinstance(data.get("fields"), dict) else {}
    cmd = [str(x) for x in data.get("cmd") or []]
    if not rpgpaths.player_at(rpgpaths.load_json(rpgpaths.STATE_PATH), rpgpaths.HOST):
        raise GMError(t("party_not_yet"))
    if data.get("round") or data.get("text") is not None or cmd[:1] == ["act"]:
        if not rpgpaths.has_character(rpgpaths.load_json(rpgpaths.STATE_PATH)) or not rpgpaths.load_dict(rpgpaths.LATEST_SCENE_PATH).get("text"):
            raise GMError(t("party_look_on"))
        if data.get("round") or data.get("text") is not None or len(cmd) > 1 and cmd[-1]:
            return press({k: data[k] for k in ("round", "text", "to", "cmd") if k in data}, rpgpaths.load_dict(rpgpaths.SETTINGS_PATH))
    with _book:
        if data.get("form") == "character":
            script("engine.py", "create", text=json.dumps({k: str(v)[:600] for k, v in fields.items() if k.startswith("cc_")}))
        elif cmd and cmd[0] in GUEST_MENU and rpgpaths.has_character(rpgpaths.load_json(rpgpaths.STATE_PATH)):
            script("engine.py", *cmd)
        else:
            raise GMError(t("party_look_on"))
    return {"changed": True}


def forget(seat):
    """Somebody has left for good: their character goes out of the story."""
    with _book:
        import rounds
        if busy() or rounds.busy():
            raise GMError(t("gm_busy"))
        state = rpgpaths.load_dict(rpgpaths.STATE_PATH)
        if isinstance(state.get("party"), dict) and state["party"].pop(seat, None):
            rpgpaths.save_json(rpgpaths.STATE_PATH, state)

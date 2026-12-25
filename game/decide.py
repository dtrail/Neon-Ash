"""A decision model as a second opinion on every scene (optional). It writes nothing: it gets the scene and fixed questions and answers with
probabilities, all of them in one request of about half a second. What follows from that is decided and booked by the scripts (turn.py).
Without one, or when it does not answer, the game goes by its own rules."""
import http.client
import json
import re
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

import mapview
import rpgpaths

GOOGLE, NVIDIA = "generativelanguage.googleapis.com", "integrate.api.nvidia.com"
PROVIDERS = [  # name, address, where to get a key, a model that fits
    ("Google Gemini", "https://generativelanguage.googleapis.com/v1beta", "https://aistudio.google.com/apikey", "gemini-decision-1"),
    ("OpenRouter", "https://openrouter.ai/api/v1", "https://openrouter.ai/keys", "perplexity/pplx-decider-v1.3:free"),
    ("NVIDIA", "https://integrate.api.nvidia.com/v1", "https://build.nvidia.com/", "nvidia/nemotron-3.5-decision-8b"),
]
PATIENCE, REST = 5, 120  # seconds for an answer; so long it is left alone after it has failed twice
_rest_until = 0.0


def connection(sett):
    """{"url", "model", "key"} | None. Without a key of its own it takes the one that is stored for the same provider."""
    c = sett.get("decide") if isinstance(sett.get("decide"), dict) else {}
    if not c.get("url") or not c.get("model"):
        return None
    host = urlsplit(c["url"]).hostname
    key = c.get("key") or next((m["key"] for m in sett.get("gm_models") or [] if isinstance(m, dict) and m.get("key") and urlsplit(m.get("url") or "").hostname == host), "")
    return {"url": c["url"].rstrip("/"), "model": c["model"], "key": key or (sett.get("gemini_api_key") if host == GOOGLE else "") or ""}


def ask(conn, state, questions):
    """-> {question: {"noul": 0-1} | {"choice", "probabilities"}}. Raises OSError or ValueError with the reason."""
    host, body = urlsplit(conn["url"]).hostname, {"model": conn["model"], "questions": questions}
    headers = {"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"}
    if host == GOOGLE:
        url, headers["x-goog-api-key"] = f"https://{GOOGLE}/v1beta/decisions", conn["key"]
        body["input"] = state
    else:
        url, body["state"] = conn["url"] + ("/systemone" if host == NVIDIA else "/decisions"), state
        if conn["key"]:
            headers["Authorization"] = f"Bearer {conn['key']}"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, json.dumps(body).encode(), headers), timeout=PATIENCE) as r:
            found = json.loads(r.read())
    except urllib.error.HTTPError as e:
        import gm
        reason = gm._reason(e.read().decode("utf-8", "replace"))
        raise ValueError(f"{e.code} {reason.replace(conn['key'], '…') if conn['key'] else reason}")
    except http.client.HTTPException as e:
        raise OSError(type(e).__name__)
    if not isinstance(found, dict) or not isinstance(found.get("answers"), dict):
        raise ValueError("no answers")
    return {k: v for k, v in found["answers"].items() if isinstance(v, dict)}


def asked(conn, state, questions):
    """ask(), and once more if the connection was lost or the provider was busy: a single hiccup must not cost the opinion on this scene."""
    try:
        return ask(conn, state, questions)
    except (OSError, ValueError) as e:
        if re.match(r"4(?!08|29)\d\d ", str(e)):  # wrong key, no such model: that will not change
            raise
        if not isinstance(e, OSError):
            time.sleep(1)
        return ask(conn, state, questions)


def yes(answer):
    p = (answer or {}).get("noul")
    return p if isinstance(p, (int, float)) and not isinstance(p, bool) else None


def dice(what):
    """Does this take a roll? what = 'The player presses the button "…"'."""
    return {"type": "noul", "instructions": f"{what}. Would a sensible game master ask for a dice roll here? Yes means: it can really fail and that would matter: somebody resists or must not notice, "
            "it is dangerous or forbidden, it needs special skill, or it could bring money. No means: anybody can simply do it, like sitting down, ordering, reading, waiting, looking around, "
            "checking their own things, calling a friend or asking a plain question."}


def easy(sett, action, told):
    """The game master wants dice for something the player has typed. -> True if it is an everyday action after all."""
    import turn
    conn = connection(sett)
    if not conn or time.monotonic() < _rest_until:
        return False
    try:
        p = yes(ask(conn, f"(\"You\" are the player.)\n{told[-3000:]}", {"roll": dice(f"The player does this now: \"{action[:300]}\"")}).get("roll"))
    except (OSError, ValueError) as e:  # the dice decide, as without a decision model
        print(f"decide.py: {conn['model']}: {e}")
        return False
    return p is not None and p < turn.SURE / 2


def questions(player, people, options, places=(), here="", namers=(), near=(), far=()):
    """What is asked about a scene. player = the name, people = who may be owed something, options = what the next buttons say, places = where the
    player could be by now, here = where they were, namers = strangers who have said the player's name."""
    noul = lambda text, true, false: {"type": "noul", "instructions": f"{text} Yes means: {true}. No means: {false}."}  # noqa: E731
    out = {"handed": noul(f"Does somebody hand a thing over to {player} in this scene, so that {player} has it now?", f"{player} receives an object and keeps it",
                          "nothing is handed over, only shown or offered for a price, or it is food, a drink or a gesture")}
    out["outside"] = noul(f"Is {player} out in the open at the end of this scene, so that rain would fall on them?", "a street, an alley, a roof, a yard or a square",
                          "they are inside a building, a vehicle or a tunnel, or under a roof")
    out["cruel"] = noul(f"Does {player} do something cruel in this scene to somebody who is helpless or innocent?", "torture, killing somebody who has given up, or letting somebody die for no reason",
                        "a fair fight, defending themselves, threats, theft, hard words, or it is done by somebody else")
    out["warm"] = noul(f"Does {player} share a calm, warm moment with somebody in this scene?", "comfort, real closeness, laughing together, helping somebody without wanting anything for it",
                       f"business, small talk, danger, or {player} is alone")
    for n, who in enumerate(people):
        out[f"owes{n}"] = noul(f"Does {player} owe {who} money or a favour after this scene that is not settled?", "a concrete unpaid bill, loan, damage or promised favour is named",
                               "nothing is owed, or it was paid")
        out[f"mood{n}"] = {"type": "choice", "instructions": f"How does what {player} did in this scene change what {who} thinks of {player}?", "criteria": {
            "worse": f"{who} is angry, insulted, cheated or disappointed", "same": "no real change: small talk, teasing, ordinary business, usual politeness",
            "better": f"{who} is deeply grateful or impressed, or trusts {player} clearly more"}}
    for n, who in enumerate(near):
        out[f"apart{n}"] = noul(f"{who} and {player} were at the same place. Has {who} clearly stayed behind while {player} went to another place?", f"the scene or the plan says that {who} stays or goes somewhere else",
                                f"{who} comes along or follows, is mentioned as being there, or is not mentioned at all")
    for n, who in enumerate(far):
        out[f"met{n}"] = noul(f"{who} was at another place than {player}. Are the two at the same place at the end of this scene?", f"{player} has reached {who} or {who} has come", f"{who} is still elsewhere, only talked about or on the phone")
    if places:
        out["where"] = {"type": "choice", "instructions": f"Where is {player} at the end of this scene? Being on the way or talking about a place is not being there.", "criteria": {
            "same": f"still at {here} or around it, on the way, or the scene does not say", **{f"p{n}": f"{player} has arrived at {x} or in that part of the town" for n, x in enumerate(places)}}}
    for n, who in enumerate(namers):
        out[f"knows{n}"] = noul(f"{who} calls {player} by name. Is there a reason in this scene or in what {player} did why {who} can know it?",
                                "they were introduced, somebody said the name, or it is explained, like traces of a hack or a wanted poster", "they are strangers and nothing explains it")
    for n, label in enumerate(options):
        out[f"roll{n}"] = dice(f"The player presses the button \"{label}\"")
    return out


def scene(sett, raw, state):
    """The second opinion on what the game master has just written -> {} or {"handed", "owes": {name: p}, "mood": {name: [what, p]}, "rolls": {label: p}}."""
    global _rest_until
    conn, player = connection(sett), (state or {}).get("player") or {}
    if not conn or not player.get("name") or time.monotonic() < _rest_until:
        return {}
    import engine
    import scene_tags
    import turn
    text, opts = turn.parse(raw)
    text = scene_tags.normalize_scene(text)
    mine = [str(n) for _, p in [("", player), *rpgpaths.others(state)] for n in (p.get("name"), p.get("handle"), str(p.get("name") or "").split(" ")[0]) if n]
    known = [*(n for n in scene_tags.speakers(text) if n != "Narrator"), *(x["name"] for x in engine.present(state)), *engine.contacts(state)]
    people = [n for n in dict.fromkeys(known) if not any(engine.same(n, m) for m in mine) and re.search(rf"(?<!\w){re.escape(n)}(?!\w)", text)][:3]
    labels = [x.strip() for line in opts["ACTIONS"] for x in line.split("|") if x.strip()][:4]
    labels = [o["label"] for o in map(turn.option, labels) if o.get("check")]
    name = str(player["name"]).split(" ")[0]
    near = [str(p.get("name")) for _, p in rpgpaths.table(state)][:4]
    far = [str(p.get("name")) for _, p in rpgpaths.playing(state) if str(p.get("name")) not in near][:4]
    nodes, edges, spot = mapview.map_data(state)
    nodes = [n for n in nodes if n["id"] != spot and (n.get("discovered") or n["id"] in mapview.hinted(nodes, edges))][:10]
    loc = state.get("location")
    mine_ = re.compile("|".join(rf"(?<!\w){re.escape(n)}(?!\w)" for n in engine.called(player)), re.I)
    namers = list(dict.fromkeys(who for who, line in ((tag.split("|")[0].strip(), line) for tag, line in scene_tags.parse_segments(text))
                                if who != "Narrator" and mine_.search(line) and not any(engine.same(who, k) for k in engine.who_knows(state, player))))[:2]
    told = f"(\"You\", \"du\" and {', '.join(n for n in mine[:3] if n != name) or name} are {name}, the player.)\nThe player did: " + str(
        rpgpaths.load_dict(rpgpaths.OPEN_TURN_PATH).get("action") or "–")[:400] + "\n" + text[:6000]
    try:
        got = asked(conn, told, questions(name, people, labels, [n["name"] for n in nodes], str((loc.get("name") if isinstance(loc, dict) else loc) or "the same place"), namers, near, far))
    except (OSError, ValueError) as e:
        _rest_until = time.monotonic() + REST
        print(f"decide.py: {conn['model']}: {e}")
        return {}
    mood = {}
    for n, who in enumerate(people):
        a = got.get(f"mood{n}") or {}
        p = (a.get("probabilities") or {}).get(a.get("choice")) if isinstance(a.get("probabilities"), dict) else None
        if a.get("choice") in ("worse", "better") and isinstance(p, (int, float)):
            mood[who] = [a["choice"], round(p, 3)]
    a, more = got.get("where") or {}, {}
    p = (a.get("probabilities") or {}).get(a.get("choice")) if isinstance(a.get("probabilities"), dict) else None
    ids = {f"p{n}": x["id"] for n, x in enumerate(nodes)}
    if a.get("choice") in ids and isinstance(p, (int, float)):
        more["where"] = [ids[a["choice"]], round(p, 3)]
    for kind, who in (("apart", near), ("met", far)):
        if who:
            more[kind] = {x: yes(got.get(f"{kind}{n}")) for n, x in enumerate(who)}
    if namers:
        more["knows"] = {who: yes(got.get(f"knows{n}")) for n, who in enumerate(namers)}
    return more | {"handed": yes(got.get("handed")), "outside": yes(got.get("outside")), "cruel": yes(got.get("cruel")), "warm": yes(got.get("warm")), "owes": {w: yes(got.get(f"owes{n}")) for n, w in enumerate(people)}, "mood": mood,
            "rolls": {x: yes(got.get(f"roll{n}")) for n, x in enumerate(labels)}}

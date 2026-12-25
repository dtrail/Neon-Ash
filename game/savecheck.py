"""Save guard: runs at the end of every turn (pure Python, costs no model tokens).

- state.json unreadable  -> lenient repair, else restore the newest good backup
- obviously broken values -> repaired (hp clamped, numbers as numbers, lists as lists, ...)
- every good, changed state -> rotating backup in <save>/backups/ (last 30 kept)

Every fix is reported back, the player sees it above the scene.
"""
import glob
import hashlib
import json
import os
import shutil
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import i18n  # noqa: E402
import rpgpaths  # noqa: E402
import world  # noqa: E402

BACKUP_DIR = os.path.join(rpgpaths.SAVE_DIR, "backups")
KEEP = 30


def _num(v, default=None):
    """'1.200 Cr' -> 1200, '7 (verbessert)' -> 7, '+2' -> 2, '5,5' -> 5.5; no number -> default."""
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, (int, float)):
        return v
    f = rpgpaths.number(v)
    if f is None:
        return default
    return int(f) if f.is_integer() else f


def _backups():
    return sorted(glob.glob(os.path.join(BACKUP_DIR, "state-*.json")))


def backup(state):
    state = rpgpaths.unseated(state)
    os.makedirs(BACKUP_DIR, exist_ok=True)
    raw = json.dumps(state, sort_keys=True, ensure_ascii=False)
    files = _backups()
    if files:
        with open(files[-1], encoding="utf-8") as f:
            try:
                if json.dumps(json.load(f), sort_keys=True, ensure_ascii=False) == raw:
                    return
            except ValueError:
                pass
    now = time.time()  # with the thousandths: two in one second must stay in order
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(now)) + f"{int(now * 1000) % 1000:03d}-" + hashlib.sha1(raw.encode()).hexdigest()[:6]
    rpgpaths.save_json(os.path.join(BACKUP_DIR, f"state-{stamp}.json"), state)
    for old in _backups()[:-KEEP]:
        os.remove(old)


def restore_latest(need_character=False):
    for path in reversed(_backups()):
        try:
            with open(path, encoding="utf-8") as f:
                state = json.load(f)
            if isinstance(state, dict) and (not need_character or rpgpaths.has_character(state)):
                return state, os.path.basename(path)
        except ValueError:
            continue
    return None, None


def repair(state):
    """Fix values in place -> list of human-readable fixes."""
    fixes = []
    p = state["player"] if isinstance(state.get("player"), dict) else state
    lang = i18n.current(state)

    for n, it in enumerate(p.get("inventory") if isinstance(p.get("inventory"), list) else []):
        new = world.fill(it)
        if new:  # handed out by the story without values: the same thing as in the shops
            p["inventory"][n] = new
            fixes.append(f"{new['name']}: {it['type']} → {new['type']}")

    for key in ("hp", "max_hp", "credits", "xp", "ip", "humanity", "max_humanity", "world_tick"):
        target = state if key == "world_tick" else p
        # only strings are coerced: dicts/lists ({"cur":..,"max":..}) are structure, not typos
        if key in target and isinstance(target[key], str):
            new = _num(target[key])
            if new is None:
                continue
            fixes.append(f"{key} '{target[key]}' → {new}")
            target[key] = new
    if isinstance(p.get("hp"), (int, float)) and isinstance(p.get("max_hp"), (int, float)) and p["max_hp"] > 0:
        if p["hp"] > p["max_hp"] or p["hp"] < 0:
            new = max(0, min(p["hp"], p["max_hp"]))
            fixes.append(f"HP {p['hp']} → {new} (0…{p['max_hp']})")
            p["hp"] = new
    if isinstance(p.get("credits"), (int, float)) and p["credits"] < 0:
        fixes.append(f"Credits {p['credits']} → 0")
        p["credits"] = 0
    for key in ("stats", "attributes", "skills"):
        d = p.get(key)
        if isinstance(d, dict):
            for k, v in list(d.items()):
                if isinstance(v, str) and not v.lstrip("+-").isdigit():
                    if _num(v) is None:
                        continue
                    d[k] = _num(v)
                    fixes.append(f"{key}.{k} '{v}' → {d[k]}")
    luck = p.get("luck")
    if isinstance(luck, dict) and (_num(luck.get("cur"), 0) or 0) > (_num(luck.get("max"), 0) or 0):
        fixes.append(i18n.t("sc_luck", lang, a=luck.get("cur"), b=luck.get("max")))
        luck["cur"] = luck.get("max")
    if "used" in p and not isinstance(p["used"], dict):
        p["used"] = {}
    for key in ("inventory", "cyberware", "conditions", "talents"):
        if key in p and p[key] is not None and not isinstance(p[key], (list, dict)):
            fixes.append(i18n.t("sc_not_list", lang, key=key, v=repr(p[key])))
            p[key] = [p[key]]
    for key in ("pending_events", "log_entries"):
        if key in state and not isinstance(state[key], list):
            state[key] = [] if state[key] in (None, "", {}) else [state[key]]
            fixes.append(i18n.t("sc_to_list", lang, key=key))
    if "paused" in state and not isinstance(state["paused"], bool):
        state["paused"] = str(state["paused"]).lower() in ("true", "1", "ja", "yes")
        fixes.append("paused → true/false")
    m = state.get("map")
    if isinstance(m, dict):
        nodes = m.get("nodes") or []
        good = [n for n in nodes if isinstance(n, dict) and n.get("id") and isinstance(n["id"], (str, int))]
        if len(good) != len(nodes):
            fixes.append(i18n.t("sc_nodes", lang, n=len(nodes) - len(good)))
            m["nodes"] = good
        for n in good:  # places the GM added by hand: one missing field must not cost the player the map
            bad = [] if str(n.get("name") or "").strip() else ["name"]
            if bad:
                n["name"] = str(n["id"])
            for axis in ("x", "y"):
                if isinstance(n.get(axis), bool) or not isinstance(n.get(axis), (int, float)):
                    num = rpgpaths.number(n.get(axis))
                    n[axis] = 50 if num is None else num
                    bad.append(axis)
            if bad:
                fixes.append(f"map {n['id']}: {', '.join(bad)}")
        ids = {n["id"] for n in good}
        edges = m.get("edges") or []
        ok = [e for e in edges if isinstance(e, list) and len(e) == 2 and all(isinstance(x, (str, int)) and x in ids for x in e)]
        if len(ok) != len(edges):
            fixes.append(i18n.t("sc_edges", lang, n=len(edges) - len(ok)))
            m["edges"] = ok
    return fixes


WORLD_KEYS = ("player", "character_created", "location", "map", "hp", "stats", "name", "world_tick")


def check(path=None):
    """-> (state | None, [messages]). Writes repairs back and keeps backups."""
    path = path or rpgpaths.STATE_PATH
    msgs = []
    raw_ok = True
    try:
        with open(path, encoding="utf-8") as f:
            json.load(f)
    except FileNotFoundError:
        return None, []
    except ValueError:
        raw_ok = False
    state = rpgpaths.load_json(path)  # lenient: '+1' numbers, trailing commas
    if isinstance(state, dict) and not any(k in state for k in WORLD_KEYS):
        # e.g. a model wrote {"language": "de"} over the whole save: nothing left to keep
        os.makedirs(BACKUP_DIR, exist_ok=True)
        broken = os.path.join(BACKUP_DIR, f"broken-{time.strftime('%Y%m%d-%H%M%S')}.json")
        shutil.copyfile(path, broken)
        lang = state.get("language")
        saved, name = restore_latest(need_character=True)
        if saved:  # a game was running: bring it back instead of starting over
            rpgpaths.save_json(path, saved)
            saved = rpgpaths.seated(saved, rpgpaths.seat())
            return saved, [i18n.t("sc_restored", i18n.current(saved), name=name, broken=os.path.basename(broken))]
        os.remove(path)  # only the state is rebuilt; log.md and rules.md stay
        world.start_save(lang or "en")
        state = rpgpaths.load_json(path)
        if lang:
            state["language"] = lang
        rpgpaths.save_json(path, state)
        return state, [i18n.t("sc_rebuilt", lang or "en", broken=os.path.basename(broken))]
    if not isinstance(state, dict):
        os.makedirs(BACKUP_DIR, exist_ok=True)
        broken = os.path.join(BACKUP_DIR, f"broken-{time.strftime('%Y%m%d-%H%M%S')}.json")
        shutil.copyfile(path, broken)
        state, name = restore_latest()
        if state is None:
            return None, [i18n.t("sc_no_backup", broken=broken)]
        rpgpaths.save_json(path, state)
        state = rpgpaths.seated(state, rpgpaths.seat())
        msgs.append(i18n.t("sc_restored", i18n.current(state), name=name, broken=os.path.basename(broken)))
    elif not raw_ok:
        msgs.append(i18n.t("sc_bad_json", i18n.current(state)))
    fixes = repair(state)
    if fixes:
        msgs.append(i18n.t("sc_fixed", i18n.current(state), list="; ".join(fixes[:6]) + (" …" if len(fixes) > 6 else "")))
    places = world.newer_places(state)
    if places:
        msgs.append(i18n.t("sc_new_places", i18n.current(state), list=", ".join(places)))
    if msgs:
        rpgpaths.save_json(path, state)
    backup(state)
    return state, msgs


if __name__ == "__main__":
    st, messages = check()
    print("\n".join(messages) or ("OK" if st is not None else "No save"))

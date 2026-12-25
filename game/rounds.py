"""Playing together in rounds: everybody enters what they do, then it is played out one after the other.

The clock starts with the first entry: as long as nobody does anything, nothing runs and nothing costs anything. When all have entered
something, or the time is over, each of them gets a normal turn of their own (one request to the model). Outside of a fight whoever was
first goes first, in a fight the initiative decides. Whoever entered nothing stands still, and in a fight that is no good idea.
"""
import contextlib
import hashlib
import json
import os
import sys
import threading
import time

import gm
import party
import rpgpaths
import tabletalk
from i18n import t

SECONDS, LEAST, MOST = 90, 30, 300

_lock = threading.RLock()
_moves = {}  # seat -> {"args", "text"}, in the order they came
_end = None  # when the time is over
_looked = 0.0  # when the clock was looked at last: one for all threads, an old one may still be about for a moment
_rest = set()  # seats that take a break: the clock stands still for everybody, and their silent device still belongs to the table
_queue, _order, _done = [], [], []  # of the running round
_now, _running, _trouble, _initiative, _round = None, False, "", {}, 0


def seconds():
    try:
        return min(MOST, max(LEAST, int(rpgpaths.load_dict(rpgpaths.SETTINGS_PATH).get("round_seconds") or SECONDS)))
    except (TypeError, ValueError):
        return SECONDS


def saved():
    with rpgpaths.sitting(rpgpaths.HOST):
        return rpgpaths.load_json(rpgpaths.STATE_PATH)


def seats(state=None):
    """Who plays right now: the host, and every guest with a character whose device is there. Alone: []."""
    state = state if state is not None else saved()
    if not party.is_open() or not rpgpaths.player_at(state, rpgpaths.HOST):
        return []
    here = [s for s in party.guests() if rpgpaths.player_at(state, s) and (s in _rest or party.seen(s) < party.AWAY)]
    return [rpgpaths.HOST, *here] if here else []


def together():
    return _running or bool(_moves) or len(seats()) > 1


def resting(state=None):
    return [s for s in seats(state) if s in _rest]


def rest(on):
    """The pause button of a page, and its end."""
    with _lock:
        (_rest.add if on else _rest.discard)(rpgpaths.seat())
    return {"changed": True}


def busy():
    return _running


def is_down(state, seat):
    """Out of action while the others fight on."""
    import engine
    p, here = rpgpaths.player_at(state, seat) or {}, rpgpaths.spot_of(state, seat)
    others = [rpgpaths.player_at(state, s) or {} for s in seats(state) if s != seat and rpgpaths.spot_of(state, s) == here]
    return engine._int(p.get("hp")) <= 0 and bool(engine.foes(rpgpaths.seated(rpgpaths.unseated(state), seat))) and any(engine._int(x.get("hp")) > 0 for x in others)


def sits(state, seat):
    """In a cell, and has decided to wait and watch the others: no round waits for them."""
    import jail
    return jail.sits(rpgpaths.player_at(state, seat)) and len(seats(state)) > 1


def enter(args):
    """The seat that asks says what it does in this round."""
    global _end, _looked
    import engine
    seat, state = rpgpaths.seat(), saved()
    if not rpgpaths.player_at(state, seat):
        raise gm.GMError(t("party_look_on"))
    if not gm.connections(rpgpaths.load_dict(rpgpaths.SETTINGS_PATH)):
        raise gm.GMError(t("gm_none"))
    if is_down(state, seat):
        raise gm.GMError(t("down_wait"))
    if sits(state, seat):
        raise gm.GMError(t("jail_waits"))
    with _lock:
        if _running or gm.busy():
            raise gm.GMError(t("gm_busy"))
        text = engine.action_text(args[2:] if args[0] == "--say" else args)
        _moves.pop(seat, None)  # entered anew: at the end of the line
        _moves[seat] = {"args": args, "text": text}
        tabletalk.writes(False)
        if _end is None:
            _looked = time.monotonic()
            _end = _looked + seconds()
            threading.Thread(target=_wait, args=(_round,), daemon=True).start()
    return {"entered": True, "changed": True}


def take_back():
    global _end
    with _lock:
        if not _running:
            _moves.pop(rpgpaths.seat(), None)
            _end = _end if _moves else None
    return {"changed": True}


def _missing(state):
    return [s for s in seats(state) if s not in _moves and not is_down(state, s) and not sits(state, s)]


def _wait(number):
    global _end, _looked
    while True:
        state = saved()
        with _lock:
            if _running or _end is None or number != _round:
                return
            now, held = time.monotonic(), _looked
            _looked = now
            if resting(state):  # nothing begins, not even when all have entered something
                _end += now - held
            elif now >= _end or not _missing(state):
                _begin()
                break
        time.sleep(0.2)
    _play()


def _begin():
    """The point after which nobody can change anything any more. Called with the lock."""
    global _running, _trouble
    _running, _trouble = True, ""


def _play():
    """The round itself."""
    global _queue, _order, _done, _initiative, _now
    try:
        there = seats() or [rpgpaths.HOST]
        there += [s for s in _moves if s not in there]  # entered something and then lost the connection: it still counts
        rpgpaths.save_json(rpgpaths.ROUND_PATH, {"actions": [*(rpgpaths.load_dict(rpgpaths.LATEST_SCENE_PATH).get("actions") or []),
                                                   *(a for x in (rpgpaths.unseated(saved()).get("spots") or {}).values() for a in x.get("offers") or []), *(saved().get("offers") or [])]})
        with rpgpaths.sitting(rpgpaths.HOST), gm.booking():
            found = json.loads(gm.script("engine.py", "round", json.dumps(there)).strip().splitlines()[-1])
        _initiative = found.get("initiative") or {}
        down = found.get("down") or []
        still = [s for s in there if s not in _moves and s not in down]
        for s in still:
            with rpgpaths.sitting(s), gm.booking():
                gm.script("engine.py", "idle")
        _order = sorted(_moves, key=lambda s: -_initiative.get(s, 0)) if _initiative else list(_moves)  # equal: whoever was first
        _queue, _done = list(_order), []
    except Exception as e:  # whatever it is: nobody may be stuck in a round
        print(f"rounds.py: {type(e).__name__}: {e}", file=sys.stderr)
        _stuck(str(e))
        return
    _go_on()


def _go_on():
    global _now, _queue, _running
    while _queue:
        seat = _queue[0]
        if not is_down(saved(), seat) and seat in _moves and rpgpaths.player_at(saved(), seat):
            _now = seat
            try:
                with rpgpaths.sitting(seat):
                    turn = gm.start(_moves[seat]["args"], rpgpaths.load_dict(rpgpaths.SETTINGS_PATH), background=False, goods=False)
                error = turn.error or (t("round_stopped") if turn.stopped else "")
            except Exception as e:
                error = str(e)
            if error:
                _stuck(error)
                return
            _done.append(seat)
        _queue = _queue[1:]
    _finish()
    gm.stock_up(rpgpaths.load_dict(rpgpaths.SETTINGS_PATH))


def _stuck(error):
    """The model does not answer, or the host has stopped the turn: the rest of the round waits for a decision."""
    global _trouble, _now
    with _lock:
        _trouble, _now = error or "?", None


def _finish():
    global _moves, _end, _queue, _now, _running, _trouble, _round
    with contextlib.suppress(OSError):  # before the round is over for everybody: the next one may begin at once and has a file of its own
        os.remove(rpgpaths.ROUND_PATH)
    with _lock:
        _moves, _end, _queue, _now, _running, _trouble = {}, None, [], None, False, ""
        _round += 1


def again():
    """Everybody may try once more what has failed: nothing is rolled or booked a second time."""
    global _trouble
    with _lock:
        if not _running or not _trouble:
            return {"changed": True}
        _trouble = ""
    threading.Thread(target=_go_on if _queue else _play, daemon=True).start()
    return {"changed": True}


def drop():
    """The host ends a round that is stuck."""
    if _running and _trouble:
        _finish()
    return {"changed": True}


def reset():
    """Another game begins: nothing of this one is played out any more."""
    _finish()


def press(what):
    """The buttons of the round itself."""
    if what == "back":
        return take_back()
    if what == "again":
        return again()
    if what == "drop" and rpgpaths.seat() == rpgpaths.HOST:
        return drop()
    if what == "drop":
        raise gm.GMError(t("party_host_only"))
    if what in ("rest", "rest_end"):
        return rest(what == "rest")
    if what == "resume" and rpgpaths.seat() == rpgpaths.HOST:  # somebody has paused and does not come back
        with _lock:
            _rest.clear()
        return {"changed": True}
    if what == "resume":
        raise gm.GMError(t("party_host_only"))
    if what == "try":  # out of the corner of the cell
        with gm.booking():
            gm.script("engine.py", "jail", "act")
        return {"changed": True}
    if what == "wait":
        return enter([t("round_wait_action")])
    raise gm.GMError(t("gm_err_script", err=f"unknown command {what[:20]}"))


def view():
    """What the page of this seat shows of the round."""
    state, me = saved(), rpgpaths.seat()
    talk, my_spot = tabletalk.view(state), rpgpaths.spot_of(state, me)
    with _lock:
        there = seats(state)
        there += [s for s in _moves if s not in there] if there or _running else []
        if len(there) < 2 and not _running:
            return {"together": False, "running": False, "talk": talk}
        rows = []
        for s in _order + [x for x in there if x not in _order] if _running else there:
            p = rpgpaths.player_at(state, s)
            if not p:
                continue
            what = ("now" if s == _now else "done" if s in _done else "next" if s in _queue else "still") if _running else "in" if s in _moves else "open"
            rows.append({"name": p.get("name"), "me": s == me, "paused": s in _rest, "what": "down" if what in ("open", "still", "next") and is_down(state, s) else "jail" if what in ("open", "still") and sits(state, s) else what} | (
                {"initiative": _initiative[s]} if _running and s in _initiative else {}) | (  # what the others have chosen: that is how a group finds a plan
                {"text": _moves[s]["text"], "pick": _moves[s]["args"] if rpgpaths.spot_of(state, s) == my_spot else None} if s in _moves and s != me and not _running else {}))
        return {"together": True, "running": _running, "players": rows, "mine": (_moves.get(me) or {}).get("text"), "down": is_down(state, me) or sits(state, me), "sits": sits(state, me),
                "left": max(0, round(_end - time.monotonic())) if _end is not None and not _running else None, "seconds": seconds(),
                "turn": gm.current.id if _running and gm.busy() else None, "index": len(_done), "trouble": _trouble, "host": me == rpgpaths.HOST, "host_rests": rpgpaths.HOST in _rest, "number": _round, "talk": talk}


def stamp(seen):
    """Changes with everything but the seconds: the page counts those by itself."""
    return hashlib.sha1(json.dumps({k: v for k, v in seen.items() if k != "left"}, sort_keys=True, default=str).encode()).hexdigest()[:12]

"""What the players write to each other at the table. It is no turn: the game master never reads it, nothing of it gets into the story or the save.

It is kept only while the host's game is running, and is gone when the host closes the door for guests.
"""
import secrets
import threading
import time

import party
import rpgpaths
from i18n import t
from web import HTTPException

KEEP, LONGEST = 100, 500
WRITES = 6  # seconds without another key: this one is not writing any more
MANY, WHILE = 12, 20  # so many messages of one seat within so many seconds

_lock = threading.RLock()
_said = []  # {"n", "seat", "name", "text", "at"}
_writing = {}  # seat -> when a key was pressed last
_table, _count = secrets.token_hex(3), 0  # another table after a restart: its numbers begin anew


def name_of(seat, state=None):
    state = state if state is not None else rpgpaths.load_dict(rpgpaths.STATE_PATH)
    return (rpgpaths.player_at(state, seat) or {}).get("name") or (party.guests().get(seat) or {}).get("name") or t("talk_host" if seat == rpgpaths.HOST else "party_someone")


def here():
    """Is there anybody to write to?"""
    return party.is_open() and (bool(_said) or any(party.seen(s) < party.AWAY for s in party.guests()))


def say(text):
    global _count
    text, seat, now = str(text or "").strip()[:LONGEST], rpgpaths.seat(), time.time()
    if not text:
        raise HTTPException(400, t("gm_no_text"))
    if not party.is_open():
        raise HTTPException(409, t("talk_nobody"))
    name = name_of(seat)
    with _lock:
        if sum(m["seat"] == seat and now - m["at"] < WHILE for m in _said) >= MANY:
            raise HTTPException(429, t("talk_slower"))
        _count += 1
        _said.append({"n": _count, "seat": seat, "name": name, "text": text, "at": now})
        del _said[:-KEEP]
        _writing.pop(seat, None)


def writes(on=True):
    with _lock:
        if on:
            _writing[rpgpaths.seat()] = time.monotonic()
        else:
            _writing.pop(rpgpaths.seat(), None)


def writing(seat):
    return time.monotonic() - _writing.get(seat, float("-inf")) < WRITES


def messages():
    me = rpgpaths.seat()
    with _lock:
        return {"table": _table, "messages": [{k: m[k] for k in ("n", "name", "text", "at")} | {"me": m["seat"] == me} for m in _said]}


def view(state=None):
    """For the round (rounds.view): the page fetches the messages when the number has changed. None = nobody is there."""
    if not here():
        return None
    me = rpgpaths.seat()
    return {"table": _table, "last": _count, "writing": [name_of(s, state) for s in list(_writing) if s != me and writing(s)]}


def clear():
    global _table, _count
    with _lock:
        _said.clear()
        _writing.clear()
        _table, _count = secrets.token_hex(3), 0

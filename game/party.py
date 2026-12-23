"""Playing together: up to three guests join the host's game from the browser of their own device.

Guests come in through a port of their own, which is closed unless the host opens it. It knows only the addresses listed in
server.py (`party.door`): no settings and no keys. Who a guest is, is told by a cookie they get for the host's code; each has a seat,
and rpgpaths.py puts the character of that seat where the game looks for the player.
"""
import contextlib
import hashlib
import hmac
import ipaddress
import os
import secrets
import socket
import sys
import threading
import time
from http.cookies import CookieError, SimpleCookie
from urllib.parse import urlsplit

import online
import rpgpaths
from i18n import t
from web import App, HTTPException, Response

GUESTS_PATH = os.path.join(rpgpaths.SAVE_DIR, "guests.json")  # survives a restart and a new game: nobody has to join twice
GUESTS_MAX = 3  # and the host
COOKIE = "neon_ash_seat"
AWAY = 60  # seconds without a word: this device is not there any more
TRIES, TRIES_TIME = 10, 300  # wrong codes of all together, within so many seconds

_lock = threading.RLock()
_seen = {}  # seat -> when its device asked for something
_wrong = []
_code = ""  # "" = closed. Never stored: after a restart the host opens the door again


def _digest(key):
    return hashlib.sha256(key.encode()).hexdigest()


def guests():
    """{seat: {"name", "key"}}, in the order they came."""
    found = rpgpaths.load_dict(GUESTS_PATH).get("guests")
    return {k: v for k, v in found.items() if isinstance(v, dict) and v.get("key")} if isinstance(found, dict) else {}


def seat_of(headers):
    """The seat the cookie of a request belongs to | None."""
    try:
        morsel = SimpleCookie(headers.get("Cookie") or "").get(COOKIE)
    except CookieError:
        return None
    mine = _digest(morsel.value) if morsel else ""
    return next((seat for seat, g in guests().items() if hmac.compare_digest(str(g["key"]), mine)), None)


def join(code, name):
    """-> the key of a new seat."""
    name = " ".join(str(name or "").split())[:24]
    with _lock:
        now = time.monotonic()
        _wrong[:] = [x for x in _wrong if now - x < TRIES_TIME]
        if len(_wrong) >= TRIES:
            raise HTTPException(429, t("party_wait"))
        if not _code or not hmac.compare_digest("".join(filter(str.isalnum, str(code or ""))).encode(), _code.encode()):
            _wrong.append(now)
            raise HTTPException(403, t("party_wrong_code"))
        if not name:
            raise HTTPException(400, t("party_need_name"))
        there = guests()
        key = secrets.token_urlsafe(32)
        back = next((s for s, g in there.items() if str(g["name"]).lower() == name.lower()), None)
        if back:  # another address or another browser: the same name gets its seat and its character back
            if seen(back) < AWAY:
                raise HTTPException(409, t("party_name_taken", name=name))
            rpgpaths.save_json(GUESTS_PATH, {"guests": there | {back: there[back] | {"key": _digest(key)}}})
            return key
        if len(there) >= GUESTS_MAX:
            raise HTTPException(409, t("party_full", n=GUESTS_MAX + 1))
        seat = "g" + secrets.token_hex(4)
        rpgpaths.save_json(GUESTS_PATH, {"guests": there | {seat: {"name": name, "key": _digest(key)}}})
        return key


def remove(seat):
    """The seat is free again. The character stays in the save, out of the story."""
    with _lock:
        rpgpaths.save_json(GUESTS_PATH, {"guests": {k: v for k, v in guests().items() if k != seat}})


# --------------------------------------------------------------------------
# The door
# --------------------------------------------------------------------------
def near(address):
    """The own network or a private one such as Tailscale, not the open internet."""
    try:
        ip = ipaddress.ip_address(str(address).split("%")[0])
    except ValueError:
        return False
    ip = getattr(ip, "ipv4_mapped", None) or ip
    return ip.is_private or ip.is_loopback or ip.version == 4 and ip in ipaddress.ip_network("100.64.0.0/10")


class Guests(App):
    """Like the server of the game, but for other devices: every request needs a seat, except those for getting one."""
    LOG = os.path.join(rpgpaths.SAVE_DIR, "guests.log")  # what other devices did: when joining fails, it tells where

    def trace(self, client, what):
        try:
            if os.path.getsize(self.LOG) > 200_000:
                os.replace(self.LOG, self.LOG + ".old")
        except OSError:
            pass
        with contextlib.suppress(OSError), open(self.LOG, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {client} {what}\n")
    OPEN = {("GET", "/"), ("POST", "/api/join")}

    def allowed(self, headers):  # by number only: a name could be a foreign website pointing here (DNS rebinding)
        host, origin = headers.get("Host") or "", headers.get("Origin")
        if online.host() and host == online.host():  # through the tunnel of this very game
            return not origin or origin == "https://" + host
        try:
            ipaddress.ip_address(urlsplit("//" + host).hostname or "")
        except ValueError:
            return False
        return not origin or urlsplit(origin).netloc == host

    def answer(self, method, target, headers, body=b"", client=""):
        if not _code or not near(client):
            return super().answer("", "", {})  # refused, whatever it was
        seat = seat_of(headers)
        if seat is None and (method, urlsplit(target).path) not in self.OPEN:
            return Response('{"detail": "No seat"}', "application/json", 401)
        if seat:
            _seen[seat] = time.monotonic()
        with rpgpaths.sitting(seat or NOBODY):
            return super().answer(method, target, headers, body, client)


NOBODY = "-"  # has not joined yet
door = Guests(hosts=())


def addresses():
    """Where other devices on the same network reach this one: [ip], the likely ones first."""
    found = []
    try:  # Linux and Android: every network by its name
        import array
        import fcntl
        import struct
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            buffer, size = array.array("B", bytes(4096)), 40 if sys.maxsize > 2 ** 32 else 32
            used = struct.unpack("iL", fcntl.ioctl(s.fileno(), 0x8912, struct.pack("iL", 4096, buffer.buffer_info()[0])))[0]
        raw = buffer.tobytes()
        found = [(raw[i:i + 16].split(b"\0")[0].decode(), socket.inet_ntoa(raw[i + 20:i + 24])) for i in range(0, used, size)]
    except (ImportError, OSError, ValueError):
        pass
    if not found:
        for target in ("192.168.0.1", "10.255.255.255", "100.100.100.100"):  # nothing is sent: it only asks for the way there
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                    s.connect((target, 9))
                    found.append(("", s.getsockname()[0]))
            except OSError:
                pass
    mobile = ("rmnet", "ccmni", "pdp", "wwan", "v4-rmnet")  # the phone company's network: nobody gets in from there
    usable = [(name, ip) for name, ip in found if near(ip) and not ip.startswith("127.") and not name.startswith(mobile)]
    return list(dict.fromkeys(ip for name, ip in sorted(usable, key=lambda x: (x[0].startswith(("tun", "tailscale")), not x[1].startswith("192.168.")))))


def seen(seat):
    """Seconds since the device of a seat has asked for something."""
    return time.monotonic() - _seen[seat] if seat in _seen else float("inf")


def port():
    return int(os.environ.get("NEON_ASH_PORT") or 8001) + 1000


def is_open():
    return bool(_code)


def let_in():
    """The host opens the game for others."""
    global _code
    with _lock:
        if _code:
            return
        if door.httpd is None:
            try:
                httpd = door.open(port(), "0.0.0.0")
            except OSError as e:
                raise HTTPException(409, t("party_port", port=port(), err=e))
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
        _wrong.clear()
        _code = f"{secrets.randbelow(10 ** 6):06d}"


def go_online():
    """Also for guests who are not in the same network."""
    let_in()
    online.start(port())


def shut():
    """Nobody gets in or stays in. Their seats are kept for the next time."""
    global _code
    online.stop()
    with _lock:
        _code = ""
        if door.httpd is not None:
            door.httpd.shutdown()
            door.httpd.server_close()
            door.httpd = None
    import tabletalk
    tabletalk.clear()  # whoever comes with the next code does not read what was said before


def _seconds():
    import rounds
    return rounds.seconds()


def overview():
    """For the host's settings page."""
    state = rpgpaths.load_dict(rpgpaths.STATE_PATH)
    return {"open": is_open(), "code": _code, "most": GUESTS_MAX + 1, "seconds": _seconds(), "online": online.view(),
            "urls": [f"http://{ip}:{port()}" for ip in addresses()] if is_open() else [],
            "guests": [{"seat": seat, "name": g["name"], "here": seen(seat) < AWAY, "character": (rpgpaths.player_at(state, seat) or {}).get("name")} for seat, g in guests().items()]}

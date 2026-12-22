"""Playing together over the internet: a tunnel from Cloudflare to the guests' door of party.py, and to nothing else.

cloudflared opens a connection from here to Cloudflare, which gives the game an address of its own (https://….trycloudflare.com).
No account, no change at the router, and it works in a mobile network too. The address is another one each time. What goes
through it is encrypted on the way; Cloudflare itself could read it, so the host decides about it and is told so.
"""
import atexit
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import threading
import urllib.request

import rpgpaths
from i18n import t

BIN_DIR = os.path.join(rpgpaths.SAVE_DIR, "bin")
SOURCE = "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-"
ADDRESS = re.compile(r"https://([a-z0-9-]+\.trycloudflare\.com)\b")
PATIENCE = 60  # seconds until the tunnel must be there

_lock = threading.RLock()
_tunnel = None  # the running program
_state = {"state": "off", "host": "", "error": ""}  # off, install, start, on, error


def program():
    """cloudflared: the one of the system, or the one downloaded here | None."""
    own = os.path.join(BIN_DIR, "cloudflared" + (".exe" if os.name == "nt" else ""))
    return shutil.which("cloudflared") or (own if os.path.exists(own) else None)


def _file():
    """The name of the download for this device | None."""
    chip = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64", "armv7l": "arm", "armv6l": "arm", "i686": "386"}.get(platform.machine().lower())
    if sys.platform == "win32":
        return f"windows-{chip}.exe" if chip in ("amd64", "386") else None
    if sys.platform == "darwin":
        return f"darwin-{chip}.tgz" if chip in ("amd64", "arm64") else None
    return f"linux-{chip}" if chip else None


def install():
    if os.environ.get("TERMUX_VERSION") or "com.termux" in os.environ.get("PREFIX", ""):  # Android needs its own build
        p = subprocess.run(["pkg", "install", "-y", "cloudflared"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
        if p.returncode:
            raise OSError((p.stdout.strip().splitlines() or ["?"])[-1][:300])
        return
    name = _file()
    if not name:
        raise OSError(f"{sys.platform} {platform.machine()}")
    os.makedirs(BIN_DIR, exist_ok=True)
    target = os.path.join(BIN_DIR, "cloudflared" + (".exe" if os.name == "nt" else ""))
    with urllib.request.urlopen(SOURCE + name, timeout=60) as r, open(target + ".new", "wb") as f:
        shutil.copyfileobj(r, f)
    if name.endswith(".tgz"):
        with tarfile.open(target + ".new") as pack, open(target + ".out", "wb") as f:
            shutil.copyfileobj(pack.extractfile("cloudflared"), f)
        os.replace(target + ".out", target + ".new")
    os.chmod(target + ".new", 0o755)
    os.replace(target + ".new", target)


def host():
    """The name guests from the internet come in by | ""."""
    return _state["host"]


def view():
    return {"state": _state["state"], "url": f"https://{_state['host']}" if _state["state"] == "on" else "", "error": _state["error"], "installed": program() is not None}


def start(port):
    """Opens the tunnel, in the background: view() tells how far it is."""
    with _lock:
        if _state["state"] in ("install", "start", "on"):
            return
        mine = {"state": "start" if program() else "install", "host": "", "error": ""}
        _set(mine)
    threading.Thread(target=_run, args=(mine, port), daemon=True).start()


def _set(new):
    global _state
    _state = new


def _run(mine, port):
    global _tunnel
    tunnel, last = None, ""
    try:
        if mine["state"] == "install":
            install()
        with _lock:
            if mine is not _state:  # switched off meanwhile
                return
            mine["state"] = "start"
            settings = os.path.join(BIN_DIR, "cloudflared.yml")  # somebody's own tunnel settings on this device must not be used for the game
            os.makedirs(BIN_DIR, exist_ok=True)
            with open(settings, "w", encoding="utf-8") as f:
                f.write("no-autoupdate: true\n")  # an empty one is refused
            tunnel = _tunnel = subprocess.Popen([program() or "cloudflared", "tunnel", "--no-autoupdate", "--config", settings, "--url", f"http://127.0.0.1:{port}"],
                                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, errors="replace",
                                                **({"creationflags": 0x08000000} if os.name == "nt" else {}))
        late = threading.Timer(PATIENCE, lambda: mine["state"] == "start" and tunnel.terminate())
        late.daemon = True
        late.start()
        name = ""
        for line in tunnel.stderr:
            found = ADDRESS.search(line)
            if found and found[1] != "api.trycloudflare.com":
                name = found[1]
            if " ERR " in line:
                last = line.split(" ERR ", 1)[1].strip()[:200]
            if name and "Registered tunnel connection" in line and mine["state"] == "start":
                mine.update(state="on", host=name, error="")
        late.cancel()
        tunnel.wait()
        error = t("online_ended") if mine["state"] == "on" else t("online_failed", err=last or "?")
    except (OSError, KeyError, tarfile.TarError) as e:
        error = t("online_failed", err=e)
    if mine is _state:
        mine.update(state="error", host="", error=error)


def stop():
    global _tunnel
    with _lock:
        _set({"state": "off", "host": "", "error": ""})
        if _tunnel is not None and _tunnel.poll() is None:
            _tunnel.terminate()
        _tunnel = None


atexit.register(stop)

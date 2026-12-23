#!/usr/bin/env python3
"""Starts Neon Ash and opens it in the browser. Needs nothing but Python 3.9 or newer.

    python3 start.py                 start, Ctrl+C ends it
    python3 start.py --background    start and give the terminal back
    python3 start.py --stop          end a game in the background
    python3 start.py --update        get the newest version, the save stays as it is
    --port 8001, --no-browser
"""
import os
import sys

if sys.version_info < (3, 9):
    sys.exit("Neon Ash needs Python 3.9 or newer, this is " + sys.version.split()[0])

import argparse
import json
import shutil
import subprocess
import time
import urllib.request
import webbrowser

HERE = os.path.dirname(os.path.abspath(__file__))


def ask(url, path, post=False):
    """The answer of a running game | None."""
    try:
        req = urllib.request.Request(url + path, data=b"{}" if post else None)
        with urllib.request.urlopen(req, timeout=3) as r:
            return json.loads(r.read())
    except (OSError, ValueError):
        return None


def show(url):
    if shutil.which("termux-open-url"):
        subprocess.run(["termux-open-url", url], check=False)
    elif sys.platform in ("win32", "darwin") or os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
        webbrowser.open(url)


def update(url, port, running):
    """The game replaces itself. One that was running goes on afterwards, in the background."""
    sys.path.insert(0, os.path.join(HERE, "game"))
    import update as updater
    mine = bool(running) and os.path.realpath(running.get("folder") or HERE) == os.path.realpath(HERE)  # another copy of the game may be at this port
    stopped = []

    def stop():
        if mine and ask(url, "api/stop", post=True):
            stopped.append(True)
            for _ in range(40):
                if not ask(url, "api/health"):
                    break
                time.sleep(0.25)
    try:
        updater.run(stop)
        code = 0
    except updater.Failed as e:
        print(f"The update did not work, nothing was changed.\n{e}", file=sys.stderr)
        code = 1
    if stopped:
        return subprocess.run([sys.executable, os.path.join(HERE, "start.py"), "--background", "--no-browser", "--port", str(port)], check=False).returncode or code
    return code


def main():
    p = argparse.ArgumentParser(description="Neon Ash, a cyberpunk text RPG in your browser")
    p.add_argument("--port", type=int, default=int(os.environ.get("NEON_ASH_PORT", "8001")))
    p.add_argument("--no-browser", action="store_true")
    p.add_argument("--background", action="store_true")
    p.add_argument("--stop", action="store_true", help="end a game in the background")
    p.add_argument("--update", action="store_true", help="get the newest version, the save stays as it is")
    p.add_argument("command", nargs="?", choices=["update", "stop"], help="the same without the dashes")
    a = p.parse_args()
    os.environ["NEON_ASH_PORT"] = str(a.port)
    url = f"http://127.0.0.1:{a.port}/"
    health = ask(url, "api/health") or {}
    running = health.get("game") == "Neon Ash"
    if a.update or a.command == "update":
        return update(url, a.port, health if running else None)
    if a.stop or a.command == "stop":
        print("Neon Ash ends." if running and ask(url, "api/stop", post=True) else "Neon Ash is not running.")
        return 0
    if running:
        print(f"Neon Ash is already running: {url}")
    elif a.background:
        sys.path.insert(0, os.path.join(HERE, "game"))
        import rpgpaths
        os.makedirs(rpgpaths.SAVE_DIR, mode=0o700, exist_ok=True)
        with open(os.path.join(rpgpaths.SAVE_DIR, "server.log"), "w", encoding="utf-8") as log:
            subprocess.Popen([sys.executable, os.path.abspath(__file__), "--no-browser", "--port", str(a.port)], stdout=log, stderr=log,
                             stdin=subprocess.DEVNULL, **({"creationflags": 0x00000008 | 0x08000000} if os.name == "nt" else {"start_new_session": True}))
        for _ in range(60):
            if ask(url, "api/health"):
                print(f"Neon Ash is running: {url}")
                break
            time.sleep(0.25)
        else:
            print(f"Neon Ash does not start, see {log.name}")
            return 1
    else:
        sys.path.insert(0, os.path.join(HERE, "game"))
        import server
        try:
            httpd = server.app.open(a.port)
        except OSError as e:
            print(f"Port {a.port} is in use by another program ({e}). Try: python3 start.py --port {a.port + 1}")
            return 1
        print(f"Neon Ash is running: {url}\nYour save: {server.rpgpaths.SAVE_DIR}\nCtrl+C ends it.", flush=True)
        if not a.no_browser:
            show(url)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nSee you in the rain.")
        httpd.server_close()
        if server.again:  # the restart button: new code after an update
            os.execv(sys.executable, [sys.executable, os.path.abspath(__file__), "--no-browser", "--port", str(a.port)])
        return 0
    if not a.no_browser:
        show(url)
    return 0


if __name__ == "__main__":
    sys.exit(main())

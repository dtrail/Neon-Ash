"""`neon-ash update`: the game replaces itself with the newest version, on every system in the same way.

First it asks whether there is something new at all: the music makes the download large. The new version is loaded and tried out next to
the old one, and only then the two change places. Whatever goes wrong before that, nothing has changed. The save is somewhere else
(rpgpaths.SAVE_DIR) and is not touched, and the version before stays in <folder>.old.
"""
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SOURCE = os.environ.get("NEON_ASH_SOURCE") or "https://github.com/dtrail/Neon-Ash/archive/refs/heads/main.tar.gz"
API = os.environ.get("NEON_ASH_API") or "https://api.github.com/repos/dtrail/Neon-Ash"
VERSION = ".version"  # in the folder of the game: the commit it was made from


class Failed(Exception):
    pass


def get(url, accept="*/*", timeout=15):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Neon-Ash", "Accept": accept}), timeout=timeout)


def commit_of(archive):
    """GitHub writes the commit into its archives -> the id | ""."""
    with tarfile.open(archive) as t:
        t.next()
        return str(t.pax_headers.get("comment") or "")


def installed(folder=HOME):
    try:
        with open(os.path.join(folder, VERSION), encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def newest():
    """-> the id of the newest commit | "" if GitHub does not say."""
    try:
        with get(f"{API}/commits/main", "application/vnd.github.sha") as r:
            sha = r.read(200).decode("ascii", "replace").strip()
        return sha if len(sha) == 40 and sha.isalnum() else ""
    except OSError:
        return ""


def news(old, new, most=8):
    """The titles of what has changed, newest first."""
    try:
        with get(f"{API}/compare/{old}...{new}", "application/vnd.github+json") as r:
            titles = [str(c["commit"]["message"]).splitlines()[0] for c in json.loads(r.read())["commits"]]
        return [x for x in titles if not x.startswith("Merge ")][::-1][:most]
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return []


def download(path):
    with get(SOURCE, timeout=60) as r, open(path, "wb") as f:
        size, shown = 0, -1
        while True:
            part = r.read(1 << 17)
            if not part:
                break
            f.write(part)
            size += len(part)
            if sys.stdout.isatty() and size >> 20 != shown:
                shown = size >> 20
                print(f"\r{shown} MB", end="", flush=True)
        if shown >= 0:
            print()


def unpack(archive, folder):
    """Without the outer folder. Only plain files, and nothing that would land outside."""
    with tarfile.open(archive) as t:
        for m in t:
            parts = m.name.split("/")[1:]
            if not m.isfile() or not parts or any(p in ("", ".", "..") or "\\" in p or ":" in p for p in parts):
                continue
            path = os.path.join(folder, *parts)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with t.extractfile(m) as src, open(path, "wb") as f:
                shutil.copyfileobj(src, f)
            if m.mode & 0o100 and os.name != "nt":
                os.chmod(path, 0o755)


def works(folder):
    """Does the new version start on this machine? Tried with an empty save. -> "" or what is wrong."""
    if not all(os.path.isfile(os.path.join(folder, *x)) for x in (("start.py",), ("game", "server.py"))):
        return "The download is incomplete."
    with tempfile.TemporaryDirectory() as save:
        p = subprocess.run([sys.executable, "-B", "-c", "import server"], cwd=os.path.join(folder, "game"), env=os.environ | {"NEON_ASH_SAVE": save},
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
    return "" if p.returncode == 0 else "The new version does not start here: " + (p.stderr.strip().splitlines() or ["?"])[-1]


def move(old, new):
    for n in range(20):  # Windows lets go of the files of a program that has just ended only after a moment
        try:
            os.rename(old, new)
            return
        except OSError:
            if n == 19:
                raise
            time.sleep(0.25)


def swap(fresh, stop):
    before = HOME + ".old"
    if os.path.lexists(before):
        if not os.path.isfile(os.path.join(before, "start.py")):
            raise Failed(f"{before} is not an older Neon Ash. Please rename it and start this again.")
        shutil.rmtree(before)
    stop()
    move(HOME, before)
    try:
        move(fresh, HOME)
    except OSError:
        move(before, HOME)
        raise


def with_git():
    """A folder made with git clone is updated by git, and keeps its branch. -> has anything changed?"""
    git = lambda *a: subprocess.run(["git", "-C", HOME, *a], stdin=subprocess.DEVNULL, capture_output=True, text=True)  # noqa: E731
    try:
        old = git("rev-parse", "HEAD").stdout.strip()
        p = git("pull", "--ff-only")
    except OSError:
        raise Failed("This folder was made with git, and git is missing.")
    if p.returncode:
        raise Failed("git could not update it:\n" + (p.stderr or p.stdout).strip())
    return git("rev-parse", "HEAD").stdout.strip() != old


def run(stop, force=False):
    """stop() ends a running game, just before the folders change places. -> has anything changed? Raises Failed with a reason for the player."""
    os.chdir(os.path.dirname(HOME))  # Windows does not move a folder somebody stands in
    try:
        if os.path.exists(os.path.join(HOME, ".git")):
            print(f"{HOME} is a git folder: updating it with git.")
            changed = with_git()
            if changed:
                stop()
            else:
                print("Neon Ash is up to date.")
            return changed
        old, new = installed(), newest()
        if new and new == old and not force:
            print("Neon Ash is up to date.")
            return False
        fresh = HOME + ".new"
        if os.path.lexists(fresh):  # left over from a download that was interrupted
            shutil.rmtree(fresh)
        os.makedirs(fresh)
        try:
            archive = os.path.join(fresh, "game.tar.gz")
            print("Downloading Neon Ash ...", flush=True)
            download(archive)
            commit = commit_of(archive)
            unpack(archive, fresh)
            os.remove(archive)
            wrong = works(fresh)
            if wrong:
                raise Failed(wrong)
            if commit:
                with open(os.path.join(fresh, VERSION), "w", encoding="utf-8") as f:
                    f.write(commit + "\n")
            swap(fresh, stop)
        finally:
            shutil.rmtree(fresh, ignore_errors=True)
        print("Neon Ash is updated." + "".join(f"\n- {x}" for x in (news(old, commit) if old and commit else [])), flush=True)
        return True
    except (OSError, EOFError, tarfile.TarError, subprocess.SubprocessError) as e:
        raise Failed(f"{type(e).__name__}: {e}")

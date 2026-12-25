"""Music and background sounds: files in folders, one folder for each situation. The page plays them, at random and in a loop.

    game/music/<world>/<kind>/    comes with the game (for Neon Ash)
    <save>/music/<world>/<kind>/  the player's own. It survives updates, and its files take the place of those of the game

    game/sounds/<world>/<kind>/   the same for what is heard around the player, below the music: a bar, traffic, rain. All of it optional
    <save>/sounds/<world>/<kind>/

    python3 game/music.py shrink <folder>    big files -> .m4a, about half the size of an MP3 (needs ffmpeg). The originals are kept in
                                             <save>/music-originals

kinds: see KINDS and SOUNDS. An empty folder is no problem: something that fits plays instead, or what is running goes on.
"""
import os
import random
import re
import shutil
import subprocess
import sys
import threading
import time
from urllib.parse import quote

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rpgpaths  # noqa: E402
import weather  # noqa: E402
import world  # noqa: E402

SHIPPED, OWN = rpgpaths.RPG_ROOT, rpgpaths.SAVE_DIR  # in both: music/ and sounds/
NEW = "_new"  # chosen for a world that is not made yet
KINDS = ("ambient", "combat", "boss", "danger", "bar", "title")
INSTEAD = {"boss": ("combat",), "title": ("ambient",)}  # what plays if a folder is empty, before the usual background
SOUNDS = ("street", "market", "bar", "indoors", "station", "industry", "nature", "ruins", "rain", "storm", "snow")
AROUND = {"bar": "bar", "club": "bar", "market": "market", "transit": "station", "power": "industry", "gang": "street", "nature": "nature", "ruin": "ruins", "danger": "ruins",
          "home": "indoors", "shop": "indoors", "weapons": "indoors", "clinic": "indoors", "temple": "indoors", "safehouse": "indoors", "ripperdoc": "indoors", "blackdoc": "indoors"}  # type of a place -> sound
SIMILAR = {"market": ("street",), "storm": ("rain",)}
EVERYWHERE = ("rain", "storm", "snow", "nature")  # sounds the same in every world, the streets of Neon Ash do not
FOLDERS = {"music": KINDS, "sounds": SOUNDS}
TYPES = {".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".aac": "audio/aac", ".ogg": "audio/ogg", ".opus": "audio/ogg", ".flac": "audio/flac", ".wav": "audio/wav", ".webm": "audio/webm"}
DANGEROUS = 4  # of 5: from here on a place has its own music
BITRATE, MOST = "128k", 60_000_000


def _files(folder):
    try:
        return sorted(f for f in os.listdir(folder) if os.path.splitext(f)[1].lower() in TYPES and not f.startswith("."))
    except OSError:
        return []


def tracks(where, kind, what="music"):
    """-> (folder, [file names]) of one situation: the player's own, else those of the game."""
    for root in (OWN, SHIPPED):
        found = _files(os.path.join(root, what, where, kind))
        if found:
            return os.path.join(root, what, where, kind), found
    return "", []


def collections():
    """{folder name: name to show} of everything there is: the worlds, and folders somebody has made."""
    names = {world.BUILTIN: world.builtin()["name"]} | {i: n for i, n, _ in world.own_worlds()}
    for root in (os.path.join(r, what) for r in (SHIPPED, OWN) for what in FOLDERS):
        for d in sorted(os.listdir(root)) if os.path.isdir(root) else []:
            if d != NEW and os.path.isdir(os.path.join(root, d)) and re.fullmatch(r"[\w -]+", d):
                names.setdefault(d, d)
    return names


def folders():
    """Makes the folders of all worlds, so that files only have to be put in."""
    for w in [world.BUILTIN] + [i for i, _, _ in world.own_worlds()]:
        for what, kinds in FOLDERS.items():
            for kind in kinds:
                os.makedirs(os.path.join(OWN, what, w, kind), exist_ok=True)


def move_in(world_id):
    """What was chosen in the form of the world generator belongs to the world that has come out of it."""
    for what, kinds in FOLDERS.items():
        for kind in kinds:
            folder = os.path.join(OWN, what, NEW, kind)
            for name in _files(folder):
                os.makedirs(os.path.join(OWN, what, world_id, kind), exist_ok=True)
                os.replace(os.path.join(folder, name), os.path.join(OWN, what, world_id, kind, name))


def here():
    return str(world.current().get("id") or world.BUILTIN)


def choice(world_id=None):
    """What the host has chosen for a world -> (collection, background kind). At first its own folders."""
    world_id = world_id or here()
    kept = rpgpaths.load_dict(rpgpaths.SETTINGS_PATH).get("music")
    mine = kept.get(world_id) if isinstance(kept, dict) and isinstance(kept.get(world_id), dict) else {}
    there = collections()
    return mine["set"] if mine.get("set") in there else world_id if world_id in there else world.BUILTIN, mine["base"] if mine.get("base") in KINDS else "ambient"


def choose(world_id, where=None, base=None):
    sett = rpgpaths.load_dict(rpgpaths.SETTINGS_PATH)
    kept = sett.get("music") if isinstance(sett.get("music"), dict) else {}
    mine = dict(kept.get(world_id) or {})
    if where in collections():
        mine["set"] = where
    if base in KINDS:
        mine["base"] = base
    rpgpaths.save_json(rpgpaths.SETTINGS_PATH, sett | {"music": kept | {world_id: mine}})


def situation(state, base="ambient"):
    """Which music fits what happens now."""
    import engine
    if not rpgpaths.has_character(state):
        return "title"
    foes = engine.foes(state)
    if foes:
        return "boss" if any(x.get("level") == "boss" for x in foes) else "combat"
    loc = state.get("location") if isinstance(state.get("location"), dict) else {}
    if place_type(state) == "bar":
        return "bar"
    return "danger" if engine._int(loc.get("danger_level")) >= DANGEROUS else base


def place_type(state):
    """"bar" | None if the player is at a spot that is not on the map."""
    loc = state.get("location") if isinstance(state.get("location"), dict) else {}
    nodes = (state.get("map") or {}).get("nodes") if isinstance(state.get("map"), dict) else None
    return next((n.get("type") for n in nodes or [] if isinstance(n, dict) and loc.get("node") and n.get("id") == loc["node"] and n.get("name", loc.get("name")) == loc.get("name")), None)


def _play(what, where, kind, folder, found):
    return {"key": f"{where}/{kind}", "tracks": [f"/{what}/{quote(where)}/{kind}/{quote(f)}?v={int(os.stat(os.path.join(folder, f)).st_mtime)}" for f in found]}


def around(state):
    """What is heard around the player -> [the place, the weather], like now()."""
    out, where = [], choice()[0]
    sky = weather.now(state)[0] if weather.indoors(state) is not True else None
    for kind in (AROUND.get(place_type(state)), sky) if rpgpaths.has_character(state) else (None, None):
        found = {"key": "", "tracks": []}
        for k in (kind, *SIMILAR.get(kind, ())) if kind in SOUNDS else ():
            for w in dict.fromkeys((where, world.BUILTIN) if k in EVERYWHERE else (where,)):
                folder, files = tracks(w, k, "sounds")
                if files and not found["tracks"]:
                    found = _play("sounds", w, k, folder, files)
        out.append(found)
    return out


def now(state):
    """For the page: {"key", "tracks": [addresses]}. The same key = the music goes on. What a world has no music for comes from Neon Ash."""
    where, base = choice()
    want = situation(state or {}, base)
    kinds = dict.fromkeys((want, *INSTEAD.get(want, ()), base, "ambient"))
    for where, kind in [(w, k) for w in dict.fromkeys((where, world.BUILTIN)) for k in kinds]:
        folder, found = tracks(where, kind)
        if found:
            return _play("music", where, kind, folder, found)
    return {"key": "", "tracks": []}


_air, _air_lock = {}, threading.Lock()  # "music/neon_ash/bar" -> {"url", "since", "asked"}
SILENT = 25  # seconds without a question from any device: nobody listens, the song waits where it is


def on_air(keys, over=()):
    """What plays, and since when: the same for every device, like a radio station. keys = ["music/neon_ash/bar", …], over = songs that are
    at their end. -> {"clock": now, "play": {key: {"url", "since"}}}. The pages compare their own clock with this one."""
    now, play, there = time.monotonic(), {}, collections()
    with _air_lock:
        for key in dict.fromkeys(str(k) for k in keys[:6]):
            what, where, kind = (key.split("/") + ["", ""])[:3]
            if key.count("/") != 2 or where not in there or kind not in FOLDERS.get(what, ()):
                continue
            folder, found = tracks(where, kind, what)
            urls = _play(what, where, kind, folder, found)["tracks"]
            if not urls:
                continue
            x = _air.get(key)
            if x and now - x["asked"] > SILENT:
                x["since"] += now - x["asked"]
            if not x or x["url"] not in urls or x["url"] in over and len(urls) > 1 and now - x["since"] > 3:  # the second device that asks is late
                x = _air[key] = {"url": random.choice([u for u in urls if not x or u != x["url"]] or urls), "since": now}
            x["asked"] = now
            play[key] = {"url": x["url"], "since": round(x["since"], 3)}
    return {"clock": round(time.monotonic(), 4), "play": play}


def read(where, kind, name, what="music"):
    """One file -> (bytes, type) | None. Only what is really in the list, so no name leads anywhere else."""
    if where not in collections() or kind not in FOLDERS[what]:
        return None
    folder, found = tracks(where, kind, what)
    if name not in found:
        return None
    with open(os.path.join(folder, name), "rb") as f:
        return f.read(), TYPES[os.path.splitext(name)[1].lower()]


def overview(new=False):
    """For the settings of the host. new = for the form of a world that is not made yet."""
    where, base = (NEW, "ambient") if new else choice()
    out = []
    for what, kinds in FOLDERS.items():
        for kind in kinds:
            folder, found = tracks(where, kind, what)
            out.append({"what": what, "kind": kind, "files": found, "own": bool(found) and folder.startswith(os.path.join(OWN, what))})
    return {"world": world.current().get("name"), "sets": collections(), "set": where, "base": base, "kinds": out, "folders": [os.path.join(OWN, what, where) for what in FOLDERS], "shrinks": bool(shutil.which("ffmpeg"))}


# --------------------------------------------------------------------------
# New files
# --------------------------------------------------------------------------
def add(kind, name, data, what="music", new=False):
    """A file from the settings page goes into the folder of the chosen collection -> its name."""
    name = re.sub(r"[^\w .()\[\]'&+-]+", "_", os.path.basename(str(name).replace("\\", "/"))).lstrip(". ")[-100:]
    if kind not in FOLDERS.get(what, ()) or os.path.splitext(name)[1].lower() not in TYPES or not data:
        raise ValueError(", ".join(sorted(x[1:] for x in TYPES)))
    folder = os.path.join(OWN, what, NEW if new else choice()[0], kind)
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, name)
    with open(path + ".new", "wb") as f:
        f.write(data)
    os.replace(path + ".new", path)
    small = shrink(path)
    if small:
        os.remove(path)  # a copy: the player still has the file it came from
    return os.path.basename(small or path)


def remove(kind, name, what="music", new=False):
    """Only the player's own."""
    if kind not in FOLDERS.get(what, ()):
        return
    folder, found = tracks(NEW if new else choice()[0], kind, what)
    if name in found and folder.startswith(os.path.join(OWN, what)):
        os.remove(os.path.join(folder, name))


def shrink(path):
    """A smaller .m4a next to the file, if that is worth it -> its path | None. .m4a, because every browser plays it, on iPhones too."""
    ffmpeg, small = shutil.which("ffmpeg"), os.path.splitext(path)[0] + ".m4a"
    if not ffmpeg or os.path.exists(small) or os.path.splitext(path)[1].lower() in (".m4a", ".aac", ".opus", ".ogg", ".webm"):
        return None
    try:
        p = subprocess.run([ffmpeg, "-v", "error", "-y", "-i", path, "-vn", "-c:a", "aac", "-b:a", BITRATE, "-movflags", "+faststart", "-f", "mp4", small + ".new"],
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=300)
        if p.returncode == 0 and 0 < os.path.getsize(small + ".new") < 0.8 * os.path.getsize(path):
            os.replace(small + ".new", small)
            return small
    except (OSError, subprocess.TimeoutExpired):
        pass
    if os.path.exists(small + ".new"):
        os.remove(small + ".new")
    return None


def shrink_all(folder):
    if not shutil.which("ffmpeg"):
        return print("ffmpeg is missing. Termux: pkg install ffmpeg, Debian/Ubuntu: apt install ffmpeg. MP3 files work without it.")
    keep = os.path.join(rpgpaths.SAVE_DIR, "music-originals", time.strftime("%Y%m%d-%H%M%S"))
    for at, _, _ in os.walk(folder):
        for name in _files(at):
            path = os.path.join(at, name)
            before, small = os.path.getsize(path), shrink(path)
            if small:
                there = os.path.join(keep, os.path.relpath(at, folder))
                os.makedirs(there, exist_ok=True)
                shutil.move(path, os.path.join(there, name))
                print(f"{name}: {before / 1e6:.1f} -> {os.path.getsize(small) / 1e6:.1f} MB")
            else:
                print(f"{name}: stays as it is")


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "shrink" and os.path.isdir(sys.argv[2]):
        shrink_all(sys.argv[2])
    else:
        print(__doc__)

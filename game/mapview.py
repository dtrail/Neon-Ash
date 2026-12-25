"""The fog-of-war map as an SVG.

Map data lives in state.json:
    "map": {"nodes": [{"id", "name", "type", "x": 0-100, "y": 0-100, "danger", "discovered", "visited"}],
            "edges": [["id_a", "id_b"], ...]}
Undiscovered nodes are hidden. Undiscovered nodes next to a discovered one show
as "?" (you know there is *something* down that street). No SVG filters, they are slow on
phones: the fog is done with radial-gradient "light" only.
"""

import hashlib
import json
from html import escape  # xml.sax would load the whole http and e-mail library: a third of every start
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import i18n  # noqa: E402
import rpgpaths  # noqa: E402

TYPE_STYLE = {  # type -> (emoji, colour, short glyph)
    "safehouse": ("🏠", "#4dd0e1", "H"), "bar": ("🍸", "#ce93d8", "B"), "shop": ("🛒", "#aed581", "S"),
    "ripperdoc": ("💉", "#ef9a9a", "R"), "blackdoc": ("☣️", "#ff5252", "R"), "market": ("💰", "#ffd54f", "M"), "transit": ("🚉", "#90caf9", "T"),
    "corp": ("🏢", "#b0bec5", "C"), "gang": ("☠️", "#ff8a65", "G"), "danger": ("⚠️", "#ff5252", "!"),
    "fixer": ("🤝", "#80cbc4", "F"), "clinic": ("🏥", "#ef9a9a", "+"), "club": ("🎶", "#f48fb1", "K"),
    "home": ("🏠", "#4dd0e1", "H"), "weapons": ("⚔️", "#aed581", "W"), "power": ("🏰", "#b0bec5", "P"), "temple": ("🕯️", "#b39ddb", "A"),
    "nature": ("🌲", "#81c784", "N"), "ruin": ("🏚️", "#bcaaa4", "X"),
}
DEFAULT_STYLE = ("📌", "#e0e0e0", "•")
W, H = 400, 480  # upright like the phone: a page of its own


def map_data(state):
    m = state.get("map") if isinstance(state.get("map"), dict) else {}
    nodes = [n for n in (m.get("nodes") or []) if isinstance(n, dict) and n.get("id")]
    edges = [e for e in (m.get("edges") or []) if isinstance(e, (list, tuple)) and len(e) == 2]
    loc = state.get("location")
    here = (loc.get("node") or (loc.get("between") or [None])[0]) if isinstance(loc, dict) else None  # between: old saves
    if not here and nodes:
        name = loc.get("name") if isinstance(loc, dict) else loc
        here = next((n["id"] for n in nodes if n.get("name") == name), None)
    return nodes, edges, here


def has_map(state):
    return bool(map_data(state)[0])


def neighbours(edges, node_id):
    return [b if a == node_id else a for a, b in edges if node_id in (a, b)]


def route(state, start_id, target_id):
    """Shortest path over DISCOVERED places -> [node ids] incl. start, or None."""
    nodes, edges, _ = map_data(state)
    known = {n["id"] for n in nodes if n.get("discovered")}
    if target_id not in known:
        return None
    prev = {s: None for s in [start_id] if s in known}
    todo = list(prev)
    while todo:
        cur = todo.pop(0)
        if cur == target_id:
            path = []
            while cur is not None:
                path.append(cur)
                cur = prev[cur]
            return path[::-1]
        for nb in neighbours(edges, cur):
            if nb in known and nb not in prev:
                prev[nb] = cur
                todo.append(nb)
    return None


def hinted(nodes, edges):
    """Undiscovered nodes adjacent to a discovered one (shown as '?')."""
    disc = {n["id"] for n in nodes if n.get("discovered")}
    return {n["id"] for n in nodes if not n.get("discovered") and any(x in disc for x in neighbours(edges, n["id"]))}


def mates(state):
    """Playing together: those who are at another place -> [(name, node id)]."""
    here = rpgpaths.spot_of(state, state.get("seat") or rpgpaths.HOST)
    out = []
    for s, p in rpgpaths.others(state):
        if rpgpaths.spot_of(state, s) != here:
            out.append((str(p.get("name") or "?"), map_data(rpgpaths.seated(rpgpaths.unseated(state), s))[2]))
    return out


def version(state):
    nodes, edges, here = map_data(state)
    # everything the picture shows: names (language switch, new game), positions, roads, legend language
    raw = json.dumps([nodes, edges, here, mates(state), state.get("location"), H, i18n.current(state)], sort_keys=True, default=str)
    return hashlib.sha1(raw.encode()).hexdigest()[:5]


def _xy(n):
    x = min(100, max(0, float(n.get("x", 50))))
    y = min(100, max(0, float(n.get("y", 50))))
    return 30 + x / 100 * (W - 60), 30 + y / 100 * (H - 70)


def svg(state):
    nodes, edges, here = map_data(state)
    loc = state.get("location") if isinstance(state.get("location"), dict) else {}
    spot = str(loc.get("name") or "") if here and loc.get("name") != next((n.get("name") for n in nodes if n["id"] == here), None) else ""  # near the place, not in it
    by_id = {n["id"]: n for n in nodes}
    hint = hinted(nodes, edges)
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W * 2}" height="{H * 2}">',
           '<defs><radialGradient id="light" cx="50%" cy="50%" r="50%">'
           '<stop offset="0%" stop-color="#1d3a4a" stop-opacity="0.95"/>'
           '<stop offset="100%" stop-color="#1d3a4a" stop-opacity="0"/></radialGradient></defs>',
           f'<rect width="{W}" height="{H}" fill="#070b12"/>']
    for gx in range(0, W, 25):
        out.append(f'<line x1="{gx}" y1="0" x2="{gx}" y2="{H}" stroke="#0f1724" stroke-width="1"/>')
    for gy in range(0, H, 25):
        out.append(f'<line x1="0" y1="{gy}" x2="{W}" y2="{gy}" stroke="#0f1724" stroke-width="1"/>')
    for n in nodes:  # light around known places = the fog lifts there
        if n.get("discovered"):
            x, y = _xy(n)
            out.append(f'<circle cx="{x:.0f}" cy="{y:.0f}" r="{70 if n.get("visited") else 50}" fill="url(#light)"/>')
    for a, b in edges:
        na, nb = by_id.get(a), by_id.get(b)
        if not na or not nb:
            continue
        da, db = na.get("discovered"), nb.get("discovered")
        if not (da or db):
            continue
        (x1, y1), (x2, y2) = _xy(na), _xy(nb)
        style = 'stroke="#4dd0e1" stroke-opacity="0.55" stroke-width="2"' if da and db else \
                'stroke="#4dd0e1" stroke-opacity="0.25" stroke-width="2" stroke-dasharray="4,5"'
        out.append(f'<line x1="{x1:.0f}" y1="{y1:.0f}" x2="{x2:.0f}" y2="{y2:.0f}" {style}/>')
    near = ' stroke-dasharray="7,4"' if spot else ""
    for n in nodes:
        x, y = _xy(n)
        if n["id"] in hint:
            out.append(f'<circle cx="{x:.0f}" cy="{y:.0f}" r="9" fill="#0b1220" stroke="#37474f" stroke-dasharray="2,3"/>'
                       f'<text x="{x:.0f}" y="{y + 4:.0f}" font-size="11" fill="#546e7a" text-anchor="middle" '
                       f'font-family="sans-serif">?</text>')
            continue
        if not n.get("discovered"):
            continue
        _, colour, glyph = TYPE_STYLE.get(n.get("type"), DEFAULT_STYLE)
        filled = n.get("visited") or n["id"] == here
        if n["id"] == here:
            out.append(f'<circle cx="{x:.0f}" cy="{y:.0f}" r="17" fill="none" stroke="#ff2e88" stroke-width="3.5"{near}/>')
            if spot:
                out.append(f'<text x="{x:.0f}" y="{y - 22:.0f}" font-size="9.5" text-anchor="middle" font-family="sans-serif" fill="#ff2e88">{escape(spot[:32])}</text>')
        out.append(f'<circle cx="{x:.0f}" cy="{y:.0f}" r="10" fill="{colour if filled else "#0b1220"}" '
                   f'stroke="{colour}" stroke-width="2"/>')
        out.append(f'<text x="{x:.0f}" y="{y + 4:.0f}" font-size="10" font-weight="bold" text-anchor="middle" '
                   f'font-family="sans-serif" fill="{"#070b12" if filled else colour}">{escape(glyph)}</text>')
        label = escape(str(n.get("name", n["id"])).split(" – ")[0])
        out.append(f'<text x="{x:.0f}" y="{y + 26:.0f}" font-size="9.5" text-anchor="middle" font-family="sans-serif" '
                   f'fill="{"#ffffff" if n["id"] == here else "#b0bec5"}">{label}</text>')
    for n, (name, node) in enumerate(mates(state)):
        if node in by_id:
            x, y = _xy(by_id[node])
            out.append(f'<circle cx="{x + 15:.0f}" cy="{y - 12 + 16 * n:.0f}" r="7" fill="#ffd54f"/><text x="{x + 25:.0f}" y="{y - 9 + 16 * n:.0f}" font-size="9.5" font-family="sans-serif" fill="#ffd54f">{escape(name[:16])}</text>')
    known = sum(1 for n in nodes if n.get("discovered"))
    out.append(f'<text x="10" y="{H - 10}" font-size="10" font-family="sans-serif" fill="#607d8b">'
               + escape(i18n.t('map_caption', i18n.current(state), known=known, total=len(nodes))) + '</text>')
    out.append("</svg>")
    return "\n".join(out)

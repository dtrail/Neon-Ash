"""What is between a player and the people of the world: how they feel about the player, and what the player owes them.
It is kept with each player: player["ties"] = {"Juna": {"mood": -3 to 3, "why": "…", "owes": [{"what": "bar tab", "amount": 30}]}}.
Words settle nothing: a debt goes when money was booked, or for a favour when something was really done."""
import re

import rpgpaths

MOODS = {-3: "hates", -2: "is angry with", -1: "is annoyed with", 1: "likes", 2: "trusts", 3: "would do anything for"}
MOST = 5  # debts with one person
DUE = re.compile(r"\b(?:tab|bill|check|drinks?|meal|room|fare|repair\w*|rechnung|zeche|deckel|getränke?|essen|zimmer|fahrt|reparatur\w*|miete|rent)\b", re.I)  # to be paid before one leaves


def of(p):
    t = (p or {}).get("ties")
    return t if isinstance(t, dict) else {}


def find(p, name, make=False):
    """-> (the name as it is stored, the entry | None)."""
    from engine import same
    ties = of(p)
    key = next((k for k in ties if same(k, name)), None)
    if key is None and make:
        p["ties"] = ties
        key, ties[name] = name, {}
    return key or name, ties.get(key)


def debts(t):
    return [d for d in (t or {}).get("owes") or [] if isinstance(d, dict)]


def money(t):
    return sum(d["amount"] for d in debts(t) if isinstance(d.get("amount"), int))


def owe(p, name, amount=None, what=""):
    """-> did anything change? The same debt told once more is not a second one."""
    name, t = find(p, name, make=True)
    have, what = debts(t), " ".join(str(what).split())[:60]
    alike = lambda d: not what or not d.get("what") or bool(set(re.findall(r"\w{3,}", what.lower())) & set(re.findall(r"\w{3,}", d["what"].lower())))  # noqa: E731
    for d in have:
        if d.get("amount") == amount and alike(d) or (d.get("amount") is None) != (amount is None) and alike(d):
            new = d | ({"amount": amount} if amount else {}) | ({"what": what} if what and not d.get("what") else {})
            changed = new != d
            d.update(new)
            return changed
    if len(have) >= MOST:
        return False
    t["owes"] = have + [{"what": what} | ({"amount": amount} if amount else {})]
    return True


def settle(p, name, paid, done):
    """paid = money that went away in this turn, done = something else really happened (a roll that worked, a finished job).
    -> (what is settled now, money used for it)."""
    name, t = find(p, name)
    gone, left, used = [], [], 0
    for d in debts(t):
        n = d.get("amount")
        if n and paid - used >= n:
            used += n
            gone.append(d)
        elif n and paid - used > 0:
            gone.append(d | {"amount": paid - used})
            left.append(d | {"amount": n - (paid - used)})
            used = paid
        elif not n and (paid > used or done):
            gone.append(d)
        else:
            left.append(d)
    if gone:
        t["owes"] = left
        if not left:
            t.pop("owes")
    return gone, used


def feel(p, name, better, why=""):
    name, t = find(p, name, make=True)
    old = t.get("mood") if isinstance(t.get("mood"), int) else 0
    t["mood"] = max(-3, min(3, old + (1 if better else -1)))
    if why:
        t["why"] = " ".join(str(why).split())[:120]
    return t["mood"] != old


def walked_out(state, before):
    """Whoever was there and is not any more has been left: with an open bill they do not like that. before = who was there."""
    from engine import present, same
    left, out = [x["name"] for x in before if x.get("how") == "here" and not any(same(x["name"], y["name"]) for y in present(state))], []
    for p in [state.get("player") or {}, *(q for _, q in rpgpaths.beside(state))]:
        for name in left:
            name, t = find(p, name)
            open_ = [d for d in debts(t) if DUE.search(str(d.get("what"))) and not d.get("left")]
            for d in open_:
                d["left"] = True
            if open_:
                feel(p, name, False, "left without paying")
                out.append(name)
    return out


def told(p, who, cash):
    """For the game master: 'Juna is annoyed with Ahmed (left without paying); Ahmed owes Juna 30 Cr (bar tab)'."""
    out = []
    for name, t in list(of(p).items())[-12:]:
        if not isinstance(t, dict):
            continue
        if t.get("mood"):
            out.append(f"{name} {MOODS[max(-3, min(3, t['mood']))]} {who}" + (f" ({t['why']})" if t.get("why") else ""))
        out += [f"{who} owes {name} " + (cash(d["amount"]) if d.get("amount") else "something, no price named yet") + (f" ({d['what']})" if d.get("what") else "") for d in debts(t)]
    return "; ".join(out)

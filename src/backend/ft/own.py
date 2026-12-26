"""Money moved between your own accounts, when the statements do not say it on their own.

A transfer of yours is two rows, one in each bank. ft/classify.py puts them together when it knows that one of them is yours. Here is
the rest, for somebody who has just arrived:

  * the other bank was imported before, on its own: its half is already stored, and this row completes it (`complete`)
  * nothing says that they are yours, because the app does not know your name: the pair is shown and you say it (`questions`)

Nothing is decided here by a coincidence of amounts alone: one of the halves is known to be yours, or the user is asked."""
import re
from collections import defaultdict
from datetime import datetime

from .categories import original_description
from .readers.base import because, is_company, own_transfer
from .util import minor, norm

ELSEWHERE = "?"             # what the review says for "the other bank is not here yet"
WAY = {"expense": "out", "income": "in"}
OTHER = {"out": "in", "in": "out"}
_MOVED = re.compile(r"\b(transf\w*|traspas\w*|bank transfer|top-?up|recarga)\b|^(to|from|desde|para)\s+\w", re.I)


def _day(iso):
    return datetime.strptime(iso[:10], "%Y-%m-%d")


def _words(name):
    return {norm(w) for w in re.split(r"[\W_]+", name or "") if len(w) > 1}


def _same_person(a, b):
    """'JANE DOE' and 'Doe Smith Jane'. A name that is missing contradicts nothing."""
    a, b = _words(a), _words(b)
    return not a or not b or len(a & b) >= min(2, len(a), len(b))


def names_a_bank(text, but, banks) -> bool:
    """`banks`: {key: name}. Does the text have the name of another bank than `but`?"""
    squashed = norm(text)
    return any(len(norm(name)) > 4 and norm(name) in squashed for key, name in banks.items() if key != but)


def as_said(entries, own) -> list:
    """The rows that the user said that are between accounts of theirs."""
    return [because(own_transfer(e["_legs"][0], None), "You said that it is between your accounts.")
            if own and e["id"] in own and e["kind"] in WAY else e for e in entries]


def _way(e):
    return e["_dir"] if e["kind"] == "transfer" else WAY.get(e["kind"])


def _is_known(e) -> bool:
    """A transfer of yours of which only one side is sure."""
    return e["kind"] == "transfer" and not e["_internal_only"] and len(e["_legs"]) == 1


def _may_be(e) -> bool:
    return e["kind"] in WAY and not e.get("trade") and not e.get("rule") and not e["_legs"][0].extra.get("part") and bool(e.get("_bank_transfer") or e.get("person"))


def _closest(options, window):
    """[(days, account, thing)] -> the thing, if the closest ones are all of the same account."""
    near = sorted((o for o in options if o[0] <= window), key=lambda o: o[0])
    best = [o for o in near if o[0] == near[0][0]]
    return best[0][2] if best and len({o[1] for o in best}) == 1 else None


class _Stored:
    """Halves that are already saved: transfers without one of their accounts, and what looks like a transfer but was saved as spending or income."""

    def __init__(self, existing, banks):
        self.open, self.loose = defaultdict(list), defaultdict(list)
        for t in existing.get("transfers", []):
            if t.get("id") and bool(t.get("from")) != bool(t.get("to")):
                way = "out" if t.get("from") else "in"
                self.open[(way, minor(t["amount"]))].append(dict(t, account=t.get("from") or t.get("to"), text=t.get("transaction") or "", way=way))
        bank_of = {a["account"]: a.get("bank") for a in existing.get("accounts", [])}
        for section, field, way in (("expenses", "expense", "out"), ("incomes", "income", "in")):
            for r in existing.get(section, []):
                text = original_description(r.get(field))
                if r.get("id") and not r.get("typed") and r["amount"] > 0 and (_MOVED.search(text) or names_a_bank(text, bank_of.get(r["account"]), banks)):
                    self.loose[(way, minor(r["amount"]))].append(dict(r, text=text, way=way))

    def find(self, pool, e, window, fits=lambda r: True):
        mine = e["_legs"][0].source
        return _closest([(abs((_day(r["date"]) - _day(e["date"])).days), r["account"], r) for r in pool[(OTHER[_way(e)], minor(e["amount"]))]
                         if r["account"] != mine and fits(r)], window)


def complete(entries, existing, window, banks) -> list:
    """The new rows whose other half is already stored become the whole transfer. Returns the stored halves, to put it in their place."""
    stored, repairs = _Stored(existing, banks), []
    new = [e for e in entries if e["status"] == "new" and not e.get("_sure") and (_is_known(e) or _may_be(e))]
    for e in sorted(new, key=lambda e: (not _is_known(e), e["date"])):
        side = "to" if _way(e) == "out" else "from"
        told = e[side] if e["kind"] == "transfer" and e[side + "_conf"] == "certain" else None
        fits = lambda r: told in (None, r["account"])
        for pool, sure in ((stored.open, True), *([(stored.loose, False)] if _is_known(e) else [])):
            half = stored.find(pool, e, window, fits)
            if half:
                break
        else:
            continue
        pool[(half["way"], minor(half["amount"]))].remove(half)
        mine, theirs = e["_legs"][0].source, half["account"]
        src, dst = (mine, theirs) if side == "to" else (theirs, mine)
        e.update({"kind": "transfer", "account": None, "from": src, "to": dst, "from_conf": "certain", "to_conf": "certain", "conf": "matched" if sure else "check",
                  "needs_input": False, "ask": False, "category": None, "why": [f"The other half is already here, from {theirs}."]})
        e["notes"] = [n for n in e["notes"] if not n.startswith("pick the ")]
        if not sure:
            e["notes"].append(f"in {theirs} it was saved as {'spending' if half['way'] == 'out' else 'income'} - this transfer takes its place")
        repairs.append({"entry_id": e["id"], "transfer_id": half["id"], "transfer": half["text"], "date": half["date"][:10], "amount": half["amount"], "half": True, "account": theirs})
    return repairs


def _named(e):
    return e.get("_name") or e.get("person") or ""


def questions(entries, existing, rules, window, banks, said) -> list:
    """What may be yours and nobody has said: [{"names", "pairs": [{"ids", "from", "to", "amount", "date"}]}]. With a name there is one question for all
    its pairs, "is this you?". Without it, one for each pair."""
    known = {norm(k) for k in rules.get("people", {})} | {norm(k) for k in rules.get("_learned_people", {})}
    known |= {norm(v.get("label")) for v in rules.get("people", {}).values()} | {norm(n) for n in said.get("not_me", ())}
    ready = [e for e in entries if e["status"] == "new" and not e.get("_sure") and _may_be(e) and e["id"] not in said.get("other", ()) and not (
        _named(e) and norm(_named(e)) in known)]
    stored, outs, ins, used, found = _Stored(existing, banks), [], [], set(), []
    for e in sorted(ready, key=lambda e: e["date"]):
        (outs if _way(e) == "out" else ins).append(e)
    for o in outs:
        src = o["_legs"][0].source
        i = _closest([(abs((_day(i["date"]) - _day(o["date"])).days), i["_legs"][0].source, i) for i in ins
                      if i["id"] not in used and i["_legs"][0].source != src and minor(i["amount"]) == minor(o["amount"]) and _same_person(_named(i), _named(o))], window)
        if i:
            used |= {o["id"], i["id"]}
            found.append(([o, i], src, i["_legs"][0].source, o))
    for e in outs + ins:
        half = e["id"] not in used and stored.find(stored.loose, e, window)
        if half:
            stored.loose[(half["way"], minor(half["amount"]))].remove(half)
            mine = e["_legs"][0].source
            found.append(([e], *((mine, half["account"]) if _way(e) == "out" else (half["account"], mine)), e))
    out, by_name = [], {}
    for halves, src, dst, e in sorted(found, key=lambda f: f[3]["date"]):
        names = list(dict.fromkeys(n for n in map(_named, halves) if n))
        pair = {"ids": [h["id"] for h in halves], "from": src, "to": dst, "amount": e["amount"], "date": e["date"]}
        q = next((by_name[norm(n)] for n in names if norm(n) in by_name), None)
        if not q:
            q = {"names": [], "pairs": []}
            out.append(q)
        q["pairs"].append(pair)
        for n in names:
            if norm(n) not in {norm(x) for x in q["names"]}:
                q["names"].append(n)
            by_name[norm(n)] = q
    return out


def owner(joined) -> list:
    """The names of the user, if the same one moved money between their banks more than once (plan["joined"])."""
    names = next((q["names"] for q in joined if q["names"] and len(q["pairs"]) > 1), [])
    return names[:1] if len({norm(n) for n in names}) == 1 else names


def who(entries, rules, said) -> list:
    """The people of the transfers, the most frequent first: without your name, one of them may be you."""
    if rules.get("own_names") or said.get("nobody"):
        return []
    known = {norm(k) for k in rules.get("people", {})} | {norm(k) for k in rules.get("_learned_people", {})} | {norm(n) for n in said.get("not_me", ())}
    times = {}
    for e in entries:
        name = _named(e) if e["status"] == "new" and _may_be(e) else ""
        if name and norm(name) not in known and not is_company(name):
            times.setdefault(norm(name), [name, 0])[1] += 1
    return [name for name, _ in sorted(times.values(), key=lambda t: -t[1])][:6]

"""The lines of the bank statements, as the database keeps them: what each movement comes from.

Only for a storage that keeps them (see Storage.keeps_lines). They have names and IBANs of other people, so they travel
in plan["statement"], which stays on the server: the app takes it out of every answer.

  {"files":   [{"file", "bank", "from", "to", "sha256"}],
   "lines":   [{"file": index, "bank", "row", "key", ...}],     "bank" is the account, by its name; amounts in cents, with sign, as the bank shows them
   "trades":  {id: trade},      those whose reference the bank already used for another one: saved only if you import them
   "entries": {entry id: [{"lines": [[line index, part]], "stored": movement id it was matched with, "fuzzy"}]}}

An entry id has a list because two rows can, very rarely, get the same one: they are in the order of plan["entries"].
"""
import hashlib
from collections import Counter

from .util import minor

FIELDS = ("date", "time", "amount", "fee", "description", "balance")       # what makes two lines the same one


def content(line: dict) -> str:
    return hashlib.sha256("|".join(str(line[f]) for f in FIELDS).encode()).hexdigest()[:20]


def _line(leg, file_index):
    day, _, time = leg.date.partition("T")
    gross = leg.extra.get("gross_amount")               # an income is read without its tax, the bank shows it whole
    return {"file": file_index, "bank": leg.source, "row": leg.row, "date": day, "time": time or None,
            "amount": minor(leg.amount if gross is None else gross), "fee": minor(leg.fee),
            "balance": None if leg.balance_after is None else minor(leg.balance_after), "description": leg.description,
            "raw_type": leg.raw_type or None, "counterparty": leg.counterparty or None, "iban": leg.counterparty_iban or None,
            "mcc": leg.extra.get("mcc") or None, "trade": (leg.extra.get("trade") or {}).get("id"), **({"raw": leg.raw} if leg.raw else {})}


def read_lines(legs, files) -> list:
    """The bank's own reference is the key. Without one, a hash of the content and a counter: two identical coffees in
    one statement are two lines, and the same statement uploaded again gives the same two keys.
    "raw" is another key, that only some lines have: the row as the bank wrote it. It is the same whatever columns the user chooses."""
    index = {f["file"]: i for i, f in enumerate(files)}
    lines, times = [], Counter()
    for leg in legs:
        line = _line(leg, index[leg.file])
        if leg.ref:
            line["key"] = "ref:" + leg.ref
        else:
            same = (line["bank"], content(line))
            times[same] += 1
            line["key"] = f"hash:{same[1]}:{times[same]}"
        if leg.raw:
            same = (line["bank"], "raw", leg.raw)
            times[same] += 1
            line["raw"] = f"{leg.raw}:{times[same]}"
        lines.append(line)
    return lines


def separate_trades(legs, lines, seen, ledger) -> dict:
    """A trade is known by its bank reference. If the bank used the same one for a different trade, this one gets its own
    id, or it would take the place of the other in the ledger. Returns the ones that nobody has accepted yet."""
    what = lambda t: tuple(t[k] for k in ("date", "side", "asset", "shares", "amount"))
    known, pending = {ref: what(t) for ref, t in ledger.items()}, {}
    for leg, line, said in zip(legs, lines, seen):
        t = leg.extra.get("trade")
        if not t:
            continue
        if said["key"] != line["key"] and known.get(t["id"], what(t)) != what(t):
            t = leg.extra["trade"] = dict(t, id=said["key"].partition(":")[2])
            line["trade"] = t["id"]
            if said["changed"]:
                pending[t["id"]] = t
        known.setdefault(t["id"], what(t))
    return pending


def links(entries, legs) -> list:
    """For each entry, the lines it comes from: [[line index, part]]. A sale gives its result, and a row with a fee its
    fee, from the same line."""
    where = {(leg.file, leg.row): i for i, leg in enumerate(legs)}
    return [[[where[(leg.file, leg.row)], "result" if (e.get("trade") or {}).get("role") == "result" else leg.extra.get("part", "main")]
             for leg in e["_legs"]] for e in entries]

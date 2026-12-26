"""Movements typed by hand that later come in a statement.

The text never helps ("Taxi" is "FREENOW*1111" for the bank), and neither does the type: cash from a machine is typed as a
transfer to Cash, and the bank shows a card payment. What has to agree is what the bank saw: money that leaves or enters
one of its accounts. So each typed movement is one or two of those, and each one can be behind a single bank row:

  * the amount and the direction are the same, and the days are close (people type it later, banks charge it later)
  * the closest pairs go first, and one typed coffee takes one of two equal coffees: the other is a new movement
  * it is always shown in the review, with the choice of saying "this is a different one". Nothing is hidden

A transfer between two of your banks that is read from both statements at once needs a typed transfer between the same two.
If it was typed as a plain expense or income, only half is there, and the transfer takes its place.
"""
from collections import defaultdict
from datetime import datetime

from .categories import merchant, original_description, split_note
from .util import minor

DAYS = 3
TEXT = {"expenses": "expense", "incomes": "income", "transfers": "transaction"}
OUT, IN = -1, 1


def _day(iso):
    return datetime.strptime(iso[:10], "%Y-%m-%d")


def sides(section, r) -> list:
    """[(account, direction)] of a stored movement."""
    if section == "transfers":
        return [(r.get("from"), OUT), (r.get("to"), IN)]
    return [(r.get("account"), IN if section == "incomes" or r["amount"] < 0 else OUT)]


def _bank_sides(e) -> list:
    """[(account, direction, day)] of an entry: one for each bank row it comes from."""
    if e["kind"] == "transfer":
        return [(leg.source, OUT if leg.amount < 0 else IN, _day(leg.date)) for leg in e["_legs"]]
    return [(e["account"], OUT if e["kind"] == "expense" else IN, _day(e["date"]))]


class Typed:
    def __init__(self, existing: dict, tied: dict):
        """`tied`: {movement id: banks it already has a row from}. That side of the movement is settled."""
        self.records, self.order, self.free, self.settled = {}, {}, defaultdict(set), set()
        for section in TEXT:
            for r in existing.get(section, []):
                if not r.get("typed"):
                    continue
                known = tied.get(r["id"], set())
                if known:
                    self.settled.add(r["id"])
                self.records[r["id"]], self.order[r["id"]] = (section, r), len(self.order)
                for account, way in sides(section, r):
                    if account and account not in known:
                        self.free[(account, way, minor(abs(r["amount"])))].add(r["id"])

    def others(self, existing: dict) -> dict:
        """The stored data without what is matched here. One that is already tied to a bank row is like any other."""
        return {s: [r for r in rows if r.get("id") not in self.records or r["id"] in self.settled] if s in TEXT else rows
                for s, rows in existing.items()}

    def _candidates(self, e, limit):
        """[(days apart, id)] of the typed movements that can be this whole entry."""
        cents = minor(e["amount"])
        mine = _bank_sides(e)
        ids = set.intersection(*(self.free.get((account, way, cents), set()) for account, way, _ in mine))
        for rid in ids:
            section, r = self.records[rid]
            if section == "transfers" and e["kind"] == "transfer" and any(
                    e[side] and e[side + "_conf"] == "certain" and e[side] != r[side] for side in ("from", "to")):
                continue                            # both say where the money went, and it is not the same place
            gap = max(abs((day - _day(r["date"])).days) for _, _, day in mine)
            if gap <= limit:
                yield gap, rid

    def match(self, entries, limit=DAYS) -> None:
        """Flag the entries that are a typed movement, the closest pairs first."""
        pairs = []
        for n, e in enumerate(entries):
            if e["status"] == "new" and not e.get("_sure"):
                shop = merchant(e["description"])
                for gap, rid in self._candidates(e, limit):
                    section, r = self.records[rid]
                    same = bool(shop) and merchant(original_description(r[TEXT[section]])) == shop
                    pairs.append((gap, not same, n, self.order[rid], e, rid))
        for *_, e, rid in sorted(pairs, key=lambda p: p[:4]):
            keys = [(account, way, minor(e["amount"])) for account, way, _ in _bank_sides(e)]
            if e["status"] != "new" or any(rid not in self.free[k] for k in keys):
                continue
            for k in keys:
                self.free[k].discard(rid)
            section, r = self.records[rid]
            text = original_description(r[TEXT[section]])
            e.update(status="duplicate", _stored=rid, dup_fuzzy=True, same_as=describe(section, r))
            e["notes"].append(f"you added this one by hand as '{text}' ({r['date'][:10]}) - tick it if it is a different movement")

    def replaced(self, entries) -> list:
        """Repairs for the transfers read from both banks of which half was typed as an expense or an income."""
        found = []
        for e in entries:
            if e["status"] != "new" or e["kind"] != "transfer" or len(e["_legs"]) < 2:
                continue
            for account, way, day in _bank_sides(e):
                key = (account, way, minor(e["amount"]))
                near = sorted((abs((day - _day(self.records[i][1]["date"])).days), i) for i in self.free.get(key, ())
                              if self.records[i][0] != "transfers")
                if not near or near[0][0] > DAYS:
                    continue
                rid = near[0][1]
                self.free[key].discard(rid)
                section, r = self.records[rid]
                text = r[TEXT[section]]
                found.append({"entry_id": e["id"], "transfer_id": rid, "transfer": text, "date": r["date"][:10], "amount": abs(r["amount"]),
                              "typed": True})
                e["conf"] = "check"
                e["notes"].append(f"you added half of this transfer by hand ({text}) - importing it takes its place")
        return found


def describe(section, r, typed=True) -> dict:
    """The stored movement that an entry looks like, for the review."""
    base, note = split_note(r[TEXT[section]])
    where = f"{r['from']} → {r['to']}" if section == "transfers" else r["account"]
    return {"text": base, "note": note, "date": r["date"][:10], "account": where, "typed": typed}

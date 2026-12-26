"""Turn raw bank legs into entries (expense / income / transfer) and pair up internal transfers.

Key idea: a transfer between two of your own accounts shows up in *both* statements (an outflow in one,
an inflow in the other). We (1) classify each leg on its own using rules, (2) pair legs across accounts by
amount + date window, and (3) only ask the user about what is still ambiguous.
"""
from datetime import datetime
from typing import List

from .models import Leg
from .own import as_said, names_a_bank
from .readers import READERS
from .user_rules import apply


def _day(iso: str) -> datetime:
    return datetime.strptime(iso[:10], "%Y-%m-%d")


def classify_legs(legs: List[Leg], rules: dict, readers: dict = READERS, auto=False) -> List[dict]:
    read = lambda leg: [e["_instead"] if e.get("_auto") and not auto else e for e in readers[leg.bank].classify(leg, rules)]
    entries = [e for leg in legs for e in apply(leg, read(leg), rules.get("_rules"))]
    with_savings = {leg.bank for leg in legs if leg.extra.get("product")}
    for e in entries:           # 'To EUR Savings' looks like a person, until the statement of the savings comes with it
        if e["person"] and e["_legs"][0].bank in with_savings:
            e["_bank_transfer"] = True
    banks = {r.key: r.name for r in readers.values()}
    for e in entries:           # 'REVOLUT**1111' in the statement of another bank: it may be the money that got to that account
        if e["kind"] in ("expense", "income") and not e.get("trade") and not e["_legs"][0].extra.get("part") and names_a_bank(e["description"], e["_legs"][0].bank, banks):
            e["_bank_transfer"] = True
    for e in entries:
        e["why"] = e.get("why") or [_plain_why(e)]
    return entries


def _plain_why(e) -> str:
    """The reason of what no rule, answer or account number decided."""
    if e["_legs"][0].extra.get("part"):
        return "The bank charged it in the same row."
    if e["_internal_only"]:
        return "It is a purchase or a sale of investments."
    if e["kind"] == "transfer":
        return "The text says that it is between accounts of yours."
    if e["kind"] == "refund":
        return "The bank says that it is a refund."
    return f"Money that {'goes out' if e['kind'] == 'expense' else 'comes in'}, and nothing says that the other account is yours."


def _compat(side, acc, conf) -> bool:
    return side is None or side == acc or conf == "hint"


def pair_transfers(entries: List[dict], rules: dict) -> List[dict]:
    """Merge the outflow leg and inflow leg of the same internal transfer into one entry."""
    window = int(rules.get("match_window_days", 3))
    cand = [e for e in entries if e["kind"] == "transfer" and not e["_internal_only"] and len(e["_legs"]) == 1]
    # Your rule says that it is something else, but the other statement can still prove that it was a transfer of yours
    proven = [dict(e["_instead"], _against=True) for e in entries if e["kind"] != "transfer" and (e.get("_instead") or {}).get("kind") == "transfer"]
    cand += proven
    proven = {e["id"] for e in proven}
    # A statement that only says "TRANSFER" can be the other half of an own transfer seen elsewhere. It is only
    # used against a transfer already known to be yours, never against another anonymous row.
    anon = [dict(e, _dir="out" if e["kind"] == "expense" else "in", _anon=True,
                 **({"from": e["account"], "from_conf": "certain"} if e["kind"] == "expense"
                    else {"to": e["account"], "to_conf": "certain"}))
            for e in entries if e.get("_bank_transfer") and e["kind"] != "transfer" and e["id"] not in proven]
    cand += anon
    outs = sorted([e for e in cand if e["_dir"] == "out"], key=lambda e: (bool(e.get("_anon")), e["date"]))
    ins = [e for e in cand if e["_dir"] == "in"]
    used, merged = set(), {}
    for o in outs:
        src_o = o["_legs"][0].source
        options = []
        for i in ins:
            if i["id"] in used or (o.get("_anon") and i.get("_anon")):
                continue
            src_i = i["_legs"][0].source
            if src_i == src_o or abs(i["amount"] - o["amount"]) > 0.005:
                continue
            gap = abs((_day(i["date"]) - _day(o["date"])).days)
            if gap > window:
                continue
            if _compat(o["to"], src_i, o["to_conf"]) and _compat(i["from"], src_o, i["from_conf"]):
                options.append((gap, src_i, i))
        if not options:
            continue
        options.sort(key=lambda x: x[0])
        best_gap = options[0][0]
        best = [x for x in options if x[0] == best_gap]
        if len({b[1] for b in best}) > 1:
            if o.get("_anon"):
                continue
            o["notes"].append("several accounts have a matching amount - choose the right one")
            o["conf"] = "check"
            continue
        gap, src_i, i = best[0]
        used.add(i["id"])
        overridden = o["to"] not in (None, src_i)
        e = dict(o)
        e.update({
            "kind": "transfer", "account": None,
            "from": src_o, "to": src_i, "from_conf": "certain", "to_conf": "certain", "conf": "matched",
            "sources": o["sources"] + i["sources"], "_legs": o["_legs"] + i["_legs"],
            "notes": list(o["notes"]) + list(i["notes"]),
            "description": i["description"] if o.get("_anon") else o["description"],
            "category": None, "why": ["It is in both statements."],
        })
        if o.get("rule") or i.get("rule") or o.get("_against") or i.get("_against"):
            e["why"].append("That counts more than your rule.")
        e.pop("rule", None)
        e["notes"] = [n for n in e["notes"] if "guessed from your naming convention" not in n]
        if overridden:
            e["notes"].append(f"matched to {src_i} by amount/date (your naming rule said {o['to']})")
        merged[o["id"]] = e
        merged[i["id"]] = None
    result = []
    for e in entries:
        if e["id"] in merged:
            if merged[e["id"]] is not None:
                result.append(merged[e["id"]])
        else:
            result.append(e)
    return result


def finalize(entries: List[dict]) -> List[dict]:
    """Decide which entries still need a human decision."""
    for e in entries:
        if e["kind"] == "transfer":
            if not e["from"] or not e["to"]:
                e["conf"] = "needs_input"
                missing = "to" if e["from"] else "from"
                e["notes"].append(f"pick the {'destination' if missing == 'to' else 'origin'} account - no matching row found in any uploaded statement")
            elif e["conf"] == "certain" and ("hint" in (e["from_conf"], e["to_conf"])):
                e["conf"] = "rule"
        e["needs_input"] = e["conf"] == "needs_input"
    return entries


def _inside(entries, aside) -> List[dict]:
    """Money between two accounts of the same bank. `aside`: (entry) -> name of the other one, or None."""
    for e in entries:
        side = "to" if e.get("_dir") == "out" else "from"
        other = e["kind"] == "transfer" and not e["_internal_only"] and e[side + "_conf"] != "certain" and aside(e)
        if other and other != e["_legs"][0].source:
            e.update({side: other, side + "_conf": "certain", "_inside": True})
    return entries


def build_entries(legs: List[Leg], rules: dict, readers: dict = READERS, own=(), aside=None) -> List[dict]:
    """`own`: ids of the entries that the user said that are between their accounts. `aside`: see _inside. Only for a storage that can have an account
    for each thing of a bank; without it, what a reader marks as `_auto` is left out."""
    entries = as_said(classify_legs(legs, rules, readers, auto=aside is not None), own)
    return finalize(pair_transfers(_inside(entries, aside) if aside else entries, rules))

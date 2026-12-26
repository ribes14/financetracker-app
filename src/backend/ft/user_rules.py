"""The rules that the user writes in the app: "if the text has X, it is Y". The order in which everything counts is in
The database is in ft/migrations.

A rule, as Storage.rules() gives it in "_rules", from the first to the last (the first one that fits decides):

  {"id", "account": the one of the statement or None, "direction": "in" | "out" | None, "match": "contains" | "prefix" | "exact", "text",
   "result": "expense" | "income" | "refund" | "transfer", "category": name or None, "to": the other account of a transfer}

There are no regular expressions here: a text cannot be slow, nor wrong.
"""
import unicodedata
from typing import List, Optional

from .models import Leg
from .readers.base import entry, own_transfer

MATCHES = {"contains": "contains", "prefix": "starts with", "exact": "is exactly"}
RESULTS = {"expense": "Spending", "income": "Income", "refund": "Money back", "transfer": "Transfer", "check": "Look at it"}
DIRECTION = {"expense": "out", "income": "in", "refund": "in"}      # of what each result can be. A transfer goes both ways


def plain(text: str) -> str:
    """Without capitals, accents or repeated spaces: how it is written does not matter."""
    text = unicodedata.normalize("NFKD", text or "")
    return " ".join("".join(c for c in text if not unicodedata.combining(c)).casefold().split())


def fits(rule: dict, account: str, out: bool, text: str) -> bool:
    """`account` is the one of the statement, and `out` says whether the money leaves it."""
    if rule["account"] not in (None, account) or rule["direction"] not in (None, "out" if out else "in"):
        return False
    if rule["result"] == "transfer" and rule["to"] == account:
        return False                                # from an account to itself
    want, have = plain(rule["text"]), plain(text)
    return bool(want) and {"contains": want in have, "prefix": have.startswith(want), "exact": have == want}[rule["match"]]


def first(rules: List[dict], account: str, out: bool, text: str) -> Optional[dict]:
    return next((r for r in rules if fits(r, account, out, text)), None)


def apply(leg: Leg, entries: List[dict], rules: List[dict]) -> List[dict]:
    """The entries of a row with the rule of the user in the place of what the bank's own logic said. Its fees and taxes stay as they are,
    and a purchase or sale of investments is never touched. `_instead` keeps what it was: the other statement can still prove it."""
    if not rules or not leg.amount or not entries or entries[0]["_internal_only"]:
        return entries
    rule = first(rules, leg.source, leg.amount < 0, leg.description)
    if not rule:
        return entries
    was = entries[0]
    if rule["result"] == "transfer":
        e = own_transfer(leg, rule["to"], "hint")
    else:
        e = entry(rule["result"], leg, account=leg.source, category=rule["category"], person=was["person"], ask=was["ask"] and leg.amount > 0)
        if rule["result"] == "income":
            e.update(gross_amount=was["gross_amount"], withholding_tax=was["withholding_tax"])
    e.update(rule=rule["id"], why=[f"Your rule: the text {MATCHES[rule['match']]} “{rule['text']}”."], _instead=was)
    if was.get("_bank_transfer"):
        e["_bank_transfer"] = True
    return [e, *entries[1:]]

"""What a bank statement format has to offer to be read by the app, and the pieces that every reader shares.

A reader is one module of this folder that ends with a `Reader(...)`, plus its line in ft/readers/__init__.py. Nothing else
in the app knows the name of a bank: the rest asks the reader of the account."""
import hashlib
import re
from dataclasses import dataclass, field
from typing import Callable, List, Optional

from ..models import Ignored, Leg
from ..util import norm

CURRENCY = "EUR"                    # the only one the app understands
_CODE = re.compile(r"(?<![A-Za-z])[A-Z]{3}(?![A-Za-z])")
_SIGNS = {"€": "EUR", "$": "USD", "£": "GBP", "¥": "JPY"}


@dataclass
class Statement:
    """One file, read. Nothing in it is dropped in silence: what is not a leg is in `ignored`, with its reason."""
    legs: List[Leg] = field(default_factory=list)
    ignored: List[Ignored] = field(default_factory=list)
    iban: str = ""                  # of the account of the file, if the file says it
    product: str = ""               # what the bank calls the account ("Savings"), if it is not the main one
    main: bool = False              # the file says that it is of the main account. False = it is not, or the bank does not say
    parts: List["Statement"] = field(default_factory=list)      # the other accounts of the bank that are in the same file (savings, a fund), each with its `product`
    foreign: dict = field(default_factory=dict)         # {currency: rows left out because they are not in euros}
    notes: List[str] = field(default_factory=list)      # what the user should know about how it was read

    def skip(self, filename, row, reason, text):
        self.ignored.append(Ignored(filename, row, reason, text))

    def is_foreign(self, currency, filename, row, text) -> bool:
        """Leave a row out if its currency is not the one of the account. No currency = the one of the account."""
        currency = (currency or "").strip().upper()
        if currency in ("", CURRENCY):
            return False
        self.foreign[currency] = self.foreign.get(currency, 0) + 1
        self.skip(filename, row, f"it is in {currency}, and the app only understands euros", text)
        return True


@dataclass(frozen=True)
class Reader:
    key: str                                            # what `accounts.bank` keeps. Never changes once released
    name: str                                           # for people, and the name of the account that the first statement creates
    detect: Callable[[str], bool]                       # is this text one of its files? By its content, never by its name
    parse: Callable[[str, str], Statement]              # (text, file name). ValueError, with a message for the user, if it cannot
    classify: Callable[[Leg, dict], List[dict]]         # (leg, rules) -> entries. The accounts come in the leg: `source` and `wallet`
    trades: bool = False                                # buys and sells: its account needs an investment account next to it
    paid_with: Callable[[str], Optional[str]] = lambda text: None       # last four digits of your card in the text of a top-up, if it has them
    newest_first: bool = False                          # order of the rows of a same day in the file
    pot: Optional[Callable[[Leg], Optional[str]]] = None            # name of another account of the same bank that the row moves money with, if it says it
    owns: Callable[[str], bool] = lambda text: True     # `detect` says that it is its file: are the columns where `parse` looks for them?


def is_newest_first(leg: Leg, reader: Reader) -> bool:
    return reader.newest_first if leg.newest_first is None else leg.newest_first


def wallet_name(account: str) -> str:
    """Name of the investment account that is created next to an account that buys and sells."""
    return f"{account} - Wallet"


# ---------------------------------------------------------------- reading
def sniff_delim(line: str) -> str:
    return ";" if line.count(";") > line.count(",") else ","


def column(headers, *names):
    want = [norm(n) for n in names]
    return next((i for i, h in enumerate(headers) if norm(h) in want), None)


def currency_in(amount: str) -> str:
    """'-12,00EUR' -> 'EUR'. '' if the amount does not say it."""
    code = _CODE.search(amount or "")
    return code[0] if code else next((c for sign, c in _SIGNS.items() if sign in (amount or "")), "")


# ---------------------------------------------------------------- classifying
def _id(*parts) -> str:
    return hashlib.sha1("|".join(str(p) for p in parts).encode()).hexdigest()[:12]


def entry(kind, leg: Leg, **kw) -> dict:
    e = {
        "id": _id(leg.source, leg.date, round(leg.amount, 2), leg.description, leg.row),
        "kind": kind, "date": leg.date, "amount": round(abs(leg.amount), 2),
        "description": leg.description, "account": None, "from": None, "to": None,
        "from_conf": None, "to_conf": None, "conf": "certain", "status": "new",
        "notes": [], "sources": [{"file": leg.file, "row": leg.row, "bank": leg.source}],
        "gross_amount": None, "withholding_tax": None, "person": None,
        "ask": False, "category": None,
        "_legs": [leg], "_internal_only": False,
    }
    if leg.note:
        e["notes"].append(leg.note)
    e.update(kw)
    return e


def own_transfer(leg: Leg, other: Optional[str], conf="hint", note="") -> dict:
    """Own-account transfer where the other side is (maybe) unknown."""
    e = entry("transfer", leg)
    if leg.amount < 0:
        e.update({"from": leg.source, "from_conf": "certain", "to": other, "to_conf": conf if other else None})
    else:
        e.update({"to": leg.source, "to_conf": "certain", "from": other, "from_conf": conf if other else None})
    e["_dir"] = "out" if leg.amount < 0 else "in"
    if note:
        e["notes"].append(note)
    return e


def charge(leg: Leg, amount, text, part) -> dict:
    """What the bank took in the same row (a fee, a tax), as an expense of its own."""
    own = Leg(source=leg.source, bank=leg.bank, date=leg.date, amount=-amount, description=text, row=leg.row, file=leg.file, extra={"part": part})
    return entry("expense", own, account=leg.source)


def because(e: dict, why: str) -> dict:
    """The same entry with the reason of what it is, for the user."""
    e["why"] = [why]
    return e


def is_own(name: str, rules) -> bool:
    n = norm(name)
    return bool(n) and any(norm(o) == n for o in rules.get("own_names", []))


_COMPANY = re.compile(r"[\s,.](?:s\.?\s?l\.?\s?u?|s\.?\s?a\.?(?:\s?u\.?)?|s\.?\s?coop|gmbh|ag|ltd|limited|inc|llc|llp|plc|b\.?v|n\.?v|s\.?r\.?l|s\.?a\.?s|sarl|oy|corp(?:oration)?|company|ayuntamiento|universidad)\.?$", re.I)


def is_company(name: str) -> bool:
    """'ACME SL', 'Example Ltd.': what it pays is not a friend giving you your share."""
    return bool(_COMPANY.search((name or "").strip()))


def person_label(name: str, rules) -> str:
    for k, v in rules.get("people", {}).items():
        if norm(k) == norm(name):
            return v.get("label") or k
    return name


def learned_hint(leg: Leg, rules) -> Optional[str]:
    d = "out" if leg.amount < 0 else "in"
    for h in rules.get("_learned_hints", []):
        if h.get("source") == leg.source and h.get("description") == leg.description and h.get("direction") == d:
            return h.get("account")
    return None

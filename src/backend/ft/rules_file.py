"""What a rules.json says, as rows for the database. Nothing is written here.

The rows keep the meaning that the file had: SqliteStorage.rules() builds with them the same dictionary, so the statements are read
the same as before. What cannot be kept is told in `left`, never dropped in silence."""
import re
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

try:
    from re import _constants as _sre, _parser                  # Python 3.11 or newer
except ImportError:
    import sre_constants as _sre
    import sre_parse as _parser

from .rules import parse_own_rules
from .util import norm

DAYS = 3                                    # between the two halves of a transfer, if nobody says anything else
MAX_DAYS = 30


@dataclass
class Found:
    names: List[str] = field(default_factory=list)
    days: int = DAYS
    fees: bool = True
    identifiers: List[Tuple[str, str, str]] = field(default_factory=list)       # (kind, value, account)
    people: List[Tuple[str, str]] = field(default_factory=list)                 # (as the bank writes it, name to show)
    rules: List[dict] = field(default_factory=list)                             # columns of `rules`, with "account" for the other side
    left: List[str] = field(default_factory=list)                               # for the user


def words_of(pattern: str) -> Optional[List[str]]:
    """'holidays|trip' -> ['holidays', 'trip'], if it is only that: some words. The text of the bank was compared in small letters."""
    parts = pattern.split("|")
    return parts if all(p.strip() and p == p.lower() and not re.search(r"[\\.^$*+?{}\[\]()]", p) for p in parts) else None


def _repeats(parsed, inside=False) -> Tuple[int, bool]:
    """(how many open repetitions, is there one inside another)."""
    count, nested = 0, False
    for op, arg in parsed:
        loop = op in (_sre.MAX_REPEAT, _sre.MIN_REPEAT) and arg[1] > 10
        if loop:
            count, nested = count + 1, nested or inside
        if op is _sre.BRANCH and inside:
            nested = True
        for part in _parts(arg):
            n, deep = _repeats(part, inside or loop)
            count, nested = count + n, nested or deep
    return count, nested


def _parts(arg):
    if isinstance(arg, _parser.SubPattern):
        yield arg
    elif isinstance(arg, (tuple, list)):
        for a in arg:
            yield from _parts(a)


def why_not(pattern: str) -> Optional[str]:
    """Why a regular expression of the file cannot be used. One with repetitions inside others can take hours with some texts."""
    try:
        count, nested = _repeats(_parser.parse(pattern))
        re.compile(pattern)
    except (re.error, RecursionError, OverflowError):
        return "it is not a valid expression"
    return "it could take too long and block the app" if nested or count > 3 else None


def _is_text(*values):
    return all(isinstance(v, str) and v.strip() for v in values)


def read(raw: bytes) -> Found:
    """StorageError if the file is damaged."""
    file, out = parse_own_rules(raw), Found()
    revolut, imagin = file["revolut"], file["imaginbank"]

    def items(where, key, kind):
        value = where.get(key)
        if value is None or isinstance(value, kind):
            return value or kind()
        out.left.append(f'"{key}" is not written as it should')
        return kind()

    out.names = [n for n in items(file, "own_names", list) if _is_text(n)]
    if len(out.names) < len(items(file, "own_names", list)):
        out.left.append('a name in "own_names"')
    try:
        out.days = int(file["match_window_days"])
        if not 0 <= out.days <= MAX_DAYS:
            raise ValueError
    except (TypeError, ValueError):
        out.days = DAYS
        out.left.append(f'"match_window_days" (it has to be a number from 0 to {MAX_DAYS})')
    out.fees = bool(revolut.get("fees_as_expense", True))

    for kind, found, key in (("iban", file["own_ibans"], "own_ibans"), ("card_last4", items(revolut, "card_topups", dict), "card_topups")):
        for value, account in found.items():
            clean = re.sub(r"\W", "", value).upper()
            if not clean or not _is_text(account) or (kind == "card_last4" and not re.fullmatch(r"\d{4}", clean)):
                out.left.append(f'something in "{key}" without a number or an account')
            else:
                out.identifiers.append((kind, clean, account))
    seen = set()
    for written, about in file["people"].items():
        if not norm(written) or not isinstance(about, dict) or not isinstance(about.get("label") or "", str):
            out.left.append('somebody in "people"')
        elif norm(written) not in seen:             # the first one was the one that counted
            seen.add(norm(written))
            out.people.append((written, about.get("label") or written))

    def rule(bank, match, pattern, result, **more):
        out.rules.append({"bank": bank, "match": match, "pattern": pattern, "result": result, "applies_to": "any", "certain": 0, "direction": None,
                          "enabled": 1, "account": None, **more})

    for p in items(revolut, "pockets", list):
        if not isinstance(p, dict) or not _is_text(p.get("match"), p.get("account")):
            out.left.append('one of "pockets" without its text or its account')
            continue
        to = dict(account=p["account"], applies_to="transfer", certain=1)
        words = words_of(p["match"])
        for w in words or ():
            rule("revolut", "contains", w, "transfer", **to)
        if not words:
            problem = why_not(p["match"])
            rule("revolut", "regex", p["match"], "transfer", **to, **({"enabled": 0} if problem else {}))
            if problem:
                out.left.append(f"the rule “{p['match'][:60]}” is there, but off: {problem}. Write its words instead")
    for text, account in items(revolut, "self_transfer_hints", dict).items():
        if _is_text(text, account):
            rule("revolut", "exact", text, "transfer", account=account, applies_to="own_transfer")
        else:
            out.left.append('one of "self_transfer_hints" without its text or its account')
    for link in items(imagin, "links", list):
        if isinstance(link, dict) and _is_text(link.get("match"), link.get("account")):
            rule("imaginbank", "contains", link["match"], "transfer", account=link["account"], certain=1)
        else:
            out.left.append('one of "links" without its text or its account')
    for text in items(imagin, "income_labels", dict):
        if _is_text(text):
            rule("imaginbank", "prefix", text, "income", direction="in")
    for text in items(imagin, "ambiguous", list):
        if _is_text(text):
            rule("imaginbank", "contains", text, "check")
    return out

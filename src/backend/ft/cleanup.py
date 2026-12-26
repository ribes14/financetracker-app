"""Old incomes that may really be money coming back: refunds, or people paying you their share."""
import re
from datetime import datetime

from .categories import Memory, merchant, split_note
from .readers.base import is_company

MAX_SPLIT, DAYS_BEFORE = 6, 10
_REAL_INCOME = re.compile(r"^(salary|nomina|n[oó]mina|interest|dividend|saveback|realized |.*\binterests?$|.*\bgift\b|estrenes)", re.I)
_PERSON = re.compile(r"\bbizums?\b|^transf|^tricount|^tribbu", re.I)
_PARTS = {1: "the same amount as", 2: "half of", 3: "a third of", 4: "a quarter of"}


def _day(iso):
    return datetime.strptime(iso[:10], "%Y-%m-%d")


def split_hint(amount, date, expenses):
    """The recent purchase this payment is an exact share of, if any: {expense, date, amount, parts, text}."""
    best = None
    whole = abs(amount - round(amount)) < 0.005          # round amounts match by chance: only accept all or half
    for e in expenses:
        # cheapest checks first: this runs for every payment against every purchase
        parts = max(1, round(e["amount"] / amount)) if e["amount"] > 0 else 0
        if not 1 <= parts <= (2 if whole else MAX_SPLIT) or abs(e["amount"] / parts - amount) >= 0.0101:
            continue
        days = (_day(date) - _day(e["date"])).days
        if not 0 <= days <= DAYS_BEFORE or not merchant(e.get("expense")):
            continue
        if best is None or (parts, days) < best[0]:
            best = ((parts, days), e, parts)
    if not best:
        return None
    _, e, parts = best
    return {"expense": e["expense"], "date": e["date"][:10], "amount": e["amount"], "parts": parts,
            "category": e.get("category"), "text": f"{_PARTS.get(parts, f'1/{parts} of')} {e['expense']}"}


def is_shop(text: str, memory: Memory) -> bool:
    return not _PERSON.search(text or "") and merchant(text) in memory.by_merchant


def _category_from_words(text, memory):
    """'Bizum Taxi' -> what other purchases starting with 'taxi' were."""
    for w in re.findall(r"[^\W\d_]{4,}", text.lower()):
        if w in memory.by_word and not _PERSON.search(w):
            cat = memory._agreed(memory.by_word[w], at_least=2)
            if cat:
                return cat
    return None


def candidates(data: dict, reviewed: set) -> list:
    allowed = {c["category"] for c in data.get("categories", []) if c.get("category")}
    expenses = data.get("expenses", [])
    memory = Memory(expenses, allowed)
    out = []
    for r in data.get("incomes", []):
        text = r.get("income") or ""
        if not r.get("id") or r["id"] in reviewed or _REAL_INCOME.match(text.strip()) or is_company(split_note(text)[0]):
            continue
        shop = is_shop(text, memory)
        hint = split_hint(r["amount"], r["date"], expenses)
        category = (memory.suggest(text) if shop else _category_from_words(text, memory)) or (hint or {}).get("category")
        out.append({"id": r["id"], "description": text, "account": r.get("account"), "amount": r["amount"],
                    "date": r["date"][:10], "shop": shop, "category": category if category in allowed else None,
                    "hint": f"{hint['text']} ({hint['date']}, {hint['amount']:.2f} €)" if hint else None})
    return sorted(out, key=lambda x: x["date"], reverse=True)

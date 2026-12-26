"""Category suggestions learned from past choices, and money that comes back (refunds, people paying their share).

Money back is stored as a NEGATIVE expense in the category of the original purchase. The account balance goes up
exactly as with an income, but spending goes down instead of income going up - in this app and in Notion alike.
"""
import re
from collections import Counter, defaultdict

from .shops import guess
from .util import norm

REFUND_PREFIX, PAYBACK_PREFIX = "Refund - ", "Paid back - "
NOTE_SEP, NOTE_MAX = " — ", 80
MIN_AGREEMENT = 0.75
_NO_MERCHANT = re.compile(r"^(bizum|transf|to |from |realized )", re.I)     # says nothing about what was bought


def split_note(text: str):
    """'BIZUM ENVIADO — dinner' -> ('BIZUM ENVIADO', 'dinner'). The bank's own text is never changed, so
    importing the same statement again still recognises the row."""
    base, _, note = (text or "").partition(NOTE_SEP)
    return base, note


def with_note(text: str, note: str) -> str:
    note = " ".join((note or "").replace(NOTE_SEP.strip(), "-").split())[:NOTE_MAX]
    base = split_note(text)[0]
    return base + NOTE_SEP + note if note else base


def stored_description(e: dict) -> str:
    text = e["description"]
    if e["kind"] == "refund":
        text = (PAYBACK_PREFIX if e.get("ask") else REFUND_PREFIX) + text
    return with_note(text, e["note"]) if e.get("note") else text


def original_description(text: str) -> str:
    text = split_note(text)[0]
    for p in (REFUND_PREFIX, PAYBACK_PREFIX):
        if (text or "").startswith(p):
            return text[len(p):]
    return text or ""


def merchant(text: str) -> str:
    """'WWW.AMAZON*AB12CD34E' -> 'amazon'; '' when the text does not identify a merchant."""
    t = original_description(text).strip().lower()
    if _NO_MERCHANT.match(t):
        return ""
    if t.startswith("fee - "):
        return "fee"
    t = re.sub(r"\*\s*\S*\d\S*$", " ", t)
    t = re.sub(r"\bwww\.|\.(com|es|ie|it)\b", " ", t)
    return " ".join(re.sub(r"[\W\d_]+", " ", t).split())


class Memory:
    def __init__(self, expenses, allowed=None, shop_types=None):
        """shop_types: {merchant: MCC}, the kind-of-shop code some banks export (5812 = restaurant...)."""
        self.by_merchant, self.by_word = defaultdict(Counter), defaultdict(Counter)
        for e in expenses:
            m, c = merchant(e.get("expense")), e.get("category")
            if not m or c in (None, "", "Uncategorized") or (allowed and c not in allowed):
                continue
            self.by_merchant[m][c] += 1
            self.by_word[m.split()[0]][c] += 1
        self.by_type = defaultdict(Counter)
        for m, mcc in (shop_types or {}).items():
            if m in self.by_merchant:               # one vote per shop, however often you go
                self.by_type[mcc][self.by_merchant[m].most_common(1)[0][0]] += 1

    @staticmethod
    def _agreed(votes, at_least=1):
        if sum(votes.values()) < at_least:
            return None
        cat, n = votes.most_common(1)[0]
        return cat if n / sum(votes.values()) >= MIN_AGREEMENT else None

    def suggest(self, text, mcc=""):
        m = merchant(text)
        if not m:
            return None
        if m in self.by_merchant:
            return self._agreed(self.by_merchant[m])
        word = m.split()[0]                         # 'lidl dublin' -> what every other 'lidl ...' was
        seen = self.by_word.get(word, {})
        if len(word) >= 4 and len(seen) == 1 and sum(seen.values()) >= 2:
            return next(iter(seen))
        return self._agreed(self.by_type.get(mcc, Counter()), at_least=2)


def shop_types(legs) -> dict:
    return {merchant(l.description): l.extra["mcc"] for l in legs if l.extra.get("mcc") and merchant(l.description)}


def enrich(entries, existing, learned_people, types=None, sure=True) -> None:
    """Suggest categories and decide which incoming payments need the question 'income or paying you back?'.
    `sure`: only with what you chose before, and that question has to be answered. If not, a shop that is well known gets its category
    (ft/shops.py), and what somebody pays you is income until you say something else."""
    allowed = {c["category"] for c in existing.get("categories", []) if c.get("category")}
    past = existing.get("expenses", [])
    types = types or {}
    memory = Memory(past, allowed, types)
    from .cleanup import split_hint                 # (cleanup builds on this module)

    def category_of(e):
        text, code = e["description"], types.get(merchant(e["description"]), "")
        chosen = memory.suggest(text, code)
        if chosen or sure or merchant(text) in memory.by_merchant:          # if you put them in several, none is the good one
            return chosen, "The category is the one that you chose for others like it."
        return guess(text, allowed, code, person=bool(e.get("person"))), "The category is the usual one for a payment like this."
    bought = [{"expense": e["description"], "amount": e["amount"], "date": e["date"], "category": category_of(e)[0]}
              for e in entries if e["status"] == "new" and e["kind"] == "expense" and not e.get("trade")]
    for e in entries:
        # one that only looks like a stored movement may turn out to be another: then it needs the same answers
        if (e["status"] != "new" and not e.get("same_as")) or e.get("trade"):
            continue
        if e.get("ask") and not e.get("rule"):
            known = learned_people.get(norm(e["person"] or ""))
            if known in ("income", "refund"):
                e["kind"] = known
                e["notes"].append("same answer as last time for this person")
                e["why"] = ["You told the app to remember it for this person."]
            elif sure:
                e["conf"], e["needs_input"] = "needs_input", True
            hint = split_hint(e["amount"], e["date"], past + bought)
            if hint:
                e["hint"] = f"{hint['text']} ({hint['date']}, {hint['amount']:.2f} €)"
                e["split_category"] = hint["category"] if hint["category"] in allowed else None
        elif e["kind"] == "expense":
            if not e.get("category"):               # the one of your rule
                e["category"], why = category_of(e)
                if e["category"]:
                    e["why"] = [*e.get("why", []), why]
        elif e["kind"] == "refund" and not e.get("category"):
            same = [p for p in (past if sure else past + bought) if merchant(p.get("expense")) and merchant(p["expense"]) == merchant(e["description"])
                    and abs(p["amount"] - e["amount"]) < 0.005 and p["date"][:10] <= e["date"][:10]]
            if same:
                buy = max(same, key=lambda p: p["date"])
                e["notes"].append(f"refund of your purchase of {buy['date'][:10]}")
                if buy.get("category") in allowed:
                    e["category"] = buy["category"]
            e["category"] = e.get("category") or category_of(e)[0]

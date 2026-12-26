"""Revolut: the CSV of one account, in Spanish or English.

A file can have rows of several products. The main account is the one that is read. A file that only has another one
(savings, a pocket) goes in `other`: it is only used if the user has an account for it."""
import csv
import re
from typing import List, Optional

from ..models import Leg
from ..util import norm, parse_dt, parse_number
from .base import Reader, Statement, because, charge, column, entry, is_own, learned_hint, own_transfer, person_label, sniff_delim

NAME = "Revolut"
_MAIN = ("", "actual", "current", "corriente")
_TRANSFER_TYPES = {"transferir", "transfer", "transferencia", "transferencias"}
_PERSON_RE = re.compile(r"^(?:transferencia\s+(?:a|de)|transfer\s+(?:to|from)|to|from|a|de|para|desde)\s+(.+)$", re.I)
_TOPUP_RE = re.compile(r"(?:recarga de|top-up by)\s*\*?(\d{4})")


def detect(text: str) -> bool:
    h = norm(text.lstrip("\ufeff").partition("\n")[0])
    return ("fechadeinicio" in h or "starteddate" in h) and ("producto" in h or "product" in h)


def parse(text: str, filename: str = "") -> Statement:
    out = Statement()
    lines = [l for l in text.splitlines() if l.strip()]
    if not lines:
        return out
    delim = sniff_delim(lines[0])
    reader = csv.reader(lines, delimiter=delim)
    headers = next(reader)
    c = {
        "type": column(headers, "Type", "Tipo"),
        "product": column(headers, "Product", "Producto"),
        "start": column(headers, "Started Date", "Fecha de inicio"),
        "end": column(headers, "Completed Date", "Fecha de finalización"),
        "desc": column(headers, "Description", "Descripción"),
        "amount": column(headers, "Amount", "Importe"),
        "fee": column(headers, "Fee", "Comisión"),
        "currency": column(headers, "Currency", "Divisa", "Moneda"),
        "state": column(headers, "State", "Estado"),
        "balance": column(headers, "Balance", "Saldo"),
    }
    missing = [k for k in ("start", "desc", "amount") if c[k] is None]
    if missing:
        raise ValueError(f"Revolut CSV: missing columns {missing} in header {headers}")

    def get(row, key):
        i = c[key]
        return row[i].strip() if i is not None and i < len(row) else ""

    rows = [(n, row, delim.join(row)) for n, row in enumerate(reader, start=2)]
    done = lambda row: not get(row, "state") or norm(get(row, "state")).startswith("complet")
    products = {norm(get(row, "product")): get(row, "product") for _, row, _ in rows if done(row)}

    def read(into, n, row, text_row, product=""):
        rtype = get(row, "type")
        if not product and norm(rtype) in ("interes", "intereses", "interest"):
            into.skip(filename, n, "interest row (skipped, same as before)", text_row)
            return
        if into.is_foreign(get(row, "currency"), filename, n, text_row):
            return
        try:
            date = parse_dt(get(row, "end") or get(row, "start"))
            amount = parse_number(get(row, "amount"), ".")
            fee = abs(parse_number(get(row, "fee"), ".")) if get(row, "fee") else 0.0
            bal = parse_number(get(row, "balance"), ".") if get(row, "balance") else None
        except ValueError as e:
            into.skip(filename, n, str(e), text_row)
            return
        into.legs.append(Leg(source=NAME, bank=READER.key, date=date, amount=amount,
                             description=get(row, "desc") or "Revolut Transaction",
                             raw_type=rtype, balance_after=bal, fee=fee, row=n, file=filename, extra={"product": product} if product else {}))

    for n, row, text_row in rows:
        if not done(row):
            out.skip(filename, n, f"state={get(row, 'state')} (not completed)", text_row)
        elif norm(get(row, "product")) not in _MAIN:
            out.skip(filename, n, f"product '{get(row, 'product')}' (only the main account is imported)", text_row)
        else:
            read(out, n, row, text_row)
    out.main = bool(set(products) & {"actual", "current", "corriente"})
    if len(products) == 1 and not set(products) & set(_MAIN):
        product, = products.values()
        out.other = Statement(product=product, ignored=[i for i in out.ignored if i.reason.startswith("state=")])
        for n, row, text_row in rows:
            if done(row):
                read(out.other, n, row, text_row, product)
    return out


def topup_card(description: str) -> Optional[str]:
    """Last four digits of the card that a top-up was paid with, if the text is the one of a top-up."""
    m = _TOPUP_RE.search((description or "").lower())
    return m and m.group(1)


def classify(leg: Leg, rules) -> List[dict]:
    r = rules.get("revolut", {})
    desc, low = leg.description, leg.description.lower()
    out: List[dict] = []
    card = topup_card(desc)
    transferish = norm(leg.raw_type) in _TRANSFER_TYPES
    if card:
        acc = (r.get("card_topups") or {}).get(card) or rules.get("_cards", {}).get(card)
        out.append(because(own_transfer(leg, acc, "certain", "" if acc else f"top-up from unknown card *{card}"),
                           f"The card *{card} is of {acc}." if acc else "It is a top-up with a card."))
    elif transferish and any(re.search(p["match"], low) for p in r.get("pockets", [])):
        acc = next(p["account"] for p in r["pockets"] if re.search(p["match"], low))
        out.append(because(own_transfer(leg, acc, "certain"), f"Your rule for Revolut: the text says that it goes with {acc}."))
    elif transferish and leg.extra.get("product"):          # savings only receive money from you, and give it back to you
        out.append(because(own_transfer(leg, learned_hint(leg, rules)), "Savings only move money with you."))
    elif transferish:
        pm = _PERSON_RE.match(desc.strip())
        who = pm.group(1).strip() if pm else ""
        if who and is_own(who, rules):
            known = learned_hint(leg, rules)
            hint = known or r.get("self_transfer_hints", {}).get(desc.strip())
            out.append(because(own_transfer(leg, hint, "hint",
                                            "destination guessed from your naming convention - will be overridden if the other statement matches" if hint else ""),
                               "You told the app to remember it." if known else "Your rule for Revolut says which account it is." if hint else "It has your name."))
        else:
            e = entry("expense" if leg.amount < 0 else "income", leg, account=leg.source)
            if who:
                e["person"] = person_label(who, rules)
                e["ask"] = leg.amount > 0
            out.append(e)
    else:
        back = leg.amount > 0 and re.search(r"refund|reembols|devoluc|cardpayment|pagocontarjeta", norm(leg.raw_type))
        out.append(entry("expense" if leg.amount < 0 else "refund" if back else "income", leg, account=leg.source))
    # Revolut takes the fee from the balance on top of the amount: without its own expense the balance drifts
    if r.get("fees_as_expense", True) and leg.fee > 0:
        out.append(charge(leg, leg.fee, f"Fee - {desc}", "fee"))
    return out


READER = Reader("revolut", NAME, detect, parse, classify, paid_with=topup_card)

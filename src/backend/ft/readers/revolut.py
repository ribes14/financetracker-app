"""Revolut: the CSV of one or several accounts, in Spanish or English.

A file can have rows of several products: the main account, savings, a fund. Each of the others goes in `parts`, for an account of its own.
The main one also says when money goes to one of them ('To EUR Savings'), even if its rows are not in the file: that is a `_pot`.

What only a storage with accounts of its own can use is marked `_auto`, with what it was before in `_instead` (see classify.build_entries)."""
import csv
import re
from typing import List, Optional

from ..models import Leg
from ..util import norm, parse_dt, parse_number
from .base import Reader, Statement, because, charge, column, entry, is_company, is_own, learned_hint, own_transfer, person_label, sniff_delim

NAME = "Revolut"
_MAIN = ("", "actual", "current", "corriente", "cuentaactual", "cuentacorriente", "currentaccount")
_TRANSFER_TYPES = {"transferir", "transfer", "transferencia", "transferencias"}
_PERSON_RE = re.compile(r"^(?:transferencia\s+(?:a|de)|transfer\s+(?:to|from)|to|from|a|de|para|desde)\s+(.+)$", re.I)
_TOPUP_RE = re.compile(r"(?:recarga de|top-up by)\s*\*?(\d{4})")
_TOPUP_TYPES = {"topup", "topups", "recarga", "recargas", "deposit", "deposito", "depositos", "ingreso"}
_PAID_BY = re.compile(r"^(?:(?:salary |bank )?(?:payment|transfer)|transferencia|pago|ingreso|n[oó]mina)\s+(?:from|de)\s+(.+)$", re.I)
_OWN_TOPUP = re.compile(r"top-?\s?up|recarga|apple pay|google pay", re.I)
_MOVED_ASIDE = _TRANSFER_TYPES | _TOPUP_TYPES | {"withdrawal", "retirada", "savings", "pocket"}
# 'To EUR Savings', 'To pocket EUR Holidays from EUR', 'A EUR Vacaciones': the currency before the name is only written for what is yours
_POT_RE = re.compile(r"^(?:to|from|a|al|de|del|desde|para)\s+(?:(?:pocket|hucha|bolsillo)\s+)?(?:EUR|€)\s+(.+?)(?:\s+(?:from|to|desde|a|de)\s+EUR)?$", re.I)
_POT_WORDS = re.compile(r"^(?:(?:to|from|a|al|a la|de|del|de la|desde|para)\s+)?((?:(?:my|mi|your|tu)\s+)?(?:instant access savings|savings?|ahorros?|cuentas? remuneradas?|cuentas? de ahorros?|flexible cash funds?|money market funds?|"
                        r"fondos? monetarios?|fondos? flexibles?|cuentas? flexibles?|flexible accounts?|liquidez|pockets?|huchas?|bolsillos?|vaults?|investment account|cuenta de inversi[oó]n|robo-?advisor)\b.*)$", re.I)


# Revolut moves the accounts of everybody from one of its companies to another: for you nothing changes
_MIGRATION = re.compile(r"^balance migration to another|^savings ?account migration|^closing transaction$", re.I)
_PERSON_ASIDE = re.compile(r"^(?:transferencia\s+(?:a|de)|transfer\s+(?:to|from))\s+(.+)$", re.I)      # somebody else, in a pocket that you share
_POT_SAYS = re.compile(r"\b(?:withdrawal|deposit|retirada|top-?up)\b", re.I)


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

    balances = {}                       # the last one that was seen: the interest of another account can be told here without being paid here

    def paid_here(row):
        try:
            return "main" in balances and bool(get(row, "balance")) and abs(parse_number(get(row, "balance"), ".") - balances["main"] - parse_number(get(row, "amount"), ".")) < 0.005 \
                and parse_number(get(row, "amount"), ".") != 0
        except ValueError:
            return False

    def read(into, n, row, text_row, product=""):
        rtype = get(row, "type")
        if not product and norm(rtype) in ("interes", "intereses", "interest") and not paid_here(row):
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
        if not product and bal is not None:
            balances["main"] = bal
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
    out.main = bool(set(products) & set(_MAIN[1:]))
    for key, product in products.items():
        if key not in _MAIN:
            out.parts.append(Statement(product=product))
            for n, row, text_row in rows:
                if done(row) and norm(get(row, "product")) == key:
                    read(out.parts[-1], n, row, text_row, product)
    _forget_migrations(out, filename)
    return out


def _forget_migrations(out: Statement, filename) -> None:
    """The bank takes the money out of an account and puts it in the one that replaces it. If the new one is in the file, it is a transfer; if it is not,
    the account goes on, and the main one keeps talking about it."""
    moved = lambda st: [leg for leg in st.legs if _MIGRATION.match(leg.description.strip())]
    total = lambda legs: round(sum(leg.amount for leg in legs), 2)
    everything = [out, *out.parts]
    replaced = total([leg for st in everything for leg in moved(st)]) == 0
    for st in everything:
        gone = moved(st)
        if gone and not (replaced and total(gone)):
            st.legs = [leg for leg in st.legs if leg not in gone]
            for leg in gone:
                out.skip(filename, leg.row, "the bank moved the account to another of its companies: the money is still yours", leg.description)


def pot(leg: Leg) -> Optional[str]:
    """Name of the savings, pocket or fund that a row of the main account moves money with, if it says it."""
    if leg.extra.get("product") or norm(leg.raw_type) not in _MOVED_ASIDE:
        return None
    found = _POT_RE.match(leg.description.strip()) or _POT_WORDS.match(leg.description.strip())
    return found and (" ".join(_POT_SAYS.sub(" ", found.group(1)).split()) or "Savings")


def topup_card(description: str) -> Optional[str]:
    """Last four digits of the card that a top-up was paid with, if the text is the one of a top-up."""
    m = _TOPUP_RE.search((description or "").lower())
    return m and m.group(1)


def classify(leg: Leg, rules) -> List[dict]:
    r = rules.get("revolut", {})
    desc, low = leg.description, leg.description.lower()
    out: List[dict] = []
    card = topup_card(desc)
    aside, name = leg.extra.get("product"), pot(leg)
    transferish = norm(leg.raw_type) in (_MOVED_ASIDE if aside else _TRANSFER_TYPES)
    if card:
        acc = (r.get("card_topups") or {}).get(card) or rules.get("_cards", {}).get(card)
        out.append(because(own_transfer(leg, acc, "certain", "" if acc else f"top-up from unknown card *{card}"),
                           f"The card *{card} is of {acc}." if acc else "It is a top-up with a card."))
    elif transferish and any(re.search(p["match"], low) for p in r.get("pockets", [])):
        acc = next(p["account"] for p in r["pockets"] if re.search(p["match"], low))
        out.append(because(own_transfer(leg, acc, "certain"), f"Your rule for Revolut: the text says that it goes with {acc}."))
    elif transferish and aside:                             # savings only receive money from you, and give it back to you
        e = because(own_transfer(leg, learned_hint(leg, rules)), "Savings only move money with you.")
        other = _PERSON_ASIDE.match(desc.strip())
        if other and not is_own(other.group(1), rules):     # unless the main account does not know about it (planner._against_statements)
            e["_else"] = entry("expense" if leg.amount < 0 else "income", leg, account=leg.source, person=person_label(other.group(1).strip(), rules), ask=leg.amount > 0)
        out.append(e)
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
    out[0] = _auto(leg, out[0], name, rules) if not card and out[0]["kind"] != "transfer" else out[0]
    # Revolut takes the fee from the balance on top of the amount: without its own expense the balance drifts
    if r.get("fees_as_expense", True) and leg.fee > 0:
        out.append(charge(leg, leg.fee, f"Fee - {desc}", "fee"))
    return out


def _auto(leg: Leg, was: dict, name: Optional[str], rules) -> dict:
    """What the row says when the app can have an account for each thing of the bank."""
    e, by = None, _PAID_BY.match(leg.description.strip())
    if name:
        e = because(own_transfer(leg, None), "The text says that it is between two accounts of yours in this bank.")
        e["_pot"] = name
    elif norm(leg.raw_type) in ("exchange", "cambio", "cambiodedivisa") and leg.amount > 0 and was["kind"] == "income" and re.match(r"exchanged to|cambiado a|cambio a", leg.description, re.I):
        e = because(entry("refund", leg, account=leg.source), "It is money that you had changed to another currency, back to euros.")
    elif norm(leg.raw_type) in _TOPUP_TYPES and leg.amount > 0:
        who = by.group(1).strip() if by else ""
        if who and is_own(who, rules):
            e = because(own_transfer(leg, learned_hint(leg, rules)), "It has your name.")
        elif who:
            e = entry("income", leg, account=leg.source, person=person_label(who, rules), ask=not is_company(who))
        elif _OWN_TOPUP.search(leg.description):
            e = because(own_transfer(leg, learned_hint(leg, rules)), "It is a top-up: money that you put here from another account.")
    if not e:
        return was
    e.update(_auto=True, _instead=was)
    return e


READER = Reader("revolut", NAME, detect, parse, classify, paid_with=topup_card, pot=pot)

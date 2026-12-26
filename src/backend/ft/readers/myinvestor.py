"""MyInvestor: the movements of its cash account, in the Excel file of its website (ft/sheet.py makes it a CSV).

It says what was paid for each fund, but not how many shares nor its whole name: what is bought goes to the investment account at its cost."""
import csv
import re
from typing import List

from ..models import Leg
from ..util import norm, parse_dt, parse_number
from .base import Reader, Statement, because, currency_in, entry, sniff_delim, wallet_name

NAME = "MyInvestor"
_COLUMNS = ["fechaoperacion", "fechavalor", "movimiento", "importe", "saldo"]
_INTEREST = re.compile(r"^periodo\s+(\d\d/\d\d/\d{4})\s+(\d\d/\d\d/\d{4})", re.I)
_FUND = re.compile(r"\s@(?:\s|$)|\b(?:index|etfs?|ucits|msci|ftse|stoxx|s&p|sicav|fondos?|funds?|vanguard|fidelity|amundi|ishares|xtrackers|blackrock|pictet|invesco|wisdomtree)\b", re.I)
_MOVED = re.compile(r"^(?:transf|traspas|enviad[ao] desde|aportaci[oó]n)", re.I)
_YOURS = re.compile(r"^(?:enviad[ao] desde|traspaso|aportaci[oó]n)", re.I)


def _header(lines):
    for i, line in enumerate(lines[:15]):
        cells = [norm(c) for c in re.split("[;,\t]", line) if c.strip()]
        if cells == _COLUMNS:
            return i
    return None


def detect(text: str) -> bool:
    lines = [l for l in text.lstrip("\ufeff").splitlines()[:30] if l.strip()]
    at = _header(lines)
    return at is not None and "titular" in norm(" ".join(lines[:at]))


def parse(text: str, filename: str = "") -> Statement:
    out = Statement()
    lines = [l for l in text.lstrip("\ufeff").splitlines() if l.strip()]
    start = _header(lines)
    if start is None:
        raise ValueError("MyInvestor: the row 'Fecha Operación, Fecha Valor, Movimiento, Importe, Saldo' was not found")
    delim = sniff_delim(lines[start])
    names = [norm(c) for c in next(csv.reader([lines[start]], delimiter=delim))]
    where = [names.index(c) for c in _COLUMNS]

    def amount(value):
        return parse_number(value, "," if "," in value else ".")

    for n, line in enumerate(lines[start + 1:], start=start + 2):
        row = next(csv.reader([line], delimiter=delim))
        if len(row) <= max(where):
            out.skip(filename, n, "malformed row", line)
            continue
        day, _, text_, value, balance = (row[i].strip() for i in where)
        if out.is_foreign(currency_in(value), filename, n, line):
            continue
        try:
            leg = Leg(source=NAME, bank=READER.key, date=parse_dt(day), amount=amount(value), description=text_, balance_after=amount(balance) if balance else None, row=n, file=filename)
        except ValueError as e:
            out.skip(filename, n, str(e), line)
            continue
        period = _INTEREST.match(text_)
        if period:
            leg.description, leg.forced_kind = f"Interest {period[1]} - {period[2]}", "income" if leg.amount >= 0 else "expense"
        elif _FUND.search(text_) and not _MOVED.match(text_):
            leg.description, leg.forced_kind = f"{'Buy' if leg.amount < 0 else 'Sell'} {text_.rstrip(' @')}", "transfer"
            leg.wallet = wallet_name(NAME)
        out.legs.append(leg)
    return out


def classify(leg: Leg, rules) -> List[dict]:
    if leg.forced_kind == "transfer":
        src, dst = (leg.source, leg.wallet) if leg.amount < 0 else (leg.wallet, leg.source)
        return [entry("transfer", leg, **{"from": src, "to": dst, "from_conf": "certain", "to_conf": "certain", "_internal_only": True})]
    e = entry("expense" if leg.amount < 0 else "income", leg, account=leg.source)
    if _MOVED.match(leg.description):
        e["_bank_transfer"] = True                  # it does not say whose: the other statement does
        if _YOURS.match(leg.description):
            e["_yours"] = True                      # and if it is not here, it waits for it
            because(e, "The text says that it comes from another bank.")
    return [e]


READER = Reader("myinvestor", NAME, detect, parse, classify)

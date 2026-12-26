"""ImaginBank."""
import csv
import re
from typing import List

from ..models import Leg
from ..util import norm, parse_dt, parse_number
from .base import Reader, Statement, because, currency_in, entry, own_transfer, sniff_delim

NAME = "ImaginBank"
_IBAN = re.compile(r"[A-Z]{2}\d{2}[A-Z0-9]{11,30}")


def _is_header(line: str) -> bool:
    """'Concepto;Fecha;Importe;Saldo' - or with commas, when the file was edited and re-saved by a spreadsheet."""
    n = norm(line)
    return n.startswith("concepto") and "fecha" in n and "importe" in n


def detect(text: str) -> bool:
    head = text.lstrip("\ufeff").splitlines()[:6]
    return bool(head) and (head[0].upper().startswith(("IBAN;", "IBAN,")) or any(_is_header(l) for l in head))


def owns(text: str) -> bool:
    """Other Spanish banks also start by 'Concepto', with their columns in another order. Those are not of ImaginBank."""
    line = next((l for l in text.splitlines() if _is_header(l)), "")
    names = [norm(c) for c in re.split("[;,]", line)] + [""] * 4
    return "fecha" in names[1] and "importe" in names[2] and (not names[3] or names[3].startswith("saldo"))


def parse(text: str, filename: str = "") -> Statement:
    out = Statement()
    lines = [l for l in text.splitlines() if l.strip()]
    start = next((i + 1 for i, l in enumerate(lines) if _is_header(l)), None)
    if start is None:
        raise ValueError("ImaginBank CSV: header row 'Concepto;Fecha;Importe;Saldo' not found")
    delim = sniff_delim(lines[start - 1])
    for line in lines[:start - 1]:                      # 'ES00 0000...;100,00;...' under its own small header
        found = _IBAN.fullmatch(re.sub(r"\s", "", re.split("[;,]", line)[0]).upper())
        out.iban = out.iban or (found[0] if found else "")
    for n, line in enumerate(lines[start:], start=start + 1):
        parts = [p.strip() for p in next(csv.reader([line], delimiter=delim))]
        if len(parts) < 3:
            out.skip(filename, n, "malformed row", line)
            continue
        if out.is_foreign(currency_in(parts[2]), filename, n, line):
            continue
        try:
            date = parse_dt(parts[1])
            amount = parse_number(parts[2], ",")
            bal = parse_number(parts[3], ",") if len(parts) > 3 and parts[3] else None
        except ValueError as e:
            out.skip(filename, n, str(e), line)
            continue
        out.legs.append(Leg(source=NAME, bank=READER.key, date=date, amount=amount, description=parts[0],
                            balance_after=bal, row=n, file=filename))
    return out


def classify(leg: Leg, rules) -> List[dict]:
    low = leg.description.lower()
    for link in rules.get("imaginbank", {}).get("links", []):
        if link["match"].lower() in low:
            return [because(own_transfer(leg, link["account"], "certain"), f"Your rule for ImaginBank: the text has “{link['match']}”.")]
    e = entry("expense" if leg.amount < 0 else "income", leg, account=leg.source)
    for label in rules.get("imaginbank", {}).get("income_labels", {}):
        if low.startswith(label.lower()) and leg.amount > 0:
            return [because(e, f"The rule for ImaginBank: the text starts with “{label}”.")]                      # e.g. 'TRANSFER. EN DIV.' = dividends: plain income, nothing to ask
    e["ask"] = leg.amount > 0 and low.startswith("bizum")
    e["_bank_transfer"] = low.startswith("transf")   # may be one of your own transfers: the bank does not say whose
    if any(a.lower() in low for a in rules.get("imaginbank", {}).get("ambiguous", [])):
        e["notes"].append("unclear concept - is this income, or money moved from another of your accounts?")
        e["conf"] = "check"
        because(e, "Your rule for ImaginBank asks you to look at it.")
    return [e]


READER = Reader("imaginbank", NAME, detect, parse, classify, newest_first=True, owns=owns)

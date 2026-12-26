"""The bank formats that the user teaches: which column of a CSV is each thing.

  look(raw, asked)      what a file seems to be. `asked` has what the user already said, and the rest is worked out. What could be
                        two things is in "doubts", as a question. Nothing is saved while there is one
  Formats(saved)        the saved ones, as readers (ft/readers/base.py), and which of them a file is

A format is a bank ("My bank") with one or more layouts: its files from the web, the ones from its app, the ones of before they changed
the columns. A layout is recognised by its structure: the names of its columns or, if it has none, what there is in each one.
The database is in ft/migrations."""
import hashlib
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
from typing import List, Optional

from .models import Leg
from .readers import READERS
from .readers.base import CURRENCY, Reader, Statement, because, charge, entry, is_own, learned_hint, own_transfer
from .table import (DELIMITERS, ENCODINGS, MAX_BYTES, MAX_TEXT, ORDERS, NotReadable, currency_of, date_order, decimal_mark, decode, find_delimiter,
                    is_date, is_number, parse_amount, parse_date, read_rows, refuse_other_files, without_hint)
from .util import norm

ROLES = ("date", "text", "text2", "amount", "out", "in", "direction", "balance", "fee", "currency", "ref")
MONEY = ("amount", "out", "in", "balance", "fee")
HEADER_WITHIN = 60                  # lines that a bank may write before the names of the columns
SHOWN, SHOWN_BAD = 8, 50
SAMPLE = 500                        # rows that are enough to see how a file is. All of them are read before saving anything

_IBAN = re.compile(r"(?<![A-Z0-9])[A-Z]{2}\d{2}[A-Z0-9]{11,30}(?![A-Z0-9])")
_TOTAL = re.compile(r"(sub)?total(es|s)?( general| cargos| abonos)?|saldo (inicial|final|anterior|actual)|(opening|closing|previous|final) balance|"
                    r"sum(a|me|mary)?|saldo (iniziale|finale|precedente)|(anfangs|end|schluss)saldo|ancien solde|nouveau solde|solde (initial|final)", re.I)
_TRANSFER = re.compile(r"\b(transf\w*|traspas\w*|trasp|virement|vir|[uü]berweisung\w*|ueberweisung\w*|dauerauftrag|bonific\w*|giroconto|overboeking\w*|"
                       r"sepa|bank transfer|standing order|top-?up|recarga)\b", re.I)
_MAY_BE_BACK = re.compile(r"\bbizums?\b|\b(refund|reembolso|devoluci[oó]n|devol|rimborso|remboursement|r[uü]ckerstattung|estorno|reembolsament)\b", re.I)
_AROUND_A_NAME = re.compile(r"\b(transf\w*|traspas\w*|virement|vir|[uü]berweisung|bonifico|giroconto|sepa|inmediata|instant\w*|recibida|emitida|enviada|received|sent|"
                            r"bank|a favor|a su favor|orden|ordenante|beneficiario|de|del|a|para|to|from|von|an|da|per|of|por|desde|hacia)\b|[^\w\s]", re.I)
OUT_WORDS = {"d", "debe", "debit", "debito", "dbit", "dr", "cargo", "adeudo", "af", "s", "soll", "out", "outgoing", "gasto", "salida", "addebito", "dare"}
IN_WORDS = {"h", "haber", "haben", "credit", "credito", "crdt", "cr", "c", "abono", "bij", "in", "incoming", "ingreso", "entrada", "accredito", "avere"}

# ---------------------------------------------------------------- the names that banks give to their columns, the surest first
_NAMES = {
    "date": "fechaoperacion foperacion foper fechaoper fecha fechacontable fcontable fechamovimiento date transactiondate bookingdate datetime completeddate postingdate buchungstag "
            "buchungsdatum buchung datum dataoperazione datacontabile dataoperacio data dataoperacao datamovimento datamov dateoperation datedoperation datecomptable "
            "boekingsdatum boekdatum transactiedatum fechavalor fvalor valuedate valutadatum wertstellung valuta datavaluta datavalor datevaleur",
    "balance": "saldo saldodisponible saldocontable saldoeur balance runningbalance accountbalance solde kontostand saldonachbuchung saldonabuchung saldocontabile saldoapos saldofinal "
               "saldoposterior saldi",
    "out": "cargo cargos debe debito debitos debit debits adeudo adeudos gasto gastos salidas pagos paidout moneyout withdrawal withdrawals soll ausgaben addebito addebiti uscite "
           "dare saidas carrec carrecs deure importecargo debiteur",
    "in": "abono abonos haber credito creditos credit credits ingreso ingresos entradas paidin moneyin deposit deposits haben einnahmen accredito accrediti entrate avere "
          "abonament abonaments importeabono crediteur",
    "amount": "importe importeeur importemovimiento importeoperacion import amount amounteur betrag betrageur umsatz montant montanteur importo importoeur montante quantia valor "
              "bedrag bedrageur cantidad cuantia monto transactionamount kwota",
    "fee": "comision comisiones fee fees commission comissio comissao commissione commissioni gebuhr gebuhren frais kosten charges",
    "currency": "divisa moneda currency wahrung devise moeda munt valuta monnaie divise",
    "ref": "referencia ref referenciabanco reference transactionid idtransaccion idmovimiento idoperacion numerooperacion numoperacion noperacion transactionreference "
           "referenz transactiereferentie referencebanque riferimento id",
    "direction": "debehaber dh signo tipoimporte debitcredit creditdebit creditdebitindicator sollhaben sh afbij direction segno sens cargoabono",
    "text": "concepto conceptomovimiento descripcion descripcionmovimiento description concept concepte descripcio detalle movimiento operacion verwendungszweck buchungstext umsatztext "
            "libelle libelleoperation causale descrizione descrizioneoperazione descricao descritivo naamomschrijving omschrijving mededelingen details narrative memo merchant comercio "
            "establecimiento payee beneficiario beneficiary counterparty contraparte name nombre auftraggeberbeguenstigter observaciones masdatos moreinformation text texto tipo type",
}
_NAMES = {role: {n: i for i, n in enumerate(names.split())} for role, names in _NAMES.items()}
_NOT_IT = {"amount": re.compile("saldo|balance|solde|comision|fee|orig|tipo|cambio|rate|kurs|dispon|limite"), "currency": re.compile("orig|cambio|datum|data"),
           "out": re.compile("tarjeta|card|cuenta|account|fecha|date"), "in": re.compile("tarjeta|card|cuenta|account|fecha|date|ident"),
           "text": re.compile("fecha|date|datum|saldo|balance"), "balance": re.compile("fecha|date"), "date": re.compile("update|mandat"), "fee": re.compile("fecha|date")}


def _fits(role: str, name: str) -> int:
    """How much the name of a column sounds like this. 0 = nothing."""
    n = norm(name)
    if not n or (role in _NOT_IT and _NOT_IT[role].search(n)):
        return 0
    known = _NAMES[role]
    if n in known:
        return 300 - known[n]
    near = [i for k, i in known.items() if len(k) >= 5 and n.startswith(k)]
    if near:
        return 200 - min(near)
    near = [i for k, i in known.items() if len(k) >= 5 and k in n]
    return 100 - min(near) if near else 0


# ---------------------------------------------------------------- finding the table
def _is_data(cells):
    return any(is_date(c) for c in cells) and any(is_number(c) and not is_date(c) for c in cells)


def _is_header(cells):
    said = [c for c in cells if c]
    if len(said) < 2 or any(is_date(c) or is_number(c) or len(c) > 60 for c in said):
        return False
    return any(_fits("date", c) for c in said) and any(_fits(r, c) for r in ("amount", "out", "in") for c in said)


def _width(rows):
    data = [len(cells) for _, cells in rows[:SAMPLE] if _is_data(cells)] or [len(cells) for _, cells in rows]
    return Counter(data).most_common(1)[0][0] if data else 0


def find_header(rows) -> int:
    """Position in `rows` of the names of the columns. -1 = the file has none."""
    for i, (_, cells) in enumerate(rows[:HEADER_WITHIN]):
        if _is_header(cells):
            return i
    first = next((i for i, (_, cells) in enumerate(rows) if _is_data(cells)), 0)
    if 0 < first <= HEADER_WITHIN:
        above, data = rows[first - 1][1], rows[first][1]
        if sum(map(bool, above)) >= max(2, sum(map(bool, data)) - 2) and not any(is_date(c) or is_number(c) for c in above):
            return first - 1
    return -1


def _key(name: str) -> str:
    """The name of a column to compare it: without capitals, accents nor numbers, that can be a date."""
    plain = "".join(c for c in unicodedata.normalize("NFKD", name.casefold()) if not unicodedata.combining(c))
    ascii_ = " ".join(re.sub(r"[^a-z0-9%/ ]", " ", plain).split())
    return re.sub(r"\d+", "#", ascii_ or plain)[:80]


def _keys(cells) -> List[str]:
    keys = [_key(c) for c in cells]
    while keys and not keys[-1]:
        keys.pop()
    return keys


def _kinds(rows, width, most=.9) -> str:
    """What there is in each column: d(ate), n(umber), t(ext) or e(mpty)."""
    out = ""
    for i in range(width):
        cells = [c[i] for _, c in rows[:SAMPLE] if i < len(c) and c[i]]
        dates, numbers = sum(map(is_date, cells)), sum(map(is_number, cells))
        out += "e" if not cells else "d" if dates >= most * len(cells) else "n" if numbers >= most * len(cells) else "t"
    return out


def signature(spec: dict) -> str:
    if spec["header"] is not None:
        return "names|" + spec["delimiter"] + "|" + "\x1f".join(_keys(spec["header"]))
    return f"none|{spec['delimiter']}|{spec['kinds']}"


# ---------------------------------------------------------------- reading the rows
@dataclass
class Row:
    line: int
    cells: List[str]
    reason: Optional[str] = None        # why it is not a movement
    kind: str = ""                      # of what is left out: "total", "names", "currency" or "" if it is not understood
    date: str = ""
    text: str = ""
    amount: Decimal = Decimal(0)
    fee: Decimal = Decimal(0)
    balance: Optional[Decimal] = None
    ref: str = ""
    currency: str = ""

    @property
    def net(self):
        return self.amount - self.fee


def _at(cells, i) -> str:
    return cells[i] if i is not None and 0 <= i < len(cells) else ""


def _direction(word: str) -> int:
    if word.strip() in "+-" and word.strip():
        return -1 if word.strip() == "-" else 1
    n = norm(word)
    return -1 if n in OUT_WORDS else 1 if n in IN_WORDS else 0


def _signed(cells, spec) -> Decimal:
    c, mark = spec["columns"], spec["decimal"]
    if c["amount"] is not None:
        value = parse_amount(_at(cells, c["amount"]), mark)
        if c["direction"] is not None:
            word = _at(cells, c["direction"])
            way = _direction(word)
            if not way:
                raise ValueError(f"'{word[:40]}' does not say if the money goes in or out" if word else "nothing says if the money goes in or out")
            value = value * way
    else:
        out, into = (parse_amount(cell, mark) if cell and cell != "-" else Decimal(0) for cell in (_at(cells, c["out"]), _at(cells, c["in"])))
        if not _at(cells, c["out"]) and not _at(cells, c["in"]):
            raise ValueError("there is no amount")
        if out and into:
            raise ValueError("it has money out and money in at the same time")
        value = into + (out if spec["out_negative"] else -out)
    return -value if spec["invert"] and value else value


def _row(line, cells, spec, names, currency) -> Row:
    c, r = spec["columns"], Row(line, cells)
    texts = [t for t in (_at(cells, c["text"]), _at(cells, c["text2"])) if t]
    r.text = " · ".join(dict.fromkeys(texts))[:MAX_TEXT] or "No description"
    total = any(_TOTAL.fullmatch(x.rstrip(" :.")) for x in cells if x) and sum(1 for x in cells if x and not is_number(x) and not is_date(x)) <= 2
    if total and (spec["totals"] or not _at(cells, c["date"])):
        r.reason, r.kind = "it is a total, not a movement", "total"
        return r
    try:
        r.date = parse_date(_at(cells, c["date"]), spec["dates"])
        r.amount = _signed(cells, spec)
        r.fee = abs(parse_amount(_at(cells, c["fee"]), spec["decimal"])) if _at(cells, c["fee"]) and spec["fee_extra"] else Decimal(0)
        r.balance = parse_amount(_at(cells, c["balance"]), spec["decimal"]) if _at(cells, c["balance"]) else None
    except ValueError as ex:
        r.reason = str(ex)
        if names and _keys(cells) == names:
            r.reason, r.kind = "the names of the columns again", "names"
        return r
    said = _at(cells, c["currency"])
    money = next((x for x in (_at(cells, c[k]) for k in ("amount", "out", "in")) if x), "")
    r.currency = (currency_of(said) or currency_of(said.upper()) or said.upper()[:12]) if said else currency_of(money) or currency
    if r.currency not in ("", CURRENCY):
        r.reason, r.kind = f"it is in {r.currency}, and the app only understands euros", "currency"
    r.ref = _at(cells, c["ref"])[:100]
    return r


def _currency_said(above, header, spec) -> str:
    """The currency of the whole file: in the name of the amount ('Amount USD') or alone in a cell above the table."""
    c = spec["columns"]
    named = next((currency_of(_at(header or [], c[k]).upper()) for k in ("amount", "out", "in") if c[k] is not None and currency_of(_at(header or [], c[k]).upper())), "")
    if named:
        return named
    alone = {currency_of(cell.upper()) for _, cells in above for cell in cells if len(cell) <= 4 and currency_of(cell.upper())}
    return alone.pop() if len(alone) == 1 else ""


def read(above, header, body, spec) -> List[Row]:
    names, currency = _keys(header) if header else None, _currency_said(above, header, spec)
    rows = [_row(line, cells, spec, names, currency) for line, cells in body]
    times = Counter(r.ref for r in rows if not r.reason and r.ref)
    for r in rows:
        if times[r.ref] > 1:                    # it does not tell one row from another, so it is of no use
            r.ref = ""
    return rows


# ---------------------------------------------------------------- does the money fit with the balance?
def _pairs(rows):
    """Movements that go one after the other, both with their balance. A row that was not understood breaks the chain."""
    last, out = None, []
    for r in rows:
        if r.kind in ("total", "names"):
            continue
        ok = not r.reason and r.balance is not None
        if ok and last:
            out.append((last, r))
        last = r if ok else None
    return out


def _newest_first(rows) -> Optional[bool]:
    days = [r.date[:10] for r in rows if not r.reason]
    if not days or days[0] == days[-1]:
        return None
    return days[0] > days[-1]


def chain(rows, sign=1, fees=True) -> dict:
    """{"pairs", "ok", "newest": is the last movement the first row, "bad": lines that do not fit}."""
    pairs = _pairs(rows)
    net = lambda r: sign * r.amount - (r.fee if fees else 0)
    down = [abs(a.balance - b.balance - net(a)) < Decimal("0.005") for a, b in pairs]
    up = [abs(b.balance - a.balance - net(b)) < Decimal("0.005") for a, b in pairs]
    newest = _newest_first(rows)
    if sum(up) != sum(down):
        newest = sum(down) > sum(up)
    fits = down if newest else up
    return {"pairs": len(pairs), "ok": sum(fits), "newest": newest, "bad": [(a if newest else b).line for (a, b), ok in zip(pairs, fits) if not ok]}


# ---------------------------------------------------------------- working out what each column is
def _guess_columns(header, body, width) -> dict:
    c = dict.fromkeys(ROLES)
    body = [r for r in body[:SAMPLE] if _is_data(r[1])] or body[:SAMPLE]         # a line of totals at the end says nothing about the columns
    kinds = _kinds(body, width, .5)                             # a wrong cell must not make another column look better
    filled = [sum(1 for _, cells in body if _at(cells, i)) for i in range(width)]
    free = lambda i: i not in c.values()

    def best(role, allowed, least=1):
        options = [(_fits(role, header[i]), filled[i] > 0, -i) for i in range(min(width, len(header))) if free(i) and kinds[i] in allowed] if header else []
        top = max(options, default=(0,))
        return -top[2] if top[0] >= least else None

    c["date"] = best("date", "de")
    if c["date"] is None:
        c["date"] = next((i for i in range(width) if kinds[i] == "d"), None)
    c["balance"] = best("balance", "ne")
    c["out"], c["in"] = best("out", "ne"), best("in", "ne")
    c["amount"] = best("amount", "ne")
    if c["amount"] is not None and filled[c["amount"]]:
        c["out"] = c["in"] = None
    elif c["out"] is not None and c["in"] is not None:
        c["amount"] = None
    elif c["amount"] is None:
        only = c["out"] if c["out"] is not None else c["in"]
        c["out"] = c["in"] = None
        c["amount"] = only
    c["fee"] = best("fee", "ne")
    numbers = [i for i in range(width) if kinds[i] == "n" and free(i)]
    if c["amount"] is None and c["out"] is None and numbers:
        _guess_money(c, body, numbers)
    c["currency"] = best("currency", "te")
    c["ref"] = _guess_ref(best("ref", "tne", 201), body)
    values = lambda i: {_at(cells, i) for _, cells in body if _at(cells, i)}
    for i in range(width):
        if c["amount"] is not None and free(i) and kinds[i] == "t" and all(map(_direction, values(i))) and (len({_direction(v) for v in values(i)}) == 2 or (header and _fits("direction", _at(header, i)) > 200)):
            c["direction"] = i
            break
    said = sorted((i for i in range(width) if free(i) and kinds[i] in "tn" and (kinds[i] == "t" or (header and _fits("text", _at(header, i))))),
                  key=lambda i: (-_fits("text", _at(header or [], i)), -sum(len(_at(cells, i)) for _, cells in body)))
    if said:
        c["text"] = said[0]
        if len(said) > 1 and filled[said[0]] < len(body) / 2 and filled[said[1]]:
            c["text2"] = said[1]
    return c


def _guess_ref(i, body):
    values = [_at(cells, i) for _, cells in body if _at(cells, i)] if i is not None else []
    return i if values and len(set(values)) == len(values) else None


def _guess_money(c, body, numbers):
    """Without names: which number is the balance is known because it fits with the amount. If none does, only the first one is taken."""
    def fits(amount, balance):
        spec = {"columns": {**dict.fromkeys(ROLES), "date": c["date"], "amount": amount, "balance": balance}, "dates": order or "dmy", "decimal": mark or ",",
                "invert": False, "out_negative": False, "fee_extra": False, "totals": True}
        rows = [_row(line, cells, spec, None, "") for line, cells in body[:300]]
        found = max((chain(rows, sign) for sign in (1, -1)), key=lambda x: x["ok"])
        return found["ok"] if found["pairs"] and found["ok"] > found["pairs"] / 2 else 0
    order = date_order([_at(cells, c["date"]) for _, cells in body if is_date(_at(cells, c["date"]))])
    mark, _ = decimal_mark([_at(cells, i) for _, cells in body for i in numbers])
    options = [(fits(a, b), -a, -b) for a in numbers for b in numbers if a != b] if c["balance"] is None and len(numbers) <= 6 else []
    if options and max(options)[0]:
        c["amount"], c["balance"] = -max(options)[1], -max(options)[2]
        return
    for a, b in zip(numbers, numbers[1:]):
        if all(bool(_at(cells, a)) != bool(_at(cells, b)) for _, cells in body if is_date(_at(cells, c["date"]))) and all(any(_at(cells, i) for _, cells in body) for i in (a, b)):
            c["out"], c["in"] = a, b
            return
    c["amount"] = numbers[0]


# ---------------------------------------------------------------- a file that nobody has described
def _read_asked(asked) -> dict:
    """What came from the page, checked. It never goes further without passing through here."""
    if not isinstance(asked, dict):
        raise ValueError("The form is not valid.")
    out = {}
    for key, allowed in (("delimiter", DELIMITERS), ("encoding", ENCODINGS), ("dates", ORDERS), ("decimal", (",", "."))):
        if asked.get(key) is not None:
            if not isinstance(asked[key], str) or asked[key] not in allowed:
                raise ValueError("The form is not valid.")
            out[key] = asked[key]
    for key in ("invert", "fee_extra", "totals"):
        if asked.get(key) is not None:
            if not isinstance(asked[key], bool):
                raise ValueError("The form is not valid.")
            out[key] = asked[key]
    whole = lambda v: isinstance(v, int) and not isinstance(v, bool) and v >= 0
    if asked.get("header_line") is not None:
        if not whole(asked["header_line"]):
            raise ValueError("The form is not valid.")
        out["header_line"] = asked["header_line"]
    if asked.get("columns") is not None:
        c = asked["columns"]
        if not isinstance(c, dict) or set(c) - set(ROLES) or any(v is not None and not whole(v) for v in c.values()):
            raise ValueError("The form is not valid.")
        out["columns"] = {**dict.fromkeys(ROLES), **c}
    return out


def _nice(day: str) -> str:
    d = datetime.strptime(day[:10], "%Y-%m-%d")
    return f"{d.day} {d:%B %Y}"


def _problem_of(columns) -> str:
    used = [i for i in columns.values() if i is not None]
    if columns["date"] is None:
        return "Say which column is the date."
    if columns["amount"] is None and (columns["out"] is None or columns["in"] is None):
        return "Say which column is the amount."
    if columns["amount"] is not None and (columns["out"] is not None or columns["in"] is not None):
        return "Choose one column for the amount, or one for money out and another for money in."
    if len(used) != len(set(used)):
        return "The same column is chosen for two things."
    return ""


def _complete(spec, asked, above, header, body) -> list:
    """Fill in how the dates and the amounts are written. Returns the questions of what could be two things."""
    c, doubts = spec["columns"], []
    cells_of = lambda *roles: [_at(cells, c[r]) for _, cells in body for r in roles if c[r] is not None and _at(cells, c[r])]
    dates = [x for x in dict.fromkeys(cells_of("date")) if is_date(x)]
    if "dates" not in asked:
        width = max((len(cells) for _, cells in body), default=0)
        order = date_order(dates)
        if order is None:                       # another date of the same file can settle it: the value date
            others = dict.fromkeys(_at(cells, i) for i in range(width) if i != c["date"] for _, cells in body)
            order = date_order(dates + [x for x in others if is_date(x)])
        spec["dates"] = order or "dmy"
        if order is None:
            example = next((x for x in dates if parse_date(x, "dmy") != parse_date(x, "mdy")), dates[0])
            doubts.append({"key": "dates", "question": f"Which day is {example[:20]}?", "options": [
                {"value": o, "label": _nice(parse_date(example, o)) + ("" if parse_date(example, "dmy") != parse_date(example, "mdy") else f", {w} first")}
                for o, w in (("dmy", "day"), ("mdy", "month"))]})
    if "decimal" not in asked:
        money = list(dict.fromkeys(cells_of(*MONEY)))
        mark, doubtful = decimal_mark(money)
        spec["decimal"] = mark or ("," if spec["delimiter"] == ";" else ".")
        if doubtful:
            example = next(x for x in money if decimal_mark([x])[1])
            plain = re.sub(r"[^\d.,]", "", example)
            whole, cents = re.split(r"[.,]", plain)
            mine = "." if "." in plain else ","
            doubts.append({"key": "decimal", "question": f"How much is {example[:20]}?", "options": [
                {"value": "," if mine == "." else ".", "label": f"{whole + cents} euros"}, {"value": mine, "label": f"{plain}, with three decimals"}]})
    if c["out"] is not None:
        values = [x for x in (_try(parse_amount, x, spec["decimal"]) for x in cells_of("out")) if x]
        spec["out_negative"] = sum(v < 0 for v in values) > len(values) / 2
    rows = read(above, header, body[:SAMPLE], spec)
    good = [r for r in rows if not r.reason]
    if "fee_extra" not in asked and any(r.fee for r in good):
        on_top, inside = chain(rows)["ok"], chain(rows, fees=False)["ok"]
        mirror_top, mirror_in = chain(rows, -1)["ok"], chain(rows, -1, False)["ok"]
        if max(on_top, mirror_top) == max(inside, mirror_in):
            r = next(r for r in good if r.fee)
            doubts.append({"key": "fee_extra", "question": f"“{r.text[:40]}” is {abs(r.amount):.2f} with a fee of {r.fee:.2f}. Did the bank take the fee apart?", "options": [
                {"value": True, "label": "Yes, on top"}, {"value": False, "label": "No, it is included"}]})
        spec["fee_extra"] = max(on_top, mirror_top) >= max(inside, mirror_in)
        rows = read(above, header, body[:SAMPLE], spec)
        good = [r for r in rows if not r.reason]
    if "invert" not in asked and good:
        straight, mirror = chain(rows)["ok"], chain(rows, -1)["ok"]
        if mirror > straight and mirror >= chain(rows)["pairs"] / 2:
            spec["invert"] = True
        elif straight <= mirror and c["direction"] is None and (
                (c["amount"] is not None and all(r.amount >= 0 for r in good)) or (c["out"] is not None and not header)):
            r = next((r for r in good if r.amount), good[0])
            doubts.append({"key": "invert", "question": f"“{r.text[:40]}”, {abs(r.amount):.2f}, {_nice(r.date)}: what was it?", "options": [
                {"value": r.amount > 0, "label": "Money I spent"}, {"value": r.amount <= 0, "label": "Money I received"}]})
    return doubts


def _try(fn, *args):
    try:
        return fn(*args)
    except ValueError:
        return None


def look(raw: bytes, asked: dict = None) -> dict:
    """Everything that the page needs to show a file and correct how it is read, and the "spec" to save. NotReadable if there is nothing to do with it.
    "problem" says what is missing; with a problem or with doubts it cannot be saved."""
    asked = _read_asked(asked or {})
    refuse_other_files(raw)
    if len(raw) > MAX_BYTES:
        raise NotReadable(f"This file is too large ({len(raw) / 1048576:.0f} MB). Download a shorter period from your bank.")
    text, encoding = decode(raw, asked.get("encoding"))
    if not text.strip():
        raise NotReadable("This file is empty.")
    delimiter = asked.get("delimiter") or find_delimiter(text)
    rows = without_hint(read_rows(text, delimiter))
    if "header_line" in asked:
        at = next((i for i, (line, _) in enumerate(rows) if line == asked["header_line"]), -1)
    else:
        at = find_header(rows)
    header = rows[at][1] if at >= 0 else None
    above, body = rows[:max(at, 0)], rows[at + 1:]
    width = max(len(header or []), _width(body))
    if not asked and width < 2:
        raise NotReadable("There is no table in this file: the app looks for rows with a date and an amount.")
    if not asked and not body:
        raise NotReadable("This file has the names of the columns and no movements.")
    spec = {"delimiter": delimiter, "encoding": asked.get("encoding"), "header": header, "kinds": None, "dates": "dmy", "decimal": ",",
            "invert": False, "out_negative": False, "fee_extra": True, "totals": True, **{k: v for k, v in asked.items() if k in ("dates", "decimal", "invert", "fee_extra", "totals")}}
    columns = asked.get("columns") or _guess_columns(header, body, width)
    spec["columns"] = {r: i if i is not None and i < width else None for r, i in columns.items()}
    problem = _problem_of(spec["columns"]) or ("" if body else "This file has no movements.")
    doubts, found = [], []
    if not problem:
        doubts = _complete(spec, asked, above, header, body)
        found = read(above, header, body, spec)
        if not any(not r.reason or r.kind == "currency" for r in found):
            problem = "No row is understood like this. Check the columns and how the file is written."
    if header is None:
        spec["kinds"] = _kinds([(r.line, r.cells) for r in found if not r.reason] or body, width)
    return {"spec": spec, "doubts": doubts, "problem": problem, "encoding": encoding, "header_line": rows[at][0] if at >= 0 else 0,
            "lines": [{"line": line, "text": " | ".join(filter(None, cells))[:90]} for line, cells in rows[:max(15, at + 2)][:HEADER_WITHIN]],
            "columns": [{"name": _at(header or [], i)[:60] or f"Column {i + 1}", "sample": next((_at(cells, i) for _, cells in body if _at(cells, i)), "")[:40]} for i in range(width)],
            **report(found, spec)}


def report(rows: List[Row], spec) -> dict:
    """How the rows are read, for the preview."""
    good, left = [r for r in rows if not r.reason], [r for r in rows if r.reason]
    fit = chain(rows)
    bad, checks = set(fit["bad"]), []
    if fit["pairs"]:
        n = len(fit["bad"])
        if not n:
            checks.append({"ok": True, "text": f"The balance fits row by row ({fit['pairs'] + 1} rows)."})
        else:
            hint = "Swap money in and out: then it fits." if chain(rows, -1)["ok"] > fit["ok"] and chain(rows, -1)["ok"] > fit["pairs"] / 2 else \
                "A wrong column or a wrong sign does this." if n > fit["pairs"] / 2 else "Some movements may be missing in the file, or be in another order."
            checks.append({"ok": False, "text": f"The balance does not fit in {n} of {fit['pairs']} rows. {hint}"})
    elif spec["columns"]["balance"] is None and good:
        checks.append({"ok": None, "text": "Without a balance, the app cannot check the amounts. Look at them well."})
    late = [r for r in good if r.date[:10] > f"{datetime.now().year + 1}"]
    late = late or [r for r in good if r.date[:10] > f"{datetime.now():%Y-%m-%d}"]
    if late:
        checks.append({"ok": False, "text": f"{len(late)} row{'s have' if len(late) > 1 else ' has'} a date in the future ({_nice(late[0].date)}). Check the format of the dates."})
    if not fit["pairs"] and len(good) >= 5 and any(r.amount < 0 for r in good) and sum(r.amount > 0 for r in good) >= .8 * len(good):
        checks.append({"ok": False, "text": "Almost everything is money in. In the file of a credit card it is usually the other way round: swap them if so."})
    money = lambda v: None if v is None else float(v)
    return {"rows": [{"line": r.line, "date": r.date[:10], "text": r.text[:120], "amount": money(r.amount), "fee": money(r.fee), "balance": money(r.balance),
                      "fits": r.line not in bad} for r in good[:SHOWN]],
            "count": len(good), "checks": checks, "totals": sum(r.kind == "total" for r in left),
            "left": [{"line": r.line, "reason": r.reason, "text": " | ".join(filter(None, r.cells))[:120]} for r in sorted(left, key=lambda r: bool(r.kind))[:SHOWN_BAD]],
            "left_count": len(left), "from": min((r.date[:10] for r in good), default=None), "to": max((r.date[:10] for r in good), default=None)}


def change(spec: dict, asked: dict) -> dict:
    """A saved layout with some things said again, without a file. The structure that it is recognised by stays as it is."""
    asked = _read_asked(asked)
    width = len(spec["header"]) if spec["header"] is not None else len(spec["kinds"])
    new = {**spec, **{k: v for k, v in asked.items() if k in ("columns", "dates", "decimal", "invert", "fee_extra", "totals")}}
    if any(i is not None and i >= width for i in new["columns"].values()):
        raise ValueError("The form is not valid.")
    problem = _problem_of(new["columns"])
    if problem:
        raise ValueError(problem)
    return new


def said(spec: dict, header_line=None) -> dict:
    """A saved layout, as the answers that would give it again."""
    return {**{k: spec[k] for k in ("delimiter", "encoding", "columns", "dates", "decimal", "invert", "fee_extra", "totals")},
            **({} if header_line is None else {"header_line": header_line})}


# ---------------------------------------------------------------- the saved ones
@dataclass(frozen=True)
class Found:
    format: str                 # key
    layout: str                 # id
    header_line: int
    reader: Reader


class _File:
    """One file, read once for each way of cutting it."""

    def __init__(self, raw):
        self.raw, self._rows = raw, {}

    def rows(self, spec):
        how = (spec["encoding"], spec["delimiter"])
        if how not in self._rows:
            try:
                self._rows[how] = without_hint(read_rows(decode(self.raw, how[0])[0], how[1]))
            except NotReadable:
                self._rows[how] = []
        return self._rows[how]

    def parts(self, spec):
        """(rows above, names, movements, line of the names) if the file has this structure. None if it has not."""
        rows = self.rows(spec)
        if spec["header"] is not None:
            want = _keys(spec["header"])
            at = next((i for i, (_, cells) in enumerate(rows[:HEADER_WITHIN]) if _keys(cells) == want), None)
            return None if at is None else (rows[:at], rows[at][1], rows[at + 1:], rows[at][0])
        if not rows or _width(rows) != len(spec["kinds"]) or find_header(rows) >= 0:
            return None
        return [], None, rows, 0


def _understood(rows) -> bool:
    """If half of the rows make no sense, the bank changed something: it is asked again."""
    those = [r for r in rows if r.kind not in ("total", "names")]
    return sum(not r.reason or r.kind == "currency" for r in those) >= len(those) / 2


class Formats:
    """`saved`: Storage.formats()."""

    def __init__(self, saved=()):
        self.saved = [f for f in saved if not f["removed"]]
        self.readers = {f["key"]: self._reader(f) for f in self.saved}

    @property
    def all(self) -> dict:
        """{key: reader} of every bank that can be read."""
        return {**READERS, **self.readers}

    def _reader(self, f):
        names = [norm(r.name) for r in READERS.values()] + [norm(o["name"]) for o in self.saved if o is not f]
        return Reader(f["key"], f["name"], detect=lambda text: False, parse=lambda text, filename="": Statement(),      # `find` gives the ones that read
                      classify=lambda leg, rules: classify(leg, rules, names))

    def find(self, raw: bytes) -> Optional[Found]:
        """Which saved format this file has, if there is only one that it can be."""
        try:
            refuse_other_files(raw)
        except NotReadable:
            return None
        if len(raw) > MAX_BYTES or not self.saved:
            return None
        file, exact, close = _File(raw), [], []
        for f in self.saved:
            for layout in f["layouts"]:
                spec = layout["spec"]
                parts = file.parts(spec)
                if not parts:
                    continue
                rows = read(*parts[:3], spec)
                if not _understood(rows):
                    continue
                mine = (f, layout, parts[3])
                if spec["header"] is not None:
                    exact.append(mine)
                    continue
                kinds, used = _kinds([(r.line, r.cells) for r in rows if not r.reason], len(spec["kinds"])), set(spec["columns"].values())
                fit = chain(rows)
                if fit["pairs"] and fit["ok"] < fit["pairs"] / 2:
                    continue                            # nothing but the balance could tell that these are other columns
                if kinds == spec["kinds"]:
                    exact.append(mine)
                elif all(a == b or "e" in (a, b) or (i not in used and "d" not in (a, b)) for i, (a, b) in enumerate(zip(kinds, spec["kinds"]))):
                    close.append(mine)
        found = exact or close
        if len(found) != 1:
            return None
        f, layout, line = found[0]
        return Found(f["key"], layout["id"], line, replace(self.readers[f["key"]], parse=lambda _, filename="": statement(file, layout, f, filename)))

    def like(self, header) -> Optional[str]:
        """The format that has most of these names: its bank may have changed the columns."""
        mine = {k for k in _keys(header or []) if k}
        best = max(((len(mine & set(_keys(l["spec"]["header"]))) / len(mine | set(_keys(l["spec"]["header"]))), f["key"])
                    for f in self.saved for l in f["layouts"] if l["spec"]["header"] and mine), default=(0, None))
        return best[1] if best[0] >= .5 else None


def _raw_key(cells) -> str:
    """The row as the bank wrote it, whatever the app understands of it. Only what every encoding writes the same."""
    text = "\x1f".join(re.sub(r"[^\x21-\x7e]", "", c) for c in cells).rstrip("\x1f")
    return hashlib.sha256(text.encode()).hexdigest()[:20]


def statement(file: _File, layout, f, filename) -> Statement:
    """A file read with a saved layout."""
    spec, out = layout["spec"], Statement()
    above, header, body, _ = file.parts(spec)
    rows = read(above, header, body, spec)
    fit = chain(rows)
    for r in rows:
        line = " | ".join(r.cells)[:MAX_TEXT]
        if r.kind == "currency":
            out.is_foreign(r.currency, filename, r.line, line)
        elif r.kind == "names":
            continue
        elif r.reason:
            out.skip(filename, r.line, r.reason, line)
        else:
            out.legs.append(Leg(source=f["name"], bank=f["key"], date=r.date, amount=float(r.amount), description=r.text, fee=float(r.fee), ref=r.ref,
                                balance_after=None if r.balance is None else float(r.balance), row=r.line, file=filename,
                                raw=_raw_key(r.cells), newest_first=bool(fit["newest"])))
    ibans = {m for _, cells in above for c in cells for m in _IBAN.findall(re.sub(r"[ -]", "", c.upper()).replace(":", " "))}
    out.iban = ibans.pop() if len(ibans) == 1 else ""
    if fit["bad"]:
        n = len(fit["bad"])
        out.notes.append(f"the balance does not fit with the amounts in {n} row{'s' if n > 1 else ''} (the first one is row {min(fit['bad'])}). "
                         "Movements may be missing in the file, or a column may be wrong")
    return out


def classify(leg: Leg, rules, banks) -> List[dict]:
    """`banks`: the names of the other ones, that show up in the text when money goes to them or comes from them."""
    text, squashed = leg.description, norm(leg.description)
    own = next((acc for iban, acc in rules.get("own_ibans", {}).items() if len(iban) > 14 and norm(iban) in squashed), None)
    hint = learned_hint(leg, rules)
    moved = bool(_TRANSFER.search(text))
    if own and own != leg.source:
        out = [because(own_transfer(leg, own, "certain"), f"The account number is the one of {own}.")]
    elif hint or (moved and is_own(_AROUND_A_NAME.sub(" ", text), rules)):
        out = [because(own_transfer(leg, hint, "hint"), "You told the app to remember it." if hint else "It is a transfer with your name.")]
    else:
        e = entry("expense" if leg.amount < 0 else "income", leg, account=leg.source)
        e["ask"] = leg.amount > 0 and bool(_MAY_BE_BACK.search(text))
        name = " ".join(_AROUND_A_NAME.sub(" ", text).split()) if moved else ""
        e["_name"] = name if len(name.split()) > 1 and not re.search(r"\d", name) else ""       # who it may be, to ask if it is you
        e["_bank_transfer"] = moved or any(len(b) > 4 and b in squashed for b in banks)       # may be the other half of a transfer of yours
        out = [e]
    if leg.fee > 0:
        out.append(charge(leg, leg.fee, f"Fee - {text}", "fee"))
    return out

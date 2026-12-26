"""Reading a CSV that nobody has described: its bytes, its columns, its dates and its amounts.

Nothing is guessed when it could be two things: `date_order` and `decimal_mark` answer None, and the user is asked (see ft/layouts.py)."""
import csv
import io
import re
import unicodedata
from collections import Counter
from datetime import datetime
from decimal import Decimal
from functools import lru_cache
from typing import List, Optional, Tuple

from .util import fix_mojibake

MAX_BYTES, MAX_ROWS, MAX_COLUMNS, MAX_TEXT = 8 * 1024 * 1024, 20_000, 60, 300
DELIMITERS = {";": "Semicolon ;", ",": "Comma ,", "\t": "Tab", "|": "Bar |"}
ENCODINGS = {"utf-8": "UTF-8", "cp1252": "Western (Windows)", "cp1250": "Central European (Windows)", "cp850": "MS-DOS", "mac_roman": "Mac", "utf-16": "UTF-16"}


class NotReadable(ValueError):
    """This file cannot be read as a table. The message is for the user."""


# ---------------------------------------------------------------- the file
_SAVE_AS = "Open it with a spreadsheet and save it as CSV, or look for the CSV download in the website of your bank."


def refuse_other_files(raw: bytes) -> None:
    """A useful message for what is not a text with columns. Only by how the file starts, so it is quick."""
    head = raw[:4096]
    start = head.lstrip(b"\xef\xbb\xbf \t\r\n")[:512].lower()
    if head.startswith(b"PK\x03\x04"):
        if b"xl/" in head or b"[Content_Types]" in head or b"opendocument.spreadsheet" in head:
            raise NotReadable(f"This is a spreadsheet (Excel or similar), not a CSV. {_SAVE_AS}")
        raise NotReadable("This is a compressed file. Take the CSV out of it and add only that.")
    if head.startswith(b"\xd0\xcf\x11\xe0"):
        raise NotReadable(f"This is an old Excel file (.xls), not a CSV. {_SAVE_AS}")
    if start.startswith(b"%pdf"):
        raise NotReadable("This is a PDF, and the app cannot read it. Look for the CSV download in the website of your bank.")
    if start.startswith((b"<!doctype html", b"<html", b"<table", b"<head", b"<meta")):
        raise NotReadable(f"This is a web page, even if its name says something else. {_SAVE_AS}")
    if start.startswith((b"<?xml", b"<ofx", b"ofxheader", b"!type:", b":20:")):
        raise NotReadable("This is a file for accounting programs (OFX, QIF, XML or similar), not a CSV. Look for the CSV download in the website of your bank.")
    if head.startswith((b"\x89PNG", b"\xff\xd8\xff", b"GIF8", b"\x1f\x8b", b"Rar!", b"7z\xbc\xaf", b"RIFF")):
        raise NotReadable("This is not a CSV file.")


def decode(raw: bytes, encoding: str = None) -> Tuple[str, str]:
    """(text, encoding). The one that is asked for never fails: what does not fit is seen in the preview."""
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", "replace"), "utf-16"
    if encoding:
        if encoding not in ENCODINGS:
            raise NotReadable("The app does not know this encoding.")
        return raw.decode("utf-8-sig" if encoding == "utf-8" else encoding, "replace"), encoding
    if b"\0" in raw[:4096]:
        for name, zeros in (("utf-16-le", raw[1:400:2]), ("utf-16-be", raw[0:400:2])):
            if zeros.count(0) > len(zeros) * .7:
                return raw.decode(name, "replace"), "utf-16"
        raise NotReadable("This is not a CSV file: it has data that is not text.")
    try:
        return fix_mojibake(raw.decode("utf-8-sig")), "utf-8"
    except UnicodeDecodeError:
        return raw.decode("cp1252", "replace"), "cp1252"


def _cell(text: str) -> str:
    text = " ".join(text.replace("\ufeff", "").split())
    return text[2:-1].strip() if text.startswith('="') and text.endswith('"') else text        # ="0001", to keep zeros in Excel


def read_rows(text: str, delimiter: str, quotes=True, limit=None) -> List[Tuple[int, List[str]]]:
    """[(line of the file, cells)], without the empty ones."""
    out = []
    reader = csv.reader(io.StringIO(text.replace("\0", ""), newline=""), delimiter=delimiter, quoting=csv.QUOTE_MINIMAL if quotes else csv.QUOTE_NONE)
    try:
        for cells in reader:
            if quotes and any(c.count("\n") > 8 for c in cells):
                raise csv.Error("a quote that is never closed")
            cells = [_cell(c) for c in cells] if quotes else [_cell(c).strip('"') for c in cells]
            if not any(cells):
                continue
            if len(cells) > MAX_COLUMNS and any(cells[MAX_COLUMNS:]):
                raise NotReadable("This file has too many columns to be a bank statement.")
            out.append((reader.line_num, cells[:MAX_COLUMNS]))
            if limit and len(out) >= limit:
                break
            if len(out) > MAX_ROWS:
                raise NotReadable(f"This file has more than {MAX_ROWS:,} rows. Download a shorter period from your bank.")
    except csv.Error:
        if quotes:                              # a lonely quote in a text, that is not there to group
            return read_rows(text, delimiter, False, limit)
        raise NotReadable("This file cannot be read as a table with columns.") from None
    return out


def spreadsheet_hint(text: str) -> Optional[str]:
    """The 'sep=;' that some files have in their first line, for Excel."""
    m = re.match(r'\s*"?sep=(.)"?\s*[\r\n]', text)
    return m[1] if m and m[1] in DELIMITERS else None


def without_hint(rows):
    return rows[1:] if rows and re.match(r'"?sep=', rows[0][1][0], re.I) else rows


def find_delimiter(text: str) -> str:
    hint = spreadsheet_hint(text)
    if hint:
        return hint
    best = (0, ";")
    for d in DELIMITERS:
        rows = read_rows(text, d, limit=80)
        widths = Counter(len(cells) for _, cells in rows if len(cells) > 1)
        if not widths:
            continue
        width, n = widths.most_common(1)[0]
        good = [cells for _, cells in rows if len(cells) == width]
        useful = sum(1 for cells in good if any(is_date(c) for c in cells) and any(is_number(c) for c in cells))
        score = n / len(rows) + 2 * useful / len(rows) + min(width, 10) / 100
        if score > best[0]:
            best = (score, d)
    return best[1]


# ---------------------------------------------------------------- dates
_MONTHS = {name: n for n, names in enumerate((
    "jan january ene enero gen gener gennaio janv janvier januar januari janeiro", "feb february febrero febrer febbraio fev fevrier februar februari fevereiro",
    "mar march marzo marc mars marz maart mrt marco", "apr april abr abril aprile avr avril", "may mayo mai maig maggio mag mei maio",
    "jun june junio juny giugno giu juin juni junho", "jul july julio juliol luglio lug juil juillet juli julho", "aug august ago agosto agost aout augustus",
    "sep sept september septiembre setembre settembre set septembre setembro", "oct october octubre ottobre ott octobre okt oktober out outubro",
    "nov november noviembre novembre novembro", "dec december dic diciembre desembre des dicembre decembre dez dezember dezembro"), start=1) for name in names.split()}
_TIME = r"(?:[T ,]+(?P<h>\d{1,2})[:.h](?P<m>\d{2})(?:[:.](?P<s>\d{2}))?(?:[.,]\d+)?(?: ?(?P<ap>[ap])\.?m\.?)?(?: ?(?:Z|UTC|GMT|CES?T|[+-]\d{2}:?\d{2}))?)?"
_FORMS = [(kind, re.compile(form + _TIME, re.I)) for kind, form in (
    ("ymd", r"(?P<a>\d{4})[-/.](?P<b>\d{1,2})[-/.](?P<c>\d{1,2})"),
    ("compact", r"(?P<a>\d{8})"),
    ("numbers", r"(?P<a>\d{1,2})(?P<sep>[-/. ])(?P<b>\d{1,2})(?P=sep)(?P<c>\d{4}|\d{2})"),
    ("named", r"(?P<a>\d{1,2})[-/. ]*(?:de )?(?P<b>[^\W\d_]{3,10})[-/., ]*(?:de )?(?P<c>\d{4}|\d{2})"),
    ("english", r"(?P<b>[^\W\d_]{3,10})\.? (?P<a>\d{1,2})(?:st|nd|rd|th)?,? (?P<c>\d{4})"))]
ORDERS = ("dmy", "mdy", "ymd")


@lru_cache(4096)
def _form(cell):
    if 6 <= len(cell) <= 48 and any(c.isdigit() for c in cell):
        for kind, form in _FORMS:
            m = form.fullmatch(cell)
            if m:
                return kind, m
    return None, None


def _plain(word):
    return "".join(c for c in unicodedata.normalize("NFKD", word.lower()) if c.isalpha() and not unicodedata.combining(c))


@lru_cache(4096)
def parse_date(cell: str, order: str) -> str:
    """ISO date and time. `order` only matters if the month is a number and the year is not first: '01/02/2026'."""
    kind, m = _form(cell)
    if not m:
        raise ValueError("there is no date" if not cell else f"'{cell[:40]}' is not a date")
    a, b, c = m["a"], m["b"] if kind != "compact" else None, m["c"] if kind != "compact" else None
    if kind == "ymd":
        y, mo, d = a, b, c
    elif kind == "compact":
        y, mo, d = a[:4], a[4:6], a[6:]
        if not 1970 <= int(y) <= 2100:
            if order == "ymd":
                raise ValueError(f"'{cell}' is not a date")
            d, mo, y = (a[:2], a[2:4], a[4:]) if order == "dmy" else (a[2:4], a[:2], a[4:])
    elif kind in ("named", "english"):
        d, y, mo = a, c, _MONTHS.get(_plain(b), 0)
    elif order == "ymd":
        if len(c) == 4:
            raise ValueError(f"'{cell[:40]}' does not start with the year")
        y, mo, d = a, b, c
    else:
        d, mo, y = (a, b, c) if order == "dmy" else (b, a, c)
    y = int(y) + (0 if int(y) > 99 else 2000 if int(y) < 70 else 1900)
    hour = int(m["h"] or 0)
    if m["ap"]:
        hour = hour % 12 + (12 if m["ap"].lower() == "p" else 0)
    try:
        found = datetime(y, int(mo), int(d), hour, int(m["m"] or 0), int(m["s"] or 0))
    except ValueError:
        raise ValueError(f"'{cell[:40]}' is not a date with the {'day' if order == 'dmy' else 'month' if order == 'mdy' else 'year'} first") from None
    if not 1970 <= found.year <= 2100:
        raise ValueError(f"'{cell[:40]}' has an impossible year")
    return found.strftime("%Y-%m-%dT%H:%M:%S")


def _reads(cell, order):
    try:
        return bool(parse_date(cell, order))
    except ValueError:
        return False


@lru_cache(4096)
def is_date(cell: str) -> bool:
    return _form(cell)[1] is not None and any(_reads(cell, o) for o in ORDERS)


def date_order(cells) -> Optional[str]:
    """How these dates are written, or None if they could be read in two ways. `cells`: all the dates of the file."""
    forms = [(c, *_form(c)) for c in cells]
    loose = [(c, m) for c, kind, m in forms if kind == "numbers" or (kind == "compact" and not _reads(c, "ymd"))]
    if not loose:
        return "ymd"
    fits = {o: sum(_reads(c, o) for c, _ in loose) for o in ORDERS}
    top = max(fits.values())
    if fits["dmy"] == fits["mdy"] == top:
        return "dmy" if all(m.groupdict().get("sep") == "." for _, m in loose) else None        # nobody writes 12.31.2026
    return next(o for o in ORDERS if fits[o] == top)


# ---------------------------------------------------------------- amounts
CODES = frozenset("EUR USD GBP CHF SEK NOK DKK ISK PLN CZK HUF RON BGN TRY RUB UAH JPY CNY HKD SGD KRW INR THB IDR MYR PHP VND ILS AED SAR EGP MAD TND ZAR "
                  "AUD NZD CAD MXN BRL ARS CLP COP PEN UYU BTC ETH USDT USDC".split())
_MONEY = re.compile(r"(?<![A-Za-z])(?:" + "|".join(sorted(CODES)) + r"|[Ee]uros?|EUROS?)(?![A-Za-z])|[€$£¥]")
_SIGNS = {"€": "EUR", "$": "USD", "£": "GBP", "¥": "JPY"}


_HAS_DIGIT = re.compile(r"\d")


def currency_of(text: str) -> str:
    """The currency that a cell or the name of a column says. '' if it says none."""
    m = _MONEY.search(text or "")
    if not m:
        return ""
    return _SIGNS.get(m[0], "EUR" if m[0].upper().startswith("EURO") else m[0])


def _split(cell: str):
    """(is it negative, digits with their marks). ValueError if it is not an amount."""
    if not _HAS_DIGIT.search(cell):
        raise ValueError("there is no amount" if not cell else f"'{cell[:40]}' is not an amount")
    body = _MONEY.sub("", cell).replace("−", "-").replace("–", "-").replace("’", "'").strip()
    m = re.fullmatch(r"\((?P<p>[^()]+)\)|(?P<s>[+-]?) ?(?P<n>[\d.,' ]+?) ?(?P<e>[+-]?)", body) if len(body) <= 40 else None
    digits = m and (m["p"] or m["n"]).strip()
    if not m or not re.fullmatch(r"[\d.,' ]*\d[\d.,' ]*", digits) or (m["s"] and m["e"]):
        raise ValueError("there is no amount" if not cell else f"'{cell[:40]}' is not an amount")
    return bool(m["p"]) or "-" in (m["s"] or "") + (m["e"] or ""), digits


@lru_cache(4096)
def is_number(cell: str) -> bool:
    try:
        return bool(_split(cell)) and _form(cell)[0] not in ("ymd", "numbers")
    except ValueError:
        return False


def parse_amount(cell: str, mark: str) -> Decimal:
    """`mark` is the one of the cents. Strict: '1.234' with a point for the cents is refused, and not read as 1.23."""
    negative, digits = _split(cell)
    other = "," if mark == "." else "."
    m = re.fullmatch(rf"(?P<w>\d{{1,3}}(?P<t>[{re.escape(other)}' ])\d{{3}}(?:(?P=t)\d{{3}})*|\d*)(?:{re.escape(mark)}(?P<c>\d+))?", digits)
    if not m or not (m["w"] or m["c"]):
        raise ValueError(f"'{cell[:40]}' is not an amount with a {'comma' if mark == ',' else 'point'} for the cents")
    if (m["c"] or "")[2:].strip("0"):
        raise ValueError(f"'{cell[:40]}' has more than two decimals")
    value = Decimal(f"{re.sub(r'[^0-9]', '', m['w']) or 0}.{(m['c'] or '0')[:2]}")
    if value >= Decimal("1e9"):
        raise ValueError(f"'{cell[:40]}' is too large")
    return -value if negative and value else value


def decimal_mark(cells) -> Tuple[Optional[str], bool]:
    """(mark of the cents or None, could it be two things). (None, False) = there are no marks at all."""
    votes, doubtful = Counter(), False
    for c in cells:
        try:
            digits = re.sub(r"[' ]", "", _split(c)[1])
        except ValueError:
            continue
        marks = [x for x in digits if x in ".,"]
        if not marks:
            continue
        if len(set(marks)) == 2:
            votes[marks[-1]] += 1
        elif len(marks) > 1:
            votes["," if marks[0] == "." else "."] += 1
        else:
            whole, cents = re.split(r"[.,]", digits)
            if len(cents) == 3 and 1 <= len(whole) <= 3 and whole.strip("0"):
                doubtful = True
            else:
                votes[marks[0]] += 1
    if votes:
        return votes.most_common(1)[0][0], False
    return None, doubtful

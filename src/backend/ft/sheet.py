"""An Excel file (.xlsx) as the CSV that the rest of the app reads. Only the first sheet with something in it, with its values as they are:
dates as 2026-01-31 and numbers with a point. Only the standard library, because it also runs in the browser."""
import csv
import io
import re
import zipfile
from datetime import datetime, timedelta
from xml.etree import ElementTree

MAX_XML, MAX_ROWS, MAX_COLUMNS = 40 * 1024 * 1024, 20_100, 60
_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
_DATE_IDS = {*range(14, 23), 45, 46, 47}


class _Book:
    def __init__(self, raw: bytes):
        self.zip = zipfile.ZipFile(io.BytesIO(raw))
        self.left = MAX_XML                         # a small file can grow without end when it is opened

    def xml(self, name):
        if name not in self.zip.namelist():
            return None
        with self.zip.open(name) as f:
            data = f.read(self.left + 1)
        self.left -= len(data)
        if self.left < 0 or b"<!DOCTYPE" in data or b"<!ENTITY" in data:
            raise ValueError("not a normal spreadsheet")
        return ElementTree.fromstring(data)

    def sheets(self):
        """The paths of its sheets, in order."""
        book, rels = self.xml("xl/workbook.xml"), self.xml("xl/_rels/workbook.xml.rels")
        where = {r.get("Id"): r.get("Target") for r in rels}
        self.epoch = datetime(1904, 1, 1) if any(p.get("date1904") in ("1", "true") for p in book.iter(_NS + "workbookPr")) else datetime(1899, 12, 30)
        for s in book.iter(_NS + "sheet"):
            path = where.get(s.get(_REL)) or ""
            yield path.lstrip("/") if path.startswith("/") else "xl/" + path


def _text(node):
    """Without the phonetic guides (rPh)."""
    return "".join(t.text or "" for part in [node, *node.findall(_NS + "r")] for t in part.findall(_NS + "t"))


def _date_styles(styles) -> set:
    if styles is None:
        return set()
    codes = {int(f.get("numFmtId")): re.sub(r'"[^"]*"|\[[^\]]*\]|\\.', "", f.get("formatCode") or "") for f in styles.iter(_NS + "numFmt")}
    found = styles.find(_NS + "cellXfs")
    ids = [int(x.get("numFmtId") or 0) for x in (found if found is not None else ())]
    return {i for i, n in enumerate(ids) if n in _DATE_IDS or re.search(r"[ymdh]", codes.get(n, ""), re.I)}


def _column(ref):
    n = 0
    for letter in re.match(r"[A-Z]*", ref or "")[0]:
        n = n * 26 + ord(letter) - 64
    return n - 1


def _value(cell, texts, dates, epoch):
    kind, v = cell.get("t"), cell.find(_NS + "v")
    if kind == "inlineStr":
        inside = cell.find(_NS + "is")
        return "" if inside is None else _text(inside)
    if v is None or not v.text:
        return ""
    if kind == "s":
        return texts[int(v.text)]
    if kind in ("str", "e", "b", "d"):
        return v.text
    number = float(v.text)
    if int(cell.get("s") or 0) in dates:
        when = epoch + timedelta(seconds=round(number * 86400))
        return f"{when:%Y-%m-%d}" if when.time() == datetime.min.time() else f"{when:%Y-%m-%d %H:%M:%S}"
    return str(int(number)) if number == int(number) else f"{number:.8f}".rstrip("0")      # Excel keeps 0.1 + 0.2


def _rows(sheet, texts, dates, epoch):
    out = []
    for row in sheet.iter(_NS + "row"):
        cells = {}
        for n, cell in enumerate(row.findall(_NS + "c")):
            at = _column(cell.get("r")) if cell.get("r") else n
            if at < MAX_COLUMNS:
                cells[at] = " ".join(_value(cell, texts, dates, epoch).split())
        if any(cells.values()):
            out.append([cells.get(i, "") for i in range(max(cells) + 1)])
        if len(out) > MAX_ROWS:
            break
    if not out:
        return []
    width = max(map(len, out))
    out = [r + [""] * (width - len(r)) for r in out]
    used = [i for i in range(width) if any(r[i] for r in out)]          # banks leave a margin on the left
    return [[r[i] for i in used] for r in out]


def as_csv(raw: bytes) -> bytes:
    """The CSV of an .xlsx, or the same bytes if it is anything else. One that cannot be read is given back as it came: whoever reads it says why."""
    if not raw.startswith(b"PK\x03\x04"):
        return raw
    try:
        book = _Book(raw)
        paths = list(book.sheets())
        shared = book.xml("xl/sharedStrings.xml")
        texts = [_text(si) for si in shared.findall(_NS + "si")] if shared is not None else []
        dates = _date_styles(book.xml("xl/styles.xml"))
        for path in paths:
            sheet = book.xml(path)
            rows = _rows(sheet, texts, dates, book.epoch) if sheet is not None else []
            if len(rows) > 1:
                out = io.StringIO()
                csv.writer(out, delimiter=";", lineterminator="\n").writerows(rows)
                return out.getvalue().encode("utf-8")
    except (zipfile.BadZipFile, ElementTree.ParseError, ValueError, KeyError, IndexError, TypeError, AttributeError, OverflowError, RuntimeError, NotImplementedError, EOFError, OSError):
        pass
    return raw

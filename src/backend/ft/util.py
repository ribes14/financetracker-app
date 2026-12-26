import re
import unicodedata
from datetime import datetime
from decimal import ROUND_HALF_EVEN, Decimal


def minor(value, digits: int = 2) -> int:
    """12.34 -> 1234, through the decimal text of the number: 1.15 * 100 is not 115 in floating point."""
    return int(Decimal(repr(value)).scaleb(digits).to_integral_value(ROUND_HALF_EVEN))


def norm(s: str) -> str:
    """lowercase, accent-stripped, alphanumerics only (for header / pattern matching)."""
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]", "", s.lower())


def fix_mojibake(text: str) -> str:
    """Revolut ES exports are sometimes UTF-8 that was re-decoded as latin-1 ('finalizaciÃ³n')."""
    if re.search(r"Ã[\x80-\xbf]|Â[\x80-\xbf]", text):
        try:
            return text.encode("latin-1").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            return text
    return text


def decode_bytes(raw: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8"):
        try:
            return fix_mojibake(raw.decode(enc))
        except UnicodeDecodeError:
            continue
    for enc in ("cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def parse_number(val, decimal: str = ".") -> float:
    """Parse '1.234,56EUR' / '-114.52' / '5220.000000'. `decimal` is the decimal separator."""
    if val is None:
        return 0.0
    s = str(val).strip()
    s = re.sub(r"[A-Za-z€$£\s ]", "", s)
    if not s:
        return 0.0
    if decimal == ",":
        s = s.replace(".", "").replace(",", ".")
    else:
        s = s.replace(",", "")
    try:
        return float(s)
    except ValueError:
        raise ValueError(f"cannot parse number: {val!r}")


_DT_FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d", "%d/%m/%Y %H:%M:%S",
               "%d/%m/%Y", "%d.%m.%Y %H:%M:%S", "%d.%m.%Y")


def parse_dt(s: str) -> str:
    """Return ISO 'YYYY-MM-DDTHH:MM:SS'. Raises ValueError (never silently uses today)."""
    s = (s or "").strip()
    if not s:
        raise ValueError("empty date")
    if re.match(r"^\d{4}-\d{2}-\d{2}T", s):          # ISO incl. TR's trailing Z / micros
        try:
            return datetime.fromisoformat(s.replace("Z", "+00:00")).strftime("%Y-%m-%dT%H:%M:%S")
        except ValueError:
            pass
    for fmt in _DT_FORMATS:
        try:
            return datetime.strptime(s[:19], fmt).strftime("%Y-%m-%dT%H:%M:%S")
        except ValueError:
            continue
    raise ValueError(f"cannot parse date: {s!r}")

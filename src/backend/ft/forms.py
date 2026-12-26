"""Reading what a person typed in a form. Nothing is guessed: what is not clear is asked again, with a message for them."""
import hashlib
import json
import re
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

from .categories import NOTE_SEP, NOTE_MAX, split_note, with_note
from .looks import COLORS, ICONS
from .storage import Request
from .util import norm

MAX_AMOUNT = Decimal("999999999.99")
OLDEST = "1970-01-01"
NAME_MAX, TEXT_MAX, RULE_MAX = 60, 120, 200
ACCOUNT_TYPES = ("checking", "savings", "cash", "investment", "pocket", "other")
KINDS = ("expense", "income", "refund", "transfer")


class FormError(ValueError):
    """The message is for the user."""


def amount(value, what="amount", zero=False, negative=False) -> float:
    """'12,5', '12.50', '1.234,56' or a number. '1.234' could be two things, so it is asked."""
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise FormError(f"Write the {what}.")
    text = value if isinstance(value, str) else format(Decimal(repr(value)), "f") if abs(value) < 1e15 else "x"
    text = re.sub(r"[\s€]", "", text).replace("−", "-")
    if not text:
        raise FormError(f"Write the {what}.")
    body = re.fullmatch(r"([+-]?)([0-9][0-9.,]*|[.,][0-9]+)", text)
    if not body:
        raise FormError(f"The {what} is not a number: use only digits and a comma or a point for the cents.")
    sign, number = body.groups()
    marks = [c for c in number if c in ".,"]
    if len(set(marks)) == 2:                            # 1.234,56 or 1,234.56: the last one is for the cents
        thousands = marks[0]
        whole, _, cents = number.rpartition(marks[-1])
        if marks.count(marks[-1]) > 1 or not re.fullmatch(rf"\d{{1,3}}({re.escape(thousands)}\d{{3}})+", whole):
            raise FormError(f"The {what} is not clear. Write it like 1234,56.")
        number = whole.replace(thousands, "") + "." + cents
    elif len(marks) > 1:                                # 1.234.567
        if not re.fullmatch(r"\d{1,3}([.,]\d{3})+", number):
            raise FormError(f"The {what} is not clear. Write it like 1234,56.")
        number = re.sub(r"[.,]", "", number)
    elif marks:
        whole, cents = re.split(r"[.,]", number)
        if isinstance(value, str) and len(cents) == 3 and whole.strip("0"):
            raise FormError(f"Is that {whole + cents} or {whole},{cents[:2]}? Write the {what} without a mark for the thousands.")
        number = f"{whole or 0}.{cents or 0}"
    try:
        found = Decimal(sign + number)
    except InvalidOperation:
        raise FormError(f"The {what} is not a number.") from None
    if found != round(found, 2):
        raise FormError(f"The {what} has more than two decimals.")
    if abs(found) > MAX_AMOUNT:
        raise FormError(f"The {what} is too large.")
    if (found < 0 and not negative) or (found == 0 and not zero):
        raise FormError(f"The {what} has to be more than zero.")
    return float(found)


def day(value) -> str:
    try:
        found = datetime.strptime(value, "%Y-%m-%d").strftime("%Y-%m-%d") if re.fullmatch(r"\d{4}-\d\d-\d\d", value or "") else None
    except (TypeError, ValueError):
        found = None
    if not found:
        raise FormError("Choose the date.")
    if found < OLDEST:
        raise FormError("Check the year of the date.")
    if found > f"{date.today() + timedelta(days=1):%Y-%m-%d}":      # the phone may be some hours ahead of the server
        raise FormError("The date is in the future. Add it when it happens, so that your balance is always the real one.")
    return found


def text(value, longest=TEXT_MAX) -> str:
    """One line. The mark that separates a text from its note cannot be inside."""
    if value is not None and not isinstance(value, str):
        raise FormError("The text is not valid.")
    clean = " ".join("".join(c if c.isprintable() else " " for c in value or "").replace(NOTE_SEP.strip(), "-").split())
    if len(clean) > longest:
        raise FormError(f"The text is too long: {longest} letters at most.")
    return clean


def note(value) -> str:
    return split_note(with_note("x", text(value, NOTE_MAX)))[1]


def name(value) -> str:
    clean = text(value, NAME_MAX)
    if not clean:
        raise FormError("Write a name.")
    if clean.casefold() == "all":
        raise FormError("'All' already means all of them. Choose another name.")
    return clean


def look(body: dict) -> dict:
    """The colour and the icon of a form, if it says them."""
    out = {k: body[k] for k in ("color", "icon") if body.get(k)}
    if out.get("color", COLORS[0]) not in COLORS or out.get("icon", ICONS[0]) not in ICONS:
        raise FormError("Choose the colour and the icon from the ones there are.")
    return out


def ids(value, what: str) -> list:
    if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
        raise FormError(f"Say which {what}.")
    return value


def iban(value) -> str:
    clean = re.sub(r"[\s-]", "", value).upper()
    if not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{11,30}", clean):
        raise FormError(f"'{value.strip()}' is not an IBAN: it starts with two letters and two digits, like ES00.")
    return clean


def card(value) -> str:
    clean = re.sub(r"[\s*•·]", "", value)
    if not re.fullmatch(r"[0-9]{4}", clean):
        raise FormError(f"'{value.strip()[:20]}' is not the end of a card: write only its last four digits.")
    return clean


def several(value, check) -> list:
    """A list, or a text with commas between them."""
    if isinstance(value, str):
        value = re.split(r"[,;\n]", value)
    if value is not None and not (isinstance(value, list) and all(isinstance(v, str) for v in value)):
        raise FormError("The list is not valid.")
    found = list(dict.fromkeys(check(v) for v in value or [] if v.strip()))
    if len(found) > 20:
        raise FormError("There are too many. Write 20 at most.")
    return found


def names(value) -> list:
    """How the banks write a name: a list, or a text with one in each line. A comma can be part of the name."""
    if isinstance(value, str):
        value = value.split("\n")
    if value is not None and not (isinstance(value, list) and all(isinstance(v, str) for v in value)):
        raise FormError("The list is not valid.")
    found = list(dict.fromkeys(text(v, NAME_MAX) for v in value or [] if v.strip()))
    if not all(norm(n) for n in found):
        raise FormError("Write each name with letters.")
    if len(found) > 20:
        raise FormError("There are too many. Write 20 at most.")
    return found


def request(body: dict, what: str, asked: dict, needed=False):
    """The Request of this form, or None if it does not say which one it is (only if that is not `needed`)."""
    rid = body.get("request_id")
    if rid is None and not needed:
        return None
    if not isinstance(rid, str) or not re.fullmatch(r"[A-Za-z0-9-]{8,64}", rid):
        raise FormError("This request has no valid request_id, so it could be saved twice. Reload the page and try again.")
    return Request(rid, hashlib.sha256(json.dumps([what, asked], sort_keys=True).encode()).hexdigest())

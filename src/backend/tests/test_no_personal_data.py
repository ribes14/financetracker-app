"""Nothing personal travels with the repository. Real data is recognised by its shape, never by a list of what to look for:
that list would be the leak. Names have no shape, so they cannot be found: what is checked is that the default rules have none.

If this fails with invented data, change the data: `Jane Doe`, `*1111`, an IBAN that starts by ES00, `somebody@example.com`."""
import hashlib
import json
import os
import re
import struct
import subprocess

import pytest

from ft.rules import DEFAULT_RULES

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
IBAN_LENGTH = dict(AD=24, AT=20, BE=16, BG=22, CH=21, CY=28, CZ=24, DE=22, DK=18, EE=20, ES=24, FI=18, FR=27, GB=22, GI=23, GR=27, HR=21, HU=28,
                   IE=22, IS=26, IT=27, LI=21, LT=20, LU=20, LV=21, MC=27, MT=31, NL=18, NO=15, PL=28, PT=25, RO=24, SE=24, SI=19, SK=24, SM=27)
CARD = re.compile(r"(?<![\w.])[2-6]\d{3}([ -]?)\d{4}\1\d{4}\1\d{4}(?![\w.])")
MASKED = re.compile(r"(?:\*\*|(?<![\w)\].])\*|(?<=[A-Z])\*)(\d{4})(?!\d)")
TOPUPS = re.compile(r"card_topups[\"']?\s*[:=]\s*\{([^}]*)")
HEX_ID = re.compile(r"(?<![0-9a-f-])[0-9a-f]{8}(-?)[0-9a-f]{4}\1[0-9a-f]{4}\1[0-9a-f]{4}\1[0-9a-f]{12}(?![0-9a-f-])", re.I)
TOKEN = re.compile(r"\b(?:ntn_|secret_|sk-|sk_live_|gh[pousr]_|github_pat_|glpat-|xox[abprs]-|tskey-|AKIA|AIza)[A-Za-z0-9_-]{16,}"
                   r"|\beyJ[\w-]{10,}\.eyJ[\w-]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY-----")
EMAIL = re.compile(r"[\w.+-]+@((?:[\w-]+\.)+[a-z]{2,})\b", re.I)
NOBODY = re.compile(r"(?:.*\.)?(?:example(?:\.\w+)?|invalid|test|users\.noreply\.github\.com)|github\.com", re.I)      # git@github.com
DNI = re.compile(r"\b([XYZ]?)(\d{7,8})-?([A-Z])\b")
PHONE = re.compile(r"(?:\+|\b00)34[ -]?[679]\d{2}(?:[ -]?\d{2,3}){2,3}\b")
PLACE = re.compile(r"\b[\w-]+\.[\w-]+\.ts\.net\b|\b[A-Z]:\\+Users\\+\w+", re.I)


def _invented(digits):
    return len(set(digits)) == 1


def _ibans(text):
    for m in re.finditer(r"(?<![A-Za-z0-9])([A-Z]{2})\d{2}", text):
        size = IBAN_LENGTH.get(m[1])
        found = size and re.match(r"(?:[ -]?[A-Z0-9]){%d}(?![A-Za-z0-9])" % size, text[m.start():m.start() + 2 * size])
        if found:
            iban = re.sub(r"[ -]", "", found[0])
            if int("".join(str(int(ch, 36)) for ch in iban[4:] + iban[:4])) % 97 == 1:
                yield m.start()


def _is_card(number):
    digits = [int(d) for d in reversed(re.sub(r"\D", "", number))]
    return not _invented(digits) and (sum(digits[::2]) + sum(sum(divmod(2 * d, 10)) for d in digits[1::2])) % 10 == 0


def _is_dni(m):
    number = ({"": "", "X": "0", "Y": "1", "Z": "2"}[m[1]]) + m[2]
    return len(number) == 8 and not _invented(m[2]) and "TRWAGMYFPDXBNJZSQVHLCKE"[int(number) % 23] == m[3]


def look(text):
    """[(line, what)] of what looks like real data. Never the data: the logs of the CI are read by others."""
    found = [(at, "a valid IBAN") for at in _ibans(text)]
    found += [(m.start(), "a valid card number") for m in CARD.finditer(text) if _is_card(m[0])]
    found += [(m.start(), "the last digits of a card") for m in MASKED.finditer(text) if not _invented(m[1])]
    found += [(m.start(), "the last digits of a card") for m in TOPUPS.finditer(text)
              if any(not _invented(d) for d in re.findall(r"[\"'](\d{4})[\"']\s*:", m[1]))]
    found += [(m.start(), "an identifier, as the ones of Notion") for m in HEX_ID.finditer(text) if len(set(m[0]) - {"-"}) > 4]
    found += [(m.start(), "a token or key") for m in TOKEN.finditer(text)]
    found += [(m.start(), "an email address") for m in EMAIL.finditer(text) if not NOBODY.fullmatch(m[1])]
    found += [(m.start(), "a valid DNI or NIE") for m in DNI.finditer(text) if _is_dni(m)]
    found += [(m.start(), "a phone number") for m in PHONE.finditer(text)]
    found += [(m.start(), "the name of a computer or of its user") for m in PLACE.finditer(text)]
    return sorted((text.count("\n", 0, at) + 1, what) for at, what in found)


def png_texts(raw):
    """Kinds of the chunks of a PNG where programs write who made it, where and when."""
    at, kinds = 8, []
    while at + 8 <= len(raw):
        size, kind = struct.unpack(">I4s", raw[at:at + 8])
        kinds.append(kind.decode("latin-1"))
        at += size + 12
    return [k for k in kinds if k in ("tEXt", "zTXt", "iTXt", "eXIf", "tIME")]


def webp_texts(raw):
    """The same of a WebP."""
    at, kinds = 12, []
    while at + 8 <= len(raw):
        kind, size = struct.unpack("<4sI", raw[at:at + 8])
        kinds.append(kind.decode("latin-1").strip())
        at += 8 + size + size % 2
    return [k for k in kinds if k not in ("VP8", "VP8L", "VP8X", "ALPH", "ICCP")]


# The typeface, as Google Fonts gives it
FONTS = {"38e3b8fd8045048eb311d90170a4429ed2c8f405852dc3d91b5af8452758703f", "153fc85b70298beeb1d61a5f723331649e7f23bb77302a66e61cb3e2fbdb5e79"}


def check(name, raw):
    if raw.startswith(b"wOF2") and hashlib.sha256(raw).hexdigest() in FONTS:
        return []
    if raw.startswith(b"RIFF") and raw[8:12] == b"WEBP":
        return [f"{name}: metadata in the image ({k})" for k in webp_texts(raw)]
    if raw.startswith(b"\x89PNG"):
        return [f"{name}: metadata in the image ({k})" for k in png_texts(raw)]
    if raw.startswith(b"\xff\xd8") and (b"Exif\0" in raw or b"http://ns.adobe.com/xap" in raw):
        return [f"{name}: metadata in the image"]
    if b"\0" in raw:
        return [f"{name}: a binary file that cannot be checked"]
    return [f"{name}:{line}: {what}" for line, what in look(raw.decode("utf-8", "replace"))]


def files():
    """What is in git or about to be. What .gitignore leaves out is not even opened."""
    out = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=ROOT, capture_output=True, check=True).stdout
    return sorted({n for n in out.decode().split("\0") if n and os.path.isfile(os.path.join(ROOT, n))})


def test_the_repository_has_nothing_that_looks_like_real_data():
    names, problems = files(), []
    assert "README.md" in names and "src/backend/rules.default.json" in names
    for name in names:
        with open(os.path.join(ROOT, name), "rb") as f:
            problems += check(name, f.read())
        problems += [f"{name}: {what} in the name of the file" for _, what in look(name)]
        if re.search(r"(?i)Zone\.Identifier$|\.(?:csv|tsv|xlsx?|ofx|qif|db|sqlite3?|pdf|gz|zip)$|(?:^|/)\.env$", name):
            problems.append(f"{name}: this kind of file is not kept in git")
    assert not problems, "\n" + "\n".join(problems)


def test_the_default_rules_name_nobody_and_no_account():
    with open(DEFAULT_RULES, encoding="utf-8") as f:
        rules = json.load(f)
    rules.pop("_comment")
    assert rules == {"own_names": [], "own_ibans": {}, "people": {}, "match_window_days": 3,
                     "revolut": {"card_topups": {}, "pockets": [], "self_transfer_hints": {}, "fees_as_expense": True},
                     "imaginbank": {"links": [], "ambiguous": [], "income_labels": {"TRANSFER. EN DIV.": "Dividend"}}}


# ------------------------------------------------------------------ the check itself. The samples are made here, so that they are in no file
def _iban(country, rest):
    n = int("".join(str(int(ch, 36)) for ch in rest + country + "00"))
    return f"{country}{98 - n % 97:02d}{rest}"


SPANISH, GERMAN = _iban("ES", "1234" * 5), _iban("DE", "123456789" * 2)
SAMPLES = {
    "a valid IBAN": [SPANISH, " ".join(SPANISH[i:i + 4] for i in range(0, 24, 4)) + " EUR", f"({GERMAN})", _iban("GB", "ABCD" + "12345678901234")],
    "a valid card number": ["4111" + "1111" * 3, " ".join(["4111"] + ["1111"] * 3)],
    "the last digits of a card": ["Recarga de *" + "1234", "Revolut**" + "1234*", "TAXI*" + "1234", "card_topups\": {\"" + "1234\": \"Bank\"}"],
    "an identifier, as the ones of Notion": ["-".join(["01234567", "89ab", "cdef", "0123", "456789abcdef"]), "'" + "0123456789abcdef" * 2 + "'"],
    "a token or key": ["ntn_" + "a1B2" * 10, "ghp_" + "a1B2" * 9, "-----BEGIN " + "PRIVATE KEY-----"],
    "an email address": ["somebody" + "@mail.com"],
    "a valid DNI or NIE": ["12345678" + "Z", "X1234567" + "L"],
    "a phone number": ["+34 " + "612 345 678", "+34" + "612345678"],
    "the name of a computer or of its user": ["http://server.tail1234" + ".ts.net/", "C:\\Users" + "\\somebody"],
}


@pytest.mark.parametrize("what,text", [(k, t) for k, texts in SAMPLES.items() for t in texts])
def test_it_finds_each_shape(what, text):
    assert look(f"first line\nx = {text}\n") == [(2, what)]
    assert text not in str(check("f.txt", text.encode()))


@pytest.mark.parametrize("text", [
    "ES0000000000000000000000", "ES1100000000000000000001", "XX55SECRETIBAN", "Recarga de *1111", "Revolut**9999*", "60*1000", "2 ** 1024", "x*1024",
    "10 * 1024 * 1024", "20261225T101500000000Z_manual.tar.gz", "1766649600000", "00000000-0000-0000-0000-000000000000", "secret-token", "ntn_secret",
    "git@github.com:somebody/x.git", "123+somebody@users.noreply.github.com", "a@example.com", "b@x.invalid", "actions/checkout@v7", "00000000T",
    "0123456789abcdef0123456789abcdef01234567", "4111111111111112", "999999999", "IE00B0000000"])
def test_invented_data_is_left_alone(text):
    assert look(text) == []


def test_metadata_and_binary_files():
    chunk = lambda kind, data=b"": struct.pack(">I4s", len(data), kind) + data + b"\0" * 4
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", b"\0" * 13)
    assert check("a.png", png + chunk(b"IEND")) == []
    assert check("a.png", png + chunk(b"tEXt", b"Author\0x") + chunk(b"IEND")) == ["a.png: metadata in the image (tEXt)"]
    webp = lambda *chunks: b"RIFF\0\0\0\0WEBP" + b"".join(kind + struct.pack("<I", 2) + b"ab" for kind in chunks)
    assert check("a.webp", webp(b"VP8 ")) == [] and check("a.webp", webp(b"VP8X", b"VP8 ", b"EXIF")) == ["a.webp: metadata in the image (EXIF)"]
    assert check("a.woff2", b"wOF2\0") == ["a.woff2: a binary file that cannot be checked"]
    assert check("a.jpg", b"\xff\xd8\xff\xe1\0\0Exif\0\0") and check("a.bin", b"a\0b")

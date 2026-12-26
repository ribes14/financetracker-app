"""Reading a CSV that nobody has described: bytes, columns, dates and amounts. Synthetic data only."""
from decimal import Decimal

import pytest

from ft.table import (MAX_ROWS, NotReadable, currency_of, date_order, decimal_mark, decode, find_delimiter, parse_amount, parse_date, read_rows,
                      refuse_other_files)


@pytest.mark.parametrize("cell,order,day", [
    ("01/02/2026", "dmy", "2026-02-01"), ("01/02/2026", "mdy", "2026-01-02"), ("1-2-26", "dmy", "2026-02-01"), ("26-02-01", "ymd", "2026-02-01"),
    ("2026-02-01", "dmy", "2026-02-01"), ("2026/2/1", "ymd", "2026-02-01"), ("20260201", "mdy", "2026-02-01"), ("01022026", "dmy", "2026-02-01"),
    ("01.02.2026", "dmy", "2026-02-01"), ("1 feb 2026", "mdy", "2026-02-01"), ("01-ene-2026", "dmy", "2026-01-01"), ("1 de marzo de 2026", "dmy", "2026-03-01"),
    ("5. März 2026", "dmy", "2026-03-05"), ("12 août 2026", "dmy", "2026-08-12"), ("Feb 1, 2026", "dmy", "2026-02-01")])
def test_dates(cell, order, day):
    assert parse_date(cell, order) == day + "T00:00:00"


@pytest.mark.parametrize("cell,time", [("01/02/2026 9:05", "09:05:00"), ("2026-02-01T09:05:07.123Z", "09:05:07"), ("01/02/2026 9:05 PM", "21:05:00"),
                                       ("2026-02-01 09:05:07 +01:00", "09:05:07")])
def test_the_time_is_kept(cell, time):
    assert parse_date(cell, "dmy") == "2026-02-01T" + time


@pytest.mark.parametrize("cell,order", [("", "dmy"), ("31/02/2026", "dmy"), ("13/14/2026", "mdy"), ("01/02/2026", "ymd"), ("Total", "dmy"), ("01/02/1026", "dmy"),
                                        ("1/2", "dmy"), ("12 foo 2026", "dmy"), ("1" * 5000, "dmy"), ("1234,56", "dmy")])
def test_what_is_not_a_date_is_an_error_and_never_today(cell, order):
    with pytest.raises(ValueError):
        parse_date(cell, order)


@pytest.mark.parametrize("cells,order", [
    (["01/02/2026", "13/02/2026"], "dmy"), (["01/02/2026", "02/13/2026"], "mdy"), (["2026-02-01"], "ymd"), (["01.02.2026"], "dmy"), (["1 feb 2026"], "ymd"),
    (["01/02/2026", "05/05/2026"], None), (["05/05/2026"], None), (["20260102"], "ymd"), ([], "ymd")])
def test_the_order_of_a_date_is_never_guessed(cells, order):
    assert date_order(cells) == order


@pytest.mark.parametrize("cell,mark,value", [
    ("1.234,56", ",", "1234.56"), ("1,234.56", ".", "1234.56"), ("-12,00EUR", ",", "-12"), ("€ -5", ".", "-5"), ("12,34-", ",", "-12.34"), ("(12.34)", ".", "-12.34"),
    ("+7", ",", "7"), ("1 234 567,8", ",", "1234567.8"), ("1'234.50", ".", "1234.5"), ("1’234.50", ".", "1234.5"), ("−3,10 €", ",", "-3.1"), (",50", ",", "0.5"),
    ("5220.000000", ".", "5220"), ("1.234", ",", "1234"), ("-0,00", ",", "0"), ("12,5 euros", ",", "12.5")])
def test_amounts(cell, mark, value):
    assert parse_amount(cell, mark) == Decimal(value)


@pytest.mark.parametrize("cell,mark", [("1.234", "."), ("1.23", ","), ("1,234.56", ","), ("12.34.56", ","), ("abc", ","), ("", ","), ("-", ","), ("12 CR", ","), ("--5", ","),
                                       ("1e5", "."), ("=1+1", "."), ("9" * 12, ","), ("0,001", ","), ("1.2345,00", ","), ("9" * 100000, ",")])
def test_an_amount_that_does_not_fit_is_refused_and_not_turned_into_another(cell, mark):
    with pytest.raises(ValueError):
        parse_amount(cell, mark)


@pytest.mark.parametrize("cells,found", [
    (["1.234,56"], (",", False)), (["1.234", "5,10"], (",", False)), (["1.234"], (None, True)), (["1,234", "10"], (None, True)), (["12"], (None, False)),
    (["1.234.567"], (",", False)), (["0.123"], (".", False)), (["1234.567"], (".", False)), (["x", "3.5"], (".", False))])
def test_the_mark_of_the_cents(cells, found):
    assert decimal_mark(cells) == found


def test_currencies():
    assert [currency_of(t) for t in ("-3 USD", "3€", "Importe EUR", "euros", "IMP", "", "12,00EUR", "£4")] == ["USD", "EUR", "EUR", "EUR", "", "", "EUR", "GBP"]


# ------------------------------------------------------------------ the file
@pytest.mark.parametrize("encoding,said", [("utf-8", "utf-8"), ("utf-8-sig", "utf-8"), ("cp1252", "cp1252"), ("utf-16", "utf-16"), ("utf-16-le", "utf-16"), ("utf-16-be", "utf-16")])
def test_encodings_are_recognised(encoding, said):
    text = "Fecha;Descripción;Importe\n01/02/2026;Café;-1,00 \n"
    assert decode(text.encode(encoding)) == (text, said)


def test_the_encoding_can_be_said():
    assert decode("Peña".encode("cp850"), "cp850")[0] == "Peña" and "�" in decode("Peña".encode("cp1252"), "utf-8")[0]
    with pytest.raises(NotReadable):
        decode(b"x", "rot13")


@pytest.mark.parametrize("d", [";", ",", "\t", "|"])
def test_delimiters(d):
    rows = [["Date", "Text", "Amount"], ["2026-01-02", "Shop; bar, and | more", "-1,234.50"], ["2026-01-03", "Cafe", "2,00"]]
    text = "My bank\n" + "\n".join(d.join(f'"{c}"' for c in r) for r in rows)
    assert find_delimiter(text) == d and [cells for _, cells in read_rows(text, d)][1:] == rows


def test_commas_of_the_cents_are_not_columns():
    assert find_delimiter("Fecha;Texto;Importe\n01/02/2026;a, b;-1,20\n02/02/2026;c;-3,40\n") == ";"
    assert find_delimiter("sep=|\na;b|c;d\n") == "|"


def test_rows_keep_their_line_and_quotes_can_be_broken():
    assert read_rows('a;b\n\n;;\n"x\ny";c\n="007";d\n', ";") == [(1, ["a", "b"]), (5, ["x y", "c"]), (6, ["007", "d"])]
    text = 'Date;Text;Amount\n01/02/2026;"Bar;-1\n' + "02/02/2026;Shop;-2\n" * 30
    assert len(read_rows(text, ";")) == 32


@pytest.mark.parametrize("raw,word", [
    (b"PK\x03\x04" + b"\0" * 20 + b"[Content_Types].xml", "spreadsheet"), (b"PK\x03\x04" + b"\0" * 30 + b"a.csv", "compressed"), (b"\xd0\xcf\x11\xe0" + b"\0" * 9, "old Excel"),
    (b"%PDF-1.7\n", "PDF"), (b"\n<html><table>", "web page"), (b"OFXHEADER:100", "accounting"), (b"<?xml version='1.0'?><Document/>", "accounting"),
    (b"\x89PNG\r\n", "not a CSV")])
def test_other_files_say_what_to_do(raw, word):
    with pytest.raises(NotReadable, match=word):
        refuse_other_files(raw)


def test_hostile_files_end_with_a_message():
    for text in ("a;b\n" * (MAX_ROWS + 5), "x;" * 500, '"' + "a" * 300_000 + '";b'):
        with pytest.raises(NotReadable):
            read_rows(text, ";")
    with pytest.raises(NotReadable):
        decode(bytes(range(256)) * 20)

"""What the app understands of the CSV of a bank that it does not know. The files look like the ones that Spanish and European banks give,
with invented data."""
import copy

import pytest

from ft import layouts
from ft.layouts import Formats, look
from ft.table import NotReadable


def file(head, *rows, d=";"):
    return "\n".join([*([head] if head else []), *(r.replace("|", d) for r in rows)]) + "\n"


# {name: (text, columns, {how}, [(day, text, amount, balance)])}
BANKS = {
    # lines above, two dates, thousands, newest first, a total at the end
    "spanish": ("Movimientos de la cuenta;;;;\nTitular;Jane Doe;;;\n\nF. Operación;F. Valor;Concepto;Importe;Saldo\n15/03/2026;16/03/2026;SUPERMERCADO;-1.012,34;100,00\n"
                "14/03/2026;14/03/2026;NÓMINA;1.000,00;1.112,34\n;;Total;-12,34;\n",
                {"date": 0, "text": 2, "amount": 3, "balance": 4}, {"dates": "dmy", "decimal": ","}, [("2026-03-15", "SUPERMERCADO", -1012.34, 100.0), ("2026-03-14", "NÓMINA", 1000.0, 1112.34)]),
    # money out and in, apart
    "sides": ("Fecha,Descripción,Cargo,Abono,Saldo\n13/02/2026,Shop,\"10,00\",,\"90,00\"\n14/02/2026,Pay,,\"100,00\",\"190,00\"\n",
              {"date": 0, "text": 1, "out": 2, "in": 3, "balance": 4}, {"dates": "dmy", "decimal": ","}, [("2026-02-13", "Shop", -10.0, 90.0), ("2026-02-14", "Pay", 100.0, 190.0)]),
    "sides with sign": ("Date;Description;Debit;Credit\n2026-02-13;Shop;-10.00;0.00\n2026-02-14;Pay;0.00;100.00\n",
                        {"date": 0, "text": 1, "out": 2, "in": 3}, {"decimal": ".", "out_negative": True}, [("2026-02-13", "Shop", -10.0, None), ("2026-02-14", "Pay", 100.0, None)]),
    # a word says the direction
    "dutch": ('"Datum","Naam / Omschrijving","Rekening","Af Bij","Bedrag (EUR)","Mededelingen"\n"20260113","Winkel","x","Af","3,50","pas"\n"20260114","Loon","x","Bij","1500,00","jan"\n',
              {"date": 0, "text": 1, "direction": 3, "amount": 4}, {"decimal": ","}, [("2026-01-13", "Winkel", -3.5, None), ("2026-01-14", "Loon", 1500.0, None)]),
    "german": ("Umsatzanzeige;Girokonto\nBuchungstag;Wertstellung;Auftraggeber / Begünstigter;Verwendungszweck;Betrag (€);Saldo\n03.02.26;03.02.26;Markt;Einkauf;-7,10;92,90\n"
               "05.02.26;05.02.26;Firma;Gehalt;2.000,00;2.092,90\n",
               {"date": 0, "text": 3, "amount": 4, "balance": 5}, {"dates": "dmy", "decimal": ","}, [("2026-02-03", "Einkauf", -7.1, 92.9), ("2026-02-05", "Gehalt", 2000.0, 2092.9)]),
    "french": ("Date;Libellé;Débit;Crédit\n25/01/2026;CB BOULANGERIE;4,20;\n26/01/2026;VIR SALAIRE;;1 800,00\n",
               {"date": 0, "text": 1, "out": 2, "in": 3}, {"dates": "dmy", "decimal": ","}, [("2026-01-25", "CB BOULANGERIE", -4.2, None), ("2026-01-26", "VIR SALAIRE", 1800.0, None)]),
    "italian": ("Data Contabile;Data Valuta;Importo;Divisa;Causale\n30/01/2026;30/01/2026;-4,20;EUR;PAGAMENTO\n",
                {"date": 0, "text": 4, "amount": 2, "currency": 3}, {"dates": "dmy", "decimal": ","}, [("2026-01-30", "PAGAMENTO", -4.2, None)]),
    "online": ("Transaction ID,Date,Merchant,Amount,Fee,Currency,Balance\nA1,2026-01-02T10:11:12Z,Shop,-10.00,0.00,EUR,90.00\nA2,2026-01-03T10:11:12Z,Cafe,-2.00,0.50,EUR,87.50\n",
               {"ref": 0, "date": 1, "text": 2, "amount": 3, "fee": 4, "currency": 5, "balance": 6}, {"decimal": ".", "fee_extra": True},
               [("2026-01-02", "Shop", -10.0, 90.0), ("2026-01-03", "Cafe", -2.0, 87.5)]),
    # without names: the balance is known because it fits
    "no names": ("2026-01-02\tShop\t96.50\t-3.50\n2026-01-03\tCafe\t95.00\t-1.50\n",
                 {"date": 0, "text": 1, "balance": 2, "amount": 3}, {"decimal": "."}, [("2026-01-02", "Shop", -3.5, 96.5), ("2026-01-03", "Cafe", -1.5, 95.0)]),
    # the card shows spending without sign, and only the balance tells it
    "upside down": ("Date;Concept;Amount;Balance\n2026-01-02;Shop;3,50;96,50\n2026-01-03;Cafe;1,50;95,00\n",
                    {"date": 0, "text": 1, "amount": 2, "balance": 3}, {"invert": True}, [("2026-01-02", "Shop", -3.5, 96.5), ("2026-01-03", "Cafe", -1.5, 95.0)]),
}


@pytest.mark.parametrize("name", BANKS)
@pytest.mark.parametrize("encoding", ["utf-8", "cp1252", "utf-16"])
def test_a_usual_file_needs_no_answer(name, encoding):
    text, columns, how, rows = BANKS[name]
    p = look(text.encode(encoding))
    assert (p["doubts"], p["problem"]) == ([], "")
    assert {k: v for k, v in p["spec"]["columns"].items() if v is not None} == columns
    assert {k: p["spec"][k] for k in how} == how
    assert [(r["date"], r["text"], r["amount"], r["balance"]) for r in p["rows"]] == rows
    assert all(r["fits"] for r in p["rows"]) and all(c["ok"] is not False for c in p["checks"])


def doubts(text, **asked):
    return [d["key"] for d in look(text.encode(), asked)["doubts"]]


def test_what_could_be_two_things_is_asked():
    dates = file("Fecha;Concepto;Importe", "01/02/2026;a;-1,00", "03/02/2026;b;2,00")
    d = look(dates.encode())["doubts"]
    assert [x["key"] for x in d] == ["dates"] and [o["label"] for o in d[0]["options"]] == ["1 February 2026", "2 January 2026"]
    assert doubts(dates, dates="mdy") == [] and look(dates.encode(), {"dates": "mdy"})["rows"][0]["date"] == "2026-01-02"
    assert doubts(file("Fecha;Valor;Concepto;Importe", "01/02/2026;13/02/2026;a;-1,00")) == []             # the other date settles it

    thousands = file("Fecha;Concepto;Importe", "13/02/2026;a;-1.234", "14/02/2026;b;20")
    assert doubts(thousands) == ["decimal"] and look(thousands.encode(), {"decimal": ","})["rows"][0]["amount"] == -1234
    said = look(thousands.encode(), {"decimal": "."})
    assert said["count"] == 1 and "two decimals" in said["left"][0]["reason"]

    card = file("Date;Merchant;Amount", "2026-02-13;Shop;12,30", "2026-02-14;Cafe;2,00")
    assert doubts(card) == ["invert"] and look(card.encode(), {"invert": True})["rows"][0]["amount"] == -12.3

    fee = file("Date;Text;Amount;Fee", "2026-02-13;Shop;-12,30;0,50")
    assert doubts(fee) == ["fee_extra"] and look(fee.encode(), {"fee_extra": False})["rows"][0]["fee"] == 0
    included = file("Date;Text;Amount;Fee;Balance", "2026-02-13;Shop;-12,30;0,50;50,00", "2026-02-14;Shop;-10,00;0,50;40,00")
    assert doubts(included) == [] and look(included.encode())["spec"]["fee_extra"] is False

    assert doubts("2026-02-13;Shop;3,00;\n2026-02-14;Pay;;5,00\n") == ["invert"]           # two sides without names: which is which?


def test_a_balance_that_does_not_fit_is_said():
    text = file("Fecha;Concepto;Importe;Saldo", "13/02/2026;a;-1,00;99,00", "14/02/2026;b;-2,00;97,00", "15/02/2026;c;-5,00;90,00", "16/02/2026;d;-1,00;89,00")
    p = look(text.encode())
    assert [r["fits"] for r in p["rows"]] == [True, True, False, True] and p["checks"][0] == {
        "ok": False, "text": "The balance does not fit in 1 of 3 rows. Some movements may be missing in the file, or be in another order."}
    p = look(text.encode(), {"invert": True})
    assert "Swap money in and out" in p["checks"][0]["text"]
    p = look(text.encode(), {"columns": {"date": 0, "text": 1, "amount": 3, "balance": 2}})
    assert p["checks"][0]["ok"] is False


def test_rows_that_are_not_understood_are_shown_with_their_reason():
    p = look(file("Fecha;Concepto;Importe;Divisa", "13/02/2026;a;-1,00;EUR", "32/02/2026;b;-1,00;EUR", "14/02/2026;c;x;EUR", "15/02/2026;d;-1,00;USD", "Total;;-3,00;",
                  "Fecha;Concepto;Importe;Divisa", "16/02/2026;saldo final;5,00;EUR", "Descargado el 01/01/2026;;;").encode())
    assert p["count"] == 1 and p["left_count"] == 7 and p["totals"] == 2
    reasons = {r["line"]: r["reason"] for r in p["left"]}
    assert "not a date" in reasons[3] and "not an amount" in reasons[4] and "USD" in reasons[5] and "total" in reasons[6] and "names" in reasons[7] and "total" in reasons[8]
    assert "not a date" in reasons[9]


def test_a_wrong_cell_does_not_change_the_column():
    p = look(file("F. Operación;F. Valor;Concepto;Importe", "13/02/2026;14/02/2026;a;-1,00", "99/02/2026;14/02/2026;b;-1,00", "15/02/2026;16/02/2026;c;x").encode())
    assert p["spec"]["columns"]["date"] == 0 and [r["line"] for r in p["left"]] == [3, 4]


def test_a_total_that_is_a_shop_can_be_kept():
    text = file("Fecha;Concepto;Importe", "13/02/2026;TOTAL;-40,00", "14/02/2026;x;1,00")
    assert look(text.encode())["count"] == 1 and look(text.encode(), {"totals": False})["count"] == 2


def test_everything_can_be_corrected():
    text = "Uno;Dos;Tres;Cuatro\n01/02/2026;13/02/2026;Café;-1,00\n".encode("cp850")
    assert look(text, {"encoding": "cp850"})["rows"][0]["text"] == "Café" and look(text)["rows"][0]["text"] != "Café"
    p = look(text, {"header_line": 0})
    assert p["columns"][0]["name"] == "Column 1" and p["header_line"] == 0 and p["left_count"] == 1
    assert look(text, {"columns": {"date": 1, "amount": 3, "text": 2, "text2": 0}, "encoding": "cp850"})["rows"][0]["text"] == "Café · 01/02/2026"
    assert "column" in look(text, {"columns": {"date": 1}})["problem"]
    assert "two things" in look(text, {"columns": {"date": 1, "amount": 3, "balance": 3}})["problem"]
    assert look(text, {"delimiter": ","})["problem"]                        # a wrong turn: the page still has what it needs to go back


@pytest.mark.parametrize("asked", [[], "x", {"delimiter": "xx"}, {"delimiter": ["a"]}, {"dates": "ddd"}, {"invert": 1}, {"columns": {"date": -1}}, {"columns": {"date": True}},
                                   {"columns": {"boss": 1}}, {"columns": [1]}, {"header_line": "1"}, {"encoding": "zip"}])
def test_a_form_that_makes_no_sense_is_refused(asked):
    with pytest.raises(ValueError):
        look(BANKS["spanish"][0].encode(), asked or [1])


@pytest.mark.parametrize("raw", [b"", b"  \n\n", b"hello\nworld\n", b"%PDF-1.4", b"a" * (layouts.MAX_BYTES + 1)])
def test_a_file_without_a_table_has_a_message(raw):
    try:
        assert look(raw)["problem"]
    except NotReadable as ex:
        assert str(ex)


# ------------------------------------------------------------------ recognising the saved ones
def saved(*texts, **asked):
    out = []
    for n, text in enumerate(texts):
        p = look(text.encode(), asked)
        out.append({"key": f"own_{n}", "name": f"Bank {n}", "removed": False, "layouts": [{"id": f"l{n}", "spec": p["spec"]}]})
    return Formats(out)


def test_each_file_is_recognised_as_its_own_and_no_other():
    texts = [b[0] for b in BANKS.values()]
    f = saved(*texts)
    assert [f.find(t.encode("utf-16")).format for t in texts] == [f"own_{n}" for n in range(len(texts))]
    for n, t in enumerate(texts):
        without = Formats([s for s in f.saved if s["key"] != f"own_{n}"])
        assert without.find(t.encode()) is None, n


def test_the_structure_decides_and_not_the_lines_above_nor_the_accents():
    f = saved(BANKS["spanish"][0])
    head, row = "F. OPERACION;F. VALOR;CONCEPTO;IMPORTE;SALDO\n", "01/04/2026;01/04/2026;x;-1,00;9,00\n"
    assert f.find((head + row).encode()) and f.find(("a\nb;c\n" * 9 + head + row).encode()).header_line == 19
    assert f.find(head.encode())                                                        # a month without movements
    for changed in ("F. Operación;Concepto;Importe;Saldo\n01/04/2026;x;-1,00;9,00\n", head.replace("SALDO", "SALDO;OFICINA") + row, (head + row).replace(";", "\t")):
        assert f.find(changed.encode()) is None
        assert f.like(look(changed.encode())["spec"]["header"]) == "own_0"
    assert f.like(["Date", "Text", "Amount"]) is None and f.like(None) is None


def test_the_same_names_with_other_contents_ask_again():
    f = saved(file("Date;Text;Amount", "13/02/2026;a;-1,00"))
    assert f.find(file("Date;Text;Amount", "14/02/2026;b;-1,00", "x;c;-1,00").encode())
    assert f.find(file("Date;Text;Amount", "02/14/2026;b;-1,00", "02/15/2026;b;-1,00").encode()) is None       # now the month goes first
    assert f.find(file("Date;Text;Amount", "14/02/2026;b;-1.50", "14/02/2026;b;-2.50").encode()) is None        # and now a point for the cents


def test_without_names_it_has_to_look_the_same():
    f = saved("2026-01-02;Shop;-3,50;96,50\n2026-01-03;Cafe;-1,50;95,00\n")
    assert f.find(b"2026-02-02;Bar;-5,00;90,00\n")
    assert f.find(b"2026-02-02;Bar;-5,00;90,00\n2026-02-03;Bar;-5,00;85,00\n").format == "own_0"
    for other in ("2026-02-02;Bar;-5,00\n", "2026-02-02;-5,00;Bar;90,00\n", "2026-02-02;Bar;90,00;-5,00\n2026-02-03;Bar;85,00;-5,00\n", "Date;Text;Amount;Balance\n2026-02-02;Bar;-5,00;90,00\n"):
        assert f.find(other.encode()) is None, other


def test_a_removed_one_reads_nothing():
    f = saved(BANKS["spanish"][0])
    gone = copy.deepcopy(f.saved)
    gone[0]["removed"] = True
    assert Formats(gone).find(BANKS["spanish"][0].encode()) is None and Formats(gone).readers == {}


def test_a_statement_has_everything_that_the_others_have():
    f = saved("Cuenta: ES00 0000 0000 0000 0000 0000;;;\nFecha;Concepto;Importe;Saldo;Comisión\n15/03/2026;b;-2,00;95,00;1,00\n14/03/2026;a;-1,00;98,00;0,00\n16/03/2026;c;1,00 USD;0,00;\nx;;;\n")
    raw = "Cuenta: ES00 0000 0000 0000 0000 0000;;;\nFecha;Concepto;Importe;Saldo;Comisión\n15/03/2026;b;-2,00;95,00;1,00\n14/03/2026;a;-1,00;98,00;0,00\n16/03/2026;c;1,00 USD;0,00;\nx;;;\n".encode()
    st = f.find(raw).reader.parse("", "x.csv")
    assert st.iban == "ES" + "0" * 22 and st.foreign == {"USD": 1} and [i.row for i in st.ignored] == [5, 6] and not st.notes
    assert [(leg.date[:10], leg.amount, leg.fee, leg.balance_after, leg.row, leg.newest_first) for leg in st.legs] == [
        ("2026-03-15", -2.0, 1.0, 95.0, 3, True), ("2026-03-14", -1.0, 0.0, 98.0, 4, True)]
    assert len({leg.raw for leg in st.legs}) == 2


def test_a_file_in_dollars_is_left_out_whole():
    for text in ("Date;Text;Amount USD\n2026-01-02;a;-1,00\n", "Currency;USD;\nDate;Text;Amount\n2026-01-02;a;-1,00\n"):
        assert look(text.encode())["left"][0]["reason"].startswith("it is in USD")


def test_a_reference_that_repeats_is_not_used():
    f = saved("Fecha;Concepto;Importe;Referencia\n13/03/2026;a;-1,00;r1\n14/03/2026;b;-2,00;r2\n")
    legs = f.find(b"Fecha;Concepto;Importe;Referencia\n13/03/2026;a;-1,00;r1\n14/03/2026;b;-2,00;r1\n15/03/2026;c;-2,00;r3\n").reader.parse("", "x").legs
    assert [leg.ref for leg in legs] == ["", "", "r3"]


def test_the_three_banks_of_the_app_go_first():
    from ft.planner import build_plan
    from tests.test_engine import IMAGIN, REVOLUT, TR
    plan = lambda text, formats: build_plan([("x.csv", text.encode())], {}, {"accounts": []}, accounts=__import__("ft.accounts", fromlist=["x"]).Accounts([]), formats=formats)
    for text, bank in ((IMAGIN, "imaginbank"), (REVOLUT, "revolut"), (TR, "trade_republic")):
        greedy = saved(text) if not look(text.encode())["problem"] else Formats([])
        assert plan(text, greedy)["files"][0]["format"] == bank
    # it starts like the ones of ImaginBank, and its columns are others
    alike = "Concepto;Fecha;Fecha valor;Importe;Saldo\na;13/02/2026;13/02/2026;-1,00;9,00\n"
    assert plan(alike, Formats([]))["unknown"][0]["file"] == "x.csv"
    assert plan(alike, saved(alike))["files"][0]["format"] == "own_0"

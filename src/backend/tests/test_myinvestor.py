"""Excel files, and the one of MyInvestor. Synthetic data only."""
import io
import zipfile
from xml.sax.saxutils import escape

import pytest

from ft.readers import find_reader
from ft.sheet import as_csv
from tests.test_easy_start import names
from tests.test_first_start import c, data, moves, post, totals  # noqa: F401 (fixture)
from tests.test_new_installation import new  # noqa: F401 (fixture)
from tests.test_sqlite import R_HEAD, revolut

MAIN = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
REL = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'


def excel(rows, styles="", prolog="", column=1):
    """A small .xlsx. Texts go in the shared list, as every program does; (number, style) is a number with a format."""
    texts, body = [], ""
    for n, row in enumerate(rows, start=3):
        cells = ""
        for i, value in enumerate(row):
            ref = f"{chr(65 + column + i)}{n}"
            if isinstance(value, tuple):
                cells += f'<c r="{ref}" s="{value[1]}"><v>{value[0]!r}</v></c>'
            elif isinstance(value, (int, float)):
                cells += f'<c r="{ref}"><v>{value!r}</v></c>'
            elif value:
                texts.append(value)
                cells += f'<c r="{ref}" t="s"><v>{len(texts) - 1}</v></c>'
            else:
                cells += f'<c r="{ref}"/>'
        body += f'<row r="{n}">{cells}</row>'
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("xl/workbook.xml", f'<workbook {MAIN} {REL}><sheets><sheet name="Any" sheetId="1" r:id="rId7"/></sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels", '<Relationships xmlns="x"><Relationship Id="rId7" Target="worksheets/sheet1.xml"/></Relationships>')
        z.writestr("xl/sharedStrings.xml", f'<sst {MAIN}>' + "".join(f"<si><r><t>{escape(t[:2])}</t></r><r><t>{escape(t[2:])}</t></r></si>" for t in texts) + "</sst>")
        z.writestr("xl/styles.xml", f'<styleSheet {MAIN}>{styles}</styleSheet>')
        z.writestr("xl/worksheets/sheet1.xml", f'{prolog}<worksheet {MAIN}><sheetData>{body}</sheetData></worksheet>')
    return out.getvalue()


def statement(*rows, balance=100.0):
    out = [["", "", "TITULAR:", "JANE DOE"], ["", "", "CUENTA:", "0000000000"], ["Movimientos"], ["Fecha Operación", "Fecha Valor", "Movimiento", "", "Importe", "Saldo"]]
    for day, text, amount in rows:
        balance = round(balance + amount, 2)
        out.append([f"{day}/2026", f"{day}/2026", text, "", amount, balance])
    return excel(out)


ROWS = [("02/01", "Enviada desde Revolut a Cuenta", 200.0), ("05/01", "EXAMPLE WORLD INDEX P ACC EUR @", -110.55), ("07/01", "PERIODO 06/12/2025 06/01/2026", 0.1),
        ("08/01", "EXAMPLE WORLD INDEX P ACC EUR @", 50.0), ("09/01", "Coffee", -1.5)]


def add(c, *files):  # noqa: F811
    r = c.post("/api/import/preview", data={"files": [(io.BytesIO(raw), name) for name, raw in files]}, content_type="multipart/form-data")
    assert r.status_code == 200 and not r.json["errors"] and not r.json.get("unknown"), r.json
    p = r.json
    assert p["summary"]["needs_input"] == 0 and not p["unassigned"]
    post(c, "import/commit", batch_id=p["batch_id"], balances={o["account"]: o["balance"] for o in p.get("openings", [])})
    return p


def test_the_statement_alone(c):  # noqa: F811
    file = ("moves.xlsx", statement(*ROWS))
    add(c, file)
    assert names(c) == {"MyInvestor": ("checking", 238.05), "MyInvestor - Wallet": ("investment", 60.55)}
    assert totals(c) == (1.5, 0.1)
    assert moves(c) == [("", "MyInvestor", 200.0), ("MyInvestor", "MyInvestor - Wallet", 110.55), ("MyInvestor - Wallet", "MyInvestor", 50.0)]
    r = c.post("/api/import/preview", data={"files": [(io.BytesIO(file[1]), file[0])]}, content_type="multipart/form-data").json
    assert r["summary"]["new"] == 0


REV = (R_HEAD + revolut("01-01", "Payment from ACME SL", "900", "900", kind="Topup") + revolut("01-02", "To JANE DOE", "-200", "700", kind="Transfer")).encode()


@pytest.mark.parametrize("order", ["together", "revolut first", "revolut last"])
def test_what_comes_from_another_bank_of_yours(c, order):  # noqa: F811
    post(c, "rules/you", names=["Jane Doe"])
    mine, rev = ("moves.xlsx", statement(*ROWS)), ("rev.csv", REV)
    for files in {"together": [[rev, mine]], "revolut first": [[rev], [mine]], "revolut last": [[mine], [rev]]}[order]:
        add(c, *files)
    assert ("Revolut", "MyInvestor", 200.0) in moves(c) and len(moves(c)) == 3 and totals(c) == (1.5, 900.1)
    assert names(c)["MyInvestor"][1] == 238.05 and names(c)["Revolut"][1] == 700


def test_the_same_file_saved_as_csv():
    text = as_csv(statement(*ROWS)).decode()
    assert find_reader(text).key == "myinvestor"
    spanish = text.replace("-110.55", '"-110,55€"')
    assert [leg.amount for leg in find_reader(spanish).parse(spanish, "").legs] == [200, -110.55, 0.1, 50, -1.5]
    assert find_reader("Fecha Operación;Fecha Valor;Movimiento;Importe;Saldo\n01/01/2026;01/01/2026;Shop;-1;2\n") is None      # it could be of another bank


# ------------------------------------------------------------------ any Excel
def test_dates_and_numbers_of_excel():
    styles = '<numFmts><numFmt numFmtId="164" formatCode="dd/mm/yyyy"/><numFmt numFmtId="165" formatCode="0.00&quot; days&quot;"/></numFmts>' \
             '<cellXfs><xf numFmtId="0"/><xf numFmtId="164"/><xf numFmtId="165"/><xf numFmtId="22"/></cellXfs>'
    raw = excel([["Date", "Text", "Amount"], [(46023, 1), "A; b", (-0.30000000000000004, 2)], [(46023.5, 3), "C", 12]], styles)
    assert as_csv(raw).decode() == 'Date;Text;Amount\n2026-01-01;"A; b";-0.3\n2026-01-01 12:00:00;C;12\n'


def test_an_excel_of_another_bank_can_be_taught(c):  # noqa: F811
    raw = excel([["Date", "Text", "Amount"], ["31/01/2026", "Shop", -10.5], ["30/01/2026", "Other shop", -3.25]])
    r = c.post("/api/import/preview", data={"files": [(io.BytesIO(raw), "bank.xlsx")]}, content_type="multipart/form-data").json
    assert not r["errors"] and [u["rows"] for u in r["unknown"]] == [2]


@pytest.mark.parametrize("raw", [b"", b"a;b\n1;2\n", b"PK\x03\x04 broken", excel([["Only one row"]]), excel([["a", "b"], [1, 2]], prolog='<!DOCTYPE x [<!ENTITY y "z">]>')])
def test_what_is_not_a_normal_spreadsheet_is_left_as_it_came(raw):
    assert as_csv(raw) == raw


def test_a_file_that_grows_without_end_is_not_opened(monkeypatch):
    monkeypatch.setattr("ft.sheet.MAX_XML", 500)
    raw = excel([["a", "b"], [1, 2]])
    assert as_csv(raw) == raw


# ------------------------------------------------------------------ only what you send there, and what it is worth
def test_a_place_without_statements_has_what_you_send_and_the_value_that_you_say(c):  # noqa: F811
    post(c, "rules/you", names=["Jane Doe"])
    post(c, "accounts/save", name="MyInvestor", type="investment")          # a rule made before
    there = next(a["id"] for a in data(c)["accounts"] if a["account"] == "MyInvestor")
    post(c, "rules/save", text="To JANE DOE", match="contains", result="transfer", to=there, direction="out")
    imagin = "Concepto;Fecha;Importe;Saldo disponible\nTRANSFER INMEDIATA;03/01/2026;70,00EUR;70,00EUR\n"
    add(c, ("rev.csv", REV + revolut("01-03", "To JANE DOE", "-70", "630", kind="Transfer").encode()), ("imagin.csv", imagin.encode()))
    assert moves(c) == [("Revolut", "ImaginBank", 70.0), ("Revolut", "MyInvestor", 200.0)] and names(c)["MyInvestor"] == ("investment", 200)       # the other statement counts more
    post(c, "accounts/balance", id=there, amount="260", date="2026-01-31")
    assert names(c)["MyInvestor"][1] == 260 and totals(c) == (0, 900)
    add(c, ("more.csv", (R_HEAD + revolut("02-02", "To JANE DOE", "-30", "600", kind="Transfer")).encode()))
    assert names(c)["MyInvestor"][1] == 290


def test_saying_where_the_money_went_places_it_all_at_once(c):  # noqa: F811
    post(c, "rules/you", names=["Jane Doe"])
    sent = REV + revolut("01-03", "To JANE DOE", "-70", "630", kind="Transfer").encode()
    add(c, ("rev.csv", sent))
    ids = [t["id"] for t in data(c)["transfers"] if not t["to"]]
    assert len(ids) == 2 and c.get("/api/status").json["open_transfers"] == 2
    post(c, "transactions/place", 400, ids=[], name="Broker")
    post(c, "transactions/place", 400, ids=ids, name="")
    post(c, "transactions/place", 409, ids=ids, name="revolut")
    done = post(c, "transactions/place", ids=ids, name="Broker", value="300,50")
    assert names(c) == {"Revolut": ("checking", 630), "Broker": ("investment", 300.5)} and totals(c) == (0, 900)
    assert moves(c) == [("Revolut", "Broker", 70.0), ("Revolut", "Broker", 200.0)] and "open_transfers" not in c.get("/api/status").json
    post(c, "transactions/place", 409, ids=ids, name="Other")                               # they are no longer there
    r = c.post("/api/import/preview", data={"files": [(io.BytesIO(sent), "rev.csv")]}, content_type="multipart/form-data").json
    assert r["summary"]["new"] == 0
    post(c, "history/undo", id=done["action_id"])
    assert names(c) == {"Revolut": ("checking", 630)} and c.get("/api/status").json["open_transfers"] == 2
    add(c, ("more.csv", (R_HEAD + revolut("02-02", "To JANE DOE", "-30", "600", kind="Transfer")).encode()))
    post(c, "accounts/save", name="Fund", type="investment")
    there = next(a["id"] for a in data(c)["accounts"] if a["account"] == "Fund")
    post(c, "transactions/place", ids=[t["id"] for t in data(c)["transfers"] if not t["to"]], account=there)
    assert names(c)["Fund"] == ("investment", 300)

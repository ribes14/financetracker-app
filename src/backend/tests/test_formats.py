"""A bank that the user teaches, from its first file to the export. The other banks: test_accounts.py. Synthetic data only."""
import io
import json
import zipfile

import pytest

from ft.backup import list_backups
from ft.readers import READERS
from tests.test_api import api, notion_only, sqlite_only  # noqa: F401 (fixture)
from tests.test_by_hand import ids, post, undo
from tests.test_new_installation import new  # noqa: F401 (fixture)
from tests.test_review import client
from tests.test_sqlite import R_HEAD, TR_HEAD, balance, card, revolut, save, send, sql
from tests.test_trades import commit

HEAD = "Fecha;Concepto;Importe;Saldo\n"
JAN = HEAD + "15/01/2026;Shop;-10,00;90,00\n16/01/2026;Cafe;-2,00;88,00\n16/01/2026;Cafe;-2,00;86,00\n20/01/2026;Salary;1.000,00;1.086,00\n"
FEB = HEAD + "20/01/2026;Salary;1.000,00;1.086,00\n03/02/2026;Rent;-400,00;686,00\n"


@pytest.fixture
def c(api):  # noqa: F811
    return client(api)


def ask(c, url, code=200, **body):
    r = c.post(f"/api/formats/{url}", json=body)
    assert r.status_code == code, r.json
    return r.json


def again(c):
    r = c.post("/api/import/preview", data={}, content_type="multipart/form-data")
    return r.json


def teach(c, p, name="My bank", n=0, **more):
    """Save how the unknown file of a review is read, and analyse it again."""
    asked = more.pop("asked", {})
    ask(c, "save", file=p["unknown"][n]["id"], name=name, asked=asked, **more)
    return again(c)


def place_new(c, p, name="My bank"):
    """The data of the tests has accounts without a bank, so a new one asks whose it is: of a new account."""
    f = p["files"][0]
    aid = post(c, "accounts/save", name=name, type="checking", bank=f["format"])["record"]["id"]
    r = c.post("/api/import/assign", json={"id": f["id"], "account": aid})
    assert r.status_code == 200, r.json
    return r.json


def first(c, text=JAN, **kw):
    p = teach(c, send(c, text), **kw)
    return place_new(c, p) if p["unassigned"] else p


def count(api):  # noqa: F811
    d = api.load_data()
    return sum(len(d[s]) for s in ("incomes", "expenses", "transfers"))


# ------------------------------------------------------------------ the whole way
@sqlite_only
def test_a_new_bank_is_taught_once_and_then_it_is_one_more(c, api, tmp_path):  # noqa: F811
    was = count(api)
    p = send(c, JAN)
    assert [u["file"] for u in p["unknown"]] == ["0.csv"] and (p["files"], p["errors"], p["entries"]) == ([], [], [])
    seen = ask(c, "look", file=p["unknown"][0]["id"])
    assert (seen["count"], seen["doubts"], seen["now"]["columns"]["balance"]) == (4, [], 3) and "spec" not in seen
    p = place_new(c, teach(c, p))
    assert p["summary"]["new"] == 4 and p["files"][0]["account"] == "My bank" and count(api) == was
    dry = commit(c, p, dry_run=True).json
    assert dry["summary"]["create"] == 4 and count(api) == was
    done = save(c, p)
    assert balance(api, "My bank") == 986 and c.get("/api/status").json["banks"][-1]["last"] == "2026-01-20"

    p = send(c, JAN)                                            # the same file, and then the next one, that starts where this ended
    assert (p["unknown"], p["summary"]["new"], p["files"][0]["how"]) == ([], 0, "lines")
    p = send(c, FEB)
    assert [e["description"] for e in p["entries"] if e["status"] == "new"] == ["Rent"]
    f = next(r for r in p["reconcile"] if r["account"] == "My bank")
    assert f["bank_balance"] == 686 and f["projected"] == 586       # its opening balance is not there yet: 100
    save(c, p)

    history = c.get("/api/history").json["actions"]
    assert history[0]["files"] == ["My bank 2026-01-20 to 2026-02-03"]
    undo(c, {"action_id": history[0]["id"]})
    undo(c, done)
    assert count(api) == was and send(c, JAN)["summary"]["new"] == 4                        # taken back, it can be imported again
    assert any(n.endswith("_format.tar.gz") for n in list_backups(str(tmp_path)))


def test_in_an_empty_app_the_account_appears_with_the_name_of_the_bank(new):  # noqa: F811
    c = new.app.test_client()
    p = teach(c, send(c, JAN), name="Caja Rural")
    assert (p["files"][0]["account"], p["files"][0]["how"], p["unassigned"]) == ("Caja Rural", "new", [])
    save(c, p)
    d = c.get("/api/data").json
    a, f = d["accounts"][0], d["formats"][-1]
    assert (a["account"], a["type"], a["bank"]) == ("Caja Rural", "checking", f["key"]) and f["layouts"][0]["columns"] == ["Fecha", "Concepto", "Importe", "Saldo"]


@sqlite_only
def test_a_question_has_to_be_answered_before_saving(c):
    p = send(c, "Fecha;Concepto;Importe\n01/02/2026;a;-1,00\n03/02/2026;b;-2,00\n")
    file = p["unknown"][0]["id"]
    assert "Which day" in ask(c, "save", 400, file=file, name="x", asked={})["message"]
    assert "Write a name" in ask(c, "save", 400, file=file, name=" ", asked={"dates": "dmy"})["message"]
    assert "column" in ask(c, "save", 400, file=file, name="x", asked={"dates": "dmy", "columns": {"date": 0}})["message"]
    assert "no longer waiting" in ask(c, "look", 409, file="nothing")["message"]
    assert "file" in ask(c, "look", 400)["message"] and c.post("/api/formats/look", data="x").status_code == 400
    assert c.get("/api/data").json["formats"][-1]["key"] in READERS and again(c)["unknown"]
    p = teach(c, p, asked={"dates": "mdy"})
    assert p["files"][0]["from"] == "2026-01-02"


@sqlite_only
def test_saving_twice_is_saving_once(c, tmp_path):
    file = send(c, JAN)["unknown"][0]["id"]
    one, two = (ask(c, "save", file=file, name="My bank", asked={}) for _ in range(2))
    assert one["format"] == two["format"] and sql(tmp_path, "SELECT count(*) FROM statement_layouts") == [(1,)]


@sqlite_only
def test_names_of_banks_do_not_repeat(c):
    first(c)
    p = send(c, "Date;Text;Amount\n2026-01-15;a;-1,00\n")
    file = p["unknown"][0]["id"]
    assert "already have a bank" in ask(c, "save", 409, file=file, name="MY  bank", asked={})["message"]
    assert "own way" in ask(c, "save", 409, file=file, name="revolut", asked={})["message"]


# ------------------------------------------------------------------ the bank changes, or you do
@sqlite_only
def test_if_the_bank_changes_its_columns_it_asks_again_and_the_account_goes_on(c, api):  # noqa: F811
    save(c, first(c))
    p = send(c, "Fecha;Fecha valor;Concepto;Importe;Saldo\n20/01/2026;20/01/2026;Salary;1.000,00;1.086,00\n03/02/2026;03/02/2026;Rent;-400,00;686,00\n")
    mine = p["unknown"][0]["like"]
    assert mine == c.get("/api/data").json["formats"][-1]["key"]
    p = teach(c, p, format=mine)
    assert (p["files"][0]["account"], p["files"][0]["how"]) == ("My bank", "lines")
    assert [e["description"] for e in p["entries"] if e["status"] == "new"] == ["Rent"]
    save(c, p)
    assert send(c, JAN)["summary"]["new"] == 0 and len(c.get("/api/data").json["formats"][-1]["layouts"]) == 2      # the old files are still read


@sqlite_only
@pytest.mark.parametrize("asked", [{"columns": {"date": 0, "text": 3, "amount": 2}}, {"invert": True}, {"columns": {"date": 0, "text": 1, "amount": 2, "ref": 3}},
                                   {"columns": {"date": 0, "text": 1, "amount": 3}, "invert": False}])
def test_changing_a_format_changes_nothing_that_was_imported_and_repeats_nothing(c, api, tmp_path, asked):  # noqa: F811
    p = first(c)
    done = save(c, p)
    was, lines = api.load_data(), sql(tmp_path, "SELECT * FROM statement_lines")
    p = send(c, FEB)
    f = p["files"][0]
    ask(c, "save", layout=f["layout"], file=f["id"], name="My bank", asked=asked)
    assert api.load_data() == was and sql(tmp_path, "SELECT * FROM statement_lines") == lines
    c.post("/api/import/clear")
    p = send(c, JAN)
    assert p["summary"]["new"] == 0 and p["summary"]["duplicates"] == 4 and p["files"][0]["account"] == "My bank" and not p["unassigned"]
    assert api.load_data() == was

    undo(c, done)                                           # and to correct it: undo, and add the file again
    p = send(c, JAN)
    if p["unassigned"]:
        p = c.post("/api/import/assign", json={"id": p["files"][0]["id"], "account": ids(api)[0]["My bank"]}).json
    assert p["summary"]["new"] == 4
    save(c, p)
    again_ = {round(a / 100, 2) for a, in sql(tmp_path, "SELECT amount_minor FROM statement_lines")}
    assert again_ == ({10.0, 2.0, -1000.0} if asked.get("invert") else {90.0, 88.0, 86.0, 1086.0} if "invert" in asked else {-10.0, -2.0, 1000.0})
    assert sql(tmp_path, "SELECT count(*) FROM statement_lines") == [(4,)] and send(c, JAN)["summary"]["new"] == 0


@sqlite_only
def test_a_format_is_removed_and_taught_again_without_repeating_anything(c, api, tmp_path):  # noqa: F811
    save(c, first(c))
    key = c.get("/api/data").json["formats"][-1]["key"]
    ask(c, "archive", id=key, archived=True)
    d = c.get("/api/data").json
    assert d["formats"][-1]["removed"] and next(a for a in d["accounts"] if a["account"] == "My bank")["bank"] is None
    assert "My bank" not in [b["bank"] for b in c.get("/api/status").json["banks"]]
    post(c, "accounts/save", id=ids(api)[0]["My bank"], name="Mine", type="checking", bank=None)      # its account can still be edited
    was = {k: v for k, v in api.load_data().items() if k != "accounts"}
    p = send(c, FEB)
    assert [u["like"] for u in p["unknown"]] == [None]
    p = teach(c, p, name="Another name")
    assert (p["files"][0]["account"], p["summary"]["new"]) == ("Mine", 1) and p["files"][0]["format"] == key
    c.post("/api/import/clear")

    ask(c, "archive", id=key, archived=True)                # and with other columns it is another bank, that still finds its account
    p = teach(c, send(c, FEB.replace("Concepto", "Texto")), name="Third")
    assert (p["files"][0]["account"], p["files"][0]["how"], p["summary"]["new"]) == ("Mine", "lines", 1)
    done = save(c, p)
    third = c.get("/api/data").json["accounts"][-1]["bank"]
    assert third not in (None, key)
    undo(c, done)
    ask(c, "archive", id=key, archived=False)
    assert c.get("/api/data").json["accounts"][-1]["bank"] == key
    assert send(c, JAN)["summary"]["new"] == 0
    assert {k: v for k, v in api.load_data().items() if k != "accounts"} == was


@sqlite_only
def test_a_saved_one_is_seen_and_changed_without_a_file(c):
    first(c)
    f = c.get("/api/data").json["formats"][-1]
    seen = ask(c, "look", layout=f["layouts"][0]["id"])
    assert [x["name"] for x in seen["columns"]] == ["Fecha", "Concepto", "Importe", "Saldo"] and seen["asked"]["dates"] == "dmy" and seen["format"]["name"] == "My bank"
    ask(c, "save", layout=f["layouts"][0]["id"], name="Renamed", asked=dict(seen["asked"], columns={"date": 0, "text": 1, "amount": 2}))
    now = c.get("/api/data").json["formats"][-1]
    assert (now["key"], now["name"]) == (f["key"], "Renamed")
    assert ask(c, "look", layout=f["layouts"][0]["id"])["now"]["columns"]["balance"] is None
    ask(c, "save", 400, layout=f["layouts"][0]["id"], name="Renamed", asked={"columns": {"date": 9, "amount": 2}})
    ask(c, "save", format=f["key"], name="Only the name")
    assert c.get("/api/data").json["formats"][-1]["name"] == "Only the name"
    ask(c, "archive", 409, id="own_nothing", archived=True)
    ask(c, "archive", 400, id=f["key"])


# ------------------------------------------------------------------ the same as the other banks
@sqlite_only
def test_transfers_between_your_accounts_are_paired(c, api):  # noqa: F811
    text = "Fecha;Concepto;Importe\n13/03/2026;Transferencia a Jane;-50,00\n14/03/2026;REVOLUT**2222;-20,00\n15/03/2026;Shop;-30,00\n"
    first(c, text)
    p = send(c, text, R_HEAD + revolut("03-14", "Top-Up by *2222", "20", "20", kind="Topup"),
             TR_HEAD + card("03-14", "", "50", "t1", type="TRANSFER_INBOUND", iban="ES0000000000000000000000", who="Jane Doe"))
    pairs = {(e["from"], e["to"], e["amount"]) for e in p["entries"] if e["kind"] == "transfer"}
    assert ("My bank", "Revolut", 20.0) in pairs and [e["amount"] for e in p["entries"] if e["kind"] == "expense"].count(30.0) == 1
    assert not [e for e in p["entries"] if e["kind"] == "expense" and e["amount"] == 20.0]


@sqlite_only
def test_own_names_ibans_remembered_answers_and_money_back(c, api, tmp_path):  # noqa: F811
    (tmp_path / "rules.json").write_text(json.dumps({"own_names": ["Jane Doe"], "own_ibans": {"ES0000000000000000000000": "MyInvestor"}}))
    text = ("Fecha;Concepto;Importe\n13/03/2026;TRANSF. A ES00 0000 0000 0000 0000 0000;-50,00\n14/03/2026;Transferencia de Jane Doe;70,00\n15/03/2026;Transferencia de Pat;5,00\n"
            "16/03/2026;Bizum recibido;7,00\n17/03/2026;Aportacion plan;-9,00\n")
    p = first(c, text)
    e = {x["amount"]: x for x in p["entries"]}
    assert (e[50.0]["kind"], e[50.0]["to"]) == ("transfer", "MyInvestor") and (e[70.0]["kind"], e[70.0]["from"], e[70.0]["needs_input"]) == ("transfer", "?", False)
    assert e[5.0]["kind"] == "income" and not e[5.0]["needs_input"] and e[7.0]["ask"] and not e[7.0]["needs_input"]
    save(c, p, overrides={e[70.0]["id"]: {"from": "Revolut"}, e[7.0]["id"]: {"kind": "refund", "category": "Entertainment"},
                          e[9.0]["id"]: {"kind": "transfer", "from": "My bank", "to": "MyInvestor", "remember": True}})
    assert send(c, text)["summary"]["new"] == 0
    p = send(c, "Fecha;Concepto;Importe\n17/04/2026;Aportacion plan;-9,00\n")
    assert [(x["kind"], x["to"]) for x in p["entries"]] == [("transfer", "MyInvestor")]


@sqlite_only
def test_fees_currencies_and_what_was_added_by_hand(c, api):  # noqa: F811
    text = "Date,Text,Amount,Fee,Currency,Balance,Reference\n2026-03-13,Shop,-10.00,0.00,EUR,90.00,r1\n2026-03-14,Cafe,-2.00,0.50,EUR,87.50,r2\n2026-03-15,Bar,-3.00,0.00,USD,87.50,r3\n"
    p = first(c, text)
    assert p["foreign"] == {"USD": 1} and len(p["ignored"]) == 1
    assert sorted((e["description"], e["amount"]) for e in p["entries"]) == [("Cafe", 2.0), ("Fee - Cafe", 0.5), ("Shop", 10.0)]
    post(c, "transactions/add", kind="expense", amount="10", date="2026-03-12", text="Shoes", account=ids(api)[0]["My bank"], request_id="a" * 12)
    p = again(c)
    assert p["summary"]["to_confirm"] == 1
    save(c, p)
    assert balance(api, "My bank") == -12.5 and send(c, text)["summary"]["new"] == 0


@sqlite_only
def test_the_balance_that_does_not_fit_is_said_in_every_import(c):
    save(c, first(c))
    p = send(c, HEAD + "03/02/2026;a;-1,00;10,00\n04/02/2026;b;-1,00;5,00\n05/02/2026;d;-1,00;4,00\n")
    assert "does not fit" in p["files"][0]["notes"][0]
    c.post("/api/import/clear")
    assert "notes" not in send(c, JAN)["files"][0]


@sqlite_only
def test_two_accounts_can_use_the_same_format(c, api):  # noqa: F811
    save(c, first(c))
    joint = post(c, "accounts/save", name="Joint", type="checking", bank=c.get("/api/data").json["formats"][-1]["key"])["record"]["id"]
    p = send(c, HEAD + "15/01/2026;Other;-1,00;9,00\n16/01/2026;Thing;-2,00;7,00\n17/01/2026;Third;-2,00;5,00\n")
    assert p["unassigned"] and {o["account"] for o in p["files"][0]["options"]} >= {"My bank", "Joint"}
    p = c.post("/api/import/assign", json={"id": p["files"][0]["id"], "account": joint}).json
    save(c, p)
    assert balance(api, "Joint") == -5
    r = c.post("/api/accounts/save", json={"id": joint, "name": "Joint", "type": "checking", "bank": "revolut"})
    assert r.status_code == 409 and "statements of My bank" in r.json["message"]


@sqlite_only
def test_the_export_and_the_copy_have_the_formats(c):
    save(c, first(c))
    with zipfile.ZipFile(io.BytesIO(c.get("/api/export").data)) as z:
        d = json.loads(z.read("data.json"))["tables"]
        assert "csv/statement_formats.csv" in z.namelist()
    assert d["statement_formats"][0]["name"] == "My bank" and json.loads(d["statement_layouts"][0]["spec"])["decimal"] == ","
    assert next(a for a in d["accounts"] if a["name"] == "My bank")["bank"] == d["statement_formats"][0]["id"]


# ------------------------------------------------------------------ files
@sqlite_only
def test_an_unknown_file_does_not_stop_the_others_and_is_not_lost(c):
    p = send(c, R_HEAD + revolut("03-14", "Bar", "-20", "20"), JAN)
    done = save(c, p)
    assert done["pushed"] == 1 and done["waiting"] and c.get("/api/import/staged").json["count"] == 1
    p = again(c)
    assert len(p["unknown"]) == 1 and p["files"] == []


@sqlite_only
def test_what_is_not_a_csv_gets_a_message(c):
    files = {"a.xlsx": b"PK\x03\x04" + b"\0" * 20 + b"xl/workbook.xml", "b.pdf": b"%PDF-1.7", "c.csv": b"hello\nworld", "d.csv": b"Date;Text;Amount\n", "e.csv": b"\0\1\2\3" * 99,
             "f.csv": b"a;b\n" * 30000}
    r = c.post("/api/import/preview", data={"files": [(io.BytesIO(b), n) for n, b in files.items()]}, content_type="multipart/form-data")
    said = {e["file"]: e["error"] for e in r.json["errors"]}
    assert r.status_code == 200 and said.keys() == files.keys() and not r.json["unknown"] and all(len(t) > 20 and "Traceback" not in t for t in said.values())
    assert "spreadsheet" in said["a.xlsx"] and "PDF" in said["b.pdf"] and "rows" in said["f.csv"]


@sqlite_only
def test_a_file_that_is_too_large_is_refused_with_a_message(c, api, monkeypatch):  # noqa: F811
    monkeypatch.setitem(api.app.config, "MAX_CONTENT_LENGTH", 1000)
    r = c.post("/api/import/preview", data={"files": [(io.BytesIO(b"x" * 5000), "a.csv")]}, content_type="multipart/form-data")
    assert r.status_code == 413 and "large" in r.json["message"]


@sqlite_only
def test_a_csv_shared_as_text_waits_too(c):
    for text, n in (("hello, how are you?", 0), (JAN, 1)):
        c.post("/share-target", data={"text": text})
        assert c.get("/api/import/staged").json["count"] == n


@notion_only
def test_with_notion_it_is_not_offered(api):  # noqa: F811
    c = client(api)
    p = send(c, JAN)
    assert "Could not recognise" in p["errors"][0]["error"] and "unknown" not in p
    for url in ("look", "save", "archive"):
        assert "own database" in ask(c, url, 409, file=p["errors"][0]["id"], name="x")["message"]
